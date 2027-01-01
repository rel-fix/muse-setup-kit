#!/usr/bin/env python3
"""SQLite memory store: body in DB, the recorded resident index
file keeps only search ids and one-line summaries.

Usage:
  python3 mem.py search "<term>"     # FTS first, similar-search fills the rest
  python3 mem.py similar "<term>"    # char n-gram TF-IDF + SVD similar search
  python3 mem.py get <id> [--no-touch]  # print body (records use;
                                     # --no-touch is for audits/tests)
  python3 mem.py show <id>           # print body with temporal metadata
  python3 mem.py add <section> <summary> <body> [deadline YYYY-MM-DD] [--status active|waiting|done] [--source <text>] [--resident 0|1]
  python3 mem.py status <id> <active|waiting|done> [--source <text>]
  python3 mem.py resident <id> <0|1>  # resident index tier: 1 shown, 0 search-only
                                     # (waiting / deadline rows cannot be lowered)
  python3 mem.py update <id> <summary> <body>   # previous version goes to history
  python3 mem.py supersede <old_id> <section> <summary> <body>
                                     # close the old fact, add its replacement
  python3 mem.py close <id> [valid_to]          # end a fact without deleting it
  python3 mem.py relate <new_id> <old_id>       # link only, neither closed
  python3 mem.py relations                      # list relations
  python3 mem.py asof <YYYY-MM-DD[THH:MM:SS]> [term]
                                     # what was believed at that point in time
  python3 mem.py index               # print the index (active/waiting only)
  python3 mem.py count
  python3 mem.py misses              # search terms that found nothing
  python3 mem.py reorg               # expire active past deadline; report waiting
  python3 mem.py waiting             # waiting past deadline (never auto-completed)
  python3 mem.py migrate             # create/migrate the DB explicitly
  python3 mem.py export [path]       # memories+history+relations+search_misses as JSON lines
                                     # (path must end in .jsonl, must not exist;
                                     # never overwrites)
  python3 mem.py import <path>       # import JSON lines into an EMPTY database only
                                     # (merging into existing data is unsupported),
                                     # print old->new id mapping

Temporal facts: valid_from / valid_to say when a fact is (was) true in the
world (valid_to is the exclusive end; NULL means still true), recorded_at
says when this version was recorded. Closing or superseding a fact keeps the
row; it only leaves the current index and current search. `asof` separates
"believed at time T" (recorded_at <= T and the valid interval covers T,
including versions kept in history) from the current truth.

Similar search needs numpy only (no model download). Without numpy, search
falls back to full-text search alone.

Times are local naive ISO strings (YYYY-MM-DDTHH:MM:SS) in the
machine timezone, including "now" comparisons: SQL now-functions are
UTC and must not be mixed in, or closed facts linger for the UTC offset.

The database lives next to this script as memory.db, or at $MEMORY_DB.
"""
import sqlite3, sys, pathlib, os, datetime, re, math, hashlib, tempfile, threading, json
from collections import Counter

DB = pathlib.Path(os.environ.get("MEMORY_DB", pathlib.Path(__file__).parent / "memory.db"))
SCHEMA_VERSION = 1  # PRAGMA user_version; a newer DB stops instead of guessing

COLUMNS = {
    "section": "TEXT", "summary": "TEXT", "body": "TEXT",
    "created": "TEXT", "updated": "TEXT",
    "deadline": "TEXT", "status": "TEXT DEFAULT 'active'",
    "source": "TEXT", "uses": "INTEGER DEFAULT 0", "last_used": "TEXT",
    # Temporal facts (added 2026-12-31): see module docstring.
    "valid_from": "TEXT", "valid_to": "TEXT", "recorded_at": "TEXT",
    # Resident index tier: 1 = listed in the resident index,
    # 0 = kept out of it and found by search only. Added by column
    # migration; existing rows default to 1 (shown, as before).
    "resident": "INTEGER DEFAULT 1",
}

HISTORY_COLUMNS = {
    "memory_id": "INTEGER", "section": "TEXT", "summary": "TEXT",
    "body": "TEXT", "changed": "TEXT",
    "valid_from": "TEXT", "valid_to": "TEXT", "recorded_at": "TEXT",
}

# Secret entrance guard: high-confidence credential shapes must not enter
# the memory store (body, summary, source, or a recorded search miss),
# where history and backups would keep copies. A memory *about* secret
# handling that only contains a non-secret example can pass allow_secret.
# The patterns live in secret_patterns.txt, placed beside the overall
# rules in every introduction form (kit original:
# templates/secret_patterns.txt), the one source of truth shared with
# doctor.py's secret scan: a list copied into code drifted, and parsing
# a code literal to recover it was a fragile second mechanism. This
# tool finds that placed copy via $MEMORY_SECRET_PATTERNS, beside this
# script (the recorded copy when the tool folder is outside the
# placed root), or in an ancestor folder that also holds the overall
# rules (AGENTS.md) -- a secret_patterns.txt in some other ancestor
# is not the placed copy and must not shadow it -- and in the kit
# layout via ../../templates/. Loading is lazy and fails closed: a
# missing or invalid pattern file stops the write instead of silently
# dropping the guard, while pure reads that never check secrets work.
_SECRET_PATTERNS = None
def _secret_pattern_path():
    env = os.environ.get("MEMORY_SECRET_PATTERNS")
    if env:
        return pathlib.Path(env)
    here = pathlib.Path(__file__).resolve().parent
    candidates = [here / "secret_patterns.txt"]
    candidates += [d / "secret_patterns.txt" for d in here.parents
                   if (d / "AGENTS.md").is_file()]
    candidates.append(here.parent.parent / "templates" / "secret_patterns.txt")
    for path in candidates:
        if path.is_file():
            return path
    return candidates[0]
def _secret_patterns():
    global _SECRET_PATTERNS
    if _SECRET_PATTERNS is None:
        path = _secret_pattern_path()
        try:
            lines = [l.strip() for l in path.read_text(
                encoding="utf-8").splitlines()
                     if l.strip() and not l.lstrip().startswith("#")]
            if not lines:
                raise ValueError("empty")
            _SECRET_PATTERNS = [re.compile(x) for x in lines]
        except (OSError, ValueError, re.error) as e:
            raise ValueError(
                f"secret pattern file unavailable or invalid: {path} "
                "(place templates/secret_patterns.txt beside the overall "
                "rules, or set MEMORY_SECRET_PATTERNS; the entrance "
                "guard does not run without it)") from e
    return _SECRET_PATTERNS
def _looks_secret(text):
    return any(p.search(text or "") for p in _secret_patterns())
def _check_secret(allow_secret, *texts):
    if not allow_secret and any(_looks_secret(t) for t in texts):
        raise ValueError("secret-like text must not be recorded in memory "
                         "(use a secret store; --allow-secret is only for "
                         "non-secret examples)")

def _ensure_columns(c, table, columns):
    existing = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
    for name, decl in columns.items():
        if name not in existing:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
    return existing

def _fts_indexed_ids(c):
    # External-content FTS5: SELECT from mem_fts reads the content table,
    # so it returns unindexed rows too. The docsize shadow table lists
    # the rowids actually present in the index.
    return {r[0] for r in c.execute("SELECT id FROM mem_fts_docsize")}

# --- Migration backup -------------------------------------------------
# Invariant: an existing database is never migrated in place (schema
# change, backfill, FTS retrofit) without a verified, owner-only backup
# of the pre-migration state first. Daily and import already back up;
# this covers explicit migrate and any write that would migrate an old
# database as a side effect. A WAL/journal sidecar without a main file
# is leftover state a fresh database would silently ignore, so every
# write path stops on it, not only import.
_MIGRATION_BACKUP_DONE = False
def _check_sidecar_without_main():
    if DB.is_file() and DB.stat().st_size:
        return
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = DB.with_name(DB.name + suffix)
        if sidecar.exists() and sidecar.stat().st_size:
            raise ValueError(
                f"database sidecar without a main file: {sidecar}")
def _verified_backup(prefix):
    """Back up the existing DB and verify it before returning its path.

    Owner-only, created exclusively, fsynced (file and directory), and
    verified against one read snapshot: integrity, schema version,
    schema, and the row count of every user table must match.
    """
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        c.execute("BEGIN")
        tables = [r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
            " AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        counts = {t: c.execute(
            'SELECT COUNT(*) FROM "' + t.replace('"', '""') + '"'
        ).fetchone()[0] for t in tables}
        version = c.execute("PRAGMA user_version").fetchone()[0]
        schema = c.execute(
            "SELECT type,name,sql FROM sqlite_master ORDER BY type,name"
        ).fetchall()
        stamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S%f")
        for n in range(100):
            dest_path = DB.parent / f"{prefix}_{stamp}_{os.getpid()}_{n}.db"
            try:
                fd = os.open(dest_path,
                             os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                continue
            os.close(fd)
            break
        else:
            raise ValueError("backup name collision")
        try:
            dest = sqlite3.connect(dest_path)
            try:
                c.backup(dest)
            finally:
                dest.close()
            check = sqlite3.connect(f"file:{dest_path}?mode=ro", uri=True)
            try:
                check_tables = [r[0] for r in check.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                    " AND name NOT LIKE 'sqlite_%' ORDER BY name")]
                check_counts = {t: check.execute(
                    'SELECT COUNT(*) FROM "' + t.replace('"', '""') + '"'
                ).fetchone()[0] for t in check_tables}
                if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok" \
                        or check.execute(
                            "PRAGMA user_version").fetchone()[0] != version \
                        or check_counts != counts \
                        or check.execute(
                            "SELECT type,name,sql FROM sqlite_master"
                            " ORDER BY type,name").fetchall() != schema:
                    raise ValueError("backup does not match source")
            finally:
                check.close()
            fd = os.open(dest_path, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            dir_fd = os.open(DB.parent, os.O_DIRECTORY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except BaseException:
            dest_path.unlink(missing_ok=True)
            raise
        return dest_path
    except sqlite3.Error as e:
        raise ValueError(f"existing database unreadable, stopped: {e}")
    finally:
        c.close()
def _migration_needed():
    """True when conn() would change the existing database's schema or
    backfill/rebuild it. Read-only probe; an unreadable or newer
    database stops here instead of being written over."""
    _check_sidecar_without_main()
    if not DB.is_file() or DB.stat().st_size == 0:
        return False
    try:
        c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=5)
    except sqlite3.Error as e:
        raise ValueError(f"existing database unreadable, stopped: {e}")
    try:
        c.execute("PRAGMA busy_timeout=5000"); c.execute("BEGIN")
        version = c.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise RuntimeError(
                f"memory.db schema version {version} is newer than this "
                f"tool ({SCHEMA_VERSION}); update the tool instead of "
                "opening it")
        tables = {r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
        if version < SCHEMA_VERSION or not {
                "memories", "history", "search_misses", "relations",
                "mem_fts"} <= tables:
            return True
        cols = {r[1] for r in c.execute("PRAGMA table_info(memories)")}
        hcols = {r[1] for r in c.execute("PRAGMA table_info(history)")}
        mcols = {r[1] for r in c.execute("PRAGMA table_info(search_misses)")}
        if not set(COLUMNS) <= cols or not set(HISTORY_COLUMNS) <= hcols \
                or not {"q", "created"} <= mcols:
            return True
        if _fts_indexed_ids(c) != {r[0] for r in c.execute(
                "SELECT id FROM memories")}:
            return True
        if c.execute("SELECT 1 FROM memories WHERE recorded_at IS NULL"
                     " OR valid_from IS NULL OR status IS NULL"
                     " OR resident IS NULL LIMIT 1").fetchone():
            return True
        if c.execute("SELECT 1 FROM history WHERE section IS NULL"
                     " OR recorded_at IS NULL OR valid_from IS NULL"
                     " OR valid_to IS NULL LIMIT 1").fetchone():
            return True
        if "at" in mcols and c.execute(
                "SELECT 1 FROM search_misses WHERE created IS NULL"
                " AND at IS NOT NULL LIMIT 1").fetchone():
            return True
        if "id" in hcols and c.execute(
                "SELECT 1 FROM history WHERE memory_id IS NULL"
                " AND id IS NOT NULL LIMIT 1").fetchone():
            return True
        if "at" in hcols and c.execute(
                "SELECT 1 FROM history WHERE changed IS NULL"
                " AND at IS NOT NULL LIMIT 1").fetchone():
            return True
        # Legacy history chain: only a mismatch needs the rewrite, so a
        # migrated legacy database does not back up on every write.
        legacy = c.execute(
            "SELECT h.memory_id,h.changed,h.recorded_at,h.valid_from,"
            "h.valid_to,m.created FROM history h"
            " LEFT JOIN memories m ON m.id=h.memory_id"
            " WHERE h.summary IS NULL AND h.changed IS NOT NULL"
            " ORDER BY h.memory_id,h.changed,h.rowid").fetchall()
        prev = {}
        for mid, changed, rec, vf, vt, created in legacy:
            start = prev.get(mid, created or changed)
            if (rec, vf, vt) != (start, start, changed):
                return True
            prev[mid] = changed
        if c.execute(
                "SELECT 1 FROM memories WHERE EXISTS(SELECT 1 FROM history"
                " WHERE history.memory_id=memories.id AND history.changed"
                " > COALESCE(memories.recorded_at,'')) LIMIT 1").fetchone():
            return True
        # Datetime normalization rewrites stored values in place.
        for tbl, names in (("memories", ("created", "updated", "deadline",
                                         "valid_from", "valid_to",
                                         "recorded_at", "last_used")),
                           ("history", ("valid_from", "valid_to",
                                        "recorded_at", "changed"))):
            for col in names:
                for (v,) in c.execute(
                        f"SELECT {col} FROM {tbl} WHERE {col} IS NOT NULL"
                        f" AND ({col} LIKE '% %' OR {col} LIKE '%+%'"
                        f" OR {col} LIKE '%Z'"
                        f" OR {col} GLOB '*-[0-9][0-9]:[0-9][0-9]'"
                        f" OR length({col})=10)"):
                    try:
                        if _norm_dt(v) != v:
                            return True
                    except Exception:
                        pass  # unparseable values are left as they are
        return False
    except sqlite3.Error as e:
        raise ValueError(f"existing database unreadable, stopped: {e}")
    finally:
        c.close()
def _ensure_migration_backup():
    global _MIGRATION_BACKUP_DONE
    if _MIGRATION_BACKUP_DONE:
        _check_sidecar_without_main()
        return None
    if _migration_needed():
        path = _verified_backup("memory_backup_premigrate")
        _MIGRATION_BACKUP_DONE = True
        return path
    return None

def _read_conn():
    """Read-only connection for pure reads. A read never creates the
    database and never migrates it: a missing, old-schema, or
    index-drifted database is an error telling the caller to run the
    explicit migrate step (or daily.py, which backs up first)."""
    if not DB.is_file():
        raise ValueError(f"memory database not found: {DB} "
                         "(run mem.py migrate or mem.py add first)")
    try:
        c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=5)
    except sqlite3.Error as e:
        raise ValueError(f"memory database unreadable: {e}")
    try:
        c.execute("PRAGMA busy_timeout=5000")
        # One snapshot for the checks and the caller's queries, so a
        # concurrent writer cannot change the data between the
        # indexed-id check and the search itself.
        c.execute("BEGIN")
        tables = {r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
        cols = {r[1] for r in c.execute("PRAGMA table_info(memories)")}
        hcols = {r[1] for r in c.execute("PRAGMA table_info(history)")}
        if (c.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION
                or not {"memories", "history", "search_misses", "relations",
                        "mem_fts"} <= tables
                or not set(COLUMNS) <= cols
                or not set(HISTORY_COLUMNS) <= hcols
                or _fts_indexed_ids(c) != {r[0] for r in c.execute(
                    "SELECT id FROM memories")}):
            c.rollback(); c.close()
            raise ValueError("memory database is not migrated yet "
                             "(run mem.py migrate or daily.py first)")
        return c
    except sqlite3.Error as e:
        c.close()
        raise ValueError(f"memory database unreadable or not migrated: {e}")

def migrate():
    """Explicit create/migrate step. Pure reads never do this."""
    c = conn()
    try:
        return c.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
    finally:
        c.close()

def conn(write=False):
    _ensure_migration_backup()
    c = sqlite3.connect(DB, timeout=5)
    c.execute("PRAGMA busy_timeout=5000")
    c.execute("BEGIN IMMEDIATE")  # serialize migration against other writers
    version = c.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        c.close()
        raise RuntimeError(
            f"memory.db schema version {version} is newer than this tool "
            f"({SCHEMA_VERSION}); update the tool instead of opening it")
    cols = ", ".join(f"{k} {v}" for k, v in COLUMNS.items())
    c.execute(f"CREATE TABLE IF NOT EXISTS memories(id INTEGER PRIMARY KEY, {cols})")
    _ensure_columns(c, "memories", COLUMNS)
    # Backfill temporal columns for rows recorded before they existed:
    # a fact is taken to be valid from, and recorded at, its creation.
    c.execute("UPDATE memories SET recorded_at=COALESCE(recorded_at, created),"
              " valid_from=COALESCE(valid_from, created)"
              " WHERE recorded_at IS NULL OR valid_from IS NULL")
    had_fts = c.execute("SELECT 1 FROM sqlite_master WHERE name='mem_fts'").fetchone()
    c.execute("CREATE VIRTUAL TABLE IF NOT EXISTS mem_fts USING fts5(summary, body, content='memories', content_rowid='id', tokenize='trigram')")
    if not had_fts or _fts_indexed_ids(c) != {r[0] for r in c.execute("SELECT id FROM memories")}:
        # Retrofit over existing rows (or unindexed drift): rebuild.
        # Same-id content drift is rebuilt by daily.py (rebuild_fts).
        c.execute("INSERT INTO mem_fts(mem_fts) VALUES('rebuild')")
    c.execute("CREATE TABLE IF NOT EXISTS search_misses(q TEXT, created TEXT)")
    old_misses = _ensure_columns(c, "search_misses", {"q": "TEXT", "created": "TEXT"})
    if "at" in old_misses:  # older local schema: search_misses(q, at)
        c.execute("UPDATE search_misses SET created=COALESCE(created, at)")
    c.execute("CREATE TABLE IF NOT EXISTS history(memory_id INTEGER, summary TEXT, body TEXT, changed TEXT)")
    old_history = _ensure_columns(c, "history", HISTORY_COLUMNS)
    if "id" in old_history:  # older local schema: history(id, body, at)
        c.execute("UPDATE history SET memory_id=COALESCE(memory_id, id)")
        if "at" in old_history:
            # at is the replacement time: it becomes changed/valid_to,
            # not recorded_at (filled from creation below).
            c.execute("UPDATE history SET changed=COALESCE(changed, at)")
    # Legacy history rows lack summary/valid interval. The old version
    # was believed from the memory's creation until it was replaced
    # (changed), so recorded_at/valid_from come from creation, not from
    # the replacement time -- otherwise asof before the replacement
    # loses the old version. Summary is not filled from the current
    # row (that is the new version's summary); it stays NULL.
    c.execute("UPDATE history SET section=COALESCE(section,(SELECT section FROM memories WHERE memories.id=history.memory_id)),"
              " recorded_at=COALESCE(recorded_at,(SELECT created FROM memories WHERE memories.id=history.memory_id), changed),"
              " valid_from=COALESCE(valid_from,(SELECT created FROM memories WHERE memories.id=history.memory_id)),"
              " valid_to=COALESCE(valid_to, changed)"
              " WHERE section IS NULL OR recorded_at IS NULL OR valid_from IS NULL OR valid_to IS NULL")
    # Multiple legacy versions of one memory form a chain: version N was
    # believed from the previous replacement (or creation) until its own
    # replacement. Backfilling every version from creation would make
    # asof before the first replacement return all versions at once.
    # Legacy rows are the ones without a summary (update() always writes
    # one); recomputing is idempotent and only writes when a value moves.
    legacy = c.execute(
        "SELECT h.rowid,h.memory_id,h.changed,h.recorded_at,h.valid_from,"
        "h.valid_to,m.created FROM history h"
        " LEFT JOIN memories m ON m.id=h.memory_id"
        " WHERE h.summary IS NULL AND h.changed IS NOT NULL"
        " ORDER BY h.memory_id,h.changed,h.rowid").fetchall()
    prev_by_memory = {}
    for rowid, mid, changed, rec, vf, vt, created in legacy:
        start = prev_by_memory.get(mid, created or changed)
        if (rec, vf, vt) != (start, start, changed):
            c.execute("UPDATE history SET recorded_at=?,valid_from=?,valid_to=?"
                      " WHERE rowid=?", (start, start, changed, rowid))
        prev_by_memory[mid] = changed
    # A current version replaced at history.changed was recorded then,
    # not at creation (legacy rows backfill recorded_at from created,
    # which would make asof return both versions for earlier times).
    c.execute("UPDATE memories SET recorded_at=(SELECT MAX(changed) FROM history"
              " WHERE history.memory_id=memories.id)"
              " WHERE EXISTS(SELECT 1 FROM history WHERE history.memory_id=memories.id"
              " AND history.changed > COALESCE(memories.recorded_at,''))")
    c.execute("CREATE TABLE IF NOT EXISTS relations(a INTEGER, b INTEGER, kind TEXT)")
    for _tbl, _cols in (("memories", ("created","updated","deadline","valid_from","valid_to","recorded_at","last_used")),
                        ("history", ("valid_from","valid_to","recorded_at","changed"))):
        for _col in _cols:
            try:
                for _rid, _v in c.execute(f"SELECT rowid,{_col} FROM {_tbl} WHERE {_col} IS NOT NULL AND ({_col} LIKE '% %' OR {_col} LIKE '%+%' OR {_col} LIKE '%Z' OR {_col} GLOB '*-[0-9][0-9]:[0-9][0-9]' OR length({_col})=10)").fetchall():
                    try: c.execute(f"UPDATE {_tbl} SET {_col}=? WHERE rowid=?", (_norm_dt(_v), _rid))
                    except Exception: pass
            except Exception: pass
    if version < SCHEMA_VERSION:
        c.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
    c.execute("UPDATE memories SET status='active' WHERE status IS NULL")
    c.execute("UPDATE memories SET resident=1 WHERE resident IS NULL")
    if write:
        # Keep the BEGIN IMMEDIATE transaction open: the caller's
        # check-and-write steps then run under the same write lock as
        # the migration, so a concurrent writer cannot slip between a
        # check (exists / still current / no successor) and the write.
        # The caller commits or rolls back and closes.
        return c
    c.commit()
    return c

def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")

def _require_text(name, value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must not be empty")
    return value

def _require_id(value):
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValueError(f"bad id: {value!r}")
    return value

def _check_interval(valid_from, valid_to):
    # Equal is a same-second close, a real shape; reversed is bad.
    if valid_from and valid_to and valid_to < valid_from:
        raise ValueError("valid_to must not be before valid_from")

def _fts_put(c, rowid, summary, body, old=None):
    if old is not None:
        # External-content FTS5 tables remove rows with the 'delete' command.
        c.execute("INSERT INTO mem_fts(mem_fts,rowid,summary,body) VALUES('delete',?,?,?)",
                  (rowid, old[0], old[1]))
    c.execute("INSERT INTO mem_fts(rowid,summary,body) VALUES(?,?,?)", (rowid, summary, body))

def _check_resident(resident, status, deadline):
    if resident not in (0, 1) or isinstance(resident, bool):
        raise ValueError(f"bad resident: {resident!r} (0 or 1)")
    if resident == 0 and (status == "waiting" or deadline):
        # A pending decision or a deadline must stay visible in the
        # resident index; lowering it would hide it from every session.
        raise ValueError("waiting / deadline memories cannot be lowered "
                         "out of the resident index")

def _insert(c, section, summary, body, now, deadline=None, source=None,
            valid_from=None, recorded_at=None, status="active",
            valid_to=None, created=None, updated=None, uses=0,
            last_used=None, keep_id=None, resident=1):
    _check_interval(valid_from or now, valid_to)
    _check_resident(resident, status, deadline)
    cols = ("id,section,summary,body,created,updated,deadline,status,source,uses,"
            "last_used,valid_from,valid_to,recorded_at,resident")
    vals = (keep_id, section, summary, body, created or now, updated or now,
            deadline, status, source, uses, last_used,
            valid_from or now, valid_to, recorded_at or now, resident)
    if keep_id is None:
        cols, vals = cols[3:], vals[1:]
    cur = c.execute(
        f"INSERT INTO memories({cols}) VALUES({','.join('?' * len(vals))})", vals)
    _fts_put(c, cur.lastrowid, summary, body)
    return cur.lastrowid

def _norm_dt(v):
    if not v:
        return v
    try:
        d = __import__("datetime").datetime.fromisoformat(v)
    except (ValueError, TypeError):
        raise ValueError(f"bad date/time: {v!r}")
    if d.tzinfo is not None:
        d = d.astimezone().replace(tzinfo=None)
    return d.isoformat(timespec="seconds")

def add(section, summary, body, deadline=None, source=None,
        valid_from=None, recorded_at=None, status="active",
        allow_secret=False, resident=1):
    _require_text("section", section); _require_text("summary", summary)
    _require_text("body", body)
    _check_secret(allow_secret, section, summary, body, source)
    if status not in ("active", "waiting", "done"):
        raise ValueError(f"bad status: {status}")
    deadline, valid_from, recorded_at = (_norm_dt(deadline), _norm_dt(valid_from),
                                         _norm_dt(recorded_at))
    c = conn(write=True)
    try:
        new_id = _insert(c, section, summary, body, _now(), deadline, source,
                         valid_from, recorded_at, status, resident=resident)
        c.commit(); return new_id
    except BaseException:
        c.rollback(); raise
    finally:
        c.close()

def update(i, summary, body, valid_from=None, allow_secret=False):
    """Replace a fact's text. The previous version is closed into history
    (valid_to = now), so `asof` before now still returns what was believed.
    A fact already closed (valid_to in the past) is not revived by update:
    add a new fact instead, or supersede a still-current one. A future
    valid_to (scheduled close) is kept as is."""
    _require_id(i); _require_text("summary", summary); _require_text("body", body)
    _check_secret(allow_secret, summary, body)
    valid_from = _norm_dt(valid_from)
    c = conn(write=True)
    try:
        return _update(c, i, summary, body, valid_from)
    finally:
        c.close()

def _update(c, i, summary, body, valid_from):
    old = c.execute("SELECT section,summary,body,valid_from,recorded_at,valid_to"
                    " FROM memories WHERE id=?", (i,)).fetchone()
    if not old:
        c.rollback(); return False
    now = _now()
    if old[5] is not None and old[5] <= now:
        c.rollback(); return False
    _check_interval(valid_from or old[3], old[5])
    c.execute("INSERT INTO history(memory_id,section,summary,body,changed,valid_from,valid_to,recorded_at)"
              " VALUES(?,?,?,?,?,?,?,?)",
              (i, old[0], old[1], old[2], now, old[3], now, old[4]))
    c.execute("UPDATE memories SET summary=?,body=?,updated=?,recorded_at=?,valid_from=?"
              " WHERE id=?",
              (summary, body, now, now, valid_from or old[3], i))
    _fts_put(c, i, summary, body, old=(old[1], old[2]))
    c.commit(); return True

def close(i, valid_to=None):
    """End a fact without deleting it: it leaves the index and current
    search, and stays readable through `asof`."""
    _require_id(i)
    end = _norm_dt(valid_to or _now()); now = _now()
    c = conn(write=True)
    try:
        cur = c.execute("UPDATE memories SET valid_to=?,"
                        "status=CASE WHEN ?<=? THEN 'done' ELSE status END,updated=?"
                        " WHERE id=? AND (valid_to IS NULL OR valid_to > ?)",
                        (end, end, now, now, i, end))
        c.commit(); return cur.rowcount > 0
    except BaseException:
        c.rollback(); raise
    finally:
        c.close()

def supersede(old_id, section, summary, body, valid_from=None,
              allow_secret=False):
    """Close an old fact and add its replacement, linked as 'supersedes'.
    The old fact must exist and still be current: a missing or already
    closed old_id raises ValueError and creates nothing."""
    _require_id(old_id); _require_text("section", section)
    _require_text("summary", summary); _require_text("body", body)
    _check_secret(allow_secret, section, summary, body)
    valid_from = _norm_dt(valid_from)
    c = conn(write=True)
    try:
        return _supersede(c, old_id, section, summary, body, valid_from)
    finally:
        c.close()

def _supersede(c, old_id, section, summary, body, valid_from):
    old = c.execute("SELECT valid_to FROM memories WHERE id=?",
                    (old_id,)).fetchone()
    if old is None:
        c.rollback(); raise ValueError(f"old id not found: {old_id}")
    now = _now()
    if old[0] is not None and old[0] <= now:
        c.rollback(); raise ValueError(f"old id already closed: {old_id}")
    if c.execute("SELECT 1 FROM relations WHERE b=? AND kind='supersedes'",
                 (old_id,)).fetchone():
        c.rollback(); raise ValueError(f"old id already superseded: {old_id}")
    start = valid_from or now
    # One transaction: a failure must not leave both facts current.
    try:
        new_id = _insert(c, section, summary, body, now,
                         valid_from=start, recorded_at=now)
        c.execute("UPDATE memories SET valid_to=?,"
                  "status=CASE WHEN ?<=? THEN 'done' ELSE status END,updated=?"
                  " WHERE id=? AND (valid_to IS NULL OR valid_to > ?)", (start, start, now, now, old_id, start))
        c.execute("INSERT INTO relations(a,b,kind) VALUES(?,?,'supersedes')",
                  (new_id, old_id))
        c.commit()
    except Exception:
        c.rollback(); raise
    return new_id

def relate(a, b, kind="supersedes"):
    """Link two existing facts without creating or closing either."""
    _require_id(a); _require_id(b)
    if a == b:
        raise ValueError("self relation")
    if kind != "supersedes":
        raise ValueError(f"unknown kind: {kind}")
    c = conn(write=True)
    try:
        return _relate(c, a, b, kind)
    finally:
        c.close()

def _relate(c, a, b, kind):
    if c.execute("SELECT 1 FROM relations WHERE b=? AND kind='supersedes'",
                 (b,)).fetchone():
        c.rollback(); raise ValueError("old id already has a successor")
    if c.execute("SELECT 1 FROM relations WHERE (a=? AND b=?) OR (a=? AND b=?)",
                 (a, b, b, a)).fetchone():
        c.rollback(); raise ValueError("relation already exists")
    seen, stack = set(), [b]
    while stack:
        x = stack.pop()
        if x == a:
            c.rollback(); raise ValueError("relation cycle")
        if x in seen:
            continue
        seen.add(x)
        stack += [r[0] for r in c.execute(
            "SELECT b FROM relations WHERE a=?", (x,)).fetchall()]
    for i in (a, b):
        if c.execute("SELECT 1 FROM memories WHERE id=?", (i,)).fetchone() is None:
            c.rollback(); raise ValueError(f"id not found: {i}")
    c.execute("INSERT INTO relations(a,b,kind) VALUES(?,?,?)", (a, b, kind))
    c.commit(); return True

def asof(t, q=None):
    """Versions believed at time T: recorded by T and valid at T.
    Current rows and closed versions in history are both considered."""
    if len(t) == 10:  # date only means the end of that day
        t += "T23:59:59"
    t = _norm_dt(t)
    c = _read_conn()
    try:
        return _asof(c, t, q)
    finally:
        c.close()

def _asof(c, t, q=None):
    rows = c.execute(
        "SELECT id,section,summary,body,valid_from,valid_to,recorded_at FROM memories"
        " WHERE recorded_at<=? AND (valid_from IS NULL OR valid_from<=?)"
        " AND (valid_to IS NULL OR valid_to>?)", (t, t, t)).fetchall()
    rows += c.execute(
        "SELECT h.memory_id,COALESCE(h.section,m.section),h.summary,h.body,"
        "h.valid_from,h.valid_to,h.recorded_at FROM history h"
        " LEFT JOIN memories m ON m.id=h.memory_id"
        " WHERE h.recorded_at IS NOT NULL AND h.recorded_at<=?"
        " AND (h.valid_from IS NULL OR h.valid_from<=?)"
        " AND (h.valid_to IS NULL OR h.valid_to>?)", (t, t, t)).fetchall()
    if q:
        rows = [r for r in rows if q in (r[2] or "") or q in (r[3] or "")]
    return sorted(rows, key=lambda r: (r[0] or 0, r[6] or ""))

def _like_escape(text):
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

def _current():
    # Local-naive "now" as a bound parameter; SQL 'now' is UTC (see above).
    now = _now()
    return ("m.status IN ('active','waiting')"
            " AND (m.valid_to IS NULL OR m.valid_to > ?)"
            " AND (m.valid_from IS NULL OR m.valid_from <= ?)", (now, now))

def _fts_vocab(c):
    c.execute("DROP TABLE IF EXISTS mem_fts_vocab_check")
    c.execute("CREATE VIRTUAL TABLE mem_fts_vocab_check"
              " USING fts5vocab(mem_fts, 'instance')")
    try:
        return set(c.execute(
            "SELECT term,doc,offset FROM mem_fts_vocab_check").fetchall())
    finally:
        c.execute("DROP TABLE mem_fts_vocab_check")

def fts_drift():
    """True when the FTS index contents differ from memories in either
    direction (missing terms or stale extra terms). MATCH-ing chunks of
    the current text only sees missing terms, so compare the indexed
    vocabulary of a snapshot copy before and after a rebuild. The real
    database is opened read-only and never rebuilt here."""
    if not DB.is_file():
        return True
    src = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=5)
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    try:
        src.execute("PRAGMA busy_timeout=5000")
        dest = sqlite3.connect(tmp.name)
        try:
            src.backup(dest)
        finally:
            dest.close()
        c = sqlite3.connect(tmp.name)
        try:
            if not c.execute("SELECT 1 FROM sqlite_master"
                             " WHERE name='mem_fts'").fetchone():
                return True
            before = _fts_vocab(c)
            c.execute("INSERT INTO mem_fts(mem_fts) VALUES('rebuild')")
            return before != _fts_vocab(c)
        finally:
            c.close()
    except sqlite3.Error:
        return True
    finally:
        src.close()
        pathlib.Path(tmp.name).unlink(missing_ok=True)

def search_fts_only(q, limit=10):
    """Pure FTS, no LIKE fallback (for comparison measurements)."""
    if len(q) < 3:
        raise ValueError("query too short to measure FTS")
    if not DB.is_file():
        raise ValueError("FTS table missing, cannot measure")
    if fts_drift():
        raise ValueError("FTS table missing or contents differ, cannot measure")
    # One read-only snapshot for the check and the query; measuring must
    # not migrate or rebuild the database it measures.
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=5)
    try:
        c.execute("PRAGMA busy_timeout=5000"); c.execute("BEGIN")
        if _fts_indexed_ids(c) != {r[0] for r in c.execute("SELECT id FROM memories")}:
            raise ValueError("FTS table missing or unindexed rows, cannot measure")
        cur, cur_params = _current()
        match = " OR ".join('"' + t.replace('"', '""') + '"' for t in q.split())
        return c.execute(
            "SELECT m.id,m.section,m.summary FROM mem_fts f JOIN memories m ON m.id=f.rowid"
            f" WHERE mem_fts MATCH ? AND {cur} ORDER BY rank LIMIT ?",
            (match, *cur_params, limit)).fetchall()
    except sqlite3.Error as e:
        raise ValueError(f"FTS measurement failed: {e}")
    finally:
        c.rollback(); c.close()

def relations_list():
    c = _read_conn()
    try:
        return c.execute("SELECT a,b,kind FROM relations ORDER BY a,b").fetchall()
    finally:
        c.close()

def search_fts(q, limit=10):
    """Full-text search over current facts only (closed facts excluded)."""
    c = _read_conn()
    try:
        return _search_fts(c, q, limit)
    finally:
        c.close()

def _search_fts(c, q, limit=10):
    rows = []
    cur, cur_params = _current()
    if len(q) >= 3:
        try:
            match = " OR ".join('"' + t.replace('"', '""') + '"' for t in q.split())
            rows = c.execute(
                "SELECT m.id,m.section,m.summary FROM mem_fts f JOIN memories m ON m.id=f.rowid"
                f" WHERE mem_fts MATCH ? AND {cur} ORDER BY rank LIMIT ?",
                (match, *cur_params, limit)).fetchall()
        except sqlite3.OperationalError:
            rows = []
    if not rows:
        like = "%" + _like_escape(q) + "%"
        rows = c.execute(
            "SELECT m.id,m.section,m.summary FROM memories m"
            f" WHERE {cur} AND (m.summary LIKE ? ESCAPE '\\' OR m.body LIKE ? ESCAPE '\\') LIMIT ?",
            (*cur_params, like, like, limit)).fetchall()
    if not rows and len(q) >= 4:
        parts = [q[i:i + 3] for i in range(0, len(q) - 2, 3)]
        cond = " OR ".join(["m.body LIKE ? ESCAPE '\\'"] * len(parts))
        score = " + ".join(["(m.body LIKE ? ESCAPE '\\')"] * len(parts))
        rows = c.execute(
            f"SELECT m.id,m.section,m.summary FROM memories m WHERE {cur}"
            f" AND ({cond}) ORDER BY ({score}) DESC LIMIT ?",
            [*cur_params] + ["%" + _like_escape(x) + "%" for x in parts] * 2 + [limit]).fetchall()
    return rows

# --- Similar search: character n-gram TF-IDF + SVD (numpy only) ---
# Measured 2026-12-31 on 103 memories: summary weighted x3, n=2..3,
# min_df=1, 64 dimensions. Hybrid (FTS first, similar fills) kept the
# original 8/8 search test and raised paraphrase cases from 10/16 to 15/16.
_sim_cache = {}
_sim_lock = threading.Lock()

def _grams(text):
    t = re.sub(r"\s+", "", (text or "").lower())
    return [t[i:i + n] for n in (2, 3) for i in range(len(t) - n + 1)]

def similar(q, limit=10, threshold=0.05):
    c = _read_conn()
    try:
        return _similar(c, q, limit, threshold)
    finally:
        c.close()

def _similar(c, q, limit=10, threshold=0.05):
    with _sim_lock:
        return _similar_locked(c, q, limit, threshold)

def _similar_locked(c, q, limit=10, threshold=0.05):
    """Return [(id, section, summary, score)] by TF-IDF+SVD similarity.
    Empty when numpy is unavailable or the query shares no n-grams."""
    try:
        import numpy as np
    except ImportError:
        return []
    # Hash the indexed text: a same-length edit inside the same second
    # must not reuse a stale cache (count/max-id/max-updated would match).
    stamp = hashlib.sha256(repr(c.execute(
        "SELECT id,summary,body,valid_from,valid_to FROM memories"
        " ORDER BY id").fetchall()).encode()).hexdigest() + _now()[:16]
    if _sim_cache.get("stamp") != stamp or _sim_cache.get("db") != str(DB):
        cur, cur_params = _current()
        docs = c.execute(
            "SELECT m.id,m.section,m.summary,m.body FROM memories m"
            f" WHERE {cur}", cur_params).fetchall()
        if not docs:
            return []
        doc_grams = [_grams(((s or "") + " ") * 3 + (b or ""))
                     for _, _, s, b in docs]
        df = Counter()
        for g in doc_grams:
            df.update(set(g))
        vocab = {g: i for i, g in enumerate(df)}
        idf = np.array([math.log((1 + len(docs)) / (1 + df[g])) + 1
                        for g in vocab])

        def vec(grams):
            v = np.zeros(len(vocab))
            for x, n in Counter(x for x in grams if x in vocab).items():
                v[vocab[x]] = (1 + math.log(n)) * idf[vocab[x]]
            return v

        X = np.array([vec(g) for g in doc_grams])
        k = min(64, min(X.shape) - 1) if min(X.shape) > 1 else 0
        if k > 0:
            U, S, Vt = np.linalg.svd(X, full_matrices=False)
            D = U[:, :k] * S[:k]
        else:
            Vt, D = None, X
        D = D / np.maximum(np.linalg.norm(D, axis=1, keepdims=True), 1e-9)
        _sim_cache.update(stamp=stamp, db=str(DB), docs=docs, vocab=vocab,
                          idf=idf, Vt=Vt, k=k, D=D, vec=vec)
    vec, Vt, k, D, docs = (_sim_cache["vec"], _sim_cache["Vt"],
                           _sim_cache["k"], _sim_cache["D"], _sim_cache["docs"])
    v = vec(_grams(q))
    if not v.any():
        return []
    qd = v @ Vt[:k].T if k > 0 else v
    norm = np.linalg.norm(qd)
    if norm == 0:
        return []
    scores = D @ (qd / norm)
    order = np.argsort(-scores)[:limit]
    return [(docs[i][0], docs[i][1], docs[i][2], float(scores[i]))
            for i in order if scores[i] > threshold]

def search_hybrid(q, limit=10):
    """FTS first, similar fills the rest; no LIKE fallback (comparison)."""
    try:
        import numpy  # noqa
    except ImportError:
        raise ValueError("similar search unavailable to measure")
    rows = list(search_fts_only(q, limit))
    seen = {r[0] for r in rows}
    for r in similar(q, limit):
        if r[0] not in seen:
            rows.append(r[:3]); seen.add(r[0])
        if len(rows) >= limit:
            break
    return rows[:limit]

def search(q, limit=10):
    _require_text("query", q)
    """FTS results first (order unchanged), similar search fills the rest,
    so an FTS hit is not pushed out of the list. Whether that keeps the
    search test green is measured with search_test.tsv, not assumed."""
    c = _read_conn()
    try:
        rows = _search_fts(c, q, limit)
        if len(rows) < limit:
            seen = {r[0] for r in rows}
            for r in _similar(c, q, limit):
                if r[0] not in seen:
                    rows.append(r[:3]); seen.add(r[0])
                if len(rows) >= limit:
                    break
        return rows
    finally:
        c.close()

def get(i, record_use=False):
    _require_id(i)
    if not record_use:
        c = _read_conn()
        try:
            return c.execute(
                "SELECT id,section,summary,body,updated FROM memories WHERE id=?",
                (i,)).fetchone()
        finally:
            c.close()
    c = conn(write=True)
    try:
        row = c.execute(
            "SELECT id,section,summary,body,updated FROM memories WHERE id=?",
            (i,)).fetchone()
        if row:
            c.execute("UPDATE memories SET uses=uses+1,last_used=? WHERE id=?",
                      (datetime.date.today().isoformat(), i))
        c.commit(); return row
    except BaseException:
        c.rollback(); raise
    finally:
        c.close()

def show(i):
    _require_id(i)
    c = _read_conn()
    try:
        return c.execute(
            "SELECT id,section,summary,body,valid_from,valid_to,recorded_at,"
            "status,deadline,resident FROM memories WHERE id=?", (i,)).fetchone()
    finally:
        c.close()

def one_line(text, limit=80):
    """One-line display form for index/search listings: newlines become
    spaces, and text longer than `limit` is cut with an ellipsis marker.
    The stored summary itself is never truncated; only the listing is,
    so write summaries to fit one line (target + state + deadline)."""
    t = " ".join((text or "").split())
    return t if len(t) <= limit else t[:limit] + "…"

def index(c=None):
    own = c is None
    c = c or _read_conn()
    try:
        # Resident tier: resident=0 rows stay out of the index and are
        # found by search only. Waiting / deadline rows are always
        # shown, even if the tier was lowered by a direct edit.
        return c.execute(
            "SELECT id,section,summary FROM memories"
            " WHERE status IN ('active','waiting')"
            " AND (valid_to IS NULL OR valid_to > ?)"
            " AND (valid_from IS NULL OR valid_from <= ?)"
            " AND (resident IS NULL OR resident=1"
            "      OR status='waiting' OR deadline IS NOT NULL)"
            " ORDER BY section,id", (_now(), _now())).fetchall()
    finally:
        if own:
            c.close()

def set_status(i, status, source=None):
    _require_id(i)
    if status not in ("active", "waiting", "done"):
        raise ValueError(f"bad status: {status}")
    _check_secret(False, source)
    c = conn(write=True)
    try:
        # Becoming waiting raises the tier back: a pending decision
        # must be visible in the resident index.
        cur = c.execute("UPDATE memories SET status=?,"
                        "resident=CASE WHEN ?='waiting' THEN 1 ELSE resident END,"
                        "source=COALESCE(?,source),updated=? WHERE id=?",
                        (status, status, source, _now(), i))
        c.commit(); return cur.rowcount > 0
    except BaseException:
        c.rollback(); raise
    finally:
        c.close()

def set_resident(i, resident):
    """Set the resident index tier (1 shown, 0 search-only).

    Lowering a waiting or deadline-bearing memory is refused, so a
    pending decision or deadline cannot be hidden from the index.
    Search is unaffected either way: lowered rows stay searchable."""
    _require_id(i)
    if resident not in (0, 1) or isinstance(resident, bool):
        raise ValueError(f"bad resident: {resident!r} (0 or 1)")
    c = conn(write=True)
    try:
        row = c.execute("SELECT status,deadline FROM memories WHERE id=?",
                        (i,)).fetchone()
        if row is None:
            c.rollback(); return False
        _check_resident(resident, row[0], row[1])
        c.execute("UPDATE memories SET resident=?,updated=? WHERE id=?",
                  (resident, _now(), i))
        c.commit(); return True
    except BaseException:
        c.rollback(); raise
    finally:
        c.close()

def touch(i):
    _require_id(i)
    c = conn(write=True)
    try:
        c.execute("UPDATE memories SET uses=uses+1,last_used=? WHERE id=?",
                  (datetime.date.today().isoformat(), i))
        c.commit()
    except BaseException:
        c.rollback(); raise
    finally:
        c.close()

def rebuild_fts(c=None):
    """Rebuild the FTS index from the content table. Catches same-id
    content drift that the indexed-id check cannot see; daily.py runs
    this once a day (cheap at personal scale). With a caller connection
    the rebuild joins the caller's transaction (no commit here)."""
    own = c is None
    c = c or conn(write=True)
    try:
        c.execute("INSERT INTO mem_fts(mem_fts) VALUES('rebuild')")
        if own:
            c.commit()
    except BaseException:
        if own:
            c.rollback()
        raise
    finally:
        if own:
            c.close()

def reorg(c=None):
    own = c is None
    c = c or conn(write=True); now = _now()
    # waiting is a decision pending: a passed deadline is reported, not
    # auto-completed. Only an ended fact (valid_to passed) closes it.
    overdue_waiting = [r[0] for r in c.execute(
        "SELECT id FROM memories WHERE status='waiting'"
        " AND deadline IS NOT NULL AND deadline < ?"
        " AND (valid_to IS NULL OR valid_to > ?)",
        (datetime.date.today().isoformat(), now))]
    if overdue_waiting:
        print("waiting past deadline (not completed):", overdue_waiting)
    ids = [r[0] for r in c.execute(
        "SELECT id FROM memories WHERE status IN ('active','waiting') AND"
        " ((status='active' AND deadline IS NOT NULL AND deadline < ?)"
        "  OR (valid_to IS NOT NULL AND valid_to <= ?))",
        (datetime.date.today().isoformat(), now))]
    for i in ids:
        c.execute("UPDATE memories SET status='done',updated=? WHERE id=?", (now, i))
    if own:
        c.commit()
    unknown = c.execute("SELECT id,status FROM memories WHERE status IS NULL OR status NOT IN ('active','waiting','done')").fetchall()
    if unknown:
        print("unknown status (not expired):", unknown)
    if ids:
        print("expired to done:", ids)
    counts = c.execute(
        "SELECT status,COUNT(*) FROM memories GROUP BY status").fetchall()
    if own:
        c.close()
    return counts

def search_logged(q, limit=10):
    _require_text("query", q)
    c = _read_conn()
    try:
        rows = _search_fts(c, q, limit)
        fts_hit = bool(rows)
        if len(rows) < limit:
            seen = {r[0] for r in rows}
            for r in _similar(c, q, limit):
                if r[0] not in seen:
                    rows.append(r[:3]); seen.add(r[0])
                if len(rows) >= limit:
                    break
    finally:
        c.close()
    # A miss means full-text search found nothing, even if similar search
    # filled the list: that is the signal that wording needs absorbing.
    if not fts_hit and not _looks_secret(q):
        c = conn(write=True)
        try:
            c.execute("INSERT INTO search_misses(q,created) VALUES(?,?)",
                      (q, _now()))
            c.commit()
        except BaseException:
            c.rollback(); raise
        finally:
            c.close()
    return rows

def overdue_waiting():
    """Waiting past deadline: reported for a decision, never completed
    by the machine. Audit classification keeps these separate."""
    c = _read_conn()
    try:
        return [r[0] for r in c.execute(
            "SELECT id FROM memories WHERE status='waiting'"
            " AND deadline IS NOT NULL AND deadline < ?"
            " AND (valid_to IS NULL OR valid_to > ?) ORDER BY id",
            (datetime.date.today().isoformat(), _now()))]
    finally:
        c.close()

_EXPORT_FIELDS = ("id", "section", "summary", "body", "created", "updated",
                  "deadline", "status", "source", "uses", "last_used",
                  "valid_from", "valid_to", "recorded_at", "resident")
def export_rows():
    """All migration rows: memories, history, relations, search_misses.

    Memory rows keep the plain field shape; the other rows carry a
    "_type" marker so import can tell them apart and remap ids.
    Search misses are part of the stored content (their counts drive
    index wording), so migration carries them too instead of
    silently dropping them.
    """
    c = _read_conn()
    try:
        rows = [dict(zip(_EXPORT_FIELDS, r)) for r in c.execute(
            f"SELECT {','.join(_EXPORT_FIELDS)} FROM memories ORDER BY id")]
        hfields = ("memory_id", "section", "summary", "body", "changed",
                   "valid_from", "valid_to", "recorded_at")
        rows += [dict(_type="history", **dict(zip(hfields, r)))
                 for r in c.execute(
                     f"SELECT {','.join(hfields)} FROM history"
                     " ORDER BY memory_id, recorded_at, changed")]
        rows += [{"_type": "relation", "a": a, "b": b, "kind": kind}
                 for a, b, kind in c.execute(
                     "SELECT a,b,kind FROM relations ORDER BY a,b")]
        rows += [{"_type": "miss", "q": q, "created": created}
                 for q, created in c.execute(
                     "SELECT q,created FROM search_misses"
                     " ORDER BY created,q")]
        return rows
    finally:
        c.close()

# Import target invariant: import writes only into an empty
# database -- no file, a zero-byte file, or the current schema with
# every table empty and no other user objects. Merging into existing
# data (id remapping against existing rows, relation validation
# against existing relations, a pre-import backup of whatever was
# there) is unsupported: those promises kept failing on the next
# shape of "existing". An existing database is left untouched and
# the caller points MEMORY_DB at a new file instead.
_IMPORT_KNOWN_OBJECTS = {
    "memories", "history", "relations", "search_misses",
    "mem_fts", "mem_fts_data", "mem_fts_idx", "mem_fts_docsize",
    "mem_fts_config", "sqlite_sequence"}
def _require_empty_import_target():
    _check_sidecar_without_main()
    if not DB.exists():
        return
    if not DB.is_file():
        raise ValueError(f"import target is not a file: {DB}")
    if DB.stat().st_size == 0:
        return
    try:
        c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=5)
        try:
            c.execute("PRAGMA busy_timeout=5000"); c.execute("BEGIN")
            version = c.execute("PRAGMA user_version").fetchone()[0]
            objects = {r[0] for r in c.execute(
                "SELECT name FROM sqlite_master"
                " WHERE name NOT LIKE 'sqlite_autoindex%'")}
            counts = {}
            for tbl in ("memories", "history", "relations",
                        "search_misses"):
                if tbl in objects:
                    counts[tbl] = c.execute(
                        f'SELECT COUNT(*) FROM "{tbl}"').fetchone()[0]
        finally:
            c.close()
    except sqlite3.Error as e:
        raise ValueError(f"existing database unreadable, stopped: {e}")
    if version != SCHEMA_VERSION or not {
            "memories", "history", "relations", "search_misses",
            "mem_fts"} <= objects \
            or objects - _IMPORT_KNOWN_OBJECTS \
            or any(counts.values()):
        raise ValueError(
            "import target is not an empty database: import only "
            "writes into an empty database (no file, zero bytes, or "
            "current schema with every table empty); merging into "
            "existing data is unsupported, so point MEMORY_DB at a "
            "new file and leave the existing database untouched")

def import_rows(rows, allow_secret=False):
    """Import exported/existing memories preserving every field.

    The target must be an empty database (see
    _require_empty_import_target); merging into existing data is
    unsupported and refused before anything is written. All rows are
    validated first and inserted in one transaction, so a bad row
    imports nothing. An id present in a row is kept as-is; rows
    without an id are assigned one after the id-carrying rows, so an
    assigned id cannot collide with a kept one. History and relation
    rows ("_type" marker) are remapped through the old->new id
    mapping in the same transaction, so waiting, history, relations,
    and search misses all survive migration. A field that is present
    but invalid (an empty-string date, uses=false, status="") is
    rejected instead of being silently replaced by a default, which
    would change the content being reconciled; only a missing/None
    field takes the legacy default.
    Returns [(old_id, new_id), ...] for reconciliation.
    """
    prepared, history_rows, relation_rows, miss_rows = [], [], [], []
    def import_dt(n, row, f):
        v = row.get(f)
        if v is None:
            return None
        if not isinstance(v, str) or not v.strip():
            raise ValueError(f"import row {n} bad {f}: {v!r}")
        return _norm_dt(v)
    for n, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"import row {n} is not an object")
        kind = row.get("_type")
        if kind == "history":
            unknown = set(row) - {"_type", "memory_id", "section", "summary",
                                  "body", "changed", "valid_from",
                                  "valid_to", "recorded_at"}
            if unknown:
                raise ValueError(f"import row {n} unknown fields: {sorted(unknown)}")
            _require_id(row.get("memory_id"))
            for f in ("section", "summary"):
                if row.get(f) is not None and not isinstance(row.get(f), str):
                    raise ValueError(f"import row {n} history {f} is not text")
            _require_text(f"import row {n} body", row.get("body"))
            _check_secret(allow_secret, row.get("section"),
                          row.get("summary"), row.get("body"))
            dates = {f: import_dt(n, row, f) for f in
                     ("changed", "valid_from", "valid_to", "recorded_at")}
            # A version closed in the same second it was recorded has
            # valid_to == valid_from; that is a real history shape.
            if dates["valid_from"] and dates["valid_to"] and \
                    dates["valid_to"] < dates["valid_from"]:
                raise ValueError(f"import row {n} history interval reversed")
            history_rows.append((row, dates))
            continue
        if kind == "relation":
            unknown = set(row) - {"_type", "a", "b", "kind"}
            if unknown or row.get("kind") != "supersedes":
                raise ValueError(f"import row {n} bad relation")
            _require_id(row.get("a")); _require_id(row.get("b"))
            if row["a"] == row["b"]:
                raise ValueError(f"import row {n} relation to itself")
            relation_rows.append(row)
            continue
        if kind == "miss":
            unknown = set(row) - {"_type", "q", "created"}
            if unknown:
                raise ValueError(f"import row {n} unknown fields: {sorted(unknown)}")
            _require_text(f"import row {n} q", row.get("q"))
            _check_secret(allow_secret, row.get("q"))
            miss_rows.append((row["q"], import_dt(n, row, "created")))
            continue
        if kind is not None:
            raise ValueError(f"import row {n} unknown _type: {kind}")
        unknown = set(row) - set(_EXPORT_FIELDS)
        if unknown:
            raise ValueError(f"import row {n} has unknown fields: {sorted(unknown)}")
        for f in ("section", "summary", "body"):
            _require_text(f"import row {n} {f}", row.get(f))
        if row.get("source") is not None and not isinstance(row.get("source"), str):
            raise ValueError(f"import row {n} source is not text")
        status = row.get("status")
        if status is None:
            status = "active"
        if status not in ("active", "waiting", "done"):
            raise ValueError(f"import row {n} bad status: {status}")
        _check_secret(allow_secret, row.get("section"), row.get("summary"),
                      row.get("body"), row.get("source"))
        dates = {f: import_dt(n, row, f) for f in
                 ("created", "updated", "deadline", "last_used",
                  "valid_from", "valid_to", "recorded_at")}
        # Same-second close (valid_to == valid_from) is a real shape
        # from supersede/close; only a reversed interval is bad data.
        if dates["valid_from"] and dates["valid_to"] and \
                dates["valid_to"] < dates["valid_from"]:
            raise ValueError(f"import row {n} valid interval reversed")
        uses = row.get("uses")
        if uses is None:
            uses = 0
        if not isinstance(uses, int) or isinstance(uses, bool) or uses < 0:
            raise ValueError(f"import row {n} bad uses: {uses!r}")
        resident = row.get("resident")
        if resident is None:
            resident = 1  # export from before the tier existed
        try:
            _check_resident(resident, status, dates["deadline"])
        except ValueError as e:
            raise ValueError(f"import row {n} {e}")
        old_id = row.get("id")
        if old_id is not None:
            _require_id(old_id)
        prepared.append((old_id, row, status, dates, uses, resident))
    if len({p[0] for p in prepared if p[0] is not None}) != \
            sum(1 for p in prepared if p[0] is not None):
        raise ValueError("import rows have duplicate ids")
    known_old = {p[0] for p in prepared if p[0] is not None}
    for row, _dates in history_rows:
        if row["memory_id"] not in known_old:
            raise ValueError("import history references unknown memory id")
    seen_rel, successors = set(), set()
    for row in relation_rows:
        if row["a"] not in known_old or row["b"] not in known_old:
            raise ValueError("import relation references unknown memory id")
        key = (row["a"], row["b"], row["kind"])
        if key in seen_rel or (row["b"], row["a"], row["kind"]) in seen_rel:
            raise ValueError("import relation duplicated or reversed")
        if row["b"] in successors:
            raise ValueError("import relation gives a second successor")
        seen_rel.add(key); successors.add(row["b"])
    graph = {}
    for row in relation_rows:
        graph.setdefault(row["a"], []).append(row["b"])
    for start in graph:
        seen, stack = set(), list(graph[start])
        while stack:
            x = stack.pop()
            if x == start:
                raise ValueError("import relation cycle")
            if x not in seen:
                seen.add(x); stack += graph.get(x, [])
    _require_empty_import_target()
    c = conn(write=True)
    try:
        # Re-check inside the write transaction: another writer may
        # have filled the target between the check above and here.
        if any(c.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()[0]
               for tbl in ("memories", "history", "relations",
                           "search_misses")):
            raise ValueError(
                "import target is not an empty database: merging "
                "into existing data is unsupported")
        mapping_by_index, by_old = {}, {}
        # Id-carrying rows first, so an auto-assigned id can never
        # collide with a kept id later in the file.
        order = sorted(range(len(prepared)),
                       key=lambda i: prepared[i][0] is None)
        for i in order:
            old_id, row, status, dates, uses, resident = prepared[i]
            new_id = _insert(
                c, row["section"], row["summary"], row["body"], _now(),
                deadline=dates["deadline"], source=row.get("source"),
                valid_from=dates["valid_from"],
                recorded_at=dates["recorded_at"], status=status,
                valid_to=dates["valid_to"], created=dates["created"],
                updated=dates["updated"], uses=uses,
                last_used=dates["last_used"], keep_id=old_id,
                resident=resident)
            mapping_by_index[i] = (old_id, new_id)
            if old_id is not None:
                by_old[old_id] = new_id
        mapping = [mapping_by_index[i] for i in range(len(prepared))]
        for row, dates in history_rows:
            c.execute(
                "INSERT INTO history(memory_id,section,summary,body,changed,"
                "valid_from,valid_to,recorded_at) VALUES(?,?,?,?,?,?,?,?)",
                (by_old[row["memory_id"]], row.get("section"),
                 row.get("summary"), row["body"], dates["changed"],
                 dates["valid_from"], dates["valid_to"],
                 dates["recorded_at"]))
        for row in relation_rows:
            c.execute("INSERT INTO relations(a,b,kind) VALUES(?,?,?)",
                      (by_old[row["a"]], by_old[row["b"]],
                       "supersedes"))
        for q, created in miss_rows:
            c.execute("INSERT INTO search_misses(q,created) VALUES(?,?)",
                      (q, created))
        c.commit(); return mapping
    except BaseException:
        c.rollback(); raise
    finally:
        c.close()

def misses():
    c = _read_conn()
    try:
        return c.execute(
            "SELECT q,COUNT(*) FROM search_misses GROUP BY q"
            " ORDER BY 2 DESC").fetchall()
    finally:
        c.close()

if __name__ == "__main__":
    # Exit codes: 0 ok, 1 not found / bad value, 2 usage error.
    try:
        cmd = sys.argv[1] if len(sys.argv) > 1 else "index"
        if cmd == "search":
            for r in search_logged(sys.argv[2]):
                print(r[0], r[1], one_line(r[2], 100))
        elif cmd == "similar":
            for r in similar(sys.argv[2]):
                print(r[0], r[1], f"{r[3]:.3f}", one_line(r[2], 100))
        elif cmd == "get":
            r = get(int(sys.argv[2]), record_use="--no-touch" not in sys.argv[3:])
            if r:
                print(r[3])
            else:
                print("not found", file=sys.stderr); sys.exit(1)
        elif cmd == "show":
            r = show(int(sys.argv[2]))
            if r:
                print(f"id={r[0]} section={r[1]} status={r[7]} deadline={r[8]} resident={r[9]}")
                print(f"valid_from={r[4]} valid_to={r[5]} recorded_at={r[6]}")
                print(r[2]); print(r[3])
            else:
                print("not found", file=sys.stderr); sys.exit(1)
        elif cmd == "add":
            args, opts = sys.argv[2:], {}
            if "--allow-secret" in args:
                opts["allow_secret"] = True; args.remove("--allow-secret")
            for flag in ("--status", "--source", "--resident"):
                if flag in args:
                    j = args.index(flag); opts[flag[2:]] = args[j + 1]; del args[j:j + 2]
            if "resident" in opts:
                opts["resident"] = int(opts["resident"])
            print(add(args[0], args[1], args[2],
                      deadline=args[3] if len(args) > 3 else None, **opts))
        elif cmd == "status":
            src = sys.argv[5] if len(sys.argv) > 5 and sys.argv[4] == "--source" else None
            if set_status(int(sys.argv[2]), sys.argv[3], src):
                print("updated")
            else:
                print("not found", file=sys.stderr); sys.exit(1)
        elif cmd == "resident":
            if set_resident(int(sys.argv[2]), int(sys.argv[3])):
                print("updated")
            else:
                print("not found", file=sys.stderr); sys.exit(1)
        elif cmd == "update":
            args = [a for a in sys.argv[2:] if a != "--allow-secret"]
            if update(int(args[0]), args[1], args[2],
                      allow_secret="--allow-secret" in sys.argv[2:]):
                print("updated")
            else:
                print("not found or closed", file=sys.stderr); sys.exit(1)
        elif cmd == "supersede":
            args = [a for a in sys.argv[2:] if a != "--allow-secret"]
            print(supersede(int(args[0]), args[1], args[2], args[3],
                            allow_secret="--allow-secret" in sys.argv[2:]))
        elif cmd == "relate":
            relate(int(sys.argv[2]), int(sys.argv[3]),
                   sys.argv[4] if len(sys.argv) > 4 else "supersedes")
            print("related")
        elif cmd == "relations":
            for r in relations_list():
                print(r[0], r[1], r[2])
        elif cmd == "close":
            if close(int(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else None):
                print("scheduled to close" if len(sys.argv) > 3 and _norm_dt(sys.argv[3]) > _now() else "closed")
            else:
                print("not found", file=sys.stderr); sys.exit(1)
        elif cmd == "asof":
            for r in asof(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None):
                print(r[0], r[1], f"valid={r[4]}..{r[5]} recorded={r[6]}", one_line(r[2]))
        elif cmd == "index":
            for r in index():
                print(f"- [{r[0]}] {r[1]}: {one_line(r[2])}")
        elif cmd == "count":
            _c = _read_conn()
            try:
                print(_c.execute("SELECT COUNT(*) FROM memories").fetchone()[0])
            finally:
                _c.close()
        elif cmd == "misses":
            for q, n in misses():
                print(n, q)
        elif cmd == "reorg":
            print(reorg())
        elif cmd == "waiting":
            for i in overdue_waiting():
                print(i)
        elif cmd == "migrate":
            print(f"migrated: {migrate()} memories")
        elif cmd == "export":
            text = "".join(json.dumps(r, ensure_ascii=False) + "\n"
                           for r in export_rows())
            if len(sys.argv) > 2:
                # Never overwrite: an existing path (a symlink counts,
                # dangling or not) is refused, so a previous export --
                # the migration copy -- cannot be destroyed by
                # re-running export, and no symlink is followed onto
                # an unrelated file. The new file is written beside
                # the target, owner-only and fsynced, then linked into
                # place exclusively: it appears complete or not at
                # all, and a file created meanwhile is not replaced.
                out = pathlib.Path(sys.argv[2])
                # The export is a personal record under a decidable
                # name: only a .jsonl path is covered by .gitignore
                # and the doctor personal-record patterns, so any
                # other name is refused before anything is created.
                if not out.name.endswith(".jsonl"):
                    raise ValueError(
                        f"export target must end in .jsonl: {out} "
                        "(other names are unsupported)")
                if os.path.lexists(out):
                    raise ValueError(
                        f"export target already exists: {out} "
                        "(export never overwrites; choose a new path)")
                fd, tmp_name = tempfile.mkstemp(
                    dir=out.parent, prefix=f".{out.name}.", suffix=".tmp")
                try:
                    os.fchmod(fd, 0o600)
                    with os.fdopen(fd, "w", encoding="utf-8") as f:
                        f.write(text); f.flush(); os.fsync(f.fileno())
                    try:
                        os.link(tmp_name, out)
                    except FileExistsError:
                        raise ValueError(
                            f"export target already exists: {out} "
                            "(export never overwrites; choose a new "
                            "path)")
                    pathlib.Path(tmp_name).unlink()
                    dir_fd = os.open(out.parent, os.O_DIRECTORY)
                    try:
                        os.fsync(dir_fd)
                    finally:
                        os.close(dir_fd)
                except BaseException:
                    pathlib.Path(tmp_name).unlink(missing_ok=True)
                    raise
            else:
                sys.stdout.write(text)
        elif cmd == "import":
            rows = [json.loads(line) for line in
                    pathlib.Path(sys.argv[2]).read_text(encoding="utf-8").splitlines()
                    if line.strip()]
            _mapping = import_rows(
                rows, allow_secret="--allow-secret" in sys.argv[3:])
            for old_id, new_id in _mapping:
                print(f"{old_id}\t{new_id}")
        else:
            print(__doc__, file=sys.stderr); sys.exit(2)
    except IndexError:
        print("error: missing argument", file=sys.stderr); sys.exit(2)
    except (ValueError, RuntimeError, sqlite3.Error) as e:
        print(f"error: {e}", file=sys.stderr); sys.exit(1)

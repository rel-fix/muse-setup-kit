#!/usr/bin/env python3
"""Daily memory reorg: backup, expire past-deadline memories, rebuild the index.

Run once a day from cron or a systemd timer. Reuses mem.py for the
connection (including schema migration), reorg and index generation,
so the daily path cannot drift from the tool. The backup uses the
SQLite backup API, which stays consistent during writes and in WAL
mode, and is verified readable before anything else changes. A
database newer than the tool stops before anything is touched. An
exclusive flock on a lock file next to the database keeps two daily
runs from overlapping; the file itself may remain, but only a held
lock blocks a run, so a crashed run does not wedge the next day.
Reorg, FTS rebuild
and index-row generation run in one write transaction on one
connection, so a concurrent writer cannot slip between them. Backups
are written under a temporary name and linked into place only when
complete, so a crash never leaves a partial file that pruning counts
as a generation.

Paths: database is $MEMORY_DB or memory.db next to this script.
Index output is $MEMORY_INDEX or MEMORY_index.md next to this script.
"""
import sqlite3, pathlib, datetime, os, sys, shutil, re, fcntl
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import mem as mem_tool

base = pathlib.Path(__file__).parent
db = pathlib.Path(os.environ.get("MEMORY_DB", base / "memory.db"))
index_path = pathlib.Path(os.environ.get("MEMORY_INDEX", base / "MEMORY_index.md"))
mem_tool.DB = db

if not db.is_file():
    print(f"database not found: {db} (add a memory first with mem.py add)")
    sys.exit(1)
if not index_path.parent.is_dir():
    print(f"index folder not found: {index_path.parent}", file=sys.stderr)
    sys.exit(1)

lock = db.with_name(db.name + ".daily.lock")
lock_fd = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
try:
    fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    print(f"daily already running: {lock}", file=sys.stderr)
    os.close(lock_fd)
    sys.exit(1)
os.ftruncate(lock_fd, 0)
os.write(lock_fd, f"{os.getpid()} {datetime.datetime.now().isoformat()}\n".encode())
# lock_fd stays open (and locked) until the finally below.
try:
    # Version check before backup pruning or any other change.
    probe = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
    probe.execute("PRAGMA busy_timeout=5000")
    version = probe.execute("PRAGMA user_version").fetchone()[0]
    probe.close()
    if version > mem_tool.SCHEMA_VERSION:
        print(f"database schema version {version} is newer than this tool "
              f"({mem_tool.SCHEMA_VERSION}); update the tool first", file=sys.stderr)
        sys.exit(1)

    # Back up before migration, so the copy is the pre-migration state.
    # The name is unique per run and created exclusively, so a same-day
    # rerun or a hand-placed file is never overwritten.
    stamp = f"{datetime.datetime.now():%Y%m%d%H%M%S%f}-{os.getpid()}"
    backup_path = db.with_name(f"memory_backup_{stamp}.db")
    backup_tmp = db.with_name(f".memory_backup_{stamp}.tmp")
    raw = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
    raw.execute("PRAGMA busy_timeout=5000")
    # One read snapshot for the counts/schema the backup is verified
    # against (every user table, not just memories).
    raw.execute("BEGIN")
    _tables = [r[0] for r in raw.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
        " AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    _counts = {t: raw.execute(
        'SELECT COUNT(*) FROM "' + t.replace('"', '""') + '"'
    ).fetchone()[0] for t in _tables}
    _schema = raw.execute(
        "SELECT type,name,sql FROM sqlite_master ORDER BY type,name"
    ).fetchall()
    os.close(os.open(backup_tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    dest = sqlite3.connect(f"file:{backup_tmp}?mode=rw", uri=True)
    try:
        raw.backup(dest)
    except BaseException:
        dest.close(); raw.close()
        backup_tmp.unlink(missing_ok=True)  # do not keep a partial backup
        raise
    dest.close(); raw.close()
    check = sqlite3.connect(f"file:{backup_tmp}?mode=ro", uri=True)
    try:
        _check_tables = [r[0] for r in check.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
            " AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        _check_counts = {t: check.execute(
            'SELECT COUNT(*) FROM "' + t.replace('"', '""') + '"'
        ).fetchone()[0] for t in _check_tables}
        if _check_counts != _counts or check.execute(
                "SELECT type,name,sql FROM sqlite_master"
                " ORDER BY type,name").fetchall() != _schema:
            print("backup does not match source, stopping", file=sys.stderr)
            backup_tmp.unlink(missing_ok=True)
            sys.exit(1)
        if check.execute("PRAGMA user_version").fetchone()[0] > mem_tool.SCHEMA_VERSION:
            print("backup schema is newer than this tool, stopping",
                  file=sys.stderr)
            backup_tmp.unlink(missing_ok=True)
            sys.exit(1)
        if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            print(f"backup failed integrity check, stopping: {backup_tmp}",
                  file=sys.stderr)
            backup_tmp.unlink(missing_ok=True)
            sys.exit(1)
    except sqlite3.Error as e:
        print(f"backup is not readable, stopping: {backup_tmp}: {e}", file=sys.stderr)
        backup_tmp.unlink(missing_ok=True)
        sys.exit(1)
    finally:
        check.close()
    with open(backup_tmp, "rb") as f:
        os.fsync(f.fileno())
    os.link(backup_tmp, backup_path)  # exclusive: never overwrite a backup
    backup_tmp.unlink()
    # This verified copy is also the pre-migration backup for the
    # migration conn() runs below; do not make a second one.
    mem_tool._MIGRATION_BACKUP_DONE = True
    dir_fd = os.open(db.parent, os.O_DIRECTORY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)

    # One write transaction for migration + reorg + rebuild + index
    # rows: a writer cannot commit between the expiry pass and the
    # index snapshot.
    c = mem_tool.conn(write=True)
    try:
        counts = mem_tool.reorg(c)
        mem_tool.rebuild_fts(c)  # same-id drift the id check cannot see
        rows = mem_tool.index(c)
        c.commit()
    except BaseException:
        c.rollback(); raise
    finally:
        c.close()
    lines = [f"# {index_path.name}", "",
             "記憶の本体はSQLite。ここには常駐目次に出す分の検索IDと1行の説明だけを置く"
             "（段階を下げた分は検索で引く。waitingと期限付きは下げられない）。"
             f"本文は `python3 {base / 'mem.py'} get <id>` で読む。", ""]
    cur = ""
    for i, sec, summary in rows:
        if sec != cur:
            cur = sec; lines.append(f"## {sec}")
        lines.append(f"- [{i}] {mem_tool.one_line(summary)}")
    if sum(1 for l in lines if l.startswith("- [")) != len(rows):
        print("index line count does not match database, stopping", file=sys.stderr)
        sys.exit(1)
    tmp = index_path.with_name(f".{index_path.name}.{stamp}.tmp")
    with open(tmp, "x", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
        f.flush(); os.fsync(f.fileno())
    try:
        if index_path.is_file():
            # Copy, do not move: the index stays present until the atomic
            # replace below, so there is no window without an index. The
            # copy is linked into place only when complete.
            bak = index_path.with_name(f"{index_path.name}.{stamp}.bak")
            bak_tmp = index_path.with_name(f".{index_path.name}.{stamp}.bak.tmp")
            with open(index_path, "rb") as src, open(bak_tmp, "xb") as dst:
                shutil.copyfileobj(src, dst)
                dst.flush(); os.fsync(dst.fileno())
            os.link(bak_tmp, bak); bak_tmp.unlink()
        tmp.replace(index_path)  # atomic: a stop mid-write keeps the old index
        dir_fd = os.open(index_path.parent, os.O_DIRECTORY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
        # Prune index backups only after the replace succeeded.
        own = [p for p in index_path.parent.glob(index_path.name + ".*.bak")
               if re.fullmatch(re.escape(index_path.name) + r"\.\d{20}-\d+\.bak", p.name)]
        for old in sorted(own)[:-7]:
            old.unlink()
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    # Prune only this tool's own dated backups, after reorg succeeded.
    own_backups = [p for p in db.parent.glob("memory_backup_*.db")
                   if re.fullmatch(r"memory_backup_\d{20}-\d+\.db", p.name)]
    for old in sorted(own_backups)[:-7]:
        old.unlink()
    print("done", counts)
finally:
    os.close(lock_fd)  # releases the flock; the lock file may remain

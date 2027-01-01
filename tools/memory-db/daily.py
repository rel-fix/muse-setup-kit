#!/usr/bin/env python3
"""Daily memory reorg: backup, expire past-deadline memories, rebuild the index.

Run once a day from cron or a systemd timer. Reuses mem.py for the
connection (including schema migration), reorg and index generation,
so the daily path cannot drift from the tool. The backup uses the
SQLite backup API, which stays consistent during writes and in WAL
mode, and is verified readable before anything else changes. A
database newer than the tool stops before anything is touched. A lock
file next to the database keeps two daily runs from overlapping; a
leftover lock is reported, never silently removed.

Paths: database is $MEMORY_DB or memory.db next to this script.
Index output is $MEMORY_INDEX or MEMORY_index.md next to this script.
"""
import sqlite3, pathlib, datetime, os, sys, shutil, re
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
try:
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
except FileExistsError:
    print(f"daily already running or lock left over: {lock} "
          "(check no daily is running, then remove it by hand)", file=sys.stderr)
    sys.exit(1)
os.write(fd, f"{os.getpid()} {datetime.datetime.now().isoformat()}\n".encode())
os.close(fd)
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
    raw = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
    raw.execute("PRAGMA busy_timeout=5000")
    os.close(os.open(backup_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    dest = sqlite3.connect(f"file:{backup_path}?mode=rw", uri=True)
    try:
        raw.backup(dest)
    except BaseException:
        dest.close(); raw.close()
        backup_path.unlink(missing_ok=True)  # do not keep a partial backup
        raise
    dest.close(); raw.close()
    check = sqlite3.connect(f"file:{backup_path}?mode=ro", uri=True)
    try:
        check.execute("SELECT count(*) FROM memories").fetchone()
    except sqlite3.Error as e:
        print(f"backup is not readable, stopping: {backup_path}: {e}", file=sys.stderr)
        sys.exit(1)
    finally:
        check.close()

    c = mem_tool.conn()  # migrates old schemas in place
    counts = mem_tool.reorg()
    mem_tool.rebuild_fts()  # same-id content drift the id check cannot see
    rows = mem_tool.index()
    lines = ["# MEMORY.md", "",
             "記憶の本体はSQLite。ここには検索IDと1行の説明だけを置く。"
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
    try:
        if index_path.is_file():
            # Copy, do not move: the index stays present until the atomic
            # replace below, so there is no window without an index.
            bak = index_path.with_name(f"{index_path.name}.{stamp}.bak")
            with open(index_path, "rb") as src, open(bak, "xb") as dst:
                shutil.copyfileobj(src, dst)
            own = [p for p in index_path.parent.glob(index_path.name + ".*.bak")
                   if re.fullmatch(re.escape(index_path.name) + r"\.\d{20}-\d+\.bak", p.name)]
            for old in sorted(own)[:-7]:
                old.unlink()
        tmp.replace(index_path)  # atomic: a stop mid-write keeps the old index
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
    lock.unlink(missing_ok=True)

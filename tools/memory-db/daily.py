#!/usr/bin/env python3
"""Daily memory reorg: backup, expire past-deadline memories, rebuild the index.

Run once a day from cron or a systemd timer. Reuses mem.py for the
connection (including schema migration), reorg and index generation,
so the daily path cannot drift from the tool. The backup uses the
SQLite backup API, which stays consistent during writes and in WAL
mode. A database newer than the tool stops before anything is touched.

Paths: database is $MEMORY_DB or memory.db next to this script.
Index output is $MEMORY_INDEX or MEMORY_index.md next to this script.
"""
import sqlite3, pathlib, datetime, os, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import mem as mem_tool

base = pathlib.Path(__file__).parent
db = pathlib.Path(os.environ.get("MEMORY_DB", base / "memory.db"))
index_path = pathlib.Path(os.environ.get("MEMORY_INDEX", base / "MEMORY_index.md"))
mem_tool.DB = db

if not db.exists():
    print(f"database not found: {db} (add a memory first with mem.py add)")
    sys.exit(1)

# Version check before backup pruning or any other change.
probe = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
version = probe.execute("PRAGMA user_version").fetchone()[0]
probe.close()
if version > mem_tool.SCHEMA_VERSION:
    print(f"database schema version {version} is newer than this tool "
          f"({mem_tool.SCHEMA_VERSION}); update the tool first", file=sys.stderr)
    sys.exit(1)

# Back up before migration, so the copy is the pre-migration state.
raw = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
backup_path = db.with_name(f"memory_backup_{datetime.date.today()}.db")
dest = sqlite3.connect(backup_path)
raw.backup(dest)
dest.close(); raw.close()
c = mem_tool.conn()  # migrates old schemas in place
counts = mem_tool.reorg()
lines = ["# MEMORY.md", "",
         "記憶の本体はSQLite。ここには検索IDと1行の説明だけを置く。"
         f"本文は `python3 {base / 'mem.py'} get <id>` で読む。", ""]
cur = ""
for i, sec, summary in mem_tool.index():
    if sec != cur:
        cur = sec; lines.append(f"## {sec}")
    lines.append(f"- [{i}] {mem_tool.one_line(summary)}")
tmp = index_path.with_name(f".{index_path.name}.{os.getpid()}.tmp")
tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
if index_path.exists():
    index_path.replace(index_path.with_name(f"{index_path.name}.{datetime.datetime.now():%Y%m%d%H%M%S%f}-{os.getpid()}.bak"))
    for old in sorted(p for p in index_path.parent.glob(index_path.name + ".*.bak") if len(p.name) == len(index_path.name)+26 and p.name[len(index_path.name)+1:len(index_path.name)+21].isdigit())[:-7]:
        old.unlink()
tmp.replace(index_path)  # atomic: a stop mid-write keeps the old index
for old in sorted(db.parent.glob("memory_backup_*.db"))[:-7]:
    old.unlink()  # prune only after reorg succeeded
print("done", counts)

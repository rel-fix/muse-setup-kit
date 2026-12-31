#!/usr/bin/env python3
"""Daily memory reorg: backup, expire past-deadline memories, rebuild the index.

Run once a day from cron or a systemd timer. Before anything is removed
from the index, a dated backup of the database is taken (7 kept).

Paths: database is $MEMORY_DB or memory.db next to this script.
Index output is $MEMORY_INDEX or MEMORY_index.md next to this script.
Copy the generated index into your MEMORY.md, or point $MEMORY_INDEX at it.
"""
import sqlite3, pathlib, shutil, datetime, os, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import mem as mem_tool

base = pathlib.Path(__file__).parent
db = pathlib.Path(os.environ.get("MEMORY_DB", base / "memory.db"))
index_path = pathlib.Path(os.environ.get("MEMORY_INDEX", base / "MEMORY_index.md"))

if not db.exists():
    print(f"database not found: {db} (add a memory first with mem.py add)")
    sys.exit(1)

c = sqlite3.connect(db)
version = c.execute("PRAGMA user_version").fetchone()[0]
if version > mem_tool.SCHEMA_VERSION:
    print(f"database schema version {version} is newer than this tool "
          f"({mem_tool.SCHEMA_VERSION}); update the tool first", file=sys.stderr)
    sys.exit(1)

# Backup first (dated, keep 7), so reorg can always be undone.
shutil.copy(db, db.with_name(f"memory_backup_{datetime.date.today()}.db"))
for old in sorted(db.parent.glob("memory_backup_*.db"))[:-7]:
    old.unlink()

c = sqlite3.connect(db)
# Past-deadline memories move to done and leave the index.
now = datetime.datetime.now().isoformat(timespec="seconds")  # local naive; SQL 'now' is UTC
c.execute("UPDATE memories SET status='done' WHERE status='active' AND"
          " ((deadline IS NOT NULL AND deadline < ?)"
          "  OR (valid_to IS NOT NULL AND valid_to <= ?))",
          (datetime.date.today().isoformat(), now))
c.commit()

lines = ["# MEMORY.md", "",
         "記憶の本体はSQLite。ここには検索IDと1行の説明だけを置く。"
         f"本文は `python3 {base / 'mem.py'} get <id>` で読む。", ""]
cur = ""
for i, sec, summary in c.execute(
        "SELECT id,section,summary FROM memories WHERE status!='done'"
        " AND (valid_to IS NULL OR valid_to > ?)"
        " ORDER BY section,id", (now,)):
    if sec != cur:
        cur = sec; lines.append(f"## {sec}")
    lines.append(f"- [{i}] {mem_tool.one_line(summary)}")
index_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
print("done", c.execute("SELECT status,COUNT(*) FROM memories GROUP BY status").fetchall())

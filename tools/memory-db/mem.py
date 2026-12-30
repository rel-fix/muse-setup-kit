#!/usr/bin/env python3
"""SQLite memory store: body in DB, MEMORY.md keeps only an index.

Usage:
  python3 mem.py search "<term>"     # find memories (misses are recorded)
  python3 mem.py get <id>            # print body (records use)
  python3 mem.py add <section> <summary> <body> [deadline YYYY-MM-DD]
  python3 mem.py update <id> <summary> <body>   # previous version goes to history
  python3 mem.py index               # print the index (active/waiting only)
  python3 mem.py count
  python3 mem.py misses              # search terms that found nothing
  python3 mem.py reorg               # move past-deadline memories to done

The database lives next to this script as memory.db, or at $MEMORY_DB.
"""
import sqlite3, sys, pathlib, os, datetime

DB = pathlib.Path(os.environ.get("MEMORY_DB", pathlib.Path(__file__).parent / "memory.db"))

COLUMNS = {
    "section": "TEXT", "summary": "TEXT", "body": "TEXT",
    "created": "TEXT", "updated": "TEXT",
    "deadline": "TEXT", "status": "TEXT DEFAULT 'active'",
    "source": "TEXT", "uses": "INTEGER DEFAULT 0", "last_used": "TEXT",
}

def conn():
    c = sqlite3.connect(DB)
    cols = ", ".join(f"{k} {v}" for k, v in COLUMNS.items())
    c.execute(f"CREATE TABLE IF NOT EXISTS memories(id INTEGER PRIMARY KEY, {cols})")
    existing = {r[1] for r in c.execute("PRAGMA table_info(memories)")}
    for name, decl in COLUMNS.items():
        if name not in existing:
            c.execute(f"ALTER TABLE memories ADD COLUMN {name} {decl}")
    c.execute("CREATE VIRTUAL TABLE IF NOT EXISTS mem_fts USING fts5(summary, body, content='memories', content_rowid='id', tokenize='trigram')")
    c.execute("CREATE TABLE IF NOT EXISTS search_misses(q TEXT, created TEXT DEFAULT (datetime('now')))")
    c.execute("CREATE TABLE IF NOT EXISTS history(memory_id INTEGER, summary TEXT, body TEXT, changed TEXT DEFAULT (datetime('now')))")
    c.execute("CREATE TABLE IF NOT EXISTS relations(a INTEGER, b INTEGER, kind TEXT)")
    return c

def _fts_put(c, rowid, summary, body, old=None):
    if old is not None:
        # External-content FTS5 tables remove rows with the 'delete' command.
        c.execute("INSERT INTO mem_fts(mem_fts,rowid,summary,body) VALUES('delete',?,?,?)",
                  (rowid, old[0], old[1]))
    c.execute("INSERT INTO mem_fts(rowid,summary,body) VALUES(?,?,?)", (rowid, summary, body))

def add(section, summary, body, deadline=None, source=None):
    c = conn(); now = datetime.datetime.now().isoformat(timespec="seconds")
    cur = c.execute(
        "INSERT INTO memories(section,summary,body,created,updated,deadline,status,source,uses)"
        " VALUES(?,?,?,?,?,?,'active',?,0)",
        (section, summary, body, now, now, deadline, source))
    _fts_put(c, cur.lastrowid, summary, body)
    c.commit(); return cur.lastrowid

def update(i, summary, body):
    c = conn()
    old = c.execute("SELECT summary,body FROM memories WHERE id=?", (i,)).fetchone()
    if not old:
        return False
    c.execute("INSERT INTO history(memory_id,summary,body) VALUES(?,?,?)", (i, old[0], old[1]))
    now = datetime.datetime.now().isoformat(timespec="seconds")
    c.execute("UPDATE memories SET summary=?,body=?,updated=? WHERE id=?", (summary, body, now, i))
    _fts_put(c, i, summary, body, old=old)
    c.commit(); return True

def search(q, limit=10):
    c = conn(); rows = []
    if len(q) >= 3:
        try:
            match = " OR ".join('"' + t.replace('"', '""') + '"' for t in q.split())
            rows = c.execute(
                "SELECT m.id,m.section,m.summary FROM mem_fts f JOIN memories m ON m.id=f.rowid"
                " WHERE mem_fts MATCH ? ORDER BY rank LIMIT ?", (match, limit)).fetchall()
        except sqlite3.OperationalError:
            rows = []
    if not rows:
        rows = c.execute(
            "SELECT id,section,summary FROM memories WHERE summary LIKE ? OR body LIKE ? LIMIT ?",
            (f"%{q}%", f"%{q}%", limit)).fetchall()
    if not rows and len(q) >= 4:
        parts = [q[i:i + 3] for i in range(0, len(q) - 2, 3)]
        cond = " OR ".join(["body LIKE ?"] * len(parts))
        score = " + ".join(["(body LIKE ?)"] * len(parts))
        rows = c.execute(
            f"SELECT id,section,summary FROM memories WHERE {cond} ORDER BY ({score}) DESC LIMIT ?",
            [f"%{x}%" for x in parts] * 2 + [limit]).fetchall()
    return rows

def get(i):
    return conn().execute(
        "SELECT id,section,summary,body,updated FROM memories WHERE id=?", (i,)).fetchone()

def index():
    return conn().execute(
        "SELECT id,section,summary FROM memories WHERE status!='done' ORDER BY section,id").fetchall()

def touch(i):
    c = conn()
    c.execute("UPDATE memories SET uses=uses+1,last_used=date('now') WHERE id=?", (i,))
    c.commit()

def reorg():
    c = conn()
    c.execute("UPDATE memories SET status='done' WHERE deadline IS NOT NULL"
              " AND deadline < date('now') AND status='active'")
    c.commit()
    return c.execute("SELECT status,COUNT(*) FROM memories GROUP BY status").fetchall()

def search_logged(q, limit=10):
    rows = search(q, limit)
    if not rows:
        c = conn(); c.execute("INSERT INTO search_misses(q) VALUES(?)", (q,)); c.commit()
    return rows

def misses():
    return conn().execute(
        "SELECT q,COUNT(*) FROM search_misses GROUP BY q ORDER BY 2 DESC").fetchall()

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "index"
    if cmd == "search":
        for r in search_logged(sys.argv[2]):
            print(r[0], r[1], (r[2] or "")[:100])
    elif cmd == "get":
        r = get(int(sys.argv[2]))
        if r:
            touch(int(sys.argv[2])); print(r[3])
        else:
            print("not found")
    elif cmd == "add":
        print(add(sys.argv[2], sys.argv[3], sys.argv[4],
                  deadline=sys.argv[5] if len(sys.argv) > 5 else None))
    elif cmd == "update":
        print("updated" if update(int(sys.argv[2]), sys.argv[3], sys.argv[4]) else "not found")
    elif cmd == "index":
        for r in index():
            print(f"- [{r[0]}] {r[1]}: {(r[2] or '')[:80]}")
    elif cmd == "count":
        print(conn().execute("SELECT COUNT(*) FROM memories").fetchone()[0])
    elif cmd == "misses":
        for q, n in misses():
            print(n, q)
    elif cmd == "reorg":
        print(reorg())
    else:
        print(__doc__); sys.exit(2)

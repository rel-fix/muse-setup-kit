#!/usr/bin/env python3
"""Self-test for mem.py on a throwaway database. Run: python3 test_mem.py"""
import pathlib, tempfile, sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import mem

mem.DB = pathlib.Path(tempfile.mkdtemp()) / "memory.db"

a = mem.add("進行中", "検索試験の対象メモリ", "本文に含まれる独特な語彙テスト用の文章です。",
            valid_from="2020-01-01", recorded_at="2020-01-02T00:00:00")
b = mem.add("進行中", "期限切れのメモリ", "期限を過ぎたら目次から外れる。", deadline="2000-01-01")
# A fact that was true in the past and recorded then; superseded below.
old = mem.add("事実", "担当は旧担当者", "担当者は旧担当者である。",
              valid_from="2020-01-01", recorded_at="2020-01-02T00:00:00")

checks = []
ids = [r[0] for r in mem.search("独特な語彙", 5)]
checks.append(("search finds body text", a in ids))
checks.append(("get returns body", "独特な語彙" in mem.get(a)[3]))
# A miss is recorded when full-text search finds nothing, even if similar
# search fills the list with paraphrase matches.
mem.search_logged("存在しない語彙xyz")
checks.append(("miss is recorded",
               any(q == "存在しない語彙xyz" for q, _ in mem.misses())))
checks.append(("similar search runs or is unavailable",
               isinstance(mem.similar("独特な語彙", 5), list)))
before_update = "2020-06-01"
mem.update(a, "検索試験の対象メモリ（更新）", "書き換えた本文。")
checks.append(("update keeps history",
               mem.conn().execute("SELECT COUNT(*) FROM history WHERE memory_id=?", (a,)).fetchone()[0] == 1))
believed_then = [r for r in mem.asof(before_update) if r[0] == a]
checks.append(("asof returns the version believed then",
               len(believed_then) == 1 and "独特な語彙" in believed_then[0][3]))
checks.append(("current truth is the updated version",
               "書き換えた本文" in mem.get(a)[3]))
new = mem.supersede(old, "事実", "担当は新担当者", "担当者は新担当者である。",
                    valid_from="2021-06-01")
checks.append(("superseded fact leaves index and current search",
               old not in [r[0] for r in mem.index()]
               and old not in [r[0] for r in mem.search_fts("旧担当者", 5)]
               and new in [r[0] for r in mem.index()]))
past = [r[0] for r in mem.asof("2020-06-01")]
now_ids = [r[0] for r in mem.asof("2999-01-01")]
checks.append(("asof separates past belief from current truth",
               old in past and new not in past
               and new in now_ids and old not in now_ids))
checks.append(("supersede links relations",
               mem.conn().execute("SELECT COUNT(*) FROM relations"
                                  " WHERE a=? AND b=? AND kind='supersedes'",
                                  (new, old)).fetchone()[0] == 1))
# Timezone: closing "now" (local naive) must leave index/search at once,
# in any TZ. Mixing SQL UTC 'now' would keep it for the UTC offset.
c1 = mem.add("事実", "閉じる対象の事実", "閉じたら現在の検索から外れる語彙クローズ。")
mem.close(c1)
checks.append(("closed now leaves index and search in any timezone",
               c1 not in [r[0] for r in mem.index()]
               and c1 not in [r[0] for r in mem.search_fts("語彙クローズ", 5)]
               and c1 not in [r[0] for r in mem.similar("語彙クローズ", 5)]))
w = mem.add("進行中", "判断待ちのメモリ", "statusとsourceを付けられる。",
            status="waiting", source="本人")
checks.append(("status/source settable via add and set_status",
               mem.show(w)[7] == "waiting"
               and mem.set_status(w, "active", "メール")
               and mem.show(w)[7] == "active"))
# Edge cases: supersede of a missing/closed old id creates nothing,
# update does not revive a closed fact, index display truncates visibly.
count_before = mem.conn().execute("SELECT COUNT(*) FROM memories").fetchone()[0]
try:
    mem.supersede(999999, "事実", "存在しない旧事実の置き換え", "作られてはいけない。")
    supersede_missing_ok = False
except ValueError:
    supersede_missing_ok = True
checks.append(("supersede of missing old id raises and creates nothing",
               supersede_missing_ok
               and mem.conn().execute("SELECT COUNT(*) FROM memories").fetchone()[0] == count_before
               and mem.conn().execute("SELECT COUNT(*) FROM relations WHERE b=999999").fetchone()[0] == 0))
try:
    mem.supersede(c1, "事実", "閉じた事実の置き換え", "作られてはいけない。")
    supersede_closed_ok = False
except ValueError:
    supersede_closed_ok = True
checks.append(("supersede of closed old id raises", supersede_closed_ok))
checks.append(("update does not revive a closed fact",
               mem.update(c1, "閉じた事実の書き換え", "復活してはいけない。") is False
               and c1 not in [r[0] for r in mem.index()]))
long_summary = "長い説明" * 30 + "\n改行を含む"
checks.append(("index display is one line and marks truncation",
               "\n" not in mem.one_line(long_summary)
               and mem.one_line(long_summary).endswith("…")
               and len(mem.one_line(long_summary)) == 81
               and mem.one_line("短い説明") == "短い説明"))
mem.reorg()
index_ids = [r[0] for r in mem.index()]
checks.append(("past deadline leaves index", b not in index_ids and a in index_ids))
w2 = mem.add("s", "期限切れ待ち", "x", deadline="2000-01-01", status="waiting")
w3 = mem.add("s", "期限前待ち", "x", deadline="2999-01-01", status="waiting")
mem.reorg()
w4 = mem.add("s", "valid_to経過待ち", "x", status="waiting")
mem.close(w4, valid_to="2000-01-01")
mem.reorg()
checks.append(("waiting past valid_to expires", mem.show(w4)[7] == "done"))
checks.append(("waiting past deadline is reported, not completed",
               mem.show(w2)[7] == "waiting" and mem.show(w3)[7] == "waiting"))

# Legacy schema: an older DB has search_misses(q, at) with no created
# column. Opening it must migrate in place (backfilling created from at)
# so recording a miss does not fail and old rows are kept.
import sqlite3
legacy_db = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
lc = sqlite3.connect(legacy_db)
lc.execute("CREATE TABLE search_misses(q TEXT, at TEXT DEFAULT (datetime('now')))")
lc.execute("INSERT INTO search_misses(q, at) VALUES(?, ?)",
           ("旧形式の空振り", "2026-01-01 00:00:00"))
lc.commit(); lc.close()
mem.DB = legacy_db
mem.migrate()  # explicit: a read must not migrate by itself
mem.search_logged("旧形式でも記録できる空振りxyz")
legacy_rows = mem.conn().execute(
    "SELECT q, created FROM search_misses ORDER BY q").fetchall()
checks.append(("legacy search_misses(q, at) migrates and records misses",
               ("旧形式の空振り", "2026-01-01 00:00:00") in legacy_rows
               and any(q == "旧形式でも記録できる空振りxyz" and created
                       for q, created in legacy_rows)))

# Wildcards in the search term must not act as LIKE patterns.
wild = mem.add("事実", "割合の事実", "達成率は100%である。")
checks.append(("LIKE wildcards are escaped",
               wild in [r[0] for r in mem.search_fts("100%", 5)]
               and [r[0] for r in mem.search_fts("%", 5)] == [wild]
               and mem.search_fts("_", 5) == []))
# get --no-touch path: record_use=False leaves uses unchanged.
uses_before = mem.conn().execute(
    "SELECT uses FROM memories WHERE id=?", (wild,)).fetchone()[0]
mem.get(wild)
mem.get(wild, record_use=True)
uses_after = mem.conn().execute(
    "SELECT uses FROM memories WHERE id=?", (wild,)).fetchone()[0]
checks.append(("get records use only when asked", uses_after == uses_before + 1))
checks.append(("schema version is recorded",
               mem.conn().execute("PRAGMA user_version").fetchone()[0]
               == mem.SCHEMA_VERSION))
# Supersede is atomic: a failure mid-way leaves no new fact behind.
atomic_old = mem.add("事実", "原子性の旧事実", "原子性の確認用。")
mem.conn().execute(
    "CREATE TRIGGER fail_relations BEFORE INSERT ON relations "
    "BEGIN SELECT RAISE(ABORT, 'forced'); END")
mem.conn().commit()
count_before = mem.conn().execute("SELECT COUNT(*) FROM memories").fetchone()[0]
try:
    mem.supersede(atomic_old, "事実", "原子性の新事実", "残ってはいけない。")
    atomic_ok = False
except Exception:
    atomic_ok = True
mem.conn().execute("DROP TRIGGER fail_relations"); mem.conn().commit()
checks.append(("supersede rolls back on failure",
               atomic_ok
               and mem.conn().execute("SELECT COUNT(*) FROM memories").fetchone()[0] == count_before
               and atomic_old in [r[0] for r in mem.index()]))

# daily stops on schema-version mismatch: no backup pruning, no index.
import subprocess, shutil, os
daily_dir = pathlib.Path(tempfile.mkdtemp())
for name in ("mem.py", "daily.py"):
    shutil.copy(pathlib.Path(__file__).parent / name, daily_dir / name)
shutil.copy(pathlib.Path(__file__).parent.parent.parent / "templates"
            / "secret_patterns.txt", daily_dir / "secret_patterns.txt")
env = dict(os.environ, MEMORY_DB=str(daily_dir / "memory.db"),
           MEMORY_INDEX=str(daily_dir / "idx.md"))
subprocess.run([sys.executable, str(daily_dir / "mem.py"), "add",
                "事実", "版数不一致の確認", "本文"], env=env, check=True,
               capture_output=True)
dc = sqlite3.connect(daily_dir / "memory.db")
dc.execute(f"PRAGMA user_version={mem.SCHEMA_VERSION + 1}"); dc.commit(); dc.close()
for i in range(9):
    (daily_dir / f"memory_backup_2020-01-0{i+1}.db").write_bytes(b"x")
r = subprocess.run([sys.executable, str(daily_dir / "daily.py")], env=env,
                   capture_output=True, text=True)
checks.append(("daily stops on schema mismatch without pruning or index",
               r.returncode == 1
               and len(list(daily_dir.glob("memory_backup_2020-*.db"))) == 9
               and not (daily_dir / "idx.md").exists()))

# Future valid_from facts stay out of current search and index.
fid = mem.add("事実", "将来の事実", "将来本文", valid_from="2999-01-01")
checks.append(("future valid_from excluded",
               fid not in [r[0] for r in mem.search("将来本文")]
               and fid not in [r[0] for r in mem.index()]))

# Legacy history(id, body, at) with no FTS table: opening must migrate
# history and retrofit the FTS index over existing rows.
legacy2 = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
lc = sqlite3.connect(legacy2)
lc.execute("CREATE TABLE memories(id INTEGER PRIMARY KEY, section TEXT, summary TEXT, body TEXT, created TEXT, updated TEXT, deadline TEXT, status TEXT, source TEXT, uses INTEGER, last_used TEXT)")
lc.execute("INSERT INTO memories VALUES(1,'事実','旧形式の要約','旧形式の本文','2026-01-01T00:00:00','2026-01-01T00:00:00',NULL,'active',NULL,0,NULL)")
lc.execute("CREATE TABLE history(id INTEGER, body TEXT, at TEXT)")
lc.execute("INSERT INTO history VALUES(1,'書き換え前の本文','2026-01-02T00:00:00')")
lc.commit(); lc.close()
mem.DB = legacy2
mem.migrate()
checks.append(("legacy history migrates and FTS retrofits",
               1 in [r[0] for r in mem.search_fts("旧形式の本文")]
               and mem.conn().execute("SELECT memory_id, summary, recorded_at, valid_from, valid_to FROM history").fetchone()
               == (1, None, "2026-01-01T00:00:00", "2026-01-01T00:00:00", "2026-01-02T00:00:00")))
# The legacy old version must be visible to asof before the replacement:
# recorded_at comes from creation, not from the replacement time.
believed = [r for r in mem.asof("2026-01-01T12:00:00") if r[0] == 1]
checks.append(("legacy history version visible in asof before replacement",
               len(believed) == 1 and believed[0][3] == "書き換え前の本文"))
# A row inserted bypassing the FTS index is re-indexed on next open
# (the indexed-id check reads the docsize shadow table, not mem_fts,
# whose SELECT would return the unindexed row and hide the drift).
lc = sqlite3.connect(legacy2)
lc.execute("INSERT INTO memories(id,section,summary,body,created,updated,status,uses)"
           " VALUES(2,'事実','未索引の要約','未索引の独特本文','2026-01-03T00:00:00','2026-01-03T00:00:00','active',0)")
lc.commit(); lc.close()
mem.migrate()  # explicit retrofit, not a read side effect
checks.append(("unindexed row is retrofitted on migrate",
               2 in [r[0] for r in mem.search_fts("未索引の独特本文")]))
# Reads do not need a writable database file once the schema is current.
import os as _os
_os.chmod(legacy2, 0o444)
try:
    readonly_ok = 1 in [r[0] for r in mem.search_fts("旧形式の本文")]
finally:
    _os.chmod(legacy2, 0o644)
checks.append(("search works on a read-only database file", readonly_ok))
# Empty database: pure FTS measurement returns empty, not an error.
empty_db = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
mem.DB = empty_db
mem.migrate()
checks.append(("search_fts_only on empty db returns empty",
               mem.search_fts_only("検索語彙") == []))

# Multiple legacy history versions form a chain: asof in each period
# returns exactly the one version believed then, not every version.
legacy3 = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
lc = sqlite3.connect(legacy3)
lc.execute("CREATE TABLE memories(id INTEGER PRIMARY KEY, section TEXT, summary TEXT, body TEXT, created TEXT, updated TEXT, deadline TEXT, status TEXT, source TEXT, uses INTEGER, last_used TEXT)")
lc.execute("INSERT INTO memories VALUES(1,'事実','現在の要約','第三版の本文','2026-01-01T00:00:00','2026-01-03T00:00:00',NULL,'active',NULL,0,NULL)")
lc.execute("CREATE TABLE history(id INTEGER, body TEXT, at TEXT)")
lc.execute("INSERT INTO history VALUES(1,'第一版の本文','2026-01-02T00:00:00')")
lc.execute("INSERT INTO history VALUES(1,'第二版の本文','2026-01-03T00:00:00')")
lc.commit(); lc.close()
mem.DB = legacy3
mem.migrate()
periods = [("2026-01-01T12:00:00", "第一版の本文"),
           ("2026-01-02T12:00:00", "第二版の本文"),
           ("2026-01-03T12:00:00", "第三版の本文")]
checks.append(("legacy multi-version history asof returns one version each",
               all([r[3] for r in mem.asof(t) if r[0] == 1] == [body]
                   for t, body in periods)))
# Reopening (migration again) must not move the chain.
mem.conn().close()
checks.append(("legacy history chain is idempotent",
               all([r[3] for r in mem.asof(t) if r[0] == 1] == [body]
                   for t, body in periods)))

# Secret entrance guard: credential-shaped text is refused and not
# stored; a secret-like search term is not recorded as a miss.
fake = "ghp_" + "A" * 24
try:
    mem.add("事実", "鍵のメモ", f"token {fake}")
    secret_ok = False
except ValueError:
    secret_ok = True
mem.search_logged(fake)
checks.append(("secret-like text refused and miss not recorded",
               secret_ok
               and mem.conn().execute(
                   "SELECT COUNT(*) FROM memories WHERE body LIKE ?",
                   ("%" + fake + "%",)).fetchone()[0] == 0
               and all(fake not in q for q, _ in mem.misses())))
example_id = mem.add("事実", "鍵の形の例", f"例示 {fake}", allow_secret=True)
checks.append(("non-secret example can be recorded explicitly",
               mem.get(example_id) is not None))

# Daily end to end: waiting past deadline stays waiting (reported),
# active past deadline completes, backup and index are produced.
daily2 = pathlib.Path(tempfile.mkdtemp())
for name in ("mem.py", "daily.py"):
    shutil.copy(pathlib.Path(__file__).parent / name, daily2 / name)
shutil.copy(pathlib.Path(__file__).parent.parent.parent / "templates"
            / "secret_patterns.txt", daily2 / "secret_patterns.txt")
env2 = dict(os.environ, MEMORY_DB=str(daily2 / "memory.db"),
            MEMORY_INDEX=str(daily2 / "MEMORY_index.md"))
for args in (["add", "進行中", "期限切れ待ち", "本文", "2000-01-01",
              "--status", "waiting"],
             ["add", "進行中", "期限切れ通常", "本文", "2000-01-01"]):
    subprocess.run([sys.executable, str(daily2 / "mem.py")] + args,
                   env=env2, check=True, capture_output=True)
r = subprocess.run([sys.executable, str(daily2 / "daily.py")], env=env2,
                   capture_output=True, text=True)
dc = sqlite3.connect(daily2 / "memory.db")
statuses = dict(dc.execute("SELECT summary,status FROM memories").fetchall())
dc.close()
index_text = (daily2 / "MEMORY_index.md").read_text()
checks.append(("daily keeps waiting, completes active, backs up, indexes",
               r.returncode == 0
               and statuses == {"期限切れ待ち": "waiting",
                                "期限切れ通常": "done"}
               and "期限切れ待ち" in index_text
               and "期限切れ通常" not in index_text
               and len(list(daily2.glob("memory_backup_*.db"))) == 1
               and not list(daily2.glob("*.tmp"))))

# FTS drift in the stale-extra direction, secret via status source,
# done facts leaving current search, concurrent writers, and a
# leftover daily lock file not wedging the next run.
mem.DB = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
did = mem.add("事実", "ずれ確認の要約", "現在の本文です")
checks.append(("fts_drift false when clean", mem.fts_drift() is False))
dc = sqlite3.connect(mem.DB)
dc.execute("INSERT INTO mem_fts(rowid,summary,body)"
           " VALUES(?,'ずれ確認の要約','古い残りの本文です')", (did,))
dc.commit(); dc.close()
checks.append(("fts_drift detects stale extra terms", mem.fts_drift() is True))
try:
    mem.search_fts_only("現在の本文")
    drift_measure_ok = False
except ValueError:
    drift_measure_ok = True
checks.append(("pure FTS measurement refuses drifted index", drift_measure_ok))
mem.rebuild_fts()
checks.append(("rebuild clears drift", mem.fts_drift() is False))
try:
    mem.set_status(did, "waiting", source="token " + fake)
    status_secret_ok = False
except ValueError:
    status_secret_ok = True
checks.append(("secret via status source refused", status_secret_ok))
mem.set_status(did, "done")
checks.append(("done fact leaves current search and index",
               did not in [r[0] for r in mem.search_fts("現在の本文", 5)]
               and did not in [r[0] for r in mem.index()]))
import threading
race_old = mem.add("事実", "競合の旧事実", "競合確認の本文")
results = []
def race_supersede(n):
    try:
        results.append(("ok", mem.supersede(race_old, "事実",
                                            f"競合の新事実{n}", "新しい本文")))
    except Exception as e:
        results.append(("ng", str(e)))
threads = [threading.Thread(target=race_supersede, args=(n,))
           for n in range(4)]
for t in threads: t.start()
for t in threads: t.join()
checks.append(("concurrent supersede has exactly one winner",
               sum(1 for kind, _ in results if kind == "ok") == 1))
adds = []
def race_add(n):
    adds.append(mem.add("事実", f"並行追加{n}", "並行追加の本文"))
threads = [threading.Thread(target=race_add, args=(n,)) for n in range(8)]
for t in threads: t.start()
for t in threads: t.join()
checks.append(("concurrent adds all land with distinct ids",
               len(adds) == 8 and len(set(adds)) == 8))
(daily2 / "memory.db.daily.lock").write_text("99999 leftover\n")
r = subprocess.run([sys.executable, str(daily2 / "daily.py")], env=env2,
                   capture_output=True, text=True)
checks.append(("leftover daily lock file does not wedge next run",
               r.returncode == 0))


# --- Latest review invariants, in breaking form. ---
# Pure reads never create or migrate the database.
missing_db = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
mem.DB = missing_db
try:
    mem.search_fts("何か検索")
    read_create_ok = False
except ValueError:
    read_create_ok = True
checks.append(("read does not create database",
               read_create_ok and not missing_db.exists()))
legacy4 = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
lc = sqlite3.connect(legacy4)
lc.execute("CREATE TABLE memories(id INTEGER PRIMARY KEY, section TEXT, summary TEXT, body TEXT, created TEXT, updated TEXT, deadline TEXT, status TEXT, source TEXT, uses INTEGER, last_used TEXT)")
lc.execute("INSERT INTO memories VALUES(1,'事実','旧要約','旧本文','2026-01-01T00:00:00','2026-01-01T00:00:00',NULL,'active',NULL,0,NULL)")
lc.commit(); lc.close()
before_bytes = legacy4.read_bytes()
mem.DB = legacy4
try:
    mem.index()
    read_migrate_ok = False
except ValueError:
    read_migrate_ok = True
checks.append(("read does not migrate database",
               read_migrate_ok and legacy4.read_bytes() == before_bytes))
mem.migrate()
checks.append(("explicit migrate then read works",
               [r[0] for r in mem.index()] == [1]))
# Value validity at the entrance.
for bad in (lambda: mem.add("", "要約", "本文"),
            lambda: mem.add("事実", "", "本文"),
            lambda: mem.add("事実", "要約", "本文", deadline="not-a-date"),
            lambda: mem.add("事実", "要約", "本文", valid_from="2026-02-01",
                            recorded_at="bad"),
            lambda: mem.get(0),
            lambda: mem.search("  ")):
    try:
        bad(); value_ok = False
    except ValueError:
        value_ok = True
    if not value_ok:
        break
checks.append(("invalid values refused at entrance", value_ok))
def _refused(fn):
    try:
        fn(); return False
    except ValueError:
        return True
# Export/import round trip preserves fields and waiting; a bad row
# imports nothing; id mapping is returned.
mem.DB = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
src_wait = mem.add("進行中", "移行待ち", "移行本文", deadline="2000-01-01",
                   status="waiting", source="本人")
rows = mem.export_rows()
mem.DB = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
mapping = mem.import_rows(rows)
imported = mem.show(mapping[0][1])
checks.append(("export/import preserves waiting and fields",
               mapping[0][0] == src_wait and imported[7] == "waiting"
               and imported[8] is not None
               and mem.overdue_waiting() == [mapping[0][1]]))
mem.DB = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
try:
    mem.import_rows([{"section": "事実", "summary": "良い行", "body": "本文"},
                     {"section": "事実", "summary": "", "body": "本文"}])
    import_atomic_ok = False
except ValueError:
    import_atomic_ok = True
checks.append(("import with a bad row imports nothing",
               import_atomic_ok
               and mem.conn().execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 0))
# History and relations survive export/import into an empty DB,
# waiting is kept, and merging into a non-empty DB is unsupported:
# the import is refused and the existing rows are unchanged.
mem.DB = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
old_id = mem.add("事実", "旧い事実", "旧い本文です")
mem.update(old_id, "旧い事実2", "書き換えた本文です")
new_id = mem.supersede(old_id, "事実", "新しい事実", "新しい本文です")
wait_id = mem.add("進行中", "移行待ち2", "待ち本文", deadline="2000-01-01",
                  status="waiting")
rows = mem.export_rows()
checks.append(("export carries history and relations",
               any(r.get("_type") == "history" for r in rows)
               and any(r.get("_type") == "relation" for r in rows)))
mem.DB = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
mapping = dict(mem.import_rows(rows))
_c = mem.conn()
hist_n = _c.execute("SELECT COUNT(*) FROM history WHERE memory_id=?",
                    (mapping[old_id],)).fetchone()[0]
rel = _c.execute("SELECT a,b,kind FROM relations").fetchall()
_c.close()
checks.append(("import preserves history, relations, waiting",
               hist_n >= 1
               and rel == [(mapping[new_id], mapping[old_id], "supersedes")]
               and mem.show(mapping[wait_id])[7] == "waiting"))
_before_n = mem.conn().execute(
    "SELECT COUNT(*) FROM memories").fetchone()[0]
checks.append(("import into non-empty DB is refused, unchanged",
               _refused(lambda: mem.import_rows(rows))
               and mem.conn().execute(
                   "SELECT COUNT(*) FROM memories").fetchone()[0]
               == _before_n
               and not list(mem.DB.parent.glob(
                   "memory_backup_preimport_*.db"))))
# Import stops on an unreadable existing database instead of
# treating it as empty, and a relation cycle within the import
# itself imports nothing.
mem.DB = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
mem.DB.write_bytes(b"not a database at all, but non-empty")
try:
    mem.import_rows([{"section": "事実", "summary": "要約", "body": "本文"}])
    unreadable_ok = False
except ValueError:
    unreadable_ok = mem.DB.read_bytes().startswith(b"not a database")
checks.append(("import stops on unreadable existing database", unreadable_ok))
mem.DB = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
try:
    mem.import_rows([
        {"id": 10, "section": "事実", "summary": "新C", "body": "本文Cです"},
        {"id": 11, "section": "事実", "summary": "旧D", "body": "本文Dです"},
        {"_type": "relation", "a": 10, "b": 11, "kind": "supersedes"},
        {"_type": "relation", "a": 11, "b": 10, "kind": "supersedes"}])
    cycle_ok = False
except ValueError:
    cycle_ok = mem.conn().execute(
        "SELECT COUNT(*) FROM memories").fetchone()[0] == 0
checks.append(("import relation cycle imports nothing", cycle_ok))

# Migration content reconciliation: export/import round trip must
# preserve every field of every row (memories, history, relations,
# search misses), not just counts; present-but-invalid fields are
# rejected instead of defaulted; a database with unrelated tables
# is not an empty import target and is refused unchanged.
mem.DB = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
_o = mem.add("事実", "照合の旧", "照合の旧本文です", source="本人")
mem.update(_o, "照合の旧2", "照合の書き換え本文です")
_n = mem.supersede(_o, "事実", "照合の新", "照合の新本文です")
_w = mem.add("進行中", "照合待ち", "照合待ち本文", deadline="2000-01-01",
             status="waiting")
_c = mem.conn()
_c.execute("INSERT INTO search_misses(q,created) VALUES(?,?)",
           ("見つからない語", "2027-01-01T00:00:00"))
_c.execute("UPDATE memories SET uses=7,last_used='2027-01-01T01:02:03'"
           " WHERE id=?", (_n,))
_c.commit(); _c.close()
_src = mem.export_rows()
mem.DB = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
_map = dict(mem.import_rows(_src))
_dst = mem.export_rows()
def _remapped(rows, mapping):
    out = []
    for r in rows:
        r = dict(r)
        if r.get("_type") == "history":
            r["memory_id"] = mapping[r["memory_id"]]
        elif r.get("_type") == "relation":
            r["a"], r["b"] = mapping[r["a"]], mapping[r["b"]]
        elif "_type" not in r:
            r["id"] = mapping[r["id"]]
        out.append(r)
    return sorted(out, key=lambda r: repr(sorted(r.items())))
checks.append(("export/import preserves every row and field",
               _remapped(_src, _map) ==
               sorted(_dst, key=lambda r: repr(sorted(r.items())))
               and any(r.get("_type") == "miss" for r in _dst)))
mem.DB = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
_bad_ok = True
for _bad in ({"section": "事実", "summary": "要約", "body": "本文",
              "deadline": ""},
             {"section": "事実", "summary": "要約", "body": "本文",
              "uses": False},
             {"section": "事実", "summary": "要約", "body": "本文",
              "status": ""},
             {"_type": "miss", "q": "語", "created": 0}):
    try:
        mem.import_rows([_bad]); _bad_ok = False
    except ValueError:
        pass
checks.append(("import rejects present-but-invalid fields", _bad_ok))
mem.DB = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
_c = sqlite3.connect(mem.DB)
_c.execute("CREATE TABLE unrelated(x TEXT)")
_c.execute("INSERT INTO unrelated VALUES('keep me')")
_c.commit(); _c.close()
checks.append(("import into DB with unrelated tables is refused",
               _refused(lambda: mem.import_rows(
                   [{"section": "事実", "summary": "要約",
                     "body": "本文"}]))
               and sqlite3.connect(f"file:{mem.DB}?mode=ro", uri=True)
               .execute("SELECT x FROM unrelated").fetchone()
               == ("keep me",)
               and not list(mem.DB.parent.glob(
                   "memory_backup_preimport_*.db"))))

# Secret shapes beyond the old list are refused at the entrance.
for shape in ("sk-proj-" + "A" * 24, "パスワード：hunter2secret",
              "https://example.com/?token=" + "A" * 16):
    try:
        mem.add("事実", "秘密の形", shape)
        shape_ok = False
    except ValueError:
        shape_ok = True
    if not shape_ok:
        break
checks.append(("expanded secret shapes refused", shape_ok))

# Resident index tier: lowered rows leave the index but stay
# searchable; waiting / deadline rows cannot be lowered; becoming
# waiting raises the tier back; export/import preserves the tier.
low = mem.add("事実", "下げる記憶の要約", "下げる記憶の本文です",
              resident=0)
checks.append(("lowered memory leaves index, stays searchable",
               low not in [r[0] for r in mem.index()]
               and low in [r[0] for r in mem.search("下げる記憶の要約")]
               and mem.show(low)[9] == 0))
mem.set_resident(low, 1)
raised_ok = low in [r[0] for r in mem.index()]
mem.set_resident(low, 0)
checks.append(("resident tier can be raised and lowered again",
               raised_ok and low not in [r[0] for r in mem.index()]))
wait_low = mem.add("進行中", "待ちの要約", "待ちの本文です",
                   status="waiting")
dead_low = mem.add("進行中", "期限の要約", "期限の本文です",
                   deadline="2999-01-01")
checks.append(("waiting and deadline cannot be lowered",
               _refused(lambda: mem.set_resident(wait_low, 0))
               and _refused(lambda: mem.set_resident(dead_low, 0))
               and _refused(lambda: mem.add(
                   "進行中", "x", "y", status="waiting", resident=0))
               and _refused(lambda: mem.add(
                   "進行中", "x", "y", deadline="2999-01-01", resident=0))
               and _refused(lambda: mem.set_resident(low, 2))))
mem.set_status(low, "waiting")
checks.append(("becoming waiting raises the tier back",
               mem.show(low)[9] == 1
               and low in [r[0] for r in mem.index()]))
mem.set_status(low, "active"); mem.set_resident(low, 0)
_low_rows = [r for r in mem.export_rows() if r.get("id") == low]
mem.DB = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
_map = dict(mem.import_rows(_low_rows))
checks.append(("export/import preserves resident tier",
               _low_rows[0]["resident"] == 0
               and mem.show(_map[low])[9] == 0
               and _map[low] not in [r[0] for r in mem.index()]))
checks.append(("import rejects lowered waiting / bad tier",
               _refused(lambda: mem.import_rows([{
                   "section": "進行中", "summary": "x", "body": "y",
                   "status": "waiting", "resident": 0}]))
               and _refused(lambda: mem.import_rows([{
                   "section": "事実", "summary": "x", "body": "y",
                   "resident": 2}]))))
# A database from before the tier (no resident column) migrates in
# place: existing rows default to shown, nothing is lost.
legacy5 = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
lc = sqlite3.connect(legacy5)
lc.execute("CREATE TABLE memories(id INTEGER PRIMARY KEY, section TEXT,"
           " summary TEXT, body TEXT, created TEXT, updated TEXT,"
           " deadline TEXT, status TEXT, source TEXT, uses INTEGER,"
           " last_used TEXT, valid_from TEXT, valid_to TEXT,"
           " recorded_at TEXT)")
lc.execute("INSERT INTO memories(id,section,summary,body,status,uses)"
           " VALUES(1,'s','旧い要約','旧い本文です','active',0)")
lc.commit(); lc.close()
mem.DB = legacy5
mem.migrate()
checks.append(("pre-tier database migrates, rows stay shown",
               [r[0] for r in mem.index()] == [1]
               and mem.show(1)[9] == 1
               and 1 in [r[0] for r in mem.search("旧い要約")]))


# Import accepts an initialized empty database (current schema, all
# tables empty); a WAL sidecar without a main database file stops
# the import instead of being ignored.
import os, stat
mem.DB = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
mem.migrate()
mem.import_rows([{"section": "事実", "summary": "空DB確認",
                  "body": "本文です"}])
checks.append(("import into initialized empty DB works",
               mem.conn().execute(
                   "SELECT COUNT(*) FROM memories").fetchone()[0] == 1))
_side = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
pathlib.Path(str(_side) + "-wal").write_bytes(b"x")
mem.DB = _side
checks.append(("sidecar without main database stops import",
               _refused(lambda: mem.import_rows(
                   [{"section": "事実", "summary": "x", "body": "y"}]))))

# Export never overwrites an existing file (a symlink counts as
# existing and is not followed); a new path is written owner-only
# and a second export to it is refused unchanged. A missing secret
# pattern file fails closed.
_exp_dir = pathlib.Path(tempfile.mkdtemp())
mem.DB = _exp_dir / "memory.db"
mem.add("事実", "書き出し確認", "本文です")
_victim = _exp_dir / "victim.txt"; _victim.write_text("keep me\n")
_link = _exp_dir / "memory_export.jsonl"; _link.symlink_to(_victim)
_r = subprocess.run([sys.executable, str(pathlib.Path(__file__).parent / "mem.py"),
                     "export", str(_link)],
                    env=dict(os.environ, MEMORY_DB=str(mem.DB)),
                    capture_output=True, text=True)
_exp_new = _exp_dir / "new_export.jsonl"
_r2 = subprocess.run([sys.executable,
                      str(pathlib.Path(__file__).parent / "mem.py"),
                      "export", str(_exp_new)],
                     env=dict(os.environ, MEMORY_DB=str(mem.DB)),
                     capture_output=True, text=True)
_exp_before = _exp_new.read_bytes() if _exp_new.exists() else b""
_r3 = subprocess.run([sys.executable,
                      str(pathlib.Path(__file__).parent / "mem.py"),
                      "export", str(_exp_new)],
                     env=dict(os.environ, MEMORY_DB=str(mem.DB)),
                     capture_output=True, text=True)
checks.append(("export never overwrites an existing file",
               _r.returncode != 0
               and _victim.read_text() == "keep me\n"
               and _link.is_symlink()
               and _r2.returncode == 0
               and "書き出し確認" in _exp_new.read_text()
               and stat.S_IMODE(os.stat(_exp_new).st_mode) == 0o600
               and _r3.returncode != 0
               and _exp_new.read_bytes() == _exp_before))
# Export to a file is JSON lines under a decidable name: a path not
# ending in .jsonl would escape both .gitignore and the doctor
# personal-record patterns, so it is refused and nothing is created.
_exp_bad = []
for _bad_name in ("memories.txt", "memories.json", "memories.JSONL"):
    _bad = _exp_dir / _bad_name
    _rb = subprocess.run([sys.executable,
                          str(pathlib.Path(__file__).parent / "mem.py"),
                          "export", str(_bad)],
                         env=dict(os.environ, MEMORY_DB=str(mem.DB)),
                         capture_output=True, text=True)
    _exp_bad.append(_rb.returncode != 0 and not _bad.exists())
checks.append(("export to a non-.jsonl path is refused, nothing created",
               all(_exp_bad)))
_nopat = pathlib.Path(tempfile.mkdtemp())
shutil.copy(pathlib.Path(__file__).parent / "mem.py", _nopat / "mem.py")
_r = subprocess.run([sys.executable, str(_nopat / "mem.py"), "add",
                     "事実", "要約", "本文"],
                    env=dict(os.environ,
                             MEMORY_DB=str(_nopat / "memory.db")),
                    capture_output=True, text=True)
checks.append(("missing secret pattern file fails closed",
               _r.returncode == 1
               and "secret pattern file unavailable" in _r.stderr
               and not (_nopat / "memory.db").exists()))


# Migration backup: migrating an existing database in place (explicit
# migrate, or a write on an old database) first leaves a verified,
# owner-only pre-migration backup holding the old schema; a sidecar
# without a main file stops migrate/add, not only import.
_legacy6_dir = pathlib.Path(tempfile.mkdtemp())
_legacy6 = _legacy6_dir / "memory.db"
lc = sqlite3.connect(_legacy6)
lc.execute("CREATE TABLE memories(id INTEGER PRIMARY KEY, section TEXT,"
           " summary TEXT, body TEXT, created TEXT, updated TEXT,"
           " deadline TEXT, status TEXT, source TEXT, uses INTEGER,"
           " last_used TEXT, valid_from TEXT, valid_to TEXT,"
           " recorded_at TEXT)")
lc.execute("INSERT INTO memories(id,section,summary,body,status,uses)"
           " VALUES(1,'s','移行前の要約','移行前の本文です','active',0)")
lc.commit(); lc.close()
mem.DB = _legacy6
mem._MIGRATION_BACKUP_DONE = False
mem.migrate()
_premigrate = list(_legacy6_dir.glob("memory_backup_premigrate_*.db"))
_premigrate_ok = len(_premigrate) == 1
if _premigrate_ok:
    bc = sqlite3.connect(f"file:{_premigrate[0]}?mode=ro", uri=True)
    _bcols = {r[1] for r in bc.execute("PRAGMA table_info(memories)")}
    _brow = bc.execute("SELECT summary FROM memories WHERE id=1").fetchone()
    bc.close()
    _premigrate_ok = ("resident" not in _bcols
                      and _brow == ("移行前の要約",)
                      and stat.S_IMODE(os.stat(_premigrate[0]).st_mode)
                      == 0o600)
checks.append(("migrate leaves verified pre-migration backup",
               _premigrate_ok
               and [r[0] for r in mem.index()] == [1]))
mem.migrate()
checks.append(("second migrate makes no second backup",
               len(list(_legacy6_dir.glob(
                   "memory_backup_premigrate_*.db"))) == 1))
_side2 = pathlib.Path(tempfile.mkdtemp()) / "memory.db"
pathlib.Path(str(_side2) + "-wal").write_bytes(b"x")
mem.DB = _side2
mem._MIGRATION_BACKUP_DONE = False
checks.append(("sidecar without main database stops migrate and add",
               _refused(lambda: mem.migrate())
               and _refused(lambda: mem.add("事実", "要約", "本文"))
               and not _side2.exists()))
# Secret patterns are found beside the overall rules (an ancestor of
# the tool folder), not only beside mem.py.
_anc = pathlib.Path(tempfile.mkdtemp())
(_anc / "mid/tools").mkdir(parents=True)
shutil.copy(pathlib.Path(__file__).parent / "mem.py",
            _anc / "mid/tools/mem.py")
# A weak copy in an intermediate ancestor (no overall rules there)
# must not shadow the placed copy beside AGENTS.md.
(_anc / "mid/secret_patterns.txt").write_text("CUSTOMONLY[0-9]+\n")
(_anc / "AGENTS.md").write_text("# rules\n")
shutil.copy(pathlib.Path(__file__).parent.parent.parent / "templates"
            / "secret_patterns.txt", _anc / "secret_patterns.txt")
_r = subprocess.run([sys.executable, str(_anc / "mid/tools/mem.py"),
                     "add", "事実", "要約", "本文です"],
                    env=dict(os.environ,
                             MEMORY_DB=str(_anc / "memory.db")),
                    capture_output=True, text=True)
_r2 = subprocess.run([sys.executable, str(_anc / "mid/tools/mem.py"),
                      "add", "事実", "秘密", "token " + "ghp_" + "A" * 24],
                     env=dict(os.environ,
                              MEMORY_DB=str(_anc / "memory.db")),
                     capture_output=True, text=True)
checks.append(("secret patterns beside overall rules, intermediate "
               "copy does not shadow",
               _r.returncode == 0 and (_anc / "memory.db").exists()
               and _r2.returncode != 0))

for name, ok in checks:
    print(name, "ok" if ok else "FAIL")
print(f"{sum(ok for _, ok in checks)}/{len(checks)}")
sys.exit(0 if all(ok for _, ok in checks) else 1)

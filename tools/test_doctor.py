#!/usr/bin/env python3
"""Fixture test for doctor.py: each introduction form passes when
complete and fails when one required file is missing."""
import pathlib, shutil, sqlite3, subprocess, sys, tempfile

doctor = pathlib.Path(__file__).parent / "doctor.py"
real_tools = pathlib.Path(__file__).parent / "memory-db"
forms = {
    "最小": ["AGENTS.md", "intake_checklist.md", "agents/cat.md"],
    "部分": ["AGENTS.md", "intake_checklist.md", "skill-library/INDEX.md",
             "skill-library/usage.tsv", "skill-library/evaluation_list.md",
             "skill-library/missed_openings.tsv", "todo.md",
             "skill-library/example/SKILL.md"],
    "フル": ["AGENTS.md", "intake_checklist.md", "skill-library/INDEX.md",
             "skill-library/usage.tsv", "skill-library/evaluation_list.md",
             "skill-library/missed_openings.tsv", "memory-db/mem.py",
             "memory-db/daily.py", "memory-db/search_test.tsv", "todo.md",
             "memory-db/MEMORY_index.md", "skill-library/example/SKILL.md",
             "memory-db/memory.db"],
}
# Fixture contents are production-shaped: the real tool files, a real
# external-content FTS schema, and documents with their defining
# sections. A comment mentioning the right words must not pass.
contents = {
    "skill-library/usage.tsv": "date\tname\tscene\taggregated\n",
    "skill-library/missed_openings.tsv": "date\tscene\tmissed\tkind\treview_by\n",
    "memory-db/search_test.tsv": "query\texpected_id\tnote\n",
    "intake_checklist.md": "# 入口点検表\n分類と宣言の段階。記憶とスキルを検索し、秘密は入れない。\n",
    "skill-library/INDEX.md": "# スキル索引\n| カテゴリ | スキル名 | 段階 | 累計使用回数 | 置き場所 |\n|---|---|---|---|---|\n| 例 | example | 使用中 | 0 | skill-library/example/SKILL.md |\n",
    "skill-library/evaluation_list.md": "# 評価一覧\n状態は候補／精査済み／取り込み済み／見送り。\n| 名前 | 状態 |\n|---|---|\n",
    "todo.md": "# Todo\n| 期限 | 内容 | 状態 |\n|---|---|---|\n",
    "agents/cat.md": "# カテゴリ\n",
    "skill-library/example/SKILL.md": "# example\n",
    "memory-db/MEMORY_index.md": "# MEMORY.md\n",
}
MEMORIES_DDL = ("CREATE TABLE memories(id INTEGER PRIMARY KEY, section TEXT,"
                " summary TEXT, body TEXT, created TEXT, updated TEXT,"
                " deadline TEXT, status TEXT, source TEXT, uses INTEGER,"
                " last_used TEXT, valid_from TEXT, valid_to TEXT,"
                " recorded_at TEXT)")
def make_db(path, rows=()):
    path.unlink(missing_ok=True)
    c = sqlite3.connect(path)
    c.execute(MEMORIES_DDL)
    c.execute("CREATE TABLE history(memory_id INTEGER, section TEXT,"
              " summary TEXT, body TEXT, changed TEXT, valid_from TEXT,"
              " valid_to TEXT, recorded_at TEXT)")
    c.execute("CREATE TABLE search_misses(q TEXT, created TEXT)")
    c.execute("CREATE TABLE relations(a INTEGER, b INTEGER, kind TEXT)")
    c.execute("CREATE VIRTUAL TABLE mem_fts USING fts5(summary, body,"
              " content='memories', content_rowid='id', tokenize='trigram')")
    for row in rows:
        c.execute("INSERT INTO memories(id,section,summary,body,status,uses)"
                  " VALUES(?,?,?,?,?,0)", row)
        c.execute("INSERT INTO mem_fts(rowid,summary,body) VALUES(?,?,?)",
                  (row[0], row[2], row[3]))
    c.execute("PRAGMA user_version=1")
    c.commit(); c.close()
def place(root, form):
    (root / "agents").mkdir(parents=True, exist_ok=True)
    (root / "agents/cat.md").write_text("# カテゴリ\n")
    for f in forms[form]:
        p = root / f
        p.parent.mkdir(parents=True, exist_ok=True)
        if f in ("memory-db/mem.py", "memory-db/daily.py"):
            shutil.copy(real_tools / pathlib.Path(f).name, p)
        elif f == "memory-db/memory.db":
            make_db(p)
        else:
            p.write_text(header_for(form) if f == "AGENTS.md"
                         else contents.get(f, "# x\n"))
def header_for(form):
    source = "データベース" if form == "フル" else "既存の記憶"
    tool = ("記憶ツールの置き場所：memory-db、"
            "記憶目次の置き場所：memory-db/MEMORY_index.md、"
            if form == "フル" else "")
    return (f"- 導入形：{form}、記憶の正本：{source}、キットの版：test、{tool}"
            "todoの置き場所：todo.md、スキル登録の正本：索引、"
            "ログの許す置き場所：logs\n"
            "## 安全側の最低限\n承認・秘密・外部コンテンツ・制限兆候。\n"
            "## 場面とカテゴリの対応\n"
            "| 場面 | 開くカテゴリファイル | 最低限 |\n|---|---|---|\n"
            "| 例 | agents/cat.md | 例 |\n")

checks = []
for form, files in forms.items():
    root = pathlib.Path(tempfile.mkdtemp())
    place(root, form)
    if form != "フル":
        (root / "agents").mkdir(exist_ok=True)
        (root / "agents/cat.md").write_text("# カテゴリ\n")
    ok = subprocess.run([sys.executable, str(doctor), str(root)],
                        capture_output=True, text=True)
    checks.append((f"{form} complete passes", ok.returncode == 0))
    (root / files[-1]).unlink()
    ng = subprocess.run([sys.executable, str(doctor), str(root)],
                        capture_output=True, text=True)
    checks.append((f"{form} missing one fails", ng.returncode == 1))

# Broken memory DB with a search-test row must be reported, not pass.
root = pathlib.Path(tempfile.mkdtemp())
place(root, "フル")
(root / "memory-db/search_test.tsv").write_text("query\texpected_id\tnote\n記憶\t1\tx\n")
(root / "memory-db/memory.db").write_bytes(b"not a database")
broken = subprocess.run([sys.executable, str(doctor), str(root)],
                        capture_output=True, text=True)
checks.append(("broken db fails", broken.returncode == 1))

# Registry-side source: the four skill files are not required.
root = pathlib.Path(tempfile.mkdtemp())
(root / "agents").mkdir()
(root / "agents/cat.md").write_text("# カテゴリ\n")
reg_header = header_for("部分").replace("スキル登録の正本：索引",
                                        "スキル登録の正本：登録側")
(root / "AGENTS.md").write_text(reg_header)
(root / "intake_checklist.md").write_text(contents["intake_checklist.md"])
(root / "todo.md").write_text(contents["todo.md"])
reg = subprocess.run([sys.executable, str(doctor), str(root)], capture_output=True, text=True)
checks.append(("registry-side passes without skill files", reg.returncode == 0))
(root / "AGENTS.md").write_text(reg_header.replace("、スキル登録の正本：登録側", ""))
reg = subprocess.run([sys.executable, str(doctor), str(root)], capture_output=True, text=True)
checks.append(("missing registry record fails", reg.returncode == 1))
(root / "AGENTS.md").write_text(reg_header.replace("登録側", "不明"))
reg = subprocess.run([sys.executable, str(doctor), str(root)], capture_output=True, text=True)
checks.append(("invalid registry record fails", reg.returncode == 1))

root = pathlib.Path(tempfile.mkdtemp())
(root / "agents").mkdir(); (root / "agents/cat.md").write_text("# カテゴリ\n")
(root / "AGENTS.md").write_text(reg_header.replace("導入形：部分", "導入形：完成形"))
(root / "intake_checklist.md").write_text(contents["intake_checklist.md"])
(root / "todo.md").write_text(contents["todo.md"])
r = subprocess.run([sys.executable, str(doctor), str(root)], capture_output=True, text=True)
checks.append(("completed form passes", r.returncode == 0))
(root / "AGENTS.md").write_text(reg_header.replace("導入形：部分", "導入形：不明形"))
r = subprocess.run([sys.executable, str(doctor), str(root)], capture_output=True, text=True)
checks.append(("invalid form fails", r.returncode == 1 and "invalid introduction form" in r.stdout))

# Unindexed row: a memory present in memories but absent from mem_fts
# must be reported; a valid search-test row over an indexed memory passes.
root = pathlib.Path(tempfile.mkdtemp())
place(root, "フル")
dbp = root / "memory-db/memory.db"
make_db(dbp, [(1, "s", "記憶の要約", "記憶の本文です", "active")])
(root / "memory-db/MEMORY_index.md").write_text("# MEMORY.md\n## s\n- [1] 記憶の要約\n")
(root / "memory-db/search_test.tsv").write_text("query\texpected_id\tnote\n記憶の要約\t1\tx\n")
r = subprocess.run([sys.executable, str(doctor), str(root)], capture_output=True, text=True)
checks.append(("valid search test row passes", r.returncode == 0))
c = sqlite3.connect(dbp)
c.execute("INSERT INTO memories(id,section,summary,body,status,uses)"
          " VALUES(2,'s','未索引の要約','未索引の本文です','active',0)")
c.commit(); c.close()
r = subprocess.run([sys.executable, str(doctor), str(root)], capture_output=True, text=True)
checks.append(("unindexed row fails", r.returncode == 1 and "mem_fts contents differ" in r.stdout))
(root / "memory-db/memory-db-daily.service").write_text("[Service]\nExecStart=/usr/bin/python3 /path/to/muse-setup-kit/tools/memory-db/daily.py\n")
r = subprocess.run([sys.executable, str(doctor), str(root)], capture_output=True, text=True)
checks.append(("systemd placeholder fails", r.returncode == 1 and "systemd placeholder" in r.stdout))

# Empty tool file, header-only search test over existing memories,
# stale FTS content, timer without service, and a memory-source record
# contradicting the form must each be reported.
(root / "memory-db/mem.py").write_text("")
r = subprocess.run([sys.executable, str(doctor), str(root)], capture_output=True, text=True)
checks.append(("empty tool file fails", r.returncode == 1 and "empty" in r.stdout))
shutil.copy(real_tools / "mem.py", root / "memory-db/mem.py")
(root / "memory-db/search_test.tsv").write_text("query\texpected_id\tnote\n")
r = subprocess.run([sys.executable, str(doctor), str(root)], capture_output=True, text=True)
checks.append(("empty search test with memories fails",
               r.returncode == 1 and "search_test has no rows" in r.stdout))
(root / "memory-db/search_test.tsv").write_text("query\texpected_id\tnote\n記憶の要約\t1\tx\n")
c = sqlite3.connect(dbp)
c.execute("DELETE FROM memories WHERE id=2")
c.execute("UPDATE memories SET summary='書き換えた要約です' WHERE id=1")
c.commit(); c.close()
r = subprocess.run([sys.executable, str(doctor), str(root)], capture_output=True, text=True)
checks.append(("stale fts content fails",
               r.returncode == 1 and "mem_fts contents differ" in r.stdout))
(root / "memory-db/memory-db-daily.service").unlink()
(root / "memory-db/memory-db-daily.timer").write_text("[Timer]\nOnCalendar=daily\n")
r = subprocess.run([sys.executable, str(doctor), str(root)], capture_output=True, text=True)
checks.append(("timer without service fails",
               r.returncode == 1 and "timer without service" in r.stdout))
(root / "AGENTS.md").write_text(header_for("フル").replace("データベース", "既存の記憶"))
r = subprocess.run([sys.executable, str(doctor), str(root)], capture_output=True, text=True)
checks.append(("memory source contradicting form fails",
               r.returncode == 1 and "memory source" in r.stdout))

# Comment-only tool, standalone FTS, timer without [Install], memory
# index mismatch, newer schema, and a git-tracked personal record.
(root / "memory-db/mem.py").write_text("# SCHEMA_VERSION mem_fts content='memories'\n")
r = subprocess.run([sys.executable, str(doctor), str(root)],
                   capture_output=True, text=True)
checks.append(("comment-only tool fails",
               r.returncode == 1 and "does not look like" in r.stdout))
shutil.copy(real_tools / "mem.py", root / "memory-db/mem.py")
(root / "AGENTS.md").write_text(header_for("フル"))
c = sqlite3.connect(dbp)
c.execute("UPDATE memories SET summary='記憶の要約' WHERE id=1")
c.execute("INSERT INTO mem_fts(mem_fts) VALUES('rebuild')")
c.commit(); c.close()
(root / "memory-db/memory-db-daily.timer").write_text(
    "[Unit]\n[Timer]\nOnCalendar=daily\n")
(root / "memory-db/memory-db-daily.service").write_text(
    "[Unit]\n[Service]\nExecStart=/usr/bin/python3 "
    + str(root / "memory-db/daily.py") + "\n")
r = subprocess.run([sys.executable, str(doctor), str(root)],
                   capture_output=True, text=True)
checks.append(("timer without Install fails",
               r.returncode == 1 and "timers.target" in r.stdout))
(root / "memory-db/memory-db-daily.timer").write_text(
    "[Unit]\n[Timer]\nOnCalendar=daily\n[Install]\nWantedBy=timers.target\n")
(root / "memory-db/MEMORY_index.md").write_text("# MEMORY.md\n- [99] s: 無い\n")
r = subprocess.run([sys.executable, str(doctor), str(root)],
                   capture_output=True, text=True)
checks.append(("memory index mismatch fails",
               r.returncode == 1 and "memory index ids differ" in r.stdout))
(root / "memory-db/MEMORY_index.md").write_text("# MEMORY.md\n## s\n- [1] 記憶の要約\n")
c = sqlite3.connect(dbp)
c.execute("DROP TABLE mem_fts")
c.execute("CREATE VIRTUAL TABLE mem_fts USING fts5(summary, body,"
          " tokenize='trigram')")
c.execute("INSERT INTO mem_fts(rowid,summary,body)"
          " VALUES(1,'記憶の要約','記憶の本文です')")
c.commit(); c.close()
r = subprocess.run([sys.executable, str(doctor), str(root)],
                   capture_output=True, text=True)
checks.append(("standalone fts fails",
               r.returncode == 1 and "external-content" in r.stdout))
make_db(dbp, [(1, "s", "記憶の要約", "記憶の本文です", "active")])
c = sqlite3.connect(dbp)
c.execute("PRAGMA user_version=99"); c.commit(); c.close()
r = subprocess.run([sys.executable, str(doctor), str(root)],
                   capture_output=True, text=True)
checks.append(("newer schema fails",
               r.returncode == 1 and "schema newer" in r.stdout))
c = sqlite3.connect(dbp)
c.execute("PRAGMA user_version=1"); c.commit(); c.close()
subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
(root / "MEMORY.md").write_text("# 個人の目次\n")
subprocess.run(["git", "-C", str(root), "add", "-f", "MEMORY.md"], check=True)
r = subprocess.run([sys.executable, str(doctor), str(root)],
                   capture_output=True, text=True)
checks.append(("tracked personal record fails",
               r.returncode == 1 and "tracked by git" in r.stdout))

# String stub tool (right names and strings, empty bodies), systemd
# keys in comments / wrong sections, registry-side index records,
# stale extra FTS terms, secret in DB, unignored personal record,
# index summary mismatch, daily service index-path mismatch.
(root / "memory-db/mem.py").write_text(
    "def conn(): pass\ndef search(q): pass\ndef add(a,b,c): pass\n"
    "def update(i,a,b): pass\ndef index(): pass\ndef reorg(): pass\n"
    "X = \"content='memories' mem_fts\"\n")
r = subprocess.run([sys.executable, str(doctor), str(root)],
                   capture_output=True, text=True)
checks.append(("string stub tool fails",
               r.returncode == 1 and "does not look like" in r.stdout))
shutil.copy(real_tools / "mem.py", root / "memory-db/mem.py")
(root / "memory-db/memory-db-daily.service").write_text(
    "# [Unit]\n[Service]\nType=oneshot\nExecStart=/usr/bin/python3 "
    + str(root / "memory-db/daily.py") + "\n")
r = subprocess.run([sys.executable, str(doctor), str(root)],
                   capture_output=True, text=True)
checks.append(("systemd comment section fails",
               r.returncode == 1 and "without [Unit]" in r.stdout))
(root / "memory-db/memory-db-daily.service").write_text(
    "[Unit]\nExecStart=/usr/bin/python3 " + str(root / "memory-db/daily.py")
    + "\n[Service]\nType=oneshot\n")
r = subprocess.run([sys.executable, str(doctor), str(root)],
                   capture_output=True, text=True)
checks.append(("systemd ExecStart in wrong section fails",
               r.returncode == 1 and "without ExecStart" in r.stdout))
(root / "memory-db/memory-db-daily.service").write_text(
    "[Unit]\n[Service]\nType=oneshot\n"
    "Environment=MEMORY_INDEX=/tmp/elsewhere.md\n"
    "ExecStart=/usr/bin/python3 " + str(root / "memory-db/daily.py") + "\n")
r = subprocess.run([sys.executable, str(doctor), str(root)],
                   capture_output=True, text=True)
checks.append(("systemd MEMORY_INDEX mismatch fails",
               r.returncode == 1 and "MEMORY_INDEX differs" in r.stdout))
(root / "memory-db/memory-db-daily.service").write_text(
    "[Unit]\n[Service]\nType=oneshot\nExecStart=/usr/bin/python3 "
    + str(root / "memory-db/daily.py") + "\n")
# Stale extra FTS terms: current text matches, old terms remain indexed.
c = sqlite3.connect(dbp)
c.execute("INSERT INTO mem_fts(rowid,summary,body)"
          " VALUES(1,'記憶の要約','古い残りの本文です')")
c.commit(); c.close()
r = subprocess.run([sys.executable, str(doctor), str(root)],
                   capture_output=True, text=True)
checks.append(("stale extra fts terms fail",
               r.returncode == 1 and "mem_fts contents differ" in r.stdout))
make_db(dbp, [(1, "s", "記憶の要約", "記憶の本文です", "active")])
(root / "memory-db/MEMORY_index.md").write_text(
    "# MEMORY.md\n## s\n- [1] 違う説明\n")
r = subprocess.run([sys.executable, str(doctor), str(root)],
                   capture_output=True, text=True)
checks.append(("memory index summary mismatch fails",
               r.returncode == 1 and "memory index ids differ" in r.stdout))
(root / "memory-db/MEMORY_index.md").write_text(
    "# MEMORY.md\n## s\n- [1] 記憶の要約\n")
fake = "ghp_" + "A" * 24
c = sqlite3.connect(dbp)
c.execute("UPDATE memories SET body=? WHERE id=1", ("token " + fake,))
c.execute("INSERT INTO mem_fts(mem_fts) VALUES('rebuild')")
c.commit(); c.close()
r = subprocess.run([sys.executable, str(doctor), str(root)],
                   capture_output=True, text=True)
checks.append(("secret in database fails without quoting",
               r.returncode == 1 and "secret-like text in memory 1" in r.stdout
               and fake not in r.stdout))
make_db(dbp, [(1, "s", "記憶の要約", "記憶の本文です", "active")])
(root / "todo2.md").write_text("# x\n")
(root / "sub").mkdir(exist_ok=True)
(root / "sub/todo.md").write_text("# 個人\n")
r = subprocess.run([sys.executable, str(doctor), str(root)],
                   capture_output=True, text=True)
checks.append(("unignored personal record fails",
               r.returncode == 1 and "not ignored by git" in r.stdout))
(root / "sub/todo.md").unlink(); (root / "todo2.md").unlink()
# Registry-side source with index-side records placed.
root2 = pathlib.Path(tempfile.mkdtemp())
place(root2, "部分")
(root2 / "AGENTS.md").write_text(
    header_for("部分").replace("スキル登録の正本：索引",
                               "スキル登録の正本：登録側"))
r = subprocess.run([sys.executable, str(doctor), str(root2)],
                   capture_output=True, text=True)
checks.append(("registry-side with index records fails",
               r.returncode == 1 and "registry is source" in r.stdout))


bogus = subprocess.run([sys.executable, str(doctor), "--form", "bogus", "."],
                       capture_output=True, text=True)
checks.append(("bogus form rejected", bogus.returncode == 2))

for name, ok in checks:
    print(name, "ok" if ok else "FAIL")
print(f"{sum(ok for _, ok in checks)}/{len(checks)}")
sys.exit(0 if all(ok for _, ok in checks) else 1)

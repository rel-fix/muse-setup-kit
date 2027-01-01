#!/usr/bin/env python3
"""Fixture test for doctor.py: each introduction form passes when
complete and fails when one required file is missing."""
import pathlib, sqlite3, subprocess, sys, tempfile

doctor = pathlib.Path(__file__).parent / "doctor.py"
forms = {
    "最小": ["AGENTS.md", "intake_checklist.md"],
    "部分": ["AGENTS.md", "intake_checklist.md", "skill-library/INDEX.md",
             "skill-library/usage.tsv", "skill-library/evaluation_list.md",
             "skill-library/missed_openings.tsv", "todo.md"],
    "フル": ["AGENTS.md", "intake_checklist.md", "skill-library/INDEX.md",
             "skill-library/usage.tsv", "skill-library/evaluation_list.md",
             "skill-library/missed_openings.tsv", "memory-db/mem.py",
             "memory-db/daily.py", "memory-db/search_test.tsv", "todo.md",
             "memory-db/memory.db"],
}
contents = {
    "skill-library/usage.tsv": "date\tname\tscene\taggregated\n",
    "skill-library/missed_openings.tsv": "date\tscene\tmissed\tkind\treview_by\n",
    "memory-db/search_test.tsv": "query\texpected_id\tnote\n",
    "memory-db/mem.py": "# SCHEMA_VERSION mem_fts\n",
    "memory-db/daily.py": "# memory_backup_ daily.lock\n",
}
def header_for(form):
    source = "データベース" if form == "フル" else "既存の記憶"
    tool = "記憶ツールの置き場所：memory-db、" if form == "フル" else ""
    return f"- 導入形：{form}、記憶の正本：{source}、{tool}todoの置き場所：todo.md、スキル登録の正本：索引\n"

checks = []
for form, files in forms.items():
    root = pathlib.Path(tempfile.mkdtemp())
    for f in files:
        p = root / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(header_for(form) if f == "AGENTS.md" else contents.get(f, "# x\n"))
    if f.endswith("memory.db"):
        p.unlink(); c = sqlite3.connect(p); c.execute("CREATE TABLE memories(id INTEGER, section TEXT, summary TEXT, body TEXT, status TEXT, valid_from TEXT, valid_to TEXT, uses INTEGER, last_used TEXT, updated TEXT)"); c.execute("CREATE VIRTUAL TABLE mem_fts USING fts5(summary, body, tokenize='trigram')")
        c.commit(); c.close()
    ok = subprocess.run([sys.executable, str(doctor), str(root)],
                        capture_output=True, text=True)
    checks.append((f"{form} complete passes", ok.returncode == 0))
    (root / files[-1]).unlink()
    ng = subprocess.run([sys.executable, str(doctor), str(root)],
                        capture_output=True, text=True)
    checks.append((f"{form} missing one fails", ng.returncode == 1))

# Broken memory DB with a search-test row must be reported, not pass.
root = pathlib.Path(tempfile.mkdtemp())
for f in forms["フル"]:
    p = root / f
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(header_for("フル") if f == "AGENTS.md" else contents.get(f, "# x\n"))
(root / "memory-db/search_test.tsv").write_text("query\texpected_id\tnote\n記憶\t1\tx\n")
(root / "memory-db/memory.db").write_bytes(b"not a database")
broken = subprocess.run([sys.executable, str(doctor), str(root)],
                        capture_output=True, text=True)
checks.append(("broken db fails", broken.returncode == 1))

# Registry-side source: the four skill files are not required.
root = pathlib.Path(tempfile.mkdtemp())
(root / "AGENTS.md").write_text("- 導入形：部分、記憶の正本：既存の記憶、todoの置き場所：todo.md、スキル登録の正本：登録側\n")
(root / "intake_checklist.md").write_text("# x\n"); (root / "todo.md").write_text("# x\n")
reg = subprocess.run([sys.executable, str(doctor), str(root)], capture_output=True, text=True)
checks.append(("registry-side passes without skill files", reg.returncode == 0))
(root / "AGENTS.md").write_text("- 導入形：部分、記憶の正本：既存の記憶、todoの置き場所：todo.md\n")
reg = subprocess.run([sys.executable, str(doctor), str(root)], capture_output=True, text=True)
checks.append(("missing registry record fails", reg.returncode == 1))
(root / "AGENTS.md").write_text("- 導入形：部分、記憶の正本：既存の記憶、todoの置き場所：todo.md、スキル登録の正本：不明\n")
reg = subprocess.run([sys.executable, str(doctor), str(root)], capture_output=True, text=True)
checks.append(("invalid registry record fails", reg.returncode == 1))

root = pathlib.Path(tempfile.mkdtemp())
(root / "AGENTS.md").write_text("- 導入形：完成形、記憶の正本：既存の記憶、todoの置き場所：todo.md、スキル登録の正本：登録側\n")
(root / "intake_checklist.md").write_text("# x\n"); (root / "todo.md").write_text("# x\n")
r = subprocess.run([sys.executable, str(doctor), str(root)], capture_output=True, text=True)
checks.append(("completed form passes", r.returncode == 0))
(root / "AGENTS.md").write_text("- 導入形：不明形、記憶の正本：既存の記憶、todoの置き場所：todo.md、スキル登録の正本：登録側\n")
r = subprocess.run([sys.executable, str(doctor), str(root)], capture_output=True, text=True)
checks.append(("invalid form fails", r.returncode == 1 and "invalid introduction form" in r.stdout))

# Unindexed row: a memory present in memories but absent from mem_fts
# must be reported; a valid search-test row over an indexed memory passes.
root = pathlib.Path(tempfile.mkdtemp())
for f in forms["フル"]:
    p = root / f
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(header_for("フル") if f == "AGENTS.md" else contents.get(f, "# x\n"))
dbp = root / "memory-db/memory.db"; dbp.unlink()
c = sqlite3.connect(dbp)
c.execute("CREATE TABLE memories(id INTEGER, section TEXT, summary TEXT, body TEXT, status TEXT, valid_from TEXT, valid_to TEXT, uses INTEGER, last_used TEXT, updated TEXT)")
c.execute("CREATE VIRTUAL TABLE mem_fts USING fts5(summary, body, tokenize='trigram')")
c.execute("INSERT INTO memories VALUES(1,'s','記憶の要約','記憶の本文','active',NULL,NULL,0,NULL,NULL)")
c.execute("INSERT INTO mem_fts(rowid,summary,body) VALUES(1,'記憶の要約','記憶の本文')")
c.commit(); c.close()
(root / "memory-db/search_test.tsv").write_text("query\texpected_id\tnote\n記憶の要約\t1\tx\n")
r = subprocess.run([sys.executable, str(doctor), str(root)], capture_output=True, text=True)
checks.append(("valid search test row passes", r.returncode == 0))
c = sqlite3.connect(dbp)
c.execute("INSERT INTO memories VALUES(2,'s','未索引の要約','未索引の本文','active',NULL,NULL,0,NULL,NULL)")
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
(root / "memory-db/mem.py").write_text(contents["memory-db/mem.py"])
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

bogus = subprocess.run([sys.executable, str(doctor), "--form", "bogus", "."],
                       capture_output=True, text=True)
checks.append(("bogus form rejected", bogus.returncode == 2))

for name, ok in checks:
    print(name, "ok" if ok else "FAIL")
print(f"{sum(ok for _, ok in checks)}/{len(checks)}")
sys.exit(0 if all(ok for _, ok in checks) else 1)

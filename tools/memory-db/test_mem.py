#!/usr/bin/env python3
"""Self-test for mem.py on a throwaway database. Run: python3 test_mem.py"""
import pathlib, tempfile, sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import mem

mem.DB = pathlib.Path(tempfile.mkdtemp()) / "memory.db"

a = mem.add("進行中", "検索試験の対象メモリ", "本文に含まれる独特な語彙テスト用の文章です。")
b = mem.add("進行中", "期限切れのメモリ", "期限を過ぎたら目次から外れる。", deadline="2000-01-01")

checks = []
ids = [r[0] for r in mem.search("独特な語彙", 5)]
checks.append(("search finds body text", a in ids))
checks.append(("get returns body", "独特な語彙" in mem.get(a)[3]))
checks.append(("miss is recorded", mem.search_logged("存在しない語彙xyz") == []
               and any(q == "存在しない語彙xyz" for q, _ in mem.misses())))
mem.update(a, "検索試験の対象メモリ（更新）", "書き換えた本文。")
checks.append(("update keeps history",
               mem.conn().execute("SELECT COUNT(*) FROM history WHERE memory_id=?", (a,)).fetchone()[0] == 1))
mem.reorg()
index_ids = [r[0] for r in mem.index()]
checks.append(("past deadline leaves index", b not in index_ids and a in index_ids))

for name, ok in checks:
    print(name, "ok" if ok else "FAIL")
print(f"{sum(ok for _, ok in checks)}/{len(checks)}")
sys.exit(0 if all(ok for _, ok in checks) else 1)

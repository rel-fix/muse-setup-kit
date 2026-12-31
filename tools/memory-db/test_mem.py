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
mem.reorg()
index_ids = [r[0] for r in mem.index()]
checks.append(("past deadline leaves index", b not in index_ids and a in index_ids))

for name, ok in checks:
    print(name, "ok" if ok else "FAIL")
print(f"{sum(ok for _, ok in checks)}/{len(checks)}")
sys.exit(0 if all(ok for _, ok in checks) else 1)

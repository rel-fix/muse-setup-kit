#!/usr/bin/env python3
"""Check an applied muse-setup-kit environment for wiring mistakes.

Usage: python3 doctor.py [root] [--form minimal|partial|full]

The introduction form recorded in AGENTS.md is the default; an explicit
--form that differs is reported as an issue and noted as an override.
For the full form, the memory tool folder recorded in AGENTS.md
(記憶ツールの置き場所) must hold mem.py, daily.py, search_test.tsv and
memory.db. Checks are mechanical only and read-only: nothing is fixed
automatically and the search test opens the database read-only, so no
tables are created or migrated. Exit code is 1 when any issue is found,
2 for usage errors.
"""
import argparse, pathlib, re, sqlite3, sys

parser = argparse.ArgumentParser()
parser.add_argument("root", nargs="?", default=".")
parser.add_argument("--form", choices=["minimal", "partial", "full",
                                       "最小", "部分", "フル", "完成形", "記憶DB移行形"])
ns = parser.parse_args()
root = pathlib.Path(ns.root)
issues, notes = [], []
if not root.is_dir():
    print(f"issues: 1\n- root not found: {root}")
    sys.exit(1)

agents = root / "AGENTS.md"
intake = root / "intake_checklist.md"
index = root / "skill-library" / "INDEX.md"
usage = root / "skill-library" / "usage.tsv"
missed = root / "skill-library" / "missed_openings.tsv"
evaluation = root / "skill-library" / "evaluation_list.md"

form_names = {"最小": "minimal", "部分": "partial", "フル": "full", "完成形": "partial", "記憶DB移行形": "full"}
recorded_form = memory_dir = None
if agents.exists():
    text = "\n".join(agents.read_text(errors="replace").splitlines()[:10])  # header records only
    m = re.search(r"導入形[:：]\s*(最小|部分|フル|完成形|記憶DB移行形)(?=[、\s<]|$)", text)
    if m:
        recorded_form = form_names[m.group(1)]
    m = re.search(r"記憶ツールの置き場所[:：]\s*([^\s、<]+)", text)
    if m:
        memory_dir = pathlib.Path(m.group(1))
        if not memory_dir.is_absolute():
            memory_dir = root / memory_dir
explicit_form = form_names.get(ns.form, ns.form)
form = explicit_form or recorded_form or "partial"
if agents.exists():
    header = "\n".join(agents.read_text(errors="replace").splitlines()[:10])
    m = re.search(r"記憶の正本[:：]\s*([^\s、<]+)", header)
    expected_source = "データベース" if form == "full" else "既存の記憶"
    if not m:
        issues.append("memory source not recorded in AGENTS.md")
    elif m.group(1) != expected_source:
        issues.append(f"memory source {m.group(1)} does not match form {form}")
    if form != "full" and memory_dir is not None:
        issues.append("memory tool folder recorded but form is not full")
if recorded_form is None and agents.exists():
    header = "\n".join(agents.read_text(errors="replace").splitlines()[:10])
    m = re.search(r"導入形[:：]\s*([^\s、<]+)", header)
    issues.append(f"invalid introduction form: {m.group(1)}" if m else "introduction form not recorded in AGENTS.md")
if explicit_form and recorded_form and explicit_form != recorded_form:
    issues.append(f"form override: recorded {recorded_form}, checked as {explicit_form}")
    notes.append(f"form overridden: {recorded_form} -> {explicit_form}")
notes.append(f"form: {form}")

required = [agents, intake]
if form in ("partial", "full"):
    header = "\n".join(agents.read_text(errors="replace").splitlines()[:10]) if agents.exists() else ""
    m = re.search(r"スキル登録の正本[:：]\s*([^\s、<]+)", header)
    if not m:
        issues.append("skill registry source not recorded in AGENTS.md")
    elif m.group(1) not in ("登録側", "索引"):
        issues.append(f"invalid skill registry source: {m.group(1)}")
    elif m.group(1) == "索引":
        required += [index, usage, evaluation, missed]
    # todo is required unless AGENTS.md records an existing task manager.
    agents_text = "\n".join(agents.read_text(errors="replace").splitlines()[:10]) if agents.exists() else ""
    m = re.search(r"todoの置き場所[:：]\s*([^\s、<]+)", agents_text)
    if not m:
        issues.append("todo location not recorded in AGENTS.md")
    elif m.group(1).endswith("todo.md"):
        todo_path = pathlib.Path(m.group(1))
        required.append(todo_path if todo_path.is_absolute() else root / todo_path)
    elif m.group(1) != "既存のタスク管理":
        issues.append(f"invalid todo location: {m.group(1)}")
if form == "full":
    if memory_dir is None:
        issues.append("memory tool folder not recorded in AGENTS.md")
    else:
        required += [memory_dir / "mem.py", memory_dir / "daily.py",
                     memory_dir / "search_test.tsv", memory_dir / "memory.db"]
tool_markers = {"mem.py": ("SCHEMA_VERSION", "mem_fts"),
                "daily.py": ("memory_backup_", "daily.lock")}
for f in required:
    if f.exists() and not f.is_file():
        issues.append(f"required path is not a file {f}")
    if f.is_file() and f.stat().st_size == 0:
        issues.append(f"required file is empty {f.name}")
    if f.name in tool_markers and f.is_file():
        body = f.read_text(errors="replace")
        if not all(mark in body for mark in tool_markers[f.name]):
            issues.append(f"tool file does not look like {f.name}: {f}")
    if f.suffix == ".py" and f.is_file():
        try:
            compile(f.read_text(errors="replace"), str(f), "exec")
        except SyntaxError as e:
            issues.append(f"python syntax error {f.name}: {e}")
    if not f.exists():
        try:
            name = f.relative_to(root)
        except ValueError:
            name = f
        issues.append(f"missing required file {name}")

def check_placeholders(path):
    if not path.exists():
        return
    for n, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
        for m in re.findall(r"<[^<>\s][^<>]*>", line):
            if m not in ("<id>", "<term>", "<語>"):
                issues.append(f"placeholder {path.name}:{n} {m}")

def check_paths(path, pattern):
    if not path.exists():
        return
    for n, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
        for p in re.findall(pattern, line):
            if "<" in p or p.startswith(("http://", "https://")):
                continue
            if not (root / p).exists() and not pathlib.Path(p).exists():
                issues.append(f"missing path {path.name}:{n} {p}")

for f in (agents, intake, index):
    check_placeholders(f)
check_paths(index, r"`([^`]+/SKILL\.md)`")
check_paths(index, r"\|\s*([A-Za-z0-9_./-]+/SKILL\.md)\s*\|")
if agents.exists():
    for n, line in enumerate(agents.read_text(errors="replace").splitlines(), 1):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 3 and cells[1].endswith(".md") and "<" not in cells[1]:
            if not (root / cells[1]).exists():
                issues.append(f"missing category {agents.name}:{n} {cells[1]}")

# Internal links inside placed skills must resolve.
skill_root = root / "skill-library"
if skill_root.is_dir():
    for f in skill_root.rglob("SKILL.md"):
        for target in re.findall(r"\]\(([^)]+)\)", f.read_text(errors="replace")):
            if target.startswith(("http://", "https://", "#")):
                continue
            if not (f.parent / target.split("#")[0]).exists():
                issues.append(f"broken skill link {f.relative_to(root)} {target}")

def check_tsv(path, header, columns, date_first=True):
    if not path.exists():
        return []
    lines = [l for l in path.read_text(errors="replace").splitlines() if l.strip()]
    if not lines or lines[0] != header:
        issues.append(f"{path.name} header missing or wrong")
    rows = []
    for n, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
        if not line.strip() or line.startswith("#") or line == header:
            continue
        cols = line.split("\t")
        if len(cols) != columns or (date_first and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", cols[0])):
            issues.append(f"{path.name} format {path.name}:{n}")
        else:
            rows.append(cols)
    return rows

if usage.exists():
    _lines = [l for l in usage.read_text(errors="replace").splitlines() if l.strip()]
    if not _lines or _lines[0] not in ("date\tname\tscene", "date\tname\tscene\taggregated"):
        issues.append("usage.tsv header missing or wrong")
    for n, line in enumerate(usage.read_text(errors="replace").splitlines(), 1):
        if not line.strip() or line.startswith("#") or line in ("date\tname\tscene", "date\tname\tscene\taggregated"):
            continue
        cols = line.split("\t")
        if len(cols) not in (3, 4) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", cols[0]):
            issues.append(f"usage.tsv format usage.tsv:{n}")
check_tsv(missed, "date\tscene\tmissed\tkind\treview_by", 5)
if evaluation.exists():
    for n, line in enumerate(evaluation.read_text(errors="replace").splitlines(), 1):
        if line.startswith("|") and "---" not in line and "名前" not in line:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 2 and cells[1] not in ("候補", "精査済み", "取り込み済み", "見送り"):
                issues.append(f"evaluation status {evaluation.name}:{n} {cells[1]}")

# systemd units, when placed (under root or the memory tool folder):
# no template placeholder may remain, a service needs an ExecStart
# whose absolute targets exist, and a timer needs OnCalendar plus its
# service (same stem, or an explicit Unit=).
unit_dirs = [root] + ([memory_dir] if memory_dir is not None and memory_dir.is_dir() else [])
units, seen_units = [], set()
for d in unit_dirs:
    for unit in sorted(d.rglob("*.service")) + sorted(d.rglob("*.timer")):
        if unit.resolve() not in seen_units:
            seen_units.add(unit.resolve()); units.append(unit)
for unit in units:
    text = unit.read_text(errors="replace")
    try:
        shown = unit.relative_to(root)
    except ValueError:
        shown = unit
    if "/path/to/" in text:
        issues.append(f"systemd placeholder not replaced {shown}")
    if unit.suffix == ".service":
        starts = re.findall(r"^ExecStart=(.*)$", text, re.M)
        if not starts:
            issues.append(f"systemd service without ExecStart {unit.name}")
        for line in starts:
            tokens = [(t.split("=", 1)[-1] if "=" in t else t).strip("\"'").lstrip("-@+!:")
                      for t in line.split()]
            if tokens and not tokens[0].startswith("/"):
                issues.append(f"systemd ExecStart not absolute {unit.name} {tokens[0]}")
            for target in tokens:
                if target.startswith("/") and not pathlib.Path(target).exists():
                    issues.append(f"systemd ExecStart target missing {unit.name} {target}")
    else:
        if not re.search(r"^OnCalendar=", text, re.M):
            issues.append(f"systemd timer without OnCalendar {unit.name}")
        m = re.search(r"^Unit=(\S+)", text, re.M)
        service = unit.parent / (m.group(1) if m else unit.stem + ".service")
        if not service.exists():
            issues.append(f"systemd timer without service {unit.name}")

# Search test: format always; expectations only with a database, read-only.
test_tsvs = list(root.rglob("search_test.tsv"))
if memory_dir is not None:
    extra = memory_dir / "search_test.tsv"
    if extra.exists() and extra.resolve() not in [t.resolve() for t in test_tsvs]:
        test_tsvs.append(extra)
for test_tsv in test_tsvs:
    rows = check_tsv(test_tsv, "query\texpected_id\tnote", 3, date_first=False)
    db = test_tsv.parent / "memory.db"
    if form == "full" and not db.exists():
        continue  # already reported as a missing required file
    if not db.exists():
        if rows:
            issues.append(f"search_test without database {test_tsv}")
        continue
    try:
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        memory_count = c.execute("SELECT count(*) FROM memories").fetchone()[0]
        if form == "full" and memory_count and not rows:
            issues.append("search_test has no rows but memories exist")
        if not c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='mem_fts'").fetchone():
            issues.append("mem_fts table missing")
        else:
            # SELECT from an external-content FTS table reads the content
            # table, so it cannot see unindexed rows. The docsize shadow
            # table lists actually-indexed rowids; same-id content drift
            # is caught by MATCH-ing chunks of each row's own text.
            indexed = {r[0] for r in c.execute("SELECT id FROM mem_fts_docsize")}
            memories = c.execute("SELECT id, summary, body FROM memories").fetchall()
            if indexed != {r[0] for r in memories}:
                issues.append("mem_fts contents differ from memories")
            else:
                for mid, summary, body in memories:
                    chunks = []
                    for run in re.findall(r"[^\s]{3,}", f"{summary or ''} {body or ''}"):
                        chunks.append(run[:8])
                        if len(run) > 8:
                            chunks.append(run[-8:])
                    for chunk in chunks[:6]:
                        phrase = '"' + chunk.replace('"', '""') + '"'
                        if not c.execute("SELECT 1 FROM mem_fts WHERE mem_fts MATCH ?"
                                         " AND rowid=?", (phrase, mid)).fetchone():
                            issues.append("mem_fts contents differ from memories")
                            break
                    else:
                        continue
                    break
        sql = c.execute("SELECT sql FROM sqlite_master WHERE name='mem_fts'").fetchone()
        if sql and sql[0] and "trigram" not in sql[0]:
            issues.append("mem_fts tokenizer is not trigram")
        for cols in rows:
            if not cols[1].strip().isdigit():
                issues.append(f"search_test format {test_tsv.name} {cols[0]}")
                continue
            q = cols[0]
            now = __import__("datetime").datetime.now().isoformat(timespec="seconds")
            current = ("(m.valid_to IS NULL OR m.valid_to > ?)"
                       " AND (m.valid_from IS NULL OR m.valid_from <= ?)")
            if len(q) >= 3:
                found = c.execute(
                    "SELECT m.id FROM mem_fts f JOIN memories m ON m.id=f.rowid"
                    f" WHERE mem_fts MATCH ? AND {current} ORDER BY rank LIMIT 5",
                    (" OR ".join('"' + t.replace('"', '""') + '"' for t in q.split()), now, now)
                ).fetchall()
            else:
                like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
                found = c.execute(
                    f"SELECT m.id FROM memories m WHERE {current}"
                    " AND (m.summary LIKE ? ESCAPE '\\' OR m.body LIKE ? ESCAPE '\\') LIMIT 5",
                    (now, now, like, like)).fetchall()
            # Fill with character n-gram overlap, like the real search's
            # similar step, so paraphrase expectations are not false misses.
            if len(found) < 5:
                grams = {q[i:i+2] for i in range(len(q)-1)}
                scored = []
                for mid, summary, body in c.execute(
                        f"SELECT m.id,m.summary,m.body FROM memories m WHERE {current}",
                        (now, now)):
                    text = (summary or "") + (body or "")
                    score = sum(1 for g in grams if g in text)
                    if score >= 2:
                        scored.append((score, mid))
                for _, mid in sorted(scored, reverse=True):
                    if mid not in [r[0] for r in found]:
                        found.append((mid,))
                    if len(found) >= 5:
                        break
            if int(cols[1]) not in [r[0] for r in found]:
                issues.append(f"search_test miss {test_tsv.name} {q}")
        c.close()
    except sqlite3.Error as e:
        issues.append(f"search_test database unreadable: {e}")

for n in notes:
    print(n)
print(f"issues: {len(issues)}")
for i in issues:
    print("-", i)
sys.exit(1 if issues else 0)

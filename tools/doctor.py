#!/usr/bin/env python3
"""Check an applied muse-setup-kit environment for wiring mistakes.

Usage: python3 doctor.py [root] [--form minimal|partial|full]

The introduction form recorded in AGENTS.md is the default; an explicit
--form that differs is reported as an issue and noted as an override.
For the full form, the memory tool folder recorded in AGENTS.md
(記憶ツールの置き場所) must hold mem.py, daily.py, search_test.tsv and
memory.db, and the recorded memory index (記憶目次の置き場所) must list
exactly the memories the database would put in the index. A tool file
that only mentions the right words in comments is reported: mem.py must
define the tool's functions and daily.py must contain its backup, lock
and rebuild steps as code. Personal records tracked by git in the
placed folder are reported. Checks are mechanical only and read-only:
nothing is fixed
automatically and the search test opens the database read-only, so no
tables are created or migrated. Exit code is 1 when any issue is found,
2 for usage errors.
"""
import argparse, ast, pathlib, re, shlex, sqlite3, subprocess, sys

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
recorded_form = memory_dir = index_file = None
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
    m = re.search(r"記憶目次の置き場所[:：]\s*([^\s、<]+)", text)
    if m:
        index_file = pathlib.Path(m.group(1))
        if not index_file.is_absolute():
            index_file = root / index_file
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
    if form != "full" and index_file is not None:
        issues.append("memory index recorded but form is not full")
    if form == "full" and index_file is None:
        issues.append("memory index location not recorded in AGENTS.md")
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
    if index_file is not None:
        required.append(index_file)
# Substance checks: markers in comments do not count. mem.py must define
# the tool's functions; daily.py must carry its steps as string constants
# in code. Required documents must contain their defining sections, so a
# header-only or placeholder file is reported, not passed.
tool_functions = {"mem.py": {"conn", "search", "add", "update", "index",
                             "reorg"}}
tool_strings = {"mem.py": ("content='memories'", "mem_fts"),
                "daily.py": ("memory_backup_", "daily.lock", "rebuild_fts")}
doc_markers = {"AGENTS.md": ("安全側の最低限", "場面とカテゴリ"),
               "intake_checklist.md": ("分類", "宣言"),
               "INDEX.md": ("スキル名", "置き場所"),
               "evaluation_list.md": ("名前", "状態"),
               "todo.md": ("期限",)}
for f in required:
    if f.exists() and not f.is_file():
        issues.append(f"required path is not a file {f}")
    if f.is_file() and f.stat().st_size == 0:
        issues.append(f"required file is empty {f.name}")
    if f.is_file() and f.name in doc_markers:
        body = f.read_text(errors="replace")
        if not all(mark in body for mark in doc_markers[f.name]):
            issues.append(f"required document lacks its sections {f.name}")
    if f.suffix == ".py" and f.is_file():
        body = f.read_text(errors="replace")
        try:
            tree = ast.parse(body, str(f))
        except SyntaxError as e:
            issues.append(f"python syntax error {f.name}: {e}")
            tree = None
        if tree is not None and f.name in tool_strings:
            functions = {n.name for n in ast.walk(tree)
                         if isinstance(n, ast.FunctionDef)}
            strings = " ".join(n.value for n in ast.walk(tree)
                               if isinstance(n, ast.Constant)
                               and isinstance(n.value, str))
            strings += " " + " ".join(
                n.attr if isinstance(n, ast.Attribute) else n.id
                for n in ast.walk(tree)
                if isinstance(n, (ast.Attribute, ast.Name)))
            if not tool_functions.get(f.name, set()) <= functions or \
                    not all(mark in strings for mark in tool_strings[f.name]):
                issues.append(f"tool file does not look like {f.name}: {f}")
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
if index in required and index.exists():
    rows = [l for l in index.read_text(errors="replace").splitlines()
            if l.startswith("|") and "---" not in l and "スキル名" not in l]
    if not rows:
        issues.append("skill index has no rows")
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
    if "[Unit]" not in text:
        issues.append(f"systemd unit without [Unit] {unit.name}")
    if unit.suffix == ".service":
        if "[Service]" not in text:
            issues.append(f"systemd service without [Service] {unit.name}")
        starts = re.findall(r"^ExecStart=(.*)$", text, re.M)
        if not starts:
            issues.append(f"systemd service without ExecStart {unit.name}")
        for line in starts:
            try:
                raw = shlex.split(line)
            except ValueError:
                raw = line.split()
            tokens = []
            for t in raw:
                t = t.lstrip("-@+!:")
                if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", t):
                    t = t.split("=", 1)[1]  # env assignment value
                tokens.append(t)
            if tokens and not tokens[0].startswith("/"):
                issues.append(f"systemd ExecStart not absolute {unit.name} {tokens[0]}")
            for target in tokens:
                if "%" in target or "$" in target:
                    issues.append(f"systemd ExecStart unresolved {unit.name} {target}")
                elif target.startswith("/") and not pathlib.Path(target).exists():
                    issues.append(f"systemd ExecStart target missing {unit.name} {target}")
            if "memory-db-daily" in unit.name and \
                    not any(t.endswith("daily.py") for t in tokens):
                issues.append(f"systemd daily service does not run daily.py {unit.name}")
        for wd in re.findall(r"^WorkingDirectory=(\S+)", text, re.M):
            if not wd.startswith("/") or not pathlib.Path(wd).is_dir():
                issues.append(f"systemd WorkingDirectory missing {unit.name} {wd}")
    else:
        if "[Timer]" not in text:
            issues.append(f"systemd timer without [Timer] {unit.name}")
        if not re.search(r"^OnCalendar=\S", text, re.M):
            issues.append(f"systemd timer without OnCalendar {unit.name}")
        if not re.search(r"^WantedBy=timers\.target", text, re.M):
            issues.append(f"systemd timer not wanted by timers.target {unit.name}")
        m = re.search(r"^Unit=(\S+)", text, re.M)
        if m and not m.group(1).endswith(".service"):
            issues.append(f"systemd timer Unit is not a service {unit.name}")
        service = unit.parent / (m.group(1) if m else unit.stem + ".service")
        if not service.exists():
            issues.append(f"systemd timer without service {unit.name}")

# Personal records must not be tracked when the placed folder is a git
# repository (templates/ in the kit itself is excluded: those are the
# blank forms, not records).
if (root / ".git").exists():
    try:
        tracked = subprocess.run(["git", "-C", str(root), "ls-files"],
                                 capture_output=True, text=True,
                                 timeout=10).stdout.splitlines()
    except (OSError, subprocess.TimeoutExpired):
        tracked = []
    personal = re.compile(
        r"^(MEMORY\.md|MEMORY_index\.md|todo\.md)$"
        r"|^skill-library/(usage\.tsv|missed_openings\.tsv|evaluation_list\.md)$"
        r"|(^|/)(memory\.db|search_test\.tsv|log_copies\.tsv|"
        r"aggregation_start\.txt)$"
        r"|(^|/)audit_[^/]*\.md$"
        r"|(^|/)(\.env[^/]*|[^/]*credentials[^/]*|[^/]*secret[^/]*|"
        r"id_rsa[^/]*|id_ed25519[^/]*)$"
        r"|\.(db|db-wal|db-shm|db-journal|sqlite|sqlite3|pem|key|p12|pfx|"
        r"kdbx|bak|lock|log)$")
    for name in tracked:
        if not name.startswith("templates/") and personal.search(name):
            issues.append(f"personal record tracked by git {name}")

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
        tables = {r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
        for table in ("memories", "history", "search_misses", "relations"):
            if table not in tables:
                issues.append(f"database table missing {table}")
        mem_cols = {r[1] for r in c.execute("PRAGMA table_info(memories)")}
        for col in ("section", "summary", "body", "created", "updated",
                    "deadline", "status", "source", "uses", "last_used",
                    "valid_from", "valid_to", "recorded_at"):
            if col not in mem_cols:
                issues.append(f"memories column missing {col}")
        tool = test_tsv.parent / "mem.py"
        if tool.is_file():
            m = re.search(r"^SCHEMA_VERSION\s*=\s*(\d+)",
                          tool.read_text(errors="replace"), re.M)
            version = c.execute("PRAGMA user_version").fetchone()[0]
            if m and version > int(m.group(1)):
                issues.append("database schema newer than mem.py")
            elif m and version < int(m.group(1)):
                issues.append("database schema not migrated yet")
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
                    # Every 8-char piece of every run, not just the ends:
                    # drift in the middle of a long body must be caught.
                    chunks = []
                    for run in re.findall(r"[^\s]{3,}", f"{summary or ''} {body or ''}"):
                        chunks += [run[i:i + 8] for i in range(0, len(run), 8)
                                   if len(run[i:i + 8]) >= 3]
                    for chunk in dict.fromkeys(chunks):
                        phrase = '"' + chunk.replace('"', '""') + '"'
                        if not c.execute("SELECT 1 FROM mem_fts WHERE mem_fts MATCH ?"
                                         " AND rowid=?", (phrase, mid)).fetchone():
                            issues.append("mem_fts contents differ from memories")
                            break
                    else:
                        continue
                    break
        sql = c.execute("SELECT sql FROM sqlite_master WHERE name='mem_fts'").fetchone()
        if sql and sql[0]:
            if "trigram" not in sql[0]:
                issues.append("mem_fts tokenizer is not trigram")
            # Production form is external-content over memories; a
            # standalone FTS table drifts from the body it should mirror.
            if not re.search(r"content\s*=\s*['\"]memories['\"]", sql[0]) or \
                    not re.search(r"content_rowid\s*=\s*['\"]id['\"]", sql[0]):
                issues.append("mem_fts is not external-content over memories")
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

# Memory index reconciliation: the recorded index file must list exactly
# the ids the database puts in the index (active/waiting, currently valid).
if form == "full" and index_file is not None and index_file.is_file() \
        and memory_dir is not None and (memory_dir / "memory.db").is_file():
    try:
        c = sqlite3.connect(f"file:{memory_dir / 'memory.db'}?mode=ro", uri=True)
        now = __import__("datetime").datetime.now().isoformat(timespec="seconds")
        expected = {r[0] for r in c.execute(
            "SELECT id FROM memories WHERE status IN ('active','waiting')"
            " AND (valid_to IS NULL OR valid_to > ?)"
            " AND (valid_from IS NULL OR valid_from <= ?)", (now, now))}
        c.close()
        listed = [int(x) for x in re.findall(
            r"^- \[(\d+)\]", index_file.read_text(errors="replace"), re.M)]
        if len(listed) != len(set(listed)):
            issues.append("memory index lists an id twice")
        if set(listed) != expected:
            issues.append("memory index ids differ from database")
    except sqlite3.Error as e:
        issues.append(f"memory index check failed: {e}")

for n in notes:
    print(n)
print(f"issues: {len(issues)}")
for i in issues:
    print("-", i)
sys.exit(1 if issues else 0)

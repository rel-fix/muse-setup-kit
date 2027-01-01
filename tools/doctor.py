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
import argparse, ast, pathlib, re, shlex, sqlite3, subprocess, sys, tempfile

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
    expected_source = ("データベース" if (recorded_form or form) == "full"
                       else "既存の記憶")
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
if form == "minimal" and agents.exists():
    # Minimal keeps existing mechanisms, but the header still records
    # which ones, so a later reader can tell what the source of truth is.
    header = "\n".join(agents.read_text(errors="replace").splitlines()[:10])
    for label, allowed in (("スキル登録の正本", ("登録側", "索引")),
                           ("todoの置き場所", None)):
        m = re.search(label + r"[:：]\s*([^\s、<]+)", header)
        if not m:
            issues.append(f"{label} not recorded in AGENTS.md")
        elif allowed and m.group(1) not in allowed:
            issues.append(f"invalid {label}: {m.group(1)}")
        elif label == "todoの置き場所" and not (
                m.group(1).endswith("todo.md") or m.group(1) == "既存のタスク管理"):
            issues.append(f"invalid todo location: {m.group(1)}")
if form in ("partial", "full") and agents.exists():
    header = "\n".join(agents.read_text(errors="replace").splitlines()[:10])
    if not re.search(r"ログの許す置き場所[:：]\s*[^\s、<]+", header):
        issues.append("log location not recorded in AGENTS.md")
    if not re.search(r"キットの版[:：]\s*[^\s、<]+", header):
        issues.append("kit version not recorded in AGENTS.md")
if form == "full":
    if memory_dir is None:
        issues.append("memory tool folder not recorded in AGENTS.md")
    else:
        required += [memory_dir / "mem.py", memory_dir / "daily.py",
                     memory_dir / "search_test.tsv", memory_dir / "memory.db"]
    if index_file is not None:
        required.append(index_file)
# Substance checks: markers in comments or docstrings do not count,
# and neither do empty functions that only carry the right names.
# mem.py functions must contain their operations as code (calls and
# SQL string constants); daily.py must run its steps at top level.
# Required documents must contain their defining sections with the
# safety/branch content, so a header-only or keyword-stub file is
# reported, not passed.
def _code_strings(tree):
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                docstrings.add(id(first.value))
    return " ".join(n.value for n in ast.walk(tree)
                    if isinstance(n, ast.Constant) and isinstance(n.value, str)
                    and id(n) not in docstrings)

def _calls(node):
    names = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            if isinstance(n.func, ast.Name):
                names.add(n.func.id)
            elif isinstance(n.func, ast.Attribute):
                names.add(n.func.attr)
    return names

# function -> (required call names, required code-string fragments)
mem_requirements = {
    "conn": ({"execute", "connect"}, ("CREATE TABLE", "mem_fts", "content='memories'")),
    "search": ({"_search_fts", "_similar"}, ()),
    "add": ({"_check_secret", "_insert", "commit"}, ()),
    "update": ({"_check_secret", "_update"}, ()),
    "_update": ({"execute", "commit"}, ("INSERT INTO history", "UPDATE memories")),
    "index": ({"execute"}, ("status IN ('active','waiting')",)),
    "reorg": ({"execute"}, ("status='done'", "waiting")),
}
daily_calls = {"flock", "backup", "reorg", "rebuild_fts", "index", "replace", "link"}
doc_markers = {
    "AGENTS.md": ("安全側の最低限", "場面とカテゴリ", "承認", "秘密",
                  "外部コンテンツ", "制限兆候"),
    "intake_checklist.md": ("分類", "宣言", "秘密", "スキル", "記憶"),
    "INDEX.md": ("スキル名", "置き場所", "段階", "累計使用回数"),
    "evaluation_list.md": ("名前", "状態", "候補", "精査済み", "見送り"),
    "todo.md": ("期限", "内容", "状態"),
}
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
        if tree is not None and f.name == "mem.py":
            functions = {n.name: n for n in ast.walk(tree)
                         if isinstance(n, ast.FunctionDef)}
            ok = True
            for name, (calls, fragments) in mem_requirements.items():
                node = functions.get(name)
                if node is None or len(node.body) < 2 \
                        or not calls <= _calls(node) \
                        or not all(frag in _code_strings(node) for frag in fragments):
                    ok = False
            if not ok:
                issues.append(f"tool file does not look like {f.name}: {f}")
        if tree is not None and f.name == "daily.py":
            top = ast.Module(body=[n for n in tree.body
                                   if not isinstance(n, (ast.FunctionDef, ast.ClassDef))],
                             type_ignores=[])
            if not daily_calls <= _calls(top) \
                    or "daily.lock" not in _code_strings(tree) \
                    or "memory_backup_" not in _code_strings(tree):
                issues.append(f"tool file does not look like {f.name}: {f}")
    if not f.exists():
        try:
            name = f.relative_to(root)
        except ValueError:
            name = f
        issues.append(f"missing required file {name}")

# Branch artifacts: registry-side source of truth must not also carry
# the index-side records (double registration), and the memory skill
# belongs only to the full form.
if form in ("partial", "full") and agents.exists():
    header = "\n".join(agents.read_text(errors="replace").splitlines()[:10])
    m = re.search(r"スキル登録の正本[:：]\s*([^\s、<]+)", header)
    if m and m.group(1) == "登録側":
        for f in (index, usage, evaluation, missed):
            if f.exists():
                issues.append(f"index-side record placed but registry is source {f.name}")
if form != "full" and (root / "skill-library").is_dir():
    for skill in (root / "skill-library").rglob("sqlite_memory_index"):
        issues.append("sqlite_memory_index placed but form is not full")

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
# parsed by section (comments and keys in the wrong section do not
# count), no template placeholder may remain, a service needs an
# ExecStart in [Service] whose absolute targets exist, and a timer
# needs OnCalendar in [Timer], WantedBy=timers.target in [Install],
# and its service. A daily service must run the recorded daily.py
# with MEMORY_INDEX pointing at the recorded resident index.
def parse_unit(text):
    sections, current = {}, None
    lines, buf = [], ""
    for raw in text.splitlines():
        buf += raw.rstrip()
        if buf.endswith("\\"):
            buf = buf[:-1]; continue
        lines.append(buf); buf = ""
    if buf:
        lines.append(buf)
    for line in lines:
        line = line.strip()
        if not line or line[0] in "#;":
            continue
        m = re.fullmatch(r"\[([^\]]+)\]", line)
        if m:
            current = m.group(1); sections.setdefault(current, []); continue
        if current is None or "=" not in line:
            return None
        key, value = line.split("=", 1)
        sections[current].append((key.strip(), value.strip()))
    return sections

def unit_values(sections, section, key):
    return [v for k, v in sections.get(section, []) if k == key]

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
    sections = parse_unit(text)
    if sections is None:
        issues.append(f"systemd unit unparseable {unit.name}")
        continue
    if "Unit" not in sections:
        issues.append(f"systemd unit without [Unit] {unit.name}")
    if unit.suffix == ".service":
        if "Service" not in sections:
            issues.append(f"systemd service without [Service] {unit.name}")
        starts = [v for v in unit_values(sections, "Service", "ExecStart") if v]
        if not starts:
            issues.append(f"systemd service without ExecStart {unit.name}")
        types = unit_values(sections, "Service", "Type")
        if len(starts) > 1 and types != ["oneshot"]:
            issues.append(f"systemd multiple ExecStart needs Type=oneshot {unit.name}")
        env = {}
        for line in unit_values(sections, "Service", "Environment"):
            for token in shlex.split(line):
                if "=" in token:
                    k, v = token.split("=", 1); env[k] = v
        for line in starts:
            try:
                raw = shlex.split(line)
            except ValueError:
                issues.append(f"systemd ExecStart unparseable {unit.name}")
                continue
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
            if "memory-db-daily" in unit.name:
                if types != ["oneshot"]:
                    issues.append(f"systemd daily service is not Type=oneshot {unit.name}")
                daily_targets = [t for t in tokens if t.endswith("daily.py")]
                if not daily_targets:
                    issues.append(f"systemd daily service does not run daily.py {unit.name}")
                elif memory_dir is not None and \
                        pathlib.Path(daily_targets[0]).resolve() != (memory_dir / "daily.py").resolve():
                    issues.append(f"systemd daily service runs a different daily.py {unit.name}")
                if index_file is not None:
                    recorded = index_file if index_file.is_absolute() else root / index_file
                    default_index = (memory_dir / "MEMORY_index.md") if memory_dir else None
                    env_index = env.get("MEMORY_INDEX")
                    if env_index:
                        if pathlib.Path(env_index).resolve() != recorded.resolve():
                            issues.append(f"systemd MEMORY_INDEX differs from recorded index {unit.name}")
                    elif default_index is None or recorded.resolve() != default_index.resolve():
                        issues.append(f"systemd daily service does not set MEMORY_INDEX to recorded index {unit.name}")
        for wd in unit_values(sections, "Service", "WorkingDirectory"):
            if not wd.startswith("/") or not pathlib.Path(wd).is_dir():
                issues.append(f"systemd WorkingDirectory missing {unit.name} {wd}")
    else:
        if "Timer" not in sections:
            issues.append(f"systemd timer without [Timer] {unit.name}")
        calendars = [v for v in unit_values(sections, "Timer", "OnCalendar") if v]
        if not calendars:
            issues.append(f"systemd timer without OnCalendar {unit.name}")
        for cal in calendars:
            if not re.fullmatch(r"(daily|weekly|monthly|yearly|hourly|"
                                r"[A-Za-z]{3}(\.\.[A-Za-z]{3})?\s+)?"
                                r"[0-9*][0-9*,:./-]*"
                                r"(\s+[0-9*][0-9*,:./-]*)?"
                                r"(\s+[A-Za-z_]+/[A-Za-z_]+)?", cal):
                issues.append(f"systemd timer OnCalendar unparseable {unit.name} {cal}")
        if "timers.target" not in unit_values(sections, "Install", "WantedBy"):
            issues.append(f"systemd timer not wanted by timers.target {unit.name}")
        unit_refs = unit_values(sections, "Timer", "Unit")
        if len(unit_refs) > 1:
            issues.append(f"systemd timer has multiple Unit {unit.name}")
        if unit_refs and not unit_refs[0].endswith(".service"):
            issues.append(f"systemd timer Unit is not a service {unit.name}")
        service = unit.parent / (unit_refs[0] if unit_refs else unit.stem + ".service")
        if not service.exists():
            issues.append(f"systemd timer without service {unit.name}")

# Personal records must not be tracked, or left unignored, in any git
# repository covering the placed folder, the memory tool folder, or
# the recorded index (templates/ in the kit itself is excluded: those
# are the blank forms, not records). Secret-shaped text in placed
# records is reported by location only, never quoted.
personal = re.compile(
    r"(^|/)(MEMORY[^/]*\.md|todo\.md|usage\.tsv|missed_openings\.tsv|"
    r"evaluation_list\.md|memory\.db|search_test\.tsv|log_copies\.tsv|"
    r"aggregation_start\.txt|memory_backup_[^/]*)$"
    r"|(^|/)audit_[^/]*\.md$"
    r"|(^|/)(\.env[^/]*|\.envrc|\.netrc|\.npmrc|\.pypirc|"
    r"[^/]*credentials[^/]*|[^/]*secret[^/]*|[^/]*token[^/]*\.(json|txt|ya?ml)|"
    r"auth\.json|id_rsa[^/]*|id_ed25519[^/]*|[^/]*private[_-]?key[^/]*)$"
    r"|\.(db|db-wal|db-shm|db-journal|sqlite|sqlite3|sqlite-wal|sqlite-shm|"
    r"pem|key|p12|pfx|kdbx|keystore|jks|ovpn|bak|lock|log)$", re.I)
git_roots = []
for start_dir in [root, memory_dir, index_file.parent if index_file else None]:
    if start_dir is None:
        continue
    d = start_dir if start_dir.is_dir() else start_dir.parent
    for parent in [d, *d.parents]:
        if (parent / ".git").exists():
            if parent not in git_roots:
                git_roots.append(parent)
            break
for git_root in git_roots:
    try:
        tracked = subprocess.run(["git", "-C", str(git_root), "ls-files"],
                                 capture_output=True, text=True,
                                 timeout=10).stdout.splitlines()
        untracked = subprocess.run(
            ["git", "-C", str(git_root), "ls-files", "--others",
             "--exclude-standard"],
            capture_output=True, text=True, timeout=10).stdout.splitlines()
    except (OSError, subprocess.TimeoutExpired):
        tracked, untracked = [], []
    for name in tracked:
        if not name.startswith("templates/") and personal.search(name):
            issues.append(f"personal record tracked by git {name}")
    for name in untracked:
        if not name.startswith("templates/") and personal.search(name):
            issues.append(f"personal record not ignored by git {name}")

secret_patterns = [re.compile(x) for x in (
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"\bAKIA[0-9A-Z]{16}\b",
    r"\bghp_[A-Za-z0-9]{20,}\b",
    r"\bgithub_pat_[A-Za-z0-9_]{20,}\b",
    r"\bsk-[A-Za-z0-9_-]{20,}\b",
    r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b",
    r"\bBearer\s+[A-Za-z0-9._~+/=-]{20,}",
    r"\bAIza[0-9A-Za-z_-]{20,}\b",
    r"\bglpat-[A-Za-z0-9_-]{20,}\b",
    r"\bnpm_[A-Za-z0-9]{20,}\b",
    r"\bpypi-[A-Za-z0-9_-]{20,}\b",
    r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b",
    r"(?i)\b(?:password|passwd|api[_-]?key|access[_-]?token|client[_-]?secret)\s*[:=]\s*[^\s]{8,}",
    r"\b[a-z][a-z0-9+.-]*://[^\s/:@]+:[^\s/@]+@",
    r"AGE-SECRET-KEY-[A-Z0-9]{20,}",
)]
def looks_secret(text):
    return any(p.search(text or "") for p in secret_patterns)

for f in [agents, intake, index, usage, missed, evaluation]:
    if f.is_file():
        for n, line in enumerate(f.read_text(errors="replace").splitlines(), 1):
            if looks_secret(line):
                issues.append(f"secret-like text in record {f.name}:{n}")
if (root / "skill-library").is_dir():
    for f in (root / "skill-library").rglob("SKILL.md"):
        check_placeholders(f)
        for n, line in enumerate(f.read_text(errors="replace").splitlines(), 1):
            if looks_secret(line):
                issues.append(f"secret-like text in record {f.name}:{n}")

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
            # Bidirectional drift check: MATCH-ing chunks of the current
            # text only sees missing terms, not stale extra terms left
            # by a failed delete. Compare the indexed vocabulary of a
            # snapshot copy before and after a rebuild; the placed
            # database itself stays read-only.
            tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
            tmp.close()
            try:
                dest = sqlite3.connect(tmp.name)
                try:
                    c.backup(dest)
                finally:
                    dest.close()
                copy = sqlite3.connect(tmp.name)
                try:
                    def vocab():
                        copy.execute("DROP TABLE IF EXISTS mem_fts_vocab_check")
                        copy.execute("CREATE VIRTUAL TABLE mem_fts_vocab_check"
                                     " USING fts5vocab(mem_fts, 'instance')")
                        try:
                            return set(copy.execute(
                                "SELECT term,doc,offset"
                                " FROM mem_fts_vocab_check").fetchall())
                        finally:
                            copy.execute("DROP TABLE mem_fts_vocab_check")
                    before = vocab()
                    copy.execute("INSERT INTO mem_fts(mem_fts) VALUES('rebuild')")
                    if before != vocab():
                        issues.append("mem_fts contents differ from memories")
                finally:
                    copy.close()
            finally:
                pathlib.Path(tmp.name).unlink(missing_ok=True)
        # Secret-shaped text and unknown statuses inside the database
        # are reported by id only, never quoted.
        for mid, summary, body, source in c.execute(
                "SELECT id,summary,body,source FROM memories"):
            if looks_secret(summary) or looks_secret(body) or looks_secret(source):
                issues.append(f"secret-like text in memory {mid}")
        for mid, summary, body in c.execute(
                "SELECT memory_id,summary,body FROM history"):
            if looks_secret(summary) or looks_secret(body):
                issues.append(f"secret-like text in history of memory {mid}")
        for (q,) in c.execute("SELECT q FROM search_misses"):
            if looks_secret(q):
                issues.append("secret-like text in search_misses")
        for mid, status in c.execute(
                "SELECT id,status FROM memories WHERE status IS NULL"
                " OR status NOT IN ('active','waiting','done')"):
            issues.append(f"unknown memory status {mid} {status}")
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
            if looks_secret(cols[0]):
                issues.append(f"secret-like text in search_test {test_tsv.name}")
                continue
            if not cols[1].strip().isdigit():
                issues.append(f"search_test format {test_tsv.name} {cols[0]}")
                continue
            q = cols[0]
            now = __import__("datetime").datetime.now().isoformat(timespec="seconds")
            current = ("m.status IN ('active','waiting')"
                       " AND (m.valid_to IS NULL OR m.valid_to > ?)"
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

# Memory index reconciliation: the recorded resident index file must
# match the database exactly (section headings, order, ids, and the
# one-line summaries daily.py would generate), not just the id set.
def _one_line(text, limit=80):
    t = " ".join((text or "").split())
    return t if len(t) <= limit else t[:limit] + "…"

if form == "full" and index_file is not None and index_file.is_file() \
        and memory_dir is not None and (memory_dir / "memory.db").is_file():
    try:
        c = sqlite3.connect(f"file:{memory_dir / 'memory.db'}?mode=ro", uri=True)
        now = __import__("datetime").datetime.now().isoformat(timespec="seconds")
        rows = c.execute(
            "SELECT id,section,summary FROM memories"
            " WHERE status IN ('active','waiting')"
            " AND (valid_to IS NULL OR valid_to > ?)"
            " AND (valid_from IS NULL OR valid_from <= ?)"
            " ORDER BY section,id", (now, now)).fetchall()
        c.close()
        expected_lines, cur = [], ""
        for mid, section, summary in rows:
            if section != cur:
                cur = section; expected_lines.append(f"## {section}")
            expected_lines.append(f"- [{mid}] {_one_line(summary)}")
        actual = [l for l in index_file.read_text(errors="replace").splitlines()
                  if l.startswith("- [") or l.startswith("## ")]
        listed = [int(x) for x in re.findall(r"^- \[(\d+)\]", "\n".join(actual), re.M)]
        if len(listed) != len(set(listed)):
            issues.append("memory index lists an id twice")
        if actual != expected_lines:
            issues.append("memory index ids differ from database")
    except sqlite3.Error as e:
        issues.append(f"memory index check failed: {e}")

for n in notes:
    print(n)
print(f"issues: {len(issues)}")
for i in issues:
    print("-", i)
sys.exit(1 if issues else 0)

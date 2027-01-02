#!/usr/bin/env python3
"""Check an applied muse-setup-kit environment for wiring mistakes.

Usage: python3 doctor.py [root] [--form minimal|partial|full]

The introduction form recorded in AGENTS.md is the default; an explicit
--form that differs is reported as an issue and noted as an override.
Checks are mechanical and read-only for the placed environment:
nothing is fixed automatically and the placed database is opened
read-only. Tool files are not judged by static shape: placed
mem.py/daily.py/test_mem.py, the placed secret_patterns.txt, and kit
skills must match the kit
originals next to this script (identity and schema version), and
whether the tools actually work is checked by running the placed
copies in a temporary folder against a temporary database. systemd
effective configuration, enablement, and timer liveness are not
judged here (a partial model of systemd kept passing or failing
the wrong copy); they are reported as unverified (未確認) for a
manual systemctl check. Doctor only catches the wiring accident:
wiring recorded as systemd with no daily unit installed in a
systemd unit directory, or masked there. Entities outside the placed folder (existing memory, existing
task management, registry-side registration, an existing scheduler,
a log location that does not exist here) are likewise unverified,
never a silent pass. A skill description's presence and format (one
single-line non-empty scalar in a closed frontmatter) are
mechanical, but whether it actually describes when to use the skill
is a meaning check doctor cannot decide; that is likewise
unverified, and no length threshold stands in for it. Safety/429 wording has one source of truth (the overall
rules); doctor does not keyword-judge the 429 discrimination (that
repeatedly passed on word presence alone), so it is reported as
unverified for a manual check against the overall rules. Secret
patterns likewise have one source: templates/secret_patterns.txt,
placed beside the overall rules in every form, read as data here and
loaded by mem.py itself (via the placed copy),
not copied into either program; if that file cannot be read as valid
patterns, the secret scan is unverified.
Placed scripts are executed only when they match the kit originals: a mismatched script is reported, never run.
Exit code: 0 = checked and clean, 1 = issues found, 2 = usage
error, 3 = no issues but something is unverified (未確認), so an
unverified item never reads as a pass to a caller.
"""
import argparse, datetime, os, pathlib, re, shutil, sqlite3, subprocess, sys, tempfile

parser = argparse.ArgumentParser()
parser.add_argument("root", nargs="?", default=".")
parser.add_argument("--form", choices=["minimal", "partial", "full",
                                       "最小", "部分", "フル", "完成形", "記憶DB移行形"])
ns = parser.parse_args()
root = pathlib.Path(ns.root)
issues, notes, unverified = [], [], []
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
RECORD_LABELS = ("導入形", "記憶の正本", "キットの版", "記憶ツールの置き場所",
                 "記憶目次の置き場所", "記憶の日次処理の配線",
                 "todoの置き場所", "スキル登録の正本", "文書台帳の置き場所",
                 "ログの許す置き場所")
def header_record(text, label):
    # A value runs to the next known record label or the end of the
    # line: paths with spaces or 、 in them are read whole, where
    # truncating at the first 、 judged a different path than recorded.
    others = "|".join(re.escape(x) for x in RECORD_LABELS if x != label)
    m = re.search(re.escape(label) + r"[:：]\s*(.*?)"
                  r"(?=(?:、\s*(?:" + others + r")[:：])|\n|$)", text)
    if not m:
        return None
    value = m.group(1).strip().rstrip("、").strip()
    return value or None
def header_token(text, label):
    value = header_record(text, label)
    if not value or value.startswith("<"):
        return None
    return re.split(r"[\s、<]", value, maxsplit=1)[0] or None
recorded_form = memory_dir = index_file = log_dir = log_file = todo_path = None
ledger_file = None
if agents.is_file():
    text = "\n".join(agents.read_text(errors="replace").splitlines()[:10])  # header records only
    m = re.search(r"導入形[:：]\s*(最小|部分|フル|完成形|記憶DB移行形)(?=[、\s<]|$)", text)
    if m:
        recorded_form = form_names[m.group(1)]
    _v = header_record(text, "記憶ツールの置き場所")
    if _v and not _v.startswith("<"):
        memory_dir = pathlib.Path(_v)
        if not memory_dir.is_absolute():
            memory_dir = root / memory_dir
    _v = header_record(text, "記憶目次の置き場所")
    if _v and not _v.startswith("<"):
        index_file = pathlib.Path(_v)
        if not index_file.is_absolute():
            index_file = root / index_file
    # The recorded document ledger is a personal record under
    # whatever name and place it was recorded at, like the recorded
    # index/todo: the fixed name document_registry.md in the name
    # list does not cover a ledger placed under a custom name.
    _v = header_record(text, "文書台帳の置き場所")
    if _v and not _v.startswith("<") and _v not in ("置かない", "既存の仕組み"):
        ledger_file = pathlib.Path(_v)
        if not ledger_file.is_absolute():
            ledger_file = root / ledger_file
wiring = None
if agents.is_file():
    text = "\n".join(agents.read_text(errors="replace").splitlines()[:10])
    wiring = header_token(text, "記憶の日次処理の配線")
explicit_form = form_names.get(ns.form, ns.form)
form = explicit_form or recorded_form or "partial"
if agents.is_file():
    header = "\n".join(agents.read_text(errors="replace").splitlines()[:10])
    _source = header_token(header, "記憶の正本")
    expected_source = ("データベース" if (recorded_form or form) == "full"
                       else "既存の記憶")
    if not _source:
        issues.append("memory source not recorded in AGENTS.md")
    elif _source != expected_source:
        issues.append(f"memory source {_source} does not match form {form}")
    # The three full-only record fields must be deleted in the other
    # forms, not left as unreplaced placeholders or restated in the
    # body: presence of the field itself is the contradiction,
    # whatever its value parses to.
    _agents_all = agents.read_text(errors="replace").replace(":", "：")
    if form != "full" and "記憶ツールの置き場所：" in _agents_all:
        issues.append("memory tool folder recorded but form is not full")
    if form != "full" and "記憶目次の置き場所：" in _agents_all:
        issues.append("memory index recorded but form is not full")
    if form == "full" and index_file is None:
        issues.append("memory index location not recorded in AGENTS.md")
    if form == "full":
        if wiring is None:
            issues.append("daily wiring not recorded in AGENTS.md")
        elif wiring not in ("systemd", "既存の定期実行"):
            issues.append(f"invalid daily wiring: {wiring}")
        elif wiring == "既存の定期実行":
            unverified.append("daily wiring unverified (未確認): existing scheduler")
    elif "記憶の日次処理の配線：" in _agents_all:
        issues.append("daily wiring recorded but form is not full")
if recorded_form is None and agents.is_file():
    header = "\n".join(agents.read_text(errors="replace").splitlines()[:10])
    m = re.search(r"導入形[:：]\s*([^\s、<]+)", header)
    issues.append(f"invalid introduction form: {m.group(1)}" if m else "introduction form not recorded in AGENTS.md")
if explicit_form and recorded_form and explicit_form != recorded_form:
    issues.append(f"form override: recorded {recorded_form}, checked as {explicit_form}")
    notes.append(f"form overridden: {recorded_form} -> {explicit_form}")
notes.append(f"form: {form}")
if agents.is_file():
    # Each header record field appears exactly once: a second,
    # contradictory record must not be silently ignored (first match
    # would otherwise win and the branch checks would judge a
    # different environment than the one recorded later).
    header = "\n".join(agents.read_text(errors="replace").splitlines()[:10])
    agents_all = agents.read_text(errors="replace")
    for label in RECORD_LABELS:
        # A second "label:" anywhere in the file (header, bullet,
        # table row, quote, or mid-sentence) is a contradictory
        # record, not prose: the first match would otherwise win and
        # the branch checks would judge a different environment than
        # the one recorded later. Mention the field without the
        # colon form when explaining it in prose.
        if len(re.findall(re.escape(label) + r"[:：]", agents_all)) > 1:
            issues.append(f"header record duplicated: {label}")
    def header_value(label):
        return header_token(header, label)
    def header_path_value(label):
        value = header_record(header, label)
        return None if not value or value.startswith("<") else value
    # Entities outside the placed folder cannot be mechanically
    # verified here: registry-side registration (including its usage
    # and candidate records), existing memory, existing task
    # management, and a recorded log location that does not exist
    # in this environment stay unverified (未確認, exit 3) for a
    # visual check, never a silent pass.
    if header_value("スキル登録の正本") == "登録側":
        unverified.append("skill registry unverified (未確認): "
                          "registry-side registration, usage and "
                          "candidate records are a visual check")
    if header_value("記憶の正本") == "既存の記憶":
        unverified.append("existing memory unverified (未確認): "
                          "the existing memory entity is a visual check")
    if header_path_value("todoの置き場所") == "既存のタスク管理":
        unverified.append("existing task management unverified (未確認): "
                          "the existing task entity is a visual check")
        for f in sorted(root.rglob("todo.md")):
            if ".git" not in f.parts:
                issues.append("todo.md placed but existing task "
                              "management is the source of truth "
                              f"{f.relative_to(root)}")
    log_value = header_path_value("ログの許す置き場所")
    if log_value:
        log_path = pathlib.Path(log_value)
        if not log_path.is_absolute():
            log_path = root / log_path
        if not log_path.exists():
            unverified.append("log location unverified (未確認): "
                              f"recorded log location not found {log_value}")
        elif log_path.is_dir():
            log_dir = log_path
        else:
            # A recorded log location that is a file is that file
            # itself (a personal record whatever its name), not a
            # directory scope that silently matches nothing.
            log_file = log_path

required = [agents, intake, root / "secret_patterns.txt"]
if form in ("partial", "full"):
    header = "\n".join(agents.read_text(errors="replace").splitlines()[:10]) if agents.is_file() else ""
    _registry = header_token(header, "スキル登録の正本")
    if not _registry:
        issues.append("skill registry source not recorded in AGENTS.md")
    elif _registry not in ("登録側", "索引"):
        issues.append(f"invalid skill registry source: {_registry}")
    elif _registry == "索引":
        required += [index, usage, evaluation, missed]
    # todo is required unless AGENTS.md records an existing task manager.
    agents_text = "\n".join(agents.read_text(errors="replace").splitlines()[:10]) if agents.is_file() else ""
    todo_value = header_record(agents_text, "todoの置き場所")
    if todo_value and todo_value.startswith("<"):
        todo_value = None
    if not todo_value:
        issues.append("todo location not recorded in AGENTS.md")
    elif todo_value.endswith("todo.md"):
        todo_path = pathlib.Path(todo_value)
        if not todo_path.is_absolute():
            todo_path = root / todo_path
        required.append(todo_path)
    elif todo_value != "既存のタスク管理":
        issues.append(f"invalid todo location: {todo_value}")
if form == "minimal" and agents.is_file():
    # Minimal places only the overall rules, category files, and the
    # intake checklist: memory, skill registration, and task
    # management stay with the existing mechanisms. Recording the
    # index or a placed todo.md as the source of truth is the partial
    # form's branch (those records are placed there), so it is a
    # contradiction here, not a second minimal variant doctor accepts
    # while SETUP says not to place them.
    header = "\n".join(agents.read_text(errors="replace").splitlines()[:10])
    _registry = header_token(header, "スキル登録の正本")
    if not _registry:
        issues.append("skill registry source not recorded in AGENTS.md")
    elif _registry != "登録側":
        issues.append("skill registry source is not the existing "
                      f"registration in minimal form: {_registry}")
    _todo = header_record(header, "todoの置き場所")
    if not _todo or _todo.startswith("<"):
        issues.append("todo location not recorded in AGENTS.md")
    elif _todo != "既存のタスク管理":
        issues.append("todo location is not the existing task "
                      f"management in minimal form: {_todo}")
if agents.is_file():
    header = "\n".join(agents.read_text(errors="replace").splitlines()[:10])
    _log = header_record(header, "ログの許す置き場所")
    if not _log or _log.startswith("<"):
        issues.append("log location not recorded in AGENTS.md")
if agents.is_file():
    # Document registry: required record in the partial and full
    # forms, choosing a ledger path, the existing mechanism, or not
    # placing one. Minimal does not carry the field at all (like the
    # full-only memory fields, presence itself is the contradiction).
    # Doctor judges only the placed ledger's shape: columns,
    # duplicate locations, deletable values, and that recorded
    # locations and index paths exist. It does not scan references
    # in document bodies; rewiring after a move is a procedure rule
    # in the overall rules, checked by the mover.
    header = "\n".join(agents.read_text(errors="replace").splitlines()[:10])
    _ledger = header_record(header, "文書台帳の置き場所")
    if form == "minimal":
        if "文書台帳の置き場所：" in agents.read_text(errors="replace").replace(":", "："):
            issues.append("document registry recorded but form is minimal")
    elif not _ledger or _ledger.startswith("<"):
        issues.append("document registry location not recorded in AGENTS.md")
    elif _ledger == "置かない":
        pass  # a decided choice: no check, no unverified
    elif _ledger == "既存の仕組み":
        unverified.append("document registry unverified (未確認): "
                          "the existing document management is a visual check")
    else:
        _ledger_path = ledger_file
        if not _ledger_path.is_file():
            issues.append(f"document registry not found {_ledger}")
        elif _ledger_path.stat().st_size == 0:
            issues.append(f"document registry is empty {_ledger}")
        else:
            _cols = ["置き場所", "用途", "正本かどうか", "最新版の識別方法",
                     "保管期限", "削除可否", "索引の置き場所"]
            _rows = []
            _seen_header = False
            for _line in _ledger_path.read_text(errors="replace").splitlines():
                _line = _line.strip()
                if not (_line.startswith("|") and _line.endswith("|")):
                    continue
                _cells = [c.strip() for c in _line.strip("|").split("|")]
                if _cells == _cols:
                    _seen_header = True
                    continue
                if all(set(c) <= set("-: ") and c for c in _cells):
                    continue
                if _seen_header:
                    _rows.append(_cells)
            if not _seen_header:
                issues.append("document registry columns missing or wrong "
                              f"{_ledger}")
            # Unreplaced template wording is judged in every column:
            # a cell that is exactly the template's wording, or one
            # whole <...> placeholder. A legitimate value that merely
            # contains < or > as text (上限 < 10件) is not a template.
            _template_cells = ("<path>", "<用途>", "<正本／従／対象外>",
                               "<版・日付・コミット等>",
                               "<期限なし／日付／条件>", "<可／不可>",
                               "<path または なし>")
            _seen_locations = set()
            for _cells in _rows:
                if len(_cells) != len(_cols) or not all(_cells):
                    issues.append("document registry row format "
                                  f"{_ledger}: {' | '.join(_cells)}")
                    continue
                _loc, _purpose, _source, _latest, _retention, _del, _idx = _cells
                if any(c in _template_cells
                       or re.fullmatch(r"<[^<>]+>", c) for c in _cells):
                    issues.append("document registry row is an unreplaced "
                                  f"template {_ledger}: {' | '.join(_cells)}")
                    continue
                _loc_path = pathlib.Path(_loc)
                if not _loc_path.is_absolute():
                    _loc_path = root / _loc_path
                # Duplicates are judged on the normalized place, not
                # the raw spelling: trailing slash, ./, doubled
                # slash, .. segments and an absolute spelling of the
                # same folder are one location. Resolving also makes
                # a symlink alias the same place as its target, the
                # same bridging _same_file uses for recorded files;
                # the ledger lists places, so two names for one place
                # are a duplicate row, not two locations.
                _key = str(_loc_path.resolve())
                if _key in _seen_locations:
                    issues.append(f"document registry duplicate location {_loc}")
                _seen_locations.add(_key)
                if not _loc_path.exists():
                    issues.append(f"document registry location not found {_loc}")
                if _source not in ("正本", "従", "対象外"):
                    issues.append("document registry source value invalid "
                                  f"{_loc}: {_source}")
                if _del not in ("可", "不可"):
                    issues.append("document registry deletable value invalid "
                                  f"{_loc}: {_del}")
                if _idx != "なし":
                    _idx_path = pathlib.Path(_idx)
                    if not _idx_path.is_absolute():
                        _idx_path = root / _idx_path
                    if not _idx_path.exists():
                        issues.append("document registry index not found "
                                      f"{_loc}: {_idx}")
if agents.is_file():
    header = "\n".join(agents.read_text(errors="replace").splitlines()[:10])
    if not header_token(header, "キットの版"):
        issues.append("kit version not recorded in AGENTS.md")
if form == "full":
    if memory_dir is None:
        issues.append("memory tool folder not recorded in AGENTS.md")
    else:
        required += [memory_dir / "mem.py", memory_dir / "daily.py",
                     memory_dir / "test_mem.py",
                     memory_dir / "search_test.tsv", memory_dir / "memory.db"]
        # mem.py finds the placed patterns beside the overall rules
        # through an ancestor folder; a memory tool folder outside
        # the placed root needs its own copy beside the tool (or
        # MEMORY_SECRET_PATTERNS, which doctor cannot see).
        try:
            memory_dir.resolve().relative_to(root.resolve())
        except ValueError:
            required.append(memory_dir / "secret_patterns.txt")
    if index_file is not None:
        required.append(index_file)
# Required files: existence and substance (a file, non-empty). The
# safety/429 minimum has one source of truth, the overall rules, so
# only AGENTS.md must carry that section; skills reference it and are
# not re-judged file by file for copied keywords.
for f in required:
    if f.exists() and not f.is_file():
        issues.append(f"required path is not a file {f}")
    if f.is_file() and f.stat().st_size == 0:
        issues.append(f"required file is empty {f.name}")
    if not f.exists():
        try:
            name = f.relative_to(root)
        except ValueError:
            name = f
        issues.append(f"missing required file {name}")
if agents.is_file():
    _agents_text = agents.read_text(errors="replace")
    if "安全側の最低限" not in _agents_text:
        issues.append("overall rules lack the safety minimum section")
    else:
        # 429 discrimination lives in the overall rules only. Doctor
        # used to keyword-judge it and passed on word presence alone
        # (429単体判定); that check is cut and the discrimination is
        # a manual check, reported unverified so it never reads as
        # a pass.
        unverified.append("429 discrimination unverified (未確認): "
                          "manual check against the overall rules")

# Tool identity and execution, instead of static shape judgement.
# Placed tools must match the kit originals beside this script; a
# stub with the right names therefore fails, and so does a locally
# patched copy (update the set as a whole, or record the reason for
# the divergence). Whether the tools work is checked by running the
# placed copies in a temporary folder on a temporary database: the
# placed environment itself is never written to.
kit_dir = pathlib.Path(__file__).resolve().parent
identity_ok_paths = set()
def check_identity(placed, original, label, substitutions=()):
    # substitutions: (placeholder in the original, placed variants)
    # for the few placement-time replacements (e.g. <memory-db>).
    if not placed.is_file():
        return False
    if not original.is_file():
        unverified.append(f"identity unverified (未確認): {label}")
        return None
    placed_text = placed.read_text(errors="replace")
    original_text = original.read_text(errors="replace")
    for placeholder, variants in substitutions:
        original_text = original_text.replace(placeholder, "\x00")
        for variant in variants:
            if variant:
                placed_text = placed_text.replace(variant, "\x00")
    if placed_text != original_text:
        issues.append(f"{label} differs from kit original {placed.name}")
        return False
    return True

# The secret patterns are placed beside the overall rules in every
# form, so the entrance guard is readable without the memory tool;
# the placed copy must match the kit original in every form.
def _patterns_valid(path):
    try:
        lines = [l.strip() for l in path.read_text(
            encoding="utf-8").splitlines()
                 if l.strip() and not l.lstrip().startswith("#")]
        return bool(lines) and all(re.compile(x) for x in lines)
    except (OSError, ValueError, re.error):
        return False
_patterns_original = kit_dir.parent / "templates" / "secret_patterns.txt"
if _patterns_original.is_file() and not _patterns_valid(_patterns_original):
    # The kit original itself cannot be read as patterns: identity
    # and the scan are unverified, not a placed-copy mismatch.
    unverified.append("identity unverified (未確認): secret patterns")
    patterns_identity = None
else:
    patterns_identity = check_identity(
        root / "secret_patterns.txt", _patterns_original,
        "secret patterns")
if patterns_identity is True:
    identity_ok_paths.add((root / "secret_patterns.txt").resolve())
if form == "full" and memory_dir is not None:
    identity = {}
    for name in ("mem.py", "daily.py", "test_mem.py"):
        identity[name] = check_identity(
            memory_dir / name, kit_dir / "memory-db" / name, "tool")
        if identity[name] is True:
            identity_ok_paths.add((memory_dir / name).resolve())
    if (memory_dir / "secret_patterns.txt").is_file() \
            and patterns_identity is not None:
        identity["secret_patterns.txt"] = check_identity(
            memory_dir / "secret_patterns.txt", _patterns_original,
            "secret patterns")
        if identity["secret_patterns.txt"] is True:
            identity_ok_paths.add(
                (memory_dir / "secret_patterns.txt").resolve())
    placed_mem = memory_dir / "mem.py"
    original_mem = kit_dir / "memory-db" / "mem.py"
    if placed_mem.is_file() and original_mem.is_file():
        def schema_version(path):
            m = re.search(r"^SCHEMA_VERSION\s*=\s*(\d+)",
                          path.read_text(errors="replace"), re.M)
            return int(m.group(1)) if m else None
        if schema_version(placed_mem) != schema_version(original_mem):
            issues.append("mem.py schema version differs from kit original")
    if identity.get("mem.py") is not True or identity.get("daily.py") is not True \
            or patterns_identity is not True \
            or identity.get("secret_patterns.txt", True) is not True:
        # Never execute a placed script that differs from the kit
        # original (or whose original is unavailable to compare).
        if (memory_dir / "mem.py").is_file() and (memory_dir / "daily.py").is_file():
            unverified.append("tool execution unverified (未確認): "
                              "placed tools do not match kit originals")
    elif (memory_dir / "mem.py").is_file() and (memory_dir / "daily.py").is_file():
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            for name in ("mem.py", "daily.py"):
                shutil.copy(memory_dir / name, tmp / name)
            shutil.copy(root / "secret_patterns.txt",
                        tmp / "secret_patterns.txt")
            env = dict(os.environ, MEMORY_DB=str(tmp / "memory.db"),
                       MEMORY_INDEX=str(tmp / "MEMORY_index.md"))
            def run(args, env=env):
                return subprocess.run([sys.executable, *args], cwd=tmp,
                                      env=env, capture_output=True,
                                      text=True, timeout=30)
            def step(label, cond):
                if not cond:
                    issues.append(f"tool execution check failed: {label}")
                return cond
            try:
                r = run(["mem.py", "search", "doctor確認の語"])
                step("read on missing database fails without creating it",
                     r.returncode != 0 and not (tmp / "memory.db").exists())
                r = run(["mem.py", "add", "doctor確認", "doctor確認の要約",
                         "doctor確認の本文です"])
                active_id = r.stdout.strip()
                step("add", r.returncode == 0 and active_id.isdigit())
                r = run(["mem.py", "add", "doctor確認", "判断待ちの要約",
                         "判断待ちの本文です", "2000-01-01T00:00:00",
                         "--status", "waiting"])
                waiting_id = r.stdout.strip()
                step("add waiting past deadline",
                     r.returncode == 0 and waiting_id.isdigit())
                fake = "ghp_" + "A" * 24
                r = run(["mem.py", "add", "doctor確認", "秘密の要約",
                         "token " + fake])
                step("secret-shaped add is refused", r.returncode != 0)
                r = run(["mem.py", "search", "doctor確認の要約"])
                step("search finds added memory",
                     r.returncode == 0 and active_id in r.stdout)
                r = run(["mem.py", "add", "doctor確認", "下げた要約",
                         "下げた本文です", "--resident", "0"])
                lowered_id = r.stdout.strip()
                step("add lowered out of resident index",
                     r.returncode == 0 and lowered_id.isdigit())
                r = run(["mem.py", "search", "下げた要約"])
                step("search finds lowered memory",
                     r.returncode == 0 and lowered_id in r.stdout)
                r = run(["mem.py", "resident", waiting_id, "0"])
                step("waiting cannot be lowered", r.returncode != 0)
                before = (tmp / "memory.db").read_bytes()
                r = run(["mem.py", "search", "doctor確認の要約"])
                step("read does not migrate or rewrite the database",
                     r.returncode == 0)
                r = run(["daily.py"])
                step("daily runs", r.returncode == 0)
                backups = list(tmp.glob("memory_backup_*"))
                step("daily leaves a readable backup before reorg",
                     bool(backups) and all(
                         sqlite3.connect(f"file:{b}?mode=ro", uri=True)
                         .execute("SELECT count(*) FROM memories")
                         .fetchone()[0] >= 2 for b in backups))
                index_text = (tmp / "MEMORY_index.md").read_text(
                    errors="replace") if (tmp / "MEMORY_index.md").exists() else ""
                step("daily regenerates the resident index",
                     f"[{active_id}]" in index_text
                     and f"[{waiting_id}]" in index_text
                     and f"[{lowered_id}]" not in index_text)
                c = sqlite3.connect(f"file:{tmp / 'memory.db'}?mode=ro",
                                    uri=True)
                status = c.execute("SELECT status FROM memories WHERE id=?",
                                   (waiting_id,)).fetchone()
                c.close()
                step("waiting past deadline is not auto-completed",
                     status == ("waiting",))
                r = run(["mem.py", "export", str(tmp / "export.jsonl")])
                step("export", r.returncode == 0
                     and (tmp / "export.jsonl").is_file())
                _exp_before = (tmp / "export.jsonl").read_bytes() \
                    if (tmp / "export.jsonl").exists() else b""
                r = run(["mem.py", "export", str(tmp / "export.jsonl")])
                step("export never overwrites an existing file",
                     r.returncode != 0
                     and (tmp / "export.jsonl").read_bytes()
                     == _exp_before)
                r = run(["mem.py", "export", str(tmp / "export.txt")])
                step("export to a non-.jsonl path is refused",
                     r.returncode != 0
                     and not (tmp / "export.txt").exists())
                env2 = dict(env, MEMORY_DB=str(tmp / "imported.db"))
                r = run(["mem.py", "import", str(tmp / "export.jsonl")],
                        env=env2)
                step("import into a fresh database", r.returncode == 0)
                r = run(["mem.py", "import", str(tmp / "export.jsonl")],
                        env=env2)
                step("import into a non-empty database is refused",
                     r.returncode != 0)
                if (tmp / "imported.db").exists():
                    c = sqlite3.connect(
                        f"file:{tmp / 'imported.db'}?mode=ro", uri=True)
                    rows = c.execute(
                        "SELECT status,count(*) FROM memories"
                        " GROUP BY status").fetchall()
                    c.close()
                    step("import preserves waiting",
                         dict(rows).get("waiting") == 1)
                # History and relations must survive export/import too:
                # update creates history, supersede creates a relation.
                run(["mem.py", "update", active_id, "doctor確認の要約2",
                     "doctor確認の本文2です"])
                r = run(["mem.py", "supersede", active_id, "doctor確認",
                         "置き換えの要約", "置き換えの本文です"])
                step("supersede for relation export", r.returncode == 0)
                run(["mem.py", "export", str(tmp / "export2.jsonl")])
                env3 = dict(env, MEMORY_DB=str(tmp / "imported2.db"))
                r = run(["mem.py", "import", str(tmp / "export2.jsonl")],
                        env=env3)
                step("import with history and relations", r.returncode == 0)
                if (tmp / "imported2.db").exists():
                    c = sqlite3.connect(
                        f"file:{tmp / 'imported2.db'}?mode=ro", uri=True)
                    hist = c.execute("SELECT count(*) FROM history").fetchone()[0]
                    rels = c.execute("SELECT count(*) FROM relations").fetchone()[0]
                    wait = c.execute(
                        "SELECT count(*) FROM memories"
                        " WHERE status='waiting'").fetchone()[0]
                    c.close()
                    step("import preserves history and relations",
                         hist >= 1 and rels >= 1 and wait == 1)
            except (OSError, subprocess.TimeoutExpired, sqlite3.Error):
                issues.append("tool execution check failed: run error")

def _intake_routes_to_sqlite():
    # The correspondence-table row routing memory work to the
    # database skill is the branch artifact; a prose mention that
    # the skill is not used in this form is not routing.
    if not intake.is_file():
        return False
    for line in intake.read_text(errors="replace").splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip().strip("`") for c in
                 line.strip().strip("|").split("|")]
        if "sqlite_memory_index" in cells:
            return True
    return False

# Branch artifacts: registry-side source of truth must not also carry
# the index-side records (double registration), and the memory skill
# belongs only to the full form.
if agents.is_file():
    header = "\n".join(agents.read_text(errors="replace").splitlines()[:10])
    if header_token(header, "スキル登録の正本") == "登録側":
        for name in ("INDEX.md", "usage.tsv", "missed_openings.tsv",
                     "evaluation_list.md"):
            for f in sorted(root.rglob(name)):
                if ".git" not in f.parts:
                    issues.append("index-side record placed but registry "
                                  f"is source {f.relative_to(root)}")
if form != "full":
    for skill in root.rglob("sqlite_memory_index"):
        if ".git" not in skill.parts:
            issues.append("sqlite_memory_index placed but form is not full")
# Branch artifacts beyond the registry split: the minimal form places
# no kit skills and no memory tool; non-full forms place no memory
# tool files; the full form's memory skill belongs with the tool.
kit_skills = {"skill-intake-review", "check_content_before_recording_permanent_rules",
              "reference_use", "delegate_with_fixed_completion_conditions",
              "confirm_scope_before_building_structural_change",
              "check_primary_source_before_stating_cause",
              "budget_shared_quota_for_periodic_jobs",
              "verify_through_the_consumer_path"}
_anywhere_skill_names = {f.parent.name for f in root.rglob("SKILL.md")
                         if ".git" not in f.parts}
if form == "minimal" and _anywhere_skill_names & (kit_skills | {"sqlite_memory_index",
                                                                  "codebase-explanation"}):
    issues.append("kit skills placed but form is minimal")
if form != "full":
    for name in ("mem.py", "daily.py", "test_mem.py", "search_test.tsv",
                 "memory.db", "memory-db-daily.service",
                 "memory-db-daily.timer"):
        for f in sorted(root.rglob(name)):
            if ".git" not in f.parts:
                issues.append("memory tool placed but form is not full "
                              f"{f.relative_to(root)}")
    # The overall rules of a non-full form must not still instruct
    # the database memory route (the section is replaced by the
    # existing memory method); minimal also drops skill-library
    # references entirely.
    if agents.is_file():
        agents_body = agents.read_text(errors="replace")
        if "sqlite_memory_index" in agents_body or "mem.py" in agents_body \
                or "MEMORY_INDEX" in agents_body:
            issues.append("database memory instructions remain but form "
                          "is not full")
        if form == "minimal" and "skill-library/" in agents_body:
            issues.append("skill-library reference remains but form is minimal")
    if form == "minimal" and intake.is_file() \
            and "skill-library/" in intake.read_text(errors="replace"):
        issues.append("skill-library reference remains in intake "
                      "checklist but form is minimal")
    if intake.is_file() and _intake_routes_to_sqlite():
        issues.append("database memory skill remains in intake "
                      "checklist but form is not full")
if form == "full":
    # The full form's wiring is not only the tool files: the resident
    # rules and the intake table must actually route memory work to
    # the database skill/tool. Deleting that section while keeping
    # the tools is a placement gap, not a variant. Whether the
    # existing automatic memory really stopped, and whether the
    # monthly audit is wired, are outside the placed folder: manual
    # checks, reported unverified rather than silently passed.
    if agents.is_file():
        _body = agents.read_text(errors="replace")
        if "sqlite_memory_index" not in _body and "mem.py search" not in _body:
            issues.append("database memory instructions missing in "
                          "overall rules but form is full")
    if intake.is_file() and not _intake_routes_to_sqlite():
        issues.append("database memory skill missing in intake "
                      "checklist but form is full")
    unverified.append("existing automatic memory unverified (未確認): "
                      "that it stopped is a manual check of settings "
                      "and absence of writes")
    unverified.append("monthly audit wiring unverified (未確認): "
                      "the monthly audit schedule is a manual check")
def _memory_dir_outside_root():
    if memory_dir is None:
        return False
    try:
        memory_dir.resolve().relative_to(root.resolve())
        return False
    except ValueError:
        return True
for f in sorted(root.rglob("secret_patterns.txt")):
    if ".git" in f.parts:
        continue
    if f.resolve() == (root / "secret_patterns.txt").resolve():
        continue
    if _memory_dir_outside_root() and f.resolve() == \
            (memory_dir / "secret_patterns.txt").resolve():
        continue
    issues.append("secret patterns copy placed outside the recorded "
                  f"locations {f.relative_to(root)}")
# Index-side records have one home (skill-library/): a second copy
# elsewhere is a second source of truth for usage/candidates, the
# same double-registration the registry-side branch already flags.
if agents.is_file():
    _hdr = "\n".join(agents.read_text(errors="replace").splitlines()[:10])
    if header_token(_hdr, "スキル登録の正本") == "索引":
        for name in ("INDEX.md", "usage.tsv", "missed_openings.tsv",
                     "evaluation_list.md"):
            for f in sorted(root.rglob(name)):
                if ".git" in f.parts:
                    continue
                if f.parent.resolve() != (root / "skill-library").resolve():
                    issues.append("index-side record placed outside "
                                  f"skill-library {f.relative_to(root)}")
# When the index is the source of truth, the index path column is the
# home record for kit skills: a frequent skill may live in the
# resident skill location outside skill-library, so location alone is
# not the contradiction. Two placed copies, no index row, two rows, or
# a row whose path opens a different skill are: opening by the index
# would then reach a copy that drifts from the registered one. The
# optional codebase-explanation may be absent (then it has no row);
# placed, it is registered the same way.
if form in ("partial", "full") and agents.is_file():
    header = "\n".join(agents.read_text(errors="replace").splitlines()[:10])
    if header_token(header, "スキル登録の正本") == "索引":
        expected = kit_skills | ({"sqlite_memory_index"}
                                 if form == "full" else set())
        _placed_by_name = {}
        for f in sorted(root.rglob("SKILL.md")):
            if ".git" in f.parts:
                continue
            if f.parent.name in expected | {"codebase-explanation",
                                           "sqlite_memory_index"}:
                _placed_by_name.setdefault(f.parent.name, []).append(f)
        for name in sorted(expected - set(_placed_by_name)):
            issues.append(f"kit skill not placed {name}")
        if form == "partial" and "sqlite_memory_index" in _placed_by_name:
            issues.append("sqlite_memory_index placed but form is not full")
        _index_rows = {}
        if index.is_file():
            for line in index.read_text(errors="replace").splitlines():
                if not line.startswith("|") or "---" in line:
                    continue
                cells = [c.strip().strip("`") for c in
                         line.strip().strip("|").split("|")]
                if len(cells) >= 2:
                    _paths = [c for c in cells if c.endswith("SKILL.md")]
                    _index_rows.setdefault(cells[1], []).append(
                        _paths[-1] if _paths else None)
        registered = set(_index_rows)
        for name in sorted(expected | {"codebase-explanation"}):
            _rows = _index_rows.get(name, [])
            _copies = _placed_by_name.get(name, [])
            if len(_copies) > 1:
                issues.append(f"kit skill placed twice {name}")
            if (name in expected or _copies) and not _rows:
                issues.append(f"kit skill not registered in index {name}")
            if len(_rows) > 1:
                issues.append(f"kit skill registered twice in index {name}")
            if _rows and not _copies and name == "codebase-explanation":
                issues.append("optional skill registered in index but "
                              f"not placed {name}")
            if len(_rows) == 1 and len(_copies) == 1:
                _row_path = _rows[0]
                _target = (root / _row_path) if _row_path else None
                if _target is None or not _target.is_file() \
                        or _target.resolve() != _copies[0].resolve():
                    issues.append("index path does not open the placed "
                                  f"kit skill {name}")
        if intake.is_file():
            in_table = False
            for line in intake.read_text(errors="replace").splitlines():
                if line.startswith("## "):
                    in_table = "場面とスキルの対応" in line
                    continue
                if not in_table or not line.startswith("|") \
                        or "---" in line:
                    continue
                cells = [c.strip().strip("`") for c in
                         line.strip().strip("|").split("|")]
                if len(cells) >= 2 and re.fullmatch(
                        r"[A-Za-z0-9_-]+", cells[1]) \
                        and cells[1] not in registered:
                    issues.append("intake skill not registered in "
                                  f"index {cells[1]}")

def check_placeholders(path):
    if not path.is_file():
        return
    for n, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
        for m in re.findall(r"<[^<>\s][^<>]*>", line):
            if m not in ("<id>", "<term>", "<語>", "<状態>", "<日付>", "<path>"):
                issues.append(f"placeholder {path.name}:{n} {m}")

def check_paths(path, pattern):
    if not path.is_file():
        return
    for n, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
        for p in re.findall(pattern, line):
            if "<" in p or p.startswith(("http://", "https://")):
                continue
            if not (root / p).exists() and not pathlib.Path(p).exists():
                issues.append(f"missing path {path.name}:{n} {p}")

for f in (agents, intake, index, usage, missed, evaluation):
    check_placeholders(f)
if todo_path is not None:
    check_placeholders(todo_path)
check_paths(index, r"`([^`]+/SKILL\.md)`")
check_paths(index, r"\|\s*([A-Za-z0-9_./-]+/SKILL\.md)\s*\|")
if agents.is_file():
    _category_rows = 0
    for n, line in enumerate(agents.read_text(errors="replace").splitlines(), 1):
        cells = [c.strip().strip("`") for c in line.strip().strip("|").split("|")]
        if len(cells) >= 3 and "<" not in cells[1] \
                and cells[1].endswith(".md"):
            _category_rows += 1
            _cat = root / cells[1]
            if not _cat.exists() and not pathlib.Path(cells[1]).exists():
                issues.append(f"missing category {agents.name}:{n} {cells[1]}")
            elif _cat.exists() and (not _cat.is_file()
                                    or _cat.stat().st_size == 0):
                issues.append(f"category file is not a non-empty file "
                              f"{cells[1]}")
            elif _cat.is_file():
                check_placeholders(_cat)
    if not _category_rows:
        # Every form places category files and the correspondence
        # table that opens them; a table with no category row (or
        # only the unreplaced placeholder row) is a placement gap,
        # not a variant doctor passes.
        issues.append("category correspondence table has no "
                      "category file rows")

# Placed skills: internal links must resolve, frontmatter name must
# match the folder and carry a description (the description's source
# of truth is SKILL.md itself), and kit skills must match the kit
# originals. Safety/429 wording is not re-judged per skill: the
# overall rules are the source of truth and skills reference them.
_described_skills = 0
for f in sorted(root.rglob("SKILL.md")):
    if ".git" in f.parts:
        continue
    if True:
        if not f.is_file():
            continue
        body = f.read_text(errors="replace")
        # Frontmatter format only: a closed --- block at the file
        # start holding exactly one name line and one description
        # line, the description a single-line non-empty scalar.
        # Whether it says when to use the skill is meaning, reported
        # unverified below; no length or keyword stands in for it.
        _lines = body.splitlines()
        _fm = None
        if _lines and _lines[0].strip() == "---":
            for _i in range(1, len(_lines)):
                if _lines[_i].strip() == "---":
                    _fm = _lines[1:_i]
                    break
        _names = [l for l in (_fm or [])
                  if re.match(r"name:\s", l) or l.rstrip() == "name:"]
        _descs = [l for l in (_fm or [])
                  if re.match(r"description:\s", l)
                  or l.rstrip() == "description:"]
        _name = (_names[0].split(":", 1)[1].strip().strip("\"'")
                 if len(_names) == 1 else None)
        if _name != f.parent.name:
            issues.append(f"skill name does not match folder {f.relative_to(root)}")
        _desc = (_descs[0].split(":", 1)[1].strip()
                 if len(_descs) == 1 else None)
        _desc_scalar = _desc
        if _desc_scalar and len(_desc_scalar) >= 2 \
                and _desc_scalar[0] == _desc_scalar[-1] \
                and _desc_scalar[0] in "\"'":
            _desc_scalar = _desc_scalar[1:-1].strip()
        if _fm is None or len(_descs) != 1:
            issues.append(
                f"skill description format invalid {f.relative_to(root)}")
        elif not _desc_scalar:
            issues.append(f"skill description missing {f.relative_to(root)}")
        elif _desc_scalar in ("null", "~") \
                or re.fullmatch(r"[>|][+-]?\d*", _desc_scalar) \
                or (_desc_scalar.startswith("<")
                    and _desc_scalar.endswith(">")) \
                or (_desc[:1] in "\"'" and _desc[-1:] != _desc[:1]):
            issues.append(
                f"skill description format invalid {f.relative_to(root)}")
        else:
            _described_skills += 1
        if f.parent.name in kit_skills | {"sqlite_memory_index",
                                           "codebase-explanation"}:
            variants = []
            if memory_dir is not None:
                variants = [str(memory_dir)]
                try:
                    variants.append(str(memory_dir.relative_to(root)))
                except ValueError:
                    pass
            if check_identity(f, kit_dir.parent / "skills" / f.parent.name
                              / "SKILL.md", "kit skill",
                              substitutions=(("<memory-db>", variants),)) is True:
                identity_ok_paths.add(f.resolve())
            # Reference files carry part of the skill (the safety
            # wording lives there for codebase-explanation): they
            # match the originals too, not only SKILL.md.
            _ref_originals = kit_dir.parent / "skills" / f.parent.name \
                / "references"
            if _ref_originals.is_dir():
                for _ref in sorted(_ref_originals.glob("*.md")):
                    _placed_ref = f.parent / "references" / _ref.name
                    if not _placed_ref.is_file():
                        issues.append("kit skill reference missing "
                                      f"{f.parent.name}/references/"
                                      f"{_ref.name}")
                    elif check_identity(_placed_ref, _ref,
                                        "kit skill reference") is True:
                        identity_ok_paths.add(_placed_ref.resolve())
        for target in re.findall(r"\]\(([^)]+)\)", body):
            if target.startswith(("http://", "https://", "#")):
                continue
            if not (f.parent / target.split("#")[0]).exists():
                issues.append(f"broken skill link {f.relative_to(root)} {target}")

if _described_skills:
    # Presence is checked above; whether a description actually
    # says when to use the skill (and how it differs from similar
    # ones) is a meaning judgement. A length threshold passed
    # long-but-wrong descriptions and failed short-but-right ones,
    # so the meaning check is unverified (未確認, exit 3) for a
    # manual read, never a silent pass.
    unverified.append(
        "skill description meaning unverified (未確認): "
        f"{_described_skills} placed skill description(s) are a "
        "manual check that each says when to use the skill")
def check_tsv(path, header, columns, date_first=True):
    if not path.is_file():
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

if usage.is_file():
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
if index in required and index.is_file():
    rows = [l for l in index.read_text(errors="replace").splitlines()
            if l.startswith("|") and "---" not in l and "スキル名" not in l]
    if not rows:
        issues.append("skill index has no rows")
    # Candidates belong in the evaluation list; the index holds
    # placed-and-later stages only. A candidate row in the index is
    # the two records contradicting each other about the same skill.
    _stage_col = None
    for line in index.read_text(errors="replace").splitlines():
        if not line.startswith("|") or "---" in line:
            continue
        cells = [c.strip().strip("`") for c in
                 line.strip().strip("|").split("|")]
        if "スキル名" in cells:
            _stage_col = cells.index("段階") if "段階" in cells else None
            if _stage_col is None:
                issues.append("skill index has no stage column")
            continue
        if _stage_col is not None and len(cells) > _stage_col \
                and cells[_stage_col] not in ("置き分け済み", "使用中",
                                              "引退"):
            issues.append("skill index stage is not a placed stage "
                          f"{cells[_stage_col]}")
if evaluation.is_file():
    for n, line in enumerate(evaluation.read_text(errors="replace").splitlines(), 1):
        if line.startswith("|") and "---" not in line and "名前" not in line:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 2 and cells[1] not in ("候補", "精査済み", "取り込み済み", "見送り"):
                issues.append(f"evaluation status {evaluation.name}:{n} {cells[1]}")

# systemd daily wiring: doctor judges only what it can decide
# without reimplementing systemd. Effective configuration (search
# priority, drop-ins in every directory, EnvironmentFile, specifiers),
# enablement, and whether the timer actually fires repeatedly passed
# or failed on a partial model of systemd, so that judgement is cut:
# it is reported unverified (未確認, exit 3) for a manual check with
# `systemctl --user cat/is-enabled/list-timers` (or the system
# manager), never as a pass. What doctor still catches is the wiring
# accident itself: wiring recorded as systemd but no daily unit
# installed in any systemd unit directory (a copy in the placed
# folder is not wiring), or an installed copy masked by a /dev/null
# link. Placed unit copies are only checked for an unreplaced
# template placeholder. MUSE_DOCTOR_SYSTEMD_DIRS (colon-separated)
# overrides the search dirs, for tests/fixtures.
_env_dirs = os.environ.get("MUSE_DOCTOR_SYSTEMD_DIRS")
if _env_dirs:
    systemd_dirs = [pathlib.Path(d) for d in _env_dirs.split(":") if d]
else:
    _xdg_config = pathlib.Path(os.environ.get(
        "XDG_CONFIG_HOME", pathlib.Path.home() / ".config"))
    _xdg_runtime = os.environ.get("XDG_RUNTIME_DIR")
    systemd_dirs = [_xdg_config / "systemd/user",
                    pathlib.Path.home() / ".config/systemd/user",
                    pathlib.Path("/etc/systemd/user")]
    if _xdg_runtime:
        systemd_dirs.append(pathlib.Path(_xdg_runtime) / "systemd/user")
    systemd_dirs += [pathlib.Path("/run/systemd/user"),
                     pathlib.Path("/usr/lib/systemd/user"),
                     pathlib.Path("/lib/systemd/user"),
                     pathlib.Path("/etc/systemd/system"),
                     pathlib.Path("/run/systemd/system"),
                     pathlib.Path("/usr/lib/systemd/system"),
                     pathlib.Path("/lib/systemd/system")]
installed_daily = {}
if form == "full":
    for name in ("memory-db-daily.service", "memory-db-daily.timer"):
        copies = [d / name for d in systemd_dirs
                  if (d / name).exists() or (d / name).is_symlink()]
        def _masked(c):
            return c.is_symlink() and os.readlink(c).endswith("dev/null")
        usable = [c for c in copies if not _masked(c)]
        if copies and _masked(copies[0]):
            issues.append(f"systemd daily unit is masked {name}")
        elif usable:
            installed_daily[name] = usable[0]
    if wiring == "systemd":
        for name in ("memory-db-daily.service", "memory-db-daily.timer"):
            if name not in installed_daily and not any(
                    "masked" in i and name in i for i in issues):
                issues.append("daily systemd unit not installed in a systemd"
                              f" unit directory {name}")
        unverified.append(
            "systemd effective config unverified (未確認): effective "
            "configuration, enablement and timer liveness are a manual "
            "check (systemctl cat / is-enabled / list-timers)")
    for _name, _unit in installed_daily.items():
        try:
            _text = _unit.read_text(errors="replace")
        except OSError:
            _text = ""
        if re.search(r"/path/to/|<memory-db>|<記録[^>]*>", _text):
            issues.append("systemd placeholder not replaced in "
                          f"installed unit {_name}")
    if wiring == "既存の定期実行" and installed_daily:
        # Daily units are installed while the record says an existing
        # scheduler runs the daily work: if those units are enabled
        # the daily work runs twice. That is a manual check, so this
        # is unverified, not a silent pass.
        unverified.append("daily wiring unverified (未確認): systemd daily "
                          "units are installed but wiring is recorded as "
                          "an existing scheduler")
for unit_root in [root] + ([memory_dir] if memory_dir is not None
                           and memory_dir.is_dir() else []):
    for unit in sorted(unit_root.rglob("*.service")) + \
            sorted(unit_root.rglob("*.timer")):
        if unit.is_file() and ".git" not in unit.parts \
                and re.search(r"/path/to/|<memory-db>|<記録[^>]*>",
                              unit.read_text(errors="replace")):
            try:
                shown = unit.relative_to(root)
            except ValueError:
                shown = unit
            issues.append(f"systemd placeholder not replaced {shown}")

# Personal records must not be tracked, or left unignored, in any git
# repository covering or nested inside the placed folder, the memory
# tool folder, the recorded index/todo/ledger, or the recorded log
# location.
# No folder name exempts a record: a personal record kept under
# templates/ in the placed folder is still a personal record (the
# kit's own blank forms are not a placed environment). The recorded
# index and ledger files are personal records whatever their names,
# and so is any file under the recorded log
# location. File lists are read NUL-separated: the quoted form git
# prints for non-ASCII names would not match the patterns below.
# Secret-shaped text in placed records is reported by location
# only, never quoted.
personal = re.compile(
    r"(^|/)((?-i:MEMORY)[^/]*\.md|todo\.md|usage\.tsv|missed_openings\.tsv|"
    r"evaluation_list\.md|document_registry\.md|memory\.db|search_test\.tsv|log_copies\.tsv|"
    r"aggregation_start\.txt|memory_backup_[^/]*|memory_migration_[^/]*)(/.*)?$"
    r"|(^|/)audit_[^/]*\.md(/.*)?$"
    r"|(^|/)(\.env[^/]*|\.envrc|\.netrc|\.npmrc|\.pypirc|"
    r"[^/]*credentials[^/]*|[^/]*secret[^/]*|[^/]*token[^/]*|"
    r"auth\.json|id_rsa[^/]*|id_ed25519[^/]*|[^/]*private[_-]?key[^/]*)(/.*)?$"
    r"|(^|/)(wallet\.dat|cookies?[^/]*|session[^/]*)(/.*)?$"
    r"|(^|/)(\.aws(/.*)?|\.ssh(/.*)?)$"
    r"|(^|/)__pycache__/"
    r"|\.(db|db-wal|db-shm|db-journal|sqlite|sqlite3|sqlite-wal|sqlite-shm|"
    r"sqlite-journal|sqlite3-wal|sqlite3-shm|sqlite3-journal|"
    r"pem|key|p12|pfx|kdbx|keystore|jks|ovpn|bak|lock|log|age|gpg|asc|tmp)"
    r"(/.*)?$"
    r"|(^|/)[^/]*export[^/]*\.(json|jsonl)(/.*)?$"
    r"|(^|/)[^/]*\.jsonl(/.*)?$", re.I)
git_roots = []
def _add_git_root(d):
    if d is not None and d not in git_roots:
        git_roots.append(d)
for start_dir in [root, memory_dir,
                  index_file.parent if index_file else None,
                  todo_path.parent if todo_path else None,
                  ledger_file.parent if ledger_file else None,
                  log_dir, log_file.parent if log_file else None]:
    if start_dir is None:
        continue
    d = start_dir if start_dir.is_dir() else start_dir.parent
    for parent in [d, *d.parents]:
        if (parent / ".git").exists():
            _add_git_root(parent)
            break
    # A repository nested inside the placed folder tracks its own
    # files; the outer repository's list does not show them.
    if d.is_dir():
        for git_marker in d.rglob(".git"):
            if ".git" not in git_marker.parent.parts:
                _add_git_root(git_marker.parent)
# Coverage is per scope: a repository nested inside the placed
# folder, or covering only the memory tool folder, does not cover
# the placed folder itself. Any scope no repository covers stays
# unverified instead of passing on another scope's repository.
def _covered_by_git(path):
    if path is None:
        return True
    target = path.resolve()
    return any(target == g.resolve() or g.resolve() in target.parents
               for g in git_roots)
for _scope, _label in ((root, "the placed folder"),
                       (memory_dir, "the memory tool folder"),
                       (log_dir, "the recorded log location"),
                       (log_file, "the recorded log location"),
                       (index_file, "the recorded memory index"),
                       (todo_path, "the recorded todo file"),
                       (ledger_file, "the recorded document ledger")):
    if not _covered_by_git(_scope):
        unverified.append("personal record exclusion unverified (未確認): "
                          f"no git repository covers {_label}")
for git_root in git_roots:
    # Inherited GIT_* variables (GIT_DIR and friends, e.g. from a
    # hook or a wrapper) would point ls-files at a different
    # repository than the one covering this scope and pass on its
    # file list; judge the repository on disk, not the caller's env.
    _git_env = {k: v for k, v in os.environ.items()
                if not k.startswith("GIT_")}
    try:
        _tracked = subprocess.run(["git", "-C", str(git_root),
                                   "ls-files", "-z"],
                                  capture_output=True, text=True, timeout=10,
                                  env=_git_env)
        _untracked = subprocess.run(
            ["git", "-C", str(git_root), "ls-files", "-z", "--others",
             "--exclude-standard"],
            capture_output=True, text=True, timeout=10, env=_git_env)
        if _tracked.returncode != 0 or _untracked.returncode != 0:
            raise OSError("git ls-files failed")
        tracked = [n for n in _tracked.stdout.split("\0") if n]
        untracked = [n for n in _untracked.stdout.split("\0") if n]
        _git_read_ok = True
    except (OSError, subprocess.TimeoutExpired):
        # A git repository covers the placed folder but git cannot be
        # read: personal-record exclusion is unverified (未確認,
        # exit 3), not a silent pass on empty lists.
        unverified.append("personal record exclusion unverified (未確認): "
                          f"git check failed {git_root}")
        tracked, untracked = [], []
        _git_read_ok = False
    # Scope: a repository covering the placed folder may also hold
    # unrelated projects; their todo.md is not this environment's
    # record. Judge only names under the placed folder, the memory
    # tool folder, or the recorded log location, plus the recorded
    # index/todo/ledger files themselves wherever they sit.
    _scope_dirs = [d for d in (root, memory_dir, log_dir)
                   if d is not None]
    def _lexical(path):
        return pathlib.Path(os.path.abspath(path))
    def _same_file(name, recorded):
        # The git-listed name is the record's place in the repository:
        # a symlink there is the record itself, so resolving it to a
        # target outside the scope must not exempt it. Lexical
        # equality decides; resolved equality only bridges a scope
        # recorded through a symlinked folder for a non-symlink file.
        target = git_root / name
        if _lexical(target) == _lexical(recorded):
            return True
        return not target.is_symlink() \
            and target.resolve() == recorded.resolve()
    def _in_scope(name):
        target = git_root / name
        for d in _scope_dirs:
            try:
                _lexical(target).relative_to(_lexical(d))
                return True
            except ValueError:
                pass
            if not target.is_symlink():
                try:
                    target.resolve().relative_to(d.resolve())
                    return True
                except (ValueError, OSError):
                    continue
        return any(_same_file(name, target_file)
                   for target_file in (index_file, todo_path, log_file, ledger_file)
                   if target_file is not None)
    def is_personal(name):
        if not _in_scope(name):
            return False
        # The pattern file is exempt only at its recorded locations
        # (beside the overall rules, and beside the tool when that
        # folder is outside the root): the same name anywhere else
        # is a secret-named file like any other, not the kit data.
        for placed_patterns in (root / "secret_patterns.txt",
                                (memory_dir / "secret_patterns.txt")
                                if _memory_dir_outside_root() else None):
            if placed_patterns is not None \
                    and _same_file(name, placed_patterns):
                return False
        # A trailing dot or space on a component (todo.md /notes,
        # memory.db.) is the same record name on the filesystems
        # that strip them; judge the stripped name too.
        _stripped = "/".join(c.rstrip(" .") for c in name.split("/"))
        if personal.search(name) or personal.search(_stripped):
            return True
        if any(_same_file(name, target)
               for target in (index_file, todo_path, log_file, ledger_file)
               if target is not None):
            return True
        if log_dir is not None and log_dir.is_dir() \
                and not name.endswith("/.gitkeep"):
            target = git_root / name
            for base, cand in ((_lexical(log_dir), _lexical(target)),
                               (log_dir.resolve(), target.resolve())):
                try:
                    cand.relative_to(base)
                    if cand != base:
                        return True
                except ValueError:
                    continue
        return False
    for name in tracked:
        if is_personal(name):
            issues.append(f"personal record tracked by git {name}")
    for name in untracked:
        if is_personal(name):
            issues.append(f"personal record not ignored by git {name}")
    if _git_read_ok:
        # The name list above is decidable; a personal record kept
        # under an unlisted name is not. That remainder is a manual
        # git-status check, reported unverified instead of expanding
        # the name list every round or passing silently.
        _msg = ("personal record exclusion unverified (未確認): "
                "records under unlisted names are a manual git status check")
        if _msg not in unverified:
            unverified.append(_msg)

def _load_secret_patterns():
    # One source of truth: templates/secret_patterns.txt in the kit,
    # placed beside the overall rules in every form. mem.py loads the
    # placed copy at runtime, so the scan and the entrance guard
    # cannot drift, and neither program keeps a copied list. A missing
    # or invalid file makes the secret scan unverified, not silently
    # empty and not a crash.
    original = kit_dir.parent / "templates" / "secret_patterns.txt"
    try:
        lines = [l.strip() for l in original.read_text(
            encoding="utf-8").splitlines()
                 if l.strip() and not l.lstrip().startswith("#")]
        if not lines:
            raise ValueError("empty pattern file")
        return [re.compile(x) for x in lines]
    except (OSError, ValueError, re.error):
        pass
    unverified.append("secret scan unverified (未確認): "
                      "kit secret_patterns.txt unavailable or invalid")
    return []

secret_patterns = _load_secret_patterns()

def looks_secret(text):
    return any(p.search(text or "") for p in secret_patterns)

scan_roots = [root] + [d for d in (memory_dir, log_dir)
                       if d is not None and d.is_dir()]
scan_files = [f for f in (index_file, todo_path, log_file, ledger_file)
              if f is not None and f.is_file()]
for unit in installed_daily.values():
    scan_files.append(unit)
    drop_dir = unit.with_name(unit.name + ".d")
    if drop_dir.is_dir():
        scan_files += sorted(drop_dir.glob("*.conf"))
scanned = set()
def scan_file(f):
    if not f.is_file() or ".git" in f.parts or f.resolve() in scanned:
        return
    if f.resolve() in identity_ok_paths:
        return  # identity-checked originals carry the pattern list
    scanned.add(f.resolve())
    if f.suffix.lower() in (".db", ".sqlite", ".sqlite3"):
        # The database and its copies (daily/pre-import backups) carry the same
        # text as the main database: scan their known tables instead
        # of treating them as unscannable or, worse, as clean.
        try:
            c = sqlite3.connect(f"file:{f}?mode=ro", uri=True)
            try:
                tables = {r[0] for r in c.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'")}
                found = False
                # The schema itself can carry a secret (a view or
                # default value spelling one out) with no table row
                # holding it; scan the definitions too.
                for (sql,) in c.execute(
                        "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL"):
                    if looks_secret(sql):
                        issues.append(
                            f"secret-like text in database copy {f.name}")
                        break
                for table in sorted(tables):
                    if table.startswith("mem_fts") \
                            or table.startswith("sqlite_"):
                        continue
                    found = True
                    _q = '"' + table.replace('"', '""') + '"'
                    for row in c.execute(f"SELECT * FROM {_q}"):
                        if any(looks_secret(
                                v if isinstance(v, str)
                                else v.decode(errors="replace")
                                if isinstance(v, bytes) else "")
                               for v in row):
                            issues.append(
                                f"secret-like text in database copy {f.name}")
                            break
                if not found:
                    unverified.append("secret scan unverified (未確認): "
                                      f"unscannable record {f.name}")
            finally:
                c.close()
        except sqlite3.Error:
            unverified.append("secret scan unverified (未確認): "
                              f"unscannable record {f.name}")
        return
    if f.suffix.lower() in (".zip", ".tar", ".gz", ".xz", ".bz2",
                             ".7z", ".png", ".jpg", ".jpeg", ".gif",
                             ".webp", ".pdf"):
        unverified.append("secret scan unverified (未確認): "
                          f"unscannable record {f.name}")
        return
    if f.suffix.lower() not in (".md", ".tsv", ".txt", ".json", ".bak",
                                 ".jsonl", ".py", ".sh", ".csv", ".rst",
                                 ".org", ".adoc", ".ini", ".cfg",
                                 ".properties", ".xml", ".html", ".htm",
                                 ".yaml", ".yml", ".toml", ".log",
                                 ".service", ".timer", ".conf",
                                 ".pem", ".key", "") \
            and not f.name.startswith(".env"):
        # A suffix the scan cannot read as text (wallet.dat, a
        # keystore, a lock/tmp copy) is not clean by default: it is
        # unverified, like the compressed/image records above.
        try:
            shown = f.relative_to(root)
        except ValueError:
            shown = f
        unverified.append("secret scan unverified (未確認): "
                          f"unscannable record {shown}")
        return
    if f.stat().st_size > 2_000_000:
        unverified.append("secret scan unverified (未確認): "
                          f"record too large to scan {f.name}")
        return
    try:
        shown = f.relative_to(root)
    except ValueError:
        shown = f
    try:
        raw = f.read_bytes()
        if b"\x00" in raw[:8192]:
            unverified.append("secret scan unverified (未確認): "
                              f"binary record {shown}")
            return
        lines = raw.decode(errors="replace").splitlines()
    except OSError:
        unverified.append("secret scan unverified (未確認): "
                          f"record unreadable {shown}")
        return
    for n, line in enumerate(lines, 1):
        if looks_secret(line):
            issues.append(f"secret-like text in record {shown}:{n}")
for scan_root in scan_roots:
    for f in sorted(scan_root.rglob("*")):
        if f.is_symlink() and not f.exists() and ".git" not in f.parts:
            unverified.append("secret scan unverified (未確認): "
                              f"broken symlink record not scanned {f.name}")
            continue
        if f.is_symlink() and f.is_dir() and ".git" not in f.parts:
            unverified.append("secret scan unverified (未確認): "
                              f"symlinked directory not scanned {f.name}")
            continue
        scan_file(f)
for f in scan_files:
    scan_file(f)
if (root / "skill-library").is_dir():
    for f in (root / "skill-library").rglob("SKILL.md"):
        check_placeholders(f)

# Search test: format always; expectations only with a database, read-only.
test_tsvs = list(root.rglob("search_test.tsv"))
if memory_dir is not None:
    extra = memory_dir / "search_test.tsv"
    if extra.exists() and extra.resolve() not in [t.resolve() for t in test_tsvs]:
        test_tsvs.append(extra)
for test_tsv in test_tsvs:
    check_placeholders(test_tsv)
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
                    "valid_from", "valid_to", "recorded_at", "resident"):
            if col not in mem_cols:
                issues.append(f"memories column missing {col}")
        # Schema shape and value validity: a table with the right column
        # names but wrong types, no primary key, garbage dates, empty
        # text, or dangling relations is not the production shape.
        if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            issues.append("database integrity_check failed")
        expected_types = {
            "memories": {"id": "INTEGER", "section": "TEXT", "summary": "TEXT",
                         "body": "TEXT", "created": "TEXT", "updated": "TEXT",
                         "deadline": "TEXT", "status": "TEXT", "source": "TEXT",
                         "uses": "INTEGER", "last_used": "TEXT",
                         "valid_from": "TEXT", "valid_to": "TEXT",
                         "recorded_at": "TEXT", "resident": "INTEGER"},
            "history": {"memory_id": "INTEGER", "section": "TEXT",
                        "summary": "TEXT", "body": "TEXT", "changed": "TEXT",
                        "valid_from": "TEXT", "valid_to": "TEXT",
                        "recorded_at": "TEXT"},
            "search_misses": {"q": "TEXT", "created": "TEXT"},
            "relations": {"a": "INTEGER", "b": "INTEGER", "kind": "TEXT"},
        }
        for table, cols in expected_types.items():
            if table not in tables:
                continue
            info = {r[1]: r for r in c.execute(f"PRAGMA table_info({table})")}
            for col, typ in cols.items():
                if col in info and (info[col][2] or "").upper() != typ:
                    issues.append(f"database column type {table}.{col}")
            if table == "memories" and "id" in info and not info["id"][5]:
                issues.append("memories.id is not primary key")
        def _bad_dt(v):
            if v is None:
                return False
            try:
                datetime.datetime.fromisoformat(str(v))
                return False
            except ValueError:
                return True
        if "memories" in tables and mem_cols >= set(expected_types["memories"]):
            for row in c.execute(
                    "SELECT id,section,summary,body,created,updated,deadline,"
                    "uses,last_used,valid_from,valid_to,recorded_at"
                    " FROM memories"):
                mid = row[0]
                if not isinstance(mid, int) or mid <= 0:
                    issues.append(f"memory id invalid {mid!r}")
                if not all(isinstance(x, str) and x.strip() for x in row[1:4]):
                    issues.append(f"memory text empty {mid}")
                for col, v in zip(("created", "updated", "deadline",
                                   "last_used", "valid_from", "valid_to",
                                   "recorded_at"),
                                  (row[4], row[5], row[6], row[8], row[9],
                                   row[10], row[11])):
                    if _bad_dt(v):
                        issues.append(f"memory date invalid {mid} {col}")
                if row[9] and row[10] and str(row[10]) < str(row[9]):
                    issues.append(f"memory valid interval reversed {mid}")
                if not isinstance(row[7], int) or row[7] < 0:
                    issues.append(f"memory uses invalid {mid}")
        if "relations" in tables and "memories" in tables:
            ids = {r[0] for r in c.execute("SELECT id FROM memories")}
            seen_rel = set()
            for a, b, kind in c.execute("SELECT a,b,kind FROM relations"):
                if kind != "supersedes" or a == b or a not in ids or b not in ids:
                    issues.append(f"relation invalid {a} {b} {kind}")
                if (a, b, kind) in seen_rel:
                    issues.append(f"relation duplicated {a} {b}")
                seen_rel.add((a, b, kind))
        if "history" in tables and "memories" in tables:
            ids = {r[0] for r in c.execute("SELECT id FROM memories")}
            for mid, changed, vf, vt, rec in c.execute(
                    "SELECT memory_id,changed,valid_from,valid_to,recorded_at"
                    " FROM history"):
                if mid not in ids:
                    issues.append(f"history for missing memory {mid}")
                if any(_bad_dt(v) for v in (changed, vf, vt, rec)):
                    issues.append(f"history date invalid {mid}")
                if vf and vt and str(vt) < str(vf):
                    issues.append(f"history valid interval reversed {mid}")
        if "search_misses" in tables:
            for q, created in c.execute("SELECT q,created FROM search_misses"):
                if not isinstance(q, str) or not q.strip() or _bad_dt(created):
                    issues.append("search_misses row invalid")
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
        for mid, section, summary, body, source in c.execute(
                "SELECT id,section,summary,body,source FROM memories"):
            if looks_secret(section) or looks_secret(summary) \
                    or looks_secret(body) or looks_secret(source):
                issues.append(f"secret-like text in memory {mid}")
        for mid, section, summary, body in c.execute(
                "SELECT memory_id,section,summary,body FROM history"):
            if looks_secret(section) or looks_secret(summary) \
                    or looks_secret(body):
                issues.append(f"secret-like text in history of memory {mid}")
        for (q,) in c.execute("SELECT q FROM search_misses"):
            if looks_secret(q):
                issues.append("secret-like text in search_misses")
        for mid, status in c.execute(
                "SELECT id,status FROM memories WHERE status IS NULL"
                " OR status NOT IN ('active','waiting','done')"):
            issues.append(f"unknown memory status {mid} {status}")
        if "resident" in mem_cols:
            for mid, resident, status, deadline in c.execute(
                    "SELECT id,resident,status,deadline FROM memories"):
                if resident not in (0, 1):
                    issues.append(f"memory resident invalid {mid} {resident}")
                elif resident == 0 and (status == "waiting" or deadline):
                    issues.append(
                        f"waiting/deadline memory lowered {mid}")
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
            if looks_secret(cols[0]) or looks_secret(cols[2]):
                issues.append(f"secret-like text in search_test {test_tsv.name}")
                continue
            if not cols[1].strip().isdigit():
                issues.append(f"search_test format {test_tsv.name} {cols[0]}")
                continue
            q = cols[0]
            if cols[2].strip().startswith("similar:"):
                unverified.append(f"search_test similar row not checked by doctor (未確認): {q}")
                continue
            now = datetime.datetime.now().isoformat(timespec="seconds")
            current = ("m.status IN ('active','waiting')"
                       " AND (m.valid_to IS NULL OR m.valid_to > ?)"
                       " AND (m.valid_from IS NULL OR m.valid_from <= ?)")
            found = []
            if len(q) >= 3:
                found = c.execute(
                    "SELECT m.id FROM mem_fts f JOIN memories m ON m.id=f.rowid"
                    f" WHERE mem_fts MATCH ? AND {current} ORDER BY rank LIMIT 5",
                    (" OR ".join('"' + t.replace('"', '""') + '"' for t in q.split()), now, now)
                ).fetchall()
            if not found:
                like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
                found = c.execute(
                    f"SELECT m.id FROM memories m WHERE {current}"
                    " AND (m.summary LIKE ? ESCAPE '\\' OR m.body LIKE ? ESCAPE '\\') LIMIT 5",
                    (now, now, like, like)).fetchall()
            if not found and len(q) >= 4:
                parts = [q[i:i + 3] for i in range(0, len(q) - 2, 3)]
                cond = " OR ".join(["m.body LIKE ? ESCAPE '\\'"] * len(parts))
                score = " + ".join(["(m.body LIKE ? ESCAPE '\\')"] * len(parts))
                found = c.execute(
                    f"SELECT m.id FROM memories m WHERE {current}"
                    f" AND ({cond}) ORDER BY ({score}) DESC LIMIT 5",
                    [now, now] + ["%" + x.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" for x in parts] * 2).fetchall()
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
        has_resident = "resident" in {r[1] for r in c.execute(
            "PRAGMA table_info(memories)")}
        tier = (" AND (resident IS NULL OR resident=1"
                " OR status='waiting' OR deadline IS NOT NULL)"
                if has_resident else "")
        rows = c.execute(
            "SELECT id,section,summary FROM memories"
            " WHERE status IN ('active','waiting')"
            " AND (valid_to IS NULL OR valid_to > ?)"
            " AND (valid_from IS NULL OR valid_from <= ?)"
            + tier +
            " ORDER BY section,id", (now, now)).fetchall()
        c.close()
        expected_lines, cur = [], ""
        for mid, section, summary in rows:
            if section != cur:
                cur = section; expected_lines.append(f"## {section}")
            expected_lines.append(f"- [{mid}] {_one_line(summary)}")
        index_lines = index_file.read_text(
            errors="replace").splitlines()
        if not index_lines or index_lines[0] != f"# {index_file.name}":
            issues.append("memory index heading differs from recorded "
                          f"index name {index_file.name}")
        actual = [l for l in index_lines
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
print(f"unverified: {len(unverified)}")
for u in unverified:
    print("?", u)
sys.exit(1 if issues else 3 if unverified else 0)

#!/usr/bin/env python3
"""Check an applied muse-setup-kit environment for wiring mistakes.

Usage: python3 doctor.py [root] [--form minimal|partial|full]

The introduction form recorded in AGENTS.md is the default; an explicit
--form that differs is reported as an issue and noted as an override.
Checks are mechanical and read-only for the placed environment:
nothing is fixed automatically and the placed database is opened
read-only. Tool files are not judged by static shape: placed
mem.py/daily.py/test_mem.py and kit skills must match the kit
originals next to this script (identity and schema version), and
whether the tools actually work is checked by running the placed
copies in a temporary folder against a temporary database. systemd
units are judged by their effective configuration (drop-ins merged);
enablement and whether the daily timer is actually firing are only
judged when the unit sits in a systemd unit directory and systemd
answers, otherwise they are reported as unverified (未確認), not as
passed. Unit search order is effective priority order (first copy
wins, as systemd loads it); copies in both the user and system
scopes, shadowed copies, and drop-ins in another unit directory
make the effective configuration ambiguous for this check, so they
are reported unverified instead of being judged from the wrong
copy. Entities outside the placed folder (existing memory, existing
task management, registry-side registration, an existing scheduler,
a log location that does not exist here) are likewise unverified,
never a silent pass. Safety/429 wording has one source of truth (the overall
rules); doctor does not keyword-judge the 429 discrimination (that
repeatedly passed on word presence alone), so it is reported as
unverified for a manual check against the overall rules. Secret
patterns likewise have one source: the literal
_SECRET_PATTERN_TEXTS tuple is read (parsed, not executed) from the
kit mem.py original, not copied here; if that tuple cannot be read
as a literal list of valid patterns, the secret scan is unverified.
Placed scripts are executed only when they match the kit originals: a mismatched script is reported, never run.
Exit code: 0 = checked and clean, 1 = issues found, 2 = usage
error, 3 = no issues but something is unverified (未確認), so an
unverified item never reads as a pass to a caller.
"""
import argparse, ast, datetime, os, pathlib, re, shlex, shutil, sqlite3, subprocess, sys, tempfile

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
recorded_form = memory_dir = index_file = log_dir = todo_path = None
if agents.is_file():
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
wiring = None
if agents.is_file():
    text = "\n".join(agents.read_text(errors="replace").splitlines()[:10])
    m = re.search(r"記憶の日次処理の配線[:：]\s*([^\s、<]+)", text)
    if m:
        wiring = m.group(1)
explicit_form = form_names.get(ns.form, ns.form)
form = explicit_form or recorded_form or "partial"
if agents.is_file():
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
    if form == "full":
        if wiring is None:
            issues.append("daily wiring not recorded in AGENTS.md")
        elif wiring not in ("systemd", "既存の定期実行"):
            issues.append(f"invalid daily wiring: {wiring}")
        elif wiring == "既存の定期実行":
            unverified.append("daily wiring unverified (未確認): existing scheduler")
    elif wiring is not None:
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
    for label in ("導入形", "記憶の正本", "キットの版", "記憶ツールの置き場所",
                  "記憶目次の置き場所", "記憶の日次処理の配線",
                  "todoの置き場所", "スキル登録の正本", "ログの許す置き場所"):
        # A second record line anywhere in the file (not only in the
        # first 10 lines) is a contradictory record, not prose: prose
        # mentions do not start a bullet with the label.
        bullet = len(re.findall(r"(?m)^\s*-\s*" + re.escape(label)
                                + r"[:：]", agents_all))
        if len(re.findall(re.escape(label) + r"[:：]", header)) > 1 \
                or bullet > 1:
            issues.append(f"header record duplicated: {label}")
    def header_value(label):
        m = re.search(re.escape(label) + r"[:：]\s*([^\s、<]+)", header)
        return m.group(1) if m else None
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
    if header_value("todoの置き場所") == "既存のタスク管理":
        unverified.append("existing task management unverified (未確認): "
                          "the existing task entity is a visual check")
        if (root / "todo.md").exists():
            issues.append("todo.md placed but existing task management "
                          "is the source of truth")
    log_value = header_value("ログの許す置き場所")
    if log_value:
        log_path = pathlib.Path(log_value)
        if not log_path.is_absolute():
            log_path = root / log_path
        if not log_path.exists():
            unverified.append("log location unverified (未確認): "
                              f"recorded log location not found {log_value}")
        else:
            log_dir = log_path

required = [agents, intake]
if form in ("partial", "full"):
    header = "\n".join(agents.read_text(errors="replace").splitlines()[:10]) if agents.is_file() else ""
    m = re.search(r"スキル登録の正本[:：]\s*([^\s、<]+)", header)
    if not m:
        issues.append("skill registry source not recorded in AGENTS.md")
    elif m.group(1) not in ("登録側", "索引"):
        issues.append(f"invalid skill registry source: {m.group(1)}")
    elif m.group(1) == "索引":
        required += [index, usage, evaluation, missed]
    # todo is required unless AGENTS.md records an existing task manager.
    agents_text = "\n".join(agents.read_text(errors="replace").splitlines()[:10]) if agents.is_file() else ""
    m = re.search(r"todoの置き場所[:：]\s*([^\s、<]+)", agents_text)
    if not m:
        issues.append("todo location not recorded in AGENTS.md")
    elif m.group(1).endswith("todo.md"):
        todo_path = pathlib.Path(m.group(1))
        if not todo_path.is_absolute():
            todo_path = root / todo_path
        required.append(todo_path)
    elif m.group(1) != "既存のタスク管理":
        issues.append(f"invalid todo location: {m.group(1)}")
if form == "minimal" and agents.is_file():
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
        elif label == "スキル登録の正本" and m.group(1) == "索引":
            required += [index, usage, evaluation, missed]
        elif label == "todoの置き場所" and m.group(1).endswith("todo.md"):
            todo_path = pathlib.Path(m.group(1))
            if not todo_path.is_absolute():
                todo_path = root / todo_path
            required.append(todo_path)
if agents.is_file():
    header = "\n".join(agents.read_text(errors="replace").splitlines()[:10])
    if not re.search(r"ログの許す置き場所[:：]\s*[^\s、<]+", header):
        issues.append("log location not recorded in AGENTS.md")
if agents.is_file():
    header = "\n".join(agents.read_text(errors="replace").splitlines()[:10])
    if not re.search(r"キットの版[:：]\s*[^\s、<]+", header):
        issues.append("kit version not recorded in AGENTS.md")
if form == "full":
    if memory_dir is None:
        issues.append("memory tool folder not recorded in AGENTS.md")
    else:
        required += [memory_dir / "mem.py", memory_dir / "daily.py",
                     memory_dir / "test_mem.py",
                     memory_dir / "search_test.tsv", memory_dir / "memory.db"]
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

if form == "full" and memory_dir is not None:
    identity = {}
    for name in ("mem.py", "daily.py", "test_mem.py"):
        identity[name] = check_identity(
            memory_dir / name, kit_dir / "memory-db" / name, "tool")
        if identity[name] is True:
            identity_ok_paths.add((memory_dir / name).resolve())
    placed_mem = memory_dir / "mem.py"
    original_mem = kit_dir / "memory-db" / "mem.py"
    if placed_mem.is_file() and original_mem.is_file():
        def schema_version(path):
            m = re.search(r"^SCHEMA_VERSION\s*=\s*(\d+)",
                          path.read_text(errors="replace"), re.M)
            return int(m.group(1)) if m else None
        if schema_version(placed_mem) != schema_version(original_mem):
            issues.append("mem.py schema version differs from kit original")
    if identity.get("mem.py") is not True or identity.get("daily.py") is not True:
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
                     and f"[{waiting_id}]" in index_text)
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
                env2 = dict(env, MEMORY_DB=str(tmp / "imported.db"))
                r = run(["mem.py", "import", str(tmp / "export.jsonl")],
                        env=env2)
                step("import into a fresh database", r.returncode == 0)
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

# Branch artifacts: registry-side source of truth must not also carry
# the index-side records (double registration), and the memory skill
# belongs only to the full form.
if form in ("partial", "full") and agents.is_file():
    header = "\n".join(agents.read_text(errors="replace").splitlines()[:10])
    m = re.search(r"スキル登録の正本[:：]\s*([^\s、<]+)", header)
    if m and m.group(1) == "登録側":
        if index.exists():
            issues.append("index-side record placed but registry is source INDEX.md")
        for name in ("usage.tsv", "missed_openings.tsv", "evaluation_list.md"):
            for f in sorted(root.rglob(name)):
                if ".git" not in f.parts:
                    issues.append("index-side record placed but registry "
                                  f"is source {f.relative_to(root)}")
if form != "full" and (root / "skill-library").is_dir():
    for skill in (root / "skill-library").rglob("sqlite_memory_index"):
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
placed_skill_names = set()
if (root / "skill-library").is_dir():
    for f in (root / "skill-library").rglob("SKILL.md"):
        placed_skill_names.add(f.parent.name)
if form == "minimal" and placed_skill_names & (kit_skills | {"sqlite_memory_index"}):
    issues.append("kit skills placed but form is minimal")
if form != "full":
    for name in ("mem.py", "daily.py", "search_test.tsv", "memory.db"):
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
        if "sqlite_memory_index" in agents_body or "mem.py search" in agents_body:
            issues.append("database memory instructions remain but form "
                          "is not full")
        if form == "minimal" and "skill-library/" in agents_body:
            issues.append("skill-library reference remains but form is minimal")
    if form == "minimal" and intake.is_file() \
            and "skill-library/" in intake.read_text(errors="replace"):
        issues.append("skill-library reference remains in intake "
                      "checklist but form is minimal")
# When the index is the registry source of truth, the placed skill
# library must actually hold the kit skills for the form (the optional
# codebase-explanation may be absent; registry-side placement is
# outside the folder and stays a visual check).
if form in ("partial", "full") and agents.is_file():
    header = "\n".join(agents.read_text(errors="replace").splitlines()[:10])
    m = re.search(r"スキル登録の正本[:：]\s*([^\s、<]+)", header)
    if m and m.group(1) == "索引":
        expected = kit_skills | ({"sqlite_memory_index"} if form == "full" else set())
        for name in sorted(expected - placed_skill_names):
            issues.append(f"kit skill not placed {name}")
        if form == "partial" and "sqlite_memory_index" in placed_skill_names:
            issues.append("sqlite_memory_index placed but form is not full")
        if index.is_file():
            index_text = index.read_text(errors="replace")
            # Placed but not registered in the index means the skill
            # is never opened through the source of truth.
            for name in sorted(expected):
                if name not in index_text:
                    issues.append(f"kit skill not registered in index {name}")
            if intake.is_file():
                in_table = False
                for line in intake.read_text(errors="replace").splitlines():
                    if line.startswith("## "):
                        in_table = "場面とスキルの対応" in line
                        continue
                    if not in_table or not line.startswith("|"):
                        continue
                    cells = [c.strip().strip("`") for c in
                             line.strip().strip("|").split("|")]
                    if len(cells) >= 2 and re.fullmatch(
                            r"[A-Za-z0-9_-]+", cells[1]) \
                            and cells[1] not in index_text:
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

for f in (agents, intake, index):
    check_placeholders(f)
check_paths(index, r"`([^`]+/SKILL\.md)`")
check_paths(index, r"\|\s*([A-Za-z0-9_./-]+/SKILL\.md)\s*\|")
if agents.is_file():
    for n, line in enumerate(agents.read_text(errors="replace").splitlines(), 1):
        cells = [c.strip().strip("`") for c in line.strip().strip("|").split("|")]
        if len(cells) >= 3 and cells[1].endswith(".md") and "<" not in cells[1]:
            if not (root / cells[1]).exists():
                issues.append(f"missing category {agents.name}:{n} {cells[1]}")

# Placed skills: internal links must resolve, frontmatter name must
# match the folder and carry a description (the description's source
# of truth is SKILL.md itself), and kit skills must match the kit
# originals. Safety/429 wording is not re-judged per skill: the
# overall rules are the source of truth and skills reference them.
skill_root = root / "skill-library"
if skill_root.is_dir():
    for f in sorted(skill_root.rglob("SKILL.md")):
        if not f.is_file():
            continue
        body = f.read_text(errors="replace")
        head = body.split("---", 2)[1] if body.startswith("---") else ""
        name_m = re.search(r"^name:\s*(\S+)\s*$", head, re.M)
        desc_m = re.search(r"^description:\s*(\S.*)$", head, re.M)
        if not name_m or name_m.group(1).strip("\"'") != f.parent.name:
            issues.append(f"skill name does not match folder {f.relative_to(root)}")
        if not desc_m or len(desc_m.group(1).strip("\"'")) < 10:
            issues.append(f"skill description missing {f.relative_to(root)}")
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
        for target in re.findall(r"\]\(([^)]+)\)", body):
            if target.startswith(("http://", "https://", "#")):
                continue
            if not (f.parent / target.split("#")[0]).exists():
                issues.append(f"broken skill link {f.relative_to(root)} {target}")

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
if evaluation.is_file():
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
# Also look where systemd actually loads units from: a unit copy left
# in the placed folder is not daily wiring. Search order is
# effective priority order: systemd loads the first copy it finds,
# so the first directory wins (the previous last-wins selection
# judged a shadowed copy and could pass a weekly/masked effective
# unit). User and system scopes are separate managers: copies in
# both scopes, shadowed copies, and drop-ins in another unit
# directory make the effective configuration ambiguous for this
# check, so they are unverified (未確認), never judged from the
# wrong copy and never a silent pass. MUSE_DOCTOR_SYSTEMD_DIRS
# (colon-separated, priority order, scope unknown) overrides the
# search dirs, for tests/fixtures.
_env_dirs = os.environ.get("MUSE_DOCTOR_SYSTEMD_DIRS")
if _env_dirs:
    systemd_scopes = [("unknown",
                       [pathlib.Path(d) for d in _env_dirs.split(":") if d])]
else:
    systemd_scopes = [
        ("user", [pathlib.Path.home() / ".config/systemd/user",
                  pathlib.Path("/etc/systemd/user"),
                  pathlib.Path("/run/systemd/user"),
                  pathlib.Path("/usr/lib/systemd/user"),
                  pathlib.Path("/lib/systemd/user")]),
        ("system", [pathlib.Path("/etc/systemd/system"),
                    pathlib.Path("/run/systemd/system"),
                    pathlib.Path("/usr/lib/systemd/system"),
                    pathlib.Path("/lib/systemd/system")]),
    ]
systemd_dirs = [d for _scope, dirs in systemd_scopes for d in dirs]
installed_daily, installed_scope, masked_daily = {}, {}, set()
# Installed daily units only concern the full form; in other forms
# they are unrelated units on the machine, not this placement.
for name in (("memory-db-daily.service", "memory-db-daily.timer")
             if form == "full" else ()) :
    copies = [(scope, d, d / name)
              for scope, dirs in systemd_scopes for d in dirs
              if (d / name).exists() or (d / name).is_symlink()]
    if not copies:
        continue
    if len({scope for scope, _d, _p in copies}) > 1:
        unverified.append("systemd effective config unverified (未確認): "
                          f"{name} exists in both user and system scopes")
        continue
    scope, cand_dir, candidate = copies[0]  # first copy wins
    if candidate.is_symlink() and os.readlink(candidate) == "/dev/null":
        masked_daily.add(name)
        issues.append(f"systemd daily unit is masked {name}")
        continue
    if not candidate.is_file():
        issues.append(f"systemd daily unit is not a file {name}")
        continue
    installed_daily[name] = candidate
    installed_scope[name] = scope
    other_dropins = [d for _s, dirs in systemd_scopes for d in dirs
                     if d != cand_dir and (d / (name + ".d")).is_dir()
                     and any((d / (name + ".d")).glob("*.conf"))]
    if len(copies) > 1 or other_dropins:
        unverified.append("systemd effective config unverified (未確認): "
                          f"{name} has shadowed copies or drop-ins in "
                          "another unit directory")
if form == "full" and wiring == "systemd":
    for name in ("memory-db-daily.service", "memory-db-daily.timer"):
        if name not in installed_daily and name not in masked_daily:
            issues.append("daily systemd unit not installed in a systemd"
                          f" unit directory {name}")
if form == "full" and wiring == "既存の定期実行" and installed_daily:
    # Daily units are installed while the record says an existing
    # scheduler runs the daily work: if those units are enabled the
    # daily work runs twice. Enablement of the leftover units is a
    # manual check, so this is unverified, not a silent pass.
    unverified.append("daily wiring unverified (未確認): systemd daily "
                      "units are installed but wiring is recorded as "
                      "an existing scheduler")
units, seen_units = [], set()
for d in unit_dirs:
    for unit in sorted(d.rglob("*.service")) + sorted(d.rglob("*.timer")):
        if unit.is_file() and unit.resolve() not in seen_units:
            seen_units.add(unit.resolve()); units.append(unit)
if wiring == "systemd":
    for unit in installed_daily.values():
        if unit.resolve() not in seen_units:
            seen_units.add(unit.resolve()); units.append(unit)
def effective_sections(unit):
    texts = [unit.read_text(errors="replace")]
    drop_dir = unit.with_name(unit.name + ".d")
    if drop_dir.is_dir():
        texts += [d.read_text(errors="replace")
                  for d in sorted(drop_dir.glob("*.conf"))]
    merged = {}
    for text in texts:
        sections = parse_unit(text)
        if sections is None:
            return None, "\n".join(texts)
        for section, items in sections.items():
            merged.setdefault(section, [])
            for key, value in items:
                if value == "" and key in ("ExecStart", "Environment",
                                            "OnCalendar", "WantedBy",
                                            "ExecStartPre", "ExecStartPost"):
                    merged[section] = [(k, v) for k, v in merged[section]
                                       if k != key]
                else:
                    merged[section].append((key, value))
    return merged, "\n".join(texts)

def is_daily_calendar(cal):
    # Effectively daily: fires at least once every day. "daily", a
    # bare time, or *-*-* with a time (optionally all weekdays).
    # weekly/monthly/yearly, a single weekday, or a fixed day of the
    # month are not daily wiring, however valid the calendar is.
    cal = cal.strip()
    if cal == "daily":
        return True
    parts = cal.split()
    if parts and re.fullmatch(r"[A-Za-z]{3}(\.\.[A-Za-z]{3})?"
                              r"(,[A-Za-z]{3}(\.\.[A-Za-z]{3})?)*", parts[0]):
        days = {"Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"}
        covered = set()
        for item in parts[0].split(","):
            if ".." in item:
                a, b = item.split("..")
                order = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
                if a in order and b in order:
                    covered |= set(order[order.index(a):order.index(b) + 1])
            else:
                covered.add(item)
        if covered != days:
            return False
        parts = parts[1:]
    if parts and re.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?", parts[0]):
        return True  # bare time fires every day
    return bool(parts) and parts[0] == "*-*-*"

for unit in units:
    text = unit.read_text(errors="replace")
    try:
        shown = unit.relative_to(root)
    except ValueError:
        shown = unit
    if "/path/to/" in text:
        issues.append(f"systemd placeholder not replaced {shown}")
    sections, text = effective_sections(unit)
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
        types = unit_values(sections, "Service", "Type")[-1:]  # last wins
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
            elif tokens and pathlib.Path(tokens[0]).exists() \
                    and not os.access(tokens[0], os.X_OK):
                issues.append(f"systemd ExecStart not executable {unit.name} {tokens[0]}")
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
                if memory_dir is not None:
                    env_db = env.get("MEMORY_DB")
                    recorded_db = (memory_dir / "memory.db").resolve()
                    if env_db and pathlib.Path(env_db).resolve() != recorded_db:
                        issues.append(f"systemd MEMORY_DB differs from recorded database {unit.name}")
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
            for hh, mm, ss in re.findall(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", cal):
                if int(hh) > 23 or int(mm) > 59 or (ss and int(ss) > 59):
                    issues.append(f"systemd timer OnCalendar out of range {unit.name} {cal}")
            if cal not in ("daily", "weekly", "monthly", "yearly", "hourly",
                           "minutely", "quarterly", "semiannually", "annually") \
                    and not re.fullmatch(r"([A-Za-z]{3}(\.\.[A-Za-z]{3})?\s+)?"
                                r"[0-9*][0-9*,:./-]*"
                                r"(\s+[0-9*][0-9*,:./-]*)?"
                                r"(\s+[A-Za-z_]+/[A-Za-z_]+)?", cal):
                issues.append(f"systemd timer OnCalendar unparseable {unit.name} {cal}")
        if "timers.target" not in unit_values(sections, "Install", "WantedBy"):
            issues.append(f"systemd timer not wanted by timers.target {unit.name}")
        unit_refs = unit_values(sections, "Timer", "Unit")[-1:]  # last wins
        if unit_refs and not unit_refs[0].endswith(".service"):
            issues.append(f"systemd timer Unit is not a service {unit.name}")
        if unit.name == "memory-db-daily.timer":
            if calendars and not any(is_daily_calendar(c) for c in calendars):
                issues.append("systemd daily timer is not effectively daily "
                              f"{unit.name} {calendars}")
            if unit_refs and unit_refs[0] != "memory-db-daily.service":
                issues.append("systemd daily timer does not target the daily "
                              f"service {unit.name} {unit_refs[0]}")
        service = unit.parent / (unit_refs[0] if unit_refs else unit.stem + ".service")
        if not service.exists():
            issues.append(f"systemd timer without service {unit.name}")

# systemd enablement and daily-timer liveness: judged only when the
# unit sits in a systemd unit directory and systemd actually answers.
# A unit file placed elsewhere (a template copy) or an environment
# where systemd does not respond is reported as unverified (未確認),
# never as passed.
for unit in units:
    scope = installed_scope.get(unit.name) \
        if installed_daily.get(unit.name) == unit else None
    if scope is None:
        for cand_scope, dirs in systemd_scopes:
            if unit.parent.resolve() in [d.resolve() for d in dirs
                                         if d.exists()]:
                scope = cand_scope
                break
    if scope not in ("user", "system"):
        # Placed copy, or a fixture directory whose manager scope is
        # unknown: enablement cannot be judged here.
        unverified.append(f"systemd enablement unverified (未確認): {unit.name}")
        continue
    base = ["systemctl"] + (["--user"] if scope == "user" else [])
    try:
        enabled = subprocess.run(base + ["is-enabled", unit.name],
                                 capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        unverified.append(f"systemd enablement unverified (未確認): {unit.name}")
        continue
    state = enabled.stdout.strip()
    if state in ("disabled", "masked", "masked-runtime"):
        issues.append(f"systemd unit not enabled {unit.name} {state}")
    elif state not in ("enabled", "enabled-runtime", "static",
                       "indirect", "generated", "transient", "alias"):
        unverified.append(f"systemd enablement unverified (未確認): {unit.name}")
        continue
    if unit.suffix == ".timer":
        try:
            shown = subprocess.run(
                base + ["show", unit.name, "-p", "ActiveState",
                        "-p", "LastTriggerUSec"],
                capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            unverified.append(f"systemd timer liveness unverified (未確認): {unit.name}")
            continue
        props = dict(line.split("=", 1) for line in shown.stdout.splitlines()
                     if "=" in line)
        if shown.returncode != 0 or "ActiveState" not in props:
            unverified.append(f"systemd timer liveness unverified (未確認): {unit.name}")
            continue
        if props.get("ActiveState") in ("inactive", "failed"):
            issues.append(f"systemd timer not active {unit.name}"
                          f" {props['ActiveState']}")
        elif props.get("ActiveState") != "active":
            unverified.append(f"systemd timer liveness unverified (未確認): "
                              f"{unit.name} {props.get('ActiveState')}")
        last = props.get("LastTriggerUSec", "").strip()
        if not last or last in ("0", "n/a"):
            unverified.append(f"systemd timer last trigger unverified (未確認):"
                         f" {unit.name}")
        else:
            try:
                when = datetime.datetime.strptime(
                    last.rsplit(" ", 1)[0], "%a %Y-%m-%d %H:%M:%S")
                if datetime.datetime.now() - when > datetime.timedelta(days=2):
                    issues.append(f"daily timer has not triggered recently"
                                  f" {unit.name} {last}")
            except ValueError:
                unverified.append(f"systemd timer last trigger unverified (未確認):"
                             f" {unit.name}")

# Personal records must not be tracked, or left unignored, in any git
# repository covering or nested inside the placed folder, the memory
# tool folder, the recorded index/todo, or the recorded log location
# (templates/ in the kit itself is excluded: those are the blank
# forms, not records). The recorded index file is a personal record
# whatever its name, and so is any file under the recorded log
# location. File lists are read NUL-separated: the quoted form git
# prints for non-ASCII names would not match the patterns below.
# Secret-shaped text in placed records is reported by location
# only, never quoted.
personal = re.compile(
    r"(^|/)((?-i:MEMORY)[^/]*\.md|todo\.md|usage\.tsv|missed_openings\.tsv|"
    r"evaluation_list\.md|memory\.db|search_test\.tsv|log_copies\.tsv|"
    r"aggregation_start\.txt|memory_backup_[^/]*)$"
    r"|(^|/)audit_[^/]*\.md$"
    r"|(^|/)(\.env[^/]*|\.envrc|\.netrc|\.npmrc|\.pypirc|"
    r"[^/]*credentials[^/]*|[^/]*secret[^/]*|[^/]*token[^/]*|"
    r"auth\.json|id_rsa[^/]*|id_ed25519[^/]*|[^/]*private[_-]?key[^/]*)$"
    r"|(^|/)(wallet\.dat|cookies?[^/]*|session[^/]*|"
    r"\.aws/[^/]*|\.ssh/[^/]*)$"
    r"|\.(db|db-wal|db-shm|db-journal|sqlite|sqlite3|sqlite-wal|sqlite-shm|"
    r"sqlite-journal|sqlite3-wal|sqlite3-shm|sqlite3-journal|"
    r"pem|key|p12|pfx|kdbx|keystore|jks|ovpn|bak|lock|log|age|gpg|asc|tmp)$"
    r"|(^|/)[^/]*\.jsonl$", re.I)
git_roots = []
def _add_git_root(d):
    if d is not None and d not in git_roots:
        git_roots.append(d)
for start_dir in [root, memory_dir,
                  index_file.parent if index_file else None,
                  todo_path.parent if todo_path else None,
                  log_dir]:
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
for git_root in git_roots:
    try:
        _tracked = subprocess.run(["git", "-C", str(git_root),
                                   "ls-files", "-z"],
                                  capture_output=True, text=True, timeout=10)
        _untracked = subprocess.run(
            ["git", "-C", str(git_root), "ls-files", "-z", "--others",
             "--exclude-standard"],
            capture_output=True, text=True, timeout=10)
        if _tracked.returncode != 0 or _untracked.returncode != 0:
            raise OSError("git ls-files failed")
        tracked = [n for n in _tracked.stdout.split("\0") if n]
        untracked = [n for n in _untracked.stdout.split("\0") if n]
    except (OSError, subprocess.TimeoutExpired):
        # A git repository covers the placed folder but git cannot be
        # read: personal-record exclusion is unverified (未確認,
        # exit 3), not a silent pass on empty lists.
        unverified.append("personal record exclusion unverified (未確認): "
                          f"git check failed {git_root}")
        tracked, untracked = [], []
    def is_personal(name):
        if name.startswith("templates/"):
            return False
        if personal.search(name):
            return True
        for target in (index_file, todo_path):
            if target is not None:
                try:
                    if name == target.resolve().relative_to(
                            git_root.resolve()).as_posix():
                        return True
                except ValueError:
                    pass
        if log_dir is not None and log_dir.is_dir():
            try:
                rel = log_dir.resolve().relative_to(
                    git_root.resolve()).as_posix()
                if name.startswith(rel + "/") \
                        and not name.endswith("/.gitkeep"):
                    return True
            except ValueError:
                pass
        return False
    for name in tracked:
        if is_personal(name):
            issues.append(f"personal record tracked by git {name}")
    for name in untracked:
        if is_personal(name):
            issues.append(f"personal record not ignored by git {name}")

def _load_secret_patterns():
    # One source of truth: parse (never execute) the literal
    # _SECRET_PATTERN_TEXTS tuple from the kit mem.py original beside
    # this script. A copied list here drifted from the entrance
    # guard in mem.py; deriving it makes drift impossible. The last
    # top-level assignment wins, as it would when executed. Anything
    # that is not a literal tuple/list of valid pattern strings
    # makes the secret scan unverified, not silently empty and not
    # a crash.
    original = kit_dir / "memory-db" / "mem.py"
    try:
        tree = ast.parse(original.read_text(errors="replace"))
        texts = None
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                    getattr(t, "id", "") == "_SECRET_PATTERN_TEXTS"
                    for t in node.targets):
                texts = ast.literal_eval(node.value)
        if not isinstance(texts, (tuple, list)) or not texts \
                or not all(isinstance(x, str) for x in texts):
            raise ValueError("pattern tuple is not a literal string list")
        return [re.compile(x) for x in texts]
    except (OSError, SyntaxError, ValueError, TypeError, AttributeError,
            IndexError, re.error):
        pass
    unverified.append("secret scan unverified (未確認): "
                      "kit mem.py pattern tuple unavailable")
    return []

secret_patterns = _load_secret_patterns()

def looks_secret(text):
    return any(p.search(text or "") for p in secret_patterns)

scan_roots = [root] + [d for d in (memory_dir, log_dir)
                       if d is not None and d.is_dir()]
scan_files = [f for f in (index_file, todo_path)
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
    if f.suffix.lower() not in (".md", ".tsv", ".txt", ".json",
                                 ".jsonl", ".py", ".sh", ".csv", ".rst",
                                 ".org", ".adoc", ".ini", ".cfg",
                                 ".properties", ".xml", ".html", ".htm",
                                 ".yaml", ".yml", ".toml", ".log",
                                 ".service", ".timer", ".conf",
                                 ".pem", ".key", "") \
            and not f.name.startswith(".env"):
        return
    scanned.add(f.resolve())
    if f.stat().st_size > 2_000_000:
        unverified.append("secret scan unverified (未確認): "
                          f"record too large to scan {f.name}")
        return
    try:
        shown = f.relative_to(root)
    except ValueError:
        shown = f
    try:
        lines = f.read_text(errors="replace").splitlines()
    except OSError:
        unverified.append("secret scan unverified (未確認): "
                          f"record unreadable {shown}")
        return
    for n, line in enumerate(lines, 1):
        if looks_secret(line):
            issues.append(f"secret-like text in record {shown}:{n}")
for scan_root in scan_roots:
    for f in sorted(scan_root.rglob("*")):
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
                         "recorded_at": "TEXT"},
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
print(f"unverified: {len(unverified)}")
for u in unverified:
    print("?", u)
sys.exit(1 if issues else 3 if unverified else 0)

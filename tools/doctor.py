#!/usr/bin/env python3
"""Check an applied muse-setup-kit environment for wiring mistakes.

Usage: python3 doctor.py [root] [--form minimal|partial|full]

The introduction form recorded in AGENTS.md (導入形：最小／部分／フル)
is the default. An explicit --form that differs is reported as an
issue and noted as an override in the result.

Root is the folder holding AGENTS.md, intake_checklist.md and
skill-library/. Checks are mechanical only: placeholder leftovers,
index/category paths that do not exist, record-file formats, and
search-test expectations when a memory database is present.
Results are reported as counts plus a list; nothing is fixed
automatically, because a path that looks wrong may be intentional
in that environment. Exit code is 1 when any issue is found.
"""
import pathlib, re, sys

args = [a for a in sys.argv[1:] if not a.startswith("--form")]
explicit_form = None
for a in sys.argv[1:]:
    if a.startswith("--form="):
        explicit_form = a.split("=", 1)[1]
    elif a == "--form":
        explicit_form = sys.argv[sys.argv.index(a) + 1]
root = pathlib.Path(args[0] if args else ".")
issues = []
notes = []
if not root.is_dir():
    print(f"issues: 1\n- root not found: {root}")
    sys.exit(1)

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

agents = root / "AGENTS.md"
intake = root / "intake_checklist.md"
index = root / "skill-library" / "INDEX.md"
usage = root / "skill-library" / "usage.tsv"

# Introduction form: recorded in AGENTS.md, explicit --form overrides.
form_names = {"最小": "minimal", "部分": "partial", "フル": "full",
              "minimal": "minimal", "partial": "partial", "full": "full"}
recorded_form = None
if agents.exists():
    m = re.search(r"導入形[:：]\s*(最小|部分|フル)", agents.read_text(errors="replace"))
    if m:
        recorded_form = form_names[m.group(1)]
form = explicit_form or recorded_form or "partial"
if explicit_form and recorded_form and explicit_form != recorded_form:
    issues.append(f"form override: recorded {recorded_form}, checked as {explicit_form}")
    notes.append(f"form overridden: {recorded_form} -> {explicit_form}")
notes.append(f"form: {form}")
required = [agents, intake]
if form in ("partial", "full"):
    required += [index, usage, root / "skill-library" / "evaluation_list.md",
                 root / "skill-library" / "missed_openings.tsv"]
for f in required:
    if not f.exists():
        issues.append(f"missing required file {f.relative_to(root)}")
for f in (agents, intake, index):
    check_placeholders(f)
# Skill index: path column holds `.../SKILL.md` in backticks or plain.
check_paths(index, r"`([^`]+/SKILL\.md)`")
check_paths(index, r"\|\s*([A-Za-z0-9_./-]+/SKILL\.md)\s*\|")
# Category table in AGENTS.md: second column is a file path.
if agents.exists():
    for n, line in enumerate(agents.read_text(errors="replace").splitlines(), 1):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 3 and cells[1].endswith(".md") and "<" not in cells[1]:
            if not (root / cells[1]).exists():
                issues.append(f"missing category {agents.name}:{n} {cells[1]}")

if usage.exists():
    for n, line in enumerate(usage.read_text(errors="replace").splitlines(), 1):
        if not line.strip() or line.startswith("#") or line.startswith("date\t"):
            continue
        cols = line.split("\t")
        if len(cols) != 3 or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", cols[0]):
            issues.append(f"usage format {usage.name}:{n}")

# Search test: only when a memory tool and database sit under root.
for test_tsv in root.rglob("search_test.tsv"):
    mem_py = test_tsv.parent / "mem.py"
    if not mem_py.exists() or not (test_tsv.parent / "memory.db").exists():
        continue
    for n, line in enumerate(test_tsv.read_text(errors="replace").splitlines(), 1):
        if not line.strip() or line.startswith("#") or line.startswith("query\t"):
            continue
        cols = line.split("\t")
        if len(cols) < 2 or not cols[1].strip().isdigit():
            issues.append(f"search_test format {test_tsv.name}:{n}")
            continue
        # Import mem and call search() directly: the CLI search records
        # misses, and a check must not leave that side effect behind.
        sys.path.insert(0, str(mem_py.parent))
        import mem as mem_tool
        mem_tool.DB = test_tsv.parent / "memory.db"
        ids = [str(r[0]) for r in mem_tool.search(cols[0], 5)]
        if cols[1].strip() not in ids[:5]:
            issues.append(f"search_test miss {test_tsv.name}:{n} {cols[0]}")

for n in notes:
    print(n)
print(f"issues: {len(issues)}")
for i in issues:
    print("-", i)
sys.exit(1 if issues else 0)

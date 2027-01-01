#!/usr/bin/env python3
"""Keep the docs cheap to load: a new conversation reads CLAUDE.md, docs/STATE.md
and one task sheet, nothing else. Fails if one of them grows past its budget, if
a link is dead, if the next task has no sheet, or if an entry has no topic.

  python3 -I scripts/docs-check.py [ROOT]
"""
import re
import sys
from pathlib import Path

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent)
BUDGET = {"CLAUDE.md": 3200, "docs/STATE.md": 3500}  # characters, about 4 a token
TASK, REFERENCE = 5000, 9000
TOPICS = {"bluelink", "build", "car", "chargers", "docs", "follow", "planner", "routes", "sim", "user"}
errors = []


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def sheets(folder):
    return sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / folder).glob("*.md"))


tasks, references = sheets("docs/tasks"), sheets("docs/reference")
budget = {**BUDGET, **dict.fromkeys(tasks, TASK), **dict.fromkeys(references, REFERENCE)}
for path, limit in budget.items():
    size = len(read(path))
    if size > limit:
        errors.append(f"{path}: {size} characters, limit {limit}. Move detail to docs/reference/ or drop what is done")

state = read("docs/STATE.md")
following = re.search(r"^\*\*Next task:\*\* `(docs/tasks/[\w-]+\.md)`", state, re.M)
if not following:
    errors.append("docs/STATE.md: no line '**Next task:** `docs/tasks/NAME.md`'")
for path in tasks + references:
    if f"`{path}`" not in state:
        errors.append(f"docs/STATE.md does not list {path}")
for path in tasks:
    for heading in ("## Goal", "## Done when", "## Read"):
        if heading not in read(path):
            errors.append(f"{path}: no '{heading}'")

for path in [*budget, "README.md", "docs/DECISIONS.md", "docs/LESSONS.md"]:
    for link in re.findall(r"`((?:docs|scripts|core|ffi|ios|fixtures)/[\w./-]+)`", read(path)):
        if "ios/Generated" not in link and not (ROOT / link).exists():
            errors.append(f"{path}: {link} does not exist")

for path, entry in (("docs/DECISIONS.md", r"^- \d{4}-\d\d-\d\d · (\S+) · "), ("docs/LESSONS.md", r"^\| \d{4}-\d\d-\d\d \| (\S+) \| ")):
    for line in read(path).splitlines():
        if re.match(r"(- |\| )\d{4}-", line):
            topic = re.match(entry, line)
            if not topic or topic[1] not in TOPICS:
                errors.append(f"{path}: no known topic in '{line[:60]}'")

for e in errors:
    print("docs-check:", e, file=sys.stderr)
if errors:
    sys.exit(1)
start = sum(len(read(p)) for p in (*BUDGET, following[1]))
print(f"docs-check: a new conversation starts with {start} characters, about {start // 4} tokens")

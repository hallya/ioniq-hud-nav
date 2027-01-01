#!/usr/bin/env bash
# Decisions and lessons on the given topics only, instead of the whole files:
#   scripts/topic.sh chargers sim
# Topics: bluelink build car chargers docs follow planner routes sim user
set -euo pipefail
cd "$(dirname "$0")/.."
[ $# -gt 0 ] || { sed -n '2,4p' "$0"; exit 1; }
topics=$(IFS='|'; echo "$*")
grep -hE "^(- [0-9-]+ · ($topics) ·|\| [0-9-]+ \| ($topics) \|)" docs/DECISIONS.md docs/LESSONS.md

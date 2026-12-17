#!/usr/bin/env bash
# The brain tools' check, the same in CI and locally: compile, lint (ruff 0.6.9), tests (loopback fakes only, no Docker).
#   npm run check:brain
#   bash tools/brain/check.sh --lint            compile and ruff only
#   bash tools/brain/check.sh --files f1 f2...  only those test files in tools/brain
# Uses `ruff` from PATH when it is 0.6.9, otherwise `pipx run ruff==0.6.9` (as CI does).
set -euo pipefail
cd "$(dirname "$0")/../.."

lint() {
  python3 -m py_compile tools/brain/*.py
  if [ "$(ruff --version 2>/dev/null)" = "ruff 0.6.9" ]; then
    ruff check tools/brain
  else
    pipx run ruff==0.6.9 check tools/brain
  fi
}

case "${1:-}" in
  --lint)
    lint
    ;;
  --files)
    shift
    [ "$#" -gt 0 ] || exit 0
    python3 -I -c "import sys; sys.path.insert(0, 'tools/brain'); import rules_only; sys.exit(rules_only.run(sys.argv[1:]))" "$@"
    ;;
  "")
    lint
    python3 -I -m unittest discover -s tools/brain -p 'test_*.py'
    ;;
  *)
    echo "Usage: tools/brain/check.sh [--lint | --files test_a.py ...]" >&2
    exit 2
    ;;
esac

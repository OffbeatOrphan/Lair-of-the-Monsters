#!/usr/bin/env bash
# The brain tools' check, the same in CI and locally: compile, lint (ruff 0.6.9), tests (loopback fakes only, no Docker).
# It checks the Installer's program (installer/, spec #565) the same way.
#   npm run check:brain
# Uses `ruff` from PATH when it is 0.6.9, otherwise `pipx run ruff==0.6.9` (as CI does).
set -euo pipefail
cd "$(dirname "$0")/../.."
python3 -m py_compile tools/brain/*.py installer/*.py
if [ "$(ruff --version 2>/dev/null)" = "ruff 0.6.9" ]; then
  ruff check tools/brain installer
else
  pipx run ruff==0.6.9 check tools/brain installer
fi
python3 -I -m unittest discover -s tools/brain -p 'test_*.py'
python3 -I -m unittest discover -s installer -p 'test_*.py'

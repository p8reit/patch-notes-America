#!/usr/bin/env bash
# Offline acceptance only: no services, Docker operations, migrations or model calls.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
PYTHON="${PYTHON:-python3}"
EXPECTED="${1:-}"
ACTUAL="$(git rev-parse HEAD)"
printf '========== EDITORIAL PREFLIGHT ==========\nCommit: %s\n' "$ACTUAL"
if [[ -n "$EXPECTED" && "$ACTUAL" != "$EXPECTED" ]]; then
    echo "Wrong commit; use the exact acceptance revision." >&2
    exit 1
fi
if [[ -n "$(git status --porcelain)" ]]; then
    echo "Use a clean isolated worktree. No files were changed." >&2
    exit 1
fi
"$PYTHON" --version
command -v ffmpeg >/dev/null
command -v ffprobe >/dev/null
command -v node >/dev/null
"$PYTHON" -m pip check
git diff --check 2640538...HEAD
CACHE="$(mktemp -d)"
trap 'rm -rf "$CACHE"' EXIT
export PYTHONPATH=.
export PYTHONDONTWRITEBYTECODE=1
export PYTHONPYCACHEPREFIX="$CACHE"
echo "========== EDITORIAL REGRESSIONS =========="
"$PYTHON" -m pytest -q -p no:cacheprovider tests/test_editorial*.py
echo "========== FULL REGRESSION =========="
"$PYTHON" -m pytest -q -p no:cacheprovider
echo "========== EDITORIAL SYNTAX =========="
"$PYTHON" -m compileall -q app/editorial*.py
echo "========== FINAL WORKTREE CHECK =========="
git diff --check
if [[ -n "$(git status --porcelain)" ]]; then
    echo "Tests created or modified worktree files; inspect before deployment." >&2
    exit 1
fi
echo "========== OFFLINE ACCEPTANCE PASSED =========="

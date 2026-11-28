#!/usr/bin/env bash
# Every check a commit must pass. Exits non-zero on the first failure.
set -euo pipefail
cd "$(dirname "$0")/.."
uv run ruff check -q --no-cache .
uv run ruff format --check -q .
uv run mypy
uv run pytest -W error -q -p no:cacheprovider -m "not e2e and not stack" "$@"
if [ -f ui/package-lock.json ]; then
  npm --prefix ui run check --silent
fi
python3 scripts/leak_check.py

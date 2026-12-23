#!/usr/bin/env bash
# Full local check: format, lint, tests (saved pages only), gitleaks if installed.
set -uo pipefail
cd "$(dirname "$0")/.."
uv run ruff format --check . && uv run ruff check . || exit 1
uv run pytest -q || exit 1
if command -v gitleaks >/dev/null; then
  gitleaks dir --no-banner --redact --log-level warn tests || exit 1  # saved pages, before a commit
  gitleaks git --no-banner --redact --log-level warn . || exit 1
fi
echo "check: ok"

#!/usr/bin/env bash
# Everything that must pass before code leaves this machine (the pre-push hook runs it, and
# GitHub Actions runs it again). Usage: bash scripts/verify.sh
set -euo pipefail
cd "$(dirname "$0")/.."
FAILED=()

step() {
  local name="$1"; shift
  printf '\n== %s\n' "$name"
  if "$@"; then printf -- '-- %s: PASS\n' "$name"; else printf -- '-- %s: FAIL\n' "$name"; FAILED+=("$name"); fi
}

pip_audit() {
  mkdir -p .tmp
  uv export --frozen --no-dev --no-emit-project --format requirements-txt -o .tmp/requirements.txt -q
  uv run pip-audit -r .tmp/requirements.txt --disable-pip --require-hashes --progress-spinner off
}

step "uv lock is current" uv lock --check
step "deps installed" uv sync --frozen -q
step "ruff lint" uv run ruff check .
step "ruff format" uv run ruff format --check .
step "mypy (strict)" uv run mypy
step "tests" uv run pytest -q -m "not integration"
# The oldest Python the SDK supports: what works on a newer one may not even import there.
step "tests (Python 3.10)" uv run --isolated --frozen --python 3.10 pytest -q -m "not integration"
step "pip-audit (runtime deps)" pip_audit
step "wheel builds" uv build -q --wheel -o .tmp/dist

printf '\n'
if [[ ${#FAILED[@]} -gt 0 ]]; then printf 'VERIFY FAILED: %s\n' "${FAILED[@]}"; exit 1; fi
echo "VERIFY PASSED"

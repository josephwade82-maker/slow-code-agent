#!/usr/bin/env bash
# Quick pre-use check for the package before installing it in a real repository.
set -euo pipefail

PACKAGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="${PYTHON:-python3}"

section() {
  printf '\n== %s ==\n' "$1"
}

if ! command -v "$PYTHON" >/dev/null 2>&1; then
  echo "pre-use-check.sh: $PYTHON is not installed." >&2
  exit 1
fi
if ! command -v node >/dev/null 2>&1; then
  echo "pre-use-check.sh: node is not installed." >&2
  exit 1
fi

section "1/7 Setup self-test"
(cd "$PACKAGE_DIR" && bash setup.sh --self-test)

section "2/7 Benchmark tests"
(cd "$PACKAGE_DIR" && PYTHONDONTWRITEBYTECODE=1 "$PYTHON" -m unittest tests.test_bench -v)

section "3/7 Comment tests"
(cd "$PACKAGE_DIR" && node --test tests/test_comment_pr.mjs)

section "4/7 Conversion tests"
(cd "$PACKAGE_DIR" && node --test tests/test_convert.mjs)

section "5/7 Setup script tests"
(cd "$PACKAGE_DIR" && bash tests/test_setup.sh)

section "6/7 Run-demo script tests"
(cd "$PACKAGE_DIR" && bash tests/test_run_demo.sh)

section "7/7 Workflow checks"
(cd "$PACKAGE_DIR" && PYTHONDONTWRITEBYTECODE=1 "$PYTHON" -m unittest tests.test_workflows -v)

printf '\nPre-use check passed: setup self-test, benchmark tests, comment tests, conversion tests, setup script tests, run-demo script tests and workflow checks.\n'

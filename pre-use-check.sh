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

section "1/12 Setup self-test"
(cd "$PACKAGE_DIR" && bash setup.sh --self-test)

section "2/12 Benchmark tests"
(cd "$PACKAGE_DIR" && PYTHONDONTWRITEBYTECODE=1 "$PYTHON" -m unittest tests.test_bench -v)

section "3/12 Comment tests"
(cd "$PACKAGE_DIR" && node --test tests/test_comment_pr.mjs)

section "4/12 Conversion tests"
(cd "$PACKAGE_DIR" && node --test tests/test_convert.mjs)

section "5/12 Open pull request tests"
(cd "$PACKAGE_DIR" && node --test tests/test_open_pr.mjs)

section "6/12 Publish conversion tests"
(cd "$PACKAGE_DIR" && bash tests/test_publish_conversion.sh)

section "7/12 Setup script tests"
(cd "$PACKAGE_DIR" && bash tests/test_setup.sh)

section "8/12 Run-demo script tests"
(cd "$PACKAGE_DIR" && bash tests/test_run_demo.sh)

section "9/12 Verify-demo script tests"
(cd "$PACKAGE_DIR" && bash tests/test_verify_demo.sh)

section "10/12 Prepare-demo-repo script tests"
(cd "$PACKAGE_DIR" && bash tests/test_prepare_demo_repo.sh)

section "11/12 Workflow checks"
(cd "$PACKAGE_DIR" && PYTHONDONTWRITEBYTECODE=1 "$PYTHON" -m unittest tests.test_workflows -v)

section "12/12 README link checks"
(cd "$PACKAGE_DIR" && PYTHONDONTWRITEBYTECODE=1 "$PYTHON" -m unittest tests.test_readme_links -v)

printf '\nPre-use check passed: setup self-test, benchmark tests, comment tests, conversion tests, open pull request tests, publish conversion tests, setup script tests, run-demo script tests, verify-demo script tests, prepare-demo-repo script tests, workflow checks and README link checks.\n'

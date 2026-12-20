#!/usr/bin/env bash
# Automated tests for run-demo.sh. They use a small stub package in a temporary folder.
set -euo pipefail

PACKAGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_DEMO="$PACKAGE_DIR/run-demo.sh"

if ! command -v git >/dev/null 2>&1; then
  echo "test_run_demo.sh: git is not installed." >&2
  exit 1
fi

TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/slow-code-run-demo-test.XXXXXX")"
OUT="$TMP_ROOT/output.log"

cleanup() {
  if [ -n "${TMP_ROOT:-}" ] && [ -d "$TMP_ROOT" ]; then
    rm -rf "$TMP_ROOT"
  fi
}
trap cleanup EXIT HUP INT TERM

fail() {
  printf 'test_run_demo.sh: %s\n' "$*" >&2
  if [ -f "$OUT" ]; then
    printf '\n--- run-demo.sh output ---\n' >&2
    sed -n '1,160p' "$OUT" >&2
  fi
  exit 1
}

PKG="$TMP_ROOT/package"
mkdir -p "$PKG/demo/tests"
cp "$RUN_DEMO" "$PKG/run-demo.sh"
printf '# Demo\n' > "$PKG/demo/README.md"

cat > "$PKG/demo/tests/run_tests.sh" <<'SH'
#!/bin/sh
if [ "${RUN_DEMO_TEST_FAIL:-}" = "tests" ]; then
  echo "stub sample test failed" >&2
  exit 1
fi
echo "demo tests passed: C, C++, Objective-C and Objective-C++"
SH

cat > "$PKG/setup.sh" <<'SH'
#!/bin/sh
set -eu
repo=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --repo) repo="${2:-}"; shift 2 ;;
    *) shift ;;
  esac
done
[ -n "$repo" ] || { echo "setup stub: --repo is required" >&2; exit 1; }
pkg_dir="$(CDPATH= cd -- "$(dirname "$0")" && pwd)"
mkdir -p "$repo/.agent/scripts"
cp "$pkg_dir/mini-bench.py" "$repo/.agent/scripts/bench.py"
echo "Setup stub completed."
exit 0
SH

cat > "$PKG/mini-bench.py" <<'SH'
#!/bin/sh
set -eu
command="${1:-}"
repo="."
prev=""
for arg in "$@"; do
  if [ "$prev" = "--repo-root" ]; then repo="$arg"; fi
  prev="$arg"
done
case "$command" in
  doctor)
    echo "Doctor passed."
    ;;
  run)
    mkdir -p "$repo/.agent/state"
    printf '# Slow-code hotspots\n\nslow_c\nslow_cpp\nslow_objc\nslow_objcpp\n' > "$repo/.agent/state/HOTSPOTS.md"
    echo "Tracker run done."
    ;;
  list)
    echo "slow_c slow_cpp slow_objc slow_objcpp"
    ;;
  gate)
    if [ "${RUN_DEMO_TEST_FAIL:-}" = "gate" ]; then
      echo "stub regression gate failed" >&2
      exit 1
    fi
    echo "regression gate is off (tracking-only mode)."
    ;;
  *)
    echo "unexpected bench.py command: $command" >&2
    exit 1
    ;;
esac
SH

mkdir -p "$PKG/.agent/ci"
cat > "$PKG/.agent/ci/comment-pr.mjs" <<'JS'
if (process.env.RUN_DEMO_TEST_PREVIEW_EXIT === '1') {
  console.error('stub compact preview failed')
  process.exit(1)
}
if (process.env.RUN_DEMO_TEST_BAD_PREVIEW === '1') {
  console.log(`STUB_BAD_PREVIEW ${process.argv.slice(2).join(' ')}`)
  console.log('## Slow-code hotspots\n\n_No slowest-code table was produced for this run._')
  process.exit(0)
}
console.log(`STUB_COMPACT_COMMENT ${process.argv.slice(2).join(' ')} ## Slow-code hotspots (compact)`)
JS

chmod +x "$PKG/setup.sh" "$PKG/demo/tests/run_tests.sh" "$PKG/run-demo.sh"

STEP_HEADINGS=(
  "1/7 Copy the demo into a temporary git repository"
  "2/7 Run setup"
  "3/7 Run tool check"
  "4/7 Run sample tests"
  "5/7 Run tracker"
  "6/7 Check report"
  "7/7 Run regression gate"
)

check_headings() {
  local count="$1"
  local index=0
  for heading in "${STEP_HEADINGS[@]}"; do
    index=$((index + 1))
    if [ "$index" -gt "$count" ]; then
      break
    fi
    if ! grep -Fq "$heading" "$OUT"; then
      fail "missing step heading: $heading"
    fi
  done
}

check_temp_removed() {
  local run_tmp="$1"
  local label="$2"
  if [ -n "$(find "$run_tmp" -mindepth 1 -maxdepth 1 -print -quit)" ]; then
    fail "$label: temporary repository was not removed"
  fi
}

run_case() {
  local fail_step="$1"
  local run_tmp="$2"
  shift 2
  mkdir -p "$run_tmp"
  set +e
  env RUN_DEMO_TEST_FAIL="$fail_step" TMPDIR="$run_tmp" PYTHON=sh \
    bash "$PKG/run-demo.sh" "$@" >"$OUT" 2>&1
  LAST_STATUS=$?
  set -e
}

printf 'run-demo.sh tests (temporary folder: %s)\n' "$TMP_ROOT"

# Success: all seven steps run, the final pass line appears, and the temporary repository is removed.
run_case "" "$TMP_ROOT/success-tmp"
if [ "$LAST_STATUS" -ne 0 ]; then
  fail "success case exited with code $LAST_STATUS"
fi
check_headings 7
for expected in \
  "demo tests passed: C, C++, Objective-C and Objective-C++" \
  "Tracker run done." \
  "Report contains slow_c, slow_cpp, slow_objc and slow_objcpp." \
  "Regression gate passed in tracking-only mode." \
  "Demo check passed: setup, tool check, sample tests, tracker, report and gate."; do
  if ! grep -Fq "$expected" "$OUT"; then
    fail "success case is missing output: $expected"
  fi
done
check_temp_removed "$TMP_ROOT/success-tmp" "success case"
echo "  [ok]   success runs all seven steps and removes the temporary repository"

# Failure in the last step: all steps are reached, the error is reported, and the temporary repository is removed.
run_case "gate" "$TMP_ROOT/gate-fail-tmp"
if [ "$LAST_STATUS" -eq 0 ]; then
  fail "gate failure case should exit with a non-zero code"
fi
check_headings 7
if ! grep -Fq "regression gate exited with code 1" "$OUT"; then
  fail "gate failure case did not report the gate exit code"
fi
if grep -Fq "Demo check passed" "$OUT"; then
  fail "gate failure case printed the final pass line"
fi
check_temp_removed "$TMP_ROOT/gate-fail-tmp" "gate failure case"
echo "  [ok]   gate failure runs all steps, reports the error and removes the temporary repository"

# Failure in the sample tests: earlier steps run, later steps do not, and the temporary repository is removed.
run_case "tests" "$TMP_ROOT/tests-fail-tmp"
if [ "$LAST_STATUS" -eq 0 ]; then
  fail "sample test failure case should exit with a non-zero code"
fi
check_headings 4
if grep -Fq "5/7 Run tracker" "$OUT"; then
  fail "sample test failure case should stop before the tracker step"
fi
if ! grep -Fq "stub sample test failed" "$OUT"; then
  fail "sample test failure case did not show the sample test error"
fi
check_temp_removed "$TMP_ROOT/tests-fail-tmp" "sample test failure case"
echo "  [ok]   sample test failure stops early and removes the temporary repository"

# Preview mode: the demo still runs, then the compact comment is printed without a token or server.
run_case "" "$TMP_ROOT/preview-tmp" --preview-comment --top 2
if [ "$LAST_STATUS" -ne 0 ]; then
  fail "preview case exited with code $LAST_STATUS"
fi
check_headings 7
for expected in \
  "Preview compact PR comment" \
  "STUB_COMPACT_COMMENT --preview --mode compact --top 2 --report" \
  "--config "; do
  if ! grep -Fq -- "$expected" "$OUT"; then
    fail "preview case is missing output: $expected"
  fi
done
if ! grep -Fq "Demo check passed" "$OUT"; then
  fail "preview case did not print the final pass line"
fi
check_temp_removed "$TMP_ROOT/preview-tmp" "preview case"
echo "  [ok]   preview prints the compact comment from the demo report and removes the temporary repository"

# A preview without a compact table fails clearly and removes the temporary repository.
mkdir -p "$TMP_ROOT/bad-preview-tmp"
set +e
env RUN_DEMO_TEST_FAIL="" RUN_DEMO_TEST_BAD_PREVIEW=1 TMPDIR="$TMP_ROOT/bad-preview-tmp" PYTHON=sh \
  bash "$PKG/run-demo.sh" --preview-comment >"$OUT" 2>&1
LAST_STATUS=$?
set -e
if [ "$LAST_STATUS" -eq 0 ]; then
  fail "bad preview case should exit with a non-zero code"
fi
if ! grep -Fq "STUB_BAD_PREVIEW --preview --mode compact --top 10 --report" "$OUT"; then
  fail "bad preview case did not use the default --top 10"
fi
if ! grep -Fq "compact comment preview has no usable hotspot table" "$OUT"; then
  fail "bad preview case did not report the missing compact table"
fi
if grep -Fq "Demo check passed" "$OUT"; then
  fail "bad preview case printed the final pass line"
fi
check_temp_removed "$TMP_ROOT/bad-preview-tmp" "bad preview case"
echo "  [ok]   a malformed preview fails clearly and removes the temporary repository"

# A failing comment helper fails clearly and removes the temporary repository.
mkdir -p "$TMP_ROOT/fail-preview-tmp"
set +e
env RUN_DEMO_TEST_FAIL="" RUN_DEMO_TEST_PREVIEW_EXIT=1 TMPDIR="$TMP_ROOT/fail-preview-tmp" PYTHON=sh \
  bash "$PKG/run-demo.sh" --preview-comment >"$OUT" 2>&1
LAST_STATUS=$?
set -e
if [ "$LAST_STATUS" -eq 0 ]; then
  fail "failing preview case should exit with a non-zero code"
fi
if ! grep -Fq "stub compact preview failed" "$OUT"; then
  fail "failing preview case did not show the helper error"
fi
if ! grep -Fq "compact comment preview failed with code 1" "$OUT"; then
  fail "failing preview case did not report the helper exit code"
fi
if grep -Fq "Demo check passed" "$OUT"; then
  fail "failing preview case printed the final pass line"
fi
check_temp_removed "$TMP_ROOT/fail-preview-tmp" "failing preview case"
echo "  [ok]   a failing preview helper fails clearly and removes the temporary repository"

# Invalid --top value fails before any work.
mkdir -p "$TMP_ROOT/bad-top-tmp"
set +e
env TMPDIR="$TMP_ROOT/bad-top-tmp" PYTHON=sh bash "$PKG/run-demo.sh" --preview-comment --top 0 >"$OUT" 2>&1
LAST_STATUS=$?
set -e
if [ "$LAST_STATUS" -ne 2 ] || ! grep -Fq -- "--top must be a positive integer" "$OUT"; then
  fail "invalid --top value was not rejected with exit code 2"
fi
check_temp_removed "$TMP_ROOT/bad-top-tmp" "invalid --top case"
echo "  [ok]   invalid --top value is rejected before any work"

printf '\nrun-demo.sh tests passed: 7 cases.\n'

#!/usr/bin/env bash
# Automated tests for verify-demo.sh. They use a small stub package in a temporary folder.
set -euo pipefail

PACKAGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERIFY_DEMO="$PACKAGE_DIR/verify-demo.sh"
PYTHON_BIN="${PYTHON:-python3}"
TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/slow-code-verify-demo-test.XXXXXX")"
OUT="$TMP_ROOT/output.log"
LAST_STATUS=0
LAST_TMP=""

cleanup() {
  if [ -n "${TMP_ROOT:-}" ] && [ -d "$TMP_ROOT" ]; then
    rm -rf "$TMP_ROOT"
  fi
}
trap cleanup EXIT HUP INT TERM

fail() {
  printf 'test_verify_demo.sh: %s\n' "$*" >&2
  if [ -f "$OUT" ]; then
    printf '\n--- verify-demo.sh output (last 160 lines) ---\n' >&2
    tail -n 160 "$OUT" >&2
  fi
  exit 1
}

if ! command -v git >/dev/null 2>&1; then
  echo "test_verify_demo.sh: git is not installed." >&2
  exit 1
fi

PKG="$TMP_ROOT/package"
mkdir -p "$PKG/demo/bench" "$PKG/demo/tests" "$PKG/tests"
cp "$VERIFY_DEMO" "$PKG/verify-demo.sh"

printf '# Demo\n' > "$PKG/demo/README.md"
cat > "$PKG/demo/bench/bench_c.c" <<'C'
#include <stdint.h>
int main(void) {
    uint32_t n = 500000000u;
    return (int)(n == 0u);
}
C
cat > "$PKG/demo/tests/run_tests.sh" <<'SH'
#!/bin/sh
echo "demo tests passed: C, C++, Objective-C and Objective-C++"
SH

cat > "$PKG/tests/test_demo_e2e.sh" <<'SH'
#!/bin/sh
if [ "${VERIFY_TEST_E2E_FAIL:-0}" = "1" ]; then
  echo "stub demo e2e failed" >&2
  exit 1
fi
echo "demo e2e stub passed"
SH

cat > "$PKG/pre-use-check.sh" <<'SH'
#!/bin/sh
if [ "${VERIFY_TEST_PACKAGE_TEST_FAIL:-0}" = "1" ]; then
  echo "stub package tests failed" >&2
  exit 1
fi
echo "Pre-use check passed."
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
mkdir -p "$repo/.agent/scripts" "$repo/.agent/state"
cp "$pkg_dir/stub-bench.py" "$repo/.agent/scripts/bench.py"
printf '{"regression_gate": false, "targets": []}\n' > "$repo/.agent/config.json"
printf '{"schema_version": 1, "updated_at": null, "last_run": null, "hotspots": []}\n' > "$repo/.agent/state/hotspots.json"
printf '# Slow-code hotspots\n' > "$repo/.agent/state/HOTSPOTS.md"
SH

cat > "$PKG/stub-bench.py" <<'PY'
import json
import os
import sys
from pathlib import Path

argv = sys.argv[1:]
cmd = argv[0] if argv else ""


def value(name):
    if name in argv:
        return argv[argv.index(name) + 1]
    return None


root = Path(value("--repo-root") or ".").resolve()
cfg_path = root / ".agent/config.json"
state_path = root / ".agent/state/hotspots.json"
report_path = root / ".agent/state/HOTSPOTS.md"
cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
mode = os.environ.get("VERIFY_TEST_BENCH_MODE", "normal")


def write_state(state):
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def write_report(failed):
    text = "# Slow-code hotspots\n\nslow_c\nslow_cpp\nslow_objc\nslow_objcpp\n\n## Regression gate\n\n"
    text += "**FAILED**\n" if failed else "**PASSED**\n"
    if failed:
        text += "\nslow_c regressed.\n"
    report_path.write_text(text, encoding="utf-8")


if cmd == "doctor":
    print("Doctor passed.")
    sys.exit(0)

if cmd == "list":
    print("slow_c slow_cpp slow_objc slow_objcpp")
    sys.exit(0)

if cmd == "run":
    text = (root / "bench/bench_c.c").read_text(encoding="utf-8")
    regressed = "1500000000u" in text
    state = json.loads(state_path.read_text(encoding="utf-8"))
    gate = {"enabled": bool(cfg.get("regression_gate")), "failed": False, "regressions": []}
    if regressed:
        gate["failed"] = bool(cfg.get("regression_gate"))
        gate["regressions"] = [{
            "id": "abc123def456",
            "target": "bench",
            "function": "slow_c",
            "file": "bench/bench_c.c",
            "line": 1,
            "status": "open",
            "previous_seconds": 0.1,
            "current_seconds": 0.5,
            "change_percent": 400.0,
        }]
    run_id = "run-slow" if regressed else "run-fast"
    state["hotspots"] = [{
        "id": "abc123def456",
        "target": "bench",
        "function": "slow_c",
        "file": "bench/bench_c.c",
        "line": 1,
        "self_seconds": 0.5 if regressed else 0.1,
        "percent": 100.0,
        "status": "open",
        "last_run_id": run_id,
        "last_rank": 1,
    }]
    state["last_run"] = {
        "id": run_id,
        "status": "ok",
        "regression_gate": gate,
        "regressions": gate["regressions"],
    }
    write_state(state)
    write_report(gate["failed"])
    print(report_path.read_text(encoding="utf-8"), end="")
    sys.exit(0)

if cmd == "gate":
    state = json.loads(state_path.read_text(encoding="utf-8"))
    last = state.get("last_run") or {}
    current = last.get("regression_gate") or {}
    regressions = current.get("regressions") or []
    if not cfg.get("regression_gate"):
        last["regression_gate"] = {"enabled": False, "failed": False, "regressions": []}
        last["regressions"] = []
        state["last_run"] = last
        write_state(state)
        print("bench.py gate: regression gate is off (tracking-only mode).")
        sys.exit(0)
    if mode == "ignore-regression":
        last["regression_gate"] = {"enabled": True, "failed": False, "regressions": []}
        last["regressions"] = []
        state["last_run"] = last
        write_state(state)
        print("bench.py gate: passed. No tracked hotspot regressed.")
        sys.exit(0)
    if mode == "fail-without-state" and regressions:
        last["regression_gate"] = {"enabled": True, "failed": False, "regressions": []}
        last["regressions"] = []
        state["last_run"] = last
        write_state(state)
        print("bench.py gate: FAILED. slow_c regressed.", file=sys.stderr)
        sys.exit(1)
    regressed = bool(regressions)
    gate = {"enabled": True, "failed": regressed, "regressions": regressions if regressed else []}
    last["regression_gate"] = gate
    last["regressions"] = gate["regressions"]
    state["last_run"] = last
    write_state(state)
    if regressed:
        if mode == "fail-without-name":
            print("bench.py gate: FAILED. one hotspot regressed.", file=sys.stderr)
        else:
            print("bench.py gate: FAILED. slow_c regressed.", file=sys.stderr)
        sys.exit(1)
    print("bench.py gate: passed. No tracked hotspot regressed.")
    sys.exit(0)
PY

run_verify() {
  local label="$1"
  shift
  local demo_args=()
  if [ "${1:-}" = "--keep" ]; then
    demo_args+=(--keep)
    shift
  fi
  LAST_TMP="$TMP_ROOT/$label-tmp"
  mkdir -p "$LAST_TMP"
  set +e
  env TMPDIR="$LAST_TMP" PYTHON="$PYTHON_BIN" "$@" bash "$PKG/verify-demo.sh" ${demo_args[@]+"${demo_args[@]}"} >"$OUT" 2>&1
  LAST_STATUS=$?
  set -e
}

kept_repo() {
  local repo
  repo="$(sed -n 's/^Temporary repository kept at: //p' "$OUT" | tail -1)"
  if [ -z "$repo" ] || [ ! -d "$repo" ]; then
    fail "verify-demo.sh did not keep the temporary repository for inspection"
  fi
  printf '%s' "$repo"
}

kept_snapshot() {
  local snapshot
  snapshot="$(sed -n 's/^Failed gate report snapshot: //p' "$OUT" | tail -1)"
  if [ -z "$snapshot" ] || [ ! -f "$snapshot" ]; then
    fail "verify-demo.sh did not keep the failed gate report snapshot"
  fi
  printf '%s' "$snapshot"
}

check_baseline_restored() {
  local repo="$1"
  grep -Fq '"regression_gate": false' "$repo/.agent/config.json" \
    || fail "baseline restore did not restore config.json"
  grep -Fq '500000000u' "$repo/bench/bench_c.c" \
    || fail "baseline restore did not restore the workload"
  if grep -Fq '1500000000u' "$repo/bench/bench_c.c"; then
    fail "baseline restore left the larger workload in bench_c.c"
  fi
  grep -Fq 'run-fast' "$repo/.agent/state/hotspots.json" \
    || fail "baseline restore did not restore hotspots.json"
  if grep -Fq 'run-slow' "$repo/.agent/state/hotspots.json"; then
    fail "baseline restore left the regression run in hotspots.json"
  fi
  if grep -Fq '**FAILED**' "$repo/.agent/state/HOTSPOTS.md"; then
    fail "baseline restore left a failed gate report"
  fi
  grep -Fq '**PASSED**' "$repo/.agent/state/HOTSPOTS.md" \
    || fail "baseline restore did not restore HOTSPOTS.md"
  if ! git -C "$repo" diff --quiet -- bench/bench_c.c; then
    fail "bench_c.c does not match the baseline git commit"
  fi
}

printf 'verify-demo.sh tests (temporary folder: %s)\n' "$TMP_ROOT"

# Success: all checks run, the final pass line appears, and the temporary folder is removed.
run_verify success
if [ "$LAST_STATUS" -ne 0 ]; then
  fail "success case exited with code $LAST_STATUS"
fi
for expected in \
  "Doctor passed." \
  "Regression gate passed in enabled mode on the clean baseline." \
  "Regression gate failed as expected and the report shows slow_c." \
  "Baseline restored:" \
  "demo tests passed: C, C++, Objective-C and Objective-C++" \
  "Pre-use check passed." \
  "demo e2e stub passed" \
  "All package checks passed with the demo project."; do
  if ! grep -Fq -- "$expected" "$OUT"; then
    fail "success case is missing output: $expected"
  fi
done
if [ -n "$(find "$LAST_TMP" -mindepth 1 -print -quit)" ]; then
  fail "success case did not remove the temporary folder"
fi
echo "  [ok]   success runs all checks and removes the temporary folder"

# --keep: a passing run keeps the repository and the failed gate report snapshot.
run_verify keep --keep
if [ "$LAST_STATUS" -ne 0 ]; then
  fail "--keep success case exited with code $LAST_STATUS"
fi
if ! grep -Fq "checks passed; keeping temporary files because --keep was used." "$OUT"; then
  fail "--keep success case did not explain why it kept the temporary files"
fi
if ! grep -Fq "All package checks passed with the demo project." "$OUT"; then
  fail "--keep success case did not print the final pass line"
fi
keep_repo="$(kept_repo)"
check_baseline_restored "$keep_repo"
keep_snapshot="$(kept_snapshot)"
if ! grep -Fq '**FAILED**' "$keep_snapshot"; then
  fail "--keep failed gate report snapshot does not show the failed gate"
fi
if [ -z "$(find "$LAST_TMP" -mindepth 1 -print -quit)" ]; then
  fail "--keep success case removed the temporary folder"
fi
echo "  [ok]   --keep keeps the temporary repository and failed gate report snapshot after a pass"

# Gate failure detection: a gate that ignores the regression fails the check.
run_verify gate-ignored VERIFY_TEST_BENCH_MODE=ignore-regression
if [ "$LAST_STATUS" -eq 0 ]; then
  fail "ignored gate regression should fail verify-demo.sh"
fi
if ! grep -Fq "regression gate should exit 1, got 0" "$OUT"; then
  fail "ignored gate regression did not report the gate exit code"
fi
if grep -Fq "All package checks passed" "$OUT"; then
  fail "ignored gate regression printed the final pass line"
fi
ignored_repo="$(kept_repo)"
check_baseline_restored "$ignored_repo"
ignored_snapshot="$(kept_snapshot)"
if ! grep -Fq '**FAILED**' "$ignored_snapshot"; then
  fail "failed run snapshot does not show the failed gate"
fi
if [ -z "$(find "$LAST_TMP" -mindepth 1 -print -quit)" ]; then
  fail "failed run removed the temporary folder instead of keeping it"
fi
echo "  [ok]   gate regression detection fails, keeps the temporary repository and restores the baseline"

# Gate failure detection: a failed gate without the hotspot name fails the check.
run_verify gate-output VERIFY_TEST_BENCH_MODE=fail-without-name
if [ "$LAST_STATUS" -eq 0 ]; then
  fail "gate output missing slow_c should fail verify-demo.sh"
fi
if ! grep -Fq "gate output does not report the slow_c failure" "$OUT"; then
  fail "gate output check did not report the missing slow_c detail"
fi
output_repo="$(kept_repo)"
check_baseline_restored "$output_repo"
echo "  [ok]   gate failure output check fails and restores the baseline"

# Gate failure state check: a gate that exits 1 without marking the registry fails the check.
run_verify gate-state VERIFY_TEST_BENCH_MODE=fail-without-state
if [ "$LAST_STATUS" -eq 0 ]; then
  fail "gate failure without the failed state should fail verify-demo.sh"
fi
if ! grep -Fq "regression gate is not marked as failed in the registry" "$OUT"; then
  fail "gate failure state check did not report the missing failed state"
fi
if grep -Fq "All package checks passed" "$OUT"; then
  fail "gate failure state check printed the final pass line"
fi
state_repo="$(kept_repo)"
check_baseline_restored "$state_repo"
if [ -z "$(find "$LAST_TMP" -mindepth 1 -print -quit)" ]; then
  fail "gate failure state check removed the temporary folder instead of keeping it"
fi
echo "  [ok]   gate failure state check fails, keeps the temporary repository and restores the baseline"

# Cleanup on failure: a later package test failure keeps the repository and restores the baseline.
run_verify package-fail VERIFY_TEST_PACKAGE_TEST_FAIL=1
if [ "$LAST_STATUS" -eq 0 ]; then
  fail "package test failure should fail verify-demo.sh"
fi
if ! grep -Fq "stub package tests failed" "$OUT"; then
  fail "package test failure did not show the failing output"
fi
if grep -Fq "All package checks passed" "$OUT"; then
  fail "package test failure printed the final pass line"
fi
package_repo="$(kept_repo)"
check_baseline_restored "$package_repo"
if [ -z "$(find "$LAST_TMP" -mindepth 1 -print -quit)" ]; then
  fail "package test failure removed the temporary folder instead of keeping it"
fi
echo "  [ok]   failure keeps the temporary repository and restores the baseline"

# Pre-use-check failure: verify-demo.sh exits with a clear error.
run_verify pre-use-fail VERIFY_TEST_PACKAGE_TEST_FAIL=1
if [ "$LAST_STATUS" -eq 0 ]; then
  fail "pre-use-check failure should fail verify-demo.sh"
fi
if ! grep -Fq "verify-demo.sh: pre-use-check.sh failed." "$OUT"; then
  fail "pre-use-check failure did not print a clear error"
fi
if grep -Fq "All package checks passed" "$OUT"; then
  fail "pre-use-check failure printed the final pass line"
fi
echo "  [ok]   pre-use-check failure exits with a clear error"

printf '\nverify-demo.sh tests passed: 7 cases.\n'

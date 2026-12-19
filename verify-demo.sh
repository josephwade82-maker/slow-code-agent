#!/usr/bin/env bash
# Verify this package locally by installing it into a temporary demo repository.
set -euo pipefail

PACKAGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEMO_DIR="$PACKAGE_DIR/demo"
SETUP="$PACKAGE_DIR/setup.sh"
PYTHON="${PYTHON:-python3}"
KEEP=0
# Keep Node test runs from leaving a compile cache in the caller's temp folder.
export NODE_DISABLE_COMPILE_CACHE=1

usage() {
  echo "Usage: ./verify-demo.sh [--keep]"
  echo "Copies demo/ into a temporary git repository and runs setup, doctor, tracker,"
  echo "report, both regression gate modes, demo tests and package tests."
  echo "The gate check verifies an enabled-gate pass, a controlled failure, and"
  echo "tracking-only mode after it restores the baseline."
  echo "The temporary repository is removed only when all checks pass."
  echo "Failed runs keep it for inspection. Use --keep to keep it after a passing run too."
}

for arg in "$@"; do
  case "$arg" in
    --keep)
      KEEP=1
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "verify-demo.sh: unknown option: $arg" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [ ! -d "$DEMO_DIR" ]; then
  echo "verify-demo.sh: demo folder not found: $DEMO_DIR" >&2
  exit 1
fi
if [ ! -f "$SETUP" ]; then
  echo "verify-demo.sh: setup.sh not found: $SETUP" >&2
  exit 1
fi
if ! command -v git >/dev/null 2>&1; then
  echo "verify-demo.sh: git is not installed." >&2
  exit 1
fi
if ! git --version >/dev/null 2>&1; then
  echo "verify-demo.sh: git cannot run." >&2
  exit 1
fi
if ! command -v "$PYTHON" >/dev/null 2>&1; then
  echo "verify-demo.sh: $PYTHON is not installed." >&2
  exit 1
fi
if ! "$PYTHON" --version >/dev/null 2>&1; then
  echo "verify-demo.sh: $PYTHON cannot run." >&2
  exit 1
fi

if ! TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/slow-code-verify.XXXXXX")"; then
  echo "verify-demo.sh: cannot create a temporary folder in ${TMPDIR:-/tmp}." >&2
  exit 1
fi
REPO="$TMP_ROOT/repo"
BASELINE_DIR="$TMP_ROOT/baseline"
BASELINE_ACTIVE=0

save_failed_snapshot() {
  if [ -d "$REPO/.agent/state" ]; then
    mkdir -p "$TMP_ROOT/failed"
    if [ -f "$REPO/.agent/state/hotspots.json" ]; then
      cp "$REPO/.agent/state/hotspots.json" "$TMP_ROOT/failed/hotspots.json"
    fi
    if [ -f "$REPO/.agent/state/HOTSPOTS.md" ]; then
      cp "$REPO/.agent/state/HOTSPOTS.md" "$TMP_ROOT/failed/HOTSPOTS.md"
    fi
  fi
}

restore_baseline() {
  if [ "$BASELINE_ACTIVE" -eq 1 ] && [ -d "$BASELINE_DIR" ] && [ -d "$REPO" ]; then
    save_failed_snapshot || true
    local restore_failed=0
    cp "$BASELINE_DIR/config.json" "$REPO/.agent/config.json" || restore_failed=1
    cp "$BASELINE_DIR/bench_c.c" "$REPO/bench/bench_c.c" || restore_failed=1
    cp "$BASELINE_DIR/hotspots.json" "$REPO/.agent/state/hotspots.json" || restore_failed=1
    cp "$BASELINE_DIR/HOTSPOTS.md" "$REPO/.agent/state/HOTSPOTS.md" || restore_failed=1
    BASELINE_ACTIVE=0
    if [ "$restore_failed" -ne 0 ]; then
      echo "verify-demo.sh: warning: could not restore every baseline file." >&2
    fi
  fi
}

cleanup() {
  local status=$?
  set +e
  restore_baseline
  if [ "$KEEP" -eq 1 ] || [ "$status" -ne 0 ]; then
    if [ "$status" -ne 0 ]; then
      printf '\nverify-demo.sh: failed with exit code %s. Review the error above.\n' "$status" >&2
    elif [ "$KEEP" -eq 1 ]; then
      printf '\nverify-demo.sh: checks passed; keeping temporary files because --keep was used.\n' >&2
    fi
    if [ -d "$REPO" ]; then
      printf 'Temporary repository kept at: %s\n' "$REPO" >&2
    fi
    if [ -f "$TMP_ROOT/failed/HOTSPOTS.md" ]; then
      printf 'Failed gate report snapshot: %s\n' "$TMP_ROOT/failed/HOTSPOTS.md" >&2
    fi
    return 0
  fi
  if ! rm -rf "$TMP_ROOT"; then
    printf 'verify-demo.sh: warning: could not remove temporary folder: %s\n' "$TMP_ROOT" >&2
  fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

step() {
  printf '\n== %s ==\n' "$1"
}

step "1/7 Copy the demo into a temporary git repository"
cp -R "$DEMO_DIR" "$REPO"
git -C "$REPO" init --quiet --initial-branch=main
git -C "$REPO" config user.name "Slow-code demo"
git -C "$REPO" config user.email "slow-code-demo@example.invalid"
git -C "$REPO" add .
git -C "$REPO" commit --quiet -m "Add demo benchmark"
echo "Temporary repository: $REPO"

step "2/7 Run setup"
bash "$SETUP" --repo "$REPO"

step "3/7 Run doctor"
(cd "$REPO" && "$PYTHON" .agent/scripts/bench.py doctor --repo-root . --config .agent/config.json)

step "4/7 Run tracker"
(cd "$REPO" && "$PYTHON" .agent/scripts/bench.py run --repo-root .)

step "5/7 Check report"
REPORT="$REPO/.agent/state/HOTSPOTS.md"
if [ ! -f "$REPORT" ]; then
  echo "verify-demo.sh: report file was not created: $REPORT" >&2
  exit 1
fi
for fn in slow_c slow_cpp slow_objc; do
  if ! grep -Fq "$fn" "$REPORT"; then
    echo "verify-demo.sh: report does not contain expected function: $fn" >&2
    exit 1
  fi
done
(cd "$REPO" && "$PYTHON" .agent/scripts/bench.py list --repo-root .)

step "6/7 Check both regression gate modes and restore the baseline"
mkdir -p "$BASELINE_DIR"
cp "$REPO/.agent/config.json" "$BASELINE_DIR/config.json"
cp "$REPO/bench/bench_c.c" "$BASELINE_DIR/bench_c.c"
cp "$REPO/.agent/state/hotspots.json" "$BASELINE_DIR/hotspots.json"
cp "$REPO/.agent/state/HOTSPOTS.md" "$BASELINE_DIR/HOTSPOTS.md"
BASELINE_ACTIVE=1

# Turn the gate on and check that the clean baseline passes in enabled mode.
"$PYTHON" - "$REPO/.agent/config.json" <<'PY'
import json
import sys

path = sys.argv[1]
with open(path, encoding="utf-8") as handle:
    cfg = json.load(handle)
cfg["regression_gate"] = True
with open(path, "w", encoding="utf-8") as handle:
    json.dump(cfg, handle, indent=2)
    handle.write("\n")
PY

set +e
enabled_gate_output="$(cd "$REPO" && "$PYTHON" .agent/scripts/bench.py gate --repo-root . 2>&1)"
enabled_gate_status=$?
set -e
printf '%s\n' "$enabled_gate_output"
if [ "$enabled_gate_status" -ne 0 ]; then
  echo "verify-demo.sh: enabled regression gate should exit 0 on the baseline, got $enabled_gate_status" >&2
  exit 1
fi
case "$enabled_gate_output" in
  *"bench.py gate: passed."*"No tracked hotspot regressed"*) ;;
  *)
    echo "verify-demo.sh: enabled regression gate did not report a clean pass" >&2
    exit 1
    ;;
esac
"$PYTHON" - "$REPO/.agent/state/hotspots.json" "$REPORT" <<'PY'
import json
import sys
from pathlib import Path

state = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
report = Path(sys.argv[2]).read_text(encoding="utf-8")
gate = (state.get("last_run") or {}).get("regression_gate") or {}
if not gate.get("enabled") or gate.get("failed") or gate.get("regressions"):
    raise SystemExit("clean baseline is not recorded as an enabled gate pass")
for expected in ("## Regression gate", "**PASSED**"):
    if expected not in report:
        raise SystemExit(f"passing regression report is missing: {expected}")
PY
echo "Regression gate passed in enabled mode on the clean baseline."

# Make slow_c do three times the work to create a controlled regression.
"$PYTHON" - "$REPO/bench/bench_c.c" <<'PY'
import sys
from pathlib import Path

path = Path(sys.argv[1])
text = path.read_text(encoding="utf-8")
old = "uint32_t n = 500000000u;"
new = "uint32_t n = 1500000000u;"
if old not in text:
    raise SystemExit(f"expected loop count not found in {path}")
path.write_text(text.replace(old, new, 1), encoding="utf-8")
PY

echo "Created a regression: slow_c loop count 500000000u -> 1500000000u"
(cd "$REPO" && "$PYTHON" .agent/scripts/bench.py run --repo-root . >/dev/null)

set +e
gate_output="$(cd "$REPO" && "$PYTHON" .agent/scripts/bench.py gate --repo-root . 2>&1)"
gate_status=$?
set -e
printf '%s\n' "$gate_output"
if [ "$gate_status" -ne 1 ]; then
  echo "verify-demo.sh: regression gate should exit 1, got $gate_status" >&2
  exit 1
fi
case "$gate_output" in
  *"bench.py gate: FAILED."*"slow_c"*) ;;
  *)
    echo "verify-demo.sh: gate output does not report the slow_c failure" >&2
    exit 1
    ;;
esac

"$PYTHON" - "$REPO/.agent/state/hotspots.json" "$REPORT" <<'PY'
import json
import sys
from pathlib import Path

state = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
report = Path(sys.argv[2]).read_text(encoding="utf-8")
gate = (state.get("last_run") or {}).get("regression_gate") or {}
if not gate.get("enabled") or not gate.get("failed"):
    raise SystemExit("regression gate is not marked as failed in the registry")
regressions = [r for r in gate.get("regressions") or [] if r.get("function") == "slow_c"]
if not regressions:
    raise SystemExit("slow_c is not listed in the gate regressions")
change = float(regressions[0].get("change_percent") or 0.0)
if change < 20.0:
    raise SystemExit(f"slow_c change is only {change:.1f}%, below the 20% threshold")
for expected in ("## Regression gate", "**FAILED**", "slow_c"):
    if expected not in report:
        raise SystemExit(f"regression report is missing: {expected}")
PY

echo "Regression gate failed as expected and the report shows slow_c."
restore_baseline

if ! cmp -s "$BASELINE_DIR/config.json" "$REPO/.agent/config.json" \
  || ! cmp -s "$BASELINE_DIR/bench_c.c" "$REPO/bench/bench_c.c" \
  || ! cmp -s "$BASELINE_DIR/hotspots.json" "$REPO/.agent/state/hotspots.json" \
  || ! cmp -s "$BASELINE_DIR/HOTSPOTS.md" "$REPO/.agent/state/HOTSPOTS.md"; then
  echo "verify-demo.sh: baseline files were not restored" >&2
  exit 1
fi
if ! git -C "$REPO" diff --quiet -- bench/bench_c.c; then
  echo "verify-demo.sh: bench/bench_c.c was not restored to the baseline commit" >&2
  exit 1
fi
baseline_gate_output="$(cd "$REPO" && "$PYTHON" .agent/scripts/bench.py gate --repo-root .)"
printf '%s\n' "$baseline_gate_output"
case "$baseline_gate_output" in
  *"regression gate is off"*) ;;
  *)
    echo "verify-demo.sh: restored baseline should use tracking-only gate mode" >&2
    exit 1
    ;;
esac
echo "Baseline restored: source, config and tracking state match the initial run."

step "7/7 Run tests"
(cd "$REPO" && sh tests/run_tests.sh)
(cd "$PACKAGE_DIR" && PYTHONDONTWRITEBYTECODE=1 "$PYTHON" -m unittest discover -s tests -p "test_*.py")
(cd "$PACKAGE_DIR" && node --test tests/test_comment_pr.mjs tests/test_convert.mjs)
(cd "$PACKAGE_DIR" && bash tests/test_setup.sh)
(cd "$PACKAGE_DIR" && bash tests/test_run_demo.sh)
(cd "$PACKAGE_DIR" && bash setup.sh --self-test)
(cd "$PACKAGE_DIR" && bash tests/test_demo_e2e.sh)

printf '\nAll package checks passed with the demo project.\n'

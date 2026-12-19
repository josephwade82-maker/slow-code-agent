#!/usr/bin/env bash
# Run the shipped demo project end to end in a temporary repository.
set -euo pipefail

PACKAGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEMO_DIR="$PACKAGE_DIR/demo"
SETUP="$PACKAGE_DIR/setup.sh"
PYTHON="${PYTHON:-python3}"

usage() {
  echo "Usage: ./run-demo.sh"
  echo "Copies demo/ into a temporary git repository and runs setup, tool check,"
  echo "sample tests, tracker, report check and regression gate. It removes the"
  echo "temporary repository when it exits."
}

if [ "$#" -gt 0 ]; then
  case "$1" in
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "run-demo.sh: unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
fi

if [ ! -d "$DEMO_DIR" ]; then
  echo "run-demo.sh: demo folder not found: $DEMO_DIR" >&2
  exit 1
fi
if [ ! -f "$SETUP" ]; then
  echo "run-demo.sh: setup.sh not found: $SETUP" >&2
  exit 1
fi
if ! command -v git >/dev/null 2>&1; then
  echo "run-demo.sh: git is not installed." >&2
  exit 1
fi
if ! command -v "$PYTHON" >/dev/null 2>&1; then
  echo "run-demo.sh: $PYTHON is not installed." >&2
  exit 1
fi

TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/slow-code-demo-run.XXXXXX")"
REPO="$TMP_ROOT/repo"

cleanup() {
  local status=$?
  if [ -n "${TMP_ROOT:-}" ] && [ -d "$TMP_ROOT" ]; then
    rm -rf "$TMP_ROOT"
  fi
  return "$status"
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

step "2/7 Run setup"
bash "$SETUP" --repo "$REPO"

step "3/7 Run tool check"
(cd "$REPO" && "$PYTHON" .agent/scripts/bench.py doctor --repo-root . --config .agent/config.json)

step "4/7 Run sample tests"
(cd "$REPO" && sh tests/run_tests.sh)

step "5/7 Run tracker"
(cd "$REPO" && "$PYTHON" .agent/scripts/bench.py run --repo-root .)

step "6/7 Check report"
REPORT="$REPO/.agent/state/HOTSPOTS.md"
if [ ! -f "$REPORT" ]; then
  echo "run-demo.sh: report file was not created: $REPORT" >&2
  exit 1
fi
for fn in slow_c slow_cpp slow_objc; do
  if ! grep -Fq "$fn" "$REPORT"; then
    echo "run-demo.sh: report does not contain expected function: $fn" >&2
    exit 1
  fi
done
echo "Report contains slow_c, slow_cpp and slow_objc."
(cd "$REPO" && "$PYTHON" .agent/scripts/bench.py list --repo-root .)

step "7/7 Run regression gate"
set +e
gate_output="$(cd "$REPO" && "$PYTHON" .agent/scripts/bench.py gate --repo-root . 2>&1)"
gate_status=$?
set -e
printf '%s\n' "$gate_output"
if [ "$gate_status" -ne 0 ]; then
  echo "run-demo.sh: regression gate exited with code $gate_status" >&2
  exit 1
fi
case "$gate_output" in
  *"regression gate is off"*) ;;
  *)
    echo "run-demo.sh: expected tracking-only gate mode, but got a different result" >&2
    exit 1
    ;;
esac
echo "Regression gate passed in tracking-only mode."

printf '\nDemo check passed: setup, tool check, sample tests, tracker, report and gate.\n'

#!/usr/bin/env bash
# Local end-to-end test: run the demo through setup, tests, tracker, report and gate.
set -euo pipefail

PACKAGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/slow-code-demo-e2e.XXXXXX")"
LOG="$TMP_ROOT/run-demo.log"

cleanup() {
  if [ -n "${TMP_ROOT:-}" ] && [ -d "$TMP_ROOT" ]; then
    rm -rf "$TMP_ROOT"
  fi
}
trap cleanup EXIT HUP INT TERM

fail() {
  printf 'test_demo_e2e.sh: %s\n' "$*" >&2
  if [ -f "$LOG" ]; then
    printf '\n--- run-demo.sh output (last 100 lines) ---\n' >&2
    tail -n 100 "$LOG" >&2
  fi
  exit 1
}

for tool in git python3 node gcc g++ gprof; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    fail "required tool not found: $tool"
  fi
done

SHIM_BIN="$TMP_ROOT/bin"
mkdir -p "$SHIM_BIN"
REAL_GCC="$(command -v gcc)"
REAL_GXX="$(command -v g++)"

# Use simple C/C++ wrappers only when the local compiler lacks Objective-C support.
printf 'int main(void) { return 0; }\n' > "$TMP_ROOT/probe.m"
if ! "$REAL_GCC" -O2 -std=gnu11 "$TMP_ROOT/probe.m" -o "$TMP_ROOT/probe_objc" >/dev/null 2>&1; then
  cat > "$SHIM_BIN/gcc" <<SH
#!/usr/bin/env bash
args=()
for arg in "\$@"; do
  case "\$arg" in
    *.m) args+=("-x" "c" "\$arg") ;;
    *) args+=("\$arg") ;;
  esac
done
exec "$REAL_GCC" "\${args[@]}"
SH
  chmod +x "$SHIM_BIN/gcc"
fi

printf 'int main() { return 0; }\n' > "$TMP_ROOT/probe.mm"
if ! "$REAL_GXX" -O2 "$TMP_ROOT/probe.mm" -o "$TMP_ROOT/probe_objcpp" >/dev/null 2>&1; then
  cat > "$SHIM_BIN/g++" <<SH
#!/usr/bin/env bash
args=()
for arg in "\$@"; do
  case "\$arg" in
    *.mm) args+=("-x" "c++" "\$arg") ;;
    *) args+=("\$arg") ;;
  esac
done
exec "$REAL_GXX" "\${args[@]}"
SH
  chmod +x "$SHIM_BIN/g++"
fi

# setup.sh checks these tools exist, but this demo test does not run conversions.
for tool in npm rustc cargo; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    cat > "$SHIM_BIN/$tool" <<'SH'
#!/bin/sh
if [ "${1:-}" = "--version" ]; then echo "demo-test-shim"; fi
exit 0
SH
    chmod +x "$SHIM_BIN/$tool"
  fi
done

RUN_TMP="$TMP_ROOT/run-tmp"
mkdir -p "$RUN_TMP"

set +e
env -u CODEBUFF_API_KEY -u FREEBUFF_API_KEY \
  PATH="$SHIM_BIN:$PATH" TMPDIR="$RUN_TMP" NODE_DISABLE_COMPILE_CACHE=1 \
  bash "$PACKAGE_DIR/run-demo.sh" >"$LOG" 2>&1
status=$?
set -e

if [ "$status" -ne 0 ]; then
  fail "run-demo.sh exited with code $status"
fi

for expected in \
  "Doctor passed." \
  "demo tests passed: C, C++, Objective-C and Objective-C++" \
  "Report contains slow_c, slow_cpp, slow_objc and slow_objcpp." \
  "Regression gate passed in tracking-only mode." \
  "Demo check passed: setup, tool check, sample tests, tracker, report and gate."; do
  if ! grep -Fq "$expected" "$LOG"; then
    fail "missing expected output: $expected"
  fi
done

if [ -n "$(find "$RUN_TMP" -mindepth 1 -maxdepth 1 -print -quit)" ]; then
  fail "run-demo.sh did not clean up its temporary repository"
fi

printf 'Demo end-to-end test passed: setup, tests, tracker, report and gate (no API key).\n'

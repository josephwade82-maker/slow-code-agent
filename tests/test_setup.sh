#!/usr/bin/env bash
# Automated tests for setup.sh. They use small fake tools in a temporary folder.
set -euo pipefail

PACKAGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SETUP="$PACKAGE_DIR/setup.sh"
REAL_PYTHON="$(command -v python3 || true)"
TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/slow-code-setup-test.XXXXXX")"
OUT="$TMP_ROOT/output.txt"
LAST_RC=0
PASSED=0
FAILED=0

cleanup() {
  if [ -n "${TMP_ROOT:-}" ] && [ -d "$TMP_ROOT" ]; then
    rm -rf "$TMP_ROOT"
  fi
}
trap cleanup EXIT HUP INT TERM

pass() {
  PASSED=$((PASSED + 1))
  printf '  [ok]   %s\n' "$1"
}

fail() {
  FAILED=$((FAILED + 1))
  printf '  [FAIL] %s\n' "$1"
  if [ -s "$OUT" ]; then
    printf '    Output from setup.sh:\n'
    sed -n '1,80p' "$OUT" | sed 's/^/      /'
  fi
}

run_setup() {
  local bin_dir="$1"
  local script="$2"
  shift 2
  set +e
  PATH="$bin_dir:$PATH" CODEBUFF_API_KEY="setup-test-key" \
    bash "$script" "$@" >"$OUT" 2>&1
  LAST_RC=$?
  set -e
  return 0
}

make_target() {
  mkdir -p "$1/.git" "$1/bench"
  printf 'int main(void) { return 0; }\n' > "$1/bench/sample.c"
}

GOOD_BIN="$TMP_ROOT/good-bin"
mkdir -p "$GOOD_BIN"

if [ -n "$REAL_PYTHON" ]; then
  cat > "$GOOD_BIN/python3" <<TOOL
#!/bin/sh
if [ "\${1:-}" = "--version" ]; then echo "Python 3.12.0"; exit 0; fi
exec "$REAL_PYTHON" "\$@"
TOOL
else
  cat > "$GOOD_BIN/python3" <<'TOOL'
#!/bin/sh
if [ "${1:-}" = "--version" ]; then echo "Python 3.12.0"; exit 0; fi
exit 0
TOOL
fi

cat > "$GOOD_BIN/node" <<'TOOL'
#!/bin/sh
if [ "${1:-}" = "--version" ]; then echo "v22.0.0"; exit 0; fi
exit 0
TOOL

cat > "$GOOD_BIN/gprof" <<'TOOL'
#!/bin/sh
if [ "${1:-}" = "--version" ]; then echo "GNU gprof 2.42"; exit 0; fi
exit 0
TOOL

cat > "$GOOD_BIN/c++filt" <<'TOOL'
#!/bin/sh
if [ "${1:-}" = "--version" ]; then echo "GNU c++filt 2.42"; exit 0; fi
exit 0
TOOL

cat > "$GOOD_BIN/gcc" <<'TOOL'
#!/bin/sh
out=""
while [ "$#" -gt 0 ]; do
  if [ "$1" = "-o" ] && [ "$#" -gt 1 ]; then
    out="$2"
    shift 2
    continue
  fi
  shift
done
if [ -n "$out" ]; then
  : > "$out"
fi
exit 0
TOOL
cp "$GOOD_BIN/gcc" "$GOOD_BIN/g++"
for tool in git npm rustc cargo; do
  printf '#!/bin/sh\nexit 0\n' > "$GOOD_BIN/$tool"
done
chmod +x "$GOOD_BIN"/*

printf 'setup.sh tests (temporary folder: %s)\n' "$TMP_ROOT"

# Fresh install
FRESH="$TMP_ROOT/fresh-repo"
make_target "$FRESH"
run_setup "$GOOD_BIN" "$SETUP" --repo "$FRESH"
if [ "$LAST_RC" -eq 0 ] \
  && grep -Fq "Added:" "$OUT" \
  && grep -Fq "Doctor passed." "$OUT" \
  && [ -f "$FRESH/.agent/scripts/bench.py" ] \
  && [ -f "$FRESH/.agent/ci/comment-pr.mjs" ] \
  && [ -f "$FRESH/.github/workflows/slow-code-agent.yml" ] \
  && [ -f "$FRESH/.github/workflows/slow-code-agent-comment.yml" ] \
  && [ -f "$FRESH/.forgejo/workflows/slow-code-agent.yml" ] \
  && [ ! -e "$FRESH/.github/workflows/package-tests.yml" ] \
  && [ -x "$FRESH/.agent/setup.sh" ] \
  && [ -x "$FRESH/.agent/scripts/bench.py" ] \
  && [ -x "$FRESH/.agent/ci/comment-pr.mjs" ]; then
  pass "fresh install copies files and runs doctor"
else
  fail "fresh install copies files and runs doctor"
fi

# Re-run keeps user data and updates managed files
RERUN="$TMP_ROOT/rerun-repo"
make_target "$RERUN"
run_setup "$GOOD_BIN" "$SETUP" --repo "$RERUN"
if [ "$LAST_RC" -eq 0 ]; then
  printf '{"selftest_marker": true}\n' > "$RERUN/.agent/config.json"
  printf '\nselftest-keep\n' >> "$RERUN/.agent/state/HOTSPOTS.md"
  printf '# selftest-ignore\n' >> "$RERUN/.agent/.gitignore"
  printf '# stale managed file\n' > "$RERUN/.agent/README.md"
  run_setup "$GOOD_BIN" "$SETUP" --repo "$RERUN"
  if [ "$LAST_RC" -eq 0 ] \
    && grep -Fq '"selftest_marker": true' "$RERUN/.agent/config.json" \
    && grep -Fq "selftest-keep" "$RERUN/.agent/state/HOTSPOTS.md" \
    && grep -Fq "selftest-ignore" "$RERUN/.agent/.gitignore" \
    && cmp -s "$PACKAGE_DIR/.agent/README.md" "$RERUN/.agent/README.md" \
    && grep -Fq "Updated: 1" "$OUT" \
    && grep -Fq "Kept existing data: 3" "$OUT" \
    && grep -Fq "Doctor passed." "$OUT"; then
    pass "re-run keeps data files, updates managed files and runs doctor"
  else
    fail "re-run keeps data files, updates managed files and runs doctor"
  fi
else
  fail "re-run keeps data files, updates managed files and runs doctor"
fi

# Missing package files stop install before copying
INCOMPLETE="$TMP_ROOT/incomplete-package"
MISSING_TARGET="$TMP_ROOT/missing-target"
mkdir -p "$INCOMPLETE/.agent"
cp "$SETUP" "$INCOMPLETE/setup.sh"
make_target "$MISSING_TARGET"
run_setup "$GOOD_BIN" "$INCOMPLETE/setup.sh" --repo "$MISSING_TARGET"
if [ "$LAST_RC" -eq 1 ] \
  && grep -Fq "Package file is missing" "$OUT" \
  && grep -Fq ".agent/scripts/bench.py" "$OUT" \
  && [ ! -e "$MISSING_TARGET/.agent" ]; then
  pass "missing package files stop install before copying"
else
  fail "missing package files stop install before copying"
fi

# --check with working tools
run_setup "$GOOD_BIN" "$SETUP" --check
if [ "$LAST_RC" -eq 0 ] && grep -Fq "Tool check passed." "$OUT"; then
  pass "--check passes with working tools"
else
  fail "--check passes with working tools"
fi

# --check fails when gprof cannot run
BAD_GPROF="$TMP_ROOT/bad-gprof-bin"
cp -R "$GOOD_BIN" "$BAD_GPROF"
cat > "$BAD_GPROF/gprof" <<'TOOL'
#!/bin/sh
echo "gprof is broken" >&2
exit 1
TOOL
chmod +x "$BAD_GPROF/gprof"
run_setup "$BAD_GPROF" "$SETUP" --check
if [ "$LAST_RC" -eq 1 ] \
  && grep -Fq "gprof" "$OUT" \
  && grep -Fq "cannot run" "$OUT" \
  && grep -Fq "Tool check failed" "$OUT"; then
  pass "--check fails when gprof cannot run"
else
  fail "--check fails when gprof cannot run"
fi

# --check fails when c++filt cannot run
BAD_CXXFILT="$TMP_ROOT/bad-cxxfilt-bin"
cp -R "$GOOD_BIN" "$BAD_CXXFILT"
cat > "$BAD_CXXFILT/c++filt" <<'TOOL'
#!/bin/sh
echo "c++filt is broken" >&2
exit 1
TOOL
chmod +x "$BAD_CXXFILT/c++filt"
run_setup "$BAD_CXXFILT" "$SETUP" --check
if [ "$LAST_RC" -eq 1 ] \
  && grep -Fq "c++filt" "$OUT" \
  && grep -Fq "cannot run" "$OUT" \
  && grep -Fq "Tool check failed" "$OUT"; then
  pass "--check fails when c++filt cannot run"
else
  fail "--check fails when c++filt cannot run"
fi

# --check fails when the C compiler cannot link a probe
BAD_GCC="$TMP_ROOT/bad-gcc-bin"
cp -R "$GOOD_BIN" "$BAD_GCC"
cat > "$BAD_GCC/gcc" <<'TOOL'
#!/bin/sh
case " $* " in
  *" -c "*) exit 0 ;;
  *) exit 1 ;;
esac
TOOL
chmod +x "$BAD_GCC/gcc"
run_setup "$BAD_GCC" "$SETUP" --check
if [ "$LAST_RC" -eq 1 ] \
  && grep -Fq "C compiler (gcc): cannot compile and link a -pg probe" "$OUT" \
  && grep -Fq "Objective-C compiler support" "$OUT" \
  && grep -Fq "Tool check failed" "$OUT"; then
  pass "--check fails when the C compiler cannot link"
else
  fail "--check fails when the C compiler cannot link"
fi

# --check warns when Objective-C support is missing but C and C++ work
BAD_OBJC="$TMP_ROOT/bad-objc-bin"
cp -R "$GOOD_BIN" "$BAD_OBJC"
cat > "$BAD_OBJC/gcc" <<'TOOL'
#!/bin/sh
case " $* " in
  *.m*) exit 1 ;;
esac
exit 0
TOOL
chmod +x "$BAD_OBJC/gcc"
run_setup "$BAD_OBJC" "$SETUP" --check
if [ "$LAST_RC" -eq 0 ] \
  && grep -Fq "Objective-C compiler support" "$OUT" \
  && grep -Fq "install gobjc" "$OUT" \
  && grep -Fq "Tool check passed." "$OUT"; then
  pass "--check warns when Objective-C support is missing"
else
  fail "--check warns when Objective-C support is missing"
fi

# --check fails when Node.js is too old
BAD_NODE="$TMP_ROOT/bad-node-bin"
cp -R "$GOOD_BIN" "$BAD_NODE"
cat > "$BAD_NODE/node" <<'TOOL'
#!/bin/sh
if [ "${1:-}" = "--version" ]; then echo "v16.0.0"; exit 0; fi
if [ "${1:-}" = "-e" ]; then exit 1; fi
exit 0
TOOL
chmod +x "$BAD_NODE/node"
run_setup "$BAD_NODE" "$SETUP" --check
if [ "$LAST_RC" -eq 1 ] \
  && grep -Fq "node v16.0.0 is too old" "$OUT" \
  && grep -Fq "Tool check failed" "$OUT"; then
  pass "--check fails when Node.js is too old"
else
  fail "--check fails when Node.js is too old"
fi

printf '\n'
if [ "$FAILED" -gt 0 ]; then
  printf 'Setup tests failed: %s failed, %s passed.\n' "$FAILED" "$PASSED"
  exit 1
fi
printf 'Setup tests passed: %s cases.\n' "$PASSED"

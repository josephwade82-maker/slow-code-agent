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

run_setup_in() {
  local bin_dir="$1"
  local work_dir="$2"
  local script="$3"
  shift 3
  set +e
  (cd "$work_dir" && PATH="$bin_dir:$PATH" CODEBUFF_API_KEY="setup-test-key" \
    bash "$script" "$@") >"$OUT" 2>&1
  LAST_RC=$?
  set -e
  return 0
}

make_target() {
  mkdir -p "$1/.git" "$1/bench/parser" "$1/bench/engine"
  printf 'int main(void) { return 0; }\n' > "$1/bench/sample.c"
  printf 'int main(void) { return 0; }\n' > "$1/bench/parser/parser_bench.c"
  printf 'int main(void) { return 0; }\n' > "$1/bench/engine/engine_bench.c"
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
cat > "$GOOD_BIN/git" <<'TOOL'
#!/bin/sh
if [ "${1:-}" = "-C" ]; then
  dir="${2:-}"
  if [ "${3:-}" = "rev-parse" ] && [ "${4:-}" = "--is-inside-work-tree" ]; then
    echo true
    exit 0
  fi
  if [ "${3:-}" = "rev-parse" ] && [ "${4:-}" = "--show-toplevel" ]; then
    top="$dir"
    while [ "$top" != "/" ] && [ ! -e "$top/.git" ]; do
      top="$(dirname "$top")"
    done
    if [ -e "$top/.git" ]; then echo "$top"; fi
    exit 0
  fi
fi
exit 0
TOOL
for tool in npm rustc cargo; do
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
  printf '# stale github benchmark\n' > "$RERUN/.github/workflows/slow-code-agent.yml"
  printf '# stale github comment\n' > "$RERUN/.github/workflows/slow-code-agent-comment.yml"
  printf '# stale forgejo benchmark\n' > "$RERUN/.forgejo/workflows/slow-code-agent.yml"
  run_setup "$GOOD_BIN" "$SETUP" --repo "$RERUN"
  if [ "$LAST_RC" -eq 0 ] \
    && grep -Fq '"selftest_marker": true' "$RERUN/.agent/config.json" \
    && grep -Fq "selftest-keep" "$RERUN/.agent/state/HOTSPOTS.md" \
    && grep -Fq "selftest-ignore" "$RERUN/.agent/.gitignore" \
    && cmp -s "$PACKAGE_DIR/.agent/README.md" "$RERUN/.agent/README.md" \
    && cmp -s "$PACKAGE_DIR/.github/workflows/slow-code-agent.yml" "$RERUN/.github/workflows/slow-code-agent.yml" \
    && cmp -s "$PACKAGE_DIR/.github/workflows/slow-code-agent-comment.yml" "$RERUN/.github/workflows/slow-code-agent-comment.yml" \
    && cmp -s "$PACKAGE_DIR/.forgejo/workflows/slow-code-agent.yml" "$RERUN/.forgejo/workflows/slow-code-agent.yml" \
    && grep -Fq "Updated: 4" "$OUT" \
    && grep -Fq "Kept existing data: 3" "$OUT" \
    && grep -Fq "Doctor passed." "$OUT"; then
    pass "re-run keeps data files, updates managed files and workflows, and runs doctor"
  else
    fail "re-run keeps data files, updates managed files and workflows, and runs doctor"
  fi
else
  fail "re-run keeps data files, updates managed files and workflows, and runs doctor"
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

# Setup rejects a subdirectory of a git repository
NESTED_REPO="$TMP_ROOT/nested-repo"
make_target "$NESTED_REPO"
mkdir -p "$NESTED_REPO/subdir"
run_setup "$GOOD_BIN" "$SETUP" --repo "$NESTED_REPO/subdir"
if [ "$LAST_RC" -eq 1 ] \
  && grep -Fq "Target must be the root of a git repository" "$OUT" \
  && [ ! -e "$NESTED_REPO/subdir/.agent" ]; then
  pass "setup rejects a repository subdirectory"
else
  fail "setup rejects a repository subdirectory"
fi

# Help works without touching a repository
run_setup "$GOOD_BIN" "$SETUP" --help
if [ "$LAST_RC" -eq 0 ] && grep -Fq "Usage:" "$OUT"; then
  pass "--help prints usage and exits 0"
else
  fail "--help prints usage and exits 0"
fi

# Positional target path works
POSITIONAL="$TMP_ROOT/positional-repo"
make_target "$POSITIONAL"
run_setup "$GOOD_BIN" "$SETUP" "$POSITIONAL"
if [ "$LAST_RC" -eq 0 ] \
  && grep -Fq "Doctor passed." "$OUT" \
  && [ -f "$POSITIONAL/.agent/scripts/bench.py" ]; then
  pass "positional target path installs the agent"
else
  fail "positional target path installs the agent"
fi

# Default target is the current directory
DEFAULT_TARGET="$TMP_ROOT/default-repo"
make_target "$DEFAULT_TARGET"
run_setup_in "$GOOD_BIN" "$DEFAULT_TARGET" "$SETUP"
if [ "$LAST_RC" -eq 0 ] \
  && grep -Fq "Doctor passed." "$OUT" \
  && [ -f "$DEFAULT_TARGET/.agent/scripts/bench.py" ]; then
  pass "default target is the current directory"
else
  fail "default target is the current directory"
fi

# Missing target and non-git target fail before copying
run_setup "$GOOD_BIN" "$SETUP" --repo "$TMP_ROOT/does-not-exist"
if [ "$LAST_RC" -eq 1 ] && grep -Fq "Target repository does not exist" "$OUT"; then
  pass "missing target repository is rejected"
else
  fail "missing target repository is rejected"
fi

NOT_GIT="$TMP_ROOT/not-a-repo"
mkdir -p "$NOT_GIT"
printf 'int main(void) { return 0; }\n' > "$NOT_GIT/sample.c"
run_setup "$GOOD_BIN" "$SETUP" --repo "$NOT_GIT"
if [ "$LAST_RC" -eq 1 ] \
  && grep -Fq "Target is not a git repository" "$OUT" \
  && [ ! -e "$NOT_GIT/.agent" ]; then
  pass "non-git target is rejected before copying"
else
  fail "non-git target is rejected before copying"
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
  *"probe.m "*) exit 1 ;;
esac
exit 0
TOOL
chmod +x "$BAD_OBJC/gcc"
run_setup "$BAD_OBJC" "$SETUP" --check
if [ "$LAST_RC" -eq 0 ] \
  && grep -Fq "Objective-C compiler support" "$OUT" \
  && grep -Fq "install gobjc" "$OUT" \
  && ! grep -Fq "install gobjc++" "$OUT" \
  && grep -Fq "Tool check passed." "$OUT"; then
  pass "--check warns when Objective-C support is missing"
else
  fail "--check warns when Objective-C support is missing"
fi

# --check warns when Objective-C++ support is missing but C and C++ work
BAD_OBJCXX="$TMP_ROOT/bad-objcpp-bin"
cp -R "$GOOD_BIN" "$BAD_OBJCXX"
cat > "$BAD_OBJCXX/g++" <<'TOOL'
#!/bin/sh
case " $* " in
  *"probe.mm "*) exit 1 ;;
esac
exit 0
TOOL
chmod +x "$BAD_OBJCXX/g++"
run_setup "$BAD_OBJCXX" "$SETUP" --check
if [ "$LAST_RC" -eq 0 ] \
  && grep -Fq "Objective-C++ compiler support" "$OUT" \
  && grep -Fq "install gobjc++" "$OUT" \
  && grep -Fq "Tool check passed." "$OUT"; then
  pass "--check warns when Objective-C++ support is missing"
else
  fail "--check warns when Objective-C++ support is missing"
fi

# --check does not copy files into a target
CHECK_TARGET="$TMP_ROOT/check-only-repo"
make_target "$CHECK_TARGET"
run_setup "$GOOD_BIN" "$SETUP" --repo "$CHECK_TARGET" --check
if [ "$LAST_RC" -eq 0 ] \
  && grep -Fq "Tool check passed." "$OUT" \
  && [ ! -e "$CHECK_TARGET/.agent" ] \
  && [ ! -e "$CHECK_TARGET/.github" ] \
  && [ ! -e "$CHECK_TARGET/.forgejo" ]; then
  pass "--check does not copy files into the target"
else
  fail "--check does not copy files into the target"
fi

# Installed .agent/setup.sh --check passes
run_setup "$GOOD_BIN" "$FRESH/.agent/setup.sh" --check
if [ "$LAST_RC" -eq 0 ] && grep -Fq "Tool check passed." "$OUT"; then
  pass "installed .agent/setup.sh --check passes"
else
  fail "installed .agent/setup.sh --check passes"
fi

# --check fails when a non-compiler required tool cannot run
BAD_RUSTC="$TMP_ROOT/bad-rustc-bin"
cp -R "$GOOD_BIN" "$BAD_RUSTC"
cat > "$BAD_RUSTC/rustc" <<'TOOL'
#!/bin/sh
echo "rustc is broken" >&2
exit 1
TOOL
chmod +x "$BAD_RUSTC/rustc"
run_setup "$BAD_RUSTC" "$SETUP" --check
if [ "$LAST_RC" -eq 1 ] \
  && grep -Fq "rustc" "$OUT" \
  && grep -Fq "cannot run" "$OUT" \
  && grep -Fq "Tool check failed" "$OUT"; then
  pass "--check fails when rustc cannot run"
else
  fail "--check fails when rustc cannot run"
fi

# A failed doctor check shows the doctor error and a useful rerun command
BAD_DOCTOR_TARGET="$TMP_ROOT/bad-doctor-repo"
mkdir -p "$BAD_DOCTOR_TARGET/.git" "$BAD_DOCTOR_TARGET/.agent" "$BAD_DOCTOR_TARGET/src"
printf '{"auto_discover": true, "targets": []}\n' > "$BAD_DOCTOR_TARGET/.agent/config.json"
printf 'int main(void) { return 0; }\n' > "$BAD_DOCTOR_TARGET/src/sample.c"
run_setup "$GOOD_BIN" "$SETUP" --repo "$BAD_DOCTOR_TARGET"
if [ "$LAST_RC" -eq 1 ] \
  && grep -Fq "No benchmark targets found" "$OUT" \
  && grep -Fq "Files were installed, but the project check (bench.py doctor) failed." "$OUT" \
  && grep -Fq "then run python3 .agent/scripts/bench.py doctor" "$OUT" \
  && [ -f "$BAD_DOCTOR_TARGET/.agent/scripts/bench.py" ]; then
  pass "doctor failure reports the error, keeps files and shows the rerun command"
else
  fail "doctor failure reports the error, keeps files and shows the rerun command"
fi

# A failed required tool check still installs files and exits 1
BAD_NODE_INSTALL="$TMP_ROOT/bad-node-install-bin"
cp -R "$GOOD_BIN" "$BAD_NODE_INSTALL"
cat > "$BAD_NODE_INSTALL/node" <<'TOOL'
#!/bin/sh
if [ "${1:-}" = "--version" ]; then echo "v16.0.0"; exit 0; fi
if [ "${1:-}" = "-e" ]; then exit 1; fi
exit 0
TOOL
chmod +x "$BAD_NODE_INSTALL/node"
BAD_TOOL_TARGET="$TMP_ROOT/bad-tool-repo"
make_target "$BAD_TOOL_TARGET"
run_setup "$BAD_NODE_INSTALL" "$SETUP" --repo "$BAD_TOOL_TARGET"
if [ "$LAST_RC" -eq 1 ] \
  && grep -Fq "Files were installed, but" "$OUT" \
  && grep -Fq "node v16.0.0 is too old" "$OUT" \
  && [ -f "$BAD_TOOL_TARGET/.agent/scripts/bench.py" ] \
  && [ -f "$BAD_TOOL_TARGET/.github/workflows/slow-code-agent.yml" ]; then
  pass "failed tool check still installs files and exits 1"
else
  fail "failed tool check still installs files and exits 1"
fi

# The setup failure message reports the missing tool count and next step
MISSING_TOOL_MESSAGE_TARGET="$TMP_ROOT/missing-tool-message-repo"
make_target "$MISSING_TOOL_MESSAGE_TARGET"
run_setup "$BAD_NODE_INSTALL" "$SETUP" --repo "$MISSING_TOOL_MESSAGE_TARGET"
if [ "$LAST_RC" -eq 1 ] \
  && grep -Fq "Files were installed, but 1 required tool(s) are missing. Install them before running the agent." "$OUT" \
  && grep -Fq "node v16.0.0 is too old; need Node.js 22 or newer" "$OUT"; then
  pass "setup failure message reports the missing tool count and next step"
else
  fail "setup failure message reports the missing tool count and next step"
fi

# The setup failure message reports a failed doctor check when tools are also missing
COMBINED_FAILURE_TARGET="$TMP_ROOT/combined-failure-repo"
mkdir -p "$COMBINED_FAILURE_TARGET/.git"
run_setup "$BAD_NODE_INSTALL" "$SETUP" --repo "$COMBINED_FAILURE_TARGET"
if [ "$LAST_RC" -eq 1 ] \
  && grep -Fq "source not found: bench/parser/parser_bench.c" "$OUT" \
  && grep -Fq "Files were installed, but 1 required tool(s) are missing. Install them before running the agent." "$OUT" \
  && grep -Fq "The project check (bench.py doctor) also failed. Review the errors above, then run python3 .agent/scripts/bench.py doctor." "$OUT"; then
  pass "setup failure message reports missing tools and a failed doctor check"
else
  fail "setup failure message reports missing tools and a failed doctor check"
fi

# A failed CMake custom build reports the required build flags clearly
CMAKE_FLAG_TARGET="$TMP_ROOT/cmake-flags-repo"
mkdir -p "$CMAKE_FLAG_TARGET/.git" "$CMAKE_FLAG_TARGET/.agent"
cat > "$CMAKE_FLAG_TARGET/.agent/config.json" <<'JSON'
{
  "auto_discover": false,
  "targets": [
    {
      "name": "cmake-bench",
      "build": "echo 'CMake Error: CMAKE_C_FLAGS, CMAKE_CXX_FLAGS and CMAKE_EXE_LINKER_FLAGS must include -pg, and compile flags must include -g' >&2; exit 1",
      "binary": ".agent/build/cmake-bench/cmake_bench",
      "run_cwd": "."
    }
  ]
}
JSON
run_setup "$GOOD_BIN" "$SETUP" --repo "$CMAKE_FLAG_TARGET"
if [ "$LAST_RC" -eq 1 ] \
  && grep -Fq "custom build; doctor cannot verify that -pg and -g reach every file" "$OUT" \
  && grep -Fq "CMAKE_C_FLAGS, CMAKE_CXX_FLAGS and CMAKE_EXE_LINKER_FLAGS must include -pg, and compile flags must include -g" "$OUT" \
  && grep -Fq "Files were installed, but the project check (bench.py doctor) failed. Fix the errors above, then run python3 .agent/scripts/bench.py doctor." "$OUT"; then
  pass "CMake build failure reports the required -pg and -g flags and rerun command"
else
  fail "CMake build failure reports the required -pg and -g flags and rerun command"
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

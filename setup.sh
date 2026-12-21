#!/usr/bin/env bash
# setup.sh - copy the slow-code benchmark agent into an existing repository
# and check that the required tools are installed.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage:
  ./setup.sh [--repo PATH] [--check]
  ./setup.sh --self-test
  ./setup.sh --self-check

Copies the agent (.agent/) and workflow files into an existing git repository,
then checks the tools needed for benchmarking and Rust conversion.

Options:
  --repo PATH   Target repository. A single positional PATH works too.
                Default when copying: the current directory.
  --check       Only check installed tools. Do not copy files.
  --self-test   Test this package in a temporary folder: fresh install, re-run,
                --self-check, demo runner, --check and broken-tool cases. Does not
                touch a real repository.
  --self-check  Validate the shipped demo project and package files end to end in
                a temporary repository. Needs the real tools, but no GitHub or
                Forgejo account. Run it from the full package folder.
  -h, --help    Show this help.

The target repository must already exist. Existing data files in the target
(.agent/config.json, .agent/state/*, .agent/.gitignore) are kept. Other managed
files and all workflow files are added or updated.
EOF
}

say() {
  printf '%s\n' "$*"
}

fail() {
  printf 'setup.sh: %s\n' "$*" >&2
  exit 1
}

# ---------------------------------------------------------------------------
# Locate the package that contains this script.
# Package layout: <root>/setup.sh, <root>/.agent/, <root>/.github/, <root>/.forgejo/
# Installed copy: <repo>/.agent/setup.sh (the repository root is then <repo>).
# ---------------------------------------------------------------------------
SCRIPT_PATH="${BASH_SOURCE[0]}"
SCRIPT_DIR="$(cd "$(dirname "$SCRIPT_PATH")" && pwd -P)"
SCRIPT_FILE="$SCRIPT_DIR/$(basename "$SCRIPT_PATH")"
if [ -d "$SCRIPT_DIR/.agent" ]; then
  SRC="$SCRIPT_DIR"
else
  SRC="$(cd "$SCRIPT_DIR/.." && pwd -P)"
fi

REQUIRED_PACKAGE_FILES=(
  ".agent/README.md"
  ".agent/.gitignore"
  ".agent/config.json"
  ".agent/agents/cpp-rust-benchmarker.ts"
  ".agent/scripts/bench.py"
  ".agent/scripts/measure-baseline.py"
  ".agent/ci/convert.mjs"
  ".agent/ci/publish-conversion.sh"
  ".agent/ci/open-pr.mjs"
  ".agent/ci/comment-pr.mjs"
  ".agent/ci/sanitize-markdown.mjs"
  ".agent/ci/package.json"
  ".agent/ci/package-lock.json"
  ".agent/state/hotspots.json"
  ".agent/state/HOTSPOTS.md"
  ".github/workflows/slow-code-agent.yml"
  ".github/workflows/slow-code-agent-comment.yml"
  ".forgejo/workflows/slow-code-agent.yml"
)
SELF_CHECK_EXTRA_FILES=(
  "pre-use-check.sh"
  "prepare-demo-repo.sh"
  "run-demo.sh"
  "verify-demo.sh"
  "demo/README.md"
  "demo/bench/bench_c.c"
  "demo/bench/bench_cpp.cpp"
  "demo/bench/bench_objc.m"
  "demo/bench/bench_objcpp.mm"
  "demo/tests/run_tests.sh"
  "demo/tests/test_c.c"
  "demo/tests/test_cpp.cpp"
  "demo/tests/test_objc.m"
  "demo/tests/test_objcpp.mm"
  "tests/test_bench.py"
  "tests/test_workflows.py"
  "tests/test_readme_links.py"
  "tests/test_comment_pr.mjs"
  "tests/test_convert.mjs"
  "tests/test_open_pr.mjs"
  "tests/test_publish_conversion.sh"
  "tests/test_setup.sh"
  "tests/test_run_demo.sh"
  "tests/test_verify_demo.sh"
  "tests/test_prepare_demo_repo.sh"
  "tests/test_demo_e2e.sh"
)

check_package_files() {
  local missing=0 required
  for required in "$@"; do
    if [ ! -f "$SRC/$required" ]; then
      printf 'setup.sh: Package file is missing: %s. Run setup.sh from the full package folder.\n' "$SRC/$required" >&2
      missing=$((missing + 1))
    fi
  done
  [ "$missing" -eq 0 ]
}

run_self_check() {
  say "setup.sh self-check (no GitHub or Forgejo needed)"
  if ! check_package_files "${REQUIRED_PACKAGE_FILES[@]}" "${SELF_CHECK_EXTRA_FILES[@]}"; then
    printf 'setup.sh: Self-check failed: the package is incomplete. Run --self-check from the full package folder.\n' >&2
    return 1
  fi
  if "${BASH:-bash}" "$SRC/verify-demo.sh"; then
    say ""
    say "Self-check passed: verify-demo.sh, run-demo.sh, the demo project and package files work end to end."
    return 0
  fi
  printf 'setup.sh: Self-check failed in verify-demo.sh. Review the output above.\n' >&2
  return 1
}

run_self_test() {
  local original_path="$PATH"
  local bash_bin="${BASH:-bash}"
  SELF_TEST_TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/slow-code-setup-selftest.XXXXXX")"
  local tmp_root="$SELF_TEST_TMP_ROOT"
  local out="$tmp_root/output.txt"
  local self_rc=0
  local passed=0
  local failed=0

  self_cleanup() {
    if [ -n "${SELF_TEST_TMP_ROOT:-}" ] && [ -d "$SELF_TEST_TMP_ROOT" ]; then
      rm -rf "$SELF_TEST_TMP_ROOT"
    fi
  }
  trap self_cleanup EXIT HUP INT TERM

  self_pass() {
    passed=$((passed + 1))
    printf '  [ok]   %s\n' "$1"
  }

  self_fail() {
    failed=$((failed + 1))
    printf '  [FAIL] %s\n' "$1"
    if [ -s "$out" ]; then
      printf '    Output from setup.sh:\n'
      sed -n '1,60p' "$out" | sed 's/^/      /'
    fi
  }

  run_self_cmd() {
    local bin_dir="$1"
    local script="$2"
    local out_file="$3"
    shift 3
    set +e
    PATH="$bin_dir:$original_path" CODEBUFF_API_KEY="selftest-dummy-key" \
      "$bash_bin" "$script" "$@" >"$out_file" 2>&1
    self_rc=$?
    set -e
    return 0
  }

  write_self_target() {
    mkdir -p "$1/bench/parser" "$1/bench/engine"
    printf 'int main(void) { return 0; }\n' > "$1/bench/sample.c"
    printf 'int main(void) { return 0; }\n' > "$1/bench/parser/parser_bench.c"
    printf 'int main(void) { return 0; }\n' > "$1/bench/engine/engine_bench.c"
  }

  local real_python3=""
  real_python3="$(command -v python3 || true)"
  local good_bin="$tmp_root/good-bin"
  mkdir -p "$good_bin"
  cat > "$good_bin/python3" <<'TOOL'
#!/bin/sh
if [ "${1:-}" = "--version" ]; then echo "Python 3.12.0"; exit 0; fi
exit 0
TOOL
  if [ -n "$real_python3" ]; then
    cat > "$good_bin/python3" <<TOOL
#!/bin/sh
if [ "\${1:-}" = "--version" ]; then echo "Python 3.12.0"; exit 0; fi
exec "$real_python3" "\$@"
TOOL
  fi
  cat > "$good_bin/node" <<'TOOL'
#!/bin/sh
if [ "${1:-}" = "--version" ]; then echo "v22.0.0"; exit 0; fi
exit 0
TOOL
  cat > "$good_bin/gprof" <<'TOOL'
#!/bin/sh
if [ "${1:-}" = "--version" ]; then echo "GNU gprof 2.42"; exit 0; fi
exit 0
TOOL
  cat > "$good_bin/c++filt" <<'TOOL'
#!/bin/sh
if [ "${1:-}" = "--version" ]; then echo "GNU c++filt 2.42"; exit 0; fi
exit 0
TOOL
  cat > "$good_bin/gcc" <<'TOOL'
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
  cp "$good_bin/gcc" "$good_bin/g++"
  for tool in git npm rustc cargo; do
    printf '#!/bin/sh\nexit 0\n' > "$good_bin/$tool"
  done
  chmod +x "$good_bin"/*

  say "setup.sh self-test (temporary folder: $tmp_root)"

  local fresh="$tmp_root/fresh-repo"
  mkdir -p "$fresh/.git"
  write_self_target "$fresh"
  run_self_cmd "$good_bin" "$SCRIPT_FILE" "$out" --repo "$fresh"
  if [ "$self_rc" -eq 0 ] \
    && grep -Fq "Added:" "$out" \
    && grep -Fq "Project check (bench.py doctor):" "$out" \
    && grep -Fq "Doctor passed." "$out" \
    && [ -f "$fresh/.agent/scripts/bench.py" ] \
    && [ -f "$fresh/.agent/ci/comment-pr.mjs" ] \
    && [ -f "$fresh/.github/workflows/slow-code-agent.yml" ] \
    && [ -f "$fresh/.forgejo/workflows/slow-code-agent.yml" ] \
    && [ -x "$fresh/.agent/setup.sh" ] \
    && [ -x "$fresh/.agent/scripts/bench.py" ] \
    && [ -x "$fresh/.agent/ci/comment-pr.mjs" ]; then
    self_pass "fresh install copies files and runs doctor"
  else
    self_fail "fresh install copies files and runs doctor"
  fi

  printf '{"selftest_marker": true}\n' > "$fresh/.agent/config.json"
  printf '\nselftest-keep\n' >> "$fresh/.agent/state/HOTSPOTS.md"
  printf '# stale managed file\n' > "$fresh/.agent/README.md"
  run_self_cmd "$good_bin" "$SCRIPT_FILE" "$out" --repo "$fresh"
  if [ "$self_rc" -eq 0 ] \
    && grep -Fq '"selftest_marker": true' "$fresh/.agent/config.json" \
    && grep -Fq "selftest-keep" "$fresh/.agent/state/HOTSPOTS.md" \
    && cmp -s "$SRC/.agent/README.md" "$fresh/.agent/README.md" \
    && grep -Fq "Updated: 1" "$out" \
    && grep -Fq "Kept existing data: 2" "$out" \
    && grep -Fq "Doctor passed." "$out"; then
    self_pass "re-run keeps user data, updates managed files and runs doctor"
  else
    self_fail "re-run keeps user data, updates managed files and runs doctor"
  fi

  local bad_project="$tmp_root/bad-project-repo"
  mkdir -p "$bad_project/.git" "$bad_project/.agent" "$bad_project/src"
  printf '{"auto_discover": true, "targets": []}\n' > "$bad_project/.agent/config.json"
  printf 'int main(void) { return 0; }\n' > "$bad_project/src/sample.c"
  run_self_cmd "$good_bin" "$SCRIPT_FILE" "$out" --repo "$bad_project"
  if [ "$self_rc" -eq 1 ] \
    && [ -f "$bad_project/.agent/scripts/bench.py" ] \
    && grep -Fq "No benchmark targets found" "$out" \
    && grep -Fq "Files were installed, but the project check (bench.py doctor) failed." "$out" \
    && grep -Fq "then run python3 .agent/scripts/bench.py doctor" "$out"; then
    self_pass "doctor failure after install exits 1 and shows the rerun command"
  else
    self_fail "doctor failure after install exits 1 and shows the rerun command"
  fi

  run_self_cmd "$good_bin" "$SCRIPT_FILE" "$out" --check
  if [ "$self_rc" -eq 0 ] && grep -Fq "Tool check passed." "$out"; then
    self_pass "--check passes with working tools"
  else
    self_fail "--check passes with working tools"
  fi

  run_self_cmd "$good_bin" "$fresh/.agent/setup.sh" "$out" --check
  if [ "$self_rc" -eq 0 ] && grep -Fq "Tool check passed." "$out"; then
    self_pass "installed .agent/setup.sh --check passes"
  else
    self_fail "installed .agent/setup.sh --check passes"
  fi

  local incomplete_pkg="$tmp_root/incomplete-package"
  mkdir -p "$incomplete_pkg/.agent"
  cp "$SCRIPT_FILE" "$incomplete_pkg/setup.sh"
  run_self_cmd "$good_bin" "$incomplete_pkg/setup.sh" "$out" --self-check
  if [ "$self_rc" -eq 1 ] \
    && grep -Fq "Package file is missing" "$out" \
    && grep -Fq "Self-check failed" "$out"; then
    self_pass "--self-check rejects an incomplete package"
  else
    self_fail "--self-check rejects an incomplete package"
  fi

  local complete_pkg="$tmp_root/complete-package"
  mkdir -p "$complete_pkg"
  cp "$SCRIPT_FILE" "$complete_pkg/setup.sh"
  local rel
  for rel in "${REQUIRED_PACKAGE_FILES[@]}" "${SELF_CHECK_EXTRA_FILES[@]}"; do
    if [ "$rel" = "verify-demo.sh" ]; then
      continue
    fi
    mkdir -p "$complete_pkg/$(dirname "$rel")"
    : > "$complete_pkg/$rel"
  done
  cat > "$complete_pkg/verify-demo.sh" <<'SH'
#!/bin/sh
echo "self-check verify-demo stub ran"
exit 0
SH
  run_self_cmd "$good_bin" "$complete_pkg/setup.sh" "$out" --self-check
  if [ "$self_rc" -eq 0 ] \
    && grep -Fq "self-check verify-demo stub ran" "$out" \
    && grep -Fq "Self-check passed" "$out"; then
    self_pass "--self-check runs the demo verifier when package files are present"
  else
    self_fail "--self-check runs the demo verifier when package files are present"
  fi

  local demo_pkg="$tmp_root/demo-package"
  mkdir -p "$demo_pkg/demo/tests"
  cp "$SRC/run-demo.sh" "$demo_pkg/run-demo.sh"
  printf '# Demo\n' > "$demo_pkg/demo/README.md"
  cat > "$demo_pkg/demo/tests/run_tests.sh" <<'SH'
#!/bin/sh
echo "demo tests passed: C, C++, Objective-C and Objective-C++"
SH
  cat > "$demo_pkg/setup.sh" <<'SH'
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
exit 0
SH
  cat > "$demo_pkg/mini-bench.py" <<'SH'
#!/bin/sh
command="${1:-}"
repo="."
prev=""
for arg in "$@"; do
  if [ "$prev" = "--repo-root" ]; then repo="$arg"; fi
  prev="$arg"
done
case "$command" in
  doctor) echo "Doctor passed." ;;
  run)
    mkdir -p "$repo/.agent/state"
    printf '# Slow-code hotspots\n\nslow_c\nslow_cpp\nslow_objc\nslow_objcpp\n' > "$repo/.agent/state/HOTSPOTS.md"
    echo "Tracker run done."
    ;;
  list) echo "slow_c slow_cpp slow_objc slow_objcpp" ;;
  gate) echo "regression gate is off (tracking-only mode)." ;;
  *) echo "unexpected bench.py command: $command" >&2; exit 1 ;;
esac
SH
  chmod +x "$demo_pkg/setup.sh" "$demo_pkg/demo/tests/run_tests.sh"
  local run_demo_tmp="$tmp_root/run-demo-tmp"
  mkdir -p "$run_demo_tmp"
  set +e
  PATH="$good_bin:$original_path" TMPDIR="$run_demo_tmp" PYTHON=sh CODEBUFF_API_KEY="selftest-dummy-key" \
    "$bash_bin" "$demo_pkg/run-demo.sh" >"$out" 2>&1
  self_rc=$?
  set -e
  local run_demo_clean=1
  if [ -n "$(find "$run_demo_tmp" -mindepth 1 -maxdepth 1 -print -quit)" ]; then
    run_demo_clean=0
  fi
  if [ "$self_rc" -eq 0 ] \
    && grep -Fq "1/7 Copy the demo into a temporary git repository" "$out" \
    && grep -Fq "2/7 Run setup" "$out" \
    && grep -Fq "3/7 Run tool check" "$out" \
    && grep -Fq "4/7 Run sample tests" "$out" \
    && grep -Fq "5/7 Run tracker" "$out" \
    && grep -Fq "6/7 Check report" "$out" \
    && grep -Fq "7/7 Run regression gate" "$out" \
    && grep -Fq "demo tests passed: C, C++, Objective-C and Objective-C++" "$out" \
    && grep -Fq "Report contains slow_c, slow_cpp, slow_objc and slow_objcpp." "$out" \
    && grep -Fq "Regression gate passed in tracking-only mode." "$out" \
    && grep -Fq "Demo check passed: setup, tool check, sample tests, tracker, report and gate." "$out" \
    && [ "$run_demo_clean" -eq 1 ]; then
    self_pass "run-demo.sh reports each step and removes its temporary repository"
  else
    self_fail "run-demo.sh reports each step and removes its temporary repository"
  fi

  local bad_gprof="$tmp_root/bad-gprof-bin"
  cp -R "$good_bin" "$bad_gprof"
  cat > "$bad_gprof/gprof" <<'TOOL'
#!/bin/sh
echo "gprof is broken" >&2
exit 1
TOOL
  chmod +x "$bad_gprof/gprof"
  run_self_cmd "$bad_gprof" "$SCRIPT_FILE" "$out" --check
  if [ "$self_rc" -eq 1 ] \
    && grep -Fq "gprof" "$out" \
    && grep -Fq "cannot run" "$out" \
    && grep -Fq "Tool check failed" "$out"; then
    self_pass "broken gprof fails --check"
  else
    self_fail "broken gprof fails --check"
  fi

  local bad_cxxfilt="$tmp_root/bad-cxxfilt-bin"
  cp -R "$good_bin" "$bad_cxxfilt"
  cat > "$bad_cxxfilt/c++filt" <<'TOOL'
#!/bin/sh
echo "c++filt is broken" >&2
exit 1
TOOL
  chmod +x "$bad_cxxfilt/c++filt"
  run_self_cmd "$bad_cxxfilt" "$SCRIPT_FILE" "$out" --check
  if [ "$self_rc" -eq 1 ] \
    && grep -Fq "c++filt" "$out" \
    && grep -Fq "cannot run" "$out" \
    && grep -Fq "Tool check failed" "$out"; then
    self_pass "broken c++filt fails --check"
  else
    self_fail "broken c++filt fails --check"
  fi

  local bad_gcc="$tmp_root/bad-gcc-bin"
  cp -R "$good_bin" "$bad_gcc"
  cat > "$bad_gcc/gcc" <<'TOOL'
#!/bin/sh
case " $* " in
  *" -c "*) exit 0 ;;
  *) exit 1 ;;
esac
TOOL
  chmod +x "$bad_gcc/gcc"
  run_self_cmd "$bad_gcc" "$SCRIPT_FILE" "$out" --check
  if [ "$self_rc" -eq 1 ] \
    && grep -Fq "C compiler (gcc): cannot compile and link a -pg probe" "$out" \
    && grep -Fq "Objective-C compiler support" "$out" \
    && grep -Fq "Tool check failed" "$out"; then
    self_pass "compiler that cannot link fails --check"
  else
    self_fail "compiler that cannot link fails --check"
  fi

  local broken_repo="$tmp_root/broken-repo"
  mkdir -p "$broken_repo/.git"
  write_self_target "$broken_repo"
  run_self_cmd "$bad_gprof" "$SCRIPT_FILE" "$out" --repo "$broken_repo"
  if [ "$self_rc" -eq 1 ] \
    && [ -f "$broken_repo/.agent/scripts/bench.py" ] \
    && grep -Fq "Files were installed, but" "$out" \
    && grep -Fq "gprof" "$out"; then
    self_pass "broken tool still copies files and exits 1"
  else
    self_fail "broken tool still copies files and exits 1"
  fi

  say ""
  if [ "$failed" -gt 0 ]; then
    say "Self-test failed: $failed failed, $passed passed."
    return 1
  fi
  say "Self-test passed: $passed cases."
  return 0
}

REPO_ARG=""
REPO_SET=0
CHECK_ONLY=0
SELF_TEST=0
SELF_CHECK=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --repo)
      [ "$#" -ge 2 ] || fail "--repo needs a path"
      [ "$REPO_SET" -eq 0 ] || fail "Give the target repository only once."
      REPO_ARG="$2"
      REPO_SET=1
      shift 2
      ;;
    --repo=*)
      [ "$REPO_SET" -eq 0 ] || fail "Give the target repository only once."
      REPO_ARG="${1#--repo=}"
      REPO_SET=1
      shift
      ;;
    --check)
      CHECK_ONLY=1
      shift
      ;;
    --self-test)
      SELF_TEST=1
      shift
      ;;
    --self-check)
      SELF_CHECK=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    --)
      shift
      if [ "$#" -gt 0 ]; then
        [ "$REPO_SET" -eq 0 ] || fail "Give the target repository only once."
        REPO_ARG="$1"
        REPO_SET=1
        shift
      fi
      [ "$#" -eq 0 ] || fail "Too many arguments (try --help)."
      ;;
    -*)
      fail "Unknown option: $1 (try --help)."
      ;;
    *)
      [ "$REPO_SET" -eq 0 ] || fail "Give the target repository only once."
      REPO_ARG="$1"
      REPO_SET=1
      shift
      ;;
  esac
done

if [ "$REPO_SET" -eq 1 ] && [ -z "$REPO_ARG" ]; then
  fail "The target repository path is empty."
fi

if [ "$SELF_TEST" -eq 1 ]; then
  if [ "$REPO_SET" -eq 1 ] || [ "$CHECK_ONLY" -eq 1 ] || [ "$SELF_CHECK" -eq 1 ]; then
    fail "Use --self-test alone. It does not take --repo, --check or --self-check."
  fi
  if run_self_test; then
    exit 0
  else
    exit 1
  fi
fi

if [ "$SELF_CHECK" -eq 1 ]; then
  if [ "$REPO_SET" -eq 1 ] || [ "$CHECK_ONLY" -eq 1 ]; then
    fail "Use --self-check alone. It does not take --repo or --check."
  fi
  if run_self_check; then
    exit 0
  else
    exit 1
  fi
fi

DEST=""
if [ "$CHECK_ONLY" -eq 0 ]; then
  if [ "$REPO_SET" -eq 0 ]; then
    REPO_ARG="."
  fi
  [ -d "$REPO_ARG" ] || fail "Target repository does not exist: $REPO_ARG"
  DEST="$(cd "$REPO_ARG" && pwd -P)"
  if [ ! -e "$DEST/.git" ]; then
    if ! command -v git >/dev/null 2>&1 || ! git -C "$DEST" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
      fail "Target is not a git repository: $DEST"
    fi
    GIT_TOP="$(git -C "$DEST" rev-parse --show-toplevel 2>/dev/null || true)"
    if [ -z "$GIT_TOP" ] || [ ! -d "$GIT_TOP" ]; then
      fail "Target is not a git repository: $DEST"
    fi
    GIT_TOP="$(cd "$GIT_TOP" && pwd -P)"
    if [ "$GIT_TOP" != "$DEST" ]; then
      fail "Target must be the root of a git repository: $DEST (repository root is $GIT_TOP)."
    fi
  fi

  if ! check_package_files "${REQUIRED_PACKAGE_FILES[@]}"; then
    exit 1
  fi
fi

# ---------------------------------------------------------------------------
# Tool checks
# ---------------------------------------------------------------------------
MISSING_TOOLS=0
WARNINGS=0
TMP_DIR=""

cleanup() {
  if [ -n "${TMP_DIR:-}" ] && [ -d "$TMP_DIR" ]; then
    rm -rf "$TMP_DIR"
  fi
}
trap cleanup EXIT

section() {
  printf '\n%s\n' "$1"
}

report_ok() {
  printf '  [ok]      %s\n' "$1"
}

report_missing() {
  printf '  [missing] %s\n' "$1"
  MISSING_TOOLS=$((MISSING_TOOLS + 1))
}

report_warn() {
  printf '  [warn]    %s\n' "$1"
  WARNINGS=$((WARNINGS + 1))
}

check_runnable() {
  local label="$1" command_name="$2" hint="$3"
  if ! command -v "$command_name" >/dev/null 2>&1; then
    report_missing "$label: $hint"
    return
  fi
  if "$command_name" --version >/dev/null 2>&1; then
    report_ok "$label: $(command -v "$command_name")"
  else
    report_missing "$label: found at $(command -v "$command_name") but cannot run; $hint"
  fi
}

say "Slow-code benchmark agent setup"
say "Package: $SRC"
if [ "$CHECK_ONLY" -eq 0 ]; then
  say "Target:  $DEST"
fi

section "Benchmark tools (required):"

if command -v python3 >/dev/null 2>&1; then
  if python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then
    report_ok "python3 $(python3 --version 2>&1 | sed 's/^Python //')"
  else
    report_missing "python3 ($(python3 --version 2>&1)) is too old; need 3.9 or newer"
  fi
else
  report_missing "python3: install Python 3.9 or newer"
fi

check_runnable "gprof" "gprof" "install or reinstall binutils"
check_runnable "c++filt" "c++filt" "install or reinstall binutils"
check_runnable "git" "git" "install git"

TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/slow-code-setup.XXXXXX")"
printf 'int main(void) { return 0; }\n' > "$TMP_DIR/probe.c"
if command -v gcc >/dev/null 2>&1; then
  if gcc -O2 -g -pg "$TMP_DIR/probe.c" -o "$TMP_DIR/probe-c" -pg >/dev/null 2>&1; then
    report_ok "C compiler (gcc): compiled and linked a -pg probe"
  else
    report_missing "C compiler (gcc): cannot compile and link a -pg probe; reinstall gcc and binutils"
  fi
else
  report_missing "gcc: install gcc"
fi

printf 'int main() { return 0; }\n' > "$TMP_DIR/probe.cpp"
if command -v g++ >/dev/null 2>&1; then
  if g++ -O2 -g -pg "$TMP_DIR/probe.cpp" -o "$TMP_DIR/probe-cpp" -pg >/dev/null 2>&1; then
    report_ok "C++ compiler (g++): compiled and linked a -pg probe"
  else
    report_missing "C++ compiler (g++): cannot compile and link a -pg probe; reinstall g++ and binutils"
  fi
else
  report_missing "g++: install g++"
fi

printf 'int main(void) { return 0; }\n' > "$TMP_DIR/probe.m"
if command -v gcc >/dev/null 2>&1; then
  if gcc -O2 -g -pg -std=gnu11 "$TMP_DIR/probe.m" -o "$TMP_DIR/probe-objc" -pg >/dev/null 2>&1; then
    report_ok "Objective-C compiler support (gcc): compiled and linked a -pg probe"
  else
    report_warn "Objective-C compiler support (.m files): cannot compile and link a -pg probe; install gobjc if you benchmark .m sources (Debian/Ubuntu package: gobjc)"
  fi
else
  report_warn "Objective-C compiler support (.m files): gcc is not installed; install gobjc if you benchmark .m sources"
fi

printf 'int main() { return 0; }\n' > "$TMP_DIR/probe.mm"
if command -v g++ >/dev/null 2>&1; then
  if g++ -O2 -g -pg "$TMP_DIR/probe.mm" -o "$TMP_DIR/probe-objcpp" -pg >/dev/null 2>&1; then
    report_ok "Objective-C++ compiler support (g++, needed for .mm files): compiled and linked a -pg probe"
  else
    report_warn "Objective-C++ compiler support (.mm files): cannot compile and link a -pg probe; install gobjc++ if you benchmark .mm sources"
  fi
else
  report_warn "Objective-C++ compiler support (.mm files): g++ is not installed; install gobjc++ if you benchmark .mm sources"
fi

section "Conversion tools (required for Rust conversion requests):"

if command -v node >/dev/null 2>&1; then
  node_version="$(node --version 2>/dev/null || true)"
  if node -e 'process.exit(Number(process.versions.node.split(".")[0]) >= 22 ? 0 : 1)' >/dev/null 2>&1; then
    report_ok "node $node_version"
  else
    report_missing "node $node_version is too old; need Node.js 22 or newer (https://nodejs.org)"
  fi
else
  report_missing "node: install Node.js 22 or newer (https://nodejs.org)"
fi
check_runnable "npm" "npm" "install npm with Node.js (https://nodejs.org)"
check_runnable "rustc" "rustc" "install Rust from https://rustup.rs"
check_runnable "cargo" "cargo" "install Rust from https://rustup.rs"

section "Conversion secret (not printed):"
if [ -n "${CODEBUFF_API_KEY:-}" ] || [ -n "${FREEBUFF_API_KEY:-}" ]; then
  report_ok "CODEBUFF_API_KEY or FREEBUFF_API_KEY is set in this shell"
else
  report_warn "No API key in this shell. Benchmarks work without it. Add the repository secret CODEBUFF_API_KEY for conversion jobs."
fi

if [ "$MISSING_TOOLS" -gt 0 ]; then
  section "Missing tools: $MISSING_TOOLS"
  if command -v apt-get >/dev/null 2>&1; then
    say "  Debian/Ubuntu benchmark packages:"
    say "    sudo apt-get update && sudo apt-get install --yes python3 gcc g++ gobjc gobjc++ binutils git"
  fi
  say "  Node.js 22 or newer: https://nodejs.org"
  say "  Rust toolchain: https://rustup.rs"
  say "  Install the missing tools, then run this script again."
fi

# ---------------------------------------------------------------------------
# Copy files (skipped with --check)
# ---------------------------------------------------------------------------
ADDED=0
UPDATED=0
UNCHANGED=0
KEPT=0
ADDED_LIST=()
UPDATED_LIST=()
KEPT_LIST=()

copy_managed_file() {
  local src="$1" dest="$2" report_path="$3"
  if [ -e "$dest" ]; then
    if cmp -s "$src" "$dest"; then
      UNCHANGED=$((UNCHANGED + 1))
      return 0
    fi
    cp "$src" "$dest"
    UPDATED=$((UPDATED + 1))
    UPDATED_LIST+=("$report_path")
  else
    mkdir -p "$(dirname "$dest")"
    cp "$src" "$dest"
    ADDED=$((ADDED + 1))
    ADDED_LIST+=("$report_path")
  fi
}

install_agent_tree() {
  local src_agent="$SRC/.agent"
  local dest_agent="$DEST/.agent"
  mkdir -p "$dest_agent"

  local rel dest_file
  while IFS= read -r -d '' rel; do
    rel="${rel#./}"
    case "$rel" in
      setup.sh)
        # Handled once below so an installed copy does not get counted twice.
        continue
        ;;
      config.json|.gitignore|state/hotspots.json|state/HOTSPOTS.md)
        dest_file="$dest_agent/$rel"
        if [ -e "$dest_file" ]; then
          if cmp -s "$src_agent/$rel" "$dest_file"; then
            UNCHANGED=$((UNCHANGED + 1))
          else
            KEPT=$((KEPT + 1))
            KEPT_LIST+=(".agent/$rel")
          fi
          continue
        fi
        ;;
      ci/node_modules/*|build/*|out/*|__pycache__/*|*/__pycache__/*|*.pyc|*.tmp-*|.DS_Store)
        continue
        ;;
    esac
    dest_file="$dest_agent/$rel"
    if [ "$src_agent/$rel" -ef "$dest_file" ]; then
      UNCHANGED=$((UNCHANGED + 1))
      continue
    fi
    copy_managed_file "$src_agent/$rel" "$dest_file" ".agent/$rel"
  done < <(cd "$src_agent" && find . -type f -print0)

  # Install this script so the repository can check tools later:
  # ./.agent/setup.sh --check
  local dest_setup="$dest_agent/setup.sh"
  if [ "$SCRIPT_FILE" -ef "$dest_setup" ]; then
    UNCHANGED=$((UNCHANGED + 1))
  else
    copy_managed_file "$SCRIPT_FILE" "$dest_setup" ".agent/setup.sh"
  fi

  chmod +x "$dest_agent/setup.sh" "$dest_agent/scripts/bench.py" "$dest_agent/scripts/measure-baseline.py" "$dest_agent/ci/convert.mjs" "$dest_agent/ci/publish-conversion.sh" "$dest_agent/ci/open-pr.mjs" "$dest_agent/ci/comment-pr.mjs" 2>/dev/null || true
}

install_workflow() {
  local rel="$1"
  local src="$SRC/$rel"
  local dest="$DEST/$rel"
  if [ "$src" -ef "$dest" ]; then
    UNCHANGED=$((UNCHANGED + 1))
    return 0
  fi
  copy_managed_file "$src" "$dest" "$rel"
}

if [ "$CHECK_ONLY" -eq 1 ]; then
  if [ "$MISSING_TOOLS" -gt 0 ]; then
    say ""
    say "Tool check failed: install the missing tools above, then run setup again."
    exit 1
  fi
  say ""
  say "Tool check passed."
  exit 0
fi

install_agent_tree
install_workflow ".github/workflows/slow-code-agent.yml"
install_workflow ".github/workflows/slow-code-agent-comment.yml"
install_workflow ".forgejo/workflows/slow-code-agent.yml"

section "Files:"
say "  Target repository: $DEST"
say "  Added: $ADDED"
if [ "${#ADDED_LIST[@]}" -gt 0 ]; then
  for item in "${ADDED_LIST[@]}"; do
    say "    + $item"
  done
fi
say "  Updated: $UPDATED"
if [ "${#UPDATED_LIST[@]}" -gt 0 ]; then
  for item in "${UPDATED_LIST[@]}"; do
    say "    ~ $item"
  done
fi
say "  Kept existing data: $KEPT"
if [ "${#KEPT_LIST[@]}" -gt 0 ]; then
  for item in "${KEPT_LIST[@]}"; do
    say "    = $item"
  done
fi
say "  Already up to date: $UNCHANGED"

DOCTOR_FAILED=0
if command -v python3 >/dev/null 2>&1; then
  section "Project check (bench.py doctor):"
  if python3 "$DEST/.agent/scripts/bench.py" doctor --repo-root "$DEST" --config "$DEST/.agent/config.json"; then
    DOCTOR_FAILED=0
  else
    DOCTOR_FAILED=1
  fi
else
  say ""
  say "  Skipped bench.py doctor because python3 is not installed."
fi

say ""
if [ "$MISSING_TOOLS" -gt 0 ]; then
  say "Files were installed, but $MISSING_TOOLS required tool(s) are missing. Install them before running the agent."
  if [ "$DOCTOR_FAILED" -ne 0 ]; then
    say "The project check (bench.py doctor) also failed. Review the errors above, then run python3 .agent/scripts/bench.py doctor."
  fi
  exit 1
fi
if [ "$DOCTOR_FAILED" -ne 0 ]; then
  say "Files were installed, but the project check (bench.py doctor) failed. Fix the errors above, then run python3 .agent/scripts/bench.py doctor."
  exit 1
fi
if [ "$WARNINGS" -gt 0 ]; then
  say "Setup complete with $WARNINGS warning(s). Review them above."
  exit 0
fi
say "Setup complete. Commit the .agent and workflow files, configure targets in .agent/config.json, and run the benchmark workflow."

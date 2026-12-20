#!/usr/bin/env bash
# Automated tests for prepare-demo-repo.sh. They use small fake tools in a temporary folder.
set -euo pipefail

PACKAGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PREPARE_DEMO="$PACKAGE_DIR/prepare-demo-repo.sh"
TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/slow-code-prepare-demo-test.XXXXXX")"
OUT="$TMP_ROOT/output.log"
FAKE_BIN="$TMP_ROOT/bin"
GIT_LOG="$TMP_ROOT/git.log"
SETUP_LOG="$TMP_ROOT/setup.log"
LAST_STATUS=0

cleanup() {
  if [ -n "${TMP_ROOT:-}" ] && [ -d "$TMP_ROOT" ]; then
    rm -rf "$TMP_ROOT"
  fi
}
trap cleanup EXIT HUP INT TERM

fail() {
  printf 'test_prepare_demo_repo.sh: %s\n' "$*" >&2
  if [ -f "$OUT" ]; then
    printf '\n--- prepare-demo-repo.sh output ---\n' >&2
    sed -n '1,160p' "$OUT" >&2
  fi
  exit 1
}

# Fake git: records every call and simulates the few commands the script uses.
mkdir -p "$FAKE_BIN"
cat > "$FAKE_BIN/git" <<'SH'
#!/bin/sh
printf 'git' >> "$FAKE_GIT_LOG"
for arg in "$@"; do
  printf ' [%s]' "$arg" >> "$FAKE_GIT_LOG"
done
printf '\n' >> "$FAKE_GIT_LOG"
dir="."
while [ "$#" -gt 0 ]; do
  case "$1" in
    -C) dir="${2:-}"; shift 2 ;;
    *) break ;;
  esac
done
cmd="${1:-}"
case "$cmd" in
  init)
    if [ "${FAKE_GIT_INIT_FAIL:-0}" = "1" ]; then
      echo "git init stub failed" >&2
      exit 1
    fi
    mkdir -p "$dir/.git"
    ;;
  diff)
    exit "${FAKE_GIT_DIFF_STATUS:-1}"
    ;;
esac
exit 0
SH
chmod +x "$FAKE_BIN/git"

# Build a stub package with a small demo folder and a stub setup.sh.
make_package() {
  local pkg="$1"
  mkdir -p "$pkg/demo/bench"
  cp "$PREPARE_DEMO" "$pkg/prepare-demo-repo.sh"
  printf '# Demo\n' > "$pkg/demo/README.md"
  printf 'int main(void) { return 0; }\n' > "$pkg/demo/bench/bench_c.c"
  cat > "$pkg/setup.sh" <<'SH'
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
printf '%s\n' "$repo" >> "$SETUP_CALL_LOG"
if [ "${SETUP_FAIL:-0}" = "1" ]; then
  echo "setup stub failed" >&2
  exit 1
fi
if [ "${SETUP_CHANGES:-1}" = "1" ]; then
  mkdir -p "$repo/.agent" "$repo/.github/workflows" "$repo/.forgejo/workflows"
  : > "$repo/.agent/config.json"
  : > "$repo/.github/workflows/slow-code-agent.yml"
  : > "$repo/.forgejo/workflows/slow-code-agent.yml"
fi
echo "Setup stub completed."
SH
  chmod +x "$pkg/setup.sh" "$pkg/prepare-demo-repo.sh"
}

run_prepare() {
  local pkg="$1"
  local label="$2"
  shift 2
  OUT="$TMP_ROOT/$label.log"
  GIT_LOG="$TMP_ROOT/$label.git.log"
  SETUP_LOG="$TMP_ROOT/$label.setup.log"
  : > "$GIT_LOG"
  : > "$SETUP_LOG"
  set +e
  env PATH="$FAKE_BIN:$PATH" \
    FAKE_GIT_LOG="$GIT_LOG" \
    SETUP_CALL_LOG="$SETUP_LOG" \
    bash "$pkg/prepare-demo-repo.sh" "$@" >"$OUT" 2>&1
  LAST_STATUS=$?
  set -e
}

PKG="$TMP_ROOT/package"
make_package "$PKG"

printf 'prepare-demo-repo.sh tests (temporary folder: %s)\n' "$TMP_ROOT"

# Success: copies the demo, commits it, runs setup and commits the installed files.
repo="$TMP_ROOT/success-repo"
run_prepare "$PKG" success "$repo"
if [ "$LAST_STATUS" -ne 0 ]; then
  fail "success case exited with code $LAST_STATUS"
fi
for expected in \
  "Demo repository is ready: $repo" \
  "git remote add origin https://github.com/<owner>/<repo>.git" \
  "Settings > Secrets and variables > Actions > New repository secret" \
  "Settings > Actions > Secrets, click Add Secret," \
  "use the exact name CODEBUFF_API_KEY with your Freebuff/Codebuff API key, and save." \
  "choose the run or click Run workflow again, and rerun it." \
  "Choose main, set convert to top, and click Run workflow."; do
  if ! grep -Fq -- "$expected" "$OUT"; then
    fail "success case is missing output: $expected"
  fi
done
if [ ! -f "$repo/README.md" ] || [ ! -f "$repo/bench/bench_c.c" ] || [ ! -f "$repo/.agent/config.json" ]; then
  fail "success case did not copy the demo or keep the installed files"
fi
if ! grep -Fxq "$repo" "$SETUP_LOG"; then
  fail "success case did not run setup.sh with --repo <repository>"
fi
for expected in \
  "[init] [--quiet] [--initial-branch=main]" \
  "[commit] [--quiet] [-m] [Add demo benchmark]" \
  "[add] [.agent] [.github] [.forgejo]" \
  "[commit] [--quiet] [-m] [Install slow-code benchmark agent]"; do
  if ! grep -Fq -- "$expected" "$GIT_LOG"; then
    fail "success case is missing git call: $expected"
  fi
done
echo "  [ok]   success copies the demo, runs setup and commits both commits"

# No installed changes: the script skips the second commit.
repo="$TMP_ROOT/no-changes-repo"
SETUP_CHANGES=0 FAKE_GIT_DIFF_STATUS=0 run_prepare "$PKG" no-changes "$repo"
if [ "$LAST_STATUS" -ne 0 ]; then
  fail "no-changes case exited with code $LAST_STATUS"
fi
if ! grep -Fq "[Add demo benchmark]" "$GIT_LOG"; then
  fail "no-changes case did not make the initial commit"
fi
if grep -Fq "Install slow-code benchmark agent" "$GIT_LOG"; then
  fail "no-changes case made a second commit without installed changes"
fi
if ! grep -Fq "Demo repository is ready: $repo" "$OUT"; then
  fail "no-changes case did not report the ready repository"
fi
echo "  [ok]   no installed changes skips the second commit"

# Setup failure: the script exits 1, keeps the repository and reports where it is.
repo="$TMP_ROOT/setup-fail-repo"
SETUP_FAIL=1 run_prepare "$PKG" setup-fail "$repo"
if [ "$LAST_STATUS" -ne 1 ]; then
  fail "setup failure case should exit with code 1, got $LAST_STATUS"
fi
if ! grep -Fq "prepare-demo-repo.sh: setup.sh failed. The repository remains at: $repo" "$OUT"; then
  fail "setup failure case did not report the kept repository"
fi
if [ ! -d "$repo" ]; then
  fail "setup failure case removed the repository"
fi
if grep -Fq "Install slow-code benchmark agent" "$GIT_LOG"; then
  fail "setup failure case made the install commit"
fi
echo "  [ok]   setup failure exits 1 and keeps the repository"

# Existing path: the script refuses to overwrite it before any work.
repo="$TMP_ROOT/existing-repo"
mkdir -p "$repo"
run_prepare "$PKG" existing "$repo"
if [ "$LAST_STATUS" -ne 1 ]; then
  fail "existing path case should exit with code 1, got $LAST_STATUS"
fi
if ! grep -Fq "prepare-demo-repo.sh: path already exists: $repo" "$OUT"; then
  fail "existing path case did not report the existing path"
fi
if [ -s "$GIT_LOG" ]; then
  fail "existing path case ran git"
fi
echo "  [ok]   existing path is rejected before any work"

# Missing demo folder: the script exits 1 with a clear message.
no_demo_pkg="$TMP_ROOT/no-demo-package"
mkdir -p "$no_demo_pkg"
cp "$PREPARE_DEMO" "$no_demo_pkg/prepare-demo-repo.sh"
run_prepare "$no_demo_pkg" missing-demo "$TMP_ROOT/missing-demo-repo"
if [ "$LAST_STATUS" -ne 1 ]; then
  fail "missing demo case should exit with code 1, got $LAST_STATUS"
fi
if ! grep -Fq "prepare-demo-repo.sh: demo folder not found:" "$OUT"; then
  fail "missing demo case did not report the missing demo folder"
fi
echo "  [ok]   missing demo folder exits 1"

# Missing setup script: the script exits 1 with a clear message.
no_setup_pkg="$TMP_ROOT/no-setup-package"
mkdir -p "$no_setup_pkg/demo"
cp "$PREPARE_DEMO" "$no_setup_pkg/prepare-demo-repo.sh"
run_prepare "$no_setup_pkg" missing-setup "$TMP_ROOT/missing-setup-repo"
if [ "$LAST_STATUS" -ne 1 ]; then
  fail "missing setup case should exit with code 1, got $LAST_STATUS"
fi
if ! grep -Fq "prepare-demo-repo.sh: setup.sh not found:" "$OUT"; then
  fail "missing setup case did not report the missing setup script"
fi
echo "  [ok]   missing setup.sh exits 1"

# Unknown option and help.
run_prepare "$PKG" unknown-option --bad
if [ "$LAST_STATUS" -ne 2 ] || ! grep -Fq "prepare-demo-repo.sh: unknown option: --bad" "$OUT"; then
  fail "unknown option was not rejected with exit code 2"
fi
run_prepare "$PKG" help --help
if [ "$LAST_STATUS" -ne 0 ] || ! grep -Fq "Usage: ./prepare-demo-repo.sh [REPOSITORY_PATH]" "$OUT"; then
  fail "--help did not print the usage and exit 0"
fi
echo "  [ok]   unknown option exits 2 and --help prints usage"

printf '\nprepare-demo-repo.sh tests passed: 7 cases.\n'

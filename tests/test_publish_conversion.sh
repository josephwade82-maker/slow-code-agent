#!/usr/bin/env bash
# Tests for .agent/ci/publish-conversion.sh using temporary local git repositories.
set -euo pipefail

PACKAGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HELPER="$PACKAGE_DIR/.agent/ci/publish-conversion.sh"
TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/slow-code-publish-test.XXXXXX")"
OUT="$TMP_ROOT/output.txt"
FAKE_BIN="$TMP_ROOT/bin"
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
    printf '    Output from publish-conversion.sh:\n'
    sed -n '1,80p' "$OUT" | sed 's/^/      /'
  fi
}

mkdir -p "$FAKE_BIN"
cat > "$FAKE_BIN/node" <<'TOOL'
#!/bin/sh
{
  printf 'args: %s\n' "$*"
  printf 'repo=%s\n' "${REPOSITORY:-}"
} >> "$FAKE_NODE_LOG"
if [ "${FAKE_NODE_FAIL:-0}" = "1" ]; then
  exit 1
fi
exit 0
TOOL
chmod +x "$FAKE_BIN/node"

make_repo() {
  local case_dir="$1"
  mkdir -p "$case_dir/repo/.agent" "$case_dir/bin"
  git -C "$case_dir/repo" init --quiet --initial-branch=main
  git -C "$case_dir/repo" config user.name "Test User"
  git -C "$case_dir/repo" config user.email "test@example.invalid"
  printf '# Agent README\n' > "$case_dir/repo/.agent/README.md"
  printf 'int product;\n' > "$case_dir/repo/product.c"
  git -C "$case_dir/repo" add .
  git -C "$case_dir/repo" commit --quiet -m "Baseline"
  git init --quiet --bare "$case_dir/remote.git"
  git -C "$case_dir/repo" remote add origin "$case_dir/remote.git"
  git -C "$case_dir/repo" push --quiet -u origin main
}

run_helper() {
  local log="$1"
  local repo="$2"
  shift 2
  : > "$log"
  set +e
  (cd "$repo" && env \
    -u REMOTE_URL \
    -u GITHUB_SERVER_URL \
    -u GITHUB_REPOSITORY \
    -u FORGEJO_REPOSITORY \
    -u GITHUB_TOKEN \
    -u FORGEJO_TOKEN \
    "PATH=$FAKE_BIN:$PATH" \
    "FAKE_NODE_LOG=$log" \
    "$@" \
    bash "$HELPER") >"$OUT" 2>&1
  LAST_RC=$?
  set -e
  return 0
}

printf 'publish-conversion.sh tests (temporary folder: %s)\n' "$TMP_ROOT"

# Invalid provider is rejected before any git work.
INVALID="$TMP_ROOT/invalid"
mkdir -p "$INVALID"
run_helper "$TMP_ROOT/invalid.log" "$INVALID" \
  PROVIDER=gitlab TOKEN=test-token BASE=main REPOSITORY=owner/repo CONVERT_REQUEST=top
if [ "$LAST_RC" -eq 1 ] && grep -Fq "PROVIDER must be github or forgejo" "$OUT"; then
  pass "invalid provider is rejected"
else
  fail "invalid provider is rejected"
fi

# Success path commits, pushes and calls open-pr.mjs with the expected arguments.
SUCCESS="$TMP_ROOT/success"
make_repo "$SUCCESS"
printf 'int product = 1;\n' >> "$SUCCESS/repo/product.c"
SUCCESS_LOG="$TMP_ROOT/success-node.log"
run_helper "$SUCCESS_LOG" "$SUCCESS/repo" \
  PROVIDER=github TOKEN=test-token BASE=main REPOSITORY=owner/repo \
  CONVERT_REQUEST=$'top\nline' GITHUB_RUN_ID=42 GITHUB_RUN_ATTEMPT=2
if [ "$LAST_RC" -eq 0 ] \
  && [ "$(git -C "$SUCCESS/repo" log -1 --format=%s)" = "feat(agent): convert slow code to Rust" ] \
  && [ "$(git -C "$SUCCESS/repo" log -1 --format=%ae)" = "slow-code-agent[bot]@users.noreply.github.com" ] \
  && git -C "$SUCCESS/remote.git" branch --format='%(refname:short)' | grep -q '^agent/rust-convert-42-2-' \
  && grep -Fq "args: .agent/ci/open-pr.mjs --provider github --base main --head agent/rust-convert-42-2-" "$SUCCESS_LOG" \
  && grep -Fq -- "--title Convert slow code to Rust: top line --body-file .agent/out/convert-summary.md" "$SUCCESS_LOG" \
  && grep -Fq "repo=owner/repo" "$SUCCESS_LOG"; then
  pass "GitHub success commits, pushes and calls open-pr.mjs"
else
  fail "GitHub success commits, pushes and calls open-pr.mjs"
fi

# Protected agent files are refused even when listed as product changes.
PROTECTED="$TMP_ROOT/protected"
make_repo "$PROTECTED"
printf 'changed\n' >> "$PROTECTED/repo/.agent/README.md"
printf 'int product = 1;\n' >> "$PROTECTED/repo/product.c"
run_helper "$TMP_ROOT/protected-node.log" "$PROTECTED/repo" \
  PROVIDER=github TOKEN=test-token BASE=main REPOSITORY=owner/repo CONVERT_REQUEST=top
if [ "$LAST_RC" -eq 1 ] \
  && grep -Fq "Refusing to commit changes to agent automation files" "$OUT" \
  && grep -Fq ".agent/README.md" "$OUT" \
  && [ "$(git -C "$PROTECTED/repo" log -1 --format=%s)" = "Baseline" ] \
  && [ "$(git -C "$PROTECTED/remote.git" branch --format='%(refname:short)' | wc -l)" -eq 1 ]; then
  pass "protected agent files are refused before commit or push"
else
  fail "protected agent files are refused before commit or push"
fi

# Renaming a protected file out of .agent/ is refused too.
RENAMED="$TMP_ROOT/renamed"
make_repo "$RENAMED"
git -C "$RENAMED/repo" mv .agent/README.md README.md
run_helper "$TMP_ROOT/renamed-node.log" "$RENAMED/repo" \
  PROVIDER=github TOKEN=test-token BASE=main REPOSITORY=owner/repo CONVERT_REQUEST=top
if [ "$LAST_RC" -eq 1 ] \
  && grep -Fq "Refusing to commit changes to agent automation files" "$OUT" \
  && grep -Fq ".agent/README.md" "$OUT" \
  && [ "$(git -C "$RENAMED/repo" log -1 --format=%s)" = "Baseline" ] \
  && [ "$(git -C "$RENAMED/remote.git" branch --format='%(refname:short)' | wc -l)" -eq 1 ]; then
  pass "a renamed protected agent file is refused before commit or push"
else
  fail "a renamed protected agent file is refused before commit or push"
fi

# A repository hook left by the agent must not block the trusted commit.
HOOKED="$TMP_ROOT/hooked"
make_repo "$HOOKED"
printf 'int product = 1;\n' >> "$HOOKED/repo/product.c"
printf '#!/bin/sh\nexit 1\n' > "$HOOKED/repo/.git/hooks/pre-commit"
chmod +x "$HOOKED/repo/.git/hooks/pre-commit"
run_helper "$TMP_ROOT/hooked-node.log" "$HOOKED/repo" \
  PROVIDER=github TOKEN=test-token BASE=main REPOSITORY=owner/repo CONVERT_REQUEST=top
if [ "$LAST_RC" -eq 0 ] \
  && [ "$(git -C "$HOOKED/repo" log -1 --format=%s)" = "feat(agent): convert slow code to Rust" ]; then
  pass "repository hooks are ignored during the trusted commit"
else
  fail "repository hooks are ignored during the trusted commit"
fi

# The trusted remote URL replaces one the agent may have changed.
REMOTE="$TMP_ROOT/remote-url"
make_repo "$REMOTE"
printf 'int product = 1;\n' >> "$REMOTE/repo/product.c"
git -C "$REMOTE/repo" remote set-url origin "$REMOTE/wrong.git"
run_helper "$TMP_ROOT/remote-url-node.log" "$REMOTE/repo" \
  PROVIDER=github TOKEN=test-token BASE=main REPOSITORY=owner/repo \
  CONVERT_REQUEST=top REMOTE_URL="$REMOTE/remote.git" \
  GITHUB_RUN_ID=9 GITHUB_RUN_ATTEMPT=1
if [ "$LAST_RC" -eq 0 ] \
  && [ "$(git -C "$REMOTE/repo" remote get-url origin)" = "$REMOTE/remote.git" ] \
  && git -C "$REMOTE/remote.git" branch --format='%(refname:short)' | grep -q '^agent/rust-convert-9-1-'; then
  pass "REMOTE_URL restores the trusted remote before push"
else
  fail "REMOTE_URL restores the trusted remote before push"
fi

# No changes fail without pushing.
NOCHANGE="$TMP_ROOT/nochange"
make_repo "$NOCHANGE"
run_helper "$TMP_ROOT/nochange-node.log" "$NOCHANGE/repo" \
  PROVIDER=github TOKEN=test-token BASE=main REPOSITORY=owner/repo CONVERT_REQUEST=top
if [ "$LAST_RC" -eq 1 ] \
  && grep -Fq "No changes to commit." "$OUT" \
  && [ "$(git -C "$NOCHANGE/repo" log -1 --format=%s)" = "Baseline" ] \
  && [ "$(git -C "$NOCHANGE/remote.git" branch --format='%(refname:short)' | wc -l)" -eq 1 ]; then
  pass "no changes fail without pushing"
else
  fail "no changes fail without pushing"
fi

# A failed pull request deletes the pushed branch and uses the Forgejo email.
PRFAIL="$TMP_ROOT/prfail"
make_repo "$PRFAIL"
printf 'int product = 1;\n' >> "$PRFAIL/repo/product.c"
PRFAIL_LOG="$TMP_ROOT/prfail-node.log"
run_helper "$PRFAIL_LOG" "$PRFAIL/repo" \
  PROVIDER=forgejo TOKEN=test-token BASE=main REPOSITORY=owner/repo \
  CONVERT_REQUEST=top GITHUB_RUN_ID=7 GITHUB_RUN_ATTEMPT=1 FAKE_NODE_FAIL=1
if [ "$LAST_RC" -eq 1 ] \
  && grep -Fq "args: .agent/ci/open-pr.mjs --provider forgejo" "$PRFAIL_LOG" \
  && grep -Fq "Opening the pull request failed. Deleting the pushed branch" "$OUT" \
  && [ "$(git -C "$PRFAIL/repo" log -1 --format=%ae)" = "slow-code-agent[bot]@users.noreply.local" ] \
  && [ "$(git -C "$PRFAIL/remote.git" branch --format='%(refname:short)' | wc -l)" -eq 1 ]; then
  pass "failed pull request deletes the pushed branch"
else
  fail "failed pull request deletes the pushed branch"
fi

printf '\n'
if [ "$FAILED" -gt 0 ]; then
  printf 'publish-conversion.sh tests failed: %s failed, %s passed.\n' "$FAILED" "$PASSED"
  exit 1
fi
printf 'publish-conversion.sh tests passed: %s cases.\n' "$PASSED"

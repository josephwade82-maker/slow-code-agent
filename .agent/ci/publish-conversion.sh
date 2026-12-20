#!/usr/bin/env bash
# Commit, push and open the pull request for a verified conversion.
# Shared by the GitHub and Forgejo workflows.
set -euo pipefail

fail() {
  printf 'publish-conversion.sh: %s\n' "$*" >&2
  exit 1
}

PROVIDER="${PROVIDER:-}"
case "$PROVIDER" in
  github|forgejo)
    ;;
  *)
    fail "PROVIDER must be github or forgejo."
    ;;
esac

[ -n "${TOKEN:-}" ] || fail "TOKEN is required."
[ -n "${BASE:-}" ] || fail "BASE is required."

REPOSITORY="${REPOSITORY:-${GITHUB_REPOSITORY:-${FORGEJO_REPOSITORY:-}}}"
[ -n "$REPOSITORY" ] || fail "REPOSITORY is required."
export TOKEN REPOSITORY

CONVERT_REQUEST="${CONVERT_REQUEST:-}"
GIT_NAME="${GIT_NAME:-slow-code-agent[bot]}"
if [ -z "${GIT_EMAIL:-}" ]; then
  if [ "$PROVIDER" = "github" ]; then
    GIT_EMAIL="slow-code-agent[bot]@users.noreply.github.com"
  else
    GIT_EMAIL="slow-code-agent[bot]@users.noreply.local"
  fi
fi
BRANCH="${BRANCH:-agent/rust-convert-${GITHUB_RUN_ID:-manual}-${GITHUB_RUN_ATTEMPT:-1}-$(date -u +%Y%m%d%H%M%S)}"
TITLE="Convert slow code to Rust: $(printf '%s' "$CONVERT_REQUEST" | tr '\n' ' ' | cut -c1-90)"

git_safe() {
  git -c core.hooksPath=/dev/null "$@"
}

git_auth() {
  git -c core.hooksPath=/dev/null \
    -c credential.helper= \
    -c credential.helper='!f() { echo username=x-access-token; echo "password=${TOKEN}"; }; f' \
    "$@"
}

# The conversion agent runs before this step. Restore the trusted remote URL
# and ignore any repository hooks it may have left behind.
if [ -n "${REMOTE_URL:-}" ]; then
  git_safe remote set-url origin "$REMOTE_URL"
fi

git_safe config user.name "$GIT_NAME"
git_safe config user.email "$GIT_EMAIL"
git_safe checkout -b "$BRANCH"
git_safe add -A
# Defense in depth: only product files and allowed agent config/state are committed.
# This matches convert.mjs: every .agent path is protected except config and state.
forbidden="$(git_safe diff --cached --name-only --no-renames \
  | grep -E '^(\.github/|\.forgejo/|\.agent/)' \
  | grep -vE '^\.agent/(config\.json|state/hotspots\.json|state/HOTSPOTS\.md)$' || true)"
if [ -n "$forbidden" ]; then
  echo "Refusing to commit changes to agent automation files:" >&2
  printf '%s\n' "$forbidden" >&2
  exit 1
fi
if git_safe diff --cached --quiet; then
  echo "No changes to commit."
  exit 1
fi
git_safe commit -m "feat(agent): convert slow code to Rust"
git_auth push -u origin "$BRANCH"
if ! node .agent/ci/open-pr.mjs \
  --provider "$PROVIDER" \
  --base "$BASE" \
  --head "$BRANCH" \
  --title "$TITLE" \
  --body-file .agent/out/convert-summary.md; then
  echo "Opening the pull request failed. Deleting the pushed branch $BRANCH." >&2
  git_auth push origin --delete "$BRANCH" || true
  exit 1
fi

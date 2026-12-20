#!/usr/bin/env bash
# Prepare a demo repository for a live GitHub or Forgejo conversion test.
set -euo pipefail

PACKAGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEMO_DIR="$PACKAGE_DIR/demo"
SETUP="$PACKAGE_DIR/setup.sh"

usage() {
  echo "Usage: ./prepare-demo-repo.sh [REPOSITORY_PATH]"
  echo "Copies demo/ into a new git repository at REPOSITORY_PATH (default: /tmp/slow-code-demo),"
  echo "runs setup.sh, commits the installed agent files, and prints the push, secret,"
  echo "permission and workflow steps for GitHub and Forgejo."
}

case "$#" in
  0)
    REPO_ARG="/tmp/slow-code-demo"
    ;;
  1)
    case "$1" in
      -h|--help)
        usage
        exit 0
        ;;
      -*)
        echo "prepare-demo-repo.sh: unknown option: $1" >&2
        usage >&2
        exit 2
        ;;
      *)
        REPO_ARG="$1"
        ;;
    esac
    ;;
  *)
    echo "prepare-demo-repo.sh: give only the repository path (try --help)." >&2
    exit 2
    ;;
esac

if [ -z "$REPO_ARG" ]; then
  echo "prepare-demo-repo.sh: repository path is empty." >&2
  exit 1
fi
if [ ! -d "$DEMO_DIR" ]; then
  echo "prepare-demo-repo.sh: demo folder not found: $DEMO_DIR" >&2
  exit 1
fi
if [ ! -f "$SETUP" ]; then
  echo "prepare-demo-repo.sh: setup.sh not found: $SETUP" >&2
  exit 1
fi
if ! command -v git >/dev/null 2>&1; then
  echo "prepare-demo-repo.sh: git is not installed." >&2
  exit 1
fi
if [ -e "$REPO_ARG" ]; then
  echo "prepare-demo-repo.sh: path already exists: $REPO_ARG" >&2
  echo "Choose a new path, for example: ./prepare-demo-repo.sh /tmp/slow-code-demo-2" >&2
  exit 1
fi

mkdir -p "$(dirname "$REPO_ARG")"
cp -R "$DEMO_DIR" "$REPO_ARG"
REPO="$(cd "$REPO_ARG" && pwd -P)"
git -C "$REPO" init --quiet --initial-branch=main
git -C "$REPO" config user.name "Slow-code demo"
git -C "$REPO" config user.email "slow-code-demo@example.invalid"
git -C "$REPO" add .
git -C "$REPO" commit --quiet -m "Add demo benchmark"

echo
echo "== Run setup.sh =="
if ! bash "$SETUP" --repo "$REPO"; then
  echo "prepare-demo-repo.sh: setup.sh failed. The repository remains at: $REPO" >&2
  exit 1
fi

git -C "$REPO" add .agent .github .forgejo
if ! git -C "$REPO" diff --cached --quiet; then
  git -C "$REPO" commit --quiet -m "Install slow-code benchmark agent"
fi

printf '\nDemo repository is ready: %s\n' "$REPO"
printf 'The demo and installed agent files are committed on branch main.\n'
printf 'Use a new disposable test repository. Choose GitHub or Forgejo below.\n\n'
printf 'Start from the repository folder:\n'
printf '  cd %q\n\n' "$REPO"
cat <<'STEPS'
GitHub:
  git remote add origin https://github.com/<owner>/<repo>.git
  git push -u origin main
  1. In GitHub, open Settings > Secrets and variables > Actions > New repository secret.
     Add CODEBUFF_API_KEY with your Freebuff/Codebuff API key.
  2. Open Settings > Actions > General and enable
     "Allow GitHub Actions to create and approve pull requests".
  3. Wait for the "Slow-code benchmark agent" workflow on main to finish and commit
     the tracking data.
  4. Open Actions > Slow-code benchmark agent > Run workflow.
     Choose main, set convert to top, and click Run workflow.

Forgejo:
  git remote add origin https://<your-forgejo-host>/<owner>/<repo>.git
  git push -u origin main
  1. In Forgejo, open the repository Settings > Actions > Secrets, click Add Secret,
     use the exact name CODEBUFF_API_KEY with your Freebuff/Codebuff API key, and save.
     To rerun after adding the secret, open Actions > Slow-code benchmark agent,
     choose the run or click Run workflow again, and rerun it.
  2. Allow the workflow token to push branches and open pull requests.
  3. Wait for the "Slow-code benchmark agent" workflow on main to finish and commit
     the tracking data.
  4. Open Actions > Slow-code benchmark agent > Run workflow.
     Choose main, set convert to top, and click Run workflow.

After the test, close the pull request without merging it, delete the agent/rust-convert-...
branch, and clean up the tracking commits. See .agent/README.md for details.
STEPS

# Slow-code benchmark agent (C / C++ / Objective-C / Objective-C++)

[![Package checks](https://github.com/josephwade82-maker/slow-code-agent/actions/workflows/package-tests.yml/badge.svg)](https://github.com/josephwade82-maker/slow-code-agent/actions/workflows/package-tests.yml)

The **Package checks** badge shows the latest result of the `Package checks` workflow in `.github/workflows/package-tests.yml`. It turns green when the package tests and demo checks pass, and red when any of them fail. Click the badge to open the workflow runs.

This package benchmarks C, C++, Objective-C and Objective-C++ code, records the slowest functions across runs, and converts selected hotspots to Rust when a user asks for it.

It has two parts:

- **Deterministic benchmark tracker** (`scripts/bench.py`): compiles targets with `-pg -g`, runs them, reads `gprof` output, and updates `.agent/state/hotspots.json` and `.agent/state/HOTSPOTS.md`. It runs in CI without an API key and without AI cost.
- **Freebuff agent** (`agents/cpp-rust-benchmarker.ts` + `ci/convert.mjs`): reads the registry, plans and performs a safe Rust conversion when requested. It runs the conversion's test commands and a fresh benchmark with a trusted copy of `bench.py`, requires every target to build and run, and marks only verified conversions. CI then opens a pull request.

New here? Follow [Try the demo project](#try-the-demo-project) to run one small C, C++, Objective-C and Objective-C++ sample before you configure real targets.

The agent package lives in `.agent/` (singular). Freebuff's normal project loader reads `.agents/` (plural), so the CI runner loads `.agent/agents` explicitly instead of moving the agent.

## Files

| Path | Purpose |
| --- | --- |
| `pre-use-check.sh` (package root) | One-command pre-use check: runs the setup self-test, benchmark tests, comment tests, conversion tests, open pull request tests, publish conversion tests, setup script tests, run-demo script tests, verify-demo script tests, prepare-demo-repo script tests, workflow checks and README link checks without changing a real repository. |
| `setup.sh` (package root; installed as `.agent/setup.sh`) | Copies the agent and workflow files into an existing repository, checks the required tools, and has `--self-test` and `--self-check` modes. |
| `run-demo.sh` (package root) | Short one-step demo check: copies `demo/` into a temporary git repository, then runs setup, tool check, sample tests, tracker, report check and the tracking-only gate. It removes the temporary repository on exit. With `--preview-comment` (and optional `--top N`), it also prints the compact pull request comment for the demo report without a token or mock server. |
| `verify-demo.sh` (package root) | Full local check: copies `demo/` into a temporary git repository, then runs setup, doctor, tracker, report, both regression gate modes (enabled pass, controlled failure, tracking-only), demo tests, `pre-use-check.sh` (package tests and the setup self-test) and the demo end-to-end test. The gate check restores the baseline. |
| `prepare-demo-repo.sh` (package root) | Live test helper: copies `demo/` into a new git repository, runs setup, commits the installed files, and prints the push, secret, permission and workflow steps for GitHub and Forgejo. |
| `.agent/agents/cpp-rust-benchmarker.ts` | Freebuff custom agent definition and conversion rules. |
| `.agent/config.json` | Benchmark targets, flags, thresholds and discovery settings. |
| `.agent/scripts/bench.py` | Check setup (`doctor`), build, profile, parse, track, gate, select and mark hotspots. Python 3.9+, standard library only. |
| `.agent/scripts/measure-baseline.py` | Measure run-to-run timing noise for one target without changing the registry or report. Python 3.9+, standard library only. |
| `.agent/state/hotspots.json` | Hotspot registry with scores, history, regressions and conversion status. Commit this file. |
| `.agent/state/HOTSPOTS.md` | Human-readable report generated from the registry. Commit this file. |
| `.agent/ci/convert.mjs` | Headless Freebuff run for a conversion request, with post-run validation. |
| `.agent/ci/publish-conversion.sh` | Shared conversion helper: creates the conversion branch, checks protected files, commits, pushes and opens the pull request for GitHub or Forgejo workflows. |
| `.agent/ci/open-pr.mjs` | Opens the pull request on GitHub or Forgejo through the REST API. |
| `.agent/ci/comment-pr.mjs` | Posts or updates the sticky slowest-code table comment on a pull request. Used by the GitHub trusted comment workflow; supports GitHub and Forgejo APIs for manual use. Supports full and compact comment modes. |
| `.agent/ci/sanitize-markdown.mjs` | Sanitizes report text before it enters a job summary or pull request comment. Shared by the comment helper and the benchmark workflows. |
| `.agent/ci/package.json`, `package-lock.json` | Pinned `@codebuff/sdk` dependency (the headless SDK is still named Codebuff). |
| `.github/workflows/slow-code-agent.yml` | GitHub Actions workflow: benchmark on PR/push, artifact upload, conversion on manual dispatch. PR comments use the trusted follow-up workflow below. |
| `.github/workflows/slow-code-agent-comment.yml` | Trusted GitHub follow-up that posts the PR comment for all pull requests from the benchmark artifact. It never runs PR code. |
| `.github/workflows/package-tests.yml` | Package CI: runs the Python tests, Node tests, publish conversion, setup, run-demo, verify-demo and prepare-demo-repo script tests, `setup.sh --self-test`, the demo end-to-end test and `setup.sh --self-check` (which runs `verify-demo.sh`) on every pull request, every push to `main` and manual dispatch. `setup.sh` does not copy this workflow into target repositories. |
| `.forgejo/workflows/slow-code-agent.yml` | Forgejo Actions workflow: benchmark on PR/push, report in the job summary and uploaded artifact, conversion on manual dispatch. It does not post PR comments; see the Forgejo limitation under Benchmark job. |
| `demo/` | Small C, C++, Objective-C and Objective-C++ demo project with tests for checking setup, tracking, reports and a conversion request before using a real repository. |
| `tests/` | Automated package tests for `bench.py`, workflow checks, PR comments, conversion safeguards, setup and the demo end-to-end flow. These stay in the package and are not copied by `setup.sh`. |

The agent and its state are inside `.agent/`. The workflow files must be in `.github/workflows/` and `.forgejo/workflows/` because GitHub and Forgejo only read workflows from those paths.

## Requirements

- Linux CI runner (the included workflows use Ubuntu via `ubuntu-latest` or `node:24-bookworm`).
- `python3` 3.9 or newer.
- `gcc`, `g++`, `binutils` (`gprof`, `c++filt`). `gobjc` is needed for Objective-C (`.m`) targets and `gobjc++` for Objective-C++ (`.mm`) targets.
- Rust toolchain (`rustc`, `cargo`) for conversions. The conversion job and the package checks workflow install it with rustup when it is missing. The benchmark job does not need Rust.
- Node.js 22 or newer for conversions, package checks and the CI comment helper. The GitHub package checks, conversion and comment jobs set up Node.js 22. The Forgejo jobs use the `node:24-bookworm` container, which includes Node.js.
- A Freebuff/Codebuff API key for conversions only. The package checks workflow and the benchmark jobs do not use this secret.

Ubuntu packages:

```bash
sudo apt-get update
sudo apt-get install --yes --no-install-recommends gcc g++ gobjc gobjc++ binutils
```

On macOS, use a compiler and `gprof` that support `-pg`. The included CI workflows target Linux.

## Install with the setup script

Run the script from the package folder (the folder that contains `.agent/`, `.github/`, `.forgejo/` and `setup.sh`):

```bash
chmod +x setup.sh
./setup.sh --repo /path/to/your/repository
```

You can also call `/path/to/package/setup.sh` from inside the target repository without `--repo`; the default target is the current directory. A single positional path works too: `./setup.sh /path/to/your/repository`. The target must be the root folder of a git repository. `setup.sh` refuses a subfolder because the workflow files must be at the repository root.

The script does these things:

1. Checks the required tools and prints install hints for anything missing. It checks Python 3.9+, `git`, Node.js 22+, `npm`, `rustc` and `cargo`. It compiles and links small `-pg` probes with `gcc` and `g++` for C and C++, and checks Objective-C and Objective-C++ support as warnings. It checks that `gprof` and `c++filt` actually run, and warns when Objective-C, Objective-C++ or an API key is missing. A broken required tool fails the check instead of passing on its name alone.
2. Checks that every shipped runtime file exists in the package before copying.
3. Copies `.agent/` and all workflow files into the target repository. It also copies itself to `.agent/setup.sh` so the target can check tools later.
4. Reports which files were added, updated, kept or already up to date.
5. Runs `python3 .agent/scripts/bench.py doctor` in the target repository. This checks the compiler probes, `gprof`, config and benchmark targets. If it fails, the files remain installed but the script exits with code 1 and prints how to run the doctor again.

On a first install, the script adds all files. On a later run it keeps the existing `.agent/config.json`, `.agent/state/hotspots.json`, `.agent/state/HOTSPOTS.md` and `.agent/.gitignore`, and adds them if they are missing. Other managed files, `.agent/setup.sh` and the workflows are updated to the package version.

The script exits with code 1 when a required tool is missing or when the project check fails. It still copies the files, so you can install tools or fix the project setup and run it again. A missing API key, `gobjc` or `gobjc++` is a warning, not a failure. `bench.py doctor` still fails when a configured target needs the missing Objective-C compiler.

Check tools without copying files:

```bash
# From the package folder:
./setup.sh --check

# From an installed repository:
./.agent/setup.sh --check
```

`--check` only checks the tools. It does not copy files or run the project `bench.py doctor` check.

Set `CODEBUFF_API_KEY` (or `FREEBUFF_API_KEY`) in your shell to silence the API key warning. CI conversion jobs read only the `CODEBUFF_API_KEY` repository secret.

### Setup troubleshooting

- **Required tool is missing or broken:** setup prints `[missing]`, `cannot run` or `too old`. Install the tool from [Requirements](#requirements), then run:

  ```bash
  ./setup.sh --check
  ./setup.sh --repo /path/to/your/repository
  ```

  In an installed repository, run `./.agent/setup.sh --check` to check tools again.
- **Project check failed:** setup prints `Files were installed, but the project check (bench.py doctor) failed.` Fix the compiler, `gprof`, config or target error shown above, then run:

  ```bash
  cd /path/to/your/repository
  python3 .agent/scripts/bench.py doctor
  ```

  Rerun `./setup.sh --repo /path/to/your/repository` from the package folder after you change tools, package files or target config.
- **Missing package file:** setup prints `Package file is missing` and exits before copying. Run the script from the full package folder, then rerun `./setup.sh --repo /path/to/your/repository`.
- **Target repository rejected:** setup needs an existing git repository root, not a subfolder. Go to the repository root (or run `git init`), then rerun `./setup.sh --repo /path/to/your/repository`.
- **API key or Objective-C warning:** set `CODEBUFF_API_KEY` in your shell or install `gobjc` or `gobjc++`, then rerun `./setup.sh --repo /path/to/your/repository`. The installed config and state files are kept.
- **Local package check fails:** run `./setup.sh --self-check` or `./verify-demo.sh --keep` from the package folder. Read the first error, fix it, then rerun the same command.

### Pre-use check

Run this one command from the package folder before you use the package on a real repository:

```bash
./pre-use-check.sh
```

It runs the setup self-test, the benchmark tests (`tests/test_bench.py`), the comment tests (`tests/test_comment_pr.mjs`), the conversion tests (`tests/test_convert.mjs`), the open pull request tests (`tests/test_open_pr.mjs`), the publish conversion tests (`tests/test_publish_conversion.sh`), the setup script tests (`tests/test_setup.sh`), the run-demo script tests (`tests/test_run_demo.sh`), the verify-demo script tests (`tests/test_verify_demo.sh`), the prepare-demo-repo script tests (`tests/test_prepare_demo_repo.sh`), the workflow checks (`tests/test_workflows.py`) and the README link checks (`tests/test_readme_links.py`). It needs Python 3.9+, Node.js 22+ and git. The conversion integration test also uses `gcc` and `gprof` and is skipped when they are missing. It does not need an API key or network access, and it does not change a real repository. It exits with code 0 only when all twelve checks pass.

For the full demo run with real compilers, use `./setup.sh --self-check` or `./verify-demo.sh`.

### Test setup.sh before using a real repository

Run the setup self-test from the package folder:

```bash
./setup.sh --self-test
```

It works in a temporary folder and uses small fake tools, so it does not need compilers or Rust and does not change a real repository. It checks:

- A fresh install adds the agent, scripts and workflow files and runs `bench.py doctor` successfully.
- A second install keeps existing config and state data, updates changed managed files, and runs `bench.py doctor` again.
- An install into a project with no benchmark targets runs `doctor` and exits with code 1.
- `--check` passes with working tools, for both the package script and the installed `.agent/setup.sh`.
- `--check` fails for a broken `gprof`, a broken `c++filt`, and a C compiler that cannot link a `-pg` probe.
- An install with a broken tool still copies the files and exits with code 1.

It exits with code 0 when all cases pass and code 1 when any case fails. It deletes the temporary folder when it finishes. The self-test also checks that `--self-check` rejects an incomplete package and runs the demo verifier when the package files are present. It also runs `run-demo.sh` against a small stub package, checks all seven step headings and the final pass line, and confirms the temporary repository is removed.

### Check the demo and package end to end

Run this from the full package folder to validate the shipped demo project and package files without a GitHub or Forgejo account:

```bash
./setup.sh --self-check
```

It runs `./verify-demo.sh` locally, which also runs `./run-demo.sh` through `tests/test_demo_e2e.sh`: setup, doctor, tracker, report, the regression gate, the gate failure and restore, demo tests, all package tests and the setup self-test. The demo runs in temporary git repositories, so it does not touch a real repository or contact GitHub or Forgejo. This needs the real tools from [Requirements](#requirements) and the full package folder, including `demo/`, `tests/`, `run-demo.sh`, `pre-use-check.sh`, `verify-demo.sh` and `prepare-demo-repo.sh`. To keep the temporary repository for inspection, run `./verify-demo.sh --keep` instead.

### Manual install

If you prefer to copy files by hand:

1. Copy `.agent/`, `.github/workflows/slow-code-agent.yml`, `.github/workflows/slow-code-agent-comment.yml` and `.forgejo/workflows/slow-code-agent.yml` into the repository. Commit them.
2. Add the `CODEBUFF_API_KEY` repository secret. The SDK package is `@codebuff/sdk`; create a key at <https://www.codebuff.com/api-keys>. CI conversion jobs read only the `CODEBUFF_API_KEY` secret. `FREEBUFF_API_KEY` works only in a local shell. The benchmark job does not use this secret.
3. Make sure the workflow token can write repository contents and open pull requests. The GitHub conversion job sets `contents: write` and `pull-requests: write`; the benchmark job has read-only access. On GitHub, also enable **Settings > Actions > General > “Allow GitHub Actions to create and approve pull requests”**. Without this setting, GitHub rejects PR creation by `GITHUB_TOKEN`. For Forgejo, the automatic workflow token must be allowed to push the conversion branch and create pull requests.
4. Choose your benchmark targets (next section). Then run the workflow once, or run `python3 .agent/scripts/bench.py run` locally.

If your default branch is not `main`, change the `push.branches` list in both benchmark workflows (`slow-code-agent.yml` on GitHub and Forgejo).

## Try the demo project

Run `./verify-demo.sh` for a one-command check of this package with the demo project.

`demo/` contains a small standalone project with one C, one C++, one Objective-C and one Objective-C++ benchmark sample, plus tests. The samples have `main()` under `bench/`, so the default automatic target discovery finds all four. You do not need to configure targets first. The setup script does not copy the demo into a target repository.

For a short one-step check, run `./run-demo.sh` from the package folder. It copies `demo/` into a temporary git repository and runs setup, tool check, sample tests, tracker, report check and the tracking-only gate. It removes the temporary repository when it exits. Add `--preview-comment` (and optional `--top N`) to also print the compact pull request comment from the fresh demo report.

For a deeper one-command check, run `./verify-demo.sh` from the package folder. It copies `demo/` into a temporary git repository and runs setup, doctor, tracker, report, a real regression gate check, demo tests, `pre-use-check.sh` and the demo end-to-end test. The gate check verifies an enabled-gate pass on the clean baseline, raises the `slow_c` workload, verifies the failed gate output, exit code 1 and failed report, then restores the baseline and verifies tracking-only mode. It removes the temporary repository on success. Failed runs keep it for inspection. Use `./verify-demo.sh --keep` to keep it and a copy of the failed gate report after a passing run too.

To prepare a repository for a live GitHub or Forgejo conversion test, run `./prepare-demo-repo.sh` from the package folder. You can pass another new path: `./prepare-demo-repo.sh /tmp/my-demo-repo`. It copies `demo/` into a new git repository, runs setup, commits the installed agent files, and prints the exact push, secret, permission and workflow steps for GitHub and Forgejo. It does not push or contact either service.

Or run these steps by hand from the package folder (the folder that contains `setup.sh`, `.agent/`, `.github/`, `.forgejo/` and `demo/`):

```bash
# 1. Make a temporary git repository from the demo files.
rm -rf /tmp/slow-code-demo
cp -R demo /tmp/slow-code-demo
cd /tmp/slow-code-demo
git init
git checkout -b main
git add .
git commit -m "Add demo benchmark"

# 2. Install the agent into the demo repository.
cd /path/to/package
./setup.sh --repo /tmp/slow-code-demo

# 3. Check tools, run the demo tests, and run the tracker and report.
cd /tmp/slow-code-demo
python3 .agent/scripts/bench.py doctor
sh tests/run_tests.sh
python3 .agent/scripts/bench.py run --repo-root .
python3 .agent/scripts/bench.py list --repo-root .
```

`bench.py run` builds, runs and profiles all four samples, then writes `.agent/state/hotspots.json` and `.agent/state/HOTSPOTS.md`. You should see `slow_c`, `slow_cpp`, `slow_objc` and `slow_objcpp` in the report. You can also run `python3 .agent/scripts/bench.py gate` to check the regression gate; it stays in tracking-only mode until you set `regression_gate` to `true` in `.agent/config.json`.

If `setup.sh` reports missing tools, install them from [Requirements](#requirements) and run it again. The Objective-C sample needs `gobjc` and the Objective-C++ sample needs `gobjc++`; the tracker works without Rust, but a conversion needs the Rust toolchain in the CI job.

To try a conversion request:

1. Commit the installed agent files and push the repository to a test repository on GitHub or Forgejo:

```bash
git add .agent .github .forgejo
git commit -m "Install slow-code benchmark agent"
git remote add origin <your-test-repository-url>
git push -u origin main
```

2. Add the `CODEBUFF_API_KEY` repository secret and allow pull request creation. See [Manual install](#manual-install) and the [conversion job](#conversion-job-user-request-only) steps.
3. Wait for the first benchmark workflow on `main` to finish and commit the tracking state.
4. Open **Actions > Slow-code benchmark agent > Run workflow**, choose `main`, set `convert` to `top`, and start the run.
5. Check the new `agent/rust-convert-...` branch and pull request for the Rust change, tests and benchmark summary.
6. Clean up the test after you finish. Close the pull request without merging it, delete the `agent/rust-convert-...` branch, and remove the tracking commits on `main`. The benchmark workflow commits tracking data with the message `chore(agent): update slow-code hotspots`.

   - **GitHub:** in the pull request, click **Close pull request**, then **Delete branch**. With the GitHub CLI, run `gh pr close <pr-number> --delete-branch`.
   - **Forgejo:** in the pull request, click **Close pull request**, then delete the branch if the page shows **Delete branch**.
   - If the conversion branch still exists, delete it from the remote with:

     ```bash
     git push origin --delete agent/rust-convert-<run-id>-<attempt>-<timestamp>
     ```

   - For a disposable test repository, remove the tracking changes by resetting `main` to the commit before the oldest tracking commit, then push:

     ```bash
     git fetch origin
     git checkout main
     git branch -D agent/rust-convert-<run-id>-<attempt>-<timestamp>  # only if it exists locally
     git pull --ff-only origin main
     git log --oneline --grep='^chore(agent): update slow-code hotspots$' -- .agent/state/hotspots.json .agent/state/HOTSPOTS.md
     git reset --hard <baseline-commit>
     git push --force-with-lease origin main
     ```

     The `git log` list shows newest commits first. Use the commit just before the oldest tracking commit (the bottom line) as `<baseline-commit>`. If the repository has other work you must keep, run `git revert <tracking-commit>` for each tracking commit and push instead of resetting `main`. Optionally remove local conversion output with `rm -rf .agent/out .agent/build`.

**Troubleshooting the live conversion test:**

- **Missing API key:** The conversion log shows `convert.mjs: Missing API key. Set the CODEBUFF_API_KEY secret (or environment variable) for the Freebuff/Codebuff SDK.` Add the secret in **Settings > Secrets and variables > Actions > New repository secret** with the exact name `CODEBUFF_API_KEY`, then rerun the workflow.
- **Blocked pull request creation:** If the **Commit, push and open pull request** step shows `open-pr.mjs: Pull request creation failed (HTTP 403)` (for example `Resource not accessible by integration` or `GitHub Actions is not permitted to create or approve pull requests`), enable **Settings > Actions > General > Allow GitHub Actions to create and approve pull requests**. Confirm the conversion job has `contents: write` and `pull-requests: write`, then rerun the workflow. A failed step also logs `Opening the pull request failed. Deleting the pushed branch agent/rust-convert-...`.
- **No hotspots:** Run the benchmark workflow on `main` first and wait for it to succeed. The conversion fails with `convert.mjs: No hotspot registry was found at .agent/state/hotspots.json. Run the benchmark workflow first.`, `convert.mjs: The latest benchmark run has no hotspots. Run the benchmark workflow before requesting a conversion.` or `convert.mjs: All hotspots in the latest benchmark run are already converted or ignored. Reopen a hotspot or run a new benchmark before requesting a conversion.`. Check the benchmark log if doctor fails. If all hotspots are converted or ignored, reopen one with `python3 .agent/scripts/bench.py mark --id <hotspot-id> --status open` in `/tmp/slow-code-demo`, commit and push the change, or run a new benchmark. Then start the conversion workflow again.
- **Failed tests:** The conversion log shows `convert.mjs: Test command failed (exit <code>): <command>. No hotspots were marked converted.` No conversion branch or pull request is created, so no changes were pushed. Reproduce and fix the conversion with the [local conversion steps](../demo/README.md#local-conversion-with-convertmjs); for the demo, the test command is `sh tests/run_tests.sh`. Push any product or test fix to `main`, then start the conversion workflow again.
- **Failed doctor check:** The benchmark log shows `Slow-code doctor failed. Fix the compiler, gprof, config, or explicit target errors above before the benchmark runs.` in the **Check benchmark setup** step. In `/tmp/slow-code-demo`, run `python3 .agent/scripts/bench.py doctor --repo-root . --config .agent/config.json`. Fix the compiler, `gprof`, config or explicit target error, push the fix to `main`, and run the benchmark workflow on `main` again before you request a conversion.

See [demo/README.md](../demo/README.md) for extra checks, including the optional regression gate failure test and the full live conversion cleanup steps.

### Live conversion checklists

Use a new disposable test repository. Do not use a production repository. From the package folder, prepare the demo repository first:

```bash
./prepare-demo-repo.sh
```

The helper copies `demo/` into `/tmp/slow-code-demo`, runs `setup.sh`, commits the demo and installed agent files on `main`, and prints the push and workflow starting points. It does not push or contact GitHub or Forgejo. Run `./pre-use-check.sh` before the live test if you have not checked the package locally. To prepare the repository by hand instead, follow [Try the demo project](#try-the-demo-project).

If your default branch is not `main`, change the `push.branches` list in both benchmark workflows before you push.

#### GitHub live conversion checklist

- [ ] Create a new empty test repository on GitHub.
- [ ] From `/tmp/slow-code-demo`, add the remote and push `main`:

  ```bash
  git remote add origin https://github.com/<owner>/<repo>.git
  git push -u origin main
  ```

- [ ] Open **Settings > Secrets and variables > Actions > New repository secret**. Add `CODEBUFF_API_KEY` with your Freebuff/Codebuff API key.
- [ ] Open **Settings > Actions > General** and enable **Allow GitHub Actions to create and approve pull requests**.
- [ ] Confirm the first **Slow-code benchmark agent** run on `main` passes. The `benchmark` job runs doctor, tracker and gate. The `record` job then commits `.agent/state/hotspots.json` and `.agent/state/HOTSPOTS.md` with the message `chore(agent): update slow-code hotspots`. Open the run and download the `slow-code-benchmark` artifact if you need to inspect the report.
- [ ] Open **Actions > Slow-code benchmark agent > Run workflow**. Choose `main`, set `convert` to `top` (or another selector from [Conversion job](#conversion-job-user-request-only)), and click **Run workflow**.
- [ ] Watch the `convert` job. It runs `convert.mjs`, reruns the benchmark, runs the test command, marks the hotspot as converted, pushes the `agent/rust-convert-...` branch and opens the pull request with `.agent/out/convert-summary.md` as its body.
- [ ] On the pull request, check the Rust change, build wiring, updated registry, test result and benchmark summary. The conversion run does not post the sticky slowest-code comment: it is a manual dispatch, and it opens the pull request with `GITHUB_TOKEN`. The **Slow-code benchmark PR comment** workflow runs only after benchmark runs on pull requests. Read the benchmark in the `convert` job log and in the pull request body (`.agent/out/convert-summary.md`).
- [ ] Run the demo test command locally on the conversion branch:

  ```bash
  git fetch origin
  git checkout <conversion-branch>
  sh tests/run_tests.sh
  ```

  The Rust and C results must match. For a `live-sample/` repository, use the same test command. Its `slow_mix` function must return the same results for `0`, `1`, `16` and `1000`.
- [ ] Clean up. Do not merge the pull request. Close it and delete the branch with **Close pull request > Delete branch** (or `gh pr close <pr-number> --delete-branch`). If the branch still exists, run `git push origin --delete <conversion-branch>`. Remove the tracking commit from `main` with the [shared cleanup steps](#clean-up-after-either-live-test). Optionally run `rm -rf .agent/out .agent/build`.

#### Forgejo live conversion checklist

- [ ] Create a new empty test repository on Forgejo.
- [ ] From `/tmp/slow-code-demo`, add the remote and push `main`:

  ```bash
  git remote add origin https://<your-forgejo-host>/<owner>/<repo>.git
  git push -u origin main
  ```

- [ ] In the repository, open **Settings > Actions > Secrets**, click **Add Secret**, use the exact name `CODEBUFF_API_KEY` with your Freebuff/Codebuff API key, and save. Then open **Actions > Slow-code benchmark agent**, choose the run or click **Run workflow** again, and rerun it.
- [ ] Confirm the workflow can push branches and open pull requests. Forgejo's automatic workflow token (`github.token`) has write permission for manual dispatch runs and same-repository branches, so it can push the `agent/rust-convert-...` branch and open the pull request through the Forgejo REST API. It is read-only only for pull requests from forks. Forgejo sets `FORGEJO_API_URL` and `GITHUB_API_URL`; `open-pr.mjs` uses one of them, or derives `/api/v1` from `GITHUB_SERVER_URL` or `FORGEJO_SERVER_URL` if neither is set.
- [ ] Confirm the first **Slow-code benchmark agent** run on `main` passes. The `benchmark` job runs **Check benchmark setup** (doctor), **Run benchmark tracker** and **Check regression gate**, then **Commit tracking data** commits `.agent/state/hotspots.json` and `.agent/state/HOTSPOTS.md` with the message `chore(agent): update slow-code hotspots`. Read the report in the job summary and job log, or download the `slow-code-benchmark` artifact from that run. Forgejo shows job summaries on version 17 with Runner 13.2 or newer; the job log and artifact always contain the report. Forgejo does not post pull request comments and cannot use artifacts from a different workflow run.
- [ ] Open **Actions > Slow-code benchmark agent > Run workflow**. Choose `main`, set `convert` to `top` (or another selector from [Conversion job](#conversion-job-user-request-only)), and click **Run workflow**.
- [ ] Watch the `convert` job. **Ask Freebuff to convert slow code to Rust** runs `convert.mjs`, reruns the benchmark, runs the test command and marks the hotspot as converted. **Commit, push and open pull request** then pushes the `agent/rust-convert-...` branch and opens the pull request with `.agent/out/convert-summary.md` as its body.
- [ ] On the pull request, check the Rust change, build wiring, updated registry, test result and benchmark summary. The run does not post a sticky comment on Forgejo; use the `convert` job log and the pull request body (`.agent/out/convert-summary.md`). Run the test command locally on the conversion branch as shown in the GitHub checklist. For a `live-sample/` repository, `slow_mix` must return the same results for `0`, `1`, `16` and `1000`.
- [ ] Clean up. Do not merge the pull request. Close it and delete the branch with **Close pull request > Delete branch** when the page shows it. If the branch still exists, run `git push origin --delete <conversion-branch>`. Remove the tracking commit from `main` with the [shared cleanup steps](#clean-up-after-either-live-test). Optionally run `rm -rf .agent/out .agent/build`.
- [ ] If the workflow does not start, confirm the runner can pull `node:24-bookworm`, `data.forgejo.org/actions/checkout@v7` and `data.forgejo.org/forgejo/upload-artifact@v4`.

**Troubleshooting the Forgejo live conversion test:**

- **Missing API key:** The conversion log shows `convert.mjs: Missing API key. Set the CODEBUFF_API_KEY secret (or environment variable) for the Freebuff/Codebuff SDK.` Open the repository **Settings > Actions > Secrets**, click **Add Secret**, use the exact name `CODEBUFF_API_KEY` with your Freebuff/Codebuff API key, and save. Then open **Actions > Slow-code benchmark agent**, choose the run or click **Run workflow** again, and rerun it.
- **Blocked pull request creation:** The **Commit, push and open pull request** step fails if the workflow token cannot push the conversion branch or open the pull request. A push failure shows a git permission error. A pull request failure shows `open-pr.mjs: Pull request creation failed (HTTP <status>): <detail>`, then `Opening the pull request failed. Deleting the pushed branch agent/rust-convert-<run-id>-<attempt>-<timestamp>.`; the step tries to delete the pushed branch. Forgejo's automatic workflow token has write permission to this repository for manual dispatch runs and same-repository branches; it is read-only only for pull requests from forks. Confirm that the Actions unit is enabled, that you have write access to the repository, and that you started the workflow manually on `main` in this repository (not a fork). Fix the access and run the workflow again.
- **No hotspots:** Run the **Slow-code benchmark agent** workflow on `main` first and wait for it to pass. On Forgejo, read the report in that run's job summary and log, or download **slow-code-benchmark** from the **Artifacts** section on the run details page. The conversion fails with `convert.mjs: No hotspot registry was found at .agent/state/hotspots.json. Run the benchmark workflow first.`, `convert.mjs: The latest benchmark run has no hotspots. Run the benchmark workflow before requesting a conversion.` or `convert.mjs: All hotspots in the latest benchmark run are already converted or ignored. Reopen a hotspot or run a new benchmark before requesting a conversion.`. If all hotspots are converted or ignored, reopen one with `python3 .agent/scripts/bench.py mark --id <hotspot-id> --status open` in `/tmp/slow-code-demo`, commit and push the change, or run a new benchmark. Then start the conversion workflow again.
- **Failed tests:** The conversion log shows `convert.mjs: Test command failed (exit <code>): <command>. No hotspots were marked converted.` No conversion branch or pull request is created, so no changes were pushed. Reproduce and fix the conversion with the [local conversion steps](../demo/README.md#local-conversion-with-convertmjs); for the demo, the test command is `sh tests/run_tests.sh`. Push any product or test fix to `main`, then start the conversion workflow again.
- **Failed doctor check:** The benchmark log shows `Slow-code doctor failed. Fix the compiler, gprof, config, or explicit target errors above before the benchmark runs.` in the **Check benchmark setup** step. In `/tmp/slow-code-demo`, run `python3 .agent/scripts/bench.py doctor --repo-root . --config .agent/config.json`. Fix the compiler, `gprof`, config or explicit target error, push the fix to `main`, and run the benchmark workflow on `main` again before you request a conversion.

When the test passes, the conversion pull request contains a Rust change, the demo test passes, and the benchmark report came from a fresh run. Use the GitHub or Forgejo troubleshooting list if a step fails.

#### Clean up after either live test

Do not merge the conversion pull request. After you close it and delete the conversion branch, remove the tracking commit from `main`.

```bash
git fetch origin
git checkout main
git branch -D <conversion-branch>  # only if it exists locally
git pull --ff-only origin main
git log --oneline --grep='^chore(agent): update slow-code hotspots$' -- .agent/state/hotspots.json .agent/state/HOTSPOTS.md
git reset --hard <baseline-commit>
git push --force-with-lease origin main
rm -rf .agent/out .agent/build
```

The `git log` list shows newest commits first. Use the commit just before the oldest tracking commit (the bottom line) as `<baseline-commit>`. If the repository has other work you must keep, do not reset `main`. Run `git revert <tracking-commit>` for each tracking commit and push instead.

## Configure benchmark targets

`bench.py` profiles at function level and records file and line when available. gprof needs instrumented code, so every target must be compiled and linked with `-pg` and compiled with `-g`.

### Option A: explicit targets (recommended)

Set `targets` in `.agent/config.json`. When `targets` is not empty, auto-discovery is not used. The starter config ships with two example C targets (`parser-bench` and `engine-bench`) and `auto_discover: false`. Replace their sources and run folders with your project paths, or remove them and use Option B.

```json
{
  "targets": [
    {
      "name": "parser-bench",
      "sources": ["bench/parser_bench.c", "src/parser.c"],
      "runs": 3
    },
    {
      "name": "engine-bench",
      "build": "cmake -S . -B .agent/build/engine-bench/cmake -DCMAKE_BUILD_TYPE=RelWithDebInfo -DCMAKE_C_FLAGS='-O2 -g -pg' -DCMAKE_CXX_FLAGS='-O2 -g -pg' -DCMAKE_EXE_LINKER_FLAGS='-pg' && cmake --build .agent/build/engine-bench/cmake --target engine_bench -j 2",
      "binary": ".agent/build/engine-bench/cmake/engine_bench",
      "run_cwd": ".",
      "runs": 3
    }
  ]
}
```

Target fields:

| Field | Meaning |
| --- | --- |
| `name` | Unique target name. Appears in the registry and report. |
| `sources` | Source files compiled and linked directly by `bench.py`. Relative to the repository root. |
| `build` | Optional shell command. Use it for Make, CMake, Meson or an existing build system. It must produce an instrumented binary at `binary`. `.agent/build/<safe-name>/` is emptied before the build runs. |
| `binary` | Path to the executable (required with `build`; default with `sources` is `.agent/build/<safe-name>/<safe-name>`). |
| `run` | Optional shell command. Default: run the binary. If set, it must run the instrumented binary and let it exit normally so `gmon.out` is written. |
| `run_cwd` | Working directory for the run, relative to the repository root. Default: repository root. |
| `runs` | Number of benchmark executions to average. Default: top-level `runs` (1). |
| `cflags`, `ldflags` | Extra flags appended to the top-level flags for this target. |
| `include_dirs` | Extra include directories for this target. The repository root is always included. |
| `compiler`, `linker` | Optional compiler/linker overrides. |
| `language` | Optional language override when a source extension is not enough: `c`, `cpp`, `objc` or `objcpp`. |
| `env` | Extra environment variables for the run. |
| `timeout_seconds`, `build_timeout_seconds` | Per-target limits. |

Top-level `cflags` replaces the defaults, so include `-O2 -g -pg` if you change it. For a custom `build`, make sure compile **and** link flags include `-pg`, and compile with `-g`.

### Option B: auto-discovery

Leave `targets` as `[]` and keep `auto_discover: true`. `bench.py` scans `bench/`, `benchmarks/` and `perf/`, plus files whose names match `benchmark_name_pattern`, and treats every C/C++/Objective-C/Objective-C++ file with `main()` as a standalone benchmark. It skips folders named `tests` or `test`, so test programs are not picked as benchmark targets. If a benchmark needs helper files or libraries, that auto target will fail; add an explicit target for it instead.

Auto-discovered targets that fail to build or link are listed as warnings and skipped. Explicit targets that fail make `bench.py run` exit with code 1.

### Other settings

| Setting | Default | Meaning |
| --- | --- | --- |
| `runs` | `1` | Default executions per target. Use 3 or more for stable tracking. |
| `top_n` | `25` | Maximum hotspots stored per target per run. |
| `max_history` | `30` | History points kept per hotspot. |
| `regression_percent` | `20.0` | Percent increase that marks a hotspot as regressed. |
| `regression_min_seconds` | `0.05` | Ignore regressions below this self time. |
| `regression_gate` | `false` | When `true`, the benchmark job fails if a tracked hotspot regresses beyond the thresholds. `false` keeps tracking-only mode. |
| `pr_comment_mode` | `full` | Sticky pull request comment style: `full` shows the full report sections, `compact` shows only new hotspots, regressions and the top N rows. |
| `pr_comment_top_n` | `10` | Number of slowest-function rows shown in compact pull request comments. |
| `exclude_dirs` | common build/vendor dirs | Directories skipped by discovery and source lookup. |
| `benchmark_paths`, `benchmark_name_pattern` | `bench`, `benchmarks`, `perf` | Auto-discovery locations and name rule. |
| `max_scan_files` | `5000` | Limit for source lookup used to resolve function locations. |

### Workload size

`gprof` samples about every 0.01 seconds. Use a workload that takes at least **0.5–1 second per run** so rankings and trends are stable. Short runs can produce large percent changes from one sample. `runs: 3` also helps.

### Measure baseline noise

To see run-to-run noise before you set `regression_percent` and `regression_min_seconds`, measure one target several times. The script rebuilds and profiles only that target. It does not change the registry or report files.

```bash
python3 .agent/scripts/measure-baseline.py --target <target-name> --samples 5
```

It prints each sample, then a summary with mean, minimum, median, maximum, standard deviation, coefficient of variation and full spread for elapsed time, total self time and the top hotspot functions. Use `--repo-root` and `--config` when you run it from outside the repository. Omit `--target` when the repository has exactly one target.

## How profiling works and what it records

1. `bench.py` builds the target with `-O2 -g -pg` (or runs the configured build command).
2. It runs the benchmark. `GMON_OUT_PREFIX` sends profile data to `.agent/build/<target>/`; a plain `gmon.out` in the run directory is also accepted.
3. It reads the flat profile with `gprof -b -p -l`. If line mode fails (some binutils versions fail on C++ binaries), it falls back to `gprof -b -p` and finds the source file and definition line by searching source files.
4. Entries are merged per function and source file. Timings are averaged across `runs`.
5. For each hotspot, the registry stores:
   - `id`: stable hash of target + function + file.
   - `target`, `function`, `language`, `file`, `line`, `file_source` (`gprof-line`, `source-search` or `unresolved`).
   - `self_seconds`, `percent` (share of that target's sampled self time), `calls`.
   - `first_seen`, `last_seen`, `runs_seen`, `last_rank`, `last_run_id`.
   - `history`: recent run points, used for trends and regressions.
   - `status`: `open`, `converted` or `ignored`; `converted` holds the note, pull request and commit when provided.
6. Functions that are inlined away, never sampled, or lack symbols may not appear. A hotspot with `unresolved` location needs `code_search` (the agent does this). C++ line mode can report `source-search` instead of `gprof-line`.

`HOTSPOTS.md` shows the current run, its targets, new hotspots, regressions, tracked hotspots not seen in the current run, and the conversion command.

## Run locally

```bash
# Check compilers, gprof, config and targets; builds each target but does not run it
python3 .agent/scripts/bench.py doctor

# Build, run and profile; update .agent/state/
python3 .agent/scripts/bench.py run

# Check the regression gate against the latest run (exit 1 when it fails)
python3 .agent/scripts/bench.py gate

# Show hotspots from the latest run
python3 .agent/scripts/bench.py list

# Resolve a selector to JSON (used by the conversion runner)
python3 .agent/scripts/bench.py select --request top --json
python3 .agent/scripts/bench.py select --request 1,3 --json
python3 .agent/scripts/bench.py select --request slow_c --json

# Mark a hotspot after a manual conversion
python3 .agent/scripts/bench.py mark --id <hotspot-id> --status converted --note "manual conversion"

# Mark it open again
python3 .agent/scripts/bench.py mark --id <hotspot-id> --status open
```

Selectors: `top`, `top:N`, ranks (`1`, `1,3`, `1-3`), hotspot ID (full or unique prefix of 4+ characters), function name, `target:function`, or `all`.

### Preflight check (doctor)

Run `bench.py doctor` before you push or start the benchmark to catch setup problems early. It does not change the registry or run the benchmarks. It checks:

- **Config:** the JSON file loads and the values are valid. If the file is missing, it warns and uses the built-in defaults. It also prints whether the regression gate is on or off.
- **Compilers:** `gcc` and `g++` must exist and compile and link a small `-pg` probe for C and C++. Objective-C (`.m` or `language: "objc"`) and Objective-C++ (`.mm` or `language: "objcpp"`) are required only when a target uses them; otherwise a missing compiler is a warning.
- **Tools:** `gprof` exists and runs. A missing `c++filt` gives a warning only.
- **Targets:** explicit or auto-discovered targets resolve, direct-compiled targets use `-pg` and `-g`, and every target builds. Custom build commands run, but the doctor cannot check their flags; it prints a warning.

The doctor exits with code 0 when all required checks pass and 1 when any check fails. Warnings do not fail it. A failed target prints the start of the error and the compile log path under `.agent/build/`. An explicit target that fails to build or lacks `-pg` fails doctor, matching `bench.py run`. A failed auto-discovered target or one with missing flags is a warning: the tracker skips that optional target and keeps tracking the others. Add an explicit target in `.agent/config.json` if the target needs helper sources or must fail the job when it breaks. The CI benchmark job runs the same `doctor` command before the tracker, so setup errors fail early with a clear message.

## CI/CD behavior

### Benchmark job

Runs on pull requests, pushes to `main`, and manual dispatch with an empty `convert` field. The benchmark job has a 30-minute timeout. Runs for the same ref share the `slow-code-agent-<ref>` concurrency group and do not cancel a run in progress.

- Before the tracker, the benchmark job runs `python3 .agent/scripts/bench.py doctor`. It checks compilers, gprof, config and targets. A failed check stops the job early with a clear message before the benchmark runs.
- No API key or AI call is used. On GitHub, the benchmark job has read-only repository access (`permissions: contents: read`). Both benchmark checkouts set `persist-credentials: false`. On Forgejo, the benchmark steps that run repository code (doctor, tracker, job summary and regression gate) remove `FORGEJO_TOKEN` and `GITHUB_TOKEN` from their environment, and the workflow token is used only for the tracking push on the default branch.
- The report goes to the job log and step summary. Both workflows stage the fresh registry, report, text log and build/run logs in `slow-code-artifact/` and upload that directory as the `slow-code-benchmark` artifact. The staging directory avoids hidden-file exclusion and makes artifact paths predictable. On Forgejo, the benchmark job uses `https://data.forgejo.org/forgejo/upload-artifact@v4`.
- On GitHub pull requests, only the trusted `slow-code-agent-comment.yml` workflow posts the sticky comment. It runs on the default branch after a pull request benchmark run finishes as `success` or `failure`, downloads the report artifact, resolves the PR number from the workflow run API, sanitizes report text, and creates or updates one comment. Cancelled or skipped benchmark runs do not trigger it. A newer comment job for the same pull request head cancels an older one. If the run produced no fresh report, it replaces any existing sticky comment with a no-fresh-report note instead of leaving stale results. It never checks out or runs PR code. This follow-up workflow must be on the default branch before it can run.
- On Forgejo, the benchmark job does not post pull request comments. Forgejo does not support `workflow_run`, and Forgejo Actions cannot download artifacts from another workflow run. Posting from the PR run would run PR workflow code, and a `pull_request_target` workflow cannot read the report without running untrusted PR code with a write token. The report stays in the job summary, log and the `slow-code-benchmark` artifact for that run. For automatic trusted pull request comments, use the GitHub workflow or post the report manually.
- On GitHub, a separate `record` job with `contents: write` commits `.agent/state/hotspots.json` and `.agent/state/HOTSPOTS.md` on the default branch when they changed and the benchmark job passed. Forgejo commits them from the benchmark job on the default branch after the regression gate step passes.
- A guard skips the commit if the current HEAD is already the tracking commit, so runners that trigger workflows for token-authored pushes do not loop.
- On PRs the state is not committed. If branch protection blocks bot commits on the default branch, remove the commit step or allow the bot to bypass protection.

### Download the benchmark artifact

Both benchmark workflows upload an artifact named `slow-code-benchmark` when files are staged. After a successful tracker run, it contains the registry (`hotspots.json`), the Markdown report (`HOTSPOTS.md`) and the benchmark text log. Build/run logs found under `.agent/build/` are included whenever they exist, so an early doctor failure can still upload logs without a report.

On GitHub:

1. Open the repository **Actions** tab and select **Slow-code benchmark agent**.
2. Open the workflow run.
3. In the **Artifacts** section, click **slow-code-benchmark** to download the ZIP file.

On Forgejo:

1. Open the repository and select **Actions**.
2. Open **Slow-code benchmark agent** and select the workflow run.
3. In the **Artifacts** section of the run details page, download **slow-code-benchmark**.

Forgejo expires artifacts after the instance retention period (90 days by default). Forgejo cannot download artifacts across workflow runs, so a later workflow run cannot use this artifact automatically. Download it from the run details page instead.

### Compact pull request comments

By default, the sticky pull request comment shows the full slowest-functions table, metadata, regression gate section and notes. For large reports, set this in `.agent/config.json`:

```json
"pr_comment_mode": "compact",
"pr_comment_top_n": 10
```

Compact mode shows only:

- New hotspots in the latest run, or a line that says there are none.
- Regressions in the latest run, or a line that says there are none.
- The top `pr_comment_top_n` rows of the slowest-functions table, with a note that says how many rows are shown out of the total, for example `Showing the top 2 of 4 rows. See the full report for the complete table.`

The comment still includes the **Regression gate** section when the gate is enabled, and it keeps the link to the full report. The full table, targets, other tracked hotspots and notes stay in `.agent/state/HOTSPOTS.md`, the job summary and the uploaded artifact.

You can override the config for one run with `COMMENT_MODE=compact`, `COMMENT_TOP_N=5`, or `--mode compact --top 5` on `node .agent/ci/comment-pr.mjs`. On GitHub, the trusted comment workflow checks out `.agent/config.json` from the default branch, so merge the setting to the default branch before you expect compact comments on pull requests. The Forgejo benchmark workflow does not post pull request comments; see the Forgejo limitation under Benchmark job.

To print the comment body without calling GitHub or Forgejo, run `node .agent/ci/comment-pr.mjs --preview`. Preview reads the report and comment settings, but it does not need a token, a repository name or a pull request number. If the report is missing or cannot be read, preview prints a clear error and exits with code 1. If the report is empty or malformed, preview prints a short placeholder or falls back to the full report layout instead of failing.

For a ready-made local compact preview from the demo report, run this from the package folder:

```bash
./run-demo.sh --preview-comment
./run-demo.sh --preview-comment --top 2
```

It runs the demo in a temporary repository and then prints the compact comment. It needs no API key, token, network access or mock server (only the normal demo tools). If the preview cannot produce a compact hotspot table, it fails with a clear error.

### Optional regression gate

The gate is **off by default**. With `regression_gate: false`, benchmark runs only track and report regressions; they never fail the benchmark job for a regression.

Set `"regression_gate": true` in `.agent/config.json` to fail the benchmark job when a tracked hotspot regresses beyond the configured thresholds:

- The hotspot must have a previous seen run. New hotspots do not fail the gate.
- Its self time must increase by at least `regression_percent` percent against the previous seen run, and the new self time must be at least `regression_min_seconds`.
- All tracked hotspots with a previous run are checked, including converted or ignored ones. The report shows each hotspot's status.
- To change the limit, edit `regression_percent` or `regression_min_seconds` in `.agent/config.json`.

The gate runs on every benchmark job when it is enabled: pull requests, pushes to the default branch, and manual benchmark runs with an empty `convert` field. The benchmark job runs `python3 .agent/scripts/bench.py gate` after it writes the report, job summary and artifact. When the gate fails, that step exits with code 1 and the benchmark job fails. The report, job summary and sticky PR comment contain a **Regression gate** section with the failed result and a table of the regressed hotspots: previous seconds, current seconds, percent change, location and status. The step log also prints the same details and the exit reason.

On Forgejo, the gate step runs before the tracking-data commit step, so a failed gate does not commit the new baseline. On GitHub, the separate `record` job needs the benchmark job, so it does not commit tracking data when the gate fails.

The gate does not run in the conversion job. You can run `bench.py gate` locally after `bench.py run` to test the setting. `bench.py gate` checks the latest run with the current settings in `.agent/config.json` and refreshes the regression list, hotspot IDs and gate result in the state and report. If you change the gate settings after a run, run `bench.py gate` again without a new benchmark to refresh the result. During a pull request run, the registry baseline is the previous run stored on the pull request branch; on a push or manual run, it is the previous run on the checked-out branch.

On GitHub, the trusted comment workflow accepts a failed benchmark workflow run when the artifact is present, so the sticky comment still updates with the gate result. If the artifact has no fresh report, the comment workflow replaces any old sticky comment with a no-fresh-report note. On Forgejo, the job summary and artifact upload steps run before the gate step, so the failure does not hide the report. Both platforms also keep the report in the uploaded artifact.

### GitHub test: compact PR comment and regression gate

Use this short check on a disposable GitHub demo repository. Start after the first benchmark run on `main` has passed and committed the tracking data. The repository needs `CODEBUFF_API_KEY` and the GitHub pull request permission from the [GitHub live conversion checklist](#github-live-conversion-checklist).

- [ ] In `/tmp/slow-code-demo`, update `main` with compact comments and the gate enabled:

  ```bash
  cd /tmp/slow-code-demo
  git checkout main
  git pull --ff-only origin main
  python3 - <<'PY'
  import json
  from pathlib import Path
  path = Path(".agent/config.json")
  config = json.loads(path.read_text(encoding="utf-8"))
  config["pr_comment_mode"] = "compact"
  config["pr_comment_top_n"] = 2
  config["regression_gate"] = True
  path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
  PY
  git add .agent/config.json
  git commit -m "Enable compact PR comments and regression gate"
  git push origin main
  ```

- [ ] On GitHub, open **Actions > Slow-code benchmark agent** and wait for the push run on `main` to pass. Then run `git checkout main && git pull --ff-only origin main` locally.
- [ ] Create a branch and make `slow_c` do three times the work:

  ```bash
  git checkout -b test-compact-regression
  python3 - <<'PY'
  from pathlib import Path
  path = Path("bench/bench_c.c")
  text = path.read_text(encoding="utf-8")
  old = "uint32_t n = 500000000u;"
  new = "uint32_t n = 1500000000u;"
  if old not in text:
      raise SystemExit("expected loop count not found in bench/bench_c.c")
  path.write_text(text.replace(old, new, 1), encoding="utf-8")
  PY
  git add bench/bench_c.c
  git commit -m "Test regression gate with slower slow_c"
  git push -u origin test-compact-regression
  ```

- [ ] On GitHub, open **Pull requests > New pull request**. Choose `main` as the base and `test-compact-regression` as the compare branch. Click **Create pull request**, enter `Test compact comment and regression gate`, then click **Create pull request** again.
- [ ] Open **Actions > Slow-code benchmark agent** and select the run for this pull request. The `benchmark` job should fail at **Check regression gate**. The tracker, report upload and summary should complete. The `record` job should not run.
- [ ] Open the pull request **Conversation** tab and wait for the comment from **Slow-code benchmark PR comment**. Check that it shows `slow_c` as a regression, **Regression gate** as **FAILED**, only 2 slowest-function rows, and the note `Showing the top 2 of 4 rows. See the full report for the complete table.` It should not show the full table or targets list.
- [ ] Clean up. Click **Close pull request**, then **Delete branch**. In `/tmp/slow-code-demo`, restore `main` and remove local build output:

  ```bash
  git checkout main
  git pull --ff-only origin main
  git log --oneline -5
  git revert <config-commit>
  git push origin main
  rm -rf .agent/out .agent/build
  ```

  Use the hash of `Enable compact PR comments and regression gate` as `<config-commit>`. If a tracking commit also landed during the test, use the [shared cleanup steps](#clean-up-after-either-live-test) to reset the disposable demo repository or revert the commit.

### Conversion job (user request only)

Trigger it manually with a non-empty `convert` input. The conversion job has a 90-minute timeout and checks out full history so it can read the baseline and push the branch.

```text
top
top:2
1,3
1-3
<hotspot-id>
slow_c
parser-bench:slow_c
convert the slowest function to Rust
```

Plain-language requests work: `convert.mjs` asks the agent to pick the matching hotspot from the latest run and explain the choice. Exact selectors are resolved with `bench.py select` before the agent starts; ambiguous selectors stop with an error.

The job then:

1. Installs compilers, Rust, Python, Node and `@codebuff/sdk`.
2. Runs `.agent/ci/convert.mjs`. It loads `.agent/agents/cpp-rust-benchmarker.ts`, sends the selected open hotspots and the repository, and lets the agent edit files and run commands. Exact selectors only accept open hotspots and must be converted exactly; extra or already converted/ignored IDs fail.
3. Rejects agent-created commits and changes to `.agent` automation files, workflows, `.agent/scripts/bench.py`, or other files under `.agent/`. It saves a trusted copy of `bench.py` outside the repository before the agent starts and uses that copy for validation and marking. It also snapshots `.agent/state/hotspots.json` and `.agent/state/HOTSPOTS.md` before the agent starts and restores them after the agent finishes, so the trusted benchmark and mark steps always start from the original registry. Changes to `.agent/config.json` are allowed only to wire the build: top-level settings, target names and count, and run/workload fields must stay the same. If the baseline used auto-discovered targets, the agent may replace them with explicit targets only when the names, count, language and workload settings stay the same and the change only adds build wiring (`sources`, `build`, `binary`, `compiler`, `cflags`, `ldflags`, `include_dirs`).
4. Runs the trusted benchmark again. Every resolved target must build and run successfully, every baseline target name must still be present, and the converted hotspot's target must be active. A skipped or failed auto-discovered target fails the conversion. The trusted benchmark must not change protected agent or workflow files, change `.agent/config.json` outside the allowed build wiring, or create commits. Its outputs are checked again after the benchmark.
5. Requires at least one changed product/build file and at least one changed `.rs` file or `Cargo.toml`.
6. Reads `.agent/out/converted.json` (written by the agent), requires a non-empty list of test commands, and runs every command without conversion or repository secret variables. A failing command, a new commit, or any repository file changed by the test commands fails the conversion.
7. Marks the verified IDs as `converted` with the trusted `bench.py` and confirms the registry recorded the new status.
8. Commits the changes on `agent/rust-convert-<run-id>-<attempt>-<timestamp>`, pushes the branch, and opens a pull request with `.agent/out/convert-summary.md` as the body. The commit step refuses changes to workflow and agent automation files as a second guard.

The agent follows the conversion rules in its definition: preserve behaviour and the C ABI, keep the existing build and tests working, use a minimal Rust FFI boundary, add equivalence checks, rerun the benchmark, and revert half-finished edits if the conversion is not correct. CI never commits, pushes or opens a PR unless that validation passes.

Optional environment overrides for `convert.mjs`: `FREEBUFF_MODEL` (model ID), `FREEBUFF_MAX_STEPS` (default 80, max 500), `PYTHON` (Python executable). Add them under the conversion step's `env:` if you need them.

To check how a request resolves before you run a conversion, add `--dry-run`:

```bash
node .agent/ci/convert.mjs --repo-root . --request top --dry-run
```

Dry run resolves the selector with `bench.py select`, prints the selected hotspot or the open hotspot list for a plain-language request, and exits. It needs no API key or installed SDK dependencies, does not start the agent, does not call the API and does not write `.agent/out` or any other file.

### Platform notes and limits

- **GitHub:** Pull requests opened with the built-in `GITHUB_TOKEN` do not start other `pull_request` or `push` workflows. The conversion job already runs the benchmark after conversion. If you need the normal PR checks to run too, use a GitHub App token or a PAT for the push/PR steps.
- **Forgejo:** The conversion job sends `github.token` to the Forgejo REST API. The bundled runner creates the PR through that API. `open-pr.mjs` uses `FORGEJO_API_URL` or `GITHUB_API_URL` when set, or derives `/api/v1` from `GITHUB_SERVER_URL` or `FORGEJO_SERVER_URL`. The workflow token must have permission to push conversion branches and open PRs. The checkouts set `persist-credentials: false`, and the tracking and conversion push steps supply the token only for that push. If the workflows fail to start in your container image, confirm the runner can pull `node:24-bookworm`, `data.forgejo.org/actions/checkout@v7` and `data.forgejo.org/forgejo/upload-artifact@v4`.
- **Fork PRs:** Fork code runs only in the benchmark job, which needs no secrets. On GitHub, the trusted comment workflow posts the table comment from the uploaded artifact and treats report text as untrusted data. On Forgejo, no pull request comment is posted because trusted cross-run commenting and cross-run artifacts are not supported; the report stays in the job summary, log and the same-run artifact.
- **Objective-C and Objective-C++:** On Linux, install `gobjc` for `.m` files and `gobjc++` for `.mm` files. `bench.py` adds `-std=gnu11` for `.m` files unless you set your own `-std=`. Apple frameworks and Cocoa are not available on Linux runners; targets that use them need a macOS runner with a working `gprof`, or a custom benchmark command.
- **Cost:** Benchmark runs are deterministic scripts and cost nothing. AI tokens are used only when someone triggers a conversion.
- **No automatic conversion from benchmarks:** A benchmark run never edits product code. Rust conversion happens only from an explicit request, through the manual conversion job or a user request to the agent.

## Run package tests

For a quick pre-use check before using the package on a real repository, run `./pre-use-check.sh`.

To check the compact pull request comment preview locally, run the demo with real compilers:

```bash
./run-demo.sh --preview-comment
./run-demo.sh --preview-comment --top 2
```

The preview prints the comment body without a token, API key or network access. The `--top 2` example also prints the hidden-row note when the report has more than two rows. See [Compact pull request comments](#compact-pull-request-comments) for the output sections.

From the package folder, run all Python tests:

```bash
python3 -m unittest discover -s tests -p "test_*.py" -v
```

Run the Node tests:

```bash
node --test tests/test_comment_pr.mjs tests/test_convert.mjs tests/test_open_pr.mjs
```

The two commands need Python 3.9+ and Node.js 22+. They do not need `npm install`, an API key or network access. The real-benchmark conversion test uses `gcc` and `gprof` when they are available and is skipped when either tool is missing.

To run the other package checks locally:

```bash
bash tests/test_publish_conversion.sh
bash tests/test_setup.sh
bash tests/test_run_demo.sh
bash tests/test_verify_demo.sh
bash tests/test_prepare_demo_repo.sh
bash setup.sh --self-test
bash tests/test_demo_e2e.sh
```

`tests/test_run_demo.sh` uses a stub package to check that `run-demo.sh` runs all seven steps on success, reports gate and sample test failures, prints the compact comment in `--preview-comment` mode, rejects a preview without a compact table, checks the default `--top 10` value, reports a failing preview helper, rejects an invalid `--top` value, and removes its temporary repository in every case. It needs `git`, Python 3 and Node.js 22+, but no compilers, API key or network access.

`tests/test_prepare_demo_repo.sh` uses a stub package and a fake `git` to check that `prepare-demo-repo.sh` copies the demo, runs setup, commits the demo and installed files, skips the second commit when nothing changed, keeps the repository after a setup failure, and rejects an existing path, a missing demo folder, a missing setup script and an unknown option. It needs no compilers, API key or network access.

`tests/test_demo_e2e.sh` runs the demo end to end through setup, sample tests, benchmark tracking, report generation and the regression gate. It does not use an API key and removes its temporary repository. It needs `git`, Python 3, Node.js 22+, `gcc`, `g++` and `gprof`. It adds local wrappers when Objective-C support is missing and fake checks for `npm`, `rustc` and `cargo` when those tools are absent.

Package CI runs these commands in `.github/workflows/package-tests.yml` on every pull request, every push to `main` and manual dispatch, then runs `setup.sh --self-check` (which runs `verify-demo.sh`) for the full gate failure and restore check. The package job has a 15-minute timeout. It has read-only repository access (`contents: read`) and does not use repository secrets or an API key. A newer run for the same pull request cancels an older run; runs on `main` are not cancelled. It sets up Python 3.12 and Node.js 22, installs `gcc`, `g++`, `gobjc`, `gobjc++` and `binutils` so the Objective-C samples use a real compiler, and installs the Rust toolchain with `rustup --profile minimal` when `cargo` is missing. It then prints `rustc --version` and `cargo --version`. `setup.sh` copies only the slow-code agent workflows into target repositories, not this package workflow.

The Python, Node and setup tests do not need compilers, gprof, an API key, or outside network access, except the real-benchmark conversion test that runs `bench.py` with `gcc` and `gprof` and is skipped when either tool is missing. The comment test starts a local mock API server on `127.0.0.1`. The conversion tests need `git` and Python 3, use a fake local SDK, and run in temporary git repositories. The demo end-to-end test needs compilers and gprof as noted above, but still needs no API key or network access.

- `tests/test_bench.py` covers new hotspot tracking, history and rank updates, regression details and the gate, mark status changes, doctor auto-target warnings and optional Objective-C and Objective-C++ compiler checks, failed runs that keep the existing tracking state, empty gprof profiles, child-process secret removal, selector errors and exit codes, and the baseline noise helper.
- `tests/test_workflows.py` parses the GitHub and Forgejo workflows and checks the exact step order, doctor and regression gate contracts, tool installs, conversion secrets and pull request providers, record and tracking commit steps, Forgejo artifact upload and comment limitation, checkout credentials, `REMOTE_URL` checkout URLs, trusted comment steps, comment workflow concurrency, missing-report comment handling, job summary sanitization, Node.js 22 setup for GitHub jobs that run Node, pinned GitHub Action commit SHAs, package CI coverage and `bash -n` syntax for every workflow `run` step.
- `tests/test_comment_pr.mjs` covers creating and updating the sticky comment, compact mode with config, environment and command-line overrides, the hidden-row note, `--preview` with missing, unreadable, empty and malformed reports, sanitizing untrusted report text for comments and job summaries, replacing a stale comment when no fresh report exists, and the read-only token soft-fail path.
- `tests/test_convert.mjs` covers conversion safeguards: protected agent, workflow and state files, registry restore after agent edits, allowed and rejected config changes including auto-discovered targets becoming explicit, the trusted `bench.py` copy, post-benchmark protected file and config checks, secret removal from test commands, agent and test-command commit rejection, renamed protected agent scripts, already-converted hotspot rejection, post-test file changes, required test commands, and benchmark target checks. It also runs one integration test with the real `.agent/scripts/bench.py` that compiles and profiles a C benchmark, marks the verified hotspot and writes the conversion summary; this test is skipped when `gcc` or `gprof` is missing.
- `tests/test_open_pr.mjs` covers opening GitHub and Forgejo pull requests, body file and default body handling, body truncation, step summary links, token and repository fallbacks, deriving the API URL from `GITHUB_SERVER_URL` and `FORGEJO_SERVER_URL`, failing when no API URL can be derived, clear errors for a missing or unreadable body file, treating an existing pull request (HTTP 422) as success, ignoring other 422 errors, the permission hint for blocked pull request creation, generic API errors, and invalid argument or token failures.
- `tests/test_publish_conversion.sh` runs `publish-conversion.sh` in temporary local git repositories and checks invalid provider rejection, GitHub success with the commit, push and pull request arguments, protected-file and rename refusal, ignored repository hooks, trusted `REMOTE_URL` restore, no-change failure, and branch cleanup after a failed Forgejo pull request with the provider-specific commit email.
- `tests/test_setup.sh` covers fresh install, re-run data preservation and workflow updates, positional and current-directory targets, help, missing and non-git targets, repository subfolder rejection, missing package files, `--check` without copying, installed `.agent/setup.sh --check`, failed tool checks that still install files, requirements that fail `--check`, and the Objective-C and Objective-C++ compiler warnings with small fake tools in a temporary folder.
- `tests/test_run_demo.sh` runs `run-demo.sh` against a stub package and checks all seven step headings, the success output and cleanup after success, a gate failure, an early sample test failure, the compact comment preview output, failure for a preview without a compact table, the default `--top 10` argument, failure for a preview helper that exits non-zero and an invalid `--top` value.
- `tests/test_verify_demo.sh` runs `verify-demo.sh` against a stub package and checks a full pass with cleanup, gate regression detection, gate failure output and registry-state checks, baseline restore after failure, keeping the temporary repository on failure, and a pre-use-check failure with a clear error.
- `tests/test_prepare_demo_repo.sh` runs `prepare-demo-repo.sh` against a stub package and a fake `git` and checks the success commits and output, the skipped second commit, setup failure handling, the kept repository, and argument and missing-file errors.
- `tests/test_demo_e2e.sh` runs the shipped demo through setup, sample tests, tracker, report and gate without an API key, and checks cleanup.
- `tests/test_readme_links.py` checks that relative links and anchors in `.agent/README.md` and `demo/README.md` point to existing files and headings, skips code blocks and external links, and covers the checker with temporary files.

The full local end-to-end check is `./setup.sh --self-check` (or `./verify-demo.sh`).

## Using the agent with Freebuff directly

The CI runner loads the agent from `.agent/agents` with `loadLocalAgents({ agentsPath: '.agent/agents' })`. Freebuff's normal local loader scans `.agents/` instead. If you also want the agent available in that loader, copy `cpp-rust-benchmarker.ts` into `.agents/` (keep the canonical copy in `.agent/agents/`). Ask Freebuff to use the `cpp-rust-benchmarker` agent for requests such as:

```text
Benchmark this repository and list the slowest functions.
Convert hotspot <id> to Rust.
```

For a local headless conversion (same as CI, without creating a PR):

```bash
npm ci --prefix .agent/ci --omit=dev
export CODEBUFF_API_KEY="..."
node .agent/ci/convert.mjs --repo-root . --request top
```

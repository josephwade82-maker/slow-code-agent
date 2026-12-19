# Slow-code demo project

This small project contains one benchmark sample in each supported language:

| File | Function | Language |
| --- | --- | --- |
| `bench/bench_c.c` | `slow_c` | C |
| `bench/bench_cpp.cpp` | `slow_cpp` | C++ |
| `bench/bench_objc.m` | `slow_objc` | Objective-C |

Each sample runs a deterministic loop for about 0.5-1 second, returns a checksum, and has a small test under `tests/`. Each test checks known results for `0`, `1`, `16`, `64` and `1000`. The Objective-C sample uses only the C subset so it builds with GNU Objective-C on Linux without Foundation or Apple frameworks. The `.m` extension still checks the Objective-C compiler path in `setup.sh` and `bench.py`.

The samples are standalone programs with `main()` under `bench/`, so the default automatic target discovery finds all three without extra configuration.

## Requirements

Use the same tools as the package. On Debian or Ubuntu:

```bash
sudo apt-get update
sudo apt-get install --yes --no-install-recommends python3 gcc g++ gobjc gobjc++ binutils git
```

`setup.sh` also checks Node.js 22 or newer (with `npm`) and the Rust toolchain (`rustc` and `cargo`). It exits with code 1 if these are missing, even when you only run the demo benchmarks. Install Node.js from <https://nodejs.org> and Rust from <https://rustup.rs> before you run `./run-demo.sh`, `./verify-demo.sh`, `./prepare-demo-repo.sh` or `./setup.sh`.

The Objective-C test needs `gobjc`. If it is missing, `setup.sh --check` warns, and the demo's Objective-C test fails. `tests/run_tests.sh` checks for a working Objective-C compiler before it runs any tests and prints a `gobjc` install hint if the compiler is missing or broken.

## Local check without a remote repository

For the quick pre-use check before using the package on a real repository, run this from the package folder:

```bash
./pre-use-check.sh
```

This runs the setup self-test, benchmark tests, comment tests, conversion tests, open pull request tests, setup script tests, run-demo script tests, verify-demo script tests and workflow checks without changing a real repository. See `.agent/README.md` for details.

For a short one-command demo check, run this from the package folder:

```bash
./run-demo.sh
```

This copies the demo into a temporary repository and runs setup, tool check, sample tests, tracker, report check and the gate. It removes the temporary repository when it exits. Add `--preview-comment` to also print the compact pull request comment for the fresh demo report; add `--top N` to change the compact row limit (default 10). This preview needs no token, network access or mock server.

For an automated local end-to-end test, run this from the package folder:

```bash
bash tests/test_demo_e2e.sh
```

It runs the demo through setup, sample tests, tracker, report and gate without an API key, then removes its temporary repository.

For a full package check, run:

```bash
./setup.sh --self-check
```

This runs `./verify-demo.sh`, including the setup self-test and package tests. It needs the real tools from the requirements above, but no GitHub or Forgejo account. It validates the shipped demo project and package files end to end in a temporary repository.

You can also run `./verify-demo.sh` directly. It copies the demo into a temporary git repository and runs setup, doctor, tracker, report, both regression gate modes, demo tests, package tests and the setup self-test. The gate check verifies an enabled-gate pass on the clean baseline, raises the `slow_c` workload, checks the failed gate output, the report and exit code 1, then restores the baseline and checks tracking-only mode. It removes the temporary repository on success. Add `--keep` to keep the temporary repository and a copy of the failed gate report for inspection.

To prepare a repository for a live GitHub or Forgejo conversion test, run `./prepare-demo-repo.sh` from the package folder. You can pass another new path: `./prepare-demo-repo.sh /tmp/my-demo-repo`. It copies the demo into a new git repository, runs setup, commits the installed agent files, and prints the push, secret, permission and workflow steps for GitHub and Forgejo. It does not push or contact either service.

Or run these steps by hand from the package folder (the folder that contains `setup.sh`, `.agent/`, `.github/` and `.forgejo/`).

1. Copy the demo into a new git repository:

```bash
rm -rf /tmp/slow-code-demo
cp -R demo /tmp/slow-code-demo
cd /tmp/slow-code-demo
git init
git checkout -b main
git add .
git commit -m "Add demo benchmark"
```

2. Run the setup script and commit the installed agent:

```bash
cd /path/to/package
./setup.sh --repo /tmp/slow-code-demo
cd /tmp/slow-code-demo
python3 .agent/scripts/bench.py doctor
git add .agent .github .forgejo
git commit -m "Install slow-code benchmark agent"
```

3. Run the demo tests, tracker and report:

```bash
sh tests/run_tests.sh
python3 .agent/scripts/bench.py run --repo-root .
python3 .agent/scripts/bench.py list --repo-root .
python3 .agent/scripts/bench.py gate --repo-root .
```

`run` builds, runs and profiles all three benchmarks with gprof. It writes `.agent/state/hotspots.json` and `.agent/state/HOTSPOTS.md`, and prints the report. The report should list the three demo functions in the slowest-order table. `gate` should print that the gate is off in tracking-only mode and exit with code 0.

You can also check the default setup re-run behavior. Run `./setup.sh --repo /tmp/slow-code-demo` again from the package folder. It should keep the existing `.agent/config.json` and state files and report the managed files as already up to date.

4. Optional: test the regression gate setting. Set `"regression_gate": true` in `.agent/config.json`, run `bench.py run` again, then run `bench.py gate`. With a stable workload and no regression, the gate passes. To see a failure, raise the default iteration count in one benchmark, for example from `500000000u` to `1500000000u` (three times the work), run `bench.py run` again, then run `bench.py gate`. It exits with code 1 and lists the regressed hotspot. Restore the iteration count and run `bench.py run` again before continuing. For the same check on GitHub with a compact pull request comment, follow the [GitHub test checklist](../.agent/README.md#github-test-compact-pr-comment-and-regression-gate).

## Local conversion with `convert.mjs`

Use this walkthrough to test the conversion runner before you use a remote repository and workflow. Run it in a disposable repository, such as `/tmp/slow-code-demo` from the local steps above.

The runner needs Node.js 22 or newer, Python 3, git, the C/C++/Objective-C compilers, `gprof`, and the Rust toolchain (`rustc` and `cargo`). It also needs a Freebuff/Codebuff API key. Create a key at <https://www.codebuff.com/api-keys>.

1. Start from a committed baseline. Commit the product files and the current hotspot state, and make a local test branch:

```bash
cd /tmp/slow-code-demo
python3 .agent/scripts/bench.py run --repo-root .
git add .agent/state/hotspots.json .agent/state/HOTSPOTS.md
git commit -m "Record baseline hotspots"
git checkout -b test-rust-conversion
```

   The runner treats uncommitted product changes as its own changes. Keep the working tree clean before you start.

2. Install the conversion runner dependencies once in the repository:

```bash
npm ci --prefix .agent/ci --omit=dev --no-audit --no-fund
```

3. Put the API key in your shell only, then run the conversion from the repository root:

```bash
export CODEBUFF_API_KEY="<your-key>"
node .agent/ci/convert.mjs --request slow_c --repo-root .
unset CODEBUFF_API_KEY
```

   `FREEBUFF_API_KEY` is also accepted in place of `CODEBUFF_API_KEY`. Keep the key out of tracked files, `.env` files, command logs and commits. In CI, store it only as the repository secret `CODEBUFF_API_KEY`. The benchmark jobs do not use this key; only conversion jobs do. Use `--request top` to select the top open hotspot, or use another selector or request from the conversion job section of `.agent/README.md`.

   `convert.mjs` reads `.agent/state/hotspots.json`, runs the Freebuff agent, restores and validates the registry, runs a fresh benchmark, reruns the test commands reported by the agent, and marks only verified hotspots as `converted`. It fails without marking the hotspot if the API key is missing, the agent adds a commit, the agent edits protected agent or workflow files, a target fails, a test fails, or the tests change repository files.

   To check how a request resolves without an API key or file changes, add `--dry-run`:

   ```bash
   node .agent/ci/convert.mjs --request slow_c --repo-root . --dry-run
   ```

4. Check the result. The runner does not commit, push or open a pull request. On success, it prints the converted hotspot ID and writes `.agent/out/convert-summary.md`, `.agent/out/convert-result.json`, `.agent/out/agent-output.md` and `.agent/out/agent-events.jsonl`. Inspect the changes and run the checks:

```bash
git status --short
git diff
cat .agent/out/convert-summary.md
sh tests/run_tests.sh
python3 .agent/scripts/bench.py list --repo-root .
```

   Use the [conversion pull request review checks](#conversion-pull-request-review-checks) below on the diff. The summary file is ready to use as a pull request body if you later push the branch. The registry should show only the selected hotspot as `converted`.

5. If the run fails, read the error and `.agent/out/agent-events.jsonl` when it exists. The hotspot stays open. The working tree may contain partial product edits. Discard the disposable repository and start again from a fresh copy if you want a clean baseline:

```bash
cd /tmp
rm -rf /tmp/slow-code-demo
```

## End-to-end conversion request

A real conversion needs a remote repository, a Freebuff/Codebuff API key and the workflow setup from `.agent/README.md`. For step-by-step checklists for each platform, see [GitHub and Forgejo live conversion checklists](../.agent/README.md#live-conversion-checklists).

1. Create a test repository on GitHub or Forgejo. Do not use a production repository.
2. Push the committed demo repository from the local steps above to the remote `main` branch.
3. Add the `CODEBUFF_API_KEY` repository secret and enable pull request creation as described in `.agent/README.md`.
4. Wait for the benchmark workflow on `main` to finish and commit the tracking state. Pull those commits locally if you want to inspect them. You can also open the workflow run and download the `slow-code-benchmark` artifact to inspect `hotspots.json` and `HOTSPOTS.md`. On both GitHub and Forgejo, look for the **Artifacts** section on the run details page.
5. Open the **Actions** tab, select **Slow-code benchmark agent**, choose **Run workflow**, and set `convert` to `top`.
6. Watch the `convert` job. It should run the agent, rerun the benchmark, run the test command reported by the agent (the demo test command is `sh tests/run_tests.sh`), mark the hotspot as converted, push a branch and open a pull request.
7. Check the pull request with the [conversion pull request review checks](#conversion-pull-request-review-checks) below. It should contain the Rust change, build wiring, the updated registry and a summary with tests and benchmark results. Run `sh tests/run_tests.sh` on the pull request branch to confirm the demo tests pass.
8. Clean up the test after you finish. Do not merge the conversion pull request. The initial benchmark workflow on `main` commits tracking changes to `main`. The conversion run commits its registry changes on the conversion branch and pull request.

   **Close the pull request and delete the branch:**

   - On GitHub: open the pull request, click **Close pull request**, then click **Delete branch**. If your account has the GitHub CLI, run `gh pr close <pr-number> --delete-branch`.
   - On Forgejo: open the pull request, click **Close pull request**, then delete the branch with **Delete branch** if shown.
   - If the branch still exists, delete it from the remote:

     ```bash
     git push origin --delete agent/rust-convert-<run-id>-<attempt>-<timestamp>
     ```

     You can find the branch name on the pull request page. It starts with `agent/rust-convert-`.

   **Remove the tracking changes from `main`:**

   The benchmark workflow commits tracking data with the message `chore(agent): update slow-code hotspots`. For a disposable test repository, reset `main` to the commit before the oldest tracking commit:

   ```bash
   git fetch origin
   git checkout main
   git branch -D agent/rust-convert-<run-id>-<attempt>-<timestamp>  # only if it exists locally
   git pull --ff-only origin main
   git log --oneline --grep='^chore(agent): update slow-code hotspots$' -- .agent/state/hotspots.json .agent/state/HOTSPOTS.md
   git reset --hard <baseline-commit>
   git push --force-with-lease origin main
   ```

   The `git log` list shows newest commits first. Use the commit just before the oldest matching tracking commit (the bottom line) as `<baseline-commit>`. If the repository has other work you must keep, revert the tracking commits instead of resetting `main`: run `git revert <tracking-commit>`, then push. Optionally remove local conversion output with `rm -rf .agent/out .agent/build`.

If the agent converts a benchmark function, it may update `.agent/config.json` and `tests/run_tests.sh` so the existing tests link the new Rust library. Those are product/build changes and are allowed by the conversion checks. Do not edit the workflow files or `.agent` helper scripts during a conversion request.

The conversion job already reruns the benchmark after the conversion. The optional regression gate applies to benchmark job runs after you enable it; see the root `.agent/README.md` for details.

## Conversion pull request review checks

Use this checklist during the live test. Do not rely on the green CI check alone. CI proves that the build, benchmark and listed tests pass. It does not prove that the Rust code returns the same results as the old C, C++ or Objective-C code.

### 1. Scope and changed files

Open the **Files changed** tab and the changed-file list in the pull request body.

- Confirm that the pull request changes only the product code and build files needed for the selected function.
- Confirm that it adds Rust source (`.rs`) and a `Cargo.toml`.
- Confirm that changes to `.agent/config.json` and `tests/run_tests.sh` only connect the Rust library to the build and tests. These are allowed product/build changes.
- Reject changes to workflows, `.agent/scripts`, `.agent/ci`, `.agent/agents`, `.agent/setup.sh` or other agent helper files.
- Confirm that `hotspots.json` and `HOTSPOTS.md` mark only the requested hotspot as `converted`. No other hotspot should change status.
- Check that there are no secrets, build binaries, `.agent/out` files or unrelated refactors.

### 2. Rust code

Read every new or changed `.rs` file.

- Check that the Rust function has the same name and calling rules as the old function. Look for `#[no_mangle]` and `extern "C"`.
- Compare each argument and return type with the old declaration. Check integer width and signedness: `u32` matches `uint32_t`, and `u64` matches `uint64_t`. Check pointer null rules and ownership rules.
- Check that the code keeps the original logic. For the demo loops, compare the initial value, constants, shift counts, multiplications, wrapping behavior, loop start and end, and return value.
- Check that the code does not panic on valid input. Look for `unwrap()`, array indexing, division and overflow behavior. A Rust panic must not cross into C code.
- Check every `unsafe` block. It must be small, necessary and have a comment that states the rule the caller must follow.
- Check that no dependency is added unless it is needed. Review any new crate in `Cargo.toml` and `Cargo.lock`.
- Check that the crate uses `crate-type = ["staticlib"]` or another build form that the repository already uses.

### 3. Build wiring and one definition

- Confirm that the old C, C++ or Objective-C definition is removed or guarded. There must be one definition at link time, not two.
- Confirm that public headers and function signatures stay the same, so callers do not need source changes.
- Confirm that the existing build links the Rust library for every affected target. Check `.agent/config.json` and other build changes.
- Check that compile and link flags still include `-pg` and `-g` for benchmark targets.
- For C++ callers, confirm that the C calling boundary or shim keeps the name that callers use. For `.mm` files, confirm that no Apple framework is added to a Linux target.

### 4. Tests and demo edge cases

Read the **Tests run** section, then run the commands on the pull request branch in a fresh checkout.

- Confirm that the test build links the Rust code. Inspect `tests/run_tests.sh` and the changed test source. The build must compile and link the Rust static library, for example with `-L... -l...` or the archive path. The test must call the Rust function and must not include or compile the old C/C++/Objective-C definition.
- Run the existing suite: `sh tests/run_tests.sh`. Confirm that the output shows the Rust-linked test passing. If the test still links the old C code, or links both old and new definitions, reject the pull request.
- Confirm that the tests call the new Rust code and check its output. A test that only runs the benchmark is not enough.
- Confirm that the tests compare results against known reference outputs or against the old C code. For `slow_c`, `slow_cpp` and `slow_objc`, test edge cases such as `0`, `1`, a small value (for example `16`) and a large value (for example `1000`). The returned checksum must match the old result.
- The demo tests already cover `0`, `1`, `16`, `64` and `1000` for the C, C++ and Objective-C samples. After conversion, these same checks must run against the Rust code.
- Confirm that the tests do not weaken assertions, skip tests or change expected outputs to match the Rust result.
- Confirm that the benchmark command still runs: `python3 .agent/scripts/bench.py run --repo-root .`.
- If the regression gate is on, run `python3 .agent/scripts/bench.py gate --repo-root .`.

### 5. Benchmark result and report

Read **Benchmark after conversion** and the **Agent report**.

- Confirm that every target built and ran. No target should be skipped or failed.
- Confirm that the benchmark still does the same amount of work. Check that the loop count, target list and benchmark flags did not change to hide a slowdown or skip work.
- Compare the converted function's self time with the baseline. Record whether it is faster or slower. A slower correct result may still be acceptable, but it needs a clear reason.
- Check that the agent report lists changed files, commands run, test results and remaining risks.
- Check that the pull request title and body match the requested hotspot. There should be no extra converted function.

### 6. Stop and reject the pull request if you see

- Changed tests, skipped checks or altered expected outputs.
- Workflow or agent helper script changes.
- Two definitions of the same function, or a test that still links the old C version.
- A test build that does not link the Rust library.
- A changed public function signature or header break.
- A panic, unchecked pointer or unexplained `unsafe` block.
- Rust code that changes constants, loop limits, integer widths or error behavior.
- A benchmark result that looks faster because work was removed or optimized away.
- A registry that says `converted` without passing tests and a fresh benchmark.

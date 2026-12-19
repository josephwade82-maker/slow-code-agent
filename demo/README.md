# Slow-code demo project

This small project contains one benchmark sample in each supported language:

| File | Function | Language |
| --- | --- | --- |
| `bench/bench_c.c` | `slow_c` | C |
| `bench/bench_cpp.cpp` | `slow_cpp` | C++ |
| `bench/bench_objc.m` | `slow_objc` | Objective-C |

Each sample runs a deterministic loop for about 0.5-1 second, returns a checksum, and has a small test under `tests/`. The Objective-C sample uses only the C subset so it builds with GNU Objective-C on Linux without Foundation or Apple frameworks. The `.m` extension still checks the Objective-C compiler path in `setup.sh` and `bench.py`.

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

This runs the setup self-test, benchmark tests, comment tests, conversion tests, setup script tests and workflow checks without changing a real repository. See `.agent/README.md` for details.

For a short one-command demo check, run this from the package folder:

```bash
./run-demo.sh
```

This copies the demo into a temporary repository and runs setup, tool check, sample tests, tracker, report check and the gate. It removes the temporary repository when it exits.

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

You can also run `./verify-demo.sh` directly. It copies the demo into a temporary git repository and runs setup, doctor, tracker, report, a real regression gate check, demo tests, package tests and the setup self-test. The gate check raises the `slow_c` workload, checks the failed gate output, the report and exit code 1, then restores the baseline. It removes the temporary repository on success. Add `--keep` to keep the temporary repository and a copy of the failed gate report for inspection.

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

## End-to-end conversion request

A real conversion needs a remote repository, a Freebuff/Codebuff API key and the workflow setup from `.agent/README.md`. For step-by-step checklists for each platform, see [GitHub and Forgejo live conversion checklists](../.agent/README.md#live-conversion-checklists).

1. Create a test repository on GitHub or Forgejo. Do not use a production repository.
2. Push the committed demo repository from the local steps above to the remote `main` branch.
3. Add the `CODEBUFF_API_KEY` repository secret and enable pull request creation as described in `.agent/README.md`.
4. Wait for the benchmark workflow on `main` to finish and commit the tracking state. Pull those commits locally if you want to inspect them. You can also open the workflow run and download the `slow-code-benchmark` artifact to inspect `hotspots.json` and `HOTSPOTS.md`. On both GitHub and Forgejo, look for the **Artifacts** section on the run details page.
5. Open the **Actions** tab, select **Slow-code benchmark agent**, choose **Run workflow**, and set `convert` to `top`.
6. Watch the `convert` job. It should run the agent, rerun the benchmark, run the test command reported by the agent (the demo test command is `sh tests/run_tests.sh`), mark the hotspot as converted, push a branch and open a pull request.
7. Check the pull request. It should contain the Rust change, build wiring, the updated registry and a summary with tests and benchmark results. Run `sh tests/run_tests.sh` on the pull request branch to confirm the demo tests pass.
8. Clean up the test after you finish. Do not merge the conversion pull request. The initial benchmark workflow on `main` commits tracking changes to `main`. The conversion run commits its registry changes on the conversion branch and pull request.

   **Close the pull request and delete the branch:**

   - On GitHub: open the pull request, click **Close pull request**, then click **Delete branch**. If your account has the GitHub CLI, run `gh pr close <pr-number> --delete-branch`.
   - On Forgejo: open the pull request, click **Close pull request**, then delete the branch with **Delete branch** if shown.
   - If the branch still exists, delete it from the remote:

     ```bash
     git push origin --delete agent/rust-convert-<run-id>-<attempt>-<timestamp>
     git branch -D agent/rust-convert-<run-id>-<attempt>-<timestamp>  # only if it exists locally
     ```

     You can find the branch name on the pull request page. It starts with `agent/rust-convert-`.

   **Remove the tracking changes from `main`:**

   The benchmark workflow commits tracking data with the message `chore(agent): update slow-code hotspots`. For a disposable test repository, reset `main` to the commit before the first tracking commit:

   ```bash
   git fetch origin
   git checkout main
   git pull --ff-only origin main
   git log --oneline -- .agent/state/hotspots.json .agent/state/HOTSPOTS.md
   git reset --hard <baseline-commit>
   git push --force-with-lease origin main
   ```

   Use the commit before the first `chore(agent): update slow-code hotspots` commit as `<baseline-commit>`. If the repository has other work you must keep, revert the tracking commits instead of resetting `main`: run `git revert <tracking-commit>`, then push. Optionally remove local conversion output with `rm -rf .agent/out .agent/build`.

If the agent converts a benchmark function, it may update `.agent/config.json` and `tests/run_tests.sh` so the existing tests link the new Rust library. Those are product/build changes and are allowed by the conversion checks. Do not edit the workflow files or `.agent` helper scripts during a conversion request.

The conversion job already reruns the benchmark after the conversion. The optional regression gate applies to benchmark job runs after you enable it; see the root `.agent/README.md` for details.

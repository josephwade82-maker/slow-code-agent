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

The Objective-C test needs `gobjc`. If it is missing, `setup.sh --check` fails and the Objective-C test cannot build.

## Local check without a remote repository

Run these steps from the package folder (the folder that contains `setup.sh`, `.agent/`, `.github/` and `.forgejo/`).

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

4. Optional: test the regression gate setting. Set `"regression_gate": true` in `.agent/config.json`, run `bench.py run` again, then run `bench.py gate`. With a stable workload and no regression, the gate passes. To see a failure, raise the default iteration count in one benchmark, for example from `500000000u` to `600000000u`, run `bench.py run` again, then run `bench.py gate`. It exits with code 1 and lists the regressed hotspot. Restore the iteration count and run `bench.py run` again before continuing.

## End-to-end conversion request

A real conversion needs a remote repository, a Freebuff/Codebuff API key and the workflow setup from `.agent/README.md`.

1. Create a test repository on GitHub or Forgejo. Do not use a production repository.
2. Push the committed demo repository from the local steps above to the remote `main` branch.
3. Add the `CODEBUFF_API_KEY` repository secret and enable pull request creation as described in `.agent/README.md`.
4. Wait for the benchmark workflow on `main` to finish and commit the tracking state. Pull those commits locally if you want to inspect them.
5. Open the **Actions** tab, select **Slow-code benchmark agent**, choose **Run workflow**, and set `convert` to `top`.
6. Watch the `convert` job. It should run the agent, rerun the benchmark, run the test command reported by the agent (the demo test command is `sh tests/run_tests.sh`), mark the hotspot as converted, push a branch and open a pull request.
7. Check the pull request. It should contain the Rust change, build wiring, the updated registry and a summary with tests and benchmark results. Run `sh tests/run_tests.sh` on the pull request branch to confirm the demo tests pass.

If the agent converts a benchmark function, it may update `.agent/config.json` and `tests/run_tests.sh` so the existing tests link the new Rust library. Those are product/build changes and are allowed by the conversion checks. Do not edit the workflow files or `.agent` helper scripts during a conversion request.

The conversion job already reruns the benchmark after the conversion. The optional regression gate applies to benchmark job runs after you enable it; see the root `.agent/README.md` for details.

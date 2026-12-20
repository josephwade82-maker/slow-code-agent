# Slow-code hotspots

- Run: `4f068ec0107c` (ok) at 2026-12-20T13:12:37Z
- Commit: `acee3e8f4a08` on `main`
- Total sampled self time: **1.95 s** across 3 target(s)
- Tracked hotspots: **3** total, **3** seen in this run

## Slowest functions in this run

| Rank | ID | Target | Function | Location | Self time (s) | Share | Calls | vs previous seen run | Status |
| ---: | --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 1 | `729ddcfcde3b` | `bench-bench_cpp-cpp` | `slow_cpp(unsigned int)` | `demo/bench/bench_cpp.cpp:21` | 0.660 | 100.00% | 1 | -25.8% | open |
| 2 | `61c231599d21` | `bench-bench_objc-objc` | `slow_objc` | `demo/bench/bench_objc.m:21` | 0.650 | 100.00% | 1 | -27.0% | open |
| 3 | `7b0b1bbe1aa3` | `bench-bench_c-c` | `slow_c` | `demo/bench/bench_c.c:20` | 0.640 | 100.00% | 1 | -30.4% | open |

## Targets

| Target | Status | Language | Runs | Self time (s) | Hotspots | Notes |
| --- | --- | --- | ---: | ---: | ---: | --- |
| `bench-bench_c-c` | ok | c | 1 | 0.640 | 1 | - |
| `bench-bench_cpp-cpp` | ok | cpp | 1 | 0.660 | 1 | - |
| `bench-bench_objc-objc` | ok | objc | 1 | 0.650 | 1 | - |

## Convert the slowest code to Rust

A conversion only runs when you request it. Use a hotspot ID, rank, function name, or `top`:

```bash
# GitHub: Actions -> Slow-code benchmark agent -> Run workflow -> convert = 729ddcfcde3b
# Forgejo: Actions -> Slow-code benchmark agent -> Run workflow -> convert field
# Or ask Freebuff: "Convert hotspot 729ddcfcde3b to Rust"
```

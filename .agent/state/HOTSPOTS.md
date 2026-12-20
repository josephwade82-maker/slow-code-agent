# Slow-code hotspots

- Run: `48612e2f86d5` (ok) at 2026-12-20T13:14:53Z
- Commit: `a7ad2fe4fef2` on `main`
- Total sampled self time: **1.51 s** across 3 target(s)
- Tracked hotspots: **3** total, **3** seen in this run

## Slowest functions in this run

| Rank | ID | Target | Function | Location | Self time (s) | Share | Calls | vs previous seen run | Status |
| ---: | --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 1 | `729ddcfcde3b` | `bench-bench_cpp-cpp` | `slow_cpp(unsigned int)` | `demo/bench/bench_cpp.cpp:16` | 0.520 | 100.00% | 1 | -21.2% | open |
| 2 | `7b0b1bbe1aa3` | `bench-bench_c-c` | `slow_c` | `demo/bench/bench_c.c:16` | 0.500 | 100.00% | 1 | -21.9% | open |
| 3 | `61c231599d21` | `bench-bench_objc-objc` | `slow_objc` | `demo/bench/bench_objc.m:19` | 0.490 | 100.00% | 1 | -24.6% | open |

## Targets

| Target | Status | Language | Runs | Self time (s) | Hotspots | Notes |
| --- | --- | --- | ---: | ---: | ---: | --- |
| `bench-bench_c-c` | ok | c | 1 | 0.500 | 1 | - |
| `bench-bench_cpp-cpp` | ok | cpp | 1 | 0.520 | 1 | - |
| `bench-bench_objc-objc` | ok | objc | 1 | 0.490 | 1 | - |

## Convert the slowest code to Rust

A conversion only runs when you request it. Use a hotspot ID, rank, function name, or `top`:

```bash
# GitHub: Actions -> Slow-code benchmark agent -> Run workflow -> convert = 729ddcfcde3b
# Forgejo: Actions -> Slow-code benchmark agent -> Run workflow -> convert field
# Or ask Freebuff: "Convert hotspot 729ddcfcde3b to Rust"
```

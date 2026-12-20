# Slow-code hotspots

- Run: `b9a51a6aac66` (ok) at 2026-12-20T14:12:51Z
- Commit: `962f5767f889` on `main`
- Total sampled self time: **1.73 s** across 4 target(s)
- Tracked hotspots: **4** total, **4** seen in this run

## Slowest functions in this run

| Rank | ID | Target | Function | Location | Self time (s) | Share | Calls | vs previous seen run | Status |
| ---: | --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 1 | `729ddcfcde3b` | `bench-bench_cpp-cpp` | `slow_cpp(unsigned int)` | `demo/bench/bench_cpp.cpp:20` | 0.450 | 100.00% | 1 | -49.4% | open |
| 2 | `7b0b1bbe1aa3` | `bench-bench_c-c` | `slow_c` | `demo/bench/bench_c.c:16` | 0.440 | 100.00% | 1 | -51.1% | open |
| 3 | `61c231599d21` | `bench-bench_objc-objc` | `slow_objc` | `demo/bench/bench_objc.m:19` | 0.430 | 100.00% | 1 | -52.2% | open |
| 4 | `f15572c45fa6` | `bench-bench_objcpp-objcpp` | `slow_objcpp(unsigned int)` | `demo/bench/bench_objcpp.mm:19` | 0.410 | 100.00% | 1 | new | open |

New hotspots: `f15572c45fa6`

## Targets

| Target | Status | Language | Runs | Self time (s) | Hotspots | Notes |
| --- | --- | --- | ---: | ---: | ---: | --- |
| `bench-bench_c-c` | ok | c | 1 | 0.440 | 1 | - |
| `bench-bench_cpp-cpp` | ok | cpp | 1 | 0.450 | 1 | - |
| `bench-bench_objc-objc` | ok | objc | 1 | 0.430 | 1 | - |
| `bench-bench_objcpp-objcpp` | ok | objcpp | 1 | 0.410 | 1 | - |

## Convert the slowest code to Rust

A conversion only runs when you request it. Use a hotspot ID, rank, function name, or `top`:

```bash
# GitHub: Actions -> Slow-code benchmark agent -> Run workflow -> convert = 729ddcfcde3b
# Forgejo: Actions -> Slow-code benchmark agent -> Run workflow -> convert field
# Or ask Freebuff: "Convert hotspot 729ddcfcde3b to Rust"
```

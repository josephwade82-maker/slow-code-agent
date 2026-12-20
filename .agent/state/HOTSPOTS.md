# Slow-code hotspots

- Run: `d3d36512b630` (ok) at 2026-12-20T14:25:57Z
- Commit: `bf6487045127` on `main`
- Total sampled self time: **2.07 s** across 4 target(s)
- Tracked hotspots: **4** total, **4** seen in this run

## Slowest functions in this run

| Rank | ID | Target | Function | Location | Self time (s) | Share | Calls | vs previous seen run | Status |
| ---: | --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 1 | `61c231599d21` | `bench-bench_objc-objc` | `slow_objc` | `demo/bench/bench_objc.m:24` | 0.540 | 100.00% | 1 | +35.0% | open |
| 2 | `729ddcfcde3b` | `bench-bench_cpp-cpp` | `slow_cpp(unsigned int)` | `demo/bench/bench_cpp.cpp:21` | 0.520 | 100.00% | 1 | +30.0% | open |
| 3 | `f15572c45fa6` | `bench-bench_objcpp-objcpp` | `slow_objcpp(unsigned int)` | `demo/bench/bench_objcpp.mm:23` | 0.510 | 100.00% | 1 | +24.4% | open |
| 4 | `7b0b1bbe1aa3` | `bench-bench_c-c` | `slow_c` | `demo/bench/bench_c.c:16` | 0.500 | 100.00% | 1 | +22.0% | open |

- Regression: `slow_objc` (`61c231599d21`) is +35.0% versus the previous seen run.
- Regression: `slow_cpp(unsigned int)` (`729ddcfcde3b`) is +30.0% versus the previous seen run.
- Regression: `slow_objcpp(unsigned int)` (`f15572c45fa6`) is +24.4% versus the previous seen run.
- Regression: `slow_c` (`7b0b1bbe1aa3`) is +22.0% versus the previous seen run.

## Targets

| Target | Status | Language | Runs | Self time (s) | Hotspots | Notes |
| --- | --- | --- | ---: | ---: | ---: | --- |
| `bench-bench_c-c` | ok | c | 1 | 0.500 | 1 | - |
| `bench-bench_cpp-cpp` | ok | cpp | 1 | 0.520 | 1 | - |
| `bench-bench_objc-objc` | ok | objc | 1 | 0.540 | 1 | - |
| `bench-bench_objcpp-objcpp` | ok | objcpp | 1 | 0.510 | 1 | - |

## Convert the slowest code to Rust

A conversion only runs when you request it. Use a hotspot ID, rank, function name, or `top`:

```bash
# GitHub: Actions -> Slow-code benchmark agent -> Run workflow -> convert = 61c231599d21
# Forgejo: Actions -> Slow-code benchmark agent -> Run workflow -> convert field
# Or ask Freebuff: "Convert hotspot 61c231599d21 to Rust"
```

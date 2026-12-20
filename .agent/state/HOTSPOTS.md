# Slow-code hotspots

- Run: `1938efc3dfef` (ok) at 2026-12-20T14:37:34Z
- Commit: `34c20cdc3aad` on `main`
- Total sampled self time: **1.93 s** across 4 target(s)
- Tracked hotspots: **4** total, **4** seen in this run

## Slowest functions in this run

| Rank | ID | Target | Function | Location | Self time (s) | Share | Calls | vs previous seen run | Status |
| ---: | --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 1 | `61c231599d21` | `bench-bench_objc-objc` | `slow_objc` | `demo/bench/bench_objc.m:24` | 0.490 | 100.00% | 1 | -2.0% | open |
| 2 | `7b0b1bbe1aa3` | `bench-bench_c-c` | `slow_c` | `demo/bench/bench_c.c:16` | 0.480 | 100.00% | 1 | -7.7% | open |
| 3 | `729ddcfcde3b` | `bench-bench_cpp-cpp` | `slow_cpp(unsigned int)` | `demo/bench/bench_cpp.cpp:20` | 0.480 | 100.00% | 1 | -7.7% | open |
| 4 | `f15572c45fa6` | `bench-bench_objcpp-objcpp` | `slow_objcpp(unsigned int)` | `demo/bench/bench_objcpp.mm:23` | 0.480 | 100.00% | 1 | -11.1% | open |

## Targets

| Target | Status | Language | Runs | Self time (s) | Hotspots | Notes |
| --- | --- | --- | ---: | ---: | ---: | --- |
| `bench-bench_c-c` | ok | c | 1 | 0.480 | 1 | - |
| `bench-bench_cpp-cpp` | ok | cpp | 1 | 0.480 | 1 | - |
| `bench-bench_objc-objc` | ok | objc | 1 | 0.490 | 1 | - |
| `bench-bench_objcpp-objcpp` | ok | objcpp | 1 | 0.480 | 1 | - |

## Convert the slowest code to Rust

A conversion only runs when you request it. Use a hotspot ID, rank, function name, or `top`:

```bash
# GitHub: Actions -> Slow-code benchmark agent -> Run workflow -> convert = 61c231599d21
# Forgejo: Actions -> Slow-code benchmark agent -> Run workflow -> convert field
# Or ask Freebuff: "Convert hotspot 61c231599d21 to Rust"
```

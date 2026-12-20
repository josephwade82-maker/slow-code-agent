# Slow-code hotspots

- Run: `62e92617a84f` (ok) at 2026-12-20T14:21:02Z
- Commit: `711cb5fc314e` on `main`
- Total sampled self time: **1.62 s** across 4 target(s)
- Tracked hotspots: **4** total, **4** seen in this run

## Slowest functions in this run

| Rank | ID | Target | Function | Location | Self time (s) | Share | Calls | vs previous seen run | Status |
| ---: | --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 1 | `7b0b1bbe1aa3` | `bench-bench_c-c` | `slow_c` | `demo/bench/bench_c.c:16` | 0.410 | 100.00% | 1 | -54.9% | open |
| 2 | `f15572c45fa6` | `bench-bench_objcpp-objcpp` | `slow_objcpp(unsigned int)` | `demo/bench/bench_objcpp.mm:19` | 0.410 | 100.00% | 1 | -54.4% | open |
| 3 | `729ddcfcde3b` | `bench-bench_cpp-cpp` | `slow_cpp(unsigned int)` | `demo/bench/bench_cpp.cpp:16` | 0.400 | 100.00% | 1 | -55.1% | open |
| 4 | `61c231599d21` | `bench-bench_objc-objc` | `slow_objc` | `demo/bench/bench_objc.m:19` | 0.400 | 100.00% | 1 | -55.6% | open |

## Targets

| Target | Status | Language | Runs | Self time (s) | Hotspots | Notes |
| --- | --- | --- | ---: | ---: | ---: | --- |
| `bench-bench_c-c` | ok | c | 1 | 0.410 | 1 | - |
| `bench-bench_cpp-cpp` | ok | cpp | 1 | 0.400 | 1 | - |
| `bench-bench_objc-objc` | ok | objc | 1 | 0.400 | 1 | - |
| `bench-bench_objcpp-objcpp` | ok | objcpp | 1 | 0.410 | 1 | - |

## Convert the slowest code to Rust

A conversion only runs when you request it. Use a hotspot ID, rank, function name, or `top`:

```bash
# GitHub: Actions -> Slow-code benchmark agent -> Run workflow -> convert = 7b0b1bbe1aa3
# Forgejo: Actions -> Slow-code benchmark agent -> Run workflow -> convert field
# Or ask Freebuff: "Convert hotspot 7b0b1bbe1aa3 to Rust"
```

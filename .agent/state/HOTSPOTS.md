# Slow-code hotspots

- Run: `728c2c58f46f` (ok) at 2026-12-20T14:50:43Z
- Commit: `c6f45005882e` on `main`
- Total sampled self time: **2.09 s** across 4 target(s)
- Tracked hotspots: **4** total, **4** seen in this run

## Slowest functions in this run

| Rank | ID | Target | Function | Location | Self time (s) | Share | Calls | vs previous seen run | Status |
| ---: | --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 1 | `7b0b1bbe1aa3` | `bench-bench_c-c` | `slow_c` | `demo/bench/bench_c.c:20` | 0.530 | 100.00% | 1 | -19.7% | open |
| 2 | `f15572c45fa6` | `bench-bench_objcpp-objcpp` | `slow_objcpp(unsigned int)` | `demo/bench/bench_objcpp.mm:24` | 0.530 | 100.00% | 1 | -18.5% | open |
| 3 | `61c231599d21` | `bench-bench_objc-objc` | `slow_objc` | `demo/bench/bench_objc.m:24` | 0.520 | 100.00% | 1 | -22.4% | open |
| 4 | `729ddcfcde3b` | `bench-bench_cpp-cpp` | `slow_cpp(unsigned int)` | `demo/bench/bench_cpp.cpp:21` | 0.510 | 100.00% | 1 | -22.7% | open |

## Targets

| Target | Status | Language | Runs | Self time (s) | Hotspots | Notes |
| --- | --- | --- | ---: | ---: | ---: | --- |
| `bench-bench_c-c` | ok | c | 1 | 0.530 | 1 | - |
| `bench-bench_cpp-cpp` | ok | cpp | 1 | 0.510 | 1 | - |
| `bench-bench_objc-objc` | ok | objc | 1 | 0.520 | 1 | - |
| `bench-bench_objcpp-objcpp` | ok | objcpp | 1 | 0.530 | 1 | - |

## Convert the slowest code to Rust

A conversion only runs when you request it. Use a hotspot ID, rank, function name, or `top`:

```bash
# GitHub: Actions -> Slow-code benchmark agent -> Run workflow -> convert = 7b0b1bbe1aa3
# Forgejo: Actions -> Slow-code benchmark agent -> Run workflow -> convert field
# Or ask Freebuff: "Convert hotspot 7b0b1bbe1aa3 to Rust"
```

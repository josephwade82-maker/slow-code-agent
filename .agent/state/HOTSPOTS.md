# Slow-code hotspots

- Run: `6e8a11d4add1` (ok) at 2026-12-20T14:42:37Z
- Commit: `06f627b5d35c` on `main`
- Total sampled self time: **2.06 s** across 4 target(s)
- Tracked hotspots: **4** total, **4** seen in this run

## Slowest functions in this run

| Rank | ID | Target | Function | Location | Self time (s) | Share | Calls | vs previous seen run | Status |
| ---: | --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 1 | `7b0b1bbe1aa3` | `bench-bench_c-c` | `slow_c` | `demo/bench/bench_c.c:16` | 0.520 | 100.00% | 1 | -42.9% | open |
| 2 | `729ddcfcde3b` | `bench-bench_cpp-cpp` | `slow_cpp(unsigned int)` | `demo/bench/bench_cpp.cpp:21` | 0.520 | 100.00% | 1 | -42.2% | open |
| 3 | `61c231599d21` | `bench-bench_objc-objc` | `slow_objc` | `demo/bench/bench_objc.m:24` | 0.510 | 100.00% | 1 | -43.3% | open |
| 4 | `f15572c45fa6` | `bench-bench_objcpp-objcpp` | `slow_objcpp(unsigned int)` | `demo/bench/bench_objcpp.mm:19` | 0.510 | 100.00% | 1 | -42.7% | open |

## Targets

| Target | Status | Language | Runs | Self time (s) | Hotspots | Notes |
| --- | --- | --- | ---: | ---: | ---: | --- |
| `bench-bench_c-c` | ok | c | 1 | 0.520 | 1 | - |
| `bench-bench_cpp-cpp` | ok | cpp | 1 | 0.520 | 1 | - |
| `bench-bench_objc-objc` | ok | objc | 1 | 0.510 | 1 | - |
| `bench-bench_objcpp-objcpp` | ok | objcpp | 1 | 0.510 | 1 | - |

## Convert the slowest code to Rust

A conversion only runs when you request it. Use a hotspot ID, rank, function name, or `top`:

```bash
# GitHub: Actions -> Slow-code benchmark agent -> Run workflow -> convert = 7b0b1bbe1aa3
# Forgejo: Actions -> Slow-code benchmark agent -> Run workflow -> convert field
# Or ask Freebuff: "Convert hotspot 7b0b1bbe1aa3 to Rust"
```

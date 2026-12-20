# Slow-code hotspots

- Run: `a0ebf172786d` (ok) at 2026-12-20T14:30:13Z
- Commit: `bfbac8b42f1a` on `main`
- Total sampled self time: **2.08 s** across 4 target(s)
- Tracked hotspots: **4** total, **4** seen in this run

## Slowest functions in this run

| Rank | ID | Target | Function | Location | Self time (s) | Share | Calls | vs previous seen run | Status |
| ---: | --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 1 | `f15572c45fa6` | `bench-bench_objcpp-objcpp` | `slow_objcpp(unsigned int)` | `demo/bench/bench_objcpp.mm:19` | 0.540 | 100.00% | 1 | +5.9% | open |
| 2 | `7b0b1bbe1aa3` | `bench-bench_c-c` | `slow_c` | `demo/bench/bench_c.c:16` | 0.520 | 100.00% | 1 | +4.0% | open |
| 3 | `729ddcfcde3b` | `bench-bench_cpp-cpp` | `slow_cpp(unsigned int)` | `demo/bench/bench_cpp.cpp:16` | 0.520 | 100.00% | 1 | 0.0% | open |
| 4 | `61c231599d21` | `bench-bench_objc-objc` | `slow_objc` | `demo/bench/bench_objc.m:23` | 0.500 | 100.00% | 1 | -7.4% | open |

## Targets

| Target | Status | Language | Runs | Self time (s) | Hotspots | Notes |
| --- | --- | --- | ---: | ---: | ---: | --- |
| `bench-bench_c-c` | ok | c | 1 | 0.520 | 1 | - |
| `bench-bench_cpp-cpp` | ok | cpp | 1 | 0.520 | 1 | - |
| `bench-bench_objc-objc` | ok | objc | 1 | 0.500 | 1 | - |
| `bench-bench_objcpp-objcpp` | ok | objcpp | 1 | 0.540 | 1 | - |

## Convert the slowest code to Rust

A conversion only runs when you request it. Use a hotspot ID, rank, function name, or `top`:

```bash
# GitHub: Actions -> Slow-code benchmark agent -> Run workflow -> convert = f15572c45fa6
# Forgejo: Actions -> Slow-code benchmark agent -> Run workflow -> convert field
# Or ask Freebuff: "Convert hotspot f15572c45fa6 to Rust"
```

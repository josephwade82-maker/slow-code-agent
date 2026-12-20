# Slow-code hotspots

- Run: `d5e5ddfefccd` (ok) at 2026-12-20T14:16:25Z
- Commit: `bed00fd841d2` on `main`
- Total sampled self time: **3.60 s** across 4 target(s)
- Tracked hotspots: **4** total, **4** seen in this run

## Slowest functions in this run

| Rank | ID | Target | Function | Location | Self time (s) | Share | Calls | vs previous seen run | Status |
| ---: | --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 1 | `7b0b1bbe1aa3` | `bench-bench_c-c` | `slow_c` | `demo/bench/bench_c.c:20` | 0.910 | 100.00% | 1 | +106.8% | open |
| 2 | `61c231599d21` | `bench-bench_objc-objc` | `slow_objc` | `demo/bench/bench_objc.m:23` | 0.900 | 100.00% | 1 | +109.3% | open |
| 3 | `f15572c45fa6` | `bench-bench_objcpp-objcpp` | `slow_objcpp(unsigned int)` | `demo/bench/bench_objcpp.mm:23` | 0.900 | 100.00% | 1 | +119.5% | open |
| 4 | `729ddcfcde3b` | `bench-bench_cpp-cpp` | `slow_cpp(unsigned int)` | `demo/bench/bench_cpp.cpp:20` | 0.890 | 100.00% | 1 | +97.8% | open |

- Regression: `slow_c` (`7b0b1bbe1aa3`) is +106.8% versus the previous seen run.
- Regression: `slow_objc` (`61c231599d21`) is +109.3% versus the previous seen run.
- Regression: `slow_objcpp(unsigned int)` (`f15572c45fa6`) is +119.5% versus the previous seen run.
- Regression: `slow_cpp(unsigned int)` (`729ddcfcde3b`) is +97.8% versus the previous seen run.

## Targets

| Target | Status | Language | Runs | Self time (s) | Hotspots | Notes |
| --- | --- | --- | ---: | ---: | ---: | --- |
| `bench-bench_c-c` | ok | c | 1 | 0.910 | 1 | - |
| `bench-bench_cpp-cpp` | ok | cpp | 1 | 0.890 | 1 | - |
| `bench-bench_objc-objc` | ok | objc | 1 | 0.900 | 1 | - |
| `bench-bench_objcpp-objcpp` | ok | objcpp | 1 | 0.900 | 1 | - |

## Convert the slowest code to Rust

A conversion only runs when you request it. Use a hotspot ID, rank, function name, or `top`:

```bash
# GitHub: Actions -> Slow-code benchmark agent -> Run workflow -> convert = 7b0b1bbe1aa3
# Forgejo: Actions -> Slow-code benchmark agent -> Run workflow -> convert field
# Or ask Freebuff: "Convert hotspot 7b0b1bbe1aa3 to Rust"
```

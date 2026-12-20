# Slow-code hotspots

- Run: `a5db26e29c8d` (ok) at 2026-12-20T13:58:17Z
- Commit: `2018c4a0ec5b` on `main`
- Total sampled self time: **2.03 s** across 3 target(s)
- Tracked hotspots: **3** total, **3** seen in this run

## Slowest functions in this run

| Rank | ID | Target | Function | Location | Self time (s) | Share | Calls | vs previous seen run | Status |
| ---: | --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 1 | `7b0b1bbe1aa3` | `bench-bench_c-c` | `slow_c` | `demo/bench/bench_c.c:20` | 0.690 | 100.00% | 1 | +1.5% | open |
| 2 | `729ddcfcde3b` | `bench-bench_cpp-cpp` | `slow_cpp(unsigned int)` | `demo/bench/bench_cpp.cpp:20` | 0.680 | 100.00% | 1 | -5.6% | open |
| 3 | `61c231599d21` | `bench-bench_objc-objc` | `slow_objc` | `demo/bench/bench_objc.m:23` | 0.660 | 100.00% | 1 | -7.0% | open |

## Targets

| Target | Status | Language | Runs | Self time (s) | Hotspots | Notes |
| --- | --- | --- | ---: | ---: | ---: | --- |
| `bench-bench_c-c` | ok | c | 1 | 0.690 | 1 | - |
| `bench-bench_cpp-cpp` | ok | cpp | 1 | 0.680 | 1 | - |
| `bench-bench_objc-objc` | ok | objc | 1 | 0.660 | 1 | - |

## Convert the slowest code to Rust

A conversion only runs when you request it. Use a hotspot ID, rank, function name, or `top`:

```bash
# GitHub: Actions -> Slow-code benchmark agent -> Run workflow -> convert = 7b0b1bbe1aa3
# Forgejo: Actions -> Slow-code benchmark agent -> Run workflow -> convert field
# Or ask Freebuff: "Convert hotspot 7b0b1bbe1aa3 to Rust"
```

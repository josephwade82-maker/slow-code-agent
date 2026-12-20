# Slow-code hotspots

- Run: `42516d755b14` (ok) at 2026-12-20T13:54:36Z
- Commit: `8654b9e426ef` on `main`
- Total sampled self time: **2.11 s** across 3 target(s)
- Tracked hotspots: **3** total, **3** seen in this run

## Slowest functions in this run

| Rank | ID | Target | Function | Location | Self time (s) | Share | Calls | vs previous seen run | Status |
| ---: | --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 1 | `729ddcfcde3b` | `bench-bench_cpp-cpp` | `slow_cpp(unsigned int)` | `demo/bench/bench_cpp.cpp:14` | 0.720 | 100.00% | 1 | +38.5% | open |
| 2 | `61c231599d21` | `bench-bench_objc-objc` | `slow_objc` | `demo/bench/bench_objc.m:17` | 0.710 | 100.00% | 1 | +44.9% | open |
| 3 | `7b0b1bbe1aa3` | `bench-bench_c-c` | `slow_c` | `demo/bench/bench_c.c:14` | 0.680 | 100.00% | 1 | +36.0% | open |

- Regression: `slow_cpp(unsigned int)` (`729ddcfcde3b`) is +38.5% versus the previous seen run.
- Regression: `slow_objc` (`61c231599d21`) is +44.9% versus the previous seen run.
- Regression: `slow_c` (`7b0b1bbe1aa3`) is +36.0% versus the previous seen run.

## Targets

| Target | Status | Language | Runs | Self time (s) | Hotspots | Notes |
| --- | --- | --- | ---: | ---: | ---: | --- |
| `bench-bench_c-c` | ok | c | 1 | 0.680 | 1 | - |
| `bench-bench_cpp-cpp` | ok | cpp | 1 | 0.720 | 1 | - |
| `bench-bench_objc-objc` | ok | objc | 1 | 0.710 | 1 | - |

## Convert the slowest code to Rust

A conversion only runs when you request it. Use a hotspot ID, rank, function name, or `top`:

```bash
# GitHub: Actions -> Slow-code benchmark agent -> Run workflow -> convert = 729ddcfcde3b
# Forgejo: Actions -> Slow-code benchmark agent -> Run workflow -> convert field
# Or ask Freebuff: "Convert hotspot 729ddcfcde3b to Rust"
```

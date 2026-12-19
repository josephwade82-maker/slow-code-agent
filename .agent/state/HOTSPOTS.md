# Slow-code hotspots

- Run: `4e716a8c2ded` (ok) at 2026-12-19T23:17:28Z
- Commit: `038a027e8c0e` on `main`
- Total sampled self time: **2.70 s** across 3 target(s)
- Tracked hotspots: **3** total, **3** seen in this run

## Slowest functions in this run

| Rank | ID | Target | Function | Location | Self time (s) | Share | Calls | vs previous seen run | Status |
| ---: | --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 1 | `7b0b1bbe1aa3` | `bench-bench_c-c` | `slow_c` | `demo/bench/bench_c.c:20` | 0.920 | 100.00% | 1 | new | open |
| 2 | `729ddcfcde3b` | `bench-bench_cpp-cpp` | `slow_cpp(unsigned int)` | `demo/bench/bench_cpp.cpp:20` | 0.890 | 100.00% | 1 | new | open |
| 3 | `61c231599d21` | `bench-bench_objc-objc` | `slow_objc` | `demo/bench/bench_objc.m:23` | 0.890 | 100.00% | 1 | new | open |

New hotspots: `7b0b1bbe1aa3`, `729ddcfcde3b`, `61c231599d21`

## Targets

| Target | Status | Language | Runs | Self time (s) | Hotspots | Notes |
| --- | --- | --- | ---: | ---: | ---: | --- |
| `bench-bench_c-c` | ok | c | 1 | 0.920 | 1 | - |
| `bench-bench_cpp-cpp` | ok | cpp | 1 | 0.890 | 1 | - |
| `bench-bench_objc-objc` | ok | objc | 1 | 0.890 | 1 | - |

## Convert the slowest code to Rust

A conversion only runs when you request it. Use a hotspot ID, rank, function name, or `top`:

```bash
# GitHub: Actions -> Slow-code benchmark agent -> Run workflow -> convert = 7b0b1bbe1aa3
# Forgejo: Actions -> Slow-code benchmark agent -> Run workflow -> convert field
# Or ask Freebuff: "Convert hotspot 7b0b1bbe1aa3 to Rust"
```

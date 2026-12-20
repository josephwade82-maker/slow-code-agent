#!/usr/bin/env python3
"""Collect repeated baseline timings for one benchmark target and print a noise summary."""

from __future__ import annotations

import argparse
import importlib.util
import shutil
import statistics
import sys
from pathlib import Path
from typing import Any


def load_bench_module(repo_root: Path) -> Any:
    bench_path = repo_root / ".agent" / "scripts" / "bench.py"
    if not bench_path.is_file():
        raise RuntimeError(f"bench.py not found at {bench_path}. Run setup.sh in the repository first.")
    spec = importlib.util.spec_from_file_location("slow_code_bench", bench_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {bench_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def summarize(values: list[float]) -> dict[str, float]:
    count = len(values)
    mean = sum(values) / count if count else 0.0
    stdev = statistics.stdev(values) if count > 1 else 0.0
    low = min(values) if values else 0.0
    high = max(values) if values else 0.0
    return {
        "mean": mean,
        "median": statistics.median(values) if values else 0.0,
        "min": low,
        "max": high,
        "stddev": stdev,
        "cv_percent": (100.0 * stdev / mean) if mean > 0 else 0.0,
        "spread_percent": (100.0 * (high - low) / mean) if mean > 0 else 0.0,
    }


def format_stats(values: list[float], unit: str = "s") -> str:
    stats = summarize(values)
    return (
        f"mean={stats['mean']:.4f}{unit} "
        f"min={stats['min']:.4f}{unit} "
        f"median={stats['median']:.4f}{unit} "
        f"max={stats['max']:.4f}{unit} "
        f"stddev={stats['stddev']:.4f}{unit} "
        f"cv={stats['cv_percent']:.1f}% "
        f"spread={stats['spread_percent']:.1f}%"
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Run one benchmark target several times without changing the registry, "
            "then print the run-to-run noise summary."
        )
    )
    parser.add_argument("--repo-root", default=".", help="repository root (default: current directory)")
    parser.add_argument("--config", default=None, help="config path (default: .agent/config.json)")
    parser.add_argument(
        "--target",
        default=None,
        help="target name to measure (optional when the repository has exactly one target)",
    )
    parser.add_argument(
        "--samples",
        type=int,
        default=5,
        help="number of benchmark runs to collect (default: 5)",
    )
    parser.add_argument("--hotspots", type=int, default=10, help="number of hotspot functions to summarize (default: 10)")
    args = parser.parse_args(argv)
    if args.samples < 1:
        parser.error("--samples must be a positive number")
    if args.hotspots < 1:
        parser.error("--hotspots must be a positive number")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        root = Path(args.repo_root).resolve()
        if not root.is_dir():
            raise RuntimeError(f"repository root does not exist: {args.repo_root}")
        bench = load_bench_module(root)
        config_path = bench.resolve_cli_path(root, args.config, ".agent/config.json")
        cfg = bench.load_config(root, config_path)
        targets, notes = bench.resolve_targets(root, cfg)
        for note in notes:
            print(f"note: {note}")
        if not targets:
            raise RuntimeError("no benchmark targets found; configure targets in .agent/config.json")

        target = None
        if args.target:
            target = next((item for item in targets if item.get("name") == args.target), None)
            if target is None:
                names = ", ".join(str(item.get("name")) for item in targets)
                raise RuntimeError(f"target '{args.target}' not found. Available targets: {names}")
        elif len(targets) == 1:
            target = targets[0]
        else:
            names = ", ".join(str(item.get("name")) for item in targets)
            raise RuntimeError(f"choose one target with --target. Available targets: {names}")

        gprof = shutil.which("gprof")
        if not gprof:
            raise RuntimeError("gprof not found. Install binutils first.")

        name = str(target["name"])
        print(f"Target: {name}")
        print(f"Repository: {root}")
        print(f"Config: {config_path}")
        print(f"Samples: {args.samples}")
        print()

        elapsed_values: list[float] = []
        self_values: list[float] = []
        hotspot_values: dict[tuple[str, str], list[float]] = {}
        hotspot_locations: dict[tuple[str, str], str] = {}
        for index in range(1, args.samples + 1):
            records, result, warnings = bench.profile_target(root, cfg, target, gprof)
            for warning in warnings:
                print(f"warning: {warning}")
            elapsed = float(result.get("elapsed_seconds") or 0.0)
            total_self = float(result.get("total_self_seconds") or 0.0)
            elapsed_values.append(elapsed)
            self_values.append(total_self)
            for record in records:
                key = (str(record.get("function") or "?"), str(record.get("file") or "unresolved"))
                hotspot_values.setdefault(key, []).append(float(record.get("self_seconds") or 0.0))
                line = record.get("line")
                location = f"{key[1]}:{line}" if line else key[1]
                hotspot_locations[key] = location
            print(
                f"Sample {index}/{args.samples}: elapsed={elapsed:.4f}s "
                f"total_self={total_self:.4f}s hotspots={len(records)}"
            )

        print()
        print(f"Noise summary for target '{name}'")
        print(f"  elapsed seconds: {format_stats(elapsed_values)}")
        print(f"  total self seconds: {format_stats(self_values)}")
        ranked = sorted(hotspot_values.items(), key=lambda item: (-sum(item[1]) / len(item[1]), item[0]))
        if ranked:
            print(f"  hotspot self seconds (top {min(args.hotspots, len(ranked))}):")
            for (function, _file), values in ranked[: args.hotspots]:
                location = hotspot_locations[(function, _file)]
                print(f"    {function} ({location}, n={len(values)}): {format_stats(values)}")
        else:
            print("  hotspot self seconds: no positive function samples were recorded")
        print()
        print(
            "Set regression_percent above the observed spread and regression_min_seconds "
            "above small function times. Repeat the samples before you enable regression_gate."
        )
        return 0
    except KeyboardInterrupt:
        print("measure-baseline.py: interrupted", file=sys.stderr)
        return 130
    except Exception as exc:
        message = str(exc)
        print(f"measure-baseline.py: {message}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

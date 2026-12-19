#!/usr/bin/env python3
"""Automated tests for .agent/scripts/bench.py.

Run from the package folder:
    python3 -m unittest discover -s tests -p "test_*.py" -v
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCH_PATH = ROOT / ".agent" / "scripts" / "bench.py"

spec = importlib.util.spec_from_file_location("slow_code_bench", BENCH_PATH)
bench = importlib.util.module_from_spec(spec)
sys.modules["slow_code_bench"] = bench
spec.loader.exec_module(bench)


def make_config(**overrides):
    cfg = dict(bench.DEFAULT_CONFIG)
    cfg.update(overrides)
    return cfg


def new_state():
    return {"schema_version": 1, "updated_at": None, "last_run": None, "hotspots": []}


def current_item(function="slow_c", self_seconds=0.2, *, target="bench", file_name="bench.c", line=10):
    return {
        "target": target,
        "function": function,
        "language": "c",
        "file": file_name,
        "line": line,
        "file_source": "gprof-line",
        "self_seconds": self_seconds,
        "percent": 100.0,
        "calls": 1,
    }


def run_update(state, items, *, cfg=None, run_id="run-1", at="2026-01-01T00:00:00Z", commit="abc123"):
    meta = {
        "id": run_id,
        "at": at,
        "commit": commit,
        "branch": "main",
        "status": "ok",
        "warnings": [],
        "errors": [],
        "targets": [],
    }
    bench.update_state(state, items, meta, cfg or make_config())
    return meta


class HotspotTrackingTests(unittest.TestCase):
    def test_new_hotspot_is_tracked_and_reported(self):
        state = new_state()
        meta = run_update(state, [current_item()])

        self.assertEqual(len(state["hotspots"]), 1)
        hotspot = state["hotspots"][0]
        self.assertEqual(meta["new_hotspot_ids"], [hotspot["id"]])
        self.assertEqual(meta["regressed_hotspot_ids"], [])
        self.assertEqual(meta["regressions"], [])
        self.assertFalse(meta["regression_gate"]["failed"])
        self.assertEqual(hotspot["function"], "slow_c")
        self.assertEqual(hotspot["status"], "open")
        self.assertEqual(hotspot["runs_seen"], 1)
        self.assertEqual(len(hotspot["history"]), 1)
        self.assertEqual(hotspot["last_rank"], 1)

        report = bench.render_markdown(state)
        self.assertIn("slow_c", report)
        self.assertIn("New hotspots:", report)
        self.assertNotIn("Regression:", report)

    def test_history_grows_and_ranks_follow_the_latest_run(self):
        state = new_state()
        run_update(state, [current_item("slow_c", 0.20), current_item("helper_c", 0.10, file_name="helper.c")])
        slow_id = bench.hotspot_id("bench", "slow_c", "bench.c")

        cfg = make_config(regression_percent=200.0)
        meta = run_update(
            state,
            [current_item("helper_c", 0.22, file_name="helper.c"), current_item("slow_c", 0.21)],
            cfg=cfg,
            run_id="run-2",
            at="2026-01-02T00:00:00Z",
        )

        self.assertEqual(meta["regressed_hotspot_ids"], [])
        by_id = {h["id"]: h for h in state["hotspots"]}
        self.assertEqual(by_id[slow_id]["runs_seen"], 2)
        self.assertEqual(len(by_id[slow_id]["history"]), 2)
        self.assertEqual(by_id[slow_id]["last_run_id"], "run-2")
        self.assertEqual(by_id[slow_id]["last_rank"], 2)
        self.assertEqual(state["hotspots"][0]["function"], "helper_c")
        self.assertEqual(state["hotspots"][0]["last_rank"], 1)

    def test_regression_details_gate_and_report(self):
        state = new_state()
        run_update(state, [current_item("slow_c", 0.10)])
        cfg = make_config(regression_gate=True, regression_percent=20.0, regression_min_seconds=0.05)

        meta = run_update(state, [current_item("slow_c", 0.15)], cfg=cfg, run_id="run-2")

        hid = bench.hotspot_id("bench", "slow_c", "bench.c")
        self.assertEqual(meta["regressed_hotspot_ids"], [hid])
        detail = meta["regressions"][0]
        self.assertEqual(detail["id"], hid)
        self.assertEqual(detail["function"], "slow_c")
        self.assertAlmostEqual(detail["previous_seconds"], 0.10)
        self.assertAlmostEqual(detail["current_seconds"], 0.15)
        self.assertAlmostEqual(detail["change_percent"], 50.0)
        self.assertTrue(meta["regression_gate"]["failed"])

        report = bench.render_markdown(state)
        self.assertIn("## Regression gate", report)
        self.assertIn("**FAILED**", report)
        self.assertIn("slow_c", report)
        self.assertIn("+50.0%", report)

    def test_regression_below_min_seconds_is_ignored(self):
        state = new_state()
        run_update(state, [current_item("slow_c", 0.01)])
        cfg = make_config(regression_gate=True, regression_min_seconds=0.05)

        meta = run_update(state, [current_item("slow_c", 0.04)], cfg=cfg, run_id="run-2")

        self.assertEqual(meta["regressed_hotspot_ids"], [])
        self.assertFalse(meta["regression_gate"]["failed"])
        self.assertIn("**PASSED**", bench.render_markdown(state))

    def test_history_is_trimmed_to_max_history(self):
        state = new_state()
        cfg = make_config(max_history=2)
        run_update(state, [current_item("slow_c", 0.20)], cfg=cfg, run_id="run-1")
        run_update(state, [current_item("slow_c", 0.21)], cfg=cfg, run_id="run-2")
        run_update(state, [current_item("slow_c", 0.22)], cfg=cfg, run_id="run-3")

        history = state["hotspots"][0]["history"]
        self.assertEqual([point["run_id"] for point in history], ["run-2", "run-3"])

    def test_mark_updates_status_and_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_path = root / "hotspots.json"
            markdown_path = root / "HOTSPOTS.md"
            state = new_state()
            run_update(state, [current_item("slow_c", 0.20)])
            bench.write_json(state_path, state)
            bench.write_text(markdown_path, bench.render_markdown(state))
            hid = state["hotspots"][0]["id"]

            args = types.SimpleNamespace(
                repo_root=str(root),
                state=str(state_path),
                markdown=str(markdown_path),
                id=[hid],
                status="converted",
                note="verified conversion",
                pr="https://example.test/pr/1",
                commit="deadbeef",
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(bench.cmd_mark(args), 0)
            marked = json.loads(state_path.read_text(encoding="utf-8"))
            hotspot = marked["hotspots"][0]
            self.assertEqual(hotspot["status"], "converted")
            self.assertEqual(hotspot["converted"]["note"], "verified conversion")
            self.assertEqual(hotspot["converted"]["pr"], "https://example.test/pr/1")
            self.assertEqual(hotspot["converted"]["commit"], "deadbeef")
            self.assertIn("converted", markdown_path.read_text(encoding="utf-8"))

            args.status = "open"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(bench.cmd_mark(args), 0)
            reopened = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(reopened["hotspots"][0]["status"], "open")
            self.assertIsNone(reopened["hotspots"][0]["converted"])


class SelectorTests(unittest.TestCase):
    def selector_state(self):
        state = new_state()
        run_update(
            state,
            [
                current_item("slow_c", 0.20, file_name="slow.c"),
                current_item("helper_c", 0.10, file_name="helper.c"),
            ],
        )
        return state

    def test_valid_selectors(self):
        state = self.selector_state()
        self.assertEqual([h["function"] for h in bench.resolve_request(state, "top")], ["slow_c"])
        self.assertEqual([h["function"] for h in bench.resolve_request(state, "top:2")], ["slow_c", "helper_c"])
        self.assertEqual([h["function"] for h in bench.resolve_request(state, "2")], ["helper_c"])
        self.assertEqual([h["function"] for h in bench.resolve_request(state, "slow_c")], ["slow_c"])
        self.assertEqual(
            [h["function"] for h in bench.resolve_request(state, "bench:helper_c")],
            ["helper_c"],
        )
        self.assertEqual(len(bench.resolve_request(state, "all")), 2)

    def test_empty_and_unknown_selectors_fail(self):
        state = self.selector_state()
        with self.assertRaisesRegex(bench.SelectError, "empty"):
            bench.resolve_request(state, "   ")
        with self.assertRaisesRegex(bench.SelectError, "No hotspot .* matches"):
            bench.resolve_request(state, "missing_function")

    def test_rank_selector_errors(self):
        state = self.selector_state()
        with self.assertRaisesRegex(bench.SelectError, r"Rank\(s\) not present"):
            bench.resolve_request(state, "1,9")
        with self.assertRaisesRegex(bench.SelectError, "Invalid rank range"):
            bench.resolve_request(state, "3-1")

    def test_ambiguous_function_and_id_prefix_fail(self):
        state = self.selector_state()
        with self.assertRaisesRegex(bench.SelectError, "matches multiple hotspots"):
            bench.resolve_request(state, "_")

        state["hotspots"][0]["id"] = "abcd11111111"
        state["hotspots"][1]["id"] = "abcd22222222"
        with self.assertRaisesRegex(bench.SelectError, "ID prefix is ambiguous"):
            bench.resolve_request(state, "abcd")
        self.assertEqual([h["function"] for h in bench.resolve_request(state, "abcd11111111")], ["slow_c"])

    def test_select_cli_returns_2_on_error_and_allow_empty_returns_0(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_path = root / "hotspots.json"
            bench.write_json(state_path, self.selector_state())

            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                code = bench.main(
                    [
                        "select",
                        "--repo-root",
                        str(root),
                        "--state",
                        str(state_path),
                        "--request",
                        "no-such-hotspot",
                        "--json",
                    ]
                )
            self.assertEqual(code, 2)
            self.assertIn("No hotspot", stderr.getvalue())

            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = bench.main(
                    [
                        "select",
                        "--repo-root",
                        str(root),
                        "--state",
                        str(state_path),
                        "--request",
                        "no-such-hotspot",
                        "--json",
                        "--allow-empty",
                    ]
                )
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(stdout.getvalue()), [])


if __name__ == "__main__":
    unittest.main()

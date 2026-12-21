#!/usr/bin/env python3
"""Automated tests for .agent/scripts/bench.py.

Run from the package folder:
    python3 -m unittest discover -s tests -p "test_*.py" -v
"""

from __future__ import annotations

import ast
import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BENCH_PATH = ROOT / ".agent" / "scripts" / "bench.py"
MEASURE_PATH = ROOT / ".agent" / "scripts" / "measure-baseline.py"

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

    def test_zero_percent_threshold_requires_a_real_increase(self):
        state = new_state()
        cfg = make_config(regression_gate=True, regression_percent=0.0, regression_min_seconds=0.05)
        run_update(state, [current_item("slow_c", 0.20)], cfg=cfg, run_id="run-1")

        unchanged = run_update(state, [current_item("slow_c", 0.20)], cfg=cfg, run_id="run-2")
        self.assertEqual(unchanged["regressed_hotspot_ids"], [])
        self.assertFalse(unchanged["regression_gate"]["failed"])

        slower = run_update(state, [current_item("slow_c", 0.21)], cfg=cfg, run_id="run-3")
        self.assertEqual(len(slower["regressed_hotspot_ids"]), 1)
        self.assertTrue(slower["regression_gate"]["failed"])

    def test_gate_reevaluates_current_thresholds_and_updates_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            agent_dir = root / ".agent"
            state_dir = agent_dir / "state"
            state_dir.mkdir(parents=True)
            state_path = state_dir / "hotspots.json"
            markdown_path = state_dir / "HOTSPOTS.md"
            config_path = agent_dir / "config.json"

            state = new_state()
            hid = bench.hotspot_id("bench", "slow_c", "bench.c")
            off_cfg = make_config(regression_gate=False, regression_percent=50.0, regression_min_seconds=0.05)
            run_update(state, [current_item("slow_c", 0.10)], cfg=off_cfg, run_id="run-1")
            run_update(state, [current_item("slow_c", 0.13)], cfg=off_cfg, run_id="run-2")
            self.assertNotIn("## Regression gate", bench.render_markdown(state))
            bench.write_json(state_path, state)
            bench.write_text(markdown_path, bench.render_markdown(state))
            bench.write_json(
                config_path,
                make_config(regression_gate=True, regression_percent=20.0, regression_min_seconds=0.05),
            )

            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                code = bench.main(["gate", "--repo-root", str(root)])
            self.assertEqual(code, 1)
            self.assertIn("FAILED", stderr.getvalue())

            report = markdown_path.read_text(encoding="utf-8")
            self.assertIn("## Regression gate", report)
            self.assertIn("**FAILED**", report)
            self.assertIn("slow_c", report)
            self.assertIn("+30.0%", report)
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertTrue(saved["last_run"]["regression_gate"]["enabled"])
            self.assertTrue(saved["last_run"]["regression_gate"]["failed"])

            bench.write_json(
                config_path,
                make_config(regression_gate=True, regression_percent=60.0, regression_min_seconds=0.05),
            )
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = bench.main(["gate", "--repo-root", str(root)])
            self.assertEqual(code, 0)
            self.assertIn("passed", stdout.getvalue())
            report = markdown_path.read_text(encoding="utf-8")
            self.assertIn("**PASSED**", report)
            self.assertNotIn("**FAILED**", report)
            self.assertNotIn("- Regression:", report)
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["last_run"]["regressions"], [])
            self.assertEqual(saved["last_run"]["regressed_hotspot_ids"], [])

            bench.write_json(
                config_path,
                make_config(regression_gate=True, regression_percent=10.0, regression_min_seconds=0.05),
            )
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                code = bench.main(["gate", "--repo-root", str(root)])
            self.assertEqual(code, 1)
            self.assertIn("FAILED", stderr.getvalue())
            report = markdown_path.read_text(encoding="utf-8")
            self.assertIn("**FAILED**", report)
            self.assertIn("- Regression:", report)
            self.assertIn("slow_c", report)
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["last_run"]["regressed_hotspot_ids"], [hid])
            self.assertEqual(len(saved["last_run"]["regressions"]), 1)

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

    def test_mark_updates_status_in_failed_gate_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_path = root / "hotspots.json"
            markdown_path = root / "HOTSPOTS.md"
            state = new_state()
            cfg = make_config(regression_gate=True, regression_percent=20.0, regression_min_seconds=0.05)
            run_update(state, [current_item("slow_c", 0.10)], cfg=cfg, run_id="run-1")
            run_update(state, [current_item("slow_c", 0.15)], cfg=cfg, run_id="run-2")
            hid = bench.hotspot_id("bench", "slow_c", "bench.c")
            bench.write_json(state_path, state)
            bench.write_text(markdown_path, bench.render_markdown(state))

            args = types.SimpleNamespace(
                repo_root=str(root),
                state=str(state_path),
                markdown=str(markdown_path),
                id=[hid],
                status="converted",
                note="verified conversion",
                pr=None,
                commit=None,
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(bench.cmd_mark(args), 0)
            report = markdown_path.read_text(encoding="utf-8")
            gate_section = report.split("## Regression gate", 1)[1]
            self.assertIn("| converted |", gate_section)
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["last_run"]["regression_gate"]["regressions"][0]["status"], "converted")
            self.assertEqual(saved["last_run"]["regressions"][0]["status"], "converted")


class AutoDiscoveryTests(unittest.TestCase):
    def test_auto_discovery_ignores_test_directories(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = [
                "bench/real_bench.c",
                "bench/tests/nested_bench.c",
                "tests/test_bench.c",
                "test/test_perf.c",
                "live-sample/tests/test_bench.c",
            ]
            for rel in files:
                path = root / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("int main(void) { return 0; }\n", encoding="utf-8")

            targets, notes = bench.auto_targets(root, make_config(exclude_dirs=[]))

        self.assertEqual(notes, [])
        self.assertEqual([target["sources"] for target in targets], [["bench/real_bench.c"]])


class DoctorTargetTests(unittest.TestCase):
    def run_doctor(self, root, compile_error, probe=None):
        fake_gprof = types.SimpleNamespace(returncode=0, stdout="GNU gprof 2.42\n", stderr="")
        stdout = io.StringIO()
        probe = probe or mock.Mock(return_value=(True, ""))
        with (
            mock.patch.object(bench, "probe_compiler", probe),
            mock.patch.object(bench.shutil, "which", side_effect=lambda name: f"/fake/{name}"),
            mock.patch.object(bench.subprocess, "run", return_value=fake_gprof),
            mock.patch.object(bench, "compile_target", side_effect=compile_error),
            contextlib.redirect_stdout(stdout),
        ):
            code = bench.main(["doctor", "--repo-root", str(root)])
        return code, stdout.getvalue()

    def make_repo(self, tmp, cfg):
        root = Path(tmp)
        bench.write_json(root / ".agent" / "config.json", cfg)
        bench_dir = root / "bench"
        bench_dir.mkdir()
        (bench_dir / "sample.c").write_text("int main(void) { return 0; }\n", encoding="utf-8")
        return root

    def test_failed_auto_discovered_target_is_a_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.make_repo(tmp, make_config())
            error = bench.BenchError("compile failed for bench/sample.c:\nerror: boom")
            code, output = self.run_doctor(root, error)

        self.assertEqual(code, 0)
        self.assertIn("[auto]: build failed", output)
        self.assertIn("the tracker will skip this auto-discovered target", output)
        self.assertNotIn("[FAIL]", output)
        self.assertIn("Doctor passed with", output)

    def test_failed_explicit_target_still_fails_doctor(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_config(
                targets=[{"name": "sample-bench", "sources": ["bench/sample.c"]}]
            )
            root = self.make_repo(tmp, cfg)
            error = bench.BenchError("compile failed for bench/sample.c:\nerror: boom")
            code, output = self.run_doctor(root, error)

        self.assertEqual(code, 1)
        self.assertIn("[FAIL] target 'sample-bench' (c): build failed", output)
        self.assertNotIn("[auto]", output)
        self.assertIn("Doctor found", output)

    def test_c_only_target_does_not_require_objc_compiler(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.make_repo(tmp, make_config())
            code, output = self.run_doctor(
                root,
                lambda *args, **kwargs: (root / ".agent/build/bench/sample", ""),
                probe=mock.Mock(
                    side_effect=lambda compiler, lang: (
                        lang not in ("objc", "objcpp"),
                        "Objective-C compiler support is missing" if lang in ("objc", "objcpp") else "",
                    )
                ),
            )

        self.assertEqual(code, 0)
        self.assertIn("[warn] objc compiler", output)
        self.assertIn("needed only for .m sources", output)
        self.assertIn("[warn] objcpp compiler", output)
        self.assertIn("needed only for .mm sources", output)
        self.assertNotIn("[FAIL]", output)
        self.assertIn("Doctor passed with", output)

    def test_objc_target_still_requires_objc_compiler(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_config(
                targets=[{"name": "objc-bench", "sources": ["bench/sample.m"]}]
            )
            root = self.make_repo(tmp, cfg)
            code, output = self.run_doctor(
                root,
                lambda *args, **kwargs: (root / ".agent/build/objc-bench/sample", ""),
                probe=mock.Mock(
                    side_effect=lambda compiler, lang: (
                        lang not in ("objc", "objcpp"),
                        "Objective-C compiler support is missing" if lang in ("objc", "objcpp") else "",
                    )
                ),
            )

        self.assertEqual(code, 1)
        self.assertIn("[FAIL] objc compiler", output)
        self.assertNotIn("needed only for .m sources", output)
        self.assertIn("Doctor found", output)

    def test_objcpp_target_still_requires_objcpp_compiler(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_config(
                targets=[{"name": "objcpp-bench", "sources": ["bench/sample.mm"]}]
            )
            root = self.make_repo(tmp, cfg)
            code, output = self.run_doctor(
                root,
                lambda *args, **kwargs: (root / ".agent/build/objcpp-bench/sample", ""),
                probe=mock.Mock(
                    side_effect=lambda compiler, lang: (
                        lang not in ("objc", "objcpp"),
                        "Objective-C compiler support is missing" if lang in ("objc", "objcpp") else "",
                    )
                ),
            )

        self.assertEqual(code, 1)
        self.assertIn("[FAIL] objcpp compiler", output)
        self.assertNotIn("needed only for .mm sources", output)
        self.assertIn("Doctor found", output)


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


class FailedRunTests(unittest.TestCase):
    def test_failed_explicit_target_keeps_existing_tracking_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = make_config(
                targets=[{"name": "sample-bench", "sources": ["bench/sample.c"]}]
            )
            bench.write_json(root / ".agent" / "config.json", cfg)
            (root / "bench").mkdir()
            (root / "bench" / "sample.c").write_text("int main(void) { return 0; }\n", encoding="utf-8")
            state = new_state()
            run_update(state, [current_item("slow_c", 0.2)], run_id="stable-run")
            state_path = root / ".agent" / "state" / "hotspots.json"
            markdown_path = root / ".agent" / "state" / "HOTSPOTS.md"
            bench.write_json(state_path, state)
            report = bench.render_markdown(state)
            bench.write_text(markdown_path, report)
            original_state = state_path.read_text(encoding="utf-8")

            stderr = io.StringIO()
            with (
                mock.patch.object(bench, "profile_target", side_effect=bench.BenchError("run crashed")),
                mock.patch.object(bench.shutil, "which", return_value="/fake/gprof"),
                contextlib.redirect_stderr(stderr),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                code = bench.main(["run", "--repo-root", str(root)])

            self.assertEqual(code, 1)
            self.assertIn("existing tracking state and report were not changed", stderr.getvalue())
            self.assertEqual(state_path.read_text(encoding="utf-8"), original_state)
            self.assertEqual(markdown_path.read_text(encoding="utf-8"), report)

    def test_gprof_with_no_entries_returns_an_empty_profile(self):
        fake = types.SimpleNamespace(returncode=0, stdout="Flat profile:\n\n", stderr="")
        with mock.patch.object(bench.subprocess, "run", return_value=fake):
            entries, line_mode, note = bench.run_gprof(
                "gprof", Path("/tmp/sample-bin"), Path("/tmp/gmon.out")
            )
        self.assertEqual(entries, [])
        self.assertFalse(line_mode)
        self.assertEqual(note, "")


class ChildEnvironmentTests(unittest.TestCase):
    def test_clean_child_env_strips_conversion_and_repository_secrets(self):
        secrets = {
            "CODEBUFF_API_KEY": "key",
            "FREEBUFF_API_KEY": "key",
            "GITHUB_TOKEN": "gh",
            "FORGEJO_TOKEN": "fj",
            "GH_TOKEN": "gh2",
            "ACTIONS_RUNTIME_TOKEN": "runtime",
            "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "id",
            "ACTIONS_ID_TOKEN_REQUEST_URL": "url",
        }
        with mock.patch.dict(bench.os.environ, {**secrets, "SAFE_VALUE": "keep"}, clear=False):
            env = bench.clean_child_env({"TARGET_VALUE": "yes", "GITHUB_TOKEN": "override"})
        self.assertEqual(env.get("TARGET_VALUE"), "yes")
        self.assertEqual(env.get("SAFE_VALUE"), "keep")
        for key in secrets:
            self.assertNotIn(key, env)


class MeasureBaselineTests(unittest.TestCase):
    def test_help_runs_without_a_repository(self):
        result = subprocess.run(
            [sys.executable, str(MEASURE_PATH), "--help"],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--target", result.stdout)
        self.assertIn("--samples", result.stdout)

    def test_rejects_non_positive_sample_count(self):
        result = subprocess.run(
            [sys.executable, str(MEASURE_PATH), "--samples", "0"],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("--samples must be a positive number", result.stderr)

    def test_python_scripts_parse_with_python_39_grammar(self):
        for path in (BENCH_PATH, MEASURE_PATH):
            with self.subTest(script=path.name):
                source = path.read_text(encoding="utf-8")
                ast.parse(source, filename=str(path), feature_version=(3, 9))
                self.assertIn(
                    "from __future__ import annotations",
                    source,
                    f"{path.name} must defer annotation evaluation for Python 3.9",
                )


if __name__ == "__main__":
    unittest.main()

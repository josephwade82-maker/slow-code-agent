#!/usr/bin/env python3
"""Tests for workflow step order.

These tests parse the workflow files without third-party packages. They check
that the doctor check runs before the tracker, the regression gate runs after
the tracker and report, and pull request comments run after the benchmark job
and its gate.
"""

from __future__ import annotations

import json
import re
import subprocess
import unittest
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GITHUB_BENCHMARK = ROOT / ".github" / "workflows" / "slow-code-agent.yml"
GITHUB_COMMENT = ROOT / ".github" / "workflows" / "slow-code-agent-comment.yml"
PACKAGE_CI = ROOT / ".github" / "workflows" / "package-tests.yml"
FORGEJO_BENCHMARK = ROOT / ".forgejo" / "workflows" / "slow-code-agent.yml"


class WorkflowParseError(ValueError):
    pass


@dataclass(frozen=True)
class Line:
    number: int
    indent: int
    text: str
    raw: str


def _tokenize(text):
    lines = []
    for number, raw in enumerate(text.splitlines(), 1):
        lines.append(Line(number, len(raw) - len(raw.lstrip(" ")), raw.strip(), raw))
    return lines


def _is_ignorable(line):
    return not line.text or line.text.startswith("#") or line.text in ("---", "...")


def _next_content(lines, index):
    while index < len(lines) and _is_ignorable(lines[index]):
        index += 1
    return index


def _is_list_item(text):
    return text == "-" or text.startswith("- ")


def _has_mapping_colon(text):
    return ": " in text or text.endswith(":")


def _split_key(text, line):
    if ":" not in text:
        raise WorkflowParseError(f"line {line.number}: expected a mapping key: {text!r}")
    key, rest = text.split(":", 1)
    return _unquote(key.strip()), rest.strip()


def _unquote(text):
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        return json.loads(text)
    if len(text) >= 2 and text[0] == "'" and text[-1] == "'":
        return text[1:-1].replace("''", "'")
    return text


def _parse_scalar(text):
    return _unquote(text.strip())


def _parse_block_scalar(lines, index, parent_indent):
    collected = []
    while index < len(lines):
        line = lines[index]
        if line.text == "":
            collected.append("")
            index += 1
            continue
        if line.indent <= parent_indent:
            break
        collected.append(line.raw)
        index += 1
    return "\n".join(collected).strip("\n"), index


def _parse_value(lines, index, indent, rest, line):
    if rest in ("|", "|-", "|+", ">", ">-", ">+"):
        return _parse_block_scalar(lines, index, indent)
    if rest == "":
        next_index = _next_content(lines, index)
        if next_index >= len(lines):
            return None, index
        next_line = lines[next_index]
        if next_line.indent > indent:
            return _parse_block(lines, next_index, next_line.indent)
        if next_line.indent == indent and _is_list_item(next_line.text):
            return _parse_list(lines, next_index, indent)
        return None, index
    return _parse_scalar(rest), index


def _parse_mapping(lines, index, indent, initial=None):
    result = {}
    if initial is not None:
        key, rest, line = initial
        result[key], index = _parse_value(lines, index, indent, rest, line)

    while True:
        index = _next_content(lines, index)
        if index >= len(lines):
            break
        line = lines[index]
        if line.indent < indent:
            break
        if line.indent > indent:
            raise WorkflowParseError(f"line {line.number}: unexpected indentation: {line.text!r}")
        if _is_list_item(line.text):
            break
        key, rest = _split_key(line.text, line)
        index += 1
        result[key], index = _parse_value(lines, index, indent, rest, line)
    return result, index


def _parse_list(lines, index, indent):
    result = []
    while True:
        index = _next_content(lines, index)
        if index >= len(lines):
            break
        line = lines[index]
        if line.indent != indent or not _is_list_item(line.text):
            break
        rest = line.text[1:].strip()
        index += 1

        if rest == "":
            next_index = _next_content(lines, index)
            if next_index < len(lines) and lines[next_index].indent > indent:
                value, index = _parse_block(lines, next_index, lines[next_index].indent)
            else:
                value = None
            result.append(value)
            continue

        if _has_mapping_colon(rest):
            next_index = _next_content(lines, index)
            child_indent = indent + 2
            if next_index < len(lines) and lines[next_index].indent > indent:
                child_indent = lines[next_index].indent
            key, value_text = _split_key(rest, line)
            value, index = _parse_mapping(
                lines,
                index,
                child_indent,
                initial=(key, value_text, line),
            )
            result.append(value)
            continue

        result.append(_parse_scalar(rest))
    return result, index


def _parse_block(lines, index, indent):
    index = _next_content(lines, index)
    if index >= len(lines):
        return None, index
    line = lines[index]
    if line.indent != indent:
        raise WorkflowParseError(f"line {line.number}: unexpected indentation: {line.text!r}")
    if _is_list_item(line.text):
        return _parse_list(lines, index, indent)
    return _parse_mapping(lines, index, indent)


def load_workflow(path):
    lines = _tokenize(path.read_text(encoding="utf-8"))
    index = _next_content(lines, 0)
    if index >= len(lines):
        raise WorkflowParseError(f"{path}: empty workflow")
    data, index = _parse_block(lines, index, lines[index].indent)
    index = _next_content(lines, index)
    if index != len(lines):
        raise WorkflowParseError(f"{path}: line {lines[index].number}: trailing content")
    if not isinstance(data, dict):
        raise WorkflowParseError(f"{path}: workflow root must be a mapping")
    return data


def job_steps(workflow, job_name):
    job = workflow["jobs"][job_name]
    steps = job.get("steps")
    if not isinstance(steps, list):
        raise AssertionError(f"job {job_name!r} has no step list")
    return steps


def find_step_index(steps, label, predicate):
    matches = [index for index, step in enumerate(steps) if isinstance(step, dict) and predicate(step)]
    if not matches:
        names = [step.get("name") for step in steps if isinstance(step, dict)]
        raise AssertionError(f"could not find {label}; steps: {names}")
    if len(matches) > 1:
        raise AssertionError(f"found more than one {label}")
    return matches[0]


def step_command(step):
    return step.get("run") or ""


def find_named_step(steps, name):
    index = find_step_index(
        steps,
        f"step {name!r}",
        lambda step: step.get("name") == name,
    )
    return index, steps[index]


class BenchmarkWorkflowOrderTests(unittest.TestCase):
    WORKFLOWS = (
        ("GitHub", GITHUB_BENCHMARK),
        ("Forgejo", FORGEJO_BENCHMARK),
    )

    def test_benchmark_workflows_parse_with_expected_triggers_and_jobs(self):
        for platform, path in self.WORKFLOWS:
            with self.subTest(platform=platform):
                workflow = load_workflow(path)
                triggers = workflow["on"]
                self.assertIn("pull_request", triggers)
                self.assertIn("push", triggers)
                self.assertEqual(triggers["push"]["branches"], ["main"])
                self.assertIn("workflow_dispatch", triggers)
                convert_input = triggers["workflow_dispatch"]["inputs"]["convert"]
                self.assertEqual(str(convert_input.get("required")), "false")
                self.assertIn("benchmark", workflow["jobs"])
                self.assertIn("convert", workflow["jobs"])

    def test_benchmark_step_order_matches_contract(self):
        expected_steps = {
            "GitHub": [
                "Check out repository",
                "Set up Python",
                "Set up Node.js",
                "Install benchmark tools",
                "Check benchmark setup",
                "Run benchmark tracker",
                "Stage benchmark report artifact",
                "Publish job summary",
                "Upload benchmark report",
                "Check regression gate",
            ],
            "Forgejo": [
                "Check out repository",
                "Install benchmark tools",
                "Check benchmark setup",
                "Run benchmark tracker",
                "Stage benchmark report artifact",
                "Publish job summary",
                "Upload benchmark report",
                "Check regression gate",
                "Note Forgejo PR comment limitation",
                "Commit tracking data",
            ],
        }
        for platform, path in self.WORKFLOWS:
            with self.subTest(platform=platform):
                workflow = load_workflow(path)
                steps = job_steps(workflow, "benchmark")
                names = [step.get("name") for step in steps if isinstance(step, dict)]
                self.assertEqual(
                    names,
                    expected_steps[platform],
                    "the benchmark step order changed; update the workflow and the contract together",
                )

    def test_doctor_step_contract(self):
        for platform, path in self.WORKFLOWS:
            with self.subTest(platform=platform):
                workflow = load_workflow(path)
                steps = job_steps(workflow, "benchmark")
                doctor_index, doctor = find_named_step(steps, "Check benchmark setup")
                command = step_command(doctor)

                self.assertEqual(doctor.get("shell"), "bash")
                self.assertIn(
                    "python3 .agent/scripts/bench.py doctor --repo-root . --config .agent/config.json",
                    command,
                    "the doctor step must check config and targets at the repository root",
                )
                self.assertIn("Slow-code doctor failed.", command)
                self.assertIn("explicit target errors", command)
                self.assertIn('exit "$status"', command, "the doctor step must fail the job")

                tracker_index = find_step_index(
                    steps,
                    f"{platform} tracker step",
                    lambda step: "bench.py run" in step_command(step),
                )
                self.assertLess(doctor_index, tracker_index, "doctor must run before the tracker")

                convert_names = [
                    step.get("name")
                    for step in job_steps(workflow, "convert")
                    if isinstance(step, dict)
                ]
                self.assertNotIn(
                    "Check benchmark setup",
                    convert_names,
                    "the conversion job must not run the benchmark doctor step",
                )

    def test_regression_gate_contract(self):
        expected_command = (
            "python3 .agent/scripts/bench.py gate --repo-root . "
            "--config .agent/config.json --state .agent/state/hotspots.json"
        )
        for platform, path in self.WORKFLOWS:
            with self.subTest(platform=platform):
                workflow = load_workflow(path)
                steps = job_steps(workflow, "benchmark")
                gate_index, gate = find_named_step(steps, "Check regression gate")

                gate_lines = step_command(gate).strip().splitlines()
                if platform == "Forgejo":
                    self.assertEqual(gate_lines[0].strip(), "unset FORGEJO_TOKEN GITHUB_TOKEN")
                self.assertEqual(gate_lines[-1].strip(), expected_command)
                self.assertNotIn(
                    "if",
                    gate,
                    "the gate step must fail normally and must not be skipped or always-run",
                )

                tracker_index = find_step_index(
                    steps,
                    f"{platform} tracker step",
                    lambda step: "bench.py run" in step_command(step),
                )
                stage_index, _ = find_named_step(steps, "Stage benchmark report artifact")
                summary_index, _ = find_named_step(steps, "Publish job summary")
                upload_index, _ = find_named_step(steps, "Upload benchmark report")
                self.assertLess(tracker_index, gate_index, "the gate must run after the tracker")
                self.assertLess(tracker_index, stage_index, "stage the report after the tracker")
                self.assertLess(stage_index, summary_index, "the summary must use the staged report")
                self.assertLess(summary_index, gate_index, "the report must exist before the gate")
                self.assertLess(upload_index, gate_index, "upload the report before the gate")

                if platform == "Forgejo":
                    commit_index, _ = find_named_step(steps, "Commit tracking data")
                    self.assertLess(gate_index, commit_index, "the gate must run before the tracking commit")
                else:
                    self.assertEqual(workflow["jobs"]["record"].get("needs"), "benchmark")

                convert_names = [
                    step.get("name")
                    for step in job_steps(workflow, "convert")
                    if isinstance(step, dict)
                ]
                self.assertNotIn(
                    "Check regression gate",
                    convert_names,
                    "the conversion job must not run the regression gate",
                )

    def test_forgejo_comment_limitation_contract(self):
        workflow = load_workflow(FORGEJO_BENCHMARK)
        steps = job_steps(workflow, "benchmark")
        note_index, note = find_named_step(steps, "Note Forgejo PR comment limitation")
        note_if = note.get("if", "")
        command = step_command(note)

        self.assertEqual(note.get("shell"), "bash")
        self.assertIn("always()", note_if, "the limitation note must run when the gate fails")
        self.assertIn(
            "github.event_name == 'pull_request'",
            note_if,
            "the limitation note must run only for pull requests",
        )
        for expected in (
            "Forgejo does not support workflow_run",
            "artifacts cannot be read across workflow runs",
            "does not post a pull request comment",
            "benchmark report is in this job summary, log and the slow-code-benchmark artifact for this run",
            "FORGEJO_STEP_SUMMARY",
            "GITHUB_STEP_SUMMARY",
            "printf '\\n> %s\\n' \"$note\" >> \"$summary\"",
        ):
            self.assertIn(expected, command)

        gate_index = find_step_index(
            steps,
            "Forgejo gate step",
            lambda step: "bench.py gate" in step_command(step),
        )
        commit_index, _ = find_named_step(steps, "Commit tracking data")
        self.assertLess(gate_index, note_index, "the limitation note must run after the gate")
        self.assertLess(note_index, commit_index, "the limitation note must run before the tracking commit")

        convert_names = [
            step.get("name")
            for step in job_steps(workflow, "convert")
            if isinstance(step, dict)
        ]
        self.assertNotIn("Note Forgejo PR comment limitation", convert_names)

        for job_name in ("benchmark", "convert"):
            for step in job_steps(workflow, job_name):
                if isinstance(step, dict):
                    self.assertNotIn(
                        "comment-pr.mjs",
                        step_command(step),
                        "the Forgejo workflow must not try to post a PR comment",
                    )

    def test_doctor_tracker_summary_and_gate_order(self):
        for platform, path in self.WORKFLOWS:
            with self.subTest(platform=platform):
                workflow = load_workflow(path)
                steps = job_steps(workflow, "benchmark")

                install = find_step_index(
                    steps,
                    "benchmark tool install step",
                    lambda step: step.get("name", "").startswith("Install benchmark tools"),
                )
                doctor = find_step_index(
                    steps,
                    "bench.py doctor step",
                    lambda step: "bench.py doctor" in step_command(step),
                )
                tracker = find_step_index(
                    steps,
                    "bench.py run step",
                    lambda step: "bench.py run" in step_command(step),
                )
                summary = find_step_index(
                    steps,
                    "job summary step",
                    lambda step: step.get("name") == "Publish job summary",
                )
                gate = find_step_index(
                    steps,
                    "bench.py gate step",
                    lambda step: "bench.py gate" in step_command(step),
                )

                self.assertLess(install, doctor, "doctor must run after tool install")
                self.assertLess(doctor, tracker, "doctor must run before the tracker")
                self.assertLess(tracker, summary, "the summary must use the fresh report")
                self.assertLess(summary, gate, "the report must be ready before the gate")
                self.assertLess(tracker, gate, "the gate must run after the tracker")

    def test_report_steps_finish_before_gate(self):
        github = load_workflow(GITHUB_BENCHMARK)
        steps = job_steps(github, "benchmark")
        tracker = find_step_index(
            steps,
            "GitHub tracker step",
            lambda step: "bench.py run" in step_command(step),
        )
        gate = find_step_index(
            steps,
            "GitHub gate step",
            lambda step: "bench.py gate" in step_command(step),
        )
        for step_name in (
            "Stage benchmark report artifact",
            "Publish job summary",
            "Upload benchmark report",
        ):
            index = find_step_index(
                steps,
                f"GitHub {step_name} step",
                lambda step, name=step_name: step.get("name") == name,
            )
            self.assertLess(
                tracker,
                index,
                f"{step_name} must run after the tracker",
            )
            self.assertLess(
                index,
                gate,
                f"{step_name} must run before the gate so the report survives a gate failure",
            )

        record_job = github["jobs"]["record"]
        self.assertEqual(
            record_job.get("needs"),
            "benchmark",
            "the GitHub record job must wait for the benchmark job and its gate",
        )

    def test_forgejo_artifact_upload_contract(self):
        workflow = load_workflow(FORGEJO_BENCHMARK)
        steps = job_steps(workflow, "benchmark")
        tracker_index = find_step_index(
            steps,
            "Forgejo tracker step",
            lambda step: "bench.py run" in step_command(step),
        )
        stage_index, stage = find_named_step(steps, "Stage benchmark report artifact")
        upload_index, upload = find_named_step(steps, "Upload benchmark report")
        gate_index = find_step_index(
            steps,
            "Forgejo gate step",
            lambda step: "bench.py gate" in step_command(step),
        )

        self.assertLess(tracker_index, stage_index, "stage the report after the tracker")
        self.assertLess(stage_index, upload_index, "upload the staged report")
        self.assertLess(upload_index, gate_index, "upload before the gate so a failed gate keeps the report")
        self.assertIn("always()", stage.get("if", ""))
        self.assertIn("always()", upload.get("if", ""))

        stage_command = step_command(stage)
        for expected in (
            ".agent/benchmark-report.fresh",
            "hotspots.json",
            "HOTSPOTS.md",
            "benchmark-report.txt",
            "slow-code-artifact",
        ):
            self.assertIn(expected, stage_command)

        self.assertEqual(
            upload.get("uses"),
            "https://data.forgejo.org/forgejo/upload-artifact@v4",
        )
        upload_with = upload.get("with") or {}
        self.assertEqual(upload_with.get("name"), "slow-code-benchmark")
        self.assertEqual(upload_with.get("path"), "slow-code-artifact")
        self.assertEqual(str(upload_with.get("if-no-files-found")), "ignore")

    def test_forgejo_checkouts_do_not_persist_credentials(self):
        workflow = load_workflow(FORGEJO_BENCHMARK)
        for job_name in ("benchmark", "convert"):
            with self.subTest(job=job_name):
                steps = job_steps(workflow, job_name)
                checkout = find_step_index(
                    steps,
                    "Forgejo checkout step",
                    lambda step: "actions/checkout@" in str(step.get("uses", "")),
                )
                checkout_with = steps[checkout].get("with") or {}
                self.assertEqual(
                    str(checkout_with.get("persist-credentials")),
                    "false",
                    "Forgejo checkout must not save the repository token in git config",
                )

        benchmark_steps = job_steps(workflow, "benchmark")
        tracking = find_step_index(
            benchmark_steps,
            "Forgejo tracking commit step",
            lambda step: step.get("name") == "Commit tracking data",
        )
        tracking_step = benchmark_steps[tracking]
        self.assertIn("TOKEN", tracking_step.get("env") or {})
        self.assertIn("credential.helper", step_command(tracking_step))

        convert_steps = job_steps(workflow, "convert")
        push = find_step_index(
            convert_steps,
            "Forgejo conversion commit step",
            lambda step: step.get("name") == "Commit, push and open pull request",
        )
        push_step = convert_steps[push]
        self.assertIn("TOKEN", push_step.get("env") or {})
        self.assertEqual(step_command(push_step), "bash .agent/ci/publish-conversion.sh")
        helper = (ROOT / ".agent" / "ci" / "publish-conversion.sh").read_text(encoding="utf-8")
        self.assertIn("credential.helper", helper)

    def test_job_summaries_sanitize_report_text(self):
        for platform, path in self.WORKFLOWS:
            with self.subTest(platform=platform):
                workflow = load_workflow(path)
                steps = job_steps(workflow, "benchmark")
                summary = find_step_index(
                    steps,
                    "job summary step",
                    lambda step: step.get("name") == "Publish job summary",
                )
                command = step_command(steps[summary])
                self.assertIn(
                    "sanitize-markdown.mjs",
                    command,
                    "the job summary must sanitize report text before appending it",
                )
                self.assertNotIn(
                    "cat .agent/state/HOTSPOTS.md",
                    command,
                    "the job summary must not append the raw report",
                )

    def test_benchmark_workflows_install_all_required_tools(self):
        required_tools = ("gcc", "g++", "gobjc", "gobjc++", "binutils")
        for platform, path in self.WORKFLOWS:
            with self.subTest(platform=platform):
                workflow = load_workflow(path)
                for job_name in ("benchmark", "convert"):
                    commands = "\n".join(
                        step_command(step)
                        for step in job_steps(workflow, job_name)
                        if isinstance(step, dict)
                    )
                    for tool in required_tools:
                        self.assertIn(
                            tool,
                            commands,
                            f"{platform} {job_name} must install {tool} for the demo and doctor checks",
                        )

    def test_benchmark_jobs_do_not_use_conversion_secrets(self):
        for platform, path in self.WORKFLOWS:
            with self.subTest(platform=platform):
                workflow = load_workflow(path)
                for job_name in ("benchmark", "record"):
                    job = workflow["jobs"].get(job_name)
                    if job is None:
                        continue
                    self.assertNotIn(
                        "CODEBUFF_API_KEY",
                        json.dumps(job),
                        f"{platform} {job_name} must not receive the conversion API key",
                    )
                steps = job_steps(workflow, "convert")
                ask_index = find_step_index(
                    steps,
                    f"{platform} conversion request step",
                    lambda step: "convert.mjs" in step_command(step),
                )
                self.assertIn(
                    "CODEBUFF_API_KEY",
                    steps[ask_index].get("env") or {},
                    "the conversion step must read the API key from the repository secret",
                )

    def test_forgejo_benchmark_and_convert_steps_strip_repository_tokens(self):
        workflow = load_workflow(FORGEJO_BENCHMARK)
        for job_name, step_name in (
            ("benchmark", "Check benchmark setup"),
            ("benchmark", "Run benchmark tracker"),
            ("benchmark", "Publish job summary"),
            ("benchmark", "Check regression gate"),
            ("convert", "Install agent dependencies"),
            ("convert", "Ask Freebuff to convert slow code to Rust"),
        ):
            with self.subTest(job=job_name, step=step_name):
                steps = job_steps(workflow, job_name)
                _, step = find_named_step(steps, step_name)
                command = step_command(step)
                self.assertIn(
                    "unset FORGEJO_TOKEN GITHUB_TOKEN",
                    command,
                    f"{step_name} must not expose the workflow token",
                )

    def test_conversion_jobs_push_and_open_pull_request_for_their_platform(self):
        providers = {
            "GitHub": "github",
            "Forgejo": "forgejo",
        }
        for platform, path in self.WORKFLOWS:
            with self.subTest(platform=platform):
                workflow = load_workflow(path)
                convert_steps = job_steps(workflow, "convert")
                checkout = find_step_index(
                    convert_steps,
                    f"{platform} conversion checkout step",
                    lambda step: "actions/checkout@" in str(step.get("uses", "")),
                )
                checkout_with = convert_steps[checkout].get("with") or {}
                self.assertEqual(
                    str(checkout_with.get("persist-credentials")),
                    "false",
                    "the conversion checkout must not persist the token",
                )
                self.assertEqual(
                    str(checkout_with.get("fetch-depth")),
                    "0",
                    "the conversion job needs the full history for the benchmark baseline",
                )

                ask_index = find_step_index(
                    convert_steps,
                    f"{platform} conversion request step",
                    lambda step: "convert.mjs" in step_command(step),
                )
                ask_command = step_command(convert_steps[ask_index])
                self.assertIn('--request "$CONVERT_REQUEST"', ask_command)
                self.assertIn("--repo-root .", ask_command)

                push_index, push_step = find_named_step(
                    convert_steps,
                    "Commit, push and open pull request",
                )
                push_command = step_command(push_step)
                self.assertGreater(
                    push_index,
                    ask_index,
                    "push and PR creation must run after the conversion",
                )
                self.assertEqual(push_command, "bash .agent/ci/publish-conversion.sh")
                push_env = push_step.get("env") or {}
                self.assertEqual(str(push_env.get("PROVIDER")), providers[platform])
                self.assertIn("TOKEN", push_env)
                self.assertIn("github.server_url", str(push_env.get("REMOTE_URL")))
                self.assertIn("github.repository", str(push_env.get("REMOTE_URL")))
                helper = (ROOT / ".agent" / "ci" / "publish-conversion.sh").read_text(encoding="utf-8")
                self.assertIn("open-pr.mjs", helper)
                self.assertIn('--provider "$PROVIDER"', helper)
                self.assertIn("--body-file .agent/out/convert-summary.md", helper)
                self.assertIn("credential.helper", helper)
                self.assertIn("Refusing to commit changes to agent automation files", helper)
                self.assertIn('git_safe commit -m "feat(agent): convert slow code to Rust"', helper)
                self.assertIn("Opening the pull request failed", helper)
                self.assertIn('push origin --delete "$BRANCH"', helper)
                syntax = subprocess.run(
                    ["bash", "-n", str(ROOT / ".agent" / "ci" / "publish-conversion.sh")],
                    text=True,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(syntax.returncode, 0, syntax.stderr)

    def test_forgejo_conversion_job_sets_timeout(self):
        workflow = load_workflow(FORGEJO_BENCHMARK)
        convert_job = workflow["jobs"]["convert"]
        self.assertEqual(
            str(convert_job.get("timeout-minutes")),
            "90",
            "the Forgejo conversion job must keep the 90-minute timeout",
        )

    def test_forgejo_conversion_job_installs_git_explicitly(self):
        workflow = load_workflow(FORGEJO_BENCHMARK)
        steps = job_steps(workflow, "convert")
        install_index, install = find_named_step(steps, "Install tools")
        command = step_command(install)
        self.assertIn("apt-get update", command)
        self.assertIn("apt-get install", command)
        packages = next(
            (line for line in command.splitlines() if "apt-get install" in line),
            "",
        )
        for package in (
            "python3",
            "git",
            "gcc",
            "g++",
            "gobjc",
            "gobjc++",
            "binutils",
            "curl",
            "ca-certificates",
        ):
            self.assertRegex(
                packages,
                rf"(?:^|\s){re.escape(package)}(?:\s|$)",
                f"the Forgejo conversion job must install {package} explicitly",
            )
        checkout_index = find_step_index(
            steps,
            "Forgejo conversion checkout step",
            lambda step: "actions/checkout@" in str(step.get("uses", "")),
        )
        rust_index = find_step_index(
            steps,
            "Forgejo conversion Rust setup step",
            lambda step: step.get("name") == "Install Rust",
        )
        self.assertLess(checkout_index, install_index, "checkout must run before tool install")
        self.assertLess(install_index, rust_index, "install tools must run before Rust setup")

    def test_forgejo_conversion_job_verifies_rust_versions(self):
        workflow = load_workflow(FORGEJO_BENCHMARK)
        steps = job_steps(workflow, "convert")
        rust_index, rust_step = find_named_step(steps, "Install Rust")
        rust_command = step_command(rust_step)
        self.assertEqual(rust_step.get("shell"), "bash")
        self.assertIn("rustup.rs", rust_command, "the Forgejo conversion job must install Rust when missing")
        self.assertIn("command -v cargo", rust_command, "Rust setup must check whether cargo is already installed")
        self.assertIn("--profile minimal", rust_command)
        self.assertIn('export PATH="$HOME/.cargo/bin:$PATH"', rust_command)
        self.assertIn("rustc --version", rust_command, "Rust setup must print the rustc version")
        self.assertIn("cargo --version", rust_command, "Rust setup must print the cargo version")
        ask_index = find_step_index(
            steps,
            "Forgejo conversion request step",
            lambda step: "convert.mjs" in step_command(step),
        )
        self.assertLess(rust_index, ask_index, "Rust setup must run before the conversion request")

    def test_github_record_job_commits_only_the_downloaded_tracking_artifact(self):
        workflow = load_workflow(GITHUB_BENCHMARK)
        record_job = workflow["jobs"]["record"]
        self.assertEqual(record_job.get("needs"), "benchmark")
        self.assertEqual((record_job.get("permissions") or {}).get("contents"), "write")
        steps = job_steps(workflow, "record")
        download = find_step_index(
            steps,
            "GitHub record artifact download step",
            lambda step: str(step.get("uses", "")).startswith("actions/download-artifact@"),
        )
        commit_index, commit = find_named_step(steps, "Commit tracking data")
        self.assertLess(download, commit_index, "download the report before committing tracking data")
        command = step_command(commit)
        for expected in (
            "chore(agent): update slow-code hotspots",
            "slow-code-artifact/hotspots.json",
            "slow-code-artifact/HOTSPOTS.md",
            "git diff --cached --quiet",
        ):
            self.assertIn(expected, command)
        self.assertIn("git push", command)

    def test_forgejo_comment_note_and_record_order(self):
        workflow = load_workflow(FORGEJO_BENCHMARK)
        steps = job_steps(workflow, "benchmark")
        gate = find_step_index(
            steps,
            "Forgejo gate step",
            lambda step: "bench.py gate" in step_command(step),
        )
        note = find_step_index(
            steps,
            "Forgejo PR comment note step",
            lambda step: step.get("name") == "Note Forgejo PR comment limitation",
        )
        self.assertGreater(note, gate, "the Forgejo PR comment note must run after the gate")
        note_if = steps[note].get("if", "")
        self.assertIn("always()", note_if, "the note must still run when the gate fails")

        commit = find_step_index(
            steps,
            "Forgejo tracking commit step",
            lambda step: step.get("name") == "Commit tracking data",
        )
        self.assertGreater(
            commit,
            gate,
            "Forgejo must not commit tracking data when the gate fails",
        )


class PackageCIWorkflowTests(unittest.TestCase):
    def test_package_ci_runs_install_and_workflow_checks(self):
        workflow = load_workflow(PACKAGE_CI)
        triggers = workflow["on"]
        self.assertIn("pull_request", triggers)
        self.assertIn("push", triggers)
        self.assertEqual(
            triggers["push"].get("branches"),
            ["main"],
            "package CI push runs must be limited to main",
        )
        self.assertIn("workflow_dispatch", triggers)
        self.assertEqual((workflow.get("permissions") or {}).get("contents"), "read")
        concurrency = workflow.get("concurrency") or {}
        self.assertIn("github.ref", str(concurrency.get("group", "")))
        self.assertIn("github.event_name", str(concurrency.get("cancel-in-progress", "")))

        steps = job_steps(workflow, "package-tests")
        checkout = find_step_index(
            steps,
            "package CI checkout step",
            lambda step: str(step.get("uses", "")).startswith("actions/checkout@"),
        )
        checkout_with = steps[checkout].get("with") or {}
        self.assertEqual(str(checkout_with.get("persist-credentials")), "false")

        install_index, install = find_named_step(steps, "Install demo tools")
        install_command = step_command(install)
        for tool in ("gcc", "g++", "gobjc", "gobjc++", "binutils"):
            self.assertIn(tool, install_command, f"package CI must install {tool}")

        rust_index, rust = find_named_step(steps, "Install Rust")
        rust_command = step_command(rust)
        self.assertIn("rustup.rs", rust_command, "package CI must install Rust when it is missing")
        self.assertIn("rustc --version", rust_command)
        self.assertIn("cargo --version", rust_command)
        self.assertLess(install_index, rust_index, "install demo tools before Rust setup")

        commands = "\n".join(
            step_command(step) for step in steps if isinstance(step, dict)
        )
        for expected in (
            'python3 -m unittest discover -s tests -p "test_*.py" -v',
            "node --test tests/test_comment_pr.mjs tests/test_convert.mjs tests/test_open_pr.mjs",
            "bash tests/test_publish_conversion.sh",
            "bash tests/test_setup.sh",
            "bash tests/test_run_demo.sh",
            "bash tests/test_verify_demo.sh",
            "bash tests/test_prepare_demo_repo.sh",
            "bash setup.sh --self-test",
            "bash tests/test_demo_e2e.sh",
            "bash setup.sh --self-check",
        ):
            self.assertIn(expected, commands, f"package CI must run: {expected}")

        test_index = find_step_index(
            steps,
            "package CI Python tests",
            lambda step: "unittest discover" in step_command(step),
        )
        self.assertLess(install_index, test_index, "install demo tools before running tests")
        self.assertLess(rust_index, test_index, "install Rust before running tests")

        node_command = next(
            step_command(step)
            for step in steps
            if isinstance(step, dict) and "node --test" in step_command(step)
        )
        for test_file in sorted((ROOT / "tests").glob("test_*.mjs")):
            self.assertIn(
                f"tests/{test_file.name}",
                node_command,
                f"package CI must run Node test file: {test_file.name}",
            )


class PackageFileListTests(unittest.TestCase):
    def test_setup_self_check_lists_every_package_test_file(self):
        setup_text = (ROOT / "setup.sh").read_text(encoding="utf-8")
        match = re.search(r"SELF_CHECK_EXTRA_FILES=\((.*?)\n\)", setup_text, re.DOTALL)
        self.assertIsNotNone(match, "setup.sh must define SELF_CHECK_EXTRA_FILES")
        listed = set(re.findall(r'"([^"]+)"', match.group(1)))
        for path in sorted((ROOT / "tests").glob("test_*")):
            if not path.is_file():
                continue
            with self.subTest(test_file=path.name):
                self.assertIn(
                    f"tests/{path.name}",
                    listed,
                    "setup.sh --self-check must list every package test file",
                )


class NodeSetupTests(unittest.TestCase):
    def test_github_jobs_that_run_node_set_up_node_22(self):
        jobs_by_workflow = (
            (GITHUB_BENCHMARK, ("benchmark", "convert")),
            (GITHUB_COMMENT, ("comment",)),
            (PACKAGE_CI, ("package-tests",)),
        )
        for path, jobs in jobs_by_workflow:
            workflow = load_workflow(path)
            for job_name in jobs:
                with self.subTest(workflow=path.name, job=job_name):
                    steps = job_steps(workflow, job_name)
                    setup_index = find_step_index(
                        steps,
                        f"{path.name} {job_name} Node setup step",
                        lambda step: str(step.get("uses", "")).startswith("actions/setup-node@"),
                    )
                    setup_with = steps[setup_index].get("with") or {}
                    self.assertEqual(
                        str(setup_with.get("node-version")),
                        "22",
                        "jobs that run Node must use Node.js 22",
                    )
                    node_indexes = [
                        index
                        for index, step in enumerate(steps)
                        if isinstance(step, dict)
                        and isinstance(step.get("run"), str)
                        and "node " in step["run"]
                    ]
                    self.assertTrue(node_indexes, f"{path.name} {job_name} must run node")
                    for node_index in node_indexes:
                        self.assertLess(
                            setup_index,
                            node_index,
                            "set up Node.js before any step that runs node",
                        )


class ActionPinTests(unittest.TestCase):
    def test_github_workflow_actions_are_pinned_to_full_commit_shas(self):
        pattern = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}$")
        for path in sorted((ROOT / ".github" / "workflows").glob("*.y*ml")):
            workflow = load_workflow(path)
            for job_name, job in (workflow.get("jobs") or {}).items():
                for step in job.get("steps") or []:
                    if not isinstance(step, dict) or "uses" not in step:
                        continue
                    uses = str(step["uses"]).split("#", 1)[0].strip()
                    with self.subTest(path=path.name, job=job_name, step=step.get("name")):
                        self.assertRegex(
                            uses,
                            pattern,
                            f"{path.name} job {job_name} must pin {uses!r} to a full commit SHA",
                        )


class WorkflowShellSyntaxTests(unittest.TestCase):
    def test_run_steps_are_valid_bash(self):
        for path in (GITHUB_BENCHMARK, GITHUB_COMMENT, FORGEJO_BENCHMARK, PACKAGE_CI):
            workflow = load_workflow(path)
            for job_name, job in workflow["jobs"].items():
                for step in job.get("steps") or []:
                    if not isinstance(step, dict) or not isinstance(step.get("run"), str):
                        continue
                    label = f"{path.name} job {job_name} step {step.get('name')!r}"
                    with self.subTest(step=label):
                        result = subprocess.run(
                            ["bash", "-n"],
                            input=step["run"],
                            text=True,
                            capture_output=True,
                            check=False,
                        )
                        self.assertEqual(
                            result.returncode,
                            0,
                            f"invalid shell in {label}: {result.stderr}",
                        )


class PullRequestCommentWorkflowTests(unittest.TestCase):
    def test_comment_workflow_runs_after_benchmark_completion(self):
        workflow = load_workflow(GITHUB_COMMENT)
        triggers = workflow["on"]
        self.assertIn("workflow_run", triggers)
        workflow_run = triggers["workflow_run"]
        self.assertIn(
            "Slow-code benchmark agent",
            workflow_run["workflows"],
            "the comment workflow must follow the benchmark workflow",
        )
        self.assertIn(
            "completed",
            workflow_run["types"],
            "the comment workflow must wait for the benchmark workflow to finish",
        )

        job = workflow["jobs"]["comment"]
        job_if = job.get("if", "")
        self.assertIn("github.event.workflow_run.event == 'pull_request'", job_if)
        self.assertIn("github.event.workflow_run.conclusion == 'success'", job_if)
        self.assertIn(
            "github.event.workflow_run.conclusion == 'failure'",
            job_if,
            "the comment must still run when the regression gate fails the workflow",
        )

    def test_comment_workflow_serializes_runs_per_pull_request_head(self):
        workflow = load_workflow(GITHUB_COMMENT)
        concurrency = workflow.get("concurrency") or {}
        group = str(concurrency.get("group", ""))
        self.assertIn(
            "github.event.workflow_run.head_repository.full_name",
            group,
            "the comment concurrency group must key on the pull request repository",
        )
        self.assertIn(
            "github.event.workflow_run.head_branch",
            group,
            "the comment concurrency group must key on the pull request branch",
        )
        self.assertEqual(
            str(concurrency.get("cancel-in-progress")),
            "true",
            "a newer benchmark run must cancel an older comment run to avoid duplicate or stale comments",
        )

    def test_comment_steps_run_after_artifact_and_pr_number(self):
        workflow = load_workflow(GITHUB_COMMENT)
        steps = job_steps(workflow, "comment")

        checkout = find_step_index(
            steps,
            "comment checkout step",
            lambda step: str(step.get("uses", "")).startswith("actions/checkout@"),
        )
        download = find_step_index(
            steps,
            "artifact download step",
            lambda step: str(step.get("uses", "")).startswith("actions/download-artifact@"),
        )
        resolve_pr = find_step_index(
            steps,
            "pull request number step",
            lambda step: step.get("id") == "pr",
        )
        comment = find_step_index(
            steps,
            "comment-pr step",
            lambda step: "comment-pr.mjs" in step_command(step),
        )

        self.assertLess(checkout, download, "the comment workflow must check out the helper scripts")
        self.assertLess(download, resolve_pr, "download the report before resolving the PR")
        self.assertLess(resolve_pr, comment, "resolve the PR number before posting the comment")
        self.assertLess(download, comment, "download the report before posting the comment")
        resolve_env = steps[resolve_pr].get("env") or {}
        resolve_command = step_command(steps[resolve_pr])
        self.assertIn("HEAD_SHA", resolve_env)
        self.assertIn("/actions/runs/${RUN_ID}/pull_requests", resolve_command)
        self.assertIn(
            "/commits/${HEAD_SHA}/pulls",
            resolve_command,
            "fork pull requests need a commit-based fallback when the run API returns no PR",
        )
        self.assertIn('get("head")', resolve_command)
        self.assertIn('get("base")', resolve_command)

        comment_if = steps[comment].get("if", "")
        self.assertIn(
            "steps.pr.outcome == 'success'",
            comment_if,
            "the comment must run after resolving the PR, even when the download fails",
        )
        download_step = steps[download]
        self.assertEqual(str(download_step.get("continue-on-error")), "true")
        comment_command = step_command(steps[comment])
        self.assertIn("HOTSPOTS.md", comment_command)
        self.assertIn("--missing-report", comment_command)
        self.assertIn(
            "No fresh benchmark report is in the artifact",
            comment_command,
            "a missing report must replace a stale comment instead of skipping it",
        )


if __name__ == "__main__":
    unittest.main()

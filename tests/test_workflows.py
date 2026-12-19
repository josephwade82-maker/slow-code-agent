#!/usr/bin/env python3
"""Tests for workflow step order.

These tests parse the workflow files without third-party packages. They check
that the doctor check runs before the tracker, the regression gate runs after
the tracker and report, and pull request comments run after the benchmark job
and its gate.
"""

from __future__ import annotations

import json
import unittest
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GITHUB_BENCHMARK = ROOT / ".github" / "workflows" / "slow-code-agent.yml"
GITHUB_COMMENT = ROOT / ".github" / "workflows" / "slow-code-agent-comment.yml"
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

    def test_benchmark_step_order_matches_contract(self):
        expected_steps = {
            "GitHub": [
                "Check out repository",
                "Set up Python",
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

                self.assertEqual(step_command(gate).strip(), expected_command)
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
                summary_index, _ = find_named_step(steps, "Publish job summary")
                self.assertLess(tracker_index, gate_index, "the gate must run after the tracker")
                self.assertLess(summary_index, gate_index, "the report must exist before the gate")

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
        self.assertIn("credential.helper", step_command(push_step))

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
        self.assertIn("pull_request", job_if)
        self.assertIn("success", job_if)
        self.assertIn(
            "failure",
            job_if,
            "the comment must still run when the regression gate fails the workflow",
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
        comment_if = steps[comment].get("if", "")
        self.assertIn(
            "steps.download.outcome == 'success'",
            comment_if,
            "the comment must wait for the report artifact download",
        )


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Benchmark C, C++, Objective-C and Objective-C++ code with gprof and track the slowest functions.

The script is dependency-free (Python 3.9+). It compiles configured benchmark
targets with profiling enabled, runs them, parses gprof output, updates the
hotspot registry, and renders a Markdown report.

Usage:
    python3 .agent/scripts/bench.py doctor
    python3 .agent/scripts/bench.py run
    python3 .agent/scripts/bench.py gate
    python3 .agent/scripts/bench.py list
    python3 .agent/scripts/bench.py select --request top --json
    python3 .agent/scripts/bench.py mark --id <hotspot-id> --status converted
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = 1
EXT_LANG = {
    ".c": "c",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".cxx": "cpp",
    ".c++": "cpp",
    ".m": "objc",
    ".mm": "objcpp",
}
SOURCE_SCAN_EXTS = set(EXT_LANG) | {".h", ".hh", ".hpp", ".hxx", ".h++", ".inc"}
DEFAULT_EXCLUDE_DIRS = [
    ".git",
    ".hg",
    ".svn",
    ".agent",
    ".agents",
    "build",
    "dist",
    "node_modules",
    "target",
    "tests",
    "test",
    "vendor",
    "third_party",
    "third-party",
    ".venv",
    "venv",
    "__pycache__",
]
DEFAULT_CONFIG: dict[str, Any] = {
    "schema_version": SCHEMA_VERSION,
    "auto_discover": True,
    "benchmark_paths": ["bench", "benchmarks", "perf"],
    "benchmark_name_pattern": r"(^|[/_.-])(bench|benchmark|perf)([/_.-]|$)",
    "exclude_dirs": DEFAULT_EXCLUDE_DIRS,
    "compilers": {"c": "gcc", "cpp": "g++", "objc": "gcc", "objcpp": "g++"},
    "cflags": ["-O2", "-g", "-pg"],
    "ldflags": ["-pg"],
    "include_dirs": [],
    "runs": 1,
    "timeout_seconds": 120,
    "build_timeout_seconds": 300,
    "top_n": 25,
    "max_history": 30,
    "regression_percent": 20.0,
    "regression_min_seconds": 0.05,
    "regression_gate": False,
    "pr_comment_mode": "full",
    "pr_comment_top_n": 10,
    "max_scan_files": 5000,
    "targets": [],
}
GPROF_HEADER_RE = re.compile(
    r"^\s*(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)\s+(.*)$"
)
GPROF_LINE_RE = re.compile(
    r"^(.*?)\s+\((?P<file>[^()]+):(?P<line>\d+)\s+@\s+(?P<addr>[^)]+)\)\s*$"
)
NUM_RE = re.compile(r"^\d+(?:\.\d+)?$")
SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9_.-]+")


class BenchError(Exception):
    """An expected benchmark error with a user-facing message."""


class SelectError(Exception):
    """A hotspot selector could not be resolved."""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def eprint(*args: Any) -> None:
    print(*args, file=sys.stderr)


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return copy.deepcopy(default)
    try:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise BenchError(f"Cannot read JSON file {path}: {exc}") from exc


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp-{os.getpid()}")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, sort_keys=False)
        fh.write("\n")
    os.replace(tmp, path)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp-{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def resolve_cli_path(root: Path, value: str | None, default_rel: str) -> Path:
    raw = Path(value if value else default_rel)
    return raw if raw.is_absolute() else root / raw


def load_config(root: Path, config_path: Path) -> dict[str, Any]:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    if config_path.exists():
        user = read_json(config_path, {})
        if not isinstance(user, dict):
            raise BenchError(f"{config_path}: top-level JSON value must be an object")
        for key, value in user.items():
            if key == "compilers" and isinstance(value, dict):
                cfg["compilers"] = {**cfg["compilers"], **value}
            else:
                cfg[key] = value
    compilers = cfg.get("compilers")
    if not isinstance(compilers, dict):
        raise BenchError("config.compilers must be an object")
    for lang in ("c", "cpp", "objc", "objcpp"):
        if not isinstance(compilers.get(lang), str) or not compilers[lang]:
            raise BenchError(f"config.compilers.{lang} must be a non-empty string")
    for key in ("cflags", "ldflags", "include_dirs", "exclude_dirs"):
        if not isinstance(cfg.get(key), list):
            raise BenchError(f"config.{key} must be a list")
    for key in ("runs", "timeout_seconds", "build_timeout_seconds", "top_n", "max_history", "max_scan_files"):
        if not isinstance(cfg.get(key), (int, float)) or isinstance(cfg.get(key), bool) or cfg[key] < 1:
            raise BenchError(f"config.{key} must be a positive number")
    for key in ("regression_percent", "regression_min_seconds"):
        if not isinstance(cfg.get(key), (int, float)) or isinstance(cfg.get(key), bool) or cfg[key] < 0:
            raise BenchError(f"config.{key} must be a non-negative number")
    if not isinstance(cfg.get("regression_gate", False), bool):
        raise BenchError("config.regression_gate must be true or false")
    if cfg.get("pr_comment_mode", "full") not in ("full", "compact"):
        raise BenchError("config.pr_comment_mode must be 'full' or 'compact'")
    if (
        not isinstance(cfg.get("pr_comment_top_n", 10), int)
        or isinstance(cfg.get("pr_comment_top_n", 10), bool)
        or cfg.get("pr_comment_top_n", 10) < 1
    ):
        raise BenchError("config.pr_comment_top_n must be a positive integer")
    if not isinstance(cfg.get("targets", []), list):
        raise BenchError("config.targets must be a list")
    return cfg


def load_state(path: Path) -> dict[str, Any]:
    data = read_json(
        path,
        {"schema_version": SCHEMA_VERSION, "updated_at": None, "last_run": None, "hotspots": []},
    )
    if not isinstance(data, dict):
        raise BenchError(f"{path}: state must be a JSON object")
    data.setdefault("schema_version", SCHEMA_VERSION)
    data.setdefault("updated_at", None)
    data.setdefault("last_run", None)
    data.setdefault("hotspots", [])
    if not isinstance(data["hotspots"], list):
        raise BenchError(f"{path}: hotspots must be a list")
    return data


def git_meta(root: Path) -> tuple[str | None, str | None]:
    commit = None
    branch = None
    try:
        p = subprocess.run(
            ["git", "rev-parse", "--short=12", "HEAD"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=10,
        )
        if p.returncode == 0:
            commit = p.stdout.strip() or None
        p = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=10,
        )
        if p.returncode == 0:
            branch = p.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        pass
    return commit, branch


def normalize_rel(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except (ValueError, OSError):
        return path.as_posix()


def is_excluded(rel_parts: Iterable[str], exclude_dirs: set[str]) -> bool:
    return any(part in exclude_dirs for part in rel_parts)


def repo_source_files(root: Path, cfg: dict[str, Any]) -> list[Path]:
    """Return source/header files under root, in stable order, capped by max_scan_files."""
    exclude = set(str(x) for x in cfg.get("exclude_dirs", []))
    limit = int(cfg.get("max_scan_files", 5000))
    found: list[Path] = []
    for current, dirs, files in os.walk(root):
        cur_path = Path(current)
        rel_dir = cur_path.relative_to(root)
        dirs[:] = sorted(
            d for d in dirs if d not in exclude and not d.startswith(".") and not is_excluded((*rel_dir.parts, d), exclude)
        )
        for name in sorted(files):
            if Path(name).suffix.lower() not in SOURCE_SCAN_EXTS:
                continue
            found.append(cur_path / name)
            if len(found) >= limit:
                return found
    return found


def has_main(path: Path) -> bool:
    try:
        if path.stat().st_size > 2_000_000:
            return False
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    return re.search(r"\bmain\s*\(", text) is not None


def auto_targets(root: Path, cfg: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    paths = set(str(x).strip("/\\") for x in cfg.get("benchmark_paths", []))
    try:
        name_re = re.compile(str(cfg.get("benchmark_name_pattern", "")), re.IGNORECASE)
    except re.error as exc:
        raise BenchError(f"config.benchmark_name_pattern is not a valid regex: {exc}") from exc
    exclude = set(str(x) for x in cfg.get("exclude_dirs", []))
    notes: list[str] = []
    candidates: list[Path] = []
    for current, dirs, files in os.walk(root):
        cur_path = Path(current)
        rel_dir = cur_path.relative_to(root)
        dirs[:] = sorted(
            d for d in dirs if d not in exclude and not d.startswith(".") and not is_excluded((*rel_dir.parts, d), exclude)
        )
        for name in sorted(files):
            path = cur_path / name
            if path.suffix.lower() not in EXT_LANG:
                continue
            rel = normalize_rel(root, path)
            parent_parts = Path(rel).parts[:-1]
            if any(part in ("tests", "test") for part in parent_parts):
                continue
            under_bench_dir = any(part in paths for part in parent_parts)
            if not (under_bench_dir or name_re.search(rel)):
                continue
            if has_main(path):
                candidates.append(path)
    targets: list[dict[str, Any]] = []
    used: set[str] = set()
    for path in candidates:
        rel = normalize_rel(root, path)
        stem = SAFE_NAME_RE.sub("-", path.stem).strip(".-") or "bench"
        name = f"bench-{stem}-{EXT_LANG[path.suffix.lower()]}"
        if name in used:
            name = f"{name}-{hashlib.sha1(rel.encode()).hexdigest()[:6]}"
        used.add(name)
        targets.append(
            {
                "name": name,
                "sources": [rel],
                "language": EXT_LANG[path.suffix.lower()],
                "auto": True,
            }
        )
    if not targets:
        notes.append(
            "No standalone benchmark files were auto-discovered. Add explicit targets to "
            ".agent/config.json (sources + run command) or place files with main() in a benchmark path."
        )
    return targets, notes


def normalize_target(raw: dict[str, Any], index: int) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise BenchError(f"config.targets[{index}] must be an object")
    t = dict(raw)
    name = str(t.get("name") or f"target-{index + 1}")
    t["name"] = name
    t["safe_name"] = SAFE_NAME_RE.sub("-", name).strip(".-") or f"target-{index + 1}"
    t["auto"] = bool(t.get("auto", False))
    sources = t.get("sources", [])
    if isinstance(sources, str):
        sources = [sources]
    if not isinstance(sources, list):
        raise BenchError(f"target {name}: sources must be a list")
    t["sources"] = [str(s) for s in sources]
    if not t["sources"] and not t.get("build"):
        raise BenchError(f"target {name}: provide sources or a build command")
    for key in ("cflags", "ldflags", "include_dirs"):
        if key in t and not isinstance(t[key], list):
            raise BenchError(f"target {name}: {key} must be a list")
    if "env" in t and not isinstance(t["env"], dict):
        raise BenchError(f"target {name}: env must be an object")
    if t.get("language") is not None and t["language"] not in EXT_LANG.values():
        raise BenchError(f"target {name}: language must be one of c, cpp, objc, objcpp")
    for key in ("runs",):
        if key in t and (not isinstance(t[key], (int, float)) or isinstance(t[key], bool) or int(t[key]) != t[key] or t[key] < 1):
            raise BenchError(f"target {name}: {key} must be an integer >= 1")
    for key in ("timeout_seconds", "build_timeout_seconds", "top_n"):
        if key in t and (not isinstance(t[key], (int, float)) or isinstance(t[key], bool) or t[key] <= 0):
            raise BenchError(f"target {name}: {key} must be a positive number")
    return t


def unique_targets(targets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    names: set[str] = set()
    safe_names: dict[str, str] = {}
    for t in targets:
        if t["name"] in names:
            raise BenchError(f"duplicate target name: {t['name']}")
        names.add(t["name"])
        safe = t["safe_name"]
        if safe in safe_names:
            raise BenchError(
                f"targets '{safe_names[safe]}' and '{t['name']}' map to the same build directory '{safe}'. "
                "Use names that differ by more than punctuation."
            )
        safe_names[safe] = t["name"]
    return targets


def resolve_targets(root: Path, cfg: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    raw_targets = cfg.get("targets") or []
    notes: list[str] = []
    if raw_targets:
        targets = [normalize_target(raw, i) for i, raw in enumerate(raw_targets)]
        return unique_targets(targets), notes
    if not cfg.get("auto_discover", True):
        return [], ["No targets configured and auto_discover is disabled."]
    raw_auto, notes = auto_targets(root, cfg)
    return unique_targets([normalize_target(raw, i) for i, raw in enumerate(raw_auto)]), notes


def tail_text(text: str, limit: int = 2500) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return "... (truncated) ...\n" + text[-limit:]


def command_text(cmd: list[str] | str) -> str:
    return cmd if isinstance(cmd, str) else " ".join(shlex.quote(str(c)) for c in cmd)


def compiler_for(lang: str, cfg: dict[str, Any], target: dict[str, Any]) -> str:
    override = target.get("compiler")
    if isinstance(override, str) and override:
        return override
    if target.get("language") and len(set(EXT_LANG.get(Path(s).suffix.lower(), target["language"]) for s in target.get("sources", []))) == 1:
        return str(cfg["compilers"][target["language"]])
    return str(cfg["compilers"][lang])


CHILD_SECRET_ENV_KEYS = (
    "CODEBUFF_API_KEY",
    "FREEBUFF_API_KEY",
    "GITHUB_TOKEN",
    "FORGEJO_TOKEN",
    "GH_TOKEN",
    "ACTIONS_RUNTIME_TOKEN",
    "ACTIONS_ID_TOKEN_REQUEST_TOKEN",
    "ACTIONS_ID_TOKEN_REQUEST_URL",
)


def clean_child_env(extra: dict[str, Any] | None = None) -> dict[str, str]:
    """Return an environment for target commands without CI secrets."""
    env = os.environ.copy()
    for key in CHILD_SECRET_ENV_KEYS:
        env.pop(key, None)
    if extra:
        env.update({str(k): str(v) for k, v in extra.items()})
    for key in CHILD_SECRET_ENV_KEYS:
        env.pop(key, None)
    return env


def helpful_compiler_error(compiler: str, output: str) -> str:
    if "cc1obj" in output or "cc1objplus" in output:
        return (
            f"Objective-C or Objective-C++ compiler support is missing for '{compiler}'. On Debian/Ubuntu "
            "install 'gobjc gobjc++'; on macOS use the Xcode command line tools."
        )
    return ""


def compile_target(root: Path, cfg: dict[str, Any], target: dict[str, Any]) -> tuple[Path, str]:
    safe = target["safe_name"]
    build_dir = root / ".agent" / "build" / safe
    if build_dir.exists():
        shutil.rmtree(build_dir)
    build_dir.mkdir(parents=True, exist_ok=True)
    compile_log = build_dir / "compile.log"
    default_binary = build_dir / safe
    lines: list[str] = []

    if target.get("build"):
        build_cmd = str(target["build"])
        lines.append(f"$ {build_cmd}")
        try:
            proc = subprocess.run(
                build_cmd,
                shell=True,
                cwd=str(root),
                env=clean_child_env(),
                capture_output=True,
                text=True,
                timeout=float(target.get("build_timeout_seconds", cfg["build_timeout_seconds"])),
            )
        except subprocess.TimeoutExpired as exc:
            write_text(compile_log, "\n".join(lines) + f"\nTIMEOUT after {exc.timeout}s\n")
            raise BenchError(f"build timed out after {exc.timeout}s") from exc
        lines.append(proc.stdout + proc.stderr)
        write_text(compile_log, "\n".join(lines))
        if proc.returncode != 0:
            raise BenchError("build command failed:\n" + tail_text(proc.stdout + proc.stderr))
        binary = root / str(target.get("binary") or f".agent/build/{safe}/{safe}")
        if not binary.exists():
            raise BenchError(
                f"build command succeeded but binary was not found at {normalize_rel(root, binary)}. "
                "Set target.binary and make sure the build uses -pg at compile and link time."
            )
        return binary, compile_log.as_posix()

    sources: list[Path] = []
    for raw in target["sources"]:
        src = (root / raw).resolve()
        if not src.exists():
            raise BenchError(f"source not found: {raw}")
        sources.append(src)

    cflags = [str(x) for x in cfg.get("cflags", [])] + [str(x) for x in target.get("cflags", [])]
    ldflags = [str(x) for x in cfg.get("ldflags", [])] + [str(x) for x in target.get("ldflags", [])]
    include_dirs = [root] + [(root / str(x)).resolve() for x in cfg.get("include_dirs", [])]
    include_dirs += [(root / str(x)).resolve() for x in target.get("include_dirs", [])]

    objects: list[Path] = []
    languages: list[str] = []
    compiler_failures: list[tuple[str, str]] = []
    for src in sources:
        ext = src.suffix.lower()
        lang = EXT_LANG.get(ext) or target.get("language")
        if lang not in cfg["compilers"]:
            raise BenchError(f"unsupported source type for {normalize_rel(root, src)}; set target.language or use .c/.cpp/.m/.mm")
        languages.append(str(lang))
        compiler = compiler_for(str(lang), cfg, target)
        if not shutil.which(compiler):
            hint = helpful_compiler_error(compiler, "")
            raise BenchError(f"compiler '{compiler}' not found. {hint}".strip())
        obj = build_dir / f"{len(objects):02d}-{src.stem}.o"
        cmd = [compiler, "-c", str(src), "-o", str(obj)]
        cmd += [f"-I{d}" for d in include_dirs]
        # GCC's Objective-C front end defaults to gnu89; modern .m files expect C99/C11.
        if lang == "objc" and not any(str(f).startswith("-std=") for f in cflags):
            cmd.append("-std=gnu11")
        cmd += cflags
        lines.append("$ " + command_text(cmd))
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(root),
                env=clean_child_env(),
                capture_output=True,
                text=True,
                timeout=float(target.get("build_timeout_seconds", cfg["build_timeout_seconds"])),
            )
        except subprocess.TimeoutExpired as exc:
            write_text(compile_log, "\n".join(lines) + f"\nTIMEOUT after {exc.timeout}s\n")
            raise BenchError(f"compile timed out after {exc.timeout}s for {normalize_rel(root, src)}") from exc
        if proc.stdout:
            lines.append(proc.stdout.rstrip())
        if proc.stderr:
            lines.append(proc.stderr.rstrip())
        if proc.returncode != 0:
            write_text(compile_log, "\n".join(lines))
            combined = (proc.stdout or "") + (proc.stderr or "")
            compiler_failures.append((str(src), f"compile failed for {normalize_rel(root, src)}:\n{tail_text(combined)}"))
            break
        objects.append(obj)

    if compiler_failures:
        output = compiler_failures[0][1]
        hint = helpful_compiler_error(target.get("compiler") or str(cfg["compilers"][languages[0]]), "\n".join(lines))
        raise BenchError((output + ("\n" + hint if hint else "")))

    link_lang = "cpp" if any(l in ("cpp", "objcpp") for l in languages) else (languages[0] if languages else "c")
    linker = target.get("linker") or cfg["compilers"][link_lang]
    if not shutil.which(str(linker)):
        raise BenchError(f"linker '{linker}' not found")
    cmd = [str(linker), *[str(o) for o in objects], *ldflags, "-o", str(default_binary)]
    lines.append("$ " + command_text(cmd))
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(root),
            env=clean_child_env(),
            capture_output=True,
            text=True,
            timeout=float(target.get("build_timeout_seconds", cfg["build_timeout_seconds"])),
        )
    except subprocess.TimeoutExpired as exc:
        write_text(compile_log, "\n".join(lines) + f"\nTIMEOUT after {exc.timeout}s\n")
        raise BenchError(f"link timed out after {exc.timeout}s") from exc
    if proc.stdout:
        lines.append(proc.stdout.rstrip())
    if proc.stderr:
        lines.append(proc.stderr.rstrip())
    write_text(compile_log, "\n".join(lines))
    if proc.returncode != 0:
        raise BenchError("link failed:\n" + tail_text((proc.stdout or "") + (proc.stderr or "")))
    return default_binary, compile_log.as_posix()


DOCTOR_LANGS = ("c", "cpp", "objc", "objcpp")
DOCTOR_PROBES = {
    "c": ("probe.c", "int main(void) { return 0; }\n", []),
    "cpp": ("probe.cpp", "int main() { return 0; }\n", []),
    "objc": ("probe.m", "int main(void) { return 0; }\n", ["-std=gnu11"]),
    "objcpp": ("probe.mm", "int main() { return 0; }\n", []),
}


def first_output_line(text: str, fallback: str = "") -> str:
    for line in (text or "").splitlines():
        stripped = line.strip()
        if stripped:
            return stripped[:240]
    return fallback


def probe_compiler(compiler: str, lang: str) -> tuple[bool, str]:
    """Compile and link a tiny program with -pg using the configured compiler."""
    filename, source, std_flags = DOCTOR_PROBES[lang]
    with tempfile.TemporaryDirectory(prefix="slow-code-doctor-") as tmp:
        src = Path(tmp) / filename
        out = Path(tmp) / f"probe-{lang}"
        src.write_text(source, encoding="utf-8")
        cmd = [compiler, "-O2", "-g", "-pg", *std_flags, str(src), "-o", str(out), "-pg"]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as exc:
            return False, first_output_line(str(exc), "probe build failed")
        if proc.returncode == 0 and out.exists():
            return True, ""
        output = (proc.stdout or "") + "\n" + (proc.stderr or "")
        hint = helpful_compiler_error(compiler, output)
        return False, hint or first_output_line(output, f"exit code {proc.returncode}")


def has_debug_flag(flags: Iterable[Any]) -> bool:
    for flag in flags:
        value = str(flag)
        if value == "-g" or (value.startswith("-g") and value != "-g0"):
            return True
    return False


def cmd_doctor(args: argparse.Namespace) -> int:
    root = Path(args.repo_root).resolve()
    config_path = resolve_cli_path(root, args.config, ".agent/config.json")
    config_rel = normalize_rel(root, config_path)
    lines: list[str] = ["Slow-code doctor", f"Repository: {root}", f"Config: {config_rel}"]
    errors = 0
    warnings = 0

    def section(title: str) -> None:
        lines.append("")
        lines.append(title)

    def emit(level: str, text: str) -> None:
        nonlocal errors, warnings
        if level == "fail":
            errors += 1
        elif level == "warn":
            warnings += 1
        prefix = {"ok": "  [ok]   ", "warn": "  [warn] ", "fail": "  [FAIL] "}[level]
        lines.append(prefix + text)

    def finish() -> int:
        if errors:
            lines.append("")
            lines.append(f"Doctor found {errors} error(s) and {warnings} warning(s). Fix the errors, then run doctor again.")
        elif warnings:
            lines.append("")
            lines.append(f"Doctor passed with {warnings} warning(s).")
        else:
            lines.append("")
            lines.append("Doctor passed.")
        sys.stdout.write("\n".join(lines) + "\n")
        return 1 if errors else 0

    section("Config")
    try:
        cfg = load_config(root, config_path)
    except BenchError as exc:
        emit("fail", f"Cannot load config {config_rel}: {exc}")
        return finish()
    if config_path.exists():
        emit("ok", f"{config_rel} loaded")
    else:
        emit("warn", f"{config_rel} not found; using built-in defaults")
    schema = cfg.get("schema_version")
    if schema == SCHEMA_VERSION:
        emit("ok", f"schema_version is {SCHEMA_VERSION}")
    else:
        emit("warn", f"schema_version is {schema!r}; expected {SCHEMA_VERSION}")
    if cfg.get("regression_gate"):
        emit(
            "ok",
            f"regression gate is on (fail benchmark jobs at >= {cfg['regression_percent']}% increase and >= {cfg['regression_min_seconds']} s)",
        )
    else:
        emit("ok", "regression gate is off (tracking-only mode)")
    raw_targets = cfg.get("targets") or []
    if raw_targets:
        emit("ok", f"{len(raw_targets)} explicit target(s) configured; auto-discovery is off")
    elif not cfg.get("auto_discover", True):
        emit("warn", "auto_discover is disabled and no explicit targets are configured")
    else:
        emit("ok", "no explicit targets; auto-discovery is on")

    targets: list[dict[str, Any]] = []
    notes: list[str] = []
    resolve_error: str | None = None
    try:
        targets, notes = resolve_targets(root, cfg)
    except BenchError as exc:
        resolve_error = str(exc)

    needed_langs = {"c", "cpp"}
    for target in targets:
        if target.get("language"):
            needed_langs.add(str(target["language"]))
        for raw in target.get("sources", []):
            lang = EXT_LANG.get(Path(raw).suffix.lower())
            if lang:
                needed_langs.add(lang)

    section("Compilers")
    for lang in DOCTOR_LANGS:
        compiler = str(cfg["compilers"][lang])
        required = lang in needed_langs
        level = "fail" if required else "warn"
        optional_note = ""
        if not required:
            suffix = ".m" if lang == "objc" else ".mm"
            optional_note = f" (needed only for {suffix} sources)"
        path = shutil.which(compiler)
        if not path:
            hint = " (install gobjc)" if lang == "objc" else (" (install gobjc++)" if lang == "objcpp" else "")
            emit(level, f"{lang} compiler '{compiler}': not found{hint}{optional_note}")
            continue
        ok, detail = probe_compiler(compiler, lang)
        if ok:
            emit("ok", f"{lang} compiler '{compiler}' ({path}): compiled and linked a -pg probe")
        else:
            emit(level, f"{lang} compiler '{compiler}': probe build failed - {detail}{optional_note}")

    section("Tools")
    gprof = shutil.which("gprof")
    if not gprof:
        emit("fail", "gprof: not found (install binutils)")
    else:
        try:
            proc = subprocess.run([gprof, "--version"], capture_output=True, text=True, timeout=15)
            if proc.returncode == 0:
                version = first_output_line((proc.stdout or "") + "\n" + (proc.stderr or ""), "version unknown")
                emit("ok", f"gprof: {gprof} ({version})")
            else:
                detail = first_output_line((proc.stdout or "") + "\n" + (proc.stderr or ""), f"exit code {proc.returncode}")
                emit("fail", f"gprof: cannot run ({detail})")
        except (OSError, subprocess.SubprocessError) as exc:
            emit("fail", f"gprof: cannot run ({first_output_line(str(exc), 'execution failed')})")
    cxxfilt = shutil.which("c++filt")
    if cxxfilt:
        emit("ok", f"c++filt: {cxxfilt}")
    else:
        emit("warn", "c++filt: not found; C++ function names may stay mangled (install binutils)")

    section("Targets")
    if resolve_error is not None:
        emit("fail", f"Cannot resolve targets: {resolve_error}")
    elif not targets:
        emit("fail", "No benchmark targets found")
        for note in notes:
            lines.append("         " + note)
    else:
        for target in targets:
            name = target["name"]
            language = str(target.get("language") or "")
            if not language and target.get("sources"):
                language = EXT_LANG.get(Path(target["sources"][0]).suffix.lower(), "unknown")
            if not language:
                language = "custom build"
            is_auto = bool(target.get("auto"))
            tag = f"target '{name}' ({language})" + (" [auto]" if is_auto else "")
            issue_level = "warn" if is_auto else "fail"
            auto_note = " (auto-discovered target; the tracker will skip it)" if is_auto else ""
            if not target.get("build"):
                cflags = [str(x) for x in cfg.get("cflags", [])] + [str(x) for x in target.get("cflags", [])]
                ldflags = [str(x) for x in cfg.get("ldflags", [])] + [str(x) for x in target.get("ldflags", [])]
                if "-pg" not in cflags:
                    emit(issue_level, f"{tag}: cflags do not include -pg; gprof cannot sample it{auto_note}")
                if "-pg" not in ldflags:
                    emit(issue_level, f"{tag}: ldflags do not include -pg; no profile may be written{auto_note}")
                if not has_debug_flag(cflags):
                    emit("warn", f"{tag}: cflags do not include -g; gprof may lack line details")
            else:
                emit("warn", f"{tag}: custom build; doctor cannot verify that -pg and -g reach every file")
            try:
                binary, _ = compile_target(root, cfg, target)
            except BenchError as exc:
                detail_lines = [ln.strip() for ln in str(exc).splitlines() if ln.strip()]
                detail = detail_lines[0] if detail_lines else "unknown error"
                if is_auto:
                    emit("warn", f"{tag}: build failed; the tracker will skip this auto-discovered target - {detail}")
                else:
                    emit("fail", f"{tag}: build failed - {detail}")
                for extra in detail_lines[1:4]:
                    lines.append("         " + extra[:240])
                if is_auto:
                    lines.append("         Add an explicit target in .agent/config.json if it needs helper sources or must fail the job.")
                log = root / ".agent" / "build" / target["safe_name"] / "compile.log"
                if log.exists():
                    lines.append("         Log: " + normalize_rel(root, log))
            else:
                emit("ok", f"{tag}: built {normalize_rel(root, binary)}")

    return finish()


def demangle_names(names: Iterable[str]) -> dict[str, str]:
    unique = sorted(set(names))
    result = {n: n for n in unique}
    if not unique:
        return result
    filt = shutil.which("c++filt")
    if not filt:
        return result
    try:
        proc = subprocess.run(
            [filt], input="\n".join(unique) + "\n", capture_output=True, text=True, timeout=30
        )
    except (OSError, subprocess.SubprocessError):
        return result
    if proc.returncode != 0:
        return result
    output = proc.stdout.splitlines()
    if len(output) != len(unique):
        return result
    for raw, pretty in zip(unique, output):
        result[raw] = pretty.strip() or raw
    return result


def parse_profile(text: str) -> list[dict[str, Any]]:
    """Parse gprof flat-profile output, with or without -l line locations."""
    entries: list[dict[str, Any]] = []
    for line in text.splitlines():
        m = GPROF_HEADER_RE.match(line)
        if not m:
            continue
        rest = m.group(4).strip()
        file_name: str | None = None
        line_no: int | None = None
        lm = GPROF_LINE_RE.match(rest)
        if lm:
            file_name = lm.group("file").strip()
            line_no = int(lm.group("line"))
            prefix = lm.group(1).strip()
        else:
            prefix = rest
        tokens = prefix.split()
        numeric: list[str] = []
        idx = 0
        while idx < len(tokens) and len(numeric) < 3 and NUM_RE.match(tokens[idx]):
            numeric.append(tokens[idx])
            idx += 1
        raw_name = " ".join(tokens[idx:]).strip()
        if not raw_name:
            continue
        calls = None
        if len(numeric) == 3:
            try:
                calls = int(float(numeric[0]))
            except ValueError:
                calls = None
        entries.append(
            {
                "raw_function": raw_name,
                "file": file_name,
                "line": line_no,
                "pct": float(m.group(1)),
                "cumulative_seconds": float(m.group(2)),
                "self_seconds": float(m.group(3)),
                "calls": calls,
            }
        )
    return entries


def run_gprof(gprof: str, binary: Path, gmon: Path) -> tuple[list[dict[str, Any]], bool, str]:
    """Return (entries, line_mode, note). Try line mode first, then flat mode."""
    notes: list[str] = []
    try:
        proc = subprocess.run(
            [gprof, "-b", "-p", "-l", str(binary), str(gmon)],
            capture_output=True,
            text=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired:
        proc = None
        notes.append("gprof line mode timed out")
    if proc is not None and proc.returncode == 0 and "miscounted" not in (proc.stdout + proc.stderr):
        entries = parse_profile(proc.stdout)
        if entries:
            return entries, False, ""
    try:
        proc2 = subprocess.run(
            [gprof, "-b", "-p", str(binary), str(gmon)],
            capture_output=True,
            text=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired as exc:
        raise BenchError(f"gprof timed out after {exc.timeout}s") from exc
    if proc2.returncode != 0:
        detail = tail_text((proc2.stdout or "") + (proc2.stderr or ""))
        raise BenchError(f"gprof failed:\n{detail}")
    entries = parse_profile(proc2.stdout)
    if not entries:
        if notes:
            eprint("bench.py: " + "; ".join(notes))
        return [], False, ""
    if notes:
        eprint("bench.py: " + "; ".join(notes))
    line_mode = any(e.get("line") is not None for e in entries)
    return entries, line_mode, ""


def normalize_profile_file(
    raw: str | None, root: Path, run_cwd: Path, build_dir: Path, source_dirs: list[Path]
) -> str | None:
    if not raw:
        return None
    p = Path(raw)
    candidates: list[Path] = []
    if p.is_absolute():
        candidates.append(p)
    else:
        candidates += [root / p, run_cwd / p, build_dir / p] + [d / p for d in source_dirs]
    for c in candidates:
        if c.exists():
            try:
                return c.resolve().relative_to(root.resolve()).as_posix()
            except (ValueError, OSError):
                return c.as_posix()
    if not p.is_absolute():
        return p.as_posix()
    return raw


def function_name_candidates(func: str) -> list[str]:
    clean = func.strip()
    clean = re.sub(r"\s+", " ", clean)
    # Remove a trailing parameter list. This is deliberately simple; uncommon
    # names such as operator() fall back to the final component below.
    paren = clean.find("(")
    if paren > 0:
        clean = clean[:paren].strip()
    prev = None
    while prev != clean:
        prev = clean
        clean = re.sub(r"<[^<>]*>", "", clean)
    clean = clean.strip()
    parts = [p.strip() for p in clean.split("::") if p.strip()]
    if not parts:
        return []
    candidates: list[str] = []
    if len(parts) >= 2:
        candidates.append("::".join(parts[-2:]))
    if len(parts) >= 3:
        candidates.append("::".join(parts[1:]))
    candidates.append(parts[-1])
    out: list[str] = []
    for c in candidates:
        if c and c not in out:
            out.append(c)
    return out


def definition_pattern(name: str) -> re.Pattern[str]:
    escaped = re.escape(name)
    escaped = escaped.replace(r"\ ", r"\s+")
    return re.compile(
        r"(?m)^[ \t]*(?!//|/\*|\*|#)[^\n;{}]*\b"
        + escaped
        + r"\s*\([^;{}]*\)\s*(?:const\s*)?(?:noexcept(?:\s*\([^)]*\))?\s*)?"
        + r"(?:override\s*)?(?:final\s*)?\{"
    )


def locate_function_in_file(path: Path, func: str) -> int | None:
    try:
        if path.stat().st_size > 2_000_000:
            return None
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    for name in function_name_candidates(func):
        m = definition_pattern(name).search(text)
        if m:
            return text.count("\n", 0, m.start()) + 1
    return None


class SourceIndex:
    """Lazy source index for mapping a demangled function name to file and line."""

    def __init__(self, root: Path, cfg: dict[str, Any], priority_files: list[Path]):
        self.root = root
        self.cfg = cfg
        self.priority_files = [p.resolve() for p in priority_files if p.exists()]
        self._others: list[Path] | None = None
        self._cache: dict[str, tuple[str | None, int | None, str]] = {}
        self._line_cache: dict[tuple[Path, str], int | None] = {}

    def _other_files(self) -> list[Path]:
        if self._others is None:
            seen = set(self.priority_files)
            self._others = [p.resolve() for p in repo_source_files(self.root, self.cfg) if p.resolve() not in seen]
        return self._others

    def locate_line(self, path: Path, func: str) -> int | None:
        key = (path.resolve(), func)
        if key not in self._line_cache:
            self._line_cache[key] = locate_function_in_file(path, func)
        return self._line_cache[key]

    def locate(self, func: str) -> tuple[str | None, int | None, str]:
        if func in self._cache:
            return self._cache[func]
        for path in [*self.priority_files, *self._other_files()]:
            line = self.locate_line(path, func)
            if line is not None:
                result = (normalize_rel(self.root, path), line, "source-search")
                self._cache[func] = result
                return result
        result = (None, None, "unresolved")
        self._cache[func] = result
        return result


def profile_target(
    root: Path, cfg: dict[str, Any], target: dict[str, Any], gprof: str
) -> tuple[list[dict[str, Any]], dict[str, Any], list[str]]:
    """Build, run and profile one target. Returns (hotspots, target_result, warnings)."""
    name = target["name"]
    warnings: list[str] = []
    started = time.time()
    build_dir = root / ".agent" / "build" / target["safe_name"]
    build_dir.mkdir(parents=True, exist_ok=True)
    run_log = build_dir / "run.log"
    if run_log.exists():
        run_log.unlink()
    target_sources = [(root / s).resolve() for s in target.get("sources", [])]

    binary, _compile_log = compile_target(root, cfg, target)
    runs = int(target.get("runs", cfg.get("runs", 1)))
    timeout = float(target.get("timeout_seconds", cfg.get("timeout_seconds", 120)))
    run_cwd = (root / str(target.get("run_cwd", target.get("workdir", ".")))).resolve()
    if not run_cwd.is_dir():
        raise BenchError(f"run directory does not exist: {normalize_rel(root, run_cwd)}")
    run_cmd = str(target.get("run") or shlex.quote(str(binary)))

    # Clear stale profiles before starting.
    for stale in build_dir.glob("gmon.*"):
        try:
            stale.unlink()
        except OSError:
            pass
    stale_gmon = run_cwd / "gmon.out"
    if stale_gmon.exists():
        try:
            stale_gmon.unlink()
        except OSError:
            pass

    all_runs: dict[tuple[str, str | None], dict[str, Any]] = {}
    total_per_run: list[float] = []
    elapsed: list[float] = []
    source_dirs = sorted({p.parent for p in target_sources})
    demangle_cache: dict[str, str] = {}

    with run_log.open("a", encoding="utf-8") as log_fh:
        log_fh.write(f"# target: {name}\n# command: {run_cmd}\n# cwd: {run_cwd}\n")
        for run_idx in range(1, runs + 1):
            env = clean_child_env(target.get("env", {}))
            env["GMON_OUT_PREFIX"] = str(build_dir / "gmon")
            log_fh.write(f"\n## run {run_idx}/{runs}\n")
            log_fh.flush()
            t0 = time.time()
            try:
                proc = subprocess.run(
                    run_cmd,
                    shell=True,
                    cwd=str(run_cwd),
                    env=env,
                    stdout=log_fh,
                    stderr=subprocess.STDOUT,
                    timeout=timeout,
                )
            except subprocess.TimeoutExpired as exc:
                log_fh.write(f"\nTIMEOUT after {timeout}s\n")
                raise BenchError(f"benchmark run timed out after {timeout}s ({runs} run(s)); see {normalize_rel(root, run_log)}") from exc
            elapsed.append(time.time() - t0)
            if proc.returncode != 0:
                raise BenchError(
                    f"benchmark exited with code {proc.returncode}; see {normalize_rel(root, run_log)}\n"
                    + tail_text(run_log.read_text(encoding="utf-8", errors="ignore")[-2500:])
                )

            gmon_files = sorted(p for p in build_dir.glob("gmon.*") if p.is_file())
            legacy = run_cwd / "gmon.out"
            if legacy.exists():
                gmon_files.append(legacy)
            if not gmon_files:
                raise BenchError(
                    "no gmon profile was written. Compile AND link with -pg, run the instrumented binary, "
                    "and let it exit normally (do not call _exit)."
                )

            run_map: dict[tuple[str, str | None], dict[str, Any]] = {}
            for gmon in gmon_files:
                raw_entries, _line_mode, _note = run_gprof(gprof, binary, gmon)
                unknown = [e["raw_function"] for e in raw_entries if e["raw_function"] not in demangle_cache]
                if unknown:
                    demangle_cache.update(demangle_names(unknown))
                for e in raw_entries:
                    func = demangle_cache.get(e["raw_function"], e["raw_function"])
                    f = normalize_profile_file(e.get("file"), root, run_cwd, build_dir, source_dirs)
                    key = (func, f)
                    rec = run_map.setdefault(
                        key,
                        {
                            "function": func,
                            "file": f,
                            "line": None,
                            "line_self": -1.0,
                            "line_known": False,
                            "self": 0.0,
                            "calls": None,
                        },
                    )
                    rec["self"] += float(e["self_seconds"])
                    if e.get("line") is not None and float(e["self_seconds"]) >= rec["line_self"]:
                        rec["line"] = int(e["line"])
                        rec["line_self"] = float(e["self_seconds"])
                        rec["line_known"] = True
                    if e.get("calls") is not None:
                        rec["calls"] = e["calls"] if rec["calls"] is None else max(rec["calls"], e["calls"])

            for key, rec in run_map.items():
                acc = all_runs.setdefault(
                    key,
                    {"function": rec["function"], "file": rec["file"], "line": None, "line_self": -1.0,
                     "line_known": False, "sum_self": 0.0, "calls": None},
                )
                acc["sum_self"] += rec["self"]
                if rec["line_known"] and rec["line_self"] >= acc["line_self"]:
                    acc["line"] = rec["line"]
                    acc["line_self"] = rec["line_self"]
                    acc["line_known"] = True
                if rec["calls"] is not None:
                    acc["calls"] = rec["calls"] if acc["calls"] is None else max(acc["calls"], rec["calls"])
            total_per_run.append(sum(rec["self"] for rec in run_map.values()))

            for gmon in gmon_files:
                try:
                    gmon.unlink()
                except OSError:
                    pass

    total_self = sum(total_per_run) / runs if total_per_run else 0.0
    if total_self <= 0:
        warnings.append(
            f"{name}: gprof recorded no positive samples. Make the benchmark run longer (aim for at least 0.5 s)."
        )

    index = SourceIndex(root, cfg, target_sources)
    aggregated: dict[tuple[str, str | None], dict[str, Any]] = {}
    for acc in all_runs.values():
        avg_self = acc["sum_self"] / runs
        if avg_self <= 0:
            continue
        func = acc["function"]
        file_name = acc["file"]
        line = acc["line"]
        file_source = "gprof-line" if (file_name and acc["line_known"]) else None
        known_path: Path | None = None
        if file_name:
            candidate = Path(file_name) if Path(file_name).is_absolute() else root / file_name
            if candidate.exists():
                known_path = candidate
        if file_name and known_path is None:
            # A custom build command can leave a bare file name (for example
            # "slow.c") that is not relative to the repository root. Resolve it
            # by searching the actual source files instead of trusting the name.
            located_file, located_line, located_source = index.locate(func)
            if located_file:
                file_name, line, file_source = located_file, located_line, located_source
        elif file_name and line is None and known_path is not None:
            located = index.locate_line(known_path, func)
            if located is not None:
                line = located
                file_source = "source-search"
        if not file_name:
            file_name, line, file_source = index.locate(func)
        key = (func, file_name)
        existing = aggregated.get(key)
        if existing:
            # A line-mode entry and a flat entry can collide after file resolution.
            existing["_sum_self"] += avg_self
            existing["_max_calls"] = max(existing["_max_calls"], acc["calls"] or 0) or None
            if line is not None and (existing.get("line") is None or file_source == "gprof-line"):
                existing["line"] = line
                existing["file_source"] = file_source or existing["file_source"]
        else:
            aggregated[key] = {
                "function": func,
                "file": file_name,
                "line": line,
                "file_source": file_source or "unresolved",
                "_sum_self": avg_self,
                "_max_calls": acc["calls"],
                "_sum_calls": acc["calls"] or 0,
            }

    records: list[dict[str, Any]] = []
    for rec in aggregated.values():
        self_avg = rec.pop("_sum_self")
        calls_sum = rec.pop("_sum_calls", None)
        calls_max = rec.pop("_max_calls", None)
        records.append(
            {
                "target": name,
                "function": rec["function"],
                "language": EXT_LANG.get((root / rec["file"]).suffix.lower(), target.get("language", "c")) if rec.get("file") else target.get("language", "c"),
                "file": rec["file"],
                "line": rec["line"],
                "file_source": rec["file_source"],
                "self_seconds": round(self_avg, 4),
                "percent": round((100.0 * self_avg / total_self) if total_self > 0 else 0.0, 2),
                "calls": calls_max if calls_max is not None else (calls_sum or None),
            }
        )
    records.sort(key=lambda r: (-r["self_seconds"], r["target"], r["function"]))
    top_n = int(target.get("top_n", cfg.get("top_n", 25)))
    records = records[:top_n]

    target_language = target.get("language") or (
        EXT_LANG.get(target_sources[0].suffix.lower(), "c") if target_sources else "unknown"
    )
    if target_language == "unknown" and records:
        target_language = records[0].get("language") or "unknown"
    result = {
        "name": name,
        "status": "ok",
        "language": target_language,
        "sources": [normalize_rel(root, p) for p in target_sources],
        "auto": bool(target.get("auto", False)),
        "runs": runs,
        "hotspot_count": len(records),
        "elapsed_seconds": round(sum(elapsed) / len(elapsed), 4) if elapsed else 0.0,
        "total_self_seconds": round(total_self, 4),
        "duration_seconds": round(time.time() - started, 3),
        "log": normalize_rel(root, run_log),
        "message": "",
    }
    return records, result, warnings


def hotspot_id(target: str, function: str, file_name: str | None) -> str:
    raw = f"{target}\0{function}\0{file_name or ''}".encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:12]


def select_hotspots(state: dict[str, Any]) -> list[dict[str, Any]]:
    last = state.get("last_run") or {}
    run_id = last.get("id")
    items = [
        h for h in state.get("hotspots", [])
        if h.get("last_run_id") == run_id and isinstance(h.get("last_rank"), int)
    ]
    items.sort(key=lambda h: h["last_rank"])
    return items


def resolve_request(state: dict[str, Any], request: str) -> list[dict[str, Any]]:
    req = (request or "").strip()
    if not req:
        raise SelectError("The conversion request is empty.")
    low = req.lower()
    current = select_hotspots(state)
    if not current:
        raise SelectError("No hotspots are recorded for the latest run. Run 'bench.py run' first.")

    if low in ("top", "slowest", "slowest function", "top:1", "top=1"):
        return current[:1]
    m = re.fullmatch(r"top\s*[:=]\s*(\d+)", low)
    if m:
        n = int(m.group(1))
        if n < 1:
            raise SelectError("top:N needs N >= 1.")
        return current[:n]
    if low in ("all", "top:all", "top=all"):
        return current

    exact_ids = [h for h in current if h["id"] == low]
    if len(exact_ids) == 1:
        return exact_ids

    if re.fullmatch(r"\d+(?:\s*[-,]\s*\d+)*", low):
        wanted: set[int] = set()
        for part in re.split(r"\s*,\s*", low):
            if "-" in part:
                a, b = [int(x.strip()) for x in part.split("-", 1)]
                if a > b:
                    raise SelectError(f"Invalid rank range '{part}'.")
                wanted.update(range(a, b + 1))
            else:
                wanted.add(int(part))
        by_rank = {h["last_rank"]: h for h in current}
        missing = sorted(r for r in wanted if r not in by_rank)
        if missing:
            raise SelectError(
                "Rank(s) not present in the latest run: " + ", ".join(str(r) for r in missing)
                + f". Valid ranks are 1-{len(current)}."
            )
        return [by_rank[r] for r in sorted(wanted)]

    # Hotspot id (full or unambiguous prefix of at least 4 characters).
    id_matches = [h for h in current if h["id"] == low or (len(low) >= 4 and h["id"].startswith(low))]
    if len(id_matches) == 1:
        return id_matches
    if len(id_matches) > 1:
        raise SelectError("ID prefix is ambiguous: " + ", ".join(f"{h['id']} ({h['function']})" for h in id_matches))

    checks = [
        lambda h: f"{h['target']}:{h['function']}" == req,
        lambda h: h["function"] == req,
        lambda h: h["function"].lower() == low,
        lambda h: f"{h['target']}:{h['function']}".lower() == low,
        lambda h: low in h["function"].lower(),
        lambda h: low in f"{h['target']}:{h['function']}".lower(),
    ]
    for check in checks:
        matches = [h for h in current if check(h)]
        if len(matches) == 1:
            return matches
        if len(matches) > 1:
            raise SelectError(
                f"Request '{request}' matches multiple hotspots: "
                + ", ".join(f"#{h['last_rank']} {h['id']} {h['function']}" for h in matches)
                + ". Use a rank, hotspot ID, or exact target:function."
            )
    raise SelectError(
        f"No hotspot in the latest run matches '{request}'. Valid selectors: top, top:N, ranks (1,3 or 1-3), "
        "hotspot ID, function name, target:function, or 'all'."
    )


def regression_gate_result(run_meta: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    regressions = run_meta.get("regressions")
    if not isinstance(regressions, list):
        regressions = []
    enabled = bool(cfg.get("regression_gate", False))
    return {
        "enabled": enabled,
        "failed": enabled and len(regressions) > 0,
        "threshold_percent": float(cfg.get("regression_percent", 20.0)),
        "min_seconds": float(cfg.get("regression_min_seconds", 0.05)),
        "regressions": regressions,
    }


def regression_gate_for_state(state: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    """Evaluate the gate from the latest run with the current thresholds.

    Recomputing from tracked history lets a config change take effect without a
    new benchmark run and keeps the gate result aligned with the Markdown report.
    Older registries without usable history fall back to saved regressions.
    """
    last = state.get("last_run") or {}
    reg_min = float(cfg.get("regression_min_seconds", 0.05))
    reg_pct = float(cfg.get("regression_percent", 20.0))
    derived: list[dict[str, Any]] = []
    has_latest_history = False
    for h in state.get("hotspots", []):
        if not isinstance(h, dict) or h.get("id") is None:
            continue
        if h.get("last_run_id") != last.get("id"):
            continue
        hist = h.get("history") or []
        if len(hist) < 2:
            continue
        has_latest_history = True
        prev = float(hist[-2].get("self_seconds") or 0.0)
        cur = float(hist[-1].get("self_seconds") or 0.0)
        if prev <= 0 or cur <= prev or cur < reg_min:
            continue
        change = (cur - prev) / prev * 100.0
        if change >= reg_pct:
            derived.append(
                {
                    "id": h.get("id"),
                    "target": h.get("target"),
                    "function": h.get("function"),
                    "file": h.get("file"),
                    "line": h.get("line"),
                    "status": h.get("status") or "open",
                    "previous_seconds": round(prev, 4),
                    "current_seconds": round(cur, 4),
                    "change_percent": round(change, 1),
                }
            )
    if has_latest_history:
        regressions = derived
    else:
        regressions = last.get("regressions")
        regressed_ids = last.get("regressed_hotspot_ids") or []
        if not isinstance(regressions, list) or (not regressions and regressed_ids):
            by_id = {
                h.get("id"): h
                for h in state.get("hotspots", [])
                if isinstance(h, dict) and h.get("id")
            }
            derived = []
            for hid in regressed_ids:
                h = by_id.get(hid) or {}
                hist = h.get("history") or []
                prev = float(hist[-2].get("self_seconds") or 0.0) if len(hist) >= 2 else 0.0
                cur = float(hist[-1].get("self_seconds") or 0.0) if hist else 0.0
                change = ((cur - prev) / prev * 100.0) if prev > 0 else 0.0
                derived.append(
                    {
                        "id": hid,
                        "target": h.get("target"),
                        "function": h.get("function"),
                        "file": h.get("file"),
                        "line": h.get("line"),
                        "status": h.get("status") or "open",
                        "previous_seconds": round(prev, 4),
                        "current_seconds": round(cur, 4),
                        "change_percent": round(change, 1),
                    }
                )
            regressions = derived
        filtered: list[dict[str, Any]] = []
        for r in regressions if isinstance(regressions, list) else []:
            if not isinstance(r, dict):
                continue
            prev = float(r.get("previous_seconds") or 0.0)
            cur = float(r.get("current_seconds") or 0.0)
            if prev <= 0 or cur <= prev or cur < reg_min:
                continue
            change = (cur - prev) / prev * 100.0
            if change >= reg_pct:
                item = dict(r)
                item["change_percent"] = round(change, 1)
                filtered.append(item)
        regressions = filtered
    return regression_gate_result({"regressions": regressions}, cfg)


def refresh_regression_state(state: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    """Recompute the gate and keep the report's regression fields in sync."""
    gate = regression_gate_for_state(state, cfg)
    last = state.get("last_run")
    if isinstance(last, dict):
        regressions = gate.get("regressions")
        if not isinstance(regressions, list):
            regressions = []
        last["regression_gate"] = gate
        last["regressions"] = regressions
        last["regressed_hotspot_ids"] = [
            r.get("id") for r in regressions if isinstance(r, dict) and r.get("id")
        ]
    return gate


def update_state(
    state: dict[str, Any],
    current: list[dict[str, Any]],
    run_meta: dict[str, Any],
    cfg: dict[str, Any],
) -> None:
    existing = {h.get("id"): h for h in state.get("hotspots", []) if isinstance(h, dict) and h.get("id")}
    at = run_meta["at"]
    run_id = run_meta["id"]
    commit = run_meta.get("commit")
    max_history = int(cfg.get("max_history", 30))
    reg_pct = float(cfg.get("regression_percent", 20.0))
    reg_min = float(cfg.get("regression_min_seconds", 0.05))
    new_ids: list[str] = []
    regressed: list[str] = []
    regressions: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for rank, cur in enumerate(current, start=1):
        hid = hotspot_id(cur["target"], cur["function"], cur.get("file"))
        seen_ids.add(hid)
        h = existing.get(hid)
        history: list[dict[str, Any]] = list(h.get("history", [])) if h else []
        prev_self = history[-1].get("self_seconds") if history else None
        if h is None or not history:
            new_ids.append(hid)
        if prev_self is not None and float(prev_self) > 0 and cur["self_seconds"] >= reg_min:
            prev_value = float(prev_self)
            cur_value = float(cur["self_seconds"])
            change = (cur_value - prev_value) / prev_value * 100.0
            if cur_value > prev_value and change >= reg_pct:
                regressed.append(hid)
                cur["regression_percent"] = round(change, 1)
                regressions.append(
                    {
                        "id": hid,
                        "target": cur.get("target"),
                        "function": cur.get("function"),
                        "file": cur.get("file"),
                        "line": cur.get("line"),
                        "status": (h or {}).get("status") or "open",
                        "previous_seconds": round(float(prev_self), 4),
                        "current_seconds": cur.get("self_seconds"),
                        "change_percent": round(change, 1),
                    }
                )
        history.append(
            {
                "run_id": run_id,
                "at": at,
                "commit": commit,
                "self_seconds": cur["self_seconds"],
                "percent": cur["percent"],
                "rank": rank,
                "calls": cur.get("calls"),
                "line": cur.get("line"),
                "file": cur.get("file"),
            }
        )
        history = history[-max_history:]
        if h is None:
            h = {
                "id": hid,
                "first_seen": at,
                "status": "open",
                "converted": None,
            }
        h.update(
            {
                "target": cur["target"],
                "function": cur["function"],
                "language": cur.get("language", "c"),
                "file": cur.get("file"),
                "line": cur.get("line"),
                "file_source": cur.get("file_source", "unresolved"),
                "self_seconds": cur["self_seconds"],
                "percent": cur["percent"],
                "calls": cur.get("calls"),
                "last_seen": at,
                "runs_seen": int(h.get("runs_seen", 0)) + 1,
                "last_run_id": run_id,
                "last_rank": rank,
                "history": history,
            }
        )
        existing[hid] = h

    # Keep prior order but put current hotspots first, ordered by rank, then other tracked ones.
    current_sorted = sorted((existing[i] for i in seen_ids), key=lambda x: x.get("last_rank") or 10**9)
    others = sorted(
        (h for hid, h in existing.items() if hid not in seen_ids),
        key=lambda x: x.get("last_seen") or "",
        reverse=True,
    )
    state["hotspots"] = current_sorted + others
    run_meta["new_hotspot_ids"] = new_ids
    run_meta["regressed_hotspot_ids"] = regressed
    run_meta["regressions"] = regressions
    run_meta["regression_gate"] = regression_gate_result(run_meta, cfg)
    state["last_run"] = run_meta
    state["updated_at"] = at
    state["schema_version"] = SCHEMA_VERSION


def md_code(value: Any) -> str:
    if value is None or value == "":
        return ""
    text = str(value).replace("\n", " ").replace("|", "\\|").replace("`", "'")
    return f"`{text}`"


def md_cell(value: Any) -> str:
    if value is None or value == "":
        return "-"
    return str(value).replace("\n", " ").replace("|", "\\|")


def trend_text(h: dict[str, Any]) -> str:
    hist = h.get("history") or []
    if len(hist) < 2:
        return "new"
    prev = hist[-2].get("self_seconds")
    cur = hist[-1].get("self_seconds")
    if prev is None or cur is None or float(prev) <= 0:
        return "n/a"
    change = (float(cur) - float(prev)) / float(prev) * 100.0
    if abs(change) < 0.05:
        return "0.0%"
    return f"{change:+.1f}%"


def location_text(file_name: Any, line: Any) -> str:
    if not file_name:
        return "unresolved"
    return md_code(f"{file_name}:{line}" if line else str(file_name))


def render_markdown(state: dict[str, Any]) -> str:
    last = state.get("last_run") or {}
    run_id = last.get("id")
    hotspots = state.get("hotspots", [])
    current = select_hotspots(state)
    current_ids = {h["id"] for h in current}
    others = [h for h in hotspots if h["id"] not in current_ids]
    lines: list[str] = ["# Slow-code hotspots", ""]
    if not last:
        lines += [
            "No benchmark run has been recorded yet.",
            "",
            "Run `python3 .agent/scripts/bench.py run` to profile configured targets.",
            "",
        ]
        return "\n".join(lines)

    status = last.get("status", "unknown")
    lines += [
        f"- Run: {md_code(run_id)} ({status}) at {last.get('at', '?')}",
        f"- Commit: {md_code(last.get('commit') or 'unknown')} on {md_code(last.get('branch') or 'unknown')}",
        f"- Total sampled self time: **{float(last.get('total_self_seconds') or 0.0):.2f} s** "
        f"across {len(last.get('targets') or [])} target(s)",
        f"- Tracked hotspots: **{len(hotspots)}** total, **{len(current)}** seen in this run",
        "",
    ]

    updated_by_id = {h["id"]: h for h in hotspots}
    new_ids = last.get("new_hotspot_ids") or []
    regressed_ids = last.get("regressed_hotspot_ids") or []

    if current:
        lines += [
            "## Slowest functions in this run",
            "",
            "| Rank | ID | Target | Function | Location | Self time (s) | Share | Calls | vs previous seen run | Status |",
            "| ---: | --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |",
        ]
        for h in current:
            calls = h.get("calls")
            lines.append(
                "| {rank} | {id} | {target} | {func} | {loc} | {sec:.3f} | {pct:.2f}% | {calls} | {trend} | {status} |".format(
                    rank=h.get("last_rank", ""),
                    id=md_code(h["id"]),
                    target=md_code(h.get("target", "")),
                    func=md_code(h.get("function", "")),
                    loc=location_text(h.get("file"), h.get("line")),
                    sec=float(h.get("self_seconds") or 0.0),
                    pct=float(h.get("percent") or 0.0),
                    calls=md_cell(calls),
                    trend=trend_text(h),
                    status=md_cell(h.get("status", "open")),
                )
            )
        lines.append("")
        if new_ids:
            lines.append("New hotspots: " + ", ".join(md_code(i) for i in new_ids))
            lines.append("")
        if regressed_ids:
            for hid in regressed_ids:
                h = updated_by_id.get(hid, {})
                hist = h.get("history") or []
                pct = "?"
                if len(hist) >= 2 and float(hist[-2].get("self_seconds") or 0) > 0:
                    pct = f"{(float(hist[-1]['self_seconds']) - float(hist[-2]['self_seconds'])) / float(hist[-2]['self_seconds']) * 100:+.1f}%"
                lines.append(
                    f"- Regression: {md_code(h.get('function', hid))} ({md_code(hid)}) is {pct} versus the previous seen run."
                )
            lines.append("")
    elif status == "no_targets":
        lines += [
            "## No benchmark targets yet",
            "",
            "Add targets under `targets` in `.agent/config.json`, or place standalone benchmark programs "
            "(files with `main()`) in `bench/`, `benchmarks/` or `perf/`.",
            "",
        ]
    else:
        lines += [
            "## No samples in this run",
            "",
            "The targets ran, but gprof recorded no positive function samples. Make the benchmark workload "
            "longer (aim for at least 0.5 seconds per run).",
            "",
        ]

    if others:
        lines += [
            "## Other tracked hotspots",
            "",
            "| ID | Target | Function | Location | Last seen | Last self (s) | Status |",
            "| --- | --- | --- | --- | --- | ---: | --- |",
        ]
        for h in others[:50]:
            lines.append(
                "| {id} | {target} | {func} | {loc} | {seen} | {sec:.3f} | {status} |".format(
                    id=md_code(h["id"]),
                    target=md_code(h.get("target", "")),
                    func=md_code(h.get("function", "")),
                    loc=location_text(h.get("file"), h.get("line")),
                    seen=md_cell(h.get("last_seen")),
                    sec=float(h.get("self_seconds") or 0.0),
                    status=md_cell(h.get("status", "open")),
                )
            )
        lines.append("")

    targets = last.get("targets") or []
    if targets:
        lines += [
            "## Targets",
            "",
            "| Target | Status | Language | Runs | Self time (s) | Hotspots | Notes |",
            "| --- | --- | --- | ---: | ---: | ---: | --- |",
        ]
        for t in targets:
            lines.append(
                "| {name} | {status} | {lang} | {runs} | {sec:.3f} | {count} | {msg} |".format(
                    name=md_code(t.get("name", "")),
                    status=md_cell(t.get("status", "")),
                    lang=md_cell(t.get("language", "")),
                    runs=md_cell(t.get("runs", "")),
                    sec=float(t.get("total_self_seconds") or 0.0),
                    count=md_cell(t.get("hotspot_count", "")),
                    msg=md_cell(t.get("message", "")),
                )
            )
        lines.append("")

    gate = last.get("regression_gate")
    if isinstance(gate, dict) and gate.get("enabled"):
        threshold = (
            f"{float(gate.get('threshold_percent', 20.0)):g}% increase, "
            f"minimum {float(gate.get('min_seconds', 0.05)):g} s"
        )
        lines += ["## Regression gate", ""]
        if gate.get("failed"):
            regs = gate.get("regressions") or []
            lines.append(
                f"**FAILED**: The regression gate is on. {len(regs)} tracked hotspot(s) "
                f"regressed beyond the configured threshold ({threshold})."
            )
            lines += [
                "",
                "| Hotspot | Target | Function | Location | Previous (s) | Current (s) | Change | Status |",
                "| --- | --- | --- | --- | ---: | ---: | ---: | --- |",
            ]
            for r in regs:
                lines.append(
                    "| {id} | {target} | {func} | {loc} | {prev:.3f} | {cur:.3f} | {change:+.1f}% | {status} |".format(
                        id=md_code(r.get("id", "")),
                        target=md_code(r.get("target", "")),
                        func=md_code(r.get("function", "")),
                        loc=location_text(r.get("file"), r.get("line")),
                        prev=float(r.get("previous_seconds") or 0.0),
                        cur=float(r.get("current_seconds") or 0.0),
                        change=float(r.get("change_percent") or 0.0),
                        status=md_cell(
                            (updated_by_id.get(r.get("id")) or {}).get("status", r.get("status", "open"))
                        ),
                    )
                )
            lines.append("")
        else:
            lines += [
                f"**PASSED**: The regression gate is on. No tracked hotspot regressed beyond the "
                f"configured threshold ({threshold}).",
                "",
            ]

    warnings = last.get("warnings") or []
    errors = last.get("errors") or []
    if warnings or errors:
        lines.append("## Notes")
        lines.append("")
        for w in warnings:
            lines.append(f"- Warning: {w}")
        for e in errors:
            lines.append(f"- Error: {e}")
        lines.append("")

    if current:
        top = current[0]
        lines += [
            "## Convert the slowest code to Rust",
            "",
            "A conversion only runs when you request it. Use a hotspot ID, rank, function name, or `top`:",
            "",
            "```bash",
            f"# GitHub: Actions -> Slow-code benchmark agent -> Run workflow -> convert = {top['id']}",
            "# Forgejo: Actions -> Slow-code benchmark agent -> Run workflow -> convert field",
            f"# Or ask Freebuff: \"Convert hotspot {top['id']} to Rust\"",
            "```",
            "",
        ]
    return "\n".join(lines).rstrip() + "\n"


def target_failure_result(
    target: dict[str, Any], message: str, root: Path
) -> dict[str, Any]:
    target_sources = [(root / s).resolve() for s in target.get("sources", [])]
    return {
        "name": target.get("name", "target"),
        "status": "failed",
        "language": target.get("language") or (
            EXT_LANG.get(target_sources[0].suffix.lower(), "c") if target_sources else "unknown"
        ),
        "sources": [normalize_rel(root, p) for p in target_sources],
        "auto": bool(target.get("auto", False)),
        "runs": int(target.get("runs", 1)),
        "hotspot_count": 0,
        "elapsed_seconds": 0.0,
        "total_self_seconds": 0.0,
        "duration_seconds": 0.0,
        "log": normalize_rel(root, root / ".agent" / "build" / target["safe_name"] / "run.log"),
        "message": message.replace("\n", " ")[:500],
        "error_detail": message,
    }


def cmd_run(args: argparse.Namespace) -> int:
    root = Path(args.repo_root).resolve()
    if not root.is_dir():
        raise BenchError(f"repo root does not exist: {root}")
    config_path = resolve_cli_path(root, args.config, ".agent/config.json")
    state_path = resolve_cli_path(root, args.state, ".agent/state/hotspots.json")
    markdown_path = resolve_cli_path(root, args.markdown, ".agent/state/HOTSPOTS.md")
    cfg = load_config(root, config_path)
    state = load_state(state_path)
    targets, notes = resolve_targets(root, cfg)

    commit, branch = git_meta(root)
    run_meta: dict[str, Any] = {
        "id": uuid.uuid4().hex[:12],
        "at": now_iso(),
        "commit": commit,
        "branch": branch,
        "status": "ok",
        "targets": [],
        "total_self_seconds": 0.0,
        "hotspot_count": 0,
        "new_hotspot_ids": [],
        "regressed_hotspot_ids": [],
        "warnings": list(notes),
        "errors": [],
    }

    if not targets:
        run_meta["status"] = "no_targets"
        update_state(state, [], run_meta, cfg)
        write_json(state_path, state)
        write_text(markdown_path, render_markdown(state))
        print(render_markdown(state), end="")
        return 0

    gprof = shutil.which("gprof")
    if not gprof:
        raise BenchError(
            "gprof was not found. Install binutils (Linux), Xcode command line tools (macOS), or add gprof to PATH."
        )

    current: list[dict[str, Any]] = []
    target_results: list[dict[str, Any]] = []
    errors: list[str] = []
    for target in targets:
        try:
            records, result, warns = profile_target(root, cfg, target, gprof)
            current.extend(records)
            target_results.append(result)
            run_meta["warnings"].extend(warns)
        except BenchError as exc:
            msg = str(exc)
            res = target_failure_result(target, msg, root)
            target_results.append(res)
            if target.get("auto"):
                run_meta["warnings"].append(
                    f"Auto-discovered target '{target['name']}' was skipped: {' '.join(msg.split())[:300]}"
                )
            else:
                errors.append(f"{target['name']}: {' '.join(msg.split())[:300]}")
                eprint(f"bench.py: target {target['name']} failed:\n{msg}")

    current.sort(key=lambda r: (-r["self_seconds"], r["target"], r["function"]))
    for rank, rec in enumerate(current, start=1):
        rec["rank"] = rank

    if errors:
        eprint(
            "bench.py: benchmark run failed; the existing tracking state and report were not changed. "
            + "; ".join(errors)
        )
        return 1
    run_meta["targets"] = target_results
    run_meta["total_self_seconds"] = round(sum(float(r.get("total_self_seconds") or 0.0) for r in target_results), 4)
    run_meta["hotspot_count"] = len(current)
    run_meta["configured_target_failures"] = sum(
        1 for r in target_results if r["status"] == "failed" and not r.get("auto")
    )

    update_state(state, current, run_meta, cfg)
    write_json(state_path, state)
    report = render_markdown(state)
    write_text(markdown_path, report)
    print(report, end="")
    return 0


def cmd_gate(args: argparse.Namespace) -> int:
    root = Path(args.repo_root).resolve()
    config_path = resolve_cli_path(root, args.config, ".agent/config.json")
    state_path = resolve_cli_path(root, args.state, ".agent/state/hotspots.json")
    markdown_path = resolve_cli_path(root, getattr(args, "markdown", None), ".agent/state/HOTSPOTS.md")
    cfg = load_config(root, config_path)
    state = load_state(state_path)
    if not state.get("last_run"):
        print("bench.py gate: no benchmark run is recorded; nothing to check.")
        return 0
    gate = refresh_regression_state(state, cfg)
    write_json(state_path, state)
    write_text(markdown_path, render_markdown(state))
    if not gate["enabled"]:
        print(
            "bench.py gate: regression gate is off (tracking-only mode). "
            "Set regression_gate to true in .agent/config.json to fail benchmark jobs on regressions."
        )
        return 0
    threshold = (
        f"{float(gate.get('threshold_percent', 20.0)):g}% increase, "
        f"minimum {float(gate.get('min_seconds', 0.05)):g} s"
    )
    regressions = gate.get("regressions") or []
    if not regressions:
        print(f"bench.py gate: passed. No tracked hotspot regressed beyond the threshold ({threshold}).")
        return 0
    eprint(
        f"bench.py gate: FAILED. {len(regressions)} tracked hotspot(s) regressed beyond the "
        f"configured threshold ({threshold})."
    )
    for r in regressions:
        loc = "unresolved"
        if r.get("file"):
            loc = f"{r['file']}:{r['line']}" if r.get("line") else str(r["file"])
        eprint(
            f"  - {r.get('function') or 'unknown'} ({r.get('id')}, target {r.get('target') or 'unknown'}, "
            f"status {r.get('status') or 'open'}) at {loc}: "
            f"{float(r.get('previous_seconds') or 0.0):.3f} s -> "
            f"{float(r.get('current_seconds') or 0.0):.3f} s "
            f"({float(r.get('change_percent') or 0.0):+.1f}%)"
        )
    eprint(
        "Fix the regression, or adjust regression_percent and regression_min_seconds in "
        f".agent/config.json. The report is in {normalize_rel(root, markdown_path)}."
    )
    return 1


def cmd_list(args: argparse.Namespace) -> int:
    root = Path(args.repo_root).resolve()
    state_path = resolve_cli_path(root, args.state, ".agent/state/hotspots.json")
    state = load_state(state_path)
    current = select_hotspots(state)
    if args.json:
        print(json.dumps({"last_run": state.get("last_run"), "hotspots": current}, indent=2))
        return 0
    if not state.get("last_run"):
        print("No benchmark run recorded yet.")
        return 0
    last = state["last_run"]
    print(
        f"Last run {last.get('id')} ({last.get('status')}) at {last.get('at')}; "
        f"{len(current)} hotspot(s) in latest run, {len(state.get('hotspots', []))} tracked."
    )
    if not current:
        return 0
    print(f"{'#':>3}  {'ID':<12}  {'Self(s)':>8}  {'Share':>7}  {'Target':<18}  Function  Location")
    for h in current:
        loc = f"{h.get('file')}:{h.get('line')}" if h.get("file") and h.get("line") else (h.get("file") or "unresolved")
        print(
            f"{h.get('last_rank', ''):>3}  {h['id']:<12}  {float(h.get('self_seconds') or 0):>8.3f}  "
            f"{float(h.get('percent') or 0):>6.2f}%  {str(h.get('target', '')):<18}  "
            f"{h.get('function', '')}  {loc}"
        )
    return 0


def public_hotspot(h: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": h.get("id"),
        "rank": h.get("last_rank"),
        "target": h.get("target"),
        "function": h.get("function"),
        "language": h.get("language"),
        "file": h.get("file"),
        "line": h.get("line"),
        "self_seconds": h.get("self_seconds"),
        "percent": h.get("percent"),
        "calls": h.get("calls"),
        "status": h.get("status"),
    }


def cmd_select(args: argparse.Namespace) -> int:
    root = Path(args.repo_root).resolve()
    state_path = resolve_cli_path(root, args.state, ".agent/state/hotspots.json")
    state = load_state(state_path)
    try:
        selected = resolve_request(state, args.request)
    except SelectError as exc:
        if args.allow_empty and "No hotspot in the latest run matches" in str(exc):
            selected = []
        else:
            eprint(f"bench.py: {exc}")
            return 2
    items = [public_hotspot(h) for h in selected]
    if args.json:
        print(json.dumps(items, indent=2))
    else:
        for h in items:
            loc = f"{h['file']}:{h['line']}" if h.get("line") else (h.get("file") or "unresolved")
            print(f"#{h['rank']} {h['id']} {h['target']} {h['function']} ({loc}) {h['self_seconds']}s")
    return 0


def cmd_mark(args: argparse.Namespace) -> int:
    root = Path(args.repo_root).resolve()
    state_path = resolve_cli_path(root, args.state, ".agent/state/hotspots.json")
    markdown_path = resolve_cli_path(root, args.markdown, ".agent/state/HOTSPOTS.md")
    state = load_state(state_path)
    by_id = {h.get("id"): h for h in state.get("hotspots", []) if isinstance(h, dict)}
    unknown = [hid for hid in args.id if hid not in by_id]
    if unknown:
        eprint("bench.py: unknown hotspot ID(s): " + ", ".join(unknown))
        return 2
    at = now_iso()
    for hid in args.id:
        h = by_id[hid]
        h["status"] = args.status
        if args.status == "converted":
            h["converted"] = {
                "at": at,
                "note": args.note or "",
                "pr": args.pr or None,
                "commit": args.commit or None,
            }
        else:
            h["converted"] = None
    changed_ids = set(args.id)
    last = state.get("last_run")
    if isinstance(last, dict):
        for r in last.get("regressions") or []:
            if isinstance(r, dict) and r.get("id") in changed_ids:
                r["status"] = args.status
        gate = last.get("regression_gate")
        if isinstance(gate, dict):
            for r in gate.get("regressions") or []:
                if isinstance(r, dict) and r.get("id") in changed_ids:
                    r["status"] = args.status
    state["updated_at"] = at
    write_json(state_path, state)
    write_text(markdown_path, render_markdown(state))
    print(f"Marked {len(args.id)} hotspot(s) as {args.status}: " + ", ".join(args.id))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Benchmark C/C++/Objective-C/Objective-C++ code and track the slowest functions for Rust conversion."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--repo-root", default=".", help="repository root (default: current directory)")
        p.add_argument("--state", default=None, help="registry path (default: .agent/state/hotspots.json)")
        p.add_argument("--config", default=None, help="config path (default: .agent/config.json)")
        p.add_argument("--markdown", default=None, help="Markdown report path (default: .agent/state/HOTSPOTS.md)")

    p_doctor = sub.add_parser("doctor", help="check compilers, gprof, config and targets, and build each target without running it")
    p_doctor.add_argument("--repo-root", default=".", help="repository root (default: current directory)")
    p_doctor.add_argument("--config", default=None, help="config path (default: .agent/config.json)")
    p_doctor.set_defaults(func=cmd_doctor)

    p_run = sub.add_parser("run", help="build, run and profile benchmark targets, then update the registry")
    add_common(p_run)
    p_run.set_defaults(func=cmd_run)

    p_gate = sub.add_parser(
        "gate",
        help="fail when the regression gate is enabled and a tracked hotspot regressed in the latest run",
    )
    p_gate.add_argument("--repo-root", default=".")
    p_gate.add_argument("--state", default=None)
    p_gate.add_argument("--config", default=None)
    p_gate.add_argument("--markdown", default=None, help="Markdown report path (default: .agent/state/HOTSPOTS.md)")
    p_gate.set_defaults(func=cmd_gate)

    p_list = sub.add_parser("list", help="list hotspots recorded in the latest run")
    p_list.add_argument("--repo-root", default=".")
    p_list.add_argument("--state", default=None)
    p_list.add_argument("--json", action="store_true")
    p_list.set_defaults(func=cmd_list)

    p_select = sub.add_parser("select", help="resolve a hotspot selector to registry entries")
    p_select.add_argument("--repo-root", default=".")
    p_select.add_argument("--state", default=None)
    p_select.add_argument("--request", required=True, help="top, top:N, ranks (1,3 or 1-3), ID, function, target:function, all")
    p_select.add_argument("--json", action="store_true")
    p_select.add_argument("--allow-empty", action="store_true", help="return [] when nothing matches instead of exit 2")
    p_select.set_defaults(func=cmd_select)

    p_mark = sub.add_parser("mark", help="change the status of tracked hotspots (for example after a conversion)")
    p_mark.add_argument("--repo-root", default=".")
    p_mark.add_argument("--state", default=None)
    p_mark.add_argument("--markdown", default=None)
    p_mark.add_argument("--id", action="append", required=True, help="hotspot ID; repeat for more than one")
    p_mark.add_argument("--status", choices=["open", "converted", "ignored"], required=True)
    p_mark.add_argument("--note", default="", help="short conversion note")
    p_mark.add_argument("--pr", default=None, help="pull request URL")
    p_mark.add_argument("--commit", default=None, help="conversion commit SHA")
    p_mark.set_defaults(func=cmd_mark)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except BenchError as exc:
        eprint(f"bench.py: {exc}")
        return 2
    except KeyboardInterrupt:
        eprint("bench.py: interrupted")
        return 130


if __name__ == "__main__":
    sys.exit(main())

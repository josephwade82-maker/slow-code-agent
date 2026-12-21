#!/usr/bin/env python3
"""Check relative links and anchors in the package README files.

The checker skips code blocks and inline code. External links (http, https,
mailto and other URI schemes) are not checked. Relative file links must point
to an existing file or directory. Markdown links with a fragment must point to
an existing heading or HTML anchor in the target file.
"""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
README_FILES = (
    ROOT / ".agent" / "README.md",
    ROOT / "demo" / "README.md",
)
SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
REFERENCE_RE = re.compile(r"^ {0,3}\[([^\]]+)\]:\s*(\S+)(?:\s+.*)?$")
HEADING_RE = re.compile(r"^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
HTML_ANCHOR_RE = re.compile(r"<a\s+[^>]*(?:name|id)=[\"']([^\"']+)[\"']", re.IGNORECASE)
FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
INLINE_CODE_RE = re.compile(r"(`+)(.+?)\1")


def slugify(heading):
    """Return the GitHub-style anchor for a heading."""
    text = heading.strip().lower()
    text = text.replace("`", "")
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[^\w\s-]", "", text, flags=re.UNICODE)
    text = re.sub(r"\s+", "-", text)
    return text


def heading_anchors(text):
    """Collect heading slugs and explicit HTML anchors from Markdown text."""
    anchors = set()
    counts = {}
    fence = None
    for line in text.splitlines():
        fence_match = FENCE_RE.match(line)
        if fence is not None:
            if fence_match and fence_match.group(1)[0] == fence[0] and len(fence_match.group(1)) >= len(fence):
                fence = None
            continue
        if fence_match:
            fence = fence_match.group(1)
            continue
        match = HEADING_RE.match(line)
        if match:
            slug = slugify(match.group(2))
            if slug in counts:
                counts[slug] += 1
                slug = f"{slug}-{counts[slug]}"
            else:
                counts[slug] = 0
            anchors.add(slug)
        for anchor in HTML_ANCHOR_RE.findall(line):
            anchors.add(anchor.lower())
    return anchors


def strip_inline_code(line):
    return INLINE_CODE_RE.sub(lambda match: " " * len(match.group(0)), line)


def link_targets(line):
    """Extract link destinations from one Markdown line."""
    targets = []
    reference = REFERENCE_RE.match(line)
    if reference:
        targets.append(reference.group(2))
    index = 0
    while True:
        start = line.find("](", index)
        if start == -1:
            break
        position = start + 2
        depth = 1
        while position < len(line) and depth:
            char = line[position]
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            position += 1
        if depth != 0:
            index = start + 2
            continue
        raw = line[start + 2 : position - 1].strip()
        if raw.startswith("<") and ">" in raw:
            destination = raw[1 : raw.index(">")]
        elif raw:
            destination = raw.split()[0]
        else:
            destination = ""
        targets.append(destination)
        index = position
    return targets


def check_readme(path):
    """Return a list of error strings for relative links in one README."""
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    errors = []
    anchor_cache = {}

    def anchors_for(target):
        if target not in anchor_cache:
            anchor_cache[target] = heading_anchors(target.read_text(encoding="utf-8"))
        return anchor_cache[target]

    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        fence_match = FENCE_RE.match(line)
        if fence is not None:
            if fence_match and fence_match.group(1)[0] == fence[0] and len(fence_match.group(1)) >= len(fence):
                fence = None
            continue
        if fence_match:
            fence = fence_match.group(1)
            continue
        for target in link_targets(strip_inline_code(line)):
            label = f"{path}:{number}:"
            if not target:
                errors.append(f"{label} empty link target")
                continue
            if target.startswith("//") or SCHEME_RE.match(target):
                continue
            if target.startswith("#"):
                file_part, fragment = "", target[1:]
            else:
                file_part, _, fragment = target.partition("#")
            file_part = unquote(file_part.split("?", 1)[0])
            fragment = unquote(fragment)
            if not file_part:
                target_path = path.resolve()
            else:
                target_path = (path.parent / file_part).resolve()
                if not target_path.exists():
                    errors.append(f"{label} missing link target: {target}")
                    continue
                if target_path.is_dir():
                    continue
            if fragment:
                if target_path == path.resolve() or target_path.suffix.lower() in (".md", ".markdown"):
                    if fragment.lower() not in anchors_for(target_path):
                        errors.append(f"{label} missing anchor: {target}")
                elif target_path.suffix.lower() in (".html", ".htm"):
                    anchors = {anchor.lower() for anchor in HTML_ANCHOR_RE.findall(target_path.read_text(encoding="utf-8"))}
                    if fragment.lower() not in anchors:
                        errors.append(f"{label} missing anchor: {target}")
    return errors


class ReadmeLinkTests(unittest.TestCase):
    def test_package_readmes_have_valid_relative_links_and_anchors(self):
        errors = []
        for readme in README_FILES:
            self.assertTrue(readme.is_file(), f"README file is missing: {readme}")
            errors.extend(check_readme(readme))
        self.assertEqual(errors, [], "\n".join(errors))

    def test_checker_reports_missing_links_and_anchors(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "guide.md").write_text(
                "# Guide\n\n## Good Section\n\n## Good Section\n",
                encoding="utf-8",
            )
            readme = root / "README.md"
            readme.write_text(
                "# Top\n\n## Same Section\n\n"
                "Good: [same](#same-section), [file](guide.md#good-section), "
                "[second](guide.md#good-section-1), [plain](guide.md), [web](https://example.com/missing).\n"
                "Ignore: `[code](#missing-code)` and ![image](missing.png).\n\n"
                "```\n[fenced](#missing-fenced)\n```\n\n"
                "Bad: [anchor](#missing-anchor) [file](missing.md) "
                "[file anchor](guide.md#missing-guide-anchor).\n",
                encoding="utf-8",
            )
            errors = check_readme(readme)
            joined = "\n".join(errors)
            self.assertEqual(len(errors), 4, joined)
            for expected in (
                "missing link target: missing.png",
                "missing anchor: #missing-anchor",
                "missing link target: missing.md",
                "missing anchor: guide.md#missing-guide-anchor",
            ):
                self.assertIn(expected, joined)
            for ignored in ("missing-code", "missing-fenced", "example.com"):
                self.assertNotIn(ignored, joined)


if __name__ == "__main__":
    unittest.main()

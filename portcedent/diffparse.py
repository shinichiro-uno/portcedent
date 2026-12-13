# SPDX-License-Identifier: Apache-2.0
"""Unified diff parsing (``git diff``, ``git format-patch`` and plain ``diff -u``).

Only the structure is kept: for every file a list of hunks, and for every
hunk its lines tagged ``" "`` (context), ``"-"`` (removed) or ``"+"`` (added)
together with the line numbers in the old file, the new file and the patch
file itself (the last one is what a permalink into a ``.patch`` file needs).
"""
from __future__ import annotations

import re

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@ ?(.*)$")


class Hunk(object):
    __slots__ = ("old_start", "old_len", "new_start", "new_len", "section", "lines",
                 "patch_line", "patch_end")

    def __init__(self, old_start, old_len, new_start, new_len, section="", patch_line=0):
        self.old_start = old_start
        self.old_len = old_len
        self.new_start = new_start
        self.new_len = new_len
        self.section = section
        self.lines = []            # [(tag, text)]
        self.patch_line = patch_line   # 1-based line of the "@@" header in the patch text
        self.patch_end = patch_line

    def numbered(self):
        """Yield ``(tag, text, old_lineno, new_lineno)``; a missing side is ``None``."""
        old, new = self.old_start, self.new_start
        for tag, text in self.lines:
            if tag == " ":
                yield tag, text, old, new
                old += 1
                new += 1
            elif tag == "-":
                yield tag, text, old, None
                old += 1
            else:
                yield tag, text, None, new
                new += 1

    def added(self):
        return sum(1 for tag, _ in self.lines if tag == "+")

    def removed(self):
        return sum(1 for tag, _ in self.lines if tag == "-")


class FileDiff(object):
    __slots__ = ("old_path", "new_path", "hunks", "is_new", "is_deleted", "patch_line")

    def __init__(self, old_path, new_path, patch_line=0):
        self.old_path = old_path
        self.new_path = new_path
        self.hunks = []
        self.is_new = old_path is None
        self.is_deleted = new_path is None
        self.patch_line = patch_line

    @property
    def path(self):
        return self.new_path or self.old_path or ""


def _clean_path(raw):
    """Path from a ``---``/``+++`` line: drop timestamps and the a/ b/ prefix."""
    raw = raw.strip()
    if "\t" in raw:
        raw = raw.split("\t", 1)[0].strip()
    else:
        # "path 2024-01-01 12:00:00.000000000 +0000"
        raw = re.sub(r"\s+\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}.*$", "", raw)
    if raw.startswith('"') and raw.endswith('"') and len(raw) >= 2:
        raw = raw[1:-1]
    if raw == "/dev/null":
        return None
    if raw.startswith(("a/", "b/")):
        raw = raw[2:]
    while raw.startswith("./"):
        raw = raw[2:]
    return raw


def parse_hunks(text, first_line=1):
    """Parse hunks from text that starts at (or before) a ``@@`` header.

    This is the format of the ``patch`` field of the GitHub compare API.
    Parsing stops at the first line that cannot belong to a hunk.  Returns
    ``(hunks, lines_consumed)``.
    """
    lines = text.split("\n") if isinstance(text, str) else text
    hunks = []
    i = 0
    n = len(lines)
    while i < n:
        m = _HUNK.match(lines[i])
        if not m:
            if hunks:
                break
            i += 1
            continue
        old_len = int(m.group(2)) if m.group(2) is not None else 1
        new_len = int(m.group(4)) if m.group(4) is not None else 1
        hunk = Hunk(int(m.group(1)), old_len, int(m.group(3)), new_len, m.group(5), first_line + i)
        i += 1
        old_left, new_left = old_len, new_len
        while i < n and (old_left > 0 or new_left > 0):
            line = lines[i]
            tag = line[:1]
            if tag == "\\":            # "\ No newline at end of file"
                i += 1
                continue
            if tag == " " or line == "":
                # an empty line inside a hunk is a context line whose single
                # space was stripped by an editor or a mail client
                hunk.lines.append((" ", line[1:].rstrip("\r")))
                old_left -= 1
                new_left -= 1
            elif tag == "-":
                hunk.lines.append(("-", line[1:].rstrip("\r")))
                old_left -= 1
            elif tag == "+":
                hunk.lines.append(("+", line[1:].rstrip("\r")))
                new_left -= 1
            else:
                break                  # malformed: stop this hunk here
            i += 1
        while i < n and lines[i][:1] == "\\":
            i += 1
        hunk.patch_end = first_line + i - 1
        hunks.append(hunk)
    return hunks, i


def parse_patch(text):
    """Parse a whole patch file into a list of :class:`FileDiff`."""
    lines = text.split("\n")
    out = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if line.startswith("--- ") and i + 1 < n and lines[i + 1].startswith("+++ "):
            old_path = _clean_path(line[4:])
            new_path = _clean_path(lines[i + 1][4:])
            fd = FileDiff(old_path, new_path, i + 1)
            i += 2
            if i < n and _HUNK.match(lines[i]):
                hunks, used = parse_hunks(lines[i:], first_line=i + 1)
                fd.hunks = hunks
                i += used
            if fd.hunks and (old_path or new_path):
                out.append(fd)
            continue
        i += 1
    return out

# SPDX-License-Identifier: Apache-2.0
"""The outputs kept in ``docs/`` and quoted in the README are what the tool prints today.

Every file listed in ``GENERATED`` is the unedited output of one command, run
from the repository root.  After a deliberate change of the output, rewrite
them with::

    PORTCEDENT_UPDATE_DOCS=1 python3 -m unittest tests.test_docs

The README quotes parts of these files.  A code block that follows a marker
``<!-- excerpt: docs/FILE -->`` must consist of lines of that file, in order
(a line holding only ``...`` stands for left-out lines), so a quoted number
cannot go stale without a failing test.
"""
import contextlib
import io
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from portcedent import cli                                                        # noqa: E402
from portcedent.index import Index                                                # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(ROOT, "docs")
UPDATE = bool(os.environ.get("PORTCEDENT_UPDATE_DOCS"))

SCAN = ["scan", "examples/tickerd"]
GENERATED = [
    ("example-scan.txt", SCAN + ["--color", "never", "--width", "100"]),
    ("example-report.html", SCAN + ["-f", "html"]),
    ("example.sarif", SCAN + ["-f", "sarif"]),
    ("example.json", SCAN + ["-f", "json"]),
    ("example-lookup.txt", ["lookup", "madvise", "epoll_wait", "--color", "never"]),
    ("index-stats.txt", ["stats"]),
    ("evaluation.txt", ["eval"]),
]

STAMP = re.compile(r"Generated \d{4}-\d\d-\d\d \d\d:\d\d by portcedent")
MARKER = re.compile(r"<!-- excerpt: (docs/[\w.-]+) -->\s*\n```[\w-]*\n(.*?)\n```", re.S)


def run(argv):
    """The standard output of ``portcedent <argv>``, run from the repository root."""
    raw = io.BytesIO()
    out = io.TextIOWrapper(raw, encoding="utf-8", newline="\n")
    here = os.getcwd()
    os.chdir(ROOT)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            cli.main(list(argv))
    finally:
        os.chdir(here)
    out.flush()
    return raw.getvalue().decode("utf-8")


def read(path):
    with io.open(path, encoding="utf-8", newline="") as fh:
        return fh.read()


def stable(text):
    """The text without the one thing that changes from run to run (the time in the HTML footer)."""
    return STAMP.sub("Generated (time) by portcedent", text.replace("\r\n", "\n"))


class GeneratedDocsTest(unittest.TestCase):
    maxDiff = 2000

    def test_files_are_current(self):
        for name, argv in GENERATED:
            with self.subTest(name=name):
                text = run(argv)
                path = os.path.join(DOCS, name)
                if UPDATE:
                    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
                        fh.write(text)
                self.assertTrue(os.path.exists(path), "docs/%s is missing" % name)
                old, new = stable(read(path)).split("\n"), stable(text).split("\n")
                if old != new:
                    first = next((i for i, (a, b) in enumerate(zip(old, new)) if a != b), min(len(old), len(new)))
                    self.fail("docs/%s is stale from line %d on (%d lines kept, %d printed now):\n- %s\n+ %s" % (
                        name, first + 1, len(old), len(new),
                        old[first][:200] if first < len(old) else "(end)",
                        new[first][:200] if first < len(new) else "(end)"))

    def test_no_machine_paths(self):
        for name, _argv in GENERATED:
            text = read(os.path.join(DOCS, name))
            for needle in ("/Users/", "/home/", "C:\\", "file://"):
                self.assertNotIn(needle, text, "docs/%s names a path of the machine it was made on" % name)

    def test_html_report_is_self_contained(self):
        html = read(os.path.join(DOCS, "example-report.html"))
        self.assertTrue(html.startswith("<!doctype html>"))
        for needle in ("<link ", "<img ", "<iframe", "src=", "@import", "url("):
            self.assertNotIn(needle, html)
        self.assertEqual(html.count("<script"), 1)
        for href in re.findall(r'href="([^"]*)"', html):
            self.assertTrue(href.startswith(("https://", "#")), href)


class ReadmeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readme = read(os.path.join(ROOT, "README.md")).replace("\r\n", "\n")

    def test_excerpts_are_verbatim(self):
        found = MARKER.findall(self.readme)
        self.assertGreaterEqual(len(found), 3, "the README should quote the kept outputs")
        for path, block in found:
            with self.subTest(path=path):
                lines = read(os.path.join(ROOT, *path.split("/"))).replace("\r\n", "\n").split("\n")
                at = 0
                for quoted in block.split("\n"):
                    if quoted.strip() == "...":
                        continue
                    try:
                        at = lines.index(quoted, at) + 1
                    except ValueError:
                        self.fail("not a line of %s (or out of order): %r" % (path, quoted))

    def test_report_text_is_only_quoted_in_checked_excerpts(self):
        unchecked = MARKER.sub("", self.readme)
        self.assertNotIn("[18 constructs", unchecked)
        self.assertNotIn("recall (strict)  share", unchecked)

    def test_the_number_of_tests_is_the_real_one(self):
        here = os.path.dirname(os.path.abspath(__file__))
        count = 0
        for name in sorted(os.listdir(here)):
            if name.startswith("test_") and name.endswith(".py"):
                count += len(re.findall(r"^    def test_\w+", read(os.path.join(here, name)), re.M))
        self.assertIn("%d tests" % count, self.readme)

    def test_headline_numbers_are_the_measured_ones(self):
        ev = Index.load().data["data"]["evaluation"]
        for text in ("%.1f%%" % (100 * ev["recall_any"]), "%.1f%%" % (100 * ev["flag_rate"]),
                     "%.1f%%" % (100 * ev["recall_strict"]), "%.1fx" % ev["lift"]):
            self.assertIn(text, self.readme)

    def test_files_named_in_the_readme_exist(self):
        for path in set(re.findall(r"`((?:portcedent|docs|tests|examples|\.github)/[\w./-]+)`", self.readme)):
            if "*" in path:
                continue
            self.assertTrue(os.path.exists(os.path.join(ROOT, *path.rstrip("/").split("/"))), path)

    def test_no_claim_of_an_official_product(self):
        self.assertIn("not a QNX or BlackBerry product", self.readme)
        self.assertIn("Nothing was compiled or run on QNX", self.readme)


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
"""Checks of the data files that ship with the tool (``portcedent/data``).

They are what a user gets, so they are tested as they are: the index holds
metadata and links only, every link is pinned to a commit of a repository in
github.com/qnx-ports, and the evaluation numbers stored in the index are the
ones that the shipped evaluation data reproduces.
"""
import json
import re
import unittest

from portcedent import cli, evaluate, index as index_mod, libref
from portcedent.evidence import CHANGE_KINDS

HEX40 = re.compile(r"^[0-9a-f]{40}$")
PAGE = re.compile(r"^[a-z0-9_]/[A-Za-z0-9_.+-]+$")
ENTRY_KEYS = set("sncukpaqr")
REF_KINDS = set(CHANGE_KINDS) | {"qnx_side"}


def strings(value):
    """Every string in a JSON value, keys included."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield k
            for s in strings(v):
                yield s
    elif isinstance(value, list):
        for v in value:
            for s in strings(v):
                yield s


class ShippedIndexTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = index_mod.Index.load()
        with open(index_mod.DEFAULT_INDEX, encoding="utf-8") as fh:
            cls.raw = json.load(fh)

    def test_header(self):
        self.assertEqual(self.raw["format"], index_mod.INDEX_FORMAT)
        self.assertEqual(self.raw["target"], "QNX 8.0")
        self.assertIn("Not an official QNX or BlackBerry product", self.raw["note"])
        data = self.raw["data"]
        self.assertTrue(HEX40.match(data["build_files"]["sha"]))
        self.assertEqual(data["build_files"]["repo"], "qnx-ports/build-files")
        self.assertEqual(data["projects"], len(self.raw["projects"]))
        self.assertGreater(len(self.raw["constructs"]), 1000)

    def test_sources_are_public_qnx_ports_repositories_pinned_to_a_commit(self):
        self.assertGreater(len(self.raw["sources"]), 100)
        for src in self.raw["sources"]:
            self.assertIn(src["type"], ("patch", "fork"))
            self.assertTrue(src["repo"].startswith("qnx-ports/"), src)
            pin = src["sha"] if src["type"] == "patch" else src["head"]
            self.assertTrue(HEX40.match(pin), src)
            self.assertTrue(src["project"])

    def test_entries(self):
        nsources = len(self.raw["sources"])
        projects = set(self.raw["projects"])
        for key, entry in self.raw["constructs"].items():
            kind = key.split(":", 1)[0]
            self.assertIn(kind, ("id", "inc", "cond", "lib", "flag", "def", "path"), key)
            self.assertLessEqual(set(entry), ENTRY_KEYS, key)
            self.assertGreaterEqual(entry["n"], entry["s"], key)
            self.assertTrue(0.0 <= entry["c"] <= 1.0, key)
            self.assertLessEqual(set(entry.get("p", ())), projects, key)
            for ref in entry.get("r", []) + entry.get("q", []):
                self.assertEqual(len(ref), 5, key)
                self.assertTrue(0 <= ref[0] < nsources, key)
                self.assertTrue(isinstance(ref[2], int) and isinstance(ref[3], int) and 1 <= ref[2] <= ref[3], key)
                self.assertIn(ref[4], REF_KINDS, key)

    def test_every_precedent_link_is_a_permalink(self):
        checked = 0
        for entry in self.raw["constructs"].values():
            for ref in entry.get("r", []) + entry.get("q", []):
                url = self.index.permalink(ref)
                self.assertTrue(re.match(r"^https://github\.com/qnx-ports/[A-Za-z0-9_.-]+/blob/[0-9a-f]{40}/"
                                         r"[^#?\s]+#L\d+(-L\d+)?$", url), url)
                checked += 1
        self.assertGreater(checked, 1000)

    def test_no_source_text(self):
        # names, paths and numbers only: nothing that looks like a line of code
        longest = 0
        for text in strings(self.raw):
            longest = max(longest, len(text))
            self.assertNotIn("\n", text)
            self.assertNotIn(";", text)
            self.assertNotIn("#include", text)
        self.assertLess(longest, 200)
        self.assertFalse(any(key.startswith("bw:") for key in self.raw["constructs"]))

    def test_known_precedents(self):
        # facts of the shipped index that the README quotes
        linux = self.index.get("cond:__linux__")
        self.assertGreaterEqual(linux["s"], 3)
        self.assertGreaterEqual(linux["c"], 0.5)
        self.assertIsNotNone(self.index.lookup("id:SA_RESTART", index_mod.DEFAULT_MIN_PORTS,
                                               index_mod.DEFAULT_MIN_CONFIDENCE))
        self.assertIsNone(self.index.get("id:printf"))


class ShippedNameListsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ref = libref.Reference.load()
        with open(libref.QNX_FILE, encoding="utf-8") as fh:
            cls.qnx = json.load(fh)
        with open(libref.LINUX_FILE, encoding="utf-8") as fh:
            cls.linux = json.load(fh)

    def test_qnx_list(self):
        self.assertTrue(self.ref.available())
        self.assertIn("/8.0/", self.qnx["base"])
        self.assertGreater(len(self.qnx["names"]), 1500)
        for name, page in self.qnx["names"].items():
            self.assertTrue(PAGE.match(page), (name, page))
        for name, url in self.qnx["elsewhere"].items():
            self.assertTrue(url == "" or url.startswith("https://"), (name, url))
        self.assertEqual(self.ref.qnx_doc("printf"),
                         ("https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/p/printf.html",
                          "libref"))

    def test_linux_list(self):
        self.assertTrue(HEX40.match(self.linux["commit"]))
        self.assertGreater(len(self.linux["functions"]), 1500)
        for name, section in self.linux["functions"].items():
            self.assertIn(section, ("2", "3"), name)
        for header, functions in self.linux["headers"].items():
            self.assertTrue(header.endswith(".h"), header)
            self.assertTrue(functions, header)

    def test_gap(self):
        gap = self.ref.gap_names()
        self.assertIn("epoll_wait", gap)
        self.assertNotIn("printf", gap)
        self.assertNotIn("pthread_create", gap)
        self.assertTrue(self.ref.gap_header("sys/epoll.h"))
        self.assertFalse(self.ref.gap_header("stdio.h"))

    def test_lists_hold_names_only(self):
        for doc in (self.qnx, self.linux):
            for text in strings(doc):
                self.assertNotIn("\n", text)
                self.assertLess(len(text), 200)


class ShippedEvaluationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = evaluate.load_eval_data()
        cls.result = evaluate.evaluate(cls.data, libref.Reference.load())
        with open(index_mod.DEFAULT_INDEX, encoding="utf-8") as fh:
            cls.index = json.load(fh)

    def test_index_and_evaluation_data_come_from_the_same_run(self):
        self.assertEqual(self.data["generated"], self.index["generated"])
        self.assertEqual(self.data["build_files"], self.index["data"]["build_files"])
        self.assertEqual(sorted(self.data["projects"]), sorted(self.index["projects"]))

    def test_numbers_in_the_index_are_the_ones_the_data_reproduces(self):
        self.assertEqual(self.index["data"]["evaluation"], cli.summarise_evaluation(self.result))

    def test_evaluation_is_consistent(self):
        tiers = self.result["tiers"]
        all_tiers = tiers["A+B+C"]
        self.assertGreater(all_tiers["changed_lines"], 10000)
        self.assertLessEqual(all_tiers["flagged_changed_strict"], all_tiers["flagged_changed_any"])
        for small, large in (("A", "A+B"), ("A+B", "A+B+C")):
            self.assertLessEqual(tiers[small]["flagged_changed_any"], tiers[large]["flagged_changed_any"])
            self.assertLessEqual(tiers[small]["flagged_quiet"], tiers[large]["flagged_quiet"])
        by_kind = all_tiers["by_category"]
        self.assertEqual(sum(c["changed_lines"] for c in by_kind.values()), all_tiers["changed_lines"])
        self.assertEqual(sum(c["quiet_lines"] for c in by_kind.values()), all_tiers["quiet_lines"])

    def test_evaluation_data_holds_no_source_text(self):
        for text in strings(self.data):
            self.assertNotIn("\n", text)
            self.assertNotIn(";", text)
            self.assertLess(len(text), 200)


if __name__ == "__main__":
    unittest.main()

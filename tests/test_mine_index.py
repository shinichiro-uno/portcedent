# SPDX-License-Identifier: Apache-2.0
"""From a download to the index: project names, counting, thresholds, links."""
import json
import os
import shutil
import tempfile
import unittest

from portcedent import fetch, index, mine
from tests import fixtures


class NamingTest(unittest.TestCase):
    def test_canonical_project_names(self):
        self.assertEqual(mine.canon("QNX-Foo_Bar-src"), "foo-bar")
        self.assertEqual(mine.canon("opencv-qnx"), "opencv")

    def test_project_of_a_patch_file(self):
        self.assertEqual(mine.patch_project("ports/boost/asio_1.82.0_qnx.patch")[0], "asio")
        self.assertEqual(mine.patch_project("ports/foo/patches/0001-fix.patch")[0], "fix")
        self.assertEqual(mine.patch_project("conan/recipes/zlib/all/patches/x.patch")[0], "zlib")
        # a patch for a library vendored into a port counts for the library
        self.assertEqual(
            mine.patch_project("ports/webrtc/patches/third_party_boringssl_src/0001-x.patch")[0], "boringssl")

    def test_project_of_a_vendored_file(self):
        self.assertEqual(mine.file_project("webrtc", "third_party/libevent/signal.c"), "libevent")
        self.assertEqual(mine.file_project("webrtc", "src/a.c"), "webrtc")

    def test_file_kinds(self):
        kinds = dict((name, fetch.file_kind(name)) for name in (
            "a/b/c.cpp", "a.H", "config.h.in", "CMakeLists.txt", "x/Makefile", "meson.build",
            "BUILD.gn", "a.py", "docs/x.md"))
        self.assertEqual(kinds, {
            "a/b/c.cpp": "c", "a.H": "c", "config.h.in": "c", "CMakeLists.txt": "build",
            "x/Makefile": "build", "meson.build": "build", "BUILD.gn": "build", "a.py": None,
            "docs/x.md": None})


class CountingTest(unittest.TestCase):
    def test_key_stats(self):
        per_project = {"a": [1, 0, 0], "b": [1, 0, 1], "c": [0, 2, 0], "d": [0, 0, 0]}
        # a: always changed, b: changed in half of the places, c: only used on the QNX side
        self.assertEqual(index.key_stats(per_project), (2, 3, 0.5))
        self.assertEqual(index.key_stats({"a": [1, 0, 0], "b": [1, 0, 1]}, exclude="a"), (1, 1, 0.5))
        self.assertEqual(index.key_stats({}), (0, 0, 0.0))

    def test_tiers(self):
        cases = [
            (("id", 3, 3, 1.0, False), "A"),
            (("id", 2, 2, 1.0, False), None),       # too few ports
            (("id", 3, 6, 0.4, False), None),       # ports mostly left it alone
            (("call", 3, 3, 1.0, False), None),     # reported through its identifier
            (("call", 1, 1, 1.0, True), "B"),
            (("call", 1, 3, 0.3, True), None),      # more ports kept it than changed it
            (("call", 0, 0, 0.0, True), "C"),
            (("call", 0, 1, 0.0, True), "C"),
            (("call", 0, 2, 0.0, True), None),      # two ports use it unchanged
            (("inc", 0, 0, 0.0, True), "C"),
            (("bw", 9, 9, 1.0, False), None),       # build words are never reported
            (("id", 0, 0, 0.0, False), None),
        ]
        for args, tier in cases:
            self.assertEqual(index.tier_of(*(args + (3, 0.5))), tier, args)

    def test_a_removed_platform_test_is_not_a_precedent(self):
        self.assertFalse(index.counts_as_change("cond:__linux__", "cond_removed"))
        self.assertTrue(index.counts_as_change("cond:__linux__", "cond_extended"))
        self.assertTrue(index.counts_as_change("id:x", "removed"))

    def test_vendored_copies_count_once(self):
        big = {"chg": {"id:aaa": "removed", "id:bbb": "removed"}, "qnx": ["id:ccc"], "ctx": ["id:ddd"]}
        small = {"chg": {"id:eee": "removed"}, "qnx": [], "ctx": []}
        store = {"files": [
            {"s": 0, "p": "zeta", "f": "vendor/ggml/ggml.c", "k": "c", "new": False, "h": [big, small]},
            {"s": 1, "p": "alpha", "f": "third_party/ggml.c", "k": "c", "new": False, "h": [big, small]},
            {"s": 2, "p": "alpha", "f": "third_party/ggml.c", "k": "c", "new": False, "h": [big, small]},
        ]}
        got = [(project, hunk is big) for project, _file, hunk in index.unique_hunks(store)]
        # the large hunk is one change, owned by the alphabetically first project;
        # the small one is too generic to call a copy, but still counts once per project
        self.assertEqual(sorted(got), [("alpha", False), ("alpha", True), ("zeta", False)])


class MinedIndexTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="portcedent-test-")
        cls.store, cls.ref, cls.index, _tree = fixtures.build_world(cls.tmp)
        cls.agg = index.Aggregate(cls.store)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_mining_stats(self):
        stats = self.store["stats"]
        self.assertEqual(stats["patch_files"], 4)
        self.assertEqual(stats["patch_file_diffs"], 5)
        self.assertEqual(stats["file_diffs_other_kind"], 1)      # docs/notes.txt
        self.assertEqual(stats["comparisons"], 1)
        self.assertEqual(stats["hunks_used"], 9)
        self.assertEqual(stats["projects"], 5)

    def test_sources_are_pinned_to_commits(self):
        types = [src["type"] for src in self.store["sources"]]
        self.assertEqual(types, ["patch"] * 4 + ["fork"])
        self.assertEqual(self.store["sources"][0]["sha"], fixtures.SHA)
        self.assertEqual(self.store["sources"][4]["head"], fixtures.FORK_HEAD)
        self.assertEqual(self.store["sources"][4]["license"], "MIT")

    def test_support_and_confidence(self):
        self.assertEqual(self.agg.projects(), ["alpha", "beta", "delta", "epsilon", "gamma"])
        # four ports guard frob_socket, one (epsilon) keeps using it on QNX
        self.assertEqual(self.agg.stats("id:frob_socket"), (4, 5, 0.8))
        self.assertEqual(self.agg.stats("inc:sys/epoll.h"), (3, 3, 1.0))
        self.assertEqual(self.agg.stats("id:quiet_socket"), (0, 4, 0.0))
        # leave-one-out: without alpha only three ports are left
        self.assertEqual(self.agg.stats("id:frob_socket", exclude="alpha"), (3, 4, 0.75))

    def test_index_entries(self):
        self.assertEqual(sorted(self.index.constructs), [
            "cond:__linux__", "id:FROB_FAST", "id:frob_socket", "inc:sys/epoll.h", "lib:pthread", "lib:rt"])
        entry = self.index.get("id:frob_socket")
        self.assertEqual((entry["s"], entry["n"], entry["c"]), (4, 5, 0.8))
        self.assertEqual(entry["p"], ["alpha", "beta", "delta", "gamma"])
        self.assertEqual(entry["k"], {"guarded_out": 4})
        self.assertEqual(entry["a"], [["id:quiet_socket", 4]])
        self.assertEqual(entry["u"], 1)
        self.assertEqual(entry["q"], [[3, "lib/eps.c", 7, 8, "qnx_side"]])

    def test_thresholds(self):
        self.assertIsNotNone(self.index.lookup("id:frob_socket"))
        self.assertIsNone(self.index.lookup("lib:rt"))                  # one port only
        self.assertIsNotNone(self.index.lookup("lib:rt", min_ports=1))
        self.assertIsNone(self.index.lookup("id:frob_socket", min_confidence=0.9))

    def test_permalinks(self):
        entry = self.index.get("inc:sys/epoll.h")
        self.assertEqual(self.index.permalink(entry["r"][0]),
                         "https://github.com/qnx-ports/build-files/blob/%s/ports/alpha/alpha.patch#L14-L18"
                         % fixtures.SHA)
        fork_ref = self.index.get("id:frob_socket")["r"][0]
        self.assertEqual(self.index.permalink(fork_ref),
                         "https://github.com/qnx-ports/delta/blob/%s/src/wait.c#L12-L16" % fixtures.FORK_HEAD)
        self.assertEqual(self.index.describe_source(fork_ref), "qnx-ports/delta@" + fixtures.FORK_HEAD[:10])

    def test_links_are_percent_encoded(self):
        patch = {"type": "patch", "repo": "qnx-ports/build-files", "sha": "a" * 40, "path": "ports/x y/a#b.patch"}
        self.assertTrue(index.source_link(patch, "src/a.c", 3, 9).endswith("/ports/x%20y/a%23b.patch#L3-L9"))
        fork = {"type": "fork", "repo": "qnx-ports/foo", "head": "b" * 40}
        self.assertTrue(index.source_link(fork, "dir with space/a+b.c", 7, 7).endswith(
            "/dir%20with%20space/a+b.c#L7"))

    def test_projects_block(self):
        self.assertEqual(self.index.projects["delta"],
                         {"hunks": 2, "sources": 1, "license": ["MIT"], "upstream": ["example/delta"]})
        self.assertEqual(self.index.data["data"]["projects"], 5)

    def test_index_holds_no_source_text(self):
        with open(os.path.join(self.tmp, "index.json"), "r", encoding="utf-8") as fh:
            text = fh.read()
        for fragment in ("return frob_socket", "#include", "quiet_socket(fd)", "target_link_libraries",
                         "int alpha_start"):
            self.assertNotIn(fragment, text)
        # build words are used while mining but are not part of the index
        self.assertFalse([key for key in json.loads(text)["constructs"] if key.startswith("bw:")])

    def test_unknown_format_is_refused(self):
        with self.assertRaises(ValueError):
            index.Index({"format": 99, "constructs": {}, "sources": []})

    def test_store_round_trip(self):
        mine.save_store(self.store, os.path.join(self.tmp, "cache"))
        self.assertEqual(mine.load_store(os.path.join(self.tmp, "cache"))["stats"], self.store["stats"])


if __name__ == "__main__":
    unittest.main()

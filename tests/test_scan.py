# SPDX-License-Identifier: Apache-2.0
"""Scanning a source tree against the index."""
import os
import shutil
import tempfile
import unittest

from portcedent import index, scan
from tests import fixtures


def tiny_index(constructs):
    return index.Index({"format": index.INDEX_FORMAT, "constructs": constructs, "sources": [], "projects": {}})


class ScanTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="portcedent-test-")
        _store, cls.ref, cls.index, cls.tree = fixtures.build_world(cls.tmp)
        cls.result = scan.Scanner(cls.index, cls.ref).scan([cls.tree])
        cls.by_key = dict((c.key, c) for c in cls.result.constructs)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def scan(self, paths=None, **options):
        return scan.Scanner(self.index, self.ref, scan.Options(**options)).scan(paths or [self.tree])

    def write(self, name, files):
        return fixtures.write_tree(os.path.join(self.tmp, name), files)

    # -- what is found ---------------------------------------------------------
    def test_summary(self):
        s = self.result.summary()
        self.assertEqual((s["files_scanned"], s["c_files"], s["build_files"]), (5, 4, 1))
        self.assertEqual((s["findings"], s["constructs"], s["warnings"], s["notes"]), (7, 6, 4, 3))
        self.assertEqual(s["constructs_by_tier"], {"A": 3, "B": 0, "C": 3})
        self.assertEqual(s["files_with_findings"], 2)

    def test_tiers(self):
        self.assertEqual(dict((key, c.tier) for key, c in self.by_key.items()), {
            "id:frob_socket": "A", "id:FROB_FAST": "A", "inc:sys/epoll.h": "A",
            "call:epoll_create1": "C", "call:timerfd_create": "C", "inc:sys/timerfd.h": "C"})

    def test_ranking_puts_the_strongest_precedent_first(self):
        self.assertEqual([c.key for c in self.result.constructs][:3],
                         ["id:frob_socket", "id:FROB_FAST", "inc:sys/epoll.h"])

    def test_places(self):
        con = self.by_key["id:frob_socket"]
        self.assertEqual([occ[:3] for occ in con.occurrences],
                         [("build/generated.c", 1, 30), ("src/main.c", 13, 5)])
        self.assertEqual(con.occurrences[1][3], "frob_socket(fd, FROB_FAST);")
        self.assertEqual(self.by_key["id:FROB_FAST"].occurrences[0][:3], ("src/main.c", 13, 21))

    def test_what_the_ports_did(self):
        con = self.by_key["id:frob_socket"]
        self.assertEqual((con.ports, con.seen, con.kept, con.confidence), (4, 5, 1, 0.8))
        self.assertEqual(con.changes, [("guarded_out", 4)])
        self.assertEqual(con.alternatives, [("quiet_socket", 4)])
        self.assertEqual(len(con.precedents), 4)
        for precedent in con.precedents:
            self.assertTrue(precedent["url"].startswith("https://github.com/qnx-ports/"), precedent)
        self.assertIn("4 independent QNX ports changed code that uses frob_socket", con.describe())

    def test_reference_gap_wording_is_careful(self):
        con = self.by_key["call:epoll_create1"]
        self.assertTrue(con.gap)
        self.assertEqual(con.level, "note")
        self.assertIn("has no entry in the QNX 8.0 C Library Reference index", con.describe())
        self.assertIn(scan.GAP_CAVEAT, con.describe())
        self.assertEqual(con.linux_man, "https://man7.org/linux/man-pages/man2/epoll_create1.2.html")
        header = self.by_key["inc:sys/timerfd.h"]
        self.assertEqual(header.gap_functions, ["timerfd_create"])

    # -- what is not found -------------------------------------------------------
    def test_comments_strings_and_other_files_do_not_count(self):
        places = [(occ[0], occ[1]) for c in self.result.constructs for occ in c.occurrences]
        self.assertNotIn(("src/main.c", 1), places)     # comment
        self.assertNotIn(("src/main.c", 7), places)     # string literal
        self.assertNotIn("README.txt", [f["path"] for f in self.result.files])

    def test_code_already_guarded_for_qnx_is_not_reported(self):
        self.assertNotIn("src/ported.c", [occ[0] for c in self.result.constructs for occ in c.occurrences])
        self.assertEqual(self.result.handled["excluded_for_qnx"], 2)

    def test_a_qnx_aware_if_chain_is_not_reported(self):
        idx = tiny_index({"cond:__linux__": {"s": 5, "n": 5, "c": 1.0, "k": {"cond_extended": 5},
                                             "p": ["a", "b", "c", "d", "e"], "r": []}})
        tree = self.write("chains", {
            "aware.c": "#if defined(__linux__)\nint a;\n#elif defined(__QNX__)\nint b;\n#endif\n",
            "unaware.c": "#if defined(__linux__)\nint a;\n#else\nint b;\n#endif\n"})
        result = scan.Scanner(idx, self.ref).scan([tree])
        (con,) = result.constructs
        self.assertEqual([occ[:2] for occ in con.occurrences], [("unaware.c", 1)])
        self.assertEqual(result.handled["qnx_aware_tests"], 1)

    def test_names_the_tree_defines_itself_are_not_reported(self):
        tree = self.write("own", {"own.c": "int frob_socket(int fd, int mode)\n{\n    return fd + mode;\n}\n"
                                           "int use(void) { return frob_socket(1, 2); }\n"})
        result = self.scan([tree])
        self.assertEqual([c.key for c in result.constructs], [])
        self.assertEqual(result.handled["defined_in_tree"], 2)

    def test_a_header_of_the_tree_is_not_a_system_header(self):
        tree = self.write("compat", {"compat/sys/epoll.h": "#pragma once\n",
                                     "a.c": "#include <sys/epoll.h>\n"})
        self.assertEqual([c.key for c in self.scan([tree]).constructs], [])

    # -- options -----------------------------------------------------------------
    def test_exclude(self):
        result = self.scan(exclude=["build"])
        self.assertNotIn("build/generated.c", [f["path"] for f in result.files])
        (con,) = [c for c in result.constructs if c.key == "id:frob_socket"]
        self.assertEqual([occ[0] for occ in con.occurrences], ["src/main.c"])
        self.assertEqual(len(self.scan(exclude=["*.c"]).files), 2)      # the header and the build file

    def test_higher_port_threshold(self):
        result = self.scan(min_ports=5)
        tiers = dict((c.key, c.tier) for c in result.constructs)
        # nothing has five ports; what the name lists flag is still shown, as a gap
        self.assertEqual(tiers, {
            "call:frob_socket": "B", "inc:sys/epoll.h": "B", "call:epoll_create1": "C",
            "call:timerfd_create": "C", "inc:sys/timerfd.h": "C", "id:FROB_FAST": None})
        self.assertEqual(result.summary()["below_thresholds"], {"constructs": 1, "findings": 1})
        self.assertEqual(result.summary()["warnings"], 0)

    def test_confidence_threshold(self):
        tiers = dict((c.key, c.tier) for c in self.scan(min_confidence=0.9).constructs)
        self.assertEqual(tiers["inc:sys/epoll.h"], "A")         # 100 %
        self.assertNotIn("id:frob_socket", tiers)               # 80 %: now reported as a gap function
        self.assertEqual(tiers["call:frob_socket"], "B")

    def test_no_reference_gap(self):
        result = self.scan(reference_gap=False)
        self.assertEqual(sorted(c.key for c in result.constructs),
                         ["id:FROB_FAST", "id:frob_socket", "inc:sys/epoll.h"])

    def test_without_name_lists_only_precedents_are_reported(self):
        result = scan.Scanner(self.index, None).scan([self.tree])
        self.assertEqual(sorted(c.tier for c in result.constructs), ["A", "A", "A"])

    # -- inputs ------------------------------------------------------------------
    def test_single_file(self):
        result = self.scan([os.path.join(self.tree, "src", "main.c")])
        self.assertEqual([f["path"] for f in result.files], ["main.c"])
        self.assertEqual(result.summary()["findings"], 6)

    def test_binary_files_are_skipped(self):
        tree = os.path.join(self.tmp, "bin")
        os.makedirs(tree)
        with open(os.path.join(tree, "blob.c"), "wb") as fh:
            fh.write(b"frob_socket(1, 2);\0\0\0")
        result = self.scan([tree])
        self.assertEqual(result.skipped, [{"path": "blob.c", "reason": "binary"}])
        self.assertEqual(result.constructs, [])

    def test_latin1_bytes_do_not_stop_the_scan(self):
        tree = os.path.join(self.tmp, "latin1")
        os.makedirs(tree)
        with open(os.path.join(tree, "a.c"), "wb") as fh:
            fh.write(b"/* caf\xe9 */\nint f(int fd) { return frob_socket(fd, 1); }\n")
        (con,) = self.scan([tree]).constructs
        self.assertEqual(con.occurrences[0][:2], ("a.c", 2))

    def test_hidden_and_dependency_directories_are_skipped(self):
        tree = self.write("skips", {".git/hooks/x.c": "frob_socket(1, 2);\n",
                                    "node_modules/m/x.c": "frob_socket(1, 2);\n",
                                    "src/x.c": "int f(void) { return frob_socket(1, 2); }\n"})
        self.assertEqual([f["path"] for f in self.scan([tree]).files], ["src/x.c"])

    def test_reports_show_the_root_as_typed(self):
        typed = os.path.join(self.tree, "src", os.pardir, "src")
        self.assertEqual(scan.shown_root([typed]), os.path.join(self.tree, "src").replace(os.sep, "/"))
        self.assertEqual(self.result.root, os.path.abspath(self.tree))
        try:
            relative = os.path.relpath(self.tree)
        except ValueError:      # another drive on Windows
            self.skipTest("the temporary directory is on another drive")
        # reports print the relative path that was given, not the absolute one
        self.assertEqual(self.scan([relative]).shown_root, relative.replace(os.sep, "/"))

    def test_declared_name(self):
        from portcedent import clex

        def name(text):
            return scan.declared_name(text, clex.lex_lines([text])[0])
        self.assertEqual(name("static int error(const char *fmt, ...)"), "error")
        self.assertEqual(name("int *make(void) {"), "make")
        self.assertIsNone(name("    return error(1);"))
        self.assertIsNone(name("    x = make();"))
        self.assertIsNone(name("    error(1);"))
        self.assertIsNone(name("#define error(x) 1"))


class LookupTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="portcedent-test-")
        _store, cls.ref, cls.index, _tree = fixtures.build_world(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def look(self, name):
        return [(c.key, c.tier) for c in scan.lookup(self.index, self.ref, name)]

    def test_forms_of_a_name(self):
        self.assertEqual(self.look("frob_socket"), [("id:frob_socket", "A")])
        self.assertEqual(self.look("frob_socket()"), [("id:frob_socket", "A")])
        self.assertEqual(self.look("sys/epoll.h"), [("inc:sys/epoll.h", "A")])
        self.assertEqual(self.look("<sys/epoll.h>"), [("inc:sys/epoll.h", "A")])
        self.assertEqual(self.look("inc:sys/epoll.h"), [("inc:sys/epoll.h", "A")])
        self.assertEqual(self.look("-lrt"), [("lib:rt", None)])
        self.assertEqual(self.look("__linux__"), [("cond:__linux__", None)])

    def test_names_known_only_to_the_name_lists(self):
        self.assertEqual(self.look("epoll_wait"), [("id:epoll_wait", "C")])
        self.assertEqual(self.look("sys/timerfd.h"), [("inc:sys/timerfd.h", "C")])
        (con,) = scan.lookup(self.index, self.ref, "poll")
        self.assertIsNone(con.tier)
        self.assertEqual(con.qnx_doc_kind, "libref")

    def test_unknown_name(self):
        self.assertEqual(self.look("no_such_name"), [])

    def test_identifier_with_a_qnx_entry_is_a_note(self):
        idx = tiny_index({"id:poll": {"s": 4, "n": 4, "c": 1.0, "k": {"replaced": 4},
                                      "p": ["a", "b", "c", "d"], "r": []}})
        (con,) = scan.lookup(idx, self.ref, "poll")
        self.assertEqual((con.tier, con.level), ("A", "note"))
        self.assertIn("has an entry for poll", con.describe())


if __name__ == "__main__":
    unittest.main()

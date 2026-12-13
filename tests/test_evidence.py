# SPDX-License-Identifier: Apache-2.0
"""What a port did to a construct, read from one hunk."""
import json
import unittest

from portcedent import diffparse, evidence
from tests import fixtures


def analyse(kind, text):
    hunks, _used = diffparse.parse_hunks(text)
    return [ev.as_dict() for ev in evidence.analyse_file(kind, hunks)]


def one(kind, text):
    (result,) = analyse(kind, text)
    return result


class ChangeKindTest(unittest.TestCase):
    def test_guarded_out(self):
        first, second = analyse("c", fixtures.guard_patch("alpha").split("\n", 11)[11])
        self.assertEqual(first["chg"], {"inc:sys/epoll.h": "guarded_out"})
        self.assertEqual(first["alts"], ["inc:sys/poll.h"])
        self.assertTrue(first["x"])
        self.assertEqual(second["chg"], {"call:frob_socket": "guarded_out", "id:FROB_FAST": "guarded_out",
                                         "id:frob_socket": "guarded_out"})
        self.assertEqual(second["alts"], ["id:quiet_socket"])

    def test_replaced(self):
        got = one("c", "@@ -1,3 +1,3 @@\n int a(void) {\n-    return old_name(1);\n+    return new_name(1);\n }\n")
        self.assertEqual(got["chg"], {"call:old_name": "replaced", "id:old_name": "replaced"})
        self.assertEqual(got["alts"], ["id:new_name"])
        # nothing in this hunk says that the change is about QNX
        self.assertFalse(got["x"])

    def test_removed(self):
        got = one("c", "@@ -1,4 +1,3 @@\n int a(void) {\n-    tune_kernel(1);\n     return 0;\n }\n")
        self.assertEqual(got["chg"], {"call:tune_kernel": "removed", "id:tune_kernel": "removed"})
        self.assertEqual(got["alts"], [])

    def test_defined_for_qnx(self):
        got = one("c", "@@ -1,3 +1,6 @@\n #include <stdio.h>\n+#ifdef __QNX__\n+#define MSG_NOSIGNAL 0\n+#endif\n"
                       " int a(int s) { return send(s, 0, 0, MSG_NOSIGNAL); }\n")
        self.assertEqual(got["chg"], {"id:MSG_NOSIGNAL": "defined_for_qnx"})
        self.assertTrue(got["x"])

    def test_qnx_branch_added(self):
        got = one("c", "@@ -1,5 +1,7 @@\n #if defined(__linux__)\n int a(void) { return linux_way(); }\n"
                       "+#elif defined(__QNX__)\n+int a(void) { return qnx_way(); }\n #else\n"
                       " int a(void) { return other_way(); }\n #endif\n")
        self.assertEqual(got["chg"]["cond:__linux__"], "cond_branch_added")
        # the old #else branch is no longer what QNX compiles
        self.assertEqual(got["chg"]["id:other_way"], "guarded_out")
        self.assertIn("id:qnx_way", got["qnx"])

    def test_test_extended_to_qnx(self):
        (got,) = [ev.as_dict() for d in diffparse.parse_patch(fixtures.EPSILON_PATCH) if d.path == "lib/eps.c"
                  for ev in evidence.analyse_file("c", d.hunks)]
        self.assertEqual(got["chg"], {"cond:__linux__": "cond_extended"})
        # the code under the test is now used on QNX: that is the opposite of a change
        self.assertIn("id:frob_socket", got["qnx"])

    def test_test_excludes_qnx(self):
        got = one("c", "@@ -1,3 +1,3 @@\n-#if defined(__unix__)\n+#if defined(__unix__) && !defined(__QNX__)\n"
                       " int a(void) { return unix_way(); }\n #endif\n")
        self.assertEqual(got["chg"]["cond:__unix__"], "cond_excluded")
        self.assertEqual(got["chg"]["id:unix_way"], "guarded_out")

    def test_moved_code_is_not_a_change(self):
        got = one("c", "@@ -1,5 +1,5 @@\n int a(void) {\n-    helper_call(1);\n     other_call(2);\n"
                       "+    helper_call(1);\n     return 0;\n }\n")
        self.assertEqual(got["chg"], {})

    def test_build_file(self):
        got = one("build", fixtures.DELTA_CMAKE)
        self.assertEqual(got["chg"]["lib:pthread"], "guarded_out")
        self.assertEqual(got["chg"]["lib:rt"], "guarded_out")
        self.assertEqual(got["alts"], ["lib:socket"])

    def test_every_kind_has_a_phrase(self):
        for kind in evidence.CHANGE_KINDS:
            self.assertIn(kind, evidence.KIND_PHRASES)


class RecordTest(unittest.TestCase):
    def setUp(self):
        self.first, self.second = analyse("c", fixtures.guard_patch("alpha").split("\n", 11)[11])

    def test_line_ranges(self):
        self.assertEqual(self.first["o"], [1, 5])
        self.assertEqual(self.second["o"], [20, 23])
        # the lines of the new file that carry the change
        self.assertEqual(self.second["n"], [26, 30])

    def test_changed_and_quiet_lines_for_the_evaluation(self):
        self.assertEqual(self.first["cl"], [[2, 0, ["inc:sys/*", "inc:sys/epoll.h"]]])
        self.assertEqual([line for line, _keys in self.first["quiet"]], [1, 3, 5])

    def test_no_source_text_is_kept(self):
        blob = json.dumps([self.first, self.second])
        for fragment in ("return frob_socket", "#include", "quiet_socket(fd)", "int alpha_start"):
            self.assertNotIn(fragment, blob)


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
"""Reading unified diffs: git patches, plain diffs, fork comparisons."""
import unittest

from portcedent import diffparse
from tests import fixtures

MIXED = """\
diff --git a/new.c b/new.c
new file mode 100644
index 0000000..1111111
--- /dev/null
+++ b/new.c
@@ -0,0 +1,2 @@
+int x;
+int y;
diff --git a/gone.c b/gone.c
deleted file mode 100644
--- a/gone.c
+++ /dev/null
@@ -1,1 +0,0 @@
-int z;
diff --git a/old name.c b/new name.c
similarity index 90%
rename from old name.c
rename to new name.c
--- a/old name.c
+++ b/new name.c
@@ -1,2 +1,2 @@
-int a;
+int b;
 int c;
\\ No newline at end of file
"""


class GitPatchTest(unittest.TestCase):
    def setUp(self):
        self.text = fixtures.guard_patch("alpha")
        self.diffs = diffparse.parse_patch(self.text)

    def test_file_and_hunk_headers(self):
        self.assertEqual([d.path for d in self.diffs], ["src/alpha_net.c"])
        first, second = self.diffs[0].hunks
        self.assertEqual((first.old_start, first.old_len, first.new_start, first.new_len), (1, 5, 1, 9))
        self.assertEqual((second.old_start, second.old_len, second.new_start, second.new_len), (20, 4, 24, 8))
        self.assertEqual(second.section, "int alpha_start(void)")
        self.assertFalse(self.diffs[0].is_new or self.diffs[0].is_deleted)

    def test_patch_lines_point_into_the_patch_file(self):
        # a precedent link into a .patch file needs line numbers of the patch itself
        lines = self.text.split("\n")
        first, second = self.diffs[0].hunks
        self.assertTrue(lines[first.patch_line - 1].startswith("@@ -1,5 +1,9 @@"))
        self.assertTrue(lines[second.patch_line - 1].startswith("@@ -20,4 +24,8 @@"))
        self.assertEqual(first.patch_end, second.patch_line - 1)

    def test_numbered_lines(self):
        hunk = self.diffs[0].hunks[0]
        self.assertEqual(list(hunk.numbered())[:3], [
            (" ", "#include <stdio.h>", 1, 1),
            ("+", "#ifndef __QNX__", None, 2),
            (" ", "#include <sys/epoll.h>", 2, 3)])
        self.assertEqual((hunk.added(), hunk.removed()), (4, 0))


class OtherFormsTest(unittest.TestCase):
    def test_new_deleted_and_renamed_files(self):
        new, gone, renamed = diffparse.parse_patch(MIXED)
        self.assertEqual((new.old_path, new.new_path, new.is_new, new.is_deleted),
                         (None, "new.c", True, False))
        self.assertEqual((gone.old_path, gone.new_path, gone.is_new, gone.is_deleted),
                         ("gone.c", None, False, True))
        self.assertEqual((renamed.old_path, renamed.path), ("old name.c", "new name.c"))
        # the "no newline" marker is not a line of the file
        self.assertEqual(renamed.hunks[0].lines, [("-", "int a;"), ("+", "int b;"), (" ", "int c;")])

    def test_plain_diff_with_timestamps(self):
        text = ("--- orig/src/a.c\t2024-01-01 00:00:00.000000000 +0000\n"
                "+++ new/src/a.c\t2024-01-02 00:00:00.000000000 +0000\n"
                "@@ -3 +3 @@\n-int a;\n+int b;\n")
        (diff,) = diffparse.parse_patch(text)
        self.assertEqual(diff.path, "new/src/a.c")
        hunk = diff.hunks[0]
        # "@@ -3 +3 @@" means one line on each side
        self.assertEqual((hunk.old_start, hunk.old_len, hunk.new_start, hunk.new_len), (3, 1, 3, 1))

    def test_crlf_is_stripped(self):
        hunks, _used = diffparse.parse_hunks("@@ -1,1 +1,1 @@\r\n-int a;\r\n+int b;\r\n")
        self.assertEqual(hunks[0].lines, [("-", "int a;"), ("+", "int b;")])

    def test_fork_comparison_hunks(self):
        hunks, _used = diffparse.parse_hunks(fixtures.DELTA_C)
        self.assertEqual(len(hunks), 1)
        self.assertEqual((hunks[0].old_start, hunks[0].old_len, hunks[0].new_start, hunks[0].new_len),
                         (10, 5, 10, 9))

    def test_text_without_a_diff(self):
        self.assertEqual(diffparse.parse_patch("just a note\nwith two lines\n"), [])
        self.assertEqual(diffparse.parse_hunks("")[0], [])


if __name__ == "__main__":
    unittest.main()

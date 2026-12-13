# SPDX-License-Identifier: Apache-2.0
"""The two name lists: QNX 8.0 C Library Reference index, Linux man-pages."""
import io
import os
import shutil
import tarfile
import tempfile
import unittest

from portcedent import libref
from tests import fixtures

INDEX_PAGE = """<html><body><ul>
<li><a class="xref" href="../../com.qnx.doc.neutrino.lib_ref/topic/a/abort.html" title="x"><span class="keyword apiname">abort()</span></a></li>
<li><a href="../../com.qnx.doc.neutrino.lib_ref/topic/a/acos.html"><i>acos()</i>, <i>acosf()</i>, <i>acosl()</i></a></li>
<li><a href="../../com.qnx.doc.neutrino.lib_ref/topic/a/addrinfo.html">struct addrinfo</a></li>
<li><a href="https://example.com/evil/topic/a/zzz.html">zzz()</a></li>
</ul>
<table><tr><td class="entry" headers="lib-a__entry__1"><i>accept()</i>, <i>accept4()</i></td>
<td class="entry" headers="lib-a__entry__2"><a href="../../com.qnx.doc.neutrino.io_sock/topic/sock.html">Socket API</a></td></tr>
<tr><td headers="lib-a__entry__1">alarm_nolink()</td><td headers="lib-a__entry__2">no link here</td></tr></table>
</body></html>"""

MAN_PAGE = """.TH FROB 2
.SH NAME
frob \\- made-up page
.SH SYNOPSIS
.nf
.B #include <sys/frob.h>
.PP
.BI "int frob(int " fd ", const char *" name );
.BI "int frob2(int " fd );
.PP
.B #include <frobber.h>
.PP
.BI "void frobber(void);"   /* comment_call() */
.fi
Plain prose mentions other_function() here.
.SH DESCRIPTION
The describe_me() call is not in the synopsis.
"""


class ParserTest(unittest.TestCase):
    def test_qnx_index_page(self):
        own, elsewhere = libref.parse_qnx_index_page(INDEX_PAGE)
        self.assertEqual(own, [("abort", "a/abort"), ("acos", "a/acos"), ("acosf", "a/acos"),
                               ("acosl", "a/acos"), ("addrinfo", "a/addrinfo")])
        sock = "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.io_sock/topic/sock.html"
        self.assertEqual(elsewhere, [("accept", sock), ("accept4", sock), ("alarm_nolink", "")])
        # a link that leaves the library reference is not taken as one of its pages
        self.assertNotIn("zzz", [name for name, _page in own])

    def test_synopsis(self):
        self.assertEqual(libref.parse_synopsis(MAN_PAGE), [
            ("frob", ["sys/frob.h"]), ("frob2", ["sys/frob.h"]), ("frobber", ["frobber.h"])])

    def test_function_like(self):
        for name in ("epoll_wait", "x", "_exit"):
            self.assertTrue(libref.is_function_like(name), name)
        for name in ("size_t", "FD_SET", "void", "", "Epoll"):
            self.assertFalse(libref.is_function_like(name), name)


class BuilderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="portcedent-test-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_build_qnx_list(self):
        with open(os.path.join(self.tmp, "lib-a.html"), "w", encoding="utf-8") as fh:
            fh.write(INDEX_PAGE)
        with open(os.path.join(self.tmp, "other.html"), "w", encoding="utf-8") as fh:
            fh.write(INDEX_PAGE.replace("abort", "ignored"))
        got = libref.build_qnx_libref(self.tmp)
        self.assertEqual(got["index_pages"], 1)
        self.assertEqual(got["pages"], 3)
        self.assertEqual(got["names"]["acosl"], "a/acos")
        self.assertEqual(sorted(got["elsewhere"]), ["accept", "accept4", "alarm_nolink"])
        self.assertNotIn("ignored", got["names"])

    def test_build_linux_list_reads_the_archive_in_memory(self):
        path = os.path.join(self.tmp, "man.tar.gz")
        pages = {
            "man-pages-x/man2/frob.2": MAN_PAGE,
            "man-pages-x/man2/frob2.2": ".so man2/frob.2\n",           # redirect page
            "man-pages-x/man7/frob.7": MAN_PAGE.replace("frob", "ignored"),
            "man-pages-x/README": "frob()",
        }
        with tarfile.open(path, "w:gz") as tar:
            for name, text in sorted(pages.items()):
                raw = text.encode("utf-8")
                info = tarfile.TarInfo(name)
                info.size = len(raw)
                tar.addfile(info, io.BytesIO(raw))
        got = libref.build_linux_api(path, "example/man-pages", "c" * 40)
        self.assertEqual(got["pages_read"], 1)
        self.assertEqual(got["functions"], {"frob": "2", "frob2": "2", "frobber": "2"})
        self.assertEqual(got["headers"], {"frobber.h": ["frobber"], "sys/frob.h": ["frob", "frob2"]})
        self.assertEqual(got["commit"], "c" * 40)
        self.assertEqual(os.listdir(self.tmp), ["man.tar.gz"])          # nothing was unpacked


class ReferenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="portcedent-test-")
        cls.ref = libref.Reference.load(*fixtures.write_name_lists(cls.tmp))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_doc_links(self):
        self.assertEqual(self.ref.qnx_doc("poll"), (
            "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/p/poll.html", "libref"))
        self.assertEqual(self.ref.qnx_doc("accept"),
                         ("https://www.qnx.com/developers/docs/8.0/example/sock.html", "elsewhere"))
        # listed as described elsewhere, without a link: point at the index itself
        self.assertEqual(self.ref.qnx_doc("FD_SET"), (libref.QNX_INDEX_URL, "elsewhere"))
        self.assertIsNone(self.ref.qnx_doc("epoll_wait"))
        self.assertEqual(self.ref.linux_man_url("epoll_wait"),
                         "https://man7.org/linux/man-pages/man2/epoll_wait.2.html")
        self.assertIsNone(self.ref.linux_man_url("no_such_function"))

    def test_gap(self):
        self.assertTrue(self.ref.is_gap("epoll_wait"))
        self.assertFalse(self.ref.is_gap("poll"))               # in both lists
        self.assertFalse(self.ref.is_gap("accept"))             # described elsewhere counts as listed
        self.assertFalse(self.ref.is_gap("no_such_function"))   # in neither list
        self.assertEqual(self.ref.gap_names(), ["epoll_create1", "epoll_wait", "frob_socket", "timerfd_create"])

    def test_gap_headers(self):
        self.assertEqual(self.ref.gap_headers(), {"sys/epoll.h": ["epoll_create1", "epoll_wait"],
                                                  "sys/timerfd.h": ["timerfd_create"]})
        self.assertIsNone(self.ref.gap_header("poll.h"))

    def test_missing_files_mean_no_reference(self):
        empty = libref.Reference.load(os.path.join(self.tmp, "nope.json"), os.path.join(self.tmp, "nope2.json"))
        self.assertFalse(empty.available())
        self.assertFalse(empty.is_gap("epoll_wait"))
        self.assertEqual(empty.gap_headers(), {})


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
"""Construct keys: the vocabulary shared by the miner and the scanner."""
import unittest

from portcedent import constructs
from portcedent.cpp import OFF, ON, QNX


def keys_of(lines):
    return [sorted(line.keys) for line in lines]


class KeyTest(unittest.TestCase):
    def test_split_and_display(self):
        self.assertEqual(constructs.split_key("inc:sys/epoll.h"), ("inc", "sys/epoll.h"))
        self.assertEqual(constructs.split_key("path:/proc/self/maps"), ("path", "/proc/self/maps"))
        shown = dict((key, constructs.display(key)) for key in (
            "id:foo", "call:foo", "inc:sys/epoll.h", "cond:__linux__", "lib:rt", "def:FOO",
            "flag:-march=native", "path:/proc/self/maps"))
        self.assertEqual(shown, {
            "id:foo": "foo", "call:foo": "foo()", "inc:sys/epoll.h": "<sys/epoll.h>",
            "cond:__linux__": "#if __linux__", "lib:rt": "-lrt", "def:FOO": "-DFOO",
            "flag:-march=native": "-march=native", "path:/proc/self/maps": '"/proc/self/maps"'})

    def test_every_kind_has_a_label(self):
        for kind in ("id", "call", "inc", "path", "cond", "lib", "flag", "def"):
            self.assertIn(kind, constructs.KIND_LABELS)

    def test_include_keys(self):
        self.assertEqual(constructs.include_keys("sys/epoll.h"), ["inc:sys/epoll.h", "inc:sys/*"])
        self.assertEqual(constructs.include_keys("local.h"), ["inc:local.h"])

    def test_path_keys(self):
        self.assertEqual(constructs.path_keys("/proc/self/maps"),
                         ["path:/proc", "path:/proc/self", "path:/proc/self/maps"])
        # printf conversions become a wildcard, so /proc/%d/stat matches any process
        self.assertEqual(constructs.path_keys("/proc/%d/stat"),
                         ["path:/proc", "path:/proc/*", "path:/proc/*/stat"])
        self.assertEqual(constructs.path_keys("hello / world"), [])
        self.assertEqual(constructs.path_keys("not a path"), [])


class CLineTest(unittest.TestCase):
    SOURCE = """\
/* epoll_wait in a comment */
#include <sys/epoll.h>
const char *p = "/proc/self/maps"; // timerfd_create
int f(struct ev *e) {
    int n = epoll_wait(e->fd, e->buf, 8, -1);
    e->ops.close(e);
    return obj.signalfd + MADV_DONTNEED;
}
#if defined(__linux__) && !defined(__ANDROID__)
int g(void) { return gettid(); }
#elif defined(__QNX__)
int g(void) { return 1; }
#endif
""".splitlines()

    def setUp(self):
        self.lines = constructs.c_lines(self.SOURCE)

    def test_keys_per_line(self):
        got = keys_of(self.lines)
        self.assertEqual(got[0], [])
        self.assertEqual(got[1], ["inc:sys/*", "inc:sys/epoll.h"])
        self.assertEqual(got[2], ["path:/proc", "path:/proc/self", "path:/proc/self/maps"])
        self.assertEqual(got[4], ["call:epoll_wait", "id:buf", "id:epoll_wait"])
        # a member call gives an identifier but no call key
        self.assertEqual(got[5], ["id:close", "id:ops"])
        self.assertEqual(got[6], ["id:MADV_DONTNEED", "id:obj", "id:signalfd"])

    def test_platform_tests_are_cond_keys(self):
        self.assertEqual(sorted(self.lines[8].keys), ["cond:__ANDROID__", "cond:__linux__"])
        self.assertTrue(self.lines[8].is_cond)
        # a test for QNX itself is not something to port
        self.assertEqual(sorted(self.lines[10].keys), [])

    def test_states(self):
        self.assertEqual(self.lines[9].state, OFF)
        self.assertEqual(self.lines[11].state, QNX)
        self.assertEqual(self.lines[4].state, ON)

    def test_short_names_are_skipped(self):
        every = set(key for line in self.lines for key in line.keys)
        self.assertFalse([key for key in every if key.startswith(("id:", "call:"))
                          and len(key.split(":", 1)[1]) < constructs.MIN_IDENT])


class BuildLineTest(unittest.TestCase):
    def test_cmake(self):
        lines = constructs.build_lines("""\
set(CMAKE_C_FLAGS "${CMAKE_C_FLAGS} -march=native -DUSE_FAST=1")
if(NOT QNX)
  target_link_libraries(app pthread rt)
else()
  target_link_libraries(app socket)
endif()
""".splitlines())
        self.assertIn("flag:-march=native", lines[0].keys)
        self.assertIn("def:USE_FAST", lines[0].keys)
        self.assertEqual(lines[2].state, OFF)
        self.assertTrue({"lib:pthread", "lib:rt"} <= set(lines[2].keys))
        self.assertEqual(lines[4].state, QNX)
        self.assertIn("lib:socket", lines[4].keys)
        self.assertTrue(lines[1].is_cond and lines[3].is_cond and lines[5].is_cond)

    def test_makefile(self):
        lines = constructs.build_lines("""\
CFLAGS += -O2 -march=native
LDLIBS += -lpthread -lrt
ifeq ($(OS),QNX)
LDLIBS += -lsocket
endif
""".splitlines())
        self.assertTrue({"flag:-O2", "flag:-march=native"} <= set(lines[0].keys))
        self.assertTrue({"lib:pthread", "lib:rt"} <= set(lines[1].keys))
        self.assertEqual(lines[1].state, ON)
        self.assertEqual(lines[3].state, QNX)

    def test_build_comment_is_ignored(self):
        lines = constructs.build_lines(["# target_link_libraries(app pthread) -march=native"])
        self.assertEqual([k for k in lines[0].keys if not k.startswith("bw:")], [])

    def test_analyse_lines_dispatches_on_kind(self):
        c = constructs.analyse_lines("c", ["#include <poll.h>"])
        b = constructs.analyse_lines("build", ["LDLIBS += -lrt"])
        self.assertIn("inc:poll.h", c[0].keys)
        self.assertIn("lib:rt", b[0].keys)


if __name__ == "__main__":
    unittest.main()

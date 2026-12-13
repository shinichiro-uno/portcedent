# SPDX-License-Identifier: Apache-2.0
"""Synthetic data for the tests.

Everything in here was written for these tests.  None of it is taken from a
real project: the "ports" are made up, and so are the patches, so the tests
need no network and no downloaded data.

The made-up world has five ported projects:

``alpha``, ``beta``, ``gamma``   patches that put ``<sys/epoll.h>`` and a call
                                 of ``frob_socket()`` behind a not-QNX guard
``delta``                        a fork whose CMake file links ``pthread`` and
                                 ``rt`` only when the target is not QNX
``epsilon``                      a patch that leaves ``frob_socket()`` alone
                                 and extends an ``#if __linux__`` test
"""
from __future__ import annotations

import gzip
import json
import os

SHA = "0123456789abcdef0123456789abcdef01234567"
FORK_HEAD = "89abcdef0123456789abcdef0123456789abcdef"

_GUARD_PATCH = """\
From 1111111111111111111111111111111111111111 Mon Sep 17 00:00:00 2001
Subject: [PATCH] build for QNX

---
 src/%(name)s_net.c | 8 ++++++++
 1 file changed, 8 insertions(+)

diff --git a/src/%(name)s_net.c b/src/%(name)s_net.c
index 1111111..2222222 100644
--- a/src/%(name)s_net.c
+++ b/src/%(name)s_net.c
@@ -1,5 +1,9 @@
 #include <stdio.h>
+#ifndef __QNX__
 #include <sys/epoll.h>
+#else
+#include <sys/poll.h>
+#endif
 #include "%(name)s.h"

 int %(name)s_start(void)
@@ -20,4 +24,8 @@ int %(name)s_start(void)
 int %(name)s_tune(int fd)
 {
+#ifdef __QNX__
+    return quiet_socket(fd);
+#else
     return frob_socket(fd, FROB_FAST);
+#endif
 }
"""

_EPSILON_PATCH = """\
diff --git a/lib/eps.c b/lib/eps.c
--- a/lib/eps.c
+++ b/lib/eps.c
@@ -3,7 +3,7 @@
 #include <string.h>

-#if defined(__linux__)
+#if defined(__linux__) || defined(__QNX__)
 static int eps_fast(int fd)
 {
     return frob_socket(fd, 0);
 }
diff --git a/docs/notes.txt b/docs/notes.txt
--- a/docs/notes.txt
+++ b/docs/notes.txt
@@ -1,1 +1,2 @@
 notes
+built for QNX
"""

_DELTA_CMAKE = """\
@@ -4,3 +4,7 @@ project(delta C)
 add_executable(delta main.c)
-target_link_libraries(delta pthread rt)
+if(NOT QNX)
+  target_link_libraries(delta pthread rt)
+else()
+  target_link_libraries(delta socket)
+endif()
 install(TARGETS delta)
"""

_DELTA_C = """\
@@ -10,5 +10,9 @@ static int delta_wait(int fd)
 {
     struct pollfd p;
+#ifndef __QNX__
     frob_socket(fd, 1);
+#else
+    quiet_socket(fd);
+#endif
     return poll(&p, 1, -1);
 }
"""


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


def build_cache(cache_dir, extra=None):
    """Write a small mining cache in the layout that ``portcedent fetch`` produces.

    ``extra`` maps the names of further made-up ports to the text of their patch.
    """
    patches = []
    for name, text in sorted((extra or {}).items()):
        local = "patches/%s.patch" % name
        _write(os.path.join(cache_dir, "build-files", local), text)
        patches.append({"path": "ports/%s/%s.patch" % (name, name), "local": local})
    for name in ("alpha", "beta", "gamma"):
        path = "ports/%s/%s.patch" % (name, name)
        local = "patches/%s.patch" % name
        _write(os.path.join(cache_dir, "build-files", local), _GUARD_PATCH % {"name": name})
        patches.append({"path": path, "local": local})
    _write(os.path.join(cache_dir, "build-files", "patches", "epsilon.patch"), _EPSILON_PATCH)
    patches.append({"path": "ports/epsilon/epsilon.patch", "local": "patches/epsilon.patch"})
    _write(os.path.join(cache_dir, "build-files", "manifest.json"),
           json.dumps({"repo": "qnx-ports/build-files", "sha": SHA, "patches": patches}))

    fork = {
        "name": "delta", "parent": "example/delta", "license": "MIT",
        "comparisons": [{
            "branch": "qnx-main", "base_ref": "main", "merge_base": "f" * 40, "head": FORK_HEAD,
            "ahead_by": 2,
            "files": [
                {"filename": "CMakeLists.txt", "status": "modified", "kind": "build",
                 "patch": _DELTA_CMAKE},
                {"filename": "src/wait.c", "status": "modified", "kind": "c", "patch": _DELTA_C},
            ],
        }],
    }
    os.makedirs(os.path.join(cache_dir, "forks"), exist_ok=True)
    with gzip.open(os.path.join(cache_dir, "forks", "delta.json.gz"), "wt", encoding="utf-8") as fh:
        json.dump(fork, fh)
    return cache_dir


QNX_NAMES = {
    "title": "made-up QNX name list for the tests",
    "source": "synthetic",
    "base": "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/",
    "names": {"poll": "p/poll", "printf": "p/printf", "open": "o/open",
              "posix_madvise": "p/posix_madvise"},
    "elsewhere": {"accept": "https://www.qnx.com/developers/docs/8.0/example/sock.html", "FD_SET": ""},
}

LINUX_NAMES = {
    "title": "made-up Linux name list for the tests",
    "source": "synthetic",
    "functions": {"poll": "2", "printf": "3", "open": "2", "accept": "2", "epoll_wait": "2",
                  "epoll_create1": "2", "timerfd_create": "2", "frob_socket": "2",
                  "posix_madvise": "3"},
    "headers": {"sys/epoll.h": ["epoll_create1", "epoll_wait"], "sys/timerfd.h": ["timerfd_create"],
                "poll.h": ["poll"], "stdio.h": ["printf"]},
}


def write_name_lists(directory):
    """Write the two made-up name lists; returns ``(qnx_path, linux_path)``."""
    qnx = os.path.join(directory, "qnx.json")
    linux = os.path.join(directory, "linux.json")
    _write(qnx, json.dumps(QNX_NAMES))
    _write(linux, json.dumps(LINUX_NAMES))
    return qnx, linux


TREE = {
    "src/main.c": """\
/* frob_socket in a comment must not count */
#include <stdio.h>
#include <sys/epoll.h>
#include <sys/timerfd.h>
#include "app.h"

static const char *note = "timerfd_create() in a string must not count";

int main(void)
{
    int fd = epoll_create1(0);
    int t = timerfd_create(1, 0);
    frob_socket(fd, FROB_FAST);
    printf("%s %d\\n", note, t);
    return 0;
}
""",
    "src/ported.c": """\
#include <stdio.h>
#if defined(__QNX__)
#include <sys/poll.h>
#else
#include <sys/epoll.h>
#endif

int ported(int fd)
{
#ifndef __QNX__
    return frob_socket(fd, 0);
#else
    return 0;
#endif
}
""",
    "src/app.h": """\
#ifndef APP_H
#define APP_H
int ported(int fd);
#endif
""",
    "CMakeLists.txt": """\
cmake_minimum_required(VERSION 3.10)
project(app C)
add_executable(app src/main.c src/ported.c)
target_link_libraries(app pthread rt)
""",
    "README.txt": "not a source file: frob_socket\n",
    "build/generated.c": "int generated(void) { return frob_socket(1, 2); }\n",
}


def write_tree(root, files=None):
    """Write the sample tree that the scanner tests look at."""
    for rel, text in (files or TREE).items():
        _write(os.path.join(root, *rel.split("/")), text)
    return root


def guard_patch(name):
    """The patch file of a made-up port that guards two Linux-only constructs."""
    return _GUARD_PATCH % {"name": name}


EPSILON_PATCH = _EPSILON_PATCH

# A sixth made-up port for the evaluation tests: it changes one line and leaves
# a call of ``frob_socket()`` alone, which is what a false alarm looks like.
ZETA_PATCH = """\
diff --git a/src/zeta.c b/src/zeta.c
--- a/src/zeta.c
+++ b/src/zeta.c
@@ -5,4 +5,4 @@ int zeta_open(int fd)
 {
     frob_socket(fd, 0);
-    return zeta_old_wait(fd);
+    return zeta_new_wait(fd);
 }
"""
DELTA_CMAKE = _DELTA_CMAKE
DELTA_C = _DELTA_C


def build_world(tmp):
    """Mine the made-up download; returns ``(store, ref, index, tree directory)``."""
    from portcedent import index as index_mod, libref, mine
    store = mine.mine(build_cache(os.path.join(tmp, "cache")))
    qnx_path, linux_path = write_name_lists(os.path.join(tmp, "names"))
    ref = libref.Reference.load(qnx_path, linux_path)
    path = index_mod.write_index(index_mod.Aggregate(store).build_index(ref),
                                 os.path.join(tmp, "index.json"))
    return store, ref, index_mod.Index.load(path), write_tree(os.path.join(tmp, "tree"))

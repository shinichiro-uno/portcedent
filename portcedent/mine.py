# SPDX-License-Identifier: Apache-2.0
"""``portcedent mine``: from the downloaded cache to an *evidence store*.

The evidence store lists, for every hunk of every analysed file diff, which
construct keys the port changed, which it used on the QNX side and which it
left alone (see :mod:`portcedent.evidence`), together with where the hunk is
(repository, commit, path, lines).  It contains **no source text**.

One *project* is one upstream code base.  A code base often shows up several
times (a fork with two QNX branches, the same patch for five releases, a copy
vendored under ``third_party/``); all of that is folded into one project so
that "changed by N ports" counts independent code bases, not copies.
"""
from __future__ import annotations

import datetime
import json
import os
import re

from . import diffparse, evidence, fetch

# Patches this large are version overrides or dumps of new files, not edits of
# upstream code; like "loose" fork comparisons they only contribute hunks that
# name QNX explicitly.
BULK_PATCH_BYTES = 1000000
BULK_PATCH_FILES = 150

VENDOR_DIRS = frozenset(["third_party", "third-party", "thirdparty", "3rdparty", "external",
                         "extern", "vendor", "vendored", "deps", "subprojects", "submodules"])
_NOT_A_PROJECT = frozenset(["src", "source", "include", "lib", "cmake", "build", "tools", "test",
                            "tests", "patches", "common", "config", "scripts", "bazel"])

# Different spellings of the same upstream code base.
ALIASES = {
    "fastrtps": "fast-dds", "fast-rtps": "fast-dds", "fastdds": "fast-dds",
    "fastcdr": "fast-cdr",
    "google-benchmark": "benchmark", "googlebenchmark": "benchmark",
    "gtest": "googletest", "gmock": "googletest", "googlemock": "googletest",
    "s2n": "s2n-tls",
    "intel-onednn": "onednn", "mkl-dnn": "onednn",
    "rocm-llvm": "llvm-project", "llvm": "llvm-project",
    "abseil": "abseil-cpp", "absl": "abseil-cpp",
    "libjpeg-turbo": "libjpeg-turbo", "jpeg-turbo": "libjpeg-turbo",
    "tinyxml2": "tinyxml2", "godot": "godot",
    "zenohpico": "zenoh-pico", "zenohcpp": "zenoh-cpp", "zenoh-c": "zenoh-c",
    "iperf": "iperf2", "libxml": "libxml2",
}

_SERIES = re.compile(r"^\d{3,4}-")
_VERSION_TAIL = re.compile(r"[-_]v?\d+(?:[._-]\d+)*(?:[-_.][A-Za-z0-9]+)*$")


def canon(name):
    """Canonical project name."""
    n = name.strip().lower().replace("_", "-").replace(" ", "-")
    changed = True
    while changed:
        changed = False
        for suffix in ("-vendor", "-src", "-qnx", "-source"):
            if n.endswith(suffix) and len(n) > len(suffix):
                n = n[: -len(suffix)]
                changed = True
        if n.startswith("qnx-") and len(n) > 4:
            n = n[4:]
            changed = True
    return ALIASES.get(n, n)


def _component(name, port=""):
    """Project of a numbered patch series directory (``third_party_boringssl_src``)."""
    n = name
    if n.startswith("third_party_"):
        n = n[len("third_party_"):]
    n = re.sub(r"_source_.*$", "", n)
    n = re.sub(r"_src$", "", n)
    m = re.match(r"^([a-z0-9]+)_lib\1$", n)
    if m:
        n = m.group(1)
    if port and n[:-1] == port and n[-1:].isdigit():
        n = port                                 # webrtc2 -> webrtc, pdfium2 -> pdfium
    if n == "build":
        n = "chromium-build"                     # the shared Chromium build/ repository
    return n


def _clean_stem(stem):
    s = re.sub(r"^\d{1,4}-", "", stem)
    s = re.sub(r"^qnx[-_]", "", s, flags=re.I)
    s = re.sub(r"[-_]qnx.*$", "", s, flags=re.I)
    s = _VERSION_TAIL.sub("", s)
    s = re.sub(r"[-_](?:patch|fix|host|compat)$", "", s, flags=re.I)
    return s or stem


def patch_project(path, sibling_stems=()):
    """Project a ``build-files`` patch belongs to, from its location.

    Returns ``(project, flat)``; ``flat`` is true for a patch whose file paths
    start with the name of a third-party component.
    """
    parts = path.split("/")
    stem = parts[-1].rsplit(".", 1)[0]
    if parts[0] == "conan" and len(parts) > 3:
        return canon(parts[2]), False
    if parts[0] == "ports" and len(parts) >= 3:
        port = parts[1]
        if len(parts) == 3:                              # ports/<port>/<x>.patch
            if stem.lower().startswith("asio"):
                return "asio", False                     # Boost.Asio is the asio code base
            return canon(port), False
        parent = parts[-2]
        if _SERIES.match(parts[-1]) and parent not in ("patches", "qnx_patches"):
            if parent == "third_party":
                return canon(port), True
            return canon(_component(parent, port)), False
        cleaned = _clean_stem(stem)
        low = cleaned.lower().replace("_", "-")
        for other in sorted(sibling_stems, key=len, reverse=True):
            o = other.lower().replace("_", "-")
            if o != low and low.startswith(o + "-"):
                return canon(other), False
        return canon(cleaned), False
    return canon(_clean_stem(stem)), False


def file_project(default, path, flat=False):
    """Project of one file of a diff: vendored copies belong to their upstream."""
    parts = path.split("/")
    if flat and len(parts) > 1 and parts[0].lower() not in _NOT_A_PROJECT:
        return canon(parts[0])
    for i in range(len(parts) - 3, -1, -1):
        if parts[i].lower() in VENDOR_DIRS:
            name = parts[i + 1]
            if name.lower() in _NOT_A_PROJECT or "." in name[:1]:
                continue
            return canon(name)
    return default


def _mentions_qnx(hunks):
    search = evidence.QNX_TEXT.search
    for hunk in hunks:
        for _tag, text in hunk.lines:
            if search(text):
                return True
    return False


class Miner(object):
    def __init__(self, cache_dir, log=None):
        self.cache_dir = cache_dir
        self.log = log or (lambda msg: None)
        self.sources = []
        self.files = []
        self.stats = {"patch_files": 0, "patch_file_diffs": 0, "fork_records": 0,
                      "forks_with_comparison": 0, "comparisons": 0, "comparisons_tight": 0,
                      "comparisons_loose": 0, "bulk_patches": 0, "file_diffs_seen": 0,
                      "file_diffs_other_kind": 0, "file_diffs_deleted": 0, "file_diffs_used": 0,
                      "hunks_seen": 0,
                      "hunks_used": 0, "hunks_dropped_not_explicit": 0}

    # -- one file diff ---------------------------------------------------
    def add_file(self, source_id, project, path, kind, hunks, is_new, restrict, deleted=False):
        st = self.stats
        st["file_diffs_seen"] += 1
        st["hunks_seen"] += len(hunks)
        if not hunks:
            return
        if deleted:
            # a file the port deleted says nothing about any single construct in it
            st["file_diffs_deleted"] += 1
            return
        if restrict and not _mentions_qnx(hunks):
            st["hunks_dropped_not_explicit"] += len(hunks)
            return
        evs = evidence.analyse_file(kind, hunks)
        kept = []
        for ev in evs:
            if restrict and not ev.explicit:
                st["hunks_dropped_not_explicit"] += 1
                continue
            if ev.changed or ev.qnx or ev.ctx:
                kept.append(ev.as_dict())
        if not kept:
            return
        st["file_diffs_used"] += 1
        st["hunks_used"] += len(kept)
        self.files.append({"s": source_id, "p": project, "f": path, "k": kind,
                           "new": bool(is_new), "h": kept})

    # -- source 1 --------------------------------------------------------
    def mine_patches(self):
        root = os.path.join(self.cache_dir, "build-files")
        with open(os.path.join(root, "manifest.json"), "r", encoding="utf-8") as fh:
            manifest = json.load(fh)
        by_dir = {}
        for p in manifest["patches"]:
            d, name = p["path"].rsplit("/", 1)
            by_dir.setdefault(d, []).append(name.rsplit(".", 1)[0])
        for p in manifest["patches"]:
            with open(os.path.join(root, p["local"]), "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            fds = diffparse.parse_patch(text)
            self.stats["patch_files"] += 1
            self.stats["patch_file_diffs"] += len(fds)
            bulk = len(text) > BULK_PATCH_BYTES or len(fds) > BULK_PATCH_FILES
            if bulk:
                self.stats["bulk_patches"] += 1
            d = p["path"].rsplit("/", 1)[0]
            project, flat = patch_project(p["path"], by_dir.get(d, ()))
            source_id = len(self.sources)
            self.sources.append({"type": "patch", "repo": manifest["repo"], "sha": manifest["sha"],
                                 "path": p["path"], "project": project, "restricted": bulk})
            for fd in fds:
                kind = fetch.file_kind(fd.path)
                if kind is None:
                    self.stats["file_diffs_other_kind"] += 1
                    continue
                self.add_file(source_id, file_project(project, fd.path, flat), fd.path, kind,
                              fd.hunks, fd.is_new, bulk, fd.is_deleted)
        return manifest

    # -- source 2 --------------------------------------------------------
    def mine_forks(self):
        fork_dir = os.path.join(self.cache_dir, "forks")
        if not os.path.isdir(fork_dir):
            return
        for fname in sorted(os.listdir(fork_dir)):
            if not fname.endswith(".json.gz"):
                continue
            rec = fetch.read_json_gz(os.path.join(fork_dir, fname))
            self.stats["fork_records"] += 1
            comparisons = [c for c in rec.get("comparisons") or [] if c.get("files")]
            if not comparisons:
                continue
            self.stats["forks_with_comparison"] += 1
            project = canon(rec["name"])
            for c in comparisons:
                tight = fetch.is_tight(c)
                self.stats["comparisons"] += 1
                self.stats["comparisons_tight" if tight else "comparisons_loose"] += 1
                source_id = len(self.sources)
                self.sources.append({
                    "type": "fork", "repo": "%s/%s" % (fetch.ORG, rec["name"]),
                    "upstream": rec.get("parent"), "license": rec.get("license"),
                    "branch": c["branch"], "base_ref": c.get("base_ref"),
                    "merge_base": c.get("merge_base"), "head": c.get("head"),
                    "ahead_by": c.get("ahead_by"), "project": project, "restricted": not tight})
                for f in c["files"]:
                    hunks, _used = diffparse.parse_hunks(f["patch"])
                    self.add_file(source_id, file_project(project, f["filename"]), f["filename"],
                                  f["kind"], hunks, f.get("status") == "added", not tight,
                                  f.get("status") == "removed")
                    if f.get("previous_filename") and self.files and self.files[-1]["s"] == source_id \
                            and self.files[-1]["f"] == f["filename"]:
                        self.files[-1]["of"] = f["previous_filename"]

    def run(self):
        manifest = self.mine_patches()
        self.log("patches: %d files, %d hunks used so far" % (self.stats["patch_files"],
                                                             self.stats["hunks_used"]))
        self.mine_forks()
        self.log("forks: %d comparisons (%d tight, %d loose)" % (
            self.stats["comparisons"], self.stats["comparisons_tight"],
            self.stats["comparisons_loose"]))
        used_sources = sorted(set(f["s"] for f in self.files))
        projects = {}
        for f in self.files:
            projects.setdefault(f["p"], set()).add(f["s"])
        self.stats["sources_used"] = len(used_sources)
        self.stats["projects"] = len(projects)
        return {
            "format": 1,
            "generated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "build_files": {"repo": manifest["repo"], "sha": manifest["sha"]},
            "stats": self.stats,
            "sources": self.sources,
            "files": self.files,
        }


def mine(cache_dir, log=None):
    """Analyse the cache; returns the evidence store (a JSON-able dict)."""
    return Miner(cache_dir, log).run()


def store_path(cache_dir):
    return os.path.join(cache_dir, "evidence.json.gz")


def save_store(store, cache_dir):
    fetch._write_json_gz(store_path(cache_dir), store)
    return store_path(cache_dir)


def load_store(cache_dir):
    return fetch.read_json_gz(store_path(cache_dir))

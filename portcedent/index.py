# SPDX-License-Identifier: Apache-2.0
"""The precedent index: what real QNX ports did to each construct.

For a construct key ``k`` and a project ``p`` the miner counts hunks:

``chg``  hunks of ``p`` in which the port changed ``k``
``qnx``  hunks in which ``k`` is on the QNX side (added for QNX / enabled)
``ctx``  hunks in which ``k`` sits on a line the port left alone

From these two numbers per construct are derived:

*support*     number of independent projects with ``chg > 0``
*confidence*  mean over the projects that show ``k`` at all of
              ``chg / (chg + qnx + ctx)``: when ports meet this construct,
              how often do they change it?

A common identifier such as ``NULL`` is on removed lines in many ports (high
support) but on far more untouched lines (low confidence); ``epoll_wait`` is
rarely anywhere else than on a changed line (high confidence).

The index that ships with the tool (``data/index.json``) holds only this
metadata plus links to the precedents.  No upstream source text is stored.
"""
from __future__ import annotations

import json
import os

from . import __version__
from .constructs import split_key

INDEX_FORMAT = 1
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
DEFAULT_INDEX = os.path.join(DATA_DIR, "index.json")

# Defaults of ``scan``.  Chosen from the leave-one-project-out grid printed by
# ``portcedent eval``: constructs that only two ports changed flag about as many
# untouched lines as changed ones, so the default asks for three.
DEFAULT_MIN_PORTS = 3
DEFAULT_MIN_CONFIDENCE = 0.5

# What the shipped index keeps: every construct that at least one port changed
# (``lookup`` shows single precedents too; ``scan`` can be loosened on the
# command line), except names that are almost always left alone.
SHIP_MIN_PORTS = 1
SHIP_MIN_CONFIDENCE = 0.2
REFS_PER_PROJECT = 1
MAX_REFS = 8
MAX_ALTS = 6
MAX_QREFS = 3

_KIND_ORDER = {"guarded_out": 0, "replaced": 1, "defined_for_qnx": 2, "cond_excluded": 3,
               "cond_extended": 4, "cond_branch_added": 5, "removed": 6, "cond_changed": 7,
               "cond_removed": 8}


def key_stats(per_project, exclude=None):
    """``(support, seen, confidence)`` from ``{project: [chg, qnx, ctx]}``."""
    support = seen = 0
    total = 0.0
    for project, (chg, qnx, ctx) in per_project.items():
        if project == exclude:
            continue
        n = chg + qnx + ctx
        if not n:
            continue
        seen += 1
        if chg:
            support += 1
        total += chg / float(n)
    return support, seen, (total / seen if seen else 0.0)


# Kinds of change that count as "a port changed this construct".  For the
# macros tested in ``#if`` lines only edits that involve QNX count: a deleted or
# rewritten test without a QNX branch is not a statement about the platform.
_WEAK_COND_KINDS = frozenset(["cond_removed", "cond_changed"])

# Hunks with at least this many constructs are compared across projects to
# find vendored copies of the same code (ggml inside whisper.cpp, ...).
MIN_SHARED_KEYS = 4


def _signature(f, h):
    return (tuple(sorted(h["chg"].items())), tuple(h["qnx"]), tuple(h["ctx"]))


def unique_hunks(store):
    """Yield ``(project, file, hunk)`` once per distinct change.

    The same change is often present several times: in several QNX branches
    of one fork, in patches for several versions of one project, and in
    copies of a library vendored into other projects.  Counting those as
    independent ports would inflate every number, so

    * inside one project a hunk with the same file path and the same
      constructs (changed, QNX side, untouched) is used once;
    * across projects a hunk with the same file *name* and the same constructs
      (at least ``MIN_SHARED_KEYS`` of them) is used once, under the
      alphabetically first project.
    """
    owners = {}
    for f in store["files"]:
        base = f["f"].rsplit("/", 1)[-1]
        for h in f["h"]:
            sig = _signature(f, h)
            if len(sig[0]) + len(sig[1]) + len(sig[2]) >= MIN_SHARED_KEYS:
                ident = (base,) + sig
                cur = owners.get(ident)
                if cur is None or f["p"] < cur:
                    owners[ident] = f["p"]
    seen = set()
    for f in store["files"]:
        base = f["f"].rsplit("/", 1)[-1]
        for h in f["h"]:
            sig = _signature(f, h)
            if len(sig[0]) + len(sig[1]) + len(sig[2]) >= MIN_SHARED_KEYS:
                ident = (base,) + sig
                if owners[ident] != f["p"]:
                    continue
            else:
                ident = (f["p"], f["f"]) + sig
            if ident in seen:
                continue
            seen.add(ident)
            yield f["p"], f, h


def counts_as_change(key, kind):
    return not (kind in _WEAK_COND_KINDS and key.startswith("cond:"))


# ----------------------------------------------------------------------
# the decision rule shared by ``scan`` and ``eval``
# ----------------------------------------------------------------------
TIER_A_KINDS = frozenset(["id", "inc", "cond", "lib", "flag", "def", "path"])
KEPT_LIMIT = 2


def tier_of(kind, support, seen, confidence, gap, min_ports, min_confidence):
    """Tier of one construct, or ``None`` when it is not reported.

    ``A``  precedent: at least ``min_ports`` independent ports changed it and
           the confidence is at least ``min_confidence``.
    ``B``  reference gap with a precedent: the name is in the Linux man-pages
           but not in the QNX 8.0 C Library Reference index, and at least one
           port changed it (and no more ports left it alone than changed it).
    ``C``  reference gap only: no port in the index changed it, and fewer
           than ``KEPT_LIMIT`` ports use it unchanged.

    ``gap`` is only meaningful for a called function (``kind == "call"``,
    with the statistics of the identifier) and for a header (``"inc"``).
    """
    if kind in TIER_A_KINDS and support >= min_ports and confidence >= min_confidence:
        return "A"
    if gap:
        kept = seen - support
        if support >= 1:
            return "B" if support >= kept else None
        if kept < KEPT_LIMIT:
            return "C"
    return None


class Aggregate(object):
    """Everything the evidence store says, grouped by construct key."""

    def __init__(self, store):
        self.store = store
        self.sources = store["sources"]
        self.counts = {}        # key -> {project: [chg, qnx, ctx]}
        self.kinds = {}         # key -> {change kind: set(projects)}
        self.alts = {}          # key -> {alt key: set(projects)}
        self.refs = {}          # key -> {project: [(score, source, path, l1, l2, kind)]}
        self.qrefs = {}         # key -> {project: (source, path, l1, l2)} QNX-side uses
        self.project_sources = {}
        self.project_hunks = {}
        self.hunks_total = sum(len(f["h"]) for f in store["files"])
        self.hunks_unique = 0
        for project, f, h in unique_hunks(store):
            self.hunks_unique += 1
            self.project_sources.setdefault(project, set()).add(f["s"])
            self.project_hunks[project] = self.project_hunks.get(project, 0) + 1
            is_patch = self.sources[f["s"]]["type"] == "patch"
            lines = h["pl"] if is_patch else h["n"]
            changed = h["chg"]
            nchanged = len(changed)
            for key, kind in changed.items():
                if not counts_as_change(key, kind):
                    self.counts.setdefault(key, {}).setdefault(project, [0, 0, 0])[2] += 1
                    continue
                self.counts.setdefault(key, {}).setdefault(project, [0, 0, 0])[0] += 1
                self.kinds.setdefault(key, {}).setdefault(kind, set()).add(project)
                if h["alts"]:
                    slot = self.alts.setdefault(key, {})
                    for alt in h["alts"]:
                        slot.setdefault(alt, set()).add(project)
                # focused, explicit hunks make the best precedents
                score = (0 if h["x"] else 1, min(nchanged, 99), _KIND_ORDER.get(kind, 9))
                self.refs.setdefault(key, {}).setdefault(project, []).append(
                    (score, f["s"], f["f"], lines[0], lines[1], kind))
            for key in h["qnx"]:
                self.counts.setdefault(key, {}).setdefault(project, [0, 0, 0])[1] += 1
                if key.startswith(("id:", "inc:")):
                    self.qrefs.setdefault(key, {}).setdefault(
                        project, (f["s"], f["f"], lines[0], lines[1]))
            for key in h["ctx"]:
                self.counts.setdefault(key, {}).setdefault(project, [0, 0, 0])[2] += 1

    def projects(self):
        return sorted(self.project_sources)

    def _alternatives(self, key, ref=None):
        """What ports put in place of ``key``: ``[[alt key, n projects]]``.

        Candidates are the constructs that appear on the lines a port added in
        the same hunk.  Kept: constructs of a comparable kind that at least
        two ports agree on, or (for identifiers) names that the QNX 8.0 C
        Library Reference index lists.
        """
        kind = split_key(key)[0]
        family = {"id": ("id", "inc"), "inc": ("inc",), "lib": ("lib",), "flag": ("flag", "def"),
                  "def": ("def", "flag"), "path": ("path", "id")}.get(kind)
        if not family:
            return []
        out = []
        for alt, projects in self.alts.get(key, {}).items():
            akind, aname = split_key(alt)
            if akind not in family or alt == key or aname.endswith("/*"):
                continue
            n = len(projects)
            documented = bool(ref is not None and akind == "id" and ref.in_qnx_index(aname))
            if n >= 2 or documented:
                out.append((0 if n >= 2 else 1, -n, alt))
        out.sort()
        return [[alt, -n] for _rank, n, alt in out[:MAX_ALTS]]

    def stats(self, key, exclude=None):
        per = self.counts.get(key)
        if not per:
            return 0, 0, 0.0
        return key_stats(per, exclude)

    # ------------------------------------------------------------------
    def build_index(self, ref=None, min_ports=SHIP_MIN_PORTS, min_confidence=SHIP_MIN_CONFIDENCE):
        """The JSON-able index that ships with the tool.

        Kept: every construct that at least ``min_ports`` projects changed
        (with confidence >= ``min_confidence``), and, when the name lists
        ``ref`` are given, every reference-gap function or header that the
        mined ports show at all (so that a scan can say "changed by one port"
        or "left alone by N ports").
        """
        constructs = {}
        used_sources = set()
        gap_headers = ref.gap_headers() if ref is not None else {}
        for key, per in self.counts.items():
            kind, name = split_key(key)
            if kind in ("call", "bw"):
                continue
            support, seen, conf = key_stats(per)
            is_gap = False
            if ref is not None:
                is_gap = (kind == "id" and ref.is_gap(name)) or (kind == "inc" and name in gap_headers)
            if not is_gap and (support < min_ports or conf < min_confidence):
                continue
            changers = sorted(p for p, c in per.items() if c[0])
            kinds = dict((k, len(v)) for k, v in self.kinds.get(key, {}).items())
            entry = {"s": support, "n": seen, "c": round(conf, 3)}
            users = sum(1 for c in per.values() if c[1])
            if users:
                entry["u"] = users
            if support:
                entry["k"] = kinds
                entry["p"] = changers
                alts = self._alternatives(key, ref)
                if alts:
                    entry["a"] = alts
                refs = []
                by_project = self.refs.get(key, {})
                # one precedent per project, the projects with the most focused hunks first
                best = []
                for project in changers:
                    cands = sorted(by_project.get(project, []))
                    picked, seen_paths = [], set()
                    for cand in cands:
                        if cand[2] in seen_paths:
                            continue
                        seen_paths.add(cand[2])
                        picked.append(cand)
                        if len(picked) >= REFS_PER_PROJECT:
                            break
                    for cand in picked:
                        best.append((cand[0], project, cand))
                best.sort(key=lambda item: (item[0], item[1]))
                for _score, project, cand in best[:MAX_REFS]:
                    refs.append([cand[1], cand[2], cand[3], cand[4], cand[5]])
                    used_sources.add(cand[1])
                entry["r"] = refs
            if is_gap and users:
                qrefs = []
                for project in sorted(self.qrefs.get(key, {}))[:MAX_QREFS]:
                    cand = self.qrefs[key][project]
                    qrefs.append([cand[0], cand[1], cand[2], cand[3], "qnx_side"])
                    used_sources.add(cand[0])
                if qrefs:
                    entry["q"] = qrefs
            constructs[key] = entry
        # renumber the sources that are actually linked
        remap = {}
        sources = []
        for old in sorted(used_sources):
            remap[old] = len(sources)
            src = dict(self.sources[old])
            src.pop("restricted", None)
            sources.append(src)
        for entry in constructs.values():
            for link in entry.get("r", []) + entry.get("q", []):
                link[0] = remap[link[0]]
        projects = {}
        for project in self.projects():
            licenses = sorted(set(self.sources[s].get("license") or "" for s in self.project_sources[project]) - {""})
            upstream = sorted(set(self.sources[s].get("upstream") or "" for s in self.project_sources[project]) - {""})
            projects[project] = {"hunks": self.project_hunks[project],
                                 "sources": len(self.project_sources[project]),
                                 "license": licenses, "upstream": upstream}
        st = self.store.get("stats", {})
        return {
            "format": INDEX_FORMAT,
            "tool": "portcedent %s" % __version__,
            "generated": self.store.get("generated"),
            "target": "QNX 8.0",
            "note": ("Metadata mined from public ports in github.com/qnx-ports. "
                     "Not an official QNX or BlackBerry product. No upstream source text is stored."),
            "data": {
                "build_files": self.store.get("build_files"),
                "patch_files": st.get("patch_files"),
                "fork_comparisons": st.get("comparisons"),
                "forks_with_comparison": st.get("forks_with_comparison"),
                "hunks_used": st.get("hunks_used"),
                "hunks_distinct": self.hunks_unique,
                "projects": len(projects),
                "ship_min_ports": min_ports, "ship_min_confidence": min_confidence,
                "qnx_reference": ref.qnx_meta.get("source") if ref is not None else None,
                "linux_reference": ref.linux_meta.get("source") if ref is not None else None,
            },
            "sources": sources,
            "projects": projects,
            "constructs": dict(sorted(constructs.items())),
        }


# ----------------------------------------------------------------------
# reading the shipped index
# ----------------------------------------------------------------------
class Index(object):
    """Read-only view of ``index.json`` used by ``scan``."""

    def __init__(self, data):
        if data.get("format") != INDEX_FORMAT:
            raise ValueError("unsupported index format %r" % (data.get("format"),))
        self.data = data
        self.constructs = data["constructs"]
        self.sources = data["sources"]
        self.projects = data.get("projects", {})

    @classmethod
    def load(cls, path=None):
        with open(path or DEFAULT_INDEX, "r", encoding="utf-8") as fh:
            return cls(json.load(fh))

    def lookup(self, key, min_ports=DEFAULT_MIN_PORTS, min_confidence=DEFAULT_MIN_CONFIDENCE):
        """The index entry of ``key`` when it passes the thresholds, else ``None``."""
        entry = self.constructs.get(key)
        if entry is None or entry["s"] < min_ports or entry["c"] < min_confidence:
            return None
        return entry

    def get(self, key):
        return self.constructs.get(key)

    def permalink(self, ref):
        """URL of one precedent, pinned to a commit."""
        src = self.sources[ref[0]]
        return source_link(src, ref[1], ref[2], ref[3])

    def describe_source(self, ref):
        src = self.sources[ref[0]]
        if src["type"] == "fork":
            return "%s@%s" % (src["repo"], (src.get("head") or src.get("branch") or "")[:10])
        return "%s@%s" % (src["repo"], src["sha"][:10])


def _quote_path(path):
    out = []
    for ch in path:
        if ch.isalnum() or ch in "/-_.~+":
            out.append(ch)
        else:
            out.append("".join("%%%02X" % b for b in ch.encode("utf-8")))
    return "".join(out)


def source_link(src, path, first, last):
    """Permalink to lines of a precedent.

    Fork: the file in the QNX branch at the recorded head commit.
    Patch: the lines of the ``.patch`` file in ``qnx-ports/build-files``.
    """
    anchor = "#L%d" % first if first == last else "#L%d-L%d" % (first, last)
    if src["type"] == "fork":
        ref = src.get("head") or src.get("branch")
        return "https://github.com/%s/blob/%s/%s%s" % (src["repo"], ref, _quote_path(path), anchor)
    return "https://github.com/%s/blob/%s/%s%s" % (src["repo"], src["sha"], _quote_path(src["path"]), anchor)


def write_index(index, path=None):
    path = path or DEFAULT_INDEX
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(index, fh, separators=(",", ":"), sort_keys=False)
        fh.write("\n")
    return path


def kind_of(key):
    return split_key(key)[0]

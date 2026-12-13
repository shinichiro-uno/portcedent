# SPDX-License-Identifier: Apache-2.0
"""Scan a C/C++ source tree for constructs that real QNX ports had to change.

The scan is deliberately simple and explainable:

1. every C/C++ file is lexed (comments and strings are not code) and run
   through a small preprocessor model that knows which lines a QNX build would
   compile: code inside ``#ifdef __linux__`` or ``#ifndef __QNX__`` is not
   reported, and neither is a test in an ``#if`` chain that already names QNX;
2. every construct on a live line (identifier, called function, header,
   tested platform macro, path, link library, build flag) is looked up in the
   precedent index and in the two public name lists;
3. :func:`portcedent.index.tier_of` decides whether it is reported.

Nothing is compiled, and nothing from the scanned tree is executed.
"""
from __future__ import annotations

import fnmatch
import os
import re

from . import constructs, cpp
from .constructs import KIND_LABELS, display, split_key
from .evidence import KIND_PHRASES
from .fetch import file_kind
from .index import DEFAULT_MIN_CONFIDENCE, DEFAULT_MIN_PORTS, KEPT_LIMIT, tier_of

SKIP_DIRS = frozenset([".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", ".tox"])
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_EXCERPT = 160
TIER_ORDER = {"A": 0, "B": 1, "C": 2, None: 3}
TIER_NAMES = {"A": "precedent", "B": "reference gap + precedent", "C": "reference gap",
              None: "below the thresholds"}
GAP_CAVEAT = ("A missing index entry is a reason to check, not proof that QNX 8.0 lacks it.")

_DECL_PREFIX = re.compile(r"^[\w\s*&:<>,~\[\]]*$")
_NOT_DECL = re.compile(r"\b(?:return|else|case|default|goto|new|delete|throw|co_return|co_yield|"
                       r"sizeof|typedef|do)\b")


class Options(object):
    """Settings of one scan."""

    def __init__(self, min_ports=DEFAULT_MIN_PORTS, min_confidence=DEFAULT_MIN_CONFIDENCE,
                 reference_gap=True, exclude=()):
        self.min_ports = int(min_ports)
        self.min_confidence = float(min_confidence)
        self.reference_gap = bool(reference_gap)
        self.exclude = tuple(exclude)

    def as_dict(self):
        return {"min_ports": self.min_ports, "min_confidence": self.min_confidence,
                "reference_gap": self.reference_gap, "exclude": list(self.exclude)}


class Construct(object):
    """One reported construct with everything the index knows about it."""

    def __init__(self, key, tier, entry, gap, index, ref):
        self.key = key
        self.kind, self.name = split_key(key)
        self.display = display(key)
        self.tier = tier
        self.gap = bool(gap)
        entry = entry or {}
        self.ports = entry.get("s", 0)
        self.seen = entry.get("n", 0)
        self.confidence = entry.get("c", 0.0)
        self.kept = self.seen - self.ports
        self.qnx_users = entry.get("u", 0)
        self.projects = list(entry.get("p", ()))
        kinds = entry.get("k", {})
        self.changes = sorted(kinds.items(), key=lambda kv: (-kv[1], kv[0]))
        self.alternatives = [(display(alt), n) for alt, n in entry.get("a", ())
                             if _useful_alternative(alt, ref)]
        self.precedents = [_link(index, r) for r in entry.get("r", ())]
        self.qnx_side = [_link(index, r) for r in entry.get("q", ())]
        self.qnx_doc = None
        self.qnx_doc_kind = None
        self.linux_man = None
        if ref is not None and self.kind in ("id", "call"):
            doc = ref.qnx_doc(self.name)
            if doc:
                self.qnx_doc, self.qnx_doc_kind = doc
            self.linux_man = ref.linux_man_url(self.name)
        self.gap_functions = []
        if ref is not None and self.kind == "inc" and self.gap:
            self.gap_functions = sorted(ref.gap_headers().get(self.name, ()))[:8]
        self.occurrences = []       # [(file, line, column, excerpt)]
        self.level = "note"
        if tier == "A" and not (self.kind == "id" and self.qnx_doc):
            self.level = "warning"

    # -- text ------------------------------------------------------------
    @property
    def score(self):
        return self.ports * self.confidence

    @property
    def headline(self):
        if self.tier == "A" or (self.tier is None and self.ports and not self.gap):
            return "changed by %d QNX port%s" % (self.ports, "" if self.ports == 1 else "s")
        if self.ports:
            return "not in the QNX 8.0 library index; changed by %d port%s" % (
                self.ports, "" if self.ports == 1 else "s")
        return "not in the QNX 8.0 library index"

    def change_summary(self):
        """``"put behind a not-QNX guard (4 ports), replaced (2)"``"""
        parts = []
        for i, (kind, n) in enumerate(self.changes):
            phrase = KIND_PHRASES.get(kind, kind)
            parts.append("%s (%d port%s)" % (phrase, n, "" if n == 1 else "s") if i == 0
                         else "%s (%d)" % (phrase, n))
        return ", ".join(parts)

    def subject(self):
        """What a port touched when it changed this construct."""
        what = self.display
        return {
            "inc": "an #include of %s" % what,
            "cond": "an #if test of %s" % self.name,
            "lib": "a link line that names %s" % what,
            "flag": "a build line that passes %s" % what,
            "def": "a build line that defines %s" % what,
            "path": "code that uses the path %s" % what,
        }.get(self.kind, "code that uses %s" % what)

    @property
    def message(self):
        return self.describe()

    def describe(self, brief=False):
        """The finding in sentences.  ``brief`` leaves out the lists of changes and of
        alternatives, for a report that shows those separately."""
        what = self.display
        out = []
        if self.gap:
            if self.kind == "inc":
                out.append("Every function that the Linux man-pages declare in %s is missing from "
                           "the QNX 8.0 C Library Reference index%s." % (
                               what, " (%s)" % ", ".join(self.gap_functions)
                               if self.gap_functions and not brief else ""))
            else:
                out.append("%s is documented in the Linux man-pages but has no entry in the QNX 8.0 "
                           "C Library Reference index." % what)
        if self.ports:
            who = "1 QNX port" if self.ports == 1 else "%d independent QNX ports" % self.ports
            if self.kind == "cond":
                out.append("%s edited %s so that QNX is handled (confidence %d%%); the #if chain "
                           "here does not mention QNX." % (who, self.subject(), round(self.confidence * 100)))
            else:
                out.append("%s changed %s (confidence %d%%)." % (who, self.subject(),
                                                                 round(self.confidence * 100)))
            summary = self.change_summary()
            if summary and not brief:
                out.append("What they did: %s." % summary)
        elif self.gap:
            if self.seen:
                out.append("No port in the index changed it; it appears unchanged in the changes of "
                           "%d port%s." % (self.seen, "" if self.seen == 1 else "s"))
            else:
                out.append("It does not appear in the mined port changes.")
        if self.gap and self.qnx_users:
            out.append("%d port%s it in QNX-only code, so an implementation may exist outside the "
                       "C library reference." % (self.qnx_users, " uses" if self.qnx_users == 1 else "s use"))
        if self.alternatives and not brief:
            out.append("Seen in its place: %s." % ", ".join(
                "%s (%d)" % (alt, n) for alt, n in self.alternatives[:4]))
        if self.qnx_doc and self.kind in ("id", "call") and not self.gap:
            if self.qnx_doc_kind == "libref":
                out.append("The QNX 8.0 C Library Reference has an entry for %s, so compare its "
                           "behaviour with what this code expects." % self.name)
            else:
                out.append("The QNX 8.0 C Library Reference lists %s as described elsewhere." % self.name)
        if self.gap:
            out.append(GAP_CAVEAT)
        return " ".join(out)

    def as_dict(self):
        return {
            "key": self.key, "kind": self.kind, "kind_label": KIND_LABELS.get(self.kind, self.kind),
            "name": self.name, "display": self.display, "tier": self.tier,
            "tier_name": TIER_NAMES.get(self.tier), "level": self.level, "headline": self.headline,
            "ports": self.ports, "seen_in_ports": self.seen, "kept_by_ports": self.kept,
            "confidence": self.confidence, "reference_gap": self.gap,
            "qnx_side_users": self.qnx_users, "projects": self.projects,
            "changes": [{"kind": k, "phrase": KIND_PHRASES.get(k, k), "ports": n} for k, n in self.changes],
            "alternatives": [{"construct": a, "ports": n} for a, n in self.alternatives],
            "precedents": self.precedents, "qnx_side": self.qnx_side,
            "qnx_doc": self.qnx_doc, "qnx_doc_kind": self.qnx_doc_kind, "linux_man": self.linux_man,
            "message": self.message,
            "occurrences": [{"file": f, "line": ln, "column": col, "text": text}
                            for f, ln, col, text in self.occurrences],
        }


def _link(index, ref):
    src = index.sources[ref[0]]
    return {"project": src.get("project"), "repo": src.get("repo"), "path": ref[1],
            "lines": [ref[2], ref[3]], "change": ref[4],
            "change_phrase": KIND_PHRASES.get(ref[4], "used on the QNX side" if ref[4] == "qnx_side" else ref[4]),
            "source": index.describe_source(ref), "url": index.permalink(ref),
            "via": "patch" if src["type"] == "patch" else "fork",
            "license": _license(src.get("license"))}


def _useful_alternative(key, ref):
    """Whether a name that ports put in place of a construct is worth showing.

    The index lists every identifier that turns up on the QNX side of such a
    change, which includes local variable names.  A plain lower-case word is
    shown only when one of the two name lists knows it as a function.
    """
    kind, name = split_key(key)
    if kind not in ("id", "call"):
        return True
    if name != name.lower() or "_" in name.strip("_"):
        return True
    return ref is not None and (ref.in_qnx_index(name) or ref.linux_man(name) is not None)


def _license(spdx):
    """SPDX id GitHub detected for the upstream fork, or ``None``."""
    return spdx if spdx and spdx not in ("NOASSERTION", "NONE", "Other") else None


class ScanResult(object):
    """Everything one scan found; the report writers work from this."""

    def __init__(self, root, options, index, shown_root=None):
        self.root = root                        # absolute path
        self.shown_root = shown_root or root    # as the user named it; this goes into reports
        self.options = options
        self.index_info = {
            "generated": index.data.get("generated"), "target": index.data.get("target"),
            "projects": len(index.projects), "constructs": len(index.constructs),
            "data": index.data.get("data", {})}
        self.files = []             # [{"path", "kind", "lines", "findings"}]
        self.skipped = []           # [{"path", "reason"}]
        self.constructs = []        # [Construct], reported ones first, best first
        self.handled = {"excluded_for_qnx": 0, "qnx_aware_tests": 0, "qnx_only_lines": 0,
                        "defined_in_tree": 0}

    def reported(self, include_weak=False):
        return [c for c in self.constructs if c.tier is not None or include_weak]

    def summary(self):
        rep = self.reported()
        by_tier = {"A": 0, "B": 0, "C": 0}
        con_tier = {"A": 0, "B": 0, "C": 0}
        files = set()
        warnings = notes = 0
        for c in rep:
            by_tier[c.tier] += len(c.occurrences)
            con_tier[c.tier] += 1
            for occ in c.occurrences:
                files.add(occ[0])
            if c.level == "warning":
                warnings += len(c.occurrences)
            else:
                notes += len(c.occurrences)
        weak = [c for c in self.constructs if c.tier is None]
        return {
            "files_scanned": len(self.files),
            "c_files": sum(1 for f in self.files if f["kind"] == "c"),
            "build_files": sum(1 for f in self.files if f["kind"] == "build"),
            "lines": sum(f["lines"] for f in self.files),
            "findings": sum(by_tier.values()), "constructs": len(rep),
            "warnings": warnings, "notes": notes,
            "findings_by_tier": by_tier, "constructs_by_tier": con_tier,
            "files_with_findings": len(files),
            "below_thresholds": {"constructs": len(weak),
                                 "findings": sum(len(c.occurrences) for c in weak)},
            "already_handled": dict(self.handled),
            "files_skipped": len(self.skipped),
        }

    def as_dict(self, include_weak=False):
        from . import __version__
        return {
            "tool": {"name": "portcedent", "version": __version__,
                     "note": "Independent, unofficial tool. Not a QNX or BlackBerry product."},
            "target": "QNX 8.0",
            "root": self.shown_root,
            "options": self.options.as_dict(),
            "index": self.index_info,
            "summary": self.summary(),
            "constructs": [c.as_dict() for c in self.reported(include_weak)],
            "files": self.files,
            "skipped": self.skipped,
        }


# ----------------------------------------------------------------------
def iter_files(paths, exclude=()):
    """Yield ``(absolute path, path relative to the common root, kind)``."""
    absolute = [os.path.abspath(p) for p in paths]
    if len(absolute) == 1:
        root = absolute[0] if os.path.isdir(absolute[0]) else os.path.dirname(absolute[0])
    else:
        root = os.path.commonpath(absolute)
        if not os.path.isdir(root):
            root = os.path.dirname(root)
    seen = set()

    def excluded(rel):
        for pattern in exclude:
            if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(os.path.basename(rel), pattern):
                return True
            if any(fnmatch.fnmatch(part, pattern) for part in rel.split("/")):
                return True
        return False

    for top in absolute:
        if os.path.isfile(top):
            walk = [(os.path.dirname(top), [], [os.path.basename(top)])]
        else:
            walk = os.walk(top)
        for dirpath, dirnames, filenames in walk:
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
            for name in sorted(filenames):
                path = os.path.join(dirpath, name)
                if path in seen:
                    continue
                seen.add(path)
                kind = file_kind(name)
                if kind is None:
                    continue
                rel = os.path.relpath(path, root).replace(os.sep, "/")
                if excluded(rel):
                    continue
                yield path, rel, kind
    return


def scan_root(paths):
    absolute = [os.path.abspath(p) for p in paths]
    if len(absolute) == 1:
        return absolute[0] if os.path.isdir(absolute[0]) else os.path.dirname(absolute[0])
    root = os.path.commonpath(absolute)
    return root if os.path.isdir(root) else os.path.dirname(root)


def shown_root(paths):
    """The scanned root as the user named it (reports must not leak home directories)."""
    if len(paths) == 1 and os.path.isdir(paths[0]):
        return os.path.normpath(paths[0]).replace(os.sep, "/")
    root = scan_root(paths)
    try:
        rel = os.path.relpath(root)
    except ValueError:                  # another drive on Windows
        return root.replace(os.sep, "/")
    if rel == os.pardir or rel.startswith(os.pardir + os.sep):
        return root.replace(os.sep, "/")
    return rel.replace(os.sep, "/")


def _excerpt(text):
    text = text.replace("\t", "    ").strip()
    if len(text) > MAX_EXCERPT:
        text = text[:MAX_EXCERPT - 1] + "…"
    return text


def declared_name(raw, lex):
    """Name of the function this line declares or defines, or ``None``.

    A heuristic, used only to keep the tree's own functions out of the report:
    the first identifier followed by ``(`` counts when everything before it
    looks like a return type (``static int error(...)``), or when it starts
    the line and the line is not a statement (GNU style definitions).
    """
    if lex.directive is not None or not lex.calls:
        return None
    for name, col in lex.idents:
        if name in lex.calls:
            prefix = raw[:col]
            stripped = prefix.strip()
            if not _DECL_PREFIX.match(prefix) or _NOT_DECL.search(prefix):
                return None
            if stripped.endswith(":") and not stripped.endswith("::"):
                return None
            if stripped:
                return name
            if col == 0 and not raw.rstrip().endswith(";"):
                return name
            return None
    return None


class Scanner(object):
    def __init__(self, index, ref=None, options=None):
        self.index = index
        self.ref = ref if (ref is not None and ref.available()) else None
        self.options = options or Options()
        self._verdicts = {}

    # -- one construct -----------------------------------------------------
    def judge(self, key):
        """``(tier, entry, gap)`` when ``key`` is worth recording, else ``None``.

        ``tier`` is ``None`` for constructs below the thresholds that the
        HTML report and ``--all`` can still show.
        """
        hit = self._verdicts.get(key, 0)
        if hit != 0:
            return hit
        opt = self.options
        kind, name = split_key(key)
        verdict = None
        if kind == "call":
            if self.ref is not None and opt.reference_gap and self.ref.is_gap(name):
                entry = self.index.get("id:" + name)
                s, n, c = _stats(entry)
                if not (s >= opt.min_ports and c >= opt.min_confidence):    # else "id:" reports it
                    verdict = (tier_of("call", s, n, c, True, opt.min_ports, opt.min_confidence),
                               entry, True)
        elif kind == "inc":
            entry = self.index.get(key)
            gap = bool(self.ref is not None and opt.reference_gap and self.ref.gap_header(name))
            if entry is not None or gap:
                s, n, c = _stats(entry)
                tier = tier_of("inc", s, n, c, gap, opt.min_ports, opt.min_confidence)
                if tier is not None or gap or s >= 2:
                    verdict = (tier, entry, gap)
        elif kind != "bw":
            entry = self.index.get(key)
            if entry is not None:
                s, n, c = _stats(entry)
                tier = tier_of(kind, s, n, c, False, opt.min_ports, opt.min_confidence)
                if tier is not None or s >= 2:
                    verdict = (tier, entry, False)
        self._verdicts[key] = verdict
        return verdict

    # -- one file ----------------------------------------------------------
    def _read(self, path):
        try:
            size = os.path.getsize(path)
            if size > MAX_FILE_BYTES:
                return None, "larger than %d MiB" % (MAX_FILE_BYTES // (1024 * 1024))
            with open(path, "rb") as fh:
                raw = fh.read()
        except OSError as exc:
            return None, "cannot read: %s" % (exc.strerror or exc)
        if b"\0" in raw[:8192]:
            return None, "binary"
        return raw.decode("utf-8", "replace"), None

    def _select(self, cands):
        """Keep the most specific construct of each family on one line."""
        keys = dict(cands)
        out = []
        includes = [k for k in keys if k.startswith("inc:")]
        if includes:
            exact = [k for k in includes if not k.endswith("/*")]
            dirs = sorted((k for k in includes if k.endswith("/*")), key=len, reverse=True)
            ranked = exact + dirs
            pick = None
            for k in ranked:
                if keys[k][0] is not None:
                    pick = k
                    break
            if pick is None:
                pick = ranked[0]
            out.append((pick, keys[pick]))
        paths = sorted((k for k in keys if k.startswith("path:")), key=len, reverse=True)
        if paths:
            pick = None
            for k in paths:
                if keys[k][0] is not None:
                    pick = k
                    break
            out.append((pick or paths[0], keys[pick or paths[0]]))
        for k, v in cands:
            if k.startswith(("inc:", "path:")):
                continue
            if k.startswith("call:") and ("id:" + k[5:]) in keys and keys["id:" + k[5:]][0] is not None:
                continue
            if k.startswith("id:") and keys[k][0] is None and ("call:" + k[3:]) in keys:
                continue
            out.append((k, v))
        return out

    def scan(self, paths):
        opt = self.options
        result = ScanResult(scan_root(paths), opt, self.index, shown_root(paths))
        occurrences = {}        # key -> [(file, line, column, excerpt)]
        verdict_of = {}
        defined = set()         # macros and functions the tree itself defines
        tree_files = set()
        local_includes = []     # (key, file, header) for the tree-header check
        for path, rel, kind in iter_files(paths, opt.exclude):
            tree_files.add(rel)
            text, why = self._read(path)
            if text is None:
                result.skipped.append({"path": rel, "reason": why})
                continue
            lines = [ln.rstrip("\r") for ln in text.split("\n")]
            if lines and lines[-1] == "":
                lines.pop()
            nfound = 0
            if kind == "c":
                infos = cpp.annotate(lines, in_comment=False)
                rows = ((i, info.state, constructs.c_line_keys(info), info) for i, info in enumerate(infos))
            else:
                rows = ((i, src.state, src.keys, None) for i, src in enumerate(constructs.build_lines(lines)))
            for i, state, keys, info in rows:
                if info is not None and state != cpp.OFF:
                    for name in constructs.defined_names(info):
                        defined.add(name)
                    name = declared_name(lines[i], info.lex)
                    if name:
                        defined.add(name)
                if not keys:
                    continue
                cands = []
                for key in keys:
                    verdict = self.judge(key)
                    if verdict is not None:
                        cands.append((key, verdict))
                if not cands:
                    continue
                live = [c for c in cands if c[1][0] is not None]
                if info is not None and info.is_cond_directive:
                    if info.chain is not None and info.chain.qnx_aware:
                        result.handled["qnx_aware_tests"] += 1 if live else 0
                        continue
                if state == cpp.OFF:
                    result.handled["excluded_for_qnx"] += len(live)
                    continue
                if state == cpp.QNX:
                    result.handled["qnx_only_lines"] += 1 if live else 0
                    continue
                raw = lines[i]
                for key, verdict in self._select(cands):
                    kind_, name = split_key(key)
                    col = _column(raw, kind_, name, info)
                    if kind_ == "inc" and info is not None:
                        local_includes.append((key, rel, name, (info.lex.dargs or "").startswith('"'),
                                               len(occurrences.get(key, ()))))
                    occurrences.setdefault(key, []).append((rel, i + 1, col, _excerpt(raw)))
                    verdict_of[key] = verdict
                    if verdict[0] is not None:
                        nfound += 1
            result.files.append({"path": rel, "kind": kind, "lines": len(lines), "findings": nfound})

        # ---- the tree's own names and headers are not findings ----------------
        drop = {}
        for key, rel, header, quoted, pos in local_includes:
            if _tree_has_header(tree_files, rel, header, quoted):
                drop.setdefault(key, set()).add(pos)
        for key in list(occurrences):
            kind, name = split_key(key)
            occs = occurrences[key]
            if kind in ("id", "call") and name in defined:
                if verdict_of[key][0] is not None:
                    result.handled["defined_in_tree"] += len(occs)
                del occurrences[key]
                continue
            if key in drop:
                occs = [o for n, o in enumerate(occs) if n not in drop[key]]
                if not occs:
                    del occurrences[key]
                    continue
                occurrences[key] = occs
        found_per_file = {}
        for key, occs in occurrences.items():
            tier, entry, gap = verdict_of[key]
            con = Construct(key, tier, entry, gap, self.index, self.ref)
            con.occurrences = sorted(occs)
            result.constructs.append(con)
            if tier is not None:
                for occ in occs:
                    found_per_file[occ[0]] = found_per_file.get(occ[0], 0) + 1
        for f in result.files:
            f["findings"] = found_per_file.get(f["path"], 0)
        result.constructs.sort(key=lambda c: (TIER_ORDER[c.tier], -c.score, -len(c.occurrences), c.name, c.kind))
        return result


def _stats(entry):
    if entry is None:
        return 0, 0, 0.0
    return entry["s"], entry["n"], entry["c"]


def _column(raw, kind, name, info):
    if kind in ("id", "call") and info is not None:
        for ident, col in info.lex.idents:
            if ident == name:
                return col + 1
    needle = name[:-2] if name.endswith("/*") else name
    pos = raw.find(needle)
    return pos + 1 if pos >= 0 else 1


def _tree_has_header(tree_files, including, header, quoted):
    """Is ``header`` a file of the scanned tree (so not a system header)?"""
    if header.endswith("/*"):
        return False
    if quoted:
        here = os.path.dirname(including)
        cand = os.path.normpath(os.path.join(here, header)).replace(os.sep, "/")
        if cand in tree_files:
            return True
    suffix = "/" + header
    for rel in tree_files:
        if rel == header or rel.endswith(suffix):
            return True
    return False


# ----------------------------------------------------------------------
def lookup(index, ref, name):
    """Everything the index and the name lists know about ``name``.

    Accepts a bare name (``epoll_wait``, ``sys/epoll.h``, ``__linux__``,
    ``-lrt``) or a full key (``inc:sys/epoll.h``).  Returns ``[Construct]``.
    """
    ref = ref if (ref is not None and ref.available()) else None
    name = name.strip()
    if name.startswith("<") and name.endswith(">"):
        name = name[1:-1]
    if name.endswith("()"):
        name = name[:-2]
    keys = []
    if ":" in name and name.split(":", 1)[0] in KIND_LABELS:
        keys.append(name)
    else:
        if name.startswith("-l") and len(name) > 2:
            keys.append("lib:" + name[2:])
        if name.startswith("-D") and len(name) > 2:
            keys.append("def:" + name[2:])
        for kind in ("id", "inc", "cond", "lib", "flag", "def", "path"):
            keys.append("%s:%s" % (kind, name))
    out = []
    for key in keys:
        kind, bare = split_key(key)
        entry = index.get(key)
        gap = False
        if ref is not None:
            gap = (kind == "id" and ref.is_gap(bare)) or (kind == "inc" and ref.gap_header(bare))
        if entry is None and not gap:
            if not (kind == "id" and ref is not None and (ref.qnx_doc(bare) or ref.linux_man(bare))):
                continue
        s, n, c = _stats(entry)
        tier = tier_of("call" if (kind == "id" and gap) else kind, s, n, c, gap,
                       DEFAULT_MIN_PORTS, DEFAULT_MIN_CONFIDENCE)
        if kind == "id" and s >= DEFAULT_MIN_PORTS and c >= DEFAULT_MIN_CONFIDENCE:
            tier = "A"
        out.append(Construct(key, tier, entry, gap, index, ref))
    return out

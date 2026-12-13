# SPDX-License-Identifier: Apache-2.0
"""What did a port do to the constructs in one diff hunk?

For every hunk both sides are analysed: the *pre-image* (context + removed
lines, i.e. the upstream code) and the *post-image* (context + added lines,
i.e. the code as it is built for QNX).  Comparing the two tells, for every
construct key:

``guarded_out``        still in the file, but now in a branch that a QNX build
                       does not compile (``#ifndef __QNX__``, ``#else`` of a
                       QNX test, ``if(NOT QNX)`` ...)
``replaced``           removed, and other code was put in its place
``removed``            removed without replacement
``defined_for_qnx``    the port ``#define``s the name itself in QNX-only code
                       (a shim for something the platform headers lack)
``cond_extended``      a platform test was rewritten so that QNX takes the branch
``cond_excluded``      a platform test was rewritten so that QNX skips the branch
``cond_branch_added``  a QNX branch was added to an existing ``#if`` chain
``cond_removed`` / ``cond_changed``  other edits of a platform test

A construct only counts as changed when it does not survive anywhere else in
the QNX build of the same hunk and is not re-added in live code elsewhere in
the same file diff (moved code is not a change).

Constructs on lines that the port added for QNX, or that it enabled for QNX,
are recorded as *QNX side*; constructs on untouched live lines as *context*.
Those two are the evidence that a construct is fine on QNX.
"""
from __future__ import annotations

import re

from .constructs import analyse_lines, ON, OFF, QNX

CHANGE_KINDS = ("guarded_out", "replaced", "removed", "defined_for_qnx", "cond_extended",
                "cond_excluded", "cond_branch_added", "cond_removed", "cond_changed")

KIND_PHRASES = {
    "guarded_out": "put behind a not-QNX guard",
    "replaced": "replaced",
    "removed": "removed",
    "defined_for_qnx": "defined by the port itself for QNX",
    "cond_extended": "platform test extended so QNX takes this branch",
    "cond_excluded": "platform test changed so QNX skips this branch",
    "cond_branch_added": "QNX branch added to this #if chain",
    "cond_removed": "platform test removed",
    "cond_changed": "platform test rewritten",
}

QNX_TEXT = re.compile(r"qnx|__NTO|_NTO_|neutrino", re.I)
_ALT_KINDS = ("id:", "inc:", "lib:", "flag:", "def:", "path:")


class HunkEvidence(object):
    __slots__ = ("old_start", "old_end", "new_start", "new_end", "patch_line", "patch_end",
                 "changed", "qnx", "ctx", "alts", "explicit", "sites", "quiet", "touched",
                 "changed_lines", "new_first", "new_last", "off_first", "off_last")

    def __init__(self, hunk):
        self.old_start = hunk.old_start
        self.old_end = hunk.old_start + max(hunk.old_len, 1) - 1
        self.new_start = hunk.new_start
        self.new_end = hunk.new_start + max(hunk.new_len, 1) - 1
        self.patch_line = hunk.patch_line
        self.patch_end = hunk.patch_end
        self.changed = {}       # key -> change kind
        self.qnx = set()        # keys seen on the QNX side
        self.ctx = set()        # keys on untouched live lines
        self.alts = set()       # keys the port introduced in this hunk
        self.explicit = False   # an added line names QNX, or a line changed state for QNX
        self.sites = []         # [(old_first, old_last, [keys], [changed keys])]
        self.quiet = []         # [(old_lineno, [keys])] live lines the port left alone
        self.changed_lines = [] # [(old_lineno, site number, [keys])] lines the port changed
        self.touched = []       # old line numbers changed, guarded or next to an insertion
        # where the edit sits: lines of the new file, and offsets into the hunk body
        self.new_first, self.new_last = self.new_start, self.new_end
        self.off_first, self.off_last = 0, max(len(hunk.lines) - 1, 0)

    def as_dict(self):
        return {
            "o": [self.old_start, self.old_end], "n": [self.new_first, self.new_last],
            "pl": [self.patch_line + 1 + self.off_first, self.patch_line + 1 + self.off_last],
            "chg": dict(sorted(self.changed.items())), "qnx": sorted(self.qnx),
            "ctx": sorted(self.ctx), "alts": sorted(self.alts), "x": self.explicit,
            "sites": [[a, b, k, c] for a, b, k, c in self.sites],
            "quiet": [[a, k] for a, k in self.quiet], "touched": self.touched,
            "cl": [[a, n, k] for a, n, k in self.changed_lines],
        }


def analyse_file(kind, hunks):
    """Analyse all hunks of one file diff; returns ``[HunkEvidence]``."""
    prepared = []
    add_live, add_off = set(), set()
    for hunk in hunks:
        seq = list(hunk.numbered())
        pre_i = [i for i, item in enumerate(seq) if item[0] != "+"]
        post_i = [i for i, item in enumerate(seq) if item[0] != "-"]
        pre = analyse_lines(kind, [seq[i][1] for i in pre_i])
        post = analyse_lines(kind, [seq[i][1] for i in post_i])
        pre_of = dict(zip(pre_i, pre))
        post_of = dict(zip(post_i, post))
        prepared.append((hunk, seq, pre_of, post_of, post_i))
        for i, item in enumerate(seq):
            if item[0] == "+":
                line = post_of[i]
                if kind == "c" and line.is_cond:
                    continue
                if line.state == OFF:
                    add_off.update(line.keys)
                else:
                    add_live.update(line.keys)

    out = []
    for hunk, seq, pre_of, post_of, post_i in prepared:
        ev = HunkEvidence(hunk)
        changed = {}
        cond_changed = {}
        survivors, enabled, added_live, pre_all = set(), set(), set(), set()
        shims = set()
        role = {}                 # seq index -> "chg" | "grd" | "ctx"
        special_cond = kind == "c"

        # ---- context and added lines ---------------------------------
        for i, (tag, text, _old, _new) in enumerate(seq):
            if tag == " ":
                a, b = pre_of[i], post_of[i]
                pre_all |= a.keys
                if special_cond and (a.is_cond or b.is_cond):
                    if a.state != OFF and b.state != OFF:
                        survivors |= a.keys
                        if a.is_cond:
                            role[i] = "ctx"     # a test the port left alone (so far)
                    continue
                if a.state != OFF and b.state == OFF:
                    for key in a.keys:
                        changed.setdefault(key, "guarded_out")
                    role[i] = "grd"
                    ev.explicit = True
                elif a.state == OFF and b.state != OFF:
                    enabled |= b.keys
                    ev.explicit = True
                elif a.state != OFF:
                    survivors |= a.keys
                    role[i] = "ctx"
            elif tag == "+":
                b = post_of[i]
                if b.state != OFF and not (special_cond and b.is_cond):
                    added_live |= b.keys
                if b.state == QNX and b.defines:
                    shims.update("id:" + name for name in b.defines)
                if QNX_TEXT.search(text):
                    ev.explicit = True

        # ---- change blocks (runs of removed / added lines) ----------------
        i = 0
        n = len(seq)
        while i < n:
            if seq[i][0] == " ":
                i += 1
                continue
            j = i
            while j < n and seq[j][0] != " ":
                j += 1
            removed = [k for k in range(i, j) if seq[k][0] == "-"]
            added = [k for k in range(i, j) if seq[k][0] == "+"]
            block_new = set()
            for k in added:
                b = post_of[k]
                if b.state != OFF and not (special_cond and b.is_cond):
                    block_new |= b.keys
            added_conds = [k for k in added
                           if special_cond and post_of[k].is_cond and post_of[k].cond is not None]
            block_has_qnx_cond = any(post_of[k].cond.qnx for k in added_conds)
            used = set()
            for k in removed:
                a = pre_of[k]
                pre_all |= a.keys
                if a.state == OFF:
                    continue
                if special_cond and a.is_cond:
                    if not a.keys:
                        continue
                    role[k] = "chg"
                    # the rewritten test: prefer one that still names the same macros
                    pick = None
                    for c in added_conds:
                        if c not in used and (post_of[c].keys & a.keys):
                            pick = c
                            break
                    if pick is None:
                        for c in added_conds:
                            if c not in used:
                                pick = c
                                break
                    if pick is None:
                        for key in a.keys:
                            cond_changed.setdefault(key, "cond_removed")
                        continue
                    used.add(pick)
                    b = post_of[pick]
                    if b.cond.qnx and b.cond.v is True:
                        for key in a.keys:
                            cond_changed[key] = "cond_extended"
                    elif b.cond.qnx and b.cond.v is False:
                        for key in a.keys:
                            cond_changed[key] = "cond_excluded"
                    elif block_has_qnx_cond:
                        for key in a.keys:
                            cond_changed.setdefault(key, "cond_branch_added")
                    else:
                        for key in a.keys - b.keys:
                            cond_changed.setdefault(key, "cond_changed")
                    continue
                if a.keys:
                    role[k] = "chg"
                for key in a.keys:
                    if key in add_off:
                        changed.setdefault(key, "guarded_out")
                    elif key in add_live:
                        continue
                    else:
                        changed.setdefault(key, "replaced" if (block_new - a.keys) else "removed")
            i = j

        # ---- QNX branches added to an existing #if chain -----------------
        if special_cond:
            for i, (tag, _text, _old, _new) in enumerate(seq):
                if tag != "+":
                    continue
                b = post_of[i]
                if not (b.is_cond and b.cond is not None and b.cond.qnx and b.chain is not None):
                    continue
                for (idx, _name, _args, _val, _idents) in b.chain.members:
                    si = post_i[idx]
                    if seq[si][0] != " ":
                        continue
                    other = post_of[si]
                    if other.keys and pre_of[si].state != OFF:
                        for key in other.keys:
                            cond_changed.setdefault(key, "cond_branch_added")
                        role[si] = "chg"

        # ---- moved or surviving constructs are not changes ----------------
        for key in list(changed):
            if key in survivors or key in add_live or key in added_live:
                del changed[key]
        changed.update(cond_changed)
        for key in shims:
            changed.setdefault(key, "defined_for_qnx")
        ev.changed = changed
        ev.qnx = (added_live | enabled) - set(changed)
        ev.ctx = survivors - set(changed) - ev.qnx
        ev.alts = set(k for k in added_live - pre_all if k.startswith(_ALT_KINDS))

        # ---- ground truth for the evaluation ------------------------------
        run = None
        prev_old = None
        for i, (tag, _text, old, _new) in enumerate(seq):
            if tag == "+":
                continue
            r = role.get(i)
            line = pre_of[i]
            keys = line.keys
            if line.is_cond and line.chain is not None and line.chain.qnx_aware:
                keys = frozenset()      # ``scan`` does not report tests of QNX-aware chains
            if r in ("chg", "grd"):
                if run is None:
                    run = [old, old, set(keys)]
                else:
                    run[1] = old
                    run[2] |= keys
                ev.touched.append(old)
                if keys:
                    ev.changed_lines.append((old, len(ev.sites), sorted(keys)))
            else:
                if run is not None:
                    if run[2]:
                        ev.sites.append((run[0], run[1], sorted(run[2]),
                                         sorted(k for k in run[2] if k in changed)))
                    run = None
                if r == "ctx" and keys:
                    ev.quiet.append((old, sorted(keys)))
            prev_old = old
        if run is not None and run[2]:
            ev.sites.append((run[0], run[1], sorted(run[2]),
                             sorted(k for k in run[2] if k in changed)))
        # insertion points: the old line that follows a run of added lines
        old_cursor = hunk.old_start
        pending = False
        for tag, _text, old, _new in seq:
            if tag == "+":
                pending = True
                continue
            if pending:
                ev.touched.append(old)
                pending = False
            old_cursor = old + 1
        if pending:
            ev.touched.append(old_cursor)
        ev.touched = sorted(set(t for t in ev.touched if t is not None))
        # extent of the edit (for permalinks)
        edited = [i for i, item in enumerate(seq) if item[0] != " "]
        if edited:
            ev.off_first, ev.off_last = edited[0], edited[-1]
            next_new = hunk.new_start
            lo = hi = None
            for tag, _text, _old, new in seq:
                if tag == "-":
                    here = next_new         # a deletion sits just before this new line
                else:
                    here = new
                    next_new = new + 1
                if tag != " ":
                    lo = here if lo is None else min(lo, here)
                    hi = here if hi is None else max(hi, here)
            ev.new_first, ev.new_last = lo, hi
        out.append(ev)
    return out

# SPDX-License-Identifier: Apache-2.0
"""Leave-one-project-out evaluation.

Question asked: *if a project had not been ported yet, would the precedents
from all the other ports have pointed at the lines its port really changed?*

Ground truth comes from the mined hunks themselves:

``changed line``  a line of the original (upstream) code that the port
                  removed, rewrote or fenced off for QNX, and that holds at
                  least one construct the scanner can see
``quiet line``    a line of original code in the same hunks that the port
                  left untouched (also holding at least one construct)
``site``          a run of adjacent changed lines

For every project ``P`` the statistics of every construct are recomputed
without ``P`` (and without the copies of ``P``'s hunks vendored elsewhere),
and the decision rule of ``scan`` (:func:`portcedent.index.tier_of`) is
applied to ``P``'s changed and quiet lines.

Reported:

``recall``      share of changed lines that are flagged.  *strict*: the
                flagged construct is one the port changed (it does not
                survive elsewhere in the hunk); *any*: any flagged construct
                on the line
``flag rate``   share of quiet lines that are flagged (a proxy for noise)
``lift``        recall(any) / flag rate

This is a statement about pointing at the right lines.  It says nothing about
whether following a precedent produces code that builds or runs on QNX;
nothing in this evaluation is compiled or executed.

The compact data file ``data/eval.json.gz`` holds construct names, counts
and line numbers only (no source text), so the numbers can be reproduced
offline.
"""
from __future__ import annotations

import gzip
import json
import os

from . import __version__
from .constructs import split_key
from .index import (DATA_DIR, DEFAULT_MIN_CONFIDENCE, DEFAULT_MIN_PORTS, KEPT_LIMIT, TIER_A_KINDS,
                    Aggregate, counts_as_change, tier_of, unique_hunks)

EVAL_FORMAT = 1
DEFAULT_EVAL = os.path.join(DATA_DIR, "eval.json.gz")
GRID_PORTS = (1, 2, 3, 4)
GRID_CONF = (0.0, 0.25, 0.5, 0.75, 1.0)
CATEGORIES = ("include", "conditional", "code", "build")


# ----------------------------------------------------------------------
# compact, source-free evaluation data
# ----------------------------------------------------------------------
def build_eval_data(store, ref):
    """Reduce the evidence store to what the evaluation needs."""
    agg = Aggregate(store)
    gap_headers = ref.gap_headers()
    keep = []
    for key, per in agg.counts.items():
        kind, name = split_key(key)
        if kind == "bw":
            continue
        if kind == "call":
            if ref.is_gap(name):
                keep.append(key)
            continue
        gap = (kind == "id" and ref.is_gap(name)) or (kind == "inc" and name in gap_headers)
        if gap or any(c[0] for c in per.values()):
            keep.append(key)
    keep.sort()
    key_id = dict((key, i) for i, key in enumerate(keep))
    projects = sorted(agg.projects())    # the projects that keep at least one distinct hunk
    pid = dict((p, i) for i, p in enumerate(projects))
    counts = []
    for key in keep:
        flat = []
        per = agg.counts[key]
        for project in sorted(per):
            flat.append(pid[project])
            flat.extend(per[project])
        counts.append(flat)
    hunks = []
    for project, f, h in unique_hunks(store):
        changed = sorted(key_id[k] for k, kind in h["chg"].items()
                         if k in key_id and counts_as_change(k, kind))
        lines, other_changed = [], 0
        for _old, site, keys in h["cl"]:
            ids = [key_id[k] for k in keys if k in key_id]
            cat = _category(f["k"], keys)
            if ids:
                lines.append([site, cat, ids])
            else:
                other_changed += 1
                lines.append([site, cat])
        quiet = []
        for _old, keys in h["quiet"]:
            ids = [key_id[k] for k in keys if k in key_id]
            cat = _category(f["k"], keys)
            quiet.append([cat, ids] if ids else [cat])
        if lines or quiet:
            hunks.append([pid[project], 1 if h["x"] else 0, changed, lines, quiet])
    st = store.get("stats", {})
    return {
        "format": EVAL_FORMAT,
        "tool": "portcedent %s" % __version__,
        "generated": store.get("generated"),
        "note": ("Evaluation data derived from public ports in github.com/qnx-ports: construct "
                 "names and counts only, no source text."),
        "build_files": store.get("build_files"),
        "stats": {"patch_files": st.get("patch_files"), "fork_comparisons": st.get("comparisons"),
                  "hunks_used": st.get("hunks_used"), "hunks_distinct": agg.hunks_unique},
        "projects": projects,
        "keys": keep,
        "counts": counts,
        "hunks": hunks,
    }


def _category(file_kind, keys):
    if file_kind != "c":
        return 3
    for key in keys:
        if key.startswith("inc:"):
            return 0
    for key in keys:
        if key.startswith("cond:"):
            return 1
    return 2


def write_eval_data(data, path=None):
    path = path or DEFAULT_EVAL
    os.makedirs(os.path.dirname(path), exist_ok=True)
    raw = json.dumps(data, separators=(",", ":")).encode("utf-8")
    # mtime=0 keeps the file byte-identical when the data did not change
    with open(path, "wb") as fh:
        with gzip.GzipFile(filename="", mode="wb", fileobj=fh, mtime=0) as gz:
            gz.write(raw)
    return path


def load_eval_data(path=None):
    with gzip.open(path or DEFAULT_EVAL, "rb") as fh:
        data = json.loads(fh.read().decode("utf-8"))
    if data.get("format") != EVAL_FORMAT:
        raise ValueError("unsupported evaluation data format %r" % (data.get("format"),))
    return data


# ----------------------------------------------------------------------
# the evaluation
# ----------------------------------------------------------------------
class _Counter(object):
    """Counts for one decision rule (one grid cell or one tier set)."""

    __slots__ = ("changed", "hit_any", "hit_strict", "quiet", "quiet_flag", "sites", "site_any",
                 "site_strict", "xchanged", "xhit_strict", "xhit_any", "xquiet", "xquiet_flag",
                 "cat_changed", "cat_hit", "cat_quiet", "cat_flag", "proj")

    def __init__(self):
        self.changed = self.hit_any = self.hit_strict = 0
        self.quiet = self.quiet_flag = 0
        self.sites = self.site_any = self.site_strict = 0
        self.xchanged = self.xhit_strict = self.xhit_any = self.xquiet = self.xquiet_flag = 0
        self.cat_changed = [0, 0, 0, 0]
        self.cat_hit = [0, 0, 0, 0]
        self.cat_quiet = [0, 0, 0, 0]
        self.cat_flag = [0, 0, 0, 0]
        self.proj = {}          # project -> [changed, hit_strict]

    def as_dict(self):
        def ratio(a, b):
            return round(a / float(b), 4) if b else None
        recall_any = ratio(self.hit_any, self.changed)
        rate = ratio(self.quiet_flag, self.quiet)
        lift = None
        if self.hit_any and self.quiet_flag:        # from the counts, not from the rounded rates
            lift = round((self.hit_any / float(self.changed)) / (self.quiet_flag / float(self.quiet)), 2)
        per_project = [h / float(c) for c, h in self.proj.values() if c]
        out = {
            "changed_lines": self.changed, "flagged_changed_strict": self.hit_strict,
            "flagged_changed_any": self.hit_any,
            "recall_strict": ratio(self.hit_strict, self.changed), "recall_any": recall_any,
            "quiet_lines": self.quiet, "flagged_quiet": self.quiet_flag, "flag_rate": rate,
            "lift": lift,
            "sites": self.sites, "site_recall_strict": ratio(self.site_strict, self.sites),
            "site_recall_any": ratio(self.site_any, self.sites),
            "explicit": {
                "changed_lines": self.xchanged, "recall_strict": ratio(self.xhit_strict, self.xchanged),
                "recall_any": ratio(self.xhit_any, self.xchanged),
                "quiet_lines": self.xquiet, "flag_rate": ratio(self.xquiet_flag, self.xquiet)},
            "projects_with_changed_lines": len(per_project),
            "projects_with_a_hit": sum(1 for r in per_project if r > 0),
            "macro_recall_strict": round(sum(per_project) / len(per_project), 4) if per_project else None,
            "by_category": {},
        }
        for i, name in enumerate(CATEGORIES):
            out["by_category"][name] = {
                "changed_lines": self.cat_changed[i],
                "recall_any": ratio(self.cat_hit[i], self.cat_changed[i]),
                "quiet_lines": self.cat_quiet[i], "flag_rate": ratio(self.cat_flag[i], self.cat_quiet[i])}
        return out


TIER_SETS = (("A", "A"), ("B", "B"), ("C", "C"), ("A+B", "AB"), ("A+B+C", "ABC"))


def evaluate(data, ref, min_ports=DEFAULT_MIN_PORTS, min_confidence=DEFAULT_MIN_CONFIDENCE,
             ports_grid=GRID_PORTS, conf_grid=GRID_CONF):
    """Run the leave-one-project-out evaluation; returns a JSON-able dict."""
    keys = data["keys"]
    parts = [split_key(k) for k in keys]
    nkeys = len(keys)
    gap_headers = ref.gap_headers() if ref is not None and ref.available() else {}
    id_of = dict((name, i) for i, (kind, name) in enumerate(parts) if kind == "id")
    # per key: which statistics to use, and whether the name is a reference gap
    stat_key = list(range(nkeys))
    gap = [False] * nkeys
    a_kind = [kind in TIER_A_KINDS for kind, _ in parts]
    for i, (kind, name) in enumerate(parts):
        if kind == "call":
            stat_key[i] = id_of.get(name, i)
            gap[i] = bool(ref is not None and ref.is_gap(name))
        elif kind == "inc":
            gap[i] = name in gap_headers
    per = []
    glob = []
    for flat in data["counts"]:
        d = {}
        support = seen = 0
        total = 0.0
        for j in range(0, len(flat), 4):
            chg, qnx, ctx = flat[j + 1], flat[j + 2], flat[j + 3]
            n = chg + qnx + ctx
            if not n:
                continue
            ratio = chg / float(n)
            d[flat[j]] = (1 if chg else 0, ratio)
            seen += 1
            support += 1 if chg else 0
            total += ratio
        per.append(d)
        glob.append((support, seen, total))

    def stats(k, project):
        support, seen, total = glob[k]
        mine = per[k].get(project)
        if mine is not None:
            support -= mine[0]
            seen -= 1
            total -= mine[1]
        return support, seen, (total / seen if seen else 0.0)

    cells = [(mp, mc) for mp in ports_grid for mc in conf_grid]
    grid = [_Counter() for _ in cells]
    tiers = dict((label, _Counter()) for label, _ in TIER_SETS)
    cache = {}

    def judge(k, project):
        """(grid mask of tier A, default tier) of key ``k`` with ``project`` held out."""
        hit = cache.get((k, project))
        if hit is not None:
            return hit
        kind = parts[k][0]
        support, seen, conf = stats(stat_key[k], project)
        mask = 0
        if a_kind[k]:
            for c, (mp, mc) in enumerate(cells):
                if support >= mp and conf >= mc:
                    mask |= 1 << c
        tier = tier_of(kind, support, seen, conf, gap[k], min_ports, min_confidence)
        if kind == "call" and tier is not None:
            # a called gap function that already passes as an identifier is tier A there
            if support >= min_ports and conf >= min_confidence:
                tier = None
        hit = (mask, tier)
        cache[(k, project)] = hit
        return hit

    ncells = len(cells)
    for project, explicit, changed, lines, quiet in data["hunks"]:
        changed = set(changed)
        site_mask_any, site_mask_strict = {}, {}
        site_tier_any, site_tier_strict = {}, {}
        for rec in lines:
            site, cat = rec[0], rec[1]
            ids = rec[2] if len(rec) > 2 else ()
            m_any = m_strict = 0
            t_any, t_strict = set(), set()
            for k in ids:
                mask, tier = judge(k, project)
                m_any |= mask
                if tier:
                    t_any.add(tier)
                if k in changed:
                    m_strict |= mask
                    if tier:
                        t_strict.add(tier)
            site_mask_any[site] = site_mask_any.get(site, 0) | m_any
            site_mask_strict[site] = site_mask_strict.get(site, 0) | m_strict
            site_tier_any.setdefault(site, set()).update(t_any)
            site_tier_strict.setdefault(site, set()).update(t_strict)
            for c in range(ncells):
                _count_changed(grid[c], project, explicit, cat, bool(m_any >> c & 1), bool(m_strict >> c & 1))
            for label, members in TIER_SETS:
                _count_changed(tiers[label], project, explicit, cat,
                               any(t in members for t in t_any), any(t in members for t in t_strict))
        for site in site_mask_any:
            for c in range(ncells):
                cnt = grid[c]
                cnt.sites += 1
                cnt.site_any += site_mask_any[site] >> c & 1
                cnt.site_strict += site_mask_strict[site] >> c & 1
            for label, members in TIER_SETS:
                cnt = tiers[label]
                cnt.sites += 1
                cnt.site_any += 1 if any(t in members for t in site_tier_any[site]) else 0
                cnt.site_strict += 1 if any(t in members for t in site_tier_strict[site]) else 0
        for rec in quiet:
            cat = rec[0]
            ids = rec[1] if len(rec) > 1 else ()
            m_any = 0
            t_any = set()
            for k in ids:
                mask, tier = judge(k, project)
                m_any |= mask
                if tier:
                    t_any.add(tier)
            for c in range(ncells):
                _count_quiet(grid[c], explicit, cat, bool(m_any >> c & 1))
            for label, members in TIER_SETS:
                _count_quiet(tiers[label], explicit, cat, any(t in members for t in t_any))

    out_grid = []
    for (mp, mc), cnt in zip(cells, grid):
        d = cnt.as_dict()
        out_grid.append({"min_ports": mp, "min_confidence": mc, "recall_strict": d["recall_strict"],
                         "recall_any": d["recall_any"], "flag_rate": d["flag_rate"], "lift": d["lift"],
                         "site_recall_strict": d["site_recall_strict"],
                         "flagged_changed_strict": d["flagged_changed_strict"],
                         "flagged_quiet": d["flagged_quiet"]})
    return {
        "tool": "portcedent %s" % __version__,
        "method": "leave-one-project-out over distinct hunks of public QNX ports",
        "data": {"generated": data.get("generated"), "build_files": data.get("build_files"),
                 "stats": data.get("stats"), "projects": len(data["projects"]),
                 "constructs": nkeys, "hunks": len(data["hunks"])},
        "settings": {"min_ports": min_ports, "min_confidence": min_confidence, "kept_limit": KEPT_LIMIT},
        "tiers": dict((label, tiers[label].as_dict()) for label, _ in TIER_SETS),
        "grid": out_grid,
    }


def _count_changed(cnt, project, explicit, cat, hit_any, hit_strict):
    cnt.changed += 1
    cnt.cat_changed[cat] += 1
    slot = cnt.proj.get(project)
    if slot is None:
        slot = cnt.proj[project] = [0, 0]
    slot[0] += 1
    if hit_any:
        cnt.hit_any += 1
        cnt.cat_hit[cat] += 1
    if hit_strict:
        cnt.hit_strict += 1
        slot[1] += 1
    if explicit:
        cnt.xchanged += 1
        cnt.xhit_any += 1 if hit_any else 0
        cnt.xhit_strict += 1 if hit_strict else 0


def _count_quiet(cnt, explicit, cat, flagged):
    cnt.quiet += 1
    cnt.cat_quiet[cat] += 1
    if flagged:
        cnt.quiet_flag += 1
        cnt.cat_flag[cat] += 1
    if explicit:
        cnt.xquiet += 1
        cnt.xquiet_flag += 1 if flagged else 0


# ----------------------------------------------------------------------
# text report
# ----------------------------------------------------------------------
def _pct(value):
    return "   n/a" if value is None else "%5.1f%%" % (100.0 * value)


def format_text(res):
    d = res["data"]
    st = d.get("stats") or {}
    lines = []
    add = lines.append
    add("portcedent eval: leave-one-project-out on real QNX ports")
    add("")
    add("data      %s projects, %s distinct hunks (of %s mined)" % (
        d["projects"], st.get("hunks_distinct"), st.get("hunks_used")))
    add("          from %s patch file%s and %s fork comparison%s" % (
        st.get("patch_files"), "" if st.get("patch_files") == 1 else "s",
        st.get("fork_comparisons"), "" if st.get("fork_comparisons") == 1 else "s"))
    any_tier = res["tiers"]["A+B+C"]
    add("truth     %d changed lines in %d sites, %d quiet lines" % (
        any_tier["changed_lines"], any_tier["sites"], any_tier["quiet_lines"]))
    add("settings  --min-ports %d --min-confidence %.2f" % (
        res["settings"]["min_ports"], res["settings"]["min_confidence"]))
    add("")
    add("Tiers at these settings (each project scored with an index built without it)")
    add("  %-8s %9s %9s %9s %9s %7s %12s" % ("tier", "recall", "recall", "site", "flag rate", "lift", "macro recall"))
    add("  %-8s %9s %9s %9s %9s %7s %12s" % ("", "(strict)", "(any)", "recall", "(quiet)", "", "(strict)"))
    for label, _ in TIER_SETS:
        t = res["tiers"][label]
        add("  %-8s %9s %9s %9s %9s %7s %12s" % (
            label, _pct(t["recall_strict"]), _pct(t["recall_any"]), _pct(t["site_recall_strict"]),
            _pct(t["flag_rate"]), "n/a" if t["lift"] is None else "%.1fx" % t["lift"],
            _pct(t["macro_recall_strict"])))
    add("")
    add("By kind of line, tiers A+B+C (recall = any flagged construct)")
    add("  %-12s %13s %9s %13s %9s" % ("lines", "changed", "recall", "quiet", "flag rate"))
    for name in CATEGORIES:
        c = any_tier["by_category"][name]
        add("  %-12s %13d %9s %13d %9s" % (name, c["changed_lines"], _pct(c["recall_any"]),
                                            c["quiet_lines"], _pct(c["flag_rate"])))
    x = any_tier["explicit"]
    add("")
    add("Only hunks in which the port names QNX: %d changed lines," % x["changed_lines"])
    add("  recall %s strict / %s any, flag rate %s" % (
        _pct(x["recall_strict"]).strip(), _pct(x["recall_any"]).strip(), _pct(x["flag_rate"]).strip()))
    add("Projects: %d have changed lines, %d get at least one strict hit" % (
        any_tier["projects_with_changed_lines"], any_tier["projects_with_a_hit"]))
    add("")
    add("Tier A alone over the threshold grid")
    confs = sorted(set(g["min_confidence"] for g in res["grid"]))
    ports = sorted(set(g["min_ports"] for g in res["grid"]))
    cell = dict(((g["min_ports"], g["min_confidence"]), g) for g in res["grid"])
    for title, show in (
            ("recall (any)", lambda g: _pct(g["recall_any"]).strip()),
            ("flag rate", lambda g: _pct(g["flag_rate"]).strip()),
            ("lift", lambda g: "n/a" if g["lift"] is None else "%.1fx" % g["lift"])):
        add("  %-14s" % title + "".join("%8s" % ("%.2f" % c) for c in confs) + "   min-confidence")
        for mp in ports:
            add("  %-14s" % ("min-ports %d" % mp) + "".join("%8s" % show(cell[(mp, mc)]) for mc in confs))
        add("")
    add("changed line     a line of original code that the port removed, rewrote or put")
    add("                 behind a not-QNX guard")
    add("quiet line       a line of original code in the same hunks that the port left alone")
    add("recall (strict)  share of changed lines on which a flagged construct is one that the")
    add("                 port changed")
    add("recall (any)     share of changed lines on which any construct is flagged")
    add("site recall      share of sites (runs of changed lines) with a strict hit")
    add("flag rate        share of quiet lines on which any construct is flagged")
    add("lift             recall (any) / flag rate")
    add("macro recall     recall (strict) per project, averaged over the projects")
    add("")
    add("Nothing here was compiled or run on QNX: the evaluation only asks whether the tool")
    add("points at the lines that the published ports changed.")
    return "\n".join(lines) + "\n"

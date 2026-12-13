# SPDX-License-Identifier: Apache-2.0
"""Terminal, JSON and SARIF output of a scan (the HTML report is in ``htmlreport``)."""
from __future__ import annotations

import json
import os
import textwrap
from urllib.parse import quote

from . import __version__
from .constructs import KIND_LABELS
from .scan import GAP_CAVEAT, TIER_NAMES

TAGLINE = "porting precedents for QNX 8.0"
DISCLAIMER = "independent tool, not a QNX or BlackBerry product"

SECTION_TITLES = {
    "A": ("PRECEDENT", "constructs that at least %(min_ports)d independent QNX ports changed"),
    "B": ("REFERENCE GAP + PRECEDENT", "in the Linux man-pages, not in the QNX 8.0 C Library "
                                         "Reference index, and changed by a port"),
    "C": ("REFERENCE GAP", "in the Linux man-pages, not in the QNX 8.0 C Library Reference index"),
    None: ("BELOW THE THRESHOLDS", "seen in port changes, but under --min-ports / --min-confidence"),
}


class Style(object):
    """ANSI colours and box characters, or plain ASCII."""

    def __init__(self, color=False, unicode_ok=True):
        self.color = color
        self.unicode_ok = unicode_ok
        self.full, self.empty = (u"█", u"░") if unicode_ok else ("#", "-")
        self.dot = u"·" if unicode_ok else "-"
        self.rule = u"─" if unicode_ok else "-"

    def _wrap(self, code, text):
        if not self.color or not text:
            return text
        return "\033[%sm%s\033[0m" % (code, text)

    def bold(self, text):
        return self._wrap("1", text)

    def dim(self, text):
        return self._wrap("2", text)

    def tier(self, tier, text):
        return self._wrap({"A": "1;38;5;39", "B": "1;38;5;208", "C": "1;38;5;43"}.get(tier, "1"), text)

    def link(self, text):
        return self._wrap("4;38;5;110", text)

    def meter(self, fraction, width=10):
        filled = int(round(max(0.0, min(1.0, fraction)) * width))
        return self.full * filled + self.dim(self.empty * (width - filled))


def _plural(n, word):
    if n == 1:
        return "1 " + word
    return "%d %s%s" % (n, word, "es" if word.endswith(("ch", "sh", "s", "x")) else "s")


def _short_sha(text):
    return (text or "")[:10]


def _dim_wrapped(text, style, width, indent=""):
    """The text in dimmed lines of at most ``width`` characters (long words are kept whole)."""
    return [style.dim(piece) for piece in textwrap.wrap(
        text, max(40, width), subsequent_indent=indent, break_long_words=False, break_on_hyphens=False)]


def text_header(result, style, width=100):
    info = result.index_info
    data = info.get("data") or {}
    s = result.summary()
    bf = data.get("build_files") or {}
    out = []
    first = "%s %s %s %s" % (style.bold("portcedent"), __version__, style.dot, TAGLINE)
    if len("portcedent %s - %s - %s" % (__version__, TAGLINE, DISCLAIMER)) <= width:
        out.append("%s %s %s" % (first, style.dot, style.dim(DISCLAIMER)))
    else:
        out.append(first)
        out.append(style.dim(DISCLAIMER))
    out.append("")
    out.append("  scanned   %s  (%s: %d C/C++, %d build; %d lines)" % (
        result.shown_root, _plural(s["files_scanned"], "file"), s["c_files"], s["build_files"], s["lines"]))
    out.append("  index     %s ports, %s distinct changes from github.com/%s%s" % (
        info.get("projects"), data.get("hunks_distinct", "?"), (bf.get("repo") or "qnx-ports").split("/")[0],
        " (build-files@%s)" % _short_sha(bf.get("sha")) if bf.get("sha") else ""))
    opt = result.options
    out.append("  settings  --min-ports %d  --min-confidence %.2f%s" % (
        opt.min_ports, opt.min_confidence, "" if opt.reference_gap else "  --no-gap"))
    return out


def _precedent_lines(p, style, width, indent):
    """Project, file and what the port did, then the link; the phrase moves down if the line is long."""
    name = p["project"] or "?"
    lic = " [%s]" % p["license"] if p.get("license") else ""
    head = "%s%s%s  %s" % (indent, style.bold(name), lic, p["path"])
    if len(indent + name + lic) + 2 + len(p["path"]) + 2 + len(p["change_phrase"]) <= width:
        out = ["%s  %s" % (head, style.dim(p["change_phrase"]))]
    else:
        out = [head, indent + "  " + style.dim(p["change_phrase"])]
    out.append(indent + "  " + style.link(p["url"]))
    return out


def _construct_block(con, style, max_occurrences, max_precedents, width):
    out = []
    name = con.display
    kind = KIND_LABELS.get(con.kind, con.kind)
    if con.ports:
        right = "%s  %s %3d%%" % (_plural(con.ports, "port"), style.meter(con.confidence),
                                  round(con.confidence * 100))
        right_len = len("%s  %s %3d%%" % (_plural(con.ports, "port"), "x" * 10, round(con.confidence * 100)))
    else:
        right = style.dim("no precedent")
        right_len = len("no precedent")
    pad = max(2, width - 2 - len(name) - right_len)
    out.append("  %s%s%s" % (style.tier(con.tier, name), " " * pad, right))
    facts = [kind]
    summary = con.change_summary()
    if summary:
        facts.append("ports: " + summary)
    elif con.gap and con.seen:
        facts.append("appears unchanged in the changes of %s" % _plural(con.seen, "port"))
    if con.gap and con.qnx_users:
        facts.append("used in QNX-only code by %s" % _plural(con.qnx_users, "port"))
    notes = [(" %s " % style.dot).join(facts)]
    if con.gap and con.kind == "inc" and con.gap_functions:
        notes.append("declares (per Linux man-pages): " + ", ".join(con.gap_functions))
    if con.alternatives:
        notes.append("seen in its place: " + ", ".join("%s (%d)" % (a, n) for a, n in con.alternatives[:4]))
    for note in notes:
        for piece in textwrap.wrap(note, max(40, width - 4), subsequent_indent="  ",
                                   break_long_words=False, break_on_hyphens=False):
            out.append("  " + style.dim(piece))
    occs = con.occurrences
    where_w = min(max(len("%s:%d" % (f, ln)) for f, ln, _c, _t in occs[:max_occurrences]), 44)
    for f, ln, _col, text in occs[:max_occurrences]:
        where = "%s:%d" % (f, ln)
        room = max(20, width - 6 - where_w - 2)
        if len(text) > room:
            text = text[:room - 3] + "..."
        out.append("      %-*s  %s" % (where_w, where, text))
    if len(occs) > max_occurrences:
        out.append("      " + style.dim("+ %d more" % (len(occs) - max_occurrences)))
    shown = con.precedents[:max_precedents]
    if shown:
        out.append("    " + style.dim("precedents (%d of %s)" % (len(shown), _plural(con.ports, "port"))))
        for p in shown:
            out.extend(_precedent_lines(p, style, width, "      "))
    elif con.qnx_side:
        out.append("    " + style.dim("used in QNX-only code of"))
        for p in con.qnx_side[:max_precedents]:
            out.append("      %s  %s" % (style.bold(p["project"] or "?"), p["path"]))
            out.append("        " + style.link(p["url"]))
    if con.qnx_doc and not con.gap:
        label = "QNX 8.0 C Library Reference" if con.qnx_doc_kind == "libref" else "QNX 8.0 docs (listed elsewhere)"
        out.append("    %s  %s" % (style.dim(label), style.link(con.qnx_doc)))
    if con.gap and con.linux_man:
        out.append("    %s  %s" % (style.dim("Linux man page"), style.link(con.linux_man)))
    return out


def render_text(result, color=False, unicode_ok=True, show_all=False, max_occurrences=4,
                max_precedents=2, width=100):
    style = Style(color, unicode_ok)
    s = result.summary()
    out = text_header(result, style, width)
    reported = result.reported()
    tiers = ["A", "B", "C"] + ([None] if show_all else [])
    for tier in tiers:
        group = [c for c in result.constructs if c.tier == tier]
        if not group:
            continue
        title, sub = SECTION_TITLES[tier]
        sub = sub % {"min_ports": result.options.min_ports}
        out.append("")
        count = "%s, %s" % (_plural(len(group), "construct"),
                            _plural(sum(len(c.occurrences) for c in group), "place"))
        out.append("%s  %s" % (style.tier(tier, title), style.dim("[%s]" % count)))
        out.extend(_dim_wrapped(sub, style, width))
        out.append(style.dim(style.rule * width))
        for con in group:
            out.extend(_construct_block(con, style, max_occurrences, max_precedents, width))
            out.append("")
        if out[-1] == "":
            out.pop()
    out.append("")
    if not reported:
        out.append(style.bold("No findings.") + " Nothing in this tree matches a construct that "
                   "the indexed QNX ports changed at these thresholds.")
    else:
        out.append("%s  %s (%s, %s) in %d of %s; %s" % (
            style.bold("Summary"), _plural(s["findings"], "finding"), _plural(s["warnings"], "warning"),
            _plural(s["notes"], "note"), s["files_with_findings"], _plural(s["files_scanned"], "file"),
            _plural(s["constructs"], "construct")))
    handled = s["already_handled"]
    parts = []
    if handled["excluded_for_qnx"]:
        parts.append("%s in code a QNX build skips" % _plural(handled["excluded_for_qnx"], "match"))
    if handled["qnx_aware_tests"]:
        parts.append("%s in #if chains that already name QNX" % _plural(handled["qnx_aware_tests"], "test"))
    if handled["qnx_only_lines"]:
        parts.append("%s of QNX-only code" % _plural(handled["qnx_only_lines"], "line"))
    if handled["defined_in_tree"]:
        parts.append("%s of names this tree defines itself" % _plural(handled["defined_in_tree"], "use"))
    notes = []
    if parts:
        notes.append("Not reported  " + "; ".join(parts))
    weak = s["below_thresholds"]
    if weak["constructs"] and not show_all:
        notes.append("Below the thresholds  %s in %s (--all shows them)" % (
            _plural(weak["constructs"], "construct"), _plural(weak["findings"], "place")))
    if s["files_skipped"]:
        notes.append("Skipped  %s (binary, unreadable or too large)" % _plural(s["files_skipped"], "file"))
    if any(c.gap for c in reported):
        notes.append("Reference gap: " + GAP_CAVEAT)
    ev = (result.index_info.get("data") or {}).get("evaluation")
    if ev and ev.get("min_ports") == result.options.min_ports \
            and abs(ev.get("min_confidence", -1) - result.options.min_confidence) < 1e-9:
        notes.append("Measured on held-out ports at these settings: %.1f%% of the lines a port changed are "
                     "flagged, %.1f%% of the lines it left alone (portcedent eval)." % (
                         100 * ev["recall_any"], 100 * ev["flag_rate"]))
    notes.append("A finding points at precedents; it is not a verdict. Nothing was compiled or run on QNX.")
    for note in notes:
        out.extend(_dim_wrapped(note, style, width, "  "))
    return "\n".join(out) + "\n"


def render_lookup(constructs, name, index, color=False, unicode_ok=True, width=100, max_precedents=8):
    style = Style(color, unicode_ok)
    out = []
    if not constructs:
        out.append("%s: no entry in the precedent index (%d constructs) and not in the two name lists." % (
            name, len(index.constructs)))
        return "\n".join(out) + "\n"
    for con in constructs:
        kind = KIND_LABELS.get(con.kind, con.kind)
        head = "%s  %s" % (style.tier(con.tier, con.display), style.dim(kind))
        if con.tier:
            head += "  " + style.dim("[%s]" % TIER_NAMES[con.tier])
        out.append(head)
        if con.ports or con.seen:
            out.append("  changed by %s; appears in the changes of %s; confidence %d%% %s" % (
                _plural(con.ports, "port"), _plural(con.seen, "port"), round(con.confidence * 100),
                style.meter(con.confidence)))
        else:
            out.append("  not in the mined port changes")
        facts = []
        summary = con.change_summary()
        if summary:
            facts.append("what ports did: " + summary)
        if con.projects:
            facts.append("ports: " + ", ".join(con.projects[:16]) +
                         (" (+%d)" % (len(con.projects) - 16) if len(con.projects) > 16 else ""))
        if con.alternatives:
            facts.append("seen in its place: " + ", ".join("%s (%d)" % (a, n) for a, n in con.alternatives))
        if con.gap:
            if con.kind == "inc":
                facts.append("reference gap: none of the functions the Linux man-pages declare in this "
                             "header has an entry in the QNX 8.0 C Library Reference index")
            else:
                facts.append("reference gap: in the Linux man-pages, no entry in the QNX 8.0 C Library "
                             "Reference index")
        for fact in facts:
            out.extend(textwrap.wrap(fact, max(40, width), initial_indent="  ", subsequent_indent="    ",
                                     break_long_words=False, break_on_hyphens=False))
        if con.gap:
            out.append("  " + style.dim(GAP_CAVEAT))
        if con.qnx_doc:
            out.append("  QNX 8.0 docs: " + style.link(con.qnx_doc))
        if con.linux_man:
            out.append("  Linux man page: " + style.link(con.linux_man))
        for p in con.precedents[:max_precedents]:
            out.extend(_precedent_lines(p, style, width, "    "))
        for p in con.qnx_side[:3]:
            out.append("    %s  %s  %s" % (style.bold(p["project"] or "?"), p["path"],
                                           style.dim("QNX-only code that uses it")))
            out.append("      " + style.link(p["url"]))
        out.append("")
    return "\n".join(out) + "\n"


# ----------------------------------------------------------------------
def render_json(result, show_all=False):
    return json.dumps(result.as_dict(include_weak=show_all), indent=2, sort_keys=False) + "\n"


# ----------------------------------------------------------------------
SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"


def rule_id(con):
    tier = {"A": "precedent", "B": "gap-with-precedent", "C": "reference-gap"}.get(con.tier, "weak")
    return "portcedent/%s/%s/%s" % (tier, con.kind, con.name)


def _rule_help(con):
    text = [con.message, ""]
    md = [con.message, ""]
    if con.precedents:
        text.append("Precedents (public QNX ports):")
        md.append("**Precedents (public QNX ports)**")
        md.append("")
        for p in con.precedents:
            text.append("- %s: %s (%s) %s" % (p["project"], p["path"], p["change_phrase"], p["url"]))
            md.append("- [%s `%s`](%s): %s" % (p["project"], p["path"], p["url"], p["change_phrase"]))
    if con.qnx_side:
        text.append("Used in QNX-only code of:")
        md.append("")
        md.append("**Used in QNX-only code of**")
        md.append("")
        for p in con.qnx_side:
            text.append("- %s: %s %s" % (p["project"], p["path"], p["url"]))
            md.append("- [%s `%s`](%s)" % (p["project"], p["path"], p["url"]))
    if con.qnx_doc:
        text.append("QNX 8.0 documentation: %s" % con.qnx_doc)
        md.append("")
        md.append("[QNX 8.0 documentation](%s)" % con.qnx_doc)
    if con.linux_man:
        text.append("Linux man page: %s" % con.linux_man)
        md.append("")
        md.append("[Linux man page](%s)" % con.linux_man)
    return "\n".join(text), "\n".join(md)


def render_sarif(result, base_dir=None):
    """SARIF 2.1.0.

    File paths are relative: to ``base_dir`` (default: the current directory,
    which is the repository root in CI) when the scanned tree is inside it,
    else to the scanned root.  No absolute path of the machine is written.
    """
    base_dir = os.path.abspath(base_dir or os.getcwd())
    root = os.path.abspath(result.root)
    try:
        rel_root = os.path.relpath(root, base_dir)
    except ValueError:          # another drive on Windows
        rel_root = os.pardir
    inside = not (rel_root == os.pardir or rel_root.startswith(os.pardir + os.sep))
    prefix = "" if (not inside or rel_root == os.curdir) else rel_root.replace(os.sep, "/") + "/"
    rules, results = [], []
    for con in result.reported():
        rid = rule_id(con)
        help_text, help_md = _rule_help(con)
        rule = {
            "id": rid,
            "name": "".join(part.capitalize() for part in TIER_NAMES[con.tier].replace("+", "and").split()),
            "shortDescription": {"text": "%s: %s" % (con.display, con.headline)},
            "fullDescription": {"text": con.message},
            "help": {"text": help_text, "markdown": help_md},
            "defaultConfiguration": {"level": con.level},
            "properties": {
                "tags": ["portability", "qnx-8.0", TIER_NAMES[con.tier]],
                "tier": con.tier, "ports": con.ports, "seenInPorts": con.seen,
                "confidence": con.confidence, "referenceGap": con.gap, "kind": con.kind,
            },
        }
        uri = (con.precedents[0]["url"] if con.precedents else None) or con.qnx_doc or con.linux_man
        if uri:
            rule["helpUri"] = uri
        rules.append(rule)
        for f, line, col, text in con.occurrences:
            results.append({
                "ruleId": rid, "ruleIndex": len(rules) - 1, "level": con.level,
                "message": {"text": "%s: %s" % (con.display, con.message)},
                "locations": [{"physicalLocation": {
                    "artifactLocation": {"uri": quote(prefix + f, safe="/"), "uriBaseId": "%SRCROOT%"},
                    "region": {"startLine": line, "startColumn": col}}}],
                "partialFingerprints": {"portcedent/v1": "%s|%s|%s" % (rid, prefix + f, text.strip())},
            })
    doc = {
        "$schema": SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {
                "name": "portcedent", "version": __version__, "semanticVersion": __version__,
                "fullName": "portcedent %s (%s; %s)" % (__version__, TAGLINE, DISCLAIMER),
                "rules": rules}},
            "columnKind": "unicodeCodePoints",
            "properties": {"target": "QNX 8.0", "options": result.options.as_dict(),
                           "summary": result.summary()},
            "results": results,
        }],
    }
    return json.dumps(doc, indent=2) + "\n"

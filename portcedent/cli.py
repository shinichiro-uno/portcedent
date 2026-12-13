# SPDX-License-Identifier: Apache-2.0
"""Command line of portcedent.

``scan``    look for constructs in a source tree that real QNX ports changed
``lookup``  show what the index knows about one name
``stats``   what is in the shipped index
``eval``    leave-one-project-out measurement of the method
``fetch``   download the public data the index is mined from (maintainers)
``mine``    rebuild the index and the evaluation data from that download
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import textwrap

from . import __version__
from .index import DEFAULT_MIN_CONFIDENCE, DEFAULT_MIN_PORTS

DESCRIPTION = ("portcedent %s: porting precedents for QNX 8.0. Shows, for the code you want to "
               "port, what the published QNX ports did with the same constructs. Independent "
               "tool, not a QNX or BlackBerry product." % __version__)


def _confidence(text):
    value = float(text)
    if value > 1.0:
        value /= 100.0          # "50" means 50 %
    if not 0.0 <= value <= 1.0:
        raise argparse.ArgumentTypeError("confidence must be between 0 and 1")
    return value


def build_parser():
    parser = argparse.ArgumentParser(prog="portcedent", description=DESCRIPTION)
    parser.add_argument("--version", action="version", version="portcedent " + __version__)
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    p = sub.add_parser("scan", help="scan C/C++ sources and build files",
                       description="Scan C/C++ sources and build files for constructs that real "
                                   "QNX 8.0 ports had to change.")
    p.add_argument("paths", nargs="+", metavar="PATH", help="directories or files to scan")
    p.add_argument("-f", "--format", choices=("text", "json", "sarif", "html"), default="text",
                   help="format of the main output (default: text)")
    p.add_argument("-o", "--output", metavar="FILE", help="write the main output to FILE instead of stdout")
    p.add_argument("--html", metavar="FILE", help="also write the HTML report to FILE")
    p.add_argument("--json", metavar="FILE", help="also write the JSON report to FILE")
    p.add_argument("--sarif", metavar="FILE", help="also write a SARIF 2.1.0 file to FILE")
    p.add_argument("--min-ports", type=int, default=DEFAULT_MIN_PORTS, metavar="N",
                   help="precedent tier: at least N independent ports changed the construct "
                        "(default: %d)" % DEFAULT_MIN_PORTS)
    p.add_argument("--min-confidence", type=_confidence, default=DEFAULT_MIN_CONFIDENCE, metavar="X",
                   help="precedent tier: ports changed it in at least this share of the places "
                        "where their changes show it (default: %.2f)" % DEFAULT_MIN_CONFIDENCE)
    p.add_argument("--no-gap", action="store_true",
                   help="do not report reference gaps (names in the Linux man-pages without an "
                        "entry in the QNX 8.0 C Library Reference index)")
    p.add_argument("--all", action="store_true",
                   help="also list constructs that at least two ports changed but that are "
                        "below the thresholds")
    p.add_argument("--exclude", action="append", default=[], metavar="GLOB",
                   help="skip paths matching GLOB (repeatable), e.g. --exclude 'third_party'")
    p.add_argument("--index", metavar="FILE", help="use another precedent index")
    p.add_argument("--fail-on", choices=("warning", "note", "never"), default="never",
                   help="exit with status 1 when there are findings of this level or above "
                        "(default: never)")
    p.add_argument("--color", choices=("auto", "always", "never"), default="auto")
    p.add_argument("--max-occurrences", type=int, default=4, metavar="N",
                   help="places listed per construct in the text output (default: 4)")
    p.add_argument("--max-precedents", type=int, default=2, metavar="N",
                   help="precedent links per construct in the text output (default: 2)")
    p.add_argument("--width", type=int, default=0, metavar="COLS", help="width of the text output")
    p.add_argument("--title", metavar="TEXT", help="title of the HTML report")
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("lookup", help="show the precedents for a name",
                       description="Show what the index and the two name lists know about a "
                                   "function, macro, header, platform macro, library or flag.")
    p.add_argument("names", nargs="+", metavar="NAME",
                   help="e.g. epoll_wait, SA_RESTART, sys/epoll.h, __linux__, -lrt, -march=native")
    p.add_argument("--index", metavar="FILE")
    p.add_argument("--json", action="store_true", help="print JSON")
    p.add_argument("--color", choices=("auto", "always", "never"), default="auto")
    p.set_defaults(func=cmd_lookup)

    p = sub.add_parser("stats", help="describe the shipped index",
                       description="Describe the precedent index: sources, sizes, strongest precedents.")
    p.add_argument("--index", metavar="FILE")
    p.add_argument("--top", type=int, default=15, metavar="N")
    p.add_argument("--json", action="store_true", help="print JSON")
    p.set_defaults(func=cmd_stats)

    p = sub.add_parser("eval", help="measure the method on held-out ports",
                       description="Leave-one-project-out evaluation on the mined ports. Uses only "
                                   "the shipped, source-free data file; runs offline.")
    p.add_argument("--data", metavar="FILE", help="evaluation data (default: the shipped eval.json.gz)")
    p.add_argument("--min-ports", type=int, default=DEFAULT_MIN_PORTS, metavar="N")
    p.add_argument("--min-confidence", type=_confidence, default=DEFAULT_MIN_CONFIDENCE, metavar="X")
    p.add_argument("--json", action="store_true", help="print JSON")
    p.set_defaults(func=cmd_eval)

    p = sub.add_parser("fetch", help="download the public data to mine (maintainers)",
                       description="Read-only download of the qnx-ports patches, the fork "
                                   "comparisons and the pages the name lists are built from. "
                                   "Needs network access and the GitHub CLI or GITHUB_TOKEN.")
    p.add_argument("--cache", required=True, metavar="DIR", help="where to keep the download")
    p.add_argument("--only", action="append", default=[], metavar="REPO", help="only this fork (repeatable)")
    p.add_argument("--skip-forks", action="store_true", help="patches only")
    p.add_argument("--refs-only", action="store_true", help="only the pages for the two name lists")
    p.set_defaults(func=cmd_fetch)

    p = sub.add_parser("mine", help="rebuild the index from a download (maintainers)",
                       description="Turn the download into the metadata-only index, the name "
                                   "lists and the evaluation data.")
    p.add_argument("--cache", required=True, metavar="DIR")
    p.add_argument("--out", metavar="DIR", help="where to write the data files (default: the package data directory)")
    p.add_argument("--keep-refs", action="store_true", help="do not rebuild the two name lists")
    p.set_defaults(func=cmd_mine)
    return parser


# ----------------------------------------------------------------------
def _use_color(choice, stream):
    if choice == "always":
        return True
    if choice == "never" or os.environ.get("NO_COLOR"):
        return False
    return bool(getattr(stream, "isatty", lambda: False)())


def _unicode_ok(stream):
    enc = (getattr(stream, "encoding", None) or "").lower()
    return "utf" in enc


def _emit(text, as_file=False):
    """Write to standard output.

    ``as_file``: the text is a file format of its own (HTML, JSON, SARIF) and
    goes out as UTF-8 even when the console uses another encoding.
    """
    stream = sys.stdout
    encoding = (getattr(stream, "encoding", None) or "").lower()
    binary = getattr(stream, "buffer", None)
    if as_file and binary is not None and "utf" not in encoding:
        stream.flush()
        binary.write(text.encode("utf-8"))
        binary.flush()
        return
    try:
        stream.write(text)
    except UnicodeEncodeError:      # e.g. a source line with characters the console cannot show
        encoding = encoding or "ascii"
        stream.write(text.encode(encoding, "replace").decode(encoding))


def _write(path, text):
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def _load_index(path):
    from .index import Index
    try:
        return Index.load(path)
    except (OSError, ValueError, KeyError) as exc:
        raise SystemExit("portcedent: cannot load the index %s: %s" % (path or "(shipped)", exc))


def cmd_scan(args):
    from . import report
    from .libref import Reference
    from .scan import Options, Scanner
    for path in args.paths:
        if not os.path.exists(path):
            print("portcedent: no such file or directory: %s" % path, file=sys.stderr)
            return 2
    if args.min_ports < 1:
        print("portcedent: --min-ports must be at least 1", file=sys.stderr)
        return 2
    index = _load_index(args.index)
    ref = Reference.load()
    options = Options(args.min_ports, args.min_confidence, not args.no_gap, args.exclude)
    result = Scanner(index, ref, options).scan(args.paths)
    to_file = bool(args.output)
    stream = sys.stdout

    def render(fmt):
        if fmt == "json":
            return report.render_json(result, show_all=args.all)
        if fmt == "sarif":
            return report.render_sarif(result)
        if fmt == "html":
            from . import htmlreport
            return htmlreport.render_html(result, title=args.title)
        width = args.width or min(max(shutil.get_terminal_size((100, 24)).columns, 80), 120)
        return report.render_text(result, color=(not to_file) and _use_color(args.color, stream),
                                  unicode_ok=to_file or _unicode_ok(stream), show_all=args.all,
                                  max_occurrences=max(1, args.max_occurrences),
                                  max_precedents=max(0, args.max_precedents), width=width)

    for fmt, path in (("html", args.html), ("json", args.json), ("sarif", args.sarif)):
        if path:
            _write(path, render(fmt))
            print("portcedent: wrote %s" % path, file=sys.stderr)
    main_text = render(args.format)
    if to_file:
        _write(args.output, main_text)
        print("portcedent: wrote %s" % args.output, file=sys.stderr)
    else:
        _emit(main_text, as_file=args.format != "text")
    s = result.summary()
    if args.fail_on == "warning" and s["warnings"]:
        return 1
    if args.fail_on == "note" and s["findings"]:
        return 1
    return 0


def cmd_lookup(args):
    from . import report
    from .libref import Reference
    from .scan import lookup
    index = _load_index(args.index)
    ref = Reference.load()
    found = 0
    if args.json:
        out = {}
        for name in args.names:
            cons = lookup(index, ref, name)
            found += len(cons)
            out[name] = [c.as_dict() for c in cons]
        _emit(json.dumps(out, indent=2) + "\n", as_file=True)
        return 0 if found else 1
    color = _use_color(args.color, sys.stdout)
    for name in args.names:
        cons = lookup(index, ref, name)
        found += len(cons)
        _emit(report.render_lookup(cons, name, index, color=color, unicode_ok=_unicode_ok(sys.stdout)))
    return 0 if found else 1


def index_stats(index, ref, top=15):
    """Facts about an index, as a JSON-able dict."""
    from .constructs import KIND_LABELS, display, split_key
    from .index import tier_of
    gap_headers = ref.gap_headers() if ref is not None and ref.available() else {}
    by_kind, tiers = {}, {"A": 0, "B": 0, "C": 0}
    ranked = []
    for key, entry in index.constructs.items():
        kind, name = split_key(key)
        by_kind[kind] = by_kind.get(kind, 0) + 1
        gap = bool(ref is not None and ((kind == "id" and ref.is_gap(name)) or
                                        (kind == "inc" and name in gap_headers)))
        tier = tier_of(kind, entry["s"], entry["n"], entry["c"], False,
                       DEFAULT_MIN_PORTS, DEFAULT_MIN_CONFIDENCE)
        if tier is None and gap:
            tier = tier_of("call" if kind == "id" else kind, entry["s"], entry["n"], entry["c"], True,
                           DEFAULT_MIN_PORTS, DEFAULT_MIN_CONFIDENCE)
        if tier:
            tiers[tier] += 1
        if tier == "A":
            ranked.append((-entry["s"] * entry["c"], key))
    ranked.sort()
    data = index.data.get("data", {})
    return {
        "tool": index.data.get("tool"), "generated": index.data.get("generated"),
        "target": index.data.get("target"), "data": data,
        "projects": len(index.projects), "sources_linked": len(index.sources),
        "constructs": len(index.constructs),
        "constructs_by_kind": dict((KIND_LABELS.get(k, k), n) for k, n in sorted(by_kind.items())),
        "defaults": {"min_ports": DEFAULT_MIN_PORTS, "min_confidence": DEFAULT_MIN_CONFIDENCE},
        "constructs_by_tier_at_defaults": tiers,
        "reference_lists": {
            "qnx80_libref_names": len(ref.qnx_names) + len(ref.qnx_elsewhere) if ref else 0,
            "linux_manpage_functions": len(ref.linux_functions) if ref else 0,
            "gap_functions": len(ref.gap_names()) if ref else 0,
            "gap_headers": len(gap_headers)},
        "top_precedents": [{"construct": display(key), "kind": KIND_LABELS.get(split_key(key)[0]),
                            "ports": index.constructs[key]["s"],
                            "confidence": index.constructs[key]["c"]} for _score, key in ranked[:top]],
    }


STATS_WIDTH = 100
_NBSP = u"\u00a0"


def _unbroken(text):
    """``text`` with spaces that `_labelled` will not break a line at."""
    return text.replace(" ", _NBSP)


def _labelled(label, text, width=STATS_WIDTH):
    """The lines of one ``  label        text`` row of `stats`, wrapped with a hanging indent."""
    lines = textwrap.wrap(text, width, initial_indent="  %-12s " % label, subsequent_indent=" " * 15,
                          break_long_words=False, break_on_hyphens=False)
    return [line.replace(_NBSP, " ") for line in lines]


def cmd_stats(args):
    from .libref import Reference
    index = _load_index(args.index)
    ref = Reference.load()
    st = index_stats(index, ref, args.top)
    if args.json:
        _emit(json.dumps(st, indent=2) + "\n", as_file=True)
        return 0
    data = st["data"]
    bf = data.get("build_files") or {}
    out = []

    def row(label, text):
        out.extend(_labelled(label, text))

    out.append("portcedent index for %s (%s, generated %s)" % (st["target"], st["tool"], st["generated"]))
    out.append("")
    row("mined from", "%s@%s: %s patch files" % (bf.get("repo"), (bf.get("sha") or "")[:10],
                                                 data.get("patch_files")))
    row("", "%s forks of github.com/qnx-ports compared with their upstreams (%s comparisons)" % (
        data.get("forks_with_comparison"), data.get("fork_comparisons")))
    row("ports", "%d projects, %s distinct changes (of %s mined hunks)" % (
        st["projects"], data.get("hunks_distinct"), data.get("hunks_used")))
    row("constructs", "%d (%s)" % (st["constructs"], ", ".join(
        _unbroken("%s %d" % (k, n))
        for k, n in sorted(st["constructs_by_kind"].items(), key=lambda kv: -kv[1]))))
    t = st["constructs_by_tier_at_defaults"]
    row("at defaults", "--min-ports %d --min-confidence %.2f: %d precedents (A), %d reference gaps "
                       "with a precedent (B), %d reference gaps seen in ports (C)" % (
                           DEFAULT_MIN_PORTS, DEFAULT_MIN_CONFIDENCE, t["A"], t["B"], t["C"]))
    r = st["reference_lists"]
    row("name lists", "QNX 8.0 C Library Reference index: %d names; Linux man-pages: %d functions; "
                      "%d functions and %d headers only in the latter" % (
                          r["qnx80_libref_names"], r["linux_manpage_functions"], r["gap_functions"],
                          r["gap_headers"]))
    ev = data.get("evaluation")
    if ev:
        row("measured", "held-out ports, same defaults: %.1f%% of changed lines flagged, %.1f%% of "
                        "untouched lines flagged (portcedent eval)" % (
                            100 * ev["recall_any"], 100 * ev["flag_rate"]))
    out.append("")
    out.append("  strongest precedents (ports x confidence)")
    for row in st["top_precedents"]:
        out.append("    %-28s %-14s %3d ports  %3d%%" % (row["construct"], row["kind"], row["ports"],
                                                      round(row["confidence"] * 100)))
    out.append("")
    out.append("  Metadata and links only; no upstream source text is stored. Not a QNX or BlackBerry product.")
    _emit("\n".join(out) + "\n")
    return 0


def cmd_eval(args):
    from . import evaluate
    from .libref import Reference
    try:
        data = evaluate.load_eval_data(args.data)
    except (OSError, ValueError) as exc:
        print("portcedent: cannot load the evaluation data: %s" % exc, file=sys.stderr)
        return 2
    res = evaluate.evaluate(data, Reference.load(), args.min_ports, args.min_confidence)
    if args.json:
        _emit(json.dumps(res, indent=2) + "\n", as_file=True)
    else:
        _emit(evaluate.format_text(res))
    return 0


def _log(msg):
    print(msg, file=sys.stderr, flush=True)


def cmd_fetch(args):
    from . import fetch
    try:
        if args.refs_only:
            os.makedirs(args.cache, exist_ok=True)
            fetch.fetch_references(args.cache, log=_log)
        else:
            fetch.fetch_all(args.cache, log=_log, only=set(args.only) or None, skip_forks=args.skip_forks)
    except fetch.FetchError as exc:
        print("portcedent: download failed: %s" % exc, file=sys.stderr)
        return 1
    return 0


def summarise_evaluation(res):
    """The few evaluation numbers that travel with the index."""
    t = res["tiers"]["A+B+C"]
    return {"min_ports": res["settings"]["min_ports"], "min_confidence": res["settings"]["min_confidence"],
            "method": "leave-one-project-out, tiers A+B+C",
            "changed_lines": t["changed_lines"], "quiet_lines": t["quiet_lines"],
            "projects": t["projects_with_changed_lines"],
            "recall_strict": t["recall_strict"], "recall_any": t["recall_any"],
            "flag_rate": t["flag_rate"], "lift": t["lift"]}


def cmd_mine(args):
    from . import evaluate, fetch, index as index_mod, libref, mine
    cache = args.cache
    if not os.path.isdir(os.path.join(cache, "build-files")):
        print("portcedent: %s holds no download; run `portcedent fetch --cache %s` first" % (cache, cache),
              file=sys.stderr)
        return 2
    out_dir = args.out or index_mod.DATA_DIR
    os.makedirs(out_dir, exist_ok=True)
    qnx_file = os.path.join(out_dir, os.path.basename(libref.QNX_FILE))
    linux_file = os.path.join(out_dir, os.path.basename(libref.LINUX_FILE))
    qnx_dir, tar_path = fetch.refs_paths(cache)
    if not args.keep_refs and os.path.isdir(qnx_dir) and os.path.exists(tar_path):
        qnx = libref.build_qnx_libref(qnx_dir)
        libref.write_json(qnx, qnx_file)
        linux = libref.build_linux_api(tar_path, fetch.MAN_PAGES_REPO, fetch.MAN_PAGES_COMMIT)
        libref.write_json(linux, linux_file)
        _log("name lists: QNX 8.0 index %d names (+%d described elsewhere); Linux man-pages %d functions" % (
            len(qnx["names"]), len(qnx["elsewhere"]), len(linux["functions"])))
        ref = libref.Reference.load(qnx_file, linux_file)
    else:
        _log("name lists: kept as shipped")
        ref = libref.Reference.load()
    store = mine.mine(cache, log=_log)
    mine.save_store(store, cache)
    agg = index_mod.Aggregate(store)
    idx = agg.build_index(ref)
    data = evaluate.build_eval_data(store, ref)
    eval_path = evaluate.write_eval_data(data, os.path.join(out_dir, os.path.basename(evaluate.DEFAULT_EVAL)))
    res = evaluate.evaluate(evaluate.load_eval_data(eval_path), ref)
    idx["data"]["evaluation"] = summarise_evaluation(res)
    index_path = index_mod.write_index(idx, os.path.join(out_dir, os.path.basename(index_mod.DEFAULT_INDEX)))
    _log("index: %s (%d KiB, %d constructs, %d projects, %d of %d hunks distinct)" % (
        index_path, os.path.getsize(index_path) // 1024, len(idx["constructs"]), len(idx["projects"]),
        agg.hunks_unique, agg.hunks_total))
    _log("evaluation data: %s (%d KiB)" % (eval_path, os.path.getsize(eval_path) // 1024))
    _emit(evaluate.format_text(res))
    return 0


def _protect_lookup_names(argv):
    """``lookup -lrt -march=native``: here a leading dash is part of the name."""
    if not argv or argv[0] != "lookup" or "--" in argv:
        return argv
    options, names = [], []
    i = 1
    while i < len(argv):
        arg = argv[i]
        if arg in ("--index", "--color") and i + 1 < len(argv):
            options += [arg, argv[i + 1]]
            i += 2
            continue
        if arg in ("--json", "-h", "--help") or arg.startswith(("--index=", "--color=")):
            options.append(arg)
        else:
            names.append(arg)
        i += 1
    return ["lookup"] + options + ["--"] + names


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(_protect_lookup_names(list(sys.argv[1:] if argv is None else argv)))
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    try:
        return args.func(args)
    except BrokenPipeError:
        try:
            sys.stdout.close()
        except Exception:
            pass
        return 0
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())

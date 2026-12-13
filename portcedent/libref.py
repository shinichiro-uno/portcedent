# SPDX-License-Identifier: Apache-2.0
"""Two public name lists used to cross-check identifiers.

``qnx80_libref.json``
    The entries of the alphabetical index of the *QNX OS 8.0 C Library
    Reference* (the function / macro names and the page each one is documented
    on).  Built from the ``lib-a.html`` ... ``lib-z.html`` index pages of
    https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/ .
    Only names and page ids are kept, no documentation text.

``linux_manpages.json``
    The function names that the SYNOPSIS sections of the Linux *man-pages*
    project declare in sections 2 (system calls) and 3 (library functions),
    with the header each synopsis includes and the page that documents the
    name.  Read from a source archive of a public mirror at a pinned commit.
    Only names are kept, no documentation text.

With both lists a scan can say, for an identifier in the user's code:

* "documented in the QNX 8.0 C Library Reference" (with the link), or
* "a Linux system call / library function for which the QNX 8.0 C Library
  Reference has no entry" (a *reference gap*).

A reference gap is a fact about two indexes.  It is not proof that the
function is missing on QNX: it can live in another library or simply be
undocumented.  The reports word it that way.
"""
from __future__ import annotations

import html
import json
import os
import re

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
QNX_FILE = os.path.join(DATA_DIR, "qnx80_libref.json")
LINUX_FILE = os.path.join(DATA_DIR, "linux_manpages.json")

QNX_DOCS = "https://www.qnx.com/developers/docs/8.0/"
QNX_BASE = QNX_DOCS + "com.qnx.doc.neutrino.lib_ref/topic/"
QNX_INDEX_URL = QNX_BASE + "lib-a.html"

_ANCHOR = re.compile(r'<a\s[^>]*href="[^"]*com\.qnx\.doc\.neutrino\.lib_ref/topic/'
                     r'([A-Za-z0-9_]/[^"/#]+)\.html"[^>]*>(.*?)</a>', re.S)
_ROW = re.compile(r'<td\b[^>]*headers="lib-[a-z]__entry__1"[^>]*>(.*?)</td>\s*'
                  r'<td\b[^>]*headers="lib-[a-z]__entry__2"[^>]*>(.*?)</td>', re.S)
_HREF = re.compile(r'href="([^"]+)"')
_TAG = re.compile(r"<[^>]+>")
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_C_WORDS = frozenset("""void char short int long float double signed unsigned struct union enum
const volatile static extern inline bool true false NULL sizeof typedef""".split())


def _label_names(label):
    out = []
    for part in html.unescape(_TAG.sub("", label)).split(","):
        name = part.strip().replace("()", "").strip().lstrip("*").strip()
        if name.startswith("struct "):
            name = name[7:].strip()
        if _NAME.match(name):
            out.append(name)
    return out


def parse_qnx_index_page(text):
    """``([(name, page)], [(name, url)])`` from one ``lib-<letter>.html`` page.

    The first list holds the entries documented in the C Library Reference
    itself.  The second holds the rows of the table "The following are
    described elsewhere" (for example the socket functions, which the index
    points to other documentation for).
    """
    own, elsewhere = [], []
    for match in _ANCHOR.finditer(text):
        for name in _label_names(match.group(2)):
            own.append((name, match.group(1)))
    for match in _ROW.finditer(text):
        link = _HREF.search(match.group(2))
        url = html.unescape(link.group(1)) if link else ""
        if url.startswith("../../"):
            url = QNX_DOCS + url[6:]
        elif not url.startswith("http"):
            url = ""
        for name in _label_names(match.group(1)):
            elsewhere.append((name, url))
    return own, elsewhere


def build_qnx_libref(html_dir):
    """Build the QNX name list from a directory holding ``lib-*.html``."""
    names, elsewhere = {}, {}
    pages = set()
    files = sorted(f for f in os.listdir(html_dir) if re.match(r"^lib-[a-z]\.html$", f))
    for fname in files:
        with open(os.path.join(html_dir, fname), "r", encoding="utf-8", errors="replace") as fh:
            own, other = parse_qnx_index_page(fh.read())
        for name, page in own:
            names.setdefault(name, page)
            pages.add(page)
        for name, url in other:
            elsewhere.setdefault(name, url)
    for name in names:
        elsewhere.pop(name, None)
    return {
        "title": "QNX OS 8.0 C Library Reference, alphabetical index (names and links only)",
        "source": QNX_INDEX_URL,
        "base": QNX_BASE,
        "index_pages": len(files),
        "pages": len(pages),
        "names": dict(sorted(names.items())),
        "elsewhere": dict(sorted(elsewhere.items())),
    }


_SYN_INCLUDE = re.compile(r"#\s*include\s*<([^>]+)>")
_SYN_CALL = re.compile(r"(?<![A-Za-z0-9_.>])([A-Za-z_][A-Za-z0-9_]*)(?:\(|\s+\(\))")
_GROFF_MACRO = re.compile(r"^\.[A-Za-z]{1,3}\b")
_NOT_FUNCTIONS = frozenset("""if while for switch return sizeof defined typeof alignof offsetof
__attribute__ __nonnull va_arg""".split()) | _C_WORDS


def parse_synopsis(text):
    """``[(function name, [headers])]`` from the roff source of one man page.

    Only the SYNOPSIS section is read, and only two facts are taken from it:
    the headers named by ``#include`` and the names that are followed by an
    opening parenthesis.
    """
    start = text.find(".SH SYNOPSIS")
    if start == -1:
        return []
    end = text.find("\n.SH ", start + 5)
    body = text[start:end if end != -1 else len(text)].replace("\\\n", " ")
    out = []
    headers = []
    seen_function = False
    for raw in body.split("\n")[1:]:
        line = _GROFF_MACRO.sub("", raw).replace('"', " ").replace("\\-", "-")
        line = line.replace("\\ ", " ").replace("\\fB", "").replace("\\fI", "")
        line = line.replace("\\fP", "").replace("\\fR", "")
        inc = _SYN_INCLUDE.search(line)
        if inc:
            if seen_function:
                headers = []
                seen_function = False
            headers.append(inc.group(1).strip())
            continue
        if not (raw.startswith((".B", ".I", ".R")) or "\\fB" in raw):
            continue                    # prose, not a prototype line
        comment = line.find("/*")
        if comment != -1:
            line = line[:comment]
        for match in _SYN_CALL.finditer(line):
            name = match.group(1)
            if name in _NOT_FUNCTIONS or name.startswith("__attribute"):
                continue
            out.append((name, list(headers)))
            seen_function = True
    return out


def build_linux_api(tar_path, repo, commit):
    """Build the Linux name list from a source archive of the man-pages project.

    The archive is only read (never unpacked or executed).  Kept: the names of
    the functions shown in the SYNOPSIS of the pages in sections 2 and 3, and
    the headers those synopses include.
    """
    import tarfile
    functions = {}      # name -> section
    headers = {}        # header -> set(function names)
    pages = 0
    with tarfile.open(tar_path, "r:*") as tar:
        for member in tar:
            match = re.search(r"/man([23])/[^/]+\.\1$", member.name)
            if not match or not member.isfile() or member.size > 2000000:
                continue
            fh = tar.extractfile(member)
            if fh is None:
                continue
            text = fh.read().decode("utf-8", "replace")
            if text.startswith(".so "):
                continue
            pages += 1
            for name, hdrs in parse_synopsis(text):
                if match.group(1) == "3" or name not in functions:
                    functions[name] = match.group(1)
                for hdr in hdrs:
                    headers.setdefault(hdr, set()).add(name)
    return {
        "title": ("Linux man-pages: function names shown in the SYNOPSIS of sections 2 and 3, "
                  "and the headers those synopses include (names only)"),
        "source": "https://github.com/%s/tree/%s" % (repo, commit),
        "project": "https://www.kernel.org/doc/man-pages/",
        "commit": commit,
        "pages_read": pages,
        "functions": dict(sorted(functions.items())),
        "headers": dict((h, sorted(v)) for h, v in sorted(headers.items())),
    }


def write_json(obj, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, separators=(",", ":"))
        fh.write("\n")
    return path


def is_function_like(name):
    """Tier-C candidates: lower-case function names, not types or macros."""
    if not name or name in _C_WORDS:
        return False
    if name.endswith("_t") or name.upper() == name:
        return False
    return name[0].islower() or name[0] == "_"


class Reference(object):
    """Lookups over the two shipped name lists."""

    def __init__(self, qnx=None, linux=None):
        qnx = qnx or {}
        linux = linux or {}
        self.qnx_meta = dict((k, v) for k, v in qnx.items() if k not in ("names", "elsewhere"))
        self.linux_meta = dict((k, v) for k, v in linux.items() if k not in ("functions", "headers"))
        self.qnx_names = qnx.get("names", {})
        self.qnx_elsewhere = qnx.get("elsewhere", {})
        self.qnx_base = qnx.get("base", QNX_BASE)
        self.linux_functions = linux.get("functions", {})
        self.linux_headers = linux.get("headers", {})
        self._gap_headers = None

    @classmethod
    def load(cls, qnx_path=None, linux_path=None):
        def read(path):
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    return json.load(fh)
            except (IOError, OSError, ValueError):
                return {}
        return cls(read(qnx_path or QNX_FILE), read(linux_path or LINUX_FILE))

    def available(self):
        return bool(self.qnx_names) and bool(self.linux_functions)

    def in_qnx_index(self, name):
        return name in self.qnx_names or name in self.qnx_elsewhere

    def qnx_doc(self, name):
        """``(url, where)`` for a name listed in the QNX 8.0 C Library Reference index.

        ``where`` is ``"libref"`` for a page of the reference itself and
        ``"elsewhere"`` when the index points to other documentation.
        Returns ``None`` when the index does not list the name.
        """
        page = self.qnx_names.get(name)
        if page:
            return self.qnx_base + page + ".html", "libref"
        if name in self.qnx_elsewhere:
            return self.qnx_elsewhere[name] or QNX_INDEX_URL, "elsewhere"
        return None

    def linux_man(self, name):
        """``"2"`` / ``"3"`` when a Linux man page shows ``name()`` in its synopsis."""
        return self.linux_functions.get(name)

    def linux_man_url(self, name):
        section = self.linux_functions.get(name)
        if not section:
            return None
        return "https://man7.org/linux/man-pages/man%s/%s.%s.html" % (section, name, section)

    def is_gap(self, name):
        """Linux man-pages function that the QNX 8.0 library index does not list."""
        if not self.qnx_names or self.in_qnx_index(name):
            return False
        return name in self.linux_functions and is_function_like(name)

    def gap_names(self):
        return sorted(n for n in self.linux_functions if self.is_gap(n))

    def gap_headers(self):
        """``{header: [functions]}``: headers whose man-pages functions are all gaps."""
        if self._gap_headers is None:
            out = {}
            if self.qnx_names:
                for header, names in self.linux_headers.items():
                    funcs = [n for n in names if is_function_like(n)]
                    if funcs and all(self.is_gap(n) for n in funcs):
                        out[header] = funcs
            self._gap_headers = out
        return self._gap_headers

    def gap_header(self, header):
        return self.gap_headers().get(header)

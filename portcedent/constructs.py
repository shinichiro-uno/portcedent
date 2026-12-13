# SPDX-License-Identifier: Apache-2.0
"""Turn source lines into *construct keys*.

A construct key names one thing a port may have to deal with:

=============  ==========================================================
``id:NAME``    identifier used in C/C++ code (function, macro, type, ...)
``inc:PATH``   header named by ``#include``
``path:/P``    absolute path found in a string literal (``/proc/self/exe``;
               numbers and printf conversions become ``*``); every prefix
               directory is a key as well
``cond:NAME``  macro tested by ``#if`` / ``#ifdef`` / ``#elif``
``lib:NAME``   library on a link line (``-lrt``, ``target_link_libraries``)
``flag:-X``    compiler / linker / configure option in a build file
``def:NAME``   ``-DNAME`` in a build file
``bw:WORD``    any other word of a build file (variables, commands)
=============  ==========================================================

The same functions serve ``mine`` (lines of diff hunks) and ``scan`` (whole
files), so that what is learned and what is looked up always agree.
"""
from __future__ import annotations

import re

from . import cpp

ON, OFF, QNX = cpp.ON, cpp.OFF, cpp.QNX

MIN_IDENT = 3

KIND_LABELS = {
    "id": "identifier", "call": "function call", "inc": "header", "path": "path",
    "cond": "platform test",
    "lib": "link library", "flag": "build flag", "def": "build define", "bw": "build word",
}


def split_key(key):
    kind, _, name = key.partition(":")
    return kind, name


def display(key):
    """Human-readable spelling of a construct key."""
    kind, name = split_key(key)
    if kind == "id":
        return name
    if kind == "call":
        return name + "()"
    if kind == "inc":
        return "<%s>" % name
    if kind == "path":
        return '"%s"' % name
    if kind == "cond":
        return "#if %s" % name
    if kind == "lib":
        return "-l%s" % name
    if kind == "def":
        return "-D%s" % name
    return name


class SrcLine(object):
    """What the analysis needs to know about one line."""

    __slots__ = ("state", "uncertain", "keys", "is_cond", "cond", "chain", "guard", "calls",
                 "defines")

    def __init__(self, state=ON, keys=(), is_cond=False, cond=None, chain=None,
                 uncertain=False, guard=None, calls=(), defines=()):
        self.state = state
        self.uncertain = uncertain
        self.keys = keys
        self.is_cond = is_cond      # conditional directive / build-file condition
        self.cond = cond            # cpp.Value for C conditions
        self.chain = chain          # cpp.Chain for C conditional directives
        self.guard = guard
        self.calls = calls          # identifier names used as calls on this line
        self.defines = defines      # macro names this line #defines


# ----------------------------------------------------------------------
# C and C++
# ----------------------------------------------------------------------
_CONV = re.compile(r"%[-+ #0-9.*]*(?:hh|h|ll|l|z|j|t|L)?[a-zA-Z]")
_NUM = re.compile(r"\d+")
_PATH_OK = re.compile(r"^/(?:[A-Za-z_.*][A-Za-z0-9_.+*-]*/)*[A-Za-z_.*][A-Za-z0-9_.+*-]*/?$")


def path_keys(literal):
    """Keys for a string literal that is an absolute path, else ``[]``."""
    if len(literal) < 4 or literal[0] != "/" or len(literal) > 120:
        return []
    text = _CONV.sub("*", literal)
    text = _NUM.sub("*", text)
    if not _PATH_OK.match(text):
        return []
    parts = [p for p in text.split("/") if p]
    if not parts or not parts[0][0].isalpha():
        return []
    return ["path:/" + "/".join(parts[:k]) for k in range(1, min(len(parts), 4) + 1)]


def norm_header(path):
    path = path.strip().replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path


def include_keys(header):
    """Keys of an ``#include``: the header itself and its directories (``linux/*``)."""
    header = norm_header(header)
    keys = ["inc:" + header]
    parts = header.split("/")
    if len(parts) > 1 and ".." not in parts:
        for k in range(1, min(len(parts) - 1, 2) + 1):
            keys.append("inc:" + "/".join(parts[:k]) + "/*")
    return keys


def defined_names(info):
    """Macro names defined by this line (``#define NAME ...``)."""
    lex = info.lex
    if lex.directive == "define" and lex.idents:
        name = lex.idents[0][0]
        if len(name) >= MIN_IDENT and not cpp.is_qnx_macro(name):
            return (name,)
    return ()


def c_line_keys(info):
    """Construct keys of one :class:`cpp.LineInfo`."""
    lex = info.lex
    keys = set()
    if info.is_cond_directive:
        for name in info.cond_idents:
            if len(name) >= MIN_IDENT and name != "defined" and not cpp.is_qnx_macro(name):
                keys.add("cond:" + name)
        return keys
    if lex.include is not None:
        keys.update(include_keys(lex.include))
        return keys
    for name, _col in lex.idents:
        if len(name) >= MIN_IDENT and not cpp.is_qnx_macro(name):
            keys.add("id:" + name)
    if lex.directive != "define":
        for name in lex.free_calls:
            if len(name) >= MIN_IDENT and not cpp.is_qnx_macro(name):
                keys.add("call:" + name)
    for text, _col in lex.strings:
        keys.update(path_keys(text))
    return keys


def c_lines(lines):
    """Analyse C/C++ lines (a file or one side of a hunk) -> ``[SrcLine]``."""
    out = []
    for info in cpp.annotate(lines):
        out.append(SrcLine(state=info.state, keys=c_line_keys(info),
                           is_cond=info.is_cond_directive, cond=info.cond, chain=info.chain,
                           uncertain=info.uncertain, guard=info.guard, calls=info.lex.free_calls,
                           defines=defined_names(info)))
    return out


# ----------------------------------------------------------------------
# build files (CMake, Make, GN, Meson, Bazel, autoconf ...)
# ----------------------------------------------------------------------
_B_TOKEN = re.compile(r"""
    (?P<flag>(?<![A-Za-z0-9_$}\-])--?[A-Za-z][A-Za-z0-9_+=,.:/-]*)
  | (?P<word>[A-Za-z_][A-Za-z0-9_]*(?:[.+-][A-Za-z0-9_]+)*)
""", re.X)
_B_QNX = re.compile(r"(?<![A-Za-z0-9])(?:qnx|qnxnto|nto)(?![a-z])|__QNX|QNX", re.I)
_B_QNX_WORD = re.compile(r"(?:^|[^A-Za-z0-9])(?:is_)?qnx(?:nto)?(?:$|[^a-z])|QNX", re.I)
_B_NEG = re.compile(
    r"(?:\bNOT\s+\(?[^()]*?|![\s(]*(?:is_)?|!=\s*[\"']?|\bnot\s+\(?[^()]*?)(?:\$\{)?[A-Za-z_.()]*qnx", re.I)
_LINK_CMD = re.compile(r"\b(?:target_link_libraries|link_libraries|list\s*\(\s*APPEND\s+\w*LIBS\w*)\s*\(?", re.I)
_CMAKE_KEYWORDS = frozenset("""PUBLIC PRIVATE INTERFACE debug optimized general LINK_PUBLIC LINK_PRIVATE
LINK_INTERFACE_LIBRARIES APPEND list target_link_libraries link_libraries""".split())
_SIMPLE_LIB = re.compile(r"^[a-z][a-z0-9_+.-]{0,24}$")
_LIB_PATTERNS = (
    re.compile(r"\blibs\s*[+-]?=\s*\[([^\]]*)"),                               # GN
    re.compile(r"find_library\s*\(\s*['\"]([a-z][a-z0-9_+-]*)['\"]"),           # Meson
    re.compile(r"find_library\s*\(\s*\w+\s+(?:NAMES\s+)?([a-z][a-z0-9_+-]*)"),  # CMake
    re.compile(r"AC_CHECK_LIB\s*\(\s*\[?([a-z][a-z0-9_+-]*)"),                   # autoconf
    re.compile(r"AC_SEARCH_LIBS\s*\(\s*\[?\w+\]?\s*,\s*\[?([a-z0-9_+ -]+)"),
)
_LIB_NAME = re.compile(r"[a-z][a-z0-9_+-]*")


def _strip_build_comment(text):
    # "#" starts a comment in CMake, Make, GN, Meson, Bazel and shell
    out = []
    quote = None
    for i, ch in enumerate(text):
        if quote:
            if ch == quote and text[i - 1:i] != "\\":
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#":
            break
        out.append(ch)
    text = "".join(out)
    if text.lstrip().startswith("dnl"):
        return ""
    return text


def build_text_keys(text, in_link=False):
    """Keys of one build-file line.  Returns ``(keys, still_in_link_command)``."""
    text = _strip_build_comment(text)
    keys = set()
    link_from = None
    if in_link:
        link_from = 0
    m = _LINK_CMD.search(text)
    if m:
        link_from = m.end()
    link_to = len(text)
    still = False
    if link_from is not None:
        close = text.find(")", link_from)
        if close == -1:
            still = True
        else:
            link_to = close
    first_word_in_link = bool(m)     # the first word after the command is the target name
    for tok in _B_TOKEN.finditer(text):
        if tok.lastgroup == "flag":
            flag = tok.group().rstrip(",.:/=")
            if flag.startswith("-l") and len(flag) > 2 and not flag.startswith("-ldflags"):
                keys.add("lib:" + flag[2:])
            elif flag.startswith("-D") and len(flag) > 2:
                name = re.split(r"[=,]", flag[2:], maxsplit=1)[0]
                if name and not _B_QNX.search(name):
                    keys.add("def:" + name)
            elif len(flag) <= 48 and not _B_QNX.search(flag):
                keys.add("flag:" + flag)
            continue
        word = tok.group()
        if _B_QNX.search(word):
            continue
        if link_from is not None and link_from <= tok.start() < link_to:
            if first_word_in_link:
                first_word_in_link = False     # the target the libraries are linked to
            else:
                before = text[max(0, tok.start() - 2):tok.start()]
                if word not in _CMAKE_KEYWORDS and _SIMPLE_LIB.match(word) and "{" not in before \
                        and "$" not in before and ":" not in text[tok.end():tok.end() + 1]:
                    keys.add("lib:" + word)
        if len(word) >= MIN_IDENT:
            keys.add("bw:" + word)
    for pattern in _LIB_PATTERNS:
        for m2 in pattern.finditer(text):
            for name in _LIB_NAME.findall(m2.group(1)):
                if not _B_QNX.search(name):
                    keys.add("lib:" + name)
    return keys, still


def _build_cond_value(text, negate=False):
    """``True`` (QNX takes it), ``False`` (QNX does not) or ``None`` for a build condition."""
    if not _B_QNX_WORD.search(text):
        return None
    negative = bool(_B_NEG.search(text))
    if negate:
        negative = not negative
    if re.search(r"\$\((?:findstring|filter)\b", text):
        # Make idiom: ifneq ($(findstring qnx,$(X)),)  means "X mentions qnx"
        negative = not negative
    return not negative


_CM_IF = re.compile(r"^\s*(if|elseif|else|endif)\s*\((.*)$", re.I)
_MK_IF = re.compile(r"^\s*(?:(else)\s+)?(ifeq|ifneq|ifdef|ifndef)\b(.*)$")
_MK_ELSE = re.compile(r"^\s*(else|endif)\s*(?:#.*)?$")
_MESON_IF = re.compile(r"^\s*(if|elif)\s+(.*)$")
_GN_IF = re.compile(r"^\s*(?:\}\s*else\s+)?if\s*\((.*)\)\s*\{\s*$")
_GN_ELSE = re.compile(r"^\s*\}\s*else\s*\{\s*$")


class _BFrame(object):
    __slots__ = ("val", "taken", "brace")

    def __init__(self, val, brace=False):
        self.val = val          # True / False / None for the current branch
        self.taken = val is True
        self.brace = brace      # opened by "{" (GN, Bazel) rather than a keyword


class _BuildConds(object):
    """Nesting of build-file conditions, reduced to "what does QNX get?"."""

    def __init__(self):
        self.frames = []

    def state(self, skip_top=False):
        qnx = False
        frames = self.frames[:-1] if skip_top else self.frames
        for f in frames:
            if f.val is False:
                return OFF
            if f.val is True:
                qnx = True
        return QNX if qnx else ON

    def open(self, val, brace=False):
        self.frames.append(_BFrame(val, brace))

    def _top(self, brace):
        if not self.frames or self.frames[-1].brace != brace:
            self.frames.append(_BFrame(None, brace))    # opened above the fragment
        return self.frames[-1]

    def alt(self, val, brace=False):
        """``elseif`` / ``elif`` / ``else if``."""
        top = self._top(brace)
        if top.taken:
            top.val = False
        else:
            top.val = val
            if val is True:
                top.taken = True

    def otherwise(self, brace=False):
        """``else``: the QNX branch when every earlier branch excluded QNX."""
        top = self._top(brace)
        if top.taken:
            top.val = False
        elif top.val is False:
            top.val = True
            top.taken = True
        else:
            top.val = None

    def close(self, brace=False):
        if self.frames and self.frames[-1].brace == brace:
            self.frames.pop()


def build_lines(lines):
    """Analyse build-file lines -> ``[SrcLine]`` with a light QNX-condition tracker."""
    out = []
    conds = _BuildConds()
    in_link = False
    for raw in lines:
        text = raw.rstrip("\r\n")
        code = _strip_build_comment(text)
        stripped = code.strip()
        keys, in_link = build_text_keys(text, in_link)
        is_cond = True
        gn = _GN_IF.match(code)
        cm = _CM_IF.match(code) if not gn else None
        mk = _MK_IF.match(code) if not (gn or cm) else None
        if gn:
            val = _build_cond_value(gn.group(1))
            if stripped.startswith("}"):
                conds.alt(val, brace=True)
                line_state = conds.state(skip_top=True)
            else:
                line_state = conds.state()
                conds.open(val, brace=True)
        elif _GN_ELSE.match(code):
            conds.otherwise(brace=True)
            line_state = conds.state(skip_top=True)
        elif cm:
            word = cm.group(1).lower()
            if word == "if":
                line_state = conds.state()
                conds.open(_build_cond_value(cm.group(2)))
            elif word == "elseif":
                conds.alt(_build_cond_value(cm.group(2)))
                line_state = conds.state(skip_top=True)
            elif word == "else":
                conds.otherwise()
                line_state = conds.state(skip_top=True)
            else:
                conds.close()
                line_state = conds.state()
        elif mk:
            val = _build_cond_value(mk.group(3), negate=mk.group(2) in ("ifneq", "ifndef"))
            if mk.group(1):          # "else ifeq ..."
                conds.alt(val)
                line_state = conds.state(skip_top=True)
            else:
                line_state = conds.state()
                conds.open(val)
        elif stripped in ("else", "else:") :
            conds.otherwise()
            line_state = conds.state(skip_top=True)
        elif stripped in ("endif", "fi", "endif()"):
            conds.close()
            line_state = conds.state()
        elif _MESON_IF.match(code) and not stripped.endswith("{"):
            # Meson "if cond" / "elif cond"; shell "if ...; then" lands here too
            mm = _MESON_IF.match(code)
            val = _build_cond_value(mm.group(2))
            if mm.group(1) == "elif":
                conds.alt(val)
                line_state = conds.state(skip_top=True)
            else:
                line_state = conds.state()
                conds.open(val)
        else:
            is_cond = False
            if stripped.startswith("}"):
                conds.close(brace=True)
            line_state = conds.state()
            if stripped.endswith("{"):
                conds.open(None, brace=True)        # some other block
        out.append(SrcLine(state=line_state, keys=keys, is_cond=is_cond))
    return out


def analyse_lines(kind, lines):
    """Dispatch on the file kind (``"c"`` or ``"build"``)."""
    if kind == "c":
        return c_lines(lines)
    return build_lines(lines)

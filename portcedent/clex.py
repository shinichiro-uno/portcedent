# SPDX-License-Identifier: Apache-2.0
"""A small, dependency-free lexer for C and C++ source lines.

It does not try to be a compiler front end.  It only needs to answer, for
every physical line, "which identifiers, headers and string literals are real
code here?", while staying correct about

* ``/* ... */`` comments that span lines and ``//`` comments,
* string and character literals (so ``"epoll_wait"`` in a log message is not
  an identifier), including C++ raw strings,
* backslash line continuations (a continued ``#if`` is one directive).

The same lexer is used for whole files (``scan``) and for the fragments that
are visible in a diff hunk (``mine``).  A hunk can start in the middle of a
block comment; :func:`guess_starts_in_comment` detects the common case.
"""
from __future__ import annotations

import re

KEYWORDS = frozenset("""
alignas alignof and and_eq asm auto bitand bitor bool break case catch char char8_t
char16_t char32_t class compl concept const consteval constexpr constinit const_cast
continue co_await co_return co_yield decltype default delete do double dynamic_cast
else enum explicit export extern false float for friend goto if inline int long
mutable namespace new noexcept not not_eq nullptr operator or or_eq private protected
public register reinterpret_cast requires restrict return short signed sizeof static
static_assert static_cast struct switch template this thread_local throw true try
typedef typeid typename union unsigned using virtual void volatile wchar_t while xor
xor_eq override final defined
_Alignas _Alignof _Atomic _Bool _Complex _Generic _Imaginary _Noreturn _Static_assert
_Thread_local __attribute__ __extension__ __inline __inline__ __restrict __restrict__
__volatile__ __const __const__ __signed__ __typeof__ typeof __asm__ __asm
""".split())

DIRECTIVES = frozenset("""
if ifdef ifndef elif elifdef elifndef else endif include include_next define undef
pragma error warning line import
""".split())

_IDENT_START = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_$")
_IDENT_CHARS = _IDENT_START | set("0123456789")
_DIGITS = set("0123456789")
_RAW_OPEN = re.compile(r'(?:u8|u|U|L)?R"([^ ()\\\t\v\f\n]{0,16})\(')
_RAW_WORDS = ("R", "u8R", "uR", "UR", "LR")
_STR_PREFIXES = ("u8", "u", "U", "L")


class Line(object):
    """Lexed content of one physical source line."""

    __slots__ = ("idents", "calls", "free_calls", "strings", "directive", "dargs", "include",
                 "code", "continued")

    def __init__(self):
        self.idents = []       # [(name, column)] identifiers in code (no keywords)
        self.calls = set()     # identifier names directly followed by "("
        self.free_calls = set()  # the calls that are not member / qualified calls
        self.strings = []      # [(text, column)] string literal contents
        self.directive = None  # "if", "ifdef", "include", ... when the line is a directive
        self.dargs = ""        # directive argument text (comments removed)
        self.include = None    # header path of an #include
        self.code = False      # True when the line holds any real token
        self.continued = False  # line is the continuation of a directive


def guess_starts_in_comment(lines):
    """Heuristic for diff hunks: does this fragment begin inside ``/* ... */``?

    True when a ``*/`` appears before any ``/*`` (ignoring string contents is
    not needed for the heuristic to be useful).
    """
    for text in lines:
        close = text.find("*/")
        open_ = text.find("/*")
        if close != -1 and (open_ == -1 or close < open_):
            return True
        if open_ != -1:
            return False
    return False


class Lexer(object):
    """Stateful line-by-line lexer.  Feed lines in file order."""

    def __init__(self, in_comment=False):
        self.in_comment = in_comment
        self.raw_end = None          # closing delimiter while inside a raw string
        self.cont_directive = None   # directive being continued over "\\\n"
        self.cont_buf = None
        self.cont_line = None

    def feed(self, text):
        """Lex one physical line and return a :class:`Line`."""
        ln = Line()
        text = text.rstrip("\r\n")
        i = 0
        n = len(text)
        pieces = []        # code text with comments and literals blanked, for directive args
        trail = []         # last significant tokens: "a" for a word, else the character
        had_code = False
        continuing = self.cont_directive is not None
        first_token_checked = continuing
        directive = self.cont_directive
        if continuing:
            ln.continued = True
            ln.directive = None

        # still inside a raw string from a previous line
        if self.raw_end is not None:
            end = text.find(self.raw_end)
            if end == -1:
                return ln
            i = end + len(self.raw_end)
            self.raw_end = None
            had_code = True

        while i < n:
            ch = text[i]
            if self.in_comment:
                end = text.find("*/", i)
                if end == -1:
                    i = n
                    break
                i = end + 2
                self.in_comment = False
                pieces.append(" ")
                continue
            if ch in " \t\f\v":
                pieces.append(" ")
                i += 1
                continue
            if ch == "/" and i + 1 < n and text[i + 1] == "/":
                # a line comment ending in a backslash continues onto the next
                # line; too rare to model, we just stop here
                break
            if ch == "/" and i + 1 < n and text[i + 1] == "*":
                self.in_comment = True
                i += 2
                continue
            if not first_token_checked:
                first_token_checked = True
                if ch == "#" or (ch == "%" and text[i:i + 2] == "%:"):
                    j = i + (2 if ch == "%" else 1)
                    while j < n and text[j] in " \t":
                        j += 1
                    k = j
                    while k < n and text[k] in _IDENT_CHARS:
                        k += 1
                    word = text[j:k]
                    if word in DIRECTIVES:
                        directive = word
                        ln.directive = word
                        had_code = True
                        i = k
                        if word in ("include", "include_next", "import"):
                            rest = text[k:].strip()
                            m = re.match(r'^[<"]([^>"]+)[>"]', rest)
                            if m:
                                ln.include = m.group(1).strip()
                                # nothing else of interest on an include line
                                tail = rest[m.end():]
                                if "/*" in tail and "*/" not in tail[tail.find("/*"):]:
                                    self.in_comment = True
                                ln.code = True
                                ln.dargs = rest[:m.end()]
                                self.cont_directive = None
                                return ln
                        continue
                    # "#" that is not a directive we know (e.g. stringizing in a macro body)
                    pieces.append("#")
                    i += 1
                    had_code = True
                    continue
            if ch == '"':
                # ordinary string literal (prefix handled with the identifier branch)
                j = i + 1
                buf = []
                while j < n:
                    c = text[j]
                    if c == "\\" and j + 1 < n:
                        buf.append(text[j:j + 2])
                        j += 2
                        continue
                    if c == '"':
                        break
                    buf.append(c)
                    j += 1
                ln.strings.append(("".join(buf), i))
                pieces.append('""')
                had_code = True
                i = j + 1
                continue
            if ch == "'":
                j = i + 1
                while j < n:
                    c = text[j]
                    if c == "\\" and j + 1 < n:
                        j += 2
                        continue
                    if c == "'":
                        break
                    j += 1
                pieces.append("0")
                had_code = True
                i = j + 1
                continue
            if ch in _IDENT_START:
                j = i + 1
                while j < n and text[j] in _IDENT_CHARS:
                    j += 1
                word = text[i:j]
                # string / raw-string prefixes
                if j < n and text[j] == '"' and (word in _STR_PREFIXES or word in _RAW_WORDS):
                    m = _RAW_OPEN.match(text, i) if word in _RAW_WORDS else None
                    if m:
                        closing = ")" + m.group(1) + '"'
                        start = m.end()
                        end = text.find(closing, start)
                        had_code = True
                        pieces.append('""')
                        if end == -1:
                            ln.strings.append((text[start:], i))
                            self.raw_end = closing
                            i = n
                        else:
                            ln.strings.append((text[start:end], i))
                            i = end + len(closing)
                        continue
                    if word in _STR_PREFIXES:
                        i = j      # fall through to the '"' branch on the next loop
                        continue
                had_code = True
                pieces.append(word)
                if word not in KEYWORDS or directive in ("if", "ifdef", "ifndef", "elif",
                                                         "elifdef", "elifndef"):
                    if word not in KEYWORDS:
                        ln.idents.append((word, i))
                        k = j
                        while k < n and text[k] in " \t":
                            k += 1
                        if k < n and text[k] == "(":
                            ln.calls.add(word)
                            if not _is_member(trail):
                                ln.free_calls.add(word)
                trail.append("a")
                i = j
                continue
            if ch in _DIGITS or (ch == "." and i + 1 < n and text[i + 1] in _DIGITS):
                j = i + 1
                while j < n and (text[j] in _IDENT_CHARS or text[j] in ".'" or
                                 (text[j] in "+-" and text[j - 1] in "eEpP")):
                    j += 1
                pieces.append(text[i:j])
                had_code = True
                i = j
                continue
            # punctuation
            pieces.append(ch)
            trail.append(ch)
            had_code = True
            i += 1

        ln.code = had_code
        stripped = text.rstrip()
        ends_with_backslash = stripped.endswith("\\") and not self.in_comment
        if directive is not None:
            args = "".join(pieces)
            if ends_with_backslash and args.rstrip().endswith("\\"):
                args = args.rstrip()[:-1]
            ln.dargs = args
            if ends_with_backslash:
                self.cont_directive = directive
            else:
                self.cont_directive = None
        else:
            self.cont_directive = None
        return ln


def _is_member(trail):
    """Is the word that comes next a member or a qualified name (``a.b``, ``a->b``, ``A::b``)?"""
    if not trail:
        return False
    last = trail[-1]
    if last == ".":
        return True
    if len(trail) >= 2:
        if last == ">" and trail[-2] == "-":
            return True
        if last == ":" and trail[-2] == ":":
            # "::name" with nothing in front is the global scope: a free call
            return len(trail) >= 3 and trail[-3] in ("a", ">")
    return False


def lex_lines(lines, in_comment=False):
    """Lex a list of physical lines; returns a list of :class:`Line`."""
    lx = Lexer(in_comment=in_comment)
    return [lx.feed(t) for t in lines]


def logical_directives(lexed):
    """Join continued directive lines.

    Returns a list with one entry per physical line: ``None`` for non-directive
    lines and for continuation lines, or ``(name, full_argument_text)`` on the
    line where a directive starts.
    """
    out = [None] * len(lexed)
    i = 0
    while i < len(lexed):
        ln = lexed[i]
        if ln.directive:
            args = [ln.dargs]
            j = i + 1
            while j < len(lexed) and lexed[j].continued:
                args.append(lexed[j].dargs)
                j += 1
            out[i] = (ln.directive, " ".join(a.strip() for a in args).strip())
            i = j
        else:
            i += 1
    return out

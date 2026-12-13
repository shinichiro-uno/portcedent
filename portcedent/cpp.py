# SPDX-License-Identifier: Apache-2.0
"""Which preprocessor branches does a QNX 8.0 build compile?

``#if`` conditions are evaluated in three-valued logic (true / false /
unknown) under two tiny *target models*:

``qnx``    the target is QNX: macros that identify a QNX target are defined
           (``__QNX__`` and ``__QNXNTO__`` are predefined by the QNX compiler
           drivers; project spellings such as ``OS_QNX`` or
           ``BUILDFLAG(IS_QNX)`` are recognised by name), compiler-predefined
           macros of *other* operating systems and C libraries
           (``__linux__``, ``_WIN32``, ``__APPLE__``, ``__GLIBC__`` ...) are
           not, everything else (``HAVE_EPOLL``, version checks) is unknown.
``other``  the target is anything but QNX: QNX macros are undefined and all
           other macros are unknown.

Every line then gets one of three states:

``off``  certainly not compiled for QNX (false in the ``qnx`` model),
``qnx``  QNX-specific code: unreachable in the ``other`` model, or selected
         by a condition that a QNX macro makes true,
``on``   anything else: compiled for QNX, or decided by something we cannot
         know (``uncertain`` tells the two apart).

This is the only place where the tool "knows" anything about QNX by hand; the
porting knowledge itself is mined from real ports.
"""
from __future__ import annotations

import re

from .clex import lex_lines, logical_directives, guess_starts_in_comment

# Predefined by compilers for targets that are not QNX.  A QNX build never has
# them (QNX ships its own C library, so __GLIBC__ and friends are absent too).
OTHER_TARGET_MACROS = frozenset("""
__linux__ __linux linux __gnu_linux__ __ANDROID__ ANDROID __ANDROID_API__ __BIONIC__
_WIN32 _WIN64 WIN32 WIN64 __WIN32__ __WIN64__ __WINDOWS__ _WINDOWS __CYGWIN__ __CYGWIN32__
__MINGW32__ __MINGW64__ _MSC_VER __MSYS__ _WIN32_WCE WINAPI_FAMILY
__APPLE__ __MACH__ __MACOSX__ __DARWIN__ TARGET_OS_MAC TARGET_OS_IPHONE TARGET_OS_OSX
__FreeBSD__ __FreeBSD_kernel__ __NetBSD__ __OpenBSD__ __DragonFly__ __bsdi__ __MidnightBSD__
__sun __sun__ __SVR4 __svr4__ __hpux __hpux__ _AIX __aix__ __MVS__ __OS2__ __OS400__ __TOS_MVS__
__HAIKU__ __BEOS__ __EMSCRIPTEN__ __wasi__ __wasm__ __Fuchsia__ __FUCHSIA__ __VXWORKS__ __vxworks
__NuttX__ __ZEPHYR__ __GNU__ __gnu_hurd__ __CloudABI__ __serenity__ __redox__ __OHOS__
__GLIBC__ __GLIBC_MINOR__ __GNU_LIBRARY__ __UCLIBC__ __MUSL__ __NEWLIB__ __MSVCRT__
__native_client__ __nacl__ __SWITCH__ __PS4__ __ORBIS__ __sgi __osf__ __ultrix__ __minix
__DJGPP__ __MSDOS__ _XBOX __INTEGRITY __ghs__ __rtems__ __ECOS __SYMBIAN32__ __amigaos__
""".split())

QNX_MACROS = frozenset("__QNX__ __QNXNTO__ __QNX __QNXNTO QNX __NTO__ _NTO_VERSION".split())
_QNX_TOKEN = re.compile(r"(?:^|_)QNX(?:NTO)?(?:[0-9]*)(?:_|$)")
_NOT_PLATFORM = frozenset(["_QNX_SOURCE", "__EXT_QNX", "__QNX_SOURCE"])

TRUE, FALSE = True, False


def is_qnx_macro(name):
    """Does this macro name identify "the target is QNX"?"""
    if name in QNX_MACROS:
        return True
    if name in _NOT_PLATFORM:
        return False
    if not name.isupper() and not name.startswith("__"):
        # mixed-case project macros such as "is_qnx" are handled by callers
        return bool(re.search(r"(?:^|_)(?:is|os|target|platform)_qnx(?:_|$)", name, re.I))
    return bool(_QNX_TOKEN.search(name.upper()))


def is_other_target_macro(name):
    return name in OTHER_TARGET_MACROS


class Value(object):
    """A three-valued truth value plus "decided by a QNX macro"."""

    __slots__ = ("v", "qnx")

    def __init__(self, v, qnx=False):
        self.v = v          # True / False / None (unknown)
        self.qnx = qnx      # True when a QNX macro took part in deciding v

    def __repr__(self):
        return "Value(%r, qnx=%r)" % (self.v, self.qnx)


def _and(a, b):
    if a.v is False and b.v is False:
        return Value(False, a.qnx or b.qnx)
    if a.v is False:
        return Value(False, a.qnx)
    if b.v is False:
        return Value(False, b.qnx)
    if a.v is True and b.v is True:
        return Value(True, a.qnx or b.qnx)
    return Value(None, False)


def _or(a, b):
    if a.v is True and b.v is True:
        return Value(True, a.qnx or b.qnx)
    if a.v is True:
        return Value(True, a.qnx)
    if b.v is True:
        return Value(True, b.qnx)
    if a.v is False and b.v is False:
        return Value(False, a.qnx or b.qnx)
    return Value(None, False)


def _not(a):
    if a.v is None:
        return Value(None, False)
    return Value(not a.v, a.qnx)


_TOKEN = re.compile(r"""
    (?P<id>[A-Za-z_$][A-Za-z0-9_$]*)
  | (?P<num>0[xX][0-9a-fA-F']+[uUlL]*|[0-9][0-9']*[uUlL]*)
  | (?P<op>\|\||&&|==|!=|<=|>=|<<|>>|[-+*/%<>!~^&|?:(),])
  | (?P<other>\S)
""", re.X)

_BINOPS = frozenset(["==", "!=", "<=", ">=", "<", ">", "<<", ">>", "+", "-", "*", "/", "%",
                     "&", "|", "^", "?", ":"])


class _Parser(object):
    def __init__(self, text, model):
        self.model = model
        self.toks = [(m.lastgroup, m.group()) for m in _TOKEN.finditer(text)]
        self.i = 0
        self.idents = []

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else (None, None)

    def take(self):
        tok = self.peek()
        self.i += 1
        return tok

    def parse(self):
        if not self.toks:
            return Value(None)
        val = self.p_or()
        if self.i < len(self.toks):
            # trailing tokens we could not parse: stay on the safe side
            for kind, text in self.toks[self.i:]:
                if kind == "id":
                    self.idents.append(text)
            return Value(None)
        return val

    def p_or(self):
        val = self.p_and()
        while self.peek()[1] == "||":
            self.take()
            val = _or(val, self.p_and())
        return val

    def p_and(self):
        val = self.p_cmp()
        while self.peek()[1] == "&&":
            self.take()
            val = _and(val, self.p_cmp())
        return val

    def p_cmp(self):
        val = self.p_unary()
        seen_op = False
        while self.peek()[1] in _BINOPS:
            self.take()
            self.p_unary()
            seen_op = True
        if seen_op:
            return Value(None)
        return val

    def p_unary(self):
        kind, text = self.peek()
        if text == "!":
            self.take()
            return _not(self.p_unary())
        if text in ("-", "+", "~"):
            self.take()
            self.p_unary()
            return Value(None)
        return self.p_primary()

    def _skip_parens(self):
        """Consume a balanced "( ... )" and return the identifiers inside."""
        inner = []
        depth = 0
        while self.i < len(self.toks):
            kind, text = self.take()
            if text == "(":
                depth += 1
            elif text == ")":
                depth -= 1
                if depth == 0:
                    break
            elif kind == "id":
                inner.append(text)
        return inner

    def p_primary(self):
        kind, text = self.take()
        if kind is None:
            return Value(None)
        if text == "(":
            val = self.p_or()
            if self.peek()[1] == ")":
                self.take()
            return val
        if kind == "num":
            try:
                return Value(int(text.rstrip("uUlL").replace("'", ""), 0) != 0)
            except ValueError:
                return Value(None)
        if kind == "id":
            if text == "defined":
                nk, nt = self.peek()
                name = None
                if nt == "(":
                    self.take()
                    nk, nt = self.take()
                    name = nt if nk == "id" else None
                    if self.peek()[1] == ")":
                        self.take()
                elif nk == "id":
                    self.take()
                    name = nt
                if name is None:
                    return Value(None)
                self.idents.append(name)
                return _macro_value(name, self.model)
            if self.peek()[1] == "(":
                inner = self._skip_parens()
                self.idents.append(text)
                self.idents.extend(inner)
                # BUILDFLAG(IS_QNX), V8_OS(QNX) and friends
                if text.startswith("__has") or text == "__GNUC_PREREQ":
                    return Value(None)
                if is_qnx_macro(text) or any(is_qnx_macro(x) for x in inner):
                    return Value(self.model == QNX_MODEL, True)
                if text == "__GLIBC_PREREQ" and self.model == QNX_MODEL:
                    return Value(False)
                return Value(None)
            self.idents.append(text)
            return _macro_value(text, self.model)
        return Value(None)


QNX_MODEL, OTHER_MODEL = "qnx", "other"


def _macro_value(name, model=QNX_MODEL):
    if is_qnx_macro(name):
        return Value(model == QNX_MODEL, True)
    if model == QNX_MODEL and is_other_target_macro(name):
        return Value(False)
    return Value(None)


def eval_condition(text, model=QNX_MODEL):
    """Evaluate a ``#if`` expression.  Returns ``(Value, identifiers)``."""
    parser = _Parser(text, model)
    try:
        val = parser.parse()
    except (IndexError, RecursionError):
        val = Value(None)
    return val, parser.idents


def directive_condition(name, args, model=QNX_MODEL):
    """Value and identifiers of an ``#if/#ifdef/#ifndef/#elif...`` directive."""
    args = args.strip()
    if name in ("ifdef", "elifdef", "ifndef", "elifndef"):
        ident = args.split()[0] if args.split() else ""
        ident = re.sub(r"[^A-Za-z0-9_$].*$", "", ident)
        val = _macro_value(ident, model) if ident else Value(None)
        if name in ("ifndef", "elifndef"):
            val = _not(val)
        return val, ([ident] if ident else [])
    return eval_condition(args, model)


class _Frame(object):
    __slots__ = ("any_true", "all_false", "cur")

    def __init__(self, cur, all_false=None):
        self.cur = cur                 # Value of the branch we are in
        self.any_true = cur.v is True  # an earlier branch is certainly taken
        # all branches so far are certainly not taken
        self.all_false = (cur.v is False) if all_false is None else all_false


OFF, ON, QNX = "off", "on", "qnx"


class CondStack(object):
    """Tracks nested conditionals under one target model."""

    def __init__(self, model=QNX_MODEL):
        self.model = model
        self.frames = []

    def directive(self, name, args):
        """Update the stack for a conditional directive.

        Returns ``(Value, identifiers)`` for directives that carry a condition,
        else ``None``.
        """
        if name in ("if", "ifdef", "ifndef"):
            val, idents = directive_condition(name, args, self.model)
            self.frames.append(_Frame(val))
            return val, idents
        if name in ("elif", "elifdef", "elifndef"):
            real = {"elif": "if", "elifdef": "ifdef", "elifndef": "ifndef"}[name]
            val, idents = directive_condition(real, args, self.model)
            if not self.frames:
                # the opening #if is above the fragment: earlier branches unknown
                self.frames.append(_Frame(Value(None), all_false=False))
            frame = self.frames[-1]
            if frame.any_true:
                cur = Value(False, frame.cur.qnx)
            elif frame.all_false:
                cur = val
            elif val.v is False:
                cur = val
            else:
                cur = Value(None)
            frame.cur = cur
            if cur.v is True:
                frame.any_true = True
            if cur.v is not False:
                frame.all_false = False
            return val, idents
        if name == "else":
            if not self.frames:
                self.frames.append(_Frame(Value(None), all_false=False))
                return None
            frame = self.frames[-1]
            if frame.any_true:
                frame.cur = Value(False, frame.cur.qnx)
            elif frame.all_false:
                frame.cur = Value(True, frame.cur.qnx)
                frame.any_true = True
                frame.all_false = False
            else:
                frame.cur = Value(None)
            return None
        if name == "endif":
            if self.frames:
                self.frames.pop()
            return None
        return None

    def state(self, skip_top=False):
        """``(state, uncertain)`` for a line at the current nesting."""
        qnx = False
        uncertain = False
        frames = self.frames[:-1] if skip_top else self.frames
        for frame in frames:
            if frame.cur.v is False:
                return OFF, False
            if frame.cur.v is None:
                uncertain = True
            elif frame.cur.qnx:
                qnx = True
        return (QNX if qnx else ON), uncertain

    def depth(self):
        return len(self.frames)


class Chain(object):
    """One ``#if ... #elif ... #else ... #endif`` group."""

    __slots__ = ("open_idx", "members", "has_else", "end_idx", "opened_above", "qnx_aware")

    def __init__(self, open_idx, opened_above=False):
        self.open_idx = open_idx        # line index of the #if, or -1
        self.members = []               # [(line_idx, directive, args, Value, idents)]
        self.has_else = False
        self.end_idx = None             # line index of the #endif, None if not seen
        self.opened_above = opened_above
        self.qnx_aware = False          # some condition of the chain names a QNX macro


class LineInfo(object):
    """Lexed line plus its state in a QNX build."""

    __slots__ = ("lex", "state", "uncertain", "cond", "cond_idents", "is_cond_directive",
                 "chain", "guard")

    def __init__(self, lex):
        self.lex = lex
        self.state = ON
        self.uncertain = False
        self.cond = None            # Value (qnx model) when this line carries a condition
        self.cond_idents = ()
        self.is_cond_directive = False
        self.chain = None           # Chain for conditional directive lines
        self.guard = None           # innermost enclosing condition text, for messages


_COND_DIRECTIVES = frozenset(["if", "ifdef", "ifndef", "elif", "elifdef", "elifndef", "else", "endif"])
_OPENERS = frozenset(["if", "ifdef", "ifndef"])


def _combine(qstack, ostack, skip_top=False):
    state, uncertain = qstack.state(skip_top)
    if state == OFF:
        return OFF, False
    if ostack.state(skip_top)[0] == OFF:
        return QNX, uncertain
    return state, uncertain


def annotate(lines, in_comment=None):
    """Lex ``lines`` and attach the QNX build state to each of them.

    ``lines`` is a list of physical source lines (a whole file, or the
    pre-/post-image of a diff hunk).  Returns a list of :class:`LineInfo`.
    """
    if in_comment is None:
        in_comment = guess_starts_in_comment(lines)
    lexed = lex_lines(lines, in_comment=in_comment)
    logical = logical_directives(lexed)
    qstack = CondStack(QNX_MODEL)
    ostack = CondStack(OTHER_MODEL)
    chains = []     # open chains, innermost last
    guards = []     # condition texts, parallel to chains
    out = []
    prev_directive = None    # LineInfo of the directive a continuation line belongs to
    for idx, lex in enumerate(lexed):
        info = LineInfo(lex)
        d = logical[idx]
        if lex.continued and prev_directive is not None:
            # continuation of a multi-line directive: same standing as its first line
            info.state, info.uncertain = prev_directive.state, prev_directive.uncertain
            info.is_cond_directive = prev_directive.is_cond_directive
            info.chain = prev_directive.chain
            out.append(info)
            continue
        prev_directive = info if lex.directive else None
        if d is not None and d[0] in _COND_DIRECTIVES:
            name, args = d
            info.is_cond_directive = True
            res = None
            if name in _OPENERS:
                info.state, info.uncertain = _combine(qstack, ostack)
                res = qstack.directive(name, args)
                ostack.directive(name, args)
                chain = Chain(idx)
                chains.append(chain)
                guards.append("#%s %s" % (name, args))
            elif name == "endif":
                qstack.directive(name, args)
                ostack.directive(name, args)
                chain = chains.pop() if chains else Chain(-1, opened_above=True)
                chain.end_idx = idx
                if guards:
                    guards.pop()
                info.state, info.uncertain = _combine(qstack, ostack)
            else:
                if not chains or qstack.depth() == 0:
                    chain = Chain(-1, opened_above=True)
                    chains.append(chain)
                    guards.append("")
                chain = chains[-1]
                res = qstack.directive(name, args)
                ostack.directive(name, args)
                if name == "else":
                    chain.has_else = True
                    guards[-1] = "#else of " + (guards[-1] or "a condition above")
                else:
                    guards[-1] = "#%s %s" % (name, args)
                info.state, info.uncertain = _combine(qstack, ostack, skip_top=True)
            info.chain = chain
            if res is not None:
                info.cond, idents = res
                info.cond_idents = tuple(idents)
                chain.members.append((idx, name, args, info.cond, info.cond_idents))
                if any(is_qnx_macro(x) for x in idents):
                    chain.qnx_aware = True
        else:
            info.state, info.uncertain = _combine(qstack, ostack)
            if guards:
                info.guard = guards[-1]
        out.append(info)
    return out

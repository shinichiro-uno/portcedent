# SPDX-License-Identifier: Apache-2.0
"""The C/C++ line lexer: what counts as code, and what does not."""
import unittest

from portcedent import clex


def lex(text):
    return clex.lex_lines(text.splitlines())


class LexerTest(unittest.TestCase):
    def test_comments_and_strings_hold_no_identifiers(self):
        lines = lex('/* epoll_wait(1) */\n'
                    'int a = 1; // timerfd_create(2)\n'
                    'const char *s = "signalfd(3)";\n')
        names = [name for line in lines for name, _col in line.idents]
        self.assertEqual(names, ["a", "s"])
        self.assertEqual(lines[2].strings, [("signalfd(3)", 16)])

    def test_block_comment_spans_lines(self):
        lines = lex("int v = 1; /* open\n   still_comment(1);\n*/ int real_call(void);\n")
        self.assertEqual(lines[1].idents, [])
        self.assertEqual(sorted(lines[2].calls), ["real_call"])

    def test_calls_and_member_calls(self):
        line = lex("n = epoll_wait(e->fd, buf, 8, -1) + e->ops.close(e) + obj.signalfd;")[0]
        self.assertEqual(sorted(line.calls), ["close", "epoll_wait"])
        # a member function is not a call of the C library function of that name
        self.assertEqual(sorted(line.free_calls), ["epoll_wait"])
        self.assertIn(("signalfd", 58), line.idents)

    def test_scoped_call_is_not_a_free_call(self):
        line = lex("x = y ? foo::bar(1) : ns::baz;")[0]
        self.assertEqual(sorted(line.calls), ["bar"])
        self.assertEqual(sorted(line.free_calls), [])

    def test_columns_are_zero_based_offsets(self):
        line = lex("    return gettid();")[0]
        self.assertEqual(line.idents, [("gettid", 11)])

    def test_raw_string(self):
        line = lex('const char *s = R"x(epoll_wait( " )x"; int k = after_raw(1);')[0]
        self.assertEqual(sorted(line.calls), ["after_raw"])
        self.assertEqual(line.strings, [('epoll_wait( " ', 16)])

    def test_escaped_quote_and_char_literal(self):
        line = lex("char c = '\"'; int n = strlen(\"a\\\"b\");")[0]
        self.assertEqual(sorted(line.calls), ["strlen"])
        self.assertEqual([text for text, _col in line.strings], ['a\\"b'])

    def test_include_forms(self):
        lines = lex('#include <sys/epoll.h>\n#  include   "local.h"  // why\n#include MACRO_HEADER\n')
        self.assertEqual([l.include for l in lines], ["sys/epoll.h", "local.h", None])
        self.assertEqual([l.directive for l in lines], ["include"] * 3)

    def test_continued_macro_body(self):
        lines = lex("#define WRAP(x) \\\n    wrapped_call(x)\nint after;\n")
        self.assertEqual(lines[0].directive, "define")
        self.assertTrue(lines[1].continued)
        self.assertFalse(lines[2].continued)

    def test_logical_directive_joins_continuation_lines(self):
        lines = lex("#if defined(A) && \\\n    defined(B)\nint x;\n#endif\n")
        self.assertEqual(clex.logical_directives(lines),
                         [("if", "defined(A) && defined(B)"), None, None, ("endif", "")])

    def test_guess_starts_in_comment(self):
        # a diff hunk can start in the middle of a block comment
        self.assertTrue(clex.guess_starts_in_comment([" * text", " * more", " */", "int a;"]))
        self.assertFalse(clex.guess_starts_in_comment(["int a;", "/* x */"]))

    def test_keywords_are_not_identifiers(self):
        line = lex("if (sizeof(int) == 4) return while_done(1);")[0]
        self.assertEqual([name for name, _col in line.idents], ["while_done"])
        self.assertEqual(sorted(line.calls), ["while_done"])


if __name__ == "__main__":
    unittest.main()

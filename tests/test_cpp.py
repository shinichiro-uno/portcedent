# SPDX-License-Identifier: Apache-2.0
"""The preprocessor model: which lines does a QNX build compile?"""
import unittest

from portcedent import cpp
from portcedent.cpp import OFF, ON, QNX


def states(text):
    return [info.state for info in cpp.annotate(text.splitlines())]


class ConditionTest(unittest.TestCase):
    def value(self, text):
        return cpp.eval_condition(text)[0].v

    def test_qnx_macros_are_true(self):
        self.assertIs(self.value("defined(__QNX__)"), True)
        self.assertIs(self.value("__QNXNTO__"), True)
        self.assertIs(self.value("!defined(__QNX__)"), False)

    def test_other_targets_are_false(self):
        for macro in ("__linux__", "__APPLE__", "_WIN32", "__ANDROID__"):
            self.assertIs(self.value("defined(%s)" % macro), False, macro)

    def test_unknown_macros_stay_unknown(self):
        self.assertIsNone(self.value("FOO > 3"))
        self.assertIsNone(self.value("defined(__unix__)"))

    def test_logic(self):
        self.assertIs(self.value("defined(__linux__) || defined(__QNX__)"), True)
        self.assertIs(self.value("defined(__linux__) && defined(HAVE_X)"), False)
        self.assertIsNone(self.value("defined(__QNX__) && defined(HAVE_X)"))
        self.assertIs(self.value("0"), False)
        self.assertIs(self.value("1"), True)

    def test_condition_reports_the_macros_it_tests(self):
        value, names = cpp.eval_condition("defined(__linux__) || defined(__QNX__)")
        self.assertEqual(names, ["__linux__", "__QNX__"])
        self.assertTrue(value.qnx)

    def test_is_qnx_macro(self):
        for name in ("__QNX__", "__QNXNTO__", "QNX", "Q_OS_QNX", "HAVE_QNX_FOO", "CONFIG_QNX"):
            self.assertTrue(cpp.is_qnx_macro(name), name)
        # feature-test macros and look-alikes say nothing about the target
        for name in ("_QNX_SOURCE", "EQNX", "__linux__", "QNXT"):
            self.assertFalse(cpp.is_qnx_macro(name), name)

    def test_is_other_target_macro(self):
        self.assertTrue(cpp.is_other_target_macro("__linux__"))
        self.assertFalse(cpp.is_other_target_macro("__QNX__"))


class AnnotateTest(unittest.TestCase):
    def test_linux_qnx_else_chain(self):
        got = states("#if defined(__linux__)\n"
                     "a();\n"
                     "#elif defined(__QNX__)\n"
                     "b();\n"
                     "#else\n"
                     "c();\n"
                     "#endif\n"
                     "d();\n")
        self.assertEqual(got, [ON, OFF, ON, QNX, ON, OFF, ON, ON])

    def test_ifndef_qnx_is_off(self):
        self.assertEqual(states("#ifndef __QNX__\na();\n#else\nb();\n#endif\n"),
                         [ON, OFF, ON, QNX, ON])

    def test_if_zero_and_unknown(self):
        got = states("#if 0\ndead();\n#endif\n#if FOO > 2\nmaybe();\n#endif\n")
        self.assertEqual(got, [ON, OFF, ON, ON, ON, ON])

    def test_nested_inside_qnx_branch(self):
        got = states("#ifdef __QNX__\n#if defined(__aarch64__)\nq();\n#endif\n#else\nl();\n#endif\n")
        self.assertEqual(got, [ON, QNX, QNX, QNX, ON, OFF, ON])

    def test_nested_off_stays_off(self):
        got = states("#ifdef __linux__\n#ifdef __QNX__\nx();\n#endif\n#endif\n")
        self.assertEqual(got[2], OFF)

    def test_chain_knows_whether_it_names_qnx(self):
        infos = cpp.annotate("#if defined(__linux__)\na();\n#elif defined(__QNX__)\nb();\n#endif\n"
                             "#if defined(__linux__)\nc();\n#endif\n".splitlines())
        self.assertTrue(infos[0].chain.qnx_aware)
        self.assertFalse(infos[5].chain.qnx_aware)
        self.assertEqual(infos[0].cond_idents, ("__linux__",))

    def test_guard_names_the_enclosing_test(self):
        infos = cpp.annotate("#ifndef __QNX__\nint h(void);\n#endif\n".splitlines())
        self.assertEqual(infos[1].guard, "#ifndef __QNX__")

    def test_unbalanced_fragment_does_not_crash(self):
        # a diff hunk may start after the #if that an #else belongs to
        got = states("#else\na();\n#endif\nb();\n")
        self.assertEqual(len(got), 4)
        self.assertEqual(got[3], ON)


if __name__ == "__main__":
    unittest.main()

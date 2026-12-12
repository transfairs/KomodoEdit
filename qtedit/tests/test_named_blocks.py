import unittest

from qtedit import named_blocks

PY = "import os\n\nclass A:\n    def f(self):\n        pass\n\ndef g(x):\n    return x\n"


class NamedBlocksTestCase(unittest.TestCase):
    def test_python_next_previous_wrap(self):
        regex = named_blocks.regex_for("Python")
        first = named_blocks.find_function(PY, regex, 0, 0, False)
        self.assertEqual(PY[slice(*first)], "class A:")
        second = named_blocks.find_function(PY, regex, *first, False)
        self.assertEqual(PY[slice(*second)], "    def f(self):")
        third = named_blocks.find_function(PY, regex, *second, False)
        self.assertEqual(PY[slice(*third)], "def g(x):")
        self.assertEqual(named_blocks.find_function(PY, regex, *third, False), first)
        self.assertEqual(named_blocks.find_function(PY, regex, *first, True), third)

    def test_find_all(self):
        hits = named_blocks.find_all("y.py", PY, named_blocks.regex_for("Python3"))
        self.assertEqual([h.line_no for h in hits], [3, 4, 7])

    def test_javascript_and_unknown(self):
        js = "var x = 1;\nfunction foo() {}\nobj.bar = function () {};\n"
        hits = named_blocks.find_all("a.js", js, named_blocks.regex_for("JavaScript"))
        self.assertEqual([h.line_no for h in hits], [2, 3])
        self.assertIsNone(named_blocks.regex_for("Text"))
        self.assertEqual(named_blocks.description_for("Perl"), "Perl subs and packages")

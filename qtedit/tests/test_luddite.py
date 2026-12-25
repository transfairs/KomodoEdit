import filecmp
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import build_udl_lexers  # noqa: E402
from qtedit.udl import lexers  # noqa: E402
from qtedit.udl.lexres import find_lexres_for_language, parse_lexres  # noqa: E402
from qtedit.udl.luddite import LudditeError, compile_udl  # noqa: E402


class ShippedLexersTestCase(unittest.TestCase):
    """qtedit/udl/lexers is what src/udl compiles to (byte for byte the
    files Komodo's own build made with Python 2 luddite)."""

    def test_up_to_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            built = build_udl_lexers.build(tmp)
            self.assertEqual(len(built), len(lexers.LANGUAGES))
            for path in built:
                shipped = os.path.join(lexers.DIR, os.path.basename(path))
                self.assertTrue(filecmp.cmp(path, shipped, shallow=False),
                                f"{os.path.basename(path)} differs: run tools/build_udl_lexers.py")
            self.assertEqual(sorted(os.listdir(tmp)),
                             sorted(n for n in os.listdir(lexers.DIR) if n.endswith(".lexres")))

    def test_every_language_found_and_readable(self):
        for language, _udl in lexers.LANGUAGES:
            path = find_lexres_for_language(language)
            self.assertIsNotNone(path, language)
            parse_lexres(path)
        self.assertTrue(find_lexres_for_language("Komodo Snippet").endswith("Komodo_Snippet.lexres"))
        self.assertIsNone(find_lexres_for_language("Python"))


class CompileTestCase(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write(self, name, text):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", newline="\n") as f:
            f.write(text)
        return path

    def test_include_beside_the_main_file(self):
        self.write("tiny-lex.udl",
                   "family markup\ninitial IN_M_DEFAULT\nstate IN_M_DEFAULT:\n/./ : paint(upto, M_DEFAULT)\n")
        main = self.write("tiny-mainlex.udl", 'language "Tiny One"\ninclude "tiny-lex.udl"\n')
        out = compile_udl(main, os.path.join(self.tmp.name, "out"))
        self.assertEqual(os.path.basename(out), "Tiny_One.lexres")
        with open(out, encoding="latin-1") as f:
            self.assertTrue(f.readline().startswith("1:lexer resource"))

    def test_syntax_error(self):
        main = self.write("bad.udl", 'language "Bad"\nstate : : :\n')
        with self.assertRaises(LudditeError):
            compile_udl(main, self.tmp.name)


if __name__ == "__main__":
    unittest.main()

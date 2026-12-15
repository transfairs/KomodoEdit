import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import abbrev, main_window  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402
from qtedit.toolbox import model  # noqa: E402

_app = QApplication.instance() or QApplication([])


def item(name, language, path, auto=False, value="x"):
    return model.ToolboxItem(name=name, type=model.SNIPPET, value=value, path=path, language=language,
                             data={"auto_abbreviation": "true" if auto else "false"})


class LookupTestCase(unittest.TestCase):
    def setUp(self):
        self.items = []
        tree = model.ToolboxFolder("tools", "/t", items=self.items)
        self.abbrevs = abbrev.Abbreviations(lambda: [tree])

    def test_rank_project_then_toolbox_then_samples(self):
        sample = item("if", "Python", "/t/Abbreviations/Python/if.ktf")
        own = item("if", "Python", "/t/mine/if.komodotool")
        project = item("if", "Python", "/p/.komodotools/if.komodotool")
        self.assertIs(abbrev.rank([sample, own]), own)
        self.assertIs(abbrev.rank([project, sample, own]), project)
        self.assertIsNone(abbrev.rank([]))

    def test_language_fallbacks(self):
        self.items += [item("main", "Python-common", "/t/Abbreviations/a.ktf"),
                       item("hdr", "General", "/t/Abbreviations/b.ktf"),
                       item("ul", "HTML-common", "/t/Abbreviations/c.ktf", auto=True)]
        self.abbrevs.invalidate()
        self.assertEqual(self.abbrevs.find("main", "Python3").language, "Python-common")
        self.assertIsNone(self.abbrevs.find("main", "Ruby"))
        self.assertEqual(self.abbrevs.find("hdr", "Ruby").language, "General")
        # The sub-language decides (JavaScript inside HTML gets no HTML ones).
        self.assertIsNone(self.abbrevs.find("ul", "HTML5", "JavaScript", auto=True))
        self.assertIsNotNone(self.abbrevs.find("ul", "HTML5", auto=True))
        self.assertIsNone(self.abbrevs.find("ul", "HTML5", auto=False))
        self.assertEqual(self.abbrevs.auto_names(), {"ul"})

    def test_trigger_characters_are_unescaped(self):
        self.assertEqual(abbrev.backslash_unescape(r"! \t@\\|"), "! \t@\\|")


class ExpandTestCase(unittest.TestCase):
    def setUp(self):
        self.items = [item("pr", "Python", "/t/pr.komodotool", value="print([[%tabstop:x]])"),
                      item("fo", "Python", "/t/fo.komodotool", auto=True, value="for [[%tabstop:i]]:")]
        tree = model.ToolboxFolder("tools", "/t", items=self.items)
        self.abbrevs = abbrev.Abbreviations(lambda: [tree])
        self.ed = CodeEditor()
        self.assertTrue(self.ed.set_komodo_language("Python"))

    def tearDown(self):
        self.ed.deleteLater()

    def text(self):
        return bytes(self.ed.getText(self.ed.length() + 1)).decode().rstrip("\0")

    def insert(self, ed, found):
        return abbrev.insert_item(ed, found, prefs={})

    def test_expand_before_the_caret(self):
        self.ed.setText("x = pr")
        self.ed.gotoPos(6)
        self.assertEqual(self.abbrevs.expand(self.ed, self.insert), (True, None))
        self.assertEqual(self.text(), "x = print(x)")
        self.assertEqual((self.ed.selectionStart(), self.ed.selectionEnd()), (10, 11))

    def test_expand_reports_misses(self):
        self.ed.setText("x = zz")
        self.ed.gotoPos(6)
        self.assertEqual(self.abbrevs.expand(self.ed, self.insert), (False, "No 'zz' abbreviation was found."))
        self.ed.setText("x = ")
        self.ed.gotoPos(4)
        self.assertEqual(self.abbrevs.expand(self.ed, self.insert),
                         (False, "No abbreviation at the current position."))

    def test_auto_only_at_line_end_and_for_auto_snippets(self):
        self.ed.setText("fo\npr")
        self.ed.gotoPos(5)
        self.assertIsNone(self.abbrevs.expand_auto(self.ed, self.insert))
        self.ed.gotoPos(2)
        found = self.abbrevs.expand_auto(self.ed, self.insert)
        self.assertEqual(found.name, "fo")
        self.assertEqual(self.text(), "for i:\npr")
        self.ed.setText("fo x")
        self.ed.gotoPos(2)
        self.assertIsNone(self.abbrevs.expand_auto(self.ed, self.insert))


class SmartWrapTestCase(unittest.TestCase):
    def setUp(self):
        self.ed = CodeEditor()

    def tearDown(self):
        self.ed.deleteLater()

    def text(self):
        return bytes(self.ed.getText(self.ed.length() + 1)).decode().rstrip("\0")

    def test_typed_delimiter_wraps_the_selection(self):
        self.ed.setText("say hi")
        self.ed.setSel(4, 6)
        QTest.keyClicks(self.ed, "(")
        self.assertEqual(self.text(), "say (hi)")
        self.ed.setSel(5, 7)
        QTest.keyClicks(self.ed, '"')
        self.assertEqual(self.text(), 'say ("hi")')

    def test_keep_selection(self):
        self.ed.prefs.set("editSmartWrapSelectionKeep", True)
        self.ed.setText("hi")
        self.ed.setSel(0, 2)
        QTest.keyClicks(self.ed, "[")
        self.assertEqual(self.text(), "[hi]")
        self.assertEqual((self.ed.selectionStart(), self.ed.selectionEnd()), (1, 3))

    def test_off(self):
        self.ed.prefs.set("editSmartWrapSelection", False)
        self.ed.setText("hi")
        self.ed.setSel(0, 2)
        QTest.keyClicks(self.ed, "(")
        self.assertNotEqual(self.text(), "(hi)")


class MainWindowAbbreviationTestCase(unittest.TestCase):
    """With Komodo's sample Abbreviations, imported into the toolbox."""

    def setUp(self):
        self.window = main_window.MainWindow()
        self.editor = self.window.new_file("Python")

    def tearDown(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()

    def text(self):
        return bytes(self.editor.getText(self.editor.length() + 1)).decode().rstrip("\0")

    def test_samples_are_imported_once(self):
        root = self.window._toolbox_root
        self.assertTrue(os.path.isdir(os.path.join(root, "Abbreviations", "Python-common")))
        self.assertFalse(model.import_abbreviations(root))
        with tempfile.TemporaryDirectory() as other:
            self.assertTrue(model.import_abbreviations(other))

    def test_trigger_character_expands_an_auto_abbreviation(self):
        QTest.keyClicks(self.editor, "for")
        QTest.keyClicks(self.editor, " ")
        self.assertTrue(self.text().startswith("for i in range:"))
        self.assertIn("Inserted auto-abbreviation 'for'", self.window.status_bar.currentMessage())

    def test_cmd_expand_abbrev(self):
        self.editor.setText("main")
        self.editor.gotoPos(4)
        self.window._run_command_id("cmd_expandAbbrev")
        self.assertEqual(self.text(), "if __name__ == '__main__':\n    pass")

    def test_tab_as_the_only_trigger(self):
        self.editor.prefs.set("autoAbbreviationTriggerCharacters", r"\t")
        QTest.keyClicks(self.editor, "for ")
        self.assertEqual(self.text(), "for ")
        self.editor.setText("for")
        self.editor.gotoPos(3)
        self.window._run_command_id("cmd_indent")
        self.assertTrue(self.text().startswith("for i in range:"))


if __name__ == "__main__":
    unittest.main()

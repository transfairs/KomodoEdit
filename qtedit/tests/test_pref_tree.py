import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from qtedit.pref_tree import PrefTree  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.prefs_dialog import PreferencesDialog  # noqa: E402

_app = QApplication.instance() or QApplication([])


class PrefTreeTestCase(unittest.TestCase):
    def test_toggle_selected_like_komodo(self):
        """koPrefWindow.toggleTreeItems: all on -> all off, else all on."""
        tree = PrefTree([("", True, False), ("Name", False, True)], multiple=True)
        a, b = tree.add_row(["a"], checked=True), tree.add_row(["b"], checked=False)
        a.setSelected(True)
        b.setSelected(True)
        tree.toggle_selected()
        self.assertTrue(tree.is_checked(a, 0) and tree.is_checked(b, 0))
        tree.toggle_selected()
        self.assertFalse(tree.is_checked(a, 0) or tree.is_checked(b, 0))
        tree.deleteLater()


class LanguagesPanelTestCase(unittest.TestCase):
    def setUp(self):
        self.prefs = PrefSet()
        self.prefs.set("languages/Ada/primary", True)
        self.dialog = PreferencesDialog(prefs=self.prefs)
        self.panel = self.dialog.panel("chrome://komodo/content/pref/pref-languages.xul")
        self.tree = self.panel.elements["languageStatus"]

    def tearDown(self):
        self.dialog.deleteLater()
        _app.processEvents()

    def rows(self):
        return {self.tree.topLevelItem(i).text(1): self.tree.topLevelItem(i)
                for i in range(self.tree.topLevelItemCount())}

    def test_lists_languages_with_primary_status(self):
        rows = self.rows()
        self.assertEqual(len(rows), 128)
        self.assertNotIn("Rx", rows)
        self.assertTrue(self.tree.is_checked(rows["Python"], 0))
        self.assertTrue(self.tree.is_checked(rows["Ada"], 0))  # the user's pref
        self.assertFalse(self.tree.is_checked(rows["Lua"], 0))
        self.assertTrue(self.tree.isEnabled())
        self.assertEqual(self.dialog.changes(), {})

    def test_filter(self):
        self.panel.elements["languageStatus-filter-textbox"].setText("pyth")
        shown = [name for name, item in self.rows().items() if not item.isHidden()]
        self.assertEqual(shown, ["Python", "Python3"])

    def test_toggling_saves_primary_prefs(self):
        rows = self.rows()
        self.tree.setCurrentItem(rows["Lua"])
        QTest.keyClick(self.tree, Qt.Key.Key_Space)
        rect = self.tree.visualItemRect(rows["Python"])
        rect.setLeft(0)
        rect.setWidth(self.tree.header().sectionSize(0))
        QTest.mouseClick(self.tree.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
        self.assertEqual(self.dialog.changes(), {"languages/Lua/primary": True, "languages/Python/primary": False})
        self.dialog.accept()
        self.assertIs(self.prefs.get("languages/Lua/primary"), True)

    def test_label_buddy(self):
        label = next(w for w in self.panel.findChildren(QLabel) if "names" in w.text())
        self.assertEqual(label.text(), "&Language names:")
        self.assertIs(label.buddy(), self.panel.elements["languageStatus-filter-textbox"])


class SyntaxCheckingPanelTestCase(unittest.TestCase):
    URL = "chrome://komodo/content/pref/pref-syntax-checking.xul"

    def page(self, current_language, choose=None):
        dialog = PreferencesDialog(prefs=PrefSet(), current_language=current_language)
        self.addCleanup(dialog.deleteLater)
        panel = dialog.panel(self.URL)
        if choose:
            panel.elements["languageList"]._choose(choose)
        deck = panel.elements["docSyntaxCheckByLang"]
        current = deck.currentWidget()
        page_id = next(k for k, v in deck.pages.items() if v is current)
        return panel, page_id

    def test_pages_like_show_language_name_panel(self):
        panel, page = self.page("Python")
        self.assertEqual(page, "langSyntaxCheck-Python")
        self.assertTrue(panel.elements["languageList"].isEnabled())
        self.assertEqual(self.page("Node.js")[1], "langSyntaxCheck-JavaScript")  # mapped
        panel, page = self.page("Lua")
        self.assertEqual(page, "langSyntaxCheckFallback_GenericLinter")
        self.assertEqual(panel.elements["generic_linter_for_current_language"].text(), "Check syntax for Lua")
        panel, page = self.page("Text", choose="Fortran")
        self.assertEqual(page, "langSyntaxCheckFallback_NoLinter")
        label = panel.elements["docSyntaxCheckByLang"].currentWidget().findChild(QLabel)
        self.assertEqual(label.text(), "Komodo does no syntax-checking on Fortran documents")

    def test_generic_linter_checkbox_is_the_language_pref(self):
        prefs = PrefSet()
        dialog = PreferencesDialog(prefs=prefs, current_language="Bash")
        self.addCleanup(dialog.deleteLater)
        panel = dialog.panel(self.URL)
        check = panel.elements["generic_linter_for_current_language"]
        self.assertTrue(check.isEnabled())
        self.assertTrue(check.isChecked())
        self.assertNotIn("genericLinter:Bash", dialog.changes())
        check.setChecked(False)
        self.assertEqual(dialog.changes().get("genericLinter:Bash"), False)
        dialog.apply()
        self.assertIs(prefs.get("genericLinter:Bash"), False)
        # Go (gofmt) has the generic page too.
        panel.elements["languageList"]._choose("Go")
        self.assertTrue(check.isEnabled())
        self.assertEqual(check.text(), "Check syntax for Go")
        self.assertNotIn("genericLinter:Go", dialog.changes())

    def test_supported_linter_options_are_enabled(self):
        panel, _ = self.page("Python")
        for name in ("editUseLinting", "lintDelay", "lint_python_with_standard_python", "perl_lintOption"):
            self.assertTrue(panel.elements[name].isEnabled(), name)
        self.assertFalse(panel.elements["lint_python_with_pychecker"].isEnabled())

    @unittest.skipUnless(__import__("importlib.util").util.find_spec("pyflakes"), "needs pyflakes beside the tests")
    def test_python_linters_follow_the_interpreters_modules(self):
        import sys
        prefs = PrefSet()
        prefs.set("pythonDefaultInterpreter", sys.executable)  # has pyflakes, not pylint
        prefs.set("lint_python_with_pylint", True)
        dialog = PreferencesDialog(prefs=prefs, current_language="Python")
        self.addCleanup(dialog.deleteLater)
        e = dialog.panel(self.URL).elements
        self.assertTrue(e["lint_python_with_pyflakes"].isEnabled())
        self.assertTrue(e["pyflakes_failure"].isHidden())
        pylint = e["lint_python_with_pylint"]
        self.assertFalse(pylint.isEnabled())
        self.assertFalse(pylint.isChecked())
        self.assertIn("doesn't have pylint installed", e["pylint_failure"].text())
        self.assertTrue(e["pylint_checking_vbox_rcfile"].isHidden())

    def test_browse_buttons_fill_their_box(self):
        from unittest import mock
        from PySide6.QtWidgets import QFileDialog, QLineEdit, QPushButton
        from qtedit.prefs_panels import NOT_SUPPORTED_TIP
        panel, page = self.page("HTML")
        self.assertEqual(page, "langSyntaxCheck-HTML")
        box = panel.elements["tidy_configpath"]
        button = next(b for b in box.parentWidget().findChildren(QPushButton)
                      if b.text().replace("&", "").startswith("Browse")
                      and box in [w for w in b.parentWidget().findChildren(QLineEdit)])
        self.assertTrue(button.isEnabled())
        self.assertNotEqual(button.toolTip(), NOT_SUPPORTED_TIP)
        with mock.patch.object(QFileDialog, "getOpenFileName", return_value=("/w/tidy.conf", "")):
            button.click()
        self.assertEqual(box.text(), "/w/tidy.conf")
        self.assertTrue(panel.elements["eslint_linter_browse"].isEnabled())
        self.assertTrue(panel.elements["tslintConfigFileBrowse"].isEnabled())

    def test_tools_missing(self):
        from unittest import mock
        from qtedit import linters
        linters._perl_critic_status.clear()
        self.addCleanup(linters._perl_critic_status.clear)
        with mock.patch.object(linters, "_which", return_value=None):
            panel, page = self.page("CoffeeScript")
            self.assertEqual(page, "langSyntaxCheck-CoffeeScript")
            e = panel.elements
            self.assertFalse(e["lint_coffee_script"].isEnabled())
            self.assertFalse(e["lint_coffee_script"].isChecked())
            self.assertFalse(e["lint_coffee_failure"].isHidden())
            e["languageList"]._choose("TypeScript")
            self.assertFalse(e["lint_typescript"].isEnabled())
            self.assertTrue(e["tslintPrefsVbox"].isHidden())
        with mock.patch.object(linters, "_executable", return_value="/usr/bin/perl"), \
                mock.patch.object(linters, "_run", return_value=(2, "", "Can't locate")):
            panel, _page = self.page("Perl")
        self.assertFalse(panel.elements["perl_lintOption_perlCriticLevel"].isEnabled())
        self.assertFalse(panel.elements["perl_lintOption_perlCriticEnableNote"].isHidden())
        self.assertTrue(panel.elements["perlcritic_vbox_rcfile"].isHidden())


if __name__ == "__main__":
    unittest.main()

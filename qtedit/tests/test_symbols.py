"""The symbols of a document (qtedit.symbols, codeintel3.symbols), and
the Code Intelligence add-on built on them: the Symbol Browser and
Jump to Next/Previous Section of Komodo IDE."""
import os
import unittest
import xml.etree.ElementTree as ET

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu, QPushButton  # noqa: E402

from qtedit import addons, langinfo, symbols  # noqa: E402
from qtedit.codeintel3 import symbols as cix_symbols  # noqa: E402

from tests.test_builtin_addons import _Base  # noqa: E402

_app = QApplication.instance() or QApplication([])

CODEINTEL = "codeintel@activestate.com"


def flat(result):
    return [(level, s["type"], s["name"], s["line"]) for s, level in symbols.walk(result)]


class LanginfoTestCase(unittest.TestCase):
    def test_the_language_modules_load(self):
        db = langinfo.get_default_database()
        self.assertGreater(len(list(db.langinfos())), 150)
        self.assertTrue(db.langinfo_from_komodo_lang("Markdown").section_regexes)
        # Komodo IDE's HTMLLangInfo derives from XMLLangInfo's sections.
        self.assertTrue(db.langinfo_from_komodo_lang("HTML").conformant_attr("section_regexes"))

    def test_supported(self):
        for language in ("Python", "JavaScript", "PHP", "Markdown", "C++", "Diff", "XML", "Java"):
            self.assertTrue(symbols.supported(language), language)
        self.assertFalse(symbols.supported("Text"))
        self.assertFalse(symbols.supported(None))


class SectionSymbolsTestCase(unittest.TestCase):
    def test_markdown_headers_nest_and_the_caret_section_is_active(self):
        text = "# A\ntext\n## B\nx\n### C\n# D\n"
        result = symbols.section_symbols(text, "Markdown", caret_pos=text.index("\nx\n") + 1)
        self.assertEqual(flat(result), [(0, "H1", "A", 1), (1, "H2", "B", 3), (2, "H3", "C", 5),
                                        (0, "H1", "D", 6)])
        active = [s["name"] for s, _level in symbols.walk(result) if s["active"]]
        self.assertEqual(active, ["B"])
        self.assertEqual(result[0]["lineend"], 5)

    def test_javascript_dotted_names_are_methods(self):
        text = "\nfunction a() {\n}\no.m = function() {\n};\nvar f = (x) => x;\n"
        self.assertEqual(flat(symbols.section_symbols(text, "JavaScript")),
                         [(0, "FUN", "a", 2), (0, "MTH", "m", 4), (0, "FUN", "f", 6)])

    def test_cplusplus(self):
        text = "#define X 1\nclass A {\n};\nint main(int c) {\n  return 0;\n}\n"
        self.assertEqual(flat(symbols.section_symbols(text, "C++")),
                         [(0, "constant", "X", 1), (0, "CLS", "A", 2), (0, "FUN", "main", 4)])

    def test_diff_hunks_are_numbered(self):
        text = "--- a/x\n+++ b/x\n@@ -1,2 +1,2 @@\n-a\n+b\n@@ -5,2 +5,2 @@\n"
        names = [s["name"] for s, _level in symbols.walk(symbols.section_symbols(text, "Diff"))]
        self.assertEqual(names, ["b/x", "1 @@ -1,2 +1,2 @@", "2 @@ -5,2 +5,2 @@"])

    def test_markup_nodes_with_an_id(self):
        text = '<a>\n  <b id="x">\n  </b>\n  <c class="y"/>\n</a>\n'
        for language in ("XML", "HTML"):
            self.assertEqual(flat(symbols.section_symbols(text, language)), [(0, "node", "b (id=x)", 2)])

    def test_alphabetical(self):
        text = "[zeta]\nb = 1\n[alpha]\n"
        result = symbols.section_symbols(text, "Ini", sort="alpha")
        self.assertEqual([s["name"] for s in result], ["alpha", "b", "zeta"])

    def test_a_hit_without_indentation_is_top_level(self):
        # Komodo kept the indentation level of the hit before.
        text = "\nfunction a() {\n  function b() {\n  }\n}\nfunction c() {\n}\n"
        self.assertEqual(flat(symbols.section_symbols(text, "JavaScript", indent="  ")),
                         [(0, "FUN", "a", 2), (1, "FUN", "b", 3), (0, "FUN", "c", 6)])

    def test_no_regexes(self):
        self.assertIsNone(symbols.section_symbols("hello", "Text"))


def _symbol(name, line, lineend, members=(), is_scope=True):
    return {"name": name, "type": "FUN", "line": line, "lineend": lineend, "isScope": is_scope,
            "members": list(members), "active": False}


class ScopeTestCase(unittest.TestCase):
    def setUp(self):
        self.tree = [_symbol("A", 1, 10, [_symbol("m", 2, 4), _symbol("n", 6, 9)]), _symbol("f", 12, 14)]

    def test_caret_scope(self):
        self.assertEqual(symbols.caret_scope(self.tree, 3)["name"], "m")
        self.assertEqual(symbols.caret_scope(self.tree, 5)["name"], "A")
        self.assertIsNone(symbols.caret_scope(self.tree, 11))
        self.assertEqual(symbols.mark_active(self.tree, 7)["name"], "n")
        self.assertTrue(self.tree[0]["members"][1]["active"])

    def test_next_and_previous_scope(self):
        self.assertEqual(symbols.next_scope(self.tree, 2)["name"], "n")
        self.assertEqual(symbols.next_scope(self.tree, 6)["name"], "f")
        self.assertIsNone(symbols.next_scope(self.tree, 12))
        self.assertEqual(symbols.prev_scope(self.tree, 12)["name"], "n")
        self.assertIsNone(symbols.prev_scope(self.tree, 1))

    def test_sort(self):
        result = symbols.sort_symbols([_symbol("b", 1, 1), _symbol("A", 2, 2)], "alpha")
        self.assertEqual([s["name"] for s in result], ["A", "b"])


class CixSymbolsTestCase(unittest.TestCase):
    CIX = """<codeintel version="2.0"><file lang="Python" path="a.py">
<scope ilk="blob" lang="Python" name="a">
  <import module="os" line="1"/>
  <import module="x" symbol="y" alias="z" line="2"/>
  <variable name="X" line="3" citdl="int"/>
  <scope ilk="class" name="A" line="4" lineend="9">
    <variable name="k" line="5"/>
    <scope ilk="function" name="__init__" attributes="__ctor__" line="6" lineend="7">
      <variable name="self" ilk="argument"/>
    </scope>
    <variable name="v" attributes="__instancevar__" line="7"/>
    <scope ilk="function" name="s" attributes="__staticmethod__" line="8" lineend="9"/>
  </scope>
  <scope ilk="function" name="f" line="11" lineend="12"><variable name="q" line="12"/></scope>
  <variable name="o" line="14"><scope ilk="function" name="m" line="14"/></variable>
  <variable name="K" ilk="constant" line="15"/>
</scope></file></codeintel>"""

    def test_symbols_from_tree(self):
        result = cix_symbols.symbols_from_tree(ET.fromstring(self.CIX))
        self.assertEqual(flat(result), [
            (0, "IMP", "os", 1), (0, "IMP", "z", 2), (0, "GVAR", "X", 3),
            (0, "CLS", "A", 4), (1, "CVAR", "k", 5), (1, "CTOR", "__init__", 6),
            (1, "IVAR", "v", 7), (1, "SMTH", "s", 8),
            (0, "FUN", "f", 11), (1, "VAR", "q", 12),
            (0, "STRU", "o", 14), (1, "FUN", "m", 14), (0, "CNST", "K", 15)])
        self.assertEqual(result[3]["lineend"], 9)
        self.assertTrue(result[3]["isScope"])
        self.assertFalse(result[2]["isScope"])
        self.assertEqual(result[2]["typehint"], "int")


class DriverTestCase(unittest.TestCase):
    """get-buffer-symbols against the real codeintel3 driver."""

    @classmethod
    def setUpClass(cls):
        from tests.test_codeintel_js import DriverBase
        cls.base = DriverBase
        DriverBase.setUpClass()

    @classmethod
    def tearDownClass(cls):
        cls.base.tearDownClass()

    def symbols(self, name, text, language):
        from tests.test_codeintel_js import wait_for
        results = {}
        path = os.path.join(self.base.tmp.name, name)
        self.base.client.buffer_symbols(path, text, language, lambda r: results.setdefault("r", r))
        return wait_for(results, "r")

    def test_python(self):
        text = "import os\nclass A:\n    def m(self):\n        pass\n\ndef f():\n    pass\n"
        resp = self.symbols("a.py", text, "Python")
        self.assertEqual(flat(resp["symbols"]), [(0, "IMP", "os", 1), (0, "CLS", "A", 2),
                                                 (1, "MTH", "m", 3), (0, "FUN", "f", 6)])

    def test_unsaved_buffer(self):
        resp = self.symbols("<Unsaved>/1/Ruby", "class C\n  def m\n  end\nend\n", "Ruby")
        self.assertEqual(flat(resp["symbols"]), [(0, "CLS", "C", 1), (1, "MTH", "m", 2)])

    def test_not_a_citadel_language(self):
        self.assertIsNone(self.symbols("a.txt", "hello", "Text").get("symbols"))


class FakeCodeIntel:
    """CodeIntelClient.buffer_symbols, answering at once."""

    def __init__(self, result):
        self.result = result
        self.calls = []

    def buffer_symbols(self, path, text, language, callback):
        self.calls.append((path, language))
        callback({"success": True, "symbols": self.result})


class AddonTestCase(_Base):
    MARKDOWN = "# Intro\ntext\n## Usage\nmore\n## Install\nx\n# License\n"

    def setUp(self):
        super().setUp()
        self.window.resize(900, 600)
        symbolbrowser = self.manager.get(CODEINTEL).addon.module.symbolbrowser
        self.symbolbrowser = symbolbrowser
        self.browser = self.window.right_pane.widget(symbolbrowser.WIDGET_ID)
        self.window.show()
        self.window.right_pane.show()
        self.window.right_pane.show_widget(symbolbrowser.WIDGET_ID)

    def markdown(self, text=None):
        editor = self.window.open(self.write("a.md", text or self.MARKDOWN))
        editor.set_komodo_language("Markdown")
        addons.manager().emit("current_view_language_changed", self.window, editor)
        return editor

    def settle(self):
        self.browser._update_timer.stop()
        self.browser._update()

    def names(self):
        lb = self.browser.listbox
        return [lb.item(i).data(self.symbolbrowser.NAME_ROLE) for i in range(lb.count())
                if not lb.item(i).isHidden()]

    def test_registered(self):
        package = self.manager.get(CODEINTEL)
        self.assertTrue(package.active, package.error)
        self.assertIsNotNone(self.browser)
        for command in ("cmd_viewSymbolBrowser", "cmd_jumpToNextSection", "cmd_jumpToPrevSection"):
            self.assertIn(command, self.window.commands)

    def test_lists_the_sections(self):
        editor = self.markdown()
        self.settle()
        self.assertEqual(self.browser.deck.currentIndex(), self.symbolbrowser.DECK_LIST)
        self.assertEqual(self.names(), ["Intro", "Usage", "Install", "License"])
        levels = [self.browser.listbox.item(i).data(self.symbolbrowser.LEVEL_ROLE) for i in range(4)]
        self.assertEqual(levels, [0, 1, 1, 0])
        # Clicking one goes to its line.
        item = self.browser.listbox.item(2)
        self.browser._on_select_symbol(item)
        self.assertEqual(editor.lineFromPosition(editor.currentPos()), 4)

    def test_locates_the_current_scope(self):
        editor = self.markdown()
        editor.gotoLine(3)
        self.settle()
        self.assertEqual(self.browser.listbox.currentItem().data(self.symbolbrowser.NAME_ROLE), "Usage")
        editor.gotoLine(6)
        self.browser.update_active_scope()
        self.assertEqual(self.browser.listbox.currentItem().data(self.symbolbrowser.NAME_ROLE), "License")

    def test_filter(self):
        self.markdown()
        self.settle()
        self.browser.textbox.setText("in")
        self.browser._on_filter("in")
        self.assertEqual(self.names(), ["Intro", "Install"])
        # The shortest name starting with it is selected.
        self.assertEqual(self.browser.listbox.currentItem().data(self.symbolbrowser.NAME_ROLE), "Intro")
        # Words match the kind of symbol too.
        self.browser._on_filter("subheader")
        self.assertEqual(self.names(), ["Usage", "Install"])

    def test_sort_alphabetically(self):
        self.markdown()
        self.browser.set_sort("alpha")
        self.settle()
        self.assertEqual(self.names(), ["Intro", "Install", "Usage", "License"])
        self.assertEqual(self.prefs.get("codeintel.symbolbrowser.sort"), "alpha")

    def test_not_supported_limit_and_empty(self):
        self.window.open(self.write("a.txt", "hello\n"))
        self.settle()
        self.assertEqual(self.browser.deck.currentIndex(), self.symbolbrowser.DECK_NOT_SUPPORTED)
        self.prefs.set("codeintel.symbolbrowser.max_filesize", 10)
        self.markdown()
        self.settle()
        self.assertEqual(self.browser.deck.currentIndex(), self.symbolbrowser.DECK_LIMIT_REACHED)
        self.browser._override_limit()
        self.settle()
        self.assertEqual(self.browser.deck.currentIndex(), self.symbolbrowser.DECK_LIST)
        self.prefs.set("codeintel.symbolbrowser.max_filesize", 100000)
        self.markdown("no headers\n")
        self.settle()
        self.assertEqual(self.browser.deck.currentIndex(), self.symbolbrowser.DECK_EMPTY)

    def test_codeintel_languages_and_show_all(self):
        tree = [{"name": "A", "type": "CLS", "line": 1, "lineend": 3, "isScope": True, "active": False,
                 "members": [{"name": "k", "type": "CVAR", "line": 2, "lineend": 2, "isScope": False,
                              "active": False, "members": []}]},
                {"name": "os", "type": "IMP", "line": 4, "lineend": 4, "isScope": False, "active": False,
                 "members": []}]
        self.window.codeintel = FakeCodeIntel(tree)
        editor = self.window.open(self.write("a.py", "class A:\n    k = 1\n\nimport os\n"))
        editor.set_komodo_language("Python")
        addons.manager().emit("current_view_language_changed", self.window, editor)
        self.settle()
        self.assertEqual(self.window.codeintel.calls[-1][1], "Python")
        self.assertEqual(self.names(), ["A"])
        self.browser.show_all_action.setChecked(True)
        self.settle()
        self.assertEqual(self.names(), ["A", "k", "os"])

    def test_a_hidden_browser_waits(self):
        self.window.right_pane.hide()
        self.markdown()
        self.settle()
        self.assertTrue(self.browser._dirty)
        self.assertEqual(self.browser.listbox.count(), 0)
        self.window.right_pane.show()
        self.settle()
        self.assertEqual(len(self.names()), 4)

    def test_jump_sections(self):
        editor = self.markdown()
        editor.gotoLine(0)
        self.window._run_command_id("cmd_jumpToNextSection")
        self.assertEqual(editor.lineFromPosition(editor.currentPos()), 2)
        self.window._run_command_id("cmd_jumpToNextSection")
        self.assertEqual(editor.lineFromPosition(editor.currentPos()), 4)
        self.window._run_command_id("cmd_jumpToPrevSection")
        self.assertEqual(editor.lineFromPosition(editor.currentPos()), 2)


class SymbolListTestCase(_Base):
    def setUp(self):
        super().setUp()
        module = self.manager.get(CODEINTEL).addon.module
        self.symbollist = module.symbollist
        self.list = self.symbollist.list_for(self.window)

    def markdown(self):
        editor = self.window.open(self.write("a.md", AddonTestCase.MARKDOWN))
        editor.set_komodo_language("Markdown")
        addons.manager().emit("current_view_language_changed", self.window, editor)
        return editor

    def test_label_follows_the_caret(self):
        self.assertIsNotNone(self.list)
        self.assertIn("cmd_showSymbolList", self.window.commands)
        self.window.open(self.write("a.txt", "x\n"))
        self.assertTrue(self.list.button.isHidden())
        editor = self.markdown()
        self.assertFalse(self.list.button.isHidden())
        editor.gotoLine(3)
        self.list.update_label()
        self.assertEqual(self.list.button.text(), "Usage")
        self.assertEqual(self.list.button.property("symbol"), "H2")
        self.prefs.set("codeintel.symbollist.max_filesize", 5)
        self.list.update_label()
        self.assertEqual(self.list.button.text(), self.symbollist.EMPTY_SCOPE)

    def test_menu(self):
        editor = self.markdown()
        self.list.open_menu()  # popup() doesn't block
        menu = self.list.menu
        self.addCleanup(lambda: self.list.menu is not None and self.list.menu.close())
        self.assertIsInstance(menu, QMenu)
        entries = self.list._entries(menu)
        self.assertEqual([a.property(self.symbollist.NAME_PROPERTY) for a in entries],
                         ["Intro", "Usage", "Install", "License"])
        self.assertTrue(entries[1].text().startswith(self.symbollist.INDENT + "Usage\t"))
        self.list.filter(menu, "lic")
        self.assertEqual([a.isVisible() for a in entries], [False, False, False, True])
        self.assertIs(menu.activeAction(), entries[3])
        self.list._activate(menu)
        self.assertEqual(editor.lineFromPosition(editor.currentPos()), 6)


class MainWindowTestCase(unittest.TestCase):
    def setUp(self):
        import tempfile
        from qtedit.main_window import MainWindow
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.window = MainWindow(restore=False)
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.close_without_asking)

    def test_python_file(self):
        from PySide6.QtTest import QTest
        path = os.path.join(self.tmp.name, "a.py")
        with open(path, "w") as f:
            f.write("class Greeter:\n    def hello(self):\n        pass\n\ndef main():\n    pass\n")
        self.window.show()
        self.window.open_file(path)
        editor = self.window._editor()
        pane = self.window.pane_with("symbolbrowser-widget")
        self.assertIs(pane, self.window.right_pane)
        self.window.toggle_tab("symbolbrowser-widget", collapse_if_focused=False)
        browser = pane.widget("symbolbrowser-widget")
        self.assertIs(browser.editor, editor)
        names = []
        for _ in range(500):
            QTest.qWait(20)
            lb = browser.listbox
            names = [lb.item(i).data(Qt.ItemDataRole.UserRole + 1) for i in range(lb.count())]
            if names:
                break
        self.assertEqual(names, ["Greeter", "hello", "main"])
        # The symbol list: in the statusbar, after the breadcrumbs.
        button = self.window.status_bar.findChild(QPushButton, "symbollist")
        self.assertIsNotNone(button)
        self.assertFalse(button.isHidden())
        editor.gotoLine(2)
        for _ in range(100):
            QTest.qWait(20)
            if button.text() == "hello":
                break
        self.assertEqual(button.text(), "hello")


if __name__ == "__main__":
    unittest.main()

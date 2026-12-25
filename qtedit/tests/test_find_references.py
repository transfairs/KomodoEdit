"""Find References (the Code Intelligence add-on), and what it needs of
the add-on API: Commando scopes and editor context menu items."""
import os
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from qtedit import addons, commando_scopes  # noqa: E402

from tests.test_builtin_addons import _Base  # noqa: E402

_app = QApplication.instance() or QApplication([])

CODEINTEL = "codeintel@activestate.com"


def wait(condition, timeout=5):
    deadline = time.monotonic() + timeout
    while not condition() and time.monotonic() < deadline:
        _app.processEvents()
        time.sleep(0.01)
    return condition()


class _Module(_Base):
    def setUp(self):
        super().setUp()
        self.fr = self.manager.get(CODEINTEL).addon.module.findreferences

    def tree(self):
        files = {
            "a.py": "def greet(name):\n    return name\n\ngreet('x')  # greet again\ngreeting = 1\n",
            "pkg/b.py": "from a import greet\ngreet('y')\n",
            "pkg/c.js": "greet();\n",
            "node_modules/d.py": "greet()\n",
            "deep/1/2/e.py": "greet()\n",
        }
        for name, text in files.items():
            self.write(name, text)
        return self.tmp


class SearchTestCase(_Module):
    def test_whole_words(self):
        refs = self.fr.references_in_text("greet greeting _greet greet()\n$greet", "greet", "p")
        self.assertEqual([(r["line"], r["pos"]) for r in refs], [(1, 0), (1, 22)])
        refs = self.fr.references_in_text("$x = 1; $xs; x", "$x", "p")
        self.assertEqual([r["pos"] for r in refs], [0])

    def test_files_of_the_language(self):
        root = self.tree()
        paths = [os.path.relpath(p, root) for p in self.fr.iter_files(root, "Python3")]
        self.assertEqual(paths, ["a.py", os.path.join("deep", "1", "2", "e.py"), os.path.join("pkg", "b.py")])
        paths = [os.path.relpath(p, root) for p in self.fr.iter_files(root, "Python", max_depth=1)]
        self.assertEqual(paths, ["a.py", os.path.join("pkg", "b.py")])

    def test_find_references(self):
        root = self.tree()
        found = []
        self.fr.find_references("greet", root, "Python", lambda path, refs: found.extend(refs),
                                buffers={os.path.join(root, "pkg", "b.py"): "greet\n"})
        self.assertEqual([(os.path.basename(r["path"]), r["line"]) for r in found],
                         [("a.py", 1), ("a.py", 4), ("a.py", 4), ("e.py", 1), ("b.py", 1)])
        found = []
        self.fr.find_references("greet", root, "Python", lambda path, refs: found.extend(refs), limit=2)
        self.assertEqual(len(found), 2)


class FakeCommando:
    def __init__(self):
        self.rendered = []
        self.done = False

    def render_results(self, results, uuid):
        self.rendered.extend(results)


class ScopeTestCase(_Module):
    def test_search_then_filter(self):
        root = self.tree()
        messages = []
        scope = self.fr.FindReferencesScope(messages.append)
        scope.start("greet", root, "Python")
        c = FakeCommando()
        done = []
        scope.search(c, "", 1, lambda: done.append(True))
        self.assertTrue(wait(lambda: done))
        self.assertEqual([r.name for r in c.rendered], ["a.py:1", "a.py:4", "a.py:4", "e.py:1", "b.py:1",
                                                        "b.py:2"])
        self.assertEqual(c.rendered[0].description_prefix, "def greet(name):")
        self.assertEqual(messages[-1], self.fr.DONE)
        # Searching again filters what was found.
        c2 = FakeCommando()
        scope.search(c2, "pkg", 2, lambda: None)
        self.assertEqual([r.name for r in c2.rendered], ["b.py:1", "b.py:2"])

    def test_select_opens_the_reference(self):
        root = self.tree()
        path = os.path.join(root, "a.py")
        editor = self.window.open(path)
        window = mock.Mock(spec=["open_file", "_editor"])
        window._editor.return_value = editor
        c = mock.Mock(window=window)
        scope = self.fr.FindReferencesScope()
        scope.select(c, [mock.Mock(data={"path": path, "line": 4, "pos": 14})])
        window.open_file.assert_called_once_with(path)
        self.assertEqual(editor.currentPos(), editor.positionFromLine(3) + 14)


class AddonTestCase(_Module):
    def python(self, text="def greet():\n    pass\ngreet()\n"):
        editor = self.window.open(self.write("a.py", text))
        editor.set_komodo_language("Python")
        return editor

    def test_registered(self):
        self.assertIn("cmd_findReferences", self.window.commands)
        self.assertIn(self.fr.SCOPE_ID, commando_scopes.ADDON_SCOPES)
        c = self.window.commando()
        self.assertIn(self.fr.SCOPE_ID, c.scopes)
        # Not one of the scopes Everything searches or lists.
        self.assertNotIn(self.fr.SCOPE_ID, commando_scopes.EverythingScope()._scopes(c))
        self.manager.disable(CODEINTEL)
        self.assertNotIn(self.fr.SCOPE_ID, commando_scopes.ADDON_SCOPES)
        self.assertNotIn(self.fr.SCOPE_ID, c.scopes)

    def test_context_menu_item(self):
        editor = self.python()
        menu = QMenu()
        go = menu.addAction("Go to Definition")
        go.setData("cmd_goToDefinition")
        menu.addAction("Undo").setData("cmd_undo")
        addons.manager().add_context_items(menu, "editorContextMenu", self.window)
        labels = [a.text() for a in menu.actions()]
        self.assertEqual(labels[:3], ["Go to Definition", "Find References", "Undo"])
        self.assertTrue(menu.actions()[1].isEnabled())
        editor.set_komodo_language("Text")
        menu2 = QMenu()
        addons.manager().add_context_items(menu2, "editorContextMenu", self.window)
        self.assertFalse(menu2.actions()[0].isEnabled())

    def test_word_at(self):
        editor = self.python()
        editor.gotoPos(editor.positionFromLine(2) + 2)
        self.assertEqual(self.fr.word_at(editor), "greet")
        editor.gotoPos(editor.positionFromLine(2) + 5)  # right after it
        self.assertEqual(self.fr.word_at(editor), "greet")

    def test_invoke(self):
        editor = self.python()
        self.write("pkg/b.py", "import a\na.greet()\n")
        editor.gotoPos(editor.positionFromLine(2))
        with mock.patch.object(self.fr, "ask_directory", return_value=self.tmp) as ask:
            self.window._run_command_id("cmd_findReferences")
        ask.assert_called_once()
        self.assertEqual(ask.call_args[0][1], self.tmp)
        c = self.window.commando()
        self.addCleanup(c.hide)
        self.assertTrue(wait(lambda: len(c._rendered) == 3))
        self.assertEqual(sorted(r.name for r in c._rendered), ["a.py:1", "a.py:3", "b.py:2"])

    def test_cancelled_picker(self):
        self.python()
        with mock.patch.object(self.fr, "ask_directory", return_value=""):
            self.window._run_command_id("cmd_findReferences")
        self.assertFalse(self.window.commando().isVisible())


class MainWindowTestCase(unittest.TestCase):
    def test_editor_context_menu(self):
        import tempfile
        from PySide6.QtCore import QPoint
        from qtedit.main_window import MainWindow
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        window = MainWindow(restore=False)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close_without_asking)
        path = os.path.join(tmp.name, "a.py")
        with open(path, "w") as f:
            f.write("def greet():\n    pass\n")
        window.open_file(path)
        editor = window._editor()
        menus = []
        original = window._menu_builder.context_menu

        def capture(*args, **kwargs):
            menu = original(*args, **kwargs)
            menu.exec = lambda *a: None
            menus.append(menu)
            return menu
        window._menu_builder.context_menu = capture
        window._show_editor_context_menu(editor, QPoint(5, 5))
        data = [a.data() for a in menus[0].actions()]
        self.assertIn("cmd_findReferences", data)
        self.assertEqual(data.index("cmd_findReferences"), data.index("cmd_goToDefinition") + 1)
        navigation = window.menuBar().findChild(QMenu, "navigation_menu")
        data = [a.data() for a in navigation.actions()]
        self.assertEqual(data.index("cmd_findReferences"), data.index("cmd_goToDefinition") + 1)
        self.assertIn("cmd_jumpToNextSection", data)
        self.assertIn("cmd_showSymbolList", data)


if __name__ == "__main__":
    unittest.main()

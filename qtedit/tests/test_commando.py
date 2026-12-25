import os
import sys
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtCore import QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QTabWidget, QWidget  # noqa: E402

from qtedit import commando, commando_scopes  # noqa: E402
from qtedit.commando import Result  # noqa: E402
from qtedit.menus import Command  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])

# cmd.exe on Windows, where commands are joined with "&"
SHELL_COMMAND = "echo hello& echo world" if sys.platform.startswith("win") else "echo hello; echo world"
FAIL_COMMAND = "exit /b 1" if sys.platform.startswith("win") else "false"


def spin(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def wait_for(condition, timeout=3000):
    deadline = time.monotonic() + timeout / 1000
    while time.monotonic() < deadline:
        if condition():
            return True
        spin(20)
    return condition()


class FakePlaces:
    def __init__(self, path):
        self.path = path

    def place(self):
        return self.path


class FakeTab(QWidget):
    def __init__(self, title, path):
        super().__init__()
        self.tab_title = title
        self.filepath = path


class FakeWindow(QWidget):
    def __init__(self, root):
        super().__init__()
        self._project = None
        self._places = FakePlaces(root)
        self.tabs = QTabWidget(self)
        self.ran = []
        self.opened = []
        self._commands = {
            "cmd_save": Command(lambda: self.ran.append("cmd_save")),
            "cmd_saveAll": Command(lambda: self.ran.append("cmd_saveAll")),
        }

    def _komodo_commands(self):
        return self._commands

    def _run_command_id(self, command_id):
        self._commands[command_id].run()

    def _editor(self):
        return None

    def open_file(self, path):
        self.opened.append(path)

    def invoke_tool(self, item):
        self.ran.append(item.name)

    @property
    def _runner(self):
        window = self

        class Runner:
            def command(self, command, **options):
                window.ran.append((command, options["cwd"], options["runIn"]))
                return True
        return Runner()


class HelpersTestCase(unittest.TestCase):
    def test_match_score_needs_every_word(self):
        self.assertEqual(commando_scopes.match_score("/p/src/main.py", "/src/main.py", ["main", "zzz"], 75), 0)
        self.assertGreater(commando_scopes.match_score("/p/src/main.py", "/src/main.py", ["main"], 75), 0)

    def test_match_score_prefers_basename_start(self):
        a = commando_scopes.match_score("/p/src/main.py", "/src/main.py", ["main"], 75)
        b = commando_scopes.match_score("/p/src/domain.py", "/src/domain.py", ["main"], 75)
        self.assertGreater(a, b)
        self.assertLessEqual(a, 75)

    def test_openfiles_weight(self):
        self.assertIsNone(commando_scopes.openfiles_weight("/src/a.py", "a.py", ["zz"]))
        filename_hit = commando_scopes.openfiles_weight("/src/main.py", "main.py", ["main"])
        dir_hit = commando_scopes.openfiles_weight("/main/x.py", "x.py", ["main"])
        self.assertEqual(filename_hit, 80)
        self.assertAlmostEqual(dir_hit, 72)
        self.assertEqual(commando_scopes.openfiles_weight("/a", "a", [""]), 72)  # indexOf("") is 0, not after the slash

    def test_go_shortcuts_file_per_platform(self):
        """koScopeFiles.getShortcutsFile: applib.roaming_user_data_dir("Go", "TrentMick")."""
        from unittest import mock
        with tempfile.TemporaryDirectory() as home, \
                mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home,
                                             "APPDATA": os.path.join(home, "Roaming")}):
            with mock.patch.object(commando_scopes.sys, "platform", "win32"):
                self.assertEqual(commando_scopes._go_shortcuts_file(),
                                 os.path.join(home, "Roaming", "TrentMick", "Go", "shortcuts.xml"))
            with mock.patch.object(commando_scopes.sys, "platform", "darwin"):
                self.assertEqual(commando_scopes._go_shortcuts_file(),
                                 os.path.join(home, "Library", "Application Support", "Go", "shortcuts.xml"))
            os.makedirs(os.path.join(home, ".go"))
            with open(os.path.join(home, ".go", "shortcuts.xml"), "w") as f:
                f.write("<shortcuts/>")
            self.assertEqual(commando_scopes._go_shortcuts_file(),
                             os.path.join(home, ".go", "shortcuts.xml"))

    def test_highlight_runs(self):
        self.assertEqual(commando.highlight_runs("General: Save All", ["save"]),
                         [("General: ", False), ("Save", True), (" All", False)])
        self.assertEqual(commando.highlight_runs("abc", []), [("abc", False)])

    def test_filter_and_sort(self):
        results = [Result(id=1, name="Open", weight=50), Result(id=2, name="Favourite", weight=40),
                   Result(id=3, name="beta"), Result(id=4, name="alpha", favourite=True)]
        self.assertEqual([r.id for r in commando.filter_results(results, "fav")], [2])
        self.assertEqual([r.id for r in commando.sort_results(results)], [4, 1, 2, 3])
        self.assertEqual([r.name for r in commando.sort_results(results[2:3] + results[:0] +
                                                                [Result(id=5, name="Alpha")], True)],
                         ["Alpha", "beta"])


class FileSearchTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        os.makedirs(os.path.join(root, "src", "sub"))
        os.makedirs(os.path.join(root, ".git"))
        for rel in ("src/main.py", "src/sub/helper.py", "README.md", "src/main.pyc", ".git/main"):
            with open(os.path.join(root, rel), "w") as f:
                f.write("x")
        self.root = root

    def tearDown(self):
        self.tmp.cleanup()

    def run_search(self, query, **opts):
        rows = []
        done = []
        options = {"maxresults": 50, "excludes": ["*.pyc", ".git"], "includes": [], "recursive": True}
        options.update(opts)
        search = commando_scopes.FileSearch(commando_scopes._DirCache(), query, [self.root], options,
                                            rows.extend, lambda: done.append(True))
        search.run()
        self.assertTrue(done)
        return rows

    def test_finds_by_words_and_skips_excludes(self):
        names = [row[0] for row in self.run_search("main")]
        self.assertEqual(names, ["main.py"])
        name, path, kind, prefix, description, weight = self.run_search("main")[0]
        self.assertEqual(path, os.path.join(os.path.realpath(self.root), "src", "main.py"))
        self.assertEqual(kind, "file")
        self.assertEqual(prefix, os.path.basename(self.root))
        self.assertEqual(description, os.sep + os.path.join("src", "main.py"))

    def test_empty_query_lists_one_level(self):
        rows = self.run_search("", recursive=False)
        self.assertEqual(sorted((r[0], r[2]) for r in rows), [("README.md", "file"), ("src", "dir")])

    def test_max_results(self):
        self.assertEqual(len(self.run_search("", maxresults=1)), 1)


class CommandoTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        os.makedirs(os.path.join(root, "src"))
        with open(os.path.join(root, "src", "main.py"), "w") as f:
            f.write("x")
        self.root = root
        self.prefs = PrefSet()
        self.window = FakeWindow(root)
        from qtedit.toolbox import model as toolbox_model
        self.tools_tmp = tempfile.TemporaryDirectory()
        self.window._toolbox_root = self.tools_tmp.name
        os.makedirs(os.path.join(self.window._toolbox_root, "Python"))
        toolbox_model.create_item(self.window._toolbox_root, "hello world", toolbox_model.SNIPPET, "hi")
        toolbox_model.create_item(os.path.join(self.window._toolbox_root, "Python"), "main guard",
                                  toolbox_model.SNIPPET, "if __name__")
        toolbox_model.create_item(self.window._toolbox_root, "make", toolbox_model.COMMAND, "make")
        self.window.tabs.addTab(FakeTab("main.py", os.path.join(root, "src", "main.py")), "main.py")
        self.window.tabs.addTab(FakeTab("other.txt", "/elsewhere/other.txt"), "other.txt")
        self.c = commando.Commando(self.window, self.prefs, commando_scopes.default_scopes())

    def tearDown(self):
        self.c.hide()
        self.c.deleteLater()
        self.window.deleteLater()
        self.tmp.cleanup()
        self.tools_tmp.cleanup()

    def names(self):
        return [r.name for r in self.c._rendered]

    def key(self, key, mods=Qt.KeyboardModifier.NoModifier, text=""):
        event = QKeyEvent(QEvent.Type.KeyPress, key, mods, text)
        return self.c._on_key_nav(event)

    def test_everything_lists_scopes(self):
        self.assertEqual(self.c.scope.id, "scope-combined")
        self.c.show_commando()
        self.assertTrue(wait_for(lambda: self.names() == ["Bookmarks", "Commands", "Files", "Open Files",
                                                          "Packages", "Shell", "Tools"]))
        self.assertEqual([r.accesskey for r in self.c._rendered], ["B", "C", "F", "O", "P", "S", "T"])

    def test_selecting_a_scope_result_selects_the_scope(self):
        self.c.show_commando()
        wait_for(lambda: self.c._rendered)
        self.c.results.setCurrentRow(2)
        self.key(Qt.Key.Key_Return)
        self.assertEqual(self.c.scope.id, "scope-files")
        # Escape goes back to the quick scope.
        self.key(Qt.Key.Key_Escape)
        self.assertEqual(self.c.scope.id, "scope-combined")

    def test_commands_scope_runs_the_command(self):
        self.c.show_commando("scope-commands")
        self.c.search("save all")
        self.assertTrue(wait_for(lambda: self.names() == ["General: Save All"]))
        self.key(Qt.Key.Key_Return)
        self.assertFalse(self.c.isVisible())
        self.assertTrue(wait_for(lambda: self.window.ran == ["cmd_saveAll"]))

    def test_open_files_scope(self):
        self.c.show_commando("scope-openfiles")
        self.assertTrue(wait_for(lambda: sorted(self.names()) == ["main.py", "other.txt"]))
        self.c.search("main")
        self.assertTrue(wait_for(lambda: self.names() == ["main.py"]))
        result = self.c._rendered[0]
        self.assertEqual(result.description, os.sep + os.path.join("src", "main.py"))
        self.assertEqual(result.description_prefix, os.path.basename(self.root))
        self.window.tabs.setCurrentIndex(1)
        self.key(Qt.Key.Key_Return)
        self.assertEqual(self.window.tabs.currentIndex(), 0)

    def test_files_scope_subscope_and_open(self):
        self.c.show_commando("scope-files")
        self.assertTrue(wait_for(lambda: self.names() == ["src"]))
        self.key(Qt.Key.Key_Return)  # a directory: search inside it
        self.assertEqual(self.c.subscope.name, "src")
        self.assertTrue(wait_for(lambda: self.names() == ["main.py"]))
        self.assertEqual(self.c._rendered[0].description_prefix, "src")
        self.key(Qt.Key.Key_Left)  # back out
        self.assertIsNone(self.c.subscope)
        self.c.search("main")
        self.assertTrue(wait_for(lambda: self.names() == ["main.py"]))
        self.key(Qt.Key.Key_Return)
        self.assertEqual(self.window.opened, [os.path.join(os.path.realpath(self.root), "src", "main.py")])

    def test_everything_searches_all_scopes(self):
        self.c.show_commando()
        self.c.search("main")
        self.assertTrue(wait_for(lambda: sorted((r.scope, r.name) for r in self.c._rendered) ==
                                 [("scope-files", "main.py"), ("scope-openfiles", "main.py")]))
        self.assertTrue(self.c.scope_filter.isVisibleTo(self.c))

    def test_no_results(self):
        self.c.show_commando("scope-commands")
        self.c.search("zzzz")
        self.assertTrue(wait_for(lambda: self.names() == ["No Results"]))
        self.assertIsNone(self.c.selected_result())

    def test_expand_and_favourite(self):
        self.c.show_commando("scope-commands")
        self.c.search("save all")
        wait_for(lambda: self.names() == ["General: Save All"])
        self.key(Qt.Key.Key_Right)
        self.assertTrue(self.c.subscope.is_expanded)
        self.assertTrue(wait_for(lambda: self.names() == ["Open", "Favourite"]))
        self.c.results.setCurrentRow(1)
        self.key(Qt.Key.Key_Return)
        self.assertEqual(self.prefs.get(commando.FAVOURITES_PREF), ["cmd_saveAll"])
        self.assertTrue(wait_for(lambda: self.names() == ["Open", "Un-Favourite"]))

    def test_navigation_wraps(self):
        self.c.show_commando()
        wait_for(lambda: len(self.c._rendered) == 7)
        self.key(Qt.Key.Key_Up)
        self.assertEqual(self.c.results.currentRow(), 6)
        self.key(Qt.Key.Key_Down)
        self.assertEqual(self.c.results.currentRow(), 0)
        self.key(Qt.Key.Key_Down)
        self.assertEqual(self.c.tip_label.text(), "Commands - Run commands or invoke menu's")

    def test_tools_scope(self):
        self.c.show_commando("scope-tools")
        self.assertTrue(wait_for(lambda: self.names()[:2] == ["Commands", "Snippets"]))
        self.c.results.setCurrentRow(1)
        self.key(Qt.Key.Key_Return)  # into Snippets
        self.assertTrue(wait_for(lambda: sorted(self.names()) == ["hello world", "main guard"]))
        self.c.search("python")  # matches the folder
        self.assertTrue(wait_for(lambda: self.names() == ["main guard"]))
        self.assertEqual(self.c._rendered[0].description, "snippet - Python")
        self.key(Qt.Key.Key_Return)
        self.assertTrue(wait_for(lambda: self.window.ran == ["main guard"]))

    def test_find_tools_order(self):
        from qtedit.toolbox import model as toolbox_model
        root = toolbox_model.scan_toolbox(self.window._toolbox_root)
        self.assertEqual([i.name for i, _d in commando_scopes.find_tools(root, "ma", [])],
                         ["make", "main guard"])
        self.assertEqual([i.name for i, _d in commando_scopes.find_tools(root, "ma", ["Python"])],
                         ["main guard", "make"])
        self.assertEqual([i.name for i, _d in commando_scopes.find_tools(root, "", [], "command")], ["make"])

    def test_bookmarks_scope(self):
        from qtedit.editor import CodeEditor
        from qtedit.editor_commands import MARKNUM_BOOKMARK
        editor = CodeEditor()
        editor.setText("one\ntwo\nthree\n")
        editor.markerAdd(1, MARKNUM_BOOKMARK)
        editor.markerAdd(2, MARKNUM_BOOKMARK)
        self.window._editor = lambda: editor
        self.c.show_commando("scope-bookmarks")
        self.assertTrue(wait_for(lambda: self.names() == ["line 2", "line 3"]))
        self.assertEqual(self.c._rendered[1].description, "three")
        self.c.search("thr")
        self.assertTrue(wait_for(lambda: self.names() == ["line 3"]))
        self.key(Qt.Key.Key_Return)
        self.assertEqual(editor.currentPos(), editor.lineEndPosition(2))

    def test_file_commands(self):
        self.c.show_commando("scope-files")
        wait_for(lambda: self.names() == ["src"])
        self.key(Qt.Key.Key_Right)
        self.assertTrue(wait_for(lambda: self.names() == ["Open", "Open in Places", "Show in Places",
                                                          "Favourite", "Add Shortcut", "Copy",
                                                          "Create File", "Move", "Rename"]))
        self.c.search("move")
        self.assertTrue(wait_for(lambda: self.names() == ["Move"]))
        self.key(Qt.Key.Key_Return)
        self.assertIsNone(self.c.subscope)
        self.assertEqual(self.c.tip_label.text(), 'Moving: "src", expand a folder to paste it')

    def test_shell_scope_output_in_the_hud(self):
        self.c.show_commando("scope-shell")
        self.c.search(SHELL_COMMAND)
        self.assertTrue(wait_for(lambda: self.names() == [SHELL_COMMAND]))
        self.assertEqual(self.c._rendered[0].description, self.root)
        self.key(Qt.Key.Key_Return)
        self.assertTrue(wait_for(lambda: self.names()[1:] == ["hello", "world"]))
        self.assertTrue(self.c.isVisible())
        self.assertEqual(self.prefs.get("commando_shell_history"), [SHELL_COMMAND])
        # Run before: offered again.
        self.c.search("ech")
        self.assertTrue(wait_for(lambda: self.names() == ["ech", SHELL_COMMAND]))
        self.c.search(FAIL_COMMAND)
        self.assertTrue(wait_for(lambda: self.names() == [FAIL_COMMAND]))
        self.key(Qt.Key.Key_Return)
        self.assertTrue(wait_for(lambda: self.names()[1:] == ["(exit code 1)"]))

    def test_shell_scope_output_elsewhere(self):
        from qtedit import run
        for pref, run_in in (("command-output-window", run.OUTPUT_WINDOW),
                             ("new-console", run.NEW_CONSOLE), ("no-console", run.NO_CONSOLE)):
            self.window.ran.clear()
            self.prefs.set("commando_shell_output", pref)
            self.c.show_commando("scope-shell")
            self.c.search("make all")
            self.assertTrue(wait_for(lambda: self.names()[:1] == ["make all"]))
            self.c.results.setCurrentRow(0)
            self.key(Qt.Key.Key_Return)
            self.assertFalse(self.c.isVisible())
            self.assertEqual(self.window.ran, [("make all", self.root, run_in)])

    def test_toggle_hides(self):
        self.c.toggle()
        self.assertTrue(self.c.isVisible())
        self.c.toggle()
        self.assertFalse(self.c.isVisible())


if __name__ == "__main__":
    unittest.main()

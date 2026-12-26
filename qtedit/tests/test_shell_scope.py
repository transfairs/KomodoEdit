"""Komodo IDE's Shell scope: namespaces walked level by level in
Commando, "run command", the output options, Everything's whole command
lines, the npm namespace and the interpreter prefs."""

import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from qtedit import commando, commando_scopes, shell_scope  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.shell_scope import common, npm  # noqa: E402

_app = QApplication.instance() or QApplication([])


def spin(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def flush_deletes():
    """The deleteLater'd windows deleted now: left pending, their
    deletion closes the next test's popup (the unified menu's)."""
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def wait_for(condition, timeout=5000):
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


class FakeWindow(QWidget):
    def __init__(self, root):
        super().__init__()
        self._project = None
        self._places = FakePlaces(root)
        self.ran = []
        self.opened = []
        window = self

        class Runner:
            def command(self, command, **options):
                window.ran.append((command, options))
                return True
        self._runner = Runner()

    def _editor(self):
        return None

    def _komodo_commands(self):
        return {}

    def open_file(self, path):
        self.opened.append(path)


SAMPLE = {
    "command": "tool",
    "description": "A sample tool",
    "env": {"SAMPLE": "1"},
    "results": [
        {"command": "install", "description": "Install things", "weight": 10, "placeholder": "Package name",
         "results": lambda query, callback: callback({"left-pad": {"description": "pads"},
                                                      "right-pad": {}})},
        "list",
        {"command": ["init", ":ot"]},
        {"command": "config", "results": ["get", "set"]},
    ],
}


class ShellScopeTestCase(unittest.TestCase):
    def setUp(self):
        self.addCleanup(flush_deletes)
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.prefs = PrefSet()
        self.prefs.set("commando_search_delay", 0)
        self.prefs.set("commando_result_render_delay", 0)
        self.window = FakeWindow(self.root)
        self.window.resize(800, 600)
        self.window.show()
        self.addCleanup(self.window.deleteLater)
        saved = dict(shell_scope.NAMESPACES)
        self.addCleanup(lambda: (shell_scope.NAMESPACES.clear(), shell_scope.NAMESPACES.update(saved)))
        shell_scope.NAMESPACES.clear()
        shell_scope.register_namespace("tool", SAMPLE)
        self.c = commando.Commando(self.window, self.prefs, commando_scopes.default_scopes(), parent=None)
        self.addCleanup(self.c.deleteLater)
        self.addCleanup(self.c.hide)

    def names(self):
        return [r.name for r in self.c._rendered]

    def key(self, key):
        QTest.keyClick(self.c.search_box, key)

    def test_levels_and_run_command(self):
        self.c.show_commando("scope-shell")
        self.c.search("to")
        self.assertTrue(wait_for(lambda: self.names() == ["tool", "run command"]))
        tool = self.c._rendered[0]
        self.assertEqual(tool.description, "A sample tool")
        self.c.select_results([tool])
        self.assertTrue(wait_for(lambda: self.names()[:1] == ["run command"]))
        self.assertEqual(set(self.names()[1:]), {"install", "list", "init", "config"})
        # Weights: an entry's weight is added; the empty query puts "run command" first.
        self.assertEqual(self.names()[1], "install")
        config = next(r for r in self.c._rendered if r.name == "config")
        self.c.select_results([config])
        self.assertTrue(wait_for(lambda: set(self.names()) == {"run command", "get", "set"}))
        get = next(r for r in self.c._rendered if r.name == "get")
        self.c.results.setCurrentRow(self.c._rendered.index(get))
        shell = shell_scope.scope().shell(self.c)
        self.assertEqual(shell["command"], "tool config get")
        self.assertEqual(shell["env"], {"SAMPLE": "1"})

    def test_callable_subset_and_output_options(self):
        self.prefs.set(shell_scope.OUTPUT_PREF, "command-output-window")
        self.c.show_commando("scope-shell")
        self.c.search("tool ")
        self.assertTrue(wait_for(lambda: self.c.subscope is not None and self.c.subscope.name == "tool"))
        self.c.search("install ")
        self.assertTrue(wait_for(lambda: self.c.subscope is not None and self.c.subscope.name == "install"))
        self.assertEqual(self.c.search_box.placeholderText(), "Package name")
        self.assertTrue(wait_for(lambda: "left-pad" in self.names()))
        self.c.search("left")
        self.assertTrue(wait_for(lambda: self.names()[:1] == ["left-pad"]))
        self.c.results.setCurrentRow(0)
        self.key(Qt.Key.Key_Return)  # a level of its own: entered
        self.assertTrue(wait_for(lambda: self.c.subscope.name == "left-pad"))
        self.assertTrue(wait_for(lambda: self.names()[:1] == ["run command"]))
        self.c.results.setCurrentRow(0)
        self.key(Qt.Key.Key_Return)
        self.assertFalse(self.c.isVisible())
        command, options = self.window.ran[-1]
        self.assertEqual(command, "tool install left-pad")
        self.assertEqual(options["cwd"], self.root)
        self.assertEqual(options["runIn"], "command-output-window")
        self.assertEqual(options["env"], "SAMPLE=1")

    def test_cmdlets(self):
        shell = {"env": {}, "command": ["tool", "init", ":ot"], "options": {}}
        self.prefs.set(shell_scope.OUTPUT_PREF, "hud")
        shell = shell_scope.ShellScope.parse_options(self.c, shell)
        self.assertEqual((shell["command"], shell["options"]["runIn"]), (["tool", "init"], "new-console"))
        shell = shell_scope.ShellScope.parse_options(
            self.c, {"env": {}, "command": ["ls", ":oi"], "options": {}})
        self.assertEqual(shell["options"], {"runIn": "no-console", "insertOutput": True})

    def test_typed_command_runs_in_the_hud(self):
        self.prefs.set(shell_scope.OUTPUT_PREF, "hud")
        self.c.show_commando("scope-shell")
        self.c.search("echo hello --opt= x")
        self.assertTrue(wait_for(lambda: self.names() == ["run command"]))
        seen = []
        with mock.patch.object(shell_scope.ShellScope, "run_in_hud",
                               lambda self_, window, command, cwd, env=None, command_list=None: seen.append(
                                   (command, cwd))):
            self.key(Qt.Key.Key_Return)
        self.assertEqual(seen, [("echo hello --opt=x", self.root)])

    def test_hud_output(self):
        after = []
        shell_scope.scope().after_command.append(after.append)
        self.addCleanup(shell_scope.scope().after_command.remove, after.append)
        command = "echo hello& echo world" if sys.platform.startswith("win") else "echo hello; echo world"
        hud = shell_scope.scope().run_in_hud(self.window, command, self.root, {}, command.split())
        self.addCleanup(hud.close)
        self.assertTrue(wait_for(lambda: not hud.running))
        self.assertEqual(hud.text().split(), ["hello", "world"])
        self.assertEqual(hud.label.text(), "$ " + command)
        self.assertEqual(after, [command.split()])

    def test_everything_reads_whole_command_lines(self):
        self.c.show_commando("scope-combined")
        self.c.search("tool config g")
        self.assertTrue(wait_for(lambda: "tool config get" in self.names()))
        self.assertIn("run command", self.names())
        self.assertNotIn("tool config set", self.names())
        self.c.search("tool install left")
        spin(200)
        self.assertNotIn("left-pad", self.names())  # callable subsets: not in Everything

    def test_show_subscope(self):
        self.c.show_subscope("scope-shell", "tool", "toolconfig")
        self.assertTrue(wait_for(lambda: self.c.subscope is not None and self.c.subscope.name == "config"))
        self.assertTrue(wait_for(lambda: {"get", "set"} <= set(self.names())))


class NpmTestCase(unittest.TestCase):
    def setUp(self):
        self.addCleanup(flush_deletes)
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.window = FakeWindow(self.root)
        self.addCleanup(self.window.deleteLater)

    def test_namespace(self):
        space = npm.namespace()
        names = [k for k, _d in shell_scope.entries(space["results"])]
        self.assertEqual(names[:3], ["install", "uninstall", "init"])
        self.assertIn("unstar", names)
        self.assertEqual(space["command"](), '"npm"')

    def test_installed_and_search(self):
        out = ("project@1.0.0 /p\n\u251c\u2500\u2500 left-pad@1.3.0\n\u2514\u2500\u2500 @babel/core@7.24.0\n")
        self.assertEqual(npm.list_installed_from(out), {"left-pad@1.3.0": {"command": "left-pad"},
                                                        "@babel/core@7.24.0": {"command": "@babel/core"}})
        body = b'{"objects": [{"package": {"name": "left-pad", "description": "String left pad"}}]}'

        class Response:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, *args):
                return body
        seen = []
        with mock.patch("urllib.request.urlopen", lambda url, timeout: seen.append(url) or Response()):
            got = []
            npm.search_install("left pad", got.append)
        self.assertEqual(got, [{"left-pad": {"description": "String left pad"}}])
        self.assertIn("text=left", seen[0])

    def test_button_menu_and_initialize(self):
        self.assertFalse(npm.is_enabled(self.window))
        with open(os.path.join(self.root, "package.json"), "w") as f:
            f.write('{"scripts": {"test": "jest", "build": "tsc"}}')
        self.assertTrue(npm.is_enabled(self.window))
        items = npm.menu_items(self.window)
        self.assertEqual([i["label"] if i else None for i in items],
                         ["Initialize", "Install Package", "Run Command ..", None, "Script: test", "Script: build"])
        self.assertEqual(items[4]["acceltext"], "jest")
        items[4]["command"]()
        self.assertEqual(self.window.ran[-1][0], '"npm" run test')
        target = os.path.join(self.root, "new")
        os.makedirs(target)
        runs = []
        with mock.patch.object(common, "ask_directory", lambda *a: target), \
                mock.patch.object(common, "run_in_hud", lambda window, command, cwd, env=None, on_success=None:
                                  runs.append((command, cwd)) or on_success()):
            with open(os.path.join(target, "package.json"), "w") as f:
                f.write("{}")
            npm.initialize(self.window)
        self.assertEqual(runs, [('"npm" init -f', target)])
        self.assertEqual(self.window.opened, [os.path.join(target, "package.json")])


class PrefsTestCase(unittest.TestCase):
    def test_interpreter_pref_box(self):
        from qtedit import prefs_panels
        saved = dict(shell_scope.NAMESPACES)
        self.addCleanup(lambda: (shell_scope.NAMESPACES.clear(), shell_scope.NAMESPACES.update(saved)))
        npm.register()
        url = prefs_panels.panel_url("nodejs")
        node = prefs_panels.with_overlays(url, prefs_panels.load_ui()["panels"][url])
        ids = []

        def walk(n, depth=0):
            if depth == 2:
                ids.append(n.get("attrs", {}).get("id"))
            for child in n.get("children", []):
                walk(child, depth + 1)
        walk(node)
        self.assertIn(npm.PREF + "GroupBox", ids)
        # After the anchor (the other Node.js tools' boxes go there too).
        self.assertGreater(ids.index(npm.PREF + "GroupBox"), ids.index("defaultNodejsInterpreterGroupBox"))
        self.assertTrue(all(i and i.endswith("GroupBox") for i in ids[1:ids.index(npm.PREF + "GroupBox")]))
        self.assertIn(npm.PREF, prefs_panels.SUPPORTED_PREFS)


class IdeGroupboxTestCase(unittest.TestCase):
    def test_ide_ids(self):
        from qtedit import prefs_panels
        ui = prefs_panels.load_ui()
        for panel, ids in prefs_panels.IDE_GROUPBOX_IDS.items():
            node = ui["panels"][prefs_panels.panel_url(panel)]
            for element_id in ids.values():
                self.assertIsNotNone(prefs_panels._find(node, element_id), element_id)


class MainWindowTestCase(unittest.TestCase):
    def test_registered_at_startup(self):
        from qtedit import toolbar
        from qtedit.main_window import MainWindow
        window = MainWindow(restore=False)
        self.addCleanup(flush_deletes)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close_without_asking)
        for name in shell_scope.TOOLS:
            self.assertIn(name, shell_scope.NAMESPACES)
        self.assertIn(npm.BUTTON_ID, [b.id for b in toolbar.DYNAMIC])
        c = window.commando()
        self.assertEqual(c.scopes[shell_scope.SCOPE_ID].description, "Run Shell commands, invoke package managers")
        self.assertIn(shell_scope.SCOPE_ID, commando_scopes.EverythingScope()._scopes(c))
        self.assertIn(toolbar.ADD_BUTTON_ID, [b.id for b in toolbar.DYNAMIC])
        empty = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, empty, True)
        with mock.patch.object(shell_scope, "places_dir", lambda w: empty), \
                mock.patch.object(shell_scope, "cwd", lambda w: empty):
            labels = [item["label"] for item in toolbar.available_to_add(window)]
        for label in ("Node Package Manager", "Yarn Package Manager", "Pip", "Gem", "Composer", "Cpanm",
                      "Cordova CLI", "PhoneGap CLI"):
            self.assertIn(label, labels)
        self.assertNotIn("Grunt Tasks", labels)

    def test_status_icons(self):
        self.assertIsNone(shell_scope._status_icon({}))
        self.assertFalse(shell_scope._status_icon({"running": True}).isNull())


if __name__ == "__main__":
    unittest.main()

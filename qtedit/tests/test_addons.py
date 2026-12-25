import json
import os
import shutil
import stat
import tempfile
import textwrap
import time
import unittest
import zipfile
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMainWindow, QMenu, QStatusBar  # noqa: E402

from qtedit import addons, addons_ui, keybindings, prefs, windows  # noqa: E402
from qtedit.commando import Commando  # noqa: E402
from qtedit.menus import MenuBuilder  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.workspace import TYPE_HORIZONTAL, TYPE_ICONS, KoPane  # noqa: E402

_app = QApplication.instance() or QApplication([])

EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "examples", "addons", "wordcount")

MAIN = '''
log = []

def activate(addon):
    log.append(("activate", addon.id))
    {body}

def deactivate(addon):
    log.append(("deactivate", addon.id))
'''


def write_addon(parent, addon_id="test@qtedit", body="pass", manifest=None, files=None, folder=None):
    path = os.path.join(parent, folder or addon_id)
    os.makedirs(path, exist_ok=True)
    data = {"id": addon_id, "name": addon_id.split("@")[0].title(), "version": "1.0",
            "description": "A test add-on", "api": 1, "main": "main.py"}
    data.update(manifest or {})
    with open(os.path.join(path, addons.MANIFEST), "w", encoding="utf-8") as f:
        json.dump(data, f)
    with open(os.path.join(path, "main.py"), "w", encoding="utf-8") as f:
        f.write(MAIN.format(body=textwrap.indent(textwrap.dedent(body), "    ").strip()))
    for name, text in (files or {}).items():
        with open(os.path.join(path, name), "w", encoding="utf-8") as f:
            f.write(text)
    return path


def module_of(manager, addon_id):
    return manager.get(addon_id).addon.module


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.system = os.path.join(self.tmp, "system")
        self.user = os.path.join(self.tmp, "user")
        self.src = os.path.join(self.tmp, "src")
        for d in (self.system, self.user, self.src):
            os.makedirs(d)
        self.prefs = PrefSet()
        saved = prefs._global_prefs
        prefs._global_prefs = self.prefs
        self.addCleanup(setattr, prefs, "_global_prefs", saved)
        patcher = mock.patch.object(addons, "data_dir_for",
                                    side_effect=lambda i: os.path.join(self.tmp, "data", i))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.manager = addons.AddonManager(self.system, lambda: self.user, self.prefs)
        addons.set_manager(self.manager)
        self.addCleanup(addons.set_manager, None)
        keybindings.clear_cache()
        self.addCleanup(keybindings.clear_cache)


class ManifestTestCase(unittest.TestCase):
    def test_valid(self):
        m = addons.Manifest.from_dict({"id": "a@b.c", "name": "A", "main": "main.py", "api": 1})
        self.assertEqual((m.id, m.name, m.kind), ("a@b.c", "A", addons.ADDONS))
        self.assertEqual(addons.Manifest.from_dict({"id": "s", "color_schemes": "schemes"}).kind,
                         addons.SCHEMES)
        self.assertEqual(addons.Manifest.from_dict({"id": "k", "keybinding_schemes": "k"}).kind,
                         addons.KEYBINDS)

    def test_invalid(self):
        for data in ([], {}, {"id": "../x"}, {"id": "a b"}, {"id": "a", "main": "../evil.py"},
                     {"id": "a", "main": "/etc/passwd"}, {"id": "a", "icon": 3}, {"id": "a", "api": "1"}):
            with self.assertRaises(addons.AddonError, msg=data):
                addons.Manifest.from_dict(data)


class LifecycleTestCase(_Base):
    def test_scan_start_and_disable(self):
        write_addon(self.user, "one@t")
        write_addon(self.system, "sys@t")
        os.makedirs(os.path.join(self.user, "not-an-addon"))
        self.manager.start()
        self.assertEqual(sorted(self.manager.packages), ["one@t", "sys@t"])
        self.assertTrue(self.manager.get("sys@t").system)
        one = self.manager.get("one@t")
        self.assertTrue(one.active)
        module = one.addon.module
        self.assertEqual(module.log, [("activate", "one@t")])
        self.manager.disable("one@t")
        self.assertFalse(one.active)
        self.assertEqual(module.log[-1], ("deactivate", "one@t"))
        self.assertEqual(self.prefs.get(addons.DISABLED_PREF), ["one@t"])
        self.manager.enable("one@t")
        self.assertTrue(one.active)
        # A fresh module: the old one was dropped.
        self.assertIsNot(one.addon.module, module)
        self.assertEqual(self.prefs.get(addons.DISABLED_PREF), [])

    def test_share_tool_goes_with_the_addon(self):
        from qtedit import share
        write_addon(self.user, "sharer@t", body="addon.register_share('paste', 'Paste Bin', lambda *a: None)")
        with mock.patch.dict(share.MODULES, clear=True):
            self.manager.start()
            self.assertEqual(share.MODULES["paste"].label, "Paste Bin")
            self.manager.disable("sharer@t")
            self.assertNotIn("paste", share.MODULES)

    def test_disabled_ones_stay_off(self):
        write_addon(self.user, "one@t")
        self.prefs.set(addons.DISABLED_PREF, ["one@t"])
        self.manager.start()
        self.assertFalse(self.manager.get("one@t").active)

    def test_errors_are_kept(self):
        write_addon(self.user, "broken@t", body="raise RuntimeError('boom')")
        write_addon(self.user, "syntax@t", files={"main.py": "def ("})
        write_addon(self.user, "future@t", manifest={"api": addons.API_VERSION + 1})
        self.manager.start()
        self.assertEqual(self.manager.get("broken@t").error, "RuntimeError: boom")
        self.assertIn("SyntaxError", self.manager.get("syntax@t").error)
        self.assertIn("API", self.manager.get("future@t").error)
        self.assertFalse(any(p.active for p in self.manager.packages.values()))
        self.assertFalse(self.manager.get("future@t").compatible)

    def test_failed_activate_undoes_registrations(self):
        write_addon(self.user, "half@t", body="""
            addon.register_command("half_cmd", lambda: None, label="Half")
            raise ValueError("no")""")
        self.manager.start()
        self.assertNotIn("cmd_half_cmd", keybindings.descriptions())

    def test_relative_imports_and_data_dir(self):
        write_addon(self.user, "pkg@t", body="""
            from . import helper
            addon.prefs.set("pkg_value", helper.VALUE)
            open(os.path.join(addon.data_dir(), "x"), "w").close()""",
                    files={"helper.py": "VALUE = 42\n"})
        main = os.path.join(self.user, "pkg@t", "main.py")
        with open(main, encoding="utf-8") as f:
            text = f.read()
        with open(main, "w", encoding="utf-8") as f:
            f.write("import os\n" + text)
        self.manager.start()
        self.assertEqual(self.manager.get("pkg@t").error, "")
        self.assertEqual(self.prefs.get("pkg_value"), 42)
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "data", "pkg@t", "x")))

    def test_data_only_package_brings_schemes(self):
        path = os.path.join(self.user, "dark")
        os.makedirs(os.path.join(path, "keys"))
        with open(os.path.join(path, addons.MANIFEST), "w") as f:
            json.dump({"id": "dark@t", "name": "Dark Keys", "keybinding_schemes": "keys"}, f)
        with open(os.path.join(path, "keys", "AddonKeys.kkf"), "w") as f:
            f.write("version 51\nbinding cmd_save Ctrl+Alt+S\n")
        self.assertNotIn("AddonKeys", keybindings.scheme_names())
        self.manager.start()
        self.assertEqual(self.manager.get("dark@t").kind, addons.KEYBINDS)
        self.assertIn("AddonKeys", keybindings.scheme_names())
        self.assertFalse(keybindings.is_writeable("AddonKeys"))
        self.manager.disable("dark@t")
        self.assertNotIn("AddonKeys", keybindings.scheme_names())


class InstallTestCase(_Base):
    def zip_of(self, folder, name="a.qtaddon", prefix=""):
        archive = os.path.join(self.tmp, name)
        with zipfile.ZipFile(archive, "w") as zf:
            for root, _dirs, files in os.walk(folder):
                for f in files:
                    full = os.path.join(root, f)
                    zf.write(full, prefix + os.path.relpath(full, folder))
        return archive

    def test_install_folder_and_replace(self):
        self.manager.start()
        source = write_addon(self.src, "new@t")
        package = self.manager.install(source)
        self.assertTrue(package.active)
        self.assertEqual(package.path, os.path.join(self.user, "new@t"))
        self.assertTrue(os.path.isfile(os.path.join(package.path, "main.py")))
        old_module = package.addon.module
        # Version 2 replaces it, and runs its new code.
        write_addon(self.src, "new@t", body="log.append('v2')", manifest={"version": "2.0"})
        package2 = self.manager.install(source)
        self.assertEqual(package2.version, "2.0")
        self.assertEqual(old_module.log[-1], ("deactivate", "new@t"))
        self.assertIn("v2", package2.addon.module.log)
        self.assertEqual(os.listdir(self.user), ["new@t"])

    def test_install_archives(self):
        self.manager.start()
        flat = self.zip_of(write_addon(self.src, "flat@t"), "flat.zip")
        nested = self.zip_of(write_addon(os.path.join(self.src, "n"), "nested@t"), "nested.qtaddon",
                             prefix="nested-1.0/")
        self.assertTrue(self.manager.install(flat).active)
        self.assertTrue(self.manager.install(nested).active)
        self.assertEqual(sorted(os.listdir(self.user)), ["flat@t", "nested@t"])

    def test_unsafe_archives(self):
        evil = os.path.join(self.tmp, "evil.zip")
        with zipfile.ZipFile(evil, "w") as zf:
            zf.writestr("addon.json", json.dumps({"id": "evil@t"}))
            zf.writestr("../escaped.txt", "x")
        with self.assertRaisesRegex(addons.AddonError, "Unsafe path"):
            self.manager.install(evil)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "escaped.txt")))
        link = os.path.join(self.tmp, "link.zip")
        with zipfile.ZipFile(link, "w") as zf:
            zf.writestr("addon.json", json.dumps({"id": "link@t"}))
            info = zipfile.ZipInfo("data")
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, "/etc/passwd")
        with self.assertRaisesRegex(addons.AddonError, "link"):
            self.manager.install(link)
        not_zip = os.path.join(self.tmp, "x.zip")
        with open(not_zip, "w") as f:
            f.write("nope")
        with self.assertRaisesRegex(addons.AddonError, "Not an add-on"):
            self.manager.install(not_zip)
        self.assertEqual(os.listdir(self.user), [])

    def test_uninstall_and_system(self):
        write_addon(self.system, "sys@t")
        self.manager.start()
        package = self.manager.install(write_addon(self.src, "gone@t"))
        module = package.addon.module
        self.manager.disable("gone@t")
        self.manager.uninstall("gone@t")
        self.assertIsNone(self.manager.get("gone@t"))
        self.assertFalse(os.path.exists(package.path))
        self.assertEqual(self.prefs.get(addons.DISABLED_PREF), [])
        self.assertEqual(module.log[-1], ("deactivate", "gone@t"))
        with self.assertRaisesRegex(addons.AddonError, "cannot be uninstalled|not uninstalled"):
            self.manager.uninstall("sys@t")
        with self.assertRaisesRegex(addons.AddonError, "system add-on"):
            self.manager.install(write_addon(self.src, "sys@t"))


class FakeWindow(QMainWindow):
    """What the manager needs of a MainWindow."""
    NODES = [{"type": "menu", "id": "menu_tools", "label": "Tools", "children": [
        {"type": "menuitem", "id": "a", "label": "Watch File", "command": "cmd_watch"},
        {"type": "menuitem", "id": "b", "label": "Compare", "command": "cmd_compare"}]}]

    def __init__(self):
        super().__init__()
        self.ran = []
        self.commands = {}
        self.left_pane = KoPane("workspace_left_area", TYPE_ICONS)
        self.right_pane = KoPane("workspace_right_area", TYPE_ICONS)
        self.bottom_pane = KoPane("workspace_bottom_area", TYPE_HORIZONTAL)
        self.status_bar = QStatusBar()
        self.current = None
        self._window_shortcuts = {}
        self._menu_builder = MenuBuilder(self, self.commands,
                                         keys=lambda c: keybindings.current().active_keys(c))
        self._menu_builder.build(self.menuBar(), self.NODES)
        windows.register(self)

    def _komodo_commands(self):
        return self.commands

    def _editor(self):
        return self.current

    def _run_command_id(self, command_id):
        command = self.commands[command_id]
        if command.enabled is None or command.enabled():
            command.run()

    def _apply_keybindings(self):
        scheme = keybindings.current()
        for command_id, action in self._window_shortcuts.items():
            action.setShortcuts([keybindings.to_qt(lb) for lb in scheme.active_keys(command_id)])

    def pane_with(self, widget_id):
        for pane in (self.left_pane, self.right_pane, self.bottom_pane):
            if widget_id in pane.widget_ids():
                return pane
        raise KeyError(widget_id)

    def commando(self):
        if not hasattr(self, "_commando"):
            self._commando = Commando(self, self_prefs(), [addons_ui.packages_scope()])
        return self._commando

    def close_window(self):
        windows.unregister(self)
        addons.manager().window_closed(self)


def self_prefs():
    return prefs.get_global_prefs()


def tools_labels(window):
    menu = window.menuBar().findChild(QMenu, "menu_tools")
    return [a.text() for a in menu.actions()]


WINDOW_ADDON = """
def run():
    window = addon.window()
    window.ran.append("hello")
addon.register_command("hello", run, label="Hello: Say Hello", default_bind="Ctrl+Alt+Shift+H")
addon.register_menu("Say Hello", "cmd_hello", menu="popup_tools", after="cmd_watch")
addon.register_menu("Direct", lambda: addon.window().ran.append("direct"), before="cmd_watch")
addon.register_widget("hello-widget", "Hello", lambda w: QLabel("hi"), pane="left")
def setup(window):
    window.setup_done = getattr(window, "setup_done", 0) + 1
    return lambda: setattr(window, "cleaned", True)
addon.each_window(setup)
addon.on("file_saved", lambda window, editor, path: window.ran.append(("saved", path)))
"""


class WindowTestCase(_Base):
    def setUp(self):
        super().setUp()
        source = write_addon(self.user, "hello@t", body=WINDOW_ADDON)
        main = os.path.join(source, "main.py")
        with open(main, encoding="utf-8") as f:
            text = f.read()
        with open(main, "w", encoding="utf-8") as f:
            f.write("from PySide6.QtWidgets import QLabel\n" + text)
        self.window = FakeWindow()
        self.addCleanup(self.close)
        self.manager.window_opened(self.window)

    def close(self):
        if self.window in windows.open_windows():
            self.window.close_window()
        self.window.deleteLater()

    def test_registrations_reach_the_window(self):
        self.assertEqual(self.manager.get("hello@t").error, "")
        self.assertEqual(tools_labels(self.window),
                         ["Direct", "Watch File", "Say Hello\tCtrl+Alt+Shift+H", "Compare"])
        self.assertIn("cmd_hello", self.window.commands)
        self.assertEqual(keybindings.descriptions()["cmd_hello"], "Hello: Say Hello")
        self.assertEqual(keybindings.current().active_keys("cmd_hello"), ["Ctrl+Alt+Shift+H"])
        shortcut = self.window._window_shortcuts["cmd_hello"]
        self.assertEqual([s.toString() for s in shortcut.shortcuts()], ["Ctrl+Alt+Shift+H"])
        self.assertIn("hello-widget", self.window.left_pane.widget_ids())
        self.assertEqual(self.window.setup_done, 1)
        menu = self.window.menuBar().findChild(QMenu, "menu_tools")
        menu.actions()[2].trigger()
        menu.actions()[0].trigger()
        shortcut.trigger()
        self.assertEqual(self.window.ran, ["hello", "direct", "hello"])
        self.manager.emit("file_saved", self.window, None, "/x.txt")
        self.assertEqual(self.window.ran[-1], ("saved", "/x.txt"))

    def test_disable_undoes_everything(self):
        self.manager.disable("hello@t")
        self.assertEqual(tools_labels(self.window), ["Watch File", "Compare"])
        self.assertNotIn("cmd_hello", self.window.commands)
        self.assertNotIn("cmd_hello", self.window._window_shortcuts)
        self.assertNotIn("cmd_hello", keybindings.descriptions())
        self.assertEqual(keybindings.current().active_keys("cmd_hello"), [])
        self.assertNotIn("hello-widget", self.window.left_pane.widget_ids())
        self.assertTrue(self.window.cleaned)
        self.manager.emit("file_saved", self.window, None, "/x.txt")
        self.assertEqual(self.window.ran, [])
        self.manager.enable("hello@t")
        self.assertIn("cmd_hello", self.window.commands)
        self.assertEqual(self.window.setup_done, 2)

    def test_new_and_closed_windows(self):
        second = FakeWindow()
        self.addCleanup(second.deleteLater)
        self.manager.window_opened(second)
        self.assertIn("Say Hello\tCtrl+Alt+Shift+H", tools_labels(second))
        self.assertEqual(second.setup_done, 1)
        self.assertEqual(self.window.setup_done, 1)  # not run again
        second.close_window()
        self.assertTrue(second.cleaned)
        self.assertFalse(hasattr(self.window, "cleaned"))

    def test_command_names(self):
        addon = self.manager.get("hello@t").addon
        with self.assertRaisesRegex(addons.AddonError, "already in use"):
            addon.register_command("hello", lambda: None)
        with self.assertRaisesRegex(addons.AddonError, "already in use"):
            addon.register_command("cmd_save", lambda: None)  # Komodo's
        with self.assertRaisesRegex(addons.AddonError, "not formed properly"):
            addon.register_command("bad name", lambda: None)
        with self.assertRaisesRegex(addons.AddonError, "Unknown event"):
            addon.on("nope", lambda: None)

    def test_default_keys_yield_to_the_scheme(self):
        addon = self.manager.get("hello@t").addon
        addon.register_command("other", lambda: None, default_bind="Ctrl+S")  # cmd_save's
        self.assertEqual(keybindings.current().active_keys("cmd_other"), [])
        self.assertEqual(keybindings.current().active_keys("cmd_save"), ["Ctrl+S"])
        addon.register_command("forced", lambda: None, default_bind="Ctrl+S", force_bind=True)
        self.assertEqual(keybindings.current().active_keys("cmd_forced"), ["Ctrl+S"])


class PackagesScopeTestCase(_Base):
    def setUp(self):
        super().setUp()
        write_addon(self.user, "alpha@t", manifest={"name": "Alpha"})
        write_addon(self.user, "beta@t", manifest={"name": "Beta"})
        write_addon(self.system, "core@t", manifest={"name": "Core"})
        self.prefs.set(addons.DISABLED_PREF, ["beta@t"])
        self.window = FakeWindow()
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(lambda: self.window in windows.open_windows() and self.window.close_window())
        self.manager.window_opened(self.window)
        self.c = self.window.commando()

    def wait(self):
        for _ in range(40):
            _app.processEvents()
            time.sleep(0.01)

    def names(self):
        return [(r.name, r.description_prefix) for r in self.c._rendered]

    def test_installed_and_commands(self):
        addons_ui.open_packages(self.window)
        self.wait()
        self.assertEqual(self.names(), [("Alpha", "Addons"), ("Beta", "Disabled / Addons")])
        beta = [r for r in self.c._rendered if r.name == "Beta"][0]
        self.c.expand_result(beta)
        self.wait()
        commands = {r.name: r for r in self.c._rendered}
        self.assertIn("Uninstall", commands)
        self.assertIn("Enable", commands)
        commands["Enable"].command()
        self.wait()
        self.assertTrue(self.manager.get("beta@t").active)

    def test_manage_lists(self):
        self.c.show_commando(addons_ui.SCOPE_ID)
        self.wait()
        self.assertEqual([n for n, _p in self.names()][:4],
                         ["Addons", "Color Schemes", "Keybindings", "Manage Packages"])
        manage = [r for r in self.c._rendered if r.id == "packages-manage"][0]
        self.c.select_results([manage])
        self.wait()
        system = [r for r in self.c._rendered if r.id == "packages-system"][0]
        self.c.select_results([system])
        self.wait()
        self.assertEqual(self.names(), [("Core", "System Addon / Addons")])
        self.c.expand_result(self.c._rendered[0])
        self.wait()
        self.assertNotIn("Uninstall", [r.name for r in self.c._rendered])

    def test_manager_dialog(self):
        dialog = addons_ui.AddonsManagerDialog(self.window, self.manager)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual([r.package.name for r in dialog.rows()], ["Alpha", "Beta", "Core"])
        core = dialog.rows()[2]
        self.assertFalse(hasattr(core, "remove_button"))
        beta = dialog.rows()[1]
        self.assertEqual(beta.toggle_button.text(), "Enable")
        beta.toggle_button.click()
        self.assertTrue(self.manager.get("beta@t").active)
        self.assertEqual(dialog.rows()[1].toggle_button.text(), "Disable")
        with mock.patch.object(addons_ui, "confirm_uninstall", return_value=True):
            dialog.rows()[0].remove_button.click()
        self.assertEqual([r.package.name for r in dialog.rows()], ["Beta", "Core"])
        dialog.categories.setCurrentRow(1)
        self.assertEqual(dialog.rows(), [])
        self.assertFalse(dialog.empty_label.isHidden())

    def test_install_asks_first(self):
        source = write_addon(self.src, "gamma@t")
        self.assertIsNone(addons_ui.install_from(self.window, source, self.manager,
                                                 confirm=lambda *a: False))
        self.assertIsNone(self.manager.get("gamma@t"))
        package = addons_ui.install_from(self.window, source, self.manager, confirm=lambda *a: True)
        self.assertTrue(package.active)


class ExampleTestCase(_Base):
    def test_word_count_example(self):
        window = FakeWindow()
        self.addCleanup(window.deleteLater)
        self.addCleanup(lambda: window in windows.open_windows() and window.close_window())
        self.manager.window_opened(window)
        package = self.manager.install(EXAMPLE)
        self.assertEqual(package.error, "")
        self.assertTrue(any(t.startswith("Count Words") for t in tools_labels(window)))
        editor = mock.Mock(tab_title="a.txt")
        editor.current_text.return_value = "one two, three"
        window.current = editor
        window._run_command_id("cmd_wordcount_show")
        self.assertEqual(window.status_bar.currentMessage(), "a.txt: 3 words")
        self.manager.emit("current_view_changed", window, editor)
        label = window.right_pane.widget("wordcount-widget")
        self.assertEqual(label.text(), "a.txt: 3 words")
        self.assertTrue(package.has_options())


if __name__ == "__main__":
    unittest.main()

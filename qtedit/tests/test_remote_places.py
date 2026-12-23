import os
import posixpath
import stat
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from qtedit import places, remote_places, remotefiles  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])


class MemoryConnection(remotefiles.Connection):
    """A server's files in a dict: path -> None for a folder, bytes for a
    file."""
    protocol = "sftp"

    def __init__(self, files):
        super().__init__(remotefiles.Location(protocol="sftp", hostname="example.org",
                                              username="me"), remotefiles.NoUI())
        self.files = files
        self.listings = 0

    def _get_home(self):
        return "/home/me"

    def alive(self):
        return True

    def close(self):
        pass

    def _list(self, path):
        if path not in self.files or self.files[path] is not None:
            raise remotefiles.RemoteError(f"{path}: no such folder")
        self.listings += 1
        result = []
        for name in sorted(self.files):
            if name != path and posixpath.dirname(name) == path:
                is_dir = self.files[name] is None
                result.append(remotefiles.RemoteInfo(
                    name=posixpath.basename(name), path=name,
                    mode=(stat.S_IFDIR | 0o755) if is_dir else (stat.S_IFREG | 0o644)))
        return result

    def stat(self, path, follow=True):
        path = self.fix_path(path)
        if path not in self.files:
            return None
        is_dir = self.files[path] is None
        return remotefiles.RemoteInfo(name=posixpath.basename(path) or "/", path=path,
                                      mode=(stat.S_IFDIR if is_dir else stat.S_IFREG) | 0o644)

    def read(self, path):
        if self.files.get(path) is None:
            raise remotefiles.RemoteError(f"{path}: no such file")
        return self.files[path]

    def write(self, path, data):
        self.files[path] = data
        self._touched(path)

    def mkdir(self, path):
        self.files[path] = None
        self._touched(path)

    def rename(self, old, new):
        for name in [n for n in self.files if n == old or n.startswith(old + "/")]:
            self.files[new + name[len(old):]] = self.files.pop(name)
        self._touched(old, new)

    def remove(self, path):
        del self.files[path]
        self._touched(path)

    def rmdir(self, path):
        del self.files[path]
        self._touched(path)


def make_service(connection, tmp):
    service = remotefiles.RemoteService(servers_file=os.path.join(tmp, "servers.json"))
    service.connect = lambda location, path="": connection
    return service


FILES = {
    "/": None, "/home": None, "/home/me": None,
    "/home/me/site": None,
    "/home/me/site/index.html": b"<p>",
    "/home/me/site/style.css": b"",
    "/home/me/site/old.pyc": b"",
    "/home/me/site/img": None,
    "/home/me/site/img/logo.png": b"",
}
BASE = "sftp://me@example.org"


class HelpersTestCase(unittest.TestCase):
    def test_uris(self):
        self.assertEqual(remote_places.split_uri(BASE + "/a%20b/c"), (BASE, "/a b/c"))
        self.assertEqual(remote_places.split_uri(BASE), (BASE, "/"))
        self.assertEqual(remote_places.make_uri(BASE, "/a b/~c"), BASE + "/a%20b/~c")
        self.assertEqual(remote_places.parent_uri(BASE + "/a/b"), BASE + "/a")
        self.assertEqual(remote_places.parent_uri(BASE + "/a"), BASE + "/")
        self.assertIsNone(remote_places.parent_uri(BASE + "/"))
        self.assertEqual(remote_places.parent_directories(BASE + "/home/me"), [
            ("me", BASE + "/home/me"), ("home", BASE + "/home"), (BASE, BASE + "/")])


class RemotePlaceTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.connection = MemoryConnection(dict(FILES))
        self.prefs = PrefSet()
        self.panel = places.PlacesPanel(self.prefs)
        self.panel.remote_service = make_service(self.connection, self.tmp.name)
        self.errors = []
        self.panel.place_error.connect(self.errors.append)

    def tearDown(self):
        self.panel.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def rows(self, parent=None):
        tree = self.panel.tree
        parent = tree.rootIndex() if parent is None else parent
        model = tree.model()
        return [model.index(r, 0, parent).data() for r in range(model.rowCount(parent))]

    def test_open_a_remote_place(self):
        self.assertTrue(self.panel.set_place(BASE + "/home/me/site/"))
        self.assertEqual(self.panel.place(), BASE + "/home/me/site")
        self.assertTrue(self.panel.is_remote())
        self.assertEqual(self.panel.root_button.text(), "site")
        self.assertEqual(self.prefs.get(places.PLACE_PREF), BASE + "/home/me/site")
        # Natural order, the default view's filters.
        self.assertEqual(self.rows(), ["img", "index.html", "style.css"])
        self.assertTrue(self.panel.is_folder(BASE + "/home/me/site/img"))
        self.assertFalse(self.panel.is_folder(BASE + "/home/me/site/index.html"))
        self.assertIsNone(self.panel.drop_target(self.panel.tree.rootIndex()))

    def test_folders_are_listed_when_expanded(self):
        self.panel.set_place(BASE + "/home/me/site")
        model = self.panel.tree.model()
        img = model.index(0, 0, self.panel.tree.rootIndex())
        self.assertTrue(model.hasChildren(img))
        before = self.connection.listings
        self.panel.tree.expand(img)
        if model.canFetchMore(img):
            model.fetchMore(img)
        self.assertEqual(self.rows(img), ["logo.png"])
        self.assertEqual(self.connection.listings, before + 1)

    def test_double_click_opens_the_file(self):
        self.panel.set_place(BASE + "/home/me/site")
        opened = []
        self.panel.file_activated.connect(opened.append)
        model = self.panel.tree.model()
        root = self.panel.tree.rootIndex()
        self.panel._on_double_clicked(model.index(0, 0, root))  # a folder
        self.panel._on_double_clicked(model.index(1, 0, root))
        self.assertEqual(opened, [BASE + "/home/me/site/index.html"])

    def test_navigation(self):
        self.panel.set_place(BASE + "/home/me/site")
        self.assertEqual(self.panel.parent_place(), BASE + "/home/me")
        self.panel.go_up()
        self.assertEqual(self.panel.place(), BASE + "/home/me")
        self.panel._fill_root_menu()
        labels = [a.text() for a in self.panel._root_menu.actions() if not a.isSeparator()]
        self.assertEqual(labels[:3], ["me", "home", BASE])
        self.panel.go_back()
        self.assertEqual(self.panel.place(), BASE + "/home/me/site")
        self.panel.set_place(BASE + "/")
        self.assertIsNone(self.panel.parent_place())
        # Back to a local place: the file system again.
        self.assertTrue(self.panel.set_place(self.tmp.name))
        self.assertFalse(self.panel.is_remote())
        self.assertIs(self.panel.filter_model.sourceModel(), self.panel._fs_model)
        self.assertIsNone(self.panel._remote_model)

    def test_show_file(self):
        self.panel.set_place(BASE + "/home/me")
        self.panel.show_file(BASE + "/home/me/site/style.css")  # inside: unfolded
        self.assertEqual(self.panel.place(), BASE + "/home/me")
        self.assertEqual(self.panel.selected_paths(), [BASE + "/home/me/site/style.css"])
        self.panel.set_place(BASE + "/home/me/site/img")
        self.panel.show_file(BASE + "/home/me/site/index.html")  # outside: its folder
        self.assertEqual(self.panel.place(), BASE + "/home/me/site")
        self.assertEqual(self.panel.selected_paths(), [BASE + "/home/me/site/index.html"])

    def test_failures(self):
        self.assertFalse(self.panel.set_place(BASE + "/home/me/site/index.html"))
        self.assertFalse(self.panel.set_place(BASE + "/nowhere"))
        self.assertEqual(len(self.errors), 2)
        self.assertIn("is not a directory", self.errors[0])
        self.assertIsNone(self.panel.place())
        with mock.patch.object(remote_places, "resolve", side_effect=remotefiles.LoginCancelled()):
            self.assertFalse(self.panel.set_place(BASE + "/home"))
        self.assertEqual(len(self.errors), 2)  # a cancelled login says nothing

    def test_refresh(self):
        self.panel.set_place(BASE + "/home/me/site")
        self.connection.files["/home/me/site/about.html"] = b""
        self.assertEqual(self.rows(), ["img", "index.html", "style.css"])
        self.panel.refresh()
        self.assertEqual(self.rows(), ["img", "about.html", "index.html", "style.css"])

    def test_open_remote_directory(self):
        from qtedit import remote_ui
        with mock.patch.object(remote_ui, "browse", return_value=[BASE + "/home/me/site"]) as browse:
            self.assertTrue(self.panel.open_remote_directory())
        self.assertEqual(browse.call_args.args[1], remote_ui.MODE_FOLDER)
        self.assertEqual(self.panel.place(), BASE + "/home/me/site")
        with mock.patch.object(remote_ui, "browse", return_value=[]) as browse:
            self.assertFalse(self.panel.open_remote_directory())
        self.assertEqual(browse.call_args.args[2], BASE + "/home/me/site")


class RemotePlaceWindowTestCase(unittest.TestCase):
    def setUp(self):
        from qtedit.main_window import MainWindow
        self.tmp = tempfile.TemporaryDirectory()
        self.connection = MemoryConnection(dict(FILES))
        self.window = MainWindow()
        self.places = self.window._places
        self.places.remote_service = make_service(self.connection, self.tmp.name)
        self.places.set_place(BASE + "/home/me/site")

    def tearDown(self):
        QApplication.clipboard().clear()
        self.window.close()
        self.window.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def menu_labels(self, paths):
        from PySide6.QtWidgets import QMenu
        menu = QMenu()
        self.window._fill_places_context_menu(menu, paths)
        return [a.text() for a in menu.actions() if not a.isSeparator()]

    def test_context_menu(self):
        site = BASE + "/home/me/site"
        self.assertEqual(self.menu_labels([site + "/index.html"]), [
            "Open", "Compare File With\u2026", "Cut", "Copy", "Paste", "Undo", "Find...", "Replace...",
            "Rename...", "Delete", "Refresh Status", "Show in File Manager"])
        self.assertEqual(self.menu_labels([site + "/img"]), [
            "New File...", "New Folder...", "New File From Template...", "New Folder From Template...",
            "New Template from this Folder...", "Cut", "Copy", "Paste", "Undo", "Find...", "Replace...",
            "Rename...", "Delete", "Refresh Status", "Show in File Manager", "Make This Folder Root"])
        self.assertEqual(self.menu_labels([site + "/index.html", site + "/style.css"])[:2],
                         ["Open", "Compare Files..."])
        from PySide6.QtWidgets import QMenu
        menu = QMenu()
        self.window._fill_places_context_menu(menu, [site + "/img"])
        enabled = {a.text(): a.isEnabled() for a in menu.actions()}
        self.assertFalse(enabled["Find..."])
        self.assertFalse(enabled["New File From Template..."])
        self.assertFalse(enabled["Show in File Manager"])
        self.assertTrue(enabled["Cut"])
        commands = self.window._komodo_commands()
        self.assertFalse(commands["cmd_findInPlace"].enabled())
        self.assertFalse(commands["cmd_places_showInFinder"].enabled())
        self.assertTrue(commands["cmd_places_goUpOneFolder"].enabled())

    def test_new_rename_delete(self):
        site = BASE + "/home/me/site"
        opened = []
        with mock.patch("qtedit.main_window.QInputDialog.getText", return_value=("new.txt", True)), \
                mock.patch.object(self.window, "open_file", side_effect=opened.append):
            self.assertEqual(self.window._remote_new_item(site, folder=False), site + "/new.txt")
        self.assertEqual(self.connection.files["/home/me/site/new.txt"], b"")
        self.assertEqual(opened, [site + "/new.txt"])
        with mock.patch("qtedit.main_window.QInputDialog.getText", return_value=("docs", True)):
            self.window._remote_new_item(site, folder=True)
        self.assertIsNone(self.connection.files["/home/me/site/docs"])
        self.assertIn("docs", [self.places.tree.model().index(r, 0, self.places.tree.rootIndex()).data()
                               for r in range(self.places.tree.model().rowCount(self.places.tree.rootIndex()))])

        with mock.patch("qtedit.main_window.QInputDialog.getText", return_value=("renamed.txt", True)):
            self.window._places_rename(site + "/new.txt")
        self.assertIn("/home/me/site/renamed.txt", self.connection.files)
        self.assertNotIn("/home/me/site/new.txt", self.connection.files)

        with mock.patch("qtedit.main_window.QMessageBox.question",
                        return_value=QMessageBox.StandardButton.Yes):
            self.window._places_delete(site + "/img")
        self.assertNotIn("/home/me/site/img", self.connection.files)
        self.assertNotIn("/home/me/site/img/logo.png", self.connection.files)

    def test_cut_copy_paste_undo(self):
        site = BASE + "/home/me/site"
        files = self.connection.files
        self.window.places_copy([site + "/index.html"], copying=True)
        self.assertEqual(self.window._places_clipboard_items(), ([site + "/index.html"], True))
        self.assertTrue(self.window.places_paste([site + "/img"]))
        self.assertEqual(files["/home/me/site/img/index.html"], b"<p>")
        self.assertIn("/home/me/site/index.html", files)
        # The name is taken now.
        with mock.patch("qtedit.main_window.QMessageBox.warning") as warning:
            self.assertFalse(self.window.places_paste([site + "/img"]))
        self.assertIn("already exists", warning.call_args.args[2])

        # A folder can't go into itself; a cut one moves by renaming.
        self.window.places_copy([site + "/img"], copying=False)
        with mock.patch("qtedit.main_window.QMessageBox.warning") as warning:
            self.assertFalse(self.window.places_paste([site + "/img"]))
        self.assertIn("into itself", warning.call_args.args[2])
        files["/home/me/site/sub"] = None
        self.places.refresh(site)
        self.assertTrue(self.window.places_paste([site + "/sub"]))
        self.assertEqual(files["/home/me/site/sub/img/logo.png"], b"")
        self.assertNotIn("/home/me/site/img", files)
        self.assertEqual(self.window._places_clipboard_items()[0], [])
        tools = self.places._tools_menu
        self.places._fill_tools_menu()
        undo = [a for a in tools.actions() if a.text() == "Undo"][0]
        self.assertTrue(undo.isEnabled())
        undo.trigger()
        self.places._fill_tools_menu()
        self.assertFalse([a for a in tools.actions() if a.text() == "Undo"][0].isEnabled())
        self.assertIn("/home/me/site/img/logo.png", files)
        self.assertNotIn("/home/me/site/sub/img", files)

        # Downloads and uploads.
        local = os.path.join(self.tmp.name, "local")
        os.mkdir(local)
        with open(os.path.join(local, "up.txt"), "wb") as f:
            f.write(b"up")
        self.window.places_copy([os.path.join(local, "up.txt")], copying=True)
        self.assertTrue(self.window.places_paste([site + "/img/logo.png"]))
        self.assertEqual(files["/home/me/site/img/up.txt"], b"up")
        self.window.places_copy([site + "/img"], copying=True)
        self.places.set_place(local)
        self.assertTrue(self.window.places_paste([local]))
        with open(os.path.join(local, "img", "up.txt"), "rb") as f:
            self.assertEqual(f.read(), b"up")
        self.assertIn("/home/me/site/img", files)

    def test_compare(self):
        site = BASE + "/home/me/site"
        self.connection.files["/home/me/site/other.html"] = b"<b>"
        with mock.patch.object(remotefiles, "service", return_value=self.places.remote_service), \
                mock.patch("qtedit.diff_view.DiffWindow.show"):
            window = self.window.open_diff_window(site + "/index.html", site + "/other.html")
        self.assertIsNotNone(window)
        local = os.path.join(self.tmp.name, "x.html")
        with open(local, "w") as f:
            f.write("<i>")
        shown = []
        with mock.patch.object(remotefiles, "service", return_value=self.places.remote_service), \
                mock.patch.object(self.window, "open_diff_window", side_effect=lambda *a: shown.append(a)):
            self.assertTrue(self.window.places_compare_file_with(site + "/index.html", ask=lambda d: local))
        self.assertEqual(shown, [(site + "/index.html", local)])

    def test_failure_is_reported(self):
        with mock.patch("qtedit.main_window.QInputDialog.getText", return_value=("x", True)), \
                mock.patch.object(self.connection, "write",
                                  side_effect=remotefiles.RemoteError("Permission denied")), \
                mock.patch("qtedit.main_window.QMessageBox.warning") as warning:
            self.assertIsNone(self.window._remote_new_item(BASE + "/home/me/site", folder=False))
        self.assertIn("Permission denied", warning.call_args.args[2])


class StartupTestCase(unittest.TestCase):
    def test_a_remote_place_is_opened_after_the_start(self):
        from qtedit.main_window import MainWindow
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
        old = prefs.get(places.PLACE_PREF)
        prefs.set(places.PLACE_PREF, BASE + "/home/me/site")
        calls = []

        def resolve(_service, uri):
            calls.append(uri)
            raise remotefiles.RemoteError("Connection refused")
        try:
            with mock.patch.object(remote_places, "resolve", side_effect=resolve):
                window = MainWindow()
                self.assertEqual(calls, [])
                self.assertFalse(window._places.is_remote())
                local = window._places.place()
                for _ in range(5):
                    _app.processEvents()
                self.assertEqual(calls, [BASE + "/home/me/site"])
                self.assertEqual(window._places.place(), local)
            window.close()
            window.deleteLater()
            _app.processEvents()
        finally:
            prefs.set(places.PLACE_PREF, old)


if __name__ == "__main__":
    unittest.main()

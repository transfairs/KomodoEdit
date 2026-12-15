import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from qtedit import mapped_uris  # noqa: E402
from qtedit.mapped_uris import MappedEditor  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.prefs_dialog import PreferencesDialog  # noqa: E402

_app = QApplication.instance() or QApplication([])

URL = "chrome://komodo/content/pref/pref-mappeduri.xul"


def prefs_with(mapping):
    prefs = PrefSet()
    prefs.set("mappedPaths", mapping)
    return prefs


class GetMappedURITestCase(unittest.TestCase):
    """uriparse.getMappedURI."""

    def test_longest_prefix_wins(self):
        prefs = prefs_with("http://test/a/##file:///test/a/::http://test/a/b/##file:///local/b/")
        self.assertEqual(mapped_uris.get_mapped_uri("http://test/a/x.php", prefs), "file:///test/a/x.php")
        self.assertEqual(mapped_uris.get_mapped_uri("http://test/a/b/c/y.php", prefs), "file:///local/b/c/y.php")
        self.assertEqual(mapped_uris.get_mapped_uri("http://other/z", prefs), "http://other/z")

    def test_plain_path_target_becomes_uri(self):
        prefs = prefs_with("http://test/##/srv/www/")
        self.assertEqual(mapped_uris.get_mapped_uri("http://test/i.html", prefs), "file:///srv/www/i.html")

    def test_parse_skips_broken_entries(self):
        self.assertEqual(mapped_uris.parse("::a##b::junk"), [("a", "b")])
        self.assertEqual(mapped_uris.parse(""), [])


class ResolveDropTestCase(unittest.TestCase):
    def test_file_and_mapped_url(self):
        prefs = prefs_with("http://site/##file:///srv/site/")
        self.assertEqual(mapped_uris.resolve_dropped_url("file:///tmp/x.py", prefs=prefs), ("file", "/tmp/x.py"))
        self.assertEqual(mapped_uris.resolve_dropped_url("http://site/i.php", prefs=prefs),
                         ("file", "/srv/site/i.php"))
        self.assertEqual(mapped_uris.resolve_dropped_url("ftp://h/x", prefs=prefs), ("remote", "ftp://h/x"))

    def test_unmapped_web_url_asks(self):
        prefs = PrefSet()
        ask = lambda _parent, _prefs: "text"
        self.assertEqual(mapped_uris.resolve_dropped_url("http://h/p", prefs=prefs, ask=ask), ("text", "http://h/p"))
        self.assertIsNone(mapped_uris.resolve_dropped_url("http://h/p", prefs=prefs, ask=lambda _p, _q: None))

    def test_map_the_url_adds_a_mapping_and_retries(self):
        prefs = prefs_with("")
        edit = lambda uri, _path, _parent: ("http://h/", "file:///srv/h/")
        result = mapped_uris.resolve_dropped_url("http://h/p.html", prefs=prefs, ask=lambda _p, _q: "map", edit=edit)
        self.assertEqual(result, ("file", "/srv/h/p.html"))
        self.assertEqual(prefs.get("mappedPaths"), "::http://h/##file:///srv/h/")  # uriparse.js addMappedURI


class MappedEditorPanelTestCase(unittest.TestCase):
    def setUp(self):
        self.prefs = prefs_with("http://a/##file:///a/::http://b/##file:///b/")
        self.dialog = PreferencesDialog(prefs=self.prefs)
        self.editor = self.dialog.panel(URL).elements["mappings"]
        self.answers = []
        MappedEditor.edit_window = staticmethod(lambda uri, path, parent: self.answers.pop(0))

    def tearDown(self):
        MappedEditor.edit_window = staticmethod(mapped_uris.edit_mapping)
        self.dialog.deleteLater()
        _app.processEvents()

    def test_loads_without_changes(self):
        self.assertTrue(self.editor.isEnabled())
        self.assertEqual(self.editor.tree.topLevelItemCount(), 2)
        self.assertFalse(self.editor.buttons["deleteDir"].isEnabled())
        self.assertEqual(self.dialog.changes(), {})

    def test_add_move_delete(self):
        self.answers = [("http://c/", "file:///c/")]
        self.editor.buttons["addDir"].click()
        self.assertTrue(self.editor.buttons["moveUpDir"].isEnabled())
        self.assertFalse(self.editor.buttons["moveDownDir"].isEnabled())
        self.editor.buttons["moveUpDir"].click()
        self.assertEqual(self.dialog.changes()["mappedPaths"],
                         "http://a/##file:///a/::http://c/##file:///c/::http://b/##file:///b/")
        self.editor.tree.setCurrentItem(self.editor.tree.topLevelItem(0))
        self.editor.buttons["deleteDir"].click()
        self.dialog.accept()
        self.assertEqual(self.prefs.get("mappedPaths"), "http://c/##file:///c/::http://b/##file:///b/")

    def test_double_click_edits(self):
        item = self.editor.tree.topLevelItem(1)
        self.editor.tree.setCurrentItem(item)
        self.answers = [("http://b2/", "file:///b2/")]
        self.editor.tree.itemDoubleClicked.emit(item, 0)
        self.assertEqual(self.dialog.changes()["mappedPaths"], "http://a/##file:///a/::http://b2/##file:///b2/")


class PathMapDialogTestCase(unittest.TestCase):
    def test_ok_needs_both_and_path_becomes_uri(self):
        from PySide6.QtWidgets import QDialogButtonBox
        dialog = mapped_uris.PathMapDialog("http://x/", "file:///srv/x/")
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.path_edit.text(), "/srv/x/")
        ok = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.assertTrue(ok.isEnabled())
        dialog.uri_edit.clear()
        self.assertFalse(ok.isEnabled())
        self.assertEqual(dialog.path(), "file:///srv/x/")


class EditorDropTestCase(unittest.TestCase):
    def test_dropped_file_reaches_the_window(self):
        from PySide6.QtWidgets import QMainWindow
        from qtedit.editor import CodeEditor

        class Window(QMainWindow):
            dropped = []

            def open_dropped_urls(self, urls):
                self.dropped.extend(urls)

        window = Window()
        self.addCleanup(window.deleteLater)
        editor = CodeEditor()
        window.setCentralWidget(editor)
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile("/tmp/dropped.txt")])
        event = QDropEvent(QPoint(5, 5), Qt.DropAction.CopyAction, data,
                           Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
        editor.dropEvent(event)
        self.assertEqual([QUrl(u).toLocalFile() for u in Window.dropped], ["/tmp/dropped.txt"])
        self.assertEqual(editor.length(), 0)


class UrlActionTestCase(unittest.TestCase):
    """dragdrop.js: customButtons(..., "dragdrop_uri")."""

    def test_remembered_action_skips_the_dialog(self):
        prefs = PrefSet()
        prefs.set("donotask_dragdrop_uri", True)
        prefs.set("donotask_action_dragdrop_uri", "Drop as Text")
        with mock.patch("qtedit.dialogs.MessageDialog.ask", side_effect=AssertionError("asked")):
            self.assertEqual(mapped_uris.ask_url_action(None, prefs), "text")

    def test_dont_ask_stores_the_answer(self):
        from qtedit.dialogs import MessageDialog
        prefs = PrefSet()
        seen = {}

        def answer(dialog):
            seen["buttons"] = [b.text() for b in dialog.findChildren(QPushButton)]
            seen["default"] = [b.text() for b in dialog.findChildren(QPushButton) if b.isDefault()]
            seen["tooltip"] = [b.toolTip() for b in dialog.findChildren(QPushButton) if b.text() == "View &Source"]
            dialog.do_not_ask.setChecked(True)
            return "View &Source"

        with mock.patch.object(MessageDialog, "ask", answer):
            self.assertEqual(mapped_uris.ask_url_action(None, prefs), "source")
        self.assertEqual(seen["buttons"], ["View &Source", "&Map the URL", "&Drop as Text", "Cancel"])
        self.assertEqual(seen["default"], ["View &Source"])
        self.assertEqual(seen["tooltip"], ["View the page source of this URL."])
        self.assertTrue(prefs.get("donotask_dragdrop_uri"))
        self.assertEqual(prefs.get("donotask_action_dragdrop_uri"), "View Source")

    def test_cancel(self):
        with mock.patch("qtedit.dialogs.MessageDialog.ask", return_value="Cancel"):
            self.assertIsNone(mapped_uris.ask_url_action(None, PrefSet()))


class WindowDropTestCase(unittest.TestCase):
    def setUp(self):
        from qtedit.main_window import MainWindow
        self.window = MainWindow()

    def tearDown(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()

    def test_view_source_opens_a_read_only_view(self):
        page = b"<html><body>hi</body></html>"
        editor = self.window.view_url_source("http://example.invalid/dir/page.html", fetch=lambda url, t: page)
        self.assertEqual(editor.current_text(), page.decode())
        self.assertTrue(editor.readOnly())
        self.assertFalse(editor.modify())
        self.assertIsNone(editor.filepath)
        index = self.window.tabs.indexOf(editor)
        self.assertEqual(self.window.tabs.tabText(index), "page.html")
        self.assertEqual(self.window.tabs.tabToolTip(index), "http://example.invalid/dir/page.html")

    def test_drop_view_source_and_remote(self):
        with mock.patch.object(mapped_uris, "resolve_dropped_url",
                               side_effect=[("source", "http://h/p"), ("remote", "sftp://h/x")]), \
                mock.patch.object(self.window, "view_url_source") as view, \
                mock.patch.object(self.window, "open_file") as open_file:
            self.window.open_dropped_urls(["http://h/p", "sftp://h/x"])
        view.assert_called_once_with("http://h/p")
        open_file.assert_called_once_with("sftp://h/x")

    def test_create_mapped_uri(self):
        import tempfile
        from qtedit.prefs import get_global_prefs
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "page.php")
            open(path, "w").close()
            self.window.open_file(path)
            seen = []

            def ask(uri, path_uri, project_name, parent):
                seen.append((uri, path_uri, project_name))
                return "http://site/page.php", path_uri, False
            prefs = get_global_prefs()
            before = prefs.get("mappedPaths", "")
            try:
                self.assertTrue(self.window.create_mapped_uri(ask))
                self.assertEqual(seen, [(None, QUrl.fromLocalFile(path).toString(), None)])
                self.assertTrue(prefs.get("mappedPaths").endswith(
                    "::http://site/page.php##" + QUrl.fromLocalFile(path).toString()))
                self.assertFalse(self.window.create_mapped_uri(lambda *a: None))
            finally:
                prefs.set("mappedPaths", before)

    def test_path_map_dialog_target(self):
        dialog = mapped_uris.PathMapDialog("http://x/", "", target=True, project_name="web")
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.project_radio.text(), "'web' Project")
        self.assertTrue(dialog.project_radio.isEnabled())
        self.assertFalse(dialog.project_radio.isChecked())
        dialog = mapped_uris.PathMapDialog("http://x/", "", target=True)
        self.addCleanup(dialog.deleteLater)
        self.assertFalse(dialog.project_radio.isEnabled())

    def test_view_source_failure_warns(self):
        def fail(url, timeout):
            raise OSError("unreachable")
        with mock.patch("qtedit.main_window.QMessageBox.warning") as warning:
            self.assertIsNone(self.window.view_url_source("http://h/", fetch=fail))
        self.assertIn("unreachable", warning.call_args[0][2])


if __name__ == "__main__":
    unittest.main()

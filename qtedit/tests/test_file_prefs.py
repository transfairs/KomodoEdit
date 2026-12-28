import os
import stat
import tempfile
import unittest

from PySide6.QtWidgets import QApplication

from qtedit import eol, file_prefs
from qtedit.editor import CodeEditor
from qtedit.prefs import PrefSet

app = QApplication.instance() or QApplication([])

PROPERTIES = "chrome://komodo/content/pref/file-properties.xul"


def labels(entries):
    return [e["label"] for e in entries]


class FakeWindow:
    """What file-properties' script calls on the main window."""

    def __init__(self):
        self.calls = []
        self.status_bar = type("Bar", (), {"refresh": lambda self: None})()

    def set_view_language(self, view, name):
        self.calls.append(("set", name))

    def reset_view_language(self, view):
        self.calls.append(("reset",))


class CategoryTreeTestCase(unittest.TestCase):
    def test_file_and_project_categories(self):
        from qtedit.scc_ui import properties
        properties.register()  # Komodo IDE's page, which the window registers
        view = file_prefs.category_tree("view")
        self.assertEqual(labels(view), ["File Preferences"])
        self.assertEqual(labels(view[0]["children"]),
                         ["Advanced", "Browser Preview", "Editor", "Languages", "Source Code Control",
                          "Syntax Checking"])
        project = file_prefs.category_tree("project")
        self.assertEqual(labels(project), ["Project Preferences"])
        self.assertEqual(labels(project[0]["children"]),
                         ["Editor", "Environment", "Internationalization", "Languages",
                          "Mapped URIs", "Source Code Control", "Syntax Checking"])

    def test_permissions_label(self):
        self.assertEqual(file_prefs.permissions_label(0o644), "-rw-r--r--")
        self.assertEqual(file_prefs.permissions_label(0o4755), "-rwsr-xr-x")
        self.assertEqual(file_prefs.permissions_label(0o1770, is_dir=True), "drwxrwx--T")
        dialog = file_prefs.FilePermissionsDialog(0o640)
        self.assertEqual(dialog.mode.text(), "640")
        dialog.mode.setText("755")
        dialog._mode_edited("755")
        self.assertEqual(dialog.permissions(), 0o755)


class FilePropertiesTestCase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self._dir.name, "a.py")
        with open(self.path, "w") as f:
            f.write("a\nb\n")
        os.chmod(self.path, 0o644)
        self.editor = CodeEditor()
        self.editor.setText("a\nb\n")
        self.editor.filepath = self.path
        self.editor.tab_title = "a.py"
        self.editor.setEOLMode(eol.SCINTILLA_EOL[eol.EOL_LF])
        self.window = FakeWindow()
        self.prefs = PrefSet()
        self.editor.use_prefs(self.prefs)

    def tearDown(self):
        self._dir.cleanup()

    def _dialog(self):
        dialog = file_prefs.open_dialog(None, "view", self.prefs, view=self.editor)
        dialog.context["window"] = self.window
        return dialog, dialog.panel(PROPERTIES)

    def test_shows_the_file(self):
        _dialog, panel = self._dialog()
        e = panel.elements
        self.assertEqual(e["properties-name"].text(), "a.py")
        self.assertEqual(e["location"].text(), self._dir.name)
        self.assertEqual(e["size"].text(), "4 bytes")
        if os.name != "nt":  # Windows has no POSIX modes
            self.assertEqual(e["file_permissions_label"].text(), "-rw-r--r--")
        self.assertEqual(e["lineEndings"].currentData(), "EOL_LF")
        self.assertFalse(e["preserveLineEndings"].isEnabled())

    def test_line_endings_language_and_permissions(self):
        dialog, panel = self._dialog()
        script = panel._script
        e = panel.elements
        e["lineEndings"].setCurrentIndex(e["lineEndings"].findData("EOL_CRLF"))
        script.set_line_ending("EOL_CRLF")
        e["preserveLineEndings"].setChecked(False)
        script.set_field("language", "Perl")
        script.permissions = 0o600
        script.set_field("file_permissions", 0o600)
        self.assertTrue(dialog.apply())
        self.assertEqual(self.editor.eOLMode(), eol.SCINTILLA_EOL[eol.EOL_CRLF])
        self.assertEqual(self.editor.current_text(), "a\r\nb\r\n")
        self.assertEqual(self.prefs.get("endOfLine"), "CRLF")
        self.assertEqual(self.window.calls, [("set", "Perl")])
        if os.name != "nt":  # Windows has no POSIX modes
            self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        script.reset_language()
        dialog.apply()
        self.assertEqual(self.window.calls[-1], ("reset",))

    def test_pref_pages_write_the_files_own_prefs(self):
        parent = PrefSet()
        self.prefs.set_parent(parent)
        dialog, _panel = self._dialog()
        indentation = dialog.panel("chrome://komodo/content/pref/pref-indentation.xul")
        indentation.elements["tabWidth"].setText("3")
        dialog.apply()
        self.assertEqual(self.prefs.as_dict().get("tabWidth"), 3)
        self.assertFalse(parent.has_local("tabWidth"))
        self.assertEqual(self.editor.tabWidth(), 3)


if __name__ == "__main__":
    unittest.main()

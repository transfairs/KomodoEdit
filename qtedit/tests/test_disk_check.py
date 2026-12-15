import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from qtedit import disk_check  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.dialogs import SelectFromListDialog, alert, select_from_list  # noqa: E402

_app = QApplication.instance() or QApplication([])


def click_later(text, prepare=None):
    """Click a button of the next modal dialog."""
    def answer():
        dialog = _app.activeModalWidget()
        if prepare:
            prepare(dialog)
        [b for b in dialog.findChildren(QPushButton) if b.text() == text][0].click()
    QTimer.singleShot(0, answer)


class ClassifyTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.editors = []

    def tearDown(self):
        for editor in self.editors:
            editor.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def editor(self, name, text="one\n"):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w") as f:
            f.write(text)
        editor = CodeEditor()
        editor.setText(text)
        editor.setSavePoint()
        editor.filepath = path
        disk_check.note_disk_state(editor)
        self.editors.append(editor)
        return editor

    def test_changed_removed_conflicted(self):
        same, changed, removed, dirty = (self.editor(n) for n in ("a", "b", "c", "d"))
        for e in (changed, dirty):
            with open(e.filepath, "w") as f:
                f.write("two\n")
        os.remove(removed.filepath)
        dirty.appendText(1, "x")
        self.assertEqual(disk_check.classify(self.editors), ([changed], [removed], [dirty]))
        # Each change is reported once.
        self.assertEqual(disk_check.classify(self.editors), ([], [], []))
        with open(removed.filepath, "w") as f:
            f.write("back\n")
        self.assertEqual(disk_check.classify(self.editors), ([removed], [], []))
        self.assertFalse(same.modify())

    def test_untitled_and_snippets_are_skipped(self):
        untitled = CodeEditor()
        snippet = self.editor("s")
        snippet.toolbox_item = object()
        os.remove(snippet.filepath)
        self.editors.append(untitled)
        self.assertEqual(disk_check.classify([untitled, snippet]), ([], [], []))

    def test_unsaved_changes(self):
        editor = self.editor("u.txt", "a\nb\n")
        diff = disk_check.unsaved_changes(editor.filepath, "a\nc")
        path = editor.filepath
        self.assertEqual(diff.splitlines(), [
            f"Index: {path}", f"--- {path}", f"+++ {path} (unsaved)", "@@ -1,2 +1,2 @@",
            " a", "-b", "+c"])

    def test_mark_dirty_until_save_point(self):
        editor = self.editor("m")
        editor.mark_dirty()
        self.assertTrue(editor.modify())
        editor.setSavePoint()
        self.assertFalse(editor.modify())


class RemoteClassifyTestCase(unittest.TestCase):
    """checkNetworkDiskFile: remote files are compared by their stats."""

    def setUp(self):
        from unittest import mock
        from qtedit import remotefiles
        self.stats = {}

        class Service:
            def stat(_self, uri):
                value = self.stats[uri]
                if isinstance(value, Exception):
                    raise value
                return value
        patcher = mock.patch.object(remotefiles, "service", lambda: Service())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.editor = CodeEditor()
        self.addCleanup(self.editor.deleteLater)
        self.editor.filepath = "sftp://host/x.txt"

    def info(self, mtime, size=3):
        from qtedit.remotefiles import RemoteInfo
        return RemoteInfo(name="x.txt", path="/x.txt", mtime=mtime, size=size)

    def test_off_by_default(self):
        self.stats["sftp://host/x.txt"] = self.info(1)
        disk_check.note_disk_state(self.editor)
        self.assertIsNone(self.editor.disk_md5)
        self.stats["sftp://host/x.txt"] = self.info(2)
        self.assertEqual(disk_check.classify([self.editor]), ([], [], []))

    def test_changed_and_removed(self):
        self.stats["sftp://host/x.txt"] = self.info(1)
        disk_check.note_disk_state(self.editor, True)
        self.assertEqual(disk_check.classify([self.editor], True), ([], [], []))
        self.stats["sftp://host/x.txt"] = self.info(2)
        self.assertEqual(disk_check.classify([self.editor], True), ([self.editor], [], []))
        self.assertEqual(disk_check.classify([self.editor], True), ([], [], []))
        self.stats["sftp://host/x.txt"] = OSError("offline")
        self.assertEqual(disk_check.classify([self.editor], True), ([], [], []))
        self.stats["sftp://host/x.txt"] = None
        self.assertEqual(disk_check.classify([self.editor], True), ([], [self.editor], []))

    def test_first_look_after_turning_it_on(self):
        disk_check.note_disk_state(self.editor)
        self.stats["sftp://host/x.txt"] = self.info(5)
        self.assertEqual(disk_check.classify([self.editor], True), ([], [], []))
        self.stats["sftp://host/x.txt"] = self.info(5, size=4)
        self.assertEqual(disk_check.classify([self.editor], True), ([self.editor], [], []))


class DialogsTestCase(unittest.TestCase):
    def test_select_from_list_buttons(self):
        dialog = SelectFromListDialog("T", "P", ["a", "b", "c"])
        click_later("Clear All")
        QTimer.singleShot(10, lambda: (dialog.list.item(2).setSelected(True),
                                       dialog._accept.click()))
        self.assertEqual(dialog.ask(), [2])
        dialog.deleteLater()

    def test_do_not_ask_pref(self):
        prefs = PrefSet()
        click_later("OK", lambda d: d.do_not_ask.setChecked(True))
        self.assertEqual(select_from_list(prefs, "T", "P", ["a", "b"], "x"), [0, 1])
        self.assertEqual((prefs.get("donotask_x"), prefs.get("donotask_action_x")), (True, "All"))
        # Answered from the prefs now, without a dialog.
        self.assertEqual(select_from_list(prefs, "T", "P", ["a", "b", "c"], "x"), [0, 1, 2])

    def test_partial_choice_is_not_remembered(self):
        prefs = PrefSet()
        click_later("OK", lambda d: (d.list.item(0).setSelected(False), d.do_not_ask.setChecked(True)))
        self.assertEqual(select_from_list(prefs, "T", "P", ["a", "b"], "x"), [1])
        self.assertIsNone(prefs.get("donotask_x"))

    def test_cancel(self):
        click_later("Cancel")
        self.assertIsNone(select_from_list(PrefSet(), "T", "P", ["a"]))

    def test_alert_do_not_show_again(self):
        prefs = PrefSet()
        click_later("OK", lambda d: d.do_not_ask.setChecked(True))
        alert(prefs, "prompt", "text", "title", "y")
        self.assertIs(prefs.get("donotask_y"), True)
        alert(prefs, "prompt", "text", "title", "y")  # no dialog: would block


if __name__ == "__main__":
    unittest.main()

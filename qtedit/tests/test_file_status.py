import os
import stat
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import main_window  # noqa: E402
from qtedit.prefs import get_global_prefs  # noqa: E402

_app = QApplication.instance() or QApplication([])


@unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root can write read-only files")
class FileStatusTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "a.txt")
        with open(self.path, "w") as f:
            f.write("x\n")
        self.window = main_window.MainWindow()

    def tearDown(self):
        os.chmod(self.path, stat.S_IRUSR | stat.S_IWUSR)
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def read_only_shown(self):
        editor = self.window._editor()
        index = self.window.tabs.indexOf(editor)
        return self.window.tabs.tabBar(index).is_read_only(self.window.tabs.local_index(index))

    def test_lock_follows_the_file(self):
        os.chmod(self.path, stat.S_IRUSR)
        self.window.open_file(self.path)
        self.assertTrue(self.read_only_shown())
        bar = self.window.tabs.tabBar(self.window.tabs.indexOf(self.window._editor()))
        locked_width = bar.tabSizeHint(0).width()
        os.chmod(self.path, stat.S_IRUSR | stat.S_IWUSR)
        self.window._background_file_check()
        self.assertFalse(self.read_only_shown())
        self.assertEqual(bar.tabSizeHint(0).width(), locked_width - 12)

    def test_background_timer_follows_the_prefs(self):
        timer = self.window._background_check_timer
        self.assertTrue(timer.isActive())
        self.assertEqual(timer.interval(), 15 * 60 * 1000)
        prefs = get_global_prefs()
        try:
            prefs.set("diskBackgroundMinutes", 2)
            self.assertEqual(timer.interval(), 2 * 60 * 1000)
            prefs.set("diskBackgroundCheck", False)
            self.assertFalse(timer.isActive())
        finally:
            prefs.delete("diskBackgroundMinutes")
            prefs.delete("diskBackgroundCheck")


if __name__ == "__main__":
    unittest.main()

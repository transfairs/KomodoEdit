import io
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMainWindow  # noqa: E402

from qtedit import tail  # noqa: E402

_app = QApplication.instance() or QApplication([])


class TailTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.path = os.path.join(self.tmp, "app.log")
        with open(self.path, "w") as f:
            f.write("one\ntwo\n")

    def test_follows_the_file(self):
        window = tail.TailWindow(self.path)
        self.addCleanup(window.deleteLater)
        self.assertEqual(window.windowTitle(), f"Watch: app.log ({self.tmp})")
        self.assertTrue(window.view.readOnly())
        self.assertEqual(bytes(window.view.getText(window.view.textLength() + 1)).decode().rstrip("\x00"), "one\ntwo\n")
        with open(self.path, "a") as f:
            f.write("three\n")
        os.utime(self.path, ns=(time.time_ns() + 10**9,) * 2)
        window.check_file()
        text = bytes(window.view.getText(window.view.textLength() + 1)).decode().rstrip("\x00")
        self.assertEqual(text, "one\ntwo\nthree\n")
        self.assertEqual(window.view.lineFromPosition(window.view.currentPos()), 3)

    def test_view_error_log_reuses_the_window(self):
        parent = QMainWindow()
        self.addCleanup(parent.deleteLater)
        first = tail.view_error_log(parent, self.path)
        self.assertIs(tail.view_error_log(parent, self.path), first)
        with mock.patch("qtedit.tail.QMessageBox.warning") as warn:
            self.assertIsNone(tail.view_error_log(parent, os.path.join(self.tmp, "none.log")))
        warn.assert_called_once()
        first.close()

    def test_start_log_tees_stderr(self):
        saved = sys.stderr
        self.addCleanup(setattr, sys, "stderr", saved)
        sys.stderr = io.StringIO()
        log = os.path.join(self.tmp, "sub", "pystderr.log")
        with mock.patch("PySide6.QtCore.qInstallMessageHandler"):
            self.assertEqual(tail.start_log(log), log)
        sys.stderr.write("boom\n")
        with open(log) as f:
            self.assertEqual(f.read(), "boom\n")


if __name__ == "__main__":
    unittest.main()

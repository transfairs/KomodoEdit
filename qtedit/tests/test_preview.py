import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import preview  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])

BROWSERS = [("/usr/bin/firefox", "firefox"), ("/usr/bin/google-chrome", "googlechrome")]


class PreviewTestCase(unittest.TestCase):

    def test_possible_browsers(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("firefox", "chromium-browser", "other"):
                path = os.path.join(d, name)
                with open(path, "w") as f:
                    f.write("#!/bin/sh\n")
                os.chmod(path, 0o755)
            self.assertEqual(preview.possible_browsers([d]),
                             [(os.path.join(d, "firefox"), "firefox"),
                              (os.path.join(d, "chromium-browser"), "chromium")])

    def test_method_and_path(self):
        prefs = PrefSet()
        self.assertEqual(preview.method_and_path("komodo", prefs, BROWSERS), (preview.OTHER_GROUP, None))
        prefs.set(preview.METHOD_PREF, preview.EXTERNAL)
        self.assertEqual(preview.method_and_path("komodo", prefs, BROWSERS), (preview.OTHER_GROUP, None))
        self.assertEqual(preview.method_and_path("", prefs, BROWSERS), (preview.EXTERNAL, None))
        self.assertEqual(preview.method_and_path("googlechrome", prefs, BROWSERS),
                         (preview.EXTERNAL, "/usr/bin/google-chrome"))

    def test_remember_and_dialog(self):
        prefs = PrefSet()
        self.assertIsNone(preview.remembered(prefs, "/a.html"))
        preview.remember(prefs, "/a.html", "http://localhost/a", "firefox")
        self.assertEqual(preview.remembered(prefs, "/a.html"),
                         {"preview_path": "http://localhost/a", "preview_browser": "firefox"})
        dialog = preview.PickPreviewDialog("/a.html", "firefox", BROWSERS)
        self.assertEqual(dialog.windowTitle(), "Preview 'a.html'in Browser")
        self.assertEqual([dialog.browser_list.itemText(i) for i in range(dialog.browser_list.count())],
                         ["In a Komodo Tab", "/usr/bin/firefox", "/usr/bin/google-chrome"])
        dialog.remember.setChecked(True)
        self.assertEqual(dialog.result_values(),
                         {"preview": "/a.html", "browserType": "firefox", "remember": True})
        self.assertEqual(preview.to_url("http://x/y").toString(), "http://x/y")
        self.assertTrue(preview.to_url("/tmp/a.html").isLocalFile())


if __name__ == "__main__":
    unittest.main()

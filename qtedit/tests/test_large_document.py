import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import large_document, main_window  # noqa: E402
from qtedit.prefs import PrefSet, get_global_prefs  # noqa: E402

_app = QApplication.instance() or QApplication([])


def prefs(byte_count=100, line_count=10, line_length=50):
    result = PrefSet()
    result.set("documentByteCountThreshold", byte_count)
    result.set("documentLineCountThreshold", line_count)
    result.set("documentLineLengthThreshold", line_length)
    return result


class ClassifyTestCase(unittest.TestCase):
    def test_thresholds(self):
        self.assertEqual(large_document.classify("a\n" * 3, prefs()), (large_document.NOT_LARGE, False))
        self.assertEqual(large_document.classify("a" * 101, prefs(line_length=0))[0], large_document.ANY_LARGE)
        self.assertEqual(large_document.classify("a" * 60, prefs(line_length=0))[0], large_document.UDL_LARGE)
        self.assertEqual(large_document.classify("a\n" * 11, prefs())[0], large_document.ANY_LARGE)
        self.assertEqual(large_document.classify("a\n" * 6, prefs())[0], large_document.UDL_LARGE)
        self.assertEqual(large_document.classify("a" * 50, prefs(byte_count=0)), (large_document.ANY_LARGE, True))
        self.assertEqual(large_document.classify("a" * 25, prefs(byte_count=0)), (large_document.UDL_LARGE, True))
        # 0 turns a metric off.
        self.assertEqual(large_document.classify("a" * 500, prefs(0, 0, 0))[0], large_document.NOT_LARGE)

    def test_long_line_only_for_files_new_to_komodo(self):
        text = "a" * 2001
        self.assertEqual(large_document.classify(text, prefs(0, 0, 0)), (large_document.NOT_LARGE, False))
        self.assertEqual(large_document.classify(text, prefs(0, 0, 0), new_to_komodo=True),
                         (large_document.NOT_LARGE, True))

    def test_is_large(self):
        self.assertFalse(large_document.is_large(large_document.NOT_LARGE, True))
        self.assertTrue(large_document.is_large(large_document.UDL_LARGE, True))
        self.assertFalse(large_document.is_large(large_document.UDL_LARGE, False))
        self.assertTrue(large_document.is_large(large_document.ANY_LARGE, False))


class WindowTestCase(unittest.TestCase):
    NAMES = ("documentByteCountThreshold", "documentLineCountThreshold", "documentLineLengthThreshold")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.global_prefs = get_global_prefs()
        self.saved = {name: self.global_prefs.get(name) for name in self.NAMES}
        for name, value in zip(self.NAMES, (100, 10, 0)):
            self.global_prefs.set(name, value)
        self.window = main_window.MainWindow()
        self.alerts = []
        patcher = mock.patch.object(main_window, "alert",
                                    lambda prefs, prompt, text=None, **kw: self.alerts.append((prompt, text, kw)))
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        for name, value in self.saved.items():
            self.global_prefs.set(name, value)
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def open(self, name, text):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w") as f:
            f.write(text)
        self.window.open_file(path)
        return path, self.window._editor()

    def test_large_file_opens_as_text(self):
        path, editor = self.open("big.py", "x = 1\n" * 30)
        self.assertEqual(editor.language_name(), "Text")
        self.assertEqual(editor.prefs.get("originalLanguage"), "Python3")
        self.assertEqual(self.alerts, [(large_document.PROMPT, large_document.TEXT_TEMPLATE.format(path, "Python3"),
                                        {"do_not_ask_pref": "treat_large_documents_as_text", "parent": self.window})])

    def test_udl_large_only_avoids_udl_languages(self):
        _path, editor = self.open("half.py", "x = 1\n" * 6)
        self.assertEqual(editor.language_name(), "Python3")
        _path, editor = self.open("half.php", "<?php\n" * 6)
        self.assertEqual(editor.language_name(), "Text")
        self.assertEqual(editor.prefs.get("originalLanguage"), "PHP")

    def test_small_file_keeps_its_language(self):
        _path, editor = self.open("small.py", "x = 1\n")
        self.assertEqual(editor.language_name(), "Python3")
        self.assertEqual(self.alerts, [])


if __name__ == "__main__":
    unittest.main()

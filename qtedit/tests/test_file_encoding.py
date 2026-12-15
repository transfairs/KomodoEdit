import codecs
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import eol, file_encoding, find_in_files, main_window  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])


def prefs(**values):
    p = PrefSet()
    defaults = dict(encodingDefault="utf-8", encodingAutoDetect=True, encodingXMLDec=True, encodingHTML=False,
                    encodingModeline=True)
    for name, value in {**defaults, **values}.items():
        p.set(name, value)
    return p


class DetectTestCase(unittest.TestCase):
    def test_utf8_and_ascii(self):
        self.assertEqual(file_encoding.detect("äö".encode("utf-8"), prefs()), ("äö", "utf-8", False))
        self.assertEqual(file_encoding.detect(b"plain", prefs()), ("plain", "utf-8", False))

    def test_latin1_falls_back(self):
        self.assertEqual(file_encoding.detect("äö".encode("latin-1"), prefs()), ("äö", "iso8859-1", False))

    def test_default_encoding(self):
        text, encoding, _bom = file_encoding.detect("€".encode("cp1252"), prefs(encodingDefault="cp1252"))
        self.assertEqual((text, encoding), ("€", "cp1252"))

    def test_bom(self):
        self.assertEqual(file_encoding.detect(codecs.BOM_UTF8 + "x".encode(), prefs()), ("x", "utf-8", True))
        data = codecs.BOM_UTF16_LE + "hi".encode("utf-16-le")
        self.assertEqual(file_encoding.detect(data, prefs()), ("hi", "utf-16-le", True))

    def test_xml_declaration(self):
        data = '<?xml version="1.0" encoding="iso-8859-15"?>\n<a>€</a>'.encode("iso8859-15")
        # Without a BOM the declaration is only read from valid UTF-8 (as in Komodo).
        self.assertEqual(file_encoding.detect(data, prefs())[1], "iso8859-1")
        data = '<?xml version="1.0" encoding="iso-8859-15"?>\n<a>x</a>'.encode("ascii")
        self.assertEqual(file_encoding.detect(data, prefs())[1], "iso8859-15")
        self.assertEqual(file_encoding.detect(data, prefs(encodingXMLDec=False))[1], "utf-8")

    def test_modeline(self):
        data = "# -*- coding: cp1252 -*-\nx = '€'\n".encode("cp1252")
        self.assertEqual(file_encoding.detect(data, prefs())[:2], ("# -*- coding: cp1252 -*-\nx = '€'\n", "cp1252"))
        self.assertEqual(file_encoding.detect(data, prefs(encodingModeline=False))[1], "iso8859-1")

    def test_html_meta(self):
        data = b'<html><head><meta http-equiv="Content-Type" content="text/html; charset=koi8-r"></head>'
        self.assertEqual(file_encoding.detect(data, prefs(encodingHTML=True))[1], "koi8-r")

    def test_file_encoding_pref(self):
        self.assertEqual(file_encoding.detect("ä".encode("cp1252"), prefs(encoding="cp1252"))[1], "cp1252")

    def test_encode(self):
        self.assertEqual(file_encoding.encode("x", "utf-8", True), codecs.BOM_UTF8 + b"x")
        self.assertEqual(file_encoding.remove_unencodable("a€b", "iso8859-1"), "a?b")
        self.assertEqual(file_encoding.info("latin-1").short_name, "Latin-1")
        self.assertEqual(file_encoding.canonical("UTF8"), "utf-8")


class RoundTripTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def path(self, name, data):
        path = os.path.join(self.tmp.name, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_eol_read_and_write(self):
        path = self.path("a.txt", "ä\r\n".encode("latin-1"))
        text, encoding, bom = eol.read_document(path, prefs())
        eol.write_text(path, text + "ü", encoding, bom)
        with open(path, "rb") as f:
            self.assertEqual(f.read(), "ä\r\nü".encode("latin-1"))
        with self.assertRaises(UnicodeEncodeError):
            eol.write_text(path, "€", "iso8859-1")

    def test_replace_in_files_keeps_the_encoding(self):
        path = self.path("b.txt", "Grüße\n".encode("latin-1"))
        planned = find_in_files.plan_replacements([path], "Grüße", "Größe", case_sensitive=True)
        undo = find_in_files.apply_selected_replacements(planned)
        with open(path, "rb") as f:
            self.assertEqual(f.read(), "Größe\n".encode("latin-1"))
        find_in_files.undo_replacements(undo)
        with open(path, "rb") as f:
            self.assertEqual(f.read(), "Grüße\n".encode("latin-1"))


class WindowTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.window = main_window.MainWindow()

    def tearDown(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def open(self, data, name="a.txt"):
        path = os.path.join(self.tmp.name, name)
        with open(path, "wb") as f:
            f.write(data)
        self.window.open_file(path)
        return path, self.window._editor()

    def read(self, path):
        with open(path, "rb") as f:
            return f.read()

    def test_open_and_save_keep_the_encoding(self):
        path, editor = self.open(codecs.BOM_UTF8 + "ä\n".encode())
        self.assertEqual((editor.current_text(), editor.encoding, editor.use_bom), ("ä\n", "utf-8", True))
        self.assertEqual(self.window.status_bar._encoding_button.text(), "UTF-8")
        editor.appendText(len("ö".encode()), "ö")
        self.window._save_editor(editor)
        self.assertEqual(self.read(path), codecs.BOM_UTF8 + "ä\nö".encode())

    def test_latin1_file(self):
        path, editor = self.open("ä\n".encode("latin-1"))
        self.assertEqual(editor.encoding, "iso8859-1")
        self.assertEqual(self.window.status_bar._encoding_button.text(), "Latin-1")
        editor.appendText(1, "x")
        self.window._save_editor(editor)
        self.assertEqual(self.read(path), "ä\nx".encode("latin-1"))

    def test_unencodable_save(self):
        path, editor = self.open("ä\n".encode("latin-1"))
        editor.appendText(len("€".encode()), "€")
        with mock.patch.object(main_window, "custom_buttons", return_value="Cancel"):
            self.assertFalse(self.window._save_editor(editor))
        self.assertEqual(self.read(path), "ä\n".encode("latin-1"))
        with mock.patch.object(main_window, "custom_buttons", return_value="Force"), \
                mock.patch.object(main_window, "yes_no", return_value="Yes"):
            self.window._save_editor(editor)
        self.assertEqual(self.read(path), "ä\n?".encode("latin-1"))
        self.assertEqual(editor.current_text(), "ä\n?")

    def test_change_encoding(self):
        path, editor = self.open("ä\n".encode())
        self.window.change_encoding("iso8859-1")
        self.assertEqual(editor.encoding, "iso8859-1")
        self.assertEqual(editor.prefs.get("encoding"), "iso8859-1")
        self.assertTrue(editor.modify() or editor._forced_dirty)
        self.assertEqual(self.window.status_bar._encoding_button.text(), "Latin-1")
        self.window._save_editor(editor)
        self.assertEqual(self.read(path), "ä\n".encode("latin-1"))

    def test_change_encoding_unrepresentable(self):
        _path, editor = self.open("€\n".encode())
        with mock.patch.object(main_window, "custom_buttons", return_value="Cancel"):
            self.window.change_encoding("iso8859-1")
        self.assertEqual(editor.encoding, "utf-8")
        with mock.patch.object(main_window, "custom_buttons", return_value="Force"):
            self.window.change_encoding("iso8859-1")
        self.assertEqual((editor.encoding, editor.current_text()), ("iso8859-1", "?\n"))


if __name__ == "__main__":
    unittest.main()

import doctest
import os
import tempfile
import unittest

from qtedit import eol


def load_tests(loader, tests, ignore):
    tests.addTests(doctest.DocTestSuite(eol))
    return tests


class EolTestCase(unittest.TestCase):
    def test_detection_like_komodo(self):
        self.assertEqual(eol.detect_eol_format("a\r\nb\r\n"), (eol.EOL_CRLF, eol.EOL_CRLF))
        self.assertEqual(eol.detect_eol_format("a\rb\r"), (eol.EOL_CR, eol.EOL_CR))
        self.assertEqual(eol.detect_eol_format("a\nb\r\n"), (eol.EOL_MIXED, eol.EOL_CRLF))

    def test_new_line_endings_fall_back_to_pref(self):
        # koDocument._loadFromFile, test_koDocument.test_eol
        self.assertEqual(eol.new_line_endings("a\r\nb\r\n", "LF"), eol.EOL_CRLF)
        self.assertEqual(eol.new_line_endings("a\nb\r\n", "LF"), eol.EOL_LF)
        # No line endings: the platform's, an empty file the given pref.
        self.assertEqual(eol.new_line_endings("abc", "CR"), eol.EOL_PLATFORM)
        self.assertEqual(eol.new_line_endings("", "CRLF"), eol.EOL_PLATFORM)
        self.assertEqual(eol.new_line_endings("", "CRLF", "CR"), eol.EOL_CR)

    def test_assign_empty_files_specified_eol(self):
        from qtedit.prefs import PrefSet
        global_prefs = PrefSet()
        global_prefs.set("endOfLine", "CR")
        global_prefs.set("assignEmptyFilesSpecifiedEOL", True)
        doc_prefs = PrefSet(global_prefs)
        self.assertEqual(eol.file_line_endings("", doc_prefs), eol.EOL_CR)
        self.assertEqual(eol.file_line_endings("x", doc_prefs), eol.EOL_PLATFORM)
        global_prefs.set("assignEmptyFilesSpecifiedEOL", False)
        self.assertEqual(eol.file_line_endings("", doc_prefs), eol.EOL_PLATFORM)
        doc_prefs.set("endOfLine", "CRLF")  # the file's own pref wins
        self.assertEqual(eol.file_line_endings("", doc_prefs), eol.EOL_CRLF)

    def test_round_trip_keeps_line_endings(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.bat")
            with open(path, "wb") as f:
                f.write(b"a\r\nb\nc\r")
            text = eol.read_text(path)
            self.assertEqual(text, "a\r\nb\nc\r")
            eol.write_text(path, text)
            with open(path, "rb") as f:
                self.assertEqual(f.read(), b"a\r\nb\nc\r")

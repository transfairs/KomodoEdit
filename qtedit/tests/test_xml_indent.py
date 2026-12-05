import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qtedit import prefs, xml_indent  # noqa: E402
from tests.test_indentation import EditorKeysTestCase  # noqa: E402


class XMLIndentTestCase(EditorKeysTestCase):
    """Return and ">" in markup; the expected results come from Komodo
    12.10 (cmd_newline and keyPressed run on the same text)."""

    def test_end_tags(self):
        self.assertEqual(self.type("HTML", "<html|", ">"), "<html>|</html>")
        self.assertEqual(self.type("HTML", '<div class="a"|', ">"), '<div class="a">|</div>')
        self.assertEqual(self.type("HTML", "<br|", ">"), "<br>|")
        self.assertEqual(self.type("HTML", "<br /|", ">"), "<br />|")
        self.assertEqual(self.type("HTML5", "<source|", ">"), "<source>|")
        self.assertEqual(self.type("XML", "<a|", ">"), "<a>|</a>")
        self.assertEqual(self.type("XML", "<a x='1'/|", ">"), "<a x='1'/>|")
        self.assertEqual(self.type("PHP", "<div|", ">"), "<div>|</div>")
        self.assertEqual(self.type("Django", "<div|", ">"), "<div>|</div>")

    def test_end_tag_pref(self):
        prefs.get_global_prefs().set("codeintelAutoInsertEndTag", False)
        self.assertEqual(self.type("HTML", "<html|", ">"), "<html>|")

    def test_end_tag_lines_up(self):
        self.assertEqual(self.type("XML", "<a>\n    <b>\n        </b|", ">"), "<a>\n    <b>\n    </b>|")
        self.assertEqual(self.type("XML", "<a>\n  <b>\n</b|", ">"), "<a>\n  <b>\n  </b>|")

    def test_newline(self):
        cases = [
            ("HTML", "<div>|</div>", "<div>\n    |\n</div>"),
            ("HTML", "<ul>\n    <li>x</li>|", "<ul>\n    <li>x</li>\n    |"),
            ("HTML", '<div class="a"|', '<div class="a"\n     |'),
            ("HTML", "<div|", "<div\n    |"),
            ("HTML", "<p>\n    text|", "<p>\n    text\n    |"),
            ("HTML", "<p>\n  <br>|", "<p>\n  <br>\n  |"),
            ("HTML", "<!-- x -->|", "<!-- x -->\n|"),
            ("HTML", "<p>text <b>bold</b>|", "<p>text <b>bold</b>\n|"),
            ("PHP", "<div>|", "<div>\n    |"),
            ("PHP", "<?php\nif ($x) {|", "<?php\nif ($x) {\n    |"),
            ("XML", "<a>\n    <b/>|", "<a>\n    <b/>\n    |"),
            ("XML", "<a>\n    <b>|</b>", "<a>\n    <b>\n        |\n    </b>"),
            ("XML", "<a>\n<b>\n</b>|", "<a>\n<b>\n</b>\n|"),
            ("XML", '<a\n   x="1">|', '<a\n   x="1">\n    |'),
            ("XML", '<?xml version="1.0"?>|', '<?xml version="1.0"?>\n|'),
        ]
        for language, text, expected in cases:
            self.assertEqual(self.type(language, text, "\n"), expected, (language, text))

    def test_end_tag_for_start_tag(self):
        self.assertEqual(xml_indent.end_tag_for_start_tag("<svg x='1'>", "XML", False), "</svg>")
        self.assertEqual(xml_indent.end_tag_for_start_tag("<IMG src=x>", "HTML", True), "")
        self.assertEqual(xml_indent.end_tag_for_start_tag("<wbr>", "HTML5", True), "")
        self.assertEqual(xml_indent.end_tag_for_start_tag("<wbr>", "Django", True), "</wbr>")


if __name__ == "__main__":
    unittest.main()

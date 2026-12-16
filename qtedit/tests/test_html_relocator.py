import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qtedit import html_relocator  # noqa: E402
from tests.test_indentation import EditorKeysTestCase  # noqa: E402


class HTMLRelocatorTestCase(EditorKeysTestCase):
    """editor.js do_cmd_htmlTagRelocator, Ctrl+Shift+Z."""

    def setUp(self):
        super().setUp()
        self.messages = []

    def load(self, text, language="HTML"):
        self.editor.set_komodo_language(language)
        self.editor.setText(text.replace("|", "", 1))
        self.editor.colourise(0, -1)
        self.editor.gotoPos(text.index("|"))

    def run_it(self):
        return html_relocator.relocate(self.editor, self.messages.append)

    def state(self):
        ed = self.editor
        text = ed.current_text()
        start, end = ed.selectionStart(), ed.selectionEnd()
        return text[:start] + "[" + text[start:end] + "]" + text[end:]

    def test_select_and_move_to_caret(self):
        self.load("<p>one <b|>two</b> three</p>")
        self.assertTrue(self.run_it())
        self.assertEqual(self.state(), "<p>one [<b>]two</b> three</p>")
        self.editor.gotoPos(self.editor.current_text().index("three"))
        self.assertTrue(self.run_it())
        self.assertEqual(self.state(), "<p>one two</b> [<b>]three</p>")

    def test_skip_right(self):
        self.load("<p>one <|b>two three</b></p>")
        self.run_it()
        self.run_it()  # selection unchanged: past the next word
        self.assertEqual(self.state(), "<p>one two[<b>] three</b></p>")
        self.run_it()
        self.assertEqual(self.state(), "<p>one two three[<b>]</b></p>")
        self.run_it()  # past the next tag
        self.assertEqual(self.state(), "<p>one two three</b>[<b>]</p>")
        self.editor.undo()
        self.assertEqual(self.editor.current_text(), "<p>one two three[<b>]</b></p>".replace("[", "").replace("]", ""))

    def test_empty_tag(self):
        self.load("<p>a <br|/> b</p>")
        self.assertTrue(self.run_it())
        self.assertEqual(self.state(), "<p>a [<br/>] b</p>")

    def test_not_in_tag(self):
        self.load("<p>te|xt</p>")
        self.assertFalse(self.run_it())
        self.assertEqual(self.messages, [html_relocator.NOT_IN_TAG])

    def test_lost_context(self):
        self.load("<p>one <b|>two</b></p>")
        self.run_it()
        self.editor.setText("<p>something else</p>")
        self.editor.colourise(0, -1)
        self.assertFalse(self.run_it())
        self.assertEqual(self.messages, [html_relocator.LOST_CONTEXT])
        self.assertIsNone(self.editor._html_tag_relocator)

    def test_times_out(self):
        self.load("<p>one <b|>two</b> three</p>")
        self.run_it()
        later = html_relocator.time.monotonic() + 11
        with mock.patch.object(html_relocator.time, "monotonic", return_value=later):
            self.editor.gotoPos(1)
            self.run_it()  # selects the tag at the caret again
        self.assertEqual(self.messages, [html_relocator.TIMED_OUT])
        self.assertEqual(self.state(), "[<p>]one <b>two</b> three</p>")

    def test_new_selection_restarts(self):
        self.load("<p>one <b|>two</b></p>")
        self.run_it()
        self.editor.gotoPos(15)  # inside </b>
        self.run_it()
        self.assertEqual(self.messages, [html_relocator.RUN_IN_TAG])
        self.assertEqual(self.state(), "<p>one <b>two[</b>]</p>")


if __name__ == "__main__":
    unittest.main()

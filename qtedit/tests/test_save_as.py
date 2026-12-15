import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import main_window  # noqa: E402

_app = QApplication.instance() or QApplication([])


class EnsureExtensionTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.window = main_window.MainWindow()
        self.prompts = []
        self.answer = "Yes"

        def ask(prefs, prompt, response="Yes", **kwargs):
            self.prompts.append((prompt, kwargs.get("do_not_ask_pref")))
            return self.answer
        patcher = mock.patch.object(main_window, "yes_no_cancel", ask)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def ensure(self, name, default_name="Text-1.txt", language="Text"):
        return self.window._ensure_filename_has_ext(os.path.join(self.tmp.name, name), default_name, language)

    def test_adds_the_proposed_names_extension(self):
        self.assertEqual(self.ensure("notes"), os.path.join(self.tmp.name, "notes.txt"))
        self.assertEqual(self.prompts, [("The filename 'notes' does not have an extension. "
                                         "Would you like Komodo to add the extension '.txt'?",
                                         "ensure_filename_has_ext")])

    def test_else_the_languages_extension(self):
        self.assertEqual(self.ensure("script", "", "Python3"), os.path.join(self.tmp.name, "script.py"))

    def test_no_cancel_and_no_question(self):
        self.answer = "No"
        self.assertEqual(self.ensure("notes"), os.path.join(self.tmp.name, "notes"))
        self.answer = "Cancel"
        self.assertIsNone(self.ensure("notes"))
        self.prompts.clear()
        self.assertEqual(self.ensure("a.md"), os.path.join(self.tmp.name, "a.md"))
        open(os.path.join(self.tmp.name, "existing"), "w").close()
        self.assertEqual(self.ensure("existing"), os.path.join(self.tmp.name, "existing"))
        self.assertEqual(self.prompts, [])


class OfferToSaveTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.window = main_window.MainWindow()
        self.path = os.path.join(self.tmp.name, "page.html")
        with open(self.path, "w") as f:
            f.write("<p>")
        self.window.open_file(self.path)
        self.editor = self.window._editor()
        self.editor.insertText(0, "x")
        self.prefs = main_window.get_global_prefs()
        self.saved = {k: self.prefs.get(k) for k in ("donotask_save_buffer_before_preview",
                                                     "donotask_action_save_buffer_before_preview")}

    def tearDown(self):
        for name, value in self.saved.items():
            self.prefs.set(name, value)
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def offer(self):
        return self.window._offer_to_save([self.editor], "Save file before previewing?",
                                          "save_buffer_before_preview")

    def test_stored_answer_skips_the_list(self):
        self.prefs.set("donotask_save_buffer_before_preview", True)
        self.prefs.set("donotask_action_save_buffer_before_preview", "None")
        self.assertTrue(self.offer())
        self.assertTrue(self.editor.modify())
        self.prefs.set("donotask_action_save_buffer_before_preview", "All")
        self.assertTrue(self.offer())
        self.assertFalse(self.editor.modify())
        with open(self.path) as f:
            self.assertEqual(f.read(), "x<p>")

    def test_list_with_prompt(self):
        with mock.patch.object(main_window, "select_from_list", return_value=None) as select:
            self.assertFalse(self.offer())
        args, kwargs = select.call_args
        self.assertEqual(args[1:5], ("Save Modified Files?", "Save file before previewing?", [self.path],
                                     "save_buffer_before_preview"))
        self.assertEqual(kwargs["buttons"], ["Save", "Do Not Save", "Cancel"])

    def test_revert_with_a_stored_answer(self):
        self.prefs.set("donotask_revert_buffer", True)
        self.prefs.set("donotask_action_revert_buffer", "Yes")
        try:
            self.window._revert()
        finally:
            self.prefs.set("donotask_revert_buffer", False)
            self.prefs.set("donotask_action_revert_buffer", "")
        self.assertEqual(self.editor.current_text(), "<p>")


if __name__ == "__main__":
    unittest.main()

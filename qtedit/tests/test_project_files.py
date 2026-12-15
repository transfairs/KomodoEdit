import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import main_window  # noqa: E402
from qtedit.projects import model as project_model  # noqa: E402

_app = QApplication.instance() or QApplication([])


class ProjectFilesTestCase(unittest.TestCase):
    """projectManager.p.js: open_recent_files_on_project_open and
    close_all_files_on_project_close."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project_path = os.path.join(self.tmp.name, "p.komodoproject")
        project_model.create_project(self.project_path, "p")
        self.file = os.path.join(self.tmp.name, "a.txt")
        with open(self.file, "w") as f:
            f.write("a")
        self.window = main_window.MainWindow()
        self.questions = []
        self.answers = []

        def ask(prefs, prompt, response="Yes", **kwargs):
            self.questions.append((prompt, response, kwargs.get("do_not_ask_pref")))
            return self.answers.pop(0)
        patcher = mock.patch.object(main_window, "yes_no_cancel", ask)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def open_files(self):
        return [self.window.tabs.widget(i).filepath for i in range(self.window.tabs.count())
                if getattr(self.window.tabs.widget(i), "filepath", None)]

    def test_close_and_reopen_the_projects_files(self):
        self.assertTrue(self.window.open_project_path(self.project_path))
        self.assertEqual(self.questions, [])  # no files recorded yet
        self.window.open_file(self.file)
        self.answers = ["Cancel"]
        self.assertFalse(self.window.close_project())
        self.assertIsNotNone(self.window._project)
        self.answers = ["Yes"]
        self.assertTrue(self.window.close_project())
        self.assertEqual(self.questions[-1], ("Would you like Komodo to close the opened files from the current "
                                              "project (p)?", "No", "close_all_files_on_project_close"))
        self.assertEqual(self.open_files(), [])
        self.answers = ["Yes"]
        self.window.open_project_path(self.project_path)
        self.assertEqual(self.questions[-1][2], "open_recent_files_on_project_open")
        self.assertEqual(self.open_files(), [self.file])

    def test_no_and_cancel_on_open(self):
        self.window.open_project_path(self.project_path)
        self.window.open_file(self.file)
        self.answers = ["No"]
        self.window.close_project()
        self.assertEqual(self.open_files(), [self.file])  # kept open
        self.window._close_tab(self.window.tabs.currentIndex())
        self.answers = ["Cancel"]
        self.assertFalse(self.window.open_project_path(self.project_path))
        self.assertIsNone(self.window._project)
        self.answers = ["No"]
        self.assertTrue(self.window.open_project_path(self.project_path))
        self.assertEqual(self.open_files(), [])
        # A restored workspace brings its own files: no question.
        self.window.close_project()
        count = len(self.questions)
        self.window.open_project_path(self.project_path, skip_recent_open=True)
        self.assertEqual(len(self.questions), count)


class ReopenFailuresTestCase(unittest.TestCase):
    def test_missing_files_are_listed(self):
        window = main_window.MainWindow()
        alerts = []
        try:
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
                    main_window, "alert", lambda *args, **kwargs: alerts.append((args, kwargs))):
                path = os.path.join(tmp, "a.txt")
                with open(path, "w") as f:
                    f.write("a")
                gone = os.path.join(tmp, "gone.txt")
                window._restore_open_files({"files": [{"path": path}, {"path": gone}]})
                window.isVisible = lambda: True  # shown, without disk checks
                _app.processEvents()
        finally:
            window.close_without_asking()
            window.deleteLater()
            _app.processEvents()
        (args, kwargs), = alerts
        self.assertEqual(args[1:], ("Komodo was unable to re-open the following files:",
                                    f"'{gone}' : it does not exist.", "Komodo startup: Open file error"))
        self.assertEqual(kwargs["do_not_ask_pref"], "startup_reopen_file_error_dialog")


if __name__ == "__main__":
    unittest.main()

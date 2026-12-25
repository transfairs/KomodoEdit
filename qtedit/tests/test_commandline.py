import os
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QProcess, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import commandline, main_window  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402

_app = QApplication.instance() or QApplication([])


class ParseTestCase(unittest.TestCase):
    """KoStart_HandleArgV."""

    def test_files_and_options(self):
        o = commandline.parse(["-n", "a.py", "--line=4", "b.py"])
        self.assertTrue(o.new_window)
        self.assertEqual(o.line, "4")
        self.assertEqual(o.files, ["a.py", "b.py"])

    def test_exit_texts(self):
        self.assertIn("Usage:", commandline.parse(["-h"]).exit_text)
        self.assertEqual(commandline.parse(["--version", "x"]).exit_text, f"qtedit {commandline.VERSION}\n")
        self.assertIn("<komodo-version>", commandline.parse(["-X"]).exit_text)

    def test_refused(self):
        for argv in (["-l", "1", "-s", "1-2"], ["-s", "1-2", "-l", "1"], ["-P", "x"], ["--bogus"], ["-l"]):
            with self.assertRaises(commandline.UsageError, msg=argv):
                commandline.parse(argv)


class CommandmentsTestCase(unittest.TestCase):
    """KoStart_IssueCommandments and _handleCommandment."""

    def test_lines(self):
        cwd = os.path.abspath("work")
        a = os.path.join(cwd, "a.py")

        def lines(argv):
            return commandline.commandments(commandline.parse(argv), cwd)
        self.assertEqual(lines(["a.py"]), [f"open\t{a}"])
        self.assertEqual(lines(["-n"]), ["new_window"])
        self.assertEqual(lines(["-l", "4", "a.py"]), [f"open\t--selection=4,1\t{a}"])
        self.assertEqual(lines(["-l", "4,2", "-P", "a.py"]), [f"open\t--selection=4,p2\t{a}"])
        self.assertEqual(lines(["-s", "1,5-2,15", "-P", "a.py"]), [f"open\t--selection=1,p5-2,p15\t{a}"])
        self.assertEqual(lines(["-s", "15-22", "http://x/y"]), ["open\t--selection=15-22\thttp://x/y"])

    def test_parse_commandment(self):
        self.assertEqual(commandline.parse_commandment("open\t--selection=1,p5-2,15\t/a b\n"),
                         ("open", "/a b", "1,p5-2,15"))
        self.assertEqual(commandline.parse_commandment("open\t--selection=1-x\t/a"), ("open", "/a", None))
        self.assertEqual(commandline.parse_commandment("new_window"), ("new_window", None, None))

    def test_split_line_number(self):
        self.assertEqual(commandline.split_line_number("x.pl#42"), ("x.pl", 42))
        self.assertEqual(commandline.split_line_number("x.pl:7"), ("x.pl", 7))
        self.assertEqual(commandline.split_line_number("x.pl%2312"), ("x.pl", 12))
        self.assertEqual(commandline.split_line_number("x.pl"), ("x.pl", None))
        self.assertEqual(commandline.split_line_number(r"C:\x.pl"), (r"C:\x.pl", None))


class SelectionTestCase(unittest.TestCase):
    """handle_open_file's anchor and current position."""

    def setUp(self):
        self.editor = CodeEditor()
        self.editor.setText("one\n\ttwo three\nfour\n")
        self.editor.setTabWidth(8)

    def tearDown(self):
        self.editor.deleteLater()

    def sel(self, selection):
        commandline.apply_selection(self.editor, selection)
        return self.editor.anchor(), self.editor.currentPos()

    def test_character_range(self):
        self.assertEqual(self.sel("1-3"), (1, 3))

    def test_line_and_columns(self):
        # column 9 is after the tab (tabs expanded), position 2 is "t"
        self.assertEqual(self.sel("2,9-2,12"), (5, 8))
        self.assertEqual(self.sel("2,p2-2,p5"), (5, 8))

    def test_one_position(self):
        self.assertEqual(self.sel("3,1"), (15, 15))


class ServerTestCase(unittest.TestCase):
    """The commandments pipe between two qtedits."""

    def test_round_trip(self):
        """A second qtedit (its own process) hands over its lines and
        learns that they arrived."""
        name = f"qtedit-test-{os.getpid()}"
        server = commandline.CommandmentServer(name)
        self.addCleanup(server.close)
        self.assertTrue(server.is_listening())
        got = []
        server.received.connect(got.append)
        client = QProcess()
        client.setProgram(sys.executable)
        client.setArguments(["-c", (
            "import sys; from PySide6.QtCore import QCoreApplication; app = QCoreApplication([]); "
            "from qtedit import commandline; "
            f"print(commandline.send_to_running({name!r}, ['new_window', 'open\\t/a']))")])
        loop = QEventLoop()
        client.finished.connect(loop.quit)
        QTimer.singleShot(30000, loop.quit)
        client.start()
        loop.exec()
        self.assertEqual(bytes(client.readAllStandardOutput()).decode().strip(), "True")
        self.assertEqual(got, [["new_window", "open\t/a"]])

    def test_nobody_running(self):
        self.assertFalse(commandline.send_to_running(f"qtedit-none-{os.getpid()}", ["open\t/a"], 200))

    def test_server_name_per_profile(self):
        self.assertEqual(commandline.server_name("/p/a"), commandline.server_name("/p/a"))
        self.assertNotEqual(commandline.server_name("/p/a"), commandline.server_name("/p/b"))


@unittest.skipUnless(sys.platform.startswith("linux"), "the .desktop file is for Linux")
class DesktopFileTestCase(unittest.TestCase):
    """__main__._ensure_desktop_file: written when missing or broken, a
    working entry (a wrapper script too) left alone."""

    def test_written_kept_and_repaired(self):
        from qtedit import __main__ as qtedit_main
        with tempfile.TemporaryDirectory() as data, mock.patch.dict(os.environ, {"XDG_DATA_HOME": data}):
            path = os.path.join(data, "applications", f"{qtedit_main.DESKTOP_FILE_ID}.desktop")
            qtedit_main._ensure_desktop_file()
            with open(path) as f:
                self.assertIn(f"Exec={sys.executable} -m qtedit %f", f.read())
            wrapper = os.path.join(data, "run.sh")
            with open(wrapper, "w") as f:
                f.write("#!/bin/sh\n")
            os.chmod(wrapper, 0o755)
            with open(path, "w") as f:
                f.write(f"[Desktop Entry]\nExec={wrapper} %f\n")
            qtedit_main._ensure_desktop_file()
            with open(path) as f:
                self.assertIn(f"Exec={wrapper} %f", f.read())
            os.remove(wrapper)
            qtedit_main._ensure_desktop_file()
            with open(path) as f:
                self.assertIn(f"Exec={sys.executable} -m qtedit %f", f.read())


class OpenTestCase(unittest.TestCase):
    """ko.open.URIAtLine and the commandments in a window."""

    def setUp(self):
        self.window = main_window.MainWindow()
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "f.txt")
        with open(self.path, "w") as f:
            f.write("".join(f"line {n}\n" for n in range(1, 50)))

    def tearDown(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def line(self, editor):
        return editor.lineFromPosition(editor.currentPos()) + 1

    def test_anchor_line(self):
        editor = self.window.open_uri_at_line(self.path + "#30")
        self.assertEqual(os.path.normcase(editor.filepath), os.path.normcase(self.path))
        self.assertEqual(self.line(editor), 30)

    def test_commandment_with_selection(self):
        self.window.handle_commandment(f"open\t--selection=12,1\t{self.path}")
        self.assertEqual(self.line(self.window._editor()), 12)

    def test_directory_becomes_the_place(self):
        with mock.patch.object(self.window._places, "set_place") as set_place:
            self.assertIsNone(self.window.open_uri_at_line(self.tmp.name))
        set_place.assert_called_once_with(self.tmp.name)

    def test_project_opens_as_project(self):
        with mock.patch.object(self.window, "open_project_path") as open_project:
            self.window.open_uri_at_line(os.path.join(self.tmp.name, "p.komodoproject"))
        open_project.assert_called_once()

    @unittest.skipUnless(sys.platform.startswith("win"), "Windows shells leave wildcards to the program")
    def test_wildcards(self):
        open(os.path.join(self.tmp.name, "g.txt"), "w").close()
        self.window.handle_commandment(f"open\t{os.path.join(self.tmp.name, '*.txt')}")
        names = sorted(os.path.basename(self.window.tabs.widget(i).filepath) for i in range(self.window.tabs.count())
                       if self.window.tabs.widget(i).filepath)
        self.assertEqual(names, ["f.txt", "g.txt"])


if __name__ == "__main__":
    unittest.main()

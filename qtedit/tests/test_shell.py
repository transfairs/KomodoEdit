import os
import sys
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QProcess  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import run, shell, userdata  # noqa: E402

_app = QApplication.instance() or QApplication([])


class FakeProcess:
    """What shell.setup sets on a QProcess (setNativeArguments exists
    only in Windows builds of Qt)."""

    def __init__(self):
        self.program, self.arguments, self.native = None, None, None

    def setProgram(self, program):
        self.program = program

    def setArguments(self, arguments):
        self.arguments = arguments

    def setNativeArguments(self, native):
        self.native = native


class SetupTestCase(unittest.TestCase):

    def test_posix(self):
        proc = FakeProcess()
        with mock.patch.object(shell, "WINDOWS", False):
            shell.setup(proc, "ls | wc -l")
            self.assertEqual((proc.program, proc.arguments), ("/bin/sh", ["-c", "ls | wc -l"]))
            shell.setup(proc, "echo $0", "/bin/zsh")
            self.assertEqual(proc.program, "/bin/zsh")

    def test_windows(self):
        proc = FakeProcess()
        with mock.patch.object(shell, "WINDOWS", True), mock.patch.dict(os.environ, {"ComSpec": r"C:\cmd.exe"}):
            shell.setup(proc, 'dir "C:\\a b" & echo x', "/bin/zsh")
        self.assertEqual(proc.program, r"C:\cmd.exe")
        self.assertEqual(proc.arguments, [])
        self.assertEqual(proc.native, '/s /c "dir "C:\\a b" & echo x"')

    @unittest.skipIf(sys.platform.startswith("win"), "POSIX shell")
    def test_runs(self):
        proc = QProcess()
        shell.setup(proc, "echo one; echo two >&2")
        proc.start()
        self.assertTrue(proc.waitForFinished(10000))
        self.assertEqual(shell.decode(proc.readAllStandardOutput()), "one\n")
        self.assertEqual(shell.decode(proc.readAllStandardError()), "two\n")

    @unittest.skipUnless(sys.platform.startswith("win"), "cmd.exe")
    def test_runs_cmd(self):
        proc = QProcess()
        shell.setup(proc, 'echo "a b" & exit /b 4')
        proc.start()
        self.assertTrue(proc.waitForFinished(10000))
        self.assertEqual(proc.exitCode(), 4)
        self.assertEqual(shell.decode(proc.readAllStandardOutput()).strip(), '"a b"')


class QuoteTestCase(unittest.TestCase):

    def test_posix(self):
        with mock.patch.object(shell, "WINDOWS", False):
            self.assertEqual(shell.quote("/tmp/a b"), "'/tmp/a b'")
            self.assertEqual(shell.split("a 'b c'"), ["a", "b c"])

    def test_windows(self):
        with mock.patch.object(shell, "WINDOWS", True):
            self.assertEqual(shell.quote(r"C:\Temp\x"), r"C:\Temp\x")
            self.assertEqual(shell.quote(r"C:\Program Files\x"), r'"C:\Program Files\x"')
            self.assertEqual(shell.quote("a&b"), '"a&b"')
            # backslashes stay path separators
            self.assertEqual(shell.split(r'"C:\Program Files\b.exe" --x'), [r'"C:\Program Files\b.exe"', "--x"])


class DecodeTestCase(unittest.TestCase):

    def test_utf8(self):
        self.assertEqual(shell.decode("Grüße".encode("utf-8")), "Grüße")

    def test_windows_oem_fallback(self):
        if not sys.platform.startswith("win"):
            self.skipTest("the oem codec is Windows only")
        with mock.patch.object(shell, "WINDOWS", True):
            self.assertEqual(shell.decode("Grüße".encode("oem")), "Grüße")


class PythonExecutableTestCase(unittest.TestCase):

    def test_pythonw_becomes_python(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            pythonw = os.path.join(d, "pythonw.exe")
            for name in ("python.exe", "pythonw.exe"):
                open(os.path.join(d, name), "w").close()
            with mock.patch.object(shell, "WINDOWS", True), mock.patch.object(shell.sys, "executable", pythonw):
                self.assertEqual(shell.python_executable(), os.path.join(d, "python.exe"))
            os.remove(os.path.join(d, "python.exe"))
            with mock.patch.object(shell, "WINDOWS", True), mock.patch.object(shell.sys, "executable", pythonw):
                self.assertEqual(shell.python_executable(), pythonw)

    def test_elsewhere_unchanged(self):
        self.assertEqual(shell.python_executable(), sys.executable)


class ConsoleScriptTestCase(unittest.TestCase):
    """runutils.createConsoleLaunchScript."""

    def _script(self, windows, command):
        with mock.patch.object(shell, "WINDOWS", windows):
            path = run.console_script(command)
        try:
            with open(path) as f:
                return path, f.read()
        finally:
            os.remove(path)

    def test_posix(self):
        path, text = self._script(False, "make all")
        self.assertTrue(path.endswith(".sh"))
        self.assertIn("make all\n", text)
        self.assertIn("read KOMODO_DUMMY", text)

    def test_windows(self):
        path, text = self._script(True, "echo 100%")
        self.assertTrue(path.endswith(".bat"))
        self.assertEqual(text.splitlines(), [
            "@echo off", "call echo 100%%", "set KOMODO_COMMAND_ERRORLEVEL=%ERRORLEVEL%", "pause",
            'del "%~f0" & exit %KOMODO_COMMAND_ERRORLEVEL%'])

    def test_console_argv(self):
        with mock.patch.object(shell, "WINDOWS", True):
            self.assertEqual(run.console_argv(r"C:\a b\x.bat"), ["start", '""', r'"C:\a b\x.bat"'])
        with mock.patch.object(shell, "WINDOWS", False), mock.patch.object(run.sys, "platform", "linux"):
            self.assertEqual(run.console_argv("/tmp/x.sh"), ["xterm", "-e", "/bin/sh", "/tmp/x.sh"])

    @unittest.skipIf(sys.platform.startswith("win"), "runs the wrapper with /bin/sh")
    def test_macos_terminal(self):
        """Terminal.app gets the run's directory and environment through
        a wrapper, which removes itself."""
        import re
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            cwd = os.path.join(tmp, "it's here")
            os.mkdir(cwd)
            out = os.path.join(tmp, "out.txt")
            script = os.path.join(tmp, "run me.sh")
            with open(script, "w") as f:
                f.write(f'pwd > "{out}"; printf "%s\\n" "$FOO" >> "{out}"\n')
            with mock.patch.object(shell, "WINDOWS", False), mock.patch.object(run.sys, "platform", "darwin"):
                argv = run.console_argv(script, cwd, ["FOO=a \"b\" $c", "PATH=" + os.environ["PATH"], "1BAD=x"])
            self.assertEqual(argv[:5], ["osascript", "-e", 'tell application "Terminal"', "-e", "activate"])
            self.assertEqual(argv[-2:], ["-e", "end tell"])
            m = re.fullmatch(r'do script "/bin/sh (\S+); exit"', argv[6])
            self.assertIsNotNone(m, argv[6])
            wrapper = m.group(1)
            subprocess.run(["/bin/sh", wrapper], check=True, timeout=30)
            self.assertFalse(os.path.exists(wrapper))
            with open(out) as f:
                self.assertEqual(f.read().splitlines(), [os.path.realpath(cwd), 'a "b" $c'])


class UserDataTestCase(unittest.TestCase):

    def test_override(self):
        from PySide6.QtCore import QStandardPaths
        kinds = QStandardPaths.StandardLocation
        with mock.patch.dict(os.environ, {userdata.ENV: os.path.join("x", "profile")}):
            self.assertEqual(userdata.location(kinds.AppConfigLocation), os.path.join("x", "profile"))
            self.assertEqual(userdata.location(kinds.AppDataLocation), os.path.join("x", "profile"))
            self.assertEqual(userdata.location(kinds.CacheLocation), os.path.join("x", "profile", "cache"))
        env = {k: v for k, v in os.environ.items() if k != userdata.ENV}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(userdata.location(kinds.AppConfigLocation),
                             QStandardPaths.writableLocation(kinds.AppConfigLocation))


if __name__ == "__main__":
    unittest.main()

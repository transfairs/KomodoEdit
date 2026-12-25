import io
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import build_windows  # noqa: E402


class LauncherTestCase(unittest.TestCase):
    """distlib's layout: launcher, "#!" line, zip with __main__.py."""

    def test_layout(self):
        exe = build_windows.launcher_exe(b"MZlauncher", r"<launcher_dir>\python\pythonw.exe",
                                         build_windows.LAUNCHER_MAIN)
        self.assertTrue(exe.startswith(b"MZlauncher#!<launcher_dir>\\python\\pythonw.exe\r\n"))
        with zipfile.ZipFile(io.BytesIO(exe)) as zf:
            self.assertEqual(zf.read("__main__.py").decode("utf-8"), build_windows.LAUNCHER_MAIN)

    def test_launcher_main_sets_komodo_root(self):
        compile(build_windows.LAUNCHER_MAIN, "__main__.py", "exec")
        self.assertIn("QTEDIT_KOMODO_ROOT", build_windows.LAUNCHER_MAIN)


class CopyInterpreterTestCase(unittest.TestCase):

    def test_skips_build_and_test_parts(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefix = os.path.join(tmp, "py")
            for rel in ("python.exe", "DLLs/_ssl.pyd", "Lib/os.py", "Lib/json/__init__.py",
                        "Lib/site-packages/pytest/__init__.py", "Lib/test/x.py", "Lib/tkinter/x.py",
                        "Lib/__pycache__/os.cpython-314.pyc", "include/Python.h", "libs/python3.lib",
                        "Scripts/pip.exe"):
                path = os.path.join(prefix, *rel.split("/"))
                os.makedirs(os.path.dirname(path), exist_ok=True)
                open(path, "w").close()
            dest = os.path.join(tmp, "out")
            build_windows.copy_interpreter(dest, prefix)
            found = sorted(os.path.relpath(os.path.join(d, n), dest).replace(os.sep, "/")
                           for d, dirs, names in os.walk(dest) for n in names + dirs)
            self.assertEqual(found, ["DLLs", "DLLs/_ssl.pyd", "Lib", "Lib/json", "Lib/json/__init__.py",
                                     "Lib/os.py", "Lib/site-packages", "python.exe"])


if __name__ == "__main__":
    unittest.main()

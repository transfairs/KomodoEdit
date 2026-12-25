"""Tearing qtedit down without the event loop (a script, Python's own
interpreter shutdown) must not run Python code on deleted Qt objects:
trackchanges' timer, the codeintel client's process signal."""

import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

SCRIPT = textwrap.dedent("""
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    from qtedit.main_window import MainWindow
    w = MainWindow(restore=False)
    w.show()
    e = w.new_file("Python")
    e.setText("import os\\nx = 1\\n")
    app.processEvents()
    if CLOSE:
        w.close_without_asking()
""")


class ShutdownTestCase(unittest.TestCase):

    def run_script(self, close):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen",
                       XDG_CONFIG_HOME=os.path.join(tmp, "c"),
                       XDG_DATA_HOME=os.path.join(tmp, "d"),
                       XDG_CACHE_HOME=os.path.join(tmp, "k"),
                       XDG_STATE_HOME=os.path.join(tmp, "s"))
            if "QTEDIT_USERDATADIR" in env:
                env["QTEDIT_USERDATADIR"] = os.path.join(tmp, "u")
            root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            env["PYTHONPATH"] = root + os.pathsep + env.get("PYTHONPATH", "")
            proc = subprocess.run(
                [sys.executable, "-c", f"CLOSE = {close}\n" + SCRIPT],
                env=env, cwd=tmp, capture_output=True, text=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertNotIn("Failed to disconnect", proc.stderr)

    def test_closed_window(self):
        self.run_script(close=True)

    def test_window_left_open(self):
        self.run_script(close=False)


if __name__ == "__main__":
    unittest.main()

import os
import subprocess
import sys
import unittest

from PySide6.QtWidgets import QApplication

from qtedit import memory

app = QApplication.instance() or QApplication([])


@unittest.skipUnless(os.path.isdir("/proc") or memory.WINDOWS or memory.MACOS, "no backend for this system")
class MemoryReportTestCase(unittest.TestCase):
    def test_children_and_their_memory(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        self.assertIn(child.pid, memory.children(os.getpid()))
        self.assertGreater(memory.process_memory(os.getpid())["rss"], 0)
        text = memory.report([("a.py", 2048), ("b.py", 1024)])
        self.assertTrue(text.startswith(f"Main Process (pid {os.getpid()})"))
        self.assertIn(f"(pid {child.pid})", text)
        self.assertIn("-- resident, all processes", text)
        self.assertIn("2.00 KB (66.7%) -- a.py", text)
        self.assertIn("-- Python objects (by type)", text)

    def test_ps_parsing(self):
        """macOS: the process tree from ps."""
        class Out:
            stdout = "    1     0 /sbin/launchd\n  420     1 /usr/bin/python3 -u /x/oop_driver_main.py\nbogus\n"
        found = memory._ps_processes(run=lambda *a, **k: Out())
        self.assertEqual(found, {1: (0, "/sbin/launchd"), 420: (1, "/usr/bin/python3 -u /x/oop_driver_main.py")})
        self.assertEqual(memory._program(found[420][1].split()), "python3 oop_driver_main.py")

    def test_sizes(self):
        self.assertEqual(memory.format_size(512), "512 B")
        self.assertEqual(memory.format_size(1536), "1.50 KB")
        self.assertEqual(memory.format_size(3 * 1024 * 1024), "3.00 MB")

    def test_view_measures_again(self):
        documents = [[("x", 10)]]
        view = memory.MemoryView(lambda: documents[0])
        self.addCleanup(view.deleteLater)
        self.assertIn("-- x", view.text.toPlainText())
        documents[0] = [("y", 20)]
        view.minimize()
        self.assertIn("-- y", view.text.toPlainText())


if __name__ == "__main__":
    unittest.main()

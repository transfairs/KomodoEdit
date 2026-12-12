import sys
import time
import unittest

from PySide6.QtWidgets import QApplication

from qtedit import feature_control
from qtedit.prefs import PrefSet

app = QApplication.instance() or QApplication([])


def wait_for(predicate, timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    return False


class FeatureStatusTestCase(unittest.TestCase):
    def test_ready_with_the_pref_d_interpreter(self):
        prefs = PrefSet()
        prefs.set("python3DefaultInterpreter", sys.executable)
        self.assertEqual(feature_control.feature_status("Python3", prefs), ("Ready", None))

    def test_not_functional_names_the_installation(self):
        prefs = PrefSet()
        prefs.set("nodejsDefaultInterpreter", "/nonexistent/node")
        prefs.set("phpDefaultInterpreter", "/nonexistent/php")
        self.assertEqual(feature_control.feature_status("Node.js", prefs),
                         ("Not Functional", "Could not find a suitable NodeJS installation."))
        self.assertEqual(feature_control.feature_status("Php", prefs)[1],
                         "Could not find a suitable PHP installation.")


class PanelTestCase(unittest.TestCase):
    def test_rows_update_and_follow_interpreter_prefs(self):
        prefs = PrefSet()
        prefs.set("perlDefaultInterpreter", "/nonexistent/perl")
        opened = []
        panel = feature_control.FeatureControlPanel(prefs=prefs, open_prefs=opened.append)
        self.addCleanup(panel.deleteLater)
        label = panel.status_labels["Perl"]
        self.assertTrue(wait_for(lambda: label.text() == "Syntax Checking: Not Functional"))
        self.assertEqual(label.toolTip(), "Could not find a suitable Perl installation.")
        prefs.set("perlDefaultInterpreter", sys.executable)  # any executable will do
        self.assertTrue(wait_for(lambda: label.text() == "Syntax Checking: Ready"))
        self.assertEqual(label.toolTip(), "")
        self.assertEqual(sorted(panel.status_labels),
                         sorted(f[0] for f in feature_control.FEATURES))


if __name__ == "__main__":
    unittest.main()

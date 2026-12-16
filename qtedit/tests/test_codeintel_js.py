"""JavaScript and Node.js code intelligence end to end: qtedit's
CodeIntelClient against the real codeintel3 driver process, and the main
window's routing of a file's language to it."""
import os
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit.codeintel_client import CodeIntelClient  # noqa: E402
from qtedit.main_window import CODEINTEL_JS_PREFS, MainWindow  # noqa: E402
from qtedit.prefs import get_global_prefs  # noqa: E402

_app = QApplication.instance() or QApplication([])


def wait_for(results, key, timeout=60):
    deadline = time.monotonic() + timeout
    while key not in results and time.monotonic() < deadline:
        QTest.qWait(20)
    return results.get(key)


class DriverBase(unittest.TestCase):
    """One driver for the class: starting it and loading the JavaScript
    standard library takes a moment. No tests of its own, so the other
    languages' end-to-end tests can build on it."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls._old_db = os.environ.get("QTEDIT_CODEINTEL_DB_BASE_DIR")
        os.environ["QTEDIT_CODEINTEL_DB_BASE_DIR"] = os.path.join(cls.tmp.name, "db")
        cls.client = CodeIntelClient()

    @classmethod
    def tearDownClass(cls):
        cls.client._proc.kill()
        cls.client._proc.waitForFinished(5000)
        if cls._old_db is None:
            os.environ.pop("QTEDIT_CODEINTEL_DB_BASE_DIR", None)
        else:
            os.environ["QTEDIT_CODEINTEL_DB_BASE_DIR"] = cls._old_db
        cls.tmp.cleanup()

    def complete(self, name, text, language, pos=None):
        """The completions at `pos` (default: the end) of a file `name`
        with `text`."""
        path = os.path.join(self.tmp.name, name)
        with open(path, "w") as f:
            f.write(text)
        pos = len(text) if pos is None else pos
        results = {}
        self.client.scan_document(path, text, language, callback=lambda r: results.setdefault("scan", r))
        self.assertIsNotNone(wait_for(results, "scan"))
        self.client.trg_from_pos(path, pos, lambda r: results.setdefault("trg", r), implicit=False,
                                 text=text, language=language)
        trg = wait_for(results, "trg").get("trg")
        self.assertTrue(trg, results["trg"])
        self.client.eval_trigger(trg, lambda r: results.setdefault("eval", r))
        resp = wait_for(results, "eval")
        return [tuple(c) for c in resp.get("cplns") or []]


class DriverTestCase(DriverBase):
    def test_javascript_string_members(self):
        cplns = self.complete("strings.js", 'var s = "abc";\ns.', "JavaScript")
        self.assertIn(("function", "indexOf"), cplns)
        self.assertIn(("variable", "length"), cplns)

    def test_javascript_own_class(self):
        text = ("function Point(x) { this.x = x; }\n"
                "Point.prototype.norm = function() { return 1; };\n"
                "var p = new Point(1);\np.")
        cplns = self.complete("point.js", text, "JavaScript")
        self.assertIn(("function", "norm"), cplns)
        self.assertIn(("variable", "x"), cplns)

    def test_nodejs_require(self):
        cplns = self.complete("server.js", "var fs = require('fs');\nfs.", "Node.js")
        self.assertIn(("function", "readFile"), cplns)

    def test_javascript_extra_paths(self):
        lib = os.path.join(self.tmp.name, "extra")
        os.makedirs(lib, exist_ok=True)
        with open(os.path.join(lib, "helpers.js"), "w") as f:
            f.write("var MyHelpers = { greet: function(name) {} };\n")
        self.client.prefs["javascriptExtraPaths"] = lib
        self.addCleanup(self.client.prefs.pop, "javascriptExtraPaths", None)
        work = os.path.join(self.tmp.name, "work")
        os.makedirs(work, exist_ok=True)
        cplns = self.complete(os.path.join("work", "uses.js"), "MyHelpers.", "JavaScript")
        self.assertIn(("function", "greet"), cplns)


class MainWindowTestCase(unittest.TestCase):
    def setUp(self):
        self.window = MainWindow(restore=False)
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.close_without_asking)

    def test_languages(self):
        for language, served in (("JavaScript", "JavaScript"), ("Node.js", "Node.js"),
                                 ("Python3", "Python"), ("Python", "Python"),
                                 ("Perl", "Perl"), ("Ruby", "Ruby"), ("RHTML", "RHTML")):
            editor = self.window.new_file(language)
            self.assertEqual(self.window.codeintel_language(editor), served)
            self.assertIn(language, self.window.CODEINTEL_LANGUAGES)
        self.assertNotIn("Tcl", self.window.CODEINTEL_LANGUAGES)

    def test_prefs_sent(self):
        prefs = get_global_prefs()
        prefs.set("javascriptExtraPaths", "/opt/js")
        prefs.set("codeintel_max_recursive_dir_depth", "3")
        self.addCleanup(prefs.delete, "javascriptExtraPaths")
        self.addCleanup(prefs.delete, "codeintel_max_recursive_dir_depth")
        QCoreApplication.processEvents()
        sent = self.window.codeintel.prefs
        self.assertEqual(sent["javascriptExtraPaths"], "/opt/js")
        self.assertEqual(sent["codeintel_max_recursive_dir_depth"], 3)
        for name in CODEINTEL_JS_PREFS:
            self.assertIn(name, sent)

    def test_project_dir_in_env(self):
        self.assertNotIn("project_base_dir", self.window.codeintel._env())
        self.window.current_project_dir = lambda: "/some/project"
        self.window.codeintel.project_dir = self.window.current_project_dir
        self.assertEqual(self.window.codeintel._env()["project_base_dir"], "/some/project")
        self.assertIn("PATH", self.window.codeintel._env()["env"])

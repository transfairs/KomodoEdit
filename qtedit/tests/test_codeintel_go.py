"""Go code intelligence end to end: qtedit's CodeIntelClient against the
real codeintel3 driver, whose lang_go runs gocode, godef and go. Go is
not needed: small stand-in tools answer as the real ones do and log
what they were given. RealToolsTestCase runs the installed ones."""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qtedit.main_window import MainWindow  # noqa: E402

from qtedit.codeintel3 import lang_go  # noqa: E402

from test_codeintel_js import DriverBase, wait_for  # noqa: E402

GOCODE = """
import json, sys
text = sys.stdin.buffer.read()
with open(sys.argv[0] + ".log", "w") as f:
    json.dump({"argv": sys.argv[1:], "before": text[:int(sys.argv[-1])].decode()}, f)
print(json.dumps([0, [
    {"class": "func", "name": "Println", "type": "func(a ...interface{})"},
    {"class": "var", "name": "Stdout", "type": "*os.File"},
    {"class": "PANIC", "name": "PANIC", "type": "PANIC"}]]))
"""
GODEF = """
import json, sys
text = sys.stdin.buffer.read()
with open(sys.argv[0] + ".log", "w") as f:
    json.dump({"argv": sys.argv[1:]}, f)
print("/usr/lib/go/src/fmt/print.go:273:6")
print("Println func(a ...interface{}) (n int, err error)")
"""
GO = """
import sys
print("fmt\\nnet/http\\nos")
"""


class GoDriverTestCase(DriverBase):
    def setUp(self):
        self.tools = {}
        for name, body in (("gocode", GOCODE), ("godef", GODEF), ("go", GO)):
            path = os.path.join(self.tmp.name, "fake-" + name)
            with open(path, "w") as f:
                f.write("#!%s\n%s" % (sys.executable, body))
            os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
            if sys.platform.startswith("win"):  # no shebangs: a batch file runs the script
                with open(path + ".bat", "w") as f:
                    f.write('@"%s" "%s" %%*\n' % (sys.executable, path))
                path += ".bat"
            self.tools[name] = path
        self.client.prefs.update({"gocodeDefaultLocation": self.tools["gocode"],
                                  "godefDefaultLocation": self.tools["godef"],
                                  "golangDefaultLocation": self.tools["go"]})
        self.addCleanup(lambda: [self.client.prefs.pop(n, None) for n in (
            "gocodeDefaultLocation", "godefDefaultLocation", "golangDefaultLocation")])

    def log(self, tool):
        with open(self.tools[tool].removesuffix(".bat") + ".log") as f:
            return json.load(f)

    def test_member_completions_from_gocode(self):
        text = 'package main\n\nimport "fmt"\n\n// ä\nfunc main() {\n\tfmt.'
        cplns = self.complete("main.go", text, "Go")
        self.assertEqual(cplns, [("function", "Println"), ("variable", "Stdout")])
        log = self.log("gocode")
        self.assertEqual(log["argv"][:2], ["-f=json", "autocomplete"])
        # codeintel's paths are normcase()d (lower case on Windows)
        self.assertEqual(os.path.normcase(log["argv"][2]), os.path.normcase(os.path.join(self.tmp.name, "main.go")))
        # a byte offset: the "ä" counts twice
        self.assertEqual(log["before"], text)
        self.assertEqual(int(log["argv"][3]), len(text.encode("utf-8")))

    def test_import_completions_from_go_list(self):
        cplns = self.complete("imp.go", 'package main\n\nimport "', "Go")
        self.assertEqual(cplns, [("module", "fmt"), ("module", "net/http"), ("module", "os")])

    def test_definition_from_godef(self):
        text = 'package main\n\nimport "fmt"\n\nfunc main() {\n\tfmt.Println("hi")\n}\n'
        path = os.path.join(self.tmp.name, "defn.go")
        with open(path, "w") as f:
            f.write(text)
        results = {}
        pos = text.index("Println") + 2
        self.client.request("trg-from-pos", path=path, pos=pos, type="defn", text=text, language="Go",
                            env=self.client._env(), callback=lambda r: results.setdefault("trg", r))
        trg = wait_for(results, "trg").get("trg")
        self.assertTrue(trg, results["trg"])
        self.client.eval_trigger(trg, lambda r: results.setdefault("eval", r))
        defns = wait_for(results, "eval").get("defns")
        self.assertEqual(len(defns), 1)
        self.assertEqual(defns[0]["path"], "/usr/lib/go/src/fmt/print.go")
        self.assertEqual(defns[0]["line"], 273)
        self.assertEqual(defns[0]["name"], "Println")
        self.assertIn("-o=%d" % pos, self.log("godef")["argv"])

    def test_no_gocode_no_completions(self):
        self.client.prefs["gocodeDefaultLocation"] = os.path.join(self.tmp.name, "missing")
        path = os.path.join(self.tmp.name, "none.go")
        text = "package main\nfunc main() {\n\tfmt."
        with open(path, "w") as f:
            f.write(text)
        results = {}
        self.client.trg_from_pos(path, len(text), lambda r: results.setdefault("trg", r), implicit=True,
                                 text=text, language="Go")
        trg = wait_for(results, "trg").get("trg")
        self.client.eval_trigger(trg, lambda r: results.setdefault("eval", r))
        self.assertFalse(wait_for(results, "eval").get("cplns"))


class FindToolTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def tool(self, directory, name):
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, name + (".exe" if sys.platform.startswith("win") else ""))
        with open(path, "w") as f:
            f.write("#!/bin/sh\n")
        os.chmod(path, 0o755)
        return path

    def test_gopath_bin(self):
        first, second = (os.path.join(self.tmp.name, d) for d in ("one", "two"))
        godef = self.tool(os.path.join(second, "bin"), "godef")
        env = {"PATH": "", "GOPATH": os.pathsep.join([first, second])}
        self.assertEqual(lang_go.find_tool("godef", env, {}), godef)

    def test_unset_gopath_is_home_go(self):
        # expanduser("~") reads USERPROFILE on Windows
        for name in ("HOME", "USERPROFILE"):
            old = os.environ.get(name)
            os.environ[name] = self.tmp.name
            self.addCleanup(lambda name=name, old=old: os.environ.__setitem__(name, old) if old is not None
                            else os.environ.pop(name, None))
        gocode = self.tool(os.path.join(self.tmp.name, "go", "bin"), "gocode")
        self.assertEqual(lang_go.find_tool("gocode", {"PATH": ""}, {}), gocode)
        self.assertIsNone(lang_go.find_tool("godef", {"PATH": ""}, {}))


def _installed(name):
    return lang_go.find_tool(name, dict(os.environ), {})


@unittest.skipUnless(shutil.which("go") and _installed("gocode") and _installed("godef"),
                     "needs go, gocode and godef")
class RealToolsTestCase(DriverBase):
    """The installed gocode and godef, found as qtedit finds them. gocode
    starts a daemon on a socket under $TMPDIR: the tests give it their own
    and close it afterwards, so a daemon of the user's is left alone."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._old_tmpdir = os.environ.get("TMPDIR")
        os.environ["TMPDIR"] = os.path.join(cls.tmp.name, "gotmp")
        os.makedirs(os.environ["TMPDIR"])
        with open(os.path.join(cls.tmp.name, "go.mod"), "w") as f:
            f.write("module example.com/qtedittest\n\ngo 1.18\n")
        # The tests' Go build cache starts empty (conftest's
        # XDG_CACHE_HOME), and building fmt's export data on the first
        # completion can take longer than qtedit waits for gocode.
        subprocess.run([shutil.which("go"), "list", "-export", "fmt"], cwd=cls.tmp.name,
                       env=dict(os.environ), capture_output=True, timeout=300)

    @classmethod
    def tearDownClass(cls):
        subprocess.run([_installed("gocode"), "close"], env=dict(os.environ), capture_output=True, timeout=30)
        if cls._old_tmpdir is None:
            os.environ.pop("TMPDIR", None)
        else:
            os.environ["TMPDIR"] = cls._old_tmpdir
        super().tearDownClass()

    def test_completions(self):
        text = 'package main\n\nimport "fmt"\n\n// ä\nfunc main() {\n\tfmt.'
        cplns = self.complete("main.go", text, "Go")
        self.assertIn(("function", "Println"), cplns)
        self.assertIn(("function", "Sprintf"), cplns)

    def test_definition(self):
        text = 'package main\n\nimport "fmt"\n\n// ä\nfunc main() {\n\tfmt.Println("hi")\n}\n'
        path = os.path.join(self.tmp.name, "defn.go")
        with open(path, "w") as f:
            f.write(text)
        results = {}
        self.client.request("trg-from-pos", path=path, pos=text.index("Println") + 2, type="defn", text=text,
                            language="Go", env=self.client._env(), callback=lambda r: results.setdefault("trg", r))
        trg = wait_for(results, "trg").get("trg")
        self.assertTrue(trg, results["trg"])
        self.client.eval_trigger(trg, lambda r: results.setdefault("eval", r))
        defns = wait_for(results, "eval").get("defns")
        self.assertEqual(len(defns), 1, defns)
        self.assertEqual(os.path.basename(defns[0]["path"]), "print.go")
        self.assertEqual(os.path.basename(os.path.dirname(defns[0]["path"])), "fmt")
        with open(defns[0]["path"]) as f:
            self.assertIn("func Println(", f.read().splitlines()[defns[0]["line"] - 1])


class MainWindowTestCase(unittest.TestCase):
    def test_go_is_served(self):
        window = MainWindow(restore=False)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close_without_asking)
        editor = window.new_file("Go")
        self.assertEqual(window.codeintel_language(editor), "Go")


if __name__ == "__main__":
    unittest.main()

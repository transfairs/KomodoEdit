"""Shared set-up of the Perl Dev Kit and Tcl Dev Kit tests (no tests
here): fake PDK/TDK installations in a scratch directory, their tools
small Python scripts that log each call (argv, cwd, PAI_OPT) to
calls.jsonl beside them and answer from responses.json; PATH lookups go
to the fake installations only. No real PDK or TDK is needed or used."""
import json
import os
import shutil
import stat
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit.prefs import get_global_prefs  # noqa: E402

SCRATCH = "/tmp/claude-1000/s/224960078932/scratchpad"
app = QApplication.instance() or QApplication([])
WINDOWS = sys.platform.startswith("win")

FAKE = r'''#!{python}
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
log = os.path.join(here, "..", "..", "calls.jsonl")
with open(log, "a") as f:
    f.write(json.dumps({{"tool": os.path.basename(sys.argv[0]), "args": sys.argv[1:], "cwd": os.getcwd(),
                        "PAI_OPT": os.environ.get("PAI_OPT"),
                        "DBGP_IDEKEY": os.environ.get("DBGP_IDEKEY")}}) + "\n")
responses = os.path.join(here, "..", "..", "responses.json")
answer = {{}}
if os.path.exists(responses):
    with open(responses) as f:
        table = json.load(f)
    answer = table.get(os.path.basename(sys.argv[0]) + " " + " ".join(sys.argv[1:])) or \
        table.get(os.path.basename(sys.argv[0])) or {{}}
if answer.get("touch"):
    open(answer["touch"], "w").write("built")
sys.stdout.write(answer.get("stdout", ""))
sys.stderr.write(answer.get("stderr", ""))
sys.exit(answer.get("code", 0))
'''


def scratch_root():
    if os.path.isdir(os.path.dirname(SCRATCH)):
        os.makedirs(SCRATCH, exist_ok=True)
        return SCRATCH
    return None


def wait_for(predicate, timeout=20):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            return False
        app.processEvents()
        time.sleep(0.01)
    return True


def make_tool(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(FAKE.format(python=sys.executable))
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return path


class FakeDevKit:
    """Mixin for a unittest.TestCase: self.tmp (the scratch directory),
    self.install(name, tools), self.respond(...), self.calls(), prefs set
    with self.set_pref (restored afterwards)."""

    def setUp(self):
        super().setUp()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="devkit-", dir=scratch_root()))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self._saved_prefs = {}
        self.addCleanup(self._restore_prefs)
        from qtedit.perldevkit import info as pdk_info
        from qtedit.tcldevkit import info as tdk_info
        saved = pdk_info.SEARCH_PATH
        pdk_info.SEARCH_PATH = []
        self.addCleanup(setattr, pdk_info, "SEARCH_PATH", saved)
        pdk_info.reset()
        tdk_info.reset()
        self.addCleanup(pdk_info.reset)
        self.addCleanup(tdk_info.reset)
        self.respond({})

    def install(self, name, tools, pai=False, on_path=True):
        """A fake installation <tmp>/<name> with bin/<tool> for each tool
        (and lib/pai); on PATH unless on_path is False."""
        from qtedit.perldevkit import info as pdk_info
        root = os.path.join(self.tmp, name)
        for tool in tools:
            make_tool(os.path.join(root, "bin", tool))
        if pai:
            make_tool(os.path.join(root, "lib", "pai"))
        # The tools log to <tmp>/calls.jsonl: two levels above bin/.
        if os.path.realpath(os.path.join(root, "..")) != self.tmp:
            raise AssertionError("installations go directly in the scratch directory")
        if on_path:
            pdk_info.SEARCH_PATH.append(os.path.join(root, "bin"))
        return root

    def respond(self, mapping):
        with open(os.path.join(self.tmp, "responses.json"), "w") as f:
            json.dump(mapping, f)

    def calls(self):
        path = os.path.join(self.tmp, "calls.jsonl")
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return [json.loads(line) for line in f if line.strip()]

    def set_pref(self, name, value):
        prefs = get_global_prefs()
        if name not in self._saved_prefs:
            self._saved_prefs[name] = (prefs.has_local(name), prefs.get(name))
        prefs.set(name, value)

    def _restore_prefs(self):
        prefs = get_global_prefs()
        for name, (local, value) in self._saved_prefs.items():
            if local:
                prefs.set(name, value)
            elif prefs.has_local(name):
                prefs.delete(name)

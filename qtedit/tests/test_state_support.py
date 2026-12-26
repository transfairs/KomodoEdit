"""Shared set-up of the State Tool and project wizard tests (no tests
here): a fake `state` executable in a scratch directory, set as the
statetoolDefaultbinary pref (restored afterwards). It answers from
responses.json next to it and logs each call (argv, cwd, a few
variables) to calls.jsonl. Nothing is downloaded, nothing reaches the
ActiveState Platform."""
import json
import os
import shutil
import stat
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from qtedit.prefs import get_global_prefs  # noqa: E402

SCRATCH = "/tmp/claude-1000/s/224960078932/scratchpad"
app = QApplication.instance() or QApplication([])

FAKE = r'''#!{python}
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
with open(os.path.join(here, "calls.jsonl"), "a") as f:
    f.write(json.dumps({{"args": args, "cwd": os.getcwd(),
                        "env": {{k: os.environ.get(k) for k in (
                            "EDITOR", "ACTIVESTATE_ACTIVATED", "VERBOSE", "ACTIVESTATE_NONINTERACTIVE",
                            "STATE_TEST_MARK")}}}}) + "\n")
with open(os.path.join(here, "responses.json")) as f:
    responses = json.load(f)
key = " ".join(args)
best = None
for pattern in responses:
    if key == pattern or key.startswith(pattern + " ") or pattern == "*":
        if best is None or best == "*" or (pattern != "*" and len(pattern) > len(best)):
            best = pattern
answer = responses.get(best) if best is not None else {{"stdout": "", "stderr": "unknown command", "code": 1}}
if isinstance(answer, list):
    counter = os.path.join(here, "count-" + "".join(c if c.isalnum() else "_" for c in best))
    n = int(open(counter).read()) if os.path.exists(counter) else 0
    open(counter, "w").write(str(n + 1))
    answer = answer[min(n, len(answer) - 1)]
if answer.get("sleep"):
    import time
    time.sleep(answer["sleep"])
if answer.get("touch"):
    open(answer["touch"], "w").write("touched")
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


class FakeState:
    """Mixin for a unittest.TestCase: self.state_bin, self.respond(...),
    self.calls()."""

    def setUp(self):
        super().setUp()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="state-", dir=scratch_root()))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bin_dir = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin_dir)
        self.state_bin = os.path.join(self.bin_dir, "state")
        with open(self.state_bin, "w") as f:
            f.write(FAKE.format(python=sys.executable))
        os.chmod(self.state_bin, os.stat(self.state_bin).st_mode | stat.S_IXUSR)
        self.responses = {}
        self.respond({})
        prefs = get_global_prefs()
        self._saved_prefs = {}
        from qtedit.state import tool
        for name, value in ((tool.PREF, self.state_bin), (tool.SEEN_PREF, True),
                            (tool.ADD_PLATFORM_DONOTASK, None), ("projects-dir", None)):
            self._saved_prefs[name] = (prefs.has_local(name), prefs.get(name))
            if value is not None:
                prefs.set(name, value)
        self.addCleanup(self._restore_prefs)
        from qtedit import environ
        self.addCleanup(environ.set_activated_environment, None)

    def _restore_prefs(self):
        prefs = get_global_prefs()
        for name, (local, value) in self._saved_prefs.items():
            if local:
                prefs.set(name, value)
            elif prefs.has_local(name):
                prefs.delete(name)

    def respond(self, mapping=None, **more):
        """{"command words": {"stdout", "stderr", "code"} or a list of them
        (one per call, the last repeated)}."""
        self.responses.update(mapping or {})
        for key, value in more.items():
            self.responses[key.replace("_", " ")] = value
        with open(os.path.join(self.bin_dir, "responses.json"), "w") as f:
            json.dump(self.responses, f)

    def calls(self):
        path = os.path.join(self.bin_dir, "calls.jsonl")
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return [json.loads(line) for line in f if line.strip()]

    def commands(self):
        return [c["args"] for c in self.calls()]


class StubNotifier:
    def __init__(self):
        self.sent = []

    def send(self, message, category=None, **opts):
        """Like notify.Notifier: also in the notifications list."""
        from qtedit import notify
        self.sent.append(dict(opts, message=message, category=category))
        notify.notifications().add(message, [category] if category else [], opts.get("id"))

    def messages(self):
        return [s["message"] for s in self.sent]


class StubPlaces:
    def __init__(self, place=None):
        self._place = place

    def place(self):
        return self._place


class StubRunner:
    def __init__(self):
        self.commands = []

    def command(self, command, **opts):
        self.commands.append(dict(opts, command=command))
        return True


class StubWindow(QWidget):
    """What the State Tool and the wizards read from a MainWindow."""

    def __init__(self, place=None, project=None):
        super().__init__()
        self._project = project
        self._projects = [project] if project is not None else []
        self._places = StubPlaces(place)
        self.notifier = StubNotifier()
        self._runner = StubRunner()
        self._toolbox_root = None
        self.opened = []
        self.opened_projects = []
        self.closed_projects = []
        self._state = None

    def state_tool(self):
        if self._state is None:
            from qtedit.state.controller import StateTool
            self._state = StateTool(self)
        return self._state

    def open_project_path(self, path):
        self.opened_projects.append(path)
        return True

    def close_project(self):
        self.closed_projects.append(self._project)
        return True

    def toggle_tab(self, widget_id, collapse=True):
        self.toggled = widget_id


def settle(controller, timeout=20):
    ok = controller.wait_idle(timeout * 1000)
    app.processEvents()
    return ok

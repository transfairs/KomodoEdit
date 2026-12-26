"""Shared set-up of the Rails tests (no tests here): fake `ruby`,
`rails`, `rake` and `mysqladmin` executables in a scratch directory,
small Python scripts that log each call (program, argv, cwd and some
environment variables) to calls.jsonl and answer from responses.json.
An answer is found by the program name and its arguments, the longest
match first ("ruby bin/rails generate model", then "ruby bin/rails
generate", ..., then "ruby"); it gives stdout, stderr, the exit code and
files to write (relative to the working directory). PATH lookups of the
Rails module go to the scratch directory only. No real Ruby or Rails is
needed or used."""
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
log_dir = {log_dir!r}
name = os.path.basename(sys.argv[0])
args = sys.argv[1:]
with open(os.path.join(log_dir, "calls.jsonl"), "a") as f:
    f.write(json.dumps({{"tool": name, "args": args, "cwd": os.getcwd(),
                        "PATH": os.environ.get("PATH", ""), "MYSQL_PWD": os.environ.get("MYSQL_PWD")}}) + "\n")
table = {{}}
responses = os.path.join(log_dir, "responses.json")
if os.path.exists(responses):
    with open(responses) as f:
        table = json.load(f)
answer = {{}}
for n in range(len(args), -1, -1):
    key = " ".join([name] + args[:n])
    if key in table:
        answer = table[key]
        break
for rel, text in answer.get("files", {{}}).items():
    path = os.path.join(os.getcwd(), rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
sys.stdout.write(answer.get("stdout", ""))
sys.stderr.write(answer.get("stderr", ""))
sys.exit(answer.get("code", 0))
'''

APPLICATION_RB = """require_relative "boot"

require "rails/all"

module Blog
  class Application < Rails::Application
    # Initialize configuration defaults for originally generated Rails version.
    config.load_defaults 7.1

    # config.time_zone = "Central Time (US & Canada)"
  end
end
"""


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


class FakeRails:
    """Mixin for a unittest.TestCase: self.tmp, self.tool(name) (a fake
    program in <tmp>/ruby/bin, on the module's search path),
    self.respond(...), self.calls(), self.set_pref (restored after)."""

    def setUp(self):
        super().setUp()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="rails-", dir=scratch_root()))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bin = os.path.join(self.tmp, "ruby", "bin")
        os.makedirs(self.bin)
        from qtedit.rails import core
        saved = core.SEARCH_PATH
        core.SEARCH_PATH = [self.bin]
        self.addCleanup(setattr, core, "SEARCH_PATH", saved)
        self._saved_prefs = {}
        self.addCleanup(self._restore_prefs)
        for name in (core.LOCATION_PREF, core.RUBY_PREF, core.MYSQLADMIN_PREF, core.DATABASE_PREF):
            self.set_pref(name, core.DEFAULTS.get(name, ""))
        self.respond({})

    def tool(self, name, directory=None):
        path = os.path.join(directory or self.bin, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(FAKE.format(python=sys.executable, log_dir=self.tmp))
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        return path

    def install(self, rails_version="7.1.3", ruby_version="3.3.0"):
        """ruby, rails and rake in <tmp>/ruby/bin."""
        ruby = self.tool("ruby")
        rails = self.tool("rails")
        self.tool("rake")
        self.responses = {"rails -v": {"stdout": f"Rails {rails_version}\n"},
                          "ruby --version": {"stdout": f"ruby {ruby_version} (2023-12-25) [x86_64-linux]\n"}}
        self.respond({})
        return ruby, rails

    def respond(self, mapping):
        table = dict(getattr(self, "responses", {}))
        table.update(mapping)
        with open(os.path.join(self.tmp, "responses.json"), "w") as f:
            json.dump(table, f)

    def calls(self, tool=None):
        path = os.path.join(self.tmp, "calls.jsonl")
        if not os.path.exists(path):
            return []
        with open(path) as f:
            found = [json.loads(line) for line in f if line.strip()]
        return [c for c in found if tool is None or c["tool"] == tool]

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

    def rails_app(self, name="blog", database_yml=None):
        """A Rails application directory (config/environment.rb)."""
        root = os.path.join(self.tmp, name)
        os.makedirs(os.path.join(root, "config"), exist_ok=True)
        with open(os.path.join(root, "config", "environment.rb"), "w") as f:
            f.write("Rails.application.initialize!\n")
        if database_yml is not None:
            with open(os.path.join(root, "config", "database.yml"), "w") as f:
                f.write(database_yml)
        return root

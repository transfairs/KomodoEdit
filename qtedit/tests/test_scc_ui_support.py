"""Shared set-up of the scc_ui tests (no tests here): real git
repositories under the scratch directory, git run with a private HOME,
no global or system config and the commit identity from the
environment; only git is enabled, so the status checks stay quick."""
import os
import shutil
import subprocess
import tempfile
import time
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit.prefs import get_global_prefs  # noqa: E402
from qtedit.scc_backends import base  # noqa: E402

SCRATCH = "/tmp/claude-1000/s/224960078932/scratchpad"
GIT = shutil.which("git")
OTHER_SYSTEMS = ("hg", "bzr", "svn", "cvs", "p4")

app = QApplication.instance() or QApplication([])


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


class GitScratch:
    """Mixin for a unittest.TestCase: self.repo, a git repository with
    main checked out; self.git(...) runs git in it."""

    def setUp(self):
        super().setUp()
        from qtedit import scc_ui
        scc_ui.register_backends()
        scc_ui._warned = True  # no ssh warning a moment after a window opened
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="scc-ui-", dir=scratch_root()))
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.home, "LANG": "C.UTF-8",
            "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "", "SSH_ASKPASS": "",
            # The tests' own "git status" while a command runs.
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_AUTHOR_NAME": "Komodo Build", "GIT_AUTHOR_EMAIL": "komodo-build@example.com",
            "GIT_COMMITTER_NAME": "Komodo Build", "GIT_COMMITTER_EMAIL": "komodo-build@example.com",
            "GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "init.defaultBranch", "GIT_CONFIG_VALUE_0": "main",
            "GIT_CONFIG_KEY_1": "protocol.file.allow", "GIT_CONFIG_VALUE_1": "always",
        }
        patcher = mock.patch.object(base, "user_env", lambda: dict(self.env))
        patcher.start()
        self.addCleanup(patcher.stop)
        # qtedit's own git tools (vcs.py) start from the startup environment.
        from qtedit import environ
        patcher = mock.patch.object(environ, "STARTUP_ENVIRONMENT", dict(self.env))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        prefs = get_global_prefs()
        saved = {}
        for name in OTHER_SYSTEMS + ("git",):
            key = name + "Enabled"
            saved[key] = (prefs.has_local(key), prefs.get(key))
            prefs.set(key, name == "git")
        self.addCleanup(self._restore_prefs, saved)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        self.git("init", "-q")
        for backend in base.backends():
            backend.clear_cache()

    @staticmethod
    def _restore_prefs(saved):
        prefs = get_global_prefs()
        for key, (local, value) in saved.items():
            if local:
                prefs.set(key, value)
            elif prefs.has_local(key):
                prefs.delete(key)

    def git(self, *args, cwd=None):
        result = subprocess.run([GIT] + list(args), cwd=cwd or self.repo, env=self.env,
                                capture_output=True, text=True)
        if result.returncode != 0:
            raise AssertionError(f"git {args} failed: {result.stderr}")
        return result.stdout

    def write(self, name, text, root=None):
        path = os.path.join(root or self.repo, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            handle.write(text)
        return path

    def read(self, name):
        with open(os.path.join(self.repo, name)) as handle:
            return handle.read()

    def path(self, name):
        return os.path.join(self.repo, name)

    def commit(self, name, text, message="commit"):
        self.write(name, text)
        self.git("add", name)
        self.git("commit", "-q", "-m", message)

    def bare_remote(self):
        """A bare repository the checkout pushes to (origin)."""
        remote = os.path.join(self.tmp, "remote.git")
        self.git("init", "-q", "--bare", remote, cwd=self.tmp)
        self.git("remote", "add", "origin", remote)
        return remote

    def check(self, *paths):
        """The status of these directories, checked now."""
        from qtedit.scc_ui.service import service
        service().refresh([p for p in paths], forced=True)
        assert service().wait(), "the status check did not finish"

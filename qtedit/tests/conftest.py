"""Pytest bootstrap for the codeintel3 regression suite.

`codeintel3` (and its siblings SilverCity/langinfo/styles) are only
importable as top-level packages once `qtedit/qtedit/` is on sys.path --
the same trick `codeintel3/oop_driver_main.py` uses for the real subprocess
launch (see that file's docstring). Done here, once, so every test module
under `tests/` can just `from codeintel3.manager import Manager` etc.
without repeating the path dance.
"""
import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

# Qt's config, data and cache locations (prefs.json, autosave backups, ...)
# in a scratch directory, never the user's own.
_XDG_DIR = tempfile.mkdtemp(prefix="qtedit-tests-")
atexit.register(shutil.rmtree, _XDG_DIR, ignore_errors=True)
for _name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"):
    os.environ[_name] = os.path.join(_XDG_DIR, _name.lower())

# Server passwords never reach the user's keyring: qtedits started by a
# test get none (the null backend), this process one in memory.
os.environ["PYTHON_KEYRING_BACKEND"] = "keyring.backends.null.Keyring"
try:
    import keyring
    import keyring.errors
    from keyring.backend import KeyringBackend
except ImportError:
    keyring = None
else:
    class MemoryKeyring(KeyringBackend):
        priority = 1

        def __init__(self):
            super().__init__()
            self.passwords = {}

        def get_password(self, service, username):
            return self.passwords.get((service, username))

        def set_password(self, service, username, password):
            self.passwords[(service, username)] = password

        def delete_password(self, service, username):
            if self.passwords.pop((service, username), None) is None:
                raise keyring.errors.PasswordDeleteError(username)

    keyring.set_keyring(MemoryKeyring())

_QTEDIT_PKG_DIR = Path(__file__).resolve().parent.parent / "qtedit"
if str(_QTEDIT_PKG_DIR) not in sys.path:
    sys.path.insert(0, str(_QTEDIT_PKG_DIR))

TEST_DB_BASE_DIR = Path(__file__).resolve().parent / "tmp-db-base-dir"


def pytest_configure(config):
    # Mirrors legacy test2/test.py's own setup step
    # (citestsupport.rmtree(test_db_base_dir)) -- a stale codeintel scan-
    # cache DB from a previous run/interrupted session could otherwise
    # mask real bugs (or cause spurious ones) in this run.
    shutil.rmtree(TEST_DB_BASE_DIR, ignore_errors=True)

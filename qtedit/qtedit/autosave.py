"""Komodo's auto-recovery (koDocumentService._autoSave, koDocument's
doAutoSave/haveAutoSave/restoreAutoSave): every autoSaveSeconds the
unsaved changes of each file go to a backup in <userDataDir>/autosave.
Saving, reverting or discarding the changes removes it; a backup left
behind by a crash is offered when the file opens again.

The backup keeps Komodo's name: md5 of the file's URI, "-", its base
name."""

import hashlib
import logging
import os

from PySide6.QtCore import QUrl

from qtedit import remotefiles

PREF = "autoSaveSeconds"
DISABLED_INTERVAL = 30  # seconds: _autoSave checks the pref again after this
RESTORE_PROMPT = "It appears the file '{}' was not properly saved, would you like to restore the backup?"

log = logging.getLogger(__name__)


def directory():
    """koDocument.autoSaveDirectory, made on first use."""
    from qtedit.prefs import _prefs_file_path
    path = os.path.join(os.path.dirname(_prefs_file_path()), "autosave")
    os.makedirs(path, exist_ok=True)
    return path


def _uri(path):
    if remotefiles.is_remote(path):
        return path
    return QUrl.fromLocalFile(os.path.abspath(path)).toString(QUrl.ComponentFormattingOption.FullyEncoded)


def backup_path(path):
    """_getAutoSaveFileName: <md5 of the URI>-<base name>."""
    name = os.path.basename(path.rstrip("/")) or "file"
    digest = hashlib.md5(_uri(path).encode("utf-8")).hexdigest()
    return os.path.join(directory(), f"{digest}-{name}")


def interval(prefs):
    """The pref in seconds, or None while it disables auto-save."""
    try:
        seconds = int(prefs.get(PREF) or 0)
    except (TypeError, ValueError):
        return None
    return seconds if seconds > 0 else None


def save(path, text):
    """_doAutoSave. Returns whether the backup got written."""
    try:
        with open(backup_path(path), "w", encoding="utf-8", newline="") as f:
            f.write(text)
        return True
    except OSError:
        log.exception("Unable to autosave file '%s'", path)
        return False


def remove(path):
    """removeAutoSaveFile."""
    if not path:
        return
    try:
        os.remove(backup_path(path))
    except FileNotFoundError:
        pass
    except OSError:
        log.exception("Unable to remove the autosave file of '%s'", path)


def have(path):
    """haveAutoSave: a backup not older than the file; an older one is
    stale and goes."""
    if not path:
        return False
    backup = backup_path(path)
    if not os.path.exists(backup):
        return False
    if remotefiles.is_remote(path):
        return True
    try:
        if os.path.getmtime(backup) >= os.path.getmtime(path):
            return True
    except OSError:
        return False
    remove(path)
    return False


def read(path):
    with open(backup_path(path), "r", encoding="utf-8", errors="replace", newline="") as f:
        return f.read()

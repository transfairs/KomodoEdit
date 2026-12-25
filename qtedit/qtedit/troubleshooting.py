"""Help > Troubleshooting's restarts: ko.main.restartWithFlag and
koInitService.checkStartupFlags.

The menu item confirms, writes the flag to <profile>/flags and restarts
qtedit; on the next start, before anything reads the profile,
check_startup_flags puts back what an earlier temporary restart moved
away, then acts on the flag. The profile is qtedit's config directory
(prefs.json, docstate.json, sessions.json, toolbox/, ...) together with
its data directory (history.sqlite, codeintel/), Komodo's userDataDir.

- tempProfile: start once with an empty profile (both directories moved
  aside as <dir>-kotemp-original and back on the following start).
- tempNoToolbox: start once without the toolbox (toolbox/ moved aside).
- tempNoAddons: start once without the profile's add-ons (addons/ moved
  aside); system add-ons still load, as in Komodo.
- cleanProfile: the profile moved to <dir>-backup (-backup-N).
- cleanDocState: the file preferences (docstate.json) deleted.
- cleanViewState: the session (open files, tab order, layout) and the
  recent files and projects lists deleted.
- cleanCodeintel: qtedit's code intelligence database deleted.
- cleanCaches: qtedit's cache directory deleted.
"""
import json
import os
import shutil
import sys
import time

from PySide6.QtCore import QProcess, QProcessEnvironment, QStandardPaths
from PySide6.QtWidgets import QMessageBox

from qtedit import userdata

FLAGS_FILE = "flags"
WAIT_PID_ENV = "QTEDIT_RESTART_WAIT_PID"
TEMP_SUFFIX = "-kotemp-original"
TOOLBOX_DIR = "toolbox"
ADDONS_DIR = "addons"  # addons.ADDONS_DIR

# komodo.p.js restartWithFlag's confirmations (None: none asked).
CONFIRMATIONS = {
    "tempProfile": "Komodo will restart, to go back to your current setup simply restart Komodo again.",
    "tempNoAddons": "Komodo will restart, to go back to your current setup simply restart Komodo again.",
    "tempNoToolbox": "Komodo will restart, to go back to your current setup simply restart Komodo again.",
    "cleanProfile": "This will reset all your settings, including addons, keybindings and color schemes. "
                    "Are you sure you want to do this?Your current profile folder will be backed up at "
                    "{profile}-backup",
    "cleanDocState": "This will reset all your file settings, all your files will inherit their settings "
                     "from your global or project level preferences.",
    "cleanViewState": "This will reset your recently used files, tab ordering, panel configuration, etc.",
    "cleanCodeintel": "This will reset your CodeIntel database, prompting Komodo to re-generate it from "
                      "scratch. Depending on the size of your project this may take a while.",
    "cleanCaches": "This will reset Komodo's main caches, prompting it to regenerate any cached data.",
}

# The Troubleshooting menu's labels -> flags.
MENU_FLAGS = {
    "Restart in Safe-Mode": "tempProfile",
    "Restart Without Addons": "tempNoAddons",
    "Restart Without Tools": "tempNoToolbox",
    "Reset Everything": "cleanProfile",
    "Reset File Preferences": "cleanDocState",
    "Reset UI Setup": "cleanViewState",
    "Reset CodeIntel Database": "cleanCodeintel",
    "Reset Caches": "cleanCaches",
}


def _location(kind):
    return userdata.location(kind)


def config_dir():
    return _location(QStandardPaths.StandardLocation.AppConfigLocation)


def data_dir():
    return _location(QStandardPaths.StandardLocation.AppDataLocation)


def cache_dir():
    return _location(QStandardPaths.StandardLocation.CacheLocation)


def codeintel_dir():
    """qtedit's own code intelligence database (Komodo's
    <userDataDir>/codeintel), not the ~/.codeintel Komodo may use."""
    return os.path.join(data_dir(), "codeintel")


def profile_dirs():
    """The profile's directories, distinct (they coincide on some
    platforms)."""
    dirs = []
    for d in (config_dir(), data_dir()):
        if d and os.path.normpath(d) not in [os.path.normpath(x) for x in dirs]:
            dirs.append(d)
    return dirs


# Startup -------------------------------------------------------------------

def _restore(path):
    """Put back a directory a temporary restart moved aside."""
    moved = path + TEMP_SUFFIX
    if os.path.isdir(moved):
        if os.path.isdir(path):
            shutil.rmtree(path)
        os.rename(moved, path)


def _move_aside(path, suffix):
    if os.path.isdir(path):
        os.rename(path, path + suffix)


def _backup_name(path):
    candidate, n = f"{path}-backup", 0
    while os.path.isdir(candidate):
        n += 1
        candidate = f"{path}-backup-{n}"
    return candidate


def _rmtree(path):
    if os.path.isdir(path):
        shutil.rmtree(path)


def _remove(path):
    if os.path.isfile(path):
        os.remove(path)


def _drop_prefs(names):
    from qtedit.prefs import _prefs_file_path
    path = _prefs_file_path()
    try:
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)
    except (OSError, ValueError):
        return
    if isinstance(saved, dict) and any(n in saved for n in names):
        for name in names:
            saved.pop(name, None)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(saved, f, indent=2, sort_keys=True)


def wait_for_previous(timeout=15.0):
    """A restarted qtedit: let the old one finish writing its profile."""
    pid = os.environ.pop(WAIT_PID_ENV, "")
    if not pid.isdigit():
        return
    if sys.platform.startswith("win"):
        # os.kill(pid, 0) is TerminateProcess there: wait on a handle.
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x00100000, False, int(pid))  # SYNCHRONIZE
        if handle:
            kernel32.WaitForSingleObject(handle, int(timeout * 1000))
            kernel32.CloseHandle(handle)
        return
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(int(pid), 0)
        except ProcessLookupError:
            return
        except OSError:
            return
        time.sleep(0.1)


def check_startup_flags():
    """koInitService.checkStartupFlags: before the profile is read.
    Returns the flag it acted on, or None."""
    for d in profile_dirs():
        _restore(d)
    config = config_dir()
    _restore(os.path.join(config, TOOLBOX_DIR))
    _restore(os.path.join(config, ADDONS_DIR))
    path = os.path.join(config, FLAGS_FILE)
    try:
        with open(path, encoding="utf-8") as f:
            flag = f.read().strip()
        os.remove(path)
    except OSError:
        return None

    if flag == "cleanDocState":
        from qtedit.prefs import DOC_STATE_FILE
        _remove(os.path.join(config, DOC_STATE_FILE))
    elif flag == "cleanViewState":
        from qtedit import mru, session
        _remove(os.path.join(config, session.FILENAME))
        _drop_prefs([mru.FILE_LIST, mru.PROJECT_LIST])
    elif flag == "cleanProfile":
        for d in profile_dirs():
            if os.path.isdir(d):
                os.rename(d, _backup_name(d))
    elif flag == "tempProfile":
        for d in profile_dirs():
            _move_aside(d, TEMP_SUFFIX)
    elif flag == "tempNoToolbox":
        _move_aside(os.path.join(config, TOOLBOX_DIR), TEMP_SUFFIX)
    elif flag == "tempNoAddons":
        _move_aside(os.path.join(config, ADDONS_DIR), TEMP_SUFFIX)
    elif flag == "cleanCodeintel":
        _rmtree(codeintel_dir())
    elif flag == "cleanCaches":
        _rmtree(cache_dir())
    return flag


# The menu --------------------------------------------------------------------

def restart_command():
    """How this qtedit was started: the same command starts the next."""
    argv = list(getattr(sys, "orig_argv", None) or [sys.executable] + sys.argv)
    return argv[0], argv[1:]


def write_flag(flag):
    config = config_dir()
    os.makedirs(config, exist_ok=True)
    with open(os.path.join(config, FLAGS_FILE), "w", encoding="utf-8") as f:
        f.write(flag)


def restart_with_flag(window, flag, start=None):
    """restartWithFlag: confirm, write the flag, quit (the window may
    still keep open on unsaved files) and start again. Returns whether
    qtedit is restarting."""
    message = CONFIRMATIONS.get(flag)
    if message is not None:
        answer = QMessageBox.question(
            window, "Komodo Restart", message.format(profile=config_dir()),
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Ok)
        if answer != QMessageBox.StandardButton.Ok:
            return False
    write_flag(flag)
    from qtedit import windows
    closed = windows.quit_application() if windows.open_windows() else window.close()
    if not closed:
        os.remove(os.path.join(config_dir(), FLAGS_FILE))  # the quit was cancelled
        return False
    program, args = restart_command()
    if start is not None:
        start(program, args)
    else:
        # The new qtedit waits for this one to be gone (wait_for_previous).
        process = QProcess()
        process.setProgram(program)
        process.setArguments(args)
        env = QProcessEnvironment.systemEnvironment()
        env.insert(WAIT_PID_ENV, str(os.getpid()))
        process.setProcessEnvironment(env)
        process.startDetached()
    from PySide6.QtWidgets import QApplication
    QApplication.quit()
    return True

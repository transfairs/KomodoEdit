"""ko.windowManager and the window side of ko.launch / ko.workspace: the
open main windows, their numbers (koInfoService.nextWindowNum) and the
"windowWorkspace" pref that keeps each window's state by number
(workspace.p.js).

A window closed while others stay open keeps its state with
restoreOnRestart False: File > Recent Windows offers it again. Quitting
saves every open window with restoreOnRestart True, and the next start
reopens all of them."""

import time

PREF = "windowWorkspace"
# Closed windows kept for File > Recent Windows (Komodo keeps all of them).
MAX_CLOSED = 10

_windows = []  # the open main windows, oldest first
_quitting = False


def register(window):
    if window not in _windows:
        _windows.append(window)


def unregister(window):
    if window in _windows:
        _windows.remove(window)


def open_windows():
    return list(_windows)


def is_quitting():
    return _quitting


def workspaces(prefs):
    """The pref as {window number: state}. qtedit used to keep a single
    window's state there, which becomes window 1."""
    state = prefs.get(PREF) or {}
    if "files" in state:
        return {1: {**state, "windowNum": 1, "restoreOnRestart": True}}
    result = {}
    for key, value in state.items():
        if str(key).isdigit() and isinstance(value, dict):
            result[int(key)] = value
    return result


def _store(prefs, spaces):
    prefs.set(PREF, {str(num): spaces[num] for num in sorted(spaces)})


def next_window_num(prefs):
    """koInfoService.nextWindowNum: one past every number in use, stored
    or open, so a new window never takes a closed one's state."""
    used = set(workspaces(prefs)) | {w.window_num for w in _windows if w.window_num is not None}
    return max(used, default=0) + 1


def to_restore(prefs):
    """_getNextWorkspaceIndexToRestore: the numbers to reopen at startup,
    those whose restoreOnRestart is on or missing."""
    return [num for num, space in sorted(workspaces(prefs).items())
            if space.get("restoreOnRestart", True)]


def save(prefs, num, state, restore_on_restart):
    """_saveWorkspaceForIdx_aux: one window's state under its number."""
    spaces = workspaces(prefs)
    spaces[num] = {**state, "windowNum": num, "restoreOnRestart": restore_on_restart,
                   "timestamp": int(time.time())}
    closed = sorted((space.get("timestamp", 0), n) for n, space in spaces.items()
                    if not space.get("restoreOnRestart", True))
    for _stamp, n in closed[:max(0, len(closed) - MAX_CLOSED)]:
        del spaces[n]
    _store(prefs, spaces)


def mark_closed(prefs):
    """markClosedWindows: stored windows that are not open no longer
    reopen at startup (they stay under File > Recent Windows)."""
    loaded = {w.window_num for w in _windows}
    spaces = workspaces(prefs)
    changed = False
    for num, space in spaces.items():
        if num not in loaded and space.get("restoreOnRestart", True):
            space["restoreOnRestart"] = False
            changed = True
    if changed:
        _store(prefs, spaces)


def recent_closed(prefs):
    """getRecentClosedWindowList: closed windows that had a file open, as
    (window number, current file), newest first."""
    loaded = {w.window_num for w in _windows}
    result = []
    for num, space in workspaces(prefs).items():
        if num in loaded or space.get("restoreOnRestart", True):
            continue
        current = space.get("current") or next(
            (entry["path"] for entry in space.get("files", [])), None)
        if current:
            result.append((space.get("timestamp", 0), num, current))
    return [(num, current) for _stamp, num, current in sorted(result, reverse=True)]


def quit_application():
    """goQuitApplication: every window first offers to save its files; a
    Cancel anywhere keeps all of them open. Returns whether all closed."""
    global _quitting
    windows = open_windows()
    # peMacro.js: a canClose handler runs the shutdown macros.
    hook = getattr(windows[0], "call_hooked_macros", None) if windows else None
    if hook is not None and hook("trigger_quit"):
        windows[0].status_bar.showMessage("Userscript interrupted shutdown procedure.", 5000)
        return False
    for window in windows:
        if not window.offer_to_save_all():
            return False
    _quitting = True
    try:
        for window in windows:
            window.close_without_asking()
    finally:
        _quitting = False
    return not _windows

import os
import sys

# Must be set before Qt's platform integration initializes (import time is
# safest), not just before QApplication() -- see snapcraft.yaml for why:
# without QT_WAYLAND_DECORATION there's no titlebar decoration plugin
# active under Wayland at all (no min/max/close buttons), and without
# QT_QPA_PLATFORMTHEME Qt never reads the desktop's dark-mode/theme
# setting. setdefault() so a real env var still wins if someone wants to
# override these. Linux only: Windows and macOS have their own platform
# integrations, which a gtk3 theme request would only confuse.
_LINUX = sys.platform.startswith("linux")
if _LINUX:
    os.environ.setdefault("QT_WAYLAND_DECORATION", "adwaita")
    os.environ.setdefault("QT_QPA_PLATFORMTHEME", "gtk3")

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtWidgets import QApplication

from qtedit.main_window import APP_ICON_PATH, MainWindow
from qtedit.skin import qss as skin

# Only relevant for a direct venv launch (`python -m qtedit`) -- the packed
# Snap doesn't need this, snapcraft generates a real .desktop entry from
# snapcraft.yaml's apps/icon fields automatically. Without *some* local
# .desktop file, Wayland/GNOME has nothing to resolve a Dock/App-Grid icon
# from (that resolution goes through the desktop entry matched by app_id,
# not the QIcon set at runtime -- see the Themes/Skinning phase's result in
# the plan doc for the investigation behind this).
DESKTOP_FILE_ID = "qtedit-dev"


def _desktop_exec_works(path):
    """Whether the .desktop file at `path` has an Exec= whose program
    exists."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return False
    import shlex
    for line in lines:
        if line.startswith("Exec="):
            try:
                argv = shlex.split(line[len("Exec="):])
            except ValueError:
                return False
            return bool(argv) and os.path.isfile(argv[0]) and os.access(argv[0], os.X_OK)
    return False


def _ensure_desktop_file():
    data_home = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    apps_dir = os.path.join(data_home, "applications")
    os.makedirs(apps_dir, exist_ok=True)
    desktop_path = os.path.join(apps_dir, f"{DESKTOP_FILE_ID}.desktop")
    # Written when missing, and rewritten when its Exec= program is gone
    # (the venv was recreated elsewhere): a stale Exec= would launch
    # nothing from the Dock. A working entry stays as it is, also one
    # that starts qtedit some other way (a wrapper script).
    if _desktop_exec_works(desktop_path):
        return
    content = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=KomodoEdit (Qt, dev)\n"
        f"Exec={sys.executable} -m qtedit %f\n"
        f"Icon={APP_ICON_PATH}\n"
        "Terminal=false\n"
        "Categories=Development;TextEditor;\n"
    )
    with open(desktop_path, "w", encoding="utf-8") as f:
        f.write(content)


def _set_app_user_model_id():
    """Windows groups taskbar buttons and picks their icon by the
    process's AppUserModelID; without one of its own qtedit is filed
    under pythonw.exe, with Python's icon."""
    import ctypes
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("qtedit.qtedit")
    except (AttributeError, OSError):
        pass


def _print(text, error=False):
    """Text for the console qtedit was started from (none under
    pythonw.exe)."""
    stream = sys.stderr if error else sys.stdout
    if stream is not None:
        stream.write(text)


def _target_window():
    """The window commandments go to: the active one, else the last
    opened (Komodo's ko.windowManager.getMainWindow())."""
    from qtedit import windows
    from qtedit.main_window import MainWindow
    active = QApplication.activeWindow()
    while active is not None and not isinstance(active, MainWindow):
        active = active.parentWidget()
    return active or (windows.open_windows() or [None])[-1]


def handle_commandments(lines):
    """A later `qtedit ...`'s commandments, here in the running one; a
    plain second start brings its window to the front."""
    window = _target_window()
    if window is None:
        return
    for line in lines:
        window = _target_window() or window
        window.handle_commandment(line)
    window = _target_window() or window
    if window.isMinimized():
        window.showNormal()
    window.raise_()
    window.activateWindow()


def main():
    from qtedit import commandline
    try:
        options = commandline.parse(sys.argv[1:])
    except commandline.UsageError as exc:
        _print(f"qtedit: error: {exc}\n", error=True)
        return 1
    if options.exit_text:
        _print(options.exit_text)
        return 0
    if _LINUX:
        _ensure_desktop_file()
    elif sys.platform.startswith("win"):
        _set_app_user_model_id()
    # Qt WebEngine (preview.BrowserView) is created after the application.
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    # QStandardPaths.AppConfigLocation (used by prefs.py) is keyed off
    # applicationName; without this it falls back to argv[0]'s basename,
    # e.g. "-c" or "__main__" depending on how the app was launched.
    app.setApplicationName("qtedit")
    app.setOrganizationName("qtedit")
    # Help > Troubleshooting's restarts, before anything reads the profile.
    from qtedit import troubleshooting
    troubleshooting.wait_for_previous()
    # KoStart_IssueCommandments: a qtedit already running for this
    # profile opens the files, and this one is done.
    from qtedit.prefs import _prefs_file_path
    server_name = commandline.server_name(os.path.dirname(_prefs_file_path()))
    lines = commandline.commandments(options)
    if commandline.send_to_running(server_name, lines):
        return 0
    server = commandline.CommandmentServer(server_name, app)
    server.received.connect(handle_commandments)
    troubleshooting.check_startup_flags()
    # Komodo's pystderr.log, for Help > Troubleshooting > View Log File.
    from qtedit import tail
    tail.start_log()
    # Matches DESKTOP_FILE_ID above so Wayland/GNOME can resolve this
    # running instance back to the .desktop file _ensure_desktop_file()
    # just wrote (Dock/App-Grid icon resolution, see its docstring).
    if _LINUX:
        QGuiApplication.setDesktopFileName(DESKTOP_FILE_ID)
    # Some window managers use the application-level icon (taskbar, Alt-Tab,
    # desktop-file association) rather than the per-window one set in
    # MainWindow -- set both.
    if os.path.isfile(APP_ICON_PATH):
        app.setWindowIcon(QIcon(APP_ICON_PATH))
    from qtedit.prefs import get_global_prefs
    from qtedit.skin import interface
    # The interface and widget color schemes and the interface font.
    interface.activate(get_global_prefs())
    skin.apply(app, get_global_prefs())
    interface.watch(app, get_global_prefs())
    from qtedit import startup_wizard
    new_profile = startup_wizard.is_new_profile()
    # A directory given is the place to show, as before commandments.
    dirs = [f for f in options.files if "://" not in f and os.path.isdir(f)]
    project_dir = os.path.abspath(dirs[0]) if dirs else None
    window = MainWindow(project_dir)
    window.show()
    # workspace.p.js restoreWorkspace: the other windows of the last
    # session, then markClosedWindows for those not reopened.
    from qtedit import windows
    from qtedit.main_window import open_window
    if window._restore_allowed():
        loaded = {w.window_num for w in windows.open_windows()}
        for num in windows.to_restore(get_global_prefs()):
            if num not in loaded:
                open_window(workspace_num=num)
    windows.mark_closed(get_global_prefs())
    window.activateWindow()
    if new_profile:
        startup_wizard.show(window)
    # This process's own files (isTheMan issues them to itself too).
    if project_dir:
        lines = [line for line in lines if commandline.parse_commandment(line)[1] != project_dir]
    lines = [line for line in lines if line != "new_window"]
    if lines:
        handle_commandments(lines)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

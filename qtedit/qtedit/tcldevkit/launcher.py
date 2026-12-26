"""TDKItemsController (tcldevkit/content/controller.js): the Tcl Dev
Kit's commands, enabled and run for one main window."""
import logging
import os

from PySide6.QtCore import QObject, QProcess
from PySide6.QtWidgets import QWidget

from qtedit.tcldevkit import info as tdk_info

log = logging.getLogger("qtedit.tcldevkit")

TCL = "Tcl"
# _getPkgEditorOptions: files the Package Editor opens itself.
PE_EXTENSIONS = (".tm", ".tcl", ".zip", ".exe", ".kit")


def alert(window, prompt, text=None):
    """ko.dialogs.alert (tests replace it)."""
    from qtedit import dialogs
    from qtedit.prefs import get_global_prefs
    dialogs.alert(get_global_prefs(), prompt, text, parent=window)


def project_name(filename, app=None):
    """_getProjectName: <dir>/<name>.<app>, <dir>/<name>.tpj without an
    app."""
    base = os.path.splitext(os.path.basename(filename))[0]
    return os.path.join(os.path.dirname(filename), f"{base}.{app or 'tpj'}")


def sibling(filename, name):
    """_getSibling: <dir>/<name>."""
    return os.path.join(os.path.dirname(filename), name)


def gui_options(filename, app):
    """_getGUIOptions: -gui with the file's <name>.<app> or <name>.tpj
    project file when one exists."""
    if not filename:
        return None
    for project in (project_name(filename, app), project_name(filename)):
        if os.path.exists(project):
            return [("-gui", project)]
    return None


def package_editor_options(filename):
    """_getPkgEditorOptions: -gui with the file's <name>.tclpe, <name>.tap
    or teapot.txt, else with the file itself when the Package Editor
    reads it (.tcl, .tm, .zip, .exe, .kit)."""
    if not filename:
        return None
    for project in (project_name(filename, "tclpe"), project_name(filename, "tap"),
                    sibling(filename, "teapot.txt")):
        if os.path.exists(project):
            return [("-gui", project)]
    if os.path.splitext(filename)[1] in PE_EXTENSIONS:
        return [("-gui", filename)]
    return None


class TDKController(QObject):
    def __init__(self, window, info=None):
        super().__init__(window)
        self.window = window
        self._info = info
        self.last_argv = None
        self.last_cwd = None

    @property
    def info(self):
        return self._info or tdk_info.info()

    def _editor(self):
        getter = getattr(self.window, "_editor", None)
        return getter() if getter is not None else None

    def current_tcl_file(self):
        """A Tcl file in the current editor view (local), else None."""
        from qtedit import remotefiles
        from qtedit.editor import CodeEditor
        editor = self._editor()
        if not isinstance(editor, CodeEditor) or not editor.filepath or remotefiles.is_remote(editor.filepath):
            return None
        return editor.filepath if editor.language_name() == TCL else None

    # -- the commands -------------------------------------------------------------------

    def is_enabled(self, command_id):
        from qtedit import tcldevkit as tdk
        app = tdk.APPS.get(command_id)
        if app is not None:
            return self.info.has_app(app)
        return command_id in tdk.RESOURCES

    def do(self, command_id):
        from qtedit import tcldevkit as tdk
        if command_id in tdk.RESOURCES:
            from qtedit import help_menu
            help_menu.open_url(tdk.RESOURCES[command_id])
            return True
        app = tdk.APPS.get(command_id)
        if app is None or not self.info.has_app(app):
            return False
        current = self.current_tcl_file()
        if app in ("tclapp", "tclcompiler"):
            options = gui_options(current, app)
        elif app == "tclpe":
            options = package_editor_options(current)
        else:
            options = None
        return self.run_app_ex(self.info, app, options)

    # -- running ------------------------------------------------------------------------

    def run_app_ex(self, info, app, options=None, filename=None, cwd=None, env="", project=None):
        """_runAppEx: _runAppDirect (TDK checks its own license)."""
        return self.run_app_direct(info, app, options, filename, cwd, env, project)

    def run_app_direct(self, info, app, options=None, filename=None, cwd=None, env="", project=None):
        """_runAppDirect: the tool with its options and the project file
        or file, started on its own (no console)."""
        from qtedit.perldevkit.launcher import build_argv
        app_path = info.get_app_path(app)
        if not app_path:
            alert(self.window, f"Unable to locate {app}")
            return False
        editor = self._editor()
        if isinstance(editor, QWidget):
            QWidget.setFocus(editor)
        argv = build_argv(app_path, options, filename, project)
        if not cwd and filename:
            cwd = os.path.dirname(filename)
        return self.start(argv, cwd, env)

    def start(self, argv, cwd=None, env=""):
        from qtedit import run, shell
        proc = QProcess()
        proc.setProcessEnvironment(run.process_environment(env))
        proc.setProgram(argv[0])
        proc.setArguments(argv[1:])
        if cwd:
            proc.setWorkingDirectory(cwd)
        self.last_argv, self.last_cwd = list(argv), cwd
        ok = bool(proc.startDetached())
        if not ok:
            alert(self.window, f"Unknown error running: '{' '.join(shell.quote(a) for a in argv)}'")
        return ok

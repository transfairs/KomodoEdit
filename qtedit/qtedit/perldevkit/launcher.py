"""PDKItemsController (perldevkit/content/controller.js): the Perl Dev
Kit's commands, enabled and run for one main window."""
import logging
import os

from PySide6.QtCore import QObject, QProcess

from qtedit.perldevkit import info as pdk_info

log = logging.getLogger("qtedit.perldevkit")

PERL = "Perl"
ERROR_TITLE = "Unable to run perldevkit command"
NO_PERL = ("This feature requires that you have Perl on your PATH or that the Perl default interpreter "
           "preference be correctly set, and that a licensed copy of Perl Dev Kit 6.0 or later be installed "
           "in the same directory.")
NO_LICENSE = "This feature requires that you have a license for the Perl Dev Kit installed."
MIN_VERSION = 6

# Where the Perl debugger library (perl5db.pl, Komodo's koDirs.perlDBGPDir)
# is; tests may set it. None: the debugger's lookup (debugger/perl.py):
# Preferences > Languages > Perl > Perl Debugger Library, else
# Devel::Debug::DBGp as the Perl interpreter finds it.
PERL_DBGP_DIR = None


def perl_dbgp_dir(prefs=None):
    if PERL_DBGP_DIR is not None:
        return PERL_DBGP_DIR or None
    from qtedit.debugger import perl
    from qtedit.prefs import get_global_prefs
    prefs = prefs or get_global_prefs()
    return perl.library_dir(prefs, pdk_info.perl_interpreter(prefs) or None)


def alert(window, prompt, text=None):
    """ko.dialogs.alert (tests replace it)."""
    from qtedit import dialogs
    from qtedit.prefs import get_global_prefs
    dialogs.alert(get_global_prefs(), prompt, text, parent=window)


def debugger_address(prefs=None):
    """(host, port) programs connect to for debugging: the debugger
    proxy's client side when Komodo uses one, else the listener's; None
    while Komodo doesn't listen."""
    from qtedit.debugger import listener, proxy
    from qtedit.prefs import get_global_prefs
    prefs = prefs or get_global_prefs()
    current = listener.listener()
    if not current.is_listening():
        return None
    host, port = "", current.port()
    if prefs.get(proxy.ENABLED_PREF) and current.proxy_address:
        host, _, client_port = current.proxy_address.rpartition(":")
        port = int(client_port) if client_port.isdigit() else port
    return host or "127.0.0.1", port


def pai_debug_option(prefs=None):
    """_getDebugArg(true): "Komodo:host:port:dir" with the DBGP library's
    directory in slashes and its ":" as "|"; None when debugging isn't
    available."""
    address = debugger_address(prefs)
    if address is None:
        return None
    lib = perl_dbgp_dir(prefs)
    if address is None or not lib:
        return None
    lib = lib.replace("\\", "/").replace(":", "|")
    return f"Komodo:{address[0]}:{address[1]}:{lib}"


def executable_name(filename):
    """_getExecutableName: the script's name without extension (.exe on
    Windows)."""
    name = os.path.splitext(os.path.basename(filename))[0]
    return name + ".exe" if pdk_info.WINDOWS else name


def project_name(filename, app):
    """_getProjectName: <dir>/<name>.<app>."""
    return os.path.join(os.path.dirname(filename), os.path.splitext(os.path.basename(filename))[0] + "." + app)


def build_argv(app_path, options=None, filename=None, project=None):
    """The command _runAppDirect built: the tool, each option with its
    value (an empty value adds nothing), then the project file if it
    exists, else the file."""
    argv = [app_path]
    for name, value in options or ():
        argv.append(name)
        if value:
            argv.append(value)
    if project and os.path.exists(project):
        argv.append(project)
    elif filename:
        argv.append(filename)
    return argv


# The tools started, until they end.
RUNNING = []


def _alive(window):
    try:
        import shiboken6
        return window is not None and shiboken6.isValid(window)
    except ImportError:
        return window is not None


def _finished(window, proc, command, code):
    from qtedit import shell
    if proc not in RUNNING:
        return
    RUNNING.remove(proc)
    try:
        stderr = shell.decode(proc.readAllStandardError())
        proc.deleteLater()
    except RuntimeError:  # deleted already (at exit, with the application)
        return
    if code != 0 and stderr and _alive(window):
        alert(window, ERROR_TITLE, f"Command: {command}\n\nStderr:\n{stderr}")


def _error(window, proc, command, error):
    if error != QProcess.ProcessError.FailedToStart or proc not in RUNNING:
        return
    RUNNING.remove(proc)
    message = proc.errorString()
    proc.deleteLater()
    if _alive(window):
        alert(window, ERROR_TITLE, f"Command: {command}\n\n{message}")


class PDKController(QObject):
    def __init__(self, window, info=None, gui_info=None):
        super().__init__(window)
        self.window = window
        self._info = info
        self._gui_info = gui_info
        self.last_argv = None  # the last command started (for tests and logging)

    @property
    def info(self):
        return self._info or pdk_info.info()

    @property
    def gui_info(self):
        return self._gui_info or pdk_info.gui_info()

    @property
    def prefs(self):
        from qtedit.prefs import get_global_prefs
        return get_global_prefs()

    # -- the current view ---------------------------------------------------------------

    def _editor(self):
        getter = getattr(self.window, "_editor", None)
        return getter() if getter is not None else None

    def current_file(self):
        """The current editor view's local file, else None."""
        from qtedit import remotefiles
        from qtedit.editor import CodeEditor
        editor = self._editor()
        if not isinstance(editor, CodeEditor) or not editor.filepath or remotefiles.is_remote(editor.filepath):
            return None
        return editor.filepath

    def current_language(self):
        editor = self._editor()
        name = getattr(editor, "language_name", None)
        return name() if name is not None else None

    def can_run(self, info, app):
        """_canrun: a Perl file is current and the tool is installed."""
        return bool(self.current_file()) and self.current_language() == PERL and info.has_app(app)

    def _focus_view(self):
        from PySide6.QtWidgets import QWidget
        editor = self._editor()
        if isinstance(editor, QWidget):
            QWidget.setFocus(editor)

    # -- the commands -------------------------------------------------------------------

    def is_enabled(self, command_id):
        from qtedit import perldevkit as pdk
        if command_id == pdk.CMD_PERLAPP:
            return self.can_run(self.info, "perlapp")
        if command_id == pdk.CMD_PERLCOV:
            return self.gui_info.has_app("perlcov")
        if command_id == pdk.CMD_PERLSVC:
            return self.can_run(self.info, "perlsvc")
        if command_id == pdk.CMD_PERLCTRL:
            return self.can_run(self.info, "perlctrl")
        if command_id == pdk.CMD_PERLTRAY:
            return self.can_run(self.info, "perltray")
        if command_id == pdk.CMD_VBSCONVERTER:
            return self.gui_info.has_app("vbsperl")
        if command_id == pdk.CMD_FILTERBUILDER:
            return self.gui_info.has_app("perlfb")
        if command_id == pdk.CMD_PERLNET:
            return self.can_run(self.info, "plc")
        return False

    def do(self, command_id):
        from qtedit import perldevkit as pdk
        if not self.is_enabled(command_id):
            return False
        if command_id == pdk.CMD_PERLAPP:
            return self.run_app(self.info, "perlapp", True)
        if command_id == pdk.CMD_PERLCOV:
            path = self.current_file()
            return self.run_app_direct(self.gui_info, "perlcov", [("gui", path)] if path else None)
        if command_id == pdk.CMD_PERLSVC:
            return self.run_app(self.info, "perlsvc", True)
        if command_id == pdk.CMD_PERLCTRL:
            return self.run_app(self.info, "perlctrl", True)
        if command_id == pdk.CMD_PERLTRAY:
            return self.run_app(self.info, "perltray", True)
        if command_id == pdk.CMD_VBSCONVERTER:
            return self.run_app_direct(self.gui_info, "vbsperl")
        if command_id == pdk.CMD_FILTERBUILDER:
            path = self.current_file()
            return self.run_app_direct(self.gui_info, "perlfb", [("--input", path)] if path else None)
        if command_id == pdk.CMD_PERLNET:
            return self.run_app(self.info, "plc", True)
        return False

    # -- running ------------------------------------------------------------------------

    def run_app(self, info, app, debug=False):
        """_runApp: the tool with the current file, its project file when
        there is one, --interactive, --perl and --exe, and PAI_OPT for
        debugging."""
        filename = self.current_file()
        env = ""
        if debug:
            option = pai_debug_option(self.prefs)
            if option:
                env = f'PAI_OPT=--debug "{option}"'
        perl = pdk_info.perl_interpreter(self.prefs)
        if not perl:
            alert(self.window, NO_PERL)
            return False
        options = [("--interactive", ""), ("--perl", perl), ("--exe", executable_name(filename))]
        return self.run_app_ex(info, app, options, filename, None, env, project_name(filename, app))

    def run_app_ex(self, info, app, options=None, filename=None, cwd=None, env="", project=None):
        return self.has_license(info) and self.run_app_direct(info, app, options, filename, cwd, env, project)

    def run_app_direct(self, info, app, options=None, filename=None, cwd=None, env="", project=None):
        """_runAppDirect: started in the background (in the file's
        directory); a failure with error output is shown."""
        app_path = info.get_app_path(app)
        if not app_path:
            alert(self.window, f"Unable to locate {app}")
            return False
        self._focus_view()
        argv = build_argv(app_path, options, filename, project)
        if not cwd and filename:
            cwd = os.path.dirname(filename)
        return self.start(argv, cwd, env)

    def start(self, argv, cwd=None, env=""):
        """RunAsync: the tool runs on its own (not ended with this window),
        a failure with error output is shown while the window is open."""
        from qtedit import run, shell
        proc = QProcess()
        proc.setProcessEnvironment(run.process_environment(env, self.prefs))
        if cwd:
            proc.setWorkingDirectory(cwd)
        proc.setProgram(argv[0])
        proc.setArguments(argv[1:])
        command = " ".join(shell.quote(a) for a in argv)
        log.debug("%s", command)
        self.last_argv = list(argv)
        window = self.window
        proc.finished.connect(lambda code, _status, p=proc, c=command: _finished(window, p, c, code))
        proc.errorOccurred.connect(lambda error, p=proc, c=command: _error(window, p, c, error))
        RUNNING.append(proc)
        proc.start()
        return True

    # -- hasLicense ---------------------------------------------------------------------

    def bin_dir(self, info, perl):
        """pdk.perlbinpath: <pdkLocation>/bin, else the first installation
        found's bin, else the Perl interpreter's directory."""
        location = self.prefs.get(info.primary_pref, "") or ""
        if location:
            return os.path.join(location, "bin")
        paths = info.installation_paths()
        if paths:
            return os.path.join(paths[0], "bin")
        return os.path.dirname(perl)

    def has_license(self, info):
        """hasLicense: a licensed PDK 6 or later is installed (once
        established, remembered until a location pref changes)."""
        if info.cached("license"):
            return True
        perl = pdk_info.perl_interpreter(self.prefs)
        if not perl:
            alert(self.window, NO_PERL)
            return False
        bin_dir = self.bin_dir(info, perl)
        perlapp = pdk_info.find_tools(bin_dir, self.prefs)["app"]
        if not perlapp:
            alert(self.window, f"Komodo could not find an installation of Perl Dev Kit in: '{bin_dir}'.")
            return False
        licensed, version = pdk_info.license_and_version(perlapp)
        if not licensed:
            alert(self.window, NO_LICENSE)
            return False
        number = pdk_info.version_number(version)
        if not number:
            alert(self.window, f"Komodo could not determine the version number for Perl Dev Kit at [{bin_dir}].")
            return False
        if number < MIN_VERSION:
            alert(self.window, "Komodo requires Perl Dev Kit version 6 or later.")
            return False
        info.remember("license", True)
        return True

"""Komodo IDE's debugger commands (cmd_dbg*, bound in the .kkf schemes)
and its Debug menu, for one window: sessions get a bottom pane tab each,
breakpoints are shared by all windows."""

import os
import shutil
import tempfile

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QStandardPaths, Signal
from PySide6.QtWidgets import QDialog, QMessageBox


from qtedit import profiler, userdata
from qtedit.debugger import adapters, base, breakpoints, dialogs, listener
from qtedit.debugger.markers import EditorBreakpoints, editor_path
from qtedit.debugger.panes import BreakpointsPane, SessionPane
from qtedit.menus import Command

OPTIONS_PREF = "debuggerOptions"  # a file's Debugging Options
WATCHES_PREF = "debuggerWatchedExpressions"
LANGUAGES = ["Python3", "Go", "Ruby", "PHP", "Perl", "Node.js"]

# The Debug menu, between View and Project as in Komodo IDE (menus.json's
# node format, so the keybinding scheme's keys show and work).
MENU = {
    "type": "menu", "id": "menu_debug", "label": "Debug", "accesskey": "D",
    "children": [
        {"type": "menuitem", "label": "Go/Continue", "accesskey": "G", "command": "cmd_dbgGo"},
        {"type": "menuitem", "label": "Run Without Debugging", "accesskey": "R", "command": "cmd_dbgRun"},
        # The Code Profiler's (profiler-overlay.xul, insertafter="menu_dbgRun").
        dict(profiler.DEBUG_ITEM),
        {"type": "menuitem", "label": "Break Now", "accesskey": "B", "command": "cmd_dbgBreakNow"},
        {"type": "menuitem", "label": "Stop", "accesskey": "S", "command": "cmd_dbgStop"},
        {"type": "menuitem", "label": "Detach", "accesskey": "h", "command": "cmd_dbgDetach"},
        {"type": "menuitem", "label": "Inspect", "accesskey": "p", "command": "cmd_dbgInspect"},
        {"type": "separator"},
        {"type": "menuitem", "label": "Step In", "accesskey": "I", "command": "cmd_dbgStepIn"},
        {"type": "menuitem", "label": "Step Over", "accesskey": "v", "command": "cmd_dbgStepOver"},
        {"type": "menuitem", "label": "Step Out", "accesskey": "u", "command": "cmd_dbgStepOut"},
        {"type": "menuitem", "label": "Run to Cursor", "accesskey": "C", "command": "cmd_dbgStepCursor"},
        {"type": "menuitem", "label": "Show Current Statement", "accesskey": "w",
         "command": "cmd_dbgShowCurrentStatement"},
        {"type": "separator"},
        {"type": "menuitem", "label": "New Session", "accesskey": "N", "command": "cmd_dbgNewSession"},
        {"type": "menuitem", "label": "Debugging Options...", "accesskey": "O",
         "command": "cmd_dbgOptions"},
        {"type": "separator"},
        {"type": "menuitem", "label": "Listen for Debugging Connections", "accesskey": "L",
         "command": "cmd_debuggerListener"},
        {"type": "menuitem", "label": "Listener Status...", "accesskey": "t",
         "command": "cmd_debuggerListenerStatus"},
        {"type": "separator"},
        {"type": "menuitem", "label": "Disable/Enable Breakpoint", "accesskey": "k",
         "command": "cmd_dbgBreakpointToggle"},
        {"type": "menuitem", "label": "Add/Edit Breakpoint...", "accesskey": "A",
         "command": "cmd_dbgBreakpointAddOrEdit"},
        {"type": "menuitem", "label": "Clear All Breakpoints in File", "accesskey": "F",
         "command": "cmd_dbgBreakpointClearAllInURI"},
        {"type": "menuitem", "label": "Clear All Breakpoints", "accesskey": "l",
         "command": "cmd_dbgBreakpointClearAll"},
    ],
}

# Commands with a key but no menu item.
UNMENUED = ("cmd_dbgGoSkipDialog",)

_manager = None
_listener_started = False


def breakpoint_manager():
    """All windows' breakpoints (breakpoints.json in the profile)."""
    global _manager
    if _manager is None:
        config_dir = userdata.location(QStandardPaths.StandardLocation.AppConfigLocation)
        _manager = breakpoints.BreakpointManager(os.path.join(config_dir, breakpoints.FILENAME))
    return _manager


def reset_breakpoint_manager(manager=None):
    """Tests: a fresh (or the given) manager."""
    global _manager
    _manager = manager


def language_of(editor):
    name = editor.language_name() if hasattr(editor, "language_name") else ""
    if name in adapters.PYTHON_LANGUAGES:
        return "Python3"
    if name == "JavaScript":
        return "Node.js"  # a .js file runs under Node.js
    return name if name in LANGUAGES else ""


class PlainRunSession(base.DebugSession):
    """Run Without Debugging: the script under its interpreter, shown in
    a session tab like a debugged one."""

    plain_run = True
    can_pause = False
    can_set_variable = False

    def __init__(self, language, prefs=None, parent=None):
        super().__init__(parent)
        self.language = language
        self._prefs = prefs
        self._proc = None

    def _interpreter(self, app):
        if self.config.interpreter:
            return self.config.interpreter
        from qtedit import interpreters
        found = interpreters.APP_INFOS[app].find_executables(self._prefs)
        return found[0] if found else None

    def command(self):
        config = self.config
        if self.language == "Go":
            go = self._interpreter("Go") or "go"
            return go, ["run"] + config.interpreter_args + [os.path.dirname(config.path)] + config.args
        if self.language == "Perl":
            from qtedit.debugger import perl
            return perl.run_command(config, self._prefs)
        app = {"Python3": "Python3", "Ruby": "Ruby", "PHP": "PHP", "Node.js": "NodeJS"}[self.language]
        program = self._interpreter(app) or {"Python3": "python3", "Ruby": "ruby", "PHP": "php",
                                             "NodeJS": "node"}[app]
        return program, config.interpreter_args + [config.path] + config.args

    def start(self, config, _breakpoints):
        self.config = config
        program, args = self.command()
        proc = self._proc = QProcess(self)
        env = QProcessEnvironment()
        from qtedit import environ
        for name, value in environ.user_environment(self._prefs).items():
            env.insert(name, value)
        for name, value in config.env.items():
            env.insert(name, value)
        if self.language == "Python3":
            env.insert("PYTHONUNBUFFERED", "1")
        proc.setProcessEnvironment(env)
        proc.setWorkingDirectory(config.cwd or os.path.dirname(config.path))
        proc.setProgram(program)
        proc.setArguments(args)
        proc.readyReadStandardOutput.connect(
            lambda: self.output.emit(bytes(proc.readAllStandardOutput()).decode("utf-8", "replace"), "stdout"))
        proc.readyReadStandardError.connect(
            lambda: self.output.emit(bytes(proc.readAllStandardError()).decode("utf-8", "replace"), "stderr"))
        proc.started.connect(lambda: self._set_state(base.RUNNING))
        proc.finished.connect(self._finished)
        proc.errorOccurred.connect(self._error)
        proc.start()

    def _finished(self, code, _status):
        self.exit_code = code
        self._set_state(base.DONE)
        self.terminated.emit(code)

    def _error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.output.emit(f"{self._proc.program()}: {self._proc.errorString()}\n", "stderr")
            self._finished(-1, None)

    def stop(self):
        if self._proc is not None and self._proc.state() != QProcess.ProcessState.NotRunning:
            self._proc.kill()

    def processes(self):
        return [self._proc]

    def write_stdin(self, text):
        if self._proc is not None and self._proc.state() == QProcess.ProcessState.Running:
            self._proc.write(text.encode("utf-8"))

    def set_breakpoints(self, path, bps):
        pass

    def continue_(self):
        pass

    step_in = step_over = step_out = pause = detach = continue_

    def run_to(self, path, line):
        pass

    def scopes(self, frame_index, callback):
        callback([])

    def variables(self, ref, callback):
        callback([])

    def evaluate(self, expression, frame_index, callback, context="watch"):
        callback(False, "not debugging", None)

    def set_variable(self, variable, parent_ref, value, frame_index, callback):
        callback(False, "not debugging")


class ProfileRunSession(PlainRunSession):
    """Start Code Profiling: the script under Python's cProfile or with
    Xdebug's profiler (xdebug.mode=profile, and Xdebug 2's
    profiler_enable), its profile opened in the Code Profiler when it
    ends (koInvokeInterpreters' INVOKE_PROFILE)."""

    profiling = True
    profileReady = Signal(str, bytes)  # name, profile data

    def __init__(self, language, prefs=None, parent=None):
        super().__init__(language, prefs, parent)
        self.output_dir = None

    def _profile_file(self):
        if self.language == "Python3":
            return os.path.join(self.output_dir, "profile.pstats")
        names = sorted(n for n in os.listdir(self.output_dir) if n.startswith("cachegrind.out"))
        return os.path.join(self.output_dir, names[-1]) if names else None

    def command(self):
        config = self.config
        self.output_dir = tempfile.mkdtemp(prefix="qtedit-profile-")
        if self.language == "Python3":
            program = self._interpreter("Python3") or "python3"
            return program, config.interpreter_args + [
                "-m", "cProfile", "-o", os.path.join(self.output_dir, "profile.pstats"),
                config.path] + config.args
        program = self._interpreter("PHP") or "php"
        directory = self.output_dir
        return program, config.interpreter_args + [
            "-dxdebug.mode=profile", "-dxdebug.start_with_request=yes",
            f"-dxdebug.output_dir={directory}", "-dxdebug.profiler_output_name=cachegrind.out.%p",
            # Xdebug 2.
            "-dxdebug.profiler_enable=1", f"-dxdebug.profiler_output_dir={directory}",
            config.path] + config.args

    def _finished(self, code, _status):
        path = None
        if self.output_dir is not None and os.path.isdir(self.output_dir):
            path = self._profile_file()
        data = None
        if path and os.path.isfile(path):
            try:
                with open(path, "rb") as f:
                    data = f.read()
            except OSError:
                data = None
        if self.output_dir is not None:
            shutil.rmtree(self.output_dir, ignore_errors=True)
            self.output_dir = None
        if data:
            self.output.emit("Code profiling data written, opening the Code Profiler.\n", "console")
        else:
            hint = " (is Xdebug installed for this PHP?)" if self.language == "PHP" else ""
            self.output.emit(f"No code profiling data was written{hint}.\n", "console")
        super()._finished(code, _status)
        if data:
            self.profileReady.emit(os.path.basename(self.config.path), data)


def _on_listener_pref_changed(name):
    if name in listener.PREFS:
        from qtedit.prefs import get_global_prefs
        listener.apply_prefs(get_global_prefs())


class DebugController(QObject):

    def __init__(self, window, manager=None):
        super().__init__(window)
        self.window = window
        self.manager = manager or breakpoint_manager()
        self.panes = []  # SessionPane, in tab order
        self.active = None  # the SessionPane the commands act on
        self._counter = 0
        self._current_line_editor = None
        from qtedit.prefs import get_global_prefs
        self._global_prefs = get_global_prefs()
        self.watches = list(self._global_prefs.get(WATCHES_PREF) or [])
        self.manager.changed.connect(self._on_breakpoints_changed)
        self.breakpoints_pane = BreakpointsPane(self.manager)
        self.breakpoints_pane.newRequested.connect(self.new_breakpoint)
        self.breakpoints_pane.propertiesRequested.connect(self.edit_breakpoint)
        self.breakpoints_pane.goToRequested.connect(self.go_to_breakpoint)
        listener.register_controller(self)
        global _listener_started
        if not _listener_started:
            # The listener is the application's: set up with the first window.
            _listener_started = True
            listener.register_prefs()
            from qtedit.debugger import perl
            perl.register_prefs()
            self._apply_listener_prefs()
            self._global_prefs.changed.connect(_on_listener_pref_changed)

    # Commands ------------------------------------------------------------------

    def commands(self):
        stopped = lambda: self.active is not None and self.active.session.state == base.BREAK  # noqa: E731
        alive = lambda: self.active is not None and self.active.session.is_running()  # noqa: E731
        running = lambda: (alive() and self.active.session.state == base.RUNNING  # noqa: E731
                           and self.active.session.can_pause)
        has_file = lambda: editor_path(self.window._editor()) is not None  # noqa: E731
        return {
            "cmd_dbgGo": Command(lambda: self.go(), enabled=lambda: stopped() or has_file()),
            "cmd_dbgGoSkipDialog": Command(lambda: self.go(skip_dialog=True)),
            "cmd_dbgRun": Command(self.run_without_debugging, enabled=has_file),
            profiler.COMMAND_PROFILE: Command(self.start_profiling, enabled=has_file),
            "cmd_dbgBreakNow": Command(self.break_now, enabled=running),
            "cmd_dbgStop": Command(self.stop, enabled=alive),
            "cmd_dbgDetach": Command(self.detach, enabled=alive),
            "cmd_dbgStepIn": Command(self.step_in, enabled=lambda: stopped() or has_file()),
            "cmd_dbgStepOver": Command(self.step_over, enabled=lambda: stopped() or has_file()),
            "cmd_dbgStepOut": Command(self.step_out, enabled=stopped),
            "cmd_dbgStepCursor": Command(self.run_to_cursor, enabled=stopped),
            "cmd_dbgShowCurrentStatement": Command(self.show_current_statement, enabled=stopped),
            "cmd_dbgInspect": Command(self.inspect, enabled=lambda: stopped() and not getattr(
                self.active.session, "plain_run", False),
                checked=lambda: self.active is not None and self.active.interactive),
            "cmd_dbgNewSession": Command(lambda: self.start(new_session=True), enabled=has_file),
            "cmd_dbgOptions": Command(self.edit_options, enabled=has_file),
            "cmd_dbgBreakpointToggle": Command(self.toggle_breakpoint, enabled=has_file),
            "cmd_dbgBreakpointAddOrEdit": Command(self.add_or_edit_breakpoint),
            "cmd_dbgBreakpointClearAllInURI": Command(self.clear_breakpoints_in_file, enabled=has_file),
            "cmd_dbgBreakpointClearAll": Command(self.manager.clear_all,
                                                 enabled=lambda: bool(self.manager.all())),
            "cmd_debuggerListener": Command(self.toggle_listener,
                                            checked=lambda: listener.listener().is_listening()),
            "cmd_debuggerListenerStatus": Command(self.show_listener_status),
        }

    def _session_command(self, pane, command_id):
        """A session tab's toolbar button: acts on that session."""
        self.active = pane
        {"cmd_dbgGo": self.go, "cmd_dbgBreakNow": self.break_now, "cmd_dbgStop": self.stop,
         "cmd_dbgDetach": self.detach, "cmd_dbgStepIn": self.step_in, "cmd_dbgInspect": self.inspect,
         "cmd_dbgStepOver": self.step_over, "cmd_dbgStepOut": self.step_out}[command_id]()

    def _stopped_session(self):
        if self.active is not None and self.active.session.state == base.BREAK:
            return self.active.session
        return None

    def go(self, skip_dialog=False):
        session = self._stopped_session()
        if session is not None:
            session.continue_()
        else:
            self.start(skip_dialog=skip_dialog)

    def step_in(self):
        session = self._stopped_session()
        if session is not None:
            session.step_in()
        else:
            self.start(stop_on_entry=True)

    def step_over(self):
        session = self._stopped_session()
        if session is not None:
            session.step_over()
        else:
            self.start(stop_on_entry=True)

    def step_out(self):
        session = self._stopped_session()
        if session is not None:
            session.step_out()

    def run_to_cursor(self):
        session = self._stopped_session()
        editor = self.window._editor()
        path = editor_path(editor)
        if session is not None and path is not None:
            session.run_to(path, editor.lineFromPosition(editor.currentPos()) + 1)

    def break_now(self):
        if self.active is not None and self.active.session.state == base.RUNNING:
            self.active.session.pause()

    def stop(self):
        if self.active is not None:
            self.active.session.stop()

    def detach(self):
        if self.active is not None:
            self.active.session.detach()

    def inspect(self):
        """Inspect: the active session's interactive shell, on or off."""
        if self.active is not None:
            self.active.set_interactive(not self.active.interactive)
            self._show_pane(self.active)

    def show_current_statement(self):
        session = self._stopped_session()
        if session is not None and session.frames:
            self._show_frame(self.active, 0)

    def run_without_debugging(self):
        self.start(plain=True)

    def start_profiling(self):
        """cmd_dbgProfile: ko.dbg.invocation.profileScript."""
        return self.start(plain=True, profile=True)

    # Starting ------------------------------------------------------------------

    def _options_for(self, editor):
        path = editor_path(editor)
        saved = editor.prefs.get(OPTIONS_PREF) if hasattr(editor, "prefs") else None
        options = dict(saved) if isinstance(saved, dict) else {}
        options.setdefault("language", language_of(editor) or "Python3")
        if not options.get("script"):
            options["script"] = path
        return options

    def edit_options(self):
        editor = self.window._editor()
        if editor_path(editor) is None:
            return None
        dialog = dialogs.DebugOptionsDialog(self._options_for(editor), LANGUAGES, parent=self.window)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        options = dialog.options()
        editor.prefs.set(OPTIONS_PREF, options)
        return options

    def start(self, skip_dialog=True, stop_on_entry=False, plain=False, new_session=False, profile=False):
        editor = self.window._editor()
        path = editor_path(editor)
        if path is None:
            self.window.status_bar.showMessage(
                "Debugging needs a saved local file in the current tab.", 5000)
            return None
        if editor.modify() and not self.window._save_editor(editor):
            return None
        if skip_dialog or plain:
            options = self._options_for(editor)
        else:
            options = self.edit_options()
            if options is None:
                return None
        language = options.get("language") or language_of(editor)
        if language not in LANGUAGES:
            QMessageBox.information(
                self.window, "Debugging",
                f"Komodo can debug Python, Go, Ruby, PHP, Perl and Node.js; this file is {language or 'unknown'}.")
            return None
        if profile and language not in profiler.LANGUAGES:
            from qtedit import dialogs as ko_dialogs
            ko_dialogs.alert(self._global_prefs, "Komodo does not support profiling for this language.",
                             title="Profiling Error", parent=self.window)
            return None
        config = dialogs.options_to_config(options)
        config.stop_on_entry = stop_on_entry
        if not plain and not new_session:
            for pane in self.panes:
                if pane.session.is_running() and pane.session.config.path == config.path \
                        and not getattr(pane.session, "plain_run", False):
                    self.active = pane
                    self._show_pane(pane)
                    self.window.status_bar.showMessage(
                        f"{os.path.basename(config.path)} is being debugged already.", 5000)
                    return None
        return self.launch(language, config, getattr(editor, "prefs", None), plain=plain, profile=profile)

    def launch(self, language, config, prefs=None, plain=False, profile=False):
        """A session for a LaunchConfig of that language (start() for
        the current file; the Rails tools' debug rails app for the
        project's server): its pane, None when it can't start."""
        if profile:
            session = ProfileRunSession(language, prefs)
            session.profileReady.connect(self._profile_ready)
        elif plain:
            session = PlainRunSession(language, prefs)
        elif language == "PHP":
            from qtedit.debugger.dbgp import DbgpSession
            session = DbgpSession(prefs)
        elif language == "Perl":
            session = self._perl_session(prefs, config)
            if session is None:
                return None
        else:
            adapter = adapters.adapter_for(language)
            problem = adapter.missing(prefs)
            if language == "Node.js" and problem == "js-debug is not installed":
                from qtedit.debugger import jsdebug
                problem = None if jsdebug.offer(self.window) else ""
            if problem == "":
                return None  # not downloaded: nothing to say
            if problem:
                QMessageBox.warning(self.window, "Debugging", f"{language}: {problem}.")
                return None
            from qtedit.debugger.dap_session import DapSession
            session = DapSession(adapter, prefs)
        session.debug_language = language
        session.set_exception_breakpoints(self.manager.enabled_exceptions(language))
        pane = self._pane_for(session, config)
        session.start(config, self._wire_all())
        return pane

    def _perl_session(self, prefs, config):
        """A Perl session with Devel::Debug::DBGp, or None (said why)."""
        from qtedit.debugger import perl
        exe = perl.interpreter(prefs, config)
        if not exe:
            QMessageBox.warning(self.window, "Debugging", perl.NO_PERL)
            return None
        try:
            library = perl.find_library(prefs, exe, refresh=True)
        except perl.LibraryMissing as exc:
            QMessageBox.warning(self.window, "Debugging Perl", str(exc))
            return None
        perl.recommend_padwalker(self.window, exe, prefs, self._global_prefs)
        return perl.PerlDbgpSession(prefs, library=library, perl=exe)

    def _wire_all(self):
        return {path: [base.wire_breakpoint(bp) for bp in self.manager.enabled_for_path(path)]
                for path in self.manager.paths()}

    def _pane_for(self, session, config):
        session.setParent(self)
        # A finished session's tab for the same script is reused.
        for pane in self.panes:
            if pane.session.state == base.DONE and pane.session.config is not None \
                    and pane.session.config.path == config.path:
                self._remove_pane(pane)
                break
        self._counter += 1
        pane = SessionPane(self, session)
        pane.widget_id = f"debugsession{self._counter}"
        pane.command.connect(lambda command_id, p=pane: self._session_command(p, command_id))
        pane.frameSelected.connect(lambda index, p=pane: self._show_frame(p, index))
        pane.closeRequested.connect(lambda p=pane: self.close_pane(p))
        session.stopped.connect(lambda _reason, p=pane: self._on_stopped(p))
        session.stateChanged.connect(lambda _state, p=pane: self._on_state(p))
        session.breakpointFailed.connect(
            lambda path, line, message, p=pane: p.append_output(
                (f"Breakpoint at {os.path.basename(path)}, line {line}: {message}\n" if path
                 else f"Exception breakpoint {message}\n"), "console"))
        label = os.path.basename(config.path)
        if getattr(session, "profiling", False):
            label += " (profile)"
        elif getattr(session, "plain_run", False):
            label += " (run)"
        self.window.bottom_pane.add_widget(pane.widget_id, label, pane, "play")
        self.panes.append(pane)
        self.active = pane
        self._show_pane(pane)
        return pane

    def _show_pane(self, pane):
        self.window.pane_with(pane.widget_id).show_widget(pane.widget_id)

    def close_pane(self, pane):
        if pane.session.is_running():
            pane.session.stop()
        self._remove_pane(pane)

    def _remove_pane(self, pane):
        if pane in self.panes:
            self.panes.remove(pane)
        if self.active is pane:
            self.active = self.panes[-1] if self.panes else None
        try:
            self.window.pane_with(pane.widget_id).take_widget(pane.widget_id)
        except KeyError:
            pass
        pane.deleteLater()

    # Session events ------------------------------------------------------------

    def _on_stopped(self, pane):
        self.active = pane
        self._show_pane(pane)
        self._show_frame(pane, 0)
        if getattr(pane.session, "remote", False):
            # Komodo comes forward when a remote program stops.
            self.window.raise_()
            self.window.activateWindow()

    def _on_state(self, pane):
        if pane.session.state != base.BREAK:
            self._clear_current_line()

    def _show_frame(self, pane, index):
        frames = pane.session.frames
        if not 0 <= index < len(frames):
            return
        frame = frames[index]
        if not frame.path or not os.path.isfile(frame.path):
            return
        self.window.open_file(frame.path)
        editor = self.window._editor()
        if editor is None or editor_path(editor) != os.path.abspath(frame.path):
            return
        self._clear_current_line()
        editor.set_current_line(frame.line - 1)
        self._current_line_editor = editor

    def _clear_current_line(self):
        editor = self._current_line_editor
        self._current_line_editor = None
        if editor is not None:
            try:
                editor.clear_current_line()
            except RuntimeError:
                pass  # closed

    def shutdown(self):
        """The window closes."""
        for pane in list(self.panes):
            pane.session.shutdown()

    # Listening -----------------------------------------------------------------

    def _apply_listener_prefs(self):
        current = listener.apply_prefs(self._global_prefs)
        if self._global_prefs.get(listener.LISTEN_PREF) and not current.is_listening():
            self.window.status_bar.showMessage(listener.describe(), 10000)
        return current

    def toggle_listener(self):
        """Debug > Listen for Debugging Connections."""
        on = not listener.listener().is_listening()
        self._global_prefs.set(listener.LISTEN_PREF, on)  # applied by _on_listener_pref_changed
        current = listener.listener()
        if on and not current.is_listening():
            QMessageBox.warning(self.window, "Debugging",
                                f"Komodo could not listen for debugging connections on port "
                                f"{listener.configured_port(self._global_prefs)}: {current.error}")
            self._global_prefs.set(listener.LISTEN_PREF, False)
        elif on and current.proxy_error:
            # Listening, but the proxy won't send anything here.
            QMessageBox.warning(self.window, "Debugger Proxy", current.proxy_error)
        else:
            self.window.status_bar.showMessage(listener.describe(), 5000)

    def show_listener_status(self):
        remote = sum(1 for p in self.panes if getattr(p.session, "remote", False) and p.session.is_running())
        text = listener.describe()
        if listener.listener().is_listening():
            text += f"\n\nRemote debugging sessions in this window: {remote}."
        text += "\n\nThe port and who may connect are set in Preferences > Debugger."
        QMessageBox.information(self.window, "Debugger Listener Status", text)

    def _profile_ready(self, name, data):
        """A local profiling run ended: its profile, without asking."""
        from qtedit.profiler import window as profiler_window
        return profiler_window.open_profiler(self.window, self._global_prefs, data=data, name=name)

    def accept_remote(self, socket, buffer, init):
        """A program's debugger connected to the listener."""
        if init.get("type") == "code_profiling":
            # Komodo's Xdebug sending a profile, not a session.
            from qtedit.profiler import remote
            return remote.fetch(socket, buffer, init, self.window, self._global_prefs)
        from qtedit.debugger.dbgp import DbgpSession
        session = DbgpSession(self._global_prefs, remote=True)
        config = session.attach_remote(socket, buffer, init, bool(
            self._global_prefs.get(listener.BREAK_ON_FIRST_LINE_PREF)))
        language = {"Python": "Python3"}.get(session.language, session.language)
        session.debug_language = language
        session.set_exception_breakpoints(self.manager.enabled_exceptions(language))
        pane = self._pane_for(session, config)
        pane.append_output(f"Debugging connection from {socket.peerAddress().toString()}: "
                           f"{config.remote_uri}\n", "console")
        session.start(config, self._wire_all())
        return pane

    # Watches -------------------------------------------------------------------

    def add_watch(self, expression):
        if expression not in self.watches:
            self.watches.append(expression)
            self._watches_changed()

    def remove_watch(self, expression):
        if expression in self.watches:
            self.watches.remove(expression)
            self._watches_changed()

    def _watches_changed(self):
        self._global_prefs.set(WATCHES_PREF, list(self.watches))
        for pane in self.panes:
            pane.refresh_watches()

    # Breakpoints ---------------------------------------------------------------

    def attach_editor(self, editor):
        if getattr(editor, "_debug_markers", None) is None and hasattr(editor, "breakpointClicked"):
            editor._debug_markers = EditorBreakpoints(editor, self.manager)

    def editor_path_changed(self, editor, old_path=None):
        markers = getattr(editor, "_debug_markers", None)
        if old_path and editor_path(editor) and os.path.abspath(old_path) != editor_path(editor):
            self.manager.rename(os.path.abspath(old_path), editor_path(editor))
        if markers is not None:
            markers.redraw()

    def _on_breakpoints_changed(self, path):
        if path == breakpoints.EXCEPTIONS_PATH:
            for pane in self.panes:
                session = pane.session
                if session.is_running():
                    session.set_exception_breakpoints(
                        self.manager.enabled_exceptions(getattr(session, "debug_language", "")))
            return
        wire = [base.wire_breakpoint(bp) for bp in self.manager.enabled_for_path(path)]
        for pane in self.panes:
            if pane.session.is_running():
                pane.session.set_breakpoints(path, wire)

    def _cursor(self):
        editor = self.window._editor()
        path = editor_path(editor)
        if path is None:
            return None, None
        return path, editor.lineFromPosition(editor.currentPos()) + 1

    def toggle_breakpoint(self):
        path, line = self._cursor()
        if path is not None:
            self.manager.cycle(path, line)

    def clear_breakpoints_in_file(self):
        path, _line = self._cursor()
        if path is not None:
            self.manager.clear_path(path)

    def add_or_edit_breakpoint(self):
        path, line = self._cursor()
        bp = self.manager.get(path, line) if path is not None else None
        if bp is not None:
            self.edit_breakpoint(bp)
        else:
            self.new_breakpoint(path or "", line or 1)

    def new_breakpoint(self, path=None, line=None, kind=None):
        if path is None:
            path, line = self._cursor()
        dialog = dialogs.BreakpointDialog(None, path or "", line or 1, languages=LANGUAGES, kind=kind,
                                          parent=self.window)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            if dialog.kind() == breakpoints.EXCEPTION:
                props = dialog.exception_values()
                self.manager.add_exception(props.pop("exception"), **props)
                return
            path, line, props = dialog.values()
            existing = self.manager.get(path, line)
            if existing is not None:
                self.manager.update(existing, **props)
            else:
                self.manager.add(path, line, **props)

    def edit_breakpoint(self, bp):
        dialog = dialogs.BreakpointDialog(bp, languages=LANGUAGES, parent=self.window)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if bp.is_exception:
            self.manager.update(bp, **dialog.exception_values())
            return
        path, line, props = dialog.values()
        if path != bp.path:
            self.manager.remove(bp)
            self.manager.add(path, line, **props)
        else:
            other = self.manager.get(path, line)
            if other is not None and other is not bp:
                self.manager.remove(other)
            self.manager.update(bp, line=line, **props)

    def go_to_breakpoint(self, bp):
        if bp is None or not os.path.isfile(bp.path):
            return
        self.window.open_file(bp.path)
        editor = self.window._editor()
        if editor is not None and editor_path(editor) == bp.path:
            editor.gotoLine(bp.line - 1)
            editor.scrollCaret()
            editor.setFocus()

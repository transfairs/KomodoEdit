"""A window's State Tool integration (Komodo IDE's modules/state
tool.js and button.js): activating the runtime of a project or place
with an activestate.yaml (its variables then apply to every process
qtedit starts, environ.set_activated_environment), the side toolbar
button's menus (scripts, constants, secrets, packages, runtime
updates), editing and running scripts, the install offer, the "add a
runtime to this project?" prompt and the notifications.

The `state` commands run in worker threads; their results come back
through Qt signals (Task) and are handled in the GUI thread.
"""
import os
import shlex
import sys
import threading

from PySide6.QtCore import QFileSystemWatcher, QObject, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QWidget

from qtedit import notify as notify_module
from qtedit.state import tool

CATEGORY = "state"
CATEGORY_LABEL = "State Tool"

# state.properties
ADD_PLATFORM_TITLE = "ActiveState Platform Integration"
ADD_PLATFORM_MSG = ("You can now create a virtual runtime environment for your Komodo Projects.  This stable "
                    "environment increases coding fun and extinguishes dependency hell.  To learn more, please "
                    "click 'Help', below.")
ADD_PLATFORM_HELP = "http://docs.activestate.com/komodo/12/state-integration/"
BTN_ADD_SCRIPT = "Add Script"
BTN_UPDATE_RUNTIME = "Update Runtime"
BTN_MANAGE_PACKAGES = "Manage Packages"
BTN_EDIT_SCRIPT = "Edit Script"
BTN_RUN_SCRIPT = "Run Script: "
BTN_RUN_COMMAND = "Run Command..."
BTN_ADD_CONSTANT = "Add Constant"
BTN_SET_SECRET = "Edit Secrets"
BTN_WHAT_IS_THIS = "What is this?"
BTN_INSTALL = "Install state tool"
BTN_CREATE_PROJECT = "Create project"
BTN_ADD_PROJECT = "Add Runtime"
BTN_REACTIVATE = "Reactivate Runtime"
BTN_WHY_FAILED = "Why did Activation fail?"
BTN_EDIT_FAIL = "Could not edit script '{}'.  Check logs"
BTN_RUN_FAIL = "Could not run script '{}'.  Check logs"
NOT_INSTALLED_PROMPT = "We cannot find the State Tool binary.  Would you like to install it?"
AUTH_BUT = "but you are not authenticated.  Please login."
AUTH_YOUR_YAML = "your 'activestate.yaml'"
AUTH_MESSAGES = {
    "scripts": "Attempting to get scripts from " + AUTH_YOUR_YAML,
    "run": "Attempting to run a script from " + AUTH_YOUR_YAML,
    "set_secret": "Attempting to set a secret in " + AUTH_YOUR_YAML,
    "secrets": "Attempting to get secrets from " + AUTH_YOUR_YAML,
    "get_secret": "Attempting to get a secret from " + AUTH_YOUR_YAML,
    "init": "Attempting to initialize your project",
    "pull": "Attempting to update your project",
    "push": "Attempting to push your project",
    "organizations": "Attempting to get available organizations",
    "user": "Attempting to get available user information",
    "activate": "Attempting to activate " + AUTH_YOUR_YAML,
    "create": "Attempting to create a new project in " + AUTH_YOUR_YAML,
    "jwt": "Attempting to open your project on the ActiveState Platform",
}
# qtedit has no ActiveState account of its own (Komodo passed its API
# key): the State Tool's own login is what counts.
AUTH_HINT = "Click here to log in with the State Tool (`state auth`)."

ACTIVATING = "Downloading and Activating Runtime Environment .."
ACTIVATED = "Runtime Environment Ready!"
ACTIVATION_FAILED = "Activation Failed! Click here for more info."
UPDATE_NONE = "No updates available for your project."
UPDATE_DONE = "Project runtime updated to latest version."
UPDATE_FAILED = "Runtime update Failed! Click here for more info."
SCRIPTS_FAILED = "Could not load scripts from `activestate.yaml`."
NO_PROJECT_URL = "Could not retrieve platform URL from project.  'activestate.yaml' may be corrupt"
NO_JWT = "Could not retrieve authentication information from the State Tool."
EDIT_SCRIPT_NOTE = ("Opening script '{}' in a temporary file. Any changes saved to this file  will be inserted "
                    "into your activestate.yaml. Close the file when you are done editing.")
INSTALLING = "Installing the State Tool .."
INSTALLED = "The State Tool was installed."
INSTALL_FAILED = "State tool install failed."
NOT_INSTALLED = "The State Tool is not installed: click here to install it."

# button.js's YAML sections and the snippets Komodo took from its
# abbreviations ("constants"/"constant", "scripts"/"script").
SNIPPETS = {
    "constants": "constants:\n  - name: [[%tabstop1:NAME]]\n    value: [[%tabstop2:value]]",
    "constant": "  - name: [[%tabstop1:NAME]]\n    value: [[%tabstop2:value]]",
    "scripts": "scripts:\n  - name: [[%tabstop1:name]]\n    language: [[%tabstop2:bash]]\n"
               "    value: [[%tabstop3:echo hello]]",
    "script": "  - name: [[%tabstop1:name]]\n    language: [[%tabstop2:bash]]\n    value: [[%tabstop3:echo hello]]",
}

_registered_category = False


def ensure_category():
    global _registered_category
    if not _registered_category:
        notify_module.register_category(CATEGORY, CATEGORY_LABEL)
        _registered_category = True


def fetch_url(url, timeout=120):
    import urllib.request
    with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310 (the install URL pref)
        return response.read()


class Task(QObject):
    """A function run in a worker thread: output (text as it comes) and
    done (its result) arrive in the GUI thread."""

    output = Signal(str)
    done = Signal(object)
    # From the worker thread to slots of this object (which lives in the
    # GUI thread): queued, then output and done are emitted there.
    _raw_output = Signal(str)
    _raw_done = Signal(object)

    def __init__(self, parent, function, on_done=None, on_output=None):
        super().__init__(parent)
        self.process = tool.Process()
        self._function = function
        self._raw_output.connect(self._deliver_output, Qt.ConnectionType.QueuedConnection)
        self._raw_done.connect(self._deliver_done, Qt.ConnectionType.QueuedConnection)
        if on_done is not None:
            self.done.connect(on_done)
        if on_output is not None:
            self.output.connect(on_output)

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
        return self

    def _emit_output(self, text):
        try:
            self._raw_output.emit(text)
        except RuntimeError:  # the window is gone
            pass

    @Slot(str)
    def _deliver_output(self, text):
        self.output.emit(text)

    @Slot(object)
    def _deliver_done(self, result):
        try:
            self.done.emit(result)
        finally:
            self.deleteLater()

    def _run(self):
        try:
            result = self._function(self)
        except Exception as exc:  # noqa: BLE001  reported like a failed command
            result = tool.Result(-1, "", str(exc))
        try:
            self._raw_done.emit(result)
        except RuntimeError:  # the window is gone
            pass


def editor_launcher(data_dir):
    """EDITOR for `state scripts edit`: a script starting qtedit (which
    hands the file to the qtedit already running), as Komodo pointed it
    at its own komodo binary."""
    folder = os.path.join(data_dir, "state")
    os.makedirs(folder, exist_ok=True)
    package_parent = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if tool.WINDOWS:
        path = os.path.join(folder, "qtedit-editor.cmd")
        text = (f'@set "PYTHONPATH={package_parent};%PYTHONPATH%"\r\n'
                f'@"{sys.executable}" -m qtedit %*\r\n')
    else:
        path = os.path.join(folder, "qtedit-editor")
        text = (f"#!/bin/sh\nPYTHONPATH={shlex.quote(package_parent)}${{PYTHONPATH:+:$PYTHONPATH}}\n"
                f"export PYTHONPATH\nexec {shlex.quote(sys.executable)} -m qtedit \"$@\"\n")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    if not tool.WINDOWS:
        os.chmod(path, 0o755)
    return path


class StateTool(QObject):
    """tool.js and button.js for one window."""

    activation_finished = Signal(bool)  # state_activate_ok / state_activate_fail

    def __init__(self, window):
        super().__init__(window)
        ensure_category()
        self.window = window
        self.active = None  # local.activeProject: the activated directory
        self.activating = None  # the directory being activated
        self.failing = False
        self.scripts = []
        self._ids = 0
        self._tasks = set()
        self._install_offered = set()
        self._installing = False
        self._editing = {}  # script name -> {"task", "editor"}
        self._watcher = QFileSystemWatcher(self)
        self._watcher.fileChanged.connect(lambda _path: self.load_scripts())

    # Settings and places -------------------------------------------------------------

    @staticmethod
    def prefs():
        from qtedit.prefs import get_global_prefs
        return get_global_prefs()

    def _project(self):
        return getattr(self.window, "_project", None)

    def _place(self):
        places = getattr(self.window, "_places", None)
        place = places.place() if places is not None and hasattr(places, "place") else None
        if not place:
            return None
        from qtedit import remotefiles
        return None if remotefiles.is_remote(place) else place

    def project_dir(self):
        """getProjectDir: the current project's directory when it is a State
        Tool project, else the Places directory's activestate.yaml's
        directory; None."""
        project = self._project()
        if project is not None:
            directory = project.base_dir
            if tool.config_file(directory):
                return directory
            return None
        place = self._place()
        config = tool.config_file(place) if place else None
        return os.path.dirname(config) if config else None

    def config_file(self):
        directory = self.project_dir()
        return tool.config_file(directory) if directory else None

    def cwd(self):
        """getPlacesOrProjectDir."""
        project = self._project()
        if project is not None:
            return project.base_dir
        return self._place() or os.path.expanduser("~")

    def installed(self):
        return tool.installed(self.prefs())

    # Running `state` -------------------------------------------------------------------

    def start(self, args, on_done, cwd=None, on_output=None, env=None):
        """runSh in a worker thread: on_done(Result) in the GUI thread."""
        prefs = self.prefs()
        cwd = cwd or self.cwd()

        def work(task):
            return tool.run(args, cwd=cwd, prefs=prefs, env=env, on_output=task._emit_output, process=task.process)
        return self.start_function(work, on_done, on_output)

    def start_function(self, function, on_done, on_output=None):
        task = Task(self, function, on_output=on_output)
        self._tasks.add(task)

        def finished(result, t=task):
            self._tasks.discard(t)
            if on_done is not None:
                on_done(result)
        task.done.connect(finished)
        return task.start()

    def wait_idle(self, timeout_ms=20000):
        """Tests: until the running commands are done."""
        from PySide6.QtCore import QDeadlineTimer
        from PySide6.QtWidgets import QApplication
        deadline = QDeadlineTimer(timeout_ms)
        while self._tasks and not deadline.hasExpired():
            QApplication.processEvents()
            threading.Event().wait(0.01)
        return not self._tasks

    # Notifications ---------------------------------------------------------------------

    def next_id(self, prefix):
        self._ids += 1
        return f"{prefix}{self._ids}"

    def notify(self, message, id=None, priority="info", details=None, duration=None, command=None):
        """notify.send in the "state" category; details go to the
        Notifications widget's entry."""
        notifier = getattr(self.window, "notifier", None)
        if notifier is None:
            return
        notifier.send(message, CATEGORY, id=id, priority=priority, duration=duration, command=command)
        if details is not None and id is not None:
            item = notify_module.notifications().find(id)
            if item is not None:
                notify_module.notifications().update(item, details=tool.filter_ansi(details))

    def focus_notifications(self):
        """focusNotification: the Notifications widget, shown."""
        from qtedit import notifications_pane
        if hasattr(self.window, "toggle_tab"):
            self.window.toggle_tab(notifications_pane.WIDGET_ID, False)

    def report_failure(self, what, result, message=None, id=None):
        """A failed command: Komodo's message, and when the Platform wants a
        login, that it is the State Tool's own `state auth` that counts.
        Returns whether it was a login problem."""
        text = (result.stderr or "") + "\n" + (result.stdout or "")
        if result.code == -1 and not self.installed():
            self.offer_install_notification()
            return False
        if tool.unauthenticated(text):
            self.notify(f"{AUTH_MESSAGES.get(what, 'Attempting to use the State Tool')} {AUTH_BUT} {AUTH_HINT}",
                        id=id or self.next_id("state-auth-"), priority="warning", details=text.strip(),
                        command=self.login)
            return True
        if message:
            self.notify(message, id=id or self.next_id("state-error-"), priority="error", details=text.strip(),
                        command=self.focus_notifications)
        return False

    def login(self):
        """`state auth` in a terminal: the State Tool asks for the user's
        own credentials."""
        self.run_in_terminal(["auth"])

    def run_in_terminal(self, args):
        """runExternal: the command in a new console (interactive)."""
        runner = getattr(self.window, "_runner", None)
        if runner is None:
            return False
        from qtedit import run
        program = tool.resolved_binary(self.prefs()) or tool.binary(self.prefs())
        words = ['"' + program + '"'] + [shlex.quote(a) if not tool.WINDOWS else (f'"{a}"' if " " in a else a)
                                         for a in args]
        command = " ".join(words).replace("%", "%%")  # no interpolation of the arguments
        env = "\n".join(f"{k}={v}" for k, v in tool.env_overrides(self.prefs()).items())
        return bool(runner.command(command, cwd=self.cwd(), env=env, runIn=run.NEW_CONSOLE))

    # Install ---------------------------------------------------------------------------

    def offer_install_notification(self, key=None):
        """A notification offering the install, once per session and place."""
        key = key or self.cwd()
        if key in self._install_offered or self._installing:
            return
        self._install_offered.add(key)
        self.notify(NOT_INSTALLED, id="state-not-installed", priority="warning", command=self.offer_install)

    def offer_install(self, ask=None, callback=None):
        """tool_prompt_not_installed, then the install (callback once it is
        installed)."""
        from qtedit.dialogs import yes_no
        answer = (ask or (lambda: yes_no(self.prefs(), NOT_INSTALLED_PROMPT, title="State Tool",
                                         parent=self.window)))()
        if answer == "Yes":
            self.install(callback)
            return True
        return False

    def install(self, callback=None, fetch=None):
        """install: the installer from the state.install.url pref, run in a
        worker thread; the binary it put in qtedit's profile becomes the
        statetoolDefaultbinary pref."""
        if self._installing:
            return None
        from qtedit import troubleshooting
        prefs = self.prefs()
        url = prefs.get(tool.INSTALL_URL_PREF, "") or tool.DEFAULT_PREFS[tool.INSTALL_URL_PREF]
        profile = troubleshooting.data_dir()
        fetch = fetch or fetch_url
        output = []
        self._installing = True
        self.notify(INSTALLING, id="state-install", priority="info")

        def work(task):
            try:
                path = tool.install(url, profile, fetch, on_output=task._emit_output, prefs=prefs)
            except Exception as exc:  # noqa: BLE001  download or installer failure
                return tool.Result(1, "", str(exc))
            return tool.Result(0, path, "")

        def done(result):
            self._installing = False
            if result.ok:
                prefs.set(tool.PREF, result.stdout)
                self.notify(INSTALLED, id="state-install", priority="info", duration=5000)
                if callback is not None:
                    callback()
                self.refresh()
            else:
                self.notify(INSTALL_FAILED, id="state-install", priority="error",
                            details=result.stderr + "\n" + "".join(output), command=self.focus_notifications)
        return self.start_function(work, done, output.append)

    # Activation ------------------------------------------------------------------------

    def activated(self):
        return self.active is not None and self.active == self.project_dir()

    def activate(self, path, on_done=None):
        """activate: `state activate --path=<path>`; its variables apply to
        the processes qtedit starts. Nothing while one is running or the
        path is the active one."""
        if not path or self.activating == path or (self.active == path and self.activated()):
            return False
        if not self.installed():
            self.offer_install_notification(path)
            return False
        self.activating = path
        id = self.next_id("state-activate")
        self.notify(ACTIVATING, id=id, priority="info", duration=100000, details="",
                    command=self.focus_notifications)
        output = []

        def on_output(text):
            output.append(text)
            item = notify_module.notifications().find(id)
            if item is not None:
                notify_module.notifications().update(item, details="".join(output))

        def done(result):
            if self.activating != path:  # deactivated meanwhile
                return
            self.activating = None
            env = tool.activated_environment(result.stdout) if result.ok else None
            if env is None:
                if result.ok:
                    details = "Could not read the activated environment. Output: " + result.stdout
                else:
                    details = result.stderr or result.stdout
                self.failing = True
                self.notify(ACTIVATION_FAILED, id=id, priority="error", details=details,
                            command=self.focus_notifications)
                if not result.ok:
                    self.report_failure("activate", result)
                self.activation_finished.emit(False)
                self._buttons_changed()
                if on_done is not None:
                    on_done(False)
                return
            from qtedit import environ
            environ.set_activated_environment({k: v for k, v in env.items()
                                               if "ACTIVESTATE_ACTIVATED" not in k})
            self.active = path
            self.failing = False
            self.notify(ACTIVATED, id=id, priority="info", duration=5000, details="",
                        command=self.focus_notifications)
            self.activation_finished.emit(True)
            self._buttons_changed()
            if on_done is not None:
                on_done(True)
        self.start(tool.activate_args(path), done, cwd=path, on_output=on_output)
        return True

    def deactivate(self):
        """deactivate: the runtime's variables no longer apply."""
        from qtedit import environ
        self.active = None
        self.activating = None
        environ.set_activated_environment(None)
        self._buttons_changed()

    def reactivate(self):
        self.deactivate()
        directory = self.project_dir()
        if directory:
            self.activate(directory)

    def refresh(self):
        """The project or place changed: activate its runtime (another one
        than the active one), or none; the scripts and the file watch
        follow."""
        directory = self.project_dir()
        if not directory:
            if self.active or self.activating:
                self.deactivate()
        elif directory != self.active and directory != self.activating:
            if self.active or self.activating:
                self.deactivate()
            self.activate(directory)
        self._watch_config()
        self.load_scripts()
        self._buttons_changed()

    def project_opened(self):
        """project_opened: activate (always again), the scripts, and offer
        a runtime for a project that has none."""
        if self.project_dir():
            self.reactivate()
        self.refresh()
        QTimer.singleShot(0, self, self.prompt_add_platform)

    def project_closing(self, project):
        """projectManager.closeProject: a State Tool project's runtime goes."""
        if tool.is_project(project.base_dir):
            self.deactivate()

    def _watch_config(self):
        files = self._watcher.files()
        if files:
            self._watcher.removePaths(files)
        config = self.config_file()
        if config:
            self._watcher.addPath(config)

    def _buttons_changed(self):
        """The State Tool button's look follows at once (not at the next
        poll); its widgets stay, unlike a registration change."""
        from qtedit import toolbar
        if isinstance(self.window, QWidget):
            for bar in self.window.findChildren(toolbar.KomodoToolbar):
                bar.update_states()

    # The "add a runtime?" prompt --------------------------------------------------------

    def prompt_add_platform(self, ask=None):
        """onProjectOpenedHandler_promptCreate: a project without an
        activestate.yaml whose files are Python or Perl: offer the
        platform wizard (not again with "Don't ask me again")."""
        project = self._project()
        if project is None or not self.installed():
            return None
        if os.path.exists(os.path.join(project.base_dir, "activestate.yaml")):
            return None
        language = tool.detect_language(project.base_dir)
        if not language:
            return None
        if ask is None:
            from qtedit.dialogs import custom_buttons

            def ask():
                return custom_buttons(self.prefs(), ADD_PLATFORM_MSG, ["Add", "Cancel", "Help"], response="Add",
                                      title=ADD_PLATFORM_TITLE, do_not_ask_pref=tool.ADD_PLATFORM_DONOTASK,
                                      parent=self.window)
        answer = ask()
        if answer == "Help":
            QDesktopServices.openUrl(QUrl(ADD_PLATFORM_HELP))
        elif answer == "Add":
            name = os.path.splitext(os.path.basename(project.path))[0]
            return self.open_wizard(language=language, name=name, path=project.base_dir)
        return None

    def create_project(self, path):
        """createProject: the platform wizard with the language detected."""
        return self.open_wizard(language=tool.detect_language(path), path=path)

    def open_wizard(self, language=None, name=None, path=None, show=True):
        from qtedit.state.platform_wizard import PlatformWizard
        wizard = PlatformWizard(self.window, language=language, name=name, path=path)
        if show:
            wizard.show()
        return wizard

    # Scripts ------------------------------------------------------------------------------

    def load_scripts(self, on_done=None):
        """getScripts: the activestate.yaml's scripts for the menus."""
        directory = self.project_dir()
        if not directory:
            self.scripts = []
            return False
        if not self.installed():
            return False

        def done(result):
            if result.ok:
                data = tool.load_json(result.stdout)
                if data is None:
                    self.notify(SCRIPTS_FAILED, priority="error", id="state-scripts")
                else:
                    self.scripts = tool.scripts_from(data)
            else:
                self.report_failure("scripts", result, SCRIPTS_FAILED, id="state-scripts")
            if on_done is not None:
                on_done(result)
        self.start(tool.SCRIPTS, done, cwd=directory)
        return True

    def run_script(self, name, args=()):
        """runScript: `state run <name>` in a terminal."""
        if not self.run_in_terminal(tool.run_script_args(name, args)):
            self.notify(BTN_RUN_FAIL.format(name), priority="error")
            return False
        return True

    def edit_script(self, name, confirm=None):
        """editScript: `state scripts edit <name>` with qtedit as its EDITOR;
        the script opens in a temporary file, saving puts it into the
        activestate.yaml, closing it ends the edit."""
        from qtedit import troubleshooting
        directory = self.project_dir() or self.cwd()
        env = {"EDITOR": editor_launcher(troubleshooting.data_dir()), "ACTIVESTATE_NONINTERACTIVE": "true"}
        entry = {"editor": None}

        def done(result):
            self._editing.pop(name, None)
            if not result.ok:
                self.report_failure("scripts", result, BTN_EDIT_FAIL.format(name) + ": "
                                    + (result.stderr or result.stdout).strip())
        entry["task"] = self.start(tool.edit_script_args(name), done, cwd=directory, env=env)
        self._editing[name] = entry
        if confirm is None:
            from qtedit.dialogs import custom_buttons

            def confirm():
                custom_buttons(self.prefs(), EDIT_SCRIPT_NOTE.format(name), ["OK", "Close"], response="OK",
                               do_not_ask_pref=tool.EDIT_SCRIPT_DONOTASK, parent=self.window)
        # A moment later, so the file opens before the note.
        QTimer.singleShot(1000, self, confirm)
        return entry["task"]

    def view_opened(self, editor):
        """The temporary file of a script being edited opened: closing it
        ends that edit."""
        path = getattr(editor, "filepath", None) or ""
        for name, entry in self._editing.items():
            if entry.get("editor") is None and name in os.path.basename(path):
                entry["editor"] = editor
                return

    def view_closed(self, editor):
        for name, entry in list(self._editing.items()):
            if entry.get("editor") is editor:
                entry["task"].process.kill()
                self._editing.pop(name, None)

    # YAML snippets ------------------------------------------------------------------------

    def add_constant(self):
        return self._add_entry("constants:")

    def add_script(self):
        return self._add_entry("scripts:")

    def _add_entry(self, section):
        """openASYaml + insertSnippet: the activestate.yaml opened, an entry
        added below its section (or the section at the end)."""
        config = self.config_file()
        if not config or not hasattr(self.window, "open_file"):
            return False
        self.window.open_file(config)
        editor = self.window._editor() if hasattr(self.window, "_editor") else None
        if editor is None or not _same_file(getattr(editor, "filepath", None), config):
            return False
        insert_snippet(editor, section, self.prefs(), self._project())
        return True

    # Packages, runtime, secrets ----------------------------------------------------------

    def manage_project_url(self, open_url=None):
        """manageProjectURL: the project's page on the Platform, logged in
        with the State Tool's JWT."""
        open_url = open_url or (lambda url: QDesktopServices.openUrl(QUrl(url)))
        config = self.config_file()
        project = tool.project_url(config) if config else None
        if not project:
            self.notify(NO_PROJECT_URL, priority="warning")
            return False

        def done(result):
            jwt = tool.jwt_from(result.stdout) if result.ok else ""
            if not jwt:
                if not self.report_failure("jwt", result):
                    self.notify(NO_JWT + " " + AUTH_HINT, priority="warning", command=self.login,
                                id=self.next_id("state-jwt-"), details=(result.stderr or result.stdout))
                return
            api = _pref(self.prefs(), "platform.api.url")
            open_url(tool.manage_url(api, jwt, project))
        self.start(tool.JWT, done, cwd=self.project_dir())
        return True

    def pull(self, directory, on_done=None):
        """pull: `state pull`, with a notification of what changed."""
        id = self.next_id("state-pull-")

        def done(result):
            if result.ok:
                data = tool.load_json(result.stdout)
                changed = tool.pull_changed(data)
                self.notify(UPDATE_DONE if changed else UPDATE_NONE, id=id, priority="info", duration=10000,
                            command=self.focus_notifications)
                if on_done is not None:
                    on_done(changed)
            else:
                self.notify(UPDATE_FAILED, id=id, priority="error", duration=10000,
                            details=result.stderr or result.stdout, command=self.focus_notifications)
                self.report_failure("pull", result)
        self.start(tool.PULL, done, cwd=directory)

    def update_runtime(self):
        """updateRuntime: pull, and activate again when the runtime changed."""
        directory = self.project_dir()
        if not directory:
            return False

        def done(changed):
            if changed:
                self.deactivate()
                self.activate(directory)
        self.pull(directory, done)
        return True

    def open_secrets(self, show=True):
        from qtedit.state.secrets_dialog import SecretsDialog
        dialog = SecretsDialog(self, self.window)
        if show:
            dialog.show()
        return dialog

    def open_docs(self):
        """What is this?: the State Tool's documentation, then the button
        no longer marked new."""
        prefs = self.prefs()
        QDesktopServices.openUrl(QUrl(_pref(prefs, "platform.doc.site") + _pref(prefs, "state.doc.site.path")))
        prefs.set(tool.SEEN_PREF, True)
        self._buttons_changed()

    def show_shell_scope(self):
        """commando.showSubscope("scope-shell", "state")."""
        from qtedit.shell_scope import common
        common.show_subscope(self.window, "state")

    # The button's menus ------------------------------------------------------------------

    def button_enabled(self):
        return (not self.prefs().get(tool.SEEN_PREF, False)) or bool(self.project_dir())

    def button_state(self):
        """The blue dot ("*") until "What is this?", "!" after a failed
        activation."""
        if not self.prefs().get(tool.SEEN_PREF, False):
            return "*", "info"
        if self.failing:
            return "!", "error"
        return None

    def menu_items(self):
        """updateMenu."""
        items = []
        if not self.prefs().get(tool.SEEN_PREF, False):
            items += [{"label": BTN_WHAT_IS_THIS, "command": self.open_docs}, None]
        if self.failing:
            items += [{"label": BTN_REACTIVATE, "command": self.reactivate},
                      {"label": BTN_WHY_FAILED, "command": self.focus_notifications}, None]
        items += [{"label": BTN_RUN_COMMAND, "command": self.show_shell_scope}, None]
        if not self.installed():
            items.append({"label": BTN_INSTALL, "command": self.install})
        if not self.project_dir():
            self.scripts = []
            items += self.initialize_items()
        else:
            items += self.project_items()
        return items

    def initialize_items(self):
        """initMenu: Add Runtime to the open project, else the project
        wizard."""
        project = self._project()

        def command():
            if self._project() is not None:
                self.create_project(self._place() or self._project().base_dir)
            else:
                commands = getattr(self.window, "_commands", {}) or {}
                wizard = commands.get("cmd_openProjectwizard")
                if wizard is not None:
                    wizard.run()
        return [{"label": BTN_ADD_PROJECT if project is not None else BTN_CREATE_PROJECT,
                 "command": lambda: QTimer.singleShot(0, self, command)}]

    def project_items(self):
        """projectMenu."""
        items = [{"label": BTN_MANAGE_PACKAGES, "command": self.manage_project_url},
                 {"label": BTN_UPDATE_RUNTIME, "command": self.update_runtime},
                 None,
                 {"label": BTN_ADD_CONSTANT, "command": self.add_constant},
                 {"label": BTN_ADD_SCRIPT, "command": self.add_script},
                 None]
        if self.scripts:
            items.append({"label": BTN_EDIT_SCRIPT, "items": [
                {"label": s["name"], "command": lambda n=s["name"]: self.edit_script(n)} for s in self.scripts]})
        items.append({"label": BTN_SET_SECRET, "command": self.open_secrets})
        if self.scripts:
            items.append(None)
            for script in self.scripts:
                items.append({"label": BTN_RUN_SCRIPT + script["name"], "tooltip": script.get("description") or None,
                              "command": lambda n=script["name"]: self.run_script(n)})
            items.append(None)
        return items


def _pref(prefs, name):
    return prefs.get(name, "") or tool.DEFAULT_PREFS.get(name, "")


def _same_file(a, b):
    try:
        return bool(a) and os.path.samefile(a, b)
    except OSError:
        return False


def section_line(text, section):
    """getCorrectPos: the line that is the section ("scripts:") alone, or
    None."""
    import re
    for number, line in enumerate(text.split("\n")):
        if re.match("^" + re.escape(section) + r"\s*$", line):
            return number
    return None


def insert_snippet(editor, section, prefs=None, project=None):
    """insertSnippet: below the section's line the entry snippet, else at
    the end of the document the section with an entry."""
    from qtedit import snippets
    name = section.rstrip(":")
    text = editor.getText()
    line = section_line(text, section)
    if line is None:
        editor.gotoPos(editor.length())
        if text and not text.endswith("\n"):
            editor.newLine()
        snippet_name = name
    else:
        editor.gotoPos(editor.lineEndPosition(line))
        editor.newLine()
        # newLine indents like the line before: the entry brings its own.
        start = editor.positionFromLine(editor.lineFromPosition(editor.currentPos()))
        editor.setSel(start, editor.currentPos())
        editor.replaceSel("")
        snippet_name = name[:-1]
    snippet = snippets.Snippet(name=snippet_name, value=SNIPPETS[snippet_name])
    return snippets.insert(editor, snippet, prefs=prefs, project=project)

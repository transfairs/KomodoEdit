"""Komodo IDE's projectCreator.js (window.creator): the steps that
create a project, shown as they run on the wizard's last page (the
output log, a progress bar, the error, Retry).

The steps, in order and each only when wanted: createDir, initRepo
(git or Mercurial), checkout (clone), useTemplate (a folder template),
fork and init (an ActiveState Platform runtime: `state fork` of the
language's Komodo project under a free name, `state init`, `state
pull`), runCommand (the framework's command, in a shell) and
createProject (the .komodoproject with its language, framework and
source code control prefs). They run one after another in a worker
thread; a failed step stays first in the list, so Retry starts again
there.
"""
import os
import re
import subprocess
import threading
from dataclasses import dataclass, field
from typing import Optional

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (QGroupBox, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from qtedit.projectwizard import defaults

ALL_DONE = "All done!"
RETRY = "Retry"
FORK_ATTEMPTS = 100  # names tried with a suffix before giving up
ERROR_STYLE = "color: #d32f2f;"
HELP_STYLE = "color: #2e7d32;"


@dataclass
class Spec:
    """What the wizard's fields say (the creator read them from elems)."""
    name: str = ""
    directory: str = ""
    language: str = ""
    framework: str = ""
    scc: str = ""  # a backend's name, "" for none
    init_repo: bool = False
    repo_url: str = ""  # only when cloning (the field enabled)
    template: Optional[dict] = None  # {"name", "url"} of a folder template
    add_runtime: bool = False
    organization: str = ""
    private: bool = False
    run_command: str = ""
    create_project_file: bool = True
    existing_project: str = ""  # the .komodoproject the platform wizard adds a runtime to
    prefs: object = None  # the global PrefSet (the steps read prefs in the worker)
    fetch: object = None  # url -> bytes, for a folder template's ZIP
    platform_projects: dict = field(default_factory=lambda: dict(defaults.PLATFORM_PROJECTS))


def sanitize_project_name(name):
    """sanitizeProjectName: runs of other characters become "-"."""
    return re.sub(r"^-", "", re.sub(r"-$", "", re.sub(r"[^.A-Za-z0-9]+", "-", name or "")))


def platform_project_name(name):
    return "komodo-" + sanitize_project_name(name)


def project_file_path(spec):
    return os.path.join(spec.directory.strip(), sanitize_project_name(spec.name) + ".komodoproject")


def actions_for(spec):
    """getActions."""
    actions = ["createDir"]
    if spec.scc and spec.init_repo:
        actions.append("initRepo")
    if spec.scc and spec.repo_url.strip():
        actions.append("checkout")
    if spec.template:
        actions.append("useTemplate")
    if spec.add_runtime:
        actions += ["fork", "init"]
    if spec.run_command.strip():
        actions.append("runCommand")
    if spec.create_project_file:
        actions.append("createProject")
    return actions


def command_with_name(command, name):
    """The frameworks' "%name%" (Django's startproject): the project's name
    as an identifier."""
    if "%name%" not in command:
        return command
    identifier = re.sub(r"\W+", "_", name or "").strip("_") or "project"
    if identifier[0].isdigit():
        identifier = "_" + identifier
    return command.replace("%name%", identifier)


class ActionError(Exception):
    """printError: the message and, optionally, help."""

    def __init__(self, message, help_text=None):
        super().__init__(message)
        self.help = help_text


class _IO:
    """printStep and printOutput for a step running in the worker."""

    def __init__(self, emit):
        self._emit = emit

    def step(self, text, eol=True):
        self._emit(text, eol, False, True)

    def out(self, text, eol=True, indent=False):
        self._emit(text, eol, indent, False)

    def lines(self, text):
        """A tool's output, line by line, indented."""
        for line in (text or "").splitlines():
            if line.strip():
                self.out(line, True, True)


# The steps (run in the worker) ------------------------------------------------------------


def _backend(spec):
    from qtedit import scc_ui
    from qtedit.scc_backends import base
    scc_ui.register_backends()
    backend = base.backend(spec.scc)
    if backend is None:
        raise ActionError("Source Code Control component could not be accessed")
    return backend


def create_dir(spec, ctx, io):
    path = spec.directory.strip()
    if os.path.isdir(path):
        return
    io.step(f"Creating directory {path} .. ", False)
    try:
        os.makedirs(path, exist_ok=True)
    except OSError as exc:
        raise ActionError(f"Could not create directory {path}: {exc}") from exc
    io.out("Done")


def init_repo(spec, ctx, io):
    from qtedit.scc_backends import base
    io.step("Initializing Repository ..")
    if spec.scc not in ("git", "hg"):
        raise ActionError("Invalid SCC selected for initRepo: " + spec.scc)
    backend = _backend(spec)
    try:
        backend.init_repo(spec.directory, "-y" if spec.scc == "hg" else "",
                          on_output=lambda text: io.lines(text))
    except base.SCCError as exc:
        raise ActionError(str(exc)) from exc
    io.out("Done", True, True)


def checkout(spec, ctx, io):
    from qtedit.scc_backends import base
    url, target = spec.repo_url.strip(), spec.directory.strip()
    io.step(f"Checking out {url} to {target}..")
    backend = _backend(spec)
    try:
        backend.checkout(url, target, on_output=lambda text: io.lines(text))
    except base.SCCError as exc:
        raise ActionError(f"Checkout failed: {exc}") from exc
    io.out("Done", True, True)


def use_template(spec, ctx, io):
    from qtedit import folder_templates
    template = spec.template
    io.step(f"Using template: {template['name']}")
    fetch = spec.fetch or _fetch
    try:
        folder_templates.use(template["url"], spec.directory.strip(), fetch)
    except folder_templates.TemplateError as exc:
        raise ActionError(str(exc)) from exc
    io.out("Done", True, True)


def _fetch(url):
    import urllib.request
    with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 (a folder template's URL)
        return response.read()


def fork(spec, ctx, io):
    """fork: the language's Komodo project forked as komodo-<name>, with
    -1, -2, ... while the name is taken."""
    from qtedit.state import tool
    name = ctx.get("project_name")
    if not name or name == "komodo-":
        raise ActionError("Bad Project name: " + (name or ""))
    if not spec.organization:
        raise ActionError("Bad Project organization: " + spec.organization)
    project = spec.platform_projects.get(spec.language, {}).get("project")
    if not project:
        raise ActionError(f"The ActiveState Platform has no runtime for {spec.language or 'no language'}")
    io.step(f"Creating Platform project '{spec.organization}/{name}'...")
    for attempt in range(FORK_ATTEMPTS):
        candidate = name + (f"-{attempt}" if attempt else "")
        result = tool.run(tool.fork_args(project, candidate, spec.organization, spec.private),
                          cwd=spec.directory or None, prefs=spec.prefs)
        if result.ok:
            ctx["project_name"] = candidate
            io.out("Done", True, True)
            return
        if not tool.fork_name_taken(result.stdout, result.stderr):
            raise ActionError(_failure(result))
    raise ActionError(f"No free project name found for '{spec.organization}/{name}'")


def _failure(result):
    from qtedit.state import tool
    text = (result.stdout + result.stderr).strip()
    if tool.unauthenticated(text):
        text += ("\nThe State Tool is not logged in to the ActiveState Platform: run `state auth` "
                 "(qtedit uses the State Tool's own login).")
    return text or f"The State Tool exited with code {result.code}"


def init(spec, ctx, io):
    """init: `state init`, then `state pull` in the project's directory."""
    from qtedit.state import tool
    name = ctx.get("project_name")
    if not name:
        raise ActionError("Please enter a project name")
    if not spec.organization:
        raise ActionError("Bad Project organization: " + spec.organization)
    language = "Python2" if spec.language == "Python" else spec.language
    directory = spec.directory.strip()
    io.step(f"Initializing project '{spec.organization}/{name}'...")
    result = tool.run(tool.init_args(spec.organization, name, language, directory), cwd=directory, prefs=spec.prefs)
    if not result.ok:
        raise ActionError(_failure(result))
    result = tool.run(tool.PULL, cwd=directory, prefs=spec.prefs)
    if not result.ok:
        raise ActionError(_failure(result))
    io.out("Done", True, True)


def run_command(spec, ctx, io):
    """runCommand: in a shell in the project's directory; output as it
    comes; a failing command stops the creation."""
    from qtedit import environ
    command = command_with_name(spec.run_command.strip(), spec.name)
    io.step(f'Running Command "{command}" ..')
    env = environ.user_environment(spec.prefs)
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        process = subprocess.Popen(command, shell=True, cwd=spec.directory.strip(), env=env,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except OSError as exc:
        raise ActionError(str(exc)) from exc
    for raw in iter(process.stdout.readline, b""):
        io.lines(raw.decode("utf-8", "replace"))
    process.stdout.close()
    code = process.wait()
    if code != 0:
        raise ActionError(f'The command "{command}" exited with code {code}')
    io.out("Done", True, True)


def create_project(spec, ctx, io):
    """createProject: the .komodoproject, with projectLanguage,
    projectFramework and projectSccComponent."""
    from qtedit.projects import model
    io.step("Creating Project file ..", False)
    path = project_file_path(spec)
    try:
        if os.path.exists(path):
            project = model.load_project(path)
        else:
            project = model.create_project(path, os.path.splitext(os.path.basename(path))[0])
        if spec.language:
            model.set_project_pref(project, "projectLanguage", spec.language)
        if spec.framework:
            model.set_project_pref(project, "projectFramework", spec.framework)
        if spec.scc:
            model.set_project_pref(project, "projectSccComponent", spec.scc)
        model.save_project(project)
    except (OSError, ValueError) as exc:
        raise ActionError(f"Could not create the project file {path}: {exc}") from exc
    ctx["project_path"] = path
    io.out("Done", True)


ACTIONS = {"createDir": create_dir, "initRepo": init_repo, "checkout": checkout, "useTemplate": use_template,
           "fork": fork, "init": init, "runCommand": run_command, "createProject": create_project}


# The page ----------------------------------------------------------------------------------


class CreatePage(QWidget):
    """The wizard's "Create Project" page: the header, the output, the
    progress, the error and help, Retry."""

    def __init__(self, title="Creating Project", parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        summary = QGroupBox()
        box = QVBoxLayout(summary)
        self.header = QLabel("")
        self.header.setObjectName("pathHeader")
        self.header.setWordWrap(True)
        box.addWidget(self.header)
        layout.addWidget(summary)
        group = QGroupBox(title)
        box = QVBoxLayout(group)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setObjectName("output")
        self.output.setMinimumHeight(self.fontMetrics().lineSpacing() * 15)
        box.addWidget(self.output, 1)
        box.addSpacing(8)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(True)
        self.progress.hide()
        box.addWidget(self.progress)
        self.error = QLabel("")
        self.error.setObjectName("error")
        self.error.setWordWrap(True)
        self.error.setStyleSheet(ERROR_STYLE)
        self.error.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.error.hide()
        box.addWidget(self.error)
        row = QHBoxLayout()
        self.help = QLabel("")
        self.help.setWordWrap(True)
        self.help.setStyleSheet(HELP_STYLE)
        self.help.hide()
        self.help.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        row.addWidget(self.help, 1)
        self.retry_button = QPushButton(RETRY)
        self.retry_button.hide()
        row.addStretch(0)
        row.addWidget(self.retry_button)
        box.addLayout(row)
        layout.addWidget(group, 1)

    def print_output(self, text, eol=True, indent=False):
        """printOutput: trimmed, indented with " .. " for a tool's output."""
        bar = self.output.verticalScrollBar()
        at_bottom = bar.value() == bar.maximum()
        text = (text or "").strip()
        if indent:
            text = " .. " + text.replace("\n", "\n .. ")
        cursor = self.output.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text + ("\n" if eol else " "))
        if at_bottom:
            bar.setValue(bar.maximum())

    def print_step(self, text, eol=True):
        if text.strip():
            self.progress.setFormat(text.strip())
        self.print_output(text, eol, False)

    def show_error(self, message, help_text=None):
        self.error.setText(f"Error occurred: {message}")
        self.error.show()
        if help_text:
            self.help.setText(f"Help: {help_text}")
            self.help.show()

    def text(self):
        return self.output.toPlainText()


class _Worker(QObject):
    printed = Signal(str, bool, bool, bool)  # text, eol, indent, step
    finished = Signal(str, object)  # the action, None or the ActionError


class Creator(QObject):
    """window.creator: runs the remaining actions on the page.
    started/finished tell the wizard to lock and unlock its buttons;
    finished(ok)."""

    started = Signal()
    finished = Signal(bool)

    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page = page
        self.spec = None
        self.actions = []
        self.done = set()
        self.ctx = {}
        self.running = False
        self.error = None
        self.page.retry_button.clicked.connect(self.retry)

    def start(self, spec, actions=None):
        """The page was shown: the actions for these fields (but the ones
        that already succeeded)."""
        self.spec = spec
        wanted = actions if actions is not None else actions_for(spec)
        self.actions = [a for a in wanted if a not in self.done]
        if "project_name" not in self.ctx or not self.done & {"fork"}:
            self.ctx["project_name"] = platform_project_name(spec.name)
        self._run()

    def retry(self):
        """Retry: what's left of the actions, from the one that failed."""
        if self.running or self.spec is None:
            return
        self._run()

    def _run(self):
        self.running = True
        self.error = None
        page = self.page
        page.retry_button.hide()
        page.error.hide()
        page.help.hide()
        page.progress.show()
        self.started.emit()
        self._next()

    def _next(self):
        if self.error is not None or not self.actions:
            self._finalize()
            return
        name = self.actions[0]
        worker = _Worker(self)
        # Emitted in the worker thread: queued to this object's (the GUI) thread.
        worker.printed.connect(self._printed, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(self._action_finished, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(worker.deleteLater, Qt.ConnectionType.QueuedConnection)
        spec, ctx = self.spec, self.ctx

        def work():
            io = _IO(lambda *args: _safe_emit(worker.printed, *args))
            error = None
            try:
                ACTIONS[name](spec, ctx, io)
            except ActionError as exc:
                error = exc
            except Exception as exc:  # noqa: BLE001  an unexpected failure is the step's error
                error = ActionError(f"{type(exc).__name__}: {exc}")
            _safe_emit(worker.finished, name, error)
        threading.Thread(target=work, daemon=True).start()

    def _printed(self, text, eol, indent, step):
        if step:
            self.page.print_step(text, eol)
        else:
            self.page.print_output(text, eol, indent)

    def _action_finished(self, name, error):
        if error is not None:
            self.error = error
            self.page.show_error(str(error), error.help)
        else:
            self.done.add(name)
            if self.actions and self.actions[0] == name:
                self.actions.pop(0)
        self._next()

    def _finalize(self):
        page = self.page
        failed = self.error is not None
        if not failed:
            self.actions = []
        page.print_step("")
        page.print_step("" if failed else ALL_DONE)
        page.progress.hide()
        page.retry_button.setVisible(failed)
        self.running = False
        self.finished.emit(not failed)

    @property
    def project_path(self):
        return self.ctx.get("project_path") or (self.spec.existing_project if self.spec else "")

    def wait(self, timeout_ms=60000):
        """Tests: until the actions are done."""
        from PySide6.QtCore import QDeadlineTimer
        from PySide6.QtWidgets import QApplication
        deadline = QDeadlineTimer(timeout_ms)
        while self.running and not deadline.hasExpired():
            QApplication.processEvents()
            threading.Event().wait(0.01)
        QApplication.processEvents()
        return not self.running


def _safe_emit(signal, *args):
    try:
        signal.emit(*args)
    except RuntimeError:  # the wizard is gone
        pass

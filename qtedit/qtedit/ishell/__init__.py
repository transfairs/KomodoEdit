"""Komodo IDE's Interactive Shell (debugger/debugger.js ko.dbg.invocation
interactiveShell, pref-ishell.xul): a shell for Python, Python3, Perl,
Ruby or Tcl in a bottom pane tab.

Komodo ran it as a DBGP session in "interactive" mode, on its own
debugger clients. qtedit has no such clients (its debugger speaks DAP and
Xdebug), so a small driver per language (drivers/) reads source lines on
stdin, runs each complete chunk and asks for the next line with a prompt
marker on stdout: STX "ISHELL" US <1: more input needed> US <prompt> ETX.
Everything else on stdout and stderr is the program's output, and a line
typed while a chunk runs is the program's stdin.
"""

import os
import signal
import sys
from dataclasses import dataclass

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, Signal

from qtedit import keybindings

DRIVER_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "drivers")

# pref-ishell.xul and debugger.js
DEFAULT_LANGUAGE_PREF = "interactiveShellDefaultLanguage"
CLOSE_ON_END_PREF = "interactiveShellCloseOnEnd"
CONFIRM_CLOSE_PREF = "donotask_interactiveshell_confirm_close"
CONFIRM_CLOSE_ACTION_PREF = "donotask_action_interactiveshell_confirm_close"
CWD_TYPE_PREF = "ishell_cwd_type"
CWD_SPECIFIC_PREF = "ishell_cwd_specific"
CWD_TYPES = ("project", "file", "specific")

READY_START = "\x02ISHELL\x1f"
READY_END = "\x03"


@dataclass(frozen=True)
class Language:
    name: str  # Komodo's language name, the command's and pref's
    label: str  # the menu item's
    app: str  # interpreters.APP_INFOS key
    driver: str
    lexer: str  # Komodo language name for coloring the input


LANGUAGES = {
    "Python": Language("Python", "Start New Python Shell", "Python", "ishell_python.py", "Python"),
    "Python3": Language("Python3", "Start New Python3 Shell", "Python3", "ishell_python.py", "Python3"),
    "Tcl": Language("Tcl", "Start New Tcl Shell", "Tcl", "ishell_tcl.tcl", "Tcl"),
    "Perl": Language("Perl", "Start New Perl Shell", "Perl", "ishell_perl.pl", "Perl"),
    "Ruby": Language("Ruby", "Start New Ruby Shell", "Ruby", "ishell_ruby.rb", "Ruby"),
}
# getDefaultInteractiveShellLanguageAsync's fallbacks after the pref.
FALLBACK_ORDER = ("Python", "Python3", "Perl", "Ruby", "Tcl")
# The menus' order (overlay.p.xul).
MENU_ORDER = ("Python", "Python3", "Tcl", "Perl", "Ruby")


def start_command(language):
    return f"cmd_start{language}InteractiveShell"


class NotInstalled(Exception):
    """No interpreter for the language ("There is no interactive shell for X")."""


def interpreter(language, prefs=None):
    """The language's interpreter: its pref, else the first supported one
    on the user's PATH (koAppInfoEx.FindExecutables), or None."""
    from qtedit import interpreters
    info = interpreters.APP_INFOS.get(LANGUAGES[language].app)
    if info is None:
        # Tcl: tclshDefaultInterpreter, else tclsh on PATH.
        from qtedit.interpolate import interpreter as find_interpreter, InterpolationError
        try:
            return find_interpreter("tclsh", prefs)
        except InterpolationError:
            return None
    found = info.find_executables(prefs)
    return found[0] if found else None


def available(language, prefs=None):
    """_interactiveShellEnabled_data[language]."""
    return interpreter(language, prefs) is not None


def default_language(prefs):
    """getDefaultInteractiveShellLanguageAsync: the pref's language when
    it has an interpreter, else the first one that does (else the pref's,
    so the menu still names one)."""
    preferred = prefs.get(DEFAULT_LANGUAGE_PREF) or "Python"
    for language in (preferred,) + FALLBACK_ORDER:
        if language in LANGUAGES and available(language, prefs):
            return language
    return preferred if preferred in LANGUAGES else "Python"


def command(language, prefs=None):
    exe = interpreter(language, prefs)
    if not exe:
        raise NotInstalled(f"There is no interactive shell for {language}: "
                           f"Komodo can't find its interpreter")
    script = os.path.join(DRIVER_DIR, LANGUAGES[language].driver)
    if LANGUAGES[language].app.startswith("Python"):
        return [exe, "-u", script]
    return [exe, script]


def working_directory(prefs, project_path="", file_path=""):
    """getInteractiveInvocation's cwd: ishell_cwd_type's choice, the
    project's directory (else the file's), the current file's directory
    or the specific one; the home directory when that's empty."""
    policy = prefs.get(CWD_TYPE_PREF) or "project"
    cwd = ""
    if policy == "specific":
        cwd = prefs.get(CWD_SPECIFIC_PREF) or ""
    elif policy == "project" and project_path:
        cwd = os.path.dirname(project_path)
    if not cwd and policy in ("project", "file") and file_path:
        cwd = os.path.dirname(file_path)
    if not cwd or not os.path.isdir(cwd):
        cwd = os.path.expanduser("~")
    return cwd


class ReadyParser:
    """Splits the driver's stdout into output and prompt markers, across
    reads."""

    def __init__(self):
        self._pending = ""

    def feed(self, text):
        """[("output", text) | ("ready", (more, prompt))]."""
        text = self._pending + text
        self._pending = ""
        events = []
        while text:
            start = text.find(READY_START)
            if start < 0:
                # Keep what may be the start of a marker for the next read.
                keep = 0
                for size in range(min(len(READY_START) - 1, len(text)), 0, -1):
                    if READY_START.startswith(text[-size:]):
                        keep = size
                        break
                if keep:
                    self._pending = text[-keep:]
                    text = text[:-keep]
                if text:
                    events.append(("output", text))
                break
            end = text.find(READY_END, start)
            if end < 0:
                if start:
                    events.append(("output", text[:start]))
                self._pending = text[start:]
                break
            if start:
                events.append(("output", text[:start]))
            fields = text[start + len(READY_START):end].split("\x1f", 1)
            more = fields[0] == "1"
            prompt = fields[1] if len(fields) > 1 else ""
            events.append(("ready", (more, prompt)))
            text = text[end + 1:]
        return events


class ShellProcess(QObject):
    """One shell's driver process."""

    output = Signal(str, str)  # text, "stdout" | "stderr"
    ready = Signal(bool, str)  # more, prompt
    finished = Signal(int)  # exit code
    failed = Signal(str)

    def __init__(self, language, prefs=None, cwd=None, parent=None):
        super().__init__(parent)
        self.language = language
        self._prefs = prefs
        self.cwd = cwd or os.path.expanduser("~")
        self.waiting = False  # a prompt is up
        self.more = False
        self.prompt = ""
        self._parser = ReadyParser()
        self._decoders = {}
        self._proc = None

    def start(self):
        args = command(self.language, self._prefs)
        proc = self._proc = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        if self._prefs is not None:
            from qtedit import environ
            env = QProcessEnvironment()
            for name, value in environ.user_environment(self._prefs).items():
                env.insert(name, value)
        env.insert("PYTHONIOENCODING", "utf-8")
        env.insert("PYTHONUNBUFFERED", "1")
        proc.setProcessEnvironment(env)
        proc.setWorkingDirectory(self.cwd)
        proc.setProgram(args[0])
        proc.setArguments(args[1:])
        proc.readyReadStandardOutput.connect(self._read_stdout)
        proc.readyReadStandardError.connect(self._read_stderr)
        proc.finished.connect(self._on_finished)
        proc.errorOccurred.connect(self._on_error)
        proc.start()

    def _decode(self, data, stream):
        import codecs
        decoder = self._decoders.get(stream)
        if decoder is None:
            decoder = self._decoders[stream] = codecs.getincrementaldecoder("utf-8")("replace")
        return decoder.decode(bytes(data))

    def _read_stdout(self):
        text = self._decode(self._proc.readAllStandardOutput(), "stdout")
        for kind, value in self._parser.feed(text):
            if kind == "output":
                self.output.emit(value, "stdout")
            else:
                self.waiting = True
                self.more, self.prompt = value
                self.ready.emit(*value)

    def _read_stderr(self):
        text = self._decode(self._proc.readAllStandardError(), "stderr")
        if text:
            self.output.emit(text, "stderr")

    def _on_finished(self, exit_code, _status):
        # What's left in the pipes comes first.
        if self._proc is not None:
            self._read_stderr()
            self._read_stdout()
        self.waiting = False
        self.finished.emit(exit_code)

    def _on_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.failed.emit(f"Could not start the {self.language} shell: {self._proc.errorString()}")
            self.finished.emit(-1)

    def is_running(self):
        return self._proc is not None and self._proc.state() != QProcess.ProcessState.NotRunning

    def send(self, line):
        """A line for the shell: source at a prompt, else the program's
        stdin."""
        if not self.is_running():
            return False
        self.waiting = False
        self._proc.write((line + "\n").encode("utf-8"))
        return True

    def interrupt(self):
        """Ctrl+C: KeyboardInterrupt (Python), Interrupt (Ruby), die
        (Perl); it ends a Tcl shell."""
        if not self.is_running():
            return
        pid = self._proc.processId()
        if pid and sys.platform != "win32":
            os.kill(pid, signal.SIGINT)
        else:
            self._proc.kill()

    def close_input(self):
        """Ctrl+D: end of input ends the shell."""
        if self.is_running():
            self._proc.closeWriteChannel()

    def stop(self):
        if not self.is_running():
            return
        self._proc.kill()
        self._proc.waitForFinished(2000)


# Commands --------------------------------------------------------------------

COMMANDS = {
    "cmd_startInteractiveShell": "Debugger: Start Default Interactive Shell",
    "cmd_toggleInteractiveShell": "Debugger: Start/Find/Toggle Default Interactive Shell",
    "cmd_dbgInteractiveClearBuffer": "Debugger: Interactive Debugger Shell Clear Buffer",
    "cmd_dbgInteractiveStop": "Debugger: Stop the Interactive Debugger Shell",
}
for _language in LANGUAGES:
    COMMANDS[start_command(_language)] = f"Debugger: Start {_language} Interactive Shell"
for _command_id, _description in COMMANDS.items():
    keybindings.register_description(_command_id, _description)

TOGGLE_LABEL = "Start/Find/Toggle Default Interactive Shell"


def menu_node():
    """Tools > Interactive Shell (overlay.p.xul menu_interactiveShell)."""
    children = [{"type": "menuitem", "id": "menu_toggleInteractiveShell", "label": TOGGLE_LABEL,
                 "command": "cmd_toggleInteractiveShell"},
                {"type": "separator"}]
    for language in MENU_ORDER:
        children.append({"type": "menuitem", "id": f"menu_{language}InteractiveShell",
                         "label": LANGUAGES[language].label, "command": start_command(language)})
    children.append({"type": "separator"})
    children.append({"type": "menuitem", "id": "menu_ConfigureInteractiveShell", "label": "Configure...",
                     "command": "cmd_configureInteractiveShell"})
    return {"type": "menu", "id": "menu_interactiveShell", "label": "Interactive Shell", "accesskey": "I",
            "children": children}


MENU_ANCHOR = "menu_addons_separator"


def insert_menu(nodes):
    """menus.json's menubar nodes with Tools > Interactive Shell before
    the add-ons separator (insertbefore="menu_addons_separator")."""
    def walk(children):
        result = []
        for child in children:
            if child.get("id") == MENU_ANCHOR:
                result.append(menu_node())
            if child.get("children"):
                child = dict(child, children=walk(child["children"]))
            result.append(child)
        return result
    return walk(nodes)


# Preferences > Interactive Shell (pref-ishell.xul) ---------------------------

PANEL_URL = "chrome://komodo/content/pref/pref-ishell.xul"
PANEL_ENTRY = {"label": "Interactive Shell", "id": "ishellItem", "url": PANEL_URL,
               "helptag": "interactive_shell", "advanced": True}
PREFS = (DEFAULT_LANGUAGE_PREF, CLOSE_ON_END_PREF, CONFIRM_CLOSE_PREF, CONFIRM_CLOSE_ACTION_PREF,
         CWD_TYPE_PREF, CWD_SPECIFIC_PREF)
DEFAULTS = {
    DEFAULT_LANGUAGE_PREF: "Python3",
    CLOSE_ON_END_PREF: True,
    CONFIRM_CLOSE_PREF: True,
    CONFIRM_CLOSE_ACTION_PREF: "Kill Session and Close Tab",
    CWD_TYPE_PREF: "project",
    CWD_SPECIFIC_PREF: "",
}


def _item(data, label):
    return {"tag": "menuitem", "attrs": {"data": data, "label": label}}


def panel_node(key_label=""):
    description = ("Select which interactive shell should be launched by the "
                   + (f"{key_label} key and by the " if key_label else "")
                   + "interactive shell toolbar button:")
    return {"tag": "window", "attrs": {"id": "ishellPrefWindow", "orient": "vertical"}, "children": [
        {"tag": "vbox", "attrs": {"id": "ishell-prefs-vbox", "flex": "1", "class": "autoscroll"}, "children": [
            {"tag": "groupbox", "attrs": {"orient": "vertical"}, "children": [
                {"tag": "caption", "attrs": {"label": "Preferred Language"}},
                {"tag": "description", "attrs": {"id": "preferred_lang_desc"}, "text": description},
                {"tag": "menulist", "attrs": {"id": "prefered_language", "pref": "true", "prefattribute": "data",
                                              "prefstring": DEFAULT_LANGUAGE_PREF},
                 "children": [{"tag": "menupopup", "attrs": {}, "children": [
                     _item("Python", "Python"), _item("Python3", "Python3"), _item("Perl", "Perl"),
                     _item("Ruby", "Ruby"), _item("Tcl", "Tcl")]}]},
            ]},
            {"tag": "groupbox", "attrs": {"orient": "vertical"}, "children": [
                {"tag": "caption", "attrs": {"label": "Session Control"}},
                {"tag": "checkbox", "attrs": {"id": CLOSE_ON_END_PREF, "pref": "true",
                                              "label": "Close tab when interactive shell session ends"}},
                {"tag": "hbox", "attrs": {"align": "center"}, "children": [
                    {"tag": "label", "attrs": {"value": "Confirm when closing interactive shell:"}},
                    {"tag": "menulist", "attrs": {
                        "id": "interactiveshell_confirm_close", "pref": "true", "prefattribute": "data",
                        "prefstrings": f"{CONFIRM_CLOSE_PREF},{CONFIRM_CLOSE_ACTION_PREF}"},
                     "children": [{"tag": "menupopup", "attrs": {}, "children": [
                         _item("false,", "Ask me each time"),
                         _item("true,Kill Session and Close Tab", "No")]}]},
                ]},
            ]},
            {"tag": "groupbox", "attrs": {"orient": "vertical"}, "children": [
                {"tag": "caption", "attrs": {"label": "Working Directory"}},
                {"tag": "description",
                 "text": "Select initial working directory the interactive shells should start in:"},
                {"tag": "radiogroup", "attrs": {"id": CWD_TYPE_PREF, "pref": "true", "prefattribute": "value"},
                 "children": [
                     {"tag": "radio", "attrs": {
                         "id": "project", "value": "project",
                         "label": "Use directory of active project or current file if no project"}},
                     {"tag": "radio", "attrs": {"id": "file", "value": "file",
                                                "label": "Use directory of current file"}},
                     {"tag": "hbox", "attrs": {"align": "center", "flex": "1"}, "children": [
                         {"tag": "radio", "attrs": {"id": "specific", "value": "specific",
                                                    "label": "Use specific directory:"}},
                         {"tag": "textbox", "attrs": {"id": CWD_SPECIFIC_PREF, "pref": "true", "flex": "1"}},
                         {"tag": "button", "attrs": {"id": "browse", "label": "Browse..."}},
                     ]},
                 ]},
            ]},
        ]},
    ]}


def register_prefs(key_label=""):
    """Preferences > Interactive Shell, after Find (Komodo IDE's place)."""
    from qtedit import prefs_panels
    prefs_panels.register_panel(dict(PANEL_ENTRY), panel_node(key_label), after="findItem")
    prefs_panels.SUPPORTED_PREFS.update(PREFS)
    prefs_panels.PANEL_SCRIPTS["pref-ishell.xul"] = _panel_script()


_registered = False


def ensure_registered():
    """The preferences page, once (with the first window, when the key
    bindings are known: its text names the toggle's key)."""
    global _registered
    if _registered:
        return
    _registered = True
    try:
        keys = keybindings.current().active_keys("cmd_toggleInteractiveShell")
    except Exception:
        keys = []
    register_prefs(keys[0] if keys else "")


def _register_defaults():
    from qtedit import prefs
    for name, value in DEFAULTS.items():
        prefs.DEFAULT_PREFS.setdefault(name, value)


_register_defaults()


def _panel_script():
    from PySide6.QtWidgets import QFileDialog

    class IShellPanelScript(QObject):
        """pref-ishell.xul's UpdateCwdType (the directory box and Browse
        only for a specific directory) and doBrowse (a folder picker)."""

        def __init__(self, panel):
            super().__init__(panel)
            self.panel = panel
            group = panel.elements.get(CWD_TYPE_PREF)
            self.box = panel.elements.get(CWD_SPECIFIC_PREF)
            self.browse = panel.elements.get("browse")
            self.radios = {name: panel.elements.get(name) for name in CWD_TYPES}
            for radio in self.radios.values():
                if radio is not None:
                    radio.toggled.connect(lambda _on: self.update())
            if self.browse is not None:
                self.browse.setToolTip("")
                self.browse.clicked.connect(self.do_browse)
            self._group = group

        def loaded(self):
            self.update()

        def update(self):
            specific = self.radios.get("specific")
            on = specific is not None and specific.isChecked()
            for widget in (self.box, self.browse):
                if widget is not None:
                    widget.setEnabled(on)

        def do_browse(self):
            start = self.box.text() if self.box is not None else ""
            path = QFileDialog.getExistingDirectory(self.panel, "Select Directory",
                                                    start or os.path.expanduser("~"))
            if path:
                if self.box is not None:
                    self.box.setText(path)
                specific = self.radios.get("specific")
                if specific is not None:
                    specific.setChecked(True)

    return IShellPanelScript

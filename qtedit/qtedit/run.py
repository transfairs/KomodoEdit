"""Tools > Run Command (run/run.xul, run.js), the Command Output pane
(runOutputPane.xul, runOutputWindow.js), Recent Commands and the
command runner behind them (run_functions.js ko.run.command,
koRunService Encode/Decode/Run).

Commands run through the system shell (shell.setup: /bin/sh -c, on
Windows cmd.exe /c) with the user environment
(environ.process_environment) plus the command's own NAME=VALUE lines.
"""
import ast
import os
import re
import shlex
import sys
import tempfile

from PySide6.QtCore import QObject, QProcess, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu,
                               QMessageBox, QPushButton, QStackedWidget, QStyle,
                               QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from qtedit import environ, icons, interpolate, shell
from qtedit.skin.menulist import Menulist

COMMAND_MRU = "run-commandMru"
COMMAND_STRING_MRU = "run-commandStringMru"
CWD_MRU = "run-cwdMru"
PARSE_REGEX_MRU = "run-parseRegexMru"
MRU_MAX = 50  # ko.mru.maxEntries for a list without a size pref
CWD_MRU_MAX = 5  # run.xul: maxmru: 5

OUTPUT_WINDOW = "command-output-window"
NEW_CONSOLE = "new-console"
NO_CONSOLE = "no-console"
RUN_IN = [(OUTPUT_WINDOW, "Command Output Tab"), (NEW_CONSOLE, "New Console"),
          (NO_CONSOLE, "No Console (GUI Application)")]

# run_functions.properties / run.properties / runOutputWindow.properties
MRU_EMPTY = "(Empty)"
COMMAND_ERROR_TITLE = "The command returned the following error output:"
PREVIOUS_RUNNING = ("A previous command is currently running in the Command Output tab. "
                    "That command must finish before starting another.")
RUNNING = "Running..."

DEFAULTS = {"cwd": "", "env": "", "insertOutput": False, "operateOnSelection": False,
            "doNotOpenOutputWindow": False, "runIn": OUTPUT_WINDOW, "parseOutput": False,
            "parseRegex": "", "showParsedOutputList": False}


# ---- Encode / Decode (koRunService) ------------------------------------

def encode(command, **options):
    """<command> with { and } escaped, then the options other than the
    defaults as a dict."""
    encoded = command.replace("{", "\\{").replace("}", "\\}")
    optdict = {}
    for name, default in DEFAULTS.items():
        value = options.get(name, default)
        if value and value != default:
            optdict[name] = value
    if optdict:
        encoded += " " + repr(optdict)
    return encoded


_OLD_STYLE_RE = re.compile(r"^\[(?P<insertOutput>i)?(?P<operateOnSelection>l)?\] (?P<command>.*)$")


def decode(encoded):
    """(command, options); also the Komodo 1.x "[il] command" form."""
    options = dict(DEFAULTS)
    match = _OLD_STYLE_RE.match(encoded)
    if match:
        options["insertOutput"] = match.group("insertOutput") is not None
        options["operateOnSelection"] = match.group("operateOnSelection") is not None
        return match.group("command"), options
    command, sep, rest = encoded.partition(" {")
    command = command.replace("\\{", "{").replace("\\}", "}")
    if sep:
        try:
            update = ast.literal_eval("{" + rest)
        except (SyntaxError, ValueError):
            return encoded, options
        if isinstance(update, dict):
            options.update(update)
    return command, options


def display_command(encoded):
    """buildRecentCommandsMenu: an old-style "[] " prefix isn't shown."""
    return encoded[3:] if encoded.startswith("[] ") else encoded


# ---- MRUs ---------------------------------------------------------------

def mru_add(prefs, name, entry, size=MRU_MAX):
    items = [v for v in (prefs.get(name) or []) if v != entry]
    prefs.set(name, [entry] + items[:size - 1])


def update_mrus(prefs, command, encoded, cwd, parse_regex):
    """_UpdateMRU."""
    mru_add(prefs, COMMAND_MRU, encoded)
    mru_add(prefs, COMMAND_STRING_MRU, command)
    if cwd:
        mru_add(prefs, CWD_MRU, cwd)
    if parse_regex:
        mru_add(prefs, PARSE_REGEX_MRU, parse_regex)


def fill_recent_commands_menu(menu, prefs, run_encoded):
    """buildRecentCommandsMenu: "N command", accesskeys 1-9 and 0."""
    items = list(prefs.get(COMMAND_MRU) or [])
    if not items:
        menu.addAction(MRU_EMPTY).setEnabled(False)
        return
    for i, encoded in enumerate(items):
        label = f"{i + 1} {display_command(encoded)}".replace("&", "&&")
        if i <= 8:
            label = f"&{label}"
        elif i == 9:
            label = f"1&0 {display_command(encoded)}".replace("&&", "&")  # accesskey 0
        menu.addAction(label).triggered.connect(lambda _c=False, e=encoded: run_encoded(e))


# ---- Environments and consoles ------------------------------------------

def env_dict(env):
    """_getEnvDictFromString: "VAR1=value1\\nVAR2=value2\\n..."."""
    result = {}
    for piece in (env or "").split("\n"):
        if "=" in piece:
            name, _, value = piece.partition("=")
            result[name] = value
    return result


def process_environment(env, prefs=None):
    """_mergeEnvWithParent: the user environment, the command's on top."""
    penv = environ.process_environment(prefs)
    for name, value in env_dict(env).items():
        penv.insert(name, value)
    return penv


def console_script(command):
    """runutils.createConsoleLaunchScript: run, then wait for a key."""
    if shell.WINDOWS:
        fd, path = tempfile.mkstemp(suffix=".bat", prefix="qtedit-run-")
        with os.fdopen(fd, "w") as f:
            f.write("@echo off\n")
            # Escape '%' once for being on a "call ..." line.
            f.write("call %s\n" % command.replace("%", "%%"))
            f.write("set KOMODO_COMMAND_ERRORLEVEL=%ERRORLEVEL%\n")
            f.write("pause\n")
            # One line: cmd.exe has read it before the file is gone.
            f.write('del "%~f0" & exit %KOMODO_COMMAND_ERRORLEVEL%\n')
        return path
    fd, path = tempfile.mkstemp(suffix=".sh", prefix="qtedit-run-")
    with os.fdopen(fd, "w") as f:
        f.write("#!/bin/sh\n")
        f.write(f"{command}\n")
        f.write("KOMODO_COMMAND_RETVAL=$?\n")
        f.write("printf 'Press ENTER to continue . . .'\n")
        f.write("read KOMODO_DUMMY\n")
        f.write("rm -f \"$0\"\n")
        f.write("exit $KOMODO_COMMAND_RETVAL\n")
    return path


def console_argv(script, cwd=None, env=None):
    """koRunService: xterm -e /bin/sh <script> (Komodo's Linux console).
    On Windows the script runs in a console of its own (CREATE_NEW_CONSOLE
    in Komodo, `start` here), through the shell. On macOS a Terminal.app
    window runs it (runutils' AppleScript); as that starts in neither the
    run's directory nor its environment, a wrapper brings both along:
    `cwd`, and `env` as "NAME=value" strings."""
    if shell.WINDOWS:
        return ["start", '""', shell.quote(script)]
    if sys.platform == "darwin":
        wrapper = _terminal_wrapper(script, cwd, env)
        command = f"/bin/sh {shlex.quote(wrapper)}; exit"
        applescript = command.replace("\\", "\\\\").replace('"', '\\"')
        return ["osascript", "-e", 'tell application "Terminal"', "-e", "activate",
                "-e", f'do script "{applescript}"', "-e", "end tell"]
    return ["xterm", "-e", "/bin/sh", script]


def _terminal_wrapper(script, cwd, env):
    """A script that enters `cwd`, exports `env`, removes itself and runs
    `script` (Terminal.app's shell has its own directory and environment)."""
    fd, path = tempfile.mkstemp(suffix=".sh", prefix="qtedit-terminal-")
    with os.fdopen(fd, "w") as f:
        f.write("#!/bin/sh\n")
        for entry in env or ():
            name, sep, value = entry.partition("=")
            if sep and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
                f.write(f"export {name}={shlex.quote(value)}\n")
        if cwd:
            f.write(f"cd {shlex.quote(cwd)}\n")
        f.write('rm -f "$0"\n')
        f.write(f"exec /bin/sh {shlex.quote(script)}\n")
    return path


def with_input_file(command, text):
    """koRunService.Run: a selection given as input goes in via a temp file."""
    fd, path = tempfile.mkstemp(prefix="qtedit-input-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    return f"{command} < {shell.quote(path)}", path


# ---- Parsed output ------------------------------------------------------

def compile_parse_regex(pattern):
    """Komodo's regexes use Python's (?P<name>...) syntax as is."""
    return re.compile(pattern)


def parse_line(regex, line, cwd=None):
    """koRunTerminal parseLine: (file, line, column, content) or None."""
    match = regex.search(line)
    if not match:
        return None
    groups = match.groupdict()
    path = groups.get("file") or ""
    if path and cwd and not os.path.isabs(path):
        path = os.path.normpath(os.path.join(cwd, path))
    return path, groups.get("line") or "", groups.get("column") or "", groups.get("content") or line


# ---- Command Output pane ------------------------------------------------

STDERR_STYLE = 1  # koErrorLanguage.styleStderr's place in the output view


def _output_view_class():
    from pyside6_scintilla import colour_from_scintilla
    from qtedit.editor import CodeEditor

    class OutputView(CodeEditor):
        """views-terminal: the output in a read-only Scintilla view with
        word wrap; stderr in the scheme's Errors "Error lines" style
        (koErrorLanguage.styleStderr), stdout plain."""

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setObjectName("runoutput-scintilla")
            self.setWrapMode(1)  # SC_WRAP_WORD
            self.setUseTabs(False)
            self.set_line_numbers_visible(False)
            self.setReadOnly(True)
            self.apply_scheme()

        def _rehighlight(self):
            pass  # styled as the output arrives, never lexed

        def apply_scheme(self):
            super().apply_scheme()
            style = self.scheme().style("Error lines", "Errors")
            for aspect, setter in (("fore", self.styleSetFore), ("back", self.styleSetBack)):
                if style.get(aspect) is not None:
                    setter(STDERR_STYLE, colour_from_scintilla(int(style[aspect])))
            self.styleSetItalic(STDERR_STYLE, bool(style.get("italic")))
            self.styleSetBold(STDERR_STYLE, bool(style.get("bold")))

        def append_output(self, text, stderr=False):
            start = self.length()
            self.setReadOnly(False)
            self.appendText(text)
            self.setReadOnly(True)
            self.startStyling(start, 0)
            self.setStyling(self.length() - start, STDERR_STYLE if stderr else 0)
            self.gotoPos(self.length())
            self.scrollCaret()

        def clear_output(self):
            self.setReadOnly(False)
            self.clearAll()
            self.emptyUndoBuffer()
            self.setReadOnly(True)

        def output_text(self):
            return self.current_text()

    return OutputView


class RunOutputPane(QWidget):
    """runOutputPane.xul: the output (raw, or parsed into a File / Line /
    Column / Content list) above a toolbar with the quick command box,
    Run Command..., the status and list / terminate / clear buttons."""

    quickCommand = Signal(str)
    runCommandRequested = Signal(str)
    terminateRequested = Signal()
    resultActivated = Signal(str, int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cwd = None
        self.regex = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.deck = QStackedWidget()
        self.view = _output_view_class()()
        self.view.viewport().installEventFilter(self)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(
            lambda pos: self.build_context_menu().exec(self.view.mapToGlobal(pos)))
        self.tree = QTreeWidget()
        self.tree.setObjectName("runoutput-tree")
        self.tree.setHeaderLabels(["File", "Line", "Column", "Content"])
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setSortingEnabled(True)
        self.tree.sortByColumn(-1, Qt.SortOrder.AscendingOrder)  # output order until a header click
        header = self.tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        em = self.fontMetrics().horizontalAdvance("M")
        self.tree.setColumnWidth(1, 5 * em)
        self.tree.setColumnWidth(2, 5 * em)
        self.tree.itemDoubleClicked.connect(self._tree_activated)
        self.deck.addWidget(self.view)
        self.deck.addWidget(self.tree)
        layout.addWidget(self.deck, 1)

        bar = QFrame()
        bar.setObjectName("runoutput-desc-tabpanel-toolbar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(4, 2, 4, 2)
        self.command = QLineEdit()
        self.command.setObjectName("runoutput-command")
        self.command.setPlaceholderText("> enter your command")
        self.command.setMinimumWidth(400)
        self.command.returnPressed.connect(lambda: self.command.text() and self.quickCommand.emit(self.command.text()))
        row.addWidget(self.command, 1)
        self.run_button = self._tool_button("\ueed4", "Run Command...",
                                            lambda: self.runCommandRequested.emit(self.command.text()))
        row.addWidget(self.run_button)
        self.desc = QLabel()
        self.desc.setObjectName("runoutput-desc")
        row.addWidget(self.desc, 1)
        self.list_button = self._tool_button("\uf0c9", "Toggle Raw/Parsed Output View", self.toggle_view)
        self.list_button.setEnabled(False)
        self.close_button = self._tool_button("\uf04d", "Terminate Process", self.terminateRequested.emit)
        self.close_button.setEnabled(False)
        self.clear_button = self._tool_button("\uf00d", "Clear Output", self.clear_output)
        for button in (self.list_button, self.close_button, self.clear_button):
            row.addWidget(button)
        layout.addWidget(bar)
        self.running = False

    @staticmethod
    def _tool_button(glyph, tooltip, slot):
        """A toolbarbutton with its skin's icomoon glyph (run-command-icon,
        bulletlist-icon, find-stop-icon, icon-close)."""
        button = QToolButton()
        button.setAutoRaise(True)
        button.setIcon(icons.glyph(glyph))
        button.setToolTip(tooltip)
        button.clicked.connect(lambda _c=False: slot())
        return button

    # startSession / endSession

    def start_session(self, command, parse_regex="", cwd=None, clear=True):
        if self.running:
            raise RuntimeError(PREVIOUS_RUNNING)
        regex = None
        if parse_regex:
            try:
                regex = compile_parse_regex(parse_regex)
            except re.error as exc:
                raise RuntimeError(f"Error in regex '{parse_regex}': {exc}") from exc
        if clear:
            self.view.clear_output()
            self.tree.clear()
        self.regex = regex
        self.cwd = cwd
        self.running = True
        self.desc.setStyleSheet("")
        self.desc.setText(RUNNING)
        self.desc.setToolTip(command)
        self.command.setText(command)
        self.close_button.setEnabled(True)
        if clear or regex is not None:
            self.list_button.setEnabled(regex is not None)
            if regex is not None:
                names = regex.groupindex
                self.tree.setColumnHidden(0, "file" not in names)
                self.tree.setColumnHidden(1, "line" not in names)
                self.tree.setColumnHidden(2, "column" not in names)
        self._partial = ""

    def append(self, text, stderr=False):
        """Output arrives; parsed lines also go into the list. Windows
        programs end their lines with CRLF: the view's are LF (a "\r" at
        the end of a chunk waits for the next one)."""
        carry = getattr(self, "_cr_carry", {})
        self._cr_carry = carry
        text = carry.pop(stderr, "") + (text or "")
        if text.endswith("\r"):
            text, carry[stderr] = text[:-1], "\r"
        text = text.replace("\r\n", "\n")
        if not text:
            return
        self.view.append_output(text, stderr)
        if self.regex is None:
            return
        data = self._partial + text
        lines = data.split("\n")
        self._partial = lines.pop()
        for line in lines:
            self._add_parsed(line.rstrip("\r"))

    def _add_parsed(self, line):
        result = parse_line(self.regex, line, self.cwd)
        if result is not None:
            item = QTreeWidgetItem(list(result))
            item.setToolTip(0, result[0])
            self.tree.addTopLevelItem(item)

    def end_session(self, retval, signalled=False):
        for stderr, rest in list(getattr(self, "_cr_carry", {}).items()):
            self._cr_carry.pop(stderr)
            self.view.append_output(rest, stderr)
        if self.regex is not None and getattr(self, "_partial", ""):
            self._add_parsed(self._partial)
            self._partial = ""
        self.running = False
        message = f"Terminated by signal {retval}." if signalled else f"Returned {retval} "
        if retval != 0:
            self.desc.setStyleSheet("color: #bb0000;")
        self.desc.setText(message)
        self.close_button.setEnabled(False)

    def clear_output(self):
        self.desc.setText("")
        self.command.setText("")
        if not self.running:
            self.view.clear_output()
            self.tree.clear()

    def set_view(self, parsed):
        """_SetView: the parsed list only when there is one."""
        self.deck.setCurrentIndex(1 if parsed and self.list_button.isEnabled() else 0)

    def toggle_view(self):
        self.set_view(self.deck.currentIndex() == 0)

    # Jumping to results

    def _tree_activated(self, item, _column=0):
        self._jump(item.text(0), item.text(1), item.text(2))

    def _jump(self, path, line, column):
        if path:
            self.resultActivated.emit(path, int(line or 0), int(column or 0))

    def build_context_menu(self):
        """bufferContextMenu (the terminal view's mozcontext): Copy, Paste
        (the output is read-only), Select All, the view toggles, and Go to
        corresponding line, which only diff buffers enable."""
        from qtedit.editor import INDENT_GUIDES, LINE_NUMBER_MARGIN
        v = self.view
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.addAction("Copy", v.copy).setEnabled(v.selectionStart() != v.selectionEnd())
        menu.addAction("Paste").setEnabled(False)
        menu.addAction("Select All", v.selectAll)
        menu.addSeparator()
        for label, on, set_on in (
                ("View Whitespace", v.viewWS, lambda on: v.setViewWS(1 if on else 0)),
                ("View Indentation Guides", v.indentationGuides,
                 lambda on: v.setIndentationGuides(INDENT_GUIDES if on else 0)),
                ("View Line Numbers", lambda: v.marginWidthN(LINE_NUMBER_MARGIN), v.set_line_numbers_visible),
                ("View EOL Markers", v.viewEOL, v.setViewEOL),
                ("Word Wrap", v.wrapMode, lambda on: v.setWrapMode(1 if on else 0))):
            item = menu.addAction(label)
            item.setCheckable(True)
            item.setChecked(bool(on()))
            item.toggled.connect(set_on)
        menu.addAction("Go to corresponding line").setEnabled(False)
        return menu

    def eventFilter(self, obj, event):
        if obj is self.view.viewport() and event.type() == event.Type.MouseButtonDblClick and self.regex:
            point = event.position().toPoint()
            v = self.view
            line = v.lineFromPosition(v.positionFromPoint(point.x(), point.y()))
            block = v.getLine(line).rstrip("\r\n")
            result = parse_line(self.regex, block, self.cwd)
            if result is not None:
                self._jump(*result[:3])
                return True
        return super().eventFilter(obj, event)


# ---- Running ------------------------------------------------------------

class WaitForTerminationDialog(QDialog):
    """waitfortermination.xul: Kill, or wait (the dialog then goes away)."""

    def __init__(self, process, command, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Wait for Command to Terminate")
        self.setMinimumWidth(self.fontMetrics().horizontalAdvance("M") * 30)
        self.killed = False
        row = QHBoxLayout(self)
        icon = QLabel()
        icon.setPixmap(self.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxQuestion).pixmap(32, 32))
        row.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        column = QVBoxLayout()
        text = QLabel("You have started a command that modifies the current buffer. The command is taking a "
                      "long time to complete. It might be hung. You can wait for the command to complete (this "
                      "dialog will automatically be dismissed) or abort the command by clicking 'Kill.'")
        text.setWordWrap(True)
        column.addWidget(text)
        field = QLineEdit(command)
        field.setReadOnly(True)
        column.addWidget(field)
        buttons = QDialogButtonBox()
        kill = buttons.addButton("Kill", QDialogButtonBox.ButtonRole.AcceptRole)
        kill.clicked.connect(self._kill)
        column.addWidget(buttons)
        row.addLayout(column, 1)
        self._process = process
        process.finished.connect(self.accept)

    def _kill(self):
        self.killed = True
        shell.kill_tree(self._process)
        self.reject()


class Runner(QObject):
    """ko.run.command and friends for one main window. `window` gives
    _editor(), _project, open_file(path) and bottom_pane."""

    finished = Signal(int)

    def __init__(self, window, pane, prefs=None):
        super().__init__(window)
        self.window = window
        self.pane = pane
        self._prefs = prefs
        self.process = None
        self.last_options = {}
        pane.quickCommand.connect(lambda cmd: self.command(cmd, **self.last_options))
        pane.runCommandRequested.connect(lambda text: self.show_dialog(text or None))
        pane.terminateRequested.connect(self.kill)
        pane.resultActivated.connect(self._jump)

    @property
    def prefs(self):
        if self._prefs is not None:
            return self._prefs
        from qtedit.prefs import get_global_prefs
        return get_global_prefs()

    def _editor(self):
        return self.window._editor() if hasattr(self.window, "_editor") else None

    def _alert(self, text, detail=None):
        box = QMessageBox(QMessageBox.Icon.Warning, "Komodo", text, parent=self.window)
        if detail:
            box.setInformativeText(detail)
        box.exec()

    def show_dialog(self, command=None):
        dialog = RunCommandDialog(self.prefs, self._editor(), command, self.window)
        dialog.launch = lambda cmd, opts: self.command(cmd, saveInMRU=True, **opts)
        dialog.addToToolbox.connect(self._add_to_toolbox)
        dialog.exec()

    def run_encoded(self, encoded):
        command, options = decode(encoded)
        options.pop("parseOutput", None)
        options["openOutputWindow"] = not options.pop("doNotOpenOutputWindow", False)
        return self.command(command, **options)

    def _add_to_toolbox(self, command, options):
        add = getattr(self.window, "add_command_to_toolbox", None)
        if add is not None:
            add(command, options)

    def command(self, command, cwd="", env="", insertOutput=False, operateOnSelection=False,
                openOutputWindow=True, runIn=OUTPUT_WINDOW, parseRegex="", showParsedOutputList=False,
                name=None, saveInMRU=False, clearOutputWindow=True, ask=None, **_ignored):
        """ko.run.command: True when launched."""
        editor = self._editor()
        selection = ""
        if editor is not None:
            selection = editor.getSelText().rstrip("\0")
        if operateOnSelection:
            if editor is None:
                self._alert("Cannot 'operate on selection' because there is no current file.")
                return False
            if not selection:
                self._alert("Cannot 'operate on selection' because the current file does not have a selection.")
                return False
        if insertOutput and editor is None:
            self._alert("Cannot 'insert output' because there is no current file in which to insert.")
            return False
        view = interpolate.view_data_for(editor, getattr(self.window, "_project", None))
        strings = [command] + ([cwd] if cwd else [])
        try:
            istrings = interpolate.interpolate(strings, [env] if env else [], name, self.prefs, self.window,
                                               ask, **view)
        except interpolate.InterpolationCancelled:
            return False
        except interpolate.InterpolationError as exc:
            self._alert(f"Error running command{f' [{name}]' if name else ''}: {exc}")
            return False
        icommand, icommand_display = istrings[0], istrings[1]
        icwd = icwd_display = None
        if cwd:
            icwd, icwd_display = istrings[2], istrings[3]
            if not os.path.isdir(os.path.expanduser(icwd)):
                icwd = icwd_display = os.getcwd()
        ienv = istrings[-2] if env else ""
        if icwd:
            icwd = os.path.expanduser(icwd)
        input_text = selection if operateOnSelection and selection else None

        if insertOutput:
            if not self._insert_output(editor, icommand, icommand_display, icwd, ienv, input_text):
                return False
        elif runIn == OUTPUT_WINDOW:
            try:
                self.pane.start_session(icommand_display, parseRegex, icwd_display or icwd, clearOutputWindow)
            except RuntimeError as exc:
                self._alert(str(exc))
                return False
            if not self._start_in_pane(icommand, icwd, ienv, input_text):
                return False
            self.last_options = {"cwd": cwd, "env": env, "operateOnSelection": operateOnSelection,
                                 "parseRegex": parseRegex, "showParsedOutputList": showParsedOutputList}
            if openOutputWindow:
                self.window.pane_with("runoutput-desc-tabpanel").show_widget("runoutput-desc-tabpanel")
                self.pane.set_view(showParsedOutputList)
        elif runIn in (NEW_CONSOLE, NO_CONSOLE):
            actual, input_path = (with_input_file(icommand, input_text) if input_text else (icommand, None))
            proc = QProcess()
            proc.setProcessEnvironment(process_environment(ienv))
            if runIn == NEW_CONSOLE:
                argv = console_argv(console_script(actual), icwd,
                                    proc.processEnvironment().toStringList())
                if shell.WINDOWS:
                    shell.setup(proc, " ".join(argv))
                else:
                    proc.setProgram(argv[0])
                    proc.setArguments(argv[1:])
            else:
                shell.setup(proc, actual)
            if icwd:
                proc.setWorkingDirectory(icwd)
            if not proc.startDetached():
                self._alert(f"Unknown error running: '{icommand_display}'")
                return False
        else:
            raise ValueError(f"Unexpected 'runIn' value: {runIn}")

        if saveInMRU:
            encoded = encode(command, cwd=cwd, env=env, insertOutput=insertOutput,
                             operateOnSelection=operateOnSelection, doNotOpenOutputWindow=not openOutputWindow,
                             runIn=runIn, parseOutput=bool(parseRegex), parseRegex=parseRegex,
                             showParsedOutputList=showParsedOutputList)
            update_mrus(self.prefs, command, encoded, cwd, parseRegex)
        return True

    def _new_process(self, icwd, ienv):
        proc = QProcess(self)
        proc.setProcessEnvironment(process_environment(ienv))
        if icwd:
            proc.setWorkingDirectory(icwd)
        return proc

    def _start_in_pane(self, icommand, icwd, ienv, input_text):
        proc = self._new_process(icwd, ienv)
        proc.readyReadStandardOutput.connect(
            lambda: self.pane.append(shell.decode(proc.readAllStandardOutput())))
        proc.readyReadStandardError.connect(
            lambda: self.pane.append(shell.decode(proc.readAllStandardError()), stderr=True))
        proc.finished.connect(lambda code, status: self._pane_finished(proc, code, status))
        shell.setup(proc, icommand)
        proc.start()
        if not proc.waitForStarted(5000):
            self.pane.end_session(-1)
            self._alert(f"Unknown error running: '{icommand}'")
            return False
        if input_text is not None:
            proc.write(input_text.encode("utf-8"))
        proc.closeWriteChannel()
        self.process = proc
        return True

    def _pane_finished(self, proc, code, status):
        self.pane.append(shell.decode(proc.readAllStandardOutput()))
        self.pane.append(shell.decode(proc.readAllStandardError()), stderr=True)
        # (taskkill on Windows ends it with a normal exit code)
        if status == QProcess.ExitStatus.CrashExit or self._killed:
            self.pane.end_session(15 if self._killed else code, signalled=True)
        else:
            self.pane.end_session(code)
        if self.process is proc:
            self.process = None
        self._killed = False
        proc.deleteLater()
        self.finished.emit(code)

    _killed = False

    def kill(self):
        if self.process is not None:
            self._killed = True
            shell.kill_tree(self.process)

    def _insert_output(self, editor, icommand, display, icwd, ienv, input_text):
        """RunAndNotify, wait(2), then waitfortermination.xul; the output
        replaces the selection, stderr is shown."""
        proc = self._new_process(icwd, ienv)
        shell.setup(proc, icommand)
        proc.start()
        if not proc.waitForStarted(5000):
            self._alert(f"Unknown error running: '{display}'")
            return False
        if input_text is not None:
            proc.write(input_text.encode("utf-8"))
        proc.closeWriteChannel()
        if not proc.waitForFinished(2000):
            dialog = WaitForTerminationDialog(proc, icommand, self.window)
            dialog.exec()
            if dialog.killed:
                return True
        output = shell.decode(proc.readAllStandardOutput())
        error = shell.decode(proc.readAllStandardError())
        if output:
            eol = {0: "\r\n", 1: "\r", 2: "\n"}.get(editor.eOLMode(), "\n")
            output = re.sub(r"\r\n|\n|\r", eol, output)
            start = min(editor.anchor(), editor.currentPos())
            end = max(editor.anchor(), editor.currentPos())
            editor.setTargetRange(start, end)
            size = len(output.encode("utf-8"))
            editor.replaceTarget(output)
            editor.setSel(start + size, start + size)
        if error:
            box = QMessageBox(QMessageBox.Icon.Warning, "Komodo", COMMAND_ERROR_TITLE, parent=self.window)
            box.setDetailedText(error)
            box.setInformativeText(error if len(error) < 500 else error[:500] + "...")
            box.exec()
        return True

    def _jump(self, path, line, column):
        editor = self.window.open_file(path) if hasattr(self.window, "open_file") else None
        if editor is None:
            editor = self._editor()
        if editor is None or not line:
            return
        pos = editor.positionFromLine(line - 1)
        if column:
            pos += column - 1
        editor.gotoPos(pos)
        editor.scrollCaret()


# ---- Run Command dialog -------------------------------------------------

COMMAND_SHORTCUTS = [
    ("%%", "%% : escaped percent sign"), ("%f", "%f : file base name"), ("%F", "%F : file path"),
    ("%d", "%d : directory base name of file"), ("%D", "%D : directory path of file"),
    ("%b", "%b : file base name without extension"), ("%i", "%i : project base directory"),
    ("%P", "%P : path of the active project file"),
    ("%p", "%p : directory path of the active project file"), None,
    ("%L", "%L : current line number"), ("%l", "%l : current line text"), ("%s", "%s : selection"),
    ("%S", "%S : URL-escaped selection"),
    ("%t", "%t : text under selection or current line, escaped and shortened"),
    ("%w", "%w : selection or word under cursor"), ("%W", "%W : URL-escaped selection or word under cursor"),
    None,
    ("%(browser)", "%(browser) : Configured browser"), ("%(nodejs)", "%(nodejs) : Configured Node.js Interpreter"),
    ("%(perl)", "%(perl) : Configured Perl Interpreter"), ("%(php)", "%(php) : Configured PHP Interpreter"),
    ("%(python)", "%(python) : Configured Python Interpreter"),
    ("%(python3)", "%(python3) : Configured Python3 Interpreter"),
    ("%(ruby)", "%(ruby) : Configured Ruby Interpreter"), None,
    ("%(ask:QUESTION:DEFAULT)", "%(ask) : ask for user input"),
    ("%(askpass:Password)", "%(askpass) : ask for password"), None,
    (None, "Help on Shortcuts..."),
]
CWD_SHORTCUTS = [
    ("%%", "%% : escaped percent sign"), ("%D", "%D : directory path of file"),
    ("%i", "%i : project base directory"), ("%p", "%p : directory path of the active project file"), None,
    ("%(ask:QUESTION:DEFAULT)", "%(ask) : ask for user input"), None,
    (None, "Help on Shortcuts..."),
]
SHORTCUTS_HELP = "shortcuts.html"
RUN_HELP = "run.html#run-command-properties"
RIGHT_ARROW = ""  # .rightarrow-button > .button-internal-box:before


def insert_shortcut(edit, shortcut):
    """_InsertShortcut: replace the selection, select what went in."""
    text = edit.text()
    if edit.hasSelectedText():
        start = edit.selectionStart()
        end = start + len(edit.selectedText())
    else:
        start = end = edit.cursorPosition()
    edit.setText(text[:start] + shortcut + text[end:])
    edit.setSelection(start, len(shortcut))


def _mru_combo(prefs, pref_name, limit=None):
    combo = Menulist()
    combo.setEditable(True)
    combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    items = list(prefs.get(pref_name) or [])
    combo.addItems(items[:limit] if limit else items)
    combo.setEditText("")
    return combo


class RunCommandDialog(QDialog):
    """run.xul."""

    addToToolbox = Signal(str, dict)

    # Tests replace this: (text) -> None.
    alert = None
    # (command, options) -> True when launched.
    launch = None

    def __init__(self, prefs, editor=None, command=None, parent=None):
        super().__init__(parent)
        self.prefs = prefs
        self.setWindowTitle("Run Command")
        self.setObjectName("run-window")
        self.resize(640, 10)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)
        top = QHBoxLayout()
        outer.addLayout(top)

        left = QVBoxLayout()
        left.setSpacing(0)
        row = QHBoxLayout()
        label = QLabel("R&un:")
        self.command_box = _mru_combo(prefs, COMMAND_STRING_MRU)
        self.command_box.setMinimumWidth(323)
        label.setBuddy(self.command_box)
        row.addWidget(label)
        row.addWidget(self.command_box, 1)
        row.addWidget(self._shortcuts_button(COMMAND_SHORTCUTS, self.command_box))
        left.addLayout(row)
        left.addSpacing(15)
        self.op_on_sel = QCheckBox("Pass se&lection as input")
        self.insert_output = QCheckBox("&Insert output")
        self.insert_output.toggled.connect(self._update_insert_output)
        self.add_to_toolbox = QCheckBox("&Add to Toolbox")
        left.addWidget(self.op_on_sel)
        left.addWidget(self.insert_output)
        left.addSpacing(10)
        left.addWidget(self.add_to_toolbox)
        left.addStretch(1)
        top.addLayout(left, 1)

        right = QVBoxLayout()
        self.run_button = QPushButton("&Run")
        self.run_button.setDefault(True)
        self.run_button.clicked.connect(self.run_and_exit)
        self.close_button = QPushButton("&Close")
        self.close_button.clicked.connect(self.reject)
        self.help_button = QPushButton("&Help")
        self.help_button.clicked.connect(lambda: self._help(RUN_HELP))
        self.more_button = QPushButton("&More")
        self.more_button.clicked.connect(self.toggle_more_options)
        for button in (self.run_button, self.close_button, self.help_button):
            right.addWidget(button)
        right.addStretch(1)
        right.addWidget(self.more_button)
        top.addLayout(right)

        self.more_box = self._advanced_options()
        self.more_box.setVisible(False)
        outer.addWidget(self.more_box)

        self.command_box.editTextChanged.connect(lambda _t: self.update_command())
        self._preset_from_selection(editor)
        self.restore_ui_prefs()
        if command:
            self.command_box.setEditText(command)
        elif self.command_box.count():
            self.command_box.setEditText(self.command_box.itemText(0))
        self.command_box.lineEdit().selectAll()
        self.command_box.setFocus()
        self.update_command()

    def _advanced_options(self):
        box = QFrame()
        box.setProperty("koGroupbox", True)
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 5, 0, 0)
        caption = QLabel("Advanced Options")
        caption.setProperty("koCaption", True)
        layout.addWidget(caption)
        body = QFrame()
        body.setProperty("koGroupboxBody", True)
        grid = QGridLayout(body)
        layout.addWidget(body)

        start_label = QLabel("&Start in:")
        start_label.setMinimumWidth(50)
        self.cwd_box = _mru_combo(self.prefs, CWD_MRU, CWD_MRU_MAX)
        start_label.setBuddy(self.cwd_box)
        browse = QPushButton("&Browse...")
        browse.clicked.connect(self.browse_for_cwd)
        cwd_row = QHBoxLayout()
        cwd_row.addWidget(self.cwd_box, 1)
        cwd_row.addWidget(self._shortcuts_button(CWD_SHORTCUTS, self.cwd_box))
        cwd_row.addWidget(browse)
        grid.addWidget(start_label, 0, 0)
        grid.addLayout(cwd_row, 0, 1)

        grid.addWidget(QLabel("Run in:"), 1, 0, Qt.AlignmentFlag.AlignTop)
        run_in = QVBoxLayout()
        run_in.setSpacing(2)
        self.run_in = Menulist()
        for value, label in RUN_IN:
            self.run_in.addItem(label, value)
        self.run_in.currentIndexChanged.connect(lambda _i: self.update_run_in())
        self.do_not_open = QCheckBox("D&o not open output pane")
        self.parse_output = QCheckBox("Parse output with:")
        self.parse_output.toggled.connect(lambda _c: self.update_parse_output())
        self.parse_regex = _mru_combo(self.prefs, PARSE_REGEX_MRU)
        parse_row = QHBoxLayout()
        parse_row.addWidget(self.parse_output)
        parse_row.addWidget(self.parse_regex, 1)
        self.show_parsed_list = QCheckBox("Show parsed output as a list")
        run_in.addWidget(self.run_in)
        run_in.addWidget(self.do_not_open)
        run_in.addLayout(parse_row)
        run_in.addWidget(self.show_parsed_list)
        grid.addLayout(run_in, 1, 1)

        from qtedit.env_prefs import EnvPrefs
        grid.addWidget(QLabel("Environment Variables:"), 2, 0, 1, 2)
        self.env = EnvPrefs(editable=True)
        self.env.tree.setHeaderLabels(["Variable", "Value"])
        self.env.setMinimumHeight(130)
        self.env.tree.setColumnWidth(0, 600 // 4)  # treecols flex 1 and 3
        grid.addWidget(self.env, 3, 0, 1, 2)
        self.save_options = QCheckBox("Sa&ve advanced options as defaults")
        grid.addWidget(self.save_options, 4, 0, 1, 2)
        grid.setColumnStretch(1, 1)
        return box

    def _shortcuts_button(self, shortcuts, combo):
        button = QPushButton()
        button.setToolTip("Shortcuts")
        button.setIcon(icons.glyph(RIGHT_ARROW, 16, QColor("#ffffff"), font_px=14))
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setMaximumWidth(64)
        button.setStyleSheet("QPushButton::menu-indicator { image: none; width: 0; }")
        menu = QMenu(button)
        for entry in shortcuts:
            if entry is None:
                menu.addSeparator()
                continue
            shortcut, label = entry
            action = menu.addAction(label)
            if shortcut is None:
                action.triggered.connect(lambda _c=False: self._help(SHORTCUTS_HELP))
            else:
                action.triggered.connect(lambda _c=False, s=shortcut: insert_shortcut(combo.lineEdit(), s))
        button.setMenu(menu)
        return button

    def _help(self, page):
        from qtedit import help_menu
        help_menu.open_url(help_menu.help_url().rstrip("/") + "/" + page)

    def _preset_from_selection(self, editor):
        """OnLoad: a multi-line or whole-line selection checks both
        operate-on-selection and insert-output."""
        if editor is None:
            return
        selected = editor.getSelText().rstrip("\0")
        if not selected:
            return
        line = editor.lineFromPosition(editor.currentPos())
        cur_line = editor.getLine(line).rstrip("\0")
        if "\n" in selected or selected == cur_line[:-1]:
            self.op_on_sel.setChecked(True)
            self.insert_output.setChecked(True)

    def restore_ui_prefs(self):
        if self.prefs.get("runShowMoreOptions"):
            self.toggle_more_options()
        self.cwd_box.setEditText(self.prefs.get("runCwd") or "")
        index = self.run_in.findData(self.prefs.get("runRunIn") or OUTPUT_WINDOW)
        self.run_in.setCurrentIndex(max(index, 0))
        self.do_not_open.setChecked(bool(self.prefs.get("runDoNotOpenOutWin")))
        self.parse_output.setChecked(bool(self.prefs.get("runParseOutput")))
        self.parse_regex.setEditText(self.prefs.get("runParseRegex") or "")
        self.show_parsed_list.setChecked(bool(self.prefs.get("runShowParsedOutputList")))
        self.update_run_in()
        self.env.set_value(self.prefs.get("runEnv") or "")

    def save_ui_prefs(self):
        self.prefs.set("runShowMoreOptions", self.more_box.isVisible() or not self.more_box.isHidden())
        if self.save_options.isChecked():
            self.prefs.set("runCwd", self.cwd_box.currentText())
            self.prefs.set("runRunIn", self.run_in.currentData())
            self.prefs.set("runDoNotOpenOutWin", self.do_not_open.isChecked())
            self.prefs.set("runParseOutput", self.parse_output.isChecked())
            self.prefs.set("runParseRegex", self.parse_regex.currentText())
            self.prefs.set("runShowParsedOutputList", self.show_parsed_list.isChecked())
            self.prefs.set("runEnv", self.env.value())

    def done(self, result):
        self.save_ui_prefs()
        super().done(result)

    def toggle_more_options(self):
        show = self.more_box.isHidden()
        self.more_box.setVisible(show)
        self.more_button.setText("Less (&M)" if show else "&More")
        self.adjustSize()  # window.sizeToContent(), the persisted width kept
        self.resize(max(self.width(), 640), self.sizeHint().height())

    def update_command(self):
        self.run_button.setEnabled(bool(self.command_box.currentText()))

    def _update_insert_output(self):
        if self.insert_output.isChecked():
            for widget in (self.run_in, self.do_not_open, self.parse_output, self.parse_regex,
                           self.show_parsed_list):
                widget.setEnabled(False)
        else:
            self.run_in.setEnabled(True)
            self.update_run_in()

    def update_run_in(self):
        if self.insert_output.isChecked():
            return self._update_insert_output()
        in_pane = self.run_in.currentData() == OUTPUT_WINDOW
        self.do_not_open.setEnabled(in_pane)
        self.parse_output.setEnabled(in_pane)
        if in_pane:
            self.update_parse_output()
        else:
            self.parse_regex.setEnabled(False)
            self.show_parsed_list.setEnabled(False)

    def update_parse_output(self):
        on = self.parse_output.isChecked() and self.parse_output.isEnabled()
        self.parse_regex.setEnabled(on)
        self.show_parsed_list.setEnabled(on)

    def browse_for_cwd(self):
        current = self.cwd_box.currentText()
        if "%" in current:
            try:
                current = interpolate.interpolate([current], prefs=self.prefs, parent=self)[0]
            except (interpolate.InterpolationCancelled, interpolate.InterpolationError):
                pass
        cwd = QFileDialog.getExistingDirectory(self, "", current)
        if cwd:
            self.cwd_box.setEditText(cwd)

    def _alert(self, text):
        if self.alert is not None:
            return self.alert(text)
        QMessageBox.warning(self, "Komodo", text)

    def options(self):
        parse = self.parse_output.isChecked()
        return {
            "cwd": self.cwd_box.currentText(),
            "env": self.env.value(),
            "insertOutput": self.insert_output.isChecked(),
            "operateOnSelection": self.op_on_sel.isChecked(),
            "openOutputWindow": not self.do_not_open.isChecked(),
            "runIn": self.run_in.currentData(),
            "parseRegex": self.parse_regex.currentText() if parse else "",
            "showParsedOutputList": self.show_parsed_list.isChecked(),
        }

    def run_and_exit(self):
        """RunCommandAndExit."""
        command = self.command_box.currentText()
        if not command:
            self._alert("You must specify a command string.")
            self.command_box.setFocus()
            return
        if self.parse_output.isChecked() and not self.parse_regex.currentText():
            self._alert("You have chosen to parse command output. You must specify a regular expression "
                        "with which to parse.")
            self.parse_regex.setFocus()
            return
        options = self.options()
        if self.launch is not None and not self.launch(command, options):
            return  # ko.run.command failed: the dialog stays
        if self.add_to_toolbox.isChecked():
            self.addToToolbox.emit(command, options)
        self.accept()

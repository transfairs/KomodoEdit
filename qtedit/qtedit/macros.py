"""Tools > Macros: recording and running (library/macros.js).

Komodo records a macro as JavaScript: the commands run while recording
(`ko.commands.doCommand('cmd_x')`) and the text typed in between
(`komodo.view.selection = '...';`). qtedit records the same text, so a
macro saved to the toolbox is a Komodo macro, and runs the statements
such a recording consists of here; any other JavaScript macro runs on
Qt's JavaScript engine (js_macros.py), Python macros in macro_api.py.

In Komodo the editor's movement and deletion keys are commands too
(cmd_left, cmd_backSmart, ...); qtedit's editor handles those keys
itself, so the recorder maps them to Komodo's command ids (Default key
binding scheme) and the player replays them on the editor.
"""
import datetime
import re

from PySide6.QtCore import QObject, Qt, Signal

CURRENT_MACRO_VERSION = 3
STOPPED, RECORDING, PAUSED = "stopped", "recording", "paused"

# Key -> Komodo command, from Default.kkf; and what the command does on
# a ScintillaEdit.
_CTRL = Qt.KeyboardModifier.ControlModifier
_SHIFT = Qt.KeyboardModifier.ShiftModifier
_NONE = Qt.KeyboardModifier.NoModifier
KEY_COMMANDS = {
    (Qt.Key.Key_Left, _NONE): "cmd_left",
    (Qt.Key.Key_Right, _NONE): "cmd_right",
    (Qt.Key.Key_Up, _NONE): "cmd_linePrevious",
    (Qt.Key.Key_Down, _NONE): "cmd_lineNext",
    (Qt.Key.Key_Home, _NONE): "cmd_home",
    (Qt.Key.Key_End, _NONE): "cmd_end",
    (Qt.Key.Key_Home, _CTRL): "cmd_documentHome",
    (Qt.Key.Key_End, _CTRL): "cmd_documentEnd",
    (Qt.Key.Key_PageUp, _NONE): "cmd_pageUp",
    (Qt.Key.Key_PageDown, _NONE): "cmd_pageDown",
    (Qt.Key.Key_Left, _SHIFT): "cmd_selectCharPrevious",
    (Qt.Key.Key_Right, _SHIFT): "cmd_selectCharNext",
    (Qt.Key.Key_Up, _SHIFT): "cmd_selectLinePrevious",
    (Qt.Key.Key_Down, _SHIFT): "cmd_selectLineNext",
    (Qt.Key.Key_Home, _SHIFT): "cmd_selectHome",
    (Qt.Key.Key_End, _SHIFT): "cmd_selectEnd",
    (Qt.Key.Key_PageUp, _SHIFT): "cmd_selectPageUp",
    (Qt.Key.Key_PageDown, _SHIFT): "cmd_selectPageDown",
    (Qt.Key.Key_Home, _CTRL | _SHIFT): "cmd_selectDocumentHome",
    (Qt.Key.Key_End, _CTRL | _SHIFT): "cmd_selectDocumentEnd",
    (Qt.Key.Key_Left, _CTRL): "cmd_wordLeft",
    (Qt.Key.Key_Right, _CTRL): "cmd_endOfWord",
    (Qt.Key.Key_Left, _CTRL | _SHIFT): "cmd_selectWordLeft",
    (Qt.Key.Key_Right, _CTRL | _SHIFT): "cmd_endOfWordExtend",
    (Qt.Key.Key_Backspace, _NONE): "cmd_backSmart",
    (Qt.Key.Key_Backspace, _SHIFT): "cmd_backSmart",
    (Qt.Key.Key_Delete, _NONE): "cmd_delete",
    (Qt.Key.Key_Backspace, _CTRL): "cmd_deleteWordLeft",
    (Qt.Key.Key_Delete, _CTRL): "cmd_deleteWordRight",
    (Qt.Key.Key_Return, _NONE): "cmd_newline",
    (Qt.Key.Key_Enter, _NONE): "cmd_newline",
    (Qt.Key.Key_Tab, _NONE): "cmd_indent",
    (Qt.Key.Key_Backtab, _SHIFT): "cmd_dedent",
}
EDITOR_COMMANDS = {
    "cmd_left": "charLeft", "cmd_right": "charRight", "cmd_linePrevious": "lineUp",
    "cmd_lineNext": "lineDown", "cmd_home": "vCHome", "cmd_end": "lineEnd",
    "cmd_documentHome": "documentStart", "cmd_documentEnd": "documentEnd", "cmd_pageUp": "pageUp",
    "cmd_pageDown": "pageDown", "cmd_selectCharPrevious": "charLeftExtend",
    "cmd_selectCharNext": "charRightExtend", "cmd_selectLinePrevious": "lineUpExtend",
    "cmd_selectLineNext": "lineDownExtend", "cmd_selectHome": "vCHomeExtend",
    "cmd_selectEnd": "lineEndExtend", "cmd_selectPageUp": "pageUpExtend",
    "cmd_selectPageDown": "pageDownExtend", "cmd_selectDocumentHome": "documentStartExtend",
    "cmd_selectDocumentEnd": "documentEndExtend", "cmd_wordLeft": "wordLeft",
    "cmd_endOfWord": "wordRightEnd", "cmd_selectWordLeft": "wordLeftExtend",
    "cmd_endOfWordExtend": "wordRightEndExtend", "cmd_backSmart": "deleteBack", "cmd_delete": "clear",
    "cmd_deleteWordLeft": "delWordLeft", "cmd_deleteWordRight": "delWordRight", "cmd_newline": "newLine",
    "cmd_indent": "tab", "cmd_dedent": "backTab",
}
# Commands that drive the recorder itself aren't recorded.
NOT_RECORDED = {"cmd_startMacroMode", "cmd_pauseMacroMode", "cmd_stopMacroMode", "cmd_executeLastMacro",
                "cmd_saveMacroToToolbox", "cmd_macroNew"}


_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def js_date(now):
    """JavaScript's Date() string (English whatever the locale)."""
    offset = now.strftime("%z") or "+0000"
    return (f"{_DAYS[now.weekday()]} {_MONTHS[now.month - 1]} {now.day:02d} {now.year} "
            f"{now:%H:%M:%S} GMT{offset} ({now.tzname()})")


def js_string(text):
    """_finishTextMacro's escaping, plus newlines (the JS literal must
    stay on one line)."""
    return (text.replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n")
            .replace("\r", "\\r").replace("\t", "\\t"))


class MacroRecorder(QObject):
    """MacroRecorder: mode stopped/recording/paused; the macro as lines."""

    modeChanged = Signal(str)
    message = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.mode = STOPPED
        self.current_macro = []
        self._text = ""
        self._suspended = 0

    def suspend(self):
        """suspendRecording: what a running macro does isn't recorded."""
        self._suspended += 1

    def resume(self):
        self._suspended = max(0, self._suspended - 1)

    def start(self):
        if self.mode != PAUSED:
            date = js_date(datetime.datetime.now().astimezone())
            self.current_macro = [f"// Macro recorded on: {date}\n",
                                  f"komodo.assertMacroVersion({CURRENT_MACRO_VERSION});\n",
                                  "if (komodo.view) { komodo.view.setFocus(); }\n"]
            self._text = ""
        self._set_mode(RECORDING)
        self.message.emit("Recording Macro")

    def stop(self, quiet=False):
        self._finish_text()
        self._set_mode(STOPPED)
        if not quiet:
            self.message.emit("Macro Recorded")

    def pause(self):
        self.stop()
        self._set_mode(PAUSED)

    def _set_mode(self, mode):
        self.mode = mode
        self.modeChanged.emit(mode)

    def _finish_text(self):
        if self._text:
            self.current_macro.append(f"komodo.view.selection = '{js_string(self._text)}';\n")
            self._text = ""

    def record_part(self, part_type, name):
        """recordPartInvocation: a toolbox tool run while recording, as
        a lookup by name (the macro refers to the tool, so it can change)."""
        if self.mode != RECORDING or self._suspended:
            return
        self._finish_text()
        name = js_string(name)
        self.current_macro.append(
            f"_part = komodo.findPart('{part_type}', '{name}')\n"
            f"if (!_part) {{alert(\"Couldn't find a {part_type} called '{name}' when executing macro.\"); return\n}}\n"
            "ko.projects.invokePart(_part);\n")

    def append_command(self, command):
        if self.mode != RECORDING or command in NOT_RECORDED or self._suspended:
            return
        self._finish_text()
        self.current_macro.append(f"ko.commands.doCommand('{command}')\n")

    def record_key(self, char):
        if self.mode == RECORDING and not self._suspended:
            self._text += char

    def record_typed(self, ch):
        """charAdded: typed text (Return and Tab come as commands)."""
        char = chr(ch) if isinstance(ch, int) else ch
        if char not in "\r\n\t":
            self.record_key(char)

    def record_key_event(self, key, modifiers):
        """An editor key Komodo would have run as a command. True if recorded."""
        mods = modifiers & (_CTRL | _SHIFT | Qt.KeyboardModifier.AltModifier)
        command = KEY_COMMANDS.get((key, mods))
        if command is None:
            return False
        self.append_command(command)
        return True

    def code(self):
        return "".join(self.current_macro)


class KeyRecorder(QObject):
    """An editor's movement and deletion keys, recorded as commands."""

    def __init__(self, recorder, parent=None, scheme_command=None):
        """scheme_command(event): the command the key runs through the
        keybinding scheme instead (recorded when it runs), or None."""
        super().__init__(parent)
        self.recorder = recorder
        self.scheme_command = scheme_command or (lambda _event: None)

    def eventFilter(self, obj, event):
        if (self.recorder.mode == RECORDING and event.type() == event.Type.KeyPress
                and self.scheme_command(event) is None):
            self.recorder.record_key_event(event.key(), event.modifiers())
        return False


# ---- Running -------------------------------------------------------------

class MacroError(Exception):
    pass


# What add-ons give macros (Addon.register_macro_global and
# register_macro_script): Komodo add-ons put JavaScript objects on the
# window that their own macros call (zendutils.addView();), and ship
# macros qtedit can't parse, which they run in Python instead.
GLOBALS = {}  # name -> object whose methods a "name.method();" line calls
SCRIPTS = {}  # normalized macro code -> callable()


def normalize_script(code):
    """The code with each line's indentation and trailing blanks, and
    blank lines, gone: what register_macro_script matches."""
    return "\n".join(line.strip() for line in code.splitlines() if line.strip())


_STATEMENT_RES = [
    ("comment", re.compile(r"^\s*//.*$")),
    ("version", re.compile(r"^\s*komodo\.assertMacroVersion\((\d+)\);?\s*$")),
    ("focus", re.compile(r"^\s*if \(komodo\.view\) \{ komodo\.view\.setFocus\(\);? \}\s*$")),
    ("command", re.compile(r"^\s*(?:ko\.commands\.doCommand|komodo\.doCommand)\(\s*(['\"])(\w+)\1\s*\);?\s*$")),
    ("text", re.compile(r"^\s*komodo\.view\.selection\s*=\s*'((?:[^'\\]|\\.)*)';?\s*$")),
    ("paste_open", re.compile(r"^\s*setTimeout\(function\(\) \{\s*$")),
    ("paste_close", re.compile(r"^\s*\}, \d+\); // cmd_paste is async\s*$")),
    ("blank", re.compile(r"^\s*$")),
    # A trigger macro's answer (presave, preclose, quit: true cancels).
    ("return", re.compile(r"^\s*return\s+(true|false)\s*;?\s*$")),
    ("call", re.compile(r"^\s*(\w+)\.(\w+)\(\);?\s*$")),
]
_BLOCK_COMMENT_RE = re.compile(r"^[ \t]*/\*(?:(?!\*/).)*\*/[ \t]*$", re.M | re.S)
_JS_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "\\": "\\", "'": "'", '"': '"'}


def js_unescape(text):
    return re.sub(r"\\(.)", lambda m: _JS_ESCAPES.get(m.group(1), m.group(1)), text)


def parse(code):
    """[(kind, value)] for the statements a recording consists of; a
    MacroError names the first other line."""
    # Block comments on lines of their own (add-on macros' headers),
    # kept as blank lines so the numbers stay right.
    code = _BLOCK_COMMENT_RE.sub(lambda m: "\n" * m.group().count("\n"), code)
    steps = []
    for number, line in enumerate(code.splitlines(), 1):
        for kind, regex in _STATEMENT_RES:
            match = regex.match(line)
            if match is None:
                continue
            if kind == "version":
                if int(match.group(1)) > CURRENT_MACRO_VERSION:
                    raise MacroError(f"This macro needs macro version {match.group(1)}.")
            elif kind == "command":
                steps.append(("command", match.group(2)))
            elif kind == "text":
                steps.append(("text", js_unescape(match.group(1))))
            elif kind == "focus":
                steps.append(("focus", None))
            elif kind == "return":
                steps.append(("return", match.group(1) == "true"))
            elif kind == "call":
                target = GLOBALS.get(match.group(1))
                method = getattr(target, match.group(2), None) if target is not None else None
                if not callable(method) or match.group(2).startswith("_"):
                    continue  # not an add-on's: the line isn't one qtedit runs
                steps.append(("call", method))
            break
        else:
            raise MacroError(f"qtedit can only run recorded macros; line {number} is not one: {line.strip()}")
    return steps


def is_recording(code):
    """Whether run() takes the macro: an add-on's replacement, or only
    the statements a recording consists of."""
    if normalize_script(code) in SCRIPTS:
        return True
    try:
        parse(code)
    except MacroError:
        return False
    return True


def run(code, editor, run_command, focus=None):
    """executeMacro: one undo action, folds opened first, then each step.
    Returns what a "return true;" / "return false;" step answers (False
    without one)."""
    script = SCRIPTS.get(normalize_script(code))
    if script is not None:
        return bool(script())
    steps = parse(code)
    if editor is not None:
        editor.beginUndoAction()
    try:
        if editor is not None:
            for line in range(editor.lineCount()):
                if (editor.foldLevel(line) & 0x2000) and not editor.foldExpanded(line):
                    editor.toggleFold(line)
        for kind, value in steps:
            if kind == "return":
                return value
            if kind == "focus":
                if focus is not None:
                    focus()
            elif kind == "call":
                value()
            elif kind == "text":
                if editor is not None:
                    editor.replaceSel(value)
            elif value in EDITOR_COMMANDS:
                if editor is not None:
                    getattr(editor, EDITOR_COMMANDS[value])()
            else:
                run_command(value)
    finally:
        if editor is not None:
            editor.endUndoAction()
    return False

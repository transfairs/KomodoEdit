"""The Console widget of the bottom pane (src/modules/console: console.js,
auto-complete.js, observer.js, console.less).

Komodo's console evaluated JavaScript in the main window and showed what
Komodo and its add-ons wrote with console.log/warn/error. qtedit's
add-ons are Python, so this one evaluates Python in the window's
namespace (`window`, `editor`, `prefs`, `addons`) and shows qtedit's log
messages (the logging module, warnings and up, as they happen; add-ons
log with logging.getLogger(...)).

As in Komodo: Enter runs the input (Shift+Enter starts a new line, the
box grows to five lines), Up/Down on the first/last line go through the
history (console_history, 50 entries), Tab in leading whitespace indents
by four spaces, and while typing a name the matching attributes are
suggested (Up/Down choose, Enter takes one, Tab the common prefix, Esc
closes). /clear clears the output, /windows lists the windows to pick
the one input runs in. Results and log lines show their type; objects,
long values and tracebacks expand.
"""
import builtins
import collections
import contextlib
import datetime
import io
import json
import logging
import re
import traceback

from PySide6.QtCore import QObject, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QTextOption
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QPlainTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

HISTORY_PREF = "console_history"
HISTORY_SIZE = 50
MAX_ROWS = 2000
COMPLETION_DELAY = 150  # auto-complete.js delay

# console.less: each row's marker and its color.
MARKERS = {
    "input": (">", "state-ok"), "output": ("<", "state-info"), "log": ("log", "state-info"),
    "debug": ("dbg", "state-info"), "info": ("nfo", "state-info"), "warning": ("wrn", "state-warning"),
    "warn": ("wrn", "state-warning"), "error": ("err", "state-error"), "exception": ("exc", "state-error"),
}
# console.less .type-*: average(@foreground, X).
TYPE_TINTS = {
    "string": "#00FF00", "number": "#FFFF00", "object": "#00FFFF", "array": "#7D00FF",
    "undefined": "#969696", "boolean": "#FF00FF", "function": "#0000FF", "exception": "#FF0000",
}
LOG_KINDS = {logging.DEBUG: "debug", logging.INFO: "info", logging.WARNING: "warn",
             logging.ERROR: "error", logging.CRITICAL: "error"}


# The log ------------------------------------------------------------------------

class _LogBridge(QObject):
    """observer.js's console-api-log-event observer: log records, handed
    to the panes in the GUI thread."""
    record = Signal(str, str, object)  # kind, text, datetime


class _Handler(logging.Handler):
    def __init__(self, bridge):
        super().__init__(logging.WARNING)
        self.bridge = bridge
        self.buffer = collections.deque(maxlen=200)
        self.setFormatter(logging.Formatter("%(name)s: %(message)s"))

    def emit(self, record):
        try:
            kind = LOG_KINDS.get(record.levelno, "log")
            text = self.format(record)
            when = datetime.datetime.fromtimestamp(record.created)
            self.buffer.append((kind, text, when))
            self.bridge.record.emit(kind, text, when)
        except Exception:  # noqa: BLE001 - logging must not fail
            self.handleError(record)


_handler = None


def install_log_handler():
    """The handler the panes listen to (once, on the root logger)."""
    global _handler
    if _handler is None:
        _handler = _Handler(_LogBridge())
        logging.getLogger().addHandler(_handler)
    return _handler


# Formatting ---------------------------------------------------------------------

def type_name(value):
    """_getType, in Python's terms."""
    if value is None:
        return "none"
    if isinstance(value, BaseException):
        return "exception"
    return type(value).__name__.lower()


def type_class(value):
    """Which console.less .type-* color a value gets."""
    if value is None:
        return "undefined"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float, complex)):
        return "number"
    if isinstance(value, (str, bytes)):
        return "string"
    if isinstance(value, (list, tuple, set, frozenset)):
        return "array"
    if isinstance(value, BaseException):
        return "exception"
    if callable(value):
        return "function"
    return "object"


def ellipsis(text, length=50):
    """_ellipsis."""
    if len(text) <= length and "\n" not in text:
        return text
    text = text.replace("\n", " ")
    if len(text) > length:
        text = text[:length] + " .."
    return text


def _safe_repr(value):
    try:
        return repr(value)
    except Exception:  # noqa: BLE001
        return "<inaccessible>"


def is_expandable(value):
    """formatComplex's objects: what has members to list."""
    if value is None or isinstance(value, (bool, int, float, complex, str, bytes)):
        return False
    if callable(value) and not hasattr(value, "__dict__"):
        return False
    return True


def members(value):
    """_keysSorted: (key, value, inherited) for the members of a value:
    a dict's items, a sequence's items, else its attributes."""
    if isinstance(value, dict):
        items = list(value.items())
        try:
            items.sort(key=lambda kv: str(kv[0]))
        except Exception:  # noqa: BLE001
            pass
        return [(_safe_repr(k), v, False) for k, v in items]
    if isinstance(value, (list, tuple)):
        return [(str(i), v, False) for i, v in enumerate(value)]
    if isinstance(value, (set, frozenset)):
        return [(str(i), v, False) for i, v in enumerate(sorted(value, key=_safe_repr))]
    own = set(getattr(value, "__dict__", {}) or {})
    result = []
    for name in sorted(dir(value)):
        try:
            member = getattr(value, name)
        except Exception:  # noqa: BLE001
            member = _Inaccessible()
        result.append((name, member, name not in own))
    return result


class _Inaccessible:
    def __repr__(self):
        return "<inaccessible>"


def summary(value):
    """formatComplex's one-line form: {k: v, ..} for the first four
    members, else the (shortened) repr."""
    if isinstance(value, (dict, list, tuple, set, frozenset)):
        start, end = ("[", "]") if isinstance(value, (list, tuple)) else ("{", "}")
        parts = []
        for count, (key, member, _inherited) in enumerate(members(value)):
            if count == 4:
                parts.append("..")
                break
            text = (_safe_repr(member) if not is_expandable(member)
                    else type(member).__name__)
            text = ellipsis(text, 10)
            parts.append(text if isinstance(value, (list, tuple, set, frozenset)) else f"{key}: {text}")
        return start + ", ".join(parts) + end
    return ellipsis(_safe_repr(value))


# The widget ---------------------------------------------------------------------

class ConsoleInput(QPlainTextEdit):
    """#input: one to five lines high, as the text needs."""

    submitted = Signal()
    navigate = Signal(int)  # history: -1 up, +1 down
    completion_key = Signal(object)  # key events the suggestions take

    LINES = 5

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("console-input")
        self.setWordWrapMode(QTextOption.WrapMode.NoWrap)
        self.setFrameShape(QPlainTextEdit.Shape.NoFrame)
        self.setTabChangesFocus(False)
        self.textChanged.connect(self._fit)
        self.suggesting = lambda: False
        self._fit()

    line_px = 0  # console.less #input { line-height: 1.5rem }; 0: the font's

    def set_line_height(self, px):
        """Lines `px` high: the text centred in the first line's box, as
        CSS line-height does (QPlainTextEdit only has the font's spacing,
        which the further lines keep)."""
        self.line_px = px
        self.document().setDocumentMargin(0)
        self._fit()

    def _fit(self):
        lines = min(max(self.document().blockCount(), 1), self.LINES)
        line_height = self.fontMetrics().lineSpacing()
        margins = self.contentsMargins()
        if self.line_px:
            half_leading = max(0, (self.line_px - line_height + 1) // 2)
            self.setViewportMargins(0, half_leading, 0, 0)
            self.setFixedHeight(self.line_px + (lines - 1) * line_height
                                + margins.top() + margins.bottom())
            return
        self.setFixedHeight(lines * line_height + 2 * int(self.document().documentMargin())
                            + margins.top() + margins.bottom())

    def caret_line(self):
        return self.textCursor().blockNumber() + 1

    def caret_value(self):
        """The text of the caret's line up to the caret."""
        cursor = self.textCursor()
        return cursor.block().text()[:cursor.positionInBlock()]

    def keyPressEvent(self, event):
        key = event.key()
        if self.suggesting() and key in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Escape,
                                         Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab) \
                and not (key in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                         and event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self.completion_key.emit(event)
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) \
                and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.submitted.emit()
            return
        if key == Qt.Key.Key_Up and self.caret_line() == 1:
            self.navigate.emit(-1)
            return
        if key == Qt.Key.Key_Down and self.caret_line() == self.document().blockCount():
            self.navigate.emit(1)
            return
        if key == Qt.Key.Key_Tab:
            cursor = self.textCursor()
            if not self.caret_value().strip() and not cursor.hasSelection():
                cursor.insertText("    ")
            return
        if key == Qt.Key.Key_Return:  # Shift+Enter: a new line
            self.textCursor().insertText("\n")
            return
        super().keyPressEvent(event)


class ConsolePane(QWidget):
    """#console and its input bar."""

    def __init__(self, window, prefs, parent=None):
        super().__init__(parent)
        from qtedit.skin.css import komodo_stylesheet, load_colors
        self.setObjectName("console-widget")
        self.window = window
        self.target = window  # /windows picks another
        self.prefs = prefs
        self.namespace = {"__name__": "__console__", "__builtins__": builtins}
        try:
            self.history = json.loads(prefs.get(HISTORY_PREF) or "[]")
        except ValueError:
            self.history = []
        self.history_pos = -1
        colors = load_colors()
        self._fg = QColor(colors.get("foreground", "#cccccc"))
        self._colors = {name: QColor(colors.get(name, "#cccccc"))
                        for name in ("state-ok", "state-info", "state-warning", "state-error")}
        mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        # console.less: font-size 0.9rem, line-height 1.5rem.
        rem = self.font().pointSizeF() * self.logicalDpiY() / 72
        mono.setPixelSize(round(0.9 * rem))
        line_px = round(1.5 * rem)
        css = komodo_stylesheet()

        self.output = QTreeWidget()
        self.output.setObjectName("console-output")
        self.output.setColumnCount(3)
        self.output.setHeaderHidden(True)
        self.output.setRootIsDecorated(True)
        self.output.setUniformRowHeights(False)
        self.output.setWordWrap(True)
        self.output.setFont(mono)
        # #console is an .editor-field.
        self.output.setStyleSheet(
            f"QTreeWidget#console-output {{ border: 0;"
            f" background: {css.value('.editor-field', 'background', '#2c2c33')}; }}")
        self.output.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        header = self.output.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.output.itemExpanded.connect(self._expand)

        # #input-wrapper:before: "> " in the body's (UI) font, bold,
        # 0.9rem, on a 1.5rem line.
        prompt = QLabel("> ")
        prompt.setObjectName("console-prompt")
        bold = QFont(self.font())
        bold.setPixelSize(round(0.9 * rem))
        bold.setBold(True)
        prompt.setFont(bold)
        prompt.setStyleSheet(f"color: {self._colors['state-ok'].name()};")
        prompt.setFixedHeight(line_px)
        prompt.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.input = ConsoleInput()
        self.input.setFont(mono)
        self.input.set_line_height(line_px)
        self.input.setStyleSheet("QPlainTextEdit#console-input { background: transparent; border: 0; }")
        self.input.submitted.connect(self.execute)
        self.input.navigate.connect(self._history)
        self.input.textChanged.connect(self._schedule_suggestions)
        self.input.completion_key.connect(self._completion_key)
        self.input.suggesting = lambda: self.suggestions.isVisible()
        # form.widgetToolbarWrap { padding: 0 4px } around #input-wrapper
        # { margin: 4px; padding-left: 1rem }, the prompt pulled back by
        # its margin-left: -0.8rem: 11px in. The bar is 31px high in
        # Komodo, 1px more than the margins and line add up to.
        bar_widget = QWidget()
        bar_widget.setObjectName("console-bar")
        bar_widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        bar_widget.setStyleSheet(
            f"QWidget#console-bar {{ background: {css.value('.widgetToolbarWrap', 'background', '#202024')}; }}")
        bar = QHBoxLayout(bar_widget)
        bar.setContentsMargins(8 + round(0.2 * rem), 4, 8, 5)
        bar.setSpacing(0)
        bar.addWidget(prompt, 0, Qt.AlignmentFlag.AlignTop)
        bar.addWidget(self.input, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.output, 1)
        layout.addWidget(bar_widget)

        self.suggestions = QListWidget(self)
        self.suggestions.setObjectName("console-suggestions")
        self.suggestions.setFont(mono)
        self.suggestions.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # .autocomplete-suggestions: a box of its own over the output.
        self.suggestions.setStyleSheet(
            f"QListWidget#console-suggestions {{ background: {colors.get('widget', '#2b2b2b')};"
            f" color: {colors.get('foreground', '#cccccc')};"
            f" border: 1px solid {colors.get('border', '#444444')}; }}"
            f" QListWidget#console-suggestions::item:selected {{"
            f" background: {colors.get('selected', '#3d6ec2')};"
            f" color: {colors.get('selected-foreground', '#ffffff')}; }}")
        self.suggestions.itemClicked.connect(lambda item: self._select_completion(item.text()))
        self.suggestions.hide()
        self._suggest_timer = QTimer(self)
        self._suggest_timer.setSingleShot(True)
        self._suggest_timer.setInterval(COMPLETION_DELAY)
        self._suggest_timer.timeout.connect(self._suggest)
        self._last_value = None

        handler = install_log_handler()
        for kind, text, when in list(handler.buffer):
            self.print(kind, text, plain=True, when=when)
        handler.bridge.record.connect(self._log_record)

    def _log_record(self, kind, text, when):
        self.print(kind, text, plain=True, when=when)

    def focus(self):
        self.input.setFocus()

    # Output ----------------------------------------------------------------

    def _tint(self, kind):
        tint = QColor(TYPE_TINTS[kind])
        return QColor((self._fg.red() + tint.red()) // 2, (self._fg.green() + tint.green()) // 2,
                      (self._fg.blue() + tint.blue()) // 2)

    def print(self, kind, data, plain=False, when=None):
        """print: a row for `data`, as text (plain) or formatted by type."""
        item = QTreeWidgetItem()
        marker, color = MARKERS.get(kind, MARKERS["log"])
        item.setText(0, marker)
        item.setForeground(0, self._colors[color])
        font = QFont(self.output.font())
        font.setBold(True)
        item.setFont(0, font)
        item.setTextAlignment(0, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        when = when or datetime.datetime.now()
        item.setText(2, when.strftime("%H:%M:%S ") + f"{when.microsecond // 1000:03d}ms")
        dim = QColor(self._fg)
        dim.setAlphaF(0.6)
        item.setForeground(2, dim)
        if plain:
            item.setText(1, str(data))
            item.setForeground(1, self._fg)
        elif kind == "exception":
            self._format_exception(item, data)
        else:
            self._format(item, data)
        if kind == "exception":
            italic = QFont(self.output.font())
            italic.setItalic(True)
            item.setFont(1, italic)
        self._add_row(item)
        return item

    def _add_row(self, item):
        bar = self.output.verticalScrollBar()
        at_end = bar.value() >= bar.maximum() - 5
        self.output.addTopLevelItem(item)
        while self.output.topLevelItemCount() > MAX_ROWS:
            self.output.takeTopLevelItem(0)
        if at_end:
            self.output.scrollToBottom()

    def _format(self, item, value):
        """formatComplex: "Type value", expandable for objects and long
        values."""
        kind = type_class(value)
        name = type(value).__name__
        text = summary(value)
        item.setText(1, f"{name} {text}" if value is not None else "None")
        item.setForeground(1, self._tint(kind))
        if is_expandable(value):
            item.setData(1, Qt.ItemDataRole.UserRole, ("members", value))
            item.addChild(QTreeWidgetItem(["", "..."]))
        elif text != _safe_repr(value):
            child = QTreeWidgetItem(["", _safe_repr(value)])
            italic = QFont(self.output.font())
            italic.setItalic(True)
            child.setFont(1, italic)
            item.addChild(child)

    def _format_exception(self, item, exc):
        """formatException: the message (file, line), the stack trace
        below."""
        frames = traceback.extract_tb(exc.__traceback__)
        # From the console's input on (not the console's own frames).
        first = next((i for i, f in enumerate(frames) if f.filename == "<console>"), 0)
        frames = frames[first:]
        where = f" (file: {frames[-1].filename}, line: {frames[-1].lineno})" if frames else ""
        item.setText(1, f"{type(exc).__name__}: {exc}{where}")
        item.setForeground(1, self._tint("exception"))
        if frames:
            item.addChild(QTreeWidgetItem(["", "  Stack Trace:"]))
            for line in traceback.format_list(frames):
                item.addChild(QTreeWidgetItem(["", "    " + line.rstrip()]))

    def _expand(self, item):
        """The checkbox's click: the members, on first expanding."""
        data = item.data(1, Qt.ItemDataRole.UserRole)
        if not data or data[0] != "members":
            return
        item.setData(1, Qt.ItemDataRole.UserRole, None)
        item.takeChildren()
        for key, member, inherited in members(data[1]):
            child = QTreeWidgetItem()
            self._format(child, member)
            child.setText(1, f"{key}: {child.text(1)}")
            if inherited:  # li.prototype
                font = QFont(self.output.font())
                font.setItalic(True)
                child.setFont(1, font)
                color = child.foreground(1).color()
                color.setAlphaF(0.6)
                child.setForeground(1, color)
            item.addChild(child)

    def clear(self):
        self.output.clear()

    # Input -----------------------------------------------------------------

    def execute(self):
        """execute: the input's commands, or its Python."""
        text = self.input.toPlainText()
        self.suggestions.hide()
        if text == "/clear":
            self.clear()
            self.print("output", "Console Cleared", plain=True)
        elif text == "/windows":
            self._list_windows()
        else:
            self.print("input", text, plain=True)
            if text.strip():
                self._run(text)
        if text.strip():
            self.history.insert(0, text)
            self.history = self.history[:HISTORY_SIZE]
            self.prefs.set(HISTORY_PREF, json.dumps(self.history))
        self.history_pos = -1
        self.input.clear()

    def _update_namespace(self):
        from qtedit import addons
        target = self.target
        self.namespace["window"] = target
        editor = getattr(target, "_editor", None)
        self.namespace["editor"] = editor() if callable(editor) else None
        self.namespace["prefs"] = self.prefs
        self.namespace["addons"] = addons.manager()

    def _run(self, source):
        """win.eval: an expression's value is printed; print() output is
        logged."""
        self._update_namespace()
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                try:
                    code = compile(source, "<console>", "eval")
                except SyntaxError:
                    code = None
                if code is not None:
                    result = eval(code, self.namespace)  # noqa: S307 - the user's console input
                else:
                    exec(compile(source, "<console>", "exec"), self.namespace)  # noqa: S102
                    result = None
        except Exception as exc:  # noqa: BLE001 - shown in the console
            self._flush(out)
            self.print("exception", exc)
            return
        self._flush(out)
        if result is not None:
            self.namespace["_"] = result
            self.print("output", result)

    def _flush(self, out):
        text = out.getvalue()
        if text:
            self.print("log", text.rstrip("\n"), plain=True)

    def _list_windows(self):
        """/windows: the open windows; double-click one to run input in it."""
        from qtedit import windows
        item = self.print("output", "Windows (double-click to select):", plain=True)
        for window in windows.open_windows():
            child = QTreeWidgetItem(["", window.windowTitle() or "unnamed"])
            child.setData(1, Qt.ItemDataRole.UserRole, ("window", window))
            item.addChild(child)
        item.setExpanded(True)
        with contextlib.suppress(RuntimeError, TypeError):
            self.output.itemDoubleClicked.disconnect(self._pick_window)
        self.output.itemDoubleClicked.connect(self._pick_window)

    def _pick_window(self, item, _column):
        data = item.data(1, Qt.ItemDataRole.UserRole)
        if data and data[0] == "window":
            self.target = data[1]
            self.print("output", f"Selected window: {data[1].windowTitle()}", plain=True)

    def _history(self, step):
        """onKeyNav Up/Down: older (-1) or newer (+1) input."""
        if step < 0:
            if self.history_pos + 1 < len(self.history):
                self.history_pos += 1
                self.input.setPlainText(self.history[self.history_pos])
        else:
            if self.history_pos - 1 >= 0:
                self.history_pos -= 1
                self.input.setPlainText(self.history[self.history_pos])
            else:
                self.history_pos = -1
                self.input.clear()
        self.input.moveCursor(self.input.textCursor().MoveOperation.End)

    # Suggestions -----------------------------------------------------------

    def completions(self, scope):
        """completions: the names of a dotted scope ("" for the
        namespace), only for plain names (nothing runs but attribute
        lookups)."""
        self._update_namespace()
        if not scope:
            return sorted(set(self.namespace) | set(dir(builtins)))
        if not re.match(r"^[\w\s.\[\]'\"]+$", scope):
            return []
        try:
            value = eval(scope, self.namespace)  # noqa: S307
        except Exception:  # noqa: BLE001
            return []
        return sorted(dir(value))

    def auto_complete(self, text):
        """autoComplete: the completions of the last name in `text`, in
        the list's order (reversed: the best one last, by the input)."""
        match = re.search(r"([\w.]*)$", text)
        parts = match.group(1).split(".") if match else [""]
        scope, pattern = ".".join(parts[:-1]), parts[-1].lower()
        found = [c for c in self.completions(scope) if c.lower().startswith(pattern)]
        if not pattern and scope == "":
            return []
        if not pattern:
            found = [c for c in found if not c.startswith("_")]
        if len(found) == 1 and found[0] == parts[-1]:
            return []
        return list(reversed(found))

    def _schedule_suggestions(self):
        value = self.input.caret_value()
        if value != self.input.toPlainText() or not value:
            self.suggestions.hide()
            self._last_value = value
            return
        if value != self._last_value:
            self._last_value = value
            self._suggest_timer.start()

    def _suggest(self):
        value = self.input.caret_value()
        completions = self.auto_complete(value) if value == self.input.toPlainText() else []
        if not completions:
            self.suggestions.hide()
            return
        self.suggestions.clear()
        self.suggestions.addItems(completions)
        self.suggestions.setCurrentRow(len(completions) - 1)
        rows = min(len(completions), 10)
        height = rows * self.suggestions.sizeHintForRow(0) + 4
        width = min(max(self.suggestions.sizeHintForColumn(0) + 30, 160), self.width())
        x = self.input.geometry().left() + self.input.cursorRect().left()
        x = max(0, min(x, self.width() - width))
        self.suggestions.setGeometry(x, max(0, self.input.geometry().top() - height), width, height)
        self.suggestions.show()
        self.suggestions.raise_()
        self.suggestions.scrollToBottom()

    def _completion_key(self, event):
        key = event.key()
        rows = self.suggestions.count()
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            row = self.suggestions.currentRow() + (1 if key == Qt.Key.Key_Down else -1)
            if 0 <= row < rows:
                self.suggestions.setCurrentRow(row)
        elif key == Qt.Key.Key_Escape:
            self.suggestions.hide()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            item = self.suggestions.currentItem()
            if item is not None:
                self._select_completion(item.text())
            self.suggestions.hide()
        elif key == Qt.Key.Key_Tab:
            completions = [self.suggestions.item(i).text() for i in range(rows)]
            prefix = completions[-1] if completions else ""
            while prefix and not all(c.startswith(prefix) for c in completions):
                prefix = prefix[:-1]
            if prefix:
                self._select_completion(prefix)

    def _select_completion(self, value):
        """onSelectCompletion: the last name replaced by `value`."""
        cursor = self.input.textCursor()
        line = self.input.caret_value()
        match = re.search(r"([\w.]*)$", line)
        typed = match.group(1) if match else ""
        name = typed.rsplit(".", 1)[-1]
        for _ in range(len(name)):
            cursor.deletePreviousChar()
        cursor.insertText(value)
        self.input.setTextCursor(cursor)
        self._last_value = self.input.caret_value()
        self._suggest_timer.stop()
        self.suggestions.hide()
        self.input.setFocus()

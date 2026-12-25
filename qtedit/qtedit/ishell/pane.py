"""The Interactive Shell's bottom pane tab ("<Language> Shell"), after
Komodo IDE's interactive debug session tab: the terminal view with the
prompts in its margin and the input colored as the language, a Clear
Buffer and a Stop button; and ShellManager, a window's shells and their
commands (ko.dbg.invocation.interactiveShell / toggleInteractiveShell).
"""

import itertools
import os

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QKeySequence
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMessageBox, QVBoxLayout, QWidget

from qtedit import dialogs, ishell
from qtedit.debugger.panes import tool_button

OUTPUT_INDICATOR = 10  # the program's output: the default text color
STDERR_INDICATOR = 11  # stderr: red
PROMPT_MARGIN = 1
INDIC_TEXTFORE = 17
SC_MARGIN_TEXT = 4
STYLE_LINENUMBER = 33
HISTORY_LIMIT = 500
# A tab closed this soon after its shell started stays (sessionEnd's
# minSessionTime: the shell failed to start).
MIN_SESSION_MS = 500

STATE_STARTING = "Starting"
STATE_READY = "Interactive"
STATE_RUNNING = "Running"
STATE_DONE = "Stopped"

_counter = itertools.count(1)


def _shell_view_class():
    from qtedit.editor import CodeEditor

    class ShellView(CodeEditor):
        """The shell's terminal view. Text before input_start is the
        session so far and can't be changed; the input is what follows."""

        _PREF_APPLIERS = {name: apply for name, apply in CodeEditor._PREF_APPLIERS.items()
                          if name not in ("showLineNumbers", "editFoldStyle", "editFoldLines", "editUseEdge",
                                          "editAutoWrapColumn", "scrollWidth", "scrollWidthTracking")}

        submitted = Signal(str)
        interruptRequested = Signal()
        endOfInput = Signal()

        def __init__(self, parent=None):
            super().__init__(parent)
            self.input_start = 0
            self.closed = False  # the shell ended: nothing is input any more
            self.history = []
            self._history_index = None
            self._history_draft = ""
            self.setEOLMode(2)  # SC_EOL_LF
            self.setCaretLineVisible(False)
            for margin in range(5):
                self.setMarginWidthN(margin, 0)
            self.setMarginTypeN(PROMPT_MARGIN, SC_MARGIN_TEXT)
            self.setMarginSensitiveN(PROMPT_MARGIN, False)
            self.indicSetStyle(OUTPUT_INDICATOR, INDIC_TEXTFORE)
            self.indicSetStyle(STDERR_INDICATOR, INDIC_TEXTFORE)
            self.indicSetFore(STDERR_INDICATOR, QColor("#e01b24"))
            self._apply_output_color()
            self.setScrollWidth(1)
            self.setScrollWidthTracking(True)
            self.updateUi.connect(self._guard)

        def set_line_numbers_visible(self, visible):
            super().set_line_numbers_visible(False)

        def apply_scheme(self):
            super().apply_scheme()
            self.setCaretLineVisible(False)
            self._apply_output_color()

        def _apply_output_color(self):
            from qtedit.schemes import colour_from_scintilla
            try:
                fore = colour_from_scintilla(int(self.styleFore(32)))  # STYLE_DEFAULT
            except Exception:
                fore = QColor("#000000")
            self.indicSetFore(OUTPUT_INDICATOR, fore)

        # The session so far is read only -----------------------------------

        def _guard(self, *_args):
            start = min(self.selectionStart(), self.selectionEnd())
            self.setReadOnly(self.closed or start < self.input_start)

        def _writable(self, run):
            read_only = self.readOnly()
            self.setReadOnly(False)
            try:
                return run()
            finally:
                self.setReadOnly(read_only)
                self._guard()
                # Undo is for typing the input, not for the session.
                self.emptyUndoBuffer()

        def input_text(self):
            return self.textRange(self.input_start, self.length()) if self.length() > self.input_start else ""

        def set_input(self, text):
            def run():
                self.setTargetRange(self.input_start, self.length())
                self.replaceTarget(text)
                self.gotoPos(self.length())
            self._writable(run)

        def append_output(self, text, category):
            """Output goes before the input (and the input's prompt) when
            there is a prompt or typed input; else at the end."""
            if not text:
                return

            def run():
                at = self.input_start
                line = self.lineFromPosition(at)
                prompt_line = bool(self.marginText(line)) and self.positionFromLine(line) == at
                data = text
                if prompt_line:
                    at = self.positionFromLine(line)
                    if not data.endswith("\n"):
                        data += "\n"
                elif at < self.length() and not data.endswith("\n"):
                    data += "\n"
                caret_at_end = self.currentPos() >= self.input_start
                offset = self.currentPos() - self.input_start
                self.insertText(at, data)
                size = len(data.encode("utf-8"))
                indicator = STDERR_INDICATOR if category == "stderr" else OUTPUT_INDICATOR
                self.setIndicatorCurrent(indicator)
                self.indicatorFillRange(at, size)
                self.input_start += size
                if caret_at_end:
                    self.gotoPos(self.input_start + offset)
                self.scrollCaret()
            self._writable(run)

        def show_prompt(self, prompt):
            """A prompt: a new line for the input, the prompt in the
            margin."""
            def run():
                typed = self.input_text()
                if typed:
                    # Typed ahead while the shell was busy: it stays input.
                    self.setTargetRange(self.input_start, self.length())
                    self.replaceTarget("")
                end = self.length()
                if end and self.charAt(end - 1) != ord("\n"):
                    self.insertText(end, "\n")
                    end = self.length()
                self.input_start = end
                line = self.lineFromPosition(end)
                self.marginSetText(line, prompt)
                self.marginSetStyle(line, STYLE_LINENUMBER)
                self._fit_margin(prompt)
                if typed:
                    self.insertText(end, typed)
                self.gotoPos(self.length())
            self._writable(run)

        def _fit_margin(self, prompt):
            width = self.textWidth(STYLE_LINENUMBER, prompt + " ")
            if width > self.marginWidthN(PROMPT_MARGIN):
                self.setMarginWidthN(PROMPT_MARGIN, width)

        def take_input(self, text=None):
            """The input line, entered: it becomes session text."""
            line_text = self.input_text() if text is None else text

            def run():
                if text is not None:
                    self.setTargetRange(self.input_start, self.length())
                    self.replaceTarget(text)
                line = self.lineFromPosition(self.input_start)
                prompt = self.marginText(line)
                self.insertText(self.length(), "\n")
                # A newline typed into an empty line moves the line's
                # margin text down with it: the prompt stays where it was.
                self.marginSetText(line + 1, "")
                if prompt:
                    self.marginSetText(line, prompt)
                    self.marginSetStyle(line, STYLE_LINENUMBER)
                self.input_start = self.length()
                self.gotoPos(self.length())
            self._writable(run)
            if line_text.strip() and (not self.history or self.history[-1] != line_text):
                self.history.append(line_text)
                del self.history[:-HISTORY_LIMIT]
            self._history_index = None
            return line_text

        def clear_buffer(self):
            """cmd_dbgInteractiveClearBuffer: the session text goes, the
            input stays."""
            typed = self.input_text()
            prompt = self.marginText(self.lineFromPosition(self.input_start))

            def run():
                self.marginTextClearAll()
                self.setText("")
                self.input_start = 0
                if prompt:
                    self.marginSetText(0, prompt)
                    self.marginSetStyle(0, STYLE_LINENUMBER)
                self.insertText(0, typed)
                self.gotoPos(self.length())
            self._writable(run)
            self.emptyUndoBuffer()

        def end_session(self):
            def run():
                if self.input_text():
                    self.setTargetRange(self.input_start, self.length())
                    self.replaceTarget("")
                line = self.lineFromPosition(self.length())
                if self.positionFromLine(line) == self.length():
                    self.marginSetText(line, "")
            self._writable(run)
            self.input_start = self.length()
            self.closed = True
            self.setReadOnly(True)

        # Keys ---------------------------------------------------------------

        def event(self, event):
            if event.type() == QEvent.Type.ShortcutOverride:
                key, modifiers = event.key(), event.modifiers()
                if modifiers == Qt.KeyboardModifier.ControlModifier and (
                        (key == Qt.Key.Key_C and self.selectionEmpty())
                        or (key == Qt.Key.Key_D and not self.input_text())):
                    event.accept()
                    return True
                if _is_edit_key(event):
                    # As a line edit does: the window's editor commands
                    # (which act on the file's editor) don't get these.
                    event.accept()
                    return True
            return super().event(event)

        def _on_input_line(self):
            return self.currentPos() >= self.input_start

        def keyPressEvent(self, event):
            key, modifiers = event.key(), event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
            control = Qt.KeyboardModifier.ControlModifier
            if modifiers == control and key == Qt.Key.Key_C and self.selectionEmpty():
                self.interruptRequested.emit()
                return
            if modifiers == control and key == Qt.Key.Key_D and not self.input_text():
                self.endOfInput.emit()
                return
            if event.matches(QKeySequence.StandardKey.Paste):
                self.paste()
                return
            if event.matches(QKeySequence.StandardKey.Cut):
                if min(self.selectionStart(), self.selectionEnd()) < self.input_start:
                    self.copy()
                else:
                    self.cut()
                return
            if self.autoCActive():
                super().keyPressEvent(event)
                return
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and modifiers in (
                    Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier):
                if not self.closed:
                    self.submitted.emit(self.take_input())
                return
            if key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and modifiers == Qt.KeyboardModifier.NoModifier \
                    and self._on_input_line() and "\n" not in self.input_text():
                self._recall(-1 if key == Qt.Key.Key_Up else 1)
                return
            if key == Qt.Key.Key_Home and modifiers in (Qt.KeyboardModifier.NoModifier,
                                                        Qt.KeyboardModifier.ShiftModifier) \
                    and self._on_input_line():
                if modifiers == Qt.KeyboardModifier.ShiftModifier:
                    self.setSelection(self.input_start, self.currentPos())
                else:
                    self.gotoPos(self.input_start)
                return
            if key == Qt.Key.Key_Backspace and self.selectionEmpty() and self.currentPos() <= self.input_start:
                return
            text = event.text()
            typed = (len(text) == 1 and text.isprintable()
                     and not modifiers & (control | Qt.KeyboardModifier.AltModifier))
            if (typed or key in (Qt.Key.Key_Tab, Qt.Key.Key_Backspace, Qt.Key.Key_Delete)) \
                    and not self.closed and min(self.selectionStart(), self.selectionEnd()) < self.input_start:
                # Typing in the session so far types at the end of the input.
                self.gotoPos(self.length())
                self.setReadOnly(False)
            super().keyPressEvent(event)

        def _recall(self, step):
            if not self.history:
                return
            if self._history_index is None:
                self._history_draft = self.input_text()
                index = len(self.history)
            else:
                index = self._history_index
            index += step
            if index < 0:
                index = 0
            if index >= len(self.history):
                self._history_index = None
                self.set_input(self._history_draft)
                return
            self._history_index = index
            self.set_input(self.history[index])

        def paste(self):
            """Pasted lines are entered one by one; the last, unfinished
            one stays input."""
            text = QGuiApplication.clipboard().text()
            if not text or self.closed:
                return
            text = text.replace("\r\n", "\n").replace("\r", "\n")
            if min(self.selectionStart(), self.selectionEnd()) < self.input_start:
                self.gotoPos(self.length())
            self._writable(lambda: self.replaceSel(text))
            lines = self.input_text().split("\n")
            if len(lines) == 1:
                return
            self.set_input(lines[0])
            first = self.take_input()
            owner = getattr(self, "pane", None)
            if owner is not None:
                owner.queue_lines(lines[1:])
            self.submitted.emit(first)

    return ShellView


_EDIT_SEQUENCES = (QKeySequence.StandardKey.Copy, QKeySequence.StandardKey.Cut, QKeySequence.StandardKey.Paste,
                   QKeySequence.StandardKey.SelectAll, QKeySequence.StandardKey.Undo,
                   QKeySequence.StandardKey.Redo)
_MOVE_KEYS = (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Home, Qt.Key.Key_End,
              Qt.Key.Key_Backspace, Qt.Key.Key_Delete, Qt.Key.Key_Return, Qt.Key.Key_Enter,
              Qt.Key.Key_PageUp, Qt.Key.Key_PageDown)


def _is_edit_key(event):
    """The keys a line edit keeps from the window's shortcuts: the
    clipboard, undo and select all; moving and deleting, also by word."""
    if any(event.matches(sequence) for sequence in _EDIT_SEQUENCES):
        return True
    modifiers = event.modifiers() & ~(Qt.KeyboardModifier.KeypadModifier | Qt.KeyboardModifier.ShiftModifier)
    plain = (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ControlModifier)
    return event.key() in _MOVE_KEYS and modifiers in plain


_ShellView = None


def make_view(parent=None):
    global _ShellView
    if _ShellView is None:
        _ShellView = _shell_view_class()
    return _ShellView(parent)


class ShellPane(QWidget):
    """One shell's tab."""

    closeRequested = Signal()
    ended = Signal()

    def __init__(self, language, prefs=None, cwd=None, parent=None):
        super().__init__(parent)
        self.language = language
        self.widget_id = f"ishell{next(_counter)}"
        self.label = f"{language} Shell"
        self._prefs = prefs
        self._queue = []
        self._pending_input = ""  # the unfinished last line of a paste
        self.started_at = None
        self.state = STATE_STARTING
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        bar = QFrame()
        bar.setObjectName("ishell-toolbar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(4, 2, 4, 2)
        row.setSpacing(2)
        self.interrupt_button = tool_button("pause2", "Interrupt the running code (Ctrl+C)", self.interrupt)
        self.stop_button = tool_button("stop2", "Stop the interactive shell", self.stop)
        self.clear_button = tool_button("trash", "Clear the contents of the Interactive Shell editor",
                                        self.clear_buffer)
        for button in (self.interrupt_button, self.stop_button, self.clear_button):
            row.addWidget(button)
        self.status = QLabel()
        self.status.setObjectName("ishell-status")
        row.addWidget(self.status, 1)
        self.close_button = tool_button("close", "Close this interactive shell's tab", self.closeRequested.emit)
        row.addWidget(self.close_button)
        layout.addWidget(bar)
        self.view = make_view(self)
        self.view.pane = self
        self.view.setObjectName("ishell-view")
        if prefs is not None:
            self.view.use_prefs(prefs)
        self.view.set_komodo_language(ishell.LANGUAGES[language].lexer)
        self.view.submitted.connect(self._on_submitted)
        self.view.interruptRequested.connect(self.interrupt)
        self.view.endOfInput.connect(self.end_input)
        layout.addWidget(self.view, 1)
        self.shell = ishell.ShellProcess(language, prefs, cwd, self)
        self.shell.output.connect(self.view.append_output)
        self.shell.ready.connect(self._on_ready)
        self.shell.finished.connect(self._on_finished)
        self.shell.failed.connect(lambda message: self.view.append_output(message + "\n", "stderr"))
        self._update()

    @property
    def cwd(self):
        return self.shell.cwd

    def start(self):
        from PySide6.QtCore import QElapsedTimer
        self.started_at = QElapsedTimer()
        self.started_at.start()
        self.shell.start()
        self._update()

    def is_running(self):
        return self.shell.is_running()

    def _on_ready(self, more, prompt):
        self.state = STATE_READY
        self.view.show_prompt(prompt)
        self._update()
        if self._queue:
            line = self._queue.pop(0)
            QTimer.singleShot(0, lambda: self._enter(line))
        elif self._pending_input:
            self.view.set_input(self._pending_input)
            self._pending_input = ""

    def _enter(self, line):
        if not self.shell.is_running():
            return
        self.view.take_input(line)
        self._on_submitted(line)

    def queue_lines(self, lines):
        """Pasted lines after the first: one per prompt; the last stays
        input when it's unfinished."""
        if lines and lines[-1] != "":
            last = lines.pop()
        else:
            last = ""
            if lines:
                lines.pop()
        self._queue.extend(lines)
        self._pending_input = last

    def _on_submitted(self, line):
        if not self.shell.is_running():
            return
        if self.shell.waiting:
            self.state = STATE_RUNNING
        self.shell.send(line)
        self._update()

    def interrupt(self):
        self._queue.clear()
        self._pending_input = ""
        self.shell.interrupt()

    def end_input(self):
        self.shell.close_input()

    def stop(self):
        """cmd_dbgInteractiveStop's kill."""
        self._queue.clear()
        self.shell.stop()

    def clear_buffer(self):
        self.view.clear_buffer()

    def _on_finished(self, exit_code):
        self.state = STATE_DONE
        self._queue.clear()
        self.view.end_session()
        self.view.append_output(f"\n{self.label} ended (exit code {exit_code}).\n"
                                if exit_code else f"\n{self.label} ended.\n", "stdout")
        self.view.setReadOnly(True)
        self._update()
        self.ended.emit()

    def session_was_short(self):
        return self.started_at is not None and self.started_at.elapsed() < MIN_SESSION_MS

    def _update(self):
        alive = self.state != STATE_DONE
        self.interrupt_button.setEnabled(alive and self.state == STATE_RUNNING)
        self.stop_button.setEnabled(self.shell.is_running())
        self.clear_button.setEnabled(alive)
        self.status.setText(f"{self.state}: {working_dir_label(self.cwd)}" if alive else self.state)
        self.status.setToolTip(self.cwd)

    def focus_view(self):
        QWidget.setFocus(self.view)

    def has_focus(self):
        focused = QGuiApplication.focusObject()
        return isinstance(focused, QWidget) and (focused is self or self.isAncestorOf(focused))


class ShellManager(QObject):
    """A window's interactive shells (ko.dbg.tabManager's interactive
    tabs) and the shell commands."""

    def __init__(self, window, prefs):
        super().__init__(window)
        self.window = window
        self._prefs = prefs
        self.panes = []

    # Finding --------------------------------------------------------------

    def find(self, language):
        """getInteractiveShell: the first running shell for the language."""
        for pane in self.panes:
            if pane.language == language and pane.state != STATE_DONE:
                return pane
        return None

    def current(self):
        """The shell whose tab has the focus, else the last one shown."""
        for pane in self.panes:
            if pane.has_focus():
                return pane
        return self.panes[-1] if self.panes else None

    # Commands -------------------------------------------------------------

    def default_language(self):
        return ishell.default_language(self._prefs)

    def can_start(self, language):
        return ishell.available(language, self._prefs)

    def start(self, language=None):
        """interactiveShell(language): a new shell tab, focused."""
        language = language or self._prefs.get(ishell.DEFAULT_LANGUAGE_PREF) or self.default_language()
        if not ishell.available(language, self._prefs):
            supported = language in ishell.LANGUAGES
            QMessageBox.warning(self.window, "Interactive Shell Error",
                                f"The current setting for {language} doesn't support an interactive shell: "
                                "Komodo can't find its interpreter." if supported
                                else f"There is no interactive shell for {language}.")
            return None
        pane = ShellPane(language, self._prefs, self._cwd(), self.window)
        pane.closeRequested.connect(lambda p=pane: self.close_pane(p))
        pane.ended.connect(lambda p=pane: self._on_ended(p))
        self.window.bottom_pane.add_widget(pane.widget_id, pane.label, pane, "terminal")
        self.panes.append(pane)
        self._show(pane)
        pane.start()
        pane.focus_view()
        return pane

    def toggle(self):
        """toggleInteractiveShell: the default language's shell; focused
        when it isn't, the editor again when it is; started when there
        is none."""
        language = self.default_language()
        pane = self.find(language)
        if pane is None:
            return self.start(language)
        if pane.has_focus():
            editor = self.window._editor()
            if editor is not None:
                QWidget.setFocus(editor)
        else:
            self._show(pane)
            pane.focus_view()
        return pane

    def clear_buffer(self):
        pane = self.current()
        if pane is not None and pane.state != STATE_DONE:
            pane.clear_buffer()

    def stop_current(self):
        """cmd_dbgInteractiveStop: the current shell's tab closes."""
        pane = self.current()
        if pane is not None:
            self.close_pane(pane, ask=False)

    # Tabs -----------------------------------------------------------------

    def _show(self, pane):
        try:
            self.window.pane_with(pane.widget_id).show_widget(pane.widget_id)
        except KeyError:
            pass

    def _cwd(self):
        project = getattr(self.window, "_project", None)
        project_path = getattr(project, "path", "") or ""
        editor = self.window._editor() if hasattr(self.window, "_editor") else None
        file_path = getattr(editor, "filepath", None) or ""
        return ishell.working_directory(self._prefs, project_path, file_path)

    def close_pane(self, pane, ask=True):
        """canClose: a running shell's tab asks first
        (interactiveshell_confirm_close)."""
        if ask and pane.is_running():
            answer = dialogs.custom_buttons(
                self._prefs, "This interactive shell is still in progress. The session "
                "must be stopped before the tab can be closed.",
                ["&Kill Session and Close Tab", "Cancel"], response="Cancel",
                do_not_ask_pref="interactiveshell_confirm_close", parent=self.window)
            if answer != "Kill Session and Close Tab":
                return False
        pane.stop()
        self._remove(pane)
        return True

    def _remove(self, pane):
        if pane in self.panes:
            self.panes.remove(pane)
        try:
            self.window.pane_with(pane.widget_id).take_widget(pane.widget_id)
        except KeyError:
            pass
        pane.deleteLater()

    def _on_ended(self, pane):
        """sessionEnd: interactiveShellCloseOnEnd closes the tab, unless
        the shell ended right away (it failed to start)."""
        if self._prefs.get(ishell.CLOSE_ON_END_PREF) and not pane.session_was_short():
            QTimer.singleShot(0, lambda: self._remove(pane) if pane in self.panes else None)

    def can_close_window(self):
        """debugger.js's window close check: running shells are killed,
        after asking (interactiveshell_confirm_close)."""
        running = [p for p in self.panes if p.is_running()]
        if not running:
            return True
        answer = dialogs.custom_buttons(
            self._prefs, "There are Interactive Shells still running. "
            "Would you like Komodo to close these sessions?",
            ["Kill Session and Close Tab", "Cancel"], response="Cancel",
            do_not_ask_pref="interactiveshell_confirm_close", parent=self.window)
        if answer != "Kill Session and Close Tab":
            return False
        for pane in running:
            pane.stop()
        return True

    def shutdown(self):
        for pane in list(self.panes):
            pane.shell.stop()


def working_dir_label(path):
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path.startswith(home) else path

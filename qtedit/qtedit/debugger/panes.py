"""The debugger's bottom pane widgets, after Komodo IDE's: a tab per
debug session ("debugsession<N>": its toolbar, the variable tabs on the
left, Output and Call Stack on the right) and the Breakpoints tab
("breakpoints-tabpanel")."""

import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QSplitter,
    QTabWidget,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from qtedit import icons
from qtedit.debugger import base

# Komodo's debug-*-icon glyphs (icons.less).
TOOLBAR = [
    ("continue", "play", "Go/Continue", "cmd_dbgGo"),
    ("break", "pause2", "Break Now", "cmd_dbgBreakNow"),
    ("stop", "stop2", "Stop", "cmd_dbgStop"),
    ("inspect", "terminal2", "Inspect (interactive shell)", "cmd_dbgInspect"),
    ("detach", "forward", "Detach", "cmd_dbgDetach"),
    None,
    ("stepin", "step-into", "Step In", "cmd_dbgStepIn"),
    ("stepover", "step-over", "Step Over", "cmd_dbgStepOver"),
    ("stepout", "step-out", "Step Out", "cmd_dbgStepOut"),
]

STATE_LABELS = {
    base.STARTING: "Starting",
    base.RUNNING: "Running",
    base.BREAK: "Break",
    base.DONE: "Stopped",
}
INTERACTIVE_LABEL = "Interactive"
STDIN_PLACEHOLDER = "Input for the program (Enter sends a line)"
INSPECT_PLACEHOLDER = "Expression or statement, run in the selected frame (Up/Down: history)"
PROMPT = ">>> "

PLACEHOLDER = "…"  # the child row of an unexpanded variable


def tool_button(glyph_name, tooltip, slot):
    button = QToolButton()
    button.setAutoRaise(True)
    button.setIcon(icons.icon(glyph_name))
    button.setToolTip(tooltip)
    button.clicked.connect(lambda _c=False: slot())
    return button


class HistoryLineEdit(QLineEdit):
    """The line under a session's output: Up and Down go through what
    was entered before."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.history = []
        self._index = 0

    def remember(self, text):
        if text and (not self.history or self.history[-1] != text):
            self.history.append(text)
        self._index = len(self.history)

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and self.history:
            step = -1 if key == Qt.Key.Key_Up else 1
            self._index = max(0, min(len(self.history), self._index + step))
            self.setText(self.history[self._index] if self._index < len(self.history) else "")
            return
        super().keyPressEvent(event)


class VariablesView(QTreeWidget):
    """A variables tab (Locals, Globals, Watch): Name, Type, Value, with
    children fetched when a row is expanded and values editable."""

    valueEdited = Signal(object, object, str)  # Variable, parent ref, new value

    def __init__(self, session_getter, watch=False, parent=None):
        super().__init__(parent)
        self._session = session_getter
        self.watch = watch
        self.setHeaderLabels(["Name", "Type", "Value"] if not watch else ["Expression", "Type", "Value"])
        self.setUniformRowHeights(True)
        # Only the Value column is edited (a double-click or F2 on a row).
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.itemDoubleClicked.connect(lambda item, _column: self.edit_value(item))
        edit = QShortcut(QKeySequence(Qt.Key.Key_F2), self)
        edit.setContext(Qt.ShortcutContext.WidgetShortcut)
        edit.activated.connect(lambda: self.edit_value(self.currentItem()))
        header = self.header()
        header.setStretchLastSection(True)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        em = self.fontMetrics().horizontalAdvance("M")
        self.setColumnWidth(0, 14 * em)
        self.setColumnWidth(1, 8 * em)
        self.itemExpanded.connect(self._on_expanded)
        self.itemChanged.connect(self._on_changed)
        self._filling = False
        self._expanded = set()  # name paths to expand again after a step

    def _path(self, item):
        names = []
        while item is not None:
            names.append(item.text(0))
            item = item.parent()
        return tuple(reversed(names))

    def remember_expanded(self):
        self._expanded = set()

        def walk(item):
            for i in range(item.childCount()):
                child = item.child(i)
                if child.isExpanded():
                    self._expanded.add(self._path(child))
                    walk(child)
        walk(self.invisibleRootItem())

    def make_item(self, variable, parent_ref, parent=None):
        item = QTreeWidgetItem([variable.name, variable.type, variable.value])
        item.setData(0, Qt.ItemDataRole.UserRole, (variable, parent_ref))
        item.setToolTip(2, variable.value)
        flags = item.flags()
        session = self._session()
        if session is not None and session.can_set_variable and variable.ref is None:
            flags |= Qt.ItemFlag.ItemIsEditable
        item.setFlags(flags)
        if variable.ref:
            item.addChild(QTreeWidgetItem([PLACEHOLDER]))
        (parent or self.invisibleRootItem()).addChild(item)
        if variable.ref and self._path(item) in self._expanded:
            item.setExpanded(True)
        return item

    def fill(self, variables, parent_ref, parent=None):
        self._filling = True
        try:
            for variable in variables:
                self.make_item(variable, parent_ref, parent)
        finally:
            self._filling = False

    def _on_expanded(self, item):
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if not data or item.childCount() != 1 or item.child(0).text(0) != PLACEHOLDER:
            return
        variable = data[0]
        session = self._session()
        if session is None:
            return

        def got(children):
            if item.treeWidget() is not self:
                return  # refreshed meanwhile
            item.takeChildren()
            self.fill(children, variable.ref, item)
        session.variables(variable.ref, got)

    def edit_value(self, item):
        if item is not None and item.flags() & Qt.ItemFlag.ItemIsEditable:
            self.editItem(item, 2)

    def _on_changed(self, item, column):
        if self._filling or column != 2:
            return
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if data:
            self.valueEdited.emit(data[0], data[1], item.text(2))


class SessionPane(QWidget):
    """A debug session's tab."""

    command = Signal(str)  # a toolbar command id
    frameSelected = Signal(int)
    closeRequested = Signal()

    def __init__(self, controller, session, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.session = session
        self.frame_index = 0
        self.interactive = False  # Inspect: the line below the output evaluates
        self._shown_scopes = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        bar = QFrame()
        bar.setObjectName("debugsession-toolbar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(4, 2, 4, 2)
        row.setSpacing(2)
        self.buttons = {}
        for entry in TOOLBAR:
            if entry is None:
                separator = QFrame()
                separator.setFrameShape(QFrame.Shape.VLine)
                row.addWidget(separator)
                continue
            key, glyph, tooltip, command_id = entry
            button = tool_button(glyph, tooltip, lambda c=command_id: self.command.emit(c))
            if key == "inspect":
                button.setCheckable(True)
            self.buttons[key] = button
            row.addWidget(button)
        self.status = QLabel()
        self.status.setObjectName("debugsession-status")
        row.addWidget(self.status, 1)
        self.close_button = tool_button("close", "Close this debug session's tab", self.closeRequested.emit)
        row.addWidget(self.close_button)
        layout.addWidget(bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.variable_tabs = QTabWidget()
        self.variable_tabs.setDocumentMode(True)
        self.scope_views = []  # one VariablesView per scope, refilled on each stop
        self.watch_view = VariablesView(lambda: self.session, watch=True)
        self.watch_view.setObjectName("debugsession-watch")
        self.watch_view.valueEdited.connect(self._on_watch_edited)
        self.watch_view.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        watch_box = QWidget()
        watch_layout = QVBoxLayout(watch_box)
        watch_layout.setContentsMargins(0, 0, 0, 0)
        watch_layout.setSpacing(0)
        watch_layout.addWidget(self.watch_view, 1)
        self.watch_edit = QLineEdit()
        self.watch_edit.setPlaceholderText("New watched expression")
        self.watch_edit.returnPressed.connect(self._add_watch)
        watch_layout.addWidget(self.watch_edit)
        delete = QShortcut(QKeySequence(QKeySequence.StandardKey.Delete), self.watch_view)
        delete.setContext(Qt.ShortcutContext.WidgetShortcut)
        delete.activated.connect(self._remove_watch)
        self.watch_box = watch_box
        self.variable_tabs.addTab(watch_box, "Watch")
        splitter.addWidget(self.variable_tabs)

        self.side_tabs = QTabWidget()
        self.side_tabs.setDocumentMode(True)
        output_box = QWidget()
        output_layout = QVBoxLayout(output_box)
        output_layout.setContentsMargins(0, 0, 0, 0)
        output_layout.setSpacing(0)
        self.output = QPlainTextEdit()
        self.output.setObjectName("debugsession-output")
        self.output.setReadOnly(True)
        self.output.setMaximumBlockCount(100000)
        output_layout.addWidget(self.output, 1)
        input_row = QHBoxLayout()
        input_row.setContentsMargins(0, 0, 0, 0)
        input_row.setSpacing(0)
        self.prompt = QLabel(PROMPT)
        self.prompt.setObjectName("debugsession-prompt")
        self.prompt.hide()
        input_row.addWidget(self.prompt)
        self.stdin = HistoryLineEdit()
        self.stdin.setObjectName("debugsession-stdin")
        self.stdin.setPlaceholderText(STDIN_PLACEHOLDER)
        self.stdin.returnPressed.connect(self._on_return)
        input_row.addWidget(self.stdin, 1)
        output_layout.addLayout(input_row)
        self.side_tabs.addTab(output_box, "Output")
        self.stack = QTreeWidget()
        self.stack.setObjectName("debugsession-callstack")
        self.stack.setHeaderLabels(["Function", "File", "Line"])
        self.stack.setRootIsDecorated(False)
        self.stack.itemActivated.connect(self._on_frame_activated)
        self.stack.itemClicked.connect(self._on_frame_activated)
        self.side_tabs.addTab(self.stack, "Call Stack")
        splitter.addWidget(self.side_tabs)
        splitter.setSizes([1, 1])
        layout.addWidget(splitter, 1)

        session.stateChanged.connect(self.update_state)
        session.output.connect(self.append_output)
        session.stopped.connect(lambda _reason: self.show_stop())
        self.update_state()

    # State ---------------------------------------------------------------------

    def update_state(self, *_args):
        state = self.session.state
        stopped = state == base.BREAK
        running = state in (base.STARTING, base.RUNNING)
        alive = state != base.DONE
        plain = getattr(self.session, "plain_run", False)
        if self.interactive and not stopped:
            self.set_interactive(False)
        self.buttons["continue"].setEnabled(stopped)
        self.buttons["break"].setEnabled(running and self.session.can_pause and not plain)
        self.buttons["stop"].setEnabled(alive)
        self.buttons["inspect"].setEnabled(stopped and not plain)
        self.buttons["inspect"].setChecked(self.interactive)
        self.buttons["detach"].setEnabled(alive and not plain)
        for key in ("stepin", "stepover", "stepout"):
            self.buttons[key].setEnabled(stopped)
        self.stdin.setEnabled(alive)
        text = INTERACTIVE_LABEL if self.interactive else STATE_LABELS.get(state, state)
        if state == base.DONE and self.session.exit_code is not None:
            text += f" (exit code {self.session.exit_code})"
        elif stopped and self.session.frames:
            top = self.session.frames[0]
            text += f": {os.path.basename(top.path)}, line {top.line}"
        if stopped and self.session.stop_description:
            first = self.session.stop_description.splitlines()[0]
            text += f" ({first[:80]}…)" if len(first) > 80 else f" ({first})"
        self.status.setText(text)
        self.status.setToolTip(self.session.stop_description if stopped else "")
        if not stopped:
            self.stack.clear()
            for view in self.scope_views:
                view.remember_expanded()
                view.clear()
            if not alive:
                self.watch_view.clear()
                self._fill_watch_names()

    def append_output(self, text, category):
        cursor = self.output.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        fmt = cursor.charFormat()
        palette = self.output.palette()
        if category in ("stderr", "error"):
            fmt.setForeground(Qt.GlobalColor.red)
        elif category == "console":
            fmt.setForeground(palette.placeholderText())
        else:
            fmt.setForeground(palette.text())
        cursor.insertText(text, fmt)
        self.output.setTextCursor(cursor)
        self.output.ensureCursorVisible()

    def _on_return(self):
        if self.interactive:
            self._inspect_line()
        else:
            self._send_stdin()

    def _send_stdin(self):
        text = self.stdin.text()
        self.stdin.clear()
        self.append_output(text + "\n", "stdin")
        self.session.write_stdin(text + "\n")

    # Inspect -------------------------------------------------------------------

    def set_interactive(self, on):
        """Komodo's Inspect: the session's interactive shell, which
        evaluates in the selected frame while the program is stopped."""
        on = bool(on) and self.session.state == base.BREAK and not getattr(self.session, "plain_run", False)
        if on == self.interactive:
            self.buttons["inspect"].setChecked(on)
            return
        self.interactive = on
        self.prompt.setVisible(on)
        self.stdin.setPlaceholderText(INSPECT_PLACEHOLDER if on else STDIN_PLACEHOLDER)
        if on:
            self.side_tabs.setCurrentIndex(0)
            self.stdin.setFocus()
        self.update_state()

    def _inspect_line(self):
        text = self.stdin.text()
        if not text.strip():
            return
        self.stdin.clear()
        self.stdin.remember(text)
        self.append_output(PROMPT + text + "\n", "stdin")
        session = self.session

        def answered(ok, result, _variable):
            if not ok:
                self.append_output(f"{result}\n", "error")
            elif result:
                self.append_output(f"{result}\n", "stdout")
            if session.state == base.BREAK:
                self.refresh_variables()  # a statement may have changed them
        session.evaluate(text, self.frame_index, answered, context="repl")

    # Stopping ------------------------------------------------------------------

    def show_stop(self):
        if self.session.stop_description:
            self.append_output(f"Exception: {self.session.stop_description}\n", "console")
        self.frame_index = 0
        self.stack.clear()
        for index, frame in enumerate(self.session.frames):
            item = QTreeWidgetItem([frame.name, os.path.basename(frame.path), str(frame.line)])
            item.setToolTip(1, frame.path)
            item.setData(0, Qt.ItemDataRole.UserRole, index)
            self.stack.addTopLevelItem(item)
        if self.stack.topLevelItemCount():
            self.stack.setCurrentItem(self.stack.topLevelItem(0))
        self.update_state()
        self.refresh_variables()

    def _on_frame_activated(self, item, _column=0):
        index = item.data(0, Qt.ItemDataRole.UserRole)
        if index is None or index == self.frame_index:
            return
        self.frame_index = index
        self.frameSelected.emit(index)
        self.refresh_variables()

    def refresh_variables(self):
        session = self.session

        def got_scopes(scopes):
            if session.state != base.BREAK:
                return
            current = self.variable_tabs.currentIndex()
            current_name = self.variable_tabs.tabText(current) if current >= 0 else ""
            for view in self.scope_views:
                view.remember_expanded()
            while len(self.scope_views) < len(scopes):
                view = VariablesView(lambda: self.session)
                view.valueEdited.connect(self._on_value_edited)
                self.variable_tabs.insertTab(len(self.scope_views), view, "")
                self.scope_views.append(view)
            while len(self.scope_views) > len(scopes):
                view = self.scope_views.pop()
                self.variable_tabs.removeTab(self.variable_tabs.indexOf(view))
                view.deleteLater()
            for view, scope in zip(self.scope_views, scopes):
                self.variable_tabs.setTabText(self.variable_tabs.indexOf(view), scope.name)
                view.clear()
                session.variables(scope.ref, lambda variables, v=view, s=scope: v.fill(variables, s.ref))
            names = [self.variable_tabs.tabText(i) for i in range(self.variable_tabs.count())]
            if current_name in names and self._shown_scopes:
                self.variable_tabs.setCurrentIndex(names.index(current_name))
            elif self.scope_views:
                self.variable_tabs.setCurrentIndex(0)  # Locals first
            self._shown_scopes = True
        session.scopes(self.frame_index, got_scopes)
        self.refresh_watches()

    # Watches -------------------------------------------------------------------

    def _fill_watch_names(self):
        for expression in self.controller.watches:
            self.watch_view.fill([base.Variable(expression, "", "")], None)

    def refresh_watches(self):
        self.watch_view.remember_expanded()
        self.watch_view.clear()
        session = self.session
        for row, expression in enumerate(self.controller.watches):
            item = self.watch_view.make_item(base.Variable(expression, "", ""), None)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            if session.state != base.BREAK:
                continue

            def got(ok, text, variable, item=item, expression=expression):
                if item.treeWidget() is not self.watch_view:
                    return
                self.watch_view._filling = True
                try:
                    if ok and variable is not None:
                        item.setText(1, variable.type)
                        item.setText(2, variable.value)
                        item.setData(0, Qt.ItemDataRole.UserRole, (variable, None))
                        if variable.ref:
                            item.addChild(QTreeWidgetItem([PLACEHOLDER]))
                            if (expression,) in self.watch_view._expanded:
                                item.setExpanded(True)
                    else:
                        item.setText(2, text if ok else f"<error: {text}>")
                finally:
                    self.watch_view._filling = False
            session.evaluate(expression, self.frame_index, got)

    def _add_watch(self):
        expression = self.watch_edit.text().strip()
        self.watch_edit.clear()
        if expression:
            self.controller.add_watch(expression)

    def _remove_watch(self):
        item = self.watch_view.currentItem()
        while item is not None and item.parent() is not None:
            item = item.parent()
        if item is not None:
            self.controller.remove_watch(item.text(0))

    def _on_watch_edited(self, variable, parent_ref, value):
        if parent_ref is None and variable.name in self.controller.watches:
            self._on_value_edited(variable, None, value)
        else:
            self._on_value_edited(variable, parent_ref, value)

    def _on_value_edited(self, variable, parent_ref, value):
        def done(ok, message):
            if not ok:
                self.append_output(f"Could not set {variable.name}: {message}\n", "stderr")
            self.refresh_variables()
        self.session.set_variable(variable, parent_ref, value, self.frame_index, done)


class BreakpointsPane(QWidget):
    """Komodo IDE's Breakpoints tab: every breakpoint with its state,
    and New / Delete / Delete All / Toggle / Go to Source / Properties."""

    newRequested = Signal()
    propertiesRequested = Signal(object)
    goToRequested = Signal(object)

    def __init__(self, manager, parent=None):
        super().__init__(parent)
        self.manager = manager
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        bar = QFrame()
        bar.setObjectName("breakpoints-tabpanel-toolbar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(4, 2, 4, 2)
        row.setSpacing(2)
        # .breakpoint-*-icon (icons.less)
        self.new_button = tool_button("plus-circle3", "New Breakpoint...", self.newRequested.emit)
        self.delete_button = tool_button("minus-circle", "Delete Breakpoint", self.delete_selected)
        self.delete_all_button = tool_button("trash", "Delete All Breakpoints", self.manager.clear_all)
        self.toggle_button = tool_button("circle-o", "Disable/Enable Breakpoint", self.toggle_selected)
        self.goto_button = tool_button("arrow-circle-right", "Go to the Source Code", self.go_to_selected)
        self.properties_button = tool_button("cog", "Breakpoint Properties...", self.edit_selected)
        for button in (self.new_button, self.delete_button, self.delete_all_button,
                       self.toggle_button, self.goto_button, self.properties_button):
            row.addWidget(button)
        row.addStretch(1)
        layout.addWidget(bar)
        self.tree = QTreeWidget()
        self.tree.setObjectName("breakpoints-tree")
        self.tree.setHeaderLabels(["Breakpoint", "Type", "Condition", "Hit Count", "Directory"])
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        em = self.tree.fontMetrics().horizontalAdvance("M")
        self.tree.setColumnWidth(0, 16 * em)
        self.tree.setColumnWidth(1, 7 * em)
        self.tree.setColumnWidth(2, 12 * em)
        self.tree.setColumnWidth(3, 14 * em)
        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.itemDoubleClicked.connect(lambda item, _c: self.goToRequested.emit(self._bp(item)))
        self.tree.itemSelectionChanged.connect(self._update_buttons)
        delete = QShortcut(QKeySequence(QKeySequence.StandardKey.Delete), self.tree)
        delete.setContext(Qt.ShortcutContext.WidgetShortcut)
        delete.activated.connect(self.delete_selected)
        layout.addWidget(self.tree, 1)
        self._filling = False
        manager.changed.connect(lambda _path: self.refresh())
        self.refresh()

    def _bp(self, item):
        return item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None

    def selected(self):
        return [self._bp(item) for item in self.tree.selectedItems() if self._bp(item) is not None]

    def refresh(self):
        selected = [bp for bp in self.selected() if bp.is_exception]
        keys = {(bp.path, bp.line) for bp in self.selected()}
        self._filling = True
        try:
            self.tree.clear()
            for bp in self.manager.all():
                if bp.is_exception:
                    columns = [bp.describe(), "Exception", "", "", ""]
                else:
                    columns = [bp.describe(), "Conditional" if bp.condition else "Line", bp.condition,
                               bp.describe_hits(), os.path.dirname(bp.path)]
                item = QTreeWidgetItem(columns)
                item.setData(0, Qt.ItemDataRole.UserRole, bp)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(0, Qt.CheckState.Checked if bp.enabled else Qt.CheckState.Unchecked)
                item.setToolTip(0, bp.path or bp.describe())
                self.tree.addTopLevelItem(item)
                if (any(bp is other for other in selected) if bp.is_exception
                        else (bp.path, bp.line) in keys):
                    item.setSelected(True)
        finally:
            self._filling = False
        self._update_buttons()

    def _update_buttons(self):
        selected = self.selected()
        self.delete_button.setEnabled(bool(selected))
        self.toggle_button.setEnabled(bool(selected))
        self.goto_button.setEnabled(len(selected) == 1 and not selected[0].is_exception)
        self.properties_button.setEnabled(len(selected) == 1)
        self.delete_all_button.setEnabled(self.tree.topLevelItemCount() > 0)

    def _on_item_changed(self, item, column):
        if self._filling or column != 0:
            return
        bp = self._bp(item)
        if bp is not None:
            self.manager.set_enabled(bp, item.checkState(0) == Qt.CheckState.Checked)

    def delete_selected(self):
        for bp in self.selected():
            self.manager.remove(bp)

    def toggle_selected(self):
        for bp in self.selected():
            self.manager.set_enabled(bp, not bp.enabled)

    def go_to_selected(self):
        selected = self.selected()
        if len(selected) == 1:
            self.goToRequested.emit(selected[0])

    def edit_selected(self):
        selected = self.selected()
        if len(selected) == 1:
            self.propertiesRequested.emit(selected[0])

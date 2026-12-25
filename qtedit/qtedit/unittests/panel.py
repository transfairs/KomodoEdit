"""The Unit Testing pane (Komodo IDE's unittest/views/panel.xul and
sdk/panel.js): Results, stdout and stderr tabs; the results with a group
row per suite, the filters (search, status, groups) or the selected
test's details beside them; below, the configuration menu with Edit,
Delete and Add, Run/Stop, Run on Save, Show Details and the totals. And
the configuration editor (sdk/editor.js)."""

import os
import re
import uuid as _uuid

from PySide6.QtCore import QProcess, Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from qtedit import icons, unittests

WIDGET_ID = "unittest-widget"
LABEL = "Unit Testing"
ENTRY_ROLE = Qt.ItemDataRole.UserRole
GROUP_ROLE = Qt.ItemDataRole.UserRole + 1
SELECT_ONE = "Select One .."
STATUS_FILTERS = [("Show All", "-1"), ("Status: Successful", "state:ok"), ("Status: Failed", "state:not ok"),
                  ("Status: Error", "state:error")]
RESULT_ICONS = {"ok": "checkmark", "not ok": "warning", "error": "cancel-circle2"}
RESULT_COLORS = {"ok": "#3fa34d", "not ok": "#e5a50a", "error": "#e01b24"}
DIRTY_COLOR = QColor("#e5a50a")


def _icon(name, color=None):
    return icons.icon(name, 16, QColor(color) if color else None)


def detail_fields(entry):
    """getDetailFields: the entry's data, Expected and Actual first, as
    (label, text)."""
    data = (entry or {}).get("data") or {}

    def order(key):
        return (0 if key == "expected" else 1 if key == "actual" else 2, key)
    fields = []
    for key in sorted(data, key=order):
        value = data[key]
        if not value or not str(value).strip():
            continue
        fields.append((key[:1].upper() + key[1:], str(value).strip()))
    return fields


def short_message(entry):
    """drawEntry's detail line."""
    data = entry.get("data") or {}
    if entry.get("result") == "ok" or not data:
        return ""
    if data.get("expected") and data.get("actual"):
        return f"Expected: {data['expected']}  Actual: {data['actual']}"
    message = (data.get("message") or "").strip()
    if not message:
        # pytest: the error's type and text, else the last line of the
        # traceback ("E   assert 1 == 2").
        typed = [(key, value) for key, value in data.items()
                 if key not in ("details", "stderr", "expected", "actual", "message") and value]
        if typed:
            message = f"{typed[0][0]}: {typed[0][1]}"
        else:
            lines = [line for line in str(data.get("details") or "").splitlines() if line.strip()]
            message = re.sub(r"^E\s+", "", lines[-1]) if lines else ""
    message = message.replace("\n", " ")
    return message[:50] + ".." if len(message) > 50 else message


def duration_text(duration):
    if duration in (None, ""):
        return ""
    text = str(duration)
    return text + "ms" if text.isdigit() else text


class UnitTestPanel(QWidget):
    """One Unit Testing pane (the bottom pane's, or the dialog's)."""

    runFinished = Signal()

    def __init__(self, window, prefs, parent=None):
        super().__init__(parent)
        self.setObjectName("unittest_widget")
        self.window_ = window
        self._prefs = prefs
        self.run = None
        self.running = False
        self._installer = None
        self._reset_counters()
        self.filters = {"results": [], "groups": [], "search": None}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.currentChanged.connect(self._tab_shown)
        layout.addWidget(self.tabs, 1)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.results_tree = QTreeWidget()
        self.results_tree.setObjectName("test-result")
        self.results_tree.setHeaderLabels(["Test", "#", "Duration", "Details"])
        self.results_tree.setRootIsDecorated(True)
        self.results_tree.setUniformRowHeights(True)
        header = self.results_tree.header()
        header.setStretchLastSection(True)
        header.resizeSection(0, 260)
        header.resizeSection(1, 40)
        header.resizeSection(2, 80)
        self.results_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.results_tree.customContextMenuRequested.connect(self._context_menu)
        self.results_tree.itemSelectionChanged.connect(self._on_select)
        self.results_tree.itemActivated.connect(lambda *_: self.go_to())
        splitter.addWidget(self.results_tree)
        self.side = QStackedWidget()
        self.side.setObjectName("filter-wrapper")
        filters = QWidget()
        filters_layout = QVBoxLayout(filters)
        filters_layout.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText("Search ..")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.apply_filters)
        filters_layout.addWidget(self.search)
        self.filter_list = QListWidget()
        self.filter_list.setObjectName("filters")
        self.filter_list.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        for label, value in STATUS_FILTERS:
            item = QListWidgetItem(label)
            item.setData(ENTRY_ROLE, value)
            if value.startswith("state:"):
                item.setForeground(QBrush(QColor(RESULT_COLORS[value[6:]])))
            self.filter_list.addItem(item)
        self.filter_list.item(0).setSelected(True)
        self.filter_list.itemSelectionChanged.connect(self.apply_filters)
        filters_layout.addWidget(self.filter_list, 1)
        self.side.addWidget(filters)
        details = QWidget()
        details_layout = QVBoxLayout(details)
        details_layout.setContentsMargins(0, 0, 0, 0)
        self.details_area = QScrollArea()
        self.details_area.setWidgetResizable(True)
        self.details_inner = QWidget()
        inner_layout = QVBoxLayout(self.details_inner)
        self.details_form = QFormLayout()
        inner_layout.addLayout(self.details_form)
        inner_layout.addStretch(1)
        self.details_area.setWidget(self.details_inner)
        details_layout.addWidget(self.details_area, 1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.go_to_button = QPushButton("Go to Test")
        self.go_to_button.clicked.connect(lambda: self.go_to())
        self.debug_button = QPushButton("Run Test in Debugger")
        self.debug_button.clicked.connect(self.debug)
        buttons.addWidget(self.go_to_button)
        buttons.addWidget(self.debug_button)
        buttons.addStretch(1)
        details_layout.addLayout(buttons)
        self.side.addWidget(details)
        splitter.addWidget(self.side)
        splitter.setStretchFactor(0, 1)
        splitter.setSizes([600, 300])
        self.tabs.addTab(splitter, "Results")
        self.output = QPlainTextEdit()
        self.output.setObjectName("test-output")
        self.errors = QPlainTextEdit()
        self.errors.setObjectName("test-errors")
        for box in (self.output, self.errors):
            box.setReadOnly(True)
            box.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            font = box.font()
            font.setFamily("monospace")
            font.setStyleHint(font.StyleHint.Monospace)
            box.setFont(font)
        self.tabs.addTab(self.output, "stdout")
        self.tabs.addTab(self.errors, "stderr")

        bar = QWidget()
        bar.setObjectName("unittest-toolbar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(4, 2, 4, 2)
        self.config_menu = ConfigCombo(self)
        self.config_menu.setObjectName("config-menu")
        self.config_menu.setMinimumWidth(150)
        self.config_menu.activated.connect(self._on_select_config)
        row.addWidget(self.config_menu)
        self.edit_button = self._tool("pencil-square", "Edit the configuration", self.edit_config)
        self.delete_button = self._tool("minus-square", "Delete the configuration", self.delete_config)
        self.add_button = self._tool("plus-square", "Add a configuration", self.add_config)
        for button in (self.edit_button, self.delete_button, self.add_button):
            row.addWidget(button)
        self.run_button = QPushButton("Run")
        self.run_button.setObjectName("run")
        self.run_button.clicked.connect(self.start)
        self.stop_button = QPushButton("Stop")
        self.stop_button.setObjectName("stop")
        self.stop_button.clicked.connect(self.stop)
        self.stop_button.hide()
        row.addWidget(self.run_button)
        row.addWidget(self.stop_button)
        self.run_on_save = QCheckBox("Run on Save")
        self.run_on_save.setChecked(bool(prefs.get(unittests.RUN_ON_SAVE_PREF)))
        self.run_on_save.toggled.connect(lambda on: self._prefs.set(unittests.RUN_ON_SAVE_PREF, on))
        self.show_details = QCheckBox("Show Details")
        self.show_details.setChecked(bool(prefs.get(unittests.SHOW_DETAILS_PREF)))
        self.show_details.toggled.connect(self._on_show_details)
        row.addWidget(self.run_on_save)
        row.addWidget(self.show_details)
        row.addStretch(1)
        self.summary = QLabel()
        self.summary.setObjectName("summary")
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        row.addWidget(self.summary)
        layout.addWidget(bar)

        self.reload_configs()
        self._on_show_details(self.show_details.isChecked())
        self.update_totals()

    def _tool(self, glyph, tooltip, slot):
        button = QToolButton()
        button.setAutoRaise(True)
        button.setIcon(_icon(glyph))
        button.setToolTip(tooltip)
        button.clicked.connect(lambda _c=False: slot())
        return button

    # Configurations -------------------------------------------------------

    def sources(self):
        window = self.window_
        project_prefs = getattr(window, "_project_prefs", None) if window is not None else None
        editor = window._editor() if window is not None and hasattr(window, "_editor") else None
        file_prefs = getattr(editor, "prefs", None) if editor is not None and editor.filepath else None
        return unittests.config_sources(self._prefs, project_prefs, file_prefs)

    def reload_configs(self, select=None):
        """onConfigMenuShowing / reloadConfigMenu."""
        current = select or self.config_id() or self._prefs.get(unittests.LAST_CONFIG_PREF) or ""
        menu = self.config_menu
        menu.blockSignals(True)
        menu.clear()
        menu.addItem(SELECT_ONE, "-1")
        configs = unittests.sorted_configs(unittests.get_configs(self.sources()))
        if configs:
            menu.insertSeparator(1)
        for config_id, config in configs:
            label = unittests.config_label(config)
            menu.addItem(label, config_id)
            menu.setItemData(menu.count() - 1, label, Qt.ItemDataRole.ToolTipRole)
        index = menu.findData(current)
        menu.setCurrentIndex(index if index >= 0 else 0)
        menu.blockSignals(False)

    def config_id(self):
        value = self.config_menu.currentData()
        return value if value and value != "-1" else None

    def config(self):
        config_id = self.config_id()
        return unittests.get_config(self.sources(), config_id) if config_id else None

    def _on_select_config(self, _index=None):
        self._prefs.set(unittests.LAST_CONFIG_PREF, self.config_id() or "")
        self.clear()

    def _warn(self, message):
        notifier = getattr(self.window_, "notifier", None)
        if notifier is not None:
            notifier.warn(message, "unittest")
        else:
            QMessageBox.warning(self, LABEL, message)

    def add_config(self):
        self._open_editor(None, None)

    def edit_config(self):
        config_id = self.config_id()
        if config_id is None:
            self._warn("Please select a configuration first")
            return
        config = self.config()
        if config is None:
            self._warn("The selected configuration could not be found, your preferences may be corrupted")
            return
        self._open_editor(config_id, config)

    def _open_editor(self, config_id, config):
        editor = self.window_._editor() if self.window_ is not None and hasattr(self.window_, "_editor") else None
        has_project = getattr(self.window_, "_project", None) is not None
        has_file = editor is not None and bool(getattr(editor, "filepath", None))
        language = editor.language_name() if editor is not None and hasattr(editor, "language_name") else ""
        dialog = ConfigEditor(config, has_project, has_file, language, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            dialog.deleteLater()
            return
        values = dialog.values()
        dialog.deleteLater()
        new_id = config_id or str(_uuid.uuid4())
        if config is not None:
            values["saveTo"] = config.get("saveTo", values["saveTo"])
        unittests.save_config(self.sources(), new_id, values)
        for panel in panels():
            panel.reload_configs(new_id if panel is self else None)
        self._prefs.set(unittests.LAST_CONFIG_PREF, new_id)

    def delete_config(self):
        config_id = self.config_id()
        if config_id is None:
            QMessageBox.information(self, LABEL, "Please select a configuration first")
            return
        config = self.config()
        if config is None:
            QMessageBox.information(self, LABEL, "The selected configuration could not be found, your "
                                    "preferences may be corrupted")
            return
        answer = QMessageBox.question(self, LABEL, f"Are you sure you want to delete {config.get('name', '')}?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        unittests.delete_config(self.sources(), config_id)
        for panel in panels():
            panel.reload_configs()
        self.clear()

    # Running --------------------------------------------------------------

    def _reset_counters(self):
        self.counter = {"total": 0, "success": 0, "failed": 0, "errors": 0}
        self.entry_items = {}
        self.group_items = {}
        self.group_counters = {}
        self.current_group = None

    def clear(self):
        self.results_tree.clear()
        for row in range(self.filter_list.count() - 1, len(STATUS_FILTERS) - 1, -1):
            self.filter_list.takeItem(row)
        self.side.setCurrentIndex(0)
        self._reset_counters()
        self.output.clear()
        self.errors.clear()
        for index in range(self.tabs.count()):
            self.tabs.tabBar().setTabTextColor(index, QColor())
        self.update_totals()

    def _interpolate(self, command):
        from qtedit import interpolate
        window = self.window_
        editor = window._editor() if window is not None and hasattr(window, "_editor") else None
        view = interpolate.view_data_for(editor, getattr(window, "_project", None))
        return interpolate.interpolate([command], prefs=self._prefs, parent=self, **view)[0]

    def start(self):
        """doRun."""
        if self.running:
            return False
        config = self.config()
        if config is None:
            self._warn("Please select a unit test configuration")
            return False
        self.clear()
        try:
            run = unittests.TestRun(config, self._prefs, self._interpolate, self)
        except unittests.TestRunError as exc:
            QMessageBox.warning(self, LABEL, str(exc))
            return False
        except Exception as exc:  # interpolation cancelled or failed
            from qtedit import interpolate
            if isinstance(exc, interpolate.InterpolationCancelled):
                return False
            QMessageBox.warning(self, LABEL, f"Unit test failed, reported error message: {exc}")
            return False
        self.run = run
        run.results.connect(self.handle_results)
        run.stdout.connect(lambda text: self._append(self.output, text, 1))
        run.stderr.connect(lambda text: self._append(self.errors, text, 2))
        run.failed.connect(lambda message: QMessageBox.warning(self, LABEL, message))
        run.finished.connect(self._on_finished)
        self.running = True
        for widget in (self.config_menu, self.edit_button, self.delete_button, self.add_button):
            widget.setEnabled(False)
        self.run_button.hide()
        self.stop_button.show()
        self.update_totals()
        run.start()
        return True

    def stop(self):
        if self.run is not None:
            self.run.stop()

    def _on_finished(self):
        run = self.run
        self.running = False
        for widget in (self.config_menu, self.edit_button, self.delete_button, self.add_button):
            widget.setEnabled(True)
        self.stop_button.hide()
        self.run_button.show()
        self.update_totals()
        self.runFinished.emit()
        missing = run.missing_requirement() if run is not None else None
        if missing is not None:
            self._offer_install(run, *missing)

    def _offer_install(self, run, kind, name, argv):
        """mocha.js / rspec.js installRequirements."""
        what = "module" if kind == "module" else "gem"
        message = (f"To run {run.handler.label} unit tests in Komodo you need to install the '{name}' {what}.\n"
                   f"Would you like Komodo to install this {what} for you?\n\n"
                   f"The following command will be executed:\n\n > {' '.join(argv)}\n\n"
                   f"This command will be executed in: {run.cwd}")
        if QMessageBox.question(self, LABEL, message) != QMessageBox.StandardButton.Yes:
            return
        proc = self._installer = QProcess(self)
        proc.setWorkingDirectory(run.cwd)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc.readyReadStandardOutput.connect(
            lambda: self._append(self.errors, bytes(proc.readAllStandardOutput()).decode("utf-8", "replace"), 2))
        proc.finished.connect(lambda code, _status: self.start() if code == 0 else None)
        proc.start(argv[0], argv[1:])

    def _append(self, box, text, tab):
        cursor = box.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        cursor.insertText(text)
        box.setTextCursor(cursor)
        box.ensureCursorVisible()
        if self.tabs.currentIndex() != tab:
            self.tabs.tabBar().setTabTextColor(tab, DIRTY_COLOR)

    def _tab_shown(self, index):
        self.tabs.tabBar().setTabTextColor(index, QColor())

    def handle_results(self, results):
        """handleResults: new entries drawn (a group row first when the
        group changes), known ones redrawn; the totals counted once."""
        for entry in results.values():
            uid = entry["uuid"]
            is_new = uid not in self.entry_items
            if is_new:
                group = entry.get("group") or None
                if group and group != self.current_group:
                    self._draw_group(group)
                if not group:
                    self.current_group = None
                self.counter["total"] += 1
            self._draw_entry(entry)
            if entry.get("state") == "done" and not self.entry_items[uid].data(0, ENTRY_ROLE + 2):
                self.entry_items[uid].setData(0, ENTRY_ROLE + 2, True)  # counted
                key = {"ok": "success", "not ok": "failed", "error": "errors"}.get(entry.get("result"))
                if key:
                    self.counter[key] += 1
                    group = entry.get("group") or None
                    if group in self.group_counters:
                        self.group_counters[group][key] += 1
                        self._update_group(group)
        self.update_totals()

    def _draw_group(self, group):
        self.current_group = group
        if group in self.group_items:
            return
        item = QTreeWidgetItem([group])
        item.setData(0, GROUP_ROLE, group)
        item.setIcon(0, _icon("lab"))
        font = item.font(0)
        font.setBold(True)
        item.setFont(0, font)
        item.setToolTip(0, group)
        item.setFirstColumnSpanned(False)
        self.results_tree.addTopLevelItem(item)
        item.setExpanded(True)
        self.group_items[group] = item
        self.group_counters[group] = {"success": 0, "failed": 0, "errors": 0}
        self._update_group(group)
        short = group if len(group) <= 30 else ".." + group[-30:]
        filter_item = QListWidgetItem(short)
        filter_item.setToolTip(group)
        filter_item.setData(ENTRY_ROLE, group)
        self.filter_list.addItem(filter_item)
        if group in self.filters["groups"]:
            filter_item.setSelected(True)
        self._filter_item(item)

    def _update_group(self, group):
        counts = self.group_counters[group]
        self.group_items[group].setText(3, f"{counts['success']} / {counts['failed']} / {counts['errors']}")

    def _draw_entry(self, entry):
        uid = entry["uuid"]
        item = self.entry_items.get(uid)
        if item is None:
            item = QTreeWidgetItem()
            item.setData(1, Qt.ItemDataRole.DisplayRole, self.counter["total"])
            group = entry.get("group") or None
            parent = self.group_items.get(group) if group else None
            if parent is not None:
                parent.addChild(item)
            else:
                self.results_tree.addTopLevelItem(item)
            self.entry_items[uid] = item
        item.setData(0, ENTRY_ROLE, entry)
        result = entry.get("result") or ""
        item.setIcon(0, _icon(RESULT_ICONS[result], RESULT_COLORS[result]) if result in RESULT_ICONS
                     else _icon("info-circle"))
        summary = entry.get("summary") or ""
        if entry.get("number"):
            summary = f"({entry['number']}) {summary}"
        item.setText(0, summary)
        item.setToolTip(0, entry.get("summary") or "")
        item.setText(2, duration_text(entry.get("duration")))
        message = short_message(entry)
        item.setText(3, message)
        if result in RESULT_COLORS and result != "ok":
            item.setForeground(3, QBrush(QColor(RESULT_COLORS[result])))
        self._filter_item(item)

    def update_totals(self):
        c = self.counter
        state = "Running" if self.running else "Done"
        self.summary.setText(
            f"{state} &nbsp; <span style='color:{RESULT_COLORS['ok']}'>&#10003;</span> {c['success']} succeeded"
            f" &nbsp; <span style='color:{RESULT_COLORS['not ok']}'>&#9888;</span> {c['failed']} failed"
            f" &nbsp; <span style='color:{RESULT_COLORS['error']}'>&#10007;</span> {c['errors']} errors")

    # Filters --------------------------------------------------------------

    def apply_filters(self):
        """onFilter."""
        filters = {"results": [], "groups": [], "search": None}
        for item in self.filter_list.selectedItems():
            value = item.data(ENTRY_ROLE)
            if value == "-1":
                continue
            if value.startswith("state:"):
                filters["results"].append(value[6:])
            else:
                filters["groups"].append(value)
        filters["search"] = self.search.text().lower().strip() or None
        self.filters = filters
        for index in range(self.results_tree.topLevelItemCount()):
            top = self.results_tree.topLevelItem(index)
            self._filter_item(top)
            for child in range(top.childCount()):
                self._filter_item(top.child(child))

    def _filter_item(self, item):
        """filterResults for one row."""
        filters = self.filters
        entry = item.data(0, ENTRY_ROLE)
        group = item.data(0, GROUP_ROLE) or ((entry or {}).get("group") or None)
        hide = bool(filters["groups"]) and group not in filters["groups"]
        if entry is not None:
            if filters["results"] and entry.get("result") not in filters["results"]:
                hide = True
            if filters["search"] and filters["search"] not in (entry.get("summary") or "").lower():
                hide = True
        item.setHidden(hide)

    def _on_show_details(self, on):
        self._prefs.set(unittests.SHOW_DETAILS_PREF, bool(on))
        self.results_tree.setColumnHidden(3, not on)

    # The selected test ----------------------------------------------------

    def selected_entry(self):
        items = self.results_tree.selectedItems()
        return items[0].data(0, ENTRY_ROLE) if items else None

    def _on_select(self):
        """onSelectTest: the details, if the test has any, else the
        filters."""
        while self.details_form.rowCount():
            self.details_form.removeRow(0)
        fields = detail_fields(self.selected_entry())
        if not fields:
            self.side.setCurrentIndex(0)
            return
        for label, text in fields:
            if "\n" in text or len(text) > 35:
                box = QPlainTextEdit(text)
                box.setReadOnly(True)
                lines = min(text.count("\n") + 1, 5) if "\n" in text else 2
                box.setFixedHeight(box.fontMetrics().lineSpacing() * (lines + 1) + 8)
            else:
                box = QLineEdit(text)
                box.setReadOnly(True)
            self.details_form.addRow(f"{label}:", box)
        self.side.setCurrentIndex(1)

    def _context_menu(self, pos):
        item = self.results_tree.itemAt(pos)
        entry = item.data(0, ENTRY_ROLE) if item is not None else None
        if entry is None:
            return
        menu = QMenu(self)
        menu.addAction("Go to Test", lambda: self.go_to())
        menu.addAction("Run Test in Debugger", self.debug)
        details = menu.addAction("Show Details", self.show_more_details)
        details.setEnabled(entry.get("result") != "ok")
        menu.exec(self.results_tree.viewport().mapToGlobal(pos))
        menu.deleteLater()

    def show_more_details(self):
        """onDetails: the details in a dialog of their own."""
        entry = self.selected_entry()
        fields = detail_fields(entry)
        if not fields:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(entry.get("summary") or LABEL)
        form = QFormLayout(dialog)
        for label, text in fields:
            box = QPlainTextEdit(text)
            box.setReadOnly(True)
            form.addRow(f"{label}:", box)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        dialog.resize(600, 400)
        dialog.exec()
        dialog.deleteLater()

    def location(self, entry=None):
        """doGoto's location for the entry: (path, line, search, cwd)."""
        entry = entry or self.selected_entry()
        config = self.config()
        if not entry or not config:
            return None
        loc = entry.get("location") or {}
        symbol = loc.get("symbol") or entry.get("summary")
        handler = unittests.HANDLERS.get(config.get("handler"))
        language = handler.language if handler else ""
        project = getattr(self.window_, "current_project_dir", None)
        project_dir = project() if callable(project) else None
        cwd = unittests.working_directory(config, project_dir)
        path, line = find_location(loc, symbol, config.get("path", ""), cwd, language)
        return path, line, loc.get("search"), cwd

    def go_to(self, then=None):
        found = self.location()
        if found is None:
            return False
        path, line, search, cwd = found
        if not path:
            entry = self.selected_entry() or {}
            if search:
                answer = QMessageBox.question(self, LABEL, "Could not find the definition for this test, would "
                                              "you like to search for it?")
                if answer == QMessageBox.StandardButton.Yes:
                    self._find_in_folder(search, cwd)
                    return False
            self._warn(f'Could not find the definition for the test "{entry.get("summary", "")}"')
            return False
        window = self.window_
        window.open_file(path)
        editor = window._editor()
        if editor is not None and line:
            editor.gotoLine(max(int(line) - 1, 0))
            editor.scrollCaret()
        if then is not None:
            then(path, line)
        return True

    def _find_in_folder(self, search, cwd):
        """ko.find.findAllInFolder: Find in Files for the text, in the
        working directory."""
        from qtedit.find_bar import SEARCH_FILES
        window = self.window_
        window.open_find_bar(search_in=SEARCH_FILES, dirs=cwd)
        window._find_bar.set_pattern(search)
        window._find_bar.find_all()

    def debug(self):
        """onDebug: a breakpoint on the test's line, then Go."""
        def start(path, line):
            window = self.window_
            manager = window.debugger().manager
            if line and manager.get(os.path.abspath(path), int(line)) is None:
                manager.add(os.path.abspath(path), int(line))
            window._komodo_commands()["cmd_dbgGo"].run()
        self.go_to(start)

    def on_file_saved(self, path):
        """onFileSave: Run on Save, for a file under the configuration's
        directory."""
        if not self.run_on_save.isChecked() or self.running:
            return
        config = self.config()
        if config is None:
            return
        project = getattr(self.window_, "current_project_dir", None)
        cwd = unittests.working_directory(config, project() if callable(project) else None)
        if cwd and os.path.abspath(path).startswith(os.path.abspath(cwd)):
            self.start()


class UnitTestWindow(QWidget):
    """The Unit Testing window (views/panel.xul as a dialog of its own)."""

    def __init__(self, window, prefs, parent=None):
        super().__init__(parent if parent is not None else window, Qt.WindowType.Window)
        self.setObjectName("unittest")
        self.setWindowTitle(LABEL)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.panel = register_panel(UnitTestPanel(window, prefs, self))
        layout.addWidget(self.panel)
        self.resize(820, 520)

    def closeEvent(self, event):
        self.panel.stop()
        super().closeEvent(event)


class ConfigCombo(QComboBox):
    """The configuration menu: reread when it opens (popupshowing)."""

    def __init__(self, panel):
        super().__init__(panel)
        self._panel = panel

    def showPopup(self):
        self._panel.reload_configs()
        super().showPopup()


_panels = []


def panels():
    alive = []
    for panel in _panels:
        try:
            panel.objectName()
        except RuntimeError:
            continue
        alive.append(panel)
    _panels[:] = alive
    return list(alive)


def register_panel(panel):
    _panels.append(panel)
    return panel


# Finding a test --------------------------------------------------------------

DEFINITION_PATTERNS = {
    "Python": r"^\s*(?:async\s+)?(?:def|class)\s+{name}\b",
    "Python3": r"^\s*(?:async\s+)?(?:def|class)\s+{name}\b",
    "PHP": r"\bfunction\s+{name}\b",
    "Perl": r"^\s*sub\s+{name}\b",
    "Ruby": r"^\s*(?:def|it|describe|context)\s*\(?\s*['\"]?{name}\b",
    "Node.js": r"\b(?:it|describe|test)\s*\(\s*['\"`]{name}",
    "Go": r"^func\s+{name}\b",
}


def _source_files(directory, language):
    from qtedit import file_associations
    tables = file_associations.language_tables()
    for root, dirs, files in os.walk(directory):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "vendor", "__pycache__")]
        for name in files:
            path = os.path.join(root, name)
            found = file_associations.suggest_language_for_file(path, tables)
            if not language or found == language or (language == "Node.js" and found == "JavaScript") \
                    or (language == "Python3" and found == "Python"):
                yield path


def find_location(location, symbol, config_path, cwd, language, limit=2000):
    """unittest.js getLocation: the location's file (under the config's
    path, else as given) and line; else the symbol's definition under
    the working directory (Komodo asked Commando's sections scope)."""
    path = None
    line = location.get("line")
    given = location.get("path")
    if given:
        full = os.path.join(config_path, given)
        if os.path.isfile(full):
            path = full
        elif os.path.isfile(given):
            path = given
    if path and line:
        return path, int(line)
    if not symbol:
        return None, None
    pattern = DEFINITION_PATTERNS.get(language, r"\b{name}\b")
    regex = re.compile(pattern.format(name=re.escape(symbol)), re.M)
    candidates = [path] if path else []
    if not candidates and cwd and os.path.isdir(cwd):
        for count, candidate in enumerate(_source_files(cwd, language)):
            if count >= limit:
                break
            candidates.append(candidate)
    for candidate in candidates:
        try:
            with open(candidate, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        match = regex.search(text)
        if match:
            return candidate, text.count("\n", 0, match.start()) + 1
    return (path, None) if path else (None, None)


# The configuration editor ------------------------------------------------------

class ConfigEditor(QDialog):
    """editor.js ConfigEditor: Basics (Name, Path, Framework) and Advanced
    (Command, Parser, Save To)."""

    def __init__(self, config=None, has_project=False, has_file=False, language="", parent=None):
        super().__init__(parent)
        self.is_new = config is None
        config = config or {}
        self.setWindowTitle("Create Unittest Config" if self.is_new else "Edit Unittest Config")
        layout = QVBoxLayout(self)
        basics = QFormLayout()
        layout.addWidget(_bold(QLabel("Basics")))
        layout.addLayout(basics)
        self.name = QLineEdit(config.get("name", ""))
        basics.addRow("Name:", self.name)
        path_row = QHBoxLayout()
        self.path = QLineEdit(config.get("path", ""))
        browse = QPushButton("Browse...")
        browse.clicked.connect(self._browse)
        path_row.addWidget(self.path, 1)
        path_row.addWidget(browse)
        basics.addRow("Path:", path_row)
        self.handler = QComboBox()
        self.handler.addItem(SELECT_ONE, "")
        for handler in unittests.HANDLERS.values():
            self.handler.addItem(handler.title(), handler.id)
        relevant = config.get("handler") or unittests.handler_for_language(language)
        self.handler.setCurrentIndex(max(self.handler.findData(relevant), 0))
        basics.addRow("Framework:", self.handler)
        layout.addWidget(_bold(QLabel("Advanced (optional)")))
        advanced = QFormLayout()
        layout.addLayout(advanced)
        self.command = QLineEdit(config.get("command", ""))
        advanced.addRow("Command:", self.command)
        self.parser = QComboBox()
        self.parser.addItem(SELECT_ONE, "")
        from qtedit.unittests import parsers
        for parser_id, (label, _cls) in parsers.PARSERS.items():
            self.parser.addItem(label, parser_id)
        self.parser.setCurrentIndex(max(self.parser.findData(config.get("parser", "")), 0))
        advanced.addRow("Parser:", self.parser)
        self.save_to = QComboBox()
        for value in unittests.SAVE_TO:
            self.save_to.addItem({"file": "Current File"}.get(value, unittests.SAVE_TO_LABELS[value]), value)
        model = self.save_to.model()
        model.item(1).setEnabled(has_project)
        model.item(2).setEnabled(has_file)
        save_to = config.get("saveTo") or ("project" if self.is_new and has_project else "global")
        self.save_to.setCurrentIndex(max(self.save_to.findData(save_to), 0))
        self.save_to.setEnabled(self.is_new)
        advanced.addRow("Save To:", self.save_to)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self._config_command = config.get("command", "")
        self.handler.currentIndexChanged.connect(self._on_handler)
        for widget in (self.name, self.path):
            widget.textChanged.connect(self._validate)
        self._on_handler(initial=True)
        self.resize(520, self.sizeHint().height())

    def _browse(self):
        path = QFileDialog.getExistingDirectory(self, "Path", self.path.text() or os.path.expanduser("~"))
        if path:
            self.path.setText(path)

    def _on_handler(self, _index=None, initial=False):
        """onChangeHandler / updateState: a framework's own command and
        parser, read only; a custom one's editable."""
        handler = unittests.HANDLERS.get(self.handler.currentData())
        custom = handler is not None and handler.id == "custom"
        if handler is not None and not (custom and initial and self._config_command):
            self.command.setText(handler.command if not custom or not initial else self._config_command)
        self.command.setReadOnly(not custom)
        self.parser.setEnabled(custom)
        if handler is not None and not custom:
            self.parser.setCurrentIndex(max(self.parser.findData(handler.parser), 0))
        self._validate()

    def _validate(self):
        ok = bool(self.name.text().strip() and self.path.text().strip() and self.handler.currentData())
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(ok)

    def values(self):
        return {"name": self.name.text().strip(), "path": self.path.text().strip(),
                "handler": self.handler.currentData() or "", "command": self.command.text(),
                "parser": self.parser.currentData() or "", "saveTo": self.save_to.currentData() or "global"}


def _bold(label):
    font = label.font()
    font.setBold(True)
    label.setFont(font)
    return label

"""The debugger's dialogs: a breakpoint's properties and the Debugging
Options a session starts with (Komodo IDE's debugger options dialog:
interpreter and script arguments, directory, Perl's warnings,
environment)."""

import os
import shlex

from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from qtedit.debugger import base
from qtedit.debugger.breakpoints import ALL_EXCEPTIONS, EXCEPTION, LINE

# koPerlInvocation's warnings values, "enabled" (Komodo's default) first.
PERL_WARNINGS = [("enabled", "Enabled (-w)"), ("disabled", "Disabled (-X)"), ("all", "All (-W)")]
HIT_LABELS = [(">=", "is greater than or equal to"), ("==", "is equal to"),
              ("%", "is a multiple of")]


class BreakpointDialog(QDialog):
    """A breakpoint's properties, on Komodo's breakpoint type tabs: a
    line breakpoint's file and line, with a condition and a hit count,
    or the exception an exception breakpoint breaks on. Either is
    enabled or not."""

    def __init__(self, bp=None, path="", line=1, supports_hits=True, languages=(), kind=None,
                 parent=None):
        super().__init__(parent)
        self.setWindowTitle("Breakpoint Properties" if bp is not None else "New Breakpoint")
        self.tabs = QTabWidget()
        line_page = QWidget()
        form = QFormLayout(line_page)
        line_bp = bp if bp is not None and not bp.is_exception else None
        self.file_edit = QLineEdit(line_bp.path if line_bp is not None else path)
        browse = QPushButton("Browse...")
        browse.clicked.connect(self._browse)
        file_row = QHBoxLayout()
        file_row.addWidget(self.file_edit, 1)
        file_row.addWidget(browse)
        form.addRow("File:", file_row)
        self.line_spin = QSpinBox()
        self.line_spin.setRange(1, 10_000_000)
        self.line_spin.setValue(line_bp.line if line_bp is not None else max(1, line or 1))
        form.addRow("Line:", self.line_spin)
        self.condition_edit = QLineEdit(line_bp.condition if line_bp is not None else "")
        self.condition_edit.setPlaceholderText("break only when this expression is true")
        form.addRow("Condition:", self.condition_edit)
        self.hits_check = QCheckBox("Break when the hit count")
        self.hits_combo = QComboBox()
        for op, label in HIT_LABELS:
            self.hits_combo.addItem(label, op)
        self.hits_spin = QSpinBox()
        self.hits_spin.setRange(1, 1_000_000)
        hits_row = QHBoxLayout()
        hits_row.addWidget(self.hits_check)
        hits_row.addWidget(self.hits_combo)
        hits_row.addWidget(self.hits_spin)
        hits_row.addStretch(1)
        form.addRow("Hit count:", hits_row)
        if line_bp is not None and line_bp.hit_value:
            self.hits_check.setChecked(True)
            self.hits_spin.setValue(line_bp.hit_value)
            self.hits_combo.setCurrentIndex(max(0, self.hits_combo.findData(line_bp.hit_condition)))
        self.hits_check.toggled.connect(self._update)
        if not supports_hits:
            note = QLabel("This language's debugger ignores hit counts.")
            note.setEnabled(False)
            form.addRow("", note)
        self.tabs.addTab(line_page, "Line")

        exception_page = QWidget()
        exception_form = QFormLayout(exception_page)
        exception_bp = bp if bp is not None and bp.is_exception else None
        self.all_exceptions_check = QCheckBox("Break on every exception")
        self.exception_edit = QLineEdit()
        self.exception_edit.setPlaceholderText("e.g. ValueError, TypeError, RuntimeException")
        if exception_bp is not None:
            if exception_bp.exception == ALL_EXCEPTIONS:
                self.all_exceptions_check.setChecked(True)
            else:
                self.exception_edit.setText(exception_bp.exception)
        exception_form.addRow("Exception:", self.exception_edit)
        exception_form.addRow("", self.all_exceptions_check)
        self.language_combo = QComboBox()
        self.language_combo.addItem("All languages", "")
        for language in languages:
            self.language_combo.addItem(language, language)
        if exception_bp is not None:
            self.language_combo.setCurrentIndex(max(0, self.language_combo.findData(exception_bp.language)))
        exception_form.addRow("Language:", self.language_combo)
        self.all_exceptions_check.toggled.connect(self._update)
        self.exception_edit.textChanged.connect(self._update)
        self.tabs.addTab(exception_page, "Exception")

        if bp is not None:
            # A breakpoint keeps its type.
            self.tabs.setTabEnabled(0 if bp.is_exception else 1, False)
            self.tabs.setCurrentIndex(1 if bp.is_exception else 0)
        elif kind == EXCEPTION:
            self.tabs.setCurrentIndex(1)
        self.tabs.currentChanged.connect(self._update)

        self.enabled_check = QCheckBox("Enabled")
        self.enabled_check.setChecked(bp.enabled if bp is not None else True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.file_edit.textChanged.connect(self._update)
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(self.enabled_check)
        layout.addWidget(buttons)
        self._update()

    def _browse(self):
        path, _filter = QFileDialog.getOpenFileName(self, "Breakpoint File", self.file_edit.text())
        if path:
            self.file_edit.setText(path)

    def kind(self):
        return EXCEPTION if self.tabs.currentIndex() == 1 else LINE

    def _update(self):
        on = self.hits_check.isChecked()
        self.hits_combo.setEnabled(on)
        self.hits_spin.setEnabled(on)
        every = self.all_exceptions_check.isChecked()
        self.exception_edit.setEnabled(not every)
        if self.kind() == EXCEPTION:
            self.ok_button.setEnabled(every or bool(self.exception_edit.text().strip()))
        else:
            self.ok_button.setEnabled(bool(self.file_edit.text().strip()))

    def values(self):
        """A line breakpoint's (path, line, properties for
        BreakpointManager)."""
        path = os.path.abspath(os.path.expanduser(self.file_edit.text().strip()))
        hits = self.hits_check.isChecked()
        return path, self.line_spin.value(), {
            "enabled": self.enabled_check.isChecked(),
            "condition": self.condition_edit.text().strip(),
            "hit_value": self.hits_spin.value() if hits else 0,
            "hit_condition": self.hits_combo.currentData() if hits else ">=",
        }

    def exception_values(self):
        """An exception breakpoint's properties for BreakpointManager."""
        every = self.all_exceptions_check.isChecked()
        return {
            "exception": ALL_EXCEPTIONS if every else self.exception_edit.text().strip(),
            "language": self.language_combo.currentData() or "",
            "enabled": self.enabled_check.isChecked(),
        }


def split_args(text):
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


def join_args(args):
    return shlex.join(args or [])


class DebugOptionsDialog(QDialog):
    """Debugging Options: what a new session runs."""

    def __init__(self, options, languages, title="Debugging Options", parent=None):
        """options: the saved dict for this file (see options_to_config)."""
        super().__init__(parent)
        self.setWindowTitle(title)
        tabs = QTabWidget()
        general = QWidget()
        form = QFormLayout(general)
        self.language_combo = QComboBox()
        for language in languages:
            self.language_combo.addItem(language)
        index = self.language_combo.findText(options.get("language", ""))
        self.language_combo.setCurrentIndex(max(0, index))
        form.addRow("Language:", self.language_combo)
        self.interpreter_edit = QLineEdit(options.get("interpreter", ""))
        self.interpreter_edit.setPlaceholderText("the language's default interpreter")
        form.addRow("Interpreter:", self._with_browse(self.interpreter_edit, file=True))
        self.interpreter_args_edit = QLineEdit(join_args(options.get("interpreter_args")))
        form.addRow("Interpreter Arguments:", self.interpreter_args_edit)
        self.script_edit = QLineEdit(options.get("script", ""))
        form.addRow("Script:", self._with_browse(self.script_edit, file=True))
        self.args_edit = QLineEdit(join_args(options.get("args")))
        form.addRow("Script Arguments:", self.args_edit)
        self.cwd_edit = QLineEdit(options.get("cwd", ""))
        self.cwd_edit.setPlaceholderText("the script's directory")
        form.addRow("Directory:", self._with_browse(self.cwd_edit, file=False))
        # koPerlInvocation's warnings: -w, -X or -W (Perl only).
        self.warnings_combo = QComboBox()
        for value, label in PERL_WARNINGS:
            self.warnings_combo.addItem(label, value)
        self.warnings_combo.setCurrentIndex(max(0, self.warnings_combo.findData(
            options.get("warnings") or PERL_WARNINGS[0][0])))
        form.addRow("Warnings:", self.warnings_combo)
        self._form = form
        self.language_combo.currentTextChanged.connect(self._language_changed)
        self._language_changed(self.language_combo.currentText())
        tabs.addTab(general, "General")

        env_page = QWidget()
        env_layout = QVBoxLayout(env_page)
        env_layout.addWidget(QLabel("Added to the environment the program runs in:"))
        self.env_table = QTableWidget(0, 2)
        self.env_table.setHorizontalHeaderLabels(["Variable", "Value"])
        self.env_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.env_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        for name, value in sorted((options.get("env") or {}).items()):
            self._add_env_row(name, value)
        env_layout.addWidget(self.env_table, 1)
        env_buttons = QHBoxLayout()
        add = QPushButton("New...")
        add.clicked.connect(lambda: self._add_env_row("", "", edit=True))
        remove = QPushButton("Delete")
        remove.clicked.connect(self._remove_env_rows)
        env_buttons.addWidget(add)
        env_buttons.addWidget(remove)
        env_buttons.addStretch(1)
        env_layout.addLayout(env_buttons)
        tabs.addTab(env_page, "Environment")

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.script_edit.textChanged.connect(
            lambda text: self.ok_button.setEnabled(bool(text.strip())))
        self.ok_button.setEnabled(bool(self.script_edit.text().strip()))
        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        layout.addWidget(buttons)
        self.resize(560, self.sizeHint().height())

    def _language_changed(self, language):
        self._form.setRowVisible(self.warnings_combo, language == "Perl")

    def _with_browse(self, edit, file):
        row = QHBoxLayout()
        row.addWidget(edit, 1)
        button = QPushButton("Browse...")

        def browse():
            if file:
                path, _filter = QFileDialog.getOpenFileName(self, "", edit.text())
            else:
                path = QFileDialog.getExistingDirectory(self, "", edit.text())
            if path:
                edit.setText(path)
        button.clicked.connect(browse)
        row.addWidget(button)
        return row

    def _add_env_row(self, name, value, edit=False):
        row = self.env_table.rowCount()
        self.env_table.insertRow(row)
        self.env_table.setItem(row, 0, QTableWidgetItem(name))
        self.env_table.setItem(row, 1, QTableWidgetItem(value))
        if edit:
            self.env_table.setCurrentCell(row, 0)
            self.env_table.editItem(self.env_table.item(row, 0))

    def _remove_env_rows(self):
        for row in sorted({index.row() for index in self.env_table.selectedIndexes()}, reverse=True):
            self.env_table.removeRow(row)

    def options(self):
        env = {}
        for row in range(self.env_table.rowCount()):
            name_item = self.env_table.item(row, 0)
            value_item = self.env_table.item(row, 1)
            name = name_item.text().strip() if name_item is not None else ""
            if name:
                env[name] = value_item.text() if value_item is not None else ""
        return {
            "language": self.language_combo.currentText(),
            "interpreter": self.interpreter_edit.text().strip(),
            "interpreter_args": split_args(self.interpreter_args_edit.text()),
            "script": self.script_edit.text().strip(),
            "args": split_args(self.args_edit.text()),
            "cwd": self.cwd_edit.text().strip(),
            "env": env,
            "warnings": self.warnings_combo.currentData(),
        }


def options_to_config(options):
    script = os.path.abspath(os.path.expanduser(options["script"]))
    cwd = options.get("cwd") or ""
    return base.LaunchConfig(
        path=script,
        args=list(options.get("args") or []),
        cwd=os.path.abspath(os.path.expanduser(cwd)) if cwd else None,
        env=dict(options.get("env") or {}),
        interpreter=options.get("interpreter") or None,
        interpreter_args=list(options.get("interpreter_args") or []),
        warnings=options.get("warnings") or None,
    )

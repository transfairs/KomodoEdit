"""Branches and merge conflicts: the windows behind File > Source
Control and the Git pane. All git work goes through vcs.py.

Komodo Edit 12.10 has no source control at all; these follow the
plain layout of Komodo's other list dialogs (a list with its buttons on
the right) and of its diff window (side by side, monospaced).
"""
import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from qtedit import conflicts, vcs

NAME_ROLE = Qt.ItemDataRole.UserRole + 1
REMOTE_ROLE = Qt.ItemDataRole.UserRole + 2


def _fixed_font():
    font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    font.setStyleHint(QFont.StyleHint.Monospace)
    return font


# -- branches --------------------------------------------------------------------

class NewBranchDialog(QDialog):
    def __init__(self, branches, start="", parent=None):
        super().__init__(parent)
        self.setWindowTitle("New Branch")
        self.name = QLineEdit()
        self.start = QComboBox()
        self.start.addItem("Current commit (HEAD)", "")
        for branch in branches:
            self.start.addItem(branch, branch)
        index = self.start.findData(start)
        self.start.setCurrentIndex(max(0, index))
        self.checkout = QCheckBox("Check out the new branch")
        self.checkout.setChecked(True)
        form = QFormLayout()
        form.addRow("&Name:", self.name)
        form.addRow("&Start from:", self.start)
        form.addRow("", self.checkout)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self._ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self._ok.setEnabled(False)
        self.name.textChanged.connect(lambda text: self._ok.setEnabled(bool(text.strip())))
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def values(self):
        return self.name.text().strip(), self.start.currentData(), self.checkout.isChecked()


class BranchesDialog(QDialog):
    """The repository's branches: check out, create, rename, delete and
    merge into the current one."""

    changed = Signal()  # the work tree or the branches changed
    conflictsFound = Signal(list)  # [path relative to the root] after a merge

    def __init__(self, root, parent=None):
        super().__init__(parent)
        self.root = root
        self.setWindowTitle("Branches")
        self.resize(640, 400)
        self._current = QLabel()
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Branch", "Commit", "Subject"])
        self.tree.setRootIsDecorated(True)
        self.tree.itemSelectionChanged.connect(self._update_buttons)
        self.tree.itemDoubleClicked.connect(lambda item, _c: self._checkout_selected())

        self.buttons = {}
        column = QVBoxLayout()
        for key, label, slot in (
            ("checkout", "&Check Out", self._checkout_selected),
            ("new", "&New Branch...", self._new_branch),
            ("rename", "&Rename...", self._rename_selected),
            ("delete", "&Delete", self._delete_selected),
            ("merge", "&Merge into Current", self._merge_selected),
        ):
            button = QPushButton(label)
            button.clicked.connect(slot)
            column.addWidget(button)
            self.buttons[key] = button
        column.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        column.addWidget(close)

        row = QHBoxLayout()
        row.addWidget(self.tree, 1)
        row.addLayout(column)
        layout = QVBoxLayout(self)
        layout.addWidget(self._current)
        layout.addLayout(row)
        self.refresh()

    # The list -----------------------------------------------------------------------

    def refresh(self):
        selected = self.selected()
        self.tree.clear()
        current = vcs.current_branch(self.root)
        self._current.setText(f"Current branch: <b>{current or '(none)'}</b>")
        groups = {}
        bold = QFont(self.tree.font())
        bold.setBold(True)
        for branch in vcs.git_branches(self.root):
            key = "Remote" if branch.remote else "Local"
            group = groups.get(key)
            if group is None:
                group = groups[key] = QTreeWidgetItem(self.tree, [key])
                group.setFlags(Qt.ItemFlag.ItemIsEnabled)
                group.setExpanded(True)
            name = branch.name
            if branch.upstream:
                name = f"{branch.name} \u2192 {branch.upstream}"
            item = QTreeWidgetItem(group, [name, branch.commit, branch.subject])
            item.setData(0, NAME_ROLE, branch.name)
            item.setData(0, REMOTE_ROLE, branch.remote)
            if branch.current:
                for col in range(3):
                    item.setFont(col, bold)
            if selected and branch.name == selected[0] and branch.remote == selected[1]:
                item.setSelected(True)
        for col in range(2):
            self.tree.resizeColumnToContents(col)
        self._update_buttons()

    def select(self, name):
        for item in self._items():
            item.setSelected(item.data(0, NAME_ROLE) == name)

    def _items(self):
        for i in range(self.tree.topLevelItemCount()):
            group = self.tree.topLevelItem(i)
            for j in range(group.childCount()):
                yield group.child(j)

    def selected(self):
        """(name, remote) of the selected branch, or None."""
        for item in self.tree.selectedItems():
            name = item.data(0, NAME_ROLE)
            if name:
                return name, bool(item.data(0, REMOTE_ROLE))
        return None

    def _is_current(self, name):
        return name == vcs.current_branch(self.root)

    def _update_buttons(self):
        selected = self.selected()
        local = selected is not None and not selected[1]
        other = selected is not None and not self._is_current(selected[0])
        self.buttons["checkout"].setEnabled(other)
        self.buttons["rename"].setEnabled(local)
        self.buttons["delete"].setEnabled(local and other)
        self.buttons["merge"].setEnabled(other)

    # Operations (each also callable without the dialog's questions) ----------------

    def checkout(self, name):
        return self._done(*vcs.git_checkout(self.root, name), what="Check Out")

    def create(self, name, start="", checkout=True):
        return self._done(*vcs.git_create_branch(self.root, name, start, checkout), what="New Branch")

    def rename(self, old, new):
        return self._done(*vcs.git_rename_branch(self.root, old, new), what="Rename Branch")

    def delete(self, name, force=False):
        return self._done(*vcs.git_delete_branch(self.root, name, force), what="Delete Branch")

    def merge(self, name):
        ok, output = vcs.git_merge(self.root, name)
        conflicted = vcs.conflicted_files(self.root)
        self.refresh()
        self.changed.emit()
        if conflicted:
            self.conflictsFound.emit(conflicted)
            return False
        if not ok:
            self._warn("Merge", output)
        return ok

    def _done(self, ok, output, what):
        if not ok:
            self._warn(what, output)
            return False
        self.refresh()
        self.changed.emit()
        return True

    def _warn(self, title, output):
        QMessageBox.warning(self, title, output or "git failed.")

    # Buttons ---------------------------------------------------------------------

    def _checkout_selected(self):
        selected = self.selected()
        if selected and not self._is_current(selected[0]):
            self.checkout(selected[0])

    def _new_branch(self):
        names = [b.name for b in vcs.git_branches(self.root)]
        selected = self.selected()
        dialog = NewBranchDialog(names, selected[0] if selected else "", self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            name, start, checkout = dialog.values()
            if self.create(name, start, checkout):
                self.select(name)

    def _rename_selected(self):
        from PySide6.QtWidgets import QInputDialog
        selected = self.selected()
        if not selected:
            return
        new, ok = QInputDialog.getText(self, "Rename Branch", "New name:", text=selected[0])
        if ok and new.strip() and new.strip() != selected[0]:
            if self.rename(selected[0], new.strip()):
                self.select(new.strip())

    def _delete_selected(self):
        selected = self.selected()
        if not selected:
            return
        name = selected[0]
        answer = QMessageBox.question(self, "Delete Branch", f"Delete the branch \u201c{name}\u201d?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        ok, output = vcs.git_delete_branch(self.root, name)
        if not ok:
            answer = QMessageBox.question(
                self, "Delete Branch",
                f"{output}\n\nDelete \u201c{name}\u201d anyway? Its unmerged commits are lost.")
            if answer != QMessageBox.StandardButton.Yes:
                return
            if not self.delete(name, force=True):
                return
        self.refresh()
        self.changed.emit()

    def _merge_selected(self):
        selected = self.selected()
        if selected:
            self.merge(selected[0])


# -- conflicts -------------------------------------------------------------------

def _pane(title):
    widget = QWidget()
    label = QLabel(title)
    text = QPlainTextEdit()
    text.setFont(_fixed_font())
    text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(label)
    layout.addWidget(text)
    return widget, label, text


class ConflictWindow(QDialog):
    """One conflicted file: each conflict's two sides (and the base, with
    diff3 markers) and the result, which is chosen from them or written by
    hand. Saving writes the file and marks it resolved."""

    resolved = Signal(str)  # the file's absolute path

    def __init__(self, root, rel_path, parent=None):
        super().__init__(parent)
        self.setWindowFlag(Qt.WindowType.Window)
        self.root = root
        self.rel_path = rel_path
        self.path = os.path.join(root, *rel_path.split("/"))
        self.setWindowTitle(f"Resolve Conflicts: {rel_path}")
        self.resize(980, 640)
        with open(self.path, encoding="utf-8", errors="surrogateescape", newline="") as f:
            self.parts = conflicts.parse(f.read())
        self.conflicts = conflicts.conflicts_of(self.parts)
        self.resolutions = [None] * len(self.conflicts)
        self.index = 0

        self._position = QLabel()
        self._previous = QPushButton("&Previous")
        self._previous.clicked.connect(lambda: self.show_conflict(self.index - 1))
        self._next = QPushButton("&Next")
        self._next.clicked.connect(lambda: self.show_conflict(self.index + 1))
        top = QHBoxLayout()
        top.addWidget(self._position, 1)
        top.addWidget(self._previous)
        top.addWidget(self._next)

        sides = QSplitter(Qt.Orientation.Horizontal)
        ours, self._ours_label, self.ours = _pane("Ours")
        base, self._base_label, self.base = _pane("Base")
        theirs, self._theirs_label, self.theirs = _pane("Theirs")
        for widget, text in ((ours, self.ours), (base, self.base), (theirs, self.theirs)):
            text.setReadOnly(True)
            sides.addWidget(widget)
        self._base_widget = base

        choices = QHBoxLayout()
        self.choice_buttons = {}
        for choice, label in ((conflicts.OURS, "Use &Ours"), (conflicts.THEIRS, "Use &Theirs"),
                              (conflicts.OURS_THEN_THEIRS, "Ours, then Theirs"),
                              (conflicts.THEIRS_THEN_OURS, "Theirs, then Ours")):
            button = QPushButton(label)
            button.clicked.connect(lambda _c=False, ch=choice: self.choose(ch))
            choices.addWidget(button)
            self.choice_buttons[choice] = button
        choices.addStretch(1)

        result, self._result_label, self.result = _pane("Result")
        self.result.textChanged.connect(self._on_result_edited)
        self._filling = False

        lower = QWidget()
        lower_layout = QVBoxLayout(lower)
        lower_layout.setContentsMargins(0, 0, 0, 0)
        lower_layout.addLayout(choices)
        lower_layout.addWidget(result)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(sides)
        split.addWidget(lower)

        self._whole_ours = QPushButton("Use Ours for the File")
        self._whole_ours.clicked.connect(lambda: self.take_side("ours"))
        self._whole_theirs = QPushButton("Use Theirs for the File")
        self._whole_theirs.clicked.connect(lambda: self.take_side("theirs"))
        self.save_button = QPushButton("&Save and Mark Resolved")
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self.save)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(self._whole_ours)
        bottom.addWidget(self._whole_theirs)
        bottom.addStretch(1)
        bottom.addWidget(self.save_button)
        bottom.addWidget(cancel)

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(split, 1)
        layout.addLayout(bottom)
        if self.conflicts:
            self.show_conflict(0)
        else:
            # A file deleted on one side, or one resolved by hand: no
            # markers, but one side or the file as it is can still be taken.
            self._position.setText("No conflict markers in this file: keep it as it is "
                                   "(Save and Mark Resolved) or use one side for the file.")
            self._base_widget.hide()
            for button in (*self.choice_buttons.values(), self._previous, self._next):
                button.setEnabled(False)
            self._update_state()

    def show_conflict(self, index):
        if not 0 <= index < len(self.conflicts):
            return
        self.index = index
        conflict = self.conflicts[index]
        self._ours_label.setText(f"Ours ({conflict.ours_label})" if conflict.ours_label else "Ours")
        self._theirs_label.setText(f"Theirs ({conflict.theirs_label})" if conflict.theirs_label else "Theirs")
        self.ours.setPlainText(conflict.ours)
        self.theirs.setPlainText(conflict.theirs)
        self._base_widget.setVisible(conflict.base is not None)
        self.base.setPlainText(conflict.base or "")
        self._fill_result()
        self._update_state()

    def _fill_result(self):
        resolution = self.resolutions[self.index]
        self._filling = True
        self.result.setPlainText(self.conflicts[self.index].original if resolution is None else resolution)
        self._filling = False

    def choose(self, choice):
        """Resolve the shown conflict with one of conflicts' choices."""
        self.resolutions[self.index] = self.conflicts[self.index].text_for(choice)
        self._fill_result()
        self._update_state()

    def _on_result_edited(self):
        if self._filling or not self.conflicts:
            return
        self.resolutions[self.index] = self.result.toPlainText()
        self._update_state()

    def unresolved(self):
        return sum(1 for r in self.resolutions if r is None)

    def _update_state(self):
        count = len(self.conflicts)
        if count:
            state = "unresolved" if self.resolutions[self.index] is None else "resolved"
            left = self.unresolved()
            self._position.setText(
                f"Conflict {self.index + 1} of {count} ({state}); {left} left to resolve")
            self._previous.setEnabled(self.index > 0)
            self._next.setEnabled(self.index < count - 1)
        self.save_button.setEnabled(self.unresolved() == 0)

    def text(self):
        return conflicts.render(self.parts, self.resolutions)

    def save(self):
        if self.unresolved():
            return False
        with open(self.path, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
            f.write(self.text())
        ok, output = vcs.git_mark_resolved(self.root, self.rel_path)
        if not ok:
            QMessageBox.warning(self, "Resolve Conflicts", output)
            return False
        self.resolved.emit(self.path)
        self.accept()
        return True

    def take_side(self, side):
        ok, output = vcs.git_take_side(self.root, self.rel_path, side)
        if not ok:
            QMessageBox.warning(self, "Resolve Conflicts", output)
            return False
        self.resolved.emit(self.path)
        self.accept()
        return True

"""Komodo's generic dialogs (dialogs/selectFromList.xul, alert.xul,
yesNo.xul, yesNoCancel.xul, prompt.xul as driven by ko.dialogs in
library/dialogs.js), including their "don't ask me again" prefs.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QStyle,
    QVBoxLayout,
)

# offerToSave assigns the prompt string to `title` (a Komodo bug), so the
# window shows it as its title and no prompt line appears.
TITLE = "Please select the files you wish to save"


class SelectFromListDialog(QDialog):
    """selectFromList.xul for the "one-or-more"/"zero-or-more" selection
    conditions: every item selected, Select All / Clear All, and OK/Cancel
    or (yes_no_cancel) three buttons. single: the "one" condition, one
    item chosen (selected_index, else the first)."""

    def __init__(self, title, prompt, labels, buttons=None, yes_no_cancel=False,
                 do_not_ask_ui=False, zero_ok=True, parent=None, default_none=False, single=False,
                 selected_index=None):
        super().__init__(parent)
        if title:
            self.setWindowTitle(title)
        self.resize(400, 350)  # selectFromList.xul width/height
        self.setMinimumWidth(400)
        self._zero_ok = zero_ok
        layout = QVBoxLayout(self)
        if prompt:
            label = QLabel(prompt)
            label.setWordWrap(True)
            layout.addWidget(label)

        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        # crop="center": no horizontal scrolling, elide in the middle.
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.list.addItems(labels)
        if single:
            zero_ok = self._zero_ok = False
            self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            if labels:
                index = selected_index if selected_index is not None and 0 <= selected_index < len(labels) else 0
                self.list.setCurrentRow(index)
            self.list.itemDoubleClicked.connect(lambda _item: self._clicked(self._accept))
        elif not default_none:  # "zero-or-more-default-none" starts empty
            self.list.selectAll()
        self.list.itemSelectionChanged.connect(self._selection_changed)
        layout.addWidget(self.list, 1)

        row = QHBoxLayout()
        self.do_not_ask = QCheckBox("Don't ask me again.")
        self.do_not_ask.setVisible(do_not_ask_ui)
        row.addWidget(self.do_not_ask)
        row.addStretch(1)
        for text, slot in (("Select All", self.list.selectAll), ("Clear All", self.list.clearSelection)):
            button = QPushButton(text)
            button.setAutoDefault(False)
            button.clicked.connect(slot)
            button.setVisible(not single)
            row.addWidget(button)
        layout.addLayout(row)

        names = buttons or (["Yes", "No", "Cancel"] if yes_no_cancel else ["OK", "Cancel"])
        box = QDialogButtonBox()
        self._accept = box.addButton(names[0], QDialogButtonBox.ButtonRole.AcceptRole)
        self._no = (box.addButton(names[1], QDialogButtonBox.ButtonRole.DestructiveRole)
                    if yes_no_cancel else None)
        box.addButton(names[-1], QDialogButtonBox.ButtonRole.RejectRole)
        self._accept.setDefault(True)
        self._choice = None
        box.clicked.connect(self._clicked)
        layout.addWidget(box)
        if single:
            self._selection_changed()

    def _selection_changed(self):
        """OnSelectionChange: "one-or-more" needs a selection to accept."""
        if self._zero_ok:
            return
        any_selected = bool(self.list.selectedItems())
        for button in (self._accept, self._no):
            if button is not None:
                button.setEnabled(any_selected)
        self.do_not_ask.setEnabled(any_selected)
        if not any_selected:
            self.do_not_ask.setChecked(False)

    def _clicked(self, button):
        self._choice = button
        self.accept() if button in (self._accept, self._no) else self.reject()

    def ask(self):
        """Indexes of the selected items ([] for the "No" button), or None
        for Cancel."""
        if self.exec() != QDialog.DialogCode.Accepted:
            return None
        if self._no is not None and self._choice is self._no:
            return []
        return sorted(self.list.row(item) for item in self.list.selectedItems())


class SaveModifiedDialog(SelectFromListDialog):
    """viewManager.offerToSave: the dirty buffers, all selected, with
    Save / Do Not Save / Cancel."""

    def __init__(self, labels, parent=None):
        super().__init__(TITLE, None, labels, ["Save", "Do Not Save", "Cancel"],
                         yes_no_cancel=True, parent=parent)
        self._save = self._accept


def select_from_list(prefs, title, prompt, labels, do_not_ask_pref=None, zero_ok=True, parent=None,
                     yes_no_cancel=False, buttons=None, default_none=False, single=False, selected_index=None):
    """ko.dialogs.selectFromList for a multiple selection: indexes of the
    chosen items, or None for Cancel. With do_not_ask_pref, a stored
    "All"/"None" answer skips the dialog, and ticking the box stores one
    (only when all or none were chosen)."""
    bpref = spref = None
    if do_not_ask_pref:
        bpref, spref = f"donotask_{do_not_ask_pref}", f"donotask_action_{do_not_ask_pref}"
        if prefs.get(bpref, False):
            action = prefs.get(spref, "")
            if action == "All":
                return list(range(len(labels)))
            if action == "None":
                return []
            prefs.set(bpref, False)  # illegal action: reset the prefs
            prefs.set(spref, "")
    dialog = SelectFromListDialog(title, prompt, labels, buttons=buttons, yes_no_cancel=yes_no_cancel,
                                  do_not_ask_ui=bool(do_not_ask_pref), zero_ok=zero_ok, parent=parent,
                                  default_none=default_none, single=single, selected_index=selected_index)
    try:
        selected = dialog.ask()
        if selected is not None and bpref and dialog.do_not_ask.isChecked():
            if len(selected) in (0, len(labels)):
                prefs.set(bpref, True)
                prefs.set(spref, "All" if selected else "None")
        return selected
    finally:
        dialog.deleteLater()


class MessageDialog(QDialog):
    """alert.xul / yesNo.xul / yesNoCancel.xul: an icon, the prompt, an
    optional read-only text box, an optional "don't ask" box and the
    buttons (the first is OK/Yes; Esc means the last one)."""

    def __init__(self, prompt, text=None, title=None, buttons=("OK",), default=None,
                 icon=QStyle.StandardPixmap.SP_MessageBoxWarning, do_not_ask_label=None,
                 tooltips=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title or "Komodo")
        self.setMinimumWidth(640 if text is not None else 0)
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        image = QLabel()
        size = self.style().pixelMetric(QStyle.PixelMetric.PM_MessageBoxIconSize)
        image.setPixmap(self.style().standardIcon(icon).pixmap(size))
        image.setAlignment(Qt.AlignmentFlag.AlignTop)
        row.addWidget(image)
        column = QVBoxLayout()
        if prompt:
            label = QLabel(prompt)
            label.setWordWrap(True)
            column.addWidget(label)
        if text is not None:
            box = QPlainTextEdit(text)
            box.setReadOnly(True)
            box.setMinimumHeight(box.fontMetrics().lineSpacing() * 8)
            column.addWidget(box, 1)
        row.addLayout(column, 1)
        layout.addLayout(row, 1)
        self.do_not_ask = QCheckBox(do_not_ask_label or "")
        self.do_not_ask.setVisible(bool(do_not_ask_label))
        layout.addWidget(self.do_not_ask)
        box = QDialogButtonBox()
        box.setCenterButtons(len(buttons) == 1)
        self.response = buttons[-1]
        for name in buttons:
            button = box.addButton(name, QDialogButtonBox.ButtonRole.ActionRole)
            button.setAutoDefault(False)
            button.setDefault(name == (default or buttons[0]))
            if tooltips and tooltips.get(name):
                button.setToolTip(tooltips[name])
            button.clicked.connect(lambda _c=False, n=name: self._answer(n))
        layout.addWidget(box)

    def _answer(self, name):
        self.response = name
        self.accept()

    def ask(self):
        self.exec()
        return self.response


def _ask(prefs, do_not_ask_pref, answers, dialog_args, label, names=None):
    """The doNotAsk handling of ko.dialogs.yesNo / yesNoCancel / alert."""
    bpref = f"donotask_{do_not_ask_pref}" if do_not_ask_pref else None
    spref = f"donotask_action_{do_not_ask_pref}" if do_not_ask_pref else None
    if bpref and prefs.get(bpref, False):
        action = prefs.get(spref, "") if answers else None
        if not answers or action in answers:
            return action
        prefs.set(bpref, False)  # illegal action: reset the prefs
        prefs.set(spref, "")
    dialog = MessageDialog(**dialog_args, do_not_ask_label=label if bpref else None)
    try:
        response = dialog.ask()
        if bpref and dialog.do_not_ask.isChecked():
            prefs.set(bpref, True)
            if answers:
                prefs.set(spref, (names or {}).get(response, response))
        return response
    finally:
        dialog.deleteLater()


def alert(prefs, prompt, text=None, title=None, do_not_ask_pref=None, parent=None):
    """ko.dialogs.alert."""
    _ask(prefs, do_not_ask_pref, None,
         dict(prompt=prompt, text=text, title=title, parent=parent), "Don't show me this again.")


def yes_no(prefs, prompt, response="Yes", text=None, title=None, do_not_ask_pref=None, parent=None):
    """ko.dialogs.yesNo: "Yes" or "No" (also for Esc)."""
    return _ask(prefs, do_not_ask_pref, ("Yes", "No"),
                dict(prompt=prompt, text=text, title=title, buttons=("Yes", "No"), default=response,
                     icon=QStyle.StandardPixmap.SP_MessageBoxQuestion, parent=parent),
                "Don't ask me again.")


def yes_no_cancel(prefs, prompt, response="Yes", text=None, title=None, do_not_ask_pref=None,
                  parent=None):
    """ko.dialogs.yesNoCancel: "Yes", "No" or "Cancel" (also for Esc)."""
    return _ask(prefs, do_not_ask_pref, ("Yes", "No"),
                dict(prompt=prompt, text=text, title=title, buttons=("Yes", "No", "Cancel"),
                     default=response, icon=QStyle.StandardPixmap.SP_MessageBoxQuestion,
                     parent=parent),
                "Don't ask me again.")


def custom_buttons(prefs, prompt, buttons, response=None, text=None, title=None, do_not_ask_pref=None,
                   tooltips=None, parent=None):
    """ko.dialogs.customButtons: the label of the button pressed, without
    its "&" accelerator marker (the last button for Esc). With
    do_not_ask_pref the answer is remembered when "Don't ask me again." is
    ticked (donotask_<pref> / donotask_action_<pref>). tooltips: label to
    tooltip."""
    default = next((b for b in buttons if b.replace("&", "") == response), None)
    plain = {b: b.replace("&", "") for b in buttons}
    answer = _ask(prefs, do_not_ask_pref, tuple(plain.values()),
                  dict(prompt=prompt, text=text, title=title, buttons=tuple(buttons), default=default,
                       icon=QStyle.StandardPixmap.SP_MessageBoxQuestion,
                       tooltips={b: (tooltips or {}).get(plain[b]) for b in buttons}, parent=parent),
                  "Don't ask me again.", plain)
    return answer.replace("&", "") if answer else answer


def prompt(prompt_text, value="", title=None, selection=None, parent=None):
    """ko.dialogs.prompt with a single-line textbox: the entered text, or
    None for Cancel. selection: (start, end) to select in the value."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(title or "Komodo")
    layout = QVBoxLayout(dialog)
    if prompt_text:
        label = QLabel(prompt_text)
        label.setWordWrap(True)
        layout.addWidget(label)
    edit = QLineEdit(value)
    layout.addWidget(edit)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if selection is not None:
        start, end = selection
        edit.setSelection(start, end - start)
    try:
        return edit.text() if dialog.exec() == QDialog.DialogCode.Accepted else None
    finally:
        dialog.deleteLater()

"""ko.dialogs.prompt and prompt2 as the Rails generators use them: one
or two values, each field remembering what was entered (its mruName).
"""
from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QVBoxLayout

MRU_MAX = 10


def mru_entries(prefs, name):
    value = prefs.get(name) if prefs is not None and name else None
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def mru_add(prefs, name, value):
    if prefs is None or not name or not value:
        return
    entries = [value] + [v for v in mru_entries(prefs, name) if v != value]
    prefs.set(name, entries[:MRU_MAX])


class ValuesDialog(QDialog):
    """prompt.xul: a prompt, then a label and an editable field per value
    (with that field's earlier entries)."""

    def __init__(self, title, prompt, fields, prefs=None, parent=None):
        """fields: [(label, value, mru pref name or None)]."""
        super().__init__(parent)
        self.setObjectName("rails-values-dialog")
        self.setWindowTitle(title or "Komodo")
        self.prefs = prefs
        self.fields = fields
        layout = QVBoxLayout(self)
        if prompt:
            text = QLabel(prompt)
            text.setWordWrap(True)
            layout.addWidget(text)
        form = QFormLayout()
        self.edits = []
        for label, value, mru in fields:
            combo = QComboBox()
            combo.setEditable(True)
            combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            combo.addItems(mru_entries(prefs, mru))
            combo.setEditText(value or "")
            combo.setMinimumWidth(300)
            form.addRow(label, combo)
            self.edits.append(combo)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self):
        return [combo.currentText() for combo in self.edits]

    def accept(self):
        for (_label, _value, mru), text in zip(self.fields, self.values()):
            mru_add(self.prefs, mru, text)
        super().accept()


def ask_values(title, prompt, fields, prefs=None, parent=None):
    """The entered values, or None for Cancel."""
    dialog = ValuesDialog(title, prompt, fields, prefs, parent)
    try:
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return dialog.values()
    finally:
        dialog.deleteLater()

"""A tool's Properties (snippetProperties.xul, simplePartProperties.xul
for URLs, customMenuProperties.xul for custom menus and toolbars,
templateProperties.xul): its name and the fields of its kind. A new URL
is made with the same dialog."""
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QSpinBox,
                               QVBoxLayout)

# snippetProperties.xul's checkboxes.
SNIPPET_OPTIONS = (
    ("set_selection", "Maintain selected text or cursor position after insertion"),
    ("indent_relative", "Maintain indentation context after insertion"),
    ("auto_abbreviation", "Auto-Abbreviation"),
    ("treat_as_ejs", "Treat As EJS"),
)
PRETTY_TYPES = {"snippet": "Snippet", "command": "Command", "URL": "URL", "template": "Template",
                "menu": "Custom Menu", "toolbar": "Custom Toolbar", "folder": "Folder"}


def _true(value):
    return str(value).lower() in ("true", "1")


class ToolPropertiesDialog(QDialog):
    def __init__(self, kind, name="", data=None, parent=None):
        super().__init__(parent)
        data = data or {}
        self._kind = kind
        self.setWindowTitle(f"{PRETTY_TYPES.get(kind, kind)} Properties")
        form = QFormLayout()
        self._name = QLineEdit(name)
        form.addRow("Name", self._name)
        self._value = self._cwd = self._priority = self._accesskey = None
        self._checks = {}
        if kind == "URL":
            self._value = QLineEdit(data.get("value", ""))
            form.addRow("Value:", self._value)
        elif kind == "command":
            self._value = QLineEdit(data.get("value", ""))
            form.addRow("Command", self._value)
            self._cwd = QLineEdit(data.get("cwd", ""))
            form.addRow("Start in", self._cwd)
        elif kind in ("menu", "toolbar"):
            self._priority = QSpinBox()
            self._priority.setRange(0, 10000)
            try:
                self._priority.setValue(int(data.get("priority", 100)))
            except (TypeError, ValueError):
                self._priority.setValue(100)
            form.addRow("Priority", self._priority)
            if kind == "menu":
                self._accesskey = QLineEdit(data.get("accesskey", ""))
                self._accesskey.setMaxLength(1)
                form.addRow("Menu Access Key", self._accesskey)
        options = SNIPPET_OPTIONS if kind == "snippet" else (
            SNIPPET_OPTIONS[3:] if kind == "template" else ())
        for key, label in options:
            box = QCheckBox(label)
            box.setChecked(_true(data.get(key, "false")))
            self._checks[key] = box
            form.addRow(box)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def name(self):
        return self._name.text().strip()

    def fields(self):
        """The changed fields, as the tool (or .folderdata) stores them."""
        fields = {key: "true" if box.isChecked() else "false" for key, box in self._checks.items()}
        if self._value is not None:
            fields["value"] = [self._value.text()]
        if self._cwd is not None:
            fields["cwd"] = self._cwd.text().strip()
        if self._priority is not None:
            fields["priority"] = self._priority.value()
        if self._accesskey is not None:
            fields["accesskey"] = self._accesskey.text()
        return fields

"""A macro's properties (project/macroProperties.xul): the Userscript
tab's language and Run in background (its text is edited in an editor
tab), and the Triggers tab: whether it runs on a Komodo event, which
one, and its rank among the macros hooked to it. The "system
notification" trigger (a Mozilla observer topic) has no counterpart in
qtedit and is left out."""
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QRadioButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from qtedit.toolbox.model import TRIGGERS, _truthy

# project.dtd
TRIGGER_LABELS = {
    "trigger_startup": "On startup",
    "trigger_postopen": "After file open",
    "trigger_presave": "Before file save (the userscript can return true to prevent file save)",
    "trigger_postsave": "After file save",
    "trigger_preclose": "Before file close (the userscript can return true to prevent file close)",
    "trigger_postclose": "After file close",
    "trigger_quit": "On shutdown (the userscript can return true to prevent shutdown)",
}


class MacroPropertiesDialog(QDialog):
    def __init__(self, item, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{item.name} Properties")
        data = item.data
        tabs = QTabWidget()
        script_page = QWidget()
        tabs.addTab(script_page, "Userscript")
        script_layout = QVBoxLayout(script_page)
        script_layout.addWidget(QLabel(item.name))
        language_row = QHBoxLayout()
        language_row.addWidget(QLabel("Language:"))
        self._languages = QButtonGroup(self)
        self._language_radios = {}
        language = data.get("language") or "JavaScript"
        for name, label in (("Python", "&Python"), ("JavaScript", "&JavaScript")):
            radio = QRadioButton(label)
            radio.setChecked(name == language)
            self._languages.addButton(radio)
            self._language_radios[name] = radio
            language_row.addWidget(radio)
        language_row.addStretch(1)
        script_layout.addLayout(language_row)
        self.run_in_background = QCheckBox("Run in &background")
        self.run_in_background.setChecked(_truthy(data.get("async")))
        script_layout.addWidget(self.run_in_background)
        script_layout.addStretch(1)
        page = QWidget()
        tabs.addTab(page, "Triggers")
        layout = QVBoxLayout(page)
        layout.addWidget(QLabel(item.name))

        self.enabled = QCheckBox("Userscript should trigger on a Komodo event")
        self.enabled.setChecked(_truthy(data.get("trigger_enabled")))
        group = QGroupBox()
        group_layout = QVBoxLayout(group)
        group_layout.addWidget(self.enabled)
        self._buttons = QButtonGroup(self)
        self._radios = {}
        trigger = data.get("trigger")
        if trigger not in TRIGGERS:
            trigger = "trigger_postopen"  # macroProperties.js's default
        for name in TRIGGERS:
            radio = QRadioButton(TRIGGER_LABELS[name])
            radio.setChecked(name == trigger)
            self._buttons.addButton(radio)
            self._radios[name] = radio
            group_layout.addWidget(radio)
        rank_row = QHBoxLayout()
        rank_row.addWidget(QLabel("Rank:"))
        self.rank = QLineEdit("" if data.get("rank") is None else str(data.get("rank")))
        self.rank.setValidator(QIntValidator(self))
        rank_row.addWidget(self.rank)
        rank_row.addStretch(1)
        group_layout.addLayout(rank_row)
        layout.addWidget(group)
        layout.addStretch(1)
        self.enabled.toggled.connect(self._update_enabling)
        self._update_enabling()

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer = QVBoxLayout(self)
        outer.addWidget(tabs)
        outer.addWidget(buttons)

    def _update_enabling(self):
        on = self.enabled.isChecked()
        for radio in self._radios.values():
            radio.setEnabled(on)
        self.rank.setEnabled(on)

    def language(self):
        return next(name for name, radio in self._language_radios.items() if radio.isChecked())

    def trigger(self):
        return next(name for name, radio in self._radios.items() if radio.isChecked())

    def fields(self):
        """The tool fields peMacro.js stores (rank only when given)."""
        result = {"trigger_enabled": self.enabled.isChecked(), "trigger": self.trigger(),
                  "language": self.language(), "async": self.run_in_background.isChecked()}
        text = self.rank.text().strip()
        result["rank"] = int(text) if text.lstrip("-").isdigit() else None
        return result

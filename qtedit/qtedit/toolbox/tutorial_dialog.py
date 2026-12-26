"""A tutorial's properties (project/tutorialProperties.xul and .js,
peTutorial.js): its name, the Tutorial tab (the YAML meta information
and steps) and the "Logic (optional)" tab, each in an editor; OK, Apply
and Cancel. A new tutorial starts from Komodo's templates. The YAML is
checked before it is saved ("Cannot save tutorial, the format does not
appear to be valid YAML.", with the parser's message).

Komodo bugs not copied:
- OK and Apply were meant to be disabled while the name was empty, but
  updateButtonsEnabled was never called; they are.
- the Cancel prompt's title read "Tutotial was modified".
- Apply on a new tutorial added it to the toolbox again each time; the
  first Apply creates it, later ones save it.
"""
import os

from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFrame, QLabel, QLineEdit, QTabWidget, QVBoxLayout,
                               QWidget)

from qtedit.toolbox import model

INVALID_YAML = "Cannot save tutorial, the format does not appear to be valid YAML."
NEW_NAME = "New Tutorial"  # &newTutorial.label;


def _editor(text, language):
    from qtedit.editor import CodeEditor
    editor = CodeEditor()
    editor.setText(text)
    editor.set_lexer_by_name(language)
    editor.emptyUndoBuffer()
    editor.setSavePoint()
    return editor


class TutorialPropertiesDialog(QDialog):
    """`item` is the tutorial's ToolboxItem; None for a new one in
    `folder`. After OK or Apply, path is the tutorial's file."""

    def __init__(self, item=None, folder=None, parent=None):
        super().__init__(parent)
        from qtedit.tutorials import data_files
        self.setObjectName("dialog-tutorialtool")
        self.item = item
        self.folder = folder
        self.path = item.path if item is not None else None
        self.saved = False
        self.setMinimumSize(800, 600)  # style="min-width: 800px; min-height: 600px;"
        if item is None:
            value = data_files.read(data_files.META_TEMPLATE)
            logic = data_files.read(data_files.LOGIC_TEMPLATE)
            name = NEW_NAME
        else:
            value, logic, name = item.value, item.data.get("logic") or "", item.name
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("tutorialProperties")
        meta_page = QWidget()
        meta_page.setObjectName("tutorialMetaBox")
        meta_layout = QVBoxLayout(meta_page)
        self.name_edit = QLineEdit(name)
        self.name_edit.setObjectName("tutorialname")
        self.name_edit.textChanged.connect(self._name_changed)
        meta_layout.addWidget(self.name_edit)
        self.steps_editor = _editor(value, "YAML")
        self.steps_editor.setObjectName("tutorialsteps")
        meta_layout.addWidget(self.steps_editor, 1)
        self.error_box = QFrame()
        self.error_box.setObjectName("error-wrapper")
        self.error_box.setFrameShape(QFrame.Shape.StyledPanel)
        error_layout = QVBoxLayout(self.error_box)
        error_layout.addWidget(QLabel(INVALID_YAML))
        self.error_message = QLabel()
        self.error_message.setObjectName("error-message")
        self.error_message.setWordWrap(True)
        error_layout.addWidget(self.error_message)
        self.error_box.hide()
        meta_layout.addWidget(self.error_box)
        self.tabs.addTab(meta_page, "Tutorial")
        logic_page = QWidget()
        logic_page.setObjectName("tutorialLogicBox")
        logic_layout = QVBoxLayout(logic_page)
        self.logic_editor = _editor(logic, "JavaScript")
        self.logic_editor.setObjectName("tutoriallogic")
        logic_layout.addWidget(self.logic_editor)
        self.tabs.addTab(logic_page, "Logic (optional)")
        layout.addWidget(self.tabs, 1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Apply
                                        | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.ok)
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self.apply)
        layout.addWidget(self.buttons)
        self._name_changed()
        if item is None:
            self.name_edit.setFocus()
            self.name_edit.selectAll()
        else:
            QWidget.setFocus(self.steps_editor)

    # -- the dialog's state --------------------------------------------------------

    def name(self):
        return self.name_edit.text().strip()

    def value(self):
        return self.steps_editor.current_text()

    def logic(self):
        return self.logic_editor.current_text()

    def modified(self):
        return bool(self.steps_editor.modify() or self.logic_editor.modify())

    def _name_changed(self):
        """UpdateTitle and updateButtonsEnabled."""
        name = self.name()
        self.setWindowTitle(f"'{name}' Properties" if name else "Unnamed 'Tutorial' Properties")
        for button in (QDialogButtonBox.StandardButton.Ok, QDialogButtonBox.StandardButton.Apply):
            self.buttons.button(button).setEnabled(bool(name))

    # -- saving ---------------------------------------------------------------------

    def save(self):
        """saveTool: False (and the error shown) if the YAML is invalid."""
        from qtedit.tutorials.yamlish import YamlError, load
        self.error_box.hide()
        try:
            load(self.value(), markdown_blocks=True)
        except YamlError as exc:
            self.error_message.setText(str(exc))
            self.error_box.show()
            self.tabs.setCurrentIndex(0)
            return False
        name = self.name()
        if not name:
            return False
        if self.path is None:
            folder = self.folder or os.getcwd()
            data = model._item_data(name, model.TUTORIAL, self.value(), "")
            data["logic"] = self.logic().splitlines()
            self.path = model.write_data(folder, data)
        else:
            model.write_tutorial(self.path, self.item.name if self.item is not None else name,
                                 self.value(), self.logic())
            if self.item is not None and name != self.item.name:
                from qtedit.toolbox import operations
                self.path = operations.rename(self.path, name)
        self.item = model._parse_item(self.path)
        self.steps_editor.setSavePoint()
        self.logic_editor.setSavePoint()
        self.saved = True
        return True

    def apply(self):
        return self.save()

    def ok(self):
        if self.save():
            self.accept()

    def reject(self, ask=None):
        """Cancel: offer to save the changes."""
        if self.modified():
            from qtedit import dialogs
            from qtedit.prefs import get_global_prefs
            ask = ask or (lambda: dialogs.yes_no_cancel(get_global_prefs(), "Do you wish to save your changes",
                                                        "No", title="Tutorial was modified", parent=self))
            answer = ask()
            if answer == "Cancel":
                return
            if answer == "Yes":
                self.ok()
                return
        super().reject()

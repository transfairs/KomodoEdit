"""Word Count: an example qtedit add-on (see docs/addons.md).

It uses most of the interface: a command with a default key, a menu
item, a pane widget that follows the current tab, an event handler, a
pref and an Options dialog. Everything it registers goes away when it is
disabled or uninstalled.
"""
import re

from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QLabel, QVBoxLayout

PREF_ON_SAVE = "wordcount_reportOnSave"
WORD_RE = re.compile(r"\w+")


def count(text):
    return len(WORD_RE.findall(text))


def describe(editor):
    if editor is None:
        return "No file open"
    words = count(editor.current_text())
    return f"{editor.tab_title}: {words} word{'s' if words != 1 else ''}"


def activate(addon):
    def show():
        addon.notify(describe(addon.editor()))

    command = addon.register_command("wordcount_show", show, label="Word Count: Count Words",
                                     enabled=lambda: addon.editor() is not None,
                                     default_bind="Ctrl+Alt+Shift+W")
    addon.register_menu("Count Words", command, menu="menu_tools")

    labels = {}  # window -> its widget's label

    def make_widget(window):
        label = QLabel(describe(window._editor()))
        label.setWordWrap(True)
        labels[window] = label
        label.destroyed.connect(lambda *_: labels.pop(window, None))
        return label

    addon.register_widget("wordcount-widget", "Word Count", make_widget, pane="right", icon="code")

    def update(window, editor, *_rest):
        label = labels.get(window)
        if label is not None:
            label.setText(describe(window._editor()))

    addon.on("current_view_changed", update)
    addon.on("file_saved", update)

    def saved(window, editor, path):
        if addon.prefs.get(PREF_ON_SAVE, False):
            window.status_bar.showMessage(describe(editor), 5000)

    addon.on("file_saved", saved)


def options(addon, parent):
    dialog = QDialog(parent)
    dialog.setWindowTitle("Word Count Options")
    layout = QVBoxLayout(dialog)
    on_save = QCheckBox("Report the word count when a file is saved")
    on_save.setChecked(bool(addon.prefs.get(PREF_ON_SAVE, False)))
    layout.addWidget(on_save)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        addon.prefs.set(PREF_ON_SAVE, on_save.isChecked())

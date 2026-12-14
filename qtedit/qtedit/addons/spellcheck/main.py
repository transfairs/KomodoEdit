"""Komodo Spellchecker, src/modules/spellcheck for qtedit.

Tools > Check Spelling... and the editor context menu's Check Spelling...
(both from the module's overlay, in qtedit's menu snapshot) run
cmd_checkSpelling, which opens the Check Spelling dialog on the current
document, or on the selection. Only the text parts are checked: plain
text, comments and strings. The dictionary language is kept in the
document's and the global spellcheckLangID pref, as in Komodo.
"""
import os

from PySide6.QtWidgets import QMessageBox

from . import checker

_addon = None


def activate(addon):
    global _addon
    _addon = addon
    addon.register_command("cmd_checkSpelling", check_spelling,
                           label="Spell Check: Check Spelling...",
                           enabled=lambda: _code_editor() is not None)


def deactivate(addon):
    global _addon
    _addon = None


def _code_editor():
    from qtedit.editor import CodeEditor
    ed = _addon.editor() if _addon is not None else None
    return ed if isinstance(ed, CodeEditor) else None


def personal_dictionary():
    return checker.PersonalDictionary(os.path.join(_addon.data_dir(), checker.PERSONAL_DICTIONARY))


def check_spelling():
    """do_cmd_checkSpelling."""
    window = _addon.window()
    ed = _code_editor()
    if ed is None:
        QMessageBox.information(window, "Check Spelling", "No current document to spellcheck.")
        return
    dicts = checker.dictionaries()
    if not dicts:
        QMessageBox.information(
            window, "Check Spelling",
            "No spell-checking dictionaries were found. qtedit uses Enchant "
            "(the pyenchant package and libenchant) with the system's "
            "Hunspell dictionaries, such as hunspell-en-us.")
        return
    dialog = make_dialog(ed, dicts, window)
    dialog.exec()
    dialog.deleteLater()


def make_dialog(ed, dicts, parent=None):
    from .dialogs import SpellCheckDialog
    language = checker.default_language(dicts, ed.prefs.get(checker.LANG_PREF))
    session = checker.Session(ed, personal_dictionary(), language)
    return SpellCheckDialog(session, dicts, on_language=lambda tag: remember_language(ed, tag),
                            parent=parent)


def remember_language(ed, tag):
    """setLastSpellCheckLanguage on the document's and the global prefs."""
    ed.prefs.set(checker.LANG_PREF, tag)
    _addon.prefs.set(checker.LANG_PREF, tag)

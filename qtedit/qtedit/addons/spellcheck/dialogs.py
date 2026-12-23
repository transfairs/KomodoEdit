"""koSpellCheck.xul (Check Spelling) and koDictionary.xul (Personal
Dictionary), with the behaviour of koSpellCheck.js and EdDictionary.js."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QPushButton, QVBoxLayout)

from qtedit.menus import _with_accesskey

NO_SUGGESTIONS = "(no suggested words)"
CORRECT_SPELLING = "(correct spelling)"


def _truncate(word, length=30):
    """TruncateStringAtWordEnd for one word: cut with an ellipsis."""
    return word if len(word) <= length else word[:length] + "…"


def _label(text, accesskey, buddy=None):
    label = QLabel(_with_accesskey(text, accesskey))
    if buddy is not None:
        label.setBuddy(buddy)
    return label


def _button(text, accesskey, slot):
    button = QPushButton(_with_accesskey(text, accesskey))
    button.setAutoDefault(False)
    button.clicked.connect(lambda _checked=False: slot())
    return button


class SpellCheckDialog(QDialog):
    def __init__(self, session, dictionaries, on_language=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Check Spelling")
        self.setObjectName("komodo.spellchecker")
        self.session = session
        self._on_language = on_language
        self._first_time = True
        self._allow_select = True
        self._previous_replace = ""

        self.word_label = QLabel()
        bold = QFont(self.word_label.font())
        bold.setBold(True)
        self.word_label.setFont(bold)
        self.replace_input = QLineEdit()
        self.replace_input.textEdited.connect(self._replace_word_changed)
        self.suggestions = QListWidget()
        self.suggestions.setMaximumHeight(115)
        self.suggestions.currentItemChanged.connect(lambda *_: self._select_suggested_word())
        self.suggestions.itemDoubleClicked.connect(self._suggestion_double_clicked)
        self.languages = QComboBox()
        self.languages.addItems(dictionaries)
        if session.language in dictionaries:
            self.languages.setCurrentIndex(dictionaries.index(session.language))
        self.languages.activated.connect(lambda _i: self._select_language())

        self.recheck_button = _button("Recheck Page", "P", self.recheck)
        self.check_word_button = _button("Check Word", "k", self.check_word)
        self.replace_button = _button("Replace", "R", self.replace)
        self.ignore_button = _button("Ignore", "I", self.ignore)
        self.replace_all_button = _button("Replace All", "A", self.replace_all)
        self.ignore_all_button = _button("Ignore All", "n", self.ignore_all)
        self.add_button = _button("Add Word", "d", self.add_to_dictionary)
        self.edit_button = _button("Edit...", "e", self.edit_dictionary)
        self.close_button = _button("Close", "c", self.accept)

        self.misspelled_label = QLabel("Misspelled word:")
        self.replace_label = _label("Replace with:", "w", self.replace_input)
        self.suggestions_label = _label("Suggestions:", "u", self.suggestions)
        top = QGridLayout()
        top.addWidget(self.misspelled_label, 0, 0)
        top.addWidget(self.word_label, 0, 1)
        top.addWidget(self.recheck_button, 0, 2)
        top.addWidget(self.replace_label, 1, 0)
        top.addWidget(self.replace_input, 1, 1)
        top.addWidget(self.check_word_button, 1, 2)
        top.setColumnStretch(1, 1)

        buttons = QGridLayout()
        buttons.addWidget(self.replace_button, 0, 0)
        buttons.addWidget(self.ignore_button, 0, 1)
        buttons.addWidget(self.replace_all_button, 1, 0)
        buttons.addWidget(self.ignore_all_button, 1, 1)
        side = QVBoxLayout()
        side.addLayout(buttons)
        side.addStretch(1)
        side.addWidget(QLabel("Personal Dictionary:"))
        personal = QHBoxLayout()
        personal.addWidget(self.add_button)
        personal.addWidget(self.edit_button)
        personal.addStretch(1)
        side.addLayout(personal)
        middle = QHBoxLayout()
        middle.addWidget(self.suggestions, 1)
        middle.addLayout(side)

        bottom = QHBoxLayout()
        bottom.addWidget(self.languages, 1)
        bottom.addStretch(1)
        bottom.addWidget(self.close_button)

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.suggestions_label)
        layout.addLayout(middle)
        layout.addWidget(_label("Language:", "L", self.languages))
        layout.addLayout(bottom)

        self.word_label.setText("Checking...")
        self._update()
        QTimer.singleShot(0, self, self.find_next)

    # Steps ---------------------------------------------------------------

    def find_next(self):
        self.session.find_next()
        self._update()

    def ignore(self):
        self.session.skip()
        self._update()

    def ignore_all(self):
        self.session.ignore_all()
        self._update()

    def add_to_dictionary(self):
        self.session.add_to_dictionary()
        self.session.personal.save()
        self._update()

    def replace(self, word=None):
        word = self.replace_input.text() if word is None else word
        if not word:
            return
        self.session.replace(word)
        self._update()

    def replace_all(self):
        self.session.replace_all(self.replace_input.text())
        self._update()

    def recheck(self):
        self.session.recheck()
        self._update()

    def check_word(self):
        """CheckWord: is the Replace with word right? Else its
        suggestions."""
        word = self.replace_input.text()
        if not word:
            return
        if self.session.check(word):
            self.suggestions.clear()
            item = QListWidgetItem(CORRECT_SPELLING)
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.suggestions.addItem(item)
            self._allow_select = False
        else:
            self._fill_suggestions(word)
            self._set_replace_enable()

    def edit_dictionary(self):
        if self.session.misspelled is None:
            return
        dialog = PersonalDictionaryDialog(self.session.personal, self.session.misspelled, self)
        dialog.exec()
        dialog.deleteLater()

    def _select_language(self):
        tag = self.languages.currentText()
        if not tag or tag == self.session.language:
            return
        self.session.change_language(tag)
        if self._on_language is not None:
            self._on_language(tag)
        self._update()

    # Widgets ---------------------------------------------------------------

    def _update(self):
        """SetWidgetsForMisspelledWord and DoEnabling."""
        word = self.session.misspelled
        have_word = word is not None
        for widget in (self.misspelled_label, self.replace_label, self.replace_input,
                       self.check_word_button, self.suggestions_label, self.suggestions,
                       self.ignore_button, self.ignore_all_button):
            widget.setEnabled(have_word)
        has_dictionary = self.session.dictionary is not None
        self.add_button.setEnabled(have_word and has_dictionary)
        self.edit_button.setEnabled(have_word and has_dictionary)
        self.languages.setEnabled(has_dictionary)
        if have_word:
            self.word_label.setText(_truncate(word))
            self.replace_input.setText(word)
            self._previous_replace = word
            self._fill_suggestions(word)
            self._set_replace_enable()
            self._first_time = False
            self.replace_input.setFocus()
            self.replace_input.selectAll()
        else:
            self.word_label.setText("No misspelled words" if self._first_time
                                    else "Completed spell checking.")
            self.suggestions.clear()
            self.replace_input.clear()
            self.replace_button.setEnabled(False)
            self.replace_all_button.setEnabled(False)
            self._set_default(self.close_button)
            self.close_button.setFocus()

    def _fill_suggestions(self, word):
        self._allow_select = False
        self.suggestions.clear()
        found = self.session.suggest(word)
        if not found:
            item = QListWidgetItem(NO_SUGGESTIONS)
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.suggestions.addItem(item)
            return
        self.suggestions.addItems(found)
        self._allow_select = True
        self.suggestions.setCurrentRow(0)

    def _select_suggested_word(self):
        if not self._allow_select:
            return
        item = self.suggestions.currentItem()
        if item is not None:
            self.replace_input.setText(item.text())
            self._previous_replace = item.text()
        else:
            self.replace_input.setText(self._previous_replace)
        self._set_replace_enable()

    def _suggestion_double_clicked(self, item):
        if self._allow_select:
            self.replace(item.text())

    def _replace_word_changed(self, text):
        """ChangeReplaceWord: select the suggestion the word matches."""
        allow, self._allow_select = self._allow_select, False
        matches = self.suggestions.findItems(text.strip(), Qt.MatchFlag.MatchExactly) if text.strip() else []
        self.suggestions.setCurrentItem(matches[0] if matches else None)
        if not matches:
            self.suggestions.clearSelection()
        self._allow_select = allow
        self._previous_replace = text
        self._set_replace_enable()

    def _set_replace_enable(self):
        word = self.replace_input.text()
        enable = bool(word) and word != self.session.misspelled
        self.replace_button.setEnabled(enable)
        self.replace_all_button.setEnabled(enable)
        self._set_default(self.replace_button if enable else self.ignore_button)

    def _set_default(self, button):
        for other in (self.replace_button, self.ignore_button, self.close_button):
            other.setDefault(other is button)

    def done(self, result):
        """onClose: the personal dictionary is saved."""
        try:
            self.session.personal.save()
        except OSError:
            pass
        super().done(result)


class PersonalDictionaryDialog(QDialog):
    """koDictionary.xul: add, replace and remove the user's words."""

    def __init__(self, personal, word="", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Personal Dictionary")
        self.personal = personal
        self.word_input = QLineEdit(word)
        self.word_list = QListWidget()
        add = _button("Add Word", "A", self.add_word)
        replace = _button("Replace", "R", self.replace_word)
        remove = _button("Remove", "e", self.remove_word)
        close = _button("Close", "c", self.accept)
        add.setDefault(True)

        layout = QGridLayout(self)
        layout.addWidget(_label("New Word:", "N", self.word_input), 0, 0, 1, 2)
        layout.addWidget(self.word_input, 1, 0)
        layout.addWidget(add, 1, 1)
        layout.addWidget(_label("Words in dictionary:", "W", self.word_list), 2, 0, 1, 2)
        layout.addWidget(self.word_list, 3, 0, 3, 1)
        layout.addWidget(replace, 3, 1)
        layout.addWidget(remove, 4, 1)
        layout.setRowStretch(5, 1)
        layout.addWidget(close, 6, 1)
        self._fill()

    def _fill(self, select=None):
        self.word_list.clear()
        words = sorted(self.personal.words, key=str.lower)
        self.word_list.addItems(words)
        if select in words:
            self.word_list.setCurrentRow(words.index(select))
        elif words:
            self.word_list.setCurrentRow(0)

    def _word_to_add(self):
        return self.word_input.text().strip()

    def add_word(self):
        word = self._word_to_add()
        if not word:
            return
        self.personal.add(word)
        self.personal.save()
        self._fill(word)
        self.word_input.clear()

    def replace_word(self):
        word = self._word_to_add()
        item = self.word_list.currentItem()
        if not word or item is None:
            return
        self.personal.remove(item.text())
        self.personal.add(word)
        self.personal.save()
        self._fill(word)

    def remove_word(self):
        row = self.word_list.currentRow()
        if row < 0:
            return
        self.personal.remove(self.word_list.item(row).text())
        self.personal.save()
        self._fill()
        if self.word_list.count():
            self.word_list.setCurrentRow(min(row, self.word_list.count() - 1))

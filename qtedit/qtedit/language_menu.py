"""Komodo's language menus.

koLanguageRegistryService.getLanguageHierarchy: the primary languages
(those whose class sets primary = 1, or with the pref
languages/<name>/primary set) first, then an "Other" submenu with the
rest, both sorted case-insensitively; internal languages (Rx) are left
out. Shared by:

- View > View As Language and the statusbar language menu
  (uilayout.buildViewAsLanguageMenu): radio items with accesskeys (the
  languageicon class asks for icons, but Komodo's skin shows the radio
  glyph instead), then a separator and "Reset to best guess"
- the langlist widget of the preferences (widgets.xml#lang-list): a
  menulist with the same hierarchy, no icons or accesskeys
"""
import json

from PySide6.QtCore import Signal
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QMenu

from qtedit.indentation import LANGUAGES_PATH
from qtedit.menus import _with_accesskey
from qtedit.skin.menulist import Menulist

OTHER = "Other"
RESET_TO_BEST_GUESS = "Reset to best guess"

_menu_data = None
_linters = None


def _languages():
    global _menu_data
    if _menu_data is None:
        try:
            with open(LANGUAGES_PATH, encoding="utf-8") as f:
                _menu_data = json.load(f).get("menu", {})
        except (OSError, ValueError):
            _menu_data = {}
    return _menu_data


def linter_languages():
    """The languages Komodo has a linter for (koLintService)."""
    global _linters
    if _linters is None:
        try:
            with open(LANGUAGES_PATH, encoding="utf-8") as f:
                _linters = frozenset(json.load(f).get("linters", []))
        except (OSError, ValueError):
            _linters = frozenset()
    return _linters


def language_hierarchy(prefs=None):
    """(primary names, other names), each sorted case-insensitively."""
    primaries, others = [], []
    for name, info in _languages().items():
        if info.get("internal"):
            continue
        primary = bool(info.get("primary"))
        if prefs is not None:
            primary = bool(prefs.get(f"languages/{name}/primary", primary))
        (primaries if primary else others).append(name)
    key = str.lower
    return sorted(primaries, key=key), sorted(others, key=key)


def accesskey(language):
    return _languages().get(language, {}).get("accesskey", "")


def fill_view_as_menu(menu, current, on_select, on_reset=None, prefs=None):
    """uilayout.buildViewAsLanguageMenu + _setCheckedLanguage."""
    group = QActionGroup(menu)
    group.setExclusive(True)

    def add(parent, name):
        action = QAction(_with_accesskey(name, accesskey(name)), parent)
        action.setCheckable(True)
        action.setChecked(name == current)
        action.setActionGroup(group)
        action.triggered.connect(lambda _checked=False, n=name: on_select(n))
        parent.addAction(action)

    primaries, others = language_hierarchy(prefs)
    for name in primaries:
        add(menu, name)
    other = menu.addMenu(OTHER)
    for name in others:
        add(other, name)
    menu.addSeparator()
    reset = menu.addAction(RESET_TO_BEST_GUESS)
    reset.setEnabled(on_reset is not None)
    if on_reset is not None:
        reset.triggered.connect(lambda _checked=False: on_reset())
    return menu


class LanguageList(Menulist):
    valueChanged = Signal(str)  # the user picked another item


    """widgets.xml#lang-list: a menulist whose popup is the language
    hierarchy ("Other" as a submenu), optionally led by the `default`
    items (with their `default-value`s, "disabled" for a disabled one)
    and with `prefix` before every label. value() is the selection
    (the binding's `selection`), "" until something is selected."""

    valueChanged = Signal(str)  # the user picked another item

    def __init__(self, defaults=(), default_values=(), prefix="", prefs=None, parent=None):
        super().__init__(parent)
        self._prefix = prefix
        self._defaults = []
        for index, label in enumerate(defaults):
            value = default_values[index] if index < len(default_values) else label
            enabled = value != "disabled"
            self._defaults.append((label, label if not enabled else value, enabled))
        self._primaries, self._others = language_hierarchy(prefs)
        self._value = ""
        # The combo only ever shows the selected label; the popup is ours.
        self.addItem("")

    def value(self):
        return self._value

    def popup_labels(self):
        return ([(self._prefix + label, False) for label, _value, _enabled in self._defaults]
                + [(name, False) for name in self._primaries] + [(OTHER, True)])

    def setValue(self, value):
        """The binding's selection setter: label and value of the item
        with that value; an unknown value leaves it as it was."""
        label = None
        for item_label, item_value, _enabled in self._defaults:
            if item_value == value:
                label = item_label
                break
        if label is None and (value in self._primaries or value in self._others):
            label = value
        if label is None:
            return False
        self._value = value
        self.setItemText(0, self._prefix + label)
        return True

    def _choose(self, value):
        old = self._value
        self.setValue(value)
        if value != old:
            self.valueChanged.emit(value)

    def build_menu(self):
        menu = QMenu(self)
        for label, value, enabled in self._defaults:
            action = menu.addAction(self._prefix + label.replace("&", "&&"))
            action.setEnabled(enabled)
            action.triggered.connect(lambda _c=False, v=value: self._choose(v))
        for name in self._primaries:
            action = menu.addAction(name.replace("&", "&&"))
            action.triggered.connect(lambda _c=False, v=name: self._choose(v))
        other = menu.addMenu(OTHER)
        for name in self._others:
            action = other.addAction(name.replace("&", "&&"))
            action.triggered.connect(lambda _c=False, v=name: self._choose(v))
        return menu

    def showPopup(self):
        menu = self.build_menu()
        menu.setMinimumWidth(self.width())
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(self.mapToGlobal(self.rect().bottomLeft()))

    def hidePopup(self):
        pass

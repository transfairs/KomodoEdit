"""Komodo's main menubar, built from skin/komodo12/menus.json.

The snapshot is komodo.xul's #menubar_main with all overlays merged and
entities resolved (tools/extract_komodo_menus.py), so labels, order,
separators, accesskeys and Legacy-scheme shortcuts are Komodo's own.
Menu items are wired by Komodo command id (cmd_save, cmd_find, ...) to a
registry of qtedit callbacks. Items whose command qtedit doesn't implement
yet stay visible but disabled, showing their shortcut as text only so an
unimplemented chord can't swallow keys meant for the editor.
"""
import json
import os
import re
import sys
from dataclasses import dataclass
from typing import Callable, Optional

from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QMenu

MENUS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skin", "komodo12", "menus.json")

# .kkf key names that differ from QKeySequence's.
_KEY_NAMES = {
    "Page_Down": "PgDown",
    "Page_Up": "PgUp",
    "Escape": "Esc",
    "Return": "Return",
}


# Komodo's Mac schemes call Command "Meta" and Control "Ctrl"; Qt on
# macOS calls Command "Ctrl" (ControlModifier) and Control "Meta".
MAC_KEYS = sys.platform == "darwin"
_MAC_SWAP = {"Meta": "Ctrl", "Ctrl": "Meta"}


def kkf_to_sequence(binding):
    """'Ctrl+K Ctrl+J' (a .kkf chord) -> QKeySequence('Ctrl+K, Ctrl+J')."""
    chords = []
    for chord in binding.split():
        parts = chord.split("+")
        # "Ctrl++" splits into [..., "", ""]: the key itself is "+".
        if chord.endswith("++"):
            parts = parts[:-2] + ["+"]
        if MAC_KEYS:
            parts[:-1] = [_MAC_SWAP.get(p, p) for p in parts[:-1]]
        parts[-1] = _KEY_NAMES.get(parts[-1], parts[-1])
        chords.append("+".join(parts))
    return QKeySequence(", ".join(chords))


# Commands whose keys the editor handles itself (only labelled in menus).
EDITOR_KEY_COMMANDS = {"cmd_cancel"}


@dataclass
class Command:
    run: Callable[[], None]
    checked: Optional[Callable[[], bool]] = None
    enabled: Optional[Callable[[], bool]] = None


def load_menus(path=MENUS_PATH):
    with open(path, encoding="utf-8") as f:
        return json.load(f)["menus"]


def load_context_menu(popup_id, path=MENUS_PATH):
    """A context menu's items, or a menubar popup's (the toolbar's
    context menu is a copy of View > Toolbars)."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if popup_id in data["context_menus"]:
        return data["context_menus"][popup_id]
    pending = list(data["menus"])
    while pending:
        node = pending.pop()
        if node.get("popup_id") == popup_id:
            return node["children"]
        pending.extend(node.get("children") or [])
    raise KeyError(popup_id)


def load_bindings(path=MENUS_PATH):
    with open(path, encoding="utf-8") as f:
        return json.load(f)["bindings"]


# Items with neither a command nor an id, named after their oncommand.
_ONCOMMAND_IDS = [
    (re.compile(r"ko\.main\.restartWithFlag\('(\w+)'\)"), "restartWithFlag:{0}"),
]


def command_id_of(node):
    """The command a menu item runs: its command, else its id (items with
    only an oncommand handler, places_trackCurrentTab), else a name made
    from the oncommand (Help > Troubleshooting's restarts)."""
    command_id = node.get("command") or node.get("id")
    if command_id:
        return command_id
    for pattern, name in _ONCOMMAND_IDS:
        m = pattern.search(node.get("oncommand") or "")
        if m:
            return name.format(*m.groups())
    return None


def _with_accesskey(label, accesskey):
    """XUL puts the accesskey in its own attribute; Qt wants an '&'."""
    label = label.replace("&", "&&")
    if accesskey:
        # nsTextBoxFrame::UpdateAccessIndex: same case first, then any.
        index = label.find(accesskey)
        if index < 0:
            index = label.lower().find(accesskey.lower())
        if index >= 0:
            return label[:index] + "&" + label[index:]
    return label


class MenuBuilder:
    def __init__(self, parent, commands, dynamic_menus=None, keys=None):
        """commands: {command id: Command}; dynamic_menus: {menu id:
        callable(QMenu)} for popups Komodo fills at runtime (recent
        files, View as Language, Tabs & Sidebars, ...); keys(command id)
        -> the command's key labels in the keybinding scheme (without it,
        the snapshot's Legacy shortcut)."""
        self._parent = parent
        self._commands = commands
        self._dynamic = dynamic_menus or {}
        self._keys = keys
        self.actions = {}  # command id -> QAction
        self._items = []  # (QAction, label, command id, snapshot shortcut)
        self._package_items = set()  # add-on items, shown while their command exists
        # Menubar items also carry their shortcut on the window; context
        # menus only show it.
        self._window_shortcuts = True

    def build(self, menubar, nodes=None, extra_menus=()):
        """extra_menus: [(insert_after_label, QMenu or menu node)] for
        menus Komodo Edit doesn't have (Komodo IDE's Debug menu)."""
        for node in nodes if nodes is not None else load_menus():
            if node.get("hidden"):
                continue
            menu = self._build_menu(node, menubar)
            menubar.addMenu(menu)
            for after, extra in extra_menus:
                if after == node["label"]:
                    menubar.addMenu(self._build_menu(extra, menubar) if isinstance(extra, dict) else extra)
        return menubar

    def _build_menu(self, node, parent):
        menu = QMenu(_with_accesskey(node["label"], node.get("accesskey")), parent)
        menu.setObjectName(node.get("id") or "")
        filler = self._dynamic.get(node.get("id"))
        if filler is not None:
            menu.aboutToShow.connect(lambda m=menu, f=filler: (m.clear(), f(m)))
            return menu
        if not node["children"]:
            menu.setEnabled(False)
            return menu
        self._fill(menu, node["children"])
        return menu

    def context_menu(self, popup_id, parent, insert=()):
        """A context menu (tabContextMenu) from the snapshot, with the
        enabled and checked states of the moment. insert: [(id, node)]
        puts node after the item with that id (Komodo IDE's items)."""
        menu = QMenu(parent)
        menu.setObjectName(popup_id)
        builder = MenuBuilder(parent, self._commands, self._dynamic, self._keys)
        builder._window_shortcuts = False
        nodes = []
        for node in load_context_menu(popup_id):
            nodes.append(node)
            nodes.extend(extra for anchor, extra in insert if anchor == node.get("id"))
        builder._fill(menu, nodes)
        builder._refresh_all(menu)
        return menu

    def _refresh_all(self, menu):
        self._refresh(menu)
        for action in menu.actions():
            if action.menu() is not None:
                self._refresh_all(action.menu())

    def _fill(self, menu, children):
        for child in children:
            if child.get("hidden"):
                continue
            if child["type"] == "separator":
                menu.addSeparator()
            elif child["type"] == "menu":
                menu.addMenu(self._build_menu(child, menu))
            else:
                menu.addAction(self._build_action(child, menu))
        menu.aboutToShow.connect(lambda m=menu: self._refresh(m))
        if self._window_shortcuts:
            menu.aboutToHide.connect(lambda m=menu: self._reenable(m))
        _drop_redundant_separators(menu)

    def _build_action(self, node, menu):
        label = _with_accesskey(node["label"], node.get("accesskey"))
        command_id = command_id_of(node)
        command = self._commands.get(command_id)
        action = QAction(menu)
        action.setData(command_id)
        self._items.append((action, label, command_id, node.get("shortcut")))
        self._apply_keys(action, label, command_id, node.get("shortcut"))
        if node.get("package"):
            # An add-on's item (the spellchecker's Check Spelling): Komodo
            # has it only while the add-on is loaded, qtedit while the
            # add-on's command is registered, which can happen later.
            self._package_items.add(action)
            action.setVisible(command is not None)
            action.triggered.connect(lambda _checked=False, c=command_id: self._run_late(c))
            if command is not None and command.checked is not None:
                action.setCheckable(True)
            return action
        if command is None:
            # Komodo still shows an unimplemented item's checkbox.
            action.setCheckable(bool(node.get("checkable")))
            action.setEnabled(False)
            return action
        if node.get("checkable") or command.checked is not None:
            action.setCheckable(True)
        action.triggered.connect(lambda _checked=False, c=command: c.run())
        # Shortcuts must work with the menu closed, so the action lives on
        # the window too.
        if self._window_shortcuts:
            self._parent.addAction(action)
            self.actions[command_id] = action
        return action

    def _labels(self, command_id, snapshot):
        if self._keys is None:
            return [", ".join(snapshot.split())] if snapshot else []
        return self._keys(command_id) if command_id else []

    def _apply_keys(self, action, label, command_id, snapshot):
        """The accelerator text is the scheme's first binding of the
        command (the last of command2key, which prepends), the .kkf key
        names with chords joined like keysequence2keylabel ("Ctrl+K, R");
        implemented menubar commands get all of them as shortcuts."""
        labels = self._labels(command_id, snapshot)
        action.setText(f"{label}\t{labels[-1]}" if labels else label)
        if self._window_shortcuts and command_id in self._commands and command_id not in EDITOR_KEY_COMMANDS:
            action.setShortcuts([kkf_to_sequence(" ".join(lb.replace(", ", " ").split())) for lb in labels])

    def apply_keybindings(self):
        """After the keybinding scheme changed."""
        for action, label, command_id, snapshot in self._items:
            self._apply_keys(action, label, command_id, snapshot)

    def _run_late(self, command_id):
        command = self._commands.get(command_id)
        if command is not None:
            command.run()

    def _refresh(self, menu):
        for action in menu.actions():
            command = self._commands.get(action.data())
            if action in self._package_items:
                action.setVisible(command is not None)
                if command is not None and command.checked is not None:
                    action.setCheckable(True)
            if command is None:
                continue
            if command.enabled is not None:
                action.setEnabled(command.enabled())
            if command.checked is not None:
                action.setChecked(command.checked())

    def _reenable(self, menu):
        """Enabled state is for the open menu only. As in Komodo, where
        keybindings skip the is-enabled test and each command checks for
        itself, a shortcut must keep working after its item was shown
        greyed out (Ctrl+/ after opening Code in a comment-less buffer)."""
        for action in menu.actions():
            command = self._commands.get(action.data())
            if command is not None and command.enabled is not None:
                action.setEnabled(True)


def _drop_redundant_separators(menu):
    """Hidden items can leave leading/trailing/doubled separators behind."""
    previous_separator = True
    actions = menu.actions()
    for action in actions:
        if action.isSeparator():
            if previous_separator:
                menu.removeAction(action)
            previous_separator = True
        else:
            previous_separator = False
    actions = menu.actions()
    if actions and actions[-1].isSeparator():
        menu.removeAction(actions[-1])


class _HoverTracker:
    """A menu's onmouseover/onmouseout handlers: QMenu tells which item
    the mouse (or the keyboard) moved to, so the previous one is left
    then, and when the menu closes."""

    def __init__(self, menu):
        self.handlers = {}  # QAction -> (enter, leave)
        self.current = None
        menu.hovered.connect(self._hovered)
        menu.aboutToHide.connect(self._leave)

    def _hovered(self, action):
        if action is self.current:
            return
        self._leave()
        self.current = action
        enter = self.handlers.get(action, (None, None))[0]
        if enter is not None:
            enter()

    def _leave(self):
        action, self.current = self.current, None
        leave = self.handlers.get(action, (None, None))[1] if action is not None else None
        if leave is not None:
            leave()


def track_hover(menu, action, enter=None, leave=None):
    """Call enter() when the item gets hovered and leave() when another
    item does or the menu closes."""
    tracker = getattr(menu, "_ko_hover_tracker", None)
    if tracker is None:
        tracker = _HoverTracker(menu)
        menu._ko_hover_tracker = tracker
    tracker.handlers[action] = (enter, leave)
    return tracker


def reset_hover(menu):
    """Before a menu is filled again: forget its old items' handlers."""
    tracker = getattr(menu, "_ko_hover_tracker", None)
    if tracker is not None:
        tracker.handlers.clear()
        tracker.current = None


def add_window_shortcut(parent, binding, run):
    """A command with a keybinding but no menu item (cmd_viewBottomPane)."""
    action = QAction(parent)
    action.setShortcut(kkf_to_sequence(binding))
    action.triggered.connect(lambda _checked=False: run())
    parent.addAction(action)
    return action

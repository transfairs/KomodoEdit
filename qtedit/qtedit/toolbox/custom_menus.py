"""Custom menus and toolbars (peMenu.js): a toolbox container of type
"menu" becomes a menubar menu, one of type "toolbar" a toolbar in the
second toolbar row. Their tools run like the toolbox's, their folders
become submenus (or a menu button on a toolbar)."""

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QToolBar, QToolButton

from qtedit.toolbox.operations import MENU, TOOLBAR

BASE_ORDINAL = 100  # peMenu's base_ordinal
DEFAULT_PRIORITY = 100  # koToolbox2: a menu's or toolbar's priority without one
HIDDEN_PREF = "hidden_toolbars"  # comma-separated ids of the toolbars the user hid


def custom_id(folder):
    """customIdFromPart: "ko_custom_<type>_<id>"; the folder's path is
    its id here."""
    return f"ko_custom_{folder.type}_{folder.path}"


def priority(folder):
    try:
        return int(folder.data.get("priority", DEFAULT_PRIORITY))
    except (TypeError, ValueError):
        return DEFAULT_PRIORITY


def containers(trees, kind):
    """getCustomMenus / getCustomToolbars: every `kind` container of the
    toolbox `trees`, by priority (the XUL ordinal), else toolbox order."""
    found = []

    def walk(folder):
        for sub in folder.folders:
            if sub.type == kind:
                found.append(sub)
            elif sub.type not in (MENU, TOOLBAR):
                walk(sub)
    for tree in trees:
        walk(tree)
    return sorted(found, key=priority)


def children(folder):
    """_sortItems: folders first, then by type, then by name (case
    ignored)."""
    entries = [(True, "folder", sub.name, sub) for sub in folder.folders]
    entries += [(False, item.type, item.name, item) for item in folder.items]
    entries.sort(key=lambda e: (not e[0], e[1] if not e[0] else "", e[2].lower()))
    return [(is_folder, entry) for is_folder, _kind, _name, entry in entries]


def _icon(kind):
    from qtedit.toolbox.tree_model import _icon as type_icon
    return type_icon(kind)


def fill_menu(menu, folder, invoke):
    """_fillMenupopupFromPart; a tool's keyboard shortcut shows as the
    item's accelerator text."""
    for is_folder, entry in children(folder):
        if is_folder:
            sub = menu.addMenu(_icon("folder"), entry.name)
            sub.setObjectName(custom_id(entry))
            fill_menu(sub, entry, invoke)
            continue
        label = entry.name
        shortcut = entry.data.get("keyboard_shortcut") if entry.data else ""
        if shortcut:
            label += "\t" + shortcut
        action = QAction(_icon(entry.type), label, menu)
        action.setObjectName(f"ko_custom_{entry.type}_{entry.path}")
        action.triggered.connect(lambda _checked=False, item=entry: invoke(item))
        menu.addAction(action)


def build_menu(folder, invoke, parent=None):
    """addMenuFromPart: the menu's label with its access key."""
    label = folder.name.replace("&", "&&")
    accesskey = folder.data.get("accesskey") or ""
    if accesskey:
        at = label.lower().find(accesskey.lower())
        label = label[:at] + "&" + label[at:] if at >= 0 else label
    menu = QMenu(label, parent)
    menu.setObjectName(custom_id(folder))
    fill_menu(menu, folder, invoke)
    return menu


def build_toolbar(folder, invoke, parent=None):
    """addToolbarFromPart: a button per tool, a menu button per folder,
    the name as the tooltip."""
    toolbar = QToolBar(folder.name, parent)
    toolbar.setObjectName(custom_id(folder))
    toolbar.setToolTip(folder.name)
    for is_folder, entry in children(folder):
        if is_folder:
            button = QToolButton(toolbar)
            button.setIcon(_icon("folder"))
            button.setText(entry.name)
            button.setToolTip(entry.name)
            button.setObjectName(custom_id(entry))
            button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            popup = QMenu(button)
            fill_menu(popup, entry, invoke)
            button.setMenu(popup)
            toolbar.addWidget(button)
            continue
        action = toolbar.addAction(_icon(entry.type), entry.name)
        action.setToolTip(entry.name)
        action.setObjectName(f"ko_custom_{entry.type}_{entry.path}")
        action.triggered.connect(lambda _checked=False, item=entry: invoke(item))
    return toolbar


def hidden_ids(prefs):
    return [i for i in str(prefs.get(HIDDEN_PREF, "") or "").split(",") if i]


def set_hidden(prefs, toolbar_id, hidden):
    """toggleToolbarHiddenStateInPref."""
    ids = [i for i in hidden_ids(prefs) if i != toolbar_id]
    if hidden:
        ids.append(toolbar_id)
    prefs.set(HIDDEN_PREF, ",".join(ids))

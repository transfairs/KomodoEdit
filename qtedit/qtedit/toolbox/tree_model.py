"""QStandardItemModel view over toolbox/model.py's pure tree."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QApplication, QStyle

from qtedit.toolbox.model import scan_toolbox
from qtedit.toolbox.operations import SORT_NATURAL, name_matches, sort_entries

# Every row gets FOLDER_PATH_ROLE: the directory a "New Snippet/Command/
# Folder" action on that row should create into (a folder row's own path,
# or an item row's containing directory). Only item rows also get
# TOOLBOX_ITEM_ROLE (the parsed ToolboxItem); folder rows leave it unset.
FOLDER_PATH_ROLE = Qt.ItemDataRole.UserRole + 1
TOOLBOX_ITEM_ROLE = Qt.ItemDataRole.UserRole + 2


KIND_ROLE = Qt.ItemDataRole.UserRole + 3  # a container's kind, or the tool's type
PATH_ROLE = Qt.ItemDataRole.UserRole + 4  # the row's own folder or tool file
TOOLBOX_ROW_ROLE = Qt.ItemDataRole.UserRole + 5  # a project's toolbox (isToolboxRow)

_TYPE_ICONS = {"snippet": "snippet.svg", "command": "command.svg", "macro": "macro.svg",
               "template": "template.svg", "folder_template": "folder_template.svg", "URL": "url.svg",
               "menu": "menu.svg", "toolbar": "toolbar.svg"}


def _icon(kind):
    from qtedit import icons
    if kind == "tutorial":
        # Komodo IDE's toolbox/tutorial.svg (Komodo Edit has none).
        from qtedit.tutorials.data_files import tutorial_icon
        icon = tutorial_icon()
        if not icon.isNull():
            return icon
    name = _TYPE_ICONS.get(kind)
    if name:
        icon = icons.svg_icon(name)
        if not icon.isNull():
            return icon
    style = QApplication.instance().style()
    return style.standardIcon(QStyle.StandardPixmap.SP_DirIcon if kind == "folder"
                              else QStyle.StandardPixmap.SP_FileIcon)


def build_toolbox_model(root_path, project_toolbox_root=None, sort=SORT_NATURAL, pattern=""):
    """Scan `root_path` and return a populated QStandardItemModel. The
    root folder itself isn't shown as a row -- the tree view's own root
    already represents it.

    If `project_toolbox_root` is given (a project's .komodotools
    directory, or a list of (label, directory) for several open
    projects), its contents are shown as an additional top-level "Project
    Tools" folder ahead of the global items -- matching legacy Komodo's
    additive-section behavior (koIToolbox2HTreeView.addProject) rather than
    replacing the global toolbox.

    Rows are sorted like koToolbox2HTreeView (`sort`: natural, ascending
    or descending); with a filter `pattern` only the tools and folders
    whose name contains it are kept, with the folders leading to them
    (getHierarchyMatch).
    """
    model = QStandardItemModel()
    model.setHorizontalHeaderLabels(["Toolbox"])
    root_item = model.invisibleRootItem()

    if project_toolbox_root is not None:
        roots = ([("Project Tools", project_toolbox_root)] if isinstance(project_toolbox_root, str)
                 else project_toolbox_root)
        for label, path in roots:
            project_item = QStandardItem(_icon("folder"), label)
            project_item.setEditable(False)
            project_item.setData(path, FOLDER_PATH_ROLE)
            project_item.setData(path, PATH_ROLE)
            project_item.setData("folder", KIND_ROLE)
            project_item.setData(True, TOOLBOX_ROW_ROLE)
            if _populate(project_item, scan_toolbox(path), sort, pattern) or not pattern:
                root_item.appendRow(project_item)

    folder = scan_toolbox(root_path)
    _populate(root_item, folder, sort, pattern)
    return model


def _populate(parent_item, folder, sort=SORT_NATURAL, pattern=""):
    """The folder's rows under `parent_item`; whether any matched."""
    entries = [(sub.name, True, sub) for sub in folder.folders] + \
              [(item.name, False, item) for item in folder.items]
    matched = False
    for name, is_container, node in sort_entries(entries, sort):
        if is_container:
            row = QStandardItem(_icon(node.type), name)
            row.setEditable(False)
            row.setData(node.path, FOLDER_PATH_ROLE)
            row.setData(node.path, PATH_ROLE)
            row.setData(node.type, KIND_ROLE)
            inside = _populate(row, node, sort, pattern)
            if pattern and not inside and not name_matches(name, pattern):
                continue
            matched = True
            parent_item.appendRow(row)
            continue
        if pattern and not name_matches(name, pattern):
            continue
        matched = True
        item_row = QStandardItem(_icon(node.type), name)
        item_row.setEditable(False)
        item_row.setToolTip(node.type)
        item_row.setData(folder.path, FOLDER_PATH_ROLE)
        item_row.setData(node, TOOLBOX_ITEM_ROLE)
        item_row.setData(node.path, PATH_ROLE)
        item_row.setData(node.type, KIND_ROLE)
        parent_item.appendRow(item_row)
    return matched

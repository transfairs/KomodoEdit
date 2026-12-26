"""QStandardItemModel view over projects/model.py's pure tree."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QApplication, QStyle

from qtedit.projects.model import file_path

# Every row gets NODE_ROLE: the ProjectFile/ProjectFolder dataclass instance
# it represents (used for double-click-to-open and context-menu removal).
NODE_ROLE = Qt.ItemDataRole.UserRole + 1
IS_FILE_ROLE = Qt.ItemDataRole.UserRole + 2
# A Places projects-tree row for a whole project: its .komodoproject path.
PROJECT_PATH_ROLE = Qt.ItemDataRole.UserRole + 3

# A file row's disk path (or remote URI), for its scc color.
FILE_PATH_ROLE = Qt.ItemDataRole.UserRole + 4
# The scc status color of a file row (the places delegate draws the
# name in it), or None.
SCC_COLOR_ROLE = Qt.ItemDataRole.UserRole + 44


class ProjectsTreeModel(QStandardItemModel):
    """The projects tree's model: file rows answer SCC_COLOR_ROLE from
    status_color(path), read when painted, so a status change only needs
    a repaint (Komodo IDE's koFileStatusService colors)."""

    def __init__(self, parent=None, status_color=None):
        super().__init__(parent)
        self.status_color = status_color

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role == SCC_COLOR_ROLE:
            if self.status_color is None:
                return None
            path = super().data(index, FILE_PATH_ROLE)
            return self.status_color(path) if path else None
        return super().data(index, role)


def build_project_model(project, status_color=None):
    """The project's folders and files as rows; with status_color, a
    callable path -> QColor or None, a ProjectsTreeModel coloring them."""
    model = ProjectsTreeModel(status_color=status_color)
    model.setHorizontalHeaderLabels([project.name])
    _populate(model.invisibleRootItem(), project, project.folders, project.files)
    return model


def _populate(parent_item, project, folders, files):
    style = QApplication.instance().style()
    dir_icon = style.standardIcon(QStyle.StandardPixmap.SP_DirIcon)
    file_icon = style.standardIcon(QStyle.StandardPixmap.SP_FileIcon)

    for folder in folders:
        folder_item = QStandardItem(dir_icon, folder.name)
        folder_item.setEditable(False)
        folder_item.setData(folder, NODE_ROLE)
        folder_item.setData(False, IS_FILE_ROLE)
        parent_item.appendRow(folder_item)
        _populate(folder_item, project, folder.folders, folder.files)

    for file in files:
        file_item = QStandardItem(file_icon, file.name)
        file_item.setEditable(False)
        file_item.setToolTip(file.url)
        file_item.setData(file, NODE_ROLE)
        file_item.setData(True, IS_FILE_ROLE)
        file_item.setData(file_path(project, file), FILE_PATH_ROLE)
        parent_item.appendRow(file_item)

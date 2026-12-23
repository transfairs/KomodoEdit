"""Remote places (places.js doOpenRemoteDirectory / openDirURI with an
ftp, ftps, sftp or scp URI): the file tree over a remote directory.

RemoteFileModel answers the part of QFileSystemModel's interface the
Places panel uses (rootPath, setRootPath, index(path), filePath,
fileName, isDir) and lists a folder the first time it is expanded,
through the remote connection service (koRemoteConnectionService).
"""
import posixpath
from urllib.parse import quote, unquote

from PySide6.QtCore import QAbstractItemModel, QModelIndex, Qt

from qtedit import remotefiles

# placeTreeView: remote rows are listed like local ones; a folder that
# can't be listed shows no children.


def split_uri(uri):
    """(server part, path on the server) of a remote URI."""
    server = remotefiles.server_of(uri)
    if server is None:
        return None, None
    return server, unquote(uri[len(server):]) or "/"


def make_uri(server, path):
    return server + "/" + quote(path.lstrip("/"), safe="/~")


def parent_uri(uri):
    """The URI of the folder above, None at the server's root."""
    server, path = split_uri(uri)
    if server is None:
        return None
    parent = remotefiles.parent_path(path)
    return None if parent is None else make_uri(server, parent)


def parent_directories(uri):
    """init_popup_parent_directories for a remote place: (label, uri)
    from the place up to the server's root, which is labelled with the
    server."""
    server, path = split_uri(uri)
    result = []
    while path is not None:
        name = posixpath.basename(path.rstrip("/"))
        result.append((name or server, make_uri(server, path)))
        path = remotefiles.parent_path(path)
    return result


def resolve(service, uri):
    """The place's canonical URI (its path fixed by the server, "~"
    resolved), or raises RemoteError when it isn't a folder there."""
    connection, path, location = service.connection_for_uri(uri)
    info = connection.stat(path)
    if info is None:
        raise remotefiles.RemoteError(f"{uri} does not exist.")
    if not info.is_dir:
        raise remotefiles.RemoteError(f"{uri} is not a directory.")
    server = remotefiles.server_of(location.uri_for(path))
    return make_uri(server, path)


class _Node:
    __slots__ = ("uri", "name", "is_dir", "parent", "children", "error")

    def __init__(self, uri, name, is_dir, parent=None):
        self.uri = uri
        self.name = name
        self.is_dir = is_dir
        self.parent = parent
        self.children = None  # not listed yet
        self.error = None

    def row(self):
        return self.parent.children.index(self) if self.parent is not None else 0


class RemoteFileModel(QAbstractItemModel):
    """The place's folder as the one top-level row, its contents listed
    on demand."""

    def __init__(self, service, parent=None):
        super().__init__(parent)
        self._service = service
        self._top = None

    # --- QFileSystemModel's interface, as the panel uses it

    def rootPath(self):
        return self._top.uri if self._top is not None else ""

    def setRootPath(self, uri):
        self.beginResetModel()
        server, path = split_uri(uri)
        self._top = _Node(uri, posixpath.basename(path.rstrip("/")) or server, True)
        self.endResetModel()
        return self.index(0, 0)

    def index(self, *args):
        if len(args) == 1 and isinstance(args[0], str):
            node = self._find(args[0])
            return self._index_of(node) if node is not None else QModelIndex()
        row, column, parent = (list(args) + [QModelIndex()])[:3]
        if column != 0 or row < 0:
            return QModelIndex()
        if not parent.isValid():
            return self.createIndex(row, 0, self._top) if row == 0 and self._top else QModelIndex()
        node = parent.internalPointer()
        if node.children is None or row >= len(node.children):
            return QModelIndex()
        return self.createIndex(row, 0, node.children[row])

    def filePath(self, index):
        node = self._node(index)
        return node.uri if node is not None else ""

    def fileName(self, index):
        node = self._node(index)
        return node.name if node is not None else ""

    def isDir(self, index):
        node = self._node(index)
        return bool(node and node.is_dir)

    # --- QAbstractItemModel

    def parent(self, index=QModelIndex()):
        if not index.isValid():
            return QModelIndex()
        node = index.internalPointer()
        if node.parent is None:
            return QModelIndex()
        return self._index_of(node.parent)

    def rowCount(self, parent=QModelIndex()):
        if not parent.isValid():
            return 1 if self._top is not None else 0
        node = parent.internalPointer()
        return len(node.children) if node.children else 0

    def columnCount(self, parent=QModelIndex()):
        return 1

    def hasChildren(self, parent=QModelIndex()):
        if not parent.isValid():
            return self._top is not None
        node = parent.internalPointer()
        return node.is_dir and (node.children is None or bool(node.children))

    def canFetchMore(self, parent):
        node = self._node(parent)
        return bool(node and node.is_dir and node.children is None)

    def fetchMore(self, parent):
        node = self._node(parent)
        if node is None or not node.is_dir or node.children is not None:
            return
        entries = self._list(node, refresh=False)
        if entries:
            self.beginInsertRows(parent, 0, len(entries) - 1)
            node.children = entries
            self.endInsertRows()
        else:
            node.children = []

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        node = self._node(index)
        if node is None:
            return None
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            return node.name
        if role == Qt.ItemDataRole.ToolTipRole:
            return node.error or node.uri
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

    # --- refreshing

    def refresh(self, uri):
        """refreshViewByIndex: list the folder (or a file's folder) again,
        if it has been listed."""
        node = self._find(uri)
        if node is not None and not node.is_dir:
            node = node.parent
        if node is None or node.children is None:
            return
        parent = self._index_of(node)
        if node.children:
            self.beginRemoveRows(parent, 0, len(node.children) - 1)
            node.children = None
            self.endRemoveRows()
        else:
            node.children = None
        entries = self._list(node, refresh=True)
        if entries:
            self.beginInsertRows(parent, 0, len(entries) - 1)
            node.children = entries
            self.endInsertRows()
        else:
            node.children = []

    # --- helpers

    def _node(self, index):
        return index.internalPointer() if index is not None and index.isValid() else None

    def _index_of(self, node):
        return self.createIndex(node.row(), 0, node)

    def _find(self, uri):
        """The listed node for a URI under the place."""
        node = self._top
        if node is None:
            return None
        if uri.rstrip("/") == node.uri.rstrip("/"):
            return node
        prefix = node.uri.rstrip("/") + "/"
        if not uri.startswith(prefix):
            return None
        for part in uri[len(prefix):].strip("/").split("/"):
            if node.children is None and node.is_dir:
                self.fetchMore(self._index_of(node))
            if not node.children:
                return None
            name = unquote(part)
            node = next((c for c in node.children if c.name == name), None)
            if node is None:
                return None
        return node

    def _list(self, node, refresh):
        server, _path = split_uri(node.uri)
        try:
            connection, path, _location = self._service.connection_for_uri(node.uri)
            entries = connection.list(path, refresh=refresh)
        except remotefiles.RemoteError as exc:
            node.error = str(exc)
            return []
        node.error = None
        return [_Node(make_uri(server, entry.path), entry.name, entry.is_dir, node)
                for entry in entries if entry.name not in (".", "..")]

"""Mapped URIs: the pref mappedPaths, "URI##local-URI" pairs joined
with "::" (uriparse.py getMappedURI, uriparse.js addMappedURI), its
editor in the preferences (widgets.xml#tree-mappededitor) and the
dialog for one mapping (dialogs/editPathMap.xul).

A URI starting with a mapped URI is opened from the mapped location;
the longest matching mapping wins.
"""
import os

from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from qtedit.pref_tree import PrefTree, svg_icon

BUTTON_ICON_PX = 13  # the glyphs' squares come out 11px, like Komodo's
BUTTON_PX = 14


def parse(mapping):
    """[(uri, path)] of a mappedPaths value."""
    pairs = []
    for entry in (mapping or "").split("::"):
        parts = entry.split("##", 1)
        if len(parts) == 2:
            pairs.append((parts[0], parts[1]))
    return pairs


def join(pairs):
    return "::".join(f"{uri}##{path}" for uri, path in pairs)


def path_to_uri(path):
    """uriparse.pathToURI: a local path as a file URI; URIs stay."""
    if "://" in path:
        return path
    return QUrl.fromLocalFile(os.path.expanduser(path)).toString()


def uri_to_local_path(uri):
    """uriparse.URIToLocalPath, or the text itself when it isn't a file URI."""
    url = QUrl(uri)
    return url.toLocalFile() if url.isLocalFile() else uri


def get_mapped_uri(uri, prefs=None):
    """uriparse.getMappedURI: the mapped URI, or `uri` unmapped."""
    if prefs is None:
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
    mapped_uri, mapped_path = "", ""
    for prefix, path in parse(prefs.get("mappedPaths", "")):
        if uri.startswith(prefix) and len(prefix) > len(mapped_uri):
            mapped_uri, mapped_path = prefix, path
    if not mapped_path:
        return uri
    return path_to_uri(mapped_path + uri[len(mapped_uri):])


def get_unmapped_uri(path, prefs=None):
    """The reverse of get_mapped_uri for a local path: the URI of the
    longest mapping whose local side holds it, or None."""
    if prefs is None:
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
    best_uri, best_path = None, ""
    local = os.path.abspath(os.path.expanduser(path))
    for prefix, mapped in parse(prefs.get("mappedPaths", "")):
        if "://" in mapped:
            mapped = uri_to_local_path(mapped)
        mapped = os.path.abspath(os.path.expanduser(mapped)) if mapped else ""
        if mapped and (local == mapped or local.startswith(mapped.rstrip(os.sep) + os.sep)) \
                and len(mapped) > len(best_path):
            best_uri, best_path = prefix, mapped
    if best_uri is None:
        return None
    rest = local[len(best_path):].replace(os.sep, "/")
    return best_uri.rstrip("/") + "/" + rest.lstrip("/") if rest else best_uri


def add_mapping(prefs, uri, path):
    """uriparse.js addMappedURI, after the dialog."""
    current = prefs.get("mappedPaths", "") or ""
    prefs.set("mappedPaths", current + "::" + uri + "##" + path)


class PathMapDialog(QDialog):
    """editPathMap.xul. The path comes back as a URI (onOK). Remote
    directories can't be browsed: qtedit has no remote files."""

    def __init__(self, uri="", path="", column1=None, column2=None, parent=None, target=False,
                 project_name=None, local=False):
        super().__init__(parent)
        self.setWindowTitle("URI Mapping")
        self.setMinimumWidth(self.fontMetrics().height() * 35)
        self.resize(640, self.sizeHint().height())
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        self.uri_edit = QLineEdit(uri or "")
        self.path_edit = QLineEdit(uri_to_local_path(path) if path else "")
        for row, (label, edit) in enumerate(((column1 or "URI:", self.uri_edit),
                                             (column2 or "Maps to:", self.path_edit))):
            text = QLabel(label)
            text.setMinimumWidth(50)
            text.setContentsMargins(1, 5, 1, 5)
            text.setBuddy(edit)
            grid.addWidget(text, row, 0)
            grid.addWidget(edit, row, 1)
            edit.textChanged.connect(self._update_accept)
        if local:
            # isLocal (a namespace mapping): one "Browse" button, for a
            # local directory.
            browse = QPushButton("Browse")
            browse.clicked.connect(self._browse)
            grid.addWidget(browse, 1, 2)
        else:
            local_button = QPushButton("Local...")
            local_button.clicked.connect(self._browse)
            remote = QPushButton("Remote...")
            remote.setEnabled(False)
            remote.setToolTip("qtedit has no remote files")
            grid.addWidget(local_button, 0, 2)
            grid.addWidget(remote, 1, 2)
        layout = QVBoxLayout(self)
        layout.addLayout(grid)
        layout.addSpacing(2)
        # #prefchoice-wrapper, shown when opened from the main window: the
        # project choice needs a current project.
        self.project_radio = None
        if target:
            from PySide6.QtWidgets import QButtonGroup, QRadioButton
            layout.addWidget(QLabel("Save mapping to:"))
            group = QButtonGroup(self)
            global_radio = QRadioButton("Global Preferences")
            global_radio.setChecked(True)
            self.project_radio = QRadioButton(f"'{project_name}' Project" if project_name
                                              else "Current Project Preferences")
            for radio in (global_radio, self.project_radio):
                group.addButton(radio)
                radio.setEnabled(bool(project_name))
                layout.addWidget(radio)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self._update_accept()

    def _update_accept(self):
        ok = bool(self.uri_edit.text() and self.path_edit.text())
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(ok)

    def _browse(self):
        """browseForDir: a mapped directory ends in a slash when the URI
        does (or is empty)."""
        path = QFileDialog.getExistingDirectory(self, "Choose Directory", self.path_edit.text())
        if not path:
            return
        uri = self.uri_edit.text()
        if (not uri or uri.endswith("/")) and not path.endswith(os.sep):
            path += os.sep
        self.path_edit.setText(path)

    def uri(self):
        return self.uri_edit.text()

    def path(self):
        return path_to_uri(self.path_edit.text())


def add_mapped_uri(uri=None, path=None, project_name=None, parent=None):
    """uriparse.js addMappedURI's dialog: (uri, path URI, to the
    project's prefs) or None."""
    dialog = PathMapDialog(uri or "", path or "", parent=parent, target=True, project_name=project_name)
    if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.uri() or not dialog.path():
        return None
    return dialog.uri(), dialog.path(), dialog.project_radio.isChecked()


def edit_mapping(uri="", path="", parent=None, **options):
    """(uri, path URI) from the dialog, or None. options: column1,
    column2 (the labels) and local."""
    dialog = PathMapDialog(uri, path, parent=parent, **options)
    if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.uri() or not dialog.path():
        return None
    return dialog.uri(), dialog.path()


class MappedEditor(QWidget):
    """widgets.xml#tree-mappededitor."""

    changed = Signal()

    # Tests replace this: (uri, path, parent) -> (uri, path) or None.
    edit_window = staticmethod(edit_mapping)

    def __init__(self, parent=None, column1=None, column2=None, local=False):
        """column1, column2: the column labels (the dialog's too); local:
        the mapped paths are local directories (no remote browsing)."""
        super().__init__(parent)
        self.dirty = False
        # The edit dialog's options, as the binding passes them.
        self._dialog_options = {}
        if column1:
            self._dialog_options["column1"] = column1
        if column2:
            self._dialog_options["column2"] = column2
        if local:
            self._dialog_options["local"] = True
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 5, 0)
        buttons.setSpacing(2)  # margin: 1px each
        buttons.addStretch(1)
        self.buttons = {}
        for name, icon, tip, slot in (("addDir", "plus-square", "Add...", self.add),
                                      ("deleteDir", "minus-square", "Delete...", self.delete),
                                      ("moveUpDir", "caret-square-o-up", "Move Up", self.move_up),
                                      ("moveDownDir", "caret-square-o-down", "Move Down", self.move_down)):
            button = QToolButton()
            # Gecko doesn't dim a disabled toolbar button's image.
            pixmap = svg_icon(icon, BUTTON_ICON_PX).pixmap(BUTTON_ICON_PX, BUTTON_ICON_PX)
            qicon = QIcon(pixmap)
            qicon.addPixmap(pixmap, QIcon.Mode.Disabled)
            button.setIcon(qicon)
            button.setToolTip(tip)
            button.setAutoRaise(True)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # -moz-user-focus: ignore
            button.setIconSize(QSize(BUTTON_ICON_PX, BUTTON_ICON_PX))
            button.setFixedSize(BUTTON_PX, BUTTON_PX)  # .button-toolbar-a
            button.setStyleSheet("QToolButton { margin: 0; padding: 0; border: none; background: transparent; }")
            button.clicked.connect(slot)
            buttons.addWidget(button)
            self.buttons[name] = button
        layout.addLayout(buttons)
        self.tree = PrefTree([(column1 or "URI", False, True), (column2 or "Maps to", False, True)],
                             multiple=True)
        # alternatingbackground="true", but Komodo's skin gives odd rows no
        # other background.
        self.tree.setTextElideMode(Qt.TextElideMode.ElideMiddle)  # crop="center"
        # treechildren style="min-height: 100px", no rows: that's its height.
        self.tree.body_height_hint = 100
        self.tree.setMinimumHeight(self.tree.header().sizeHint().height() + 100)
        self.tree.itemSelectionChanged.connect(self.update_buttons)
        self.tree.itemDoubleClicked.connect(lambda *_: self.edit())
        layout.addWidget(self.tree, 1)
        self.update_buttons()

    def _changed(self):
        self.dirty = True
        self.changed.emit()
        self.update_buttons()

    def _rows(self):
        return [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]

    def value(self):
        return join((item.text(0), item.text(1)) for item in self._rows())

    def set_value(self, text):
        self.tree.clear()
        for uri, path in parse(text):
            self.tree.add_row([uri, path])
        self.dirty = False
        self.update_buttons()

    def update_buttons(self):
        selected = len(self.tree.selectedItems())
        rows = self._rows()
        current = self.tree.currentItem() or (rows[0] if rows else None)
        index = rows.index(current) if current is not None else -1
        self.buttons["deleteDir"].setEnabled(selected > 0)
        self.buttons["moveDownDir"].setEnabled(selected == 1 and 0 <= index < len(rows) - 1)
        self.buttons["moveUpDir"].setEnabled(selected == 1 and index > 0)

    def _current_index(self):
        item = self.tree.currentItem()
        return self.tree.indexOfTopLevelItem(item) if item is not None else -1

    def add(self):
        index = self._current_index()
        default = self._rows()[index].text(1) if index >= 0 else ""
        result = self.edit_window("", default, self.window(), **self._dialog_options)
        if not result:
            return
        item = self.tree.add_row(list(result))
        self.tree.clearSelection()
        self.tree.setCurrentItem(item)
        self._changed()

    def edit(self):
        item = self.tree.currentItem()
        if item is None:
            return
        result = self.edit_window(item.text(0), item.text(1), self.window(), **self._dialog_options)
        if not result:
            return
        item.setText(0, result[0])
        item.setText(1, result[1])
        self._changed()

    def delete(self):
        for item in self.tree.selectedItems():
            self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(item))
        if self.tree.topLevelItemCount():
            self.tree.clearSelection()
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self._changed()

    def _move(self, delta):
        index = self._current_index()
        target = index + delta
        if index < 0 or not 0 <= target < self.tree.topLevelItemCount():
            return
        item = self.tree.takeTopLevelItem(index)
        self.tree.insertTopLevelItem(target, item)
        self.tree.clearSelection()
        self.tree.setCurrentItem(item)
        self._changed()

    def move_up(self):
        self._move(-1)

    def move_down(self):
        self._move(1)


URL_ACTIONS = {"View Source": "source", "Map the URL": "map", "Drop as Text": "text"}


def ask_url_action(parent, prefs):
    """dragdrop.js convertKoDropData's question for an unmapped web URL
    (customButtons, "dragdrop_uri"): "source", "map", "text" or None."""
    from qtedit.dialogs import custom_buttons
    answer = custom_buttons(
        prefs, "You have dropped a URL onto Komodo, which action would you like to perform?",
        ["View &Source", "&Map the URL", "&Drop as Text", "Cancel"], "View Source",
        title="URL Handling", do_not_ask_pref="dragdrop_uri",
        tooltips={"View Source": "View the page source of this URL.",
                  "Map the URL": "Translates this URL to another URL or file location, useful for mapping web "
                                 "pages to actual file locations. You can edit this later in the Mapped URI "
                                 "Preferences panel.",
                  "Drop as Text": "Performs a regular drag/drop text operation."},
        parent=parent)
    return URL_ACTIONS.get(answer)


def resolve_dropped_url(url, parent=None, prefs=None, ask=None, edit=None):
    """dragdrop.js convertKoDropData for one dropped URL, mapped:
    ("file", local path), ("text", url), ("remote", uri), ("source", web url)
    or None (cancelled)."""
    if prefs is None:
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
    ask = ask or ask_url_action
    edit = edit or edit_mapping
    while True:
        uri = get_mapped_uri(url, prefs)
        qurl = QUrl(uri)
        if qurl.isLocalFile():
            return "file", qurl.toLocalFile()
        if qurl.scheme() not in ("http", "https"):
            return "remote", uri
        action = ask(parent, prefs)
        if action == "text":
            return "text", url
        if action == "source":
            return "source", uri
        if action != "map":
            return None
        result = edit(uri, "", parent)
        if not result:
            return None
        add_mapping(prefs, *result)

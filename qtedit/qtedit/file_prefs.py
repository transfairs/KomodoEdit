"""Edit > Current File Settings and Project > Project Preferences
(peFile.fileProperties opening pref/project.xul).

The dialog is the Preferences dialog over a file's or a project's own
prefs, with project.xul's category tree: what's changed there is set on
that prefset only, so it overrides the project's or the global value for
just that file or project. Its first page, file-properties.xul, shows the
file's name, location, size, times and permissions, and for a file the
document's language and line endings (file-properties.p.js).
"""
import os
import stat
import time

from PySide6.QtCore import QObject
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QGroupBox, QHBoxLayout,
                               QLabel, QLineEdit, QVBoxLayout)

from qtedit import eol, file_associations, preview
from qtedit.skin import qss
from qtedit.prefs_dialog import PreferencesDialog
from qtedit.prefs_panels import PANEL_SCRIPTS, SUPPORTED_PREFS, load_ui

FILE_PREFERENCES = "File Preferences"
PROJECT_PREFERENCES = "Project Preferences"

# project.p.xul Onload: the categories each kind of prefset doesn't have.
_VIEW_ONLY = ("advancedFileProperties", "previewProperties")
_PROJECT_ONLY = ("mappedURIsItem", "newFilesItem", "environItem", "internationalItem",
                 "debugProperties")

# The prefs these pages set that qtedit acts on (see their users).
SUPPORTED_PREFS.update({
    "preview_path",  # main_window._preview_in_browser
    "import_dirname",  # projects.model.contains_path, Places
    "colorizing_enabled",  # editor.CodeEditor._rehighlight
    "codeintel_enabled",  # main_window.codeintel_view_enabled
})

_EOL_VALUES = {eol.EOL_LF: "EOL_LF", eol.EOL_CR: "EOL_CR", eol.EOL_CRLF: "EOL_CRLF"}
_EOL_PREFS = {"EOL_LF": "LF", "EOL_CR": "CR", "EOL_CRLF": "CRLF"}
_SCINTILLA_TO_EOL = {v: k for k, v in eol.SCINTILLA_EOL.items()}


def category_tree(kind):
    """project.xul's tree with the nodes Onload removes for `kind`
    ("project" or "view")."""
    drop = set()
    if kind == "project":
        drop.update(_VIEW_ONLY)
    else:
        drop.update(_PROJECT_ONLY)
        drop.add("folderImport")

    def prune(entries):
        result = []
        for entry in entries:
            if entry.get("id") in drop:
                continue
            entry = dict(entry)
            if kind == "view" and entry.get("id") == "fileProperties":
                entry["label"] = FILE_PREFERENCES  # properties_treecell
            if entry.get("children"):
                entry["children"] = prune(entry["children"])
            result.append(entry)
        return result
    return prune(load_ui().get("project_tree", []))


def permissions_label(mode, is_dir=False):
    """displayFilePermissions: "-rw-r--r--", with s/S and t/T."""
    def triple(read, write, execute, special, on, off):
        x = (on if mode & execute else off) if mode & special else ("x" if mode & execute else "-")
        return ("r" if mode & read else "-") + ("w" if mode & write else "-") + x
    return (("d" if is_dir else "-")
            + triple(stat.S_IRUSR, stat.S_IWUSR, stat.S_IXUSR, stat.S_ISUID, "s", "S")
            + triple(stat.S_IRGRP, stat.S_IWGRP, stat.S_IXGRP, stat.S_ISGID, "s", "S")
            + triple(stat.S_IROTH, stat.S_IWOTH, stat.S_IXOTH, stat.S_ISVTX, "t", "T"))


class FilePermissionsDialog(QDialog):
    """file-permissions.xul: User/Group/Other checkboxes and the octal
    mode, each following the other."""

    _BOXES = (("User", (("Read", stat.S_IRUSR), ("Write", stat.S_IWUSR), ("Execute", stat.S_IXUSR),
                        ("SUID", stat.S_ISUID))),
              ("Group", (("Read", stat.S_IRGRP), ("Write", stat.S_IWGRP), ("Execute", stat.S_IXGRP),
                         ("SGID", stat.S_ISGID))),
              ("Other", (("Read", stat.S_IROTH), ("Write", stat.S_IWOTH), ("Execute", stat.S_IXOTH),
                         ("Sticky", stat.S_ISVTX))))

    def __init__(self, permissions, parent=None):
        super().__init__(parent)
        self.setWindowTitle("File Permissions")
        self._checks = []
        row = QHBoxLayout()
        for title, bits in self._BOXES:
            box = QGroupBox(title)
            box_layout = QVBoxLayout(box)
            for label, bit in bits:
                check = QCheckBox(label)
                check.toggled.connect(self._update_mode)
                box_layout.addWidget(check)
                self._checks.append((check, bit))
            row.addWidget(box)
        self.mode = QLineEdit()
        self.mode.textEdited.connect(self._mode_edited)
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Mode (octal):"))
        mode_row.addWidget(self.mode)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(row)
        layout.addLayout(mode_row)
        layout.addWidget(buttons)
        self._set(permissions & 0o7777)

    def _set(self, mode):
        for check, bit in self._checks:
            check.blockSignals(True)
            check.setChecked(bool(mode & bit))
            check.blockSignals(False)
        self.mode.setText(format(mode, "o"))

    def _update_mode(self):
        self.mode.setText(format(self.permissions(), "o"))

    def _mode_edited(self, text):
        try:
            mode = int(text, 8)
        except ValueError:
            return
        for check, bit in self._checks:
            check.blockSignals(True)
            check.setChecked(bool(mode & bit))
            check.blockSignals(False)

    def permissions(self):
        mode = 0
        for check, bit in self._checks:
            if check.isChecked():
                mode |= bit
        return mode


class FilePropertiesScript(QObject):
    """file-properties.p.js for qtedit's documents (UTF-8 only, so the
    encoding is shown, not offered)."""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.context = panel.context
        self.view = self.context.get("view")
        self.changed_fields = {}
        self.original_line_ending = None
        self.permissions = None
        e = panel.elements
        if self.view is None and "file-settings" in e:
            e["file-settings"].hide()
        markup = e.get("markupSettings")
        if markup is not None:
            # initDocumentType: the XML catalogs' namespaces. qtedit has
            # no catalog service; the page goes without it.
            markup.hide()
        button = e.get("file_permissions_button")
        if button is not None:
            button.setEnabled(True)
            button.setToolTip("")
            button.clicked.connect(self.change_permissions)
        reset = e.get("btn-reset")
        if reset is not None:
            reset.setEnabled(True)
            reset.setToolTip("Reset language to the default for this file type.")
            reset.clicked.connect(self.reset_language)
        language = e.get("language")
        if language is not None and self.view is not None:
            language.setEnabled(True)
            language.setToolTip("")
            language.valueChanged.connect(lambda v: self.set_field("language", v))
        line_endings = e.get("lineEndings")
        if line_endings is not None and self.view is not None:
            line_endings.setEnabled(True)
            line_endings.activated.connect(
                lambda _i: self.set_line_ending(line_endings.currentData()))
        encoding = e.get("encoding")
        if encoding is not None:
            encoding.clear()
            encoding.addItem("UTF-8", "utf-8")
            encoding.setEnabled(False)
            encoding.setToolTip("qtedit reads and writes UTF-8 only")
        bom = e.get("bom")
        if bom is not None:
            bom.setEnabled(False)
        if "browse_import_remote_dirname" in e:
            e["browse_import_remote_dirname"].hide()  # no remote files in qtedit
        browse = e.get("browse_import_dirname")
        if browse is not None:
            browse.setEnabled(True)
            browse.setToolTip("")
            browse.clicked.connect(self.browse_base_dir)

    # The file -----------------------------------------------------------

    def _path(self):
        if self.context.get("kind") == "project":
            project = self.context.get("project")
            return project.path if project is not None else None
        return getattr(self.view, "filepath", None)

    def _title(self):
        view = self.view
        return getattr(view, "tab_title", "") if view is not None else ""

    def loaded(self):
        e = self.panel.elements
        self.changed_fields = {}
        path = self._path()
        try:
            info = os.stat(path) if path else None
        except OSError:
            info = None
        if info is None:
            name = self._title() or (os.path.basename(path) if path else "")
            values = dict.fromkeys(("location", "size", "created", "modified", "accessed"), "N/A")
        else:
            fmt = self.panel.prefs.get("defaultDateFormat") or "%a %b %d %H:%M:%S %Y"
            stamp = lambda t: time.strftime(fmt, time.localtime(t))  # noqa: E731
            name = os.path.basename(path)
            values = {"location": os.path.dirname(path), "size": f"{info.st_size} bytes",
                      "created": stamp(info.st_ctime), "modified": stamp(info.st_mtime),
                      "accessed": stamp(info.st_atime)}
        if "properties-name" in e:
            e["properties-name"].setText(name)
        if "location" in e:
            e["location"].setText(values["location"])
        for key in ("size", "created", "modified", "accessed"):
            if key in e:
                e[key].setText(values[key])
        readonly = e.get("readonly")
        label = e.get("file_permissions_label")
        button = e.get("file_permissions_button")
        if readonly is not None:
            readonly.hide()  # "Linux/Mac ... get to change all permissions"
        if info is None:
            self.permissions = None
            for widget in (label, button):
                if widget is not None:
                    widget.hide()
        else:
            self.permissions = stat.S_IMODE(info.st_mode)
            self._is_dir = stat.S_ISDIR(info.st_mode)
            if label is not None:
                label.setText(permissions_label(self.permissions, self._is_dir))
        self._init_document_settings()

    def _init_document_settings(self):
        view = self.view
        if view is None:
            return
        e = self.panel.elements
        language = e.get("language")
        if language is not None:
            language.blockSignals(True)
            language.setValue(view.language_name() or "")
            language.blockSignals(False)
        detected, _ = eol.detect_eol_format(view.current_text())
        line_endings = e.get("lineEndings")
        preserve = e.get("preserveLineEndings")
        mixed = e.get("mixedLineEndings")
        current = _EOL_VALUES.get(_SCINTILLA_TO_EOL.get(view.eOLMode()))
        if detected == eol.EOL_MIXED:
            self.original_line_ending = "EOL_MIXED"
            if mixed is not None:
                mixed.show()
            if preserve is not None:
                preserve.setEnabled(True)
        else:
            self.original_line_ending = current
            if mixed is not None:
                mixed.hide()
            if preserve is not None:
                preserve.setEnabled(False)
        if line_endings is not None:
            index = line_endings.findData(current)
            if index >= 0:
                line_endings.setCurrentIndex(index)
        if preserve is not None:
            preserve.setChecked(True)

    # Field changes ------------------------------------------------------

    def set_field(self, name, value):
        self.changed_fields[name] = value
        self.panel.changed.emit()

    def set_line_ending(self, value):
        preserve = self.panel.elements.get("preserveLineEndings")
        if self.original_line_ending != "EOL_MIXED" and preserve is not None:
            preserve.setEnabled(value != self.original_line_ending)
        self.set_field("lineEndings", value)

    def reset_language(self):
        """resetLanguage: the language Komodo picks for the name."""
        view = self.view
        if view is None:
            return
        name = view.filepath or self._title()
        language = file_associations.suggest_language_for_file(name) or "Text"
        widget = self.panel.elements.get("language")
        if widget is not None:
            widget.blockSignals(True)
            widget.setValue(language)
            widget.blockSignals(False)
        self.set_field("language", "")  # empty string means to reset

    def change_permissions(self):
        if self.permissions is None:
            return
        dialog = FilePermissionsDialog(self.permissions, self.panel)
        if dialog.exec():
            self.permissions = dialog.permissions()
            self.set_field("file_permissions", self.permissions)
            label = self.panel.elements.get("file_permissions_label")
            if label is not None:
                label.setText(permissions_label(self.permissions, getattr(self, "_is_dir", False)))

    def browse_base_dir(self):
        from PySide6.QtWidgets import QFileDialog
        edit = self.panel.elements.get("import_dirname")
        start = edit.text() if edit is not None and edit.text() else os.path.dirname(self._path() or "")
        path = QFileDialog.getExistingDirectory(self.panel, "Project base directory", start)
        if path and edit is not None:
            edit.setText(path)

    # OK -----------------------------------------------------------------

    def ok(self):
        """OnPreferencePageOK: the file's permissions."""
        if "file_permissions" in self.changed_fields:
            path = self._path()
            try:
                os.chmod(path, self.changed_fields["file_permissions"])
            except OSError as exc:
                from qtedit.dialogs import alert
                alert(self.panel.prefs, f"Error setting permissions for {self._title() or path}: {exc}",
                      parent=self.panel)
                return False
        return True

    def applied(self):
        """OnPreferencePageClosing: language and line endings go to the
        view, after the prefset was written."""
        view = self.view
        window = self.context.get("window")
        fields, self.changed_fields = self.changed_fields, {}
        if view is None:
            return
        if "language" in fields and window is not None:
            value = fields["language"]
            if value == "":
                window.reset_view_language(view)
            elif value != view.language_name():
                window.set_view_language(view, value)
        if "lineEndings" in fields:
            value = fields["lineEndings"]
            new = {"EOL_LF": eol.EOL_LF, "EOL_CR": eol.EOL_CR, "EOL_CRLF": eol.EOL_CRLF}[value]
            mode = eol.SCINTILLA_EOL[new]
            if view.eOLMode() != mode:
                view.prefs.set("endOfLine", _EOL_PREFS[value])
            view.setEOLMode(mode)
            preserve = self.panel.elements.get("preserveLineEndings")
            if preserve is None or not (preserve.isEnabled() and preserve.isChecked()):
                view.convertEOLs(mode)
            if window is not None:
                window.status_bar.refresh()


class PreviewPropertiesScript(QObject):
    """preview-properties.js: the browser list, and Clear."""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        e = panel.elements
        self.menulist = e.get("browser-select-menulist")
        if self.menulist is not None:
            self.menulist.clear()
            self.menulist.addItem("Default Browser", "")
            for label, value in preview.browser_items():
                self.menulist.addItem(label, value)
            self.menulist.setEnabled(True)
            self.menulist.setToolTip("")
            self.menulist.activated.connect(lambda _i: panel.changed.emit())
        clear = e.get("clear-preview")
        if clear is not None:
            clear.setEnabled(True)
            clear.setToolTip("If cleared, you will be prompted for this value the next time you preview.")
            clear.clicked.connect(self.clear)

    def loaded(self):
        if self.menulist is None:
            return
        index = self.menulist.findData(self.panel.prefs.get("preview_browser") or "")
        self.menulist.setCurrentIndex(max(index, 0))

    def clear(self):
        edit = self.panel.elements.get("preview")
        if edit is not None:
            edit.setText("")
        if self.menulist is not None:
            self.menulist.setCurrentIndex(0)

    def changes(self, prefs):
        if self.menulist is None:
            return {}
        value = self.menulist.currentData() or ""
        return {} if value == (prefs.get("preview_browser") or "") else {"preview_browser": value}


PANEL_SCRIPTS.update({
    "file-properties.xul": FilePropertiesScript,
    "preview-properties.xul": PreviewPropertiesScript,
})


def open_dialog(window, kind, prefs, view=None, project=None):
    """peFile.fileProperties: modal, on the file's or project's prefs."""
    context = {"kind": kind, "view": view, "project": project, "window": window}
    title = PROJECT_PREFERENCES if kind == "project" else FILE_PREFERENCES
    language = view.language_name() if view is not None else None
    dialog = PreferencesDialog(window, prefs=prefs, current_language=language,
                               tree=category_tree(kind), title=title, context=context)
    dialog.setModal(True)
    # project.p.xul: style="width: 56em; height: 54em" (Komodo draws its
    # 30px title bar inside that; Qt's comes from the window manager).
    rem = qss.rem_px()
    dialog.resize(round(56 * rem), round(54 * rem) - 30)
    # <treeitem id="fileProperties" open="true">
    top = dialog.tree.topLevelItem(0)
    if top is not None:
        top.setExpanded(True)
    return dialog

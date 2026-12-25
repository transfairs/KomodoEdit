"""Rename Class Member's windows: renameAttribute.xul/js (the new name
and where to look) and confirmRenameAttributeChanges.xul/js (every hit
in the files under those directories, the ones the language service
takes for the member checked, applied on OK).

Fixed against Komodo: the definition reaches the windows (Komodo always
passed none, so no hit counted as in the definition's scope), the
language services get the definition's kind instead of the definition
itself, the new name and the directories go into their histories, and
the tree's context menu (Show Selected Changes, Check, Uncheck) works.
"""
import fnmatch
import os
import re
import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMenu, QPushButton,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from qtedit import diff_view, file_associations, file_encoding, find_in_files

REPLACEMENT_MRU = "find-replacementMru"
FOLDERS_MRU = "find-foldersMru"
MRU_SIZE = 10
EXCLUDES_PREF = "find-excludeFiletypes"
# prefs.p.xml's find-excludeFiletypes.
DEFAULT_EXCLUDES = [".svn", "CVS", ".git", ".hg", ".bzr", "*~"]
# renameAttribute.js: the patterns of Komodo's own files a language has.
KOMODO_INTERNAL_EXTENSIONS = {"Python": ["*.ksf"], "Perl": ["Conscript", "Construct"]}
ALIAS_LANGUAGES = {"Node.js": "JavaScript", "Python3": "Python", "HTML5": "HTML"}
DIRS_TOOLTIP = "Enter directories to search in. Separate directories with '%s'." % os.pathsep


def mru_entries(prefs, name):
    return [entry for entry in (prefs.get(name) or []) if entry]


def mru_add(prefs, name, value):
    if not value:
        return
    entries = [value] + [entry for entry in mru_entries(prefs, name) if entry != value]
    prefs.set(name, entries[:MRU_SIZE])


def language_patterns(language):
    """patternsFromLanguageName: the file patterns of the language (its
    alias's), without Komodo's own files."""
    names = {language, ALIAS_LANGUAGES.get(language, language)}
    names |= {alias for alias, actual in ALIAS_LANGUAGES.items() if actual in names}
    internal = KOMODO_INTERNAL_EXTENSIONS.get(ALIAS_LANGUAGES.get(language, language), [])
    return [pattern for pattern, lang in file_associations.associations()
            if lang in names and pattern not in internal]


def excludes_pref(prefs):
    value = prefs.get(EXCLUDES_PREF)
    if value is None:
        return list(DEFAULT_EXCLUDES)
    if isinstance(value, str):
        return [v for v in re.split(r"[,;]", value) if v]
    return list(value)


def starting_dir(current_dir, defn_dir, fallback=""):
    """renameAttribute.js _init: the directory to look in, from the
    current file's and the definition's directories."""
    if current_dir and defn_dir:
        current, defn = current_dir.lower(), defn_dir.lower()
        if defn.startswith(current):
            return current_dir
        if current.startswith(defn):
            return defn_dir
        parent1, parent2 = os.path.dirname(current_dir), os.path.dirname(defn_dir)
        if parent1 and parent1.lower() == parent2.lower() and re.search(r"[\\/]", parent1):
            return parent1
        return current_dir
    return current_dir or defn_dir or fallback


def _matches(name, patterns):
    return any(fnmatch.fnmatch(name, pattern) for pattern in patterns)


def find_paths(dirs, includes, excludes, recursive=True):
    """koFindInFiles' file list: the files under dirs whose names match
    an include (any without includes) and no exclude; an excluded
    directory isn't entered."""
    seen = set()
    for root in dirs:
        if not root or not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if not _matches(d, excludes)) if recursive else []
            for name in sorted(filenames):
                if includes and not _matches(name, includes):
                    continue
                if _matches(name, excludes):
                    continue
                path = os.path.join(dirpath, name)
                if path not in seen:
                    seen.add(path)
                    yield path


def word_regex(pattern):
    """FOT_SIMPLE with matchWord, case-sensitive."""
    text = re.escape(pattern)
    if re.match(r"\w", pattern):
        text = r"(?<!\w)" + text
    if re.search(r"\w$", pattern):
        text += r"(?!\w)"
    return re.compile(text)


class Hit:
    """One occurrence: its line (1-based), the line's text, its column
    (0-based, in characters) and whether it is checked."""

    def __init__(self, line_no, context, column, length, accepted):
        self.line_no = line_no
        self.context = context
        self.column = column
        self.length = length
        self.accepted = accepted


def search(dirs, pattern, includes, excludes, service, defn, is_cancelled=None):
    """startSearch and ResultsManagerView.AddFindResults: {path: [Hit]}
    for the files under dirs, each hit judged by the language service's
    acceptHit."""
    regex = word_regex(pattern)
    defn_path = (defn or {}).get("path") or ""
    scope_start = int((defn or {}).get("scopestart") or -1)
    scope_end = int((defn or {}).get("scopeend") or -1)
    symbol_type = (defn or {}).get("ilk") or None
    results = {}
    for path in find_paths(dirs, includes, excludes):
        if is_cancelled is not None and is_cancelled():
            break
        text = find_in_files.read_text(path)
        if text is None:
            continue
        match = bool(defn_path) and os.path.normcase(defn_path) == os.path.normcase(path)
        hits = []
        for line_no, line in enumerate(text.splitlines(), 1):
            for m in regex.finditer(line):
                in_definition_context = match and scope_start <= line_no <= scope_end
                try:
                    accepted = bool(service.accept_hit(pattern, line, m.start(), path, line_no, symbol_type,
                                                       in_definition_context))
                except NotImplementedError:
                    accepted = False
                hits.append(Hit(line_no, line, m.start(), m.end() - m.start(), accepted))
        if hits:
            results[path] = hits
    return results


class LineManager:
    """The text of one line with its checked hits replaced."""

    def __init__(self, text, repl, hits):
        self.text = text
        self.repl = repl
        self.parts = []
        self.origs = []
        pos = 0
        for hit in hits:
            self.parts.append(text[pos:hit.column])
            pos = hit.column + hit.length
            self.origs.append(text[hit.column:pos])
        self.parts.append(text[pos:])
        self.actives = list(self.origs)

    def set_change(self, index, applied):
        self.actives[index] = self.repl if applied else self.origs[index]

    def get_text(self):
        pieces = []
        for part, active in zip(self.parts, self.actives):
            pieces += [part, active]
        pieces.append(self.parts[-1])
        return "".join(pieces)

    def changed(self):
        return self.actives != self.origs


class _SearchSignals(QObject):
    finished = Signal(object)


class ConfirmChangesDialog(QDialog):
    """confirmRenameAttributeChanges.xul: the hits by file, checked
    where the language service took them for the member."""

    def __init__(self, controller, pattern, repl, dirs, includes, excludes, defn, service, force=False,
                 parent=None):
        super().__init__(parent)
        self.setObjectName("komodo_refactoring_confirm_repl")
        self.setWindowTitle("Confirm Replacements")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.resize(640, 420)
        self.controller = controller
        self.pattern = pattern
        self.repl = repl
        self.force = force
        self.results = None
        self._cancelled = False
        self.tree = QTreeWidget()
        self.tree.setObjectName("repls")
        self.tree.setHeaderLabels(["", "Value", "Line #"])
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tree.headerItem().setToolTip(0, "Check to apply changes to this file")
        self.tree.setColumnWidth(0, 50)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        self.tree.itemChanged.connect(self._item_changed)
        self.tree.itemActivated.connect(self._activated)
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.status = QLabel("Searching...")
        self.show_changes_button = QPushButton("Show Changes")
        self.show_changes_button.setObjectName("show-marked-changes-btn")
        self.show_changes_button.setToolTip("Show the changes to be made for all paths that have been checked.")
        self.show_changes_button.setEnabled(False)
        self.show_changes_button.clicked.connect(self.show_marked_changes)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.make_changes)
        buttons.rejected.connect(self.reject)
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setEnabled(False)
        row = QHBoxLayout()
        row.addWidget(self.status, 1)
        row.addWidget(self.show_changes_button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.tree, 1)
        layout.addLayout(row)
        layout.addWidget(buttons)
        self._updating = False
        self._signals = _SearchSignals()
        self._signals.finished.connect(self._on_results)
        self._thread = threading.Thread(
            target=lambda: self._signals.finished.emit(
                search(dirs, pattern, includes, excludes, service, defn, lambda: self._cancelled)),
            daemon=True)
        self._thread.start()

    def wait(self, timeout=None):
        self._thread.join(timeout)

    def reject(self):
        self._cancelled = True
        super().reject()

    # -- the tree ----------------------------------------------------------
    def _on_results(self, results):
        if self._cancelled:
            return
        self.results = results
        self._updating = True
        self.tree.clear()
        self.items = []
        for path, hits in results.items():
            container = QTreeWidgetItem(self.tree, ["", path, ""])
            container.setFlags(container.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            container.setData(0, Qt.ItemDataRole.UserRole, path)
            by_line = {}
            for hit in hits:
                by_line.setdefault(hit.line_no, []).append(hit)
            for line_no, line_hits in by_line.items():
                manager = LineManager(line_hits[0].context, self.repl, line_hits)
                for index, hit in enumerate(line_hits):
                    manager.set_change(index, hit.accepted)
                for index, hit in enumerate(line_hits):
                    child = QTreeWidgetItem(container, ["", "", str(line_no)])
                    child.setFlags(child.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    child.setCheckState(0, Qt.CheckState.Checked if hit.accepted else Qt.CheckState.Unchecked)
                    child.setData(0, Qt.ItemDataRole.UserRole, (manager, index, line_no))
            self._refresh_container(container)
            container.setExpanded(True)
        self._updating = False
        self.tree.resizeColumnToContents(2)
        count = sum(len(hits) for hits in results.values())
        self.status.setText("%d occurrence(s) in %d file(s)" % (count, len(results)) if results
                            else "No occurrences of '%s' found" % self.pattern)
        self.ok_button.setEnabled(True)
        self.update_ui()
        if self.force:
            self.make_changes()

    def _children(self, container):
        return [container.child(i) for i in range(container.childCount())]

    def _containers(self):
        return [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]

    def _refresh_container(self, container):
        """The children's texts, and the file checked when they all are."""
        self._updating, was = True, self._updating
        children = self._children(container)
        for child in children:
            manager, _index, _line = child.data(0, Qt.ItemDataRole.UserRole)
            child.setText(1, re.sub(r"^[ \t]+", "", manager.get_text()))
        if children and all(c.checkState(0) == Qt.CheckState.Checked for c in children):
            container.setCheckState(0, Qt.CheckState.Checked)
        elif children and all(c.checkState(0) == Qt.CheckState.Unchecked for c in children):
            container.setCheckState(0, Qt.CheckState.Unchecked)
        else:
            container.setCheckState(0, Qt.CheckState.PartiallyChecked)
        self._updating = was

    def _item_changed(self, item, column):
        """toggleRowChecked."""
        if self._updating or column != 0:
            return
        checked = item.checkState(0) == Qt.CheckState.Checked
        self._updating = True
        if item.parent() is None:
            for child in self._children(item):
                child.setCheckState(0, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
                manager, index, _line = child.data(0, Qt.ItemDataRole.UserRole)
                manager.set_change(index, checked)
            container = item
        else:
            manager, index, _line = item.data(0, Qt.ItemDataRole.UserRole)
            manager.set_change(index, checked)
            container = item.parent()
        self._updating = False
        self._refresh_container(container)
        self.update_ui()

    def set_checked(self, items, checked):
        for item in items:
            item.setCheckState(0, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def update_ui(self):
        self.show_changes_button.setEnabled(any(
            c.checkState(0) != Qt.CheckState.Unchecked for c in self._containers()))

    def _activated(self, item, _column):
        """onTreeDblClick: the file, at the hit's line selected."""
        window = self.controller.window
        if item.parent() is None:
            path, line_no = item.data(0, Qt.ItemDataRole.UserRole), None
        else:
            path = item.parent().data(0, Qt.ItemDataRole.UserRole)
            line_no = item.data(0, Qt.ItemDataRole.UserRole)[2]
        if not hasattr(window, "open_file"):
            return
        window.open_file(path)
        editor = window._editor() if hasattr(window, "_editor") else None
        if editor is not None and line_no:
            start = editor.positionFromLine(line_no - 1)
            end = editor.positionFromLine(line_no) if line_no < editor.lineCount() else editor.length()
            editor.setSelection(end, start)
            editor.scrollCaret()

    def _context_menu(self, pos):
        menu = QMenu(self)
        selected = self.tree.selectedItems()
        diff = QAction("Show Selected Changes", menu)
        diff.setToolTip("Show the changes for the selected paths.")
        diff.triggered.connect(self.show_selected_changes)
        diff.setEnabled(bool(selected))
        menu.addAction(diff)
        menu.addSeparator()
        check = QAction("Check", menu)
        check.triggered.connect(lambda: self.set_checked(self.tree.selectedItems(), True))
        uncheck = QAction("Uncheck", menu)
        uncheck.triggered.connect(lambda: self.set_checked(self.tree.selectedItems(), False))
        check.setEnabled(bool(selected))
        uncheck.setEnabled(bool(selected))
        menu.addAction(check)
        menu.addAction(uncheck)
        menu.exec(self.tree.viewport().mapToGlobal(pos))
        menu.deleteLater()

    # -- changes -------------------------------------------------------------
    def changed_lines(self, container):
        """{line number: new text} of a file's checked hits."""
        lines = {}
        for child in self._children(container):
            manager, _index, line_no = child.data(0, Qt.ItemDataRole.UserRole)
            if manager.changed():
                lines[line_no] = manager.get_text()
        return lines

    def new_text(self, path, lines):
        document = find_in_files.read_document(path)
        if document is None:
            return None
        text = document[0]
        parts = re.split(r"(\r\n|\r|\n)", text)
        for line_no, new_line in lines.items():
            if 0 <= (line_no - 1) * 2 < len(parts):
                parts[(line_no - 1) * 2] = new_line
        return text, "".join(parts), document

    def diff_for(self, container):
        path = container.data(0, Qt.ItemDataRole.UserRole)
        lines = self.changed_lines(container)
        if not lines:
            return ""
        result = self.new_text(path, lines)
        if result is None:
            return ""
        old, new, _document = result
        return diff_view.unified_diff(old, new, path, path)

    def _show_diffs(self, containers):
        diffs = [d for d in (self.diff_for(c) for c in containers) if d]
        window = self.controller.window
        if diffs and hasattr(window, "show_diff_window"):
            self.last_diff = "\n".join(diffs)
            window.show_diff_window(self.last_diff, "Marked Changes")

    def show_marked_changes(self):
        self._show_diffs(self._containers())

    def show_selected_changes(self):
        containers = []
        for item in self.tree.selectedItems():
            container = item if item.parent() is None else item.parent()
            if container not in containers:
                containers.append(container)
        self._show_diffs(containers)

    def make_changes(self):
        """_apply_checked_changes for every file: an open file changes
        in its editor (one undo step), any other on disk."""
        updated = []
        for container in self._containers():
            path = container.data(0, Qt.ItemDataRole.UserRole)
            lines = self.changed_lines(container)
            if not lines:
                continue
            editor = self.controller.editor_for(path)
            if editor is not None:
                editor.beginUndoAction()
                try:
                    for line_no, new_line in sorted(lines.items()):
                        start = editor.positionFromLine(line_no - 1)
                        editor.setTargetRange(start, editor.lineEndPosition(line_no - 1))
                        editor.replaceTarget(new_line)
                finally:
                    editor.endUndoAction()
                updated.append(path)
                continue
            result = self.new_text(path, lines)
            if result is None:
                continue
            _old, new, (_text, encoding, bom) = result
            try:
                data = file_encoding.encode(new, encoding, bom)
            except UnicodeError:
                continue
            with open(path, "wb") as f:
                f.write(data)
            updated.append(path)
        self.updated = updated
        if updated:
            notifier = getattr(self.controller.window, "notifier", None)
            if notifier is not None:
                notifier.send("Updated %d files" % len(updated), "editor")
            check = getattr(self.controller.window, "check_disk_files", None)
            if check is not None:
                check()
        self.accept()


class RenameClassMemberDialog(QWidget):
    """renameAttribute.xul: the new name, the directories, and Refactor
    or Refactor without Confirmation."""

    def __init__(self, controller, editor, search_text, defn, service):
        super().__init__(controller.window, Qt.WindowType.Window)
        self.setObjectName("komodo_renameClassMember")
        self.setWindowTitle("Rename Class Member: " + search_text)
        self.controller = controller
        self.prefs = controller.prefs
        self.editor = editor
        self.search_text = search_text
        self.defn = defn if defn and defn.get("path") else None
        self.service = service
        self.language = (self.defn or {}).get("lang") or editor.language_name()
        self.confirm_dialog = None

        self.repl = QComboBox()
        self.repl.setObjectName("repl")
        self.repl.setEditable(True)
        self.repl.addItems(mru_entries(self.prefs, REPLACEMENT_MRU))
        self.repl.setCurrentText("")
        self.repl.editTextChanged.connect(self.update_buttons)
        self.dirs = QComboBox()
        self.dirs.setObjectName("dirs")
        self.dirs.setEditable(True)
        self.dirs.addItems(mru_entries(self.prefs, FOLDERS_MRU)[:5])
        self.dirs.setToolTip(DIRS_TOOLTIP)
        browse = QPushButton("...")
        browse.setToolTip("Edit list of directories to search")
        browse.setMaximumWidth(30)
        browse.clicked.connect(self.browse_for_dirs)

        current_dir = os.path.dirname(editor.filepath) if editor.filepath else ""
        defn_dir = os.path.dirname(self.defn["path"]) if self.defn else ""
        self.dirs.setCurrentText(starting_dir(current_dir, defn_dir, os.path.expanduser("~")))
        extensions = language_patterns(self.language)
        self.includes = ",".join(extensions)
        self.excludes = ",".join(e for e in excludes_pref(self.prefs) if e not in extensions)

        grid = QVBoxLayout()
        for label_text, field, extra in (("New Value:", self.repl, None), ("Directory:", self.dirs, browse)):
            row = QHBoxLayout()
            label = QLabel(label_text)
            label.setBuddy(field)
            label.setMinimumWidth(80)
            row.addWidget(label)
            row.addWidget(field, 1)
            if extra is not None:
                row.addWidget(extra)
            grid.addLayout(row)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("&Cancel")
        cancel.clicked.connect(self.close)
        self.replace_all_button = QPushButton("&Refactor")
        self.replace_all_button.setObjectName("replace-all-btn")
        self.replace_all_button.clicked.connect(lambda: self.replace_all(False))
        self.replace_all_force_button = QPushButton("Re&factor without Confirmation")
        self.replace_all_force_button.setObjectName("replace-all-btn-force")
        self.replace_all_force_button.clicked.connect(lambda: self.replace_all(True))
        for button in (cancel, self.replace_all_button, self.replace_all_force_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout = QVBoxLayout(self)
        layout.addLayout(grid)
        layout.addLayout(buttons)
        self.resize(520, self.sizeHint().height())
        self.update_buttons()
        self.repl.setFocus()

    def update_buttons(self, *_args):
        enabled = bool(self.repl.currentText())
        self.replace_all_button.setEnabled(enabled)
        self.replace_all_force_button.setEnabled(enabled)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.replace_all_button.isEnabled():
            self.replace_all(False)
            return
        super().keyPressEvent(event)

    def browse_for_dirs(self):
        start = self.dirs.currentText().split(os.pathsep)[0] or (
            os.path.dirname(self.defn["path"]) if self.defn else "")
        path = QFileDialog.getExistingDirectory(self, "Select Directory", start)
        if path:
            self.dirs.setCurrentText(path)

    def replace_all(self, force=False):
        """Into the confirm window (or straight through with force)."""
        search_text = self.search_text
        replace_text = self.repl.currentText()
        if not search_text or not replace_text:
            return
        mru_add(self.prefs, REPLACEMENT_MRU, replace_text)
        mru_add(self.prefs, FOLDERS_MRU, self.dirs.currentText())
        if self.language == "PHP":
            search_text = search_text[1:] if search_text.startswith("$") else search_text
            replace_text = replace_text[1:] if replace_text.startswith("$") else replace_text
        dirs = [d for d in self.dirs.currentText().split(os.pathsep) if d]
        if not dirs and self.defn:
            dirs = [os.path.dirname(self.defn["path"])]
        includes = [p for p in self.includes.split(",") if p]
        excludes = [p for p in self.excludes.split(",") if p]
        dialog = ConfirmChangesDialog(self.controller, search_text, replace_text, dirs, includes, excludes,
                                      self.defn, self.service, force=force, parent=self.controller.window)
        self.confirm_dialog = dialog
        self.controller.track(dialog)
        if not force:
            dialog.show()
        self.close()
        return dialog

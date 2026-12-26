"""Komodo's diff window (dialogs/diff.xul with views-diff.xml) and the
diffing behind Tools > Compare Files (koDiff, difflibex).

Only unified diffs are understood for Reveal; that is what qtedit makes
(file comparisons, unsaved changes, git)."""
import difflib
import os
import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QIcon, QKeySequence
from PySide6.QtWidgets import (QCompleter, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                               QMenu, QMessageBox, QPushButton, QSizePolicy, QStyle, QToolBar, QVBoxLayout,
                               QWidget)

from qtedit import eol, icons

_EOL_RE = re.compile("\r\n|\r|\n")
_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")


class DiffError(Exception):
    pass


def unified_diff(text1, text2, path1="", path2="", lineterm="\n"):
    """koDiff.initByDiffingDocuments: line endings normalized; difflibex
    marks a last line without one with '\\ No newline at end of file'."""
    a = _EOL_RE.sub(lineterm, text1)
    b = _EOL_RE.sub(lineterm, text2)
    if a == b:
        return ""
    out = []
    for line in difflib.unified_diff(a.splitlines(True), b.splitlines(True), path1, path2, lineterm=lineterm):
        if not line.endswith(lineterm):
            out.append(line + lineterm)
            out.append("\\ No newline at end of file" + lineterm)
        else:
            out.append(line)
    return "".join(out)


def diff_files(path1, path2):
    """initByDiffingFiles: (diff, warning); the warning says the line
    endings differ."""
    text1 = eol.read_text(path1)
    text2 = eol.read_text(path2)
    warning = ""
    if eol.detect_eol_format(text1)[0] != eol.detect_eol_format(text2)[0]:
        warning = "ignoring end-of-line differences"
    return unified_diff(text1, text2, path1, path2), warning


def _strip_header_path(rest):
    """'+++ b/x.py\t2024-01-01' -> 'b/x.py'."""
    return rest.split("\t")[0].strip()


def file_pos_from_diff_pos(lines, diff_line, diff_col):
    """DiffEx.file_pos_from_diff_pos for unified diffs: (path, line,
    col), 0-based. Raises DiffError when the position isn't in a hunk."""
    hunk_start = None
    for i in range(min(diff_line, len(lines) - 1), -1, -1):
        if _HUNK_RE.match(lines[i]):
            hunk_start = i
            break
    if hunk_start is None:
        raise DiffError(f"line {diff_line + 1} is not in a diff hunk")
    path = None
    paths = {}
    for i in range(hunk_start, -1, -1):
        line = lines[i]
        if line.startswith("+++ ") and "+++" not in paths:
            paths["+++"] = _strip_header_path(line[4:])
        elif line.startswith("--- ") and "---" not in paths:
            paths["---"] = _strip_header_path(line[4:])
        elif line.startswith("Index: ") and "index" not in paths:
            paths["index"] = line[7:].strip()
        if line.startswith("diff ") or ("+++" in paths and "---" in paths):
            break
    path = paths.get("index") or paths.get("+++") or paths.get("---")
    if not path:
        raise DiffError("no file path for the diff hunk")
    m = _HUNK_RE.match(lines[hunk_start])
    before = int(m.group(1)) - 1
    after = int(m.group(2)) - 1
    if diff_line < hunk_start + 1:
        return path, after, 0
    before -= 1
    after -= 1
    line = ""
    for i in range(hunk_start + 1, diff_line + 1):
        line = lines[i] if i < len(lines) else ""
        if not line or line[0] == " ":
            before += 1
            after += 1
        elif line[0] == "-":
            before += 1
        elif line[0] == "+":
            after += 1
        elif line[0] == "\\":
            continue
        else:
            raise DiffError(f"line {diff_line + 1} is not in a diff hunk")
    file_line = before if line and line[0] == "-" else after
    return path, file_line, max(diff_col - 1, 0)


def resolve_path(path, cwd=None):
    """An existing local file for a path in a diff: as is, below cwd, or
    with leading parts stripped (git's a/ and b/, patch -p). A remote
    file's URI (remote Subversion's Index: lines) is kept as it is."""
    from qtedit import remotefiles
    if remotefiles.is_remote(path):
        return path
    if os.path.isabs(path):
        return path if os.path.exists(path) else None
    if cwd:
        parts = path.replace("\\", "/").split("/")
        for strip in range(len(parts)):
            candidate = os.path.join(cwd, *parts[strip:])
            if os.path.exists(candidate):
                return candidate
    return None


def is_diff_op_line(line):
    """_isDiffOpLine."""
    if not line:
        return False
    if line[0] == "-":
        return line[:4].rstrip() != "---"
    if line[0] == "+":
        return line[:4].rstrip() != "+++"
    return line[0] in "?!<>"


class DiffWindow(QWidget):
    """diff.xul: the toolbar (Previous, Next, Reveal, Move to Editor and
    the message), the diff in a read-only Diff-lexed editor."""

    revealRequested = Signal(str, int, int, int, int)  # path, anchor line/col, current line/col
    moveToEditorRequested = Signal(str)

    def __init__(self, diff, title="Diff", message=None, cwd=None, parent=None):
        super().__init__(parent)
        from qtedit.editor import CodeEditor
        self.cwd = cwd
        self.setWindowFlag(Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(title)
        self.resize(600, 400)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        toolbar = QToolBar()
        toolbar.setToolTip("Diff Toolbar")
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.actions = {}
        for key, icon, label, tip, shortcut, slot in (
                ("previous", "arrow-up", "Previous", "Go to Previous Diff", "F7", self.jump_to_previous_diff),
                ("next", "arrow-down", "Next", "Go to Next Diff", "F8", self.jump_to_next_diff),
                (None, None, None, None, None, None),
                ("reveal", "file", "Reveal", "Reveal Position in Editor", "F9", self.reveal_position_in_editor),
                ("move", "folder-upload", "Move to Editor", "Move this diff into an editor tab", None,
                 self.move_to_editor)):
            if key is None:
                toolbar.addSeparator()
                continue
            action = QAction(icons.icon(icon), label, self)
            action.setToolTip(tip)
            if shortcut:
                action.setShortcut(QKeySequence(shortcut))
                action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            action.triggered.connect(slot)
            toolbar.addAction(action)
            self.actions[key] = action
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        toolbar.addWidget(spacer)
        self.message_box = QWidget()
        box = QHBoxLayout(self.message_box)
        box.setContentsMargins(0, 0, 4, 0)
        info = QLabel()
        info.setPixmap(icons.icon("info-circle").pixmap(16, 16))
        box.addWidget(info)
        self.message_label = QLabel()
        box.addWidget(self.message_label)
        self._message_action = toolbar.addWidget(self.message_box)
        self.set_message(message)
        layout.addWidget(toolbar)
        self.view = CodeEditor(self)
        self.view.set_komodo_language("Diff")
        self.view.setText(diff)
        self.view.setReadOnly(True)
        self.view.emptyUndoBuffer()
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._context_menu)
        layout.addWidget(self.view, 1)
        close = QAction(self)
        close.setShortcut(QKeySequence(Qt.Key.Key_Escape))
        close.triggered.connect(self.close)
        self.addAction(close)

    def set_message(self, message):
        self.message_label.setText(message or "")
        self._message_action.setVisible(bool(message))

    def _lines(self):
        text = self.view.getText().rstrip("\0")
        return _EOL_RE.split(text)

    def _context_menu(self, pos):
        menu = self.build_context_menu()
        menu.exec(self.view.mapToGlobal(pos))
        menu.deleteLater()

    def build_context_menu(self):
        """diffContextMenu: the view toggles act on the diff itself."""
        from qtedit.editor import INDENT_GUIDES, LINE_NUMBER_MARGIN
        menu = QMenu(self)
        for key, label in (("previous", "Previous Diff"), ("next", "Next Diff"),
                           ("reveal", "Reveal Position In Editor")):
            item = menu.addAction(self.actions[key].icon(), label, self.actions[key].trigger)
            item.setShortcut(self.actions[key].shortcut())
        menu.addSeparator()
        copy = menu.addAction("Copy", self.view.copy)
        copy.setEnabled(self.view.selectionStart() != self.view.selectionEnd())
        menu.addAction("Select All", self.view.selectAll)
        menu.addSeparator()
        v = self.view
        for label, on, set_on in (
                ("View Whitespace", v.viewWS, lambda on: v.setViewWS(1 if on else 0)),
                ("View Indentation Guides", v.indentationGuides,
                 lambda on: v.setIndentationGuides(INDENT_GUIDES if on else 0)),
                ("View Line Numbers", lambda: v.marginWidthN(LINE_NUMBER_MARGIN),
                 v.set_line_numbers_visible),
                ("View EOL Markers", v.viewEOL, v.setViewEOL),
                ("Word Wrap", v.wrapMode, lambda on: v.setWrapMode(1 if on else 0))):
            item = menu.addAction(label)
            item.setCheckable(True)
            item.setChecked(bool(on()))
            item.toggled.connect(set_on)
        # share/sources/diff.js: Share, on the selection or the diff.
        from qtedit import share
        if share.MODULES:
            menu.addSeparator()
            share.add_menu(menu, "Share", lambda: self.view.getSelText() if not self.view.selectionEmpty()
                           else self.view.getText(), lambda: {"title": self.windowTitle(), "language": "diff"},
                           self)
        return menu

    # Jumping ------------------------------------------------------------

    def _select_block(self, lines, line):
        """The contiguous op-line block around `line`, selected and shown."""
        while line > 0 and is_diff_op_line(lines[line]):
            line -= 1
        start = line + 1
        line = start
        while line < len(lines) and is_diff_op_line(lines[line]):
            line += 1
        v = self.view
        v.setAnchor(v.positionFromLine(start))
        v.setCurrentPos(v.positionFromLine(line))
        for ln in (line, start):
            v.ensureVisible(ln)
            v.ensureVisibleEnforcePolicy(ln)

    def jump_to_previous_diff(self):
        v = self.view
        if v.anchor() == 0:
            return
        lines = self._lines()
        line = v.lineFromPosition(v.anchor() - 1)
        while not is_diff_op_line(lines[line]):
            line -= 1
            if line < 0:
                return  # There is no previous diff.
        self._select_block(lines, line)

    def jump_to_next_diff(self):
        v = self.view
        lines = self._lines()
        line = v.lineFromPosition(v.currentPos() + 1)
        while line >= len(lines) or not is_diff_op_line(lines[line]):
            line += 1
            if line >= len(lines):
                return  # There is no next diff.
        self._select_block(lines, line)

    # Reveal and Move ----------------------------------------------------

    def _pos(self, position):
        line = self.view.lineFromPosition(position)
        return line, position - self.view.positionFromLine(line)

    def reveal_position_in_editor(self):
        """revealPositionInEditor: the file and position the caret (or the
        selection) stands for, opened in the main window."""
        lines = self._lines()
        try:
            path, line, col = file_pos_from_diff_pos(lines, *self._pos(self.view.currentPos()))
            anchor_line, anchor_col = line, col
            if self.view.anchor() != self.view.currentPos():
                anchor_path, anchor_line, anchor_col = file_pos_from_diff_pos(
                    lines, *self._pos(self.view.anchor()))
                if anchor_path != path:
                    raise DiffError("the selection spans files")
        except DiffError as exc:
            QMessageBox.warning(self, "Komodo", f"Could not reveal position in editor: {exc}.")
            return
        resolved = resolve_path(path, self.cwd)
        if resolved is None:
            QMessageBox.warning(self, "Komodo",
                                f"Could not reveal position in editor: could not find '{path}'.")
            return
        self.revealRequested.emit(resolved, anchor_line, anchor_col, line, col)

    def move_to_editor(self):
        self.moveToEditorRequested.emit("\n".join(self._lines()))
        self.close()


COMPARE_MRU = {"first": "compare_files_first", "second": "compare_files_second"}
COMPARE_MRU_SIZE = 5  # maxmru: 5


def _mru_add(prefs, pref_name, path):
    items = [p for p in (prefs.get(pref_name) or []) if p != path]
    prefs.set(pref_name, [path] + items[:COMPARE_MRU_SIZE - 1])


class CompareDialog(QDialog):
    """dialogs/compare.xul: two paths (with their MRUs and Browse...),
    Compare Files enabled once both are given."""

    def __init__(self, current_path=None, cwd=None, prefs=None, parent=None):
        super().__init__(parent)
        if prefs is None:
            from qtedit.prefs import get_global_prefs
            prefs = get_global_prefs()
        self.prefs = prefs
        self.cwd = cwd
        self.setWindowTitle("Compare Two Files")
        self.setMinimumWidth(self.fontMetrics().horizontalAdvance("M") * 45)  # min-width: 45em
        outer = QHBoxLayout(self)
        icon = QLabel()
        icon.setPixmap(self.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxQuestion).pixmap(32, 32))
        outer.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        column = QVBoxLayout()
        outer.addLayout(column, 1)
        for text in ("Please choose two files that you wish to compare.",
                     "Note that if the two files are very large or very different, then comparing them "
                     "may take a few seconds."):
            label = QLabel(text)
            label.setWordWrap(True)
            column.addWidget(label)
        self.edits = {}
        for which, text in (("first", "First file:"), ("second", "Second file:")):
            row = QHBoxLayout()
            label = QLabel(text)
            label.setMinimumWidth(60)
            row.addWidget(label)
            edit = QLineEdit()
            completer = QCompleter(list(prefs.get(COMPARE_MRU[which]) or []), edit)
            completer.setFilterMode(Qt.MatchFlag.MatchContains)
            edit.setCompleter(completer)
            edit.textChanged.connect(self.update_ok)
            row.addWidget(edit, 1)
            browse = QPushButton("Browse...")
            browse.clicked.connect(lambda _c=False, w=which: self.choose(w))
            row.addWidget(browse)
            column.addLayout(row)
            self.edits[which] = edit
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText("&Compare Files")
        for button in self.buttons.buttons():
            button.setIcon(QIcon())
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        column.addWidget(self.buttons)
        # OnLoad: the current file first, else the MRUs.
        if current_path:
            self.edits["first"].setText(current_path)
            self.edits["second"].setFocus()
        else:
            for which, edit in self.edits.items():
                edit.setText((prefs.get(COMPARE_MRU[which]) or [""])[0])
            self.edits["first"].setFocus()
        self.update_ok()

    def paths(self):
        result = []
        for which in ("first", "second"):
            path = os.path.expanduser(self.edits[which].text().strip())
            if path and not os.path.isabs(path) and self.cwd:
                path = os.path.join(self.cwd, path)
            result.append(path)
        return result

    def update_ok(self):
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(
            all(e.text().strip() for e in self.edits.values()))

    def choose(self, which):
        start = os.path.dirname(self.edits[which].text())
        if not os.path.isdir(start):
            start = self.prefs.get(f"compare.choose.{which}", "") or ""
        path, _ = QFileDialog.getOpenFileName(self, f"Please select the {which} file:", start)
        if path:
            self.prefs.set(f"compare.choose.{which}", os.path.dirname(path))
            self.edits[which].setText(path)

    def accept(self):
        """OK: both must exist; they go into the MRUs."""
        for which, path in zip(("first", "second"), self.paths()):
            if not os.path.exists(path):
                QMessageBox.warning(self, "Komodo", f"There is no file at {path}.  Please enter another path.")
                self.edits[which].setFocus()
                return
        for which, path in zip(("first", "second"), self.paths()):
            _mru_add(self.prefs, COMPARE_MRU[which], path)
        super().accept()


def show_diffs(path1, path2, parent=None):
    """ko.fileutils.showDiffs: the diff window, or a note when the files
    don't differ. Returns the window (None if there was none)."""
    try:
        diff, warning = diff_files(path1, path2)
    except OSError as exc:
        QMessageBox.warning(parent, "Komodo", f"Error calculating differences: {exc}")
        return None
    if not diff:
        text = f"There are no differences between '{path1}' and '{path2}'"
        if warning:
            text = ("The line endings in the files are different, but there are no other differences "
                    "between the files.")
        QMessageBox.information(parent, "Komodo", text)
        return None
    title = f"Comparing files: '{os.path.basename(path1)}' and '{os.path.basename(path2)}'"
    window = DiffWindow(diff, title, warning, parent=parent)
    window.show()
    return window

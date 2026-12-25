"""Track Changes, src/modules/trackchanges (content/trackchanges.js,
tracker.js, margin.js, dialog.js and components/koChangeTracker.py) for
qtedit.

A 6px editor margin (Scintilla margin 2, ISciMoz MARGIN_TRACKING) marks
the lines of an unsaved buffer that differ from the file on disk: new
lines in @scc-new, changed ones in @scc-modified, deletions in
@scc-deleted. Clicking a mark shows the change as a diff hunk with a
Revert Changes button; Track Changes: Move to the Next/Previous Change
go from change to change. Preferences > Editor > Smart Editing turns it
off (trackchanges_enabled).

As in Komodo Edit, only the file on disk is compared against: source
code control tracking was Komodo IDE's.
"""
import difflib
import html
import logging
import os
import re
import threading

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QMenu, QPushButton, QTextBrowser, QToolTip,
                               QVBoxLayout, QWidget)

log = logging.getLogger("trackchanges")

PREF = "trackchanges_enabled"
DELAY = 500  # msec, CHANGE_TRACKER_TIMEOUT_DELAY
MARGIN = 2  # ISciMoz MARGIN_TRACKING
MARGIN_WIDTH = 6  # pixels
SC_MARK_LEFTRECT = 27
SC_MARGIN_SYMBOL = 0
SC_MOD_INSERTTEXT = 0x1
SC_MOD_DELETETEXT = 0x2

# Marker numbers that collide with no other margin's.
MARKER_INSERTION = 22
MARKER_DELETION = 23
MARKER_REPLACEMENT = 24
MARKER_MASK = (1 << MARKER_INSERTION) | (1 << MARKER_DELETION) | (1 << MARKER_REPLACEMENT)

# koIChangeTracker
CHANGES_NONE = 0
CHANGES_INSERT = 1
CHANGES_DELETE = 2
CHANGES_REPLACE = 3

TOOLTIP = "Click on the changebar for details."
NEXT_LABEL = "Track Changes: Move to the Next Change in the Document"
PREVIOUS_LABEL = "Track Changes: Move to the Previous Change in the Document"

_EOL_RE = re.compile(r"\r\n|\r|\n")
_EOL_STRINGS = {0: "\r\n", 1: "\r", 2: "\n"}

_addon = None
_trackers = {}  # CodeEditor -> ChangeTracker


def split_lines(text):
    """The lines of a text, as Scintilla numbers them (only CR, LF and
    CRLF end one), without the empty line Scintilla has after a final
    EOL: koChangeTracker compared lines with their EOLs, so a line added
    at the end is an insertion."""
    if not text:
        return []
    lines = _EOL_RE.split(text)
    if lines[-1] == "":
        lines.pop()
    return lines


def ends_with_eol(text):
    return text.endswith(("\n", "\r"))


# -- the addon -----------------------------------------------------------------

def activate(addon):
    global _addon
    _addon = addon
    addon.register_pref_default(PREF, True)
    # pref-editsmart-overlay.xul
    addon.register_pref_overlay("editsmart", {
        "tag": "groupbox",
        "attrs": {"id": "trackchanges_groupbox"},
        "children": [
            {"tag": "caption", "attrs": {"label": "Track Changes"}},
            {"tag": "checkbox", "attrs": {
                "id": PREF, "label": "Enable Change Tracking in the editor margin",
                "pref": "true", "preftype": "boolean", "prefdefault": "true"}},
        ],
    }, before="highlightvariable_groupbox")
    addon.register_command("trackchanges_nextChange", lambda: _move(1), label=NEXT_LABEL)
    addon.register_command("trackchanges_previousChange", lambda: _move(-1), label=PREVIOUS_LABEL)
    addon.on("view_opened", lambda window, editor: attach(editor))
    addon.on("view_closed", lambda window, editor: detach(editor))
    addon.on("file_saved", lambda window, editor, path: _saved(editor))
    addon.connect(addon.prefs.changed, _pref_changed)
    # Views opened before the add-on started (ko.changeTracker.init).
    for window in addon.windows():
        for editor in _code_editors(window):
            attach(editor)


def deactivate(addon):
    global _addon
    for editor in list(_trackers):
        detach(editor)
    _addon = None


def _code_editors(window):
    tabs = getattr(window, "tabs", None)
    if tabs is None:
        return []
    return [w for w in (tabs.widget(i) for i in range(tabs.count()))
            if hasattr(w, "markerDefine") and hasattr(w, "current_text")]


def enabled():
    return _addon is not None and bool(_addon.prefs.get(PREF, True))


def attach(editor):
    if editor in _trackers or not hasattr(editor, "markerDefine") or not hasattr(editor, "current_text"):
        return None
    tracker = ChangeTracker(editor)
    _trackers[editor] = tracker
    if tracker.enabled:
        tracker.update_with_delay()
    return tracker


def detach(editor):
    tracker = _trackers.pop(editor, None)
    if tracker is not None:
        tracker.close()


def tracker_for(editor):
    return _trackers.get(editor)


def _forget(editor):
    tracker = _trackers.pop(editor, None)
    if tracker is not None:
        tracker.close(editor_gone=True)


def _saved(editor):
    tracker = _trackers.get(editor)
    if tracker is not None and tracker.enabled:
        tracker.update_with_delay()


def _pref_changed(name):
    if name != PREF:
        return
    on = enabled()
    for tracker in list(_trackers.values()):
        tracker.set_enabled(on)


def _move(direction):
    editor = _addon.editor() if _addon is not None else None
    tracker = _trackers.get(editor)
    if tracker is not None and tracker.enabled:
        if direction > 0:
            tracker.move_to_next_change()
        else:
            tracker.move_to_previous_change()


def interface_colors():
    """The scc colors of the interface scheme, as margin.js took them."""
    try:
        from qtedit.skin.css import load_colors
        colors = load_colors()
    except Exception:
        colors = {}
    return {
        "new": colors.get("scc-new", "#cddc39"),
        "modified": colors.get("scc-modified", "#03a9f4"),
        "deleted": colors.get("scc-deleted", "#f44336"),
        "foreground": colors.get("foreground", "#000000"),
        "background": colors.get("background", "#ffffff"),
        "border": colors.get("border", "#808080"),
    }


# -- reading the file on disk --------------------------------------------------

class _Loader(QObject):
    """Reads remote files off the GUI thread (getDiskChangesAsync)."""

    loaded = Signal(object, object)  # key, text or None


_cache = {}  # editor -> (key, lines)


def _disk_key(editor):
    return (editor.filepath, getattr(editor, "disk_md5", None))


def _read(path):
    from qtedit import eol
    return eol.read_text(path)


# -- one view's tracker ---------------------------------------------------------

class ChangeTracker(QObject):
    """tracker.js ChangeTracker with margin.js's MarginController and
    koChangeTracker's diff bookkeeping."""

    def __init__(self, editor):
        # A child of the editor: editor.destroyed (_forget) is emitted
        # before Qt deletes the children, so the timer is still there.
        # Without a parent, Python's teardown deleted the tracker first.
        super().__init__(editor)
        self.editor = editor
        self.enabled = enabled()
        self.reference_lines = None
        self.reference_final_eol = True
        self._loading = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(DELAY)
        self._timer.timeout.connect(self.update)
        self._loader = _Loader()
        self._loader.loaded.connect(self._loaded)
        self._handles = []
        self.clear_tracking_data()
        self._handles.append(_addon.connect(editor.modified, self._on_modified))
        self._handles.append(_addon.connect(editor.marginClicked, self._on_margin_clicked))
        self._handles.append(_addon.connect(editor.destroyed, lambda *_a, e=editor: _forget(e)))
        editor.viewport().installEventFilter(self)
        self._popup = None
        if self.enabled:
            self.changes_on()

    # Lifetime ---------------------------------------------------------------

    def close(self, editor_gone=False):
        self._timer.stop()
        for handle in self._handles:
            if _addon is not None:
                _addon.disconnect(handle)
        self._handles = []
        if not editor_gone:
            try:
                self.editor.viewport().removeEventFilter(self)
                if self.enabled:
                    self.changes_off()
            except RuntimeError:
                pass  # the editor is gone already
        if self._popup is not None:
            self._popup.close()
        _cache.pop(self.editor, None)
        self.editor = None

    def set_enabled(self, on):
        if on == self.enabled:
            return
        self.enabled = on
        if on:
            self.changes_on()
            self.update()
        else:
            self._timer.stop()
            self.changes_off()

    # The margin (margin.js) ---------------------------------------------------

    def changes_on(self):
        ed = self.editor
        colors = interface_colors()
        for marker, key in ((MARKER_INSERTION, "new"), (MARKER_DELETION, "deleted"),
                            (MARKER_REPLACEMENT, "modified")):
            ed.markerDefine(marker, SC_MARK_LEFTRECT)
            ed.markerSetBack(marker, QColor(colors[key]))
        ed.setMarginTypeN(MARGIN, SC_MARGIN_SYMBOL)
        # Respect what someone else put in this margin.
        ed.setMarginMaskN(MARGIN, ed.marginMaskN(MARGIN) | MARKER_MASK)
        ed.setMarginWidthN(MARGIN, MARGIN_WIDTH)
        ed.setMarginSensitiveN(MARGIN, True)

    def changes_off(self):
        self.clear_markers()
        self.editor.setMarginWidthN(MARGIN, 0)

    def clear_markers(self):
        for marker in (MARKER_INSERTION, MARKER_DELETION, MARKER_REPLACEMENT):
            self.editor.markerDeleteAll(marker)

    def change_type_at_line(self, line):
        mask = self.editor.markerGet(line) & MARKER_MASK
        if mask & (1 << MARKER_INSERTION):
            return CHANGES_INSERT
        if mask & (1 << MARKER_DELETION):
            return CHANGES_DELETE
        if mask & (1 << MARKER_REPLACEMENT):
            return CHANGES_REPLACE
        return CHANGES_NONE

    def is_line_changed(self, line):
        return self.change_type_at_line(line) != CHANGES_NONE

    def mark_changes(self, deletions, insertions, replacements):
        """deletions: line numbers; insertions and replacements: [first,
        end) ranges."""
        ed = self.editor
        self.clear_markers()
        for line in deletions:
            ed.markerAdd(line, MARKER_DELETION)
        for first, end in insertions:
            for line in range(first, end):
                ed.markerAdd(line, MARKER_INSERTION)
        for first, end in replacements:
            for line in range(first, end):
                ed.markerAdd(line, MARKER_REPLACEMENT)

    # Updating (tracker.js update, koChangeTracker) -----------------------------

    def _on_modified(self, mod_type, *_rest):
        if self.enabled and mod_type & (SC_MOD_INSERTTEXT | SC_MOD_DELETETEXT):
            self.update_with_delay()

    def update_with_delay(self):
        self._timer.start()

    def update(self):
        if not self.enabled or self.editor is None:
            return
        ed = self.editor
        if not ed.filepath:
            return  # no file to compare with
        if not ed.modify():
            self.notify_changes([])
            return
        key = _disk_key(ed)
        cached = _cache.get(ed)
        if cached is not None and cached[0] == key:
            self._diff(cached[1], cached[2])
            return
        from qtedit import remotefiles
        if remotefiles.is_remote(ed.filepath):
            if self._loading != key:
                self._loading = key
                path, loader = ed.filepath, self._loader

                def read():
                    try:
                        text = _read(path)
                    except Exception as exc:
                        log.info("Could not read %s: %s", path, exc)
                        text = None
                    loader.loaded.emit(key, text)
                threading.Thread(target=read, name="trackchanges on-disk changes", daemon=True).start()
            return
        try:
            text = _read(ed.filepath)
        except OSError as exc:
            log.info("Could not read %s: %s", ed.filepath, exc)
            self.notify_changes([])
            return
        self._loaded(key, text)

    def _loaded(self, key, text):
        if self.editor is None:
            return
        self._loading = None
        if text is None:
            return
        lines = split_lines(text)
        _cache[self.editor] = (key, lines, ends_with_eol(text))
        if key == _disk_key(self.editor) and self.editor.modify():
            self._diff(lines, ends_with_eol(text))

    def _diff(self, ondisk_lines, final_eol=True):
        inmemory = split_lines(self.editor.current_text())
        matcher = difflib.SequenceMatcher(a=ondisk_lines, b=inmemory, autojunk=False)
        self.reference_lines = ondisk_lines
        self.reference_final_eol = final_eol
        self.notify_changes(matcher.get_opcodes())

    def clear_tracking_data(self):
        self.first_interesting_line = {}  # line -> first line (insert and change)
        self.last_insertions = {}  # first line -> end line
        self.last_modifications = {}  # first line -> end line
        self.deleted_text_line_range = {}  # first line (new) -> [first, end) (old)
        self.changed_text_line_range = {}  # like deleted_text_line_range
        self.inserted_old_line_range = {}  # first line -> old line range (insert only)
        self.deleted_at = {}  # marked line -> where the deleted lines were (after the end: line count)

    def notify_changes(self, opcodes):
        self.clear_tracking_data()
        line_count = self.editor.lineCount()
        for tag, i1, i2, j1, j2 in opcodes:
            if tag == "replace":
                self.last_modifications[j1] = j2
                self.changed_text_line_range[j1] = [i1, i2]
                for line in range(j1, j2):
                    self.first_interesting_line[line] = j1
            elif tag == "delete":
                marked = j1 - 1 if j1 == line_count else j1
                self.deleted_text_line_range[marked] = [i1, i2]
                self.deleted_at[marked] = j1
            elif tag == "insert":
                self.last_insertions[j1] = j2
                for line in range(j1, j2):
                    self.first_interesting_line[line] = j1
                self.inserted_old_line_range[j1] = [i1, i2]
        self.mark_changes(list(self.deleted_text_line_range),
                          list(self.last_insertions.items()),
                          list(self.last_modifications.items()))

    def old_and_new_lines(self, line, change_type):
        """koChangeTracker.getOldAndNewLines: (old range, new range, old
        lines, new lines) of the change at a line, or None."""
        if change_type == CHANGES_DELETE:
            first = line
        else:
            first = self.first_interesting_line.get(line)
            if first is None:
                return None
        old_range = None
        old_lines = []
        new_lines = []
        at = self.deleted_at.get(first, first) if change_type == CHANGES_DELETE else first
        new_range = [at, at]
        if change_type != CHANGES_INSERT:
            ranges = (self.changed_text_line_range if change_type == CHANGES_REPLACE
                      else self.deleted_text_line_range)
            if first not in ranges:
                return None
            old_range = ranges[first]
            old_lines = list((self.reference_lines or [])[old_range[0]:old_range[1]])
        if change_type != CHANGES_DELETE:
            ends = self.last_modifications if change_type == CHANGES_REPLACE else self.last_insertions
            if first not in ends:
                return None
            if old_range is None:
                old_range = self.inserted_old_line_range[first]
            new_range = [first, ends[first]]
            ed = self.editor
            start = ed.positionFromLine(new_range[0])
            end = ed.lineEndPosition(new_range[1] - 1)
            text = ed.textRange(start, end) if start < end else ""
            new_lines = split_lines(text) if text else [""] * (new_range[1] - new_range[0])
        return old_range, new_range, old_lines, new_lines

    def revert(self, line):
        """dialog.js undoTextFunc: put the old lines back in place of the
        new ones, as one undo step."""
        change_type = self.change_type_at_line(line)
        change = self.old_and_new_lines(line, change_type) if change_type else None
        if change is None:
            return False
        (i1, i2), (j1, j2), old_lines, _new_lines = change
        ed = self.editor
        eol = _EOL_STRINGS.get(ed.eOLMode(), "\n")
        # Whether the old lines end the file on disk, and with an EOL.
        old_eol = eol if (i2 < len(self.reference_lines or []) or self.reference_final_eol) else ""
        count = ed.lineCount()
        if j2 < len(split_lines(ed.current_text())):
            # Whole lines, each with its EOL.
            start, end = ed.positionFromLine(j1), ed.positionFromLine(j2)
            text = "".join(old + eol for old in old_lines)
        elif j1 < count:
            # The end of the buffer becomes the end of the file on disk.
            end = ed.length()
            if old_lines or old_eol or j1 == 0:
                start, text = ed.positionFromLine(j1), eol.join(old_lines) + (old_eol if old_lines else "")
            else:
                start, text = ed.lineEndPosition(j1 - 1), ""
        else:
            # Lines that went after the last one.
            start = end = ed.length()
            text = eol + eol.join(old_lines) + old_eol
        ed.beginUndoAction()
        try:
            ed.setTargetRange(start, end)
            ed.replaceTarget(text)
        finally:
            ed.endUndoAction()
        self.update()
        return True

    # Moving (margin.js moveToNextChange/moveToPreviousChange) -----------------

    def move_to_next_change(self):
        ed = self.editor
        line = ed.lineFromPosition(ed.currentPos())
        found = ed.markerNext(line + 1, MARKER_MASK)
        # Skip the lines of the same change.
        while found > 0 and found == line + 1:
            line = found
            found = ed.markerNext(found + 1, MARKER_MASK)
        if found != -1:
            self._go_to_line(found)

    def move_to_previous_change(self):
        ed = self.editor
        line = ed.lineFromPosition(ed.currentPos())
        found = ed.markerPrevious(line - 1, MARKER_MASK) if line > 0 else -1
        while found >= 0 and found == line - 1:
            line = found
            found = ed.markerPrevious(found - 1, MARKER_MASK) if found > 0 else -1
        if found != -1:
            self._go_to_line(found)

    def _go_to_line(self, line):
        ed = self.editor
        ed.gotoPos(ed.positionFromLine(line))
        # view.verticallyAlignCaret("onethird")
        visible = ed.visibleFromDocLine(line)
        ed.setFirstVisibleLine(max(0, visible - ed.linesOnScreen() // 3))
        ed.chooseCaretX()

    # Margin clicks and tooltips ----------------------------------------------

    def _on_margin_clicked(self, position, _modifiers, margin):
        if margin != MARGIN or not self.enabled:
            return
        self.show_changes(self.editor.lineFromPosition(position))

    def _margin_x(self):
        ed = self.editor
        left = sum(ed.marginWidthN(m) for m in range(MARGIN)) + ed.marginLeft()
        return left, left + ed.marginWidthN(MARGIN)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.ToolTip and self.enabled and self.editor is not None:
            left, right = self._margin_x()
            pos = event.pos()
            if left <= pos.x() < right:
                ed = self.editor
                visible = ed.firstVisibleLine() + pos.y() // max(1, ed.textHeight(0))
                line = ed.docLineFromVisible(visible)
                if self.is_line_changed(line) and (self._popup is None or not self._popup.isVisible()):
                    QToolTip.showText(event.globalPos(), TOOLTIP, obj)
                    return True
        return False

    def show_changes(self, line):
        """dialog.js showChanges: the change as a diff hunk in a panel,
        with Revert Changes."""
        change_type = self.change_type_at_line(line)
        if not change_type:
            return None
        change = self.old_and_new_lines(line, change_type)
        if change is None:
            return None
        old_range, new_range, old_lines, new_lines = change
        if not old_lines and not new_lines:
            return None
        if self._popup is not None:
            self._popup.close()
        self._popup = ChangesPanel(self, line, old_range, new_range, old_lines, new_lines)
        self._popup.move(QCursor.pos())
        self._popup.show()
        self._popup.revert_button.setFocus()
        return self._popup

    def patch(self, line):
        """getFormattedPatch: the change at a line as a unified diff."""
        change_type = self.change_type_at_line(line)
        change = self.old_and_new_lines(line, change_type) if change_type else None
        if change is None:
            return ""
        old_range, new_range, old_lines, new_lines = change
        path = self.editor.filepath or ""
        name = os.path.basename(path)
        lines = [f"Index: {path}", f"--- a/{name}", f"+++ b/{name}", hunk_header(old_range, new_range)]
        lines += ["-" + s for s in old_lines] + ["+" + s for s in new_lines]
        return "\n".join(lines) + "\n"


def hunk_header(old_range, new_range):
    return "@@ -%d,%d +%d,%d @@" % (old_range[0] + 1, old_range[1] - old_range[0],
                                    new_range[0] + 1, new_range[1] - new_range[0])


class ChangesPanel(QFrame):
    """#changeTracker_panel: the hunk in the editor's font, old lines in
    @scc-deleted and new ones in @scc-new, and Revert Changes."""

    def __init__(self, tracker, line, old_range, new_range, old_lines, new_lines):
        super().__init__(tracker.editor, Qt.WindowType.Popup)
        self.setObjectName("changeTracker_panel")
        self.tracker = tracker
        self.line = line
        colors = interface_colors()
        self.setStyleSheet(
            f"QFrame#changeTracker_panel {{ background: {colors['background']};"
            f" border: 1px solid {colors['border']}; border-radius: 4px; }}"
            f" QTextBrowser {{ background: transparent; border: 0; color: {colors['foreground']}; }}")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        self.browser = QTextBrowser()
        self.browser.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        font = QFont(_editor_font(tracker.editor))
        font.setStyleHint(QFont.StyleHint.Monospace)
        self.browser.document().setDefaultFont(font)

        def block(lines, prefix, color):
            text = "\n".join(prefix + line for line in lines)
            return f'<pre style="color: {color}; margin: 4px 0 0 0;">{html.escape(text)}</pre>'
        self.html = (f'<pre style="margin: 0;">{html.escape(hunk_header(old_range, new_range))}</pre>'
                     + (block(old_lines, "-", colors["deleted"]) if old_lines else "")
                     + (block(new_lines, "+", colors["new"]) if new_lines else ""))
        self.browser.setHtml(self.html)
        layout.addWidget(self.browser)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.revert_button = QPushButton("Revert Changes")
        self.revert_button.clicked.connect(self.revert)
        buttons.addWidget(self.revert_button)
        # share/sources/trackchanges.js: Share, on the changeset.
        from qtedit import share
        self.share_button = None
        if share.MODULES:
            self.share_button = QPushButton("Share")
            self.share_button.setToolTip("Share Changeset ..")
            share_menu = QMenu(self.share_button)
            basename = os.path.basename(tracker.editor.filepath or "")
            for label, run in share.menu_items(lambda: tracker.patch(line),
                                               {"title": f"Changeset of {basename}", "language": "diff"},
                                               tracker.editor.window()):
                share_menu.addAction(label, lambda r=run: (self.close(), r()))
            self.share_button.setMenu(share_menu)
            buttons.addWidget(self.share_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.browser.document().setTextWidth(500)
        height = min(400, int(self.browser.document().size().height()) + 10)
        self.browser.setFixedSize(500, height)

    def revert(self):
        self.close()
        self.tracker.revert(self.line)
        QWidget.setFocus(self.tracker.editor)  # CodeEditor.setFocus is SCI_SETFOCUS


def _editor_font(editor):
    face = editor.styleFont(32)
    font = QFont(face or "monospace")
    size = editor.styleSize(32)
    if size > 0:
        font.setPointSize(size)
    return font

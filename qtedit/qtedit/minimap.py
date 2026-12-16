"""View > Show/Hide Minimap (bindings/views-minimap.p.xml).

A second Scintilla view of the editor's document (SCI_SETDOCPOINTER, so
text, styling and fold levels are shared), zoomed out, without margins
or caret. The editor's visible lines show as the minimap's selection;
clicking or dragging scrolls the editor there. The minimap sits at the
editor's right (global.css: #komodo_main minimap, 200px with a 1px
border), inside a viewport margin of the editor.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame
from pyside6_scintilla import Scintilla, ScintillaEdit, colour_from_scintilla

DEFAULT_ZOOM = -7  # viewManager.DEFAULT_MINIMAP_ZOOM
WIDTH = 200
BORDER = 1
BORDER_COLOR = "#303036"
PREF = "editShowMinimap"
ZOOM_PREF = "minimap.zoom"
_STYLE_MAX = 255
_MARGIN_MAX = 4


class Minimap(ScintillaEdit):

    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setDocPointer(editor.docPointer())
        self.copy_styles()
        self.setReadOnly(True)
        self.setVScrollBar(False)
        self.setHScrollBar(False)
        for margin in range(_MARGIN_MAX + 1):
            self.setMarginWidthN(margin, 0)
        self.setSelEOLFilled(True)
        self.setCaretStyle(Scintilla.CaretStyle.Invisible)
        self.setCaretLineVisible(False)
        self.setXCaretPolicy(0, 0)
        self.setYCaretPolicy(0, 0)
        self.setZoom(DEFAULT_ZOOM)
        self.border = QFrame(editor)
        self.border.setStyleSheet(f"background: {BORDER_COLOR};")
        self._dragging = False
        editor.updateUi.connect(lambda _updated: self.sync_from_editor())
        self._viewport = editor.viewport()
        self._viewport.installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj is self._viewport and event.type() == event.Type.Resize and not self.isHidden():
            self.place()
        return False

    def copy_styles(self):
        """The editor's styles (Scintilla keeps them per view)."""
        ed = self.editor
        for style in range(_STYLE_MAX + 1):
            self.styleSetFore(style, ed.styleFore(style))
            self.styleSetBack(style, ed.styleBack(style))
            self.styleSetBold(style, ed.styleBold(style))
            self.styleSetItalic(style, ed.styleItalic(style))
            self.styleSetSize(style, ed.styleSize(style))
            self.styleSetFont(style, ed.styleFont(style).rstrip("\0"))
        from qtedit import schemes
        sel_back = schemes.current(ed.prefs).color("selBack", 0x4C4444)
        self.setSelBack(True, colour_from_scintilla(sel_back))
        # Never focused: the editor's region shows as the inactive selection.
        self.setElementColour(Scintilla.Element.SelectionInactiveBack, colour_from_scintilla(sel_back))
        # Komodo's minimap keeps the editor's line spacing.
        self.setExtraAscent(ed.extraAscent())
        self.setExtraDescent(ed.extraDescent())

    # Layout ---------------------------------------------------------------

    def place(self):
        """Right of the editor's text area, left of its scrollbar."""
        ed = self.editor
        viewport = ed.viewport().geometry()
        self.border.setGeometry(viewport.right() + 1, viewport.top(), BORDER, viewport.height())
        self.setGeometry(viewport.right() + 1 + BORDER, viewport.top(), WIDTH, viewport.height())
        self.border.show()
        self.show()

    # Syncing (syncMinimapFromBuffer) ---------------------------------------

    def sync_from_editor(self):
        if not self.isVisible():
            return
        self.sync_folds()
        self.sync_first_visible_line()
        self.sync_selection()

    def sync_folds(self):
        """updateFoldLevelsFromEditor: contract what the editor contracts."""
        ed = self.editor
        if ed.allLinesVisible() and self.allLinesVisible():
            return
        if bool(ed.foldExpanded(0)) != bool(self.foldExpanded(0)):
            self.toggleFold(0)
        v, m = 0, 0
        while True:
            if v == -1:
                while m != -1:
                    self.toggleFold(m)
                    m = self.contractedFoldNext(m + 1)
                break
            if m == -1:
                while v != -1:
                    self.toggleFold(v)
                    v = ed.contractedFoldNext(v + 1)
                break
            if v < m:
                self.toggleFold(v)
                v = ed.contractedFoldNext(v + 1)
            elif v > m:
                self.toggleFold(m)
                m = self.contractedFoldNext(m + 1)
            else:
                v = ed.contractedFoldNext(v + 1)
                m = self.contractedFoldNext(m + 1)

    def editor_boundaries(self):
        """getEditorViewBoundaries: the first and last document lines on screen."""
        ed = self.editor
        first = ed.docLineFromVisible(ed.firstVisibleLine())
        last = ed.docLineFromVisible(ed.firstVisibleLine() + ed.linesOnScreen() - 1)
        return first, min(last, ed.lineCount() - 1)

    def sync_selection(self):
        """updateSelectionFromEditor: the editor's visible lines selected."""
        ed = self.editor
        first, last = self.editor_boundaries()
        start = ed.positionFromLine(first)
        end = ed.positionFromLine(min(last + 1, ed.lineCount()))
        if end < 0:
            end = ed.length()
        if self.selectionStart() != start or self.selectionEnd() != end:
            self.setSel(start, end)

    def new_first_visible_line(self):
        """getNewFirstVisibleLineFromEditor: the same share of the way down."""
        ed = self.editor
        visible = ed.visibleFromDocLine(ed.lineCount())
        if visible <= ed.linesOnScreen():
            return -1
        last_top = visible - ed.linesOnScreen()
        own_last_top = self.visibleFromDocLine(self.lineCount()) - self.linesOnScreen()
        return max(0, round(own_last_top * ed.firstVisibleLine() / last_top))

    def sync_first_visible_line(self):
        line = self.new_first_visible_line()
        self.setFirstVisibleLine(line if line != -1 else 0)

    # Mouse (handleButtonClick) ----------------------------------------------

    def _line_at(self, event):
        pos = self.positionFromPoint(int(event.position().x()), int(event.position().y()))
        return self.lineFromPosition(pos)

    def scroll_editor_to(self, line, dragging=False):
        ed = self.editor
        target = ed.visibleFromDocLine(line)
        before = round(ed.linesOnScreen() / 2)
        if dragging:
            first = ed.firstVisibleLine() + (line - (ed.firstVisibleLine() + before))
        else:
            first = max(target - before, 0)
        ed.setFirstVisibleLine(max(first, 0))
        self.sync_from_editor()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self.scroll_editor_to(self._line_at(event))
        event.accept()

    def mouseMoveEvent(self, event):
        if self._dragging and event.buttons() & Qt.MouseButton.LeftButton:
            self.scroll_editor_to(self._line_at(event), dragging=True)
        event.accept()

    def mouseReleaseEvent(self, event):
        self._dragging = False
        event.accept()

    def mouseDoubleClickEvent(self, event):
        event.accept()

    def wheelEvent(self, event):
        """Ctrl+wheel zooms the minimap; a plain wheel scrolls the editor."""
        steps = event.angleDelta().y() // 120
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.setZoom(self.zoom() + (1 if steps > 0 else -1))
        elif steps:
            self.editor.lineScroll(0, -3 * steps)
        event.accept()

    def contextMenuEvent(self, event):
        event.accept()  # Linux Komodo has no minimap context menu


def set_visible(editor, visible):
    """editShowMinimap for one view: make or drop its minimap."""
    minimap = getattr(editor, "minimap", None)
    if visible and minimap is None:
        editor.minimap = minimap = Minimap(editor)
    if minimap is None:
        return
    if visible:
        editor.setViewportMargins(0, 0, WIDTH + BORDER, 0)
        minimap.place()
        minimap.sync_from_editor()
    else:
        editor.setViewportMargins(0, 0, 0, 0)
        minimap.hide()
        minimap.border.hide()


def is_visible(editor):
    minimap = getattr(editor, "minimap", None)
    return minimap is not None and not minimap.isHidden()

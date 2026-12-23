"""Komodo's editor commands that are keys (cmd_left, cmd_home,
cmd_lineDuplicateDown, cmd_killLine, ...) and how a keybinding scheme's
single keystrokes reach them.

The command bodies follow Komodo 12.10:

- src/SciMoz/koScintillaController.p.py: the command_map of commands that
  are one Scintilla call, and the _do_cmd_* motion and editing commands
- src/editor/koLanguageCommandHandler.p.py: the newline variants, the
  Emacs transient mark and region commands, openLine, splitLine,
  deleteBlankLines, indent_always and dedent_always
- src/chrome/komodo/content/bindings/views-buffer.p.xml: the transient
  mark ring

In Komodo the scintilla widget has no key map of its own: every key goes
through the scheme. qtedit keeps Scintilla's built-in keys and the
editor's own Return, Backspace and Escape handling, and lets the scheme
win where it binds a single keystroke to an editor command that is not
already what the key does (dispatch_command): Emacs' Ctrl+N, Ctrl+E,
Alt+B, Ctrl+K, or a key the user bound in the Key Bindings panel.
Editor commands bound to a chord (Ctrl+X Ctrl+X) are window shortcuts.
"""
import re

from PySide6.QtGui import QGuiApplication
from pyside6_scintilla import Scintilla

from qtedit import editor_commands, indentation
from qtedit.key_prefs import event_to_label

# koScintillaController.command_map and the _do_cmd_* commands that are
# one Scintilla call: {Komodo command: ScintillaEdit method}.
SIMPLE = {
    "cmd_left": "charLeft", "cmd_right": "charRight",
    "cmd_linePrevious": "lineUp", "cmd_lineNext": "lineDown",
    "cmd_wordLeft": "wordLeft", "cmd_wordRight": "wordRight",
    "cmd_wordLeftEnd": "wordLeftEnd", "cmd_wordRightEnd": "wordRightEnd",
    "cmd_endOfWord": "wordRightEnd", "cmd_endOfWordExtend": "wordRightEndExtend",
    "cmd_beginningOfWord": "wordLeftEnd", "cmd_beginningOfWordExtend": "wordLeftEndExtend",
    "cmd_selectWordLeft": "wordLeftExtend", "cmd_selectWordRight": "wordRightExtend",
    "cmd_end": "lineEndWrap", "cmd_homeAbsolute": "home",
    "cmd_selectHome": "vCHomeWrapExtend", "cmd_selectEnd": "lineEndWrapExtend",
    "cmd_selectCharPrevious": "charLeftExtend", "cmd_selectCharNext": "charRightExtend",
    "cmd_pageUp": "pageUp", "cmd_pageDown": "pageDown",
    "cmd_selectPageUp": "pageUpExtend", "cmd_selectPageDown": "pageDownExtend",
    "cmd_selectLinePrevious": "lineUpExtend", "cmd_selectLineNext": "lineDownExtend",
    "cmd_selectRectCharPrevious": "charLeftRectExtend", "cmd_selectRectCharNext": "charRightRectExtend",
    "cmd_selectRectLinePrevious": "lineUpRectExtend", "cmd_selectRectLineNext": "lineDownRectExtend",
    "cmd_selectRectHome": "vCHomeRectExtend", "cmd_selectRectEnd": "lineEndRectExtend",
    "cmd_selectRectPageUp": "pageUpRectExtend", "cmd_selectRectPageDown": "pageDownRectExtend",
    "cmd_deleteWordLeft": "delWordLeft", "cmd_deleteWordRight": "delWordRight",
    "cmd_documentHome": "documentStart", "cmd_documentEnd": "documentEnd",
    "cmd_selectDocumentHome": "documentStartExtend", "cmd_selectDocumentEnd": "documentEndExtend",
    "cmd_editSelectAll": "selectAll",
    "cmd_delete": "clear", "cmd_back": "deleteBack",
    "cmd_lineScrollUp": "lineScrollUp", "cmd_lineScrollDown": "lineScrollDown",
    "cmd_paraUp": "paraUp", "cmd_paraDown": "paraDown",
    "cmd_lineCut": "lineCut",
}
# Komodo notes the location in its history before these jump.
LOCATION_SAVING = {"cmd_documentHome", "cmd_documentEnd"}

# What a key does in qtedit's editor without the scheme: Scintilla's
# default key map (KeyMap.cxx) and CodeEditor.keyPressEvent, as Komodo
# commands. A scheme binding the key to the same command is left to it.
_NATIVE = {
    "Left": "cmd_left", "Right": "cmd_right", "Up": "cmd_linePrevious", "Down": "cmd_lineNext",
    "Shift+Left": "cmd_selectCharPrevious", "Shift+Right": "cmd_selectCharNext",
    "Shift+Up": "cmd_selectLinePrevious", "Shift+Down": "cmd_selectLineNext",
    "Ctrl+Left": "cmd_wordLeft", "Ctrl+Right": "cmd_wordRight",
    "Ctrl+Shift+Left": "cmd_selectWordLeft", "Ctrl+Shift+Right": "cmd_selectWordRight",
    "Ctrl+Up": "cmd_lineScrollUp", "Ctrl+Down": "cmd_lineScrollDown",
    "Alt+Shift+Left": "cmd_selectRectCharPrevious", "Alt+Shift+Right": "cmd_selectRectCharNext",
    "Alt+Shift+Up": "cmd_selectRectLinePrevious", "Alt+Shift+Down": "cmd_selectRectLineNext",
    "Alt+Shift+Home": "cmd_selectRectHome", "Alt+Shift+End": "cmd_selectRectEnd",
    "Alt+Shift+Page_Up": "cmd_selectRectPageUp", "Alt+Shift+Page_Down": "cmd_selectRectPageDown",
    "Ctrl+Home": "cmd_documentHome", "Ctrl+End": "cmd_documentEnd",
    "Ctrl+Shift+Home": "cmd_selectDocumentHome", "Ctrl+Shift+End": "cmd_selectDocumentEnd",
    "Page_Up": "cmd_pageUp", "Page_Down": "cmd_pageDown",
    "Shift+Page_Up": "cmd_selectPageUp", "Shift+Page_Down": "cmd_selectPageDown",
    "Delete": "cmd_delete", "Ctrl+Backspace": "cmd_deleteWordLeft", "Ctrl+Delete": "cmd_deleteWordRight",
    "Backspace": "cmd_backSmart", "Shift+Backspace": "cmd_back",
    "Return": "cmd_newline", "Shift+Return": "cmd_newlineExtra",
    "Ctrl+Return": "cmd_newlineBare", "Ctrl+Shift+Return": "cmd_newlineSame",
    "Escape": "cmd_cancel",
    "Ctrl+[": "cmd_paraUp", "Ctrl+]": "cmd_paraDown",
}


def native_command(label):
    return _NATIVE.get(label)


def key_label(event):
    """The .kkf label of a key press ("Ctrl+Shift+Left"), '' for a bare
    modifier."""
    return event_to_label(event)


# ---- koScintillaController ----------------------------------------------

def home(ed, favors_first_non_space=True):
    """_do_cmd_home: editHomeKeyFavorsFirstNonSpace picks the first
    non-blank character, else column 0 (bug 91964)."""
    (ed.vCHomeWrap if favors_first_non_space else ed.homeWrap)()


def select_home_absolute(ed):
    """_do_cmd_selectHomeAbsolute (Emacs Ctrl+Shift+A)."""
    pos = ed.currentPos()
    ed.gotoPos(ed.positionFromLine(ed.lineFromPosition(pos)))
    ed.setAnchor(pos)


def select_word_under_cursor(ed):
    pos = ed.currentPos()
    ed.setAnchor(ed.wordStartPosition(pos, True))
    ed.setCurrentPos(ed.wordEndPosition(pos, True))


def _same_line(ed, move, back, edge, left):
    """The *SameLine motions: when `move` left the line, undo it with
    `back` and stop at the line's start (left) or end instead, unless the
    caret was there already."""
    pos = ed.currentPos()
    line = ed.lineFromPosition(pos)
    limit = ed.positionFromLine(line) if left else ed.lineEndPosition(line)
    move()
    if line != ed.lineFromPosition(ed.currentPos()) and pos != limit:
        back()
        edge()


def word_left_same_line(ed):
    _same_line(ed, ed.wordLeft, ed.wordRight, ed.home, True)


def word_right_same_line(ed):
    _same_line(ed, ed.wordRight, ed.wordLeft, ed.lineEnd, False)


def select_word_left_same_line(ed):
    _same_line(ed, ed.wordLeftExtend, ed.wordRightExtend, ed.homeExtend, True)


def select_word_right_same_line(ed):
    _same_line(ed, ed.wordRightExtend, ed.wordLeftExtend, ed.lineEndExtend, False)


def word_part_left_same_line(ed):
    _same_line(ed, ed.wordPartLeft, ed.wordPartRight, ed.home, True)


def word_part_right_same_line(ed):
    _same_line(ed, ed.wordPartRight, ed.wordPartLeft, ed.lineEnd, False)


def word_part_left_extend_same_line(ed):
    _same_line(ed, ed.wordPartLeftExtend, ed.wordPartRightExtend, ed.homeExtend, True)


def word_part_right_extend_same_line(ed):
    _same_line(ed, ed.wordPartRightExtend, ed.wordPartLeftExtend, ed.lineEndExtend, False)


def line_delete(ed):
    """cmd_lineDelete: the caret's line, or every line the selection
    touches (with their markers), the caret then at the start."""
    start, end = ed.selectionStart(), ed.selectionEnd()
    first, last = ed.lineFromPosition(start), ed.lineFromPosition(end)
    if start == end or first == last:
        ed.lineDelete()
        return
    final_start = ed.positionFromLine(first)
    final_end = ed.positionFromLine(last + 1) if last < ed.lineCount() - 1 else ed.textLength()
    ed.beginUndoAction()
    try:
        for line in range(first, last + 1):
            ed.markerDelete(line, -1)
        ed.setTargetRange(final_start, final_end)
        ed.replaceTarget("")
        ed.setEmptySelection(final_start)
    finally:
        ed.endUndoAction()


def paste_and_select(ed):
    start = ed.selectionStart()
    ed.paste()
    ed.setAnchor(start)


_WS_RE = re.compile(r"(\s+)")


def tab_aware_paste(ed, text=None):
    """_do_cmd_tabAwarePaste: pasted after leading white-space, the
    clipboard's lines get that indentation instead of their own common
    one."""
    if text is None:
        text = QGuiApplication.clipboard().text()
    if not text:
        return
    eol = indentation.eol_string(ed)
    lines = text.splitlines()
    pos = ed.currentPos()
    line_start = ed.positionFromLine(ed.lineFromPosition(pos))
    leading = ed.textRange(line_start, pos)
    m = _WS_RE.match(leading) if leading else None
    if not m:
        ed.paste()
        return
    leading_ws = m.group(1)
    cont_line = 0
    ws_m = None
    if lines[0] and lines[0][0] in " \t":
        ws_m, cont_line = _WS_RE.match(lines[0]), 1
    elif len(lines) > 1:
        ws_m, cont_line = _WS_RE.match(lines[1]), 2
    if ws_m:
        init_ws = ws_m.group(1)
        if all(line.startswith(init_ws) for line in lines[cont_line:]):
            n = len(init_ws)
            fixed = [lines[0]] if cont_line == 2 else [lines[0][n:]]
            fixed += [leading_ws + line[n:] for line in lines[1:]]
        else:
            fixed = lines  # irregular white-space: kept as it is
    else:
        fixed = [lines[0]] + [leading_ws + line for line in lines[1:]]
    ed.insertText(pos, eol.join(fixed))
    ed.setEmptySelection(pos)


def line_duplicate(ed, down):
    """_do_cmd_lineDuplicateUp / Down: the caret's line, or the selection
    put on lines of its own, duplicated above / below."""
    if ed.selections() > 1:
        return
    ed.beginUndoAction()
    try:
        ed.selectionDuplicate()
        if not ed.selectionEmpty():
            start, end = ed.selectionStart(), ed.selectionEnd()
            if ed.lineFromPosition(start) == ed.lineFromPosition(end):
                text = ed.getSelText().rstrip("\0")
                ed.deleteBack()
                if down:
                    ed.lineEnd()
                    ed.newLine()
                    ed.addText(text)
                    ed.home()
                    ed.lineEndExtend()
                else:
                    ed.home()
                    ed.addText(text)
                    ed.newLine()
                    ed.lineUp()
                    ed.home()
                    ed.lineEndExtend()
            elif ed.column(end) != 0:
                length = end - start
                ed.gotoPos(end)
                ed.newLine()
                if down:
                    offset = ed.currentPos() - end
                    ed.setSel(start + length + offset, end + length + offset)
                else:
                    ed.setSel(start, end)
        elif down:
            ed.lineDown()
    finally:
        ed.endUndoAction()


def inline_selection_duplicate(ed, right):
    """_do_cmd_inlineSelectionDuplicateLeft / Right."""
    start, end = ed.selectionStart(), ed.selectionEnd()
    if ed.selections() > 1 or start == end or ed.lineFromPosition(start) != ed.lineFromPosition(end):
        return
    anchor, pos = ed.anchor(), ed.currentPos()
    ed.selectionDuplicate()
    if right:
        length = end - start
        ed.setSel(anchor + length, pos + length)


def _char_at(ed, pos):
    return ed.textRange(pos, ed.positionAfter(pos))


def transpose(ed, message=None):
    """_do_cmd_transpose: Emacs' transpose-chars."""
    if ed.selectionStart() < ed.selectionEnd():
        if message:
            message("transpose-characters isn't supported when there's a selection")
        return
    pos = ed.currentPos()
    if pos == 0:
        return
    line = ed.lineFromPosition(pos)
    length = ed.length()
    column = ed.column(pos)
    at_eol = ed.lineEndPosition(line) == pos
    prev_eol = ed.lineEndPosition(line - 1) if line > 0 else -1
    if at_eol:
        next_pos = next_caret = pos
        if column > 1:  # B: the two characters before the caret
            pos = ed.positionBefore(pos)
            prev_pos = ed.positionBefore(pos)
            prev_char, cur_char = _char_at(ed, prev_pos), _char_at(ed, pos)
        else:
            if prev_eol == -1:
                return
            if column == 0:
                if ed.column(prev_eol) == 0:
                    return  # this line and the one before are empty
                # D: the character before the previous EOL moves here
                cur_char = ed.textRange(prev_eol, pos)
                prev_pos = ed.positionBefore(prev_eol)
                prev_char = _char_at(ed, prev_pos)
            else:  # E: a single character moves before the previous EOL
                prev_pos = ed.positionBefore(pos)
                cur_char = _char_at(ed, prev_pos)
                prev_char = ed.textRange(prev_eol, prev_pos)
                prev_pos = prev_eol
    elif column == 0:  # C: the previous EOL and the character after it
        if pos >= length:
            return
        next_pos = next_caret = ed.positionAfter(pos)
        prev_pos = prev_eol
        prev_char, cur_char = ed.textRange(prev_pos, pos), _char_at(ed, pos)
    else:  # A: the characters around the caret, which moves on
        next_pos = next_caret = ed.positionAfter(pos)
        prev_pos = ed.positionBefore(pos)
        prev_char, cur_char = _char_at(ed, prev_pos), _char_at(ed, pos)
    ed.beginUndoAction()
    try:
        ed.setTargetRange(prev_pos, next_pos)
        ed.replaceTarget(cur_char + prev_char)
        next_caret = min(next_caret, ed.length())
        ed.setSel(next_caret, next_caret)
    finally:
        ed.endUndoAction()


def _prev_word(ed, pos):
    while pos > 0:
        start = ed.wordStartPosition(pos, True)
        if start < pos:
            end = ed.wordEndPosition(pos, True)
            if start < end:
                return start, end
        pos = ed.positionBefore(pos)
    return -1, -1


def _next_word(ed, pos):
    limit = ed.length()
    while pos < limit:
        end = ed.wordEndPosition(pos, True)
        if end > pos:
            start = ed.wordStartPosition(pos, True)
            if start < end:
                return start, end
        pos = ed.positionAfter(pos)
    return -1, -1


def transpose_words(ed, message=None):
    """_do_cmd_transposeWords: Emacs' transpose-words; the caret ends
    after the right-hand word."""
    message = message or (lambda _text: None)
    if ed.selectionStart() < ed.selectionEnd():
        message("cmd_transpose is undefined when there's a selection")
        return
    pos = ed.currentPos()
    start = ed.wordStartPosition(pos, True)
    end = ed.wordEndPosition(pos, True)
    before_start = ed.positionBefore(start)
    switch_back = None
    if start == end:  # between words: swap back
        start, end = _prev_word(ed, before_start)
        if start == -1:
            message("No previous word to transpose")
            return
        other_start, other_end = _next_word(ed, ed.positionAfter(end))
        if other_start == -1:
            message("No following word to transpose")
            return
        switch_back = False
    elif start == pos:
        other_start, other_end = _prev_word(ed, before_start)
        if other_start > -1:
            switch_back = True
    if switch_back is None:
        other_start, other_end = _next_word(ed, ed.positionAfter(end))
        if other_start == -1:
            message("No following word to transpose")
            return
        switch_back = False
    if switch_back:
        first, second = (other_start, other_end), (start, end)
    else:
        first, second = (start, end), (other_start, other_end)
    word1, word2 = ed.textRange(*first), ed.textRange(*second)
    ed.beginUndoAction()
    try:
        ed.setTargetRange(*second)
        ed.replaceTarget(word1)
        ed.setTargetRange(*first)
        ed.replaceTarget(word2)
        # The right-hand region ends where it did: it now holds word1
        # after a shift of len(word2) - len(word1).
        end_pos = second[1]
        ed.setSel(end_pos, end_pos)
    finally:
        ed.endUndoAction()


def kill_line(ed):
    """_do_cmd_killLine: Emacs' kill-line: the rest of the line, or with
    nothing but blanks left, the line end too; repeated kills collect in
    the clipboard like line cuts (_doSmartCut)."""
    pos = ed.currentPos()
    line = ed.lineFromPosition(pos)
    line_end = ed.lineEndPosition(line)
    if ed.textRange(pos, line_end).strip():
        end = line_end
    else:
        end = min(ed.positionFromLine(line + 1), ed.textLength())
    editor_commands.smart_cut(ed, pos, end)


# ---- editor.js ----------------------------------------------------------

def caret_set_allowed(ed):
    """is_cmd_addAdditionalCaret_enabled_aux: not in a rectangle that
    spans lines."""
    return (ed.selectionMode() != int(Scintilla.SelectionMode.Rectangle)
            or ed.lineFromPosition(ed.selectionStart()) == ed.lineFromPosition(ed.selectionEnd()))


def add_next_substring_to_caret_set(ed):
    """do_cmd_addNextSubstringToCaretSet: the next occurrence of the
    selection, anywhere (case-sensitive), as another selection."""
    ed.targetWholeDocument()
    ed.setSearchFlags(int(Scintilla.FindOption.MatchCase))
    ed.multipleSelectAddNext()


def wrap_selection_with_carets(ed):
    """do_cmd_wrapSelectionWithCarets: a caret at either end of the
    selection."""
    if ed.selectionStart() == ed.selectionEnd():
        return
    start, end = ed.anchor(), ed.currentPos()
    ed.setSelection(start, start)
    ed.addSelection(end, end)


# ---- koLanguageCommandHandler -------------------------------------------

def newline_previous(ed, newline):
    """_do_cmd_newlinePrevious (Vi's O): a new line above the caret's."""
    ed.home()
    ed.vCHomeWrap()
    newline()
    ed.lineUp()


def open_line(ed):
    """_do_cmd_openLine (Emacs Ctrl+O): a line break after the caret."""
    pos = ed.currentPos()
    ed.insertText(pos, indentation.eol_string(ed))
    ed.gotoPos(pos)


def split_line(ed):
    """_do_cmd_splitLine (Emacs Ctrl+Alt+O): the rest of the line moves
    down, indented to the caret's column."""
    pos = ed.currentPos()
    indent = indentation.make_indent(ed, ed.column(pos))
    ed.insertText(pos, indentation.eol_string(ed) + indent)
    ed.gotoPos(pos)


def _blank(ed, line):
    return not ed.textRange(ed.positionFromLine(line), ed.lineEndPosition(line)).strip()


def _replace_blank_and_go(ed, start, end, text, final_pos=-1):
    """_wrapReplaceAndGo: never deletes more than white-space."""
    if ed.textRange(start, end).strip():
        return
    ed.setTargetRange(start, end)
    ed.replaceTarget(text)
    if final_pos >= 0:
        ed.gotoPos(final_pos)


def _delete_blank_lines(ed, line, pos, collapse_single=True):
    prev_line = line
    while prev_line > 0 and _blank(ed, prev_line - 1):
        prev_line -= 1
    num_lines = ed.lineFromPosition(ed.length())
    next_line = line + 1
    while next_line <= num_lines and _blank(ed, next_line):
        next_line += 1
    if prev_line == next_line - 1 or prev_line == num_lines - 1:
        if not collapse_single:
            return
        # An isolated blank line goes.
        if line == num_lines - 1:
            start, end = ed.positionFromLine(line), ed.length()
            final = 0 if line == 0 else ed.lineEndPosition(line - 1)
        elif pos == ed.length():
            if prev_line < line:
                start, end = ed.positionFromLine(prev_line), pos
                final = start
            else:
                return
        else:
            start, end = ed.positionFromLine(line), ed.positionFromLine(line + 1)
            final = ed.lineEndPosition(line - 1)
        _replace_blank_and_go(ed, start, end, "", final)
        return
    # A block of blank lines collapses to the current one; the caret
    # keeps its place in it.
    start, end = ed.positionFromLine(prev_line), ed.positionFromLine(next_line)
    line_start = ed.positionFromLine(line)
    current = ed.textRange(line_start, ed.positionFromLine(line + 1))
    _replace_blank_and_go(ed, start, end, current, start + pos - line_start)


def _delete_following_blank_lines(ed, line):
    num_lines = ed.lineFromPosition(ed.length())
    first = next_line = line + 1
    while next_line <= num_lines and _blank(ed, next_line):
        next_line += 1
    if next_line == first:
        return
    end = ed.length() if next_line > num_lines else ed.positionFromLine(next_line)
    _replace_blank_and_go(ed, ed.positionFromLine(first), end, "")


def _delete_blank_lines_at(ed, line, pos):
    if _blank(ed, line):
        _delete_blank_lines(ed, line, pos)
    else:
        _delete_following_blank_lines(ed, line)


def delete_blank_lines(ed):
    """_do_cmd_deleteBlankLines (Emacs Ctrl+X Ctrl+O): on a blank line the
    blank lines around it collapse to one (an isolated one goes), on
    another line the blank lines after it go; with a multi-line selection
    every blank line in it goes."""
    pos = ed.currentPos()
    line = ed.lineFromPosition(pos)
    sel_start, sel_end = ed.selectionStart(), ed.selectionEnd()
    ed.beginUndoAction()
    try:
        if sel_start == sel_end:
            _delete_blank_lines_at(ed, line, pos)
            return
        first, last = ed.lineFromPosition(sel_start), ed.lineFromPosition(sel_end)
        if first == last:
            offset = sel_start - ed.positionFromLine(first)
            _delete_blank_lines_at(ed, line, pos)
            new_start = ed.positionFromLine(ed.lineFromPosition(ed.currentPos())) + offset
            ed.setSel(new_start, new_start + sel_end - sel_start)
            return
        target = last
        while target >= first:
            if _blank(ed, target):
                prev_non_blank = target - 1
                while prev_non_blank >= 0 and _blank(ed, prev_non_blank):
                    prev_non_blank -= 1
                _delete_blank_lines(ed, target, ed.positionFromLine(target), collapse_single=False)
                target = prev_non_blank - 1
            else:
                target -= 1
    finally:
        ed.endUndoAction()


def shift_always(ed, direction, plain_command, reposition_caret=False):
    """_do_cmd_indent_always / _do_cmd_dedent_always: within one line the
    line is shifted by an indent level (cmd_indent would insert a tab and
    cmd_dedent do nothing); otherwise as cmd_indent / cmd_dedent."""
    start, end = ed.selectionStart(), ed.selectionEnd()
    if ed.lineFromPosition(start) != ed.lineFromPosition(end):
        plain_command()
        return
    ed.beginUndoAction()
    try:
        anchor, pos = ed.anchor(), ed.currentPos()
        line = ed.lineFromPosition(pos)
        line_end = ed.lineEndPosition(line)
        width = ed.indent() or ed.tabWidth()
        current = ed.lineIndentation(line)
        if direction > 0:
            new = (current // width + 1) * width
        else:
            new = max(0, (current - 1) // width * width) if current else 0
        ed.setLineIndentation(line, new)
        delta = ed.lineEndPosition(line) - line_end
        ed.setAnchor(max(ed.positionFromLine(line), anchor + delta))
        ed.setCurrentPos(max(ed.positionFromLine(line), pos + delta))
        if direction < 0 and delta and reposition_caret:
            ed.chooseCaretX()
    finally:
        ed.endUndoAction()


# ---- the transient mark (views-buffer.p.xml) ---------------------------

MARK_RING_SIZE = 16  # _transientMarkRingSize, "emacs default size"


class MarkRing:
    """An editor's transient marks: each a line handle (so it follows
    edits), a column and the text that followed it, to find it again
    when the line changed."""

    def __init__(self, ed, marker):
        self._ed = ed
        self._marker = marker
        self._ring = []  # [handle, column, context]
        ed.markerDefine(marker, int(Scintilla.MarkerSymbol.Empty))

    def __len__(self):
        return len(self._ring)

    def push(self, pos):
        ed = self._ed
        if len(self._ring) >= MARK_RING_SIZE:
            ed.markerDeleteHandle(self._ring.pop(0)[0])
        line = ed.lineFromPosition(pos)
        handle = ed.markerAdd(line, self._marker)
        end = min(ed.lineEndPosition(line), self._pos_after_chars(pos, 5))
        self._ring.append([handle, ed.column(pos), ed.textRange(pos, end)])

    def _pos_after_chars(self, pos, count):
        ed = self._ed
        for _ in range(count):
            nxt = ed.positionAfter(pos)
            if nxt == pos:
                break
            pos = nxt
        return pos

    def top(self):
        """The transientMark getter: the last mark's position, -1 (and the
        mark gone) when its text can't be found on its line or the next."""
        if not self._ring:
            return -1
        ed = self._ed
        entry = self._ring[-1]
        handle, column, context = entry
        line = ed.markerLineFromHandle(handle)
        if line >= 0:
            pos = ed.findColumn(line, column)
            if ed.textRange(pos, pos + len(context.encode("utf-8"))) == context:
                return pos
            for candidate in (line, line + 1):
                if candidate >= ed.lineCount():
                    break
                start = ed.positionFromLine(candidate)
                text = ed.textRange(start, ed.lineEndPosition(candidate))
                index = text.find(context)
                if index >= 0:
                    entry[1] = len(text[:index])
                    if candidate != line:
                        ed.markerDeleteHandle(handle)
                        entry[0] = ed.markerAdd(candidate, self._marker)
                    return start + len(text[:index].encode("utf-8"))
        self._ring.pop()
        ed.markerDeleteHandle(handle)
        return -1

    def pop(self):
        if self._ring:
            self._ed.markerDeleteHandle(self._ring.pop()[0])

    def rotate(self):
        """rotateTransientMarkRing: the last mark becomes the first."""
        if self._ring:
            self._ring.insert(0, self._ring.pop())


def _ring(ed):
    ring = getattr(ed, "transient_marks", None)
    if ring is None:
        ring = ed.transient_marks = MarkRing(ed, TRANSIENT_MARKER)
    return ring


# ko.markers.MARKNUM_TRANSIENTMARK: an invisible marker, only its line
# handle is used.
TRANSIENT_MARKER = 0


def mark_set(ed, message):
    """cmd_transientMarkSet (Emacs Ctrl+Space)."""
    _ring(ed).push(ed.currentPos())
    message("Transient mark set")


def mark_pop(ed, message):
    """transientMarkPop."""
    ring = _ring(ed)
    if not len(ring):
        message("No transient marks to pop")
        return
    ring.pop()
    n = len(ring)
    message(f"{n} transient mark{'s' if n != 1 else ''} remaining")


def mark_move_back(ed, note_location=None):
    """cmd_transientMarkMoveBack (Emacs Ctrl+U Ctrl+Space): to the last
    mark, which then goes to the back of the ring."""
    mark = _ring(ed).top()
    if mark == -1:
        return
    if note_location:
        note_location()
    ed.setEmptySelection(mark)
    _ring(ed).rotate()
    ed.scrollCaret()


def mark_exchange(ed, message, note_location=None):
    """cmd_transientMarkExchangeWithPoint (Emacs Ctrl+X Ctrl+X)."""
    ring = _ring(ed)
    mark = ring.top()
    if mark == -1:
        return
    ring.pop()
    ring.push(ed.currentPos())
    message("Transient mark set")
    if note_location:
        note_location()
    ed.setEmptySelection(mark)
    ed.scrollCaret()


def cut_region(ed):
    """cmd_cutRegion (Emacs Ctrl+W): mark to caret."""
    mark = _ring(ed).top()
    if mark == -1:
        return
    ed.setAnchor(mark)
    ed.cut()


def copy_region(ed):
    """cmd_copyRegion (Emacs Alt+W)."""
    mark = _ring(ed).top()
    if mark == -1:
        return
    pos = ed.currentPos()
    ed.copyRange(min(mark, pos), max(mark, pos))


# ---- dispatch -----------------------------------------------------------

def single_keystrokes(bindings, commands):
    """{label: command} of the scheme's one-keystroke bindings of
    `commands` that the key does not already do."""
    found = {}
    for sequence, command in bindings.tree.items():
        if len(sequence) == 1 and command in commands and native_command(sequence[0]) != command:
            found[sequence[0]] = command
    return found

"""editor.js do_cmd_htmlTagRelocator: select the markup tag at the caret,
then move it. Run again with the caret elsewhere (outside a tag), and the
tag moves there; run again with the tag still selected, and it moves past
the next word or tag to its right.

The state lives on the editor (view._htmlTagRelocator) for ten seconds,
and is dropped when the document no longer has the tag where it was
(after an undo, say).
"""
import time

from qtedit.xml_indent import COMMENT, DEFAULT, EMP_TAGC, ETAGC, ETAGO, STAGC, STAGO

# VALID_TAG_STYLES, with "/>" too: Komodo left EMP_TAGC out, so a tag
# like <br/> could not be found to end.
VALID_TAG_STYLES = (STAGO, ETAGO, STAGC, EMP_TAGC, ETAGC, COMMENT)
TIMEOUT = 9.999  # relTimeout, seconds

NOT_IN_TAG = "Tag is not closed or not running inside a tag."
NOT_CLOSED = "Tag is not closed.  Could not complete selection."
NOTHING_SELECTED = "Nothing was selected.  Might not be running in a tag."
NO_END = "Could not find end tag.  Moving tag to end of document."
LOST_CONTEXT = "Lost tag context. Reseting htmlTagRelocator."
RUN_IN_TAG = "HTML tag relocator running inside tag with existing selection-Resetting selection."
TIMED_OUT = "Resetting view._htmlRelocator variables."


def _char(ed, pos):
    return ed.charAt(pos) & 0xFF if 0 <= pos < ed.length() else 0


def _text(ed, start, end):
    return bytes(ed.textRange(start, end)) if end > start else b""


def _valid(ed, pos):
    return ed.udl_style_at(pos) in VALID_TAG_STYLES


def find_symbol(ed, start, end, char):
    """findNextValidCloseOpenSymbol: the first `char` with a tag style
    from `start` towards `end` (backwards when end < start), or -1."""
    code = ord(char)
    if end > start:
        positions = range(start, end)
    else:
        positions = range(start - 1, end - 1, -1)
    for pos in positions:
        if _char(ed, pos) == code and _valid(ed, pos):
            return pos
    return -1


def _inside_tag(ed):
    """relocatorInsideTag: the closest "<" behind the caret (on its line)
    is nearer than the closest ">"."""
    pos = ed.currentPos()
    line_start = ed.positionFromLine(ed.lineFromPosition(pos))
    return find_symbol(ed, ed.positionAfter(pos), line_start, "<") > find_symbol(ed, pos, line_start, ">")


def _state(ed):
    state = getattr(ed, "_html_tag_relocator", None)
    if state is not None and time.monotonic() - state["time"] > TIMEOUT:
        ed._html_tag_relocator = None
        return None, TIMED_OUT
    return state, None


def _save(ed, start, end):
    ed._html_tag_relocator = {"start": start, "end": end, "text": _text(ed, start, end),
                              "time": time.monotonic()}


def _select_tag(ed, notify):
    """makeRelocatorSelection: the tag around the caret, selected."""
    ed._html_tag_relocator = None
    pos = ed.currentPos()
    ed.setAnchor(pos)
    if not _inside_tag(ed):
        notify(NOT_IN_TAG)
        return False
    length = ed.length()
    line_start = ed.positionFromLine(ed.lineFromPosition(pos))
    start = find_symbol(ed, ed.positionAfter(pos), line_start, "<")
    after_start = ed.positionAfter(start)
    end = find_symbol(ed, after_start, length, ">")
    next_open = find_symbol(ed, after_start, length, "<")
    if next_open != -1 and next_open < end or end == -1:
        notify(NOT_CLOSED)
        return False
    end = ed.positionAfter(end)
    if start == end:
        notify(NOTHING_SELECTED)
        return False
    ed.setSel(start, end)
    _save(ed, ed.selectionStart(), ed.selectionEnd())
    return True


def _move(ed, state, new_pos):
    """moveRelocatorText: the saved tag, moved to `new_pos` and selected."""
    start, end, text = state["start"], state["end"], state["text"]
    length = end - start
    if new_pos >= end:
        new_pos -= length
    ed.beginUndoAction()
    try:
        ed.deleteRange(start, length)
        ed.insertText(new_pos, text.decode("utf-8", "replace"))
        ed.setAnchor(new_pos)
        ed.setCurrentPos(new_pos + length)
        _save(ed, ed.selectionStart(), ed.selectionEnd())
    finally:
        ed.endUndoAction()


def _is_word_char(ed, pos):
    return ed.wordEndPosition(pos, True) > pos


def _skip_right(ed, state, notify):
    """skipWordsTagsRight: past the whitespace, then past the next tag,
    word, or run of punctuation."""
    length = ed.length()
    pos = state["end"]
    while pos < length and _char(ed, pos) in b" \t\r\n\f\v":
        pos = max(pos + 1, ed.wordEndPosition(pos, False))
    if _valid(ed, pos):
        close = find_symbol(ed, pos, length, ">")
        if close == -1:
            notify(NO_END)
            close = length
        pos = ed.positionAfter(close)
    elif _is_word_char(ed, pos):
        pos = ed.wordEndPosition(pos, False)
    else:
        while pos < length and not _valid(ed, pos) and not _is_word_char(ed, pos):
            pos += 1
    _move(ed, state, pos)


def relocate(ed, notify=lambda message: None):
    """do_cmd_htmlTagRelocator."""
    state, expired = _state(ed)
    if expired:
        notify(expired)
    if state is None:
        return _select_tag(ed, notify)
    if _text(ed, state["start"], state["end"]) != state["text"]:  # isContextCorrect
        notify(LOST_CONTEXT)
        ed._html_tag_relocator = None
        return False
    pos = ed.currentPos()
    if pos == ed.anchor():
        if ed.udl_style_at(pos) == DEFAULT or _char(ed, pos) == ord("<"):
            _move(ed, state, pos)
            return True
        notify(RUN_IN_TAG)
        return _select_tag(ed, notify)
    if (ed.selectionStart(), ed.selectionEnd()) != (state["start"], state["end"]):
        return _select_tag(ed, notify)
    _skip_right(ed, state, notify)
    return True

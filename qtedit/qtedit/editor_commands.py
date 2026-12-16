"""Komodo's Code and Navigation menu commands, ported to ScintillaEdit.

The bodies follow Komodo 12.10's own implementations so behaviour (which
lines get touched, where the selection ends up, one undo step per command)
matches:

- comment/uncomment: KoCommenterLanguageService in
  src/languages/koLanguageServiceBase.py, with the per-language
  commentDelimiterInfo snapshot in skin/komodo12/languages.json
  (tools/extract_komodo_languages.py)
- case/hex conversion, tabify, fold jumps, scrolling:
  src/editor/koLanguageCommandHandler.p.py
- join, trailing whitespace, cut/copy/undo without a selection:
  src/SciMoz/koScintillaController.p.py
- bookmarks: src/chrome/komodo/content/editor.js and markers.js

Stream and rectangular selections are handled (Komodo's
*InRectangleSelection / _convertCaseOfRectangularBlock variants); the
vi-only line selection mode is not. Scintilla positions are UTF-8 byte offsets,
so all lengths handed back to it go through _byte_len.
"""
import ctypes
import json
import os
import re

from PySide6.QtGui import QGuiApplication, QImage
from pyside6_scintilla import Scintilla

from qtedit import reflow

SKIN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skin", "komodo12")
LANGUAGES_PATH = os.path.join(SKIN_DIR, "languages.json")
BOOKMARK_XPM_PATH = os.path.join(SKIN_DIR, "bookmark.xpm")

# ko.markers (markers.js): MARKNUM_BOOKMARK, below the fold markers 25-31.
MARKNUM_BOOKMARK = 6

# Scintilla fold level bits (SC_FOLDLEVEL*).
FOLDLEVELBASE = 0x400
FOLDLEVELNUMBERMASK = 0x0FFF
FOLDLEVELHEADERFLAG = 0x2000

# Scintilla selection modes (SC_SEL_*).
SEL_STREAM = 0
SEL_RECTANGLE = 1

_languages = None


def _language_data():
    global _languages
    if _languages is None:
        with open(LANGUAGES_PATH, encoding="utf-8") as f:
            data = json.load(f)
        _languages = {
            "names": {name.lower(): name for name in data["names"]},
            "comments": {name.lower(): info for name, info in data["comments"].items()},
            "extensions": {name.lower(): ext for name, ext in data["extensions"].items()},
            "searchURLs": data.get("searchURLs", {}),
            "variableIndicators": data.get("variableIndicators", {}),
        }
    return _languages


def search_url(language):
    """koLanguage.searchURL: where ko.help.language looks words up."""
    return _language_data()["searchURLs"].get(language, "")


def language_variable_indicators(language):
    """koLanguage.variableIndicators."""
    return _language_data()["variableIndicators"].get(language, "")


def komodo_language_name(names):
    """Komodo's spelling of the first of `names` (a lexer's name, then its
    aliases) that is a Komodo language: Batchfile/batch -> "Batch"."""
    known = _language_data()["names"]
    for name in names:
        if name and name.lower() in known:
            return known[name.lower()]
    return None


def default_extension(language):
    """koLanguage.defaultExtension ("" for None), ".txt" for a language
    Komodo doesn't know (koDocumentService's fallback)."""
    return _language_data()["extensions"].get(language.lower(), ".txt")


def comment_delimiters(names):
    """Komodo's commentDelimiterInfo for the first of `names` (language
    name, then lexer aliases) it knows, else None."""
    comments = _language_data()["comments"]
    for name in names:
        if name and name.lower() in comments:
            info = comments[name.lower()]
            if name.lower() == "php":
                # koPHP_UDL_Language: the line comments come from phpCommentStyle.
                from qtedit.prefs import get_global_prefs
                style = get_global_prefs().get("phpCommentStyle") or ""
                if style:
                    info = dict(info, line=style.split(","))
            return info
    return None


def _byte_len(text):
    return len(text.encode("utf-8"))


def _text(ed, start, end):
    return bytes(ed.textRange(start, end)).decode("utf-8", errors="replace")


def _replace(ed, start, end, text):
    ed.setTargetRange(start, end)
    ed.replaceTarget(_byte_len(text), text)


def _split_lines(text):
    """'a\\nb\\r\\nc' -> [('a', '\\n'), ('b', '\\r\\n'), ('c', '')]"""
    parts = re.split("(\r\n|\n|\r)", text)
    return [(parts[i], parts[i + 1] if i + 1 < len(parts) else "") for i in range(0, len(parts), 2)]


def _delimiter_pair(delimiter):
    """A 'line' entry is a prefix, or a [prefix, suffix] pair when a
    block-only language comments line-wise."""
    if isinstance(delimiter, (list, tuple)):
        return delimiter[0], delimiter[1]
    return delimiter, ""


# ---- rectangular selections ---------------------------------------------

def _is_rectangle(ed):
    return ed.selectionMode() == SEL_RECTANGLE


def _rectangle_lines(ed):
    """(first line, [(start, end) per selected line slice]) of a
    rectangular selection, skipping lines it doesn't reach (-1), and
    switches to a stream selection as Komodo does before editing."""
    lo, hi = sorted((ed.anchor(), ed.currentPos()))
    first_line, last_line = ed.lineFromPosition(lo), ed.lineFromPosition(hi)
    slices = [(ed.getLineSelStartPosition(n), ed.getLineSelEndPosition(n))
              for n in range(first_line, last_line + 1)]
    ed.setSelectionMode(SEL_STREAM)
    return first_line, [(a, b) for a, b in slices if a != -1 and b != -1]


def _adjust_new_rectangular_selection(ed, final_start, final_end, caret, first_line):
    """_adjustNewRectangularSelection: select the edited block again, or,
    when there was nothing to edit, fall back to a caret."""
    if final_start is not None and final_end is not None:
        ed.setSelectionMode(SEL_RECTANGLE)
        ed.setRectangularSelectionCaret(final_start)
        ed.setRectangularSelectionAnchor(final_end)
    else:
        ed.setSelectionMode(SEL_STREAM)
        if caret != final_start:
            caret = ed.positionFromLine(first_line)  # give up: start of that line
        ed.setEmptySelection(caret)


def _comment_rectangle(ed, delimiter):
    """_commentLinesInRectangleSelection: wrap each line's slice of the
    block in the delimiter, bottom-up so earlier positions stay valid."""
    caret = min(ed.anchor(), ed.currentPos())
    first_line, slices = _rectangle_lines(ed)
    final_start = final_end = None
    prefix, suffix = _delimiter_pair(delimiter)
    ed.beginUndoAction()
    try:
        clamped = []
        for start, end in slices:
            end = min(end, ed.lineEndPosition(ed.lineFromPosition(start)))
            if final_start is None:
                final_start = start
            final_end = end
            clamped.append((start, end))
        for start, end in reversed(clamped):
            if suffix:
                _replace(ed, end, end, suffix)
                final_end += _byte_len(suffix)
            if prefix:
                _replace(ed, start, start, prefix)
                final_end += _byte_len(prefix)
    finally:
        ed.endUndoAction()
        _adjust_new_rectangular_selection(ed, final_start, final_end, caret, first_line)


def _uncomment_rectangle(ed, info, uncommenter):
    """_uncommentLinesInRectangleSelection: run the stream uncommenter on
    each line's slice; each returns the (non-positive) size change."""
    caret = min(ed.anchor(), ed.currentPos())
    first_line, slices = _rectangle_lines(ed)
    final_start = slices[0][0] if slices else None
    final_end = slices[-1][1] if slices else None
    ed.beginUndoAction()
    try:
        for start, end in reversed(slices):
            ed.setSel(start, end)
            final_end += uncommenter(ed, info, start, end)
    finally:
        ed.endUndoAction()
        _adjust_new_rectangular_selection(ed, final_start, final_end, caret, first_line)


def _convert_rectangle(ed, converter):
    """_convertCaseOfRectangularBlock: convert each line's slice, then
    put the original rectangle back."""
    anchor, caret = ed.anchor(), ed.currentPos()
    rect_caret, rect_anchor = ed.rectangularSelectionCaret(), ed.rectangularSelectionAnchor()
    caret_vs = ed.rectangularSelectionCaretVirtualSpace()
    anchor_vs = ed.rectangularSelectionAnchorVirtualSpace()
    _first_line, slices = _rectangle_lines(ed)
    ed.beginUndoAction()
    try:
        for start, end in slices:
            _replace(ed, start, end, converter(_text(ed, start, end)))
    finally:
        ed.endUndoAction()
        ed.setAnchor(anchor)
        ed.setCurrentPos(caret)
        if rect_caret < rect_anchor:
            ed.setRectangularSelectionCaret(rect_caret)
            ed.setRectangularSelectionAnchor(rect_anchor)
        else:
            ed.setRectangularSelectionAnchor(rect_anchor)
            ed.setRectangularSelectionCaret(rect_caret)
        ed.setRectangularSelectionCaretVirtualSpace(caret_vs)
        ed.setRectangularSelectionAnchorVirtualSpace(anchor_vs)


# ---- comment / uncomment ------------------------------------------------

def comment(ed, info):
    _dispatch(ed, info, commenting=True)


def uncomment(ed, info):
    _dispatch(ed, info, commenting=False)


def _in_outer_whitespace(ed, pos, line):
    line_start = ed.positionFromLine(line)
    line_end = ed.lineEndPosition(line)
    text = _text(ed, line_start, line_end)
    if not text.strip(" \t"):
        return True
    leading = _byte_len(text) - _byte_len(text.lstrip(" \t"))
    trailing_start = line_start + _byte_len(text.rstrip(" \t"))
    return line_start <= pos <= line_start + leading or trailing_start < pos <= line_end


def _dispatch(ed, info, commenting):
    line_worker = _comment_lines if commenting else _uncomment_lines
    block_worker = _comment_block if commenting else _uncomment_block
    sel_start = ed.selectionStart()
    sel_end = ed.selectionEnd()
    if not commenting and sel_end > sel_start:
        # If the selection is wrapped in a block delimiter pair, use it.
        for prefix, suffix in info.get("block", []):
            if _selection_delimiter_positions(ed, sel_start, sel_end, prefix, suffix):
                block_worker(ed, info, sel_start, sel_end)
                return
    start_line = ed.lineFromPosition(sel_start)
    end_line = ed.lineFromPosition(sel_end)
    # Block commenting is preferred when the selection starts or ends
    # within a line (ignoring leading/trailing whitespace).
    prefer_block = not (
        sel_start == sel_end
        or _is_rectangle(ed)
        or (_in_outer_whitespace(ed, sel_start, start_line)
            and _in_outer_whitespace(ed, sel_end, end_line))
    )
    if info.get("block") and (prefer_block or ("line" not in info and sel_start < sel_end)):
        block_worker(ed, info, sel_start, sel_end)
        return
    if not info.get("line"):
        if not info.get("block"):
            return
        # Block-only language with a line-wise selection: use the block
        # pair as line delimiters.
        info = dict(info, line=info["block"])
    text_start = ed.positionFromLine(start_line)
    if sel_start != sel_end and ed.column(sel_end) == 0:
        text_end = sel_end  # the line the selection ends at isn't included
    else:
        text_end = ed.lineEndPosition(end_line)
    line_worker(ed, info, text_start, text_end)


def _working_end(ed, sel_start, sel_end, end):
    if sel_start != sel_end and ed.column(sel_end) == 0:
        # At the start of a line: work from the end of the previous one.
        return ed.lineEndPosition(ed.lineFromPosition(end) - 1)
    return end


def _common_indent(lines):
    indent_re = re.compile(r"^(\s+).*$")
    non_blank = [text for text, _eol in lines if text.strip()]
    if not non_blank:
        return ""
    match = indent_re.search(non_blank[0])
    common = match.group(1) if match else ""
    for text in non_blank:
        match = indent_re.search(text)
        if not match:
            return ""
        while common and not match.group(1).startswith(common):
            common = common[:-1]
        if not common:
            return ""
    return common


def _apply_lines(ed, start, end, replacement_lines):
    """Replace start..end one line at a time, so markers (bookmarks,
    breakpoints) survive. Komodo replaced from each line's start to its
    end, which for a rectangle's slice (start/end mid-line) also deleted
    the text around the slice; here only start..end changes."""
    first_line = ed.lineFromPosition(start)
    last = first_line + len(replacement_lines) - 1
    head = start - ed.positionFromLine(first_line)  # kept left of start
    tail = ed.lineEndPosition(last) - end  # kept right of end
    ed.beginUndoAction()
    try:
        for i, line in enumerate(replacement_lines):
            n = first_line + i
            line_start = ed.positionFromLine(n) + (head if i == 0 else 0)
            line_end = ed.lineEndPosition(n) - (tail if n == last else 0)
            _replace(ed, line_start, line_end, line.rstrip("\r\n"))
    finally:
        ed.endUndoAction()


def _restore_line_selection(ed, sel_start, sel_end, start, end, working_end,
                            keep_if_within, shift):
    first_line = ed.lineFromPosition(start)
    last_line = ed.lineFromPosition(end)
    if sel_start != sel_end:
        new_end = ed.lineEndPosition(last_line) if end == working_end else ed.positionFromLine(last_line)
        ed.setSel(ed.positionFromLine(first_line), new_end)
    elif keep_if_within:
        ed.setSel(sel_start, sel_end)
    else:
        ed.setSel(sel_start + shift, sel_end + shift)


def _comment_lines(ed, info, start, end):
    if _is_rectangle(ed):
        _comment_rectangle(ed, info["line"][0])
        return
    x_offset = ed.xOffset()
    sel_start, sel_end = ed.selectionStart(), ed.selectionEnd()
    working_end = _working_end(ed, sel_start, sel_end, end)
    original = _text(ed, start, working_end)
    prefix, suffix = _delimiter_pair(info["line"][0])
    lines = _split_lines(original)
    indent = _common_indent(lines)
    replacement_lines = [indent + prefix + text[len(indent):] + suffix + eol for text, eol in lines]
    if "".join(replacement_lines) == original:
        return
    sel_start_column = ed.column(sel_start)
    _apply_lines(ed, start, working_end, replacement_lines)
    _restore_line_selection(ed, sel_start, sel_end, start, end, working_end,
                            sel_start_column <= len(indent), _byte_len(prefix))
    ed.setXOffset(x_offset)


def _uncomment_lines(ed, info, start, end):
    """Returns the change in document size (bytes, never positive)."""
    if _is_rectangle(ed):
        _uncomment_rectangle(ed, info, _uncomment_lines)
        return 0
    x_offset = ed.xOffset()
    sel_start, sel_end = ed.selectionStart(), ed.selectionEnd()
    working_end = _working_end(ed, sel_start, sel_end, end)
    original = _text(ed, start, working_end)
    replacement_lines = []
    last_indent = last_prefix = ""
    for text, eol in _split_lines(original):
        for delimiter in info["line"]:
            prefix, suffix = _delimiter_pair(delimiter)
            if suffix:
                comment_re = r"^(\s*)(%s)(.*)(%s)(\s*)$" % (re.escape(prefix), re.escape(suffix))
            else:
                comment_re = r"^(\s*)(%s)(.*)()()$" % re.escape(prefix)
            match = re.search(comment_re, text)
            if match:
                replacement_lines.append(match.group(1) + match.group(3) + match.group(5) + eol)
                last_indent, last_prefix = match.group(1), match.group(2)
                break
        else:
            replacement_lines.append(text + eol)
    if "".join(replacement_lines) == original:
        return 0
    sel_start_column = ed.column(sel_start)
    _apply_lines(ed, start, working_end, replacement_lines)
    _restore_line_selection(ed, sel_start, sel_end, start, end, working_end,
                            sel_start_column <= len(last_indent), -_byte_len(last_prefix))
    ed.setXOffset(x_offset)
    return _byte_len("".join(replacement_lines)) - (working_end - start)


def _comment_block(ed, info, start, end):
    if _is_rectangle(ed):
        _comment_rectangle(ed, info["block"][0])
        return
    prefix, suffix = info["block"][0]
    x_offset = ed.xOffset()
    sel_start, sel_end = ed.selectionStart(), ed.selectionEnd()
    # Insert rather than replace the whole range, so markers survive.
    ed.beginUndoAction()
    try:
        _replace(ed, end, end, suffix)
        _replace(ed, start, start, prefix)
    finally:
        ed.endUndoAction()
    ed.setSel(sel_start + _byte_len(prefix), sel_end + _byte_len(prefix))
    ed.setXOffset(x_offset)


def _selection_delimiter_positions(ed, start, end, prefix, suffix):
    """Handles /*|abc|*/  |/*abc*/|  |/*abc|*/  /*|abc*/| ('|' = selection)."""
    plen, slen = _byte_len(prefix), _byte_len(suffix)
    p_start = None
    if start >= plen and _text(ed, start - plen, start) == prefix:
        p_start, p_end = start - plen, start
    elif start + plen < end and _text(ed, start, start + plen) == prefix:
        p_start, p_end = start, start + plen
    if p_start is None:
        return None
    if end < ed.length() - slen and _text(ed, end, end + slen) == suffix:
        s_start, s_end = end, end + slen
    elif p_end <= end - slen and _text(ed, end - slen, end) == suffix:
        s_start, s_end = end - slen, end
    else:
        return None
    return p_start, p_end, s_start, s_end


def _uncomment_block(ed, info, start, end):
    """Returns the change in document size (bytes, never positive)."""
    if _is_rectangle(ed):
        _uncomment_rectangle(ed, info, _uncomment_block)
        return 0
    for prefix, suffix in info["block"]:
        positions = _selection_delimiter_positions(ed, start, end, prefix, suffix)
        if positions is None:
            continue
        p_start, p_end, s_start, s_end = positions
        x_offset = ed.xOffset()
        ed.beginUndoAction()
        try:
            _replace(ed, s_start, s_end, "")  # suffix first, keeps p_* valid
            _replace(ed, p_start, p_end, "")
        finally:
            ed.endUndoAction()
        ed.setSel(p_start, s_start - _byte_len(prefix))
        ed.setXOffset(x_offset)
        return (s_start - s_end) + (p_start - p_end)
    return 0


# ---- text conversion ----------------------------------------------------

def title_case(text):
    return "".join(m.group(1) + m.group(2)[0].upper() + m.group(2)[1:]
                   for m in re.finditer(r"(\s*)(\S+)", text))


def to_hex(text):
    return text.encode("utf-8").hex()


def from_hex(text):
    return bytes.fromhex(text).decode("utf-8")


def convert_selection_by_line(ed, converter):
    """_do_cmd_convertCaseByLine: one line at a time keeps markers and
    lets str methods handle non-ASCII case mapping."""
    if _is_rectangle(ed):
        _convert_rectangle(ed, converter)
        return
    sel_start, sel_end = ed.selectionStart(), ed.selectionEnd()
    ed.beginUndoAction()
    try:
        for line in range(ed.lineFromPosition(sel_start), ed.lineFromPosition(sel_end) + 1):
            line_start = ed.getLineSelStartPosition(line)
            line_end = min(ed.lineEndPosition(line), ed.getLineSelEndPosition(line))
            if line_start < 0:
                continue
            text = _text(ed, line_start, line_end)
            fixed = converter(text)
            _replace(ed, line_start, line_end, fixed)
            sel_end += _byte_len(fixed) - _byte_len(text)
    finally:
        ed.endUndoAction()
    ed.setSel(sel_start, sel_end)


def _classify_ws(text, tab_width):
    """(raw leading whitespace chars, effective column width)."""
    raw = effective = 0
    for ch in text:
        if ch == " ":
            effective += 1
        elif ch == "\t":
            effective = (effective // tab_width + 1) * tab_width
        else:
            break
        raw += 1
    return raw, effective


def _tabify_line(text, tab_width):
    raw, effective = _classify_ws(text, tab_width)
    tabs, spaces = divmod(effective, tab_width)
    return "\t" * tabs + " " * spaces + text[raw:]


def _untabify_line(text, tab_width):
    return text.expandtabs(tab_width)


def tabify(ed, tab_width):
    _tabify_region(ed, tab_width, _tabify_line)


def untabify(ed, tab_width):
    _tabify_region(ed, tab_width, _untabify_line)


def _tabify_region(ed, tab_width, repl):
    """No selection: whole buffer (Komodo 7+). Tabify only touches leading
    whitespace, untabify every tab on the line."""
    if ed.length() == 0:
        return
    caret_line = ed.lineFromPosition(ed.currentPos())
    caret_column = ed.column(ed.currentPos())
    if ed.selectionStart() == ed.selectionEnd():
        lines = range(ed.lineCount())
        bounds = lambda n: (ed.positionFromLine(n), ed.lineEndPosition(n))  # noqa: E731
    else:
        lines = range(ed.lineFromPosition(ed.selectionStart()),
                      ed.lineFromPosition(ed.selectionEnd()) + 1)
        bounds = lambda n: (ed.getLineSelStartPosition(n), ed.getLineSelEndPosition(n))  # noqa: E731
    ed.beginUndoAction()
    try:
        for line in lines:
            start, end = bounds(line)
            if start < 0 or start == end:
                continue
            text = _text(ed, start, end)
            new = repl(text, tab_width)
            if new != text:
                _replace(ed, start, end, new)
    finally:
        ed.endUndoAction()
    ed.gotoPos(ed.findColumn(caret_line, caret_column))


def join_lines(ed):
    """_do_cmd_join: join the caret line with the next, one space between."""
    ed.beginUndoAction()
    try:
        line = ed.lineFromPosition(ed.currentPos())
        line_end = ed.lineEndPosition(line)
        if _text(ed, ed.currentPos(), line_end).strip():
            ed.lineEnd()  # mid-line: act as if at the end of it
        whitespace_to_left = ed.charAt(ed.currentPos() - 1) == ord(" ")
        ed.lineEnd()
        start = end = ed.currentPos()
        buffer_end = ed.textLength()
        line_start = ed.positionFromLine(ed.lineFromPosition(start))
        if _text(ed, line_start, start).strip():
            while start >= line_start + 1 and ed.charAt(start - 1) == ord(" "):
                start -= 1
            replacement = " "
        else:
            replacement = ""
        while end < buffer_end and chr(ed.charAt(end) & 0xFF) in " \r\n":
            end += 1
        _replace(ed, start, end, replacement)
        ed.gotoPos(ed.targetEnd() if whitespace_to_left else ed.targetStart())
    finally:
        ed.endUndoAction()


def remove_trailing_whitespace(ed):
    """Selection only if there is one, else the whole document."""
    selection = ed.selectionStart() != ed.selectionEnd()
    if selection:
        start_line = ed.lineFromPosition(ed.selectionStart())
        start_column = ed.column(ed.selectionStart())
        end_line = ed.lineFromPosition(ed.selectionEnd())
        end_column = ed.column(ed.selectionEnd())
    else:
        start_line, end_line = 0, ed.lineCount() - 1
    ed.beginUndoAction()
    try:
        for line in range(start_line, end_line + 1):
            start, end = ed.positionFromLine(line), ed.lineEndPosition(line)
            text = _text(ed, start, end)
            if text != text.rstrip():
                _replace(ed, start, end, text.rstrip())
    finally:
        ed.endUndoAction()
    if selection:
        ed.setSel(ed.findColumn(start_line, start_column), ed.findColumn(end_line, end_column))


def clean_line_endings(ed):
    """koDocument.cleanLineEndings: every EOL to the document's mode."""
    ed.convertEOLs(ed.eOLMode())


# SCI_GETEOLMODE -> line terminator.
_EOL_STRINGS = {0: "\r\n", 1: "\r", 2: "\n"}
_WHITESPACE = "\t\n\x0b\x0c\r "  # not string.whitespace (Komodo bug 81316)


def reflow_paragraph(ed, width):
    """_do_cmd_editReflow: rewrap the selected lines, or with no selection
    the caret line plus the following lines of the same paragraph (same
    style, congruent indent; see reflow.Para.accept), to `width` columns.
    The caret stays after the same number of non-whitespace characters.
    Lines starting inside a JavaScript/CSS/PHP block comment are
    reflow.BlockCommentLines, so " * " continues as the comment indent."""
    sel_start, sel_end = ed.selectionStart(), ed.selectionEnd()
    start_line = ed.lineFromPosition(sel_start)
    target_start = ed.positionFromLine(start_line)
    comment_ranges = ed.block_comment_ranges() if hasattr(ed, "block_comment_ranges") else []

    def line_text(line):
        return _text(ed, ed.positionFromLine(line), ed.lineEndPosition(line))

    def get_line(line):
        """reflow.getLine: the style at the line's first position decides."""
        text = reflow.Line(line_text(line))
        pos = ed.positionFromLine(line)
        if any(start <= pos < end for start, end in comment_ranges):
            return reflow.BlockCommentLine(text)
        return text

    # A selection ending at the start of a blank line must not pull in
    # the next paragraph.
    stepped_back = (ed.column(sel_end) == 0 and sel_end != 0 and sel_end != sel_start
                    and not line_text(ed.lineFromPosition(sel_end)).strip())
    if stepped_back:
        sel_end -= 1
    end_line = ed.lineFromPosition(sel_end)
    if sel_end != sel_start and ed.column(sel_end) == 0:
        end_line -= 1

    reflow_line = get_line(end_line)
    para = reflow.Para(reflow_line)
    if sel_end == sel_start:
        style = ed.styleAt(ed.lineEndPosition(end_line) - 1)
        while end_line + 1 < ed.lineCount():
            next_start = ed.positionFromLine(end_line + 1)
            next_text = line_text(end_line + 1)
            offsets = [next_start + _byte_len(next_text[:i]) for i, ch in enumerate(next_text)
                       if ch not in " \t"]
            if any(ed.styleAt(pos) != style for pos in offsets):
                break
            next_line = get_line(end_line + 1)
            if not para.accept(next_line):
                break
            para.append(next_line)
            end_line += 1

    target_end = ed.lineEndPosition(end_line)
    start = ed.positionFromLine(start_line)
    end = min(ed.textLength(), target_end)
    caret = ed.currentPos()
    had_whitespace_to_left = (ed.anchor() <= caret and caret > 0
                              and _text(ed, ed.positionBefore(caret), caret) in (" ", "\t"))
    if end <= start:
        return
    text = _text(ed, start, end)
    num_chars = len("".join(_text(ed, target_start, caret).split()))

    tab_width = ed.tabWidth()
    reflowed = reflow.reflow(text.expandtabs(tab_width), width, _EOL_STRINGS[ed.eOLMode()],
                             isBlockComment=getattr(reflow_line, "isBlockComment", False))
    if ed.useTabs():
        lines = reflowed.splitlines(True)
        reflowed = "".join(_tabify_line(line, tab_width) if line else line for line in lines)
    if _text(ed, target_start, target_end) == reflowed:
        return
    _replace(ed, target_start, target_end, reflowed)

    skipped = i = 0
    while skipped < num_chars and i < len(reflowed):
        if reflowed[i] not in _WHITESPACE:
            skipped += 1
        i += 1
    if had_whitespace_to_left:
        i += 1
    pos = min(ed.textLength(), target_start + _byte_len(reflowed[:i]))
    if stepped_back:
        pos = min(ed.textLength(), ed.positionFromLine(ed.lineFromPosition(pos) + 1))
    ed.setEmptySelection(pos)
    ed.setXOffset(0)


# ---- navigation ---------------------------------------------------------

def move_current_line_to_top(ed):
    first_visible = ed.firstVisibleLine()
    current = ed.visibleFromDocLine(ed.lineFromPosition(ed.currentPos()))
    ed.lineScroll(0, current - first_visible)


def _is_header(ed, line):
    return ed.foldLevel(line) & FOLDLEVELHEADERFLAG


def _level(ed, line):
    return ed.foldLevel(line) & FOLDLEVELNUMBERMASK


def _closest_fold_line(ed, line, ancestor=0):
    """Closest header line (preferring up) at `line`'s fold level, going
    `ancestor` levels up the hierarchy when there is none."""
    initial = line
    level = _level(ed, line) - ancestor
    if level <= FOLDLEVELBASE:
        return None
    while not _is_header(ed, line) or _level(ed, line) != level:
        if line == 0 or _level(ed, line) < level:
            line = initial
            while not _is_header(ed, line) or _level(ed, line) != level:
                if line >= ed.lineCount() or _level(ed, line) < level:
                    return _closest_fold_line(ed, initial, ancestor + 1)
                line += 1
            return line
        line -= 1
    return line


def _jump_to_sibling_fold(ed, delta, end_line):
    line = ed.lineFromPosition(ed.currentPos())
    if line == end_line:
        return
    closest = _closest_fold_line(ed, line)
    if closest is None:
        ed.gotoLine(end_line)
        return
    desired = _level(ed, closest)
    line += delta
    while not _is_header(ed, line) or _level(ed, line) > desired:
        if line == end_line:
            return
        line += delta
    if _level(ed, line) == desired:
        ed.gotoLine(line)


def jump_to_previous_fold(ed):
    _jump_to_sibling_fold(ed, -1, 0)


def jump_to_next_fold(ed):
    _jump_to_sibling_fold(ed, 1, ed.lineCount())


def jump_to_parent_fold(ed):
    line = ed.lineFromPosition(ed.currentPos())
    level = _level(ed, line)
    if level <= FOLDLEVELBASE:
        return
    while not _is_header(ed, line) or _level(ed, line) > level - 1:
        if line == 0:
            return
        line -= 1
    ed.gotoLine(line)


def fold_expand(ed):
    """_do_cmd_foldExpand."""
    line = ed.lineFromPosition(ed.currentPos())
    if _is_header(ed, line) and not ed.foldExpanded(line):
        ed.toggleFold(line)


def fold_expand_recursive(ed):
    """_do_cmd_foldExpandRecursive: everything under the current level."""
    line = ed.lineFromPosition(ed.currentPos())
    if _is_header(ed, line):
        if not ed.foldExpanded(line):
            ed.toggleFold(line)
        line += 1
    elif _level(ed, line) == FOLDLEVELBASE:
        return
    level = _level(ed, line)
    count = ed.lineCount()
    while line < count and _level(ed, line) >= level:
        if _is_header(ed, line) and not ed.foldExpanded(line):
            ed.toggleFold(line)
        line += 1


def fold_collapse(ed):
    """_do_cmd_foldCollapse: the fold the caret is in (or heads)."""
    line = ed.lineFromPosition(ed.currentPos())
    while not _is_header(ed, line):
        if line == 0 or not ed.foldExpanded(line):
            return
        line -= 1
    ed.toggleFold(line)
    ed.gotoLine(line)


def fold_collapse_recursive(ed):
    """_do_cmd_foldCollapseRecursive: the enclosing fold and all inside."""
    line = ed.lineFromPosition(ed.currentPos())
    if _level(ed, line) == FOLDLEVELBASE:
        if not _is_header(ed, line):
            return
    else:
        while not _is_header(ed, line):
            if line == 0:
                return
            line -= 1
    last = ed.lastChild(line, -1)
    for each in range(last - 1, line - 1, -1):
        if _is_header(ed, each) and ed.foldExpanded(each):
            ed.toggleFold(each)
    ed.gotoLine(line)


def fold_toggle(ed):
    """_do_cmd_foldToggle."""
    line = ed.lineFromPosition(ed.currentPos())
    if _is_header(ed, line):
        if not ed.foldExpanded(line):
            ed.toggleFold(line)
        else:
            fold_collapse(ed)


# ---- bookmarks ----------------------------------------------------------

# ko.markers MARKNUM_BOOKMARK0..9: the quick bookmarks' numbered markers.
QUICK_BOOKMARK_MARKERS = {1: 7, 2: 8, 3: 9, 4: 11, 5: 12, 6: 14, 7: 15, 8: 16, 9: 17, 0: 18}


def _define_xpm_marker(ed, marker, path, margin):
    """The PySide bindings of markerDefinePixmap/markerDefineRGBAImage
    are broken (NameError at call time), so Qt decodes the XPM and the
    RGBA bytes go through send(); Scintilla copies them immediately."""
    image = QImage(path).convertToFormat(QImage.Format.Format_RGBA8888)
    pixels = ctypes.create_string_buffer(bytes(image.constBits()), image.sizeInBytes())
    ed.rGBAImageSetWidth(image.width())
    ed.rGBAImageSetHeight(image.height())
    ed.send(int(Scintilla.Message.MarkerDefineRGBAImage), marker, ctypes.addressof(pixels))
    ed.setMarginMaskN(margin, ed.marginMaskN(margin) | (1 << marker))


def setup_bookmark_marker(ed, margin):
    """markers.js: bookmark.xpm, and bookmark_<n>.xpm for the quick
    bookmarks, as pixmap markers."""
    _define_xpm_marker(ed, MARKNUM_BOOKMARK, BOOKMARK_XPM_PATH, margin)
    for number, marker in QUICK_BOOKMARK_MARKERS.items():
        _define_xpm_marker(ed, marker, os.path.join(SKIN_DIR, f"bookmark_{number}.xpm"), margin)


def quick_bookmark_line(ed, number):
    """editor.js getValidMarkerLine: the line of quick bookmark `number`,
    or None."""
    handle = getattr(ed, "quick_bookmarks", {}).get(number)
    if handle is None:
        return None
    line = ed.markerLineFromHandle(handle)
    if line < 0:
        del ed.quick_bookmarks[number]
        return None
    return line


def toggle_quick_bookmark(ed, number):
    """editor.js toggleQuickBookmark: set quick bookmark `number` on the
    caret's line, moving it from another line; on its own line, remove it."""
    if not hasattr(ed, "quick_bookmarks"):
        ed.quick_bookmarks = {}
    line = ed.lineFromPosition(ed.currentPos())
    handle = ed.quick_bookmarks.pop(number, None)
    if handle is not None:
        previous = ed.markerLineFromHandle(handle)
        ed.markerDeleteHandle(handle)
        if previous == line:
            return
    ed.quick_bookmarks[number] = ed.markerAdd(line, QUICK_BOOKMARK_MARKERS[number])


def goto_quick_bookmark(ed, number):
    """goToQuickBookmark (ko/editor gotoLine)."""
    line = quick_bookmark_line(ed, number)
    if line is not None:
        ed.ensureVisibleEnforcePolicy(line)
        ed.gotoLine(line)


def toggle_bookmark(ed):
    line = ed.lineFromPosition(ed.currentPos())
    if ed.markerGet(line) & (1 << MARKNUM_BOOKMARK):
        ed.markerDelete(line, MARKNUM_BOOKMARK)
    else:
        ed.markerAdd(line, MARKNUM_BOOKMARK)


def remove_all_bookmarks(ed):
    ed.markerDeleteAll(MARKNUM_BOOKMARK)


def goto_next_bookmark(ed):
    """Returns False (Komodo: 'No next bookmark can be found') if there is
    no other bookmarked line."""
    this_line = ed.lineFromPosition(ed.selectionStart())
    mask = 1 << MARKNUM_BOOKMARK
    line = ed.markerNext(this_line + 1, mask)
    if line < 0:
        line = ed.markerNext(0, mask)
    return _goto_bookmark(ed, line, this_line)


def goto_previous_bookmark(ed):
    this_line = ed.lineFromPosition(ed.selectionStart())
    mask = 1 << MARKNUM_BOOKMARK
    line = ed.markerPrevious(this_line - 1, mask)
    if line < 0:
        line = ed.markerPrevious(ed.lineCount() - 1, mask)
    return _goto_bookmark(ed, line, this_line)


def _goto_bookmark(ed, line, this_line):
    if line < 0 or line == this_line:
        return False
    ed.ensureVisibleEnforcePolicy(line)
    ed.gotoLine(line)
    return True


# Cut, copy and undo (koScintillaController.do_cmd_cut/copy/undo) ----------

_SCI_EOL = {0: "\r\n", 1: "\r", 2: "\n"}  # SC_EOL_CRLF, SC_EOL_CR, SC_EOL_LF


def _line_span(ed):
    line = ed.lineFromPosition(ed.currentPos())
    return line, ed.positionFromLine(line), ed.positionFromLine(line + 1)


def copy(ed, smart):
    """With a selection, copy it. Without one and with
    editSmartCutCopyWithoutSelection (`smart`), copy the current line
    (adding an EOL on a last line that has none) and leave the caret at
    the line's start."""
    if not ed.selectionEmpty():
        ed.copy()
        return
    if not smart:
        return
    line, start, next_start = _line_span(ed)
    text = _text(ed, start, next_start)
    if ed.lineEndPosition(line) == next_start:
        text += _SCI_EOL.get(ed.eOLMode(), "\n")
    QGuiApplication.clipboard().setText(text)
    ed.setEmptySelection(start)
    ed.chooseCaretX()
    ed.last_cut_position = None


def cut(ed, smart):
    """With a selection, cut it. Without one and with `smart`, cut the
    current line; cutting again at the same place adds the next line to
    the clipboard (koScintillaController._doSmartCut)."""
    if not ed.selectionEmpty():
        ed.cut()
        ed.last_cut_position = None
        return
    if not smart:
        return
    pos = ed.currentPos()
    if pos == ed.textLength() and ed.column(pos) == 0:
        return  # nothing to cut at the end of the file
    line, start, next_start = _line_span(ed)
    ed.beginUndoAction()
    try:
        if ed.lineEndPosition(line) == next_start:
            # The last line has no EOL: unlike copy, cut can append one.
            eol = _SCI_EOL.get(ed.eOLMode(), "\n")
            ed.insertText(ed.length(), eol)
            next_start += _byte_len(eol)
        text = _text(ed, start, next_start)
        _replace(ed, start, next_start, "")
        if getattr(ed, "last_cut_position", None) != ed.currentPos():
            ed.cut_buffer = text  # a first cut
            ed.last_cut_position = ed.currentPos()
        else:
            ed.cut_buffer += text  # cut again: collect the lines
        QGuiApplication.clipboard().setText(ed.cut_buffer)
        ed.chooseCaretX()
    finally:
        ed.endUndoAction()


def undo(ed):
    """Undo; after a line cut the caret returns to where the cut was."""
    if ed.autoCActive():
        ed.autoCCancel()
        return
    if ed.callTipActive():
        ed.callTipCancel()
        return
    target = getattr(ed, "last_cut_position", None)
    if target is not None and ed.currentPos() != target:
        target = None
    ed.undo()
    if target:
        ed.setEmptySelection(target)


# Brace highlighting (SciMoz::BraceMatch, src/SciMoz/nsSciMoz.cxx) ---------

BRACES = "[](){}"


def find_matching_brace(ed):
    """SciMoz::FindMatchingBracePosition, sloppy: a brace before the
    caret, else one after it. Returns (brace, opposite), -1 for none."""
    pos = ed.currentPos()
    length = ed.length()
    brace = -1
    if length > 0 and pos > 0 and ed.positionBefore(pos) == pos - 1:
        if chr(ed.charAt(pos - 1) & 0xFF) in BRACES:
            brace = pos - 1
    if brace < 0 and pos < length and chr(ed.charAt(pos) & 0xFF) in BRACES:
        brace = pos
    if brace < 0:
        return -1, -1
    return brace, ed.braceMatch(brace, 0)


def brace_match(ed):
    """SciMoz::BraceMatch: highlight the brace at the caret and its match
    (or mark it bad), and the indentation guide between them. Python's
    ":" mode needs Komodo's Python lexer's fold levels and isn't ported."""
    brace, opposite = find_matching_brace(ed)
    if brace != -1 and opposite == -1:
        ed.braceBadLight(brace)
        ed.setHighlightGuide(0)
        return
    ed.braceHighlight(brace, opposite)
    if brace == -1:
        ed.setHighlightGuide(0)
    else:
        ed.setHighlightGuide(min(ed.column(brace), ed.column(opposite)))


def _matching_brace_position(ed):
    """koLanguageCommandHandler._findMatchingBracePosition (sloppy, no
    XML tag or Python ":" matching): (brace, opposite, is_inside)."""
    pos = ed.currentPos()
    length = ed.length()
    brace, after = -1, True
    if pos > 0 and ed.positionBefore(pos) == pos - 1 and chr(ed.charAt(pos - 1) & 0xFF) in BRACES:
        brace = pos - 1
    elif 0 <= pos < length and chr(ed.charAt(pos) & 0xFF) in BRACES:
        brace, after = pos, False
    if brace < 0:
        return -1, -1, False
    opposite = ed.braceMatch(brace, 0)
    return brace, opposite, after if opposite > brace else not after


def go_matching_brace(ed, select):
    """koLanguageCommandHandler._goMatchingBrace: move the caret to the
    matching brace (cmd_jumpToMatchingBrace) or select up to it
    (cmd_selectToMatchingBrace). Caret positions keep the side of the
    braces the caret was on."""
    brace, opposite, inside = _matching_brace_position(ed)
    if inside:
        if opposite > brace:
            brace += 1
        else:
            opposite += 1
    elif opposite > brace:
        opposite += 1
    else:
        brace += 1
    if opposite >= 0:
        ed.ensureVisibleEnforcePolicy(ed.lineFromPosition(opposite))
        ed.setSel(brace if select else opposite, opposite)
        ed.scrollCaret()
    ed.chooseCaretX()


def block_select(ed):
    """koLanguageCommandHandler._do_cmd_blockSelect: grow the selection
    to the enclosing fold block, or the whole document. Returns False if
    the buffer has no fold levels (Komodo alerts then)."""
    start_line = ed.lineFromPosition(ed.selectionStart())
    end_line = ed.lineFromPosition(ed.selectionEnd())
    ed.colourise(0, -1)
    if not (ed.foldLevel(start_line) & FOLDLEVELHEADERFLAG) or \
            ed.lastChild(start_line, -1) == end_line - 1:
        start_line = ed.foldParent(start_line)
    if start_line >= 0 and ed.foldLevel(start_line) & FOLDLEVELHEADERFLAG:
        end_line = ed.lastChild(start_line, -1)
        ed.setSel(ed.positionFromLine(end_line + 1), ed.positionFromLine(start_line))
    else:
        ed.selectAll()
    ed.ensureVisibleEnforcePolicy(max(start_line, 0))
    return True


DELIMITED_BLOCK_DELIMITERS = "'\"`([{"


def delimited_block_select(ed, delimiters=DELIMITED_BLOCK_DELIMITERS, xml=False):
    """koLanguageCommandHandler._do_cmd_delimitedBlockSelect: select the
    text inside the nearest delimiters, then the delimiters themselves,
    then the text inside the enclosing ones, and so on."""
    s, e = ed.selectionStart(), ed.selectionEnd()
    if s == 0:
        return

    def char(pos):
        return chr(ed.charAt(pos) & 0xFF)

    ch_prev = char(ed.positionBefore(s))
    if ed.lineFromPosition(s) != ed.lineFromPosition(e):
        delimiters = re.sub(r"[^(\[{<]", "", delimiters)
    if xml:
        delimiters = "<" if ch_prev == ">" else delimiters + "<>"
    end_delimiters = {"(": ")", "[": "]", "{": "}", "<": ">", ">": "<"}
    if s != e and ch_prev in delimiters:
        ed.setSel(e + 1, s - 1)
        return
    ignore = {"(": 0, "[": 0, "{": 0}
    delimiter = None
    while s > 0:
        ch = char(ed.positionBefore(s))
        if ch in delimiters and not ignore.get(ch, 0):
            delimiter = end_delimiters.get(ch, ch)
            if xml and ch == "<":
                s = ed.positionBefore(s)
            break
        elif ch in delimiters:
            ignore[ch] -= 1
        elif ch in end_delimiters.values():
            for key in ignore:
                if end_delimiters[key] == ch:
                    ignore[key] += 1
                    break
        s = ed.positionBefore(s)
    length = ed.length()
    while e < length - 1:
        ch = char(e)
        if ch == delimiter:
            if xml and ch == ">":
                e = ed.positionAfter(e)
            break
        e = ed.positionAfter(e)
    ed.setSel(e, s)


# incremental_search.FIND_HIGHLIGHT_INDICATOR.
FIND_INDICATORS = (27,)


def cancel(ed):
    """viewManager.do_cmd_cancel (Esc, Edit > Find > Clear Search
    Highlighting): cancel a calltip or completion list, else clear find
    highlighting and harden the soft characters after the caret."""
    if ed.callTipActive():
        ed.callTipCancel()
    elif ed.autoCActive():
        ed.autoCCancel()
    else:
        for indicator in FIND_INDICATORS:
            ed.setIndicatorCurrent(indicator)
            ed.indicatorClearRange(0, ed.length())
        from qtedit import soft_chars, tabstops
        pos = ed.currentPos()
        soft_chars.harden(ed, pos, soft_chars.soft_end(ed, pos))
        tabstops.clear_info(ed)


def add_next_word_to_caret_set(ed):
    """editor.js do_cmd_addNextWordToCaretSet (Ctrl+D): select the next
    occurrence of the selection (or the word at the caret) as an extra
    selection; whole words when starting from an empty or word selection."""
    if ed.selectionMode() == 1 and ed.lineFromPosition(ed.selectionStart()) != \
            ed.lineFromPosition(ed.selectionEnd()):
        return
    ed.targetWholeDocument()
    if ed.selections() == 1:
        flags = Scintilla.FindOption.MatchCase
        start, end = ed.selectionStart(), ed.selectionEnd()
        text = bytes(ed.textRange(start, end)).decode("utf-8", "replace")
        if start == end or (ed.isRangeWord(start, end) and re.fullmatch(r"\w+", text)):
            flags |= Scintilla.FindOption.WholeWord
        ed.caret_set_search_flags = int(flags)
    ed.setSearchFlags(getattr(ed, "caret_set_search_flags", int(Scintilla.FindOption.MatchCase)))
    ed.multipleSelectAddNext()


def remove_prev_word_in_caret_set(ed):
    """editor.js do_cmd_removePrevWordInCaretSet (Ctrl+Shift+D)."""
    if ed.selections() > 1:
        ed.dropSelectionN(ed.selections() - 1)


_LAST_WORD_RE = re.compile(r"(\w*)$")


def _prev_word(ed):
    pos = ed.currentPos()
    start = ed.positionFromLine(ed.lineFromPosition(pos))
    line = bytes(ed.textRange(start, pos)).decode("utf-8", "replace") if pos > start else ""
    return _LAST_WORD_RE.search(line).group(1)


def _words_for(ed, word):
    """_getwords: the buffer's words starting with `word`, nearest
    before the caret first, then those after it, then `word` itself."""
    if not word:
        return []
    pos = ed.currentPos()
    before = bytes(ed.textRange(0, pos)).decode("utf-8", "replace") if pos else ""
    after = bytes(ed.textRange(pos, ed.length())).decode("utf-8", "replace") if pos < ed.length() else ""
    pattern = re.compile(r"\b" + re.escape(word) + r"\w+\b")
    found = pattern.findall(before)[::-1] + pattern.findall(after)
    if not found:
        return []
    words = list(dict.fromkeys(found))
    words.append(word)
    return words


def complete_word(ed, backwards=False):
    """koLanguageCommandHandler._doCompleteWord (cmd_completeWord,
    IDLE's AutoExpand): the word before the caret becomes the next (or
    previous) word of the buffer it starts; repeating cycles. False when
    there is none."""
    pos = ed.currentPos()
    line = ed.lineFromPosition(pos)
    start, end = ed.positionFromLine(line), ed.lineEndPosition(line)
    current_line = bytes(ed.textRange(start, end)) if end > start else b""
    state = getattr(ed, "_complete_word_state", None)
    if state and state[2] == pos and state[3] == current_line:
        words, index = state[0], state[1]
    else:
        words, index = _words_for(ed, _prev_word(ed)), 0
    if not words:
        return False
    word = _prev_word(ed)
    ed.setAnchor(pos - len(word.encode("utf-8")))
    ed.replaceSel("")
    if backwards:
        new_word = words[(index - 2) % len(words)]
        index = (index - 1) % len(words)
    else:
        new_word = words[index]
        index = (index + 1) % len(words)
    ed.replaceSel(new_word)
    pos = ed.currentPos()
    line = ed.lineFromPosition(pos)
    start, end = ed.positionFromLine(line), ed.lineEndPosition(line)
    ed._complete_word_state = (words, index, pos, bytes(ed.textRange(start, end)) if end > start else b"")
    ed.scrollCaret()
    return True


_WORD_CHAR_RE = re.compile(r"\w")


def _tab(ed, method, reposition_caret):
    """SCI_TAB / SCI_BACKTAB. Without repositionCaretAfterTab the caret's
    remembered column stays (Komodo replaces the selection instead, which
    doesn't move it): a sticky caret keeps Scintilla from choosing it anew."""
    if reposition_caret:
        method()
        return
    sticky = ed.caretSticky()
    ed.setCaretSticky(int(Scintilla.CaretSticky.On))
    try:
        method()
    finally:
        ed.setCaretSticky(sticky)


def dedent(ed, reposition_caret=True):
    """cmd_dedent (Shift+Tab)."""
    _tab(ed, ed.backTab, reposition_caret)


def indent(ed, tab_completes=False, reposition_caret=True):
    """koLanguageCommandHandler._continue_cmd_indent (Tab): the next
    tabstop field if one is in sight, else complete the word before the
    caret (editTabCompletes), else indent; repositionCaretAfterTab
    (`reposition_caret`) makes the indented column the one Up/Down keep."""
    from qtedit import tabstops
    sel_start, sel_end = ed.selectionStart(), ed.selectionEnd()
    one_line = ed.lineFromPosition(sel_start) == ed.lineFromPosition(sel_end)
    if (one_line or tabstops.visible_tabstop_in_sight(ed, sel_end)) and tabstops.move_to_next(ed):
        return
    if sel_start == sel_end and ed.selectionMode() != int(Scintilla.SelectionMode.Lines) and tab_completes:
        pos = ed.currentPos()
        before = ed.positionBefore(pos)
        char = bytes(ed.textRange(before, pos)).decode("utf-8", "replace") if pos > 0 else ""
        if char and _WORD_CHAR_RE.match(char) and complete_word(ed):
            return
    _tab(ed, ed.tab, reposition_caret)


# ---- line transposition (koScintillaController) -------------------------

def transpose_line(ed, up):
    """_do_cmd_lineTransposeUp / Down: the selected lines, or the caret's
    line keeping its column, move past the line above / below."""
    if ed.selections() > 1:
        return False  # not for multiple or rectangular selections
    has_selection = ed.selectionStart() != ed.selectionEnd()
    line = ed.lineFromPosition(ed.currentPos())
    column = ed.currentPos() - ed.positionFromLine(line)
    ed.beginUndoAction()
    try:
        if up:
            ed.moveSelectedLinesUp()
        else:
            ed.moveSelectedLinesDown()
        if not has_selection:
            target = max(0, min(ed.lineCount() - 1, line + (-1 if up else 1)))
            pos = ed.positionFromLine(target) + column
            ed.setSel(pos, pos)
    finally:
        ed.endUndoAction()
    return True


def selected_or_word(ed):
    """editor.js do_cmd_findNextSelected's pattern: the selection, else
    the word at the caret (wordLeft, then its word characters; the caret
    ends after them)."""
    if not ed.selectionEmpty():
        return bytes(ed.getSelText()).decode("utf-8", "replace").rstrip("\0")
    ed.wordLeft()
    start = ed.currentPos()
    end = ed.wordEndPosition(start, True)
    ed.gotoPos(end)
    return _text(ed, start, end)

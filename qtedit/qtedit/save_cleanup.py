"""Editor > Save Options: koDocument.save's cleaning before the write.

cleanLineEnds drops trailing whitespace (on the changed lines only with
cleanLineEnds_ChangedLinesOnly, and before the caret on its own line
only with cleanLineEnds_CleanCurrentLine) and surplus empty lines at
the end; ensureFinalEOL adds a missing final EOL. Languages where
trailing whitespace matters (langinfo has_significant_trailing_ws:
Markdown, diffs, ...) are left alone.

Komodo read these prefs from the global prefs only; here they come
from the document's prefs (which fall back to the project's and the
global ones), so a file's own settings, such as .editorconfig's
trim_trailing_whitespace and insert_final_newline, apply too.
"""
import difflib
import re

from qtedit import langinfo

_LINE_RE = re.compile(".*(?:\r\n|\n|$)")
_WS_RE = re.compile(".*?([ \t]*)(\r\n|\n|\r)?$", re.DOTALL)
_EOL_STRINGS = {0: "\r\n", 1: "\r", 2: "\n"}  # Scintilla's EOLMode values


def significant_trailing_ws(language):
    """koDocument.save: an unknown language is safe to clean."""
    try:
        info = langinfo.get_default_database().langinfo_from_komodo_lang(language)
    except Exception:
        return False
    return bool(getattr(info, "has_significant_trailing_ws", False))


def changed_lines(ondisk_text, text):
    """getChangedLinesWithTrailingWhitespace: the buffer's 0-based line
    numbers that differ from the file on disk."""
    old = ondisk_text.splitlines()
    new = text.splitlines()
    result = set()
    matcher = difflib.SequenceMatcher(a=old, b=new, autojunk=False)
    for tag, _i1, _i2, j1, j2 in matcher.get_opcodes():
        if tag in ("replace", "insert"):
            result.update(range(j1, j2))
    return result


def clean(ed, ensure_final_eol, clean_line_ends, clean_current_line=False, lines_to_strip=None):
    """koDocument._clean on a CodeEditor. lines_to_strip: the line
    numbers cleanLineEnds may touch (cleanLineEnds_ChangedLinesOnly),
    None for all. Keeps the caret and selection; one undo step."""
    text = ed.current_text()
    lines = _LINE_RE.findall(text)
    if lines and lines[-1] == "":
        lines.pop()
    eol = _EOL_STRINGS.get(ed.eOLMode(), "\n")
    if text.endswith(eol):
        # Scintilla has one more (empty) line after a final EOL.
        lines.append("")
    current = ed.currentPos()
    anchor = ed.anchor()
    current_line = ed.lineFromPosition(current)
    current_col = current - ed.positionFromLine(current_line)
    anchor_line = ed.lineFromPosition(anchor)
    anchor_col = anchor - ed.positionFromLine(anchor_line)
    no_selection = current == anchor
    changed = False
    ed.beginUndoAction()
    try:
        if ensure_final_eol and text and not text.endswith(eol):
            ed.insertText(ed.length(), eol)
            changed = True
        if clean_line_ends:
            for i in range(len(lines) - 1, -1, -1):
                trailing, line_eol = _WS_RE.match(lines[i]).groups()
                ws_len = len(trailing) if trailing and (lines_to_strip is None or i in lines_to_strip) else 0
                eol_len = len(line_eol) if line_eol and line_eol != eol else 0
                if not ws_len and not eol_len:
                    continue
                line_end = ed.lineEndPosition(i)
                start = line_end - ws_len
                end = line_end + eol_len
                if not clean_current_line and i == current_line and start < current:
                    start = current
                if start >= end and not eol_len:
                    continue
                ed.setTargetRange(start, end)
                ed.replaceTarget(len(eol) if eol_len else 0, eol if eol_len else "")
                changed = True
            changed |= _drop_trailing_empty_lines(ed, lines, current, clean_current_line, lines_to_strip)
    finally:
        ed.endUndoAction()
    if not changed:
        return False
    line_count = ed.lineCount()
    current_line = min(current_line, line_count - 1)
    anchor_line = min(anchor_line, line_count - 1)
    pos = min(ed.positionFromLine(current_line) + current_col, ed.lineEndPosition(current_line))
    if no_selection:
        ed.setSel(pos, pos)
    else:
        start = min(ed.positionFromLine(anchor_line) + anchor_col, ed.lineEndPosition(anchor_line))
        ed.setSel(start, pos)
    return True


def _drop_trailing_empty_lines(ed, lines, current, clean_current_line, lines_to_strip):
    """More than one empty line at the end becomes one, below the caret,
    the selection and any marked line."""
    if clean_current_line:
        first_deletable = 0
    else:
        first_deletable = ed.lineFromPosition(max(current, ed.selectionEnd())) + 1
    last_deletable = len(lines) - 1
    if lines_to_strip is not None:
        for i in range(last_deletable, first_deletable - 1, -1):
            if i not in lines_to_strip:
                if i == last_deletable:
                    return False
                first_deletable = i + 1
                break
    first_to_delete = first_deletable
    for i in range(last_deletable, first_deletable - 1, -1):
        if ed.markerGet(i) or (i < len(lines) and re.search(r"\S", lines[i])):
            first_to_delete = i + 1
            break
    if first_to_delete >= last_deletable:
        return False
    start = ed.positionFromLine(first_to_delete)
    end = ed.positionFromLine(last_deletable)
    if end <= start:
        return False
    ed.setTargetRange(start, end)
    ed.replaceTarget(0, "")
    return True


def clean_before_save(ed, ondisk_text=None):
    """What koDocument.save does with the prefs; ondisk_text (the saved
    file, None if there is none) for cleanLineEnds_ChangedLinesOnly."""
    prefs = ed.prefs
    ensure_final_eol = bool(prefs.get("ensureFinalEOL"))
    clean_line_ends = bool(prefs.get("cleanLineEnds"))
    if not (ensure_final_eol or clean_line_ends):
        return False
    if significant_trailing_ws(ed.language_name()):
        return False
    lines_to_strip = None
    if clean_line_ends and prefs.get("cleanLineEnds_ChangedLinesOnly") and ondisk_text is not None:
        lines_to_strip = changed_lines(ondisk_text, ed.current_text())
    return clean(ed, ensure_final_eol, clean_line_ends,
                 bool(prefs.get("cleanLineEnds_CleanCurrentLine")), lines_to_strip)

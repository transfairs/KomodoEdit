"""Komodo's matching XML/HTML tags:

- scimozindent.findMatchingTagPosition (src/editor/scimozindent.py), as
  koXMLLanguageBase.getMatchingTagInfo: where the start and end tag of
  the element at a position are
- views-buffer.p.xml _flashMatchingTag / clearMatchingTag: a click on a
  tag name marks the matching tag for showMatchingTags_clearInterval ms
  (showMatchingTagsOnClick, showMatchingTags_constrainSearchInViewPort)
- views-editor.p.xml onEditMatchingTags: selecting a tag name selects the
  matching tag's name as well, so both change together (editMatchingTags)
- views-buffer.p.xml _xmlTagsHighlightGuide: with the caret in a tag, the
  indentation guide between it and its matching tag lights up
- views-editor.p.xml onEditMatchingDelim: selecting the delimiter of a
  string (or another run of one style) selects the other one, so typing
  replaces both, once (editMatchingDelimiter)

Tags are matched by name (tagStartFromEndViaMatchingName and
tagEndFromStartViaMatchingName); Komodo tries Scintilla's fold levels
first for XML, which finds the same tags. Selecting an end tag's name
selects only the start tag's name, where Komodo took the start tag's
attributes too.
"""
import re

from qtedit import xml_indent
from qtedit.xml_indent import ETAGC, ETAGO, OPERATOR, STAGC, STAGO, STRING, TAGNAME, TAGSPACE, ATTRNAME
from pyside6_scintilla import colour_from_scintilla

# koILintResult.DECORATOR_TAG_MATCH_HIGHLIGHT (Default.ksf Indicators.tag_matching)
INDICATOR = 29
INDIC_PLAIN = 0

_START_TAG_STYLES = (STAGO, TAGNAME, TAGSPACE, ATTRNAME, OPERATOR, STRING, STAGC)
_END_TAG_STYLES = (ETAGO, ETAGC, TAGSPACE, TAGNAME)
_AMBIGUOUS_STYLES = (STAGO, TAGSPACE, TAGNAME)
_GUIDE_STYLES = (STAGO, TAGNAME, TAGSPACE, ATTRNAME, OPERATOR, STAGC, STRING, ETAGO, ETAGC)


def _style(ed, pos):
    return xml_indent._style(ed, pos)


def xml_rules(ed, pos):
    """languageObj.supportsXMLIndentHere: the indent rules of markup
    (its "name" and "isHTMLLanguage") at `pos`, or None."""
    if getattr(ed, "_udl_interpreter", None) is None:
        return None
    rules = ed.indent_rules(pos)
    return rules if rules.get("supportsSmartIndent") == "XML" else None


def _udl_family(style):
    from qtedit.udl import styles as udl_styles
    return udl_styles.family(style)


def _on_target_tag(ed, pos, styles, target):
    """koXMLLanguageBase._onTargetTag."""
    style = _style(ed, pos)
    if style not in styles:
        return False
    if style not in _AMBIGUOUS_STYLES:
        return True
    # Empty and full start tags begin alike: look for the tag's end.
    length = ed.length()
    pos += 1
    while pos < length:
        style = _style(ed, pos)
        if style == target:
            return True
        if style not in styles and _udl_family(ed.udl_style_at(pos)) == "M":
            return False
        pos += 1
    return False


def on_start_tag(ed, pos):
    return _on_target_tag(ed, pos, _START_TAG_STYLES, STAGC)


def on_end_tag(ed, pos):
    return _on_target_tag(ed, pos, _END_TAG_STYLES, ETAGC)


def _style_forwards(ed, style, pos):
    """findStyleForwards: the first position from `pos` with `style`."""
    length = ed.length()
    while pos < length:
        if _style(ed, pos) == style:
            return pos
        pos += 1
    return -1


def _style_backwards(ed, style, pos):
    while pos >= 0:
        if _style(ed, pos) == style:
            return pos
        pos -= 1
    return -1


def _start_from_end(ed, end_pos, first_visible):
    """tagStartFromEndViaMatchingName: (start-tag start, its ">", end-tag
    start, its ">") for the end tag at `end_pos`."""
    end_pos = _style_backwards(ed, ETAGO, end_pos)
    if end_pos == -1:
        return None
    if xml_indent._text(ed, end_pos, end_pos + 1) == b"/":
        end_pos -= 1
    start = xml_indent.start_tag_for_end_tag(ed, end_pos)
    if start is None or (first_visible is not None and start < first_visible):
        return None
    return (start, _style_forwards(ed, STAGC, start), end_pos, _style_forwards(ed, ETAGC, end_pos))


def _end_from_start(ed, start_pos, last_visible):
    """tagEndFromStartViaMatchingName."""
    start_pos = _style_backwards(ed, STAGO, start_pos)
    if start_pos == -1 or _style(ed, start_pos + 1) != TAGNAME:
        return None
    name = xml_indent._tag_name_at(ed, start_pos + 1)
    limit = ed.length() if last_visible is None else min(last_visible, ed.length())
    text = xml_indent._text(ed, 0, ed.length())
    pattern = re.compile(rb"</?" + re.escape(name) + rb"(?![\w\-:.])")
    count = 1
    for match in pattern.finditer(text, start_pos + 1 + len(name), limit):
        pos = match.start()
        if text[pos + 1:pos + 2] == b"/":
            if _style(ed, pos) == ETAGO:
                count -= 1
                if count == 0:
                    return (start_pos, _style_forwards(ed, STAGC, start_pos), pos,
                            _style_forwards(ed, ETAGC, pos))
            continue
        if _style(ed, pos) != STAGO:
            continue
        close = text.find(b">", pos)
        if close == -1 or text.find(b"<", pos + 1, close) != -1:
            return None  # _getCloseTagPos: another tag before the ">"
        if _style(ed, close) == STAGC:
            count += 1
    return None


def _visible_range(ed):
    first_line = ed.docLineFromVisible(ed.firstVisibleLine())
    last_line = ed.docLineFromVisible(ed.firstVisibleLine() + ed.linesOnScreen())
    return ed.positionFromLine(first_line), ed.lineEndPosition(last_line) + 1


def find_matching_tag(ed, caret, constrain_to_view=False):
    """findMatchingTagPosition: None, or (on the start tag, start-tag
    start, its ">", end-tag start, its ">")."""
    length = ed.length()
    if length == 0:
        return None
    if caret >= length:
        caret = length - 1
    pos = caret
    prev = max(pos - 1, 0)
    start_left = on_start_tag(ed, prev)
    start_right = pos < length and on_start_tag(ed, pos)
    end_left = on_end_tag(ed, prev)
    end_right = pos < length and on_end_tag(ed, pos)
    # Between two tags.
    if end_left and _style(ed, prev) == ETAGC:
        if start_right or end_right:
            start_right = end_right = False  # </a>|<b>: show <a>
            pos -= 1
    elif start_left and _style(ed, prev) == STAGC:
        if end_right:
            return None  # <a>|</b>
        if start_right:
            start_left = False  # <a>|<b>: show </b>
            pos += 1
    first_visible = last_visible = None
    if constrain_to_view:
        first_visible, last_visible = _visible_range(ed)
    if start_left or start_right:
        found = _end_from_start(ed, pos, last_visible)
        return (True,) + found if found else None
    if end_left or end_right:
        found = _start_from_end(ed, pos, first_visible)
        return (False,) + found if found else None
    return None


_RENAME_STYLES = (STAGO, TAGNAME, TAGSPACE, ATTRNAME, OPERATOR, STAGC, STRING, ETAGO, ETAGC)


def rename_tag(ed, message):
    """editor.js do_cmd_rename_tag: with the caret in a start or end tag,
    both tags' names selected (two selections), so typing renames the
    element. `message(text)` reports why it couldn't."""
    pos = ed.currentPos()
    if xml_rules(ed, pos) is None:
        message("Invalid context for renaming a tag")
        return False
    prev = ed.positionBefore(pos) if pos > 0 else 0
    style, prev_style = _style(ed, pos), _style(ed, prev)
    if prev_style not in _RENAME_STYLES and style not in _RENAME_STYLES:
        return False
    if prev_style in (STAGO, ETAGO):
        name_start = pos
    elif style in (STAGO, ETAGO):
        name_start = pos + 1
    else:
        name_start = None
        for p in range(prev - 1, -1, -1):
            if _style(ed, p) in (STAGO, ETAGO):
                name_start = p + 1
                break
            if _style(ed, p) not in _RENAME_STYLES:
                break
        if name_start is None:
            message("RenameTag: not in a start- or end-tag")
            return False
    name_end = name_start + 1
    while name_end < ed.length() and _style(ed, name_end) == TAGNAME:
        name_end += 1
    found = find_matching_tag(ed, name_start - 1)
    if not found:
        name = ed.textRange(name_start, name_end)
        message(f"RenameTag: Failed to find a matching tag for {name}")
        return False
    _at_start, s1, _s2, e1, _e2 = found
    s1 += 1
    e1 += 2
    if _style(ed, s1) != TAGNAME or _style(ed, e1) != TAGNAME:
        message("RenameTag: Can't find the start of a tagname")
        return False
    sn1, en1 = s1 + 1, e1 + 1
    length = ed.length()
    while sn1 <= length and _style(ed, sn1) == TAGNAME:
        sn1 += 1
    while en1 <= length and _style(ed, en1) == TAGNAME:
        en1 += 1
    ed.setSelection(sn1, s1)
    ed.addSelection(en1, e1)
    ed.setMainSelection(0)
    return True


# The editor's side ----------------------------------------------------------

def _setup_indicator(ed):
    from qtedit import schemes
    indic = schemes.current(getattr(ed, "prefs", None)).indicator("tag_matching")
    style, color, alpha, outline, under = indic or (INDIC_PLAIN, 0x0000FF, 100, 100, False)
    ed.indicSetStyle(INDICATOR, style)
    ed.indicSetFore(INDICATOR, colour_from_scintilla(int(color)))
    ed.indicSetAlpha(INDICATOR, alpha)
    ed.indicSetOutlineAlpha(INDICATOR, outline)
    ed.indicSetUnder(INDICATOR, under)


def clear(ed):
    """clearMatchingTag."""
    ed.setIndicatorCurrent(INDICATOR)
    ed.indicatorClearRange(0, ed.length())


def flash(ed, prefs):
    """_flashMatchingTag: after a click at the end of a tag name, mark the
    matching tag. Returns its (start, end) or None."""
    pos = ed.currentPos()
    if not prefs.get("showMatchingTagsOnClick") or xml_rules(ed, pos) is None:
        return None
    style = _style(ed, pos)
    prev_style = _style(ed, pos - 1) if pos else None
    if style == TAGNAME:
        pass
    elif pos == 0:
        return None
    elif prev_style == TAGNAME:
        pass  # at the end of a tag name
    elif prev_style == ETAGO and style == ETAGO:
        pass  # between "<" and "/"
    else:
        return None
    found = find_matching_tag(ed, pos, bool(prefs.get("showMatchingTags_constrainSearchInViewPort")))
    if not found:
        return None
    at_start, s1, s2, e1, e2 = found
    t1, t2 = (e1, e2 + 1) if at_start else (s1, s2 + 1)
    _setup_indicator(ed)
    clear(ed)
    ed.indicatorFillRange(t1, t2 - t1)
    return t1, t2


def clear_interval(prefs):
    try:
        return int(prefs.get("showMatchingTags_clearInterval") or 0)
    except (TypeError, ValueError):
        return 0


def _is_word_start(ed, pos):
    return ed.wordStartPosition(pos, True) == pos


def edit_matching_tag(ed, prefs):
    """onEditMatchingTags: a selected tag name gets the matching tag's
    name as a second selection. Returns whether it did."""
    if not prefs.get("editMatchingTags") or ed.selections() != 1:
        return False
    start, end = ed.selectionStart(), ed.selectionEnd()
    if (start == end or (start > 0 and _style(ed, start - 1) == TAGNAME)
            or _style(ed, start) != TAGNAME or _style(ed, end) == TAGNAME
            or not _is_word_start(ed, start) or ed.wordEndPosition(end, True) != end):
        return False
    if xml_rules(ed, start) is None:
        return False
    found = find_matching_tag(ed, start)
    if not found:
        return False
    at_start, s1, s2, e1, e2 = found
    if at_start and s1 <= start and s2 >= end:
        # The end tag's name: from after "</" to its ">".
        anchor, caret = e1 + 2, e2
    elif not at_start and e1 <= start and e2 >= end:
        name = xml_indent._tag_name_at(ed, s1 + 1)
        anchor, caret = s1 + 1, s1 + 1 + len(name)
    else:
        return False
    ed.addSelection(caret, anchor)
    ed.setMainSelection(0)
    return True


def highlight_guide(ed):
    """_xmlTagsHighlightGuide: with the caret on, in or just after a tag,
    light the indentation guide down to its matching tag."""
    pos = ed.currentPos()
    if xml_rules(ed, pos) is None:
        return False
    if ed.lineIndentation(ed.lineFromPosition(pos)) == 0:
        return False
    style, prev_style = _style(ed, pos), _style(ed, max(pos - 1, 0))
    if style not in _GUIDE_STYLES and prev_style not in _GUIDE_STYLES:
        return False
    # Onto the tag name, after the "<" or "</".
    if style in (STAGO, ETAGO):
        pos += 1
    else:
        pos -= 1
        while pos > 0:
            style = _style(ed, pos)
            if style in (STAGO, ETAGO):
                pos += 1
                break
            if style not in _GUIDE_STYLES:
                break
            pos -= 1
    found = find_matching_tag(ed, pos)
    if not found:
        return False
    start_line, end_line = ed.lineFromPosition(found[1]), ed.lineFromPosition(found[3])
    ed.braceHighlight(ed.lineEndPosition(start_line), ed.lineEndPosition(end_line))
    ed.setHighlightGuide(ed.lineIndentation(start_line))
    return True


# qtedit's style id for the "operators" common style (schemes.STYLE_COMMON_NAMES)
OPERATOR_STYLE = 7


def edit_matching_delimiter(ed, prefs):
    """onEditMatchingDelim: a selected delimiter character at either end
    of a run of one style gets the run's other end as a second selection.
    Returns whether it did."""
    if not prefs.get("editMatchingDelimiter") or ed.selections() != 1:
        return False
    start, end = ed.selectionStart(), ed.selectionEnd()
    if end - start != 1 or xml_indent._text(ed, start, end) == b" ":
        return False
    pos, length = start, ed.length()
    style = ed.styleAt(pos)
    if style == OPERATOR_STYLE:
        return False  # unbroken operator runs like "==="
    char = ed.charAt(pos)
    other = None
    if pos > 0 and ed.styleAt(pos - 1) != style:
        # At a boundary like ["]foo"
        other = pos + 1
        while other < length - 1 and ed.styleAt(other + 1) == style:
            other += 1
        if not (ed.charAt(other) == char and other - pos > 1):
            other = None
    elif pos < length - 1 and ed.styleAt(pos + 1) != style:
        # At a boundary like 'foo[']
        other = pos - 1
        while other > 0 and ed.styleAt(other - 1) == style:
            other -= 1
        if not (ed.charAt(other) == char and pos - other > 1):
            other = None
    if other is None:
        return False
    ed.addSelection(other, other + 1)
    ed.setMainSelection(0)
    return True

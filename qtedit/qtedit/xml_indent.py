"""Komodo's smart indentation and end tags for XML and HTML markup.

Ported from Komodo 12.10:

- the indent for a new line: KoLanguageBase._getSmartXMLIndent and
  _findXMLState (src/languages/koLanguageServiceBase.py), with
  HTMLTreeParser's html_no_close_tags / html5_no_close_tags
- typing ">": KoLanguageBase._keyPressed's XML branch, which inserts
  the end tag after a start tag (codeintelAutoInsertEndTag) and moves
  an end tag under its start tag (scimozindent.adjustClosingXMLTag,
  src/editor/scimozindent.py)
- the end tag for a start tag: getEndTagForStartTag of
  koXMLLanguageBase and koHTMLLanguageBase (src/languages/
  koXMLLanguageBase.py), with the _void_elements of
  src/udl/skel/HTML/components/koHTML_UDL_Language.py

They work on the UDL markup styles (SCE_UDL_M_*), which the editor
keeps from its UDL lexer (CodeEditor.udl_style_at). Start tags are
matched to end tags by name (tagStartFromEndViaMatchingName); Komodo
tries Scintilla's fold levels first for XML, which finds the same tag.
Komodo's limit to the last 100 lines / 6000 characters is left out.
"""
import re

from qtedit import indentation

# SCE_UDL_M_*
DEFAULT, STAGO, TAGNAME, TAGSPACE, ATTRNAME, OPERATOR, STAGC, EMP_TAGC, STRING, ETAGO, \
    ETAGC, ENTITY, PI, CDATA, COMMENT = range(15)

# HTMLTreeParser.html_no_close_tags / html5_no_close_tags
HTML_NO_CLOSE_TAGS = {"basefont", "br", "area", "link", "img", "param", "hr", "input", "col",
                      "frame", "isindex", "base", "meta"}
HTML5_NO_CLOSE_TAGS = HTML_NO_CLOSE_TAGS | {"command", "output", "figcaption", "audio", "source",
                                            "video", "embed", "canvas", "keygen", "meter"}
# koHTMLLanguage / koHTML5Language (and AngularJS) _void_elements
_HTML_VOID = {"area", "base", "basefont", "br", "col", "embed", "frame", "hr", "img", "input",
              "isindex", "keygen", "link", "meta", "param", "wbr"}
_HTML5_VOID = {"area", "base", "br", "col", "command", "embed", "hr", "img", "input", "keygen",
               "link", "meta", "param", "source", "track", "wbr"}
VOID_ELEMENTS = {"HTML": _HTML_VOID, "HTML5": _HTML5_VOID, "AngularJS": _HTML5_VOID}

_WORD_RE = re.compile(rb"([\w\-]+)")
_FIRST_SPACE_RE = re.compile(rb"(\S+)(\s*)")
_NON_WHITE_RE = re.compile(rb"[^ \t]")


def _text(ed, start, end):
    return bytes(ed.textRange(start, end))


def _style(ed, pos):
    """The UDL style at `pos`; 0 past the end, as in Scintilla."""
    style = ed.udl_style_at(pos)
    return DEFAULT if style is None else style


def _indent_for_line(ed, line):
    """_getIndentForLine: the line's indent, normalized."""
    return indentation.make_indent(ed, indentation.indent_width_for_line(ed, line))


def find_xml_state(ed, pos, char, style):
    """_findXMLState: what the character `char` (style `style`) at `pos`
    ends: "START_TAG_CLOSE" (<foo ...>), "END_TAG_CLOSE" (</foo>),
    "START_TAG_EMPTY_CLOSE" (<foo/>), "COMMENT_CLOSE" (-->), a tag name
    or attribute value ("START_TAG_NAME", "ATTRIBUTE_CLOSE"), or ""."""
    if style == TAGNAME:
        return "START_TAG_NAME"
    if style == STRING and char in "\"'" and _style(ed, pos + 1) in (TAGSPACE, DEFAULT):
        line_start = ed.positionFromLine(ed.lineFromPosition(pos))
        if any(_style(ed, p) == TAGNAME for p in range(line_start, pos)):
            return "START_TAG_NAME"
        return "ATTRIBUTE_CLOSE"
    if char != ">":
        return ""
    if style == STAGC:
        return "START_TAG_CLOSE"
    if style == ETAGC:
        return "END_TAG_CLOSE"
    if style == EMP_TAGC:
        return "START_TAG_EMPTY_CLOSE"
    if pos > 2 and _text(ed, pos - 1, pos) == b"/":
        return "START_TAG_EMPTY_CLOSE"
    if style == COMMENT and pos > 3 and _text(ed, pos - 2, pos) == b"--":
        return "COMMENT_CLOSE"
    text = _text(ed, 0, pos + 1)
    if text.rfind(b"/") == text.rfind(b"<") + 1:
        return "END_TAG_CLOSE"
    text = text.rstrip()
    if not text:
        return ""
    if text.endswith(b">") and (len(text) == 1 or text[-2:-1] not in b"!@#$%^&*?]'\""):
        return "START_TAG_CLOSE"  # we just finished a tag, we think
    return ""


def _tag_name_at(ed, pos):
    """_getCurrTagName: the run of TAGNAME characters at `pos`."""
    end, length = pos, ed.length()
    while end < length and _style(ed, end) == TAGNAME:
        end += 1
    return _text(ed, pos, end)


def start_tag_for_end_tag(ed, end_tag_pos):
    """tagStartFromEndViaMatchingName: the position of the start tag
    the end tag at `end_tag_pos` ("</") closes, or None."""
    if _style(ed, end_tag_pos + 2) != TAGNAME:
        return None
    name = _tag_name_at(ed, end_tag_pos + 2)
    text = _text(ed, 0, ed.length())
    pattern = re.compile(rb"</?" + re.escape(name) + rb"(?![\w\-:.])")
    count = 1
    for match in reversed(list(pattern.finditer(text, 0, end_tag_pos))):
        pos = match.start()
        if text[pos + 1:pos + 2] == b"/":
            if _style(ed, pos) == ETAGO:
                count += 1
            continue
        if _style(ed, pos) != STAGO:
            continue
        close = text.find(b">", pos)
        if close == -1 or text.find(b"<", pos + 1, close) != -1 or _style(ed, close) != STAGC:
            continue  # an empty tag, or broken
        if count == 1:
            return pos
        count -= 1
    return None


def _preceded_by_text(ed, before, start, end):
    """_precededByText: anything but blanks of markup's default style
    between `start` and `end`."""
    return bool(_NON_WHITE_RE.search(before, start, end)
                or any(_style(ed, p) != DEFAULT for p in range(start, end)))


def smart_indent(ed, language):
    """_getSmartXMLIndent: the indent for a new line at the caret,
    `language` being the markup's language (HTML, XML, ...)."""
    current = ed.currentPos()
    line = ed.lineFromPosition(current)
    line_start = ed.positionFromLine(line)
    before = _text(ed, 0, current)
    if not before[line_start:].strip():
        return indentation.make_indent(ed, ed.column(current))
    index = current - 1
    prev_index = -1
    while index > 0:
        if prev_index == index:
            index -= 1  # don't get stuck
        prev_index = index
        char = chr(before[index])
        style = _style(ed, index)
        state = find_xml_state(ed, index, char, style)
        tag_start = -1
        standard = False
        if state == "START_TAG_CLOSE":
            tag_start = before.rfind(b"<", 0, index)
            if tag_start >= 0:
                match = _WORD_RE.search(before, tag_start)
                if match:
                    name = match.group(1).decode("utf-8", errors="replace")
                    if ((language.startswith("HTML") and name in HTML_NO_CLOSE_TAGS)
                            or (language == "HTML5" and name in HTML5_NO_CLOSE_TAGS)):
                        state = "START_TAG_EMPTY_CLOSE"  # like "<.../>"
                        standard = True
            if not standard:
                if tag_start == -1:
                    index -= 1
                    continue
                if tag_start < line_start:
                    line = ed.lineFromPosition(tag_start)
                    line_start = ed.positionFromLine(line)
                if _preceded_by_text(ed, before, line_start, tag_start):
                    return _indent_for_line(ed, line)
                width = ed.column(tag_start)
                step = ed.indent() or ed.tabWidth()
                return indentation.make_indent(ed, (width // step + 1) * step)
        elif state == "END_TAG_CLOSE":
            left = before.rfind(b"</", 0, index)
            if left == -1:
                break
            start = start_tag_for_end_tag(ed, left)
            tag_start = -1 if start is None else start
            standard = True
        elif state == "START_TAG_EMPTY_CLOSE":
            tag_start = before.rfind(b"<", 0, index)
            standard = True
        elif state == "ATTRIBUTE_CLOSE":
            return _indent_for_line(ed, line)
        elif state == "START_TAG_NAME" or style in (TAGSPACE, ATTRNAME, OPERATOR):
            # Inside a tag: line up with its first attribute.
            tag_start = before.rfind(b"<", 0, index)
            if tag_start == -1:
                break
            tag_line_start = (line_start if tag_start >= line_start
                              else ed.positionFromLine(ed.lineFromPosition(tag_start)))
            if _preceded_by_text(ed, before, tag_line_start, tag_start):
                return _indent_for_line(ed, line)
            match = _FIRST_SPACE_RE.search(before, tag_start, index)
            if not match:
                standard = True
            elif match.group(2):
                return indentation.make_indent(ed, ed.column(match.end()))
            else:
                return indentation.make_indent(ed, ed.column(match.end()) + 1)  # <foo|
        elif state == "COMMENT_CLOSE":
            tag_start = before.rfind(b"<!--", 0, index)
            standard = True
        elif style == DEFAULT:
            if char.isspace():
                index -= 1
                continue
            return _indent_for_line(ed, line)  # text: keep the line's indent
        elif style == PI and before.endswith(b"?>", 0, index + 1):
            tag_start = before.rfind(b"<?", 0, index)
            standard = True
        elif style == CDATA and before.endswith(b"]]>", 0, index + 1):
            tag_start = before.upper().rfind(b"<![CDATA[", 0, index + 1)
            standard = True
        else:
            return _indent_for_line(ed, line)
        if standard:
            if tag_start == -1:
                return _indent_for_line(ed, line)
            if tag_start < line_start:
                line = ed.lineFromPosition(tag_start)
                line_start = ed.positionFromLine(line)
            if not before[line_start:tag_start].strip():
                return _indent_for_line(ed, line)
            index = tag_start - 1
    return None


def end_tag_for_start_tag(tag, language, is_html):
    """getEndTagForStartTag: "</foo>" for "<foo ...>", "" when there is
    none (a self-closing tag, an HTML void element)."""
    tag = tag[1:-1]
    if is_html:
        tag = tag.strip()
        if tag.endswith("/"):
            tag = tag[:-1]  # "<br />": the void elements decide
    elif tag.endswith("/"):
        return ""
    words = tag.split()
    if not words or words[0].startswith("/"):
        return ""
    if is_html and words[0].lower() in VOID_ELEMENTS.get(language, ()):
        return ""
    return f"</{words[0]}>"


def adjust_closing_tag(ed):
    """scimozindent.adjustClosingXMLTag: after the ">" of an end tag that
    is alone on its line, line it up with its start tag."""
    end = ed.currentPos()
    if end == 0 or _text(ed, end - 1, end) != b">" or _style(ed, end - 1) != ETAGC:
        return
    before = _text(ed, 0, end)
    left = before.rfind(b"</")
    if left == -1:
        return
    tag_start = start_tag_for_end_tag(ed, left)
    if tag_start is None:
        return
    tag_line_start = ed.positionFromLine(ed.lineFromPosition(tag_start))
    if before[tag_line_start:tag_start].strip():
        return  # something before the start tag
    line = ed.lineFromPosition(ed.positionBefore(end - 1))
    line_start = ed.positionFromLine(line)
    if line_start > left:
        return  # "</" on an earlier line than ">"
    if not before[line_start:left].strip():
        ed.setTargetRange(line_start, left)
        indent = indentation.make_indent(ed, ed.column(tag_start))
        ed.replaceTarget(len(indent), indent)
    ed.chooseCaretX()


def insert_end_tag(ed, language, is_html):
    """After "<foo ...>": insert "</foo>" after the caret, unless it is
    there already."""
    pos = ed.currentPos()
    tag_start = pos - 1
    while tag_start >= 0:
        tag_start = _text(ed, 0, tag_start).rfind(b"<")
        if tag_start == -1:
            return
        if _style(ed, tag_start) == STAGO:
            break
    tag = _text(ed, tag_start, pos).decode("utf-8", errors="replace")
    end_tag = end_tag_for_start_tag(tag, language, is_html)
    if not end_tag:
        return
    existing = _text(ed, pos, min(ed.length(), pos + len(end_tag.encode("utf-8"))))
    if existing.decode("utf-8", errors="replace") != end_tag:
        ed.insertText(pos, end_tag)


def gt_typed(ed, language, is_html, auto_end_tag):
    """KoLanguageBase._keyPressed for ">" in markup."""
    char_pos = ed.positionBefore(ed.currentPos())
    style = _style(ed, char_pos)
    state = find_xml_state(ed, char_pos, ">", style)
    if state == "END_TAG_CLOSE":
        adjust_closing_tag(ed)
    elif state == "START_TAG_CLOSE" and auto_end_tag and style == STAGC:
        # Not after things _findXMLState gets wrong ("<window>>").
        insert_end_tag(ed, language, is_html)


def internal_newline(ed, style, pos, allow_extra_newline):
    """koXMLLanguageBase.insertInternalNewline_Special: Return between a
    start tag and its end tag, "<foo>|</foo>", puts the end tag on a
    line of its own with an indented line in between. Returns the new
    caret position, or None when this isn't the place."""
    if _style(ed, pos) != ETAGO:
        return None
    start_line = None
    if pos > 0 and _style(ed, pos - 1) == STAGC:  # _immediatelyPrecedingStartTagLineNo
        start = pos - 1
        while start > 0 and _style(ed, start) != STAGO:
            start -= 1
        if _tag_name_at(ed, start + 1) == _tag_name_at(ed, pos + 2):
            start_line = ed.lineFromPosition(start)
    if start_line is None:
        start = start_tag_for_end_tag(ed, pos)
        if start is None:
            return None
        start_line = ed.lineFromPosition(start)
        allow_extra_newline = False
        style = "plain"  # don't indent the new part
    close_width = indentation.indent_width_for_line(ed, start_line)
    if style.startswith("smart"):
        step = ed.indent() or ed.tabWidth()
        inner_width = (close_width // step + 1) * step
    else:
        inner_width = close_width
    eol = indentation.eol_string(ed)
    text = eol + indentation.make_indent(ed, inner_width)
    final = pos + len(text.encode("utf-8"))
    if allow_extra_newline:
        text += eol + indentation.make_indent(ed, close_width)
    ed.addText(len(text.encode("utf-8")), text)
    return final

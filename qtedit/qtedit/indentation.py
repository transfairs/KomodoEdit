"""Komodo's automatic indentation, ported to ScintillaEdit.

Return, Backspace and closing braces behave as in Komodo 12.10:

- cmd_newline / newlineBare / newlineSame / newlineExtra:
  koLanguageCommandHandler._do_cmd_newline
- the indent for the new line: KoLanguageBase._computeIndent and
  _getSmartBraceIndent with _analyzeIndentNeededAtPos, _shouldIndent
  (Python's variant), _shouldLineUp, _skipOverParentheticalStatement,
  _statementStartingLineFromPos and _indentingOrDedentingStatement
  (src/languages/koLanguageServiceBase.py)
- pressing Return between "{" and "}": insertElectricNewline
- cmd_backSmart (editBackspaceDedents): koLanguageCommandHandler
- typing a closing brace on a blank line (editElectricBrace):
  KoLanguageBase._keyPressed / getIndentForCloseChar

Each language's rules (supportsSmartIndent: "brace", "python", "keyword",
"text" or "XML", its indent/line-up characters and indenting/dedenting
statements) come from skin/komodo12/languages.json
(tools/extract_komodo_languages.py).

Where Komodo asks the lexer whether a brace is an operator, qtedit's
lexers only tell comments and strings apart from code, so a character
counts when it is in neither. In UDL buffers the rules are those of the
sub-language at the caret (HTML's in PHP markup); markup indents as in
xml_indent.py. Comments (_inCommentIndent, _finishedBlockComment,
_analyzeLineCommentIndent): qtedit's styles don't tell block comments
from line comments, so a comment is a block comment when an unclosed
block-comment start precedes the caret. Pygments doesn't style a block
comment that isn't closed yet (the usual case while typing it), so an
unclosed start outside strings counts as well.
Scintilla positions are UTF-8 byte offsets; every character looked at
here is ASCII, so byte-wise scanning is safe.
"""
import json
import os
import re

LANGUAGES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skin", "komodo12",
                              "languages.json")
SOFT_CHAR_INDICATOR = 17  # soft_chars.INDICATOR (koILintResult.DECORATOR_SOFT_CHAR)
COMMENT_STYLE = 1  # schemes.STYLE_COMMON_NAMES: comments
STRING_STYLE = 2  # strings
REGEX_STYLE = 16  # regex, a string as far as indenting goes
OPERATOR_STYLE = 7  # operators: the indent_open_styles
STRINGEOL_STYLE = 20
DEFAULT_STYLES = (0, 32)  # unstyled text, STYLE_DEFAULT
# KoPythonLanguage._slidingKeywords
_SLIDING_KEYWORDS = ("else", "elif", "except", "finally")
_LEADING_WORD_RE = re.compile(r"(\s+)(\w+)")
# KoLanguageBase.matchingSoftChars
MATCHING_CHARS = {"(": ")", "{": "}", "[": "]", '"': '"', "'": "'"}
# KoLanguageBase.firstWordRE
_FIRST_WORD_RE = re.compile(r"\s*(\w+)")
# Defaults of KoLanguageBase.
_BASE_RULES = {
    "supportsSmartIndent": "text", "indent_open_chars": "{", "indent_close_chars": "}",
    "lineup_open_chars": "([", "lineup_close_chars": ")]",
    "dedenting_statements": [], "indenting_statements": [],
}

_rules = None


def language_rules(language):
    """The indentation attributes of a Komodo language (by name)."""
    global _rules
    if _rules is None:
        try:
            with open(LANGUAGES_PATH, encoding="utf-8") as f:
                _rules = json.load(f).get("indentation", {})
        except (OSError, ValueError):
            _rules = {}
    return {**_BASE_RULES, **_rules.get(language or "", {}), "name": language}


# Scintilla helpers -------------------------------------------------------

def _char(ed, pos):
    return chr(ed.charAt(pos) & 0xFF)


def _text(ed, start, end):
    return ed.textRange(start, end)


def _raw(ed, start, end):
    """The bytes between two positions as a str of the same length
    (latin-1), so indexes are positions, as in Komodo's byte strings."""
    return ed.getBytes(start, end).data().decode("latin-1") if end > start else ""


def _is_code(ed, pos):
    return ed.styleAt(pos) not in (COMMENT_STYLE, STRING_STYLE, REGEX_STYLE)


def _indent_width(ed):
    return ed.indent() or ed.tabWidth()  # 0: Scintilla uses tabWidth


def indent_for_line(ed, line, upto=None):
    start = ed.positionFromLine(line)
    end = ed.lineEndPosition(line) if upto is None else min(upto, ed.lineEndPosition(line))
    text = _text(ed, start, end)
    return text[:len(text) - len(text.lstrip())]


def indent_width_for_line(ed, line, upto=None):
    return len(indent_for_line(ed, line, upto).expandtabs(ed.tabWidth()))


def make_indent(ed, width):
    """scimozindent.makeIndentFromWidth."""
    if ed.useTabs():
        tabs, spaces = divmod(width, ed.tabWidth() or 4)
        return "\t" * tabs + " " * spaces
    return " " * width


def _next_line_indent(ed, line):
    indent = _indent_width(ed)
    return (indent_width_for_line(ed, line) // indent + 1) * indent


def _dedented(ed, width):
    indent = _indent_width(ed)
    level, extra = divmod(width, indent)
    if level and not extra:
        level -= 1
    return make_indent(ed, level * indent)


# The analysis ---------------------------------------------------------------

# _getCommentStyleRunsForLine's line types
_RUN_CODE, _RUN_SPACE, _RUN_SPACE_COMMENT = 1, 2, 3
# KoLanguageBase.assignmentRE
_ASSIGNMENT_RE = re.compile(r"(.+?)(!=|<=|>=|<>|=|&=)(\s*)(.*)")
_SINGLE_LINE_C_COMMENT_RE = re.compile(r"\s*/\*.*\*/\s*$")


def comment_info(rules):
    """The language's commentDelimiterInfo, or {}."""
    from qtedit.editor_commands import comment_delimiters
    return comment_delimiters([rules.get("name")]) or {}


class _Analysis:
    def __init__(self, ed, rules, continue_comments=False):
        self.ed = ed
        self.rules = rules
        self.original_pos = ed.currentPos()
        self.continue_comments = continue_comments
        self.comments = comment_info(rules)

    # --- comments

    def unclosed_block_start(self, pos, styled=True):
        """The position of the unclosed block-comment start before
        `pos`, or -1. styled: it must be in a comment; else (unstyled
        text) anywhere but in a string."""
        ed = self.ed
        text = _raw(ed, max(0, pos - 20000), pos)
        offset = pos - len(text)
        best = -1

        def counts(found):
            style = ed.styleAt(offset + found)
            return style == COMMENT_STYLE if styled else style not in (STRING_STYLE, REGEX_STYLE)
        for start, end in self.comments.get("block") or ():
            found = text.rfind(start)
            while found != -1 and not counts(found):
                found = text.rfind(start, 0, found)
            if found != -1 and text.find(end, found + len(start)) == -1:
                best = max(best, found)
        return -1 if best == -1 else offset + best

    def in_block_comment(self, pos):
        """Whether the comment before `pos` is a block comment."""
        return self.unclosed_block_start(pos) != -1

    def find_comment_start(self, line_start, line_end, cur_line, markers):
        """_findCommentStart: (marker, index in the line) of the first
        comment that starts on the line with one of `markers`."""
        ed = self.ed
        for pos in range(line_start, line_end):
            if ed.styleAt(pos) == COMMENT_STYLE and (pos == 0 or ed.styleAt(pos - 1) != COMMENT_STYLE):
                index = pos - line_start
                for marker in markers:
                    if cur_line[index:index + len(marker)] == marker:
                        return marker, index
        return markers[0], -1

    def block_comment_on_single_line(self, marker, cur_line, comment_start):
        """_blockCommentOnSingleLineIndent."""
        if marker == "/*":
            return cur_line[:comment_start] if _SINGLE_LINE_C_COMMENT_RE.match(cur_line) else None
        ends = [pair[1] for pair in self.comments.get("block") or () if pair[0] == marker]
        if not ends:
            return None
        pattern = re.compile(r"\s*" + re.escape(marker) + ".*" + re.escape(ends[0]) + r"\s*$")
        return cur_line[:comment_start] if pattern.match(cur_line) else None

    def in_comment_indent(self, pos):
        """_inCommentIndent: (block comment indent, line comment indent),
        either None."""
        ed, info = self.ed, self.comments
        if pos == 0:
            return None, None
        unstyled_start = -1
        if ed.styleAt(pos - 1) != COMMENT_STYLE:
            if ed.styleAt(pos - 1) in (STRING_STYLE, REGEX_STYLE) or not info.get("block"):
                return None, None
            unstyled_start = self.unclosed_block_start(pos, styled=False)
            if unstyled_start == -1:
                return None, None
        if unstyled_start != -1 or (info.get("block") and self.in_block_comment(pos)):
            kind = "block"
            ends = [pair[1] for pair in info["block"]]
            last = _raw(ed, max(0, pos - max(len(e) for e in ends)), pos)
            if any(last.endswith(e) for e in ends):
                return None, None
            markers = [pair[0] for pair in info["block"]]
        else:
            kind = "line"
            if not info.get("line"):
                return None, None
            markers = list(info["line"])
        line = ed.lineFromPosition(pos)
        line_start, line_end = ed.positionFromLine(line), ed.lineEndPosition(line)
        cur_line = _raw(ed, line_start, line_end)
        marker, comment_start = self.find_comment_start(line_start, line_end, cur_line, markers)
        if unstyled_start >= line_start:
            comment_start = unstyled_start - line_start
            marker = next(m for m in markers if cur_line.startswith(m, comment_start))
        if kind == "block":
            if comment_start == -1:
                if info.get("line"):
                    kind = "line"
                    marker = info["line"][0]
                    if marker:
                        comment_start = cur_line.find(marker)
                elif pos < ed.length() and ed.styleAt(pos) != COMMENT_STYLE:
                    return None, None  # CSS: the comment ended with the line
                elif pos == ed.length():
                    if any(cur_line.endswith(pair[1]) for pair in info["block"]):
                        return None, None
            else:
                indent = self.block_comment_on_single_line(marker, cur_line, comment_start)
                if indent is not None:
                    return indent, None
        markup = info.get("markup", "")
        duplicate = " \t" + markup
        if comment_start == -1:
            # Not started on this line: repeat the markup in front.
            if not markup:
                return None, None
            indent = ""
            for char in _raw(ed, line_start, pos):
                if char not in duplicate:
                    break
                indent += char
            return (None, indent) if kind == "line" else (indent, None)
        rest = cur_line[comment_start + len(marker):]
        width = len(cur_line[:comment_start].expandtabs(ed.tabWidth()))
        add_markup = False
        if kind == "line":
            if not self.continue_comments:
                return None, None
            indent = make_indent(ed, width) + marker
        else:
            indent = make_indent(ed, width) + (len(marker) - len(markup)) * " "
            if markup and not rest.startswith(markup):
                add_markup = True
        if rest.startswith(marker):
            while rest.startswith(marker):
                indent += marker if kind == "line" else (len(marker) - len(markup)) * " "
                rest = rest[len(marker):]
        elif add_markup:
            indent += markup  # bug 84868: /* comments too, not only /**
        if rest[:1] and rest[:1] in duplicate:
            indent += rest[:1]
            rest = rest[1:]
        ignore_markup = True
        for char in rest:
            if char in " \t":
                indent += char
                ignore_markup = False
            elif char in markup and ignore_markup:
                pass
            else:
                break
        return (None, indent) if kind == "line" else (indent, None)

    def finished_block_comment(self, pos):
        """_finishedBlockComment: after a line that closes a block comment,
        the indent of the line the comment started on."""
        ed = self.ed
        line_start = ed.positionFromLine(ed.lineFromPosition(pos))
        data = _raw(ed, line_start, pos)
        p = pos
        while p > line_start:
            p -= 1
            if data[p - line_start] in " \t":
                continue
            if ed.styleAt(p) != COMMENT_STYLE:
                return None
            break
        rel = p - line_start + 1
        for start, end in self.comments.get("block") or ():
            if rel >= len(end) and data[rel - len(end):rel] == end:
                block_start = start
                break
        else:
            return None
        text = _raw(ed, 0, p)
        found = text.rfind(block_start)
        if found == -1:
            return None
        return make_indent(ed, indent_width_for_line(ed, ed.lineFromPosition(found)))

    def continuation_line_indent(self, pos):
        """_continuationLineIndent: after a line ending in a backslash."""
        ed = self.ed
        line = ed.lineFromPosition(pos)
        cur_line = _text(ed, ed.positionFromLine(line), pos)
        if not cur_line.rstrip().endswith("\\"):
            return None
        if line:
            previous = _text(ed, ed.positionFromLine(line - 1), ed.lineEndPosition(line - 1))
            if previous.rstrip().endswith("\\"):
                return make_indent(ed, indent_width_for_line(ed, line))
        match = _ASSIGNMENT_RE.match(cur_line)
        if match is None:
            return make_indent(ed, indent_width_for_line(ed, line))
        return make_indent(ed, len(match.group(1)) + len(match.group(2)) + len(match.group(3)))

    def comment_style_runs(self, line, end=None):
        """_getCommentStyleRunsForLine: (type, leading blanks, code,
        trailing comment)."""
        ed = self.ed
        start = ed.positionFromLine(line)
        end = ed.lineEndPosition(line) if end is None else end
        text = _raw(ed, start, end)
        if not text:
            return (_RUN_SPACE, 0, 0, 0)
        styles = [ed.styleAt(p) for p in range(start, end)]
        limit = len(styles)
        if styles[0] == COMMENT_STYLE:
            return (_RUN_SPACE_COMMENT, 0, 0, limit)
        index = 0
        while index < limit and styles[index] in DEFAULT_STYLES and text[index] in " \t":
            index += 1
        if index == limit:
            return (_RUN_SPACE, limit, 0, 0)
        if styles[index] == COMMENT_STYLE:
            return (_RUN_SPACE_COMMENT, index, 0, limit - index)
        last = limit
        while styles[last - 1] == COMMENT_STYLE:
            last -= 1
        return (_RUN_CODE, index, last - index, limit - last)

    def line_comment_indent(self, line, pos):
        """_analyzeLineCommentIndent: a run of hanging comments after code
        ends; indent as after the code line that started them."""
        ed = self.ed
        current = self.comment_style_runs(line, pos)
        if current[0] != _RUN_SPACE_COMMENT or current[1] == 0:
            return None
        for previous_line in range(line - 1, -1, -1):
            previous = self.comment_style_runs(previous_line)
            if previous[0] == _RUN_SPACE:
                continue
            if previous[0] == _RUN_SPACE_COMMENT:
                if current[1] != previous[1]:
                    return None
            elif previous[3] == 0:
                return None
            elif previous[1] + previous[2] != current[1]:
                return None
            else:
                caret, anchor = ed.currentPos(), ed.anchor()
                end = ed.lineEndPosition(previous_line)
                ed.setCurrentPos(end)
                ed.setAnchor(end)
                try:
                    return _Analysis(ed, self.rules).smart_brace_indent()
                finally:
                    ed.setCurrentPos(caret)
                    ed.setAnchor(anchor)
        return None

    def skip_over_parenthetical(self, pos):
        """_skipOverParentheticalStatement: from just after a closing
        line-up brace, the position of its match."""
        ed, rules = self.ed, self.rules
        start = ed.positionFromLine(ed.lineFromPosition(pos))
        p = pos
        while p > start:
            p -= 1
            char = _char(ed, p)
            if char in rules["lineup_open_chars"] and _is_code(ed, p):
                return pos
            if char in rules["lineup_close_chars"] and _is_code(ed, p):
                match = ed.braceMatch(p, 0)
                return pos if match == -1 else match
        return pos

    def statement_start_line(self, position):
        """_statementStartingLineFromPos: the line the statement that
        contains `position` starts on (at most 40 lines back)."""
        ed, rules = self.ed, self.rules
        line = ed.lineFromPosition(position)
        start_pos = ed.positionFromLine(max(line - 40, 0))
        min_indent = indent_width_for_line(ed, line)
        p = position
        line_no = line
        while p > start_pos:
            p -= 1
            line_no = ed.lineFromPosition(p)
            if _char(ed, p) in rules["lineup_close_chars"] and _is_code(ed, p):
                next_p = self.skip_over_parenthetical(p + 1)
                line_no = ed.lineFromPosition(next_p)
                if p + 1 == next_p:
                    return line_no
                p = next_p
                min_indent = indent_width_for_line(ed, ed.lineFromPosition(p))
                continue
            if ed.column(p) <= min_indent:
                if line_no == 0:
                    return line_no
                previous = _text(ed, ed.positionFromLine(line_no - 1), ed.lineEndPosition(line_no - 1))
                if previous.rstrip().endswith("\\"):
                    p = ed.lineEndPosition(line_no - 1)
                    min_indent = indent_width_for_line(ed, ed.lineFromPosition(p))
                    continue
                return line_no
        return line_no

    def should_indent(self, pos):
        """_shouldIndent (with Python's check for "key: [...]")."""
        ed, rules = self.ed, self.rules
        line = ed.lineFromPosition(pos)
        start = ed.positionFromLine(line)
        for p in range(pos - 1, start - 1, -1):
            if ed.styleAt(p) == COMMENT_STYLE:
                continue
            char = _char(ed, p)
            if char in " \t":
                continue
            if char in rules["indent_open_chars"] and _is_code(ed, p):
                if (rules["supportsSmartIndent"] == "python" and char == ":"
                        and _char(ed, pos) in rules["indent_open_chars"]):
                    break
                return make_indent(ed, _next_line_indent(ed, self.statement_start_line(pos)))
            break
        return None

    def should_line_up(self, pos):
        """_shouldLineUp: align with an unclosed "(" or "[" above."""
        ed, rules = self.ed, self.rules
        line = ed.lineFromPosition(pos)
        min_indent = indent_width_for_line(ed, line)
        start_pos = ed.positionFromLine(max(line - 100, 0))
        p = pos
        while p > start_pos:
            p -= 1
            char = _char(ed, p)
            if char in rules["lineup_close_chars"] and _is_code(ed, p):
                match = ed.braceMatch(p, 0)
                if match == -1:
                    break
                p = match
                min_indent = indent_width_for_line(ed, ed.lineFromPosition(p))
                continue
            if char in rules["lineup_open_chars"] and _is_code(ed, p):
                open_line = ed.lineFromPosition(p)
                line_end = ed.lineEndPosition(open_line)
                if _text(ed, p + 1, line_end).strip():
                    # Something follows the brace: line up with it.
                    for p2 in range(p + 1, min(pos, line_end)):
                        if _char(ed, p2) in " \t" or ed.styleAt(p2) == COMMENT_STYLE:
                            continue
                        return make_indent(ed, ed.column(p2))
                elif p == pos - 1:
                    # The brace ends the line: indent like a block.
                    return make_indent(ed, _next_line_indent(ed, open_line))
                else:
                    return make_indent(ed, ed.column(p) + 1)
            if ed.column(p) <= min_indent:
                return None
        return None

    def indenting_or_dedenting_statement(self, pos):
        ed, rules = self.ed, self.rules
        original = self.original_pos
        if original < ed.length():
            line_end = ed.lineEndPosition(ed.lineFromPosition(original))
            if original < line_end and _text(ed, original, line_end).strip():
                return None  # only at the end of a line (bug 80748)
        line = self.statement_start_line(pos - 1)
        text = _text(ed, ed.positionFromLine(line), ed.lineEndPosition(line))
        first = ed.positionFromLine(line) + len((text[:len(text) - len(text.lstrip())]).encode("utf-8"))
        if not _is_code(ed, first):
            return None
        word = _FIRST_WORD_RE.match(text)
        if word and word.group(1) in rules["indenting_statements"]:
            return 1
        if word and word.group(1) in rules["dedenting_statements"]:
            # finishProcessingDedentingStatement
            return _dedented(ed, indent_width_for_line(ed, ed.lineFromPosition(pos)))
        return None

    def analyze(self, pos):
        """_analyzeIndentNeededAtPos: None (plain), 1 (indent), -1
        (dedent) or the indent string."""
        if self.ed.column(pos) == 0:
            return None
        block_indent, line_indent = self.in_comment_indent(pos)
        if block_indent is not None:
            return block_indent
        if self.continue_comments and line_indent is not None:
            return line_indent
        prefs = getattr(self.ed, "prefs", None)
        if prefs is not None and prefs.get("indentStringsAfterParens") and self.at_opening_string(pos):
            return 1  # bug 85020: after an opener and a string's opening quote
        indent = self.should_indent(pos)
        if indent is not None:
            return indent
        jumped = self.skip_over_parenthetical(pos)
        if jumped != pos:
            return self.analyze(jumped)
        indent = self.should_line_up(pos)
        if indent is not None:
            return indent
        if self.comments.get("block"):
            indent = self.finished_block_comment(pos)
            if indent is not None:
                return indent
        indent = self.continuation_line_indent(pos)
        if indent is not None:
            return indent
        if line_indent is not None:
            return line_indent
        indent = self.indenting_or_dedenting_statement(pos)
        if indent is not None:
            return indent
        if self.comments.get("line") and not self.continue_comments:
            return self.line_comment_indent(self.ed.lineFromPosition(pos), pos)
        return None

    def at_opening_string(self, pos):
        """_atOpeningStringDelimiter."""
        ed = self.ed
        if pos < 3:
            return False
        prev = ed.positionBefore(pos)
        if ed.styleAt(prev) not in (STRING_STYLE, STRINGEOL_STYLE) or _char(ed, prev) not in "\"'":
            return False
        before = ed.positionBefore(prev)
        return ed.styleAt(before) == OPERATOR_STYLE and _char(ed, before) in self.rules["lineup_open_chars"]

    def plain_indent(self):
        """_getPlainIndent: the indent of the statement's first line, up
        to the caret."""
        ed = self.ed
        line = self.statement_start_line(ed.currentPos())
        return make_indent(ed, len(indent_for_line(ed, line, ed.currentPos()).expandtabs(ed.tabWidth())))

    def smart_brace_indent(self):
        ed = self.ed
        pos = ed.currentPos()
        if ed.column(pos) == 0:
            return None
        analysis = self.analyze(pos)
        if analysis is None:
            return self.plain_indent()
        if analysis in (1, -1):
            width = indent_width_for_line(ed, self.statement_start_line(pos - 1))
            if analysis == 1:
                return make_indent(ed, (width // _indent_width(ed) + 1) * _indent_width(ed))
            return _dedented(ed, width)
        return analysis


def compute_indent(ed, rules, style, continue_comments=False):
    """KoLanguageBase._computeIndent: the indent for a new line at the
    caret, or None for none. continue_comments (cmd_newlineExtra) also
    continues line comments."""
    analysis = _Analysis(ed, rules, continue_comments)
    pos = ed.currentPos()
    if continue_comments and pos and ed.styleAt(ed.positionBefore(pos)) == COMMENT_STYLE:
        # bug 98467: comments first, in any language
        indent = analysis.smart_brace_indent()
        if indent:
            return indent
    if style == "none":
        return ""
    if style == "plain":
        return analysis.plain_indent()
    kind = rules["supportsSmartIndent"]
    if kind == "text":
        pos = ed.currentPos()
        width = min(indent_width_for_line(ed, ed.lineFromPosition(pos)), ed.column(pos))
        return make_indent(ed, width)
    if kind == "keyword" and not continue_comments:
        from qtedit import keyword_indent
        if rules.get("name") == "Ruby":
            return keyword_indent.ruby_indent(ed, rules)
        indent = keyword_indent.compute_indent(ed, rules)
        if indent is not None:
            return indent
    if kind in ("brace", "python", "keyword"):
        indent = analysis.smart_brace_indent()
        if indent or kind == "python":
            return indent
    if kind == "XML":
        from qtedit import xml_indent
        indent = xml_indent.smart_indent(ed, rules["name"] or "")
        if indent is not None:
            return indent
    return analysis.plain_indent()


def dedent_on_colon(ed):
    """KoPythonLanguage._handledKeyPressed (dedentOnColon): a ":" typed
    after else/elif/except/finally indented like the line above dedents
    the line. Whether it did."""
    pos = ed.positionBefore(ed.currentPos())
    if ed.styleAt(pos) != OPERATOR_STYLE:
        return False
    line = ed.lineFromPosition(pos)
    if line == 0 or ed.lineIndentation(line) < ed.lineIndentation(line - 1):
        return False
    start, end = ed.positionFromLine(line), ed.lineEndPosition(line)
    if ed.styleAt(start) not in DEFAULT_STYLES or end <= start + 1:
        return False
    match = _LEADING_WORD_RE.match(_text(ed, start, end))
    if not match or match.group(2) not in _SLIDING_KEYWORDS:
        return False
    leading = match.group(1)
    target = len(leading.expandtabs(ed.tabWidth())) - _indent_width(ed)
    fixed = make_indent(ed, target) if target > 0 else ""
    ed.setTargetRange(start, start + len(leading.encode("utf-8")))
    ed.replaceTarget(fixed)
    return True


# Commands -----------------------------------------------------------------

_SCI_EOL = {0: "\r\n", 1: "\r", 2: "\n"}


def newline(ed, rules, style=None, auto_style="smart", continue_comments=False):
    """_do_cmd_newline. `style` None means the editAutoIndentStyle pref
    (`auto_style`); cmd_newlineBare passes "none", cmd_newlineSame
    "plain", cmd_newlineExtra continue_comments."""
    allow_extra_newline = True
    if style is None:
        style = auto_style
    else:
        allow_extra_newline = style != "plain"
    ed.beginUndoAction()
    try:
        indent = "" if style == "none" else compute_indent(ed, rules, style, continue_comments)
        line = ed.lineFromPosition(ed.currentPos())
        line_start = ed.positionFromLine(line)
        matched_pos = None
        pos = ed.currentPos()
        if _text(ed, line_start, pos).strip():
            # Drop the blanks around the caret (not on blank lines).
            while ed.currentPos() > line_start and _char(ed, ed.currentPos() - 1) in " \t":
                ed.deleteBack()
            while _char(ed, ed.currentPos()) in " \t" and ed.currentPos() < ed.lineEndPosition(line):
                ed.clear()
            pos = ed.currentPos()
            to_right = _text(ed, pos, ed.lineEndPosition(line))
            if style != "none" and (len(to_right) == 1 or style == "smart_no_lineup"
                                    or _remaining_chars_are_soft(ed, pos)):
                opening = _char(ed, pos - 1)
                closing = MATCHING_CHARS.get(opening)
                if closing and closing != opening and closing == _char(ed, pos):
                    matched_pos = pos
        final = None
        if matched_pos is not None:
            # The soft characters split off become hard.
            ed.setIndicatorCurrent(SOFT_CHAR_INDICATOR)
            ed.indicatorClearRange(matched_pos, ed.lineEndPosition(line) - matched_pos)
            final = _electric_newline(ed, rules, style, matched_pos, allow_extra_newline)
        elif line_start < pos < ed.lineEndPosition(line) and _char(ed, pos) not in " \t":
            # insertInternalNewline_Special, of the language left of the caret
            inner = ed.indent_rules(ed.positionBefore(pos)) if hasattr(ed, "indent_rules") else rules
            if inner["supportsSmartIndent"] == "XML" and hasattr(ed, "udl_style_at"):
                from qtedit import xml_indent
                final = xml_indent.internal_newline(ed, style, pos, allow_extra_newline)
        if final is not None:
            ed.gotoPos(final)
        else:
            ed.newLine()
            if indent:
                ed.addText(indent)
        if style != "none" and hasattr(ed, "after_newline"):
            ed.after_newline()
    finally:
        ed.endUndoAction()
        ed.chooseCaretX()


def eol_string(ed):
    return _SCI_EOL.get(ed.eOLMode(), "\n")


def _remaining_chars_are_soft(ed, pos):
    """_remainingCharsAreSoft: only soft characters right of the caret."""
    line_end = ed.lineEndPosition(ed.lineFromPosition(pos))
    return (pos < line_end and ed.indicatorValueAt(SOFT_CHAR_INDICATOR, pos) != 0
            and ed.indicatorEnd(SOFT_CHAR_INDICATOR, pos) == line_end)


def _electric_newline(ed, rules, style, closing_pos, allow_extra_newline):
    """insertElectricNewline: Return between "{" and "}" opens a block."""
    open_pos = closing_pos - 1
    open_char = _char(ed, open_pos)
    eol = _SCI_EOL.get(ed.eOLMode(), "\n")
    analysis = _Analysis(ed, rules)
    smart = style.startswith("smart") and rules["supportsSmartIndent"] in ("brace", "python", "keyword")
    if smart and (open_char in rules["indent_open_chars"] or open_char in rules["lineup_open_chars"]):
        line = analysis.statement_start_line(open_pos)
        text = eol + make_indent(ed, _next_line_indent(ed, line))
        final = closing_pos + len(text.encode("utf-8"))
        text += eol + make_indent(ed, indent_width_for_line(ed, line))
    else:
        line = analysis.statement_start_line(closing_pos)
        width = indent_width_for_line(ed, line)
        text = eol + make_indent(ed, width)
        final = closing_pos + len(text.encode("utf-8"))
        if allow_extra_newline:
            text += eol + make_indent(ed, width)
    ed.addText(text)
    return final


def back_smart(ed, dedent):
    """_do_cmd_backSmart: in leading blanks, Backspace goes back to the
    previous indent stop (with editBackspaceDedents, `dedent`)."""
    if ed.currentPos() != ed.anchor() or not dedent or ed.selections() > 1:
        ed.deleteBack()
        return
    line_start = ed.positionFromLine(ed.lineFromPosition(ed.currentPos()))
    before = _text(ed, line_start, ed.currentPos())
    if not before or before.strip():
        ed.deleteBack()
        return
    tab_width = ed.tabWidth()
    want = (len(before.expandtabs(tab_width)) - 1) // _indent_width(ed) * _indent_width(ed)
    deleted = 0
    while True:
        before = before[:-1]
        deleted += 1
        have = len(before.expandtabs(tab_width))
        if have <= want or before[-1] not in " \t":
            break
    ed.beginUndoAction()
    try:
        for _ in range(deleted):
            ed.deleteBack()
        if have < want:
            ed.replaceSel(" " * (want - have))
    finally:
        ed.endUndoAction()


def close_char_typed(ed, rules, char):
    """_keyPressed / getIndentForCloseChar: a closing brace typed on a
    blank line moves to the indent of the line its block started on; a
    closing "(" or "]" to its opening brace's column."""
    char_pos = ed.currentPos() - 1
    if char_pos < 0 or not _is_code(ed, char_pos):
        return
    indent = None
    if char in rules["indent_close_chars"]:
        match = ed.braceMatch(char_pos, 0)
        if match == -1:
            return
        indent = indent_for_line(ed, _Analysis(ed, rules).statement_start_line(match))
    elif char in rules["lineup_close_chars"]:
        match = ed.braceMatch(char_pos, 0)
        if match == -1:
            return
        proposed = ed.column(match)
        if proposed < ed.lineIndentation(ed.lineFromPosition(char_pos)):
            indent = make_indent(ed, proposed)
    if indent is None:
        return
    start = ed.positionFromLine(ed.lineFromPosition(char_pos))
    if not _text(ed, start, char_pos).strip():
        ed.setTargetRange(start, char_pos)
        ed.replaceTarget(indent)


# The document's indentation settings (koDocumentBase.useTabs /
# indentWidth / tabWidth and koDocumentSettingsManager) ------------------
INDENT_PREFS = ("useTabs", "indentWidth", "tabWidth")


def language_pref(prefs, language, name):
    """koDocumentBase._getLangPref(('%lang/<name>'), (<name>)): the
    language's own value anywhere up the chain (the defaults included),
    else the general one."""
    if language:
        key = f"languages/{language}/{name}"
        level = prefs
        while level is not None:
            if level.has_local(key):
                return level.get(key)
            level = level.parent_prefs
        from qtedit.prefs import _komodo_defaults
        defaults = _komodo_defaults()
        if key in defaults:
            return defaults[key]
    return prefs.get(name)


def guess_indentation(ed, tab_width):
    """KoLanguageBase.guessIndentation: the smallest indentation of a
    line of code (not a comment or string at its start or end) in the
    first 250 lines, and whether that line indents with a tab; (0, False)
    when there is none."""
    guess, uses_tabs = 0, False
    for line in range(min(ed.lineCount(), 250)):
        start = ed.positionFromLine(line)
        end = ed.lineEndPosition(line)
        text = ed.textRange(start, end)
        if not text.strip():
            continue
        indent_end = ed.lineIndentPosition(line)
        real_end = start + len(text.rstrip().encode("utf-8"))
        styles = (COMMENT_STYLE, STRING_STYLE, REGEX_STYLE)
        if ed.styleAt(indent_end) in styles or ed.styleAt(real_end) in styles:
            continue
        width = ed.lineIndentation(line)
        if width and (not guess or width < guess):
            guess = width
            uses_tabs = "\t" in text[:indent_end - start]
    return guess, uses_tabs


def indentation_settings(prefs, language, smart_guess=None):
    """(useTabs, indentWidth, tabWidth) for a view: the file's own values,
    else (useSmartTabs) what its content shows (_guessIndentWidth sets
    the tab width to the indent width too), else the prefs, the
    language's first."""
    values = {name: language_pref(prefs, language, name) for name in INDENT_PREFS}
    if prefs.get("useSmartTabs") and smart_guess is not None:
        guess, uses_tabs = smart_guess
        if guess:
            values.update(useTabs=uses_tabs, indentWidth=guess, tabWidth=guess)
        else:
            values["tabWidth"] = values["indentWidth"]
    for name in INDENT_PREFS:
        if prefs.has_local(name):
            values[name] = prefs.get(name)
    return bool(values["useTabs"]), int(values["indentWidth"] or 4), int(values["tabWidth"] or 8)

"""Indenting by keywords: koLanguageKeywordBase.py (Lua, Pascal, Bash,
Matlab/Octave, the Basics, Laravel Blade) and koRubyLanguage.py.

On Return a line that starts with an indenting keyword ("if", "do",
"function", ...) indents the next one, counting the keywords on the
line; typing a closing keyword ("end", "fi", "until", ...) at the start
of a line moves it back to its block's level (on the keyword's last
character when edit.indent.keyword.dedent_on_last_char is on, else on
the character after it).

Ruby has its own indenter (_calcIndentLevel), which walks back over
brackets and keywords. Where Komodo asks Scintilla's fold levels for the
line that opened a block, qtedit counts the opening and closing keywords
back up to it: its lexers don't fold. Komodo's Ruby lexer demotes a
keyword used as a modifier ("return x if y"); here a keyword after an
expression on the same line counts as one (LexRuby's keywordIsModifier).

Styles are qtedit's common ones (schemes.STYLE_COMMON_NAMES).
"""
import re

from qtedit import indentation
from qtedit.indentation import make_indent

KEYWORD_STYLES = (4,)
OPERATOR_STYLE = 7
DEFAULT_STYLES = (0, 32)
IGNORABLE_STYLES = (1, 3)  # comments, numbers
STRING_STYLES = (2, 16, 20)  # strings, regex, unclosed strings
VARIABLE_STYLES = (8, 19)
DEMOTED = -4  # a Ruby keyword used as a modifier

BASICS = ("VisualBasic", "VBScript", "FreeBasic", "PureBasic", "BlitzBasic", "PowerBasic")
DEDENT_ON_LAST_CHAR_PREF = "edit.indent.keyword.dedent_on_last_char"


class Token:
    __slots__ = ("style", "text", "start")

    def __init__(self, style, text, start):
        self.style, self.text, self.start = style, text, start

    def __repr__(self):
        return f"<Token {self.style} {self.text!r} {self.start}>"


def _indent_amount(ed):
    return ed.indent() or ed.tabWidth()


def line_tokens(ed, start, end, rules, extra_ignorable=()):
    """_get_line_tokens: the line's tokens from `start` up to and
    including `end` (an operator character is a token of its own)."""
    ignorable = IGNORABLE_STYLES + tuple(extra_ignorable)
    if end < ed.length() and indentation._char(ed, end) in (
            rules["indent_close_chars"] + rules["lineup_close_chars"]):
        end -= 1
    end = min(end, ed.length() - 1)
    tokens = []
    text, style, start_pos = "", -1, 0
    raw = indentation._raw(ed, start, end + 1) if end >= start else ""
    for offset, char in enumerate(raw):
        pos = start + offset
        current = ed.styleAt(pos)
        if (current in ignorable or current != style) and text:
            tokens.append(Token(style, text, start_pos))
            text = ""
        if current in ignorable:
            continue
        if current == OPERATOR_STYLE:
            tokens.append(Token(current, char, pos))
            text = ""
        elif not text:
            style, text, start_pos = current, char, pos
        else:
            text += char
    if text:
        tokens.append(Token(style, text, start_pos))
    return tokens


def _norm(rules, text):
    # The Basics' keywords are case-insensitive ("If", "End If").
    return text.lower() if rules.get("name") in BASICS else text


def _keyword(rules, token, words):
    return token.style in KEYWORD_STYLES and _norm(rules, token.text) in words


# --- koLanguageKeywordBase ----------------------------------------------

def _token_data(ed, rules):
    pos = ed.currentPos()
    line_start = ed.positionFromLine(ed.lineFromPosition(pos))
    tokens = line_tokens(ed, line_start, pos, rules)
    return tokens, [t for t in tokens if t.style not in DEFAULT_STYLES]


def _width_after(ed, tokens, levels):
    first = tokens[0]
    width = 0 if first.style not in DEFAULT_STYLES else len(first.text.expandtabs(ed.tabWidth()))
    return make_indent(ed, max(0, width + levels * _indent_amount(ed)))


def _starts_with_return_function(rules, words):
    """Lua's "return function ..." and the Basics' "Private/Public
    [Default] Sub/Function" open a block too."""
    name = rules.get("name")
    if len(words) < 2 or words[0].style not in KEYWORD_STYLES or words[1].style not in KEYWORD_STYLES:
        return False
    if name == "Lua":
        return words[0].text == "return" and words[1].text == "function"
    if name in BASICS:
        first, index = words[0].text.lower(), 1
        if first == "public":
            if words[1].text.lower() == "default":
                if len(words) == 2 or words[2].style not in KEYWORD_STYLES:
                    return False
                index = 2
        elif first != "private":
            return False
        return words[index].text.lower() in ("sub", "function")
    return False


def compute_indent(ed, rules):
    """KoLanguageKeywordBase._computeIndent (with the Lua and Basic
    overrides): the indent after a line starting with an indenting
    keyword, else None for the generic indenter."""
    tokens, words = _token_data(ed, rules)
    if not words:
        return None
    if _starts_with_return_function(rules, words):
        return _width_after(ed, tokens, 1)
    indenting = rules["indenting_statements"]
    dedenting = rules.get("keyword_dedenting_keywords") or []
    if not _keyword(rules, words[0], indenting):
        return None
    delta = 1
    for token in words[1:]:
        if token.style in KEYWORD_STYLES:
            text = _norm(rules, token.text)
            if text in indenting:
                delta += 1
            if text in dedenting:
                delta -= 1
    return _width_after(ed, tokens, delta)


def _expected_indent(ed, rules, line):
    """The indent a new line after `line` would get."""
    caret, anchor = ed.currentPos(), ed.anchor()
    end = ed.lineEndPosition(line)
    ed.setCurrentPos(end)
    ed.setAnchor(end)
    try:
        return indentation.compute_indent(ed, rules, "keyword") or ""
    finally:
        ed.setCurrentPos(caret)
        ed.setAnchor(anchor)


def _already_dedented(ed, line, expected):
    """_thisLineAlreadyDedented."""
    return indentation.indent_width_for_line(ed, line - 1) > len(expected.expandtabs(ed.tabWidth()))


def _dedented_text(ed, width):
    width -= _indent_amount(ed)
    return make_indent(ed, width) if width > 0 else ""


def _closing_keywords(rules):
    if rules.get("name") == "Ruby":
        return RUBY_SLIDERS + RUBY_ENDERS
    return rules.get("keyword_dedenting_keywords") or []


def key_pressed(ed, rules, char, prefs):
    """KoLanguageKeywordBase._keyPressedAux: a closing keyword typed at
    the start of a line moves the line back a level. Whether it did."""
    if not (prefs.get("editAutoIndentStyle") or "smart").startswith("smart"):
        return False
    closing = _closing_keywords(rules)
    if not closing:
        return False
    if char in "\r\n":
        return _check_current_and_previous_line(ed, rules, closing)
    pos = ed.currentPos()
    last = ed.positionBefore(pos)
    line = ed.lineFromPosition(last)
    if line == 0:
        return False
    line_start = ed.positionFromLine(line)
    tokens = line_tokens(ed, line_start, last, rules)
    if len(tokens) not in (2, 3) or tokens[0].style not in DEFAULT_STYLES:
        return False
    if not prefs.get(DEDENT_ON_LAST_CHAR_PREF, True) and len(tokens) == 2:
        return False
    if len(tokens) == 3:
        if (tokens[2].style not in DEFAULT_STYLES or len(tokens[2].text) != 1
                or tokens[1].style not in KEYWORD_STYLES):
            return False
    elif tokens[1].style not in KEYWORD_STYLES + VARIABLE_STYLES:
        return False
    if _norm(rules, tokens[1].text) not in closing:
        return False
    expected = _expected_indent(ed, rules, line - 1)
    width = len(tokens[0].text.expandtabs(ed.tabWidth()))
    if len(expected.expandtabs(ed.tabWidth())) != width or _already_dedented(ed, line, expected):
        return False
    ed.beginUndoAction()
    try:
        ed.setTargetRange(line_start, line_start + len(tokens[0].text))
        ed.replaceTarget(_dedented_text(ed, width))
    finally:
        ed.endUndoAction()
    return True


def _check_current_and_previous_line(ed, rules, closing):
    """_checkIndentingCurrentAndPreviousLine: Return right after a
    closing keyword that wasn't dedented yet dedents it and the new
    line."""
    pos = ed.currentPos()
    last = ed.positionBefore(pos)
    line = ed.lineFromPosition(last)
    if line <= 1:
        return False
    line_start = ed.positionFromLine(line)
    tokens = line_tokens(ed, line_start, last, rules)
    if len(tokens) != 1 or tokens[0].style not in DEFAULT_STYLES:
        return False
    previous = line - 1
    previous_tokens = line_tokens(ed, ed.positionFromLine(previous), ed.lineEndPosition(previous) - 1, rules)
    if (len(previous_tokens) != 2 or previous_tokens[0].style not in DEFAULT_STYLES
            or not _keyword(rules, previous_tokens[1], closing)
            or len(previous_tokens[0].text) > len(tokens[0].text)):
        return False
    expected = _expected_indent(ed, rules, previous - 1)
    width = len(previous_tokens[0].text.expandtabs(ed.tabWidth()))
    if len(expected.expandtabs(ed.tabWidth())) != width or _already_dedented(ed, previous, expected):
        return False
    current_ws = _dedented_text(ed, len(tokens[0].text.expandtabs(ed.tabWidth())))
    previous_ws = _dedented_text(ed, width)
    delta = (len(tokens[0].text) - len(current_ws)) + (len(previous_tokens[0].text) - len(previous_ws))
    ed.beginUndoAction()
    try:
        ed.setTargetRange(tokens[0].start, tokens[0].start + len(tokens[0].text))
        ed.replaceTarget(current_ws)
        ed.setTargetRange(previous_tokens[0].start, previous_tokens[0].start + len(previous_tokens[0].text))
        ed.replaceTarget(previous_ws)
        ed.gotoPos(pos - delta)
    finally:
        ed.endUndoAction()
    return True


# --- koRubyLanguage ------------------------------------------------------

RUBY_SLIDERS = ["else", "elsif", "ensure", "rescue", "when"]
RUBY_DEDENTERS = ["break", "redo", "next", "raise", "retry", "return"]
RUBY_LIMITED_OPENERS = ["begin", "class", "def", "for", "module", "case", "if", "unless", "until", "while"]
RUBY_ENDING_OPENERS = ["do"]
RUBY_ENDERS = ["end"]
RUBY_LOOPERS = ("for", "while", "until")
RUBY_MODIFIERS = ("if", "unless", "while", "until", "rescue")
# LexRuby's keywordIsModifier: after these words a keyword starts an
# expression instead of modifying one.
_RUBY_EXPRESSION_WORDS = ("and", "begin", "case", "do", "else", "elsif", "if", "in", "not", "or",
                          "then", "unless", "until", "when", "while", "return", "break", "next")
LINES_TO_ANALYZE = 100


def _is_modifier(ed, pos):
    """LexRuby keywordIsModifier: whether the keyword at `pos` follows
    an expression on its line."""
    line_start = ed.positionFromLine(ed.lineFromPosition(pos))
    p = pos - 1
    while p >= line_start and indentation._char(ed, p) in " \t":
        p -= 1
    if p < line_start:
        return False
    style = ed.styleAt(p)
    if style == OPERATOR_STYLE:
        return indentation._char(ed, p) in ")]}"
    if style in KEYWORD_STYLES:
        end = p + 1
        while p >= line_start and ed.styleAt(p) in KEYWORD_STYLES:
            p -= 1
        return indentation._raw(ed, p + 1, end) not in _RUBY_EXPRESSION_WORDS
    return style not in IGNORABLE_STYLES[:1]  # not after a comment


def _ruby_tokens(ed, rules, start, end):
    """The line's tokens without blanks, modifier keywords demoted."""
    tokens = line_tokens(ed, start, end, rules, DEFAULT_STYLES)
    for token in tokens:
        if token.style in KEYWORD_STYLES and token.text in RUBY_MODIFIERS and _is_modifier(ed, token.start):
            token.style = DEMOTED
    return tokens


def _do_preceded_by_looper(tokens):
    """_do_preceded_by_looper: "while x do" counts once."""
    for token in reversed(tokens):
        if token.style in KEYWORD_STYLES and token.text in RUBY_LOOPERS:
            return True
        if token.style == OPERATOR_STYLE and token.text == ";":
            return False
    return False


def _keywords_change(tokens, index, text):
    """_calc_keywords_change."""
    if text in RUBY_ENDERS:
        return -1
    if text in RUBY_SLIDERS:
        return 1 if index == 0 else 0
    if text in RUBY_DEDENTERS:
        if any(t.style == DEMOTED for t in tokens[index + 1:]):
            return 0
        return -1
    if text in RUBY_LIMITED_OPENERS:
        return 1
    if text in RUBY_ENDING_OPENERS:
        return 0 if _do_preceded_by_looper(tokens[:index]) else 1
    return 0


def _actual_indent(ed, line, upto=None):
    return indentation.indent_for_line(ed, line, upto)


def _block_balance(ed, rules, line):
    """Openers minus enders on a line (Ruby's fold level change)."""
    tokens = _ruby_tokens(ed, rules, ed.positionFromLine(line), ed.lineEndPosition(line))
    balance = 0
    for index, token in enumerate(tokens):
        if token.style in KEYWORD_STYLES:
            if token.text in RUBY_ENDERS:
                balance -= 1
            elif token.text in RUBY_LIMITED_OPENERS:
                balance += 1
            elif token.text in RUBY_ENDING_OPENERS and not _do_preceded_by_looper(tokens[:index]):
                balance += 1
        elif token.style == OPERATOR_STYLE and token.text in "{}":
            balance += 1 if token.text == "{" else -1
    return balance


def _block_opener(ed, rules, line, minimum):
    """getFoldParent: the line that opened the block `line` is in."""
    depth = 1
    for previous in range(line - 1, minimum - 1, -1):
        depth -= _block_balance(ed, rules, previous)
        if depth <= 0:
            return previous
    return None


def _line_ends_with_style(ed, style, line):
    end = min(ed.lineEndPosition(line), ed.length() - 1)
    return ed.styleAt(end) == style


def _is_continuation_line(ed, line):
    start, end = ed.positionFromLine(line), ed.lineEndPosition(line) - 1
    if end < start:
        return False
    if ed.styleAt(end) not in DEFAULT_STYLES:
        return False
    return indentation._char(ed, end) == "\\"


def ruby_indent(ed, rules):
    """KoRubyLanguage._calcIndentLevel."""
    pos = ed.currentPos()
    analysis = indentation._Analysis(ed, rules)
    continuation = analysis.continuation_line_indent(pos)
    if continuation is not None:
        return continuation
    initial = line = ed.lineFromPosition(pos)
    minimum = max(initial - LINES_TO_ANALYZE, 0)
    line_start = ed.positionFromLine(line)
    tokens = _ruby_tokens(ed, rules, line_start, pos)
    delta = 0
    amount = _indent_amount(ed)
    open_chars, close_chars = rules["lineup_open_chars"], rules["lineup_close_chars"]
    while line >= 0:
        index = len(tokens) - 1
        while index >= 0:
            token = tokens[index]
            style, text, token_pos = token.style, token.text, token.start
            if style in (OPERATOR_STYLE, 16):
                if text in open_chars:
                    delta = max(delta, 0)
                    column = ed.column(token_pos) + 1 + delta * amount
                    if index == len(tokens) - 1 and token_pos + len(text) == ed.lineEndPosition(
                            ed.lineFromPosition(token_pos)):
                        column = min(column, indentation.indent_width_for_line(ed, line) + amount)
                    return make_indent(ed, column)
                if text in rules["indent_open_chars"]:
                    delta += 1
                elif text in close_chars + rules["indent_close_chars"]:
                    match = ed.braceMatch(token_pos, 0)
                    if match < 0 or match >= token_pos:
                        pass  # an extra closer
                    else:
                        match_line = ed.lineFromPosition(match)
                        if match_line < minimum:
                            return _actual_indent(ed, line)
                        if match_line == line:
                            index = _find_token(tokens, index - 1, match)
                        else:
                            line = match_line
                            line_start = ed.positionFromLine(line)
                            if match <= line_start:
                                break
                            tokens = _ruby_tokens(ed, rules, line_start, match)
                            index = _find_token(tokens, len(tokens) - 1, match)
            elif style in KEYWORD_STYLES:
                delta += _keywords_change(tokens, index, text)
            elif (style in STRING_STYLES and index == 0 and line > 0
                  and not _line_ends_with_style(ed, style, line)
                  and _line_ends_with_style(ed, style, line - 1)):
                # The end of a string that started on an earlier line.
                start = token_pos
                while start > 0 and ed.styleAt(start) == style:
                    start -= 1
                start_line = ed.lineFromPosition(start)
                if start_line >= line:
                    return _actual_indent(ed, line)
                line = start_line
                line_start = ed.positionFromLine(line)
                if start <= line_start:
                    break
                tokens = _ruby_tokens(ed, rules, line_start, start)
                index = _find_token(tokens, len(tokens) - 1, start)
            index -= 1
        if line > 0 and _is_continuation_line(ed, line - 1):
            line -= 1
            line_start = ed.positionFromLine(line)
            pos = ed.lineEndPosition(line)
            tokens = _ruby_tokens(ed, rules, line_start, pos)
        else:
            break
    if delta == 0:
        return _actual_indent(ed, line, pos if line == ed.lineFromPosition(pos) else None)
    if delta > 0:
        return make_indent(ed, indentation.indent_width_for_line(ed, line) + delta * amount)
    while delta < 0:
        parent = _block_opener(ed, rules, line, minimum)
        if parent is None or parent >= line:
            break
        line = parent
        delta += 1
    return _actual_indent(ed, line)


def _find_token(tokens, index, target):
    """_find_token: back to the token at `target` (the caller steps
    past it)."""
    start = index
    while index >= 0:
        position = tokens[index].start
        if position == target:
            return index
        if position < target:
            break
        index -= 1
    return start if index == start else start + 1


def ruby_do_header(ed, rules):
    """_handleEndDoHeader (bug 101194): the closing "|" of
    `x.each do |a, b|` at the end of a line puts an "end" on the next
    line. Whether it did."""
    pos = ed.currentPos()
    line = ed.lineFromPosition(pos)
    line_end = ed.lineEndPosition(line)
    if pos < line_end and indentation._text(ed, pos, line_end).strip():
        return False
    line_start = ed.positionFromLine(line)
    tokens = line_tokens(ed, line_start, pos, rules, DEFAULT_STYLES)
    if len(tokens) < 5:
        return False
    tokens.reverse()
    if tokens[0].text != "|":
        return False
    del tokens[0]
    while len(tokens) > 1:
        if tokens[0].style not in VARIABLE_STYLES:
            return False
        del tokens[0]
        if tokens[0].text != ",":
            break
        del tokens[0]
    if not tokens or tokens[0].text != "|":
        return False
    del tokens[0]
    if not tokens or tokens[0].text != "do" or tokens[0].style not in KEYWORD_STYLES:
        return False
    indent = _actual_indent(ed, line)
    width = len(indent.expandtabs())
    if line < ed.lineCount() - 1:
        following = indentation._text(ed, ed.positionFromLine(line + 1), ed.lineEndPosition(line + 1))
        match = re.match(r"(\s*)(\S*)", following)
        following_width = len(match.group(1).expandtabs())
        if following_width > width or (following_width == width and match.group(2) == "end"):
            return False
    ed.insertText(pos, indentation.eol_string(ed) + indent + "end")
    return True

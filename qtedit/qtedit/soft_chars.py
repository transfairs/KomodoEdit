"""Komodo's soft characters: typing "(", "[", "{" or a quote inserts its
closing partner, marked "soft" until the caret leaves it.

Ported from Komodo 12.10:

- which partner, and when: KoLanguageBase.determine_soft_char with
  _can_insert_soft_char_at_eol_only / _or_before_ident
  (enableSmartSoftCharactersInsideLine), the quote check
  _softchar_accept_match_outside_strings and, for C-like languages,
  _acceptUnlessNextLineIsIndented (src/languages/koLanguageServiceBase.py)
- typing over a soft character, Backspace removing the pair, Tab
  skipping soft characters (enableSmartTabSkipsSoftCharacters), Escape,
  mouse clicks and caret moves hardening them: the keypress/mouseup
  handlers of src/chrome/komodo/content/bindings/scintilla.p.xml
- the look: Default.ksf's soft_characters indicator (INDIC_PLAIN in
  #81A2BE, Komodo's DECORATOR_SOFT_CHAR = 17)

Not ported: wrapping an indented next line in a new "{ }" block
(_acceptUnlessNextLineIsIndented's cases 3-7; qtedit inserts no "}"
there, as Komodo does when it decides not to wrap) and languages' own
softchar_accept_* overrides (Python's triple quotes, markup).
"""
import re

from pyside6_scintilla import Scintilla

from qtedit import indentation
from pyside6_scintilla import colour_from_scintilla

INDICATOR = indentation.SOFT_CHAR_INDICATOR  # koILintResult.DECORATOR_SOFT_CHAR = 17
INDICATOR_COLOR = 0xBEA281  # Default.ksf soft_characters color 12493441 (BGR)
# KoLanguageBase.matchingSoftChars
MATCHING = {"(": ")", "{": "}", "[": "]", '"': '"', "'": "'"}
BRACKETS = {"(": ")", "{": "}", "[": "]"}
_IDENT_RE = re.compile(r"\w")
DEFAULT_STYLES = (0, 32)  # unstyled text, STYLE_DEFAULT


def setup(ed):
    ed.indicSetStyle(INDICATOR, Scintilla.IndicatorStyle.Plain)
    ed.indicSetFore(INDICATOR, colour_from_scintilla(INDICATOR_COLOR))
    ed.indicSetAlpha(INDICATOR, 255)
    ed.indicSetOutlineAlpha(INDICATOR, 255)
    ed.indicSetUnder(INDICATOR, False)


def is_soft(ed, pos):
    return pos < ed.length() and ed.indicatorValueAt(INDICATOR, pos) != 0


def soft_end(ed, pos):
    """The end of the run of soft characters starting at `pos`."""
    return ed.indicatorEnd(INDICATOR, pos) if is_soft(ed, pos) else pos


def harden(ed, start=0, end=None):
    end = ed.length() if end is None else end
    if end > start:
        ed.setIndicatorCurrent(INDICATOR)
        ed.indicatorClearRange(start, end - start)


def _char(ed, pos):
    return chr(ed.charAt(pos) & 0xFF)


def determine(ed, rules, char, char_pos, inside_line):
    """determine_soft_char: the partner to insert after `char` (just
    typed at `char_pos`), or None."""
    if ed.selectionMode() != Scintilla.SelectionMode.Stream or ed.selections() > 1:
        return None
    next_pos = char_pos + 1
    line = ed.lineFromPosition(char_pos)
    line_end = ed.lineEndPosition(line)
    if next_pos != line_end:
        if inside_line:
            next_char = ed.textRange(next_pos, ed.positionAfter(next_pos))
            if _IDENT_RE.match(next_char):
                return None
        elif not is_soft(ed, next_pos):
            return None
    candidate = MATCHING[char]
    if char in "\"'":
        return _accept_outside_strings(ed, char_pos, candidate)
    if char == "{" and rules.get("soft_brace_check"):
        return _accept_unless_next_line_is_indented(ed, line, candidate)
    return candidate


def _accept_outside_strings(ed, pos, candidate):
    """_softchar_accept_match_outside_strings: only a quote that starts a
    new style run (a string), never in unstyled text."""
    style = ed.styleAt(pos)
    if style in DEFAULT_STYLES:
        return None
    if pos == 0:
        return candidate
    if ed.styleAt(pos - 1) == style:
        return None  # inside a string (or comment)
    return candidate


def _accept_unless_next_line_is_indented(ed, line, candidate):
    """_acceptUnlessNextLineIsIndented, cases 1 and 2: a soft "}" at the
    end of the buffer or when the next line isn't indented under this
    one; otherwise none."""
    if ed.lineEndPosition(line) == ed.textLength():
        return candidate
    if indentation.indent_width_for_line(ed, line + 1) <= indentation.indent_width_for_line(ed, line):
        return candidate
    return None


def char_added(ed, rules, char, inside_line):
    """After `char` was typed: insert its soft partner."""
    if char not in MATCHING:
        return
    pos = ed.currentPos()
    soft = determine(ed, rules, char, pos - 1, inside_line)
    if not soft:
        return
    ed.insertText(pos, soft)
    ed.setIndicatorCurrent(INDICATOR)
    ed.indicatorFillRange(pos, len(soft))


def type_over(ed, char):
    """scintilla.xml keypress: typing the soft character at the caret
    steps over it. Returns True when the key was handled."""
    pos = ed.currentPos()
    if pos == ed.anchor() and is_soft(ed, pos) and _char(ed, pos) == char:
        harden(ed, pos, pos + 1)
        ed.gotoPos(pos + 1)
        return True
    return False


def before_backspace(ed):
    """Backspace between an opening character and its soft partner
    removes the partner as well."""
    pos = ed.currentPos()
    if pos > 0 and pos == ed.anchor() and is_soft(ed, pos):
        left, right = _char(ed, pos - 1), _char(ed, pos)
        if left == right or BRACKETS.get(left) == right:
            ed.setTargetRange(pos, pos + 1)
            ed.replaceTarget("")


def skip(ed):
    """Tab (enableSmartTabSkipsSoftCharacters): jump past the soft
    characters at the caret. Returns True when there were any."""
    pos = ed.currentPos()
    if not is_soft(ed, pos) or ed.lineFromPosition(ed.selectionStart()) != ed.lineFromPosition(
            ed.selectionEnd()):
        return False
    end = soft_end(ed, pos)
    harden(ed, pos, end)
    ed.gotoPos(end)
    return True


def caret_moved(ed, old_pos):
    """Harden the soft characters the caret moved away from: all of
    them when it left the run, those it passed when it moved into it."""
    new_pos = ed.currentPos()
    if new_pos == old_pos or not is_soft(ed, old_pos):
        return
    end = soft_end(ed, old_pos)
    harden(ed, old_pos, end if new_pos < old_pos or new_pos >= end else new_pos)

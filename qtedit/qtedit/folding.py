"""Fold levels for buffers qtedit lexes with Pygments, as Komodo's
Scintilla lexers compute them.

Komodo shows the fold margin for a language when its lexer service
supportsFolding (koDocumentSettingsManager._apply_editFoldStyle), and
Scintilla's lexer for the language sets the levels. Ported here:

- indentation folding, Scintilla's FoldPyDoc (src/scintilla/lexers/
  LexPython.cxx) with Komodo's fold.quotes.python=1 for Python and
  without it for YAML (FoldYAMLDoc folds the same way)
- brace folding, LexerCPP::Fold (LexCPP.cxx) with Komodo's
  fold.comment=1 and fold.at.else from foldSeparateBlockParts (a
  "} else {" line heads its own fold): "{" "[" open and "}" "]" close a
  fold, so do multi-line "/* */" comments and
  "//{" "//}" markers. Also used for the other brace languages (CSS,
  Perl, Tcl, Bash, PowerShell), whose lexers fold their braces as well.

fold.compact is off (Komodo doesn't set it), so blank lines carry no
white flag. Foldable languages with keyword folding (Ruby, Lua, SQL,
Pascal, ...) get the margin but no fold points.
"""
import bisect
import json

from pygments.token import Comment, Operator, Punctuation, String
from pyside6_scintilla import Scintilla

from qtedit.indentation import LANGUAGES_PATH

BASE = 0x400
WHITE = 0x1000
HEADER = 0x2000
NUMBER_MASK = 0x0FFF

INDENT_LEXERS = {"PYTHON": True, "YAML": False}  # lexer -> fold.quotes.python
BRACE_LEXERS = {"CPP", "CSS", "PERL", "TCL", "BASH", "POWERSHELL"}

_folding = None


def _language_folding(language):
    global _folding
    if _folding is None:
        try:
            with open(LANGUAGES_PATH, encoding="utf-8") as f:
                _folding = json.load(f).get("folding", {})
        except (OSError, ValueError):
            _folding = {}
    return _folding.get(language or "", {})


def foldable(language):
    """Whether Komodo shows the fold margin for `language`."""
    return bool(_language_folding(language).get("foldable"))


def fold_levels(language, text, tokens, at_else=False):
    """Scintilla fold levels, one per line of `text`, from its Pygments
    `tokens` ((token_type, value) pairs covering `text`); None when
    Komodo's lexer for the language doesn't fold (flat levels). `at_else`
    is brace folding's fold.at.else."""
    info = _language_folding(language)
    if not info.get("foldable"):
        return None
    lexer = info.get("lexer")
    lines = text.count("\n") + 1
    if lexer in INDENT_LEXERS:
        quotes = _triple_quote_ranges(tokens) if INDENT_LEXERS[lexer] else []
        levels = _IndentFolder(text, quotes).levels()
    elif lexer in BRACE_LEXERS:
        levels = _brace_levels(tokens, at_else)
    else:
        return None
    levels = levels[:lines]
    return levels + [levels[-1] if levels else BASE] * (lines - len(levels))


# Indentation folding (FoldPyDoc) ------------------------------------------

def _triple_quote_ranges(tokens):
    """(start, end) character ranges of triple-quoted strings, Scintilla's
    SCE_P_TRIPLE/TRIPLEDOUBLE styles."""
    ranges, pos, start, closer = [], 0, None, None
    for token_type, value in tokens:
        if token_type in String:
            body = value.lstrip("rRuUbBfF")
            if closer is None and body[:3] in ('"""', "'''"):
                quote = body[:3]
                if len(body) >= 6 and body.endswith(quote):
                    ranges.append((pos, pos + len(value)))  # one token (a docstring)
                else:
                    start, closer = pos, quote
            elif closer is not None and value.endswith(closer) and token_type not in String.Escape:
                ranges.append((start, pos + len(value)))
                start = closer = None
        pos += len(value)
    if closer is not None:
        ranges.append((start, pos))
    return ranges


class _IndentFolder:
    def __init__(self, text, quote_ranges):
        self.text = text
        self.lines = text.split("\n")
        self.starts = [0]
        for line in self.lines[:-1]:
            self.starts.append(self.starts[-1] + len(line) + 1)
        self.quote_starts = [start for start, _end in quote_ranges]
        self.quote_ranges = quote_ranges

    def in_quote(self, pos):
        index = bisect.bisect_right(self.quote_starts, pos) - 1
        return index >= 0 and pos < self.quote_ranges[index][1]

    def indent_amount(self, line):
        """Accessor::IndentAmount: the indentation (tabs to multiples of
        8) plus BASE, with WHITE for blank lines."""
        text = self.lines[line]
        indent = 0
        for ch in text:
            if ch == " ":
                indent += 1
            elif ch == "\t":
                indent = (indent // 8 + 1) * 8
            else:
                break
        rest = text.lstrip(" \t")
        if not rest or rest[0] == "\r":
            return indent + BASE | WHITE
        return indent + BASE

    def is_comment_line(self, line):
        return self.lines[line].lstrip(" \t").startswith("#")

    def is_quote(self, line):
        """The style at the start of `line` is a triple-quoted string
        (at the end of the document: the last character's)."""
        if line >= len(self.lines):
            return False
        pos = self.starts[line]
        if pos == len(self.text):
            pos -= 1
        return pos >= 0 and self.in_quote(pos)

    def levels(self):
        doc_lines = len(self.lines) - 1
        levels = [BASE] * len(self.lines)
        line_current = 0
        indent_current = self.indent_amount(0)
        indent_current_level = indent_current & NUMBER_MASK
        prev_quote = False
        while line_current <= doc_lines:
            lev = indent_current
            line_next = line_current + 1
            indent_next = indent_current
            quote = False
            if line_next <= doc_lines:
                indent_next = self.indent_amount(line_next)
                quote = self.is_quote(line_next)
            quote_start = quote and not prev_quote
            quote_continue = quote and prev_quote
            if not quote or not prev_quote:
                indent_current_level = indent_current & NUMBER_MASK
            if quote:
                indent_next = indent_current_level
            if indent_next & WHITE:
                indent_next = WHITE | indent_current_level
            if quote_start:
                lev |= HEADER  # fold point at the start of a triple-quoted string
            elif quote_continue or prev_quote:
                lev += 1
            # Blank and comment lines take the level of what follows.
            while (not quote and line_next < doc_lines
                   and (indent_next & WHITE or self.is_comment_line(line_next))):
                line_next += 1
                indent_next = self.indent_amount(line_next)
            level_after = indent_next & NUMBER_MASK
            level_before = max(indent_current_level, level_after)
            skip_level = level_after
            for skip_line in range(line_next - 1, line_current, -1):
                skip_indent = self.indent_amount(skip_line)
                if ((skip_indent & NUMBER_MASK) > level_after and not skip_indent & WHITE
                        and not self.is_comment_line(skip_line)):
                    skip_level = level_before
                levels[skip_line] = skip_level
            if not quote and not indent_current & WHITE:
                if (indent_current & NUMBER_MASK) < (indent_next & NUMBER_MASK):
                    lev |= HEADER
            prev_quote = quote
            levels[line_current] = lev & ~WHITE  # fold.compact off
            indent_current = indent_next
            line_current = line_next
        return levels


# Brace folding (LexerCPP::Fold) --------------------------------------------

_OTHER, _STREAM_COMMENT, _LINE_COMMENT, _OPERATOR = range(4)


def _kind(token_type, value):
    if token_type in Comment:
        if token_type in Comment.Preproc:
            return _OTHER  # fold.preprocessor is off
        if token_type in Comment.Multiline or value.startswith("/*"):
            return _STREAM_COMMENT
        return _LINE_COMMENT
    if token_type in Operator or token_type in Punctuation:
        return _OPERATOR
    return _OTHER


def _brace_levels(tokens, at_else=False):
    pieces = [(_kind(t, v), v) for t, v in tokens if v]
    levels = []
    current = following = minimum = BASE
    in_line_comment = False

    def level():
        # fold.at.else: the lowest level before a "{" on the line.
        use = minimum if at_else else current
        return use | (HEADER if use < following else 0)

    def end_line():
        nonlocal current, minimum, in_line_comment
        levels.append(level())
        current = minimum = following
        in_line_comment = False

    prev_kind = _OTHER
    for index, (kind, value) in enumerate(pieces):
        if kind == _LINE_COMMENT:
            in_line_comment = True
            if value.startswith("//{"):
                following += 1
            elif value.startswith("//}"):
                following -= 1
        if kind == _STREAM_COMMENT and prev_kind != _STREAM_COMMENT and not in_line_comment:
            following += 1
        if kind == _OPERATOR:
            for ch in value:
                if ch in "{[":
                    minimum = min(minimum, following)
                    following += 1
                elif ch in "}]":
                    if following > BASE:
                        following -= 1
                elif ch == "\n":
                    end_line()
        else:
            for _ in range(value.count("\n")):
                end_line()
        if kind == _STREAM_COMMENT and not in_line_comment:
            next_kind = pieces[index + 1][0] if index + 1 < len(pieces) else _OTHER
            if next_kind != _STREAM_COMMENT and not value.endswith("\n"):
                following -= 1
        prev_kind = kind
    levels.append(level())
    return levels


def contracted_fold_points(ed):
    """koDocumentSettingsManager.applyViewSettingsToDocument's
    foldPoints: the lines of the contracted folds."""
    points = []
    line = ed.contractedFoldNext(0)
    while line != -1:
        points.append(line)
        line = ed.contractedFoldNext(line + 1)
    return points


def restore_fold_points(ed, points):
    """applyDocumentSettingsToView (editRestoreFoldPoints)."""
    header = int(Scintilla.FoldLevel.HeaderFlag)
    for line in points:
        if 0 <= line < ed.lineCount() and ed.foldLevel(line) & header and ed.foldExpanded(line):
            ed.toggleFold(line)

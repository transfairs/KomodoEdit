"""Scintilla's LexCPP.cxx (Komodo's version, src/scintilla/lexers) in
Python, for SilverCity's C++ lexer: what find_lexer_module_by_id(SCLEX_CPP)
returns. codeintel's JavaScript and Node.js support lexes with it.

LexerCPP::Lex is followed statement for statement with the options at the
values SilverCity left them (its PropertySet is never filled for these
languages): "$" starts an identifier but does not continue one, there are
no backquoted, triple-quoted, hash-quoted or verbatim-with-escapes
strings and no escape-sequence styling. The preprocessor is styled but not
tracked (#if sections never turn inactive): JavaScript has none, and the
inactive styles would only confuse codeintel. Task markers need a sixth
keyword list, which SilverCity never passes, so they are left out.

The lexer works on characters, not UTF-8 bytes; every non-ASCII
character is a word character, as every byte >= 0x80 was.
"""
from .ScintillaConstants import (
    SCE_C_CHARACTER, SCE_C_COMMENT, SCE_C_COMMENTDOC, SCE_C_COMMENTDOCKEYWORD,
    SCE_C_COMMENTDOCKEYWORDERROR, SCE_C_COMMENTLINE, SCE_C_COMMENTLINEDOC, SCE_C_DEFAULT,
    SCE_C_GLOBALCLASS, SCE_C_IDENTIFIER, SCE_C_NUMBER, SCE_C_OPERATOR, SCE_C_PREPROCESSOR,
    SCE_C_PREPROCESSORCOMMENT, SCE_C_PREPROCESSORCOMMENTDOC, SCE_C_REGEX, SCE_C_STRING,
    SCE_C_STRINGEOL, SCE_C_STRINGRAW, SCE_C_USERLITERAL, SCE_C_UUID, SCE_C_VERBATIM, SCE_C_WORD,
    SCE_C_WORD2,
)

NUL = "\0"
_OPERATORS = set("%^&*()-+=|{}[]:;<>,/?!.~")
_OK_BEFORE_RE = set("([{}=,:;!%^&*|?~+-")
_COULD_BE_POST_OP = set("+-")
_DOXYGEN_EXTRA = set("$@\\&<>#{}[]")
_INVALID_RAW_FIRST = set(" )\\\t\v\f\n")


def _is_ascii_alpha(ch):
    return ch.isascii() and ch.isalpha()


def _is_alnum(ch):
    return ch.isascii() and ch.isalnum()


def IsADigit(ch):
    return "0" <= ch <= "9"


def IsASpace(ch):
    return ch in " \t\n\r\v\f"


def isoperator(ch):
    return ch in _OPERATORS


def is_word(ch):
    """setWord: alphanumerics, "._" and everything from 0x80 on."""
    return ch >= "\x80" or _is_alnum(ch) or ch in "._"


def is_word_start(ch):
    """setWordStart with identifiersAllowDollars."""
    return ch >= "\x80" or _is_ascii_alpha(ch) or ch in "_$"


def is_doxygen(ch):
    return _is_ascii_alpha(ch) or ch in _DOXYGEN_EXTRA


def IsSpaceEquiv(state):
    return (state <= SCE_C_COMMENTDOC or state in (SCE_C_COMMENTLINEDOC, SCE_C_COMMENTDOCKEYWORD,
                                                   SCE_C_COMMENTDOCKEYWORDERROR))


class Accessor:
    """LexAccessor over a str: the characters, the styling and the lines."""

    def __init__(self, text):
        self.text = text
        self.length = len(text)
        self.styles = [SCE_C_DEFAULT] * len(text)
        self.start_seg = 0
        self.line_starts = [0] + [i + 1 for i, c in enumerate(text) if c == "\n"]

    def __getitem__(self, pos):
        return self.text[pos] if 0 <= pos < self.length else " "

    def SafeGetCharAt(self, pos, default=" "):
        return self.text[pos] if 0 <= pos < self.length else default

    def StyleAt(self, pos):
        return self.styles[pos] if 0 <= pos < self.length else 0

    def GetStartSegment(self):
        return self.start_seg

    def StartSegment(self, pos):
        self.start_seg = pos

    def ColourTo(self, pos, style):
        if pos >= self.start_seg:
            for i in range(self.start_seg, min(pos + 1, self.length)):
                self.styles[i] = style
            self.start_seg = pos + 1

    def GetLine(self, pos):
        import bisect
        return bisect.bisect_right(self.line_starts, pos) - 1

    def LineStart(self, line):
        if line < 0:
            return 0
        return self.line_starts[line] if line < len(self.line_starts) else self.length

    def LineEnd(self, line):
        """The position of the line's end-of-line characters."""
        end = self.LineStart(line + 1)
        if line + 1 < len(self.line_starts):
            end -= 1  # the "\n"
            if end > 0 and self.text[end - 1] == "\r":
                end -= 1
        return end


class StyleContext:
    """lexlib/StyleContext.h for single-character widths."""

    def __init__(self, start, length, init_style, styler):
        self.styler = styler
        self.endPos = start + length
        self.lengthDocument = styler.length
        if self.endPos == self.lengthDocument:
            self.endPos += 1
        self.currentPos = start
        self.state = init_style
        styler.StartSegment(start)
        self.currentLine = styler.GetLine(start)
        self.lineStartNext = styler.LineStart(self.currentLine + 1)
        self.lineDocEnd = styler.GetLine(self.lengthDocument)
        self.atLineStart = styler.LineStart(self.currentLine) == start
        self.atLineEnd = False
        self.chPrev = NUL
        self.width = 0
        self._get_next_char()
        self.ch = self.chNext
        self.width = 1
        self._get_next_char()

    def _get_next_char(self):
        self.chNext = self.styler.SafeGetCharAt(self.currentPos + self.width, NUL)
        if self.currentLine < self.lineDocEnd:
            self.atLineEnd = self.currentPos >= self.lineStartNext - 1
        else:
            self.atLineEnd = self.currentPos >= self.lineStartNext

    def More(self):
        return self.currentPos < self.endPos

    def Forward(self, count=1):
        for _i in range(count):
            if self.currentPos < self.endPos:
                self.atLineStart = self.atLineEnd
                if self.atLineStart:
                    self.currentLine += 1
                    self.lineStartNext = self.styler.LineStart(self.currentLine + 1)
                self.chPrev = self.ch
                self.currentPos += 1
                self.ch = self.chNext
                self._get_next_char()
            else:
                self.atLineStart = False
                self.chPrev = self.ch = self.chNext = " "
                self.atLineEnd = True

    def _colour(self):
        self.styler.ColourTo(self.currentPos - (2 if self.currentPos > self.lengthDocument else 1),
                             self.state)

    def SetState(self, state):
        self._colour()
        self.state = state

    def ForwardSetState(self, state):
        self.Forward()
        self._colour()
        self.state = state

    def ChangeState(self, state):
        self.state = state

    def Complete(self):
        self._colour()

    def Match(self, ch0, ch1=None):
        if ch1 is not None:
            return self.ch == ch0 and self.chNext == ch1
        if len(ch0) == 1:
            return self.ch == ch0
        for n, c in enumerate(ch0):
            if self.styler.SafeGetCharAt(self.currentPos + n, NUL) != c:
                return False
        return True

    def GetCurrent(self, size):
        start = self.styler.GetStartSegment()
        return self.styler.text[start:self.currentPos][:size - 1]


def FollowsPostfixOperator(sc, styler):
    pos = sc.currentPos - 1
    while pos > 0:
        ch = styler[pos]
        if ch in "+-":
            return styler[pos - 1] == ch
        pos -= 1
    return False


class _Pos:
    def __init__(self, pos):
        self.pos = pos


def _sjslb_skip_comments_and_white_space(p, styler):
    while p.pos > 0:
        if styler.StyleAt(p.pos) > SCE_C_COMMENTDOC:
            break
        p.pos -= 1


def _sjslb_match_styled_char(target_style, target_char, p, styler):
    if p.pos < 0:
        return False
    if styler.StyleAt(p.pos) != target_style or styler.SafeGetCharAt(p.pos) != target_char:
        return False
    p.pos -= 1
    return True


def _sjslb_match_identifier(p, styler):
    start = p.pos
    while p.pos >= 0:
        if styler.StyleAt(p.pos) != SCE_C_IDENTIFIER:
            break
        p.pos -= 1
    return p.pos < start


def _sjslb_match_keyword(kwd, p, styler):
    i = len(kwd) - 1
    while p.pos >= 0 and i >= 0:
        if styler.SafeGetCharAt(p.pos) != kwd[i] or styler.StyleAt(p.pos) != SCE_C_WORD:
            return False
        p.pos -= 1
        i -= 1
    return i == -1 and (p.pos == -1 or styler.StyleAt(p.pos) != SCE_C_WORD)


def startsJavaScriptLambdaBody(sc, styler):
    """function optName (name {, name}* ) <|>"""
    p = _Pos(sc.currentPos - 1)
    _sjslb_skip_comments_and_white_space(p, styler)
    if not _sjslb_match_styled_char(SCE_C_OPERATOR, ")", p, styler):
        return False
    _sjslb_skip_comments_and_white_space(p, styler)
    if _sjslb_match_identifier(p, styler):
        while p.pos > 7:
            _sjslb_skip_comments_and_white_space(p, styler)
            if not _sjslb_match_styled_char(SCE_C_OPERATOR, ",", p, styler):
                break
            _sjslb_skip_comments_and_white_space(p, styler)
            if not _sjslb_match_identifier(p, styler):
                return False
    _sjslb_skip_comments_and_white_space(p, styler)
    if not _sjslb_match_styled_char(SCE_C_OPERATOR, "(", p, styler):
        return False
    _sjslb_skip_comments_and_white_space(p, styler)
    _sjslb_match_identifier(p, styler)
    _sjslb_skip_comments_and_white_space(p, styler)
    return _sjslb_match_keyword("function", p, styler)


def followsReturnKeyword(sc, styler):
    pos = sc.currentPos
    line_start = styler.LineStart(styler.GetLine(pos))
    pos -= 1
    while pos > line_start:
        if styler.SafeGetCharAt(pos) not in " \t":
            break
        pos -= 1
    for c in "nruter":
        if pos < line_start or styler.SafeGetCharAt(pos) != c:
            return False
        pos -= 1
    return True


def colourise(styler, keyword_lists):
    """LexerCPP::Lex over the whole buffer, from SCE_C_DEFAULT."""
    def words(index):
        return keyword_lists[index] if len(keyword_lists) > index and keyword_lists[index] else ()
    keywords, keywords2, keywords3, keywords4 = (words(i) for i in range(4))

    chPrevNonWhite = " "
    visibleChars = 0
    lastWordWasUUID = False
    styleBeforeDCKeyword = SCE_C_DEFAULT
    continuationLine = False
    isIncludePreprocessor = False
    isStringInPreprocessor = False
    inRERange = False
    seenDocKeyBrace = False
    rawStringTerminator = ""
    startPos = 0

    lineCurrent = 0
    sc = StyleContext(0, styler.length, SCE_C_DEFAULT, styler)
    lineEndNext = styler.LineEnd(lineCurrent)

    while sc.More():
        if sc.atLineStart:
            if sc.state in (SCE_C_STRING, SCE_C_CHARACTER):
                sc.SetState(sc.state)
            if sc.state == SCE_C_PREPROCESSOR and not continuationLine:
                sc.SetState(SCE_C_DEFAULT)
            visibleChars = 0
            lastWordWasUUID = False
            isIncludePreprocessor = False
            inRERange = False

        if sc.atLineEnd:
            lineCurrent += 1
            lineEndNext = styler.LineEnd(lineCurrent)

        # Handle line continuation generically.
        if sc.ch == "\\" and sc.currentPos + 1 >= lineEndNext:
            lineCurrent += 1
            lineEndNext = styler.LineEnd(lineCurrent)
            sc.Forward()
            if sc.ch == "\r" and sc.chNext == "\n":
                sc.Forward()
            continuationLine = True
            sc.Forward()
            continue

        atLineEndBeforeSwitch = sc.atLineEnd

        # Determine if the current state should terminate.
        state = sc.state
        if state == SCE_C_OPERATOR:
            sc.SetState(SCE_C_DEFAULT)
        elif state == SCE_C_NUMBER:
            # We accept almost anything because of hex. and number suffixes
            if sc.ch == "_":
                sc.ChangeState(SCE_C_USERLITERAL)
            elif not (is_word(sc.ch) or sc.ch == "'"
                      or (sc.ch in "+-" and sc.chPrev in "eEpP")):
                sc.SetState(SCE_C_DEFAULT)
        elif state == SCE_C_USERLITERAL:
            if not is_word(sc.ch):
                sc.SetState(SCE_C_DEFAULT)
        elif state == SCE_C_IDENTIFIER:
            if sc.atLineStart or sc.atLineEnd or not is_word(sc.ch) or sc.ch in ".$":
                s = sc.GetCurrent(1000)
                if s in keywords:
                    lastWordWasUUID = s == "uuid"
                    sc.ChangeState(SCE_C_WORD)
                elif s in keywords2:
                    sc.ChangeState(SCE_C_WORD2)
                elif s in keywords4:
                    sc.ChangeState(SCE_C_GLOBALCLASS)
                literalString = sc.ch == '"'
                if literalString or sc.ch == "'":
                    raw = literalString and sc.chPrev == "R" and sc.chNext not in _INVALID_RAW_FIRST
                    if raw:
                        s = s[:-1]
                    valid = (len(s) == 0 or (len(s) == 1 and s in "LuU")
                             or (len(s) == 2 and literalString and s == "u8"))
                    if valid:
                        if literalString:
                            if raw:
                                sc.ChangeState(SCE_C_STRINGRAW)
                                sc.SetState(SCE_C_DEFAULT)
                            else:
                                sc.ChangeState(SCE_C_STRING)
                        else:
                            sc.ChangeState(SCE_C_CHARACTER)
                    else:
                        sc.SetState(SCE_C_DEFAULT)
                else:
                    sc.SetState(SCE_C_DEFAULT)
        elif state == SCE_C_PREPROCESSOR:
            if isStringInPreprocessor and (sc.Match(">") or sc.Match('"') or sc.atLineEnd):
                isStringInPreprocessor = False
            elif not isStringInPreprocessor:
                if (isIncludePreprocessor and sc.Match("<")) or sc.Match('"'):
                    isStringInPreprocessor = True
                elif sc.Match("/", "*"):
                    if sc.Match("/**") or sc.Match("/*!"):
                        sc.SetState(SCE_C_PREPROCESSORCOMMENTDOC)
                    else:
                        sc.SetState(SCE_C_PREPROCESSORCOMMENT)
                    sc.Forward()
                elif sc.Match("/", "/"):
                    sc.SetState(SCE_C_DEFAULT)
        elif state in (SCE_C_PREPROCESSORCOMMENT, SCE_C_PREPROCESSORCOMMENTDOC):
            if sc.Match("*", "/"):
                sc.Forward()
                sc.ForwardSetState(SCE_C_PREPROCESSOR)
                continue
        elif state == SCE_C_COMMENT:
            if sc.Match("*", "/"):
                sc.Forward()
                sc.ForwardSetState(SCE_C_DEFAULT)
        elif state == SCE_C_COMMENTDOC:
            if sc.Match("*", "/"):
                sc.Forward()
                sc.ForwardSetState(SCE_C_DEFAULT)
            elif sc.ch in "@\\" and sc.ch != NUL:
                if (IsASpace(sc.chPrev) or sc.chPrev == "*") and not IsASpace(sc.chNext):
                    styleBeforeDCKeyword = SCE_C_COMMENTDOC
                    sc.SetState(SCE_C_COMMENTDOCKEYWORD)
        elif state == SCE_C_COMMENTLINE:
            if sc.atLineStart and not continuationLine:
                sc.SetState(SCE_C_DEFAULT)
        elif state == SCE_C_COMMENTLINEDOC:
            if sc.atLineStart and not continuationLine:
                sc.SetState(SCE_C_DEFAULT)
            elif sc.ch in "@\\" and sc.ch != NUL:
                if (IsASpace(sc.chPrev) or sc.chPrev in "/!") and not IsASpace(sc.chNext):
                    styleBeforeDCKeyword = SCE_C_COMMENTLINEDOC
                    sc.SetState(SCE_C_COMMENTDOCKEYWORD)
        elif state == SCE_C_COMMENTDOCKEYWORD:
            if styleBeforeDCKeyword == SCE_C_COMMENTDOC and sc.Match("*", "/"):
                sc.ChangeState(SCE_C_COMMENTDOCKEYWORDERROR)
                sc.Forward()
                sc.ForwardSetState(SCE_C_DEFAULT)
                seenDocKeyBrace = False
            elif sc.ch in "[{":
                seenDocKeyBrace = True
            elif not is_doxygen(sc.ch) and not (seenDocKeyBrace and sc.ch in ",."):
                s = sc.GetCurrent(100)
                if not (IsASpace(sc.ch) or sc.ch == NUL):
                    sc.ChangeState(SCE_C_COMMENTDOCKEYWORDERROR)
                elif s[1:] not in keywords3:
                    sc.ChangeState(SCE_C_COMMENTDOCKEYWORDERROR)
                sc.SetState(styleBeforeDCKeyword)
                seenDocKeyBrace = False
        elif state == SCE_C_STRING:
            if sc.atLineEnd:
                sc.ChangeState(SCE_C_STRINGEOL)
            elif isIncludePreprocessor:
                if sc.ch == ">":
                    sc.ForwardSetState(SCE_C_DEFAULT)
                    isIncludePreprocessor = False
            elif sc.ch == "\\":
                sc.Forward()  # Skip all characters after the backslash
            elif sc.ch == '"':
                if sc.chNext == "_":
                    sc.ChangeState(SCE_C_USERLITERAL)
                else:
                    sc.ForwardSetState(SCE_C_DEFAULT)
        elif state == SCE_C_STRINGRAW:
            if rawStringTerminator and sc.Match(rawStringTerminator):
                sc.Forward(len(rawStringTerminator))
                sc.SetState(SCE_C_DEFAULT)
                rawStringTerminator = ""
        elif state == SCE_C_CHARACTER:
            if sc.atLineEnd:
                sc.ChangeState(SCE_C_STRINGEOL)
            elif sc.ch == "\\":
                if sc.chNext in "\"'\\":
                    sc.Forward()
            elif sc.ch == "'":
                if sc.chNext == "_":
                    sc.ChangeState(SCE_C_USERLITERAL)
                else:
                    sc.ForwardSetState(SCE_C_DEFAULT)
        elif state == SCE_C_REGEX:
            if sc.atLineStart:
                sc.SetState(SCE_C_DEFAULT)
            elif not inRERange and sc.ch == "/":
                sc.Forward()
                while "a" <= sc.ch <= "z":
                    sc.Forward()  # gobble regex flags
                sc.SetState(SCE_C_DEFAULT)
            elif sc.ch == "\\" and sc.currentPos + 1 < lineEndNext:
                sc.Forward()  # Gobble up the escaped character
            elif sc.ch == "[":
                inRERange = True
            elif sc.ch == "]":
                inRERange = False
        elif state == SCE_C_STRINGEOL:
            if sc.atLineStart:
                sc.SetState(SCE_C_DEFAULT)
        elif state == SCE_C_VERBATIM:
            if sc.ch == '"':
                if sc.chNext == '"':
                    sc.Forward()
                else:
                    sc.ForwardSetState(SCE_C_DEFAULT)
        elif state == SCE_C_UUID:
            if sc.atLineEnd or sc.ch == ")":
                sc.SetState(SCE_C_DEFAULT)

        if sc.atLineEnd and not atLineEndBeforeSwitch:
            # State exit processing consumed characters up to end of line.
            lineCurrent += 1
            lineEndNext = styler.LineEnd(lineCurrent)

        # Determine if a new state should be entered.
        if sc.state == SCE_C_DEFAULT:
            if sc.Match("@", '"'):
                sc.SetState(SCE_C_VERBATIM)
                sc.Forward()
            elif IsADigit(sc.ch) or (sc.ch == "." and IsADigit(sc.chNext)):
                if lastWordWasUUID:
                    sc.SetState(SCE_C_UUID)
                    lastWordWasUUID = False
                else:
                    sc.SetState(SCE_C_NUMBER)
            elif not sc.atLineEnd and (is_word_start(sc.ch) or sc.ch in "@$") and sc.ch != NUL:
                if lastWordWasUUID:
                    sc.SetState(SCE_C_UUID)
                    lastWordWasUUID = False
                else:
                    sc.SetState(SCE_C_IDENTIFIER)
            elif sc.Match("/", "*"):
                if sc.Match("/**") or sc.Match("/*!"):  # Support of Qt/Doxygen doc. style
                    sc.SetState(SCE_C_COMMENTDOC)
                else:
                    sc.SetState(SCE_C_COMMENT)
                sc.Forward()  # Eat the * so it isn't used for the end of the comment
            elif sc.Match("/", "/"):
                # In JS "//" always starts a comment, and is never the empty regex
                if (sc.Match("///") and not sc.Match("////")) or sc.Match("//!"):
                    sc.SetState(SCE_C_COMMENTLINEDOC)
                else:
                    sc.SetState(SCE_C_COMMENTLINE)
            elif sc.ch == "/" and (((chPrevNonWhite in _OK_BEFORE_RE
                                     or followsReturnKeyword(sc, styler)
                                     or (startPos == 0 and chPrevNonWhite == " "))
                                    and (chPrevNonWhite not in _COULD_BE_POST_OP
                                         or not FollowsPostfixOperator(sc, styler)))
                                   or startsJavaScriptLambdaBody(sc, styler)):
                sc.SetState(SCE_C_REGEX)  # JavaScript's RegEx
                inRERange = False
            elif sc.ch == '"':
                if sc.chPrev == "R" and styler.StyleAt(sc.currentPos - 1) == SCE_C_STRINGRAW:
                    sc.SetState(SCE_C_STRINGRAW)
                    rawStringTerminator = ")"
                    pos = sc.currentPos + 1
                    while True:
                        ch = styler.SafeGetCharAt(pos, "(")
                        if ch == "(":
                            break
                        rawStringTerminator += ch
                        pos += 1
                    rawStringTerminator += '"'
                else:
                    sc.SetState(SCE_C_STRING)
                isIncludePreprocessor = False  # ensure that '>' won't end the string
            elif isIncludePreprocessor and sc.ch == "<":
                sc.SetState(SCE_C_STRING)
            elif sc.ch == "'":
                sc.SetState(SCE_C_CHARACTER)
            elif sc.ch == "#" and visibleChars == 0:
                # Preprocessor commands are alone on their line
                sc.SetState(SCE_C_PREPROCESSOR)
                # Skip whitespace between # and preprocessor word
                sc.Forward()
                while sc.ch in " \t" and sc.ch != NUL and sc.More():
                    sc.Forward()
                if sc.atLineEnd:
                    sc.SetState(SCE_C_DEFAULT)
                elif sc.Match("include"):
                    isIncludePreprocessor = True
            elif isoperator(sc.ch):
                sc.SetState(SCE_C_OPERATOR)

        if not IsASpace(sc.ch) and not IsSpaceEquiv(sc.state):
            chPrevNonWhite = sc.ch
            visibleChars += 1
        continuationLine = False
        sc.Forward()
    sc.Complete()


def _line_col(line_starts, index):
    import bisect
    line = bisect.bisect_right(line_starts, index) - 1
    return line, index - line_starts[line]


class CPPLexerModule:
    """What SilverCity's find_lexer_module_by_id(SCLEX_CPP) gives: a
    tokenize_by_style(buffer, keyword_lists, properties[, call_back])."""

    def tokenize_by_style(self, buffer, keyword_lists, properties, call_back=None):
        text = buffer.decode("utf-8", errors="replace") if isinstance(buffer, bytes) else buffer
        styler = Accessor(text)
        colourise(styler, keyword_lists)
        tokens = []
        styles = styler.styles
        start = 0
        for i in range(1, len(text) + 1):
            if i == len(text) or styles[i] != styles[start]:
                start_line, start_column = _line_col(styler.line_starts, start)
                end_line, end_column = _line_col(styler.line_starts, i - 1)
                token = {
                    "style": styles[start],
                    "text": text[start:i],
                    "start_index": start,
                    "end_index": i - 1,
                    "start_line": start_line,
                    "start_column": start_column,
                    "end_line": end_line,
                    "end_column": end_column,
                }
                if call_back is not None:
                    call_back(**token)
                else:
                    tokens.append(token)
                start = i
        return tokens if call_back is None else None

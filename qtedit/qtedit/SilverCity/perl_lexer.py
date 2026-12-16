"""Scintilla's LexPerl.cxx (Komodo's version, src/scintilla/lexers) in
Python, for SilverCity's Perl lexer: what find_lexer_module_by_id(SCLEX_PERL)
returns. codeintel's Perl support lexes with it.

LexerPerl::Lex and the helpers it needs (disambiguateBareword,
styleBeforeBracePair, styleCheckIdentifier, podLineScan,
styleCheckSubPrototype, InputSymbolScan, InterpolateSegment) are followed
statement for statement, always lexing the whole buffer from
SCE_PL_DEFAULT the way SilverCity calls it, so the restart backtracking at
the top of Lex is left out. Folding is left out too: SilverCity only
colourises, and Lex reads none of the options (the PropertySet is never
filled anyway). One keyword list, the "Keywords" set, is used.

The accessor mimics SilverCity's BufferAccessor rather than a Scintilla
document: lines end at CR, LF or CRLF, line states start at 0, and
GetLineState(-1) (read past the start of the line array in C) is taken
as 0. Styles read back with StyleAt are always flushed first in Lex, so
writing them straight away changes nothing.

The lexer works on characters, not UTF-8 bytes; every non-ASCII
character behaves as a byte >= 0x80 did (a word character).
"""
import bisect
import re

from .ScintillaConstants import (
    SCE_PL_ARRAY, SCE_PL_BACKTICKS, SCE_PL_CHARACTER, SCE_PL_COMMENTLINE, SCE_PL_DATASECTION,
    SCE_PL_DEFAULT, SCE_PL_ERROR, SCE_PL_FORMAT, SCE_PL_FORMAT_IDENT, SCE_PL_HASH,
    SCE_PL_HERE_DELIM, SCE_PL_HERE_Q, SCE_PL_HERE_QQ, SCE_PL_HERE_QX, SCE_PL_IDENTIFIER,
    SCE_PL_NUMBER, SCE_PL_OPERATOR, SCE_PL_POD, SCE_PL_POD_VERB, SCE_PL_REGEX, SCE_PL_REGSUBST,
    SCE_PL_SCALAR, SCE_PL_STRING, SCE_PL_STRING_Q, SCE_PL_STRING_QQ, SCE_PL_STRING_QR,
    SCE_PL_STRING_QW, SCE_PL_STRING_QX, SCE_PL_STRING_VAR, SCE_PL_SUB_PROTOTYPE,
    SCE_PL_SYMBOLTABLE, SCE_PL_WORD, SCE_PL_XLAT,
)

NUL = "\0"
HERE_DELIM_MAX = 256

PERLNUM_BINARY = 1  # order is significant: 1-4 cannot have a dot
PERLNUM_HEX = 2
PERLNUM_OCTAL = 3
PERLNUM_FLOAT_EXP = 4  # exponent part only
PERLNUM_DECIMAL = 5  # 1-5 are numbers; 6-7 are strings
PERLNUM_VECTOR = 6
PERLNUM_V_VECTOR = 7
PERLNUM_BAD = 8

BACK_NONE = 0  # lookback state for bareword disambiguation:
BACK_OPERATOR = 1  # whitespace/comments are insignificant
BACK_KEYWORD = 2  # operators/keywords are needed for disambiguation

INTERPOLATE_SHIFT = SCE_PL_STRING_VAR - SCE_PL_STRING

_ALPHA = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz")
_DIGITS = frozenset("0123456789")
_ALNUM = _ALPHA | _DIGITS
_HEX = _DIGITS | frozenset("abcdefABCDEF")


def _charset(base, extra="", high=False):
    """CharacterSet: a set of ASCII characters plus, if high, every
    character >= 0x80."""
    members = frozenset(base) | frozenset(extra)
    if high:
        return lambda ch: ch in members or ch >= "\x80"
    return members.__contains__


# LexerPerl's members
is_word_start = _charset(_ALPHA, "_", True)
is_word = _charset(_ALNUM, "_", True)
is_special_var = _charset((), "\"$;<>&`'+,./\\%:=~!?@[]")
is_control_var = _charset((), "ACDEFHILMNOPRSTVWX")
# Lex's locals
is_single_char_op = _charset((), "rwxoRWXOezsfdlpSbctugkTBMAC")
is_perl_operator = _charset((), "^&\\()-+=|{}[]:;>,?!.~")
is_q_delim = _charset((), "qrwx")
is_modifier = _charset(_ALPHA)
is_prefer_re = _charset((), "*/<%")
is_var = _charset(_ALNUM, "#$_'", True)
is_array = _charset(_ALPHA, "#$_+-", True)
is_hash = _charset(_ALPHA, "#$_!^+-", True)
is_pod = is_modifier
is_non_here_doc = _charset(_DIGITS, "=$@")
is_here_doc_delim = _charset(_ALNUM, "_")
is_sub_prototype = _charset((), "\\[$@%&*+];")
is_format_start = _charset(_ALPHA, "_=")
is_format = is_here_doc_delim

RE_WORDS = frozenset("elsif if split while".split())


def IsADigit(ch):
    return "0" <= ch <= "9"


def IsASpace(ch):
    return ch == " " or "\t" <= ch <= "\r"


def IsASpaceOrTab(ch):
    return ch == " " or ch == "\t"


def opposite(ch):
    return {"(": ")", "[": "]", "{": "}", "<": ">"}.get(ch, ch)


_LINE_END = re.compile(r"\r\n|\r|\n")


class Accessor:
    """LexAccessor over SilverCity's BufferAccessor, on a str."""

    def __init__(self, text):
        self.text = text
        self.length = len(text)
        self.styles = [SCE_PL_DEFAULT] * len(text)
        self.start_seg = 0
        self.line_starts = [0] + [m.end() for m in _LINE_END.finditer(text)]
        self.line_states = [0] * len(self.line_starts)

    def __getitem__(self, pos):
        return self.text[pos] if 0 <= pos < self.length else " "

    def SafeGetCharAt(self, pos, default=" "):
        return self.text[pos] if 0 <= pos < self.length else default

    def Match(self, pos, s):
        return all(self.SafeGetCharAt(pos + i) == c for i, c in enumerate(s))

    def StyleAt(self, pos):
        return self.styles[pos] if 0 <= pos < self.length else 0

    def GetStartSegment(self):
        return self.start_seg

    def StartSegment(self, pos):
        self.start_seg = pos

    def ColourTo(self, pos, style):
        if pos >= self.start_seg:
            end = min(pos + 1, self.length)
            if end > self.start_seg:
                self.styles[self.start_seg:end] = [style] * (end - self.start_seg)
            self.start_seg = pos + 1

    def GetLine(self, pos):
        return max(0, bisect.bisect_right(self.line_starts, pos) - 1)

    def LineStart(self, line):
        if line < 0:
            return 0
        return self.line_starts[line] if line < len(self.line_starts) else self.length

    def GetLineState(self, line):
        return self.line_states[line] if 0 <= line < len(self.line_states) else 0

    def SetLineState(self, line, state):
        if 0 <= line < len(self.line_states):
            self.line_states[line] = state


class StyleContext:
    """lexlib/StyleContext.h for an 8-bit document (width 1)."""

    def __init__(self, start, length, init_style, styler):
        self.styler = styler
        self.text = styler.text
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
        pos = self.currentPos + self.width
        self.chNext = self.text[pos] if pos < self.lengthDocument else NUL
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

    def ForwardBytes(self, nb):
        forward_pos = self.currentPos + nb
        while forward_pos > self.currentPos:
            self.Forward()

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

    def LengthCurrent(self):
        return self.currentPos - self.styler.GetStartSegment()

    def GetRelative(self, n):
        return self.styler.SafeGetCharAt(self.currentPos + n, NUL)

    def GetRelativeCharacter(self, n):
        if n == 0:
            return self.ch
        return self.styler.SafeGetCharAt(self.currentPos + n, NUL)

    def Match(self, ch0, ch1=None):
        if ch1 is not None:
            return self.ch == ch0 and self.chNext == ch1
        if self.ch != ch0[0]:
            return False
        if len(ch0) == 1:
            return True
        if self.chNext != ch0[1]:
            return False
        for n in range(2, len(ch0)):
            if self.styler.SafeGetCharAt(self.currentPos + n, NUL) != ch0[n]:
                return False
        return True

    def GetCurrent(self, size):
        start = self.styler.GetStartSegment()
        return self.text[start:self.currentPos][:size - 1]


def isPerlKeyword(start, end, keywords, styler):
    length = min(end - start, 30)
    return styler.text[start:start + length] in keywords


def disambiguateBareword(styler, bk, fw, backFlag, backPos, endPos):
    result = 0
    moreback = False  # true if passed newline/comments
    brace = False  # true if opening brace found
    if backFlag == BACK_NONE:
        return result
    if backPos <= styler.LineStart(styler.GetLine(bk)):
        moreback = True
    bk = backPos - 1
    ch = styler.SafeGetCharAt(bk)
    if ch == "{" and not moreback:
        brace = True  # {bareword: possible variable spec
    elif ((ch == "&" and styler.SafeGetCharAt(bk - 1) != "&")
          or styler.Match(bk - 1, "->") or styler.Match(bk - 2, "sub")):
        result |= 1
    if ch in "{([," and fw < endPos:
        while True:
            ch = styler.SafeGetCharAt(fw)
            if not (IsASpaceOrTab(ch) and fw < endPos):
                break
            fw += 1
        if (ch == "}" and brace) or styler.Match(fw, "=>"):
            result |= 2
    return result


def skipWhitespaceComment(styler, p):
    while p > 0 and styler.StyleAt(p) in (SCE_PL_DEFAULT, SCE_PL_COMMENTLINE):
        p -= 1
    return p


def styleBeforeBracePair(styler, bk):
    braceCount = 1
    if bk == 0:
        return SCE_PL_DEFAULT
    bk -= 1
    while bk > 0:
        if styler.StyleAt(bk) == SCE_PL_OPERATOR:
            bkch = styler.SafeGetCharAt(bk)
            if bkch == ";":  # early out
                break
            elif bkch == "}":
                braceCount += 1
            elif bkch == "{":
                braceCount -= 1
                if braceCount == 0:
                    break
        bk -= 1
    if bk > 0 and braceCount == 0:
        bk = skipWhitespaceComment(styler, bk - 1)
        return styler.StyleAt(bk)
    return SCE_PL_DEFAULT


def styleCheckIdentifier(styler, bk):
    if styler.SafeGetCharAt(bk) == ">":  # inputsymbol, like <foo>
        return 1
    while bk > 0 and styler.StyleAt(bk) == SCE_PL_IDENTIFIER:
        bk -= 1
    while bk > 0:
        bkstyle = styler.StyleAt(bk)
        if bkstyle == SCE_PL_DEFAULT or bkstyle == SCE_PL_COMMENTLINE:
            pass  # skip whitespace, comments
        elif bkstyle == SCE_PL_OPERATOR:
            if styler.Match(bk - 1, "->") or styler.Match(bk - 1, "::"):
                return 2
        else:
            return 3  # bare identifier
        bk -= 1
    return 0


def podLineScan(styler, pos, endPos):
    """Classify the line for POD style; returns (state, pos)."""
    state = -1
    text = styler.text
    while pos < endPos:
        ch = text[pos] if pos < styler.length else " "
        if ch == "\n" or ch == "\r":
            if ch == "\r" and styler.SafeGetCharAt(pos + 1) == "\n":
                pos += 1
            break
        if IsASpaceOrTab(ch):  # whitespace, take note
            if state == -1:
                state = SCE_PL_DEFAULT
        elif state == SCE_PL_DEFAULT:  # verbatim POD line
            state = SCE_PL_POD_VERB
        elif state != SCE_PL_POD_VERB:  # regular POD line
            state = SCE_PL_POD
        pos += 1
    if state == -1:
        state = SCE_PL_DEFAULT
    return state, pos


def styleCheckSubPrototype(styler, bk):
    bk = skipWhitespaceComment(styler, bk)
    if bk == 0 or styler.StyleAt(bk) != SCE_PL_IDENTIFIER:
        return False
    while bk > 0 and styler.StyleAt(bk) == SCE_PL_IDENTIFIER:
        bk -= 1
    bk = skipWhitespaceComment(styler, bk)
    if bk < 2 or styler.StyleAt(bk) != SCE_PL_WORD or not styler.Match(bk - 2, "sub"):
        return False
    return True


def actualNumStyle(numberStyle):
    if numberStyle == PERLNUM_VECTOR or numberStyle == PERLNUM_V_VECTOR:
        return SCE_PL_STRING
    elif numberStyle == PERLNUM_BAD:
        return SCE_PL_ERROR
    return SCE_PL_NUMBER


def InputSymbolScan(sc):
    """Forward scan for a matching > on the same line; file handles."""
    sLen = 0
    while True:
        sLen += 1
        c = sc.GetRelativeCharacter(sLen)
        if c == NUL:
            return 0
        if c == "\r" or c == "\n":
            return 0
        elif c == ">":
            if sc.Match("<=>"):  # '<=>' case
                return 0
            return sLen


def InterpolateSegment(sc, maxSeg, isPattern=False):
    """Interpolate a segment (with no active backslashes or delimiters
    within): switch in or out of an interpolation style or continue the
    current style, commit variables if found, trim the segment, repeat."""
    while maxSeg > 0:
        isVar = False
        sLen = 0
        if maxSeg > 1 and (sc.ch == "$" or sc.ch == "@"):
            # $#[$]*word [$@][$]*word (where word or {word} is always present)
            braces = False
            sLen = 1
            if sc.ch == "$" and sc.chNext == "#":  # starts with $#
                sLen += 1
            while maxSeg > sLen and sc.GetRelativeCharacter(sLen) == "$":
                sLen += 1
            if maxSeg > sLen and sc.GetRelativeCharacter(sLen) == "{":  # { start for {word}
                sLen += 1
                braces = True
            if maxSeg > sLen:
                c = sc.GetRelativeCharacter(sLen)
                if is_word_start(c):  # word (various)
                    sLen += 1
                    isVar = True
                    while maxSeg > sLen:
                        if not is_word(sc.GetRelativeCharacter(sLen)):
                            break
                        sLen += 1
                elif braces and IsADigit(c) and sLen == 2:  # digit for ${digit}
                    sLen += 1
                    isVar = True
            if braces:
                if maxSeg > sLen and sc.GetRelativeCharacter(sLen) == "}":  # } end for {word}
                    sLen += 1
                else:
                    isVar = False
        if not isVar and maxSeg > 1:  # $- or @-specific variable patterns
            c = sc.chNext
            if sc.ch == "$":
                sLen = 1
                if IsADigit(c):  # $[0-9] and slurp trailing digits
                    sLen += 1
                    isVar = True
                    while maxSeg > sLen and IsADigit(sc.GetRelativeCharacter(sLen)):
                        sLen += 1
                elif is_special_var(c):  # $ special variables
                    sLen += 1
                    isVar = True
                elif not isPattern and c in "()|" and c != NUL:  # $ additional
                    sLen += 1
                    isVar = True
                elif c == "^":  # $^A control-char style
                    sLen += 1
                    if maxSeg > sLen and is_control_var(sc.GetRelativeCharacter(sLen)):
                        sLen += 1
                        isVar = True
            elif sc.ch == "@":
                sLen = 1
                if not isPattern and (c == "+" or c == "-"):  # @ specials non-pattern
                    sLen += 1
                    isVar = True
        if isVar:  # commit as interpolated variable or normal character
            if sc.state < SCE_PL_STRING_VAR:
                sc.SetState(sc.state + INTERPOLATE_SHIFT)
            sc.Forward(sLen)
            maxSeg -= sLen
        else:
            if sc.state >= SCE_PL_STRING_VAR:
                sc.SetState(sc.state - INTERPOLATE_SHIFT)
            sc.Forward()
            maxSeg -= 1
    if sc.state >= SCE_PL_STRING_VAR:
        sc.SetState(sc.state - INTERPOLATE_SHIFT)


class _HereDoc:
    """Manages the HERE doc sequence."""

    def __init__(self):
        self.State = 0  # 0: '<<' encountered, 1: collect the delimiter, 2: here doc text
        self.Quote = NUL  # the char after '<<'
        self.Quoted = False  # true if Quote in ('\'','"','`')
        self.Delimiter = ""


class _Quote:
    """Manages quote pairs."""

    def __init__(self):
        self.New(1)

    def New(self, r=1):
        self.Rep = r
        self.Count = 0
        self.Up = NUL
        self.Down = NUL

    def Open(self, u):
        self.Count += 1
        self.Up = u
        self.Down = opposite(u)


_QUOTE_STATES = (SCE_PL_STRING_Q, SCE_PL_STRING_QQ, SCE_PL_STRING_QX, SCE_PL_STRING_QW,
                 SCE_PL_STRING, SCE_PL_CHARACTER, SCE_PL_BACKTICKS)
_VAR_STATES = (SCE_PL_SCALAR, SCE_PL_ARRAY, SCE_PL_HASH, SCE_PL_SYMBOLTABLE)
_HERE_STATES = (SCE_PL_HERE_Q, SCE_PL_HERE_QQ, SCE_PL_HERE_QX)


def colourise(styler, keyword_lists):
    """LexerPerl::Lex over the whole buffer, from SCE_PL_DEFAULT."""
    keywords = keyword_lists[0] if keyword_lists and keyword_lists[0] else ()

    HereDoc = _HereDoc()
    Quote = _Quote()

    # additional state for number lexing
    numState = PERLNUM_DECIMAL
    dotCount = 0

    startPos = 0
    endPos = styler.length

    backFlag = BACK_NONE
    backPos = startPos

    sc = StyleContext(startPos, endPos - startPos, SCE_PL_DEFAULT, styler)

    while sc.More():
        # Determine if the current state should terminate.
        state = sc.state
        if state == SCE_PL_DEFAULT:
            pass
        elif state == SCE_PL_OPERATOR:
            sc.SetState(SCE_PL_DEFAULT)
            backFlag = BACK_OPERATOR
            backPos = sc.currentPos
        elif state == SCE_PL_IDENTIFIER:  # identifier, bareword, inputsymbol
            if ((not is_word(sc.ch) and sc.ch != "'")
                    or sc.Match(".", ".") or sc.chPrev == ">"):  # end of inputsymbol
                sc.SetState(SCE_PL_DEFAULT)
        elif state == SCE_PL_WORD:  # keyword, plus special cases
            if not is_word(sc.ch):
                s = sc.GetCurrent(100)
                if s == "__DATA__" or s == "__END__":
                    sc.ChangeState(SCE_PL_DATASECTION)
                else:
                    if s == "format":
                        sc.SetState(SCE_PL_FORMAT_IDENT)
                        HereDoc.State = 0
                    else:
                        sc.SetState(SCE_PL_DEFAULT)
                    backFlag = BACK_KEYWORD
                    backPos = sc.currentPos
        elif state in _VAR_STATES:
            if sc.Match(":", ":"):  # skip ::
                sc.Forward()
            elif not is_var(sc.ch):
                if sc.LengthCurrent() == 1:
                    # Special variable: $(, $_ etc.
                    sc.Forward()
                sc.SetState(SCE_PL_DEFAULT)
        elif state == SCE_PL_NUMBER:
            # if no early stay, the number style is terminated at the end
            stay = False
            ch = sc.ch
            if ch == ".":
                if sc.chNext == ".":
                    pass  # double dot is always an operator (go through)
                elif numState <= PERLNUM_FLOAT_EXP:
                    # non-decimal number or float exponent, consume next dot
                    sc.SetState(SCE_PL_OPERATOR)
                    stay = True
                else:  # decimal or vectors allows dots
                    dotCount += 1
                    if numState == PERLNUM_DECIMAL:
                        if dotCount <= 1:  # number with one dot in it
                            stay = True
                        elif IsADigit(sc.chNext):  # really a vector
                            numState = PERLNUM_VECTOR
                            stay = True
                        # number then dot (go through)
                    elif IsADigit(sc.chNext):  # vectors
                        stay = True
                    # vector then dot (go through)
            elif ch == "_":
                stay = True  # permissive underscoring for number and vector literals
            elif numState == PERLNUM_DECIMAL:
                if ch == "E" or ch == "e":  # exponent, sign
                    numState = PERLNUM_FLOAT_EXP
                    if sc.chNext == "+" or sc.chNext == "-":
                        sc.Forward()
                    stay = True
                elif IsADigit(ch):
                    stay = True
                # number then word (go through)
            elif numState == PERLNUM_HEX:
                if ch in _HEX:
                    stay = True
            elif numState == PERLNUM_VECTOR or numState == PERLNUM_V_VECTOR:
                if IsADigit(ch):  # vector
                    stay = True
                elif is_word(ch) and dotCount == 0:  # change to word
                    sc.ChangeState(SCE_PL_IDENTIFIER)
                    stay = True
                # vector then word (go through)
            elif IsADigit(ch):
                stay = True
                if numState == PERLNUM_FLOAT_EXP:
                    pass
                elif numState == PERLNUM_OCTAL and ch <= "7":
                    pass
                elif numState == PERLNUM_BINARY and ch <= "1":
                    pass
                else:
                    numState = PERLNUM_BAD  # mark invalid octal, binary numbers
            if not stay:
                # complete current number or vector
                sc.ChangeState(actualNumStyle(numState))
                sc.SetState(SCE_PL_DEFAULT)
        elif state == SCE_PL_COMMENTLINE:
            if sc.atLineEnd:
                sc.SetState(SCE_PL_DEFAULT)
        elif state == SCE_PL_HERE_DELIM:
            if HereDoc.State == 0:  # '<<' encountered
                delim_ch = sc.chNext
                ws_skip = 0
                HereDoc.State = 1  # pre-init HERE doc class
                HereDoc.Quote = sc.chNext
                HereDoc.Quoted = False
                HereDoc.Delimiter = ""
                if IsASpaceOrTab(delim_ch):
                    # skip whitespace; legal only for quoted delimiters
                    i = sc.currentPos + 1
                    while i < endPos and IsASpaceOrTab(delim_ch):
                        i += 1
                        delim_ch = styler.SafeGetCharAt(i)
                    ws_skip = i - sc.currentPos - 1
                if delim_ch in "'\"`":
                    # a quoted here-doc delimiter; skip any whitespace
                    sc.Forward(ws_skip + 1)
                    HereDoc.Quote = delim_ch
                    HereDoc.Quoted = True
                elif (ws_skip == 0 and is_non_here_doc(sc.chNext)) or ws_skip > 0:
                    # left shift << or <<= operator cases
                    sc.ChangeState(SCE_PL_OPERATOR)
                    sc.ForwardSetState(SCE_PL_DEFAULT)
                    backFlag = BACK_OPERATOR
                    backPos = sc.currentPos
                    HereDoc.State = 0
                else:
                    # specially handle initial '\' for identifier
                    if ws_skip == 0 and HereDoc.Quote == "\\":
                        sc.Forward()
                    # an unquoted here-doc delimiter, no special handling
            elif HereDoc.State == 1:  # collect the delimiter
                backFlag = BACK_NONE
                if HereDoc.Quoted:  # a quoted here-doc delimiter
                    if sc.ch == HereDoc.Quote:  # closing quote => end of delimiter
                        sc.ForwardSetState(SCE_PL_DEFAULT)
                    elif not sc.atLineEnd:
                        if sc.Match("\\", HereDoc.Quote):  # escaped quote
                            sc.Forward()
                        if sc.ch != "\r":  # skip CR if CRLF
                            HereDoc.Delimiter += styler.SafeGetCharAt(sc.currentPos)
                else:  # an unquoted here-doc delimiter, no extended charsets
                    if is_here_doc_delim(sc.ch):
                        HereDoc.Delimiter += sc.ch
                    else:
                        sc.SetState(SCE_PL_DEFAULT)
                if len(HereDoc.Delimiter) >= HERE_DELIM_MAX - 1:
                    sc.SetState(SCE_PL_ERROR)
                    HereDoc.State = 0
        elif state in _HERE_STATES:
            # also implies HereDoc.State == 2
            sc.Complete()
            delimiter = HereDoc.Delimiter
            # The delimiter is a C string: it ends at a NUL.
            delimiter = delimiter.split(NUL, 1)[0]
            ended = False
            if len(HereDoc.Delimiter) == 0 or (delimiter and sc.Match(delimiter)):
                c = sc.GetRelative(len(HereDoc.Delimiter))
                if c == "\r" or c == "\n":  # peek first, do not consume match
                    sc.ForwardBytes(len(HereDoc.Delimiter))
                    sc.SetState(SCE_PL_DEFAULT)
                    backFlag = BACK_NONE
                    HereDoc.State = 0
                    if not sc.atLineEnd:
                        sc.Forward()
                    ended = True
            if ended:
                pass
            elif sc.state == SCE_PL_HERE_Q:  # \EOF and 'EOF' non-interpolated
                while not sc.atLineEnd:
                    sc.Forward()
            else:
                while not sc.atLineEnd:  # "EOF" and `EOF` interpolated
                    sLen = 0
                    endType = 0
                    while True:
                        c = sc.GetRelativeCharacter(sLen)
                        if c == NUL:
                            break
                        # scan to break string into segments
                        if c == "\\":
                            endType = 1
                            break
                        elif c == "\r" or c == "\n":
                            endType = 2
                            break
                        sLen += 1
                    if sLen > 0:  # process non-empty segments
                        InterpolateSegment(sc, sLen)
                    if endType == 1:
                        sc.Forward()
                        # \ at end-of-line does not appear to have any effect, skip
                        if sc.ch != "\r" and sc.ch != "\n":
                            sc.Forward()
                    elif endType == 2:
                        if not sc.atLineEnd:
                            sc.Forward()
                    elif sLen == 0:
                        # A NUL character: the C++ loop would spin forever.
                        sc.Forward()
        elif state == SCE_PL_POD or state == SCE_PL_POD_VERB:
            fw = sc.currentPos
            ln = styler.GetLine(fw)
            if sc.atLineStart and sc.Match("=cut"):  # end of POD
                sc.SetState(SCE_PL_POD)
                sc.Forward(4)
                sc.SetState(SCE_PL_DEFAULT)
                styler.SetLineState(ln, SCE_PL_POD)
            else:
                pod, fw = podLineScan(styler, fw, endPos)  # classify POD line
                styler.SetLineState(ln, pod)
                if pod == SCE_PL_DEFAULT:
                    if sc.state == SCE_PL_POD_VERB:
                        fw2 = fw
                        while fw2 < endPos - 1 and pod == SCE_PL_DEFAULT:
                            fw = fw2  # penultimate line (last blank line)
                            fw2 += 1
                            pod, fw2 = podLineScan(styler, fw2, endPos)
                            styler.SetLineState(styler.GetLine(fw2), pod)
                        if pod == SCE_PL_POD:  # truncate verbatim POD early
                            sc.SetState(SCE_PL_POD)
                        else:
                            fw = fw2
                else:
                    if pod == SCE_PL_POD_VERB and styler.GetLineState(ln - 1) == SCE_PL_POD:
                        # still part of current paragraph
                        pod = SCE_PL_POD
                        styler.SetLineState(ln, pod)
                    elif pod == SCE_PL_POD and styler.GetLineState(ln - 1) == SCE_PL_POD_VERB:
                        pod = SCE_PL_POD_VERB
                        styler.SetLineState(ln, pod)
                    sc.SetState(pod)
                sc.ForwardBytes(fw - sc.currentPos)  # commit style
        elif state == SCE_PL_REGEX or state == SCE_PL_STRING_QR:
            if Quote.Rep <= 0:
                if not is_modifier(sc.ch):
                    sc.SetState(SCE_PL_DEFAULT)
            elif Quote.Up == NUL and not IsASpace(sc.ch):
                Quote.Open(sc.ch)
            else:
                sLen = 0
                endType = 0
                while True:
                    c = sc.GetRelativeCharacter(sLen)
                    if c == NUL:
                        break
                    # scan to break string into segments
                    if IsASpace(c):
                        break
                    elif c == "\\" and Quote.Up != "\\":
                        endType = 1
                        break
                    elif c == Quote.Down:
                        Quote.Count -= 1
                        if Quote.Count == 0:
                            Quote.Rep -= 1
                            break
                    elif c == Quote.Up:
                        Quote.Count += 1
                    sLen += 1
                if sLen > 0:  # process non-empty segments
                    if Quote.Up != "'":
                        InterpolateSegment(sc, sLen, True)
                    else:  # non-interpolated path
                        sc.Forward(sLen)
                if endType == 1:
                    sc.Forward()
        elif state == SCE_PL_REGSUBST or state == SCE_PL_XLAT:
            if Quote.Rep <= 0:
                if not is_modifier(sc.ch):
                    sc.SetState(SCE_PL_DEFAULT)
            elif Quote.Up == NUL and not IsASpace(sc.ch):
                Quote.Open(sc.ch)
            else:
                sLen = 0
                endType = 0
                isPattern = Quote.Rep == 2
                while True:
                    c = sc.GetRelativeCharacter(sLen)
                    if c == NUL:
                        break
                    # scan to break string into segments
                    if c == "\\" and Quote.Up != "\\":
                        endType = 2
                        break
                    elif Quote.Count == 0 and Quote.Rep == 1:
                        # We matched something like s(...) or tr{...}: almost
                        # any character can be the next delimiter. Whitespace
                        # is accepted in between; '#' after whitespace is a
                        # comment, without whitespace it's a delimiter.
                        if IsASpace(c):
                            pass  # Keep going
                        elif c == "#" and IsASpaceOrTab(sc.GetRelativeCharacter(sLen - 1)):
                            endType = 3
                        else:
                            Quote.Open(c)
                        break
                    elif c == Quote.Down:
                        Quote.Count -= 1
                        if Quote.Count == 0:
                            Quote.Rep -= 1
                            endType = 1
                        if Quote.Up == Quote.Down:
                            Quote.Count += 1
                        if endType == 1:
                            break
                    elif c == Quote.Up:
                        Quote.Count += 1
                    elif IsASpace(c):
                        break
                    sLen += 1
                if sLen > 0:  # process non-empty segments
                    if sc.state == SCE_PL_REGSUBST and Quote.Up != "'":
                        InterpolateSegment(sc, sLen, isPattern)
                    else:  # non-interpolated path
                        sc.Forward(sLen)
                if endType == 2:
                    sc.Forward()
                elif endType == 3:
                    sc.SetState(SCE_PL_DEFAULT)
        elif state in _QUOTE_STATES:
            if Quote.Down == NUL and not IsASpace(sc.ch):
                Quote.Open(sc.ch)
            else:
                sLen = 0
                endType = 0
                while True:
                    c = sc.GetRelativeCharacter(sLen)
                    if c == NUL:
                        break
                    # scan to break string into segments
                    if IsASpace(c):
                        break
                    elif c == "\\" and Quote.Up != "\\":
                        endType = 2
                        break
                    elif c == Quote.Down:
                        Quote.Count -= 1
                        if Quote.Count == 0:
                            endType = 3
                            break
                    elif c == Quote.Up:
                        Quote.Count += 1
                    sLen += 1
                if sLen > 0:  # process non-empty segments
                    st = sc.state
                    if st in (SCE_PL_STRING, SCE_PL_STRING_QQ, SCE_PL_BACKTICKS):
                        InterpolateSegment(sc, sLen)
                    elif st == SCE_PL_STRING_QX and Quote.Up != "'":
                        InterpolateSegment(sc, sLen)
                    else:  # non-interpolated path
                        sc.Forward(sLen)
                if endType == 2:
                    sc.Forward()
                elif endType == 3:
                    sc.ForwardSetState(SCE_PL_DEFAULT)
        elif state == SCE_PL_SUB_PROTOTYPE:
            i = 0
            # forward scan; must all be valid proto characters
            while is_sub_prototype(sc.GetRelative(i)):
                i += 1
            if sc.GetRelative(i) == ")":  # valid sub prototype
                sc.ForwardBytes(i)
                sc.ForwardSetState(SCE_PL_DEFAULT)
            else:
                # abandon prototype, restart from '('
                sc.ChangeState(SCE_PL_OPERATOR)
                sc.SetState(SCE_PL_DEFAULT)
        elif state == SCE_PL_FORMAT:
            sc.Complete()
            if sc.Match("."):
                sc.Forward()
                if sc.atLineEnd or (sc.ch == "\r" and sc.chNext == "\n"):
                    sc.SetState(SCE_PL_DEFAULT)
            while not sc.atLineEnd:
                sc.Forward()

        # Needed for specific continuation styles (one follows the other)
        if sc.state == SCE_PL_FORMAT_IDENT:
            # continued from SCE_PL_WORD
            # occupies HereDoc state 3 to avoid clashing with HERE docs
            if IsASpaceOrTab(sc.ch):  # skip whitespace
                sc.ChangeState(SCE_PL_DEFAULT)
                while IsASpaceOrTab(sc.ch) and not sc.atLineEnd:
                    sc.Forward()
                sc.SetState(SCE_PL_FORMAT_IDENT)
            if is_format_start(sc.ch):  # identifier or '='
                if sc.ch != "=":
                    sc.Forward()
                    while is_format(sc.ch):
                        sc.Forward()
                while IsASpaceOrTab(sc.ch) and not sc.atLineEnd:
                    sc.Forward()
                if sc.ch == "=":
                    sc.ForwardSetState(SCE_PL_DEFAULT)
                    HereDoc.State = 3
                else:
                    # invalid identifier; inexact fallback, but hey
                    sc.ChangeState(SCE_PL_IDENTIFIER)
                    sc.SetState(SCE_PL_DEFAULT)
            else:
                sc.ChangeState(SCE_PL_DEFAULT)  # invalid identifier
            backFlag = BACK_NONE

        # Must check end of HereDoc states here before default state is handled
        if HereDoc.State == 1 and sc.atLineEnd:
            # Begin of here-doc (the line after the here-doc delimiter)
            st_new = SCE_PL_HERE_QQ
            HereDoc.State = 2
            if HereDoc.Quoted:
                if sc.state == SCE_PL_HERE_DELIM:
                    # Missing quote at end of string! We are stricter than perl.
                    sc.ChangeState(SCE_PL_ERROR)
                if HereDoc.Quote == "'":
                    st_new = SCE_PL_HERE_Q
                elif HereDoc.Quote == '"':
                    st_new = SCE_PL_HERE_QQ
                elif HereDoc.Quote == "`":
                    st_new = SCE_PL_HERE_QX
            else:
                if HereDoc.Quote == "\\":
                    st_new = SCE_PL_HERE_Q
            sc.SetState(st_new)
        if HereDoc.State == 3 and sc.atLineEnd:
            # Start of format body.
            HereDoc.State = 0
            sc.SetState(SCE_PL_FORMAT)

        # Determine if a new state should be entered.
        if sc.state == SCE_PL_DEFAULT:
            ch = sc.ch
            if IsADigit(ch) or (IsADigit(sc.chNext) and (ch == "." or ch == "v")):
                sc.SetState(SCE_PL_NUMBER)
                backFlag = BACK_NONE
                numState = PERLNUM_DECIMAL
                dotCount = 0
                if ch == "0":  # hex,bin,octal
                    if sc.chNext == "x" or sc.chNext == "X":
                        numState = PERLNUM_HEX
                    elif sc.chNext == "b" or sc.chNext == "B":
                        numState = PERLNUM_BINARY
                    elif IsADigit(sc.chNext):
                        numState = PERLNUM_OCTAL
                    if numState != PERLNUM_DECIMAL:
                        sc.Forward()
                elif ch == "v":  # vector
                    numState = PERLNUM_V_VECTOR
            elif is_word(ch):
                # if immediately prefixed by '::', always a bareword
                sc.SetState(SCE_PL_WORD)
                if sc.chPrev == ":" and sc.GetRelative(-2) == ":":
                    sc.ChangeState(SCE_PL_IDENTIFIER)
                bk = sc.currentPos
                fw = sc.currentPos + 1
                # first check for possible quote-like delimiter
                if ch == "s" and not is_word(sc.chNext):
                    sc.ChangeState(SCE_PL_REGSUBST)
                    Quote.New(2)
                elif ch == "m" and not is_word(sc.chNext):
                    sc.ChangeState(SCE_PL_REGEX)
                    Quote.New()
                elif ch == "q" and not is_word(sc.chNext):
                    sc.ChangeState(SCE_PL_STRING_Q)
                    Quote.New()
                elif ch == "y" and not is_word(sc.chNext):
                    sc.ChangeState(SCE_PL_XLAT)
                    Quote.New(2)
                elif sc.Match("t", "r") and not is_word(sc.GetRelative(2)):
                    sc.ChangeState(SCE_PL_XLAT)
                    Quote.New(2)
                    sc.Forward()
                    fw += 1
                elif ch == "q" and is_q_delim(sc.chNext) and not is_word(sc.GetRelative(2)):
                    if sc.chNext == "q":
                        sc.ChangeState(SCE_PL_STRING_QQ)
                    elif sc.chNext == "x":
                        sc.ChangeState(SCE_PL_STRING_QX)
                    elif sc.chNext == "r":
                        sc.ChangeState(SCE_PL_STRING_QR)
                    else:
                        sc.ChangeState(SCE_PL_STRING_QW)  # sc.chNext == 'w'
                    Quote.New()
                    sc.Forward()
                    fw += 1
                elif ch == "x" and (sc.chNext == "=" or not is_word(sc.chNext)
                                    or (IsADigit(sc.chPrev) and IsADigit(sc.chNext))):
                    sc.ChangeState(SCE_PL_OPERATOR)  # repetition
                # if potentially a keyword, scan forward and grab word, then check
                # if it's really one; if yes, disambiguation test is performed
                # otherwise it is always a bareword and we skip a lot of scanning
                if sc.state == SCE_PL_WORD:
                    while is_word(styler.SafeGetCharAt(fw)):
                        fw += 1
                    if not isPerlKeyword(styler.GetStartSegment(), fw, keywords, styler):
                        sc.ChangeState(SCE_PL_IDENTIFIER)
                # for quote-like delimiters/keywords, attempt to disambiguate
                # to select for bareword, change state -> SCE_PL_IDENTIFIER
                if sc.state != SCE_PL_IDENTIFIER and bk > 0:
                    if disambiguateBareword(styler, bk, fw, backFlag, backPos, endPos):
                        sc.ChangeState(SCE_PL_IDENTIFIER)
                backFlag = BACK_NONE
            elif ch == "#":
                sc.SetState(SCE_PL_COMMENTLINE)
            elif ch == '"':
                sc.SetState(SCE_PL_STRING)
                Quote.New()
                Quote.Open(ch)
                backFlag = BACK_NONE
            elif ch == "'":
                if sc.chPrev == "&" and is_word_start(sc.chNext):
                    # Archaic call
                    sc.SetState(SCE_PL_IDENTIFIER)
                else:
                    sc.SetState(SCE_PL_CHARACTER)
                    Quote.New()
                    Quote.Open(ch)
                backFlag = BACK_NONE
            elif ch == "`":
                sc.SetState(SCE_PL_BACKTICKS)
                Quote.New()
                Quote.Open(ch)
                backFlag = BACK_NONE
            elif ch == "$":
                sc.SetState(SCE_PL_SCALAR)
                if sc.chNext == "{":
                    sc.ForwardSetState(SCE_PL_OPERATOR)
                elif IsASpace(sc.chNext):
                    sc.ForwardSetState(SCE_PL_DEFAULT)
                else:
                    sc.Forward()
                    if sc.Match("`", "`") or sc.Match(":", ":"):
                        sc.Forward()
                backFlag = BACK_NONE
            elif ch == "@":
                sc.SetState(SCE_PL_ARRAY)
                if is_array(sc.chNext):
                    pass  # no special treatment
                elif sc.chNext == ":" and sc.GetRelative(2) == ":":
                    sc.ForwardBytes(2)
                elif sc.chNext == "{" or sc.chNext == "[":
                    sc.ForwardSetState(SCE_PL_OPERATOR)
                else:
                    sc.ChangeState(SCE_PL_OPERATOR)
                backFlag = BACK_NONE
            elif is_prefer_re(ch):
                # Explicit backward peeking to set a consistent preferRE for
                # any slash found. Find the first previous significant lexed
                # element and interpret. A few symbols share this code.
                preferRE = False
                isHereDoc = sc.Match("<", "<")
                hereDocSpace = False  # for: SCALAR [whitespace] '<<'
                bk = sc.currentPos - 1 if sc.currentPos > 0 else 0
                sc.Complete()
                if styler.StyleAt(bk) == SCE_PL_DEFAULT:
                    hereDocSpace = True
                bk = skipWhitespaceComment(styler, bk)
                if bk == 0:
                    # avoid backward scanning breakage
                    preferRE = True
                else:
                    bkstyle = styler.StyleAt(bk)
                    bkch = styler.SafeGetCharAt(bk)
                    if bkstyle == SCE_PL_OPERATOR:
                        preferRE = True
                        if bkch == ")" or bkch == "]":
                            preferRE = False
                        elif bkch == "}":
                            # backtrack by counting balanced brace pairs
                            # needed to test for variables like ${}, @{} etc.
                            bkstyle = styleBeforeBracePair(styler, bk)
                            if bkstyle in (SCE_PL_SCALAR, SCE_PL_ARRAY, SCE_PL_HASH,
                                           SCE_PL_SYMBOLTABLE, SCE_PL_OPERATOR):
                                preferRE = False
                        elif bkch == "+" or bkch == "-":
                            if (bkch == styler.SafeGetCharAt(bk - 1)
                                    and bkch != styler.SafeGetCharAt(bk - 2)):
                                # exceptions for operators: unary suffixes ++, --
                                preferRE = False
                    elif bkstyle == SCE_PL_IDENTIFIER:
                        preferRE = True
                        bkstyle = styleCheckIdentifier(styler, bk)
                        if bkstyle == 1 or bkstyle == 2:
                            # inputsymbol or var with "->" or "::" before identifier
                            preferRE = False
                        elif bkstyle == 3:
                            # bare identifier, test cases follows:
                            if ch == "/":
                                # if '/', /PATTERN/ unless digit/space immediately after '/'
                                # if '//', always expect defined-or operator to follow identifier
                                if IsASpace(sc.chNext) or IsADigit(sc.chNext) or sc.chNext == "/":
                                    preferRE = False
                            elif ch == "*" or ch == "%":
                                if IsASpace(sc.chNext) or IsADigit(sc.chNext) or sc.Match("*", "*"):
                                    preferRE = False
                            elif ch == "<":
                                if IsASpace(sc.chNext) or sc.chNext == "=":
                                    preferRE = False
                    elif bkstyle == SCE_PL_SCALAR:  # for $var<< case:
                        if isHereDoc and hereDocSpace:
                            # if SCALAR whitespace '<<', *always* a HERE doc
                            preferRE = True
                    elif bkstyle == SCE_PL_WORD:
                        preferRE = True
                        # for HERE docs, always true
                        if ch == "/":
                            # adopt heuristics similar to vim-style rules:
                            # keywords always forced as /PATTERN/: split, if, elsif, while
                            # everything else /PATTERN/ unless digit/space immediately after '/'
                            # for '//', defined-or favoured unless special keywords
                            bkend = bk + 1
                            while bk > 0 and styler.StyleAt(bk - 1) == SCE_PL_WORD:
                                bk -= 1
                            if not isPerlKeyword(bk, bkend, RE_WORDS, styler):
                                if IsASpace(sc.chNext) or IsADigit(sc.chNext) or sc.chNext == "/":
                                    preferRE = False
                        elif ch == "*" or ch == "%":
                            if IsASpace(sc.chNext) or IsADigit(sc.chNext) or sc.Match("*", "*"):
                                preferRE = False
                        elif ch == "<":
                            if IsASpace(sc.chNext) or sc.chNext == "=":
                                preferRE = False
                    elif bkstyle in (SCE_PL_POD, SCE_PL_HERE_Q, SCE_PL_HERE_QQ, SCE_PL_HERE_QX):
                        preferRE = True
                    # other styles uses the default, preferRE=false
                backFlag = BACK_NONE
                if isHereDoc:  # handle '<<', HERE doc
                    if preferRE:
                        sc.SetState(SCE_PL_HERE_DELIM)
                        HereDoc.State = 0
                    else:  # << operator
                        sc.SetState(SCE_PL_OPERATOR)
                        sc.Forward()
                elif ch == "*":  # handle '*', typeglob
                    if preferRE:
                        sc.SetState(SCE_PL_SYMBOLTABLE)
                        if sc.chNext == ":" and sc.GetRelative(2) == ":":
                            sc.ForwardBytes(2)
                        elif sc.chNext == "{":
                            sc.ForwardSetState(SCE_PL_OPERATOR)
                        else:
                            sc.Forward()
                    else:
                        sc.SetState(SCE_PL_OPERATOR)
                        if sc.chNext == "*":  # exponentiation
                            sc.Forward()
                elif ch == "%":  # handle '%', hash
                    if preferRE:
                        sc.SetState(SCE_PL_HASH)
                        if is_hash(sc.chNext):
                            sc.Forward()
                        elif sc.chNext == ":" and sc.GetRelative(2) == ":":
                            sc.ForwardBytes(2)
                        elif sc.chNext == "{":
                            sc.ForwardSetState(SCE_PL_OPERATOR)
                        else:
                            sc.ChangeState(SCE_PL_OPERATOR)
                    else:
                        sc.SetState(SCE_PL_OPERATOR)
                elif ch == "<":  # handle '<', inputsymbol
                    if preferRE:
                        # forward scan
                        i = InputSymbolScan(sc)
                        if i > 0:
                            sc.SetState(SCE_PL_IDENTIFIER)
                            sc.Forward(i)
                        else:
                            sc.SetState(SCE_PL_OPERATOR)
                    else:
                        sc.SetState(SCE_PL_OPERATOR)
                else:  # handle '/', regexp
                    if preferRE:
                        sc.SetState(SCE_PL_REGEX)
                        Quote.New()
                        Quote.Open(ch)
                    else:  # / and // operators
                        sc.SetState(SCE_PL_OPERATOR)
                        if sc.chNext == "/":
                            sc.Forward()
            elif ch == "=" and is_pod(sc.chNext) and sc.atLineStart:  # POD
                sc.SetState(SCE_PL_POD)
                backFlag = BACK_NONE
            elif ch == "-" and is_word_start(sc.chNext):  # extended '-' cases
                bk = sc.currentPos
                fw = 2
                if is_single_char_op(sc.chNext) and not is_word(sc.GetRelative(2)):
                    sc.SetState(SCE_PL_WORD)  # file test operators
                else:
                    # nominally a minus and bareword; find extent of bareword
                    while is_word(sc.GetRelative(fw)):
                        fw += 1
                    sc.SetState(SCE_PL_OPERATOR)
                # force to bareword for hash key => or {variable literal} cases
                if disambiguateBareword(styler, bk, bk + fw, backFlag, backPos, endPos) & 2:
                    sc.ChangeState(SCE_PL_IDENTIFIER)
                backFlag = BACK_NONE
            elif ch == "(" and sc.currentPos > 0:  # '(' or subroutine prototype
                sc.Complete()
                if styleCheckSubPrototype(styler, sc.currentPos - 1):
                    sc.SetState(SCE_PL_SUB_PROTOTYPE)
                    backFlag = BACK_NONE
                else:
                    sc.SetState(SCE_PL_OPERATOR)
            elif is_perl_operator(ch):  # operators
                sc.SetState(SCE_PL_OPERATOR)
                if sc.Match(".", "."):  # .. and ...
                    sc.Forward()
                    if sc.chNext == ".":
                        sc.Forward()
            elif ch == "\x04" or ch == "\x1a":  # ^D and ^Z ends valid perl source
                sc.SetState(SCE_PL_DATASECTION)
            else:
                # keep colouring defaults
                sc.Complete()
        sc.Forward()
    sc.Complete()


def _line_col(line_starts, index):
    line = bisect.bisect_right(line_starts, index) - 1
    return line, index - line_starts[line]


class PerlLexerModule:
    """What SilverCity's find_lexer_module_by_id(SCLEX_PERL) gives: a
    tokenize_by_style(buffer, keyword_lists, properties[, call_back])."""

    def tokenize_by_style(self, buffer, keyword_lists, properties, call_back=None):
        text = buffer.decode("utf-8", errors="replace") if isinstance(buffer, bytes) else buffer
        styler = Accessor(text)
        if text:
            colourise(styler, keyword_lists)
        line_starts = [0] + [i + 1 for i, c in enumerate(text) if c == "\n"]
        tokens = []
        styles = styler.styles
        start = 0
        for i in range(1, len(text) + 1):
            if i == len(text) or styles[i] != styles[start]:
                start_line, start_column = _line_col(line_starts, start)
                end_line, end_column = _line_col(line_starts, i - 1)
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

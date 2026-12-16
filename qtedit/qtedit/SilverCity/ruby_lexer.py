"""Scintilla's LexRuby.cxx (Komodo's version, src/scintilla/lexers) in
Python, for SilverCity's Ruby lexer: what find_lexer_module_by_id(SCLEX_RUBY)
returns. codeintel's Ruby and RHTML support lex with it.

ColouriseRbDoc and the helpers it calls are followed statement for
statement, including their quirks: the "<<" heuristics in sureThisIsHeredoc
(which overwrites the previous word with the line's first word) and
sureThisIsNotHeredoc (whose target comparison leaves out the target's last
character), here-doc delimiters that are not reset when "<<" is followed by
the end of the line, the at most five nested "#{" levels, the 255-character
delimiter limit that turns the rest of the document into SCE_RB_ERROR, and
strchr() finding the terminating NUL (a NUL character counts as a member of
every character class tested with strchr). The document is always lexed
whole, from position 0 with SCE_RB_DEFAULT, so synchronizeDocStart has
nothing to do and is left out; FoldRbDoc is left out because SilverCity
never folds. LexRuby reads no properties and only the first keyword list.

The emulated LexAccessor behaves like SilverCity's BufferAccessor: lines end
at "\\n", "\\r" or "\\r\\n" (and, as there, a "\\r\\n" swallows the "\\n"s
directly after it), styler[pos] gives NUL outside the document,
SafeGetCharAt gives " ", and StyleAt sees every position styled so far (the
lexer flushes before every look-back) and 0 for the rest.

The lexer works on characters, not UTF-8 bytes; every non-ASCII character
behaves as a byte >= 0x80 did (a word character, never a quote).
"""
import bisect

from .ScintillaConstants import (
    SCE_RB_BACKTICKS, SCE_RB_CHARACTER, SCE_RB_CLASS_VAR, SCE_RB_CLASSNAME, SCE_RB_COMMENTLINE,
    SCE_RB_DATASECTION, SCE_RB_DEFAULT, SCE_RB_DEFNAME, SCE_RB_ERROR, SCE_RB_GLOBAL,
    SCE_RB_HERE_DELIM, SCE_RB_HERE_Q, SCE_RB_IDENTIFIER, SCE_RB_INSTANCE_VAR, SCE_RB_MODULE_NAME,
    SCE_RB_NUMBER, SCE_RB_OPERATOR, SCE_RB_POD, SCE_RB_REGEX, SCE_RB_STRING, SCE_RB_STRING_Q,
    SCE_RB_STRING_QI, SCE_RB_STRING_QQ, SCE_RB_STRING_QR, SCE_RB_STRING_QW, SCE_RB_STRING_QX,
    SCE_RB_SYMBOL, SCE_RB_WORD, SCE_RB_WORD_DEMOTED,
)

NUL = "\0"
MAX_KEYWORD_LENGTH = 200
INNER_STRINGS_MAX_COUNT = 5

_DIGITS = frozenset("0123456789")
_ALPHA = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")
_ALNUM = _ALPHA | _DIGITS
_ALNUM_ = _ALNUM | {"_"}
_OPERATORS = frozenset("%^&*()-+=|{}[]:;<>,/?!.~")

_Q_CHARS = "qQrwWiIxs"
_Q_STATES = (SCE_RB_STRING_Q, SCE_RB_STRING_QQ, SCE_RB_STRING_QR, SCE_RB_STRING_QW,
             SCE_RB_STRING_QW, SCE_RB_STRING_QI, SCE_RB_STRING_QI, SCE_RB_STRING_QX,
             SCE_RB_STRING_QI)  # TODO in LexRuby: QS
_QUOTE_STATES = frozenset((SCE_RB_STRING_Q, SCE_RB_STRING_QQ, SCE_RB_STRING_QX, SCE_RB_STRING_QW,
                           SCE_RB_STRING_QI, SCE_RB_STRING, SCE_RB_CHARACTER, SCE_RB_BACKTICKS))
_OPPOSITE = {"(": ")", "[": "]", "{": "}", "<": ">"}

_RE_CAN_FOLLOW_IDENTIFIER = frozenset((
    "eval", "exec", "open", "p", "print", "printf", "puts", "require", "split", "sprintf",
    "system"))
_RE_CAN_FOLLOW_KEYWORD = frozenset((
    "and", "begin", "break", "case", "do", "else", "elsif", "if", "next", "return", "when",
    "unless", "until", "not", "or"))
_AMBIGUOUS_KEYWORDS = frozenset(("if", "do", "while", "unless", "until", "for"))


def strchr(s, ch):
    """C's strchr(s, ch) != NULL: the terminating NUL is found too."""
    return ch in s or ch == NUL


def isEOLChar(ch):
    return ch == "\r" or ch == "\n"


def isHighBitChar(ch):
    return ch >= "\x80"


def isSafeAlpha(ch):
    return ch in _ALPHA or ch == "_"


def isSafeAlnum(ch):
    return ch in _ALNUM_


def isSafeAlnumOrHigh(ch):
    return ch >= "\x80" or ch in _ALNUM_


def isSafeDigit(ch):
    return ch in _DIGITS


isSafeWordcharOrHigh = isSafeAlnumOrHigh


def iswhitespace(ch):
    return ch == " " or ch == "\t"


def iswordstart(ch):
    return ch in _ALNUM_


def isoperator(ch):
    return ch in _OPERATORS


def isspacechar(ch):
    return ch == " " or "\t" <= ch <= "\r"


def _c_string(s):
    """What strcmp sees of a buffer: everything up to the first NUL."""
    n = s.find(NUL)
    return s if n < 0 else s[:n]


class Accessor:
    """LexAccessor over a str, with SilverCity's BufferAccessor lines."""

    def __init__(self, text):
        self.text = text
        self.length = len(text)
        self.styles = [SCE_RB_DEFAULT] * len(text)
        self.start_seg = 0
        if "\r" not in text:
            self.line_starts = [0] + [i + 1 for i, c in enumerate(text) if c == "\n"]
        else:
            starts = [0]
            last = NUL
            for i, c in enumerate(text):
                if last == "\r" and c == "\n":
                    continue  # last stays "\r"
                if last == "\r" or last == "\n":
                    starts.append(i)
                last = c
            if last == "\r" or last == "\n":
                starts.append(len(text))
            self.line_starts = starts

    def __getitem__(self, pos):
        return self.text[pos] if 0 <= pos < self.length else NUL

    def SafeGetCharAt(self, pos, default=" "):
        return self.text[pos] if 0 <= pos < self.length else default

    def StyleAt(self, pos):
        return self.styles[pos] if 0 <= pos < self.length else 0

    def Length(self):
        return self.length

    def GetStartSegment(self):
        return self.start_seg

    def StartSegment(self, pos):
        self.start_seg = pos

    def ColourTo(self, pos, style):
        if pos != self.start_seg - 1:
            if pos < self.start_seg:
                return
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


def followsDot(pos, styler):
    while pos >= 1:
        style = styler.StyleAt(pos)
        if style == SCE_RB_DEFAULT:
            ch = styler[pos]
            if ch != " " and ch != "\t":
                return False
        elif style == SCE_RB_OPERATOR:
            return styler[pos] == "."
        else:
            return False
        pos -= 1
    return False


def getCurrentWord(start, end, styler):
    lim = end - start + 1
    if lim >= MAX_KEYWORD_LENGTH or lim < 0:  # lim < 0: unsigned wrap-around
        lim = MAX_KEYWORD_LENGTH - 1
    return _c_string("".join(styler[i] for i in range(start, start + lim)))


def ClassifyWordRb(start, end, keywords, styler, currWord, prevWord):
    """Returns (style, the new prevWord)."""
    if prevWord == "class":
        chAttr = SCE_RB_CLASSNAME
    elif prevWord == "module":
        chAttr = SCE_RB_MODULE_NAME
    elif prevWord == "def":
        chAttr = SCE_RB_DEFNAME
    elif currWord in keywords and (start == 0 or not followsDot(start - 1, styler)):
        if currWord in _AMBIGUOUS_KEYWORDS and keywordIsModifier(currWord, start, styler):
            # Demoted keywords are colored as keywords,
            # but do not affect changes in indentation.
            chAttr = SCE_RB_WORD_DEMOTED
        else:
            chAttr = SCE_RB_WORD
    else:
        chAttr = SCE_RB_IDENTIFIER
    styler.ColourTo(end, chAttr)
    return chAttr, (currWord if chAttr == SCE_RB_WORD else "")


def isMatch(styler, lengthDoc, pos, val):
    if pos + len(val) >= lengthDoc:
        return False
    for c in val:
        if c != styler[pos]:
            return False
        pos += 1
    return True


def lookingAtHereDocDelim(styler, pos, lengthDoc, HereDocDelim):
    """Precondition: the here-doc target can be indented."""
    if not isMatch(styler, lengthDoc, pos, HereDocDelim):
        return False
    pos -= 1
    while pos > 0:
        ch = styler[pos]
        if isEOLChar(ch):
            return True
        elif ch != " " and ch != "\t":
            return False
        pos -= 1
    return False


def isHashRocketSuccessorColon(i, styler):
    # Looking for instances of <letter+>: following ":" or "{"
    pos = i - 1
    ch = NUL
    while pos > 0:
        ch = styler[pos]
        if not isSafeWordcharOrHigh(ch):
            break
        pos -= 1
    if pos == 0 or pos == i - 1:
        return False
    while pos > 0:
        if strchr(" \t\r\n", ch):
            pos -= 1
            if pos <= 0:
                return False
            ch = styler[pos]
        else:
            if styler.StyleAt(pos) != SCE_RB_COMMENTLINE:
                break
            # Look for start of comment and then recheck whitespace
            pos -= 1
            while pos > 0:
                if styler.StyleAt(pos) != SCE_RB_COMMENTLINE:
                    ch = styler[pos]
                    break
                pos -= 1
    return (ch == "," or ch == "{" or ch == "("
            or styler.StyleAt(pos) == SCE_RB_DEFNAME
            or styler.StyleAt(pos) == SCE_RB_IDENTIFIER)


def skipWhitespace(startPos, endPos, styler):
    """Looks at chars up to but not including endPos."""
    for i in range(startPos, endPos):
        if not iswhitespace(styler[i]):
            return i
    return endPos


def sureThisIsHeredoc(iPrev, styler, prevWord):
    """Looks for false positives like "undef foo, <<"; iPrev points to the
    start of "<<". Returns (verdict, prevWord): it fills prevWord in."""
    lineStartPosn = styler.LineStart(styler.GetLine(iPrev))
    firstWordPosn = skipWhitespace(lineStartPosn, iPrev, styler)
    if firstWordPosn >= iPrev:
        return True, prevWord
    prevStyle = styler.StyleAt(firstWordPosn)
    if prevStyle not in (SCE_RB_WORD, SCE_RB_WORD_DEMOTED, SCE_RB_IDENTIFIER):
        return True, prevWord
    firstWordEndPosn = firstWordPosn
    while firstWordEndPosn < iPrev and styler.StyleAt(firstWordEndPosn) == prevStyle:
        firstWordEndPosn += 1
    prevWord = _c_string(styler.text[firstWordPosn:firstWordEndPosn])
    return prevWord not in ("undef", "def", "alias"), prevWord


def haveTargetMatch(currPos, lengthDoc, targetStartPos, targetEndPos, styler):
    if lengthDoc - currPos < targetEndPos - targetStartPos:
        return False
    i, j = targetStartPos, currPos
    while i < targetEndPos and j < lengthDoc:
        if styler[i] != styler[j]:
            return False
        i += 1
        j += 1
    return True


def findExpressionStart(pos, min_pos, styler):
    depth = 0
    while pos > min_pos:
        if styler.StyleAt(pos - 1) == SCE_RB_OPERATOR:
            ch = styler[pos - 1]
            if ch in "})]":
                depth += 1
            elif ch in "{([":
                if depth == 0:
                    break
                depth -= 1
            elif ch == ";" and depth == 0:
                break
        pos -= 1
    return pos


def sureThisIsNotHeredoc(lt2StartPos, styler):
    """[identifier] <<[target]: True means it is definitely no here-doc."""
    definitely_not_a_here_doc = True
    looks_like_a_here_doc = False
    lengthDoc = styler.Length()
    lineStart = styler.GetLine(lt2StartPos)
    lineStartPosn = styler.LineStart(lineStart)

    exprStartPosn = findExpressionStart(lt2StartPos, lineStartPosn, styler)
    firstWordPosn = skipWhitespace(exprStartPosn, lt2StartPos, styler)
    if firstWordPosn >= lt2StartPos:
        return definitely_not_a_here_doc
    prevStyle = styler.StyleAt(firstWordPosn)
    # If we have '<<' following a keyword, it's not a heredoc
    if prevStyle not in (SCE_RB_IDENTIFIER, SCE_RB_SYMBOL, SCE_RB_INSTANCE_VAR, SCE_RB_CLASS_VAR):
        return definitely_not_a_here_doc
    newStyle = prevStyle
    firstWordPosn += 1
    while firstWordPosn <= lt2StartPos:
        # Inner loop looks at the name
        while firstWordPosn <= lt2StartPos:
            newStyle = styler.StyleAt(firstWordPosn)
            if newStyle != prevStyle:
                break
            firstWordPosn += 1
        # Do we have '::' or '.'?
        if firstWordPosn < lt2StartPos and newStyle == SCE_RB_OPERATOR:
            ch = styler[firstWordPosn]
            if ch == ".":
                pass
            elif ch == ":":
                firstWordPosn += 1
                if styler.StyleAt(firstWordPosn) != SCE_RB_OPERATOR:
                    return definitely_not_a_here_doc
                elif styler[firstWordPosn] != ":":
                    return definitely_not_a_here_doc
            else:
                break
        else:
            break
        prevStyle = SCE_RB_IDENTIFIER
        firstWordPosn += 1
    firstWordPosn = skipWhitespace(firstWordPosn, lt2StartPos, styler)
    # possible symbol for an implicit hash argument
    if firstWordPosn < lt2StartPos and styler.StyleAt(firstWordPosn) == SCE_RB_SYMBOL:
        while firstWordPosn <= lt2StartPos:
            if styler.StyleAt(firstWordPosn) != SCE_RB_SYMBOL:
                break
            firstWordPosn += 1
        firstWordPosn = skipWhitespace(firstWordPosn, lt2StartPos, styler)
    if firstWordPosn != lt2StartPos:
        return definitely_not_a_here_doc
    j = firstWordPosn + 1
    if styler.StyleAt(j) != SCE_RB_OPERATOR or styler[j] != "<":
        return definitely_not_a_here_doc
    nextLineStartPosn = styler.LineStart(lineStart + 1)
    if nextLineStartPosn >= lengthDoc:
        return definitely_not_a_here_doc
    j = skipWhitespace(j + 1, nextLineStartPosn, styler)
    if j >= lengthDoc:
        return definitely_not_a_here_doc

    # Allow for quoted targets.
    target_quote = NUL
    if styler[j] in "'\"`":
        target_quote = styler[j]
        j += 1
    allow_indent = styler[j] == "-"
    target_start = target_end = j
    if target_quote != NUL:
        while j < lengthDoc:
            if styler[j] == target_quote:
                target_end = j - 1
                break
            elif styler[j] == "\n":
                return definitely_not_a_here_doc
            j += 1
        if styler[target_end] == target_quote:
            return definitely_not_a_here_doc
    elif styler[j] != "-" and not isSafeAlnum(styler[j]):
        return definitely_not_a_here_doc
    else:
        if styler[j] == "-":
            j += 1
        if j == lengthDoc or not isSafeAlnum(styler[j]):
            return definitely_not_a_here_doc
        while j < lengthDoc:
            if not isSafeAlnum(styler[j]):
                target_end = j - 1
                break
            j += 1
    j = skipWhitespace(j, lengthDoc, styler)
    # At this point, if we have EOL, '#', or ';', it's definitely a heredoc
    if j >= lengthDoc:
        return looks_like_a_here_doc
    ch = styler[j]
    if isEOLChar(ch) or ch == "#" or ch == ";":
        return looks_like_a_here_doc

    if isSafeAlnum(styler[j]):
        # Could be if or unless after
        buf = ""
        endWordPos = min(j + 7, lengthDoc)
        while j < endWordPos:
            if isSafeAlnum(styler[j]):
                buf += styler[j]
            elif buf == "if" or buf == "unless":
                return looks_like_a_here_doc
            j += 1

    # Last ditch: if we find the target at the start of a line, assume it's good.
    last_line = min(styler.GetLine(lengthDoc - 1), lineStart + 50)
    for line_num in range(lineStart + 1, last_line + 1):
        if allow_indent:
            j = skipWhitespace(styler.LineStart(line_num), lengthDoc, styler)
        else:
            j = styler.LineStart(line_num)
        if haveTargetMatch(j, lengthDoc, target_start, target_end, styler):
            return looks_like_a_here_doc
    return definitely_not_a_here_doc


def getPrevWord(pos, styler, word_state):
    i = pos - 1
    while i > 0:
        if styler.StyleAt(i) != word_state:
            i += 1
            break
        i -= 1
    if i < pos - MAX_KEYWORD_LENGTH:
        i = pos - MAX_KEYWORD_LENGTH
    return _c_string("".join(styler[k] for k in range(i, pos + 1)))


def keywordIsModifier(word, pos, styler):
    """Demote if, while, unless, until when they modify a statement, and
    do after a while, until or for."""
    if word == "do":
        return keywordDoStartsLoop(pos, styler)
    style = SCE_RB_DEFAULT
    lineStart = styler.GetLine(pos)
    lineStartPosn = styler.LineStart(lineStart)
    # Move lineStartPosn back behind any continuations immediately above word.
    while lineStartPosn > 0:
        ch = styler[lineStartPosn - 1]
        if ch == "\n" or ch == "\r":
            chPrev = styler.SafeGetCharAt(lineStartPosn - 2)
            chPrev2 = styler.SafeGetCharAt(lineStartPosn - 3)
            lineStart = styler.GetLine(lineStartPosn - 1)
            if chPrev == "\\":
                lineStartPosn = styler.LineStart(lineStart)
            elif ch == "\n" and chPrev == "\r" and chPrev2 == "\\":
                lineStartPosn = styler.LineStart(lineStart)
            else:
                break
        else:
            break

    pos -= 1
    while pos >= lineStartPosn:
        style = styler.StyleAt(pos)
        if style == SCE_RB_DEFAULT:
            ch = styler[pos]
            if iswhitespace(ch):
                pass
            elif ch == "\r" or ch == "\n":
                chPrev = styler.SafeGetCharAt(pos - 1)
                chPrev2 = styler.SafeGetCharAt(pos - 2)
                if chPrev == "\\":
                    pos -= 1  # gloss over the "\\"
                elif ch == "\n" and chPrev == "\r" and chPrev2 == "\\":
                    pos -= 2  # gloss over the "\\\r"
                else:
                    return False
        else:
            break
        pos -= 1
    if pos < lineStartPosn:
        return False
    # First things where the action is unambiguous
    if style in (SCE_RB_DEFAULT, SCE_RB_COMMENTLINE, SCE_RB_POD, SCE_RB_CLASSNAME,
                 SCE_RB_DEFNAME, SCE_RB_MODULE_NAME):
        return False
    if style == SCE_RB_WORD:
        # Watch out for uses of 'else if'
        if word == "if":
            return getPrevWord(pos, styler, SCE_RB_WORD) != "else"
        return True
    if style != SCE_RB_OPERATOR:
        return True
    # Assume that if the keyword follows an operator,
    # usually it's a block assignment, like
    # a << if x then y else z
    return styler[pos] in ")]}" and styler[pos] != NUL


def keywordDoStartsLoop(pos, styler):
    """Look to see if we follow a while/until/for on the current line."""
    lineStartPosn = styler.LineStart(styler.GetLine(pos))
    pos -= 1
    while pos >= lineStartPosn:
        style = styler.StyleAt(pos)
        if style == SCE_RB_DEFAULT:
            ch = styler[pos]
            if ch == "\r" or ch == "\n":
                return False
        elif style == SCE_RB_WORD:
            # Check for while or until, but write the word in backwards
            chars = []
            wordLen = 0
            start_word = pos
            while start_word >= lineStartPosn and styler.StyleAt(start_word) == SCE_RB_WORD:
                wordLen += 1
                if wordLen < MAX_KEYWORD_LENGTH:
                    chars.append(styler[start_word])
                start_word -= 1
            if _c_string("".join(chars)) in ("elihw", "litnu", "rof"):
                return True
            pos = start_word
        elif style == SCE_RB_OPERATOR and styler[pos] == ";":
            return False
        pos -= 1
    return False


def colourise(styler, keyword_lists):
    """ColouriseRbDoc over the whole buffer, from SCE_RB_DEFAULT."""
    keywords = keyword_lists[0] if keyword_lists and keyword_lists[0] else ()
    SafeGetCharAt = styler.SafeGetCharAt
    ColourTo = styler.ColourTo

    # HereDocCls
    hd_state = 0
    hd_quote = NUL
    hd_quoted = False
    hd_delim = ""        # the C string in Delimiter[]
    hd_len = 0           # DelimiterLength
    hd_can_indent = False

    # QuoteCls Quote
    q_count = 0
    q_up = NUL
    q_down = NUL

    numDots = 0
    num_e_s = 0

    startPos = 0
    length = styler.length
    preferRE = True
    state = SCE_RB_DEFAULT
    lengthDoc = startPos + length

    prevWord = ""
    if length == 0:
        return

    chPrev = SafeGetCharAt(startPos - 1)
    chNext = SafeGetCharAt(startPos)
    is_real_number = True
    styler.StartSegment(startPos)

    inner_string_types = [0] * INNER_STRINGS_MAX_COUNT
    inner_expn_brace_counts = [0] * INNER_STRINGS_MAX_COUNT
    inner_quotes = [(0, NUL, NUL)] * INNER_STRINGS_MAX_COUNT
    inner_string_count = 0
    brace_counts = 0

    i = startPos
    while i < lengthDoc:
        ch = chNext
        chNext = SafeGetCharAt(i + 1)
        chNext2 = SafeGetCharAt(i + 2)

        if hd_state == 1 and isEOLChar(ch):
            # Begin of here-doc (the line after the here-doc delimiter):
            hd_state = 2
            ColourTo(i - 1, state)
            state = SCE_RB_HERE_Q

        # Regular transitions
        if state == SCE_RB_DEFAULT:
            if ch in _DIGITS:
                ColourTo(i - 1, state)
                state = SCE_RB_NUMBER
                is_real_number = True
                numDots = 0
                num_e_s = 0
            elif ch >= "\x80" or iswordstart(ch):
                ColourTo(i - 1, state)
                state = SCE_RB_WORD
            elif ch == "#":
                ColourTo(i - 1, state)
                state = SCE_RB_COMMENTLINE
            elif ch == "=":
                # =begin indicates the start of a comment (doc) block
                if ((i == 0 or isEOLChar(chPrev)) and chNext == "b"
                        and SafeGetCharAt(i + 2) == "e" and SafeGetCharAt(i + 3) == "g"
                        and SafeGetCharAt(i + 4) == "i" and SafeGetCharAt(i + 5) == "n"
                        and not isSafeWordcharOrHigh(SafeGetCharAt(i + 6))):
                    ColourTo(i - 1, state)
                    state = SCE_RB_POD
                else:
                    ColourTo(i - 1, state)
                    ColourTo(i, SCE_RB_OPERATOR)
                    preferRE = True
            elif ch == '"' or ch == "'" or ch == "`":
                ColourTo(i - 1, state)
                state = {'"': SCE_RB_STRING, "'": SCE_RB_CHARACTER, "`": SCE_RB_BACKTICKS}[ch]
                q_count, q_up, q_down = 1, ch, _OPPOSITE.get(ch, ch)
            elif ch == "@":
                # Instance or class var
                ColourTo(i - 1, state)
                if chNext == "@":
                    state = SCE_RB_CLASS_VAR
                    i += 1
                    ch = chNext
                    chNext = chNext2
                else:
                    state = SCE_RB_INSTANCE_VAR
            elif ch == "$":
                # Check for a builtin global
                ColourTo(i - 1, state)
                state = SCE_RB_GLOBAL
            elif ch == "/" and preferRE:
                # Ambigous operator
                ColourTo(i - 1, state)
                state = SCE_RB_REGEX
                q_count, q_up, q_down = 1, ch, ch
            elif ch == "<" and chNext == "<" and chNext2 != "=":
                # Recognise the '<<' symbol - either a here document or a binary op
                ColourTo(i - 1, state)
                i += 1
                chNext = chNext2
                ColourTo(i, SCE_RB_OPERATOR)

                if not (strchr("\"'`_-", chNext2) or isSafeAlpha(chNext2)):
                    # It's definitely not a here-doc, based on Ruby's
                    # lexer/parser in the heredoc_identifier routine.
                    pass
                elif preferRE:
                    sure, prevWord = sureThisIsHeredoc(i - 1, styler, prevWord)
                    if sure:
                        state = SCE_RB_HERE_DELIM
                        hd_state = 0
                else:
                    if not sureThisIsNotHeredoc(i - 1, styler):
                        state = SCE_RB_HERE_DELIM
                        hd_state = 0
                preferRE = state != SCE_RB_HERE_DELIM
            elif ch == ":":
                ColourTo(i - 1, state)
                if chNext == ":":
                    # Mark "::" as an operator, not symbol start
                    ColourTo(i + 1, SCE_RB_OPERATOR)
                    i += 1
                    ch = chNext
                    chNext = chNext2
                    state = SCE_RB_DEFAULT
                    preferRE = False
                elif isSafeWordcharOrHigh(chNext):
                    state = SCE_RB_SYMBOL
                elif (chNext == "@" or chNext == "$") and isSafeWordcharOrHigh(chNext2):
                    # instance and global variable followed by an identifier
                    i += 1
                    ch = chNext
                    chNext = chNext2
                    state = SCE_RB_SYMBOL
                elif (((chNext == "@" and chNext2 == "@") or (chNext == "$" and chNext2 == "-"))
                      and isSafeWordcharOrHigh(SafeGetCharAt(i + 3))):
                    # class variables and special global variable "$-IDENTCHAR"
                    state = SCE_RB_SYMBOL
                    # $-IDENTCHAR doesn't continue past the IDENTCHAR
                    if chNext == "$":
                        ColourTo(i + 3, SCE_RB_SYMBOL)
                        state = SCE_RB_DEFAULT
                    i += 3
                    ch = SafeGetCharAt(i)
                    chNext = SafeGetCharAt(i + 1)
                elif chNext == "$" and strchr("_~*$?!@/\\;,.=:<>\"&`'+", chNext2):
                    # single-character special global variables
                    i += 2
                    ch = chNext2
                    chNext = SafeGetCharAt(i + 1)
                    ColourTo(i, SCE_RB_SYMBOL)
                    state = SCE_RB_DEFAULT
                elif strchr("[*!~+-*/%=<>&^|", chNext):
                    # Do the operator analysis in-line, looking ahead
                    # Based on the table in pickaxe 2nd ed., page 339
                    doColoring = True
                    if chNext == "[":
                        if chNext2 == "]":
                            ch_tmp = SafeGetCharAt(i + 3)
                            if ch_tmp == "=":
                                i += 3
                                ch = ch_tmp
                                chNext = SafeGetCharAt(i + 1)
                            else:
                                i += 2
                                ch = chNext2
                                chNext = ch_tmp
                        else:
                            doColoring = False
                    elif chNext == "*":
                        if chNext2 == "*":
                            i += 2
                            ch = chNext2
                            chNext = SafeGetCharAt(i + 1)
                        else:
                            i += 1
                            ch = chNext
                            chNext = chNext2
                    elif chNext == "!":
                        if chNext2 == "=" or chNext2 == "~":
                            i += 2
                            ch = chNext2
                            chNext = SafeGetCharAt(i + 1)
                        else:
                            i += 1
                            ch = chNext
                            chNext = chNext2
                    elif chNext == "<":
                        if chNext2 == "<":
                            i += 2
                            ch = chNext2
                            chNext = SafeGetCharAt(i + 1)
                        elif chNext2 == "=":
                            ch_tmp = SafeGetCharAt(i + 3)
                            if ch_tmp == ">":  # <=> operator
                                i += 3
                                ch = ch_tmp
                                chNext = SafeGetCharAt(i + 1)
                            else:
                                i += 2
                                ch = chNext2
                                chNext = ch_tmp
                        else:
                            i += 1
                            ch = chNext
                            chNext = chNext2
                    else:
                        # Simple one-character operators
                        i += 1
                        ch = chNext
                        chNext = chNext2
                    if doColoring:
                        ColourTo(i, SCE_RB_SYMBOL)
                        state = SCE_RB_DEFAULT
                elif strchr(" \t\r\n", chNext):
                    ColourTo(i, SCE_RB_OPERATOR)
                    state = SCE_RB_DEFAULT
                    preferRE = True
                elif not preferRE:
                    # Don't color symbol strings (yet)
                    # Just color the ":" and color rest as string
                    ColourTo(i, SCE_RB_SYMBOL)
                    state = SCE_RB_DEFAULT
                else:
                    ColourTo(i, SCE_RB_OPERATOR)
                    state = SCE_RB_DEFAULT
                    preferRE = True
            elif ch == "%":
                ColourTo(i - 1, state)
                have_string = False
                if chNext in _Q_CHARS and not isSafeWordcharOrHigh(chNext2):
                    state = _Q_STATES[_Q_CHARS.index(chNext)]
                    q_count, q_up, q_down = 1, chNext2, _OPPOSITE.get(chNext2, chNext2)
                    i += 2
                    ch = chNext2
                    chNext = SafeGetCharAt(i + 1)
                    have_string = True
                elif ((preferRE and not isSafeWordcharOrHigh(chNext))
                      or (not isSafeWordcharOrHigh(chNext) and not iswhitespace(chNext)
                          and not isEOLChar(chNext))):
                    # Ruby doesn't allow high bit chars here,
                    # but the editor host might
                    state = SCE_RB_STRING_QQ
                    q_count, q_up, q_down = 1, chNext, _OPPOSITE.get(chNext, chNext)
                    i += 1
                    ch = chNext
                    chNext = chNext2
                    have_string = True
                if not have_string:
                    ColourTo(i, SCE_RB_OPERATOR)
                    # stay in default
                    preferRE = True
            elif ch == "?":
                ColourTo(i - 1, state)
                if iswhitespace(chNext) or chNext == "\n" or chNext == "\r":
                    ColourTo(i, SCE_RB_OPERATOR)
                else:
                    # It's the start of a character code escape sequence
                    # Color it as a number.
                    state = SCE_RB_NUMBER
                    is_real_number = False
            elif isoperator(ch) or ch == ".":
                ColourTo(i - 1, state)
                ColourTo(i, SCE_RB_OPERATOR)
                # If we're ending an expression or block, assume it ends
                # an object, and the ambivalent constructs are binary
                # operators.
                if ch == "{":
                    brace_counts += 1
                    preferRE = True
                else:
                    if ch == "}":
                        brace_counts -= 1
                    if ch == "}" and brace_counts < 0 and inner_string_count > 0:
                        ColourTo(i, SCE_RB_OPERATOR)
                        # exitInnerExpression
                        inner_string_count -= 1
                        state = inner_string_types[inner_string_count]
                        brace_counts = inner_expn_brace_counts[inner_string_count]
                        q_count, q_up, q_down = inner_quotes[inner_string_count]
                    else:
                        preferRE = ch not in ")}]."
            elif isEOLChar(ch):
                # Make sure it's a true line-end, with no backslash
                if (ch == "\r" or (ch == "\n" and chPrev != "\r")) and chPrev != "\\":
                    # Assume we've hit the end of the statement.
                    preferRE = True
        elif state == SCE_RB_WORD:
            if ch == ":" and chNext != ":" and isHashRocketSuccessorColon(i, styler):
                ColourTo(i, SCE_RB_SYMBOL)
                state = SCE_RB_DEFAULT
            elif ch == "." or not isSafeWordcharOrHigh(ch):
                # Words include x? in all contexts,
                # and <letters>= after either 'def' or a dot
                # Move along until a complete word is on our left
                if (ch == "=" and isSafeWordcharOrHigh(chPrev)
                        and (chNext == "(" or strchr(" \t\n\r", chNext))
                        and (prevWord == "def"
                             or followsDot(styler.GetStartSegment(), styler))):
                    # <name>= is a name only when being def'd -- Get it the next time
                    pass
                elif ch == ":" and isSafeWordcharOrHigh(chPrev) and strchr(" \t\n\r", chNext):
                    state = SCE_RB_SYMBOL
                elif ((ch == "?" or ch == "!") and isSafeWordcharOrHigh(chPrev)
                      and not isSafeWordcharOrHigh(chNext)):
                    # <name>? is a name -- Get it the next time
                    pass
                elif isEOLChar(ch) and isMatch(styler, lengthDoc, i - 7, "__END__"):
                    ColourTo(i, SCE_RB_DATASECTION)
                    state = SCE_RB_DATASECTION
                    # No need to handle this state -- we'll just move to the end
                    preferRE = False
                else:
                    wordStartPos = styler.GetStartSegment()
                    currWord = getCurrentWord(wordStartPos, i - 1, styler)
                    word_style, prevWord = ClassifyWordRb(wordStartPos, i - 1, keywords, styler,
                                                          currWord, prevWord)
                    if word_style == SCE_RB_WORD:
                        preferRE = currWord in _RE_CAN_FOLLOW_KEYWORD
                    elif word_style == SCE_RB_WORD_DEMOTED:
                        preferRE = True
                    elif word_style == SCE_RB_IDENTIFIER:
                        preferRE = currWord in _RE_CAN_FOLLOW_IDENTIFIER
                        if not preferRE and isEOLChar(ch):
                            preferRE = True
                    else:
                        preferRE = False
                    if ch == ".":
                        # We might be redefining an operator-method
                        preferRE = False
                    # redo_char
                    i -= 1
                    chNext2 = chNext
                    chNext = ch
                    state = SCE_RB_DEFAULT
        elif state == SCE_RB_NUMBER:
            if not is_real_number:
                if ch != "\\":
                    ColourTo(i, state)
                    state = SCE_RB_DEFAULT
                    preferRE = False
                elif strchr("\\ntrfvaebs", chNext):
                    # Terminal escape sequence -- handle it next time
                    pass
                elif chNext == "C" or chNext == "M":
                    if chNext2 != "-":
                        # \C or \M ends the sequence -- handle it next time
                        pass
                    else:
                        i += 2
                        ch = chNext2
                        chNext = SafeGetCharAt(i + 1)
                elif chNext == "c":
                    # Stay here, \c is a combining sequence
                    i += 1
                    ch = chNext
                    chNext = chNext2
                else:
                    # ?\x, including ?\\ is final.
                    ColourTo(i + 1, state)
                    state = SCE_RB_DEFAULT
                    preferRE = False
                    i += 1
                    ch = chNext
                    chNext = chNext2
            else:
                is_e = ch == "e" or ch == "E"
                if is_e:
                    num_e_s += 1
                if is_e and num_e_s == 1 and (chNext == "+" or chNext == "-"
                                              or isSafeDigit(chNext)):
                    i += 1
                    ch = chNext
                    chNext = chNext2
                    # Can't end a number with a bare 'E', so do more checking.
                elif isSafeAlnumOrHigh(ch) and numDots == 0:
                    pass  # Keep going
                else:
                    if ch == ".":
                        numDots += 1
                    if ch == "." and numDots == 1 and chNext != ".":
                        pass  # Keep going
                    else:
                        ColourTo(i - 1, state)
                        # redo_char
                        i -= 1
                        chNext2 = chNext
                        chNext = ch
                        state = SCE_RB_DEFAULT
                        preferRE = False
        elif state == SCE_RB_COMMENTLINE:
            if isEOLChar(ch):
                ColourTo(i - 1, state)
                state = SCE_RB_DEFAULT
                # Use whatever setting we had going into the comment
        elif state == SCE_RB_HERE_DELIM:
            # Slightly different from Perl: if we find an immediate '-',
            # the target can appear indented.
            if hd_state == 0:  # '<<' encountered
                hd_state = 1
                hd_len = 0
                if ch == "-":
                    hd_can_indent = True
                    i += 1
                    ch = chNext
                    chNext = chNext2
                else:
                    hd_can_indent = False
                if isEOLChar(ch):
                    # Bail out of doing a here doc if there's no target
                    state = SCE_RB_DEFAULT
                    preferRE = False
                else:
                    hd_quote = ch
                    if ch == "'" or ch == '"' or ch == "`":
                        hd_quoted = True
                        hd_delim = ""
                    else:
                        hd_quoted = False
                        hd_delim = _c_string(ch)
                        hd_len = 1
            elif hd_state == 1:  # collect the delimiter
                if isEOLChar(ch):
                    # End the quote now, and go back for more
                    ColourTo(i - 1, state)
                    state = SCE_RB_DEFAULT
                    i -= 1
                    chNext = ch
                    preferRE = False
                elif hd_quoted:
                    if ch == hd_quote:  # closing quote => end of delimiter
                        ColourTo(i, state)
                        state = SCE_RB_DEFAULT
                        preferRE = False
                    else:
                        if ch == "\\" and not isEOLChar(chNext):
                            i += 1
                            ch = chNext
                            chNext = chNext2
                        hd_delim = _c_string(hd_delim[:hd_len] + ch)
                        hd_len += 1
                else:  # an unquoted here-doc delimiter
                    if isSafeAlnumOrHigh(ch):
                        hd_delim = _c_string(hd_delim[:hd_len] + ch)
                        hd_len += 1
                    else:
                        ColourTo(i - 1, state)
                        # redo_char
                        i -= 1
                        chNext2 = chNext
                        chNext = ch
                        state = SCE_RB_DEFAULT
                        preferRE = False
                if hd_len >= 255:
                    ColourTo(i - 1, state)
                    state = SCE_RB_ERROR
                    preferRE = False
        elif state == SCE_RB_HERE_Q:
            # Indentable here docs: look backwards
            # Non-indentable: look forwards, like in Perl
            if not hd_can_indent:
                if isEOLChar(chPrev) and isMatch(styler, lengthDoc, i, hd_delim):
                    ColourTo(i - 1, state)
                    i += hd_len - 1
                    chNext = SafeGetCharAt(i + 1)
                    if isEOLChar(chNext):
                        ColourTo(i, SCE_RB_HERE_DELIM)
                        state = SCE_RB_DEFAULT
                        hd_state = 0
                        preferRE = False
                    # Otherwise we skipped through the here doc faster.
            elif isEOLChar(chNext) and lookingAtHereDocDelim(styler, i - hd_len + 1, lengthDoc,
                                                             hd_delim):
                ColourTo(i - 1 - hd_len, state)
                ColourTo(i, SCE_RB_HERE_DELIM)
                state = SCE_RB_DEFAULT
                preferRE = False
                hd_state = 0
        elif state in (SCE_RB_CLASS_VAR, SCE_RB_INSTANCE_VAR, SCE_RB_SYMBOL):
            if (state == SCE_RB_SYMBOL
                    # FIDs suffices '?' and '!'
                    and (((ch == "!" or ch == "?") and chNext != "=")
                         # identifier suffix '='
                         or (ch == "=" and (chNext != "~" and chNext != ">"
                                            and (chNext != "=" or chNext2 == ">"))))):
                ColourTo(i, state)
                state = SCE_RB_DEFAULT
                preferRE = False
            elif not isSafeWordcharOrHigh(ch):
                ColourTo(i - 1, state)
                # redo_char
                i -= 1
                chNext2 = chNext
                chNext = ch
                state = SCE_RB_DEFAULT
                preferRE = False
        elif state == SCE_RB_GLOBAL:
            if not isSafeWordcharOrHigh(ch):
                # handle special globals here as well
                if chPrev == "$":
                    if ch == "-":
                        # Include the next char, like $-a
                        i += 1
                        ch = chNext
                        chNext = chNext2
                    ColourTo(i, state)
                    state = SCE_RB_DEFAULT
                else:
                    ColourTo(i - 1, state)
                    # redo_char
                    i -= 1
                    chNext2 = chNext
                    chNext = ch
                    state = SCE_RB_DEFAULT
                preferRE = False
        elif state == SCE_RB_POD:
            # PODs end with ^=end\s, -- any whitespace can follow =end
            if (strchr(" \t\n\r", ch) and i > 5 and isEOLChar(styler[i - 5])
                    and isMatch(styler, lengthDoc, i - 4, "=end")):
                ColourTo(i - 1, state)
                state = SCE_RB_DEFAULT
                preferRE = False
        elif state == SCE_RB_REGEX or state == SCE_RB_STRING_QR:
            if ch == "\\" and q_up != "\\":
                # Skip one
                i += 1
                ch = chNext
                chNext = chNext2
            elif ch == q_down:
                q_count -= 1
                if q_count == 0:
                    # Include the options
                    while isSafeAlpha(chNext):
                        i += 1
                        ch = chNext
                        chNext = SafeGetCharAt(i + 1)
                    ColourTo(i, state)
                    state = SCE_RB_DEFAULT
                    preferRE = False
            elif ch == q_up:
                # Only if close quoter != open quoter
                q_count += 1
            elif ch == "#":
                if chNext == "{" and inner_string_count < INNER_STRINGS_MAX_COUNT:
                    # process #{ ... }
                    ColourTo(i - 1, state)
                    ColourTo(i + 1, SCE_RB_OPERATOR)
                    # enterInnerExpression
                    inner_string_types[inner_string_count] = state
                    state = SCE_RB_DEFAULT
                    inner_expn_brace_counts[inner_string_count] = brace_counts
                    brace_counts = 0
                    inner_quotes[inner_string_count] = (q_count, q_up, q_down)
                    inner_string_count += 1
                    preferRE = True
                    # Skip one
                    i += 1
                    ch = chNext
                    chNext = chNext2
                else:
                    # todo in LexRuby: distinguish comments from pound chars;
                    # for now, handle as comment
                    ColourTo(i - 1, state)
                    inEscape = False
                    i += 1
                    while i < lengthDoc:
                        ch = SafeGetCharAt(i)
                        if ch == "\\":
                            inEscape = True
                        elif isEOLChar(ch):
                            # Comment inside a regex
                            ColourTo(i - 1, SCE_RB_COMMENTLINE)
                            break
                        elif inEscape:
                            inEscape = False  # don't look at char
                        elif ch == q_down:
                            # Have the regular handler deal with this
                            # to get trailing modifiers.
                            i -= 1
                            ch = styler[i]
                            break
                        i += 1
                    chNext = SafeGetCharAt(i + 1)
        # Quotes of all kinds...
        elif state in _QUOTE_STATES:
            if q_down == NUL and not isspacechar(ch):
                q_count += 1
                q_up = ch
                q_down = _OPPOSITE.get(ch, ch)
            elif ch == "\\" and q_up != "\\":
                # Riddle me this: Is it safe to skip *every* escaped char?
                i += 1
                ch = chNext
                chNext = chNext2
            elif ch == q_down:
                q_count -= 1
                if q_count == 0:
                    if state == SCE_RB_STRING_QI:
                        state = SCE_RB_SYMBOL
                    ColourTo(i, state)
                    state = SCE_RB_DEFAULT
                    preferRE = False
            elif ch == q_up:
                q_count += 1
            elif (ch == "#" and chNext == "{"
                  and inner_string_count < INNER_STRINGS_MAX_COUNT
                  and state != SCE_RB_CHARACTER and state != SCE_RB_STRING_Q):
                # process #{ ... }
                ColourTo(i - 1, state)
                ColourTo(i + 1, SCE_RB_OPERATOR)
                # enterInnerExpression
                inner_string_types[inner_string_count] = state
                state = SCE_RB_DEFAULT
                inner_expn_brace_counts[inner_string_count] = brace_counts
                brace_counts = 0
                inner_quotes[inner_string_count] = (q_count, q_up, q_down)
                inner_string_count += 1
                preferRE = True
                # Skip one
                i += 1
                ch = chNext
                chNext = chNext2

        if state == SCE_RB_ERROR:
            break
        chPrev = ch
        i += 1

    if state == SCE_RB_WORD:
        # We've ended on a word, possibly at EOF, and need to classify it.
        wordStartPos = styler.GetStartSegment()
        currWord = getCurrentWord(wordStartPos, lengthDoc - 1, styler)
        ClassifyWordRb(wordStartPos, lengthDoc - 1, keywords, styler, currWord, prevWord)
    else:
        ColourTo(lengthDoc - 1, state)


def _line_col(line_starts, index):
    line = bisect.bisect_right(line_starts, index) - 1
    return line, index - line_starts[line]


class RubyLexerModule:
    """What SilverCity's find_lexer_module_by_id(SCLEX_RUBY) gives: a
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

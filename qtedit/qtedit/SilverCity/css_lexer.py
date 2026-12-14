"""Scintilla's LexCSS.cxx (Komodo's version, src/scintilla/lexers, with
its Less and SCSS support) in Python, for SilverCity's CSS lexers: what
find_lexer_module_by_id(SCLEX_CSS) returns.

The code follows ColouriseCssDoc statement for statement, with a small
StyleContext and LexAccessor in front of it, so the tokens come out as
SilverCity produced them for Komodo's CSS linter (codeintel2's
css_linter.py). It always styles the whole buffer, so the line states
that let Scintilla restart in the middle are not kept. It works on
characters, not UTF-8 bytes; every non-ASCII character is a word
character, as every byte >= 0x80 was.
"""
from .ScintillaConstants import (
    SCE_CSS_ATTRIBUTE, SCE_CSS_CLASS, SCE_CSS_COMMENT, SCE_CSS_DEFAULT, SCE_CSS_DIRECTIVE,
    SCE_CSS_DOUBLESTRING, SCE_CSS_EXTENDED_IDENTIFIER, SCE_CSS_EXTENDED_PSEUDOCLASS,
    SCE_CSS_EXTENDED_PSEUDOELEMENT, SCE_CSS_ID, SCE_CSS_IDENTIFIER, SCE_CSS_IDENTIFIER2,
    SCE_CSS_IDENTIFIER3, SCE_CSS_IMPORTANT, SCE_CSS_MIXIN, SCE_CSS_NUMBER, SCE_CSS_OPERATOR,
    SCE_CSS_PSEUDOCLASS, SCE_CSS_PSEUDOELEMENT, SCE_CSS_SINGLESTRING, SCE_CSS_STRINGEOL,
    SCE_CSS_TAG, SCE_CSS_UNKNOWN_IDENTIFIER, SCE_CSS_UNKNOWN_PSEUDOCLASS, SCE_CSS_VALUE,
)

# Main state
MAIN_SUBSTATE_TOP_LEVEL = 0
MAIN_SUBSTATE_IN_SELECTOR = 1
MAIN_SUBSTATE_IN_DECLARATION_NAME = 2
MAIN_SUBSTATE_IN_PROPERTY_VALUE = 3
MAIN_SUBSTATE_AMBIGUOUS_SELECTOR_OR_PROPERTY_NAME = 4
MAIN_SUBSTATE_SCSS_ASSIGNMENT = 5
MAIN_SUBSTATE_IN_MEDIA_TOP_LEVEL = 6
MAIN_SUBSTATE_IN_FONT_FACE = 7

# Substates
IMPORTANT_SUBSTATE__AFTER_BANG = 0  # after "!"
IMPORTANT_SUBSTATE__IN_COMMENT = 1  # after "!  /* "
IMPORTANT_SUBSTATE__IN_WHITESPACE = 2  # after "! /* ... */  "
IMPORTANT_SUBSTATE__IN_WORD = 3  # after "! /* ... */  <letter>"

STRING_SUBSTATE__IN_STRING = 0
STRING_SUBSTATE__IN_LESS_CSS_ESCAPE = 3  # in ~"...

COMMENT_SUBSTATE_BLOCK = 1
COMMENT_SUBSTATE_LINE = 2

IDENTIFIER_SUBSTATE_DEFAULT = 0
IDENTIFIER_SUBSTATE_SCSS_DOLLAR = 1

MOZ_DOCUMENT_WORDS = ("url", "url-prefix", "domain", "regexp")
NUL = "\0"


def IsAWordChar(ch):
    return ch >= "\x80" or ch.isascii() and ch.isalnum() or ch in "-_" and ch != NUL


def IsSafeAlpha(ch):
    return ch >= "\x80" or ch.isascii() and ch.isalpha() or ch == "_"


def IsADigit(ch):
    return "0" <= ch <= "9"


def IsASpaceOrTab(ch):
    return ch in " \t" and ch != NUL


def strchr(chars, ch):
    """C's strchr: the terminating NUL is in every string."""
    return ch == NUL or ch in chars


class Accessor:
    """LexAccessor over a str: the characters and the styling."""

    def __init__(self, text, properties):
        self.text = text
        self.length = len(text)
        self.styles = [SCE_CSS_DEFAULT] * len(text)
        self.start_seg = 0
        self.properties = properties
        self.line_starts = [0] + [i + 1 for i, c in enumerate(text) if c == "\n"]

    def __getitem__(self, pos):
        return self.text[pos] if 0 <= pos < self.length else NUL

    def SafeGetCharAt(self, pos, default=" "):
        return self.text[pos] if 0 <= pos < self.length else default

    def GetStartSegment(self):
        return self.start_seg

    def StartSegment(self, pos):
        self.start_seg = pos

    def ColourTo(self, pos, style):
        if pos >= self.start_seg:
            end = min(pos + 1, self.length)
            for i in range(self.start_seg, end):
                self.styles[i] = style
            self.start_seg = pos + 1

    def LineStart(self, line):
        if line < 0:
            return 0
        return self.line_starts[line] if line < len(self.line_starts) else self.length

    def GetPropertyInt(self, name):
        try:
            return int(self.properties[name] or 0)
        except (TypeError, ValueError, KeyError):
            return 0


class StyleContext:
    def __init__(self, start, end, init_style, styler):
        self.styler = styler
        self.endPos = end
        self.currentPos = start
        self.state = init_style
        styler.StartSegment(start)
        self.ch = styler.SafeGetCharAt(start)
        self.chNext = styler.SafeGetCharAt(start + 1)

    def More(self):
        return self.currentPos < self.endPos

    def Forward(self):
        if self.currentPos < self.endPos:
            self.currentPos += 1
            self.ch = self.chNext
            self.chNext = self.styler.SafeGetCharAt(self.currentPos + 1)
        else:
            self.ch = " "
            self.chNext = " "

    def SetState(self, state):
        self.styler.ColourTo(self.currentPos - 1, self.state)
        self.state = state

    def ForwardSetState(self, state):
        self.Forward()
        self.SetState(state)

    def ChangeState(self, state):
        self.state = state

    def Complete(self):
        self.styler.ColourTo(self.currentPos - 1, self.state)

    def Match(self, ch0, ch1=None):
        if ch1 is None:
            return self.ch == ch0
        return self.ch == ch0 and self.chNext == ch1

    def MatchIgnoreCase(self, s):
        if self.ch.lower() != s[0] or self.chNext.lower() != s[1]:
            return False
        for n in range(2, len(s)):
            if s[n] != self.styler.SafeGetCharAt(self.currentPos + n, NUL).lower():
                return False
        return True

    def GetCurrentLowered(self, size):
        start = self.styler.GetStartSegment()
        return self.styler.text[start:self.currentPos][:size - 1].lower()


def getCurrentWord(capacity, wordStart, currentPos, styler):
    while wordStart < currentPos and not IsAWordChar(styler[wordStart]):
        wordStart += 1
    if currentPos - wordStart >= capacity:
        currentPos = capacity + wordStart - 1
    return styler.text[wordStart:currentPos]


def classifyWordAndStyle(sc, styler, keywordlists, styleTheDefault, defaultStyle):
    css1Props = keywordlists[0]
    css2Props = keywordlists[2]
    css3Props = keywordlists[3]
    exProps = keywordlists[5]
    buf = getCurrentWord(100, styler.GetStartSegment(), sc.currentPos, styler)
    if buf in css1Props:
        sc.ChangeState(SCE_CSS_IDENTIFIER)
    elif buf in css2Props:
        sc.ChangeState(SCE_CSS_IDENTIFIER2)
    elif buf in css3Props:
        sc.ChangeState(SCE_CSS_IDENTIFIER3)
    elif buf in exProps:
        sc.ChangeState(SCE_CSS_EXTENDED_IDENTIFIER)
    elif styleTheDefault:
        sc.ChangeState(defaultStyle)
    sc.SetState(SCE_CSS_DEFAULT)


def followedByChars(pos, endPos, posChars, negChars, styler):
    """Ignore comments. Resolve ambiguity by looking for particular characters."""
    while pos < endPos:
        ch = styler.SafeGetCharAt(pos)
        if strchr(posChars, ch):
            return True
        elif strchr(negChars, ch):
            return False
        pos += 1
    return False


def startsArg(pos, styler):
    while pos > 0 and styler[pos] in (" ", "\t"):
        pos -= 1
    return styler[pos] in ("(", ",")


def colourise(styler, keywordlists):
    """ColouriseCssDoc over the whole buffer."""
    pseudoClasses = keywordlists[1]
    pseudoElements = keywordlists[4]
    exPseudoClasses = keywordlists[6]
    exPseudoElements = keywordlists[7]

    main_substate = MAIN_SUBSTATE_TOP_LEVEL
    nested_declaration_count = 0
    important_substate = IMPORTANT_SUBSTATE__AFTER_BANG
    string_substate = STRING_SUBSTATE__IN_STRING
    comment_substate = 0
    identifier_substate = IDENTIFIER_SUBSTATE_DEFAULT
    in_top_level_directive = False

    isLessDocument = styler.GetPropertyInt("lexer.css.less.language") != 0
    isScssDocument = styler.GetPropertyInt("lexer.css.scss.language") != 0
    isSassDocument = styler.GetPropertyInt("lexer.css.sass.language") != 0

    lineCurrent = 0
    finalLength = styler.length
    sass_atStartOfLine = True
    sc = StyleContext(0, finalLength, SCE_CSS_DEFAULT, styler)

    while sc.More():
        ch = sc.ch
        state = sc.state
        if state == SCE_CSS_IDENTIFIER:
            if not IsAWordChar(ch):
                if identifier_substate == IDENTIFIER_SUBSTATE_SCSS_DOLLAR:
                    # In SCSS, all $... things are identifiers only.
                    identifier_substate = IDENTIFIER_SUBSTATE_DEFAULT
                    sc.SetState(SCE_CSS_DEFAULT)
                else:
                    classifyWordAndStyle(sc, styler, keywordlists, True, SCE_CSS_UNKNOWN_IDENTIFIER)

        elif state == SCE_CSS_PSEUDOCLASS:
            if not IsAWordChar(ch):
                s2 = getCurrentWord(100, styler.GetStartSegment(), sc.currentPos, styler)
                if s2 in pseudoClasses:
                    sc.ChangeState(SCE_CSS_PSEUDOCLASS)
                elif s2 in pseudoElements:
                    sc.ChangeState(SCE_CSS_PSEUDOELEMENT)
                elif s2 in exPseudoClasses:
                    sc.ChangeState(SCE_CSS_EXTENDED_PSEUDOCLASS)
                elif s2 in exPseudoElements:
                    sc.ChangeState(SCE_CSS_EXTENDED_PSEUDOELEMENT)
                else:
                    sc.ChangeState(SCE_CSS_UNKNOWN_PSEUDOCLASS)
                sc.SetState(SCE_CSS_DEFAULT)

        elif state == SCE_CSS_VALUE:  # rgb hash values
            if not IsAWordChar(ch):
                buf = sc.GetCurrentLowered(12)
                inURLLikeValue = False
                for docWord in MOZ_DOCUMENT_WORDS:
                    if buf == docWord and ch == "(":
                        inURLLikeValue = True
                        break
                    elif buf.startswith(docWord) and buf[len(docWord):len(docWord) + 1] == "(":
                        inURLLikeValue = True
                        break
                if inURLLikeValue:
                    # Compatibility: make the ( in url( a value char
                    if ch == "(":
                        if sc.chNext == '"':
                            sc.ForwardSetState(SCE_CSS_DOUBLESTRING)
                        elif sc.chNext == "'":
                            sc.ForwardSetState(SCE_CSS_SINGLESTRING)
                    elif strchr("\r\n\f \t)", ch):
                        # Started with url(, have to end it now
                        if ch == ")":
                            # Keep the closing ')' with a value style so
                            # it matches the opening '('
                            sc.Forward()
                        sc.SetState(SCE_CSS_DEFAULT)
                else:
                    sc.SetState(SCE_CSS_DEFAULT)

        elif state == SCE_CSS_TAG:
            if not IsAWordChar(ch):
                if main_substate == MAIN_SUBSTATE_AMBIGUOUS_SELECTOR_OR_PROPERTY_NAME:
                    i = sc.currentPos
                    if ch == ":" and styler.SafeGetCharAt(i + 1) == " ":
                        # Style ambiguous name followed by :-space as an identifier
                        classifyWordAndStyle(sc, styler, keywordlists, True, SCE_CSS_IDENTIFIER)
                    else:
                        # If this is followed by '{', treat it as a tag.
                        # Otherwise it should be classified.
                        followChar = " "
                        while i < finalLength:
                            c = styler.SafeGetCharAt(i)
                            if c in (":", "{"):
                                followChar = c
                                break
                            i += 1
                        if followChar == "{":
                            # We're still nested
                            sc.SetState(SCE_CSS_DEFAULT)
                        else:
                            # If we're at end, assume we saw a ":"
                            classifyWordAndStyle(sc, styler, keywordlists, False,
                                                 SCE_CSS_UNKNOWN_IDENTIFIER)
                else:
                    sc.SetState(SCE_CSS_DEFAULT)

        elif state == SCE_CSS_DIRECTIVE:
            if not IsAWordChar(ch) and ch != "-":
                p_buf = getCurrentWord(100, styler.GetStartSegment(), sc.currentPos, styler)
                if p_buf.startswith("@"):
                    p_buf = p_buf[1:]
                p_buf = p_buf.lower()
                if p_buf in ("import", "charset", "namespace"):
                    in_top_level_directive = True
                    main_substate = MAIN_SUBSTATE_IN_PROPERTY_VALUE
                elif p_buf == "media":
                    main_substate = MAIN_SUBSTATE_IN_MEDIA_TOP_LEVEL
                elif p_buf == "font-face":
                    main_substate = MAIN_SUBSTATE_IN_FONT_FACE
                elif p_buf == "-moz-document":
                    main_substate = MAIN_SUBSTATE_IN_MEDIA_TOP_LEVEL
                sc.SetState(SCE_CSS_DEFAULT)

        elif state == SCE_CSS_CLASS:
            if not IsAWordChar(ch):
                if isLessDocument:
                    # Allow white-space before ( or ;
                    currentPos = sc.currentPos
                    while currentPos < finalLength:
                        nextCh = styler.SafeGetCharAt(currentPos)
                        if strchr("(;", nextCh):
                            sc.ChangeState(SCE_CSS_MIXIN)
                            break
                        elif not strchr("\r\n\f \t", nextCh):
                            break
                        currentPos += 1
                sc.SetState(SCE_CSS_DEFAULT)

        elif state in (SCE_CSS_ID, SCE_CSS_ATTRIBUTE, SCE_CSS_PSEUDOELEMENT):
            if not IsAWordChar(ch):
                sc.SetState(SCE_CSS_DEFAULT)

        elif state == SCE_CSS_IMPORTANT:
            if IsAWordChar(ch):
                if important_substate != IMPORTANT_SUBSTATE__IN_COMMENT:
                    if important_substate == IMPORTANT_SUBSTATE__IN_WHITESPACE:
                        sc.ChangeState(SCE_CSS_DEFAULT)
                        sc.SetState(SCE_CSS_IMPORTANT)
                    important_substate = IMPORTANT_SUBSTATE__IN_WORD
            elif important_substate == IMPORTANT_SUBSTATE__IN_WORD:
                p_buf = getCurrentWord(100, styler.GetStartSegment(), sc.currentPos, styler)
                if p_buf.startswith("!"):
                    p_buf = p_buf[1:]
                if p_buf.lower() == "important":
                    main_substate = MAIN_SUBSTATE_IN_PROPERTY_VALUE
                else:
                    sc.ChangeState(SCE_CSS_VALUE)
                sc.SetState(SCE_CSS_DEFAULT)
            elif strchr(" \t\r\n\f", ch):
                if important_substate == IMPORTANT_SUBSTATE__AFTER_BANG:
                    sc.SetState(SCE_CSS_IMPORTANT)
                important_substate = IMPORTANT_SUBSTATE__IN_WHITESPACE
            elif sc.Match("/", "*"):
                if important_substate == IMPORTANT_SUBSTATE__AFTER_BANG:
                    sc.SetState(SCE_CSS_IMPORTANT)
                    important_substate = IMPORTANT_SUBSTATE__IN_COMMENT
                elif important_substate == IMPORTANT_SUBSTATE__IN_WHITESPACE:
                    sc.ChangeState(SCE_CSS_DEFAULT)
                    sc.SetState(SCE_CSS_IMPORTANT)
                    important_substate = IMPORTANT_SUBSTATE__IN_COMMENT
                sc.Forward()
            elif important_substate == IMPORTANT_SUBSTATE__IN_COMMENT and sc.Match("*", "/"):
                sc.Forward()
                sc.Forward()
                sc.ChangeState(SCE_CSS_COMMENT)
                sc.SetState(SCE_CSS_IMPORTANT)
                sc.currentPos -= 1  # because we'll go forward later.
                important_substate = IMPORTANT_SUBSTATE__AFTER_BANG
            elif important_substate == IMPORTANT_SUBSTATE__AFTER_BANG:
                # Give up.
                sc.SetState(SCE_CSS_DEFAULT)

        elif state in (SCE_CSS_DOUBLESTRING, SCE_CSS_SINGLESTRING):
            if ch == "\\":
                if sc.Match("\r", "\n"):
                    if sc.Match("\n"):
                        lineCurrent += 1
                    sc.Forward()
                sc.Forward()
            elif ch in ("\n", "\r", "\f"):
                sc.ChangeState(SCE_CSS_STRINGEOL)
                sc.SetState(SCE_CSS_DEFAULT)
            elif ch == ('"' if sc.state == SCE_CSS_DOUBLESTRING else "'"):
                sc.Forward()
                sc.SetState(SCE_CSS_DEFAULT)

        elif state == SCE_CSS_NUMBER:
            if not IsADigit(ch) and ch != ".":
                if (any(sc.MatchIgnoreCase(u) for u in ("grad", "dpcm", "dppx", "turn", "vmin", "vmax"))
                        and not IsAWordChar(styler.SafeGetCharAt(sc.currentPos + 4))):
                    sc.Forward()
                    sc.Forward()
                    sc.Forward()
                    sc.ForwardSetState(SCE_CSS_DEFAULT)
                elif (any(sc.MatchIgnoreCase(u) for u in ("deg", "rad", "rem", "khz", "dpi"))
                        and not IsAWordChar(styler.SafeGetCharAt(sc.currentPos + 3))):
                    sc.Forward()
                    sc.Forward()
                    sc.ForwardSetState(SCE_CSS_DEFAULT)
                elif (any(sc.MatchIgnoreCase(u) for u in ("em", "ex", "px", "ch", "cm", "mm", "in", "pt",
                                                           "pc", "ms", "ss", "hz", "vh", "vw"))
                        and not IsAWordChar(styler.SafeGetCharAt(sc.currentPos + 2))):
                    sc.Forward()
                    sc.ForwardSetState(SCE_CSS_DEFAULT)
                elif ch in ("%", "s", "S") and not IsAWordChar(sc.chNext):
                    # MatchIgnoreCase fails with 1-char strings
                    sc.ForwardSetState(SCE_CSS_DEFAULT)
                else:
                    sc.SetState(SCE_CSS_DEFAULT)

        elif state == SCE_CSS_OPERATOR:
            sc.SetState(SCE_CSS_DEFAULT)

        elif state == SCE_CSS_COMMENT:
            if comment_substate == COMMENT_SUBSTATE_BLOCK and sc.Match("*", "/"):
                sc.Forward()
                sc.ForwardSetState(SCE_CSS_DEFAULT)
            elif comment_substate == COMMENT_SUBSTATE_LINE and ch in ("\n", "\r"):
                sc.SetState(SCE_CSS_DEFAULT)
            elif ch == "\n":
                lineCurrent += 1

        # Now figure out where to go next.
        if sc.state == SCE_CSS_DEFAULT:
            # Be safe, and refresh this value.
            ch = sc.ch
            if isSassDocument:
                if ch == "\n":
                    sass_atStartOfLine = True
                    # In default state \n takes place of ';'
                    if main_substate == MAIN_SUBSTATE_SCSS_ASSIGNMENT:
                        main_substate = MAIN_SUBSTATE_AMBIGUOUS_SELECTOR_OR_PROPERTY_NAME
                    else:
                        main_substate = MAIN_SUBSTATE_TOP_LEVEL
                elif sass_atStartOfLine:
                    if not strchr(" \t\r\n\f", ch):
                        sass_atStartOfLine = sc.currentPos == styler.LineStart(lineCurrent)
                        main_substate = (MAIN_SUBSTATE_TOP_LEVEL if sass_atStartOfLine
                                         else MAIN_SUBSTATE_AMBIGUOUS_SELECTOR_OR_PROPERTY_NAME)
                        sass_atStartOfLine = False
            # Get all the white space recognized in one spot.
            if strchr(" \t\r\n\f", ch):
                if ch == "\n":
                    lineCurrent += 1
                sc.Forward()
                continue
            c = sc.ch
            if c == "!":
                if main_substate == MAIN_SUBSTATE_IN_PROPERTY_VALUE:
                    sc.SetState(SCE_CSS_IMPORTANT)
                    important_substate = IMPORTANT_SUBSTATE__AFTER_BANG
                else:
                    sc.SetState(SCE_CSS_OPERATOR)
            elif c == '"':
                if isLessDocument and string_substate == STRING_SUBSTATE__IN_LESS_CSS_ESCAPE:
                    # End of a ~"...." escape sequence
                    sc.SetState(SCE_CSS_OPERATOR)
                    string_substate = STRING_SUBSTATE__IN_STRING
                else:
                    sc.SetState(SCE_CSS_DOUBLESTRING)
            elif c == "'":
                sc.SetState(SCE_CSS_SINGLESTRING)
            elif c == "#":
                if main_substate in (MAIN_SUBSTATE_IN_PROPERTY_VALUE, MAIN_SUBSTATE_SCSS_ASSIGNMENT):
                    sc.SetState(SCE_CSS_VALUE)
                else:
                    main_substate = MAIN_SUBSTATE_IN_SELECTOR
                    sc.SetState(SCE_CSS_OPERATOR)
                    if IsAWordChar(sc.chNext):
                        sc.ForwardSetState(SCE_CSS_ID)
            elif c == "$":
                if isScssDocument:
                    identifier_substate = IDENTIFIER_SUBSTATE_SCSS_DOLLAR
                    if main_substate == MAIN_SUBSTATE_TOP_LEVEL:
                        main_substate = MAIN_SUBSTATE_SCSS_ASSIGNMENT
                    sc.SetState(SCE_CSS_IDENTIFIER)
                else:
                    # A CSS-3 selector, treat as operator
                    sc.SetState(SCE_CSS_OPERATOR)
            elif c == ".":
                if (main_substate in (MAIN_SUBSTATE_IN_PROPERTY_VALUE, MAIN_SUBSTATE_SCSS_ASSIGNMENT,
                                      MAIN_SUBSTATE_IN_MEDIA_TOP_LEVEL)
                        and IsADigit(sc.chNext)):
                    sc.SetState(SCE_CSS_NUMBER)
                else:
                    sc.SetState(SCE_CSS_OPERATOR)
                    if (main_substate in (MAIN_SUBSTATE_TOP_LEVEL, MAIN_SUBSTATE_IN_SELECTOR,
                                          MAIN_SUBSTATE_AMBIGUOUS_SELECTOR_OR_PROPERTY_NAME)
                            and IsAWordChar(sc.chNext)):
                        sc.ForwardSetState(SCE_CSS_CLASS)
                        main_substate = MAIN_SUBSTATE_IN_SELECTOR
            elif c in "&^|%*+,<=>?](" and c != NUL:
                handled = False
                if (c == "&" and (isLessDocument or isScssDocument) and sc.chNext == ":"
                        and main_substate == MAIN_SUBSTATE_AMBIGUOUS_SELECTOR_OR_PROPERTY_NAME):
                    next2Char = styler.SafeGetCharAt(sc.currentPos + 2)
                    if next2Char == ":" or IsAWordChar(next2Char):
                        sc.SetState(SCE_CSS_OPERATOR)
                        sc.Forward()
                        if next2Char == ":":
                            sc.ForwardSetState(SCE_CSS_PSEUDOELEMENT)
                        else:
                            sc.ForwardSetState(SCE_CSS_PSEUDOCLASS)
                        main_substate = MAIN_SUBSTATE_IN_SELECTOR
                        handled = True
                if not handled:
                    sc.SetState(SCE_CSS_OPERATOR)
            elif c == "/":
                if sc.chNext == "*":
                    comment_substate = COMMENT_SUBSTATE_BLOCK
                    sc.SetState(SCE_CSS_COMMENT)
                    sc.Forward()
                elif (isLessDocument or isScssDocument or isSassDocument) and sc.chNext == "/":
                    comment_substate = COMMENT_SUBSTATE_LINE
                    sc.SetState(SCE_CSS_COMMENT)
                else:
                    sc.SetState(SCE_CSS_OPERATOR)
            elif c == "{":
                nested_declaration_count += 1
                if main_substate == MAIN_SUBSTATE_AMBIGUOUS_SELECTOR_OR_PROPERTY_NAME:
                    pass  # stay ambiguous, next level
                elif main_substate in (MAIN_SUBSTATE_TOP_LEVEL, MAIN_SUBSTATE_IN_SELECTOR):
                    if isLessDocument or isScssDocument:
                        main_substate = MAIN_SUBSTATE_AMBIGUOUS_SELECTOR_OR_PROPERTY_NAME
                    else:
                        main_substate = MAIN_SUBSTATE_IN_DECLARATION_NAME
                elif main_substate == MAIN_SUBSTATE_IN_FONT_FACE:
                    main_substate = MAIN_SUBSTATE_IN_DECLARATION_NAME
                elif main_substate == MAIN_SUBSTATE_IN_PROPERTY_VALUE:
                    # Happens in @page blocks
                    if isScssDocument:
                        # Nested property names with a common parent
                        main_substate = MAIN_SUBSTATE_IN_DECLARATION_NAME
                    else:
                        main_substate = MAIN_SUBSTATE_IN_SELECTOR
                elif main_substate == MAIN_SUBSTATE_IN_MEDIA_TOP_LEVEL:
                    main_substate = MAIN_SUBSTATE_IN_SELECTOR
                sc.SetState(SCE_CSS_OPERATOR)
            elif c == ":":
                if ((IsAWordChar(sc.chNext) or sc.chNext == ":")
                        and (main_substate in (MAIN_SUBSTATE_TOP_LEVEL, MAIN_SUBSTATE_IN_SELECTOR)
                             or (main_substate == MAIN_SUBSTATE_AMBIGUOUS_SELECTOR_OR_PROPERTY_NAME
                                 and followedByChars(sc.currentPos, finalLength, "{", ";}", styler)))):
                    sc.SetState(SCE_CSS_OPERATOR)
                    if sc.chNext == ":":
                        sc.Forward()
                        sc.ForwardSetState(SCE_CSS_PSEUDOELEMENT)
                    else:
                        sc.ForwardSetState(SCE_CSS_PSEUDOCLASS)
                    main_substate = MAIN_SUBSTATE_IN_SELECTOR
                else:
                    # Ambig resolution isn't perfect here, chance it
                    if main_substate in (MAIN_SUBSTATE_IN_DECLARATION_NAME,
                                         MAIN_SUBSTATE_AMBIGUOUS_SELECTOR_OR_PROPERTY_NAME):
                        main_substate = MAIN_SUBSTATE_IN_PROPERTY_VALUE
                    sc.SetState(SCE_CSS_OPERATOR)
            elif c == ";":
                if isScssDocument and main_substate == MAIN_SUBSTATE_SCSS_ASSIGNMENT:
                    main_substate = MAIN_SUBSTATE_TOP_LEVEL
                elif isLessDocument or isScssDocument or isSassDocument:
                    main_substate = MAIN_SUBSTATE_AMBIGUOUS_SELECTOR_OR_PROPERTY_NAME
                elif in_top_level_directive:
                    main_substate = MAIN_SUBSTATE_TOP_LEVEL
                    in_top_level_directive = False
                else:
                    main_substate = MAIN_SUBSTATE_IN_DECLARATION_NAME
                sc.SetState(SCE_CSS_OPERATOR)
            elif c == "@":
                sc.SetState(SCE_CSS_OPERATOR)
                if IsAWordChar(sc.chNext):
                    sc.ForwardSetState(SCE_CSS_DIRECTIVE)
            elif c == "[":
                if main_substate in (MAIN_SUBSTATE_IN_SELECTOR,
                                     MAIN_SUBSTATE_AMBIGUOUS_SELECTOR_OR_PROPERTY_NAME):
                    sc.SetState(SCE_CSS_OPERATOR)
                    if IsASpaceOrTab(sc.chNext):
                        sc.ForwardSetState(SCE_CSS_DEFAULT)
                        while sc.More() and IsASpaceOrTab(sc.chNext):
                            sc.Forward()
                    if IsSafeAlpha(sc.chNext):
                        sc.ForwardSetState(SCE_CSS_ATTRIBUTE)
                else:
                    sc.SetState(SCE_CSS_OPERATOR)
            elif c == "}":
                if nested_declaration_count > 0:
                    nested_declaration_count -= 1
                main_substate = (MAIN_SUBSTATE_AMBIGUOUS_SELECTOR_OR_PROPERTY_NAME
                                 if (isLessDocument or isScssDocument) and nested_declaration_count > 0
                                 else MAIN_SUBSTATE_TOP_LEVEL)
                sc.SetState(SCE_CSS_OPERATOR)
            elif c == "~":
                sc.SetState(SCE_CSS_OPERATOR)
                if isLessDocument and sc.chNext == '"':
                    sc.Forward()
                    string_substate = STRING_SUBSTATE__IN_LESS_CSS_ESCAPE
            elif c == "`":
                if isLessDocument:
                    sc.SetState(SCE_CSS_OPERATOR)
            elif c == "-":
                if main_substate in (MAIN_SUBSTATE_IN_PROPERTY_VALUE, MAIN_SUBSTATE_SCSS_ASSIGNMENT):
                    if IsADigit(sc.chNext):
                        sc.SetState(SCE_CSS_NUMBER)
                    elif IsAWordChar(sc.chNext):
                        sc.SetState(SCE_CSS_VALUE)
                    else:
                        sc.SetState(SCE_CSS_OPERATOR)
                elif (isLessDocument
                      and main_substate in (MAIN_SUBSTATE_IN_SELECTOR,
                                            MAIN_SUBSTATE_AMBIGUOUS_SELECTOR_OR_PROPERTY_NAME)
                      and startsArg(sc.currentPos - 1, styler)
                      and IsADigit(sc.chNext)):
                    sc.SetState(SCE_CSS_NUMBER)
                else:
                    sc.SetState(SCE_CSS_IDENTIFIER)
            elif c == ")":
                sc.SetState(SCE_CSS_OPERATOR)
            else:
                if IsADigit(c):
                    sc.SetState(SCE_CSS_NUMBER)
                elif IsSafeAlpha(c):
                    if main_substate in (MAIN_SUBSTATE_IN_PROPERTY_VALUE, MAIN_SUBSTATE_SCSS_ASSIGNMENT,
                                         MAIN_SUBSTATE_IN_MEDIA_TOP_LEVEL):
                        sc.SetState(SCE_CSS_VALUE)
                    elif main_substate == MAIN_SUBSTATE_TOP_LEVEL:
                        main_substate = MAIN_SUBSTATE_IN_SELECTOR
                        sc.SetState(SCE_CSS_TAG)
                    elif main_substate in (MAIN_SUBSTATE_IN_SELECTOR,
                                           MAIN_SUBSTATE_AMBIGUOUS_SELECTOR_OR_PROPERTY_NAME):
                        sc.SetState(SCE_CSS_TAG)
                    else:
                        sc.SetState(SCE_CSS_IDENTIFIER)
        sc.Forward()

    if sc.state in (SCE_CSS_DOUBLESTRING, SCE_CSS_SINGLESTRING):
        sc.ChangeState(SCE_CSS_STRINGEOL)
    sc.Complete()


def _line_col(line_starts, index):
    import bisect
    line = bisect.bisect_right(line_starts, index) - 1
    return line, index - line_starts[line]


class CSSLexerModule:
    """What SilverCity's find_lexer_module_by_id(SCLEX_CSS) gives: a
    tokenize_by_style(buffer, keyword_lists, properties[, call_back])."""

    def tokenize_by_style(self, buffer, keyword_lists, properties, call_back=None):
        text = buffer.decode("utf-8", errors="replace") if isinstance(buffer, bytes) else buffer
        styler = Accessor(text, properties)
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

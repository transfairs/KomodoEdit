"""The HTML linters of src/lint/koHTMLLinter.py: the aggregator that
splits a multi-language document into one text per sub-language
(_CommonHTMLLinter._lint_common_html_request) and the terminal linters
for the markup (HTML Tidy, html5lib, and for HTML Perl's HTML::Lint and
HTML::Tidy through Komodo's src/lint/perl wrappers).

The aggregator needs to know which sub-language every part of the
buffer is in (koDoc.getLanguageTransitionPoints / languageForPosition).
qtedit takes that from the UDL lexer's styles on the main thread
(language_segments) and hands it to the lint thread with the request.

Every sub-language's text keeps the document's line and column
positions: the other languages' text is blanked out to spaces, and the
few bits of code the aggregator inserts (a "_x{" in front of a style
attribute, a function wrapper around an onclick handler) go into the
blanks in front where they fit.

Differences from Komodo: the texts are str, not UTF-8 bytes, so columns
count characters; HTML Tidy is the system's tidy (Komodo shipped its
own build), html5lib runs when the Python package is installed.
"""
import os
import re

from qtedit.lint import SEV_ERROR, SEV_WARNING, LintResult, LintResults

_doctype_re = re.compile(r"<!doctype\s+html\s*?(.*?)\s*>", re.IGNORECASE | re.DOTALL)

MARKUP_LANGUAGES = ("HTML", "HTML5", "XML", "XUL", "XBL", "XSLT")


def language_segments(editor):
    """[(start, end, language)] in characters for a UDL buffer: where the
    UDL family changes (koDoc.getLanguageTransitionPoints) and the
    sub-language there (languageForPosition). None for other buffers."""
    from qtedit import indentation
    from qtedit.udl import styles as udl_styles
    if getattr(editor, "_udl_interpreter", None) is None:
        return None
    families = indentation.language_rules(editor.language_name() or "").get("udl_families")
    starts, styles = editor._udl_runs
    if not families or not starts:
        return None
    data = editor.current_text()
    # Byte positions (Scintilla's) to character positions.
    raw = data.encode("utf-8")
    segments = []
    current = None
    seg_start = 0
    for start, style in zip(starts, styles):
        family = udl_styles.family(style) or "M"
        if family != current:
            if current is not None and start > seg_start:
                segments.append((seg_start, start, families.get(current, current)))
            current = family
            seg_start = start
    segments.append((seg_start, len(raw), families.get(current, current)))
    char_segments = []
    for start, end, language in segments:
        char_start = len(raw[:start].decode("utf-8", "ignore"))
        char_end = len(raw[:end].decode("utf-8", "ignore"))
        if char_end > char_start:
            char_segments.append((char_start, char_end, language))
    return char_segments


class SubRequest:
    """The lint request a sub-language's linter gets: the document's,
    with that language's text."""

    def __init__(self, request, text, language):
        self.__dict__.update(request.__dict__)
        self.text = text
        self.language = language
        self.parent_language = request.language


class MultiLangStringBuilder(dict):
    """The text for each language, with the code the aggregator inserts
    pushed into the pending white space where possible, so positions
    stay as the user sees them."""

    def __init__(self, names):
        dict.__init__(self, {k: [] for k in names})
        self._pendingWhiteSpace = {k: '' for k in names}

    def addWhiteSpace(self, name, s):
        self._pendingWhiteSpace[name] += s

    def _pushBlanks(self, name):
        if self._pendingWhiteSpace[name]:
            dict.__getitem__(self, name).append(self._pendingWhiteSpace[name])
        self._pendingWhiteSpace[name] = ''

    def __setitem__(self, name, s):
        self._pushBlanks(name)
        dict.__getitem__(self, name).append(s)

    def finish(self):
        for name in self.keys():
            self._pushBlanks(name)

    def last_text_matches_pattern(self, name, ptn):
        if not self[name]:
            # If there is no text at all, count as True
            return True
        for s in reversed(self[name]):
            s1 = s.rstrip()
            if not s1:
                continue
            return bool(ptn.search(s1))
        return False

    def replace_ending_white_space(self, name, newStr, lineNum):
        if not newStr:
            return
        numChars = len(newStr)
        m = re.compile(r'[ \t]{1,%d}\Z' % numChars).search(self._pendingWhiteSpace[name])
        if m:
            mglen = len(m.group())
            if mglen >= numChars:
                self[name].append(self._pendingWhiteSpace[name][:-numChars])
            else:
                self[name].append(self._pendingWhiteSpace[name][:-mglen])
            self._pendingWhiteSpace[name] = ''
            self[name].append(newStr)
        else:
            # Make sure the non-white item is preceded by start or a space.
            if self[name] and not self._pendingWhiteSpace[name] and not self[name][-1].isspace():
                self._pendingWhiteSpace[name] += ' '
            self[name] = newStr


class HTMLAggregator:
    """_CommonHTMLLinter + _Common_HTMLAggregator for one request."""

    _nonNewlineMatcher = re.compile(r'[^\r\n]')
    _ends_with_cdata_re = re.compile(r'(?:\s*\]\]>|\s*-->)+\s*\Z', re.DOTALL)
    _ends_with_gt = re.compile(r'>\s*\Z')
    _ends_with_quote_re = re.compile(r'[\"\']\Z')
    _ends_with_zero = re.compile(r'0\s*\Z', re.DOTALL)
    _event_re = re.compile(r'\bevent\b')
    _js_code_end_re = re.compile(r'[\};]\s*$', re.DOTALL)
    _return_re = re.compile(r'\breturn\b')
    _script_start_re = re.compile(r'<script[^>]*>\s*\Z', re.DOTALL)
    _starts_with_cdata_re = re.compile(r'(?:\s*<!\[CDATA\[|\s*<!--)+\s*', re.DOTALL)
    _xbl_field_tag_re = re.compile(r'<(?:\w+:)?field[^>]*>\s*\Z', re.DOTALL)
    _xbl_handler_re = re.compile(r'<(?:\w+:)?handler[^>]*>\s*\Z', re.DOTALL)
    _xbl_method_re = re.compile(r'<(?:\w+:)?method\b.*?<body[^>]*>\s*\Z', re.DOTALL)
    _xbl_method_name_re = re.compile(r'<(?:\w+:)?method\b.*?name\s*=\s*[\'\"](\w+)', re.DOTALL)
    _xbl_method_parameter_re = re.compile(r'<(?:\w+:)?parameter\b.*?name\s*=\s*[\'\"](\w+)[\'\"].*?>',
                                          re.DOTALL)
    _xbl_setter_re = re.compile(r'<(?:\w+:)?setter[^>]*>\s*\Z', re.DOTALL)
    _xml_decln_re = re.compile(r'(<)<\?\?>(\?.*)', re.DOTALL)
    RERB_Block_PTN = re.compile(r'.*?\s*(?:do|\{)(?:\s*\|[^|]*\|)?\s*\Z')

    _IN_M = 0x0001
    _IN_JS_SCRIPT = 0x0002
    _IN_JS_FUNCTION_DEF = 0x0004
    _IN_JS_FUNCTION_DEF_INVOCN = 0x0008
    _IN_JS_OTHER = 0x0010
    _IN_JS_SQUELCH = 0x0020
    _IN_JS_EMIT = _IN_JS_SCRIPT | _IN_JS_FUNCTION_DEF | _IN_JS_FUNCTION_DEF_INVOCN | _IN_JS_OTHER
    _IN_JS = _IN_JS_EMIT | _IN_JS_SQUELCH
    _IN_CSS_STYLE = 0x0040
    _IN_CSS_ATTR = 0x0080
    _IN_CSS_SQUELCH = 0x0100
    _IN_CSS_EMIT = _IN_CSS_STYLE | _IN_CSS_ATTR
    _IN_CSS = _IN_CSS_EMIT | _IN_CSS_ATTR
    _IN_SSL_EMITTER = 0x0200
    _IN_SSL_BLOCK = 0x0400
    _IN_SSL = _IN_SSL_EMITTER | _IN_SSL_BLOCK

    _take_all_languages = ("PHP",)

    def __init__(self, lang, linter_for):
        """lang: the aggregator's language (HTML or HTML5); linter_for(name)
        -> the linter function for a sub-language, or None."""
        self.lang = lang
        self._linter_for = linter_for

    def _spaceOutNonNewlines(self, markup):
        return self._nonNewlineMatcher.sub(' ', markup)

    def _getMappedName(self, name):
        return self._mappedNames and self._mappedNames.get(name, name) or name

    def _getLastMarkupText(self, segments, i, text):
        """The most recent chunk of markup text before segment i."""
        i -= 1
        while i >= 0:
            start, end, language = segments[i]
            if start != end and language in ('HTML', 'HTML5', 'XUL', 'XBL'):
                return text[start:end]
            i -= 1
        return ""

    def lint(self, request, udlMapping=None, TPLInfo=None, startCheck=None):
        """_lint_common_html_request: hand off bits of text to each
        linter. See koHTMLLinter.py for the state machine's description."""
        self._mappedNames = udlMapping
        self._emittedCodeLineNumbers = set()
        self._multiLanguageLineNumbers = set()
        text = request.text
        segments = getattr(request, "segments", None) or [(0, len(text), self.lang)]
        doc_language = request.language

        uniqueLanguageNames = dict.fromkeys(language for _s, _e, language in segments)
        if udlMapping:
            for targetName in udlMapping.values():
                uniqueLanguageNames[targetName] = []
        bytesByLang = MultiLangStringBuilder(list(uniqueLanguageNames))
        currState = self._IN_M
        prevText = ""
        startLang = segments[0][2]
        if startLang in ("HTML", "HTML5", "CSS", "JavaScript", "XML"):
            prevLanguageFamily = {"JavaScript": "CSL", "CSS": "CSS"}.get(startLang, "M")
        else:
            prevLanguageFamily = "SSL"

        currLineNum = 1
        js_func_num = 0
        js_func_name_prefix = "__kof_"
        for i, (startPt, endPt, origLangName) in enumerate(segments):
            if startPt == endPt:
                continue
            currText = text[startPt:endPt]
            numNewLinesInCurrText = currText.count("\n")
            langName = self._getMappedName(origLangName)
            if TPLInfo and origLangName == TPLInfo[0]:
                for j in range(currLineNum, currLineNum + numNewLinesInCurrText + 1):
                    self._multiLanguageLineNumbers.add(j)
            squelchedText = self._spaceOutNonNewlines(currText)
            for name in list(bytesByLang.keys()):
                if origLangName == "CSS" and langName == name:
                    if currState & self._IN_CSS:
                        pass  # a run of CSS, could be separated by SSL blocks
                    else:
                        if prevLanguageFamily != "M":
                            # <style><?php...?><?php ... ?>foo { ... }
                            prevText = self._getLastMarkupText(segments, i, text)
                            prevWasMarkup = False
                        else:
                            prevWasMarkup = True
                        if self._ends_with_quote_re.search(prevText):
                            bytesByLang.replace_ending_white_space(name, "_x{", currLineNum)
                            self._emittedCodeLineNumbers.add(currLineNum)
                            currState |= self._IN_CSS_ATTR
                        elif self._ends_with_gt.search(prevText):
                            currState |= self._IN_CSS_STYLE
                        elif prevWasMarkup:
                            currState |= self._IN_CSS_SQUELCH
                        m = self._starts_with_cdata_re.match(currText)
                        if m:
                            bytesByLang.addWhiteSpace(name, self._spaceOutNonNewlines(m.group()))
                            currText = currText[m.end():]
                    if currState & self._IN_CSS_SQUELCH:
                        bytesByLang.addWhiteSpace(name, self._spaceOutNonNewlines(currText))
                    else:
                        m = self._ends_with_cdata_re.search(currText)
                        if m:
                            bytesByLang[name] = currText[:m.start()]
                            bytesByLang.addWhiteSpace(name, self._spaceOutNonNewlines(m.group()))
                        else:
                            bytesByLang[name] = currText
                    prevLanguageFamily = "CSS"
                elif origLangName == "JavaScript" and langName == name:
                    if currState & self._IN_JS:
                        pass  # a run of JS, could be separated by SSL blocks
                    else:
                        if prevLanguageFamily != "M":
                            prevText = self._getLastMarkupText(segments, i, text)
                        if self._ends_with_quote_re.search(prevText):
                            # onfoo="..." -- function __kof_###() { ... }
                            if self._return_re.search(currText) or self._event_re.search(currText):
                                args = "event" if self._event_re.search(currText) else ""
                                js_func_num += 1
                                bytesByLang.replace_ending_white_space(
                                    name, "function %s%d(%s) {" % (js_func_name_prefix, js_func_num, args),
                                    currLineNum)
                                self._emittedCodeLineNumbers.add(currLineNum)
                                currState |= self._IN_JS_FUNCTION_DEF
                            else:
                                if not bytesByLang.last_text_matches_pattern(name, self._js_code_end_re):
                                    bytesByLang.replace_ending_white_space(name, ';', currLineNum)
                                    self._emittedCodeLineNumbers.add(currLineNum)
                                currState |= self._IN_JS_SCRIPT
                        elif self._script_start_re.search(prevText):
                            currState |= self._IN_JS_SCRIPT
                        elif doc_language == "XBL" and self._xbl_field_tag_re.search(prevText):
                            currState |= self._IN_JS_SQUELCH
                        elif doc_language == "XBL" and self._xbl_setter_re.search(prevText):
                            js_func_num += 1
                            bytesByLang.replace_ending_white_space(
                                name, "function %s%d(val) {" % (js_func_name_prefix, js_func_num), currLineNum)
                            self._emittedCodeLineNumbers.add(currLineNum)
                            currState |= self._IN_JS_FUNCTION_DEF
                        elif doc_language == "XBL" and self._xbl_handler_re.search(prevText):
                            js_func_num += 1
                            bytesByLang.replace_ending_white_space(
                                name, "function %s%d(event) {" % (js_func_name_prefix, js_func_num), currLineNum)
                            self._emittedCodeLineNumbers.add(currLineNum)
                            currState |= self._IN_JS_FUNCTION_DEF
                        elif doc_language == "XBL" and self._xbl_method_re.search(prevText):
                            t1 = self._xbl_method_re.search(prevText).group()
                            method_name = self._xbl_method_name_re.search(t1)
                            if method_name:
                                func_name = method_name.group(1)
                            else:
                                func_name = "%s%d" % (js_func_name_prefix, js_func_num)
                                js_func_num += 1
                            names = self._xbl_method_parameter_re.findall(t1)
                            bytesByLang.replace_ending_white_space(
                                name, "function %s(%s) {" % (func_name, ", ".join(names)), currLineNum)
                            self._emittedCodeLineNumbers.add(currLineNum)
                            currState |= self._IN_JS_FUNCTION_DEF
                        elif self._ends_with_gt.search(prevText):
                            # Probably XBL JS elements of some kind
                            js_func_num += 1
                            bytesByLang.replace_ending_white_space(
                                name, "function %s%d() {" % (js_func_name_prefix, js_func_num), currLineNum)
                            self._emittedCodeLineNumbers.add(currLineNum)
                            currState |= self._IN_JS_FUNCTION_DEF
                        elif prevLanguageFamily == "M":
                            currState |= self._IN_JS_SQUELCH
                        m = self._starts_with_cdata_re.match(currText)
                        if m:
                            bytesByLang.addWhiteSpace(name, self._spaceOutNonNewlines(m.group()))
                            currText = currText[m.end():]
                    if currState & self._IN_JS_SQUELCH:
                        bytesByLang.addWhiteSpace(name, self._spaceOutNonNewlines(currText))
                    else:
                        m = self._ends_with_cdata_re.search(currText)
                        if m:
                            bytesByLang[name] = currText[:m.start()]
                            bytesByLang.addWhiteSpace(name, self._spaceOutNonNewlines(m.group()))
                        else:
                            bytesByLang[name] = currText
                    prevLanguageFamily = "CSL"
                elif name in MARKUP_LANGUAGES:
                    if name == langName:
                        if currState & ~self._IN_M:
                            self._closeOpenBlocks(currState, bytesByLang, currLineNum)
                            currState = self._IN_M
                        if TPLInfo:
                            m = self._xml_decln_re.match(currText)
                            if m:
                                # Hide the special escape for XML declarations in PHP files
                                bytesByLang[name] = m.group(1) + m.group(2)
                                self._emittedCodeLineNumbers.add(currLineNum)
                            else:
                                bytesByLang[name] = currText
                        else:
                            bytesByLang[name] = currText
                        prevLanguageFamily = "M"
                    elif langName in ("CSS", "JavaScript"):
                        bytesByLang[name] = currText  # keep these
                    else:
                        bytesByLang.addWhiteSpace(name, squelchedText)
                elif name == langName:
                    currState = self._closeOpenBlocks(currState, bytesByLang, currLineNum)
                    if TPLInfo and origLangName == TPLInfo[0]:
                        if TPLInfo[1].match(currText):
                            currState |= self._IN_SSL_EMITTER
                        else:
                            currState |= self._IN_SSL_BLOCK
                    if (currState & self._IN_SSL_EMITTER) and (currState & (self._IN_CSS_EMIT | self._IN_JS_EMIT)):
                        # Give the JS/CSS linter something to work with
                        checkLangName = "CSS" if currState & self._IN_CSS_EMIT else "JavaScript"
                        if (checkLangName in bytesByLang
                                and not bytesByLang.last_text_matches_pattern(checkLangName, self._ends_with_zero)):
                            bytesByLang.replace_ending_white_space(checkLangName, "0", currLineNum)
                            self._emittedCodeLineNumbers.add(currLineNum)
                            self._multiLanguageLineNumbers.add(currLineNum)
                    if ((currState & self._IN_SSL_EMITTER)
                            and name not in self._take_all_languages
                            and ((not TPLInfo) or origLangName != TPLInfo[0])):
                        if TPLInfo and len(TPLInfo) >= 5:
                            thisText = TPLInfo[3] + currText + TPLInfo[4]
                            if (len(TPLInfo) >= 6 and TPLInfo[5].get("supportRERB", None)
                                    and self.RERB_Block_PTN.match(currText)):
                                thisText = currText  # a <% ... do |f| %> control block
                            bytesByLang[name] = thisText
                        else:
                            bytesByLang.addWhiteSpace(name, squelchedText)
                    else:
                        bytesByLang[name] = currText
                    prevLanguageFamily = "SSL"
                elif (currState & self._IN_SSL_EMITTER
                      and ((name == "CSS" and (currState & self._IN_CSS_EMIT))
                           or (name == "JavaScript" and (currState & self._IN_JS_EMIT)))
                      and "\n" not in currText):
                    pass  # emit nothing, including white space
                elif TPLInfo and name == TPLInfo[0] and name in self._take_all_languages:
                    bytesByLang[name] = currText
                else:
                    # All other mismatches: blank out the text.
                    bytesByLang.addWhiteSpace(name, squelchedText)
            if TPLInfo and origLangName == TPLInfo[0] and TPLInfo[2].search(currText):
                currState &= ~self._IN_SSL
            prevText = currText
            currLineNum += numNewLinesInCurrText
        self._closeOpenBlocks(currState, bytesByLang, currLineNum)

        bytesByLang.finish()
        textByLang = {name: "".join(parts) for name, parts in bytesByLang.items()}
        lintResultsByLangName = {}
        for langName, textSubset in textByLang.items():
            if not textSubset.strip():
                continue  # Don't bother linting empty documents.
            if startCheck and langName in startCheck:
                startPtn, insertion = startCheck[langName]
                if not startPtn.match(textSubset):
                    textSubset = insertion + textSubset
            if langName.startswith("HTML") and not textSubset.startswith('<?xml '):
                m = _doctype_re.match(textSubset)
                if m:
                    langName = "HTML5" if not m.group(1) else "HTML"
                elif langName == "HTML" and self.lang == "HTML5":
                    langName = "HTML5"
                elif doc_language not in ("HTML", "HTML5"):
                    if "HTML 5" in (request.prefs.get("defaultHTMLDecl") or ""):
                        langName = "HTML5"
            linter = self._linter_for(langName)
            if linter is None:
                continue
            newLintResults = linter(SubRequest(request, textSubset, langName))
            if newLintResults:
                newLintResults = list(newLintResults)
                if langName in ("CSS", "JavaScript"):
                    newLintResults = self._filter_guessed_emitted_hits(newLintResults)
                lintResultsByLangName.setdefault(langName, []).extend(newLintResults)
        if not lintResultsByLangName:
            return LintResults()
        final = LintResults()
        tag = len(textByLang) > 1
        for langName, results in lintResultsByLangName.items():
            mLangName = self._getMappedName(langName)
            for result in results:
                if tag:
                    result.description = mLangName + ": " + result.description
                final.add(result)
        return self._check_emitted_code_lines(final, text)

    def _closeOpenBlocks(self, currState, bytesByLang, currLineNum):
        if currState & self._IN_CSS_ATTR:
            bytesByLang.replace_ending_white_space("CSS", "}", currLineNum)
            self._emittedCodeLineNumbers.add(currLineNum)
            currState &= ~self._IN_CSS_ATTR
        elif currState & self._IN_JS_FUNCTION_DEF:
            bytesByLang.replace_ending_white_space("JavaScript", "}", currLineNum)
            self._emittedCodeLineNumbers.add(currLineNum)
            currState &= ~self._IN_JS_FUNCTION_DEF
        elif currState & self._IN_JS_FUNCTION_DEF_INVOCN:
            bytesByLang.replace_ending_white_space("JavaScript", "})();", currLineNum)
            self._emittedCodeLineNumbers.add(currLineNum)
            currState &= ~self._IN_JS_FUNCTION_DEF_INVOCN
        return currState

    def _filter_guessed_emitted_hits(self, results):
        """No CSS/JS results on lines where template code is mixed in."""
        if not self._multiLanguageLineNumbers:
            return results
        return [r for r in results
                if r.line_start != r.line_end or r.line_start not in self._multiLanguageLineNumbers]

    def _check_emitted_code_lines(self, results, text):
        """A result on a line where code was inserted covers the line."""
        if not self._emittedCodeLineNumbers:
            return results
        lines = text.splitlines()
        for result in results:
            if result.line_start == result.line_end and result.line_start in self._emittedCodeLineNumbers:
                if 0 < result.line_start <= len(lines):
                    result.column_end = len(lines[result.line_start - 1]) + 1
                    result.column_start = 1
        return results


# ---- Terminal linters for the markup

_xhtml_doctype_re = re.compile(
    r'(?:<\?xml[^>]*>)?<!doctype\b[^>]*?(?://W3C//DTD XHTML|/xhtml\d*\.dtd)[^>]*>', re.DOTALL | re.IGNORECASE)
_tidy_result_re = re.compile(r"^line\s(?P<line>\d+)\scolumn\s(?P<column>\d+)\s-\s(?P<desc>.*)$")
HTML5_TIDY_ARGV_ADDITIONS = [
    "--new-blocklevel-tags",
    "section,header,footer,hgroup,main,nav,dialog,datalist,details,figcaption,figure,meter,output,progress",
    "--new-pre-tags", "article,aside,summary,mark",
    "--new-inline-tags", "video,audio,canvas,source,embed,ruby,rt,rp,keygen,menu,command,time",
]


PERL_LINT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                             "src", "lint", "perl")
PERL_HTML_LINTERS = {  # pref -> (wrapper, Perl module)
    "lintHTML_CheckWith_Perl_HTML_Lint": ("htmllint.pl", "HTML::Lint"),
    "lintHTML_CheckWith_Perl_HTML_Tidy": ("htmltidy.pl", "HTML::Tidy"),
}
_perl_html_tidy_re = re.compile(r"^input\s+\((?P<line>\d+):(?P<column>\d+)\)\s+"
                                r"(?P<status>Warning|Info|Error):\s*(?P<desc>.*)$")
_perl_html_lint_re = re.compile(r"^\s+\((?P<line>\d+):(?P<column>\d+)\)\s+(?P<desc>.*)$")
_perl_modules = {}  # (perl, module) -> bool


def perl_has_module(prefs, module):
    """koIPerlInfoEx.haveModules for one module (cached per perl)."""
    from qtedit import linters
    perl = linters._executable(prefs, "perlDefaultInterpreter", "perl")
    if not perl:
        return False
    key = (perl, module)
    if key not in _perl_modules:
        code, _out, _err = linters._run([perl, f"-M{module}", "-e", "1"], env=linters._user_env(prefs))
        _perl_modules[key] = code == 0
    return _perl_modules[key]


def lint_perl_html(request, pref):
    """_invokePerlLinter: the wrapper script under perl, its messages on
    their whole line (Info ones dropped; HTML::Tidy's Error ones errors)."""
    from qtedit import linters
    prefs = request.prefs
    text = request.text
    if not text or not prefs.get(pref):
        return []
    wrapper, _module = PERL_HTML_LINTERS[pref]
    perl = linters._executable(prefs, "perlDefaultInterpreter", "perl")
    if not perl:
        return []
    _code, out, _err = linters._run([perl, os.path.join(PERL_LINT_DIR, wrapper)], cwd=request.cwd,
                                    env=linters._user_env(prefs), stdin=text)
    tidy = wrapper == "htmltidy.pl"
    datalines = text.splitlines()
    results = LintResults()
    for line in out.splitlines():
        m = (_perl_html_tidy_re if tidy else _perl_html_lint_re).match(line)
        if not m or not datalines:
            continue
        status = m.group("status") if tidy else None
        if status == "Info":
            continue  # these are rarely useful
        # A message on an empty line (or past the end) goes to the last
        # non-empty line before it, as Komodo meant to (its index
        # arithmetic was one line off).
        index = min(max(int(m.group("line")), 1), len(datalines)) - 1
        while index > 0 and not datalines[index]:
            index -= 1
        results.add(LintResult(m.group("desc"), SEV_ERROR if status == "Error" else SEV_WARNING,
                               index + 1, 1, index + 1, len(datalines[index]) + 1))
    return results


def tidy_executable(prefs):
    from qtedit import linters
    return linters._executable(prefs, None, "tidy")


def lint_tidy(request, html5=False):
    """CommonTidyLinter (KoHTMLTidyLinter, KoHTML5TidyLinter): HTML Tidy's
    errors (and, with tidy_errorlevel, its warnings), lintHTMLTidy."""
    from qtedit import linters
    prefs = request.prefs
    if not prefs.get("lintHTMLTidy", True):
        return []
    tidy = tidy_executable(prefs)
    if not tidy:
        return []
    text = request.text
    doc_language = getattr(request, "parent_language", request.language)
    allow_warnings = (doc_language in ("HTML", "HTML5", "XML", "AngularJS")
                      or _doctype_re.match(text) or text.startswith("<?xml "))
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    datalines = text.split("\n")
    config = prefs.get("tidy_configpath") or ""
    if config and not os.path.exists(config):
        config = ""
    error_level = prefs.get("tidy_errorlevel") or "errors"
    if error_level != "errors" and not allow_warnings:
        error_level = "errors"
    accessibility = str(prefs.get("tidy_accessibility") or "0")
    argv = [tidy, "-errors", "-quiet", "-utf8", "--show-errors", "100"]
    if html5:
        argv += HTML5_TIDY_ARGV_ADDITIONS
    if doc_language == "HTML" and _xhtml_doctype_re.match(text):
        argv.append("-xml")
    if allow_warnings and accessibility != "0":
        argv += ["-access", accessibility]
    if allow_warnings and config:
        argv += ["-config", config]
    with linters._TempFile(text, ".html") as path:
        _code, _out, err = linters._run(argv + [path], cwd=request.cwd, env=linters._user_env(prefs))
    lines = [line for line in err.splitlines() if line.startswith("line ")]
    if html5:
        lines = [line for line in lines if "is not approved by W3C" not in line]
    results = LintResults()
    for line in lines:
        m = _tidy_result_re.search(line)
        if not m:
            continue
        line_start, column_start = int(m.group("line")), int(m.group("column"))
        description = m.group("desc")
        if description.startswith("Error:"):
            severity = SEV_ERROR
        elif description.startswith("Warning:") or description.startswith("Access:"):
            if error_level == "errors":
                continue
            severity = SEV_WARNING
        elif description.startswith("Info:"):
            continue
        else:
            severity = SEV_ERROR
        # The end of the result: the '>' closing the tag.
        i = line_start
        column_end = -1
        while i < len(datalines):
            if i == line_start:
                cur, offset = datalines[i - 1][column_start:], column_start
            else:
                cur, offset = datalines[i - 1], 0
            end = cur.find(">")
            if end != -1:
                column_end = end + offset + 2
                break
            i += 1
        if column_end == -1:
            column_end = len(datalines[min(i, len(datalines)) - 1]) + 1
        line_end = i
        if line_start == line_end and column_end <= column_start:
            # Move back to the first non-blank line.
            while line_start > 0 and not datalines[line_start - 1]:
                line_start -= 1
            line_start = max(line_start, 1)
            line_end = line_start
            column_start = 1
            column_end = len(datalines[line_start - 1]) + 1
        results.add(LintResult(description, severity, line_start, column_start, line_end, column_end))
    return results


def lint_html5lib(request):
    """KoHTML5_html5libLinter (lintHTML5Lib, off by default): html5lib's
    parse errors, when the html5lib package is installed."""
    if not request.prefs.get("lintHTML5Lib", False):
        return []
    try:
        import html5lib
        from html5lib.constants import E as messages
    except ImportError:
        return []
    parser = html5lib.HTMLParser()
    parser.parse(request.text)
    lines = request.text.splitlines()
    results = LintResults()
    for (line, column), code, data in parser.errors:
        try:
            description = messages.get(code, code) % data
        except (TypeError, KeyError, ValueError):
            description = code
        line = max(1, min(line, len(lines) or 1))
        results.add(LintResult(description, SEV_WARNING, line, column + 1, line, column + 2))
    return results


def _terminal_html_linter(html5):
    """The terminal linters of HTML (Tidy) or HTML5 (Tidy and html5lib),
    merged as _Common_HTMLAggregator.lint_with_text did."""
    def lint(request):
        final = []
        runs = [lambda r: lint_tidy(r, html5=html5)]
        if html5:
            runs.append(lint_html5lib)
        else:
            runs += [lambda r, p=pref: lint_perl_html(r, p) for pref in PERL_HTML_LINTERS]
        for run in runs:
            found = list(run(request) or [])
            if found:
                if len(found) > len(final):
                    final, found = found, final
                final.extend(found)
        return final
    return lint


def sub_linter(language):
    """The linter for a sub-language's text in the aggregator."""
    from qtedit import linters, template_lint
    if language in template_lint.TEXT_LINTERS:
        return template_lint.TEXT_LINTERS[language]
    if language == "HTML":
        return _terminal_html_linter(False)
    if language == "HTML5":
        return _terminal_html_linter(True)
    if language in ("XML", "XUL", "XBL", "XSLT"):
        return linters.lint_xml
    return linters.linter_for(language)


def lint_html(request):
    """KoHTMLCompileLinter / KoHTML5CompileLinter."""
    lang = "HTML5" if request.language == "HTML5" else "HTML"
    return HTMLAggregator(lang, sub_linter).lint(request)

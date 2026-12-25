"""The refactoring language services: koPythonRefactoringLangSvc.py,
koJavaScriptRefactoringLanguageService.py, koPHPRefactoringLangSvc.py,
koPerlRefactoringLangSvc.py, koRubyRefactoringLanguageService.py,
koTclRefactoringLanguageService.py and koMiscRefactoringLanguageService.py.

Komodo's services read the styles of Scintilla's own lexers (SCE_P_*,
SCE_C_*, ...); here they read qtedit's common styles, which its lexing
gives the same tokens (identifiers, operators, keywords, variables), and
for PHP the UDL style numbers Komodo used too.

Fixed against Komodo: Python's and Ruby's "x += 1" read x as well as
setting it (as JavaScript's did), a one-line selection gets the checks
too, a name at a section's start isn't taken for an attribute, a new Python method goes above its neighbour's
decorators, the Python block checks skip empty lines as meant
(isEmptyLine never found one), PHP's and Ruby's search terms have their
look-behinds ("(?=<" was meant as "(?<="), Python's acceptHit reads the
whole file, finds methods after their def and class variables by the
target's name, Perl's
refN_ names are integers.
"""
import random
import re

from qtedit.refactoring import (
    DEFINED_AFTER_SELECTION, DEFINED_BEFORE_SELECTION, DEFINED_IN_SELECTION, NUM_USAGE_BITS,
    STYLE_IDENTIFIERS, STYLE_KEYWORDS, STYLE_OPERATORS, STYLE_VARIABLES, USED_AFTER_SELECTION,
    USED_AS_PARAMETER_NAME, USED_BEFORE_SELECTION, USED_IN_SELECTION, LanguageService, RefactoringError,
    border_end, border_start, get_line, make_variable, position_from_line, split_lines,
)

# SilverCity ScintillaConstants SCE_UDL_SSL_*
SCE_UDL_SSL_DEFAULT = 31
SCE_UDL_SSL_WORD = 44
SCE_UDL_SSL_OPERATOR = 46
SCE_UDL_SSL_VARIABLE = 48


def _flag(start_pos, sel_start, sel_end, before, inside, after):
    if start_pos < sel_start:
        return before
    if start_pos < sel_end:
        return inside
    return after


def _defined(start_pos, sel_start, sel_end):
    return _flag(start_pos, sel_start, sel_end,
                 DEFINED_BEFORE_SELECTION, DEFINED_IN_SELECTION, DEFINED_AFTER_SELECTION)


def _used(start_pos, sel_start, sel_end):
    return _flag(start_pos, sel_start, sel_end,
                 USED_BEFORE_SELECTION, USED_IN_SELECTION, USED_AFTER_SELECTION)


def _adjusted(start_pos, sel_start, sel_end):
    return _defined(start_pos, sel_start, sel_end) | _used(start_pos, sel_start, sel_end)


class _Section:
    """findAllHits' view of the lines it scans."""

    def __init__(self, service, scimoz, start_line, end_line):
        self.start_pos = scimoz.positionFromLine(start_line)
        end_pos = position_from_line(scimoz, end_line)
        self.bytes = service.bytes[self.start_pos:end_pos]
        self.styles = service.styles[self.start_pos:end_pos]
        self.sel_start = service.selectionStart - self.start_pos
        self.sel_end = service.selectionEnd - self.start_pos

    def skip(self, delta):
        self.start_pos += delta
        self.bytes = self.bytes[delta:]
        self.styles = self.styles[delta:]
        self.sel_start -= delta
        self.sel_end -= delta

    def first_use(self, start_pos):
        return (self.start_pos + start_pos) << NUM_USAGE_BITS


def _words_in(sel_bytes, sel_styles, identifier, operator, dots, strip_re):
    """The identifiers of the selection that aren't attributes."""
    kept = "".join(b if s == identifier or (s == operator and b in dots) else " "
                   for b, s in zip(sel_bytes, sel_styles))
    kept = strip_re.sub("", kept)
    return set(x for x in re.split(r"\s+", kept) if x)


# -- Python ------------------------------------------------------------------

_PY_OPERATOR = STYLE_OPERATORS
_PY_IDENTIFIER = STYLE_IDENTIFIERS
_PY_WORD = STYLE_KEYWORDS
_py_assignment_follows = re.compile(r"\s*(?:,[,\s\w]*)?=(?!=)")
# Komodo took "x += 1" for a definition only; it reads x as well.
_py_adjustment_follows = re.compile(r"\s*(?:\*\*|//|>>|<<|[\+\-\/\*\%\|\&\^@])=")
_FOLD_FLAGS = 0x400 | 0x1000 | 0x2000  # SC_FOLDLEVELBASE | WHITEFLAG | HEADERFLAG


def _get_level(scimoz, line_num):
    return scimoz.getFoldLevel(line_num) & ~_FOLD_FLAGS


class PythonService(LanguageService):
    language_name = "Python"
    attribute_delimiters = ((".", STYLE_OPERATORS),)
    supports_refactoring = True

    def check_structure(self, scimoz, selection_start, selection_end):
        """checkStructure: the selection takes whole blocks, and
        returns, breaks and continues only inside a def or while it
        takes too."""
        self.lineStart = scimoz.lineFromPosition(selection_start)
        self.lineEnd = scimoz.lineFromPosition(selection_end)
        # Komodo checked nothing at all for one line; its keywords count.
        if self.lineStart != self.lineEnd:
            self._check_lines(scimoz, selection_start, selection_end)
        self._check_keywords(scimoz, selection_start, selection_end)
        return True

    def _check_lines(self, scimoz, selection_start, selection_end):
        lines = split_lines(self.bytes)

        def is_empty_line(line_num):
            if line_num >= len(lines):
                return False
            return self.is_empty_re.match(lines[line_num])

        left = lines[self.lineStart][:selection_start - scimoz.positionFromLine(self.lineStart)]
        if not self.is_empty_re.match(left):
            raise RefactoringError("significant text to left of selection")
        right = lines[self.lineEnd][selection_end - scimoz.positionFromLine(self.lineEnd):]
        if not self.is_empty_re.match(right):
            raise RefactoringError("significant text to right of selection")
        for i in range(self.lineStart, self.lineEnd + 1):
            if not is_empty_line(i):
                line_start_actual = i
                break
        else:
            raise RefactoringError("no code lines in this block")

        header_level = _get_level(scimoz, line_start_actual)
        num_lines = scimoz.lineCount
        if header_level > 0:
            for i in range(line_start_actual + 1, self.lineEnd + 1):
                if is_empty_line(i):
                    continue
                if _get_level(scimoz, i) < header_level:
                    raise RefactoringError("Block starts with a child of a later parent line")
            for i in range(self.lineEnd + 1, num_lines):
                if is_empty_line(i):
                    continue
                level = _get_level(scimoz, i)
                if level <= header_level:
                    break
                raise RefactoringError("Block does not contain all children of line %d"
                                       % (line_start_actual + 1,))

    def _check_keywords(self, scimoz, selection_start, selection_end):
        lines = split_lines(self.bytes)
        num_lines = scimoz.lineCount
        first_word_re = re.compile(r"^\s*(\w+)")

        def is_empty_line(line_num):
            return line_num < len(lines) and self.is_empty_re.match(lines[line_num])

        reduced_bytes = self.bytes[selection_start:selection_end]
        reduced_styles = self.styles[selection_start:selection_end]
        for m in re.finditer(r"\b(?:def|class|return|break|continue)\b", reduced_bytes):
            start_pos, end_pos = m.span()
            matched_word = m.group(0)
            if not self.is_keyword(reduced_styles, start_pos, end_pos, _PY_WORD):
                continue
            if matched_word in ("def", "class"):
                raise RefactoringError("Can't extract lines containing %s" % matched_word)
            containing = "def" if matched_word == "return" else "while"
            for m2 in re.finditer(r"\b" + containing + r"\b", reduced_bytes[:start_pos]):
                if self.is_keyword(reduced_styles, m2.start(), m2.end(), _PY_WORD):
                    break
            else:
                raise RefactoringError("Found a %s not contained in a %s" % (matched_word, containing))

        top_lines = []
        top_keywords = ("try", "for", "while", "if")
        continuation_keywords = ("except", "finally", "else", "elif")
        for m in re.finditer(r"\b(?:" + "|".join(top_keywords + continuation_keywords) + r")\b",
                             reduced_bytes):
            start_pos, end_pos = m.span()
            if not self.is_keyword(reduced_styles, start_pos, end_pos, _PY_WORD):
                continue
            line_num = scimoz.lineFromPosition(selection_start + start_pos)
            top_lines.append((line_num, _get_level(scimoz, line_num), m.group(0)))
        if top_lines:
            if top_lines[0][2] not in top_keywords:
                raise RefactoringError("multi-part block cut off at top")
            last_line_num, last_level, last_word = top_lines[-1]
            if last_word == "try":
                raise RefactoringError("try/except/finally block cut off at bottom")
            for line_num in range(last_line_num + 1, num_lines):
                if is_empty_line(line_num):
                    continue
                level = _get_level(scimoz, line_num)
                if level < last_level:
                    break
                if level > last_level:
                    continue
                m = first_word_re.match(lines[line_num])
                word = m.group(1) if m else ""
                if word in continuation_keywords:
                    raise RefactoringError("%s-block continued with %s after the selection" % (last_word, word))
                break

    def find_all_hits(self, words, section_start_line, section_end_line, scimoz):
        sec = _Section(self, scimoz, section_start_line, section_end_line)
        last_dot_pos = -2  # Komodo's -1 took a name at the section's start for an attribute
        paren_nesting = 0
        word_usage = {}

        m = re.compile(r"\s*(def\s+\w+\s*\()(.*?)\):", re.DOTALL).match(sec.bytes)
        if m:
            paren_count = 0
            in_expn = False
            def_offset = len(m.group(1))
            for m2 in re.finditer(r"(?:[\(\)\[\]\{\},=]|\w+)", m.group(2)):
                mw = m2.group(0)
                if mw in "([{":
                    paren_count += 1
                elif mw in "}])":
                    if paren_count > 0:
                        paren_count -= 1
                elif mw == "=":
                    if paren_count == 0:
                        in_expn = True
                elif mw == ",":
                    if paren_count == 0:
                        in_expn = False
                elif paren_count == 0 and not in_expn and mw in words:
                    word_usage[mw] = (((def_offset + sec.start_pos + m2.start()) << NUM_USAGE_BITS)
                                      | DEFINED_BEFORE_SELECTION)
            sec.skip(m.end())

        ptn = r"\b(?:" + "|".join(re.escape(word) for word in words) + r")\b|[\.\(\)]"
        for m in re.finditer(ptn, sec.bytes):
            start_pos, end_pos = m.span()
            matched_word = m.group(0)
            if matched_word == ".":
                if sec.styles[start_pos] == _PY_OPERATOR:
                    last_dot_pos = start_pos
                continue
            if matched_word == "(":
                if sec.styles[start_pos] == _PY_OPERATOR:
                    paren_nesting += 1
                continue
            if matched_word == ")":
                if sec.styles[start_pos] == _PY_OPERATOR and paren_nesting > 0:
                    paren_nesting -= 1
                continue
            if matched_word not in word_usage:
                word_usage[matched_word] = sec.first_use(start_pos)
            if start_pos == last_dot_pos + 1:
                continue
            if not self.is_token_type(_PY_IDENTIFIER, sec.styles[start_pos:end_pos]):
                continue
            if _py_assignment_follows.match(sec.bytes, end_pos):
                if paren_nesting > 0:
                    flag = USED_AS_PARAMETER_NAME
                else:
                    flag = _defined(start_pos, sec.sel_start, sec.sel_end)
            elif _py_adjustment_follows.match(sec.bytes, end_pos):
                flag = _adjusted(start_pos, sec.sel_start, sec.sel_end)
            else:
                flag = _used(start_pos, sec.sel_start, sec.sel_end)
            word_usage[matched_word] |= flag
        for m in re.finditer(r"^\s+\bfor\s+\(?([\w,\s\\]+)\)?\s*in\b", sec.bytes, re.MULTILINE):
            for w in [w for w in re.split(r"[,\s]+", m.group(1)) if w]:
                if w in words:
                    word_usage[w] = word_usage.get(w, sec.first_use(m.start())) | _defined(
                        m.start(), sec.sel_start, sec.sel_end)
        return [make_variable(word, flags) for word, flags in sorted(word_usage.items())]

    def categorize_variables(self, scimoz, editor, selection_start, selection_end):
        self.load(editor, selection_start, selection_end)
        self.check_structure(scimoz, selection_start, selection_end)
        return _words_in(self.bytes[selection_start:selection_end], self.styles[selection_start:selection_end],
                         _PY_IDENTIFIER, _PY_OPERATOR, ".", re.compile(r"\.\w+"))

    _has_self_re = re.compile(r"^(\s*)def\s+\w+\s*\(\s*(\w*)")

    def extract_method_aux(self, scimoz, selection_start, selection_end, section_line_start, target_name,
                           in_vars, out_vars, first_use_out_vars=None):
        line_start = scimoz.lineFromPosition(selection_start)
        line_end = scimoz.lineFromPosition(selection_end)
        line_start_pos = scimoz.positionFromLine(line_start)
        line_end_pos = position_from_line(scimoz, line_end + 1)
        block_to_move = scimoz.getTextRange(line_start_pos, line_end_pos)

        current_header = get_line(scimoz, section_line_start)
        header_match = self._has_self_re.match(current_header)
        if not header_match:
            leading_ws_target = self._leading_ws_re.match(block_to_move).group(1)
            in_class_method = False
            at_top_level = True
        else:
            leading_ws_target = header_match.group(1)
            in_class_method = header_match.group(2) == "self"
            at_top_level = False
        # A top-level block goes in at the left margin.
        if at_top_level:
            leading_ws_target = ""

        target_lines = block_to_move.splitlines(True)
        eol_match = self._eol_re.search(current_header) or self._eol_re.search(block_to_move)
        eol = eol_match.group(1) if eol_match else "\n"
        if in_class_method:
            self_arg, recipient = "self", "self."
            in_vars_comma = ", " if in_vars else ""
        else:
            self_arg = in_vars_comma = recipient = ""
        target_header = "%sdef %s(%s%s%s):%s" % (leading_ws_target, target_name, self_arg, in_vars_comma,
                                                 ", ".join(in_vars), eol)
        leading_ws_orig = None
        for line in target_lines:
            m = re.match(r"(\s*)(\S)", line)
            if m:
                leading_ws_orig = m.group(1)
                if m.group(2) != "#":
                    break
        if leading_ws_orig is None:
            raise RefactoringError("Failed to find leading white-space in %r" % block_to_move)

        extra_indent = " " * 4
        inner_ws_target = leading_ws_target + extra_indent
        post_lws_posn = len(leading_ws_orig)
        chopped = []
        for line_text in target_lines:
            if not line_text.startswith(leading_ws_orig) and not self.is_empty_re.match(line_text):
                chopped.append(line_text)
            else:
                chopped.append(inner_ws_target + line_text[:post_lws_posn].lstrip() + line_text[post_lws_posn:])
        if chopped and not chopped[-1].endswith(("\n", "\r")):
            chopped[-1] += eol

        method_call = "%s%s(%s)" % (recipient, target_name, ", ".join(in_vars))
        if out_vars:
            trailing_line = "%sreturn %s%s" % (inner_ws_target, ", ".join(out_vars), eol)
            calling_line = ", ".join(out_vars) + " = " + method_call
        else:
            trailing_line = ""
            calling_line = method_call
        calling_line = leading_ws_orig + calling_line + eol

        new_block = target_header + "".join(chopped) + trailing_line + eol
        if section_line_start == 0 and at_top_level:
            for candidate in range(line_start, 0, -1):
                if not self._leading_required_ws_re.match(get_line(scimoz, candidate)):
                    section_line_start = candidate
                    break
        else:
            # Komodo put the new method between a method and its decorators.
            while section_line_start > 0 and get_line(scimoz, section_line_start - 1).strip().startswith("@"):
                section_line_start -= 1
        new_block_target_pos = scimoz.positionFromLine(section_line_start)
        return self.finish_extracting_method(scimoz, line_start_pos, line_end_pos, new_block, calling_line,
                                             new_block_target_pos)

    def accept_hit(self, target_name, context, column_no, path, line_no, symbol_type, in_definition_context):
        before_text = context[:column_no]
        after_text = context[column_no:]
        name = re.escape(target_name)
        # Komodo wanted a word before the dot, missing "f().name" and "a[0].name".
        if re.search(r"[\w\)\]]\.$", before_text) and re.match(r"%s\b" % name, after_text):
            return True
        if symbol_type and in_definition_context:
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    lines = f.readlines()
            except OSError:
                lines = []
            open_ws_in_class = None
            for i in range(min(line_no, len(lines)) - 1, -1, -1):
                m = re.match(r"(\s*)class\b", lines[i])
                if m:
                    for j in range(i + 1, min(line_no + 1, len(lines))):
                        m = re.match(r"(\s*)[^\s#]", lines[j])
                        if m:
                            open_ws_in_class = m.group(1)
                            break
                    break
            if open_ws_in_class is not None:
                if symbol_type == "function":
                    # Komodo left out the "def" a method's line starts with.
                    if re.match(r"%s(?:async\s+)?(?:def\s+)?%s\b" % (re.escape(open_ws_in_class), name), context):
                        return True
                elif symbol_type == "variable":
                    m = re.match(r"(\s+)(?:.*?,\s*)?$", before_text)
                    if m and m.group(1) == open_ws_in_class:
                        if re.match(r"%s\b(?:,.*)*\s*=[^=]" % name, after_text):
                            return True
        if re.search(r"(?:^|\(|,)[ \t]*$", before_text) and re.match(r"%s\b\s*=" % name, after_text):
            return True
        return False


class Python3Service(PythonService):
    language_name = "Python3"


# -- JavaScript --------------------------------------------------------------

_C_OPERATOR = STYLE_OPERATORS
_C_IDENTIFIER = STYLE_IDENTIFIERS
_C_WORD = STYLE_KEYWORDS
_js_assignment_follows = re.compile(r"(?:[,\s\w]*\])?\s*=(?!=)")
_js_adjustment_follows = re.compile(r"\s*[\+\-\/\*\%\|\&\^\.]=")


class JavaScriptService(LanguageService):
    language_name = "JavaScript"
    attribute_delimiters = ((".", STYLE_OPERATORS),)
    supports_refactoring = True

    _kwds_of_interest = ["function", "while", "for", "do", "return", "switch", "break", "continue"]
    _open_brace_re = re.compile(r"(.*?)\{", re.DOTALL)
    _kwds_re = re.compile(r"\b(?:" + "|".join(_kwds_of_interest) + r"\b)")

    def _brace_follows(self, reduced_bytes, end_pos):
        m = self._open_brace_re.match(reduced_bytes, end_pos)
        if not m:
            return False
        return not self._kwds_re.search(m.group(1))

    def check_structure(self, scimoz, selection_start, selection_end):
        """Braces balance, and break, continue and return only inside
        the loop, switch or function they belong to."""
        self.lineStart = scimoz.lineFromPosition(selection_start)
        self.lineEnd = scimoz.lineFromPosition(selection_end)
        reduced_bytes = self.bytes[selection_start:selection_end]
        reduced_styles = self.styles[selection_start:selection_end]
        looper_stack = [{"type": "none", "count": 0}]
        for m in re.finditer(r"(?:\b(?:" + "|".join(self._kwds_of_interest) + r")\b|[\{\}])", reduced_bytes):
            start_pos, end_pos = m.span()
            matched_word = m.group(0)
            top = looper_stack[-1]
            if reduced_styles[start_pos] == _C_OPERATOR:
                if matched_word == "{":
                    top["count"] += 1
                elif matched_word == "}":
                    top["count"] -= 1
                    if top["count"] < 0:
                        raise RefactoringError("Selection not fully contained within a block")
                    if top["count"] == 0 and top["type"] not in ("do", "none"):
                        looper_stack.pop()
            elif self.is_token_type(_C_WORD, reduced_styles[start_pos:end_pos]):
                if matched_word == "while":
                    if top["type"] == "do" and top["count"] == 0:
                        looper_stack.pop()
                    elif self._brace_follows(reduced_bytes, end_pos):
                        looper_stack.append({"type": matched_word, "count": 0})
                elif matched_word in ("function", "for", "do", "switch") and self._brace_follows(reduced_bytes,
                                                                                                 end_pos):
                    looper_stack.append({"type": matched_word, "count": 0})
                elif matched_word in ("break", "continue"):
                    if not ((top["type"] == "switch" and matched_word == "break")
                            or top["type"] in ("while", "for", "do")):
                        raise RefactoringError("%s in selection not contained in a loop" % matched_word)
                elif matched_word == "return" and top["type"] != "function":
                    raise RefactoringError("return in selection not contained in a function")
        if len(looper_stack) > 1 or looper_stack[0]["count"] > 0:
            raise RefactoringError("block ends in middle of brace block")
        return True

    def categorize_variables(self, scimoz, editor, selection_start, selection_end):
        self.load(editor, selection_start, selection_end)
        self.check_structure(scimoz, selection_start, selection_end)
        words = _words_in(self.bytes[selection_start:selection_end], self.styles[selection_start:selection_end],
                          _C_IDENTIFIER, _C_OPERATOR, ".", re.compile(r"\.[\$\w]+"))
        if not words:
            raise RefactoringError("categorize variables: no words matched")
        return words

    _fn_start_re = re.compile(r"(\s*)((?:.*?[\$\w]\s*[:=]\s*)?)function(\s*(?:[\$\w]+\s*)?\()")

    def extract_method_aux(self, scimoz, selection_start, selection_end, section_line_start, target_name,
                           in_vars, out_vars, first_use_out_vars=None):
        leading_ws = self._get_leading_white_space(scimoz, selection_start)
        block_to_move = scimoz.getTextRange(selection_start, selection_end)
        current_header = get_line(scimoz, section_line_start)
        header_match = self._fn_start_re.match(current_header)
        if not header_match:
            leading_ws_target = self._leading_ws_re.match(block_to_move).group(1)
            middle_part = trailing_part = ""
        else:
            leading_ws_target = header_match.group(1)
            middle_part = header_match.group(2)
            trailing_part = header_match.group(3)
        target_lines = block_to_move.splitlines(True)
        eol_match = self._eol_re.search(current_header) or self._eol_re.search(block_to_move)
        eol = eol_match.group(1) if eol_match else "\n"

        target_parts = [leading_ws_target]
        recipient = ""
        operator_part = None
        if not middle_part:
            target_parts += ["function ", target_name]
        else:
            pre_part, operator_part, post_part = re.match(r"(.*?)([:=])(.*)", middle_part).groups()
            m = re.match(r"(.+?)((?:\.[\$\w]+)?)(\s*)\Z", pre_part)
            if not m:
                raise RefactoringError("Couldn't match header start in " + pre_part)
            if m.group(2):
                recipient = "this."
                target_parts += [m.group(1), "."]
            elif operator_part == ":":
                recipient = "this."
            target_parts += [target_name, m.group(3), operator_part, post_part, "function"]
            m = re.match(r"(\s*)([\$\w]+)(\s*)\(", trailing_part)
            if m:
                target_parts.append(m.group(1))
                if m.group(2):
                    target_parts.append(target_name)
                target_parts.append(m.group(3))
        target_parts += ["(", ", ".join(in_vars), ") {", eol]
        target_header = "".join(target_parts)

        indent = scimoz.indent or scimoz.tabWidth
        inner_ws_target = leading_ws_target + " " * indent
        chopped = []
        post_lws_posn = len(leading_ws)
        for line_no, line_text in enumerate(target_lines):
            if leading_ws and not line_text.startswith(leading_ws) and not self.is_empty_re.match(line_text):
                raise RefactoringError("can't find %r at start of line %d %r" % (leading_ws, line_no, line_text))
            chopped.append(inner_ws_target + line_text[post_lws_posn:])

        method_call = "%s%s(%s)" % (recipient, target_name, ", ".join(in_vars))
        if out_vars:
            if len(out_vars) == 1:
                trailing_parts = [inner_ws_target, "return ", out_vars[0], ";", eol]
                calling_line = "%s = %s;" % (out_vars[0], method_call)
            else:
                trailing_parts = [inner_ws_target, "return [", ", ".join(out_vars), "];", eol]
                calling_line = "[%s] = %s;" % (", ".join(out_vars), method_call)
            redeclare = {"let": [], "var": []}
            for out_var in out_vars:
                m = re.search(r"\b(let|var)\s*[^;]*[^\w\$;]" + re.escape(out_var) + r"(?![\w\$])", block_to_move)
                if m:
                    redeclare[m.group(1)].append(out_var)
            calling_lines = []
            for keyword in ("let", "var"):
                if redeclare[keyword]:
                    calling_lines.append(keyword + " " + ", ".join(redeclare[keyword]) + ";")
            if calling_lines:
                calling_lines.append(calling_line)
                calling_line = leading_ws + (eol + leading_ws).join(calling_lines)
            else:
                calling_line = leading_ws + calling_line
        else:
            trailing_parts = []
            calling_line = leading_ws + method_call + ";"
        trailing_parts += [leading_ws_target, "}"]
        if operator_part == ":":
            trailing_parts.append(",")
        trailing_parts.append(eol)
        if re.search(r"\n\s*\Z", block_to_move):
            calling_line += eol
        new_block = target_header + "".join(chopped) + eol + "".join(trailing_parts) + eol
        new_block_target_pos = scimoz.positionFromLine(section_line_start)
        return self.finish_extracting_method(scimoz, selection_start, selection_end, new_block, calling_line,
                                             new_block_target_pos)

    def find_all_hits(self, words, section_start_line, section_end_line, scimoz):
        sec = _Section(self, scimoz, section_start_line, section_end_line)
        word_usage = {}
        m = re.compile(r"(.*?function\s*(?:[\$\w]+\s*)?\()(.*?)\)\s*\{", re.DOTALL).search(sec.bytes)
        if m:
            def_offset = len(m.group(1))
            for m2 in re.finditer(r"([\$\w]+)", m.group(2)):
                if m2.group(0) in words:
                    word_usage[m2.group(0)] = (((def_offset + sec.start_pos + m2.start()) << NUM_USAGE_BITS)
                                               | DEFINED_BEFORE_SELECTION)
            sec.skip(len(m.group(0)))
        ptn = r"(?<![\w\$])(?:" + "|".join(re.escape(word) for word in words) + r")(?:$|(?=[^\w\$]))"
        for m in re.finditer(ptn, sec.bytes):
            start_pos, end_pos = m.span()
            matched_word = m.group(0)
            if not self.is_token_type(_C_IDENTIFIER, sec.styles[start_pos:end_pos]):
                continue
            if matched_word not in word_usage:
                word_usage[matched_word] = sec.first_use(start_pos)
            if _js_assignment_follows.match(sec.bytes, end_pos):
                flag = _defined(start_pos, sec.sel_start, sec.sel_end)
            elif _js_adjustment_follows.match(sec.bytes, end_pos):
                flag = _adjusted(start_pos, sec.sel_start, sec.sel_end)
            else:
                flag = _used(start_pos, sec.sel_start, sec.sel_end)
            word_usage[matched_word] |= flag
        word_usage.pop("this", None)
        return [make_variable(word, flags) for word, flags in sorted(word_usage.items())]

    def get_search_term_for_variable(self, search_text, next_char):
        escaped = search_text.replace("$", "\\$")
        return "(?:^|(?<=[^\\w\\$]))" + escaped + "(?=$|[^\\w\\$])", escaped

    def accept_hit(self, target_name, context, column_no, path, line_no, symbol_type, in_definition_context):
        before_text = context[:column_no]
        after_text = context[column_no:]
        return bool(re.match(r"%s(?:\b|$|[^\w\$])" % re.escape(target_name), after_text)
                    and (in_definition_context or before_text.endswith(".")))


class NodeJSService(JavaScriptService):
    language_name = "Node.js"


# -- PHP ---------------------------------------------------------------------

_php_assignment_follows = re.compile(r"(?:[,\s\$\w]*\))?\s*=(?!=)")
_php_adjustment_follows = re.compile(r"\s*[\+\-\/\*\%\|\&\^\.]=")


class PHPService(LanguageService):
    language_name = "PHP"
    attribute_delimiters = (("::", STYLE_OPERATORS), ("->", STYLE_OPERATORS), ("\\", STYLE_OPERATORS))
    supports_refactoring = True
    udl = True

    _alt_start_keywords = ["if", "while", "for", "foreach", "switch"]
    _alt_end_keywords = ["endif", "endwhile", "endfor", "endforeach", "endswitch"]
    _looper_starts = ["while", "for", "foreach", "do"]

    def categorize_variables(self, scimoz, editor, selection_start, selection_end):
        self.load(editor, selection_start, selection_end)
        self.check_structure(scimoz, selection_start, selection_end)
        return set(text for style, text in self.tokens if style == SCE_UDL_SSL_VARIABLE)

    def check_structure(self, scimoz, selection_start, selection_end):
        """Braces, parentheses and the alternative syntax (if: ...
        endif;) balance, the selection is all PHP, has no function,
        class or return, and breaks and continues only in loops."""
        self.lineStart = scimoz.lineFromPosition(selection_start)
        self.lineEnd = scimoz.lineFromPosition(selection_end)
        self.tokens = self._get_tokens(self.selectionStart, self.selectionEnd)
        paren_count = brace_count = alt_keyword_count = 0
        pending_alt_keyword = False
        looper_value = 0
        looper_stack = []
        for style, text in self.tokens:
            if style < SCE_UDL_SSL_DEFAULT or style > SCE_UDL_SSL_VARIABLE:
                raise RefactoringError("non-PHP code in selection")
            if style == SCE_UDL_SSL_OPERATOR:
                if text == "{":
                    brace_count += 1
                    pending_alt_keyword = False
                    looper_stack.append(looper_value)
                    looper_value = 0
                elif text == "}":
                    if brace_count <= 0:
                        raise RefactoringError("Selection not fully contained within a block")
                    brace_count -= 1
                    looper_stack.pop()
                elif text == ":":
                    if pending_alt_keyword:
                        alt_keyword_count += 1
                        pending_alt_keyword = False
                        looper_stack.append(looper_value)
                        looper_value = 0
                elif text == "(":
                    if pending_alt_keyword:
                        paren_count += 1
                elif text == ")":
                    if pending_alt_keyword:
                        if paren_count <= 0:
                            raise RefactoringError("block starts with too many close-parens")
                        paren_count -= 1
                elif paren_count == 0:
                    pending_alt_keyword = False
            elif style == SCE_UDL_SSL_WORD:
                lower = text.lower()
                if lower in self._alt_start_keywords:
                    pending_alt_keyword = True
                elif lower in self._alt_end_keywords:
                    if alt_keyword_count <= 0:
                        raise RefactoringError("block starts before selection (alt control structure syntax)")
                    alt_keyword_count -= 1
                if lower in self._looper_starts:
                    looper_value = 1
                if lower in ("function", "class"):
                    raise RefactoringError("Only statements can be extracted")
                if lower == "return":
                    raise RefactoringError("Can't extract return statements")
                if lower in ("break", "continue") and looper_value == 0 and not any(looper_stack):
                    raise RefactoringError("Can't extract %s statements outside a loop" % text)
            elif style == SCE_UDL_SSL_DEFAULT and "\n" in text and paren_count == 0:
                pending_alt_keyword = False
        if brace_count > 0:
            raise RefactoringError("block ends in middle of brace block")
        if paren_count > 0:
            raise RefactoringError("block ends in middle of parentheses")
        if alt_keyword_count > 0:
            raise RefactoringError("block ends in middle of alt-syntax block")
        return True

    _fn_start_re = re.compile(r"(\s*)(?:(?:public|private|protected|final)\s+)?(?:static\s+)?function\b")

    def extract_method_aux(self, scimoz, selection_start, selection_end, section_line_start, target_name,
                           in_vars, out_vars, first_use_out_vars=None):
        first_line = scimoz.lineFromPosition(selection_start)
        leading_ws = self._get_leading_white_space(scimoz, selection_start)
        block_to_move = scimoz.getTextRange(selection_start, selection_end)
        current_header = get_line(scimoz, section_line_start)
        header_match = self._fn_start_re.match(current_header)
        if not header_match:
            at_top_level = True
            leading_ws_target = self._leading_ws_re.match(block_to_move).group(1)
        else:
            at_top_level = False
            leading_ws_target = header_match.group(1)
        target_lines = block_to_move.splitlines(True)
        eol_match = self._eol_re.search(current_header) or self._eol_re.search(block_to_move)
        eol = eol_match.group(1) if eol_match else "\n"
        if re.search(r"\$this\s*->", block_to_move):
            recipient, scope_qualifier = "$this->", "private "
        else:
            recipient = scope_qualifier = ""
        target_header = "%s%sfunction %s(%s) {%s" % (leading_ws_target, scope_qualifier, target_name,
                                                     ", ".join(in_vars), eol)
        indent = scimoz.indent or scimoz.tabWidth
        extra_indent = " " * indent
        inner_ws_target = leading_ws_target + extra_indent
        if at_top_level:
            chopped = [extra_indent + line_text for line_text in target_lines]
        else:
            chopped = []
            post_lws_posn = len(leading_ws)
            for line_text in target_lines:
                if leading_ws and not line_text.startswith(leading_ws) and not self.is_empty_re.match(line_text):
                    chopped.append(line_text)
                else:
                    chopped.append(inner_ws_target + line_text[post_lws_posn:])
        method_call = "%s%s(%s)" % (recipient, target_name, ", ".join(in_vars))
        if out_vars:
            if len(out_vars) == 1:
                trailing_line = "%sreturn %s;%s" % (inner_ws_target, out_vars[0], eol)
                calling_line = "%s = %s;" % (out_vars[0], method_call)
            else:
                trailing_line = "%sreturn array(%s);%s" % (inner_ws_target, ", ".join(out_vars), eol)
                calling_line = "list(%s) = %s;" % (", ".join(out_vars), method_call)
        else:
            trailing_line = ""
            calling_line = method_call + ";"
        trailing_line += leading_ws_target + "}" + eol
        calling_line = leading_ws + calling_line
        if re.search(r"\n\s*\Z", block_to_move):
            calling_line += eol
        new_block = target_header + "".join(chopped) + eol + trailing_line + eol
        if section_line_start == 0 and at_top_level:
            for candidate in range(first_line, 0, -1):
                if not self._leading_required_ws_re.match(get_line(scimoz, candidate)):
                    section_line_start = candidate
                    break
        new_block_target_pos = scimoz.positionFromLine(section_line_start)
        return self.finish_extracting_method(scimoz, selection_start, selection_end, new_block, calling_line,
                                             new_block_target_pos)

    def find_all_hits(self, words, section_start_line, section_end_line, scimoz):
        sec = _Section(self, scimoz, section_start_line, section_end_line)
        word_usage = {}
        m = re.compile(r"([\s\w]*?function\s+\w+\s*\()(.*?)\)\s*\{", re.DOTALL).match(sec.bytes)
        if m:
            def_offset = len(m.group(1))
            for m2 in re.finditer(r"\$\w+", m.group(2)):
                word_usage[m2.group(0)] = (((def_offset + sec.start_pos + m2.start()) << NUM_USAGE_BITS)
                                           | DEFINED_BEFORE_SELECTION)
            sec.skip(len(m.group(0)))
        if words:
            ptn = r"(?:" + "|".join(re.escape(word) for word in words) + r")(?!\w)"
            for m in re.finditer(ptn, sec.bytes):
                start_pos, end_pos = m.span()
                matched_word = m.group(0)
                if not self.is_token_type(SCE_UDL_SSL_VARIABLE, sec.styles[start_pos:end_pos]):
                    continue
                if matched_word not in word_usage:
                    word_usage[matched_word] = sec.first_use(start_pos)
                if _php_assignment_follows.match(sec.bytes, end_pos):
                    flag = _defined(start_pos, sec.sel_start, sec.sel_end)
                elif _php_adjustment_follows.match(sec.bytes, end_pos):
                    flag = _adjusted(start_pos, sec.sel_start, sec.sel_end)
                else:
                    flag = _used(start_pos, sec.sel_start, sec.sel_end)
                word_usage[matched_word] |= flag
        word_usage.pop("$this", None)
        return [make_variable(word, flags) for word, flags in sorted(word_usage.items())]

    def get_search_term_for_variable(self, search_text, next_char):
        base = search_text[1:] if search_text[:1] == "$" else search_text
        return border_end("(?:^|\\$|(?<=\\W))" + re.escape(base)), "\\$?" + re.escape(base)

    def _get_tokens(self, selection_start, selection_end):
        """The selection's (style, text) runs, every operator character
        on its own."""
        tokens = []
        if selection_start == selection_end:
            return tokens
        reduced_bytes = self.bytes[selection_start:selection_end]
        reduced_styles = self.styles[selection_start:selection_end]
        style = None
        chars = []
        for c, new_style in zip(reduced_bytes, reduced_styles):
            if new_style == SCE_UDL_SSL_OPERATOR:
                if style is not None:
                    tokens.append((style, "".join(chars)))
                tokens.append((new_style, c))
                style = None
            elif new_style == style:
                chars.append(c)
            else:
                if style is not None:
                    tokens.append((style, "".join(chars)))
                style, chars = new_style, [c]
        if style is not None:
            tokens.append((style, "".join(chars)))
        return tokens

    def accept_hit(self, target_name, context, column_no, path, line_no, symbol_type, in_definition_context):
        before_text = context[:column_no]
        after_text = context[column_no:]
        return bool(re.match(r"%s\b" % re.escape(target_name), after_text)
                    and (in_definition_context or before_text.endswith("$")
                         or re.search(r"->\s*$", before_text)))


# -- Perl --------------------------------------------------------------------

_PL_OPERATOR = STYLE_OPERATORS
_PL_WORD = STYLE_KEYWORDS
_pl_var_styles = (STYLE_VARIABLES,)
_pl_assignment_follows = re.compile(r"(?:[,\$\@\%\w_\s]*\))?\s*=(?!=)")
_pl_adjustment_follows = re.compile(r"\s*[\+\-\/\*\%\|\&\^\.]=")
_pl_for_precedes = re.compile(r"for(?:each)?\s+$")


def _make_variable_map(in_vars, out_vars):
    """@- and %-variables passed in become references: @foo is
    $ref_foo in the new sub ($refN_foo when that's taken)."""
    variable_map = {}
    total = list(in_vars) + list(out_vars)
    total += ["$" + v[1:] for v in total if v[0] != "$"]
    total = [v for v in total if v[0] == "$"]
    for var_name in in_vars:
        if var_name[0] in "@%":
            base = var_name[1:]
            new_name = "$ref_" + base
            for _i in range(100):
                if new_name not in total:
                    break
                new_name = "$ref%d_%s" % (random.randint(10000, 99999), base)
            else:
                raise RefactoringError("Code too complex: can't find a replacement name for var %s" % var_name)
            variable_map[var_name] = var_name[0] + new_name
            variable_map["\\" + var_name] = new_name
            if var_name[0] == "@":
                variable_map["$" + base + "["] = new_name + "->["
            else:
                variable_map["$" + base + "{"] = new_name + "->{"
    return variable_map


def _apply_variable_map(code, variable_map):
    for old, new in variable_map.items():
        code = code.replace(old, new)
    return code


class PerlService(LanguageService):
    language_name = "Perl"
    attribute_delimiters = (("::", STYLE_OPERATORS), ("->{", STYLE_OPERATORS), ("->", STYLE_OPERATORS))
    supports_refactoring = True

    def categorize_variables(self, scimoz, editor, selection_start, selection_end):
        self.load(editor, selection_start, selection_end)
        self.check_structure(scimoz, selection_start, selection_end)
        sel_bytes = self.bytes[selection_start:selection_end]
        sel_styles = self.styles[selection_start:selection_end]
        self.word_ptns = {}
        words = set()
        for m in re.finditer(r"([\$\@\%]\#?)((?:[\w_]+::)?)([\w_]+)", sel_bytes):
            start_pos, end_pos = m.span()
            matched_word = m.group(0)
            if sel_styles[start_pos] not in _pl_var_styles or m.group(2):
                continue
            var_name = m.group(3)
            if not re.search(r"[a-z]", var_name):
                continue
            if not self.is_token_type(sel_styles[start_pos], sel_styles[start_pos:end_pos]):
                continue
            sigil = m.group(1)
            next_char = ""
            if sigil == "$#":
                actual = "@" + var_name
            elif sigil in "@%":
                actual = matched_word
            else:
                next_char = sel_bytes[end_pos:end_pos + 1]
                if next_char == "[":
                    actual = "@" + var_name
                elif next_char == "{":
                    actual = "%" + var_name
                else:
                    actual = matched_word
            if actual not in words:
                words.add(actual)
                self.word_ptns[actual] = self.get_full_search_term_for_variable(actual, next_char)
        return words

    _looper_starts = ("while", "for", "until")
    _kwds_of_interest = ("sub", "while", "for", "until", "return", "last", "next")
    _open_brace_re = re.compile(r"(.*?)\{", re.DOTALL)
    _kwds_re = re.compile(r"\b(?:" + "|".join(_kwds_of_interest) + r"\b)")

    def _brace_follows(self, reduced_bytes, end_pos):
        m = self._open_brace_re.match(reduced_bytes, end_pos)
        if not m:
            return False
        return not self._kwds_re.match(m.group(1))

    def check_structure(self, scimoz, selection_start, selection_end):
        """Braces balance, next and last only in loops, return only in
        a sub the selection takes."""
        self.lineStart = scimoz.lineFromPosition(selection_start)
        self.lineEnd = scimoz.lineFromPosition(selection_end)
        reduced_bytes = self.bytes[selection_start:selection_end]
        reduced_styles = self.styles[selection_start:selection_end]
        looper_stack = [{"type": "none", "count": 0}]
        for m in re.finditer(r"(?:\b(?:" + "|".join(self._kwds_of_interest) + r")\b|[\{\}])", reduced_bytes):
            start_pos, end_pos = m.span()
            matched_word = m.group(0)
            top = looper_stack[-1]
            if reduced_styles[start_pos] == _PL_OPERATOR:
                if matched_word == "{":
                    top["count"] += 1
                elif matched_word == "}":
                    top["count"] -= 1
                    if top["count"] < 0:
                        raise RefactoringError("Selection not fully contained within a block")
                    if top["count"] == 0 and top["type"] not in ("do", "none"):
                        looper_stack.pop()
            elif self.is_token_type(_PL_WORD, reduced_styles[start_pos:end_pos]):
                # Komodo looked for "function" here, which Perl doesn't have.
                if matched_word in ("sub", "for", "while", "until") and self._brace_follows(reduced_bytes, end_pos):
                    looper_stack.append({"type": matched_word, "count": 0})
                elif matched_word in ("next", "last"):
                    if top["type"] not in self._looper_starts:
                        raise RefactoringError("%s in selection not contained in a loop" % matched_word)
                elif matched_word == "return" and top["type"] != "sub":
                    raise RefactoringError("return in selection not contained in a function")
        if len(looper_stack) > 1 or looper_stack[0]["count"] > 0:
            raise RefactoringError("block ends in middle of brace block")
        return True

    _fn_start_re = re.compile(r"(\s*)\bsub\b")

    def extract_method_aux(self, scimoz, selection_start, selection_end, section_line_start, target_name,
                           in_vars, out_vars, first_use_out_vars):
        non_scalar = [x for x in out_vars if x[0] in "@%"]
        if non_scalar:
            raise RefactoringError("ExtractMethod for Perl doesn't yet support handling reinitialized arrays and "
                                   "scalars (for variables %s)" % (non_scalar,))
        variable_map = _make_variable_map(in_vars, out_vars)
        first_line = scimoz.lineFromPosition(selection_start)
        leading_ws = self._get_leading_white_space(scimoz, selection_start)
        block_to_move = scimoz.getTextRange(selection_start, selection_end)
        current_header = get_line(scimoz, section_line_start)
        header_match = self._fn_start_re.match(current_header)
        if not header_match:
            leading_ws_target = self._leading_ws_re.match(block_to_move).group(1)
            at_top_level = True
        else:
            leading_ws_target = header_match.group(1)
            at_top_level = False
        target_lines = block_to_move.splitlines(True)
        eol_match = self._eol_re.search(current_header) or self._eol_re.search(block_to_move)
        eol = eol_match.group(1) if eol_match else "\n"
        indent = scimoz.indent or scimoz.tabWidth
        extra_indent = " " * indent
        inner_ws_target = leading_ws_target + extra_indent
        recipient = "$self->" if re.search(r"\$self\s*->", block_to_move) else ""

        def format_in_var(index, in_var):
            if in_var[0] == "$":
                return "my %s = $_[%d];" % (in_var, index)
            if in_var[0] not in "%@":
                raise RefactoringError("Unexpected Perl variable %s doesn't start with $, %%, or @" % in_var)
            return "my %s = $_[%d];" % (variable_map["\\" + in_var], index)

        target_header = "%ssub %s {%s" % (leading_ws_target, target_name, eol)
        in_vars_formatted = "".join("%s%s%s" % (inner_ws_target, format_in_var(i, v), eol)
                                    for i, v in enumerate(in_vars))
        if at_top_level:
            chopped = [extra_indent + line_text for line_text in target_lines]
        else:
            chopped = []
            post_lws_posn = len(leading_ws)
            for line_text in target_lines:
                if leading_ws and not line_text.startswith(leading_ws) and not self.is_empty_re.match(line_text):
                    chopped.append(line_text)
                else:
                    chopped.append(inner_ws_target + line_text[post_lws_posn:])
        method_call = "%s%s(%s)" % (recipient, target_name,
                                    ", ".join(re.sub(r"^[%@]", lambda m: "\\" + m.group(0), v) for v in in_vars))
        first_use_out_vars = list(first_use_out_vars or [])
        self._check_first_use_out_vars(out_vars, first_use_out_vars, block_to_move)
        if not out_vars:
            calling_line = "%s;" % (method_call,)
            trailing_line = ""
        elif len(out_vars) == 1:
            trailing_line = "%sreturn %s;%s" % (inner_ws_target, out_vars[0], eol)
            prefix = "my " if first_use_out_vars == out_vars else ""
            calling_line = "%s%s = %s;" % (prefix, out_vars[0], method_call)
        else:
            trailing_line = "%sreturn (%s);%s" % (inner_ws_target, ", ".join(out_vars), eol)
            if first_use_out_vars:
                if sorted(first_use_out_vars) != sorted(out_vars):
                    prefix = "my (%s);%s%s" % (", ".join(first_use_out_vars), eol, leading_ws)
                else:
                    prefix = "my "
            else:
                prefix = ""
            calling_line = "%s(%s) = %s;" % (prefix, ", ".join(out_vars), method_call)
        trailing_line += leading_ws_target + "}" + eol
        calling_line = leading_ws + calling_line
        if re.search(r"\n\s*\Z", block_to_move):
            calling_line += eol
        code = _apply_variable_map("".join(chopped), variable_map)
        new_block = target_header + in_vars_formatted + code + eol + trailing_line + eol
        if section_line_start == 0 and at_top_level:
            for candidate in range(first_line, 0, -1):
                if not self._leading_required_ws_re.match(get_line(scimoz, candidate)):
                    section_line_start = candidate
                    break
        new_block_target_pos = scimoz.positionFromLine(section_line_start)
        return self.finish_extracting_method(scimoz, selection_start, selection_end, new_block, calling_line,
                                             new_block_target_pos)

    def _check_first_use_out_vars(self, out_vars, first_use_out_vars, block_to_move):
        """Out variables the block declares with my are declared at the
        call too."""
        for out_var in set(out_vars) - set(first_use_out_vars):
            if re.search(r"\bmy[\$\@\%\s\w,\(]*" + re.escape(out_var) + r"(?![\w\$@%])", block_to_move):
                first_use_out_vars.append(out_var)
        if len(first_use_out_vars) == 1 and first_use_out_vars[0] != out_vars[0]:
            raise RefactoringError("Internal error: outVars[0]: %s, firstUseOutVars[0]:%s"
                                   % (out_vars[0], first_use_out_vars[0]))

    def find_all_hits(self, words, section_start_line, section_end_line, scimoz):
        sec = _Section(self, scimoz, section_start_line, section_end_line)
        word_usage = {}
        ptns = [p for w, p in getattr(self, "word_ptns", {}).items() if w in words]
        if not ptns:
            return []
        for m in re.finditer(r"(?:" + "|".join(ptns) + r")", sec.bytes):
            start_pos, end_pos = m.span()
            matched_word = m.group(0)
            style = sec.styles[start_pos]
            if style not in _pl_var_styles or not self.is_token_type(style, sec.styles[start_pos:end_pos]):
                continue
            if matched_word[0] == "$":
                if matched_word[1:2] == "#":
                    matched_word = "@" + matched_word[2:]
                else:
                    next_char = sec.bytes[end_pos:end_pos + 1]
                    if next_char == "[":
                        matched_word = "@" + matched_word[1:]
                    elif next_char == "{":
                        matched_word = "%" + matched_word[1:]
            if matched_word not in word_usage:
                word_usage[matched_word] = sec.first_use(start_pos)
            if _pl_adjustment_follows.match(sec.bytes, end_pos):
                flag = _adjusted(start_pos, sec.sel_start, sec.sel_end)
            elif (_pl_assignment_follows.match(sec.bytes, end_pos)
                  or _pl_for_precedes.search(sec.bytes, 0, start_pos)):
                flag = _defined(start_pos, sec.sel_start, sec.sel_end)
            else:
                flag = _used(start_pos, sec.sel_start, sec.sel_end)
            word_usage[matched_word] |= flag
        return [make_variable(word, flags) for word, flags in sorted(word_usage.items())]

    def get_full_search_term_for_variable(self, search_text, next_char):
        sigil = search_text[0]
        rest = re.escape(search_text[1:])
        if (sigil == "$" and next_char == "[") or sigil == "@":
            return "(?:\\$" + rest + "(?=\\[)|@" + rest + "\\b|\\$#" + rest + "\\b)"
        if (sigil == "$" and next_char == "{") or sigil == "%":
            return "(?:\\$" + rest + "(?=\\{)|%" + rest + "\\b)"
        if sigil == "$":
            return "\\$" + rest + "\\b"
        raise RefactoringError("internal error: unexpected searchText:%s/nextChar:%s in "
                               "getFullSearchTermForVariable" % (search_text, next_char))

    def get_search_term_for_variable(self, search_text, next_char):
        sigil = search_text[0]
        rest = re.escape(search_text[1:])
        compare = rest
        if (sigil == "$" and next_char == "[") or sigil == "@":
            adjusted = "(?:(?<=\\$)" + rest + "(?=\\[))|(?<=@)" + rest
        elif (sigil == "$" and next_char == "{") or sigil == "%":
            adjusted = "(?:(?<=\\$)" + rest + "(?=\\{))|(?<=%)" + rest
        elif sigil == "$":
            adjusted = "\\$" + rest
            compare = adjusted
        elif sigil == "*":
            adjusted = "(?<=[\\$@%\\*])" + rest
        elif sigil == "&":
            adjusted = "(?:\\b|(?<=\\&))" + rest
        else:
            adjusted = "(?:^|(?<=[^\\$\\*@%\\w]))" + re.escape(search_text)
            compare = re.escape(search_text)
        return border_end(adjusted), compare

    def accept_hit(self, target_name, context, column_no, path, line_no, symbol_type, in_definition_context):
        before_text = context[:column_no]
        after_text = context[column_no:]
        return bool((before_text.endswith("::")
                     or re.search(r"->\s*(?:\{\s*(?:['\"]\s*)?)?$", before_text)
                     or re.search(r"\b(?:sub|use|package)\s+$", before_text)
                     or re.search(r"\@ISA\b.*=", before_text))
                    and re.match(r"%s(?=$|\b|[^\w])" % re.escape(target_name), after_text))


# -- Ruby --------------------------------------------------------------------

_RB_OPERATOR = STYLE_OPERATORS
_RB_IDENTIFIER = STYLE_IDENTIFIERS
_RB_WORD = STYLE_KEYWORDS
_rb_assignment_follows = re.compile(r"(?:\s*,[\s\w,]*)?\s*=(?!=)")
_rb_adjustment_follows = re.compile(r"\s*[^=\w\s]=")


class RubyService(LanguageService):
    language_name = "Ruby"
    attribute_delimiters = ((".", STYLE_OPERATORS), ("::", STYLE_OPERATORS))
    supports_refactoring = True

    _looper_starts = ["while", "for", "until"]
    _other_starters = ["def", "unless", "begin", "until", "module", "begin", "class", "if", "do", "case"]
    _end_starters = _looper_starts + _other_starters
    _matchers = {"ensure": ["begin", "def"], "when": ["case"], "else": ["if", "case", "unless", "begin"],
                 "elsif": ["if"], "rescue": ["begin", "def"]}

    def check_structure(self, scimoz, selection_start, selection_end):
        """Every block the selection opens it closes too (end and
        braces), and break and next only in loops."""
        self.lineStart = scimoz.lineFromPosition(selection_start)
        self.lineEnd = scimoz.lineFromPosition(selection_end)
        reduced_bytes = self.bytes[selection_start:selection_end]
        reduced_styles = self.styles[selection_start:selection_end]
        looper_stack = []
        for m in re.finditer(r"\b(?:def|end|unless|begin|ensure|module|until|break|do|next|rescue|case|else"
                             r"|for|while|class|elsif|if|when)\b|[\{\}]", reduced_bytes):
            start_pos, end_pos = m.span()
            matched_word = m.group(0)
            if matched_word == "{":
                if reduced_styles[start_pos] == _RB_OPERATOR:
                    looper_stack.append(matched_word)
            elif matched_word == "}":
                if reduced_styles[start_pos] == _RB_OPERATOR:
                    if not looper_stack or looper_stack.pop() != "{":
                        raise RefactoringError("Selection not fully contained within a block")
            elif not self.is_keyword(reduced_styles, start_pos, end_pos, _RB_WORD):
                pass
            elif matched_word == "end":
                if not looper_stack or looper_stack.pop() not in self._end_starters:
                    raise RefactoringError("Selection not fully contained within a block")
            elif matched_word in ("if", "unless", "while", "until") and not self._starts_statement(
                    reduced_bytes, start_pos):
                pass  # a modifier: "x = 1 if y" opens no block
            elif matched_word in self._end_starters:
                looper_stack.append(matched_word)
            elif matched_word in self._matchers:
                if not looper_stack or looper_stack[-1] not in self._matchers[matched_word]:
                    raise RefactoringError("Selection contains %s with no matching %s"
                                           % (matched_word, "|".join(self._matchers[matched_word])))
            elif matched_word in ("break", "next"):
                if not looper_stack or looper_stack[-1] not in self._looper_starts + ["do", "{"]:
                    raise RefactoringError("Selection contains %s outside loop" % matched_word)
        if looper_stack:
            raise RefactoringError("selection ends in middle of block")
        return True

    @staticmethod
    def _starts_statement(text, pos):
        before = text[:pos]
        line = before[before.rfind("\n") + 1:]
        return not line.strip() or re.search(r"(?:[=;(]|\bthen|\bdo)\s*$", line) is not None

    def categorize_variables(self, scimoz, editor, selection_start, selection_end):
        self.load(editor, selection_start, selection_end)
        self.check_structure(scimoz, selection_start, selection_end)
        words = _words_in(self.bytes[selection_start:selection_end], self.styles[selection_start:selection_end],
                          _RB_IDENTIFIER, _RB_OPERATOR, ".:", re.compile(r"(?:\.|::)[\$\w]+"))
        if not words:
            raise RefactoringError("categorize variables: no words matched")
        return words

    _fn_start_re = re.compile(r"(\s*)(def\s+(?:.*?\.)?)(\w+)\s*(?:$|#|\(|\\)")

    def extract_method_aux(self, scimoz, selection_start, selection_end, section_line_start, target_name,
                           in_vars, out_vars, first_use_out_vars=None):
        line_start = scimoz.lineFromPosition(selection_start)
        line_end = scimoz.lineFromPosition(selection_end)
        line_start_pos = scimoz.positionFromLine(line_start)
        line_end_pos = position_from_line(scimoz, line_end + 1)
        block_to_move = scimoz.getTextRange(line_start_pos, line_end_pos)
        current_header = get_line(scimoz, section_line_start)
        header_match = self._fn_start_re.match(current_header)
        if not header_match:
            at_top_level = True
            leading_ws_target = self._leading_ws_re.match(block_to_move).group(1)
            pre_method_name = "def "
        else:
            at_top_level = False
            leading_ws_target = header_match.group(1)
            pre_method_name = header_match.group(2)
        target_lines = block_to_move.splitlines(True)
        if target_lines and not target_lines[-1].endswith(("\n", "\r")):
            target_lines[-1] += "\n"
        eol_match = self._eol_re.search(current_header) or self._eol_re.search(block_to_move)
        eol = eol_match.group(1) if eol_match else "\n"
        target_header = "%s%s%s(%s)%s" % (leading_ws_target, pre_method_name, target_name, ", ".join(in_vars), eol)
        leading_ws_orig = ""
        for line in target_lines:
            m = re.match(r"(\s+)(\S)", line)
            if m and m.group(2) != "#":
                leading_ws_orig = m.group(1)
                break
        indent = scimoz.indent or scimoz.tabWidth
        extra_indent = " " * indent
        if at_top_level:
            chopped = [extra_indent + line_text for line_text in target_lines]
            inner_ws_target = extra_indent
        else:
            chopped = []
            inner_ws_target = leading_ws_target + extra_indent
            post_lws_posn = len(leading_ws_orig)
            for line_text in target_lines:
                if (leading_ws_orig and not line_text.startswith(leading_ws_orig)
                        and not self.is_empty_re.match(line_text)):
                    chopped.append(line_text)
                else:
                    chopped.append(inner_ws_target + line_text[post_lws_posn:])
        method_call = "%s(%s)" % (target_name, ", ".join(in_vars))
        if out_vars:
            parts = [inner_ws_target, "return "]
            if len(out_vars) > 1:
                parts += ["[", ", ".join(out_vars), "]"]
            else:
                parts.append(out_vars[0])
            parts.append(eol)
            trailing_line = "".join(parts)
            calling_line = ", ".join(out_vars) + " = " + method_call
        else:
            trailing_line = ""
            calling_line = method_call
        # Komodo left the call without its line end, joining it to the
        # line after the selection.
        calling_line = leading_ws_orig + calling_line + eol
        new_block = target_header + "".join(chopped) + trailing_line + leading_ws_target + "end" + eol + eol
        if section_line_start == 0 and at_top_level:
            for candidate in range(line_start, 0, -1):
                if not self._leading_required_ws_re.match(get_line(scimoz, candidate)):
                    section_line_start = candidate
                    break
        new_block_target_pos = scimoz.positionFromLine(section_line_start)
        return self.finish_extracting_method(scimoz, line_start_pos, line_end_pos, new_block, calling_line,
                                             new_block_target_pos)

    def find_all_hits(self, words, section_start_line, section_end_line, scimoz):
        sec = _Section(self, scimoz, section_start_line, section_end_line)
        word_usage = {}
        m = re.compile(r"""(\s*def\s+)          # group1: def offset
                           ((?:.*?\.)?)         # group2: receiver name
                           (\w+\s*\()           # group3: pre-open-paren
                           (\w+)                # group4: first param
                           (.*?)                # group5: remaining params
                           \)""", re.DOTALL | re.VERBOSE).match(sec.bytes)
        if m:
            def_offset = len(m.group(1)) + len(m.group(2)) + len(m.group(3))
            if m.group(4) in words:
                word_usage[m.group(4)] = ((sec.start_pos + def_offset) << NUM_USAGE_BITS) | DEFINED_BEFORE_SELECTION
            def_offset += len(m.group(4))
            for m2 in re.finditer(r"(,\s*)(\w+)", m.group(5)):
                if m2.group(2) in words:
                    pos = def_offset + m2.start() + len(m2.group(1))
                    word_usage[m2.group(2)] = ((sec.start_pos + pos) << NUM_USAGE_BITS) | DEFINED_BEFORE_SELECTION
            sec.skip(len(m.group(0)))
        if not words:
            return []
        ptn = r"\b(?:" + "|".join(re.escape(w) for w in words) + r")\b"
        preceded_by_op_re = re.compile(r"(?:\.|::)\s*$")
        follows_bar_re = re.compile(r"(?:\bdo|\{)\s*\|[\w,\s]*$", re.DOTALL)
        precedes_bar_re = re.compile(r"[\w,\s]*\|")
        in_for_loop_re = re.compile(r"\bfor\b[\s\w,]*$", re.DOTALL)
        for m in re.finditer(ptn, sec.bytes):
            start_pos, end_pos = m.span()
            if not self.is_token_type(_RB_IDENTIFIER, sec.styles[start_pos:end_pos]):
                continue
            if preceded_by_op_re.search(sec.bytes, 0, start_pos):
                continue
            matched_word = m.group(0)
            if matched_word not in word_usage:
                word_usage[matched_word] = sec.first_use(start_pos)
            if (_rb_assignment_follows.match(sec.bytes, end_pos)
                    or (follows_bar_re.search(sec.bytes, 0, start_pos) and precedes_bar_re.match(sec.bytes, end_pos))
                    or in_for_loop_re.search(sec.bytes, 0, start_pos)):
                flag = _defined(start_pos, sec.sel_start, sec.sel_end)
            elif _rb_adjustment_follows.match(sec.bytes, end_pos):
                flag = _adjusted(start_pos, sec.sel_start, sec.sel_end)
            else:
                flag = _used(start_pos, sec.sel_start, sec.sel_end)
            word_usage[matched_word] |= flag
        word_usage.pop("self", None)
        return [make_variable(word, flags) for word, flags in sorted(word_usage.items())]

    def get_search_term_for_variable(self, search_text, next_char):
        if search_text[0] in ("$", "@"):
            adjusted = "(?:^|(?<=[^\\w]))" + re.escape(search_text)
        else:
            adjusted = border_start(re.escape(search_text))
        return border_end(adjusted), re.escape(search_text)

    def accept_hit(self, target_name, context, column_no, path, line_no, symbol_type, in_definition_context):
        before_text = context[:column_no]
        after_text = context[column_no:]
        if re.match(r"%s\b" % re.escape(target_name), after_text):
            if in_definition_context:
                return True
            if after_text.startswith("@") and not before_text.strip():
                return True
            if before_text.endswith((".", "::", "@")):
                return True
            if re.search(r"(?:module|class|def)\s+$", before_text):
                return True
        return False


# -- Tcl and the rest ----------------------------------------------------------

class TclService(LanguageService):
    """Komodo's Tcl service: the search term only, as every command
    leaves Tcl out."""
    language_name = "Tcl"
    attribute_delimiters = (("::", STYLE_OPERATORS),)
    supports_refactoring = True

    def get_search_term_for_variable(self, search_text, next_char):
        body = search_text[1:] if search_text[:1] == "$" else search_text
        return r"(?:\$|\b)" + re.escape(body) + "\\b", re.escape(body)


class _Misc(LanguageService):
    """koMiscRefactoringLanguageService: attribute delimiters only."""


_CLASSES = (PythonService, Python3Service, JavaScriptService, NodeJSService, PHPService, PerlService,
            RubyService, TclService)
SERVICES = {cls.language_name: cls for cls in _CLASSES}
for _name, _delims in (("C++", (("::", STYLE_OPERATORS), ("->", STYLE_OPERATORS))),
                       ("Erlang", ((".", STYLE_OPERATORS),)),
                       ("EScript", ((".", STYLE_OPERATORS),)),
                       ("Java", (("::", STYLE_OPERATORS), (".", STYLE_OPERATORS))),
                       ("CSharp", (("::", STYLE_OPERATORS), (".", STYLE_OPERATORS)))):
    SERVICES[_name] = type(_name + "Service", (_Misc,), {"language_name": _name,
                                                         "attribute_delimiters": _delims})

# Komodo's commands leave Tcl out (is_common_cmd_enabled_aux).
UNSUPPORTED = ("Tcl",)


def service_for(language):
    """getRefactoringLanguageService: the language's service, a fresh
    one (it keeps the buffer it reads), or the null service."""
    cls = SERVICES.get(language)
    if cls is None:
        service = LanguageService()
        service.language_name = language
        return service
    return cls()


def supported(language):
    return language in SERVICES and SERVICES[language].supports_refactoring and language not in UNSUPPORTED

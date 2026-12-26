"""CSS Beautify: a Python port of cssbeautify.js (contrib/smallstuff, the
library behind Komodo IDE's koCSSFormatter).

Original copyright and license:

 Copyright (C) 2013 Sencha Inc.
 Copyright (C) 2012 Sencha Inc.
 Copyright (C) 2011 Sencha Inc.

 Author: Ariya Hidayat.

 Permission is hereby granted, free of charge, to any person obtaining a copy
 of this software and associated documentation files (the "Software"), to deal
 in the Software without restriction, including without limitation the rights
 to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 copies of the Software, and to permit persons to whom the Software is
 furnished to do so, subject to the following conditions:

 The above copyright notice and this permission notice shall be included in
 all copies or substantial portions of the Software.

 THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
 THE SOFTWARE.

Bugs of cssbeautify.js not copied:
- the length was taken before CRLFs became LFs, so a CRLF text was read
  past its end (empty characters, which in a block counted as a
  selector start and left indentation behind);
- the check for an escaped ")" in url() tested charAt(true), so it never
  looked at the character before;
- in a string, a backslash only escaped the quote, so "a\\\\" (an
  escaped backslash) took the closing quote for an escaped one;
- @font-face was only taken as a rule set (with declarations inside)
  at the start of the text: after another rule the comparison included
  the blank line before it.
"""

START, AT_RULE, BLOCK, SELECTOR, RULESET, PROPERTY, SEPARATOR, EXPRESSION, URL = range(9)


def _is_whitespace(c):
    return c in (" ", "\n", "\t", "\r", "\f") and c != ""


def _is_quote(c):
    return c in ("'", '"') and c != ""


def _is_name(c):
    # FIXME (cssbeautify.js): handle Unicode characters
    return c != "" and (("a" <= c <= "z") or ("A" <= c <= "Z") or ("0" <= c <= "9") or c in "-_*.:#[]")


def _trim_right(s):
    return s.rstrip()


def beautify(style, indent="    ", openbrace="end-of-line", autosemicolon=False):
    """cssbeautify(style, {indent, openbrace, autosemicolon})."""
    openbracesuffix = openbrace == "end-of-line"
    # We want to deal with LF (\n) only
    style = style.replace("\r\n", "\n")
    length = len(style)
    state = {"formatted": "", "depth": 0}
    blocks = []

    def append_indent():
        state["formatted"] += indent * state["depth"]

    def open_block(ch2):
        state["formatted"] = _trim_right(state["formatted"])
        if openbracesuffix:
            state["formatted"] += " {"
        else:
            state["formatted"] += "\n"
            append_indent()
            state["formatted"] += "{"
        if ch2 != "\n":
            state["formatted"] += "\n"
        state["depth"] += 1

    def close_block():
        state["depth"] -= 1
        formatted = _trim_right(state["formatted"])
        if formatted and autosemicolon:
            last = formatted[-1]
            if last not in (";", "{"):
                formatted += ";"
        state["formatted"] = formatted + "\n"
        append_indent()
        state["formatted"] += "}"
        blocks.append(state["formatted"])
        state["formatted"] = ""

    def strip_trailing_blanks():
        """After a block comment, keep the linefeeds but start from the
        first column."""
        formatted = state["formatted"]
        while formatted and formatted[-1] in (" ", "\t"):
            formatted = formatted[:-1]
        state["formatted"] = formatted

    index = 0
    at_start = 0  # where the current at-rule starts in formatted
    mode = START
    comment = False
    quote = None
    while index < length:
        ch = style[index]
        ch2 = style[index + 1] if index + 1 < length else ""
        index += 1

        # Inside a string literal?
        if quote is not None:
            state["formatted"] += ch
            if ch == quote:
                quote = None
            elif ch == "\\" and ch2:
                # Don't treat an escaped character as the closing quote
                state["formatted"] += ch2
                index += 1
            continue

        # Starting a string literal?
        if _is_quote(ch):
            state["formatted"] += ch
            quote = ch
            continue

        # Comment
        if comment:
            state["formatted"] += ch
            if ch == "*" and ch2 == "/":
                comment = False
                state["formatted"] += ch2
                index += 1
            continue
        if ch == "/" and ch2 == "*":
            comment = True
            state["formatted"] += ch + ch2
            index += 1
            continue

        if mode == START:
            if not blocks and _is_whitespace(ch) and not state["formatted"]:
                continue
            # Copy white spaces and control characters
            if ch <= " " or ord(ch) >= 128:
                state["formatted"] += ch
                continue
            # Selector or at-rule
            if _is_name(ch) or ch == "@":
                # Clear trailing whitespaces and linefeeds.
                stripped = _trim_right(state["formatted"])
                if not stripped:
                    # Right after a block: a blank line as the separator.
                    if blocks:
                        state["formatted"] = "\n\n"
                elif stripped[-1] in ("}", ";"):
                    # After a ruleset or directive statement, one blank line.
                    state["formatted"] = stripped + "\n\n"
                else:
                    strip_trailing_blanks()
                at_start = len(state["formatted"])
                state["formatted"] += ch
                mode = AT_RULE if ch == "@" else SELECTOR
                continue

        if mode == AT_RULE:
            # ';' terminates a statement.
            if ch == ";":
                state["formatted"] += ch
                mode = START
                continue
            # '{' starts a block
            if ch == "{":
                rule = state["formatted"][at_start:].strip()
                open_block(ch2)
                mode = RULESET if rule == "@font-face" else BLOCK
                continue
            state["formatted"] += ch
            continue

        if mode == BLOCK:
            # Selector
            if _is_name(ch):
                stripped = _trim_right(state["formatted"])
                if not stripped:
                    if blocks:
                        state["formatted"] = "\n\n"
                elif stripped[-1] == "}":
                    # Insert blank line if necessary.
                    state["formatted"] = stripped + "\n\n"
                else:
                    strip_trailing_blanks()
                append_indent()
                state["formatted"] += ch
                mode = SELECTOR
                continue
            # '}' resets the state.
            if ch == "}":
                close_block()
                mode = START
                continue
            state["formatted"] += ch
            continue

        if mode == SELECTOR:
            # '{' starts the ruleset.
            if ch == "{":
                open_block(ch2)
                mode = RULESET
                continue
            # '}' resets the state.
            if ch == "}":
                close_block()
                mode = START
                continue
            state["formatted"] += ch
            continue

        if mode == RULESET:
            # '}' finishes the ruleset.
            if ch == "}":
                close_block()
                mode = BLOCK if state["depth"] > 0 else START
                continue
            # Make sure there is no blank line or trailing spaces in between
            if ch == "\n":
                state["formatted"] = _trim_right(state["formatted"]) + "\n"
                continue
            # property name
            if not _is_whitespace(ch):
                state["formatted"] = _trim_right(state["formatted"]) + "\n"
                append_indent()
                state["formatted"] += ch
                mode = PROPERTY
                continue
            state["formatted"] += ch
            continue

        if mode == PROPERTY:
            # ':' concludes the property.
            if ch == ":":
                state["formatted"] = _trim_right(state["formatted"]) + ": "
                mode = SEPARATOR if _is_whitespace(ch2) else EXPRESSION
                continue
            # '}' finishes the ruleset.
            if ch == "}":
                close_block()
                mode = BLOCK if state["depth"] > 0 else START
                continue
            state["formatted"] += ch
            continue

        if mode == SEPARATOR:
            # Non-whitespace starts the expression.
            if not _is_whitespace(ch):
                state["formatted"] += ch
                mode = EXPRESSION
                continue
            # Anticipate string literal.
            if _is_quote(ch2):
                mode = EXPRESSION
            continue

        if mode == EXPRESSION:
            # '}' finishes the ruleset.
            if ch == "}":
                close_block()
                mode = BLOCK if state["depth"] > 0 else START
                continue
            # ';' completes the declaration.
            if ch == ";":
                state["formatted"] = _trim_right(state["formatted"]) + ";\n"
                mode = RULESET
                continue
            state["formatted"] += ch
            if ch == "(" and state["formatted"][-4:-1] == "url":
                # URL starts with '(' and closes with ')'.
                mode = URL
            continue

        if mode == URL:
            # ')' finishes the URL (only if it is not escaped).
            if ch == ")" and not state["formatted"].endswith("\\"):
                state["formatted"] += ch
                mode = EXPRESSION
                continue

        # The default action is to copy the character (to prevent
        # infinite loop).
        state["formatted"] += ch

    return "".join(blocks) + state["formatted"]

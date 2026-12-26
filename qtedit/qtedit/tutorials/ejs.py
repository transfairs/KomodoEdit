"""The EJS in a tutorial's texts (tutorials.js parseMarkdown renders each
text with ko.snippets.EJS before its Markdown), without JavaScript.

The bundled tutorials use EJS for one thing: text per platform,
`<% if (require("sdk/system").platform == "darwin") { %> .. <% } else { %>
.. <% } %>` and `<%= require("sdk/system").platform == "darwin" ? "Cmd" :
"Ctrl" %>`. This renders that subset: if / else if / else blocks and
`<%= %>` / `<%- %>` output, over expressions made of string, number and
boolean literals, require("sdk/system").platform (Firefox's names:
"linux", "darwin", "winnt") and .name ("Komodo"), == != === !==, ! && ||,
?: and parentheses. Anything else raises EjsError, and the text is shown
as it is (as Komodo did when its EJS failed).
"""
import html
import re
import sys

__all__ = ["EjsError", "render", "platform_name"]


class EjsError(ValueError):
    pass


def platform_name(platform=None):
    """sdk/system's platform for sys.platform."""
    platform = platform or sys.platform
    if platform.startswith("win"):
        return "winnt"
    if platform == "darwin":
        return "darwin"
    return "linux" if platform.startswith("linux") else platform


_TOKEN_RE = re.compile(r"""
    \s*(?:
      (?P<string>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')
    | (?P<number>\d+(?:\.\d+)?)
    | (?P<system>require\s*\(\s*(?P<q>["'])sdk/system(?P=q)\s*\)\s*\.\s*(?P<attr>platform|name))
    | (?P<op>===|!==|==|!=|&&|\|\||[!?:()])
    | (?P<word>true|false|null|undefined)
    )""", re.VERBOSE)


def _tokens(expr, platform):
    pos = 0
    out = []
    expr = expr.strip()
    while pos < len(expr):
        match = _TOKEN_RE.match(expr, pos)
        if not match or match.end() == pos:
            raise EjsError(f"Unsupported EJS expression: {expr}")
        pos = match.end()
        if match.group("string"):
            body = match.group("string")[1:-1]
            out.append(("value", re.sub(r"\\(.)", r"\1", body)))
        elif match.group("number"):
            out.append(("value", float(match.group("number"))))
        elif match.group("system"):
            out.append(("value", platform if match.group("attr") == "platform" else "Komodo"))
        elif match.group("op"):
            out.append(("op", match.group("op")))
        else:
            out.append(("value", {"true": True, "false": False}.get(match.group("word"))))
        while pos < len(expr) and expr[pos].isspace():
            pos += 1
    return out


class _Expr:
    """A recursive descent evaluator: ternary > || > && > equality >
    unary ! > primary."""

    def __init__(self, tokens):
        self.tokens = tokens
        self.i = 0

    def peek(self):
        return self.tokens[self.i] if self.i < len(self.tokens) else (None, None)

    def take(self, op):
        if self.peek() == ("op", op):
            self.i += 1
            return True
        return False

    def parse(self):
        value = self.ternary()
        if self.i != len(self.tokens):
            raise EjsError("Unexpected text in an EJS expression")
        return value

    def ternary(self):
        cond = self.logical_or()
        if self.take("?"):
            yes = self.ternary()
            if not self.take(":"):
                raise EjsError("Expected ':'")
            no = self.ternary()
            return yes if cond else no
        return cond

    def logical_or(self):
        value = self.logical_and()
        while self.take("||"):
            other = self.logical_and()
            value = value or other
        return value

    def logical_and(self):
        value = self.equality()
        while self.take("&&"):
            other = self.equality()
            value = value and other
        return value

    def equality(self):
        value = self.unary()
        while True:
            kind, op = self.peek()
            if kind == "op" and op in ("==", "!=", "===", "!=="):
                self.i += 1
                other = self.unary()
                value = (value == other) if op in ("==", "===") else (value != other)
            else:
                return value

    def unary(self):
        if self.take("!"):
            return not self.unary()
        return self.primary()

    def primary(self):
        if self.take("("):
            value = self.ternary()
            if not self.take(")"):
                raise EjsError("Expected ')'")
            return value
        kind, value = self.peek()
        if kind != "value":
            raise EjsError("Expected a value")
        self.i += 1
        return value


def evaluate(expr, platform=None):
    return _Expr(_tokens(expr, platform or platform_name())).parse()


def _text(value):
    if value is None:
        return ""
    if value is True or value is False:
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


_TAG_RE = re.compile(r"<%([=-]?)(.*?)%>", re.DOTALL)
_IF_RE = re.compile(r"^if\s*\((.*)\)\s*\{$", re.DOTALL)
_ELSE_IF_RE = re.compile(r"^\}\s*else\s+if\s*\((.*)\)\s*\{$", re.DOTALL)
_ELSE_RE = re.compile(r"^\}\s*else\s*\{$")


def render(text, platform=None):
    """The text with its EJS done. Raises EjsError for EJS outside the
    subset."""
    if "<%" not in text:
        return text
    platform = platform or platform_name()
    out = []
    # Each open block: [any branch taken so far, this branch shown, outer shown]
    stack = []

    def showing():
        return all(level[1] for level in stack)
    pos = 0
    for match in _TAG_RE.finditer(text):
        if showing():
            out.append(text[pos:match.start()])
        pos = match.end()
        kind, code = match.group(1), match.group(2).strip()
        if kind:
            if showing():
                value = _text(evaluate(code, platform))
                out.append(html.escape(value, quote=False) if kind == "=" else value)
            continue
        if not code:
            continue
        m = _IF_RE.match(code)
        if m:
            cond = bool(evaluate(m.group(1), platform)) if showing() else False
            stack.append([cond, cond])
            continue
        m = _ELSE_IF_RE.match(code)
        if m:
            if not stack:
                raise EjsError("'else' without 'if'")
            level = stack[-1]
            outer = all(lv[1] for lv in stack[:-1])
            cond = (not level[0]) and outer and bool(evaluate(m.group(1), platform))
            level[1] = cond
            level[0] = level[0] or cond
            continue
        if _ELSE_RE.match(code):
            if not stack:
                raise EjsError("'else' without 'if'")
            level = stack[-1]
            level[1] = not level[0]
            level[0] = True
            continue
        if code == "}":
            if not stack:
                raise EjsError("'}' without 'if'")
            stack.pop()
            continue
        raise EjsError(f"Unsupported EJS: {code}")
    if "<%" in text[pos:]:
        raise EjsError("Unclosed EJS tag")
    if stack:
        raise EjsError("Unclosed EJS block")
    out.append(text[pos:])
    return "".join(out)

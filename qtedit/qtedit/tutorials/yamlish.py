"""The YAML a tutorial's meta information is written in (Komodo IDE
read it with js-yaml, contrib/yaml): a small, safe parser for the block
YAML tutorials use, so qtedit needs no YAML library.

Supported: block mappings (keys may contain spaces, or be quoted) and
sequences, "- key: value" items, nested at any indentation, plain,
single- and double-quoted scalars (also over several lines), literal
("|") and folded (">") block scalars with chomping indicators, simple
flow sequences and mappings ([a, b], {a: b}), comments, the core schema's
null, booleans, integers and floats, and js-yaml's "!!js/regexp /re/flags"
(a step's Validate), which becomes a JsRegExp. Anchors, aliases, other
tags and multiple documents are not.

Komodo doubled every newline before parsing a tutorial
(tool.value.replace(/\\n/g, "\\n\\n")) so that its folded (">") Summary,
Task and Success texts kept their line breaks for the Markdown in them.
That also put an empty line between the lines of every code block and
more indented line. load(markdown_blocks=True) gets the line breaks
without that: folded block scalars are read like literal ones.

Komodo bugs not copied:
- the doubled newlines' empty lines in code blocks and indented lines
  (see above).
"""
import re

__all__ = ["YamlError", "JsRegExp", "load"]


class YamlError(ValueError):
    """Invalid or unsupported YAML; line is 1-based (0 if unknown)."""

    def __init__(self, message, line=0):
        super().__init__(f"{message} (line {line})" if line else message)
        self.message = message
        self.line = line


class JsRegExp:
    """js-yaml's !!js/regexp: a JavaScript regular expression, matched
    with Python's re (the common subset; the "i", "m" and "s" flags)."""

    def __init__(self, source, flags=""):
        self.source = source
        self.flags = flags
        opts = 0
        if "i" in flags:
            opts |= re.IGNORECASE
        if "m" in flags:
            opts |= re.MULTILINE
        if "s" in flags:
            opts |= re.DOTALL
        try:
            self.regex = re.compile(source, opts)
        except re.error as exc:
            raise YamlError(f"Invalid regular expression /{source}/: {exc}") from exc

    def search(self, text):
        return self.regex.search(text) is not None

    def __eq__(self, other):
        return isinstance(other, JsRegExp) and (self.source, self.flags) == (other.source, other.flags)

    def __repr__(self):
        return f"JsRegExp(/{self.source}/{self.flags})"


_INT_RE = re.compile(r"[-+]?(0|[1-9][0-9]*)$")
_FLOAT_RE = re.compile(r"[-+]?(\.[0-9]+|[0-9]+(\.[0-9]*)?)([eE][-+]?[0-9]+)?$")
_BLOCK_HEADER_RE = re.compile(r"([|>])([+-]?)([1-9]?)([+-]?)\s*(#.*)?$")
_REGEXP_TAG = "!!js/regexp"


def _resolve(text):
    """The core schema's plain scalars."""
    if text in ("", "~", "null", "Null", "NULL"):
        return None
    if text in ("true", "True", "TRUE"):
        return True
    if text in ("false", "False", "FALSE"):
        return False
    if _INT_RE.match(text):
        return int(text)
    if _FLOAT_RE.match(text) and any(c.isdigit() for c in text):
        return float(text)
    return text


def _strip_comment(text):
    """A plain value without its " # comment"."""
    match = re.search(r"(^|\s)#", text)
    return (text[:match.start()] if match else text).rstrip()


class _Line:
    __slots__ = ("num", "indent", "text", "raw")

    def __init__(self, num, raw):
        self.num = num
        self.raw = raw
        stripped = raw.lstrip(" ")
        self.indent = len(raw) - len(stripped)
        self.text = stripped.rstrip()


def _blank(line):
    return not line.text or line.text.startswith("#")


class _Parser:
    def __init__(self, text, markdown_blocks):
        self.lines = [_Line(num, raw) for num, raw in enumerate(text.splitlines(), 1)]
        self.pos = 0
        self.markdown_blocks = markdown_blocks

    # -- helpers -----------------------------------------------------------

    def skip_blank(self):
        while self.pos < len(self.lines) and _blank(self.lines[self.pos]):
            self.pos += 1

    def peek(self):
        self.skip_blank()
        return self.lines[self.pos] if self.pos < len(self.lines) else None

    def check_tabs(self, line):
        if line.raw[line.indent:line.indent + 1] == "\t":
            raise YamlError("Tabs can't be used for indentation", line.num)

    # -- nodes -------------------------------------------------------------

    def document(self):
        line = self.peek()
        if line is None:
            return None
        if line.text == "---":
            self.pos += 1
            line = self.peek()
            if line is None:
                return None
        value = self.node(line.indent)
        line = self.peek()
        if line is not None:
            if line.text in ("---", "..."):
                raise YamlError("Only one document is supported", line.num)
            raise YamlError("Unexpected indentation", line.num)
        return value

    def node(self, indent):
        """The block node whose first line is at the current position,
        indented `indent`."""
        line = self.peek()
        self.check_tabs(line)
        if line.text == "-" or line.text.startswith("- "):
            return self.sequence(line.indent)
        if self.split_key(line.text) is not None:
            return self.mapping(line.indent)
        return self.scalar_lines(line.text, line.num, indent - 1)

    def sequence(self, indent):
        result = []
        while True:
            line = self.peek()
            if line is None or line.indent < indent:
                return result
            self.check_tabs(line)
            if line.indent > indent:
                raise YamlError("Unexpected indentation", line.num)
            if not (line.text == "-" or line.text.startswith("- ")):
                if line.indent == indent and self.split_key(line.text) is not None:
                    return result  # a mapping's next key after "key:\n- item"
                raise YamlError("Expected a list item ('- ')", line.num)
            rest = line.text[1:]
            content = rest.lstrip(" ")
            item_indent = indent + 1 + (len(rest) - len(content))
            if not content or content.startswith("#"):
                self.pos += 1
                following = self.peek()
                if following is None or following.indent <= indent:
                    result.append(None)
                else:
                    result.append(self.node(following.indent))
                continue
            result.append(self.inline_node(line, content, item_indent, indent))

    def inline_node(self, line, content, content_indent, parent_indent):
        """A node starting after "- " (at column content_indent)."""
        if content == "-" or content.startswith("- "):
            # "- - x": a nested sequence; parse it as if on its own line.
            self.lines[self.pos] = _Line(line.num, " " * content_indent + content)
            return self.sequence(content_indent)
        if self.split_key(content) is not None:
            self.lines[self.pos] = _Line(line.num, " " * content_indent + content)
            return self.mapping(content_indent)
        self.pos += 1
        return self.value(content, line.num, parent_indent)

    def mapping(self, indent):
        result = {}
        while True:
            line = self.peek()
            if line is None or line.indent < indent:
                return result
            self.check_tabs(line)
            if line.indent > indent:
                raise YamlError("Unexpected indentation", line.num)
            split = self.split_key(line.text)
            if split is None:
                if line.text == "-" or line.text.startswith("- "):
                    raise YamlError("A list item where a key was expected", line.num)
                raise YamlError("Expected 'key: value'", line.num)
            key, rest = split
            self.pos += 1
            rest = rest.strip()
            if not rest or rest.startswith("#"):
                following = self.peek()
                if following is None or following.indent < indent:
                    result[key] = None
                elif following.indent == indent:
                    if following.text == "-" or following.text.startswith("- "):
                        result[key] = self.sequence(indent)
                    else:
                        result[key] = None
                else:
                    result[key] = self.node(following.indent)
                continue
            result[key] = self.value(rest, line.num, indent)

    def split_key(self, text):
        """(key, rest) of a "key: value" line, else None."""
        if text[:1] in ('"', "'"):
            end = self._quote_end(text, 0)
            if end is None or not re.match(r"\s*:(\s|$)", text[end + 1:]):
                return None
            key = self.quoted(text[:end + 1], 0)
            rest = text[end + 1:].lstrip()[1:]
            return key, rest
        if text[:1] in ("[", "{", "|", ">", "!", "&", "*", "#", "%", "@", "`"):
            return None
        match = re.match(r"(.*?):(\s|$)", text)
        if not match:
            return None
        key = match.group(1).rstrip()
        if not key or "#" in key and re.search(r"\s#", key):
            return None
        return key, text[match.end():]

    @staticmethod
    def _quote_end(text, start):
        quote = text[start]
        i = start + 1
        while i < len(text):
            if quote == '"' and text[i] == "\\":
                i += 2
                continue
            if text[i] == quote:
                if quote == "'" and text[i + 1:i + 2] == "'":
                    i += 2
                    continue
                return i
            i += 1
        return None

    # -- scalars -----------------------------------------------------------

    def value(self, text, num, parent_indent):
        """A value given after "key:" or "- " on line `num` (the current
        position is the line after it)."""
        if text.startswith(_REGEXP_TAG):
            source = _strip_comment(text[len(_REGEXP_TAG):]).strip()
            if source[:1] in ('"', "'"):
                source = self.quoted(source, num)
            match = re.match(r"/(.*)/([gimsuy]*)$", source, re.DOTALL)
            if not match:
                raise YamlError("Expected /regexp/flags after !!js/regexp", num)
            return JsRegExp(match.group(1), match.group(2))
        if text.startswith("!"):
            raise YamlError(f"Unsupported tag {text.split()[0]}", num)
        if text[:1] in ("&", "*"):
            raise YamlError("Anchors and aliases are not supported", num)
        header = _BLOCK_HEADER_RE.match(text)
        if header:
            return self.block_scalar(header, num, parent_indent)
        if text[:1] in ('"', "'"):
            return self.quoted_lines(text, num, parent_indent)
        if text[:1] in ("[", "{"):
            return self.flow(text, num, parent_indent)
        return self.scalar_lines(text, num, parent_indent)

    def continuation(self, parent_indent):
        """The following lines more indented than the parent, for a
        multi-line plain or quoted scalar (empty lines as "")."""
        lines = []
        while self.pos < len(self.lines):
            line = self.lines[self.pos]
            if not line.text:
                lines.append("")
                self.pos += 1
                continue
            if line.indent <= parent_indent or line.text.startswith("#"):
                break
            lines.append(line.text)
            self.pos += 1
        while lines and lines[-1] == "":
            lines.pop()
        return lines

    @staticmethod
    def fold(lines):
        """Flow folding: line breaks become spaces, empty lines newlines."""
        out = ""
        pending_empty = 0
        for i, text in enumerate(lines):
            if text == "":
                pending_empty += 1
                continue
            if i and out:
                out += "\n" * pending_empty if pending_empty else " "
            out += text
            pending_empty = 0
        return out

    def scalar_lines(self, text, num, parent_indent):
        first = _strip_comment(text)
        if first != text.rstrip():
            # A comment ends a plain scalar.
            return _resolve(first)
        if self.pos < len(self.lines) and self.lines[self.pos].num == num:
            self.pos += 1
        rest = []
        for item in self.continuation(parent_indent):
            if self.split_key(item) is not None and not rest:
                raise YamlError("Unexpected 'key: value' in a text", num + 1)
            rest.append(_strip_comment(item) if item else "")
        if not rest:
            return _resolve(first)
        return self.fold([first] + rest)

    def quoted_lines(self, text, num, parent_indent):
        end = self._quote_end(text, 0)
        if end is not None:
            trailing = text[end + 1:].strip()
            if trailing and not trailing.startswith("#"):
                raise YamlError("Unexpected text after a quoted string", num)
            return self.quoted(text[:end + 1], num)
        # The string goes on in the following lines.
        parts = [text]
        while self.pos < len(self.lines):
            line = self.lines[self.pos]
            self.pos += 1
            parts.append(line.text)
            joined = "\n".join(parts)
            end = self._quote_end(joined, 0)
            if end is not None:
                trailing = joined[end + 1:].strip()
                if trailing and not trailing.startswith("#"):
                    raise YamlError("Unexpected text after a quoted string", line.num)
                inner = joined[1:end].split("\n")
                folded = self.fold([s.strip() for s in inner])
                return self.quoted(text[0] + folded + text[0], num)
        raise YamlError("Unterminated quoted string", num)

    @staticmethod
    def quoted(text, num):
        quote, body = text[0], text[1:-1]
        if quote == "'":
            return body.replace("''", "'")
        out = []
        i = 0
        escapes = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "/": "/", "0": "\0",
                   "b": "\b", "f": "\f", "e": "\x1b", " ": " ", "a": "\a", "v": "\v", "N": "\x85",
                   "_": "\xa0", "L": "\u2028", "P": "\u2029"}
        while i < len(body):
            c = body[i]
            if c != "\\":
                out.append(c)
                i += 1
                continue
            nxt = body[i + 1:i + 2]
            if nxt in escapes:
                out.append(escapes[nxt])
                i += 2
            elif nxt in ("x", "u", "U"):
                size = {"x": 2, "u": 4, "U": 8}[nxt]
                digits = body[i + 2:i + 2 + size]
                try:
                    out.append(chr(int(digits, 16)))
                except ValueError:
                    raise YamlError(f"Invalid escape \\{nxt}{digits}", num) from None
                i += 2 + size
            else:
                raise YamlError(f"Invalid escape \\{nxt}", num)
        return "".join(out)

    def block_scalar(self, header, num, parent_indent):
        chomp = header.group(2) or header.group(4)
        explicit = header.group(3)
        folded = header.group(1) == ">" and not self.markdown_blocks
        raw = []
        content_indent = parent_indent + int(explicit) + 1 if explicit else None
        while self.pos < len(self.lines):
            line = self.lines[self.pos]
            if not line.raw.strip():
                raw.append(None)  # an empty line
                self.pos += 1
                continue
            if content_indent is None:
                if line.indent <= parent_indent:
                    break
                content_indent = line.indent
            if line.indent < content_indent:
                break
            raw.append(line.raw[content_indent:].rstrip("\r"))
            self.pos += 1
        trailing = 0
        while raw and raw[-1] is None:
            raw.pop()
            trailing += 1
        lines = ["" if r is None else r for r in raw]
        if folded:
            text = self.fold_block(lines)
        else:
            text = "\n".join(lines)
        if not lines:
            return "" if chomp != "+" else "\n" * trailing
        if chomp == "-":
            return text
        if chomp == "+":
            return text + "\n" + "\n" * trailing
        return text + "\n"

    @staticmethod
    def fold_block(lines):
        """A folded block scalar's folding: lines of text are joined with
        spaces, except around more indented lines and over empty ones."""
        out = []
        prev_more = True
        pending_empty = 0
        for i, text in enumerate(lines):
            if text == "":
                pending_empty += 1
                continue
            more = text[:1] in (" ", "\t")
            if i and out:
                if pending_empty:
                    out.append("\n" * (pending_empty + (1 if more or prev_more else 0)))
                elif more or prev_more:
                    out.append("\n")
                else:
                    out.append(" ")
            elif pending_empty:
                out.append("\n" * pending_empty)
            out.append(text)
            prev_more = more
            pending_empty = 0
        return "".join(out)

    # -- flow collections ---------------------------------------------------

    def flow(self, text, num, parent_indent):
        source = text
        while True:
            try:
                value, end = _Flow(source, num).parse(0)
            except _Incomplete:
                if self.pos >= len(self.lines) or self.lines[self.pos].indent <= parent_indent \
                        and self.lines[self.pos].text:
                    raise YamlError("Unterminated flow collection", num) from None
                source += " " + self.lines[self.pos].text
                self.pos += 1
                continue
            rest = source[end:].strip()
            if rest and not rest.startswith("#"):
                raise YamlError("Unexpected text after a flow collection", num)
            return value


class _Incomplete(Exception):
    pass


class _Flow:
    def __init__(self, text, num):
        self.text = text
        self.num = num

    def ws(self, i):
        while i < len(self.text) and self.text[i] in " \t":
            i += 1
        return i

    def parse(self, i):
        i = self.ws(i)
        if i >= len(self.text):
            raise _Incomplete()
        c = self.text[i]
        if c == "[":
            items = []
            i = self.ws(i + 1)
            while True:
                if i >= len(self.text):
                    raise _Incomplete()
                if self.text[i] == "]":
                    return items, i + 1
                value, i = self.parse(i)
                items.append(value)
                i = self.ws(i)
                if i >= len(self.text):
                    raise _Incomplete()
                if self.text[i] == ",":
                    i = self.ws(i + 1)
                elif self.text[i] != "]":
                    raise YamlError("Expected ',' or ']'", self.num)
        if c == "{":
            items = {}
            i = self.ws(i + 1)
            while True:
                if i >= len(self.text):
                    raise _Incomplete()
                if self.text[i] == "}":
                    return items, i + 1
                key, i = self.scalar(i, ":,}")
                i = self.ws(i)
                value = None
                if i < len(self.text) and self.text[i] == ":":
                    value, i = self.parse(i + 1)
                    i = self.ws(i)
                items[key] = value
                if i >= len(self.text):
                    raise _Incomplete()
                if self.text[i] == ",":
                    i = self.ws(i + 1)
                elif self.text[i] != "}":
                    raise YamlError("Expected ',' or '}'", self.num)
        return self.scalar(i, ",]}")

    def scalar(self, i, stops):
        if self.text[i] in ('"', "'"):
            end = _Parser._quote_end(self.text, i)
            if end is None:
                raise _Incomplete()
            return _Parser.quoted(self.text[i:end + 1], self.num), end + 1
        start = i
        while i < len(self.text) and self.text[i] not in stops:
            if self.text[i] == ":" and ":" in stops and (i + 1 >= len(self.text) or self.text[i + 1] in " ,}]"):
                break
            i += 1
        return _resolve(self.text[start:i].strip()), i


def load(text, markdown_blocks=False):
    """The value of the YAML document `text` (None for an empty one).
    Raises YamlError."""
    return _Parser(text.replace("\r\n", "\n").replace("\r", "\n"), markdown_blocks).document()

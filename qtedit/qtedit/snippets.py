"""Inserting a toolbox snippet: Komodo's peSnippet.js snippetInsert and
snippetInsertImpl (Komodo 12.10, src/chrome/komodo/content/project/).

The snippet's text goes through the bracketed interpolation ("[[%s]]",
"[[%w]]", "[[%(ask:...)]]"), "%w" codes select the word at the caret,
"%%" becomes "%", line ends follow the buffer, "indent_relative" indents
the lines under the caret's line, the "!@#_anchor"/"!@#_currentPos"
markers give the selection ("set_selection"), and tabstops become fields
(qtedit.tabstops).

EJS snippets ("treat_as_ejs") run their JavaScript through the `ejs`
renderer the caller gives (_textFromEJSTemplate with ko.snippets.EJS;
the main window's is js_macros.render_ejs); without one they are refused
with a message. A snippet's EJS may reject it (ko.snippets.RejectedSnippet);
an error in it is shown as Komodo did ("Error in snippet") and inserts
nothing.

Differences: a cancelled "ask" query inserts nothing (Komodo inserts the
uninterpolated text), and without "set_selection" the caret goes after
the inserted text (Komodo counts the snippet's markup too).
"""
import re
from dataclasses import dataclass

from qtedit import interpolate, tabstops

ANCHOR_MARKER = "!@#_anchor"
CURRENTPOS_MARKER = "!@#_currentPos"
_WRAPS_SELECTION_RE = re.compile(r"\[\[%[sS]\]\]")
_WORD_CODE_RE = re.compile(r"%\(?[wW]")
_LEADING_WS_RE = re.compile(r"^(\s+)(.*)")
_EOL_RE = re.compile(r"\r\n|\n|\r")
_WORD_CHAR_RE = re.compile(r"\w")


class RejectedSnippet(Exception):
    """ko.snippets.RejectedSnippet: insertion deliberately suppressed."""


class EjsError(Exception):
    """An EJS snippet's JavaScript failed: `line` is the line of the
    snippet text it failed on, when known."""

    def __init__(self, message, line=None):
        super().__init__(message)
        self.line = line


# ko.snippets.invokedExplicitly: False while an abbreviation is inserted
# (abbrev.js insertAbbrevSnippet), which ko.snippets.rightOfFirstKeyword
# looks at.
invoked_explicitly = True
_EJS_MARKER_RE = re.compile(r"(<%)((?:(?!%>)[\s\S])*?)(" + re.escape(ANCHOR_MARKER) + "|"
                            + re.escape(CURRENTPOS_MARKER) + r")([\s\S]*?)(%>)")


def _true(value):
    return str(value).lower() == "true"


@dataclass
class Snippet:
    name: str
    value: str
    set_selection: bool = False
    indent_relative: bool = False
    treat_as_ejs: bool = False
    auto_abbreviation: bool = False
    language: str = ""

    @classmethod
    def from_data(cls, name, value, data):
        """From a .komodotool's fields (Komodo writes "true"/"false")."""
        return cls(name=name, value=value,
                   set_selection=_true(data.get("set_selection")),
                   indent_relative=_true(data.get("indent_relative")),
                   treat_as_ejs=_true(data.get("treat_as_ejs")),
                   auto_abbreviation=_true(data.get("auto_abbreviation")),
                   language=data.get("language") or "")


def detabify(s, tab_width):
    """_detabify: leading tabs as spaces."""
    if tab_width <= 0:
        return s
    out = []
    col = 0
    for i, c in enumerate(s):
        if c == " ":
            out.append(c)
            col += 1
        elif c == "\t":
            need = tab_width - col % tab_width
            col += need
            out.append(" " * need)
        else:
            out.append(s[i:])
            break
    return "".join(out)


def _eol(ed):
    mode = ed.eOLMode()
    return ("\r\n", "\r", "\n")[mode] if 0 <= mode <= 2 else "\n"


def _char_at(ed, pos):
    if pos < 0 or pos >= ed.length():
        return ""
    return ed.textRange(pos, ed.positionAfter(pos))


def _text(ed, start, end):
    return ed.textRange(start, end) if end > start else ""


def insert(ed, snippet, prefs=None, project=None, parent=None, alert=None, notify=None, ask=None, ejs=None):
    """snippetInsert: in one undo step, unless the snippet leaves the
    caret in a linked tabstop field (which keeps the group open).
    Returns whether that happened, or None when the snippet was refused
    or its interpolation cancelled. ejs(text) renders an EJS snippet's
    text (raising RejectedSnippet or EjsError)."""
    alert = alert or (lambda message, text=None: None)
    notify = notify or (lambda message: None)
    tabstops.clear_info(ed)
    ed.beginUndoAction()
    entered = False
    try:
        try:
            entered = _insert(ed, snippet, prefs, project, parent, alert, notify, ask, ejs)
        except RejectedSnippet as ex:
            reason = f": {ex}" if str(ex) else ""
            notify(f"Insertion of snippet '{snippet.name}' deliberately suppressed{reason}")
            return None
        except interpolate.InterpolationCancelled:
            return None
    finally:
        if not entered:
            ed.endUndoAction()
    return entered


def text_from_ejs(text, ejs, snippet, alert):
    """_textFromEJSTemplate: the selection markers moved out of the EJS
    tags they are in, then the text rendered (EOLs as "\\n")."""
    while True:
        moved = _EJS_MARKER_RE.sub(r"\1\2\4\5\3", text, count=1)
        if moved == text:
            break
        text = moved
    try:
        return ejs(_EOL_RE.sub("\\n", text))
    except EjsError as ex:
        details = f"{ex}\nIn snippet: {snippet.name}"
        if ex.line is not None:
            details += f"\nNear line#: {ex.line}"
        alert(details, None)
        raise RejectedSnippet("Error in snippet") from ex


def _insert(ed, snippet, prefs, project, parent, alert, notify, ask, ejs=None):
    view_data = interpolate.view_data_for(ed, project)
    text = snippet.value
    eol = _eol(ed)
    has_tabstops = tabstops.text_has_tabstops(text)
    if has_tabstops:
        tabstops.clear_info(ed)
    if ed.selectionEmpty() and _WORD_CODE_RE.search(text):
        # "%w" without a selection: select the word at the caret.
        if _WORD_CHAR_RE.match(_char_at(ed, ed.positionBefore(ed.currentPos()))):
            ed.wordLeft()
        while _WORD_CHAR_RE.match(_char_at(ed, ed.currentPos())):
            ed.wordPartRightExtend()
    try:
        text = interpolate.interpolate([], [text], title=snippet.name, prefs=prefs, parent=parent,
                                       ask=ask, **view_data)[0]
    except interpolate.InterpolationError as ex:
        notify(f"Could not perform interpolation: {ex}")
    if snippet.treat_as_ejs and "<%" in text:
        if ejs is None:
            raise RejectedSnippet("EJS snippets are not supported here")
        text = text_from_ejs(text, ejs, snippet, alert)
    text = _EOL_RE.sub(eol, text)
    wraps_selection = bool(_WRAPS_SELECTION_RE.search(text))
    text = text.replace("%%", "%")

    caret = ed.currentPos()
    line_start = ed.positionFromLine(ed.lineFromPosition(caret))
    match = _LEADING_WS_RE.match(_text(ed, line_start, caret))
    use_tabs = bool(ed.useTabs())
    tab_width = ed.tabWidth()
    indent_width = ed.indent() or tab_width
    base_indent = detabify(match.group(1), tab_width) if match else ""

    if wraps_selection and not view_data.get("selection"):
        alert("Error inserting snippet: The snippet expects a selection, but there is none.")
        return False

    remaining = None
    if snippet.indent_relative:
        current, anchor = ed.currentPos(), ed.anchor()
        if current != anchor:
            # The snippet may have absorbed the selection.
            ed.replaceSel("")
            current = anchor = ed.currentPos()
        insertion = current
        line_end = ed.lineEndPosition(ed.lineFromPosition(current))
        remaining = _text(ed, anchor, line_end)
        ed.setTargetRange(current, line_end)
        ed.replaceTarget("")
        lines = text.split(eol)
        for i in range(1, len(lines)):
            m = _LEADING_WS_RE.match(lines[i])
            if m:
                whitespace = base_indent + m.group(1)
                while "\t" in whitespace:
                    # A tab as the spaces to the next indent stop.
                    at = whitespace.index("\t")
                    whitespace = (whitespace[:at] + " " * (indent_width - at % indent_width)
                                  + whitespace[at + 1:])
                lines[i] = whitespace + m.group(2)
            else:
                lines[i] = base_indent + lines[i]
            if use_tabs:
                rest = lines[i].lstrip()
                indent = lines[i][:len(lines[i]) - len(rest)]
                lines[i] = indent.replace(" " * tab_width, "\t") + rest
        text = eol.join(lines)
    else:
        ed.replaceSel("")
        insertion = ed.currentPos()

    anchor_at = text.find(ANCHOR_MARKER)
    current_at = text.find(CURRENTPOS_MARKER)
    if anchor_at != -1 and current_at != -1:
        if anchor_at < current_at:
            text = text.replace(ANCHOR_MARKER, "", 1)
            current_at = text.find(CURRENTPOS_MARKER)
            text = text.replace(CURRENTPOS_MARKER, "", 1)
        else:
            text = text.replace(CURRENTPOS_MARKER, "", 1)
            anchor_at = text.find(ANCHOR_MARKER)
            text = text.replace(ANCHOR_MARKER, "", 1)
    else:
        anchor_at = current_at = 0

    try:
        tree = tabstops.parse(text)
    except tabstops.LiveTextParserError as ex:
        alert(ex.message, ex.snippet)
        return False
    for warning in tree.warnings:
        alert(warning)
    if remaining:
        ed.insertText(insertion, remaining)
    inserted = tabstops.insert(ed, insertion, tree)

    if has_tabstops:
        ed.setSel(insertion, insertion)
        tabstops.set_table(ed, tree)
        ed.endUndoAction()
        tabstops.move_to_next(ed)
        return True
    if snippet.set_selection:
        ed.setSel(ed.positionRelative(insertion, anchor_at), ed.positionRelative(insertion, current_at))
    else:
        ed.setSel(insertion + inserted, insertion + inserted)
    return False

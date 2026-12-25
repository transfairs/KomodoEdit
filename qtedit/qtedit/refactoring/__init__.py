"""Refactoring, Komodo IDE's src/modules/refactoring for qtedit.

Code > Refactoring and the editor's context menu offer:

- Rename Variable (cmd_refactoring_renameVariable, Ctrl+K Ctrl+V): the
  uses of the variable at the caret inside the scope it is defined in
  become one multiple selection, so typing renames them all.
- Extract Method (cmd_refactoring_extractMethod, Ctrl+K Ctrl+M): the
  selected lines move into a new function or method, called where they
  were, with the variables they read passed in and the ones they set
  returned.
- Rename Class Member (cmd_refactoring_renameClassMember): the
  attribute at the caret renamed in the files under a directory, each
  change confirmed in a list first (or all at once).

Python, Python 3, JavaScript, Node.js, PHP, Perl and Ruby take part, as
in Komodo; the language services (koRefactoringLanguageServiceBase.py
and the ko*RefactoringLangSvc.py components) are in langs.py, the
commands in controller.py, the Rename Class Member windows in
rename_member.py.

The services work on the buffer's bytes as one string whose indices are
Scintilla's byte positions (see encode_bytes) and on the styles qtedit
lexed: its common style numbers, or for a UDL language (PHP) the UDL
ones Komodo's PHP service expects.
"""
import re
from dataclasses import dataclass

from qtedit import keybindings

# koIRefactorVariableInfo
UNDEFINED = 0x01
USED_BEFORE_SELECTION = 0x02
USED_IN_SELECTION = 0x04
USED_AFTER_SELECTION = 0x08
USED_AS_PARAMETER_NAME = 0x10
DEFINED_BEFORE_SELECTION = 0x20
DEFINED_IN_SELECTION = 0x40
DEFINED_AFTER_SELECTION = 0x80
NUM_USAGE_BITS = 8
USAGE_BITS = 0xff

USED_SOMEWHERE = USED_BEFORE_SELECTION | USED_IN_SELECTION | USED_AFTER_SELECTION
DEFINED_SOMEWHERE = DEFINED_BEFORE_SELECTION | DEFINED_IN_SELECTION | DEFINED_AFTER_SELECTION

# qtedit's common style numbers (schemes.STYLE_COMMON_NAMES).
STYLE_COMMENTS = 1
STYLE_STRINGS = 2
STYLE_KEYWORDS = 4
STYLE_FUNCTIONS = 5
STYLE_CLASSES = 6
STYLE_OPERATORS = 7
STYLE_VARIABLES = 8
STYLE_IDENTIFIERS = 19
DEFAULT_STYLES = (0, 32)  # nothing lexed yet, STYLE_DEFAULT

# prefs: refactoring.js onLoad's defaults.
PREF_IN_STRINGS = "refactoring.renameVariable_in_strings"
PREF_IN_COMMENTS = "refactoring.renameVariable_in_comments"
PREF_DEFAULTS = {PREF_IN_STRINGS: False, PREF_IN_COMMENTS: True}

CATEGORY = "refactoring"

# refactoring.properties
MSG_ONE_HIT = "Changing only one hit at line %s"
MSG_HITS = "Changing %s hits from line %s - %s"
MSG_NOT_FULL_NAME = ("The current selection doesn't correspond to a full variable name. Komodo probably "
                     "won't find what you expect. Just click anywhere on the name.")
MSG_DOCUMENT_CHANGED = "Document changed, not finishing %s"
MSG_NO_SUPPORT = "Language %s doesn't support refactoring"
MSG_NOT_A_VARIABLE = "Refactoring: '%s' is not a valid variable name"
MSG_EXTRACT_METHOD = "Refactoring: ExtractMethod: "
MSG_RENAME_MEMBER = "Refactoring: RenameClassMember:"
MSG_RENAME_VARIABLE = "Refactoring: RenameVariable:"
MSG_REMOTE = "Remote files can't be refactored (for file '%s')."
MSG_CLOSE_RENAME = "Close the current Rename Class Member window?"
MSG_RENAME_IN_PROGRESS = "Rename Class Member in Progress"

COMMANDS = {
    "cmd_refactoring_renameClassMember": "Refactoring: Rename the current class member",
    "cmd_refactoring_renameVariable": "Refactoring: Rename the current variable",
    "cmd_refactoring_extractMethod": "Refactoring: Extract a Method",
}
for _command, _description in COMMANDS.items():
    keybindings.register_description(_command, _description)


class RefactoringError(Exception):
    """RefactoringException: why a refactoring can't go ahead."""


@dataclass
class VariableInfo:
    """koIRefactorVariableInfo: a name, its usage flags and, above
    NUM_USAGE_BITS, the byte position of its first use."""
    name: str
    flags: int

    @property
    def pos(self):
        return self.flags >> NUM_USAGE_BITS

    @property
    def usage(self):
        return self.flags & USAGE_BITS


def make_variable(word, flags):
    return VariableInfo(decode_word(word), flags)


# -- the buffer as the services see it ------------------------------------

_HIGH = 0x100  # bytes >= 0x80 become U+0180..U+01FF, all of them letters


def encode_bytes(data):
    """UTF-8 bytes as a str with one character per byte: ASCII as
    itself, every other byte a Latin letter, so that \\w runs over a
    multibyte identifier whole and string indices are byte positions
    (Komodo's services ran on Python 2 byte strings)."""
    return "".join(chr(b) if b < 0x80 else chr(_HIGH + b) for b in data)


def decode_word(text):
    """The real text of a slice of encode_bytes' string."""
    if all(ord(c) < 0x80 for c in text):
        return text
    data = bytes(ord(c) - _HIGH if ord(c) >= 0x180 else ord(c) for c in text)
    return data.decode("utf-8", "replace")


def byte_length(text):
    return len(text.encode("utf-8"))


def styled_text(editor, udl=False):
    """(text, styles): the buffer's bytes as encode_bytes gives them and
    one style per byte; with udl the UDL style numbers."""
    data = editor.getBytes(0, editor.length()).data() if hasattr(editor, "getBytes") \
        else editor.current_text().encode("utf-8")
    text = encode_bytes(data)
    if udl and hasattr(editor, "_udl_runs"):
        starts, runs = editor._udl_runs
        styles = [0] * len(data)
        for index, start in enumerate(starts):
            end = starts[index + 1] if index + 1 < len(starts) else len(data)
            styles[start:end] = [runs[index]] * (min(end, len(data)) - start)
        return text, styles
    return text, [editor.styleAt(pos) for pos in range(len(data))]


def position_from_line(scimoz, line):
    """positionFromLine, the document's length past its last line."""
    if line >= scimoz.lineCount:
        return scimoz.length
    return scimoz.positionFromLine(line)


def get_line(scimoz, line):
    """getLine(line)'s text, with its EOL."""
    return scimoz.getTextRange(scimoz.positionFromLine(line), position_from_line(scimoz, line + 1))


def border_start(ptn):
    if ptn[0].isalnum() or ptn[0] == "_":
        return "\\b" + ptn
    return r"(?:^|(?<=\W))" + ptn


def border_end(ptn):
    if ptn[-1].isalnum() or ptn[-1] == "_":
        return ptn + "\\b"
    return ptn + r"(?=$|\W)"


def split_lines(text):
    """splitlines(True) on EOLs only (\\n, \\r\\n, \\r)."""
    return re.findall(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$", text)


class LanguageService:
    """KoRefactoringLanguageServiceBase: what every language shares. A
    language without refactoring support is a plain instance."""
    language_name = None
    supports_refactoring = False
    # (token text, style) pairs that put an attribute after them; the
    # styles are qtedit's common ones, as the editor has them.
    attribute_delimiters = ()
    # Whether the service reads the UDL style numbers (PHP).
    udl = False

    _eol_re = re.compile(r"(\n|\r\n?)")
    _leading_ws_re = re.compile(r"(\s*)")
    _leading_required_ws_re = re.compile(r"(\s+)")
    _line_matcher_re = re.compile(r"(\s*)(.*?)(\s*)\Z", re.DOTALL)
    is_empty_re = re.compile(r"^\s*(?:#.*)?$")

    def __init__(self):
        self.bytes = ""
        self.styles = []
        self.selectionStart = self.selectionEnd = 0
        self.lineStart = self.lineEnd = 0

    # Selections --------------------------------------------------------
    def adjust_start_position(self, scimoz, pos):
        """adjustStartPosition: a selection starting in a line's leading
        white-space starts at the line; one starting after its text, at
        the next line."""
        line_num = scimoz.lineFromPosition(pos)
        line_start_pos = scimoz.positionFromLine(line_num)
        column = pos - line_start_pos
        if column == 0:
            return pos
        line_text = encode_bytes(get_line(scimoz, line_num).encode("utf-8"))
        matcher = self._line_matcher_re.match(line_text)
        if not line_text[:column].strip():
            return line_start_pos
        if (line_num < scimoz.lineCount - 1
                and column >= len(matcher.group(1)) + len(matcher.group(2))):
            return scimoz.positionFromLine(line_num + 1)
        return pos

    def adjust_end_position(self, scimoz, pos):
        """adjustEndPosition: a selection ending in a line's leading
        white-space ends with the line before; one ending in its
        trailing white-space, at the line's end."""
        line_num = scimoz.lineFromPosition(pos)
        line_start_pos = scimoz.positionFromLine(line_num)
        column = pos - line_start_pos
        if column == 0:
            if line_num == 0:
                return 0
            return scimoz.getLineEndPosition(line_num - 1)
        line_text = encode_bytes(get_line(scimoz, line_num).encode("utf-8"))
        matcher = self._line_matcher_re.match(line_text)
        if not line_text[:column].strip():
            if line_num == 0:
                return 0
            return scimoz.getLineEndPosition(line_num - 1)
        if column >= len(matcher.group(1)) + len(matcher.group(2)):
            return scimoz.getLineEndPosition(line_num)
        return pos

    # Extract Method ----------------------------------------------------
    def load(self, editor, selection_start, selection_end):
        """getStyledText(0, length): the bytes and styles the checks read."""
        self.bytes, self.styles = styled_text(editor, self.udl)
        self.selectionStart = selection_start
        self.selectionEnd = selection_end

    def categorize_variables(self, scimoz, editor, selection_start, selection_end):
        """categorizeVariables, its first half: the structure checks
        (raising RefactoringError) and the names in the selection, for
        find_all_hits once the section around it is known."""
        raise RefactoringError("categorizeVariables not implemented for %s" % (self.language_name,))

    def find_all_hits(self, words, section_start_line, section_end_line, scimoz):
        raise NotImplementedError

    def extract_method(self, scimoz, selection_start, selection_end, section_line_start, target_name,
                       in_vars, out_vars, first_use_out_vars):
        """extractMethod: the new method's and its call's (start, end,
        start, end) byte positions afterwards."""
        return self.extract_method_aux(scimoz, selection_start, selection_end, section_line_start,
                                       target_name, list(in_vars), list(out_vars), list(first_use_out_vars))

    def extract_method_aux(self, *args):
        raise RefactoringError("Extract Method isn't available for %s" % (self.language_name,))

    def finish_extracting_method(self, scimoz, selection_start, selection_end, new_block, calling_line,
                                 new_block_target_pos):
        scimoz.beginUndoAction()
        try:
            scimoz.targetStart = selection_start
            scimoz.targetEnd = selection_end
            scimoz.replaceTarget(calling_line)
            scimoz.insertText(new_block_target_pos, new_block)
        finally:
            scimoz.endUndoAction()
        new_block_len = byte_length(new_block)
        return [new_block_target_pos, new_block_target_pos + new_block_len,
                selection_start + new_block_len,
                selection_start + new_block_len + byte_length(calling_line)]

    def _get_leading_white_space(self, scimoz, pos):
        line_num = scimoz.lineFromPosition(pos)
        column = pos - scimoz.positionFromLine(line_num)
        matcher = re.match(r"(\s*)(.*?)(\s*)$", get_line(scimoz, line_num), re.DOTALL)
        if column <= len(matcher.group(1)):
            return matcher.group(1)
        return ""

    # Tokens ------------------------------------------------------------
    def is_keyword(self, styles, start_pos, end_pos, style):
        return not [x for x in styles[start_pos:end_pos] if x != style]

    @staticmethod
    def is_token_type(target_style, matched_styles):
        return all(s == target_style for s in matched_styles)

    # Rename Variable ---------------------------------------------------
    def word_is_attribute(self, scimoz, pos):
        """wordIsAttribute: whether the word at pos follows one of the
        language's attribute delimiters ("." in Python, "->" in PHP)."""
        if not self.attribute_delimiters:
            return False
        style = scimoz.getStyleAt(pos)
        while pos > 0:
            prev_pos = scimoz.positionBefore(pos)
            if scimoz.getStyleAt(prev_pos) != style:
                break
            pos = prev_pos
        if pos == 0:
            return False
        # Komodo read prevPos before setting it here; step over the
        # white-space before the word's style run.
        while pos > 0:
            prev_pos = scimoz.positionBefore(pos)
            if scimoz.getStyleAt(prev_pos) not in DEFAULT_STYLES:
                break
            pos = prev_pos
        if pos == 0:
            return False
        delim_style = scimoz.getStyleAt(scimoz.positionBefore(pos))
        for token_text, token_style in self.attribute_delimiters:
            length = byte_length(token_text)
            if (delim_style == token_style and pos >= length
                    and scimoz.getTextRange(pos - length, pos) == token_text):
                return True
        return False

    def get_search_term_for_variable(self, search_text, next_char):
        """getSearchTermForVariable: (the regex the uses are found with,
        the regex a hit's text is compared with)."""
        return "\\b" + re.escape(search_text) + "\\b", re.escape(search_text)

    # Rename Class Member -----------------------------------------------
    def accept_hit(self, target_name, context, column_no, path, line_no, symbol_type,
                   in_definition_context):
        """acceptHit: whether the hit of target_name at column_no of the
        line `context` is a use of the class member."""
        raise NotImplementedError("acceptHit isn't available for %s" % (self.language_name,))


# -- menus -----------------------------------------------------------------

MENU_ID = "code_refactoring_menu"
CONTEXT_MENU_ID = "editorContext_refactoring_menu"
MENU_ANCHOR = "code_codeintel_menuseparator"
CONTEXT_ANCHOR = "editor-context-sep-extensions"

ITEMS = (
    ("refactor_renameClassMember", "Rename Class Member", "A", "cmd_refactoring_renameClassMember"),
    ("refactor_renameVariable", "Rename Variable", "R", "cmd_refactoring_renameVariable"),
    ("refactor_extractMethod", "Extract Method...", "M", "cmd_refactoring_extractMethod"),
)


def menu_node(menu_id=MENU_ID, suffix=""):
    """The Refactoring submenu (refactoring-sub-menu, copied to
    refactoring-sub-menu-2 for the Code menu)."""
    return {"type": "menu", "id": menu_id, "label": "Refactoring", "accesskey": "R",
            "children": [{"type": "menuitem", "id": item_id + suffix, "label": label, "accesskey": key,
                          "command": command, "children": []}
                         for item_id, label, key, command in ITEMS]}


def context_menu_node():
    return menu_node(CONTEXT_MENU_ID)


def insert_menu(nodes):
    """menus.json's menubar nodes with Code > Refactoring before the
    code intelligence separator."""
    def walk(children):
        result = []
        for child in children:
            if child.get("id") == MENU_ANCHOR:
                result.append(menu_node(suffix="-2"))
            if child.get("children"):
                child = dict(child, children=walk(child["children"]))
            result.append(child)
        return result
    return walk(nodes)

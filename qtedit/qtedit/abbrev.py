"""Abbreviations: toolbox snippets inserted by name.

Ported from Komodo 12.10's src/chrome/komodo/content/library/abbrev.js
(expandAbbrev, expandAutoAbbreviation, getWordStart, _checkOpenTag,
findAbbrevSnippet) and koToolbox2.getAbbreviationSnippetId /
_rankSnippetResults: a snippet is found by its name, its "language"
field and its auto_abbreviation flag, with Python-common,
JavaScript-common, HTML-common and General as fallbacks, preferring a
project's tools over the toolbox's own and those over the sample
"Abbreviations" folder.

Typing a trigger character (autoAbbreviationTriggerCharacters) expands
an auto-abbreviation at the end of a line, as expandAutoAbbreviation
does. (Komodo 12.10's keypress handler calls expandAbbrev there, which
also expands ordinary abbreviations and warns after every word that is
none; the auto-abbreviation path is what the preferences describe.)

Styles are qtedit's common style numbers (schemes.STYLE_COMMON_NAMES).
"""
import re

from qtedit import snippets, xml_indent

WORD_CHAR_RE = re.compile(r"[\w\d\-_=+.]")
DEFAULT_STYLES = (0, 32)
COMMENT_STYLES = (1,)
STRING_STYLES = (2, 20)
# _allowedStylesNameSets: keywords, classes, functions, identifiers, tags,
# keywords2, variables, modules (none here), default.
AUTO_ALLOWED_STYLES = frozenset((4, 6, 5, 19, 13, 17, 8) + DEFAULT_STYLES)
TEXT_LIKE_LANGUAGES = ("Markdown", "reStructuredText", "YAML", "XML", "LaTeX", "troff", "POD",
                       "ASN.1", "PostScript", "SGML", "TeX", "ConTeX", "PO", "TracWiki", "RTF")

NO_ABBREVIATION_HERE = "No abbreviation at the current position."
NOT_FOUND = "No '{}' abbreviation was found."
INSERTED_AUTO = "Inserted auto-abbreviation '{}'"
SUPPRESSED = "Insertion of snippet '{}' deliberately suppressed"

_UNESCAPES = {"n": "\n", "r": "\r", "t": "\t", "\\": "\\"}


def backslash_unescape(text):
    """ko.stringutils.backslashUnescape for the trigger characters pref."""
    return re.sub(r"\\(.)", lambda m: _UNESCAPES.get(m.group(1), m.group(1)), text or "")


def trigger_characters(prefs):
    return backslash_unescape(prefs.get("autoAbbreviationTriggerCharacters") or "")


def _true(value):
    return str(value).lower() == "true"


def _char(ed, pos):
    if pos < 0 or pos >= ed.length():
        return ""
    return ed.textRange(pos, ed.positionAfter(pos))


def _text(ed, start, end):
    return ed.textRange(start, end) if end > start else ""


def word_start(ed, last_char_pos, use_word_boundary):
    """getWordStart: back over characters of the same style (and, with a
    word boundary, abbreviation characters)."""
    style = ed.styleAt(last_char_pos)
    first = last_char_pos
    while first >= 1:
        prev = ed.positionBefore(first)
        if ed.styleAt(prev) != style:
            break
        if use_word_boundary and not WORD_CHAR_RE.match(_char(ed, prev)):
            break
        first = prev
    return first


def _language_info(ed, pos):
    """_getLangAndSublangNames plus the sub-language's rules."""
    language = ed.language_name() or "Text"
    rules = ed.indent_rules(pos)
    sub = rules.get("name") or language
    return language, (sub if sub != language else None), rules


def _check_open_tag(ed, rules, start):
    """_checkOpenTag: in markup, a tag name expands only after "<"."""
    if rules.get("supportsSmartIndent") != "XML" or getattr(ed, "_udl_interpreter", None) is None:
        return True
    if ed.udl_style_at(start) != xml_indent.TAGNAME:
        return True
    return ed.udl_style_at(ed.positionBefore(start)) == xml_indent.STAGO


class Abbreviations:
    """The snippets abbreviations come from. `trees` returns the
    scan_toolbox() trees to look in (the toolbox, a project's tools)."""

    def __init__(self, trees):
        self._trees = trees
        self._snippets = None
        self._auto_names = None

    def invalidate(self):
        """updateAutoAbbreviations: after any toolbox change."""
        self._snippets = self._auto_names = None

    def snippets(self):
        if self._snippets is None:
            from qtedit.toolbox import model
            found = []

            def walk(folder):
                found.extend(item for item in folder.items if item.type == model.SNIPPET)
                for sub in folder.folders:
                    walk(sub)
            for tree in self._trees():
                walk(tree)
            self._snippets = found
        return self._snippets

    def auto_names(self):
        """getAutoAbbreviationNames."""
        if self._auto_names is None:
            self._auto_names = {item.name for item in self.snippets()
                                if _true(item.data.get("auto_abbreviation"))}
        return self._auto_names

    def _query(self, abbrev, language, auto):
        hits = [item for item in self.snippets()
                if item.name == abbrev and (item.language or "") == language
                and _true(item.data.get("auto_abbreviation")) == auto]
        return rank(hits)

    def find(self, abbrev, language=None, sublanguage=None, auto=False):
        """findAbbrevSnippet / getAbbreviationSnippetId."""
        language = sublanguage or language or "General"
        found = self._query(abbrev, language, auto)
        fallbacks = []
        if "Python" in language:
            fallbacks.append("Python-common")
        if "JavaScript" in language or "Node.js" in language:
            fallbacks.append("JavaScript-common")
        if "HTML" in language:
            fallbacks.append("HTML-common")
        fallbacks.append("General")
        for fallback in fallbacks:
            if found is not None:
                break
            found = self._query(abbrev, fallback, auto)
        return found

    def expand(self, ed, insert):
        """expandAbbrev (cmd_expandAbbrev): the abbreviation before the
        caret, or the selection. insert(ed, item) inserts the snippet and
        is False when it was suppressed. Returns (inserted, message)."""
        pos = max(ed.anchor(), ed.currentPos())
        if pos == 0:
            return False, None
        prev = ed.positionBefore(pos)
        if WORD_CHAR_RE.match(_char(ed, pos)):
            return False, None
        style = ed.styleAt(pos)
        use_word_boundary = False
        is_default = style in DEFAULT_STYLES
        prev_style = ed.styleAt(prev)
        language, sublanguage, rules = _language_info(ed, prev)
        if is_default or style == prev_style:
            # Comments, strings and markup's PIs and CDATA: up to a word
            # boundary; elsewhere the abbreviation is a style run.
            style = prev_style
            udl = ed.udl_style_at(prev) if getattr(ed, "_udl_interpreter", None) is not None else None
            if (style in COMMENT_STYLES or style in STRING_STYLES or style in DEFAULT_STYLES
                    or (rules.get("isHTMLLanguage") and udl in (xml_indent.PI, xml_indent.CDATA))):
                use_word_boundary = True
            elif not is_default:
                return False, None
        if ed.anchor() == ed.currentPos() and re.search(r"\s", _text(ed, prev, pos)):
            return False, NO_ABBREVIATION_HERE
        start = word_start(ed, prev, use_word_boundary)
        abbrev = _text(ed, start, pos)
        if not _check_open_tag(ed, rules, start):
            return False, None
        item = self.find(abbrev, language, sublanguage, auto=False) or \
            self.find(abbrev, language, sublanguage, auto=True)
        if item is None:
            return False, NOT_FOUND.format(abbrev)
        old = (ed.anchor(), ed.currentPos())
        ed.setSel(pos, start)
        if insert(ed, item):
            return True, None
        ed.setSel(*old)
        return False, SUPPRESSED.format(item.name)

    def expand_auto(self, ed, insert):
        """expandAutoAbbreviation (a trigger character was typed, not yet
        inserted). Returns the inserted snippet's item, or None."""
        current = max(ed.anchor(), ed.currentPos())
        if ed.lineEndPosition(ed.lineFromPosition(current)) > current:
            return None  # only at the end of a line
        prev = ed.positionBefore(current) if current else 0
        prev_style = ed.styleAt(prev)
        if prev_style not in AUTO_ALLOWED_STYLES:
            return None
        language, sublanguage, rules = _language_info(ed, prev)
        if language == "Text":
            use_word_boundary = True
        elif language in TEXT_LIKE_LANGUAGES or rules.get("isHTMLLanguage"):
            use_word_boundary = prev_style in DEFAULT_STYLES
        else:
            use_word_boundary = False
        start = word_start(ed, prev, use_word_boundary)
        abbrev = _text(ed, start, current)
        if abbrev not in self.auto_names():
            return None
        if not _check_open_tag(ed, rules, start):
            return None
        item = self.find(abbrev, language, sublanguage, auto=True)
        if item is None:
            return None
        old = (ed.anchor(), ed.currentPos())
        ed.setSel(current, start)
        if insert(ed, item):
            return item
        ed.setSel(*old)
        return None


def rank(items):
    """_rankSnippetResults: a project's tools, then the toolbox's own,
    then the sample Abbreviations folder; the last of each kind."""
    project = root = sample = None
    for item in items:
        if ".komodotools" in item.path:
            project = item
        elif "Abbreviations" not in item.path:
            root = item
        else:
            sample = item
    return project or root or sample


def insert_item(ed, item, **kwargs):
    """insertAbbrevSnippet: False when the snippet was refused (its EJS
    sees ko.snippets.invokedExplicitly false meanwhile)."""
    snippet = snippets.Snippet.from_data(item.name, item.value, item.data)
    snippets.invoked_explicitly = False
    try:
        return snippets.insert(ed, snippet, **kwargs) is not None
    finally:
        snippets.invoked_explicitly = True

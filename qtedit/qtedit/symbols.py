"""The symbols of a document, for Komodo IDE's Symbol Browser, Symbol
List and section jumps (modules/codeintel/content/sdk/feature).

Komodo IDE asked its codeintel service (getSymbolsInBuffer,
getCaretScope, getNextScope, getPrevScope). The languages codeintel
scans (Python, JavaScript, PHP, Perl, Ruby) answer from their CIX tree
(codeintel3.symbols); every other language with section regexes in its
langinfo from those, as koCodeintelLegacy.py did.

A symbol is a dict: name, type (the codeintel image type: CLS, FUN,
MTH, ...), line (1-based), lineend, pos (-1, or a character offset for
regex hits), active, isScope, members and api."""
import re
import weakref

from qtedit import langinfo

# The editor languages codeintel3 scans into a CIX tree, and the
# codeintel language serving them.
CIX_LANGUAGES = {
    "Python": "Python",
    "Python3": "Python",
    "JavaScript": "JavaScript",
    "Node.js": "Node.js",
    "PHP": "PHP",
    "Perl": "Perl",
    "Ruby": "Ruby",
}

# koCodeintelLegacy.py SYMBOLMAP: section types as codeintel image types.
SYMBOLMAP = {
    "class": "CLS",
    "function": "FUN",
    "method": "MTH",
    "interface": "IFC",
    "object": "STRU",
}

# codeintel.properties symbol.*: the label next to each symbol.
SYMBOL_LABELS = {
    "ARG": "argument", "BI": "builtin", "CTOR": "constructor", "CNST": "constant",
    "CLS": "class", "CVAR": "variable", "PVCV": "var (private)", "PTCV": "var (protected)",
    "AFUN": "function (anonymous)", "FUN": "function", "SELF": "self", "IVAR": "variable",
    "PVIV": "var (private)", "PTIV": "var (protected)", "KW": "keyword", "MTH": "method",
    "CMTH": "method", "SMTH": "method (static)", "RMTH": "method (protected)",
    "PMTH": "method (private)", "MOD": "module", "VAR": "variable", "GVAR": "global",
    "STRU": "object", "IMP": "import", "IFC": "interface", "node": "node",
    "CSSC": "css class", "CSSI": "css id", "CSSP": "css class", "ELEM": "element",
    "NMSP": "namespace", "ATTR": "attribute", "PROP": "property", "ARR": "array",
    "BOOL": "boolean", "EVNT": "event", "NUM": "number", "OBJ": "object", "STR": "string",
    "H1": "header", "H2": "subheader", "H3": "subheader", "H4": "subheader",
    "H5": "subheader", "H6": "subheader",
}


def label(symbol_type):
    """The symbol.<type> string; an unknown type shows as itself, as
    Komodo's l.get(...).replace(/^symbol\\./, '') did."""
    return SYMBOL_LABELS.get(symbol_type, symbol_type)


def _langinfo(language):
    try:
        return langinfo.get_default_database().langinfo_from_komodo_lang(language)
    except Exception:
        return None


def section_regexes(language):
    info = _langinfo(language) if language else None
    return info.conformant_attr("section_regexes") if info is not None else None


def uses_codeintel(language):
    return language in CIX_LANGUAGES


def supported(language):
    """service.supportsFeature(FEATURE_SYMBOLBROWSER, language)."""
    return uses_codeintel(language) or bool(section_regexes(language))


_WHITESPACE_RE = re.compile(r"\s+")
_WHITESPACE_START_RE = re.compile(r"^\s+")


def section_symbols(text, language, caret_pos=-1, indent="\t", sort="organic"):
    """koCodeintelLegacy.__getSymbolsInBuffer: the hits of the
    language's section regexes as a tree, nested by indentation (or the
    regex's own level). caret_pos is a character offset; the hit before
    it is marked active. None for a language without section regexes."""
    info = _langinfo(language)
    regexes = info.conformant_attr("section_regexes") if info is not None else None
    if not regexes:
        return None
    processor = info.conformant_attr("section_hit_title_processor")
    symbols = []
    lowest_level = -1
    for section_regex in regexes:
        typ, regex = section_regex[:2]
        for match in regex.finditer(text):
            # (Komodo kept the previous hit's indentation level for a hit
            # without leading whitespace.)
            level = section_regex[2] if len(section_regex) == 3 else 0
            groupdict = match.groupdict()
            groups = match.groups()
            title = (groupdict.get("name") or groups and (groups[0] or "").strip()
                     or match.group(0).strip())
            title = _WHITESPACE_RE.sub(" ", title)
            hit_type = typ
            if processor is not None:
                title = processor(typ, match, title)
                if isinstance(title, tuple):
                    hit_type, title = title
            if not title:
                continue
            pos = match.start()
            if len(section_regex) == 2:
                whitespace = _WHITESPACE_START_RE.match(match.group(0))
                if whitespace:
                    pos += len(whitespace.group(0))
                    level = whitespace.group(0).count(indent) if indent else 0
            if lowest_level == -1 or level < lowest_level:
                lowest_level = level
            symbols.append({
                "name": title,
                "typehint": None,
                "type": SYMBOLMAP.get(hit_type, hit_type),
                "filename": None,
                "line": text.count("\n", 0, pos) + 1,
                "lineend": None,
                "pos": pos,
                "active": False,
                "isScope": True,
                "level": level,
                "members": [],
                "api": "legacy",
            })
    symbols.sort(key=lambda s: s["pos"])

    result = []
    previous = None
    marked_active = False
    level_map = {0: result}
    parent = result
    for symbol in symbols:
        symbol["level"] -= lowest_level
        if previous and symbol["level"] > previous["level"]:
            level_map[symbol["level"]] = previous["members"]
        if previous and symbol["level"] < previous["level"] and sort == "alpha":
            parent[:] = sorted(parent, key=lambda s: s["name"])
        if symbol["level"] not in level_map:
            symbol["level"] = 0
        parent = level_map[symbol["level"]]
        parent.append(symbol)
        if caret_pos >= 0 and symbol["pos"] > caret_pos and previous and not marked_active:
            previous["active"] = True
            marked_active = True
        previous = symbol
    if caret_pos >= 0 and previous and not marked_active and previous["pos"] <= caret_pos:
        previous["active"] = True
    if sort == "alpha":
        result.sort(key=lambda s: s["name"])
    _set_line_ends(result, text.count("\n") + 1)
    return result


def _set_line_ends(symbols, last_line):
    """A regex hit ends where the next one at its level (or its
    parent's end) begins."""
    ordered = sorted(symbols, key=lambda s: s["line"])
    for i, symbol in enumerate(ordered):
        end = ordered[i + 1]["line"] - 1 if i + 1 < len(ordered) else last_line
        symbol["lineend"] = max(symbol["line"], end)
        _set_line_ends(symbol["members"], symbol["lineend"])


def walk(symbols, level=0):
    """(symbol, level) for every symbol, depth first in list order."""
    for symbol in symbols or []:
        yield symbol, level
        yield from walk(symbol["members"], level + 1)


def sort_symbols(symbols, sort):
    """Alphabetical sorting, every level (sortType "alpha"); file order
    is the order they come in."""
    if sort != "alpha":
        return symbols
    for symbol in symbols:
        sort_symbols(symbol["members"], sort)
    symbols.sort(key=lambda s: s["name"].lower())
    return symbols


def caret_scope(symbols, line):
    """getCaretScope: the innermost scope the 1-based line lies in."""
    found = None
    for symbol, _level in walk(symbols):
        if not symbol["isScope"]:
            continue
        end = symbol.get("lineend") or symbol["line"]
        if symbol["line"] <= line <= end:
            if found is None or symbol["line"] >= found["line"]:
                found = symbol
    return found


def mark_active(symbols, line):
    """The caret's scope, marked active; returned."""
    for symbol, _level in walk(symbols):
        symbol["active"] = False
    scope = caret_scope(symbols, line)
    if scope is not None:
        scope["active"] = True
    return scope


def _scopes_by_line(symbols):
    return sorted((s for s, _level in walk(symbols) if s["isScope"]), key=lambda s: s["line"])


def next_scope(symbols, line):
    """getNextScope: the first scope starting below the 1-based line."""
    for symbol in _scopes_by_line(symbols):
        if symbol["line"] > line:
            return symbol
    return None


def prev_scope(symbols, line):
    """getPrevScope: the last scope starting above the 1-based line."""
    found = None
    for symbol in _scopes_by_line(symbols):
        if symbol["line"] < line:
            found = symbol
        else:
            break
    return found


def indent_string(editor):
    """The view's indentation (useTabs, indentWidth) symbol levels are
    counted in."""
    try:
        if editor.useTabs():
            return "\t"
        return " " * max(1, editor.indent() or editor.tabWidth())
    except (AttributeError, TypeError):
        return "\t"


def buffer_path(editor):
    """The path codeintel knows the buffer by; an unsaved one gets
    Komodo's fake "<Unsaved>" path."""
    if editor.filepath:
        return editor.filepath
    return f"<Unsaved>/{id(editor)}/{editor.language_name() or 'Text'}"


# editor -> ((edit generation, language, sort), symbols): the last
# answer per view; the Symbol Browser and the Symbol List share it, and a
# caret move only marks another scope active.
_cache = weakref.WeakKeyDictionary()


def fetch(codeintel, editor, callback, sort="organic"):
    """getSymbolsInBuffer for the editor: callback(symbols, error), the
    symbols sorted as asked and the caret's scope marked active; symbols
    None when the language has none to give."""
    language = editor.language_name()
    caret_line = editor.lineFromPosition(editor.currentPos()) + 1
    key = (getattr(editor, "edit_generation", None), language, sort)
    try:
        cached = _cache.get(editor)
    except TypeError:
        cached = None
    if cached is not None and cached[0] == key and key[0] is not None:
        result = cached[1]
        mark_active(result, caret_line)
        callback(result, None)
        return
    text = editor.current_text()

    def done(result, error=None):
        if result is not None and error is None:
            mark_active(result, caret_line)
            try:
                _cache[editor] = (key, result)
            except TypeError:
                pass
        callback(result, error)

    def from_sections():
        caret = len(text.encode("utf-8")[:editor.currentPos()].decode("utf-8", "ignore"))
        return section_symbols(text, language, caret_pos=caret, indent=indent_string(editor), sort=sort)

    if not uses_codeintel(language) or codeintel is None:
        done(from_sections())
        return

    def on_symbols(resp):
        result = resp.get("symbols")
        if not result and section_regexes(language):
            done(from_sections())
            return
        if resp.get("success") is False:
            done(None, resp.get("message") or "codeintel failed")
            return
        if result is None:
            done(None)
            return
        done(sort_symbols(result, sort))

    codeintel.buffer_symbols(buffer_path(editor), text, CIX_LANGUAGES[language], on_symbols)

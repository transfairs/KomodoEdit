"""Color schemes: Komodo's .ksf files (koScintillaSchemeService).

A scheme is a Python-literal file: Booleans, CommonStyles (per common
style name: fore/back as BGR ints, face, size, bold, italic, ...),
LanguageStyles (per language, overriding common styles), Colors (caret,
selection, margins, ...) and Indicators (lint, find, soft characters).
Komodo's own schemes are read from src/schemes/color_schemes, the user's
from <profile>/schemes (koScintillaSchemeService._userSchemeDir), which
wins on a name clash. The editor-scheme pref names the current one.

style() resolves a style the way applyScheme does: the fixed (or
proportional) default, then the common style, then the language's own.
"""
import ast
import os

from PySide6.QtCore import QStandardPaths

from qtedit import icons

BUILTIN_DIR = os.path.join(icons.KOMODO_ROOT, "src", "schemes", "color_schemes")
EXT = ".ksf"
PREF = "editor-scheme"
DEFAULT_NAME = "Default"

# qtedit's Scintilla style ids -> the scheme's common style names (what
# Komodo's styles.py StateMap does per lexer, for qtedit's lexing:
# Pygments tokens, UDL categories, batch and diff lines).
STYLE_COMMON_NAMES = {
    1: "comments",
    2: "strings",
    3: "numbers",
    4: "keywords",
    5: "functions",
    6: "classes",
    7: "operators",
    8: "variables",
    13: "tags",
    14: "attribute name",
    15: "attribute value",
    16: "regex",
    17: "keywords2",
    18: "preprocessor",
    19: "identifiers",
    20: "stringeol",
}
# The diff lexer's ids -> LanguageStyles['Diff'] names (styles.py 'Diff').
DIFF_COMMON_NAMES = {9: "chunkheader", 10: "diffline", 11: "deletionline", 12: "additionline"}

# styles.py IndicatorNameMap with koILintResult's numbers.
INDICATOR_NUMBERS = {
    "linter_error": 15,
    "linter_warning": 16,
    "soft_characters": 17,
    "tabstop_current": 18,
    "tabstop_pending": 19,
    "find_highlighting": 27,
    "tag_matching": 28,
}

_cache = {}  # path -> (mtime, Scheme)


def user_scheme_dir():
    config = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppConfigLocation)
    return os.path.join(config, "schemes")


def _files():
    """name -> path, the user's over Komodo's."""
    found = {}
    for directory in (BUILTIN_DIR, user_scheme_dir()):
        if os.path.isdir(directory):
            for entry in os.listdir(directory):
                if entry.endswith(EXT):
                    found[entry[:-len(EXT)]] = os.path.join(directory, entry)
    return found


def scheme_names():
    return sorted(_files(), key=str.lower)


def menu_order():
    """populateSchemeList's order: Komodo's schemes before the user's,
    dark ones first within each. (name, is_user, scheme) tuples."""
    items = []
    for name in scheme_names():
        scheme = load(name)
        if scheme is not None and scheme.name == name:
            items.append((name, is_user_scheme(name), scheme))
    return sorted(items, key=lambda item: (item[1], not item[2].is_dark))


def fill_combo(combo):
    """A scheme list: each item in its scheme's font and colors, a
    separator after Komodo's own."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QBrush, QColor, QFont
    combo.clear()
    combo.setProperty("koItemColors", True)
    last_builtin = None
    for name, user, scheme in menu_order():
        combo.addItem(name, name)
        index = combo.count() - 1
        style = scheme.common.get("default_fixed", {})
        if style.get("fore") is not None:
            combo.setItemData(index, QBrush(QColor(to_css(style["fore"]))), Qt.ItemDataRole.ForegroundRole)
        if style.get("back") is not None:
            combo.setItemData(index, QBrush(QColor(to_css(style["back"]))), Qt.ItemDataRole.BackgroundRole)
        if style.get("face"):
            font = QFont(combo.font())
            font.setFamilies([f.strip().strip("'\"") for f in str(style["face"]).split(",")])
            combo.setItemData(index, font, Qt.ItemDataRole.FontRole)
        if not user:
            last_builtin = index
    if last_builtin is not None and last_builtin < combo.count() - 1:
        combo.insertSeparator(last_builtin + 1)


def is_user_scheme(name):
    path = _files().get(name)
    return bool(path) and os.path.dirname(path) == user_scheme_dir()


def parse(text):
    """The .ksf's top-level assignments, as literals only (never run)."""
    values = {}
    for node in ast.parse(text).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                values[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError:
                pass
    return values


def is_light(bgr):
    """_isLightScintillaColor: two of three channels at least 128."""
    bgr = int(bgr or 0)
    return len([c for c in (bgr & 0xFF, (bgr >> 8) & 0xFF, (bgr >> 16) & 0xFF) if c >= 128]) >= 2


def to_css(bgr):
    bgr = int(bgr) & 0xFFFFFF
    return "#%02x%02x%02x" % (bgr & 0xFF, (bgr >> 8) & 0xFF, (bgr >> 16) & 0xFF)


class Scheme:
    def __init__(self, name, values, path=None):
        self.name = name
        self.path = path
        self.version = values.get("Version")
        self.booleans = dict(values.get("Booleans") or {})
        self.common = {k: dict(v) for k, v in (values.get("CommonStyles") or {}).items()}
        self.languages = {lang: {k: dict(v) for k, v in styles.items()}
                          for lang, styles in (values.get("LanguageStyles") or {}).items()}
        self.misc = dict(values.get("MiscLanguageSettings") or {})
        self.colors = dict(values.get("Colors") or {})
        self.indicators = {k: dict(v) for k, v in (values.get("Indicators") or {}).items()}
        self.interface = {k: dict(v) for k, v in (values.get("InterfaceStyles") or {}).items()}

    @property
    def prefer_fixed(self):
        return self.booleans.get("preferFixed", True)

    def default_style(self, language=None):
        """The applied 'default': default_fixed (or _proportional), with
        the language's own 'default'."""
        fixed = self.prefer_fixed
        lang = self.languages.get(language, {}) if language else {}
        if "useFixed" in lang.get("default", {}):
            fixed = lang["default"]["useFixed"]
        style = dict(self.common.get("default_fixed" if fixed else "default_proportional")
                     or self.common.get("default_fixed", {}))
        style.update(lang.get("default", {}))
        return style

    def style(self, name, language=None):
        """applyScheme's style for a common style name."""
        default = self.default_style(language)
        common = self.common.get(name, {})
        specific = self.languages.get(language, {}).get(name, {}) if language else {}
        style = dict(default)
        style.update(common)
        # bug 71202: no line number background of its own -> Scintilla's.
        if name == "linenumbers" and "back" not in common and style.get("back") != 0:
            style["back"] = None
        style.update(specific)
        return style

    def color(self, key, default=None):
        return self.colors.get(key, default)

    @property
    def background(self):
        """_defaultBackColor."""
        names = ["default_fixed", "default_proportional"]
        if not self.prefer_fixed:
            names.reverse()
        for name in names:
            back = self.common.get(name, {}).get("back")
            if back is not None:
                return back
        return 0xFFFFFF

    @property
    def foreground(self):
        names = ["default_fixed", "default_proportional"]
        if not self.prefer_fixed:
            names.reverse()
        for name in names:
            fore = self.common.get(name, {}).get("fore")
            if fore is not None:
                return fore
        return 0

    @property
    def is_dark(self):
        return not is_light(self.background)

    def indicator(self, name):
        """(style, color, alpha, outline alpha, draw underneath), or None."""
        indic = self.indicators.get(name)
        if indic is None:
            return None
        alpha = indic.get("alpha", 100)
        return (indic.get("style", 0), indic.get("color", 0), alpha, indic.get("outline_alpha", alpha),
                bool(indic.get("draw_underneath", False)))


def load(name):
    """The named scheme (cached until its file changes), Default when
    there's no such scheme."""
    files = _files()
    path = files.get(name) or files.get(DEFAULT_NAME)
    if path is None:
        return Scheme(DEFAULT_NAME, {})
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        mtime = None
    cached = _cache.get(path)
    if cached is not None and cached[0] == mtime:
        return cached[1]
    try:
        with open(path, encoding="utf-8") as f:
            values = parse(f.read())
    except (OSError, SyntaxError, ValueError):
        values = {}
    scheme = Scheme(os.path.basename(path)[:-len(EXT)], values, path)
    _cache[path] = (mtime, scheme)
    return scheme


def current(prefs=None):
    if prefs is None:
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
    return load(prefs.get(PREF) or DEFAULT_NAME)


def apply_indicators(ed, scheme):
    """applyScheme's preferenced indicators."""
    for name, number in INDICATOR_NUMBERS.items():
        indic = scheme.indicator(name)
        if indic is None:
            continue
        style, color, alpha, outline, under = indic
        numbers = range(19, 24) if name == "tabstop_pending" else (number,)  # TS1..TS5
        for n in numbers:
            ed.indicSetStyle(n, style)
            ed.indicSetFore(n, color)
            ed.indicSetAlpha(n, alpha)
            ed.indicSetOutlineAlpha(n, alpha if "alpha" in scheme.indicators[name] else outline)
            ed.indicSetUnder(n, under)

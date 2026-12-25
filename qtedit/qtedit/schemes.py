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
The Color Scheme Editor changes a copy (editable()) and saves it to the
user's directory; only user schemes are writeable.
"""
import ast
import copy
import os
import pprint
import re

from PySide6.QtCore import QStandardPaths

from pyside6_scintilla import Scintilla

from qtedit import userdata
from qtedit import icons
from pyside6_scintilla import colour_from_scintilla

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
    "tabstop_current": 20,  # DECORATOR_TABSTOP_TSC
    "tabstop_pending": 22,  # DECORATOR_TABSTOP_TS1 (TS1..TS5)
    "find_highlighting": 27,
    "tag_matching": 29,  # DECORATOR_TAG_MATCH_HIGHLIGHT
}

_cache = {}  # path -> (mtime, Scheme)


def user_scheme_dir():
    config = userdata.location(QStandardPaths.StandardLocation.AppConfigLocation)
    return os.path.join(config, "schemes")


def _files():
    """name -> path, the user's over Komodo's."""
    from qtedit import addons
    found = {}
    for directory in (BUILTIN_DIR, *addons.manager().scheme_dirs("color_schemes"), user_scheme_dir()):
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


# koScintillaSchemeService._current_scheme_version: what a saved file says.
CURRENT_VERSION = 16
_INVALID_NAME_RE = re.compile(r"[^\w\d\-_=+,. @#$%,]")


def name_is_valid(name):
    """schemeNameIsValid."""
    return bool(name) and not _INVALID_NAME_RE.search(name)


class Scheme:
    def __init__(self, name, values, path=None):
        self.name = name
        self.path = path
        self.dirty = False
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
    def writeable(self):
        """Only the user's schemes: Komodo's own are copied first."""
        return bool(self.path) and os.path.dirname(self.path) == user_scheme_dir()

    def _fixstyle(self, name):
        if name == "default":
            return "default_fixed" if self.prefer_fixed else "default_proportional"
        return name

    def aspect(self, language, name, attribute):
        """Scheme._getAspect: the language's own value, else the common
        style's, else the default's."""
        if language:
            value = self.languages.get(language, {}).get(name, {}).get(attribute)
            if value is not None:
                return value
        block = self.common.get(name)
        if block is None:
            block = self.common.get("default_proportional" if name.endswith("_proportional")
                                    else "default_fixed", {})
        value = block.get(attribute)
        return value if value is not None else self.default_style(language or None).get(attribute)

    def set(self, language, name, attribute, value):
        """Scheme._set: a common style without a language."""
        if language:
            self.languages.setdefault(language, {}).setdefault(name, {})[attribute] = value
        else:
            self.common.setdefault(self._fixstyle(name), {})[attribute] = value
        self.dirty = True

    def reset_style(self, language, name):
        """resetStyle: the style's own values go (the default shows)."""
        if not language:
            if name in self.common:
                self.common[name] = {}
        elif name in self.languages.get(language, {}):
            self.languages[language][name] = {}
        self.dirty = True

    def set_color(self, key, value):
        self.colors[key] = value
        self.dirty = True

    def set_boolean(self, key, value):
        self.booleans[key] = bool(value)
        self.dirty = True

    def set_indicator(self, name, style, color, alpha, draw_underneath):
        """setIndicator: the whole entry (outline_alpha goes)."""
        self.indicators[name] = {"style": int(style), "color": int(color), "alpha": int(alpha),
                                 "draw_underneath": bool(draw_underneath)}
        self.dirty = True

    def serialize(self):
        """Scheme.serialize: the .ksf text."""
        parts = [("Version", CURRENT_VERSION), ("Booleans", self.booleans),
                 ("InterfaceStyles", self.interface), ("CommonStyles", self.common),
                 ("LanguageStyles", self.languages), ("MiscLanguageSettings", self.misc),
                 ("Colors", self.colors), ("Indicators", self.indicators)]
        return "\n\n".join(f"{key} = {pprint.pformat(value)}" for key, value in parts)

    def save(self):
        """Writes a writeable scheme; the views showing it are restyled."""
        if not self.writeable:
            raise PermissionError(f"Scheme {self.name} is not writeable")
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(self.serialize())
        self.dirty = False
        _cache.pop(self.path, None)
        notify_changed(self.name)

    def clone(self, new_name):
        """A user scheme (not saved yet) with this one's settings."""
        clone = copy.deepcopy(self)
        clone.name = new_name
        clone.path = os.path.join(user_scheme_dir(), new_name + EXT)
        clone.dirty = True
        return clone

    def remove(self):
        if self.writeable and os.path.exists(self.path):
            os.remove(self.path)
        _cache.pop(self.path, None)

    @property
    def prefer_fixed(self):
        return self.booleans.get("preferFixed", True)

    def default_style(self, language=None, alternate=False):
        """The applied 'default': default_fixed (or _proportional, also
        with the view's alternate face type, cmd_fontFixed), with the
        language's own 'default'."""
        fixed = self.prefer_fixed != bool(alternate)
        lang = self.languages.get(language, {}) if language else {}
        if "useFixed" in lang.get("default", {}):
            fixed = lang["default"]["useFixed"]
        style = dict(self.common.get("default_fixed" if fixed else "default_proportional")
                     or self.common.get("default_fixed", {}))
        style.update(lang.get("default", {}))
        return style

    def style(self, name, language=None, alternate=False):
        """applyScheme's style for a common style name."""
        default = self.default_style(language, alternate)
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


def editable(name):
    """A copy of the named scheme to change (load()'s is shared)."""
    return copy.deepcopy(load(name))


def notify_changed(name):
    """scheme-changed: the open views showing `name` take it again."""
    from PySide6.QtWidgets import QApplication
    from qtedit.editor import CodeEditor
    for widget in QApplication.allWidgets():
        if isinstance(widget, CodeEditor) and widget.scheme_override is None \
                and widget.scheme().name == name:
            widget.apply_scheme()


def current(prefs=None):
    if prefs is None:
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
    return load(prefs.get(PREF) or DEFAULT_NAME)


def apply_indicators(ed, scheme):
    """applyScheme's internal tabstop indicators (TSZW..TS5 boxes in
    #9999ff, drawn under, TSCZW hidden), then the preferenced ones."""
    for n in range(19, 27):
        ed.indicSetUnder(n, True)
        ed.indicSetStyle(n, Scintilla.IndicatorStyle.Box)
        ed.indicSetFore(n, colour_from_scintilla(0xFF9999))
    ed.indicSetStyle(21, Scintilla.IndicatorStyle.Hidden)
    for name, number in INDICATOR_NUMBERS.items():
        indic = scheme.indicator(name)
        if indic is None:
            continue
        style, color, alpha, outline, under = indic
        numbers = range(22, 27) if name == "tabstop_pending" else (number,)  # TS1..TS5
        for n in numbers:
            ed.indicSetStyle(n, style)
            ed.indicSetFore(n, colour_from_scintilla(int(color)))
            ed.indicSetAlpha(n, alpha)
            ed.indicSetOutlineAlpha(n, alpha if "alpha" in scheme.indicators[name] else outline)
            ed.indicSetUnder(n, under)

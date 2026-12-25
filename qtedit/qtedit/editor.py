"""Scintilla-based code editor widget with Pygments-driven container
highlighting.

pyside6-scintilla exposes Scintilla's raw SCI_* message API but no Lexilla
lexer factory, so there is no "built-in" per-language highlighting to turn
on. We do our own container-style highlighting instead: re-tokenize the
buffer with Pygments after real edits and paint styles ourselves via
startStyling/setStyling. This re-lexes the whole document on every edit,
which is fine for MVP-sized files but not incremental -- a known limitation
to revisit once this grows beyond a spike.
"""
import bisect
import logging
import math
import os
import re
import string

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetricsF
from PySide6.QtWidgets import QAbstractScrollArea, QApplication, QToolTip
from pygments.lexers import get_lexer_for_filename, get_lexer_by_name
from pygments.util import ClassNotFound
from pygments.token import Token
from pyside6_scintilla import ScintillaEdit, Scintilla, colour_from_scintilla

from qtedit import abbrev, editor_commands, elastic_tabstops, folding, indentation, lint, soft_chars, tabstops
from qtedit import hyperlinks, tag_match, variable_highlight
from qtedit import xml_indent
from qtedit import file_associations, language_guess, schemes
from qtedit.prefs import PrefSet, get_global_prefs
from qtedit.udl import styles as udl_styles
from qtedit.udl.interpreter import FOLD_LEVEL_BASE, UDLInterpreter
from qtedit.udl.lexres import LexResParseError, find_lexres_for_language, parse_lexres

log = logging.getLogger(__name__)

# File extensions that should try a UDL language definition before falling
# back to Pygments -- see qtedit/qtedit/udl/. Only languages with a
# prebuilt .lexres under build/release/udl/build/ actually take effect (see
# find_lexres_for_language); everything else silently falls through to
# Pygments regardless of what's listed here.
UDL_EXTENSIONS = {
    ".r": "R",
    ".rst": "reStructuredText",
    ".html": "HTML",
    ".htm": "HTML",
    ".xml": "XML",
    # The remaining UDL languages with a prebuilt .lexres -- extensions
    # below are each that language's own well-established, unambiguous
    # convention (verified where possible against
    # src/python-sitelib/langinfo_prog.py; the rest are standard
    # industry conventions for these template engines, e.g. Twig->.twig).
    # A handful of UDL languages (Django, AngularJS, TracWiki, JSERB,
    # Komodo_Snippet) have no safe unambiguous extension of their own
    # (Django/AngularJS templates are typically plain .html, chosen by
    # explicit language selection in real Komodo too) -- those are still
    # reachable via View > View As Language, just not auto-detected.
    ".as": "ActionScript",
    ".asc": "ActionScript",
    ".jsx": "JSX",
    ".php": "PHP",
    ".tpl": "Smarty",
    ".haml": "Haml",
    ".hbs": "Handlebars",
    ".handlebars": "Handlebars",
    ".mustache": "Mustache",
    ".twig": "Twig",
    ".j2": "Jinja2",
    ".jinja2": "Jinja2",
    ".jinja": "Jinja2",
    ".tt": "TemplateToolkit",
    ".tt2": "TemplateToolkit",
    ".mas": "Mason",
    ".mc": "Mason",
    ".mi": "Mason",
    ".rhtml": "RHTML",
    ".erb": "RHTML",
    ".xbl": "XBL",
    ".xul": "XUL",
    ".mxml": "MXML",
    ".ejs": "EJS",
    ".ep": "epMojo",
    ".xsl": "XSLT",
    ".xslt": "XSLT",
    # Fittingly self-referential: .udl source files are themselves written
    # in the Luddite language that luddite/lexres.py's compiler consumes.
    ".udl": "Luddite",
}

# Files matched by exact (lowercased) basename rather than extension --
# Dockerfiles conventionally have no extension at all, so UDL_EXTENSIONS'
# os.path.splitext lookup can never match them.
UDL_FILENAMES = {
    "dockerfile": "Docker",
}

# Files matched by a (lowercased) basename *suffix* -- Laravel Blade's
# convention is a compound "name.blade.php" extension, so a plain
# os.path.splitext (which only ever sees ".php") can't distinguish it from
# regular PHP. Checked before UDL_EXTENSIONS so it takes priority over the
# plain ".php" -> PHP mapping above.
UDL_FILENAME_SUFFIXES = {
    ".blade.php": "LaravelBlade",
}

SC_CP_UTF8 = 65001
STYLE_DEFAULT = 32
# Komodo's caret policy (koDocumentSettingsManager: CARET_SLOP | CARET_STRICT
# | CARET_EVEN with the ySlop/xSlop prefs) and indentation guides (the
# showIndentationGuides boolean, i.e. SC_IV_REAL).
_CARET_POLICY = Scintilla.CaretPolicy.Slop | Scintilla.CaretPolicy.Strict | Scintilla.CaretPolicy.Even
INDENT_GUIDES = Scintilla.IndentView.Real

# The editor's colors and fonts come from the color scheme (schemes.py,
# apply_scheme); the constants below are Default.ksf's, for what has none.
# Margin numbers follow Komodo's own layout (SciMoz/ISciMoz.template.idl):
# 0 symbols (breakpoints, bookmarks), 1 line numbers, 3 folding.
BREAKPOINT_MARGIN = 0
LINE_NUMBER_MARGIN = 1
MARKER_BREAKPOINT = 1
MARKER_CURRENT_LINE = 2
MARKER_BREAKPOINT_COND = 3  # has a condition and/or hit count set
MARKER_BREAKPOINT_DISABLED = 4
MARKER_CURRENT_ARROW = 5  # the current statement, in the symbol margin
BREAKPOINT_MARKERS = (MARKER_BREAKPOINT, MARKER_BREAKPOINT_COND, MARKER_BREAKPOINT_DISABLED)
BREAKPOINT_MASK = sum(1 << m for m in BREAKPOINT_MARKERS)
BREAKPOINT_COLOR = 0x2020E0  # a clear, conventional breakpoint red
BREAKPOINT_COND_COLOR = 0x20A0E0  # orange -- visually distinct from a plain breakpoint
CURRENT_LINE_COLOR = 0x30B8E0  # amber execution-line highlight
FOLD_MARGIN = 3
# koDocumentSettingsManager._apply_editFoldStyle: 15px, and only for
# languages that can fold at all (here: UDL-lexed buffers).
FOLD_MARGIN_WIDTH = 15
_M, _O = Scintilla.MarkerSymbol, Scintilla.MarkerOutline
FOLD_MARKERS = (_O.FolderEnd, _O.FolderOpenMid, _O.FolderMidTail, _O.FolderTail, _O.FolderSub,
                _O.Folder, _O.FolderOpen)
# scintilla.xml setFoldStyle: marker per SC_MARKNUM_FOLDER* and style.
FOLD_STYLES = {
    "arrows": {_O.FolderOpen: _M.ArrowDown, _O.Folder: _M.Arrow},
    "plusminus": {_O.FolderOpen: _M.Minus, _O.Folder: _M.Plus},
    "curvytree": {_O.Folder: _M.CirclePlus, _O.FolderSub: _M.VLine, _O.FolderTail: _M.LCornerCurve,
                  _O.FolderEnd: _M.CirclePlusConnected, _O.FolderOpen: _M.CircleMinus,
                  _O.FolderOpenMid: _M.CircleMinusConnected, _O.FolderMidTail: _M.TCornerCurve},
    "squaretree": {_O.FolderOpen: _M.BoxMinus, _O.Folder: _M.BoxPlus, _O.FolderSub: _M.VLine,
                   _O.FolderTail: _M.LCorner, _O.FolderEnd: _M.BoxPlusConnected,
                   _O.FolderOpenMid: _M.BoxMinusConnected, _O.FolderMidTail: _M.TCorner},
}
LINE_NUMBER_FONT_SIZE = 10  # linenumbers.size
LINE_SPACING = 2  # default_fixed.lineSpacing, split into extra ascent/descent

# default_fixed.face/size from the same Default.ksf: a CSS-style fallback
# list, resolved to the first family actually installed (see _editor_font).
EDITOR_FONT_FACES = [
    "Monaco", "Consolas", "Inconsolata", "DejaVu Sans Mono",
    "Bitstream Vera Sans Mono", "Menlo", "Courier New", "Courier", "Monospace",
]
EDITOR_FONT_SIZE = 11

# views-buffer.xml _onUpdateUI: brace matching 200ms after the last update.
BRACE_MATCH_DELAY_MS = 200

# (Pygments token, Scintilla style id, foreground 0xBBGGRR)
# Komodo's Default.ksf doesn't set `bold` on any of these (only on
# default_fixed, which is off) -- unlike the invented palette this replaced,
# nothing here is bold.
# SilverCity ScintillaConstants.SCE_UDL_SSL_COMMENTBLOCK
UDL_SSL_COMMENTBLOCK = 41

# Pygments token -> qtedit style id (schemes.STYLE_COMMON_NAMES gives the
# scheme style each id is drawn with). More specific tokens first.
TOKEN_STYLES = [
    (Token.Comment.Preproc, 18),  # preprocessor
    (Token.Comment, 1),  # comments
    (Token.String.Regex, 16),  # regex
    (Token.String, 2),  # strings
    (Token.Number, 3),  # numbers
    (Token.Keyword, 4),  # keywords
    (Token.Name.Function, 5),  # functions
    (Token.Name.Class, 6),  # classes
    (Token.Name.Tag, 13),  # tags
    (Token.Name.Attribute, 14),  # attribute name
    (Token.Operator, 7),  # operators
    (Token.Punctuation, 7),  # operators, as Scintilla's lexers have it
    (Token.Name.Builtin.Pseudo, 19),  # self: a plain identifier, as in LexPython
    (Token.Name.Builtin, 17),  # keywords2 (LexPython's second keyword list)
    (Token.Name.Variable, 8),  # variables
    (Token.Name, 19),  # identifiers (SCE_P_IDENTIFIER and the like)
]


# Scintilla's batch lexer (SCLEX_BATCH, LexBatch.cxx) as Komodo drives it:
# koBATLanguage sets no keyword list, so only comments (REM, ::), labels,
# drive changes (styled SCE_BAT_WORD) and operators stand out; commands,
# %variables% and the "@" hide marker map to scheme styles Default.ksf
# leaves at the default colour (src/schemes/styles.py 'Batch').
BATCH_COMMENT_STYLE = 1  # comments
BATCH_WORD_STYLE = 4  # keywords
BATCH_LABEL_STYLE = 5  # functions
BATCH_OPERATOR_STYLE = 7  # operators
_BATCH_OPERATORS = set("=+><|?*&()")  # IsBOperator
_BATCH_DRIVE_CHANGE = re.compile(r"[A-Za-z]:(?:\\)?(?=\s|$)")


def _byte_runs(text, spans):
    """UDL `spans` ((start, end, style) in characters, in order) as
    (byte starts, styles) for bisecting."""
    starts, styles = [], []
    char_pos = byte_pos = 0
    for start, end, style in spans:
        byte_pos += len(text[char_pos:start].encode("utf-8"))
        starts.append(byte_pos)
        styles.append(style)
        byte_pos += len(text[start:end].encode("utf-8"))
        char_pos = end
    return starts, styles


def batch_pieces(text):
    """(text, style id) pieces for a batch file, line by line."""
    for line in text.splitlines(True):
        body = line.rstrip("\r\n")
        eol = line[len(body):]
        indent = len(body) - len(body.lstrip(" \t"))
        rest = body[indent:]
        yield body[:indent], STYLE_DEFAULT
        if rest.startswith("::"):
            yield rest, BATCH_COMMENT_STYLE
        elif rest.startswith(":"):
            yield rest, BATCH_LABEL_STYLE
        elif _BATCH_DRIVE_CHANGE.match(rest):
            yield rest, BATCH_WORD_STYLE
        else:
            if rest.startswith("@"):
                yield "@", STYLE_DEFAULT  # SCE_BAT_HIDE
                rest = rest[1:]
            word = rest.lstrip(" \t")
            if word[:3].lower() == "rem" and (len(word) == 3 or word[3] in " \t"):
                yield rest, BATCH_COMMENT_STYLE
            else:
                for ch in rest:
                    yield ch, BATCH_OPERATOR_STYLE if ch in _BATCH_OPERATORS else STYLE_DEFAULT
        yield eol, STYLE_DEFAULT


# Scintilla's diff lexer (SCLEX_DIFF, LexDiff.cxx ColouriseDiffLine),
# coloured from Default.ksf's 'Diff' styles: chunkheader is
# SCE_DIFF_HEADER, diffline SCE_DIFF_POSITION.
DIFF_HEADER_STYLE = 9
DIFF_POSITION_STYLE = 10
DIFF_DELETED_STYLE = 11
DIFF_ADDED_STYLE = 12
DIFF_COMMENT_STYLE = 1  # comments


def diff_line_style(line):
    """ColouriseDiffLine's choice for one line."""
    if line.startswith(("diff ", "Index: ")):
        return STYLE_DEFAULT  # SCE_DIFF_COMMAND: the scheme leaves it plain
    if line.startswith("---") and not line.startswith("----"):
        rest = line[3:]
        if not rest.strip() or (rest[:1] == " " and rest[1:].split(",")[0].strip().isdigit() and "/" not in rest):
            return DIFF_POSITION_STYLE  # a context diff's "--- 12,14 ----"
        return DIFF_HEADER_STYLE
    if line.startswith(("+++ ", "====", "***", "? ")):
        return DIFF_HEADER_STYLE
    if line[:1] == "@" or line[:1].isdigit():
        return DIFF_POSITION_STYLE
    if line[:1] in ("-", "<"):
        return DIFF_DELETED_STYLE
    if line[:1] in ("+", ">"):
        return DIFF_ADDED_STYLE
    if line[:1] in (" ", "!", ""):
        return STYLE_DEFAULT
    return DIFF_COMMENT_STYLE


def diff_pieces(text):
    """(text, style id) pieces for a diff, a whole line at a time."""
    for line in text.splitlines(True):
        yield line, diff_line_style(line.rstrip("\r\n"))


def _style_id_for(token_type):
    for token, style_id in TOKEN_STYLES:
        if token_type in token:
            return style_id
    return STYLE_DEFAULT


def _udl_language_for_filename(filename):
    lower_basename = os.path.basename(filename).lower()
    udl_language = UDL_FILENAMES.get(lower_basename)
    if udl_language is None:
        for suffix, language in UDL_FILENAME_SUFFIXES.items():
            if lower_basename.endswith(suffix):
                return language
        udl_language = UDL_EXTENSIONS.get(os.path.splitext(lower_basename)[1])
    return udl_language


# Komodo language -> Pygments alias, where Pygments names it differently.
PYGMENTS_ALIASES = {
    "Assembler": "nasm",  # LexAsm: x86
    "Fortran 77": "fortranfixed",
    "GetText": "po",
    "HTML5": "html",
    "Node.js": "javascript",
    "Objective Caml": "ocaml",
    "PL-SQL": "sql",
    "POVRay": "pov",
}


def _pygments_lexer_for_komodo_language(language):
    for alias in (PYGMENTS_ALIASES.get(language), language.lower(),
                  language.lower().replace(" ", "")):
        if alias:
            try:
                return get_lexer_by_name(alias, stripnl=False, ensurenl=False)
            except ClassNotFound:
                pass
    return None


def language_for_filename(filename):
    """Display name of the language a file would open in, from its name
    only (no content sniffing): for icons in Recent Files and the like."""
    language = file_associations.suggest_language_for_file(filename)
    if language:
        return language
    udl_language = _udl_language_for_filename(filename)
    if udl_language and find_lexres_for_language(udl_language):
        return udl_language
    try:
        lexer = get_lexer_for_filename(filename)
    except ClassNotFound:
        return None
    return editor_commands.komodo_language_name([lexer.name, *lexer.aliases]) or lexer.name


_WORD_LETTERS = string.ascii_letters + string.digits + "_"


def variable_indicators(language, prefs):
    """The characters marking variables in `language` (PHP's "$" only
    with phpDoubleClickSelectsEntireVariable)."""
    if language == "PHP":
        return "$" if prefs.get("phpDoubleClickSelectsEntireVariable", True) else ""
    return editor_commands.language_variable_indicators(language)


def language_for_file(filename, text):
    """The language set_lexer_for_filename would open a file in (the
    contents' or the name's), without lexing it; None if neither says."""
    language = language_guess.guess_language(file_associations.suggest_language_for_file(filename), text,
                                             get_global_prefs())
    return language or language_for_filename(filename)


def is_udl_language(language):
    return bool(find_lexres_for_language(language))


def effective_font(font_list):
    """ko/fonts getEffectiveFont: the first installed family of a CSS
    font list, else its last entry."""
    stack = [f.strip().replace('"', "").replace("'", "") for f in (font_list or "").split(",")]
    stack = [f for f in stack if f]
    installed = set(QFontDatabase.families())
    for face in stack:
        if face in installed:
            return face
    return stack[-1] if stack else _editor_font()


def editor_font_settings(prefs, scheme=None, alternate=False):
    """koScintillaSchemeService: the scheme's default_fixed face, size and
    lineSpacing, unless editor-font-defer is off: then the prefs'. With
    the alternate face type (cmd_fontFixed) a scheme preferring fixed
    fonts gives its proportional face (the prefs' font is the fixed one)."""
    if alternate and scheme is not None:
        name = "default_proportional" if scheme.prefer_fixed else "default_fixed"
        face, size, spacing = editor_font_settings(prefs, scheme)
        other = scheme.common.get(name) or {}
        if other.get("face"):
            face = effective_font(other["face"])
        return face, size, spacing
    if prefs is None or prefs.get("editor-font-defer", True):
        if scheme is None:
            return _editor_font(), EDITOR_FONT_SIZE, LINE_SPACING
        default = scheme.default_style()
        try:
            size = int(default.get("size") or EDITOR_FONT_SIZE)
        except (TypeError, ValueError):
            size = EDITOR_FONT_SIZE
        try:
            spacing = int(float(default.get("lineSpacing", LINE_SPACING)))
        except (TypeError, ValueError):
            spacing = LINE_SPACING
        face = effective_font(default.get("face")) if default.get("face") else _editor_font()
        return face, size, spacing
    try:
        size = int(prefs.get("editor-font-size", EDITOR_FONT_SIZE))
    except (TypeError, ValueError):
        size = EDITOR_FONT_SIZE
    try:
        spacing = int(prefs.get("editor-line-spacing", LINE_SPACING))
    except (TypeError, ValueError):
        spacing = LINE_SPACING
    return effective_font(prefs.get("editor-font", "")), size, spacing


def _gtk_line_height_correction(face=None, size=None):
    font = QFont(face or _editor_font())
    font.setPointSizeF(size or EDITOR_FONT_SIZE)
    metrics = QFontMetricsF(font)
    gtk = math.ceil(metrics.ascent()) + math.ceil(metrics.descent())
    return max(0, gtk - round(metrics.ascent() + metrics.descent()))


def _editor_font():
    installed = set(QFontDatabase.families())
    for face in EDITOR_FONT_FACES:
        if face in installed:
            return face
    return QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()


class CodeEditor(ScintillaEdit):
    breakpointClicked = Signal(int)  # 0-based line, a click in the breakpoint margin

    def __init__(self, parent=None):
        super().__init__(parent)
        # Scintilla starts with CRLF on Windows: LF everywhere, documents
        # get theirs from the file or the endOfLine pref (main_window).
        self.setEOLMode(Scintilla.EndOfLine.Lf)
        # A dropped file or URL opens (main_window.open_dropped_urls).
        self.uriDropped.connect(self._uri_dropped)
        self._lexer = None
        self._udl_interpreter = None
        self._udl_language = None
        self._udl_runs = ([], [])  # byte starts, UDL style numbers
        # Komodo's name for a Pygments-lexed (or unlexed) buffer's language,
        # when it came from Komodo's file associations or language menu.
        self._komodo_language = None
        self._rehighlighting = False
        # Plain attribute, not a Qt property: ScintillaEdit already has an
        # (unrelated, read-only) meta-property literally named "filepath",
        # which silently swallows writes via setProperty("filepath", ...).
        self.filepath = None
        # koDocument.encoding: how the file is written (file_encoding).
        self.encoding = "utf-8"
        self.use_bom = False
        # Set instead of `filepath` when this tab is editing a toolbox
        # snippet's content (see main_window._open_snippet_editor) --
        # mirrors legacy Komodo opening snippets via a virtual `snippet2://`
        # URL in the main editor rather than a small dialog. Saving writes
        # back to the toolbox item's .komodotool file, not a real path.
        self.toolbox_item = None
        # koDocument._lastmd5: the file as last loaded or saved (disk_check.py).
        self.disk_md5 = None
        # koDocument.isDirty set without an edit: a file that changed on
        # disk counts as modified until it is reloaded or saved.
        self._forced_dirty = False

        # Bumped on every real text change (see _on_modified below). Used
        # by main_window.py to detect and drop stale codeintel completion
        # responses -- the OOP round-trip is async and can take a few
        # seconds on a cold cache, so the buffer may well have changed by
        # the time a response arrives.
        self.edit_generation = 0

        self.setCodePage(SC_CP_UTF8)
        # The colors and fonts come from the color scheme (apply_scheme,
        # once the prefs are in place below).
        self._scheme_applied = None
        self.scheme_override = None
        self._brace_timer = QTimer(self)
        self._brace_timer.setSingleShot(True)
        self._brace_timer.setInterval(BRACE_MATCH_DELAY_MS)
        self._brace_timer.timeout.connect(self._on_update_ui_debounced)
        self._ui_updated = 0
        self.updateUi.connect(self._on_update_ui)
        # Matching tags (tag_match.py): the click mark and its timer, and
        # the "lite multicaret" of a tag name selected with its match.
        self._tag_flash_timer = QTimer(self)
        self._tag_flash_timer.setSingleShot(True)
        self._tag_flash_timer.timeout.connect(lambda: tag_match.clear(self))
        self._lite_multicaret = False
        self._lite_selections = None  # the selections as last seen in it
        self._lite_cancel_on_modify = False

        self.setMarginTypeN(LINE_NUMBER_MARGIN, Scintilla.MarginType.Number)
        self.setMarginMaskN(LINE_NUMBER_MARGIN, 0)
        self._line_count = 0
        self._line_numbers_visible = True
        self._update_line_number_margin()

        # Margin 0: clickable breakpoint gutter (see debugger/ -- there is
        # no legacy breakpoint UI to match, this is a from-scratch design).
        self.setMarginTypeN(BREAKPOINT_MARGIN, Scintilla.MarginType.Symbol)
        self.setMarginWidthN(BREAKPOINT_MARGIN, 16)
        self.setMarginSensitiveN(BREAKPOINT_MARGIN, True)
        self.setMarginMaskN(BREAKPOINT_MARGIN, BREAKPOINT_MASK | (1 << MARKER_CURRENT_ARROW))
        self.markerDefine(MARKER_BREAKPOINT, Scintilla.MarkerSymbol.Circle)
        self.markerSetBack(MARKER_BREAKPOINT, colour_from_scintilla(BREAKPOINT_COLOR))
        self.markerDefine(MARKER_BREAKPOINT_COND, Scintilla.MarkerSymbol.Circle)
        self.markerSetBack(MARKER_BREAKPOINT_COND, colour_from_scintilla(BREAKPOINT_COND_COLOR))
        # A disabled breakpoint: the outline only (its fill is the
        # background, set with the scheme).
        self.markerDefine(MARKER_BREAKPOINT_DISABLED, Scintilla.MarkerSymbol.Circle)
        self.markerSetFore(MARKER_BREAKPOINT_DISABLED, colour_from_scintilla(BREAKPOINT_COLOR))
        self.markerDefine(MARKER_CURRENT_ARROW, Scintilla.MarkerSymbol.ShortArrow)
        self.markerSetBack(MARKER_CURRENT_ARROW, colour_from_scintilla(CURRENT_LINE_COLOR))
        # Komodo's bookmark pixmap shares the symbol margin.
        editor_commands.setup_bookmark_marker(self, BREAKPOINT_MARGIN)

        # Current-execution-line highlight: a full-line background marker,
        # not tied to any margin -- set/cleared by main_window.py while a
        # debug session is stopped.
        # (apply_scheme mixes its colour into the scheme's background.)
        self.markerDefine(MARKER_CURRENT_LINE, Scintilla.MarkerSymbol.Background)
        self.markerSetBack(MARKER_CURRENT_LINE, colour_from_scintilla(CURRENT_LINE_COLOR))

        # Margin 3: folding gutter, driven by udl/interpreter.py's
        # compute_fold_levels() for UDL-lexed buffers (see _rehighlight
        # below) -- Pygments-lexed buffers have no fold levels, so no
        # margin. The markers follow the editFoldStyle pref
        # (_apply_fold_style).
        self.setMarginTypeN(FOLD_MARGIN, Scintilla.MarginType.Symbol)
        self.setMarginWidthN(FOLD_MARGIN, 0)
        self.setMarginMaskN(FOLD_MARGIN, Scintilla.MaskFolders)
        self._fold_style = "none"
        # Let Scintilla handle margin clicks/line show-hide itself instead
        # of routing SCN_MARGINCLICK through marginClicked (which this
        # class already uses for the breakpoint margin) -- no container-side
        # fold-toggle code needed.
        self.setAutomaticFold(
            Scintilla.AutomaticFold.Click
            | Scintilla.AutomaticFold.Show
            | Scintilla.AutomaticFold.Change
        )

        self.marginClicked.connect(self._on_margin_clicked)

        self.modified.connect(self._on_modified)
        # koDocument's tabstop insertion table (tabstops.py), None if none.
        self.tabstop_table = None
        self.in_linked_tabstop = False
        self.calltips = None  # calltips.CallTips, set by MainWindow
        # views-buffer.p.xml hyperlinks: the one shown, whether Ctrl
        # allows them, the mouse position, the selection before a click.
        self.hyperlink = None
        self._hyperlink_allowed = False
        self.last_mouse_xy = (0, 0)
        self._press_selection = None
        self._dwell_timer = QTimer(self)
        self._dwell_timer.setSingleShot(True)
        self._dwell_timer.setInterval(500)
        self._dwell_timer.timeout.connect(self._hyperlink_dwell)
        # ko.codeintel.highlightVariable, with the window's codeintel.
        self.variable_highlighter = variable_highlight.VariableHighlighter(
            self, self._definitions_at, self._codeintel_enabled)
        self._variable_timer = QTimer(self)
        self._variable_timer.setSingleShot(True)
        self._variable_timer.timeout.connect(self._highlight_variable_from_keyboard)

        # editor_commands.cut/undo: where the last line cut happened and
        # what it collected (koScintillaController._lastcutposition).
        self.last_cut_position = None
        self.cut_buffer = ""

        # The document's prefs (koDocumentBase.prefs), under the global
        # or project ones; MainWindow swaps in the file's own via use_prefs.
        self._prefs = PrefSet(get_global_prefs())
        # lint.js's view.lintBuffer, for the views MainWindow lints.
        self.lint = None
        self.charAdded.connect(self._on_char_added)
        soft_chars.setup(self)
        self._apply_editor_prefs()
        self._prefs.changed.connect(self._on_pref_changed)

    @property
    def prefs(self):
        return self._prefs

    def use_prefs(self, prefs):
        """Show `prefs` (a file's own, or a peer view's) from now on."""
        if prefs is self._prefs:
            return
        self._prefs.changed.disconnect(self._on_pref_changed)
        self._prefs = prefs
        prefs.changed.connect(self._on_pref_changed)
        self._apply_editor_prefs()
        self.relint("prefs changed")

    def enable_linting(self):
        """Give the view a lintBuffer and check it (lint.js
        lintBuffer's creation with the view)."""
        if self.lint is None:
            self.lint = lint.LintBuffer(self)
            lint.setup_indicators(self)
        self.lint.request("initialization")

    def relint(self, reason=""):
        """A lint request after the buffer's language or prefs changed."""
        if self.lint is not None:
            self.lint.request(reason)

    def _uri_dropped(self, uri):
        window = self.window()
        if hasattr(window, "open_dropped_urls"):
            window.open_dropped_urls([uri])

    # koDocumentSettingsManager._apply_<pref>: how each editor pref shows
    # in a view. Applied when the view is created and again whenever the
    # pref changes; the View menu's toggles change only the view, as in
    # Komodo (koLanguageCommandHandler._do_cmd_viewWhitespace etc.).

    def _apply_caret_policy(self, prefs):
        slop = prefs.get("ySlop")
        self.setYCaretPolicy(_CARET_POLICY, slop)
        self.setVisiblePolicy(Scintilla.VisiblePolicy.Slop | Scintilla.VisiblePolicy.Strict, slop)
        self.setXCaretPolicy(_CARET_POLICY,
                             prefs.get("xSlop") * self.textWidth(Scintilla.StylesCommon.Default, " "))

    def _apply_edge(self, prefs):
        self.setEdgeColumn(prefs.get("editAutoWrapColumn"))
        # Komodo's schemes prefer fixed fonts, which get a line.
        # _updateEdge: a line in fixed fonts, else a background.
        fixed = self.scheme().prefer_fixed != self.alternate_face()
        if not prefs.get("editUseEdge"):
            self.setEdgeMode(Scintilla.EdgeVisualStyle.None_)
        else:
            self.setEdgeMode(Scintilla.EdgeVisualStyle.Line if fixed else Scintilla.EdgeVisualStyle.Background)

    def alternate_face(self):
        """editUseAlternateFaceType: the view shows the scheme's other
        (proportional) font (cmd_fontFixed)."""
        return bool(self._prefs.get("editUseAlternateFaceType"))

    def _apply_font(self, prefs):
        """The editor font prefs (Appearance): every style's face and size
        (line numbers keep their own size), and the line spacing split
        floor above, ceil below."""
        if self.scheme_override is not None:
            prefs = None  # the scheme's own font
        face, size, spacing = editor_font_settings(prefs, self.scheme(), self.alternate_face())
        for style in range(Scintilla.StylesCommon.Max + 1):
            self.styleSetFont(style, face)
            if style != Scintilla.StylesCommon.LineNumber:
                self.styleSetSize(style, size)
        # Same split as koScintillaSchemeService: floor above, ceil below.
        # Komodo's GTK Scintilla also rounds the font's ascent and descent
        # up separately, while the Qt platform layer rounds their sum
        # (DejaVu Sans Mono 11pt: 14 + 4 = 18 vs round(17.45) = 17). The
        # lost pixel is the ascent's (pixel-compared: the text sat 1px
        # high), so the difference goes above, for Komodo's 20px line
        # pitch and baseline.
        self.setExtraAscent(spacing // 2 + _gtk_line_height_correction(face, size))
        self.setExtraDescent(spacing - spacing // 2)
        self._update_line_number_margin()
        self._update_elastic_tabstops()  # the cells' widths change

    def _set_style(self, style_id, style, default, always=False):
        """applyScheme's setters for one style: what differs from the
        default (everything for linenumbers and fold markers)."""
        for aspect, setter in (("fore", self.styleSetFore), ("back", self.styleSetBack),
                               ("bold", self.styleSetBold), ("italic", self.styleSetItalic),
                               ("eolfilled", self.styleSetEOLFilled)):
            value = style.get(aspect)
            if value is not None and (always or value != default.get(aspect)):
                setter(style_id, colour_from_scintilla(int(value)) if aspect in ("fore", "back") else bool(value))

    def scheme(self):
        """The scheme this view shows: scheme_override (the Color Scheme
        Editor's sample) or the editor-scheme pref's."""
        return self.scheme_override if self.scheme_override is not None else schemes.current(self._prefs)

    def apply_scheme(self):
        """koScintillaSchemeService.applyScheme: the scheme's colors for
        this view's language."""
        scheme = self.scheme()
        language = self.language_name()
        self._scheme_applied = (scheme, language)
        alternate = self.alternate_face()
        default = scheme.default_style(language, alternate)
        # styleClearAll() copies STYLE_DEFAULT's attributes to every style,
        # so the default goes first.
        self.styleSetFore(STYLE_DEFAULT, colour_from_scintilla(int(default.get("fore", 0))))
        self.styleSetBack(STYLE_DEFAULT, colour_from_scintilla(int(default.get("back", 0xFFFFFF))))
        self.styleSetBold(STYLE_DEFAULT, bool(default.get("bold")))
        self.styleSetItalic(STYLE_DEFAULT, bool(default.get("italic")))
        self.styleSetEOLFilled(STYLE_DEFAULT, bool(default.get("eolfilled")))
        self.styleClearAll()
        for style_id, name in schemes.STYLE_COMMON_NAMES.items():
            self._set_style(style_id, scheme.style(name, language, alternate), default)
        for style_id, name in schemes.DIFF_COMMON_NAMES.items():
            self._set_style(style_id, scheme.style(name, "Diff", alternate), default)
        numbers = scheme.style("linenumbers", language)
        self._set_style(Scintilla.StylesCommon.LineNumber, numbers, default, always=True)
        self.styleSetSize(Scintilla.StylesCommon.LineNumber, int(numbers.get("size") or LINE_NUMBER_FONT_SIZE))
        for style_id, name in ((Scintilla.StylesCommon.BraceLight, "bracehighlight"),
                               (Scintilla.StylesCommon.BraceBad, "bracebad"),
                               (Scintilla.StylesCommon.ControlChar, "control characters"),
                               (Scintilla.StylesCommon.IndentGuide, "indent guides")):
            self._set_style(style_id, scheme.style(name, language), default)

        colors, booleans = scheme.colors, scheme.booleans
        self.setCaretFore(colour_from_scintilla(int(colors.get("caretFore", default.get("fore", 0)))))
        self.setSelBack(True, colour_from_scintilla(int(colors.get("selBack", 0x4C4444))))
        self.setSelFore(bool(booleans.get("useSelFore")), colour_from_scintilla(int(colors.get("selFore", 0xFFFFFF))))
        self.setCaretLineBack(colour_from_scintilla(int(colors.get("caretLineBack", 0x242020))))
        self.setCaretLineVisible(bool(booleans.get("caretLineVisible", True)))
        if "edgeColor" in colors:
            self.setEdgeColour(colour_from_scintilla(int(colors["edgeColor"])))
        if colors.get("whitespaceColor") is not None:
            self.setWhitespaceFore(True, colour_from_scintilla(int(colors["whitespaceColor"])))
        else:
            self.setWhitespaceFore(False, colour_from_scintilla(0))
        # Fold markers, their colors swapped ("Scintilla swaps the fore and
        # back colors for margins"), and the margin where there are none.
        fold = dict(default)
        fold.update(scheme.common.get("fold markers", {}))
        fold.update(scheme.languages.get(language, {}).get("fold markers", {}) if language else {})
        for marker in FOLD_MARKERS:
            if fold.get("back") is not None:
                self.markerSetFore(marker, colour_from_scintilla(int(fold["back"])))
            if fold.get("fore") is not None:
                self.markerSetBack(marker, colour_from_scintilla(int(fold["fore"])))
        margin = colors.get("foldMarginColor")
        self.setFoldMarginColour(margin is not None, colour_from_scintilla(int(margin or 0)))
        self.setFoldMarginHiColour(margin is not None, colour_from_scintilla(int(margin or 0)))
        for marker in (MARKER_BREAKPOINT, MARKER_BREAKPOINT_COND, MARKER_CURRENT_ARROW):
            self.markerSetFore(marker, colour_from_scintilla(int(default.get("fore", 0))))
        back = colour_from_scintilla(int(default.get("back", 0xFFFFFF)))
        self.markerSetBack(MARKER_BREAKPOINT_DISABLED, back)
        # The debugger's current line: a third of its amber over the
        # background, so the text's colours stay readable (the Qt
        # platform layer draws no translucent markers).
        amber = colour_from_scintilla(CURRENT_LINE_COLOR)
        self.markerSetBack(MARKER_CURRENT_LINE, QColor(
            *(round(a * 0.35 + b * 0.65) for a, b in
              ((amber.red(), back.red()), (amber.green(), back.green()), (amber.blue(), back.blue())))))
        schemes.apply_indicators(self, scheme)
        self._apply_font(self._prefs)
        if getattr(self, "minimap", None) is not None:
            self.minimap.copy_styles()

    def _relex(e, p):
        if e._lexer is not None or e._udl_interpreter is not None:
            e._rehighlight()

    def _apply_word_chars(e, p=None):
        """koDocumentSettingsManager: a language's variableIndicators are
        word characters too (double-click selects "$var")."""
        indicators = variable_indicators(e.language_name(), get_global_prefs())
        if indicators:
            e.setWordChars(_WORD_LETTERS + indicators)
        else:
            e.setCharsDefault()

    _PREF_APPLIERS = {
        "editor-scheme": lambda e, p: e.apply_scheme(),
        "editUseAlternateFaceType": lambda e, p: (e.apply_scheme(), e._apply_edge(p)),
        "editor-font-defer": _apply_font,
        "editor-font": _apply_font,
        "editor-font-size": _apply_font,
        "editor-line-spacing": _apply_font,
        "useTabs": lambda e, p: e.apply_indentation(),
        "tabWidth": lambda e, p: e.apply_indentation(),
        "indentWidth": lambda e, p: e.apply_indentation(),
        "useSmartTabs": lambda e, p: e.apply_indentation(),
        "showWhitespace": lambda e, p: e.setViewWS(1 if p.get("showWhitespace") else 0),
        "showEOL": lambda e, p: e.setViewEOL(bool(p.get("showEOL"))),
        "showLineNumbers": lambda e, p: e.set_line_numbers_visible(p.get("showLineNumbers") is not False),
        "showIndentationGuides": lambda e, p: e.setIndentationGuides(
            INDENT_GUIDES if p.get("showIndentationGuides") else 0),
        "caretStyle": lambda e, p: e.setCaretStyle(p.get("caretStyle")),
        "caretWidth": lambda e, p: e.setCaretWidth(p.get("caretWidth")),
        "editWrapType": lambda e, p: e.setWrapMode(p.get("editWrapType") or 0),
        "editWordWrapMarker": lambda e, p: e.setWrapVisualFlags(p.get("editWordWrapMarker")),
        "editWordWrapIndentation": lambda e, p: e.setWrapIndentMode(p.get("editWordWrapIndentation")),
        "editUseEdge": _apply_edge,
        "editAutoWrapColumn": _apply_edge,
        "ySlop": _apply_caret_policy,
        "xSlop": _apply_caret_policy,
        "scrollWidth": lambda e, p: e.setScrollWidth(p.get("scrollWidth")),
        "scrollWidthTracking": lambda e, p: e.setScrollWidthTracking(bool(p.get("scrollWidthTracking"))),
        "scrollEndAtLastLine": lambda e, p: e.setEndAtLastLine(bool(p.get("scrollEndAtLastLine"))),
        "editFoldLines": lambda e, p: e.setFoldFlags(
            Scintilla.FoldFlag.LineAfterContracted if p.get("editFoldLines") else 0),
        "editFoldStyle": lambda e, p: e._apply_fold_style(p.get("editFoldStyle") or "none"),
        # Ctrl+click adds a selection (views-buffer.xml collapses them
        # again when the pref is off); typing goes to all of them.
        "enableMultipleSelectionMouse": lambda e, p: (
            e.setMultipleSelection(bool(p.get("enableMultipleSelectionMouse"))),
            e.setAdditionalSelectionTyping(True)),
        "enableElasticTabstops": lambda e, p: e._apply_elastic_tabstops(),
        # File Preferences > Advanced (koDocument's colorizing_enabled),
        # and fold.at.else; one applier, so the view lexes once on setup.
        "colorizing_enabled": _relex,
        "foldSeparateBlockParts": _relex,
        "phpDoubleClickSelectsEntireVariable": _apply_word_chars,
    }
    EDITOR_PREFS = frozenset(_PREF_APPLIERS)

    def _apply_fold_style(self, style):
        """scintilla.xml setFoldStyle / _apply_editFoldStyle."""
        self._fold_style = style if style in FOLD_STYLES else "none"
        if self._fold_style == "none":
            # Unfold everything, so nothing stays hidden without a margin.
            self.foldAll(Scintilla.FoldAction.Expand)
            self.setMarginWidthN(FOLD_MARGIN, 0)
            return
        markers = FOLD_STYLES[self._fold_style]
        for marker in FOLD_MARKERS:
            self.markerDefine(marker, markers.get(marker, Scintilla.MarkerSymbol.Empty))
        if self._has_fold_margin():
            self.setMarginWidthN(FOLD_MARGIN, FOLD_MARGIN_WIDTH)

    def _has_fold_margin(self):
        """_apply_editFoldStyle: the margin for foldable languages."""
        if self._fold_style == "none":
            return False
        return self._udl_interpreter is not None or folding.foldable(self.language_name())

    # Komodo's editor keybindings for Return and Backspace
    # (cmd_newline*, cmd_backSmart): automatic indentation.
    _NEWLINE_STYLES = {
        Qt.KeyboardModifier.NoModifier: None,  # cmd_newline: editAutoIndentStyle
        Qt.KeyboardModifier.ShiftModifier: None,  # cmd_newlineExtra
        Qt.KeyboardModifier.ControlModifier: "none",  # cmd_newlineBare
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier: "plain",  # newlineSame
    }

    def indent_rules(self, pos=None):
        """The indentation rules at `pos` (default: the caret): in a UDL
        buffer those of the sub-language there (KoUDLLanguage's
        _getLangSvcAndStyleInfoFromScimoz), e.g. HTML's in PHP markup."""
        return indentation.language_rules(self.sub_language(pos))

    def sub_language(self, pos=None):
        """koDocument.subLanguage: in a UDL buffer the language of the
        family at `pos` (default: the caret), else the buffer's."""
        language = self.language_name()
        families = indentation.language_rules(language).get("udl_families")
        if self._udl_interpreter is None or not families or not self.length():
            return language
        pos = min(self.currentPos() if pos is None else pos, self.length() - 1)
        return families.get(udl_styles.family(self._meaningful_udl_style(pos))) or language

    def udl_style_at(self, pos):
        """The UDL style number (SCE_UDL_*) the UDL lexer gave the byte at
        `pos`, or None outside a UDL buffer's text."""
        starts, styles = self._udl_runs
        index = bisect.bisect_right(starts, pos) - 1
        return styles[index] if index >= 0 and pos < self.length() else None

    def _meaningful_udl_style(self, pos):
        """_get_meaningful_style, simplified: at a family's default style
        right after another family, the style on the left counts."""
        right = self.udl_style_at(pos)
        if pos == 0 or right not in udl_styles.DEFAULT_STYLES:
            return right
        left = self.udl_style_at(pos - 1)
        return left if udl_styles.family(left) != udl_styles.family(right) else right

    # Variable highlighting (codeintel.p.js) -----------------------------

    def _codeintel_enabled(self):
        enabled = getattr(self.window(), "codeintel_enabled", None)
        return bool(enabled and enabled(self))

    def _definitions_at(self, pos, callback):
        info = getattr(self.window(), "definition_info", None)
        if info is not None:
            info(self, pos, lambda defns, _message: callback(defns))

    def _highlight_variable_from_keyboard(self):
        if not self.variable_highlighter.highlight("keyboard"):
            variable_highlight.clear(self)

    # Hyperlinks (views-buffer.p.xml) ------------------------------------

    def set_hyperlink(self, link):
        self.indicSetStyle(hyperlinks.INDICATOR, link.handler.indic_style)
        self.indicSetFore(hyperlinks.INDICATOR, QColor(*link.handler.indic_color))
        self.setIndicatorCurrent(hyperlinks.INDICATOR)
        self.indicatorClearRange(0, self.length())
        self.indicatorFillRange(link.start, link.end - link.start)
        self.hyperlink = link

    def check_hyperlinks(self, position, reason):
        return hyperlinks.show(self, position, reason)

    def remove_hyperlinks(self, reason):
        if self.hyperlink is not None and self.hyperlink.remove(self, reason):
            self.setIndicatorCurrent(hyperlinks.INDICATOR)
            self.indicatorClearRange(0, self.length())
            self.hyperlink = None

    def _hyperlink_at_mouse(self, reason):
        x, y = self.last_mouse_xy
        pos = self.positionFromPointClose(x, y)
        if pos >= 0 and QApplication.mouseButtons() == Qt.MouseButton.NoButton:
            self.check_hyperlinks(pos, reason)
        if self.hyperlink is not None:
            self._dwell_timer.start()

    def _hyperlink_dwell(self):
        if self.hyperlink is not None and self._hyperlink_allowed:
            self.hyperlink.dwell(self)

    def mouseMoveEvent(self, event):
        point = event.position().toPoint()
        self.last_mouse_xy = (point.x(), point.y())
        if self._hyperlink_allowed:
            self.remove_hyperlinks("mousemove")
            self._hyperlink_at_mouse("mousemove")
        super().mouseMoveEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Control:
            self._hyperlink_allowed = False
        if not self._hyperlink_allowed:
            self.remove_hyperlinks("keyup")
        super().keyReleaseEvent(event)

    def _hyperlink_click(self, event):
        """The click handler: Ctrl+click jumps, unless it is in the
        selection (drag-copying it) or adds to a multiple selection."""
        link, before = self.hyperlink, self._press_selection
        self._press_selection = None
        if event.button() != Qt.MouseButton.LeftButton or link is None:
            return
        point = event.position().toPoint()
        pos = self.positionFromPointClose(point.x(), point.y())
        if pos < 0 or before is None:
            return
        anchor, caret, selections = before
        anchor, caret = min(anchor, caret), max(anchor, caret)
        if selections > 1:
            return
        if anchor == caret or pos < anchor or pos > caret:
            self.setEmptySelection(pos)
            link.jump(self)

    def keyPressEvent(self, event):
        modifiers = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        key = event.key()
        if key == Qt.Key.Key_Control:
            self._hyperlink_allowed = True
            self._hyperlink_at_mouse("keydown")
        elif key not in (Qt.Key.Key_Shift, Qt.Key.Key_Alt, Qt.Key.Key_Meta, Qt.Key.Key_AltGr):
            # bug 89246: other keys end hyperlinks
            self.remove_hyperlinks("keydown")
            self._hyperlink_allowed = False
        old_pos = self.currentPos()
        # A scheme's own binding of the key to an editor command
        # (Emacs' Ctrl+N, Ctrl+E, ...) wins over what the key does here.
        run_key = getattr(self.window(), "run_editor_key", None)
        if run_key is not None and run_key(event):
            soft_chars.caret_moved(self, old_pos)
            return
        text = event.text()
        typed = (len(text) == 1 and text.isprintable() and not modifiers & (
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
            | Qt.KeyboardModifier.MetaModifier))
        if typed and self._typed_trigger(text, modifiers):
            return
        if typed and soft_chars.type_over(self, text):
            return
        if (key == Qt.Key.Key_Tab and modifiers == Qt.KeyboardModifier.NoModifier
                and self._prefs.get("enableSmartTabSkipsSoftCharacters") and soft_chars.skip(self)):
            return
        if key == Qt.Key.Key_Escape and not self.autoCActive() and not self.callTipActive():
            # cmd_cancel (bound to Escape) without being a window shortcut,
            # so Escape still reaches find bars and other panes.
            editor_commands.cancel(self)
        if (key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not self.autoCActive()
                and self.selections() == 1 and modifiers in self._NEWLINE_STYLES):
            if self.callTipActive():
                self.callTipCancel()
            indentation.newline(self, self.indent_rules(), self._NEWLINE_STYLES[modifiers],
                                self._prefs.get("editAutoIndentStyle") or "smart",
                                continue_comments=modifiers == Qt.KeyboardModifier.ShiftModifier)
            self.scrollCaret()
            return
        if key == Qt.Key.Key_Backspace:
            tabstops.handle_backspace(self)
        elif key == Qt.Key.Key_Delete:
            tabstops.handle_delete(self)
        if (key == Qt.Key.Key_Backspace and modifiers == Qt.KeyboardModifier.NoModifier
                and not self.autoCActive()):
            soft_chars.before_backspace(self)
            indentation.back_smart(self, bool(self._prefs.get("editBackspaceDedents")))
            self.scrollCaret()
            return
        super().keyPressEvent(event)
        if not typed:
            soft_chars.caret_moved(self, old_pos)

    _WRAP_PAIRS = {"(": ")", "[": "]", "{": "}", "<": ">"}

    def _typed_trigger(self, char, modifiers=Qt.KeyboardModifier.NoModifier):
        """views-editor's keypress handler: a typed delimiter wraps the
        selection (editSmartWrapSelection), else a trigger character
        expands an auto-abbreviation. True when the key is used up."""
        prefs = self._prefs
        if (prefs.get("editSmartWrapSelection") and self.selections() == 1
                and not self.selectionEmpty() and char in (prefs.get("wrapSelectionDelimiters") or "")):
            start, end = self.selectionStart(), self.selectionEnd()
            if prefs.get("wrapSelectionOnlyPlainText"):
                # Plain text: all of the selection in one style.
                style = self.styleAt(start)
                if any(self.styleAt(i) != style for i in range(start + 1, end)):
                    return False
            selected = self.textRange(start, end)
            replacement = char + selected + self._WRAP_PAIRS.get(char, char)
            if prefs.get("editSmartWrapSelectionKeep"):
                self.targetFromSelection()
                self.replaceTarget(replacement)
                self.setSel(self.targetStart() + 1, self.targetEnd() - 1)
            else:
                self.replaceSel(replacement)
            return True
        if (prefs.get("enableAutoAbbreviations") and not self.autoCActive() and self.selections() == 1
                and self.selectionMode() not in (int(Scintilla.SelectionMode.Rectangle),
                                                 int(Scintilla.SelectionMode.Thin))
                and not (char == " " and modifiers & Qt.KeyboardModifier.ShiftModifier)
                and char in abbrev.trigger_characters(prefs)):
            expand = getattr(self.window(), "expand_auto_abbreviation", None)
            return bool(expand and expand(self))
        return False

    def event(self, event):
        # Tab is cmd_indent's window shortcut; over soft characters the
        # editor takes it (enableSmartTabSkipsSoftCharacters).
        if (event.type() == QEvent.Type.ShortcutOverride and event.key() == Qt.Key.Key_Tab
                and event.modifiers() == Qt.KeyboardModifier.NoModifier
                and self._prefs.get("enableSmartTabSkipsSoftCharacters")
                and soft_chars.is_soft(self, self.currentPos())):
            event.accept()
            return True
        if event.type() == QEvent.Type.ToolTip and self.lint is not None:
            pos = self.positionFromPointClose(int(event.pos().x()), int(event.pos().y()))
            text = lint.tooltip_text(self, self.lint.results, pos) if pos >= 0 else ""
            if text:
                QToolTip.showText(event.globalPos(), text, self)
            else:
                QToolTip.hideText()
                event.ignore()
            return True
        return super().event(event)

    def wheelEvent(self, event):
        # editEnableMouseZoom off (suppressZoomOnScrollWheel): Ctrl+wheel
        # scrolls; ScintillaEditBase zooms whenever Ctrl is down.
        ctrl = (event.modifiers() | QApplication.keyboardModifiers()) & Qt.KeyboardModifier.ControlModifier
        if ctrl and self._prefs.get("editEnableMouseZoom") is False:
            QAbstractScrollArea.wheelEvent(self, event)
            return
        super().wheelEvent(event)

    def mousePressEvent(self, event):
        soft_chars.harden(self)  # scintilla.xml mouseup
        # Before Scintilla adds a caret or selects for the Ctrl+click.
        self._press_selection = (self.anchor(), self.currentPos(), self.selections())
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            # views-buffer.p.xml click: _flashMatchingTag
            self._flash_matching_tag()
        self._hyperlink_click(event)
        self.remove_hyperlinks("mouseup")
        self._hyperlink_allowed = False
        if self._prefs.get("codeintel_highlight_variables_auto_mouse"):
            self._variable_timer.stop()
            self.variable_highlighter.highlight("mouse")
        # views-editor.p.xml mouseup: after Scintilla's own handling.
        QTimer.singleShot(50, self, self._edit_matching)

    def focusOutEvent(self, event):
        tag_match.clear(self)  # views-buffer.p.xml blur: clearMatchingTag
        self.remove_hyperlinks("blur")
        self._hyperlink_allowed = False
        super().focusOutEvent(event)

    def _on_update_ui(self, updated):
        """onUpdateUI: the lite multicaret of a matching tag ends when only
        the selection moves (a matching delimiter's after one change too);
        the brace and tag guides wait 200 ms."""
        updated = int(updated)
        if self._lite_multicaret:
            if self.selections() <= 1:
                self._lite_multicaret = False
            elif updated & int(Scintilla.Update.Content) and not self._lite_cancel_on_modify:
                self._lite_selections = self._selection_state()
            elif (updated & int(Scintilla.Update.Content)
                  or self._selection_state() != self._lite_selections):
                for n in range(self.selections() - 1, 0, -1):
                    self.dropSelectionN(n)
                self._lite_multicaret = False
        if updated & int(Scintilla.Update.Selection) and QApplication.mouseButtons() == Qt.MouseButton.NoButton:
            self._edit_matching()
        if updated & int(Scintilla.Update.Selection):
            tabstops.check_for_obsolete(self)
            if self.calltips is not None and self.callTipActive():
                self.calltips.update()
        self._ui_updated |= updated
        self._brace_timer.start()

    def _on_update_ui_debounced(self):
        updated, self._ui_updated = self._ui_updated, 0
        editor_commands.brace_match(self)
        if updated & (int(Scintilla.Update.Content) | int(Scintilla.Update.Selection)):
            tag_match.highlight_guide(self)

    def _flash_matching_tag(self):
        try:
            found = tag_match.flash(self, self._prefs)
        except Exception:  # never in the way of a click
            log.exception("_flashMatchingTag")
            return
        interval = tag_match.clear_interval(self._prefs)
        if found and interval > 0:
            self._tag_flash_timer.start(interval)

    def _edit_matching(self):
        """onEditMatchingTags and onEditMatchingDelim."""
        if tag_match.edit_matching_tag(self, self._prefs):
            self._lite_cancel_on_modify = False
        elif tag_match.edit_matching_delimiter(self, self._prefs):
            # One change replaces both delimiters, then a single caret again.
            self._lite_cancel_on_modify = True
        else:
            return
        self._lite_multicaret = True
        self._lite_selections = self._selection_state()

    def _selection_state(self):
        return tuple((self.selectionNCaret(n), self.selectionNAnchor(n)) for n in range(self.selections()))

    def focusInEvent(self, event):
        soft_chars.harden(self)
        super().focusInEvent(event)

    def _on_char_added(self, ch):
        """views-buffer.xml: keyPressed() for electric braces and soft
        characters."""
        hook = getattr(self.window(), "codeintel_char_added", None)
        if hook is not None and ch > 0:
            hook(self, chr(ch))  # ko.codeintel.trigger
        if ch > 127 or not self._prefs.get("editElectricBrace") or self.selections() > 1:
            return
        char = chr(ch)
        rules = self.indent_rules(self.positionBefore(self.currentPos()))
        if (char == ":" and rules["supportsSmartIndent"] == "python" and self._prefs.get("dedentOnColon")
                and indentation.dedent_on_colon(self)):
            return
        if char == ">" and rules["supportsSmartIndent"] == "XML" and self._udl_interpreter is not None:
            xml_indent.gt_typed(self, rules["name"], bool(rules.get("isHTMLLanguage")),
                                bool(self._prefs.get("codeintelAutoInsertEndTag")))
            return
        if rules["supportsSmartIndent"] == "keyword" and char not in "\r\n":
            from qtedit import keyword_indent
            if (char == "|" and rules["name"] == "Ruby"
                    and (self._prefs.get("editAutoIndentStyle") or "smart").startswith("smart")
                    and keyword_indent.ruby_do_header(self, rules)):
                return
            keyword_indent.key_pressed(self, rules, char, self._prefs)
        if char in rules["indent_close_chars"] or char in rules["lineup_close_chars"]:
            indentation.close_char_typed(self, rules, char)
        if self._prefs.get("editSmartSoftCharacters"):
            soft_chars.char_added(self, rules, char,
                                  bool(self._prefs.get("enableSmartSoftCharactersInsideLine")))

    def after_newline(self):
        """keyPressed for a Return, once the new line has its indent
        (Komodo handles the added character after the command)."""
        if not self._prefs.get("editElectricBrace") or self.selections() > 1:
            return
        rules = self.indent_rules(self.positionBefore(self.currentPos()))
        if rules["supportsSmartIndent"] == "keyword":
            from qtedit import keyword_indent
            keyword_indent.key_pressed(self, rules, "\n", self._prefs)

    def _apply_editor_prefs(self):
        for apply in dict.fromkeys(self._PREF_APPLIERS.values()):
            apply(self, self._prefs)

    def _on_pref_changed(self, name):
        apply = self._PREF_APPLIERS.get(name)
        if apply is not None:
            apply(self, self._prefs)
        elif name.startswith("languages/") and name.rsplit("/", 1)[-1] in indentation.INDENT_PREFS:
            self.apply_indentation()
        if self.lint is not None:
            self.lint.pref_changed(name)

    def apply_indentation(self):
        """The view's useTabs/indent/tabWidth: the file's own, else the
        guess from its content (useSmartTabs), else the prefs with the
        language's own first (koDocumentSettingsManager)."""
        use_tabs, indent, tab_width = indentation.indentation_settings(
            self._prefs, self.language_name(), getattr(self, "_indent_guess", None))
        self.setUseTabs(use_tabs)
        self.setIndent(indent)
        self.setTabWidth(tab_width)
        self._update_elastic_tabstops()  # the narrowest column

    def guess_indentation(self):
        """koDocumentBase._guessIndentWidth, when the file is loaded or
        its language changes."""
        prefs = self._prefs
        language = self.language_name()
        self.setTabWidth(int(indentation.language_pref(prefs, language, "tabWidth") or 8))
        # An empty document keeps the prefs (_guessIndentWidth's early return).
        self._indent_guess = indentation.guess_indentation(self, self.tabWidth()) if self.length() else None
        self.apply_indentation()

    def set_lexer_for_filename(self, filename, text=""):
        # koDocument._guessLanguage: koLanguageRegistryService's language
        # for the name ("*.conf" is Apache there) against the one the
        # contents suggest (shebang, mode line, XML), then the older
        # UDL/Pygments guesses.
        language = file_associations.suggest_language_for_file(filename)
        language = language_guess.guess_language(language, text, get_global_prefs(),
                                                 self._report_language_guess)
        if language and self.set_komodo_language(language):
            return
        self._komodo_language = None
        udl_language = _udl_language_for_filename(filename)
        if udl_language and self._set_udl_language(udl_language):
            return
        self._udl_interpreter = None
        try:
            self._lexer = get_lexer_for_filename(
                filename, text, stripnl=False, ensurenl=False
            )
        except ClassNotFound:
            self._lexer = None
        self._rehighlight()

    def _report_language_guess(self, message):
        """koLanguageRegistryService._sendStatusMessage."""
        status_bar = getattr(self.window(), "status_bar", None)
        if status_bar is not None:
            status_bar.showMessage(message, 3000)

    def set_komodo_language(self, language):
        """Lex as Komodo's `language`: its UDL definition, else the Pygments
        lexer for it, else unstyled. Returns False only for a name that
        isn't a Komodo language."""
        if self._set_udl_language(language):
            return True
        if editor_commands.komodo_language_name([language]) is None:
            return False
        self._udl_interpreter = None
        self._lexer = _pygments_lexer_for_komodo_language(language)
        self._komodo_language = editor_commands.komodo_language_name([language])
        self._rehighlight()
        return True

    def set_lexer_by_name(self, name):
        self._komodo_language = None
        if self._set_udl_language(name):
            return
        self._udl_interpreter = None
        try:
            self._lexer = get_lexer_by_name(name, stripnl=False, ensurenl=False)
        except ClassNotFound:
            self._lexer = None
        self._rehighlight()

    def _set_udl_language(self, language_name):
        """Try to lex with a real Komodo UDL language definition instead of
        Pygments. Returns whether one was actually found and loaded."""
        path = find_lexres_for_language(language_name)
        if not path:
            return False
        try:
            parsed = parse_lexres(path)
        except LexResParseError:
            return False
        self._udl_interpreter = UDLInterpreter(parsed)
        self._udl_language = language_name
        self._lexer = None
        self._rehighlight()
        return True

    def language_name(self):
        """Display name of the active language (statusbar language menu)."""
        if self._udl_interpreter is not None:
            return self._udl_language
        if self._komodo_language is not None:
            return self._komodo_language
        if self._lexer is not None:
            # Komodo's name for it ("Batch" for Pygments' "Batchfile").
            return editor_commands.komodo_language_name(
                [self._lexer.name, *self._lexer.aliases]) or self._lexer.name
        return None

    def block_comment_ranges(self):
        """Byte ranges Komodo's reflow.getLine treats as block comments:
        only for JavaScript, CSS and PHP: SCE_C_COMMENTDOC,
        SCE_CSS_COMMENT and SCE_UDL_SSL_COMMENTBLOCK. Unlike Komodo, a
        plain JavaScript "/* */" (LexCPP's SCE_C_COMMENT, which Komodo
        left out, losing the " * " prefix on reflow) counts too. qtedit's
        styles lump all comments together, so this lexes again."""
        language = (self.language_name() or "").lower()
        if language not in ("javascript", "css", "php"):
            return []
        text = self.current_text()
        if self._udl_interpreter is not None:
            spans = [(start, end) for start, end, style in self._udl_interpreter.colorize(text)
                     if style == UDL_SSL_COMMENTBLOCK]
        elif self._lexer is not None:
            spans, pos = [], 0
            for token_type, value in self._lexer.get_tokens(text):
                if token_type in Token.Comment and (
                        language == "css" or value.startswith("/*")):
                    spans.append((pos, pos + len(value)))
                pos += len(value)
        else:
            return []
        return [(len(text[:start].encode("utf-8")), len(text[:end].encode("utf-8")))
                for start, end in spans]

    def language_names(self):
        """Candidate Komodo language names for this buffer: the display
        name, then the Pygments aliases ("Batchfile" is Komodo's "Batch")."""
        names = [self.language_name()]
        if self._udl_interpreter is None and self._lexer is not None:
            names.extend(self._lexer.aliases)
        return [n for n in names if n]

    def current_text(self):
        return self.getText()

    def _apply_elastic_tabstops(self):
        """elastic-tabstops.js observe(enableElasticTabstops): stretch
        the tabs of the whole text, or back to plain tab stops."""
        on = bool(self._prefs.get("enableElasticTabstops"))
        was = getattr(self, "_elastic_tabstops", False)
        self._elastic_tabstops = on
        if on:
            elastic_tabstops.update_all(self)
        elif was:
            elastic_tabstops.clear(self)

    def _update_elastic_tabstops(self):
        if getattr(self, "_elastic_tabstops", False):
            elastic_tabstops.update_all(self)

    def _on_modified(self, mod_type, position=0, length=0, _lines_added=0, text="", *_rest):
        if self.tabstop_table is not None:
            tabstops.on_modified(self, int(mod_type), position, length, text)
        changed_text = mod_type & (
            Scintilla.ModificationFlags.InsertText
            | Scintilla.ModificationFlags.DeleteText
        )
        if changed_text:
            self.edit_generation += 1
            if self.lineCount() != self._line_count:
                self._update_line_number_margin()
        if changed_text and not self._rehighlighting:
            self._rehighlight()
        if changed_text and getattr(self, "_elastic_tabstops", False):
            # _onModifiedHandler: the lines the change touched (after
            # the styling, which the cells' widths depend on).
            end = position + length if mod_type & Scintilla.ModificationFlags.InsertText else position
            elastic_tabstops.update(self, self.lineFromPosition(position), self.lineFromPosition(end))
        if changed_text and self.lint is not None:
            self.lint.request("text changed")
        if (changed_text and position == self.currentPos()
                and self._prefs.get("codeintel_highlight_variables_auto_keyboard")):
            # _triggerHighlightVariableFromKeyboard: once typing pauses.
            self._variable_timer.start(max(int(self._prefs.get("codeintel_highlight_variables_auto_delay") or 0), 0))

    def set_line_numbers_visible(self, visible):
        """koDocumentSettingsManager._apply_showLineNumbers."""
        self._line_numbers_visible = visible
        if visible:
            self._update_line_number_margin()
        else:
            self.setMarginWidthN(LINE_NUMBER_MARGIN, 0)

    def _update_line_number_margin(self):
        """Port of SciMoz::UpdateMarginWidths: wide enough for the line
        count (at least two digits) plus 4px padding."""
        self._line_count = self.lineCount()
        if not self._line_numbers_visible:
            return
        digits = str(self._line_count) if self._line_count >= 100 else "00"
        width = self.textWidth(Scintilla.StylesCommon.LineNumber, digits) + 4
        self.setMarginWidthN(LINE_NUMBER_MARGIN, width)

    def _rehighlight(self):
        self._apply_word_chars()
        if self._scheme_applied is not None and self._scheme_applied[1] != self.language_name():
            self.apply_scheme()  # LanguageStyles are per language
        self.setMarginWidthN(
            FOLD_MARGIN,
            FOLD_MARGIN_WIDTH if self._has_fold_margin() else 0
        )
        if (self._udl_interpreter is None and self._lexer is None) or not self._prefs.get(
                "colorizing_enabled", True):
            # No lexer for this language (or colouring is off for the
            # file): drop a previous one's colours.
            self.startStyling(0, 0)
            self.setStyling(self.length(), STYLE_DEFAULT)
            return
        self._rehighlighting = True
        try:
            text = self.current_text()
            data_len = len(text.encode("utf-8"))
            self.startStyling(0, 0)
            self.setStyling(data_len, STYLE_DEFAULT)
            tokens = None
            self._udl_runs = ([], [])
            if self._udl_interpreter is not None:
                # Materialized (not left as a generator) since it's also
                # needed below for fold-level computation.
                udl_spans = self._udl_interpreter.colorize(text)
                self._udl_runs = _byte_runs(text, udl_spans)
                # UDLInterpreter.colorize() works in Python string (character)
                # offsets, so slice out each span's text rather than reusing
                # its offsets directly -- like the Pygments branch below, byte
                # length (not char count) is what startStyling/setStyling want.
                pieces = (
                    (text[start:end], udl_styles.scintilla_style_id(style_num))
                    for start, end, style_num in udl_spans
                )
            elif self.language_name() == "Batch":
                udl_spans = None
                pieces = batch_pieces(text)
            elif self.language_name() == "Diff":
                udl_spans = None
                pieces = diff_pieces(text)
            else:
                udl_spans = None
                tokens = list(self._lexer.get_tokens(text))
                pieces = ((value, _style_id_for(token_type)) for token_type, value in tokens)
            pos = 0
            for value, style_id in pieces:
                length = len(value.encode("utf-8"))
                if length:
                    self.startStyling(pos, 0)
                    self.setStyling(length, style_id)
                pos += length

            levels = None
            if udl_spans is not None:
                levels = self._udl_interpreter.compute_fold_levels(text, udl_spans)
            elif tokens is not None:
                levels = folding.fold_levels(self.language_name(), text, tokens,
                                             bool(self._prefs.get("foldSeparateBlockParts")))
            if levels is None:
                # Flat, headerless levels rather than stale fold markers
                # from a previous language.
                levels = [FOLD_LEVEL_BASE] * (text.count("\n") + 1)
            for line, level in enumerate(levels):
                self.setFoldLevel(line, level)
        finally:
            self._rehighlighting = False

    def _on_margin_clicked(self, position, _modifiers, margin):
        if margin != BREAKPOINT_MARGIN:
            return
        self.breakpointClicked.emit(self.lineFromPosition(position))

    def modify(self):
        return self._forced_dirty or super().modify()

    def setSavePoint(self):
        # Scintilla reports the save point reached either way.
        self._forced_dirty = False
        super().setSavePoint()

    def mark_dirty(self):
        """koDoc.isDirty = true, as _view_checkDiskFiles does."""
        if not self.modify():
            self._forced_dirty = True
            self.savePointChanged.emit(True)

    def set_current_line(self, line):
        """The debugger's current statement (0-based line)."""
        self.clear_current_line()
        self.markerAdd(line, MARKER_CURRENT_LINE)
        self.markerAdd(line, MARKER_CURRENT_ARROW)
        self.ensureVisible(line)
        self.gotoLine(line)
        self.scrollCaret()

    def clear_current_line(self):
        self.markerDeleteAll(MARKER_CURRENT_LINE)
        self.markerDeleteAll(MARKER_CURRENT_ARROW)

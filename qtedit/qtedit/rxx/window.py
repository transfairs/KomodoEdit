"""The Rx Toolkit window (rxx.xul, rxx.js, setDelimiters.xul): a regular
expression, its replacement and a search text, matched in one of six
regex languages as you type; the matches, split parts or replacements
below, highlighted in the search and replaced text.

Tools > Rx Toolkit and the Rx button open it (ko.launch.rxToolkit, one
window that comes to the front), the find bar's Open in Rx modally with
its pattern."""

import json

from PySide6.QtCore import QEventLoop, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QGroupBox, QHBoxLayout,
    QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QSplitter, QStackedWidget, QToolButton,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from qtedit import icons, rxx
from qtedit.lexregex import LexRegexError, lexregex, lexreplacement
from qtedit.prefs import get_global_prefs
from qtedit.skin.css import komodo_stylesheet

UPDATE_DELAY_MS = 500  # gOnModifiedHandlerTimer
IN_PROGRESS_DELAY_MS = 300  # gInProgressOnTimerDelayTime
SEARCH_TEXT_LINE_LIMIT = 1000  # find2 open_in_rx LINE_LIMIT

# Deck pages (results-deck).
MESSAGE_PAGE, MATCH_PAGE, SPLIT_PAGE = 0, 1, 2

# lexregex's lexical states -> the common style each is drawn in (no
# scheme has styles of its own for Komodo's "Regex" language).
REGEX_STYLES = {
    "default": 0,
    "comment": 1,  # comments
    "text": 0,
    "special": 4,  # keywords
    "charset_operator": 7,  # operators
    "operator": 7,
    "groupref": 8,  # variables
    "quantifier": 3,  # numbers
    "grouptag": 6,  # classes
    "charclass": 5,  # functions
    "charescape": 2,  # strings
    "eol": 20,  # stringeol
}
MATCH_INDICATOR = 8  # styleMap["match_highlight"], as a box
ERROR_INDICATOR = 9  # indicator 0 of the Rx views, INDIC_SQUIGGLE in 0x0000ff

HELP_LINKS = [
    ("JavaScript Regular Expression Quick Start Guide (web)",
     "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide/Regular_expressions"),
    ("Perl Regular Expression Quick Start Guide (web)", "https://perldoc.perl.org/perlrequick"),
    ("Python Regular Expression Reference (web)", "https://docs.python.org/3/library/re.html"),
    ("PHP Regular Expression Reference (web)", "https://www.php.net/manual/en/reference.pcre.pattern.syntax.php"),
    ("Ruby Regular Expression Help (web)", "https://ruby-doc.org/docs/ruby-doc-bundle/UsersGuide/rg/regexp.html"),
    ("Ruby Regular Expression Reference (web)", "https://docs.ruby-lang.org/en/master/Regexp.html"),
    ("Tcl Regular Expression Help (web)", "https://www.tcl.tk/doc/howto/regexp81.html"),
    ("Tcl Regular Expression Syntax (web)", "https://www.tcl.tk/man/tcl/TclCmd/re_syntax.htm"),
]

OPTION_TOOLTIPS = {
    "i": "Do case-insensitive pattern matching",
    "m": "Treat search text as multiple lines, changes meaning of '^' and '$'",
    "s": "Treat search text as single line, i.e. '.' will match newlines in addition to anything else",
    "x": "Permit whitespace and comments in regular expression",
    "u": "Make \\w, \\W, \\b, and \\B dependent on Unicode character properties (Python only)",
    "l": "Make \\w, \\W, \\b, and \\B dependent on the current locale (Python only)",
}


def _skin(selector, prop, default=None):
    return komodo_stylesheet().value(selector, prop, default)


def _glyph_icon(selector, size=16, color=None):
    content = _skin(selector, "content")
    glyph = icons.css_glyph(content) if content else " "
    return icons.glyph(glyph, size, QColor(color or _skin(selector, "color") or "#ffffff"))


def _byte_offsets(text):
    """Char offset -> UTF-8 byte offset (Scintilla positions)."""
    offsets = [0]
    total = 0
    for ch in text:
        total += 1 if ch < "\x80" else len(ch.encode("utf-8"))
        offsets.append(total)
    return offsets


def _menu_button(selector, tooltip, object_name=None):
    button = QToolButton()
    if object_name:
        button.setObjectName(object_name)
    button.setToolTip(tooltip)
    button.setAutoRaise(True)
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    if selector:
        button.setIcon(_glyph_icon(selector))
    button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    button.setStyleSheet("QToolButton::menu-indicator { image: none; width: 0; }")
    menu = QMenu(button)
    menu.setToolTipsVisible(True)
    button.setMenu(menu)
    return button, menu


def _bold(label):
    font = label.font()
    font.setBold(True)
    label.setFont(font)
    return label


def _rx_view_class():
    from qtedit.editor import CodeEditor

    class RxView(CodeEditor):
        """An editor whose whitespace, line numbers and scroll width are
        the Rx Toolkit's, whatever the editor prefs say."""
        _PREF_APPLIERS = {name: apply for name, apply in CodeEditor._PREF_APPLIERS.items()
                          if name not in ("showWhitespace", "showLineNumbers", "scrollWidth",
                                          "scrollWidthTracking")}

        def set_line_numbers_visible(self, visible):
            super().set_line_numbers_visible(False)

        def apply_scheme(self):
            super().apply_scheme()
            self.setCaretLineVisible(False)  # it gets in the way of the highlights
    return RxView


_RxView = None


def make_view(parent=None, read_only=False):
    """An Rx view (initWithBuffer("", "Regex")): visible whitespace, no
    current line, LF line ends, no margins; styled by the window."""
    global _RxView
    if _RxView is None:
        _RxView = _rx_view_class()
    view = _RxView(parent)
    view.setViewWS(1)
    view.setCaretLineVisible(False)
    view.setEOLMode(2)  # SC_EOL_LF
    view.set_line_numbers_visible(False)
    for margin in range(5):
        view.setMarginWidthN(margin, 0)
    # As wide as the longest line, not Scintilla's 2000px.
    view.setScrollWidth(1)
    view.setScrollWidthTracking(True)
    view.indicSetStyle(ERROR_INDICATOR, 1)  # INDIC_SQUIGGLE
    view.indicSetFore(ERROR_INDICATOR, QColor("#ff0000"))
    scheme = view.scheme()
    found = scheme.indicator("find_highlighting") if scheme is not None else None
    if found is not None:
        style, color, alpha, outline, under = found
        view.indicSetStyle(MATCH_INDICATOR, style)
        from qtedit.schemes import colour_from_scintilla
        view.indicSetFore(MATCH_INDICATOR, colour_from_scintilla(int(color)))
        view.indicSetAlpha(MATCH_INDICATOR, alpha)
        view.indicSetOutlineAlpha(MATCH_INDICATOR, outline)
        view.indicSetUnder(MATCH_INDICATOR, under)
    else:
        view.indicSetStyle(MATCH_INDICATOR, 7)  # INDIC_ROUNDBOX
        view.indicSetFore(MATCH_INDICATOR, QColor("#ffcc00"))
        view.indicSetAlpha(MATCH_INDICATOR, 100)
        view.indicSetUnder(MATCH_INDICATOR, True)
    if read_only:
        view.setReadOnly(True)
    return view


def set_view_text(view, text):
    read_only = view.readOnly()
    view.setReadOnly(False)
    view.setText(text)
    view.setReadOnly(read_only)
    view.emptyUndoBuffer()


def _clear_indicator(view, indicator):
    view.setIndicatorCurrent(indicator)
    view.indicatorClearRange(0, view.length())


def highlight_spans(view, spans, text=None):
    """RxxSearchColorizer: the (start, end) char spans marked."""
    text = view.current_text() if text is None else text
    offsets = _byte_offsets(text)
    _clear_indicator(view, MATCH_INDICATOR)
    view.setIndicatorCurrent(MATCH_INDICATOR)
    for start, end in spans:
        if 0 <= start < end <= len(text):
            view.indicatorFillRange(offsets[start], offsets[end] - offsets[start])


def replaced_spans(matches, substitutions):
    """RxxReplaceColorizer: where each substitution ends up in the
    replaced text."""
    spans = []
    offset = 0
    for groups, substitution in zip(matches, substitutions):
        start, end = groups[0]["span"]
        new_start = start + offset
        offset += len(substitution) - (end - start)
        spans.append((new_start, end + offset))
    return spans


def style_regex(view, language, replacement=False):
    """koRxxResponseHandler._style: the regex (or replacement) styled by
    lexregex, a lex error squiggled. The error message, or None."""
    text = view.current_text()
    offsets = _byte_offsets(text)
    view.startStyling(0, 0)
    view.setStyling(offsets[-1], 0)
    _clear_indicator(view, ERROR_INDICATOR)
    tokens = lexreplacement(text, language=language) if replacement else lexregex(text, language=language)
    styled = 0
    try:
        for state, index in tokens:
            end = min(index + 1, len(text))
            if end <= styled:
                continue
            view.startStyling(offsets[styled], 0)
            view.setStyling(offsets[end] - offsets[styled], REGEX_STYLES.get(state, 0))
            styled = end
    except LexRegexError as ex:
        if ex.startIndex is not None:
            start = min(ex.startIndex, len(text))
            end = ex.endIndex if ex.endIndex is not None else ex.startIndex
            end = min(max(end, start) + 1, len(text))
            if end > start:
                view.setIndicatorCurrent(ERROR_INDICATOR)
                view.indicatorFillRange(offsets[start], offsets[end] - offsets[start])
        return ex.msg
    return None


class DelimitersDialog(QDialog):
    """setDelimiters.xul: one punctuation character each to open and
    close the pattern, with a warning for a doubtful one and Reset."""

    def __init__(self, open_delimiter, close_delimiter, factory, parent=None):
        super().__init__(parent)
        self.setObjectName("dialog-rx-delimiters")
        self.setWindowTitle("Specify Rx Delimiters")
        self.resize(363, 145)
        self._factory = factory
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("Open Delimiter:"))
        self.open_edit = QLineEdit(open_delimiter)
        self.open_edit.setObjectName("open_delimiter")
        self.open_edit.setMaxLength(1)
        self.open_edit.setMaximumWidth(48)
        row.addWidget(self.open_edit)
        row.addWidget(QLabel("Close Delimiter:"))
        self.close_edit = QLineEdit(close_delimiter)
        self.close_edit.setObjectName("close_delimiter")
        self.close_edit.setMaxLength(1)
        self.close_edit.setMaximumWidth(48)
        row.addWidget(self.close_edit)
        row.addStretch(1)
        layout.addLayout(row)
        reset = QPushButton("Reset")
        reset.setObjectName("resetDelimiters")
        reset.clicked.connect(self.reset)
        reset_row = QHBoxLayout()
        reset_row.addWidget(reset)
        reset_row.addStretch(1)
        layout.addLayout(reset_row)
        layout.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.open_edit.textEdited.connect(lambda text: self._changed(text, True))
        self.close_edit.textEdited.connect(lambda text: self._changed(text, False))
        self.open_edit.selectAll()
        self.problems = []  # what the warnings said, for tests

    def _changed(self, text, opening):
        problem, suggestion = rxx.check_delimiter(text, opening)
        if opening and suggestion is not None:
            self.close_edit.setText(suggestion)
        if problem:
            self.problems.append(problem)
            self.report_problem(problem)

    def report_problem(self, problem):
        QMessageBox.warning(self, "Rx Toolkit", f"Pattern match might fail: {problem}")

    def reset(self):
        self.open_edit.setText(self._factory[0])
        self.close_edit.setText(self._factory[1])

    def delimiters(self):
        return self.open_edit.text(), self.close_edit.text()


class RxWindow(QWidget):
    """rxx.xul's window. args (ko.launch.rxToolkit): mode, regex,
    replacement, searchText, matchCase, flagMultiline, language, each
    None for the remembered or default one."""

    closed = Signal(dict)

    def __init__(self, args=None, selection="", prefs=None, parent=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.setObjectName("komodo_rxx")
        self.setWindowTitle("Rx Toolkit")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.prefs = prefs if prefs is not None else get_global_prefs()
        args = dict(args or {})
        self.mode = rxx.DEFAULT_MODE
        self.language = rxx.DEFAULT_LANGUAGE
        self.options = {c: False for c in rxx.OPTION_LETTERS}
        self.delimiters = self._load_delimiters()
        self.evaluation = None
        self.last_response = None
        self.last_num_groups = 0
        self.last_group_names = []
        self.lex_error_text = None
        self._collapsed = set()  # match indices whose twisty is closed (_matchIsOpen)
        self._split_results = []
        self._loading = True
        self._build()
        self._restore_geometry()

        self._update_timer = QTimer(self)
        self._update_timer.setSingleShot(True)
        self._update_timer.setInterval(UPDATE_DELAY_MS)
        self._update_timer.timeout.connect(self.update_results)
        self._progress_timer = QTimer(self)
        self._progress_timer.setSingleShot(True)
        self._progress_timer.setInterval(IN_PROGRESS_DELAY_MS)
        self._progress_timer.timeout.connect(self._show_in_progress)

        # .language, then the options from prefs, then .matchCase and
        # .flagMultiline over them.
        self.change_language(args.get("language") or self.prefs.get(rxx.LANGUAGE_PREF, rxx.DEFAULT_LANGUAGE)
                             or rxx.DEFAULT_LANGUAGE, initializing=True)
        for letter in rxx.OPTION_LETTERS:
            self.options[letter] = bool(self.prefs.get(rxx.modifier_pref(letter), False))
            self.option_boxes[letter].setChecked(self.options[letter])
        if args.get("matchCase") is not None:
            self.set_option("i", not args["matchCase"], update=False)
        if args.get("flagMultiline") is not None:
            self.set_option("m", bool(args["flagMultiline"]), update=False)

        mode = args.get("mode") or self.prefs.get(rxx.MODE_PREF, rxx.DEFAULT_MODE) or rxx.DEFAULT_MODE
        self.set_mode(mode if mode in rxx.MODES else rxx.DEFAULT_MODE, initializing=True)

        multiline_selection = "\n" in (selection or "")
        regex = args.get("regex")
        if regex is None:
            if selection and not multiline_selection:
                regex = selection
            else:
                regex = self.prefs.get(rxx.REGEX_PREF, None)
                if regex is None:
                    regex = rxx.sample(rxx.SAMPLE_REGEX, self.language)
        replacement = args.get("replacement")
        if replacement is None:
            replacement = self.prefs.get(rxx.REPLACEMENT_PREF, None)
            if replacement is None:
                replacement = rxx.sample(rxx.SAMPLE_REPLACEMENT, self.language)
        search_text = args.get("searchText")
        if search_text is None:
            if selection and multiline_selection:
                search_text = selection
            else:
                search_text = self.prefs.get(rxx.SEARCH_TEXT_PREF, None)
                if search_text is None:
                    search_text = rxx.sample(rxx.SAMPLE_SEARCH_TEXT, self.language)
        set_view_text(self.regex_view, _lf(regex))
        # The caret at the end, nothing selected.
        self.regex_view.gotoPos(self.regex_view.length())
        set_view_text(self.replacement_view, _lf(replacement))
        set_view_text(self.search_view, _lf(search_text))
        self._loading = False
        self.regex_view.modified.connect(self._regex_modified)
        self.replacement_view.modified.connect(self._replacement_modified)
        self.search_view.modified.connect(self._search_modified)
        self.restyle_regex()
        self.restyle_replacement()
        self.update_results()
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self.close)
        QTimer.singleShot(0, lambda: QWidget.setFocus(self.regex_view))

    # --- building ---------------------------------------------------------------------

    def _build(self):
        self.resize(768, 600)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)

        button_box = QHBoxLayout()
        button_box.addStretch(1)
        self.mode_group = QButtonGroup(self)
        self.mode_buttons = {}
        for mode, object_name in (("match", "match-mode-button"), ("match-all", "match-all-mode-button"),
                                  ("split", "split-mode-button"), ("replace", "replace-mode-button"),
                                  ("replace-all", "replace-all-mode-button")):
            button = QPushButton(rxx.MODE_NAMES[mode])
            button.setObjectName(object_name)
            button.setCheckable(True)
            button.setAutoDefault(False)
            self.mode_group.addButton(button)
            button.clicked.connect(lambda _c=False, m=mode: self.set_mode(m))
            self.mode_buttons[mode] = button
            button_box.addWidget(button)
        button_box.addStretch(1)
        layout.addLayout(button_box)

        self.row_splitter = QSplitter(Qt.Orientation.Vertical)
        self.row_splitter.setObjectName("input-grid")
        self.row_splitter.setChildrenCollapsible(False)
        layout.addWidget(self.row_splitter, 1)

        # Pattern row: the regex and the replacement.
        self.pattern_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.pattern_splitter.setObjectName("pattern-row")
        self.pattern_splitter.setChildrenCollapsible(False)
        self.pattern_splitter.setMinimumHeight(50)
        regex_box = QGroupBox()
        regex_box.setObjectName("regex-area")
        regex_layout = QVBoxLayout(regex_box)
        regex_layout.setContentsMargins(0, 0, 0, 0)
        header = _bold(QLabel("R&egular Expression"))
        header.setObjectName("regex-header-label")
        regex_layout.addWidget(header)
        regex_row = QHBoxLayout()
        self.regex_view = make_view(regex_box)
        self.regex_view.setObjectName("regex-view")
        header.setBuddy(self.regex_view)
        regex_row.addWidget(self.regex_view, 1)
        side = QVBoxLayout()
        side.addStretch(1)
        modifiers = QHBoxLayout()
        slash = _bold(QLabel("/"))
        modifiers.addWidget(slash)
        self.option_boxes = {}
        for letter in rxx.OPTION_LETTERS:
            box = QCheckBox(f"&{letter}")
            box.setObjectName(f"regex-option-{letter}-checkbox")
            box.setToolTip(OPTION_TOOLTIPS[letter])
            font = box.font()
            font.setBold(True)
            box.setFont(font)
            box.toggled.connect(lambda checked, c=letter: self.set_option(c, checked))
            self.option_boxes[letter] = box
            modifiers.addWidget(box)
        self.help_button, self.help_menu = _menu_button(".help-icon:before", "Regular Expression Help")
        self._fill_help_menu(self.help_menu)
        modifiers.addWidget(self.help_button)
        side.addLayout(modifiers)
        tools = QHBoxLayout()
        tools.addStretch(1)
        self.regex_shortcuts_button, self.regex_shortcuts_menu = _menu_button(
            ".regex-shortcuts-button > .toolbarbutton-text:before",
            "Select a regex shortcut to insert into your regex")
        self.regex_shortcuts_menu.aboutToShow.connect(self._fill_regex_shortcuts)
        tools.addWidget(self.regex_shortcuts_button)
        self.language_button, self.language_menu = _menu_button(
            None, "Regular Expression Language/Syntax", "languages_list_tbbutton")
        self.language_menu.setObjectName("languages_list")
        self.language_menu.aboutToShow.connect(self._fill_language_menu)
        tools.addWidget(self.language_button)
        self.delimiters_button = QToolButton()
        self.delimiters_button.setObjectName("regex_delimiters_launch")
        self.delimiters_button.setText("/../")
        self.delimiters_button.setAutoRaise(True)
        self.delimiters_button.setToolTip("Set pattern delimiters")
        self.delimiters_button.clicked.connect(self.launch_delimiter_picker)
        tools.addWidget(self.delimiters_button)
        tools.addStretch(1)
        side.addLayout(tools)
        side.addStretch(1)
        regex_row.addLayout(side)
        regex_layout.addLayout(regex_row, 1)
        self.pattern_splitter.addWidget(regex_box)

        self.replacement_area = QWidget()
        self.replacement_area.setObjectName("replacement-area")
        replacement_layout = QVBoxLayout(self.replacement_area)
        replacement_layout.setContentsMargins(0, 0, 0, 0)
        replacement_header = QHBoxLayout()
        label = _bold(QLabel("Re&placement"))
        replacement_header.addWidget(label)
        replacement_header.addStretch(1)
        self.replacement_shortcuts_button, self.replacement_shortcuts_menu = _menu_button(
            ".regex-shortcuts-button > .toolbarbutton-text:before",
            "Select a shortcut to insert into your replacement pattern")
        self.replacement_shortcuts_menu.aboutToShow.connect(self._fill_replacement_shortcuts)
        replacement_header.addWidget(self.replacement_shortcuts_button)
        replacement_layout.addLayout(replacement_header)
        self.replacement_view = make_view(self.replacement_area)
        self.replacement_view.setObjectName("replacement-view")
        label.setBuddy(self.replacement_view)
        replacement_layout.addWidget(self.replacement_view, 1)
        self.pattern_splitter.addWidget(self.replacement_area)
        self.pattern_splitter.setStretchFactor(0, 5)
        self.pattern_splitter.setStretchFactor(1, 4)
        self.row_splitter.addWidget(self.pattern_splitter)

        # Text row: the search text and the replaced text.
        self.text_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.text_splitter.setObjectName("text-row")
        self.text_splitter.setChildrenCollapsible(False)
        self.text_splitter.setMinimumHeight(150)
        search_area = QWidget()
        search_area.setObjectName("search-text-area")
        search_layout = QVBoxLayout(search_area)
        search_layout.setContentsMargins(0, 0, 0, 0)
        search_header = QHBoxLayout()
        label = QLabel("Search &Text")
        search_header.addWidget(label)
        search_header.addStretch(1)
        self.open_button = QToolButton()
        self.open_button.setObjectName("search-text-open")
        self.open_button.setText(" Open")
        self.open_button.setIcon(_glyph_icon(".native_open_icon:before"))
        self.open_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.open_button.setAutoRaise(True)
        self.open_button.setToolTip("Open a file to use as search text")
        self.open_button.clicked.connect(self.open_search_text)
        search_header.addWidget(self.open_button)
        search_layout.addLayout(search_header)
        self.search_view = make_view(search_area)
        self.search_view.setObjectName("search-text-view")
        label.setBuddy(self.search_view)
        search_layout.addWidget(self.search_view, 1)
        self.text_splitter.addWidget(search_area)

        self.replaced_area = QWidget()
        self.replaced_area.setObjectName("replaced-text-area")
        replaced_layout = QVBoxLayout(self.replaced_area)
        replaced_layout.setContentsMargins(0, 0, 0, 0)
        label = _bold(QLabel("Repla&ced Text"))
        replaced_layout.addWidget(label)
        self.replaced_view = make_view(self.replaced_area, read_only=True)
        self.replaced_view.setObjectName("replaced-text-view")
        label.setBuddy(self.replaced_view)
        replaced_layout.addWidget(self.replaced_view, 1)
        self.text_splitter.addWidget(self.replaced_area)
        self.row_splitter.addWidget(self.text_splitter)

        # The results area.
        self.results_area = QWidget()
        self.results_area.setObjectName("results-area")
        self.results_area.setMinimumHeight(50)
        results_layout = QVBoxLayout(self.results_area)
        results_layout.setContentsMargins(0, 0, 0, 0)
        titlebar = QHBoxLayout()
        self.results_label = _bold(QLabel("Match Results"))
        self.results_label.setObjectName("results-label")
        titlebar.addWidget(self.results_label)
        titlebar.addStretch(1)
        self.throbber = QLabel("\u231b")
        self.throbber.setObjectName("rxx-eval-in-progress-image")
        self.throbber.hide()
        titlebar.addWidget(self.throbber)
        self.stop_button = QToolButton()
        self.stop_button.setObjectName("rxx-stop-button")
        self.stop_button.setIcon(_glyph_icon(".debug-stop-icon:before"))
        self.stop_button.setAutoRaise(True)
        self.stop_button.setToolTip("Stop")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop)
        titlebar.addWidget(self.stop_button)
        results_layout.addLayout(titlebar)
        self.results_deck = QStackedWidget()
        self.results_deck.setObjectName("results-deck")
        message_page = QWidget()
        message_layout = QVBoxLayout(message_page)
        self.results_message = QLabel("No current data.")
        self.results_message.setObjectName("results-message")
        self.results_message.setWordWrap(True)
        self.results_message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        message_layout.addWidget(self.results_message)
        self.lex_error_message = QLabel("")
        self.lex_error_message.setObjectName("results-lex-error-message")
        self.lex_error_message.setWordWrap(True)
        self.lex_error_message.hide()
        message_layout.addWidget(self.lex_error_message)
        message_layout.addStretch(1)
        self.results_deck.addWidget(message_page)
        self.match_tree = QTreeWidget()
        self.match_tree.setObjectName("match-results-tree")
        self.match_tree.setHeaderLabels(["Group", "Span", "Value", "Replacement"])
        self.match_tree.setColumnWidth(0, 150)
        self.match_tree.setColumnWidth(1, 70)
        self.match_tree.setColumnWidth(2, 220)
        self.match_tree.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.match_tree.itemActivated.connect(self._jump_to_match)
        self.match_tree.itemCollapsed.connect(lambda item: self._collapsed.add(_match_index(item)))
        self.match_tree.itemExpanded.connect(lambda item: self._collapsed.discard(_match_index(item)))
        self.results_deck.addWidget(self.match_tree)
        self.split_tree = QTreeWidget()
        self.split_tree.setObjectName("split-results-tree")
        self.split_tree.setHeaderHidden(True)
        self.split_tree.setRootIsDecorated(False)
        self.split_tree.itemActivated.connect(self._jump_to_split)
        self.results_deck.addWidget(self.split_tree)
        frame = QFrame()
        frame.setFrameShape(QFrame.Shape.StyledPanel)
        frame_layout = QVBoxLayout(frame)
        frame_layout.setContentsMargins(0, 0, 0, 0)
        frame_layout.addWidget(self.results_deck)
        results_layout.addWidget(frame, 1)
        label_shortcut = QShortcut(QKeySequence("Alt+R"), self)
        label_shortcut.activated.connect(self._focus_results)
        self.row_splitter.addWidget(self.results_area)
        self.row_splitter.setStretchFactor(0, 1)
        self.row_splitter.setStretchFactor(1, 2)
        self.row_splitter.setStretchFactor(2, 1)
        self.row_splitter.setSizes([140, 250, 170])
        self._failure_color = (_skin('#results-area[rxx_status="failure"] #results-message', "color")
                               or "#ff4744")
        self._status = ""

    def _fill_help_menu(self, menu):
        menu.addAction("Rx Toolkit Help", lambda: self._open_help("regular_expressions"))
        menu.addSeparator()
        for label, url in HELP_LINKS:
            menu.addAction(label, lambda u=url: self._open_url(u))
        menu.addSeparator()
        menu.addAction("Load Sample Regex and Search Text", self.load_sample)

    def _open_help(self, page):
        from qtedit import help_menu
        help_menu.open_help(page, prefs=self.prefs)

    def _open_url(self, url):
        from qtedit import help_menu
        help_menu.open_url(url, prefs=self.prefs)

    # --- prefs ------------------------------------------------------------------------

    def _load_delimiters(self):
        delimiters = {k: list(v) for k, v in rxx.FACTORY_DELIMITERS.items()}
        stored = self.prefs.get(rxx.DELIMITERS_PREF, None)
        if stored:
            try:
                loaded = json.loads(stored) if isinstance(stored, str) else stored
                for key, value in loaded.items():
                    if key in delimiters and isinstance(value, list) and len(value) == 2:
                        delimiters[key] = [str(value[0]), str(value[1])]
            except (ValueError, AttributeError):
                pass
        return delimiters

    def _restore_geometry(self):
        geometry = self.prefs.get(rxx.GEOMETRY_PREF, None)
        if isinstance(geometry, list) and len(geometry) == 2:
            self.resize(int(geometry[0]), int(geometry[1]))
        for key, splitter in (("rows", self.row_splitter), ("pattern", self.pattern_splitter),
                              ("text", self.text_splitter)):
            sizes = self.prefs.get(rxx.SPLITTER_PREFS[key], None)
            if isinstance(sizes, list) and len(sizes) == splitter.count():
                splitter.setSizes([int(s) for s in sizes])

    def save_state(self):
        """OnUnload: the mode, language, texts, delimiters, options and
        dimensions into prefs."""
        prefs = self.prefs
        prefs.set(rxx.MODE_PREF, self.mode)
        prefs.set(rxx.LANGUAGE_PREF, self.language)
        prefs.set(rxx.REGEX_PREF, self.regex_view.current_text())
        prefs.set(rxx.REPLACEMENT_PREF, self.replacement_view.current_text())
        prefs.set(rxx.SEARCH_TEXT_PREF, self.search_view.current_text())
        prefs.set(rxx.DELIMITERS_PREF, json.dumps(self.delimiters))
        for letter in rxx.OPTION_LETTERS:
            prefs.set(rxx.modifier_pref(letter), bool(self.options[letter]))
        prefs.set(rxx.GEOMETRY_PREF, [self.width(), self.height()])
        for key, splitter in (("rows", self.row_splitter), ("pattern", self.pattern_splitter),
                              ("text", self.text_splitter)):
            prefs.set(rxx.SPLITTER_PREFS[key], list(splitter.sizes()))

    def result(self):
        """The window's state for ko.launch.rxToolkit's caller."""
        return {
            "language": self.language,
            "mode": self.mode,
            "regex": self.regex_view.current_text(),
            "replacement": self.replacement_view.current_text(),
            "searchText": self.search_view.current_text(),
            "matchCase": not self.option_boxes["i"].isChecked(),
        }

    def closeEvent(self, event):
        self.stop(quiet=True)
        self._update_timer.stop()
        self.save_state()
        self.closed.emit(self.result())
        super().closeEvent(event)

    # --- mode, language and options ---------------------------------------------------

    def set_mode(self, mode, initializing=False):
        """Rxx_SetMode: the replace column shows for the replace modes."""
        self.mode = mode
        button = self.mode_buttons[mode]
        if not button.isChecked():
            button.setChecked(True)
        replacing = mode.startswith("replace")
        self.replacement_area.setVisible(replacing)
        self.replaced_area.setVisible(replacing)
        self.match_tree.setColumnHidden(3, not replacing)
        self._update_mode_tooltips()
        if not initializing:
            self.update_results()

    def _update_mode_tooltips(self):
        # _Rxx_UpdateModeExplanation's text (Komodo left it unshown).
        explanations = rxx.LANGUAGES[self.language].explanations
        for i, mode in enumerate(rxx.MODES):
            self.mode_buttons[mode].setToolTip(explanations[i] if i < len(explanations) else "")

    def change_language(self, language, initializing=False):
        """Rxx_ChangeLanguage: Python for an unknown one; delimiters for
        Perl and PHP; the options the language has."""
        if language not in rxx.LANGUAGES:
            language = rxx.DEFAULT_LANGUAGE
        self.language = language
        from qtedit.statusbar import file_icon
        self.language_button.setIcon(file_icon(rxx.LANGUAGES[language].name))
        self.delimiters_button.setEnabled(language in self.delimiters)
        self.update_widgets_status()
        self._update_mode_tooltips()
        if not self._loading:
            self.restyle_regex()
            self.restyle_replacement()
        if not initializing:
            self.update_results()

    def update_widgets_status(self):
        """RxxRegex_UpdateWidgetsStatus: only the language's options show
        (rxx.css: a disabled modifier checkbox collapses)."""
        shown = rxx.LANGUAGES[self.language].shown_options
        for letter, box in self.option_boxes.items():
            box.setEnabled(letter in shown)
            box.setVisible(letter in shown)

    def set_option(self, letter, checked, update=True):
        """RxxRegex_UpdateOption."""
        self.options[letter] = bool(checked)
        box = self.option_boxes[letter]
        if box.isChecked() != bool(checked):
            box.blockSignals(True)
            box.setChecked(bool(checked))
            box.blockSignals(False)
        if update and not self._loading:
            self.update_results()

    def current_delimiters(self):
        if self.language in self.delimiters:
            return tuple(self.delimiters[self.language])
        return None

    def launch_delimiter_picker(self):
        """RxxRegex_launchDelimiterPicker."""
        if self.language not in rxx.FACTORY_DELIMITERS:
            return
        current = self.delimiters[self.language]
        dialog = self.make_delimiters_dialog(current)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        opening, closing = dialog.delimiters()
        if opening and closing and (opening, closing) != tuple(current):
            self.delimiters[self.language] = [opening, closing]
            self.schedule_update()

    def make_delimiters_dialog(self, current):
        return DelimitersDialog(current[0], current[1], rxx.FACTORY_DELIMITERS[self.language], self)

    def _fill_language_menu(self):
        """setupSupportedLanguagesMenu: a language that can't run is red
        and says why."""
        from qtedit.statusbar import file_icon
        menu = self.language_menu
        menu.clear()
        for key, lang in rxx.LANGUAGES.items():
            action = menu.addAction(file_icon(lang.name), lang.name)
            action.setObjectName(f"Rxx_ChangeLanguage_{key}")
            action.setCheckable(True)
            action.setChecked(key == self.language)
            if key == self.language:
                font = action.font()
                font.setBold(True)
                action.setFont(font)
            if rxx.available(key, self.prefs):
                action.triggered.connect(lambda _c=False, k=key: self.change_language(k))
            else:
                action.setText(lang.name + " (not installed)")
                action.triggered.connect(lambda _c=False, k=key: self.language_not_installed(k))

    def language_not_installed(self, language):
        """_Rxx_languageIsntInstalled."""
        QMessageBox.information(
            self, "Rx Toolkit",
            f"The Rx Toolkit will support the language '{rxx.LANGUAGES[language].name}' once it's "
            "installed, or Komodo is told where to find it")

    # --- shortcuts --------------------------------------------------------------------

    def _fill_regex_shortcuts(self):
        menu = self.regex_shortcuts_menu
        menu.clear()
        for entry in rxx.regex_shortcuts(self.language):
            if entry is None:
                menu.addSeparator()
                continue
            shortcut, desc, tooltip, _include, _exclude = entry
            action = menu.addAction(f"{shortcut} : {desc}")
            if tooltip:
                action.setToolTip(tooltip)
            action.triggered.connect(lambda _c=False, s=shortcut: self.insert_shortcut(self.regex_view, s))

    def _fill_replacement_shortcuts(self):
        menu = self.replacement_shortcuts_menu
        menu.clear()
        for entry in rxx.replacement_shortcuts(self.language, self.last_num_groups, self.last_group_names):
            if entry is None:
                menu.addSeparator()
                continue
            label, shortcut = entry
            action = menu.addAction(label)
            if shortcut is None:
                action.setEnabled(False)
            else:
                action.triggered.connect(
                    lambda _c=False, s=shortcut: self.insert_shortcut(self.replacement_view, s))

    def insert_shortcut(self, view, shortcut):
        """_Rxx_InsertShortcut, then the view has the focus."""
        text = view.current_text()
        offsets = _byte_offsets(text)
        chars = {b: i for i, b in enumerate(offsets)}
        anchor = chars.get(view.anchor(), len(text))
        caret = chars.get(view.currentPos(), len(text))
        new_text, new_anchor, new_caret = rxx.insert_shortcut(anchor, caret, text, shortcut)
        view.beginUndoAction()
        view.setText(new_text)
        view.endUndoAction()
        offsets = _byte_offsets(new_text)
        view.setSel(offsets[new_anchor], offsets[new_caret])
        QWidget.setFocus(view)

    # --- texts ------------------------------------------------------------------------

    def _regex_modified(self, mod_type, *_args):
        if mod_type & 0x3:  # SC_MOD_INSERTTEXT | SC_MOD_DELETETEXT
            QTimer.singleShot(0, self.restyle_regex)
            self.schedule_update()

    def _replacement_modified(self, mod_type, *_args):
        if mod_type & 0x3:
            QTimer.singleShot(0, self.restyle_replacement)
            self.schedule_update()

    def _search_modified(self, mod_type, *_args):
        if mod_type & 0x3:
            self.schedule_update()

    def restyle_regex(self):
        """RxxRegex_Restyle: lexregex's styles, a lex error noted."""
        if self.regex_view is None:
            return
        if not self.regex_view.current_text():
            self.lex_success()
            return
        error = style_regex(self.regex_view, self.language)
        if error is None:
            self.lex_success()
        else:
            self.lex_error(error)

    def restyle_replacement(self):
        error = style_regex(self.replacement_view, self.language, replacement=True)
        if error is not None:
            self.lex_error(error)

    def lex_error(self, message):
        self.lex_error_text = message
        self.lex_error_message.setText(f"({message})")
        self.lex_error_message.setStyleSheet(f"color: {self._failure_color};")
        self.lex_error_message.show()

    def lex_success(self):
        self.lex_error_text = None
        self.lex_error_message.setText("")
        self.lex_error_message.hide()

    def load_sample(self):
        """Rxx_LoadSample."""
        set_view_text(self.regex_view, rxx.sample(rxx.SAMPLE_REGEX, self.language))
        set_view_text(self.search_view, rxx.sample(rxx.SAMPLE_SEARCH_TEXT, self.language))
        set_view_text(self.replacement_view, rxx.sample(rxx.SAMPLE_REPLACEMENT, self.language))

    def open_search_text(self):
        """RxxSearchText_Open."""
        path = self.browse_for_file()
        if not path:
            return
        from qtedit import eol
        try:
            text = eol.read_text(path)
        except OSError as ex:
            QMessageBox.warning(self, "Rx Toolkit", str(ex))
            return
        set_view_text(self.search_view, _lf(text))
        self.update_results()

    def browse_for_file(self):
        path, _filter = QFileDialog.getOpenFileName(self, "Open File")
        return path

    # --- matching ---------------------------------------------------------------------

    def schedule_update(self):
        """scheduleDelayedUpdate."""
        if not self._loading:
            self._update_timer.start()

    def stop(self, quiet=False):
        """Rxx_Stop."""
        self._progress_timer.stop()
        if self.evaluation is not None:
            self.evaluation.stop()
            self.evaluation.deleteLater()
            self.evaluation = None
        self._hide_in_progress()
        if not quiet:
            self.set_results_message("Pattern-match halted.")

    def update_results(self):
        """RxxResults_Update: the pattern evaluated in the current mode."""
        self._update_timer.stop()
        self._progress_timer.stop()
        self._hide_in_progress()
        pattern = self.regex_view.current_text()
        if not pattern:
            self._stop_evaluation()
            self.results_label.setText("Match Results")
            self._set_status("")
            self.results_deck.setCurrentIndex(MESSAGE_PAGE)
            self.results_message.setText("The regular expression is empty.")
            return
        try:
            argv = rxx.command(self.language, self.prefs)
        except rxx.NotInstalled as ex:
            self._stop_evaluation()
            self.match_error(str(ex))
            return
        text = self.search_view.current_text()
        payload = rxx.request(self.language, self.mode, pattern, self.options, text,
                              self.replacement_view.current_text(), self.current_delimiters())
        self._stop_evaluation()
        self.evaluation = rxx.Evaluation(self.language, argv, payload, text, self)
        self.evaluation.finished.connect(lambda response, ev=self.evaluation: self._on_response(ev, response))
        self._progress_timer.start()
        self.evaluation.start()

    def _stop_evaluation(self):
        if self.evaluation is not None:
            self.evaluation.stop()
            self.evaluation.deleteLater()
            self.evaluation = None

    def busy(self):
        return self.evaluation is not None and self.evaluation.running()

    def _show_in_progress(self):
        """updateInProgressUI(MATCHING_IN_PATTERN_MATCH) after its delay:
        the old highlights go, the throbber and Stop come."""
        _clear_indicator(self.search_view, MATCH_INDICATOR)
        if self.mode.startswith("replace"):
            set_view_text(self.replaced_view, "")
        self.throbber.show()
        self.stop_button.setEnabled(True)
        self.set_results_message("Pattern-match in progress....", "running")

    def _hide_in_progress(self):
        self.throbber.hide()
        self.stop_button.setEnabled(False)

    def _on_response(self, evaluation, response):
        if evaluation is not self.evaluation:
            return
        self._progress_timer.stop()
        self._hide_in_progress()
        self.evaluation = None
        evaluation.deleteLater()
        self.handle_response(response)

    def handle_response(self, response):
        """koRxxResponseHandler.observe and its _do_<operation>."""
        self.last_response = response
        status = response.get("status")
        if status == "matchError":
            self._clear_highlights()
            self.match_error(response.get("exception"))
            return
        if status == "error":
            self._clear_highlights()
            if response.get("exception"):
                self.match_error(response["exception"])
            return
        if status == "matchFailure":
            self._clear_highlights()
            self.match_failure()
            return
        if status not in ("ok", "hybrid"):
            self._clear_highlights()
            self.match_error(f"Internal error: unexpected status {status!r}")
            return
        self.last_num_groups = int(response.get("lastNumGroups") or 0)
        self.last_group_names = list(response.get("lastGroupNames") or [])
        operation = response.get("operation")
        text = self.search_view.current_text()
        if operation in ("match", "matchAll"):
            matches = response.get("result") or []
            if matches:
                self.match_success(len(matches))
                self.set_matches(matches)
                highlight_spans(self.search_view, [tuple(g[0]["span"]) for g in matches], text)
            else:
                self._clear_highlights()
                self.match_failure()
        elif operation == "split":
            results = response.get("result") or []
            self.match_success(len(results))
            self.set_split_results(results, text)
            _clear_indicator(self.search_view, MATCH_INDICATOR)
        elif operation in ("replace", "replaceAll"):
            substitutions = response.get("substitutions") or []
            matches = []
            if status == "hybrid":
                if response.get("subStatus") == "replaceError":
                    self.replace_error(response.get("exception"))
                elif response.get("subStatus") == "matchFailure":
                    self.match_failure()
            else:
                matches = response.get("result") or []
                self.match_success(len(matches))
                self.set_matches(matches)
            replaced = response.get("replacedText")
            set_view_text(self.replaced_view, replaced if replaced is not None else "")
            if matches:
                highlight_spans(self.search_view, [tuple(g[0]["span"]) for g in matches], text)
                if len(substitutions) == len(matches):
                    highlight_spans(self.replaced_view, replaced_spans(matches, substitutions),
                                    replaced or "")
            else:
                _clear_indicator(self.search_view, MATCH_INDICATOR)
        else:
            self.match_error(f"Internal error: unexpected operation {operation!r}")

    def _clear_highlights(self):
        _clear_indicator(self.search_view, MATCH_INDICATOR)
        if self.mode.startswith("replace"):
            set_view_text(self.replaced_view, "")

    # --- the results manager ----------------------------------------------------------

    def _set_status(self, status):
        """#results-area[rxx_status]: failure is red."""
        self._status = status
        color = f"color: {self._failure_color};" if status == "failure" else ""
        self.results_label.setStyleSheet(color)
        self.results_message.setStyleSheet(color)

    def set_results_message(self, message, status=""):
        self.results_label.setText(f"{rxx.MODE_NAMES[self.mode]} Results")
        self._set_status(status)
        self.results_deck.setCurrentIndex(MESSAGE_PAGE)
        self.results_message.setText(message)

    def match_success(self, count):
        self._set_status("successful")
        self.results_label.setText(rxx.results_label(self.mode, count))
        if self.mode == "split":
            self.results_deck.setCurrentIndex(SPLIT_PAGE)
        else:
            self.results_deck.setCurrentIndex(MATCH_PAGE)
            self.match_tree.setColumnHidden(3, self.mode.startswith("match"))

    def match_failure(self, message=None):
        self.set_results_message(rxx.failure_message(message))

    def match_error(self, message=None):
        self.set_results_message(rxx.error_message(message), "failure")
        self.restyle_regex()

    def replace_error(self, message=None):
        self.set_results_message(rxx.replace_error_message(message), "failure")

    def set_matches(self, matches):
        """KoRxxMatchResultsTreeView.setMatches: a match per row, its
        groups below; a closed match stays closed."""
        self.match_tree.clear()
        for top, children in rxx.match_rows(matches):
            item = self._tree_item(top)
            self.match_tree.addTopLevelItem(item)
            for child in children:
                item.addChild(self._tree_item(child))
            item.setExpanded(top.match_index not in self._collapsed)

    @staticmethod
    def _tree_item(row):
        item = QTreeWidgetItem([row.group, "%s-%s" % row.span, row.value, row.replacement])
        item.setData(0, Qt.ItemDataRole.UserRole, row.span)
        item.setData(0, Qt.ItemDataRole.UserRole + 1, row.match_index)
        return item

    def set_split_results(self, results, text):
        self.split_tree.clear()
        self._split_results = results
        self._split_spans = rxx.split_spans(results, text)
        for part, span in zip(results, self._split_spans):
            item = QTreeWidgetItem([part])
            item.setData(0, Qt.ItemDataRole.UserRole, span)
            self.split_tree.addTopLevelItem(item)

    def _select_in_search_text(self, span):
        """RxxSearchText_JumpTo...Result: the span selected and shown."""
        if not span:
            return
        start, end = span
        if start < 0:
            return
        offsets = _byte_offsets(self.search_view.current_text())
        if end > len(offsets) - 1:
            return
        self.search_view.setSel(offsets[start], offsets[end])
        self.search_view.chooseCaretX()
        QWidget.setFocus(self.search_view)

    def _jump_to_match(self, item, _column=0):
        self._select_in_search_text(item.data(0, Qt.ItemDataRole.UserRole))

    def _jump_to_split(self, item, _column=0):
        self._select_in_search_text(item.data(0, Qt.ItemDataRole.UserRole))

    def _focus_results(self):
        tree = self.results_deck.currentWidget()
        if isinstance(tree, QTreeWidget):
            if tree.currentItem() is None and tree.topLevelItemCount():
                tree.setCurrentItem(tree.topLevelItem(0))
            tree.setFocus()


def _match_index(item):
    return item.data(0, Qt.ItemDataRole.UserRole + 1)


def _lf(text):
    """convertEOLs(SC_EOL_LF)."""
    return (text or "").replace("\r\n", "\n").replace("\r", "\n")


_window = None  # the one Rx Toolkit window (openOrFocusDialog "komodo_rxx")


def current_window():
    return _window


def selection_of(main_window):
    """_Rx_GetEditorSelection: the current editor's selection."""
    editor = main_window._editor() if main_window is not None else None
    if editor is None:
        return ""
    try:
        return editor.getSelText().rstrip("\0") if not editor.selectionEmpty() else ""
    except AttributeError:
        return ""


def open_rx_toolkit(main_window=None, mode=None, regex=None, replacement=None, search_text=None,
                    match_case=None, modal=False, flag_multiline=None, language=None, prefs=None):
    """ko.launch.rxToolkit: the Rx Toolkit window, brought to the front
    if it's open. modal: wait until it closes and return its state
    (language, mode, regex, replacement, searchText, matchCase)."""
    global _window
    args = {"mode": mode, "regex": regex, "replacement": replacement, "searchText": search_text,
            "matchCase": match_case, "flagMultiline": flag_multiline, "language": language}
    if _window is not None and not modal:
        _window.show()
        _window.raise_()
        _window.activateWindow()
        return None
    if _window is not None:
        _window.close()
    window = RxWindow(args, selection=selection_of(main_window), prefs=prefs)
    _window = window

    def forget(*_args):
        global _window
        if _window is window:
            _window = None
    window.destroyed.connect(forget)
    window.closed.connect(forget)
    if not modal:
        window.show()
        return window
    result = {}
    loop = QEventLoop()
    window.closed.connect(lambda state: (result.update(state), loop.quit()))
    window.setWindowModality(Qt.WindowModality.ApplicationModal)
    window.show()
    loop.exec()
    return result


def search_text_for(editor, line_limit=SEARCH_TEXT_LINE_LIMIT):
    """find2 open_in_rx's search text: the selection, else the whole
    file, else line_limit lines around the caret with notes of the lines
    skipped."""
    if editor is None:
        return None
    if not editor.selectionEmpty():
        return editor.getSelText().rstrip("\0")
    line_count = editor.lineCount()
    if line_count < line_limit:
        return editor.current_text()
    current = editor.lineFromPosition(editor.currentPos())
    start_line = max(0, current - line_limit // 2)
    end_line = min(line_count, current + line_limit // 2)
    text = f"({start_line} lines skipped)\n" if start_line else ""
    text += editor.textRange(editor.positionFromLine(start_line), editor.positionFromLine(end_line))
    if end_line < line_count:
        if not text.endswith("\n"):
            text += "\n"
        text += f"({line_count - end_line} lines skipped)\n"
    return text


__all__ = ["RxWindow", "DelimitersDialog", "open_rx_toolkit", "current_window", "search_text_for"]

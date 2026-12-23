"""Tools > Color Scheme Editor: dialogs/colorscheme.xul / .js.

The scheme list at the top (New..., Delete for the user's schemes), the
language list and the properties at the left, the selected property's
fields in the middle and a sample buffer at the right, drawn with the
scheme being edited. "Editor" lists Komodo's common styles, colors and
indicators; a language lists the styles of that language qtedit draws
(StateMap's names that qtedit's lexing produces), changed for that
language only. Clicking in the sample selects the property of the style
(or indicator) under the caret.

Komodo's own schemes aren't writeable: the first change asks for a new
scheme based on the shown one. Save writes the user's scheme (open
editors showing it take it at once); Apply saves it and makes it the
editor scheme. Close drops what wasn't saved, as Komodo does.
(Interface styles aren't supported, so "Interface" is disabled, and
Apply has no Editor/Interface/Widgets choice.)
"""
import json

from PySide6.QtCore import QEvent, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIntValidator
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from qtedit import dialogs, icons, schemes
from qtedit.editor import CodeEditor, effective_font
from qtedit.indentation import LANGUAGES_PATH
from qtedit.language_menu import LanguageList
from qtedit.prefs import get_global_prefs
from qtedit.skin.css import load_colors
from qtedit.skin.menulist import FontMenulist, Menulist

LANGUAGE_PREF = "prefs.fontsColorsLanguages.langSpecific.lang"
EDITOR, INTERFACE = "-1", "-2"
DEFAULT_SAMPLE_LANGUAGE = "Python"

# colorscheme.js styleProperties (InterfaceStyles left out).
STYLE_FIELDS = ["reset", "fore", "back", "bold", "italic"]
STYLE_PROPERTIES = [
    ("CommonStyles", STYLE_FIELDS, [
        ("default_fixed", ["back", "fore", "face", "size", "bold", "italic", "lineSpacing",
                           "useSelFore", "caretLineVisible"]),
        "classes", "comments", "functions", "identifiers", "keywords", "keywords2", "numbers",
        "operators", "strings", "tags", "variables", "preprocessor", "regex",
        "attribute name", "attribute value", "bracebad", "bracehighlight",
        "match_highlight", "stderr", "stdin", "stdout", "control characters",
        "stringeol", "indent guides",
        ("linenumbers", ["back", "fore", "size", "useFixed", "bold", "italic"]),
        "fold markers",
    ]),
    ("Colors", ["color"], [
        "foldMarginColor", "bookmarkColor", "callingLineColor", "caretFore",
        "caretLineBack", "currentLineColor", "edgeColor", "selBack", "selFore",
        "whitespaceColor",
    ]),
    ("Indicators", ["indicator-alpha", "indicator-color", "indicator-draw_underneath", "indicator-style"], [
        "find_highlighting", "linter_error", "linter_warning", "soft_characters",
        "tabstop_current", "tabstop_pending", "tag_matching",
    ]),
]
INDICATOR_NAMES = sorted(schemes.INDICATOR_NUMBERS)

# dialogs/colorscheme.properties
LABELS = {
    "default_fixed": "Font", "linenumbers": "Line Number Margin", "stringeol": "EOL Marker",
    "attribute name": "Attribute Name", "attribute value": "Attribute Value",
    "bracebad": "Brace: No Match", "bracehighlight": "Brace: Highlight", "classes": "Class",
    "comments": "Comment", "control characters": "Control Characters", "fold markers": "Fold Icon",
    "functions": "Function", "identifiers": "Identifier", "indent guides": "Indentation Guide",
    "keywords": "Keyword", "keywords2": "Secondary Keyword", "numbers": "Number",
    "operators": "Operator", "preprocessor": "Preprocessor", "regex": "Regex",
    "match_highlight": "Match", "stderr": "stderr", "stdin": "stdin", "stdout": "stdout",
    "strings": "String", "tags": "Tag", "variables": "Variable",
    "foldMarginColor": "Fold Margin", "bookmarkColor": "Bookmark",
    "callingLineColor": "Executed Line (Debugger)", "currentLineColor": "Current Executed Line",
    "caretFore": "Caret", "caretLineBack": "Current Line", "edgeColor": "Edge Line Column",
    "selBack": "Selection Background", "selFore": "Selection Foreground",
    "whitespaceColor": "Whitespace",
    "find_highlighting": "Find Highlight", "linter_error": "Linter Error",
    "linter_warning": "Linter Warning", "soft_characters": "Soft Character",
    "tabstop_current": "Active Tabstop", "tabstop_pending": "Pending Tabstop",
    "tag_matching": "Matching Tag",
    "cdata": "CDATA", "instance properties": "Instance Properties",
    "entity references": "Entity References", "pi content": "Processing Instruction",
    "spellcheckable_text": "Spellcheckable Text", "UUIDs": "UUIDs",
    "commentdockeyword": "Docblock Keyword", "commentdockeyworderror": "Docblock Keyword Error",
    "globalclass": "Global Class", "verbatim": "Verbatim", "Values": "Value", "ids": "ID",
    "directives": "Directive", "important": "Important", "mixins": "Mixin", "values": "Value",
    "macros": "Macro", "arrays": "Array", "data sections": "Data Section", "errors": "Error",
    "hashes": "Hash", "here documents": "Here Document", "symbol tables": "Symbol Table",
    "text": "Text", "decorators": "Decorator", "class variables": "Class Variable",
    "global variables": "Global Variable", "instance variables": "Instance Variable",
    "modules": "Module", "symbols": "Symbol",
}
# pref/pref-alllangfonts.properties: the indicator sample's lines.
INDICATOR_SAMPLE_LABELS = {
    "linter_error": "Linter error", "linter_warning": "Linter warning",
    "soft_characters": "Soft characters", "tabstop_current": "Tabstop - current",
    "tabstop_pending": "Tabstop - pending", "find_highlighting": "Find highlighting",
    "tag_matching": "Tag matching",
}
FONT_SIZES = [4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 18, 20, 24, 26, 28, 32, 36, 40, 48, 56, 64, 72]
INDICATOR_STYLES = [(0, "Underline"), (1, "Squiggle"), (13, "Squiggle (Pixel Map)"), (2, "TT shapes"),
                    (3, "Diagonal hatch"), (4, "Strike"), (5, "Hidden"), (6, "Box outline"),
                    (7, "Rounded box"), (8, "Square box")]

_samples = None


def language_sample(language):
    """koLanguage.sample (the language classes' snapshot)."""
    global _samples
    if _samples is None:
        try:
            with open(LANGUAGES_PATH, encoding="utf-8") as f:
                _samples = json.load(f).get("samples", {})
        except (OSError, ValueError):
            _samples = {}
    return _samples.get(language) or f"No sampleText for {language} available."


def drawn_names():
    """The style names qtedit's lexing draws."""
    return {"default", *schemes.STYLE_COMMON_NAMES.values()}


def language_style_names(language):
    """getLanguageStyles: the language's StateMap names, sorted, those
    qtedit draws."""
    from qtedit.styles import StateMap
    drawn = drawn_names()
    names = [n for n in StateMap.get(language, {}) if n in drawn] or sorted(drawn)
    return sorted(names)


def to_bgr(color):
    return color.red() | (color.green() << 8) | (color.blue() << 16)


def from_bgr(bgr):
    return QColor(schemes.to_css(bgr or 0))


class ColorButton(QToolButton):
    """button.colorpicker: a 20px swatch; a click picks a color."""

    def __init__(self, on_pick, parent=None):
        super().__init__(parent)
        self.setProperty("koColorpicker", True)
        self.setFixedSize(20, 20)
        self._bgr = None
        self._on_pick = on_pick
        self.clicked.connect(self._pick)

    def bgr(self):
        return self._bgr

    def set_bgr(self, bgr):
        self._bgr = bgr
        css = schemes.to_css(bgr) if bgr is not None else "transparent"
        self.setStyleSheet(f"QToolButton {{ background: {css}; border: none; border-radius: 0; }}")

    def _pick(self):
        color = QColorDialog.getColor(from_bgr(self._bgr), self.window(), "Select a Color")
        if color.isValid():
            self._on_pick(to_bgr(color))


class _PropertyDelegate(QStyledItemDelegate):
    """The property list's rows: the bold "A" styleguide in the style's
    colors, then the name (bold, underlined when selected)."""

    def __init__(self, colors, parent=None):
        super().__init__(parent)
        self.colors = colors

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), QFontMetrics(option.font).height() + 8)

    def paint(self, painter, option, index):
        painter.save()
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected:
            painter.fillRect(option.rect, QColor(self.colors.get("selected", "#3f8aff")))
        fore, back = index.data(Qt.ItemDataRole.UserRole + 1) or (None, None)
        font = QFont(option.font)
        font.setBold(True)
        fm = QFontMetrics(font)
        guide = QRect(option.rect.left() + 2, option.rect.top() + 2, fm.horizontalAdvance("A") + 8,
                      option.rect.height() - 4)
        if back is not None:
            painter.fillRect(guide, from_bgr(back))
        painter.setFont(font)
        foreground = QColor(self.colors.get("selected-foreground" if selected else "foreground", "#ffffff"))
        painter.setPen(from_bgr(fore) if fore is not None else foreground)
        painter.drawText(guide, Qt.AlignmentFlag.AlignCenter, "A")
        label = QFont(option.font)
        label.setBold(selected)
        label.setUnderline(selected)
        painter.setFont(label)
        painter.setPen(foreground)
        text_rect = option.rect.adjusted(guide.right() + 6 - option.rect.left(), 0, 0, 0)
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         index.data(Qt.ItemDataRole.DisplayRole))
        painter.restore()


class ColorSchemeEditor(QDialog):
    def __init__(self, parent=None, prefs=None):
        super().__init__(parent)
        self.setProperty("koDialog", True)
        self.setWindowTitle("Color Scheme Editor")
        self.resize(800, 600)
        self.prefs = prefs if prefs is not None else get_global_prefs()
        self.colors = load_colors()
        self.unsaved = {}  # name -> new scheme not saved yet
        self.scheme = schemes.editable(self.prefs.get(schemes.PREF) or schemes.DEFAULT_NAME)
        self.language = DEFAULT_SAMPLE_LANGUAGE  # selectedLanguage
        self.loaded_sample = None
        self._suppress = False
        self.fields = {}
        self.field_rows = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addLayout(self._scheme_row())
        content = QHBoxLayout()
        content.setSpacing(4)
        left = QVBoxLayout()
        left.setSpacing(5)
        self.language_list = LanguageList(["Editor", "Interface", "----------"],
                                          [EDITOR, "disabled", "disabled"], prefs=self.prefs)
        self.language_list.setToolTip("")
        self.language_list.valueChanged.connect(self.on_update_language)
        left.addWidget(self.language_list)
        self.property_list = QListWidget()
        self.property_list.setObjectName("propertyList")
        self.property_list.setItemDelegate(_PropertyDelegate(self.colors, self.property_list))
        self.property_list.currentItemChanged.connect(lambda *_: self.on_select_property())
        left.addWidget(self.property_list, 1)
        left_box = QWidget()
        left_box.setLayout(left)
        left_box.setFixedWidth(250)
        left.setContentsMargins(0, 0, 0, 0)
        content.addWidget(left_box)
        content.addWidget(self._property_editor())
        self.sample = CodeEditor()
        self.sample.setMinimumWidth(400)
        self.sample.scheme_override = self.scheme
        self.sample.set_line_numbers_visible(False)
        self.sample._apply_fold_style("none")
        for margin in range(5):
            self.sample.setMarginWidthN(margin, 0)
        self.sample.viewport().installEventFilter(self)
        content.addWidget(self.sample, 1)
        layout.addLayout(content, 1)
        layout.addSpacing(8)
        layout.addLayout(self._button_row())

        self.populate_scheme_list()
        self.on_select_scheme()

    # Layout -------------------------------------------------------------

    def _scheme_row(self):
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(QLabel("Color Scheme: "))
        self.scheme_list = Menulist()
        self.scheme_list.setFixedWidth(300)
        self.scheme_list.currentIndexChanged.connect(lambda _i: self.on_select_scheme())
        row.addWidget(self.scheme_list)
        self.new_button = QPushButton("&New...")
        self.new_button.clicked.connect(self.new_scheme)
        row.addWidget(self.new_button)
        self.delete_button = QPushButton("&Delete")
        self.delete_button.clicked.connect(self.delete_scheme)
        row.addWidget(self.delete_button)
        row.addStretch(1)
        return row

    def _button_row(self):
        row = QHBoxLayout()
        row.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        row.addWidget(close)
        self.save_button = QPushButton("Save")
        self.save_button.clicked.connect(self.save_scheme)
        row.addWidget(self.save_button)
        apply = QPushButton("Apply")
        apply.clicked.connect(self.apply_scheme)
        row.addWidget(apply)
        row.addStretch(1)
        return row

    def _row(self, field, label, widget, checkbox=False):
        row = QWidget()
        row.setProperty("koTransparent", True)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 10)
        layout.setSpacing(0)
        if checkbox:
            layout.addWidget(widget)
        else:
            text = QLabel(label)
            text.setFixedWidth(100)
            layout.addWidget(text)
            layout.addWidget(widget, 1 if isinstance(widget, (Menulist, FontMenulist)) else 0)
        layout.addStretch(0 if isinstance(widget, (Menulist, FontMenulist)) else 1)
        self.fields[field] = widget
        self.field_rows[field] = row
        return row

    def _glyph_button(self, css_class, attribute):
        from qtedit.skin.css import komodo_stylesheet
        button = QPushButton()
        button.setCheckable(True)
        button.setStyleSheet("min-width: 0; padding: 4px;")  # .icon-bold { min-width: 0 }
        content = komodo_stylesheet().value(f".{css_class}:before", "content", "")
        if content:
            button.setIcon(icons.glyph(icons.css_glyph(content), 16, QColor(self.colors.get("foreground", "#fff"))))
        else:
            button.setText(attribute[0].upper())
        button.toggled.connect(lambda on, a=attribute: self._set_style_aspect(a, int(on)))
        return button

    def _property_editor(self):
        box = QFrame()
        box.setProperty("koGroupbox", True)
        box.setFixedWidth(250)
        layout = QVBoxLayout(box)
        layout.setContentsMargins(14, 14, 10, 10)
        layout.setSpacing(0)

        face = FontMenulist()
        face.fontChosen.connect(lambda family: self._set_style_aspect("face", family, common=True))
        size = Menulist()
        for value in FONT_SIZES:
            size.addItem(str(value), value)
        size.activated.connect(lambda _i: self._set_style_aspect("size", size.currentData()))
        spacing = QLineEdit()
        spacing.setValidator(QIntValidator(0, 99, spacing))
        spacing.setFixedWidth(50)
        spacing.textEdited.connect(lambda text: text and self._set_style_aspect(
            "lineSpacing", int(text), common=True))
        indicator_style = Menulist()
        for value, label in INDICATOR_STYLES:
            indicator_style.addItem(label, value)
        indicator_style.activated.connect(lambda _i: self._set_indicator(style=indicator_style.currentData()))
        alpha = QLineEdit()
        alpha.setValidator(QIntValidator(0, 256, alpha))
        alpha.setFixedWidth(40)
        alpha.textEdited.connect(lambda text: text and self._set_indicator(alpha=int(text)))
        under = QCheckBox("Draw indicator underneath the text")
        under.clicked.connect(lambda on: self._set_indicator(draw_underneath=on))
        sel_fore = QCheckBox("Override text color in selection")
        sel_fore.clicked.connect(lambda on: self._set_boolean("useSelFore", on))
        caret_line = QCheckBox("Highlight current line")
        caret_line.clicked.connect(lambda on: self._set_boolean("caretLineVisible", on))
        reset = QPushButton("Reset")
        reset.clicked.connect(self.reset_property)

        for row in (
            self._row("face", "Font:", face),
            self._row("size", "Size:", size),
            self._row("fore", "Foreground:", ColorButton(lambda c: self._set_style_aspect("fore", c))),
            self._row("back", "Background:", ColorButton(lambda c: self._set_style_aspect("back", c))),
            self._row("bold", "Bold: ", self._glyph_button("icon-bold", "bold")),
            self._row("italic", "Italic: ", self._glyph_button("icon-italic", "italic")),
            self._row("lineSpacing", "Line Spacing:", spacing),
            self._row("indicator-style", "Style:", indicator_style),
            self._row("color", "Color", ColorButton(self._set_color)),
            self._row("indicator-color", "Color:", ColorButton(lambda c: self._set_indicator(color=c))),
            self._row("indicator-alpha", "Alpha (0–256):", alpha),
            self._row("indicator-draw_underneath", None, under, checkbox=True),
            self._row("useSelFore", None, sel_fore, checkbox=True),
            self._row("caretLineVisible", None, caret_line, checkbox=True),
            self._row("reset", "", reset),
        ):
            layout.addWidget(row)
            row.hide()
        # useFixed (linenumbers) has no field in Komodo's editor either.
        layout.addStretch(1)
        return box

    # Lists ----------------------------------------------------------------

    def populate_scheme_list(self):
        self._suppress = True
        schemes.fill_combo(self.scheme_list)
        for name in self.unsaved:
            if self.scheme_list.findData(name) < 0:
                self.scheme_list.addItem(name, name)
        self.scheme_list.setCurrentIndex(max(self.scheme_list.findData(self.scheme.name), 0))
        self._suppress = False

    def _add_property(self, name, fields, parent):
        item = QListWidgetItem(LABELS.get(name, name))
        item.setData(Qt.ItemDataRole.UserRole, {"name": name, "fields": fields, "parent": parent})
        self.property_list.addItem(item)
        self._update_styleguide(item)

    def populate_properties_list(self):
        """populatePropertiesList: the common styles, colors, indicators."""
        self.property_list.blockSignals(True)
        self.property_list.clear()
        for parent, fields, properties in STYLE_PROPERTIES:
            for prop in properties:
                name, own = prop if isinstance(prop, tuple) else (prop, None)
                self._add_property(name, own or fields, parent)
        self.property_list.blockSignals(False)
        self.property_list.setCurrentRow(0)

    def populate_language_properties_list(self):
        self.property_list.blockSignals(True)
        self.property_list.clear()
        for name in language_style_names(self.language):
            self._add_property(name, STYLE_FIELDS, self.language)
        self.property_list.blockSignals(False)
        self.property_list.setCurrentRow(0)

    def _update_styleguide(self, item):
        """getBasicPropertyStyle."""
        prop = item.data(Qt.ItemDataRole.UserRole)
        fields, name = prop["fields"], prop["name"]
        fore = back = None
        language = self.selected_language()
        if "fore" in fields:
            fore = self.scheme.aspect(language, name, "fore")
        if "back" in fields:
            back = self.scheme.aspect(language, name, "back")
        if "indicator-color" in fields:
            indicator = self.scheme.indicator(name)
            back = indicator[1] if indicator else None
        if "color" in fields:
            back = self.scheme.color(name)
        item.setData(Qt.ItemDataRole.UserRole + 1, (fore, back))

    def selected_property(self):
        item = self.property_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def selected_language(self):
        """getSelectedLanguage: "" for Editor."""
        value = self.language_list.value()
        return "" if not value or value.startswith("-") else value

    # Selection ------------------------------------------------------------

    def select_default_language(self):
        language = self.prefs.get(LANGUAGE_PREF)
        if language and self.language_list.setValue(language):
            self.language = language
            self.load_sample()
            self.populate_language_properties_list()
            return
        self.language = DEFAULT_SAMPLE_LANGUAGE
        self.language_list.setValue(EDITOR)
        self.populate_properties_list()

    def on_update_language(self, value):
        if value == EDITOR:
            self.populate_properties_list()
            self.prefs.delete(LANGUAGE_PREF)
        else:
            self.language = value
            self.load_sample()
            self.populate_language_properties_list()
            self.prefs.set(LANGUAGE_PREF, value)

    def on_select_scheme(self):
        if self._suppress:
            return
        name = self.scheme_list.currentData()
        if not name:
            return
        if name in self.unsaved:
            self.scheme = self.unsaved[name]
        elif name != self.scheme.name or self.scheme.dirty:
            self.scheme = schemes.editable(name)
        self.sample.scheme_override = self.scheme
        self.update_scintilla()
        self.select_default_language()
        self._update_primary()

    def _update_primary(self):
        """:root.primary-scheme hides Delete and Save."""
        self.delete_button.setVisible(self.scheme.writeable)
        self.save_button.setVisible(self.scheme.writeable)

    def on_select_property(self):
        prop = self.selected_property()
        if prop is None:
            return
        for field, row in self.field_rows.items():
            row.setVisible(field in prop["fields"])
        self.reset_fields(prop)
        if prop["name"] in INDICATOR_NAMES:
            self.load_indicator_sample()
        else:
            self.load_sample()

    def reset_fields(self, prop):
        """Each shown field's reset(): the scheme's current values."""
        name, language, f = prop["name"], self.selected_language(), self.fields
        for widget in f.values():
            widget.blockSignals(True)
        try:
            face = self.scheme.aspect("", name, "face")
            f["face"].setValue(effective_font(face) if face else "")
            size = self.scheme.aspect(language, name, "size")
            f["size"].setCurrentIndex(f["size"].findData(int(size)) if size else -1)
            f["fore"].set_bgr(self.scheme.aspect(language, name, "fore"))
            f["back"].set_bgr(self.scheme.aspect(language, name, "back"))
            f["bold"].setChecked(bool(self.scheme.aspect(language, name, "bold")))
            f["italic"].setChecked(bool(self.scheme.aspect(language, name, "italic")))
            f["lineSpacing"].setText(str(int(float(self.scheme.aspect("", name, "lineSpacing") or 0))))
            f["color"].set_bgr(self.scheme.color(name))
            indicator = self.scheme.indicator(name) or (0, 0, 100, 100, False)
            f["indicator-style"].setCurrentIndex(f["indicator-style"].findData(int(indicator[0])))
            f["indicator-color"].set_bgr(indicator[1])
            f["indicator-alpha"].setText(str(indicator[2]))
            f["indicator-draw_underneath"].setChecked(bool(indicator[4]))
            f["useSelFore"].setChecked(bool(self.scheme.booleans.get("useSelFore")))
            f["caretLineVisible"].setChecked(bool(self.scheme.booleans.get("caretLineVisible", True)))
        finally:
            for widget in f.values():
                widget.blockSignals(False)

    # Sample ---------------------------------------------------------------

    def load_sample(self):
        if self.loaded_sample == self.language:
            return
        text = language_sample(self.language)
        self.sample.setText(text)
        self.sample.set_komodo_language(self.language)
        length = len(text.encode("utf-8"))
        self.sample.setSel(length // 4, length // 2)
        self.loaded_sample = self.language
        self.update_scintilla()

    def load_indicator_sample(self):
        """One line per indicator, marked with it."""
        if self.loaded_sample == "indicators":
            return
        self.sample.set_komodo_language("Text")
        lines = [INDICATOR_SAMPLE_LABELS[name] for name in INDICATOR_NAMES]
        self.sample.setText("\n".join(lines) + "\n")
        position = 0
        for name, line in zip(INDICATOR_NAMES, lines):
            length = len(line.encode("utf-8"))
            self.sample.setIndicatorCurrent(schemes.INDICATOR_NUMBERS[name])
            self.sample.indicatorFillRange(position, length)
            position += length + 1
        self.sample.setSel(0, 0)
        self.loaded_sample = "indicators"
        self.update_scintilla()

    def update_scintilla(self):
        self.sample.apply_scheme()

    def eventFilter(self, obj, event):
        if obj is self.sample.viewport() and event.type() == QEvent.Type.MouseButtonRelease:
            QTimer.singleShot(0, self, self.on_click_sample)
        return super().eventFilter(obj, event)

    def on_click_sample(self):
        """onClickSample: the property of the style or indicator at the
        caret."""
        position = self.sample.currentPos()
        if self.loaded_sample == "indicators":
            mask = self.sample.indicatorAllOnFor(position)
            names = [n for n in INDICATOR_NAMES if mask & (1 << schemes.INDICATOR_NUMBERS[n])]
            name = names[0] if names else None
        else:
            style = self.sample.styleAt(position)
            name = schemes.STYLE_COMMON_NAMES.get(style, "default")
            if name == "default" and self.language_list.value() == EDITOR:
                name = "default_fixed"
        if name is None:
            return
        item = self._find_property(name)
        if item is None and self.loaded_sample != "indicators":
            self.language_list.setValue(self.language)
            self.on_update_language(self.language)
            item = self._find_property(name)
        if item is not None:
            self.property_list.setCurrentItem(item)
            self.property_list.scrollToItem(item)

    def _find_property(self, name):
        for row in range(self.property_list.count()):
            item = self.property_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole)["name"] == name:
                return item
        return None

    # Changes --------------------------------------------------------------

    def ensure_writeable(self):
        """Komodo's schemes are copied before the first change."""
        return self.scheme.writeable or self.new_scheme()

    def _changed(self):
        item = self.property_list.currentItem()
        if item is not None:
            self._update_styleguide(item)
            self.property_list.viewport().update()
        self.update_scintilla()

    def _set_style_aspect(self, attribute, value, common=False):
        if not self.ensure_writeable():
            self.reset_fields(self.selected_property())
            return
        prop = self.selected_property()
        self.scheme.set("" if common else self.selected_language(), prop["name"], attribute, value)
        self._changed()

    def _set_color(self, bgr):
        if not self.ensure_writeable():
            return
        self.scheme.set_color(self.selected_property()["name"], bgr)
        self._changed()

    def _set_boolean(self, key, value):
        if not self.ensure_writeable():
            self.reset_fields(self.selected_property())
            return
        self.scheme.set_boolean(key, value)
        self._changed()

    def _set_indicator(self, **changes):
        if not self.ensure_writeable():
            self.reset_fields(self.selected_property())
            return
        name = self.selected_property()["name"]
        style, color, alpha, _outline, under = self.scheme.indicator(name) or (0, 0, 100, 100, False)
        values = {"style": style, "color": color, "alpha": alpha, "draw_underneath": under}
        values.update(changes)
        self.scheme.set_indicator(name, **values)
        self._changed()

    def reset_property(self):
        if not self.ensure_writeable():
            return
        prop = self.selected_property()
        language = "" if prop["parent"] == "CommonStyles" else prop["parent"]
        self.scheme.reset_style(language, prop["name"])
        self.reset_fields(prop)
        self._changed()

    # Buttons --------------------------------------------------------------

    def new_scheme(self):
        """newScheme: a copy of the shown scheme under a new name."""
        if self.scheme.name in self.unsaved:
            answer = dialogs.yes_no_cancel(self.prefs, "Save current scheme before creating new one?",
                                           parent=self)
            if answer == "Cancel":
                return False
            if answer == "Yes":
                self.save_scheme()
        names = set(schemes.scheme_names()) | set(self.unsaved)
        new_name = ""
        message = (f"Enter a new scheme name.  The new scheme will be based on the currently "
                   f"selected '{self.scheme.name}' scheme.")
        while True:
            new_name = dialogs.prompt(message + "\n\nNew Scheme Name: ", new_name, parent=self)
            if not new_name:
                return False
            if new_name in names:
                error = f"There already is a scheme named '{new_name}'. Please choose another."
            elif not schemes.name_is_valid(new_name):
                error = (f"The proposed scheme name '{new_name}' may contain only letters, digits, "
                         f"spaces, and characters in \"-_,.+=@#$%\". Please choose another name.")
            else:
                break
            dialogs.alert(self.prefs, error, parent=self)
        self.scheme = self.scheme.clone(new_name)
        self.unsaved[new_name] = self.scheme
        self.sample.scheme_override = self.scheme
        self._suppress = True
        self.scheme_list.addItem(new_name, new_name)
        self.scheme_list.setCurrentIndex(self.scheme_list.count() - 1)
        self._suppress = False
        self._update_primary()
        return True

    def delete_scheme(self):
        name = self.scheme.name
        if dialogs.yes_no(self.prefs, f"Are you sure you want to delete the scheme '{name}'?  "
                          "This action cannot be undone.", parent=self) == "No":
            return
        self.scheme.remove()
        self.unsaved.pop(name, None)
        if self.prefs.get(schemes.PREF) == name:
            # Inherit the default one again.
            self.prefs.delete(schemes.PREF)
        self.scheme = schemes.editable(self.prefs.get(schemes.PREF) or schemes.DEFAULT_NAME)
        self.populate_scheme_list()
        self.on_select_scheme()

    def save_scheme(self):
        if not self.scheme.writeable:
            return
        self.scheme.save()
        self.unsaved.pop(self.scheme.name, None)

    def apply_scheme(self):
        """The scheme (saved when it's the user's) becomes the editor's."""
        if self.scheme.writeable:
            self.save_scheme()
        self.prefs.set(schemes.PREF, self.scheme.name)


def show(parent=None, prefs=None):
    """One editor window, raised when it's open already."""
    existing = getattr(show, "window", None)
    if existing is not None:
        try:
            if existing.isVisible():
                existing.raise_()
                existing.activateWindow()
                return existing
        except RuntimeError:  # deleted
            pass
    editor = ColorSchemeEditor(parent, prefs)
    editor.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    editor.show()
    show.window = editor
    return editor

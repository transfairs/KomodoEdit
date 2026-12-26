"""The Formatters preferences page (pref-formatters.xul/.js) and its
Formatter Configuration dialog (pref-formatter-editor.xul/.js) with the
formatters' option widgets (generic/ and javascript/
formatter_bindings.xml, and one for CSS Beautify's option).

The page lists the configurations in order (the first for a language is
its default, marked in the Default column), adds, edits, deletes them
and makes one the default of its language (moving it first). OK writes
"configuredFormatters" and the changed configurations; the deleted ones
go from the prefs.
"""
import copy
import os

from PySide6.QtCore import QObject, QSize, QStringListModel, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication, QIcon
from PySide6.QtWidgets import (QCheckBox, QCompleter, QDialog, QDialogButtonBox, QFileDialog, QGridLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton,
                               QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from qtedit.formatters import service
from qtedit.formatters.defaults import CONFIGURED_PREF
from qtedit.formatters.service import ANY_LANGUAGE, CSS_PREFS, GENERIC_PREFS, JS_PREFS, Configuration
from qtedit.skin.menulist import Menulist

PANEL_URL = "chrome://komodo/content/formatters/pref-formatters.xul"
PANEL_ENTRY = {"label": "Formatters", "id": "prefs_formatter_treeitem", "url": PANEL_URL,
               "helptag": "editor.html#editor_formatters", "advanced": True}
EDITOR_BOX = "formatters_editor_box"

# pref-formatters.dtd
OVERVIEW = ("You can configure one or more formatters for any language. Each language will have one default "
            "formatter, which is the one used by the Format Code or Text ('cmd_format') function.")
COLUMNS = [("Default", True, False), ("Name", False, True), ("Language", False, True),
           ("Formatter", False, True)]
COLUMN_TIPS = ["Whether this formatting configuration is the default used for the language.",
               "The name given to the formatter configuration.",
               "The language the formatter configuration will work with.",
               "The formatter instance that does the actual formatting."]
ADD_TIP = "Create a new formatter..."
EDIT_TIP = "Edit the selected formatter..."
DELETE_TIP = "Delete the selected formatter"
MAKE_DEFAULT_TIP = "Make this the default formatter used for the given language."

# pref-formatter-editor.dtd, formatters.properties
EDITOR_TITLE = "Formatter Configuration"
ANY_LANGUAGE_LABEL = "* - Any Language"
OTHER = "Other"
NO_NAME = "You must specify a name for your configuration."
NO_FORMATTER = "You must specify a formatter for your configuration."
NO_LANGUAGE = "You must specify a language for your configuration."

# generic/formatterOptions.dtd
GENERIC_DESCRIPTION = (
    "Specify the formatter executable that you wish to use for the formatting operation, as well as any "
    "additional command line arguments. Both the executable and arguments fields will be interpolated by "
    "Komodo's interpolation service at execution time. Note: The text will be passed to the application "
    "using stdin.")
EXECUTABLE_MRU = "genericFormatterApplicationExecutable"
EXECUTABLE_TIP = "Specify the application executable you wish to use to perform the formatting"
ARGUMENTS_TIP = "Specify the command line arguments for the formatter"

# javascript/formatterOptions.dtd
JS_DESCRIPTION = "Specify the js-beautify options that you wish to use for your JavaScript formatting."
JS_WEBSITE = "https://github.com/beautify-web/js-beautify"
BRACE_STYLES = [("collapse", "Collapse", "Puts braces on the same line as control statements"),
                ("expand", "Expand", "Puts braces on their own line"),
                ("end-expand", "End-Expand", "Puts end-braces on their own line")]
JS_CHECKBOXES = [
    ("preserve_newlines", True, "Preserve new lines", "Whether existing line breaks should be preserved"),
    ("jslint_happy", False, "JSLint stricter mode",
     "The jslint-stricter mode is enforced, 'function()' will format to 'function ()'"),
    ("break_chained_methods", False, "Break chained methods",
     "Will break chained method calls across subsequent lines"),
    ("keep_array_indentation", False, "Keep array indentation", "Will preserve array indentations"),
    ("unescape_strings", False, "Unescape strings",
     "Decodes printable characters encoded in JavaScript xNN notation"),
    ("space_before_conditional", True, "Space before conditional",
     "Use space before conditional statements, 'if(true)' vs 'if (true)'"),
]
CSS_DESCRIPTION = "Specify the CSS Beautify options that you wish to use for your CSS formatting."
CSS_AUTOSEMICOLON = ("Add missing semicolons", "Adds a semicolon after the last declaration of a rule set")


def _caption_box(title):
    box = QGroupBox(title)
    layout = QVBoxLayout(box)
    return box, layout


def _description(text):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setProperty("koDescription", True)
    label.setMaximumWidth(500)  # maxwidth="500px"
    return label


# The formatters' options ---------------------------------------------------------


class FormatterOptions(QWidget):
    """A formatter_options binding: loadFromPrefs / saveToPrefs on the
    configuration (a dict)."""

    def load(self, config):
        pass

    def save(self, config):
        pass


class GenericOptions(FormatterOptions):
    """generic/formatter_bindings.xml#generic."""

    def __init__(self, prefs=None, parent=None):
        super().__init__(parent)
        self._prefs = prefs
        box, layout = _caption_box("Configurable Options")
        layout.addWidget(_description(GENERIC_DESCRIPTION))
        layout.addSpacing(2)
        exe_label = QLabel("&Executable to use:")
        layout.addWidget(exe_label)
        row = QHBoxLayout()
        self.executable = QLineEdit()
        self.executable.setObjectName("application_executable_textbox")
        self.executable.setToolTip(EXECUTABLE_TIP)
        exe_label.setBuddy(self.executable)
        mru = list(self.prefs().get(EXECUTABLE_MRU) or []) if self.prefs() is not None else []
        completer = QCompleter(QStringListModel(mru, self), self.executable)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.executable.setCompleter(completer)
        self.browse = QPushButton("&Browse...")
        self.browse.setObjectName("application_browse_button")
        self.browse.clicked.connect(self.browse_for_formatter)
        row.addWidget(self.executable, 1)
        row.addWidget(self.browse)
        layout.addLayout(row)
        args_label = QLabel("Command-line &arguments:")
        layout.addWidget(args_label)
        self.arguments = QLineEdit()
        self.arguments.setObjectName("application_arguments_textbox")
        self.arguments.setToolTip(ARGUMENTS_TIP)
        args_label.setBuddy(self.arguments)
        layout.addWidget(self.arguments)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(box)

    def prefs(self):
        if self._prefs is None:
            from qtedit.prefs import get_global_prefs
            return get_global_prefs()
        return self._prefs

    # Tests replace this: (parent, initial directory) -> path or "".
    @staticmethod
    def pick_executable(parent, directory):
        path, _ = QFileDialog.getOpenFileName(parent, "Select Executable", directory or "")
        return path

    def browse_for_formatter(self):
        current = self.executable.text()
        directory = os.path.dirname(current) if current else None
        path = self.pick_executable(self, directory)
        if path:
            self.executable.setText(path)

    def load(self, config):
        options = config.get(GENERIC_PREFS) or {}
        self.executable.setText(options.get("executable", "") or "")
        self.arguments.setText(options.get("arguments", "") or "")

    def save(self, config):
        options = dict(config.get(GENERIC_PREFS) or {})
        options["executable"] = self.executable.text()
        options["arguments"] = self.arguments.text()
        config[GENERIC_PREFS] = options
        executable = self.executable.text().strip()
        prefs = self.prefs()
        if executable and prefs is not None:  # enablehistory
            items = [v for v in (prefs.get(EXECUTABLE_MRU) or []) if v != executable]
            prefs.set(EXECUTABLE_MRU, [executable] + items[:9])


class JavaScriptOptions(FormatterOptions):
    """javascript/formatter_bindings.xml#js_beautifier."""

    def __init__(self, parent=None):
        super().__init__(parent)
        box, layout = _caption_box("Configurable Options")
        layout.addWidget(_description(JS_DESCRIPTION))
        layout.addSpacing(2)
        row = QHBoxLayout()
        label = QLabel("Brace st&yle:")
        self.brace_style = Menulist()
        self.brace_style.setObjectName("brace_style_menulist")
        for value, text, tip in BRACE_STYLES:
            self.brace_style.addItem(text, value)
            self.brace_style.setItemData(self.brace_style.count() - 1, tip, Qt.ItemDataRole.ToolTipRole)
        label.setBuddy(self.brace_style)
        row.addWidget(label)
        row.addWidget(self.brace_style)
        row.addStretch(1)
        layout.addLayout(row)
        self.checkboxes = {}
        for name, _default, text, tip in JS_CHECKBOXES:
            check = QCheckBox(text)
            check.setObjectName(name)
            check.setToolTip(tip)
            layout.addWidget(check)
            self.checkboxes[name] = check
        layout.addSpacing(2)
        self.website = QPushButton("Visit the js_beautify website for more information")
        self.website.setFlat(True)
        self.website.setCursor(Qt.CursorShape.PointingHandCursor)
        self.website.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.website.clicked.connect(lambda: self.open_url(JS_WEBSITE))
        layout.addWidget(self.website)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(box)

    # Tests replace this.
    @staticmethod
    def open_url(url):
        QDesktopServices.openUrl(QUrl(url))

    def load(self, config):
        options = service.js_options(config)
        index = self.brace_style.findData(options["brace_style"])
        self.brace_style.setCurrentIndex(max(index, 0))
        for name, check in self.checkboxes.items():
            check.setChecked(options[name])

    def save(self, config):
        options = dict(config.get(JS_PREFS) or {})  # keep what this widget doesn't show
        options["brace_style"] = self.brace_style.currentData()
        for name, check in self.checkboxes.items():
            options[name] = check.isChecked()
        config[JS_PREFS] = options


class CSSOptions(FormatterOptions):
    """CSS Beautify's option (Komodo had none to show)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        box, layout = _caption_box("Configurable Options")
        layout.addWidget(_description(CSS_DESCRIPTION))
        layout.addSpacing(2)
        self.autosemicolon = QCheckBox(CSS_AUTOSEMICOLON[0])
        self.autosemicolon.setObjectName("autosemicolon")
        self.autosemicolon.setToolTip(CSS_AUTOSEMICOLON[1])
        layout.addWidget(self.autosemicolon)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(box)

    def load(self, config):
        self.autosemicolon.setChecked(service.css_options(config)["autosemicolon"])

    def save(self, config):
        options = dict(config.get(CSS_PREFS) or {})
        options["autosemicolon"] = self.autosemicolon.isChecked()
        config[CSS_PREFS] = options


OPTION_WIDGETS = {"generic": GenericOptions, "js_beautifier": JavaScriptOptions, "css_beautify": CSSOptions}


# The Formatter Configuration dialog ---------------------------------------------


class _PopupMenulist(Menulist):
    """The combo showing the chosen formatter; its popup is the owner's
    menu."""

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner

    def popup_labels(self):
        return ([(f.pretty_name, False) for f in self.owner.lang_formatters]
                + ([(OTHER, True)] if self.owner.other_formatters else []))

    def showPopup(self):
        menu = self.owner.build_menu()
        menu.setMinimumWidth(self.width())
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(self.mapToGlobal(self.rect().bottomLeft()))

    def hidePopup(self):
        pass


class FormatterMenulist(QWidget):
    """formatters_for_language_menulist: the language's formatters, then
    an "Other" submenu with the rest."""

    def __init__(self, on_choose, parent=None):
        super().__init__(parent)
        self.on_choose = on_choose
        self.lang_formatters, self.other_formatters = [], []
        self.combo = _PopupMenulist(self)
        self.combo.addItem("")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.combo, 1)

    def set_language(self, lang):
        """populate_formatter_menu_for_lang."""
        self.lang_formatters = service.formatters_for_language(lang)
        self.other_formatters = [f for f in service.all_formatters() if f not in self.lang_formatters]
        self.combo.updateGeometry()

    def label(self):
        return self.combo.itemText(0)

    def set_label(self, text):
        self.combo.setItemText(0, text)

    def build_menu(self):
        menu = QMenu(self)
        for formatter in self.lang_formatters:
            action = menu.addAction(formatter.pretty_name)
            action.setObjectName("formatter_" + formatter.name)
            action.triggered.connect(lambda _c=False, f=formatter: self.on_choose(f))
        if self.other_formatters:
            other = menu.addMenu(OTHER)
            for formatter in self.other_formatters:
                action = other.addAction(formatter.pretty_name)
                action.setObjectName("formatter_" + formatter.name)
                action.triggered.connect(lambda _c=False, f=formatter: self.on_choose(f))
        return menu


class FormatterEditorDialog(QDialog):
    """pref-formatter-editor.xul: name, language and formatter of a
    configuration and the formatter's options. `config` is the
    configuration's dict, changed on OK."""

    def __init__(self, config, edit_type="new", prefs=None, parent=None):
        super().__init__(parent)
        from qtedit.language_menu import LanguageList
        self.setObjectName("formatter_prefs_editor_dialog")
        self.setWindowTitle(EDITOR_TITLE)
        self.config = config
        self.edit_type = edit_type
        self.prefs = prefs
        self.formatter = None
        self.options = None
        grid = QGridLayout()
        self.name = QLineEdit(config.get("name", "") or "")
        self.name.setObjectName("formatter_name_textbox")
        self.language = LanguageList([ANY_LANGUAGE_LABEL], [ANY_LANGUAGE], prefs=prefs)
        self.language.setObjectName("formatter_language_menulist")
        self.language.valueChanged.connect(self.select_language)
        self.formatters = FormatterMenulist(self.select_formatter)
        self.formatters.setObjectName("formatters_for_language_menulist")
        for row, (text, widget) in enumerate((("&Name:", self.name), ("&Language:", self.language),
                                              ("&Formatter:", self.formatters))):
            label = QLabel(text)
            label.setBuddy(widget.combo if widget is self.formatters else widget)
            grid.addWidget(label, row, 0)
            grid.addWidget(widget, row, 1)
        grid.setColumnStretch(1, 1)
        self.options_box = QVBoxLayout()
        self.options_box.setContentsMargins(0, 0, 0, 0)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(grid)
        layout.addLayout(self.options_box)
        layout.addStretch(1)
        layout.addWidget(buttons)
        # PrefFormatterEditor_OnLoad
        self.name.selectAll()
        self.select_language(config.get("lang", "") or "")
        formatter = service.formatter_with_name(config.get("formatter_name", "") or "")
        if formatter is not None:
            self.select_formatter(formatter)

    # Tests replace this: (parent, message) -> None.
    @staticmethod
    def alert(parent, message):
        QMessageBox.warning(parent, EDITOR_TITLE, message)

    def lang(self):
        return self.language.value()

    def select_language(self, lang):
        """select_formatter_language: its formatters in the menu."""
        self.formatters.set_language(lang)
        if lang:
            self.language.setValue(lang)

    def select_formatter(self, formatter):
        """select_formatter: the formatter's options below."""
        self.formatter = formatter
        self.formatters.set_label(formatter.pretty_name)
        if self.options is not None:
            self.options_box.removeWidget(self.options)
            self.options.setParent(None)
            self.options.deleteLater()
            self.options = None
        widget_class = OPTION_WIDGETS.get(formatter.name)
        if widget_class is not None:
            self.options = widget_class(self.prefs) if widget_class is GenericOptions else widget_class()
            self.options.setObjectName("formatter_editor_options")
            self.options.load(self.config)
            self.options_box.addWidget(self.options)
        self.adjustSize()

    def accept(self):
        """PrefFormatterEditor_OnAccept."""
        name = self.name.text()
        lang = self.lang()
        if not name:
            self.alert(self, NO_NAME)
            return
        if self.formatter is None:
            self.alert(self, NO_FORMATTER)
            return
        if not lang:
            self.alert(self, NO_LANGUAGE)
            return
        if self.options is not None:
            self.options.save(self.config)
        self.config["name"] = name
        self.config["lang"] = lang
        self.config["formatter_name"] = self.formatter.name
        super().accept()


# The preferences page ---------------------------------------------------------------


def panel_node():
    return {"tag": "window", "attrs": {"id": "formatter_prefs_window", "orient": "vertical"}, "children": [
        {"tag": "vbox", "attrs": {"id": "formatter-prefs-vbox", "flex": "1", "class": "autoscroll"}, "children": [
            {"tag": "groupbox", "attrs": {"id": "formatters_groupbox", "orient": "vertical", "flex": "1"},
             "children": [
                 {"tag": "caption", "attrs": {"label": "Configured Formatters"}},
                 {"tag": "description", "attrs": {"id": "formatters_description"}, "text": OVERVIEW},
                 {"tag": "vbox", "attrs": {"id": EDITOR_BOX, "flex": "1"}},
             ]},
        ]},
    ]}


def _icon_button(icon, tip, slot):
    from qtedit.pref_tree import svg_icon
    button = QToolButton()
    pixmap = svg_icon(icon, 16, QGuiApplication.palette().text().color().name()).pixmap(16, 16)
    qicon = QIcon(pixmap)
    qicon.addPixmap(pixmap, QIcon.Mode.Disabled)
    button.setIcon(qicon)
    button.setIconSize(QSize(16, 16))
    button.setFixedSize(QSize(22, 22))  # .button-toolbar-a
    button.setAutoRaise(True)
    button.setToolTip(tip)
    button.setStyleSheet("QToolButton { padding: 0; margin: 0 0 0 2px; border: none; }")
    button.clicked.connect(slot)
    return button


class FormattersEditor(QWidget):
    """The buttons and the tree of pref-formatters.xul."""

    def __init__(self, script, parent=None):
        super().__init__(parent)
        from qtedit.pref_tree import PrefTree
        self.script = script
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 5, 0)
        buttons.addStretch(1)
        self.add_button = _icon_button("plus-square", ADD_TIP, script.create_new_formatter)
        self.add_button.setObjectName("formatters_button_add")
        self.edit_button = _icon_button("pencil-square", EDIT_TIP, script.edit_selected_formatter)
        self.edit_button.setObjectName("formatters_button_edit")
        self.delete_button = _icon_button("minus-square", DELETE_TIP, script.delete_selected_formatter)
        self.delete_button.setObjectName("formatters_button_delete")
        for button in (self.add_button, self.edit_button, self.delete_button):
            buttons.addWidget(button)
        self.tree = PrefTree(COLUMNS)
        self.tree.setObjectName("formatters_tree")
        for column, tip in enumerate(COLUMN_TIPS):
            self.tree.headerItem().setToolTip(column, tip)
        self.tree.setMinimumHeight(180)  # minheight="180"
        # Double click edits; the Default column isn't the user's to tick.
        self.tree.itemDoubleClicked.disconnect()
        self.tree.itemDoubleClicked.connect(lambda *_: script.edit_selected_formatter())
        self.tree.toggled.connect(script.refresh_marks)
        self.tree.currentItemChanged.connect(lambda *_: script.update_buttons())
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.show_context_menu)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(buttons)
        layout.addWidget(self.tree, 1)

    def context_menu(self):
        """formatters_tree_context_menu."""
        menu = QMenu(self)
        edit = menu.addAction("Edit")
        edit.setToolTip(EDIT_TIP)
        edit.triggered.connect(self.script.edit_selected_formatter)
        default = menu.addAction("Make Default")
        default.setToolTip(MAKE_DEFAULT_TIP)
        default.triggered.connect(self.script.mark_as_default_selected_formatter)
        menu.addSeparator()
        delete = menu.addAction("Delete")
        delete.setToolTip(DELETE_TIP)
        delete.triggered.connect(self.script.delete_selected_formatter)
        menu.setToolTipsVisible(True)
        return menu

    def show_context_menu(self, pos):
        """onContextPopupShowing: only on a row."""
        item = self.tree.itemAt(pos)
        if item is None:
            return
        self.tree.setCurrentItem(item)
        menu = self.context_menu()
        menu.exec(self.tree.viewport().mapToGlobal(pos))
        menu.deleteLater()


class FormattersPanelScript(QObject):
    """pref-formatters.js."""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.configs = []  # [Configuration] with copies of the prefs' dicts
        self.removed = set()
        self.modified = False
        self.editor = FormattersEditor(self)
        box = panel.elements.get(EDITOR_BOX)
        layout = box.layout() if box is not None else None
        if layout is None:
            panel.layout().addWidget(self.editor, 1)
            return
        while layout.count():  # the empty box's stretch
            layout.takeAt(0)
        layout.addWidget(self.editor, 1)

    @property
    def tree(self):
        return self.editor.tree

    # Tests replace this: (dialog) -> accepted.
    @staticmethod
    def run_dialog(dialog):
        return dialog.exec() == QDialog.DialogCode.Accepted

    def loaded(self):
        """OnPreferencePageLoading: the configurations, the current view's
        language's default selected."""
        self.configs = [Configuration(c.id, copy.deepcopy(c.data))
                        for c in service.all_configurations(self.panel.prefs)]
        self.removed = set()
        self.modified = False
        self.refresh()
        lang = getattr(self.panel, "current_language", None)
        if lang:
            self.select_default_formatter_for_language(lang)

    def refresh(self, select=None):
        """setTreeRows with mark_the_default_formatters."""
        self.tree.clear()
        flags = service.default_flags(self.configs)
        for config, is_default in zip(self.configs, flags):
            formatter = config.formatter
            pretty = formatter.pretty_name if formatter is not None else \
                f"(Unknown formatter: {config.formatter_name})"
            self.tree.add_row([config.name, config.lang, pretty], checked=is_default)
        if select is not None and select in self.configs:
            self.select_index(self.configs.index(select))
        self.update_buttons()

    def refresh_marks(self):
        """A click in the Default column: the marks stay what they are."""
        for index, is_default in enumerate(service.default_flags(self.configs)):
            item = self.tree.topLevelItem(index)
            if item is not None:
                self.tree.set_checked(item, 0, is_default)

    def select_index(self, index):
        item = self.tree.topLevelItem(index)
        if item is not None:
            self.tree.setCurrentItem(item)
            self.tree.scrollToItem(item)

    def selected_index(self):
        item = self.tree.currentItem()
        return self.tree.indexOfTopLevelItem(item) if item is not None else -1

    def selected(self):
        index = self.selected_index()
        return self.configs[index] if 0 <= index < len(self.configs) else None

    def select_default_formatter_for_language(self, lang):
        for index, config in enumerate(self.configs):
            if config.lang == lang:
                self.select_index(index)
                break

    def update_buttons(self):
        has = self.selected() is not None
        self.editor.edit_button.setEnabled(has)
        self.editor.delete_button.setEnabled(has)

    def _changed(self):
        self.modified = True
        self.panel.changed.emit()

    def _dialog(self, data, edit_type):
        return FormatterEditorDialog(data, edit_type, prefs=self.panel.prefs, parent=self.panel)

    def create_new_formatter(self):
        """createNewFormatter."""
        data = {"name": "", "lang": "", "formatter_name": ""}
        dialog = self._dialog(data, "new")
        try:
            if not self.run_dialog(dialog):
                return None
        finally:
            dialog.deleteLater()
        config = Configuration(service.new_id(), data)
        self.configs.append(config)
        self.refresh(select=config)
        self._changed()
        return config

    def edit_selected_formatter(self):
        """editSelectedFormatter: the configuration keeps its place (Komodo
        moved an edited one last, which could change its language's
        default)."""
        config = self.selected()
        if config is None:
            return False
        data = copy.deepcopy(config.data)
        dialog = self._dialog(data, "edit")
        try:
            if not self.run_dialog(dialog):
                return False
        finally:
            dialog.deleteLater()
        config.data = data
        self.refresh(select=config)
        self._changed()
        return True

    def delete_selected_formatter(self):
        """deleteSelectedFormatter."""
        index = self.selected_index()
        if not 0 <= index < len(self.configs):
            return False
        config = self.configs.pop(index)
        self.removed.add(config.id)
        self.refresh()
        if self.configs:
            self.select_index(min(index, len(self.configs) - 1))
        self._changed()
        return True

    def mark_as_default_selected_formatter(self):
        """markAsDefaultSelectedFormatter: first in the list."""
        config = self.selected()
        if config is None:
            return False
        self.configs.remove(config)
        self.configs.insert(0, config)
        self.refresh(select=config)
        self._changed()
        return True

    def changes(self, prefs):
        """OnPreferencePageOK: the order and the changed configurations."""
        if not self.modified:
            return {}
        result = {}
        ids = [c.id for c in self.configs]
        if ids != service.configuration_ids(prefs):
            result[CONFIGURED_PREF] = ids
        for config in self.configs:
            if prefs.get(config.id) != config.data:
                result[config.id] = copy.deepcopy(config.data)
        return result

    def applied(self):
        """The deleted configurations go from the prefs."""
        prefs = self.panel.prefs
        if prefs is not None:
            for config_id in self.removed:
                if config_id not in [c.id for c in self.configs]:
                    prefs.delete(config_id)
        self.removed = set()


def register_panel():
    """pref-formatters-overlay.xul: the page after Find."""
    from qtedit import prefs_panels
    prefs_panels.register_panel(dict(PANEL_ENTRY), panel_node(), after="findItem")
    prefs_panels.PANEL_SCRIPTS["pref-formatters.xul"] = FormattersPanelScript

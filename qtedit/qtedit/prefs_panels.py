"""Komodo's preference panels, built from the XUL snapshot in
skin/komodo12/prefs_ui.json (tools/extract_komodo_prefs.py).

Komodo hooks widgets to prefs declaratively (koPrefWindow.js): a widget
with pref="true" edits the pref named by its prefstring (or prefstrings,
comma-separated, or else its id), through the attribute prefattribute
names (default: "checked" for checkboxes and radios, "value" for
textboxes and menulists). This module turns the XUL boxes into Qt layouts
and keeps a PrefBinding per such widget; prefs_dialog.py loads and saves
them. The panels' scripts are not part of the snapshot; what they do is
ported per panel below (PANEL_SCRIPTS).
"""
import copy
import json
import os
import re

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFontInfo, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QListWidget,
    QInputDialog,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from qtedit import catalogs, environ, file_associations, file_encoding, icons, keybindings, schemes
from qtedit.key_prefs import KeyBindingEditor
from qtedit.env_prefs import EnvPrefs, startup_environment_text
from qtedit.mapped_uris import MappedEditor
from qtedit.language_menu import LanguageList, language_hierarchy, linter_languages
from qtedit.pref_tree import PrefTree
from qtedit.prefs import get_global_prefs
from qtedit.skin import qss
from qtedit.skin.css import komodo_stylesheet
from qtedit.skin.menulist import FontMenulist, Menulist
from qtedit.skin.wrapping_checkbox import WrappingCheckBox
from qtedit.statusbar import file_icon
from qtedit.editor import effective_font

SNAPSHOT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skin", "komodo12")
UI_PATH = os.path.join(SNAPSHOT_DIR, "prefs_ui.json")
DEFAULTS_PATH = os.path.join(SNAPSHOT_DIR, "prefs_defaults.json")

# Prefs qtedit acts on. Widgets for any other pref are shown disabled:
# the value would be stored but change nothing.
SUPPORTED_PREFS = {
    "useTabs", "tabWidth", "indentWidth", "editAutoWrapColumn", "endOfLine", "fileDefaultNew",
    "mruFileSize", "mruProjectSize", "mruTemplateSize", "commando_shell_output",
    "keybindingDisableAccesskeys",  # main_window._apply_accesskeys
    "ui.classic.toolbar",  # toolbar.KomodoToolbar.apply_prefs
    "ui.classic.statusbar",  # main_window._apply_statusbar_mode
    "ui.hide.chrome", "ui.windowbuttons.left", "ui.windowbuttons.min.ordinal",
    "ui.windowbuttons.max.ordinal", "ui.windowbuttons.close.ordinal",  # chromeless.Chromeless
    "places.multiple_project_view",  # main_window.multiple_project_view
    "find_in_view",  # main_window._show_find_results
    "isearchKeysToEditor",  # incremental_search.IncrementalSearchBar.eventFilter
    "notify_use_opacity", "notify_use_animations",  # notify.Notifier
    "donotask_restore_workspace", "donotask_action_restore_workspace", "workspace_restory_history",
    "checkDiskFile", "donotask_reload_changed_files", "donotask_action_reload_changed_files",
    "donotask_close_deleted_files", "donotask_action_close_deleted_files",
    "donotask_buffer_conflicts_with_file_on_disk",
    "places_showFileIcons", "pref_places_singleClickExpand",
    # editor.py CodeEditor._PREF_APPLIERS
    "showWhitespace", "showEOL", "showLineNumbers", "showIndentationGuides", "caretStyle",
    "caretWidth", "editWrapType", "editWordWrapMarker", "editWordWrapIndentation", "editUseEdge",
    "ySlop", "xSlop", "scrollWidth", "scrollWidthTracking", "scrollEndAtLastLine", "editFoldLines",
    "enableMultipleSelectionMouse", "editFoldStyle",
    # editor_commands.cut/copy
    "editSmartCutCopyWithoutSelection",
    # save_cleanup.py
    "cleanLineEnds", "cleanLineEnds_ChangedLinesOnly", "cleanLineEnds_CleanCurrentLine", "ensureFinalEOL",
    "autoSaveSeconds",
    "editMatchingTags", "showMatchingTagsOnClick", "showMatchingTags_clearInterval",
    "showMatchingTags_constrainSearchInViewPort", "editMatchingDelimiter", "editTabCompletes",
    "hyperlinksEnabled", "hyperlinksEnableGotoDefinition", "hyperlinksEnableColorPicker",
    # view_history.py
    "select_most_recent_buffer_on_buffer_close",
    # main_window.update_file_status
    "diskBackgroundCheck", "diskBackgroundMinutes",
    # file_encoding.py
    "encodingDefault", "encodingAutoDetect", "encodingXMLDec", "encodingHTML", "encodingModeline",
    "enableAutoAbbreviations", "autoAbbreviationTriggerCharacters", "editSmartWrapSelection",
    "editSmartWrapSelectionKeep", "wrapSelectionOnlyPlainText", "wrapSelectionDelimiters",
    "editEnableMouseZoom", "editRestoreFoldPoints", "find-highlightEnabled", "find-highlightTimeout",
    "find-skipLargeFilesEnabled", "find-skipFileSizesLargerThan", "assignEmptyFilesSpecifiedEOL",
    # language_guess.py
    "emacsLocalModeVariableDetection", "xmlDeclDetection", "shebangDetection",
    "donotask_ensure_filename_has_ext", "donotask_action_ensure_filename_has_ext",
    "donotask_save_buffer_before_preview", "donotask_action_save_buffer_before_preview",
    "donotask_revert_buffer", "donotask_dragdrop_uri", "donotask_action_dragdrop_uri",
    "donotask_treat_large_documents_as_text",
    "remotefiles_defaultConnectionTimeout", "foldSeparateBlockParts", "pin_find_frame", "repositionCaretAfterTab",
    "checkNetworkDiskFile", "DefaultHelpCommand", "OtherHelpCommand", "browser", "phpCommentStyle",
    "codeintel_completion_auto_fillups_enabled", "autoDetectJSvsNode", "preferJavaScriptOverNode",
    "donotask_placesAllowDragDropItemsToFolders", "donotask_action_placesAllowDragDropItemsToFolders",
    "phpDoubleClickSelectsEntireVariable",
    "donotask_open_recent_files_on_project_open", "donotask_action_open_recent_files_on_project_open",
    "donotask_close_all_files_on_project_close", "donotask_action_close_all_files_on_project_close",
    "donotask_startup_reopen_file_error_dialog", "mru_project_path_display", "triggering_macros_enabled",
    "dedentOnColon", "indentStringsAfterParens",
    # Already read elsewhere (commando, incremental_search, minimap, preview, lint, interpolate).
    "commando_files_max_depth", "commando_navigate_by_number", "commando_preserve_query",
    "commando_relative_from_currentview", "commando_result_render_delay", "commando_search_delay",
    "commando_search_max_results", "isearchCaseSensitivity", "isearchType", "editDelimitedBlockSelectDelimiters",
    "editShowMinimap", "codeintelAutoInsertEndTag", "defaultDateFormat", "import_exclude_matches",
    "import_include_matches", "lintJavaScript_SpiderMonkey", "browser_preview_method",
    # main_window.codeintel_char_added, calltips.py
    "codeintel_completion_triggering_enabled",
    "codeintel_highlight_variables_auto_mouse", "codeintel_highlight_variables_auto_keyboard",
    "codeintel_highlight_variables_match_prefix", "codeintel_highlight_variables_auto_delay",
    "codeintel_highlight_variables_min_auto_length", "codeintel_highlight_variables_use_scope",
    "codeintel_calltip_triggering_enabled",
    "codeintel_autocomplete_max_rows", "codeintel_calltip_max_lines", "codeintel_calltip_max_line_width",
    # indentation.py
    "editAutoIndentStyle", "editBackspaceDedents", "editElectricBrace", "useSmartTabs",
    "enableElasticTabstops",  # elastic_tabstops.py
    # soft_chars.py
    "editSmartSoftCharacters", "enableSmartSoftCharactersInsideLine", "enableSmartTabSkipsSoftCharacters",
    # environ.py: toolbox commands, git
    "userEnvironmentStartupOverride",
    # mapped_uris.py: dropped URLs
    "mappedPaths",
    # editor.py CodeEditor.apply_scheme, schemes.py
    "editor-scheme",
    # editor.py CodeEditor._apply_font
    "editor-font-defer", "editor-font-size", "editor-line-spacing",
    # workspace.py KoPane.set_type
    "ui.tabs.sidepanes.left.layout", "ui.tabs.sidepanes.right.layout", "ui.tabs.sidepanes.bottom.layout",
    # skin/interface.py
    "interface-scheme", "widget-scheme", "link-schemes", "interface-font-defer", "interface-font-size",
    # printing.py
    "print_showLineNos", "printHeaderFilepath", "printFooterPageNumber", "printFooterTimeStamp",
    "print_useColor", "print_lineLength", "print_scalingRatio",
    # lint.py, linters.py
    "editUseLinting", "lintDelay", "lintEOLs", "lintClearOnTextChange",
    "lint_python_with_standard_python", "lint_python_with_pylint", "lint_python_with_pep8",
    "lint_python_with_pyflakes", "pylint_checking_rcfile", "pep8_checking_rcfile",
    "lint_python3_with_standard_python", "lint_python3_with_pylint3", "lint_python3_with_pep83",
    "lint_python3_with_pyflakes3", "pylint3_checking_rcfile", "pep83_checking_rcfile",
    "perl_lintOption", "perl_lintOption_disableBeginBlocks",
    "perl_lintOption_includeCurrentDirForLinter", "ruby_lintOption", "lintWithJSHint",
    "lint_css_komodo_parser_enabled", "lessLinterType", "sassLinterType", "scssLinterType",
    "lintHTMLTidy", "lintHTML5Lib", "tidy_errorlevel", "tidy_accessibility", "tidy_configpath",
    "lessDefaultInterpreter", "sassDefaultInterpreter", "scssDefaultInterpreter",
    # js_linters.py
    "lint_coffee_script", "lint_typescript", "tslintConfigFile",
    "lint_eslint_enabled", "eslint_binary", "eslint_config",
    "jshintOptions", "jshint_linter_chooser", "jshint_linter_specific",
    "lintHTML_CheckWith_Perl_HTML_Lint", "lintHTML_CheckWith_Perl_HTML_Tidy",  # html_lint
    "perl_lintOption_perlCriticLevel", "perlcritic_checking_rcfile",
    # linters.py, interpolate.py %(perl) ..., codeintel3 (Python):
    # the interpreter pages (InterpreterPanelScript)
    "perlDefaultInterpreter", "pythonDefaultInterpreter", "python3DefaultInterpreter",
    "phpDefaultInterpreter", "rubyDefaultInterpreter", "nodejsDefaultInterpreter",
    "golangDefaultLocation", "gocodeDefaultLocation", "godefDefaultLocation",
    "perlExtraPaths", "rubyExtraPaths", "pythonExtraPaths", "python3ExtraPaths",
    "pythonExcludePaths", "python3ExcludePaths", "perlExcludePaths", "rubyExcludePaths",
    # codeintel3's JavaScript and Node.js (main_window.CODEINTEL_JS_PREFS)
    "javascriptExtraPaths", "javascriptExcludePaths", "javascriptNamespaceMapping",
    "nodejsExtraPaths", "nodejsExcludePaths", "nodejsNamespaceMapping",
    "codeintel_max_recursive_dir_depth", "codeintel_scan_files_in_project",
    # codeintel3's PHP and XML (main_window.CODEINTEL_PHP_PREFS, catalogs.xml_catalogs)
    "phpConfigFile", "phpExtraPaths", "phpExcludePaths", "xmlCatalogPaths",
}

NOT_SUPPORTED_TIP = "Not supported by qtedit yet"

# XUL overlays on pref panels (an add-on's pref-*-overlay.xul): nodes put
# into a panel's tree when it is built. Their prefs count as supported.
_overlays = []  # [Overlay]


class Overlay:
    def __init__(self, owner, url, node, before=None, after=None, parent=None):
        self.owner = owner
        self.url = url
        self.node = node
        self.before = before
        self.after = after
        self.parent = parent

    def prefs(self):
        found = []

        def visit(node):
            if node.get("attrs", {}).get("pref") == "true":
                found.extend(pref_ids(node))
            for child in node.get("children", []):
                visit(child)
        visit(self.node)
        return found


def panel_url(panel):
    """"editsmart" or "pref-editsmart.xul" -> the panel's chrome URL."""
    if panel.startswith("chrome://"):
        return panel
    name = panel if panel.endswith(".xul") else f"pref-{panel}.xul"
    return f"chrome://komodo/content/pref/{name}"


REGISTERED_URLS = set()  # register_panel's, not the snapshot's


def register_panel(entry, node, after=None):
    """A Preferences category of qtedit's own (Komodo IDE's, which the
    Edit snapshot lacks): entry is a tree entry like prefs_ui.json's
    ({"label", "id", "url"}), node the page. It goes after the top-level
    entry with the id `after`, else last. Registering again replaces it."""
    ui = load_ui()
    REGISTERED_URLS.add(entry["url"])
    tree = [e for e in ui["tree"] if e.get("id") != entry.get("id")]
    index = next((i + 1 for i, e in enumerate(tree) if e.get("id") == after), len(tree))
    tree.insert(index, entry)
    ui["tree"] = tree
    ui["panels"][entry["url"]] = node


def register_child_panel(entry, node, parent_ids, after=None, tree="tree"):
    """A page of qtedit's own under a tree entry (a pref overlay's
    <treechildren id="perlItemChildren">): below the first entry of
    `parent_ids` that exists, after its child `after` (else last).
    Registering again replaces it. Returns the parent's id, or None.
    tree="project_tree" puts it in the project preferences' tree
    (an overlay of project.xul)."""
    ui = load_ui()
    REGISTERED_URLS.add(entry["url"])
    ui["panels"][entry["url"]] = node

    def find(entries, wanted):
        for item in entries:
            if item.get("id") == wanted:
                return item
            found = find(item.get("children") or [], wanted)
            if found is not None:
                return found
        return None
    for parent_id in parent_ids:
        parent = find(ui.get(tree) or [], parent_id)
        if parent is None:
            continue
        children = [e for e in parent.get("children") or [] if e.get("id") != entry.get("id")]
        index = next((i + 1 for i, e in enumerate(children) if e.get("id") == after), len(children))
        children.insert(index, entry)
        parent["children"] = children
        return parent_id
    return None


def panel_script(url):
    """The PANEL_SCRIPTS class of a page: by its whole URL, else by its
    file name."""
    return PANEL_SCRIPTS.get(url) or PANEL_SCRIPTS.get(os.path.basename(url))


def add_overlay(owner, panel, node, before=None, after=None, parent=None):
    """Put `node` (a prefs_ui.json style {"tag", "attrs", "children"}
    tree) into a panel: before or after the element with that id, else
    last in `parent` (an id), else last in the panel's top box."""
    overlay = Overlay(owner, panel_url(panel), node, before, after, parent)
    _overlays.append(overlay)
    return overlay


def remove_overlays(owner):
    _overlays[:] = [o for o in _overlays if o.owner is not owner]


def overlay_prefs():
    return {pref for overlay in _overlays for pref in overlay.prefs()}


def _find_parent(node, element_id):
    """(parent, index) of the element with that id."""
    for index, child in enumerate(node.get("children", [])):
        if child.get("attrs", {}).get("id") == element_id:
            return node, index
        found = _find_parent(child, element_id)
        if found is not None:
            return found
    return None


def _find(node, element_id):
    if node.get("attrs", {}).get("id") == element_id:
        return node
    for child in node.get("children", []):
        found = _find(child, element_id)
        if found is not None:
            return found
    return None


def with_overlays(url, node):
    overlays = [o for o in _overlays if o.url == url]
    if not overlays:
        return node
    node = copy.deepcopy(node)
    for overlay in overlays:
        item = copy.deepcopy(overlay.node)
        anchor = overlay.before or overlay.after
        found = _find_parent(node, anchor) if anchor else None
        if found is not None:
            parent, index = found
            parent.setdefault("children", []).insert(index + (1 if overlay.after else 0), item)
            continue
        target = _find(node, overlay.parent) if overlay.parent else None
        if target is None:
            # The window's first box, where pref-*.xul put their groupboxes.
            target = node
            boxes = [c for c in node.get("children", []) if c.get("tag") in ("vbox", "box")]
            if len(boxes) == 1:
                target = boxes[0]
        target.setdefault("children", []).append(item)
    return node


_ui = None
_defaults = None


def transparent(widget):
    """A box that shows the dialog's background (qss: koTransparent)."""
    widget.setProperty("koTransparent", True)
    return widget


# Komodo IDE's ids of groupboxes that Edit's pages have without one
# (anchors of the IDE's overlays, the Shell scope's interpreter boxes):
# {panel: {caption: id}}.
IDE_GROUPBOX_IDS = {
    "python": {"Default Python Interpreter": "defaultPythonInterpreterGroupBox"},
    "python3": {"Default Python 3 Interpreter": "defaultPython3InterpreterGroupBox"},
    "environ": {"Environment": "environ-prefs-groupbox"},
}


def _add_ide_ids(ui):
    for panel, ids in IDE_GROUPBOX_IDS.items():
        node = ui["panels"].get(panel_url(panel))

        def visit(node, ids=ids):
            if node.get("tag") == "groupbox" and not node.get("attrs", {}).get("id"):
                for child in node.get("children", []):
                    if child.get("tag") == "caption" and child.get("attrs", {}).get("label") in ids:
                        node.setdefault("attrs", {})["id"] = ids[child["attrs"]["label"]]
            for child in node.get("children", []):
                visit(child)
        if node is not None:
            visit(node)


def load_ui():
    global _ui
    if _ui is None:
        with open(UI_PATH, encoding="utf-8") as f:
            _ui = json.load(f)
        _add_ide_ids(_ui)
    return _ui


def komodo_defaults():
    global _defaults
    if _defaults is None:
        with open(DEFAULTS_PATH, encoding="utf-8") as f:
            _defaults = json.load(f)
    return _defaults


def with_accesskey(text, accesskey):
    """Gecko's accesskey: the same-case letter first, then any case."""
    text = text.replace("&", "&&")
    if accesskey:
        index = text.find(accesskey)
        if index < 0:
            index = text.lower().find(accesskey.lower())
        if index >= 0:
            return text[:index] + "&" + text[index:]
    return text


def add_search_icon(edit):
    """<textbox type="search">: the .textbox-search-icons glyph."""
    css = komodo_stylesheet()
    search = css.rule(".textbox-search-icons")
    glyph = icons.css_glyph(css.value(".textbox-search-icons:before", "content", '"\\f002"'))
    edit.addAction(
        icons.glyph(glyph, 16, QColor(css.value(".textbox-search-icons:before", "color", "#ffffff")),
                    font_px=int(search.get("font-size", "14px").rstrip("px"))),
        QLineEdit.ActionPosition.TrailingPosition)


def node_text(node):
    """All text of a node and its descendants (for the panel filter)."""
    parts = []
    attrs = node.get("attrs", {})
    for key in ("label", "value"):
        if attrs.get(key) and node["tag"] not in ("textbox",):
            parts.append(attrs[key])
    if node.get("text"):
        parts.append(node["text"])
    for child in node.get("children", []):
        parts.append(node_text(child))
    return " ".join(p for p in parts if p)


def to_string(value):
    """A pref value as koPrefWindow compares it with widget data."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return ""
    return str(value)


def from_string(text, like):
    """Back to the pref's type (the type of its current/default value)."""
    if isinstance(like, bool):
        return text == "true"
    if isinstance(like, int):
        try:
            return int(text)
        except ValueError:
            return like
    if isinstance(like, float):
        try:
            return float(text)
        except ValueError:
            return like
    return text


def _pref_attribute(node):
    attrs = node.get("attrs", {})
    if attrs.get("prefattribute"):
        return attrs["prefattribute"]
    return {"menulist": "value", "textbox": "value", "listbox": "label",
            "radio": "checked", "radiogroup": "checked", "checkbox": "checked"}.get(node["tag"], "value")


def pref_ids(node):
    attrs = node.get("attrs", {})
    if attrs.get("prefstring"):
        return [attrs["prefstring"]]
    if attrs.get("prefstrings"):
        return attrs["prefstrings"].split(",")
    return [attrs.get("id", "")]


def _flex(node):
    return int(re.match(r"\d*", node.get("attrs", {}).get("flex", "")).group(0) or 0)


def _has_flex_child(node):
    return any(_flex(c) for c in node.get("children", [])
               if c.get("attrs", {}).get("hidden") != "true" and c.get("attrs", {}).get("collapsed") != "true")


class PrefBinding:
    """One pref-hooked widget: reads prefs into it, and its value back."""

    def __init__(self, node, widget, get, set_):
        self.node = node
        self.widget = widget
        self.ids = pref_ids(node)
        self.attribute = _pref_attribute(node)
        self._get = get  # () -> [str]
        self._set = set_  # ([str]) -> None

    @property
    def supported(self):
        extra = overlay_prefs()
        return any(i in SUPPORTED_PREFS or i in extra for i in self.ids)

    def load(self, prefs):
        self._set([to_string(prefs.get(i, komodo_defaults().get(i))) for i in self.ids])

    def changes(self, prefs):
        """{pref id: new typed value} for the prefs this widget changed."""
        values = self._get()
        if values is None:
            return {}
        result = {}
        for pref_id, text in zip(self.ids, values):
            current = prefs.get(pref_id, komodo_defaults().get(pref_id))
            if current is None and self.attribute == "checked":
                # A checkbox for a pref without a default: unset is false.
                current = False
            if to_string(current) != text:
                result[pref_id] = from_string(text, current if current is not None else "")
        return result


class PathList(QWidget):
    """widgets.xml listbox-patheditor: paths joined with os.pathsep."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.list = QListWidget()
        add = QPushButton("Add...")
        remove = QPushButton("Remove")
        add.clicked.connect(self._add)
        remove.clicked.connect(lambda: [self.list.takeItem(self.list.row(i))
                                        for i in self.list.selectedItems()])
        buttons = QVBoxLayout()
        buttons.addWidget(add)
        buttons.addWidget(remove)
        buttons.addStretch(1)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.list, 1)
        layout.addLayout(buttons)

    def _add(self):
        path = QFileDialog.getExistingDirectory(self, "Add Directory")
        if path:
            self.list.addItem(path)

    def value(self):
        return os.pathsep.join(self.list.item(i).text() for i in range(self.list.count()))

    def set_value(self, text):
        self.list.clear()
        self.list.addItems([p for p in text.split(os.pathsep) if p])


class Panel(QWidget):
    """One pref-*.xul, laid out. `bindings` lists its pref widgets and
    `elements` maps XUL ids to the Qt widgets (for PANEL_SCRIPTS)."""

    changed = Signal()
    _radio_maker = None  # in a radiogroup with other widgets: its radios

    def __init__(self, url, parent=None, context=None):
        super().__init__(parent)
        self.url = url
        # Where the dialog was opened from (koPrefWindow's prefInvokeType):
        # {"kind": "global" | "project" | "view", "view": the editor,
        #  "project": the Project, "window": the MainWindow}.
        self.context = context or {"kind": "global"}
        self.bindings = []
        self.elements = {}
        self._radio_groups = []
        self._buddies = []  # (QLabel, control id)
        self.prefs = None  # set by load()
        self.current_language = None  # the current view's, set by the dialog
        transparent(self)
        node = load_ui()["panels"].get(url)
        if node is not None:
            node = with_overlays(url, node)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        if node is None:
            layout.addWidget(QLabel("This panel is not available."))
            return
        self._build_children(node, layout, vertical=True)
        if not _has_flex_child(node):
            layout.addStretch(1)
        for label, control in self._buddies:
            if control in self.elements:
                label.setBuddy(self.elements[control])
            else:
                label.setText(label.text().replace("&&", "\0").replace("&", "").replace("\0", "&"))
        script = panel_script(url)
        self._script = script(self) if script else None

    # Layout -------------------------------------------------------------

    def _build_children(self, node, layout, vertical):
        for child in node.get("children", []):
            attrs = child.get("attrs", {})
            if attrs.get("hidden") == "true":
                continue
            if not self._shown_in_context(attrs):
                continue
            collapsed = attrs.get("collapsed") == "true"
            if collapsed and not attrs.get("id"):
                continue  # nothing a panel script could show again
            item = self._build(child)
            if item is None:
                continue
            if collapsed and isinstance(item, QWidget):
                item.setVisible(False)  # XUL collapsed: there, not shown
            flex = int(re.match(r"\d*", attrs.get("flex", "")).group(0) or 0)
            if isinstance(item, int):  # spacing
                layout.addSpacing(item) if item >= 0 else layout.addStretch(flex or 1)
                continue
            if flex and not vertical and isinstance(item, (Menulist, LanguageList)):
                # A flexed menulist in an hbox takes the free width.
                item.setSizePolicy(QSizePolicy.Policy.Expanding, item.sizePolicy().verticalPolicy())
            layout.addWidget(item, flex)
            align = node.get("attrs", {}).get("align")
            if not vertical and align == "center":
                layout.setAlignment(item, Qt.AlignmentFlag.AlignVCenter)

    _LOAD_CONTEXT_RULES = (("hideIfLoadContext", True), ("showUnlessLoadContext", True),
                           ("hideUnlessLoadContext", False), ("showIfLoadContext", False))

    def _shown_in_context(self, attrs):
        """koPrefWindow._handleLoadContextElements."""
        if "load-context-check" not in attrs.get("class", "").split():
            return True
        kind = self.context.get("kind", "global")
        for attr, hiding in self._LOAD_CONTEXT_RULES:
            if attr in attrs:
                doesnt_match = kind not in attrs[attr].split()
                return not (doesnt_match ^ hiding)
        return True

    def _box(self, node, vertical):
        widget = transparent(QWidget())
        layout = QVBoxLayout(widget) if vertical else QHBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)  # XUL boxes don't space their children
        attrs = node.get("attrs", {})
        at_end = attrs.get("pack") == "end" or (not vertical and attrs.get("align") == "right")
        if at_end and not _has_flex_child(node):
            layout.addStretch(1)  # pack="end" (Gecko also takes align="right" in an hbox)
        self._build_children(node, layout, vertical)
        if not at_end and not _has_flex_child(node):
            layout.addStretch(1)  # pack="start": a flexed box doesn't spread its children
        return widget

    def _build(self, node):
        tag = node["tag"]
        attrs = node.get("attrs", {})
        widget = None
        if tag in ("vbox", "window", "page"):
            widget = self._box(node, True)
        elif tag == "hbox":
            widget = self._box(node, False)
        elif tag == "groupbox":
            widget = self._groupbox(node)
        elif tag == "grid":
            widget = self._grid(node)
        elif tag == "caption":
            return None  # handled by _groupbox
        elif tag in ("label", "text"):
            text = attrs.get("value", node.get("text", ""))
            if attrs.get("control"):
                # The accesskey focuses the control (a QLabel buddy).
                widget = QLabel(with_accesskey(text, attrs.get("accesskey")))
                self._buddies.append((widget, attrs["control"]))
            else:
                widget = QLabel(text)
            widget.setTextFormat(Qt.TextFormat.PlainText)
        elif tag == "description":
            widget = QLabel(node.get("text", attrs.get("value", "")))
            widget.setTextFormat(Qt.TextFormat.PlainText)
            widget.setWordWrap(True)
            widget.setProperty("koDescription", True)
        elif tag == "separator":
            return 8 if "thin" not in attrs.get("class", "") else 2
        elif tag in ("spacer", "spring"):
            return -1 if attrs.get("flex") else 4
        elif tag == "checkbox":
            widget = self._checkbox(node)
        elif tag == "textbox":
            widget = self._textbox(node)
        elif tag == "menulist":
            widget = self._menulist(node)
        elif tag == "deck":
            widget = self._deck(node)
        elif tag == "tree":
            widget = self._tree(node)
        elif tag == "listbox":
            widget = self._listbox(node)
        elif tag == "langlist":
            widget = self._langlist(node)
        elif tag == "radiogroup":
            widget = self._radiogroup(node)
        elif tag == "radio" and self._radio_maker is not None:
            widget = self._radio_maker(node)
        elif tag == "button":
            widget = QPushButton(with_accesskey(attrs.get("label", ""), attrs.get("accesskey")))
            widget.setEnabled(False)  # its script isn't ported
            widget.setToolTip(NOT_SUPPORTED_TIP)
            # A XUL button keeps its natural width (a grid's flexed
            # columns don't squeeze it).
            widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        elif tag == "pathlist":
            widget = self._pathlist(node)
        elif tag == "EnvPrefs":
            widget = self._env_prefs(node)
        elif tag == "mappededitor":
            widget = self._mapped_editor(node)
        elif tag == "editkeybinding":
            widget = KeyBindingEditor()
        elif tag in ("image", "script", "columns", "column", "menupopup", "treecols"):
            return None
        else:
            # Komodo's own widgets (langlist, mappededitor, key binding
            # editor, ...): not ported yet.
            widget = QLabel(f"({tag}: not available in qtedit yet)")
            widget.setEnabled(False)
        if widget is None:
            return None
        if attrs.get("id"):
            self.elements[attrs["id"]] = widget
        if attrs.get("tooltiptext") and not widget.toolTip():
            widget.setToolTip(attrs["tooltiptext"])
        if attrs.get("disabled") == "true":
            widget.setEnabled(False)
        if isinstance(widget, QLabel) and attrs.get("width", "").isdigit():
            widget.setMinimumWidth(int(attrs["width"]))  # e.g. pref-ui.xul's width="100"
        if isinstance(widget, QLabel) and re.search(r"font-weight:\s*bold", attrs.get("style", "")):
            font = widget.font()
            font.setBold(True)
            widget.setFont(font)
        if attrs.get("style"):
            return self._styled(widget, attrs["style"])
        return widget

    _SIDES = ("top", "right", "bottom", "left")

    def _styled(self, widget, style):
        """The box-model part of an inline style="": padding-* and
        margin-* in px (what the panels use, e.g. margin-left: 27px)."""
        margin, padding = [0, 0, 0, 0], {}
        for declaration in style.split(";"):
            name, _, value = (part.strip() for part in declaration.partition(":"))
            match = re.fullmatch(r"(margin|padding)-(top|right|bottom|left)", name)
            number = re.fullmatch(r"(-?\d+)(px)?", value)
            if not match or not number:
                continue
            side = self._SIDES.index(match.group(2))
            if match.group(1) == "margin":
                margin[side] = int(number.group(1))
            else:
                padding[match.group(2)] = int(number.group(1))
        if padding:
            layout = widget.layout()
            if layout is not None and widget.property("koTransparent"):
                m = layout.contentsMargins()
                layout.setContentsMargins(m.left() + padding.get("left", 0), m.top() + padding.get("top", 0),
                                          m.right() + padding.get("right", 0),
                                          m.bottom() + padding.get("bottom", 0))
            else:
                widget.setStyleSheet(" ".join(f"padding-{side}: {px}px;" for side, px in padding.items()))
        if not any(margin):
            return widget
        wrapper = transparent(QWidget())
        layout = QVBoxLayout(wrapper)
        top, right, bottom, left = margin
        layout.setContentsMargins(left, top, right, bottom)
        layout.addWidget(widget)
        return wrapper

    def _groupbox(self, node):
        metrics = qss.groupbox_metrics(qss.rem_px())
        frame = transparent(QFrame())
        frame.setProperty("koGroupbox", True)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(*metrics["padding"])
        layout.setSpacing(0)
        caption = next((c for c in node.get("children", []) if c["tag"] == "caption"), None)
        if caption is not None:
            title = QLabel(caption.get("attrs", {}).get("label", ""))
            title.setProperty("koCaption", True)
            layout.addWidget(title)
        body = QFrame()
        body.setProperty("koGroupboxBody", True)
        vertical = node.get("attrs", {}).get("orient", "vertical") != "horizontal"
        body_layout = QVBoxLayout(body) if vertical else QHBoxLayout(body)
        body_layout.setContentsMargins(*metrics["body_padding"])
        body_layout.setSpacing(0)
        self._build_children(node, body_layout, vertical)
        if not _has_flex_child(node):
            body_layout.addStretch(1)
        layout.addWidget(body, 1)
        layout.addSpacing(metrics["body_margin_bottom"])
        return frame

    def _grid(self, node):
        widget = transparent(QWidget())
        grid = QGridLayout(widget)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(0)
        columns = next((c for c in node.get("children", []) if c["tag"] == "columns"), {"children": []})
        for col, column in enumerate(c for c in columns.get("children", []) if c["tag"] == "column"):
            if _flex(column):
                grid.setColumnStretch(col, _flex(column))
            width = re.search(r"min-width:\s*(\d+)px", column.get("attrs", {}).get("style", ""))
            if width:
                grid.setColumnMinimumWidth(col, int(width.group(1)))
        rows = next((c for c in node.get("children", []) if c["tag"] == "rows"), {"children": []})
        r = 0
        for row in rows.get("children", []):
            if row["tag"] == "separator":  # a row of its own, e.g. pref-association.xul
                spacing = self._build(row)
                if isinstance(spacing, int) and spacing > 0:
                    grid.setRowMinimumHeight(r, spacing)
                    r += 1
                continue
            if row["tag"] != "row":
                continue
            for col, cell in enumerate(row.get("children", [])):
                item = self._build(cell)
                if isinstance(item, QWidget):
                    if grid.columnStretch(col) and isinstance(item, (Menulist, LanguageList)):
                        # Grid cells stretch to their flexed column's width.
                        item.setSizePolicy(QSizePolicy.Policy.Expanding, item.sizePolicy().verticalPolicy())
                    if isinstance(item, QPushButton):
                        # XUL flex shares out only the space left over
                        # (QGridLayout's stretch shares all of it): the
                        # button's column keeps its natural width. (Not
                        # the button's minimum width: the skin's
                        # min-width replaces that when it's polished.)
                        item.ensurePolished()
                        grid.setColumnMinimumWidth(col, max(grid.columnMinimumWidth(col),
                                                            item.sizeHint().width()))
                    grid.addWidget(item, r, col)
            r += 1
        return widget

    # Pref widgets -------------------------------------------------------

    def _bind(self, node, widget, get, set_):
        if node.get("attrs", {}).get("pref") != "true":
            return
        binding = PrefBinding(node, widget, get, set_)
        self.bindings.append(binding)

    def _checkbox(self, node):
        attrs = node.get("attrs", {})
        box = WrappingCheckBox(with_accesskey(attrs.get("label", ""), attrs.get("accesskey")))
        invert = bool(attrs.get("invert"))
        box.toggled.connect(self.changed)

        def get():
            return [("false" if box.isChecked() else "true") if invert
                    else ("true" if box.isChecked() else "false")]

        def set_(values):
            on = values[0] == "true"
            box.setChecked(not on if invert else on)
        self._bind(node, box, get, set_)
        return box

    def _textbox(self, node):
        attrs = node.get("attrs", {})
        if attrs.get("multiline") == "true":
            edit = QPlainTextEdit()
            edit.textChanged.connect(self.changed)
            self._bind(node, edit, lambda: [edit.toPlainText()], lambda v: edit.setPlainText(",".join(v)))
            return edit
        edit = QLineEdit(attrs.get("value", ""))
        if attrs.get("type") == "number" or attrs.get("size"):
            width = int(attrs.get("size") or attrs.get("maxlength") or 6)
            edit.setMaximumWidth(edit.fontMetrics().horizontalAdvance("0") * (width + 2) + 12)
        edit.textChanged.connect(self.changed)
        if attrs.get("type") == "search":
            add_search_icon(edit)
        if attrs.get("readonly") == "true":
            edit.setReadOnly(True)
        self._bind(node, edit, lambda: [edit.text()], lambda v: edit.setText(",".join(v)))
        return edit

    def _menulist(self, node):
        attrs = node.get("attrs", {})
        popup = next((c for c in node.get("children", []) if c["tag"] == "menupopup"), {"children": []})
        if any(c["tag"] == "menu" for c in popup.get("children", [])):
            # pref-ui.xul's font lists: filled by the panel script
            combo = FontMenulist()
            combo.setEnabled(False)
            combo.setToolTip(NOT_SUPPORTED_TIP)
            if attrs.get("width", "").isdigit():
                combo.setFixedWidth(int(attrs["width"]))
            return combo
        combo = Menulist()
        combo.setEditable(attrs.get("editable") == "true")
        attribute = _pref_attribute(node)
        popup = next((c for c in node.get("children", []) if c["tag"] == "menupopup"), {"children": []})
        for item in popup.get("children", []):
            if item["tag"] != "menuitem":
                continue
            item_attrs = item.get("attrs", {})
            label = item_attrs.get("label", "")
            combo.addItem(label, item_attrs.get(attribute, label))
        if attrs.get("id") == "encodingDefault" and combo.count() == 0:
            # pref-intl.js: ko.widgets.getEncodingPopup.
            for encoding in file_encoding.ENCODINGS:
                if combo.findData(encoding.python_name) < 0:
                    combo.addItem(encoding.friendly_name, encoding.python_name)
        combo.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        combo.currentIndexChanged.connect(self.changed)
        multi = len(pref_ids(node)) > 1

        def get():
            if combo.isEditable() and combo.currentIndex() < 0:
                return [combo.currentText()]
            data = combo.currentData()
            if data is None:
                return None
            return data.split(",") if multi else [data]

        def set_(values):
            index = combo.findData(",".join(values))
            if index >= 0:
                combo.setCurrentIndex(index)
            elif combo.isEditable():
                combo.setEditText(",".join(values))
        self._bind(node, combo, get, set_)
        return combo

    def _deck(self, node):
        """A XUL deck: one child shown at a time, as tall as the tallest
        (QStackedWidget sizes like that too). Pages are found by id."""
        deck = transparent(QStackedWidget())
        deck.pages = {}
        for child in node.get("children", []):
            page = self._build(child)
            if isinstance(page, QWidget):
                # The page gets the deck's height; a vbox packs at its start.
                # (An alignment, not a stretch: that would make the deck
                # expanding, and the boxes around it with it.)
                if isinstance(page.layout(), QVBoxLayout):
                    page.layout().setAlignment(Qt.AlignmentFlag.AlignTop)
                deck.addWidget(page)
                if child.get("attrs", {}).get("id"):
                    deck.pages[child["attrs"]["id"]] = page
        return deck

    def _tree(self, node):
        """A pref-tree; it stays disabled unless a panel script fills it."""
        attrs = node.get("attrs", {})
        columns = []
        for treecols in (c for c in node.get("children", []) if c["tag"] == "treecols"):
            for col in treecols.get("children", []):
                col_attrs = col.get("attrs", {})
                if col["tag"] != "treecol" or col_attrs.get("hidden") == "true":
                    continue
                columns.append((col_attrs.get("label", ""), col_attrs.get("type") == "checkbox",
                                bool(col_attrs.get("flex"))))
        tree = PrefTree(columns, multiple=attrs.get("seltype") == "multiple")
        tree.setEnabled(False)
        tree.setToolTip(NOT_SUPPORTED_TIP)
        return tree

    def _listbox(self, node):
        """A listbox with a listhead: drawn like a tree (Komodo's skin
        styles both the same); disabled unless a panel script fills it."""
        columns = []
        for head in (c for c in node.get("children", []) if c["tag"] == "listhead"):
            for header in head.get("children", []):
                if header["tag"] == "listheader":
                    columns.append((header.get("attrs", {}).get("label", ""), False, True))
        tree = PrefTree(columns or [("", False, True)],
                        multiple=node.get("attrs", {}).get("seltype") == "multiple", listbox=True)
        tree.setEnabled(False)
        tree.setToolTip(NOT_SUPPORTED_TIP)
        return tree

    def _langlist(self, node):
        """widgets.xml#lang-list. Only the pref-bound ones work; the others
        are driven by panel scripts qtedit doesn't have."""
        attrs = node.get("attrs", {})
        split = lambda name: attrs[name].split(",") if attrs.get(name) else []
        langlist = LanguageList(split("default"), split("default-value"), attrs.get("prefix", ""),
                                prefs=get_global_prefs())
        langlist.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        langlist.valueChanged.connect(self.changed)
        if attrs.get("pref") != "true":
            langlist.setEnabled(False)
            langlist.setToolTip(NOT_SUPPORTED_TIP)
        self._bind(node, langlist, lambda: [langlist.value()] if langlist.value() else None,
                   lambda values: langlist.setValue(",".join(values)))
        return langlist

    def _radiogroup(self, node):
        attrs = node.get("attrs", {})
        widget = transparent(QWidget())
        horizontal = attrs.get("orient") == "horizontal"
        layout = QHBoxLayout(widget) if horizontal else QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        group = QButtonGroup(widget)
        self._radio_groups.append(group)
        attribute = _pref_attribute(node)
        radios = []

        def collect(parent):
            for child in parent.get("children", []):
                if child["tag"] == "radio":
                    radios.append(child)
                else:
                    collect(child)
        collect(node)
        values = []

        def make_radio(radio):
            radio_attrs = radio.get("attrs", {})
            button = QRadioButton(with_accesskey(radio_attrs.get("label", ""), radio_attrs.get("accesskey")))
            group.addButton(button, len(values))
            values.append(radio_attrs.get(attribute, radio_attrs.get("value", "")))
            if radio_attrs.get("id"):
                self.elements[radio_attrs["id"]] = button
            return button

        def rich(parent):
            return any(child["tag"] not in ("radio", "vbox", "hbox", "box") or rich(child)
                       for child in parent.get("children", []))
        if rich(node):
            # Other widgets among the radios (a path box after its radio):
            # the group's own layout, its radios made by _build.
            outer, self._radio_maker = self._radio_maker, make_radio
            try:
                self._build_children(node, layout, vertical=not horizontal)
            finally:
                self._radio_maker = outer
        else:
            for radio in radios:
                layout.addWidget(make_radio(radio))
            if horizontal:
                layout.addStretch(1)
        group.idToggled.connect(lambda _i, _on: self.changed.emit())

        def get():
            checked = group.checkedId()
            return None if checked < 0 else values[checked].split(",")

        def set_(pref_values):
            joined = ",".join(pref_values)
            if joined in values:
                group.button(values.index(joined)).setChecked(True)
        self._bind(node, widget, get, set_)
        return widget

    def _env_prefs(self, node):
        widget = EnvPrefs(node.get("attrs", {}).get("editable") == "true")
        widget.changed.connect(self.changed)
        # Unchanged, it keeps the stored text (set_value sorts it).
        self._bind(node, widget, lambda: [widget.value()] if widget.dirty else None,
                   lambda v: widget.set_value(",".join(v)))
        return widget

    def _mapped_editor(self, node):
        attrs = node.get("attrs", {})
        widget = MappedEditor(column1=attrs.get("column1"), column2=attrs.get("column2"),
                              local=attrs.get("local") == "true")
        widget.changed.connect(self.changed)
        self._bind(node, widget, lambda: [widget.value()] if widget.dirty else None,
                   lambda v: widget.set_value(",".join(v)))
        return widget

    def _pathlist(self, node):
        widget = PathList()
        widget.list.model().rowsInserted.connect(self.changed)
        widget.list.model().rowsRemoved.connect(self.changed)
        self._bind(node, widget, lambda: [widget.value()], lambda v: widget.set_value(",".join(v)))
        return widget

    # Loading and saving -------------------------------------------------

    def load(self, prefs):
        self.prefs = prefs
        for binding in self.bindings:
            binding.load(prefs)
            if not binding.supported:
                binding.widget.setEnabled(False)
                binding.widget.setToolTip(NOT_SUPPORTED_TIP)
        if self._script is not None:
            self._script.loaded()

    def ok(self):
        """OnPreferencePageOK: False keeps the dialog open."""
        if self._script is not None and hasattr(self._script, "ok"):
            return self._script.ok() is not False
        return True

    def applied(self):
        """After OK/Apply wrote the prefs: what the page does to the view
        (OnPreferencePageClosing)."""
        if self._script is not None and hasattr(self._script, "applied"):
            self._script.applied()

    def changes(self, prefs):
        result = {}
        for binding in self.bindings:
            if binding.supported:
                result.update(binding.changes(prefs))
        if self._script is not None and hasattr(self._script, "changes"):
            result.update(self._script.changes(prefs))
        return result


# Panel scripts --------------------------------------------------------


class EditorPanelScript(QObject):
    """pref-editor.xul updateDoNotAskWidgets: the reload/close choices
    only apply while changes on disk are detected."""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        check = panel.elements.get("checkDiskFile")
        if check is not None:
            check.toggled.connect(self.update)

    def loaded(self):
        self.update()

    def update(self):
        check = self.panel.elements.get("checkDiskFile")
        on = check is not None and check.isChecked() and check.isEnabled()
        for name in ("reload_changed_files", "close_deleted_files"):
            widget = self.panel.elements.get(name)
            binding = next((b for b in self.panel.bindings if b.widget is widget), None)
            if widget is not None and (binding is None or binding.supported):
                widget.setEnabled(on)


class FindPanelScript(QObject):
    """pref-find.xul pref_findSkipLargeFiles_doEnabling and
    pref_findHighlight_doEnabling: each box follows its checkbox."""

    DEPENDENTS = {"find-skipLargeFilesEnabled": "find-skipFileSizesLargerThan",
                  "find-highlightEnabled": "find-highlightTimeout"}

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        for name in self.DEPENDENTS:
            check = panel.elements.get(name)
            if check is not None:
                check.toggled.connect(self.update)

    def loaded(self):
        self.update()

    def update(self):
        for check_name, box_name in self.DEPENDENTS.items():
            check = self.panel.elements.get(check_name)
            box = self.panel.elements.get(box_name)
            binding = next((b for b in self.panel.bindings if b.widget is box), None)
            if check is not None and box is not None and (binding is None or binding.supported):
                box.setEnabled(check.isChecked())


class LanguagesPanelScript(QObject):
    """pref-languages.js with koLanguageStatusTreeView: every language
    (internal ones aside) with its primary status, filtered by name; OK
    saves languages/<name>/primary for each changed one."""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.tree = panel.elements.get("languageStatus")
        self.filter = panel.elements.get("languageStatus-filter-textbox")
        self._original = {}
        if self.tree is None:
            return
        self.tree.setEnabled(True)
        self.tree.setToolTip("")
        self.tree.toggled.connect(panel.changed)
        if self.filter is not None:
            self.filter.textChanged.connect(self.update_filter)

    def loaded(self):
        if self.tree is None:
            return
        primaries, others = language_hierarchy(self.panel.prefs)
        self.tree.clear()
        self._original = {}
        for name in sorted(primaries + others, key=str.lower):
            self._original[name] = name in primaries
            self.tree.add_row([name], checked=name in primaries)
        self.update_filter(self.filter.text() if self.filter is not None else "")

    def update_filter(self, text):
        text = text.lower()
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            item.setHidden(bool(text) and text not in item.text(1).lower())

    def changes(self, prefs):
        result = {}
        if self.tree is None:
            return result
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            name, on = item.text(1), self.tree.is_checked(item, 0)
            if on != self._original.get(name):
                result[f"languages/{name}/primary"] = on
        return result


def jshint_version_text(path):
    """pref-syntax-checking.js's version note for a custom jshint.js."""
    if not path:
        return ""
    try:
        with open(path, "rb") as f:
            head = f.read(512).decode("latin-1")
    except FileNotFoundError:
        return "No such file"
    except OSError as exc:
        return f"Trying to get version: {exc}"
    m = (re.search(r"(?:^|\n)\s*//\s*(\d\d\d\d-\d\d-\d\d)", head)
         or re.search(r"(?:^|\n)\s*(?://|/\*)[\s!]*([\d.]+)", head))
    return f"Selected Version: {m.group(1) if m else 'Unknown'}"


class SyntaxCheckingPanelScript(QObject):
    """pref-syntax-checking.js: the language list (on the current view's
    language) picks the deck page: the language's own, or that of the
    language it maps to, else "Check syntax for X" when Komodo has a
    linter for it, else "Komodo does no syntax-checking on X documents".
    The background checking options follow editUseLinting
    (pref_lint_doEnabling). The generic page's checkbox is the
    genericLinter:<language> pref; it stays disabled for the languages
    Komodo checks and qtedit doesn't (linters.py), as do the options of
    the linters qtedit doesn't run (SUPPORTED_PREFS)."""

    MAPPED_NAMES = {"HTML5": "HTML", "Node.js": "JavaScript", "AngularJS": "HTML", "JSX": "JavaScript"}

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.langlist = panel.elements.get("languageList")
        self.deck = panel.elements.get("docSyntaxCheckByLang")
        if self.langlist is not None:
            self.langlist.setEnabled(True)
            self.langlist.setToolTip("")
            self.langlist.valueChanged.connect(self.show_language)
        self._generic_language = None
        use = panel.elements.get("editUseLinting")
        if use is not None:
            use.toggled.connect(self.update_enabling)
        e = panel.elements
        if e.get("lintWithJSHint") is not None:
            e["lintWithJSHint"].toggled.connect(self.update_jshint)
        if isinstance(e.get("jshint_linter_specific"), QLineEdit):
            e["jshint_linter_specific"].textChanged.connect(self.jshint_linter_changed)

    def loaded(self):
        self.hook_browse_buttons()
        self.update_jshint()
        self.jshint_version()
        language = self.panel.current_language
        if self.langlist is not None and language:
            self.langlist.setValue(language)
        self.show_language(self.langlist.value() if self.langlist is not None else language)
        self.update_enabling()

    def update_enabling(self):
        use = self.panel.elements.get("editUseLinting")
        on = use is not None and use.isChecked()
        for name in ("lintDelay", "lintEOLs", "lintClearOnTextChange"):
            widget = self.panel.elements.get(name)
            binding = next((b for b in self.panel.bindings if b.widget is widget), None)
            if widget is not None and (binding is None or binding.supported):
                widget.setEnabled(on)

    def html_setup(self, language):
        """htmlSetup / htmlSetupFinish: the Perl checkers are enabled when
        perl has their module; html5lib is for HTML5, they for HTML."""
        from qtedit import html_lint
        e = self.panel.elements
        prefs = self.panel.prefs or get_global_prefs()
        for pref, (_wrapper, module) in html_lint.PERL_HTML_LINTERS.items():
            check = e.get(pref)
            if check is not None:
                have = html_lint.perl_has_module(prefs, module)
                check.setEnabled(have)
                check.setToolTip("" if have else f"Perl's {module} module is not installed")
        for box_id, hidden in (("lint_html5lib_groupbox", language == "HTML"),
                               ("lint_html_perl_html_tidy_groupbox", language == "HTML5"),
                               ("lint_html_perl_html_lint_groupbox", language == "HTML5")):
            if e.get(box_id) is not None:
                e[box_id].setVisible(not hidden)

    def update_jshint(self, *_args):
        """doWarningEnabling for lintWithJSHint: its options follow it."""
        e = self.panel.elements
        check, box = e.get("lintWithJSHint"), e.get("jshintPrefsVbox")
        if check is not None and box is not None:
            box.setVisible(check.isChecked())
        if check is not None and e.get("jshintOptions") is not None:
            e["jshintOptions"].setEnabled(check.isChecked())

    def jshint_linter_changed(self, text):
        """handleChangedJSLinter: a path picks the custom jshint.js."""
        e = self.panel.elements
        radio = e.get("jshint_specific_linter" if text else "jshint_default_linter")
        if radio is not None:
            radio.setChecked(True)
        self.jshint_version()

    def jshint_version(self):
        """updateJSLinter_selectedVersionField: the custom jshint.js's
        version, from its first 512 bytes."""
        e = self.panel.elements
        edit, label = e.get("jshint_linter_specific"), e.get("jshint_linter_specific_version")
        if not isinstance(edit, QLineEdit) or not isinstance(label, QLabel):
            return
        label.setText(jshint_version_text(edit.text()))

    def hook_browse_buttons(self):
        """The Browse buttons (loadPylintRcfile, browseForESLinter,
        loadTidyConfigFile, ...): a file picker for the text box next to
        them, when qtedit uses that box's pref."""
        if self.deck is None:
            return
        boxes = {b.widget: b for b in self.panel.bindings
                 if isinstance(b.widget, QLineEdit) and b.supported}
        for layout in self.deck.findChildren(QLayout):
            items = [layout.itemAt(i).widget() for i in range(layout.count())]
            edits = [w for w in items if w in boxes]
            if len(edits) != 1:
                continue
            for button in items:
                if (isinstance(button, QPushButton) and not button.isEnabled()
                        and button.toolTip() == NOT_SUPPORTED_TIP):
                    button.setEnabled(True)
                    button.setToolTip("")
                    button.clicked.connect(lambda _=False, edit=edits[0]: self.browse_into(edit))

    def browse_into(self, edit):
        """ko.filepicker.browseForFile from the box's current directory."""
        current = edit.text()
        start = os.path.dirname(current) if current else ""
        path, _ = QFileDialog.getOpenFileName(self.panel, "Browse", start)
        if path:
            edit.setText(path)

    def tool_setup(self, check_id, failure_id, tool, message):
        """CoffeeScriptInfo / TypeScriptInfo.updateUI: the checkbox is
        unchecked and disabled, with the failure note, when the tool
        isn't on PATH."""
        from qtedit import linters
        check = self.panel.elements.get(check_id)
        if check is None:
            return
        have = bool(linters._which(tool, self.panel.prefs)) if self.panel.prefs else False
        failure = self.panel.elements.get(failure_id)
        if not have:
            check.setChecked(False)
            check.setEnabled(False)
        if failure is not None:
            failure.setVisible(not have)
            if not have and hasattr(failure, "setText"):
                failure.setText(message)

    def typescript_setup(self):
        self.tool_setup("lint_typescript", "lint_typescript_failure", "tslint",
                        "Can't find tslint, update the PATH to include it, and restart Komodo")
        check = self.panel.elements.get("lint_typescript")
        box = self.panel.elements.get("tslintPrefsVbox")
        if check is not None and box is not None:
            if not hasattr(check, "_ko_ts_hooked"):
                check._ko_ts_hooked = True
                check.toggled.connect(lambda on: box.setVisible(on))
            box.setVisible(check.isChecked())

    def perl_setup(self):
        """perlInfo.setPerlCriticSection: the level and its rcfile only
        with Perl::Critic and criticism installed."""
        from qtedit import linters
        e = self.panel.elements
        prefs = self.panel.prefs
        perl = linters._executable(prefs, "perlDefaultInterpreter", "perl") if prefs else None
        have = bool(perl) and linters.perl_critic_status(perl)[0]
        for name in ("perl_lintOptions_perlCriticBox_label", "perl_lintOption_perlCriticLevel"):
            widget = e.get(name)
            if widget is not None:
                widget.setEnabled(have)
        note = e.get("perl_lintOption_perlCriticEnableNote")
        if note is not None:
            note.setVisible(not have)
        level = e.get("perl_lintOption_perlCriticLevel")
        box = e.get("perlcritic_vbox_rcfile")
        if box is not None:
            def update(*_args):
                value = level.currentData() if hasattr(level, "currentData") else None
                box.setVisible(have and value not in (None, "off"))
            if level is not None and not hasattr(level, "_ko_critic_hooked"):
                level._ko_critic_hooked = True
                level.currentIndexChanged.connect(update)
            update()

    # pythonInfo's pylintStatusByExecutable and friends: (exe, module) -> bool.
    _module_status = {}

    def _have_module(self, exe, modules):
        from qtedit import linters
        for module in modules:
            key = (exe, module)
            if key not in self._module_status:
                try:
                    code = linters._run([exe, "-c", f"import {module}"])[0]
                except linters.LintError:
                    code = 1
                self._module_status[key] = code == 0
            if self._module_status[key]:
                return True
        return False

    def python_setup(self, language):
        """python_setup / python3_setup with pythonInfo.updateUI: a linter
        the interpreter lacks is unchecked and disabled, with the failure
        note; the rcfile boxes show while their linter is on."""
        from qtedit import linters
        e = self.panel.elements
        s3 = "3" if language == "Python3" else ""
        lc = "python3" if s3 else "python"
        exe = linters.PythonLinter(language).interpreter(self.panel.prefs) if self.panel.prefs else None
        for linter, modules in (("pylint", ["pylint"]), ("pep8", ["pep8", "pycodestyle"]),
                                ("pyflakes", ["pyflakes"])):
            check = e.get(f"lint_{lc}_with_{linter}{s3}")
            failure = e.get(f"{linter}{s3}_failure")
            if check is None:
                continue
            have = bool(exe) and self._have_module(exe, modules)
            if not hasattr(check, "_ko_toggle_hooked"):
                check._ko_toggle_hooked = True
                box = e.get(f"{linter}{s3}_checking_vbox_rcfile")
                if box is not None:
                    check.toggled.connect(box.setVisible)
            if have:
                check.setEnabled(True)
                check.setToolTip("")
            else:
                check.setChecked(False)
                check.setEnabled(False)
            if failure is not None:
                failure.setVisible(bool(exe) and not have)
                if exe and not have:
                    failure.setText(f"The current {language} instance,\n{exe},\n"
                                    f"doesn't have {linter} installed.")
            box = e.get(f"{linter}{s3}_checking_vbox_rcfile")
            if box is not None:
                box.setVisible(check.isChecked())
        pychecker = e.get(f"lint_{lc}_with_pychecker{s3}")
        for name in (f"pychecker{s3}_info_vbox", f"pychecker{s3}_dangerous"):
            widget = e.get(name)
            if widget is not None and pychecker is not None:
                widget.setVisible(pychecker.isChecked())

    def show_language(self, language):
        """showLanguageNamePanel."""
        if self.deck is None:
            return
        pages = self.deck.pages
        if language in ("Python", "Python3"):
            self.python_setup(language)
        elif language == "CoffeeScript":
            self.tool_setup("lint_coffee_script", "lint_coffee_failure", "coffee",
                            "Can't find CoffeeScript, update the PATH to include it, and restart Komodo")
        elif language == "TypeScript":
            self.typescript_setup()
        elif language == "Perl":
            self.perl_setup()
        elif language in ("HTML", "HTML5"):
            self.html_setup(language)
        for name in (language, self.MAPPED_NAMES.get(language)):
            if name and f"langSyntaxCheck-{name}" in pages:
                self.deck.setCurrentWidget(pages[f"langSyntaxCheck-{name}"])
                return
        self._generic_language = None
        if language and language in linter_languages():
            page = pages.get("langSyntaxCheckFallback_GenericLinter")
            check = self.panel.elements.get("generic_linter_for_current_language")
            if check is not None:
                from qtedit import linters
                supported = linters.linter_for(language) is not None
                self._generic_language = language if supported else None
                check.setText(f"Check syntax for {language}")
                check.setEnabled(supported)
                check.setToolTip("" if supported else NOT_SUPPORTED_TIP)
                prefs = self.panel.prefs
                value = prefs.get(f"genericLinter:{language}") if prefs else None
                check.setChecked(True if value is None else bool(value))
        else:
            page = pages.get("langSyntaxCheckFallback_NoLinter")
            if page is not None:
                label = page.findChild(QLabel)
                if label is not None:
                    label.setText(f"Komodo does no syntax-checking on {language or '<unknown>'} documents")
        if page is not None:
            self.deck.setCurrentWidget(page)

    def changes(self, prefs):
        """OnPreferencePageOK: the generic page's checkbox."""
        check = self.panel.elements.get("generic_linter_for_current_language")
        language = self._generic_language
        if (check is None or language is None or self.deck is None
                or self.deck.currentWidget() is not self.deck.pages.get(
                    "langSyntaxCheckFallback_GenericLinter")):
            return {}
        name = f"genericLinter:{language}"
        value = prefs.get(name)
        if (True if value is None else bool(value)) == check.isChecked():
            return {}
        return {name: check.isChecked()}


class CodeIntelPanelScript(QObject):
    """pref-codeintel.js with koCatalogsTree: the API catalogs, checked
    when selected; Add copies .cix files into the user's catalogs, Remove
    deletes the user's own. Catalogs for languages codeintel3 doesn't
    complete are shown disabled."""

    UNSUPPORTED_TIP = "qtedit's code intelligence covers Python only"
    _KEYS = {1: "name", 2: "lang", 3: "description"}

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.tree = panel.elements.get("catalogs")
        self.add_button = panel.elements.get("add-catalog")
        self.remove_button = panel.elements.get("remove-catalog")
        self._changed = False
        self._sort = (None, False)
        if self.tree is None:
            return
        self.tree.setEnabled(True)
        self.tree.setToolTip("")
        em = QFontInfo(self.tree.font()).pixelSize()
        for column in (1, 2):  # style="width: 7em;"
            self.tree.header().resizeSection(column, 7 * em)
        self.tree.toggled.connect(self._toggled)
        self.tree.header().setSectionsClickable(True)
        self.tree.header().sectionClicked.connect(self.cycle_header)
        self.tree.itemSelectionChanged.connect(self.update_ui)
        if self.add_button is not None:
            self.add_button.setEnabled(True)
            self.add_button.setToolTip("")
            self.add_button.clicked.connect(self.add_catalog)
        if self.remove_button is not None:
            self.remove_button.setToolTip("")
            self.remove_button.clicked.connect(self.remove_catalog)

    def _toggled(self):
        self._changed = True
        self.panel.changed.emit()

    def loaded(self):
        if self.tree is None:
            return
        self._selections = catalogs.selections(self.panel.prefs)
        self._reload()

    def _rows(self):
        return [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]

    def _reload(self, select_paths=()):
        """koCatalogsTree._reload: (lang, name) order unless sorted."""
        checked = {item.data(1, Qt.ItemDataRole.UserRole)["selection"]: self.tree.is_checked(item, 0)
                   for item in self._rows()}
        rows = catalogs.available_catalogs()
        key, reverse = self._sort
        if key is None:
            rows.sort(key=lambda r: (r["lang"], r["name"].lower()))
        else:
            rows.sort(key=lambda r: (r[key] or "").lower(), reverse=reverse)
        self.tree.clear()
        for row in rows:
            on = checked.get(row["selection"], row["selection"] in self._selections)
            if row["cix_path"] in select_paths:
                on = True
                self._changed = True
            item = self.tree.add_row([row["name"], row["lang"], row["description"]], checked=on)
            item.setData(1, Qt.ItemDataRole.UserRole, row)
            item.setToolTip(3, row["description"])
            item.setIcon(2, file_icon(row["lang"]))  # getCellProperties: Language<lang>
            if row["lang"] not in catalogs.SUPPORTED_LANGS:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                for column in range(self.tree.columnCount()):
                    item.setToolTip(column, self.UNSUPPORTED_TIP)
            if row["cix_path"] in select_paths:
                item.setSelected(True)
        self.update_ui()

    def cycle_header(self, column):
        key = self._KEYS.get(column)
        if key is None:
            return
        old_key, reverse = self._sort
        self._sort = (key, not reverse if key == old_key else False)
        self._reload()

    def update_ui(self):
        """PrefCodeIntel_UpdateCatalogsUI."""
        if self.remove_button is None:
            return
        selected = self.tree.selectedItems()
        self.remove_button.setEnabled(bool(selected) and all(
            catalogs.is_removable(item.data(1, Qt.ItemDataRole.UserRole)["cix_path"]) for item in selected))

    def add_catalog(self):
        paths, _ = QFileDialog.getOpenFileNames(self.panel, "Add API Catalog", "",
                                                "Code Intelligence XML (*.cix);;All (*)")
        if not paths:
            return
        added, errors = catalogs.add_catalogs(paths)
        if errors:
            QMessageBox.warning(self.panel, "Code Intelligence", "\n".join(errors))
        self.tree.clearSelection()
        self._reload(select_paths=set(added))
        catalogs.notify_changed()
        self.panel.changed.emit()
        self.tree.setFocus()

    def remove_catalog(self):
        answer = QMessageBox.question(self.panel, "Komodo", "Are you sure you want to remove this catalog?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        paths = [item.data(1, Qt.ItemDataRole.UserRole)["cix_path"] for item in self.tree.selectedItems()]
        _removed, errors = catalogs.remove_catalogs(paths)
        if errors:
            QMessageBox.warning(self.panel, "Code Intelligence", "\n".join(errors))
        self._reload()
        catalogs.notify_changed()

    def changes(self, prefs):
        """koCatalogsTree.save: only when something was toggled."""
        if self.tree is None or not self._changed:
            return {}
        names = [item.data(1, Qt.ItemDataRole.UserRole)["selection"]
                 for item in self._rows() if self.tree.is_checked(item, 0)]
        value = catalogs.selection_string(names)
        return {} if value == prefs.get(catalogs.PREF, "[]") else {catalogs.PREF: value}


class AssociationPanelScript(QObject):
    """pref-association.js: every file association (factory ones with the
    user's diffs), its language editable; new ones added by pattern. OK
    saves the diff against the factory set as fileAssociationDiffs."""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        e = panel.elements
        self.list = e.get("associationList")
        self.language = e.get("languageList")
        self.remove_button = e.get("removeButton")
        self.pattern = e.get("addPatternTextfield")
        self.add_language = e.get("addLanguageList")
        self.add_button = e.get("addButton")
        self._modified = False
        if None in (self.list, self.language, self.remove_button, self.pattern,
                    self.add_language, self.add_button):
            return
        for widget in (self.list, self.language, self.remove_button, self.add_language):
            widget.setEnabled(True)
            widget.setToolTip("")
        self.list.currentItemChanged.connect(lambda *_: self.select_association())
        self.language.valueChanged.connect(self.update_association)
        self.remove_button.clicked.connect(self.remove_association)
        self.add_button.setToolTip("")
        self.add_button.clicked.connect(self.add_association)
        self.pattern.textChanged.connect(self.update_button_states)
        delete = QShortcut(QKeySequence(Qt.Key.Key_Delete), self.list)  # key_ass_delete
        delete.setContext(Qt.ShortcutContext.WidgetShortcut)
        delete.activated.connect(self.remove_association)
        self.update_button_states()

    def _rows(self):
        return [self.list.topLevelItem(i) for i in range(self.list.topLevelItemCount())]

    def _pairs(self):
        return [(item.text(0), item.data(0, Qt.ItemDataRole.UserRole)) for item in self._rows()]

    def _add_row(self, pattern, language):
        item = self.list.add_row([pattern])
        item.setData(0, Qt.ItemDataRole.UserRole, language)
        return item

    def loaded(self):
        if self.list is None:
            return
        self.list.clear()
        for pattern, language in file_associations.associations(self.panel.prefs):
            self._add_row(pattern, language)
        self._modified = False
        first = self.add_language.popup_labels()
        if first and not self.add_language.value():
            self.add_language.setValue(first[0][0])
        if self.list.topLevelItemCount():
            self.list.setCurrentItem(self.list.topLevelItem(0))

    def select_association(self):
        item = self.list.currentItem()
        if item is not None:
            self.language.setValue(item.data(0, Qt.ItemDataRole.UserRole))

    def update_association(self, language):
        item = self.list.currentItem()
        if item is not None and language and item.data(0, Qt.ItemDataRole.UserRole) != language:
            item.setData(0, Qt.ItemDataRole.UserRole, language)
            self._modified = True
            self.panel.changed.emit()

    def remove_association(self):
        item = self.list.currentItem()
        if item is None:
            return
        index = self.list.indexOfTopLevelItem(item)
        self.list.takeTopLevelItem(index)
        if self.list.topLevelItemCount():
            self.list.setCurrentItem(self.list.topLevelItem(min(index, self.list.topLevelItemCount() - 1)))
        self._modified = True
        self.panel.changed.emit()
        self.update_button_states()

    def update_button_states(self):
        pattern = self.pattern.text().strip()
        self.add_button.setEnabled(bool(pattern) and pattern not in (p for p, _l in self._pairs()))

    def add_association(self):
        pattern = self.pattern.text()
        language = self.add_language.value()
        if not pattern or not language:
            return
        item = self._add_row(pattern, language)
        self.list.scrollToItem(item)
        self.list.setCurrentItem(item)
        self.pattern.clear()
        self.pattern.setFocus()
        self._modified = True
        self.panel.changed.emit()
        self.update_button_states()

    def ok(self):
        """A typed pattern that wasn't added and isn't known yet: ask."""
        pattern = self.pattern.text() if self.pattern is not None else ""
        if not pattern or file_associations.suggest_language_for_file(pattern.replace("*", "sample")):
            return True
        box = QMessageBox(QMessageBox.Icon.Question, "Unadded New File Association",
                          f"Would you like to add an association for {pattern} and language "
                          f"{self.add_language.value()}?", parent=self.panel)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
                               | QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Yes)
        answer = box.exec()
        if answer == QMessageBox.StandardButton.Yes:
            self.add_association()
        elif answer == QMessageBox.StandardButton.Cancel:
            return False
        return True

    def changes(self, prefs):
        if self.list is None or not self._modified:
            return {}
        value = file_associations.create_pref_string(self._pairs())
        current = prefs.get(file_associations.DIFFS_PREF, "") or "[]"
        if file_associations.parse_diffs(value) == file_associations.parse_diffs(current):
            return {}
        return {file_associations.DIFFS_PREF: value}


class AppearancePanelScript(QObject):
    """pref-ui.js: the color scheme lists (in each scheme's colors, dark
    ones first, Komodo's before the user's); "Use the same color scheme
    for everything" shows the interface scheme in the widget and editor
    lists and turns them off. The font lists show the effective family
    of editor-font and interface-font and OK saves the chosen ones; font
    and size are off while the color scheme decides. Saving applies the
    interface prefs (skin/interface.py)."""

    SCHEME_IDS = ("interface-scheme", "widget-scheme", "editor-scheme")
    LINKED_IDS = ("widget-scheme", "editor-scheme")
    # (defer checkbox, font list, the widgets it turns off) per group
    FONT_GROUPS = (
        ("editor-font-defer", "editor-font", ("editor-font-size", "editor-line-spacing")),
        ("interface-font-defer", "interface-font", ("interface-font-size",)),
    )

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        e = panel.elements
        for scheme_id in self.SCHEME_IDS:
            combo = e.get(scheme_id)
            if combo is not None and not combo.count():
                schemes.fill_combo(combo)
        self.groups = []
        for defer_id, font_id, other_ids in self.FONT_GROUPS:
            widgets = [e.get(i) for i in (defer_id, font_id) + other_ids]
            if None in widgets:
                continue
            defer, font = widgets[:2]
            font.setToolTip("")
            font.fontChosen.connect(lambda _f: panel.changed.emit())
            defer.toggled.connect(self.update_font_state)
            self.groups.append((font_id, defer, font, widgets[2:]))
        self.link = e.get("link-schemes")
        self.interface = e.get("interface-scheme")
        if self.link is not None and self.interface is not None:
            # The user's commands only, not loading the prefs.
            self.link.clicked.connect(lambda _checked: self.update_links())
            self.interface.activated.connect(lambda _i: self.update_links())
        self.native_borders = e.get("ui.hide.chrome")
        self.window_button_prefs = e.get("windowButtonPrefs")
        if self.native_borders is not None and self.window_button_prefs is not None:
            self.native_borders.toggled.connect(lambda _c: self.update_window_buttons())

    def update_window_buttons(self):
        """The .ui-hide-chrome command handler: the window button prefs
        only without native borders."""
        self.window_button_prefs.setVisible(not self.native_borders.isChecked())

    def loaded(self):
        for font_id, _defer, font, _others in self.groups:
            font.setValue(effective_font(self.panel.prefs.get(font_id, "")))
        self.update_font_state()
        if self.link is not None and self.interface is not None:
            # pref-ui.js's onload only turns the linked lists off.
            self.update_links(copy_scheme=False)
        if self.native_borders is not None and self.window_button_prefs is not None:
            self.update_window_buttons()

    def update_font_state(self):
        for _font_id, defer, font, others in self.groups:
            on = defer.isEnabled() and not defer.isChecked()
            for widget in (font,) + tuple(others):
                widget.setEnabled(on)

    def update_links(self, copy_scheme=True):
        """The link-schemes and interface-scheme command handlers."""
        linked = self.link.isChecked()
        name = self.interface.currentData()
        for scheme_id in self.LINKED_IDS:
            combo = self.panel.elements.get(scheme_id)
            if combo is None:
                continue
            if linked and name and copy_scheme:
                index = combo.findData(name)
                if index >= 0:
                    combo.setCurrentIndex(index)
            combo.setEnabled(not linked)

    def changes(self, prefs):
        """OnPreferencePageOK: editor-font and interface-font become the
        shown families."""
        result = {}
        for font_id, _defer, font, _others in self.groups:
            family = font.value()
            if family and family != effective_font(prefs.get(font_id, "")):
                result[font_id] = family
        return result


class ColorSchemePanelScript(QObject):
    """pref-alllangfonts.js: "Open Color Scheme Editor" closes the
    preferences (asking to save them when other panels were opened) and
    opens the editor."""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        button = panel.elements.get("openEditor")
        if button is not None:
            button.setEnabled(True)
            button.setToolTip("")
            button.clicked.connect(self.open_editor)

    def loaded(self):
        pass

    def open_editor(self):
        from qtedit import dialogs, scheme_editor
        window = self.panel.window()
        opened = getattr(window, "_panels", {})
        if len(opened) > 1:
            answer = dialogs.yes_no_cancel(
                get_global_prefs(), "This will close the preferences window. Do you want to save your preferences?",
                parent=window)
            if answer == "Cancel":
                return
            if answer == "Yes" and not window.apply():
                return
        parent = window.parentWidget()
        if window is not self.panel:
            window.reject()
        scheme_editor.show(parent)


class EnvironPanelScript(QObject):
    """pref-environ.js: the startup environment, read-only; a
    double-click copies a variable into the user's overrides."""

    def __init__(self, panel):
        super().__init__(panel)
        system = panel.elements.get("env-sys")
        if system is not None:
            system.uservars = panel.elements.get("user-env-prefs")
            system.set_value(startup_environment_text())

    def loaded(self):
        pass


class KeysPanelScript(QObject):
    """pref-keys.js: the keybinding schemes, the filterable command list
    and the key editor. System schemes are read-only: the first edit asks
    for a new scheme based on the shown one (newConfiguration). OK saves
    the edited schemes and makes the shown one keybinding-scheme. (Vi
    emulation isn't supported.)"""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        e = panel.elements
        self.configs = e.get("configurations")
        self.new_button = e.get("newConfiguration")
        self.delete_button = e.get("deleteConfiguration")
        self.filter = e.get("commands-filter-textbox")
        self.deck = e.get("deck")
        self.tree = e.get("keybinding-tree")
        self.editor = e.get("keybinding")
        self.name = None
        self.edited = {}  # scheme name -> Bindings, as shown
        self.dirty = set()  # names of the ones OK saves
        if None in (self.configs, self.new_button, self.delete_button, self.filter,
                    self.deck, self.tree, self.editor):
            self.configs = None
            return
        for widget in (self.tree, self.new_button):
            widget.setEnabled(True)
            widget.setToolTip("")
        self.tree.setToolTip("Select a Command")
        self.tree.setHeaderHidden(True)
        # The panel overflows in Komodo, so the flexed deck is held at its
        # min-height: 100px.
        self.tree.body_height_hint = 100
        self.tree.setMinimumHeight(100)
        for button in self.new_button.parent().findChildren(QPushButton):
            if not button.text():  # .packages-icon: no add-ons in qtedit
                button.setIcon(icons.icon("download"))
        self.delete_button.setToolTip("")
        self.configs.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.editor.ensure_writeable = self.ensure_writeable
        self.editor.edited.connect(self._edited)
        self.editor.commandChosen.connect(self.select_command)
        self.configs.activated.connect(lambda _i: self.switch(self.configs.currentData()))
        self.new_button.clicked.connect(self.new_configuration)
        self.delete_button.clicked.connect(self.delete_configuration)
        self.filter.textChanged.connect(lambda _t: self.update_command_list())
        self.tree.currentItemChanged.connect(lambda item, _prev: self.select_key(item))

    def loaded(self):
        if self.configs is None:
            return
        if self.name is None:
            self.name = self.panel.prefs.get(keybindings.PREF, "Default")
        self.edited.clear()
        self.dirty.clear()
        self.update_config_menu()
        self.switch(self.name)
        self.update_command_list()

    def bindings(self, name):
        if name not in self.edited:
            self.edited[name] = keybindings.load(name)
        return self.edited[name]

    def names(self):
        return sorted(set(keybindings.scheme_names()) | set(self.edited))

    def writeable(self, name):
        return keybindings.is_writeable(name) or (name in self.edited and name not in keybindings.scheme_names())

    def update_config_menu(self):
        """updateConfigMenu: system schemes in bold."""
        self.configs.blockSignals(True)
        self.configs.clear()
        for name in self.names():
            self.configs.addItem(name, name)
            if not self.writeable(name):
                font = self.configs.font()
                font.setBold(True)
                self.configs.setItemData(self.configs.count() - 1, font, Qt.ItemDataRole.FontRole)
        self.configs.blockSignals(False)

    def switch(self, name):
        """switchConfig."""
        if name not in self.names():
            name = "Default"
        self.name = name
        self.configs.setCurrentIndex(max(0, self.configs.findData(name)))
        self.delete_button.setEnabled(self.writeable(name))
        self.editor.bindings = self.bindings(name)
        self.editor.update_current_key()
        self.editor.update_used_bys()
        self.panel.changed.emit()

    def update_command_list(self):
        """updateCommandList: every command with a desc that has all the
        filter's words."""
        words = self.filter.text().lower().split(" ")
        selected = self.editor.command
        self.tree.blockSignals(True)
        self.tree.clear()
        for desc, command in keybindings.command_items():
            if all(w in desc.lower() for w in words):
                item = self.tree.add_row([desc])
                item.setData(0, Qt.ItemDataRole.UserRole, command)
                if command == selected:
                    self.tree.setCurrentItem(item)
        self.tree.blockSignals(False)
        self.deck.setCurrentIndex(1 if self.tree.topLevelItemCount() else 0)

    def select_key(self, item):
        if item is not None:
            self.editor.set_command(item.data(0, Qt.ItemDataRole.UserRole))

    def select_command(self, command):
        """selectCommandFromSelectedUseBy."""
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            if item.data(0, Qt.ItemDataRole.UserRole) == command:
                self.tree.blockSignals(True)
                self.tree.setCurrentItem(item)
                self.tree.scrollToItem(item)
                self.tree.blockSignals(False)
                self.editor.command = command
                self.editor.update_current_key()
                return

    def ensure_writeable(self):
        return self.writeable(self.name) or self.new_configuration()

    def new_configuration(self):
        """newConfiguration: a copy of the shown scheme under a new name."""
        default = ""
        while True:
            name, ok = QInputDialog.getText(
                self.panel, "New Scheme Name:",
                f"Enter a new scheme name.  The new scheme will be based on the currently selected "
                f"'{self.name}' scheme.", text=default)
            if not ok or not name:
                return False
            problem = keybindings.valid_new_name(name, self.names())
            if problem is None:
                break
            QMessageBox.warning(self.panel, "Komodo", problem)
            default = name
        self.edited[name] = self.bindings(self.name).copy()
        self.dirty.add(name)
        self.update_config_menu()
        self.switch(name)
        return True

    def delete_configuration(self):
        """deleteConfiguration: at once, after asking."""
        name = self.name
        answer = QMessageBox.question(
            self.panel, "Komodo",
            f"Are you sure you want to delete the scheme '{name}'?  This action cannot be undone.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        keybindings.delete_scheme(name)
        self.edited.pop(name, None)
        self.dirty.discard(name)
        self.update_config_menu()
        self.switch(self.names()[0])

    def _edited(self):
        self.dirty.add(self.name)
        self.panel.changed.emit()

    def ok(self):
        """saveAndApply: the edited schemes are written."""
        if self.configs is None:
            return True
        for name in sorted(self.dirty):
            if self.writeable(name):
                keybindings.save_scheme(name, self.edited[name].serialize())
        self.dirty.clear()
        return True

    def changes(self, prefs):
        if self.configs is None or self.name == prefs.get(keybindings.PREF, "Default"):
            return {}
        return {keybindings.PREF: self.name}


class IndentationPanelScript(QObject):
    """pref-indentation.xul's per-language settings (global prefs only):
    the language list, on the current view's language, edits each
    language's useTabs/indentWidth/tabWidth; OK stores those that differ
    from what the language had (languages/<name>/<pref>)."""

    FIELDS = (("useTabs", "useTabsLang"), ("indentWidth", "indentWidthLang"), ("tabWidth", "tabWidthLang"))

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.langlist = panel.elements.get("langList")
        self.data = {}
        self.current = None
        if self.langlist is None or panel.context.get("kind", "global") != "global":
            return
        self.langlist.setEnabled(True)
        self.langlist.setToolTip("")
        self.langlist.valueChanged.connect(self.change_language)

    def loaded(self):
        if self.langlist is None or self.panel.context.get("kind", "global") != "global":
            return
        self.data = {}
        self.current = None
        self.change_language(self.panel.current_language or "Text", select=True)

    def _values(self, name):
        from qtedit.indentation import language_pref
        if name not in self.data:
            values = {pref: language_pref(self.panel.prefs, name, pref) for pref, _ in self.FIELDS}
            self.data[name] = {"values": dict(values), "defaults": values}
        return self.data[name]

    def _store(self):
        if self.current is None:
            return
        e = self.panel.elements
        values = self.data[self.current]["values"]
        values["useTabs"] = e["useTabsLang"].isChecked()
        for pref, element in self.FIELDS[1:]:
            try:
                values[pref] = int(e[element].text())
            except ValueError:
                pass

    def change_language(self, name, select=False):
        """changeNewLanguage."""
        self._store()
        if select:
            self.langlist.blockSignals(True)
            self.langlist.setValue(name)
            self.langlist.blockSignals(False)
        self.current = name
        values = self._values(name)["values"]
        e = self.panel.elements
        e["useTabsLang"].setChecked(bool(values["useTabs"]))
        e["indentWidthLang"].setText(str(values["indentWidth"]))
        e["tabWidthLang"].setText(str(values["tabWidth"]))

    def changes(self, prefs):
        self._store()
        result = {}
        for name, entry in self.data.items():
            for pref, _ in self.FIELDS:
                if entry["values"][pref] != entry["defaults"][pref]:
                    result[f"languages/{name}/{pref}"] = entry["values"][pref]
        return result


class InterpreterPanelScript(QObject):
    """pref-perl.js, pref-python.js, pref-python3.js, pref-php.p.js,
    pref-ruby.js, pref-nodejs.js, pref-golang.js: the interpreter lists
    (koAppInfoEx.FindExecutables, after "Find on Path"), their Browse
    buttons (loadExecutableIntoInterpreterList), the "none found" and
    "unsupported version" notes with their links, and, on OK, the
    "Interpreter not found" question (checkValidInterpreterSetting)."""

    # page -> (language shown, [(menulist id, koAppInfoEx app)],
    #          version note app, python major checked on Browse, OK check)
    PAGES = {
        "pref-perl.xul": ("Perl", [("perlDefaultInterpreter", "Perl")], None, None, True),
        "pref-python.xul": ("Python", [("pythonDefaultInterpreter", "Python")], None, 2, False),
        "pref-python3.xul": ("Python3", [("python3DefaultInterpreter", "Python3")], None, 3, False),
        "pref-php.xul": ("PHP", [("phpDefaultInterpreter", "PHP")], None, None, True),
        "pref-ruby.xul": ("Ruby", [("rubyDefaultInterpreter", "Ruby")], "Ruby", None, True),
        "pref-nodejs.xul": ("NodeJS", [("nodejsDefaultInterpreter", "NodeJS")], None, None, False),
        "pref-golang.xul": ("Go", [("golangDefaultLocation", "Go"), ("gocodeDefaultLocation", "Gocode"),
                                   ("godefDefaultLocation", "Godef")], "Go", None, True),
    }

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        (self.language, self.lists, self.version_app, self.python_major,
         self.check_on_ok) = self.PAGES[os.path.basename(panel.url)]
        self._hooked = False

    def _binding(self, widget):
        return next((b for b in self.panel.bindings if b.widget is widget), None)

    def _supported(self, widget):
        binding = self._binding(widget)
        return binding is not None and binding.supported

    def loaded(self):
        from qtedit import interpreters
        prefs = self.panel.prefs
        for list_id, app in self.lists:
            combo = self.panel.elements.get(list_id)
            if combo is None:
                continue
            found = interpreters.APP_INFOS[app].find_executables(prefs)
            pref_exe = prefs.get(list_id) or "" if prefs is not None else ""
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("Find on Path", "")
            for exe in found:
                combo.addItem(exe, exe)
            if pref_exe and pref_exe not in found:
                combo.addItem(pref_exe, pref_exe)
            combo.blockSignals(False)
            binding = self._binding(combo)
            if binding is not None:
                binding.load(prefs)
            if list_id == self.lists[0][0]:
                self._set_shown("no-avail-interps-message", not found and not pref_exe)
        if not self._hooked:
            self._hooked = True
            self.hook_buttons()
        self.check_version()
        gopath = self.panel.elements.get("gopath-not-set")
        if gopath is not None:
            gopath.setVisible(not environ.user_environment(prefs).get("GOPATH"))

    def _set_shown(self, element_id, shown):
        widget = self.panel.elements.get(element_id)
        if widget is not None:
            widget.setVisible(shown)

    def hook_buttons(self):
        for list_id, _app in self.lists:
            combo = self.panel.elements.get(list_id)
            if combo is None or not self._supported(combo):
                continue
            row = combo.parentWidget().layout()
            for i in range(row.count()):
                button = row.itemAt(i).widget()
                if isinstance(button, QPushButton) and button.toolTip() == NOT_SUPPORTED_TIP:
                    button.setEnabled(True)
                    button.setToolTip("")
                    button.clicked.connect(lambda _=False, c=combo: self.browse(c))
            if list_id == self.lists[0][0]:
                combo.currentIndexChanged.connect(self.check_version)
        for note_id in ("no-avail-interps-message", "invalid-version-message", "gopath-not-set"):
            note = self.panel.elements.get(note_id)
            if note is None:
                continue
            for button in note.findChildren(QPushButton):
                label = button.text().replace("&", "")
                button.setEnabled(True)
                button.setToolTip("")
                if label.startswith("http"):
                    button.clicked.connect(lambda _=False, url=label: QDesktopServices.openUrl(QUrl(url)))
                else:  # switchToEnvironmentTab
                    button.clicked.connect(self.show_environment)

    def show_environment(self):
        dialog = self.panel.window()
        if hasattr(dialog, "show_panel"):
            dialog.show_panel("environItem")

    def browse(self, combo):
        """loadExecutableIntoInterpreterList: a file picker from the
        current interpreter's directory; the pick is added and chosen."""
        current = combo.currentData() or ""
        start = os.path.dirname(current) if current and os.path.isdir(os.path.dirname(current)) else ""
        path, _ = QFileDialog.getOpenFileName(self.panel, "Browse for Executable", start)
        if not path:
            return
        combo.addItem(path, path)
        combo.setCurrentIndex(combo.count() - 1)
        self._set_shown("no-avail-interps-message", False)
        if self.python_major is not None:
            self.check_python(combo, path)

    def check_python(self, combo, exe):
        """checkValidPythonInterpreter."""
        from qtedit import interpreters
        app = interpreters.APP_INFOS[self.language]
        if app.is_supported(exe, self.panel.prefs):
            return
        version = app.version(exe, self.panel.prefs) or "<unknown>"
        answer = QMessageBox.question(
            self.panel, "Invalid Python Interpreter",
            f"The chosen Python has version {version}, which should not work as a "
            f"Python {self.python_major} interpreter.  Do you still want to use it?")
        if answer != QMessageBox.StandardButton.Yes:
            combo.setCurrentIndex(0)

    def check_version(self, *_args):
        """PrefRuby_checkVersion / PrefGolang_checkVersion: the note
        when the chosen interpreter (or the first found, for "Find on
        Path") is too old."""
        if self.version_app is None:
            return
        from qtedit import interpreters
        combo = self.panel.elements.get(self.lists[0][0])
        if combo is None:
            return
        exe = combo.currentData() or ""
        if not exe and combo.count() > 1:
            exe = combo.itemData(1)
        app = interpreters.APP_INFOS[self.version_app]
        self._set_shown("invalid-version-message", bool(exe) and not app.is_supported(exe, self.panel.prefs))

    def ok(self):
        """checkValidInterpreterSetting: a chosen interpreter that isn't
        a file asks Fix (stay on this page) or Ignore."""
        if not self.check_on_ok:
            return True
        combo = self.panel.elements.get(self.lists[0][0])
        if combo is None or not self._supported(combo):
            return True
        exe = combo.currentData() if combo.currentIndex() >= 0 else combo.currentText()
        if not exe or os.path.isfile(exe):
            return True
        language = "Golang" if self.language == "Go" else self.language
        box = QMessageBox(QMessageBox.Icon.Warning, "Interpreter not found",
                          f"No {language} interpreter could be found at '{exe}'.",
                          parent=self.panel)
        fix = box.addButton("Fix", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Ignore", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(fix)
        box.exec()
        if box.clickedButton() is not fix:
            return True
        dialog = self.panel.window()
        if hasattr(dialog, "show_url"):
            dialog.show_url(self.panel.url)
        combo.setFocus()
        return False


class WebPanelScript(QObject):
    """pref-web.p.js: the browsers found (koWebbrowser), the pref's own
    browser if it isn't one of them, and Browse (browseForBrowser)."""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.combo = panel.elements.get("selectedbrowser")
        if self.combo is None:
            return
        row = self.combo.parentWidget().layout()
        for i in range(row.count()):
            button = row.itemAt(i).widget()
            if isinstance(button, QPushButton) and button.toolTip() == NOT_SUPPORTED_TIP:
                button.setEnabled(True)
                button.setToolTip("")
                button.clicked.connect(self.browse)

    def loaded(self, browsers=None):
        from qtedit import preview
        if self.combo is None:
            return
        prefs = self.panel.prefs
        pref_browser = (prefs.get("browser") or "") if prefs is not None else ""
        found = [path for path, _type in (preview.possible_browsers() if browsers is None else browsers)]
        self.combo.blockSignals(True)
        self.combo.clear()
        self.combo.addItem("Ask when browser is launched the next time", "")
        for path in found:
            self.combo.addItem(path, path)
        if pref_browser and pref_browser not in found:
            self.combo.addItem(pref_browser, pref_browser)
        self.combo.blockSignals(False)
        binding = next((b for b in self.panel.bindings if b.widget is self.combo), None)
        if binding is not None:
            binding.load(prefs)

    def browse(self):
        """browseForBrowser: an executable, quoted when it has a space."""
        current = self.combo.currentData() or ""
        start = os.path.dirname(current.strip('"')) if current else ""
        path, _ = QFileDialog.getOpenFileName(self.panel, "Browse for Executable",
                                              start if os.path.isdir(start) else "")
        if not path:
            return
        path = path.replace('"', '\\"')
        if " " in path:
            path = f'"{path}"'
        self.combo.addItem(path, path)
        self.combo.setCurrentIndex(self.combo.count() - 1)


class NotifyPanelScript(QObject):
    """pref-notify.js: for each level of the menulist its categories
    (notify.categories(), by label) as checkboxes in two columns, checked
    unless disabled; OK saves the unchecked ones in the level's
    notify_disabled_categories[_warning|_error], keeping the disabled ids
    no category lists (codeintel-event...)."""

    BOXES = (("enabled-notifications-vbox", "INFO"),
             ("enabled-notifications-warning-vbox", "WARNING"),
             ("enabled-notifications-error-vbox", "ERROR"))

    def __init__(self, panel):
        super().__init__(panel)
        from qtedit import notify
        self.panel = panel
        self.level = panel.elements.get("level")
        priorities = {"INFO": notify.P_INFO, "WARNING": notify.P_WARNING, "ERROR": notify.P_ERROR}
        self.checks = {}  # priority -> {category id: checkbox}
        self.boxes = {}  # priority -> box widget
        for box_id, level in self.BOXES:
            box = panel.elements.get(box_id)
            if box is None:
                continue
            priority = priorities[level]
            self.boxes[priority] = box
            grid = QGridLayout()
            grid.setContentsMargins(0, 4, 0, 0)
            checks = self.checks[priority] = {}
            for i, category in enumerate(notify.categories()):
                check = WrappingCheckBox(category["label"])
                check.setObjectName(f"category-{category['id']}")
                check.toggled.connect(panel.changed)
                grid.addWidget(check, i // 2, i % 2)
                checks[category["id"]] = check
            box.layout().insertLayout(0, grid)
        if self.level is not None:
            self.level.currentIndexChanged.connect(self.update)

    def _priority(self):
        from qtedit import notify
        index = self.level.currentIndex() if self.level is not None else 0
        return (notify.P_INFO, notify.P_WARNING, notify.P_ERROR)[max(index, 0)]

    def loaded(self):
        from qtedit import notify
        for priority, checks in self.checks.items():
            disabled = notify.disabled_categories(self.panel.prefs, priority)
            for key, check in checks.items():
                check.setChecked(key not in disabled)
        self.update()

    def update(self, *_args):
        current = self._priority()
        for priority, box in self.boxes.items():
            box.setVisible(priority == current)

    def changes(self, prefs):
        from qtedit import notify
        result = {}
        for priority, checks in self.checks.items():
            disabled = notify.disabled_categories(prefs, priority)
            wanted = list(disabled)
            for key, check in checks.items():
                if not check.isChecked() and key not in wanted:
                    wanted.append(key)
                elif check.isChecked() and key in wanted:
                    wanted.remove(key)
            if wanted != disabled:
                result[notify.DISABLED_PREFS[priority]] = wanted
        return result


PANEL_SCRIPTS = {
    "pref-web.xul": WebPanelScript,
    "pref-indentation.xul": IndentationPanelScript,
    "pref-keys.xul": KeysPanelScript,
    "pref-editor.xul": EditorPanelScript,
    "pref-find.xul": FindPanelScript,
    "pref-syntax-checking.xul": SyntaxCheckingPanelScript,
    "pref-languages.xul": LanguagesPanelScript,
    "pref-environ.xul": EnvironPanelScript,
    "pref-codeintel.xul": CodeIntelPanelScript,
    "pref-association.xul": AssociationPanelScript,
    "pref-ui.xul": AppearancePanelScript,
    "pref-alllangfonts.xul": ColorSchemePanelScript,
    "pref-notify.xul": NotifyPanelScript,
    **{name: InterpreterPanelScript for name in InterpreterPanelScript.PAGES},
}

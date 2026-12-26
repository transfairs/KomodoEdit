import glob
import os
import re
import shutil
import tempfile
import uuid
import xml.etree.ElementTree as ET
import zipfile

from PySide6.QtCore import QEvent, QFile, QMimeData, QModelIndex, QPoint, QSize, QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import (QAction, QColor, QDesktopServices, QGuiApplication, QIcon, QPixmap,
                           QStandardItem)
from pyside6_scintilla import Scintilla
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QTabBar,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from qtedit import commandline, icons, shell
from qtedit import userdata
from qtedit import windows
from qtedit import editor_keys, hyperlinks, indentation, klint, notifications_pane, notify, soft_chars, view_history
from qtedit.notifications_pane import NotificationsWidget
from qtedit.toolbar import KomodoToolbar
from qtedit import toolbar as toolbar_module, side_buttons
from qtedit.codeintel_client import CodeIntelClient
from qtedit.completion_popup import CompletionPopup
from qtedit.debugger import controller as debugger_controller
from qtedit import autosave, chromeless, disk_check, remote_places, save_cleanup, tabstops
from qtedit import lint
from qtedit import troubleshooting
from qtedit import catalogs
from qtedit import diff_view
from qtedit import help_menu
from qtedit import html_relocator
from qtedit import places_dnd
from qtedit import js_macros, key_modes, macro_api, macros, named_blocks, share
from qtedit.defn_choice import DefinitionChoiceDialog
from qtedit.toolbox.template_choice import TemplateChoiceDialog
from qtedit.toolbox.folder_template_dialog import FolderTemplateDialog
from qtedit import folder_templates
from qtedit import minimap
from qtedit import abbrev, calltips, folding, snippets
from qtedit import file_prefs, preview, tag_match
from qtedit import printing
from qtedit import run
from qtedit.split_tabs import SplitTabs
from qtedit import tail
from qtedit import publishing
from qtedit.publishing import window as publishing_window
from qtedit import refactoring
from qtedit.refactoring import controller as refactoring_controller
from qtedit import rxx
from qtedit import ishell
from qtedit import httpinspector
from qtedit import dbexplorer
from qtedit import clipboard_manager, devdocs, runinline, shell_scope
from qtedit import projectwizard
from qtedit import framework_tools, perldevkit, rails, tcldevkit
import qtedit.tutorials as tutorials
from qtedit.tutorials import data_files as tutorial_files
from qtedit import state as state_tool_module
from qtedit.formatters import view as formatters
from qtedit import profiler
from qtedit.httpinspector import proxy as httpinspector_proxy
from qtedit.repo_watch import RepoWatcher
from qtedit import keybindings
from qtedit import mapped_uris
from qtedit import editor_commands, file_associations, large_document
from qtedit import eol, file_encoding
from qtedit import language_menu
from qtedit.editor import (FOLD_MARGIN, INDENT_GUIDES, LINE_NUMBER_MARGIN, CodeEditor, is_udl_language,
                           language_for_file, language_for_filename)
from qtedit.find_bar import SEARCH_FILES, SEARCH_PROJECT, FindFrame
from qtedit.incremental_search import IncrementalSearchBar
from qtedit.menus import EDITOR_KEY_COMMANDS, Command, MenuBuilder, add_window_shortcut, load_menus
from qtedit import mru
from qtedit import koextgen, project_templates
from qtedit.console_pane import ConsolePane
from qtedit import addons, addons_ui, commando, commando_scopes
from qtedit import remote_ui, remotefiles
from qtedit.history import RESTORE_PREF, EditorHistory, default_db_path
from qtedit import find_in_files
from qtedit.prefs import PrefSet, get_document_store, get_global_prefs
from qtedit.prefs_dialog import PreferencesDialog
from qtedit.projects import model as project_model
from qtedit.projects import package as project_package
from qtedit.projects.tree_model import (IS_FILE_ROLE, NODE_ROLE, PROJECT_PATH_ROLE, ProjectsTreeModel,
                                        build_project_model)
from qtedit import session
from qtedit.skin.css import komodo_stylesheet
from qtedit.quickstart import QuickStartView
from qtedit.tabbar import CLOSE_SIZE, KomodoTabBar
from qtedit.dialogs import (SaveModifiedDialog, alert, custom_buttons, prompt, select_from_list, yes_no,
                            yes_no_cancel)
from qtedit.statusbar import CLASSIC_PREF as CLASSIC_STATUSBAR_PREF, EditorStatusBar, file_icon
from qtedit import scc, scc_ui, vcs
from qtedit.scc_ui import controller as scc_controller
from qtedit.scc_ui import service as scc_service
from qtedit.scc_ui.widget import LABEL as SCC_WIDGET_LABEL, WIDGET_ID as SCC_WIDGET_ID, VersionControlWidget
from qtedit.openfiles import LABEL as OPEN_FILES_LABEL, OpenFilesView
from qtedit.openfiles import PREF_SHOW_TAB_BAR as OPEN_FILES_SHOW_TAB_BAR
from qtedit.places import PLACE_PREF, TRACK_CURRENT_TAB_PREF, PlacesPanel
from qtedit.workspace import LAYOUT_PREFS, TYPE_HORIZONTAL, TYPE_ICONS, FloatingPane, KoPane, make_splitter
from qtedit.toolbox import model as toolbox_model
from qtedit.toolbox import custom_menus
from qtedit import unified_menu
from qtedit.toolbox.item_dialog import ToolboxItemDialog
from qtedit.toolbox.macro_dialog import MacroPropertiesDialog
from qtedit.toolbox import operations as toolbox_ops
from qtedit.toolbox.panel import ToolboxPanel
from qtedit.toolbox.properties_dialog import ToolPropertiesDialog
from qtedit.toolbox.tree_model import (
    FOLDER_PATH_ROLE,
    KIND_ROLE as TOOLBOX_KIND_ROLE,
    PATH_ROLE as TOOLBOX_PATH_ROLE,
    TOOLBOX_ITEM_ROLE,
    TOOLBOX_ROW_ROLE,
    build_toolbox_model,
)

from qtedit.paths import KOMODO_ROOT

# The real Komodo app icons, already sitting in the repo from a prior build
# rather than duplicated into qtedit/ -- the same "reuse prior build
# artifacts" pattern used for the codeintel3/stdlibs/*.cix catalogs.
APP_ICON_PATH = os.path.join(KOMODO_ROOT, "src", "main", "komodo128.edit.png")

# Persisted pane layout, like Komodo's ui.tabs.sidepanes.state pref plus
# the xulstore widths. Defaults match a Komodo 12 classic-mode profile with
# all panes and the toolbar row collapsed; sizes are komodo.p.xul's.
WORKSPACE_PREF = "ui.workspace"

ACCESSKEYS_PREF = "keybindingDisableAccesskeys"
MULTIPLE_PROJECTS_PREF = "places.multiple_project_view"
PROJECT_SORT_PREF = "places.project_sort_direction"  # PlacesProjectManager
FIND_IN_VIEW_PREF = "find_in_view"

# The global prefs the JavaScript and Node.js code intelligence reads as
# they are (lang_javascript.py, lang_nodejs.py).
CODEINTEL_JS_PREFS = ("javascriptExtraPaths", "javascriptExcludePaths", "javascriptNamespaceMapping",
                      "nodejsDefaultInterpreter", "nodejsExtraPaths", "nodejsExcludePaths",
                      "nodejsNamespaceMapping", "codeintel_max_recursive_dir_depth",
                      "codeintel_scan_files_in_project")
# codeintel3's PHP and markup prefs (koCodeIntelEnvironment's
# _prefs_allowed); "php" is what it calls phpDefaultInterpreter.
CODEINTEL_PHP_PREFS = ("phpConfigFile", "phpExtraPaths", "phpExcludePaths")
# Perl's and Ruby's import directories (lang_perl, lang_ruby).
CODEINTEL_PERL_RUBY_PREFS = ("perlExtraPaths", "perlExcludePaths", "rubyExtraPaths",
                             "rubyExcludePaths")
# The Go tools lang_go runs (gocode, godef, go).
CODEINTEL_GO_PREFS = ("golangDefaultLocation", "gocodeDefaultLocation", "godefDefaultLocation")
CODEINTEL_MARKUP_PREFS = ("defaultHTMLDecl", "defaultHTMLNamespace", "defaultHTML5Decl",
                          "defaultHTML5Namespace")
# The global prefs the code intelligence gets (_send_catalog_selections).
CODEINTEL_PREFS = (catalogs.PREF, "pythonDefaultInterpreter", "python3DefaultInterpreter",
                   "pythonExtraPaths", "python3ExtraPaths", "pythonExcludePaths",
                   "python3ExcludePaths", "phpDefaultInterpreter", "perlDefaultInterpreter", "rubyDefaultInterpreter",
                   catalogs.XML_CATALOGS_PREF) + CODEINTEL_JS_PREFS + CODEINTEL_PHP_PREFS \
    + CODEINTEL_PERL_RUBY_PREFS + CODEINTEL_GO_PREFS + CODEINTEL_MARKUP_PREFS
# cmd_toggleMenubar's checked state (Komodo persists it on the broadcaster).
MENUBAR_PREF = "ui.menubarShowing"
# workspace.p.js multiWindowWorkspacePrefName, see windows.py.
OPEN_FILES_PREF = windows.PREF
# ko.widgets.unload's layout: {pane id: [widget ids]}.
COMMANDO_SCOPES = ("scope-combined", "scope-combined-toolscmds", "scope-files",
                   "scope-openfiles", "scope-commands", "scope-tools", "scope-bookmarks",
                   "scope-shell", "scope-packages")
PANE_LAYOUT_PREF = "ui.paneLayout"
WORKSPACE_DEFAULTS = {
    "workspace_left_area": {"collapsed": True, "size": 200},
    "workspace_right_area": {"collapsed": True, "size": 200},
    "workspace_bottom_area": {"collapsed": True, "size": 200},
    "toolbar": {"collapsed": True},
}


def same_path(a, b):
    """Whether two file paths are the same file's: as spelled for remote
    URIs, normalized locally (case-insensitive on Windows, where C:/x and
    c:\\X are the same)."""
    if not a or not b:
        return False
    if remotefiles.is_remote(a) or remotefiles.is_remote(b):
        return a == b
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


class _TabStripCorner(QWidget):
    """QTabWidget sizes and bottom-aligns a corner widget by its sizeHint,
    so report the tab strip's height to span it and centre the buttons."""

    def __init__(self, tab_bar):
        super().__init__()
        self._tab_bar = tab_bar

    def sizeHint(self):
        return QSize(super().sizeHint().width(), self._tab_bar.sizeHint().height())


def _fetch_url(url, timeout):
    import urllib.request
    with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310 (http(s) only)
        return response.read()


class FindResultsView(QWidget):
    """ko.open.findResults: the Find Results widget, taken from its pane
    (`taken`: take_widget's tuple), shown as a view."""

    # What main_window's tab loops read from editors.
    filepath = None
    toolbox_item = None
    tab_title = "Find Results"

    def __init__(self, pane, taken):
        super().__init__()
        self.setObjectName("view-findresults")
        self.pane = pane
        self.taken = taken
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(taken[1])
        taken[1].show()


class MainWindow(QMainWindow):
    def __init__(self, project_dir=None, workspace_num=None, restore=True, project=None):
        """project_dir is the Places directory to show. workspace_num
        reopens that stored window (File > Recent Windows); otherwise the
        first stored window still to reopen is restored, unless restore is
        False (File > New Window). project opens that project file."""
        super().__init__()
        self.window_num = None
        self._closing_without_asking = False
        self.setWindowTitle("KomodoEdit (Qt MVP)")
        self._untitled_counters = {}  # koDocumentService._docCounters
        self.resize(1100, 700)
        self.setAcceptDrops(True)
        if os.path.isfile(APP_ICON_PATH):
            self.setWindowIcon(QIcon(APP_ICON_PATH))

        self._history = EditorHistory(
            self._open_history_location, default_db_path(),
            restore=get_global_prefs().get(RESTORE_PREF), parent=self)
        # view-1 and view-2 (views-multi.xml), as one QTabWidget-like object.
        self.tabs = SplitTabs(KomodoTabBar)
        self._history.message.connect(lambda msg: self.status_bar.showMessage(msg, 5000))
        for bar in self.tabs.tab_bars():
            # Named after Komodo's XUL id; koTabs opts into skin/qss.py's
            # Komodo tab rules (shared with the pane tab strips).
            bar.setObjectName("tabbed-view")
            bar.setProperty("koTabs", True)
            # Fusion's document-mode base line is white; the strip's 2px
            # box-shadow comes from the koTabs QSS border instead.
            bar.setDrawBase(False)
            bar.middle_clicked.connect(
                lambda local, b=bar: self._close_tab(self.tabs.global_index(b, local)))
        self.tabs.setDocumentMode(True)
        # Close buttons are Komodo's glyph buttons, see _add_editor_tab.
        self.tabs.setTabsClosable(False)
        self._view_history = view_history.ViewHistory(self._make_view_current, self)
        self.tabs.currentChanged.connect(self._on_current_tab_changed)
        self._build_tab_strip_buttons()

        self.status_bar = EditorStatusBar()
        self.status_bar.open_requested.connect(self.open_file)
        crumbs = self.status_bar.breadcrumbs
        crumbs.fast_open_requested.connect(self.fast_open_in_folder)
        crumbs.find_requested.connect(lambda folder: self.open_find_bar(search_in=SEARCH_FILES, dirs=folder))
        crumbs.show_in_places_requested.connect(self._show_folder_in_places)
        crumbs.file_menu_requested.connect(lambda pos: self._show_tab_context_menu(self.tabs.currentIndex(), pos))
        self.status_bar.language_menu_filler = self._fill_view_as_language_menu
        self.status_bar.scc_menu_filler = lambda menu: self.scc_ui().fill_branch_menu(menu)
        self.status_bar.encoding_changer = self.change_encoding

        self._isearch_bar = IncrementalSearchBar(self)
        self._isearch_bar.closed.connect(self._return_focus_to_editor)
        self._isearch_bar.open_dialog_requested.connect(self._isearch_to_find_frame)

        self._find_bar = FindFrame(self)
        self._find_bar.hide()
        self._find_bar.closed.connect(self._return_focus_to_editor)
        self._find_bar.message.connect(lambda msg: self.status_bar.showMessage(msg, 5000))
        self._find_bar.hits_found.connect(self._on_find_in_files_hits)
        self._find_bar.replacements_applied.connect(self._on_find_in_files_replaced)
        self._find_bar.open_files_provider = self._open_file_paths
        self._find_bar.project_dir_provider = (
            lambda: self._project.base_dir if self._project is not None else None
        )
        self._find_bar.default_dir_provider = self._default_search_dir

        self._build_workspace()

        self._prefs_dialog = None
        self._last_replace_undo = []
        self._closed_tabs = mru.ClosedTabs()
        # koDocumentService's autosave thread: backups of unsaved files.
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.timeout.connect(self._autosave)
        self._autosave_timer.start(autosave.DISABLED_INTERVAL * 1000)
        self._macro_recorder = macros.MacroRecorder(self)
        self._macro_keys = macros.KeyRecorder(self._macro_recorder, self, self.editor_key_command)
        self._macro_recorder.message.connect(lambda msg: self.status_bar.showMessage(msg, 5000))
        # Komodo IDE's Perl and Tcl Dev Kits: their toolbar buttons before
        # the toolbar is built.
        perldevkit.ensure_registered()
        tcldevkit.ensure_registered()
        rails.ensure_registered()
        framework_tools.ensure_registered()
        self._build_menu()
        self._build_places(project_dir)
        self._build_dbexplorer()
        self._build_toolbox()
        self._build_find_results()
        self._build_vcs()
        self._build_debugger()
        ishell.ensure_registered()
        httpinspector.ensure_registered()
        profiler.ensure_registered()
        dbexplorer.ensure_registered()
        clipboard_manager.ensure_registered()
        runinline.ensure_registered()
        devdocs.ensure_registered()
        tutorials.ensure_registered()
        formatters.ensure_registered()
        scc_ui.ensure_registered()
        scc_ui.warn_at_startup(self)
        shell_scope.ensure_registered()
        projectwizard.ensure_registered()
        state_tool_module.ensure_registered()
        httpinspector_proxy.start_at_startup(get_global_prefs())
        self._build_unittests()
        self._build_codeintel()
        self._restore_workspace()

        opened = False
        if workspace_num is not None:
            opened = self._restore_window_workspace(workspace_num)
        elif restore and self._restore_allowed():
            loaded = {w.window_num for w in windows.open_windows()}
            nums = [n for n in windows.to_restore(get_global_prefs()) if n not in loaded]
            if nums:
                opened = self._restore_window_workspace(nums[0])
        if self.window_num is None:
            self.window_num = windows.next_window_num(get_global_prefs())
        windows.register(self)
        if project is not None:
            self.open_project_path(project)
            opened = opened or self._editor() is not None
        if not opened:
            self.open_quickstart()
        # komodo.p.xul: the window's focus handler runs checkDiskFiles.
        self._in_check_disk_files = False
        self._remote_stats = disk_check.RemoteStats(self)
        self._remote_stats.finished.connect(self._on_remote_stats)
        self._background_check_timer = QTimer(self)
        self._background_check_timer.timeout.connect(self._background_file_check)
        self._apply_background_check_prefs()
        get_global_prefs().changed.connect(self._background_check_pref_changed)
        QGuiApplication.instance().applicationStateChanged.connect(self._on_application_state)
        # komodo-ui-started: add-ons load into the window.
        addons.manager().window_opened(self)
        for editor in self._all_code_editors():
            addons.manager().emit("view_opened", self, editor)
        addons.manager().emit("current_view_changed", self, self._editor())
        # peMacro.js onToolboxInitialized: the startup macros, then the
        # file-open ones held back until now.
        self._macros_started = True
        self.call_hooked_macros("trigger_startup")
        for editor in self._file_editors():
            self.call_hooked_macros("trigger_postopen", editor)

    def _build_workspace(self):
        """komodo.p.xul's #komodo-hbox: left pane | editor column | right
        pane, where the editor column is the editor (#komodo-editor-vbox-
        inner: views, classic statusbar, find frame) over the bottom pane."""
        self.left_pane = KoPane("workspace_left_area", TYPE_ICONS)
        self.right_pane = KoPane("workspace_right_area", TYPE_ICONS)
        self.bottom_pane = KoPane("workspace_bottom_area", TYPE_HORIZONTAL)
        self._panes = {
            pane.objectName(): pane for pane in (self.left_pane, self.right_pane, self.bottom_pane)
        }
        for pane, label in ((self.left_pane, "Left Pane"), (self.right_pane, "Right Pane"),
                            (self.bottom_pane, "Bottom Pane")):
            pane.setProperty("koPaneLabel", label)  # &paneNameLeft; ...
            pane.tab_context_menu.connect(self._show_pane_tab_menu)
        self._floating_panes = []
        self._widget_homes = None  # widget id -> its default pane's id
        self._apply_pane_layouts()

        editor_box = QWidget()
        editor_box.setObjectName("komodo-editor-vbox-inner")
        self._editor_box = editor_box
        editor_layout = QVBoxLayout(editor_box)
        editor_layout.setContentsMargins(0, 0, 0, 0)
        editor_layout.setSpacing(0)
        # #editorviewbox: the views, or the customize placeholder.
        self._editor_deck = QStackedWidget()
        self._editor_deck.setObjectName("editorviewbox")
        self._editor_deck.addWidget(self.tabs)
        self._customize_view = None
        editor_layout.addWidget(self._editor_deck, 1)
        editor_layout.addWidget(self._isearch_bar)
        editor_layout.addWidget(self.status_bar)
        editor_layout.addWidget(self._find_bar)
        self._editor_layout = editor_layout
        self._statusbar_group = None
        self.tabs.currentChanged.connect(lambda _i: self._apply_statusbar_mode(only_moves=True))
        self._apply_statusbar_mode()

        self._editor_splitter = make_splitter(Qt.Orientation.Vertical, "bottom_splitter")
        self._editor_splitter.addWidget(editor_box)
        self._editor_splitter.addWidget(self.bottom_pane)
        self._editor_splitter.setStretchFactor(0, 1)

        self._workspace_splitter = make_splitter(Qt.Orientation.Horizontal, "komodo-hbox")
        self._workspace_splitter.addWidget(self.left_pane)
        self._workspace_splitter.addWidget(self._editor_splitter)
        self._workspace_splitter.addWidget(self.right_pane)
        self._workspace_splitter.setStretchFactor(1, 1)
        self.setCentralWidget(self._workspace_splitter)

    def pane_with(self, widget_id):
        """ko.widgets.getWidget(id).pane: where the widget is now."""
        for pane in list(self._panes.values()) + [w.pane for w in self._floating_panes]:
            if widget_id in pane.widget_ids():
                return pane
        raise KeyError(widget_id)

    def move_widget(self, widget_id, target):
        """pane.addWidget(id) of a widget in another pane: it becomes a
        new tab there, keeps its hidden state and is selected if shown."""
        source = self.pane_with(widget_id)
        if source is target:
            return
        label, widget, fallback, visible = source.take_widget(widget_id)
        target.add_widget(widget_id, label, widget, fallback, visible=visible)
        if visible:
            target.show_widget(widget_id)

    def _save_pane_layout(self):
        """ui.paneLayout; widgets of floating panes count where closing
        those panes sends them."""
        layout = {pane_id: pane.layout_state() for pane_id, pane in self._panes.items()}
        homes = {pane: pane_id for pane_id, pane in self._panes.items()}
        for floating in self._floating_panes:
            for home, entry in self._floating_entries(floating):
                layout[homes[home]].append(entry)
        get_global_prefs().set(PANE_LAYOUT_PREF, layout)

    def _floating_entries(self, floating):
        """(home pane, layout entry) of each tab of a floating pane; a
        combined tab whose widgets have different homes splits up."""
        self._note_widget_homes()
        entries = []
        for entry in floating.pane.layout_state():
            by_home = {}
            for widget_id in entry if isinstance(entry, list) else [entry]:
                home = self._panes.get(self._widget_homes.get(widget_id)) or self.left_pane
                by_home.setdefault(home, []).append(widget_id)
            entries.extend((home, ids if len(ids) > 1 else ids[0]) for home, ids in by_home.items())
        return entries

    def _note_widget_homes(self):
        """ko.widgets' defaultPane of each widget: where it is built."""
        if self._widget_homes is None:
            self._widget_homes = {widget_id: pane_id for pane_id, pane in self._panes.items()
                                  for widget_id in pane.widget_ids()}

    # The pane tabs' context menu (pane.xml tabs_popup) -----------------

    def _pane_of(self, widget_id):
        for pane in list(self._panes.values()) + [w.pane for w in self._floating_panes]:
            if widget_id in pane.widget_ids():
                return pane
        raise KeyError(widget_id)

    def _show_pane_tab_menu(self, widget_id, global_pos):
        menu = QMenu(self)
        self._fill_pane_tab_menu(menu, self.sender(), widget_id)
        menu.exec(global_pos)

    def _fill_pane_tab_menu(self, menu, pane, widget_id):
        """_updateContextPopup: for a tab of one widget Combine With Tab
        and Move To Pane, for a tab of several a submenu per widget (Separate
        Tab, Combine With Tab, Move To Pane, Move Widget); then the tab
        moved left or right (up or down in a vertical pane), Detach Pane,
        Customize."""
        tabs = pane.tab_ids()
        widgets = pane.tab_widgets(widget_id)
        vertical = pane.pane_type() == "vertical"
        up, down = ("Up", "Down") if vertical else ("Left", "Right")

        def widget_items(target_menu, ref):
            if len(widgets) > 1:  # .tab_popup_multiple_widgets
                target_menu.addAction("Separate Tab").triggered.connect(
                    lambda _c=False: self._pane_changed(pane, pane.separate_widget(ref)))
            if len(tabs) > 1:  # .tab_popup_multiple_tabs
                combine = target_menu.addMenu("Combine With Tab")
                for tab in tabs:
                    action = combine.addAction(pane.widget_label(tab))
                    action.setCheckable(True)
                    if tab == pane.tab_of(ref):
                        action.setChecked(True)
                        action.setEnabled(False)
                    action.triggered.connect(
                        lambda _c=False, t=tab: self._pane_changed(pane, pane.combine_widget(ref, t)))
            move = target_menu.addMenu("Move To Pane")
            for target in list(self._panes.values()) + [w.pane for w in self._floating_panes]:
                action = move.addAction(target.label())
                action.setCheckable(True)
                if target is pane:
                    action.setChecked(True)
                    action.setEnabled(False)
                action.triggered.connect(lambda _c=False, t=target: self._move_widget_to_pane(ref, t))
            move.addAction("New Floating Pane").triggered.connect(
                lambda _c=False: self._detach_widgets(pane, [ref]))
            if len(widgets) > 1:
                first = target_menu.addAction(f"Move Widget {up}")
                first.setEnabled(widgets[0] != ref)
                first.triggered.connect(lambda _c=False: self._pane_changed(pane, pane.move_widget_in_tab(ref, -1)))
                last = target_menu.addAction(f"Move Widget {down}")
                last.setEnabled(widgets[-1] != ref)
                last.triggered.connect(lambda _c=False: self._pane_changed(pane, pane.move_widget_in_tab(ref, 1)))
        if len(widgets) > 1:
            for ref in widgets:
                widget_items(menu.addMenu(pane.widget_label(ref)), ref)
        else:
            widget_items(menu, widget_id)
        if len(tabs) > 1:  # .tab_popup_multiple_tabs
            head = pane.tab_of(widget_id)
            first = menu.addAction(f"Move Tab {up}")
            first.setEnabled(tabs[0] != head)
            first.triggered.connect(lambda: self._move_pane_tab(pane, head, -1))
            last = menu.addAction(f"Move Tab {down}")
            last.setEnabled(tabs[-1] != head)
            last.triggered.connect(lambda: self._move_pane_tab(pane, head, 1))
        menu.addAction("Detach Pane").triggered.connect(
            lambda: self._detach_widgets(pane, pane.widget_ids(), widget_id))
        menu.addSeparator()
        menu.addAction("Customize...").triggered.connect(self.customize)

    def _pane_changed(self, pane, changed):
        if changed:
            self._save_pane_layout()

    def _move_widget_to_pane(self, widget_id, target, tab=None):
        source = self._pane_of(widget_id)
        if source is target:
            return
        label, widget, fallback, visible = source.take_widget(widget_id)
        target.add_widget(widget_id, label, widget, fallback, visible=visible, tab=tab)
        if visible:
            target.show_widget(widget_id)
        self._after_pane_change(source)

    def _move_pane_tab(self, pane, widget_id, delta):
        if pane.move_tab(widget_id, delta):
            self._save_pane_layout()

    def _detach_widgets(self, pane, widget_ids, focus=None):
        """_detachWidget / _detachAllWidgets: a new floating pane window,
        over the pane, holding the widgets."""
        floating = FloatingPane(self, pane, self._floating_label())
        self._floating_panes.append(floating)
        floating.pane.tab_context_menu.connect(self._show_pane_tab_menu)
        floating.closed.connect(lambda f=floating: self._floating_pane_closed(f))
        moving = set(widget_ids)
        for entry in pane.layout_state():
            group = [w for w in (entry if isinstance(entry, list) else [entry]) if w in moving]
            for i, widget_id in enumerate(group):
                self._move_widget_to_pane(widget_id, floating.pane, tab=group[0] if i else None)
        floating.pane.show_widget(focus or widget_ids[0])
        floating.show()
        return floating

    def _floating_label(self):
        """createPane's label: "(Floating Pane)", then numbered."""
        labels = {w.pane.label() for w in self._floating_panes}
        label = "(Floating Pane)"
        count = 1
        while label in labels:
            label = f"(Floating Pane {count})"
            count += 1
        return label

    def _after_pane_change(self, source):
        """A floating pane left empty goes away; the layout is saved."""
        for floating in list(self._floating_panes):
            if floating.pane is source and not source.widget_ids():
                self._floating_panes.remove(floating)
                floating.close_quietly()
        self._save_pane_layout()

    def _floating_pane_closed(self, floating):
        """_collapsePanel of a floating pane: its widgets go home."""
        if floating not in self._floating_panes:
            return
        self._floating_panes.remove(floating)
        for home, entry in self._floating_entries(floating):
            group = entry if isinstance(entry, list) else [entry]
            for i, widget_id in enumerate(group):
                label, widget, fallback, visible = floating.pane.take_widget(widget_id)
                home.add_widget(widget_id, label, widget, fallback, visible=visible,
                                tab=group[0] if i else None)
                if visible:
                    home.show_widget(widget_id)
        self._save_pane_layout()

    def _restore_pane_layout(self):
        """Widgets the user dragged elsewhere go back there, in order."""
        self._note_widget_homes()
        layout = get_global_prefs().get(PANE_LAYOUT_PREF) or {}
        for pane_id, entries in layout.items():
            target = self._panes.get(pane_id)
            if target is None:
                continue
            for entry in entries:
                # A combined tab is a list of ids, its first one the tab's.
                tab = None
                for widget_id in entry if isinstance(entry, list) else [entry]:
                    try:
                        source = self.pane_with(widget_id)
                    except KeyError:
                        continue  # a widget this qtedit no longer has
                    if tab is not None:
                        label, widget, fallback, visible = source.take_widget(widget_id)
                        target.add_widget(widget_id, label, widget, fallback, visible=visible, tab=tab)
                    elif source is not target:
                        label, widget, fallback, visible = source.take_widget(widget_id)
                        target.add_widget(widget_id, label, widget, fallback, visible=visible)
                    tab = widget_id

    def _restore_workspace(self):
        self._restore_pane_layout()
        state = get_global_prefs().get(WORKSPACE_PREF) or {}
        merged = {key: {**value, **state.get(key, {})} for key, value in WORKSPACE_DEFAULTS.items()}
        for pane_id, pane in self._panes.items():
            pane.setVisible(not merged[pane_id]["collapsed"])
        left = merged["workspace_left_area"]["size"]
        right = merged["workspace_right_area"]["size"]
        bottom = merged["workspace_bottom_area"]["size"]
        self._workspace_splitter.setSizes([left, max(100, self.width() - left - right), right])
        self._editor_splitter.setSizes([max(100, self.height() - bottom), bottom])
        self._toolbar.setVisible(not merged["toolbar"]["collapsed"])
        self._apply_custom_toolbar_visibility()

    def _save_workspace(self):
        sizes = self._workspace_splitter.sizes()
        state = {
            "workspace_left_area": {"collapsed": not self.left_pane.isVisible(), "size": sizes[0]},
            "workspace_right_area": {"collapsed": not self.right_pane.isVisible(), "size": sizes[2]},
            "workspace_bottom_area": {
                "collapsed": not self.bottom_pane.isVisible(),
                "size": self._editor_splitter.sizes()[1],
            },
            "toolbar": {"collapsed": self._toolbar.isHidden()},
        }
        # Collapsed panes report size 0; keep their last real size instead.
        previous = get_global_prefs().get(WORKSPACE_PREF) or {}
        for pane_id, entry in state.items():
            if entry.get("size") == 0:
                entry["size"] = previous.get(pane_id, WORKSPACE_DEFAULTS[pane_id]).get(
                    "size", WORKSPACE_DEFAULTS[pane_id].get("size")
                )
        get_global_prefs().set(WORKSPACE_PREF, state)

    def _editor(self):
        """The current tab's editor, or None on the Quick Start tab."""
        widget = self.tabs.currentWidget()
        return widget if isinstance(widget, CodeEditor) else None

    def _open_file_paths(self):
        return [
            self.tabs.widget(i).filepath
            for i in range(self.tabs.count())
            if self.tabs.widget(i).filepath
        ]

    def _build_menu(self):
        """Komodo's menubar (menus.py) wired to qtedit's implementations,
        plus a Debug menu after View, where Komodo IDE has it."""
        self._menu_builder = MenuBuilder(self, self._komodo_commands(), {
            "menu_view_tabs": self._fill_tabs_and_sidebars_menu,
            "menu_viewAsLanguage": self._fill_view_as_language_menu,
            "menu_recentlyClosedTabs": self._fill_recently_closed_tabs_menu,
            "menu_mruFiles": self._fill_recent_files_menu,
            "menu_recentProjects": self._fill_recent_projects_menu,
            "menu_mruWindows": self._fill_recent_windows_menu,
            "menu_toolsRecentCommands": lambda menu: run.fill_recent_commands_menu(
                menu, get_global_prefs(), self._runner.run_encoded),
            # formatters-overlay.xul: loadFormatterMenusForCurrentView
            formatters.CODE_MENU_ID: self._fill_format_menu,
            formatters.CONTEXT_MENU_ID: self._fill_format_menu,
        }, keys=lambda command_id: keybindings.current().active_keys(command_id))
        menu_nodes = scc_controller.insert_menu(load_menus())
        for insert in (rxx.insert_menu, httpinspector.insert_menu, ishell.insert_menu, publishing.insert_menu,
                       refactoring.insert_menu, profiler.insert_menu, formatters.insert_menu,
                       projectwizard.insert_menu, tutorials.insert_menu, perldevkit.insert_menu,
                       tcldevkit.insert_menu, rails.insert_menu):
            menu_nodes = insert(menu_nodes)
        self._menu_builder.build(self.menuBar(), menu_nodes, extra_menus=[("View", debugger_controller.MENU)])
        # scc.css .scc-menu: the disabled items of File > Source Code
        # Control are hidden.
        scc_menu = self.menuBar().findChild(QMenu, scc_controller.MENU_ID)
        if scc_menu is not None:
            scc_menu.aboutToShow.connect(lambda m=scc_menu: scc_controller.hide_disabled(m))
        shell_menu = self.menuBar().findChild(QMenu, "menu_interactiveShell")
        if shell_menu is not None:
            shell_menu.aboutToShow.connect(self._update_shell_menu)
        publishing_menu = self.menuBar().findChild(QMenu, publishing.MENU_ID)
        if publishing_menu is not None:
            publishing_menu.aboutToShow.connect(lambda: self.publishing().fill_tools_menu(publishing_menu))
        templates_menu = self.menuBar().findChild(QMenu, "menu_project_templates")
        if templates_menu is not None:
            templates_menu.aboutToShow.connect(lambda: self._load_template_menu_items(templates_menu))
        toolbars_menu = self.menuBar().findChild(QMenu, "menu_toolbars")
        if toolbars_menu is not None:
            toolbars_menu.aboutToShow.connect(lambda: self._fill_toolbars_menu_custom(toolbars_menu))
        # Keybindings of commands that have no menu item.
        self._window_shortcuts = {}
        for command_id in ("cmd_findPrevious", "cmd_viewBottomPane", "cmd_focusEditor",
                           "cmd_reopenLastClosedTab", "cmd_focusQuickCommando",
                           "cmd_bufferNext", "cmd_bufferPrevious",
                           "cmd_bufferNextMostRecent", "cmd_bufferNextLeastRecent",
                           "cmd_helpLanguage", "cmd_helpLanguageAlternate",
                           "cmd_wordPartLeft", "cmd_wordPartRight", "cmd_wordPartLeftExtend",
                           "cmd_wordPartRightExtend", "cmd_lineTransposeUp", "cmd_lineTransposeDown",
                           "cmd_findNextSelected", "cmd_findPreviousSelected", "cmd_findNextResult",
                           "cmd_findPreviousResult", "cmd_fontZoomReset", "cmd_viewPlaces", "cmd_viewToolbox",
                           "cmd_htmlTagRelocator", "cmd_editProperties", "cmd_toggleOvertype",
                           *(f"cmd_{kind}QuickBookmark_{n}" for kind in ("toggle", "goTo") for n in range(10)),
                           *(f"cmd_{scope_id}" for scope_id in COMMANDO_SCOPES),
                           *debugger_controller.UNMENUED):
            self._window_shortcuts[command_id] = add_window_shortcut(
                self, "", self._komodo_commands()[command_id].run)
        # Every other command without a menu item can have keys too.
        for command_id in self._komodo_commands():
            if (command_id not in self._menu_builder.actions and command_id not in self._window_shortcuts
                    and command_id not in self._editor_key_names and command_id not in EDITOR_KEY_COMMANDS):
                self._window_shortcuts[command_id] = add_window_shortcut(
                    self, "", self._komodo_commands()[command_id].run)
        # Editor key commands bound to a chord (Emacs' Ctrl+X Ctrl+X); their
        # single keystrokes go through the editor (run_editor_key).
        self._chord_shortcuts = {}
        for command_id in sorted(self._editor_key_names):
            if command_id not in self._window_shortcuts:
                self._chord_shortcuts[command_id] = add_window_shortcut(
                    self, "", self._komodo_commands()[command_id].run)
        self._apply_keybindings()
        self._apply_accesskeys()
        # Bound methods, so a closed window's connections go with it.
        get_global_prefs().changed.connect(self._on_global_pref_changed)
        listener = lambda _name: self._apply_keybindings()
        keybindings.listeners.append(listener)
        self.destroyed.connect(lambda *_: listener in keybindings.listeners
                               and keybindings.listeners.remove(listener))
        self._build_toolbar()

    def _on_global_pref_changed(self, name):
        if perldevkit.pref_changed(self, name) or tcldevkit.pref_changed(self, name):
            return
        if name == keybindings.PREF:
            self._apply_keybindings()
        elif name == ACCESSKEYS_PREF:
            self._apply_accesskeys()
        elif name == MULTIPLE_PROJECTS_PREF and hasattr(self, "_places"):
            self._multiple_projects_pref_changed()
        elif name in CODEINTEL_PREFS and hasattr(self, "codeintel"):
            self._send_catalog_selections()
        elif name in LAYOUT_PREFS.values() and hasattr(self, "_panes"):
            self._apply_pane_layouts(name)
        elif name in (toolbar_module.CLASSIC_PREF, toolbar_module.NOTIFICATION_PREF,
                      toolbar_module.MODE_PREF) and getattr(self, "_toolbar", None) is not None:
            self._toolbar.apply_prefs()
        elif name in chromeless.PREFS and getattr(self, "_chromeless", None) is not None:
            self._chromeless.apply()
        elif name == CLASSIC_STATUSBAR_PREF and hasattr(self, "_editor_layout"):
            self._apply_statusbar_mode()

    def _apply_statusbar_mode(self, only_moves=False):
        """ui.classic.statusbar: below the views (classic) or, Komodo's
        default, between the current view group's tabs and its editor
        (the views-editor binding's statusbar without the
        classic-statusbar ordinal). qtedit has one statusbar, for the
        current view, so it follows the current group."""
        classic = bool(get_global_prefs().get(CLASSIC_STATUSBAR_PREF))
        bar = self.status_bar
        target = None if classic else self.tabs.active
        if only_moves and (classic or target is self._statusbar_group):
            return
        old = self._statusbar_group
        if old is not None:
            old.removeEventFilter(self)
            old.tabBar().removeEventFilter(self)
            old.setStyleSheet("")
        self._statusbar_group = target
        if bar.property("koClassic") != classic:
            bar.setProperty("koClassic", classic)
            bar.style().unpolish(bar)
            bar.style().polish(bar)
        layout = self._editor_layout
        if target is None:
            if layout.indexOf(bar) < 0:
                layout.insertWidget(layout.indexOf(self._isearch_bar) + 1, bar)
            bar.show()
            return
        layout.removeWidget(bar)
        bar.setParent(target)
        target.setStyleSheet(f"QTabWidget::pane {{ padding-top: {bar.sizeHint().height()}px; }}")
        target.installEventFilter(self)
        target.tabBar().installEventFilter(self)
        bar.show()
        self._place_statusbar()

    def eventFilter(self, obj, event):
        group = getattr(self, "_statusbar_group", None)
        if group is not None and (obj is group or obj is group.tabBar()) and event.type() in (
                QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide, QEvent.Type.Move):
            self._place_statusbar()
        return super().eventFilter(obj, event)

    def _place_statusbar(self):
        group = self._statusbar_group
        if group is None:
            return
        bar = self.status_bar
        tab_bar = group.tabBar()
        top = tab_bar.geometry().bottom() + 1 if tab_bar.isVisibleTo(group) else 0
        bar.setGeometry(0, top, group.width(), bar.sizeHint().height())
        bar.raise_()

    def _apply_pane_layouts(self, name=None):
        """uilayout.setTabPaneLayout: each pane's tab style from its
        ui.tabs.sidepanes.*.layout pref."""
        prefs = get_global_prefs()
        for pane_id, pref in LAYOUT_PREFS.items():
            if name in (None, pref):
                pane_type = prefs.get(pref)
                if pane_type:
                    self._panes[pane_id].set_type(pane_type)

    def _apply_accesskeys(self):
        """uilayout _updateAccesskeys: keybindingDisableAccesskeys takes
        the menubar's access keys (Alt+F...) away, so Alt+letter keys can
        be bound to commands."""
        enable = not get_global_prefs().get(ACCESSKEYS_PREF, False)
        for action in self.menuBar().actions():
            label = action.property("_accesskey_label")
            if label is None:
                label = action.text()
                action.setProperty("_accesskey_label", label)
            action.setText(label if enable else re.sub(r"&(.)", r"\1", label))

    def _apply_keybindings(self):
        """The keybinding-scheme pref's scheme, on the menus and the
        window shortcuts (also after the Key Bindings panel saved it)."""
        scheme = keybindings.current()
        self._menu_builder.apply_keybindings()
        for command_id, action in self._window_shortcuts.items():
            action.setShortcuts([keybindings.to_qt(label) for label in scheme.active_keys(command_id)])
        for command_id, action in getattr(self, "_chord_shortcuts", {}).items():
            action.setShortcuts([keybindings.to_qt(label) for label in scheme.active_keys(command_id)
                                 if len(keybindings.sequence_of(label)) > 1])

    def _editor_call(self, method_name, *args):
        """Command body that forwards to the current editor."""
        def run():
            editor = self._editor()
            if editor is not None:
                getattr(editor, method_name)(*args)
        return run

    def _on_editor(self, func, *args):
        """Command body calling func(current editor, *args)."""
        def run():
            editor = self._editor()
            if editor is not None:
                func(editor, *args)
        return run

    def _comment_delimiters(self):
        editor = self._editor()
        return editor_commands.comment_delimiters(editor.language_names()) if editor is not None else None

    def _comment(self, commenting):
        info = self._comment_delimiters()
        if info is not None:
            (editor_commands.comment if commenting else editor_commands.uncomment)(
                self._editor(), info)

    def _convert(self, converter):
        editor = self._editor()
        if editor is None:
            return
        try:
            editor_commands.convert_selection_by_line(editor, converter)
        except ValueError as exc:  # From Hexadecimal on non-hex text
            self.status_bar.showMessage(str(exc), 5000)

    def _tab_width(self):
        return self._view_pref("tabWidth") or 8

    def _view_pref(self, name, default=None):
        """A pref as the current view sees it (its file's, its project's,
        else the global one)."""
        editor = self._editor()
        prefs = editor.prefs if isinstance(editor, CodeEditor) else get_global_prefs()
        return prefs.get(name, default)

    def _bookmark_goto(self, func, message):
        editor = self._editor()
        if editor is not None and not func(editor):
            self.status_bar.showMessage(message, 5000)

    def _komodo_commands(self):
        if getattr(self, "_commands", None) is not None:
            return self._commands
        editor = self._editor
        has_project = lambda: self._project is not None  # noqa: E731
        has_editor = lambda: editor() is not None  # noqa: E731
        has_selection = lambda: editor() is not None and not editor().selectionEmpty()  # noqa: E731

        def has_functions():
            return editor() is not None and editor().language_name() in named_blocks.NAMED_BLOCKS
        has_file = lambda: editor() is not None and disk_check.checkable(editor())  # noqa: E731
        # morekomodo: move and backup aren't supported on remote files.
        has_local_file = lambda: has_file() and not remotefiles.is_remote(editor().filepath)  # noqa: E731
        can_fold = lambda: editor() is not None and editor().marginWidthN(FOLD_MARGIN) > 0  # noqa: E731

        def view_toggle(getter, setter):
            return Command(
                run=lambda: editor() is not None and setter(editor(), not getter(editor())),
                checked=lambda: editor() is not None and bool(getter(editor())),
            )

        self._commands = {
            # File
            "cmd_new": Command(self.new_file),
            "cmd_newTab": Command(self.open_quickstart),
            "cmd_newTemplate": Command(self._new_from_template),
            "cmd_saveAsTemplate": Command(self._save_as_template, enabled=has_editor),
            "cmd_open": Command(self.open_file_dialog),
            "cmd_bufferClose": Command(lambda: self._close_tab(self.tabs.currentIndex())),
            "cmd_bufferNext": Command(lambda: self._advance_tab(1), enabled=lambda: self.tabs.count() > 1),
            "cmd_bufferPrevious": Command(lambda: self._advance_tab(-1), enabled=lambda: self.tabs.count() > 1),
            "cmd_bufferNextMostRecent": Command(self._view_history.do_next_most_recent,
                                                enabled=lambda: self.tabs.count() > 1),
            "cmd_bufferNextLeastRecent": Command(self._view_history.do_next_least_recent,
                                                 enabled=lambda: self.tabs.count() > 1),
            "cmd_bufferCloseOthers": Command(self._close_other_tabs),
            "cmd_closeAll": Command(self._close_all_tabs),
            "cmd_save": Command(self.save_current),
            "cmd_saveAs": Command(self.save_current_as),
            "cmd_saveAll": Command(self._save_all),
            "cmd_open_remote": Command(self.open_remote_files),
            # Tools > Add-ons: Commando's Packages scope; Add-ons (Legacy):
            # the add-on manager dialog.
            "cmd_openextmgr": Command(lambda: addons_ui.open_packages(self)),
            "menu_extensionmanagerLegacy": Command(lambda: addons_ui.open_manager_dialog(self)),
            "cmd_saveAs_remote": Command(self.save_current_as_remote, enabled=has_editor),
            "cmd_quit": Command(windows.quit_application),
            "cmd_newWindow": Command(lambda: open_window(restore=False)),
            "cmd_revert": Command(self._revert, enabled=lambda: (
                editor() is not None and bool(editor().filepath) and bool(editor().modify()))),
            "cmd_reopenLastClosedTab": Command(self._reopen_last_closed_tab),
            "cmd_showUnsavedChanges": Command(self._show_unsaved_changes, enabled=lambda: (
                editor() is not None and disk_check.checkable(editor()) and bool(editor().modify()))),
            "cmd_refreshStatus": Command(self._refresh_status),
            # morekomodo (tab context menu)
            "cmd_morekomodo_move": Command(self._move_file, enabled=has_local_file),
            "cmd_morekomodo_makeBackup": Command(self._copy_file_to, enabled=has_local_file),
            "cmd_morekomodo_rename": Command(self._rename_file, enabled=has_file),
            "cmd_morekomodo_delete": Command(self._delete_file, enabled=has_file),
            "cmd_morekomodo_copyFullPath": Command(
                lambda: self._copy_path(lambda p: p), enabled=has_file),
            "cmd_morekomodo_copyFileName": Command(
                lambda: self._copy_path(os.path.basename), enabled=has_file),
            "cmd_morekomodo_copyDirectoryPath": Command(
                lambda: self._copy_path(os.path.dirname), enabled=has_file),
            # places
            "cmd_placeView_showCurrent_TabInPlaces": Command(self._show_current_tab_in_places,
                                                             enabled=has_local_file),
            "places_trackCurrentTab": Command(
                self._toggle_track_current_tab,
                checked=lambda: bool(get_global_prefs().get(TRACK_CURRENT_TAB_PREF, False))),
            # Edit
            "cmd_undo": Command(self._on_editor(editor_commands.undo)),
            "cmd_redo": Command(self._editor_call("redo")),
            "cmd_cut": Command(lambda: self._on_editor(
                editor_commands.cut, self._view_pref("editSmartCutCopyWithoutSelection"))()),
            "cmd_copy": Command(lambda: self._on_editor(
                editor_commands.copy, self._view_pref("editSmartCutCopyWithoutSelection"))()),
            "cmd_paste": Command(self._editor_call("paste")),
            "cmd_pasteHtml": Command(self._paste_html, enabled=lambda: editor() is not None and bool(
                QApplication.clipboard().mimeData()) and QApplication.clipboard().mimeData().hasHtml()),
            "cmd_cancel": Command(self._on_editor(editor_commands.cancel), enabled=has_editor),
            "cmd_addNextWordToCaretSet": Command(
                self._on_editor(editor_commands.add_next_word_to_caret_set), enabled=has_editor),
            "cmd_removePrevWordInCaretSet": Command(
                self._on_editor(editor_commands.remove_prev_word_in_caret_set),
                enabled=lambda: editor() is not None and editor().selections() > 1),
            "cmd_selectAll": Command(self._editor_call("selectAll")),
            "cmd_find": Command(self.open_find_bar),
            "cmd_replace": Command(lambda: self.open_find_bar(replace=True)),
            "cmd_findInFiles": Command(self.open_find_in_files),
            "cmd_replaceInFiles": Command(lambda: self.open_find_bar(replace=True, search_in=SEARCH_FILES)),
            "cmd_findInCurrProject": Command(
                lambda: self.open_find_bar(search_in=SEARCH_PROJECT), enabled=has_project),
            "cmd_replaceInCurrProject": Command(
                lambda: self.open_find_bar(replace=True, search_in=SEARCH_PROJECT), enabled=has_project),
            "cmd_findNext": Command(self._find_bar.find_next),
            "cmd_findPrevious": Command(self._find_bar.find_previous),
            "cmd_startIncrementalSearch": Command(self.start_incremental_search),
            "cmd_editPrefs": Command(self.open_preferences),
            # Code
            "cmd_comment": Command(lambda: self._comment(True),
                                   enabled=lambda: self._comment_delimiters() is not None),
            "cmd_uncomment": Command(lambda: self._comment(False),
                                     enabled=lambda: self._comment_delimiters() is not None),
            "cmd_indent": Command(self._indent),
            "cmd_expandAbbrev": Command(self.expand_abbreviation),
            "cmd_dedent": Command(lambda: self._on_editor(
                editor_commands.dedent, bool(self._view_pref("repositionCaretAfterTab")))()),
            "cmd_tabify": Command(lambda: self._on_editor(editor_commands.tabify, self._tab_width())()),
            "cmd_untabify": Command(lambda: self._on_editor(editor_commands.untabify, self._tab_width())()),
            "cmd_editReflow": Command(lambda: self._on_editor(
                editor_commands.reflow_paragraph, self._view_pref("editAutoWrapColumn"))()),
            "cmd_join": Command(self._on_editor(editor_commands.join_lines)),
            "cmd_cleanLineEndings": Command(self._on_editor(editor_commands.clean_line_endings)),
            "cmd_removeTrailingWhitespace": Command(
                self._on_editor(editor_commands.remove_trailing_whitespace)),
            "cmd_convertUpperCase": Command(lambda: self._convert(str.upper)),
            "cmd_convertLowerCase": Command(lambda: self._convert(str.lower)),
            "cmd_convertTitleCase": Command(lambda: self._convert(editor_commands.title_case)),
            "cmd_convertToHex": Command(lambda: self._convert(editor_commands.to_hex)),
            "cmd_convertFromHex": Command(lambda: self._convert(editor_commands.from_hex)),
            # Komodo's Ctrl+Space is word completion and Ctrl+J codeintel;
            # qtedit has only codeintel completion, so both trigger it.
            "cmd_completeWord": Command(self._on_editor(editor_commands.complete_word)),
            "cmd_completeWordBack": Command(self._on_editor(editor_commands.complete_word, True)),
            "cmd_triggerPrecedingCompletion": Command(self.trigger_autocomplete),
            # Navigation
            "cmd_gotoLine": Command(self._goto_line),
            "cmd_jumpToMatchingBrace": Command(self._on_editor(editor_commands.go_matching_brace, False)),
            "cmd_print": Command(lambda: self._print(preview=False), enabled=has_editor),
            "cmd_printSelection": Command(lambda: self._print(preview=False, selection=True),
                                          enabled=has_selection),
            "cmd_printPreview": Command(lambda: self._print(preview=True), enabled=has_editor),
            "cmd_printPreviewSelection": Command(lambda: self._print(preview=True, selection=True),
                                                 enabled=has_selection),
            "cmd_exportHTML": Command(self._export_html, enabled=has_editor),
            "cmd_exportHTMLSelection": Command(lambda: self._export_html(selection=True),
                                               enabled=has_selection),
            "menu_printSetup": Command(lambda: printing.page_setup(self)),
            # Dead in Komodo 12.10 (no controller); here it is Page Setup,
            # so a key bound to it works.
            "cmd_printSetup": Command(lambda: printing.page_setup(self)),
            "menu_PrintSettings": Command(lambda: self.open_preferences("printItem")),
            "cmd_invokeHyperlink": Command(self._invoke_hyperlink, enabled=has_editor),
            "cmd_findHighlightVariableManual": Command(
                self._on_editor(lambda ed: ed.variable_highlighter.highlight("manual")), enabled=has_editor),
            "cmd_goToDefinition": Command(
                self._go_to_definition,
                enabled=lambda: editor() is not None and bool(editor().filepath)
                and editor().language_name() in self.CODEINTEL_LANGUAGES),
            "cmd_jumpToCorrespondingLine": Command(
                self._jump_to_corresponding_line,
                enabled=lambda: editor() is not None and editor().language_name() == "Diff"),
            "cmd_findNextFunction": Command(lambda: self._find_function(False), enabled=has_functions),
            "cmd_findPreviousFunction": Command(lambda: self._find_function(True), enabled=has_functions),
            "cmd_findAllFunctions": Command(self._find_all_functions, enabled=has_functions),
            "cmd_selectToMatchingBrace": Command(self._on_editor(editor_commands.go_matching_brace, True)),
            "cmd_blockSelect": Command(self._block_select),
            "cmd_delimitedBlockSelect": Command(self._delimited_block_select),
            "cmd_historyBack": Command(lambda: self._history.go_back(editor()),
                                       enabled=self._history.can_go_back),
            "cmd_historyForward": Command(lambda: self._history.go_forward(editor()),
                                          enabled=self._history.can_go_forward),
            "cmd_editCenterVertically": Command(self._editor_call("verticalCentreCaret")),
            "cmd_editMoveCurrentLineToTop": Command(
                self._on_editor(editor_commands.move_current_line_to_top)),
            "cmd_foldExpand": Command(self._on_editor(editor_commands.fold_expand), enabled=can_fold),
            "cmd_foldExpandRecursive": Command(
                self._on_editor(editor_commands.fold_expand_recursive), enabled=can_fold),
            "cmd_foldCollapse": Command(self._on_editor(editor_commands.fold_collapse), enabled=can_fold),
            "cmd_foldCollapseRecursive": Command(
                self._on_editor(editor_commands.fold_collapse_recursive), enabled=can_fold),
            "cmd_foldToggle": Command(self._on_editor(editor_commands.fold_toggle), enabled=can_fold),
            "cmd_jumpToParentFold": Command(
                self._on_editor(editor_commands.jump_to_parent_fold), enabled=can_fold),
            "cmd_jumpToPreviousFold": Command(
                self._on_editor(editor_commands.jump_to_previous_fold), enabled=can_fold),
            "cmd_jumpToNextFold": Command(
                self._on_editor(editor_commands.jump_to_next_fold), enabled=can_fold),
            "cmd_bookmarkToggle": Command(
                self._on_editor(editor_commands.toggle_bookmark), enabled=has_editor),
            "cmd_bookmarkGotoNext": Command(lambda: self._bookmark_goto(
                editor_commands.goto_next_bookmark, "No next bookmark can be found")),
            "cmd_bookmarkGotoPrevious": Command(lambda: self._bookmark_goto(
                editor_commands.goto_previous_bookmark, "No previous bookmark can be found")),
            "cmd_bookmarkRemoveAll": Command(
                self._on_editor(editor_commands.remove_all_bookmarks), enabled=has_editor),
            "cmd_focusEditor": Command(self._return_focus_to_editor),
            # View
            "cmd_CustomizeToolbars": Command(self.customize),
            # Commando
            "cmd_showCommando": Command(lambda: self.commando().toggle()),
            "menu_show_commando": Command(lambda: self.commando().toggle()),
            "cmd_focusQuickCommando": Command(lambda: self.commando().show_commando(quick=True)),
            "cmd_commandoClearCache": Command(lambda: self.commando().clear_cache()),
            "cmd_commandoPrefs": Command(lambda: self.open_preferences("commandoItem")),
            **{f"cmd_{scope_id}": Command(lambda scope_id=scope_id: self.commando().toggle(scope_id))
               for scope_id in COMMANDO_SCOPES},
            "cmd_toggleToolbars": Command(
                self._toggle_toolbars,
                checked=lambda: self._toolbar.isVisible()),
            "cmd_toggleTabBar": Command(self._toggle_tab_bar,
                                        checked=lambda: self.tabs.tabBar().isVisible()),
            "cmd_viewWhitespace": view_toggle(
                lambda e: e.viewWS(), lambda e, on: e.setViewWS(1 if on else 0)),
            "cmd_viewIndentationGuides": view_toggle(
                lambda e: e.indentationGuides(), lambda e, on: e.setIndentationGuides(INDENT_GUIDES if on else 0)),
            "cmd_viewLineNumbers": view_toggle(
                lambda e: e.marginWidthN(LINE_NUMBER_MARGIN),
                lambda e, on: e.set_line_numbers_visible(on)),
            "cmd_browserPreview": Command(self._browser_preview,
                                          enabled=lambda: self._editor() is not None
                                          and bool(self._editor().filepath)),
            "cmd_reloadBrowserPreview": Command(self._reload_browser_preview, enabled=self._can_reload_preview),
            "cmd_splittab": Command(self._split_view, enabled=lambda: self._editor() is not None),
            "cmd_movetab": Command(self._move_view, enabled=lambda: self.tabs.count() > 0),
            "cmd_rotateSplitter": Command(lambda: self.tabs.rotate(), enabled=lambda: self.tabs.is_split()),
            "cmd_showHideMinimap": view_toggle(minimap.is_visible, minimap.set_visible),
            "cmd_viewEOL": view_toggle(lambda e: e.viewEOL(), lambda e, on: e.setViewEOL(on)),
            "cmd_wordWrap": view_toggle(
                lambda e: e.wrapMode(), lambda e, on: e.setWrapMode(1 if on else 0)),
            "cmd_fontZoomIn": Command(self._editor_call("zoomIn")),
            "cmd_fontZoomOut": Command(self._editor_call("zoomOut")),
            "cmd_viewFullScreen": Command(
                lambda: self.showNormal() if self.isFullScreen() else self.showFullScreen(),
                checked=self.isFullScreen),
            "cmd_foldExpandAll": Command(self._editor_call("foldAll", Scintilla.FoldAction.Expand)),
            "cmd_foldCollapseAll": Command(self._editor_call("foldAll", Scintilla.FoldAction.Contract)),
            "cmd_toggleMenubar": Command(lambda: self._toggle_menubar(),
                                         checked=lambda: self.menuBar().isVisible()),
            "cmd_viewLeftPane": Command(self.left_pane.toggle),
            "cmd_viewRightPane": Command(self.right_pane.toggle),
            "cmd_viewBottomPane": Command(self.bottom_pane.toggle),
            # Project
            "cmd_openProject": Command(self.open_project),
            "cmd_openProjectNewWindow": Command(self._open_project_new_window),
            "cmd_newProject": Command(self.new_project),
            # Komodo IDE's project wizard (modules/projectwizard).
            projectwizard.COMMAND: Command(lambda: projectwizard.open_wizard(self)),
            "createKoLangExtProject": Command(self._create_ext_gen_project),
            # Komodo IDE's Rails module (rails/)
            **rails.commands(self),
            "cmd_closeProject": Command(self.close_project, enabled=has_project),
            "cmd_closeAllProjects": Command(self.close_all_projects, enabled=has_project),
            "cmd_saveProject": Command(self._save_project, enabled=self._project_dirty),
            "cmd_revertProject": Command(self._revert_project, enabled=self._project_dirty),
            "cmd_saveProjectAs": Command(self._save_project_as, enabled=has_project),
            "cmd_projectProperties": Command(self._edit_project_prefs, enabled=has_project),
            "cmd_lintNow": Command(self._lint_now, enabled=lambda: isinstance(editor(), CodeEditor)),
            "cmd_lintClearResults": Command(self._lint_clear,
                                            enabled=lambda: isinstance(editor(), CodeEditor)),
            "cmd_nextLintResult": Command(self._next_lint_result,
                                          enabled=lambda: isinstance(editor(), CodeEditor)),
            "cmd_editPrefsCurrent": Command(self._edit_file_prefs,
                                            enabled=lambda: isinstance(editor(), CodeEditor)),
            "cmd_renameProject": Command(self._rename_project,
                                         enabled=lambda: has_project() and not self._project_dirty()),
            "cmd_showProjectInPlaces": Command(self._show_project_in_places,
                                               enabled=self._project_not_in_places),
            "cmd_sampleProject": Command(self._open_sample_project),
            # Help
            "cmd_helpAbout": Command(self._about),
            "cmd_helpHelp": Command(lambda: help_menu.open_url(help_menu.help_url())),
            "menu_helpShowKeybindings": Command(help_menu.show_keybindings),
            "cmd_helpLanguage": Command(self.language_help),
            "cmd_helpLanguageAlternate": Command(lambda: self._run_help_command(
                get_global_prefs().get("OtherHelpCommand", ""), "Alternate Help")),
            "cmd_helpViewErrorLog": Command(lambda: tail.view_error_log(self)),
            "menu_helpCheckConfig": Command(self._check_configuration),
            "cmd_komodoMemoryUsage": Command(self._memory_usage),
            "menu_runStartupWizard": Command(self._startup_wizard),
            "menu_colorSchemeEditor": Command(self._color_scheme_editor),
            **{f"restartWithFlag:{flag}": Command(
                lambda f=flag: troubleshooting.restart_with_flag(self, f))
               for flag in troubleshooting.MENU_FLAGS.values()},
            # Tools
            "cmd_toolsWatchFile": Command(self._watch_file),
            # Komodo IDE's Clipboard Manager (clipboard_manager.py)
            clipboard_manager.COMMAND_PASTE: Command(
                lambda: clipboard_manager.open_popup(self._editor()),
                enabled=lambda: self._editor() is not None),
            clipboard_manager.COMMAND_CLEAR: Command(lambda: clipboard_manager.history().clear()),
            # Komodo IDE's tutorials (Help > Tutorials)
            **tutorials.commands(self),
            # Komodo IDE's Perl Dev Kit and PerlApp dialog (perldevkit/), Tcl Dev Kit (tcldevkit/)
            **perldevkit.commands(self),
            **tcldevkit.commands(self),
            # Komodo IDE's DevDocs add-on (devdocs.py)
            devdocs.COMMAND: Command(lambda: devdocs.open_docs(get_global_prefs(), editor=self._editor())),
            # Komodo IDE's Run In-line (runinline.py)
            runinline.COMMAND: Command(self.run_inline, enabled=lambda: runinline.is_enabled(self._editor())),
            # Komodo IDE's formatters (formatters/)
            formatters.COMMAND: Command(self.format_view,
                                        enabled=lambda: formatters.is_formatting_enabled(self._editor())),
            formatters.COMMAND_BLOCK: Command(self.format_sub_language_block,
                                              enabled=lambda: formatters.is_formatting_enabled(self._editor())),
            "cmd_toolsRx": Command(self._rx_toolkit),
            httpinspector.COMMAND: Command(self._http_inspector),
            # Tools > Code Profiler (profiler/)
            profiler.COMMAND_OPEN: Command(self._open_profiler),
            profiler.COMMAND_OPEN_SAVED: Command(self._open_saved_profile),
            # The Databases pane (dbexplorer/)
            dbexplorer.COMMAND_REFRESH: Command(lambda: self.dbexplorer_pane().refresh_connection()),
            # Tools > Interactive Shell (ishell/)
            "cmd_startInteractiveShell": Command(lambda: self.shells().start()),
            "cmd_toggleInteractiveShell": Command(
                lambda: self.shells().toggle(),
                enabled=lambda: self.shells().find(self.shells().default_language()) is not None
                or self.shells().can_start(self.shells().default_language())),
            **{ishell.start_command(language): Command(
                lambda language=language: self.shells().start(language),
                enabled=lambda language=language: self.shells().can_start(language))
               for language in ishell.LANGUAGES},
            "cmd_dbgInteractiveClearBuffer": Command(
                lambda: self.shells().clear_buffer(),
                enabled=lambda: self.shells().current() is not None),
            "cmd_dbgInteractiveStop": Command(
                lambda: self.shells().stop_current(),
                enabled=lambda: self.shells().current() is not None),
            "cmd_configureInteractiveShell": Command(lambda: self.open_preferences("ishellItem")),
            "cmd_openUnittestDialog": Command(self.open_unittest_dialog),
            "menu_compareFiles": Command(self._compare_files),
            "cmd_toolsRunCommand": Command(lambda: self._runner.show_dialog()),
            # Tools > Macros
            "cmd_macroNew": Command(self._new_macro),
            "cmd_startMacroMode": Command(lambda: self._macro_recorder.start(),
                                          enabled=lambda: self._macro_recorder.mode != macros.RECORDING),
            "cmd_pauseMacroMode": Command(lambda: self._macro_recorder.pause(),
                                          enabled=lambda: self._macro_recorder.mode == macros.RECORDING),
            "cmd_stopMacroMode": Command(lambda: self._macro_recorder.stop(),
                                         enabled=lambda: self._macro_recorder.mode != macros.STOPPED),
            "cmd_executeLastMacro": Command(lambda: self._run_macro(self._macro_recorder.code()),
                                            enabled=self._have_last_macro),
            "cmd_saveMacroToToolbox": Command(self._save_macro_to_toolbox, enabled=self._have_last_macro),
        }
        # Komodo IDE's debugger (cmd_dbg*).
        self._commands.update(self.debugger().commands())
        for command_id, (run_, enabled_) in self.publishing().commands().items():
            self._commands[command_id] = Command(run_, enabled=enabled_)
        for command_id, (run_, enabled_) in self.refactoring().commands().items():
            self._commands[command_id] = Command(run_, enabled=enabled_)
        self._commands.update(self.scc_ui().commands())
        self._commands.update(self.source_control().commands())
        for command_id, url in help_menu.URLS.items():
            self._commands[command_id] = Command(lambda u=url: help_menu.open_url(u))
        for number in range(10):
            # editor.js: quick bookmarks 0-9, numbered markers of the view.
            self._commands[f"cmd_toggleQuickBookmark_{number}"] = Command(
                self._on_editor(editor_commands.toggle_quick_bookmark, number), enabled=has_editor)
            self._commands[f"cmd_goToQuickBookmark_{number}"] = Command(
                self._on_editor(editor_commands.goto_quick_bookmark, number),
                enabled=lambda n=number: editor() is not None
                and editor_commands.quick_bookmark_line(editor(), n) is not None)
        can_open_elsewhere = lambda: (  # noqa: E731  canBeOpenedInAnotherWindow
            isinstance(editor(), CodeEditor) and bool(editor().filepath) and editor().toolbox_item is None)
        self._commands["cmd_openTabInNewWindow"] = Command(self.open_tab_in_new_window, enabled=can_open_elsewhere)
        self._commands["cmd_moveTabToNewWindow"] = Command(lambda: self.open_tab_in_new_window(move=True),
                                                           enabled=can_open_elsewhere)
        for command_id, method in (("cmd_wordPartLeft", "wordPartLeft"), ("cmd_wordPartRight", "wordPartRight"),
                                   ("cmd_wordPartLeftExtend", "wordPartLeftExtend"),
                                   ("cmd_wordPartRightExtend", "wordPartRightExtend")):
            self._commands[command_id] = Command(self._editor_call(method), enabled=has_editor)
        for command_id, up in (("cmd_lineTransposeUp", True), ("cmd_lineTransposeDown", False)):
            self._commands[command_id] = Command(
                self._on_editor(editor_commands.transpose_line, up),
                enabled=lambda: editor() is not None and editor().selections() == 1)
        self._commands["cmd_findNextSelected"] = Command(lambda: self.find_selected(False), enabled=has_editor)
        self._commands["cmd_findPreviousSelected"] = Command(lambda: self.find_selected(True), enabled=has_editor)
        self._commands["cmd_findNextResult"] = Command(lambda: self.jump_to_find_result(1))
        self._commands["cmd_findPreviousResult"] = Command(lambda: self.jump_to_find_result(-1))
        self._commands["cmd_fontZoomReset"] = Command(self._editor_call("setZoom", 0), enabled=has_editor)
        self._commands["cmd_viewPlaces"] = Command(lambda: self.toggle_tab("placesViewbox"))
        self._commands["cmd_toggleOvertype"] = Command(self._editor_call("editToggleOvertype"), enabled=has_editor,
                                                       checked=lambda: editor() is not None and editor().overtype())
        self._commands["cmd_editProperties"] = Command(self.edit_file_properties)
        self._commands["cmd_htmlTagRelocator"] = Command(
            self._on_editor(html_relocator.relocate, lambda message: self.status_bar.showMessage(message, 5000)),
            enabled=lambda: hasattr(editor(), "udl_style_at"))
        self._commands["cmd_viewToolbox"] = Command(lambda: self.toggle_tab("toolbox2viewbox"))
        # toolboxManager.p.js: the selected tools into a zip file.
        self._commands["cmd_toolboxExportPackage"] = Command(
            lambda: self.toolbox_export_zip(), enabled=lambda: bool(self._toolbox_selection()))
        self._commands["cmd_createMappedURI"] = Command(self.create_mapped_uri, enabled=has_file)
        self._commands["cmd_makeSnippetFromSelection"] = Command(self.make_snippet_from_selection,
                                                                 enabled=has_selection)
        self._commands["cmd_rawKey"] = Command(self._raw_key, enabled=has_editor)
        self._commands["cmd_repeatNextCommandBy"] = Command(self._repeat_next, enabled=has_editor)
        for command_id, command in self._pane_and_window_commands().items():
            self._commands.setdefault(command_id, command)
        key_commands = self._editor_key_commands()
        self._editor_key_names = frozenset(key_commands)
        for command_id, command in key_commands.items():
            self._commands.setdefault(command_id, command)
        # ko.commands.doCommand appends to a macro being recorded, and
        # runs a command N times after Repeat Next Keystroke N Times.
        for command_id, command in self._commands.items():
            if command_id not in macros.NOT_RECORDED:
                command.run = (lambda c=command_id, f=command.run:
                               (self._macro_recorder.append_command(c), f())[1])
            if command_id != "cmd_repeatNextCommandBy":
                command.run = lambda f=command.run: [f() for _ in range(self._take_repeat_count())]
        # places.js _placeCommandsToTranslate and the places controller:
        # with the Places tree focused, these keys act on its items.
        selected = lambda: self._places.selected_paths()  # noqa: E731
        for command_id, places_run in (
                ("cmd_cut", lambda: self.places_copy(copying=False)),
                ("cmd_copy", self.places_copy),
                ("cmd_paste", self.places_paste),
                ("cmd_undo", self.places_undo),
                ("cmd_find", self.places_find),
                ("cmd_startIncrementalSearch", self.places_find),
                ("cmd_replaceInFiles", lambda: self.places_find(replace=True)),
                ("cmd_delete", lambda: len(selected()) == 1 and self._places_delete(selected()[0])),
                ("cmd_lineScrollUp", lambda: self._places.go_up()),
                ("cmd_historyBack", lambda: self._places.go_back()),
                ("cmd_historyForward", lambda: self._places.go_forward())):
            command = self._commands.get(command_id)
            if command is not None:
                command.run = (lambda f=command.run, g=places_run:
                               g() if self._places_focused() else f())
        return self._commands

    def _pane_and_window_commands(self):
        """Commands Komodo has for its panes, tab groups and windows that
        no menu item runs: the Open Files and Places gear menus' items,
        focusing a pane, tab N, the other tab group, the next window."""
        commands = {}
        open_files = lambda: self._open_files  # noqa: E731
        for command_id in (*OpenFilesView.COMMANDS, "cmd_openfilesGrouping",
                           "cmd_openfilesTabSorting", "cmd_openfilesReSort"):
            commands[command_id] = Command(
                lambda c=command_id: open_files().run_command(c),
                enabled=lambda c=command_id: open_files().command_enabled(c))
        commands["cmd_toggleOpenFiles"] = Command(lambda: self.toggle_tab("openfilesViewbox"))
        commands["cmd_focusOpenFiles"] = Command(lambda: self.toggle_tab("openfilesViewbox", False))
        for command_id, pane_id in (("cmd_focusProjectPane", "workspace_left_area"),
                                    ("cmd_focusToolboxPane", "workspace_right_area"),
                                    ("cmd_focusBottomPane", "workspace_bottom_area")):
            commands[command_id] = Command(lambda p=pane_id: self.focus_pane(p))
        commands["cmd_togglePanels"] = Command(self.toggle_panels)
        commands["cmd_switchpane"] = Command(self.switch_pane, enabled=lambda: self.tabs.is_split())
        for n in range(1, 10):
            commands[f"cmd_buffer{n}"] = Command(
                lambda n=n: self.select_tab_number(n), enabled=lambda n=n: self.tabs.active.count() >= n)
        commands["cmd_nextWindow"] = Command(lambda: self.focus_other_window(1))
        commands["cmd_previousWindow"] = Command(lambda: self.focus_other_window(-1))
        commands["cmd_findPrevResult"] = Command(lambda: self.jump_to_find_result(-1))
        commands["cmd_startIncrementalSearchBackwards"] = Command(
            lambda: self._isearch_bar.start(self._editor(), backwards=True),
            enabled=lambda: isinstance(self._editor(), CodeEditor))
        commands["cmd_viewAsGuessedLanguage"] = Command(
            self._set_guessed_language, enabled=lambda: isinstance(self._editor(), CodeEditor))
        commands["cmd_helpShowKeybindings"] = Command(self.show_keybindings)
        commands["cmd_helpKomodoMailLists"] = Command(lambda: QDesktopServices.openUrl(
            QUrl(help_menu.TAGS["mailLists"])))
        commands["cmd_helpContactUs"] = Command(lambda: QDesktopServices.openUrl(
            QUrl(help_menu.TAGS["contactus"])))
        # The minimap's own commands (views.p.js).
        has_minimap = lambda: minimap.is_visible(self._editor()) if isinstance(  # noqa: E731
            self._editor(), CodeEditor) else False

        def minimap_zoom(delta=None):
            mini = getattr(self._editor(), "minimap", None)
            if mini is not None:
                mini.setZoom(minimap.DEFAULT_ZOOM if delta is None else mini.zoom() + delta)

        def minimap_hide():
            editor = self._editor()
            if isinstance(editor, CodeEditor):
                editor.prefs.set(minimap.PREF, False)
                minimap.set_visible(editor, False)
        commands["cmd_minimap_fontZoomIn"] = Command(lambda: minimap_zoom(1), enabled=has_minimap)
        commands["cmd_minimap_fontZoomOut"] = Command(lambda: minimap_zoom(-1), enabled=has_minimap)
        commands["cmd_minimap_fontZoomReset"] = Command(minimap_zoom, enabled=has_minimap)
        commands["cmd_minimap_hide"] = Command(minimap_hide, enabled=has_minimap)
        commands.update(self._places_commands())
        commands.update(self._more_editor_commands())
        return commands

    def _more_editor_commands(self):
        """editor.js and koLanguageCommandHandler commands with no menu
        item: Rename Tag, more carets, the colour picker, the internal
        browser preview and back to its source, the breadcrumbs' menu and
        the alternate (proportional) font."""
        editor = self._editor
        code_editor = lambda: isinstance(editor(), CodeEditor)  # noqa: E731
        message = lambda text: self.notifier.send(text, "editor", priority="warning")  # noqa: E731

        def local_file():
            ed = editor()
            return isinstance(ed, CodeEditor) and bool(ed.filepath) and not remotefiles.is_remote(ed.filepath)

        def font_fixed():
            ed = editor()
            if isinstance(ed, CodeEditor):
                ed.prefs.set("editUseAlternateFaceType", not ed.alternate_face())

        def focus_source():
            view = self.tabs.currentWidget()
            source = getattr(view, "source", None)
            if source is not None and self.tabs.indexOf(source) >= 0:
                self.tabs.setCurrentWidget(source)
                QWidget.setFocus(source)

        return {
            "cmd_rename_tag": Command(lambda: self._on_editor(tag_match.rename_tag, message)(),
                                      enabled=lambda: code_editor() and tag_match.xml_rules(
                                          editor(), editor().currentPos()) is not None),
            "cmd_addNextSubstringToCaretSet": Command(
                self._on_editor(editor_keys.add_next_substring_to_caret_set),
                enabled=lambda: code_editor() and editor_keys.caret_set_allowed(editor())),
            "cmd_wrapSelectionWithCarets": Command(self._on_editor(editor_keys.wrap_selection_with_carets),
                                                   enabled=code_editor),
            "cmd_launchColorPicker": Command(self._on_editor(hyperlinks.launch_color_picker), enabled=code_editor),
            "cmd_browserPreviewInternal": Command(
                lambda: self._browser_preview(internal=preview.OTHER_GROUP), enabled=local_file),
            "cmd_browserPreviewInternalSameTabGroup": Command(
                lambda: self._browser_preview(internal=preview.SAME_GROUP), enabled=local_file),
            "cmd_focusSource": Command(focus_source),
            "cmd_openCrumbMenu": Command(lambda: self.status_bar.breadcrumbs.open_crumb_menu()),
            "cmd_fontFixed": Command(font_fixed, enabled=code_editor),
            # Dead in Komodo 12.10; here it drops the snippet fields left
            # in the buffer (tabstops.clearTabstopInfo).
            "cmd_tabstopClear": Command(lambda: tabstops.clear_info(editor()), enabled=code_editor),
        }

    def _places_commands(self):
        """placeController.js: the Places tools menu and the tree's
        context menu items as commands, acting on the selected items."""
        places = lambda: self._places  # noqa: E731
        selected = lambda: self._places.selected_paths()  # noqa: E731
        one_selected = lambda: len(selected()) == 1  # noqa: E731
        local = lambda: not self._places.is_remote()  # noqa: E731
        from qtedit import places as places_module
        commands = {
            "cmd_openDirectory": Command(lambda: places().open_directory()),
            "cmd_openRemoteDirectory": Command(lambda: places().open_remote_directory()),
            "cmd_findInPlace": Command(lambda: self.places_find(), enabled=local),
            "cmd_replaceInPlace": Command(lambda: self.places_find(replace=True), enabled=local),
            "cmd_renamePlace_File": Command(lambda: self._places_rename(selected()[0]), enabled=one_selected),
            "cmd_deletePlaceItem": Command(lambda: self._places_delete(selected()[0]), enabled=one_selected),
            "cmd_places_showInFinder": Command(lambda: self._show_in_file_manager(
                selected()[0] if one_selected() else places().place()), enabled=local),
            "cmd_places_goUpOneFolder": Command(
                lambda: places().go_up(), enabled=lambda: places().parent_place() is not None),
            "cmd_goPreviousPlace": Command(lambda: places().go_back(), enabled=lambda: bool(places().history.prev)),
            "cmd_goNextPlace": Command(lambda: places().go_forward(),
                                       enabled=lambda: bool(places().history.forward)),
            "cmd_places_showFileIcons": Command(
                lambda: places()._toggle_icons(not places().tree.delegate.show_icons),
                checked=lambda: places().tree.delegate.show_icons),
            "cmd_places_singleClickExpand": Command(
                lambda: places()._toggle_single_click(not places().tree.single_click_expand),
                checked=lambda: places().tree.single_click_expand),
            "cmd_placeView_defaultView": Command(lambda: places()._set_view(places_module.VIEW_DEFAULT)),
            "cmd_placeView_currentProject": Command(
                lambda: places()._set_view(places_module.VIEW_CURRENT_PROJECT),
                enabled=lambda: self._project is not None),
            "cmd_placeView_viewAll": Command(lambda: places()._set_view(places_module.VIEW_ALL)),
            "cmd_placeView_customView": Command(lambda: places().manage_views()),
            "cmd_placeView_sortNatural": Command(lambda: places()._set_sort(places_module.SORT_NATURAL)),
            "cmd_placeView_sortAscending": Command(lambda: places()._set_sort(places_module.SORT_ASCENDING)),
            "cmd_placeView_sortDescending": Command(lambda: places()._set_sort(places_module.SORT_DESCENDING)),
            "cmd_sortProjectsAscending": Command(lambda: self.sort_projects(1),
                                                 enabled=lambda: self._places.projects_tree.model() is not None),
            "cmd_sortProjectsDescending": Command(lambda: self.sort_projects(-1),
                                                  enabled=lambda: self._places.projects_tree.model() is not None),
        }
        return commands

    def _show_in_file_manager(self, path):
        QDesktopServices.openUrl(QUrl.fromLocalFile(path if os.path.isdir(path) else os.path.dirname(path)))

    def sort_projects(self, direction):
        """PlacesProjectManager.sortProjects: the projects tree by name,
        ascending (1) or descending (-1); every window keeps the
        direction (project_sort_direction, bug 89283)."""
        get_global_prefs().set(PROJECT_SORT_PREF, direction)
        self._show_project_tree()

    def focus_pane(self, pane_id):
        """ko.uilayout.focusPane: the pane's current widget, shown and
        focused."""
        widget_id = self._panes[pane_id].current_widget_id()
        if widget_id is not None:
            self.toggle_tab(widget_id, collapse_if_focused=False)

    def toggle_panels(self):
        """do_cmd_togglePanels: any side pane shown hides them all, else
        all are shown."""
        panes = [self.left_pane, self.bottom_pane, self.right_pane]
        any_visible = any(p.isVisible() for p in panes)
        focus = QApplication.focusWidget()
        if any_visible and focus is not None and any(p.isAncestorOf(focus) for p in panes):
            self._return_focus_to_editor()
        for pane in panes:
            pane.setVisible(not any_visible)

    def switch_pane(self):
        """do_cmd_switchpane: the other tab group's current view."""
        other = self.tabs.other_group(self.tabs.active)
        widget = other.currentWidget()
        if widget is not None:
            self.tabs.activate_group_of(widget)
            QWidget.setFocus(widget)

    def select_tab_number(self, n):
        """do_cmd_buffer<n>: the n-th tab of the current tab group."""
        group = self.tabs.active
        if group.count() >= n:
            group.setCurrentIndex(n - 1)
            widget = group.currentWidget()
            if widget is not None:
                QWidget.setFocus(widget)

    def focus_other_window(self, step):
        """ko.windowManager.focusNextWindow / focusPreviousWindow."""
        opened = windows.open_windows()
        if len(opened) <= 1 or self not in opened:
            return None
        target = opened[(opened.index(self) + step) % len(opened)]
        target.raise_()
        target.activateWindow()
        return target

    def show_keybindings(self):
        """ko.browse.showKeybindings: the current scheme's keys as an HTML
        table, opened in the browser."""
        text = keybindings.key_table_html(get_global_prefs().get(keybindings.PREF) or "Default",
                                          keybindings.current())
        fd, path = tempfile.mkstemp(suffix=".html", prefix="komodo-keys-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        return path

    def _editor_key_commands(self):
        """The editor commands that are keys in Komodo (editor_keys)."""
        editor = self._editor
        on = self._on_editor
        message = lambda text: self.status_bar.showMessage(text, 5000)  # noqa: E731
        note = lambda: self._history.note_curr_loc(editor())  # noqa: E731

        def simple(command_id, method):
            def run():
                ed = editor()
                if ed is None:
                    return
                if command_id in editor_keys.LOCATION_SAVING:
                    note()
                getattr(ed, method)()
            return Command(run, enabled=lambda: editor() is not None)

        commands = {c: simple(c, m) for c, m in editor_keys.SIMPLE.items()}

        def newline(style=None, continue_comments=False):
            def run():
                ed = editor()
                if ed is not None:
                    indentation.newline(ed, ed.indent_rules(), style,
                                        ed.prefs.get("editAutoIndentStyle") or "smart",
                                        continue_comments)
                    ed.scrollCaret()
            return run

        def back_smart():
            ed = editor()
            if ed is not None:
                soft_chars.before_backspace(ed)
                indentation.back_smart(ed, bool(ed.prefs.get("editBackspaceDedents")))
                ed.scrollCaret()

        can_paste = lambda: editor() is not None and bool(editor().canPaste())  # noqa: E731
        one_selection = lambda: editor() is not None and editor().selections() == 1  # noqa: E731
        commands.update({
            "cmd_home": Command(lambda: on(editor_keys.home, bool(
                self._view_pref("editHomeKeyFavorsFirstNonSpace", True)))()),
            "cmd_selectHomeAbsolute": Command(on(editor_keys.select_home_absolute)),
            "cmd_selectWordUnderCursor": Command(on(editor_keys.select_word_under_cursor)),
            "cmd_wordLeftSameLine": Command(on(editor_keys.word_left_same_line)),
            "cmd_wordRightSameLine": Command(on(editor_keys.word_right_same_line)),
            "cmd_selectWordLeftSameLine": Command(on(editor_keys.select_word_left_same_line)),
            "cmd_selectWordRightSameLine": Command(on(editor_keys.select_word_right_same_line)),
            "cmd_wordPartLeftSameLine": Command(on(editor_keys.word_part_left_same_line)),
            "cmd_wordPartRightSameLine": Command(on(editor_keys.word_part_right_same_line)),
            "cmd_wordPartLeftExtendSameLine": Command(on(editor_keys.word_part_left_extend_same_line)),
            "cmd_wordPartRightExtendSameLine": Command(on(editor_keys.word_part_right_extend_same_line)),
            "cmd_lineDelete": Command(on(editor_keys.line_delete)),
            "cmd_pasteAndSelect": Command(on(editor_keys.paste_and_select), enabled=can_paste),
            "cmd_tabAwarePaste": Command(on(editor_keys.tab_aware_paste), enabled=can_paste),
            "cmd_lineDuplicateUp": Command(on(editor_keys.line_duplicate, False), enabled=one_selection),
            "cmd_lineDuplicateDown": Command(on(editor_keys.line_duplicate, True), enabled=one_selection),
            "cmd_inlineSelectionDuplicateLeft": Command(on(editor_keys.inline_selection_duplicate, False)),
            "cmd_inlineSelectionDuplicateRight": Command(on(editor_keys.inline_selection_duplicate, True)),
            "cmd_transpose": Command(on(editor_keys.transpose, message)),
            "cmd_transposeWords": Command(on(editor_keys.transpose_words, message)),
            "cmd_killLine": Command(on(editor_keys.kill_line)),
            "cmd_backSmart": Command(back_smart),
            "cmd_newline": Command(newline()),
            "cmd_newlineExtra": Command(newline(continue_comments=True)),
            "cmd_newlineBare": Command(newline("none")),
            "cmd_newlineSame": Command(newline("plain")),
            "cmd_newlinePrevious": Command(lambda: on(editor_keys.newline_previous, newline())()),
            "cmd_openLine": Command(on(editor_keys.open_line)),
            "cmd_splitLine": Command(on(editor_keys.split_line)),
            "cmd_deleteBlankLines": Command(on(editor_keys.delete_blank_lines)),
            "cmd_indent_always": Command(lambda: on(
                editor_keys.shift_always, 1, self._indent)()),
            "cmd_dedent_always": Command(lambda: on(
                editor_keys.shift_always, -1, lambda: self._commands["cmd_dedent"].run(),
                bool(self._view_pref("repositionCaretAfterTab")))()),
            "cmd_transientMarkSet": Command(on(editor_keys.mark_set, message)),
            "cmd_transientMarkPop": Command(on(editor_keys.mark_pop, message)),
            "cmd_transientMarkMoveBack": Command(on(editor_keys.mark_move_back, note)),
            "cmd_transientMarkExchangeWithPoint": Command(on(editor_keys.mark_exchange, message, note)),
            "cmd_cutRegion": Command(on(editor_keys.cut_region)),
            "cmd_copyRegion": Command(on(editor_keys.copy_region)),
        })
        return commands

    def editor_key_command(self, event):
        """The editor command a key press in an editor runs under the
        current scheme instead of what the key does by itself, or None."""
        label = editor_keys.key_label(event)
        if not label:
            return None
        self._komodo_commands()
        scheme = keybindings.current()
        cache = getattr(self, "_editor_key_cache", None)
        if cache is None or cache[0] is not scheme:
            cache = self._editor_key_cache = (
                scheme, editor_keys.single_keystrokes(scheme, self._editor_key_names))
        return cache[1].get(label)

    def run_editor_key(self, event):
        """CodeEditor.keyPressEvent's first step: True when the scheme
        bound the key to an editor command, which then ran."""
        command_id = self.editor_key_command(event)
        if command_id is None:
            return False
        command = self._komodo_commands()[command_id]
        if command.enabled is None or command.enabled():
            command.run()
        return True

    def _raw_key(self):
        editor = self._editor()
        if editor is not None:
            key_modes.RawKeyMode(editor)
            QWidget.setFocus(editor)

    def _repeat_next(self):
        """repeatController.do_cmd_repeatNextCommandBy; pressed again
        while counting, it multiplies the count."""
        mode = getattr(self, "_repeat_mode", None)
        if mode is not None and mode.active:
            mode.multiply()
            return
        editor = self._editor()
        if editor is None:
            return
        self._repeat_mode = key_modes.RepeatMode(editor, int(get_global_prefs().get(
            "defaultRepeatFactor", key_modes.DEFAULT_REPEAT_FACTOR) or key_modes.DEFAULT_REPEAT_FACTOR))
        self._repeat_mode.message.connect(lambda msg: self.status_bar.showMessage(msg, 4000))
        self._repeat_mode.notify()
        QWidget.setFocus(editor)

    def _take_repeat_count(self):
        mode = getattr(self, "_repeat_mode", None)
        if mode is None or not mode.active:
            return 1
        self._repeat_mode = None
        return mode.take_count()

    def _have_last_macro(self):
        return self._macro_recorder.mode == macros.STOPPED and bool(self._macro_recorder.current_macro)

    def _run_macro(self, code, name=None):
        """executeMacro on code without a toolbox item: the macro being
        recorded or the last one (Komodo JavaScript)."""
        self._execute_macro_code(code, "javascript", name=name)

    def run_macro_item(self, item, editor=None, subject=None):
        """ko.projects.executeMacro: the toolbox macro `item`; True when
        it answers true (a trigger macro cancelling). An async macro runs
        after a moment and answers False, as in Komodo."""
        language = (item.data.get("language") or "JavaScript").lower()
        is_async = str(item.data.get("async", "")).lower() in ("1", "true")
        if self._macro_recorder.mode == macros.RECORDING:
            is_async = False  # bug 79081
        if is_async and (language == "javascript" or subject is not None):
            QTimer.singleShot(10, self, lambda: self._execute_macro_code(
                item.value, language, item, editor, subject))
            return False
        return self._execute_macro_code(item.value, language, item, editor, subject)

    def _macro_host(self):
        return macro_api.MacroHost(
            run_command=self._macro_command,
            open_uri=self._open_macro_uri,
            toolbox_trees=self._toolbox_trees,
            current_editor=self._editor,
            editors=lambda: [w for w in (self.tabs.widget(i) for i in range(self.tabs.count()))
                             if isinstance(w, CodeEditor)],
            editor_title=lambda editor: self.tabs.tabText(self.tabs.indexOf(editor)),
            save_editor=self._save_editor,
            set_language=self.set_view_language,
            global_prefs=get_global_prefs(),
            project=self._project,
            parent=self,
            brace_match=editor_commands.brace_match,
            status_message=lambda message, timeout=5000: self.status_bar.showMessage(message, timeout),
            add_tool=self._add_tool_from_macro,
            project_prefs=getattr(self, "_project_prefs", None) if self._project is not None else None,
            add_mapped_uri=lambda uri, path=None: self.add_mapped_uri(uri, path))

    def _render_snippet_ejs(self, editor):
        """The EJS renderer of snippets inserted into `editor`
        (peSnippet.js _textFromEJSTemplate)."""
        def render(text):
            api = macro_api.KomodoAPI(self._macro_host(), None, editor)
            return js_macros.render_ejs(text, api, "snippet")
        return render

    def _add_tool_from_macro(self, data):
        """ko.toolbox2.addItem from a macro: into the global toolbox."""
        path = toolbox_model.write_data(self._toolbox_root, data)
        self._refresh_toolbox()
        return path

    def _macro_command(self, command_id):
        """ko.commands.doCommand from a macro: the editor's movement and
        deletion commands too, as the recorded-macro player has them."""
        editor = self._editor()
        if command_id in macros.EDITOR_COMMANDS and editor is not None:
            getattr(editor, macros.EDITOR_COMMANDS[command_id])()
        else:
            self._run_command_id(command_id)

    def _open_macro_uri(self, uri):
        """komodo.openURI / ko.open.URI."""
        path = mapped_uris.uri_to_local_path(uri) if uri.startswith("file:") else uri
        self.open_file(path)

    def _execute_macro_code(self, code, language, item=None, editor=None, subject=None, name=None):
        """_executeMacro: run the macro with recording suspended; errors
        are reported, not answered as true (a broken presave macro
        mustn't keep files from being saved)."""
        name = item.name if item is not None else name
        target = editor if isinstance(editor, CodeEditor) else self._editor()
        self._macro_recorder.suspend()
        try:
            if language == "python":
                api = macro_api.KomodoAPI(self._macro_host(), item, target,
                                          subject=subject, topic=None if subject is None else "")
                return bool(macro_api.run_python(code, api, name))
            if language != "javascript":
                raise macros.MacroError(f"Userscripts written in '{language}' aren't supported.")
            if macros.is_recording(code):
                return macros.run(code, target, lambda command_id: self._run_command_id(command_id),
                                  focus=lambda: target is not None and QWidget.setFocus(target))
            api = macro_api.KomodoAPI(self._macro_host(), item, target,
                                      subject=subject, topic=None if subject is None else "")
            return js_macros.run(code, api, name, invoke_tool=self.invoke_tool)
        except macros.MacroError as exc:
            title = f"There was a problem executing the userscript: {name}" if name else \
                "There was a problem executing the userscript."
            alert(get_global_prefs(), title, str(exc), parent=self)
            return False
        finally:
            self._macro_recorder.resume()

    def call_hooked_macros(self, trigger, editor=None):
        """MacroEventHandler.callHookedMacros: run the toolbox macros
        hooked to `trigger` (unless triggering_macros_enabled is off),
        on `editor` if given (for trigger_postclose, the closed file's
        path); True as soon as one returns true, which cancels a save,
        close or shutdown."""
        if not get_global_prefs().get("triggering_macros_enabled"):
            return False
        if trigger == "trigger_postopen" and not getattr(self, "_macros_started", False):
            return False  # run once the window is up
        if getattr(self, "_trigger_trees", None) is None:
            self._trigger_trees = self._abbreviation_trees()
        for item in toolbox_model.hooked_macros(self._trigger_trees, trigger):
            target = editor if isinstance(editor, CodeEditor) else None
            subject = None
            if editor is not None:
                subject = macro_api.View(self._macro_host(), editor) if target is not None else editor
            if self.run_macro_item(item, target, subject):
                return True
        return False

    def _edit_macro_properties(self, item):
        """macroProperties.xul: language, Run in background, triggers."""
        dialog = MacroPropertiesDialog(item, self)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                fields = dialog.fields()
                toolbox_model.set_item_fields(item.path, fields)
                item.data.update(fields)
                for i in range(self.tabs.count()):
                    editor = self.tabs.widget(i)
                    if editor.toolbox_item is not None and editor.toolbox_item.path == item.path:
                        editor.toolbox_item.data.update(fields)
                        editor.set_lexer_by_name(fields["language"])  # SwitchLanguage
                self._refresh_toolbox()
        finally:
            dialog.deleteLater()

    def _run_command_id(self, command_id):
        command = self._komodo_commands().get(command_id)
        if command is None:
            raise macros.MacroError(f"qtedit has no command {command_id}.")
        if command.enabled is None or command.enabled():
            command.run()

    def _save_macro_to_toolbox(self):
        """MacroRecorder.saveToToolbox: a JavaScript macro tool."""
        name = prompt("Enter name for new macro:", "", "Macro Name", parent=self)
        if not name:
            return
        toolbox_model.create_item(self._toolbox_root, name, toolbox_model.MACRO, self._macro_recorder.code())
        self._refresh_toolbox()
        self.pane_with("toolbox2viewbox").show_widget("toolbox2viewbox")

    def _new_macro(self):
        """Tools > Macros > New Macro...: an empty macro tool, opened for editing."""
        name = prompt("Enter name for new macro:", "New Macro", "Macro Name", parent=self)
        if not name:
            return
        path = toolbox_model.create_item(self._toolbox_root, name, toolbox_model.MACRO, "")
        self._refresh_toolbox()
        self.pane_with("toolbox2viewbox").show_widget("toolbox2viewbox")
        item = toolbox_model._parse_item(path)
        if item is not None:
            self._open_snippet_editor(item)

    def commando(self):
        """This window's Commando panel, made on first use."""
        if getattr(self, "_commando", None) is None:
            self._commando = commando.Commando(self, get_global_prefs(), commando_scopes.default_scopes())
        return self._commando

    def command_keys(self, command_id):
        """The command's first keybinding, as a QKeySequence string."""
        labels = keybindings.current().active_keys(command_id)
        return keybindings.to_qt(labels[0]).toString() if labels else ""

    def _build_toolbar(self):
        """#main-toolboxrow: Komodo's standard toolbar buttons and the
        workspace pane toggles, each with the glyph its CSS class or id
        gets in the skin."""
        commands = self._komodo_commands()
        if not any(b.id == side_buttons.LINT_ID for b in toolbar_module.DYNAMIC):
            side_buttons.register()
        if not any(b.id == publishing_window.DYNAMIC_BUTTON_ID for b in toolbar_module.DYNAMIC):
            publishing_window.register_dynamic_button()
        toolbar = KomodoToolbar(get_global_prefs(), commands, checked={
            "toggleLeftPane": self.left_pane.isVisible,
            "toggleBottomPane": self.bottom_pane.isVisible,
            "toggleRightPane": self.right_pane.isVisible,
        }, menus={
            "historyRecentLocations": self._fill_recent_locations_menu,
            "tabPicker": self._fill_tabs_and_sidebars_menu,
            "buttonInteractiveShell": self._fill_shell_button_menu,
            "buttonCodeProfiler": self._fill_profiler_button_menu,
            perldevkit.TOOLBAR_BUTTON_ID: lambda m: perldevkit.fill_toolbar_menu(m, self._komodo_commands()),
            tcldevkit.TOOLBAR_BUTTON_ID: lambda m: tcldevkit.fill_toolbar_menu(m, self._komodo_commands()),
        }, parent=self)
        self._toolbar = toolbar
        # UpdateToolbarVisibility: the Dev Kits' buttons show by default
        # while they are installed.
        perldevkit.update_toolbar_visibility(self)
        tcldevkit.update_toolbar_visibility(self)
        self.notifier = notify.Notifier(
            self, box=lambda: (toolbar.notification_box
                               if toolbar.notification_box.isVisibleTo(self) else None),
            area=lambda: self._editor_deck, editor=self._editor)
        self.status_bar.message_sent.connect(self._status_message)
        toolbar.notification_box.set_default_text("Go to Anything")
        toolbar.notification_box.notifications_requested.connect(
            lambda: self.toggle_tab(notifications_pane.WIDGET_ID))
        toolbar.notification_box.clicked.connect(lambda: self.commando().show_commando(quick=True))
        # #unifiedMenuButton: the menus in one popup while the menubar is hidden.
        self._unified_menu = unified_menu.UnifiedMenuPopup(self)
        self._unified_menu.about_to_show.connect(self._fill_unified_menu)
        self._unified_menu.triggered.connect(self._track_menu_item)
        self._unified_menu.about_to_hide.connect(lambda: (
            self._menu_builder._reenable(self._unified_menu.primary),
            self._menu_builder._reenable(self._unified_menu.secondary)))
        self.menuBar().triggered.connect(self._track_menu_item)
        button = QToolButton()
        button.setObjectName("unifiedMenuButton")
        button.setToolTip("Menu")
        button.setIcon(icons.glyph("\ue902", 24))
        button.clicked.connect(lambda: self._unified_menu.popup_below(button))
        self._unified_menu_button = button
        self._unified_menu_action = toolbar.add_trailing_widget(button)
        self.addToolBar(toolbar)
        self._set_menubar_visibility(get_global_prefs().get(MENUBAR_PREF, True))
        self._chromeless = chromeless.Chromeless(self, toolbar, get_global_prefs())
        self._chromeless.apply()

    def customize(self):
        """ko.uilayout.customize: the customize page in place of the
        editor, every pane open, the toolbars faded until Done."""
        if self._customize_view is not None:
            return
        from qtedit.customize import CustomizeView
        self._customize_view = CustomizeView(get_global_prefs(), self._toolbar)
        self._customize_view.done.connect(self._customize_complete)
        self._editor_deck.addWidget(self._customize_view)
        self._editor_deck.setCurrentWidget(self._customize_view)
        self._customize_state = {pane_id: pane.isVisible() for pane_id, pane in self._panes.items()}
        for pane in self._panes.values():
            pane.setVisible(True)
            pane.set_customizing(True)
            pane.widget_dropped.connect(self._on_widget_dropped)
        # :root[customizing="true"] #main-toolboxrow { opacity: 0.2 }
        effect = QGraphicsOpacityEffect(self._toolbar)
        effect.setOpacity(0.2)
        self._toolbar.setGraphicsEffect(effect)

    def _customize_complete(self):
        """_customizeComplete: back to the editor, the panes that were
        closed before closed again, the layout saved."""
        view, self._customize_view = self._customize_view, None
        if view is None:
            return
        self._editor_deck.setCurrentWidget(self.tabs)
        self._editor_deck.removeWidget(view)
        view.deleteLater()
        for pane in self._panes.values():
            pane.set_customizing(False)
            pane.widget_dropped.disconnect(self._on_widget_dropped)
        for pane_id, shown in self._customize_state.items():
            if not shown:
                self._panes[pane_id].setVisible(False)
        self._save_pane_layout()
        self._toolbar.setGraphicsEffect(None)
        self._save_workspace()

    def _on_widget_dropped(self, widget_id):
        pane = self.sender()
        if pane is not None:
            self.move_widget(widget_id, pane)

    def _update_shell_menu(self):
        """DBG_UpdateIShellToolbarButton: the toggle names the default
        language."""
        action = self._menu_builder.actions.get("cmd_toggleInteractiveShell")
        if action is not None:
            label = f"{ishell.TOGGLE_LABEL} ({self.shells().default_language()})"
            keys = action.text().partition("\t")[2]
            action.setText(f"{label}\t{keys}" if keys else label)

    def _fill_shell_button_menu(self, menu):
        """buttonInteractiveShellPopup: the toggle (naming the default
        language, DBG_UpdateIShellToolbarButton) and a new shell per
        language, each enabled when its interpreter is found."""
        shells = self.shells()
        language = shells.default_language()
        toggle = menu.addAction(f"{ishell.TOGGLE_LABEL} ({language})")
        toggle.triggered.connect(lambda: self._run_command_id("cmd_toggleInteractiveShell"))
        menu.addSeparator()
        for name in ishell.MENU_ORDER:
            action = menu.addAction(ishell.LANGUAGES[name].label)
            action.setEnabled(shells.can_start(name))
            action.triggered.connect(lambda _c=False, n=name: self._run_command_id(ishell.start_command(n)))

    def _fill_profiler_button_menu(self, menu):
        """The Code Profiler button's popup (profiler-overlay.xul)."""
        for label, tooltip, command_id in (
                ("Open Profile", "Open an existing code profile data file.", profiler.COMMAND_OPEN_SAVED),
                ("Start Code Profiling", "Start Code Profiling", profiler.COMMAND_PROFILE)):
            action = menu.addAction(label)
            action.setToolTip(tooltip)
            command = self._commands.get(command_id)
            action.setEnabled(command is not None and (command.enabled is None or bool(command.enabled())))
            action.triggered.connect(lambda _c=False, c=command_id: self._run_command_id(c))

    def _fill_recent_locations_menu(self, menu):
        """history.js init_popup_menu_recent_locations: forward locations,
        the current one (checked), then back locations."""
        locs, current = self._history.recent_locations(self._editor())
        for index, loc in enumerate(locs):
            if loc is None:
                continue
            if isinstance(loc.key, str):
                name = os.path.basename(loc.key)
            else:
                name = getattr(loc.key, "tab_title", "Untitled")
            action = menu.addAction(f"{name}:{loc.line + 1}".replace("&", "&&"))
            delta = current - index
            if delta == 0:
                action.setCheckable(True)
                action.setChecked(True)
                action.setToolTip("Stay at the current location")
            elif delta > 0:
                action.setToolTip("Go forward to this location")
                action.triggered.connect(
                    lambda _c=False, n=delta: self._history.go_forward(self._editor(), n))
            else:
                action.setToolTip("Go back to this location")
                action.triggered.connect(
                    lambda _c=False, n=-delta: self._history.go_back(self._editor(), n))
        menu.setToolTipsVisible(True)

    def _fill_unified_menu(self):
        """cloneUnifiedMenuItems: File's items in the primary pane, the
        other menus in the secondary one, then the recently used items
        (UpdateUnifiedMenuMru)."""
        tops = [a for a in self.menuBar().actions() if a.menu() is not None]
        primary = []
        if tops:
            file_menu = tops[0].menu()
            file_menu.aboutToShow.emit()  # File's dynamic and enabled states
            primary = file_menu.actions()
        actions = self._menu_builder.actions
        mru = [actions[i] for i in unified_menu.mru_ids(get_global_prefs())
               if i in actions and actions[i].isVisible()]
        self._unified_menu.fill(primary, tops[1:], mru)
        self._menu_builder._refresh(self._unified_menu.secondary)

    def _track_menu_item(self, action):
        """MruMenusAddItem: a menubar item that was used."""
        command_id = action.data()
        if isinstance(command_id, str) and self._menu_builder.actions.get(command_id) is action:
            unified_menu.add_mru(get_global_prefs(), command_id)

    def _set_menubar_visibility(self, showing):
        """uilayout.setMenubarVisibility."""
        self.menuBar().setVisible(showing)
        self._unified_menu_action.setVisible(not showing)
        # A hidden menubar's shortcuts don't fire; the window holds them then.
        leaves = []
        pending = [a for a in self.menuBar().actions()]
        while pending:
            action = pending.pop()
            if action.menu() is not None:
                pending.extend(action.menu().actions())
            elif not action.shortcut().isEmpty():
                leaves.append(action)
        for action in leaves:
            if showing:
                self.removeAction(action)
            else:
                self.addAction(action)

    def _toggle_menubar(self):
        showing = not self.menuBar().isVisible()
        get_global_prefs().set(MENUBAR_PREF, showing)
        self._set_menubar_visibility(showing)

    def _fill_tabs_and_sidebars_menu(self, menu):
        """ko.widgets.updateMenu: each pane's widgets in tab order,
        separated by pane; picking one shows it."""
        for pane in (self.left_pane, self.right_pane, self.bottom_pane):
            for widget_id, label in pane.visible_widgets():
                action = menu.addAction(label)
                action.triggered.connect(
                    lambda _c=False, p=pane, w=widget_id: p.show_widget(w))
            menu.addSeparator()
        actions = menu.actions()
        if actions and actions[-1].isSeparator():
            menu.removeAction(actions[-1])

    def _fill_view_as_language_menu(self, menu):
        """uilayout.updateViewAsLanguageMenu: the language hierarchy with
        the current view's language checked, then "Reset to best guess"
        (cmd_viewAsGuessedLanguage, enabled for editor views)."""
        editor = self._editor()
        current = editor.language_name() if editor is not None else None
        language_menu.fill_view_as_menu(
            menu, current, self._set_language,
            on_reset=self._set_guessed_language if editor is not None else None,
            prefs=get_global_prefs())

    def _set_language(self, name):
        """viewManager.do_ViewAs."""
        editor = self._editor()
        if editor is not None:
            self.set_view_language(editor, name)

    def _lint_now(self):
        """cmd_lintNow: ko.lint.doRequest(true)."""
        editor = self._editor()
        if isinstance(editor, CodeEditor) and editor.lint is not None:
            if editor.prefs.get("lintClearOnTextChange"):
                editor.lint.clear()
            editor.lint.issue(always=True)

    def _lint_clear(self):
        """cmd_lintClearResults."""
        editor = self._editor()
        if isinstance(editor, CodeEditor) and editor.lint is not None:
            editor.lint.clear()

    def _next_lint_result(self):
        """cmd_nextLintResult: ko.lint.jumpToNextLintResult."""
        editor = self._editor()
        if not isinstance(editor, CodeEditor) or editor.lint is None:
            return
        buffer = editor.lint
        if buffer.error:
            QMessageBox.information(self, "Komodo", buffer.error)
        elif buffer.results is None:
            self.status_bar.showMessage("Running syntax check...", 5000)
            buffer.issue()
        elif not len(buffer.results):
            self.status_bar.showMessage("There are no syntax errors.", 5000)
        else:
            pos = editor.currentPos()
            line = editor.lineFromPosition(pos)
            column = editor.countCharacters(editor.positionFromLine(line), pos)
            result = buffer.results.next_result(line + 1, column + 1)
            target = lint.position_at_char(editor, editor.positionFromLine(result.line_start - 1),
                                           result.column_start - 1)
            editor.ensureVisibleEnforcePolicy(result.line_start - 1)
            editor.gotoPos(target)

    def set_view_language(self, editor, name):
        if not editor.set_komodo_language(name):
            editor.set_lexer_by_name(name)
        # koDocumentBase.set_language: the file keeps it.
        editor.prefs.set("language", name)
        editor.guess_indentation()  # _setLangPrefs
        editor.relint("language changed")
        self._update_tab_icon(editor)
        self.status_bar.refresh()
        if self._ui_started():
            addons.manager().emit("current_view_language_changed", self, editor)

    def _set_guessed_language(self):
        """do_ViewAs(''): the language Komodo would pick for the file."""
        editor = self._editor()
        if editor is not None:
            self.reset_view_language(editor)

    def reset_view_language(self, editor):
        name = editor.filepath or self.tabs.tabText(self.tabs.indexOf(editor))
        editor.prefs.delete("language")
        editor.set_lexer_for_filename(name, editor.current_text())
        editor.guess_indentation()
        editor.relint("language changed")
        self._update_tab_icon(editor)
        self.status_bar.refresh()

    def _edit_file_prefs(self):
        """viewManager.do_cmd_editPrefsCurrent: File Preferences for the
        current view's own prefs."""
        editor = self._editor()
        if not isinstance(editor, CodeEditor):
            return
        file_prefs.open_dialog(self, "view", editor.prefs, view=editor).exec()
        QWidget.setFocus(editor)

    def _edit_project_prefs(self, project=None):
        """cmd_projectProperties: Project Preferences (of the current
        project, or another open one)."""
        project = project or self._project
        prefs = next((ps for pr, ps in getattr(self, "_all_project_prefs", []) if pr is project), None)
        if project is None or prefs is None:
            return
        before = project_model.import_dir(project)
        file_prefs.open_dialog(self, "project", prefs, project=project).exec()
        if project_model.import_dir(project) != before:
            # project.xul onApplied: places.manager.moveToProjectDir
            self._setup_project_prefs()
            if project is self._project:
                self._places.set_place(project_model.import_dir(project))

    def _close_other_tabs(self):
        current = self._editor()
        others = [self.tabs.widget(i) for i in range(self.tabs.count())
                  if self.tabs.widget(i) is not current]
        if self._offer_to_save(others):
            for editor in others:
                self._close_tab(self.tabs.indexOf(editor), offer_to_save=False)

    def _close_all_tabs(self):
        editors = [self.tabs.widget(i) for i in range(self.tabs.count())]
        if self._offer_to_save(editors):
            for editor in editors:
                self._close_tab(self.tabs.indexOf(editor), offer_to_save=False)

    def _mru_icon(self, path):
        return file_icon(language_for_filename(path))

    def _fill_recent_files_menu(self, menu):
        mru.fill_menu(menu, get_global_prefs(), mru.FILE_LIST, self.open_file, icon_for=self._mru_icon)

    def _fill_recent_projects_menu(self, menu):
        # uilayout: limit 5, then "More", plus the manage item.
        mru.fill_menu(menu, get_global_prefs(), mru.PROJECT_LIST, self.open_project_path, limit=5,
                      manage=("&Manage the Most Recent Projects List",
                              lambda: self.manage_mru_list(mru.PROJECT_LIST)))

    def manage_mru_list(self, pref_name):
        """ko.mru.manageMRUList: pick entries to drop from the list (none
        picked at first); project paths shown as mru_project_path_display
        says. Dropped projects leave the Projects pane too."""
        prefs = get_global_prefs()
        plural = {mru.PROJECT_LIST: "projects", mru.FILE_LIST: "files"}.get(pref_name, pref_name)
        items = mru.entries(prefs, pref_name)
        how = prefs.get("mru_project_path_display") if pref_name == mru.PROJECT_LIST else "full_path"
        selected = select_from_list(
            prefs, f"Manage the {plural} MRU List",
            f"Select the {plural} to remove from the Most-Recently-Used list",
            [mru.display_path(path, how or "full_path") for path in items], parent=self, default_none=True)
        if not selected:
            return
        for index in selected:
            mru.remove(prefs, pref_name, items[index])
        if pref_name == mru.PROJECT_LIST:
            self._show_project_tree()

    def _fill_recent_windows_menu(self, menu):
        """uilayout _updateMRUClosedWindowMenu: each closed window by its
        current file (cropped in the middle), else "No Recent Windows"."""
        closed = windows.recent_closed(get_global_prefs())
        if not closed:
            menu.addAction("No Recent Windows").setEnabled(False)
            return
        metrics = menu.fontMetrics()
        for num, path in closed:
            label = metrics.elidedText(path, Qt.TextElideMode.ElideMiddle, 400).replace("&", "&&")
            action = menu.addAction(label)
            action.setToolTip(path)
            action.triggered.connect(lambda _c=False, n=num: open_window(workspace_num=n))
        menu.setToolTipsVisible(True)

    def _open_project_new_window(self):
        """projectManager cmd_openProjectNewWindow: browse for a project,
        then ko.launch.newWindow with it."""
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Project", filter=f"Komodo Project (*{project_model.PROJECT_EXTENSION})"
        )
        if path:
            open_window(restore=False, project=path)

    def _fill_recently_closed_tabs_menu(self, menu):
        keys = keybindings.current().active_keys("cmd_reopenLastClosedTab")
        self._closed_tabs.fill_menu(menu, self._reopen_closed_tab, keys[-1] if keys else None)

    def _open_history_location(self, loc):
        """history.js view_and_line_from_loc: the buffer's tab, reopening
        the file if it was closed."""
        for i in range(self.tabs.count()):
            editor = self.tabs.widget(i)
            if editor is loc.key or (editor.filepath and remotefiles.abspath(editor.filepath) == loc.key):
                self.tabs.setCurrentIndex(i)
                return editor
        if isinstance(loc.key, str) and (os.path.isfile(loc.key) or remotefiles.is_remote(loc.key)):
            self.open_file(loc.key)
            return self._editor()
        return None

    def _reopen_closed_tab(self, path):
        self._closed_tabs.discard(path)
        self.open_file(path)

    def _reopen_last_closed_tab(self):
        path = self._closed_tabs.pop()
        if path is not None:
            self.open_file(path)

    def _save_all(self):
        current = self.tabs.currentIndex()
        for i in range(self.tabs.count()):
            editor = self.tabs.widget(i)
            if editor.filepath or editor.toolbox_item is not None:
                self.tabs.setCurrentIndex(i)
                self.save_current()
        self.tabs.setCurrentIndex(current)

    def _goto_line(self):
        editor = self._editor()
        if editor is None:
            return
        line, ok = QInputDialog.getInt(
            self, "Go to Line", "Line:", editor.lineFromPosition(editor.currentPos()) + 1,
            1, max(1, editor.lineCount()))
        if ok:
            editor.gotoLine(line - 1)
            editor.verticalCentreCaret()

    def _jump_to_corresponding_line(self):
        """koLanguageCommandHandler._do_cmd_jumpToCorrespondingLine: in a
        diff/patch buffer, open the file and line the caret stands for
        (relative paths against the diff file's directory)."""
        editor = self._editor()
        if editor is None:
            return
        lines = editor.current_text().split("\n")

        def diff_pos(pos):
            line = editor.lineFromPosition(pos)
            return line, pos - editor.positionFromLine(line)
        try:
            path, line, col = diff_view.file_pos_from_diff_pos(lines, *diff_pos(editor.currentPos()))
            anchor_line, anchor_col = line, col
            if editor.anchor() != editor.currentPos():
                anchor_path, anchor_line, anchor_col = diff_view.file_pos_from_diff_pos(
                    lines, *diff_pos(editor.anchor()))
                if anchor_path != path:
                    anchor_line, anchor_col = line, col
        except diff_view.DiffError as exc:
            self.status_bar.showMessage(f"could not jump to corresponding line: {exc}", 5000)
            return
        cwd = (os.path.dirname(editor.filepath)
               if editor.filepath and not remotefiles.is_remote(editor.filepath) else None)
        resolved = diff_view.resolve_path(path, cwd)
        if resolved is None:
            self.status_bar.showMessage(
                f"could not jump to corresponding line: `{path}' does not exist", 5000)
            return
        self._reveal_from_diff(resolved, anchor_line, anchor_col, line, col)

    def _find_function(self, backward):
        """findController.js _findFunction("next"/"previous")."""
        editor = self._editor()
        regex = named_blocks.regex_for(editor.language_name()) if editor is not None else None
        if regex is None:
            return
        text = editor.current_text()
        found = named_blocks.find_function(
            text, regex, editor.countCharacters(0, editor.selectionStart()),
            editor.countCharacters(0, editor.selectionEnd()), backward)
        if found is None:
            self.status_bar.showMessage(f"No occurrences of '{regex.pattern}' were found.", 4000)
            return
        start, end = (len(text[:i].encode("utf-8")) for i in found)
        editor.ensureVisibleEnforcePolicy(editor.lineFromPosition(start))
        editor.setSel(start, end)
        editor.scrollRange(end, start)

    def _find_all_functions(self):
        """findController.js _findFunction("all"): every named block in
        the Find Results pane."""
        editor = self._editor()
        regex = named_blocks.regex_for(editor.language_name()) if editor is not None else None
        if regex is None:
            return
        path = editor.filepath or getattr(editor, "tab_title", "untitled")
        self._on_find_in_files_hits(named_blocks.find_all(path, editor.current_text(), regex))

    def _paste_html(self):
        """editor.js do_cmd_pasteHtml: the clipboard's HTML flavor as text."""
        editor = self._editor()
        data = QApplication.clipboard().mimeData()
        if editor is not None and data is not None and data.hasHtml():
            editor.replaceSel(data.html())

    def _block_select(self):
        editor = self._editor()
        if editor is None:
            return
        if editor.marginWidthN(FOLD_MARGIN) <= 0:
            QMessageBox.information(self, "Komodo", "Block-selection doesn't work when folding is off.")
            return
        editor_commands.block_select(editor)

    XML_LANGUAGES = ("HTML", "HTML5", "XML", "XSLT", "XUL", "XBL", "SVG", "RHTML", "Django",
                     "Mason", "Twig", "Smarty", "Templatetoolkit", "Mustache", "Angular",
                     "EJS", "epMojo", "PHP", "Handlebars")

    def _delimited_block_select(self):
        """xml roughly as languageObj.supportsXMLIndentHere: a markup
        language (PHP only outside <?php ?>, which isn't checked)."""
        editor = self._editor()
        if editor is None:
            return
        delimiters = self._view_pref("editDelimitedBlockSelectDelimiters",
                                     editor_commands.DELIMITED_BLOCK_DELIMITERS)
        editor_commands.delimited_block_select(
            editor, delimiters, xml=editor.language_name() in self.XML_LANGUAGES)

    def _watch_file(self):
        """ko.launch.watchLocalFile: a file picked (from the current
        file's directory) in a Watch File Viewer."""
        editor = self._editor()
        start = (os.path.dirname(editor.filepath) if editor is not None and editor.filepath
                 and not remotefiles.is_remote(editor.filepath) else "")
        path, _ = QFileDialog.getOpenFileName(self, "Open File", start)
        if path:
            tail.watch_file(path, self)

    def _http_inspector(self):
        """cmd_httpInspector: ko.httpinspector.open() (httpinspector/window.py)."""
        from qtedit.httpinspector import window as http_window
        return http_window.open_http_inspector(self)

    def _rx_toolkit(self):
        """cmd_toolsRx: ko.launch.rxToolkit() (rxx/window.py)."""
        from qtedit.rxx import window as rx_window
        return rx_window.open_rx_toolkit(self)

    def _compare_files(self):
        """Tools > Compare Files...: compare.xul, then the diff window."""
        editor = self._editor()
        current = editor.filepath if editor is not None and editor.filepath else None
        cwd = os.path.dirname(current) if current else (self._project.base_dir if self._project else None)
        dialog = diff_view.CompareDialog(current, cwd, parent=self)
        if dialog.exec():
            self.open_diff_window(*dialog.paths())

    def open_diff_window(self, path1, path2):
        window = diff_view.show_diffs(path1, path2, self)
        if window is not None:
            self._connect_diff_window(window)
        return window

    def _connect_diff_window(self, window):
        window.revealRequested.connect(self._reveal_from_diff)
        window.moveToEditorRequested.connect(self._diff_to_editor)

    def _reveal_from_diff(self, path, anchor_line, anchor_col, line, col):
        """views-diff revealPositionInEditor: open_file with a position
        (or the selection) in the main window."""
        self.open_file(path)
        editor = self._editor()
        if editor is None or not same_path(editor.filepath, path):
            return

        def pos(ln, c):
            start = editor.positionFromLine(ln)
            return min(start + c, editor.lineEndPosition(ln))
        editor.setSel(pos(anchor_line, anchor_col), pos(line, col))
        editor.scrollCaret()
        self.activateWindow()
        self.raise_()
        QWidget.setFocus(editor)

    def _diff_to_editor(self, text):
        """moveToEditor: a new Diff buffer holding the diff."""
        editor = self.new_file("Diff")
        editor.setText(text)
        editor.emptyUndoBuffer()
        editor.setSavePoint()

    def _about(self):
        QMessageBox.about(
            self, "About Komodo",
            "KomodoEdit (Qt)\n\nA Qt/PySide6 rewrite of the Komodo Edit 12 user interface.",
        )

    def _startup_wizard(self):
        from qtedit import startup_wizard
        startup_wizard.show(self)

    def _color_scheme_editor(self):
        from qtedit import scheme_editor
        scheme_editor.show(self)

    def _memory_usage(self):
        """ko.help.memoryUsage: the report in a tab (one; shown again)."""
        from qtedit import memory
        for i in range(self.tabs.count()):
            view = self.tabs.widget(i)
            if isinstance(view, memory.MemoryView):
                view.measure()
                self.tabs.setCurrentIndex(i)
                return
        view = memory.MemoryView(lambda: [(e.tab_title, e.textLength())
                                          for e in self._all_code_editors()])
        index = self.tabs.addTab(view, view.tab_title)
        self._add_tab_close_button(view, index)
        self.tabs.setCurrentIndex(index)

    def _check_configuration(self):
        """menu_helpCheckConfig: the Feature Control Panel (one window)."""
        from qtedit.feature_control import FeatureControlPanel
        panel = getattr(self, "_feature_panel", None)
        if panel is None or not panel.isVisible():
            panel = self._feature_panel = FeatureControlPanel(
                self, open_help=help_menu.open_help, open_prefs=self.open_preferences)
            panel.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            panel.destroyed.connect(lambda: setattr(self, "_feature_panel", None))
        panel.show()
        panel.raise_()
        panel.activateWindow()

    def open_preferences(self, panel=None):
        """prefs_doGlobalPrefs: one Preferences window; a new one reads
        the prefs afresh."""
        if self._prefs_dialog is None or not self._prefs_dialog.isVisible():
            if self._prefs_dialog is not None:
                self._prefs_dialog.deleteLater()
            editor = self._editor()
            self._prefs_dialog = PreferencesDialog(
                self, current_language=editor.language_name() if editor is not None else None)
        if panel:
            self._prefs_dialog.show_panel(panel)
        self._prefs_dialog.show()
        self._prefs_dialog.raise_()
        self._prefs_dialog.activateWindow()

    def _on_current_tab_changed(self, _index):
        # Komodo's classic statusbar belongs to editor views; the Quick
        # Start view has none.
        self.status_bar.setVisible(self._editor() is not None)
        self._view_history.view_changed(self.tabs.currentWidget())
        self._history.view_changed(self._editor())
        self._find_bar.set_editor(self._editor())
        self._isearch_bar.set_editor(self._editor())
        self.status_bar.set_editor(self._editor())
        # scc.js: the status bar's branch and the toolbar button follow.
        self.scc_ui().schedule_update()
        # places.js handle_current_view_changed
        editor = self._editor()
        if editor is not None:
            self.update_file_status(editor)  # doSelectView: reloadIfChanged
        if getattr(self, "_klint", None) is not None:
            self._klint.set_editor(editor if isinstance(editor, CodeEditor) else None)
        if (get_global_prefs().get(TRACK_CURRENT_TAB_PREF, False) and editor is not None
                and editor.filepath and getattr(self, "_places", None) is not None):
            self._places.show_file(editor.filepath)
        if self._ui_started():
            addons.manager().emit("current_view_changed", self, editor)

    def start_incremental_search(self):
        self._isearch_bar.start(self._editor())

    def _isearch_to_find_frame(self, pattern):
        """findController.convertToDialog(): carry the pattern over."""
        self._isearch_bar.close_bar()
        self.open_find_bar()
        self._find_bar.set_pattern(pattern)

    def open_find_bar(self, replace=False, search_in=None, dirs=None):
        self._find_bar.set_editor(self._editor())
        self._find_bar.show_bar(replace=replace, search_in=search_in, dirs=dirs)

    def _status_message(self, text, timeout):
        """ko.statusBar.AddMessage -> notify.send(msg, "status-message"):
        the latest replaces the one showing, each gets its own entry in
        the Notifications widget."""
        self.notifier.send(text, "status-message", id="status-message", list_id="",
                           duration=timeout or None)

    def _return_focus_to_editor(self):
        editor = self._editor()
        if editor is not None:
            # ScintillaEdit.setFocus(bool) shadows QWidget.setFocus(); see
            # the same note in _insert_completion.
            QWidget.setFocus(editor)

    def _build_find_results(self):
        self._find_results_tab = None  # FindResultsView, with find_in_view
        self._all_find_hits = []  # unfiltered, so the filter box can re-apply without re-searching

        self._results_filter_edit = QLineEdit()
        self._results_filter_edit.setPlaceholderText("Filter results...")
        self._results_filter_edit.textChanged.connect(self._apply_find_results_filter)

        self._results_view = QTreeWidget()
        self._results_view.setHeaderLabels(["File", "Line", "Text"])
        self._results_view.itemDoubleClicked.connect(self._on_find_result_double_clicked)

        # Komodo's find results tab carries the undo for a Replace All.
        self._undo_replace_btn = QPushButton("Undo Replacements")
        self._undo_replace_btn.setEnabled(False)
        self._undo_replace_btn.clicked.connect(self.undo_last_find_replace)
        results_bar = QHBoxLayout()
        results_bar.addWidget(self._results_filter_edit, 1)
        results_bar.addWidget(self._undo_replace_btn)

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(results_bar)
        layout.addWidget(self._results_view)

        # Komodo registers find results as "findresults_tabpanel<N>" in the
        # bottom pane, shown only once there are results.
        self.bottom_pane.add_widget(
            "findresults_tabpanel", "Find Results", container, "search", visible=False
        )

    def _build_vcs(self):
        """Komodo IDE's Version Control pane (scc widget, bottom pane) and
        the watch on the current git repository: commits, checkouts and
        stages made outside qtedit show up too."""
        self._scc_widget = VersionControlWidget(self.scc_ui())
        self.bottom_pane.add_widget(SCC_WIDGET_ID, SCC_WIDGET_LABEL, self._scc_widget, "code-fork",
                                    visible=True)
        self._repo_watcher = RepoWatcher(self)
        self._repo_watcher.changed.connect(self._on_repo_changed)
        self._watch_repository()

    def _watch_repository(self):
        """The git repository of the project (else of the current place)
        is watched for changes made outside qtedit."""
        if getattr(self, "_repo_watcher", None) is None:
            return
        directory = self._project.base_dir if self._project is not None else self._places.place()
        root = None
        if directory and not remotefiles.is_remote(directory) and os.path.isdir(directory):
            root = vcs.repo_root(directory)
        self._repo_watcher.watch(root)

    def _on_repo_changed(self, head_moved):
        root = self._repo_watcher.root
        if root:
            scc_service.service().refresh_below(root)
        if head_moved:
            # A checkout or a merge may have changed open files too.
            self.check_disk_files()
            self.source_control().refresh_blames()

    def state_tool(self):
        """This window's StateTool (state/controller.py): Komodo IDE's
        State Tool integration (runtime activation, the State Tool button,
        scripts, secrets)."""
        if getattr(self, "_state_tool", None) is None:
            from qtedit.state.controller import StateTool
            self._state_tool = StateTool(self)
        return self._state_tool

    def scc_ui(self):
        """This window's SCCController (scc_ui/controller.py): Komodo
        IDE's source code control commands, menus and dialogs."""
        if getattr(self, "_scc_ui", None) is None:
            self._scc_ui = scc_controller.SCCController(self)
        return self._scc_ui

    def scc_status_changed(self, directories):
        """The file status of these (normcased) directories changed: the
        colors in Places, the projects tree, Open Files and the tabs
        follow, and so does the Version Control pane."""
        places = getattr(self, "_places", None)
        if places is not None:
            places.tree.viewport().update()
            places.projects_tree.viewport().update()
        open_files = getattr(self, "_open_files", None)
        if open_files is not None:
            open_files.repaint_rows()
        for editor in self._all_code_editors():
            self._update_scc_tab_color(editor)
        widget = getattr(self, "_scc_widget", None)
        if widget is not None:
            widget.status_changed(directories)

    def scc_color(self, path):
        """The scc color of a local file, or of a remote one that remote
        Subversion handles (from the cached status, asked for in the
        background), or None."""
        if not path or (remotefiles.is_remote(path) and not scc_controller.remote_handled(path)):
            return None
        return scc_service.service().color(path)

    def _update_scc_tab_color(self, editor):
        index = self.tabs.indexOf(editor)
        if index < 0:
            return
        bar = self.tabs.tabBar(index)
        if hasattr(bar, "set_scc_color"):
            bar.set_scc_color(self.tabs.local_index(index), self.scc_color(getattr(editor, "filepath", None)))

    def show_diff_window(self, diff, title="Diff", message=None, cwd=None):
        """ko.launch.diff."""
        window = diff_view.DiffWindow(diff, title, message, cwd=cwd, parent=self)
        self._connect_diff_window(window)
        window.show()
        return window

    def source_control(self):
        """This window's File > Source Control (scc.py)."""
        if getattr(self, "_scc", None) is None:
            self._scc = scc.SourceControl(self)
        return self._scc

    def debugger(self):
        """This window's DebugController (debugger/controller.py)."""
        if getattr(self, "_debugger", None) is None:
            self._debugger = debugger_controller.DebugController(self)
        return self._debugger

    def rails(self):
        """This window's Rails module (rails/actions.py)."""
        return rails.controller(self)

    def publishing(self):
        """This window's Publishing (publishing/window.py)."""
        if getattr(self, "_publishing", None) is None:
            self._publishing = publishing_window.PublishingController(self, get_global_prefs())
        return self._publishing

    def _open_profiler(self):
        """cmd_openProfiler: ko.profiler.openProfiler (profiler/window.py)."""
        from qtedit.profiler import window as profiler_window
        return profiler_window.open_profiler(self, get_global_prefs())

    def _open_saved_profile(self):
        """cmd_openSavedProfile: ko.profiler.openSavedProfile."""
        from qtedit.profiler import window as profiler_window
        return profiler_window.open_saved_profile(self, get_global_prefs())

    def _close_profilers(self):
        """The Code Profiler windows close with the last Komodo window."""
        from qtedit.profiler import window as profiler_window
        others = [w for w in QApplication.topLevelWidgets()
                  if isinstance(w, MainWindow) and w is not self and w.isVisible()]
        if not others:
            profiler_window.close_all()

    def run_inline(self):
        """cmd_runInLine: the file, buffer or selection, the output in a
        panel over the editor area."""
        return runinline.run(self, self._editor(), get_global_prefs(), anchor=self._editor_box)

    # Formatters (formatters/) -----------------------------------------------------

    def format_view(self):
        """cmd_format: the selection (spanning lines) or the document,
        with the language's default formatter configuration."""
        editor = self._editor()
        if formatters.check_formatting_enabled(self, editor):
            formatters.format_view(editor, self)

    def format_sub_language_block(self):
        """cmd_formatSubLanguageBlock: the sub-language block at the
        caret."""
        editor = self._editor()
        if formatters.check_formatting_enabled(self, editor):
            formatters.format_sub_language_block(editor, self)

    def _fill_format_menu(self, menu):
        """Code > Format and the editor context menu's Format."""
        formatters.fill_menu(menu, formatters.menu_items(self._editor(), self))

    # Database Explorer (dbexplorer/) ---------------------------------------------

    def _build_dbexplorer(self):
        """modules/dbexplorer overlay.xul: the "Databases" widget in the
        left pane."""
        from qtedit.dbexplorer.pane import DatabasesPane
        self._dbexplorer = DatabasesPane(get_global_prefs(), self)
        self.left_pane.add_widget(dbexplorer.WIDGET_ID, dbexplorer.LABEL, self._dbexplorer, "database")

    def dbexplorer_pane(self):
        return self._dbexplorer

    def show_dbexplorer(self):
        """ko.uilayout.toggleTab("dbexplorer_viewbox", false)."""
        self.toggle_tab(dbexplorer.WIDGET_ID, False)

    def _load_sqlite_database(self, path):
        """ko.open.loadSqliteDatabase: an SQLite file goes into the
        Databases pane instead of an editor tab."""
        if remotefiles.is_remote(path) or not os.path.isfile(path):
            return False
        if os.path.splitext(path)[1].lstrip(".").lower() not in dbexplorer.SQLITE_EXTENSIONS:
            return False
        return self._dbexplorer.add_sqlite_file(path)

    def _close_dbexplorer_windows(self):
        """The table windows close with the last Komodo window."""
        from qtedit.dbexplorer import table_window
        others = [w for w in QApplication.topLevelWidgets()
                  if isinstance(w, MainWindow) and w is not self and w.isVisible()]
        if not others:
            table_window.close_all()

    def _close_http_inspector(self):
        """With the last Komodo window the HTTP Inspector window goes too
        (it isn't one of Komodo's windows; the proxy runs on)."""
        from qtedit.httpinspector import window as http_window
        inspector = http_window.current_window()
        if inspector is None:
            return
        others = [w for w in QApplication.topLevelWidgets()
                  if isinstance(w, MainWindow) and w is not self and w.isVisible()]
        if not others:
            inspector.close()

    def refactoring(self):
        """This window's Refactoring commands (refactoring/controller.py)."""
        if getattr(self, "_refactoring", None) is None:
            self._refactoring = refactoring_controller.RefactoringController(self, get_global_prefs())
        return self._refactoring

    def refresh_publishing_status(self):
        """The publishing clouds in Places."""
        places = getattr(self, "_places", None)
        if places is not None:
            places.tree.viewport().update()

    def shells(self):
        """This window's interactive shells (ishell/pane.py)."""
        if getattr(self, "_shells", None) is None:
            from qtedit.ishell.pane import ShellManager
            self._shells = ShellManager(self, get_global_prefs())
        return self._shells

    def _build_unittests(self):
        """Komodo IDE's Unit Testing widget (unittest/panel.js register)."""
        from qtedit.unittests import panel as unittest_panel
        self._unittest_dialog = None
        self._unittest_panel = unittest_panel.register_panel(
            unittest_panel.UnitTestPanel(self, get_global_prefs()))
        self.bottom_pane.add_widget(unittest_panel.WIDGET_ID, unittest_panel.LABEL, self._unittest_panel, "lab")

    def open_unittest_dialog(self):
        """cmd_openUnittestDialog: the Unit Testing window, opened or
        brought to the front (openOrFocusDialog)."""
        from qtedit.unittests import panel as unittest_panel
        if self._unittest_dialog is None:
            self._unittest_dialog = unittest_panel.UnitTestWindow(self, get_global_prefs())
        dialog = self._unittest_dialog
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog

    def unittest_panels(self):
        """This window's Unit Testing panels: the pane's, the window's."""
        found = [self._unittest_panel]
        if self._unittest_dialog is not None:
            found.append(self._unittest_dialog.panel)
        return found

    def _build_debugger(self):
        # Komodo IDE's Breakpoints tab; each debug session adds its own.
        self.bottom_pane.add_widget("breakpoints-tabpanel", "Breakpoints",
                                    self.debugger().breakpoints_pane, "bug")

    def current_project(self):
        """ko.projects.manager.currentProject: the open Project, or None."""
        return self._project

    def project_changed(self):
        """After an add-on changed the current project's prefs or files
        (and saved it): its prefs, base directory, tree and toolbox
        again."""
        if self._project is None:
            return
        self._setup_project_prefs()
        self._places.set_place(project_model.import_dir(self._project))
        self._show_project_tree()
        self._refresh_toolbox()

    def current_project_dir(self):
        """koProject.liveDirectory: the current project's base directory
        (its import directory), or None."""
        if self._project is None:
            return None
        return project_model.import_dir(self._project)

    def _default_search_dir(self):
        if self._project is not None:
            return self._project.base_dir
        return self._places.place()

    def open_find_in_files(self):
        """cmd_findInFiles: the find frame in "Files" mode."""
        self.open_find_bar(search_in=SEARCH_FILES)

    def _on_find_in_files_replaced(self, undo_record):
        self._last_replace_undo = undo_record
        self._undo_replace_btn.setEnabled(bool(undo_record))
        self.check_disk_files()  # find_functions.js: reload changed open files

    def undo_last_find_replace(self):
        if not self._last_replace_undo:
            return
        find_in_files.undo_replacements(self._last_replace_undo)
        # Reload any of the restored files that happen to be open so the
        # editor doesn't keep showing the (now reverted) replaced text.
        restored_paths = {path for path, _ in self._last_replace_undo}
        for i in range(self.tabs.count()):
            editor = self.tabs.widget(i)
            if editor.filepath in restored_paths:
                try:
                    text, editor.encoding, editor.use_bom = eol.read_document(editor.filepath, editor.prefs)
                    editor.setText(text)
                    editor.setSavePoint()  # matches disk again
                    self._note_disk_state(editor)
                except OSError:
                    continue
        self.status_bar.showMessage(
            f"Reverted {len(self._last_replace_undo)} file(s)", 4000
        )
        self._last_replace_undo = []
        self._undo_replace_btn.setEnabled(False)

    def _on_find_in_files_hits(self, hits):
        self._all_find_hits = hits
        if self._results_filter_edit.text():
            self._results_filter_edit.clear()  # also triggers _apply_find_results_filter
        else:
            self._apply_find_results_filter("")
        self._show_find_results()
        self.status_bar.showMessage(f"{len(hits)} match(es) found", 5000)

    def _show_find_results(self):
        """findResultsTab.create: the Find Results widget in the bottom
        pane, or with find_in_view ("Open find results as file tabs") as
        a tab among the views (createWithView)."""
        tab = self._find_results_tab
        if get_global_prefs().get(FIND_IN_VIEW_PREF, False):
            if tab is None:
                pane = self.pane_with("findresults_tabpanel")
                tab = self._find_results_tab = FindResultsView(pane, pane.take_widget("findresults_tabpanel"))
                index = self.tabs.addTab(tab, icons.icon("search"), FindResultsView.tab_title)
                self._add_tab_close_button(tab, index)
            self._make_view_current(tab)
            return
        if tab is not None:
            self._close_tab(self.tabs.indexOf(tab))
        self.pane_with("findresults_tabpanel").show_widget("findresults_tabpanel")

    def _apply_find_results_filter(self, text):
        self._results_view.clear()
        needle = text.strip().lower()
        base_dir = self._default_search_dir()
        for hit in self._all_find_hits:
            try:
                rel_path = os.path.relpath(hit.path, base_dir)
            except ValueError:  # another Windows drive
                rel_path = hit.path
            if needle and needle not in rel_path.lower() and needle not in hit.line_text.lower():
                continue
            item = QTreeWidgetItem([rel_path, str(hit.line_no), hit.line_text.strip()])
            item.setData(0, Qt.ItemDataRole.UserRole, hit)
            self._results_view.addTopLevelItem(item)
        for column in range(3):
            self._results_view.resizeColumnToContents(column)

    def _on_find_result_double_clicked(self, item, _column):
        hit = item.data(0, Qt.ItemDataRole.UserRole)
        if hit is None:
            return
        self.open_file(hit.path)
        editor = self._editor()
        if editor is None:
            return
        line = hit.line_no - 1
        start = editor.findColumn(line, hit.column)
        end = editor.findColumn(line, hit.column + (hit.match_end - hit.match_start))
        editor.setSel(start, end)
        editor.ensureVisible(line)
        editor.scrollCaret()
        QWidget.setFocus(editor)

    def _build_places(self, place=None):
        """modules/places: the Places widget, first in the left pane. The
        place is `place`, else the last one, else the home directory."""
        self._project = None  # the current (active) project
        self._projects = []  # the open projects (places.multiple_project_view)
        self._places_undo = None  # (from, to) of the last move in Places
        prefs = get_global_prefs()
        self._places = PlacesPanel(prefs)
        self._places.open_server_prefs = self._open_server_prefs
        self._places.place_error.connect(
            lambda text: self.notifier.send(text, "places", priority="error"))
        self._places.project_prefs = lambda: getattr(self, "_project_prefs", None)
        self._places.can_undo = lambda: self._places_undo is not None
        self._places.undo_requested.connect(self.places_undo)
        self._places.file_activated.connect(self.open_file)
        self._places.files_context_menu.connect(self._fill_places_context_menu)
        self._places.place_changed.connect(lambda _place: (self._watch_repository(),
                                                           self.scc_ui().schedule_update(),
                                                           self.state_tool().refresh()))
        self._places.filter_model.status_provider = lambda path: self.publishing().status_mark(path)
        self._places.filter_model.scc_color_provider = self.scc_color
        self._places.tree.files_dropped.connect(self.places_drop)
        projects_tree = self._places.projects_tree
        projects_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        projects_tree.customContextMenuRequested.connect(self._show_project_context_menu)
        projects_tree.doubleClicked.connect(self._on_project_tree_double_clicked)
        self._projects_tools_menu = QMenu(self)
        self._projects_tools_menu.aboutToShow.connect(self._fill_projects_tools_menu)
        self._places.projects_tools_button.setMenu(self._projects_tools_menu)
        self.left_pane.add_widget("placesViewbox", "Places", self._places)

        # modules/openfiles overlay.xul: insertafter="placesViewbox".
        self._open_files = OpenFilesView(
            self.tabs, prefs, self._describe_tab, self._open_files_icon,
            project_dir=lambda: self._project.base_dir if self._project is not None else None,
            color=self.scc_color)
        self._open_files.activated.connect(self._activate_open_file)
        self._open_files.close_requested.connect(self._close_tab_widgets)
        self._open_files.close_all_requested.connect(lambda: self._commands["cmd_closeAll"].run())
        self._open_files.context_menu_requested.connect(self._show_tab_context_menu)
        self._open_files.files_dropped.connect(lambda paths: [self.open_file(p) for p in paths
                                                              if os.path.isfile(p)])
        for bar in self.tabs.tab_bars():
            bar.tabs_changed.connect(self._open_files.refresh)
        self.tabs.currentChanged.connect(lambda _index: (self._open_files.note_current(),
                                                         self._open_files.refresh()))
        self.left_pane.add_widget("openfilesViewbox", OPEN_FILES_LABEL, self._open_files)
        # openfiles.js init: the editor tab bar's visibility is its pref.
        for bar in self.tabs.tab_bars():
            bar.setVisible(prefs.get(OPEN_FILES_SHOW_TAB_BAR) is not False)
            bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            bar.customContextMenuRequested.connect(
                lambda pos, b=bar: self._show_tab_context_menu(
                    self.tabs.global_index(b, b.tabAt(pos)) if b.tabAt(pos) >= 0 else -1,
                    b.mapToGlobal(pos)))

        stored = prefs.get(PLACE_PREF)
        remote = stored if stored and remotefiles.is_remote(stored) and not place else None
        for candidate in (place, None if remote else stored, os.path.expanduser("~")):
            if candidate and self._places.set_place(candidate, record=False):
                break
        if remote:
            # A remote place is connected to once the window is up, so a
            # server that is down or asks for a password doesn't hold up
            # the start.
            QTimer.singleShot(0, self, lambda: self._places.set_place(remote, record=False))
        self._show_project_tree()

    def _toggle_tab_bar(self):
        """openfiles setTabBarVisibility: remembered in its pref."""
        show = not self.tabs.tabBar().isVisible()
        for bar in self.tabs.tab_bars():
            bar.setVisible(show)
        get_global_prefs().set(OPEN_FILES_SHOW_TAB_BAR, show)

    def _describe_tab(self, widget):
        """What the Open Files list shows of a tab's view."""
        is_editor = isinstance(widget, CodeEditor)
        return {
            "title": getattr(widget, "tab_title", None) or self.tabs.tabText(self.tabs.indexOf(widget)),
            "path": remotefiles.abspath(widget.filepath) if getattr(widget, "filepath", None) else "",
            "language": widget.language_name() or "Text" if is_editor else "",
            "is_editor": is_editor,
            "dirty": bool(is_editor and widget.modify()),
        }

    def _open_files_icon(self, view):
        if view.is_editor:
            return file_icon(view.language)
        return self.tabs.tabIcon(self.tabs.indexOf(view.widget))

    def _close_tab_widgets(self, widgets):
        """openfiles onClickItemClose / onClickGroupClose."""
        if not self._offer_to_save([w for w in widgets if isinstance(w, CodeEditor)]):
            return
        for widget in widgets:
            index = self.tabs.indexOf(widget)
            if index >= 0:
                self._close_tab(index, offer_to_save=False)

    def _show_tab_context_menu(self, index, global_pos):
        """komodo.p.xul #tabContextMenu with its overlays (morekomodo's
        file and path items, places' Show In Places), as snapshotted in
        menus.json. It acts on the current view, so the clicked tab is
        selected first, as a click on it would."""
        if index < 0:
            return
        self.tabs.setCurrentIndex(index)
        menu = self._menu_builder.context_menu(
            "tabContextMenu", self, insert=[(scc_controller.TAB_CONTEXT_ANCHOR, scc_controller.TAB_MENU),
                                            (publishing.TAB_CONTEXT_ANCHOR, publishing.TAB_CONTEXT_MENU)])
        scc_menu = menu.findChild(QMenu, scc_controller.TAB_MENU_ID)
        if scc_menu is not None:
            scc_menu.menuAction().setVisible(self.scc_ui().file_backend() is not None)
        menu.exec(global_pos)
        menu.deleteLater()

    def _show_editor_context_menu(self, editor, pos):
        """#editorContextMenu as snapshotted in menus.json, with its
        overlays (the spellchecker's Check Spelling). As in Scintilla's
        own popup handling, a right click outside the selection first
        puts the caret where it was clicked."""
        position = editor.positionFromPoint(pos.x(), pos.y())
        in_selection = any(
            editor.selectionNStart(i) <= position < editor.selectionNEnd(i)
            for i in range(editor.selections())
        )
        if not in_selection:
            editor.gotoPos(position)
        insert = []
        # scc.p.xul: the Source Code Control menu for a file under scc.
        if self.scc_ui().file_backend() is not None:
            insert.append((scc_controller.EDITOR_CONTEXT_ANCHOR, scc_controller.EDITOR_MENU))
        # refactoring overlay: insertbefore="editor-context-sep-extensions"
        insert.append((scc_controller.EDITOR_CONTEXT_ANCHOR, refactoring.context_menu_node()))
        # formatters-overlay.xul: insertbefore="editor-context-sep-extensions"
        insert.append((scc_controller.EDITOR_CONTEXT_ANCHOR, formatters.menu_node(formatters.CONTEXT_MENU_ID)))
        menu = self._menu_builder.context_menu("editorContextMenu", self, insert=insert)
        addons.manager().add_context_items(menu, "editorContextMenu", self)
        # share/sources/editor.js: "Share .." at the end.
        share.add_menu(menu, "Share ..", lambda: share.editor_content(editor),
                       lambda: side_buttons.share_meta(self, editor), self,
                       message=lambda text: self.notifier.send(text, share.CATEGORY))
        menu.exec(editor.viewport().mapToGlobal(pos))
        menu.deleteLater()

    def _copy_path(self, part):
        """morekomodo onCopyFullPath / onCopyFileName / onCopyDirectoryPath."""
        editor = self._editor()
        QGuiApplication.clipboard().setText(part(remotefiles.abspath(editor.filepath)))
        self._return_focus_to_editor()

    def fast_open_in_folder(self, folder):
        """breadcrumbs doCommandFastOpen: Commando's files scope, in the
        folder."""
        from qtedit.commando import Result
        commando = self.commando()
        commando.show_commando("scope-files")
        commando.set_subscope(Result(id=folder, name=os.path.basename(folder.rstrip(os.sep)) or folder,
                                     description=folder, is_scope=True, scope="scope-files",
                                     data={"path": folder, "type": "dir"}))

    def _show_folder_in_places(self, folder):
        """breadcrumbs doCommandShowPlaces."""
        self.pane_with("placesViewbox").show_widget("placesViewbox")
        self._places.show_file(folder.rstrip(os.sep) or folder)

    def _show_current_tab_in_places(self):
        """showCurrentEditorTab(forceNewPlaceDir=true)."""
        self._places.show_file(self._editor().filepath)
        self.pane_with("placesViewbox").show_widget("placesViewbox")

    def _toggle_track_current_tab(self):
        prefs = get_global_prefs()
        prefs.set(TRACK_CURRENT_TAB_PREF, not prefs.get(TRACK_CURRENT_TAB_PREF, False))
        if prefs.get(TRACK_CURRENT_TAB_PREF):
            self._on_current_tab_changed(self.tabs.currentIndex())

    def _dirty_doc_check(self, editor):
        """MoreKomodoCommon.dirtyDocCheck: Yes saves, No drops the changes
        (the file is reloaded), Cancel stops."""
        if not editor.modify():
            return True
        answer = yes_no_cancel(
            get_global_prefs(),
            f"Press 'Yes' to save changes to file '{remotefiles.abspath(editor.filepath)}' before "
            "renaming, press 'No' to drop all changes.", "Cancel", parent=self)
        if answer == "Cancel":
            return False
        return answer == "No" or self._save_editor(editor)

    def _rename_file(self):
        """morekomodo onRenameFile: the name with the part before the
        extension selected; an existing file is replaced after asking."""
        editor = self._editor()
        if not self._dirty_doc_check(editor):
            return
        old_path = remotefiles.abspath(editor.filepath)
        old_name = os.path.basename(old_path)
        ext = old_name.rfind(".")
        new_name = prompt(old_name, old_name, "Rename file",
                          (0, ext if ext >= 0 else len(old_name)), parent=self)
        if not new_name or new_name == old_name:
            return
        if remotefiles.is_remote(old_path):
            self._rename_remote_file(editor, old_path, new_name)
            return
        new_path = os.path.join(os.path.dirname(old_path), new_name)
        prefs = get_global_prefs()
        if os.path.exists(new_path):
            if not os.path.isfile(new_path):
                alert(prefs, f"'{new_name}' already exists and isn't a file", parent=self)
                return
            if yes_no(prefs, f"File '{new_name}' already exists, do you want to rename?",
                      "No", parent=self) != "Yes":
                return
        try:
            os.replace(old_path, new_path)
        except OSError as exc:
            alert(prefs, f"Error while renaming {exc}", parent=self)
            return
        self._file_moved(editor, old_path, new_path)

    def _rename_remote_file(self, editor, uri, new_name):
        """MoreKomodoCommon.renameFile for a remote file: an existing
        file of that name is replaced after asking."""
        prefs = get_global_prefs()
        service = remote_ui.install_ui()
        try:
            connection, path, location = service.connection_for_uri(uri)
            target = remotefiles.join(remotefiles.parent_path(path) or "/", new_name)
            existing = connection.stat(target)
            if existing is not None:
                if existing.is_dir:
                    alert(prefs, f"'{new_name}' already exists and isn't a file", parent=self)
                    return
                if yes_no(prefs, f"File '{new_name}' already exists, do you want to rename?",
                          "No", parent=self) != "Yes":
                    return
                connection.remove(target)
            connection.rename(path, target)
        except remotefiles.RemoteError as exc:
            alert(prefs, f"Error while renaming {exc}", parent=self)
            return
        self._file_moved(editor, uri, location.uri_for(target))

    def _move_file(self):
        """morekomodo onMoveFile. Deliberate deviation: the unsaved-changes
        question comes before the move; Komodo asked afterwards, so "Yes"
        saved the changes to the old path and recreated the file there."""
        editor = self._editor()
        if not self._dirty_doc_check(editor):
            return
        old_path = os.path.abspath(editor.filepath)
        new_path, _ = QFileDialog.getSaveFileName(self, "Move File", old_path)
        if not new_path or os.path.abspath(new_path) == old_path:
            return
        new_path = os.path.abspath(new_path)
        try:
            shutil.move(old_path, new_path)
        except OSError as exc:
            alert(get_global_prefs(), f"Could not move file: {exc}", parent=self)
            return
        self._file_moved(editor, old_path, new_path)

    def _copy_file_to(self):
        """morekomodo onMakeBackup ("Copy to .."): copies the file on disk,
        keeping its modification time."""
        editor = self._editor()
        path = os.path.abspath(editor.filepath)
        target, _ = QFileDialog.getSaveFileName(self, "Backup File Name", path)
        if target:
            try:
                shutil.copy2(path, target)
            except (OSError, shutil.Error) as exc:
                alert(get_global_prefs(), f"Unable to make backup: {exc}", parent=self)
        self._return_focus_to_editor()

    def _delete_file(self):
        """morekomodo onDeleteFile: deletes the file (not to the trash) and
        closes its view."""
        editor = self._editor()
        path = remotefiles.abspath(editor.filepath)
        prefs = get_global_prefs()
        if yes_no(prefs, "Are you sure you want to delete the selected file?", "No",
                  path, parent=self) != "Yes":
            return
        try:
            if remotefiles.is_remote(path):
                remote_ui.install_ui().remove(path)
            else:
                os.remove(path)
        except (OSError, remotefiles.RemoteError) as exc:
            alert(prefs, str(exc), parent=self)
            return
        self._close_tab(self.tabs.indexOf(editor), offer_to_save=False)
        mru.remove(prefs, mru.FILE_LIST, path)

    def _file_moved(self, editor, old_path, new_path):
        """_updateViewsByCommand "rename"/"move": the view shows the file
        at its new path, at the same place, with the language guessed
        again, and the MRU entry follows."""
        pos, anchor = editor.currentPos(), editor.anchor()
        first_visible, x_offset = editor.firstVisibleLine(), editor.xOffset()
        try:
            text, editor.encoding, editor.use_bom = eol.read_document(new_path, editor.prefs)
        except (OSError, remotefiles.RemoteError):
            text = editor.current_text()
        editor.filepath = new_path
        self._file_prefs_moved(editor, new_path)
        editor.setText(text)
        editor.emptyUndoBuffer()  # a new document
        length = editor.textLength()
        editor.setSel(min(anchor, length), min(pos, length))
        editor.setFirstVisibleLine(first_visible)
        editor.setXOffset(x_offset)
        self.debugger().editor_path_changed(editor, old_path)
        editor.setSavePoint()
        self._note_disk_state(editor)
        editor.set_lexer_for_filename(new_path, text)
        editor.guess_indentation()
        editor.relint("language changed")
        editor.tab_title = os.path.basename(new_path)
        self._update_tab_title(editor)
        index = self.tabs.indexOf(editor)
        self.tabs.setTabToolTip(index, new_path)
        self._update_tab_icon(editor)
        self.status_bar.refresh()
        self._open_files.refresh()
        prefs = get_global_prefs()
        if old_path in mru.entries(prefs, mru.FILE_LIST):
            mru.remove(prefs, mru.FILE_LIST, old_path)
            mru.add(prefs, mru.FILE_LIST, new_path)
        self._return_focus_to_editor()

    def _activate_open_file(self, index):
        self.tabs.setCurrentIndex(index)
        self._return_focus_to_editor()

    def _fill_projects_tools_menu(self):
        """initProjectMRUCogMenu_SPV: the Project menu's items."""
        menu = self._projects_tools_menu
        menu.clear()
        source = self.menuBar().findChild(QMenu, "menu_project")
        if source is not None:
            menu.addActions(source.actions())

    def _show_project_tree(self):
        """project_places_SPV.rebuildView: the current project with its
        contents, then the recent projects that aren't open. With several
        projects open (project_places.js, placesSubpanelProjects_MPV)
        every open project with its contents, the current one bold, and
        no recent ones."""
        model = ProjectsTreeModel(self, status_color=self.scc_color)
        root = model.invisibleRootItem()
        project_icon = icons.icon("archive")
        multiple = self.multiple_project_view()
        shown = list(self._projects) if multiple else ([self._project] if self._project is not None else [])
        for project in shown:
            path = os.path.abspath(project.path)
            item = QStandardItem(project_icon, project.name)
            if project is self._project:
                font = item.font()
                font.setBold(True)  # .recentProjectsTree(projectActive)
                item.setFont(font)
            item.setToolTip(path)
            item.setData(path, PROJECT_PATH_ROLE)
            item.setEditable(False)
            contents = build_project_model(project)
            while contents.rowCount():
                item.appendRow(contents.takeRow(0))
            root.appendRow(item)
        if not multiple:
            current = os.path.abspath(self._project.path) if self._project is not None else None
            for path in mru.entries(get_global_prefs(), mru.PROJECT_LIST):
                if os.path.abspath(path) == current:
                    continue
                name = os.path.splitext(os.path.basename(path))[0]
                item = QStandardItem(project_icon, name)
                item.setToolTip(path)
                item.setData(path, PROJECT_PATH_ROLE)
                item.setEditable(False)
                root.appendRow(item)
        direction = get_global_prefs().get(PROJECT_SORT_PREF)
        if direction in (1, -1):
            # sortProjects: the top-level rows by name.
            rows = [root.takeRow(0) for _ in range(root.rowCount())]
            rows.sort(key=lambda r: r[0].text().lower(), reverse=direction < 0)
            for r in rows:
                root.appendRow(r)
        tree = self._places.projects_tree
        tree.setModel(model)
        tree.setObjectName("placesSubpanelProjects_MPV" if multiple else "placesSubpanelProjects_SPV")
        self._places.project = self._project
        for row in range(model.rowCount()):
            path = model.index(row, 0).data(PROJECT_PATH_ROLE)
            project = self._open_project_at(path) if path else None
            if project is not None and (project is self._project or not multiple):
                tree.expand(model.index(row, 0))

    def _project_for_index(self, index):
        """The open project a projects tree row belongs to, or None (a
        recent project's row)."""
        while index.isValid() and index.parent().isValid():
            index = index.parent()
        path = index.data(PROJECT_PATH_ROLE) if index.isValid() else None
        return self._open_project_at(path) if path else None

    def _on_project_tree_double_clicked(self, index):
        project_path = index.data(PROJECT_PATH_ROLE)
        if project_path:
            if self._open_project_at(project_path) is None:
                self.open_project_path(project_path)
            return
        if not index.data(IS_FILE_ROLE):
            return  # a folder/group row -- let the view's expand/collapse handle it
        project = self._project_for_index(index) or self._project
        node = index.data(NODE_ROLE)
        self.open_file(project_model.file_path(project, node))

    def places_drop(self, sources, target, copying):
        """places.js _finishDrop and finishFileCopyOperation: move (or
        copy) dropped files and folders into `target`, asking about a
        move, unsaved changes and files in the way."""
        prefs = get_global_prefs()
        problem = places_dnd.drop_problem(sources, target, copying)
        if problem:
            self.status_bar.showMessage(problem, 5000)  # notify "places", error
            return False
        if not copying:
            places_dnd.first_use(prefs)
            answer = yes_no_cancel(prefs, places_dnd.drag_prompt(sources, target), "No",
                                   title=places_dnd.DRAG_TITLE, do_not_ask_pref=places_dnd.ALLOW_PREF, parent=self)
            if answer != "Yes":
                if (answer == "No" and prefs.get("donotask_" + places_dnd.ALLOW_PREF)
                        and prefs.get("donotask_action_" + places_dnd.ALLOW_PREF) == "No"):
                    self.status_bar.showMessage(places_dnd.DRAG_SUPPRESSED, 5000)
                return False
        return self.finish_file_copy(sources, target, copying)

    def finish_file_copy(self, sources, target, copying):
        """places.js finishFileCopyOperation (drops and Paste): asks
        about unsaved changes and files in the way, then moves or copies.
        The last move can be undone (dragDropUndoCommand)."""
        prefs = get_global_prefs()
        open_editors = {os.path.abspath(e.filepath): e for e in self._file_editors()
                        if not remotefiles.is_remote(e.filepath)}
        dirty = [p for p in sources if p in open_editors and open_editors[p].modify()]
        if dirty and yes_no(prefs, places_dnd.unsaved_prompt(dirty, copying), "No",
                            title=places_dnd.SAVE_FIRST_TITLE, parent=self) != "Yes":
            return False
        operations, kept_dirs, same_dirs = [], [], []
        for source in sources:
            status = places_dnd.conflict(source, target, copying)
            if status == places_dnd.OK:
                operations.append((source, None))
                continue
            if status == places_dnd.COPY_MOVE_WOULD_KILL_DIR:
                kept_dirs.append(source)
                continue
            if status == places_dnd.MOVE_SAME_DIR:
                same_dirs.append(source)
                continue
            name = os.path.basename(source.rstrip(os.sep))
            question = (places_dnd.OVERWRITE_PROMPT if status == places_dnd.MOVE_OTHER_DIR_FILENAME_CONFLICT
                        else places_dnd.NEW_NAME_PROMPT).format(name)
            existing = os.path.join(target, name)
            answer = custom_buttons(
                prefs, question, [places_dnd.COPY_WITH_NEW_NAME, places_dnd.OVERWRITE, places_dnd.CANCEL],
                places_dnd.CANCEL, places_dnd.SOURCE_AND_TARGET.format(
                    places_dnd.format_file_info(source), places_dnd.format_file_info(existing)),
                places_dnd.FILE_EXISTS_TITLE, parent=self)
            if answer == places_dnd.OVERWRITE:
                operations.append((source, None))
            elif answer == places_dnd.COPY_WITH_NEW_NAME:
                new_name, start, end = places_dnd.suggested_name(name, target)
                selection = (start, end)
                while True:
                    new_name = prompt(places_dnd.NAME_EXISTS.format(new_name), new_name,
                                      places_dnd.NEW_NAME_TITLE, selection, parent=self)
                    if not new_name:
                        return True
                    if not os.path.lexists(os.path.join(target, new_name)):
                        break
                    selection = None
                operations.append((source, os.path.join(target, new_name)))
            else:
                return True
        if kept_dirs:
            alert(prefs, places_dnd.DIR_EXISTS_PROMPT, places_dnd.following_files(kept_dirs),
                  places_dnd.DIR_EXISTS_TITLE, parent=self)
        if same_dirs:
            alert(prefs, places_dnd.SAME_DIR_PROMPT, places_dnd.following_files(same_dirs),
                  places_dnd.SAME_DIR_TITLE, parent=self)
        done = []
        for source, new_path in operations:
            try:
                # A copy with a new name always copies (doTreeCopyWithDestNameAndURI).
                destination = places_dnd.transfer(source, target, copying or new_path is not None, new_path)
            except OSError as exc:
                alert(prefs, str(exc), parent=self)
                continue
            done.append(source)
            # koPlaceTreeView: a move can be undone, a copy with a new name
            # clears what could be.
            if not copying and new_path is None:
                self._places_undo = (source, destination)
            elif new_path is not None:
                self._places_undo = None
            if not copying and new_path is None:
                # Unlike Komodo, files open from a moved folder follow it too.
                for path, editor in open_editors.items():
                    if path == source or path.startswith(source.rstrip(os.sep) + os.sep):
                        self._file_moved(editor, path, destination + path[len(source.rstrip(os.sep)):])
        if done:
            items = ", ".join(done)
            if len(items) > 1000:
                items = ", ".join(os.path.basename(p.rstrip(os.sep)) for p in done)
            self.status_bar.showMessage(
                (places_dnd.COPIED if copying else places_dnd.MOVED).format(items, target), 5000)
        return True

    def _fill_places_context_menu(self, menu, paths):
        """places-files-popup, without what is only for
        projects and folder templates."""
        if self._places.is_remote():
            self._fill_remote_places_menu(menu, paths)
            return
        is_file = bool(paths) and all(os.path.isfile(p) for p in paths)
        single = len(paths) == 1
        folder = paths[0] if single and os.path.isdir(paths[0]) else None
        target_dir = self._places_target_dir(paths)
        if not is_file:
            menu.addAction("New File...").triggered.connect(
                lambda: self._places_new_item(target_dir, folder=False))
            menu.addAction("New Folder...").triggered.connect(
                lambda: self._places_new_item(target_dir, folder=True))
        if is_file:
            menu.addAction("Open").triggered.connect(
                lambda: [self.open_file(p) for p in paths])
            if single:
                menu.addAction("Compare File With\u2026").triggered.connect(
                    lambda: self.places_compare_file_with(paths[0]))
            if len(paths) == 2:
                menu.addAction("Compare Files...").triggered.connect(lambda: self.open_diff_window(*paths))
        if not is_file:
            menu.addSeparator()
            menu.addAction("New File From Template...").triggered.connect(
                lambda: self.places_new_file_from_template(target_dir))
            menu.addAction("New Folder From Template...").triggered.connect(
                lambda: self.new_folder_from_template(target_dir))
            menu.addAction("New Template from this Folder...").triggered.connect(
                lambda: self.new_template_from_folder(target_dir))
        menu.addSeparator()
        menu.addAction("Cut").triggered.connect(lambda: self.places_copy(paths, copying=False))
        menu.addAction("Copy").triggered.connect(lambda: self.places_copy(paths, copying=True))
        action = menu.addAction("Paste")
        action.setEnabled(not is_file and bool(self._places_clipboard()[0]))
        action.triggered.connect(lambda: self.places_paste(paths))
        action = menu.addAction("Undo")
        action.setEnabled(self._places_undo is not None)
        action.triggered.connect(self.places_undo)
        menu.addSeparator()
        menu.addAction("Find...").triggered.connect(lambda: self.places_find(paths))
        menu.addAction("Replace...").triggered.connect(lambda: self.places_find(paths, replace=True))
        if single:
            menu.addAction("Rename...").triggered.connect(lambda: self._places_rename(paths[0]))
        # Komodo IDE's places_panel.xul: placesContextMenu_separatorSCC,
        # the Source Code Control menu, Publishing (insertafter it), then
        # placesContextMenu_separatorDelete and Delete.
        menu.addSeparator()
        self.scc_ui().add_places_menu(menu, paths)
        self.publishing().add_places_menu(menu, paths)
        if single:
            menu.addSeparator()
            menu.addAction("Delete").triggered.connect(lambda: self._places_delete(paths[0]))
        menu.addSeparator()
        menu.addAction("Refresh Status").triggered.connect(self._refresh_status)
        if single:
            menu.addAction("Show in File Manager").triggered.connect(
                lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(
                    paths[0] if os.path.isdir(paths[0]) else os.path.dirname(paths[0]))))
        if folder:
            menu.addAction("Make This Folder Root").triggered.connect(
                lambda: self._places.set_place(folder))
        if single:
            # placesContextMenu_editProperties: disabled on folders.
            action = menu.addAction("File Preferences")
            action.setEnabled(is_file)
            action.triggered.connect(lambda: self.edit_file_properties(paths))

    def _fill_remote_places_menu(self, menu, paths):
        """places-files-popup in a remote place: the items with
        testDisableIf="t:isRemote" (templates, find, the file manager)
        are disabled."""
        places = self._places
        is_file = bool(paths) and not any(places.is_folder(p) for p in paths)
        single = len(paths) == 1
        folder = paths[0] if single and places.is_folder(paths[0]) else None
        target = self._remote_target_dir(paths)

        def disabled(label):
            menu.addAction(label).setEnabled(False)
        if not is_file:
            menu.addAction("New File...").triggered.connect(
                lambda: self._remote_new_item(target, folder=False))
            menu.addAction("New Folder...").triggered.connect(
                lambda: self._remote_new_item(target, folder=True))
        if is_file:
            menu.addAction("Open").triggered.connect(lambda: [self.open_file(p) for p in paths])
            if single:
                menu.addAction("Compare File With\u2026").triggered.connect(
                    lambda: self.places_compare_file_with(paths[0]))
            if len(paths) == 2:
                menu.addAction("Compare Files...").triggered.connect(
                    lambda: self._remote_call("Compare Files", self.open_diff_window, *paths))
        if not is_file:
            menu.addSeparator()
            for label in ("New File From Template...", "New Folder From Template...",
                          "New Template from this Folder..."):
                disabled(label)
        menu.addSeparator()
        menu.addAction("Cut").triggered.connect(lambda: self.places_copy(paths, copying=False))
        menu.addAction("Copy").triggered.connect(lambda: self.places_copy(paths, copying=True))
        action = menu.addAction("Paste")
        action.setEnabled(not is_file and bool(self._places_clipboard_items()[0]))
        action.triggered.connect(lambda: self.places_paste(paths))
        action = menu.addAction("Undo")
        action.setEnabled(self._places_undo is not None)
        action.triggered.connect(self.places_undo)
        menu.addSeparator()
        disabled("Find...")
        disabled("Replace...")
        if single:
            menu.addAction("Rename...").triggered.connect(lambda: self._places_rename(paths[0]))
            menu.addSeparator()
            menu.addAction("Delete").triggered.connect(lambda: self._places_delete(paths[0]))
        menu.addSeparator()
        menu.addAction("Refresh Status").triggered.connect(
            lambda: places.refresh(paths[0] if single else None))
        if single:
            disabled("Show in File Manager")
        if folder:
            menu.addAction("Make This Folder Root").triggered.connect(lambda: places.set_place(folder))

    def _remote_target_dir(self, paths):
        """_places_target_dir in a remote place."""
        if len(paths) != 1:
            return self._places.place()
        if self._places.is_folder(paths[0]):
            return paths[0]
        return remote_places.parent_uri(paths[0])

    def _remote_call(self, title, func, *args):
        """Runs a remote operation, reporting a failure; its result, or
        None."""
        try:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                return func(*args)
            finally:
                QApplication.restoreOverrideCursor()
        except remotefiles.RemoteError as exc:
            if not isinstance(exc, remotefiles.LoginCancelled):
                QMessageBox.warning(self, title, str(exc))
            return None

    def _remote_new_item(self, directory, folder):
        """places.js addNewFile / addNewFolder in a remote place."""
        title = "New Folder" if folder else "New File"
        name, ok = QInputDialog.getText(self, title, "Name:")
        if not ok or not name:
            return None
        service = self._places._service()

        def create():
            connection, path, location = service.connection_for_uri(directory)
            new_path = remotefiles.join(path, name)
            if folder:
                connection.mkdir(new_path)
            else:
                connection.write(new_path, b"")
            return remote_places.make_uri(remotefiles.server_of(directory), new_path)
        uri = self._remote_call(title, create)
        if uri is None:
            return None
        self._places.refresh(directory)
        if not folder:
            self.open_file(uri)
        return uri

    def _places_target_dir(self, paths):
        """The folder a Places action works in: the selected folder, a
        selected file's, else (nothing or several selected) the place."""
        if len(paths) != 1:
            return self._places.place()
        return paths[0] if os.path.isdir(paths[0]) else os.path.dirname(paths[0])

    def _places_focused(self):
        return self._places.tree.hasFocus()

    def places_find(self, paths=None, replace=False):
        """places.js doFindInPlace / doReplaceInPlace: Find (or Replace)
        in Files, in the selected folder, a selected file's, or the place."""
        if paths is None:
            paths = self._places.selected_paths()
        self.open_find_bar(replace=replace, search_in=SEARCH_FILES, dirs=self._places_target_dir(paths))

    PLACES_MIME = "x-application/komodo-places"

    def places_copy(self, paths=None, copying=True):
        """doCopyPlaceItem / doCutPlaceItem: the items on the clipboard,
        marked as copied or cut; a cut item moves when it is pasted."""
        if paths is None:
            paths = self._places.selected_paths()
        if not paths:
            paths = [self._places.place()]
        urls = [QUrl(p) if remotefiles.is_remote(p) else QUrl.fromLocalFile(p) for p in paths]
        data = QMimeData()
        data.setUrls(urls)
        data.setText("\n".join(p if remotefiles.is_remote(p) else u.toString() for p, u in zip(paths, urls)))
        data.setData(self.PLACES_MIME, b"1" if copying else b"0")
        QApplication.clipboard().setMimeData(data)

    def _places_clipboard(self):
        """(local paths on the clipboard, whether they are copied)."""
        data = QApplication.clipboard().mimeData()
        if data is None:
            return [], True
        if data.hasUrls():
            paths = [u.toLocalFile() for u in data.urls() if u.isLocalFile()]
        else:
            paths = [QUrl(line.strip()).toLocalFile() if line.strip().startswith("file:") else line.strip()
                     for line in data.text().splitlines()]
        paths = [os.path.abspath(p.rstrip(os.sep) or os.sep) for p in paths if p and os.path.exists(p)]
        copying = bytes(data.data(self.PLACES_MIME)) != b"0" if data.hasFormat(self.PLACES_MIME) else True
        return paths, copying

    def _places_clipboard_items(self):
        """(local paths and remote URIs on the clipboard, whether they
        are copied)."""
        paths, copying = self._places_clipboard()
        data = QApplication.clipboard().mimeData()
        if data is None:
            return paths, copying
        lines = ([u.toString() for u in data.urls()] if data.hasUrls()
                 else [line.strip() for line in data.text().splitlines()])
        uris = [line for line in lines if remotefiles.is_remote(line)]
        return paths + uris, copying

    def places_paste(self, paths=None):
        """doPastePlaceItem: the clipboard's files into the selected
        folder (a selected file's, or the place); cut ones move, and the
        clipboard is emptied then."""
        if paths is None:
            paths = self._places.selected_paths()
        items, copying = self._places_clipboard_items()
        if self._places.is_remote() or any(remotefiles.is_remote(i) for i in items):
            if not items:
                return False
            target = (self._remote_target_dir(paths) if self._places.is_remote()
                      else self._places_target_dir(paths))
            return self._remote_paste(items, target, copying)
        sources, copying = self._places_clipboard()
        if not sources:
            return False
        target = self._places_target_dir(paths)
        problem = places_dnd.drop_problem(sources, target, copying)
        if problem:
            self.status_bar.showMessage(problem, 5000)
            return False
        self.finish_file_copy(sources, target, copying)
        if not copying:
            QApplication.clipboard().clear()
        return True

    def _remote_paste(self, items, target, copying):
        """doPastePlaceItem with a remote side: each item copied (or
        moved: on one server, renamed) into the remote or local `target`."""
        service = self._places._service()
        done, failed = [], []
        for item in items:
            result = self._remote_call("Paste", remote_places.transfer, service, item, target, copying)
            if result is None:
                failed.append(item)
                continue
            destination, renamed = result
            done.append(item)
            self._places_undo = (item, destination) if renamed else None
            if not copying and remotefiles.is_remote(item):
                self._places.refresh(remote_places.parent_uri(item))
        if self._places.is_remote():
            self._places.refresh(target)
        if done and not copying:
            QApplication.clipboard().clear()
        if done:
            self.status_bar.showMessage(
                (places_dnd.COPIED if copying else places_dnd.MOVED).format(", ".join(done), target), 5000)
        return bool(done) and not failed

    def places_undo(self):
        """undoTreeOperation: the last move in Places, moved back."""
        if self._places_undo is None:
            return False
        source, destination = self._places_undo
        self._places_undo = None
        if remotefiles.is_remote(source):
            def rename_back():
                connection, path, _location = self._places._service().connection_for_uri(destination)
                connection.rename(path, remote_places.split_uri(source)[1])
                return True
            if not self._remote_call("Undo", rename_back):
                return False
            for uri in (source, destination):
                self._places.refresh(remote_places.parent_uri(uri))
            return True
        try:
            shutil.move(destination, source)
        except OSError as exc:
            alert(get_global_prefs(), str(exc), parent=self)
            return False
        prefix = destination.rstrip(os.sep)
        for editor in self._file_editors():
            path = os.path.abspath(editor.filepath) if not remotefiles.is_remote(editor.filepath) else None
            if path and (path == prefix or path.startswith(prefix + os.sep)):
                self._file_moved(editor, path, source.rstrip(os.sep) + path[len(prefix):])
        return True

    def places_compare_file_with(self, path, ask=None):
        """compareFileWith: the file against one chosen."""
        remote = remotefiles.is_remote(path)
        other = (ask or (lambda d: QFileDialog.getOpenFileName(self, "Compare File With", d)[0]))(
            os.path.expanduser("~") if remote else os.path.dirname(path))
        if other and remote:
            self._remote_call("Compare File With", self.open_diff_window, path, other)
        elif other:
            self.open_diff_window(path, other)
        return bool(other)

    def _folder_templates_dir(self):
        """<userDataDir>/folder-templates."""
        return os.path.join(troubleshooting.data_dir(), "folder-templates")

    def use_folder_template(self, item, target=None, ask_dir=None, fetch=None):
        """peFolderTemplate.js useFolderTemplate: the folder (or ZIP) of
        `item` (a tool, or its URL) copied into a folder chosen, by
        default `target` or the place."""
        url = item.value.strip() if hasattr(item, "value") else item
        start = target or self._places.place()
        path = (ask_dir or (lambda d: QFileDialog.getExistingDirectory(
            self, folder_templates.UNPACK_PROMPT, d)))(start)
        if not path:
            return False
        try:
            folder_templates.use(url, path, fetch or (lambda u: _fetch_url(u, 60)))
        except folder_templates.TemplateError as exc:
            alert(get_global_prefs(), str(exc), parent=self)
            return False
        self.status_bar.showMessage("Done", 3000)
        return True

    def new_folder_from_template(self, directory, choose=None, ask_dir=None):
        """addNewFolderFromTemplate (ko.projects.chooseFolderTemplate):
        a folder template chosen, used with `directory` as the target."""
        if choose is None:
            def choose():
                found = toolbox_model.templates(toolbox_model.scan_toolbox(self._toolbox_root),
                                                toolbox_model.FOLDER_TEMPLATE)
                dialog = TemplateChoiceDialog(found, self, title="New Folder from Template",
                                              placeholder="Search Folder Templates")
                if dialog.exec() == QDialog.DialogCode.Accepted:
                    return dialog.selected()
                return None
        item = choose()
        if item is None:
            return False
        return self.use_folder_template(item, directory, ask_dir=ask_dir)

    def new_template_from_folder(self, directory, ask_name=None):
        """createFolderTemplateFromDir: a copy of the folder kept as a
        folder template, added to the toolbox, which is shown."""
        name = (ask_name or (lambda: prompt("Enter name: ", "", "Saving Folder Template", parent=self)))()
        if not name:
            return None
        try:
            url = folder_templates.create_from_dir(directory, self._folder_templates_dir(), name)
        except folder_templates.TemplateError as exc:
            alert(get_global_prefs(), str(exc), parent=self)
            return None
        path = toolbox_model.write_data(self._toolbox_root, folder_templates.item_data(name, url))
        self._refresh_toolbox()
        self.pane_with("toolbox2viewbox").show_widget("toolbox2viewbox")
        return path

    def add_folder_template(self, folder, ask=None):
        """ko.projects.addFolderTemplate: a new folder template tool from
        folderTemplateProperties."""
        dialog = FolderTemplateDialog(parent=self)
        if not (ask or QDialog.exec)(dialog):
            return None
        values = dialog.values()
        if not values["name"]:
            return None
        path = toolbox_model.write_data(folder, folder_templates.item_data(
            values["name"], values["url"], values["author"], values["website"], values["license"]))
        self._refresh_toolbox()
        return path

    def edit_folder_template(self, item, ask=None):
        """ko.projects.folderTemplateProperties."""
        data = item.data
        dialog = FolderTemplateDialog(item.name, item.value, data.get("author", ""), data.get("website", ""),
                                      data.get("license", ""), parent=self)
        if not (ask or QDialog.exec)(dialog):
            return False
        values = dialog.values()
        toolbox_model.rewrite_data(item.path, {
            "name": values["name"] or item.name, "value": [values["url"]], "author": values["author"],
            "website": values["website"], "license": values["license"]})
        self._refresh_toolbox()
        return True

    def places_new_file_from_template(self, directory, choose=None, ask_name=None):
        """addNewFileFromTemplate (ko.projects.chooseTemplate with a
        folder): a new file from a template, saved in `directory` under a
        name asked for."""
        if choose is None:
            def choose():
                found = toolbox_model.templates(toolbox_model.scan_toolbox(self._toolbox_root))
                dialog = TemplateChoiceDialog(found, self)
                if dialog.exec() == QDialog.DialogCode.Accepted:
                    return dialog.selected()
                return None
        item = choose()
        if item is None:
            return None
        editor = self._use_template(item)
        if editor.filepath:
            return editor
        name = (ask_name or (lambda: prompt("Filename:", "", "Saving to " + directory, parent=self)))()
        if name:
            self._save_editor_to(editor, os.path.join(directory, name))
        return editor

    def edit_file_properties(self, paths=None, ask=None):
        """peFile cmd_editProperties (Alt+Return in Places):
        ko.projects.fileProperties on each selected file, the open view's
        prefs when the file is open, else its saved ones."""
        if paths is None:
            if not self._places.tree.hasFocus():
                return False
            paths = self._places.selected_paths()
        files = [p for p in paths if os.path.isfile(p)]
        for path in files:
            path = os.path.abspath(path)
            view = next((e for e in self._all_code_editors() if e.filepath
                         and os.path.abspath(e.filepath) == path), None)
            if view is not None:
                dialog = file_prefs.open_dialog(self, "view", view.prefs, view=view)
            else:
                prefs = get_document_store().prefs_for(path, self._prefs_parent_for(path))
                dialog = file_prefs.open_dialog(self, "view", prefs)
            (ask or QDialog.exec)(dialog)
        return bool(files)

    def _places_new_item(self, directory, folder):
        """places.js addNewFile / addNewFolder."""
        title = "New Folder" if folder else "New File"
        name, ok = QInputDialog.getText(self, title, "Name:")
        if not ok or not name:
            return
        path = os.path.join(directory, name)
        try:
            if folder:
                os.mkdir(path)
            else:
                with open(path, "x", encoding="utf-8"):
                    pass
        except OSError as exc:
            QMessageBox.warning(self, title, f"Could not create {path}:\n{exc}")
            return
        if not folder:
            self.open_file(path)

    def _places_rename(self, path):
        old_name = (remote_places.split_uri(path)[1].rstrip("/").rsplit("/", 1)[-1]
                    if remotefiles.is_remote(path) else os.path.basename(path))
        name, ok = QInputDialog.getText(self, "Rename", "New name:", text=old_name)
        if not ok or not name or name == old_name:
            return
        if remotefiles.is_remote(path):
            if self._remote_call("Rename", self._places._service().rename, path, name) is not None:
                self._places.refresh(remote_places.parent_uri(path))
            return
        try:
            os.rename(path, os.path.join(os.path.dirname(path), name))
        except OSError as exc:
            QMessageBox.warning(self, "Rename", f"Could not rename {path}:\n{exc}")

    def _places_delete(self, path):
        remote = remotefiles.is_remote(path)
        name = (remote_places.split_uri(path)[1].rstrip("/").rsplit("/", 1)[-1] if remote
                else os.path.basename(path))
        answer = QMessageBox.question(self, "Delete", f"Are you sure you want to delete '{name}'?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        if remote:
            # A remote item can't go to the trash.
            folder = self._places.is_folder(path)

            def delete():
                connection, server_path, _location = self._places._service().connection_for_uri(path)
                (connection.remove_tree if folder else connection.remove)(server_path)
                return True
            if self._remote_call("Delete", delete):
                self._places.refresh(remote_places.parent_uri(path))
            return
        self._places_undo = None  # deleteItems
        if not QFile.moveToTrash(path):
            QMessageBox.warning(self, "Delete", f"Could not delete {path}")

    def new_project(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "New Project", filter=f"Komodo Project (*{project_model.PROJECT_EXTENSION})"
        )
        if not path:
            return
        if not path.endswith(project_model.PROJECT_EXTENSION):
            path += project_model.PROJECT_EXTENSION
        name = os.path.splitext(os.path.basename(path))[0]
        if not self._close_for_single_project_view():
            return None
        self._add_project(project_model.create_project(path, name))
        return self._project

    def _load_template_menu_items(self, menu):
        """projectManager.loadTemplateMenuItems: the project templates
        (the active add-ons', then the user's) before the menu's last
        separator, made afresh each time the menu opens."""
        for action in menu.actions():
            if action.property("fromTemplate"):
                menu.removeAction(action)
                action.deleteLater()
        separators = [a for a in menu.actions() if a.isSeparator()]
        before = separators[-1] if separators else None
        addon_dirs = [p.path for p in addons.manager().packages.values() if p.active]
        need_separator = False
        for group in project_templates.template_tree(addon_dirs, project_templates.user_dir()):
            if group and need_separator:
                separator = QAction(menu)
                separator.setSeparator(True)
                separator.setProperty("fromTemplate", True)
                menu.insertAction(before, separator)
            need_separator = need_separator or bool(group)
            for path in group:
                label = project_templates.template_label(path)
                action = QAction("&" + label.replace("&", "&&"), menu)
                action.setProperty("fromTemplate", True)
                action.triggered.connect(lambda _checked=False, p=path: self.new_project_from_template(p))
                menu.insertAction(before, action)

    def new_project_from_template(self, template_path):
        """projectManager.newProjectFromTemplate: a new project from a
        .kpz (its files, prefs and tools), then its "oncreate" macro."""
        path, _ = QFileDialog.getSaveFileName(
            self, "New Project", filter=f"Komodo Project (*{project_model.PROJECT_EXTENSION})"
        )
        if not path:
            return None
        if not path.endswith(project_model.PROJECT_EXTENSION):
            path += project_model.PROJECT_EXTENSION
        if not self._close_for_single_project_view():
            return None
        try:
            project, tools = project_templates.create_project(template_path, path)
        except (OSError, project_templates.TemplateError) as exc:
            alert(get_global_prefs(), f"Could not create the project: {exc}", parent=self)
            return None
        self._add_project(project)
        oncreate = tools.get(project_templates.ONCREATE)
        if oncreate is not None:
            item = next((i for i in toolbox_model.scan_toolbox(os.path.dirname(oncreate)).items
                         if i.path == oncreate), None)
            if item is not None and item.type == toolbox_model.MACRO:
                self.run_macro_item(item)
                self._refresh_toolbox()
        return project

    def _create_ext_gen_project(self, target=koextgen.KOMODOLANG):
        """ko.koextgen.createExtGenProject: a new project, then the setup
        wizard, which fills it with the extension's files."""
        project = self.new_project()
        if project is None:
            return
        project_model.set_project_pref(project, koextgen.TARGET_PREF, target)
        project_model.save_project(project)
        wizard = koextgen.ExtGenWizard(koextgen.default_vars(project.path), self)
        if wizard.exec() != QDialog.DialogCode.Accepted:
            return
        data = wizard.data()
        try:
            koextgen.create_language_project(project.base_dir, data)
        except (OSError, koextgen.KoExtError) as exc:
            alert(get_global_prefs(), f"Error encountered: {exc}\nConfiguration aborted.", parent=self)
            return
        project_model.set_project_pref(project, "configured", True)
        project_model.save_project(project)
        self.status_bar.showMessage(f"Added language {data['lang']}", 5000)
        self.status_bar.showMessage(f"Extension Project {data['vars']['name']} configured!", 5000)

    def open_project(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Project", filter=f"Komodo Project (*{project_model.PROJECT_EXTENSION})"
        )
        if path:
            self.open_project_path(path)

    def open_project_path(self, path, skip_recent_open=False):
        """ko.projects.open: unless `skip_recent_open` (a workspace being
        restored brings its own files), offer to reopen the files last
        open in the project (open_recent_files_on_project_open); Cancel
        leaves the project unopened. An open project becomes the current
        one; with a single project view the current one closes first."""
        already = self._open_project_at(path)
        if already is not None:
            self.make_current_project(already)
            return True
        if not self._close_for_single_project_view():
            return False
        try:
            project = project_model.load_project(path)
        except OSError as exc:
            QMessageBox.warning(self, "Open Project", f"Could not open {path}:\n{exc}")
            return False
        reopen = False
        if not skip_recent_open and session.load_session(self._session_path, project.path)[0]:
            answer = yes_no_cancel(get_global_prefs(),
                                   "Would you like to open files that you last had open in this project?", "Yes",
                                   do_not_ask_pref="open_recent_files_on_project_open", parent=self)
            if answer == "Cancel":
                return False
            reopen = answer == "Yes"
        self._add_project(project, restore=reopen)
        return True

    # Several open projects (projectManager._projects) ----------------------

    def multiple_project_view(self):
        """places.multiple_project_view: several projects open at once,
        one of them current."""
        return bool(get_global_prefs().get(MULTIPLE_PROJECTS_PREF))

    def open_projects(self):
        """projectManager.getAllProjects."""
        return list(self._projects)

    def _open_project_at(self, path):
        path = os.path.abspath(path)
        return next((p for p in self._projects if os.path.abspath(p.path) == path), None)

    def _close_for_single_project_view(self):
        """projectManager.open: a single project view closes the current
        project before another opens; False if that was cancelled."""
        if self.multiple_project_view() or self._project is None:
            return True
        return self.close_project()

    def _add_project(self, project, restore=False):
        """projectManager._addProject: open, current, in the MRU."""
        if self.multiple_project_view():
            self._projects.append(project)
        else:
            self._projects = [project]
        self._project = project
        mru.add(get_global_prefs(), mru.PROJECT_LIST, os.path.abspath(project.path))
        self._project_opened(restore=restore)

    def make_current_project(self, project):
        """projectManager.setCurrentProject ("Make Active Project"): its
        prefs, toolbox and source control become the current ones."""
        if project is self._project or project not in self._projects:
            return
        self._projects.remove(project)
        self._projects.append(project)  # the most recently current last
        self._project = project
        self._setup_project_prefs()
        self._show_project_tree()
        self._refresh_toolbox()
        self._watch_repository()
        self.scc_ui().schedule_update()
        self.state_tool().refresh()

    def close_all_projects(self):
        """cmd_closeAllProjects; False if one was not closed."""
        for project in reversed(list(self._projects)):
            if not self.close_project(project=project):
                return False
        return True

    def _multiple_projects_pref_changed(self):
        """projectManager.switchProjectView. Komodo closed every project
        and reopened those the other view had open; here a single
        project view keeps just the current project, and a multiple one
        starts with it."""
        if not self.multiple_project_view():
            for project in [p for p in self._projects if p is not self._project]:
                self._save_session_of(project)
                self._projects.remove(project)
                mru.add(get_global_prefs(), mru.PROJECT_LIST, os.path.abspath(project.path))
            self._setup_project_prefs()
            self._refresh_toolbox()
        self._show_project_tree()

    # The preference chain (koDocumentBase._setupPreferenceChain) -------

    @staticmethod
    def _project_prefs_changed(project, prefs, name):
        if project_model.set_project_pref(project, name, prefs.get(name) if prefs.has_local(name) else None):
            project.dirty = True

    def _setup_project_prefs(self):
        """Each open project's prefs, under the global ones; every view of
        a file in a project inherits from them (the current project's
        first). _project_prefs are the current project's."""
        for project, prefs in getattr(self, "_all_project_prefs", []):
            try:
                prefs.changed.disconnect()
            except (RuntimeError, TypeError):
                pass
        self._all_project_prefs = []
        self._project_prefs = None
        ordered = ([self._project] if self._project is not None else []) + [
            p for p in reversed(self._projects) if p is not self._project]
        for project in ordered:
            prefs = PrefSet(get_global_prefs())
            prefs._values.update(project_model.project_prefs(project))
            prefs.changed.connect(lambda name, pr=project, ps=prefs: self._project_prefs_changed(pr, ps, name))
            self._all_project_prefs.append((project, prefs))
            if project is self._project:
                self._project_prefs = prefs
        for editor in self._all_code_editors():
            editor.prefs.set_parent(self._prefs_parent_for(editor.filepath))

    def _prefs_parent_for(self, path):
        """koPartService.getEffectivePrefsForURL, else the global prefs."""
        if path:
            for project, prefs in getattr(self, "_all_project_prefs", []):
                if project_model.contains_path(project, path):
                    return prefs
        return get_global_prefs()

    def _attach_file_prefs(self, editor, path):
        """A view's prefs: a peer view's (one document, one prefset), else
        the file's saved ones (docStateMRU), else fresh ones."""
        for peer in self._doc_peers(editor):
            editor.use_prefs(peer.prefs)
            return
        parent = self._prefs_parent_for(path)
        if path:
            prefs = get_document_store().prefs_for(os.path.abspath(path), parent)
        else:
            prefs = PrefSet(parent)
        editor.use_prefs(prefs)

    def _all_code_editors(self):
        return [w for w in (self.tabs.widget(i) for i in range(self.tabs.count()))
                if isinstance(w, CodeEditor)]

    def _project_opened(self, restore=False):
        self._setup_project_prefs()
        # places.js handle_project_opened: Places moves to the project's
        # directory.
        self._places.set_place(project_model.import_dir(self._project))
        self._show_project_tree()
        self._refresh_toolbox()
        self._watch_repository()
        self.scc_ui().schedule_update()
        # modules/state: project_opened activates the project's runtime.
        self.state_tool().project_opened()
        if restore:
            self._restore_session()

    def _project_dirty(self):
        """koProject.isDirty. qtedit writes project changes at once, so a
        project is only dirty until that write."""
        return self._project is not None and getattr(self._project, "dirty", False)

    def _save_project(self, project=None):
        project = project or self._project
        if project is not None:
            if not self.scc_ui().before_project_save(project):
                return False
            project_model.save_project(project)
            project.dirty = False
        return True

    def _revert_project(self, project=None):
        """projectManager.revertProject: reload it from disk."""
        project = project or self._project
        if project is None or project not in self._projects:
            return
        reloaded = project_model.load_project(project.path)
        self._projects[self._projects.index(project)] = reloaded
        if project is self._project:
            self._project = reloaded
        self._setup_project_prefs()
        self._show_project_tree()

    def _save_project_as(self, project=None):
        """ko.projects.saveProjectAs: a copy under a new name and id, which
        becomes the current project."""
        project = project or self._project
        if project is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Project As", project.path,
            f"Komodo Project (*{project_model.PROJECT_EXTENSION});;All (*)")
        if not path:
            return
        if os.path.abspath(path) == os.path.abspath(project.path):
            self._save_project(project)
            return
        project.path = path
        project.name = os.path.basename(path)
        project.id = str(uuid.uuid4())  # reassignUUIDs
        try:
            project_model.save_project(project)
        except OSError as exc:
            alert(get_global_prefs(), f'There was an error saving project "{project.name}": {exc}', parent=self)
            return
        mru.add(get_global_prefs(), mru.PROJECT_LIST, os.path.abspath(path))
        self.make_current_project(project)
        self._project_opened()

    def _rename_project(self, project=None):
        """ko.projects.renameProject: the project file renamed in place
        (ko.dialogs.renameFileWrapper), the project reopened."""
        project = project or self._project
        if project is None:
            return
        prefs = get_global_prefs()
        old_path = os.path.abspath(project.path)
        old_name = os.path.basename(old_path)
        ext = old_name.rfind(".")
        while True:
            new_name = prompt("Enter a new filename.", old_name, "Rename File or Folder",
                              (0, ext) if ext > 0 else None, parent=self)
            if not new_name:
                return
            if "/" not in new_name and "\\" not in new_name and ".." not in new_name:
                break
            alert(prefs, "The file can be renamed in place, but not moved to a new directory.", parent=self)
        if new_name == old_name:
            return
        new_path = os.path.join(os.path.dirname(old_path), new_name)
        if not self.close_project(project=project):
            return
        mru.remove(prefs, mru.PROJECT_LIST, old_path)
        try:
            os.rename(old_path, new_path)
            project.path = new_path
            project.name = new_name
            project_model.save_project(project)  # partSvc.renameProject updates the name field
        except OSError as exc:
            alert(prefs, f"Failed to rename {old_path} to {new_path}: {exc}", parent=self)
            self.open_project_path(old_path, skip_recent_open=True)
            return
        self.open_project_path(new_path, skip_recent_open=True)

    def _show_project_in_places(self):
        if self._project is not None:
            self._places.set_place(project_model.import_dir(self._project))

    def _project_not_in_places(self):
        return (self._project is not None
                and os.path.normpath(self._places.place() or "")
                != os.path.normpath(project_model.import_dir(self._project)))

    def _open_sample_project(self):
        """cmd_sampleProject: <user data dir>/samples/sample_project.komodoproject,
        installed from Komodo's samples (installSamples) when missing."""
        config_dir = userdata.location(QStandardPaths.StandardLocation.AppConfigLocation)
        path = os.path.join(config_dir, "samples", "sample_project.komodoproject")
        if not os.path.exists(path):
            answer = QMessageBox.question(
                self, "Komodo", f"The sample project could not be found at '{path}'. Your Komodo samples "
                "directory may be corrupt. Would you like Komodo to re-generate the samples tree?",
                QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if answer != QMessageBox.StandardButton.Ok:
                return
            project_model.install_samples(os.path.join(config_dir, "samples"))
        self.open_project_path(path)

    def close_project(self, closing_window=False, project=None):
        """projectManager.closeProject (the current project unless
        `project`): unless the window is closing, offer to close the
        project's open files (close_all_files_on_project_close), saving
        the modified ones the user picks. The most recently current of
        the other open projects becomes current. False if cancelled."""
        project = project or self._project
        if project is None or project not in self._projects:
            return True
        self._save_session_of(project)
        if not closing_window:
            editors = [e for e in self._all_code_editors()
                       if e.filepath and project_model.contains_path(project, e.filepath)]
            if editors:
                answer = yes_no_cancel(
                    get_global_prefs(), "Would you like Komodo to close the opened files from the current project "
                    f"({project.name})?", "No", do_not_ask_pref="close_all_files_on_project_close", parent=self)
                if answer == "Cancel":
                    return False
                if answer == "Yes":
                    if not self._offer_to_save(editors, "Save selected files before closing them?"):
                        return False
                    for editor in editors:
                        self._close_tab(self.tabs.indexOf(editor), offer_to_save=False)
        if project is self._project:
            self.state_tool().project_closing(project)
        self._projects.remove(project)
        mru.add(get_global_prefs(), mru.PROJECT_LIST, os.path.abspath(project.path))
        if project is self._project:
            self._project = self._projects[-1] if self._projects else None
        self._setup_project_prefs()
        self._show_project_tree()
        self._refresh_toolbox()
        self._watch_repository()
        self.scc_ui().schedule_update()
        if not closing_window:
            self.state_tool().refresh()
        return True

    def _show_project_context_menu(self, pos):
        tree = self._places.projects_tree
        menu = QMenu(self)
        index = tree.indexAt(pos)
        project_path = index.data(PROJECT_PATH_ROLE) if index.isValid() else None
        clicked = self._project_for_index(index)
        if clicked is not None and (clicked is not self._project or self.multiple_project_view()):
            self._fill_project_context_menu_mpv(menu, clicked, index.data(NODE_ROLE))
            menu.exec(tree.viewport().mapToGlobal(pos))
            return
        if not index.isValid():
            if self._project is not None:
                return  # initProjectsContextMenu: no menu below the rows
            menu.addAction(icons.icon("archive"), "New Project...").triggered.connect(self.new_project)
            menu.addAction(icons.icon("folder2"), "Open Project...").triggered.connect(self.open_project)
            menu.exec(tree.viewport().mapToGlobal(pos))
            return
        self._fill_project_context_menu(menu, project_path, index.data(NODE_ROLE))
        menu.exec(tree.viewport().mapToGlobal(pos))

    def _fill_project_context_menu(self, menu, project_path, node):
        """placesSubpanelProjectsContextMenu_SPV for a project row (the
        current project's, or a recent one's: `project_path`) or one of
        the current project's files, groups and folders (`node`)."""
        commands = self._commands
        if node is None:
            kind = "project" if self._open_project_at(project_path) is not None else "unopened_project"
        elif isinstance(node, project_model.ProjectFolder):
            kind = "livefolder" if node.url else "folder"
        else:
            kind = "file"
        current = kind == "project"

        def item(label, slot, enabled=True):
            action = menu.addAction(label)
            action.setEnabled(bool(enabled))
            action.triggered.connect(slot)
            return action
        if kind in ("project", "unopened_project"):
            item("Show in Places", self._show_project_in_places, current)
            item("Close Project", self.close_project, current)
            item("Save Project", self._save_project, current and self._project_dirty())
            item("Save Project As...", self._save_project_as, current)
            item("Rename Project...", self._rename_project, current and commands["cmd_renameProject"].enabled())
            item("Revert Project", self._revert_project, current and self._project_dirty())
        if kind not in ("file", "livefolder"):
            add = menu.addMenu("Add")
            add.setEnabled(kind != "unopened_project")
            self._fill_project_add_menu(add, node if kind == "folder" else None)
        if kind in ("file", "livefolder", "folder"):
            path = project_model.file_path(self._project, node) if node.url else None
            local = path is not None and not remotefiles.is_remote(path)
            if kind in ("file", "livefolder"):
                self.scc_ui().add_project_menu(menu, [path] if path else [])
            item("Show in File Manager", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(
                path if os.path.isdir(path) else os.path.dirname(path))), local)
            item("Remove", lambda: self._remove_project_node(node))
            return
        if current:
            # project_places.js / peSCC: menu_projCtxt_SCCmenu, on the
            # project file.
            self.scc_ui().add_project_menu(menu, [os.path.abspath(self._project.path)])
        menu.addSeparator()
        item("Open Project", lambda: self.open_project_path(project_path), not current)
        item("Open Project In New Window",
             lambda: open_window(restore=False, project=project_path), not current)
        item("Remove from Recent Projects", lambda: self._remove_project_listing(project_path), not current)
        menu.addSeparator()
        item("Project Preferences", self._edit_project_prefs, current)

    def _fill_project_context_menu_mpv(self, menu, project, node):
        """placesSubpanelProjectsContextMenu_MPV: an open project's row
        (current or not) or one of its files, groups and folders. Every
        item acts on the clicked project."""
        if node is None:
            kind = "project"
        elif isinstance(node, project_model.ProjectFolder):
            kind = "livefolder" if node.url else "folder"
        else:
            kind = "file"
        current = project is self._project

        def item(label, slot, enabled=True):
            action = menu.addAction(label)
            action.setEnabled(bool(enabled))
            action.triggered.connect(lambda _c=False: slot())
            return action
        dirty = getattr(project, "dirty", False)
        path = project.path if kind == "project" else (
            project_model.file_path(project, node) if node.url else None)
        if kind == "project":
            item("Open Project In New Window", lambda: None, False)  # projectIsOpen
            item("Show Project in Places",
                 lambda: self._places.set_place(project_model.import_dir(project)))
            item("Make Active Project", lambda: self.make_current_project(project), not current)
            item("Close Project", lambda: self.close_project(project=project))
            item("Save Project", lambda: self._save_project(project), dirty)
            item("Save Project As...", lambda: self._save_project_as(project))
            item("Rename Project...", lambda: self._rename_project(project))
            item("Revert Project", lambda: self._revert_project(project), dirty)
        if kind == "file":
            item("Open File", lambda: self.open_file(path))
        if kind in ("file", "project"):
            item("Refresh Status", self._refresh_status)
            item("Compare File With...", lambda: self.places_compare_file_with(path))
        if kind == "livefolder":
            item("Show in Places", lambda: self._places.set_place(path))
        if kind == "folder":
            item("Rename...", lambda: self._rename_project_group(project, node))
        group = node if kind == "folder" else None
        if kind in ("folder", "project"):
            add = menu.addMenu("Add")
            self._fill_project_add_menu(add, group, project)
        if kind == "folder":
            item("Import Package...", lambda: self._import_project_package(project, group))
        menu.addSeparator()
        if kind == "folder":
            item("Export As Project File...", lambda: self._export_group_as_project_file(project, group))
        if kind in ("folder", "project"):
            item("Export Package...", lambda: self._export_project_package(project, group))
        if kind == "project":
            item("Create Template From Project...", lambda: self._create_project_template(project))
        if kind == "folder":
            menu.addSeparator()
        if kind in ("file", "livefolder", "project"):
            # project_places.js / peSCC: menu_projCtxt_SCCmenu, where the
            # Publishing menu goes (after ..._save_separator_2).
            self.scc_ui().add_project_menu(menu, [os.path.abspath(path)] if path else [])
        local = path is not None and not remotefiles.is_remote(path)
        item("Show in File Manager", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(
            path if os.path.isdir(path) else os.path.dirname(path))), local and kind != "folder")
        if kind != "project":
            item("Remove", lambda: self._remove_project_node(node, project))
        else:
            item("Remove", lambda: None, False)
            item("Project Preferences", lambda: self._edit_project_prefs(project))

    # Packages (koProjectPackageService) ------------------------------------

    def _import_project_package(self, project, group=None, ask=None):
        """importFromPackage: a .kpz's parts in a new group of `group`."""
        from qtedit.addons import _config_dir
        path = (ask or (lambda: QFileDialog.getOpenFileName(
            self, "Select Package to Import", project.base_dir, "Komodo Package (*.kpz);;All (*)")[0]))()
        if not path:
            return None
        try:
            new_group, tools = project_package.import_package(
                path, project, group, os.path.join(_config_dir(), project_package.EXTRACT_DIR_NAME))
        except (OSError, ValueError, project_package.PackageError) as exc:
            alert(get_global_prefs(), f"Could not load the Komodo package at: '{path}'", str(exc), parent=self)
            return None
        self._show_project_tree()
        if tools:
            self._refresh_toolbox()
        return new_group

    def _export_project_package(self, project, group=None, ask=None):
        """exportPackageItems: the group, or the project's contents, as a
        .kpz."""
        name = group.name if group is not None else os.path.splitext(project.name)[0]
        path = (ask or (lambda: QFileDialog.getSaveFileName(
            self, "Export Selected Items to a Package", os.path.join(project.base_dir, name + ".kpz"),
            "Komodo Package (*.kpz);;All (*)")[0]))()
        if not path:
            return None
        try:
            path = project_package.package_items([(project, group)], path)
        except (OSError, ValueError, project_package.PackageError) as exc:
            alert(get_global_prefs(), f"An error occurred while attempting to export the package:\n\n{exc}",
                  parent=self)
            return None
        self.status_bar.showMessage(f"The package has been exported successfully to {path}", 5000)
        return path

    def _export_group_as_project_file(self, project, group, ask=None):
        """exportItems: the group as a project file of its own."""
        path = (ask or (lambda: QFileDialog.getSaveFileName(
            self, "Export Selected Items To...", os.path.join(project.base_dir, "exported.komodoproject"),
            f"Komodo Project (*{project_model.PROJECT_EXTENSION});;All (*)")[0]))()
        if not path:
            return None
        try:
            return project_package.export_as_project_file(project, group, path)
        except OSError as exc:
            alert(get_global_prefs(), f"There was an error exporting project {os.path.basename(path)}:{exc}",
                  parent=self)
            return None

    def _create_project_template(self, project, ask=None, ask_save=None):
        """saveProjectAsTemplate (Komodo 12.10 kept the menu item but lost
        the function, 66253a51c): the saved project packaged as a .kpz in
        the user's project templates, for Project > New From Template."""
        remote = [n.url for n in project_package.walk(project.folders, project.files)
                  if project_model.is_remote_url(n.url)]
        if remote:
            alert(get_global_prefs(), "Project templates with remote items aren't supported",
                  ("For URI " if len(remote) == 1 else "For URIs ") + ", ".join(remote), parent=self)
            return None
        if getattr(project, "dirty", False):
            answer = (ask_save or (lambda: yes_no(
                get_global_prefs(), "Save the project and continue?",
                text="Projects need to be saved before Komodo will export them as a package.\n"
                     "Do you want Komodo to save the project and continue?", parent=self)))()
            if answer != "Yes":
                return None
            self._save_project(project)
        directory = os.path.join(project_templates.user_dir(), "My Templates")
        os.makedirs(directory, exist_ok=True)
        name = os.path.splitext(project.name)[0]
        path = (ask or (lambda: QFileDialog.getSaveFileName(
            self, "Create Template From Project", os.path.join(directory, name + ".kpz"),
            "Komodo Package (*.kpz);;All (*)")[0]))()
        if not path:
            return None
        try:
            return project_package.package_project(project, path)
        except (OSError, project_package.PackageError) as exc:
            alert(get_global_prefs(), "Error saving the project as a template.", str(exc), parent=self)
            return None

    def _rename_project_group(self, project, group, ask=None):
        """manager.renameGroup: a group's new name."""
        name = (ask or (lambda old: prompt("Enter a new name:", old, "Rename Group", parent=self)))(group.name)
        if not name or name == group.name:
            return
        group.name = name
        project_model.save_project(project)
        self._show_project_tree()

    def _fill_project_add_menu(self, menu, group=None, project=None):
        """placesSubpanelProjects_AddItemsMenu: into the project, or
        into the group `group`, of the current or another open
        `project`."""
        def add(label, slot):
            menu.addAction(label).triggered.connect(lambda _checked=False: slot())
        add("New File...", lambda: self._new_project_file(group, project=project))
        add("New Group...", lambda: self._add_group_to_project(group, project=project))
        add("Existing File...", lambda: self._add_file_to_project(group, project=project))
        add("Existing Folder...", lambda: self._add_folder_to_project(group, project=project))
        add("Existing Remote File...", lambda: self._add_remote_to_project(group, folder=False, project=project))
        add("Existing Remote Folder...", lambda: self._add_remote_to_project(group, folder=True, project=project))

    def _remove_project_listing(self, path):
        """removeProjectListing: off the recent projects list."""
        mru.remove(get_global_prefs(), mru.PROJECT_LIST, path)
        self._show_project_tree()

    def _new_project_file(self, group=None, ask=None, project=None):
        """addNewFile: a new, empty file in the project's directory,
        added to the project (or group) and opened."""
        project = project or self._project
        name = (ask or (lambda: QInputDialog.getText(self, "New File", "Name:")))()
        if isinstance(name, tuple):
            name = name[0] if name[1] else ""
        if not name:
            return None
        path = os.path.join(project_model.import_dir(project), name)
        try:
            with open(path, "x", encoding="utf-8"):
                pass
        except OSError as exc:
            QMessageBox.warning(self, "New File", f"Could not create {path}:\n{exc}")
            return None
        project_model.add_file(project, path, group)
        self._show_project_tree()
        self.open_file(path)
        return path

    def _add_remote_to_project(self, group=None, folder=False, browse=None, project=None):
        """addRemoteFile / addRemoteFolder: remote files, or a remote
        folder's contents, into the project."""
        project = project or self._project
        browse = browse or (lambda mode, title: remote_ui.browse(
            self, mode, "", title=title, open_server_prefs=self._open_server_prefs,
            open_help=self._open_remote_help))
        if folder:
            uris = browse(remote_ui.MODE_FOLDER, "Select a directory")[:1]
        else:
            uris = browse(remote_ui.MODE_OPEN, "Add Remote Files")
        if not uris:
            return False
        service = self._places._service()

        def list_dir(uri):
            connection, path, _location = service.connection_for_uri(uri)
            return [(entry.name, entry.is_dir) for entry in connection.list(path, refresh=True)]
        for uri in uris:
            if folder:
                if self._remote_call("Add Remote Folder", project_model.import_remote_folder,
                                     project, uri, list_dir, group) is None:
                    return False
            else:
                project_model.add_file(project, uri, group)
        self._show_project_tree()
        return True

    def _add_file_to_project(self, group=None, project=None):
        path, _ = QFileDialog.getOpenFileName(self, "Add File to Project")
        if path:
            project_model.add_file(project or self._project, path, group)
            self._show_project_tree()

    def _add_folder_to_project(self, group=None, project=None):
        path = QFileDialog.getExistingDirectory(self, "Add Folder to Project")
        if path:
            project_model.import_folder_snapshot(project or self._project, path, group)
            self._show_project_tree()

    def _add_group_to_project(self, group=None, project=None):
        name, ok = QInputDialog.getText(self, "New Group", "Name:")
        if ok and name:
            project_model.add_group(project or self._project, name, group)
            self._show_project_tree()

    def _remove_project_node(self, node, project=None):
        project_model.remove_node(project or self._project, node)
        self._show_project_tree()

    def _build_toolbox(self):
        config_dir = userdata.location(QStandardPaths.StandardLocation.AppConfigLocation)
        self._toolbox_root = os.path.join(config_dir, "toolbox")
        toolbox_model.ensure_default_toolbox(self._toolbox_root)
        toolbox_model.import_file_templates(self._toolbox_root)
        toolbox_model.import_abbreviations(self._toolbox_root)
        toolbox_model.import_sample_tools(self._toolbox_root)
        tutorial_files.import_tutorials(self._toolbox_root)
        self._abbreviations = abbrev.Abbreviations(self._abbreviation_trees)
        self._session_path = os.path.join(config_dir, session.FILENAME)

        self._toolbox_panel = ToolboxPanel(get_global_prefs(), self._fill_toolbox_cog_menu)
        self._toolbox_panel.changed.connect(self._refresh_toolbox)
        self._toolbox_view = self._toolbox_panel.view
        self._toolbox_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._toolbox_view.customContextMenuRequested.connect(
            self._show_toolbox_context_menu
        )
        self._toolbox_view.doubleClicked.connect(self._on_toolbox_double_clicked)
        self._refresh_toolbox()

        self.right_pane.add_widget("toolbox2viewbox", "Toolbox", self._toolbox_panel)

        self._run_pane = run.RunOutputPane()
        self.bottom_pane.add_widget("runoutput-desc-tabpanel", "Command Output", self._run_pane)
        self._runner = run.Runner(self, self._run_pane)
        self._notifications = NotificationsWidget(parent=self)
        self.bottom_pane.add_widget(notifications_pane.WIDGET_ID, notifications_pane.LABEL,
                                    self._notifications, "info2")
        # modules/console: the Console widget (position 100, after the
        # Command Output).
        self._console = ConsolePane(self, get_global_prefs())
        self.bottom_pane.add_widget("console-widget", "Console", self._console)
        # modules/klint: the Syntax Checking Status widget.
        self._klint = klint.KlintPane(parent=self)
        self.bottom_pane.add_widget("klint_tabpanel", "Syntax Checking Status", self._klint, "circle-code")

    def _refresh_toolbox(self):
        """The global toolbox with the current project's tools; with
        several projects open, every open project's (toolbox2
        addProject), under the project's name."""
        project_toolbox_root = None
        if self._project is not None:
            project_toolbox_root = os.path.join(self._project.base_dir, ".komodotools")
            os.makedirs(project_toolbox_root, exist_ok=True)
        if len(self._projects) > 1:
            project_toolbox_root = []
            for project in self._projects:
                tools = os.path.join(project.base_dir, ".komodotools")
                os.makedirs(tools, exist_ok=True)
                project_toolbox_root.append((project.name, tools))
        view = self._toolbox_view
        old = view.model()
        expanded = set()
        if old is not None:
            def visit(parent):
                for row in range(old.rowCount(parent)):
                    index = old.index(row, 0, parent)
                    if view.isExpanded(index):
                        expanded.add(index.data(TOOLBOX_PATH_ROLE))
                        visit(index)
            visit(QModelIndex())
        panel = self._toolbox_panel
        self._toolbox_panel.set_model(build_toolbox_model(
            self._toolbox_root, project_toolbox_root, panel.sort_direction(), panel.pattern()))
        if expanded and not panel.pattern():
            model = view.model()

            def reopen(parent):
                for row in range(model.rowCount(parent)):
                    index = model.index(row, 0, parent)
                    if index.data(TOOLBOX_PATH_ROLE) in expanded:
                        view.expand(index)
                        reopen(index)
            reopen(QModelIndex())
        self._abbreviations.invalidate()
        self._trigger_trees = None  # call_hooked_macros scans again
        self._rebuild_custom_menus()

    def _toolbox_trees(self):
        """The loaded toolboxes: the global one and the open projects'."""
        trees = [toolbox_model.scan_toolbox(self._toolbox_root)]
        projects = self._projects if len(self._projects) > 1 else [p for p in (self._project,) if p]
        for project in projects:
            trees.append(toolbox_model.scan_toolbox(os.path.join(project.base_dir, ".komodotools")))
        return trees

    def _rebuild_custom_menus(self):
        """peMenu onToolboxLoaded: the toolboxes' custom menus after the
        menubar's own, their custom toolbars in a second toolbar row,
        each by priority; toolbars the user hid stay hidden
        (hidden_toolbars)."""
        bar = self.menuBar()
        for menu in getattr(self, "_custom_menus", []):
            bar.removeAction(menu.menuAction())
            menu.deleteLater()
        old_toolbars = getattr(self, "_custom_toolbars", [])
        if old_toolbars:
            self.removeToolBarBreak(old_toolbars[0])
        for toolbar in old_toolbars:
            self.removeToolBar(toolbar)
            toolbar.setParent(None)
            toolbar.deleteLater()
        trees = self._toolbox_trees()
        self._custom_menus = []
        for folder in custom_menus.containers(trees, toolbox_ops.MENU):
            menu = custom_menus.build_menu(folder, lambda item: self.invoke_tool(item), bar)
            bar.addMenu(menu)
            self._custom_menus.append(menu)
        self._custom_toolbars = []
        for folder in custom_menus.containers(trees, toolbox_ops.TOOLBAR):
            toolbar = custom_menus.build_toolbar(folder, lambda item: self.invoke_tool(item), self)
            if not self._custom_toolbars:
                self.addToolBarBreak()
            self.addToolBar(toolbar)
            self._custom_toolbars.append(toolbar)
        self._apply_custom_toolbar_visibility()

    def _toolbars_shown(self):
        toolbar = getattr(self, "_toolbar", None)
        return toolbar is None or not toolbar.isHidden()

    def _apply_custom_toolbar_visibility(self):
        hidden = custom_menus.hidden_ids(get_global_prefs())
        shown = self._toolbars_shown()
        for toolbar in getattr(self, "_custom_toolbars", []):
            toolbar.setVisible(shown and toolbar.objectName() not in hidden)

    def _toggle_toolbars(self):
        """cmd_toggleToolbars: the whole toolbox, the custom toolbars too."""
        self._toolbar.setVisible(not self._toolbar.isVisible())
        self._apply_custom_toolbar_visibility()

    def _toggle_custom_toolbar(self, toolbar_id):
        """A custom toolbar's View > Toolbars item
        (toggleToolbarVisibility, toggleToolbarHiddenStateInPref)."""
        prefs = get_global_prefs()
        custom_menus.set_hidden(prefs, toolbar_id, toolbar_id not in custom_menus.hidden_ids(prefs))
        self._apply_custom_toolbar_visibility()

    def _fill_toolbars_menu_custom(self, menu):
        """#popup_toolbars: the custom toolbars' items after the
        popup_toolbars_custom_separator, which shows only with them."""
        for action in menu.actions():
            if action.property("koCustomToolbar"):
                menu.removeAction(action)
                action.deleteLater()
        actions = menu.actions()
        customize = next((a for a in actions if a.data() == "cmd_CustomizeToolbars"), None)
        at = actions.index(customize) if customize is not None else len(actions)
        separator = actions[at - 1] if at and actions[at - 1].isSeparator() else None
        toolbars = getattr(self, "_custom_toolbars", [])
        if separator is not None:
            separator.setVisible(bool(toolbars))
        hidden = custom_menus.hidden_ids(get_global_prefs())
        for toolbar in toolbars:
            action = QAction(toolbar.windowTitle(), menu)
            action.setProperty("koCustomToolbar", True)
            action.setCheckable(True)
            action.setChecked(toolbar.objectName() not in hidden)
            action.triggered.connect(lambda _c=False, t=toolbar.objectName(): self._toggle_custom_toolbar(t))
            menu.insertAction(customize, action)

    def createPopupMenu(self):
        """#context-toolbox-menu: a copy of View > Toolbars
        (updateToolboxContextMenu)."""
        menu = self._menu_builder.context_menu("popup_toolbars", self)
        self._fill_toolbars_menu_custom(menu)
        return menu

    def _abbreviation_trees(self):
        trees = [toolbox_model.scan_toolbox(self._toolbox_root)]
        if self._project is not None:
            trees.append(toolbox_model.scan_toolbox(os.path.join(self._project.base_dir, ".komodotools")))
        return trees

    def _insert_abbreviation(self, editor, item):
        return abbrev.insert_item(
            editor, item, prefs=editor.prefs, project=self._project, parent=self,
            alert=lambda message, text=None: alert(get_global_prefs(), message, text, parent=self),
            notify=lambda message: self.status_bar.showMessage(message, 5000),
            ejs=self._render_snippet_ejs(editor))

    def expand_abbreviation(self):
        """cmd_expandAbbrev (ko.abbrev.expandAbbrev)."""
        editor = self._editor()
        if editor is None:
            return False
        inserted, message = self._abbreviations.expand(editor, self._insert_abbreviation)
        if message:
            self.status_bar.showMessage(message, 5000)
        return inserted

    def expand_auto_abbreviation(self, editor):
        """A trigger character was typed (the editor's keypress handler)."""
        if self._macro_recorder.mode == macros.RECORDING:
            return False
        item = self._abbreviations.expand_auto(editor, self._insert_abbreviation)
        if item is None:
            return False
        self.status_bar.showMessage(abbrev.INSERTED_AUTO.format(item.name), 5000)
        return True

    def _indent(self):
        """cmd_indent, after Tab's turn as an auto-abbreviation trigger."""
        editor = self._editor()
        if editor is None:
            return
        if editor._typed_trigger("\t"):
            return
        editor_commands.indent(editor, bool(editor.prefs.get("editTabCompletes")),
                               bool(editor.prefs.get("repositionCaretAfterTab")))

    def _on_toolbox_double_clicked(self, index):
        item = index.data(TOOLBOX_ITEM_ROLE)
        if item is None:
            return  # a folder row -- let the view's default expand/collapse handle it
        self.invoke_tool(item)

    def invoke_tool(self, item):
        """ko.toolbox2.invokeTool."""
        if item.type in (toolbox_model.SNIPPET, toolbox_model.COMMAND, toolbox_model.MACRO,
                         toolbox_model.TEMPLATE):
            self._macro_recorder.record_part(item.type, item.name)
        if item.type == toolbox_model.SNIPPET:
            self._insert_snippet(item)
        elif item.type == toolbox_model.COMMAND:
            self._run_toolbox_command(item)
        elif item.type == toolbox_model.MACRO:
            self.run_macro_item(item)
        elif item.type == toolbox_model.TEMPLATE:
            self._use_template(item)
        elif item.type == toolbox_model.FOLDER_TEMPLATE:
            self.use_folder_template(item)
        elif item.type == toolbox_model.URL:
            hyperlinks.open_url(item.value.strip())  # invoke_openURLInBrowser
        elif item.type == toolbox_model.TUTORIAL:
            tutorials.start_item(self, item)  # invoke_startTutorial

    def _insert_snippet(self, item):
        """peSnippet.js snippetInsert."""
        editor = self._editor()
        if editor is None:
            return
        QWidget.setFocus(editor)
        snippet = snippets.Snippet.from_data(item.name, item.value, item.data)
        snippets.insert(editor, snippet, prefs=editor.prefs, project=getattr(self, "_project", None),
                        parent=self,
                        alert=lambda message, text=None: alert(get_global_prefs(), message, text, parent=self),
                        notify=lambda message: self.status_bar.showMessage(message, 5000),
                        ejs=self._render_snippet_ejs(editor))

    def _use_template(self, item):
        """peTemplate.js useTemplate: into the current buffer if it is an
        empty editor, else into a new one in the template's language."""
        editor = self._editor()
        if editor is None or editor.toolbox_item is not None or editor.length():
            editor = self.new_file(item.language or None)
        editor.beginUndoAction()
        editor.insertText(0, item.value)
        editor.endUndoAction()
        editor.gotoPos(0)
        QWidget.setFocus(editor)
        return editor

    def _new_from_template(self):
        """ko.projects.chooseTemplate."""
        found = toolbox_model.templates(toolbox_model.scan_toolbox(self._toolbox_root))
        prefs = get_global_prefs()
        recent = mru.entries(prefs, mru.TEMPLATE_LIST)[:mru.size(prefs, mru.TEMPLATE_LIST)]
        dialog = TemplateChoiceDialog(found, self, recent=recent)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.selected() is not None:
            template = dialog.selected()
            mru.add(prefs, mru.TEMPLATE_LIST, template.path)
            self._use_template(template)

    def _save_as_template(self):
        """views.p.js do_cmd_saveAsTemplate: the buffer as a template in
        the toolbox's root, then the toolbox shown."""
        editor = self._editor()
        if editor is None:
            return
        name = prompt("Enter name for new template", "", "Saving New Template ..", parent=self)
        if not name:
            return
        toolbox_model.create_item(self._toolbox_root, name, toolbox_model.TEMPLATE,
                                  editor.current_text(), language=editor.language_name() or "")
        self._refresh_toolbox()
        self.pane_with("toolbox2viewbox").show_widget("toolbox2viewbox")

    def language_help(self):
        """ko.help.language: look the word at the caret up with the help
        command of the language there (XML's primary language instead)."""
        editor = self._editor()
        language = None
        if isinstance(editor, CodeEditor):
            language = editor.sub_language()
            if language == "XML":
                language = editor.language_name()
        command, name = help_menu.language_help_command(language, get_global_prefs())
        self._run_help_command(command, name)

    def _run_help_command(self, command, name):
        if command:
            self._runner.command(command, runIn=run.NO_CONSOLE, openOutputWindow=False, name=name)

    def _run_toolbox_command(self, item):
        """A toolbox command runs as ko.run.command does it (interpolated,
        in the Command Output pane)."""
        self._runner.command(item.value, cwd=item.cwd, name=item.name)

    def add_command_to_toolbox(self, command, options):
        """Run Command's Add to Toolbox (ko.toolboxes.addCommand): the
        command string is its name, unless the options give one (the
        PerlApp dialog's)."""
        name = options.get("name") or command.replace(os.sep, "_").strip() or "command"
        toolbox_model.create_item(self._toolbox_root, name, toolbox_model.COMMAND, command,
                                  options.get("cwd", ""))
        self._refresh_toolbox()

    def find_selected(self, backward):
        """editor.js do_cmd_findNextSelected / findPreviousSelected: find
        the selection (or the word at the caret) in the current document,
        with the find options of the moment, the text taken literally."""
        editor = self._editor()
        if editor is None:
            return False
        pattern = editor_commands.selected_or_word(editor)
        if not pattern:
            return False
        self._find_bar.set_pattern(pattern)
        return self._find_bar.find_literal(pattern, backward)

    def jump_to_find_result(self, step):
        """findResultsTab.js jumpToNextResult / jumpToPrevResult, when the
        find results are shown: the next row (wrapping), opened."""
        pane = self.pane_with("findresults_tabpanel")
        if pane is None or not pane.isVisible() or pane.current_widget_id() != "findresults_tabpanel":
            return False
        view = self._results_view
        count = view.topLevelItemCount()
        if count < 1:
            alert(get_global_prefs(), "Could not find next result because the find results list is empty.",
                  parent=self)
            return False
        current = view.indexOfTopLevelItem(view.currentItem()) if view.currentItem() is not None else -1
        if step > 0:
            index = 0 if current == -1 or current >= count - 1 else current + 1
        else:
            index = count - 1 if current <= 0 else current - 1
        item = view.topLevelItem(index)
        view.setCurrentItem(item)
        view.scrollToItem(item)
        self._on_find_result_double_clicked(item, 0)
        return True

    def toggle_tab(self, widget_id, collapse_if_focused=True):
        """ko.uilayout.toggleTab: a shown widget's pane collapses (the
        focus going back to the editor); otherwise, or always without
        `collapse_if_focused`, it is shown, focused."""
        pane = self.pane_with(widget_id)
        if pane is None:
            return
        if collapse_if_focused and pane.isVisible() and pane.current_widget_id() == widget_id:
            focus = QApplication.focusWidget()
            if focus is not None and pane.isAncestorOf(focus):
                self._return_focus_to_editor()
            pane.setVisible(False)
            return
        pane.show_widget(widget_id)
        pane.setFocus()

    def open_tab_in_new_window(self, move=False):
        """views.p.js do_cmd_openTabInNewWindow / do_cmd_moveTabToNewWindow
        (ko.launch.newWindow(uri)): the file in a new window; moving closes
        the tab here first, so unsaved changes can be saved."""
        editor = self._editor()
        if not isinstance(editor, CodeEditor) or not editor.filepath:
            return None
        path = editor.filepath
        if move and not self._close_tab(self.tabs.indexOf(editor)):
            return None
        window = open_window(restore=False)
        window.open_file(path)
        for i in reversed(range(window.tabs.count())):
            if isinstance(window.tabs.widget(i), QuickStartView):
                window._close_tab(i, offer_to_save=False)
        return window

    def create_mapped_uri(self, ask=None):
        """views.p.js do_cmd_createMappedURI: map a URI to the local file
        (or a path to the remote one), saved globally or in the project."""
        editor = self._editor()
        if editor is None or not editor.filepath:
            return False
        if remotefiles.is_remote(editor.filepath):
            uri, path = editor.filepath, None
        else:
            uri, path = None, mapped_uris.path_to_uri(os.path.abspath(editor.filepath))
        return self.add_mapped_uri(uri, path, ask)

    def add_mapped_uri(self, uri=None, path=None, ask=None):
        """uriparse.js addMappedURI: the URI mapping dialog for `uri` and
        `path` (a path or file URI), saved globally or in the project;
        True when a mapping was made."""
        if path and "://" not in path:
            path = mapped_uris.path_to_uri(path)
        answer = (ask or mapped_uris.add_mapped_uri)(
            uri, path, self._project.name if self._project is not None else None, self)
        if not answer:
            return False
        uri, path, to_project = answer
        prefs = self._project_prefs if to_project and self._project_prefs is not None else get_global_prefs()
        mapped_uris.add_mapping(prefs, uri, path)
        return True

    def make_snippet_from_selection(self):
        """peSnippet.js cmd_makeSnippetFromSelection: the selection as a
        snippet in the toolbox folder selected (getSelectedContainer)."""
        editor = self._editor()
        if editor is None or editor.selectionEmpty():
            return None
        index = self._toolbox_view.currentIndex()
        folder = (index.data(FOLDER_PATH_ROLE) if index.isValid() else None) or self._toolbox_root
        text = editor.getSelText().rstrip("\0")
        path = toolbox_model.create_snippet_from_text(folder, text)
        self._refresh_toolbox()
        return path

    # The Toolbox (toolbox2Context, toolbox2-cog-popup, toolbox2_command.p.js)

    def _toolbox_selection(self):
        """The selected rows' indexes, outermost only (rootsOnly)."""
        view = self._toolbox_view
        rows = [i for i in view.selectionModel().selectedRows(0)] if view.selectionModel() else []
        paths = {i.data(TOOLBOX_PATH_ROLE) for i in rows}

        def has_selected_parent(index):
            parent = index.parent()
            while parent.isValid():
                if parent.data(TOOLBOX_PATH_ROLE) in paths:
                    return True
                parent = parent.parent()
            return False
        return [i for i in rows if not has_selected_parent(i)]

    def _toolbox_type(self, index):
        """get_toolType: "standardToolbox" below the rows."""
        if index is None or not index.isValid():
            return "standardToolbox"
        return index.data(TOOLBOX_KIND_ROLE) or "folder"

    def _toolbox_target(self, index):
        """The folder new and pasted tools go to: the clicked container,
        a clicked tool's folder, the standard toolbox below the rows."""
        if index is None or not index.isValid():
            return self._toolbox_root
        return index.data(FOLDER_PATH_ROLE) or self._toolbox_root

    def _show_toolbox_context_menu(self, pos):
        index = self._toolbox_view.indexAt(pos)
        if not index.isValid():
            self._toolbox_view.clearSelection()
        menu = QMenu(self)
        self._fill_toolbox_context_menu(menu, index if index.isValid() else None)
        menu.exec(self._toolbox_view.viewport().mapToGlobal(pos))

    def _fill_toolbox_context_menu(self, menu, index):
        """toolbox2Context, through processMenu: hideUnless / hideIf the
        clicked row's tool type, disabled for several selected rows (or
        ones from different folders) where Komodo does."""
        kind = self._toolbox_type(index)
        selection = self._toolbox_selection() if index is not None else []
        if index is not None and index not in selection:
            selection = [index]
        multiple = len(selection) > 1
        ragged = multiple and len({i.parent() for i in selection}) > 1
        item = index.data(TOOLBOX_ITEM_ROLE) if index is not None else None
        target = self._toolbox_target(index)
        toolbox_row = index is not None and bool(index.data(TOOLBOX_ROW_ROLE))
        containers = ("folder", "menu", "toolbar")
        paths = [i.data(TOOLBOX_PATH_ROLE) for i in selection]

        def add(label, slot, enabled=True, parent=menu):
            action = parent.addAction(label)
            action.setEnabled(bool(enabled))
            action.triggered.connect(slot)
            return action
        if kind in containers + ("standardToolbox",):
            add_menu = menu.addMenu("Add")
            add_menu.setEnabled(not multiple)
            self._fill_toolbox_add_menu(add_menu, target, in_menu=kind in ("menu", "toolbar"))
        if kind in containers:
            add("Export as Zip File...", lambda: self.toolbox_export_zip(paths))
        if kind in containers + ("standardToolbox",):
            import_menu = menu.addMenu("Import")
            import_menu.setEnabled(not multiple)
            self._fill_toolbox_import_menu(import_menu, target)
        single = not multiple
        if kind == toolbox_model.MACRO:
            add("Execute Userscript", lambda: self.invoke_tool(item), single)
            add("Edit Userscript", lambda: self._edit_toolbox_item(item), single)
        if kind == toolbox_model.TEMPLATE:
            add("Use Template", lambda: self.invoke_tool(item), single)
        if kind == toolbox_model.FOLDER_TEMPLATE:
            add("Use Folder Template", lambda: self.invoke_tool(item), single)
        if kind == toolbox_model.TEMPLATE:
            add("Edit Template", lambda: self._edit_toolbox_item(item), single)
        if kind == toolbox_model.SNIPPET:
            add("Insert Snippet", lambda: self.invoke_tool(item), single)
            add("Edit Snippet", lambda: self._edit_toolbox_item(item), single)
        if kind == toolbox_model.TUTORIAL:
            add("Start Tutorial", lambda: self.invoke_tool(item), single)
            add("Edit Tutorial", lambda: self._open_snippet_editor(item), single)
            add("Edit Tutorial Logic", lambda: self._open_snippet_editor(tutorials.logic_item(item)), single)
        if kind not in ("standardToolbox", "folder"):
            raw = paths[0] if paths else None
            if raw and os.path.isdir(raw):
                raw = os.path.join(raw, toolbox_ops.FOLDER_DATA)
            add("Edit Tool (advanced)", lambda: self.open_file(raw), single and raw)
        if kind == toolbox_model.COMMAND:
            add("Run", lambda: self.invoke_tool(item), single)
        if kind == toolbox_model.URL:
            add("Open URL In Browser", lambda: hyperlinks.open_url(item.value.strip()), single)
            add("Open URL In Tab", lambda: self._open_url_in_tab(item.value.strip()), single)
        menu.addSeparator()
        add("Cut", lambda: self.toolbox_copy(paths, copying=False),
            kind != "standardToolbox" and not ragged and not toolbox_row)
        add("Copy", lambda: self.toolbox_copy(paths or [self._toolbox_root], copying=True), not ragged)
        add("Paste", lambda: self.toolbox_paste(target),
            kind in containers + ("standardToolbox",) and single and bool(self._toolbox_clipboard()[0]))
        menu.addSeparator()
        show_path = paths[0] if paths else self._toolbox_root
        add("Show in File Manager", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(
            show_path if os.path.isdir(show_path) else os.path.dirname(show_path))), single)
        add("Save As...", lambda: self.toolbox_save_as(paths), kind != "standardToolbox")
        add("Rename...", lambda: self.toolbox_rename(paths[0]),
            kind != "standardToolbox" and single and not toolbox_row)
        add("Reload", self._refresh_toolbox, kind in containers + ("standardToolbox",) and single)
        menu.addSeparator()
        add("Delete", lambda: self.toolbox_delete(paths), kind != "standardToolbox" and not toolbox_row)
        if kind not in ("folder", "standardToolbox"):
            menu.addSeparator()
            add("Properties", lambda: self.toolbox_properties(index), single)

    def _fill_toolbox_add_menu(self, menu, target, in_menu=False):
        """tb2ContextMenu_addPopupMenu: no folders, menus or toolbars in
        a custom menu or toolbar (disableIfInMenu)."""
        for label, kind in (("New Userscript...", toolbox_model.MACRO), ("New Snippet...", toolbox_model.SNIPPET),
                            ("New Command...", toolbox_model.COMMAND), ("New URL...", toolbox_model.URL),
                            ("New Template...", toolbox_model.TEMPLATE),
                            ("New Folder Template...", toolbox_model.FOLDER_TEMPLATE),
                            ("New Tutorial...", toolbox_model.TUTORIAL)):
            icon = (tutorial_files.tutorial_icon() if kind == toolbox_model.TUTORIAL
                    else icons.svg_icon(f"{kind.lower()}.svg"))
            menu.addAction(icon, label).triggered.connect(
                lambda _c=False, k=kind: self.toolbox_new(target, k))
        menu.addSeparator()
        for label, kind in (("New Folder...", toolbox_ops.FOLDER), ("New Custom Menu", toolbox_ops.MENU),
                            ("New Custom Toolbar", toolbox_ops.TOOLBAR)):
            action = menu.addAction(label)
            action.setEnabled(not in_menu)
            action.triggered.connect(lambda _c=False, k=kind: self.toolbox_new(target, k))

    def _fill_toolbox_import_menu(self, menu, target, cog=False):
        menu.addAction("Import Files from File System").triggered.connect(
            lambda: self.toolbox_import(target, "files"))
        menu.addAction("Import Folder from File System").triggered.connect(
            lambda: self.toolbox_import(target, "folder"))
        menu.addAction("Import Package...").triggered.connect(lambda: self.toolbox_import(target, "package"))
        menu.addAction("Import kpz Package From Web").triggered.connect(
            lambda: self.toolbox_import(target, "web"))
        # toolbox2ContextMenu_import<Framework>Tools; the cog menu's
        # offer the current project's toolbox (importFramework_common).
        frameworks = toolbox_ops.framework_tools()
        if frameworks:
            menu.addSeparator()
            for name, label, _folder in frameworks:
                action = menu.addAction(label)
                action.setObjectName(f"toolbox2ContextMenu_import{name}Tools")
                action.triggered.connect(
                    lambda _c=False, n=name: self.toolbox_import_framework(n, None if cog else target))
            menu.addSeparator()

    def _fill_toolbox_cog_menu(self, menu):
        """_fixCogPopupmenu: the Add items, then Import, for the
        standard toolbox."""
        self._fill_toolbox_add_menu(menu, self._toolbox_root)
        menu.addSeparator()
        self._fill_toolbox_import_menu(menu.addMenu("Import"), self._toolbox_root, cog=True)

    def toolbox_import_framework(self, name, destination=None, ask=None):
        """importFramework_common: a framework's tools (Komodo IDE's
        src/tools/<name>) into `destination`; without one, into the
        current project's toolbox if the user wants, else the standard
        toolbox. The destination, or None when it failed."""
        if destination is None and self._project is not None:
            ask = ask or (lambda: custom_buttons(
                get_global_prefs(), "Install in currently open projects toolbox?  If you click \"No\" they will "
                "be installed in your main toolbox.", ["OK", "No"], "OK",
                title="Install framework tools in Toolbox", parent=self))
            if ask() == "OK":
                destination = os.path.join(self._project.base_dir, ".komodotools")
        destination = destination or self._toolbox_root
        self.status_bar.showMessage(f"Importing {name} tools ...", 5000)
        try:
            os.makedirs(destination, exist_ok=True)
            result = toolbox_ops.import_framework(name, destination)
        except (OSError, toolbox_ops.ToolboxError) as exc:
            alert(get_global_prefs(), f"Could not copy tools.  {exc}", parent=self)
            return None
        self._refresh_toolbox()
        return result

    def _open_url_in_tab(self, url):
        """invoke_openURLInTab: a browser view."""
        view = preview.BrowserView(QUrl(url))
        index = self.tabs.addTab(view, view.tab_title)
        self._add_tab_close_button(view, index)
        self.tabs.setCurrentIndex(index)

    def toolbox_new(self, folder, kind, ask_name=None):
        """addToolboxItem: a new tool or container in `folder`."""
        ask_name = ask_name or (lambda title: QInputDialog.getText(self, title, "Name:")[0])
        if kind == toolbox_model.FOLDER_TEMPLATE:
            return self.add_folder_template(folder)
        if kind == toolbox_model.TUTORIAL:
            path = tutorials.add_tutorial(self, folder)
            if path:
                self._refresh_toolbox()
            return path
        if kind in (toolbox_model.SNIPPET, toolbox_model.COMMAND):
            return self._create_toolbox_item(folder, kind)
        if kind in (toolbox_ops.MENU, toolbox_ops.TOOLBAR) and toolbox_ops.in_menu_or_toolbar(
                folder, self._toolbox_root):
            alert(get_global_prefs(), "Menus and toolbars can't be added to menus or toolbars.", parent=self)
            return None
        if kind == toolbox_model.URL:
            dialog = ToolPropertiesDialog(toolbox_model.URL, parent=self)
            try:
                if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.name():
                    return None
                path = toolbox_model.create_item(folder, dialog.name(), kind,
                                                 dialog.fields()["value"][0].strip())
            finally:
                dialog.deleteLater()
            self._refresh_toolbox()
            return path
        title = {toolbox_ops.FOLDER: "New Folder", toolbox_ops.MENU: "Enter menu name",
                 toolbox_ops.TOOLBAR: "Enter toolbar name", toolbox_model.MACRO: "New Userscript",
                 toolbox_model.TEMPLATE: "New Template"}[kind]
        name = ask_name(title)
        if not name:
            return None
        if kind in toolbox_ops.CONTAINER_TYPES:
            path = toolbox_ops.create_container(folder, name, kind)
            self._refresh_toolbox()
            return path
        path = toolbox_model.write_data(folder, toolbox_model._item_data(name, kind, "", ""))
        self._refresh_toolbox()
        item = toolbox_model._parse_item(path)
        if item is not None:
            self._open_snippet_editor(item)
        return path

    TOOLBOX_MIME = "x-application/komodo-toolbox"

    def toolbox_copy(self, paths, copying=True):
        """_selectCurrentItems: the paths on the clipboard as a URI list,
        marked as copied or cut."""
        if not paths:
            return
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(p) for p in paths])
        data.setText("\n".join(paths))
        data.setData(self.TOOLBOX_MIME, b"1" if copying else b"0")
        QApplication.clipboard().setMimeData(data)

    def _toolbox_clipboard(self):
        data = QApplication.clipboard().mimeData()
        if data is None or not data.hasUrls():
            return [], True
        paths = [u.toLocalFile() for u in data.urls() if u.isLocalFile() and os.path.exists(u.toLocalFile())]
        copying = bytes(data.data(self.TOOLBOX_MIME)) != b"0" if data.hasFormat(self.TOOLBOX_MIME) else True
        return paths, copying

    def toolbox_paste(self, target, ask=None):
        """pasteIntoItem: a single copied tool that is there already is
        pasted under a new name, asked for."""
        paths, copying = self._toolbox_clipboard()
        if not paths:
            return []
        new_name = None
        if copying and len(paths) == 1 and os.path.isfile(paths[0]) and os.path.exists(
                os.path.join(target, os.path.basename(paths[0]))):
            suggestion, start, end = toolbox_ops.suggested_copy_name(os.path.basename(paths[0]), target)
            stem = suggestion[:-len(toolbox_ops.CLEAN_EXTENSION)] if suggestion.endswith(
                toolbox_ops.CLEAN_EXTENSION) else suggestion
            new_name = (ask or (lambda value, sel: prompt(
                "Enter the basename for the new tool", value, "A tool exists with this name", sel,
                parent=self)))(stem, (start, min(end, len(stem))))
            if not new_name:
                return []
            ext = os.path.splitext(paths[0])[1]
            if not new_name.endswith(ext):
                new_name += ext
        if not copying:
            self._close_moved_macros(paths)
        done = toolbox_ops.paste(paths, target, copying, new_name)
        if not copying:
            QApplication.clipboard().clear()
        self._refresh_toolbox()
        return done

    def _close_moved_macros(self, paths):
        """_getLoadedMacros / _removeLoadedMacros: tools open in the
        editor that are moved are closed (saved first when asked)."""
        for i in reversed(range(self.tabs.count())):
            editor = self.tabs.widget(i)
            item = getattr(editor, "toolbox_item", None)
            if item is not None and any(item.path == p or item.path.startswith(p.rstrip(os.sep) + os.sep)
                                        for p in paths):
                self._close_tab(i)

    def toolbox_rename(self, path, ask=None):
        """renameItem."""
        if os.path.isdir(path):
            old = toolbox_ops.folder_data(path).get("name") or os.path.basename(path)
        else:
            parsed = toolbox_model._parse_item(path)
            old = parsed.name if parsed is not None else os.path.splitext(os.path.basename(path))[0]
        new = (ask or (lambda value: prompt("Enter a new filename:", value, "Rename file or folder",
                                            (0, len(value)), parent=self)))(old)
        if not new or new == old:
            return None
        try:
            new_path = toolbox_ops.rename(path, new)
        except (OSError, toolbox_ops.ToolboxError) as exc:
            alert(get_global_prefs(), str(exc), title="Error trying to rename tool", parent=self)
            return None
        self._refresh_toolbox()
        return new_path

    def toolbox_delete(self, paths, ask=None):
        """deleteItem: the selected tools and folders (with what is in
        them), after asking."""
        if not paths:
            return False
        question = ("Do you want to remove the item you have selected?" if len(paths) == 1
                    else f"Do you want to remove the {len(paths)} items you have selected?")
        answer = (ask or (lambda q: yes_no(get_global_prefs(), q, "No", title="Delete Selected Items",
                                           parent=self)))(question)
        if answer != "Yes":
            return False
        self._close_moved_macros(paths)
        for path in paths:
            try:
                if os.path.isdir(path):
                    shutil.rmtree(path)
                else:
                    os.remove(path)
            except OSError as exc:
                QMessageBox.warning(self, "Delete", f"Could not delete {path}:\n{exc}")
        self._refresh_toolbox()
        return True

    def toolbox_save_as(self, paths, ask_file=None, ask_folder=None, choose=None):
        """saveToolsAs: one tool to a file, else into a folder (asking
        which clashing ones to overwrite)."""
        if not paths:
            return 0, 0
        if len(paths) == 1 and os.path.isfile(paths[0]):
            target = (ask_file or (lambda p: QFileDialog.getSaveFileName(
                self, "Location to save this item", p)[0]))(paths[0])
            if not target:
                return 0, 0
            files, folders, clashes = toolbox_ops.save_as(paths, target)
        else:
            target = (ask_folder or (lambda: QFileDialog.getExistingDirectory(
                self, "Location to save these items")))()
            if not target:
                return 0, 0
            files, folders, clashes = toolbox_ops.save_as(paths, target)
            if clashes:
                chosen = (choose or (lambda items: [items[i] for i in (select_from_list(
                    get_global_prefs(), "Overwrite files?", "Select which files and directories to overwrite",
                    items, parent=self) or [])]))(clashes)
                more_files, more_folders = toolbox_ops.overwrite(chosen or [], target)
                files, folders = files + more_files, folders + more_folders
        self.notifier.send(f"Copied {files} file(s), {folders} folder(s)", "toolbox")
        return files, folders

    def toolbox_export_zip(self, paths=None, ask=None):
        """exportAsZipFile (cmd_toolboxExportPackage): the selected
        tools and folders, or the standard toolbox, into a zip file."""
        paths = paths or [i.data(TOOLBOX_PATH_ROLE) for i in self._toolbox_selection()] or [self._toolbox_root]
        target = (ask or (lambda: QFileDialog.getSaveFileName(
            self, "Save items to zip file as", "", "Zip files (*.zip);;All files (*)")[0]))()
        if not target:
            return 0
        if not os.path.splitext(target)[1]:
            target += ".zip"
        try:
            count = toolbox_ops.export_zip(paths, target)
        except OSError as exc:
            alert(get_global_prefs(), str(exc), parent=self)
            return 0
        self.notifier.send(f"Zipped {count} tool(s)", "toolbox")
        return count

    def toolbox_import(self, target, how, ask=None):
        """importFilesFromFileSystem / importFolderFromFileSystem /
        importPackage / importPackageFromWeb into `target`."""
        try:
            if how == "files":
                paths = (ask or (lambda: QFileDialog.getOpenFileNames(
                    self, "Select files to import into the toolbox", target,
                    "Komodo Tool (*.komodotool *.ktf);;Zip (*.zip);;All files (*)")[0]))()
                if not paths:
                    return False
                toolbox_ops.import_files(target, paths)
            elif how == "folder":
                folder = (ask or (lambda: QFileDialog.getExistingDirectory(
                    self, "Select a folder of tools to import", target)))()
                if not folder:
                    return False
                toolbox_ops.import_directory(target, folder)
            elif how == "package":
                path = (ask or (lambda: QFileDialog.getOpenFileName(
                    self, "Import Komodo Version 5 Package", "",
                    "Komodo Package (*.kpz);;All files (*)")[0]))()
                if not path:
                    return False
                toolbox_ops.import_v5_package(target, path)
            else:
                url = (ask or (lambda: prompt("Specify the URL that contains a package file", self._web_package_url,
                                              "Extract a Package from the Web", parent=self)))()
                if not url:
                    return False
                self._web_package_url = url
                with tempfile.TemporaryDirectory() as tmp:
                    kpz = os.path.join(tmp, os.path.basename(QUrl(url).path()) or "package.kpz")
                    with open(kpz, "wb") as f:
                        f.write(_fetch_url(url, 60))
                    toolbox_ops.import_v5_package(target, kpz)
        except (OSError, ValueError, zipfile.BadZipFile, toolbox_ops.ToolboxError, ET.ParseError) as exc:
            alert(get_global_prefs(), f"Import failed: {exc}", parent=self)
            return False
        self._refresh_toolbox()
        return True

    _web_package_url = ""

    def toolbox_properties(self, index):
        """editPropertiesItem: the tool's properties dialog; a
        userscript's is its Triggers tab."""
        item = index.data(TOOLBOX_ITEM_ROLE)
        kind = index.data(TOOLBOX_KIND_ROLE)
        path = index.data(TOOLBOX_PATH_ROLE)
        if item is not None and item.type == toolbox_model.TUTORIAL:
            if tutorials.edit_properties(self, item):
                self._refresh_toolbox()
            return True
        if item is not None and item.type == toolbox_model.MACRO:
            return self._edit_macro_properties(item)
        if item is not None and item.type == toolbox_model.FOLDER_TEMPLATE:
            return self.edit_folder_template(item)
        if item is not None:
            data = dict(item.data)
            data["value"], data["cwd"] = item.value, item.cwd
            name = item.name
        else:
            data = toolbox_ops.folder_data(path)
            name = data.get("name") or os.path.basename(path)
        dialog = ToolPropertiesDialog(kind, name, data, parent=self)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return False
            fields = dialog.fields()
            new_name = dialog.name()
        finally:
            dialog.deleteLater()
        if item is not None:
            if item.path.endswith(toolbox_model.CLEAN_EXTENSION):
                if "value" in fields:
                    toolbox_model.update_item(item.path, item.name, item.type, fields.pop("value")[0])
            else:
                toolbox_model.rewrite_data(item.path, fields)
        else:
            toolbox_ops.set_folder_data(path, fields)
        if new_name and new_name != name:
            toolbox_ops.rename(path, new_name)
        self._refresh_toolbox()
        return True

    def _create_toolbox_item(self, folder_path, item_type):
        dialog = ToolboxItemDialog(item_type, editing_name=True, parent=self)
        if dialog.exec() != ToolboxItemDialog.DialogCode.Accepted:
            return
        name = dialog.name()
        if not name:
            return
        toolbox_model.create_item(folder_path, name, item_type, dialog.value(), dialog.cwd())
        self._refresh_toolbox()

    def _edit_toolbox_item(self, item):
        # Matches legacy Komodo: snippets, macros and templates open in
        # the main editor via a virtual URL scheme so the full editor is
        # available; commands stay on a small properties-style
        # dialog (legacy has no in-editor command-edit path at all, only
        # "Edit Properties").
        if item.type in (toolbox_model.SNIPPET, toolbox_model.MACRO, toolbox_model.TEMPLATE):
            self._open_snippet_editor(item)
            return
        if item.type == toolbox_model.FOLDER_TEMPLATE:
            self.edit_folder_template(item)
            return
        dialog = ToolboxItemDialog(
            item.type,
            name=item.name,
            value=item.value,
            cwd=item.cwd,
            editing_name=False,
            parent=self,
        )
        if dialog.exec() != ToolboxItemDialog.DialogCode.Accepted:
            return
        toolbox_model.update_item(item.path, item.name, item.type, dialog.value(), dialog.cwd())
        self._refresh_toolbox()

    def _open_snippet_editor(self, item):
        for i in range(self.tabs.count()):
            editor = self.tabs.widget(i)
            existing = editor.toolbox_item
            if existing is not None and existing.path == item.path and existing.type == item.type:
                self.tabs.setCurrentIndex(i)
                return

        editor = CodeEditor(self)
        editor.setText(item.value)
        editor.emptyUndoBuffer()
        editor.setSavePoint()
        editor.toolbox_item = item
        if item.type == toolbox_model.MACRO:
            editor.set_lexer_by_name(item.data.get("language") or "JavaScript")
        elif item.type == toolbox_model.TEMPLATE and item.language:
            editor.set_lexer_by_name(item.language)
        elif item.type == toolbox_model.TUTORIAL:
            editor.set_lexer_by_name("YAML")
        elif item.type == toolbox_model.TUTORIAL_LOGIC:
            editor.set_lexer_by_name("JavaScript")
        kind = {toolbox_model.MACRO: "Macro", toolbox_model.TEMPLATE: "Template", toolbox_model.TUTORIAL: "Tutorial",
                toolbox_model.TUTORIAL_LOGIC: "Tutorial Logic"}.get(item.type, "Snippet")
        index = self._add_editor_tab(editor, f"{kind}: {item.name}")
        self.tabs.setTabToolTip(index, item.path)
        self.tabs.setCurrentIndex(index)

    def _create_toolbox_folder(self, parent_path):
        name, ok = QInputDialog.getText(self, "New Folder", "Name:")
        if ok and name:
            toolbox_model.create_folder(parent_path, name)
            self._refresh_toolbox()

    def _delete_toolbox_entry(self, path):
        reply = QMessageBox.question(
            self, "Delete", f"Delete {os.path.basename(path)}?"
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            toolbox_model.delete_path(path)
        except OSError as exc:
            QMessageBox.warning(self, "Delete", f"Could not delete {path}:\n{exc}")
            return
        self._refresh_toolbox()

    def _build_codeintel(self):
        # Drives the codeintel3 OOP engine (Python 3 port of codeintel2,
        # runs in-process-family via a plain subprocess of this same
        # interpreter) via the OOP protocol -- see codeintel_client.py.
        # Scoped to saved Python files only for this MVP.
        self.codeintel = CodeIntelClient(parent=self)
        # koCodeIntelEnvironment: the current project's directory (which
        # JavaScript scans for code, codeintel_scan_files_in_project).
        self.codeintel.project_dir = self.current_project_dir
        self.codeintel.errorOccurred.connect(
            lambda msg: self.status_bar.showMessage(msg, 5000)
        )
        # The API catalogs (pref-codeintel.xul): where they are, which
        # ones are selected.
        self.codeintel.request("add-dirs", **{"catalog-dirs": catalogs.catalog_dirs()})
        self._send_catalog_selections()
        rescan = self._rescan_catalogs
        catalogs.listeners.append(rescan)
        self.destroyed.connect(lambda *_: rescan in catalogs.listeners and catalogs.listeners.remove(rescan))
        self.completion_popup = CompletionPopup(self)
        self.completion_popup.accepted.connect(self._insert_completion)
        self._pending_editor = None
        self._pending_pos = None

    def _send_catalog_selections(self):
        """The prefs codeintel3 reads: the selected API catalogs, and
        for Python the interpreter and import directories of both
        Python pages (one analyzer serves Python and Python 3)."""
        prefs = get_global_prefs()
        self.codeintel.prefs[catalogs.PREF] = catalogs.selections(prefs)
        self.codeintel.prefs["python"] = (prefs.get("python3DefaultInterpreter")
                                          or prefs.get("pythonDefaultInterpreter") or "")
        for kind in ("Extra", "Exclude"):
            paths = []
            for pref in (f"python3{kind}Paths", f"python{kind}Paths"):
                for path in (prefs.get(pref) or "").split(os.pathsep):
                    if path.strip() and path not in paths:
                        paths.append(path)
            self.codeintel.prefs[f"python{kind}Paths"] = os.pathsep.join(paths)
        for name in CODEINTEL_JS_PREFS:
            value = prefs.get(name)
            if name == "codeintel_max_recursive_dir_depth":
                try:
                    value = int(value)
                except (TypeError, ValueError):
                    value = 10
            self.codeintel.prefs[name] = value
        for lang in ("php", "perl", "ruby"):
            self.codeintel.prefs[lang] = prefs.get(f"{lang}DefaultInterpreter") or ""
        for name in CODEINTEL_PHP_PREFS + CODEINTEL_PERL_RUBY_PREFS + CODEINTEL_GO_PREFS \
                + CODEINTEL_MARKUP_PREFS:
            value = prefs.get(name)
            if value is not None:
                self.codeintel.prefs[name] = value
        self.codeintel.set_xml_catalogs(catalogs.xml_catalogs(prefs))

    def _rescan_catalogs(self):
        """koCatalogsTree's adder and remover: no new dirs, a rescan."""
        self.codeintel.request("add-dirs", **{"catalog-dirs": []})

    def trigger_autocomplete(self):
        editor = self._editor()
        if editor is None:
            return
        path = editor.filepath
        if not self.codeintel_view_enabled(editor) or editor.language_name() not in self.CODEINTEL_LANGUAGES:
            return
        if not path:
            self.status_bar.showMessage(
                "Autocomplete nur für gespeicherte Dateien (Datei erst speichern)",
                4000,
            )
            return
        pos = editor.currentPos()
        text = editor.current_text()
        # The OOP round-trip is async and, on a cold codeintel3 cache (first
        # import-resolving request in a session -- has to scan site-packages
        # and parse the ~9MB stdlib catalog), can take several real seconds
        # with otherwise zero visual feedback. Show something immediately so
        # it doesn't look stuck, and snapshot the edit generation so a
        # response that arrives after further edits gets dropped instead of
        # being applied at a now-wrong position (see _on_eval).
        self.status_bar.showMessage("Suche Vervollständigungen…")
        generation = editor.edit_generation
        self.codeintel.scan_document(
            path, text, self.codeintel_language(editor),
            callback=lambda resp: self._on_scanned(editor, path, pos, generation),
        )

    # The editor's language -> the codeintel3 language serving it (one
    # analyzer serves Python and Python 3; the markup, stylesheet and
    # template languages are their own, multi-language UDL ones included).
    CODEINTEL_LANGUAGES = {"Python": "Python", "Python3": "Python",
                           "JavaScript": "JavaScript", "Node.js": "Node.js",
                           **{lang: lang for lang in (
                               "HTML", "HTML5", "XML", "XSLT", "XUL", "XBL", "CSS", "Less",
                               "SCSS", "Sass", "PHP", "Perl", "Ruby", "RHTML", "Go", "AngularJS",
                               "Django", "Handlebars", "JSX", "Jinja2", "Mason", "Mustache",
                               "Smarty", "TemplateToolkit", "Twig")}}

    @classmethod
    def codeintel_language(cls, editor):
        return cls.CODEINTEL_LANGUAGES.get(editor.language_name(), "Python")

    @staticmethod
    def codeintel_view_enabled(editor):
        """views-editor's _isCICplnEnabledViewPref: File Properties >
        Advanced can turn code intelligence off for one file."""
        return editor.prefs.get("codeintel_enabled") is not False

    def codeintel_enabled(self, editor):
        """isCICitadelStuffEnabled: a saved file in a language codeintel3
        serves, with code intelligence on for it."""
        return (bool(editor.filepath) and editor.language_name() in self.CODEINTEL_LANGUAGES
                and self.codeintel_view_enabled(editor))

    def codeintel_char_added(self, editor, char):
        """views-buffer onModified's ko.codeintel.trigger(view, true): a
        typed character may start completions or a calltip."""
        prefs = editor.prefs
        if not (prefs.get("codeintel_completion_triggering_enabled")
                or prefs.get("codeintel_calltip_triggering_enabled")):
            return
        if (not self.codeintel_enabled(editor)
                or self.completion_popup.isVisible() or editor.autoCActive()):
            return
        self._codeintel_trigger(editor)

    @staticmethod
    def _char_pos(editor, pos):
        return len(editor.textRange(0, pos)) if pos else 0

    @staticmethod
    def _byte_pos(editor, char_pos):
        return len(editor.current_text()[:char_pos].encode("utf-8"))

    def _codeintel_trigger(self, editor):
        """ko.codeintel.trigger: an implicit trigger at the caret,
        evaluated if its kind (completions, calltip) is enabled."""
        prefs = editor.prefs
        path = editor.filepath
        pos = editor.currentPos()

        def on_trg(resp):
            # No edit-generation check: the soft ")" after a "(" is an
            # edit too. The caret position decides (see below).
            trg = resp.get("trg")
            if not trg:
                return
            form = trg.get("form")
            if form == 0 and not (prefs.get("codeintel_completions_enabled", True)
                                  and prefs.get("codeintel_completion_triggering_enabled")):
                return
            if form == 1 and not (prefs.get("codeintel_calltips_enabled", True)
                                  and prefs.get("codeintel_calltip_triggering_enabled")):
                return
            if form not in (0, 1):
                return
            self.codeintel.eval_trigger(trg, lambda r: self._on_trigger_eval(editor, pos, trg, r))
        self.codeintel.trg_from_pos(path, self._char_pos(editor, pos), on_trg, implicit=True,
                                    text=editor.current_text(), language=self.codeintel_language(editor))

    def _on_trigger_eval(self, editor, pos, trg, resp):
        try:
            if resp.get("calltip"):
                if editor.calltips is None:
                    editor.calltips = calltips.CallTips(editor, lambda *a: self._calltip_arg_range(editor, *a))
                editor.calltips.set_info(resp["calltip"], self._byte_pos(editor, trg.get("pos", 0)), editor.prefs)
            elif resp.get("cplns"):
                self._show_auto_completions(editor, self._trigger_start(editor, pos, trg), resp["cplns"])
        except RuntimeError:
            pass  # the editor is gone

    def _trigger_start(self, editor, pos, trg):
        """Where the completed word starts: the trigger's position, which
        lies before the caret when it fires inside a word (PHP functions
        after three characters, CSS property names after one), so the
        list replaces what was typed (Komodo's _lastTriggerPos)."""
        if trg.get("pos") is None:
            return pos
        return min(pos, self._byte_pos(editor, trg["pos"]))

    # Characters that end an identifier being completed (Scintilla's own
    # list closes on them, so they still reach the buffer).
    AUTOC_STOPS = " \t\n()[]{}.,;:+-*/%=<>!&|^~'\"@#\\"
    # codeintel2 PythonBuffer.cpln_fillup_chars: with
    # codeintel_completion_auto_fillups_enabled, typing one of them takes
    # the selected completion first (CompletionUIHandler's applyCompletion).
    AUTOC_FILLUPS = "~`!@#$%^&()-=+{}[]|\\;:'\",.<>?/ "

    def _show_auto_completions(self, editor, pos, cplns):
        """CompletionUIHandler._setAutoCompleteInfo for an implicit
        trigger: the list follows typing in the editor, which keeps the
        focus (codeintel_autocomplete_max_rows rows)."""
        caret = editor.currentPos()
        typed = editor.textRange(pos, caret) if caret > pos else ""
        if caret < pos or not re.fullmatch(r"\w*", typed) or editor.autoCActive():
            return
        names = sorted({name for _kind, name in cplns}, key=str.lower)
        editor.autoCSetIgnoreCase(True)
        editor.autoCSetOrder(int(Scintilla.Ordering.PerformSort))
        editor.autoCSetMaxHeight(int(editor.prefs.get("codeintel_autocomplete_max_rows") or 8))
        editor.autoCStops(self.AUTOC_STOPS)
        editor.autoCSetFillUps(self.AUTOC_FILLUPS if editor.prefs.get("codeintel_completion_auto_fillups_enabled")
                               else "")
        editor.autoCSetSeparator(ord("\n"))
        editor.autoCShow(caret - pos, "\n".join(names))

    def _calltip_arg_range(self, editor, trigger_pos, calltip, pos, callback):
        """koCodeIntelBuffer.get_calltip_arg_range (byte positions)."""
        def answer(resp):
            try:
                start, end = resp.get("start", -1), resp.get("end", -1)
                if start is None or start < 0:
                    callback(-1, -1)
                    return
                # Offsets in the calltip's text.
                callback(len(calltip[:start].encode("utf-8")), len(calltip[:end].encode("utf-8")))
            except RuntimeError:
                pass
        self.codeintel.calltip_arg_range(editor.filepath, self._char_pos(editor, trigger_pos), calltip,
                                         self._char_pos(editor, pos), answer, text=editor.current_text(),
                                         language=self.codeintel_language(editor))

    def _print_title(self, editor):
        """koDoc.displayPath: the path, or the untitled tab's name."""
        return editor.filepath or getattr(editor, "tab_title", None) or self.tabs.tabText(
            self.tabs.indexOf(editor))

    def _print(self, preview, selection=False):
        """ko/printing print / printPreview."""
        editor = self._editor()
        if editor is None:
            return
        title = self._print_title(editor)
        prefs = get_global_prefs()
        html = printing.to_html(editor, title, prefs, selection_only=selection)
        if preview:
            printing.preview(html, title, prefs, self)
        else:
            printing.print_document(html, title, prefs, self)

    def _export_html(self, selection=False):
        """ko/printing print(view, 0, 1): "<path>.html" picked with a save
        dialog, in color, then opened."""
        editor = self._editor()
        if editor is None:
            return
        title = self._print_title(editor)
        default = title if os.path.isabs(title) else os.path.realpath(title)
        default += ".html"
        path, _ = QFileDialog.getSaveFileName(
            self, f"Save '{os.path.basename(default)}' As...", default, "HTML Files (*.html *.htm)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(printing.to_html(editor, title, get_global_prefs(),
                                         selection_only=selection, force_color=True))
        except OSError as exc:
            QMessageBox.warning(self, "Komodo", f"There was an error creating the HTML file '{path}'\n{exc}")
            return
        self.open_file(path)

    def _go_to_definition(self):
        editor = self._editor()
        if editor is not None:
            self.go_to_definition(editor)

    def go_to_definition(self, editor):
        """views.p.js do_cmd_goToDefinition: the defn trigger at the
        caret, evaluated; dropped if the user moved on meanwhile.
        codeintel3 serves saved Python files only."""
        if not editor.filepath:
            return
        if not self.codeintel_view_enabled(editor):
            self.status_bar.showMessage("Go to definition not available for this file", 4000)
            return
        pos = editor.currentPos()

        def on_defns(defns, message):
            if self._editor() is editor and editor.currentPos() == pos:
                self._set_definitions_info(defns, message)

        self.definition_info(editor, pos, on_defns)

    def definition_info(self, editor, pos, callback):
        """The definitions codeintel finds for the symbol at byte `pos`:
        callback(defns, message)."""
        if not editor.filepath or not self.codeintel_view_enabled(editor):
            callback([], None)
            return
        path = editor.filepath

        def on_eval(resp):
            callback(resp.get("defns") or [], resp.get("message"))

        def on_trg(resp):
            trg = resp.get("trg")
            if trg:
                self.codeintel.eval_trigger(trg, on_eval)
            else:
                callback([], resp.get("message"))

        self.codeintel.scan_document(
            path, editor.current_text(), self.codeintel_language(editor),
            callback=lambda _resp: self.codeintel.request(
                "trg-from-pos", path=path, pos=self._char_pos(editor, pos), type="defn",
                env=self.codeintel._env(), callback=on_trg))

    def _invoke_hyperlink(self):
        """hyperlinks loader.js do_cmd_invokeHyperlink: the hyperlink at
        the caret, followed."""
        editor = self._editor()
        if editor is None:
            return
        hyperlinks.show(editor, editor.currentPos(), "manual")
        if editor.hyperlink is not None:
            editor.hyperlink.jump(editor)

    def _set_definitions_info(self, defns, message=None):
        """codeintel.p.js CompletionUIHandler._setDefinitionsInfo."""
        if not defns:
            self.status_bar.showMessage(message or "No definition was found.", 5000)
            return
        defn = defns[0]
        if len(defns) > 1:
            dialog = DefinitionChoiceDialog(defns, self)
            if dialog.exec() != QDialog.DialogCode.Accepted or dialog.selected() is None:
                return
            defn = dialog.selected()
        if defn.get("path") and defn.get("line"):
            self.open_file(defn["path"])
            editor = self._editor()
            # (codeintel's paths are lower case on Windows)
            if editor is not None and same_path(editor.filepath, defn["path"]):
                editor.gotoLine(int(defn["line"]) - 1)
                editor.verticalCentreCaret()
            return
        self.status_bar.showMessage(
            "Cannot show definition: symbol is defined in the stdlib or in an API catalog.", 5000)

    def _drop_stale_completion(self):
        # Called wherever an in-flight completion request turns out to be
        # stale (the buffer changed since it was triggered). Only clears
        # the "Suche Vervollständigungen…" placeholder, not some unrelated
        # message that may have shown up in the meantime.
        if self.status_bar.currentMessage() == "Suche Vervollständigungen…":
            self.status_bar.clearMessage()

    def _on_scanned(self, editor, path, pos, generation):
        if editor.edit_generation != generation:
            self._drop_stale_completion()
            return
        self.codeintel.trg_from_pos(
            path, self._char_pos(editor, pos), lambda resp: self._on_trg(editor, pos, resp, generation),
            implicit=False)

    def _on_trg(self, editor, pos, resp, generation, preceding=False):
        if editor.edit_generation != generation:
            self._drop_stale_completion()
            return
        trg = resp.get("trg")
        if not trg and not preceding:
            # triggerPrecedingCompletion: the nearest trigger before the
            # caret ("str_rep" in PHP, "back" in a CSS rule).
            char_pos = self._char_pos(editor, pos)
            self.codeintel.trg_from_pos(
                editor.filepath, char_pos,
                lambda resp: self._on_trg(editor, pos, resp, generation, preceding=True),
                **{"curr-pos": char_pos})
            return
        if not trg:
            self.status_bar.showMessage("Keine Vervollständigung an dieser Position", 3000)
            return
        start = self._trigger_start(editor, pos, trg)
        self.codeintel.eval_trigger(trg, lambda resp: self._on_eval(editor, pos, resp, generation, start))

    def _on_eval(self, editor, pos, resp, generation, start=None):
        if editor.edit_generation != generation:
            # The buffer changed while this request was in flight -- pos
            # (and possibly the whole trigger) no longer applies. Drop it
            # silently rather than inserting/popping up at a stale position;
            # the user can just re-trigger (fast now that the codeintel3
            # process has warmed its caches for this session).
            self._drop_stale_completion()
            return
        cplns = resp.get("cplns")
        if not cplns:
            self.status_bar.showMessage(
                resp.get("message", "Keine Vervollständigungen gefunden"), 3000
            )
            return
        self.status_bar.clearMessage()
        if start is not None and start < pos:
            # Inside a word: Scintilla's list, which replaces the typed
            # start of it.
            self._show_auto_completions(editor, start, cplns)
            return
        self._pending_editor = editor
        self._pending_pos = pos
        x = editor.pointXFromPosition(pos)
        y = editor.pointYFromPosition(pos) + 20
        # completion_popup is a plain child widget of this window (see its
        # docstring for why -- not a top-level Qt.WindowType.Popup), so it
        # needs a position in *this window's* coordinate system, not a
        # global/screen one.
        local_pos = self.mapFromGlobal(editor.mapToGlobal(QPoint(x, y)))
        self.completion_popup.show_completions(cplns, local_pos)

    def _insert_completion(self, name):
        editor, pos = self._pending_editor, self._pending_pos
        if editor is None or pos is None:
            return
        editor.insertText(pos, name)
        new_pos = pos + len(name.encode("utf-8"))
        editor.setSel(new_pos, new_pos)
        # ScintillaEdit.setFocus(bool) shadows QWidget.setFocus() (it's the
        # SCI_SETFOCUS message, an unrelated internal flag) -- call the
        # QWidget version explicitly to actually give it keyboard focus.
        QWidget.setFocus(editor)

    def offer_to_save_all(self):
        """This window's part of goQuitApplication: offer to save its dirty
        files. Returns False if cancelled."""
        return self._offer_to_save([self.tabs.widget(i) for i in range(self.tabs.count())])

    def close_without_asking(self):
        """Close after offer_to_save_all already asked."""
        self._closing_without_asking = True
        try:
            return self.close()
        finally:
            self._closing_without_asking = False

    def closeEvent(self, event):
        if not self._closing_without_asking and not self.offer_to_save_all():
            event.ignore()
            return
        # debugger.js: running interactive shells are killed, after asking.
        if not self._closing_without_asking and not self.shells().can_close_window():
            event.ignore()
            return
        # views.p.xml: the changes the user chose not to save have no backup.
        for editor in self._file_editors():
            autosave.remove(editor.filepath)
            self._store_view_settings(editor)
        self._save_workspace()
        # Quitting, or closing the last window, reopens it at the next
        # start; a window closed beside others goes to Recent Windows.
        others = [w for w in windows.open_windows() if w is not self]
        self._save_open_files(restore_on_restart=windows.is_quitting() or not others)
        windows.unregister(self)
        addons.manager().window_closed(self)
        for path in reversed(self._open_file_paths()):
            mru.add(get_global_prefs(), mru.FILE_LIST, os.path.abspath(path))
        for project in self._projects:
            self._save_session_of(project)
        self.debugger().shutdown()
        self.shells().shutdown()
        self.publishing().close_dialogs()
        self.refactoring().close_dialogs()
        self.scc_ui().close_dialogs()
        self._close_http_inspector()
        self._close_profilers()
        self._close_dbexplorer_windows()
        if not [w for w in QApplication.topLevelWidgets()
                if isinstance(w, MainWindow) and w is not self and w.isVisible()]:
            devdocs.close()
        for panel in self.unittest_panels():
            panel.stop()
        if self._unittest_dialog is not None:
            self._unittest_dialog.close()
        self.codeintel.shutdown()
        self._history.close()
        # A closed window no longer checks its files when the app is activated.
        try:
            QGuiApplication.instance().applicationStateChanged.disconnect(self._on_application_state)
        except (RuntimeError, TypeError):  # closed before
            pass
        self._autosave_timer.stop()
        super().closeEvent(event)

    def _restore_session(self):
        open_files, active_file = session.load_session(self._session_path, self._project.path)
        # Remember a blank "untitled" tab (if that's all that's open) so it
        # can be dropped *after* the real files are open -- closing it first
        # would bring up the Quick Start tab in its place. Kept as a widget,
        # not an index: opening files shifts tabs (and a Quick Start tab
        # closes itself when the first file opens).
        placeholder = None
        if open_files and self.tabs.count() == 1:
            widget = self.tabs.widget(0)
            if isinstance(widget, CodeEditor) and widget.filepath is None and not widget.current_text():
                placeholder = widget
        for path in open_files:
            if os.path.isfile(path) or remotefiles.is_remote(path):
                self.open_file(path)
        if placeholder is not None and self.tabs.indexOf(placeholder) >= 0 and self.tabs.count() > 1:
            self._close_tab(self.tabs.indexOf(placeholder))
        if active_file:
            for i in range(self.tabs.count()):
                if self.tabs.widget(i).filepath == active_file:
                    self.tabs.setCurrentIndex(i)
                    break

    def _save_session(self):
        self._save_session_of(self._project)

    def _save_session_of(self, project):
        """saveProjectViewState: the files open for `project` (with several
        projects open, those belonging to it; else every open file)."""
        open_files = [
            self.tabs.widget(i).filepath
            for i in range(self.tabs.count())
            if self.tabs.widget(i).filepath
        ]
        if len(self._projects) > 1:
            open_files = [f for f in open_files if project_model.contains_path(project, f)]
        current = self._editor()
        active_file = current.filepath if current is not None else None
        if active_file not in open_files:
            active_file = None
        session.save_session(self._session_path, project.path, open_files, active_file)

    def _build_tab_strip_buttons(self):
        """scrolltabs.xml#tabs-scrollable: after the tabs come the
        "tabs-list" menu button (all tabs, current one checked) and the
        "tabs-new" button observing cmd_newTab; glyphs from the skin."""
        css = komodo_stylesheet()

        def button(name, tooltip, glyph_rule, size_rule):
            btn = QToolButton()
            btn.setObjectName(name)
            btn.setToolTip(tooltip)
            btn.setAutoRaise(True)
            font_px = int(css.value(size_rule, "font-size", "14px").rstrip("px"))
            size = font_px + 2  # room for glyphs as wide as the em box
            btn.setIcon(icons.glyph(icons.css_glyph(css.value(glyph_rule, "content")), size,
                                    QColor(css.value(glyph_rule, "color", "#ffffff")), font_px))
            btn.setIconSize(QSize(size, size))
            btn.setFixedSize(size, size)
            btn.setStyleSheet("QToolButton { border: none; padding: 0; background: transparent; }"
                              " QToolButton::menu-indicator { image: none; width: 0; }")
            return btn

        def corner_for(bar):
            tabs_list = button("tabs-list", "List all tabs",
                               ".tabs-select-button > .toolbarbutton-icon-box:before",
                               ".tabs-select-button > .toolbarbutton-icon-box")
            menu = QMenu(tabs_list)
            menu.aboutToShow.connect(lambda m=menu: self._fill_tab_list_menu(m))
            tabs_list.setMenu(menu)
            tabs_list.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            tabs_new = button("tabs-new", "New Tab", ".newtab-icon:before", ".newtab-icon")
            tabs_new.clicked.connect(lambda: self._komodo_commands()["cmd_newTab"].run())

            corner = _TabStripCorner(bar)
            layout = QHBoxLayout(corner)
            # Measured against Komodo 12.10: the glyphs sit 4px from the window
            # edge with 10px between them.
            layout.setContentsMargins(0, 0, 2, 0)
            layout.setSpacing(6)
            layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)
            layout.addWidget(tabs_list)
            layout.addWidget(tabs_new)
            return corner

        # Each tab group (view-1, view-2) has its own buttons.
        self.tabs.set_corner_widgets(corner_for)

    def _fill_tab_list_menu(self, menu):
        menu.clear()
        for i in range(self.tabs.count()):
            action = menu.addAction(self.tabs.tabText(i).replace("&", "&&"))
            action.setCheckable(True)
            action.setChecked(i == self.tabs.currentIndex())
            action.triggered.connect(lambda _c=False, i=i: (
                self.tabs.setCurrentIndex(i), self._return_focus_to_editor()))

    def _add_editor_tab(self, editor, title):
        """A file tab as scrolltabs.xml#file-status-tab draws it: the
        language's file icon, the name, and a `.tab-close-button` glyph."""
        previous = self.tabs.currentWidget()
        index = self.tabs.addTab(editor, title)
        self._view_history.view_opened(editor)
        editor.tab_title = title
        self.debugger().attach_editor(editor)
        editor.savePointChanged.connect(lambda _dirty, ed=editor: self._update_tab_title(ed))
        # Saved, reverted or undone to the saved text: removeAutoSaveFile.
        editor.savePointChanged.connect(
            lambda dirty, ed=editor: None if dirty or not ed.filepath else autosave.remove(ed.filepath))
        self._history.watch(editor)
        self._update_tab_icon(editor)
        self._add_tab_close_button(editor, index)
        if isinstance(editor, CodeEditor):
            editor.installEventFilter(self._macro_keys)
            editor.enable_linting()
            if editor.lint is not None:
                editor.lint.results_changed.connect(
                    lambda ed=editor: side_buttons.check_for_new(self, ed))
            # komodo.p.xul #editorContextMenu instead of Scintilla's own.
            editor.usePopUp(0)  # SC_POPUP_NEVER
            editor.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            editor.customContextMenuRequested.connect(
                lambda pos, ed=editor: self._show_editor_context_menu(ed, pos))
            editor.charAdded.connect(lambda ch: self._macro_recorder.record_typed(ch))
        if get_global_prefs().get(minimap.PREF) and isinstance(editor, CodeEditor):
            minimap.set_visible(editor, True)
        # views.p.xml: a view opened from the Quick Start tab replaces it.
        if isinstance(previous, QuickStartView):
            self._close_tab(self.tabs.indexOf(previous))
            index = self.tabs.indexOf(editor)
        if self._ui_started():
            addons.manager().emit("view_opened", self, editor)
        self.state_tool().view_opened(editor)
        return index

    def _ui_started(self):
        """After window_opened: add-ons hear of views from then on."""
        return addons.manager().has_window(self)

    def _add_tab_close_button(self, widget, index):
        """The `.tab-close-button` glyph; KomodoTabBar places it."""
        bar = self.tabs.tabBar(index)
        index = self.tabs.local_index(index)
        close = QToolButton()
        close.setObjectName("tab-close-button")
        close.setIcon(bar.close_icon)
        close.setIconSize(QSize(CLOSE_SIZE, CLOSE_SIZE))
        close.setFixedSize(CLOSE_SIZE, CLOSE_SIZE)
        close.setStyleSheet("QToolButton { border: 0; padding: 0; margin: 0; background: transparent; }")
        close.setToolTip("Close")
        close.clicked.connect(lambda _c=False, w=widget: self._close_tab(self.tabs.indexOf(w)))
        bar.setTabButton(index, QTabBar.ButtonPosition.RightSide, close)

    def open_quickstart(self):
        """cmd_newTab (ko.open.quickStart): the "New Tab" view."""
        for i in range(self.tabs.count()):
            if isinstance(self.tabs.widget(i), QuickStartView):
                self.tabs.setCurrentIndex(i)
                return
        view = QuickStartView(self._fill_quickstart_menu, self)
        view.run_command.connect(lambda command: self._komodo_commands()[command].run())
        view.open_url.connect(lambda url: QDesktopServices.openUrl(QUrl(url)))
        # No icon, but the tab keeps the 16px icon slot file tabs have.
        blank = QPixmap(16, 16)
        blank.fill(Qt.GlobalColor.transparent)
        index = self.tabs.addTab(view, QIcon(blank), QuickStartView.tab_title)
        self._add_tab_close_button(view, index)
        self.tabs.setCurrentIndex(index)

    def _fill_quickstart_menu(self, kind, menu):
        # quickstart.xml: updateMRUMenuIfNecessary(kind, 0, ..., force)
        if kind == "mru_files":
            self._fill_recent_files_menu(menu)
        else:
            mru.fill_menu(menu, get_global_prefs(), mru.PROJECT_LIST, self.open_project_path)

    def _save_open_files(self, restore_on_restart=True):
        """ko.workspace: this window's open files with caret and scroll
        position, its project and its place on the screen."""
        files = []
        for i in range(self.tabs.count()):
            widget = self.tabs.widget(i)
            if isinstance(widget, CodeEditor) and widget.filepath:
                files.append({"path": remotefiles.abspath(widget.filepath), "pos": widget.currentPos(),
                              "first_line": widget.firstVisibleLine()})
        current = self._editor()
        geometry = self.normalGeometry()
        state = {
            "files": files,
            "current": remotefiles.abspath(current.filepath) if current is not None and current.filepath else None,
            "coordinates": {"screenX": geometry.x(), "screenY": geometry.y(),
                            "outerWidth": geometry.width(), "outerHeight": geometry.height(),
                            "maximized": self.isMaximized()},
        }
        if self._project is not None:
            state["current_project"] = os.path.abspath(self._project.path)
        if self._projects:
            # projectManager.getState: opened_projects_v7.
            state["opened_projects"] = [os.path.abspath(p.path) for p in self._projects]
        windows.save(get_global_prefs(), self.window_num, state, restore_on_restart)

    @staticmethod
    def _restore_allowed():
        """workspace.p.js restoreWorkspace: automatic unless the user chose
        "No" for good."""
        prefs = get_global_prefs()
        return not (prefs.get("donotask_restore_workspace")
                    and prefs.get("donotask_action_restore_workspace") == "No")

    def _restore_window_workspace(self, num):
        """_restoreWindowWorkspace: window `num`'s files, project and
        coordinates. Returns whether any file was reopened."""
        self.window_num = num
        state = windows.workspaces(get_global_prefs()).get(num, {})
        coordinates = state.get("coordinates")
        if coordinates and len(windows.open_windows()) > 0:
            # The first window keeps the platform's own placement.
            self.setGeometry(coordinates["screenX"], coordinates["screenY"],
                             coordinates["outerWidth"], coordinates["outerHeight"])
        if coordinates and coordinates.get("maximized"):
            self.setWindowState(self.windowState() | Qt.WindowState.WindowMaximized)
        project_path = state.get("current_project")
        if self.multiple_project_view():
            for path in state.get("opened_projects") or []:
                if path != project_path and os.path.isfile(path):
                    self.open_project_path(path, skip_recent_open=True)
        if project_path and os.path.isfile(project_path):
            self.open_project_path(project_path, skip_recent_open=True)
        restored = self._restore_open_files(state)
        return restored or bool(project_path and self._editor() is not None)

    def _restore_open_files(self, state):
        """Reopen a stored window's files. Returns whether any was.
        views-tabbed.xml setState: the ones that are gone are listed in
        an alert afterwards (startup_reopen_file_error_dialog)."""
        opened = False
        failures = []
        down = {}  # server -> why its first file failed: its other files aren't tried
        for entry in state.get("files", []):
            path = entry["path"]
            remote = remotefiles.is_remote(path)
            if not (remote or os.path.isfile(path)):
                failures.append(f"'{path}' : it does not exist.")
                continue
            server = remotefiles.server_of(path) if remote else None
            if server in down:
                failures.append(f"'{path}' : {down[server]}")
                continue
            errors = []
            self.open_file(path, errors=errors)
            if errors:
                failures.append(f"'{path}' : {errors[0]}")
                if server is not None:
                    down[server] = errors[0]
                continue
            editor = self._editor()
            if editor is not None and same_path(editor.filepath, entry["path"]):
                editor.gotoPos(min(entry.get("pos", 0), editor.length()))
                editor.setFirstVisibleLine(entry.get("first_line", 0))
                opened = True
        for i in range(self.tabs.count()):
            widget = self.tabs.widget(i)
            if isinstance(widget, CodeEditor) and widget.filepath == state.get("current"):
                self.tabs.setCurrentIndex(i)
        if failures:
            # Not synchronously (bug 81363): once the window is up.
            self._reopen_failures = failures
            QTimer.singleShot(0, self, self._report_reopen_failures)
        return opened

    def _report_reopen_failures(self):
        failures, self._reopen_failures = getattr(self, "_reopen_failures", None), None
        if failures and self.isVisible():
            alert(get_global_prefs(), "Komodo was unable to re-open the following files:", "\n".join(failures),
                  "Komodo startup: Open file error", do_not_ask_pref="startup_reopen_file_error_dialog", parent=self)

    def _update_tab_title(self, editor):
        """scrolltabs.xml: a separate "*" label shows unless the tab is
        clean (views-tabbed.xml updateDirtyStatus)."""
        index = self.tabs.indexOf(editor)
        if index >= 0:
            self.tabs.setTabText(index, editor.tab_title + ("*" if editor.modify() else ""))

    def _revert(self):
        """views-editor.p.xml revert(): ask, then koDocument.revert(),
        which reloads as one undoable edit keeping caret and scroll."""
        editor = self._editor()
        if editor is None or not editor.filepath:
            return
        if yes_no(get_global_prefs(),
                  f"Do you wish to revert to the last saved version of '{os.path.basename(editor.filepath)}'?",
                  "Yes", do_not_ask_pref="revert_buffer", parent=self) == "Yes":
            self._revert_unconditionally(editor)

    def _revert_unconditionally(self, editor):
        """koDocument.revert: reload the file as one undoable edit."""
        try:
            text, editor.encoding, editor.use_bom = eol.read_document(
                editor.filepath, editor.prefs, editor.language_name())
        except OSError as exc:
            QMessageBox.warning(self, "Revert", f"Could not read {editor.filepath}:\n{exc}")
            return
        pos, anchor = editor.currentPos(), editor.anchor()
        first_visible, x_offset = editor.firstVisibleLine(), editor.xOffset()
        editor.beginUndoAction()
        editor.setText(text)
        editor.endUndoAction()
        length = editor.textLength()
        editor.setSel(min(anchor, length), min(pos, length))
        editor.setFirstVisibleLine(first_visible)
        editor.setXOffset(x_offset)
        editor.setSavePoint()
        self._note_disk_state(editor)

    def _on_application_state(self, state):
        if state == Qt.ApplicationState.ApplicationActive:
            self.check_disk_files()
            self._repo_watcher.check()
            # koFileStatusService: the status is checked again when the
            # window comes back to the front.
            scc_service.service().activation_check()

    def check_disk_files(self):
        """view_checkDiskFiles: deferred, and not re-entered while its
        dialogs give the focus back to the window."""
        if self._in_check_disk_files or not get_global_prefs().get("checkDiskFile", True):
            return
        self._in_check_disk_files = True
        QTimer.singleShot(0, self, self._check_disk_files)

    @staticmethod
    def _note_disk_state(editor):
        disk_check.note_disk_state(editor, bool(get_global_prefs().get("checkNetworkDiskFile")))

    def _check_disk_files(self):
        """_view_checkDiskFiles: offer to reload changed files, to close
        deleted ones, and warn about changed files with unsaved changes.
        Files that changed count as modified until reloaded or saved."""
        try:
            editors = [self.tabs.widget(i) for i in range(self.tabs.count())]
            for editor in editors:
                self.update_file_status(editor)
            check_network = bool(get_global_prefs().get("checkNetworkDiskFile"))
            changed, removed, conflicted = disk_check.classify(
                [e for e in editors if isinstance(e, CodeEditor)], check_network, self._remote_stats)
            if check_network:
                self._look_at_remote_files()
            for editor in changed + removed + conflicted:
                editor.mark_dirty()
            prefs = get_global_prefs()
            if changed:
                chosen = select_from_list(
                    prefs, disk_check.RELOAD_TITLE, disk_check.RELOAD_PROMPT,
                    [self._editor_display_path(e) for e in changed], "reload_changed_files", parent=self)
                for i in chosen or []:
                    self._revert_unconditionally(changed[i])
            if removed:
                chosen = select_from_list(
                    prefs, disk_check.CLOSE_TITLE, disk_check.CLOSE_PROMPT,
                    [self._editor_display_path(e) for e in removed], "close_deleted_files", parent=self)
                for i in chosen or []:
                    self._close_tab(self.tabs.indexOf(removed[i]), offer_to_save=False)
            if conflicted:
                alert(prefs, disk_check.CONFLICT_PROMPT,
                      "".join(self._editor_display_path(e) + "\n" for e in conflicted),
                      disk_check.CONFLICT_TITLE, "buffer_conflicts_with_file_on_disk", parent=self)
        finally:
            # Dialogs give the focus back to the window; don't run again
            # for that (bug 29037).
            QTimer.singleShot(100, lambda: setattr(self, "_in_check_disk_files", False))

    def _show_unsaved_changes(self):
        """cmd_showUnsavedChanges: the buffer against the file on disk,
        in the diff window."""
        editor = self._editor()
        if editor is None or not disk_check.checkable(editor):
            return
        try:
            diff = disk_check.unsaved_changes(editor.filepath, editor.current_text())
        except (OSError, remotefiles.RemoteError) as exc:
            QMessageBox.warning(self, "Show Unsaved Changes", f"Could not read {editor.filepath}:\n{exc}")
            return
        self.show_diff_window(diff, f"Unsaved changes for '{editor.filepath}'",
                              cwd=None if remotefiles.is_remote(editor.filepath)
                              else os.path.dirname(editor.filepath))

    def _refresh_status(self):
        """ko.projects.refreshStatus: refresh the file status (scc) and
        the Places view; changes on disk are checked as on focus."""
        scc_service.service().refresh(forced=True)
        self.scc_ui().schedule_update()
        if self._project is not None:
            self._show_project_tree()
        self.check_disk_files()

    def _apply_saved_language(self, editor):
        """koDocumentBase.__init__: a language the file was set to."""
        language = editor.prefs.get("language") if editor.prefs.has_local("language") else None
        if not language:
            return False
        if not editor.set_komodo_language(language):
            editor.set_lexer_by_name(language)
        return True

    def _file_prefs_moved(self, editor, path):
        """Save As / rename: the file's prefs follow it, under the
        project's prefs if the new path is in the project."""
        prefs = editor.prefs
        get_document_store().rekey(prefs, os.path.abspath(path))
        prefs.set_parent(self._prefs_parent_for(path))

    def _update_tab_icon(self, editor):
        self.tabs.setTabIcon(self.tabs.indexOf(editor), file_icon(editor.language_name()))
        self.update_file_status(editor)

    def update_file_status(self, editor):
        """views-tabbed updateFileStatus: the tab's lock for a local file
        that can't be written."""
        index = self.tabs.indexOf(editor)
        if index < 0:
            return
        path = getattr(editor, "filepath", None)
        read_only = (bool(path) and not remotefiles.is_remote(path) and os.path.exists(path)
                     and not os.access(path, os.W_OK))
        bar = self.tabs.tabBar(index)
        if hasattr(bar, "set_read_only"):
            bar.set_read_only(self.tabs.local_index(index), read_only)
        self._update_scc_tab_color(editor)

    def _background_file_check(self):
        """koFileStatusService's background check (diskBackgroundCheck):
        the open files' status, every diskBackgroundMinutes."""
        for editor in self._all_code_editors():
            self.update_file_status(editor)
        if get_global_prefs().get("checkNetworkDiskFile"):
            self._look_at_remote_files()

    def _remote_file_editors(self):
        return [e for e in self._all_code_editors()
                if disk_check.checkable(e) and remotefiles.is_remote(e.filepath)]

    def _look_at_remote_files(self):
        """Have the remote files stat'ed in the background."""
        self._remote_stats.start([e.filepath for e in self._remote_file_editors()])

    def _on_remote_stats(self):
        """A remote file changed while the window is in front: report it
        now, as the next focus would."""
        if self.isActiveWindow() and self._remote_stats.differs(self._remote_file_editors()):
            self.check_disk_files()

    def _background_check_pref_changed(self, name):
        if name in ("diskBackgroundCheck", "diskBackgroundMinutes"):
            self._apply_background_check_prefs()

    def _apply_background_check_prefs(self):
        prefs = get_global_prefs()
        minutes = prefs.get("diskBackgroundMinutes") or 15
        self._background_check_timer.setInterval(max(int(minutes), 1) * 60 * 1000)
        if prefs.get("diskBackgroundCheck", True):
            self._background_check_timer.start()
        else:
            self._background_check_timer.stop()

    def new_file(self, language=None):
        """viewManager._doNewView: an untitled buffer in the
        fileDefaultNew language, named like koDocumentService does
        ("Text-1.txt", "Python-2.py"; one counter per language)."""
        language = language or get_global_prefs().get("fileDefaultNew") or "Text"
        self._untitled_counters[language] = self._untitled_counters.get(language, 0) + 1
        name = (f"{language}-{self._untitled_counters[language]}"
                f"{editor_commands.default_extension(language)}")
        editor = CodeEditor(self)
        editor.filepath = None
        self._attach_file_prefs(editor, None)
        editor.encoding = file_encoding.canonical(file_encoding.new_file_encoding(editor.prefs, language))
        editor.setEOLMode(eol.SCINTILLA_EOL[eol.PREF_TO_EOL.get(
            get_global_prefs().get("endOfLine"), eol.EOL_LF)])
        if not editor.set_komodo_language(language):
            editor.set_lexer_by_name(language)
        index = self._add_editor_tab(editor, name)
        self.tabs.setCurrentIndex(index)
        return editor

    def open_file_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open File")
        if path:
            self.open_file(path)

    # Dropped files and URLs (dragdrop.js) -------------------------------

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        if not event.mimeData().hasUrls():
            return
        event.acceptProposedAction()
        self.open_dropped_urls([url.toString() for url in event.mimeData().urls()])

    def open_dropped_urls(self, urls):
        """Files open; a URL goes through the mapped URIs first, and an
        unmapped web URL asks what to do."""
        for url in urls:
            result = mapped_uris.resolve_dropped_url(url, self)
            if result is None:
                return  # cancelled: the rest of the drop too
            kind, value = result
            if kind == "file":
                if os.path.isdir(value):
                    continue
                self.open_file(value)
            elif kind == "text":
                editor = self._editor()
                if editor is not None:
                    editor.insertText(editor.currentPos(), value)
            elif kind == "source":
                self.view_url_source(value)
            else:
                self.open_file(value)

    def open_uri_at_line(self, uri, line=None, selection=None):
        """ko.open.URIAtLine: a path or file URL, "#24" or ":24" on its
        end a line; a project opens as a project, a package goes into the
        toolbox, a directory becomes the place. `selection` is
        handle_open_file's <anchor>-<currentPos>."""
        if uri.startswith("file:"):
            uri = QUrl(uri).toLocalFile() or uri
        if line is None:
            path, line = commandline.split_line_number(uri)
            if line is not None and not os.path.exists(path) and os.path.exists(uri):
                path, line = uri, None  # a file whose name ends in ":24"
        else:
            path = uri
        lower = path.lower()
        if not remotefiles.is_remote(path) and os.path.isdir(path):
            self._places.set_place(path)
            return None
        if lower.endswith((project_model.PROJECT_EXTENSION, ".kpf")):
            self.open_project_path(path)
            return None
        if lower.endswith(".kpz"):
            self.toolbox_import(self._toolbox_root, "package", ask=lambda: path)
            return None
        self.open_file(path)
        editor = self._editor()
        if editor is None or not same_path(editor.filepath or "", path):
            return None
        if selection:
            commandline.apply_selection(editor, selection)
        elif line is not None:
            editor.gotoLine(max(line - 1, 0))
            editor.verticalCentreCaret()
        return editor

    def handle_commandment(self, line):
        """koCommandmentService._handleCommandment: "open" a file (with a
        selection), "new_window", "quit"."""
        name, path, selection = commandline.parse_commandment(line)
        if name == "open" and path:
            # Windows shells hand over wildcards unexpanded.
            paths = (sorted(glob.glob(path)) or [path]) if shell.WINDOWS and ("*" in path or "?" in path) \
                else [path]
            for each in paths:
                self.open_uri_at_line(each, selection=selection)
        elif name == "new_window":
            open_window()
        elif name == "quit":
            windows.quit_application()

    def view_url_source(self, url, fetch=None):
        """dragdrop.js "View Source": the page source of a web URL in a
        read-only view named after the URL (Komodo opens http URIs read-only)."""
        fetch = fetch or _fetch_url
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            data = fetch(url, int(get_global_prefs().get("remotefiles_defaultConnectionTimeout")
                                  or remotefiles.DEFAULT_TIMEOUT))
        except (OSError, ValueError) as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Open File", f"Could not open {url}:\n{exc}")
            return None
        QApplication.restoreOverrideCursor()
        name = QUrl(url).fileName() or QUrl(url).host() or url
        try:
            text = file_encoding.detect(data, get_global_prefs(), language_for_filename(name))[0]
        except UnicodeError:
            text = data.decode("utf-8", "replace")
        editor = self.new_file(language_for_file(name, text) or "HTML")
        editor.setText(text)
        editor.emptyUndoBuffer()
        editor.setSavePoint()
        editor.setReadOnly(True)
        editor.tab_title = name
        self._update_tab_title(editor)
        self.tabs.setTabToolTip(self.tabs.indexOf(editor), url)
        return editor

    def _autosave(self):
        """_autoSave: back up each dirty file, then wait the pref's time."""
        seconds = autosave.interval(get_global_prefs())
        if seconds is not None:
            for editor in self._file_editors():
                if editor.modify():
                    autosave.save(editor.filepath, editor.current_text())
        self._autosave_timer.start((seconds or autosave.DISABLED_INTERVAL) * 1000)

    def _file_editors(self):
        """The views of files (not toolbox items), one per document."""
        seen, result = set(), []
        for i in range(self.tabs.count()):
            widget = self.tabs.widget(i)
            if (isinstance(widget, CodeEditor) and widget.filepath and widget.toolbox_item is None
                    and widget.filepath not in seen):
                seen.add(widget.filepath)
                result.append(widget)
        return result

    @staticmethod
    def _store_view_settings(editor):
        """koDocumentSettingsManager.applyViewSettingsToDocument's fold
        points (editRestoreFoldPoints) and bookmarks, into the file's prefs."""
        prefs = editor.prefs
        points = folding.contracted_fold_points(editor) if prefs.get("editRestoreFoldPoints") else None
        if points:
            prefs.set("foldPoints", points)
        elif prefs.has_local("foldPoints"):
            prefs.delete("foldPoints")
        # The bookmarked lines (not the quick bookmarks).
        bookmarks, mask = [], 1 << editor_commands.MARKNUM_BOOKMARK
        line = editor.markerNext(0, mask)
        while line >= 0:
            bookmarks.append(line)
            line = editor.markerNext(line + 1, mask)
        if bookmarks:
            prefs.set("bookmarks", bookmarks)
        elif prefs.has_local("bookmarks"):
            prefs.delete("bookmarks")

    def _decode_file(self, data, path):
        prefs = get_document_store().prefs_for(os.path.abspath(path), self._prefs_parent_for(path))
        try:
            return file_encoding.detect(data, prefs, language_for_filename(path))
        except UnicodeError:
            return data.decode("utf-8", "replace"), "utf-8", False

    def open_file(self, path, errors=None):
        """Open `path` in a tab (or show its tab). A file that can't be
        read is reported in a message box, or appended to `errors`
        (a list) as its reason."""
        for i in range(self.tabs.count()):
            editor = self.tabs.widget(i)
            if same_path(editor.filepath, path):
                self.tabs.setCurrentIndex(i)
                return
        if self._load_sqlite_database(path):
            return

        remote = remotefiles.is_remote(path)
        if remote:
            remote_ui.install_ui()
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            data = eol.read_bytes(path)
        except (OSError, remotefiles.RemoteError) as exc:
            if remote:
                QApplication.restoreOverrideCursor()
            if errors is not None:
                errors.append(str(exc))
            elif not isinstance(exc, remotefiles.LoginCancelled):
                QMessageBox.warning(self, "Open File", f"Could not open {path}:\n{exc}")
            return
        if remote:
            QApplication.restoreOverrideCursor()
        # koDocument._detectEncoding, with the file's own prefs.
        text, encoding, bom = self._decode_file(data, path)
        # views.p.xml doc_open: a backup left by a crash.
        restored = False
        if autosave.have(path):
            if yes_no(get_global_prefs(), autosave.RESTORE_PROMPT.format(path), parent=self) == "Yes":
                try:
                    text, restored = autosave.read(path), True
                except OSError:
                    pass
            else:
                autosave.remove(path)

        editor = CodeEditor(self)
        editor.setText(text)
        editor.encoding, editor.use_bom = encoding, bom
        # koDocument._loadfile: loading isn't an undoable edit, and the
        # buffer starts clean (restoreAutoSave: dirty).
        editor.emptyUndoBuffer()
        editor.setSavePoint()
        if restored:
            editor.mark_dirty()
        editor.filepath = path
        new_to_komodo = not self._doc_peers(editor) and not get_document_store().get(os.path.abspath(path))
        self._attach_file_prefs(editor, path)
        editor.setEOLMode(eol.SCINTILLA_EOL[eol.file_line_endings(text, editor.prefs, get_global_prefs())])
        large_language = self._classify_large_document(editor, path, data, text, new_to_komodo)
        if not self._apply_saved_language(editor):
            editor.set_lexer_for_filename(path, text)
        editor.guess_indentation()
        self._note_disk_state(editor)
        points = editor.prefs.get("foldPoints")
        if editor.prefs.get("editRestoreFoldPoints") and points:
            folding.restore_fold_points(editor, points)
        for line in editor.prefs.get("bookmarks") or []:
            if isinstance(line, int):
                editor.markerAdd(line, editor_commands.MARKNUM_BOOKMARK)

        index = self._add_editor_tab(editor, os.path.basename(path))
        self.tabs.setTabToolTip(index, path)
        self.tabs.setCurrentIndex(index)
        # views-editor.p.xml initWithDocument: hookPostFileOpen.
        self.call_hooked_macros("trigger_postopen", editor)
        if large_language:
            # views.p.xml showLargeFileProblem
            alert(get_global_prefs(), large_document.PROMPT, large_document.TEXT_TEMPLATE.format(path, large_language),
                  do_not_ask_pref="treat_large_documents_as_text", parent=self)

    def _classify_large_document(self, editor, path, data, text, new_to_komodo):
        """koDocument._loadfile / _guessLanguage for a large file: it opens
        as Text (the language pref), keeping its language as
        originalLanguage, which is returned to report. A long line in a
        file new to Komodo turns word wrap on."""
        factor, has_long_line = large_document.classify(data, editor.prefs, new_to_komodo)
        if has_long_line:
            editor.prefs.set("editWrapType", 1)
        if factor == large_document.NOT_LARGE:
            return None
        if editor.prefs.has_local("language"):
            language = editor.prefs.get("language")
        else:
            language = language_for_file(path, text)
        if not language or language == "Text" or not large_document.is_large(factor, is_udl_language(language)):
            return None
        editor.prefs.set("originalLanguage", language)
        editor.prefs.set("language", "Text")
        return language

    def save_current(self):
        editor = self._editor()
        if editor is not None:
            self._save_editor(editor)

    def save_current_as(self):
        editor = self._editor()
        if editor is not None:
            self._save_editor_as(editor)

    def _save_editor(self, editor):
        """Returns whether the buffer got saved (False on cancel/error)."""
        item = editor.toolbox_item
        if item is not None:
            new_value = editor.current_text()
            toolbox_model.update_item(item.path, item.name, item.type, new_value, item.cwd, item.language)
            item.value = new_value
            editor.setSavePoint()
            return True
        # views-editor.p.xml save: hookPreFileSave.
        if self.call_hooked_macros("trigger_presave", editor):
            self.status_bar.showMessage("Macro interrupted file saving procedure.", 5000)
            return False
        if not editor.filepath:
            return self._save_editor_as(editor)
        # Komodo IDE: a Perforce file is opened for edit first (p4 edit).
        if not self.scc_ui().before_save(editor):
            return False
        return self._write(editor, editor.filepath)

    def _save_editor_as(self, editor):
        # views-editor.p.xml saveAs(): proposes koDoc.displayPath, which
        # is just the name ("Text-1.txt") for an untitled buffer.
        start = editor.filepath if editor.filepath and not remotefiles.is_remote(editor.filepath) \
            else editor.tab_title
        path, _ = QFileDialog.getSaveFileName(self, f"Save '{editor.tab_title}' As...", start)
        path = self._ensure_filename_has_ext(path, start, editor.language_name())
        return self._save_editor_to(editor, path)

    def _ensure_filename_has_ext(self, path, default_name, language):
        """ko.filepicker.saveFile: offer to add the extension of the
        proposed name, else the language's (its default extension, else
        its first "*.ext" association), to a new file named without one.
        None if the user cancels."""
        if not path or os.path.exists(path) or os.path.splitext(os.path.basename(path))[1]:
            return path
        ext = os.path.splitext(os.path.basename(default_name or ""))[1] or None
        if ext is None and language:
            patterns = [p for p, lang in file_associations.associations() if lang == language]
            default = "*" + editor_commands.default_extension(language)
            patterns.sort(key=lambda p: p != default)
            ext = next((p[1:] for p in patterns if re.fullmatch(r"\*\.\w+", p)), None)
        if ext is None:
            return path
        answer = yes_no_cancel(
            get_global_prefs(), f"The filename '{os.path.basename(path)}' does not have an extension. "
            f"Would you like Komodo to add the extension '{ext}'?", "Yes",
            do_not_ask_pref="ensure_filename_has_ext", parent=self)
        if answer == "Yes":
            return path + ext
        return None if answer == "Cancel" else path

    def _save_editor_as_remote(self, editor):
        """views-editor.p.xml saveAsRemote(): pick a remote file name,
        starting from the file's own remote location."""
        default = editor.filepath if remotefiles.is_remote(editor.filepath) else ""
        uris = remote_ui.browse(self, remote_ui.MODE_SAVE, default, editor.tab_title,
                                title="Save File As", open_server_prefs=self._open_server_prefs,
                                open_help=self._open_remote_help)
        return self._save_editor_to(editor, uris[0] if uris else None)

    def save_current_as_remote(self):
        editor = self._editor()
        if editor is not None:
            self._save_editor_as_remote(editor)

    def open_remote_files(self):
        """ko.filepicker.openRemoteFiles."""
        default = ""
        editor = self._editor()
        if editor is not None and remotefiles.is_remote(editor.filepath):
            default = editor.filepath
        for uri in remote_ui.browse(self, remote_ui.MODE_OPEN, default, title="Open Files",
                                    open_server_prefs=self._open_server_prefs,
                                    open_help=self._open_remote_help):
            self.open_file(uri)

    def _open_server_prefs(self, parent):
        """filebrowser.js goServerPrefs: the Servers panel, over the
        remote file dialog."""
        dialog = PreferencesDialog(parent)
        dialog.show_panel("serversItem")
        dialog.exec()
        dialog.deleteLater()

    @staticmethod
    def _open_remote_help(_topic=None):
        help_menu.open_help("files.html")

    def _save_editor_to(self, editor, path):
        """The second half of Save As: write, then the view follows
        the file to its new name."""
        if not path or not self._write(editor, path):
            return False
        editor.filepath = path
        self._file_prefs_moved(editor, path)
        self.debugger().editor_path_changed(editor)
        if not self._apply_saved_language(editor):
            editor.set_lexer_for_filename(path, editor.current_text())
        editor.guess_indentation()
        editor.relint("language changed")
        editor.tab_title = os.path.basename(path)
        self._update_tab_title(editor)
        self.tabs.setTabToolTip(self.tabs.indexOf(editor), path)
        self._update_tab_icon(editor)
        self.status_bar.refresh()
        return True

    def _write(self, editor, path):
        remote = remotefiles.is_remote(path)
        if remote:
            remote_ui.install_ui()
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if isinstance(editor, CodeEditor):
                # formatters.js's file_saving handler: format on save.
                formatters.format_on_save(editor, self)
                save_cleanup.clean_before_save(editor, self._saved_text_for_cleanup(editor, path))
            if not self._validate_encoding(editor):
                if remote:
                    QApplication.restoreOverrideCursor()
                return False
            eol.write_text(path, editor.current_text(), *self._document_encoding(editor))
        except (OSError, remotefiles.RemoteError) as exc:
            if remote:
                QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Save File", f"Could not save {path}:\n{exc}")
            return False
        if remote:
            QApplication.restoreOverrideCursor()
        editor.setSavePoint()
        if editor.filepath == path:
            self._note_disk_state(editor)
        else:
            editor.disk_md5 = disk_check.file_md5(path)  # Save As sets filepath next
        if self._ui_started():
            addons.manager().emit("file_saved", self, editor, path)
            for panel in self.unittest_panels():
                panel.on_file_saved(path)
            self.publishing().on_file_saved(path)
        if isinstance(editor, CodeEditor):
            self.call_hooked_macros("trigger_postsave", editor)
        return True

    def change_encoding(self, name, editor=None):
        """statusbar.p.js changeEncoding / koDocument.set_encoding: the
        text stays, the file will be written in `name` (the file's
        "encoding" pref remembers it)."""
        editor = editor or self._editor()
        if not isinstance(editor, CodeEditor) or name == editor.encoding:
            return
        warning = file_encoding.encoding_warning(editor.language_name(), name, editor.use_bom)
        if warning and yes_no(get_global_prefs(), f"{warning} Are you sure that you want to change the encoding?",
                              "No", parent=self) != "Yes":
            return
        text = editor.current_text()
        if not file_encoding.is_encodable(text, name):
            question = (f"Some characters in '{editor.filepath or 'this file'}' cannot be represented in "
                        f"{file_encoding.info(name).friendly_name}. Komodo can force the conversion by replacing all "
                        "unrepresentable characters with a question mark, '?', or you may Cancel and select a "
                        "different encoding.")
            if custom_buttons(get_global_prefs(), question, ["&Force", "Cancel"], "Cancel", parent=self) != "Force":
                return
            self._replace_buffer_text(editor, file_encoding.remove_unencodable(text, name))
        old = editor.encoding
        for view in [editor, *self._doc_peers(editor)]:
            view.encoding = name  # the BOM setting stays, as in Komodo
        editor.prefs.set("encoding", name)
        if text and file_encoding.changes_bytes(old, name):
            editor.mark_dirty()
        if editor.lint is not None:
            editor.relint("encoding changed")
        self.status_bar.refresh()

    @staticmethod
    def _document_encoding(editor):
        return getattr(editor, "encoding", "utf-8"), getattr(editor, "use_bom", False)

    def _validate_encoding(self, editor):
        """views-editor.p.xml _validateEncoding: characters the encoding
        can't hold are dropped (as "?") only when the user insists."""
        encoding = self._document_encoding(editor)[0]
        text = editor.current_text()
        if file_encoding.is_encodable(text, encoding):
            return True
        base = os.path.basename(editor.filepath or "") or self.tabs.tabText(self.tabs.indexOf(editor))
        prompt = (f"Some of the characters in '{base}' cannot be saved using the current encoding.  "
                  "Komodo can force the save by replacing all unrepresentable characters with a question mark, "
                  "'?', or you may Cancel and select a different encoding in the 'Edit | Current File Settings' "
                  "dialog.")
        if custom_buttons(get_global_prefs(), prompt, ["&Force", "Cancel"], "Cancel", parent=self) != "Force":
            return False
        if yes_no(get_global_prefs(), "You will lose data if you proceed. Are you sure that you want to "
                  "continue saving?", "No", parent=self) != "Yes":
            return False
        self._replace_buffer_text(editor, file_encoding.remove_unencodable(text, encoding))
        return True

    @staticmethod
    def _replace_buffer_text(editor, text):
        pos, anchor = editor.currentPos(), editor.anchor()
        editor.targetWholeDocument()
        editor.replaceTarget(text)
        editor.setSel(min(anchor, editor.length()), min(pos, editor.length()))

    def _saved_text_for_cleanup(self, editor, path):
        """The file on disk, for cleanLineEnds_ChangedLinesOnly (None:
        not needed, or no file yet)."""
        prefs = editor.prefs
        if not (prefs.get("cleanLineEnds") and prefs.get("cleanLineEnds_ChangedLinesOnly")):
            return None
        if path != editor.filepath:
            return None
        try:
            return eol.read_text(path)
        except (OSError, remotefiles.RemoteError):
            return None

    def _offer_to_save_editor(self, editor):
        """views-editor.p.xml close(): "Save changes to X?" for a dirty
        buffer. Returns False if the close should be cancelled."""
        if not editor.modify():
            return True
        self.tabs.setCurrentWidget(editor)
        answer = QMessageBox.question(
            self, "Komodo", f"Save changes to {editor.tab_title}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Yes)
        if answer == QMessageBox.StandardButton.Cancel:
            return False
        if answer == QMessageBox.StandardButton.Yes:
            return self._save_editor(editor)
        return True

    def _offer_to_save(self, editors, prompt=None, do_not_ask_pref=None):
        """viewManager.offerToSave: one list of all dirty buffers, every
        one selected, with Save / Do Not Save / Cancel. Returns False if
        cancelled (or a save failed). With a `prompt` (Komodo's title is
        then "Save Modified Files?") and `do_not_ask_pref`, a stored
        "All"/"None" answer skips the list."""
        dirty, documents = [], set()
        for e in editors:  # a split document is listed once
            key = e.docPointer() if isinstance(e, CodeEditor) else id(e)
            if e.modify() and key not in documents:
                documents.add(key)
                dirty.append(e)
        if not dirty:
            return True
        labels = [self._editor_display_path(e) for e in dirty]
        if prompt is None and do_not_ask_pref is None:
            dialog = SaveModifiedDialog(labels, self)
            selected = dialog.ask()
        else:
            selected = select_from_list(get_global_prefs(), "Save Modified Files?", prompt, labels,
                                        do_not_ask_pref, parent=self, yes_no_cancel=True,
                                        buttons=["Save", "Do Not Save", "Cancel"])
        if selected is None:
            return False
        return all(self._save_editor(dirty[i]) for i in selected)

    def _editor_display_path(self, editor):
        return editor.filepath or editor.tab_title

    def _browser_preview(self, browser_type=None, internal=None):
        """views-editor.p.xml viewPreview. A browser_type (the View in
        Browser button's menu) skips the open preview and uses that
        browser. `internal` (createInternalViewPreview: OTHER_GROUP or
        SAME_GROUP) always opens a new browser tab there."""
        editor = self._editor()
        if editor is None:
            return
        if not editor.filepath:
            QMessageBox.warning(self, "Komodo", f"You must save '{editor.tab_title}' before you can "
                                "preview it in the browser.")
            return
        if not self._offer_to_save([editor], "Save file before previewing?", "save_buffer_before_preview"):
            return
        existing = getattr(editor, "preview", None)
        if internal is not None:
            browser_type = "komodo"  # the browser setting is ignored
        elif browser_type is None and existing is not None and self.tabs.indexOf(existing) >= 0:
            self.tabs.setCurrentWidget(existing)
            existing.reload()
            return
        prefs = editor.prefs
        path = os.path.abspath(editor.filepath)
        saved = preview.remembered(prefs)
        if not browser_type and saved:
            browser_type = saved.get("preview_browser")
        if internal is not None:
            browser_type = "komodo"
        if saved and saved.get("preview_path"):
            preview_path = saved["preview_path"]
        else:
            dialog = preview.PickPreviewDialog(path, browser_type or None, parent=self)
            if not dialog.exec():
                return
            values = dialog.result_values()
            preview_path, browser_type = values["preview"], values["browserType"] or browser_type
            if values["remember"]:
                preview.remember(prefs, preview_path, browser_type)
        method, browser_path = preview.method_and_path(browser_type, prefs)
        if internal is not None:
            method = internal
        url = preview.to_url(preview_path)
        if method == preview.EXTERNAL:
            preview.open_external(url.toString(), browser_path)
            return
        view = preview.BrowserView(url, editor)
        group = self.tabs.group_of(editor)
        self.tabs.active = self.tabs.other_group(group) if method == preview.OTHER_GROUP else group
        index = self.tabs.addTab(view, view.tab_title)
        self._add_tab_close_button(view, index)
        self.tabs.setCurrentIndex(index)
        editor.preview = view

    def _reload_browser_preview(self):
        """do_cmd_reloadBrowserPreview."""
        current = self.tabs.currentWidget()
        target = current if isinstance(current, preview.BrowserView) else getattr(current, "preview", None)
        if target is not None and self.tabs.indexOf(target) >= 0:
            target.reload()

    def _can_reload_preview(self):
        current = self.tabs.currentWidget()
        if isinstance(current, preview.BrowserView):
            return True
        target = getattr(current, "preview", None)
        return target is not None and self.tabs.indexOf(target) >= 0

    def _doc_peers(self, editor):
        """The other views showing editor's document (a split view)."""
        if not isinstance(editor, CodeEditor):
            return []
        pointer = editor.docPointer()
        return [w for w in (self.tabs.widget(i) for i in range(self.tabs.count()))
                if w is not editor and isinstance(w, CodeEditor) and w.docPointer() == pointer]

    def _split_view(self):
        """views-multi.xml splitView: the current document in a second view
        in the other tab group (or that view, if there already is one)."""
        editor = self._editor()
        if editor is None:
            return
        peers = self._doc_peers(editor)
        if peers:
            self.tabs.setCurrentWidget(peers[0])
            QWidget.setFocus(peers[0])
            return
        clone = CodeEditor(self)
        clone.setDocPointer(editor.docPointer())
        clone.filepath = editor.filepath
        clone.use_prefs(editor.prefs)
        clone.toolbox_item = editor.toolbox_item
        clone.disk_md5 = editor.disk_md5
        clone.encoding, clone.use_bom = editor.encoding, editor.use_bom
        clone.setEOLMode(editor.eOLMode())
        language = editor.language_name()
        if language and not clone.set_komodo_language(language):
            clone.set_lexer_by_name(language)
        clone._rehighlight()  # margins and fold levels as the first view has them
        clone.guess_indentation()
        self.tabs.active = self.tabs.other_group(self.tabs.group_of(editor))
        index = self._add_editor_tab(clone, editor.tab_title)
        self.tabs.setTabToolTip(index, self.tabs.tabToolTip(self.tabs.indexOf(editor)))
        self.tabs.setCurrentIndex(index)
        clone.gotoPos(editor.currentPos())
        clone.setFirstVisibleLine(editor.firstVisibleLine())
        QWidget.setFocus(clone)

    def _move_view(self):
        """views-multi.xml moveView: the current view to the other group; a
        split document's view just closes, its other view stays."""
        widget = self.tabs.currentWidget()
        if widget is None:
            return
        peers = self._doc_peers(widget)
        if peers:
            self._close_tab(self.tabs.indexOf(widget), offer_to_save=False)
            self.tabs.setCurrentWidget(peers[0])
            return
        index = self.tabs.move_to_other_group(widget)
        self._add_tab_close_button(widget, index)  # removeTab dropped it
        QWidget.setFocus(widget)

    def _close_tab(self, index, offer_to_save=True):
        if index < 0:
            return False
        widget = self.tabs.widget(index)
        if widget is self._find_results_tab:
            # The results go back to the bottom pane, out of sight.
            label, results, glyph, _visible = widget.taken
            self.tabs.removeTab(index)
            widget.pane.add_widget("findresults_tabpanel", label, results, glyph, visible=False)
            self._find_results_tab = None
            widget.deleteLater()
            if self.tabs.count() == 0:
                self.open_quickstart()
            return True
        # views-editor.p.xml close: hookPreFileClose for the document's
        # last view.
        last_view = isinstance(widget, CodeEditor) and not self._doc_peers(widget)
        if offer_to_save and last_view and self.call_hooked_macros("trigger_preclose", widget):
            self.status_bar.showMessage("Macro interrupted file closing procedure.", 5000)
            return False
        # Another view of the same document (split view) keeps it open.
        if offer_to_save and not self._doc_peers(widget) and not self._offer_to_save_editor(widget):
            return False
        closed_path = widget.filepath
        self._history.view_closing(widget)
        # views-editor.p.xml close: the most recent view follows instead
        # of the neighbouring tab.
        follow = (self._view_history.next_most_recent()
                  if widget is self.tabs.currentWidget() and offer_to_save
                  and get_global_prefs().get("select_most_recent_buffer_on_buffer_close") else None)
        if self._ui_started() and not isinstance(widget, QuickStartView):
            addons.manager().emit("view_closed", self, widget)
        self.state_tool().view_closed(widget)
        if widget.filepath and not self._doc_peers(widget):
            # Closed without saving: the changes are discarded.
            autosave.remove(widget.filepath)
        if isinstance(widget, CodeEditor) and widget.filepath:
            self._store_view_settings(widget)
        if widget.filepath:
            # views-editor.p.xml closeUnconditionally: files enter the MRU
            # when their view closes.
            mru.add(get_global_prefs(), mru.FILE_LIST, remotefiles.abspath(widget.filepath))
            self._closed_tabs.note(widget.filepath)
        self.tabs.removeTab(index)
        self._view_history.view_closed(widget)
        widget.deleteLater()
        if self.tabs.count() == 0:
            self.open_quickstart()  # uilayout.updateViewDeck
        elif follow is not None and self.tabs.indexOf(follow) >= 0 and follow is not self.tabs.currentWidget():
            self._make_view_current(follow)
        if last_view:
            self.call_hooked_macros("trigger_postclose", closed_path)
        return True

    def _make_view_current(self, view):
        self.tabs.setCurrentWidget(view)
        QWidget.setFocus(view)

    def _advance_tab(self, step):
        """advanceSelectedTab(step, wrap) in the current tab group."""
        widget = self.tabs.currentWidget()
        if widget is None:
            return
        index = self.tabs.indexOf(widget)
        bar = self.tabs.tabBar(index)
        local = self.tabs.local_index(index)
        count = bar.count()
        for offset in range(1, count):
            candidate = (local + step * offset) % count
            if bar.isTabVisible(candidate):
                self.tabs.setCurrentIndex(self.tabs.global_index(bar, candidate))
                current = self.tabs.currentWidget()
                if current is not None:
                    QWidget.setFocus(current)
                return


def open_window(**kwargs):
    """ko.launch.newWindow / newWindowForIndex: another main window, shown,
    which goes away when closed."""
    window = MainWindow(**kwargs)
    window.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    window.show()
    return window

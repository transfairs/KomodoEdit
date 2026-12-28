"""perlapp.p.xul / perlapp.p.js: the Build Standalone Perl Application
window, and perlapp-fileadd.xul, the dialog for a bound file.

Tabs General, Modules, Files, Version, Library Paths and Extra set the
options; the command string below shows the command they make, run in
the script's directory. Build saves the files (save_before_perlapp) and
runs it in the Command Output tab; after a successful build Debug runs
the built program for Komodo debugging and Add to Toolbox saves the
command (with its script and target asked for) as a toolbox command.
Apply keeps the settings in the file's prefs, as Build does.

Komodo bugs not copied:
- Restore Defaults of the General tab stopped half way (it set a
  checkbox the dialog doesn't have) and kept "Overwrite existing build";
- selecting a module didn't enable its Delete: the name had to be typed;
- the Library Paths tab's lists failed on selection (gLibView), their
  and the icons' Delete buttons were never enabled or disabled, and
  Update on the Version tab without a selection failed;
- Edit... of a bound file browsed from no directory and stored an
  absolute path, Add... relative ones; both start in the script's
  directory now; the file dialog was titled "PDK Alert";
- Cancel in the "Save Modified Files" question closed the whole window,
  losing the changes not applied;
- Add to Toolbox was offered for any command other than the one last
  built successfully, never for that one; it is now offered for the
  command that built;
- the command string was written into an HTML frame as markup.
"""
import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QGridLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPlainTextEdit,
                               QPushButton, QStatusBar, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from qtedit.perldevkit import perlapp

TITLE = "Build Standalone Perl Application"
STATUS_READY = "Status: Ready to build"
FAILED_STYLE = "color: white; background-color: #0a246a;"


def _relative(path, base):
    """Relativized when inside `base` (commonprefix == base)."""
    if base and os.path.commonprefix([path, base]) == base:
        return os.path.relpath(path, base)
    return path


class FileAddDialog(QDialog):
    """perlapp-fileadd.xul: the file to bind and where it is extracted."""

    def __init__(self, source="", destination="", base_dir="", title="Add File", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.base_dir = base_dir
        self.pick_file = lambda start: QFileDialog.getOpenFileName(self, "Add File", start)[0]
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Enter the name of the file to be added"))
        row = QHBoxLayout()
        self.source = QLineEdit(source)
        self.source.setObjectName("sourceFile")
        row.addWidget(self.source, 1)
        browse = QPushButton("Browse...")
        browse.setObjectName("browseButton")
        browse.clicked.connect(self.browse)
        row.addWidget(browse)
        layout.addLayout(row)
        layout.addWidget(QLabel("Enter the relative extraction path of the file e.g. myLibrary.dll"))
        self.destination = QLineEdit(destination)
        self.destination.setObjectName("destinationFile")
        layout.addWidget(self.destination)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def browse(self):
        path = self.pick_file(self.base_dir)
        if not path:
            return
        self.source.setText(_relative(path, self.base_dir))
        self.destination.setText(os.path.basename(path))

    def accept(self):
        """onOk: both names are needed."""
        if not self.source.text() or not self.destination.text():
            return
        super().accept()

    def values(self):
        return self.source.text(), self.destination.text()


class StringList(QWidget):
    """A list of names or paths with Add, Delete and Delete All."""

    def __init__(self, title, column, add_label, add_tip, name, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel(title))
        self.list = QListWidget()
        self.list.setObjectName(name)
        self.list.setToolTip(column)
        layout.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.add_button = QPushButton(add_label)
        self.add_button.setObjectName(name + "Add")
        self.add_button.setToolTip(add_tip)
        self.delete_button = QPushButton("Delete")
        self.delete_button.setObjectName(name + "Delete")
        self.delete_all_button = QPushButton("Delete All")
        self.delete_all_button.setObjectName(name + "DeleteAll")
        row.addWidget(self.add_button)
        row.addWidget(self.delete_button)
        row.addStretch(1)
        row.addWidget(self.delete_all_button)
        layout.addLayout(row)

    def values(self):
        return [self.list.item(i).text() for i in range(self.list.count())]

    def set_values(self, values):
        self.list.clear()
        self.list.addItems(values)


class PerlAppDialog(QDialog):
    """The komodo_perlapp window for the main window's current file."""

    def __init__(self, window, version, tools, parent=None):
        super().__init__(parent or window)
        self.setWindowTitle(TITLE)
        self.setWindowFlag(Qt.WindowType.Window)
        self.setObjectName("perlapp-window")
        self.window_ = window
        self.version = min(version, perlapp.LAST_VERSION)
        self.tools = dict(tools)
        self.last_successful = ""
        self.added_to_toolbox = None
        self.building = False
        self.pick_folder = lambda start: QFileDialog.getExistingDirectory(self, "Select Folder", start)
        self.pick_file = lambda start: QFileDialog.getOpenFileName(self, "Add Icon", start)[0]
        self.edit_file_entry = self._edit_file_entry
        self.ask_overwrite = self._ask_overwrite
        self.ask_launch = None  # interpolate's ask (tests)
        editor = window._editor() if hasattr(window, "_editor") else None
        self.prefs = editor.prefs if editor is not None else None
        if self.prefs is None:
            from qtedit.prefs import PrefSet, get_global_prefs
            self.prefs = PrefSet(get_global_prefs())
        self.settings = perlapp.settings_from_prefs(self.prefs)
        self.version_info = dict(self.settings.get("versionInfo") or {})
        self.files = [dict(f) for f in self.settings.get("dataFiles") or []]
        self._build()
        self._load(editor)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, self.close)
        self.resize(640, 780)

    # -- layout -------------------------------------------------------------------------

    def _build(self):
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("pTabbox")
        self.tabs.addTab(self._general_tab(), "&General")
        self.tabs.addTab(self._modules_tab(), "&Modules")
        self.tabs.addTab(self._files_tab(), "&Files")
        self.tabs.addTab(self._version_tab(), "&Version")
        self.tabs.addTab(self._libs_tab(), "&Library Paths")
        self.tabs.addTab(self._extra_tab(), "&Extra")
        layout.addWidget(self.tabs, 2)
        self.command_label = QLabel("Command string")
        self.command_label.setObjectName("commandstringlabel")
        layout.addWidget(self.command_label)
        self.command_view = QPlainTextEdit()
        self.command_view.setObjectName("commandstring")
        self.command_view.setReadOnly(True)
        self.command_view.setMinimumHeight(30)
        layout.addWidget(self.command_view, 1)
        row = QHBoxLayout()
        self.toolbox_button = QPushButton("Add to Toolbox")
        self.toolbox_button.setObjectName("addToToolboxBtn")
        self.toolbox_button.setToolTip("Add run command to Toolbox using current parameters")
        self.toolbox_button.clicked.connect(self.add_to_toolbox)
        row.addWidget(self.toolbox_button)
        row.addStretch(1)
        self.build_button = QPushButton("&Build")
        self.build_button.setObjectName("buildBtn")
        self.build_button.setToolTip("Launch build phase")
        self.build_button.setDefault(True)
        self.build_button.clicked.connect(self.build)
        self.debug_button = QPushButton("&Debug")
        self.debug_button.setObjectName("debugBtn")
        self.debug_button.setToolTip("Debug built application")
        self.debug_button.setEnabled(False)
        self.debug_button.clicked.connect(self.debug)
        self.apply_button = QPushButton("&Apply")
        self.apply_button.setObjectName("applyBtn")
        self.apply_button.clicked.connect(self.apply)
        self.close_button = QPushButton("&Close")
        self.close_button.setObjectName("closeBtn")
        self.close_button.clicked.connect(self.close)
        for button in (self.build_button, self.debug_button, self.apply_button, self.close_button):
            row.addWidget(button)
        layout.addLayout(row)
        self.status_bar = QStatusBar()
        self.status_bar.setSizeGripEnabled(False)
        self.status = QLabel(STATUS_READY)
        self.status.setObjectName("status")
        self.status_bar.addWidget(self.status, 1)
        layout.addWidget(self.status_bar)

    def _general_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(QLabel("Enter the name of the script to build using the PDK"))
        self.scriptname = QLineEdit()
        self.scriptname.setObjectName("scriptname")
        self.scriptname.setToolTip("--script")
        self.scriptname.textEdited.connect(lambda _t: self.change_scriptname())
        layout.addWidget(self.scriptname)
        self.pdk_type = QComboBox()
        self.pdk_type.setObjectName("pdkType")
        for value, label in perlapp.TYPES:
            self.pdk_type.addItem(label, value)
        self.pdk_type.activated.connect(lambda _i: self.change_pdk_type(True))
        if perlapp.WINDOWS:
            layout.addWidget(QLabel("Build the script using"))
            layout.addWidget(self.pdk_type)
        else:
            self.pdk_type.hide()
        layout.addWidget(QLabel("Enter the name of target executable or control"))
        self.targetname = QLineEdit()
        self.targetname.setObjectName("targetname")
        self.targetname.setToolTip("--exe")
        self.targetname.textEdited.connect(lambda _t: self.update_command_string())
        layout.addWidget(self.targetname)
        layout.addWidget(QLabel("Dependencies"))
        self.dependencies = QComboBox()
        self.dependencies.setObjectName("dependencies")
        for value, label in perlapp.DEPENDENCIES:
            self.dependencies.addItem(label, value)
        self.dependencies.activated.connect(lambda _i: self.update_command_string())
        layout.addWidget(self.dependencies)
        grid = QGridLayout()
        self.verbose = self._checkbox("verbose", "Verbose build information", "--verbose")
        self.force = self._checkbox("forceOverwrite", "Overwrite existing build", "--force")
        self.hide_console = self._checkbox("hideConsole", "Hide console (for GUI applications)", "--gui")
        self.clean = self._checkbox("clean", "Delete temp files after each run", "--clean")
        grid.addWidget(self.verbose, 0, 0)
        grid.addWidget(self.force, 0, 1)
        grid.addWidget(self.hide_console, 1, 0)
        grid.addWidget(self.clean, 1, 1)
        layout.addLayout(grid)
        group = QGroupBox("Debugging")
        box = QVBoxLayout(group)
        self.debugging = QComboBox()
        self.debugging.setObjectName("debugging")
        for value, label in perlapp.DEBUGGING:
            self.debugging.addItem(label, value)
        self.debugging.activated.connect(lambda _i: self.change_debugging(True))
        box.addWidget(self.debugging)
        row = QHBoxLayout()
        row.addWidget(QLabel("Hostname"))
        self.hostname = QLineEdit()
        self.hostname.setObjectName("hostname")
        self.hostname.setToolTip("--debug <host>:...")
        self.hostname.textEdited.connect(lambda _t: self.update_command_string())
        row.addWidget(self.hostname)
        row.addWidget(QLabel("Port"))
        self.port = QLineEdit()
        self.port.setObjectName("port")
        self.port.setToolTip("--debug ...:<port>")
        self.port.textEdited.connect(lambda _t: self.update_command_string())
        row.addWidget(self.port)
        box.addLayout(row)
        layout.addWidget(group)
        layout.addStretch(1)
        restore = QHBoxLayout()
        restore.addStretch(1)
        button = QPushButton("Restore Defaults")
        button.setObjectName("genRestoreBtn")
        button.clicked.connect(self.restore_default_general)
        restore.addWidget(button)
        layout.addLayout(restore)
        return page

    def _checkbox(self, name, label, tip):
        box = QCheckBox(label)
        box.setObjectName(name)
        box.setToolTip(tip)
        box.toggled.connect(lambda _c: self.update_command_string())
        return box

    def _module_section(self, layout, description, list_name, field_name, add_tip):
        layout.addWidget(QLabel(description))
        modules = QListWidget()
        modules.setObjectName(list_name)
        layout.addWidget(modules, 1)
        layout.addWidget(QLabel("Module name (e.g. XML::Parser::Expat)"))
        field = QLineEdit()
        field.setObjectName(field_name)
        layout.addWidget(field)
        row = QHBoxLayout()
        add = QPushButton("Add")
        add.setToolTip(add_tip)
        delete = QPushButton("Delete")
        delete_all = QPushButton("Delete All")
        row.addWidget(add)
        row.addWidget(delete)
        row.addStretch(1)
        row.addWidget(delete_all)
        layout.addLayout(row)
        section = {"list": modules, "field": field, "add": add, "delete": delete, "delete_all": delete_all}
        field.textEdited.connect(lambda _t, s=section: self.change_module_name(s, True))
        modules.currentRowChanged.connect(lambda _r, s=section: self.module_selected(s))
        add.clicked.connect(lambda _c=False, s=section: self.add_module(s))
        delete.clicked.connect(lambda _c=False, s=section: self.delete_module(s))
        delete_all.clicked.connect(lambda _c=False, s=section: self.delete_all_modules(s))
        return section

    def _modules_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.extra_modules = self._module_section(
            layout, "Specify any extra modules that your script requires.", "extraModules", "moduleName",
            "--add ...")
        self.extra_modules["add"].setObjectName("addModule")
        self.extra_modules["delete"].setObjectName("deleteModule")
        self.extra_modules["delete_all"].setObjectName("modDeleteAllBtn")
        self.trim_modules = self._module_section(
            layout, "Specify any modules you wish to trim from the package", "trimModules", "trimmoduleName",
            "--trim ...")
        self.trim_modules["add"].setObjectName("addTrimModule")
        self.trim_modules["delete"].setObjectName("deleteTrimModule")
        self.trim_modules["delete_all"].setObjectName("modTrimDeleteAllBtn")
        return page

    def _files_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        text = QLabel("Specify any data files that your script requires. When the script is built and run, these "
                      "files will be extracted to a path relative to the executable.")
        text.setWordWrap(True)
        layout.addWidget(text)
        self.data_files = QTreeWidget()
        self.data_files.setObjectName("dataFiles")
        self.data_files.setRootIsDecorated(False)
        self.data_files.setHeaderLabels(["Source file", "Extracted file"])
        self.data_files.itemSelectionChanged.connect(self._update_file_buttons)
        layout.addWidget(self.data_files, 1)
        row = QHBoxLayout()
        self.add_file_button = QPushButton("Add...")
        self.add_file_button.setObjectName("addFile")
        self.add_file_button.setToolTip("--bind ...")
        self.add_file_button.clicked.connect(self.add_file)
        self.edit_file_button = QPushButton("Edit...")
        self.edit_file_button.setObjectName("editFile")
        self.edit_file_button.clicked.connect(self.edit_file)
        self.delete_file_button = QPushButton("Delete")
        self.delete_file_button.setObjectName("deleteFile")
        self.delete_file_button.clicked.connect(self.delete_file)
        delete_all = QPushButton("Delete All")
        delete_all.setObjectName("filesDeleteAllBtn")
        delete_all.clicked.connect(self.delete_all_files)
        for button in (self.add_file_button, self.edit_file_button, self.delete_file_button):
            row.addWidget(button)
        row.addStretch(1)
        row.addWidget(delete_all)
        layout.addLayout(row)
        return page

    def _version_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        text = QLabel("Specify the version info for your script. The information will be assembled into a VERINFO "
                      "resource and will be displayed to the user when they view the properties for your script in "
                      "Windows Explorer.")
        text.setWordWrap(True)
        layout.addWidget(text)
        self.version_tree = QTreeWidget()
        self.version_tree.setObjectName("versionInfo")
        self.version_tree.setRootIsDecorated(False)
        self.version_tree.setHeaderLabels(["Version field", "Value"])
        for name, label, _description in perlapp.VERSION_INFO:
            item = QTreeWidgetItem([label, ""])
            item.setData(0, Qt.ItemDataRole.UserRole, name)
            self.version_tree.addTopLevelItem(item)
        self.version_tree.currentItemChanged.connect(lambda *_a: self.version_selected())
        layout.addWidget(self.version_tree, 1)
        self.version_prompt = QLabel(perlapp.SELECT_VERSION_FIELD)
        self.version_prompt.setObjectName("versionFieldPrompt")
        self.version_prompt.setWordWrap(True)
        layout.addWidget(self.version_prompt)
        self.version_value = QLineEdit()
        self.version_value.setObjectName("versionInfoValue")
        layout.addWidget(self.version_value)
        row = QHBoxLayout()
        self.update_version_button = QPushButton("Update")
        self.update_version_button.setObjectName("updateVersionField")
        self.update_version_button.setToolTip('--info "..."')
        self.update_version_button.clicked.connect(self.update_version_field)
        self.clear_version_button = QPushButton("Use default")
        self.clear_version_button.setObjectName("clearVersionField")
        self.clear_version_button.clicked.connect(self.clear_version_field)
        restore = QPushButton("Restore Defaults")
        restore.setObjectName("versionRestoreBtn")
        restore.clicked.connect(self.restore_default_version_info)
        row.addWidget(self.update_version_button)
        row.addWidget(self.clear_version_button)
        row.addStretch(1)
        row.addWidget(restore)
        layout.addLayout(row)
        return page

    def _path_list(self, layout, title, column, add_tip, name, pick_dir):
        widget = StringList(title, column, "Add...", add_tip, name)
        widget.add_button.clicked.connect(lambda _c=False, w=widget, d=pick_dir: self.add_file_option(w, d))
        widget.delete_button.clicked.connect(lambda _c=False, w=widget: self.delete_file_option(w))
        widget.delete_all_button.clicked.connect(lambda _c=False, w=widget: self.delete_all_file_options(w))
        widget.list.currentRowChanged.connect(lambda _r, w=widget: self._update_path_buttons(w))
        layout.addWidget(widget, 1)
        return widget

    def _libs_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.libs = self._path_list(layout, "Specify lib directories to include", "Directory", "--lib ...", "libs",
                                    True)
        self.blibs = self._path_list(layout, "Specify blib directories to include", "Directory", "--blib ...",
                                     "blibs", True)
        return page

    def _extra_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.icons = self._path_list(layout, "Specify icon files to use", "Icon file", "--icon ...", "icons", False)
        layout.addWidget(QLabel("Specify any additional command-line parameters"))
        self.extras = QPlainTextEdit()
        self.extras.setObjectName("extras")
        self.extras.setFixedHeight(60)
        self.extras.textChanged.connect(self.update_command_string)
        layout.addWidget(self.extras)
        return page

    # -- loading ------------------------------------------------------------------------

    def _select(self, combo, value):
        index = combo.findData(value)
        combo.setCurrentIndex(index if index >= 0 else 0)

    def _load(self, editor):
        """onPerlAppLoad: the prefs, then the current file as the script."""
        self._loading = True
        s = self.settings
        self.scriptname.setText(s.get("scriptname", ""))
        self._select(self.pdk_type, s.get("pdkType", "app"))
        self.targetname.setText(s.get("targetname", ""))
        self._select(self.dependencies, s.get("dependencies", "freestanding"))
        self.verbose.setChecked(bool(s.get("verbose")))
        self.force.setChecked(bool(s.get("forceOverwrite")))
        self.hide_console.setChecked(bool(s.get("hideConsole")))
        self.clean.setChecked(bool(s.get("clean")))
        self._select(self.debugging, s.get("debugging", "none"))
        self.hostname.setText(str(s.get("hostname", "")))
        self.port.setText(str(s.get("port", "")))
        self.extras.setPlainText(s.get("extras", ""))
        self.extra_modules["list"].addItems(s.get("extraModules") or [])
        self.trim_modules["list"].addItems(s.get("trimModules") or [])
        self.libs.set_values(s.get("libs") or [])
        self.blibs.set_values(s.get("blibs") or [])
        self.icons.set_values(s.get("icons") or [])
        self._refresh_files()
        self._refresh_version_info()
        if editor is not None and editor.filepath:
            self.scriptname.setText(editor.filepath)
        self._disable_missing_types()
        self.change_pdk_type(False)
        self.change_debugging(False)
        for section in (self.extra_modules, self.trim_modules):
            self.change_module_name(section, False)
        self._update_file_buttons()
        for widget in (self.libs, self.blibs, self.icons):
            self._update_path_buttons(widget)
        self.version_tree.setCurrentItem(self.version_tree.topLevelItem(0))
        self.version_selected()
        self._loading = False
        self.update_command_string()

    def _disable_missing_types(self):
        """disableMissingItems: the build types whose tool is missing."""
        model = self.pdk_type.model()
        for index, (value, _label) in enumerate(perlapp.TYPES):
            item = model.item(index)
            if item is not None:
                item.setEnabled(bool(self.tools.get(value)))

    # -- the settings -------------------------------------------------------------------

    def pdk_type_value(self):
        return self.pdk_type.currentData() if perlapp.WINDOWS else "app"

    def current_settings(self):
        """The dialog's state as a "PDK" pref set."""
        s = dict(self.settings)
        s.update({
            "scriptname": self.scriptname.text(),
            "pdkType": self.pdk_type.currentData() or "app",
            "targetname": self.targetname.text(),
            "dependencies": self.dependencies.currentData(),
            "verbose": self.verbose.isChecked(),
            "forceOverwrite": self.force.isChecked(),
            "hideConsole": self.hide_console.isChecked(),
            "clean": self.clean.isChecked(),
            "debugging": self.debugging.currentData(),
            "hostname": self.hostname.text(),
            "port": self.port.text(),
            "extras": self.extras.toPlainText(),
            "extraModules": [self.extra_modules["list"].item(i).text()
                             for i in range(self.extra_modules["list"].count())],
            "trimModules": [self.trim_modules["list"].item(i).text()
                            for i in range(self.trim_modules["list"].count())],
            "dataFiles": [dict(f) for f in self.files],
            "libs": self.libs.values(),
            "blibs": self.blibs.values(),
            "icons": self.icons.values(),
            "versionInfo": dict(self.version_info),
        })
        return s

    def debugger_address(self):
        """getDebuggerAddress / getDebuggerPort: the proxy's client side
        when one is used, else Komodo's listener; localhost and 9000 by
        default."""
        from qtedit.debugger import listener
        from qtedit.perldevkit import launcher
        from qtedit.prefs import get_global_prefs
        address = launcher.debugger_address()
        if address is not None:
            return address
        port = listener.configured_port(get_global_prefs()) or perlapp.DEFAULT_DEBUGGER_PORT
        return "localhost", port

    def command(self):
        from qtedit.perldevkit import launcher
        settings = self.current_settings()
        kind = self.pdk_type_value()
        # The library only matters for Komodo debugging (generateHacksCommand).
        perllib = launcher.perl_dbgp_dir() if settings.get("debugging") == "localKomodo" else None
        return perlapp.Command(settings, self.tools.get(kind), self.version,
                               self.debugger_address(), perllib)

    def directory(self):
        return perlapp.script_dir(self.scriptname.text())

    # -- General ------------------------------------------------------------------------

    def change_scriptname(self):
        self.set_target_from_script(True)

    def set_target_from_script(self, update):
        self.targetname.setText(perlapp.target_from_script(self.scriptname.text(), self.pdk_type_value()))
        if update:
            self.update_command_string()

    def change_pdk_type(self, update):
        """changePDKType: Hide console is PerlApp's only."""
        if self.pdk_type_value() == "app":
            self.hide_console.setEnabled(True)
        else:
            self.hide_console.setEnabled(False)
            self.hide_console.setChecked(False)
        self.set_target_from_script(False)
        if update:
            self.update_command_string()

    def change_debugging(self, update):
        """changeDebuggingType: Komodo's listener's address, or one typed
        for another debugger."""
        mode = self.debugging.currentData()
        if mode == "localKomodo":
            host, port = self.debugger_address()
            self.hostname.setText(host)
            self.port.setText(str(port))
            self.hostname.setEnabled(False)
            self.port.setEnabled(False)
        elif mode == "other":
            self.hostname.setEnabled(True)
            self.port.setEnabled(True)
        else:
            self.hostname.setEnabled(False)
            self.port.setEnabled(False)
            self.hostname.setText(perlapp.DEFAULT_OTHER_HOST)
            self.port.setText(perlapp.DEFAULT_OTHER_PORT)
        if update:
            self.update_command_string()

    def restore_default_general(self):
        """restoreDefaultGeneral: the script and target stay."""
        self._loading = True
        defaults = perlapp.DEFAULTS
        self._select(self.pdk_type, defaults["pdkType"])
        self._select(self.dependencies, defaults["dependencies"])
        self.verbose.setChecked(defaults["verbose"])
        self.force.setChecked(defaults["forceOverwrite"])
        self.hide_console.setChecked(defaults["hideConsole"])
        self.clean.setChecked(defaults["clean"])
        self._select(self.debugging, defaults["debugging"])
        self.change_pdk_type(False)
        self.change_debugging(False)
        self._loading = False
        self.update_command_string()

    # -- Modules ------------------------------------------------------------------------

    @staticmethod
    def _names(section):
        modules = section["list"]
        return [modules.item(i).text() for i in range(modules.count())]

    def change_module_name(self, section, update):
        """changeModuleName: Add for a new name, Delete for a listed one
        (selected)."""
        name = section["field"].text()
        if not name:
            section["add"].setEnabled(False)
            section["delete"].setEnabled(False)
        else:
            names = self._names(section)
            index = names.index(name) if name in names else -1
            modules = section["list"]
            modules.blockSignals(True)
            modules.setCurrentRow(index)
            modules.blockSignals(False)
            section["add"].setEnabled(index == -1)
            section["delete"].setEnabled(index != -1)
        if update:
            self.update_command_string()

    def module_selected(self, section):
        item = section["list"].currentItem()
        if item is not None:
            section["field"].setText(item.text())
        self.change_module_name(section, False)

    def add_module(self, section):
        name = section["field"].text()
        if not name or name in self._names(section):
            return
        section["list"].addItem(name)
        section["field"].setText("")
        self.change_module_name(section, False)
        self.update_command_string()

    def delete_module(self, section):
        name = section["field"].text()
        names = self._names(section)
        if name not in names:
            return
        section["list"].takeItem(names.index(name))
        section["field"].setText("")
        section["list"].setCurrentRow(-1)
        self.change_module_name(section, False)
        self.update_command_string()

    def delete_all_modules(self, section):
        section["list"].clear()
        section["field"].setText("")
        self.change_module_name(section, False)
        self.update_command_string()

    # -- Files --------------------------------------------------------------------------

    def _refresh_files(self):
        self.data_files.clear()
        for entry in self.files:
            self.data_files.addTopLevelItem(QTreeWidgetItem([entry.get("sourceFile", ""),
                                                             entry.get("destinationFile", "")]))
        self._update_file_buttons()

    def _current_file_index(self):
        item = self.data_files.currentItem()
        if item is None or not item.isSelected():
            return -1
        return self.data_files.indexOfTopLevelItem(item)

    def _update_file_buttons(self):
        selected = self._current_file_index() != -1
        self.edit_file_button.setEnabled(selected)
        self.delete_file_button.setEnabled(selected)

    def _edit_file_entry(self, source, destination, title):
        """perlapp-fileadd.xul: (source, destination) or None."""
        dialog = FileAddDialog(source, destination, self.directory(), title, self)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return None
            return dialog.values()
        finally:
            dialog.deleteLater()

    def add_file(self):
        result = self.edit_file_entry("", "", "Add File")
        if result and result[0] and result[1]:
            self.files.append({"sourceFile": result[0], "destinationFile": result[1]})
            self._refresh_files()
            self.update_command_string()

    def edit_file(self):
        index = self._current_file_index()
        if index == -1:
            return
        entry = self.files[index]
        result = self.edit_file_entry(entry["sourceFile"], entry["destinationFile"], "Edit File")
        if result and result[0] and result[1]:
            self.files[index] = {"sourceFile": result[0], "destinationFile": result[1]}
            self._refresh_files()
            self.update_command_string()

    def delete_file(self):
        index = self._current_file_index()
        if index == -1:
            return
        del self.files[index]
        self._refresh_files()
        self.update_command_string()

    def delete_all_files(self):
        self.files = []
        self._refresh_files()
        self.update_command_string()

    # -- Version ------------------------------------------------------------------------

    def _refresh_version_info(self):
        for index in range(self.version_tree.topLevelItemCount()):
            item = self.version_tree.topLevelItem(index)
            value = self.version_info.get(item.data(0, Qt.ItemDataRole.UserRole))
            item.setText(1, perlapp.USE_DEFAULT if value is None else value)

    def _current_version_field(self):
        item = self.version_tree.currentItem()
        return item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None

    def version_selected(self):
        name = self._current_version_field()
        if name is None:
            self.version_prompt.setText(perlapp.SELECT_VERSION_FIELD)
            self.version_value.setText("")
            for widget in (self.clear_version_button, self.update_version_button, self.version_value):
                widget.setEnabled(False)
            return
        description = next(d for n, _label, d in perlapp.VERSION_INFO if n == name)
        self.version_prompt.setText(description)
        value = self.version_info.get(name)
        self.version_value.setText("" if value is None else value)
        for widget in (self.clear_version_button, self.update_version_button, self.version_value):
            widget.setEnabled(True)

    def update_version_field(self):
        name = self._current_version_field()
        if name is None:
            return
        self.version_info[name] = self.version_value.text()
        self._refresh_version_info()
        self.update_command_string()

    def clear_version_field(self):
        name = self._current_version_field()
        if name is None:
            return
        self.version_info.pop(name, None)
        self._refresh_version_info()
        self.version_selected()
        self.update_command_string()

    def restore_default_version_info(self):
        self.version_info = {}
        self._refresh_version_info()
        self.version_selected()
        self.update_command_string()

    # -- Library Paths and icons --------------------------------------------------------

    def _update_path_buttons(self, widget):
        widget.delete_button.setEnabled(widget.list.currentRow() != -1)

    def add_file_option(self, widget, pick_dir):
        """addFileOption: a directory as chosen, or an icon file
        relativized to the script's directory."""
        directory = self.directory()
        if pick_dir:
            path = self.pick_folder(directory)
        else:
            path = self.pick_file(directory)
            if path:
                path = _relative(path, directory)
        if path:
            widget.list.addItem(path)
            self._update_path_buttons(widget)
            self.update_command_string()

    def delete_file_option(self, widget):
        row = widget.list.currentRow()
        if row == -1:
            return
        widget.list.takeItem(row)
        widget.list.setCurrentRow(-1)
        self._update_path_buttons(widget)
        self.update_command_string()

    def delete_all_file_options(self, widget):
        widget.list.clear()
        self._update_path_buttons(widget)
        self.update_command_string()

    # -- the command --------------------------------------------------------------------

    _loading = False

    def update_command_string(self):
        """updateCommandString: the command, the post-build buttons and
        the status."""
        if self._loading:
            return
        command = self.command()
        text = command.text()
        self.command_label.setText(f"Command string (executed in the '{self.directory()}' directory):")
        self.command_view.setPlainText(text)
        built = bool(self.last_successful) and text == self.last_successful
        self.debug_button.setEnabled(built and self.debugging.currentData() == "localKomodo")
        self.toolbox_button.setEnabled(built and self.added_to_toolbox != text)
        self.set_status(command.status())

    def set_status(self, text, failed=False):
        self.status.setText(text)
        self.status.setStyleSheet(FAILED_STYLE if failed else "")

    def save_prefs(self):
        """savePrefs: the file's "PDK" pref set."""
        self.settings = self.current_settings()
        perlapp.save_settings(self.prefs, self.settings)

    def apply(self):
        self.save_prefs()

    def short_name(self):
        """generateShortName: the command and the script."""
        return self.command().text() + " " + self.scriptname.text()

    def _ask_overwrite(self, target):
        from qtedit import dialogs
        from qtedit.prefs import get_global_prefs
        prompt = f"The file '{target}' already exists. Do you wish to overwrite it?"
        return dialogs.custom_buttons(get_global_prefs(), prompt, ["Yes", "Yes, enable checkbox", "Cancel"],
                                      "Yes, enable checkbox", parent=self)

    def build(self):
        """build(): saved files, the overwrite question, then the command
        in the Command Output tab."""
        if self.building:
            return False
        self.set_status("Status: Building...")
        offer = getattr(self.window_, "_offer_to_save", None)
        if offer is not None:
            tabs = self.window_.tabs
            editors = [tabs.widget(i) for i in range(tabs.count())]
            if not offer(editors, "Save Modified Files Before Building Perl application", perlapp.SAVE_BEFORE_PREF):
                self.update_command_string()
                return False
        extra = []
        target = self.targetname.text()
        if target and os.path.exists(os.path.join(self.directory(), target)) and not self.force.isChecked():
            response = self.ask_overwrite(target)
            if not response or response == "Cancel":
                self.update_command_string()
                return False
            if response == "Yes, enable checkbox":
                self.force.setChecked(True)
            else:
                extra = self.command().force_args()
        self.save_prefs()
        command = self.command()
        text = command.for_interpolation()
        if extra:
            text += " " + " ".join(extra)
        runner = getattr(self.window_, "_runner", None)
        if runner is None:
            return False
        self.building = True
        built_text = command.text()

        def finished(code):
            try:
                runner.finished.disconnect(finished)
            except (RuntimeError, TypeError):
                pass
            self.build_finished(code, built_text)
        runner.finished.connect(finished)
        name = self.short_name().replace("%", "%%")
        if not runner.command(text, cwd=self.directory().replace("%", "%%"), name=name):
            runner.finished.disconnect(finished)
            self.building = False
            self.build_finished(-1, built_text)
            return False
        return True

    def build_finished(self, code, built_text):
        """buildCallback."""
        self.building = False
        if code != 0:
            self.last_successful = ""
            self.update_command_string()
            self.set_status("Status: Build was NOT successful.  See Command Output tab for details.", failed=True)
            return
        self.last_successful = built_text
        self.added_to_toolbox = None
        self.update_command_string()
        if self.debugging.currentData() == "localKomodo":
            self.set_status("Status: Build was Successful.  Ready to debug.")
        else:
            self.set_status("Status: Build was Successful.")

    def add_to_toolbox(self):
        """addToToolbox: the command with its script and target asked
        for, run in a directory asked for."""
        command = self.command()
        add = getattr(self.window_, "add_command_to_toolbox", None)
        if add is None:
            return False
        name = f"{command.tool} {os.path.basename(self.scriptname.text())}"
        add(command.for_interpolation(insert_ask=True),
            {"cwd": f"%(ask:Directory:{self.directory()})", "name": name})
        self.added_to_toolbox = command.text()
        self.toolbox_button.setEnabled(False)
        return True

    def debug(self):
        """debug(): the built program run for Komodo debugging, with the
        directory and arguments asked for (PerlApp's)."""
        from qtedit import interpolate, run
        from qtedit.debugger import listener, proxy
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
        target = self.targetname.text()
        command = '"' + target.replace("%", "%%") + '"'
        cwd = ""
        if self.pdk_type_value() == "app":
            self.set_status("Status: Getting parameters...")
            try:
                strings = interpolate.interpolate([f"%(ask:Start In:{self.directory()})", " %(ask:Arguments:)"],
                                                  [], "Launch Options", prefs, self, self.ask_launch)
            except interpolate.InterpolationCancelled:
                self.update_command_string()
                return False
            except interpolate.InterpolationError as exc:
                self.update_command_string()
                from qtedit import dialogs
                dialogs.alert(prefs, f"Could not understand:{exc}", parent=self)
                return False
            cwd = strings[0].replace("%", "%%")
            command += strings[2].replace("%", "%%")
        env = ""
        if prefs.get(proxy.ENABLED_PREF):
            key = (prefs.get(proxy.KEY_PREF) or "").strip() or proxy.default_key()
            env = f"DBGP_IDEKEY={key}"
        self.set_status("Status: Starting debugger...")
        current = listener.listener()
        if not current.is_listening():
            current.start(listener.configured_port(prefs), bool(prefs.get(listener.REMOTE_PREF)))
        runner = getattr(self.window_, "_runner", None)
        if runner is None:
            return False
        result = runner.command(command, cwd=cwd, env=env, openOutputWindow=False, runIn=run.OUTPUT_WINDOW,
                                name="Input Parameters For Application")
        self.activateWindow()
        return result

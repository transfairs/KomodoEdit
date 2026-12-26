"""Komodo IDE's project wizard (projectwizard/content/dialog/
projectWizard.xul/.js/.less), and the wizard frame the State Tool's
platform wizard shares with it.

Pages: Project Properties (name, location, language, framework, the
ActiveState Platform section), Project Content (version control with
Initialize New Repository or Clone URL, a folder template, the command
to run) and Create Project (creator.py's steps, then "Open Project").
A location that exists and isn't empty skips Project Content.
"""
import os
import time

from PySide6.QtCore import QDir, Qt
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QCompleter, QDialog, QFileDialog,
                               QFileSystemModel, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QPushButton, QRadioButton, QStackedWidget,
                               QToolButton, QToolTip, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from qtedit.projectwizard import creator as creator_module
from qtedit.projectwizard import defaults

TITLE = "Komodo Project Wizard"
PROJECTS_DIR_PREF = "projects-dir"
FRAMEWORKS_PREF = "knownFrameworks"
PLATFORM_PREF = "KomodoPlatformProjects"

# projectWizard.properties
GRP_INFORMATION = "Information"
GRP_TECHNOLOGY = "Technology"
GRP_PLATFORM = "ActiveState Platform Integration"
ADD_RUNTIME = "Add a runtime environment to my project"
CHOOSE_DESTINATION = "Choose a Destination"
DESTINATION = "Destination:"
VISIBILITY = "Visibility:"
PUBLIC = "Public"
PRIVATE = "Private"
NO_ORGS = "No organizations available"
NEW = "New!"
SUPPORTED_LANGS = "Select {} to enable platform integration"
ALREADY_A_PROJECT = ("Your project is already platform enabled.  You project will automatically activate when "
                     "you complete the steps in this wizard.")
PLATFORM_DESC = ("Set up a virtualized and sandboxed runtime environment that you can easily share with team "
                 "mates and use on CI/CD environments, production servers, etc.")
PLATFORM_LINK = "https://activestate.com/products/platform"
PLATFORM_LINK_TEXT = "Learn more about the ActiveState Platform"
VISIBILITY_HELP = ("Public project runtimes can be viewed by anyone using the ActiveState platform.\n"
                   "Private project runtimes are only viewable by you and members of your organization.\n"
                   "Free accounts can only create public projects.")
# projectWizard.js
PATH_IS_FILE = "You entered the path to a file.  Please enter a path to a directory instead."
PATH_INVALID = "The path specified is invalid.  Please choose a new path."
CHOOSE_ORG = "Please choose an organization to continue."
MISSING_NAME_OR_DIR = "Missing project Name or Location"
RUN_COMMAND_NOTE = ("This command will be ran in the project folder after it has been created and after the "
                    "template (if selected) has been imported.")
WARNING_STYLE = "color: #e69500;"
OK_STYLE = "color: #2e7d32;"

# Languages that have strong associations with one another.
LANGUAGE_ASSOC = {
    "CSS": ["HTML", "HTML5", "Less", "SCSS"],
    "Less": ["HTML", "HTML5", "CSS", "SCSS"],
    "SCSS": ["HTML", "HTML5", "Less", "CSS"],
    "HTML": ["HTML5", "JavaScript", "CSS", "SCSS", "Less"],
    "HTML5": ["HTML", "JavaScript", "CSS", "SCSS", "Less"],
    "JavaScript": ["HTML", "HTML5"],
    "AngularJS": ["HTML", "HTML5", "JavaScript"],
    "CoffeeScript": ["JavaScript", "Node.js"],
    "LaravelBlade": ["PHP"],
    "Python": ["Python3", "Django"],
    "Python3": ["Python", "Django"],
    "Django": ["Python", "Python3"],
}


def _prefs():
    from qtedit.prefs import get_global_prefs
    return get_global_prefs()


def default_projects_dir():
    """bootstrap.js: ~/Workspace when the pref is empty."""
    return os.path.join(os.path.expanduser("~"), "Workspace")


def projects_dir(prefs=None):
    prefs = prefs if prefs is not None else _prefs()
    return prefs.get(PROJECTS_DIR_PREF, "") or default_projects_dir()


def known_frameworks(prefs=None):
    """The knownFrameworks pref (a dict like defaults.KNOWN_FRAMEWORKS),
    else Komodo's."""
    prefs = prefs if prefs is not None else _prefs()
    value = prefs.get(FRAMEWORKS_PREF, None)
    return value if isinstance(value, dict) and value else defaults.KNOWN_FRAMEWORKS


def platform_projects(prefs=None):
    prefs = prefs if prefs is not None else _prefs()
    value = prefs.get(PLATFORM_PREF, None)
    return value if isinstance(value, dict) and value else defaults.PLATFORM_PROJECTS


def associated_languages(language):
    return [language] + LANGUAGE_ASSOC.get(language, []) if language else []


def frameworks_for(language, prefs=None):
    """updateFrameworkSelection: the frameworks of the language and its
    associated ones, sorted."""
    languages = associated_languages(language)
    frameworks = known_frameworks(prefs)
    return [name for name in sorted(frameworks) if frameworks[name].get("language") in languages]


def platform_is_new(prefs=None, now_ms=None):
    """The "New!" before the platform section's title: until the
    platform_not_new date."""
    prefs = prefs if prefs is not None else _prefs()
    try:
        until = int(prefs.get("platform_not_new", "1609372800000") or 0)
    except (TypeError, ValueError):
        return False
    return (now_ms if now_ms is not None else time.time() * 1000) < until


def platform_title(title, prefs=None):
    return f"{NEW}  {title}" if platform_is_new(prefs) else title


def folder_templates(window):
    """findToolsAsync("", .., "folder_template"): the folder templates of
    the toolbox and the open projects' toolboxes, by name:
    [{name, author, license, language, url}]."""
    from qtedit.toolbox import model as toolbox_model
    roots = []
    root = getattr(window, "_toolbox_root", None)
    if root:
        roots.append(root)
    for project in getattr(window, "_projects", []) or []:
        roots.append(os.path.join(project.base_dir, ".komodotools"))
    found = []
    for root in roots:
        for item in toolbox_model.iter_items(toolbox_model.scan_toolbox(root)):
            if item.type != toolbox_model.FOLDER_TEMPLATE:
                continue
            found.append({"name": item.name, "author": str(item.data.get("author", "") or ""),
                          "license": str(item.data.get("license", "") or ""), "language": item.language,
                          "url": item.value.strip(), "path": item.path})
    return sorted(found, key=lambda t: t["name"].lower())


def scc_choices():
    """The version control menulist: the systems that can check out."""
    from qtedit import scc_ui
    from qtedit.scc_backends import base
    scc_ui.register_backends()
    return [(b.name, b.label) for b in base.backends() if "checkout" in b.supported_commands]


def state_controller(window):
    if hasattr(window, "state_tool"):
        return window.state_tool()
    from qtedit.state.controller import StateTool
    controller = getattr(window, "_wizard_state_tool", None)
    if controller is None:
        controller = StateTool(window)
        window._wizard_state_tool = controller
    return controller


def warning_label(text):
    label = QLabel(text)
    label.setStyleSheet(WARNING_STYLE)
    label.setWordWrap(True)
    label.hide()
    return label


def help_button(text, parent=None):
    """The visibility help icon: its lines in a tooltip, also on click."""
    button = QToolButton(parent)
    button.setText("?")
    button.setAutoRaise(True)
    button.setToolTip(text)
    button.setObjectName("visibility-help-icon")
    button.setCursor(Qt.CursorShape.WhatsThisCursor)
    button.clicked.connect(lambda: QToolTip.showText(button.mapToGlobal(button.rect().bottomRight()), text, button))
    return button


class WizardDialog(QDialog):
    """The XUL wizard: a page at a time with its title, Back, Next,
    Finish and Cancel. Subclasses decide the next page, what Next and
    Finish are labelled, and whether one can advance."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlag(Qt.WindowType.Window, True)
        layout = QVBoxLayout(self)
        self.title_label = QLabel("")
        font = self.title_label.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.2)
        self.title_label.setFont(font)
        layout.addWidget(self.title_label)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(line)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.back_button = QPushButton("< Back")
        self.next_button = QPushButton("Next >")
        self.finish_button = QPushButton("Finish")
        self.cancel_button = QPushButton("Cancel")
        for button in (self.back_button, self.next_button, self.finish_button, self.cancel_button):
            button.setAutoDefault(False)
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.back_button.clicked.connect(self.back)
        self.next_button.clicked.connect(self.advance)
        self.finish_button.clicked.connect(self.finish)
        self.cancel_button.clicked.connect(self.reject)
        self.titles = []
        self.history = []
        self.locked = False  # the creator runs: no Back, Cancel or closing
        self.finish_enabled = True

    def add_page(self, title, widget):
        self.titles.append(title)
        self.stack.addWidget(widget)
        return self.stack.count() - 1

    def current(self):
        return self.stack.currentIndex()

    def last(self):
        return self.stack.count() - 1

    # What subclasses decide.
    def next_index(self, index):
        return index + 1

    def can_advance(self, index):
        return True

    def next_label(self, index):
        return "Next >"

    def finish_label(self):
        return "Finish"

    def page_shown(self, index):
        pass

    def show_page(self, index):
        self.stack.setCurrentIndex(index)
        self.title_label.setText(self.titles[index])
        self.page_shown(index)
        self.update_buttons()

    def update_buttons(self):
        index = self.current()
        on_last = index == self.last()
        self.back_button.setEnabled(bool(self.history) and not self.locked)
        self.cancel_button.setEnabled(not self.locked)
        self.next_button.setVisible(not on_last)
        self.next_button.setText(self.next_label(index))
        self.next_button.setEnabled(not on_last and self.can_advance(index))
        self.next_button.setDefault(not on_last)
        self.finish_button.setVisible(on_last)
        self.finish_button.setText(self.finish_label())
        self.finish_button.setEnabled(on_last and self.finish_enabled and not self.locked)

    def advance(self):
        index = self.current()
        if index == self.last() or not self.can_advance(index):
            return
        self.history.append(index)
        self.show_page(self.next_index(index))

    def back(self):
        if self.history and not self.locked:
            self.show_page(self.history.pop())

    def finish(self):
        self.accept()

    def reject(self):
        if not self.locked:
            super().reject()

    def closeEvent(self, event):
        if self.locked:
            event.ignore()
            return
        super().closeEvent(event)


class DirectoryField(QWidget):
    """The "filepath" field for a directory: a text field completing
    directories, and a button to browse for one."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit()
        model = QFileSystemModel(self)
        model.setFilter(QDir.Filter.AllDirs | QDir.Filter.NoDotAndDotDot)
        model.setRootPath("")
        completer = QCompleter(model, self)
        completer.setMaxVisibleItems(10)
        self.edit.setCompleter(completer)
        layout.addWidget(self.edit, 1)
        self.browse_button = QToolButton()
        self.browse_button.setText("...")
        self.browse_button.clicked.connect(self.browse)
        layout.addWidget(self.browse_button)

    def browse(self, ask=None):
        start = self.edit.text() or os.path.expanduser("~")
        while start and not os.path.isdir(start):
            parent = os.path.dirname(start)
            if parent == start:
                break
            start = parent
        path = (ask or (lambda s: QFileDialog.getExistingDirectory(self, "Location", s)))(start)
        if path:
            self.edit.setText(path)
            self.edit.textEdited.emit(path)

    def value(self):
        return self.edit.text()

    def set_value(self, text):
        self.edit.setText(text)


class PlatformSection(QWidget):
    """The ActiveState Platform group's fields: the destination (your
    account, then your organizations, from `state auth` and `state
    organizations`), the visibility (Private only where the destination
    may have private projects)."""

    VISIBILITY_ROW = 20

    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.state = state
        self.orgs = {}  # value -> {label, value, private}
        self.user = None
        self.loaded = False
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel(DESTINATION), 0, 0)
        self.organizations = QComboBox()
        self.organizations.setObjectName("organizationList")
        layout.addWidget(self.organizations, 0, 1)
        self.invalid_org = warning_label(CHOOSE_ORG)
        layout.addWidget(self.invalid_org, 1, 1)
        self._next_row = 2
        layout.addWidget(QLabel(VISIBILITY), self.VISIBILITY_ROW, 0, Qt.AlignmentFlag.AlignTop)
        box = QVBoxLayout()
        self.visibility = QButtonGroup(self)
        self.public_radio = QRadioButton(PUBLIC)
        self.private_radio = QRadioButton(PRIVATE)
        self.public_radio.setChecked(True)
        self.private_radio.setEnabled(False)
        for button in (self.public_radio, self.private_radio):
            self.visibility.addButton(button)
            box.addWidget(button)
        row = QHBoxLayout()
        row.addLayout(box)
        row.addWidget(help_button(VISIBILITY_HELP), 0, Qt.AlignmentFlag.AlignTop)
        row.addStretch(1)
        layout.addLayout(row, self.VISIBILITY_ROW, 1)
        layout.setColumnStretch(1, 1)
        self.fields_enabled = True
        self.fill()
        self.organizations.activated.connect(lambda _i: self.update_visibility())

    def fill(self, select=None):
        """populateMenu: the initial "Choose a Destination", then the
        destinations (your account first)."""
        current = select if select is not None else self.organization()
        self.organizations.blockSignals(True)
        self.organizations.clear()
        self.organizations.addItem(CHOOSE_DESTINATION, None)
        self.organizations.model().item(0).setEnabled(False)
        others = [o for k, o in self.orgs.items() if not self.user or k != self.user["value"]]
        entries = ([self.user] if self.user else []) + others
        if self.loaded and not entries:
            self.organizations.addItem(NO_ORGS, None)
            self.organizations.model().item(1).setEnabled(False)
        for entry in entries:
            self.organizations.addItem(entry["label"], entry["value"])
        index = self.organizations.findData(current) if current else -1
        self.organizations.setCurrentIndex(max(index, 0))
        self.organizations.blockSignals(False)
        self.update_visibility()

    def load(self, on_change=None):
        """state.organizations and state.getUser, in the background."""
        if not self.state.installed():
            return False
        from qtedit.state import tool
        pending = {"count": 2}

        def finished():
            pending["count"] -= 1
            if pending["count"] == 0:
                self.loaded = True
                self.fill()
            if on_change is not None:
                on_change()

        def orgs_done(result):
            if result.ok:
                for org in tool.organizations_from(tool.load_json(result.stdout)):
                    self.orgs[org["value"]] = {"label": org["name"] + " (Organization)", "value": org["value"],
                                               "private": org["private"]}
                self.fill()
            else:
                self.state.report_failure("organizations", result)
            finished()

        def user_done(result):
            user = tool.user_from(tool.load_json(result.stdout)) if result.ok else None
            if user is not None:
                self.user = {"label": user["name"] + " (Your Account)", "value": user["value"],
                             "private": user["private"]}
                self.fill(select=user["value"])
            elif not result.ok:
                self.state.report_failure("user", result)
            finished()
        self.state.start(tool.ORGANIZATIONS, orgs_done)
        self.state.start(tool.AUTH, user_done)
        return True

    def add_row(self, label, widget):
        """A row between the destination and the visibility."""
        layout = self.layout()
        if label is not None:
            layout.addWidget(QLabel(label), self._next_row, 0)
        layout.addWidget(widget, self._next_row, 1)
        self._next_row += 1
        return widget

    def organization(self):
        return self.organizations.currentData() or ""

    def entry(self, value):
        if self.user and self.user["value"] == value:
            return self.user
        return self.orgs.get(value)

    def private_allowed(self):
        entry = self.entry(self.organization())
        return bool(entry and entry.get("private"))

    def update_visibility(self):
        """updateVisibility."""
        allowed = self.private_allowed()
        self.private_radio.setEnabled(allowed and self.fields_enabled)
        if not allowed:
            self.public_radio.setChecked(True)

    def private(self):
        return self.private_radio.isChecked()

    def set_fields_enabled(self, enabled):
        self.fields_enabled = enabled
        self.organizations.setEnabled(enabled)
        self.public_radio.setEnabled(enabled)
        self.private_radio.setEnabled(enabled and self.private_allowed())


def platform_description(parent=None):
    """createPlatformDesc's text and link."""
    box = QWidget(parent)
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    text = QLabel(PLATFORM_DESC)
    text.setWordWrap(True)
    layout.addWidget(text)
    link = QLabel(f'<a href="{PLATFORM_LINK}">{PLATFORM_LINK_TEXT}</a>')
    link.setOpenExternalLinks(True)
    layout.addWidget(link)
    return box


class ProjectWizard(WizardDialog):
    """projectWizard.js."""

    START, BOOTSTRAP, LOADING = 0, 1, 2

    def __init__(self, window, parent=None):
        super().__init__(parent if parent is not None else window)
        self.window = window
        self.setWindowTitle(TITLE)
        self.resize(650, 600)
        self.prefs = _prefs()
        self.state = state_controller(window)
        self.dir_changed_by_user = False
        self.cmd_changed_by_user = False
        self.is_platform_project = False
        self.is_supported_language = False
        self.project_path = None
        self.add_page("Project Properties", self._start_page())
        self.add_page("Project Content", self._bootstrap_page())
        self.page = creator_module.CreatePage()
        self.add_page("Create Project", self.page)
        self.creator = creator_module.Creator(self.page, self)
        self.creator.started.connect(self._creator_started)
        self.creator.finished.connect(self._creator_finished)
        self.finish_enabled = False
        self.show_page(self.START)
        self.platform.load(self.validate)
        self.update_wizard_state()
        self.name.setFocus()

    # Project Properties --------------------------------------------------------------

    def _start_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        group = QGroupBox(GRP_INFORMATION)
        grid = QGridLayout(group)
        grid.addWidget(QLabel("Name:"), 0, 0)
        self.name = QLineEdit()
        self.name.setObjectName("name")
        self.name.textEdited.connect(self._name_edited)
        grid.addWidget(self.name, 0, 1)
        grid.addWidget(QLabel("Location:"), 1, 0)
        self.dir = DirectoryField()
        self.dir.set_value(projects_dir(self.prefs))
        self.dir.edit.textEdited.connect(self._dir_edited)
        grid.addWidget(self.dir, 1, 1)
        self.invalid_missing = warning_label(MISSING_NAME_OR_DIR)
        self.invalid_is_file = warning_label(PATH_IS_FILE)
        self.invalid_path = warning_label(PATH_INVALID)
        for row, label in enumerate((self.invalid_missing, self.invalid_is_file, self.invalid_path), 2):
            grid.addWidget(label, row, 1)
        grid.setColumnStretch(1, 1)
        layout.addWidget(group)

        group = QGroupBox(GRP_TECHNOLOGY)
        grid = QGridLayout(group)
        grid.addWidget(QLabel("Language:"), 0, 0)
        from qtedit.language_menu import LanguageList
        self.languages = LanguageList(defaults=("None",), default_values=("",), prefs=self.prefs)
        self.languages.setValue("")
        self.languages.valueChanged.connect(self._language_changed)
        grid.addWidget(self.languages, 0, 1)
        grid.addWidget(QLabel("Framework:"), 1, 0, Qt.AlignmentFlag.AlignTop)
        self.frameworks = QListWidget()
        self.frameworks.setObjectName("frameworks")
        self.frameworks.setMaximumHeight(self.fontMetrics().lineSpacing() * 6 + 8)
        self.frameworks.setEnabled(False)
        grid.addWidget(self.frameworks, 1, 1)
        grid.setColumnStretch(1, 1)
        layout.addWidget(group)
        self.update_framework_selection()

        self.platform_group = QGroupBox(platform_title(GRP_PLATFORM, self.prefs))
        box = QVBoxLayout(self.platform_group)
        box.addWidget(platform_description())
        self.platform_help = QLabel("")
        self.platform_help.setWordWrap(True)
        self.platform_help.setStyleSheet(OK_STYLE)
        box.addWidget(self.platform_help)
        self.add_runtime = QCheckBox(ADD_RUNTIME)
        self.add_runtime.toggled.connect(self._add_runtime_toggled)
        box.addWidget(self.add_runtime)
        self.platform = PlatformSection(self.state)
        self.platform.organizations.activated.connect(lambda _i: self.validate())
        box.addWidget(self.platform)
        layout.addWidget(self.platform_group)
        layout.addStretch(1)
        self.disable_platform_section()
        return page

    def _name_edited(self, _text):
        """onNameFieldElemInput: the location follows the name until the
        location is edited."""
        if not self.dir_changed_by_user:
            self.dir.set_value(os.path.join(projects_dir(self.prefs), self.name.text()))
        self.update_wizard_state()

    def _dir_edited(self, _text):
        self.dir_changed_by_user = True
        self.update_wizard_state()

    def _language_changed(self, value):
        self.frameworks.setEnabled(bool(value))
        self.is_supported_language = bool(value) and value in platform_projects(self.prefs)
        self.update_framework_selection()
        self.update_wizard_state()

    def update_framework_selection(self):
        self.frameworks.clear()
        item = QListWidgetItem("None")
        item.setData(Qt.ItemDataRole.UserRole, "")
        self.frameworks.addItem(item)
        for name in frameworks_for(self.languages.value(), self.prefs):
            item = QListWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, name)
            self.frameworks.addItem(item)

    def framework(self):
        item = self.frameworks.currentItem()
        return (item.data(Qt.ItemDataRole.UserRole) or "") if item is not None else ""

    def _add_runtime_toggled(self, checked):
        if checked and not self.state.installed():
            # The destinations load once it is installed.
            self.state.offer_install(callback=self.install_done)
        self.toggle_platform_options()
        self.validate()

    def install_done(self):
        self.platform.load(self.validate)

    def toggle_platform_options(self):
        self.platform.set_fields_enabled(self.add_runtime.isChecked() and self.add_runtime.isEnabled())
        self.platform.update_visibility()

    def disable_platform_section(self):
        self.platform_help.show()
        self.add_runtime.setEnabled(False)
        self.add_runtime.setChecked(False)
        self.toggle_platform_options()

    def enable_platform_section(self):
        self.platform_help.hide()
        self.add_runtime.setEnabled(True)
        self.toggle_platform_options()

    def update_platform_help(self):
        if self.is_platform_project:
            self.platform_help.setText(ALREADY_A_PROJECT)
        else:
            self.platform_help.setText(SUPPORTED_LANGS.format(", ".join(platform_projects(self.prefs))))

    def location_has_content(self):
        path = self.dir.value()
        try:
            return os.path.isdir(path) and bool(os.listdir(path))
        except OSError:
            return False

    def update_wizard_state(self):
        """updateWizardState."""
        from qtedit.state import tool
        self.is_platform_project = tool.config_file(self.dir.value()) is not None if self.dir.value() else False
        if self.location_has_content():
            self.invalid_is_file.hide()
        if not self.is_platform_project and self.is_supported_language:
            self.enable_platform_section()
        else:
            self.disable_platform_section()
        self.update_platform_help()
        self.validate()
        self.update_scc_status()

    def validate(self):
        """validate: the warnings, and whether Next is possible."""
        problems = self.problems()
        self.invalid_is_file.setVisible("file" in problems)
        self.invalid_path.setVisible("invalid" in problems)
        self.invalid_missing.setVisible("missing" in problems)
        self.platform.invalid_org.setVisible("org" in problems)
        self.update_buttons()
        return not problems

    def problems(self):
        path = self.dir.value()
        problems = set()
        if os.path.isfile(path):
            problems.add("file")
        if not os.path.isabs(os.path.expanduser(path)):
            problems.add("invalid")
        if self.runtime_wanted() and not self.platform.organization():
            problems.add("org")
        if not path or not self.name.text():
            problems.add("missing")
        return problems

    def runtime_wanted(self):
        return self.add_runtime.isEnabled() and self.add_runtime.isChecked()

    # Project Content ------------------------------------------------------------------

    def _bootstrap_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        summary = QGroupBox()
        box = QVBoxLayout(summary)
        self.bootstrap_summary = QLabel("")
        self.bootstrap_summary.setWordWrap(True)
        box.addWidget(self.bootstrap_summary)
        layout.addWidget(summary)
        group = QGroupBox("Bootstrap Project")
        grid = QGridLayout(group)
        grid.addWidget(QLabel("Version Control:"), 0, 0)
        self.scc = QComboBox()
        self.scc.setObjectName("SCC")
        self.scc.addItem("None", "")
        for name, label in scc_choices():
            self.scc.addItem(label, name)
        self.scc.activated.connect(lambda _i: self.update_scc_status())
        grid.addWidget(self.scc, 0, 1)
        self.new_repo = QCheckBox("Initialize New Repository")
        self.new_repo.toggled.connect(lambda _c: self.update_scc_status())
        grid.addWidget(self.new_repo, 1, 1)
        self.clone_label = QLabel("Clone URL:")
        grid.addWidget(self.clone_label, 2, 0)
        self.repo_url = QLineEdit()
        self.repo_url.setObjectName("repoUrl")
        self.repo_url.textEdited.connect(lambda _t: self.update_scc_status())
        grid.addWidget(self.repo_url, 2, 1)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        grid.addWidget(line, 3, 0, 1, 2)
        self.template_label = QLabel("Template:")
        grid.addWidget(self.template_label, 4, 0, Qt.AlignmentFlag.AlignTop)
        self.templates = QTreeWidget()
        self.templates.setObjectName("bootstrap")
        self.templates.setHeaderLabels(["Name", "Author", "License"])
        self.templates.setRootIsDecorated(False)
        self.templates.setMaximumHeight(self.fontMetrics().lineSpacing() * 7 + 12)
        grid.addWidget(self.templates, 4, 1)
        self.show_all = QCheckBox("Show all templates")
        self.show_all.toggled.connect(lambda checked: self.list_templates(checked))
        grid.addWidget(self.show_all, 5, 1)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        grid.addWidget(line, 6, 0, 1, 2)
        grid.addWidget(QLabel("Run Command:"), 7, 0)
        self.run_command = QLineEdit()
        self.run_command.setObjectName("runCommand")
        self.run_command.textEdited.connect(self._command_edited)
        grid.addWidget(self.run_command, 7, 1)
        note = QLabel(RUN_COMMAND_NOTE)
        note.setWordWrap(True)
        grid.addWidget(note, 8, 1)
        grid.setColumnStretch(1, 1)
        layout.addWidget(group)
        layout.addStretch(1)
        return page

    def _command_edited(self, _text):
        self.cmd_changed_by_user = True

    def summary(self):
        framework = self.framework()
        what = f"{framework} project" if framework else "project"
        return f'Creating {what} "{self.name.text()}" in {self.dir.value()}'

    def bootstrap_shown(self):
        """onPageBootstrapShown: the summary, the framework's command, the
        templates, the version control fields."""
        self.bootstrap_summary.setText(self.summary())
        framework = known_frameworks(self.prefs).get(self.framework()) or {}
        if framework.get("initCommand") and not self.cmd_changed_by_user:
            self.run_command.setText(framework["initCommand"])
        self.list_templates(self.show_all.isChecked())
        self.update_scc_status()

    def list_templates(self, show_all=False):
        """listTemplates: the folder templates of the language (and its
        associated languages), or all; "None" first."""
        selected = self.template()
        self.templates.clear()
        none = QTreeWidgetItem(["None", "--", "--"])
        none.setData(0, Qt.ItemDataRole.UserRole, None)
        self.templates.addTopLevelItem(none)
        languages = associated_languages(self.languages.value())
        for template in folder_templates(self.window):
            if not show_all and languages and template["language"] not in languages:
                continue
            item = QTreeWidgetItem([template["name"], template["author"], template["license"]])
            item.setData(0, Qt.ItemDataRole.UserRole, template)
            self.templates.addTopLevelItem(item)
            if selected and template["url"] == selected["url"]:
                self.templates.setCurrentItem(item)
        if self.templates.currentItem() is None:
            self.templates.setCurrentItem(none)
        for column in range(3):
            self.templates.resizeColumnToContents(column)

    def template(self):
        item = self.templates.currentItem()
        return item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None

    def update_scc_status(self):
        """updateSCCStatus: Initialize New Repository for git and Mercurial;
        Clone URL for a system without it; a clone has no template."""
        if not hasattr(self, "scc"):
            return
        scc = self.scc.currentData() or ""
        self.repo_url.setEnabled(False)
        self.clone_label.setEnabled(False)
        for widget in (self.template_label, self.templates, self.show_all):
            widget.setEnabled(True)
        if scc in ("hg", "git"):
            self.new_repo.setEnabled(True)
        else:
            self.new_repo.blockSignals(True)
            self.new_repo.setChecked(False)
            self.new_repo.blockSignals(False)
            self.new_repo.setEnabled(False)
        if scc and not self.new_repo.isChecked():
            self.repo_url.setEnabled(True)
            self.clone_label.setEnabled(True)
            if not self.cmd_changed_by_user:
                self.run_command.setText("")
            if self.repo_url.text():
                for widget in (self.template_label, self.templates, self.show_all):
                    widget.setEnabled(False)

    # Create Project -------------------------------------------------------------------

    def spec(self):
        template = self.template() if self.templates.isEnabled() else None
        scc = self.scc.currentData() or ""
        # Project Content was skipped (an existing folder): none of it.
        skipped = self.current() == self.LOADING and self.history[-1:] == [self.START]
        return creator_module.Spec(
            name=self.name.text(), directory=self.dir.value(), language=self.languages.value(),
            framework=self.framework(), scc="" if skipped else scc,
            init_repo=(not skipped) and self.new_repo.isEnabled() and self.new_repo.isChecked(),
            repo_url=self.repo_url.text() if (not skipped and self.repo_url.isEnabled()) else "",
            template=None if skipped else template,
            add_runtime=self.runtime_wanted(), organization=self.platform.organization(),
            private=self.platform.private(), run_command="" if skipped else self.run_command.text(),
            create_project_file=True, prefs=self.prefs, platform_projects=platform_projects(self.prefs))

    def loading_shown(self):
        """onPageLoadingShown."""
        self.page.header.setText(self.summary())
        self.creator.start(self.spec())

    def _creator_started(self):
        self.locked = True
        self.finish_enabled = False
        self.update_buttons()

    def _creator_finished(self, ok):
        self.locked = False
        self.finish_enabled = ok
        self.project_path = self.creator.project_path if ok else None
        self.update_buttons()

    def finish(self):
        """onFinish: open the project."""
        if self.project_path and hasattr(self.window, "open_project_path"):
            self.window.open_project_path(self.project_path)
        self.accept()

    # The wizard ------------------------------------------------------------------------

    def next_index(self, index):
        if index == self.START and self.location_has_content():
            return self.LOADING
        return index + 1

    def can_advance(self, index):
        return not self.problems() if index == self.START else True

    def next_label(self, index):
        if index == self.BOOTSTRAP or (index == self.START and self.location_has_content()):
            return "Create"
        return "Next >"

    def finish_label(self):
        return "Open Project"

    def page_shown(self, index):
        if index == self.BOOTSTRAP:
            self.bootstrap_shown()
        elif index == self.LOADING:
            self.loading_shown()

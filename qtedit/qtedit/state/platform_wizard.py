"""The State Tool's "add a Platform runtime to the project" wizard
(modules/state platformWizard.xul/.js, on the project wizard's
projectCreator.js): the destination, the language and the visibility,
then `state fork` of the language's Komodo project, `state init` and
`state pull` in the project's directory; the project then opens again,
activating its new runtime.
"""
import os

from PySide6.QtWidgets import QComboBox, QGroupBox, QLineEdit, QVBoxLayout, QWidget

from qtedit.projectwizard import creator as creator_module
from qtedit.projectwizard import dialog as wizard
from qtedit.state import tool

TITLE = "ActivateState Platform Wizard"
DEFAULT_LANGUAGE = "Python3"
MISSING_NAME = "Missing project Name"


class PlatformWizard(wizard.WizardDialog):
    """platformWizard.js. language, name and path default to the current
    project's."""

    START, LOADING = 0, 1

    def __init__(self, window, language=None, name=None, path=None, parent=None):
        super().__init__(parent if parent is not None else window)
        self.window = window
        self.setWindowTitle(TITLE)
        self.resize(600, 520)
        self.prefs = wizard._prefs()
        self.state = wizard.state_controller(window)
        project = getattr(window, "_project", None)
        self.current_project = project.path if project is not None else ""
        self.language_value = language or DEFAULT_LANGUAGE
        self.project_name = name or (os.path.splitext(os.path.basename(project.path))[0] if project else "")
        self.project_path = path or (project.base_dir if project is not None else "") or self.state.cwd()
        self.opened_path = None
        self.add_page("Project Properties", self._start_page())
        self.page = creator_module.CreatePage()
        self.add_page("Create Project", self.page)
        self.creator = creator_module.Creator(self.page, self)
        self.creator.started.connect(self._started)
        self.creator.finished.connect(self._finished)
        self.finish_enabled = False
        self.show_page(self.START)
        self.platform.load(self.validate)
        self.validate()

    def _start_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        group = QGroupBox(wizard.platform_title(wizard.GRP_PLATFORM, self.prefs))
        box = QVBoxLayout(group)
        box.addWidget(wizard.platform_description())
        self.platform = wizard.PlatformSection(self.state)
        self.platform.organizations.activated.connect(lambda _i: self.validate())
        box.addWidget(self.platform)
        self.name = QLineEdit(self.project_name)
        self.name.setObjectName("name")
        self.name.editingFinished.connect(self.validate)
        self.name.textEdited.connect(lambda _t: self.validate())
        self.invalid_name = wizard.warning_label(MISSING_NAME)
        if not self.project_name:
            # Only asked for when there is no project to take it from.
            self.platform.add_row("Name:", self.name)
            self.platform.add_row(None, self.invalid_name)
        self.languages = QComboBox()
        self.languages.setObjectName("languages")
        for language in wizard.platform_projects(self.prefs):
            self.languages.addItem(language, language)
        index = self.languages.findData(self.language_value)
        self.languages.setCurrentIndex(max(index, 0))
        self.platform.add_row("Language:", self.languages)
        layout.addWidget(group)
        layout.addStretch(1)
        return page

    def problems(self):
        problems = set()
        if not self.platform.organization():
            problems.add("org")
        if not self.name.text():
            problems.add("name")
        return problems

    def validate(self):
        problems = self.problems()
        self.platform.invalid_org.setVisible("org" in problems)
        self.invalid_name.setVisible("name" in problems and not self.project_name)
        self.update_buttons()
        return not problems

    def spec(self):
        return creator_module.Spec(
            name=self.name.text(), directory=self.project_path, language=self.languages.currentData() or "",
            add_runtime=True, organization=self.platform.organization(), private=self.platform.private(),
            create_project_file=not self.current_project, existing_project=self.current_project,
            prefs=self.prefs, platform_projects=wizard.platform_projects(self.prefs))

    def actions(self):
        """fork and init, and a project file when there is no project."""
        return ["createDir", "fork", "init"] + ([] if self.current_project else ["createProject"])

    def loading_shown(self):
        self.page.header.setText(
            f'Creating project "{self.name.text()}" in the {self.platform.organization()} organization')
        self.creator.start(self.spec(), self.actions())

    def _started(self):
        self.locked = True
        self.finish_enabled = False
        self.update_buttons()

    def _finished(self, ok):
        self.locked = False
        self.finish_enabled = ok
        self.update_buttons()

    def finish(self):
        """onFinish: the project closes and opens again (its runtime
        activates)."""
        path = self.creator.project_path
        window = self.window
        if path and hasattr(window, "open_project_path"):
            project = getattr(window, "_project", None)
            if project is not None and os.path.abspath(project.path) == os.path.abspath(path):
                if hasattr(window, "close_project") and not window.close_project():
                    return
            window.open_project_path(path)
            self.opened_path = path
        elif tool.is_project(self.project_path) and hasattr(window, "state_tool"):
            window.state_tool().reactivate()
        self.accept()

    def can_advance(self, index):
        return not self.problems() if index == self.START else True

    def next_label(self, index):
        return "Create"

    def finish_label(self):
        return "Open Project"

    def page_shown(self, index):
        if index == self.LOADING:
            self.loading_shown()

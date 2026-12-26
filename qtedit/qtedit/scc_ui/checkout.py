"""Komodo IDE's checkout wizard (scc/checkout.xul, checkout.js and the
per-system checkout bindings: bindings/svn_checkout.xml,
cvs_checkout.xml, git/hg/bzr *_checkout.xml).

Step 1 picks the system (guessed from the URL as it is typed), the
repository URL and the directory to check out to; step 2 the system's
own options; step 3 shows the command line, runs it with its output
and, once it succeeded, can create a Komodo project in the checkout.
"""

import os

from PySide6.QtCore import QStringListModel, Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QCompleter, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout,
                               QLabel, QLineEdit, QPlainTextEdit, QPushButton, QRadioButton, QVBoxLayout, QWidget,
                               QWizard, QWizardPage)

from qtedit import dialogs
from qtedit.scc_backends import base
from qtedit.scc_ui import common
from qtedit.scc_ui.service import error_text, run_async

TITLE = "SCC: Checkout Repository"
URL_MRU = "scc_checkout_url_textbox_mru"
LOCATION_MRU = "scc_checkout_to_location_mru"
MRU_SIZE = 10
# scc_checkout.properties
NO_URL = "You must specify the repository URL for the checkout."
NO_COMPONENT = "You must choose the scc component to handle the checkout."
NO_LOCATION = "You must specify the directory you wish to save this checkout to."
NOT_RUNNING, IN_PROGRESS, SUCCESSFUL, FAILED, ABORTED = (
    "Not running", "In progress...", "Successful", "Failed", "aborted")
FAILED_MESSAGE = "Checkout could not be completed."


class CheckoutOptions(QWidget):
    """A checkout binding: getCheckoutArguments() and validate()."""

    def arguments(self):
        return ""

    def validate(self):
        return True

    @staticmethod
    def _row(layout, label, widget, row):
        layout.addWidget(QLabel(label), row, 0)
        layout.addWidget(widget, row, 1)


class SvnOptions(CheckoutOptions):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QGridLayout(self)
        self.revision = QLineEdit("HEAD")
        self._row(layout, "Revision:", self.revision, 0)
        self.top_folder = QCheckBox("Only check out the top folder")
        self.omit_externals = QCheckBox("Omit externals")
        layout.addWidget(self.top_folder, 1, 0, 1, 2)
        layout.addWidget(self.omit_externals, 2, 0, 1, 2)

    def arguments(self):
        args = []
        if self.revision.text():
            args += ["--revision", self.revision.text()]
        if self.top_folder.isChecked():
            args.append("--non-recursive")
        if self.omit_externals.isChecked():
            args.append("--ignore-externals")
        return " ".join(args)


class CvsOptions(CheckoutOptions):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QGridLayout(self)
        layout.addWidget(QLabel("Required fields are marked with (*)"), 0, 0, 1, 2)
        self.module = QLineEdit()
        self.module.setToolTip("The name of the module you wish to checkout from the repository")
        self._row(layout, "Module (*):", self.module, 1)
        self.revision = QLineEdit()
        self.revision.setToolTip("Used to checkout a specific revision or tag. Defaults to the HEAD branch.")
        self._row(layout, "Branch or Tag:", self.revision, 2)
        self.date = QLineEdit()
        self.date.setToolTip("Used to checkout the repository from a specific date. Defaults to the most recent "
                             "version.")
        self._row(layout, "Specific date:", self.date, 3)
        box = QGroupBox("Checkout Type")
        box_layout = QVBoxLayout(box)
        self.normal = QRadioButton("Normal - for working on the module")
        self.normal.setChecked(True)
        self.export = QRadioButton("Export - for making a software release")
        box_layout.addWidget(self.normal)
        box_layout.addWidget(self.export)
        layout.addWidget(box, 4, 0, 1, 2)

    def arguments(self):
        args = []
        if self.module.text():
            module = self.module.text()
            if module.startswith("-d"):
                module = module[2:]
            args += ["--module", module]
        if self.revision.text():
            args += ["-r", self.revision.text()]
        if self.date.text():
            args += ["-D", self.date.text()]
        if self.export.isChecked():
            args.append("--export")
        return " ".join(args)

    def validate(self):
        if not self.module.text():
            dialogs.alert(common.prefs(), "You must specify the module you wish to checkout.", parent=self)
            return False
        return True


class GitOptions(CheckoutOptions):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        self.local = QCheckBox("Local repository")
        self.local.setToolTip(
            "When the repository to clone from is on a local machine, this flag bypasses normal 'git aware' "
            "transport mechanism and clones the repository by making a copy of HEAD and everything under objects "
            "and refs directories. The files under .git/objects/ directory are hardlinked to save space when "
            "possible. This is now the default when the source repository is specified with /path/to/repo "
            "syntax, so it essentially is a no-op option. To force copying instead of hardlinking (which may be "
            "desirable if you are trying to make a back-up of your repository), but still avoid the usual 'git "
            "aware' transport mechanism, --no-hardlinks can be used.")
        self.no_checkout = QCheckBox("Do not perform a HEAD checkout after cloning.")
        self.bare = QCheckBox("Make a bare GIT repository.")
        self.bare.setToolTip(
            "Make a bare GIT repository. That is, instead of creating <directory> and placing the administrative "
            "files in <directory>/.git, make the <directory> itself the $GIT_DIR. This obviously implies the 'no "
            "HEAD checkout' because there is nowhere to check out the working tree. Also the branch heads at the "
            "remote are copied directly to corresponding local branch heads, without mapping them to "
            "refs/remotes/origin/. When this option is used, neither remote-tracking branches nor the related "
            "configuration variables are created.")
        for box in (self.local, self.no_checkout, self.bare):
            layout.addWidget(box)

    def arguments(self):
        args = []
        if self.local.isChecked():
            args.append("--local")
        if self.no_checkout.isChecked():
            args.append("--no-checkout")
        if self.bare.isChecked():
            args.append("--bare")
        return " ".join(args)


class HgOptions(CheckoutOptions):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QGridLayout(self)
        self.revision = QLineEdit()
        self._row(layout, "Revision:", self.revision, 0)
        self.no_update = QCheckBox("Do not update the new working directory")
        self.pull = QCheckBox("Use pull protocol to copy metadata")
        self.uncompressed = QCheckBox("Use uncompressed transfer (fast over LAN)")
        for row, box in enumerate((self.no_update, self.pull, self.uncompressed), 1):
            layout.addWidget(box, row, 0, 1, 2)

    def arguments(self):
        args = []
        if self.revision.text():
            args += ["--rev", self.revision.text()]
        if self.no_update.isChecked():
            args.append("--noupdate")
        if self.pull.isChecked():
            args.append("--pull")
        if self.uncompressed.isChecked():
            args.append("--uncompressed")
        return " ".join(args)


class BzrOptions(CheckoutOptions):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QGridLayout(self)
        self.revision = QLineEdit()
        self._row(layout, "Revision:", self.revision, 0)
        self.hardlink = QCheckBox("Hard-link working tree files where possible")
        layout.addWidget(self.hardlink, 1, 0, 1, 2)

    def arguments(self):
        args = []
        if self.revision.text():
            args += ["--revision", self.revision.text()]
        if self.hardlink.isChecked():
            args.append("--hardlink")
        return " ".join(args)


OPTIONS = {"svn": SvnOptions, "cvs": CvsOptions, "git": GitOptions, "hg": HgOptions, "bzr": BzrOptions}


def _mru(name):
    return [v for v in list(common.prefs().get(name) or []) if v]


def _mru_add(name, value):
    prefs = common.prefs()
    prefs.set(name, ([value] + [v for v in _mru(name) if v != value])[:MRU_SIZE])


class _Page(QWizardPage):
    def __init__(self, title, subtitle, validator=None):
        super().__init__()
        self._validator = validator
        self.setTitle(title)
        self.setSubTitle(subtitle)

    def validatePage(self):
        return bool(self._validator()) if self._validator is not None else True


class CheckoutWizard(QWizard):
    def __init__(self, controller, location=None, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.backend = None
        self.location = ""
        self.repository = ""
        self.arguments = ""
        self.state = None  # "done" after a successful checkout
        self.task = None
        self.setObjectName("komodo-scc-checkout")
        self.setWindowTitle(TITLE)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWizardStyle(QWizard.WizardStyle.ClassicStyle)
        self.resize(600, 480)
        self.backends = [b for b in base.backends() if b.get_value("supports_command", "checkout") == "Yes"]
        self._build_page1(location)
        self._build_page2()
        self._build_page3()
        self.currentIdChanged.connect(self._page_shown)
        self._url_timer = QTimer(self)
        self._url_timer.setSingleShot(True)
        self._url_timer.setInterval(500)
        self._url_timer.timeout.connect(self.check_can_handle_url)
        self.url.textEdited.connect(lambda _t: self._url_timer.start())

    # -- step 1 ------------------------------------------------------------------------

    def _build_page1(self, location):
        page = _Page("SCC Checkout - Step 1 of 3", "Set the SCC handler and the checkout data", self.validate_page1)
        layout = QGridLayout(page)
        layout.addWidget(QLabel("SCC Handler:"), 0, 0)
        self.handler = QComboBox()
        self.handler.setObjectName("scc_handler_menulist")
        self.handler.setToolTip("The type of SCC handler that will perform the checkout.")
        self.handler.addItem("-", None)
        for backend in self.backends:
            self.handler.addItem(backend.name, backend.name)
        self.handler.currentIndexChanged.connect(self.handler_changed)
        layout.addWidget(self.handler, 0, 1)
        self.url_label = QLabel("Checkout URL:")
        layout.addWidget(self.url_label, 1, 0)
        self.url = QLineEdit()
        self.url.setObjectName("scc_checkout_url_textbox")
        self.url.setPlaceholderText("The repository URL")
        self.url.setToolTip("The repository that you wish to checkout.")
        self.url.setCompleter(QCompleter(QStringListModel(_mru(URL_MRU), self), self.url))
        layout.addWidget(self.url, 1, 1, 1, 2)
        layout.addWidget(QLabel("Save to:"), 2, 0)
        self.location_edit = QLineEdit(os.path.normpath(location) if location else "")
        self.location_edit.setObjectName("scc_checkout_to_location")
        self.location_edit.setPlaceholderText("Checkout to this directory.")
        self.location_edit.setToolTip("This is the directory where the checkout command will save all of the "
                                      "checked out files and directories.")
        self.location_edit.setCompleter(QCompleter(QStringListModel(_mru(LOCATION_MRU), self), self.location_edit))
        layout.addWidget(self.location_edit, 2, 1)
        browse = QPushButton("Browse...")
        browse.clicked.connect(self.location_on_browse)
        layout.addWidget(browse, 2, 2)
        layout.setRowStretch(3, 1)
        self.page1 = page
        self.addPage(page)

    def handler_changed(self, _index=None):
        self.url_label.setText("CVSROOT:" if self.handler.currentData() == "cvs" else "Checkout URL:")

    def check_can_handle_url(self):
        text = self.url.text()
        if not text:
            return
        for backend in self.backends:
            if backend.get_value("supports_checkout_url", text):
                self.handler.setCurrentIndex(self.handler.findData(backend.name))
                return

    @staticmethod
    def pick_directory(parent, start):
        return QFileDialog.getExistingDirectory(parent, "Select Directory", start or os.path.expanduser("~"))

    def location_on_browse(self):
        path = self.pick_directory(self, self.location_edit.text())
        if path:
            self.location_edit.setText(path)

    def validate_page1(self):
        if not self.url.text().strip():
            dialogs.alert(common.prefs(), NO_URL, parent=self)
            return False
        if self.handler.currentData() is None:
            dialogs.alert(common.prefs(), NO_COMPONENT, parent=self)
            return False
        if not self.location_edit.text().strip():
            dialogs.alert(common.prefs(), NO_LOCATION, parent=self)
            return False
        self.backend = base.backend(self.handler.currentData())
        self.location = os.path.expanduser(self.location_edit.text().strip())
        self.repository = self.url.text().strip()
        _mru_add(LOCATION_MRU, self.location_edit.text().strip())
        _mru_add(URL_MRU, self.repository)
        return True

    # -- step 2 ------------------------------------------------------------------------

    def _build_page2(self):
        page = _Page("SCC Checkout - Step 2 of 3", "Customize the checkout parameters", self.validate_page2)
        layout = QVBoxLayout(page)
        self.options_box = QGroupBox("Additional settings")
        self.options_layout = QVBoxLayout(self.options_box)
        layout.addWidget(self.options_box)
        layout.addStretch(1)
        self.options = None
        self.page2 = page
        self.addPage(page)

    def _show_options(self):
        if self.options is not None and getattr(self.options, "backend_name", None) == self.backend.name:
            return
        if self.options is not None:
            self.options.setParent(None)
            self.options.deleteLater()
        self.options = OPTIONS.get(self.backend.name, CheckoutOptions)()
        self.options.backend_name = self.backend.name
        self.options_layout.addWidget(self.options)

    def validate_page2(self):
        if self.options is not None and not self.options.validate():
            return False
        self.arguments = self.options.arguments() if self.options is not None else ""
        return True

    # -- step 3 ------------------------------------------------------------------------

    def _build_page3(self):
        page = _Page("SCC Checkout - Step 3 of 3", "This is the command line that will be run")
        layout = QVBoxLayout(page)
        command_box = QGroupBox("Command line")
        command_layout = QVBoxLayout(command_box)
        cwd_row = QHBoxLayout()
        cwd_row.addWidget(QLabel("Runs in dir: "))
        self.cwd_label = QLabel()
        self.cwd_label.setObjectName("scc_command_cwd_value_label")
        cwd_row.addWidget(self.cwd_label, 1)
        command_layout.addLayout(cwd_row)
        self.command = QLineEdit()
        self.command.setObjectName("scc_command_textbox")
        self.command.setReadOnly(True)
        command_layout.addWidget(self.command)
        layout.addWidget(command_box)
        status_box = QGroupBox("Status")
        status_layout = QVBoxLayout(status_box)
        status_row = QHBoxLayout()
        status_row.addWidget(QLabel("Current status:"))
        self.status = QLabel(NOT_RUNNING)
        self.status.setObjectName("current_status_label")
        status_row.addWidget(self.status, 1)
        status_layout.addLayout(status_row)
        status_layout.addWidget(QLabel("Command output: "))
        self.output = QPlainTextEdit()
        self.output.setObjectName("output_view")
        self.output.setReadOnly(True)
        status_layout.addWidget(self.output, 1)
        layout.addWidget(status_box, 1)
        self.create_project = QCheckBox("Create a Komodo project when completed")
        self.create_project.setObjectName("project_create_checkbox")
        self.create_project.setChecked(True)
        layout.addWidget(self.create_project)
        self.page3 = page
        self.addPage(page)

    def _page_shown(self, page_id):
        page = self.page(page_id)
        if page is self.page2:
            self._show_options()
        elif page is self.page3:
            self.state = None
            self.status.setText(NOT_RUNNING)
            self.setButtonText(QWizard.WizardButton.FinishButton, "Checkout")
            self.cwd_label.setText(os.path.dirname(os.path.normpath(self.location)))
            self.command.setText(self.backend.checkout_command_line(self.repository, self.location, self.arguments))
            self.output.clear()

    def accept(self):
        """onWizardFinish: run the checkout; the second Finish (after it
        succeeded) closes."""
        if self.state == "done":
            self._create_project()
            super().accept()
            return
        if self.task is not None and self.task.running:
            return
        finish = self.button(QWizard.WizardButton.FinishButton)
        finish.setEnabled(False)
        self.status.setText(IN_PROGRESS)
        backend = self.backend
        self.task = run_async(lambda output: backend.checkout(self.repository, self.location, self.arguments, output),
                              self._done, backend, on_output=self._append_output)

    def _append_output(self, text):
        self.output.moveCursor(self.output.textCursor().MoveOperation.End)
        self.output.insertPlainText(text)

    def _done(self, result, error):
        finish = self.button(QWizard.WizardButton.FinishButton)
        finish.setEnabled(True)
        if error is None:
            self.state = "done"
            self.status.setText(SUCCESSFUL)
            output = getattr(result, "output", "")
            if output and not self.output.toPlainText():
                self.output.setPlainText(output)
            self.button(QWizard.WizardButton.CancelButton).hide()
            self.button(QWizard.WizardButton.BackButton).hide()
            self.setButtonText(QWizard.WizardButton.FinishButton, "Finish")
            if self.controller is not None:
                self.controller.service.refresh([os.path.dirname(os.path.normpath(self.location)), self.location],
                                                forced=False)
            return
        if self.task is not None and self.task.stopped:
            self.status.setText(ABORTED)
            return
        self.status.setText(FAILED)
        title = f"{self.backend.name} checkout failure"
        dialogs.alert(common.prefs(), title, error_text(error) or FAILED_MESSAGE, title, parent=self)

    def _create_project(self):
        """OnUnLoad: createNewProject in the checkout."""
        if not self.create_project.isChecked() or self.controller is None:
            return None
        from qtedit.scc_ui import controller as controller_module
        path = controller_module.ask_project_path(self, self.location)
        if not path:
            return None
        if not path.endswith(".komodoproject"):
            path += ".komodoproject"
        window = self.controller.window
        from qtedit.projects import model as project_model
        if not window._close_for_single_project_view():
            return None
        name = os.path.splitext(os.path.basename(path))[0]
        window._add_project(project_model.create_project(path, name))
        return path

    def reject(self):
        if self.task is not None and self.task.running:
            self.task.stop()
        super().reject()

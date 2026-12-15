"""Zend Framework Integration, src/modules/zendframework (content/
zendutils.js and zendMVCWizard.xul) for qtedit.

The add-on brings the project template Zend_MVC_Project (Project > New
From Template). Its toolbox has JavaScript macros calling the add-on's
zendutils object, which this module stands in for:

- oncreate (renamed Configure once it ran): the "Zend Project
  Configuration" dialog, then the MVC layout (application/controllers,
  views/scripts, ..., library, public) with the bootstrap, index.php,
  IndexController and its index view, from the project's snippets; the
  Zend Framework library goes on the project's phpExtraPaths.
- New Controller and New View: a controller class or view script from
  the ZendController / ZendView snippets.

Two fixes over the original: zendutils.isZendProject never recognized a
project (it compared undefined list entries), and save() tested a
misspelled winArgs.hasFs, so an existing project's layout was always
scaffolded again (with an "already exists" alert per file). Here an
existing Zend project is recognized and left as it is.
"""
import os
import re
import zipfile
import xml.etree.ElementTree as ET

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "project-templates",
                        "Zend Framework", "Zend_MVC_Project.kpz")
ANCHOR_MARKER = "!@#_anchor"
CURRENTPOS_MARKER = "!@#_currentPos"
BROWSE_DIR_PREF = "zendutils.browseDir"

# layoutData: a dict is a folder with these children, True an empty
# folder, False something not made.
LAYOUT = {
    "application": {
        "controllers": True,
        "views": {"scripts": True, "helpers": True, "filters": True},
        "models": True,
    },
    "library": {"Zend": False},
    "public": True,
}

_addon = None


def _template_macro(name):
    """The code of a macro in the template's package.kpf."""
    with zipfile.ZipFile(TEMPLATE) as zf:
        root = ET.fromstring(zf.read("package.kpf").decode("utf-8"))
    for element in root:
        if element.tag == "macro" and element.get("name") == name:
            return element.text or ""
    return None


def activate(addon):
    global _addon
    _addon = addon
    addon.register_macro_global("zendutils", ZendUtils())
    oncreate = _template_macro("oncreate")
    if oncreate:
        addon.register_macro_script(oncreate, configure)


def deactivate(addon):
    global _addon
    _addon = None


# Paths and text ---------------------------------------------------------------

def fw_path(path):
    """getFwPath: <project>/library/Zend."""
    return os.path.join(path, "library", "Zend")


def has_zend_fw(path):
    """hasZendFw: a Zend Framework library folder (with Version.php)."""
    return bool(path) and os.path.exists(path) and os.path.isfile(os.path.join(path, "Version.php"))


def is_zend_project(path):
    """isZendProject: application, library and public are there."""
    return bool(path) and all(os.path.isdir(os.path.join(path, name)) for name in LAYOUT)


def make_layout(layout, root):
    """makeLayout / _makeLayout: the folders that aren't there yet."""
    if not os.path.exists(root):
        return False
    for name, children in layout.items():
        if children is False:
            continue
        path = os.path.join(root, name)
        if not os.path.exists(path):
            os.mkdir(path)
        if isinstance(children, dict):
            make_layout(children, path)
    return True


def file_path(kind, file_name, project_path, folder_name=None):
    """getFilePath."""
    parts = {
        "controllers": ["application", "controllers"],
        "views": ["application", "views", "scripts", folder_name or ""],
        "bootstrap": ["application"],
        "index": ["public"],
    }[kind]
    return os.path.join(project_path, *parts, file_name)


def demarkerify(text):
    """deMarkerIfy: without the snippet's cursor markers."""
    return text.replace(CURRENTPOS_MARKER, "", 1).replace(ANCHOR_MARKER, "", 1)


def capitalize(text):
    """capitalize: the first letter upper case, the rest lower."""
    return text[:1].upper() + text[1:].lower()


def tabstop_replace(arg, text):
    """tabstopReplacer: each [[%tabstop:Key]] becomes `arg`, capitalized
    where the key is, lower case where not. None without tabstops."""
    keys = re.findall(r"\[\[%tabstop:([\w ]+?)\]\]", text)
    if not re.search(r"\[\[%tabstop:[\S ]+?\]\]", text):
        return None
    for key in keys:
        value = capitalize(arg) if re.match(r"[A-Z]", key) else arg.lower()
        text = text.replace(f"[[%tabstop:{key}]]", value, 1)
    return demarkerify(text)


def fix_view_path(name):
    """_fixViewPath: "showAll" / "show_all" / "show.all" -> "show-all"."""
    name = re.sub(r"[._]", "-", name)
    name = "".join("-" + c.lower() if "A" <= c <= "Z" else c for c in name)
    return re.sub(r"-{2,9}", "-", name)


def replace_fw_path(pref, new_value):
    """addReplaceZendFwPath: the PHP include paths with new_value as the
    only Zend Framework one."""
    if not pref:
        return new_value
    paths = pref.split(os.pathsep)
    if len(paths) == 1:
        return new_value if has_zend_fw(pref) else pref + os.pathsep + new_value
    kept = [p for p in paths if p and not has_zend_fw(p)]
    return os.pathsep.join(kept + [new_value])


# The project ---------------------------------------------------------------

def _window():
    return _addon.window() if _addon is not None else None


def _project(window):
    project = window.current_project() if window is not None else None
    if project is None:
        _alert(window, "There is no current project.")
    return project


def _alert(window, text):
    QMessageBox.information(window, "Komodo", text)


def _toolbox_dir(project):
    return os.path.join(project.base_dir, ".komodotools")


def _snippet(project, name):
    from qtedit.project_templates import find_tool
    item = find_tool(_toolbox_dir(project), "snippet", name)
    if item is None:
        raise LookupError(f"The project has no snippet {name!r}.")
    return item.value


def _project_dir(project):
    from qtedit.projects import model as project_model
    return project_model.import_dir(project)


def new_file(window, path, text):
    """_newFile: write the file (LF line ends) and open it; an existing
    file stays as it is."""
    if os.path.exists(path):
        _alert(window, f"The file {os.path.basename(path)} already exists at the location {os.path.dirname(path)}")
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    if window is not None:
        window.open_file(path)
    return True


def add_controller(window, project, name, project_path=None):
    """_addController."""
    project_path = project_path or _project_dir(project)
    text = tabstop_replace(name, _snippet(project, "ZendController"))
    path = file_path("controllers", capitalize(name) + "Controller.php", project_path)
    return new_file(window, path, text)


def add_view(window, project, controller, action, project_path=None):
    """_addView."""
    project_path = project_path or _project_dir(project)
    text = tabstop_replace(action, _snippet(project, "ZendView"))
    path = file_path("views", fix_view_path(action) + ".phtml", project_path,
                     fix_view_path(controller.lower()))
    return new_file(window, path, text)


def scaffold(window, project, project_path):
    """scaffold: the layout, bootstrap.php, index.php and the index
    controller and view."""
    make_layout(LAYOUT, project_path)
    new_file(window, file_path("bootstrap", "bootstrap.php", project_path),
             demarkerify(_snippet(project, "BootstrapStub")))
    new_file(window, file_path("index", "index.php", project_path),
             demarkerify(_snippet(project, "IndexStub")))
    add_controller(window, project, "index", project_path)
    add_view(window, project, "index", "index", project_path)


class ZendUtils:
    """The zendutils object the template's macros call."""

    def addController(self):
        """New Controller."""
        window = _window()
        project = _project(window)
        if project is None:
            return
        from qtedit.dialogs import prompt
        name = prompt("New Controller name", parent=window)
        if name:
            _guarded(window, lambda: add_controller(window, project, name))

    def addView(self):
        """New View: ko.dialogs.prompt2 for the controller and action."""
        window = _window()
        project = _project(window)
        if project is None:
            return
        values = prompt2(window, "To add a view script, you need to supply the controller and the action:",
                         "Controller:", "index", "Action:", "index", "Add a view script")
        if values:
            _guarded(window, lambda: add_view(window, project, *values))


def _guarded(window, run):
    """ko.dialogs.internalError for what goes wrong."""
    try:
        return run()
    except (OSError, LookupError) as exc:
        QMessageBox.warning(window, "Komodo", f"Error: {exc}")
        return None


def prompt2(parent, prompt, label1, value1, label2, value2, title):
    """ko.dialogs.prompt2: two values, or None."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    layout = QVBoxLayout(dialog)
    text = QLabel(prompt)
    text.setWordWrap(True)
    layout.addWidget(text)
    form = QFormLayout()
    first, second = QLineEdit(value1), QLineEdit(value2)
    form.addRow(label1, first)
    form.addRow(label2, second)
    layout.addLayout(form)
    buttons = QHBoxLayout()
    buttons.addStretch(1)
    ok, cancel = QPushButton("OK"), QPushButton("Cancel")
    ok.setDefault(True)
    ok.clicked.connect(dialog.accept)
    cancel.clicked.connect(dialog.reject)
    buttons.addWidget(ok)
    buttons.addWidget(cancel)
    layout.addLayout(buttons)
    try:
        if dialog.exec() == QDialog.DialogCode.Accepted:
            return first.text(), second.text()
        return None
    finally:
        dialog.deleteLater()


# The Configure macro ----------------------------------------------------------

class ZendWizard(QDialog):
    """zendMVCWizard.xul: where the project's files go and where the
    Zend Framework library is."""

    def __init__(self, path, prefs, parent=None):
        super().__init__(parent)
        self.default_path = path
        self.prefs = prefs
        self.picked_proj_path = None
        self.picked_fw_path = None
        self.setWindowTitle("Zend Project Configuration")
        self.resize(550, 340)
        layout = QVBoxLayout(self)
        heading = QLabel("Zend Project Configuration")
        font = heading.font()
        font.setBold(True)
        font.setPointSize(12)
        heading.setFont(font)
        layout.addWidget(heading)

        box = QGroupBox("Project Location:")
        inner = QVBoxLayout(box)
        inner.addWidget(QLabel("Location for this project:"))
        self.use_default_path = QCheckBox("Use the directory where the project file is located")
        self.use_default_path.setChecked(True)
        self.use_default_path.toggled.connect(self.toggle_proj_checkbox)
        inner.addWidget(self.use_default_path)
        row = QHBoxLayout()
        self.project_location = QLineEdit(path)
        self.project_location.textChanged.connect(self.validate)
        self.proj_browse = QPushButton("Browse...")
        self.proj_browse.clicked.connect(self.browse_proj_dir)
        row.addWidget(self.project_location, 1)
        row.addWidget(self.proj_browse)
        inner.addLayout(row)
        self.has_fs_desc = QLabel(
            "It looks like the chosen directory contains an existing Zend Framework project. Click Ok "
            "to accept this, or choose a new base directory for your project. Note: choosing a new base "
            "directory here will not change the location of you Komodo project file.")
        self.has_fs_desc.setWordWrap(True)
        self.has_fs_desc.hide()
        inner.addWidget(self.has_fs_desc)
        layout.addWidget(box)

        box = QGroupBox("Zend Framework Location")
        inner = QVBoxLayout(box)
        inner.addWidget(QLabel("Specify where the Zend Framework is located."))
        self.use_default_fw = QCheckBox("Use the default directory")
        self.use_default_fw.toggled.connect(self.toggle_fw_checkbox)
        self.use_default_fw.hide()
        inner.addWidget(self.use_default_fw)
        self.fw_desc = QLabel("Komodo found the Zend framework at the default location.")
        self.fw_desc.hide()
        inner.addWidget(self.fw_desc)
        row = QHBoxLayout()
        self.framework_location = QLineEdit()
        self.fw_browse = QPushButton("Browse...")
        self.fw_browse.clicked.connect(self.browse_lib_dir)
        row.addWidget(self.framework_location, 1)
        row.addWidget(self.fw_browse)
        inner.addLayout(row)
        layout.addWidget(box)
        layout.addStretch(1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.ok = QPushButton("Ok")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(self.ok)
        layout.addLayout(buttons)

        # onZendLoad
        self.toggle_proj_checkbox(True)
        if is_zend_project(path) and has_zend_fw(fw_path(path)):
            self.framework_location.setText(fw_path(path))
            self.use_default_fw.show()
            self.fw_desc.show()
            self.use_default_fw.setChecked(True)
        self.validate()

    def toggle_proj_checkbox(self, checked):
        """toggleProjCheckbox."""
        if checked:
            if self.project_location.text() != self.default_path:
                self.picked_proj_path = self.project_location.text()
            self.project_location.setText(self.default_path)
        elif self.picked_proj_path:
            self.project_location.setText(self.picked_proj_path)
        self.project_location.setEnabled(not checked)
        self.proj_browse.setEnabled(not checked)

    def toggle_fw_checkbox(self, checked):
        """toggleFwCheckbox."""
        self.framework_location.setEnabled(not checked)
        self.fw_browse.setEnabled(not checked)
        if checked:
            self.framework_location.setText(fw_path(self.project_location.text()))
        elif self.picked_fw_path:
            self.framework_location.setText(self.picked_fw_path)

    def _pick_dir(self):
        start = self.prefs.get(BROWSE_DIR_PREF) or "" if self.prefs is not None else ""
        directory = QFileDialog.getExistingDirectory(self, "Select Folder", start)
        if directory and self.prefs is not None:
            self.prefs.set(BROWSE_DIR_PREF, directory)
        return directory

    def browse_proj_dir(self):
        """browseProjDir."""
        directory = self._pick_dir()
        if directory:
            self.project_location.setText(directory)
            self.picked_proj_path = directory

    def browse_lib_dir(self):
        """browseLibDir."""
        directory = self._pick_dir()
        if not directory:
            return
        if has_zend_fw(directory):
            self.framework_location.setText(directory)
            self.picked_fw_path = directory
            self.validate()
        else:
            QMessageBox.information(
                self, "Komodo", f"The chosen directory does not seem to contain the Zend Framework:\n{directory}")

    def validate(self):
        """validate: the note for an existing project; Ok needs an
        existing directory."""
        location = self.project_location.text()
        self.has_fs_desc.setVisible(is_zend_project(location))
        if self.use_default_fw.isChecked():
            self.framework_location.setText(fw_path(location))
        self.ok.setEnabled(bool(location) and os.path.exists(location))

    def result_args(self):
        """save: what the oncreate macro gets back."""
        location = self.project_location.text()
        framework = self.framework_location.text()
        has_fs = is_zend_project(location)
        return {
            "zendFwPath": framework if framework and has_zend_fw(framework) else None,
            "hasFS": has_fs,
            "scaffold": not has_fs,
            "projPath": location if not self.use_default_path.isChecked() else self.default_path,
        }


def configure():
    """The template's oncreate macro (Configure once it ran)."""
    window = _window()
    project = _project(window)
    if project is None:
        return
    from qtedit.projects import model as project_model
    path = project_model.import_dir(project)
    wizard = ZendWizard(path, _addon.prefs if _addon is not None else None, window)
    wizard.setWindowModality(Qt.WindowModality.ApplicationModal)
    accepted = wizard.exec() == QDialog.DialogCode.Accepted
    args = wizard.result_args() if accepted else {"scaffold": False, "zendFwPath": None}
    wizard.deleteLater()

    def run():
        if args["scaffold"]:
            # setLiveDir: the project's base directory
            if os.path.abspath(args["projPath"]) != os.path.abspath(project.base_dir):
                project_model.set_project_pref(project, "import_dirname", args["projPath"])
            scaffold(window, project, args["projPath"])
        if args["zendFwPath"]:
            prefs = project_model.project_prefs(project)
            project_model.set_project_pref(project, "phpExtraPaths",
                                           replace_fw_path(prefs.get("phpExtraPaths") or "", args["zendFwPath"]))
        _rename_oncreate(project)
        project_model.save_project(project)
    _guarded(window, run)
    if window is not None:
        window.project_changed()


def _rename_oncreate(project):
    """part.name = 'Configure'."""
    from qtedit.project_templates import ONCREATE, find_tool, rename_tool
    item = find_tool(_toolbox_dir(project), "macro", ONCREATE)
    if item is not None:
        rename_tool(item.path, "Configure")

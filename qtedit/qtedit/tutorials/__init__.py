"""Komodo IDE's tutorials (modules/tutorials, the toolbox's "tutorial"
tool type, project/tutorialProperties, Help > Tutorials).

A tutorial is a toolbox tool: YAML meta information and steps (title,
Markdown summary, task, tips, a validation, a success page), callouts
for UI elements, and optional logic. Starting one shows the tutorial
panel, docked beside the editor or floating; see runtime.py for the
steps, panel.py for the panel and callouts, logic.py for the
JavaScript logic (run in the macro engine with the API tutorials.js gave
it), meta.py and yamlish.py for the meta information and markdown.py /
ejs.py for the texts.

Help > Tutorials (komodo.p.xul #helpTutorialsMenu, ko.help.tutorials)
opens a language tutorial's page of the Komodo documentation and its
sample project, and the regular expressions primer.

Wiring for the main window: ensure_registered(); commands(window) for
the Help menu's commands; insert_menu(nodes) for the menu;
start_item / add_tutorial / edit_properties / logic_item for the
toolbox; data_files.import_tutorials(root) with the other sample tools.
"""
import logging
import os

log = logging.getLogger("qtedit.tutorials")

__all__ = ["ensure_registered", "commands", "insert_menu", "start_item", "add_tutorial", "edit_properties",
           "logic_item", "import_tutorials", "open_help_tutorial", "controller", "HELP_TUTORIALS"]

# komodo.p.xul #help-tutorials-popup: (menu id, command, label, ko.help.tutorials name or None).
HELP_MENU_ID = "helpTutorialsMenu"
HELP_MENU_ANCHOR = "menu_helpHelp"  # the menu comes after Help, before Help for Languages
HELP_TUTORIALS = [
    ("menu_helpPerlTutorials", "cmd_helpPerlTutorial", "Perl Tutorial", "perl"),
    ("menu_helpPHPTutorials", "cmd_helpPHPTutorial", "PHP Tutorial", "php"),
    ("menu_helpPythonTutorials", "cmd_helpPythonTutorial", "Python Tutorial", "python"),
    ("menu_helpRubyTutorials", "cmd_helpRubyTutorial", "Ruby Tutorial", "ruby"),
    ("menu_helpRailsTutorials", "cmd_helpRailsTutorial", "Ruby on Rails Tutorial", "ruby"),
    ("menu_helpXSLTTutorials", "cmd_helpXSLTTutorial", "XSLT Tutorial", "xslt"),
    ("menu_helpRxTutorials", "cmd_helpRegexPrimer", "Regular Expressions", None),
    ("menu_helpRunCMDTutorials", "cmd_helpRunCommandTutorial", "Run Command Tutorial", "runcmd"),
]
REGEX_PRIMER = "regex-intro.html"
DESCRIPTIONS = {command: f"Help: {label}" for _id, command, label, _name in HELP_TUTORIALS}

_registered = False


def ensure_registered():
    """The notification category, the commands' descriptions and the
    picture padding pref's default."""
    global _registered
    if _registered:
        return
    _registered = True
    from qtedit import keybindings, notify, prefs
    from qtedit.tutorials.host import CATEGORY, DEFAULT_PADDING, PADDING_PREF
    notify.register_category(CATEGORY, "Tutorials")
    for command, description in DESCRIPTIONS.items():
        keybindings.register_description(command, description)
    prefs.DEFAULT_PREFS.setdefault(PADDING_PREF, DEFAULT_PADDING)


def controller(window):
    from qtedit.tutorials.session import controller as get
    return get(window)


# -- the toolbox --------------------------------------------------------------------------

def start_item(window, item):
    """invoke_startTutorial: the tutorial tool started in `window`."""
    return controller(window).start_item(item)


def add_tutorial(window, folder):
    """add_tutorial (ko.projects.addTutorial): the properties dialog for
    a new tutorial in `folder`; its path, or None if cancelled."""
    from qtedit.toolbox.tutorial_dialog import TutorialPropertiesDialog
    dialog = TutorialPropertiesDialog(folder=folder, parent=window)
    try:
        dialog.exec()
        return dialog.path if dialog.saved else None
    finally:
        dialog.deleteLater()


def edit_properties(window, item):
    """editProperties_tutorial: True if the tutorial was saved."""
    from qtedit.toolbox.tutorial_dialog import TutorialPropertiesDialog
    dialog = TutorialPropertiesDialog(item, parent=window)
    try:
        dialog.exec()
        return dialog.saved
    finally:
        dialog.deleteLater()


def logic_item(item):
    """invoke_editTutorialLogic: a ToolboxItem for the tutorial's logic in
    an editor tab (saving it writes the tutorial's logic)."""
    from qtedit.toolbox import model
    return model.ToolboxItem(name=item.name, type=model.TUTORIAL_LOGIC, value=item.data.get("logic") or "",
                             path=item.path, language="JavaScript", data=dict(item.data))


def import_tutorials(root_path):
    from qtedit.tutorials import data_files
    return data_files.import_tutorials(root_path)


# -- Help > Tutorials ------------------------------------------------------------------------

def samples_dir():
    """<user data dir>/samples (koDirs.userDataDir)."""
    from PySide6.QtCore import QStandardPaths
    from qtedit import userdata
    return os.path.join(userdata.location(QStandardPaths.StandardLocation.AppConfigLocation), "samples")


def open_help_tutorial(window, name, prefs=None, dest_dir=None):
    """ko.help.tutorials(name): the tutorial's page of the Komodo
    documentation (<doc_site>/12/tutorial/<name>tut.html) and its sample
    project (tutorialProject), installed into the samples folder when
    missing; None for the tutorials' home page. The sample project's
    path, if one was opened."""
    from qtedit import help_menu
    project = None
    if name:
        project = open_tutorial_project(window, name, dest_dir)
    help_menu.open_help(f"{name}tut.html" if name else "", "tutorial/", prefs)
    return project


def open_tutorial_project(window, name, dest_dir=None):
    """tutorialProject: the sample project opened (made current if it is
    open already)."""
    from qtedit.tutorials import data_files
    path = data_files.install_sample_project(dest_dir or samples_dir(), name)
    if path is None:
        log.error("tutorialProject error: no %s tutorial", name)
        return None
    opener = getattr(window, "open_project_path", None)
    if opener is not None:
        opener(path)
    return path


def commands(window, prefs=None):
    """The Help > Tutorials commands, as menus.Command objects."""
    from qtedit import help_menu
    from qtedit.menus import Command
    result = {}
    for _menu_id, command, _label, name in HELP_TUTORIALS:
        if name is None:
            result[command] = Command(lambda: help_menu.open_help(REGEX_PRIMER, prefs=prefs))
        else:
            result[command] = Command(lambda n=name: open_help_tutorial(window, n, prefs))
    return result


def menu_node():
    """#helpTutorialsMenu as a menus.json node."""
    return {"type": "menu", "id": HELP_MENU_ID, "label": "Tutorials", "accesskey": "T",
            "children": [{"type": "menuitem", "id": menu_id, "label": label, "command": command}
                         for menu_id, command, label, _name in HELP_TUTORIALS]}


def insert_menu(nodes):
    """menus.json's menubar nodes with Help > Tutorials after Help."""
    def walk(children):
        result = []
        for child in children:
            if child.get("children"):
                child = dict(child, children=walk(child["children"]))
            result.append(child)
            if child.get("id") == HELP_MENU_ANCHOR:
                result.append(menu_node())
        return result
    return walk(nodes)

"""Komodo IDE's project wizard (modules/projectwizard): Project > New
Project... (cmd_openProjectwizard, "Start New Project Wizard") opens
dialog.py's wizard, which creates the project's folder, a repository
(new or cloned), a folder template's files, an ActiveState Platform
runtime and the framework's files (creator.py), then the project file.

The projects-dir pref (the default location of new projects) is
~/Workspace unless set.

Komodo bugs not copied:
- Steps that failed early (an empty platform project name, an
  exception from the checkout) never called back, so the wizard hung
  with every button disabled; a failure now ends the run.
- Retry never showed (it was hidden at the start and never shown
  again); it shows after a failure and starts again at the failed step.
- A command or `git init` that exited with an error counted as done.
- The template list's "None" was disabled, so a chosen template could
  not be unchosen; without a language the list was empty instead of
  showing every template.
- After Back, the remaining steps of the earlier run were kept even if
  the fields changed; now the steps follow the fields, but the ones
  that succeeded are not run again.
- The runtime step was decided by the checkbox's value, not whether it
  was checked; the fork retried a taken name forever.
- Django's "django-admin startproject %name%" ran with a literal
  "%name%"; it is the project's name now.
- Showing Project Content again replaced a Run Command the user had
  edited with the framework's command.
- The summary read 'Creating  project' (two spaces) without a
  framework.
"""

COMMAND = "cmd_openProjectwizard"
COMMAND_LABEL = "Start New Project Wizard"
DESCRIPTION = "Project: Start New Project Wizard"
MENU_ITEM_ID = "menu_projectNewProject"
MENU_ITEM_LABEL = "New Project..."
MENU_ANCHOR = "menu_project_separator_1"

_registered = False


def insert_menu(nodes):
    """bootstrap.js: Project > "New Project..." after
    menu_project_separator_1 runs the wizard (Komodo IDE's item of that
    id took the place of Komodo Edit's cmd_newProject one)."""
    def walk(children):
        result = []
        for child in children:
            if child.get("id") == MENU_ITEM_ID:
                continue
            if child.get("children"):
                child = dict(child, children=walk(child["children"]))
            result.append(child)
            if child.get("id") == MENU_ANCHOR:
                result.append({"type": "menuitem", "id": MENU_ITEM_ID, "label": MENU_ITEM_LABEL,
                               "command": COMMAND})
        return result
    return walk(nodes)


def open_wizard(window, show=True):
    from qtedit.projectwizard.dialog import ProjectWizard
    wizard = ProjectWizard(window)
    if show:
        wizard.show()
        wizard.raise_()
    return wizard


def ensure_registered():
    global _registered
    if _registered:
        return
    _registered = True
    from qtedit import keybindings
    from qtedit import prefs as prefs_module
    from qtedit.projectwizard import dialog
    prefs_module.DEFAULT_PREFS.setdefault(dialog.PROJECTS_DIR_PREF, dialog.default_projects_dir())
    keybindings.register_description(COMMAND, DESCRIPTION)

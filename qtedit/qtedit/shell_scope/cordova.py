"""Komodo IDE's scope_shell_cordova: the "cordova" namespace (its
subcommands, the installed and available platforms, the installed
plugins and the run targets), the Cordova Location on the Environment
preferences page and the Cordova CLI side toolbar button (in Komodo's
buildSystems group): Run Command, and Emulate, Run and Build for each
installed platform; Create and Run Command while the Places folder is
no Cordova project (Komodo's menuitemsInitialize, kept on the button as
menuitems_initialize for the "Add .." button).

The menu reads the installed platforms from the project's files
(platforms/platforms.json, package.json's cordova.platforms, the
platforms folder) instead of running `cordova platform list`, so that
it opens without waiting for the tool.

Komodo bugs not copied:
- `cordova platform list` was read only in its old one line form
  ("Installed platforms: android 4.1.1, ios 3.8.0"); since Cordova 5
  each platform is on a line of its own, which gave a single entry named
  "" (both forms are read now);
- `cordova plugin list` lines whose plugin name has a space
  (cordova-plugin-file-transfer 1.7.1 "File Transfer") were skipped;
- run targets with a version after a comma (iOS simulators
  "iPhone-12, 14.4") were skipped;
- Create ran `cordova create PATH` with PATH, which doesn't exist yet,
  as the working directory, so it failed; it runs in the nearest
  existing parent; the path and name weren't quoted, and an empty ID
  or name was passed on as "" arguments;
- whether the button shows was cached until a place or project event,
  so creating config.xml outside Komodo wasn't noticed; it is checked
  each time (one small file read), and remote places are skipped
  instead of failing on their URL;
- a Cordova Location with spaces broke the command line; it is quoted.
"""

import os
import re

from qtedit import shell_scope
from qtedit.shell_scope import common

PREF = "cordovaInterpreter"
NAME = "cordova"
LABEL = "Cordova CLI"
BUTTON_ID = "dynamic-button-cordova-cli"
ICON = "cordova"
GROUP = "buildSystems"
GROUP_ORDINAL = 400
ORDINAL = 500
MARKER = "cordova.apache.org"

_HEADER_RE = re.compile(r"^\s*(installed|available|deprecated)\s+platforms\s*:?\s*(.*)$", re.I)
_PLUGIN_RE = re.compile(r'^\s*(\S+)\s+(\S+)\s+"(.*)"\s*$')
_TARGET_HEADER_RE = re.compile(r"available\s+(.*?):", re.I)


def cordova(window=None):
    return common.tool(window or shell_scope.active_window(), PREF, NAME)


# -- parsers (phonegap.py uses them too) ----------------------------------

def platforms_from(text, kind):
    """`cordova platform list`: the "installed" or "available" platforms,
    {name: {description: version}}, in the one line and the per line
    form."""
    result = {}
    section = None
    for line in (text or "").splitlines():
        header = _HEADER_RE.match(line)
        if header:
            section = header.group(1).lower()
            rest = header.group(2)
        elif section is not None and line[:1].isspace() and line.strip():
            rest = line
        else:
            if line.strip():
                section = None
            continue
        if section != kind:
            continue
        for platform in rest.split(","):
            parts = platform.split()
            if not parts:
                continue
            result[parts[0]] = {"description": parts[1] if len(parts) > 1 else ""}
    return result


def plugins_from(text):
    """`cordova plugin list`: {name: {description: "id version",
    command: id}}."""
    result = {}
    for line in (text or "").splitlines():
        match = _PLUGIN_RE.match(line)
        if match:
            ident, version, name = match.groups()
            result[name] = {"description": f"{ident} {version}", "command": ident}
    return result


def targets_from(text):
    """`cordova run --list`: {target: {description: category, command:
    --target=target}}, the category the "Available ... :" line before it
    without its plural "s"."""
    result = {}
    category = ""
    for line in (text or "").strip().splitlines():
        entry = line.strip()
        header = _TARGET_HEADER_RE.search(entry)
        if header:
            category = header.group(1)[:-1] if header.group(1).endswith("s") else header.group(1)
            continue
        name, _comma, rest = entry.partition(",")
        name = name.strip()
        if not name or re.search(r"\s", name):
            continue
        description = f"{category}, {rest.strip()}" if rest.strip() and category else (category or rest.strip())
        result[name] = {"description": description, "command": f"--target={name}"}
    return result


def installed_platforms_in(root):
    """The project's installed platforms read from its files, in order."""
    if not root:
        return []
    data = common.read_json(os.path.join(root, "platforms", "platforms.json"))
    if data:
        return list(data)
    package = common.read_json(os.path.join(root, "package.json")) or {}
    platforms = (package.get("cordova") or {}).get("platforms") if isinstance(package.get("cordova"), dict) else None
    if isinstance(platforms, list) and platforms:
        return [str(p) for p in platforms]
    folder = os.path.join(root, "platforms")
    try:
        return sorted(n for n in os.listdir(folder) if os.path.isdir(os.path.join(folder, n)))
    except OSError:
        return []


def config_has(window, marker):
    """Whether the Places folder's config.xml mentions marker."""
    root = shell_scope.places_dir(window)
    if not root:
        return False
    try:
        with open(os.path.join(root, "config.xml"), encoding="utf-8", errors="replace") as f:
            return marker in f.read()
    except OSError:
        return False


# -- Create's dialog --------------------------------------------------------

def ask_project(window, title, start):
    """ko/modal's ID, Name and Path (a folder) fields: a dict, or None."""
    from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit,
                                   QPushButton, QWidget)
    dialog = QDialog(window)
    dialog.setWindowTitle(title)
    form = QFormLayout(dialog)
    ident, name, path = QLineEdit(), QLineEdit(), QLineEdit(start or "")
    browse = QPushButton("Browse")
    row = QWidget()
    row_layout = QHBoxLayout(row)
    row_layout.setContentsMargins(0, 0, 0, 0)
    row_layout.addWidget(path, 1)
    row_layout.addWidget(browse)

    def pick():
        chosen = QFileDialog.getExistingDirectory(dialog, "Path", path.text() or os.path.expanduser("~"))
        if chosen:
            path.setText(chosen)
    browse.clicked.connect(pick)
    form.addRow("ID", ident)
    form.addRow("Name", name)
    form.addRow("Path", row)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    data = {"id": ident.text().strip(), "name": name.text().strip(), "path": path.text().strip()}
    dialog.deleteLater()
    return data if accepted and data["path"] else None


def create_command(program, data):
    """`<program> create "PATH" [ID ["NAME"]]` and the folder to run it in."""
    path = os.path.abspath(os.path.expanduser(data["path"]))
    parts = [common.word(program), "create", common.quoted(path)]
    if data.get("id"):
        parts.append(data["id"])
        if data.get("name"):
            parts.append(common.quoted(data["name"].replace('"', '\\"')))
    parent = os.path.dirname(path)
    while parent and not os.path.isdir(parent) and os.path.dirname(parent) != parent:
        parent = os.path.dirname(parent)
    return " ".join(parts), path, parent


def create_project_with(window, program, title):
    """createProject: the ID, Name and Path asked for, `create` in the HUD,
    then the new config.xml opens."""
    data = ask_project(window, title, shell_scope.cwd(window))
    if not data:
        return None
    command, path, parent = create_command(program, data)

    def opened():
        config = os.path.join(path, "config.xml")
        if os.path.exists(config):
            common.open_path(window, config)
    return common.run_in_hud(window, command, parent, on_success=opened)


def platform_menu(window, program):
    """updateMenu's Emulate, Run and Build items for each installed
    platform, run in the Command Output tab in the Places folder."""
    root = shell_scope.places_dir(window)
    platforms = installed_platforms_in(root)
    items = []
    if not platforms:
        return items
    word = common.word(program)
    for verb, label in (("emulate", "Emulate"), ("run", "Run"), ("build", "Build")):
        items.append(None)
        for platform in platforms:
            items.append({"label": f"{label} {platform}",
                          "command": lambda v=verb, p=platform: common.run_command(window, f"{word} {v} {p}", root)})
    return items


# -- the namespace ----------------------------------------------------------

def _run_listing(args):
    window = shell_scope.active_window()
    _code, out, _err = common.run_tool(cordova(window), args, cwd=shell_scope.cwd(window))
    return out


def list_installed_platforms(_query, callback):
    return callback(platforms_from(_run_listing(["platform", "list"]), "installed"))


def list_available_platforms(_query, callback):
    return callback(platforms_from(_run_listing(["platform", "list"]), "available"))


def list_plugins(_query, callback):
    return callback(plugins_from(_run_listing(["plugin", "list"])))


def list_targets(_query, callback):
    return callback(targets_from(_run_listing(["run", "--list"])))


def namespace():
    installed = list_installed_platforms
    return {
        "command": lambda: common.word(cordova()),
        "description": "Mobile apps with HTML, CSS & JS",
        "env": {},
        "results": {
            "create": {"description": "Create a project",
                       "placeholder": "<PATH> [ID [NAME [CONFIG]]] [options] [PLATFORM...]", "results": {}},
            "help": {"description": "Get help for a command", "placeholder": "[command]", "results": {}},
            "build": {"description": "cordova prepare && cordova compile",
                      "placeholder": "[PROD] [TARGET] [EXP] [PLATS] [BUILDCONFIG] [-- POPTS]", "results": installed},
            "emulate": {"description": "cordova run --emulator", "placeholder": "[PLATFORM...] [-- [platformopts]]",
                        "results": installed},
            "info": {"description": "Generate project information", "placeholder": "", "results": {}},
            "requirements": {"description": "Checks and print out all the requirements for platforms specified",
                             "placeholder": "[PLATFORM ...]", "results": installed},
            "platform": {
                "description": "Manage project platforms",
                "placeholder": "<command> [options]",
                "results": {
                    "add": {"description": "add specified platforms", "placeholder": "<plat-spec> [...]",
                            "results": list_available_platforms},
                    "remove": {"description": "remove specified platforms", "placeholder": "<platform> [...]",
                               "results": installed},
                    "list": {"description": "list all installed and available platforms"},
                    "update": {"description": "update the version of Cordova used for a specific platform",
                               "placeholder": "<plat-spec>", "results": installed},
                    "check": {"description": "list platforms which can be updated by `cordova platform update`"},
                }},
            "plugin": {
                "description": "Manage project plugins",
                "placeholder": "<command> [options]",
                "results": {
                    "add": {"description": "add specified plugins",
                            "placeholder": "<pluginid>|<directory>|<giturl> [...]"},
                    "remove": {"description": "remove plugins with the given IDs", "placeholder": "<pluginid> [...]",
                               "results": list_plugins},
                    "list": {"description": "list currently installed plugins"},
                    "search": {"description": "search the plugin registry for plugins matching the keywords",
                               "placeholder": "[<keyword>] [...]"},
                }},
            "prepare": {"description": "Copy files into platform(s) for building", "placeholder": "[PLATFORM..]",
                        "results": installed},
            "compile": {"description": "Build platform(s)",
                        "placeholder": "[PROD] [TARGET] [EXP] [PLATS] [BUILDCONFIG] [-- POPTS]",
                        "results": list_targets},
            "clean": {"description": "Cleanup project from build artifacts", "placeholder": "[PLATFORM..]",
                      "results": installed},
            "run": {"description": "Run project (including prepare && compile)",
                    "placeholder": "[MODE] [PROD] [TARGET] [EXP] [PLATS] [BUILDCONFIG] [-- POPTS]",
                    "results": list_targets},
            "serve": {"description": "Run project with a local webserver (including prepare)",
                      "placeholder": "[PORT]"},
        },
    }


# -- the side toolbar button -------------------------------------------------

def is_enabled(window):
    return config_has(window, MARKER)


def menu_items(window):
    """updateMenu."""
    items = [{"label": "Run Command ..", "command": lambda: common.show_subscope(window, NAME)}]
    return items + platform_menu(window, cordova(window))


def initialize_menu_items(window):
    """updateMenuInit (menuitemsInitialize)."""
    return [
        {"label": "Create", "command": lambda: create_project(window)},
        {"label": "Run Command ..", "command": lambda: common.show_subscope(window, NAME)},
    ]


def create_project(window):
    return create_project_with(window, cordova(window), "Initializing Cordova workspace")


def register_button(button_id, label, icon, menuitems, initialize_items, enabled, ordinal):
    """dynBtn.register in the buildSystems group, with Komodo's
    menuitemsInitialize as the button's menuitems_initialize."""
    return common.register_button(button_id, label, icon, menuitems, enabled, ordinal=ordinal, group=GROUP,
                                  group_ordinal=GROUP_ORDINAL, initialize=initialize_items)


def register():
    shell_scope.register_namespace(NAME, namespace())
    shell_scope.inject_interpreter_pref("environ", "environ-prefs-groupbox", PREF, "Cordova Location")
    register_button(BUTTON_ID, LABEL, ICON, menu_items, initialize_menu_items, is_enabled, ORDINAL)

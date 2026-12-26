"""Komodo IDE's scope_shell_composer: the "composer" namespace, the Composer
side toolbar button (Initialize with a package name, Install Package,
Run Command) and the Composer Location box on the PHP preferences page.

Komodo bugs not copied:
- remove listed `composer show --self`, which describes the root package
  and not what is installed, so it found next to nothing; the direct
  dependencies (`composer show --direct --format=json`) are listed, and
  composer.json's require and require-dev when nothing is installed yet;
- require with an empty query ran `composer search null`; nothing is
  searched then;
- only the query's first \\w+ word was searched, which cut "vendor/name"
  at the "/"; slashes, dashes and dots count;
- search parsed the text output, where composer 2 marks abandoned
  packages with a "! Abandoned !" word after the name; `--format=json`
  is read (the text still where an older composer has no JSON);
- Initialize ran `composer init --name "<name>"` with the name as typed,
  so a quote in it broke (or extended) the shell command, and an empty
  name failed; the name is checked against composer's format and quoted;
- Install Package looked up the fixed result id "composerrequire", which
  missed whenever the Composer Location pref was a path; the id is built
  from the command as the Shell scope builds it;
- the program was put on the command line unquoted, which broke paths
  with spaces; it's quoted like npm's.
"""

import json
import os
import re
import shlex

from qtedit import shell_scope
from qtedit.shell_scope import common

PREF = "composerDefaultInterpreter"
BUTTON_ID = "dynamic-button-composer"
MAX_RESULTS_PREF = "commando_search_max_results"
_WORD_RE = re.compile(r"^[\w./-]+")
NAME_RE = re.compile(r"^[a-z0-9]([_.-]?[a-z0-9]+)*/[a-z0-9](([_.]|-{1,2})?[a-z0-9]+)*$")
_SHOW_RE = re.compile(r"^([0-9A-Za-z_.-]+/[0-9A-Za-z_.-]+)\s+(\S+)", re.M)
QUIET = ["--no-ansi", "--no-interaction"]

COMMANDS = {
    "about": "Short information about Composer",
    "archive": "Create an archive of this composer package",
    "audit": "Checks for security vulnerability advisories for installed packages",
    "browse": "Opens the package's repository URL or homepage in your browser.",
    "bump": "Increases the lower limit of your composer.json requirements to the currently installed versions",
    "check-platform-reqs": "Check that platform requirements are satisfied",
    "clear-cache": "Clears composer's internal package cache.",
    "clearcache": "Clears composer's internal package cache.",
    "config": "Set config options",
    "create-project": "Create new project from a package into given directory.",
    "depends": "Shows which packages depend on the given package",
    "diagnose": "Diagnoses the system to identify common errors.",
    "dump-autoload": "Dumps the autoloader",
    "dumpautoload": "Dumps the autoloader",
    "exec": "Executes a vendored binary/script",
    "fund": "Discover how to help fund the maintenance of your dependencies",
    "global": "Allows running commands in the global composer dir ($COMPOSER_HOME).",
    "help": "Displays help for a command",
    "home": "Opens the package's repository URL or homepage in your browser.",
    "info": "Show information about packages",
    "init": "Creates a basic composer.json file in current directory.",
    "install": "Installs the project dependencies from the composer.lock file if present, "
               "or falls back on the composer.json.",
    "licenses": "Show information about licenses of dependencies",
    "list": "Lists commands",
    "outdated": "Shows a list of installed packages that have updates available",
    "prohibits": "Shows which packages prevent the given package from being installed",
    "reinstall": "Uninstalls and reinstalls the given package names",
    "run-script": "Run the scripts defined in composer.json.",
    "search": "Search for packages",
    "self-update": "Updates composer.phar to the latest version.",
    "selfupdate": "Updates composer.phar to the latest version.",
    "show": "Show information about packages",
    "status": "Show a list of locally modified packages",
    "suggests": "Shows package suggestions",
    "update": "Updates your dependencies to the latest version according to composer.json, "
              "and updates the composer.lock file.",
    "validate": "Validates a composer.json",
    "why": "Shows which packages cause the given package to be installed",
    "why-not": "Shows which packages prevent the given package from being installed",
}


def composer(window=None):
    return common.tool(window or shell_scope.active_window(), PREF, "composer")


def _first_word(query):
    match = _WORD_RE.match(query.strip())
    return match.group(0) if match else ""


def _max_results(window):
    try:
        return int(shell_scope.file_pref(window, MAX_RESULTS_PREF, 50))
    except (TypeError, ValueError):
        return 50


def search_from(text, max_results=50):
    """`composer search --format=json` (or its text lines "vendor/name
    description"): {name: {command, description}}."""
    result = {}
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if isinstance(data, list):
        for entry in data:
            if len(result) >= max_results:
                break
            if isinstance(entry, dict) and "/" in str(entry.get("name") or ""):
                result[entry["name"]] = {"command": entry["name"], "description": entry.get("description") or ""}
        return result
    for line in (text or "").splitlines():
        if len(result) >= max_results:
            break
        words = line.split()
        if not words or "/" not in words[0]:
            continue
        name, rest = words[0], words[1:]
        if rest[:2] == ["!", "Abandoned"] and rest[2:3] == ["!"]:
            rest = rest[3:]
        result[name] = {"command": name, "description": " ".join(rest)}
    return result


def search_install(query, callback):
    """searchInstall: `composer search` for the query's first word."""
    word = _first_word(query)
    if not word:
        return callback({})
    window = shell_scope.active_window()
    code, out, err = common.run_tool(composer(window), ["search", "--format=json", word] + QUIET,
                                     cwd=shell_scope.cwd(window))
    if code != 0 and "format" in err:  # a composer without --format: its text
        _code, out, _err = common.run_tool(composer(window), ["search", word] + QUIET, cwd=shell_scope.cwd(window))
    return callback(search_from(out, _max_results(window)))


def installed_from(text):
    """`composer show --direct --format=json` (or its text lines "vendor/name
    version description"): {name: {command, description: version}}."""
    result = {}
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if isinstance(data, dict):
        for entry in data.get("installed") or []:
            if isinstance(entry, dict) and "/" in str(entry.get("name") or ""):
                result[entry["name"]] = {"command": entry["name"], "description": str(entry.get("version") or "")}
        return result
    for match in _SHOW_RE.finditer(text or ""):
        result[match.group(1)] = {"command": match.group(1), "description": match.group(2)}
    return result


def required_from(path):
    """composer.json's require and require-dev packages (not php and
    the extensions): {name: {command, description: constraint}}."""
    data = common.read_json(path) if path else None
    result = {}
    for section in ("require", "require-dev"):
        requires = (data or {}).get(section)
        for name, constraint in (requires.items() if isinstance(requires, dict) else ()):
            if "/" in name:
                result[name] = {"command": name, "description": str(constraint)}
    return result


def list_installed(_query, callback):
    window = shell_scope.active_window()
    directory = shell_scope.cwd(window)
    _code, out, _err = common.run_tool(composer(window), ["show", "--direct", "--format=json"] + QUIET,
                                       cwd=directory)
    result = installed_from(out)
    if not result:
        result = required_from(os.path.join(directory, "composer.json"))
    return callback(result)


def namespace():
    results = {
        "require": {"description": "Adds required packages to your composer.json and installs them",
                    "results": search_install, "weight": 10},
        "remove": {"description": "Removes a package from the require or require-dev",
                   "results": list_installed, "weight": 10},
    }
    for command, description in COMMANDS.items():
        results[command] = {"description": description}
    return {
        "command": lambda: common.quoted(composer()),
        "description": "Dependency Manager for PHP",
        "env": {},
        "results": results,
    }


def is_enabled(window):
    return common.places_file(window, "composer.json") is not None


def menu_items(window):
    """updateMenu."""
    return [
        {"label": "Initialize", "command": lambda: initialize(window)},
        {"label": "Install Package",
         "command": lambda: common.show_subscope(window, "composer", common.subscope_id(composer(window), "require"))},
        {"label": "Run Command ..", "command": lambda: common.show_subscope(window, "composer")},
    ]


def _parent(window):
    return window if hasattr(window, "isWindow") else None


def ask_name(window):
    """The modal's Name field: the package name, or None."""
    from qtedit import dialogs
    return dialogs.prompt("Name\nMust be in the format: namespace/name-name", title="Initialize composer.json",
                          parent=_parent(window))


def _alert(window, text):
    from qtedit import dialogs
    from qtedit.prefs import get_global_prefs
    dialogs.alert(get_global_prefs(), text, parent=_parent(window))


def initialize(window):
    """initializePackage: `composer init -n --name <name>` in a folder,
    then its composer.json opens."""
    name = ask_name(window)
    if name is None:
        return None
    name = name.strip()
    if not NAME_RE.match(name):
        _alert(window, f'"{name}" is not a package name: it must be in the format namespace/name-name '
                       "(lowercase letters, digits, dashes, dots and underscores).")
        return None
    start = shell_scope.places_dir(window) or shell_scope.cwd(window)
    path = common.ask_directory(window, "Where do you want to initialize a new composer.json?", start)
    if not path:
        return None

    def opened():
        package = os.path.join(path, "composer.json")
        if os.path.exists(package):
            common.open_path(window, package)
        common.refresh_buttons()
    command = f"{common.quoted(composer(window))} init -n --name {shlex.quote(name)}"
    return common.run_in_hud(window, command, path, on_success=opened)


def register():
    shell_scope.register_namespace("composer", namespace())
    shell_scope.inject_interpreter_pref("php", "defaultPHPInterpreterGroupBox", PREF, "Composer Location")
    common.register_button(BUTTON_ID, "Composer", "php", menu_items, is_enabled, initialize=menu_items)

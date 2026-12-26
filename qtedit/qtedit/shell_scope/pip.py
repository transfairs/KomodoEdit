"""Komodo IDE's scope_shell_pip: the "pip" and "pip3" namespaces, the Pip
side toolbar button (Initialize, Install Package, Run Command) and the
Pip Location boxes on the Python and Python 3 preferences pages.

Komodo bugs not copied:
- install ran `pip search`, which PyPI turned off in 2021 (it only
  prints an error now); the PyPI JSON API is asked for the exact name
  typed instead;
- uninstall parsed `pip list`'s old "name (version)" lines, which pip
  stopped printing in pip 10; `pip list --format=json` is read;
- the menu used the namespace "pip2" for Python projects, which was never
  registered, so Install Package and Run Command opened nothing; Python
  projects use "pip";
- Install Package looked up the fixed result id "pip<suffix>install",
  which missed whenever the Pip Location pref was a path; the id is
  built from the command as the Shell scope builds it;
- the program was put on the command line unquoted, which broke paths
  with spaces; it's quoted like npm's;
- only the query's first \\w+ word was searched, which cut names like
  "python-dateutil" or "zope.interface" short; dashes and dots count;
- the button only showed for requirements.txt and setup.py; projects
  with only a pyproject.toml (today's default) show it too;
- the namespace descriptions still said "(Python 2)"; "pip" is whatever
  pip comes first on the PATH.
"""

import json
import os
import re
import urllib.parse
import urllib.request

from qtedit import shell_scope
from qtedit.shell_scope import common

PREFS = {"pip": "pipDefaultInterpreter", "pip3": "pip3DefaultInterpreter"}
BUTTON_ID = "dynamic-button-pip"
PYPI_URL = "https://pypi.org/pypi/{}/json"
PROJECT_FILES = ("requirements.txt", "setup.py", "pyproject.toml")
_WORD_RE = re.compile(r"^[\w.-]+")

DESCRIPTIONS = {
    "pip": "The PyPA recommended tool for installing Python packages",
    "pip3": "The PyPA recommended tool for installing Python packages (Python 3)",
}

COMMANDS = {
    "download": "Download packages",
    "freeze": "Output installed packages in requirements format",
    "inspect": "Inspect the python environment",
    "list": "List installed packages",
    "show": "Show information about installed packages",
    "check": "Verify installed packages have compatible dependencies",
    "config": "Manage local and global configuration",
    "search": "Search an index for packages (PyPI turned this off, other indexes may still answer)",
    "cache": "Inspect and manage pip's wheel cache",
    "index": "Inspect information available from package indexes",
    "wheel": "Build wheels from your requirements",
    "hash": "Compute hashes of package archives",
    "debug": "Show information useful for debugging",
    "help": "Show help for commands",
}


def pip(name="pip", window=None):
    return common.tool(window or shell_scope.active_window(), PREFS[name], name)


def _first_word(query):
    match = _WORD_RE.match(query.strip())
    return match.group(0) if match else ""


def pypi_entry(data):
    """A PyPI JSON API answer: {name: {description}}."""
    info = (data or {}).get("info") or {}
    name = info.get("name")
    if not name:
        return {}
    summary = info.get("summary") or ""
    version = info.get("version") or ""
    description = f"{summary} ({version})" if summary and version else summary or version
    return {name: {"description": description}}


def search_install(name, query, callback):
    """searchInstall: the PyPI project of the name typed (PyPI has no
    search API any more)."""
    word = _first_word(query)
    if not word:
        return callback({})
    try:
        with urllib.request.urlopen(PYPI_URL.format(urllib.parse.quote(word)), timeout=20) as response:
            if response.status != 200:
                return callback({})
            data = json.load(response)
    except (OSError, ValueError):
        return callback({})
    return callback(pypi_entry(data if isinstance(data, dict) else {}))


def list_installed_from(text):
    """`pip list --format=json`: {name: {description: version}}."""
    try:
        data = json.loads(text or "[]")
    except ValueError:
        return {}
    result = {}
    for entry in data if isinstance(data, list) else []:
        if isinstance(entry, dict) and entry.get("name"):
            result[entry["name"]] = {"description": str(entry.get("version") or "")}
    return result


def list_installed(name, _query, callback):
    window = shell_scope.active_window()
    _code, out, _err = common.run_tool(pip(name, window), ["list", "--format=json", "--disable-pip-version-check"],
                                       cwd=shell_scope.cwd(window))
    return callback(list_installed_from(out))


def namespace(name="pip"):
    results = {
        "install": {"description": "Install packages", "weight": 10,
                    "results": lambda query, callback: search_install(name, query, callback)},
        "uninstall": {"description": "Uninstall packages", "command": "uninstall -y", "weight": 10,
                      "results": lambda query, callback: list_installed(name, query, callback)},
    }
    for command, description in COMMANDS.items():
        results[command] = {"description": description}
    return {
        "command": lambda: common.quoted(pip(name)),
        "description": DESCRIPTIONS[name],
        "env": {},
        "results": results,
    }


def pip_suffix(window):
    """getPipSuffix: "3" for Python 3 projects, else "" (the "pip"
    namespace)."""
    return "3" if shell_scope.project_pref(window, "projectLanguage", "") == "Python3" else ""


def is_enabled(window):
    return common.places_file(window, *PROJECT_FILES) is not None


def menu_items(window):
    """updateMenu."""
    name = "pip" + pip_suffix(window)
    return [
        {"label": "Initialize", "command": lambda: initialize(window)},
        {"label": "Install Package",
         "command": lambda: common.show_subscope(window, name, common.subscope_id(pip(name, window), "install"))},
        {"label": "Run Command ..", "command": lambda: common.show_subscope(window, name)},
    ]


def _alert(window, text):
    from qtedit import dialogs
    from qtedit.prefs import get_global_prefs
    dialogs.alert(get_global_prefs(), text, parent=window if hasattr(window, "isWindow") else None)


def initialize(window):
    """initializePackage: an empty requirements.txt in a folder, opened."""
    start = shell_scope.places_dir(window) or shell_scope.cwd(window)
    path = common.ask_directory(window, "Where do you want to initialize a new requirements.txt?", start)
    if not path:
        return None
    target = os.path.join(path, "requirements.txt")
    if os.path.exists(target):
        _alert(window, "requirements.txt already exists at " + path)
        return None
    with open(target, "w", encoding="utf-8"):
        pass
    common.open_path(window, target)
    common.refresh_buttons()
    return target


def register():
    shell_scope.register_namespace("pip", namespace("pip"))
    shell_scope.register_namespace("pip3", namespace("pip3"))
    shell_scope.inject_interpreter_pref("python", "defaultPythonInterpreterGroupBox", PREFS["pip"], "Pip Location")
    shell_scope.inject_interpreter_pref("python3", "defaultPython3InterpreterGroupBox", PREFS["pip3"],
                                        "Pip Location")
    common.register_button(BUTTON_ID, "Pip", "python", menu_items, is_enabled, initialize=menu_items)

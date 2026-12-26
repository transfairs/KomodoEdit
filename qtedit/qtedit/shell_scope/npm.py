"""Komodo IDE's scope_shell_npm: the "npm" namespace, the Node Package
Manager side toolbar button (Initialize, Install Package, Run Command,
package.json's scripts) and the NPM Location on the Node.js
preferences page.

Komodo bugs not copied:
- install searched skimdb.npmjs.com's _all_docs, an endpoint npm shut
  down; the registry's search API is asked instead;
- the subcommand "unstar " had a trailing space, so it never matched;
- `npm ls` entries were split at the first "@", which lost scoped
  packages (@scope/name); the version's "@" is the last one.
"""

import json
import os
import re
import urllib.parse
import urllib.request

from qtedit import shell_scope
from qtedit.shell_scope import common

PREF = "npmDefaultInterpreter"
BUTTON_ID = "dynamic-button-node-package-manager"
SEARCH_URL = "https://registry.npmjs.org/-/v1/search?size=100&text={}"
_LS_RE = re.compile(r"\u2500 (.+?)(?:\r|\n|$)")

COMMANDS = ["adduser", "bin", "bugs", "completion", "dedupe", "deprecate", "docs", "faq", "get", "help",
            "help-search", "link", "ls", "outdated", "pack", "prefix", "prune", "publish", "rebuild", "repo",
            "restart", "root", "run-script", "search", "set", "shrinkwrap", "star", "unstar", "stars", "start",
            "stop", "submodule", "tag", "test", "unpublish", "update", "version", "view", "whoami", "npm"]


def npm(window=None):
    return common.tool(window or shell_scope.active_window(), PREF, "npm")


def search_install(query, callback):
    """searchInstall: packages whose names start like the query's first
    word ("komodo" without one)."""
    match = re.match(r"^[\w@/.-]+", query)
    text = match.group(0) if match else "komodo"
    try:
        with urllib.request.urlopen(SEARCH_URL.format(urllib.parse.quote(text)), timeout=20) as response:
            if response.status != 200:
                return callback({})
            data = json.load(response)
    except (OSError, ValueError):
        return callback({})
    result = {}
    for entry in data.get("objects", []):
        package = entry.get("package") or {}
        if package.get("name"):
            result[package["name"]] = {"description": package.get("description") or ""}
    return callback(result)


def list_installed_from(text):
    """`npm ls --depth=0` output: {name@version: {command: name}}."""
    result = {}
    for match in _LS_RE.finditer(text):
        entry = match.group(1).strip()
        name, at, _version = entry.rpartition("@")
        if not at or not name:
            name = entry
        result[entry] = {"command": name}
    return result


def list_installed(_query, callback):
    window = shell_scope.active_window()
    _code, out, _err = common.run_tool(npm(window), ["ls", "--depth=0"], cwd=shell_scope.cwd(window))
    return callback(list_installed_from(out))


def namespace():
    return {
        "command": lambda: common.quoted(npm()),
        "description": "A package manager for JavaScript, and the default for Node.js",
        "env": {},
        "results": [
            {"command": "install", "results": search_install, "weight": 10},
            {"command": "uninstall", "results": list_installed, "weight": 10},
            {"command": ["init", ":ot"]},
            *COMMANDS,
            {"command": "cache", "results": ["add", "ls", "clean"]},
            {"command": "config", "results": ["set", "get", "delete", "list", "edit"]},
            {"command": "owner", "results": ["add", "rm", "ls"]},
        ],
    }


def is_enabled(window):
    return common.places_file(window, "node_modules", "package.json") is not None


def menu_items(window):
    """updateMenu."""
    items = [
        {"label": "Initialize", "command": lambda: initialize(window)},
        {"label": "Install Package",
         "command": lambda: common.show_subscope(window, "npm", common.subscope_id(npm(window), "install"))},
        {"label": "Run Command ..", "command": lambda: common.show_subscope(window, "npm")},
    ]
    path = common.places_file(window, "package.json")
    contents = common.read_json(path) if path else None
    scripts = contents.get("scripts") if contents else None
    if isinstance(scripts, dict) and scripts:
        items.append(None)
        program = common.quoted(npm(window))
        root = os.path.dirname(path)
        for name, script in scripts.items():
            items.append({"label": f"Script: {name}", "acceltext": str(script),
                          "command": lambda n=name: common.run_command(window, f"{program} run {n}", root)})
    return items


def initialize(window):
    """initializePackage: `npm init -f` in a folder, then its
    package.json opens."""
    path = common.ask_directory(window, "Where do you want to initialize a new package.json?",
                                shell_scope.cwd(window))
    if not path:
        return None

    def opened():
        package = os.path.join(path, "package.json")
        if os.path.exists(package):
            common.open_path(window, package)
    return common.run_in_hud(window, f"{common.quoted(npm(window))} init -f", path, on_success=opened)


def register():
    shell_scope.register_namespace("npm", namespace())
    shell_scope.inject_interpreter_pref("nodejs", "defaultNodejsInterpreterGroupBox", PREF, "NPM Location")
    common.register_button(BUTTON_ID, "Node Package Manager", "npm", menu_items, is_enabled, initialize=menu_items)

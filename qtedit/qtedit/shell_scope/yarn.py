"""Komodo IDE's scope_shell_yarn: the "yarn" namespace, the Yarn Package
Manager side toolbar button (Initialize, Add Package, Run Command,
package.json's scripts) and the Yarn Location on the Node.js
preferences page.

Komodo bugs not copied:
- add searched skimdb.npmjs.com's _all_docs, an endpoint npm shut down;
  the registry's search API is asked instead (npm.search_install), and
  scoped or dashed names (@scope/name, left-pad) are searched whole
  instead of up to the first non-word character;
- remove (and global remove) were described as "Publishes a package to
  a package manager", a copy of publish's text;
- `yarn ls` is deprecated in Yarn 1 and gone in Yarn 2+ (berry): Yarn 1
  is asked `yarn list --depth=0 --json`, berry `yarn info --name-only
  --json`, with the tree text read as a fallback;
- installed entries were split at the first "@", which lost scoped
  packages (@scope/name); the version's "@" is the first one after the
  name;
- global remove and global upgrade listed the project's packages; they
  list the global ones (`yarn global list`);
- the menu's scripts ran in placesPath, a variable undefined there, so
  they failed; they run in package.json's folder;
- the menu ran `yarn <script>`, so a script named like a yarn command
  (add, install) ran that command; it runs `yarn run <script>`;
- Initialize ran the npm Location pref (npmDefaultInterpreter) with
  "yarn" as its default; it runs the Yarn Location;
- the executable was not quoted on the command line, so a path with
  spaces broke every command.
"""

import json
import os
import re

from qtedit import shell_scope
from qtedit.shell_scope import common, npm

PREF = "yarnDefaultInterpreter"
BUTTON_ID = "dynamic-button-yarn-package-manager"
_TREE_RE = re.compile(r"\u2500 (.+?)(?:\r|\n|$)")
_GLOBAL_RE = re.compile(r'"([^"\s]+)" has binaries')

ADD = "adds a package to use in your current package"
REMOVE = "Removes a package from your current package"
BIN = "Displays the location of the yarn bin folder"
LS = "List installed packages"
UPGRADE = "Upgrades packages to their latest version based on the specified range"


def yarn(window=None):
    return common.tool(window or shell_scope.active_window(), PREF, "yarn")


def package_name(entry):
    """name@version (or name@npm:version): the name, scoped ones too."""
    entry = entry.strip().strip('"')
    at = entry.find("@", 1)
    return entry[:at] if at > 0 else entry


def is_classic(window=None):
    """Yarn 1 (classic); berry (2+) otherwise."""
    _code, out, _err = common.run_tool(yarn(window), ["--version"], cwd=shell_scope.cwd(window))
    return not out.strip() or out.strip().startswith(("0.", "1."))


def installed_from(text):
    """`yarn list --depth=0 --json` (Yarn 1), `yarn info --name-only
    --json` (berry) or their tree text: {name@version: {command: name}}."""
    names = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line.startswith(("{", '"')):
            continue
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, str):
            names.append(data)
        elif isinstance(data, dict) and data.get("type") == "tree":
            names.extend(tree.get("name", "") for tree in (data.get("data") or {}).get("trees") or [])
        elif isinstance(data, dict) and isinstance(data.get("value"), str):
            names.append(data["value"])
    if not names:
        names = [match.group(1).strip() for match in _TREE_RE.finditer(text or "")]
    return {name: {"command": package_name(name)} for name in names if name}


def list_installed(_query, callback):
    window = shell_scope.active_window()
    args = ["list", "--depth=0", "--json"] if is_classic(window) else ["info", "--name-only", "--json"]
    _code, out, _err = common.run_tool(yarn(window), args, cwd=shell_scope.cwd(window))
    return callback(installed_from(out))


def global_from(text):
    """`yarn global list` (text or --json): {name@version: {command: name}}."""
    result = {}
    for match in _GLOBAL_RE.finditer((text or "").replace('\\"', '"')):
        result[match.group(1)] = {"command": package_name(match.group(1))}
    return result


def list_global(_query, callback):
    window = shell_scope.active_window()
    _code, out, _err = common.run_tool(yarn(window), ["global", "list"], cwd=shell_scope.cwd(window))
    return callback(global_from(out))


def package_json(window):
    """getCwd()'s package.json, or None."""
    path = os.path.join(shell_scope.cwd(window), "package.json")
    return path if os.path.exists(path) else None


def scripts_of(window):
    """listScripts: package.json's scripts {name: {description: script}},
    None without a package.json (or a broken one)."""
    path = package_json(window)
    contents = common.read_json(path) if path else None
    if contents is None:
        return None
    scripts = contents.get("scripts")
    if not isinstance(scripts, dict):
        return {}
    return {str(name): {"description": str(script)} for name, script in scripts.items()}


def list_scripts(_query, callback):
    return callback(scripts_of(shell_scope.active_window()) or {})


def search_install(query, callback):
    return npm.search_install(query, callback)


def namespace():
    return {
        "command": lambda: common.quoted(yarn()),
        "description": "A package manager for JavaScript, and the default for Node.js",
        "env": {},
        "results": {
            "add": {"description": ADD, "placeholder": "[packages ...] [flags]", "results": search_install,
                    "weight": 10},
            "init": {"command": ["init", ":ot"], "description": "Initializes the development of a package",
                     "placeholder": "[flags]", "weight": 10},
            "publish": {"description": "Publishes a package to a package manager",
                        "placeholder": "[<tarball>|<folder>] [--tag <tag>] [--access <public|restricted>]",
                        "weight": 10},
            "remove": {"description": REMOVE, "placeholder": "[packages ...] [flags]", "results": list_installed,
                       "weight": 10},
            "access": {"placeholder": "[public|restricted|grant|revoke|ls-packages|ls-collaborators|edit] [flags]"},
            "bin": {"description": BIN},
            "cache": {"placeholder": "[ls|dir|clean] [flags]", "results": {
                "ls": {"description": "Print out every cached package", "placeholder": "[flags]"},
                "dir": {"description": "Print out the path where yarn's global cache is currently stored",
                        "placeholder": "[flags]"},
                "clean": {"description": "Clear the local cache, it will be populated again the next time yarn "
                                         "or yarn install is run", "placeholder": "[flags]"},
            }},
            "check": {"description": "Verifies that versions of the package dependencies in the current "
                                     "project's package.json matches that of yarn's lock file",
                      "placeholder": "[flags]"},
            "clean": {"description": "Cleans and removes unnecessary files from package dependencies",
                      "placeholder": "[flags]"},
            "config": {"description": "Manages the yarn configuration files",
                       "placeholder": "[set|get|delete|list] [flags]", "results": {
                           "set": {"description": "Sets the config key to a certain value",
                                   "placeholder": "<key> <value> [-g|--global] [flags]"},
                           "get": {"description": "Echoes the value for a given key", "placeholder": "<key> [flags]"},
                           "delete": {"description": "Deletes a given key from the config",
                                      "placeholder": "<key> [flags]"},
                           "list": {"description": "Displays the current configuration", "placeholder": "[flags]"},
                       }},
            "generate-lock-entry": {"description": "Generates a lock file entry", "placeholder": "[flags]"},
            "global": {"description": "Install packages globally on your operating system",
                       "placeholder": "[add|bin|ls|remove|upgrade] [flags]", "results": {
                           "add": {"description": ADD, "placeholder": "[packages ...] [flags]",
                                   "results": search_install, "weight": 10},
                           "bin": {"description": BIN},
                           "remove": {"description": REMOVE, "placeholder": "[packages ...] [flags]",
                                      "results": list_global, "weight": 10},
                           "ls": {"description": LS, "placeholder": "[flags]"},
                           "upgrade": {"description": UPGRADE, "placeholder": "[package[@version|@tag]] [flags]",
                                       "results": list_global},
                       }},
            "info": {"description": "Show information about a package", "placeholder": "<package> [<field>] [flags]"},
            "licenses": {"description": "List licenses for installed packages",
                         "placeholder": "[ls|generate-disclaimer] [flags]", "results": {
                             "ls": {"description": "List licenses for installed packages", "placeholder": "[flags]"},
                             "generate-disclaimer": {"description": "return a sorted list of licenses from all the "
                                                                    "packages you have installed",
                                                     "placeholder": "[flags]"},
                         }},
            "link": {"description": "Symlink a package folder during development",
                     "placeholder": "[package...] [flags]"},
            "login": {"description": "Store registry username and email", "placeholder": "[flags]"},
            "logout": {"description": "Clear registry username and email", "placeholder": "[flags]"},
            "ls": {"description": LS, "placeholder": "[flags]"},
            "outdated": {"description": "Checks for outdated package dependencies",
                         "placeholder": "[package...] [flags]"},
            "owner": {"description": "Manage package owners", "placeholder": "[add|rm|ls] [flags]", "results": {
                "ls": {"description": "Lists all of the owners of a <package>", "placeholder": "<package> [flags]"},
                "add": {"description": "Adds the <user> as an owner of the <package>",
                        "placeholder": "<user> <package> [flags]"},
                "rm": {"description": "Removes the <user> as an owner of the <package>",
                       "placeholder": "<user> <package> [flags]"},
            }},
            "pack": {"description": "Creates a compressed gzip archive of package dependencies",
                     "placeholder": "[flags]"},
            "run": {"description": "Runs a defined package script", "placeholder": "[script] [-- <args>]",
                    "results": list_scripts},
            "self-update": {"description": "Update Yarn to the latest available version", "placeholder": "[flags]"},
            "tag": {"description": "Add, remove, or list tags on a package", "placeholder": "[add|rm|ls] [flags]",
                    "results": {
                        "add": {"description": "Add a tag named <tag> for a specific <version> of a <package>",
                                "placeholder": "<package>@<version> <tag> [flags]", "results": list_installed},
                        "remove": {"description": "Remove a tag named <tag> from a <package> that is no longer in "
                                                  "use", "placeholder": "<package> <tag> [flags]",
                                   "results": list_installed},
                        "ls": {"description": "List all of the tags for a <package>",
                               "placeholder": "<package> [flags]", "results": list_installed},
                    }},
            "team": {"description": "Manage teams in organizations, and change team memberships",
                     "placeholder": "[create|destroy|add|rm|ls] [flags]", "results": {
                         "create": {"description": "Create a new team", "placeholder": "<scope:team> [flags]"},
                         "destroy": {"description": "Destroys an existing team",
                                     "placeholder": "<scope:team> [flags]"},
                         "add": {"description": "Add a user to an existing team",
                                 "placeholder": "<scope:team> <user> [flags]"},
                         "rm": {"description": "Remove a user from a team they belong to",
                                "placeholder": "<scope:team> <user> [flags]"},
                         "ls": {"description": "If performed on an organization name, will return a list of "
                                               "existing teams under that organization. If performed on a team, it "
                                               "will instead return a list of all users belonging to that "
                                               "particular team.", "placeholder": "<scope>|<scope:team> [flags]"},
                     }},
            "unlink": {"description": "Unlink a previously created symlink for a package",
                       "placeholder": "[package] [flags]", "results": list_installed},
            "upgrade": {"description": UPGRADE, "placeholder": "[package[@version|@tag]] [flags]",
                        "results": list_installed},
            "upgrade-interactive": {"description": "Interactively upgrades packages to their latest version based "
                                                   "on the specified range",
                                    "placeholder": "[package[@version|@tag]] [flags]", "results": list_installed},
            "version": {"description": "Updates the package version", "placeholder": "[flags]"},
            "versions": {"description": "Get versions of installed packages", "placeholder": "[flags]"},
            "why": {"description": "Show information about why a package is installed",
                    "placeholder": "<query> [flags]", "results": list_installed},
        },
    }


def is_enabled(window):
    """node_modules or package.json in getCwd()."""
    root = shell_scope.cwd(window)
    return any(os.path.exists(os.path.join(root, name)) for name in ("node_modules", "package.json"))


def menu_items(window):
    """updateMenu."""
    items = [
        {"label": "Initialize", "command": lambda: initialize(window)},
        {"label": "Add Package",
         "command": lambda: common.show_subscope(window, "yarn", common.subscope_id(yarn(window), "add"))},
        {"label": "Run Command ..", "command": lambda: common.show_subscope(window, "yarn")},
    ]
    scripts = scripts_of(window)
    if not scripts:
        return items
    items.append(None)
    program = common.quoted(yarn(window))
    root = os.path.dirname(package_json(window))
    for name, data in scripts.items():
        items.append({"label": f"Script: {name}", "acceltext": data["description"],
                      "command": lambda n=name: common.run_command(window, f"{program} run {n}", root)})
    return items


def initialize(window):
    """initializePackage: `yarn init -y` in a folder, then its
    package.json opens."""
    path = common.ask_directory(window, "Where do you want to initialize a new package.json?",
                                shell_scope.cwd(window))
    if not path:
        return None

    def opened():
        package = os.path.join(path, "package.json")
        if os.path.exists(package):
            common.open_path(window, package)
    return common.run_in_hud(window, f"{common.quoted(yarn(window))} init -y", path, on_success=opened)


def register():
    shell_scope.register_namespace("yarn", namespace())
    shell_scope.inject_interpreter_pref("nodejs", "defaultNodejsInterpreterGroupBox", PREF, "Yarn Location")
    common.register_button(BUTTON_ID, "Yarn Package Manager", "yarn", menu_items, is_enabled, ordinal=100,
                           initialize=menu_items)

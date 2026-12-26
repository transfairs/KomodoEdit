"""Komodo IDE's scope_shell_bower: the "bower" namespace and the Bower
Location on the JavaScript preferences page.

Komodo bugs not copied:
- install's search ran `bower search` only; bower before 1.8.8 still
  asks bower.herokuapp.com, a registry that is gone, so when the command
  fails or prints no JSON the registry's new home (registry.bower.io)
  is asked directly;
- the search kept only the query's leading word characters, so dashed
  and dotted names (angular-ui, font-awesome) were cut short; the whole
  first word is searched;
- uninstall's list failed with an exception when `bower list` printed
  no pkgMeta (no bower.json yet); it lists nothing then;
- `bower list` checked every package against the registry; it runs
  with --offline, the installed versions are all it needs;
- the executable was not quoted on the command line, so a path with
  spaces broke every command.
"""

import json
import re
import urllib.parse
import urllib.request

from qtedit import shell_scope
from qtedit.shell_scope import common

PREF = "bowerDefaultInterpreter"
SEARCH_URL = "https://registry.bower.io/packages/search/{}"
_WORD_RE = re.compile(r"^[\w@/.-]+")


def bower(window=None):
    return common.tool(window or shell_scope.active_window(), PREF, "bower")


def _json(text):
    """The JSON in bower's output (it may print status lines around it)."""
    text = (text or "").strip()
    for start in ("[", "{"):
        index = text.find(start)
        if index == -1:
            continue
        try:
            return json.loads(text[index:])
        except ValueError:
            continue
    return None


def search_from(text):
    """`bower search <name> --json` (or the registry's answer): {name: {}}."""
    entries = text if isinstance(text, list) else _json(text)
    if not isinstance(entries, list):
        return None
    result = {}
    for entry in entries:
        if isinstance(entry, dict) and entry.get("name"):
            result[entry["name"]] = {"description": entry.get("url") or ""} if entry.get("url") else {}
    return result


def search_registry(text):
    try:
        with urllib.request.urlopen(SEARCH_URL.format(urllib.parse.quote(text, safe="")), timeout=20) as response:
            if response.status != 200:
                return {}
            return search_from(json.load(response)) or {}
    except (OSError, ValueError):
        return {}


def search_install(query, callback):
    """searchInstall: packages matching the query's first word ("jquery"
    without one)."""
    match = _WORD_RE.match(query or "")
    text = match.group(0) if match else "jquery"
    window = shell_scope.active_window()
    code, out, _err = common.run_tool(bower(window), ["search", text, "--json"], cwd=shell_scope.cwd(window))
    result = search_from(out) if code == 0 else None
    if result is None:
        result = search_registry(text)
    return callback(result)


def installed_from(text):
    """`bower list --json`: bower.json's dependencies and devDependencies,
    {name: {description: version range}}."""
    response = _json(text)
    meta = response.get("pkgMeta") if isinstance(response, dict) else None
    if not isinstance(meta, dict):
        return {}
    result = {}
    for key in ("dependencies", "devDependencies"):
        deps = meta.get(key)
        if isinstance(deps, dict):
            for name, version in deps.items():
                result[name] = {"description": str(version)}
    return result


def list_installed(_query, callback):
    window = shell_scope.active_window()
    _code, out, _err = common.run_tool(bower(window), ["list", "--json", "--offline"], cwd=shell_scope.cwd(window))
    return callback(installed_from(out))


def namespace():
    return {
        "command": lambda: common.quoted(bower()),
        "description": "Package management for client-side programming on the web",
        "env": {},
        "results": {
            "install": {"description": "Install a package locally", "results": search_install, "weight": 10},
            "uninstall": {"description": "Remove a local package", "results": list_installed, "weight": 10},
            "cache": {"description": "Manage bower cache", "results": ["clean", "list"]},
            "help": {"description": "Display help information about Bower"},
            "home": {"description": "Opens a package homepage into your favorite browser"},
            "info": {"description": "Info of a particular package"},
            "init": {"command": ["init", ":ot"], "description": "Interactively create a bower.json file"},
            "link": {"description": "Symlink a package folder"},
            "list": {"description": "List local packages"},
            "lookup": {"description": "Look up a package URL by name"},
            "prune": {"description": "Removes local extraneous packages"},
            "register": {"description": "Register a package"},
            "search": {"description": "Search for a package by name"},
            "update": {"description": "Update a local package"},
            "version": {"description": "Bump a package version"},
        },
    }


def register():
    shell_scope.register_namespace("bower", namespace())
    shell_scope.inject_interpreter_pref("javascript", "chromeDebuggingGroupbox", PREF, "Bower Location")

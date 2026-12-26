"""Komodo IDE's scope_shell_cpanm: the "cpanm" namespace, the Cpanm side
toolbar button (Initialize a cpanfile, Install Package, Run Command) and
the cpanm and cpan Location boxes on the Perl preferences page.

Komodo bugs not copied:
- install searched search.cpan.org's XML interface, which was shut down
  in 2018; MetaCPAN's autocomplete API is asked instead;
- Install Package opened the result id "install", but the Shell scope
  gives the entry the id "cpanminstall", so it opened nothing; the id is
  built from the command as the Shell scope builds it;
- a failed search called back with nothing instead of an empty result;
  it calls back with {};
- the program was put on the command line unquoted, which broke paths
  with spaces; it's quoted like npm's;
- only the query's first \\w+ word was searched, which cut "Moose::Role"
  at the "::"; colons, dashes and dots count.
"""

import json
import os
import re
import urllib.parse
import urllib.request

from qtedit import shell_scope
from qtedit.shell_scope import common

PREF = "cpanmDefaultInterpreter"
CPAN_PREF = "cpanDefaultInterpreter"
BUTTON_ID = "dynamic-button-cpanm"
SEARCH_URL = "https://fastapi.metacpan.org/v1/search/autocomplete/suggest?q={}"
_WORD_RE = re.compile(r"^[\w:.-]+")
_LIST_RE = re.compile(r"^([0-9A-Za-z_.:-]+)\s+([0-9A-Za-z_.-]+)$")


def cpanm(window=None):
    return common.tool(window or shell_scope.active_window(), PREF, "cpanm")


def cpan(window=None):
    return common.tool(window or shell_scope.active_window(), CPAN_PREF, "cpan")


def _first_word(query, default):
    match = _WORD_RE.match(query.strip())
    return match.group(0) if match else default


def suggestions_from(data):
    """MetaCPAN's autocomplete suggestions: {module: {description}}."""
    result = {}
    for entry in (data or {}).get("suggestions") or []:
        if not isinstance(entry, dict) or not entry.get("name"):
            continue
        release = entry.get("release") or entry.get("distribution") or ""
        author = entry.get("author") or ""
        description = f"{release} ({author})" if release and author else release or author
        result[entry["name"]] = {"description": description}
    return result


def search_install(query, callback):
    """searchInstall: CPAN modules matching the query's first word
    ("perl" without one)."""
    word = _first_word(query, "perl")
    try:
        with urllib.request.urlopen(SEARCH_URL.format(urllib.parse.quote(word)), timeout=20) as response:
            if response.status != 200:
                return callback({})
            data = json.load(response)
    except (OSError, ValueError):
        return callback({})
    return callback(suggestions_from(data if isinstance(data, dict) else {}))


def list_installed_from(text):
    """`cpan -l` output ("Module::Name<tab>version"): {module: {description}}."""
    result = {}
    for line in (text or "").splitlines():
        match = _LIST_RE.match(line.strip())
        if match:
            result[match.group(1)] = {"description": match.group(2)}
    return result


def list_installed(_query, callback):
    window = shell_scope.active_window()
    _code, out, _err = common.run_tool(cpan(window), ["-l"], cwd=shell_scope.cwd(window))
    return callback(list_installed_from(out))


def namespace():
    return {
        "command": lambda: common.quoted(cpanm()),
        "description": "Get, unpack build and install modules from CPAN (Perl)",
        "env": {},
        "results": {
            # cpanm installs what it's given: install adds nothing to the command.
            "install": {"command": "", "description": "Install modules from CPAN", "results": search_install},
            "uninstall": {"command": "--uninstall", "description": "Uninstall modules",
                          "results": list_installed},
        },
    }


def is_enabled(window):
    return common.places_file(window, "cpanfile") is not None


def menu_items(window):
    """updateMenu."""
    return [
        {"label": "Initialize", "command": lambda: initialize(window)},
        {"label": "Install Package",
         "command": lambda: common.show_subscope(window, "cpanm", common.subscope_id(cpanm(window), "install"))},
        {"label": "Run Command ..", "command": lambda: common.show_subscope(window, "cpanm")},
    ]


def initialize(window):
    """initializePackage: a cpanfile in a folder (made when missing),
    opened."""
    start = shell_scope.places_dir(window) or shell_scope.cwd(window)
    path = common.ask_directory(window, "Where do you want to initialize a new `cpanfile` file?", start)
    if not path:
        return None
    target = os.path.join(path, "cpanfile")
    if not os.path.exists(target):
        with open(target, "w", encoding="utf-8"):
            pass
    common.open_path(window, target)
    common.refresh_buttons()
    return target


def register():
    shell_scope.register_namespace("cpanm", namespace())
    shell_scope.inject_interpreter_pref("perl", "defaultPerlInterpreterGroupBox", PREF, "cpanm Location")
    shell_scope.inject_interpreter_pref("perl", "defaultPerlInterpreterGroupBox", CPAN_PREF, "cpan Location")
    common.register_button(BUTTON_ID, "Cpanm", "perl", menu_items, is_enabled, initialize=menu_items)

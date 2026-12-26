"""Komodo IDE's scope_shell_ppm: the "ppm" namespace (ActivePerl's Perl
Package Manager) and the PPM Location box on the Perl preferences page.
Komodo gave it no side toolbar button.

Komodo bugs not copied:
- the repo subcommand "suggest" was misspelt "sugges";
- the search's result limit counted stdout chunks, not packages, and
  stopped the search early or not at all; the packages found are
  counted (commando_search_max_results);
- the program was put on the command line unquoted, which broke paths
  with spaces; it's quoted like npm's;
- only the query's first \\w+ word was searched, which cut names like
  "Moose-Autobox" short; dashes, dots and colons count.
"""

import re

from qtedit import shell_scope
from qtedit.shell_scope import common

PREF = "ppmDefaultInterpreter"
MAX_RESULTS_PREF = "commando_search_max_results"
_WORD_RE = re.compile(r"^[\w:.-]+")
_SEARCH_RE = re.compile(r"^\s?\d+:\s([0-9A-Za-z_.-]+)\s+([0-9A-Za-z_.-]+)\s*$", re.M)
_LIST_RE = re.compile(r"\|\s([0-9A-Za-z_.-]+)\s+\|\s(\d[0-9A-Za-z_.-]*)")

COMMANDS = ["upgrade", "remove", "list", "files", "verify", "search", "describe", "tree", "version"]


def ppm(window=None):
    return common.tool(window or shell_scope.active_window(), PREF, "ppm")


def _first_word(query, default):
    match = _WORD_RE.match(query.strip())
    return match.group(0) if match else default


def _max_results(window):
    try:
        return int(shell_scope.file_pref(window, MAX_RESULTS_PREF, 50))
    except (TypeError, ValueError):
        return 50


def search_from(text, max_results=50):
    """`ppm search` output (" 1: Name version"): {name: {description}}."""
    result = {}
    for match in _SEARCH_RE.finditer(text or ""):
        if len(result) >= max_results:
            break
        result[match.group(1)] = {"description": match.group(2)}
    return result


def search_install(query, callback):
    """searchInstall: `ppm search` for the query's first word ("perl"
    without one)."""
    window = shell_scope.active_window()
    _code, out, _err = common.run_tool(ppm(window), ["search", _first_word(query, "perl")],
                                       cwd=shell_scope.cwd(window))
    return callback(search_from(out, _max_results(window)))


def list_installed_from(text):
    """`ppm list`'s table ("| name | version | files |"): {name: {description}}."""
    return {match.group(1): {"description": match.group(2)} for match in _LIST_RE.finditer(text or "")}


def list_installed(_query, callback):
    window = shell_scope.active_window()
    _code, out, _err = common.run_tool(ppm(window), ["list"], cwd=shell_scope.cwd(window))
    return callback(list_installed_from(out))


def namespace():
    return {
        "command": lambda: common.quoted(ppm()),
        "description": "The package management utility for ActivePerl",
        "env": {},
        "results": [
            {"command": "install", "results": search_install, "weight": 10},
            {"command": "uninstall", "results": list_installed, "weight": 10},
            {"command": "area", "results": ["list", "sync"]},
            {"command": "repo",
             "results": ["list", "sync", "on", "off", "describe", "add", "rename", "location", "suggest"]},
            *COMMANDS,
        ],
    }


def register():
    shell_scope.register_namespace("ppm", namespace())
    shell_scope.inject_interpreter_pref("perl", "defaultPerlInterpreterGroupBox", PREF, "PPM Location")

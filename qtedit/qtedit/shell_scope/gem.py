"""Komodo IDE's scope_shell_gem: the "gem" namespace, the Gem side toolbar
button (Initialize with `bundle init`, Install Package, Run Command),
the question whether a gem just installed goes into the Gemfile, and the
Bundle and Gem Location boxes on the Ruby preferences page.

Komodo bugs not copied:
- installed gems were matched with a version list without ":", so every
  gem with a default version ("json (2.7.1, default: 2.6.3)") was missing
  from uninstall; any version list is read now;
- uninstall picked a gem with several versions, and gem then asked which
  one on a terminal the output panel doesn't have, so it hung; such gems
  offer "all versions" and each version on its own, and executables go
  without the question (-x) for the same reason;
- a gem was added to the Gemfile again when it was already listed there;
- the Gemfile line was appended without a newline after it;
- Install Package looked up the fixed result id "geminstall", which
  missed whenever the Gem Location pref was a path; the id is built from
  the command as the Shell scope builds it;
- the program was put on the command line unquoted, which broke paths
  with spaces; it's quoted like npm's (and both forms count as gem for
  the Gemfile question);
- only the query's first \\w+ word was searched, which cut names like
  "rspec-core" short; dashes and dots count.
"""

import os
import re

from qtedit import shell_scope
from qtedit.shell_scope import common

PREF = "gemDefaultInterpreter"
BUNDLE_PREF = "bundleDefaultInterpreter"
BUTTON_ID = "dynamic-button-gem"
ADD_TO_GEMFILE_PREF = "scope-shell-ruby-add-to-gemfile"
_WORD_RE = re.compile(r"^[\w.-]+")
_GEM_RE = re.compile(r"^([0-9A-Za-z_.-]+) \((.+)\)\s*$", re.M)

COMMANDS = {
    "build": "Build a gem from a gemspec",
    "cert": "Manage RubyGems certificates and signing settings",
    "check": "Check a gem repository for added or missing files",
    "cleanup": "Clean up old versions of installed gems",
    "contents": "Display the contents of the installed gems",
    "dependency": "Show the dependencies of an installed gem",
    "environment": "Display information about the RubyGems environment",
    "exec": "Run a command from a gem",
    "fetch": "Download a gem and place it in the current directory",
    "generate_index": "Generates the index files for a gem server directory",
    "git_install": "Allows you to install an 'edge' gem straight from its github repository or from a web site",
    "help": "Provide help on the 'gem' command",
    "info": "Show information for the given gem",
    "list": "Display local gems whose name starts with STRING",
    "lock": "Generate a lockdown list of gems",
    "mirror": "Mirror all gem files (requires rubygems-mirror)",
    "open": "Open gem sources in editor",
    "outdated": "Display all gems that need updates",
    "owner": "Manage gem owners of a gem on the push server",
    "pristine": "Restores installed gems to pristine condition from files located in the gem cache",
    "push": "Push a gem up to the gem server",
    "query": "Query gem information in local or remote repositories",
    "rdoc": "Generates RDoc for pre-installed gems",
    "rebuild": "Attempt to reproduce a build of a gem",
    "regenerate_binstubs": "Re run generation of executable wrappers for gems.",
    "search": "Display remote gems whose name contains STRING",
    "server": "Documentation and gem repository HTTP server",
    "signin": "Sign in to any gemcutter-compatible host",
    "signout": "Sign out from all the current sessions",
    "sources": "Manage the sources and cache file RubyGems uses to search for gems",
    "specific_install": "Allows you to install an 'edge' gem straight from its github repository or from a web site",
    "specification": "Display gem specification (in yaml)",
    "stale": "List gems along with access times",
    "unpack": "Unpack an installed gem to the current directory",
    "update": "Update installed gems to the latest version",
    "which": "Find the location of a library file you can require",
    "wrappers": "Re run generation of environment wrappers for gems.",
    "yank": "Remove a pushed gem from the index",
}


def gem(window=None):
    return common.tool(window or shell_scope.active_window(), PREF, "gem")


def bundle(window=None):
    return common.tool(window or shell_scope.active_window(), BUNDLE_PREF, "bundle")


def _first_word(query, default):
    match = _WORD_RE.match(query.strip())
    return match.group(0) if match else default


def search_from(text):
    """`gem search` output ("rails (7.1.3)"): {name: {description}}."""
    return {match.group(1): {"description": match.group(2)} for match in _GEM_RE.finditer(text or "")}


def search_install(query, callback):
    """searchInstall: remote gems whose names contain the query's first
    word ("ruby" without one)."""
    window = shell_scope.active_window()
    _code, out, _err = common.run_tool(gem(window), ["search", _first_word(query, "ruby")],
                                       cwd=shell_scope.cwd(window))
    return callback(search_from(out))


def list_installed_from(text):
    """`gem list --local` output: {name: {description, command}}, with
    "name version" entries too for gems installed in several versions
    (default gems can't be uninstalled, so they don't count)."""
    result = {}
    for match in _GEM_RE.finditer(text or ""):
        name, versions = match.group(1), match.group(2)
        removable = [v.strip() for v in versions.split(",") if v.strip() and not v.strip().startswith("default:")]
        if len(removable) > 1:
            result[name] = {"description": versions + " (all versions)", "command": [name, "--all"]}
            for version in removable:
                number = version.split()[0]
                result[f"{name} {number}"] = {"description": version, "command": [name, "-v", number]}
        else:
            result[name] = {"description": versions, "command": name}
    return result


def list_installed(_query, callback):
    window = shell_scope.active_window()
    _code, out, _err = common.run_tool(gem(window), ["list", "--local"], cwd=shell_scope.cwd(window))
    return callback(list_installed_from(out))


def namespace():
    results = {
        "install": {"description": "Install a gem into the local repository", "results": search_install,
                    "weight": 10},
        "uninstall": {"description": "Uninstall gems from the local repository", "command": "uninstall -x",
                      "results": list_installed, "weight": 10},
    }
    for command, description in COMMANDS.items():
        results[command] = {"description": description}
    return {
        "command": lambda: common.quoted(gem()),
        "description": "A sophisticated package manager for Ruby",
        "env": {},
        "results": results,
    }


def gemfile_path(window):
    """getGemFilePath: the Places directory's Gemfile, or None."""
    return common.places_file(window, "Gemfile")


def is_enabled(window):
    return gemfile_path(window) is not None


def menu_items(window):
    """updateMenu."""
    return [
        {"label": "Initialize", "command": lambda: initialize(window)},
        {"label": "Install Package",
         "command": lambda: common.show_subscope(window, "gem", common.subscope_id(gem(window), "install"))},
        {"label": "Run Command ..", "command": lambda: common.show_subscope(window, "gem")},
    ]


def initialize(window):
    """initializePackage: `bundle init` in a folder, then its Gemfile
    opens."""
    start = shell_scope.places_dir(window) or shell_scope.cwd(window)
    path = common.ask_directory(window, "Where do you want to initialize a new Gemfile?", start)
    if not path:
        return None

    def opened():
        gemfile = os.path.join(path, "Gemfile")
        if os.path.exists(gemfile):
            common.open_path(window, gemfile)
        common.refresh_buttons()
    return common.run_in_hud(window, f"{common.quoted(bundle(window))} init", path, on_success=opened)


def _confirm(window, text):
    """ko/dialogs confirm with its doNotAskPref."""
    from qtedit import dialogs
    from qtedit.prefs import get_global_prefs
    return dialogs.yes_no(get_global_prefs(), text, do_not_ask_pref=ADD_TO_GEMFILE_PREF,
                          parent=window if hasattr(window, "isWindow") else None) == "Yes"


def _listed(contents, name):
    return re.search(r"""^\s*gem\s*\(?\s*['"]{}['"]""".format(re.escape(name)), contents, re.M) is not None


def after_command(command, window=None):
    """scope_after_command: after `gem install <name>` with a Gemfile in
    the Places directory, offer to add the gem to it."""
    window = window or shell_scope.active_window()
    gemfile = gemfile_path(window)
    if not gemfile or len(command) < 3:
        return False
    program = gem(window)
    cmd, arg, value = command[0], command[1], command[2]
    if cmd not in (program, common.quoted(program)) or arg != "install" or not value or value.startswith("-"):
        return False
    with open(gemfile, encoding="utf-8") as f:
        contents = f.read()
    if _listed(contents, value):
        return False
    if not _confirm(window, f"Would you like to add {value} to your Gemfile?"):
        return False
    with open(gemfile, "a", encoding="utf-8") as f:
        if contents and not contents.endswith("\n"):
            f.write("\n")
        f.write(f'gem "{value}"\n')
    return True


def _after_command_listener(command):
    try:
        after_command(command)
    except OSError:  # an unreadable Gemfile: nothing to add to
        pass


def register():
    listeners = shell_scope.scope().after_command
    if _after_command_listener not in listeners:
        listeners.append(_after_command_listener)
    shell_scope.register_namespace("gem", namespace())
    shell_scope.inject_interpreter_pref("ruby", "defaultRubyInterpreterGroupBox", BUNDLE_PREF, "Bundle Location")
    shell_scope.inject_interpreter_pref("ruby", "defaultRubyInterpreterGroupBox", PREF, "Gem Location")
    common.register_button(BUTTON_ID, "Gem", "trophy4", menu_items, is_enabled, initialize=menu_items)

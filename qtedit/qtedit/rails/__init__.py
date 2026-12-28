"""Komodo IDE's Rails module (modules/rails, "railstools") and its Rails
tools (src/tools/Rails).

Project > New From Template > Create Ruby on Rails Project
(createRailsProject) asks for a new project file, then runs `rails new`
(Rails 2: `rails <dir>`) in the project's directory in the Command
Output tab, with the database of Preferences > Languages > Ruby > Rails
(prefs_ui.py, also in the project preferences), and turns off Rails'
colored logging in config/application.rb when it is done (actions.py).

The Rails tools are JavaScript userscripts calling ko.extensions.rails
(macro_api.py, rails_init.js's functions under their Komodo names):
generators (controller, controller-method, migration, model, scaffold),
creating and deleting the databases (MySQL, with mysqladmin), db:migrate
(to a version), plugins (Rails 2 and 3), the server and the console in a
console window, debugging the server, unit tests, stats and three view
snippets. They are imported into a toolbox with Import > Rails Tools in
the toolbox's menus (toolbox2_command.p.js importFramework_Rails): from
the cog menu into the current project's toolbox if the user wants, else
the standard toolbox; from a folder's context menu into that folder.

Ported with changes:
- debug rails app runs the server under qtedit's Ruby debugger (Ruby's
  debug gem over DAP) in a debug session tab; Komodo's rdbgp.rb library,
  the DBGP listener it needed and its Komodo Edit "not available"
  message have no place in qtedit;
- the commands run without Komodo's %-code interpolation of paths, as
  argument lists quoted for the shell;
- the database password goes to mysqladmin in MYSQL_PWD instead of on
  the command line the Command Output tab shows.

Not ported: createRailsProject's updateTestPlanDirectories, which set up
Komodo 5's Test Plans (ko.sleuth): Komodo 12 had no ko.sleuth, so it
never ran, and Komodo 12's unit testing (unittests/) has no rake
handler to give the plans to. The conflict box of pref-rails.xul
(rails-ruby-conflict-box, rails.css) was always collapsed: no code ever
showed it. The database paths complete file paths (pref-rails.xul's
filepath autocompletion); its "mru:rails_<db>" lists are left out, as
Komodo never filled them.

Komodo bugs not copied:
- the scaffold tool passed `true` as the rails path, so getRailsVersion
  ran "true -v" and the version check never saw Rails' version;
- getRailsVersion failed when rails wrote anything (a warning) on
  stderr, and the Rails page broke when there was no Rails location
  instead of showing "None";
- fixUserEnvPath put the Ruby executable itself first on PATH instead
  of its directory;
- createRailsProject found rails beside Ruby, but the tools only took
  rails.location (failing with "Please use Preferences to specify rails
  location" right after creating a project); all look in rails.location,
  beside Ruby, then on PATH now (Komodo never looked on PATH);
- `rails new` got "--ruby=" with an empty value when no Ruby was known;
- the Ruby checks' messages said `-e "puts RUBY_VERSION"` for a run of
  `--version` and "version Y" for the Ruby version found; "No database
  specified for type X" never said which type;
- the "directory isn't empty" message promised a project "containing the
  Rails tools", which Komodo 7 and later never made, and named Rails 2's
  `rails <dir>` for every version;
- the Rails page and its project overlay set rails.* in the project
  preferences, but the code only read the global prefs; the current
  project's prefs come first now;
- _supportsManageDatabases listed "postgres", which the database menu
  never sets ("postgresql"), so PostgreSQL projects got "can't be used
  with the postgresql database" instead of the manual-steps note;
- the mysqladmin location browsed for was forgotten at the next start
  (only kept in memory, with the adapter's handler, and never re-read
  after a pref change); it is kept in rails.mysqladminPath now;
- the mysqladmin command passed "-u" without a user name when
  database.yml had none and left out the port;
- parseConfig's YAML reading took "keys" from nested mappings, only
  knew anchors on top-level keys (a typo, "s*" for "\\s*") and kept ERB
  (<%= %>) values; Rails 6 multi-database environments had no database;
- the Help button of the missing-setting dialog opened a help page named
  after a preferences panel ("Rails.database");
- the generators' output parser opened every reported name with a dot
  in it, also files that don't exist (as empty new buffers);
- manageDatabases wrote its notes (a database to make by hand, an
  environment without a database) before the first command, which
  cleared the Command Output tab; they come after the commands now;
- the plugin tools failed with an undefined command for Rails 4 and later
  (which dropped plugins); they say so now; the auto_complete plugin's
  svn.rubyonrails.org and will_paginate's git:// addresses are gone and
  point to GitHub over HTTPS;
- rails console compared the major version number's [0] (undefined), so
  on macOS every Rails version got Rails 1's irb console;
- update_config_file's regular expression put the colorize_logging line
  after the last config line, which may open a block or continue onto
  the next line; it goes at the top of the Application class now, and
  only once;
- db:migrate-to-version ran db:migrate when its prompt was cancelled;
- the toolbox cog menu's framework items called functions that did not
  exist (importFramework_Rails_toStdToolbox).
"""
import os

COMMAND_CREATE_PROJECT = "createRailsProject"  # overlay_rails.xul's menu item id
MENU_ITEM = {"type": "menuitem", "id": COMMAND_CREATE_PROJECT, "label": "Create Ruby on Rails Project",
             "class": "menu-iconic-wide", "command": COMMAND_CREATE_PROJECT, "children": []}
MENU_ANCHOR = "menu_project_builtin_templates_separator"  # insertbefore
DESCRIPTION = "Project: Create Ruby on Rails Project"

TOOLS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools", "Rails")
FRAMEWORK = "Rails"
FRAMEWORK_LABEL = "Rails Tools"  # importRailsToolbox.label

_registered = False


def insert_menu(nodes):
    """overlay_rails.xul: Project > New From Template > Create Ruby on
    Rails Project, before the built-in templates' separator."""
    def walk(children):
        result = []
        for child in children:
            if child.get("id") == COMMAND_CREATE_PROJECT:
                continue
            if child.get("id") == MENU_ANCHOR:
                result.append(dict(MENU_ITEM))
            if child.get("children"):
                child = dict(child, children=walk(child["children"]))
            result.append(child)
        return result
    return walk(nodes)


def ensure_registered():
    """The prefs' defaults, Preferences > Languages > Ruby > Rails,
    ko.extensions.rails in userscripts, the Rails tools for Import and
    the command's description."""
    global _registered
    if _registered:
        return
    _registered = True
    from qtedit import js_macros, keybindings, prefs
    from qtedit.rails import core, macro_api, prefs_ui
    from qtedit.toolbox import operations
    for name, value in core.DEFAULTS.items():
        prefs.DEFAULT_PREFS.setdefault(name, value)
    prefs_ui.register_panel()
    js_macros.register_extension("rails", macro_api.RailsExtension)
    operations.register_framework_tools(FRAMEWORK, FRAMEWORK_LABEL, TOOLS_DIR)
    keybindings.register_description(COMMAND_CREATE_PROJECT, DESCRIPTION)


def controller(window):
    from qtedit.rails.actions import RailsController
    existing = getattr(window, "_rails_controller", None)
    if existing is None:
        existing = RailsController(window)
        window._rails_controller = existing
    return existing


def commands(window):
    from qtedit.menus import Command
    return {COMMAND_CREATE_PROJECT: Command(lambda: controller(window).create_project())}

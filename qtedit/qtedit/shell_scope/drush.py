"""Komodo IDE's scope_shell_drush: the "drush" namespace (Drupal's shell)
and the Drush Location on the PHP preferences page.

Komodo listed the commands of Drush 8, which it carried as a fixed
list; that list is kept for when the installed Drush can't report its
own commands.

Komodo bugs not copied:
- Drush 9 and later renamed most commands (cache:rebuild, pm:install,
  config:export) and dropped others (pm-download, make, variable-*,
  archive-dump), so the fixed list offered commands that fail; the
  commands `drush list --format=json` reports are listed instead
  (kept for a minute per directory, Drush starts slowly), with the
  Drush 8 list when that fails (Drush 8 itself, or no Drush);
- "config-edit" was described as editing the "active configration";
  spelled "configuration";
- the executable was not quoted on the command line, so a path with
  spaces broke every command.
"""

import json
import time

from qtedit import shell_scope
from qtedit.shell_scope import common

PREF = "drushDefaultInterpreter"
CACHE_SECONDS = 60

_cache = {}  # (program, directory) -> (time, commands)

COMMANDS = [
    ("help", "Print this help message. See `drush help help` for more options."),
    ("docs-readme", "README.md"),
    ("docs-examplecommand", "Example Drush command file."),
    ("docs-scripts", "Shell script overview on writing simple sequences of Drush statements."),
    ("user-unblock", "Unblock the specified user(s)."),
    ("docs-bisect", "git bisect and Drush may be used together to find the commit an error was introduced in."),
    ("updatedb-batch-process", "Perform update functions"),
    ("search-status", "Show how many items remain to be indexed out of the total."),
    ("core-cron", "Run all cron hooks in all active modules for specified site."),
    ("config-import", "Import config from a config directory."),
    ("site-alias", "Print site alias records for all known site aliases and local sites."),
    ("php-script", "Run php script(s)."),
    ("variable-set", "Set a variable."),
    ("sql-sync", "Copies the database contents from a source site to a target site. Transfers the database dump"
                 " via rsync."),
    ("queue-run", "Run a specific queue by name"),
    ("pm-update", "Update Drupal core and contrib projects and apply any pending database updates (Same as "
                  "pm-updatecode + updatedb)."),
    ("pm-enable", "Enable one or more extensions (modules or themes)."),
    ("docs-configuration", "Configuration overview with examples from example.drushrc.php."),
    ("pm-updatecode", "Update Drupal core and contrib projects to latest recommended releases."),
    ("core-status", "Provides a birds-eye view of the current Drupal installation, if any."),
    ("docs-output-formats", "Output formatting options selection and use."),
    ("field-clone", "Clone a field and all its instances."),
    ("sql-connect", "A string for connecting to the DB."),
    ("image-flush", "Flush all derived images for a given style."),
    ("docs-cm", "Configuration management on Drupal 8 with Drush."),
    ("user-login", "Display a one time login link for the given user account (defaults to uid 1)."),
    ("site-ssh", "Connect to a Drupal site's server via SSH for an interactive session or to run a shell command"),
    ("core-global-options", "All global options"),
    ("updatedb", "Apply any database updates required (as with running update.php)."),
    ("sql-drop", "Drop all tables in a given database."),
    ("site-install", "Install Drupal along with modules/themes/configuration using the specified install profile."),
    ("pm-disable", "Disable one or more extensions (modules or themes)."),
    ("docs-example-sync-extension", "Example Drush commandfile that extends sql-sync to enable development "
                                    "modules in the post-sync hook."),
    ("docs-context", "Contexts overview explaining how Drush manages command line options and configuration "
                     "file settings."),
    ("config-get", "Display a config value, or a whole configuration object."),
    ("updatedb-status", "List any pending database updates."),
    ("docs-examplescript", "Example Drush script."),
    ("field-update", "Return URL for field editing web page."),
    ("queue-list", "Returns a list of all defined queues"),
    ("field-create", "Create fields and instances. Returns urls for field editing."),
    ("cache-set", "Cache an object expressed in JSON or var_export() format."),
    ("docs-shell-aliases", "Shell alias overview on creating your own aliases for commonly used Drush commands."),
    ("docs-make-example", "Drush Make example makefile"),
    ("core-topic", "Read detailed documentation on a given topic."),
    ("user-information", "Print information about the specified user(s)."),
    ("docs-api", "Drush API"),
    ("batch-process", "Process operations in the specified batch set"),
    ("sql-create", "Create a database."),
    ("runserver", "Runs PHP's built-in http server for development."),
    ("version", "Show drush version."),
    ("watchdog-show", "Show watchdog messages."),
    ("make-process", ""),
    ("sql-sanitize", "Run sanitization operations on the current database."),
    ("docs-bastion", "Bastion server configuration: remotely operate on a Drupal sites behind a firewall."),
    ("user-remove-role", "Remove a role from the specified user accounts."),
    ("docs-strict-options", "Strict option handling, and how commands that use it differ from regular Drush "
                            "commands."),
    ("docs-commands", "Drush command instructions on creating your own Drush commands."),
    ("config-edit", "Open a config file in a text editor. Edits are imported into active configuration after "
                    "closing editor."),
    ("image-derive", "Create an image derivative."),
    ("role-list", "Display a list of all roles defined on the system.  If a role name is provided as an "
                  "argument, then all of the permissions of that role will be listed.  If a permission name is "
                  "provided as an option, then all of the roles that have been granted that permission will be "
                  "listed."),
    ("cache-clear", "Clear a specific cache, or all drupal caches."),
    ("drupal-directory", "Return the filesystem path for modules/themes and other key folders."),
    ("make-generate", "Generate a makefile from the current Drupal site."),
    ("core-config", "Edit drushrc, site alias, and Drupal settings.php files."),
    ("state-set", "Set a state value."),
    ("pm-uninstall", "Uninstall one or more modules."),
    ("core-quick-drupal", "Download, install, serve and login to Drupal with minimal configuration and "
                          "dependencies."),
    ("user-password", "(Re)Set the password for the user account with the specified name."),
    ("make-convert", "Convert a legacy makefile into YAML format."),
    ("docs-make", "Drush Make overview with examples"),
    ("browse", "Display a link to a given path or open link in a browser."),
    ("core-execute", "Execute a shell command. Usually used with a site alias."),
    ("cache-rebuild", "Rebuild a Drupal 8 site and clear all its caches."),
    ("user-create", "Create a user account with the specified name."),
    ("state-get", "Display a state value."),
    ("pm-download", "Download projects from drupal.org or other sources."),
    ("config-merge", "Merge configuration data from two sites."),
    ("user-block", "Block the specified user(s)."),
    ("docs-cron", "Crontab instructions for running your Drupal cron tasks via `drush cron`."),
    ("core-cli", "Open an interactive shell on a Drupal site."),
    ("search-reindex", "Force the search index to be rebuilt."),
    ("watchdog-list", "Show available message types and severity levels. A prompt will ask for a choice to show"
                      " watchdog messages."),
    ("pm-updatestatus", "Show a report of available minor updates to Drupal core and contrib projects."),
    ("role-delete", "Delete a role."),
    ("docs-bootstrap", "Bootstrap explanation: how Drush starts up and prepares the Drupal environment for use "
                       "with the command."),
    ("pm-releasenotes", "Print release notes for given projects."),
    ("config-list", "List config names by prefix."),
    ("variable-get", "Get a list of some or all site variables and values."),
    ("config-export", "Export config from the active directory."),
    ("usage-show", "Show Drush usage information that has been logged but not sent.  Usage statistics contain "
                   "the Drush command name and the Drush option names, but no arguments or option values."),
    ("docs-ini-files", "php.ini or drush.ini configuration to set PHP values for use with Drush."),
    ("variable-delete", "Delete a variable."),
    ("pm-updatecode-postupdate", "Notify of pending db updates."),
    ("pm-list", "Show a list of available extensions (modules and themes)."),
    ("user-add-role", "Add a role to the specified user accounts."),
    ("pm-refresh", "Refresh update status information."),
    ("search-index", "Index the remaining search items without wiping the index."),
    ("cache-get", "Fetch a cached object and display it."),
    ("role-add-perm", "Grant specified permission(s) to a role."),
    ("archive-restore", "Expand a site archive into a Drupal web site."),
    ("field-info", "View information about fields, field_types, and widgets."),
    ("pm-releases", "Print release information for given projects."),
    ("role-create", "Create a new role."),
    ("sql-query", "Execute a query against a database."),
    ("usage-send", "Send anonymous Drush usage information to statistics logging site.  Usage statistics "
                   "contain the Drush command name and the Drush option names, but no arguments or option "
                   "values."),
    ("make-update", "Process a makefile and outputs an equivalent makefile with projects version resolved to "
                    "latest available."),
    ("watchdog-delete", "Delete watchdog messages."),
    ("make", "Turns a makefile into a working Drupal codebase."),
    ("field-delete", "Delete a field and its instances."),
    ("archive-dump", "Backup your code, files, and database into a single file."),
    ("shell-alias", "Print all known shell alias records."),
    ("sql-cli", "Open a SQL command-line interface using Drupal's credentials."),
    ("site-set", "Set a site alias to work on that will persist for the current session."),
    ("docs-errorcodes", "Error code list containing all identifiers used with drush_set_error."),
    ("docs-bashrc", "Bashrc customization examples for Drush."),
    ("docs-example-sync-via-http", "Example Drush commandfile that extends sql-sync to allow transfer of the "
                                   "sql dump file via http rather than ssh and rsync."),
    ("role-remove-perm", "Remove specified permission(s) from a role."),
    ("pm-info", "Show detailed info for one or more extensions (modules or themes)."),
    ("sql-dump", "Exports the Drupal DB as SQL using mysqldump or equivalent."),
    ("user-cancel", "Cancel a user account with the specified name."),
    ("core-requirements", "Provides information about things that may be wrong in your Drupal installation, if any."),
    ("core-rsync", "Rsync the Drupal tree to/from another server using ssh."),
    ("docs-aliases", "Site aliases overview on creating your own aliases for commonly used Drupal sites with "
                     "examples from example.aliases.drushrc.php."),
    ("docs-policy", "Example policy file."),
    ("config-set", "Set config value directly in active configuration."),
    ("php-eval", "Evaluate arbitrary php code after bootstrapping Drupal (if available)."),
    ("sql-conf", "Print database connection details using print_r()."),
    ("state-delete", "Delete a state value."),
]


def drush(window=None):
    return common.tool(window or shell_scope.active_window(), PREF, "drush")


def static_results():
    """Komodo's Drush 8 commands: {name: {description}}."""
    return {name: {"description": description} for name, description in COMMANDS}


def commands_from(text):
    """`drush list --format=json` (Symfony Console's JSON, or a dict of
    commands): {name: {description}}, None when it isn't such a list."""
    try:
        data = json.loads((text or "").strip() or "null")
    except ValueError:
        start = (text or "").find("{")
        try:
            data = json.loads(text[start:]) if start != -1 else None
        except ValueError:
            data = None
    if not isinstance(data, dict):
        return None
    commands = data.get("commands", data)
    result = {}
    if isinstance(commands, list):
        for command in commands:
            if isinstance(command, dict) and command.get("name") and not command.get("hidden"):
                result[str(command["name"])] = {"description": str(command.get("description") or "")}
            elif isinstance(command, str):
                result[command] = {}
    elif isinstance(commands, dict):
        for name, command in commands.items():
            if isinstance(command, dict) and not command.get("hidden"):
                result[str(command.get("name") or name)] = {"description": str(command.get("description") or "")}
    if not result:
        for namespace in data.get("namespaces") or []:
            for name in (namespace.get("commands") or []) if isinstance(namespace, dict) else []:
                result[str(name)] = {}
    result = {name: entry for name, entry in result.items() if not name.startswith("_")}
    return result or None


def list_commands(_query, callback):
    """The installed Drush's commands, else Komodo's Drush 8 list."""
    window = shell_scope.active_window()
    program = drush(window)
    directory = shell_scope.cwd(window)
    key = (program, directory)
    cached = _cache.get(key)
    if cached is not None and time.monotonic() - cached[0] < CACHE_SECONDS:
        return callback(cached[1])
    code, out, _err = common.run_tool(program, ["list", "--format=json"], cwd=directory)
    commands = commands_from(out) if code == 0 else None
    result = commands if commands else static_results()
    _cache[key] = (time.monotonic(), result)
    return callback(result)


def namespace():
    return {
        "command": lambda: common.quoted(drush()),
        "description": "Execute a drush command.",
        "env": {},
        "results": list_commands,
    }


def register():
    shell_scope.register_namespace("drush", namespace())
    shell_scope.inject_interpreter_pref("php", "defaultPHPInterpreterGroupBox", PREF, "Drush Location")

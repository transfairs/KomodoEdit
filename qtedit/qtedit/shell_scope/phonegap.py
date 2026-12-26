"""Komodo IDE's scope_shell_phonegap: the "phonegap" namespace (its
subcommands, the installed and available platforms and the installed
plugins), the PhoneGap Location on the Environment preferences page and
the PhoneGap CLI side toolbar button (in Komodo's buildSystems group):
Run Command, and Emulate, Run and Build for each installed platform;
Create and Run Command while the Places folder is no PhoneGap project
(menuitems_initialize). The parsers, Create's dialog and the platform
menu are cordova.py's: PhoneGap wraps the Cordova CLI.

Komodo bugs not copied: the ones listed in cordova.py (the platform and
plugin lists, Create's working directory and quoting, the cached
button state, the unquoted location), and:
- the remote subcommands talk to PhoneGap Build, which Adobe shut down
  in 2020; they are kept for completeness, their descriptions say so.
"""


from qtedit import shell_scope
from qtedit.shell_scope import common, cordova as _cordova

PREF = "phonegapInterpreter"
NAME = "phonegap"
LABEL = "PhoneGap CLI"
BUTTON_ID = "dynamic-button-phonegap-cli"
ICON = "phonegap"
ORDINAL = 400
MARKER = "phonegap.com/ns/1.0"
_SHUT_DOWN = " (PhoneGap Build was shut down in 2020)"


def phonegap(window=None):
    return common.tool(window or shell_scope.active_window(), PREF, NAME)


def _run_listing(args):
    window = shell_scope.active_window()
    _code, out, _err = common.run_tool(phonegap(window), args, cwd=shell_scope.cwd(window))
    return out


def list_installed_platforms(_query, callback):
    return callback(_cordova.platforms_from(_run_listing(["platform", "list"]), "installed"))


def list_available_platforms(_query, callback):
    return callback(_cordova.platforms_from(_run_listing(["platform", "list"]), "available"))


def list_plugins(_query, callback):
    return callback(_cordova.plugins_from(_run_listing(["plugin", "list"])))


def namespace():
    installed = list_installed_platforms
    platforms_placeholder = "[<platforms>] [options] [-- [platform options]]"
    return {
        "command": lambda: common.word(phonegap()),
        "description": "Mobile apps with HTML, CSS & JS",
        "env": {},
        "results": {
            "create": {"description": "Create a project", "placeholder": "[options] <path> [id [name [config]]]",
                       "results": {}},
            "help": {"description": "Get help for a command", "placeholder": "[command]", "results": {}},
            "build": {"description": "phonegap prepare && phonegap compile", "placeholder": platforms_placeholder,
                      "results": installed},
            "emulate": {"description": "phonegap run --emulator", "placeholder": platforms_placeholder,
                        "results": installed},
            "info": {"description": "Generate project information", "placeholder": "", "results": {}},
            "platform": {
                "description": "Manage project platforms",
                "placeholder": "[command] [options]",
                "results": {
                    "add": {"description": "add specified platforms", "placeholder": "<platforms>",
                            "results": list_available_platforms},
                    "remove": {"description": "remove specified platforms", "placeholder": "<platforms>",
                               "results": installed},
                    "list": {"description": "list all installed and available platforms"},
                    "update": {"description": "update the version of PhoneGap used for a specific platform",
                               "placeholder": "<platform>", "results": installed},
                    "check": {"description": "list platforms which can be updated by `phonegap platform update`"},
                }},
            "plugin": {
                "description": "Manage project plugins",
                "placeholder": "<command>",
                "results": {
                    "add": {"description": "add specified plugins", "placeholder": "<id>"},
                    "remove": {"description": "remove plugins with the given IDs", "placeholder": "<id>",
                               "results": list_plugins},
                    "list": {"description": "list currently installed plugins"},
                }},
            "prepare": {"description": "Copy files into platform(s) for building",
                        "placeholder": "[<platforms>] [options]", "results": installed},
            "compile": {"description": "Build platform(s)", "placeholder": platforms_placeholder,
                        "results": installed},
            "run": {"description": "Run project (including prepare && compile)", "placeholder": platforms_placeholder,
                    "results": installed},
            "serve": {"description": "Run project with a local webserver (including prepare)",
                      "placeholder": "[options]"},
            "version": {"description": "output version number"},
            "template": {
                "description": "Create a new project from an existing template and list the templates available",
                "results": {
                    "list": {"description": "list recommended app templates"},
                    "search": {"description": "open npmjs.com to show all templates available"},
                }},
            "remote": {
                "description": "Executes the command remotely using the cloud-based PhoneGap/Build service"
                               + _SHUT_DOWN,
                "placeholder": "[command]",
                "results": {
                    "login": {"description": "login to PhoneGap/Build" + _SHUT_DOWN, "command": ["login", ":ot"]},
                    "logout": {"description": "logout of PhoneGap/Build" + _SHUT_DOWN},
                    "build": {"description": "build a specific platform" + _SHUT_DOWN, "placeholder": "<platform>",
                              "results": installed},
                    "install": {"description": "install a specific platform" + _SHUT_DOWN,
                                "placeholder": "<platform>", "results": installed},
                    "run": {"description": "build and install a specific platform" + _SHUT_DOWN,
                            "placeholder": "<platform>", "results": installed},
                }},
        },
    }


def is_enabled(window):
    return _cordova.config_has(window, MARKER)


def menu_items(window):
    """updateMenu."""
    items = [{"label": "Run Command ..", "command": lambda: common.show_subscope(window, NAME)}]
    return items + _cordova.platform_menu(window, phonegap(window))


def initialize_menu_items(window):
    """updateMenuInit (menuitemsInitialize)."""
    return [
        {"label": "Create", "command": lambda: create_project(window)},
        {"label": "Run Command ..", "command": lambda: common.show_subscope(window, NAME)},
    ]


def create_project(window):
    return _cordova.create_project_with(window, phonegap(window), "Initializing PhoneGap workspace")


def register():
    shell_scope.register_namespace(NAME, namespace())
    shell_scope.inject_interpreter_pref("environ", "environ-prefs-groupbox", PREF, "PhoneGap Location")
    _cordova.register_button(BUTTON_ID, LABEL, ICON, menu_items, initialize_menu_items, is_enabled, ORDINAL)

"""Komodo IDE's scope_shell_state: the "state" namespace for ActiveState's
State Tool, its subcommands, the project's scripts (for run) and secrets
(for secrets get and set).

The State Tool's own login (`state auth`) is used: Komodo passed the API
and private keys of its ActiveState Platform account and its own
ACTIVESTATE_CLI_CONFIGDIR, which qtedit has no account for.

Komodo bugs not copied:
- scripts and secrets were read with `--output=editor.v0`, an output
  format made for Komodo; `--output=json` is read now (a list of
  objects, or an object holding one);
- when the State Tool failed or wasn't installed, the scripts and
  secrets lists never called back, so Commando kept waiting; they come
  back empty;
- the package commands were renamed: `state package add/remove/update`
  are `state install`, `state uninstall` and `state packages` now, and
  `state update --lock` is `state update lock`; `state activate` got
  checkout, use and shell beside it, which are offered too;
- "update " under package had a trailing space, so it never matched;
- the env was Komodo's whole environment with its credentials, taken
  once at startup; only "ACTIVESTATE_ACTIVATED" (from an activated shell
  qtedit was started in) is cleared now, so the State Tool doesn't
  refuse to run "inside an activated state".
"""

import json

from qtedit import shell_scope
from qtedit.shell_scope import common

PREF = "statetoolDefaultbinary"
VERBOSE_PREF = "state.verbose"


def state(window=None):
    window = window or shell_scope.active_window()
    return shell_scope.project_pref(window, PREF, "") or common.tool(window, PREF, "state")


def env():
    """getEnv without credentials: never "already activated"."""
    result = {"ACTIVESTATE_ACTIVATED": "", "ACTIVESTATE_ACTIVATED_ID": ""}
    try:
        from qtedit.prefs import get_global_prefs
        if get_global_prefs().get(VERBOSE_PREF, False):
            result["VERBOSE"] = "true"
    except Exception:  # no prefs yet (tests, early start): not verbose
        pass
    return result


def items_from(text):
    """`state scripts|secrets --output=json`: {"scope.name" or "name":
    {description}}."""
    try:
        data = json.loads(text or "")
    except ValueError:
        return {}
    if isinstance(data, dict):
        data = next((v for v in data.values() if isinstance(v, list)), [])
    result = {}
    for row in data if isinstance(data, list) else []:
        if isinstance(row, str):
            result[row] = {}
            continue
        if not isinstance(row, dict) or not row.get("name"):
            continue
        name = f"{row['scope']}.{row['name']}" if row.get("scope") else str(row["name"])
        result[name] = {"description": str(row.get("description") or "")}
    return result


def _listing(kind):
    window = shell_scope.active_window()
    code, out, _err = common.run_tool(state(window), [kind, "--output=json"], cwd=shell_scope.cwd(window), env=env())
    return items_from(out) if code == 0 else {}


def get_scripts(_query, callback):
    return callback(_listing("scripts"))


def get_secrets(_query, callback):
    return callback(_listing("secrets"))


def namespace():
    return {
        "command": lambda: common.quoted(state()),
        "description": "A command line tool to interact with the ActiveState Platform and manage your runtime "
                       "environment",
        "env": env(),
        "results": [
            {"command": ["activate", ":ot"],
             "placeholder": "[flags] [<ORG/PROJECT>] [--path]=/path/to/activestate.yaml",
             "description": "Activate a project in a new terminal"},
            {"command": ["checkout"], "placeholder": "[flags] <ORG/PROJECT> [<path>]",
             "description": "Checkout an existing project to a local directory"},
            {"command": ["use"], "placeholder": "[flags] [<ORG/PROJECT>]",
             "description": "Use a project's runtime as your default runtime"},
            {"command": ["shell", ":ot"], "placeholder": "[flags] [<ORG/PROJECT>]",
             "description": "Start a shell with a project's runtime in a new terminal"},
            {"command": ["init"], "placeholder": "[flags] <ORG/PROJECT> <language>[@version] [<path>]",
             "description": "Initialize a new project"},
            {"command": ["push"], "placeholder": "[flags]", "description": "Push your latest changes to the platform"},
            {"command": ["fork"], "placeholder": "[flags] <ORG/PROJECT> --name=myProject --org=myOrg [--private]",
             "description": "Fork an existing platform project"},
            {"command": "update", "placeholder": "[flags]",
             "description": "Updates the state tool to the latest available version",
             "results": [{"command": "lock", "placeholder": "[flags]",
                          "description": "Lock the State Tool at its current version for this project"},
                         {"command": "unlock", "placeholder": "[flags]",
                          "description": "Unlock the State Tool version for this project"}]},
            {"command": "invite",
             "placeholder": "[flags] <<email1>,[<email2>,..]> --organization=orgname --role=member",
             "description": "Invite new members to an organization"},
            {"command": "events", "placeholder": "[flags]", "description": "List project events"},
            {"command": "organizations", "placeholder": "[flags]",
             "description": "List member organizations on the ActiveState platform"},
            {"command": "projects", "placeholder": "[flags]", "description": "List your projects"},
            {"command": "show", "placeholder": " [flags] [<remote>]",
             "description": "Shows information about the current project"},
            {"command": "pull", "placeholder": " [flags]",
             "description": "Pull in the latest version of your project from the ActiveState Platform"},
            {"command": ["auth", ":ot"], "placeholder": "[flags] [command]",
             "description": "Authenticate against the ActiveState platform",
             "results": [{"command": "logout", "placeholder": "[flags]", "description": "Logout"},
                         {"command": "signup", "placeholder": "[flags]", "description": "Sign up for a new account"}]},
            {"command": ["install"], "placeholder": "[flags] <name[@version]>",
             "description": "Add a new package to your project, or update it to another version"},
            {"command": ["uninstall"], "placeholder": "[flags] <name>",
             "description": "Remove a package from your project"},
            {"command": ["packages"], "placeholder": "[flags]", "description": "List the packages of your project"},
            {"command": ["run", ":ot"], "placeholder": "<script name> [args [args]]",
             "description": "Run your project Scripts", "results": get_scripts, "weight": 1},
            {"command": "secrets", "description": "Manage your secrets", "placeholder": "[flags] [command]",
             "results": [{"command": "set", "description": "Set the value of a secret", "results": get_secrets},
                         {"command": "get", "description": "Get the value of a secret", "results": get_secrets},
                         {"command": "sync", "placeholder": "[flags]",
                          "description": "Synchronize your shareable secrets to everyone in the organization for the "
                                         "current project"}],
             "weight": 2},
        ],
    }


def register():
    shell_scope.register_namespace("state", namespace())

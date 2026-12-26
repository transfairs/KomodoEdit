"""Komodo IDE's scope_shell_vagrant: the "vagrant" namespace (its
subcommands, the installed boxes and plugins, the machines of
`vagrant global-status`, boxes and plugins to install) and the Vagrant
Location on the Environment preferences page.

The machines' entries carry data {"running": bool}: Komodo gave them a
green or red bullet icon, which the Shell scope's results don't take
per entry yet.

Komodo bugs not copied:
- `vagrant box list` and `vagrant plugin list` have no header line, but
  the first line was dropped as one, so the first box or plugin was
  never offered; "There are no installed boxes!" and a plugin's
  "- Version Constraint" lines became entries; only "name (...)" lines
  are read;
- a box installed for several providers or versions was listed once;
  `box repackage` needs NAME PROVIDER VERSION, so it gets an entry per
  installed box with all three;
- `vagrant global-status` lines were split at every space, so states
  with a space ("not created") and directories with spaces were cut;
  its columns are read at the header's positions, and the "There are no
  active Vagrant environments" text is not taken for a machine;
- boxes and plugins to install came from vagrant-lists.github.io, which
  is gone; boxes are searched on Vagrant Cloud's search API and plugins
  on rubygems.org (vagrant-*), for the query's first word;
- the box and plugin lists were cached once for any query; they are
  cached per query;
- login said "log in to HashiCorp's Atlas", a service renamed to Vagrant
  Cloud years ago;
- a Vagrant Location with spaces broke the command line; it is quoted.
"""

import json
import re
import urllib.parse
import urllib.request

from qtedit import shell_scope
from qtedit.shell_scope import common

PREF = "vagrantBinary"
BOXES_URL = "https://vagrantcloud.com/api/v2/search?q={}&sort=downloads&order=desc&limit=100"
PLUGINS_URL = "https://rubygems.org/api/v1/search.json?query={}"
_ITEM_RE = re.compile(r"^(\S+)\s+\((.*)\)\s*$")
_MACHINE_ID_RE = re.compile(r"^[0-9a-f]{7,}$")

_box_cache = {}
_plugin_cache = {}


def vagrant(window=None):
    return common.tool(window or shell_scope.active_window(), PREF, "vagrant")


def _first_word(query):
    match = re.match(r"^[\w.-]+", query or "")
    return match.group(0) if match else ""


# -- installed boxes and plugins ----------------------------------------

def items_from(text):
    """`vagrant box list` / `vagrant plugin list`: {name: {description}}
    ("virtualbox, 1.0.0" or "0.21.0, global"; several boxes of a name
    joined with "; ")."""
    result = {}
    for line in (text or "").splitlines():
        match = _ITEM_RE.match(line)
        if not match:
            continue
        name, description = match.group(1), match.group(2).strip()
        if name in result:
            result[name]["description"] += "; " + description
        else:
            result[name] = {"description": description}
    return result


def boxes_versions_from(text):
    """`vagrant box list` for repackage: {"name (provider, version)":
    {command: "name provider version"}}."""
    result = {}
    for line in (text or "").splitlines():
        match = _ITEM_RE.match(line)
        if not match:
            continue
        parts = [p.strip() for p in match.group(2).split(",")]
        if len(parts) < 2:
            continue
        name, provider, version = match.group(1), parts[0], parts[1]
        result[f"{name} ({provider}, {version})"] = {"command": f"{name} {provider} {version}",
                                                     "description": match.group(2).strip()}
    return result


def _list_output(kind):
    window = shell_scope.active_window()
    _code, out, _err = common.run_tool(vagrant(window), [kind, "list"], cwd=shell_scope.cwd(window))
    return out


def list_boxes(_query, callback):
    return callback(items_from(_list_output("box")))


def list_box_versions(_query, callback):
    return callback(boxes_versions_from(_list_output("box")))


def list_plugins(_query, callback):
    return callback(items_from(_list_output("plugin")))


# -- machines -----------------------------------------------------------

def _columns(header):
    """The start of each global-status column in its header line."""
    starts = []
    for name in ("id", "name", "provider", "state", "directory"):
        match = re.search(r"(?<!\S)" + name + r"(?!\S)", header)
        if match is None:
            return None
        starts.append(match.start())
    return starts if starts == sorted(starts) else None


def machines_from(text):
    """`vagrant global-status`: {"id (name)": {command: id, description:
    directory, data: {running}}} ("id" alone for "default")."""
    lines = (text or "").splitlines()
    result = {}
    starts = None
    body = lines
    for index, line in enumerate(lines):
        if re.match(r"^\s*-{5,}\s*$", line):
            starts = _columns(lines[index - 1]) if index else None
            body = lines[index + 1:]
            break
    for line in body:
        if not line.strip():
            break
        if starts is not None and len(line) > starts[4]:
            fields = [line[a:b].strip() for a, b in zip(starts, starts[1:] + [None])]
        else:
            fields = line.split(None, 4)
        if len(fields) < 5 or not _MACHINE_ID_RE.match(fields[0]):
            continue
        ident, name, provider, state, directory = fields
        label = ident if name == "default" else f"{ident} ({name})"
        result[label] = {"command": ident, "description": directory,
                         "data": {"running": state == "running", "state": state, "provider": provider}}
    return result


def list_environments(_query, callback):
    window = shell_scope.active_window()
    _code, out, _err = common.run_tool(vagrant(window), ["global-status"], cwd=shell_scope.cwd(window))
    return callback(machines_from(out))


# -- boxes and plugins to install ---------------------------------------

def _get_json(url):
    try:
        with urllib.request.urlopen(url, timeout=20) as response:
            if response.status != 200:
                return None
            return json.loads(response.read().decode("utf-8", "replace"))
    except (OSError, ValueError):
        return None


def available_boxes_from(data):
    """Vagrant Cloud's search: {tag: {command: tag, description}}."""
    result = {}
    for box in (data or {}).get("boxes") or []:
        if not isinstance(box, dict):
            continue
        tag = box.get("tag") or "/".join(filter(None, (box.get("username"), box.get("name"))))
        if tag:
            result[tag] = {"command": tag, "description": box.get("short_description") or ""}
    return result


def list_available_boxes(query, callback):
    text = _first_word(query)
    if text not in _box_cache:
        data = _get_json(BOXES_URL.format(urllib.parse.quote(text)))
        if data is None:
            return callback({})
        _box_cache[text] = available_boxes_from(data)
    return callback(_box_cache[text])


def available_plugins_from(data):
    """rubygems.org's search: {vagrant-name: {description}}."""
    result = {}
    for gem in data if isinstance(data, list) else []:
        name = gem.get("name") if isinstance(gem, dict) else None
        if name and name.startswith("vagrant-"):
            result[name] = {"description": (gem.get("info") or "").strip()}
    return result


def list_available_plugins(query, callback):
    text = _first_word(query)
    if text.startswith("vagrant-"):
        text = text[len("vagrant-"):]
    if text not in _plugin_cache:
        data = _get_json(PLUGINS_URL.format(urllib.parse.quote("vagrant-" + text)))
        if data is None:
            return callback({})
        _plugin_cache[text] = available_plugins_from(data)
    return callback(_plugin_cache[text])


def namespace():
    machines = list_environments
    return {
        "command": lambda: common.word(vagrant()),
        "description": "Create and Manage Vagrant boxes",
        "env": {},
        "results": {
            "box": {
                "description": "manages boxes: installation, removal, etc.",
                "placeholder": "<subcommand> [<args>]",
                "results": {
                    "add": {"description": "adds a box with the given address",
                            "placeholder": "[options] <name, url, or path>", "results": list_available_boxes},
                    "list": {"description": "lists all the boxes that are installed", "placeholder": "[options]"},
                    "outdated": {"description": "whether the box in your current environment is outdated",
                                 "placeholder": "[options]"},
                    "remove": {"description": "removes a box that matches the given name", "placeholder": "<name>",
                               "results": list_boxes},
                    "repackage": {"description": "repackages the given box and puts it in the current directory",
                                  "placeholder": "<name> <provider> <version>", "results": list_box_versions},
                    "update": {"description": "updates box for current environment", "placeholder": "[options]"},
                }},
            "destroy": {"description": "stops and deletes all traces of the vagrant machine",
                        "placeholder": "[options] [name]", "results": machines},
            "global-status": {"description": "outputs status Vagrant environments for this user", "placeholder": ""},
            "halt": {"description": "stops the vagrant machine", "placeholder": "[options] [name]",
                     "results": machines},
            "help": {"description": "shows the help for a subcommand", "placeholder": "[options] <command> [<args>]"},
            "init": {"description": "initializes a new Vagrant environment by creating a Vagrantfile",
                     "placeholder": "[options] [name [url]]", "results": list_available_boxes},
            "login": {"command": ["login", ":ot"], "description": "log in to Vagrant Cloud", "placeholder": ""},
            "package": {"description": "packages a running vagrant environment into a box",
                        "placeholder": "[options] [name]", "results": machines},
            "plugin": {
                "description": "manages plugins: install, uninstall, update, etc.",
                "placeholder": "<command> [<args>]",
                "results": {
                    "install": {"description": "installs a plugin with the given name or file path",
                                "placeholder": "<name>... [-h]", "results": list_available_plugins},
                    "license": {"description": "installs a license for a proprietary Vagrant plugin",
                                "placeholder": "<name> <license-file> [-h]", "results": list_plugins},
                    "list": {"description": "lists all installed plugins and their respective installed versions",
                             "placeholder": "[-h]"},
                    "uninstall": {"description": "uninstalls the plugin with the given name",
                                  "placeholder": "<name> [<name2> <name3> ...] [-h]", "results": list_plugins},
                    "update": {"description": "updates the plugins that are installed within Vagrant",
                               "placeholder": "[names...] [-h]", "results": list_plugins},
                }},
            "provision": {"description": "provisions the vagrant machine",
                          "placeholder": "[name] [--provision-with x,y,z]", "results": machines},
            "push": {"description": "deploys code in this environment to a configured destination",
                     "placeholder": "[strategy] [options]"},
            "rdp": {"command": ["rdp", ":ot"], "description": "connects to machine via RDP",
                    "placeholder": "[options] [name] [-- extra args]", "results": machines},
            "reload": {"description": "restarts vagrant machine, loads new Vagrantfile configuration",
                       "placeholder": "[name]", "results": machines},
            "resume": {"description": "resume a suspended vagrant machine", "placeholder": "[name]",
                       "results": machines},
            "ssh": {"command": ["ssh", ":ot"], "description": "connects to machine via SSH",
                    "placeholder": "[options] [name] [-- extra ssh args]", "results": machines},
            "ssh-config": {"description": "outputs OpenSSH valid configuration to connect to the machine",
                           "placeholder": "[options] [name]", "results": machines},
            "status": {"description": "outputs status of the vagrant machine", "placeholder": "[name]",
                       "results": machines},
            "suspend": {"description": "suspends the machine", "placeholder": "[name]", "results": machines},
            "up": {"description": "starts and provisions the vagrant environment", "placeholder": "[options] [name]",
                   "results": machines},
            "version": {"description": "prints current and latest Vagrant version", "placeholder": ""},
        },
    }


def register():
    shell_scope.register_namespace("vagrant", namespace())
    shell_scope.inject_interpreter_pref("environ", "environ-prefs-groupbox", PREF, "Vagrant Location")

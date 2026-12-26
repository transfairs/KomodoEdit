"""Komodo IDE's scope_shell_grunt: the "grunt" namespace (the tasks
`grunt --help` lists), the Grunt Tasks side toolbar button (a task per
item and Install Task, in the buildSystems group) and the Grunt Location
on the Node.js preferences page.

Komodo bugs not copied:
- a task description wrapped onto the next line became a task of its
  own named after its first words; continuation lines join the
  description before them;
- a description with two spaces in a row was split there and joined
  with one space; it is kept as grunt prints it;
- the task list was only read up to a blank line, so a help text that
  ended right after the tasks found none; the end of the output ends
  the list too;
- the menu added its separator only when `tasks.length` was set, which
  an object never has, so tasks and Install Task ran together; the
  separator follows the tasks;
- the menu listed the tasks of the project's directory but ran them in
  the Places directory, whose Gruntfile.js enables the button; both use
  the Places directory;
- the executable was not quoted on the command line, so a path with
  spaces broke every command.
"""

import os
import re

from qtedit import shell_scope
from qtedit.shell_scope import common, npm

PREF = "gruntDefaultInterpreter"
BUTTON_ID = "dynamic-button-grunt-tasks"
GROUP = "buildSystems"
GROUP_ORDINAL = 400
ORDINAL = 200
GRUNTFILES = ("Gruntfile.js",)
_TASKS_RE = re.compile(r"Available tasks[ \t]*\r?\n(.*?)(?:\r?\n[ \t]*\r?\n|$)", re.I | re.S)
_LINE_RE = re.compile(r"^(\s*)(\S+)(?:(\s{2,})(.*))?$")

_cache = {}  # (program, directory, Gruntfile mtime) -> tasks


def grunt(window=None):
    return common.tool(window or shell_scope.active_window(), PREF, "grunt")


def tasks_from(text):
    """`grunt --help --no-color`'s "Available tasks" section:
    {task: {description, command: [task, "--no-color"]}}."""
    match = _TASKS_RE.search((text or "").replace("\r\n", "\n"))
    if not match:
        return {}
    result = {}
    last = None
    column = None  # where the descriptions start
    for line in match.group(1).split("\n"):
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        if last is not None and column is not None and indent >= column:
            description = result[last]["description"]
            result[last]["description"] = (description + " " + line.strip()).strip()
            continue
        parts = _LINE_RE.match(line)
        if not parts:
            continue
        task = parts.group(2)
        description = (parts.group(4) or "").strip()
        if parts.group(3):
            column = len(parts.group(1)) + len(task) + len(parts.group(3))
        result[task] = {"description": description, "command": [task, "--no-color"]}
        last = task
    return result


def get_tasks(window, directory):
    """getTasks: the tasks of the Gruntfile grunt finds from directory."""
    _code, out, _err = common.run_tool(grunt(window), ["--help", "--no-color"], cwd=directory)
    return tasks_from(out)


def list_tasks(_query, callback):
    window = shell_scope.active_window()
    return callback(get_tasks(window, shell_scope.cwd(window)))


def namespace():
    return {
        "command": lambda: common.quoted(grunt()),
        "description": "The JavaScript Task Runner",
        "env": {},
        "results": list_tasks,
    }


def gruntfile(window):
    return common.places_file(window, *GRUNTFILES)


def is_enabled(window):
    """A Gruntfile.js in the (local) Places directory."""
    return gruntfile(window) is not None


def cached_tasks(window):
    """The menu's tasks, read again when the Gruntfile, the directory or
    the executable changes (Komodo's filestatus monitor and reload)."""
    path = gruntfile(window)
    if path is None:
        return {}
    program = grunt(window)
    try:
        key = (program, os.path.dirname(path), os.path.getmtime(path))
    except OSError:
        return {}
    if key not in _cache:
        _cache.clear()
        _cache[key] = get_tasks(window, key[1])
    return _cache[key]


def install_task(window):
    """npm > install, searching grunt- packages."""
    common.show_install_search(window, "npm", common.subscope_id(npm.npm(window), "install"), "grunt- ")


def menu_items(window):
    """updateMenu."""
    items = []
    root = shell_scope.places_dir(window)
    program = common.quoted(grunt(window))
    for task, data in cached_tasks(window).items():
        command = " ".join([program] + data["command"])
        items.append({"label": f"Task: {task}", "acceltext": data["description"],
                      "command": lambda c=command: common.run_command(window, c, root)})
    if items:
        items.append(None)
    items.append({"label": "Install Task ..", "command": lambda: install_task(window)})
    return items


def register():
    shell_scope.register_namespace("grunt", namespace())
    shell_scope.inject_interpreter_pref("nodejs", "defaultNodejsInterpreterGroupBox", PREF, "Grunt Location")
    common.register_button(BUTTON_ID, "Grunt Tasks", "grunt", menu_items, is_enabled, ordinal=ORDINAL, group=GROUP,
                           group_ordinal=GROUP_ORDINAL)

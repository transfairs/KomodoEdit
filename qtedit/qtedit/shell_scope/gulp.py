"""Komodo IDE's scope_shell_gulp: the "gulp" namespace (the tasks
`gulp --tasks-simple` lists), the Gulp Tasks side toolbar button (a task
per item and Install Task, in the buildSystems group) and the Gulp
Location on the Node.js preferences page.

Komodo bugs not copied:
- the button looked for gulpfile.js and gulpfile.babel.js only; gulp 4
  and 5 also read Gulpfile.js, gulpfile.mjs, gulpfile.cjs, gulpfile.ts
  (and other transpiled extensions), which enable it too;
- gulp-cli's log lines ("[10:42:01] No gulpfile found", "Requiring
  external module ...") and the output of a failed run became tasks;
  log lines are skipped and a failed run lists nothing;
- the menu listed the tasks of the project's directory but ran them in
  the Places directory, whose gulpfile enables the button; both use the
  Places directory;
- the executable was not quoted on the command line, so a path with
  spaces broke every command.
"""

import os
import re

from qtedit import shell_scope
from qtedit.shell_scope import common, npm

PREF = "gulpDefaultInterpreter"
BUTTON_ID = "dynamic-button-gulp-tasks"
GROUP = "buildSystems"
GROUP_ORDINAL = 400
ORDINAL = 300
GULPFILES = ("gulpfile.js", "gulpfile.babel.js", "Gulpfile.js", "gulpfile.mjs", "gulpfile.cjs", "gulpfile.ts",
             "gulpfile.babel.ts", "gulpfile.coffee", "Gulpfile.babel.js", "Gulpfile.mjs", "Gulpfile.cjs",
             "Gulpfile.ts")
_LOG_RE = re.compile(r"^\[\d{1,2}:\d{2}:\d{2}\]")

_cache = {}  # (program, directory, gulpfile mtime) -> tasks


def gulp(window=None):
    return common.tool(window or shell_scope.active_window(), PREF, "gulp")


def tasks_from(text):
    """`gulp --tasks-simple`: the task names, one a line."""
    tasks = []
    for line in re.split(r"[\r\n]+", text or ""):
        line = line.strip()
        if not line or _LOG_RE.match(line):
            continue
        if line not in tasks:
            tasks.append(line)
    return tasks


def get_tasks(window, directory):
    """getTasks: the tasks of the gulpfile gulp finds from directory."""
    code, out, _err = common.run_tool(gulp(window), ["--tasks-simple"], cwd=directory)
    return tasks_from(out) if code == 0 else []


def list_tasks(_query, callback):
    window = shell_scope.active_window()
    return callback({task: {"command": task} for task in get_tasks(window, shell_scope.cwd(window))})


def namespace():
    return {
        "command": lambda: common.quoted(gulp()),
        "description": "The streaming build system",
        "env": {},
        "results": list_tasks,
    }


def gulpfile(window):
    return common.places_file(window, *GULPFILES)


def is_enabled(window):
    """A gulpfile in the (local) Places directory."""
    return gulpfile(window) is not None


def cached_tasks(window):
    """The menu's tasks, read again when the gulpfile, the directory or
    the executable changes (Komodo's filestatus monitor and reload)."""
    path = gulpfile(window)
    if path is None:
        return []
    program = gulp(window)
    try:
        key = (program, os.path.dirname(path), os.path.getmtime(path))
    except OSError:
        return []
    if key not in _cache:
        _cache.clear()
        _cache[key] = get_tasks(window, key[1])
    return _cache[key]


def install_task(window):
    """npm > install, searching gulp- packages."""
    common.show_install_search(window, "npm", common.subscope_id(npm.npm(window), "install"), "gulp- ")


def menu_items(window):
    """updateMenu."""
    items = []
    root = shell_scope.places_dir(window)
    program = common.quoted(gulp(window))
    for task in cached_tasks(window):
        items.append({"label": f"Task: {task}",
                      "command": lambda t=task: common.run_command(window, f"{program} {t}", root)})
    if items:
        items.append(None)
    items.append({"label": "Install Task ..", "command": lambda: install_task(window)})
    return items


def register():
    shell_scope.register_namespace("gulp", namespace())
    shell_scope.inject_interpreter_pref("nodejs", "defaultNodejsInterpreterGroupBox", PREF, "Gulp Location")
    common.register_button(BUTTON_ID, "Gulp Tasks", "gulp", menu_items, is_enabled, ordinal=ORDINAL, group=GROUP,
                           group_ordinal=GROUP_ORDINAL)

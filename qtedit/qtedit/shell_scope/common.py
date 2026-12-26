"""What the Shell scope's tool add-ons share (Komodo IDE's
scope_shell_<tool> modules): running the tool for a list, the package
managers' side toolbar buttons, Initialize's folder question and opening
Commando at a namespace."""

import json
import os
import re
import subprocess

from qtedit import toolbar
from qtedit.shell_scope import SCOPE_ID, file_pref, places_dir, scope

PACKAGE_GROUP = "packageManagers"
PACKAGE_GROUP_ORDINAL = 400
TIMEOUT = 120  # seconds a listing may take (gem search, npm ls)


def tool(window, pref, default):
    """The tool's executable: the file's pref, else its name."""
    return file_pref(window, pref, default) or default


def quoted(program):
    """npm's '"' + path + '"': the program as one word on the command line."""
    return f'"{program}"'


def word(program):
    """The program as one word on the command line, quoted only when it
    has a space (the tools Komodo did not quote at all)."""
    return quoted(program) if re.search(r"\s", program) else program


def run_tool(program, args, cwd=None, env=None, timeout=TIMEOUT):
    """ko/shell run: (exit code, stdout, stderr) of the program, ("" and
    -1 when it can't start). For the lists a callable subset reads."""
    environment = dict(os.environ)
    environment.update({k: str(v) for k, v in (env or {}).items()})
    try:
        done = subprocess.run([program] + list(args), cwd=cwd or None, env=environment, capture_output=True,
                              text=True, errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as exc:
        return -1, "", str(exc)
    return done.returncode, done.stdout, done.stderr


def read_json(path):
    """A JSON file's object, or None when it's missing or broken."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def places_file(window, *names):
    """The first of these names in the Places directory, or None."""
    root = places_dir(window)
    if root is None:
        return None
    for name in names:
        path = os.path.join(root, name)
        if os.path.exists(path):
            return path
    return None


def show_subscope(window, *ids):
    """commando.showSubscope: Commando at the Shell scope, entering the
    results with these ids one after another."""
    box = commando(window)
    if box is not None:
        box.show_subscope(SCOPE_ID, *ids)


def ask_directory(window, prompt, start):
    """ko/modal with a "filepath" dir field: the folder chosen, or None."""
    from PySide6.QtWidgets import QFileDialog
    path = QFileDialog.getExistingDirectory(window, prompt, start or os.path.expanduser("~"))
    return path or None


def open_path(window, path):
    if hasattr(window, "open_file"):
        window.open_file(path)


def run_command(window, command, cwd):
    """legacy.run.command(command, {cwd}): the Command Output tab."""
    runner = getattr(window, "_runner", None)
    if runner is not None:
        runner.command(command, cwd=cwd)


def run_in_hud(window, command, cwd, env=None, on_success=None):
    return scope().run_in_hud(window, command, cwd, env, on_success=on_success)


def register_button(button_id, label, icon, menuitems, is_enabled, ordinal=100, group=PACKAGE_GROUP,
                    group_ordinal=PACKAGE_GROUP_ORDINAL, initialize=None):
    """dynBtn.register, in the packageManagers group unless told
    otherwise; initialize is its menuitemsInitialize ("Add ..")."""
    return toolbar.register_dynamic(toolbar.DynamicButton(
        button_id, label, label, icon=icon, menuitems=menuitems, is_enabled=_safe(is_enabled),
        group=group, group_ordinal=group_ordinal, ordinal=ordinal, menuitems_initialize=initialize))


def refresh_buttons():
    """update_dynamic_buttons: the side toolbar asks is_enabled again."""
    toolbar._dynamic_changed()


def subscope_id(program, key):
    """The id the Shell scope gives a namespace's entry `key` when the
    tool runs as `program` (its Location pref or its name)."""
    return re.sub(r"\W", "", quoted(program) + key)


def commando(window):
    return window.commando() if hasattr(window, "commando") else getattr(window, "_commando", None)


def show_install_search(window, namespace, entry_id, query):
    """showSubscope(namespace, entry), then commando.search(query)."""
    box = commando(window)

    def search():
        if box is not None:
            box.search(query, None, True)
    show_subscope(window, namespace, entry_id, search)


def _safe(is_enabled):
    def check(window):
        try:
            return bool(is_enabled(window))
        except Exception:  # a broken file must not stop the toolbar
            return False
    return check


def entries_from_lines(text, rx, key_group=1, description_group=None, command_group=None):
    """{name: {description, command}} of every match of rx in text."""
    result = {}
    for match in rx.finditer(text or ""):
        data = {}
        if description_group is not None:
            data["description"] = match.group(description_group)
        if command_group is not None:
            data["command"] = match.group(command_group)
        result[match.group(key_group)] = data
    return result

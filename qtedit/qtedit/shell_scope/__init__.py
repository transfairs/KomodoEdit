"""Komodo IDE's Shell scope (modules/scope_shell): Commando runs a shell
command, and package managers and other tools register "namespaces"
whose subcommands, packages and tasks Commando offers one level after
another (npm > install > a package). "run command" runs what is typed,
or what the levels picked so far add up to.

A namespace is a dict like registerNamespace's options:

    command      the program (text, list or callable giving one)
    description  shown next to it
    env          environment variables for its commands
    results      its entries: a list of names or dicts, a dict
                 {name: options}, or a callable (query, callback)
                 that calls back with such a dict (searched packages,
                 installed ones, tasks read from a file)
    weight       added to the entry's weight
    icon         a QIcon instead of the terminal

Each entry may have the same keys (command overrides the name it adds to
the command line, results its next level, data extra result data), and
a namespace's "parser" (in a command dict) rewrites the finished shell.

Outside the Shell scope (in Everything) a query is read as a whole
command line: "npm install left" walks npm > install and searches its
packages for "left", and "run command" runs the query as typed.

Where the output goes is the pref commando_shell_output (the HUD, the
Command Output tab, a new console or nowhere); a command can say
otherwise with :os (HUD), :ok (Command Output), :ot (new console),
:on (nowhere) or :oi (nowhere, the output inserted into the editor).

Komodo bugs not copied:
- a namespace given as a callable subset in Everything searched with
  the whole query instead of being skipped there; it is skipped;
- "--opt= value" was only joined for word characters before "=";
  options with digits and dots are joined too.
"""

import os
import re
import threading

from PySide6.QtCore import QObject, Signal

SCOPE_ID = "scope-shell"
OUTPUT_PREF = "commando_shell_output"
HUD = "hud"
RUN_COMMAND_ID = "scope-shell-run-cmd"
CMDLETS = {":ok": ("command-output-window", False), ":ot": ("new-console", False),
           ":oi": ("no-console", True), ":on": ("no-console", False), ":os": (HUD, False)}
_OPTION_SPACE_RE = re.compile(r"(--[\w.-]+=)\s")

NAMESPACES = {}
_active_window = None


def active_window():
    """The main window whose Commando searches or runs (namespaces'
    callables read the file prefs and directories of its view)."""
    if _active_window is not None:
        return _active_window
    from PySide6.QtWidgets import QApplication
    active = QApplication.activeWindow()
    return active if hasattr(active, "_editor") else None


def set_active_window(window):
    """Also notes, in the GUI thread, what the subsets running in threads
    read: the current file's prefs and the working directory."""
    global _active_window, _snapshot
    _active_window = window
    if window is not None:
        _snapshot = {"prefs": _view_prefs(window), "cwd": cwd(window), "places": places_dir(window)}


_snapshot = {}


def _gui_thread():
    from PySide6.QtCore import QCoreApplication, QThread
    app = QCoreApplication.instance()
    return app is None or QThread.currentThread() is app.thread()


def _view_prefs(window):
    editor = window._editor() if window is not None and hasattr(window, "_editor") else None
    prefs = getattr(editor, "prefs", None)
    if prefs is None:
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
    return prefs


def register_namespace(name, options):
    """registerNamespace."""
    entry = dict(options)
    entry["name"] = name
    entry["is_namespace"] = True
    entry.setdefault("description", "")
    NAMESPACES[name] = entry
    return entry


def unregister_namespace(name):
    NAMESPACES.pop(name, None)


def resolve(command):
    """A command entry's value: callables are called."""
    return command() if callable(command) else command


def as_list(command):
    command = resolve(command)
    if command is None:
        return []
    if isinstance(command, dict):
        command = command.get("command", [])
    if isinstance(command, (list, tuple)):
        return [str(c) for c in command]
    return [str(command)]


def entries(subset):
    """(key, data) of a subset: a list of names or dicts, or a dict."""
    if isinstance(subset, dict):
        for key, data in subset.items():
            yield key, data if isinstance(data, dict) else {}
        return
    for data in subset or []:
        if isinstance(data, dict):
            key = data.get("command")
            if isinstance(key, (list, tuple)):
                key = key[0]
            yield str(resolve(key) if callable(key) else key), data
        else:
            yield str(data), {}


def file_pref(window, name, default):
    """prefs.file().getString(name, default): the current file's prefs
    (falling back to the project's and the global ones)."""
    prefs = _view_prefs(window) if _gui_thread() else _snapshot.get("prefs")
    if prefs is None:
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
    value = prefs.get(name, default)
    return value or default


def project_pref(window, name, default=""):
    project = getattr(window, "_project", None)
    prefs = getattr(project, "prefs", None)
    if prefs is None:
        return default
    return prefs.get(name, default) or default


def places_dir(window):
    """legacy.places.getDirectory as a local path, or None (remote, or no
    Places)."""
    if not _gui_thread():
        return _snapshot.get("places")
    places = getattr(window, "_places", None)
    root = places.place() if places is not None and hasattr(places, "place") else None
    if not root:
        return None
    from qtedit import remotefiles
    if remotefiles.is_remote(root):
        return None
    return root


def cwd(window):
    """getCwd: the project's live directory, else the places directory."""
    if not _gui_thread():
        return _snapshot.get("cwd") or os.path.expanduser("~")
    project = getattr(window, "_project", None)
    if project is not None:
        from qtedit.projects.model import import_dir
        return import_dir(project)
    return places_dir(window) or os.path.expanduser("~")


class _Async(QObject):
    """A callable subset's callback, back in the GUI thread."""
    ready = Signal(object, object)


_STATUS_COLORS = {True: "#a6b25b", False: "#ff4744"}  # the skin's ok and error colours


def _status_icon(data):
    """Komodo's bullet_green/bullet_red for entries that say whether they
    run (Docker containers, Vagrant machines)."""
    if "running" not in data:
        return None
    from qtedit import icons
    return icons.ko_svg("fontawesome", "circle", 16, _STATUS_COLORS[bool(data["running"])])


class ShellScope:
    """The scope handler (scope-shell/shell)."""

    def __init__(self):
        self._async = None
        self.after_command = []  # scope_after_command listeners: callable(command list)

    # -- searching ------------------------------------------------------

    def search(self, c, query, uuid, done):
        set_active_window(c.window)
        state = {"implicit": False, "args": None, "depth": 0, "command": None, "label": None}
        state["trailing_space"] = query.endswith(" ")
        text = query.strip().lower()
        subset = NAMESPACES
        subscope = c.subscope
        scope_id = c.scope.id if c.scope is not None else SCOPE_ID
        if subscope is None and scope_id != SCOPE_ID:
            state["implicit"] = True
            state["args"] = text.split()
            text = state["args"][-1] if state["args"] else ""
            state["command"], state["label"] = [], []
        if subscope is not None:
            subset = subscope.data.get("subset") or {}
        if (scope_id == SCOPE_ID and (query != "" or subscope is not None)) \
                or (scope_id != SCOPE_ID and query != "" and subscope is None) \
                or (subscope is not None and subscope.scope == SCOPE_ID):
            weight = -1  # at the bottom
            if not state["implicit"] and query == "":
                weight = 200
            from qtedit import icons
            from qtedit.commando import Result
            c.render_results([Result(id=RUN_COMMAND_ID, name="run command", scope=SCOPE_ID, data={},
                                     icon=icons.ko_svg("fontawesome", "terminal", 16), allow_multi=False,
                                     allow_expand=False, weight=weight)], uuid)
        self.search_subset(c, subset, text, uuid, done, state)

    def search_subset(self, c, subset, query, uuid, done, state):
        if callable(subset):
            if state["implicit"]:
                done()
                return
            self._run_subset(c, subset, query, uuid, done, state)
            return
        from qtedit import icons
        from qtedit.commando import Result
        shell_id = self.shell(c, include_query=False)["command"]
        results = []
        icon = icons.ko_svg("fontawesome", "terminal", 16)
        for key, data in entries(subset):
            if state["implicit"] and state["depth"] + 1 < len(state["args"]):
                if state["args"][state["depth"]] == key:
                    state["depth"] += 1
                    state["command"].extend(as_list(data.get("command", key)) or [key])
                    state["label"].append(key)
                    self.search_subset(c, data.get("results") or {}, query, uuid, done, state)
                    return
                continue
            index = key.lower().find(query)
            if (not state["implicit"] and query == "") or index != -1:
                command = as_list(data["command"]) if "command" in data else [key]
                if state["command"]:
                    command = state["command"] + command
                weight = 75 if index == 0 else 55
                if query == key:
                    weight = 100
                weight += data.get("weight", 0)
                label = " ".join(state["label"] + [key]) if state["label"] else key
                extra = dict(data.get("data") or {})
                if "env" in data:
                    extra["env"] = data["env"]
                if "parser" in data:
                    extra["parser"] = data["parser"]
                result = Result(id=re.sub(r"\W", "", shell_id + key), name=label, scope=SCOPE_ID,
                                description=data.get("description", ""), icon=data.get("icon") or _status_icon(extra)
                                or icon,
                                is_scope=True, placeholder=data.get("placeholder", ""),
                                weight=weight, allow_multi=False,
                                data=dict(extra, subset=data.get("results") or {}, command=command))
                if not state["implicit"] and state["trailing_space"] and key == query:
                    c.set_subscope(result)
                    return
                results.append(result)
        if results:
            c.render_results(results, uuid)
        done()

    def _run_subset(self, c, subset, query, uuid, done, state):
        """A callable subset in a thread; its result is searched like a
        dict (an empty query shows it all)."""
        if self._async is None:
            self._async = _Async()
            self._async.ready.connect(lambda token, result: token(result))

        def back(result, uuid=uuid):
            if c.searching_uuid != uuid:
                return
            self.search_subset(c, result or {}, query, uuid, done, state)

        def run():
            box = []
            try:
                value = subset(query, box.append)
            except Exception:  # a tool's helper failing: nothing found
                value = {}
            result = box[0] if box else value
            self._async.ready.emit(back, result if isinstance(result, (dict, list)) else {})
        threading.Thread(target=run, name="shell-scope-subset", daemon=True).start()

    # -- the command ------------------------------------------------------

    def shell(self, c, include_query=True):
        """getShell: env, the command (text and list) and the options from
        the levels picked (Commando's history and subscope) and the
        selection."""
        levels = [subscope for subscope, _query in c.history]
        if c.subscope is not None:
            levels.append(c.subscope)
        parsers = []
        shell = {"env": {}, "command": [], "options": {}}
        for item in levels:
            data = item.data or {}
            if "env" in data:
                shell["env"] = data["env"]
            command = resolve(data.get("command"))
            if isinstance(command, dict) and "parser" in command:
                parsers.append(command["parser"])
            if "parser" in data:
                parsers.append(data["parser"])
            shell["command"] += as_list(command)
        if include_query:
            item = c.selected_result()
            if item is not None and "command" in (item.data or {}):
                shell["command"] += as_list(item.data["command"])
            else:
                shell["command"] += c.search_value().split()
        shell = self.parse_options(c, shell)
        shell["command_list"] = shell["command"]
        text = " ".join(shell["command"])
        shell["command"] = _OPTION_SPACE_RE.sub(r"\1", text) if text else text
        for parser in parsers:
            shell = parser(shell)
        return shell

    @staticmethod
    def parse_options(c, shell):
        shell["options"]["runIn"] = c.prefs.get(OUTPUT_PREF) or HUD
        kept = []
        for part in shell["command"]:
            if part in CMDLETS:
                shell["options"]["runIn"], insert = CMDLETS[part]
                if insert:
                    shell["options"]["insertOutput"] = True
                continue
            kept.append(part)
        shell["command"] = kept
        return shell

    def select(self, c, selected):
        """onSelectResult: run it where the options say."""
        set_active_window(c.window)
        shell = self.shell(c)
        command = shell["command"]
        options = shell["options"]
        env = options.get("env") or shell["env"]
        directory = options.get("cwd") or cwd(c.window)
        c.hide()
        if not command:
            return None
        if options.get("runIn") == HUD:
            return self.run_in_hud(c.window, command, directory, env, shell["command_list"])
        from qtedit import run
        env_text = "\n".join(f"{k}={str(v).replace(chr(10), chr(92) + 'n')}" for k, v in env.items()) \
            if isinstance(env, dict) else (env or "")
        run_in = options.get("runIn") or run.OUTPUT_WINDOW
        c.window._runner.command(command, cwd=directory, env=env_text, runIn=run_in,
                                 insertOutput=bool(options.get("insertOutput")),
                                 openOutputWindow=run_in == run.OUTPUT_WINDOW, name=command)
        self.notify_after(shell["command_list"])
        return None

    def run_in_hud(self, window, command, directory, env=None, command_list=None, on_success=None):
        """ko/shell exec with runIn "hud": the command in the user's
        shell, the output in the HUD."""
        from qtedit.hud import OutputHud
        anchor = getattr(window, "_editor_box", None) or window
        hud = OutputHud(anchor, command)
        hud.editor_for_focus = window._editor() if hasattr(window, "_editor") else None

        def finished(code):
            if code == 0:
                self.notify_after(command_list or command.split())
                if on_success is not None:
                    on_success()
        hud.finished_callback = finished
        hud.show_over()
        hud.run_shell(command, directory, {k: str(v) for k, v in (env or {}).items()}, os.environ.get("SHELL"))
        return hud

    def notify_after(self, command_list):
        """scope_after_command."""
        for listener in list(self.after_command):
            listener(list(command_list))

    def sort(self, current, previous):
        return 1 if previous.name.lower() > current.name.lower() else -1


# The tools whose namespaces, buttons and prefs Komodo IDE's shell
# scope add-ons register (one module each in this package).
TOOLS = ("npm", "yarn", "bower", "grunt", "gulp", "pip", "gem", "composer", "cpanm", "ppm", "drush", "docker",
         "vagrant", "cordova", "phonegap", "state")
_registered = False


def ensure_registered():
    global _registered
    if _registered:
        return
    _registered = True
    import importlib
    for name in TOOLS:
        importlib.import_module(f"qtedit.shell_scope.{name}").register()


_scope = None


def scope():
    global _scope
    if _scope is None:
        _scope = ShellScope()
    return _scope


# -- shellHelpers.injectInterpreterPref ---------------------------------

PREF_PANELS = {}  # prefname -> (panel, anchor id, caption)


def inject_interpreter_pref(panel, anchor, prefname, caption):
    """A "<caption>: Use this executable" box with its Browse button on a
    language's preferences page, after the element `anchor`."""
    if prefname in PREF_PANELS:
        return
    PREF_PANELS[prefname] = (panel, anchor, caption)
    from qtedit import prefs, prefs_panels
    prefs.DEFAULT_PREFS.setdefault(prefname, "")
    prefs_panels.SUPPORTED_PREFS.add(prefname)
    node = {"tag": "groupbox", "attrs": {"id": prefname + "GroupBox"}, "children": [
        {"tag": "caption", "attrs": {"label": caption}, "children": []},
        {"tag": "text", "attrs": {"value": "Use this executable"}, "children": []},
        {"tag": "hbox", "attrs": {"align": "center"}, "children": [
            {"tag": "textbox", "attrs": {"id": prefname, "flex": "1", "pref": "true", "prefstring": prefname,
                                         "preftype": "string", "placeholder": "Find on Path"}, "children": []},
            {"tag": "button", "attrs": {"label": "Browse"}, "children": []},
        ]},
    ]}
    prefs_panels.add_overlay(SCOPE_ID, panel, node, after=anchor)

"""Commando's scopes: scope_combined (Everything, Tools and Commands),
scope_files, scope_openfiles, scope_commands and scope_shell."""
import os
import re
import sys
import threading
import xml.etree.ElementTree as ET

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

from qtedit import addons_ui, icons, keybindings, shell
from qtedit.commando import Result, Scope
from qtedit.file_associations import suggest_language_for_file
from qtedit.places import name_passes_filter, split_patterns
from qtedit.skin.css import load_colors

FILES_WEIGHT_LIMIT = 80  # scope_openfiles: "we want to leave 100 for more relevant scopes"
RESULT_BATCH_SECONDS = 0.05  # Searcher.returnResult's Timer


def _file_icon(name):
    from qtedit.statusbar import file_icon
    return file_icon(suggest_language_for_file(name) or "Text")


def _folder_icon():
    return icons.ko_svg("fontawesome", "folder", 16, load_colors()["textbox-foreground"])


# -- scope_combined -----------------------------------------------------

class EverythingScope:
    """scope-combined/everything: every scope at once; with an empty
    query, the list of scopes."""

    EXCLUDED = ("scope-shell", "scope-packages", "scope-docs")

    def _scopes(self, c):
        return {sid: s for sid, s in c.scopes.items()
                if "scope-combined" not in sid and sid not in self.EXCLUDED and not s.invisible}

    def search(self, c, query, uuid, done):
        subscope = c.subscope
        if subscope is None and query == "":
            return self.show_scopes(c, uuid, done)
        scopes = [s for sid, s in self._scopes(c).items() if subscope is None or subscope.scope == sid]
        if not scopes:
            done()
            return
        remaining = [len(scopes)]

        def one_done():
            remaining[0] -= 1
            if remaining[0] == 0:
                done()

        padding = int(c.prefs.get("scope-everything-search-padding", 50))
        for n, scope in enumerate(scopes):
            def run(scope=scope):
                if c.searching_uuid != uuid:
                    return
                scope.handler.search(c, query, uuid, one_done)
            QTimer.singleShot(n * padding, c, run)

    def expand_search(self, c, query, uuid, done):
        result = c.subscope
        scope = c.scopes.get(result.scope) if result is not None else None
        expand = getattr(scope.handler, "expand_search", None) if scope else None
        if expand is None:
            return False
        return expand(c, query, uuid, done)

    def show_scopes(self, c, uuid, done):
        color = load_colors()["icons-special"]
        scopes = sorted((s for sid, s in c.scopes.items()
                         if "scope-combined" not in sid and not s.invisible),
                        key=lambda s: s.name.lower())
        c.render_results([Result(id=s.id, name=s.name, accesskey=s.accesskey, description=s.description,
                                 icon=s.qicon(16, color), allow_expand=False, scope="scope-combined",
                                 data={"isScope": True})
                          for s in scopes], uuid)
        done()

    def select(self, c, selected):
        first = selected[0]
        if first.data.get("isScope"):
            c.select_scope(first.id)
            return
        _dispatch(c, selected)


class ToolsCommandsScope:
    """scope-combined/toolscommands: the Tools and Commands scopes."""

    MEMBERS = ("scope-tools", "scope-commands")

    def search(self, c, query, uuid, done):
        subscope = c.subscope
        scopes = [c.scopes[sid] for sid in self.MEMBERS
                  if sid in c.scopes and (subscope is None or subscope.scope == sid)]
        if not scopes:
            done()
            return
        remaining = [len(scopes)]

        def one_done():
            remaining[0] -= 1
            if remaining[0] == 0:
                done()
        for scope in scopes:
            scope.handler.search(c, query, uuid, one_done)

    def select(self, c, selected):
        _dispatch(c, selected)


def _dispatch(c, selected):
    """Hand each result to its own scope's onSelectResult."""
    by_scope = {}
    for result in selected:
        if result.scope in c.scopes:
            by_scope.setdefault(result.scope, []).append(result)
    for scope_id, results in by_scope.items():
        c.scopes[scope_id].handler.select(c, results)


# -- scope_openfiles ----------------------------------------------------

def _current_dir(window):
    """The current project's live directory, else the places directory;
    with the prefix shown before descriptions."""
    project = getattr(window, "_project", None)
    if project is not None:
        from qtedit.projects.model import import_dir
        return import_dir(project), project.name.split(".")[0]
    places = getattr(window, "_places", None)
    path = places.place() if places is not None else None
    path = path or os.path.expanduser("~")
    return path, os.path.basename(path.rstrip(os.sep))


def openfiles_weight(path, title, words, total=FILES_WEIGHT_LIMIT):
    """scope_openfiles' weight, or None when a word matches neither."""
    path_lower = path.lower()
    title_lower = title.lower()
    slash = path_lower.rfind("/")
    per_filename_hit = total / len(words)
    per_hit = 0.9 * per_filename_hit
    weight = 0
    for word in words:
        index = path_lower.find(word)
        if index != -1:
            weight += per_filename_hit if index > slash else per_hit
        elif word in title_lower:
            weight += per_hit
        else:
            return None
    return weight


class OpenFilesScope:
    """scope-openfiles/openfiles: the editor tabs."""

    def is_dirty(self):
        return True

    def search(self, c, query, uuid, done):
        window = c.window
        cur_path, cur_prefix = _current_dir(window)
        words = query.lower().split() or [""]
        tabs = window.tabs
        for i in range(tabs.count()):
            widget = tabs.widget(i)
            title = getattr(widget, "tab_title", None) or tabs.tabText(i).rstrip("*")
            full_path = getattr(widget, "filepath", None) or ""
            path = full_path
            prefix = ""
            if full_path and cur_path and full_path.startswith(cur_path):
                path = full_path[len(cur_path):]
                prefix = cur_prefix
            weight = openfiles_weight(path, title, words)
            if weight is None:
                continue
            c.render_result(Result(
                id=f"tab-{id(widget)}", name=title, description=path, small_icon=True,
                icon=_file_icon(full_path or title), weight=weight, scope="scope-openfiles",
                description_prefix=prefix, data={"widget": widget}), uuid)
        done()

    def select(self, c, selected):
        widget = selected[0].data.get("widget")
        tabs = c.window.tabs
        index = tabs.indexOf(widget)
        c.hide()
        if index >= 0:
            tabs.setCurrentIndex(index)
            focus = getattr(c.window, "_return_focus_to_editor", None)
            if focus:
                focus()


# -- scope_commands -----------------------------------------------------

class CommandsScope:
    """scope-commands/commands: the commands that have a description
    (keybindings' commanditems), here those qtedit implements."""

    def _items(self, c):
        # Built each time: add-ons add and remove commands.
        available = c.window._komodo_commands()
        icon = icons.fugue("external")
        return [
            Result(id=command, name=desc, description=command, icon=icon, scope="scope-commands")
            for desc, command in keybindings.command_items()
            if command and desc and command in available]

    def search(self, c, query, uuid, done):
        words = query.lower().split()
        commands = [r for r in self._items(c)
                    if all(w in (r.id + r.name).lower() for w in words)]
        if commands:
            c.render_results(list(commands), uuid)
        done()

    def select(self, c, selected):
        c.hide()
        for result in selected:
            QTimer.singleShot(0, c.window, lambda command=result.id: c.window._run_command_id(command))


# -- scope_shell --------------------------------------------------------

SHELL_OUTPUT_PREF = "commando_shell_output"
SHELL_HISTORY_PREF = "commando_shell_history"
SHELL_HISTORY_SIZE = 20
SHELL_HUD = "hud"
SHELL_HUD_LINES = 40  # within commando_search_max_results (50)


class ShellScope:
    """scope-shell: Komodo IDE's Shell scope (not in Komodo's open
    source), rebuilt from what Edit kept of it: the pref page's "Default
    Shell Output" (commando_shell_output: the HUD, the Command Output
    pane, a terminal or nothing) and Everything leaving it out. The
    query is a shell command run in the project's (else the places')
    directory; the commands run last are offered again."""

    def __init__(self):
        self.output = None  # (command, lines) shown in the HUD
        self.process = None

    def _history(self, c):
        return [h for h in (c.prefs.get(SHELL_HISTORY_PREF) or []) if isinstance(h, str)]

    def _remember(self, c, command):
        history = [command] + [h for h in self._history(c) if h != command]
        c.prefs.set(SHELL_HISTORY_PREF, history[:SHELL_HISTORY_SIZE])

    def search(self, c, query, uuid, done):
        cwd, prefix = _current_dir(c.window)
        command = query.strip()
        results = []
        if command:
            results.append(Result(id=command, name=command, description=cwd, description_prefix=prefix,
                                  icon=icons.fugue("terminal"), scope="scope-shell", allow_expand=False,
                                  weight=100))
        if self.output is not None and command == self.output[0]:
            # The HUD: the last lines of its output, which do nothing
            # when selected (Commando keeps non_interact rows only alone).
            for n, line in enumerate(self.output[1][-SHELL_HUD_LINES:] or ["(no output)"]):
                results.append(Result(id=f"output:{n}", name=line or " ", scope="scope-shell",
                                      allow_expand=False, data={"output": True}))
        else:
            words = command.lower().split()
            for old in self._history(c):
                if old != command and all(w in old.lower() for w in words):
                    results.append(Result(id=old, name=old, description="history",
                                          icon=icons.fugue("clock-history"), scope="scope-shell",
                                          allow_expand=False))
        if results:
            c.render_results(results, uuid, no_delay=True)
        done()

    def select(self, c, selected):
        result = selected[0]
        if result.data.get("output"):
            return
        command = result.id
        cwd, _prefix = _current_dir(c.window)
        self._remember(c, command)
        how = c.prefs.get(SHELL_OUTPUT_PREF) or SHELL_HUD
        if how != SHELL_HUD:
            from qtedit import run
            c.hide()
            run_in = {run.NEW_CONSOLE: run.NEW_CONSOLE, run.NO_CONSOLE: run.NO_CONSOLE}.get(
                how, run.OUTPUT_WINDOW)
            c.window._runner.command(command, cwd=cwd, runIn=run_in,
                                     openOutputWindow=run_in == run.OUTPUT_WINDOW, name=command)
            return
        self.run_in_hud(c, command, cwd)

    def run_in_hud(self, c, command, cwd):
        """The output in Commando itself, the command kept in the box."""
        if self.process is not None:
            self.process.kill()
        process = QProcess(c)
        process.setWorkingDirectory(cwd)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process = process
        self.output = (command, ["Running..."])
        c.search(command, no_delay=True)

        def finished(code, _status):
            if self.process is not process:
                return
            text = shell.decode(process.readAll()).replace("\r\n", "\n")  # cmd.exe's CRLF
            lines = text.rstrip("\n").split("\n") if text else []
            if code:
                lines.append(f"(exit code {code})")
            self.output = (command, lines)
            self.process = None
            if c.isVisible():
                c.search(command, no_delay=True)
        process.finished.connect(finished)
        shell.setup(process, command, os.environ.get("SHELL"))
        process.start()


# -- scope_files --------------------------------------------------------

def _go_shortcuts_file():
    """koScopeFiles.getShortcutsFile: Go's shortcuts.xml."""
    candidate = os.path.join(os.path.expanduser("~"), ".go", "shortcuts.xml")
    if os.path.exists(candidate):
        return candidate
    if sys.platform.startswith("win"):
        # applib.roaming_user_data_dir("Go", "TrentMick")
        base = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"),
                            "TrentMick")
    elif sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, "Go", "shortcuts.xml")


def go_shortcuts():
    """koScopeFiles.getShortcuts: "~" and Go's shortcuts."""
    shortcuts = {"~": os.path.expanduser("~")}
    path = _go_shortcuts_file()
    if os.path.exists(path):
        try:
            for child in ET.parse(path).getroot():
                if child.get("name"):
                    shortcuts[child.get("name")] = child.get("value") or ""
        except (OSError, ET.ParseError):
            pass
    return shortcuts


def match_score(path, relative, words, weight=100, lazy=False, max_depth=8):
    """Searcher._matchScore."""
    if not lazy and any(word not in path for word in words):
        return 0
    score = 0.0
    sequence = False
    match_weight = (weight * 0.25) / len(words) if not lazy else weight / len(words)
    word = words[-1]
    for word in words:
        if word not in path:
            return 0
        if not lazy:
            index = path.index(word)
            if sequence is False or index > sequence:
                sequence = index
            else:
                sequence = False
        score += path.count(word) * match_weight
    if not lazy:
        if sequence and score > 0:
            score += weight * 0.25
        basename = os.path.basename(path)
        if word in basename and basename.index(words[-1]) == 0:
            score += weight * 0.25
        depth = len(os.path.split(relative))
        score += weight * 0.25 * (1.0 - float(depth) / float(max_depth))
    return min(score, weight)


class _DirCache:
    """koScopeFiles.cache: directory listings, here kept while the
    directory's mtime stays the same."""

    def __init__(self):
        self.entries = {}
        self.lock = threading.Lock()

    def listing(self, path, excludes, includes):
        try:
            mtime = os.stat(path).st_mtime_ns
        except OSError:
            return [], []
        key = (path, tuple(excludes), tuple(includes))
        with self.lock:
            cached = self.entries.get(key)
        if cached is not None and cached[0] == mtime:
            return cached[1], cached[2]
        dirs, files = [], []
        try:
            with os.scandir(path) as it:
                for entry in it:
                    try:
                        is_dir = entry.is_dir()  # follows symlinks
                    except OSError:
                        continue
                    if not name_passes_filter(entry.name, is_dir, excludes, includes):
                        continue
                    (dirs if is_dir else files).append(entry.name)
        except OSError:
            return [], []
        dirs.sort(key=str.lower)
        files.sort(key=str.lower)
        with self.lock:
            self.entries[key] = (mtime, dirs, files)
        return dirs, files

    def clear(self):
        with self.lock:
            self.entries = {}


class FileSearch:
    """Searcher + Walker: a breadth-first walk of each path (to
    commando_files_max_depth) in a thread, matching every word against
    the full path."""

    def __init__(self, cache, query, paths, opts, emit, finish):
        self.cache = cache
        self.query = query
        self.paths = paths
        self.opts = opts
        self.emit = emit
        self.finish = finish
        self.stopped = threading.Event()
        self.num_results = 0

    def stop(self):
        self.stopped.set()

    def run(self):
        words = self.query.lower().split()
        pending = []
        try:
            if self.opts.get("allowShortcuts") and len(words) == 1:
                for name, path in self.opts.get("shortcuts", {}).items():
                    if name.startswith(words[0]):
                        kind = "file" if os.path.isfile(path) else "dir"
                        pending.append([name, path, kind, name, "Komodo shortcut - " + path, 200])
            for root in self.paths:
                if self.stopped.is_set() or self._walk(root, words, pending):
                    break
        finally:
            if pending and not self.stopped.is_set():
                self.emit(pending)
            if not self.stopped.is_set():
                self.finish()

    def _walk(self, parent_path, words, pending):
        """True once max results are reached."""
        real = os.path.realpath(parent_path)
        strip = re.compile("^" + re.escape(real) + "/??")
        max_depth = int(self.opts.get("maxDepth", 8))
        excludes, includes = self.opts.get("excludes", []), self.opts.get("includes", [])
        recursive = self.opts.get("recursive", True)
        last_emit = [0.0]
        import time
        dirnames = [real]
        depth = 0
        while dirnames:
            next_dirs = []
            for dirname in dirnames:
                if self.stopped.is_set():
                    return True
                dirs, files = self.cache.listing(dirname, excludes, includes)
                for name in dirs + files:
                    sub_path = os.path.join(dirname, name)
                    relative = strip.sub("", sub_path)
                    score = 0
                    if words:
                        score = match_score(sub_path.lower(), relative, words, 75, max_depth=max_depth)
                        if score <= 0:
                            continue
                        score += match_score(name.lower(), relative, words, 25, lazy=True)
                    description = sub_path if self.opts.get("fullpath") else relative
                    pending.append([name, sub_path, "dir" if name in dirs else "file",
                                    os.path.basename(parent_path.rstrip(os.sep)) or "", description, score])
                    self.num_results += 1
                    if self.num_results >= self.opts.get("maxresults", 200):
                        return True
                next_dirs.extend(os.path.join(dirname, d) for d in dirs)
                now = time.monotonic()
                if pending and now - last_emit[0] >= RESULT_BATCH_SECONDS:
                    self.emit(list(pending))
                    pending.clear()
                    last_emit[0] = now
            depth += 1
            dirnames = next_dirs if recursive and depth < max_depth else []
        return False


class _Bridge(QObject):
    """Carries a search thread's results to the GUI thread."""
    results = Signal(object, object)
    finished = Signal(object)


class FilesScope:
    """scope-files/files."""

    sort_by_name = True

    def __init__(self):
        self.cache = _DirCache()
        self.active = None  # (uuid, FileSearch)
        self.bridge = _Bridge()

    def clear_cache(self):
        self.cache.clear()

    def shortcuts(self, c):
        """getShortcuts: Go's, the scope-files-shortcuts pref's and the
        %d %D %i %P %w ones."""
        shortcuts = dict(go_shortcuts())
        for entry in c.prefs.get("scope-files-shortcuts") or []:
            if ":" in entry:
                name, path = entry.split(":", 1)
                shortcuts[name] = path
        window = c.window
        editor = window._editor() if hasattr(window, "_editor") else None
        path = getattr(editor, "filepath", None) if editor is not None else None
        if path:
            shortcuts["%d"] = os.path.basename(os.path.dirname(path))
            shortcuts["%D"] = os.path.dirname(path)
        project = getattr(window, "_project", None)
        if project is not None:
            from qtedit.projects.model import import_dir
            shortcuts["%i"] = import_dir(project)
            shortcuts["%P"] = project.path
        places = getattr(window, "_places", None)
        if places is not None and places.place():
            shortcuts["%w"] = places.place()
        return shortcuts

    def parse_paths(self, c, query, subscope, opts):
        """parsePaths: shortcut prefixes, absolute and ./ ../ paths."""
        sep = os.sep
        query = query.replace("\\", sep)
        opts["explicit"] = False
        if query == "":
            return query, subscope, opts
        parts = query.split(sep)
        recursive = bool(re.match(r"^\s", parts[-1])) if parts else False
        if opts.get("allowShortcuts"):
            shortcuts = opts.setdefault("shortcuts", self.shortcuts(c))
            if re.match(r"^[\w~%_\-]+[/\\]", query) and parts[0] in shortcuts:
                query = query.replace(parts[0], shortcuts[parts[0]], 1)
                opts.update(allowShortcuts=False, cacheable=False, explicit=True)
                return self.parse_paths(c, query, subscope, opts)

        def into(path, rest):
            opts.update(recursive=recursive, fullpath=True, cacheable=False, explicit=True)
            subscope["name"] = ""
            if rest.endswith(sep):
                subscope["path"] = path if path.endswith(sep) else path + sep
                return ""
            subscope["path"] = os.path.dirname(path)
            if not subscope["path"].endswith(sep):
                subscope["path"] += sep
            return os.path.basename(path)

        dirname = os.path.dirname(query)
        if sep in query and (os.path.exists(query) or (dirname and os.path.exists(dirname))):
            return into(query, query), subscope, opts
        editor = c.window._editor() if hasattr(c.window, "_editor") else None
        if editor is not None and getattr(editor, "filepath", None):
            is_relative = query.startswith("." + sep) or query.startswith(".." + sep)
            cwd, _prefix = _current_dir(c.window)
            if c.prefs.get("commando_relative_from_currentview", False):
                cwd = os.path.dirname(editor.filepath)
            relative_path = cwd + sep + query
            if is_relative and (os.path.exists(relative_path) or os.path.exists(os.path.dirname(relative_path))):
                return into(relative_path, query), subscope, opts
        return query, subscope, opts

    def search(self, c, query, uuid, done):
        if self.active is not None:
            self.active[1].stop()
            self.active = None
        prefs = c.prefs
        opts = {
            "maxresults": int(prefs.get("commando_search_max_results", 50)),
            "allowShortcuts": bool(prefs.get("commando_allow_shortcuts", True)),
            "recursive": True,
            "cacheable": True,
            "maxDepth": int(prefs.get("commando_files_max_depth", 8)),
        }
        window = c.window
        project = getattr(window, "_project", None)
        in_subscope = c.subscope is not None and c.subscope.scope == "scope-files"
        if in_subscope:
            subscope = {"name": c.subscope.name, "path": c.subscope.data["path"]}
            opts["cacheable"] = False
        else:
            path, name = _current_dir(window)
            subscope = {"name": name, "path": path}
        query, subscope, opts = self.parse_paths(c, query, subscope, opts)
        if query == "":
            opts["recursive"] = False
        if project is not None and subscope["path"].startswith(_current_dir(window)[0]):
            from qtedit.projects.model import project_prefs
            project_values = project_prefs(project)
        else:
            project_values = {}
        excludes = project_values.get("import_exclude_matches", prefs.get("import_exclude_matches", ""))
        includes = project_values.get("import_include_matches", prefs.get("import_include_matches", ""))
        opts["excludes"] = split_patterns(excludes)
        opts["includes"] = split_patterns(includes)
        prefix_override = subscope["name"] if in_subscope else None
        folder_icon = _folder_icon()

        def on_results(search_uuid, rows):
            if search_uuid != uuid or c.searching_uuid != uuid:
                return
            results = []
            for name, path, kind, prefix, description, weight in rows:
                is_dir = kind == "dir"
                results.append(Result(
                    id=path, name=name, description=description,
                    icon=folder_icon if is_dir else _file_icon(name),
                    is_scope=is_dir, small_icon=not is_dir, weight=weight, scope="scope-files",
                    description_prefix=prefix_override if prefix_override is not None else prefix,
                    data={"path": path, "type": kind}, allow_multi=not is_dir))
            c.render_results(results, uuid)

        def on_finished(search_uuid):
            if search_uuid == uuid:
                done()

        bridge = _Bridge()
        bridge.results.connect(on_results)
        bridge.finished.connect(on_finished)
        search = FileSearch(self.cache, query, [subscope["path"]], opts,
                            lambda rows: bridge.results.emit(uuid, rows),
                            lambda: bridge.finished.emit(uuid))
        search._bridge = bridge  # keep it alive while the thread runs
        self.active = (uuid, search)
        threading.Thread(target=search.run, name="Scope files search", daemon=True).start()

    def expand_search(self, c, query, uuid, done):
        """scope-files/commands: what can be done with the expanded file
        or folder."""
        from qtedit.commando import filter_results
        c.render_results(filter_results(self.file_commands(c), query), uuid)
        done()

    clipboard = None  # ("cut" | "copy", Result)

    def file_commands(self, c):
        item = c.subscope
        is_dir = item.data.get("type") == "dir"
        entries = []

        def add(entry_id, name, command, weight=0, tip=""):
            entries.append(Result(id=entry_id, name=name, scope="scope-files", command=command,
                                  weight=weight, tip=tip, allow_expand=False))
        if is_dir:
            add("create", "Create File", lambda: self._create(c))
        add("move", "Move", lambda: self._cut_or_copy(c, "cut"))
        add("copy", "Copy", lambda: self._cut_or_copy(c, "copy"))
        add("rename", "Rename", lambda: self._rename(c))
        if is_dir:
            add("open-places", "Open in Places", lambda: self._open_places(c), 45,
                "Open this folder as root folder of Places")
        add("show-places", "Show in Places", lambda: self._show_places(c), 42, "Show this item in Places")
        if is_dir and self.clipboard is not None:
            mode, source = self.clipboard
            tip = f"Move {source.name} here" if mode == "cut" else f"Copy {source.name} here"
            add("paste", "Paste", lambda: self._paste(c), tip=tip)
        shortcut = next((s for s in c.prefs.get("scope-files-shortcuts") or []
                         if s.split(":", 1)[-1] == item.data.get("path")), None)
        if is_dir and shortcut is None:
            add("addShortcut", "Add Shortcut", lambda: self._add_shortcut(c))
        if is_dir and shortcut is not None:
            add("removeShortcut", "Remove Shortcut", lambda: self._remove_shortcut(c),
                tip="Remove Shortcut: " + shortcut.split(":")[0])
        return entries

    def _create(self, c):
        item = c.subscope
        filename = c.prompt("Filename: ")
        if not filename:
            return
        try:
            path = os.path.join(item.data["path"], filename)
            if os.path.exists(path):
                raise OSError(f"File already exists: {path}")
            open(path, "x").close()
        except OSError as exc:
            c.tip(f"Error: {exc}", "error")
            return
        c.tip(f'File "{filename}" has been created')

    def _open_places(self, c):
        c.window._places.set_place(c.subscope.data["path"])
        c.hide()

    def _show_places(self, c):
        c.window._places.show_file(c.subscope.data["path"])
        pane_with = getattr(c.window, "pane_with", None)
        if pane_with is not None:
            pane_with("placesViewbox").show_widget("placesViewbox")
        c.hide()

    def _cut_or_copy(self, c, mode):
        self.clipboard = (mode, c.subscope)
        verb = "Moving" if mode == "cut" else "Copying"
        c.pin_tip(f'{verb}: "{c.subscope.name}", expand a folder to paste it')
        c.nav_back()

    def _paste(self, c):
        import shutil
        item = c.subscope
        mode, source = self.clipboard
        path = source.data["path"]
        new_path = os.path.join(item.data["path"], os.path.basename(path))
        try:
            if mode == "cut":
                shutil.move(path, new_path)
            elif os.path.isdir(path):
                shutil.copytree(path, new_path)
            else:
                shutil.copy2(path, new_path)
        except OSError as exc:
            c.tip(f"Error: {exc}", "error")
            return
        item.is_expanded = False
        self.clipboard = None
        c.clear()
        c.unpin_tip()
        c.tip(f'Moved "{source.name}" here' if mode == "cut" else f'Copied "{source.name}" here')

    def _rename(self, c):
        item = c.subscope
        old_name = os.path.basename(item.data["path"])
        new_name = c.prompt("Renaming " + item.data["path"], "New Name: ", old_name)
        if not new_name:
            return
        new_path = os.path.join(os.path.dirname(item.data["path"]), new_name)
        try:
            os.rename(item.data["path"], new_path)
        except OSError as exc:
            c.tip(f"Error: {exc}", "error")
            return
        item.data["path"] = new_path
        item.id = new_path
        item.name = new_name
        if item.data.get("type") != "dir":
            item.icon = _file_icon(new_name)
        c.render_subscopes()
        c.re_search()

    def _add_shortcut(self, c):
        item = c.subscope
        shortcut = c.prompt(None, "Enter shortcut: ")
        if shortcut is None:
            return
        if not re.match(r"^[A-Za-z0-9]+$", shortcut):
            c.tip("Shortcuts need to be alphanumeric and can not contain whitespace", "error")
            return
        c.prefs.set("scope-files-shortcuts",
                    list(c.prefs.get("scope-files-shortcuts") or []) + [f"{shortcut}:{item.data['path']}"])
        c.tip(f"Shortcut added, you can use it by typing '{shortcut}/'")
        c.nav_back()

    def _remove_shortcut(self, c):
        path = c.subscope.data["path"]
        kept = [s for s in c.prefs.get("scope-files-shortcuts") or [] if s.split(":", 1)[-1] != path]
        c.prefs.set("scope-files-shortcuts", kept)
        c.re_search()
        c.tip()

    def select(self, c, selected):
        paths = [r.data["path"] for r in selected]
        c.hide()
        for path in paths:
            c.window.open_file(path)


# -- scope_tools --------------------------------------------------------

TOOL_CATEGORIES = [("command", "Commands"), ("snippet", "Snippets"), ("template", "Templates"),
                   ("folder_template", "Folder Templates"), ("tutorial", "Tutorials"),
                   ("macro", "Userscripts"), ("url", "URL")]


def _tool_icon(kind):
    return icons.svg_icon(f"{kind}.svg")


def find_tools(root, query, langs, kind=""):
    """koToolbox2Service.findTools over a scanned toolbox: every word in
    the name, then (after those) every word in the name or the folder;
    tools in a folder named after one of langs come first."""
    tools = []

    def walk(folder, sub_dir):
        for item in folder.items:
            tools.append((item, sub_dir))
        for child in folder.folders:
            walk(child, f"{sub_dir}/{child.name}" if sub_dir else child.name)
    walk(root, "")
    words = [w.lower() for w in query.split()]
    hits = []
    for item, sub_dir in tools:
        if kind and item.type != kind:
            continue
        name = item.name.lower()
        if all(w in name for w in words):
            hits.append((item, sub_dir, True))
        elif all(w in name or w in sub_dir.lower() for w in words):
            hits.append((item, sub_dir, False))

    def lang_index(sub_dir):
        return min((langs.index(p) if p in langs else 999) for p in sub_dir.split("/"))
    hits.sort(key=lambda hit: (not hit[2], lang_index(hit[1])))
    return [(item, sub_dir) for item, sub_dir, _in_name in hits]


class ToolsScope:
    """scope-tools/tools: the toolbox's tools."""

    def search(self, c, query, uuid, done):
        subscope = c.subscope
        if subscope is None and query == "":
            c.render_results([Result(id=f"tool-category-{kind}", name=name, icon=_tool_icon(kind),
                                     small_icon=True, scope="scope-tools", is_scope=True,
                                     data={"type": kind})
                              for kind, name in TOOL_CATEGORIES], uuid)
            done()
            return
        window = c.window
        from qtedit.toolbox import model as toolbox_model
        root = toolbox_model.scan_toolbox(window._toolbox_root)
        editor = window._editor() if hasattr(window, "_editor") else None
        langs = [editor.language_name()] if editor is not None else []
        kind = subscope.data.get("type", "") if subscope is not None and subscope.scope == "scope-tools" else ""
        results = []
        for item, sub_dir in find_tools(root, query, langs, kind):
            results.append(Result(
                id=item.path, name=item.name,
                description=item.type + (f" - {sub_dir}" if sub_dir else ""),
                icon=_tool_icon(item.type), small_icon=True, scope="scope-tools", data={"tool": item}))
        if results:
            c.render_results(results, uuid)
        done()

    def select(self, c, selected):
        c.hide()
        for result in selected:
            QTimer.singleShot(0, c.window, lambda item=result.data["tool"]: c.window.invoke_tool(item))


# -- scope_bookmarks ----------------------------------------------------

class BookmarksScope:
    """scope-bookmarks/bookmarks: the current editor's bookmarks."""

    def search(self, c, query, uuid, done):
        from qtedit.editor_commands import MARKNUM_BOOKMARK
        window = c.window
        editor = window._editor() if hasattr(window, "_editor") else None
        results = []
        if editor is not None:
            line = 0
            arrow = icons.ko_svg("icomoon", "arrow-right14", 16, load_colors()["textbox-foreground"])
            while True:
                line = editor.markerNext(line, 1 << MARKNUM_BOOKMARK)
                if line < 0:
                    break
                number = str(line + 1)
                text = editor.getLine(line).rstrip("\r\n")
                line += 1
                if query != "" and query != number and query not in text:
                    continue
                results.append(Result(id=f"bookmark-{id(editor)}-{number}", name=f"line {number}",
                                      description=text, icon=arrow, scope="scope-bookmarks",
                                      data={"line": int(number), "editor": editor}))
        if results:
            c.render_results(results, uuid)
        done()

    def select(self, c, selected):
        data = selected[0].data
        editor = data["editor"]
        c.hide()
        editor.gotoPos(editor.lineEndPosition(data["line"] - 1))
        focus = getattr(c.window, "_return_focus_to_editor", None)
        if focus:
            QTimer.singleShot(0, c.window, focus)


# Scopes add-ons registered (Addon.register_scope): id -> Scope.
ADDON_SCOPES = {}


def register_addon_scope(scope):
    """A scope for every window's Commando, the ones made already too."""
    from qtedit import windows
    ADDON_SCOPES[scope.id] = scope
    for window in windows.open_windows():
        commando = getattr(window, "_commando", None)
        if commando is not None:
            commando.register_scope(scope)


def unregister_addon_scope(scope_id, scope=None):
    from qtedit import windows
    if scope is not None and ADDON_SCOPES.get(scope_id) is not scope:
        return
    ADDON_SCOPES.pop(scope_id, None)
    for window in windows.open_windows():
        commando = getattr(window, "_commando", None)
        if commando is not None:
            commando.unregister_scope(scope_id)


def default_scopes():
    """The scopes Komodo Edit registers, as their bootstrap.js do (the
    add-ons' ones every Commando adds itself)."""
    return [
        Scope("scope-combined", "Everything", EverythingScope(), ("icomoon", "search3"),
              description="Access all scopes at once", weight=100, quickscope=True),
        Scope("scope-combined-toolscmds", "Tools and Commands", ToolsCommandsScope(), ("icomoon", "cogs"),
              accesskey="L"),
        Scope("scope-files", "Files", FilesScope(), ("fontawesome", "file"),
              description="Search through your project files"),
        Scope("scope-openfiles", "Open Files", OpenFilesScope(), ("fontawesome", "folder-open"),
              description="Access your opened files"),
        Scope("scope-commands", "Commands", CommandsScope(), ("fontawesome", "cogs"),
              description="Run commands or invoke menu's"),
        Scope("scope-tools", "Tools", ToolsScope(), ("icomoon", "briefcase3"),
              description="Run your toolbox items (snippets, userscripts, etc)"),
        Scope("scope-bookmarks", "Bookmarks", BookmarksScope(), ("fontawesome", "star"),
              description="Navigate through your code bookmarks"),
        Scope("scope-shell", "Shell", ShellScope(), ("fontawesome", "terminal"),
              description="Run shell commands"),
        addons_ui.packages_scope(),
    ]

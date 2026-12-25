"""qtedit add-ons: the Python counterpart of Komodo's add-on interface.

A Komodo add-on was a bootstrapped extension (install.rdf, bootstrap.js
with startup/shutdown and loadIntoWindow/unloadFromWindow) using the
ko/* SDK: ko/commands, ko/keybindings, ko/menu, ko/prefs, notify and
ko.widgets. A qtedit add-on is a folder with an addon.json manifest and,
for add-ons with code, a Python module:

    addon.json   {"id": "wordcount@example.org", "name": "Word Count",
                  "version": "1.0", "description": "...", "api": 1,
                  "main": "main.py"}
    main.py      def activate(addon): ...      (startup)
                 def deactivate(addon): ...    (shutdown, optional)
                 def options(addon, parent): ...  (Options, optional)

`addon` is an Addon: everything registered through it (commands, menu
items, keybindings, pane widgets, event handlers, per-window setup) is
undone when the add-on is disabled or uninstalled, so neither needs a
restart. Data-only packages (no "main") can bring color schemes and
keybinding schemes, Komodo's "Color Schemes" and "Keybindings" package
kinds:

    "color_schemes": "schemes"            a folder of .ksf files
    "keybinding_schemes": "keybindings"   a folder of .kkf files

Add-ons live in <profile>/addons/<id>/ (the user's, which can be
uninstalled) and qtedit/addons/<id>/ (system add-ons that ship with
qtedit: they can be disabled but not uninstalled, as in Komodo).
Disabled ids are kept in the addons_disabled pref. Help >
Troubleshooting > Restart Without Addons starts once without the
profile's add-ons.

Komodo's online package catalogue (package_api_endpoint) no longer
exists, so there is nothing to browse or update from: packages come
from a folder or a .zip / .qtaddon archive.
"""
import importlib.util
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import traceback
import warnings
import zipfile
from dataclasses import dataclass, field
from typing import Callable, Optional

log = logging.getLogger("qtedit.addons")

API_VERSION = 1
MANIFEST = "addon.json"
ADDONS_DIR = "addons"  # in the profile (qtedit's config directory)
DATA_DIR = "addon-data"
DISABLED_PREF = "addons_disabled"
SYSTEM_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "addons")
ARCHIVE_SUFFIXES = (".zip", ".qtaddon")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@+-]*$")
COMMAND_RE = re.compile(r"^[a-zA-Z0-9_\-]+$")  # ko/commands exceptionInvalidCommandName
MODULE_PREFIX = "qtedit_addon_"

# scope_packages' package kinds (getPackageKinds), as far as qtedit has them.
ADDONS = "addons"
SCHEMES = "schemes"
KEYBINDS = "keybinds"
KIND_LABELS = {ADDONS: "Addons", SCHEMES: "Color Schemes", KEYBINDS: "Keybindings"}

# Events an add-on can listen to with addon.on(name, callback), after
# Komodo's window events. Callbacks get the window first.
EVENTS = {
    "window_opened": "(window): a main window was opened (komodo-ui-started)",
    "window_closed": "(window): a main window was closed",
    "view_opened": "(window, editor): a file or new buffer was opened",
    "view_closed": "(window, editor): an editor tab was closed",
    "current_view_changed": "(window, editor or None): another tab became current",
    "file_saved": "(window, editor, path): an editor was saved",
    "current_view_language_changed": "(window, editor): View as Language changed",
}

# Where an add-on's menu items can go: the menubar menus by Komodo id
# (popup ids work too, as in ko/menu's contexts).
# Context menus add-ons can put items in (ko/menu contexts): built when
# they open.
CONTEXT_MENUS = ("editorContextMenu",)

MENU_ALIASES = {
    "popup_file": "menu_file", "popup_edit": "menu_edit", "popup_sourcecode": "menu_code",
    "naviation_menupopup": "navigation_menu", "popup_view": "menu_view",
    "popup_project": "menu_project", "popup_tools": "menu_tools", "popup_help": "help_menu",
}


class AddonError(Exception):
    pass


# -- manifest ---------------------------------------------------------------

@dataclass
class Manifest:
    id: str
    name: str
    version: str = ""
    description: str = ""
    creator: str = ""
    homepage: str = ""
    icon: str = ""
    api: int = API_VERSION
    main: str = ""
    color_schemes: str = ""
    keybinding_schemes: str = ""
    raw: dict = field(default_factory=dict)

    @property
    def kind(self):
        if self.main:
            return ADDONS
        if self.color_schemes:
            return SCHEMES
        if self.keybinding_schemes:
            return KEYBINDS
        return ADDONS

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            raise AddonError(f"{MANIFEST} must contain a JSON object.")
        addon_id = data.get("id")
        if not isinstance(addon_id, str) or not ID_RE.match(addon_id):
            raise AddonError(f"{MANIFEST} has no valid \"id\" (letters, digits and ._@+- only).")
        name = data.get("name") or addon_id
        values = {}
        for key in ("version", "description", "creator", "homepage", "icon",
                    "main", "color_schemes", "keybinding_schemes"):
            value = data.get(key, "")
            if not isinstance(value, str):
                raise AddonError(f"{MANIFEST}: \"{key}\" must be a string.")
            values[key] = value
        for key in ("icon", "main", "color_schemes", "keybinding_schemes"):
            if values[key] and not _is_inside(values[key]):
                raise AddonError(f"{MANIFEST}: \"{key}\" must be a path inside the add-on.")
        api = data.get("api", API_VERSION)
        if not isinstance(api, int):
            raise AddonError(f"{MANIFEST}: \"api\" must be a number.")
        return cls(id=addon_id, name=str(name), api=api, raw=dict(data), **values)

    @classmethod
    def read(cls, directory):
        path = os.path.join(directory, MANIFEST)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            raise AddonError(f"No {MANIFEST} found.") from None
        except (OSError, ValueError) as exc:
            raise AddonError(f"Could not read {MANIFEST}: {exc}") from None
        return cls.from_dict(data)


def _is_inside(relative):
    """A manifest path must stay in the add-on's folder."""
    if os.path.isabs(relative) or relative.startswith(("/", "\\")):
        return False
    parts = re.split(r"[\\/]", relative)
    return ".." not in parts


# -- packages ---------------------------------------------------------------

@dataclass
class Package:
    """An installed add-on: its manifest, folder and state."""
    manifest: Manifest
    path: str
    system: bool = False
    error: str = ""  # why it could not be activated
    addon: Optional["Addon"] = None  # while active

    @property
    def id(self):
        return self.manifest.id

    @property
    def name(self):
        return self.manifest.name

    @property
    def version(self):
        return self.manifest.version

    @property
    def description(self):
        return self.manifest.description

    @property
    def kind(self):
        return self.manifest.kind

    @property
    def active(self):
        return self.addon is not None

    @property
    def compatible(self):
        """isCompatible: written for an API this qtedit has."""
        return self.manifest.api <= API_VERSION

    def icon_path(self):
        if self.manifest.icon:
            path = os.path.join(self.path, self.manifest.icon)
            if os.path.isfile(path):
                return path
        return None

    def has_options(self):
        return self.addon is not None and callable(getattr(self.addon.module, "options", None))

    def scheme_dir(self, key):
        relative = getattr(self.manifest, key)
        if not relative:
            return None
        path = os.path.join(self.path, relative)
        return path if os.path.isdir(path) else None


def _config_dir():
    from PySide6.QtCore import QStandardPaths
    from qtedit import userdata
    return userdata.location(QStandardPaths.StandardLocation.AppConfigLocation)


def user_dir():
    return os.path.join(_config_dir(), ADDONS_DIR)


def data_dir_for(addon_id):
    return os.path.join(_config_dir(), DATA_DIR, addon_id)


# -- the API an add-on gets -----------------------------------------------------

@dataclass
class _CommandEntry:
    command_id: str
    run: Callable[[], None]
    label: str
    enabled: Optional[Callable[[], bool]] = None
    checked: Optional[Callable[[], bool]] = None


@dataclass
class _MenuEntry:
    entry_id: str
    menu: str
    label: str = ""
    command: object = None  # a command id or a callable
    before: str = ""
    after: str = ""
    separator: bool = False


@dataclass
class _WidgetEntry:
    widget_id: str
    label: str
    factory: Callable
    pane: str = "right"
    icon: str = ""


class Addon:
    """What an add-on's activate() gets: ko/commands, ko/keybindings,
    ko/menu, ko/prefs, notify, ko.widgets and the window events, as one
    object that remembers what the add-on registered."""

    def __init__(self, manager, package, module=None):
        self._manager = manager
        self.package = package
        self.module = module
        self.id = package.id
        self.name = package.name
        self.version = package.version
        self.path = package.path
        self.manifest = package.manifest
        self._commands = {}  # command id -> _CommandEntry
        self._keys = {}  # command id -> [key labels]
        self._menus = {}  # entry id -> _MenuEntry
        self._widgets = {}  # widget id -> _WidgetEntry
        self._buttons = []  # toolbar button ids
        self._handlers = []  # (event, callback)
        self._window_setups = []  # [callback(window) -> cleanup or None]
        self._cleanups = {}  # (window, setup index) -> cleanup
        self._set_up = set()  # (window, setup index) already run
        self._connections = []  # (signal, slot)
        self._pref_defaults = {}  # pref name -> the value it replaced (or _MISSING)

    # Environment ---------------------------------------------------------

    @property
    def prefs(self):
        """The global prefs (ko/prefs). Prefix your own names with the
        add-on's, Komodo add-ons did the same."""
        from qtedit.prefs import get_global_prefs
        return get_global_prefs()

    def data_dir(self):
        """A folder for the add-on's own files, made on first use. It is
        kept when the add-on is uninstalled, like the add-on's prefs."""
        path = data_dir_for(self.id)
        os.makedirs(path, exist_ok=True)
        return path

    def windows(self):
        """The open main windows, oldest first."""
        from qtedit import windows
        return windows.open_windows()

    def window(self):
        """ko/windows getMain: the active main window, else the newest."""
        return self._manager.current_window()

    def editor(self):
        """The current editor of the active window (ko.views.manager.currentView), or None."""
        window = self.window()
        return window._editor() if window is not None else None

    def notify(self, message, timeout=5000, category=None, **opts):
        """notify/notify send, in the active window (notify.Notifier.send)."""
        window = self.window()
        notifier = getattr(window, "notifier", None)
        if notifier is not None:
            notifier.send(message, category, duration=timeout or None, **opts)
        elif window is not None:
            window.status_bar.showMessage(message, timeout)

    # ko/prefs ------------------------------------------------------------------

    def register_pref_default(self, name, value):
        """A pref's default (Komodo add-ons shipped them in
        defaults/preferences or as prefdefault): what prefs.get gives
        while nothing set the pref. Gone with the add-on."""
        from qtedit import prefs
        if name not in self._pref_defaults:
            self._pref_defaults[name] = prefs.ADDON_DEFAULTS.get(name, _MISSING)
        prefs.ADDON_DEFAULTS[name] = value

    def register_pref_overlay(self, panel, node, before=None, after=None, parent=None):
        """overlay chrome://komodo/content/pref/pref-<panel>.xul: put a
        piece of a Preferences page in, as a prefs_ui.json style tree
        ({"tag": "groupbox", "attrs": {...}, "children": [...]}). panel:
        "editsmart", "pref-editsmart.xul" or the chrome URL; before or
        after: an element id there; else it goes last in `parent` (an
        id) or the page. Prefs in it (pref="true", prefstring or id) are
        read and written like the page's own."""
        from qtedit import prefs_panels
        prefs_panels.add_overlay(self, panel, node, before=before, after=after, parent=parent)

    # Macros --------------------------------------------------------------------

    def register_macro_global(self, name, obj):
        """window.<name> for macros: a line "name.method();" in a toolbox
        macro calls obj.method() (Komodo add-ons' macros called their
        JavaScript objects, e.g. zendutils.addView();)."""
        from qtedit import macros
        macros.GLOBALS[name] = obj
        self._cleanups[("macro global", name)] = lambda: (
            macros.GLOBALS.get(name) is obj and macros.GLOBALS.pop(name))

    def register_macro_script(self, code, run):
        """A JavaScript macro the add-on ships (in a project template, say)
        that qtedit can't run: run() is called instead when a macro with
        this code (indentation and blank lines aside) runs."""
        from qtedit import macros
        key = macros.normalize_script(code)
        macros.SCRIPTS[key] = run
        self._cleanups[("macro script", key)] = lambda: (
            macros.SCRIPTS.get(key) is run and macros.SCRIPTS.pop(key))

    # Qt signals ----------------------------------------------------------------

    def connect(self, signal, slot):
        """signal.connect(slot), undone when the add-on stops (what an
        add-on's removeEventListener calls did on unload). For an
        editor's own signals (modified, marginClicked, ...). Returns a
        handle for disconnect()."""
        signal.connect(slot)
        handle = (signal, slot)
        self._connections.append(handle)
        return handle

    def disconnect(self, handle):
        """Undo one connect() (e.g. when its editor closes)."""
        for index, known in enumerate(self._connections):
            if known is handle:
                del self._connections[index]
                _disconnect_quietly(*handle)
                return

    # ko/commands -------------------------------------------------------------

    def register_command(self, name, run, label=None, enabled=None, checked=None,
                         default_bind=None, force_bind=False):
        """ko/commands register: a command keybindings and Commando's
        Commands scope can reach. name gets a cmd_ prefix unless it has
        one; returns the command id. default_bind is a key label
        ("Ctrl+Shift+W", or "Ctrl+K, W" for a chord), used while the
        keybinding scheme doesn't bind the command or (force_bind) the
        keys themselves to something else."""
        command_id = name if name.startswith("cmd") else "cmd_" + name
        if not COMMAND_RE.match(command_id):
            raise AddonError(f"The command '{command_id}' is not formed properly (^[a-zA-Z0-9_\\-]+$)")
        # A system add-on is Komodo's own module, so it may take a command
        # Komodo described but qtedit doesn't run yet (cmd_checkSpelling).
        if self._manager.command_in_use(command_id, komodo_described_ok=self.package.system):
            raise AddonError(f"The command '{command_id}' is already in use")
        entry = _CommandEntry(command_id, run, label or command_id, enabled, checked)
        self._commands[command_id] = entry
        self._manager.command_added(self, entry)
        if default_bind:
            self.register_keybinding(command_id, default_bind, force_bind)
        return command_id

    def unregister_command(self, name):
        command_id = name if name.startswith("cmd") else "cmd_" + name
        entry = self._commands.pop(command_id, None)
        if entry is None:
            return
        self._keys.pop(command_id, None)
        self._manager.command_removed(self, entry)

    # ko/keybindings ----------------------------------------------------------

    def register_keybinding(self, command, keybind, force=False):
        """ko/keybindings register. keybind: "Ctrl+Shift+W", a chord as
        "Ctrl+K, W" or a list ["Ctrl+K", "W"]. Komodo wrote it into the
        scheme; here it is a default the scheme can override, so it
        goes when the add-on does."""
        command_id = command if command.startswith("cmd") else "cmd_" + command
        if isinstance(keybind, str):
            keybind = [part.strip() for part in keybind.split(",")]
        label = ", ".join(keybind)
        self._keys.setdefault(command_id, [])
        if label not in self._keys[command_id]:
            self._keys[command_id].append(label)
        self._manager.keys_changed(command_id, self._keys[command_id], force)

    def unregister_keybinding(self, command):
        command_id = command if command.startswith("cmd") else "cmd_" + command
        if self._keys.pop(command_id, None) is not None:
            self._manager.keys_changed(command_id, [], False)

    # ko/menu -----------------------------------------------------------------

    def register_menu(self, label=None, command=None, menu="menu_tools", id=None,
                      before="", after="", separator=False):
        """ko/menu register: a menu item in a menubar menu (menu_file,
        menu_edit, menu_code, navigation_menu, menu_view, menu_project,
        menu_tools, help_menu, a submenu's id, or a popup id).
        command: a command id (registered or Komodo's) or a callable.
        before/after: a sibling's command id or submenu id. Returns the
        item's id, for unregister_menu."""
        if not label and not separator:
            raise AddonError("Menu registration failed due to missing label property")
        entry_id = re.sub(r"\W+", "", id or label or f"separator{len(self._menus)}")
        entry = _MenuEntry(entry_id, MENU_ALIASES.get(menu, menu), label or "", command,
                           before, after, separator)
        self._menus[entry_id] = entry
        self._manager.menu_added(self, entry)
        return entry_id

    def unregister_menu(self, entry_id):
        entry = self._menus.pop(re.sub(r"\W+", "", entry_id), None)
        if entry is not None:
            self._manager.menu_removed(self, entry)

    # ko/button -----------------------------------------------------------------

    def register_button(self, id, label, command, icon="", tooltip="", before=None, after=None,
                        checkbox=False):
        """ko/button register: a button on the main toolbar, in the group
        of the button `before` or `after` names (toggleLeftPane,
        saveButton, macroRecord, ...), else before the pane toggles.
        command: a command id; icon: a skin CSS class ("eye-icon") or
        rule (".eye-icon:before"); checkbox: shows the command's checked
        state. View > Toolbars > Customize lists it."""
        from qtedit import toolbar
        glyph = icon if not icon or ":" in icon or icon.startswith("#") else f".{icon.lstrip('.')}:before"
        button = toolbar.Button(id, command, glyph, label, tooltip or label,
                                kind="checkbox" if checkbox else "button")
        group = toolbar.add_button(button, before=before, after=after)
        self._buttons.append(id)
        self._manager.button_added(group, button)

    def register_dynamic_button(self, id, label, command=None, icon="question4", tooltip="",
                                menuitems=None, is_enabled=None, state=None, group="default",
                                group_ordinal=1000, ordinal=0):
        """ko/dynamic-button register: a button in #side-top-toolbar,
        after the standard ones, shown only while is_enabled(window)
        holds (without it, while the command id is enabled). icon: an
        IcoMoon name ("earth2", "circle-code"); menuitems(window): items
        for its menu (toolbar.DynamicButton); state(window): (counter,
        "ok"/"error"/"warning"/"info") for the badge."""
        from qtedit import toolbar
        spec = toolbar.register_dynamic(toolbar.DynamicButton(
            id, label, tooltip, icon, command, menuitems, is_enabled, state, group,
            group_ordinal, ordinal))
        self._cleanups[("dynamic button", id)] = lambda: (
            spec in toolbar.DYNAMIC and toolbar.unregister_dynamic(id))

    def register_share(self, name, label, share):
        """ko/share register: a sharing tool in every Share menu;
        share(content, meta, parent) gets the text, {"title", "language"}
        and the window or dialog it was chosen in."""
        from qtedit import share as share_module
        share_module.register(name, label, share)
        self._cleanups[("share", name)] = lambda: (
            share_module.MODULES.get(name) is not None and share_module.MODULES[name].share is share
            and share_module.unregister(name))

    def register_scope(self, id, name, handler, icon=("fontawesome", "code"), description="",
                       invisible=False, weight=None):
        """commando registerScope: a Commando scope in every window.
        handler: search(commando, query, uuid, done) and select(commando,
        results), as qtedit.commando_scopes' scopes; icon: (kind, name)
        of a ko-svg icon; invisible: not in the scope list (opened by
        the add-on itself)."""
        from qtedit import commando_scopes
        from qtedit.commando import Scope
        scope = Scope(id, name, handler, tuple(icon), description=description, weight=weight,
                      invisible=invisible)
        commando_scopes.register_addon_scope(scope)
        self._cleanups[("scope", id)] = lambda: commando_scopes.unregister_addon_scope(id, scope)
        return scope

    def unregister_button(self, id):
        if id in self._buttons:
            from qtedit import toolbar
            self._buttons.remove(id)
            toolbar.remove_button(id)
            self._manager.button_removed(id)

    # ko.widgets ----------------------------------------------------------------

    def register_widget(self, widget_id, label, factory, pane="right", icon=""):
        """ko.widgets registerWidget: a tab in a side pane of every
        window. factory(window) makes the widget; pane is "left",
        "right" or "bottom"; icon a pane glyph name (icons.icon, the
        skin's variables.less: "code", "inbox", "paint-brush", ...)."""
        if pane not in ("left", "right", "bottom"):
            raise AddonError(f"Unknown pane '{pane}'")
        entry = _WidgetEntry(widget_id, label, factory, pane, icon)
        self._widgets[widget_id] = entry
        self._manager.widget_added(self, entry)

    def unregister_widget(self, widget_id):
        entry = self._widgets.pop(widget_id, None)
        if entry is not None:
            self._manager.widget_removed(self, entry)

    # Events and windows --------------------------------------------------------

    def on(self, event, callback):
        """Listen to a window event (see EVENTS)."""
        if event not in EVENTS:
            raise AddonError(f"Unknown event '{event}'")
        self._handlers.append((event, callback))

    def off(self, event, callback):
        if (event, callback) in self._handlers:
            self._handlers.remove((event, callback))

    def each_window(self, setup):
        """bootstrap.js loadIntoWindow: setup(window) runs for every open
        window and each one opened later. What it returns, if callable,
        runs when the add-on stops or the window closes
        (unloadFromWindow)."""
        index = len(self._window_setups)
        self._window_setups.append(setup)
        for window in self.windows():
            self._run_setup(window, index)

    def _run_setup(self, window, index):
        if (window, index) in self._set_up:
            return
        self._set_up.add((window, index))
        try:
            cleanup = self._window_setups[index](window)
        except Exception:
            log.exception("%s: setting up a window failed", self.id)
            return
        if callable(cleanup):
            self._cleanups[(window, index)] = cleanup

    def _window_opened(self, window):
        for index in range(len(self._window_setups)):
            self._run_setup(window, index)

    def _window_closed(self, window):
        for key in [k for k in self._cleanups if k[0] is window]:
            _call_quietly(self._cleanups.pop(key), self.id)
        self._set_up = {k for k in self._set_up if k[0] is not window}

    def _emit(self, event, args):
        for name, callback in list(self._handlers):
            if name == event:
                try:
                    callback(*args)
                except Exception:
                    log.exception("%s: %s handler failed", self.id, event)

    def _undo_all(self):
        """Everything the add-on registered, in reverse."""
        for key in list(self._cleanups):
            _call_quietly(self._cleanups.pop(key), self.id)
        self._set_up.clear()
        self._window_setups.clear()
        self._handlers.clear()
        for signal, slot in reversed(self._connections):
            _disconnect_quietly(signal, slot)
        self._connections.clear()
        from qtedit import prefs, prefs_panels
        prefs_panels.remove_overlays(self)
        for name, previous in self._pref_defaults.items():
            if previous is _MISSING:
                prefs.ADDON_DEFAULTS.pop(name, None)
            else:
                prefs.ADDON_DEFAULTS[name] = previous
        self._pref_defaults.clear()
        for button_id in list(self._buttons):
            self.unregister_button(button_id)
        for widget_id in list(self._widgets):
            self.unregister_widget(widget_id)
        for entry_id in list(self._menus):
            self.unregister_menu(entry_id)
        for command_id in list(self._keys):
            self.unregister_keybinding(command_id)
        for command_id in list(self._commands):
            self.unregister_command(command_id)


_MISSING = object()


def _disconnect_quietly(signal, slot):
    """The sender may be gone already (a closed editor); PySide then
    raises or, for a sender being destroyed, only warns."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        try:
            signal.disconnect(slot)
        except (RuntimeError, TypeError):
            pass


def _call_quietly(func, addon_id, *args):
    try:
        func(*args)
    except Exception:
        log.exception("%s: cleanup failed", addon_id)


# -- the manager ------------------------------------------------------------------

class AddonManager:
    """Finds, starts, stops, installs and removes add-ons, and applies
    what active add-ons registered to every main window."""

    def __init__(self, system_dir=SYSTEM_DIR, user_dir_fn=user_dir, prefs=None):
        self.system_dir = system_dir
        self._user_dir_fn = user_dir_fn
        self._prefs = prefs
        self.packages = {}  # id -> Package, system first then the user's
        self.started = False
        self.listeners = []  # callables run after any change (the manager UIs)
        self._windows = []  # windows the registrations were applied to
        self._shortcuts = {}  # (window, command id) -> QAction

    # Discovery and state -------------------------------------------------------

    @property
    def prefs(self):
        if self._prefs is None:
            from qtedit.prefs import get_global_prefs
            return get_global_prefs()
        return self._prefs

    def user_dir(self):
        return self._user_dir_fn()

    def scan(self):
        """Read the manifests again; active add-ons stay as they are."""
        found = {}
        for directory, system in ((self.system_dir, True), (self.user_dir(), False)):
            if not directory or not os.path.isdir(directory):
                continue
            for name in sorted(os.listdir(directory)):
                path = os.path.join(directory, name)
                if not os.path.isdir(path):
                    continue
                try:
                    manifest = Manifest.read(path)
                except AddonError as exc:
                    log.warning("Skipping add-on folder %s: %s", path, exc)
                    continue
                if manifest.id in found and found[manifest.id].system and not system:
                    log.warning("Add-on %s in %s shadows a system add-on; skipped", manifest.id, path)
                    continue
                old = self.packages.get(manifest.id)
                if old is not None and old.active and os.path.samefile(old.path, path):
                    found[manifest.id] = old
                else:
                    found[manifest.id] = Package(manifest, path, system)
        for addon_id, old in self.packages.items():
            if addon_id not in found and old.active:
                self._stop(old)
        self.packages = found
        return list(found.values())

    def get(self, addon_id):
        return self.packages.get(addon_id)

    def disabled_ids(self):
        return set(self.prefs.get(DISABLED_PREF) or [])

    def is_disabled(self, addon_id):
        return addon_id in self.disabled_ids()

    def _set_disabled(self, addon_id, disabled):
        ids = self.disabled_ids()
        if disabled:
            ids.add(addon_id)
        else:
            ids.discard(addon_id)
        self.prefs.set(DISABLED_PREF, sorted(ids))

    def _changed(self):
        _refresh_scheme_caches()
        for listener in list(self.listeners):
            try:
                listener()
            except Exception:
                log.exception("add-on listener failed")

    # Starting and stopping ---------------------------------------------------

    def start(self):
        """Activate the enabled add-ons (once, at the first window)."""
        if self.started:
            return
        self.started = True
        self.scan()
        for package in self.packages.values():
            if not self.is_disabled(package.id):
                self._start(package)
        self._changed()

    def stop_all(self):
        for package in self.packages.values():
            if package.active:
                self._stop(package)
        self.started = False

    def _start(self, package):
        """bootstrap.js startup: import the module and call activate."""
        package.error = ""
        if not package.compatible:
            package.error = (f"Written for add-on API {package.manifest.api}; "
                             f"this qtedit has API {API_VERSION}.")
            return False
        module = None
        if package.manifest.main:
            try:
                module = _import_main(package)
            except Exception as exc:
                package.error = _describe_error(exc)
                log.error("Could not load add-on %s:\n%s", package.id, traceback.format_exc())
                return False
        addon = Addon(self, package, module)
        package.addon = addon
        activate = getattr(module, "activate", None)
        if activate is not None:
            try:
                activate(addon)
            except Exception as exc:
                package.error = _describe_error(exc)
                log.error("Add-on %s failed to start:\n%s", package.id, traceback.format_exc())
                addon._undo_all()
                package.addon = None
                _forget_module(package)
                return False
        return True

    def _stop(self, package):
        """bootstrap.js shutdown: deactivate, then undo what is left."""
        addon = package.addon
        if addon is None:
            return
        deactivate = getattr(addon.module, "deactivate", None)
        if deactivate is not None:
            _call_quietly(deactivate, package.id, addon)
        addon._undo_all()
        package.addon = None
        _forget_module(package)

    def enable(self, addon_id):
        package = self.packages[addon_id]
        self._set_disabled(addon_id, False)
        ok = True
        if self.started and not package.active:
            ok = self._start(package)
        self._changed()
        return ok

    def disable(self, addon_id):
        package = self.packages[addon_id]
        self._set_disabled(addon_id, True)
        self._stop(package)
        package.error = ""
        self._changed()

    # Installing and removing ---------------------------------------------------

    def read_source(self, source):
        """The manifest of a folder or archive to install, and a callable
        that copies it into place: (Manifest, folder to copy, cleanup)."""
        if os.path.isdir(source):
            return Manifest.read(source), source, lambda: None
        if not zipfile.is_zipfile(source):
            raise AddonError("Not an add-on: choose a folder with an addon.json, or a .zip or .qtaddon file.")
        tmp = tempfile.mkdtemp(prefix="qtedit-addon-")
        try:
            root = _extract(source, tmp)
            return Manifest.read(root), root, lambda: shutil.rmtree(tmp, ignore_errors=True)
        except Exception:
            shutil.rmtree(tmp, ignore_errors=True)
            raise

    def install(self, source):
        """Install (or replace) the add-on in a folder or archive and
        start it unless it is disabled. Returns its Package."""
        manifest, root, cleanup = self.read_source(source)
        try:
            existing = self.packages.get(manifest.id)
            if existing is not None and existing.system:
                raise AddonError(f"\"{existing.name}\" is a system add-on and cannot be replaced.")
            target_parent = self.user_dir()
            os.makedirs(target_parent, exist_ok=True)
            target = os.path.join(target_parent, _folder_name(manifest.id))
            if existing is not None:
                self._stop(existing)
                if os.path.abspath(existing.path) != os.path.abspath(target):
                    shutil.rmtree(existing.path, ignore_errors=True)
            staging = tempfile.mkdtemp(prefix=".install-", dir=target_parent)
            try:
                shutil.copytree(root, os.path.join(staging, "addon"),
                                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git"))
                if os.path.exists(target):
                    shutil.rmtree(target)
                os.replace(os.path.join(staging, "addon"), target)
            finally:
                shutil.rmtree(staging, ignore_errors=True)
        finally:
            cleanup()
        package = Package(Manifest.read(target), target, False)
        self.packages[package.id] = package
        if self.started and not self.is_disabled(package.id):
            self._start(package)
        self._changed()
        return package

    def uninstall(self, addon_id):
        package = self.packages[addon_id]
        if package.system:
            raise AddonError(f"\"{package.name}\" comes with qtedit; it can be disabled but not uninstalled.")
        self._stop(package)
        shutil.rmtree(package.path, ignore_errors=True)
        del self.packages[addon_id]
        self._set_disabled(addon_id, False)
        self._changed()

    def show_options(self, addon_id, parent):
        package = self.packages[addon_id]
        if package.has_options():
            package.addon.module.options(package.addon, parent)

    # Contributions -------------------------------------------------------------

    def scheme_dirs(self, key):
        """Folders of active (enabled) packages' .ksf or .kkf files."""
        if not self.started:
            return []
        return [d for p in self.packages.values()
                if p.active for d in [p.scheme_dir(key)] if d]

    def active_addons(self):
        return [p.addon for p in self.packages.values() if p.addon is not None]

    def emit(self, event, *args):
        for addon in self.active_addons():
            addon._emit(event, args)

    def current_window(self):
        from PySide6.QtWidgets import QApplication
        from qtedit import windows
        open_ = windows.open_windows()
        active = QApplication.activeWindow()
        for window in open_:
            if window is active:
                return window
        return open_[-1] if open_ else None

    # Windows ---------------------------------------------------------------

    def window_opened(self, window):
        """MainWindow is built: apply every active add-on's commands,
        menu items and widgets, then run their per-window setups."""
        self.start()
        if window in self._windows:
            return
        self._windows.append(window)
        for addon in self.active_addons():
            for entry in addon._commands.values():
                self._add_command(window, entry)
            for entry in addon._menus.values():
                self._add_menu(window, addon, entry)
            for entry in addon._widgets.values():
                self._add_widget(window, entry)
            self._add_buttons(window, addon)
        for addon in self.active_addons():
            addon._window_opened(window)
        self.emit("window_opened", window)

    def has_window(self, window):
        return window in self._windows

    def window_closed(self, window):
        if window not in self._windows:
            return
        self.emit("window_closed", window)
        for addon in self.active_addons():
            addon._window_closed(window)
        self._windows.remove(window)
        for key in [k for k in self._shortcuts if k[0] is window]:
            del self._shortcuts[key]

    def command_in_use(self, command_id, komodo_described_ok=False):
        for addon in self.active_addons():
            if command_id in addon._commands:
                return True
        for window in self._windows:
            if command_id in window._komodo_commands():
                return True
        if komodo_described_ok:
            return False
        from qtedit import keybindings
        return command_id in keybindings.descriptions()

    def command_added(self, addon, entry):
        from qtedit import keybindings
        keybindings.register_description(entry.command_id, entry.label)
        for window in self._windows:
            self._add_command(window, entry)

    def command_removed(self, addon, entry):
        from qtedit import keybindings
        keybindings.unregister_description(entry.command_id)
        for window in self._windows:
            window._komodo_commands().pop(entry.command_id, None)
            action = self._shortcuts.pop((window, entry.command_id), None)
            if action is not None:
                window.removeAction(action)
                window._window_shortcuts.pop(entry.command_id, None)
                action.deleteLater()

    def _add_command(self, window, entry):
        from qtedit.menus import Command, add_window_shortcut
        command = Command(entry.run, checked=entry.checked, enabled=entry.enabled)
        window._komodo_commands()[entry.command_id] = command
        action = add_window_shortcut(window, "", lambda c=entry.command_id: window._run_command_id(c))
        self._shortcuts[(window, entry.command_id)] = action
        window._window_shortcuts[entry.command_id] = action
        window._apply_keybindings()

    def keys_changed(self, command_id, labels, force):
        from qtedit import keybindings
        keybindings.set_addon_keys(command_id, labels, force)

    def menu_added(self, addon, entry):
        for window in self._windows:
            self._add_menu(window, addon, entry)

    def menu_removed(self, addon, entry):
        from PySide6.QtWidgets import QMenu
        for window in self._windows:
            menu = window.menuBar().findChild(QMenu, entry.menu)
            if menu is None:
                continue
            for action in menu.actions():
                if action.objectName() == _menu_object_name(addon, entry):
                    menu.removeAction(action)
                    action.deleteLater()

    def _add_menu(self, window, addon, entry):
        from PySide6.QtWidgets import QMenu
        if entry.menu in CONTEXT_MENUS:
            return  # added each time the context menu opens (add_context_items)
        menu = window.menuBar().findChild(QMenu, entry.menu)
        if menu is None:
            log.warning("%s: no menu '%s' for '%s'", addon.id, entry.menu, entry.entry_id)
            return
        self._insert_menu_entry(window, menu, addon, entry)

    def add_context_items(self, menu, popup_id, window):
        """The add-ons' items for a context menu (editorContextMenu) that
        is about to open, built afresh each time like the menu itself."""
        for addon in self.active_addons():
            for entry in addon._menus.values():
                if entry.menu == popup_id:
                    self._insert_menu_entry(window, menu, addon, entry, context=True)

    def _insert_menu_entry(self, window, menu, addon, entry, context=False):
        from PySide6.QtGui import QAction
        action = QAction(entry.label, menu)
        action.setObjectName(_menu_object_name(addon, entry))
        if entry.separator:
            action.setSeparator(True)
        elif callable(entry.command):
            action.triggered.connect(lambda _c=False, f=entry.command: _call_command(addon, f))
        elif isinstance(entry.command, str):
            command_id = entry.command
            action.setData(command_id)
            command = window._komodo_commands().get(command_id)
            if command is not None and command.checked is not None:
                action.setCheckable(True)
            action.triggered.connect(lambda _c=False, c=command_id: window._run_command_id(c))
            if context and command is not None and command.enabled is not None:
                # (A menubar menu refreshes its items' states as it opens.)
                try:
                    action.setEnabled(bool(command.enabled()))
                except Exception:
                    log.exception("%s: enabled check of %s failed", addon.id, command_id)
            from qtedit import keybindings
            labels = keybindings.current().active_keys(command_id)
            if labels:
                action.setText(f"{entry.label}\t{labels[-1]}")
        anchor = _find_sibling(menu, entry.before or entry.after)
        if anchor is not None and entry.after:
            actions = menu.actions()
            index = actions.index(anchor)
            anchor = actions[index + 1] if index + 1 < len(actions) else None
        if anchor is not None:
            menu.insertAction(anchor, action)
        else:
            menu.addAction(action)

    def button_added(self, group, button):
        for window in self._windows:
            bar = getattr(window, "_toolbar", None)
            if bar is not None:
                bar.button_added(group, button)

    def _add_buttons(self, window, addon):
        """Buttons registered before this window's toolbar knew them."""
        from qtedit import toolbar
        bar = getattr(window, "_toolbar", None)
        if bar is None:
            return
        for button_id in addon._buttons:
            if button_id not in bar.buttons:
                found = toolbar.find_button(button_id)
                if found is not None:
                    bar.button_added(*found)

    def button_removed(self, button_id):
        for window in self._windows:
            bar = getattr(window, "_toolbar", None)
            if bar is not None:
                bar.button_removed(button_id)

    def widget_added(self, addon, entry):
        for window in self._windows:
            self._add_widget(window, entry)

    def widget_removed(self, addon, entry):
        for window in self._windows:
            try:
                pane = window.pane_with(entry.widget_id)
            except KeyError:
                continue
            _label, widget, _fallback, _visible = pane.take_widget(entry.widget_id)
            widget.deleteLater()

    def _add_widget(self, window, entry):
        try:
            widget = entry.factory(window)
        except Exception:
            log.exception("Widget %s could not be made", entry.widget_id)
            return
        pane = {"left": window.left_pane, "right": window.right_pane,
                "bottom": window.bottom_pane}[entry.pane]
        pane.add_widget(entry.widget_id, entry.label, widget, entry.icon or "circle-code")


def _menu_object_name(addon, entry):
    return f"addon:{addon.id}:{entry.entry_id}"


def _find_sibling(menu, key):
    if not key:
        return None
    for action in menu.actions():
        if action.data() == key or (action.menu() is not None and action.menu().objectName() == key) \
                or action.objectName() == key:
            return action
    return None


def _call_command(addon, func):
    try:
        func()
    except Exception:
        log.exception("%s: menu command failed", addon.id)


def _describe_error(exc):
    return f"{type(exc).__name__}: {exc}"


def _folder_name(addon_id):
    return re.sub(r"[^A-Za-z0-9._@+-]", "_", addon_id)


def _module_name(addon_id):
    return MODULE_PREFIX + re.sub(r"\W", "_", addon_id)


def _import_main(package):
    """The add-on's main file as the package qtedit_addon_<id>, so its
    other modules import relatively (from . import helpers)."""
    path = os.path.join(package.path, package.manifest.main)
    if not os.path.isfile(path):
        raise AddonError(f"Main file {package.manifest.main} not found.")
    name = _module_name(package.id)
    _forget_module(package)
    spec = importlib.util.spec_from_file_location(name, path, submodule_search_locations=[package.path])
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module


def _forget_module(package):
    """Drop the add-on's modules, so enabling or reinstalling it loads
    its code afresh."""
    name = _module_name(package.id)
    for key in [k for k in sys.modules if k == name or k.startswith(name + ".")]:
        del sys.modules[key]


def _extract(archive, target):
    """Unpack an archive, refusing members that would land outside the
    target. The add-on is the folder holding addon.json: the archive's
    root, or its single top folder."""
    with zipfile.ZipFile(archive) as zf:
        root = os.path.realpath(target)
        for info in zf.infolist():
            name = info.filename
            dest = os.path.realpath(os.path.join(root, name))
            if os.path.isabs(name) or not (dest == root or dest.startswith(root + os.sep)):
                raise AddonError(f"Unsafe path in archive: {name}")
            # Symbolic links (Unix mode in external_attr) could point anywhere.
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise AddonError(f"Archive contains a link: {name}")
        zf.extractall(root)
    if os.path.isfile(os.path.join(target, MANIFEST)):
        return target
    entries = [e for e in os.listdir(target) if not e.startswith("__MACOSX")]
    if len(entries) == 1 and os.path.isfile(os.path.join(target, entries[0], MANIFEST)):
        return os.path.join(target, entries[0])
    raise AddonError(f"No {MANIFEST} found in the archive.")


def _refresh_scheme_caches():
    """Color and keybinding schemes from packages come and go."""
    from qtedit import keybindings, schemes
    keybindings.clear_cache()
    clear = getattr(schemes, "clear_cache", None)
    if clear is not None:
        clear()


_manager = None


def manager():
    """The application's AddonManager."""
    global _manager
    if _manager is None:
        _manager = AddonManager()
    return _manager


def set_manager(new):
    """Tests: use another manager (None for a fresh default one)."""
    global _manager
    if _manager is not None and _manager is not new:
        _manager.stop_all()
    _manager = new

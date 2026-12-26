"""Minimal, Qt-native preferences store.

Komodo's legacy koPrefs.py (src/prefs/koPrefs.py) is a typed key/value store
per preference-set node, with nodes forming an inheritance chain (global
defaults <- user prefs <- project prefs) and change notification via
nsIObserverService, persisted as XML with a pickle fast-cache. None of that
machinery is worth porting: Python/JSON already carry str/int/float/bool
natively (Komodo's explicit type tagging was an XPCOM necessity), and Qt
signals are a more natural fit than an XPCOM observer service. This keeps
only the two ideas actually worth keeping -- a typed store and a parent
inheritance chain -- as a small, from-scratch implementation.
"""
import json
import os
import sys

from PySide6.QtCore import QObject, QStandardPaths, Signal

from qtedit import userdata
from qtedit.formatters.defaults import DEFAULT_PREFS as FORMATTER_DEFAULTS

# Komodo's own defaults (lib/support/prefs.xml) come from
# skin/komodo12/prefs_defaults.json; these are qtedit's exceptions.
DEFAULT_PREFS = {
    # Komodo's prefs.xml is preprocessed per platform.
    "endOfLine": "CRLF" if sys.platform.startswith("win") else "LF",
    # Komodo's factory scheme is Default; qtedit's menus were matched
    # against Legacy (what Komodo 12 kept for upgraded profiles), so that
    # stays qtedit's until the user picks another.
    "keybinding-scheme": "Legacy",
    # Komodo 12 drew its own window frame by default (ui.hide.chrome);
    # qtedit keeps the desktop's, which also snaps, shadows and tiles the
    # window, until the user turns native borders off.
    "ui.hide.chrome": False,
    # Komodo 12 put the statusbar above the editor by default; qtedit
    # started out with the classic one below it and keeps that.
    "ui.classic.statusbar": True,
    # Mozilla's print settings (print.print_headerleft etc.), not Komodo
    # prefs; printing.py prints the path, page number and time by default.
    "printHeaderFilepath": True,
    "printFooterPageNumber": True,
    "printFooterTimeStamp": True,
    # Komodo checked CSS with Gecko's parser by default
    # (lint_css_mozilla_parser_enabled), which qtedit doesn't have; its own
    # parser, off by default there, stands in (linters.lint_css).
    "lint_css_komodo_parser_enabled": True,
    # ESLint's prefs, which Komodo's prefs.p.xml didn't declare (the add-on
    # it came from read them with defaults: koESLintLinter.py).
    "lint_eslint_enabled": False,
    "eslint_binary": "",
    "eslint_config": "",
    # Komodo IDE's debugger connection (debugger/listener.py). Xdebug 3
    # connects to 9003 by default (Komodo's 9000 was Xdebug 2's).
    "debuggerListen": False,
    "debuggerListenerPortType": "specific",
    "debuggerListenerPort": 9003,
    "debuggerListenerRemote": False,
    "debuggerRemoteBreakOnFirstLine": True,
    # The Code Profiler's remote requests (profiler/, the Debugger panel):
    # ask, as ko.dialogs.yesNo does for an unset doNotAsk pref.
    "donotask_allow_remote_profiling": False,
    "donotask_action_allow_remote_profiling": "",
    # Komodo IDE's formatter configurations (configuredFormatters and one
    # dict per configuration id, formatters/defaults.py).
    **FORMATTER_DEFAULTS,
}

# Defaults add-ons declare (prefs.xml / install.rdf's default prefs),
# below qtedit's and above Komodo's; addons.Addon.register_pref_default.
ADDON_DEFAULTS = {}


def _prefs_file_path():
    config_dir = userdata.location(QStandardPaths.StandardLocation.AppConfigLocation)
    return os.path.join(config_dir, "prefs.json")


class PrefSet(QObject):
    """A typed key/value store. `parent_prefs`, if given, forms an
    inheritance chain: get() falls through to it when a name isn't set
    locally, as koPreferenceSet's parent did (global <- project <- file).
    `changed` fires for a local change and for a parent's change that
    isn't hidden by a local value, so a view watching its file's prefs
    sees a global or project change too."""

    changed = Signal(str)

    def __init__(self, parent_prefs=None, parent=None):
        super().__init__(parent)
        self.parent_prefs = None
        self._values = {}
        self.set_parent(parent_prefs, notify=False)

    def get(self, name, default=None):
        if name in self._values:
            return self._values[name]
        if self.parent_prefs is not None:
            return self.parent_prefs.get(name, default)
        # The root of a chain falls back to the defaults.
        if name in DEFAULT_PREFS:
            return DEFAULT_PREFS[name]
        if name in ADDON_DEFAULTS:
            return ADDON_DEFAULTS[name]
        return _komodo_defaults().get(name, default)

    def set(self, name, value):
        if name in self._values and self._values[name] == value:
            return
        self._values[name] = value
        self.changed.emit(name)

    def delete(self, name):
        """deletePref: drop the local value, the parent's shows again."""
        if name in self._values:
            del self._values[name]
            self.changed.emit(name)

    def has_local(self, name):
        return name in self._values

    def as_dict(self):
        return dict(self._values)

    def chain_names(self):
        """The names set anywhere in this chain below its root."""
        names = set()
        prefs = self
        while prefs is not None and prefs.parent_prefs is not None:
            names.update(prefs._values)
            prefs = prefs.parent_prefs
        return names

    def set_parent(self, parent_prefs, notify=True):
        """_setupPreferenceChain: hang this set under another parent
        (the current project's prefs or the global ones). With `notify`,
        `changed` fires for every name whose value moved."""
        if parent_prefs is self.parent_prefs:
            return
        old = self.parent_prefs
        names = set()
        before = {}
        if notify:
            for prefs in (old, parent_prefs):
                if prefs is not None:
                    names.update(prefs.chain_names())
            names.difference_update(self._values)
            before = {name: self.get(name) for name in names}
        if old is not None:
            old.changed.disconnect(self._parent_changed)
        self.parent_prefs = parent_prefs
        if parent_prefs is not None:
            parent_prefs.changed.connect(self._parent_changed)
        for name in sorted(names):
            if self.get(name) != before[name]:
                self.changed.emit(name)

    def _parent_changed(self, name):
        if name not in self._values:
            self.changed.emit(name)


class GlobalPrefSet(PrefSet):
    """The root PrefSet over Komodo's defaults, persisted to a JSON file
    under the platform's standard config directory, saved on every change
    (the file is tiny, so there's no need for Komodo's pickle-cache trick to
    avoid a full parse on next launch)."""

    def __init__(self, path=None):
        super().__init__(parent_prefs=None)
        self._path = path or _prefs_file_path()
        self._load()
        self.changed.connect(self._save)

    def _load(self):
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                saved = json.load(f)
        except (OSError, ValueError):
            return
        if isinstance(saved, dict):
            self._values.update(saved)

    def _save(self, _name=None):
        os.makedirs(os.path.dirname(self._path), exist_ok=True)
        with open(self._path, "w", encoding="utf-8") as f:
            json.dump(self._values, f, indent=2, sort_keys=True)


_komodo_defaults_cache = None


def _komodo_defaults():
    global _komodo_defaults_cache
    if _komodo_defaults_cache is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "skin", "komodo12", "prefs_defaults.json")
        try:
            with open(path, encoding="utf-8") as f:
                _komodo_defaults_cache = json.load(f)
        except (OSError, ValueError):
            _komodo_defaults_cache = {}
    return _komodo_defaults_cache


_global_prefs = None


def get_global_prefs():
    global _global_prefs
    if _global_prefs is None:
        _global_prefs = GlobalPrefSet()
    return _global_prefs


DOC_STATE_FILE = "docstate.json"


class DocumentPrefStore:
    """docStateMRU: each file's own prefs (koFilePreferenceSet), kept
    for the docStateMRUSize most recently used files, in a JSON file next
    to prefs.json."""

    def __init__(self, path=None, size=None):
        self._path = path or os.path.join(os.path.dirname(_prefs_file_path()), DOC_STATE_FILE)
        self._size = size
        self._entries = None

    def _load(self):
        if self._entries is None:
            try:
                with open(self._path, encoding="utf-8") as f:
                    saved = json.load(f)
            except (OSError, ValueError):
                saved = {}
            self._entries = saved if isinstance(saved, dict) else {}
        return self._entries

    def get(self, key):
        return dict(self._load().get(key) or {})

    def put(self, key, values):
        entries = self._load()
        entries.pop(key, None)
        if values:
            entries[key] = values  # most recent last
        size = self._size if self._size is not None else int(
            get_global_prefs().get("docStateMRUSize", 300) or 300)
        while len(entries) > size:
            del entries[next(iter(entries))]
        os.makedirs(os.path.dirname(self._path), exist_ok=True)
        with open(self._path, "w", encoding="utf-8") as f:
            json.dump(entries, f, indent=1, sort_keys=False)

    def prefs_for(self, key, parent_prefs=None):
        """A file's PrefSet: its saved values, saved again on change."""
        prefs = PrefSet(parent_prefs if parent_prefs is not None else get_global_prefs())
        prefs._values.update(self.get(key) if key else {})
        prefs.store_key = key
        prefs.changed.connect(lambda name, p=prefs: self._changed(p, name))
        return prefs

    def _changed(self, prefs, name):
        key = getattr(prefs, "store_key", None)
        if key and (prefs.has_local(name) or name in self.get(key)):
            self.put(key, prefs.as_dict())

    def rekey(self, prefs, key):
        """Save As: the prefs move to the new path."""
        prefs.store_key = key
        if key:
            self.put(key, prefs.as_dict())


_doc_store = None


def get_document_store():
    global _doc_store
    if _doc_store is None:
        _doc_store = DocumentPrefStore()
    return _doc_store

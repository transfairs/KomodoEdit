"""Keybinding schemes: koKeybindingSchemeService (the .kkf files) and the
part of ko.keybindings.Manager the Key Bindings panel and the menus use.

A scheme is a list of `binding <command> <key> [<key> ...]` lines; a key
is a .kkf key label ("Ctrl+Shift+F", "Page_Down"), several of them form
a chord ("Ctrl+K Ctrl+J", shown as "Ctrl+K, Ctrl+J"). Komodo's schemes
(skin/komodo12/schemes, -win and -mac, preprocessed from Komodo's
src/schemes by tools/build_keybinding_schemes.py) are read-only; the user's live in
<config dir>/schemes and win over a system scheme of the same name.
"""
import json
import os
import re
import sys

from qtedit import menus

PREF = "keybinding-scheme"
VERSION = 51  # currentKeybindingVersionNumber
# Komodo's schemes as its build preprocessed them for each platform: on
# macOS the Mac variants (Command is "Meta"), Ctrl+Alt+U only on Linux, ...
_SKIN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skin", "komodo12")
SYSTEM_SCHEME_DIRS = {"linux": os.path.join(_SKIN_DIR, "schemes"),
                      "win": os.path.join(_SKIN_DIR, "schemes-win"),
                      "darwin": os.path.join(_SKIN_DIR, "schemes-mac")}
SYSTEM_SCHEME_DIR = SYSTEM_SCHEME_DIRS["win" if sys.platform.startswith("win")
                                       else "darwin" if sys.platform == "darwin" else "linux"]
HIDDEN_SCHEMES = {"_vi"}  # merged into others for Vi emulation, never chosen
NAME_RE = re.compile(r"^[\w\d ]*$")  # pref-keys.js newConfiguration

# Called with the scheme name after a scheme file was saved.
listeners = []


def user_scheme_dir():
    from qtedit.prefs import _prefs_file_path
    return os.path.join(os.path.dirname(_prefs_file_path()), "schemes")


def _scheme_files():
    """{name: (path, writeable)}: system schemes, then the user's."""
    from qtedit import addons
    found = {}
    package_dirs = [(d, False) for d in addons.manager().scheme_dirs("keybinding_schemes")]
    for directory, writeable in ((SYSTEM_SCHEME_DIR, False), *package_dirs, (user_scheme_dir(), True)):
        if not os.path.isdir(directory):
            continue
        for filename in os.listdir(directory):
            name, ext = os.path.splitext(filename)
            if ext == ".kkf":
                found[name] = (os.path.join(directory, filename), writeable)
    return found


def scheme_names():
    """getSchemeNames, without the hidden ones (updateConfigMenu)."""
    return sorted(n for n in _scheme_files() if n not in HIDDEN_SCHEMES)


def is_writeable(name):
    entry = _scheme_files().get(name)
    return bool(entry and entry[1])


def read_scheme(name):
    """The scheme's text; an unknown name falls back to Default
    (SchemeServiceBase.getScheme)."""
    files = _scheme_files()
    path = (files.get(name) or files.get("Default") or (None,))[0]
    if path is None:
        return ""
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def label_of(sequence):
    """keysequence2keylabel: ["Ctrl+K", "Ctrl+J"] -> "Ctrl+K, Ctrl+J"."""
    return ", ".join(sequence)


def sequence_of(label):
    """keylabel2keysequence: both "Ctrl+K, Ctrl+J" and "Ctrl+K Ctrl+J"."""
    return label.replace(", ", " ").split()


def to_qt(label):
    return menus.kkf_to_sequence(" ".join(sequence_of(label)))


class Bindings:
    """Manager's command2key and keyTree for one scheme. The tree is kept
    flat: {key sequence tuple: command}; as in Komodo a binding replaces
    every binding it collides with in the tree (the same keys, a prefix of
    them, or keys they are a prefix of), while the overridden command keeps
    the label in command2key, which is what saving writes."""

    def __init__(self, text=""):
        self.command2key = {}
        self.tree = {}
        self.parse(text)

    def parse(self, text):
        """parseConfiguration (binding lines; parambindings belong to
        toolbox items, which qtedit doesn't bind)."""
        for line in text.splitlines():
            if re.match(r"^\s*(#.*)?$", line):
                continue
            parts = line.split()
            if parts[0] == "binding" and len(parts) >= 3:
                self.assign(parts[1], parts[2:])

    def assign(self, command, sequence):
        """assignKey: the new label goes first."""
        sequence = tuple(sequence)
        for used in self._colliding(sequence):
            del self.tree[used]
        self.tree[sequence] = command
        self.command2key[command] = [label_of(sequence)] + self.command2key.get(command, [])

    def _colliding(self, sequence):
        n = len(sequence)
        return [seq for seq in self.tree if seq[:n] == sequence[:len(seq)]]

    def used_by(self, sequence):
        """usedBy: [(command, label)] a sequence would intercept, in tree
        order."""
        return [(self.tree[seq], label_of(seq)) for seq in self._colliding(tuple(sequence))]

    def keys(self, command):
        """command2keysequences."""
        return list(self.command2key.get(command, []))

    def active_keys(self, command):
        """The command's labels still in the tree: what triggers it."""
        return [label for label in self.command2key.get(command, [])
                if self.tree.get(tuple(sequence_of(label))) == command]

    def clear_sequence(self, command, label):
        """clearSequence (without restoring the scheme's binding: the
        panel edits the scheme itself)."""
        sequence = tuple(sequence_of(label))
        if self.tree.get(sequence) != command:
            return
        del self.tree[sequence]
        labels = self.command2key.get(command, [])
        if label in labels:
            labels.remove(label)

    def clear_binding(self, command):
        for label in self.keys(command):
            self.clear_sequence(command, label)

    def clear_used_bys(self, command, sequence):
        """clearUsedBys: other commands lose what the sequence collides with."""
        for other, label in self.used_by(sequence):
            if other != command:
                self.clear_sequence(other, label)

    def serialize(self):
        """saveCurrentConfiguration."""
        lines = [f"version {VERSION}"]
        for command, labels in self.command2key.items():
            for label in labels:
                lines.append(f"binding {command} {' '.join(sequence_of(label))}")
        return "\n".join(lines)

    def copy(self):
        clone = Bindings()
        clone.command2key = {c: list(labels) for c, labels in self.command2key.items()}
        clone.tree = dict(self.tree)
        return clone


def load(name):
    bindings = Bindings(read_scheme(name))
    _apply_addon_keys(bindings)
    return bindings


# Add-on commands' default keys (ko/keybindings register): {command:
# ([labels], force)}. A scheme that binds the command keeps its own keys;
# otherwise the defaults apply where nothing else uses them, or anyway
# with force.
_addon_keys = {}
# Add-on commands' descriptions (ko/commands register's label).
_addon_descriptions = {}


def _apply_addon_keys(bindings):
    for command, (labels, force) in _addon_keys.items():
        if bindings.command2key.get(command):
            continue
        for label in reversed(labels):
            sequence = sequence_of(label)
            if force or not bindings.used_by(sequence):
                bindings.assign(command, sequence)


def set_addon_keys(command, labels, force=False):
    if labels:
        _addon_keys[command] = (list(labels), force)
    else:
        _addon_keys.pop(command, None)
    clear_cache()
    for listener in list(listeners):
        listener(None)


def register_description(command, desc):
    _addon_descriptions[command] = desc


def unregister_description(command):
    _addon_descriptions.pop(command, None)


def clear_cache():
    _cache.clear()


def save_scheme(name, text):
    """Scheme.save: into the user's directory."""
    directory = user_scheme_dir()
    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(directory, name + ".kkf"), "w", encoding="utf-8") as f:
        f.write(text)
    _cache.clear()
    for listener in list(listeners):
        listener(name)


def delete_scheme(name):
    """Scheme.remove: only the user's own."""
    entry = _scheme_files().get(name)
    if entry and entry[1]:
        os.remove(entry[0])
        _cache.clear()


_cache = {}


def current(prefs=None):
    """The Bindings of the keybinding-scheme pref's scheme."""
    if prefs is None:
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
    name = prefs.get(PREF, "Default")
    if name not in _cache:
        _cache.clear()
        _cache[name] = load(name)
    return _cache[name]


def descriptions():
    """{command id: desc} of Komodo's commands and broadcasters
    (parseGlobalData), from the menu snapshot."""
    global _descriptions
    if _descriptions is None:
        with open(menus.MENUS_PATH, encoding="utf-8") as f:
            _descriptions = json.load(f).get("commands", {})
    if _addon_descriptions:
        return {**_descriptions, **_addon_descriptions}
    return _descriptions


_descriptions = None


def command_items():
    """Manager.commanditems: (desc, command) sorted by desc."""
    return sorted((desc, command) for command, desc in descriptions().items())


def describe(command, label=None):
    """commandId2desc: "Desc [label]", the id when it has no desc."""
    desc = descriptions().get(command) or command
    return f"{desc} [{label}]" if label else desc


def key_table_html(scheme_name, bindings):
    """Manager.makeCurrentKeyBindingTable: the scheme's bound commands
    by category ("Editor: Go to End of word" is category Editor), each
    with its keys, as the page Help > List Key Bindings shows."""
    import html
    title = f"Komodo Keybindings [{scheme_name}]"
    parts = [f"<html><head><title>{html.escape(title)}</title>"
             "<style>body { font-family: Verdana, Arial, Helvetica, sans-serif; font-size: 90%; }"
             "</style></head><body>", f"<h2>{html.escape(title)}</h2>"]
    last_category = None
    row = 0
    for desc, command in command_items():
        keys = bindings.command2key.get(command)
        if not keys:
            continue
        category, _sep, rest = desc.partition(": ")
        if not _sep:
            category, rest = "", desc
        if category != last_category:
            if last_category is not None:
                parts.append("</table>")
            parts.append(f"<h2>{html.escape(category)}</h2><table width=\"100%\">")
            last_category = category
            row = 0
        parts.append("<tr>" if row % 2 else '<tr bgcolor="#eeeeee">')
        row += 1
        parts.append(f'<td width="50%"><p>{html.escape(rest)}</p></td><td width="50%"><table>')
        parts.extend(f"<tr><td><p>{html.escape(key)}</p></td></tr>" for key in keys)
        parts.append("</table></td></tr>")
    if last_category is not None:
        parts.append("</table>")
    parts.append("</body></html>")
    return "".join(parts)


def valid_new_name(name, names):
    """None if fine, else newConfiguration's complaint."""
    if name in names:
        return f"The scheme name '{name}' is already used.  Please choose another."
    if not NAME_RE.match(name):
        return ("Scheme names must contain alphanumeric characters, spaces or underscores only.  "
                "Please choose another name.")
    return None

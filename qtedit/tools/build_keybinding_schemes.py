"""Preprocess Komodo's keybinding schemes (src/schemes/*.p.kkf) for each
platform, as src/schemes/Conscript did, into qtedit's
skin/komodo12/schemes (Linux), schemes-win and schemes-mac:

    python tools/build_keybinding_schemes.py

The .p.kkf files know "# #if PLATFORM == ...", "# #else", "# #endif" and
"# #include"; like Komodo's preprocessor this blanks the directive lines
and those left out, so line numbers stay. On macOS the "-mac" variants
replace the others (Mac.p.kkf becomes Default, Default.p.kkf Windows).

Bindings of Komodo IDE's commands that Komodo Edit's schemes don't have
(IDE_BINDINGS, from Komodo IDE's own .p.kkf) go at the end of a scheme,
so the lines before keep their numbers.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from qtedit.keybindings import SYSTEM_SCHEME_DIRS  # noqa: E402
from qtedit.paths import KOMODO_ROOT  # noqa: E402

SOURCE_DIR = os.path.join(KOMODO_ROOT, "src", "schemes")

# Conscript: (source, installed name), in its order (Vi includes Default
# and _vi, so they come first).
_COMMON_FIRST = [("Emacs.p.kkf", "Emacs.kkf")]
_COMMON_LAST = [("_vi.p.kkf", "_vi.kkf"), ("Vi.p.kkf", "Vi.kkf")]
FILES = {
    "darwin": [("Default.p.kkf", "Windows.kkf"), ("IntelliJ-mac.p.kkf", "IntelliJ.kkf"),
               ("Sublime-mac.p.kkf", "Sublime.kkf"), ("Atom-mac.p.kkf", "Atom.kkf"), ("Mac.p.kkf", "Default.kkf"),
               ("Eclipse-mac.p.kkf", "Eclipse.kkf"), ("VSCode-mac.p.kkf", "VSCode.kkf"),
               ("Legacy-mac.p.kkf", "Legacy.kkf")],
    "other": [("Default.p.kkf", "Default.kkf"), ("IntelliJ.p.kkf", "IntelliJ.kkf"), ("Sublime.p.kkf", "Sublime.kkf"),
              ("Atom.p.kkf", "Atom.kkf"), ("Eclipse.p.kkf", "Eclipse.kkf"), ("VSCode.p.kkf", "VSCode.kkf"),
              ("Legacy.p.kkf", "Legacy.kkf")],
}
# Komodo IDE's bindings for the IDE features qtedit has, by source; its
# source code control ones (scc_ui) with cmd_SCCadd_File_File and
# cmd_SCCremove_File_File, which Default.p.kkf and VSCode.p.kkf named, as
# the commands that exist.
_SCC = {
    "Emacs.p.kkf": [
        "binding cmd_SCCedit Ctrl+C E",
        "binding cmd_SCCremove_File Ctrl+C O",
        "binding cmd_SCCdiff Ctrl+C D",
        "binding cmd_SCChistory Ctrl+C H",
        "binding cmd_SCCrevert Ctrl+C V",
        "binding cmd_SCCupdate Ctrl+C U",
        "binding cmd_SCCadd_File Ctrl+C A",
        "binding cmd_SCCcommit Ctrl+C C",
        "binding cmd_SCCcheckout Ctrl+C K",
    ],
    "Default.p.kkf": [
        "binding cmd_SCCedit Ctrl+K E",
        "binding cmd_SCCremove_File Ctrl+K O",
        "binding cmd_SCCdiff Ctrl+K D",
        "binding cmd_SCChistory Ctrl+K H",
        "binding cmd_SCCrevert Ctrl+K V",
        "binding cmd_SCCupdate Ctrl+K U",
        "binding cmd_SCCadd_File Ctrl+K A",
        "binding cmd_SCCcommit Ctrl+K C",
        "binding cmd_SCCcheckout Ctrl+K K",
    ],
    "IntelliJ.p.kkf": [
        "binding cmd_SCCedit Ctrl+K E",
        "binding cmd_SCCremove_File Ctrl+K O",
        "binding cmd_SCCdiff Ctrl+K D",
        "binding cmd_SCCrevert Ctrl+K V",
        "binding cmd_SCCadd_File Ctrl+K A",
        "binding cmd_SCCcommit Ctrl+K C",
        "binding cmd_SCCcheckout Ctrl+K K",
        "binding cmd_SCChistory Alt+Shift+C",
        "binding cmd_SCCupdate Ctrl+T",
    ],
    "Atom.p.kkf": [
        "binding cmd_SCCedit Ctrl+K E",
        "binding cmd_SCCremove_File Ctrl+K O",
        "binding cmd_SCCdiff Ctrl+K D",
        "binding cmd_SCCrevert Ctrl+K V",
        "binding cmd_SCCupdate Ctrl+K U",
        "binding cmd_SCCadd_File Ctrl+K A",
        "binding cmd_SCCcommit Ctrl+K C",
        "binding cmd_SCCcheckout Ctrl+K K",
        "binding cmd_SCChistory Ctrl+K H",
        "binding cmd_SCCcheckout Ctrl+Alt+Z",
    ],
    "Eclipse.p.kkf": [
        "binding cmd_SCCedit Ctrl+K E",
        "binding cmd_SCCremove_File Ctrl+K O",
        "binding cmd_SCCdiff Ctrl+K D",
        "binding cmd_SCChistory Ctrl+K H",
        "binding cmd_SCCrevert Ctrl+K V",
        "binding cmd_SCCupdate Ctrl+K U",
        "binding cmd_SCCadd_File Ctrl+K A",
        "binding cmd_SCCcommit Ctrl+K C",
        "binding cmd_SCCcheckout Ctrl+K K",
    ],
    "VSCode.p.kkf": [
        "binding cmd_SCCedit Ctrl+K E",
        "binding cmd_SCCdiff Ctrl+K D",
        "binding cmd_SCChistory Ctrl+K H",
        "binding cmd_SCCrevert Ctrl+K V",
        "binding cmd_SCCupdate Ctrl+K U",
        "binding cmd_SCCadd_File Ctrl+K A",
        "binding cmd_SCCcommit Ctrl+K C",
        "binding cmd_SCCcheckout Ctrl+K K",
    ],
    "Legacy.p.kkf": [
        "binding cmd_SCCedit Ctrl+K E",
        "binding cmd_SCCremove_File Ctrl+K O",
        "binding cmd_SCCdiff Ctrl+K D",
        "binding cmd_SCChistory Ctrl+K H",
        "binding cmd_SCCrevert Ctrl+K V",
        "binding cmd_SCCupdate Ctrl+K U",
        "binding cmd_SCCadd_File Ctrl+K A",
        "binding cmd_SCCcommit Ctrl+K C",
        "binding cmd_SCCcheckout Ctrl+K K",
    ],
    "Mac.p.kkf": [
        "binding cmd_SCCedit Ctrl+K E",
        "binding cmd_SCCremove_File Ctrl+K O",
        "binding cmd_SCCdiff Ctrl+K D",
        "binding cmd_SCChistory Ctrl+K H",
        "binding cmd_SCCrevert Ctrl+K V",
        "binding cmd_SCCupdate Ctrl+K U",
        "binding cmd_SCCadd_File Ctrl+K A",
        "binding cmd_SCCcommit Ctrl+K C",
        "binding cmd_SCCcheckout Ctrl+K K",
    ],
    "IntelliJ-mac.p.kkf": [
        "binding cmd_SCCadd_File Ctrl+K A",
        "binding cmd_SCCcommit Ctrl+K C",
        "binding cmd_SCCdiff Ctrl+K D",
        "binding cmd_SCCedit Ctrl+K E",
        "binding cmd_SCCremove_File Ctrl+K O",
        "binding cmd_SCCrevert Ctrl+K V",
        "binding cmd_SCCcheckout Ctrl+K K",
        "binding cmd_SCChistory Alt+Shift+C",
        "binding cmd_SCCupdate Meta+T",
    ],
    "Atom-mac.p.kkf": [
        "binding cmd_SCCadd_File Ctrl+K A",
        "binding cmd_SCCcommit Ctrl+K C",
        "binding cmd_SCCdiff Ctrl+K D",
        "binding cmd_SCChistory Ctrl+K H",
        "binding cmd_SCCedit Ctrl+K E",
        "binding cmd_SCCremove_File Ctrl+K O",
        "binding cmd_SCCrevert Ctrl+K V",
        "binding cmd_SCCupdate Ctrl+K U",
        "binding cmd_SCCcheckout Ctrl+K K",
    ],
    "Eclipse-mac.p.kkf": [
        "binding cmd_SCCadd_File Ctrl+K A",
        "binding cmd_SCCcommit Ctrl+K C",
        "binding cmd_SCCdiff Ctrl+K D",
        "binding cmd_SCChistory Ctrl+K H",
        "binding cmd_SCCedit Ctrl+K E",
        "binding cmd_SCCremove_File Ctrl+K O",
        "binding cmd_SCCrevert Ctrl+K V",
        "binding cmd_SCCupdate Ctrl+K U",
        "binding cmd_SCCcheckout Ctrl+K K",
        "binding cmd_SCCcommit Alt+Meta+3",
    ],
    "VSCode-mac.p.kkf": [
        "binding cmd_SCCedit Ctrl+K E",
        "binding cmd_SCCremove_File Ctrl+K O",
        "binding cmd_SCCdiff Ctrl+K D",
        "binding cmd_SCChistory Ctrl+K H",
        "binding cmd_SCCrevert Ctrl+K V",
        "binding cmd_SCCupdate Ctrl+K U",
        "binding cmd_SCCadd_File Ctrl+K A",
        "binding cmd_SCCcommit Ctrl+K C",
        "binding cmd_SCCcheckout Ctrl+K K",
    ],
    "Legacy-mac.p.kkf": [
        "binding cmd_SCCadd_File Ctrl+K A",
        "binding cmd_SCCcommit Ctrl+K C",
        "binding cmd_SCCdiff Ctrl+K D",
        "binding cmd_SCChistory Ctrl+K H",
        "binding cmd_SCCedit Ctrl+K E",
        "binding cmd_SCCremove_File Ctrl+K O",
        "binding cmd_SCCrevert Ctrl+K V",
        "binding cmd_SCCupdate Ctrl+K U",
        "binding cmd_SCCcheckout Ctrl+K K",
    ],
    "_vi.p.kkf": [
        "binding cmd_SCCedit Ctrl+K e",
        "binding cmd_SCCremove_File Ctrl+K o",
        "binding cmd_SCCdiff Ctrl+K d",
        "binding cmd_SCChistory Ctrl+K h",
        "binding cmd_SCCrevert Ctrl+K v",
        "binding cmd_SCCupdate Ctrl+K u",
        "binding cmd_SCCadd_File Ctrl+K a",
        "binding cmd_SCCcommit Ctrl+K c",
        "binding cmd_SCCcheckout Ctrl+K k",
    ],
}
IDE_BINDINGS = {name: list(_SCC.get(name, [])) for name in _SCC}
IDE_BINDINGS["Default.p.kkf"].insert(0, "binding cmd_historicPaste Ctrl+Shift+V")
IDE_BINDINGS["Mac.p.kkf"].insert(0, "binding cmd_historicPaste Meta+Shift+V")
# Komodo IDE's project wizard took cmd_newProject's keys (a later binding
# replaces the one it collides with).
for _name, _keys in (("Default.p.kkf", "Ctrl+Alt+N"), ("VSCode.p.kkf", "Ctrl+Alt+N"), ("Mac.p.kkf", "Meta+Ctrl+N"),
                     ("VSCode-mac.p.kkf", "Meta+Ctrl+N"), ("Atom-mac.p.kkf", "Meta+Shift+N"),
                     ("Eclipse-mac.p.kkf", "Meta+Shift+N"), ("IntelliJ-mac.p.kkf", "Meta+Shift+N"),
                     ("Legacy-mac.p.kkf", "Meta+Shift+N"), ("Sublime-mac.p.kkf", "Meta+Shift+N")):
    IDE_BINDINGS.setdefault(_name, []).append("binding cmd_openProjectwizard " + _keys)
# Komodo's PLATFORM values
PLATFORMS = {"linux": "linux", "win": "win", "darwin": "darwin"}

_IF = re.compile(r'^# #if PLATFORM == "(\w+)"\s*$')
_INCLUDE = re.compile(r'^# #include "([^"]+)"\s*$')


def preprocess(text, platform, included):
    """`text` with its directives resolved for `platform`; `included` maps
    an installed name ("Default.kkf") to its preprocessed text."""
    out = []
    stack = []  # per open #if: whether its current branch is taken
    for line in text.splitlines(keepends=True):
        bare = line.rstrip("\r\n")
        m = _IF.match(bare)
        if m:
            stack.append(m.group(1) == platform)
            out.append("\n")
            continue
        if bare.startswith("# #else"):
            stack[-1] = not stack[-1]
            out.append("\n")
            continue
        if bare.startswith("# #endif"):
            stack.pop()
            out.append("\n")
            continue
        if not all(stack):
            out.append("\n")
            continue
        m = _INCLUDE.match(bare)
        if m:
            # Komodo's preprocessor ends an included file with a blank line
            out.append(included[m.group(1)] + "\n")
            continue
        out.append(line)
    if stack:
        raise ValueError("unbalanced #if")
    return "".join(out)


def build_platform(platform, dest, source_dir=SOURCE_DIR):
    """The installed schemes for `platform` ("linux", "win", "darwin") in
    `dest`; returns {installed name: text}."""
    files = _COMMON_FIRST + FILES["darwin" if platform == "darwin" else "other"] + _COMMON_LAST
    done = {}
    for source, name in files:
        with open(os.path.join(source_dir, source), encoding="utf-8", newline="") as f:
            text = preprocess(f.read(), PLATFORMS[platform], done)
        if source in IDE_BINDINGS:
            text += "# Komodo IDE\n" + "".join(line + "\n" for line in IDE_BINDINGS[source])
        done[name] = text
    os.makedirs(dest, exist_ok=True)
    for name, text in done.items():
        with open(os.path.join(dest, name), "w", encoding="utf-8", newline="") as f:
            f.write(text)
    return done


def main(argv):
    for platform, dest in SYSTEM_SCHEME_DIRS.items():
        build_platform(platform, dest)
        print(dest)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

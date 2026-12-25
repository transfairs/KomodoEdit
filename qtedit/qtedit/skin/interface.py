"""Interface and widget color schemes (pref-ui's interface-scheme,
widget-scheme, link-schemes, interface-font-defer, interface-font,
interface-font-size), as ko/colorscheme applyInterface does it.

Komodo writes the schemes' interface colors to the profile's colors.less
and recompiles its LESS skin. qtedit does the same with Komodo's own
less.js under Node (lessc/compile.js) and keeps the result in its cache;
for the Default scheme that output is byte for byte the komodo12
snapshot, which is used as is. Without Node, or if compiling fails, the
snapshot stays (with a log message).
"""
import hashlib
import logging
import os
import shutil
import subprocess
import tempfile

from qtedit import paths, schemes, shell
from qtedit.skin import css

log = logging.getLogger("qtedit.skin.interface")

INTERFACE_PREF = "interface-scheme"
WIDGET_PREF = "widget-scheme"
LINK_PREF = "link-schemes"
FONT_DEFER_PREF = "interface-font-defer"
FONT_PREF = "interface-font"
FONT_SIZE_PREF = "interface-font-size"
PREFS = (INTERFACE_PREF, WIDGET_PREF, LINK_PREF, FONT_DEFER_PREF, FONT_PREF, FONT_SIZE_PREF)

# colorscheme.js interfaceMapping and interfaceMappingWidgets: LESS
# variable -> (InterfaceStyles entry, key).
INTERFACE_MAPPING = (
    ("font", "window", "face"), ("size", "window", "size"),
    ("background", "window", "back"), ("foreground", "window", "fore"),
    ("contrast", "contrast", "back"), ("border", "border", "back"),
    ("selected", "selected", "back"), ("selected-foreground", "selected", "fore"),
    ("button", "button", "back"), ("button-foreground", "button", "fore"),
    ("icons", "icons", "fore"), ("textbox", "textbox", "back"),
    ("textbox-foreground", "textbox", "fore"), ("caption", "caption", "fore"),
    ("special", "special", "back"), ("secondary-special", "secondary special", "fore"),
    ("foreground-special", "special", "fore"), ("contrast-special", "special contrast", "back"),
    ("textbox-special", "textbox special", "back"),
    ("textbox-foreground-special", "textbox special", "fore"),
    ("icons-special", "icons special", "fore"),
    ("scc-ok", "scc ok", "fore"), ("scc-new", "scc new", "fore"),
    ("scc-modified", "scc modified", "fore"), ("scc-deleted", "scc deleted", "fore"),
    ("scc-sync", "scc sync", "fore"), ("scc-conflict", "scc conflict", "fore"),
    ("state-error", "state error", "back"), ("state-warning", "state warning", "back"),
    ("state-info", "state info", "back"), ("state-ok", "state ok", "back"),
    ("state-foreground", "state foreground", "fore"),
    ("window-button-close", "window button close", "back"),
    ("window-button-maximize", "window button maximize", "back"),
    ("window-button-minimize", "window button minimize", "back"),
)
WIDGET_MAPPING = (
    ("widget", "widget", "back"), ("foreground-widget", "widget", "fore"),
    ("contrast-widget", "contrast widget", "back"), ("special-widget", "special widget", "back"),
    ("special-foreground-widget", "special widget", "fore"),
    ("textbox-widget", "textbox widget", "back"),
    ("textbox-foreground-widget", "textbox widget", "fore"),
    ("icons-widget", "icons widget", "fore"),
)
# The skin files qtedit reads (css.komodo_stylesheet), href -> file.
COMPILED = (
    ("chrome://komodo/skin/global/global.less", "global.css"),
    ("chrome://komodo/skin/global/scrollbars.less", "scrollbars.css"),
    ("chrome://breadcrumbs/skin/breadcrumbs.less", "breadcrumbs.css"),
    ("chrome://komodo/skin/dialogs/find2.less", "find2.css"),
)
COMPILER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lessc", "compile.js")
DEFAULT_FONT = '"Lucida Grande", "Segoe UI", "Droid Sans", "Open Sans", sans-serif'
GENERIC_FAMILIES = ("serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui")


def interface_style(scheme, style, key):
    """koScintillaScheme.getInterfaceStyle: colors as CSS, a face as the
    first installed family."""
    value = (scheme.interface.get(style) or {}).get(key) if scheme is not None else None
    if value in (None, ""):
        return ""
    if key in ("fore", "back"):
        return schemes.to_css(value)
    if key == "face":
        from qtedit.editor import effective_font
        return effective_font(value)
    return str(value)


def _scheme(prefs, pref):
    """The scheme a pref names, Default for a missing one."""
    return schemes.load(prefs.get(pref) or "Default") or schemes.load("Default")


def colors_less(prefs):
    """colorscheme.js _applyInterface: the profile's colors.less."""
    defer = prefs.get(FONT_DEFER_PREF, True)
    lines = []

    def apply(scheme, mapping):
        for name, style, key in mapping:
            if not defer and name == "font":
                lines.append(f"@{name}: {prefs.get(FONT_PREF) or DEFAULT_FONT};")
                continue
            if not defer and name == "size":
                lines.append(f"@{name}: {prefs.get(FONT_SIZE_PREF, '1rem')};")
                continue
            value = interface_style(scheme, style, key)
            if value:
                lines.append(f"@{name}: {value};")
    apply(_scheme(prefs, INTERFACE_PREF), INTERFACE_MAPPING)
    apply(_scheme(prefs, WIDGET_PREF), WIDGET_MAPPING)
    return "".join(line + "\n" for line in lines)


def _colors_only(text):
    """The font and size don't reach the compiled rules qtedit reads
    (only normalize.less's root font, which follows the app font here)."""
    return [line for line in text.splitlines() if not line.startswith(("@font:", "@size:"))]


def _snapshot_colors():
    with open(os.path.join(css.SNAPSHOT_DIR, "colors.less"), encoding="utf-8") as f:
        return f.read()


def cache_dir():
    from PySide6.QtCore import QStandardPaths
    from qtedit import userdata
    base = userdata.location(QStandardPaths.StandardLocation.CacheLocation)
    return os.path.join(base or tempfile.gettempdir(), "skin")


def node_executable(prefs):
    from qtedit import linters
    return linters._executable(prefs, "nodejsDefaultInterpreter", "node", "nodejs")


def compile_skin(colors, node, root=None, target=None):
    """The compiled skin for `colors` (a colors.less text): a directory
    with colors.less and the COMPILED files, built once and then reused,
    or None if it can't be built."""
    root = root or paths.KOMODO_ROOT
    digest = hashlib.sha1()
    digest.update(colors.encode("utf-8"))
    for path in (COMPILER, os.path.join(os.path.dirname(COMPILER), "less.js")):
        with open(path, "rb") as f:
            digest.update(f.read())
    target = target or os.path.join(cache_dir(), digest.hexdigest()[:16])
    if all(os.path.isfile(os.path.join(target, name)) for _href, name in COMPILED):
        return target
    if not node:
        log.warning("no Node.js to compile the interface scheme with; using Komodo's Default colors")
        return None
    os.makedirs(os.path.dirname(target), exist_ok=True)
    work = tempfile.mkdtemp(prefix=".build-", dir=os.path.dirname(target))
    try:
        with open(os.path.join(work, "colors.less"), "w", encoding="utf-8") as f:
            f.write(colors)
        proc = subprocess.run([node, COMPILER, root, work, work] + [f"{h}={n}" for h, n in COMPILED],
                              capture_output=True, text=True, timeout=120,
                              creationflags=shell.NO_WINDOW)
        if proc.returncode or not all(os.path.isfile(os.path.join(work, n)) for _h, n in COMPILED):
            log.warning("compiling the interface scheme failed: %s", proc.stderr.strip())
            return None
        try:
            os.replace(work, target)
        except OSError:  # built meanwhile by another qtedit
            pass
        return target
    except (OSError, subprocess.SubprocessError) as ex:
        log.warning("could not compile the interface scheme: %s", ex)
        return None
    finally:
        shutil.rmtree(work, ignore_errors=True)


def skin_dir(prefs):
    """Where the skin for the prefs' schemes is: the snapshot when its
    colors are the Default ones, else the compiled cache."""
    colors = colors_less(prefs)
    if _colors_only(colors) == _colors_only(_snapshot_colors()):
        return css.SNAPSHOT_DIR
    return compile_skin(colors, node_executable(prefs)) or css.SNAPSHOT_DIR


def activate(prefs):
    """Point css.py at the skin of the prefs' schemes. Returns the
    directory."""
    directory = skin_dir(prefs)
    css.set_skin_dir(directory)
    return directory


def font_settings(prefs, desktop_family, desktop_px):
    """The interface font: (family or None for the desktop's, pixel size).
    With interface-font-defer the interface scheme's window face and size
    decide, else the interface-font prefs; a generic family keeps the
    desktop's, sizes are rem (the desktop font) or pixels."""
    from qtedit.editor import effective_font
    if prefs.get(FONT_DEFER_PREF, True):
        scheme = _scheme(prefs, INTERFACE_PREF)
        family = interface_style(scheme, "window", "face")
        size = interface_style(scheme, "window", "size")
    else:
        family = effective_font(prefs.get(FONT_PREF) or DEFAULT_FONT)
        size = prefs.get(FONT_SIZE_PREF, "1rem")
    if not family or family.lower() in GENERIC_FAMILIES:
        family = None
    return family, _size_px(size, desktop_px)


def _size_px(size, rem_px):
    size = str(size or "").strip()
    try:
        if size.endswith("rem"):
            return max(1.0, float(size[:-3]) * rem_px)
        if size.endswith("px"):
            return max(1.0, float(size[:-2]))
        if size:
            return max(1.0, float(size))
    except ValueError:
        pass
    return rem_px


def refresh(app, prefs):
    """colorscheme.js applyInterface and applyWidgets: the skin and the
    interface font for the prefs, applied to the running app. Parts that
    read the colors once when they were made keep them until a restart."""
    from qtedit.skin import qss
    activate(prefs)
    qss.apply(app, prefs)


def watch(app, prefs):
    """Refresh the app once after a change to the interface prefs (a
    saved preferences dialog changes several at once)."""
    from PySide6.QtCore import QTimer
    pending = []

    def run():
        pending.clear()
        refresh(app, prefs)

    def changed(name):
        if name in PREFS and not pending:
            pending.append(True)
            QTimer.singleShot(0, run)
    prefs.changed.connect(changed)

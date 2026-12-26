"""Komodo IDE's Run In-line (modules/runinline): the current file, the
unsaved buffer or the selection run under its language's interpreter,
the output shown in a floating panel over the editor (ko/shell's
"hud"). cmd_runInLine, and the side toolbar's "Run File/Selection
In-line" button.

The interpreter comes from the language's preferences (or the PATH),
its arguments and the script's arguments from the file's Debugging
Options, as koInvocation.getExecutable(true) gave them.

Komodo bugs not copied:
- a selection or unsaved buffer ran as "ko-runinline.buffer", without
  the extension some interpreters (Node.js, PHP's CLI) look at, in the
  system temp directory shared by every Komodo; each run gets its own
  file named like the original and the file goes after the run;
- the selection run in the directory of its temp file instead of the
  file's own.
"""

import os
import shutil
import tempfile

from qtedit.hud import OutputHud

COMMAND = "cmd_runInLine"
LABEL = "Run File/Selection In-line"
BUTTON_ID = "dynamic-button-run-file-selection-in-line"
DESCRIPTIONS = {COMMAND: "Editor: Run File/Selection In-line"}
NO_FILE = "Cannot run code without a file open."
NOT_SUPPORTED = "Cannot run code for this type of file, please select a supported language."
NO_TEMP = "Could not write to temp file, is your disk full?"

# The koInvocation types Komodo had (language -> interpolate's interpreter
# code), and the file extension a buffer gets.
LANGUAGES = {
    "Python": ("python", ".py"),
    "Python3": ("python3", ".py"),
    "Perl": ("perl", ".pl"),
    "PHP": ("php", ".php"),
    "Tcl": ("tclsh", ".tcl"),
    "Ruby": ("ruby", ".rb"),
    "Node.js": ("nodejs", ".js"),
}
OPTIONS_PREF = "debuggerOptions"  # the file's Debugging Options (debugger/controller.py)


def language_of(editor):
    """The view's language, JavaScript running under Node.js."""
    name = editor.language_name() if hasattr(editor, "language_name") else ""
    return "Node.js" if name == "JavaScript" else name


def is_enabled(editor):
    """isEnabled: a supported language in the current view."""
    return editor is not None and language_of(editor) in LANGUAGES


def interpreter(language, prefs):
    from qtedit.interpolate import InterpolationError, interpreter as find
    try:
        return find(LANGUAGES[language][0], prefs)
    except InterpolationError:
        return None


def _file_options(editor, path):
    """interpreter, interpreter arguments and script arguments of the
    file's Debugging Options (only for the file itself)."""
    saved = editor.prefs.get(OPTIONS_PREF) if getattr(editor, "prefs", None) is not None else None
    options = dict(saved) if isinstance(saved, dict) else {}
    script = options.get("script")
    if script and os.path.abspath(os.path.expanduser(script)) != os.path.abspath(path):
        options = {}  # the options run another script
    env = {k: str(v) for k, v in (options.get("env") or {}).items()}
    return (options.get("interpreter") or None, list(options.get("interpreter_args") or []),
            list(options.get("args") or []), env)


def plan(editor, prefs):
    """What a run does: (program, argv, cwd, description, temp dir, env) or
    raises ValueError with the message to show."""
    if editor is None:
        raise ValueError(NO_FILE)
    language = language_of(editor)
    if language not in LANGUAGES:
        raise ValueError(NOT_SUPPORTED)
    path = getattr(editor, "filepath", None)
    local = bool(path) and not _is_remote(path) and os.path.isfile(path)
    selection = editor.getSelText() if not editor.selectionEmpty() else ""
    temp_dir = None
    interpreter_override, interpreter_args, args, env = (None, [], [], {})
    if selection or not local or editor.modify():
        if selection:
            text, description = selection, "Running selection"
        else:
            text, description = editor.getText(), "Running buffer (unsaved)"
        name = os.path.basename(path) if path else "buffer" + LANGUAGES[language][1]
        if not os.path.splitext(name)[1]:
            name += LANGUAGES[language][1]
        try:
            temp_dir = tempfile.mkdtemp(prefix="ko-runinline-")
            script = os.path.join(temp_dir, name)
            with open(script, "w", encoding="utf-8", newline="") as f:
                f.write(text)
        except OSError:
            if temp_dir:
                shutil.rmtree(temp_dir, ignore_errors=True)
            raise ValueError(NO_TEMP)
        cwd = os.path.dirname(path) if local else temp_dir
    else:
        script = path
        interpreter_override, interpreter_args, args, env = _file_options(editor, path)
        description = "Running " + os.path.basename(path)
        cwd = os.path.dirname(path)
    program = interpreter_override or interpreter(language, prefs)
    if not program:
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)
        raise ValueError(NOT_SUPPORTED)
    return program, interpreter_args + [script] + args, cwd, description, temp_dir, env


def _is_remote(path):
    from qtedit import remotefiles
    return remotefiles.is_remote(path)


_hud = None


def _hud_closed(hud):
    global _hud
    if _hud is hud:
        _hud = None


def current_hud():
    return _hud


def run(window, editor, prefs, anchor=None):
    """runinline.run: the HUD running it, or None (the reason notified)."""
    global _hud
    try:
        program, argv, cwd, description, temp_dir, env = plan(editor, prefs)
    except ValueError as exc:
        notifier = getattr(window, "notifier", None)
        if notifier is not None:
            notifier.interact(str(exc), "commands", priority="warning")
        return None
    if _hud is not None:
        _hud.close()
    _hud = OutputHud(anchor or editor, description)
    _hud.editor_for_focus = editor
    _hud.closed_callback = _hud_closed
    _hud.show_over()
    _hud.run(program, argv, cwd, env, temp_dir)
    return _hud


_registered = False


def ensure_registered():
    global _registered
    if _registered:
        return
    _registered = True
    from qtedit import keybindings
    for command, description in DESCRIPTIONS.items():
        keybindings.register_description(command, description)

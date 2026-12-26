"""A tutorial's logic, without running JavaScript.

In Komodo IDE a tutorial's logic is a JavaScript module (tutorials.js
loadLogic): lifecycle hooks (start, preStep, step, preClose, close),
callbacks for the Markdown's [label][callback:name] links and
validation functions a step names in "Validate". qtedit has no Komodo
JavaScript runtime for it, and the bundled tutorials need very little of
one. What they use the logic for:

- callbacks that show a widget and call out an element
  (ko.uilayout.ensureTabShown + logicCallout: focusPlaces, showToolbox,
  showVersionControl, ...), open a URL (ko.browse.openUrlInDefaultBrowser:
  The Toolbox's *Docs callbacks), run a command (ko.commands.doCommand:
  customizationMode) or show the toolbars (enableToolbars);
- validators that check the state of the UI: validateEnableToolbars,
  validatePrefsOpen, validatePrefsClosed, validateIsMainWindow,
  validateHasProject, validateFileOpen, toolboxIsShowing,
  validateUnderVcs;
- empty lifecycle hooks.

So the logic is read, never run: parse() finds each `this.name =
function () {...}` and, in its body, the calls of a safe declarative
subset with literal arguments, in order:

  ko.uilayout.ensureTabShown("widget-id")       show a widget
  [...]logicCallout("calloutName")              call out a meta callout
  [...]logicCallback("name")                    run another callback
  ko.commands.doCommand("cmd_x") / doCommandAsync
  ko.browse.openUrlInDefaultBrowser("url")      (also ko.browse.openUrl)
  ko.open.URI("file or url")
  ko.uilayout.setToolbarsVisibility(true, "id") / $("#id").attr("kohidden", "false")
  alert("text") / window.alert / require("ko/dialogs").alert("text")
  [...]nextStep() / prevStep() / close()        tutorial navigation

(setTimeout wrappers are looked through; conditions are not evaluated,
so a callback does all its calls.) The validators are Python functions
of the same names (VALIDATORS), used for a step's Validate when the
logic defines a function of that name; a validator the logic defines
that qtedit doesn't know fails with a message saying so, and "Continue
Anyway" goes on. A hook that returns false (preStep, preClose) vetoes,
when its body is `return false`.
"""
import re

__all__ = ["Logic", "parse", "VALIDATORS", "HOOKS"]

HOOKS = ("start", "preStep", "step", "preClose", "close")

_FUNC_RE = re.compile(r"\bthis\s*\.\s*([A-Za-z_$][\w$]*)\s*=\s*function\b[^(]*\([^)]*\)\s*\{")
_STR = r"""(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)')"""
_CALLS = [
    ("show", re.compile(r"ensureTabShown\s*\(\s*" + _STR)),
    ("callout", re.compile(r"logicCallout\s*\(\s*" + _STR)),
    ("callback", re.compile(r"logicCallback\s*\(\s*" + _STR)),
    ("command", re.compile(r"\bdoCommand(?:Async)?\s*\(\s*" + _STR)),
    ("url", re.compile(r"\bopenUrl(?:InDefaultBrowser)?\s*\(\s*" + _STR)),
    ("open", re.compile(r"\bko\s*\.\s*open\s*\.\s*URI\s*\(\s*" + _STR)),
    ("toolbar", re.compile(r"setToolbarsVisibility\s*\(\s*true\s*,\s*" + _STR)),
    ("toolbar", re.compile(r"\$\(\s*" + _STR + r"[^)]*\)\s*\.\s*attr\s*\(\s*[\"']kohidden[\"']\s*,\s*"
                           r"[\"']false[\"']\s*\)")),
    ("alert", re.compile(r"(?<![\w$.])(?:window\s*\.\s*)?alert\s*\(\s*" + _STR)),
    ("alert", re.compile(r"[\"']ko/dialogs[\"']\s*\)\s*\.\s*alert\s*\(\s*" + _STR)),
    ("nextStep", re.compile(r"\.\s*nextStep\s*\(\s*(?:true)?\s*\)()()")),
    ("prevStep", re.compile(r"\.\s*prevStep\s*\(\s*\)()()")),
    ("close", re.compile(r"tutorials[\"']\s*\)\s*\.\s*close\s*\(\s*\)()()")),
]


def _unescape(text):
    return re.sub(r"\\(.)", r"\1", text)


def _strip_comments(code):
    """The code without // and /* */ comments (strings kept)."""
    out = []
    i = 0
    n = len(code)
    while i < n:
        c = code[i]
        if c in "\"'`":
            j = i + 1
            while j < n and code[j] != c:
                j += 2 if code[j] == "\\" else 1
            out.append(code[i:j + 1])
            i = j + 1
        elif code.startswith("//", i):
            j = code.find("\n", i)
            i = n if j == -1 else j
        elif code.startswith("/*", i):
            j = code.find("*/", i + 2)
            i = n if j == -1 else j + 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _body_end(code, start):
    """The index of the "}" closing the block opened before `start`."""
    depth = 1
    i = start
    n = len(code)
    while i < n:
        c = code[i]
        if c in "\"'`":
            j = i + 1
            while j < n and code[j] != c:
                j += 2 if code[j] == "\\" else 1
            i = j + 1
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return n


class Function:
    """One `this.name = function () {...}` of the logic."""

    def __init__(self, name, body):
        self.name = name
        self.body = body
        found = []
        for kind, regex in _CALLS:
            for match in regex.finditer(body):
                arg = match.group(1) if match.group(1) is not None else match.group(2)
                found.append((match.start(), kind, _unescape(arg or "")))
        found.sort()
        self.actions = [(kind, arg) for _pos, kind, arg in found]

    @property
    def empty(self):
        return not self.body.strip(" \t\r\n;")

    @property
    def vetoes(self):
        """The body is just `return false`."""
        return re.fullmatch(r"\s*return\s+false\s*;?\s*", self.body) is not None


class Logic:
    def __init__(self, functions=None):
        self.functions = functions or {}

    def __contains__(self, name):
        return name in self.functions

    def get(self, name):
        return self.functions.get(name)

    def __bool__(self):
        return bool(self.functions)


def parse(code):
    """The functions of a tutorial's logic (a Logic, empty for none)."""
    code = _strip_comments(code or "")
    functions = {}
    for match in _FUNC_RE.finditer(code):
        end = _body_end(code, match.end())
        functions[match.group(1)] = Function(match.group(1), code[match.end():end])
    return Logic(functions)


# -- the bundled tutorials' validators, in Python ---------------------------------------
# Each gets the TutorialHost and the editor's text and returns True or a
# message (HTML; a tutorial-callback: link runs a callback).


def validate_enable_toolbars(host, _value):
    if host.toolbars_visible():
        return True
    return 'Please <a href="tutorial-callback:enableToolbars">enable the Komodo toolbars</a> before you continue'


def validate_prefs_open(host, _value):
    if host.prefs_open():
        return True
    return "You need to open the Preferences window first"


def validate_prefs_closed(host, value):
    if host.prefs_open():
        return "You need to close the Preferences window first"
    return validate_is_main_window(host, value)


def validate_is_main_window(host, _value):
    if host.main_window_active():
        return True
    return "Please select the main Komodo window"


def validate_has_project(host, _value):
    if host.has_project():
        return True
    return "Please create a new Project first"


def validate_file_open(host, _value):
    if host.file_open():
        return True
    return "Please ensure you have a file open"


def toolbox_is_showing(host, _value):
    if host.widget_showing("toolbox2viewbox"):
        return True
    return "The toolbox isn't showing.  Open it."


def validate_under_vcs(host, _value):
    if host.under_vcs():
        return True
    return "Your current Places widget directory is not under version control"


VALIDATORS = {
    "validateEnableToolbars": validate_enable_toolbars,
    "validatePrefsOpen": validate_prefs_open,
    "validatePrefsClosed": validate_prefs_closed,
    "validateIsMainWindow": validate_is_main_window,
    "validateHasProject": validate_has_project,
    "validateFileOpen": validate_file_open,
    "toolboxIsShowing": toolbox_is_showing,
    "validateUnderVcs": validate_under_vcs,
}

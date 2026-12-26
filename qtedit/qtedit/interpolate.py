"""Komodo's '%'-code interpolation (koRunService.p.py's
KoInterpolationService, run/interpolate.js) for Run Command and toolbox
commands: %f %F %d %D %b %L %l %s %S %t %w %W %p %P %i %%, interpreters
like %(python), %(ask:Question:Default), %(askpass), %(date), %(pref),
%(path), %(guid), %(browser), with :orask/:else alternatives,
backreferences (%(ask1)) and the lowercase/uppercase/capitalize/
dirname/basename modifiers.

interpolate1() gives the strings with query placeholders and the
queries; when one is necessary, the caller asks (InterpolationQueryDialog)
and interpolate2() fills the answers in.
"""
import os
import re
import time
import urllib.parse
import uuid

from qtedit import which as which_module


class InterpolationError(ValueError):
    """A code that can't be filled (shown to the user, NS_ERROR_INVALID_ARG)."""


class InterpolationCancelled(Exception):
    """The query dialog was cancelled (NS_ERROR_ABORT)."""


class Query:
    """KoInterpolationQuery."""

    def __init__(self, id, code, question, mru_name=None, answer=None, necessary=False,
                 is_password=False):
        self.id = id
        self.code = code
        self.question = question
        self.mru_name = mru_name
        self.answer = answer
        # From ask/askpass, or an orask without a value of its own.
        self.necessary = necessary
        self.is_password = is_password

    def __repr__(self):
        return f"<Query {self.id!r}: {self.question}?{' ' + self.answer if self.answer else ''}>"


SPECIAL_MODIFIERS = ("lowercase", "uppercase", "capitalize", "dirname", "basename")

# Interpreter code -> (shown name, Komodo language, pref, executable).
INTERPRETERS = {
    "nodejs": ("node", "NodeJS", "nodejsDefaultInterpreter", "node"),
    "perl": ("perl", "Perl", "perlDefaultInterpreter", "perl"),
    "php": ("php", "PHP", "phpDefaultInterpreter", "php"),
    "python": ("python", "Python", "pythonDefaultInterpreter", "python"),
    "python3": ("python3", "Python3", "python3DefaultInterpreter", "python3"),
    "ruby": ("ruby", "Ruby", "rubyDefaultInterpreter", "ruby"),
    "tclsh": ("tclsh", "Tcl", "tclshDefaultInterpreter", "tclsh"),
    "wish": ("wish", "Tcl", "wishDefaultInterpreter", "wish"),
}
# koWebbrowser's candidates on Linux, in its order.
BROWSERS = ("firefox", "google-chrome", "chromium", "chromium-browser", "opera", "konqueror", "epiphany")
PATH_NAMES = ("userDataDir", "roamingUserDataDir", "commonDataDir", "userCacheDir", "supportDir", "sdkDir",
              "installDir", "mozBinDir", "binDir", "komodoPythonLibDir")

_EOL_RE = re.compile(r"(?:\r?\n|\r)")
_EOL_RE_CAPTURE = re.compile(r"(\r?\n|\r)")
_LAST_EOL_RE = re.compile(r".*[\r\n]+", re.S)
_WS_RE = re.compile(r"([ \t]+)")


def _which(name):
    try:
        return which_module.which(name)
    except which_module.WhichError:
        return None


def interpreter(code, prefs):
    """_GetInterpreter: the language's interpreter pref, else the first
    on PATH."""
    shown, lang, pref, exe = INTERPRETERS[code]
    path = (prefs.get(pref, "") or "") if prefs is not None else ""
    path = path or _which(exe)
    if not path:
        raise InterpolationError(
            f"This command string includes '%({shown})', but no '{shown}' interpreter could be found. "
            f"You can configure this by visiting the {lang} preferences panel in Edit->Preferences.")
    return path


def browser(prefs):
    """_getBrowser: the browser pref, else the first browser found."""
    value = (prefs.get("browser", "") or "") if prefs is not None else ""
    if not value:
        value = next((p for p in map(_which, BROWSERS) if p), None)
    if not value:
        raise InterpolationError(
            "The command string includes %(browser), but there is no default browser set. You can configure a "
            "default browser in Komodo's 'Web' Preference panel. Go to 'Edit | Preferences'.")
    if " " in value and value[0] != '"':
        value = f'"{value}"'
    return value


# Komodo's supportDir and komodoPythonLibDir (where its support files
# and Python utilities like reindent.py were): qtedit's support directory.
SUPPORT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "support")


def _user_dir(name):
    from qtedit.prefs import _prefs_file_path
    if name in ("supportDir", "komodoPythonLibDir"):
        return SUPPORT_DIR
    if name in ("userDataDir", "roamingUserDataDir"):
        return os.path.dirname(_prefs_file_path())
    if name == "userCacheDir":
        from PySide6.QtCore import QStandardPaths
        from qtedit import userdata
        return userdata.location(QStandardPaths.StandardLocation.CacheLocation)
    return None


def code_map(file_name=None, line_num=0, word=None, selection=None, project_file=None, prefs=None,
             line_text=None, project_dir=None):
    """_getCodeMap: code -> a string, an InterpolationError, a callable,
    or None (handled in _interpolate1 / left as is)."""
    def missing(code, what):
        return InterpolationError(f"The command string includes %{code}, but there is no {what}")
    codes = {
        "%": "%",
        "b": missing("b", "current file"), "f": missing("f", "current file"),
        "F": missing("F", "current file"), "d": missing("d", "current file"),
        "D": missing("D", "current file"), "L": missing("L", "current file"),
        "l": missing("l", "current file, or content in the line."),
        "t": missing("t", "current file, or content in the line."),
        "w": missing("w", "selection or word under cursor"),
        "W": missing("W", "selection or word under cursor"),
        "s": missing("s", "selection"), "S": missing("S", "selection"),
        "P": missing("P", "active project"), "p": missing("p", "active project"),
        "i": missing("i", "active project"),
        "guid": lambda: str(uuid.uuid4()).upper(),
        "browser": lambda: browser(prefs),
        "ask": None, "askpass": None, "date": None, "pref": None, "path": None, "debugger": None,
    }
    for code in INTERPRETERS:
        codes[code] = (lambda c=code: interpreter(c, prefs))
    codes["node"] = codes["node.js"] = codes["nodejs"]
    if file_name is not None:
        codes["b"] = os.path.splitext(os.path.basename(file_name))[0]
        codes["f"] = os.path.basename(file_name)
        codes["F"] = file_name
        codes["d"] = os.path.basename(os.path.dirname(file_name))
        codes["D"] = os.path.dirname(file_name)
    if line_num and line_num > 0:
        codes["L"] = str(line_num)
    if word:
        codes["w"] = codes["W"] = word
    if project_file:
        codes["P"] = project_file
        codes["p"] = os.path.dirname(project_file)
        codes["i"] = project_dir or os.path.dirname(project_file)
    if selection:
        codes["w"] = codes["s"] = selection
        codes["S"] = codes["W"] = urllib.parse.quote_plus(selection.encode("utf-8"))
        codes["t"] = selection
    if line_text:
        codes["l"] = line_text
        if not selection:
            codes["t"] = line_text
    if not isinstance(codes["t"], InterpolationError):
        t = codes["t"].strip()
        if len(t) > 50:
            t = t[:50] + " [..]"
        codes["t"] = t.replace('"', '\\"').replace("'", "\\'").replace("\n", "\\n")
    return codes


def code_res(codes, bracketed):
    """_getCodeRes: %(code...) and %code forms (in [[ ]] when bracketed)."""
    # Longer codes first: python3 before python (bug 95070), node.js
    # before node (Komodo relied on dict order for that one).
    names = [re.escape(k) for k in sorted(codes, key=len, reverse=True)]
    main = r"""
        (?P<code>%s)
        (?P<backref>\d+)?
        (:(?P<field1>[^:]*?)
            (:(?P<field2>.*?))?
        )?
        (:(?P<modifier>%s))?
    """ % ("|".join(names), "|".join(SPECIAL_MODIFIERS))
    patterns = [r"%(" + r"\(" + main + r"\)" + ")", r"%(" + main + ")"]
    if bracketed:
        patterns = [r"\[\[\s*" + p + r"\s*\]\]" for p in patterns]
    return [re.compile(p, re.VERBOSE) for p in patterns]


def _indent_lines(replacement, source, idx):
    """_indentLines: a multi-line replacement takes the line's indent."""
    m = _EOL_RE_CAPTURE.search(replacement)
    if m is None:
        return replacement
    eol = m.group(1)
    m = _LAST_EOL_RE.match(source[:idx])
    line_start = m.end() if m else 0
    m = _WS_RE.match(source[line_start:idx])
    if m is None:
        return replacement
    lines = _EOL_RE.split(replacement)
    return eol.join([lines[0]] + [m.group(1) + x for x in lines[1:]])


def _interpolate1(s, codes, res, prefs, queries, backrefs, indent=False):
    """_doInterpolate1."""
    idx = 0
    out = ""
    while s and idx < len(s):
        match = None
        for code_re in res:
            m = code_re.search(s, idx)
            if m and (match is None or m.start() < match.start()):
                match = m
        if match is None:
            out += s[idx:]
            break
        out += s[idx:match.start()]
        hit = match.groupdict()
        code, modifier, field1, field2 = hit["code"], hit["modifier"], hit["field1"], hit["field2"]
        if field1 in SPECIAL_MODIFIERS:
            modifier, field1 = field1, None
        if field2 in SPECIAL_MODIFIERS:
            modifier, field2 = field2, None
        question = default_answer = ""
        alternative = default = None
        backref = code + hit["backref"] if hit["backref"] else None
        if code in ("ask", "askpass"):
            question, default_answer = field1, field2
        elif code == "date":
            fmt = field1
            if field2 is not None:
                fmt += ":" + field2  # %(date:%H:%M:%S)
        elif code == "pref":
            pref_name, default_value = field1, field2
        elif code == "path":
            path_value = field1
        elif code == "debugger":
            pass
        else:
            alternative = field1
            if alternative == "orask":
                question = field2
            elif alternative == "else":
                default = field2 or ""
            elif alternative is not None:
                raise InterpolationError(
                    f"Unexpected alternative '{alternative}' in '{s[match.start():match.end()]}'")

        if backref and backref in backrefs:
            value = backrefs[backref]
        elif code in ("ask", "askpass"):
            value = f"%(__query{len(queries)}__)"
            if question:
                mru_name = question
            else:
                question = f"Value {len(queries)}"
                mru_name = "default"
            if code == "askpass":
                mru_name = None  # never store passwords in an MRU
            if default_answer and len(default_answer) >= 2 and "%" in default_answer:
                answer_queries = []
                interpolated = _interpolate1(default_answer, codes, code_res(codes, False), prefs,
                                             answer_queries, {})
                if not answer_queries:
                    default_answer = interpolated
            queries.append(Query(value, code, question, mru_name, default_answer or "", True,
                                 code == "askpass"))
        elif code == "pref":
            value = prefs.get(pref_name) if prefs is not None else None
            if value is None:
                if not default_value:
                    raise InterpolationError(f"Unable to get value for pref '{pref_name}'")
                value = default_value
            elif isinstance(value, (bool, int)):
                value = "%d" % value
            elif isinstance(value, float):
                value = "%f" % value
            elif not isinstance(value, str):
                raise InterpolationError(f"Unable to handle pref type '{type(value).__name__}' for '{pref_name}'")
        elif code == "path":
            value = _user_dir(path_value) if path_value in PATH_NAMES else None
            if not value:
                raise InterpolationError(f"Unable to get path for '{path_value}'")
        elif code == "date":
            if fmt is None:
                fmt = prefs.get("defaultDateFormat", "%a %b %d %H:%M:%S %Y") if prefs is not None \
                    else "%a %b %d %H:%M:%S %Y"
            value = time.strftime(fmt, time.localtime())
        elif alternative == "orask":
            value = f"%(__query{len(queries)}__)"
            if question:
                mru_name = question
            else:
                question = f"Value {len(queries)}"
                mru_name = "default"
            answer = codes[code]
            if callable(answer):
                try:
                    answer = answer()
                except InterpolationError:
                    answer = None
            elif isinstance(answer, Exception):
                answer = None
            queries.append(Query(value, code, question, mru_name, answer, answer is None))
        else:
            replacement = codes[code]
            if replacement is None:
                replacement = default if alternative == "else" else s[match.start():match.end()]
            if callable(replacement):
                replacement = replacement()
            elif isinstance(replacement, Exception):
                if alternative == "else":
                    replacement = default
                else:
                    raise replacement
            value = _indent_lines(replacement, s, match.start()) if indent else replacement
        idx = match.end()
        if backref:
            backrefs[backref] = value
        if modifier == "lowercase":
            value = value.lower()
        elif modifier == "uppercase":
            value = value.upper()
        elif modifier == "capitalize":
            value = value.capitalize()
        elif modifier == "dirname":
            value = os.path.dirname(value)
        elif modifier == "basename":
            value = os.path.basename(value)
        out += value
    return out


def interpolate1(strings, bracketed_strings=(), prefs=None, **view_data):
    """Interpolate1: (queries, strings). With a necessary query, all
    queries come back with the strings still holding their placeholders
    (each string twice: for use, for display); without one, the queries
    are [] and the strings are done."""
    codes = code_map(prefs=prefs, **view_data)
    queries, backrefs, result = [], {}, []
    if strings:
        res = code_res(codes, False)
        for s in strings:
            result += [_interpolate1(s, codes, res, prefs, queries, backrefs)] * 2
    if bracketed_strings:
        res = code_res(codes, True)
        for s in bracketed_strings:
            result += [_interpolate1(s, codes, res, prefs, queries, backrefs, indent=True)] * 2
    if any(q.necessary for q in queries):
        return queries, result
    return [], interpolate2(result, queries)


def interpolate2(i1strings, queries):
    """Interpolate2: answers in, passwords starred for display."""
    out = []
    for s in i1strings[::2]:
        use = display = s
        for q in queries:
            answer = q.answer or ""
            if q.code in ("S", "W"):
                answer = urllib.parse.quote_plus(answer.encode("utf-8"))
            use = use.replace(q.id, answer)
            display = display.replace(q.id, "*" * len(answer) if q.is_password else answer)
        out += [use, display]
    return out


def view_data_for(editor, project=None):
    """ko.interpolate.getViewData for a CodeEditor (or None)."""
    data = {"file_name": None, "line_num": 0, "word": None, "selection": None, "line_text": None,
            "project_file": project.path if project is not None else None,
            "project_dir": project.base_dir if project is not None else None}
    if editor is None:
        return data
    data["file_name"] = editor.filepath
    pos = editor.currentPos()
    line = editor.lineFromPosition(pos)
    data["line_num"] = line + 1
    data["selection"] = editor.selected_text() if hasattr(editor, "selected_text") else \
        editor.getSelText().rstrip("\0")
    start = editor.wordStartPosition(pos, True)
    end = editor.wordEndPosition(pos, True)
    data["word"] = editor.textRange(start, end) if end > start else ""
    data["line_text"] = editor.getLine(line)
    return data


def interpolate(strings, bracketed_strings=(), title=None, prefs=None, parent=None, ask=None, **view_data):
    """ko.interpolate.interpolate: the strings (each as for-use and
    for-display), asking when needed. ask(queries, title) fills the
    answers and returns False when cancelled (default: the dialog)."""
    if prefs is None:
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
    queries, result = interpolate1(strings, bracketed_strings, prefs, **view_data)
    if queries:
        ask = ask or (lambda qs, t: InterpolationQueryDialog.ask(qs, t, prefs, parent))
        if not ask(queries, title):
            raise InterpolationCancelled("Interpolation query cancelled.")
        result = interpolate2(result, queries)
    return result


def _dialog_classes():
    from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QGridLayout, QLabel, QLineEdit
    return QComboBox, QDialog, QDialogButtonBox, QGridLayout, QLabel, QLineEdit


class InterpolationQueryDialog:
    """interpolationquery.xul: a row per query (password ones hidden),
    the non-password answers remembered in an MRU per question."""

    MRU_SIZE = 10

    @staticmethod
    def mru_pref(mru_name):
        return f"dialog-interpolationquery-{mru_name}Mru"

    @classmethod
    def build(cls, queries, title, prefs, parent=None):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QIcon
        QComboBox, QDialog, QDialogButtonBox, QGridLayout, QLabel, QLineEdit = _dialog_classes()
        dialog = QDialog(parent)
        dialog.setWindowTitle(title or "Interpolation Query")
        dialog.setMinimumWidth(dialog.fontMetrics().horizontalAdvance("M") * 40)  # min-width: 40em
        grid = QGridLayout(dialog)
        dialog.fields = []
        for i, q in enumerate(queries):
            label = QLabel(f"{q.question}:")
            if q.is_password:
                field = QLineEdit(q.answer or "")
                field.setEchoMode(QLineEdit.EchoMode.Password)
            else:
                field = QComboBox()
                field.setEditable(True)
                field.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
                if q.mru_name:
                    field.addItems(list(prefs.get(cls.mru_pref(q.mru_name)) or []))
                field.setEditText(q.answer or "")
            label.setBuddy(field)
            grid.addWidget(label, i, 0)
            grid.addWidget(field, i, 1)
            dialog.fields.append(field)
        grid.setColumnStretch(1, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        for button in buttons.buttons():
            button.setIcon(QIcon())
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        grid.addWidget(buttons, len(queries), 0, 1, 2, Qt.AlignmentFlag.AlignRight)
        if dialog.fields:
            dialog.fields[0].setFocus()
        return dialog

    @classmethod
    def store(cls, dialog, queries, prefs):
        """OK: the answers in, the non-empty ones into their MRUs."""
        for q, field in zip(queries, dialog.fields):
            value = field.text() if hasattr(field, "echoMode") else field.currentText()
            q.answer = value or ""
            if value and q.mru_name:
                name = cls.mru_pref(q.mru_name)
                items = [v for v in (prefs.get(name) or []) if v != value]
                prefs.set(name, [value] + items[:cls.MRU_SIZE - 1])

    @classmethod
    def ask(cls, queries, title, prefs, parent=None):
        dialog = cls.build(queries, title, prefs, parent)
        if not dialog.exec():
            return False
        cls.store(dialog, queries, prefs)
        return True

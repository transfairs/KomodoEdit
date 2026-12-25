"""Komodo IDE's Rx Toolkit (src/rxx/koRxx.p.py and
chrome/komodo/content/rxx/rxx.js, MPL 1.1): the regex languages, their
evaluators and the requests and responses that pass between them.

Each language's evaluator (evaluators/rxx_<language>.*) runs in its own
process, as in Komodo: it reads one request on stdin and writes one JSON
response (see the docstring of evaluators/rxx_python.py). Spans in a
response are character offsets; PHP's are bytes, made characters here.
"""

import base64
import json
import os
import re
import shutil
import sys
from dataclasses import dataclass

from PySide6.QtCore import QObject, QProcess, Signal

from qtedit.interpolate import interpreter as find_interpreter, InterpolationError

EVALUATOR_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "evaluators")

MODES = ("match", "match-all", "split", "replace", "replace-all")
MODE_NAMES = {
    "match": "Match",
    "match-all": "Match All",
    "split": "Split",
    "replace": "Replace",
    "replace-all": "Replace All",
}
MODE_OPERATIONS = {
    "match": "match",
    "match-all": "matchAll",
    "split": "split",
    "replace": "replace",
    "replace-all": "replaceAll",
}
DEFAULT_MODE = "match-all"
OPTION_LETTERS = "imsxul"

# Prefs (rxx.js OnLoad/OnUnload, koRxxRegexOptions).
LANGUAGE_PREF = "rxx_language"
MODE_PREF = "rxx_mode"
REGEX_PREF = "rxx_regex"
REPLACEMENT_PREF = "rxx_replacement"
SEARCH_TEXT_PREF = "rxx_search_text"
DELIMITERS_PREF = "rxx_delimiters"
GEOMETRY_PREF = "rxx_geometry"
SPLITTER_PREFS = {
    "rows": "rxx_row_sizes",  # pattern row, text row, results area
    "pattern": "rxx_pattern_column_sizes",
    "text": "rxx_text_column_sizes",
}


def modifier_pref(letter):
    return "rxx_modifier_" + letter


@dataclass(frozen=True)
class Language:
    key: str
    name: str
    evaluator: str
    interpreter: str  # interpolate.INTERPRETERS code
    options: str  # the option letters it takes (_supportedOptions)
    shown_options: str  # the option checkboxes it shows (RxxRegex_UpdateWidgetsStatus)
    byte_results: bool = False
    group_delimiter: str = "\\"
    explanations: tuple = ()  # per mode, _Rxx_UpdateModeExplanation


LANGUAGES = {
    "javascript": Language(
        "javascript", "JavaScript", "rxx_js.js", "nodejs",
        # Node's RegExp has the "s" (dotAll) and "u" flags that
        # SpiderMonkey 1.8 lacked (Komodo took "im").
        "imsu", "imsu", group_delimiter="$",
        explanations=("RegExp.test(string)", "RegExp.test(string)", "str.split(regexp)",
                      "string.replace(regexp, repl)", "string.replace(regexp, repl)")),
    "perl": Language(
        "perl", "Perl", "rxx_perl.pl", "perl", "imsx", "imsx", group_delimiter="$",
        explanations=("m/.../", "m/.../g", "split /.../", "s/.../", "s/.../g")),
    "php": Language(
        "php", "PHP", "rxx_php.php", "php", "imsxu", "imsxu", byte_results=True,
        explanations=("preg_match(string $pattern, string $subject,...)",
                      "preg_match_all(string $pattern, string $subject,...)",
                      "preg_split(string $pattern, string $subject, ...)",
                      "preg_replace(mixed $pattern, mixed $replacement, mixed $subject, limit=1, ...)",
                      "preg_replace(mixed $pattern, mixed $replacement, mixed $subject, ...)")),
    "python": Language(
        "python", "Python", "rxx_python.py", "python3", "imsxul", "imsxul",
        explanations=("re.search(...)", "re.findall(...)", "re.split(...)", "re.sub(..., 1)", "re.sub(...)")),
    "ruby": Language(
        "ruby", "Ruby", "rxx_ruby.rb", "ruby", "isxu", "isxu",
        explanations=("regexp.match(str) or str.match(regexp)", "str.scan(regexp)", "str.split(regexp)",
                      "str.sub(regexp, repl)", "str.gsub(regexp, repl)")),
    "tcl": Language(
        "tcl", "Tcl", "rxx_tcl.tcl", "tclsh", "imsx", "imsx",
        explanations=("regexp ?switches? exp string ?matchVar? ?subMatchVar subMatchVar ...?",
                      "regexp -all ?switches? exp string ?matchVar? ?subMatchVar subMatchVar ...?",
                      "split string ?splitChars?",
                      "regsub ?switches? exp string subSpec ?varName?",
                      "regsub -all ?switches? exp string subSpec ?varName?")),
}
DEFAULT_LANGUAGE = "python"

FACTORY_DELIMITERS = {
    "perl": ("{", "}"),
    "php": ("/", "/"),
}
# setDelimiters.js: an opening bracket suggests its closing one.
DELIMITER_PAIRS = "{}[]<>()"

SAMPLE_REGEX = {
    "python": "(?P<file>.+?):(?P<line>\\d+):(?P<code>.*)",
    "*": "(.+?):(\\d+):(.*)",
}
SAMPLE_REPLACEMENT = {
    "javascript": 'file:$1, line:$2, code:"$3"',
    "python": 'file:\\g<file>, line:\\2, code:"\\g<code>"',
    "perl": 'file:$1, line:$2, code:"$3"',
    "*": 'file:\\1, line:\\2, code:"\\3"',
}
SAMPLE_SEARCH_TEXT = {
    "*": ("foo.pl:25:use strict;\n"
          "bar.pm:42:sub bar { # womba womba womba\n"
          "spam.py:234:seuss = ['green', 'eggs', 'ham']\n"),
}


def sample(table, language):
    return table.get(language, table["*"])


# gRegexShortcuts: (shortcut, description, tooltip, include, exclude);
# None is a separator.
REGEX_SHORTCUTS = [
    (".", "any character except a newline", "", None, None),
    ("\\d", "any decimal digit", "equivalent to [0-9]", None, None),
    ("\\D", "any non-digit", "equivalent to [^0-9]", None, None),
    ("\\s", "any whitespace character", "equivalent to [ \\t\\n\\r\\f\\v]", None, None),
    ("\\S", "any non-whitespace character", "equivalent to [^ \\t\\n\\r\\f\\v]", None, None),
    ("\\w", "any alphanumeric character", "", None, None),
    ("\\W", "any non-alphanumeric character", "", None, None),
    ("\\number", "the contents of the group of the given number", "", None, None),
    ("(?P=name)", "the contents of the group of the given name", "", ("python",), None),
    None,
    ("*", "zero or more of the preceding block", "", None, None),
    ("*?", "zero or more of the preceding block (non-greedy)", "", None, None),
    ("+", "one or more of the preceding block", "", None, None),
    ("+?", "one or more of the preceding block (non-greedy)", "", None, None),
    ("?", "zero or one of the preceding block", "", None, None),
    ("??", "zero or one of the preceding block (non-greedy)", "", None, None),
    ("{m}", "exactly 'm' copies of the preceding block", "", None, None),
    ("{m,n}", "'m' to 'n' copies of the preceding block", "", None, None),
    ("{m,n}?", "'m' to 'n' copies of the preceding block (non-greedy)", "", None, None),
    None,
    ("^", "beginning of line", "", None, None),
    ("$", "end of line", "", None, None),
    ("\\b", "the beginning or end of a word", "", None, ("tcl",)),
    ("\\B", "anything BUT the beginning or end of a word", "", None, ("tcl",)),
    ("\\b", "match a backspace character (\\u0008)", "", ("tcl",), None),
    ("\\B", "match a backslash character (\\)", "", ("tcl",), None),
    ("\\A", "beginning of the string", "", None, None),
    ("\\Z", "end of the string", "", None, None),
    None,
    ("(...)", "group", "", None, None),
    ("(?P<name>...)", "named group", "", ("python", "perl"), None),
    ("(?:...)", "non-grouping group", "the result of the match is NOT assigned a group number", None, None),
    ("(?#...)", "a comment, the contents are ignored", "", None, None),
    ("(?=...)", "matches if <...> matches next, but does not consume the string", "", None, None),
    ("(?!...)", "matches if <...> does NOT match next, but does not consume the string", "", None, None),
    ("(?<=...)", "positive lookbehind assertion",
     "matches if the current position is immediately preceded by a match for <...>", None, ("ruby", "tcl")),
    ("(?<!...)", "negative lookbehind assertion",
     "matches if the current position is NOT immediately preceded by a match for <...>", None,
     ("ruby", "tcl")),
    ("(?>...)", "non-backtracing subpattern",
     "no backtracking occurs on the matched part if a subsequent part fails to match",
     ("ruby", "perl", "php"), None),
]


def regex_shortcuts(language):
    """RxxRegex_ShortcutsShowing: the shortcuts for the language, None for
    a separator."""
    result = []
    for entry in REGEX_SHORTCUTS:
        if entry is None:
            result.append(None)
            continue
        _shortcut, _desc, _tooltip, include, exclude = entry
        if include is not None and language not in include:
            continue
        if exclude is not None and language in exclude:
            continue
        result.append(entry)
    return result


def replacement_shortcuts(language, num_groups, group_names):
    """RxxReplacement_ShortcutsShowing: (label, shortcut) for each group,
    None for a separator, or [("(no groups in regex)", None)]."""
    if not num_groups:
        return [("(no groups in regex)", None)]
    delim = LANGUAGES[language].group_delimiter if language in LANGUAGES else "\\"
    result = [(f"group {i}: {delim}{i}", f"{delim}{i}") for i in range(1, num_groups + 1)]
    if group_names:
        result.append(None)
        for name in group_names:
            result.append((f"group '{name}': \\g<{name}>", f"\\g<{name}>"))
    return result


def insert_shortcut(selection_start, selection_end, text, shortcut):
    """_Rxx_InsertShortcut on (start, end) of the selection in text (the
    anchor may come after the caret): (new text, new anchor, new caret).
    A bounding shortcut ("(...)") puts the selection in for "...", else
    selects the "..."; another one replaces the selection."""
    start, end = sorted((selection_start, selection_end))
    reverse = selection_start > selection_end
    selected = text[start:end]
    ellipsis = shortcut.find("...")
    if ellipsis != -1 and selected:
        shortcut = shortcut.replace("...", selected, 1)
    new_text = text[:start] + shortcut + text[end:]
    if ellipsis != -1 and not selected:
        return new_text, start + ellipsis, start + ellipsis + 3
    if start == end:
        return new_text, start + len(shortcut), start + len(shortcut)
    if reverse:
        return new_text, start + len(shortcut), start
    return new_text, start, start + len(shortcut)


def check_delimiter(text, opening):
    """setDelimiters.js onTextChanged: (problem or None, suggested close
    delimiter or None)."""
    problem = None
    if re.search(r"[\w\s]", text):
        problem = "Delimiters should be a punctuation character"
    index = DELIMITER_PAIRS.find(text) if text else -1
    if opening:
        if index != -1 and index % 2 == 0:
            return problem, DELIMITER_PAIRS[index + 1]
        return problem, text
    if index != -1 and index % 2 == 0:
        problem = "You can't use a reserved opening delimiter to end a pattern"
    return problem, None


class NotInstalled(Exception):
    """The language's interpreter can't be found (_Rxx_languageIsntInstalled)."""


def command(language, prefs=None):
    """The evaluator's command line: the language's interpreter (its
    preference, else the first on PATH) and the evaluator script."""
    lang = LANGUAGES[language]
    try:
        exe = find_interpreter(lang.interpreter, prefs)
    except InterpolationError:
        exe = None
    if not exe and language == "python":
        exe = shutil.which("python3") or sys.executable
    if not exe:
        raise NotInstalled(f"The Rx Toolkit will support the language '{lang.name}' once it's installed, "
                           "or Komodo is told where to find it")
    script = os.path.join(EVALUATOR_DIR, lang.evaluator)
    if language == "python":
        return [exe, "-I", script]
    if language == "php":
        # Notices go to stderr, not into the JSON.
        return [exe, "-d", "display_errors=stderr", script]
    return [exe, script]


def available(language, prefs=None):
    try:
        command(language, prefs)
    except NotInstalled:
        return False
    return True


def options_string(language, options):
    """_optionsToReFlags: the set option letters the language takes."""
    return "".join(c for c in LANGUAGES[language].options if options.get(c))


def request(language, mode, pattern, options, text, replacement="", delimiters=None):
    """The request's bytes for the evaluator's stdin. options: {letter:
    bool}; delimiters: (open, close) for Perl and PHP."""
    operation = MODE_OPERATIONS[mode]
    letters = options_string(language, options)
    if language == "tcl":
        def b64(value):
            return base64.b64encode(value.encode("utf-8")).decode("ascii")
        return "\n".join([operation, letters, b64(pattern), b64(text), b64(replacement or ""), ""]).encode("ascii")
    packet = {"operation": operation, "pattern": pattern, "options": letters, "text": text}
    if mode.startswith("replace"):
        packet["replacement"] = replacement or ""
        packet["regexOptional"] = True
    if delimiters and language in FACTORY_DELIMITERS:
        packet["openDelimiter"], packet["closeDelimiter"] = delimiters
    return json.dumps(packet).encode("utf-8")


def _char_offsets(text):
    """A byte offset -> char offset function for text's UTF-8."""
    encoded_starts = []
    position = 0
    for ch in text:
        encoded_starts.append(position)
        position += len(ch.encode("utf-8"))
    encoded_starts.append(position)
    import bisect

    def to_char(byte_offset):
        if byte_offset < 0:
            return byte_offset
        return bisect.bisect_left(encoded_starts, byte_offset)
    return to_char


def parse_response(language, stdout, stderr, text):
    """koRxxResponseHandler.observe: the response as a dict with at least
    "status" ("ok", "hybrid", "error", "matchError" or "matchFailure");
    an evaluator that wrote no JSON gives an "error" with what it wrote
    (PHP puts error messages before the JSON)."""
    out = stdout.decode("utf-8", "replace") if isinstance(stdout, bytes) else stdout
    err = stderr.decode("utf-8", "replace") if isinstance(stderr, bytes) else (stderr or "")
    try:
        packet = json.loads(out)
    except ValueError:
        match = re.match(r'^(.*?)\{"status":', out, re.S)
        if match:
            try:
                packet = json.loads(out[match.end(1):])
            except ValueError:
                packet = None
        else:
            packet = None
        if packet is None:
            message = err.strip() or (match.group(1).strip() if match else "") or out.strip()
            return {"status": "error", "exception": message or "Internal error: no output"}
    if not isinstance(packet, dict) or "status" not in packet:
        return {"status": "error", "exception": "Internal error: unexpected output: " + out}
    if LANGUAGES[language].byte_results and packet.get("operation") != "split":
        to_char = _char_offsets(text)
        for groups in packet.get("result") or []:
            for group in groups:
                span = group.get("span")
                if span and span[0] >= 0:
                    group["span"] = [to_char(span[0]), to_char(span[1])]
    return packet


def escaped_text(value):
    """_escaped_text_from_text: EOLs and tabs as C escapes."""
    if value is None:
        return ""
    return value.replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")


@dataclass
class ResultRow:
    """A row of the match results tree (KoRxxMatchResultsTreeView)."""
    group: str
    span: tuple
    value: str
    replacement: str
    name: object
    match_index: int
    level: int


def match_rows(matches):
    """KoRxxMatchResultsTreeView._updateRows, each match with its groups
    (those that took part) as children: [(row, [child rows])]."""
    rows = []
    for i, groups in enumerate(matches or []):
        whole = groups[0]
        top = ResultRow(f"Match {i} (Group 0)", tuple(whole["span"]), escaped_text(whole.get("value")),
                        escaped_text(whole.get("replacement", "")), None, i, 0)
        children = []
        for j, group in enumerate(groups[1:], 1):
            if group.get("value") is None:
                continue
            name = group.get("name")
            label = f"Group {j} ({name})" if name else f"Group {j}"
            children.append(ResultRow(label, tuple(group["span"]), escaped_text(group["value"]),
                                      escaped_text(group.get("replacement", "")), name, i, 1))
        rows.append((top, children))
    return rows


def split_spans(results, text):
    """KoRxxSplitResultsTreeView._cacheResultSpans: where each split
    result is in the text, found in order (None where it can't be)."""
    spans = []
    start = 0
    for part in results:
        index = text.find(part, start)
        if index == -1:
            spans.append(None)
            continue
        spans.append((index, index + len(part)))
        start = index + len(part)
    return spans


def results_label(mode, count):
    """RxxResults_Manager.matchSuccess's label."""
    if mode == "split":
        label = "Split Results"
    elif mode.startswith("match"):
        label = "Match Results"
    else:
        label = "Replace Results"
    if mode == "match":
        return label + " (match found)"
    if count == 1:
        return label + " (1 match found)"
    return label + f" ({count} matches found)"


def failure_message(message=None):
    return "Your regular expression does not match the search text" + (f": {message}" if message else ".")


def error_message(message=None):
    return "There is an error in your regular expression" + (f": {message}" if message else ".")


def replace_error_message(message=None):
    return "There is an error in your replacement template" + (f": {message}" if message else ".")


class Evaluation(QObject):
    """KoRxxLanguageRequester._runRequest: one evaluator run. finished
    carries the parsed response; a stopped run sends nothing."""

    finished = Signal(dict)

    def __init__(self, language, argv, payload, text, parent=None):
        super().__init__(parent)
        self.language = language
        self.text = text
        self._payload = payload
        self._stopped = False
        self.process = QProcess(self)
        self.process.setProgram(argv[0])
        self.process.setArguments(argv[1:])
        self.process.finished.connect(self._on_finished)
        self.process.errorOccurred.connect(self._on_error)

    def start(self):
        self.process.start()
        self.process.write(self._payload)
        self.process.closeWriteChannel()

    def stop(self):
        self._stopped = True
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)

    def running(self):
        return self.process.state() != QProcess.ProcessState.NotRunning

    def _on_error(self, error):
        if self._stopped or error != QProcess.ProcessError.FailedToStart:
            return
        self._stopped = True
        self.finished.emit({"status": "error", "exception": self.process.errorString()})

    def _on_finished(self, *_args):
        if self._stopped:
            return
        stdout = bytes(self.process.readAllStandardOutput())
        stderr = bytes(self.process.readAllStandardError())
        self.finished.emit(parse_response(self.language, stdout, stderr, self.text))


# The Tools menu entry and the command's description (komodo.p.xul's
# #if WITH_RX menuitem after Watch File, komodo-internal.dtd).
MENU_ANCHOR = "menu_watchThread"
MENU_ITEM = {
    "type": "menuitem",
    "id": "menu_toolsRx",
    "label": "Rx Toolkit",
    "accesskey": "x",
    "command": "cmd_toolsRx",
}
COMMAND_DESCRIPTION = "Tools: Rx Toolkit"


def insert_menu(nodes):
    """menus.json's menubar nodes with Rx Toolkit after Watch File in
    the Tools menu (a copy where changed)."""
    def walk(children):
        result = []
        for child in children:
            if child.get("children"):
                child = dict(child, children=walk(child["children"]))
            result.append(child)
            if child.get("id") == MENU_ANCHOR:
                result.append(MENU_ITEM)
        return result
    return walk(nodes)


def _register_description():
    from qtedit import keybindings
    keybindings.register_description(MENU_ITEM["command"], COMMAND_DESCRIPTION)


_register_description()

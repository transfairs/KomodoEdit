"""Background syntax checking (Komodo's linting).

- LintResult / LintResults: koLintResult and koLintResults, positions
  1-based, columns counted in characters from the line start.
- display / display_clear: lintDisplay.js, the results as the scheme's
  linter_error / linter_warning indicators (DECORATOR_ERROR/_WARNING).
- LintBuffer: lint.js's lintBuffer, one per view: a request after the
  buffer changed waits lintDelay ms, then the language's linter runs on a
  worker thread (koLintService's manager thread: one request at a time,
  a newer one for the same view cancels the older), and only the
  latest request's results are shown.
- The linters themselves are in linters.py.
"""
import concurrent.futures
import itertools
import os

from PySide6.QtCore import QObject, QTimer, Signal

from qtedit import eol
from pyside6_scintilla import colour_from_scintilla

SEV_INFO, SEV_WARNING, SEV_ERROR = 0, 1, 2
DECORATOR_ERROR = 15
DECORATOR_WARNING = 16
MIN_DELAY = 200  # msec

# Default.ksf Indicators (BGR colors as stored there).
INDICATOR_STYLES = {
    DECORATOR_ERROR: {"style": 2, "color": 4483839, "alpha": 255, "outline_alpha": 255, "under": True},
    DECORATOR_WARNING: {"style": 2, "color": 3058909, "alpha": 100, "outline_alpha": 100, "under": True},
}

# lint.js global_pref_observer_topics: a change re-lints the views whose
# language (or a sub-language) is listed; None means every view.
LINT_PREFS = {
    "editUseLinting": None, "lintDelay": None, "lintEOLs": None, "endOfLine": None,
    "lintClearOnTextChange": None,
    "nodejsDefaultInterpreter": ["Node.js", "JavaScript"], "lintWithJSHint": ["JavaScript", "Node.js"],
    "perlDefaultInterpreter": ["Perl"],
    "perl_lintOption": ["Perl"], "perl_lintOption_includeCurrentDirForLinter": ["Perl"],
    "pythonDefaultInterpreter": ["Python", "Django"], "python3DefaultInterpreter": ["Python3", "Django"],
    "lint_python_with_pylint": ["Python", "Django"], "lint_python_with_pep8": ["Python", "Django"],
    "lint_python_with_pyflakes": ["Python", "Django"],
    "lint_python_with_standard_python": ["Python", "Django"],
    "lint_python3_with_standard_python": ["Python3"], "lint_python3_with_pylint3": ["Python3"],
    "lint_python3_with_pep83": ["Python3"], "lint_python3_with_pyflakes3": ["Python3"],
    "pylint_checking_rcfile": ["Python", "Django"], "pep8_checking_rcfile": ["Python", "Django"],
    "pylint3_checking_rcfile": ["Python3"], "pep83_checking_rcfile": ["Python3"],
    "phpDefaultInterpreter": ["PHP"], "phpConfigFile": ["PHP"],
    "rubyDefaultInterpreter": ["Ruby"], "ruby_lintOption": ["Ruby"],
    "pythonExtraPaths": ["Python", "Django"], "python3ExtraPaths": ["Python3"],
    "perlExtraPaths": ["Perl"], "rubyExtraPaths": ["Ruby"], "phpExtraPaths": ["PHP"],
    "sassLinterType": ["Sass"], "sassDefaultInterpreter": ["Sass"],
    "scssLinterType": ["SCSS"], "scssDefaultInterpreter": ["SCSS"],
    "lessLinterType": ["Less"], "lessDefaultInterpreter": ["Less"],
    "lint_css_komodo_parser_enabled": ["CSS", "SCSS", "Less"],
    "lint_coffee_script": ["CoffeeScript"], "lint_typescript": ["TypeScript"],
    "tslintConfigFile": ["TypeScript"], "lint_jsx": ["JSX"],
    "lint_eslint_enabled": ["JavaScript", "Node.js", "JSX"],
    "eslint_binary": ["JavaScript", "Node.js", "JSX"], "eslint_config": ["JavaScript", "Node.js", "JSX"],
    "golangDefaultLocation": ["Go"], "actionScriptDefaultInterpreter": ["ActionScript"],
    "perl_lintOption_perlCriticLevel": ["Perl"], "perlcritic_checking_rcfile": ["Perl"],
    "lintHTMLTidy": ["HTML", "XML", "HTML5"], "lintHTML5Lib": ["HTML5"],
    "defaultHTMLDecl": ["HTML", "XML", "HTML5"], "tidy_errorlevel": ["HTML", "XML", "HTML5"],
    "tidy_accessibility": ["HTML", "XML", "HTML5"], "tidy_configpath": ["HTML", "XML", "HTML5"],
}


class LintResult:
    def __init__(self, description="", severity=SEV_ERROR, line_start=1, column_start=1,
                 line_end=None, column_end=None):
        self.description = description
        self.severity = severity
        self.line_start = line_start
        self.column_start = column_start
        self.line_end = line_start if line_end is None else line_end
        self.column_end = column_start + 1 if column_end is None else column_end

    def key(self):
        return (self.line_start, self.column_start, self.line_end, self.column_end,
                self.severity, self.description)

    def __repr__(self):
        sev = {SEV_ERROR: "ERROR", SEV_WARNING: "WARNING"}.get(self.severity, "INFO")
        return (f"<LintResult {sev} {self.line_start}:{self.column_start}-"
                f"{self.line_end}:{self.column_end} {self.description!r}>")


class LintResults:
    def __init__(self, results=()):
        self.results = []
        for result in results:
            self.add(result)

    def add(self, result):
        """koLintResults.addResult: drop duplicates (several linters can
        report the same thing); overlapping errors and warnings on the
        same lines both become errors."""
        for r in self.results:
            if r.line_start != result.line_start or r.line_end != result.line_end:
                continue
            if r.key() == result.key():
                return
            if r.severity != result.severity and (
                    r.column_end >= result.column_start or result.column_end >= r.column_start):
                r.severity = result.severity = SEV_ERROR
        self.results.append(result)

    def extend(self, results):
        for result in results or ():
            self.add(result)

    def __len__(self):
        return len(self.results)

    def __iter__(self):
        return iter(self.results)

    def num_errors(self):
        return sum(1 for r in self.results if r.severity == SEV_ERROR)

    def num_warnings(self):
        return sum(1 for r in self.results if r.severity == SEV_WARNING)

    def in_line_range(self, first, last):
        """getResultsInLineRange (1-based, inclusive)."""
        return [r for r in self.results if r.line_start <= last and r.line_end >= first]

    def at_position(self, line, column):
        return [r for r in self.results
                if (r.line_start, r.column_start) <= (line, column) <= (r.line_end, r.column_end)]

    def next_result(self, line, column):
        """getNextResult: the next result after (line, column), past one
        spanning it, wrapping around."""
        if not self.results:
            return None
        at_pos = self.at_position(line, column)
        for result in at_pos:
            line, column = result.line_end, result.column_end
        by_line = {}
        for r in self.results:
            for n in range(r.line_start, r.line_end + 1):
                by_line.setdefault(n, []).append(r)
        for r in by_line.get(line, []):
            if r not in at_pos and r.line_start == line and r.column_start >= column:
                return r
        lines = sorted(by_line)
        after = [n for n in lines if n > line] + [n for n in lines if n <= line]
        return by_line[after[0]][0]


def create_add_result(results, text_lines, severity, line_no, description, leading_ws=None,
                      column_start=1):
    """koLintResult.createAddResult: a whole-line result, moved up past
    empty lines (a message about the end of the file)."""
    line_no = min(int(line_no), len(text_lines))
    while line_no > 0 and not text_lines[line_no - 1]:
        line_no -= 1
    if line_no <= 0:
        return
    offset = len(leading_ws) if leading_ws is not None else 0
    results.add(LintResult(description, severity, line_no, column_start, line_no,
                           len(text_lines[line_no - 1]) + 1 - offset))


def mixed_eol_results(text, expected):
    """koLintService._addMixedEOLWarnings: a warning for each run of lines
    that don't end with the document's EOL."""
    lines = text.splitlines(True)
    endings = {eol.EOL_CRLF: "\r\n", eol.EOL_LF: "\n", eol.EOL_CR: "\r"}
    wanted = endings.get(expected)
    mixed = []
    for i, line in enumerate(lines):
        ending = "\r\n" if line.endswith("\r\n") else line[-1:] if line[-1:] in "\r\n" else ""
        if ending and ending != wanted:
            mixed.append(i)
    names = {eol.EOL_CRLF: "CRLF", eol.EOL_LF: "LF", eol.EOL_CR: "CR"}
    results = []
    for _, group in itertools.groupby(enumerate(mixed), lambda p: p[1] - p[0]):
        group = [n for _, n in group]
        start, end = group[0], group[-1]
        results.append(LintResult(
            f"This line does not end with the expected EOL: '{names.get(expected, 'LF')}' "
            "(select View | View EOL Markers)",
            SEV_WARNING, start + 1, 1, end + 1, len(lines[end]) + 1))
    return results


# Display (lintDisplay.js) ----------------------------------------------------

def setup_indicators(ed):
    """The scheme's linter_error/linter_warning indicators (Default.ksf's
    when the scheme has none)."""
    from qtedit import schemes
    scheme = schemes.current(getattr(ed, "prefs", None))
    for name, indicator in (("linter_error", DECORATOR_ERROR), ("linter_warning", DECORATOR_WARNING)):
        indic = scheme.indicator(name)
        if indic is not None:
            style, color, alpha, outline, under = indic
            ed.indicSetStyle(indicator, style)
            ed.indicSetFore(indicator, colour_from_scintilla(int(color)))
            ed.indicSetAlpha(indicator, alpha)
            ed.indicSetOutlineAlpha(indicator, outline)
            ed.indicSetUnder(indicator, under)
            continue
        style = INDICATOR_STYLES[indicator]
        ed.indicSetStyle(indicator, style["style"])
        ed.indicSetFore(indicator, colour_from_scintilla(style["color"]))
        ed.indicSetAlpha(indicator, style["alpha"])
        ed.indicSetOutlineAlpha(indicator, style["outline_alpha"])
        ed.indicSetUnder(indicator, style["under"])


def display_clear(ed):
    for indicator in (DECORATOR_ERROR, DECORATOR_WARNING):
        ed.setIndicatorCurrent(indicator)
        ed.indicatorClearRange(0, ed.length())


def position_at_char(ed, line_pos, chars):
    """SciMoz positionAtChar: `chars` characters on from line_pos."""
    return ed.positionRelative(line_pos, chars) if chars > 0 else line_pos


def display(ed, results):
    """updateDisplayedIndicators over the whole buffer (Komodo limits
    more than 50 results to the visible lines; Scintilla copes)."""
    display_clear(ed)
    if not ed.length():
        return
    line_count = ed.lineCount()
    ranges = set()
    for r in results:
        line_start = r.line_start - 1
        if line_start >= line_count:
            continue
        start = position_at_char(ed, ed.positionFromLine(line_start), r.column_start - 1)
        line_end = min(r.line_end - 1, line_count - 1)
        end = position_at_char(ed, ed.positionFromLine(line_end), r.column_end - 1)
        end = min(end, ed.lineEndPosition(line_end))
        if end > start:
            ranges.add((start, end - start, DECORATOR_ERROR if r.severity == SEV_ERROR
                        else DECORATOR_WARNING))
    for start, length, indicator in sorted(ranges):
        ed.setIndicatorCurrent(indicator)
        ed.indicatorFillRange(start, length)


def tooltip_text(ed, results, pos):
    """The editor tooltip over a result: its descriptions."""
    if results is None or not 0 < pos < ed.length():
        return ""
    line = ed.lineFromPosition(pos)
    line_start = ed.positionFromLine(line)
    chars = ed.countCharacters(line_start, pos) + 1
    return "\n".join(r.description for r in results.in_line_range(line + 1, line + 1)
                     if r.column_start <= chars <= r.column_end)


# Requests (koLintService) -------------------------------------------------------

class LintRequest:
    def __init__(self, rid, text, language, path, cwd, prefs, expected_eol, always):
        self.rid = rid
        self.text = text
        self.language = language
        self.path = path
        self.cwd = cwd
        self.prefs = prefs
        self.expected_eol = expected_eol
        self.always = always
        self.cancelled = False
        # [(start, end, sub-language)] of a UDL buffer, for the HTML
        # aggregator (html_lint.language_segments).
        self.segments = None
        # The current project's base directory (ESLint runs there).
        self.project_dir = None


def passes_generic_check(request):
    """_passesGenericCheck: a "Check syntax for <language>" pref set to
    off turns the language's linting off (the explicit Check Now still
    runs)."""
    name = f"genericLinter:{request.language}"
    if request.language in ("Python3", "HTML5"):
        return True  # _no_longer_generic_languages
    value = request.prefs.get(name)
    return value is None or bool(value)


def run_request(request):
    """koLintService.run for one request: the linter, then mixed EOLs.
    Returns (results, error string)."""
    from qtedit import linters
    linter = linters.linter_for(request.language)
    results = LintResults()
    try:
        if linter is not None and (request.always or passes_generic_check(request)):
            results.extend(linter(request))
        if request.prefs.get("lintEOLs"):
            results.extend(mixed_eol_results(request.text, request.expected_eol))
    except linters.LintError as exc:
        return None, str(exc)
    except Exception as exc:  # an unexpected internal error
        return None, f"unexpected internal error checking with '{request.language}' linter: {exc}"
    return results, None


class _Service(QObject):
    """The manager thread: one worker, requests reported back here."""

    finished = Signal(object, object, object)  # request, results, error string

    def __init__(self):
        super().__init__()
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="lint")

    def add(self, request):
        def work():
            if request.cancelled:
                return
            results, error = run_request(request)
            if not request.cancelled:
                self.finished.emit(request, results, error)
        self._pool.submit(work)


_service = None


def service():
    global _service
    if _service is None:
        _service = _Service()
    return _service


class LintBuffer(QObject):
    """lint.js lintBuffer for one view."""

    results_changed = Signal()  # current_view_lint_results_done

    _ids = itertools.count(1)

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.results = None
        self.error = None
        self.recalculating = False
        self._last_request = None
        self._pending = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._continue_request)
        service().finished.connect(self._report)

    def _prefs(self):
        return self.view.prefs

    def enabled(self):
        return bool(self._prefs().get("editUseLinting"))

    def delay(self):
        delay = int(self._prefs().get("lintDelay") or 0)
        return delay if delay >= MIN_DELAY else MIN_DELAY

    def can_lint(self):
        from qtedit import linters
        return linters.linter_for(self.view.language_name() or "") is not None

    def request(self, reason=""):
        """Lint after lintDelay; a newer request restarts the wait."""
        if not self.enabled():
            return
        if not self._timer.isActive():
            self.recalculating = True
            if self._prefs().get("lintClearOnTextChange") or reason == "language changed":
                self.clear()
        self._timer.start(self.delay())

    def _continue_request(self):
        self.issue()

    def issue(self, always=False):
        """_issueRequest: hand the buffer to the worker."""
        if self._pending is not None:
            self._pending.cancelled = True
        language = self.view.language_name() or ""
        if not self.can_lint():
            return
        path = getattr(self.view, "filepath", None)
        cwd = os.path.dirname(path) if path else None
        request = LintRequest(next(self._ids), self.view.current_text(), language, path, cwd,
                              self._prefs(), eol_of(self.view), always)
        from qtedit import html_lint
        request.segments = html_lint.language_segments(self.view)
        window = self.view.window()
        project_dir = getattr(window, "current_project_dir", None)
        request.project_dir = project_dir() if callable(project_dir) else None
        self._pending = self._last_request = request
        service().add(request)

    def _report(self, request, results, error):
        """reportResults: only the latest request counts."""
        if request is not self._last_request:
            return
        self._pending = None
        self.error = error
        if results is not None:
            self.results = results
            display(self.view, results)
        self.recalculating = False
        self.results_changed.emit()

    def clear(self):
        """_clearResults."""
        self.results = None
        self.error = None
        display_clear(self.view)
        self.results_changed.emit()

    def cancel(self):
        self._timer.stop()
        if self._pending is not None:
            self._pending.cancelled = True
            self._pending = None
        self._last_request = None

    def pref_changed(self, name):
        """lintBuffer.observe."""
        languages = LINT_PREFS.get(name, ()) if name in LINT_PREFS else (
            [name.split(":", 1)[1]] if name.startswith("genericLinter:") else ())
        if name == "editUseLinting":
            if self.enabled():
                self.request("linting preference enabled")
            else:
                self.cancel()
                self.clear()
            return
        if not self.enabled():
            return
        if languages is None or self.view.language_name() in (languages or ()):
            self.request("language changed")


def eol_of(view):
    return {v: k for k, v in eol.SCINTILLA_EOL.items()}.get(view.eOLMode(), eol.EOL_LF)

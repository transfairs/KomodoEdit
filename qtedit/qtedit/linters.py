"""The linters, by language (koLintService's koILinter components).

Each linter takes a lint.LintRequest and returns a list of
lint.LintResult (or raises LintError, the ServerException Komodo shows as
the view's lint error). They run on the lint worker thread.

- Python / Python3 (koPythonLinter): the standard syntax check
  (support/pycompile.py under the configured interpreter), then pyflakes,
  pylint and pep8 (pycodestyle) when their lint_python*_with_* prefs are
  on and the interpreter has them.
- JSON (koJSONLinter): json.loads.
- XML and its dialects (koXMLLinter): well-formedness.
- Perl (perl -cw), Ruby (ruby -wc), PHP (php -l), Bash (bash -n) and Lua
  (luac -p): the interpreters' own checks.
- JavaScript / Node.js: Komodo's bundled JSHint (contrib/jslint/jshint.js,
  or the jshint.js of jshint_linter_specific) under Node.js, with
  jshintOptions; node --check for the syntax.
- CSS, Less, SCSS and Sass (koCSSExLinter): Komodo's own CSS parser
  (codeintel2's css_linter), or lessc and sass when installed.
- HTML and HTML5 (koHTMLLinter, html_lint.py): the style and script
  parts with the CSS and JavaScript linters, the markup with HTML Tidy.
- PHP and the templating languages (template_lint.py): the same
  aggregator, with each template language's own check.
- CoffeeScript, TypeScript, JSX, ESLint and Komodo snippets
  (js_linters.py); Go (gofmt -e), ActionScript (MTASC) and Perl::Critic
  (here).
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import xml.parsers.expat

from qtedit import environ, shell, which
from qtedit.lint import SEV_ERROR, SEV_WARNING, LintResult, LintResults, create_add_result
from qtedit.paths import KOMODO_ROOT

SUPPORT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "support")
PYCOMPILE = os.path.join(SUPPORT_DIR, "pycompile.py")
JSHINT_WRAPPER = os.path.join(SUPPORT_DIR, "jshint_wrapper.js")
JSHINT = os.path.join(KOMODO_ROOT, "contrib", "jslint", "jshint.js")
TIMEOUT = 60  # seconds
_COMPILE_WARNING = re.compile(r"\w*Warning: ")


class LintError(Exception):
    """The linter couldn't run (koLintService's ServerException)."""


def _user_env(prefs):
    return environ.user_environment(prefs)


def _which(name, prefs):
    path = _user_env(prefs).get("PATH", "").split(os.pathsep)
    try:
        return which.which(name, path=path)
    except which.WhichError:
        return None


def _run(argv, cwd=None, env=None, stdin=None):
    """(returncode, stdout, stderr) as text; `stdin` (text) is the
    tool's input. Messages in English, which the parsers expect (bash
    says "Zeile 3" in a German locale)."""
    env = dict(env if env is not None else os.environ)
    env.pop("LANGUAGE", None)
    env["LC_ALL" if env.get("LC_ALL") else "LC_MESSAGES"] = "C.UTF-8"
    stdin_args = ({"input": stdin.encode("utf-8")} if stdin is not None
                  else {"stdin": subprocess.DEVNULL})
    try:
        proc = subprocess.run(argv, cwd=cwd if cwd and os.path.isdir(cwd) else None, env=env,
                              capture_output=True, timeout=TIMEOUT, creationflags=shell.NO_WINDOW,
                              **stdin_args)
    except (OSError, subprocess.SubprocessError) as exc:
        raise LintError(f"Error running {os.path.basename(argv[0])}: {exc}") from exc
    # The parsers expect "\n": tools on Windows end their lines with CRLF.
    return (proc.returncode, proc.stdout.decode("utf-8", "replace").replace("\r\n", "\n"),
            proc.stderr.decode("utf-8", "replace").replace("\r\n", "\n"))


class _TempFile:
    """_localTmpFileName: the buffer in a temporary file ("#" first, so
    pylint's module-name complaints about it can be dropped)."""

    def __init__(self, text, suffix):
        fd, self.path = tempfile.mkstemp(suffix=suffix, prefix="#")
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-8"))

    def __enter__(self):
        return self.path

    def __exit__(self, *exc):
        try:
            os.unlink(self.path)
        except OSError:
            pass


# Python ------------------------------------------------------------------------

class PythonLinter:
    """koPythonLinter's linters for Python (lc "python") or Python3."""

    def __init__(self, language):
        self.language = language
        self.lc = "python3" if language == "Python3" else "python"
        self.suffix = "3" if language == "Python3" else ""

    def interpreter(self, prefs):
        """koAppInfoEx.getExecutableFromPrefs."""
        exe = prefs.get(f"{self.lc}DefaultInterpreter") or ""
        if exe:
            return exe
        return _which(self.lc, prefs) or (None if self.lc == "python3" else _which("python3", prefs))

    def env(self, prefs, cwd=None):
        """_get_fixed_env: <lang>ExtraPaths (and cwd) on PYTHONPATH."""
        env = _user_env(prefs)
        parts = [p for p in (prefs.get(f"{self.lc}ExtraPaths") or "").split(os.pathsep) if p]
        if cwd:
            parts.append(cwd)
        if parts:
            if env.get("PYTHONPATH"):
                parts.append(env["PYTHONPATH"])
            env["PYTHONPATH"] = os.pathsep.join(parts)
        return env

    def __call__(self, request):
        prefs = request.prefs
        python = self.interpreter(prefs)
        results = LintResults()
        if not python:
            return results
        text = request.text
        lines = text.splitlines()
        if prefs.get(f"lint_{self.lc}_with_standard_python"):
            results.extend(self.standard(request, python, lines))
        if not text:
            return results
        if prefs.get(f"lint_{self.lc}_with_pyflakes{self.suffix}"):
            results.extend(self.pyflakes(request, python, lines,
                                         bool(prefs.get(f"lint_{self.lc}_with_standard_python"))))
        if prefs.get(f"lint_{self.lc}_with_pylint{self.suffix}"):
            results.extend(self.pylint(request, python, lines))
        if prefs.get(f"lint_{self.lc}_with_pep8{self.suffix}"):
            results.extend(self.pep8(request, python, lines))
        return results

    def standard(self, request, python, lines):
        """KoPythonCommonLinter: pycompile.py's errors and warnings."""
        with _TempFile(request.text, ".py") as path:
            code, out, err = _run([python, "-u", PYCOMPILE, path], cwd=request.cwd,
                                  env=self.env(request.prefs))
        if code:
            raise LintError(f"Error checking syntax: retval={code}, stderr={err}")
        try:
            dicts = json.loads(out)
        except ValueError as exc:
            raise LintError(f"Error checking syntax: {exc}") from exc
        results = LintResults()
        for d in dicts:
            severity = SEV_ERROR if d["severity"] == "ERROR" else SEV_WARNING
            description = d["description"]
            if d.get("text") is None:  # a compile warning: _parseWarnings
                create_add_result(results, lines, severity, d["lineno"], description)
                continue
            if d.get("offset") is not None:
                description += f" (at column {d['offset']})"
            # "Would be nice to actually underline from the given offset"
            results.add(LintResult(description, severity, d["lineno"], 1, d["lineno"],
                                   len(d["text"].rstrip("\r\n")) + 1))
        return results

    def _module_runs(self, python, module, env):
        code, _out, _err = _run([python, "-c", f"import {module}"], env=env)
        return code == 0

    def pyflakes(self, request, python, lines, standard=False):
        """KoPythonCommonPyflakesChecker (pyflakes from the interpreter).
        Unlike Komodo, compile()'s warnings and (when the standard check
        runs too) syntax errors aren't repeated as pyflakes errors."""
        env = self.env(request.prefs)
        if not self._module_runs(python, "pyflakes", env):
            return []
        with _TempFile(request.text, ".py") as path:
            code, out, err = _run([python, "-m", "pyflakes", path], cwd=request.cwd, env=env)
        results = LintResults()
        # "<file>:<line>:<col>: <message>" (older pyflakes: no column)
        pattern = re.compile(r"^(?:.+?):(\d+):(?:(\d+):)?\s*(.*)")
        for severity, output in ((SEV_ERROR, err), (SEV_WARNING, out)):
            for line in output.splitlines():
                m = pattern.match(line)
                if not m:
                    continue
                line_no = int(m.group(1))
                if not 0 < line_no <= len(lines) or _COMPILE_WARNING.match(m.group(3)):
                    continue
                if standard and severity == SEV_ERROR:
                    continue
                results.add(LintResult(f"pyflakes: {m.group(3)}", severity, line_no, 1, line_no,
                                       len(lines[line_no - 1]) + 1))
        return results

    def _preferred_width(self, prefs, rcfile, disable_re):
        width = int(prefs.get("editAutoWrapColumn") or 0)
        if width <= 0:
            return None
        if rcfile and os.path.exists(rcfile):
            try:
                with open(rcfile, encoding="utf-8", errors="replace") as f:
                    for line in f:
                        if disable_re.match(line) or re.match(r"\s*max-line-length", line):
                            return None
            except OSError:
                pass
        return width

    def pylint(self, request, python, lines):
        """KoPythonCommonPyLintChecker."""
        prefs = request.prefs
        env = self.env(prefs, request.cwd)
        if not self._module_runs(python, "pylint", env):
            return []
        rcfile = prefs.get(f"pylint{self.suffix}_checking_rcfile") or prefs.get("pylint_checking_rcfile")
        args = []
        if rcfile and os.path.exists(rcfile):
            args.append(f"--rcfile={rcfile}")
            check = rcfile
        else:
            default = os.path.expanduser(os.path.join("~", ".pylintrc"))
            check = default if os.path.exists(default) else None
        width = self._preferred_width(prefs, check, re.compile(r"\s*disable\s*=.*?\bC0301\b"))
        if width:
            args.append(f"--max-line-length={width}")
        with _TempFile(request.text, ".py") as path:
            base = os.path.splitext(os.path.basename(path))[0]
            _code, out, _err = _run([python, "-m", "pylint", "-r", "n", "--msg-template",
                                     "{msg_id}: {line},{column}: {msg}"] + args + [path],
                                    cwd=request.cwd, env=env)
        results = LintResults()
        pattern = re.compile(r"^([A-Z])(\d+):\s*(\d+)(?:,\d+)?:\s*(.*)")
        for line in out.splitlines():
            m = pattern.match(line)
            if not m:
                continue
            status, code, line_no, message = m.group(1), m.group(2), int(m.group(3)), m.group(4)
            if status in "EF":
                if code == "0401" and "import '#" in message:
                    continue  # relative imports from the temporary file
                severity = SEV_ERROR
            elif status in "CRW":
                if code == "0103" and f'"{base}"' in message:
                    continue  # the temporary file's module name
                if code == "0406" and 0 < line_no <= len(lines) and re.match(r"^\s*from\s+\.",
                                                                             lines[line_no - 1]):
                    continue
                severity = SEV_WARNING
            else:
                continue
            create_add_result(results, lines, severity, line_no, f"pylint: {status}{code} {message}")
        return results

    def pep8(self, request, python, lines):
        """KoPythonCommonPep8Checker (pep8, now pycodestyle)."""
        prefs = request.prefs
        env = self.env(prefs, request.cwd)
        module = next((m for m in ("pep8", "pycodestyle") if self._module_runs(python, m, env)), None)
        if module is None:
            return []
        rcfile = prefs.get(f"pep8{self.suffix}_checking_rcfile") or prefs.get("pep8_checking_rcfile")
        args = []
        if rcfile and os.path.exists(rcfile):
            args.append(f"--config={rcfile}")
            check = rcfile
        else:
            home = os.path.expanduser("~")
            check = os.path.join(home, ".pep8")
            if not os.path.exists(check):
                check = os.path.join(home, ".config", "pep8")
        width = self._preferred_width(prefs, check, re.compile(r"\s*disable\s*=.*?\bE0?501\b"))
        if width:
            args.append(f"--max-line-length={width}")
        with _TempFile(request.text, ".py") as path:
            code, out, err = _run([python, "-m", module] + args + [path], cwd=request.cwd, env=env)
        if code not in (0, 1):
            raise LintError(f"Error in {module}: {err}")
        results = LintResults()
        pattern = re.compile(r"(?:.*?):(\d+):(\d+):\s*([EW])(\d+)\s+(.*)")
        for line in out.splitlines():
            m = pattern.match(line)
            if m:
                create_add_result(results, lines, SEV_WARNING, int(m.group(1)),
                                  f"pep8: {m.group(3)}{m.group(4)} {m.group(5)}",
                                  column_start=int(m.group(2)))
        return results


# JSON and XML ------------------------------------------------------------------

def lint_json(request):
    """koJSONLinter: the first error json.loads finds."""
    text = request.text
    if not text.strip():
        return []
    try:
        json.loads(text)
    except ValueError as exc:
        line = getattr(exc, "lineno", 1)
        column = getattr(exc, "colno", 1)
        message = getattr(exc, "msg", str(exc))
        lines = text.splitlines() or [""]
        line = min(max(line, 1), len(lines))
        return [LintResult(f"JSON: {message}", SEV_ERROR, line, column, line,
                           max(column + 1, len(lines[line - 1]) + 1))]
    return []


def lint_xml(request):
    """koXMLLinter: the document's well-formedness (expat's first error)."""
    text = request.text
    if not text.strip():
        return []
    parser = xml.parsers.expat.ParserCreate()
    try:
        parser.Parse(text.encode("utf-8"), True)
    except xml.parsers.expat.ExpatError as exc:
        lines = text.splitlines() or [""]
        line = min(max(exc.lineno, 1), len(lines))
        column = exc.offset + 1
        return [LintResult(f"XML: {xml.parsers.expat.ErrorString(exc.code)}", SEV_ERROR,
                           line, column, line, max(column + 1, len(lines[line - 1]) + 1))]
    return []


# Command-line linters ----------------------------------------------------------

def _executable(prefs, pref, *names):
    """koAppInfoEx.getExecutableFromPrefs: the pref'd interpreter, else
    the first of `names` on the user's PATH."""
    exe = prefs.get(pref) or "" if pref else ""
    if exe:
        return exe
    for name in names:
        found = _which(name, prefs)
        if found:
            return found
    return None


def _extra_paths(prefs, pref):
    return [p for p in (prefs.get(pref) or "").split(os.pathsep) if p.strip()]


def run_generic_linter(request, suffix, argv, error_patterns, warning_patterns=(),
                       use_stderr=True):
    """koLintResult.runGenericLinter: the buffer in a temporary file,
    each output line matching a pattern ((line, message) groups) a
    whole-line result."""
    lines = request.text.splitlines()
    with _TempFile(request.text, suffix) as path:
        _code, out, err = _run(argv + [path], cwd=request.cwd, env=_user_env(request.prefs))
    results = LintResults()
    patterns = ([(p, SEV_ERROR) for p in error_patterns]
                + [(p, SEV_WARNING) for p in warning_patterns])
    for line in (err if use_stderr else out).splitlines():
        for pattern, severity in patterns:
            m = pattern.match(line)
            if m:
                create_add_result(results, lines, severity, int(m.group(1)), m.group(2))
                break
    return results


def remove_dash_d_from_shebang(line):
    """RemoveDashDFromShebangLine: a "-d" switch on a "#!...perl" (or
    ruby) line would start the debugger."""
    m = re.match(r"(#!.*?(?:perl|ruby))(.*)$", line, re.I) if line.startswith("#!") else None
    if m is None:
        return line
    tokens = re.split(r"(-\*|- |\s+)", m.group(2))
    out = []
    for token in tokens:
        if token.startswith("-") and len(token) > 1 and not token.startswith("--") and token != "-*":
            kept, i = "-", 1
            while i < len(token):
                c = token[i]
                if c == "d":
                    if token[i + 1:i + 2] == ":":
                        break
                    i += 1
                    continue
                if c in "MmIeEx" or (c == "V" and token[i + 1:i + 2] == ":"):
                    kept += token[i:]
                    break
                kept += c
                i += 1
            token = "" if kept == "-" else kept
        out.append(token)
    return m.group(1) + "".join(out)


def _without_dash_d(text):
    first, sep, rest = text.partition("\n")
    return remove_dash_d_from_shebang(first) + sep + rest


_BEGIN_TO_INIT = re.compile(r"\bBEGIN(?=(?:\s|#.*\n?)*\{)")
_BEGIN_TO_INIT_FASTER = re.compile(r"\bBEGIN(?=\s*\{)")


def perl_warnings_to_results(output, tmp_name, display_name, text):
    """PerlWarnsToLintResults: "<message> at <file> line N" results, all
    warnings when perl still said "syntax OK", else all errors."""
    lines = text.split("\n")
    name = re.escape(tmp_name)
    warn_re = re.compile(rf"(?P<description>.*) at {name} line (?P<line>\d+)(?P<hint>.*)")
    ok_re = re.compile(rf"{name} syntax OK")
    failed_res = [re.compile(rf"Compilation failed in require at {name}"),
                  re.compile(rf"{name} had compilation errors\."),
                  re.compile(r"BEGIN failed--compilation aborted")]
    found, pending = [], []
    saw_ok = saw_bad = False
    for warn in output.splitlines():
        if ok_re.match(warn):
            saw_ok = True
            continue
        m = warn_re.search(warn)
        if not m:
            if any(r.match(warn) for r in failed_res):
                saw_bad = True  # (Komodo glued this onto the last message)
            else:
                pending.append(warn)
            continue
        if any(r.match(warn) for r in failed_res):
            saw_bad = True
            if found:
                continue
        description = "\n".join(pending + [m.group("description") + m.group("hint")])
        pending = []
        line_no = int(m.group("line"))
        if not 0 < line_no <= len(lines):
            continue
        found.append([description.replace(tmp_name, display_name).rstrip("\n"), line_no])
    if pending and found:
        found[-1][0] = "\n".join(pending + [found[-1][0]]).replace(tmp_name, display_name)
    if saw_ok and not saw_bad:
        severity = SEV_WARNING
    elif saw_bad and not saw_ok:
        severity = SEV_ERROR
    else:
        severity = SEV_WARNING if ok_re.search(output) else SEV_ERROR
    results = LintResults()
    for description, line_no in found:
        results.add(LintResult(description, severity, line_no, 1, line_no,
                               len(lines[line_no - 1]) + 1))
    return results


def lint_perl(request):
    """KoPerlCompileLinter: perl -<perl_lintOption> (-cw)."""
    prefs = request.prefs
    perl = _executable(prefs, "perlDefaultInterpreter", "perl")
    if not perl:
        raise LintError("No Perl interpreter could be found for syntax checking.")
    text = _without_dash_d(request.text)
    if prefs.get("perl_lintOption_disableBeginBlocks"):
        begin = _BEGIN_TO_INIT_FASTER if len(text) > 10000 else _BEGIN_TO_INIT
        text = begin.sub("INIT", text)
    argv = [perl]
    for path in _extra_paths(prefs, "perlExtraPaths"):
        argv += ["-I", path]
    if prefs.get("perl_lintOption_includeCurrentDirForLinter"):
        argv += ["-I", "."]
    argv.append("-" + (prefs.get("perl_lintOption") or "cw"))
    with _TempFile(text, ".pl") as path:
        _code, _out, err = _run(argv + [path], cwd=request.cwd, env=_user_env(prefs))
    display = os.path.basename(request.path) if request.path else "-"
    return perl_warnings_to_results(err, path, display, text)


# Perl::Critic (KoPerlCriticLinter) ----------------------------------------------

_perl_critic_status = {}  # perl -> (installed, version)


def perl_critic_status(perl):
    """koPerlInfoEx.isPerlCriticInstalled / getPerlCriticVersion:
    (criticism and Perl::Critic both there, Perl::Critic's version)."""
    if perl not in _perl_critic_status:
        installed, version = False, None
        try:
            code, out, _err = _run([perl, "-Mcriticism", "-MPerl::Critic", "-e",
                                    "print $Perl::Critic::VERSION"])
            installed = code == 0
            m = re.match(r"^(\d+(?:\.\d*)?)", out)
            version = float(m.group(1)) if m else None
        except LintError:
            pass
        _perl_critic_status[perl] = (installed, version)
    return _perl_critic_status[perl]


def _perl_critic_filename_inhibitor(m):
    d = m.groupdict()
    return "%s%s%s ##no critic(RequireFilenameMatchesPackage)%s" % (
        d["package1"], d["baseFileName"], d["space1"], d["space2"])


def lint_perl_critic(request):
    """KoPerlCriticLinter: perl -M"criticism (...)" at the
    perl_lintOption_perlCriticLevel severity, with the
    perlcritic_checking_rcfile profile."""
    prefs = request.prefs
    level = prefs.get("perl_lintOption_perlCriticLevel") or "off"
    if level == "off":
        return []
    perl = _executable(prefs, "perlDefaultInterpreter", "perl")
    if not perl:
        raise LintError("No Perl interpreter could be found for syntax checking.")
    installed, version = perl_critic_status(perl)
    if not installed:
        return []
    version = version or 0
    text = request.text
    base_name = None
    if request.path:
        base = os.path.basename(request.path)
        base_name = os.path.splitext(base)[0]
        if version < 1.5:
            # The copy's name doesn't match the package: tell Perl::Critic.
            munger = re.compile(r"""^\s*(?P<package1>package \s+ (?:[\w\d_]+::)*)
                                     (?P<baseFileName>%s)
                                     (?P<space1>\s*;)
                                     (?P<space2>\s*)
                                     (?P<rest>(?:\#.*)?)$""" % re.escape(base_name),
                                re.MULTILINE | re.VERBOSE)
            text = munger.sub(_perl_critic_filename_inhibitor, text)
        else:
            text = "#line 1 " + base + "\n" + text
    options = prefs.get("perl_lintOption") or "cw"
    if version <= 1.1 or not base_name:
        critic = "-Mcriticism=" + level
    else:
        settings = {"-severity": level, "as-filename": base_name}
        rcfile = prefs.get("perlcritic_checking_rcfile") or ""
        if rcfile and os.path.exists(rcfile):
            settings["-profile"] = rcfile
        critic = "-Mcriticism (" + ", ".join("'%s' => '%s'" % item for item in settings.items()) + ")"
    argv = [perl]
    for path in _extra_paths(prefs, "perlExtraPaths"):
        argv += ["-I", path]
    if "T" in options and prefs.get("perl_lintOption_includeCurrentDirForLinter"):
        argv += ["-I", "."]
    argv += ["-" + options, critic]
    with _TempFile(text, ".pl") as path:
        _code, _out, err = _run(argv + [path], cwd=request.cwd, env=_user_env(prefs))
    display = os.path.basename(request.path) if request.path else "-"
    return perl_warnings_to_results(err, path, display, text)


def lint_ruby(request):
    """KoRubyCompileLinter: ruby -<ruby_lintOption> (-cwT); results on
    whole lines (Komodo narrowed some to the token under ruby's caret)."""
    prefs = request.prefs
    ruby = _executable(prefs, "rubyDefaultInterpreter", "ruby")
    if not ruby:
        raise LintError("Could not find a suitable Ruby interpreter for linting.")
    text = _without_dash_d(request.text)
    argv = [ruby]
    for path in _extra_paths(prefs, "rubyExtraPaths") or ["."]:
        argv += ["-I", path]
    option = prefs.get("ruby_lintOption") or "cw"
    # -T (taint mode) is gone since Ruby 3.2, where it stops the check.
    argv.append("-" + option.replace("T", "") if option.replace("T", "") else "-c")
    with _TempFile(text, ".rb") as path:
        _code, _out, err = _run(argv + [path], cwd=request.cwd, env=_user_env(prefs))
    lines = text.splitlines()
    results = LintResults()
    warning_re = re.compile(r"^(?:.*):(\d+):\s*warning: (.*)")
    error_re = re.compile(r"^(?:.*):(\d+):\s*(.*)")
    for line in err.splitlines():
        m = warning_re.match(line)
        severity = SEV_WARNING
        if not m:
            m, severity = error_re.match(line), SEV_ERROR
        if m:
            create_add_result(results, lines, severity, int(m.group(1)), m.group(2))
    return results


def lint_php_text(request):
    """KoPHPCompileLinter.lint_with_text: php -l on the given text (the
    PHP parts, through the HTML aggregator: template_lint.lint_php)."""
    prefs = request.prefs
    php = _executable(prefs, "phpDefaultInterpreter", "php")
    if not php:
        raise LintError("Could not find a suitable PHP interpreter for linting.")
    argv = [php, "-n", "-d", "display_errors=1", "-d", "display_startup_errors=1",
            "-d", "output_buffering=0", "-d", "xdebug.remote_enable=off",
            "-d", "error_reporting=2047", "-q", "-l"]
    with _TempFile(request.text, ".php") as path:
        _code, out, _err = _run(argv + [path], cwd=request.cwd, env=_user_env(prefs))
    lines = request.text.splitlines()
    results = LintResults()
    for line in out.splitlines():
        if "error" not in line:
            continue
        line = re.sub(r"<.*?>", "", line.strip())
        try:
            line_no = int(line[line.rfind(" ") + 1:])
        except ValueError:
            continue
        if not 0 < line_no <= len(lines):
            continue
        m = re.match(r"(.*?)\bin .*?(\b(?:on|at)\s+line\s+\d+)", line)
        description = " ".join(m.groups()) if m else line
        results.add(LintResult(description, SEV_ERROR, line_no, 1, line_no, len(lines[line_no - 1]) + 1))
    return results


def lint_bash(request):
    """KoBashLinter: bash -n."""
    # Windows: Git's or MSYS2's bash, when on PATH.
    bash = next((b for b in ("/bin/bash", "/bin/sh") if os.path.exists(b)), None) or shutil.which("bash")
    if bash is None:
        return []
    return run_generic_linter(request, ".sh", [bash, "-n"],
                              [re.compile(r".*?:\s+(?:line\s+)?(\d+):\s+(syntax\s+error\b.*)")])


def lint_lua(request):
    """KoLuaLinter: luac -p (nothing without luac)."""
    luac = _executable(request.prefs, None, "luac")
    if not luac:
        return []
    return run_generic_linter(request, ".lua", [luac, "-p"], [re.compile(r".*?:.*?:(\d+)\s*:\s*(.*)")])


def lint_javascript(request):
    """KoJSHintLinter (lintWithJSHint) and the syntax check that stands in
    for Komodo's JavaScript shell (KoJavaScriptLinter): node --check,
    which runs for either pref. JSHint (2.9.5 bundled) predates much of
    current JavaScript: when it fails to parse what node accepts, its
    messages are dropped rather than reported as false errors. Nothing
    without Node.js."""
    prefs = request.prefs
    jshint = bool(prefs.get("lintWithJSHint"))
    if not jshint and not prefs.get("lintJavaScript_SpiderMonkey"):
        return []
    node = _executable(prefs, "nodejsDefaultInterpreter", "node", "nodejs")
    if not node:
        return []
    lines = request.text.splitlines()
    with _TempFile(request.text, ".js") as path:
        code, _out, err = _run([node, "--check", path], cwd=request.cwd, env=_user_env(prefs))
    results = LintResults()
    if code:
        # "<file>:<line>\n<code>\n<caret>\n\nSyntaxError: <message>"
        m_line = re.search(rf"^{re.escape(path)}:(\d+)", err, re.M)
        m_msg = re.search(r"^(\w*Error: .*)$", err, re.M)
        if m_line and m_msg:
            create_add_result(results, lines, SEV_ERROR, int(m_line.group(1)), m_msg.group(1))
        return results
    if jshint:
        results.extend(jshint_results(request, node, lines))
    return results


_STRICT_OPTION = re.compile(r"\bstrict=")
_JSHINT_STOPPING = re.compile(r"Stopping\.\s*\(\d+%\s+scanned")


def jshint_argv(prefs, language):
    """KoJSHintLinter.lint_with_text's command: the jshint.js (the bundled
    one unless jshint_linter_chooser is "specific" and
    jshint_linter_specific exists) and the options."""
    path = JSHINT
    if prefs.get("jshint_linter_chooser") == "specific":
        specific = prefs.get("jshint_linter_specific") or ""
        if specific and os.path.exists(specific):
            path = specific
    options = (prefs.get("jshintOptions") or "").strip()
    argv = [path] + options.split()
    if language == "Node.js" and "node=" not in options:
        argv.append("node=1")
    if not _STRICT_OPTION.search(options) and "globalstrict=" not in options:
        # jshint tests options.strict !== false; otherwise strict is on.
        argv.append("strict=false")
    if "esnext" not in options and "esversion" not in options:
        argv.append("esnext=true")
    return argv


def jshint_results(request, node, lines):
    """JSHint's errors as warnings on their whole line (an empty line's
    go to the first of its run of empty lines, as in Komodo)."""
    argv = jshint_argv(request.prefs, request.language)
    if not os.path.exists(argv[0]):
        return []
    code, out, _err = _run([node, JSHINT_WRAPPER] + argv, cwd=request.cwd,
                           env=_user_env(request.prefs), stdin=request.text)
    try:
        errors = json.loads(out) if not code else []
    except ValueError:
        errors = []
    if any(str(e.get("code") or "").startswith("E") for e in errors):
        return []  # node parsed it, JSHint can't: its syntax is too old
    results = LintResults()
    for error in errors:
        reason = error.get("reason") or ""
        if _JSHINT_STOPPING.search(reason) or not lines:
            continue
        line = min(max(int(error.get("line") or 1), 1), len(lines)) - 1
        if not lines[line]:
            while line > 0 and not lines[line - 1]:
                line -= 1
        results.add(LintResult(reason, SEV_WARNING, line + 1, 1, line + 1, len(lines[line]) + 1))
    return results


def css_parser_results(text, language):
    """KoCommonCSSLintCode.lint_with_text: codeintel2's css_linter
    (codeintel3/css_linter.py) on the text."""
    from qtedit.codeintel3.css_linter import CSSLinter
    lines = text.splitlines()
    results = LintResults()
    for r in CSSLinter().lint(text, language):
        if r.line_start is None:
            create_add_result(results, lines, r.status + 1, len(lines) - 1, r.message)
        else:
            results.add(LintResult(r.message, r.status + 1, r.line_start, r.col_start + 1,
                                   r.line_end, r.col_end + 1))
    return results


def lint_css(request):
    """KoCSSLinter (Komodo's parser, lint_css_komodo_parser_enabled). The
    Mozilla parser Komodo also offered (lint_css_mozilla_parser_enabled,
    on by default) is Gecko's, which qtedit doesn't have; qtedit turns
    Komodo's parser on by default instead (prefs.DEFAULT_PREFS)."""
    if not request.prefs.get("lint_css_komodo_parser_enabled", False):
        return []
    return css_parser_results(request.text, request.language)


_LESS_ERROR = re.compile(r"^.*?Error:\s*(.*?)\s+in\s+.*?\s+on\s+line\s+(\d+),\s+column\s+(\d+)")
_LESS_ERROR_OLD = re.compile(r"^.*?Error:\s*(.*?)\s+on\s+line\s+(\d+)\s+in\s")  # older versions


def lint_less(request):
    """KoLessLinter: lessLinterType none, builtin (Komodo's CSS parser)
    or path: lessc (lessDefaultInterpreter, else on the PATH) under node,
    else the parser. Komodo then switched the pref to builtin; qtedit
    leaves the pref alone."""
    prefs = request.prefs
    kind = prefs.get("lessLinterType", "path")
    if kind == "none":
        return []
    lessc = _executable(prefs, "lessDefaultInterpreter", "lessc") if kind != "builtin" else None
    node = _executable(prefs, "nodejsDefaultInterpreter", "node", "nodejs") if lessc else None
    if not (lessc and node):
        return css_parser_results(request.text, "Less")
    with _TempFile(request.text, ".less") as path:
        _code, _out, err = _run([node, lessc, "--no-color", path], cwd=request.cwd,
                                env=_user_env(prefs))
    return less_output_results(err, request.text)


def less_output_results(output, text):
    lines = text.splitlines()
    results = LintResults()
    for line in output.splitlines():
        m = _LESS_ERROR.match(line)
        if m:
            create_add_result(results, lines, SEV_ERROR, int(m.group(2)), m.group(1),
                              column_start=int(m.group(3)))
            continue
        m = _LESS_ERROR_OLD.match(line)
        if m:
            create_add_result(results, lines, SEV_ERROR, int(m.group(2)), m.group(1))
    return results


_SASS_RUBY_LINE = re.compile(r"^\s*on line (\d+) of (.*)$")
_SASS_RUBY_ERROR = re.compile(r"^(?:Syntax )?[eE]rror:\s*(.*)$")
_SASS_RUBY_WARNING = re.compile(r"^WARNING on line (\d+) of (.*)$")
# Dart Sass, today's sass: "Error: <message>" ... "  <file> <line>:<col>  root stylesheet"
_SASS_DART_LOCATION = re.compile(r"^\s+\S.*?\s(\d+):(\d+)\s+\S")


def sass_output_results(output, text, cmd):
    """KoSCSSCommonLinter's parsing of Ruby Sass's messages, and Dart
    Sass's (Error:/Warning: with a "<file> <line>:<column>" line after
    the code excerpt)."""
    lines = text.splitlines()
    results = LintResults()
    out_lines = output.splitlines()
    prev = ""
    pending = None  # Dart Sass: (severity, message) until its location line
    for i, line in enumerate(out_lines):
        w = _SASS_RUBY_WARNING.match(line)
        if w:
            message = out_lines[i + 1].strip() if i + 1 < len(out_lines) else ""
            create_add_result(results, lines, SEV_WARNING, int(w.group(1)), f"{cmd}: {message}")
        m = _SASS_RUBY_LINE.match(line)
        if m:
            m2 = _SASS_RUBY_ERROR.match(prev)
            severity, message = (SEV_ERROR, m2.group(1)) if m2 else (SEV_WARNING, prev)
            create_add_result(results, lines, severity, int(m.group(1)), f"{cmd}: {message}")
            pending = None
            continue
        if line.startswith("Error: "):
            pending = (SEV_ERROR, line[len("Error: "):])
        elif line.startswith("Warning: ") or line.startswith("Deprecation Warning"):
            pending = (SEV_WARNING, line.split(": ", 1)[-1])
        elif pending is not None:
            d = _SASS_DART_LOCATION.match(line)
            if d:
                create_add_result(results, lines, pending[0], int(d.group(1)), f"{cmd}: {pending[1]}",
                                  column_start=int(d.group(2)))
                pending = None
        if not w:
            prev = line
    return results


def _lint_sass(request, cmd, language):
    """KoSCSSLinter / KoSassLinter: <cmd>LinterType none, builtin
    (Komodo's CSS parser) or path: the sass command (Ruby Sass's scss
    and sass -c, or Dart Sass's sass), else the parser."""
    prefs = request.prefs
    kind = prefs.get(f"{cmd}LinterType", "path")
    if kind == "none":
        return []
    exe = None
    if kind != "builtin":
        exe = _executable(prefs, f"{cmd}DefaultInterpreter", cmd, "sass")
    if not exe:
        return css_parser_results(request.text, language)
    _code, out, _err = _run([exe, "--version"], env=_user_env(prefs))
    dart = bool(re.match(r"^\d+\.\d+", out.strip())) and "Ruby" not in out
    suffix = ".sass" if language == "Sass" else ".scss"
    with _TempFile(request.text, suffix) as path:
        if dart:
            argv = [exe, "--no-source-map", "--no-unicode", "--load-path", request.cwd or ".", path]
        else:
            argv = [exe, "-I", request.cwd or ".", "-c", path]
        _code, _out, err = _run(argv, cwd=request.cwd, env=_user_env(prefs))
    return sass_output_results(err, request.text, cmd)


def lint_scss(request):
    return _lint_sass(request, "scss", "SCSS")


def lint_sass(request):
    return _lint_sass(request, "sass", "Sass")


# Go (KoGolangLinter) -----------------------------------------------------------

_GO_ERROR = re.compile(r"^(.*?):(\d+):(\d+):\s*(.*)")
_GO_PROBLEM_TOKEN = re.compile(r"found\s+'.*?'\s+((?:\".*?\")|\S+)")


def gofmt_executable(prefs):
    """The gofmt next to the go of golangDefaultLocation (else on PATH)."""
    go = _executable(prefs, "golangDefaultLocation", "go")
    if not go:
        return None
    gofmt = go[:-4] + "fmt.exe" if go.lower().endswith(".exe") else go + "fmt"
    return gofmt if os.path.exists(gofmt) else None


def gofmt_results(err, tmp_name):
    results = LintResults()
    for line in err.splitlines():
        m = _GO_ERROR.match(line)
        if not m or tmp_name not in m.group(1):
            continue
        line_no, column = int(m.group(2)), int(m.group(3))
        description = m.group(4)
        token = _GO_PROBLEM_TOKEN.search(description)
        column_end = column + (len(token.group(1)) if token else 1)
        results.add(LintResult(description, SEV_ERROR, line_no, column, line_no, column_end))
    return results


def lint_go(request):
    """KoGolangLinter: gofmt -e's syntax errors."""
    gofmt = gofmt_executable(request.prefs)
    if not gofmt:
        return []
    with _TempFile(request.text, ".go") as path:
        _code, _out, err = _run([gofmt, "-e", path], cwd=request.cwd, env=_user_env(request.prefs))
    return gofmt_results(err, path) if err else []


# ActionScript (koActionScriptLinter) ----------------------------------------------

_AS_WARNING = re.compile(r"(?P<fileName>.*?):(?P<lineNum>\d+): (?:characters (?P<rangeStart>\d+)"
                         r"-(?P<rangeEnd>\d+))\s*:\s*(?P<message>.*)")


def actionscript_results(output, filename, text, status):
    """ActionScriptWarnsToLintResults: MTASC's messages about the file,
    warnings when it compiled, else errors."""
    severity = SEV_WARNING if status == 0 else SEV_ERROR
    lines = text.splitlines()
    results = LintResults()
    for warn in output.splitlines():
        m = _AS_WARNING.search(warn)
        if not m or m.group("fileName") != filename:
            continue
        line_no = int(m.group("lineNum"))
        if m.group("rangeStart") and m.group("rangeEnd"):
            start, end = int(m.group("rangeStart")) + 1, int(m.group("rangeEnd")) + 1
        else:
            start = 1
            end = len(lines[line_no - 1]) + 1 if 0 < line_no <= len(lines) else 2
        results.add(LintResult(m.group("message"), severity, line_no, start, line_no, end))
    return results


def lint_actionscript(request):
    """koActionScriptLinter: mtasc -strict (actionScriptDefaultInterpreter)
    on a copy in the file's directory, so its classes resolve."""
    text = request.text
    mtasc = request.prefs.get("actionScriptDefaultInterpreter") or ""
    if not mtasc:
        first = text.splitlines()[0] if text.splitlines() else ""
        return [LintResult("Can't find an ActionScript interpreter", SEV_WARNING,
                           1, 1, 1, 1 + len(first))]
    cwd = request.cwd
    tmp_path = None
    if cwd:
        tmp_path = os.path.join(cwd, "tmp_ko_aslint_qtedit.as")
        try:
            with open(tmp_path, "wb") as f:
                f.write(text.encode("utf-8"))
        except OSError:
            tmp_path = None
    if tmp_path is None:
        fd, tmp_path = tempfile.mkstemp(suffix=".as")
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-8"))
        cwd = os.path.dirname(tmp_path)
    try:
        name = os.path.basename(tmp_path)
        code, _out, err = _run([mtasc, "-strict", name], cwd=cwd, env=_user_env(request.prefs))
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
    return actionscript_results(err, name, text, code)


def _js_linters():
    from qtedit import js_linters
    return js_linters


def _all_of(*linters):
    """The terminal linters of one language, merged (koLintService's
    aggregation of a language's "&type=" linters)."""
    def lint(request):
        results = LintResults()
        for linter in linters:
            results.extend(linter(request) or [])
        return results
    return lint


_LINTERS = {
    "Python": PythonLinter("Python"),
    "Python3": PythonLinter("Python3"),
    "JSON": lint_json,
    "XML": lint_xml,
    "XSLT": lint_xml,
    "XUL": lint_xml,
    "MXML": lint_xml,
    "Perl": _all_of(lint_perl, lint_perl_critic),
    "Ruby": lint_ruby,
    "PHP": lambda request: _template_lint().lint_php(request),
    "Bash": lint_bash,
    "Lua": lint_lua,
    "JavaScript": _all_of(lint_javascript, lambda r: _js_linters().lint_eslint(r)),
    "Node.js": _all_of(lint_javascript, lambda r: _js_linters().lint_eslint(r)),
    "JSX": _all_of(lambda r: _js_linters().lint_jsxhint(r), lambda r: _js_linters().lint_eslint(r)),
    "CoffeeScript": lambda r: _js_linters().lint_coffeescript(r),
    "TypeScript": lambda r: _js_linters().lint_typescript(r),
    "Komodo Snippet": lambda r: _js_linters().lint_snippet(r),
    "Go": lint_go,
    "ActionScript": lint_actionscript,
    "CSS": lint_css,
    "Less": lint_less,
    "SCSS": lint_scss,
    "Sass": lint_sass,
    "HTML": lambda request: _html_lint().lint_html(request),
    "HTML5": lambda request: _html_lint().lint_html(request),
}


def _template_linter(language):
    return lambda request: _template_lint().DOCUMENT_LINTERS[language](request)


for _language in ("Django", "Mason", "TemplateToolkit", "RHTML", "EJS", "JSERB", "epMojo",
                  "XBL", "AngularJS"):
    _LINTERS[_language] = _template_linter(_language)


def _template_lint():
    from qtedit import template_lint
    return template_lint


def _html_lint():
    from qtedit import html_lint
    return html_lint


def linter_for(language):
    return _LINTERS.get(language)

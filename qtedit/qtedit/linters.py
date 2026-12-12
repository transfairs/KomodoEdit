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
"""
import json
import os
import re
import subprocess
import tempfile
import xml.parsers.expat

from qtedit import environ, which
from qtedit.lint import SEV_ERROR, SEV_WARNING, LintResult, LintResults, create_add_result

SUPPORT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "support")
PYCOMPILE = os.path.join(SUPPORT_DIR, "pycompile.py")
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


def _run(argv, cwd=None, env=None):
    """(returncode, stdout, stderr) as text."""
    try:
        proc = subprocess.run(argv, cwd=cwd if cwd and os.path.isdir(cwd) else None, env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT)
    except (OSError, subprocess.SubprocessError) as exc:
        raise LintError(f"Error running {os.path.basename(argv[0])}: {exc}") from exc
    return (proc.returncode, proc.stdout.decode("utf-8", "replace"),
            proc.stderr.decode("utf-8", "replace"))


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


_LINTERS = {
    "Python": PythonLinter("Python"),
    "Python3": PythonLinter("Python3"),
    "JSON": lint_json,
    "XML": lint_xml,
    "XSLT": lint_xml,
    "XUL": lint_xml,
    "XBL": lint_xml,
}


def linter_for(language):
    return _LINTERS.get(language)

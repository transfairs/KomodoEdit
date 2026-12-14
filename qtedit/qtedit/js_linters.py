"""The linters of the JavaScript family that run external tools
(src/lint/koJavaScriptLinter.py, koESLintLinter.py) and of Komodo
snippets (src/udl/skel/KomodoSnippet).

- CoffeeScript: coffee -c -p (pref lint_coffee_script).
- JSX: jsxhint --reporter=unix (pref lint_jsx).
- TypeScript: tslint, with tslintConfigFile (pref lint_typescript).
- ESLint, for JavaScript, Node.js and JSX (pref lint_eslint_enabled):
  node_modules/.bin/eslint of the project (or the file's directory),
  else the eslint_binary pref, else eslint on PATH; with the
  directory's .eslintrc.{js,yml,json}, else the eslint_config pref.
- Komodo Snippet: the snippet turned into JavaScript (text into
  __ViewO.push('...') calls, <%= x %> into __ViewO.push(x)) for the
  JavaScript linter, and a missing "%>".

Differences from Komodo: ESLint also takes a flat config
(eslint.config.js/.mjs/.cjs, ESLint 9) next to the .eslintrc files.
Komodo's snippet linter never got past "<%=" and "<%#" (it stayed in the
text state); here they are an emitted expression and a comment, as the
snippet syntax means them.
"""
import json
import os
import re
import sys

from qtedit.lint import SEV_ERROR, SEV_INFO, SEV_WARNING, LintResult, LintResults, create_add_result


def _linters():
    from qtedit import linters
    return linters


def _tool(prefs, name):
    """which.which(name) on the user's PATH; the .cmd wrapper on Windows."""
    exe = _linters()._which(name, prefs)
    if exe and sys.platform.startswith("win") and os.path.exists(exe + ".cmd"):
        exe += ".cmd"
    return exe


_LINE_COLUMN = re.compile(r"^[^:]+:(\d+):(\d+): ([^\r\n]+)")
_TSLINT = re.compile(r"^.+?\[(\d+),\s+(\d+)\]:\s+([^\r\n]+)")


def tool_output_results(output, text, ptn):
    """"<file>:<line>:<column>: <message>" lines (or tslint's
    "<file>[<line>, <column>]: <message>") as errors from the column to
    the end of the line."""
    lines = text.splitlines()
    results = LintResults()
    for line in output.splitlines():
        m = ptn.match(line)
        if m:
            line_no, column = int(m.group(1)), int(m.group(2))
            create_add_result(results, lines, SEV_ERROR, line_no,
                              "%s (on column %d)" % (m.group(3), column), column_start=column)
    return results


def _run_tool(request, pref, tool, suffix, argv_for, use_stderr, ptn):
    linters = _linters()
    if not request.text or not request.prefs.get(pref):
        return []
    exe = _tool(request.prefs, tool)
    if not exe:
        return []
    with linters._TempFile(request.text, suffix) as path:
        try:
            _code, out, err = linters._run(argv_for(exe, path), cwd=request.cwd)
        except linters.LintError:
            return []
    return tool_output_results(err if use_stderr else out, request.text, ptn)


def lint_coffeescript(request):
    """KoCoffeeScriptLinter: coffee's compile errors (stderr)."""
    return _run_tool(request, "lint_coffee_script", "coffee", ".coffee",
                     lambda exe, path: [exe, "-c", "-p", path], True, _LINE_COLUMN)


def lint_jsxhint(request):
    """KoJSXLinter: jsxhint's report (stdout)."""
    return _run_tool(request, "lint_jsx", "jsxhint", ".jsx",
                     lambda exe, path: [exe, "--reporter=unix", path], False, _LINE_COLUMN)


def lint_typescript(request):
    """KoTypeScriptLinter: tslint's report (stdout)."""
    config = request.prefs.get("tslintConfigFile") or ""

    def argv(exe, path):
        return [exe, "-c", config, path] if config else [exe, path]
    return _run_tool(request, "lint_typescript", "tslint", ".ts", argv, False, _TSLINT)


# ESLint -------------------------------------------------------------------------

ESLINT_CONFIGS = (".eslintrc.js", ".eslintrc.yml", ".eslintrc.json",
                  "eslint.config.js", "eslint.config.mjs", "eslint.config.cjs")


def eslint_executable(prefs, cwd):
    local = os.path.join(cwd, "node_modules", ".bin",
                         "eslint.cmd" if sys.platform.startswith("win") else "eslint")
    if os.path.exists(local):
        return local
    exe = prefs.get("eslint_binary") or ""
    if exe and os.path.exists(exe):
        return exe
    return _linters()._which("eslint", prefs)


def eslint_config(prefs, cwd):
    for name in ESLINT_CONFIGS:
        path = os.path.join(cwd, name)
        if os.path.exists(path):
            return path
    config = prefs.get("eslint_config") or ""
    return config if config and os.path.isfile(config) else None


def eslint_results(output):
    """The messages of ESLint's JSON report."""
    try:
        messages = json.loads(output)[0]["messages"]
    except (ValueError, LookupError, TypeError):
        return None
    results = LintResults()
    for message in messages:
        line = message.get("line") or 1
        column = message.get("column") or 1
        if "endColumn" in message:
            column_end = message["endColumn"]
        else:
            if column > 1:
                column -= 1
            column_end = column + 1
        line_end = message.get("endLine", line)
        severity = {2: SEV_ERROR, 1: SEV_WARNING}.get(message.get("severity"), SEV_INFO)
        description = message.get("message", "")
        if message.get("ruleId") is not None:
            description = "%s: %s" % (message["ruleId"], description)
        results.add(LintResult(description, severity, line, column, line_end, column_end))
    return results


def lint_eslint(request):
    """KoEsLintLinter: the buffer through ESLint (stdin), in the
    project's base directory, else the file's."""
    linters = _linters()
    prefs = request.prefs
    if not prefs.get("lint_eslint_enabled"):
        return []
    cwd = getattr(request, "project_dir", None) or request.cwd
    if not cwd:
        return []
    exe = eslint_executable(prefs, cwd)
    config = eslint_config(prefs, cwd) if exe else None
    if not config:
        return []
    filename = request.path or os.path.join(cwd, "untitled.js")
    argv = [exe, "--no-color", "--format", "json", "--config", config,
            "--stdin", "--stdin-filename", filename]
    try:
        _code, out, _err = linters._run(argv, cwd=cwd, env=linters._user_env(prefs),
                                        stdin=request.text)
    except linters.LintError:
        return []
    return eslint_results(out) or []


# Komodo Snippet -----------------------------------------------------------------

_non_newline = re.compile(r"[^\r\n]")


def _escape_verbatim(s):
    return s.replace("\\", "\\\\").replace("'", "\\'")


def _add_verbatim(pieces, s):
    for line in s.splitlines(True):
        lead = line.splitlines()[0] if line.splitlines() else ""
        nl = line[len(lead):]
        if lead:
            piece = "__ViewO.push('" + _escape_verbatim(lead)
            piece += ("\\n');" + nl) if nl else "');"
            pieces.append(piece)
        elif nl:
            pieces.append(nl)


TEXT, EMIT, CODE, COMMENT = 0, 1, 2, 3


def snippet_javascript(text):
    """(the snippet as JavaScript, [(line, message)] of the snippet's own
    problems), lines kept."""
    pieces = ["var __ViewO = []; "]
    problems = []
    i, state, line_no = 0, TEXT, 1
    have_js = False
    lim = len(text)
    while i < lim:
        if state == TEXT:
            idx = text.find("<%", i)
            bit = text[i:] if idx == -1 else text[i:idx]
            line_no += bit.count("\n")
            _add_verbatim(pieces, bit)
            if idx == -1:
                break
            c = text[idx + 2:idx + 3]
            if c == "%":  # "<%%": a literal "<%"
                pieces.append("__ViewO.push('<%');")
                i = idx + 3
                continue
            if c in ("=", "#"):
                state = EMIT if c == "=" else COMMENT
                i = idx + 3
                pieces.append("   ")
            else:
                state = CODE
                i = idx + 2
                pieces.append("  ")
            have_js = have_js or state != COMMENT
        else:
            idx = text.find("%>", i)
            while idx > i and text[idx - 1] == "%":  # "%%>": a literal "%>"
                idx = text.find("%>", idx + 2)
            bit = text[i:] if idx == -1 else text[i:idx]
            line_no += bit.count("\n")
            if state == EMIT:
                pieces.append("__ViewO.push(%s);" % bit)
            elif state == CODE:
                pieces.append(bit)
            else:
                pieces.append(_non_newline.sub(" ", bit))
            pieces.append("  ")
            if idx == -1:
                problems.append((line_no, "Missing closing '%>'"))
                break
            i = idx + 2
            state = TEXT
    return ("".join(pieces) if have_js else ""), problems


def lint_snippet(request):
    """KoKomodoSnippetLinter."""
    linters = _linters()
    javascript, problems = snippet_javascript(request.text)
    lines = request.text.splitlines()
    results = LintResults()
    for line_no, message in problems:
        create_add_result(results, lines, SEV_ERROR, line_no, message)
    if javascript:
        sub = _SnippetRequest(request, javascript)
        results.extend(linters.lint_javascript(sub))
    return results


class _SnippetRequest:
    def __init__(self, request, text):
        self.__dict__.update(request.__dict__)
        self.text = text
        self.language = "JavaScript"

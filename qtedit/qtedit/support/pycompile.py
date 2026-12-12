"""Compile a Python file and print its syntax errors and warnings as JSON.

    python pycompile.py <filename>

Komodo's support/python/pycompile.py and py3compile.py, for qtedit's
standard Python syntax check (linters.py): tabnanny's ambiguous
indentation and the compile() SyntaxError, plus the warnings compiling
gives (SyntaxWarning, DeprecationWarning ...), each as
{"description", "lineno", "offset", "severity", "text"}. Warnings are
caught for the checked file only (Komodo parsed stderr, so warnings
about its own script ended up on the user's lines). Runs under the
interpreter being checked for, Python 2.7 or 3.
"""
import json
import sys
import warnings


def check(filename):
    with open(filename, "rb") as f:
        data = f.read()
    try:
        source = data.decode("utf-8")
    except UnicodeDecodeError:
        source = data.decode("latin-1")
    source = source.replace("\r\n", "\n") + "\n"
    results = []

    try:
        import tabnanny
        tabnanny.verbose = 0
        try:
            from StringIO import StringIO
        except ImportError:
            from io import StringIO
        out = StringIO()
        old_stdout, old_stderr = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = out, StringIO()  # its tokenize errors: compile() reports them
        try:
            tabnanny.check(filename)
        except (Exception, SystemExit):  # its errprint exits on tokenize errors
            pass
        finally:
            sys.stdout, sys.stderr = old_stdout, old_stderr
        for line in out.getvalue().splitlines():
            # "<file> <line> '<content>'"
            parts = line[len(filename):].strip().split(" ", 1)
            if line.startswith(filename) and parts and parts[0].isdigit():
                results.append({"description": "Ambiguous indentation (mixed tabs and spaces?)",
                                "lineno": int(parts[0]), "offset": None, "severity": "WARNING",
                                "text": parts[1].strip("'") if len(parts) > 1 else ""})
    except ImportError:
        pass

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            compile(source, filename, "exec")
        except SyntaxError as ex:
            text = ex.text or ""
            offset = ex.offset
            if "\n" in text.rstrip("\n"):
                lines = text.splitlines(True)
                for line in lines[:-1]:
                    offset = offset - len(line) if offset is not None else None
                text = lines[-1]
            tab_error = getattr(__builtins__, "TabError", None) if not isinstance(__builtins__, dict) \
                else __builtins__.get("TabError")
            results.append({"description": "%s: %s" % (ex.__class__.__name__, ex.msg),
                            "lineno": ex.lineno or 1, "offset": offset,
                            "severity": "WARNING" if tab_error and isinstance(ex, tab_error) else "ERROR",
                            "text": text})
    for warning in caught:
        if warning.filename != filename:
            continue
        results.append({"description": "%s: %s" % (warning.category.__name__, warning.message),
                        "lineno": warning.lineno or 1, "offset": None, "severity": "WARNING",
                        "text": None})
    return results


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.stderr.write("usage: pycompile.py <filename>\n")
        sys.exit(2)
    sys.stdout.write(json.dumps(check(sys.argv[1])))

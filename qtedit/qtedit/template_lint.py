"""The linters of the templating languages and the HTML-based UDL
languages: src/lint/koPHPLinter.py and the koILinter classes in
src/udl/skel/*/components/*_UDL_Language.py.

Each one runs the HTML aggregator (html_lint.HTMLAggregator) over the
document with its own template patterns (TPLInfo), language mapping
(udlMapping) or start check, and gives the aggregator its own linter
for the template language's text (Komodo's lint_with_text):

  PHP              php -l on the PHP text
  Django           the template through Django, in the user's Python
  Mason            the Perl parts through perl -c, plus Mason's own
                   block tag checks
  TemplateToolkit  [% PERL %] blocks through perl -c
  RHTML            the Ruby parts through ruby -c
  EJS, JSERB,      no check of their own: their JavaScript, Ruby or
  epMojo           Perl parts go to that language's linter
  XBL              the JavaScript of handlers and methods, without
                   "return not in function" complaints

XUL and MXML are plain XML well-formedness checks (KoGenericXMLLinter),
AngularJS is HTML Tidy in HTML5 mode (KoAngularJSLinter).

Differences from Komodo: Django runs in the Python 3 of the prefs (or
on PATH); Komodo tried Python 2 first. Without a settings.py (Komodo
failed with an exception there) or without Django in that Python (a
traceback as the message in Komodo) the template part goes unchecked.
The Rails check for RHTML looks at the path only.
"""
import os
import re

from qtedit.lint import SEV_ERROR, SEV_WARNING, LintResult, LintResults

_non_newline = re.compile(r"[^\r\n]")


def _space_out(markup):
    return _non_newline.sub(" ", markup)


class _TextRequest:
    """A sub-request with other text (the request's own fields kept)."""

    def __init__(self, request, text):
        self.__dict__.update(request.__dict__)
        self.text = text


def _aggregate(request, lang="HTML", **kwargs):
    from qtedit.html_lint import HTMLAggregator, sub_linter
    return HTMLAggregator(lang, kwargs.pop("linter_for", sub_linter)).lint(request, **kwargs)


def _reset_lines(results, text):
    """_resetLines: no result past the end of its line in the template."""
    lines = text.splitlines()
    fixed = LintResults()
    for result in results or ():
        if 0 < result.line_end <= len(lines):
            target = lines[result.line_end - 1]
            if result.column_end > len(target):
                result.column_end = len(target)
        fixed.add(result)
    return fixed


# PHP ----------------------------------------------------------------------------

PHP_TPL = ("PHP", re.compile(r"<\?(?:php\s+echo\b[^_]|=)", re.IGNORECASE | re.DOTALL),
           re.compile(r"\?>\s*\Z", re.DOTALL))


def lint_php(request):
    """KoPHPCompileLinter.lint: the HTML aggregator, with php -l for the
    PHP text (which gets all of the PHP, emitters included)."""
    from qtedit import linters
    if not getattr(request, "segments", None):
        return linters.lint_php_text(request)
    return _aggregate(request, TPLInfo=PHP_TPL)


# Django -------------------------------------------------------------------------

def _is_settings_in(directory):
    return os.path.exists(os.path.join(directory, "settings.py"))


def django_settings_dir(directory):
    """_walkUpDir: the directory with settings.py at or above `directory`,
    or in a sibling of one of them; at most ten levels up."""
    if not directory:
        return None
    if _is_settings_in(directory):
        return directory
    count = 10
    while True:
        parent = os.path.dirname(directory)
        if not parent or parent == directory:
            return None
        if _is_settings_in(parent):
            return parent
        try:
            siblings = os.listdir(parent)
        except OSError:
            siblings = []
        for name in siblings:
            sibling = os.path.join(parent, name)
            if sibling != directory and _is_settings_in(sibling):
                return sibling
        directory = parent
        count -= 1
        if count <= 0:
            return None


_django_simple_matchers = {
    "Empty block tag": r"\{\%\s*\%\}",
    "Empty variable tag": r"\{\{\s*\}\}",
}
_django_contextual_matchers = {
    r"Invalid block tag:\s*'(.*?)'": r"\{\%%\s*(%s).*?\%%\}",
    r"Invalid filter:\s+'(.*?)'": r"\|(%s)",
    r"(\S+) requires \d+ arguments?, \d+ provided": r"\{\{\s*(.*?\|%s)",
    r"Variables and attributes may not begin with underscores: '(.*?)'": r"\{\{\s*(%s)",
    r"<ExtendsNode: extends \"(.*?)\"> must be the first tag in the template":
        r"""(\{%%\s*extends\s*["']%s["'])""",
}


def _django_simple(ptn, text, result):
    regex = re.compile(ptn)
    m = regex.search(text)
    if not m:
        return False
    lines = re.split(r"\r?\n", text[:m.end()])
    m = regex.search(lines[-1])
    if not m:
        return False
    result.line_start = result.line_end = len(lines)
    result.column_start, result.column_end = m.start() + 1, m.end() + 1
    return True


def _django_contextual(template, arg, text, result):
    regex = re.compile(template % (re.escape(arg),))
    m = regex.search(text)
    if not m:
        return False
    lines = text[:m.end()].splitlines()
    m = regex.search(lines[-1])
    if not m:
        return False
    result.line_start = result.line_end = len(lines)
    result.column_start, result.column_end = m.start(1) + 1, m.end(1) + 1
    return True


def _django_duplicate_extends(message, text, result):
    if "'extends' cannot appear more than once in the same template" not in message:
        return False
    m = re.compile(r"\{\%\s*extends\b.*?\%\}.*?(\{\%\s*extends\b)", re.DOTALL).search(text)
    if not m:
        return False
    start, end = m.span(1)
    before_lines = text[:start].splitlines()
    num_before = len(before_lines)
    lines = text.splitlines()
    if len(before_lines[-1]) < len(lines[num_before - 1]):
        result.line_start = result.line_end = num_before
        result.column_start = len(before_lines[-1]) + 1
    else:
        result.line_start = result.line_end = num_before + 1
        result.column_start = 1
    result.column_end = result.column_start + end - start
    return True


def django_result(text, message):
    """_buildResult: Django's message at the template part it names, else
    on the last line with text."""
    lines = text.splitlines()
    result = LintResult(message, SEV_ERROR, 1, 1, 1, 1)
    m = re.match(r"TemplateSyntaxError:\s*(.*)\n", message)
    if m:
        message = m.group(1)
        for error_type, ptn in _django_simple_matchers.items():
            if error_type in message and _django_simple(ptn, text, result):
                return result
        for raw_ptn, template in _django_contextual_matchers.items():
            m = re.search(raw_ptn, message)
            if m and _django_contextual(template, m.group(1), text, result):
                return result
        if _django_duplicate_extends(message, text, result):
            return result
        m = re.search(r"Could not parse the remainder: '(.*?)' from '(.*?)'", message)
        if m:
            part2 = m.group(1)
            part1 = m.group(2)[:-len(part2)] if part2 else m.group(2)
            if _django_contextual(r"%s(%%s)" % (re.escape(part1).replace("%", "%%"),),
                                  part2, text, result):
                return result
    result.column_start = 1
    index = len(lines) - 1
    while index >= 0 and not lines[index].strip():
        index -= 1
    if index == -1:
        result.line_start = result.line_end = 1
        result.column_end = 1
    else:
        result.line_start = result.line_end = index + 1
        result.column_end = len(lines[index])
    return result


def _django_python(prefs):
    from qtedit import linters
    return linters._executable(prefs, "python3DefaultInterpreter", "python3", "python")


def django_text(request):
    """KoDjangoLinter.lint_with_text: the template through Django."""
    from qtedit import linters
    text = request.text
    if not text.strip():
        return None
    prefs = request.prefs
    env = dict(linters._user_env(prefs))
    settings = env.get("DJANGO_SETTINGS_MODULE")
    if not settings:
        start = request.cwd or (os.path.dirname(request.path) if request.path else None)
        directory = django_settings_dir(start)
        settings = directory + ".settings" if directory else None
    if not settings:
        return None  # Komodo failed here (None + ".settings"): no Django check
    python_path = [p for p in (prefs.get("pythonExtraPaths") or "",
                               env.get("PYTHONPATH", "")) if p]
    if python_path:
        env["PYTHONPATH"] = os.pathsep.join(python_path)
    else:
        env.pop("PYTHONPATH", None)
    python = _django_python(prefs)
    if not python:
        raise linters.LintError("Could not find a Python interpreter for Django syntax checking.")
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "django_template_check.py")
    with linters._TempFile(text, ".html") as path:
        code, _out, err = linters._run([python, script, path, settings],
                                       cwd=request.cwd, env=env)
    if err:
        return [django_result(text, err)]
    if code != 0:
        return [django_result(text, "Unexpected error")]
    return []


def lint_django(request):
    return _aggregate(request)


# Mason --------------------------------------------------------------------------

_mason_matcher = re.compile(r'''(
                                (?:</?%\w+\s*.*?>)
        |(?:<%\s+.*?%>)   # Anything in <%...%>
        |(?:^%%?\s[^\n]+)
        |(?:\r?\n)               # Newline
        |(?:<&.*?&>)
        |[^<%\n]+ # Most other non-Perl
        |.)''', re.MULTILINE | re.VERBOSE | re.DOTALL)
_mason_block_tag = re.compile(r"<(/?)%(\w+).*?>")
_mason_expr = re.compile(r"(<%\s*)(.*?)(%>)", re.DOTALL)
_mason_perl_line = re.compile(r"^(%%?\s)(.*)")
MASON_TPL = ("Mason", re.compile(r"<%"), re.compile(r"%>\s*\Z", re.DOTALL))


def mason_perl_part(text):
    """_fixPerlPart: (the Perl to check, the block tag warnings)."""
    parts = _mason_matcher.findall(text)
    if not parts:
        return "", []
    text_lines = text.splitlines()
    perl_parts = []
    warnings = []
    current_tags = []
    perl_tags = ("init", "perl", "once")  # drop the code of the other tags
    line_no = 0
    for i, part in enumerate(parts):
        if part in ("\n", "\r\n"):
            perl_parts.append(part)
        elif part.startswith("%") and (i == 0 or parts[i - 1].endswith("\n")):
            m = _mason_perl_line.match(part)
            if not m:
                perl_parts.append(_space_out(part))
            else:
                perl_parts.append(_space_out(m.group(1)))
                perl_parts.append(m.group(2))
        elif part.startswith("<"):
            m = _mason_block_tag.match(part)
            if m:
                payload = m.group(2)
                if m.group(1):
                    unexpected = None
                    if current_tags:
                        if current_tags[-1] == payload:
                            current_tags.pop()
                        else:
                            unexpected = current_tags[-1]
                            for idx in range(len(current_tags) - 1, -1, -1):
                                if current_tags[idx] == payload:
                                    del current_tags[idx:-1]
                                    break
                    else:
                        unexpected = "not in a tag block"
                    if unexpected is not None:
                        if unexpected == "not in a tag block":
                            description = "Got end tag %s, not in a tag" % part
                        else:
                            description = "Expected </%%%s>, got %s" % (unexpected, part)
                        width = len(text_lines[line_no]) if line_no < len(text_lines) else 0
                        warnings.append(LintResult(description, SEV_WARNING, line_no + 1, 1,
                                                   line_no + 1, 1 + width))
                else:
                    current_tags.append(payload)
                perl_parts.append(_space_out(part))
            else:
                m = _mason_expr.match(part)
                if not m:
                    perl_parts.append(_space_out(part))
                else:
                    perl_parts.append(_space_out(m.group(1)))
                    payload = m.group(2)
                    if payload.startswith("#"):
                        perl_parts.append(payload)  # one big comment
                    elif "|" not in payload:
                        perl_parts.append("print " + payload + ";")
                    else:
                        perl_parts.append(_space_out(payload))
                    perl_parts.append(_space_out(m.group(3)))
        elif not current_tags or current_tags[-1] not in perl_tags:
            perl_parts.append(_space_out(part))
        else:
            perl_parts.append(part)
        line_no += part.count("\n")
    return "".join(perl_parts), warnings


def mason_text(request):
    """KoMasonLinter.lint_with_text."""
    from qtedit import linters
    perl_text, warnings = mason_perl_part(request.text)
    if not perl_text.strip():
        return None
    results = _reset_lines(linters.lint_perl(_TextRequest(request, perl_text)), request.text)
    for warning in warnings:
        results.add(warning)
    return results


def lint_mason(request):
    return _aggregate(request, udlMapping={"Perl": "Mason"}, TPLInfo=MASON_TPL)


# Template Toolkit ---------------------------------------------------------------

_ttkt_matcher = re.compile(r'''(
         (?:\[%\s+PERL\s+%\].*?\[%\s+END\s+%\])
        |[^\[]+
        |.)''', re.VERBOSE | re.DOTALL)
_ttkt_expr_tag = re.compile(r"(\[%\s*\w+.*%\])", re.DOTALL)
_ttkt_perl_tag = re.compile(r"(\[%\s+PERL\s+%\])(.*?)(\[%\s+END\s+%\])", re.DOTALL)
TT_TPL = ("TemplateToolkit", re.compile(r"\[%\s*(?![A-Z])"), re.compile(r"%\]\s*\Z", re.DOTALL))


def tt_perl_part(text):
    """_fixPerlPart: only the [% PERL %] ... [% END %] blocks stay."""
    out = []
    for part in _ttkt_matcher.findall(text):
        if part.startswith("[") and len(part) > 1:
            m = _ttkt_perl_tag.match(part)
            if m:
                out.append(_space_out(m.group(1))
                           + _ttkt_expr_tag.sub(lambda mm: _space_out(mm.group(1)), m.group(2))
                           + _space_out(m.group(3)))
                continue
        out.append(_space_out(part))
    return "".join(out)


def tt_text(request):
    """KoTemplateToolkitLinter.lint_with_text."""
    from qtedit import linters
    perl_text = tt_perl_part(request.text)
    if not perl_text.strip():
        return None
    return linters.lint_perl(_TextRequest(request, perl_text))


def lint_template_toolkit(request):
    return _aggregate(request, udlMapping={"Perl": "TemplateToolkit"}, TPLInfo=TT_TPL)


# RHTML --------------------------------------------------------------------------

_rhtml_matcher = re.compile(r'''(
                                (?:<%=?.*?(?:-?%>|$))
                                |(?:[^<]+|(?:<(?!%)))+ # Other non-RHTML
                                |.)''', re.VERBOSE | re.DOTALL)
_rhtml_block_tag = re.compile(r"(<%)(=?)(.*?)((?:-?%>|$))", re.DOTALL)
RHTML_TPL = ("RHTML", re.compile(r"<%="), re.compile(r"%>\s*\Z", re.DOTALL),
             "Proc.new {", "}.call;")


def rhtml_ruby_part(text):
    """_fixRubyPart."""
    out = []
    for part in _rhtml_matcher.findall(text):
        m = _rhtml_block_tag.match(part) if part.startswith("<%") else None
        if not m:
            out.append(_space_out(part))
            continue
        emit = m.group(2) == "="
        out.append(_space_out(m.group(1)))
        out.append(_space_out(" Proc.new { ") if emit else " ")
        out.append(m.group(3))
        out.append(_space_out(m.group(4)))
        if emit:
            out.append(_space_out("}.call; "))
    return "".join(out)


def rhtml_text(request):
    """KoRHTMLLinter.lint_with_text."""
    from qtedit import linters
    ruby_text = rhtml_ruby_part(request.text)
    if not ruby_text.strip():
        return None
    return _reset_lines(linters.lint_ruby(_TextRequest(request, ruby_text)), request.text)


def is_rails_view(path):
    """rails_role_from_path, for templates: app/views/<x>/<name>.html.erb."""
    if not path:
        return False
    parts = os.path.abspath(path).split(os.sep)
    return (len(parts) >= 4 and parts[-4] == "app" and parts[-3] == "views"
            and parts[-1].endswith((".html.erb", ".rhtml")))


def lint_rhtml(request):
    tpl = RHTML_TPL
    if is_rails_view(request.path):
        tpl = tuple(RHTML_TPL) + ({"supportRERB": True},)
    return _aggregate(request, TPLInfo=tpl)


# EJS, JSERB, epMojo -------------------------------------------------------------

EJS_TPL = ("EJS", re.compile(r"<%="), re.compile(r"%>\s*\Z", re.DOTALL))
EJS_START_CHECK = {"HTML": (re.compile(r"<!doctype\b|<html\b", re.I), "<!DOCTYPE html>")}
JSERB_TPL = ("JSERB", re.compile(r"<%="), re.compile(r"%>\s*\Z", re.DOTALL))
EPMOJO_TPL = ("epMojo", re.compile(r"<%="), re.compile(r"%>\s*\Z", re.DOTALL))


def lint_ejs(request):
    return _aggregate(request, "HTML5", TPLInfo=EJS_TPL, startCheck=EJS_START_CHECK)


def lint_jserb(request):
    return _aggregate(request, "HTML5", TPLInfo=JSERB_TPL)


def lint_epmojo(request):
    return _aggregate(request, TPLInfo=EPMOJO_TPL)


# XBL ----------------------------------------------------------------------------

_XBL_DROPPED = ("return not in function", "Illegal return statement")


def xbl_javascript(request):
    """KoXBLCompileLinter.lint_with_text: the JavaScript linter, without
    complaints about a return outside a function (handler bodies)."""
    from qtedit import linters
    results = linters.lint_javascript(request) or ()
    return [r for r in results if not any(d in r.description for d in _XBL_DROPPED)]


def lint_xbl(request):
    from qtedit.html_lint import sub_linter

    def linter_for(language):
        return xbl_javascript if language == "JavaScript" else sub_linter(language)
    return _aggregate(request, linter_for=linter_for)


# AngularJS ----------------------------------------------------------------------

def lint_angularjs(request):
    """KoAngularJSLinter: HTML Tidy in HTML5 mode, warnings included."""
    from qtedit.html_lint import lint_tidy
    return lint_tidy(request, html5=True)


# The aggregator's linters for a template language's own text (None: Komodo's
# lint_with_text returned nothing).
TEXT_LINTERS = {
    "PHP": lambda request: _linters().lint_php_text(request),
    "Django": django_text,
    "Mason": mason_text,
    "TemplateToolkit": tt_text,
    "RHTML": rhtml_text,
    "EJS": None,
    "JSERB": None,
    "epMojo": None,
}


def _linters():
    from qtedit import linters
    return linters


DOCUMENT_LINTERS = {
    "PHP": lint_php,
    "Django": lint_django,
    "Mason": lint_mason,
    "TemplateToolkit": lint_template_toolkit,
    "RHTML": lint_rhtml,
    "EJS": lint_ejs,
    "JSERB": lint_jserb,
    "epMojo": lint_epmojo,
    "XBL": lint_xbl,
    "AngularJS": lint_angularjs,
}

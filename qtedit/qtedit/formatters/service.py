"""koFormatterService and the formatters (formatters/*.py, *.js): the
formatter registry, the configurations kept in the prefs, picking the
configuration for a context, and the three formatters Komodo IDE had:

- generic: a command line program reading the text on stdin and writing
  the result to stdout (koGenericFormatter.py), its executable and
  arguments interpolated (%(pref:indentWidth), %(python3), %F, ...);
- js_beautifier: JS Beautify (koJavaScriptFormatter.js), here the
  jsbeautifier package, the official Python port of js-beautify;
- css_beautify: CSS Beautify (koCSSFormatter.js), cssbeautify.py.

A configuration is a dict in the prefs under its id (a uuid in braces)
with "name", "lang" ("*" for any language), "formatter_name" and the
formatter's own options ("genericFormatterPrefs", ...); the ordered list
of ids is "configuredFormatters", the first one for a language being its
default.
"""
import copy
import os
import shlex
import subprocess
import sys
import uuid

from qtedit.formatters.defaults import CONFIGURED_PREF

FORMAT_LINE = 1
FORMAT_SELECTION = 2
FORMAT_BLOCK = 3
FORMAT_TEXT = 4

ANY_LANGUAGE = "*"
GENERIC_PREFS = "genericFormatterPrefs"
JS_PREFS = "jsBeautifyFormatterPrefs"
CSS_PREFS = "cssBeautifyFormatterPrefs"
# How long a command line formatter may take.
GENERIC_TIMEOUT = 120


class FormatterError(Exception):
    """Formatting failed; the message is shown to the user."""


class FormatterCancelled(Exception):
    """The user cancelled a question the formatter asked (%(ask))."""


class FormatterContext:
    """koIFormatterScimozContext."""

    def __init__(self, type=FORMAT_TEXT, lang=None, text="", encoding=None, path=None, prefs=None,
                 formatter_prefs=None, pos_start=0, pos_end=0, project_file=None, parent=None):
        self.type = type
        self.lang = lang
        self.text = text
        self.encoding = encoding
        self.path = path  # the file's path or remote URI, None when untitled
        self.prefs = prefs  # the view's prefs (file, project, global)
        self.formatter_prefs = formatter_prefs  # the configuration (a dict)
        self.pos_start = pos_start
        self.pos_end = pos_end
        self.project_file = project_file
        self.parent = parent  # for dialogs (%(ask))


def _pref(prefs, name, default):
    if prefs is None:
        return default
    value = prefs.get(name, default)
    return default if value is None else value


# The formatters ---------------------------------------------------------------------


class Formatter:
    name = ""
    pretty_name = ""
    languages = ()

    def supports_language(self, lang):
        return ANY_LANGUAGE in self.languages or lang in self.languages

    def format(self, context):
        raise NotImplementedError


class GenericFormatter(Formatter):
    name = "generic"
    pretty_name = "Generic command-line formatter"
    languages = (ANY_LANGUAGE,)

    def command(self, context):
        """(command line, cwd, env): the interpolated executable, found on
        the user's PATH when it isn't a path, and the arguments."""
        from qtedit import environ, interpolate, remotefiles, which
        options = (context.formatter_prefs or {}).get(GENERIC_PREFS) or {}
        executable = options.get("executable") or ""
        arguments = options.get("arguments") or ""
        if not executable:
            raise FormatterError(f"The formatter is not yet configured for '{context.lang}'.")
        items = [executable] + ([arguments] if arguments else [])
        path = context.path
        local = bool(path) and not remotefiles.is_remote(path)
        try:
            strings = interpolate.interpolate(items, prefs=context.prefs, parent=context.parent,
                                              title="Formatter", file_name=path or None,
                                              project_file=context.project_file)
        except interpolate.InterpolationCancelled:
            raise FormatterCancelled()
        except interpolate.InterpolationError as exc:
            raise FormatterError(str(exc))
        items = strings[::2]
        env = environ.user_environment(context.prefs)
        program = os.path.normpath(os.path.expanduser(items[0]))
        if not os.path.exists(program):
            try:
                program = which.which(items[0], path=env.get("PATH", "").split(os.pathsep))
            except which.WhichError:
                raise FormatterError(f"Could not locate the formatter executable: '{items[0]}'. "
                                     "It is not installed, or not on the PATH.")
        # The executable quoted, the arguments as typed (they may already
        # quote: bug 80371); the shell splits them.
        quoted = f'"{program}"' if sys.platform.startswith("win") else shlex.quote(program)
        command = " ".join([quoted] + items[1:])
        cwd = os.path.dirname(path) if local and os.path.isdir(os.path.dirname(path)) else None
        return command, cwd, env

    def format(self, context):
        command, cwd, env = self.command(context)
        encoding = context.encoding or sys.getfilesystemencoding()
        try:
            data = context.text.encode(encoding)
        except (LookupError, UnicodeEncodeError):
            encoding = "utf-8"
            data = context.text.encode(encoding)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            result = subprocess.run(command, shell=True, input=data, capture_output=True, cwd=cwd, env=env,
                                    timeout=GENERIC_TIMEOUT, creationflags=flags)
        except subprocess.TimeoutExpired:
            raise FormatterError(f"Format error: the formatter took longer than {GENERIC_TIMEOUT} seconds.")
        except OSError as exc:
            raise FormatterError(f"Format error: '{exc}'")
        if result.returncode != 0 and not result.stdout:
            # Best we can do until we have specific preferences for retval
            # handling (tidy exits with 1 for warnings).
            raise FormatterError("Format error: '%s'" % result.stderr.decode(encoding, "replace").strip())
        context.text = result.stdout.decode(encoding, "replace")


# js_beautifier's Brace style menulist; Komodo's "end expand" never
# matched js_beautify's "end-expand".
BRACE_STYLES = ("collapse", "expand", "end-expand")


def js_options(formatter_prefs):
    """The configuration's JS Beautify options with their defaults."""
    options = dict((formatter_prefs or {}).get(JS_PREFS) or {})
    result = {
        "brace_style": options.get("brace_style", "collapse"),
        "preserve_newlines": bool(options.get("preserve_newlines", True)),
        "jslint_happy": bool(options.get("jslint_happy", False)),
        "break_chained_methods": bool(options.get("break_chained_methods", False)),
        "keep_array_indentation": bool(options.get("keep_array_indentation", False)),
        "keep_function_indentation": bool(options.get("keep_function_indentation", False)),
        "unescape_strings": bool(options.get("unescape_strings", False)),
        "space_before_conditional": bool(options.get("space_before_conditional", True)),
    }
    if result["brace_style"] == "end expand":
        result["brace_style"] = "end-expand"
    if result["brace_style"] not in BRACE_STYLES:
        result["brace_style"] = "collapse"
    return result


class JavaScriptFormatter(Formatter):
    name = "js_beautifier"
    pretty_name = "JS Beautifier"
    languages = ("JavaScript", "JSON", "Node.js")

    def options(self, context):
        import jsbeautifier
        options = jsbeautifier.default_options()
        try:
            options.indent_size = int(_pref(context.prefs, "indentWidth", 4))
        except (TypeError, ValueError):
            options.indent_size = 4
        options.indent_with_tabs = bool(_pref(context.prefs, "useTabs", False))
        if options.indent_with_tabs:
            options.indent_char = "\t"
        # keep_function_indentation: js-beautify has no such option (the
        # one Komodo shipped ignored it too).
        for name, value in js_options(context.formatter_prefs).items():
            if hasattr(options, name):
                setattr(options, name, value)
        return options

    def format(self, context):
        try:
            import jsbeautifier
        except ImportError:
            raise FormatterError("JS Beautify needs the Python package 'jsbeautifier'.")
        context.text = jsbeautifier.beautify(context.text, self.options(context))


def css_options(formatter_prefs):
    """{"autosemicolon"}: the CSS Beautify options (Komodo read them from
    the configuration's jsBeautifyFormatterPrefs and had no way to set
    them)."""
    formatter_prefs = formatter_prefs or {}
    options = formatter_prefs.get(CSS_PREFS)
    if options is None:
        options = formatter_prefs.get(JS_PREFS) or {}
    return {"autosemicolon": bool(options.get("autosemicolon", False))}


class CSSFormatter(Formatter):
    name = "css_beautify"
    pretty_name = "CSS Beautify"
    languages = ("CSS", "Less", "Sass", "SCSS")

    def format(self, context):
        from qtedit.formatters import cssbeautify
        try:
            width = max(int(_pref(context.prefs, "indentWidth", 4)), 0)
        except (TypeError, ValueError):
            width = 4
        indent = "\t" if _pref(context.prefs, "useTabs", False) else " " * width
        context.text = cssbeautify.beautify(context.text, indent=indent,
                                            **css_options(context.formatter_prefs))


FORMATTERS = [GenericFormatter(), JavaScriptFormatter(), CSSFormatter()]


def all_formatters():
    return list(FORMATTERS)


def formatters_for_language(lang):
    """getAllFormattersForLanguage: the formatters for the language and
    those for any language."""
    return [f for f in FORMATTERS if f.supports_language(lang)]


def formatter_with_name(name):
    return next((f for f in FORMATTERS if f.name == name), None)


def formatter_with_pretty_name(pretty_name):
    return next((f for f in FORMATTERS if f.pretty_name == pretty_name), None)


# The configurations -----------------------------------------------------------------


class Configuration:
    """A formatter configuration: its id and its prefs (a dict)."""

    def __init__(self, id, data):
        self.id = id
        self.data = data if isinstance(data, dict) else {}

    @property
    def name(self):
        return self.data.get("name", "") or ""

    @property
    def lang(self):
        return self.data.get("lang", "") or ""

    @property
    def formatter_name(self):
        return self.data.get("formatter_name", "") or ""

    @property
    def formatter(self):
        return formatter_with_name(self.formatter_name)

    def __eq__(self, other):
        return isinstance(other, Configuration) and other.id == self.id

    def __hash__(self):
        return hash(self.id)

    def __repr__(self):
        return f"<Configuration {self.name!r} ({self.lang}, {self.formatter_name})>"


def new_id():
    return "{%s}" % uuid.uuid4()


def configuration_ids(prefs):
    ids = prefs.get(CONFIGURED_PREF) if prefs is not None else None
    return [i for i in ids if isinstance(i, str)] if isinstance(ids, list) else []


def all_configurations(prefs):
    """getAllFormatterConfigurationsForPrefset: in order, skipping ids
    without a configuration."""
    result = []
    for config_id in configuration_ids(prefs):
        data = prefs.get(config_id)
        if isinstance(data, dict):
            result.append(Configuration(config_id, data))
    return result


def configurations_for_language(lang, prefs):
    """getFormatterConfigurationsForLangAndPrefset."""
    return [c for c in all_configurations(prefs) if c.lang == lang]


def configuration_with_id(prefs, config_id):
    return next((c for c in all_configurations(prefs) if c.id == config_id), None)


def configuration_for_language(lang, prefs):
    """getFormatterForContext: the first configuration for the language
    or for any language whose formatter exists."""
    for config in all_configurations(prefs):
        if config.lang in (lang, ANY_LANGUAGE) and config.formatter is not None:
            return config
    return None


def formatter_for_context(context):
    """getFormatterForContext: the formatter, with the context's
    formatter_prefs set to its configuration."""
    config = configuration_for_language(context.lang, context.prefs)
    if config is None:
        return None
    context.formatter_prefs = copy.deepcopy(config.data)
    return config.formatter


def default_flags(configs):
    """mark_the_default_formatters: for each configuration whether
    cmd_format picks it for its language, in the list's order. The first
    for a language is its default unless an earlier "*" one comes first;
    the first "*" one is the default of the languages without one of
    their own (Komodo never marked it, though cmd_format used it)."""
    flags = []
    seen = set()
    any_seen = False
    for config in configs:
        lang = config.lang
        if lang == ANY_LANGUAGE:
            flags.append(not any_seen)
            any_seen = True
        else:
            flags.append(not any_seen and lang not in seen)
            seen.add(lang)
    return flags

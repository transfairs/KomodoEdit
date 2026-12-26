"""ko.extensions.rails in JavaScript userscripts: rails_init.js's and
createRailsProject.js's functions under their Komodo names, which the
Rails tools (and the users' own copies of them) call. Errors reach the
userscript as JavaScript Errors with the message Komodo showed.

Functions taking a termination callback ignore it: JavaScript functions
don't cross into qtedit's Python.
"""
import functools
import os

from qtedit.rails import core
from qtedit.rails.core import RailsError


def _api(method):
    @functools.wraps(method)
    def wrapper(self, *args):
        from qtedit.macros import MacroError
        try:
            return method(self, *args)
        except RailsError as exc:
            raise MacroError(str(exc)) from exc
    return wrapper


def _arg(args, index, default=None):
    return args[index] if len(args) > index and args[index] is not None else default


class Bundle:
    """The rails.properties string bundle."""

    def GetStringFromName(self, key):  # noqa: N802 (Komodo's name)
        return core.string(key)

    def formatStringFromName(self, key, values=None, _count=None):  # noqa: N802
        return core.string(key, *(values or []))


class RailsExtension:
    """ko.extensions.rails for one userscript run."""

    version = 0.70

    def __init__(self, runner):
        self._runner = runner
        self.bundle = Bundle()

    def _window(self):
        window = getattr(self._runner.host, "parent", None)
        if window is None or not hasattr(window, "rails"):
            raise RailsError("The Rails tools need a Komodo window.")
        return window

    def _controller(self):
        return self._window().rails()

    def _prefs(self):
        try:
            return self._controller().prefs()
        except RailsError:
            from qtedit.prefs import get_global_prefs
            return self._runner.host.global_prefs or get_global_prefs()

    def _macro_name(self):
        macro = getattr(self._runner.api, "macro", None)
        return getattr(macro, "name", None)

    # -- versions ----------------------------------------------------------------------

    @_api
    def getRailsVersion(self, *args):  # noqa: N802
        rails_path = _arg(args, 0)
        return core.rails_version(self._prefs(), rails_path if isinstance(rails_path, str) else None)

    @_api
    def getRailsVersionAsTuple(self, *args):  # noqa: N802
        # The scaffold tool passed `true` for the path.
        return list(core.version_tuple(self.getRailsVersion(*args)))

    @_api
    def getRailsVersionInRange(self, start, end, *args):  # noqa: N802
        return core.version_in_range(self.getRailsVersion(*args), int(start), int(end))

    @_api
    def validateVersion(self, app_path, app_name):  # noqa: N802
        """`<app> --version` says "<app> Ver ... Distrib ..." (MySQL's
        programs)."""
        import re
        _code, out, _err = core.run_capture(core.program_argv(app_path) + ["--version"], self._prefs())
        return bool(re.search(re.escape(app_name) + r"(?:\.exe)?\s+Ver[\s\d.]+Distrib[\s\d.]+", out, re.I))

    # -- paths, quoting, templates -----------------------------------------------------

    def quote_if_needed(self, text):
        return core.quote_if_needed(text)

    def interpolate(self, raw, values=None):
        return core.interpolate(raw or "", values or {})

    def capitalize(self, text):
        text = text or ""
        return text[:1].upper() + text[1:]

    def get_path_by_ko_pref(self, app_name):
        """ko.interpolate.interpolateString("%(<app>)"): the interpreter,
        or null."""
        from qtedit import interpolate
        if app_name == "ruby":
            return core.ruby_path(self._prefs())
        if app_name not in interpolate.INTERPRETERS:
            return None
        try:
            return interpolate.interpreter(app_name, self._prefs())
        except interpolate.InterpolationError:
            return None

    def get_path_possibly_quoted(self, app_name):
        path = self.get_path_by_ko_pref(app_name)
        return core.quote_if_needed(path) if path else path

    def fixUserEnvPath(self, target_path):  # noqa: N802
        """The PATH line with that program's directory first, or null."""
        if not target_path:
            return None
        program = target_path if os.path.isfile(target_path) else os.path.join(target_path, "ruby")
        return core.env_text(core.ruby_env(program, self._prefs())) or None

    @_api
    def noRuby(self):  # noqa: N802
        raise RailsError(core.string("No Komodo pref for Ruby was found"))

    @_api
    def setup_associated_paths_env(self, obj):
        """obj.ruby, obj[obj.base] (that program beside Ruby) and obj.env
        filled in."""
        base = obj.get("base") if isinstance(obj, dict) else None
        from qtedit.js_macros import ArgUpdates
        return ArgUpdates(None, {0: self._controller().associated_paths(base)})

    # -- database.yml and databases ----------------------------------------------------

    @_api
    def getConfig(self):  # noqa: N802
        path = core.config_path(self._controller().root())
        if not os.path.isfile(path):
            raise RailsError(core.string("Cant find file X", path))
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()

    @_api
    def parseConfig(self, text=None):  # noqa: N802
        return core.parse_config(text if text else self.getConfig())

    def configSupported(self, config, requirements):  # noqa: N802
        for requirement in requirements or []:
            field, value, message = requirement[0], requirement[1], requirement[2]
            if config.get(field) and config.get(field) != value:
                return message
        return None

    @_api
    def mysqlAdminFinder(self):  # noqa: N802
        return self._controller().mysqladmin()

    @_api
    def manageDatabases(self, _editor, operation, _gerund=None):  # noqa: N802
        if operation not in core.OPERATIONS:
            raise RailsError(f"Unknown database operation {operation!r}")
        self._controller().manage_databases(operation, self._macro_name())

    # -- running -----------------------------------------------------------------------

    @_api
    def runCommand(self, _editor, cmd, options=None, _termination_callback=None):  # noqa: N802
        """ko.run.runCommand with options (dir: the project's by default,
        env, runIn, clearOutputWindow, ...); the command line as is."""
        from qtedit import run
        options = options or {}
        controller = self._controller()
        cwd = options.get("dir") or controller.root()
        runner = controller.runner()
        return runner.command(cmd, cwd=cwd, env=options.get("env") or "",
                              insertOutput=bool(options.get("insertOutput")),
                              operateOnSelection=bool(options.get("operateOnSelection")),
                              openOutputWindow=not options.get("doNotOpenOutputWindow"),
                              runIn=options.get("runIn") or run.OUTPUT_WINDOW,
                              parseRegex=options.get("parseRegex") if options.get("parseOutput") else "",
                              showParsedOutputList=bool(options.get("showParsedOutputList")),
                              name=options.get("name"),
                              clearOutputWindow=options.get("clearOutputWindow", True) is not False)

    @_api
    def launchRubyAppInConsole(self, _editor, args):  # noqa: N802
        from qtedit import shell
        return self._controller().launch_ruby_in_console(shell.split(args or ""))

    def append_terminal_output(self, text):
        self._controller().append_output(str(text))

    def setDefaultPreferences(self, _prefset=None):  # noqa: N802
        """The defaults are qtedit's DEFAULT_PREFS."""

    # -- the tools ---------------------------------------------------------------------

    @_api
    def generateRailsObject(self, _editor, extensions, kind, part_names=None):  # noqa: N802
        if isinstance(extensions, dict):
            extensions = list(extensions)
        return self._controller().generate(kind, extensions or None, list(part_names) if part_names else None)

    @_api
    def installPlugin(self, _editor, plugin, _termination_callback=None):  # noqa: N802
        return self._controller().install_plugin(plugin)

    @_api
    def launchRailsConsole(self, _editor=None):  # noqa: N802
        return self._controller().console()

    @_api
    def runRailsServer(self, _editor=None):  # noqa: N802
        return self._controller().run_server()

    @_api
    def debugRailsApp(self, _editor=None):  # noqa: N802
        return self._controller().debug_server() is not None

    @_api
    def migrateToVersion(self, _editor=None):  # noqa: N802
        return self._controller().migrate_to_version()

    @_api
    def createRailsProject(self):  # noqa: N802
        return self._controller().create_project()

    runRailsCommand = createRailsProject  # noqa: N815

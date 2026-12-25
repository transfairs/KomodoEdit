"""Komodo IDE's Unit Testing (modules/unittest): test configurations
(a name, a directory, a framework, its command and output parser, kept in
the global, project or file prefs) that run the framework's command and
show its results in the Unit Testing pane (unittests/panel.py).
"""

import os
import shlex
import signal
import sys
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal

from qtedit import keybindings
from qtedit.unittests import parsers

CONFIGS_PREF = "unittest-configs"
SHOW_DETAILS_PREF = "unittest.panel.show-details"
RUN_ON_SAVE_PREF = "unittest.panel.run-on-save"
LAST_CONFIG_PREF = "unittest.panel.last-config"  # Komodo's simple storage lastUsedConfig
THROTTLE_VOLUME_PREF = "unittest_throttle_volume"
THROTTLE_TIME_PREF = "unittest_throttle_time"
SAVE_TO = ("global", "project", "file")
SAVE_TO_LABELS = {"global": "Global", "project": "Project", "file": "File"}


@dataclass(frozen=True)
class Handler:
    id: str
    label: str
    language: str
    parser: str
    command: str
    # Komodo's onStderr install offer: (stderr marker, what to install,
    # the installer's pref and name, its arguments).
    install: tuple = field(default=())

    def title(self):
        return f"{self.language} - {self.label}" if self.language else self.label


HANDLERS = {
    "phpunit": Handler("phpunit", "PHPUnit", "PHP", "teamcity", "phpunit --teamcity"),
    "pytest": Handler("pytest", "pytest", "Python", "pytest",
                      "python -m pytest --tb short --color no -vr a -o console_output_style=classic"),
    "pytest3": Handler("pytest3", "pytest", "Python3", "pytest",
                       "python3 -m pytest --tb short --color no -vr a -o console_output_style=classic"),
    "prove": Handler("prove", "prove", "Perl", "tap", "prove -vlrfm --normalize --nocolor"),
    "mocha": Handler("mocha", "Mocha", "Node.js", "tap", "mocha --reporter mocha-ko-tap-reporter",
                     ('"mocha-ko-tap-reporter" reporter not found', "module", "mocha-ko-tap-reporter",
                      "npmDefaultInterpreter", "npm", ["install", "mocha-ko-tap-reporter"])),
    "rspec": Handler("rspec", "RSpec", "Ruby", "tap", "rspec -f RspecTap::Formatter",
                     ("cannot load such file -- rspec_tap/formatter", "gem", "rspec_tap",
                      "gemDefaultInterpreter", "gem", ["install", "rspec_tap"])),
    "go": Handler("go", "testing", "Go", "go", "go test -v"),
    "custom": Handler("custom", "Custom", "", "tap", ""),
}

# custom.js executablePrefs: the interpreter prefs that don't follow
# "<exe>InterpreterPath".
EXECUTABLE_PREFS = {
    "go": "golangDefaultLocation",
    "python": "pythonDefaultInterpreter",
    "python3": "python3DefaultInterpreter",
    "perl": "perlDefaultInterpreter",
    "ruby": "rubyDefaultInterpreter",
    "php": "phpDefaultInterpreter",
    "node": "nodejsDefaultInterpreter",
}


def handler_for_language(language):
    """editor.js: the framework of the current view's language."""
    for handler in HANDLERS.values():
        if handler.language and handler.language == language:
            return handler.id
    return ""


# Configurations --------------------------------------------------------------

def _configs_of(prefs):
    """The configurations kept in that prefset itself (not inherited)."""
    if prefs is None or not prefs.has_local(CONFIGS_PREF):
        return {}
    value = prefs.get(CONFIGS_PREF) or {}
    return value if isinstance(value, dict) else {}


def config_sources(global_prefs, project_prefs=None, file_prefs=None):
    """getConfigs's prefsets: global, the current project's, the current
    file's, as (save_to, prefs)."""
    candidates = (("global", global_prefs), ("project", project_prefs), ("file", file_prefs))
    return [(name, prefs) for name, prefs in candidates if prefs is not None]


def get_configs(sources):
    """[(id, config dict)], the configs without a saveTo dropped."""
    found = []
    for _name, prefs in sources:
        configs = _configs_of(prefs)
        broken = [cid for cid, config in configs.items()
                  if not isinstance(config, dict) or not config.get("saveTo")]
        if broken:
            prefs.set(CONFIGS_PREF, {cid: c for cid, c in configs.items() if cid not in broken})
        for cid, config in configs.items():
            if cid not in broken:
                found.append((cid, dict(config)))
    return found


def get_config(sources, config_id):
    return next((config for cid, config in get_configs(sources) if cid == config_id), None)


def config_label(config):
    """onConfigMenuShowing: "<name> - Global"."""
    return f"{config.get('name', '')} - {SAVE_TO_LABELS.get(config.get('saveTo'), config.get('saveTo', ''))}"


def sorted_configs(configs):
    return sorted(configs, key=lambda item: (item[1].get("saveTo", "") + item[1].get("name", "")).lower())


def save_config(sources, config_id, config):
    """Into the prefset its saveTo names (a new config) or the one that
    has it."""
    for _name, prefs in sources:
        configs = _configs_of(prefs)
        if config_id in configs:
            configs = dict(configs)
            configs[config_id] = dict(config)
            prefs.set(CONFIGS_PREF, configs)
            return True
    prefs = dict(sources).get(config.get("saveTo") or "global")
    if prefs is None:
        return False
    configs = dict(_configs_of(prefs))
    configs[config_id] = dict(config)
    prefs.set(CONFIGS_PREF, configs)
    return True


def delete_config(sources, config_id):
    for _name, prefs in sources:
        configs = _configs_of(prefs)
        if config_id in configs:
            configs = {cid: c for cid, c in configs.items() if cid != config_id}
            prefs.set(CONFIGS_PREF, configs)
            return True
    return False


def working_directory(config, project_dir=None, places_dir=None):
    """unittest.js getWorkingDirectory: the project's (or the Places
    directory's) root when the config's path is under it."""
    cwd = config.get("path", "")
    if project_dir and cwd.startswith(project_dir):
        return project_dir
    if places_dir and cwd.startswith(places_dir):
        return places_dir
    return cwd


# Running ---------------------------------------------------------------------

class TestRunError(Exception):
    pass


def command_line(config, prefs, interpolate=None):
    """custom.js run: the framework's command (a custom config's own),
    interpolated, split, its executable from the interpreter prefs."""
    handler = HANDLERS.get(config.get("handler"))
    if handler is None:
        raise TestRunError("The selected unit test configuration uses a framework that is not available: "
                           f"{config.get('handler')}")
    command = config.get("command") or handler.command
    if handler.command:
        command = handler.command
    if not command:
        raise TestRunError("The selected unit test configuration has no command.")
    if interpolate is not None:
        command = interpolate(command)
    argv = shlex.split(command, posix=sys.platform != "win32")
    if not argv:
        raise TestRunError("The selected unit test configuration has no command.")
    exe = argv.pop(0)
    pref = EXECUTABLE_PREFS.get(exe, f"{exe}InterpreterPath")
    exe = (prefs.get(pref) if prefs is not None else None) or exe
    return exe, argv


class TestRun(QObject):
    """One run of a configuration: results come in batches (custom.js's
    throttled processPending), then done."""

    results = Signal(dict)  # uuid -> entry
    stdout = Signal(str)
    stderr = Signal(str)
    finished = Signal()
    failed = Signal(str)

    def __init__(self, config, prefs=None, interpolate=None, parent=None):
        super().__init__(parent)
        self.config = config
        self._prefs = prefs
        self.handler = HANDLERS.get(config.get("handler"))
        self.exe, self.argv = command_line(config, prefs, interpolate)
        self.cwd = config.get("path") or os.getcwd()
        parser_id = config.get("parser") or (self.handler.parser if self.handler else "tap")
        if self.handler is not None and self.handler.id != "custom":
            parser_id = self.handler.parser
        self.parser = parsers.make_parser(parser_id)
        self.done = False
        self._pending = {}
        self._stopping = False
        self._complete = False
        self._stderr_seen = ""
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        interval = int(prefs.get(THROTTLE_TIME_PREF) or 250) if prefs is not None else 250
        self._timer.setInterval(max(interval, 0))
        self._timer.timeout.connect(self._flush)
        self._proc = None

    def start(self):
        proc = self._proc = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        if self._prefs is not None:
            from qtedit import environ
            env = QProcessEnvironment()
            for name, value in environ.user_environment(self._prefs).items():
                env.insert(name, value)
        proc.setProcessEnvironment(env)
        proc.setWorkingDirectory(self.cwd)
        proc.setProgram(self.exe)
        proc.setArguments(self.argv)
        proc.readyReadStandardOutput.connect(self._read_stdout)
        proc.readyReadStandardError.connect(self._read_stderr)
        proc.finished.connect(self._on_finished)
        proc.errorOccurred.connect(self._on_error)
        proc.start()

    def _read_stdout(self):
        text = bytes(self._proc.readAllStandardOutput()).decode("utf-8", "replace")
        if not text:
            return
        self.stdout.emit(text)
        self._pending.update(self.parser.feed(text))
        self._schedule()

    def _read_stderr(self):
        text = bytes(self._proc.readAllStandardError()).decode("utf-8", "replace")
        if text:
            self._stderr_seen += text
            self.stderr.emit(text)

    def _schedule(self):
        if not self._timer.isActive():
            self._timer.start()

    def _flush(self):
        volume = int(self._prefs.get(THROTTLE_VOLUME_PREF) or 100) if self._prefs is not None else 100
        if self._pending:
            keys = list(self._pending)[:max(volume, 1)]
            batch = {key: self._pending.pop(key) for key in keys}
            self.results.emit(batch)
        if self._pending and not self._stopping:
            self._timer.start()
            return
        if self._complete or self._stopping:
            self._pending.clear()
            if not self.done:
                self.done = True
                self.finished.emit()

    def _on_finished(self, _code, _status):
        if self._proc is not None:
            self._read_stdout()
            self._read_stderr()
        self._pending.update(self.parser.finish())
        self._complete = True
        self._schedule()

    def _on_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.failed.emit(f'The executable "{self.exe}" could not be found, please make sure it is '
                             "properly installed.")
            self._complete = True
            self._schedule()

    def missing_requirement(self):
        """mocha.js / rspec.js onStderr: (what, name, command) when the
        framework's reporter isn't installed."""
        if self.handler is None or not self.handler.install:
            return None
        marker, kind, name, pref, default, args = self.handler.install
        if marker not in self._stderr_seen:
            return None
        exe = (self._prefs.get(pref) if self._prefs is not None else None) or default
        return kind, name, [exe] + list(args)

    def is_running(self):
        return self._proc is not None and self._proc.state() != QProcess.ProcessState.NotRunning

    def stop(self):
        """SIGTERM, then the run is done."""
        self._stopping = True
        if self.is_running():
            pid = self._proc.processId()
            if pid and sys.platform != "win32":
                os.kill(pid, signal.SIGTERM)
            else:
                self._proc.terminate()
            if not self._proc.waitForFinished(3000):
                self._proc.kill()
                self._proc.waitForFinished(1000)
        self._complete = True
        self._flush()


# Commands --------------------------------------------------------------------

COMMAND = "cmd_openUnittestDialog"
keybindings.register_description(COMMAND, "Unittest: Open Dialog")
DEFAULTS = {SHOW_DETAILS_PREF: False, RUN_ON_SAVE_PREF: False, LAST_CONFIG_PREF: "",
            THROTTLE_VOLUME_PREF: 100, THROTTLE_TIME_PREF: 250}


def _register_defaults():
    from qtedit import prefs
    for name, value in DEFAULTS.items():
        prefs.DEFAULT_PREFS.setdefault(name, value)


_register_defaults()

"""What every debugger session offers the debug UI, whatever protocol
it speaks (DAP for Python, Go and Ruby; DBGP for PHP and Perl)."""

from dataclasses import dataclass, field
from typing import Optional

from PySide6.QtCore import QObject, Signal

# Session states, as Komodo's debug session tab shows them.
STARTING = "starting"
RUNNING = "running"
BREAK = "break"
DONE = "done"

# Komodo's hit conditions: break when the hit count is >= / == / a
# multiple of the hit value.
HIT_CONDITIONS = (">=", "==", "%")


@dataclass
class LaunchConfig:
    """Komodo's Debugging Options: the script, its arguments, directory
    and environment, and the interpreter with its arguments."""
    path: str
    args: list = field(default_factory=list)
    cwd: Optional[str] = None
    env: dict = field(default_factory=dict)  # added to the environment
    interpreter: Optional[str] = None
    interpreter_args: list = field(default_factory=list)
    stop_on_entry: bool = False  # Step In starts a session this way
    warnings: Optional[str] = None  # Perl: "enabled" (-w, the default), "disabled" (-X), "all" (-W)


@dataclass
class Frame:
    name: str
    path: str
    line: int  # 1-based
    id: object = None  # the protocol's own frame id


@dataclass
class Variable:
    name: str
    value: str
    type: str = ""
    ref: object = None  # children: pass to variables(); None for a leaf
    evaluate_name: Optional[str] = None


@dataclass
class Scope:
    name: str
    ref: object


def wire_breakpoint(bp):
    """A breakpoints.Breakpoint as the sessions take it."""
    return {"line": bp.line, "condition": bp.condition or None,
            "hit_value": bp.hit_value, "hit_condition": bp.hit_condition}


class DebugSession(QObject):
    """One debugged program. Requests that answer take a callback."""

    stateChanged = Signal(str)
    stopped = Signal(str)  # reason; the stack is in self.frames
    # (self.stop_description says more, e.g. which exception)
    output = Signal(str, str)  # text, "stdout" / "stderr" / "console"
    terminated = Signal(int)  # exit code
    breakpointFailed = Signal(str, int, str)  # path, line, message; path "" for an exception breakpoint

    language = ""
    can_pause = True
    can_set_variable = True
    supports_hit_conditions = True

    def __init__(self, parent=None):
        super().__init__(parent)
        self.state = STARTING
        self.frames = []
        self.config = None
        self.exit_code = None
        self.exception_breakpoints = []  # exception names, "*" for all
        self.stop_description = ""

    def _set_state(self, state):
        if state != self.state:
            self.state = state
            self.stateChanged.emit(state)

    def is_running(self):
        return self.state != DONE

    def is_stopped(self):
        return self.state == BREAK

    # To implement ------------------------------------------------------------

    def start(self, config, breakpoints):
        """breakpoints: {path: [wire_breakpoint, ...]}."""
        raise NotImplementedError

    def set_breakpoints(self, path, breakpoints):
        raise NotImplementedError

    def set_exception_breakpoints(self, names):
        """The exceptions to break on ("*": all); before start() too."""
        self.exception_breakpoints = list(names)

    def continue_(self):
        raise NotImplementedError

    def step_in(self):
        raise NotImplementedError

    def step_over(self):
        raise NotImplementedError

    def step_out(self):
        raise NotImplementedError

    def run_to(self, path, line):
        """Komodo's Run to Cursor (cmd_dbgStepCursor)."""
        raise NotImplementedError

    def pause(self):
        """Break Now."""
        raise NotImplementedError

    def stop(self):
        raise NotImplementedError

    def detach(self):
        """Let the program run on without the debugger."""
        raise NotImplementedError

    def scopes(self, frame_index, callback):
        """callback([Scope])."""
        raise NotImplementedError

    def variables(self, ref, callback):
        """callback([Variable])."""
        raise NotImplementedError

    def evaluate(self, expression, frame_index, callback, context="watch"):
        """callback(ok, text, Variable or None). context "repl": typed in
        Inspect's interactive shell, so statements are fine too."""
        raise NotImplementedError

    def set_variable(self, variable, parent_ref, value, frame_index, callback):
        """callback(ok, new value text or error message)."""
        raise NotImplementedError

    def write_stdin(self, text):
        raise NotImplementedError

    def processes(self):
        """The session's QProcesses, for shutdown()."""
        return []

    def shutdown(self):
        """The window closes: the processes end now, while the session
        still exists to hear about it."""
        from PySide6.QtCore import QProcess
        for proc in self.processes():
            if proc is not None and proc.state() != QProcess.ProcessState.NotRunning:
                proc.kill()
                proc.waitForFinished(2000)

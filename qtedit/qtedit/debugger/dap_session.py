"""A debug session over the Debug Adapter Protocol (see dap.py and
adapters.py)."""

import logging
import os
import re
import shutil

from PySide6.QtCore import QProcess, QProcessEnvironment, QTimer
from PySide6.QtNetwork import QLocalSocket, QTcpSocket

from qtedit.debugger import adapters, base, dap

log = logging.getLogger(__name__)

# What "dlv dap --listen=127.0.0.1:0" prints first.
_LISTENING = re.compile(rb"listening at:?\s*\[?([\w.:]*?)\]?:(\d+)\s*$", re.M)

EXCEPTIONS = object()  # the exception breakpoints' place in the pending requests

CONNECT_TIMEOUT_MS = 20000
EXIT_GRACE_MS = 3000


class DapSession(base.DebugSession):

    def __init__(self, adapter, prefs=None, parent=None):
        super().__init__(parent)
        self.adapter = adapter
        self.language = adapter.language
        self.supports_hit_conditions = adapter.supports_hit_conditions
        self._prefs = prefs
        self._proc = None  # the adapter (for Ruby: the program itself)
        self._program = None  # the program, when runInTerminal started it
        self._socket = None
        self._conn = None
        self._capabilities = {}
        self._breakpoints = {}  # path -> [wire breakpoint]
        self._thread_id = None
        self._run_to = None  # (path, line) of a pending Run to Cursor
        self._entry_breakpoint = False
        self._stdout_buf = b""
        self._connect_deadline = None
        self._exit_reported = False
        self._stopping = False
        self._finished = set()  # which of "adapter", "program" ended
        self._ignored_exceptions = set()  # names already reported as ignored

    # Starting ------------------------------------------------------------------

    def start(self, config, breakpoints):
        self.config = config
        self._breakpoints = {path: list(bps) for path, bps in breakpoints.items()}
        self.adapter.start_exceptions = tuple(self.exception_breakpoints)
        program, args, extra_env = self.adapter.command(config, self._prefs)
        env = self._environment(extra_env if self.adapter.program_output else {})
        if self.adapter.program_output:
            # The process runs the program: the script's own environment.
            for name, value in config.env.items():
                env.insert(name, value)
        proc = self._proc = QProcess(self)
        proc.setProcessEnvironment(env)
        proc.setWorkingDirectory(config.cwd or os.path.dirname(config.path))
        proc.setProgram(program)
        proc.setArguments(args)
        proc.readyReadStandardError.connect(self._on_adapter_stderr)
        proc.finished.connect(lambda *_a: self._on_process_finished("adapter"))
        proc.errorOccurred.connect(self._on_process_error)
        if self.adapter.transport == "stdio":
            proc.started.connect(lambda: self._attach(proc))
        else:
            proc.readyReadStandardOutput.connect(self._on_adapter_stdout)
        proc.start()
        if self.adapter.transport == "unix":
            self._connect_deadline = CONNECT_TIMEOUT_MS
            QTimer.singleShot(100, self._connect_unix)

    def _environment(self, extra):
        from qtedit import environ
        env = QProcessEnvironment()
        source = environ.user_environment(self._prefs) if self._prefs is not None else dict(os.environ)
        for name, value in source.items():
            env.insert(name, value)
        for name, value in extra.items():
            env.insert(name, value)
        return env

    def _connect_unix(self):
        if self.state == base.DONE or self._conn is not None:
            return
        socket = QLocalSocket(self)
        socket.connectToServer(self.adapter.socket_path)
        if socket.waitForConnected(200):
            self._socket = socket
            socket.disconnected.connect(self._on_socket_closed)
            self._attach(socket)
            return
        socket.deleteLater()
        self._connect_deadline -= 300
        if self._connect_deadline <= 0:
            self._fail("could not connect to the Ruby debugger")
            return
        QTimer.singleShot(100, self._connect_unix)

    def _connect_tcp(self, host, port):
        socket = self._socket = QTcpSocket(self)
        socket.connected.connect(lambda: self._attach(socket))
        socket.disconnected.connect(self._on_socket_closed)
        socket.connectToHost(host or "127.0.0.1", port)

    def _attach(self, device):
        self._conn = dap.DapConnection(device, self)
        self._conn.eventReceived.connect(self._on_event)
        self._conn.request_handlers["runInTerminal"] = self._run_in_terminal
        self._conn.request("initialize", {
            "clientID": "qtedit", "clientName": "Komodo (qtedit)",
            "adapterID": self.adapter.adapter_id,
            "linesStartAt1": True, "columnsStartAt1": True, "pathFormat": "path",
            "supportsVariableType": True, "supportsRunInTerminalRequest": self.adapter.run_in_terminal,
        }, self._on_initialized_response)

    def _on_initialized_response(self, ok, body, message):
        if not ok:
            self._fail(message or "the debugger did not start")
            return
        self._capabilities = body
        command, arguments = self.adapter.launch(self.config)
        # debugpy answers launch only after configurationDone.
        self._conn.request(command, arguments, self._on_launch_response)

    def _on_launch_response(self, ok, _body, message):
        if not ok:
            self._fail(message or "the program could not be started")

    def _run_in_terminal(self, request):
        """Starts the program the way the adapter asks, with qtedit
        owning its stdin, stdout and stderr."""
        arguments = request.get("arguments") or {}
        argv = arguments.get("args") or []
        if not argv:
            self._conn.respond(request, success=False, message="no command")
            return
        proc = self._program = QProcess(self)
        env = self._environment({})
        for name, value in (arguments.get("env") or {}).items():
            if value is None:
                env.remove(name)
            else:
                env.insert(name, value)
        proc.setProcessEnvironment(env)
        if arguments.get("cwd"):
            proc.setWorkingDirectory(arguments["cwd"])
        proc.setProgram(argv[0])
        proc.setArguments(argv[1:])
        proc.readyReadStandardOutput.connect(
            lambda: self._emit_output(proc.readAllStandardOutput(), "stdout"))
        proc.readyReadStandardError.connect(
            lambda: self._emit_output(proc.readAllStandardError(), "stderr"))
        proc.finished.connect(lambda code, _s: self._on_program_finished(code))
        proc.start()
        if not proc.waitForStarted(10000):
            self._conn.respond(request, success=False, message=proc.errorString())
            return
        self._conn.respond(request, body={"processId": proc.processId()})

    # Events --------------------------------------------------------------------

    def _on_event(self, event, body):
        if event == "initialized":
            self._send_all_breakpoints()
        elif event == "stopped":
            self._on_stopped(body)
        elif event == "continued":
            self._set_state(base.RUNNING)
        elif event == "output":
            category = body.get("category", "console")
            if category == "telemetry":
                return
            if category not in ("stdout", "stderr"):
                category = "console"
            self.output.emit(body.get("output", ""), category)
        elif event == "exited":
            self.exit_code = body.get("exitCode", 0)
        elif event == "terminated":
            self._on_terminated()
        elif event == "thread" and body.get("reason") == "started" and self._thread_id is None:
            self._thread_id = body.get("threadId")
        elif event == "breakpoint":
            pass

    def _send_all_breakpoints(self):
        paths = [path for path, bps in self._breakpoints.items() if bps]
        pending = set(paths)
        entry = self.adapter.entry_function if self.config.stop_on_entry else None
        if entry:
            pending.add(entry)
            self._entry_breakpoint = True
            self._conn.request("setFunctionBreakpoints", {"breakpoints": [{"name": entry}]},
                               lambda *_a: done(entry))

        def done(path):
            pending.discard(path)
            if not pending:
                self._configuration_done()
        pending.add(EXCEPTIONS)
        for path in paths:
            self._send_breakpoints(path, lambda p=path: done(p))
        self._send_exception_breakpoints(lambda: done(EXCEPTIONS))

    def _send_exception_breakpoints(self, after=None):
        names = self.exception_breakpoints
        args, ignored = self.adapter.exception_arguments(names, self._capabilities)
        for name, why in ignored:
            if name not in self._ignored_exceptions:
                self._ignored_exceptions.add(name)
                self.breakpointFailed.emit("", 0, f"{_exception_label(name)}: {why}")
        if not self._capabilities.get("exceptionBreakpointFilters"):
            if after is not None:
                after()
            return

        def answered(ok, _body, message):
            if not ok:
                for name in names:
                    self.breakpointFailed.emit("", 0, f"{_exception_label(name)}: {message}")
            if after is not None:
                after()
        self._conn.request("setExceptionBreakpoints", args, answered)

    def _configuration_done(self):
        if self._capabilities.get("supportsConfigurationDoneRequest", True):
            self._conn.request("configurationDone", {})
        self._set_state(base.RUNNING)

    def _wire(self, path):
        result = []
        for bp in self._breakpoints.get(path, []):
            entry = {"line": bp["line"]}
            if bp.get("condition"):
                entry["condition"] = bp["condition"]
            hit = self.adapter.hit_condition(bp.get("hit_value"), bp.get("hit_condition"))
            if hit:
                entry["hitCondition"] = hit
            result.append(entry)
        if self._run_to is not None and self._run_to[0] == path:
            if not any(entry["line"] == self._run_to[1] for entry in result):
                result.append({"line": self._run_to[1]})
        return result

    def _send_breakpoints(self, path, after=None):
        wire = self._wire(path)

        def answered(ok, body, message):
            if not ok:
                for entry in wire:
                    self.breakpointFailed.emit(path, entry["line"], message)
            else:
                for entry, result in zip(wire, body.get("breakpoints", [])):
                    if not result.get("verified", True) and result.get("message"):
                        self.breakpointFailed.emit(path, entry["line"], result["message"])
            if after is not None:
                after()
        self._conn.request("setBreakpoints", {"source": {"path": path,
                                                         "name": os.path.basename(path)},
                                              "breakpoints": wire}, answered)

    def _on_stopped(self, body):
        if body.get("threadId") is not None:
            self._thread_id = body["threadId"]
        reason = body.get("reason", "")
        if self._entry_breakpoint:
            self._entry_breakpoint = False
            self._conn.request("setFunctionBreakpoints", {"breakpoints": []})
        run_to, self._run_to = self._run_to, None
        if run_to is not None:
            self._send_breakpoints(run_to[0])

        self.stop_description = (body.get("text") or "") if reason == "exception" else ""

        def got_stack(ok, stack, _message):
            frames = []
            if ok:
                for frame in stack.get("stackFrames", []):
                    source = frame.get("source") or {}
                    frames.append(base.Frame(frame.get("name", ""), source.get("path") or "",
                                             frame.get("line", 0), frame.get("id")))
            self.frames = frames
            if reason == "exception" and self._capabilities.get("supportsExceptionInfoRequest"):
                self._conn.request("exceptionInfo", {"threadId": self._thread_id}, got_info)
            else:
                stop()

        def got_info(ok, info, _message):
            if ok:
                name, text = info.get("exceptionId") or "", info.get("description") or ""
                self.stop_description = f"{name}: {text}" if name and text else (name or text
                                                                                 or self.stop_description)
            stop()

        def stop():
            self._set_state(base.BREAK)
            self.stopped.emit(reason)
        self._conn.request("stackTrace", {"threadId": self._thread_id, "startFrame": 0,
                                          "levels": 200}, got_stack)

    # Output --------------------------------------------------------------------

    def _emit_output(self, data, category):
        text = bytes(data).decode("utf-8", errors="replace")
        if text:
            self.output.emit(text, category)

    def _on_adapter_stdout(self):
        data = bytes(self._proc.readAllStandardOutput())
        if self.adapter.transport == "tcp" and self._socket is None:
            self._stdout_buf += data
            match = _LISTENING.search(self._stdout_buf)
            if match is None:
                return
            rest = self._stdout_buf[match.end():].lstrip(b"\r\n")
            self._stdout_buf = b""
            self._connect_tcp(match.group(1).decode() or "127.0.0.1", int(match.group(2)))
            data = rest
        if data and self.adapter.program_output:
            self._emit_output(data, "stdout")

    def _on_adapter_stderr(self):
        data = self._proc.readAllStandardError()
        if self.adapter.program_output:
            # The debug gem's own messages ("DEBUGGER: Connected.").
            text = bytes(data).decode("utf-8", errors="replace")
            lines = text.splitlines(keepends=True)
            own = "".join(line for line in lines if line.startswith("DEBUGGER: "))
            rest = "".join(line for line in lines if not line.startswith("DEBUGGER: "))
            if own:
                self.output.emit(own, "console")
            if rest:
                self.output.emit(rest, "stderr")
        else:
            text = bytes(data).decode("utf-8", errors="replace").strip()
            if text:
                log.info("%s adapter: %s", self.language, text)

    # Ending --------------------------------------------------------------------

    def _on_terminated(self):
        if self._conn is not None and not self._stopping:
            self._stopping = True
            self._conn.request("disconnect", {"terminateDebuggee": True}, lambda *_a: self._close_adapter())
        QTimer.singleShot(EXIT_GRACE_MS, self._kill)

    def _close_adapter(self):
        if self._proc is not None and self.adapter.transport == "stdio":
            self._proc.closeWriteChannel()

    def _kill(self):
        for proc in (self._proc, self._program):
            if proc is not None and proc.state() != QProcess.ProcessState.NotRunning:
                proc.kill()

    def _on_program_finished(self, code):
        if self.exit_code is None:
            self.exit_code = code
        self._on_process_finished("program")

    def _on_process_finished(self, which):
        self._finished.add(which)
        if which == "adapter" and self._program is not None \
                and self._program.state() != QProcess.ProcessState.NotRunning:
            return  # detached: the program runs on
        if which == "program" and self._proc is not None \
                and self._proc.state() != QProcess.ProcessState.NotRunning:
            # The adapter ends after the disconnect.
            if not self._stopping and self._conn is not None:
                self._stopping = True
                self._conn.request("disconnect", {}, lambda *_a: self._close_adapter())
            QTimer.singleShot(EXIT_GRACE_MS, self._kill)
            return
        self._done()

    def _done(self):
        if self._exit_reported:
            return
        self._exit_reported = True
        if self._conn is not None:
            self._conn.fail_pending()
        if self.exit_code is None and self._proc is not None:
            self.exit_code = self._proc.exitCode()
        if getattr(self.adapter, "socket_dir", None):
            shutil.rmtree(self.adapter.socket_dir, ignore_errors=True)
        self.frames = []
        self._set_state(base.DONE)
        self.terminated.emit(self.exit_code or 0)

    def _on_socket_closed(self):
        if self.adapter.transport != "stdio" and self.state != base.DONE:
            QTimer.singleShot(EXIT_GRACE_MS, self._kill)

    def _on_process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._fail(f"{self._proc.program()}: {self._proc.errorString()}")

    def _fail(self, message):
        self.output.emit(message + "\n", "stderr")
        self._kill()
        self._done()

    # Commands ------------------------------------------------------------------

    def _thread_command(self, command):
        if self._conn is None or self._thread_id is None:
            return
        self._set_state(base.RUNNING)
        self._conn.request(command, {"threadId": self._thread_id})

    def continue_(self):
        self._thread_command("continue")

    def step_in(self):
        self._thread_command("stepIn")

    def step_over(self):
        self._thread_command("next")

    def step_out(self):
        self._thread_command("stepOut")

    def run_to(self, path, line):
        if self._conn is None:
            return
        self._run_to = (path, line)
        self._set_state(base.RUNNING)
        self._send_breakpoints(path, lambda: self._thread_command("continue"))

    def pause(self):
        if self._conn is None or self.state != base.RUNNING:
            return

        def threads(ok, body, _message):
            ids = [t.get("id") for t in body.get("threads", [])] if ok else []
            thread_id = self._thread_id if self._thread_id in ids or not ids else ids[0]
            if thread_id is not None:
                self._conn.request("pause", {"threadId": thread_id})
        self._conn.request("threads", {}, threads)

    def stop(self):
        if self.state == base.DONE:
            return
        if self._conn is None:
            self._kill()
            return
        self._stopping = True
        if self._capabilities.get("supportsTerminateRequest"):
            self._conn.request("terminate", {})
        else:
            self._conn.request("disconnect", {"terminateDebuggee": True},
                               lambda *_a: self._close_adapter())
        QTimer.singleShot(EXIT_GRACE_MS, self._kill)

    def detach(self):
        if self._conn is None or self.state == base.DONE:
            return
        self._stopping = True
        self.frames = []
        self._set_state(base.RUNNING)
        self._conn.request("disconnect", {"terminateDebuggee": False},
                           lambda *_a: self._close_adapter())

    def set_breakpoints(self, path, breakpoints):
        self._breakpoints[path] = list(breakpoints)
        if self._conn is not None and self.state in (base.RUNNING, base.BREAK):
            self._send_breakpoints(path)

    def set_exception_breakpoints(self, names):
        super().set_exception_breakpoints(names)
        if self._conn is not None and self.state in (base.RUNNING, base.BREAK):
            self._send_exception_breakpoints()

    def _frame_id(self, frame_index):
        if 0 <= frame_index < len(self.frames):
            return self.frames[frame_index].id
        return None

    def scopes(self, frame_index, callback):
        frame_id = self._frame_id(frame_index)
        if self._conn is None or frame_id is None:
            callback([])
            return

        def answered(ok, body, _message):
            callback([base.Scope(s.get("name", ""), s.get("variablesReference"))
                      for s in body.get("scopes", [])] if ok else [])
        self._conn.request("scopes", {"frameId": frame_id}, answered)

    def variables(self, ref, callback):
        if self._conn is None or not ref:
            callback([])
            return

        def answered(ok, body, _message):
            callback([_variable(v) for v in body.get("variables", [])] if ok else [])
        self._conn.request("variables", {"variablesReference": ref}, answered)

    def evaluate(self, expression, frame_index, callback, context="watch"):
        if self._conn is None:
            callback(False, "not running", None)
            return
        args = {"expression": expression, "context": context}
        frame_id = self._frame_id(frame_index)
        if frame_id is not None:
            args["frameId"] = frame_id

        def answered(ok, body, message):
            if not ok:
                callback(False, message or "error", None)
                return
            variable = base.Variable(expression, body.get("result", ""), body.get("type") or "",
                                     body.get("variablesReference") or None, expression)
            callback(True, variable.value, variable)
        self._conn.request("evaluate", args, answered)

    def set_variable(self, variable, parent_ref, value, frame_index, callback):
        if self._conn is None:
            callback(False, "not running")
            return

        def answered(ok, body, message):
            callback(ok, body.get("value", value) if ok else (message or "error"))
        if parent_ref and self._capabilities.get("supportsSetVariable"):
            self._conn.request("setVariable", {"variablesReference": parent_ref,
                                               "name": variable.name, "value": value}, answered)
        elif variable.evaluate_name and self._capabilities.get("supportsSetExpression"):
            args = {"expression": variable.evaluate_name, "value": value}
            frame_id = self._frame_id(frame_index)
            if frame_id is not None:
                args["frameId"] = frame_id
            self._conn.request("setExpression", args, answered)
        elif self.adapter.assignment(variable.evaluate_name or variable.name, value):
            # (the debug gem's variables have no evaluateName)
            self.evaluate(self.adapter.assignment(variable.evaluate_name or variable.name, value),
                          frame_index, lambda ok, text, _variable: callback(ok, text), context="repl")
        else:
            callback(False, "this debugger can't change values")

    @property
    def can_set_variable(self):
        return bool(self._capabilities.get("supportsSetVariable")
                    or self._capabilities.get("supportsSetExpression")
                    or self.adapter.assignment("x", "1"))

    def processes(self):
        return [self._program, self._proc]

    def write_stdin(self, text):
        proc = self._program if self._program is not None else (
            self._proc if self.adapter.program_output else None)
        if proc is not None and proc.state() == QProcess.ProcessState.Running:
            proc.write(text.encode("utf-8"))


def _variable(entry):
    return base.Variable(entry.get("name", ""), entry.get("value", ""), entry.get("type") or "",
                         entry.get("variablesReference") or None, entry.get("evaluateName"))


def _exception_label(name):
    return "All exceptions" if name == adapters.ALL else name

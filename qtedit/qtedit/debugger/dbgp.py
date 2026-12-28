"""PHP debugging with Xdebug over DBGP, the protocol Komodo's debugger
spoke.

The wire format was captured against a real php + Xdebug 3.5:

- Framing is asymmetric: Xdebug sends "<decimal-length>\\0<xml>\\0";
  commands go out as plain text "command -i <transaction_id> -flag value
  ... [-- base64-data]\\0" with no length prefix. The transaction id must
  come before "--".
- Every command gets exactly one response, matched by transaction_id.
  A run or step command is answered when the script stops again
  (status="break") or ends (status="stopping"); the stack needs its own
  stack_get.
- Xdebug only reads commands while the script is stopped: breakpoints
  changed while it runs are sent at the next break, and there is no
  Break Now.
- After status="stopping" the script only finishes once it gets "stop".
- Paths are file:// URIs.

Perl sessions (perl.py's PerlDbgpSession) are DbgpSessions too, with
Devel::Debug::DBGp's perl5db.pl as the engine.
"""

import base64
import os
import urllib.parse
import xml.etree.ElementTree as ET

from PySide6.QtCore import QProcess, QProcessEnvironment, QTimer
from PySide6.QtNetwork import QHostAddress, QTcpServer

from qtedit.debugger import base

DBGP_NS = "urn:debugger_protocol_v1"
XDEBUG_NS = "https://xdebug.org/dbgp/xdebug"
_NS = f"{{{DBGP_NS}}}"
MAX_CHILDREN = 100
EXCEPTIONS = object()  # the exception breakpoints, among the paths to sync
EXIT_GRACE_MS = 3000


def to_file_uri(path):
    return "file://" + urllib.parse.quote(os.path.abspath(path))


def from_file_uri(uri):
    if uri.startswith("file://"):
        return urllib.parse.unquote(uri[len("file://"):])
    return uri


class DbgpBuffer:
    """Reassembles Xdebug's "<decimal-length>\\0<xml>\\0" packets."""

    def __init__(self):
        self._buf = b""

    def feed(self, data):
        self._buf += bytes(data)
        messages = []
        while b"\x00" in self._buf:
            length_part, rest = self._buf.split(b"\x00", 1)
            try:
                length = int(length_part)
            except ValueError:
                self._buf = rest  # drop a corrupt length, keep going
                continue
            if len(rest) < length + 1:
                break
            messages.append(rest[:length].decode("utf-8", errors="replace"))
            self._buf = rest[length + 1:]
        return messages


def _text(prop):
    """A property's value: its text (Xdebug), or its <value> child
    (Komodo's engines, Devel::Debug::DBGp), base64 or not."""
    value = prop.find(f"{_NS}value")
    if value is not None:
        prop = value
    text = prop.text or ""
    if prop.get("encoding") == "base64":
        try:
            text = base64.b64decode(text).decode("utf-8", errors="replace")
        except ValueError:
            pass
    return text


def _error_message(root):
    error = root.find(f"{_NS}error")
    if error is None:
        return None
    message = error.find(f"{_NS}message")
    text = (message.text or "").strip() if message is not None else ""
    return text or f"error {error.get('code', '')}".strip()


class DbgpSession(base.DebugSession):
    language = "PHP"
    can_pause = False

    def __init__(self, prefs=None, parent=None, remote=False):
        """remote: a connection the listener took (attach_remote), for a
        program qtedit didn't start."""
        super().__init__(parent)
        self._prefs = prefs
        self.remote = remote
        self.init_info = {}  # the init packet's attributes (remote sessions)
        self._proc = None
        self._socket = None
        self._buffer = DbgpBuffer()
        self._next_tid = 1
        self._pending = {}  # transaction id -> callback(root)
        self._breakpoints = {}  # path -> [wire breakpoint]
        self._breakpoint_ids = {}  # path -> [Xdebug breakpoint id]
        self._dirty_paths = set()  # changed while running
        self._exception_ids = []  # Xdebug ids of the exception breakpoints
        self._got_init = False
        self._stop_sent = False
        self._server = None
        if not remote:
            self._server = QTcpServer(self)
            # An OS-assigned port, passed to php as xdebug.client_port, so
            # several sessions can run at once.
            self._server.listen(QHostAddress.LocalHost, 0)
            self._server.newConnection.connect(self._on_new_connection)

    def _php(self, config):
        if config.interpreter:
            return config.interpreter
        from qtedit import interpreters
        found = interpreters.APP_INFOS["PHP"].find_executables(self._prefs)
        return found[0] if found else "php"

    # Remote sessions ---------------------------------------------------------

    def attach_remote(self, socket, buffer, init, break_on_first_line=True):
        """Takes over a connection whose init packet the listener read;
        start() then runs the session. Returns the LaunchConfig: the
        init's file, mapped to a local one by the Mapped URIs."""
        self._socket = socket
        socket.setParent(self)
        self._buffer = buffer
        self._got_init = True
        self.init_info = dict(init.attrib)
        uri = init.get("fileuri", "")
        self.config = base.LaunchConfig(self.local_path(uri), stop_on_entry=break_on_first_line)
        self.config.remote_uri = uri
        self.language = init.get("language") or "DBGP"
        socket.readyRead.connect(self._on_ready_read)
        socket.disconnected.connect(self._on_disconnected)
        return self.config

    def local_path(self, uri):
        """A file URI of the debugged program as a local path (Mapped
        URIs apply to remote sessions)."""
        if self.remote:
            from qtedit import mapped_uris
            uri = mapped_uris.get_mapped_uri(uri, self._prefs)
        return from_file_uri(uri)

    def remote_uri(self, path):
        if self.remote:
            from qtedit import mapped_uris
            return mapped_uris.get_unmapped_uri(path, self._prefs) or to_file_uri(path)
        return to_file_uri(path)

    def start(self, config, breakpoints):
        self.config = config
        self._breakpoints = {path: list(bps) for path, bps in breakpoints.items()}
        if self.remote:
            self._set_state(base.RUNNING)
            # Copy the program's output here too (Xdebug no longer does).
            self._send("stdout", {"c": 1})
            self._send("stderr", {"c": 1})
            if self._readable_since_attach():
                self._on_ready_read()
            self._on_init()
            return
        proc = self._proc = QProcess(self)
        proc.setProcessEnvironment(self._environment(config))
        program, arguments = self._command(config)
        proc.setProgram(program)
        proc.setArguments(arguments)
        proc.setWorkingDirectory(config.cwd or os.path.dirname(config.path))
        proc.readyReadStandardOutput.connect(
            lambda: self._emit_output(proc.readAllStandardOutput(), "stdout"))
        proc.readyReadStandardError.connect(
            lambda: self._emit_output(proc.readAllStandardError(), "stderr"))
        proc.finished.connect(self._on_process_finished)
        proc.errorOccurred.connect(self._on_process_error)
        proc.start()

    def _environment(self, config):
        """The debugged program's environment: the user's (Preferences >
        Environment) with the Debugging Options' additions."""
        env = QProcessEnvironment.systemEnvironment()
        if self._prefs is not None:
            from qtedit import environ
            env = QProcessEnvironment()
            for name, value in environ.user_environment(self._prefs).items():
                env.insert(name, value)
        for name, value in config.env.items():
            env.insert(name, value)
        return env

    def _command(self, config):
        """(program, arguments) of the debugged program, which connects
        to self._server's port."""
        return self._php(config), list(config.interpreter_args) + [
            "-dxdebug.mode=debug",
            "-dxdebug.start_with_request=yes",
            f"-dxdebug.client_port={self._server.serverPort()}",
            "-dxdebug.client_host=127.0.0.1",
            config.path,
        ] + list(config.args)

    def _emit_output(self, data, category):
        text = bytes(data).decode("utf-8", errors="replace")
        if text:
            self.output.emit(text, category)

    # The connection ------------------------------------------------------------

    def _send(self, command, flags=None, callback=None, data=None):
        if self._socket is None:
            if callback is not None:
                callback(None)
            return
        tid = self._next_tid
        self._next_tid += 1
        if callback is not None:
            self._pending[tid] = callback
        parts = [command, "-i", str(tid)]
        for flag, value in (flags or {}).items():
            parts += [f"-{flag}", _quote(str(value))]
        text = " ".join(parts)
        if data is not None:
            text += " -- " + base64.b64encode(data.encode("utf-8")).decode("ascii")
        self._socket.write((text + "\x00").encode("utf-8"))

    def _on_new_connection(self):
        socket = self._server.nextPendingConnection()
        if self._socket is not None:
            socket.close()  # a second request from the same script
            return
        self._socket = socket
        socket.readyRead.connect(self._on_ready_read)
        socket.disconnected.connect(self._on_disconnected)

    def _readable_since_attach(self):
        return self._socket is not None and self._socket.bytesAvailable() > 0

    def _on_ready_read(self):
        if self._socket is None:
            return
        for xml_text in self._buffer.feed(self._socket.readAll()):
            try:
                root = ET.fromstring(xml_text)
            except ET.ParseError:
                continue
            if not self._got_init:
                self._got_init = True
                self._on_init()
                continue
            if root.tag.endswith("stream"):
                category = "stderr" if root.get("type") == "stderr" else "stdout"
                self.output.emit(_text(root), category)
                continue
            tid = root.get("transaction_id")
            if tid is None:
                continue
            callback = self._pending.pop(int(tid), None)
            if callback is not None:
                callback(root)

    def _on_disconnected(self):
        self._socket = None
        pending, self._pending = self._pending, {}
        for callback in pending.values():
            callback(None)
        if self.remote and self.state != base.DONE:
            # The program ended, or went on without the debugger.
            self.frames = []
            self._set_state(base.DONE)
            self.terminated.emit(0)

    def _on_init(self):
        self._send("feature_set", {"n": "max_children", "v": MAX_CHILDREN})
        self._send("feature_set", {"n": "max_data", "v": 65536})
        first = "step_into" if self.config.stop_on_entry else "run"
        self._sync_breakpoints(list(self._breakpoints) + [EXCEPTIONS], lambda: self._run(first))

    # Breakpoints ---------------------------------------------------------------

    def _sync_breakpoints(self, paths, after):
        """Replaces Xdebug's breakpoints in paths with qtedit's; the
        path EXCEPTIONS stands for the exception breakpoints."""
        queue = []
        for path in paths:
            if path is EXCEPTIONS:
                for bp_id in self._exception_ids:
                    queue.append(("remove", path, bp_id))
                self._exception_ids = []
                for name in self.exception_breakpoints:
                    queue.append(("exception", path, name))
                continue
            for bp_id in self._breakpoint_ids.pop(path, []):
                queue.append(("remove", path, bp_id))
            for bp in self._breakpoints.get(path, []):
                queue.append(("set", path, bp))

        def next_one(_root=None):
            if not queue:
                after()
                return
            kind, path, item = queue.pop(0)
            if kind == "remove":
                self._send("breakpoint_remove", {"d": item}, next_one)
            elif kind == "exception":
                self._set_exception_breakpoint(item, next_one)
            else:
                self._set_breakpoint(path, item, next_one)
        next_one()

    def _set_exception_breakpoint(self, name, after):
        def answered(root):
            if root is not None:
                message = _error_message(root)
                if message:
                    label = "All exceptions" if name == "*" else name
                    self.breakpointFailed.emit("", 0, f"{label}: {message}")
                elif root.get("id"):
                    self._exception_ids.append(root.get("id"))
            after()
        self._send("breakpoint_set", {"t": "exception", "x": name}, answered)

    def _set_breakpoint(self, path, bp, after, temporary=False):
        flags = {"t": "line", "f": self.remote_uri(path), "n": bp["line"]}
        if bp.get("hit_value"):
            flags["h"] = bp["hit_value"]
            flags["o"] = bp.get("hit_condition") or ">="
        if temporary:
            flags["r"] = 1
        data = None
        if bp.get("condition"):
            flags["t"] = "conditional"
            data = bp["condition"]

        def answered(root):
            if root is not None:
                message = _error_message(root)
                if message:
                    self.breakpointFailed.emit(path, bp["line"], message)
                elif root.get("id") and not temporary:
                    self._breakpoint_ids.setdefault(path, []).append(root.get("id"))
            after()
        self._send("breakpoint_set", flags, answered, data=data)

    def set_breakpoints(self, path, breakpoints):
        self._breakpoints[path] = list(breakpoints)
        self._breakpoints_changed(path)

    def set_exception_breakpoints(self, names):
        super().set_exception_breakpoints(names)
        self._breakpoints_changed(EXCEPTIONS)

    def _breakpoints_changed(self, path):
        if not self._got_init:
            return
        if self.state == base.BREAK:
            self._sync_breakpoints([path], lambda: None)
        elif self.state == base.RUNNING:
            self._dirty_paths.add(path)

    # Running -------------------------------------------------------------------

    def _run(self, command):
        self._set_state(base.RUNNING)
        self.frames = []
        reason = "breakpoint" if command == "run" else "step"
        self._send(command, {}, lambda root: self._on_run_response(root, reason))

    def _on_run_response(self, root, reason):
        if root is None:
            return
        status = root.get("status")
        message = next((elem for elem in root if elem.tag.endswith("}message")), None)
        if message is not None and message.get("exception"):
            reason = "exception"
            text = (message.text or "").strip()
            self.stop_description = f"{message.get('exception')}: {text}" if text else message.get("exception")
        else:
            self.stop_description = ""
        if status == "break":
            if self._dirty_paths:
                paths, self._dirty_paths = list(self._dirty_paths), set()
                self._sync_breakpoints(paths, lambda: self._get_stack(reason))
            else:
                self._get_stack(reason)
        elif status in ("stopping", "stopped"):
            self._send_stop()

    def _get_stack(self, reason):
        def answered(root):
            frames = []
            if root is not None:
                for elem in root.findall(f"{_NS}stack"):
                    frames.append(base.Frame(elem.get("where", ""),
                                             self.local_path(elem.get("filename", "")),
                                             int(elem.get("lineno", "0")), int(elem.get("level", "0"))))
            self.frames = frames
            self._set_state(base.BREAK)
            self.stopped.emit(reason)
        self._send("stack_get", {}, answered)

    def continue_(self):
        if self.state == base.BREAK:
            self._run("run")

    def step_in(self):
        if self.state == base.BREAK:
            self._run("step_into")

    def step_over(self):
        if self.state == base.BREAK:
            self._run("step_over")

    def step_out(self):
        if self.state == base.BREAK:
            self._run("step_out")

    def run_to(self, path, line):
        if self.state == base.BREAK:
            self._set_state(base.RUNNING)
            self._set_breakpoint(path, {"line": line}, lambda: self._run("run"), temporary=True)

    def pause(self):
        pass  # Xdebug doesn't listen while the script runs

    def _send_stop(self):
        if not self._stop_sent:
            self._stop_sent = True
            self._send("stop", {}, None)

    def stop(self):
        if self.state == base.DONE:
            return
        if self.state == base.BREAK:
            self._send_stop()
        QTimer.singleShot(EXIT_GRACE_MS if self.state == base.BREAK else 0, self._kill)

    def _kill(self):
        if self._proc is not None and self._proc.state() != QProcess.ProcessState.NotRunning:
            self._proc.kill()
        if self.remote and self._socket is not None:
            # Not our process: the connection goes, the program runs on.
            self._socket.abort()
            if self._socket is not None:
                self._on_disconnected()

    def detach(self):
        if self.state == base.BREAK:
            self._send("detach", {}, None)
            self.frames = []
            self._set_state(base.RUNNING)

    def processes(self):
        return [self._proc] if self._proc is not None else []

    def shutdown(self):
        super().shutdown()
        if self.remote and self._socket is not None:
            self._socket.abort()

    def write_stdin(self, text):
        if self._proc is not None and self._proc.state() == QProcess.ProcessState.Running:
            self._proc.write(text.encode("utf-8"))

    # Variables -----------------------------------------------------------------

    def _depth(self, frame_index):
        if 0 <= frame_index < len(self.frames):
            return self.frames[frame_index].id
        return 0

    def scopes(self, frame_index, callback):
        depth = self._depth(frame_index)

        def answered(root):
            scopes = []
            if root is not None:
                for ctx in root.findall(f"{_NS}context"):
                    scopes.append(base.Scope(ctx.get("name", ""), ("ctx", depth, ctx.get("id", "0"))))
            callback(scopes)
        self._send("context_names", {"d": depth}, answered)

    def variables(self, ref, callback):
        if not ref:
            callback([])
            return
        if ref[0] == "ctx":
            _kind, depth, ctx = ref
            self._send("context_get", {"d": depth, "c": ctx},
                       lambda root: callback(self._properties(root, depth, ctx)))
        else:
            _kind, depth, ctx, fullname = ref

            def answered(root):
                parent = root.find(f"{_NS}property") if root is not None else None
                callback(self._properties(parent, depth, ctx))
            self._send("property_get", {"d": depth, "c": ctx, "n": fullname}, answered)

    def _properties(self, parent, depth, ctx):
        if parent is None:
            return []
        return [self._variable(prop, depth, ctx) for prop in parent.findall(f"{_NS}property")]

    def _variable(self, prop, depth, ctx):
        name = prop.get("name", "")
        fullname = prop.get("fullname") or name
        var_type = prop.get("type", "")
        children = prop.get("children") == "1"
        if children:
            count = prop.get("numchildren", "0")
            value = (f"{prop.get('classname')} object" if var_type == "object" and prop.get("classname")
                     else f"{var_type}({count})")
        else:
            value = _text(prop)
            if var_type == "string":
                value = '"' + value + '"'
            elif var_type == "null":
                value = "null"
            elif var_type == "bool":
                value = "true" if value == "1" else "false"
        ref = ("prop", depth, ctx, fullname) if children else None
        return base.Variable(name, value, prop.get("classname") or var_type, ref, fullname)

    def evaluate(self, expression, frame_index, callback, context="watch"):
        # Xdebug's eval ignores -d: it evaluates in the current frame.
        def answered(root):
            if root is None:
                callback(False, "not running", None)
                return
            message = _error_message(root)
            if message:
                callback(False, message, None)
                return
            prop = root.find(f"{_NS}property")
            if prop is None:
                callback(True, "", None)
                return
            variable = self._variable(prop, self._depth(frame_index), "0")
            variable.name = expression
            if variable.ref is not None:
                variable.ref = ("prop", self._depth(frame_index), "0", expression)
            callback(True, variable.value, variable)
        self._send("eval", {}, answered, data=expression)

    def set_variable(self, variable, parent_ref, value, frame_index, callback):
        ctx = parent_ref[2] if parent_ref else "0"
        depth = parent_ref[1] if parent_ref else self._depth(frame_index)
        data = value

        def answered(root):
            if root is None:
                callback(False, "not running")
            elif root.get("success") == "1":
                callback(True, value)
            else:
                callback(False, _error_message(root) or "the value could not be set")
        self._send("property_set", {"n": variable.evaluate_name or variable.name, "d": depth,
                                    "c": ctx, "l": len(data.encode("utf-8"))}, answered, data=data)

    # Ending --------------------------------------------------------------------

    def _on_process_finished(self, exit_code, _status):
        self._server.close()
        if self.state == base.DONE:
            return
        if self._socket is not None:
            self._on_disconnected()
        if self.exit_code is None:
            self.exit_code = exit_code
        self.frames = []
        self._set_state(base.DONE)
        self.terminated.emit(self.exit_code)

    def _on_process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.output.emit(f"{self._proc.program()}: {self._proc.errorString()}\n", "stderr")
            self._server.close()
            self._set_state(base.DONE)
            self.terminated.emit(-1)


def _quote(value):
    """DBGP arguments with spaces or quotes go in double quotes."""
    if value and not any(c in value for c in ' "\\\x00'):
        return value
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

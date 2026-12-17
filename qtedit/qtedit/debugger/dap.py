"""A Debug Adapter Protocol client.

DAP messages are JSON bodies behind a "Content-Length: N\\r\\n\\r\\n"
header, in both directions. The adapter is reached over a QIODevice: a
QProcess's stdin/stdout (debugpy's adapter), a QTcpSocket (delve's
"dlv dap") or a QLocalSocket (the Ruby debug gem's UNIX socket).

The shapes below were checked against the real adapters (debugpy 1.8,
delve 1.27, debug gem 1.9): "launch"/"attach" may only be answered after
"configurationDone" (debugpy), the adapter's "initialized" event is what
allows breakpoints to be set, and the program's own output may come as
"output" events (debugpy) or on the adapter process's stdout (delve, the
debug gem), which the sessions read as program output.
"""

import json
import logging

from PySide6.QtCore import QObject, Signal

log = logging.getLogger(__name__)

HEADER_END = b"\r\n\r\n"


class MessageBuffer:
    """Splits a byte stream into DAP messages."""

    def __init__(self):
        self._buf = b""

    def feed(self, data):
        self._buf += bytes(data)
        messages = []
        while True:
            end = self._buf.find(HEADER_END)
            if end < 0:
                break
            length = None
            for line in self._buf[:end].split(b"\r\n"):
                name, _, value = line.partition(b":")
                if name.strip().lower() == b"content-length":
                    try:
                        length = int(value.strip())
                    except ValueError:
                        length = None
            if length is None:
                # Not a DAP header: drop it rather than wedge the stream.
                self._buf = self._buf[end + len(HEADER_END):]
                continue
            start = end + len(HEADER_END)
            if len(self._buf) < start + length:
                break
            body = self._buf[start:start + length]
            self._buf = self._buf[start + length:]
            try:
                messages.append(json.loads(body.decode("utf-8")))
            except ValueError:
                log.warning("DAP: undecodable message %r", body[:200])
        return messages


def encode(message):
    body = json.dumps(message, separators=(",", ":")).encode("utf-8")
    return b"Content-Length: %d\r\n\r\n" % len(body) + body


class DapConnection(QObject):
    """Requests with response callbacks, and the adapter's events."""

    eventReceived = Signal(str, object)  # event name, body (dict)
    closed = Signal()

    def __init__(self, device, parent=None):
        super().__init__(parent)
        self._device = device
        self._buffer = MessageBuffer()
        self._seq = 0
        self._callbacks = {}  # request seq -> callback(success, body, message)
        # Reverse requests qtedit answers: command -> handler(request).
        self.request_handlers = {}
        device.readyRead.connect(self._on_ready_read)

    def request(self, command, arguments=None, callback=None):
        """Sends a request; callback(success, body, message) gets the
        response. Returns the request's seq."""
        self._seq += 1
        message = {"seq": self._seq, "type": "request", "command": command}
        if arguments is not None:
            message["arguments"] = arguments
        if callback is not None:
            self._callbacks[self._seq] = callback
        self._device.write(encode(message))
        return self._seq

    def respond(self, request, success=True, body=None, message=None):
        """Answers a reverse request (runInTerminal, startDebugging)."""
        self._seq += 1
        reply = {"seq": self._seq, "type": "response", "request_seq": request.get("seq"),
                 "command": request.get("command"), "success": success}
        if body is not None:
            reply["body"] = body
        if message:
            reply["message"] = message
        self._device.write(encode(reply))

    def fail_pending(self, message="the debugger is gone"):
        callbacks, self._callbacks = self._callbacks, {}
        for callback in callbacks.values():
            callback(False, {}, message)

    def _on_ready_read(self):
        for message in self._buffer.feed(self._device.readAll()):
            self.dispatch(message)

    def dispatch(self, message):
        kind = message.get("type")
        if kind == "response":
            callback = self._callbacks.pop(message.get("request_seq"), None)
            if callback is not None:
                callback(bool(message.get("success")), message.get("body") or {},
                         message.get("message") or "")
        elif kind == "event":
            self.eventReceived.emit(message.get("event", ""), message.get("body") or {})
        elif kind == "request":
            handler = self.request_handlers.get(message.get("command"))
            if handler is not None:
                handler(message)
            else:
                # Refused, so the adapter doesn't wait for an answer.
                self.respond(message, success=False, message="not supported")

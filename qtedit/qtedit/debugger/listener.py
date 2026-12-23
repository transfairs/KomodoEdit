"""Komodo IDE's Listen for Debugging Connections: one listener for the
whole application that takes DBGP connections from programs started
elsewhere (a web server's PHP with Xdebug, or any DBGP client), each
becoming a debug session tab in the active window.

The program's debugger connects and sends its init packet (file URI,
language, IDE key); the session then runs like a local DBGP one, with
remote file URIs mapped to local files by the Mapped URIs preference.
Its settings are in Preferences > Debugger (registered here, since the
Edit snapshot has no debugger panel).
"""

import xml.etree.ElementTree as ET

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtNetwork import QHostAddress, QTcpServer

from qtedit.debugger import dbgp

LISTEN_PREF = "debuggerListen"  # listening, kept for the next start
PORT_TYPE_PREF = "debuggerListenerPortType"  # "specific" or "system"
PORT_PREF = "debuggerListenerPort"
REMOTE_PREF = "debuggerListenerRemote"  # connections from other machines too
BREAK_ON_FIRST_LINE_PREF = "debuggerRemoteBreakOnFirstLine"
PREFS = (LISTEN_PREF, PORT_TYPE_PREF, PORT_PREF, REMOTE_PREF, BREAK_ON_FIRST_LINE_PREF)
INIT_TIMEOUT_MS = 30000

PANEL_URL = "chrome://komodo/content/pref/pref-debugger.xul"
PANEL_ENTRY = {"label": "Debugger", "id": "debuggerItem", "url": PANEL_URL}
PANEL = {"tag": "window", "attrs": {"id": "debuggerPrefWindow", "orient": "vertical"}, "children": [
    {"tag": "vbox", "attrs": {"flex": "1", "class": "autoscroll"}, "children": [
        {"tag": "groupbox", "attrs": {"orient": "vertical"}, "children": [
            {"tag": "caption", "attrs": {"label": "Debugger Connection"}},
            {"tag": "description", "text": (
                "While Komodo listens for debugging connections (Debug > Listen for Debugging "
                "Connections), programs started elsewhere can be debugged here: PHP with Xdebug "
                "(xdebug.mode=debug, xdebug.client_port set to Komodo's port) or any other DBGP "
                "debugger client.")},
            {"tag": "separator", "attrs": {"class": "thin"}},
            {"tag": "label", "attrs": {"value": "Komodo should listen for debugging connections on:"}},
            {"tag": "radiogroup", "attrs": {"id": PORT_TYPE_PREF, "pref": "true", "prefattribute": "value"},
             "children": [
                 {"tag": "radio", "attrs": {"value": "system", "label": "a system provided free port"}},
                 {"tag": "hbox", "attrs": {"align": "center"}, "children": [
                     {"tag": "radio", "attrs": {"value": "specific", "label": "a specific port:"}},
                     {"tag": "textbox", "attrs": {"id": PORT_PREF, "pref": "true", "type": "number",
                                                  "size": "6", "min": "1", "max": "65535"}},
                 ]},
             ]},
            {"tag": "checkbox", "attrs": {
                "id": REMOTE_PREF, "pref": "true",
                "label": "Accept connections from other machines (a web server, a container)"}},
            {"tag": "checkbox", "attrs": {"id": LISTEN_PREF, "pref": "true",
                                          "label": "Listen for debugging connections"}},
        ]},
        {"tag": "groupbox", "attrs": {"orient": "vertical"}, "children": [
            {"tag": "caption", "attrs": {"label": "Remote Debugging Sessions"}},
            {"tag": "checkbox", "attrs": {"id": BREAK_ON_FIRST_LINE_PREF, "pref": "true",
                                          "label": "Break at the first line (else run to the first breakpoint)"}},
            {"tag": "description", "text": (
                "Remote files are found on this machine through the Mapped URIs preference, "
                "e.g. file:///var/www mapped to the project's directory.")},
        ]},
    ]},
]}


def register_prefs():
    """Preferences > Debugger, after Commando (Komodo IDE's place)."""
    from qtedit import prefs_panels
    prefs_panels.register_panel(dict(PANEL_ENTRY), PANEL, after="commandoItem")
    prefs_panels.SUPPORTED_PREFS.update(PREFS)


class DbgpListener(QObject):
    """The listening socket. Each connection is held until its init
    packet came, then handed on with connectionReceived."""

    connectionReceived = Signal(object, object, object)  # socket, DbgpBuffer, init element
    stateChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._server = None
        self._remote = False
        self.error = ""
        self._pending = {}  # socket -> DbgpBuffer

    def is_listening(self):
        return self._server is not None and self._server.isListening()

    def port(self):
        return self._server.serverPort() if self.is_listening() else 0

    def accepts_remote(self):
        return self._remote

    def start(self, port, remote=False):
        """Listens on `port` (0: any free one); False with self.error if
        that fails."""
        self.stop(notify=False)
        server = QTcpServer(self)
        address = QHostAddress(QHostAddress.SpecialAddress.Any if remote
                               else QHostAddress.SpecialAddress.LocalHost)
        if not server.listen(address, port):
            self.error = server.errorString()
            server.deleteLater()
            self.stateChanged.emit()
            return False
        self.error = ""
        self._server = server
        self._remote = remote
        server.newConnection.connect(self._on_new_connection)
        self.stateChanged.emit()
        return True

    def stop(self, notify=True):
        if self._server is not None:
            self._server.close()
            self._server.deleteLater()
            self._server = None
        for socket in list(self._pending):
            socket.abort()
        self._pending.clear()
        if notify:
            self.stateChanged.emit()

    def _on_new_connection(self):
        while self._server is not None and self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            self._pending[socket] = dbgp.DbgpBuffer()
            socket.readyRead.connect(lambda s=socket: self._on_ready_read(s))
            socket.disconnected.connect(lambda s=socket: self._drop(s))
            QTimer.singleShot(INIT_TIMEOUT_MS, lambda s=socket: self._timed_out(s))

    def _on_ready_read(self, socket):
        buffer = self._pending.get(socket)
        if buffer is None:
            return
        for text in buffer.feed(socket.readAll()):
            try:
                root = ET.fromstring(text)
            except ET.ParseError:
                continue
            if not root.tag.endswith("init"):
                continue
            del self._pending[socket]
            socket.readyRead.disconnect()
            socket.disconnected.disconnect()
            self.connectionReceived.emit(socket, buffer, root)
            return

    def _drop(self, socket):
        if self._pending.pop(socket, None) is not None:
            socket.deleteLater()

    def _timed_out(self, socket):
        if socket in self._pending:
            del self._pending[socket]
            socket.abort()
            socket.deleteLater()


_listener = None
_controllers = []  # DebugControllers, most recently made last


def listener():
    global _listener
    if _listener is None:
        _listener = DbgpListener()
        _listener.connectionReceived.connect(_dispatch)
    return _listener


def register_controller(controller):
    _controllers.append(controller)
    controller.destroyed.connect(lambda *_a, c=controller: _controllers.remove(c) if c in _controllers else None)


def _dispatch(socket, buffer, root):
    """The active window's debugger takes the session."""
    from PySide6.QtWidgets import QApplication
    active = QApplication.activeWindow()
    target = next((c for c in _controllers if c.window is active), None)
    if target is None and _controllers:
        target = _controllers[-1]
    if target is None:
        socket.abort()
        return
    target.accept_remote(socket, buffer, root)


def configured_port(prefs):
    if prefs.get(PORT_TYPE_PREF) == "system":
        return 0
    try:
        return int(prefs.get(PORT_PREF) or 0)
    except (TypeError, ValueError):
        return 0


def apply_prefs(prefs):
    """Listens, or not, as the prefs say; restarts on another port.
    Returns the listener."""
    current = listener()
    if not prefs.get(LISTEN_PREF):
        if current.is_listening():
            current.stop()
        return current
    port = configured_port(prefs)
    remote = bool(prefs.get(REMOTE_PREF))
    if current.is_listening() and current.accepts_remote() == remote and (
            port == 0 or current.port() == port):
        return current
    current.start(port, remote)
    return current


def describe(prefs=None):
    """The Listener Status text."""
    current = listener()
    if current.is_listening():
        where = "any machine" if current.accepts_remote() else "this machine only"
        return f"Listening for debugging connections on port {current.port()} ({where})."
    if current.error:
        return f"Not listening: {current.error}"
    return "Not listening for debugging connections."

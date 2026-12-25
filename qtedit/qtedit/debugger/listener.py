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

from qtedit.debugger import dbgp, proxy

LISTEN_PREF = "debuggerListen"  # listening, kept for the next start
PORT_TYPE_PREF = "debuggerListenerPortType"  # "specific" or "system"
PORT_PREF = "debuggerListenerPort"
REMOTE_PREF = "debuggerListenerRemote"  # connections from other machines too
BREAK_ON_FIRST_LINE_PREF = "debuggerRemoteBreakOnFirstLine"
PREFS = (LISTEN_PREF, PORT_TYPE_PREF, PORT_PREF, REMOTE_PREF, BREAK_ON_FIRST_LINE_PREF) + proxy.PREFS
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
            {"tag": "caption", "attrs": {"label": "Debugger Proxy"}},
            {"tag": "checkbox", "attrs": {"id": proxy.ENABLED_PREF, "pref": "true",
                                          "label": "I am running a debugger proxy and Komodo should use it"}},
            {"tag": "hbox", "attrs": {"align": "center"}, "children": [
                {"tag": "label", "attrs": {"value": "Proxy Listener Address:"}},
                {"tag": "textbox", "attrs": {"id": proxy.ADDRESS_PREF, "pref": "true", "size": "24",
                                             "placeholder": proxy.DEFAULT_ADDRESS}},
            ]},
            {"tag": "hbox", "attrs": {"align": "center"}, "children": [
                {"tag": "label", "attrs": {"value": "Proxy Key:"}},
                {"tag": "textbox", "attrs": {"id": proxy.KEY_PREF, "pref": "true", "size": "24",
                                             "placeholder": "your user name"}},
            ]},
            {"tag": "description", "text": (
                "The proxy (pydbgpproxy) passes each debugging connection on to the Komodo whose "
                "proxy key the program sends as its IDE key.")},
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
    from qtedit import prefs_panels, profiler
    vbox = PANEL["children"][0]["children"]
    if profiler.PREF_GROUP not in vbox:
        # profiler-pref-overlay.xul's Code Profiling group.
        vbox.append(profiler.PREF_GROUP)
    prefs_panels.register_panel(dict(PANEL_ENTRY), PANEL, after="commandoItem")
    prefs_panels.SUPPORTED_PREFS.update(PREFS + profiler.PREFS)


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
        self._proxy = None  # (host, port, key) registered with
        self.proxy_error = ""
        self.proxy_address = ""  # where the proxy takes the programs' connections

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

    def proxy(self):
        return self._proxy

    def set_proxy(self, settings):
        """Registers this listener's port with the proxy at settings
        ((host, port, key), None: with none)."""
        if settings == self._proxy and settings is not None:
            return
        self._unregister()
        self.proxy_error = ""
        if settings is None or not self.is_listening():
            self.stateChanged.emit()
            return
        host, port, key = settings
        try:
            answer = proxy.register(host, port, key, self.port())
        except proxy.ProxyError as exc:
            self.proxy_error = str(exc)
        else:
            self._proxy = settings
            address, client_port = answer.get("address"), answer.get("port")
            self.proxy_address = f"{address}:{client_port}" if address and client_port else ""
        self.stateChanged.emit()

    def _unregister(self):
        if self._proxy is None:
            return
        host, port, key = self._proxy
        self._proxy = None
        self.proxy_address = ""
        try:
            proxy.unregister(host, port, key)
        except proxy.ProxyError:
            pass  # gone already: nothing left to undo

    def stop(self, notify=True):
        self._unregister()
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
        from PySide6.QtCore import QCoreApplication
        app = QCoreApplication.instance()
        if app is not None:
            # Leave the proxy's list on the way out.
            app.aboutToQuit.connect(_listener._unregister)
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
    try:
        proxy_settings, proxy_error = proxy.settings(prefs), ""
    except proxy.ProxyError as exc:
        proxy_settings, proxy_error = None, str(exc)
    port = configured_port(prefs)
    remote = bool(prefs.get(REMOTE_PREF))
    if proxy_settings is not None and not proxy.is_local(proxy_settings[0]):
        remote = True  # the proxy on another machine connects here
    if not (current.is_listening() and current.accepts_remote() == remote and (
            port == 0 or current.port() == port)):
        current.start(port, remote)
    if current.is_listening():
        current.set_proxy(proxy_settings)
        if proxy_error:
            current.proxy_error = proxy_error
            current.stateChanged.emit()
    return current


def describe(prefs=None):
    """The Listener Status text."""
    current = listener()
    if current.is_listening():
        where = "any machine" if current.accepts_remote() else "this machine only"
        text = f"Listening for debugging connections on port {current.port()} ({where})."
        registered = current.proxy()
        if registered is not None:
            host, port, key = registered
            text += f" Registered with the debugger proxy at {host}:{port} as \"{key}\""
            text += (f"; programs connect to {current.proxy_address}." if current.proxy_address else ".")
        elif current.proxy_error:
            text += f" {current.proxy_error}"
        return text
    if current.error:
        return f"Not listening: {current.error}"
    return "Not listening for debugging connections."

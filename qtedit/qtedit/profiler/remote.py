"""Remote code profiling (profiler-overlay.js's
debugger_code_profiling_data): a DBGP connection whose init packet has
type="code_profiling" (Komodo's patched Xdebug, xdebug.remote_mode=profile)
carries a finished profile. qtedit asks for it with profile_data, ends the
connection and, unless the Debugger preferences say otherwise, asks
before opening it in the Code Profiler.
"""

import xml.etree.ElementTree as ET

from PySide6.QtCore import QObject, QTimer

from qtedit import profiler as prof

TIMEOUT_MS = 60000
PROMPT = ("A remote application has requested to show a code profiling result, "
          "would you like to open it?")

_fetchers = []


class RemoteProfileFetcher(QObject):

    def __init__(self, socket, buffer, init, window=None, prefs=None, ask=True):
        super().__init__(None)
        self.socket = socket
        self.buffer = buffer
        self.window = window
        self.prefs = prefs
        self.ask = ask
        self.name = init.get("fileuri") or "Remote profile"
        self.done = False
        self.result = None  # the opened ProfilerWindow
        self.error = None
        socket.readyRead.connect(self._read)
        socket.disconnected.connect(self._disconnected)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(lambda: self._finish(error="no profile data arrived"))
        self._timer.start(TIMEOUT_MS)
        socket.write(b"profile_data -i 1\x00")
        if socket.bytesAvailable():
            QTimer.singleShot(0, self._read)

    def _read(self):
        if self.done:
            return
        for text in self.buffer.feed(self.socket.readAll()):
            try:
                root = ET.fromstring(text)
            except ET.ParseError:
                continue
            if root.get("command") != "profile_data":
                continue
            error = next((child for child in root if child.tag.endswith("error")), None)
            if error is not None:
                message = next((c.text for c in error if c.tag.endswith("message")), None)
                self._finish(error=(message or f"error {error.get('code', '')}").strip())
                return
            encoding = root.get("encoding") or ""
            try:
                data = prof.decode_remote_data(root.text or "", root.get("datatype"),
                                               base64format=encoding == "base64")
            except prof.InvalidProfileData as exc:
                self._finish(error=str(exc))
                return
            self._finish(data=data)
            return

    def _disconnected(self):
        if not self.done:
            self._finish(error="the connection closed before the profile arrived")

    def _finish(self, data=None, error=None):
        if self.done:
            return
        self.done = True
        self._timer.stop()
        self.error = error
        try:
            self.socket.readyRead.disconnect(self._read)
            self.socket.disconnected.disconnect(self._disconnected)
        except (RuntimeError, TypeError):
            pass
        if self.socket.state() == self.socket.SocketState.ConnectedState:
            self.socket.write(b"stop -i 2\x00")
            self.socket.flush()
            self.socket.disconnectFromHost()
        self.socket.deleteLater()
        if data and self._allowed():
            from qtedit.profiler import window as profiler_window
            self.result = profiler_window.open_profiler(self.window, self.prefs, data=data, name=self.name)
        elif error and self.window is not None and hasattr(self.window, "status_bar"):
            self.window.status_bar.showMessage(f"Remote code profiling: {error}", 8000)
        if self in _fetchers:
            _fetchers.remove(self)

    def _allowed(self):
        if not self.ask:
            return True
        from qtedit import dialogs
        from qtedit.prefs import get_global_prefs
        prefs = self.prefs if self.prefs is not None else get_global_prefs()
        return dialogs.yes_no(prefs, PROMPT, "Yes", title="Remote Profiling Request",
                              do_not_ask_pref=prof.REMOTE_PREF, parent=self.window) == "Yes"


def fetch(socket, buffer, init, window=None, prefs=None, ask=True):
    fetcher = RemoteProfileFetcher(socket, buffer, init, window, prefs, ask)
    if not fetcher.done:
        _fetchers.append(fetcher)
    return fetcher

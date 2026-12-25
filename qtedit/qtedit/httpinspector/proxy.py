"""The HTTP Inspector's proxy (koHttpInspector and koTwistedProxy):
a threaded HTTP proxy from the standard library in place of Twisted.

Each client connection gets a thread. A request is read whole, recorded,
run through the rules and, when it should break, held until the window
sends it on; then it goes to the server (or to the proxy it is forwarded
to), the whole response is read, recorded, run through the rules, maybe
held again, and written back. CONNECT (HTTPS) is recorded and then
tunnelled as it is.

Komodo bugs not copied:
- one condition variable served all breaks, so "Submit" could let a
  different held request go on; each held pair has its own event now;
- while a break waited, all other traffic waited too (the UI lock was
  held), now only other breaks wait their turn;
- closing the window left held requests hanging for good; they go on;
- a delayed request ignored the status picked with "Respond with...".
"""

import atexit
import http.client
import logging
import select
import socket
import socketserver
import threading
import time
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, Signal

from qtedit import httpinspector as hi

log = logging.getLogger("qtedit.httpinspector")

AGENT = "Komodo HTTP Inspector"
# Not passed on: they are about this hop (and the length is set anew).
HOP_BY_HOP = {"connection", "proxy-connection", "keep-alive", "te", "trailer", "upgrade",
              "transfer-encoding", "content-length"}
CONNECT_TIMEOUT = 30
SERVER_TIMEOUT = 120
IDLE_TIMEOUT = 120  # an idle keep-alive client connection


def _enc(text):
    try:
        return text.encode("latin-1")
    except UnicodeEncodeError:
        return text.encode("utf-8")


def parse_forwarding_address(address):
    """'host[:port]' -> (host, port), port 8080 when missing or not above
    0; None when it isn't one (_set_proxyForwardingFromPrefs)."""
    address = (address or "").strip()
    if not address:
        return None
    host, sep, port = address.rpartition(":")
    if not sep:
        host, port = address, "8080"
    try:
        port = int(port)
    except ValueError:
        return None
    return host, port if port > 0 else 8080


class _Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True
    inspector = None


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = AGENT
    timeout = IDLE_TIMEOUT

    def setup(self):
        super().setup()
        self.server.inspector._track(self.connection, True)

    def finish(self):
        try:
            super().finish()
        except OSError:
            pass
        finally:
            self.server.inspector._track(self.connection, False)

    def log_message(self, format, *args):
        log.debug("%s: %s", self.address_string(), format % args)

    def handle_one_request(self):
        try:
            self.raw_requestline = self.rfile.readline(65537)
            if len(self.raw_requestline) > 65536:
                self.send_error(414)
                return
            if not self.raw_requestline:
                self.close_connection = True
                return
            if not self.parse_request():
                return
            self.server.inspector._exchange(self)
            self.wfile.flush()
        except (OSError, ValueError, http.client.HTTPException) as error:
            log.debug("connection ended: %s", error)
            self.close_connection = True


class HttpInspector(QObject):
    """koHttpInspector: the proxy, its settings, the recorded pairs, the
    rules and the breaks. The signals come from the proxy's threads; Qt
    delivers them in the window's."""

    rows_changed = Signal()
    pair_changed = Signal(object)
    break_request = Signal(object)
    break_response = Signal(object)
    listening_changed = Signal(bool)

    def __init__(self, prefs, start=True):
        super().__init__()
        self.prefs = prefs
        self.last_error = ""
        self.port = self._port_from_prefs()
        self.accept_local_only = bool(prefs.get(hi.LOCAL_ONLY_PREF, True))
        self.proxy_forwarding_enabled = False
        self.proxy_to_host = ""
        self.proxy_to_port = 0
        self._read_forwarding()
        self.break_on_request = bool(prefs.get(hi.BREAK_ON_REQUEST_PREF, False))
        self.break_on_response = bool(prefs.get(hi.BREAK_ON_RESPONSE_PREF, False))
        self.pairs = []
        self.ruleset = hi.load_ruleset(prefs)
        self._lock = threading.RLock()
        self._break_lock = threading.Lock()
        self._pending = {}  # held pair -> its event
        self._ui_observers = 0
        self._server = None
        self._thread = None
        self._stop = threading.Event()
        self._connections = set()
        prefs.changed.connect(self._pref_changed)
        if start and prefs.get(hi.ENABLED_AT_STARTUP_PREF, False):
            self.start_listener()

    # Settings ---------------------------------------------------------------------

    def _port_from_prefs(self):
        port = hi._int(self.prefs.get(hi.LISTEN_PORT_PREF, hi.DEFAULT_PORT), hi.DEFAULT_PORT)
        return port if port > 0 else hi.DEFAULT_PORT

    def _read_forwarding(self):
        self.proxy_forwarding_enabled = bool(self.prefs.get(hi.FORWARDING_ENABLED_PREF, False))
        address = self.prefs.get(hi.FORWARDING_ADDRESS_PREF, "")
        if address:
            parsed = parse_forwarding_address(address)
            if parsed is None:
                log.error("'Proxy Forwarding Address' preference is invalid: '%s'", address)
                self.proxy_forwarding_enabled = False
            else:
                self.proxy_to_host, self.proxy_to_port = parsed
        elif self.proxy_forwarding_enabled:
            self.proxy_forwarding_enabled = False

    def _pref_changed(self, name):
        if name == hi.ENABLED_AT_STARTUP_PREF:
            enabled = bool(self.prefs.get(name, False))
            if enabled != self.is_listening:
                if enabled:
                    self.start_listener()
                else:
                    self.stop_listener()
        elif name == hi.LISTEN_PORT_PREF:
            port = self._port_from_prefs()
            if port != self.port:
                self._restart(lambda: setattr(self, "port", port))
        elif name == hi.LOCAL_ONLY_PREF:
            local = bool(self.prefs.get(name, True))
            if local != self.accept_local_only:
                self._restart(lambda: setattr(self, "accept_local_only", local))
        elif name in (hi.FORWARDING_ENABLED_PREF, hi.FORWARDING_ADDRESS_PREF):
            self._read_forwarding()
        elif name in (hi.BREAK_ON_REQUEST_PREF, hi.BREAK_ON_RESPONSE_PREF):
            self.break_on_request = bool(self.prefs.get(hi.BREAK_ON_REQUEST_PREF, False))
            self.break_on_response = bool(self.prefs.get(hi.BREAK_ON_RESPONSE_PREF, False))

    def _restart(self, change):
        listening = self.is_listening
        if listening:
            self.stop_listener()
        change()
        if listening:
            self.start_listener()

    # Listening --------------------------------------------------------------------

    @property
    def is_listening(self):
        return self._server is not None

    def start_listener(self):
        """(True, "") or (False, why)."""
        if self._server is not None:
            return True, ""
        self.last_error = ""
        host = "127.0.0.1" if self.accept_local_only else ""
        try:
            server = _Server((host, self.port), _Handler)
        except OSError as error:
            self.last_error = f"Listener Error: {error}"
            log.warning(self.last_error)
            return False, self.last_error
        server.inspector = self
        self._stop.clear()
        self._server = server
        self._thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2},
                                        name="Http Inspector", daemon=True)
        self._thread.start()
        log.info("HTTP Inspector now listening on port: %d", self.port)
        self.listening_changed.emit(True)
        return True, ""

    def stop_listener(self):
        server = self._server
        if server is None:
            return
        with self._lock:
            self._stop.set()
            self._release_all()
        self._server = None
        server.shutdown()
        server.server_close()
        for connection in list(self._connections):
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(2)
        self._thread = None
        log.info("HTTP Inspector finished listening on port: %d", self.port)
        self.listening_changed.emit(False)

    def _track(self, connection, active):
        with self._lock:
            if active:
                self._connections.add(connection)
            else:
                self._connections.discard(connection)

    # The window -------------------------------------------------------------------

    def add_ui_observer(self):
        with self._lock:
            self._ui_observers += 1

    def remove_ui_observer(self):
        """The window closed: nothing can send a held pair on, so they go
        on as they are."""
        with self._lock:
            self._ui_observers = max(0, self._ui_observers - 1)
            if not self._ui_observers:
                self._release_all()

    def resume(self, pair):
        """notifyUIModificationFinished: the held pair goes on."""
        with self._lock:
            event = self._pending.get(pair)
        if event is not None:
            event.set()

    def _release_all(self):
        with self._lock:
            for event in self._pending.values():
                event.set()

    def held(self):
        with self._lock:
            return list(self._pending)

    def clear(self):
        """Forget the recorded pairs (held ones go on)."""
        with self._lock:
            self._release_all()
            self.pairs = []
        self.rows_changed.emit()

    def set_ruleset(self, rules):
        with self._lock:
            self.ruleset = list(rules)
        hi.save_ruleset(self.prefs, self.ruleset)

    # Requests and responses ---------------------------------------------------------

    def _matching(self, pair, response):
        with self._lock:
            rules = list(self.ruleset)
        test = pair.rule_matches_response if response else pair.rule_matches_request
        return [rule for rule in rules if rule.enabled and test(rule)]

    def _break(self, pair, flag, signal):
        """Hold the pair until the window sends it on (one at a time)."""
        if not self._ui_observers:
            return False
        with self._break_lock:
            event = threading.Event()
            with self._lock:
                if self._stop.is_set() or not self._ui_observers:
                    return False
                pair.flags |= flag
                self._pending[pair] = event
            self.pair_changed.emit(pair)
            signal.emit(pair)
            event.wait()
            with self._lock:
                pair.flags &= ~flag
                self._pending.pop(pair, None)
            self.pair_changed.emit(pair)
        return True

    def handle_client_request(self, pair):
        """(delay in ms, TIMEOUT or None; the status to answer with or 0)."""
        rules = self._matching(pair, False)
        _modified, is_break, delay, is_timeout = pair.perform_request_actions(rules)
        if is_timeout:
            delay = hi.TIMEOUT
        if self.break_on_request:
            is_break = True
        with self._lock:
            self.pairs.append(pair)
        self.rows_changed.emit()
        if is_break:
            self._break(pair, hi.FLAGS_BREAK_REQUEST, self.break_request)
        return delay, pair.forced_response_status

    def handle_server_response(self, pair):
        """The delay in ms, TIMEOUT or None."""
        pair.response_time = time.time()
        rules = self._matching(pair, True)
        _modified, is_break, delay, is_timeout = pair.perform_response_actions(rules)
        if is_timeout:
            delay = hi.TIMEOUT
        if self.break_on_response:
            is_break = True
        self.pair_changed.emit(pair)
        if is_break:
            self._break(pair, hi.FLAGS_BREAK_RESPONSE, self.break_response)
        return delay

    # The proxy's side of one request (in its connection's thread) ---------------------

    def _wait(self, handler, delay):
        """Apply a delay; False when the connection should end (a timeout
        or the proxy stopping)."""
        if delay == hi.TIMEOUT:
            self._hold(handler)
            return False
        if delay and delay > 0 and self._stop.wait(delay / 1000.0):
            handler.close_connection = True
            return False
        return True

    def _exchange(self, handler):
        headers = hi.Headers(handler.headers.items())
        data = self._read_body(handler, headers)
        method = handler.command
        connect = method.upper() == "CONNECT"
        url = "https://" + handler.path if connect else handler.path
        request = hi.Request(method, url, handler.request_version, headers, data)
        address = handler.client_address
        pair = hi.ReqRespPair(request, address[0], address[1] if len(address) > 1 else 0)
        delay, forced = self.handle_client_request(pair)
        if forced and forced < 0:
            delay = hi.TIMEOUT
        if not self._wait(handler, delay):
            return
        if forced:
            self._answer_with_status(handler, pair, forced)
        elif connect:
            self._tunnel(handler, pair)
        else:
            self._forward(handler, pair)

    @staticmethod
    def _read_body(handler, headers):
        if "chunked" in (headers.get("transfer-encoding") or "").lower():
            parts = []
            while True:
                line = handler.rfile.readline(65537)
                size = int(line.split(b";")[0].strip() or b"0", 16)
                if size == 0:
                    while handler.rfile.readline(65537) not in (b"\r\n", b"\n", b""):
                        pass
                    break
                parts.append(handler.rfile.read(size))
                handler.rfile.readline(65537)
            data = b"".join(parts)
            headers.pop("transfer-encoding")
            headers.set("Content-Length", str(len(data)))
            return data
        length = hi._int(headers.get("content-length"), 0)
        return handler.rfile.read(length) if length > 0 else b""

    def _forward(self, handler, pair):
        request = pair.request
        parts = urlsplit(request.url)
        scheme = parts.scheme.lower()
        try:
            port = parts.port
        except ValueError:
            port = None
            scheme = ""
        if scheme not in ("http", "https") or not parts.hostname:
            self._answer_with_status(handler, pair, 400,
                                     f"koHttpInspector: Could not understand the query: '{request.url}'")
            return
        host = parts.hostname
        port = port or (443 if scheme == "https" else 80)
        rest = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        if "host" not in request.headers:
            request.headers.set("Host", parts.netloc)
        if self.proxy_forwarding_enabled:
            connection = http.client.HTTPConnection(self.proxy_to_host, self.proxy_to_port,
                                                    timeout=SERVER_TIMEOUT)
            target = f"{scheme}://{host}:{port}{rest}"
        elif scheme == "https":
            connection = http.client.HTTPSConnection(host, port, timeout=SERVER_TIMEOUT)
            target = rest
        else:
            connection = http.client.HTTPConnection(host, port, timeout=SERVER_TIMEOUT)
            target = rest
        try:
            connection.putrequest(request.method, target, skip_host=True, skip_accept_encoding=True)
            for name, value in request.headers:
                if name.lower() not in HOP_BY_HOP:
                    connection.putheader(name, _enc(value))
            if request.data or request.method.upper() in ("POST", "PUT", "PATCH"):
                connection.putheader("Content-Length", str(len(request.data)))
            connection.putheader("Connection", "close")
            connection.endheaders(request.data or None)
            reply = connection.getresponse()
            body = reply.read()
        except (OSError, ValueError, http.client.HTTPException) as error:
            self._gateway_error(handler, pair, error)
            return
        finally:
            connection.close()
        headers = hi.Headers(reply.getheaders())
        if "chunked" in (headers.get("transfer-encoding") or "").lower():
            headers.pop("transfer-encoding")
            headers.set("Content-Length", str(len(body)))
        version = "HTTP/1.1" if reply.version == 11 else "HTTP/1.0"
        pair.response = hi.Response(version, str(reply.status), reply.reason, headers, body)
        if self._wait(handler, self.handle_server_response(pair)):
            self._write_response(handler, pair)

    def _answer_with_status(self, handler, pair, status, message=None):
        """_sendResponseWithStatus: a short page with the status."""
        reason = hi.status_text(status)
        if message:
            message = f"<p>{message}</p>\n"
        else:
            message = f"<p>{reason}</p>\n" if reason else ""
        body = (f"<h1>{status}</h1>\n{message}<hr>\n"
                f"<address>{AGENT}, Port {self.port}</address>\n").encode("utf-8")
        pair.response = hi.Response("HTTP/1.0", str(status), reason, [("Content-Type", "text/html")], body)
        self.handle_server_response(pair)
        self._write_response(handler, pair, close=True)

    def _gateway_error(self, handler, pair, error):
        """clientConnectionFailed: the server couldn't be reached."""
        body = f"<H1>Could not connect</H1>\r\n{error}\r\n".encode("utf-8")
        pair.response = hi.Response("HTTP/1.0", "502", hi.status_text(502),
                                    [("Content-Type", "text/html")], body)
        self.handle_server_response(pair)
        self._write_response(handler, pair, close=True)

    def _write_response(self, handler, pair, close=False, body=True):
        response = pair.response
        status = hi._int(response.status, 200)
        no_body = (not body or pair.request.method.upper() == "HEAD" or 100 <= status < 200
                   or status in (204, 304))
        lines = [f"{response.version} {response.status} {response.reason}".rstrip()]
        for name, value in response.headers:
            lower = name.lower()
            if lower in ("connection", "keep-alive", "proxy-connection", "transfer-encoding"):
                continue
            if lower == "content-length" and not no_body:
                continue
            lines.append(f"{name}: {value}")
        if not no_body:
            lines.append(f"Content-Length: {len(response.data)}")
        if close or handler.close_connection:
            handler.close_connection = True
            if body:
                lines.append("Connection: close")
        handler.wfile.write(_enc("\r\n".join(lines) + "\r\n\r\n"))
        if not no_body:
            handler.wfile.write(response.data)
        handler.wfile.flush()

    def _hold(self, handler):
        """A timeout: never answer; wait for the client to give up."""
        handler.close_connection = True
        sock = handler.connection
        while not self._stop.is_set():
            try:
                readable, _w, _x = select.select([sock], [], [], 0.25)
                if readable and not sock.recv(65536):
                    return
            except (OSError, ValueError):
                return

    def _tunnel(self, handler, pair):
        """CONNECT: reach the server (or ask the forwarding proxy to), let
        the rules and the window see the answer, then pass bytes both ways."""
        handler.close_connection = True
        target = handler.path
        host, sep, port = target.rpartition(":")
        if not sep:
            host, port = target, "443"
        host = host.strip("[]")
        upstream = None
        try:
            if self.proxy_forwarding_enabled:
                upstream = socket.create_connection((self.proxy_to_host, self.proxy_to_port),
                                                    timeout=CONNECT_TIMEOUT)
                lines = [f"CONNECT {target} {pair.request.version}"]
                lines += [f"{n}: {v}" for n, v in pair.request.headers]
                upstream.sendall(_enc("\r\n".join(lines) + "\r\n\r\n"))
                reply = upstream.makefile("rb")
                version, _sp, rest = reply.readline(65537).decode("latin-1").strip().partition(" ")
                status, _sp, reason = rest.partition(" ")
                headers = http.client.parse_headers(reply)
                pair.response = hi.Response(version, status, reason, list(headers.items()))
            else:
                upstream = socket.create_connection((host, int(port)), timeout=CONNECT_TIMEOUT)
                pair.response = hi.Response("HTTP/1.0", "200", "Connection established",
                                            [("Proxy-agent", AGENT)])
        except (OSError, ValueError, http.client.HTTPException) as error:
            if upstream is not None:
                upstream.close()
            self._gateway_error(handler, pair, error)
            return
        try:
            if not self._wait(handler, self.handle_server_response(pair)):
                return
            self._write_response(handler, pair, body=False)
            if pair.response.status.startswith("2"):
                self._pipe(handler.connection, upstream)
        finally:
            upstream.close()

    def _pipe(self, client, upstream):
        sockets = [client, upstream]
        while not self._stop.is_set():
            try:
                readable, _w, _x = select.select(sockets, [], [], 0.25)
                for sock in readable:
                    data = sock.recv(65536)
                    if not data:
                        return
                    (upstream if sock is client else client).sendall(data)
            except (OSError, ValueError):
                return


_service = None


def service(prefs=None):
    """The one HTTP Inspector (an XPCOM service in Komodo)."""
    global _service
    if _service is None:
        if prefs is None:
            from qtedit.prefs import get_global_prefs
            prefs = get_global_prefs()
        _service = HttpInspector(prefs)
    return _service


def existing_service():
    return _service


def start_at_startup(prefs):
    """komodo-ui-started: with "Run in the background" on, the service
    starts (and with it the proxy)."""
    if prefs.get(hi.ENABLED_AT_STARTUP_PREF, False):
        service(prefs)


def shutdown():
    global _service
    if _service is not None:
        _service.stop_listener()
        try:
            _service.prefs.changed.disconnect(_service._pref_changed)
        except (RuntimeError, TypeError):
            pass
        _service = None


atexit.register(shutdown)

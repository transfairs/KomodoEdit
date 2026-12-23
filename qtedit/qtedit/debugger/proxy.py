"""Komodo IDE's debugger proxy: with several developers behind one web
server, the server's DBGP clients all connect to one proxy
(pydbgpproxy), and each IDE registers there under its IDE key with the
port it listens on. The proxy hands every connection on to the IDE
whose key the program sent (XDEBUG_SESSION, -idekey).

DBGP spec 17.2: the IDE sends "proxyinit -p <port> -k <key> -m 1" and
later "proxystop -k <key>"; the proxy answers with one XML element and
closes the connection.
"""

import getpass
import socket
import xml.etree.ElementTree as ET

ENABLED_PREF = "debuggerProxyEnabled"
ADDRESS_PREF = "debuggerProxyAddress"  # host:port of the proxy's IDE side
KEY_PREF = "debuggerProxyKey"
PREFS = (ENABLED_PREF, ADDRESS_PREF, KEY_PREF)
DEFAULT_ADDRESS = "127.0.0.1:9001"
TIMEOUT = 3.0


class ProxyError(Exception):
    pass


def default_key():
    try:
        return getpass.getuser()
    except (KeyError, OSError):
        return "komodo"


def settings(prefs):
    """(host, port, key), or None when the proxy isn't used."""
    if not prefs.get(ENABLED_PREF):
        return None
    host, port = parse_address(prefs.get(ADDRESS_PREF) or DEFAULT_ADDRESS)
    key = (prefs.get(KEY_PREF) or "").strip() or default_key()
    if any(c.isspace() for c in key):
        raise ProxyError(f"A proxy key can't contain spaces: {key!r}")
    return host, port, key


def parse_address(address):
    address = address.strip()
    host, sep, port = address.rpartition(":")
    if not sep:
        host, port = address, "9001"
    host = host.strip("[]") or "127.0.0.1"
    try:
        port = int(port)
    except ValueError:
        raise ProxyError(f"Not a proxy address (host:port): {address}") from None
    if not 0 < port < 65536:
        raise ProxyError(f"Not a port: {port}")
    return host, port


def is_local(host):
    return host in ("localhost", "127.0.0.1", "::1") or host.startswith("127.")


def _exchange(host, port, command):
    try:
        with socket.create_connection((host, port), timeout=TIMEOUT) as conn:
            conn.sendall(command.encode("utf-8") + b"\0")
            chunks = []
            while True:
                data = conn.recv(4096)
                if not data:
                    break
                chunks.append(data)
                if b"</" in data or b"/>" in data:
                    # pydbgpproxy closes after its answer; others may not.
                    joined = b"".join(chunks)
                    if _complete(joined):
                        break
    except OSError as exc:
        raise ProxyError(f"Could not reach the debugger proxy at {host}:{port}: {exc}") from None
    return _parse(b"".join(chunks))


def _xml_part(data):
    # A DBGP packet is "<length>\0<xml>\0"; proxies send the XML alone too.
    text = data.decode("utf-8", "replace").strip("\0 \r\n")
    start = text.find("<")
    return text[start:].rstrip("\0") if start >= 0 else ""


def _complete(data):
    try:
        ET.fromstring(_xml_part(data))
    except ET.ParseError:
        return False
    return True


def _parse(data):
    text = _xml_part(data)
    if not text:
        raise ProxyError("The debugger proxy gave no answer.")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ProxyError(f"The debugger proxy's answer is not DBGP: {exc}") from None
    if root.get("success") != "1":
        message = root.findtext("error/message") or root.findtext(".//message") or "refused"
        raise ProxyError(f"The debugger proxy refused: {message.strip()}")
    return root


def register(host, port, key, listen_port):
    """proxyinit; returns the proxy's answer (address and port the
    programs connect to)."""
    return _exchange(host, port, f"proxyinit -p {int(listen_port)} -k {key} -m 1")


def unregister(host, port, key):
    return _exchange(host, port, f"proxystop -k {key}")

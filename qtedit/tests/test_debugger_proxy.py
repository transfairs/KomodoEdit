"""The debugger proxy (DBGP proxyinit/proxystop) against a stand-in
proxy on this machine."""

import os
import socket
import threading
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit.debugger import listener, proxy  # noqa: E402

_app = QApplication.instance() or QApplication([])


class FakeProxy:
    """Answers proxyinit and proxystop as pydbgpproxy does: one XML
    element, then the connection closes."""

    def __init__(self, refuse=False):
        self.commands = []
        self.refuse = refuse
        self._server = socket.socket()
        self._server.bind(("127.0.0.1", 0))
        self._server.listen()
        self.port = self._server.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        while True:
            try:
                conn, _addr = self._server.accept()
            except OSError:
                return
            with conn:
                data = b""
                while not data.endswith(b"\0"):
                    chunk = conn.recv(1024)
                    if not chunk:
                        break
                    data += chunk
                command = data.rstrip(b"\0").decode()
                self.commands.append(command)
                name = command.split()[0]
                key = command.split("-k ")[1].split()[0]
                if self.refuse:
                    answer = (f'<{name} success="0"><error id="3"><message>No such key</message>'
                              f'</error></{name}>')
                elif name == "proxyinit":
                    answer = f'<proxyinit success="1" idekey="{key}" address="127.0.0.1" port="9000"/>'
                else:
                    answer = f'<proxystop success="1" idekey="{key}"/>'
                conn.sendall(b'<?xml version="1.0" encoding="UTF-8"?>\n' + answer.encode())

    def close(self):
        try:
            self._server.shutdown(socket.SHUT_RDWR)  # wakes the accept()
        except OSError:
            pass
        self._server.close()
        self._thread.join(5)


class ProxyTestCase(unittest.TestCase):
    def setUp(self):
        self.proxy = FakeProxy()
        self.addCleanup(self.proxy.close)

    def test_parse_address(self):
        self.assertEqual(proxy.parse_address("10.0.0.5:9001"), ("10.0.0.5", 9001))
        self.assertEqual(proxy.parse_address("dbg.example"), ("dbg.example", 9001))
        self.assertEqual(proxy.parse_address("[::1]:9002"), ("::1", 9002))
        with self.assertRaises(proxy.ProxyError):
            proxy.parse_address("host:port")
        with self.assertRaises(proxy.ProxyError):
            proxy.parse_address("host:70000")

    def test_settings(self):
        self.assertIsNone(proxy.settings({}))
        self.assertEqual(proxy.settings({proxy.ENABLED_PREF: True, proxy.KEY_PREF: "ada"}),
                         ("127.0.0.1", 9001, "ada"))
        self.assertEqual(proxy.settings({proxy.ENABLED_PREF: True})[2], proxy.default_key())
        with self.assertRaises(proxy.ProxyError):
            proxy.settings({proxy.ENABLED_PREF: True, proxy.KEY_PREF: "a b"})

    def test_register_and_unregister(self):
        answer = proxy.register("127.0.0.1", self.proxy.port, "ada", 9123)
        self.assertEqual((answer.get("address"), answer.get("port")), ("127.0.0.1", "9000"))
        proxy.unregister("127.0.0.1", self.proxy.port, "ada")
        self.assertEqual(self.proxy.commands, ["proxyinit -p 9123 -k ada -m 1", "proxystop -k ada"])

    def test_refused_and_unreachable(self):
        self.proxy.refuse = True
        with self.assertRaisesRegex(proxy.ProxyError, "No such key"):
            proxy.register("127.0.0.1", self.proxy.port, "ada", 9123)
        self.proxy.close()
        with self.assertRaisesRegex(proxy.ProxyError, "Could not reach"):
            proxy.register("127.0.0.1", self.proxy.port, "ada", 9123)

    def test_listener_registers_its_port(self):
        current = listener.listener()
        self.addCleanup(current.stop)
        prefs = {listener.LISTEN_PREF: True, listener.PORT_TYPE_PREF: "system",
                 proxy.ENABLED_PREF: True, proxy.ADDRESS_PREF: f"127.0.0.1:{self.proxy.port}",
                 proxy.KEY_PREF: "ada"}
        listener.apply_prefs(prefs)
        self.assertTrue(current.is_listening())
        port = current.port()
        self.assertEqual(self.proxy.commands, [f"proxyinit -p {port} -k ada -m 1"])
        self.assertFalse(current.accepts_remote())  # the proxy is on this machine
        text = listener.describe()
        self.assertIn('Registered with the debugger proxy', text)
        self.assertIn('"ada"', text)
        self.assertIn("programs connect to 127.0.0.1:9000", text)
        listener.apply_prefs(prefs)  # nothing changed: no second proxyinit
        self.assertEqual(len(self.proxy.commands), 1)
        prefs[proxy.KEY_PREF] = "grace"
        listener.apply_prefs(prefs)
        self.assertEqual(self.proxy.commands[1:], ["proxystop -k ada", f"proxyinit -p {port} -k grace -m 1"])
        prefs[listener.LISTEN_PREF] = False
        listener.apply_prefs(prefs)
        self.assertFalse(current.is_listening())
        self.assertEqual(self.proxy.commands[-1], "proxystop -k grace")
        self.assertIsNone(current.proxy())

    def test_listener_reports_a_proxy_failure(self):
        current = listener.listener()
        self.addCleanup(current.stop)
        self.proxy.close()
        listener.apply_prefs({listener.LISTEN_PREF: True, listener.PORT_TYPE_PREF: "system",
                              proxy.ENABLED_PREF: True, proxy.ADDRESS_PREF: f"127.0.0.1:{self.proxy.port}"})
        self.assertTrue(current.is_listening())  # direct connections still work
        self.assertIn("Could not reach the debugger proxy", current.proxy_error)
        self.assertIn("Could not reach the debugger proxy", listener.describe())


if __name__ == "__main__":
    unittest.main()

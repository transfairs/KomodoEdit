import gzip
import http.client
import os
import socket
import socketserver
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import httpinspector as hi  # noqa: E402
from qtedit.httpinspector import proxy  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(condition, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.01)
    return condition()


class OriginHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _answer(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        self.server.seen.append({"method": self.command, "path": self.path, "headers": dict(self.headers.items()),
                                 "body": body})
        if self.path.startswith("/gzip"):
            data = gzip.compress(b"zipped text")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path.startswith("/chunked"):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            for part in (b"one ", b"two"):
                self.wfile.write(b"%x\r\n%s\r\n" % (len(part), part))
            self.wfile.write(b"0\r\n\r\n")
            return
        data = b"hello " + self.command.encode() + b" " + body
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Set-Cookie", "a=1")
        self.send_header("Set-Cookie", "b=2")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    do_GET = do_POST = do_PUT = do_HEAD = _answer


class Origin:
    def __init__(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), OriginHandler)
        self.server.daemon_threads = True
        self.server.seen = []
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def url(self, path="/"):
        return f"http://127.0.0.1:{self.port}{path}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Echo(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True


class EchoHandler(socketserver.BaseRequestHandler):
    def handle(self):
        while True:
            data = self.request.recv(1024)
            if not data:
                return
            self.request.sendall(b"echo:" + data)


class ModelTestCase(unittest.TestCase):
    def test_requirement(self):
        r = hi.RuleRequirement(hi.RULE_ON_URL, hi.MATCH_USING_STRING, "", "Example")
        self.assertTrue(r.matches("http://www.example.com/"))
        self.assertFalse(r.matches("http://other/"))
        self.assertEqual(r.requirement_text(), "Require 'URL' matches 'Example'")
        r = hi.RuleRequirement(hi.RULE_ON_URL, hi.MATCH_USING_REGEX, "", r"example\.com/\d+")
        self.assertTrue(r.matches("http://example.com/12"))  # anywhere, not only at the start
        self.assertFalse(r.matches("http://example.com/x"))
        self.assertFalse(hi.RuleRequirement(hi.RULE_ON_URL, hi.MATCH_USING_REGEX, "", "(").matches("x"))
        h = hi.RuleRequirement(hi.RULE_ON_HEADER, hi.MATCH_USING_STRING, "Accept", "html")
        self.assertEqual(h.requirement_text(), "Require 'Header' 'Accept' matches 'html'")

    def test_action_texts(self):
        self.assertEqual(hi.RuleAction(hi.ACTION_BREAK).action_text(), "Break")
        self.assertEqual(hi.RuleAction(hi.ACTION_TIMEOUT).action_text(), "Timeout")
        self.assertEqual(hi.RuleAction(hi.ACTION_DELAY, hi.ACTION_FLAG_LITERAL, "100").action_text(),
                         "Delay by 100ms")
        self.assertEqual(hi.RuleAction(hi.ACTION_DELAY, hi.ACTION_FLAG_RANDOM, "1", "5").action_text(),
                         "Delay between 1 - 5ms")
        self.assertEqual(hi.RuleAction(hi.ACTION_MODIFY_FIELD, hi.ACTION_FLAG_METHOD, "PUT").action_text(),
                         "Modify field 'Method' to 'PUT'")
        self.assertEqual(hi.RuleAction(hi.ACTION_MODIFY_FIELD, hi.ACTION_FLAG_DATA, "x").action_text(),
                         "Modify field 'Data' to 'x'")
        self.assertEqual(hi.RuleAction(hi.ACTION_SET_HEADER, 0, "X-A", "1").action_text(), "Set Header 'X-A' to '1'")
        self.assertEqual(hi.RuleAction(hi.ACTION_REMOVE_HEADER, 0, "X-A").action_text(), "Remove Header 'X-A'")
        self.assertEqual(hi.RuleAction(0).action_text(), "UNKNOWN Rule Action")

    def test_delay(self):
        self.assertEqual(hi.RuleAction(hi.ACTION_DELAY, hi.ACTION_FLAG_LITERAL, "250").delay_ms(), 250)
        for _ in range(20):
            self.assertTrue(10 <= hi.RuleAction(hi.ACTION_DELAY, hi.ACTION_FLAG_RANDOM, "20", "10").delay_ms() <= 20)
        self.assertIsNone(hi.RuleAction(hi.ACTION_DELAY, hi.ACTION_FLAG_LITERAL, "x").delay_ms())

    def test_rule_round_trip(self):
        rule = hi.Rule("r", hi.TYPE_REQUEST_RESPONSE, True, True,
                       [hi.RuleRequirement(hi.RULE_ON_HEADER, hi.MATCH_USING_REGEX, "Host", "a")],
                       [hi.RuleAction(hi.ACTION_SET_HEADER, 0, "X", "1")])
        self.assertEqual(rule.rule_text(),
                         "Matches on: Require 'Header' 'Host' matches 'a'. Action: Set Header 'X' to '1'")
        prefs = PrefSet()
        hi.save_ruleset(prefs, [rule])
        loaded = hi.load_ruleset(prefs)
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0].to_pref(), rule.to_pref())
        prefs.set(hi.RULESET_PREF, [{"bad": 1}, "x", rule.to_pref()])
        self.assertEqual(len(hi.load_ruleset(prefs)), 1)
        self.assertEqual(hi.Rule().rule_text(), "Matches on: None. Action: None")

    def test_headers(self):
        headers = hi.Headers([("Set-Cookie", "a"), ("set-cookie", "b"), ("Host", "h")])
        self.assertEqual(headers.get("SET-COOKIE"), "a")
        self.assertEqual(len(headers), 3)  # repeats are kept
        self.assertIn("host", headers)
        headers.set("Set-Cookie", "c")
        self.assertEqual(list(headers), [("Set-Cookie", "c"), ("Host", "h")])
        headers.set("X-New", "1")
        self.assertEqual(headers.names(), ["Set-Cookie", "Host", "X-New"])
        self.assertEqual(headers.pop("host"), "h")
        self.assertNotIn("Host", headers)

    def _pair(self, **kw):
        request = hi.Request("GET", "http://example.com/a?b", "HTTP/1.1",
                             [("Host", "example.com"), ("Accept", "text/html")], b"")
        pair = hi.ReqRespPair(request, "127.0.0.1", 4000)
        headers = [("Content-Type", "text/html; charset=utf-8"), ("Content-Length", "5")]
        pair.response = hi.Response("HTTP/1.1", "200", "OK", headers, b"hello")
        pair.response_time = pair.request_time + 0.25
        return pair

    def test_texts(self):
        pair = self._pair()
        self.assertEqual(pair.text("method"), "GET")
        self.assertEqual(pair.text("url"), "http://example.com/a?b")
        self.assertEqual(pair.text("status"), "200 (OK)")
        self.assertEqual(pair.text("size"), "5")
        self.assertEqual(pair.text("content_type"), "text/html; charset=utf-8")
        self.assertEqual(pair.text("duration"), "0.250")
        self.assertEqual(pair.text("request_ip"), "127.0.0.1")
        self.assertEqual(pair.text("flags"), "")
        self.assertEqual(pair.version, "1.1")
        self.assertRegex(pair.text_time(), r"^\d\d:\d\d:\d\d$")
        self.assertRegex(pair.text_time(now=pair.request_time + 2 * 86400), r"^\w{3} \d\d \d\d:\d\d:\d\d$")
        self.assertRegex(pair.text_time(now=pair.request_time + 400 * 86400), r"\d{4}$")
        pair.response.status = "799"
        self.assertEqual(pair.text("status"), "799 (unknown)")

    def test_gzip_data(self):
        pair = self._pair()
        pair.response.headers.set("Content-Encoding", "gzip")
        pair.set_response_data(gzip.compress("grüße".encode("utf-8")))
        self.assertEqual(pair.decoded_response_data(), "grüße")
        pair.set_decoded_response_data("neu ü")
        self.assertEqual(gzip.decompress(pair.response.data).decode("utf-8"), "neu ü")
        self.assertEqual(pair.response.headers.get("content-length"), str(len(pair.response.data)))
        self.assertEqual(hi.unzip("gzip", b"not gzip"), b"")

    def test_decode_text(self):
        self.assertEqual(hi.decode_text("ä".encode("latin-1"), "text/plain; charset=ISO-8859-1"),
                         ("ä", "ISO-8859-1"))
        self.assertEqual(hi.decode_text(b"\xff\xfe", "")[1], "utf-16")
        self.assertEqual(hi.decode_text(b"\xe4x", "")[1], "latin-1")

    def test_matching(self):
        pair = self._pair()
        rule = hi.Rule("r", hi.TYPE_REQUEST, False, True)
        self.assertFalse(pair.rule_matches_request(rule))  # no requirements
        rule.requirements = [hi.RuleRequirement(hi.RULE_ON_URL, value="example"),
                             hi.RuleRequirement(hi.RULE_ON_METHOD, value="POST")]
        self.assertFalse(pair.rule_matches_request(rule))
        rule.match_any = True
        self.assertTrue(pair.rule_matches_request(rule))
        self.assertFalse(pair.rule_matches_response(rule))  # a request rule
        rule.type = hi.TYPE_RESPONSE
        rule.requirements = [hi.RuleRequirement(hi.RULE_ON_STATUS, value="200"),
                             hi.RuleRequirement(hi.RULE_ON_HEADER, field="content-type", value="HTML")]
        rule.match_any = False
        self.assertTrue(pair.rule_matches_response(rule))
        rule.requirements.append(hi.RuleRequirement(hi.RULE_ON_HEADER, field="X-Missing", value=""))
        self.assertFalse(pair.rule_matches_response(rule))
        rule.requirements = [hi.RuleRequirement(hi.RULE_ON_VERSION, value="1.1"),
                             hi.RuleRequirement(hi.RULE_ON_DATA, value="ell")]
        self.assertTrue(pair.rule_matches_response(rule))
        rule.type = hi.TYPE_REQUEST
        rule.requirements = [hi.RuleRequirement(hi.RULE_ON_CLIENT_IP_ADDRESS, value="127.0.0")]
        self.assertTrue(pair.rule_matches_request(rule))

    def test_all_actions_apply(self):
        """Komodo kept only one of set header, break, delay and timeout."""
        pair = self._pair()
        rule = hi.Rule("r", hi.TYPE_REQUEST_RESPONSE, True, True, actions=[
            hi.RuleAction(hi.ACTION_SET_HEADER, 0, "X-A", "1"),
            hi.RuleAction(hi.ACTION_BREAK),
            hi.RuleAction(hi.ACTION_DELAY, hi.ACTION_FLAG_LITERAL, "50"),
            hi.RuleAction(hi.ACTION_TIMEOUT),
            hi.RuleAction(hi.ACTION_REMOVE_HEADER, 0, "accept"),
            hi.RuleAction(hi.ACTION_MODIFY_FIELD, hi.ACTION_FLAG_URL, "http://other/"),
            hi.RuleAction(hi.ACTION_MODIFY_FIELD, hi.ACTION_FLAG_METHOD, "PUT"),
            hi.RuleAction(hi.ACTION_MODIFY_FIELD, hi.ACTION_FLAG_DATA, "body"),
        ])
        self.assertEqual(pair.perform_request_actions([rule]), (True, True, 50, True))
        self.assertEqual(pair.request.headers.get("x-a"), "1")
        self.assertIsNone(pair.request.headers.get("accept"))
        self.assertEqual((pair.method, pair.url, pair.request.data), ("PUT", "http://other/", b"body"))
        self.assertEqual(pair.request.headers.get("content-length"), "4")
        response_rule = hi.Rule("s", hi.TYPE_RESPONSE, True, True, actions=[
            hi.RuleAction(hi.ACTION_MODIFY_FIELD, hi.ACTION_FLAG_STATUS, "404"),
            hi.RuleAction(hi.ACTION_MODIFY_FIELD, hi.ACTION_FLAG_DATA, "gone"),
        ])
        self.assertEqual(pair.perform_response_actions([rule, response_rule])[0], True)
        self.assertEqual((pair.status, pair.response.reason, pair.response.data), ("404", "Not Found", b"gone"))
        self.assertEqual(pair.response.headers.get("x-a"), "1")

    def test_forwarding_address(self):
        self.assertEqual(proxy.parse_forwarding_address("proxy.local:3128"), ("proxy.local", 3128))
        self.assertEqual(proxy.parse_forwarding_address("proxy.local"), ("proxy.local", 8080))
        self.assertEqual(proxy.parse_forwarding_address("p:0"), ("p", 8080))
        self.assertIsNone(proxy.parse_forwarding_address("p:x"))
        self.assertIsNone(proxy.parse_forwarding_address(""))

    def test_menu_and_prefs_page(self):
        nodes = [{"type": "menu", "id": "menu_tools", "children": [
            {"type": "menuitem", "id": "menu_toolsRx", "children": []},
            {"type": "menuitem", "id": "menu_compareFiles", "children": []}]}]
        ids = [c["id"] for c in hi.insert_menu(nodes)[0]["children"]]
        self.assertEqual(ids, ["menu_toolsRx", "menu_httpInspector", "menu_compareFiles"])
        hi.ensure_registered()
        from qtedit import prefs_panels
        tree_ids = [e.get("id") for e in prefs_panels.load_ui()["tree"]]
        self.assertIn("httpInspectorItem", tree_ids)
        if "ishellItem" in tree_ids:
            self.assertEqual(tree_ids.index("httpInspectorItem") + 1, tree_ids.index("ishellItem"))
        self.assertIn(hi.LISTEN_PORT_PREF, prefs_panels.SUPPORTED_PREFS)


class ProxyBase(unittest.TestCase):
    def setUp(self):
        self.origin = Origin()
        self.addCleanup(self.origin.close)
        self.prefs = PrefSet()
        self.port = free_port()
        self.prefs.set(hi.LISTEN_PORT_PREF, self.port)
        self.inspector = proxy.HttpInspector(self.prefs)
        ok, error = self.inspector.start_listener()
        self.assertTrue(ok, error)
        self.addCleanup(self.inspector.stop_listener)

    def connection(self, timeout=5):
        return http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)

    def fetch(self, path="/", method="GET", body=None, headers=None, url=None):
        conn = self.connection()
        try:
            conn.request(method, url or self.origin.url(path), body=body, headers=headers or {})
            reply = conn.getresponse()
            return reply.status, dict(reply.getheaders()), reply.read()
        finally:
            conn.close()

    def in_thread(self, func):
        result = {}

        def run():
            try:
                result["value"] = func()
            except Exception as error:  # noqa: BLE001
                result["error"] = error
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        return thread, result


class ProxyTestCase(ProxyBase):
    def test_get_recorded(self):
        status, headers, body = self.fetch("/page")
        self.assertEqual((status, body), (200, b"hello GET "))
        self.assertEqual(len(self.inspector.pairs), 1)
        pair = self.inspector.pairs[0]
        self.assertEqual((pair.method, pair.url, pair.status), ("GET", self.origin.url("/page"), "200"))
        self.assertEqual(self.origin.server.seen[0]["path"], "/page")
        self.assertEqual(pair.response.headers.values().count("a=1") + pair.response.headers.values().count("b=2"),
                         2)
        self.assertEqual(pair.client_address, "127.0.0.1")
        self.assertTrue(self.inspector.is_listening)

    def test_post_and_head(self):
        status, _h, body = self.fetch("/form", "POST", body=b"x=1")
        self.assertEqual((status, body), (200, b"hello POST x=1"))
        self.assertEqual(self.origin.server.seen[0]["body"], b"x=1")
        self.assertEqual(self.inspector.pairs[0].decoded_request_data(), "x=1")
        status, headers, body = self.fetch("/h", "HEAD")
        self.assertEqual((status, body), (200, b""))

    def test_keep_alive(self):
        conn = self.connection()
        try:
            for path in ("/1", "/2"):
                conn.request("GET", self.origin.url(path))
                self.assertEqual(conn.getresponse().read(), b"hello GET ")
        finally:
            conn.close()
        self.assertEqual(len(self.inspector.pairs), 2)

    def test_chunked_both_ways(self):
        conn = self.connection()
        try:
            conn.putrequest("POST", self.origin.url("/chunked"))
            conn.putheader("Transfer-Encoding", "chunked")
            conn.endheaders()
            conn.send(b"3\r\nabc\r\n0\r\n\r\n")
            reply = conn.getresponse()
            self.assertEqual(reply.read(), b"one two")
        finally:
            conn.close()
        self.assertEqual(self.origin.server.seen[0]["body"], b"abc")
        pair = self.inspector.pairs[0]
        self.assertIsNone(pair.response.headers.get("transfer-encoding"))
        self.assertEqual(pair.text("size"), "7")

    def test_gzip_response(self):
        status, headers, body = self.fetch("/gzip")
        self.assertEqual(gzip.decompress(body), b"zipped text")
        self.assertEqual(self.inspector.pairs[0].decoded_response_data(), "zipped text")

    def test_rules_change_traffic(self):
        self.inspector.set_ruleset([
            hi.Rule("req", hi.TYPE_REQUEST, False, True, [hi.RuleRequirement(hi.RULE_ON_URL, value="/ruled")],
                    [hi.RuleAction(hi.ACTION_SET_HEADER, 0, "X-Inspected", "yes")]),
            hi.Rule("resp", hi.TYPE_RESPONSE, False, True, [hi.RuleRequirement(hi.RULE_ON_STATUS, value="200")],
                    [hi.RuleAction(hi.ACTION_MODIFY_FIELD, hi.ACTION_FLAG_DATA, "changed"),
                     hi.RuleAction(hi.ACTION_SET_HEADER, 0, "X-Out", "1")]),
            hi.Rule("off", hi.TYPE_REQUEST, False, False, [hi.RuleRequirement(hi.RULE_ON_URL, value="/")],
                    [hi.RuleAction(hi.ACTION_TIMEOUT)]),
        ])
        self.assertEqual(len(hi.load_ruleset(self.prefs)), 3)
        status, headers, body = self.fetch("/ruled")
        self.assertEqual((status, body), (200, b"changed"))
        self.assertEqual(headers.get("X-Out"), "1")
        self.assertEqual(self.origin.server.seen[0]["headers"].get("X-Inspected"), "yes")

    def test_delay_in_ms(self):
        self.inspector.set_ruleset([hi.Rule("d", hi.TYPE_REQUEST, False, True,
                                            [hi.RuleRequirement(hi.RULE_ON_URL, value="/")],
                                            [hi.RuleAction(hi.ACTION_DELAY, hi.ACTION_FLAG_LITERAL, "300")])])
        start = time.time()
        self.assertEqual(self.fetch("/slow")[0], 200)
        elapsed = time.time() - start
        self.assertGreaterEqual(elapsed, 0.28)
        self.assertLess(elapsed, 3)

    def test_timeout_never_answers(self):
        self.inspector.set_ruleset([hi.Rule("t", hi.TYPE_REQUEST, False, True,
                                            [hi.RuleRequirement(hi.RULE_ON_URL, value="/never")],
                                            [hi.RuleAction(hi.ACTION_TIMEOUT)])])
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=0.5)
        conn.request("GET", self.origin.url("/never"))
        with self.assertRaises(socket.timeout):
            conn.getresponse()
        conn.close()
        self.assertEqual(self.origin.server.seen, [])

    def test_gateway_error_and_bad_request(self):
        dead = free_port()
        status, _h, body = self.fetch(url=f"http://127.0.0.1:{dead}/")
        self.assertEqual(status, 502)
        self.assertIn(b"Could not connect", body)
        self.assertEqual(self.inspector.pairs[-1].status, "502")
        status, _h, body = self.fetch(url="/relative")
        self.assertEqual(status, 400)
        self.assertIn(b"Could not understand the query", body)

    def test_connect_tunnel(self):
        echo = Echo(("127.0.0.1", 0), EchoHandler)
        self.addCleanup(echo.server_close)
        self.addCleanup(echo.shutdown)
        threading.Thread(target=echo.serve_forever, daemon=True).start()
        target = f"127.0.0.1:{echo.server_address[1]}"
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            sock.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
            head = b""
            while b"\r\n\r\n" not in head:
                head += sock.recv(1024)
            self.assertTrue(head.startswith(b"HTTP/1.0 200 Connection established"))
            self.assertIn(b"Proxy-agent: Komodo HTTP Inspector", head)
            sock.sendall(b"ping")
            self.assertEqual(sock.recv(1024), b"echo:ping")
        pair = self.inspector.pairs[0]
        self.assertEqual((pair.method, pair.url), ("CONNECT", f"https://{target}"))

    def test_break_needs_window(self):
        self.inspector.break_on_request = True
        self.assertEqual(self.fetch("/free")[0], 200)  # no window: no break

    def test_break_request_edit_and_submit(self):
        self.inspector.add_ui_observer()
        self.inspector.break_on_request = True
        thread, result = self.in_thread(lambda: self.fetch("/held"))
        self.assertTrue(wait_for(lambda: self.inspector.held()))
        pair = self.inspector.held()[0]
        self.assertTrue(pair.flags & hi.FLAGS_BREAK_REQUEST)
        self.assertEqual(self.origin.server.seen, [])
        pair.request.url = self.origin.url("/edited")
        pair.request.headers.set("X-Edited", "1")
        self.inspector.resume(pair)
        thread.join(5)
        self.assertEqual(result["value"][0], 200)
        self.assertEqual(self.origin.server.seen[0]["path"], "/edited")
        self.assertEqual(self.origin.server.seen[0]["headers"].get("X-Edited"), "1")
        self.assertFalse(pair.flags & hi.FLAGS_BREAK)

    def test_breaks_are_one_at_a_time_and_others_pass(self):
        self.inspector.add_ui_observer()
        self.inspector.set_ruleset([hi.Rule("b", hi.TYPE_REQUEST, False, True,
                                            [hi.RuleRequirement(hi.RULE_ON_URL, value="/hold")],
                                            [hi.RuleAction(hi.ACTION_BREAK)])])
        first, first_result = self.in_thread(lambda: self.fetch("/hold1"))
        self.assertTrue(wait_for(lambda: len(self.inspector.held()) == 1))
        second, second_result = self.in_thread(lambda: self.fetch("/hold2"))
        # Other traffic isn't stopped by the held request.
        self.assertEqual(self.fetch("/free")[0], 200)
        time.sleep(0.1)
        self.assertEqual(len(self.inspector.held()), 1)
        held = self.inspector.held()[0]
        self.assertTrue(held.url.endswith("/hold1"))
        self.inspector.resume(held)
        first.join(5)
        self.assertEqual(first_result["value"][0], 200)
        self.assertTrue(wait_for(lambda: self.inspector.held() and self.inspector.held()[0] is not held))
        self.inspector.resume(self.inspector.held()[0])
        second.join(5)
        self.assertEqual(second_result["value"][0], 200)

    def test_respond_with_status(self):
        self.inspector.add_ui_observer()
        self.inspector.break_on_request = True
        thread, result = self.in_thread(lambda: self.fetch("/answer"))
        self.assertTrue(wait_for(lambda: self.inspector.held()))
        pair = self.inspector.held()[0]
        pair.forced_response_status = 404
        self.inspector.resume(pair)
        thread.join(5)
        status, _h, body = result["value"]
        self.assertEqual(status, 404)
        self.assertIn(b"<h1>404</h1>", body)
        self.assertIn(f"Komodo HTTP Inspector, Port {self.port}".encode(), body)
        self.assertEqual(self.origin.server.seen, [])
        self.assertEqual(pair.status, "404")

    def test_break_response(self):
        self.inspector.add_ui_observer()
        self.inspector.break_on_response = True
        thread, result = self.in_thread(lambda: self.fetch("/r"))
        self.assertTrue(wait_for(lambda: self.inspector.held()))
        pair = self.inspector.held()[0]
        self.assertTrue(pair.flags & hi.FLAGS_BREAK_RESPONSE)
        pair.set_decoded_response_data("other")
        pair.response.status = "201"
        self.inspector.resume(pair)
        thread.join(5)
        self.assertEqual(result["value"][0], 201)
        self.assertEqual(result["value"][2], b"other")

    def test_closing_the_window_lets_held_go(self):
        self.inspector.add_ui_observer()
        self.inspector.break_on_request = True
        thread, result = self.in_thread(lambda: self.fetch("/x"))
        self.assertTrue(wait_for(lambda: self.inspector.held()))
        self.inspector.remove_ui_observer()
        thread.join(5)
        self.assertEqual(result["value"][0], 200)

    def test_clear(self):
        self.fetch("/a")
        rows = []
        self.inspector.rows_changed.connect(lambda: rows.append(1))
        self.inspector.clear()
        QCoreApplication.processEvents()
        self.assertEqual(self.inspector.pairs, [])
        self.assertTrue(rows)


class ListenerTestCase(unittest.TestCase):
    def test_busy_port_and_prefs(self):
        prefs = PrefSet()
        busy = socket.socket()
        busy.bind(("127.0.0.1", 0))
        busy.listen(1)
        self.addCleanup(busy.close)
        prefs.set(hi.LISTEN_PORT_PREF, busy.getsockname()[1])
        inspector = proxy.HttpInspector(prefs)
        self.addCleanup(inspector.stop_listener)
        ok, error = inspector.start_listener()
        self.assertFalse(ok)
        self.assertTrue(error.startswith("Listener Error:"))
        self.assertFalse(inspector.is_listening)
        port = free_port()
        prefs.set(hi.LISTEN_PORT_PREF, port)
        self.assertEqual(inspector.port, port)
        prefs.set(hi.ENABLED_AT_STARTUP_PREF, True)  # starts it (pref observer)
        self.assertTrue(inspector.is_listening)
        other = free_port()
        prefs.set(hi.LISTEN_PORT_PREF, other)  # restarts on the new port
        self.assertTrue(inspector.is_listening)
        with socket.create_connection(("127.0.0.1", other), timeout=2):
            pass
        prefs.set(hi.LISTEN_PORT_PREF, 0)
        self.assertEqual(inspector.port, hi.DEFAULT_PORT)
        inspector.stop_listener()
        prefs.set(hi.FORWARDING_ADDRESS_PREF, "up:1234")
        prefs.set(hi.FORWARDING_ENABLED_PREF, True)
        self.assertEqual((inspector.proxy_forwarding_enabled, inspector.proxy_to_host, inspector.proxy_to_port),
                         (True, "up", 1234))
        prefs.set(hi.BREAK_ON_REQUEST_PREF, True)
        self.assertTrue(inspector.break_on_request)

    def test_starts_with_pref(self):
        prefs = PrefSet()
        prefs.set(hi.LISTEN_PORT_PREF, free_port())
        prefs.set(hi.ENABLED_AT_STARTUP_PREF, True)
        inspector = proxy.HttpInspector(prefs)
        self.addCleanup(inspector.stop_listener)
        self.assertTrue(inspector.is_listening)

    def test_forwarding(self):
        upstream = Origin()  # stands in for the upstream proxy: it sees the full URL
        self.addCleanup(upstream.close)
        prefs = PrefSet()
        port = free_port()
        prefs.set(hi.LISTEN_PORT_PREF, port)
        prefs.set(hi.FORWARDING_ADDRESS_PREF, f"127.0.0.1:{upstream.port}")
        prefs.set(hi.FORWARDING_ENABLED_PREF, True)
        inspector = proxy.HttpInspector(prefs)
        self.addCleanup(inspector.stop_listener)
        inspector.start_listener()
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "http://far.example/page?q=1")
        self.assertEqual(conn.getresponse().read(), b"hello GET ")
        conn.close()
        self.assertEqual(upstream.server.seen[0]["path"], "http://far.example:80/page?q=1")
        self.assertEqual(upstream.server.seen[0]["headers"].get("Host"), "far.example")

    def test_stop_releases_held(self):
        origin = Origin()
        self.addCleanup(origin.close)
        prefs = PrefSet()
        port = free_port()
        prefs.set(hi.LISTEN_PORT_PREF, port)
        inspector = proxy.HttpInspector(prefs)
        inspector.start_listener()
        inspector.add_ui_observer()
        inspector.break_on_request = True
        done = threading.Event()

        def run():
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request("GET", origin.url("/"))
                conn.getresponse().read()
            except Exception:  # noqa: BLE001
                pass
            done.set()
        threading.Thread(target=run, daemon=True).start()
        self.assertTrue(wait_for(lambda: inspector.held()))
        inspector.stop_listener()
        self.assertTrue(done.wait(5))
        self.assertFalse(inspector.is_listening)


class WindowTestCase(ProxyBase):
    def setUp(self):
        super().setUp()
        from qtedit.httpinspector import window as w
        self.w = w
        self.win = w.HttpInspectorWindow(self.inspector, self.prefs)
        self.addCleanup(self._close)

    def _close(self):
        if self.win is not None:
            self.win.close()
            self.win.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_rows_and_selection(self):
        self.assertTrue(self.win.windowTitle().startswith("HTTP Inspector: Listening on localhost:"))
        self.assertEqual(self.win.action_start.text(), "Stop Proxy")
        self.fetch("/page", "POST", body=b"a=b")
        self.assertTrue(wait_for(lambda: self.win.tree.topLevelItemCount() == 1 and self.inspector.pairs[0].response))
        wait_for(lambda: self.win.tree.topLevelItem(0).text(self.w.COLUMN_KEYS.index("status")) == "200 (OK)")
        item = self.win.tree.topLevelItem(0)
        self.assertEqual(item.text(self.w.COLUMN_KEYS.index("method")), "POST")
        self.win.tree.setCurrentItem(item)
        self.assertEqual(self.win.command_box.currentText(), "POST")
        self.assertEqual(self.win.url_box.text(), self.origin.url("/page"))
        self.assertEqual(self.win.request_view.getText(), "a=b")
        self.assertEqual(self.win.status_box.text(), "200")
        self.assertEqual(self.win.version_box.currentText(), "1.1")
        self.assertIn(("Set-Cookie", "a=1"), self.win.response_headers.rows())
        self.assertEqual(self.win.response_view.getText(), "hello POST a=b")
        self.assertTrue(self.win.request_buttons.isHidden())
        # Editing marks it modified; revert puts the headers back.
        self.win.response_headers.set_row(0, "X", "Y")
        self.win.response_changed()
        self.assertFalse(self.win.response_buttons.isHidden())
        self.assertEqual(self.win.response_status.text(), "Status: Modified...")
        self.assertEqual(self.win.response_save.text(), "Save")
        request_rows = self.win.request_headers.rows()
        self.win.revert_response()
        self.assertEqual(self.win.response_headers.rows()[0], list(self.inspector.pairs[0].response.headers)[0])
        self.assertEqual(self.win.request_headers.rows(), request_rows)  # untouched (Komodo bug)
        self.assertTrue(self.win.response_buttons.isHidden())
        self.win.clear_history()
        self.assertEqual(self.win.tree.topLevelItemCount(), 0)
        self.assertIsNone(self.win.current)
        self.assertFalse(self.win.url_box.isEnabled())

    def test_break_submit_through_window(self):
        self.win.toggle_break_on_request()
        self.assertTrue(self.win.action_break_request.isChecked())
        thread, result = self.in_thread(lambda: self.fetch("/held"))
        self.assertTrue(wait_for(lambda: self.win.current is not None and self.win.current.flags & hi.FLAGS_BREAK))
        self.assertEqual(self.win.request_save.text(), "Submit")
        self.assertEqual(self.win.request_status.text(), "Status: Waiting to submit...")
        self.assertFalse(self.win.request_respond.isHidden())
        state = self.w.COLUMN_KEYS.index("flags")
        self.assertFalse(self.win.tree.currentItem().icon(state).isNull())
        self.win.request_headers.add_row("X-Window", "1")
        self.win.request_changed()
        self.assertEqual(self.win.request_status.text(), "Status: Modified, waiting to submit...")
        self.win.url_box.setText(self.origin.url("/fromwindow"))
        self.win.save_request()
        thread.join(5)
        self.assertEqual(result["value"][0], 200)
        seen = self.origin.server.seen[0]
        self.assertEqual((seen["path"], seen["headers"].get("X-Window")), ("/fromwindow", "1"))
        self.assertTrue(wait_for(lambda: not self.win.current.flags & hi.FLAGS_BREAK))

    def test_respond_with_menu(self):
        self.win.toggle_break_on_request()
        thread, result = self.in_thread(lambda: self.fetch("/x"))
        self.assertTrue(wait_for(lambda: self.win.current is not None and self.win.current.flags & hi.FLAGS_BREAK))
        menu = self.win.request_respond.menu()
        labels = [a.text() for a in menu.actions()]
        self.assertEqual(labels, ["Timeout", "100...", "200...", "300...", "400...", "500..."])
        four = menu.actions()[4].menu()
        action = next(a for a in four.actions() if a.text() == "403 - Forbidden")
        action.trigger()
        thread.join(5)
        self.assertEqual(result["value"][0], 403)

    def test_break_response_and_enter(self):
        self.win.toggle_break_on_response()
        thread, result = self.in_thread(lambda: self.fetch("/r"))
        self.assertTrue(wait_for(lambda: self.win.current is not None
                                 and self.win.current.flags & hi.FLAGS_BREAK_RESPONSE))
        self.assertEqual(self.win.response_save.text(), "Submit")
        self.win.status_box.setText("404")
        self.win.response_changed()
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        QTest.keyClick(self.win.tree, Qt.Key.Key_Return)
        thread.join(5)
        self.assertEqual(result["value"][0], 404)
        self.assertEqual(self.inspector.pairs[0].response.reason, "Not Found")

    def test_closing_releases(self):
        self.win.toggle_break_on_request()
        thread, result = self.in_thread(lambda: self.fetch("/x"))
        self.assertTrue(wait_for(lambda: self.inspector.held()))
        self.win.close()
        thread.join(5)
        self.assertEqual(result["value"][0], 200)
        self.win.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.win = None

    def test_start_stop_and_columns(self):
        self.win.start_stop()
        self.assertFalse(self.inspector.is_listening)
        self.assertEqual(self.win.windowTitle(), "HTTP Inspector: Stopped")
        self.assertEqual(self.win.action_start.text(), "Start Proxy")
        self.win.start_stop()
        self.assertTrue(self.inspector.is_listening)
        id_column = self.w.COLUMN_KEYS.index("creation_id")
        self.assertTrue(self.win.tree.isColumnHidden(id_column))
        self.win.tree.setColumnHidden(id_column, False)
        self.win._toggle_button_text(False)
        self.win.save_state()
        self.assertFalse(self.prefs.get(self.w.COLUMNS_PREF)["creation_id"]["hidden"])
        self.assertFalse(self.prefs.get(self.w.BUTTON_TEXT_PREF))
        other = self.w.HttpInspectorWindow(self.inspector, self.prefs)
        self.addCleanup(other.close)
        self.assertFalse(other.tree.isColumnHidden(id_column))
        self.assertEqual(other.toolbar.toolButtonStyle().name, "ToolButtonIconOnly")

    def test_image_response(self):
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtGui import QImage
        image = QImage(4, 3, QImage.Format.Format_RGB32)
        image.fill(0xff0000)
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        request = hi.Request("GET", "http://x/i.png")
        pair = hi.ReqRespPair(request)
        pair.response = hi.Response("HTTP/1.1", "200", "OK", [("Content-Type", "image/png")], bytes(data))
        self.win.select_pair(pair)
        self.assertEqual(self.win.response_stack.currentIndex(), 1)
        self.assertEqual(self.win.response_image.pixmap().width(), 4)
        self.assertEqual(self.w.response_language("application/json"), "JavaScript")
        self.assertEqual(self.w.response_language("text/css"), "CSS")
        self.assertEqual(self.w.response_language("application/xhtml+xml"), "HTML")
        self.assertEqual(self.w.response_language("application/octet-stream"), "")

    def test_header_menu(self):
        menu = self.win.request_headers.build_menu()
        new = menu.actions()[0].menu()
        self.assertEqual([a.text() for a in new.actions()][:3], ["Blank header", "", "Accept"])
        self.assertEqual([a.text() for a in menu.actions()][1:], ["Modify", "Delete"])
        response_new = self.win.response_headers.build_menu().actions()[0].menu()
        self.assertIn("WWW-Authenticate", [a.text() for a in response_new.actions()])


class RulesDialogTestCase(unittest.TestCase):
    def setUp(self):
        from qtedit.httpinspector import window as w
        self.w = w
        self.prefs = PrefSet()
        self.inspector = proxy.HttpInspector(self.prefs, start=False)

    def test_rule_dialog_round_trip(self):
        rule = hi.Rule("n", hi.TYPE_RESPONSE, True, True,
                       [hi.RuleRequirement(hi.RULE_ON_HEADER, hi.MATCH_USING_REGEX, "Server", "nginx"),
                        hi.RuleRequirement(hi.RULE_ON_STATUS, hi.MATCH_USING_STRING, "", "500")],
                       [hi.RuleAction(hi.ACTION_DELAY, hi.ACTION_FLAG_RANDOM, "10", "20"),
                        hi.RuleAction(hi.ACTION_MODIFY_FIELD, hi.ACTION_FLAG_STATUS, "503"),
                        hi.RuleAction(hi.ACTION_SET_HEADER, 0, "X", "1")])
        dialog = self.w.RuleDialog(rule, self.prefs)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.result_rule().to_pref(), rule.to_pref())
        first = dialog.requirements.rows[0]
        self.assertTrue(first.field_box.isVisibleTo(dialog))
        self.assertFalse(dialog.requirements.rows[1].field_box.isVisibleTo(dialog))
        delay, modify, header = dialog.actions.rows
        self.assertTrue(delay.delay_box.isVisibleTo(dialog))
        self.assertEqual((delay.label1.text(), delay.label2.text()), ("Between (ms):", "and:"))
        _set = self.w._set_choice
        _set(delay.delay_box, hi.ACTION_FLAG_LITERAL)
        self.assertFalse(delay.value2.isVisibleTo(dialog))
        self.assertTrue(modify.field_box.isVisibleTo(dialog))
        _set(header.type_box, hi.ACTION_BREAK)
        self.assertFalse(header.value1.isVisibleTo(dialog))
        result = dialog.result_rule()
        self.assertEqual(result.actions[0].to_pref(), {"type": hi.ACTION_DELAY, "flags": hi.ACTION_FLAG_LITERAL,
                                                       "value1": "10", "value2": ""})
        self.assertEqual(result.actions[2].to_pref(), {"type": hi.ACTION_BREAK, "flags": 0, "value1": "",
                                                       "value2": ""})
        # + and -, never below one row.
        dialog.requirements.add_row(after=first)
        self.assertEqual(len(dialog.requirements.rows), 3)
        self.assertEqual(dialog.requirements.rows[1].type_box.currentData(), hi.RULE_ON_URL)
        for row in list(dialog.requirements.rows):
            dialog.requirements.remove_row(row)
        self.assertEqual(len(dialog.requirements.rows), 1)
        self.assertFalse(dialog.requirements.rows[0].remove_button.isEnabled())

    def test_new_rule_defaults(self):
        dialog = self.w.RuleDialog(hi.Rule(enabled=True), self.prefs)
        self.addCleanup(dialog.deleteLater)
        rule = dialog.result_rule()
        self.assertEqual([r.type for r in rule.requirements], [hi.RULE_ON_URL])
        self.assertEqual([a.type for a in rule.actions], [hi.ACTION_BREAK])
        self.assertFalse(rule.match_any)
        self.assertTrue(rule.enabled)

    def test_ruleset_dialog(self):
        made = iter([hi.Rule("a", enabled=True), hi.Rule("b", enabled=True), None])
        original = self.w.edit_rule
        self.w.edit_rule = lambda rule, prefs=None, parent=None: next(made)
        self.addCleanup(lambda: setattr(self.w, "edit_rule", original))
        dialog = self.w.RulesetDialog(self.inspector, self.prefs)
        self.addCleanup(dialog.deleteLater)
        dialog.new_rule()
        dialog.new_rule()
        self.assertEqual([r.name for r in self.inspector.ruleset], ["a", "b"])
        self.assertEqual([r["name"] for r in self.prefs.get(hi.RULESET_PREF)], ["a", "b"])
        dialog.tree.setCurrentItem(dialog.tree.topLevelItem(1))
        dialog.move_rule_up()
        self.assertEqual([r.name for r in self.inspector.ruleset], ["b", "a"])
        self.assertEqual(dialog.current_row(), 0)
        dialog.move_rule_down()
        self.assertEqual([r.name for r in self.inspector.ruleset], ["a", "b"])
        dialog.edit_rule()  # cancelled: unchanged
        self.assertEqual([r.name for r in self.inspector.ruleset], ["a", "b"])
        from PySide6.QtCore import Qt
        dialog.tree.topLevelItem(0).setCheckState(3, Qt.CheckState.Unchecked)
        self.assertTrue(dialog.modified)
        self.assertEqual(dialog.tree.topLevelItem(1).text(1), "Request")
        dialog.close()
        self.assertFalse(self.inspector.ruleset[0].enabled)
        dialog.tree.setCurrentItem(dialog.tree.topLevelItem(0))
        dialog.delete_rule()
        self.assertEqual([r.name for r in self.inspector.ruleset], ["b"])


class MainWindowTestCase(unittest.TestCase):
    def test_wired(self):
        from PySide6.QtWidgets import QMenu
        from qtedit.main_window import MainWindow
        from qtedit.httpinspector import window as w
        from qtedit import toolbar
        window = MainWindow()
        self.addCleanup(lambda: (window.close_without_asking() if hasattr(window, "close_without_asking")
                                 else window.close()))
        self.assertIn(hi.COMMAND, window._komodo_commands())
        tools = [m for m in window.menuBar().findChildren(QMenu) if m.title().replace("&", "") == "Tools"]
        self.assertTrue(tools)
        labels = [a.text().replace("&", "").split("\t")[0] for a in tools[0].actions()]
        self.assertIn("HTTP Inspector", labels)
        self.assertEqual(labels.index("HTTP Inspector") + 1, labels.index("Compare Files..."))
        ids = [b.id for g in toolbar.LEFT for b in g.buttons]
        self.assertEqual(ids[ids.index("buttonRxToolkit") + 1], "httpInspectorButton")
        self.assertIsNone(proxy.existing_service())  # not started without the pref
        inspector_window = window._http_inspector()
        self.addCleanup(proxy.shutdown)
        self.assertIs(w.current_window(), inspector_window)
        self.assertIs(window._http_inspector(), inspector_window)
        self.assertIsNotNone(proxy.existing_service())
        self.assertFalse(proxy.existing_service().is_listening)
        inspector_window.close()
        inspector_window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertIsNone(w.current_window())

        from qtedit.prefs_dialog import PreferencesDialog
        dialog = PreferencesDialog(window)
        self.addCleanup(dialog.deleteLater)
        self.assertIsNotNone(dialog.item_for("httpInspectorItem"))
        dialog.show_panel("httpInspectorItem")
        panel = dialog.panel(hi.PANEL_URL)
        self.assertTrue(all(binding.supported for binding in panel.bindings))
        self.assertEqual(panel.elements[hi.LISTEN_PORT_PREF].text(), "8080")
        self.assertTrue(panel.elements[hi.LOCAL_ONLY_PREF].isChecked())
        self.assertFalse(panel.elements[hi.FORWARDING_ADDRESS_PREF].isEnabled())
        panel.elements[hi.FORWARDING_ENABLED_PREF].setChecked(True)
        self.assertTrue(panel.elements[hi.FORWARDING_ADDRESS_PREF].isEnabled())
        panel.elements[hi.LISTEN_PORT_PREF].setText("8888")
        changes = dialog.changes()
        self.assertEqual(changes[hi.LISTEN_PORT_PREF], 8888)
        self.assertIs(changes[hi.FORWARDING_ENABLED_PREF], True)


if __name__ == "__main__":
    unittest.main()

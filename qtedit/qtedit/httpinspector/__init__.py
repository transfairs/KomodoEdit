"""Komodo IDE's HTTP Inspector (modules/httpinspector): a local HTTP
proxy that records every request and response going through it, can
stop one so it can be edited before it goes on, and changes, delays or
drops them by rules.

This module holds the data: the rules (koHttpInspectorRule with its
requirements and actions), the recorded request/response pairs
(koProxyReqRespPair) and how a rule matches and changes a pair. The
proxy is in httpinspector/proxy.py, the windows in httpinspector/window.py.

Komodo bugs not copied:
- a matching rule's actions after its first set-header, break or delay
  were dropped (an elif chain kept only one kind per pair);
- delays ran in seconds while the rule dialog asks for milliseconds;
- a regex requirement only matched at the start of the value;
- the header list lost the case and repeats of header names
  (Set-Cookie twice kept one);
- the rule texts named the wrong field ("Modify field" showed the field
  after the chosen one, a header requirement didn't show its header) and
  the description lost its "Matches on" part.
"""

import gzip
import http
import random
import re
import time
import zlib

from qtedit import keybindings

# koIHttpInspectorReqRespPair flags.
FLAGS_NONE = 0
FLAGS_REQUEST_MODIFIED = 1
FLAGS_RESPONSE_MODIFIED = 2
FLAGS_BREAK_REQUEST = 4
FLAGS_BREAK_RESPONSE = 8
FLAGS_BREAK = 12

# koIHttpInspectorRuleRequirement.
RULE_ON_FLAGS = 1
RULE_ON_METHOD = 2
RULE_ON_URL = 3
RULE_ON_CLIENT_IP_ADDRESS = 4
RULE_ON_STATUS = 5
RULE_ON_VERSION = 6
RULE_ON_DATA = 7
RULE_ON_HEADER = 8
MATCH_USING_STRING = 1
MATCH_USING_REGEX = 2

# koIHttpInspectorRuleAction.
ACTION_BREAK = 1
ACTION_DELAY = 2
ACTION_TIMEOUT = 3
ACTION_MODIFY_FIELD = 4
ACTION_SET_HEADER = 5
ACTION_REMOVE_HEADER = 6
ACTION_FLAG_LITERAL = 1
ACTION_FLAG_RANDOM = 2
ACTION_FLAG_METHOD = 3
ACTION_FLAG_URL = 4
ACTION_FLAG_CLIENT_IP = 5
ACTION_FLAG_STATUS = 6
ACTION_FLAG_DATA = 7

# koIHttpInspectorRule.
TYPE_REQUEST = 1
TYPE_RESPONSE = 2
TYPE_REQUEST_RESPONSE = 3

TIMEOUT = -1  # a delay or forced status meaning: never answer

# Prefs (prefs.p.xml and pref-http-inspector.xul).
ENABLED_AT_STARTUP_PREF = "httpInspector_enabledAtStartup"
LISTEN_PORT_PREF = "httpInspector_listenPort"
LOCAL_ONLY_PREF = "httpInspector_acceptLocalConnectionsOnly"
BREAK_ON_REQUEST_PREF = "httpInspector_breakOnRequest"
BREAK_ON_RESPONSE_PREF = "httpInspector_breakOnResponse"
FORWARDING_ENABLED_PREF = "httpInspector_proxyForwardingEnabled"
FORWARDING_ADDRESS_PREF = "httpInspector_proxyForwardingAddress"
RULESET_PREF = "httpInspector_ruleset"
DEFAULT_PORT = 8080

REQUIREMENT_TYPE_TEXT = ["(Unset)", "Flags", "Method", "URL", "Client IP Address", "Status", "Version",
                         "Data", "Header"]
ACTION_TYPE_TEXT = ["(Unset)", "Break", "Delay", "Timeout", "Modify field", "Set Header", "Remove Header"]
MODIFY_FIELD_TEXT = {ACTION_FLAG_METHOD: "Method", ACTION_FLAG_URL: "URL", ACTION_FLAG_CLIENT_IP: "Client IP",
                     ACTION_FLAG_STATUS: "Status", ACTION_FLAG_DATA: "Data"}
RULE_TYPE_TEXT = {TYPE_REQUEST: "Request", TYPE_RESPONSE: "Response", TYPE_REQUEST_RESPONSE: "Both"}


def status_text(code):
    """twisted.web.http.RESPONSES: the reason phrase for a status code."""
    try:
        return http.HTTPStatus(int(code)).phrase
    except ValueError:
        return ""


def _int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# Rules ---------------------------------------------------------------------------

class RuleRequirement:
    """koHttpInspectorRuleRequirement: what a rule matches on."""

    def __init__(self, type=RULE_ON_URL, match_type=MATCH_USING_STRING, field="", value=""):
        self.type = type
        self.match_type = match_type
        self.field = field  # the header's name, for a header requirement
        self.value = value

    def requirement_text(self):
        name = REQUIREMENT_TYPE_TEXT[self.type] if 0 <= self.type < len(REQUIREMENT_TYPE_TEXT) else "(Unset)"
        if self.type == RULE_ON_HEADER:
            return f"Require '{name}' '{self.field}' matches '{self.value}'"
        return f"Require '{name}' matches '{self.value}'"

    def matches(self, value):
        """A regex anywhere in the value, or the text in it (ignoring case)."""
        value = value or ""
        if self.match_type == MATCH_USING_REGEX:
            try:
                return re.search(self.value, value) is not None
            except re.error:
                return False
        return self.value.lower() in value.lower()

    def copy(self):
        return RuleRequirement(self.type, self.match_type, self.field, self.value)

    def to_pref(self):
        return {"type": self.type, "match_type": self.match_type, "field": self.field, "value": self.value}

    @classmethod
    def from_pref(cls, data):
        if not isinstance(data, dict) or "type" not in data:
            return None
        return cls(_int(data.get("type")), _int(data.get("match_type"), MATCH_USING_STRING),
                   str(data.get("field") or ""), str(data.get("value") or ""))

    def __eq__(self, other):
        return isinstance(other, RuleRequirement) and self.to_pref() == other.to_pref()


class RuleAction:
    """koHttpInspectorRuleAction: what a matching rule does. value1 and
    value2 by type: delay (literal) ms / -, delay (random) min ms / max
    ms, modify field the new value / -, set header name / value, remove
    header name / -."""

    def __init__(self, type=ACTION_BREAK, flags=0, value1="", value2=""):
        self.type = type
        self.flags = flags
        self.value1 = value1
        self.value2 = value2

    def action_text(self):
        name = ACTION_TYPE_TEXT[self.type] if 0 <= self.type < len(ACTION_TYPE_TEXT) else ""
        if self.type in (ACTION_BREAK, ACTION_TIMEOUT):
            return name
        if self.type == ACTION_DELAY:
            if self.flags == ACTION_FLAG_RANDOM:
                return f"{name} between {self.value1} - {self.value2}ms"
            return f"{name} by {self.value1}ms"
        if self.type == ACTION_MODIFY_FIELD:
            return f"{name} '{MODIFY_FIELD_TEXT.get(self.flags, '(Unset)')}' to '{self.value1}'"
        if self.type == ACTION_SET_HEADER:
            return f"{name} '{self.value1}' to '{self.value2}'"
        if self.type == ACTION_REMOVE_HEADER:
            return f"{name} '{self.value1}'"
        return "UNKNOWN Rule Action"

    def delay_ms(self):
        """The delay this action asks for, in ms, or None."""
        try:
            if self.flags == ACTION_FLAG_RANDOM:
                low, high = int(self.value1), int(self.value2)
                return random.randint(min(low, high), max(low, high))
            return int(self.value1)
        except ValueError:
            return None

    def copy(self):
        return RuleAction(self.type, self.flags, self.value1, self.value2)

    def to_pref(self):
        return {"type": self.type, "flags": self.flags, "value1": self.value1, "value2": self.value2}

    @classmethod
    def from_pref(cls, data):
        if not isinstance(data, dict) or "type" not in data:
            return None
        return cls(_int(data.get("type")), _int(data.get("flags")), str(data.get("value1") or ""),
                   str(data.get("value2") or ""))

    def __eq__(self, other):
        return isinstance(other, RuleAction) and self.to_pref() == other.to_pref()


class Rule:
    """koHttpInspectorRule: when (all or any of the requirements, on
    requests, responses or both) and what (the actions)."""

    def __init__(self, name="", type=TYPE_REQUEST, match_any=False, enabled=False, requirements=None,
                 actions=None):
        self.name = name
        self.type = type
        self.match_any = match_any
        self.enabled = enabled
        self.requirements = list(requirements or [])
        self.actions = list(actions or [])

    def rule_text(self):
        matches = "; ".join(r.requirement_text() for r in self.requirements) or "None"
        actions = "; ".join(a.action_text() for a in self.actions) or "None"
        return f"Matches on: {matches}. Action: {actions}"

    def has_action(self, action_type):
        return any(a.type == action_type for a in self.actions)

    def copy(self):
        return Rule(self.name, self.type, self.match_any, self.enabled,
                    [r.copy() for r in self.requirements], [a.copy() for a in self.actions])

    def to_pref(self):
        return {"name": self.name, "type": self.type, "match_any": self.match_any, "enabled": self.enabled,
                "requirements": [r.to_pref() for r in self.requirements],
                "actions": [a.to_pref() for a in self.actions]}

    @classmethod
    def from_pref(cls, data):
        if not isinstance(data, dict) or "name" not in data:
            return None
        requirements = [r for r in map(RuleRequirement.from_pref, data.get("requirements") or []) if r]
        actions = [a for a in map(RuleAction.from_pref, data.get("actions") or []) if a]
        return cls(str(data.get("name") or ""), _int(data.get("type"), TYPE_REQUEST),
                   bool(data.get("match_any")), bool(data.get("enabled")), requirements, actions)


def load_ruleset(prefs):
    data = prefs.get(RULESET_PREF, None)
    if not isinstance(data, list):
        return []
    return [r for r in map(Rule.from_pref, data) if r]


def save_ruleset(prefs, rules):
    prefs.set(RULESET_PREF, [r.to_pref() for r in rules])


# Headers -------------------------------------------------------------------------

class Headers:
    """The header lines of a message in their order, with names compared
    ignoring case (caselessDict.CaselessDict, without losing the case
    or a repeated name)."""

    def __init__(self, items=None):
        self.items = [[str(n), str(v)] for n, v in (items or [])]

    def __iter__(self):
        return iter([tuple(i) for i in self.items])

    def __len__(self):
        return len(self.items)

    def __contains__(self, name):
        return any(n.lower() == name.lower() for n, _v in self.items)

    def get(self, name, default=None):
        for n, v in self.items:
            if n.lower() == name.lower():
                return v
        return default

    def set(self, name, value):
        """The first such header gets the value, others go; a new one goes last."""
        lower = name.lower()
        found = False
        kept = []
        for item in self.items:
            if item[0].lower() == lower:
                if found:
                    continue
                item[1] = str(value)
                found = True
            kept.append(item)
        if not found:
            kept.append([name, str(value)])
        self.items = kept

    def pop(self, name):
        lower = name.lower()
        value = self.get(name)
        self.items = [i for i in self.items if i[0].lower() != lower]
        return value

    def names(self):
        return [n for n, _v in self.items]

    def values(self):
        return [v for _n, v in self.items]

    def copy(self):
        return Headers(self.items)


# Request/response pairs ------------------------------------------------------------

def _charset(content_type):
    match = re.search(r"charset\s*=\s*\"?([\w.:-]+)", content_type or "", re.I)
    return match.group(1) if match else None


def decode_text(data, content_type=""):
    """Bytes as text and the encoding used: a BOM's, the charset's, UTF-8,
    else Latin-1 (koEncodingServices.getUnicodeEncodedString)."""
    if not data:
        return "", None
    for bom, encoding in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if data.startswith(bom):
            return data.decode(encoding, "replace"), encoding
    charset = _charset(content_type)
    for encoding in ([charset] if charset else []) + ["utf-8"]:
        try:
            return data.decode(encoding), encoding
        except (LookupError, UnicodeDecodeError):
            continue
    return data.decode("latin-1"), "latin-1"


def unzip(encoding, data):
    """_unzipData (gzip, and deflate); b"" when it can't be unpacked."""
    encoding = (encoding or "").lower().strip()
    try:
        if encoding in ("gzip", "x-gzip"):
            return gzip.decompress(data)
        if encoding == "deflate":
            try:
                return zlib.decompress(data)
            except zlib.error:
                return zlib.decompress(data, -zlib.MAX_WBITS)
    except (OSError, EOFError, zlib.error):
        return b""
    return data


def zip_data(encoding, data):
    encoding = (encoding or "").lower().strip()
    if encoding in ("gzip", "x-gzip"):
        return gzip.compress(data, 9)
    if encoding == "deflate":
        return zlib.compress(data, 9)
    return data


class Message:
    """One side of a pair: the start line's fields, headers and body."""

    def __init__(self, headers=None, data=b""):
        self.headers = headers if isinstance(headers, Headers) else Headers(headers)
        self.data = data or b""
        self.encoding = None  # what the decoded text was decoded with

    def decoded_data(self):
        if not self.data:
            return ""
        data = self.data
        zipped = self.headers.get("content-encoding")
        if zipped:
            data = unzip(zipped, data)
        text, self.encoding = decode_text(data, self.headers.get("content-type", ""))
        return text

    def encode_text(self, text):
        """The text back into body bytes (encoded and zipped like before)."""
        encoding = self.encoding
        if encoding is None:
            encoding = _charset(self.headers.get("content-type", "")) or "utf-8"
        try:
            data = text.encode(encoding)
        except (LookupError, UnicodeEncodeError):
            data = text.encode("utf-8")
        zipped = self.headers.get("content-encoding")
        return zip_data(zipped, data) if zipped else data


class Request(Message):
    def __init__(self, method="GET", url="", version="HTTP/1.1", headers=None, data=b""):
        super().__init__(headers, data)
        self.method = method
        self.url = url
        self.version = version


class Response(Message):
    def __init__(self, version="HTTP/1.1", status="200", reason="", headers=None, data=b""):
        super().__init__(headers, data)
        self.version = version
        self.status = str(status)
        self.reason = reason


class ReqRespPair:
    """koProxyReqRespPair: one request and (once it came) its response."""

    _next_id = 0

    def __init__(self, request=None, client_address="", client_port=0):
        ReqRespPair._next_id += 1
        self.creation_id = ReqRespPair._next_id
        self.flags = FLAGS_NONE
        self.forced_response_status = 0
        self.client_address = client_address
        self.client_port = client_port
        self.request = request
        self.request_time = time.time() if request is not None else 0
        self.response = None
        self.response_time = 0

    # The list's columns (getText_*).
    def text(self, column):
        return getattr(self, f"text_{column}", lambda: "")()

    def text_creation_id(self):
        return str(self.creation_id)

    def text_time(self, now=None):
        if not self.request:
            return ""
        age = (now if now is not None else time.time()) - self.request_time
        local = time.localtime(self.request_time)
        if age < 86400:
            return time.strftime("%H:%M:%S", local)
        if age < 365 * 86400:
            return time.strftime("%b %d %H:%M:%S", local)
        return time.strftime("%b %d %H:%M:%S %Y", local)

    def text_request_ip(self):
        return self.client_address

    def text_duration(self):
        if self.request and self.response:
            return "%0.3f" % (self.response_time - self.request_time)
        return ""

    def text_method(self):
        return self.request.method if self.request else ""

    def text_status(self):
        if not self.response or not self.response.status:
            return ""
        return "%s (%s)" % (self.response.status, status_text(self.response.status) or "unknown")

    def text_size(self):
        if not self.response:
            return ""
        length = self.response.headers.get("content-length")
        return length if length is not None else str(len(self.response.data))

    def text_content_type(self):
        return self.response.headers.get("content-type", "") if self.response else ""

    def text_url(self):
        return self.request.url if self.request else ""

    # Fields.
    @property
    def method(self):
        return self.text_method()

    @property
    def url(self):
        return self.text_url()

    @property
    def status(self):
        return self.response.status if self.response else ""

    @property
    def version(self):
        """The response's HTTP version without "HTTP/"."""
        return self.response.version.split("HTTP/")[-1] if self.response else ""

    def set_version(self, value):
        if self.response:
            self.response.version = "HTTP/" + str(value)

    @property
    def content_type(self):
        return self.text_content_type()

    def decoded_request_data(self):
        return self.request.decoded_data() if self.request else ""

    def decoded_response_data(self):
        return self.response.decoded_data() if self.response else ""

    def set_request_data(self, data):
        """The body, with its Content-Length (always, not just for POST:
        a PUT's length must be right too)."""
        self.request.data = data
        if data or "content-length" in self.request.headers:
            self.request.headers.set("Content-Length", str(len(data)))

    def set_response_data(self, data):
        self.response.data = data
        self.response.headers.set("Content-Length", str(len(data)))

    def set_decoded_request_data(self, text):
        if self.request:
            self.set_request_data(self.request.encode_text(text))

    def set_decoded_response_data(self, text):
        if self.response:
            self.set_response_data(self.response.encode_text(text))

    # Rules.
    def rule_matches_request(self, rule):
        if not self.request or not rule.type & TYPE_REQUEST:
            return False
        return self._rule_matches(rule, {
            RULE_ON_URL: self.url, RULE_ON_METHOD: self.method,
            RULE_ON_CLIENT_IP_ADDRESS: self.client_address,
            RULE_ON_DATA: lambda: self.decoded_request_data(),
        }, self.request.headers)

    def rule_matches_response(self, rule):
        if not self.response or not rule.type & TYPE_RESPONSE:
            return False
        return self._rule_matches(rule, {
            RULE_ON_URL: self.url, RULE_ON_METHOD: self.method, RULE_ON_STATUS: self.status,
            RULE_ON_VERSION: self.version, RULE_ON_CLIENT_IP_ADDRESS: self.client_address,
            RULE_ON_DATA: lambda: self.decoded_response_data(),
        }, self.response.headers)

    @staticmethod
    def _rule_matches(rule, fields, headers):
        """No requirements: no match. Else all of them or any of them."""
        matched = False
        for requirement in list(rule.requirements):
            matched = False
            if requirement.type == RULE_ON_HEADER:
                value = headers.get(requirement.field)
                matched = value is not None and requirement.matches(value)
            elif requirement.type in fields:
                value = fields[requirement.type]
                matched = requirement.matches(value() if callable(value) else value)
            if rule.match_any and matched:
                return True
            if not rule.match_any and not matched:
                return False
        return matched

    def perform_request_actions(self, rules):
        """(modified, is_break, delay in ms or None, is_timeout)."""
        if not self.request:
            return False, False, None, False
        return self._perform(rules, TYPE_REQUEST, self.request.headers, {
            ACTION_FLAG_URL: lambda v: setattr(self.request, "url", v),
            ACTION_FLAG_METHOD: lambda v: setattr(self.request, "method", v),
            ACTION_FLAG_DATA: self.set_decoded_request_data,
            ACTION_FLAG_CLIENT_IP: lambda v: setattr(self, "client_address", v),
        })

    def perform_response_actions(self, rules):
        if not self.response:
            return False, False, None, False
        return self._perform(rules, TYPE_RESPONSE, self.response.headers, {
            ACTION_FLAG_STATUS: self._set_status,
            ACTION_FLAG_DATA: self.set_decoded_response_data,
        })

    def _set_status(self, value):
        self.response.status = str(value)
        reason = status_text(value)
        if reason:
            self.response.reason = reason

    @staticmethod
    def _perform(rules, rule_type, headers, setters):
        modified = is_break = is_timeout = False
        delay = None
        for rule in rules:
            if not rule.type & rule_type:
                continue
            for action in list(rule.actions):
                if action.type == ACTION_SET_HEADER and action.value1:
                    headers.set(action.value1, action.value2)
                    modified = True
                elif action.type == ACTION_REMOVE_HEADER and action.value1:
                    headers.pop(action.value1)
                    modified = True
                elif action.type == ACTION_BREAK:
                    is_break = True
                elif action.type == ACTION_DELAY:
                    ms = action.delay_ms()
                    if ms:
                        delay = ms
                elif action.type == ACTION_TIMEOUT:
                    is_timeout = True
                elif action.type == ACTION_MODIFY_FIELD and action.flags in setters:
                    setters[action.flags](action.value1)
                    modified = True
        return modified, is_break, delay, is_timeout


# Commands, menu, toolbar and preferences ------------------------------------------------

COMMAND = "cmd_httpInspector"
COMMAND_DESCRIPTION = "Tools: HTTP Inspector"
WINDOW_COMMANDS = {
    "cmd_httpInspector_startDebugger": "HTTP Inspector: Start/Stop the http inspector",
    "cmd_httpInspector_breakRequest": "HTTP Inspector: Break on every Request",
    "cmd_httpInspector_breakResponse": "HTTP Inspector: Break on every Response",
    "cmd_httpInspector_clear": "HTTP Inspector: Clear proxy history",
    "cmd_httpInspector_saveRequest": "HTTP Inspector: Saves/submits the request changes",
    "cmd_httpInspector_revertRequest": "HTTP Inspector: Revert the request to previous state",
    "cmd_httpInspector_saveResponse": "HTTP Inspector: Saves/submits the response changes",
    "cmd_httpInspector_revertResponse": "HTTP Inspector: Revert the response to previous state",
    "cmd_httpInspector_toggleButtonText": "HTTP Inspector: Show/Hide Toolbar Button Text",
}
keybindings.register_description(COMMAND, COMMAND_DESCRIPTION)

MENU_ANCHOR = "menu_compareFiles"  # insertbefore
MENU_ITEM = {"type": "menuitem", "id": "menu_httpInspector", "label": "HTTP Inspector", "accesskey": "H",
             "command": COMMAND, "children": []}


def insert_menu(nodes):
    """menus.json's menubar nodes with Tools > HTTP Inspector before
    Compare Files (overlay.xul)."""
    def walk(children):
        result = []
        for child in children:
            if child.get("id") == MENU_ANCHOR:
                result.append(dict(MENU_ITEM))
            if child.get("children"):
                child = dict(child, children=walk(child["children"]))
            result.append(child)
        return result
    return walk(nodes)


# Preferences > HTTP Inspector (pref-http-inspector.xul), before Interactive Shell.
PANEL_URL = "chrome://httpinspector/content/pref-http-inspector.xul"
PANEL_ENTRY = {"label": "HTTP Inspector", "id": "httpInspectorItem", "url": PANEL_URL,
               "helptag": "http_inspector_preferences", "advanced": True}
PREFS = (ENABLED_AT_STARTUP_PREF, LISTEN_PORT_PREF, LOCAL_ONLY_PREF, FORWARDING_ENABLED_PREF,
         FORWARDING_ADDRESS_PREF)


def panel_node():
    return {"tag": "window", "attrs": {"id": "httpInspectorPrefWindow", "orient": "vertical"}, "children": [
        {"tag": "vbox", "attrs": {"id": "http-inspector-prefs-vbox", "flex": "1", "class": "autoscroll"},
         "children": [
             {"tag": "groupbox", "attrs": {"orient": "vertical"}, "children": [
                 {"tag": "caption", "attrs": {"label": "HTTP Inspector Options"}},
                 {"tag": "separator", "attrs": {"class": "thin"}},
                 {"tag": "checkbox", "attrs": {
                     "id": ENABLED_AT_STARTUP_PREF, "pref": "true", "prefstring": ENABLED_AT_STARTUP_PREF,
                     "prefattribute": "checked",
                     "label": "Run HTTP Inspector in the background when Komodo starts up."}},
                 {"tag": "vbox", "attrs": {"id": "vbox_httpInspector"}, "children": [
                     {"tag": "description", "text": "The HTTP inspector listens for HTTP connections on the "
                                                    "specified port. Note: most proxies use the port 8080."},
                     {"tag": "separator", "attrs": {"class": "thin"}},
                     {"tag": "label", "attrs": {"value": "Listen on port:"}},
                     {"tag": "textbox", "attrs": {"id": LISTEN_PORT_PREF, "size": "5", "pref": "true"}},
                     {"tag": "checkbox", "attrs": {
                         "id": LOCAL_ONLY_PREF, "pref": "true", "prefstring": LOCAL_ONLY_PREF,
                         "prefattribute": "checked",
                         "label": "Only accept connections from the local machine"}},
                 ]},
             ]},
             {"tag": "groupbox", "attrs": {"id": "httpInspector_proxyForwardingGroup", "orient": "vertical"},
              "children": [
                  {"tag": "caption", "attrs": {"label": "HTTP Inspector - Proxy forwarding"}},
                  {"tag": "description", "text": "Forward HTTP connections which the HTTP Inspector "
                                                 "receives, on to the proxy at this address."},
                  {"tag": "separator", "attrs": {"class": "thin"}},
                  {"tag": "checkbox", "attrs": {
                      "id": FORWARDING_ENABLED_PREF, "pref": "true", "prefstring": FORWARDING_ENABLED_PREF,
                      "prefattribute": "checked", "label": "Enable proxy forwarding"}},
                  {"tag": "vbox", "attrs": {"id": "vbox_httpInspector_forwarding"}, "children": [
                      {"tag": "label", "attrs": {"value": "Forward proxy connections on to this host:"}},
                      {"tag": "textbox", "attrs": {"id": FORWARDING_ADDRESS_PREF, "size": "20", "pref": "true"}},
                  ]},
              ]},
         ]},
    ]}


def _panel_script():
    from PySide6.QtCore import QObject

    class HttpInspectorPanelScript(QObject):
        """pref-http-inspector.js's doEnabling: the forwarding address only
        with forwarding on."""

        def __init__(self, panel):
            super().__init__(panel)
            self.box = panel.elements.get(FORWARDING_ADDRESS_PREF)
            self.check = panel.elements.get(FORWARDING_ENABLED_PREF)
            if self.check is not None:
                self.check.toggled.connect(lambda _on: self.update())

        def loaded(self):
            self.update()

        def update(self):
            if self.box is not None and self.check is not None:
                self.box.setEnabled(self.check.isChecked())
    return HttpInspectorPanelScript


_registered = False


def ensure_registered():
    """The preferences page, once."""
    global _registered
    if _registered:
        return
    _registered = True
    from qtedit import prefs_panels
    ui = prefs_panels.load_ui()
    ids = [e.get("id") for e in ui["tree"]]
    # insertbefore="ishellItem": after whatever is before Interactive Shell.
    after = ids[ids.index("ishellItem") - 1] if "ishellItem" in ids and ids.index("ishellItem") > 0 else None
    prefs_panels.register_panel(dict(PANEL_ENTRY), panel_node(), after=after)
    prefs_panels.SUPPORTED_PREFS.update(PREFS)
    prefs_panels.PANEL_SCRIPTS["pref-http-inspector.xul"] = _panel_script()

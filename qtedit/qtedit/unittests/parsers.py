"""The Unit Testing output parsers (Komodo IDE's unittest/parsers/*.js):
TAP, TeamCity, Go testing and pytest. Each takes the test command's
stdout piece by piece (feed) and returns the entries it made or changed,
by uuid:

    {"uuid", "summary", "group", "number", "duration",
     "location": {"path", "line", "symbol", "search"},
     "data": {"message" | "details" | "expected" | "actual" | ...},
     "state": "running" | "done", "result": "" | "ok" | "not ok" | "error"}

Unlike Komodo's, they keep a line that a read cut in two until its end
arrives.
"""

import re
import uuid as _uuid


def new_uuid():
    return str(_uuid.uuid4())


def summary_of(name):
    """A test name as a summary: separators become spaces."""
    return re.sub(r"[._-]", " ", name)


class LineParser:
    """Whole lines from the pieces fed."""

    def __init__(self):
        self._partial = ""

    def feed(self, text):
        results = {}
        text = self._partial + text
        lines = re.split(r"\r\n|\n", text)
        self._partial = lines.pop()
        for line in lines:
            self.line(line, results)
        return results

    def finish(self):
        """The command ended: the last line, if it had no newline."""
        results = {}
        if self._partial:
            line, self._partial = self._partial, ""
            self.line(line, results)
        return results

    def line(self, line, results):
        raise NotImplementedError


class TapParser(LineParser):
    """TAP (Test Anything Protocol), as prove, Komodo's mocha reporter and
    rspec_tap write it."""

    # ./t/00_compile.t ....... (older prove) or ./t/basic.t .. (newer)
    SUITE_RX = re.compile(r"^([^\s].+?)\s\.\.+\s?$")
    # ok 1 - test name
    TEST_RX = re.compile(r"^([\w\s]+?)\s(\d+)[\s-]+(.*)$")

    def __init__(self):
        super().__init__()
        self.suite = ""
        self.last = None
        self.parsing_error = None

    def line(self, line, results):
        if not line:
            return
        if line[:3] in ("ok ", "not"):
            match = self.TEST_RX.match(line)
            if match:
                result, number, summary = match.groups()
                entry = {
                    "uuid": new_uuid(),
                    "summary": re.sub(r"(\w)[._-](\w)", r"\1 \2", summary),
                    "number": number,
                    "group": self.suite,
                    "location": {"path": self.suite, "symbol": summary, "search": summary},
                    "data": {"message": ""},
                    "state": "done",
                    "result": "ok" if result == "ok" else "not ok",
                }
                self.last = entry
                self.parsing_error = None
                results[entry["uuid"]] = entry
                return
        if line.rstrip().endswith("..") and not line.startswith("#"):
            match = self.SUITE_RX.match(line)
            if match:
                self.suite = match.group(1)
                self.last = None
                self.parsing_error = None
                return
        if self.last is not None and line.startswith("# "):
            if line.startswith("# Subtest"):  # subtests are not supported
                self.parsing_error = None
                return
            if line.startswith("# Looks like"):
                self.parsing_error = {
                    "uuid": new_uuid(),
                    "summary": line[2:],
                    "group": self.suite,
                    "data": {"message": ""},
                    "state": "done",
                    "result": "error",
                }
                results[self.parsing_error["uuid"]] = self.parsing_error
                return
            self.last["data"]["message"] += line[2:] + "\n"
            self.parsing_error = None
            results[self.last["uuid"]] = self.last
            return
        if self.parsing_error is not None and (line.startswith("Dubious") or line.startswith("Failed")):
            self.parsing_error["data"]["message"] += line + "\n"
            results[self.parsing_error["uuid"]] = self.parsing_error


class TeamCityParser(LineParser):
    """TeamCity service messages (phpunit --teamcity)."""

    KEYVALUE_RX = re.compile(r"\s(\w+)='((?:[^'|]|\|.)*)'")

    def __init__(self):
        super().__init__()
        self.suite = ""
        self.mapping = {}

    @staticmethod
    def unescape(value):
        """TeamCity's | escapes."""
        replacements = {"|n": "\n", "|r": "\r", "|'": "'", "||": "|", "|[": "[", "|]": "]"}
        return re.sub(r"\|[nr'|\[\]]", lambda m: replacements[m.group(0)], value)

    def line(self, line, results):
        if not line.startswith("##teamcity"):
            return
        line = line[len("##teamcity"):]
        space = line.find(" ")
        action = line[1:space] if space > 0 else line[1:].rstrip("]")
        data = {key: self.unescape(value) for key, value in self.KEYVALUE_RX.findall(line)}
        name = data.get("name", "")
        if action == "testSuiteStarted":
            self.suite = name
        elif action == "testSuiteFinished":
            self.suite = ""
        elif action == "testStarted":
            path = ""
            hint = data.get("locationHint")
            if hint:
                uri = hint.split("::")[0]
                path = uri[uri.find("://") + 3:] if "://" in uri else uri
            entry = {
                "uuid": new_uuid(),
                "summary": summary_of(name),
                "group": self.suite,
                "location": {"path": path, "symbol": name, "search": name},
                "data": {},
                "state": "running",
                "result": "",
            }
            self.mapping[self.suite + name] = entry
            results[entry["uuid"]] = entry
        elif action == "testFinished":
            entry = self.mapping.get(self.suite + name)
            if entry is not None and entry["state"] != "done":
                entry["state"] = "done"
                entry["result"] = "ok"
                entry["duration"] = data.get("duration")
                results[entry["uuid"]] = entry
        elif action in ("testFailed", "testIgnored"):
            entry = self.mapping.get(self.suite + name)
            if entry is None:
                return
            entry["state"] = "done"
            if action == "testIgnored":
                entry["result"] = "ok"
                entry["data"] = {"message": data.get("message", "")}
            else:
                entry["result"] = "not ok" if data.get("expected") else "error"
                entry["data"] = {"expected": data.get("expected"), "actual": data.get("actual"),
                                 "message": data.get("message"), "details": data.get("details")}
            results[entry["uuid"]] = entry


class GoParser(LineParser):
    """go test -v."""

    # --- FAIL: TestReplacePlaceholder (0.00s)
    TEST_RX = re.compile(r"^\s*--- ([A-Z]+): (.*?) \((\d+\.\d+s)\)$")
    # terminal_test.go:25: expected: x, actual: y
    RESULT_RX = re.compile(r"^(\w+\.go):(\d+): expected:\s(.*?), actual: (.*)$")
    # terminal_test.go:25: any message
    LOCATION_RX = re.compile(r"^(\w+\.go):(\d+): ")
    COLOR_RX = re.compile(r"\x1b?\[\d{0,2}m")

    def __init__(self):
        super().__init__()
        self.last = None
        # Go 1.14 and later write a test's messages under "=== RUN name",
        # before its result line; older ones after it.
        self.running = None
        self.held = []

    def line(self, line, results):
        if not line:
            return
        if line.startswith("=== RUN"):
            self.running = line[len("=== RUN"):].strip()
            self.held = []
            return
        if line.lstrip().startswith("---"):
            match = self.TEST_RX.match(line)
            if match:
                result, name, duration = match.groups()
                entry = {
                    "uuid": new_uuid(),
                    "summary": summary_of(name),
                    "duration": duration,
                    "location": {"symbol": name, "search": name},
                    "data": {"message": ""},
                    "state": "done",
                    "result": "ok" if result in ("PASS", "SKIP") else "not ok",
                }
                if name == self.running:
                    for text in self.held:
                        self._message(entry, text)
                    self.running, self.held = None, []
                results[entry["uuid"]] = entry
                self.last = entry
                return
        if line.startswith(("\t", "    ")):
            text = self.COLOR_RX.sub("", line.strip())
            if self.running is not None:
                self.held.append(text)
            elif self.last is not None:
                self._message(self.last, text)
                results[self.last["uuid"]] = self.last

    def _message(self, entry, text):
        entry["data"]["message"] += text + ("\n" if text else "")
        match = self.RESULT_RX.match(text)
        if match:
            path, number, expected, actual = match.groups()
            entry["data"]["expected"] = expected
            entry["data"]["actual"] = actual
        else:
            match = self.LOCATION_RX.match(text)
            if match:
                path, number = match.groups()
        if match:
            entry["location"]["path"] = path
            entry["location"]["line"] = int(number)


class PytestParser(LineParser):
    """pytest -v --tb short -r a."""

    # tests/test_requests.py::test_sync PASSED
    ENTRY_RX = re.compile(r"^(.*?)::(\S+?)\s(PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)(?:\s.*)?$")
    # FAIL tests/test_routes.py::test_static_routes  (old pytest)
    # FAILED tests/test_routes.py::test_static_routes - assert 1 == 2
    ENTRY_FAIL_RX = re.compile(r"^(FAIL|FAILED|ERROR)\s(.*?)::(\S+?)(?:\s-\s.*)?$")
    # tests/test_requests.py:20: in test_sync
    ENTRY_DETAILS_RX = re.compile(r"^(.*?):\d+: in (\S+)$")
    # ==== short test summary info ====
    STATE_RX = re.compile(r"^===+.*\s(\w+)\s=+$")
    # ---- Captured stderr call ----
    SUBSTATE_RX = re.compile(r"^---+\s([\w\s]+?)\s-+$")
    # 2016-11-07 15:47:32,840: INFO: Goin' Fast
    STDERR_RX = re.compile(r"^.*?:\s")
    EXPECTED_RX = re.compile(r"^E\s+-(.*)$")
    ACTUAL_RX = re.compile(r"^E\s+\+(.*)$")
    TYPED_ERROR_RX = re.compile(r"^E\s+(\w+): (.*)$")
    # ___ test_name ___ / ___ Class.test_name ___
    SECTION_RX = re.compile(r"^_{3,}\s(.*?)\s_{3,}$")

    RESULTS = {"PASSED": "ok", "SKIPPED": "ok", "XFAIL": "ok", "XPASS": "ok", "FAILED": "not ok",
               "ERROR": "error"}

    def __init__(self):
        super().__init__()
        self.mapping = {}
        self.state = None
        self.sub_state = None
        self.last = None

    def _remember(self, suite, test, entry):
        self.mapping[suite + test] = entry
        self.mapping[re.sub(r"::.*", "", suite) + test] = entry
        self.mapping[re.sub(r"::.*", "", suite) + test.split("::")[-1]] = entry

    def _entry(self, suite, test, result, uuid=None):
        name = test.split("::")[-1]
        group = suite
        if "::" in test:
            group = suite + "::" + test.rsplit("::", 1)[0]
        symbol = re.sub(r"\[.*\]$", "", name)
        return {
            "uuid": uuid or new_uuid(),
            "summary": summary_of(name),
            "group": group,
            "location": {"path": suite, "symbol": symbol, "search": symbol},
            "data": {"details": "", "stderr": ""},
            "state": "done",
            "result": result,
        }

    def line(self, line, results):
        if not line:
            return
        if line.startswith("==="):
            self.sub_state = None
            match = self.STATE_RX.match(line)
            if match:
                self.state = match.group(1)
                return
        if self.state == "starts":
            match = self.ENTRY_RX.match(line)
            if match:
                suite, test, result = match.groups()
                entry = self._entry(suite, test, self.RESULTS.get(result, "not ok"))
                self._remember(suite, test, entry)
                self.last = entry
                results[entry["uuid"]] = entry
                return
        if self.state == "info":
            match = self.ENTRY_FAIL_RX.match(line)
            if match:
                kind, suite, test = match.groups()
                matched = self.mapping.get(suite + test)
                if matched is not None:
                    matched["result"] = "error" if kind == "ERROR" else "not ok"
                    results[matched["uuid"]] = matched
                    self.last = matched
                else:
                    entry = self._entry(suite, test, "error" if kind == "ERROR" else "not ok")
                    self._remember(suite, test, entry)
                    self.last = entry
                    results[entry["uuid"]] = entry
                return
        if self.state in ("FAILURES", "ERRORS"):
            if line.startswith("___"):
                self.sub_state = "details"
                self.last = None
                match = self.SECTION_RX.match(line)
                if match:
                    name = match.group(1).split(".")[-1].replace("ERROR at setup of ", "")
                    candidates = [e for key, e in self.mapping.items() if key.endswith(name)]
                    if candidates:
                        self.last = candidates[0]
                return
            if line.startswith("---"):
                match = self.SUBSTATE_RX.match(line)
                if match:
                    self.sub_state = match.group(1)
                    return
            if self.sub_state == "details":
                if self.last is None:
                    match = self.ENTRY_DETAILS_RX.match(line)
                    if match:
                        suite, test = match.groups()
                        self.last = self.mapping.get(suite + test)
                    return
                data = self.last["data"]
                expected = self.EXPECTED_RX.match(line)
                actual = self.ACTUAL_RX.match(line)
                typed = self.TYPED_ERROR_RX.match(line)
                if expected:
                    data["expected"] = expected.group(1)
                elif actual:
                    data["actual"] = actual.group(1)
                elif typed:
                    data[typed.group(1)] = typed.group(2)
                else:
                    data["details"] = data.get("details", "") + line.strip() + "\n"
                    match = self.ENTRY_DETAILS_RX.match(line)
                    if match and not self.last["location"].get("line"):
                        number = re.match(r"^.*?:(\d+): in ", line)
                        if number and match.group(1) == self.last["location"]["path"]:
                            self.last["location"]["line"] = int(number.group(1))
                results[self.last["uuid"]] = self.last
            elif self.sub_state == "Captured stderr call" and self.last is not None:
                self.last["data"]["stderr"] = self.last["data"].get("stderr", "") + self.STDERR_RX.sub("", line) + "\n"
                results[self.last["uuid"]] = self.last


PARSERS = {
    "tap": ("TAP (Test Anything Protocol)", TapParser),
    "teamcity": ("TeamCity", TeamCityParser),
    "go": ("Go testing", GoParser),
    "pytest": ("pytest", PytestParser),
}


def make_parser(parser_id):
    entry = PARSERS.get(parser_id)
    return entry[1]() if entry else TapParser()

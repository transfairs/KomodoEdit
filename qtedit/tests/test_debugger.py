"""The debugger: DAP and DBGP framing, the breakpoint model and its
editor markers, sessions against the real debuggers (debugpy, delve,
the Ruby debug gem, Xdebug; skipped where one is missing) and the
window's Debug menu, commands and panes."""

import json
import os
import shutil
import subprocess
import tempfile
import textwrap
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit.debugger import adapters, base, breakpoints, dap, dbgp  # noqa: E402
from qtedit.debugger import controller as debugger_controller  # noqa: E402

_app = QApplication.instance() or QApplication([])


def wait_for(predicate, timeout=60):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            return False
        _app.processEvents()
        time.sleep(0.01)
    return True


def collect(call, *args, timeout=30):
    """A callback-style session request's result."""
    box = []
    call(*args, lambda *result: box.append(result))
    if not wait_for(lambda: box, timeout):
        raise AssertionError(f"no answer from {call.__name__}")
    return box[0]


# -- framing ----------------------------------------------------------------------

class DapFramingTestCase(unittest.TestCase):
    def test_messages_split_and_joined(self):
        one = dap.encode({"seq": 1, "type": "event", "event": "initialized"})
        two = dap.encode({"seq": 2, "type": "response", "request_seq": 1, "success": True,
                          "body": {"text": "ä\r\n\r\n"}})
        buffer = dap.MessageBuffer()
        data = one + two
        messages = []
        for i in range(0, len(data), 7):
            messages += buffer.feed(data[i:i + 7])
        self.assertEqual([m["seq"] for m in messages], [1, 2])
        self.assertEqual(messages[1]["body"]["text"], "ä\r\n\r\n")

    def test_a_header_without_length_is_skipped(self):
        buffer = dap.MessageBuffer()
        data = b"X-Junk: 1\r\n\r\n" + dap.encode({"seq": 3, "type": "event", "event": "x"})
        self.assertEqual([m["seq"] for m in buffer.feed(data)], [3])

    def test_requests_and_responses(self):
        device = QBuffer()
        device.open(QIODevice.OpenModeFlag.ReadWrite)
        conn = dap.DapConnection(device)
        answers = []
        seq = conn.request("threads", {}, lambda *a: answers.append(a))
        written = dap.MessageBuffer().feed(bytes(device.data()))
        self.assertEqual(written, [{"seq": seq, "type": "request", "command": "threads", "arguments": {}}])
        conn.dispatch({"type": "response", "request_seq": seq, "success": True, "body": {"threads": []}})
        self.assertEqual(answers, [(True, {"threads": []}, "")])
        events = []
        conn.eventReceived.connect(lambda name, body: events.append((name, body)))
        conn.dispatch({"type": "event", "event": "stopped", "body": {"reason": "step"}})
        self.assertEqual(events, [("stopped", {"reason": "step"})])

    def test_unknown_reverse_requests_are_refused(self):
        device = QBuffer()
        device.open(QIODevice.OpenModeFlag.ReadWrite)
        conn = dap.DapConnection(device)
        conn.dispatch({"seq": 9, "type": "request", "command": "startDebugging"})
        reply = dap.MessageBuffer().feed(bytes(device.data()))[0]
        self.assertEqual((reply["request_seq"], reply["success"]), (9, False))


class DbgpFramingTestCase(unittest.TestCase):
    def test_packets(self):
        xml = b'<?xml version="1.0"?><response transaction_id="1"/>'
        packet = str(len(xml)).encode() + b"\0" + xml + b"\0"
        buffer = dbgp.DbgpBuffer()
        self.assertEqual(buffer.feed(packet[:10]), [])
        self.assertEqual(len(buffer.feed(packet[10:] + packet)), 2)

    def test_uris(self):
        path = os.path.abspath("/a b/c#.php")  # with a drive on Windows
        self.assertEqual(dbgp.from_file_uri(dbgp.to_file_uri(path)), path)

    def test_quoting(self):
        self.assertEqual(dbgp._quote("plain"), "plain")
        self.assertEqual(dbgp._quote('a "b"'), '"a \\"b\\""')


# -- breakpoints ------------------------------------------------------------------

class BreakpointManagerTestCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.store = os.path.join(self.dir, "breakpoints.json")

    def tearDown(self):
        shutil.rmtree(self.dir)

    def test_cycle_enabled_disabled_none(self):
        manager = breakpoints.BreakpointManager(self.store)
        changes = []
        manager.changed.connect(changes.append)
        manager.cycle("/f.py", 3)
        self.assertTrue(manager.get("/f.py", 3).enabled)
        manager.cycle("/f.py", 3)
        self.assertFalse(manager.get("/f.py", 3).enabled)
        manager.cycle("/f.py", 3)
        self.assertIsNone(manager.get("/f.py", 3))
        self.assertEqual(changes, ["/f.py"] * 3)
        self.assertEqual(manager.paths(), [])

    def test_saved_and_loaded(self):
        manager = breakpoints.BreakpointManager(self.store)
        manager.add("/f.py", 3, condition="x > 1", hit_value=4, hit_condition="%")
        manager.add("/f.py", 9, enabled=False)
        again = breakpoints.BreakpointManager(self.store)
        self.assertEqual([(bp.line, bp.enabled, bp.condition, bp.hit_value, bp.hit_condition)
                          for bp in again.for_path("/f.py")],
                         [(3, True, "x > 1", 4, "%"), (9, False, "", 0, ">=")])
        self.assertEqual([bp.line for bp in again.enabled_for_path("/f.py")], [3])

    def test_the_first_format_is_read(self):
        with open(self.store, "w") as f:
            json.dump({"/old.py": [{"line": 0, "condition": None, "ignore_count": 0},
                                   {"line": 4, "condition": "i == 2", "ignore_count": 2}]}, f)
        bps = breakpoints.BreakpointManager(self.store).for_path("/old.py")
        # 0-based lines; "skip N hits" is "break when hit count >= N+1"
        self.assertEqual([(bp.line, bp.condition, bp.hit_value, bp.hit_condition) for bp in bps],
                         [(1, "", 0, ">="), (5, "i == 2", 3, ">=")])

    def test_move_lines_merges(self):
        manager = breakpoints.BreakpointManager()
        manager.add("/f.py", 2)
        manager.add("/f.py", 5, condition="c")
        manager.move_lines("/f.py", {2: 4, 5: 4})
        self.assertEqual([bp.line for bp in manager.for_path("/f.py")], [4])

    def test_rename(self):
        manager = breakpoints.BreakpointManager()
        manager.add("/a.py", 2)
        manager.rename("/a.py", "/b.py")
        self.assertEqual(manager.paths(), ["/b.py"])
        self.assertEqual(manager.for_path("/b.py")[0].path, "/b.py")

    def test_exception_breakpoints(self):
        manager = breakpoints.BreakpointManager(self.store)
        changes = []
        manager.changed.connect(changes.append)
        manager.add("/f.py", 3)
        value_error = manager.add_exception("ValueError", "Python3")
        manager.add_exception("*")
        manager.add_exception("TypeError", "Ruby", enabled=False)
        self.assertEqual(changes, ["/f.py", "", "", ""])
        self.assertEqual(manager.paths(), ["/f.py"])
        self.assertEqual(manager.enabled_exceptions("Python3"), ["ValueError", "*"])
        self.assertEqual(manager.enabled_exceptions("Ruby"), ["*"])
        self.assertEqual([bp.describe() for bp in manager.all()],
                         ["f.py, line 3", "ValueError (Python3)", "All exceptions", "TypeError (Ruby)"])
        again = breakpoints.BreakpointManager(self.store)
        self.assertEqual([(bp.exception, bp.language, bp.enabled) for bp in again.exceptions()],
                         [("ValueError", "Python3", True), ("*", "", True), ("TypeError", "Ruby", False)])
        self.assertEqual(again.for_path("/f.py")[0].line, 3)
        manager.update(value_error, exception="KeyError")
        manager.remove(manager.exceptions()[1])
        self.assertEqual([bp.exception for bp in manager.exceptions()], ["KeyError", "TypeError"])
        manager.clear_all()
        self.assertEqual(manager.all(), [])
        self.assertEqual(breakpoints.BreakpointManager(self.store).all(), [])

    def test_hit_descriptions(self):
        bp = breakpoints.Breakpoint("/f", 1, hit_value=3, hit_condition="%")
        self.assertEqual(bp.describe_hits(), "break when hit count is a multiple of 3")
        self.assertTrue(bp.is_conditional)


class JsDebugInstallTestCase(unittest.TestCase):
    """Installing the js-debug download (the archive made here, with
    its checksum standing in for the pinned one)."""

    def setUp(self):
        from unittest import mock
        from qtedit.debugger import jsdebug
        self.jsdebug = jsdebug
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        patcher = mock.patch.object(jsdebug, "install_dir", lambda: os.path.join(self.dir, "data", "1.0"))
        patcher.start()
        self.addCleanup(patcher.stop)
        env = mock.patch.dict(os.environ, {jsdebug.ENV_OVERRIDE: ""})
        env.start()
        self.addCleanup(env.stop)

    def archive(self, members):
        import io
        import tarfile
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as archive:
            for name, data, kind in members:
                info = tarfile.TarInfo(name)
                if kind == "link":
                    info.type, info.linkname = tarfile.SYMTYPE, data
                    archive.addfile(info)
                else:
                    info.size = len(data)
                    archive.addfile(info, io.BytesIO(data))
        return out.getvalue()

    def install(self, data):
        import hashlib
        from unittest import mock
        with mock.patch.object(self.jsdebug, "SHA256", hashlib.sha256(data).hexdigest()):
            return self.jsdebug.install_archive(data)

    def test_installed(self):
        self.assertFalse(self.jsdebug.installed())
        script = self.install(self.archive([("js-debug/src/dapDebugServer.js", b"//", "file")]))
        self.assertEqual(script, self.jsdebug.server_script())
        self.assertTrue(script.startswith(os.path.join(self.dir, "data", "1.0")))
        # Again: replaced, and no staging directories left over.
        self.install(self.archive([("js-debug/src/dapDebugServer.js", b"// 2", "file")]))
        with open(self.jsdebug.server_script()) as f:
            self.assertEqual(f.read(), "// 2")
        self.assertEqual(os.listdir(os.path.join(self.dir, "data")), ["1.0"])

    def test_refused(self):
        good = self.archive([("js-debug/src/dapDebugServer.js", b"//", "file")])
        with self.assertRaisesRegex(self.jsdebug.InstallError, "checksum"):
            self.jsdebug.install_archive(good)  # not the pinned release
        for members in ([("../outside.js", b"x", "file"), ("js-debug/src/dapDebugServer.js", b"//", "file")],
                        [("js-debug/src/dapDebugServer.js", "/etc/passwd", "link")],
                        [("js-debug/README.md", b"no server", "file")]):
            with self.subTest(members=[m[0] for m in members]):
                with self.assertRaises(self.jsdebug.InstallError):
                    self.install(self.archive(members))
                self.assertFalse(self.jsdebug.installed())
        self.assertFalse(os.path.exists(os.path.join(self.dir, "outside.js")))


class EditorMarkersTestCase(unittest.TestCase):
    def setUp(self):
        from qtedit.debugger.markers import EditorBreakpoints
        from qtedit.editor import CodeEditor
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "f.py")
        self.manager = breakpoints.BreakpointManager()
        self.editor = CodeEditor()
        self.editor.setText("".join(f"line{i}\n" for i in range(1, 11)))
        self.editor.filepath = self.path
        self.markers = EditorBreakpoints(self.editor, self.manager)

    def tearDown(self):
        self.editor.deleteLater()
        shutil.rmtree(self.dir)

    def marked_lines(self, marker):
        lines, line = [], self.editor.markerNext(0, 1 << marker)
        while line >= 0:
            lines.append(line + 1)
            line = self.editor.markerNext(line + 1, 1 << marker)
        return lines

    def test_markers_follow_the_manager(self):
        from qtedit.editor import MARKER_BREAKPOINT, MARKER_BREAKPOINT_COND, MARKER_BREAKPOINT_DISABLED
        self.manager.add(self.path, 2)
        self.manager.add(self.path, 4, condition="x")
        self.manager.add(self.path, 6, enabled=False)
        self.manager.add("/other.py", 3)
        self.assertEqual(self.marked_lines(MARKER_BREAKPOINT), [2])
        self.assertEqual(self.marked_lines(MARKER_BREAKPOINT_COND), [4])
        self.assertEqual(self.marked_lines(MARKER_BREAKPOINT_DISABLED), [6])

    def test_margin_click_cycles(self):
        from qtedit.editor import MARKER_BREAKPOINT, MARKER_BREAKPOINT_DISABLED
        self.editor.breakpointClicked.emit(2)  # 0-based
        self.assertEqual(self.marked_lines(MARKER_BREAKPOINT), [3])
        self.editor.breakpointClicked.emit(2)
        self.assertEqual(self.marked_lines(MARKER_BREAKPOINT_DISABLED), [3])
        self.editor.breakpointClicked.emit(2)
        self.assertIsNone(self.manager.get(self.path, 3))

    def test_breakpoints_move_with_the_text(self):
        self.manager.add(self.path, 5)
        self.manager.add(self.path, 8)
        self.editor.insertText(self.editor.positionFromLine(0), "new\nnew\n")
        wait_for(lambda: self.manager.get(self.path, 7) is not None, 2)
        self.assertEqual([bp.line for bp in self.manager.for_path(self.path)], [7, 10])
        start = self.editor.positionFromLine(0)
        self.editor.deleteRange(start, self.editor.positionFromLine(3) - start)
        wait_for(lambda: self.manager.get(self.path, 4) is not None, 2)
        self.assertEqual([bp.line for bp in self.manager.for_path(self.path)], [4, 7])

    def test_reloading_the_text_keeps_them(self):
        from qtedit.editor import MARKER_BREAKPOINT
        self.manager.add(self.path, 5)
        self.manager.add(self.path, 8)
        self.editor.setText("".join(f"other{i}\n" for i in range(1, 11)))
        _app.processEvents()
        wait_for(lambda: len(self.marked_lines(MARKER_BREAKPOINT)) == 2, 2)
        self.assertEqual([bp.line for bp in self.manager.for_path(self.path)], [5, 8])
        self.assertEqual(self.marked_lines(MARKER_BREAKPOINT), [5, 8])


# -- sessions against the real debuggers ------------------------------------------

PROGRAMS = {
    "Python3": ("t.py", """\
        def f(x):
            y = x * 2
            return y

        data = {"a": [1, 2]}
        total = 0
        for i in range(5):
            total += f(i)
        name = input()
        print("total", total, name)
        """, 2, "x", "x + 100"),
    "Ruby": ("t.rb", """\
        def f(x)
          y = x * 2
          y
        end
        data = {"a" => [1, 2]}
        total = 0
        5.times { |i| total += f(i) }
        name = gets.strip
        puts "total #{total} #{name}"
        """, 2, "x", "x + 100"),
    "Go": ("main.go", """\
        package main

        import "fmt"

        func f(x int) int {
        \ty := x * 2
        \treturn y
        }

        func main() {
        \tdata := map[string][]int{"a": {1, 2}}
        \ttotal := 0
        \tfor i := 0; i < 5; i++ {
        \t\ttotal += f(i)
        \t}
        \tvar name string
        \tfmt.Scanln(&name)
        \tfmt.Println("total", total, name, len(data))
        }
        """, 6, "x", "x + 100"),
    "PHP": ("t.php", """\
        <?php
        function f($x) {
            $y = $x * 2;
            return $y;
        }
        $data = ["a" => [1, 2]];
        $total = 0;
        for ($i = 0; $i < 5; $i++) {
            $total += f($i);
        }
        $name = trim(fgets(STDIN));
        echo "total $total $name\\n";
        """, 3, "$x", "$x + 100"),
    "Node.js": ("t.js", """\
        function f(x) {
          const y = x * 2;
          return y;
        }
        const data = {a: [1, 2]};
        let total = 0;
        for (let i = 0; i < 5; i++) {
          total += f(i);
        }
        process.stdin.once("data", (name) => {
          console.log("total", total, String(name).trim());
          process.stdin.destroy();  // (node waits for the end of its input)
        });
        """, 2, "x", "x + 100"),
}


def _php_has_xdebug():
    if shutil.which("php") is None:
        return False
    out = subprocess.run(["php", "-m"], capture_output=True, text=True).stdout
    return "xdebug" in out.lower()


def available(language):
    if language == "PHP":
        return _php_has_xdebug()
    if language == "Go" and shutil.which("go") is None:
        return False
    return adapters.adapter_for(language).missing(None) is None


class _SessionTests:
    language = None

    @classmethod
    def setUpClass(cls):
        if not available(cls.language):
            raise unittest.SkipTest(f"no {cls.language} debugger")
        name, source, cls.bp_line, cls.var, cls.expression = PROGRAMS[cls.language]
        cls.dir = tempfile.mkdtemp()
        cls.path = os.path.join(cls.dir, name)
        with open(cls.path, "w") as f:
            f.write(textwrap.dedent(source))
        if cls.language == "Go":
            with open(os.path.join(cls.dir, "go.mod"), "w") as f:
                f.write("module t\n\ngo 1.21\n")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def make_session(self):
        if self.language == "PHP":
            return dbgp.DbgpSession()
        from qtedit.debugger.dap_session import DapSession
        return DapSession(adapters.adapter_for(self.language))

    def start(self, bps=(), **config):
        session = self.make_session()
        self.output = []
        session.output.connect(lambda text, category: self.output.append((category, text)))
        self.addCleanup(self.finish, session)
        wire = [bp if isinstance(bp, dict) else {"line": bp} for bp in bps]
        session.start(base.LaunchConfig(self.path, **config), {self.path: wire})
        return session

    def finish(self, session):
        if session.state != base.DONE:
            session.stop()
            wait_for(lambda: session.state == base.DONE, 20)

    def wait_break(self, session):
        self.assertTrue(wait_for(lambda: session.state in (base.BREAK, base.DONE), 90),
                        f"no stop: {self.output}")
        self.assertEqual(session.state, base.BREAK, self.output)

    def value_of(self, session, name, frame=0):
        scopes = collect(session.scopes, frame)[0]
        variables = collect(session.variables, scopes[0].ref)[0]
        return {v.name: v.value for v in variables}.get(name)

    def stdout(self):
        return "".join(text for category, text in self.output if category == "stdout")

    def test_breakpoint_step_variables_and_end(self):
        session = self.start([self.bp_line])
        self.wait_break(session)
        top = session.frames[0]
        self.assertEqual((os.path.basename(top.path), top.line), (os.path.basename(self.path), self.bp_line))
        self.assertGreaterEqual(len(session.frames), 2)
        self.assertEqual(self.value_of(session, self.var), "0")
        ok, text, _variable = collect(session.evaluate, self.expression, 0)
        self.assertEqual((ok, text), (True, "100"))
        session.step_over()
        self.wait_break(session)
        self.assertEqual(session.frames[0].line, self.bp_line + 1)
        session.set_breakpoints(self.path, [])
        session.continue_()
        self.assertTrue(wait_for(lambda: session.state != base.BREAK, 10))
        session.write_stdin("Robin\n")
        self.assertTrue(wait_for(lambda: session.state == base.DONE, 60), self.output)
        self.assertEqual(session.exit_code, 0)
        self.assertIn("total 20", self.stdout().replace("total  ", "total "))
        self.assertIn("Robin", self.stdout())

    def test_conditional_breakpoint(self):
        condition = {"PHP": "$x == 3"}.get(self.language, "x == 3")
        session = self.start([{"line": self.bp_line, "condition": condition}])
        self.wait_break(session)
        self.assertEqual(self.value_of(session, self.var), "3")

    def test_hit_count(self):
        if not session_supports_hits(self.language):
            self.skipTest("no hit counts")
        session = self.start([{"line": self.bp_line, "hit_value": 2, "hit_condition": "%"}])
        self.wait_break(session)
        self.assertEqual(self.value_of(session, self.var), "1")  # the 2nd hit
        session.continue_()
        self.wait_break(session)
        self.assertEqual(self.value_of(session, self.var), "3")  # the 4th

    def test_run_to_and_set_variable(self):
        session = self.start([self.bp_line])
        self.wait_break(session)
        scopes = collect(session.scopes, 0)[0]
        variables = collect(session.variables, scopes[0].ref)[0]
        x = next(v for v in variables if v.name == self.var)
        ok, _text = collect(session.set_variable, x, scopes[0].ref, "21", 0)
        self.assertTrue(ok)
        self.assertEqual(self.value_of(session, self.var), "21")
        session.run_to(self.path, self.bp_line + 1)
        self.wait_break(session)
        self.assertEqual(session.frames[0].line, self.bp_line + 1)
        if self.language != "Go":
            # (Go reads the argument from a register delve doesn't change.)
            y = {"PHP": "$y"}.get(self.language, "y")
            self.assertEqual(self.value_of(session, y), "42")

    def test_children(self):
        line = {"Python3": 6, "Ruby": 6, "Go": 12, "PHP": 7, "Node.js": 6}[self.language]
        session = self.start([line])
        self.wait_break(session)
        scopes = collect(session.scopes, 0)[0]
        names = [s.name for s in scopes]
        refs = [s.ref for s in scopes]
        found = None
        for ref in refs:
            for variable in collect(session.variables, ref)[0]:
                if variable.name.lstrip("$") == "data":
                    found = variable
            if found:
                break
        self.assertIsNotNone(found, names)
        self.assertIsNotNone(found.ref)
        children = collect(session.variables, found.ref)[0]
        self.assertTrue(any("a" in c.name for c in children), [(c.name, c.value) for c in children])

    def test_inspect_statements(self):
        """Inspect's interactive shell runs statements in the frame."""
        session = self.start([self.bp_line])
        self.wait_break(session)
        statement = {"PHP": "$x = 7", "Go": None}.get(self.language, "x = 7")

        def repl(expression, frame, callback):
            session.evaluate(expression, frame, callback, context="repl")
        if statement is None:
            # delve's REPL evaluates expressions (and dlv commands) only.
            ok, text, _variable = collect(repl, "x + 41", 0)
            self.assertEqual((ok, text), (True, "41"))
            return
        ok, _text, _variable = collect(repl, statement, 0)
        self.assertTrue(ok, _text)
        self.assertEqual(self.value_of(session, self.var), "7")

    def test_stop_while_stopped(self):
        session = self.start([self.bp_line])
        self.wait_break(session)
        session.stop()
        self.assertTrue(wait_for(lambda: session.state == base.DONE, 30))

    def test_stop_on_entry(self):
        session = self.start([], stop_on_entry=True)
        self.wait_break(session)
        self.assertTrue(session.frames)
        self.assertEqual(os.path.basename(session.frames[0].path), os.path.basename(self.path))

    def test_exception_breakpoints(self):
        name, source, line, exception = EXCEPTION_PROGRAMS[self.language]
        directory = os.path.join(self.dir, "exceptions")
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, name)
        with open(path, "w") as f:
            f.write(textwrap.dedent(source))
        if self.language == "Go":
            shutil.copy(os.path.join(self.dir, "go.mod"), directory)
        for names in ([exception], ["*"]):
            with self.subTest(names=names):
                session = self.make_session()
                failed = []
                session.breakpointFailed.connect(lambda p, n, message: failed.append(message))
                self.output = []
                session.output.connect(lambda text, category: self.output.append((category, text)))
                self.addCleanup(self.finish, session)
                session.set_exception_breakpoints(names)
                session.start(base.LaunchConfig(path), {})
                if self.language == "Go":
                    self.assertTrue(wait_for(lambda: session.state == base.DONE, 90), self.output)
                    self.assertTrue(failed and "panics" in failed[0], failed)
                    continue
                self.wait_break(session)
                self.assertEqual((os.path.basename(session.frames[0].path), session.frames[0].line),
                                 (name, line))
                if names != ["*"] or self.language != "Ruby":
                    self.assertIn(exception, session.stop_description)
                # Changed while stopped: the program runs to its end.
                session.set_exception_breakpoints([])
                session.continue_()
                self.assertTrue(wait_for(lambda: session.state == base.DONE, 60), self.output)
                self.assertIn("after", self.stdout())


EXCEPTION_PROGRAMS = {
    # (file, source, the line that raises, the exception)
    "Python3": ("e.py", """\
        def g():
            raise ValueError("bad value")

        try:
            g()
        except ValueError:
            pass
        print("after")
        """, 2, "ValueError"),
    "Ruby": ("e.rb", """\
        def g
          raise ArgumentError, "bad value"
        end
        begin
          g
        rescue ArgumentError
        end
        puts "after"
        """, 2, "ArgumentError"),
    "Go": ("main.go", """\
        package main

        import "fmt"

        func main() {
        \tfmt.Println("after")
        }
        """, 6, "SomeError"),
    "PHP": ("e.php", """\
        <?php
        function g() {
            throw new InvalidArgumentException("bad value");
        }
        try {
            g();
        } catch (Exception $e) {
        }
        echo "after\n";
        """, 3, "InvalidArgumentException"),
    "Node.js": ("e.js", """\
        function g() {
          throw new TypeError("bad value");
        }
        try {
          g();
        } catch (e) {
        }
        console.log("after");
        """, 2, "TypeError"),
}


def session_supports_hits(language):
    return language != "Ruby"


class PythonSessionTestCase(_SessionTests, unittest.TestCase):
    language = "Python3"


class GoSessionTestCase(_SessionTests, unittest.TestCase):
    language = "Go"


class RubySessionTestCase(_SessionTests, unittest.TestCase):
    language = "Ruby"


class PhpSessionTestCase(_SessionTests, unittest.TestCase):
    language = "PHP"


class NodeSessionTestCase(_SessionTests, unittest.TestCase):
    """(js-debug: QTEDIT_JS_DEBUG names an unpacked release, else the
    one qtedit downloaded.)"""
    language = "Node.js"


# -- the window ------------------------------------------------------------------

class DebuggerWindowTestCase(unittest.TestCase):
    def setUp(self):
        from qtedit.main_window import MainWindow
        self.dir = tempfile.mkdtemp()
        self.manager = breakpoints.BreakpointManager(os.path.join(self.dir, "breakpoints.json"))
        debugger_controller.reset_breakpoint_manager(self.manager)
        self.path = os.path.join(self.dir, "t.py")
        with open(self.path, "w") as f:
            f.write("def f(x):\n    y = x * 2\n    return y\n\nprint(f(1) + f(2))\n")
        self.window = MainWindow(restore=False)
        self.window.resize(1200, 800)
        self.window.show()
        self.window.open_file(self.path)
        self.editor = self.window._editor()
        self.debugger = self.window.debugger()
        self.commands = self.window._komodo_commands()

    def tearDown(self):
        self.debugger.shutdown()
        for pane in list(self.debugger.panes):
            wait_for(lambda p=pane: not p.session.is_running(), 20)
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        debugger_controller.reset_breakpoint_manager()
        shutil.rmtree(self.dir)

    def keys(self, command_id):
        return [s.toString() for s in self.window._menu_builder.actions[command_id].shortcuts()]

    def test_debug_menu_and_keys(self):
        menus = [a.text().replace("&", "") for a in self.window.menuBar().actions()]
        self.assertEqual(menus[menus.index("View") + 1], "Debug")
        # qtedit's default scheme, Komodo's Legacy.kkf
        for command_id, key in (("cmd_dbgGo", "F5"), ("cmd_dbgStepIn", "F11"), ("cmd_dbgStepOver", "F10"),
                                ("cmd_dbgStepOut", "Shift+F11"), ("cmd_dbgStepCursor", "Shift+F10"),
                                ("cmd_dbgBreakpointToggle", "F9"), ("cmd_dbgStop", "Shift+F5"),
                                ("cmd_dbgRun", "F7"), ("cmd_dbgNewSession", "Ctrl+Shift+F5")):
            self.assertIn(key, self.keys(command_id), command_id)
        self.assertEqual(self.window._window_shortcuts["cmd_dbgGoSkipDialog"].shortcut().toString(), "Ctrl+F5")

    def test_default_scheme_keys(self):
        from qtedit import keybindings
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
        prefs.set(keybindings.PREF, "Default")
        self.addCleanup(prefs.delete, keybindings.PREF)
        _app.processEvents()
        for command_id, key in (("cmd_dbgStepIn", "F7"), ("cmd_dbgStepOver", "F8"), ("cmd_dbgStepOut", "F9"),
                                ("cmd_dbgStepCursor", "F6"), ("cmd_dbgBreakpointToggle", "F4"),
                                ("cmd_dbgRun", "Ctrl+R")):
            self.assertIn(key, self.keys(command_id), command_id)

    def test_breakpoint_commands(self):
        self.editor.gotoLine(1)
        self.commands["cmd_dbgBreakpointToggle"].run()
        self.assertTrue(self.manager.get(self.path, 2).enabled)
        pane = self.debugger.breakpoints_pane
        self.assertEqual(pane.tree.topLevelItemCount(), 1)
        self.assertEqual(pane.tree.topLevelItem(0).text(0), "t.py, line 2")
        self.commands["cmd_dbgBreakpointToggle"].run()
        self.assertFalse(self.manager.get(self.path, 2).enabled)
        self.commands["cmd_dbgBreakpointClearAllInURI"].run()
        self.assertEqual(self.manager.paths(), [])
        self.assertEqual(pane.tree.topLevelItemCount(), 0)

    def test_toolbar_buttons(self):
        bar = self.window._toolbar
        bar.show()  # (the window starts without the toolbar)
        _app.processEvents()
        self.assertTrue(bar.groups["debug-toolbaritem1"].isVisible())
        bar.update_states()
        self.assertTrue(bar.buttons["debugGoButton"].isEnabled())  # a saved file
        self.assertTrue(bar.buttons["debugStepInButton"].isEnabled())
        for button_id in ("debugBreakButton", "debugStopButton", "debugStepOutButton"):
            self.assertFalse(bar.buttons[button_id].isEnabled(), button_id)

    def test_exception_breakpoint_dialog_and_pane(self):
        from qtedit.debugger.dialogs import BreakpointDialog
        dialog = BreakpointDialog(languages=debugger_controller.LANGUAGES, kind="exception")
        self.assertEqual(dialog.kind(), "exception")
        self.assertFalse(dialog.ok_button.isEnabled())
        dialog.exception_edit.setText("KeyError")
        dialog.language_combo.setCurrentIndex(dialog.language_combo.findData("Python3"))
        self.assertTrue(dialog.ok_button.isEnabled())
        props = dialog.exception_values()
        self.assertEqual(props, {"exception": "KeyError", "language": "Python3", "enabled": True})
        bp = self.manager.add_exception(props.pop("exception"), **props)
        pane = self.debugger.breakpoints_pane
        item = pane.tree.topLevelItem(0)
        self.assertEqual((item.text(0), item.text(1)), ("KeyError (Python3)", "Exception"))
        item.setSelected(True)
        self.assertFalse(pane.goto_button.isEnabled())
        self.assertTrue(pane.properties_button.isEnabled())
        # Its properties: the line tab is off, "every exception" is kept.
        dialog = BreakpointDialog(bp, languages=debugger_controller.LANGUAGES)
        self.assertFalse(dialog.tabs.isTabEnabled(0))
        dialog.all_exceptions_check.setChecked(True)
        self.manager.update(bp, **dialog.exception_values())
        self.assertEqual(pane.tree.topLevelItem(0).text(0), "All exceptions (Python3)")
        self.assertTrue(pane.tree.topLevelItem(0).isSelected())
        pane.toggle_selected()
        self.assertEqual(self.manager.enabled_exceptions("Python3"), [])

    def test_a_session(self):
        if not available("Python3"):
            self.skipTest("no debugpy")
        self.manager.add(self.path, 2)
        self.commands["cmd_dbgGoSkipDialog"].run()
        pane = self.debugger.active
        self.assertIsNotNone(pane)
        self.assertTrue(wait_for(lambda: pane.session.state == base.BREAK, 60))
        self.assertTrue(wait_for(lambda: pane.scope_views and pane.scope_views[0].topLevelItemCount(), 10))
        rows = {pane.scope_views[0].topLevelItem(i).text(0): pane.scope_views[0].topLevelItem(i).text(2)
                for i in range(pane.scope_views[0].topLevelItemCount())}
        self.assertEqual(rows.get("x"), "1")
        self.assertEqual(pane.stack.topLevelItem(0).text(0), "f")
        from qtedit.editor import MARKER_CURRENT_LINE
        self.assertEqual(self.editor.markerNext(0, 1 << MARKER_CURRENT_LINE), 1)
        self.assertTrue(pane.buttons["stepover"].isEnabled())
        self.commands["cmd_dbgStepOver"].run()
        self.assertTrue(wait_for(lambda: pane.session.state == base.BREAK
                                 and pane.session.frames[0].line == 3, 30))
        self.manager.clear_all()
        self.commands["cmd_dbgGo"].run()
        self.assertTrue(wait_for(lambda: pane.session.state == base.DONE, 30))
        self.assertEqual(self.editor.markerNext(0, 1 << MARKER_CURRENT_LINE), -1)
        self.assertIn("6", pane.output.toPlainText())
        self.assertTrue(pane.status.text().startswith("Stopped"))

    def test_inspect(self):
        if not available("Python3"):
            self.skipTest("no debugpy")
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        self.manager.add(self.path, 2)
        self.assertFalse(self.commands["cmd_dbgInspect"].enabled())
        self.commands["cmd_dbgGoSkipDialog"].run()
        pane = self.debugger.active
        self.assertTrue(wait_for(lambda: pane.session.state == base.BREAK, 60))
        self.assertTrue(self.commands["cmd_dbgInspect"].enabled())
        self.commands["cmd_dbgInspect"].run()
        self.assertTrue(pane.interactive)
        self.assertTrue(self.commands["cmd_dbgInspect"].checked())
        self.assertTrue(pane.buttons["inspect"].isChecked())
        self.assertTrue(pane.status.text().startswith("Interactive"))
        for line in ("x + 41", "x = 7", "nonsense_name"):
            pane.stdin.setText(line)
            QTest.keyClick(pane.stdin, Qt.Key.Key_Return)
            self.assertTrue(wait_for(lambda: pane.output.toPlainText().rstrip().endswith(
                ("42", ">>> x = 7", "not defined")), 30), pane.output.toPlainText())
        self.assertTrue(wait_for(lambda: pane.scope_views[0].topLevelItemCount() and {
            pane.scope_views[0].topLevelItem(i).text(0): pane.scope_views[0].topLevelItem(i).text(2)
            for i in range(pane.scope_views[0].topLevelItemCount())}.get("x") == "7", 10))
        QTest.keyClick(pane.stdin, Qt.Key.Key_Up)
        self.assertEqual(pane.stdin.text(), "nonsense_name")
        QTest.keyClick(pane.stdin, Qt.Key.Key_Up)
        self.assertEqual(pane.stdin.text(), "x = 7")
        QTest.keyClick(pane.stdin, Qt.Key.Key_Down)
        QTest.keyClick(pane.stdin, Qt.Key.Key_Down)
        self.assertEqual(pane.stdin.text(), "")
        # Running again ends the interactive shell.
        self.manager.clear_all()
        self.commands["cmd_dbgGo"].run()
        self.assertFalse(pane.interactive)
        self.assertTrue(wait_for(lambda: pane.session.state == base.DONE, 30))
        self.assertIn("18", pane.output.toPlainText())  # f(1) with x = 7 is 14, plus f(2)

    def test_an_exception_breakpoint_session(self):
        if not available("Python3"):
            self.skipTest("no debugpy")
        path = os.path.join(self.dir, "e.py")
        with open(path, "w") as f:
            f.write(textwrap.dedent(EXCEPTION_PROGRAMS["Python3"][1]))
        self.manager.add_exception("ValueError", "Python3")
        self.manager.add_exception("KeyError", "Ruby")
        self.window.open_file(path)
        self.commands["cmd_dbgGoSkipDialog"].run()
        pane = self.debugger.active
        self.assertEqual(pane.session.exception_breakpoints, ["ValueError"])
        self.assertTrue(wait_for(lambda: pane.session.state == base.BREAK, 60), pane.output.toPlainText())
        self.assertIn("Exception: ValueError: bad value", pane.output.toPlainText())
        self.assertIn("(ValueError: bad value)", pane.status.text())
        self.manager.clear_all()
        self.assertEqual(pane.session.exception_breakpoints, [])
        self.commands["cmd_dbgGo"].run()
        self.assertTrue(wait_for(lambda: pane.session.state == base.DONE, 30))
        self.assertIn("after", pane.output.toPlainText())

    def test_listening_for_remote_connections(self):
        if not _php_has_xdebug():
            self.skipTest("no Xdebug")
        from qtedit import mapped_uris
        from qtedit.debugger import listener
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
        for name, value in ((listener.PORT_TYPE_PREF, "system"), (listener.BREAK_ON_FIRST_LINE_PREF, False)):
            prefs.set(name, value)
            self.addCleanup(prefs.delete, name)
        self.addCleanup(prefs.delete, listener.LISTEN_PREF)
        self.addCleanup(prefs.delete, "mappedPaths")
        self.assertFalse(self.commands["cmd_debuggerListener"].checked())
        self.commands["cmd_debuggerListener"].run()
        self.assertTrue(self.commands["cmd_debuggerListener"].checked())
        port = listener.listener().port()
        self.assertGreater(port, 0)
        self.assertIn(f"port {port} (this machine only)", listener.describe())
        # The program runs from a "server" copy; the local one has the
        # breakpoint, and Mapped URIs join them.
        local_dir, server_dir = os.path.join(self.dir, "local"), os.path.join(self.dir, "server")
        source = textwrap.dedent(PROGRAMS["PHP"][1]).replace("trim(fgets(STDIN))", '"web"')
        for directory in (local_dir, server_dir):
            os.makedirs(directory)
            with open(os.path.join(directory, "index.php"), "w") as f:
                f.write(source)
        local = os.path.join(local_dir, "index.php")
        mapped_uris.add_mapping(prefs, dbgp.to_file_uri(server_dir), local_dir)
        self.assertEqual(mapped_uris.get_unmapped_uri(local, prefs), dbgp.to_file_uri(server_dir) + "/index.php")
        self.manager.add(local, 3)
        program = subprocess.Popen(
            ["php", "-dxdebug.mode=debug", "-dxdebug.start_with_request=yes",
             f"-dxdebug.client_port={port}", "-dxdebug.client_host=127.0.0.1",
             os.path.join(server_dir, "index.php")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.addCleanup(lambda: program.poll() is None and program.kill())
        self.assertTrue(wait_for(lambda: self.debugger.active is not None
                                 and self.debugger.active.session.state == base.BREAK, 60))
        pane = self.debugger.active
        session = pane.session
        self.assertTrue(session.remote)
        self.assertEqual((session.frames[0].path, session.frames[0].line), (local, 3))
        self.assertEqual(self.window._editor().filepath, local)
        self.assertIn("Debugging connection from", pane.output.toPlainText())
        self.manager.clear_all()
        self.commands["cmd_dbgGo"].run()
        self.assertTrue(wait_for(lambda: session.state == base.DONE, 30))
        self.assertEqual(program.wait(30), 0)
        self.assertIn("total 20 web", program.stdout.read().decode())
        self.assertIn("total 20 web", pane.output.toPlainText())  # (stdout -c 1: copied here)
        self.commands["cmd_debuggerListener"].run()
        self.assertFalse(listener.listener().is_listening())
        self.assertFalse(prefs.get(listener.LISTEN_PREF))

    def test_debugger_preferences(self):
        from qtedit.debugger import listener
        from qtedit.prefs_dialog import PreferencesDialog
        dialog = PreferencesDialog(self.window)
        self.addCleanup(dialog.deleteLater)
        self.assertIsNotNone(dialog.item_for("debuggerItem"))
        dialog.show_panel("debuggerItem")
        panel = dialog.panel(listener.PANEL_URL)
        self.assertEqual(panel.elements[listener.PORT_PREF].text(), "9003")
        self.assertTrue(all(binding.supported for binding in panel.bindings))

    def test_node_needs_js_debug(self):
        from unittest import mock
        from qtedit.debugger import jsdebug
        if adapters._interpreter(None, "NodeJS") is None:
            self.skipTest("no node")
        path = os.path.join(self.dir, "n.js")
        with open(path, "w") as f:
            f.write("console.log(2 * 3);\n")
        self.window.open_file(path)
        self.assertEqual(debugger_controller.language_of(self.window._editor()), "Node.js")
        with mock.patch.dict(os.environ, {jsdebug.ENV_OVERRIDE: ""}), \
                mock.patch.object(jsdebug, "install_dir", lambda: os.path.join(self.dir, "none")), \
                mock.patch.object(jsdebug, "offer", return_value=None) as offer:
            self.assertIsNone(self.debugger.start())
        offer.assert_called_once()
        self.assertEqual(self.debugger.panes, [])
        # Running it needs no debugger.
        self.commands["cmd_dbgRun"].run()
        pane = self.debugger.active
        self.assertTrue(wait_for(lambda: pane.session.state == base.DONE, 30))
        self.assertEqual(pane.output.toPlainText().strip(), "6")

    def test_run_without_debugging(self):
        self.commands["cmd_dbgRun"].run()
        pane = self.debugger.active
        self.assertTrue(wait_for(lambda: pane.session.state == base.DONE, 30))
        self.assertEqual(pane.output.toPlainText().strip(), "6")
        self.assertEqual(pane.session.exit_code, 0)


if __name__ == "__main__":
    unittest.main()

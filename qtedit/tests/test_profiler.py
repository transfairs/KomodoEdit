import base64
import io
import marshal
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import profiler as prof  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])

DEMO = """\
def fib(n):
    return n if n < 2 else fib(n - 1) + fib(n - 2)


def helper():
    return [x * x for x in range(2000)]


def work():
    total = 0
    for i in range(16):
        total += fib(i)
    helper()
    return total


work()
"""

# Xdebug 3 style: compressed names, Time_(10ns), a call into a function of
# another file given by cfl, then a call into one of the same file.
XDEBUG3 = """\
version: 1
creator: xdebug 3.2.0 (PHP 8.2.0)
cmd: /srv/www/index.php
part: 1
positions: line

events: Time_(10ns) Memory_(bytes)

fl=(1) php:internal
fn=(1) php::strlen
2 50 0

fl=(2) /srv/www/lib.php
fn=(2) helper
3 1000 64
cfl=(1)
cfn=(1)
calls=1 0 0
+1 50 0

fl=(3) /srv/www/index.php
fn=(3) {main}
1 200000 0
cfl=(2)
cfn=(2)
calls=2 0 0
+4 2100 64
cfn=(4) local
calls=1 0 0
* 300 0

fn=(4)
7 300 0

summary: 202400 128
"""


def wait_for(predicate, timeout=30):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            return False
        _app.processEvents()
        time.sleep(0.01)
    return True


def make_pstats(directory):
    script = os.path.join(directory, "demo.py")
    with open(script, "w") as f:
        f.write(DEMO)
    out = os.path.join(directory, "demo.pstats")
    subprocess.run([sys.executable, "-m", "cProfile", "-o", out, script], check=True,
                   stdout=subprocess.DEVNULL, cwd=directory)
    return script, out


class ModelTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.script, cls.pstats = make_pstats(cls.dir)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir)

    def test_python_profile(self):
        profile = prof.load_from_file(self.pstats)
        self.assertIsInstance(profile, prof.PythonProfile)
        self.assertEqual(profile.name, "demo.pstats")
        self.assertGreater(profile.total_cpu_time, 0)
        # The exec wrapper is skipped: the script's module is the top.
        tops = profile.hierarchical_items()
        self.assertEqual([(t.name, t.path, t.line) for t in tops], [("<module>", self.script, 1)])
        items = {i.name: i for i in profile.all_items()}
        fib = items["fib"]
        self.assertEqual(fib.path, self.script)
        self.assertEqual(fib.line, 1)
        self.assertGreater(fib.total_num_calls, fib.num_calls)  # recursion: primitive calls
        self.assertEqual({c.name for c in fib.all_callers()}, {"fib", "work"})
        work = items["work"]
        self.assertEqual({c.name for c in work.all_callees()}, {"fib", "helper"})
        self.assertTrue(work.has_children)
        # Called By: the caller's numbers for its calls into fib.
        caller = next(c for c in fib.all_callers() if c.name == "work")
        self.assertEqual(caller.num_calls, 16)
        self.assertLessEqual(caller.cumulative_cpu_time, fib.cumulative_cpu_time + 1e-9)
        self.assertLessEqual(fib.own_cpu_percentage, 100)
        # Sorted by own time, the costliest first.
        own = [i.own_cpu_time for i in profile.all_items()]
        self.assertEqual(own, sorted(own, reverse=True))

    def test_python_children_share(self):
        profile = prof.load_from_file(self.pstats)
        module = profile.hierarchical_items()[0]
        work = next(c for c in module.children() if c.name == "work")
        fib = next(c for c in work.children() if c.name == "fib")
        self.assertEqual(round(fib.num_calls), 16)

    def test_bad_data(self):
        for data in (b"", b"\x00\x01garbage", marshal.dumps([1, 2, 3]), marshal.dumps({"a": 1})):
            with self.assertRaises(prof.InvalidProfileData):
                prof.load_from_bytes("x", data)
        with self.assertRaises(prof.InvalidProfileData):
            prof.load_from_bytes("x", b"cmd: x\nfn=main\n0 1\n")  # no events:

    def test_format_detection(self):
        self.assertTrue(prof.looks_like_callgrind(XDEBUG3.encode()))
        self.assertTrue(prof.looks_like_callgrind(b"events: Ir\n"))
        with open(self.pstats, "rb") as f:
            self.assertFalse(prof.looks_like_callgrind(f.read()))

    def test_xdebug3_callgrind(self):
        profile = prof.load_from_bytes("cachegrind.out.1", XDEBUG3)
        self.assertIsInstance(profile, prof.CallgrindProfile)
        self.assertEqual(profile.language, "PHP")  # from cmd:
        self.assertEqual(profile.per_second, 1e8)  # 10ns units
        self.assertAlmostEqual(profile.total_cpu_time, 202400 / 1e8)
        tops = profile.hierarchical_items()
        self.assertEqual([t.name for t in tops], ["{main}"])
        main = tops[0]
        self.assertEqual(main.path, "/srv/www/index.php")
        self.assertEqual(main.line, 1)
        # Cumulative: its own time and its calls.
        self.assertAlmostEqual(main.cumulative_cpu_time, (200000 + 2100 + 300) / 1e8)
        children = {c.name: c for c in main.children()}
        self.assertEqual(set(children), {"helper", "local"})
        helper = children["helper"]
        self.assertEqual(helper.path, "/srv/www/lib.php")
        self.assertEqual(helper.num_calls, 2)
        self.assertAlmostEqual(helper.cumulative_cpu_time, 2100 / 1e8)
        # The cfl= of the first call doesn't stick to the next one.
        self.assertEqual(children["local"].path, "/srv/www/index.php")
        strlen = helper.children()[0]
        self.assertEqual((strlen.name, strlen.path), ("php::strlen", "php:internal"))
        items = {i.name: i for i in profile.all_items()}
        self.assertEqual(items["helper"].total_num_calls, 2)
        self.assertEqual(items["helper"].line, 3)
        callers = items["php::strlen"].all_callers()
        self.assertEqual([(c.name, c.num_calls) for c in callers], [("helper", 1)])

    def test_callgrind_positions_and_units(self):
        data = ("events: Ticks_(ms) Ir\npositions: instr line\n"
                "fl=a.py\nfn=f\n0x10 4 5 1\n+2 +1 7 1\ncfn=g\ncalls=3 0x20 9\n* * 6 3\n"
                "fn=g\n0x20 9 6 3\n")
        profile = prof.load_from_bytes("x", data)
        self.assertEqual(profile.per_second, 1000.0)
        f = next(i for i in profile.all_items() if i.name == "f")
        self.assertEqual(f.line, 4)
        self.assertAlmostEqual(f.own_cpu_time, 12 / 1000)
        g = next(i for i in profile.all_items() if i.name == "g")
        self.assertEqual(g.total_num_calls, 3)
        self.assertEqual(g.line, 9)
        self.assertAlmostEqual(profile.total_cpu_time, 18 / 1000)

    def test_callgrind_recursion_only(self):
        data = "events: Time\nfl=x.php\nfn=a\n1 10\ncfn=a\ncalls=1 1\n1 10\n"
        profile = prof.load_from_bytes("x", data)
        self.assertEqual([i.name for i in profile.hierarchical_items()], ["a"])

    def test_komodo_samples(self):
        for name in ("cachegrind.out", "cachegrind.out.29188"):
            path = os.path.join("/home/mause/OpenKomodoIDE/src/modules/profiler/samples", name)
            if not os.path.exists(path):
                self.skipTest("Komodo IDE source not here")
            profile = prof.load_from_file(path)
            self.assertTrue(profile.all_items())
            self.assertGreater(profile.total_cpu_time, 0)

    def test_numbers(self):
        self.assertEqual(prof.nice_number(1234.56), "1234")
        self.assertEqual(prof.nice_number(51.236), "51.24")
        self.assertEqual(prof.nice_number(0.123456), "0.12346")
        self.assertEqual(prof.nice_number(2.0), "2")
        self.assertEqual(prof.nice_number(0.000001), "0")
        self.assertEqual(prof.calls_text(15.9999), "16")

    def test_gzip(self):
        import gzip
        profile = prof.load_from_bytes("x.gz", gzip.compress(XDEBUG3.encode()))
        self.assertIsInstance(profile, prof.CallgrindProfile)
        with self.assertRaises(prof.InvalidProfileData):
            prof.load_from_bytes("x.gz", b"\x1f\x8bbroken")

    def test_remote_data(self):
        raw = XDEBUG3.encode()
        self.assertEqual(prof.decode_remote_data(base64.b64encode(raw).decode()), raw)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("xdebug_profile.out", raw)
        self.assertEqual(prof.decode_remote_data(base64.b64encode(buffer.getvalue()).decode(), "zip"), raw)
        with self.assertRaises(prof.InvalidProfileData):
            prof.decode_remote_data(base64.b64encode(b"not a zip").decode(), "zip")


class WindowTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.script, cls.pstats = make_pstats(cls.dir)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir)

    def setUp(self):
        from qtedit.profiler import window as w
        self.w = w
        self.prefs = PrefSet()
        self.opened = []
        self.win = w.ProfilerWindow(self.prefs, open_location=lambda p, line: self.opened.append((p, line)))
        self.addCleanup(lambda: (self.win.close(), QCoreApplication.sendPostedEvents(
            None, QEvent.Type.DeferredDelete)))

    def load(self, path=None):
        self.win.load_file(path or self.pstats)
        self.win.wait_loaded()
        self.assertTrue(wait_for(lambda: self.win.profile is not None or self.win.deck.currentIndex() != 1))

    def test_empty_and_titles(self):
        self.assertEqual(self.win.windowTitle(), "Komodo Code Profiler")
        self.assertEqual(self.win.deck.currentIndex(), self.win.DECK_EMPTY)
        self.load()
        self.assertEqual(self.win.deck.currentIndex(), self.win.DECK_VIEW)
        self.assertRegex(self.win.windowTitle(), r"^Code Profiler, total time: [\d.]+ seconds$")

    def test_flat_view(self):
        self.load()
        flat = self.win.flat
        self.assertIs(self.win.view, flat)
        self.assertEqual([flat.tree.headerItem().text(i) for i in range(5)],
                         ["Function", "Num Calls", "Cumulative Time", "Own Time", "Chart"])
        self.assertEqual(flat.tree.currentItem(), flat.tree.topLevelItem(0))
        self.assertEqual(flat.selected_item().name, "fib")  # most own time
        callers = [flat.callers.topLevelItem(i).text(0) for i in range(flat.callers.topLevelItemCount())]
        self.assertEqual(set(callers), {"fib", "work"})
        self.assertEqual(flat.tabs.tabText(0), "Calls")
        self.assertEqual(flat.tabs.tabText(1), "Source Code")
        source = flat.source
        self.assertIn("def fib(n):", source.view.getText())
        self.assertTrue(source.open_button.isEnabled())
        self.assertEqual(source.view.markerNext(0, 1 << self.w.SOURCE_MARKER), 0)
        source.open_in_editor()
        self.assertEqual(self.opened, [(self.script, 1)])
        # A double-clicked caller is selected in the list.
        work_row = next(flat.callers.topLevelItem(i) for i in range(flat.callers.topLevelItemCount())
                        if flat.callers.topLevelItem(i).text(0) == "work")
        flat._follow(work_row, 0)
        self.assertEqual(flat.selected_item().name, "work")
        self.assertIn("helper", [flat.callees.topLevelItem(i).text(0)
                                 for i in range(flat.callees.topLevelItemCount())])
        # Sorting by name, then by the chart (= cumulative time).
        flat.tree.sortItems(0, self.w.Qt.SortOrder.AscendingOrder)
        names = [flat.tree.topLevelItem(i).text(0) for i in range(flat.tree.topLevelItemCount())]
        self.assertEqual(names, sorted(names, key=str.lower))
        flat.tree.header().setSortIndicator(flat.CHART, self.w.Qt.SortOrder.DescendingOrder)
        cumulative = [flat.tree.topLevelItem(i).data(2, self.w.ROLE_SORT)
                      for i in range(flat.tree.topLevelItemCount())]
        self.assertEqual(cumulative, sorted(cumulative, reverse=True))

    def test_source_unavailable(self):
        self.load()
        source = self.win.flat.source
        builtin = next(i for i in self.win.profile.all_items() if i.path == "~")
        self.assertFalse(source.show_item(self.win.profile, builtin))
        self.assertEqual(source.view.getText(), "<Source code unavailable - binary Python module>")
        self.assertFalse(source.open_button.isEnabled())
        php = prof.load_from_bytes("x", XDEBUG3)
        strlen = next(i for i in php.all_items() if i.name == "php::strlen")
        source.show_item(php, strlen)
        self.assertEqual(source.view.getText(), "<Source code unavailable - internal PHP method>")
        missing = next(i for i in php.all_items() if i.name == "helper")
        source.show_item(php, missing)
        self.assertEqual(source.view.getText(), "<Source code unavailable>")

    def test_hierarchical_view(self):
        self.load()
        self.win.layout_combo.setCurrentIndex(1)
        self.assertEqual(self.prefs.get(self.w.LAYOUT_PREF), "hierachical")
        view = self.win.hierarchical
        self.assertIs(self.win.view, view)
        self.assertEqual([view.tree.headerItem().text(i) for i in range(6)],
                         ["Function", "Num Calls", "Own Time", "Total Calls", "Cumulative Time", "Chart"])
        top = view.tree.topLevelItem(0)
        self.assertEqual(top.text(0), "<module>")
        # Opened along the hot spots: <module> > work > fib > fib ...
        self.assertTrue(top.isExpanded())
        current = view.tree.currentItem()
        chain = []
        while current is not None:
            chain.append(current.profile_item.name)
            current = current.parent()
        self.assertEqual(chain[-3:], ["fib", "work", "<module>"])
        # Recursion is cut: fib under fib is marked and has no children.
        work = next(top.child(i) for i in range(top.childCount()) if top.child(i).profile_item.name == "work")
        fib = next(work.child(i) for i in range(work.childCount()) if work.child(i).profile_item.name == "fib")
        fib.setExpanded(True)
        texts = [fib.child(i).text(0) for i in range(fib.childCount())]
        self.assertIn("\u21b0 fib (recursion)", texts)
        self.assertIn("fib", view.source.view.getText())

    def test_layout_remembered_and_button_text(self):
        self.prefs.set(self.w.LAYOUT_PREF, "hierachical")
        win = self.w.ProfilerWindow(self.prefs)
        self.addCleanup(win.close)
        self.assertEqual(win.layout_name(), "hierachical")
        self.assertFalse(win.button_text)
        win._toggle_button_text(True)
        self.assertTrue(self.prefs.get(self.w.BUTTON_TEXT_PREF))
        self.assertEqual(win.toolbar.toolButtonStyle(), self.w.Qt.ToolButtonStyle.ToolButtonTextBesideIcon)

    def test_save_and_bad_file(self):
        from qtedit import dialogs
        alerts = []
        original = dialogs.alert
        dialogs.alert = lambda prefs, prompt, text=None, title=None, **kw: alerts.append((prompt, text, title))
        self.addCleanup(lambda: setattr(dialogs, "alert", original))
        self.win.save_file()
        self.assertEqual(alerts[-1], ("No profile data has been loaded.", None, "Save Error"))
        bad = os.path.join(self.dir, "bad.out")
        with open(bad, "wb") as f:
            f.write(b"\x00\x01nonsense")
        self.load(bad)
        self.assertTrue(wait_for(lambda: alerts[-1][2] == "Load Error"))
        self.assertEqual(alerts[-1][0], "Unable to load profile data - unexpected data format.")
        self.assertIn("bad.out", alerts[-1][1])
        self.assertEqual(self.win.deck.currentIndex(), self.win.DECK_EMPTY)
        self.load()
        target = os.path.join(self.dir, "saved.pstats")
        from PySide6.QtWidgets import QFileDialog
        original_save = QFileDialog.getSaveFileName
        QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (target, ""))
        self.addCleanup(lambda: setattr(QFileDialog, "getSaveFileName", original_save))
        self.assertEqual(self.win.save_file(), target)
        with open(target, "rb") as a, open(self.pstats, "rb") as b:
            self.assertEqual(a.read(), b.read())
        self.assertEqual(self.prefs.get(self.w.OPEN_DIR_PREF), self.dir)

    def test_load_data(self):
        self.win.load_data(XDEBUG3.encode())
        self.win.wait_loaded()
        self.assertTrue(wait_for(lambda: self.win.profile is not None))
        self.assertIsInstance(self.win.profile, prof.CallgrindProfile)
        self.assertEqual(self.win.flat.selected_item().name, "{main}")


class RemoteTestCase(unittest.TestCase):
    def test_profile_data_fetch(self):
        from PySide6.QtNetwork import QHostAddress, QTcpServer, QTcpSocket
        from qtedit.debugger.dbgp import DbgpBuffer
        from qtedit.profiler import remote
        from qtedit.profiler import window as w
        import xml.etree.ElementTree as ET

        server = QTcpServer()
        self.assertTrue(server.listen(QHostAddress.LocalHost, 0))
        client = QTcpSocket()
        client.connectToHost(QHostAddress.LocalHost, server.serverPort())
        self.assertTrue(wait_for(server.hasPendingConnections, 10))
        ide_side = server.nextPendingConnection()
        received = []
        client.readyRead.connect(lambda: received.append(bytes(client.readAll())))

        prefs = PrefSet()
        prefs.set("donotask_allow_remote_profiling", True)
        prefs.set("donotask_action_allow_remote_profiling", "Yes")
        init = ET.fromstring('<init xmlns="urn:debugger_protocol_v1" type="code_profiling" '
                             'fileuri="file:///srv/www/index.php" language="PHP"/>')
        fetcher = remote.fetch(ide_side, DbgpBuffer(), init, None, prefs)
        self.assertTrue(wait_for(lambda: b"profile_data -i 1\x00" in b"".join(received), 10))
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("xdebug_profile.out", XDEBUG3)
        payload = base64.b64encode(buffer.getvalue()).decode()
        xml = (f'<?xml version="1.0" encoding="iso-8859-1"?>\n<response xmlns="urn:debugger_protocol_v1" '
               f'command="profile_data" transaction_id="1" encoding="base64" datatype="zip">{payload}</response>')
        data = xml.encode()
        client.write(str(len(data)).encode() + b"\x00" + data + b"\x00")
        self.assertTrue(wait_for(lambda: fetcher.done, 10))
        self.assertIsNone(fetcher.error)
        window = fetcher.result
        self.addCleanup(lambda: window.close())
        window.wait_loaded()
        self.assertTrue(wait_for(lambda: window.profile is not None, 10))
        self.assertIn(window, w.windows())
        self.assertTrue(wait_for(lambda: b"stop -i 2\x00" in b"".join(received), 10))

    def test_refused(self):
        from PySide6.QtNetwork import QHostAddress, QTcpServer, QTcpSocket
        from qtedit.debugger.dbgp import DbgpBuffer
        from qtedit.profiler import remote
        import xml.etree.ElementTree as ET

        server = QTcpServer()
        self.assertTrue(server.listen(QHostAddress.LocalHost, 0))
        client = QTcpSocket()
        client.connectToHost(QHostAddress.LocalHost, server.serverPort())
        self.assertTrue(wait_for(server.hasPendingConnections, 10))
        ide_side = server.nextPendingConnection()
        prefs = PrefSet()
        prefs.set("donotask_allow_remote_profiling", True)
        prefs.set("donotask_action_allow_remote_profiling", "No")
        init = ET.fromstring('<init type="code_profiling"/>')
        fetcher = remote.fetch(ide_side, DbgpBuffer(), init, None, prefs)
        data = (f'<response command="profile_data" transaction_id="1" encoding="base64">'
                f'{base64.b64encode(XDEBUG3.encode()).decode()}</response>').encode()
        client.write(str(len(data)).encode() + b"\x00" + data + b"\x00")
        self.assertTrue(wait_for(lambda: fetcher.done, 10))
        self.assertIsNone(fetcher.result)

    def test_error_response(self):
        from PySide6.QtNetwork import QHostAddress, QTcpServer, QTcpSocket
        from qtedit.debugger.dbgp import DbgpBuffer
        from qtedit.profiler import remote
        import xml.etree.ElementTree as ET

        server = QTcpServer()
        self.assertTrue(server.listen(QHostAddress.LocalHost, 0))
        client = QTcpSocket()
        client.connectToHost(QHostAddress.LocalHost, server.serverPort())
        self.assertTrue(wait_for(server.hasPendingConnections, 10))
        fetcher = remote.fetch(server.nextPendingConnection(), DbgpBuffer(),
                               ET.fromstring('<init type="code_profiling"/>'), None, PrefSet())
        data = (b'<response command="profile_data" transaction_id="1"><error code="800">'
                b'<message>profiler not started</message></error></response>')
        client.write(str(len(data)).encode() + b"\x00" + data + b"\x00")
        self.assertTrue(wait_for(lambda: fetcher.done, 10))
        self.assertEqual(fetcher.error, "profiler not started")


class MainWindowTestCase(unittest.TestCase):
    def setUp(self):
        from qtedit.debugger import breakpoints
        from qtedit.debugger import controller as debugger_controller
        from qtedit.main_window import MainWindow
        self.debugger_controller = debugger_controller
        self.dir = tempfile.mkdtemp()
        debugger_controller.reset_breakpoint_manager(
            breakpoints.BreakpointManager(os.path.join(self.dir, "breakpoints.json")))
        from qtedit import dialogs
        self.alerts = []
        original = dialogs.alert
        dialogs.alert = lambda prefs, prompt, text=None, title=None, **kw: self.alerts.append((prompt, title))
        self.addCleanup(lambda: setattr(dialogs, "alert", original))
        self.window = MainWindow(restore=False)
        self.window.show()

    def tearDown(self):
        from qtedit.profiler import window as w
        self.window.debugger().shutdown()
        for pane in list(self.window.debugger().panes):
            wait_for(lambda p=pane: not p.session.is_running(), 20)
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        w.close_all()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.debugger_controller.reset_breakpoint_manager()
        shutil.rmtree(self.dir)

    def labels(self, title):
        from PySide6.QtWidgets import QMenu
        menus = [m for m in self.window.menuBar().findChildren(QMenu) if m.title().replace("&", "") == title]
        self.assertTrue(menus, title)
        return [a.text().replace("&", "").split("\t")[0] for a in menus[0].actions()]

    def test_menus_toolbar_and_prefs(self):
        from qtedit import toolbar
        commands = self.window._komodo_commands()
        for command_id in (prof.COMMAND_OPEN, prof.COMMAND_OPEN_SAVED, prof.COMMAND_PROFILE):
            self.assertIn(command_id, commands)
        tools = self.labels("Tools")
        self.assertEqual(tools[tools.index("Check Spelling...") + 1], "Code Profiler")
        debug = self.labels("Debug")
        self.assertEqual(debug[debug.index("Run Without Debugging") + 1], "Start Code Profiling")
        ids = [b.id for g in toolbar.LEFT for b in g.buttons]
        self.assertEqual(ids[ids.index("buttonInteractiveShell") + 1], "buttonCodeProfiler")
        from PySide6.QtWidgets import QMenu
        menu = QMenu()
        self.window._fill_profiler_button_menu(menu)
        self.assertEqual([a.text() for a in menu.actions()], ["Open Profile", "Start Code Profiling"])
        self.assertFalse(menu.actions()[1].isEnabled())  # no file
        from qtedit.profiler import window as w
        profiler_window = self.window._open_profiler()
        self.assertIn(profiler_window, w.windows())
        self.assertEqual(profiler_window.deck.currentIndex(), profiler_window.DECK_EMPTY)

        from qtedit.debugger import listener
        from qtedit.prefs_dialog import PreferencesDialog
        dialog = PreferencesDialog(self.window)  # (goes with the window)
        dialog.show_panel("debuggerItem")
        panel = dialog.panel(listener.PANEL_URL)
        combo = panel.elements["profilerRemoteRequests"]
        self.assertEqual([combo.itemText(i) for i in range(combo.count())],
                         ["Prompt for request confirmation", "Allow all Profiling requests",
                          "Refuse all Profiling requests"])
        combo.setCurrentIndex(2)
        changes = dialog.changes()
        self.assertIs(changes["donotask_allow_remote_profiling"], True)
        self.assertEqual(changes["donotask_action_allow_remote_profiling"], "No")

    def test_start_code_profiling_python(self):
        script = os.path.join(self.dir, "demo.py")
        with open(script, "w") as f:
            f.write(DEMO)
        self.window.open_file(script)
        from qtedit.profiler import window as w
        before = set(w.windows())
        pane = self.window.debugger().start_profiling()
        self.assertIsNotNone(pane)
        self.assertTrue(pane.session.profiling)
        self.assertTrue(wait_for(lambda: set(w.windows()) - before, 60))
        profiler_window = (set(w.windows()) - before).pop()
        profiler_window.wait_loaded()
        self.assertTrue(wait_for(lambda: profiler_window.profile is not None, 30))
        names = {i.name for i in profiler_window.profile.all_items()}
        self.assertIn("fib", names)
        self.assertIsNone(pane.session.output_dir)  # cleaned up

    def test_start_code_profiling_php(self):
        php = shutil.which("php")
        if php is None:
            self.skipTest("no php")
        check = subprocess.run([php, "-m"], capture_output=True, text=True)
        if "xdebug" not in check.stdout.lower():
            self.skipTest("no Xdebug")
        script = os.path.join(self.dir, "demo.php")
        with open(script, "w") as f:
            f.write("<?php\nfunction f($n) { return $n < 2 ? $n : f($n - 1) + f($n - 2); }\necho f(12);\n")
        self.window.open_file(script)
        from qtedit.profiler import window as w
        before = set(w.windows())
        pane = self.window.debugger().start_profiling()
        self.assertIsNotNone(pane)
        self.assertTrue(wait_for(lambda: set(w.windows()) - before, 60))
        profiler_window = (set(w.windows()) - before).pop()
        profiler_window.wait_loaded()
        self.assertTrue(wait_for(lambda: profiler_window.profile is not None, 30), self.alerts)
        self.assertIsInstance(profiler_window.profile, prof.CallgrindProfile)
        self.assertEqual(profiler_window.profile.language, "PHP")
        self.assertIn("f", {i.name for i in profiler_window.profile.all_items()})

    def test_unsupported_language(self):
        path = os.path.join(self.dir, "x.rb")
        with open(path, "w") as f:
            f.write("puts 1\n")
        self.window.open_file(path)
        self.assertIsNone(self.window.debugger().start_profiling())
        self.assertEqual(self.alerts, [("Komodo does not support profiling for this language.", "Profiling Error")])


if __name__ == "__main__":
    unittest.main()

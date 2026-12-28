"""Perl debugging over DBGP with Devel::Debug::DBGp (debugger/perl.py):
the command line and environment, finding the library and the message
when it is missing, a session against a fake DBGP engine (breakpoints
set on init, stepping, variables, eval, Break Now), Run Without
Debugging, the Perl preferences, and the PerlApp debug mode's library.
The fake `perl` is perl_dbgp_support.FakePerl."""

import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from perl_dbgp_support import FakePerl, make_library  # noqa: E402
from qtedit.debugger import base, breakpoints, dbgp, dialogs, perl  # noqa: E402
from qtedit.debugger import controller as debugger_controller  # noqa: E402
from qtedit.prefs import get_global_prefs  # noqa: E402

_app = QApplication.instance() or QApplication([])
WINDOWS = sys.platform.startswith("win")
SCRIPT = "my $x = 1;\nmy $y = 2;\nmy $z = $x + $y;\nprint $z;\n"


def wait_for(predicate, timeout=30):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            return False
        _app.processEvents()
        time.sleep(0.01)
    return True


def collect(call, *args, timeout=30):
    box = []
    call(*args, lambda *result: box.append(result))
    if not wait_for(lambda: box, timeout):
        raise AssertionError(f"no answer from {call.__name__}")
    return box[0]


class _PerlTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="qtedit-perl-dbgp-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.library = make_library(os.path.join(self.tmp, "lib dir", "Devel", "Debug", "DBGp", "perl5db"))
        self.fake = FakePerl(os.path.join(self.tmp, "perl"), library=self.library)
        self.prefs = get_global_prefs()
        perl.register_prefs()
        self.set_pref(perl.INTERPRETER_PREF, self.fake.path)
        perl.forget()
        self.addCleanup(perl.forget)
        self.work = os.path.join(self.tmp, "work dir")
        os.makedirs(self.work)
        self.script = os.path.join(self.work, "hello.pl")
        with open(self.script, "w") as f:
            f.write(SCRIPT)

    def set_pref(self, name, value):
        had, old = self.prefs.has_local(name), self.prefs.get(name)
        self.prefs.set(name, value)
        if had:
            self.addCleanup(self.prefs.set, name, old)
        else:
            self.addCleanup(self.prefs.delete, name)


# -- the pieces --------------------------------------------------------------------

class PiecesTestCase(_PerlTestCase):
    def config(self, **kwargs):
        return base.LaunchConfig(self.script, **kwargs)

    def test_perl_options_and_warnings(self):
        self.assertEqual(perl.perl_options(self.config()), ["-w"])  # Komodo's default
        self.assertEqual(perl.perl_options(self.config(warnings="all")), ["-W"])
        self.assertEqual(perl.perl_options(self.config(warnings="disabled")), ["-X"])
        self.assertEqual(perl.perl_options(self.config(interpreter_args=["-T", "-W"])), ["-T", "-W"])
        self.assertEqual(perl.perl_options(self.config(interpreter_args=["-Mstrict"])), ["-Mstrict", "-w"])

    def test_perldb_opts(self):
        self.assertEqual(perl.perldb_opts("", 9011), "RemotePort=127.0.0.1:9011")
        # Space separated (Komodo split at os.pathsep), the user's kept.
        self.assertEqual(perl.perldb_opts("NonStop=1 RemotePort=other:1 frame", 5, "/tmp/l.log"),
                         "NonStop=1 RemotePort=127.0.0.1:5 frame LogFile=/tmp/l.log")

    def test_log_file(self):
        self.assertEqual(perl.log_file(self.prefs), "")
        self.set_pref(perl.LOG_ENABLED_PREF, True)
        self.assertEqual(perl.log_file(self.prefs), os.path.join(tempfile.gettempdir(), perl.LOG_NAME))
        # The Browse button picks a folder: the log goes in it.
        self.set_pref(perl.LOG_PATH_PREF, self.work)
        self.assertEqual(perl.log_file(self.prefs), os.path.join(self.work, perl.LOG_NAME).replace(" ", "%20"))
        self.set_pref(perl.LOG_PATH_PREF, os.path.join(self.tmp, "my.log"))
        self.assertEqual(perl.log_file(self.prefs), os.path.join(self.tmp, "my.log"))

    def test_perl5db_require_escapes(self):
        self.assertEqual(perl.perl5db_require("/opt/it's"), "BEGIN { require '/opt/it\\'s/perl5db.pl' }")

    def test_run_command(self):
        self.set_pref(perl.EXTRA_PATHS_PREF, os.pathsep.join(["/opt/a", " ", "/opt/b"]))
        program, args = perl.run_command(self.config(args=["x y"], interpreter_args=["-T"]), self.prefs)
        self.assertEqual(program, self.fake.path)
        self.assertEqual(args, ["-T", "-w", "-I", "/opt/a", "-I", "/opt/b", self.script, "x y"])

    def test_options_dialog_warnings(self):
        options = {"language": "Perl", "script": self.script, "warnings": "all"}
        dialog = dialogs.DebugOptionsDialog(options, debugger_controller.LANGUAGES)
        self.addCleanup(dialog.deleteLater)
        self.assertTrue(dialog._form.isRowVisible(dialog.warnings_combo))
        self.assertEqual(dialog.options()["warnings"], "all")
        self.assertEqual(dialogs.options_to_config(dialog.options()).warnings, "all")
        dialog.language_combo.setCurrentText("PHP")
        self.assertFalse(dialog._form.isRowVisible(dialog.warnings_combo))


# -- finding the library -------------------------------------------------------------

@unittest.skipIf(WINDOWS, "the fake perl is a Python script with a #! line")
class LibraryTestCase(_PerlTestCase):
    def test_found_by_perl(self):
        self.set_pref(perl.EXTRA_PATHS_PREF, "/opt/extra")
        self.assertEqual(perl.find_library(self.prefs), self.library)
        call = self.fake.calls()[-1]
        self.assertEqual(call["argv"][1:], ["-I", "/opt/extra", "-MDevel::Debug::DBGp", "-e",
                                            "print Devel::Debug::DBGp->debugger_path"])
        # Remembered until refreshed.
        count = len(self.fake.calls())
        self.assertEqual(perl.library_dir(self.prefs), self.library)
        self.assertEqual(len(self.fake.calls()), count)
        perl.find_library(self.prefs, refresh=True)
        self.assertEqual(len(self.fake.calls()), count + 1)

    def test_missing(self):
        self.fake.configure(library=None)
        with self.assertRaises(perl.LibraryMissing) as caught:
            perl.find_library(self.prefs)
        message = str(caught.exception)
        self.assertIn("cpanm Devel::Debug::DBGp", message)
        self.assertIn(self.fake.path, message)
        self.assertIn("Perl Debugger Library", message)
        self.assertIsNone(perl.library_dir(self.prefs))
        # Installed since: a refresh finds it.
        self.fake.configure(library=self.library)
        self.assertIsNone(perl.library_dir(self.prefs))
        self.assertEqual(perl.library_dir(self.prefs, refresh=True), self.library)

    def test_a_library_without_perl5db(self):
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(empty)
        self.fake.configure(library=empty)
        self.assertIsNone(perl.library_dir(self.prefs))

    def test_the_pref_wins(self):
        mine = make_library(os.path.join(self.tmp, "mine"))
        self.fake.configure(library=None)
        self.set_pref(perl.LIBRARY_PREF, mine)
        self.assertEqual(perl.find_library(self.prefs), mine)
        self.assertEqual(self.fake.calls(), [])  # perl isn't asked
        self.set_pref(perl.LIBRARY_PREF, self.work)
        with self.assertRaises(perl.LibraryMissing) as caught:
            perl.find_library(self.prefs)
        self.assertIn("has no perl5db.pl", str(caught.exception))

    def test_no_perl(self):
        with self.assertRaises(perl.LibraryMissing) as caught:
            perl.find_library(self.prefs, perl=os.path.join(self.tmp, "no-perl"))
        self.assertIn("was not found", str(caught.exception))
        with mock.patch.object(perl, "interpreter", return_value=None):
            with self.assertRaises(perl.LibraryMissing) as caught:
                perl.find_library(self.prefs)
        self.assertEqual(str(caught.exception), perl.NO_PERL)

    def test_padwalker(self):
        prompts = []
        with mock.patch.object(perl, "padwalker_prompt", lambda parent, exe: prompts.append(exe) or False):
            self.fake.configure(library=self.library, padwalker=False)
            self.set_pref(perl.PADWALKER_PREF, True)
            perl.recommend_padwalker(None, self.fake.path, self.prefs, self.prefs)
            self.assertEqual(prompts, [self.fake.path])
            self.assertTrue(self.prefs.get(perl.PADWALKER_PREF))
        with mock.patch.object(perl, "padwalker_prompt", lambda parent, exe: True):
            perl.recommend_padwalker(None, self.fake.path, self.prefs, self.prefs)  # don't show again
        self.assertFalse(self.prefs.get(perl.PADWALKER_PREF))
        self.prefs.set(perl.PADWALKER_PREF, True)
        self.fake.configure(library=self.library, padwalker=True)
        perl.recommend_padwalker(None, self.fake.path, self.prefs, self.prefs)  # found: never again
        self.assertFalse(self.prefs.get(perl.PADWALKER_PREF))


# -- a session -------------------------------------------------------------------------

@unittest.skipIf(WINDOWS, "the fake perl is a Python script with a #! line")
class SessionTestCase(_PerlTestCase):
    def start(self, bps=None, **config):
        session = perl.PerlDbgpSession(self.prefs, library=self.library, perl=self.fake.path)
        self.addCleanup(self.finish, session)
        self.output = []
        session.output.connect(lambda text, category: self.output.append((text, category)))
        session.start(base.LaunchConfig(self.script, **config), bps or {})
        return session

    def finish(self, session):
        if session.is_running():
            session.stop()
            wait_for(lambda: not session.is_running(), 10)
        session.shutdown()
        session.deleteLater()

    def wait_break(self, session, line=None):
        self.assertTrue(wait_for(lambda: session.state in (base.BREAK, base.DONE)), "no break")
        self.assertEqual(session.state, base.BREAK)
        if line is not None:
            self.assertEqual((session.frames[0].path, session.frames[0].line), (self.script, line))

    def test_command_line_and_environment(self):
        self.set_pref(perl.EXTRA_PATHS_PREF, "/opt/extra")
        self.set_pref(perl.LOG_ENABLED_PREF, True)
        self.set_pref(perl.LOG_PATH_PREF, os.path.join(self.tmp, "dbgp.log"))
        session = self.start(stop_on_entry=True, args=["a b", "c"], interpreter_args=["-Mstrict"],
                             env={"PERLDB_OPTS": "NonStop=1 frame=2", "PERL5LIB": "/old/lib"})
        self.wait_break(session, 1)
        call = self.fake.debug_calls()[0]
        self.assertEqual(call["argv"][1:], ["-d", "-Mstrict", "-w", "-I", self.library, "-I", "/opt/extra",
                                            self.script, "a b", "c"])
        self.assertEqual(os.path.realpath(call["cwd"]), os.path.realpath(self.work))
        env = call["env"]
        self.assertEqual(env["PERL5LIB"], self.library + os.pathsep + "/old/lib")
        self.assertEqual(env["PERL5DB"], f"BEGIN {{ require '{self.library}/perl5db.pl' }}")
        port = session._server.serverPort()
        self.assertEqual(env["PERLDB_OPTS"], f"NonStop=1 frame=2 RemotePort=127.0.0.1:{port} "
                                             f"LogFile={os.path.join(self.tmp, 'dbgp.log')}")
        self.assertTrue(env["DBGP_IDEKEY"])
        self.assertEqual(session.language, "Perl")

    def test_breakpoints_set_on_init(self):
        bps = {self.script: [{"line": 3, "condition": None, "hit_value": 0, "hit_condition": ">="},
                             {"line": 4, "condition": "$z > 2", "hit_value": 2, "hit_condition": "=="}]}
        session = self.start(bps)
        self.wait_break(session, 3)
        commands = self.fake.commands()
        names = [c["command"] for c in commands]
        self.assertLess(names.index("breakpoint_set"), names.index("run"))
        sets = [c for c in commands if c["command"] == "breakpoint_set"]
        self.assertEqual(sets[0]["flags"]["t"], "line")
        self.assertEqual(sets[0]["flags"]["f"], dbgp.to_file_uri(self.script))
        self.assertEqual(sets[0]["flags"]["n"], "3")
        self.assertEqual((sets[1]["flags"]["t"], sets[1]["data"]), ("conditional", "$z > 2"))
        self.assertEqual((sets[1]["flags"]["h"], sets[1]["flags"]["o"]), ("2", "=="))
        self.assertFalse(session.can_pause)  # the engine said no supports_async
        # A breakpoint added while stopped goes at once; one removed too.
        session.set_breakpoints(self.script, [{"line": 4}])
        self.assertTrue(wait_for(lambda: [c["command"] for c in self.fake.commands()][-1] == "breakpoint_set"))
        session.continue_()
        self.wait_break(session, 4)
        session.continue_()
        self.assertTrue(wait_for(lambda: session.state == base.DONE))
        self.assertEqual(session.exit_code, 0)
        self.assertIn("fake perl: the end", "".join(t for t, c in self.output if c == "stdout"))

    def test_stepping(self):
        session = self.start(stop_on_entry=True)
        self.wait_break(session, 1)
        session.step_over()
        self.wait_break(session, 2)
        session.step_in()
        self.wait_break(session, 3)
        session.run_to(self.script, 4)
        self.wait_break(session, 4)
        temporary = [c for c in self.fake.commands() if c["command"] == "breakpoint_set"][-1]
        self.assertEqual((temporary["flags"]["n"], temporary["flags"]["r"]), ("4", "1"))
        session.step_out()
        self.assertTrue(wait_for(lambda: session.state == base.DONE))
        names = [c["command"] for c in self.fake.commands()]
        self.assertEqual(names[-1], "stop")
        self.assertIn("step_out", names)

    def test_variables_eval_and_set(self):
        session = self.start(stop_on_entry=True)
        self.wait_break(session, 1)
        (scopes,) = collect(session.scopes, 0)
        self.assertEqual([s.name for s in scopes], ["Locals", "Globals"])
        (variables,) = collect(session.variables, scopes[0].ref)
        values = {v.name: v.value for v in variables}
        self.assertEqual(values, {"$x": "42", "$u": "undef", "%h": "HASH(1)"})
        (children,) = collect(session.variables, variables[2].ref)
        self.assertEqual([(c.name, c.value) for c in children], [("a", '"apple"')])
        ok, text, _variable = collect(session.evaluate, "$x * 2", 0)
        self.assertEqual((ok, text), (True, '"<$x * 2>"'))
        ok, value = collect(session.set_variable, variables[0], scopes[0].ref, "7", 0)
        self.assertTrue(ok)
        (variables,) = collect(session.variables, scopes[0].ref)
        self.assertEqual(variables[0].value, "7")

    def test_break_now(self):
        self.fake.configure(library=self.library, async_=True)
        bps = {self.script: [{"line": 4}]}
        session = self.start(bps)
        self.wait_break(session, 4)
        self.assertTrue(session.can_pause)
        session._set_state(base.RUNNING)  # as if it ran on
        session.pause()
        self.assertTrue(wait_for(lambda: "break" in [c["command"] for c in self.fake.commands()]))


# -- the window ------------------------------------------------------------------------

@unittest.skipIf(WINDOWS, "the fake perl is a Python script with a #! line")
class WindowTestCase(_PerlTestCase):
    def setUp(self):
        super().setUp()
        from qtedit.main_window import MainWindow
        self.manager = breakpoints.BreakpointManager(os.path.join(self.tmp, "breakpoints.json"))
        debugger_controller.reset_breakpoint_manager(self.manager)
        self.addCleanup(debugger_controller.reset_breakpoint_manager)
        self.set_pref(perl.PADWALKER_PREF, False)
        self.window = MainWindow(restore=False)
        self.addCleanup(self.close)
        self.window.open_file(self.script)
        self.debugger = self.window.debugger()
        self.commands = self.window._komodo_commands()

    def close(self):
        self.debugger.shutdown()
        for pane in list(self.debugger.panes):
            wait_for(lambda p=pane: not p.session.is_running(), 20)
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()

    def test_language_and_debug_session(self):
        self.assertEqual(debugger_controller.language_of(self.window._editor()), "Perl")
        self.manager.add(self.script, 3)
        self.commands["cmd_dbgGoSkipDialog"].run()
        pane = self.debugger.active
        self.assertIsNotNone(pane)
        session = pane.session
        self.assertIsInstance(session, perl.PerlDbgpSession)
        self.assertTrue(wait_for(lambda: session.state == base.BREAK))
        self.assertEqual(session.frames[0].line, 3)
        self.assertEqual(self.window._editor().filepath, self.script)
        self.commands["cmd_dbgStepOver"].run()
        self.assertTrue(wait_for(lambda: session.state == base.BREAK and session.frames[0].line == 4))
        self.commands["cmd_dbgGo"].run()
        self.assertTrue(wait_for(lambda: session.state == base.DONE))
        self.assertIn("fake perl: the end", pane.output.toPlainText())

    def test_missing_library_message(self):
        self.fake.configure(library=None)
        with mock.patch.object(QMessageBox, "warning") as warning:
            self.assertIsNone(self.debugger.start())
        warning.assert_called_once()
        self.assertIn("cpanm Devel::Debug::DBGp", warning.call_args[0][2])
        self.assertEqual(self.debugger.panes, [])
        self.assertEqual(self.fake.debug_calls(), [])

    def test_padwalker_suggested(self):
        self.prefs.set(perl.PADWALKER_PREF, True)
        self.fake.configure(library=self.library, padwalker=False)
        prompts = []
        with mock.patch.object(perl, "padwalker_prompt", lambda parent, exe: prompts.append(exe) or True):
            pane = self.debugger.start(stop_on_entry=True)
        self.assertEqual(prompts, [self.fake.path])
        self.assertFalse(self.prefs.get(perl.PADWALKER_PREF))
        self.assertTrue(wait_for(lambda: pane.session.state == base.BREAK))

    def test_run_without_debugging(self):
        self.commands["cmd_dbgRun"].run()
        pane = self.debugger.active
        self.assertTrue(wait_for(lambda: pane.session.state == base.DONE))
        self.assertEqual(pane.output.toPlainText().strip(), f"ran -w {self.script}")
        self.assertEqual(pane.session.exit_code, 0)
        self.assertEqual(self.fake.debug_calls(), [])

    def test_perl_preferences(self):
        from qtedit.prefs_dialog import PreferencesDialog
        dialog = PreferencesDialog(self.window)
        self.addCleanup(dialog.deleteLater)
        dialog.show_panel("perlItem")
        panel = dialog.panel(perl.PERL_PANEL_URL)
        for element_id in (perl.LIBRARY_PREF, perl.LOG_ENABLED_PREF, perl.LOG_PATH_PREF):
            self.assertIn(element_id, panel.elements)
        for binding in panel.bindings:
            if binding.widget in (panel.elements[perl.LIBRARY_PREF], panel.elements[perl.LOG_PATH_PREF]):
                self.assertTrue(binding.supported)
        self.assertTrue(panel.elements[perl.LIBRARY_BROWSE_ID].isEnabled())
        self.assertTrue(panel.elements[perl.LOG_BROWSE_ID].isEnabled())
        self.assertEqual(panel.elements[perl.LIBRARY_STATUS_ID].text(), f"Found: {self.library}")
        script = panel._script
        script.pick_folder = lambda title, start: self.work
        script.browse_folder(perl.LIBRARY_PREF, "Perl Debugger Library")
        self.assertEqual(panel.elements[perl.LIBRARY_PREF].text(), self.work)
        self.assertEqual(panel.elements[perl.LIBRARY_STATUS_ID].text(), "This folder has no perl5db.pl.")


# -- PerlApp's debug mode ----------------------------------------------------------------

@unittest.skipIf(WINDOWS, "the fake perl is a Python script with a #! line")
class PerlAppDebugTestCase(_PerlTestCase):
    def test_pai_debug_option_uses_the_library(self):
        from qtedit.debugger import listener
        from qtedit.perldevkit import launcher
        self.assertIsNone(launcher.PERL_DBGP_DIR)
        self.assertEqual(launcher.perl_dbgp_dir(self.prefs), self.library)
        current = listener.listener()
        self.assertIsNone(launcher.pai_debug_option(self.prefs))  # not listening
        self.assertTrue(current.start(0))
        self.addCleanup(current.stop)
        self.assertEqual(launcher.pai_debug_option(self.prefs),
                         f"Komodo:127.0.0.1:{current.port()}:{self.library}")
        perl.forget()
        self.fake.configure(library=None)
        self.assertIsNone(launcher.pai_debug_option(self.prefs))
        mine = make_library(os.path.join(self.tmp, "mine"))
        self.set_pref(perl.LIBRARY_PREF, mine)
        self.assertEqual(launcher.pai_debug_option(self.prefs), f"Komodo:127.0.0.1:{current.port()}:{mine}")

    def test_perlapp_command_hacks(self):
        """generateHacksCommand's --lib: only for Komodo debugging."""
        from qtedit.perldevkit import perlapp_dialog
        calls = []

        class Dialog:
            tools = {}
            version = "6.0"

            def __init__(self, debugging):
                self.debugging = debugging

            def current_settings(self):
                return {"debugging": self.debugging}

            def pdk_type_value(self):
                return "app"

            def debugger_address(self):
                return "localhost", 9000

        with mock.patch("qtedit.perldevkit.perlapp.Command",
                        lambda settings, tool, version, address, perllib: calls.append(perllib)):
            perlapp_dialog.PerlAppDialog.command(Dialog("localKomodo"))
            perlapp_dialog.PerlAppDialog.command(Dialog("none"))
        self.assertEqual(calls, [self.library, None])


if __name__ == "__main__":
    unittest.main()

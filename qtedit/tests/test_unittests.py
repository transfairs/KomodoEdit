import os
import shutil
import sys
import tempfile
import textwrap
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import unittests  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.unittests import parsers  # noqa: E402

_app = QApplication.instance() or QApplication([])

PYTEST_OUTPUT = """\
============================= test session starts ==============================
platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /usr/bin/python3
rootdir: /tmp/ut/py
collecting ... collected 6 items

test_sample.py::test_passes PASSED
test_sample.py::test_fails FAILED
test_sample.py::TestGroup::test_method FAILED
test_sample.py::test_param[1] PASSED
test_sample.py::test_param[2] FAILED
test_sample.py::test_skipped SKIPPED (later)

=================================== FAILURES ===================================
__________________________________ test_fails __________________________________
test_sample.py:8: in test_fails
    assert "OK1" == "OK1foo"
E   AssertionError: assert 'OK1' == 'OK1foo'
E
E     - OK1foo
E     + OK1
____________________________ TestGroup.test_method _____________________________
test_sample.py:13: in test_method
    raise ValueError("bad value")
E   ValueError: bad value
----------------------------- Captured stderr call -----------------------------
to stderr
________________________________ test_param[2] _________________________________
test_sample.py:17: in test_param
    assert n == 1
E   assert 2 == 1
=========================== short test summary info ============================
SKIPPED [1] test_sample.py:19: later
FAILED test_sample.py::test_fails - AssertionError: assert 'OK1' == 'OK1foo'
FAILED test_sample.py::TestGroup::test_method - ValueError: bad value
FAILED test_sample.py::test_param[2] - assert 2 == 1
==================== 3 failed, 2 passed, 1 skipped in 0.02s ====================
"""

PROVE_OUTPUT = """\
./t/basic.t ..
1..3
ok 1 - first_thing works
not ok 2 - numbers match

#   Failed test 'numbers match'
#   at ./t/basic.t line 4.
#          got: '2'
#     expected: '3'
ok 3 - last one
# Looks like you failed 1 test of 3.
Dubious, test returned 1 (wstat 256, 0x100)
Failed 1/3 subtests
./t/other.t ..
1..1
ok 1 - other passes
ok
"""

GO_OUTPUT = """\
=== RUN   TestAdd
--- PASS: TestAdd (0.00s)
=== RUN   TestReplacePlaceholder
    terminal_test.go:25: expected: foox, actual: foo
--- FAIL: TestReplacePlaceholder (0.00s)
=== RUN   TestOther
    other_test.go:9: something went wrong
--- FAIL: TestOther (0.01s)
FAIL
"""

TEAMCITY_OUTPUT = """\
##teamcity[testSuiteStarted name='CalcTest' locationHint='php_qn:///src/tests/CalcTest.php::\\\\CalcTest']
##teamcity[testStarted name='testAdd' locationHint='php_qn:///src/tests/CalcTest.php::\\\\CalcTest::testAdd']
##teamcity[testFinished name='testAdd' duration='3']
##teamcity[testStarted name='testSub' locationHint='php_qn:///src/tests/CalcTest.php::\\\\CalcTest::testSub']
##teamcity[testFailed name='testSub' message='Failed asserting that 1 matches expected 2.' \
details=' /src/tests/CalcTest.php:12|n' type='comparisonFailure' actual='1' expected='2']
##teamcity[testFinished name='testSub' duration='1']
##teamcity[testStarted name='testBoom' locationHint='php_qn:///src/tests/CalcTest.php::\\\\CalcTest::testBoom']
##teamcity[testFailed name='testBoom' message='Exception: boom' details=' /src/tests/CalcTest.php:16|n']
##teamcity[testFinished name='testBoom' duration='0']
##teamcity[testSuiteFinished name='CalcTest']
"""


def parse(parser, text, chunk=None):
    """All entries, the text fed whole or in pieces of `chunk` chars."""
    results = {}
    pieces = [text] if chunk is None else [text[i:i + chunk] for i in range(0, len(text), chunk)]
    for piece in pieces:
        results.update(parser.feed(piece))
    results.update(parser.finish())
    return results


def by_summary(results):
    return {entry["summary"]: entry for entry in results.values()}


class PytestParserTestCase(unittest.TestCase):
    def check(self, results):
        entries = by_summary(results)
        self.assertEqual(entries["test passes"]["result"], "ok")
        self.assertEqual(entries["test skipped"]["result"], "ok")
        self.assertEqual(entries["test param[1]"]["result"], "ok")
        self.assertEqual(entries["test param[2]"]["result"], "not ok")
        fails = entries["test fails"]
        self.assertEqual(fails["result"], "not ok")
        self.assertEqual(fails["data"]["expected"], " OK1foo")
        self.assertEqual(fails["data"]["actual"], " OK1")
        self.assertEqual(fails["data"]["AssertionError"], "assert 'OK1' == 'OK1foo'")
        self.assertEqual(fails["group"], "test_sample.py")
        self.assertEqual(fails["location"]["path"], "test_sample.py")
        self.assertEqual(fails["location"]["symbol"], "test_fails")
        method = entries["test method"]
        self.assertEqual(method["group"], "test_sample.py::TestGroup")
        self.assertEqual(method["data"]["ValueError"], "bad value")
        self.assertIn("to stderr", method["data"]["stderr"])
        self.assertEqual(entries["test param[2]"]["location"]["symbol"], "test_param")
        self.assertEqual(len(entries), 6)

    def test_whole(self):
        self.check(parse(parsers.PytestParser(), PYTEST_OUTPUT))

    def test_lines_cut_by_reads(self):
        """Komodo's parser lost lines a read cut in two."""
        self.check(parse(parsers.PytestParser(), PYTEST_OUTPUT, chunk=7))


class TapParserTestCase(unittest.TestCase):
    def check(self, results):
        entries = by_summary(results)
        self.assertEqual(entries["first thing works"]["result"], "ok")
        self.assertEqual(entries["first thing works"]["group"], "./t/basic.t")
        self.assertEqual(entries["first thing works"]["number"], "1")
        failed = entries["numbers match"]
        self.assertEqual(failed["result"], "not ok")
        self.assertIn("got: '2'", failed["data"]["message"])
        self.assertIn("expected: '3'", failed["data"]["message"])
        error = entries["Looks like you failed 1 test of 3."]
        self.assertEqual(error["result"], "error")
        self.assertIn("Dubious", error["data"]["message"])
        self.assertIn("Failed 1/3", error["data"]["message"])
        self.assertEqual(entries["other passes"]["group"], "./t/other.t")

    def test_whole(self):
        self.check(parse(parsers.TapParser(), PROVE_OUTPUT))

    def test_pieces(self):
        self.check(parse(parsers.TapParser(), PROVE_OUTPUT, chunk=5))


class GoParserTestCase(unittest.TestCase):
    def test_parse(self):
        entries = by_summary(parse(parsers.GoParser(), GO_OUTPUT, chunk=11))
        self.assertEqual(entries["TestAdd"]["result"], "ok")
        replace = entries["TestReplacePlaceholder"]
        self.assertEqual(replace["result"], "not ok")
        self.assertEqual(replace["duration"], "0.00s")
        # The messages come before the result line in Go 1.14 and later.
        self.assertEqual(replace["data"]["expected"], "foox")
        self.assertEqual(replace["location"]["line"], 25)
        self.assertEqual(entries["TestAdd"]["data"]["message"], "")
        other = entries["TestOther"]
        self.assertEqual(other["result"], "not ok")
        self.assertEqual(other["data"]["message"], "other_test.go:9: something went wrong\n")

    def test_message_after_the_result(self):
        """go test before 1.14: the messages follow the result."""
        text = "--- FAIL: TestReplace (0.00s)\n\tterminal_test.go:25: expected: foox, actual: foo\n"
        entries = by_summary(parse(parsers.GoParser(), text))
        entry = entries["TestReplace"]
        self.assertEqual(entry["data"]["expected"], "foox")
        self.assertEqual(entry["data"]["actual"], "foo")
        self.assertEqual(entry["location"], {"symbol": "TestReplace", "search": "TestReplace",
                                             "path": "terminal_test.go", "line": 25})


class TeamCityParserTestCase(unittest.TestCase):
    def test_parse(self):
        entries = by_summary(parse(parsers.TeamCityParser(), TEAMCITY_OUTPUT, chunk=13))
        add = entries["testAdd"]
        self.assertEqual((add["result"], add["state"], add["duration"]), ("ok", "done", "3"))
        self.assertEqual(add["group"], "CalcTest")
        self.assertEqual(add["location"]["path"], "/src/tests/CalcTest.php")
        sub = entries["testSub"]
        self.assertEqual(sub["result"], "not ok")
        self.assertEqual(sub["data"]["expected"], "2")
        self.assertEqual(sub["data"]["actual"], "1")
        self.assertEqual(sub["data"]["details"], " /src/tests/CalcTest.php:12\n")
        self.assertEqual(entries["testBoom"]["result"], "error")


class ConfigTestCase(unittest.TestCase):
    def setUp(self):
        self.global_prefs = PrefSet()
        self.project_prefs = PrefSet(self.global_prefs)
        self.sources = unittests.config_sources(self.global_prefs, self.project_prefs)

    def test_save_list_delete(self):
        unittests.save_config(self.sources, "a", {"name": "Zed", "path": "/p", "handler": "pytest3",
                                                  "saveTo": "global"})
        unittests.save_config(self.sources, "b", {"name": "Alpha", "path": "/q", "handler": "prove",
                                                  "saveTo": "project"})
        self.assertIn("a", self.global_prefs.get(unittests.CONFIGS_PREF))
        self.assertNotIn("b", self.global_prefs.get(unittests.CONFIGS_PREF))
        # The project's own, not the inherited global ones.
        self.assertEqual(sorted(cid for cid, _c in unittests.get_configs(self.sources)), ["a", "b"])
        ordered = unittests.sorted_configs(unittests.get_configs(self.sources))
        self.assertEqual([unittests.config_label(c) for _i, c in ordered], ["Zed - Global", "Alpha - Project"])
        unittests.save_config(self.sources, "b", dict(unittests.get_config(self.sources, "b"), name="Beta"))
        self.assertEqual(unittests.get_config(self.sources, "b")["name"], "Beta")
        self.assertTrue(unittests.delete_config(self.sources, "a"))
        self.assertEqual([cid for cid, _c in unittests.get_configs(self.sources)], ["b"])

    def test_configs_without_save_to_go(self):
        configs = {"x": {"name": "broken"}, "y": {"name": "ok", "saveTo": "global"}}
        self.global_prefs.set(unittests.CONFIGS_PREF, configs)
        self.assertEqual([cid for cid, _c in unittests.get_configs(self.sources)], ["y"])
        self.assertEqual(list(self.global_prefs.get(unittests.CONFIGS_PREF)), ["y"])

    def test_command_line(self):
        prefs = PrefSet()
        prefs.set("python3DefaultInterpreter", "/opt/py3")
        exe, argv = unittests.command_line({"handler": "pytest3", "command": "ignored"}, prefs)
        self.assertEqual(exe, "/opt/py3")
        self.assertEqual(argv[:2], ["-m", "pytest"])
        exe, argv = unittests.command_line({"handler": "custom", "command": "mytool --tap 'a b'"}, prefs,
                                           interpolate=lambda c: c.replace("mytool", "tool2"))
        self.assertEqual((exe, argv), ("tool2", ["--tap", "a b"]))
        with self.assertRaises(unittests.TestRunError):
            unittests.command_line({"handler": "nope"}, prefs)
        with self.assertRaises(unittests.TestRunError):
            unittests.command_line({"handler": "custom", "command": ""}, prefs)

    def test_working_directory(self):
        config = {"path": "/home/u/proj/tests"}
        self.assertEqual(unittests.working_directory(config, "/home/u/proj"), "/home/u/proj")
        self.assertEqual(unittests.working_directory(config, "/other", "/home/u"), "/home/u")
        self.assertEqual(unittests.working_directory(config), "/home/u/proj/tests")

    def test_handler_for_language(self):
        self.assertEqual(unittests.handler_for_language("Python3"), "pytest3")
        self.assertEqual(unittests.handler_for_language("Perl"), "prove")
        self.assertEqual(unittests.handler_for_language("Klingon"), "")


def wait_for(condition, timeout=30.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.01)
    return condition()


SAMPLE_TESTS = textwrap.dedent("""\
    def test_good():
        assert True

    def test_bad():
        assert 1 == 2
""")


class RunTestCase(unittest.TestCase):
    def setUp(self):
        try:
            import pytest  # noqa: F401
        except ImportError:
            self.skipTest("no pytest")
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        with open(os.path.join(self.dir, "test_sample.py"), "w") as f:
            f.write(SAMPLE_TESTS)
        self.prefs = PrefSet()
        self.prefs.set("python3DefaultInterpreter", sys.executable)
        self.prefs.set(unittests.THROTTLE_TIME_PREF, 10)

    def test_run(self):
        config = {"name": "t", "path": self.dir, "handler": "pytest3", "saveTo": "global"}
        run = unittests.TestRun(config, self.prefs)
        run.argv += ["-p", "no:cacheprovider"]
        results, stdout = {}, []
        run.results.connect(results.update)
        run.stdout.connect(stdout.append)
        run.start()
        self.assertTrue(wait_for(lambda: run.done))
        entries = by_summary(results)
        self.assertEqual(entries["test good"]["result"], "ok")
        self.assertEqual(entries["test bad"]["result"], "not ok")
        self.assertIn("test_bad", "".join(stdout))

    def test_missing_executable(self):
        config = {"name": "t", "path": self.dir, "handler": "custom", "command": "no-such-tool-xyz",
                  "saveTo": "global"}
        run = unittests.TestRun(config, self.prefs)
        messages = []
        run.failed.connect(messages.append)
        run.start()
        self.assertTrue(wait_for(lambda: run.done))
        self.assertIn('"no-such-tool-xyz" could not be found', messages[0])

    def test_stop(self):
        config = {"name": "t", "path": self.dir, "handler": "custom",
                  "command": f"{sys.executable} -c \"import time; time.sleep(30)\"", "saveTo": "global"}
        run = unittests.TestRun(config, self.prefs)
        run.start()
        wait_for(lambda: run.is_running(), 5)
        run.stop()
        self.assertTrue(run.done)
        self.assertFalse(run.is_running())

    def test_install_offer(self):
        config = {"name": "t", "path": self.dir, "handler": "rspec", "saveTo": "global"}
        run = unittests.TestRun(config, self.prefs)
        run._stderr_seen = "cannot load such file -- rspec_tap/formatter (LoadError)"
        self.assertEqual(run.missing_requirement(), ("gem", "rspec_tap", ["gem", "install", "rspec_tap"]))


class MainWindowTestCase(unittest.TestCase):
    def setUp(self):
        try:
            import pytest  # noqa: F401
        except ImportError:
            self.skipTest("no pytest")
        from qtedit.main_window import MainWindow
        from qtedit.prefs import get_global_prefs
        self.prefs = get_global_prefs()
        names = ("python3DefaultInterpreter", unittests.CONFIGS_PREF, unittests.RUN_ON_SAVE_PREF,
                 unittests.LAST_CONFIG_PREF, unittests.SHOW_DETAILS_PREF)
        self._saved = {name: self.prefs.get(name) for name in names}
        self.addCleanup(self._restore)
        self.prefs.set("python3DefaultInterpreter", sys.executable)
        self.prefs.set(unittests.RUN_ON_SAVE_PREF, False)
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.test_file = os.path.join(self.dir, "test_sample.py")
        with open(self.test_file, "w") as f:
            f.write(SAMPLE_TESTS)
        sources = unittests.config_sources(self.prefs)
        unittests.save_config(sources, "cfg1", {"name": "Sample", "path": self.dir, "handler": "pytest3",
                                                "saveTo": "global"})
        self.window = MainWindow(restore=False)
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.close_without_asking)
        self.panel = self.window._unittest_panel
        self.addCleanup(self.panel.stop)
        self.commands = self.window._komodo_commands()

    def _restore(self):
        for name, value in self._saved.items():
            self.prefs.set(name, value)

    def run_tests(self, panel=None):
        panel = panel or self.panel
        panel.reload_configs("cfg1")
        self.assertEqual(panel.config_id(), "cfg1")
        self.assertTrue(panel.start())
        self.assertTrue(panel.stop_button.isVisibleTo(panel))
        self.assertTrue(wait_for(lambda: not panel.running))
        return panel

    def items(self, panel=None):
        panel = panel or self.panel
        found = {}
        tree = panel.results_tree
        for i in range(tree.topLevelItemCount()):
            top = tree.topLevelItem(i)
            found[top.text(0)] = top
            for j in range(top.childCount()):
                found[top.child(j).text(0)] = top.child(j)
        return found

    def test_pane_and_toolbar(self):
        from qtedit import toolbar
        self.assertIs(self.window.pane_with("unittest-widget"), self.window.bottom_pane)
        group = next(g for g in toolbar.LEFT if g.id == "toolsToolbarGroup")
        self.assertEqual(group.buttons[0].id, "unittest")
        self.assertIn("unittest", self.window._toolbar.buttons)
        labels = [self.panel.config_menu.itemText(i) for i in range(self.panel.config_menu.count())]
        self.assertIn("Sample - Global", labels)

    def test_run_filter_and_details(self):
        self.run_tests()
        self.assertEqual(self.panel.counter, {"total": 2, "success": 1, "failed": 1, "errors": 0})
        self.assertIn("1", self.panel.summary.text())
        items = self.items()
        self.assertIn("test good", items)
        self.assertIn("test bad", items)
        group = next(item for item in items.values() if item.childCount())
        self.assertIn("test_sample.py", group.text(0))
        self.assertIn("test_bad", self.panel.output.toPlainText())
        # Filters: the failed ones, then a search.
        failed_filter = next(self.panel.filter_list.item(i) for i in range(self.panel.filter_list.count())
                             if self.panel.filter_list.item(i).text() == "Status: Failed")
        self.panel.filter_list.item(0).setSelected(False)
        failed_filter.setSelected(True)
        self.assertTrue(items["test good"].isHidden())
        self.assertFalse(items["test bad"].isHidden())
        failed_filter.setSelected(False)
        self.panel.filter_list.item(0).setSelected(True)
        self.panel.search.setText("good")
        self.assertFalse(items["test good"].isHidden())
        self.assertTrue(items["test bad"].isHidden())
        self.panel.search.clear()
        # The failed test's details replace the filters.
        items["test bad"].setSelected(True)
        self.assertEqual(self.panel.side.currentIndex(), 1)
        self.assertGreater(self.panel.details_form.rowCount(), 0)

    def test_go_to_test(self):
        self.run_tests()
        items = self.items()
        items["test good"].setSelected(True)
        self.assertTrue(self.panel.go_to())
        editor = self.window._editor()
        self.assertEqual(os.path.realpath(editor.filepath), os.path.realpath(self.test_file))
        self.assertEqual(editor.lineFromPosition(editor.currentPos()), 0)
        self.panel.results_tree.clearSelection()
        items["test bad"].setSelected(True)
        self.assertTrue(self.panel.go_to())
        self.assertEqual(editor.lineFromPosition(editor.currentPos()), 4)  # the failing assert

    def test_run_on_save(self):
        self.panel.reload_configs("cfg1")
        self.panel.run_on_save.setChecked(True)
        self.assertTrue(self.prefs.get(unittests.RUN_ON_SAVE_PREF))
        other = os.path.join(tempfile.gettempdir(), "not-under-the-tests.py")
        self.panel.on_file_saved(other)
        self.assertFalse(self.panel.running)
        self.window.open_file(self.test_file)
        editor = self.window._editor()
        editor.insertText(editor.length(), "\n")
        self.commands["cmd_save"].run()
        self.assertTrue(self.panel.running)
        self.assertTrue(wait_for(lambda: not self.panel.running))
        self.assertEqual(self.panel.counter["total"], 2)

    def test_dialog_command(self):
        self.commands["cmd_openUnittestDialog"].run()
        dialog = self.window._unittest_dialog
        self.assertIsNotNone(dialog)
        self.assertTrue(dialog.isVisible())
        self.assertTrue(dialog.isWindow())
        self.commands["cmd_openUnittestDialog"].run()
        self.assertIs(self.window._unittest_dialog, dialog)
        self.assertIn(dialog.panel, self.window.unittest_panels())
        self.run_tests(dialog.panel)
        self.assertEqual(dialog.panel.counter["failed"], 1)
        self.assertEqual(self.panel.counter["total"], 0)

    def test_stop_on_close(self):
        sources = unittests.config_sources(self.prefs)
        unittests.save_config(sources, "slow", {
            "name": "Slow", "path": self.dir, "handler": "custom", "saveTo": "global",
            "command": f"{sys.executable} -c \"import time; time.sleep(30)\""})
        self.panel.reload_configs("slow")
        self.assertTrue(self.panel.start())
        wait_for(lambda: self.panel.run.is_running(), 5)
        self.window.close_without_asking()
        self.assertFalse(self.panel.run.is_running())


if __name__ == "__main__":
    unittest.main()

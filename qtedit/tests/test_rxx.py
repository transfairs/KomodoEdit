"""The Rx Toolkit (Komodo IDE's rxx): its evaluators in each language, the
requests and responses, and the window."""
import json
import os
import shutil
import subprocess
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QMenu  # noqa: E402

from qtedit import rxx  # noqa: E402

_app = QApplication.instance() or QApplication([])

SAMPLE = rxx.SAMPLE_SEARCH_TEXT["*"]


def wait(condition, timeout=10):
    deadline = time.monotonic() + timeout
    while not condition() and time.monotonic() < deadline:
        _app.processEvents()
        time.sleep(0.01)
    return condition()


class Prefs(dict):
    def set(self, name, value):
        self[name] = value


def evaluate(language, mode, pattern, text, replacement="", options=None, delimiters=None):
    """One evaluator run, synchronously."""
    try:
        argv = rxx.command(language, Prefs())
    except rxx.NotInstalled:
        raise unittest.SkipTest(f"no {language} interpreter")
    payload = rxx.request(language, mode, pattern, options or {}, text, replacement,
                          delimiters or rxx.FACTORY_DELIMITERS.get(language))
    done = subprocess.run(argv, input=payload, capture_output=True, timeout=30)
    return rxx.parse_response(language, done.stdout, done.stderr, text)


def spans(response):
    return [tuple(groups[0]["span"]) for groups in response["result"]]


class EvaluatorMixin:
    language = None
    group_pattern = "(.+?):(\\d+):(.*)"
    replacement = "file:\\1, line:\\2"
    bad_pattern = "("

    def run_mode(self, mode, pattern=None, text=SAMPLE, replacement=None, options=None):
        return evaluate(self.language, mode, pattern or self.group_pattern, text,
                        self.replacement if replacement is None else replacement, options)

    def test_match(self):
        response = self.run_mode("match")
        self.assertEqual(response["status"], "ok")
        self.assertEqual(response["operation"], "match")
        self.assertEqual(len(response["result"]), 1)
        groups = response["result"][0]
        self.assertEqual(groups[0]["span"], [0, 21])
        self.assertEqual(groups[0]["value"], "foo.pl:25:use strict;")
        self.assertEqual(groups[1]["value"], "foo.pl")
        self.assertEqual(groups[2]["span"], [7, 9])

    def test_match_all(self):
        response = self.run_mode("match-all", pattern="\\d+")
        self.assertEqual(response["status"], "ok")
        self.assertEqual([g[0]["value"] for g in response["result"]], ["25", "42", "234"])

    def test_match_failure(self):
        response = self.run_mode("match", pattern="zzz")
        self.assertEqual(response["status"], "matchFailure")

    def test_match_error(self):
        response = self.run_mode("match", pattern=self.bad_pattern)
        self.assertEqual(response["status"], "matchError")
        self.assertTrue(response["exception"])

    def test_case_option(self):
        self.assertEqual(self.run_mode("match", pattern="USE")["status"], "matchFailure")
        self.assertEqual(self.run_mode("match", pattern="USE", options={"i": True})["status"], "ok")

    def test_split(self):
        response = self.run_mode("split", pattern=":", text="a:b:c")
        self.assertEqual(response["status"], "ok")
        self.assertEqual(response["result"], ["a", "b", "c"])

    def test_replace_all(self):
        text = "a.py:1:x\nb.py:22:y\n"
        response = self.run_mode("replace-all", pattern="(\\w+)\\.py:(\\d+):\\w", text=text)
        self.assertEqual(response["status"], "ok")
        self.assertEqual(response["replacedText"], "file:a, line:1\nfile:b, line:22\n")
        self.assertEqual(response["substitutions"], ["file:a, line:1", "file:b, line:22"])

    def test_replace_once(self):
        text = "a.py:1:x\nb.py:22:y\n"
        response = self.run_mode("replace", pattern="(\\w+)\\.py:(\\d+):\\w", text=text)
        self.assertEqual(response["status"], "ok")
        self.assertEqual(response["replacedText"], "file:a, line:1\nb.py:22:y\n")

    def test_non_ascii_spans_are_characters(self):
        response = self.run_mode("match-all", pattern="b", text="äöü ab äb")
        self.assertEqual(spans(response), [(5, 6), (8, 9)])


@unittest.skipUnless(shutil.which("python3"), "no python3")
class PythonTestCase(EvaluatorMixin, unittest.TestCase):
    language = "python"
    group_pattern = rxx.SAMPLE_REGEX["python"]

    def test_named_groups(self):
        response = self.run_mode("match")
        groups = response["result"][0]
        self.assertEqual([g["name"] for g in groups], [None, "file", "line", "code"])
        self.assertEqual(response["lastGroupNames"], ["file", "line", "code"])
        self.assertEqual(response["lastNumGroups"], 3)

    def test_replacement_column(self):
        response = self.run_mode("replace-all", replacement="\\g<file>")
        self.assertEqual(response["result"][0][0]["replacement"], "foo.pl")
        self.assertEqual(response["result"][0][1]["replacement"], "")

    def test_replace_error(self):
        response = self.run_mode("replace", replacement="\\g<nope>")
        self.assertEqual(response["status"], "hybrid")
        self.assertEqual(response["subStatus"], "replaceError")
        self.assertEqual(response["replacedText"], SAMPLE)

    def test_replace_no_match(self):
        response = self.run_mode("replace", pattern="zzz")
        self.assertEqual((response["status"], response["subStatus"]), ("hybrid", "matchFailure"))

    def test_empty_matches_advance(self):
        response = self.run_mode("match-all", pattern="x*", text="ab")
        self.assertEqual(spans(response), [(0, 0), (1, 1), (2, 2)])


@unittest.skipUnless(shutil.which("perl"), "no perl")
class PerlTestCase(EvaluatorMixin, unittest.TestCase):
    language = "perl"
    replacement = "file:$1, line:$2"

    def test_delimiters(self):
        response = evaluate("perl", "match", "a/b", "xa/by", delimiters=("{", "}"))
        self.assertEqual(spans(response), [(1, 4)])
        response = evaluate("perl", "match", "a!b", "xa!by", delimiters=("#", "#"))
        self.assertEqual(spans(response), [(1, 4)])


@unittest.skipUnless(shutil.which("php"), "no php")
class PHPTestCase(EvaluatorMixin, unittest.TestCase):
    language = "php"

    def test_byte_spans_become_characters(self):
        raw = rxx.request("php", "match", "b", {}, "äb", "", ("/", "/"))
        done = subprocess.run(rxx.command("php", Prefs()), input=raw, capture_output=True, timeout=30)
        self.assertEqual(json.loads(done.stdout)["result"][0][0]["span"], [2, 3])
        self.assertEqual(rxx.parse_response("php", done.stdout, done.stderr, "äb")["result"][0][0]["span"],
                         [1, 2])


@unittest.skipUnless(shutil.which("ruby"), "no ruby")
class RubyTestCase(EvaluatorMixin, unittest.TestCase):
    language = "ruby"

    def test_anchors_in_match_all(self):
        response = self.run_mode("match-all", pattern="^\\w", text="ab\ncd")
        self.assertEqual(spans(response), [(0, 1), (3, 4)])

    def test_named_groups(self):
        response = self.run_mode("match", pattern="(?<file>.+?):(?<line>\\d+)")
        self.assertEqual([g["name"] for g in response["result"][0]], [None, "file", "line"])
        self.assertEqual(response["lastGroupNames"], ["file", "line"])


@unittest.skipUnless(shutil.which("tclsh"), "no tclsh")
class TclTestCase(EvaluatorMixin, unittest.TestCase):
    language = "tcl"
    # Tcl's first quantifier sets the greediness of the whole RE.
    group_pattern = "([^:]+):(\\d+):(.*)"

    def test_special_characters(self):
        text = 'say "[hi] {there} $x" \\ @q'
        response = self.run_mode("match-all", pattern='[\\[\\]{}"$@]', text=text)
        self.assertEqual("".join(g[0]["value"] for g in response["result"]), '"[]{}$"@')

    def test_split_is_on_characters(self):
        self.assertEqual(self.run_mode("split", pattern=":;", text="a:b;c")["result"], ["a", "b", "c"])


@unittest.skipUnless(shutil.which("node"), "no node")
class JavaScriptTestCase(EvaluatorMixin, unittest.TestCase):
    language = "javascript"
    replacement = "file:$1, line:$2"

    def test_named_groups_and_exact_spans(self):
        response = self.run_mode("match", pattern="(?<word>a)(a)", text="xaa aa")
        groups = response["result"][0]
        self.assertEqual([g["span"] for g in groups], [[1, 3], [1, 2], [2, 3]])
        self.assertEqual(groups[1]["name"], "word")
        self.assertEqual(response["lastGroupNames"], ["word"])

    def test_substitution_syntax(self):
        response = self.run_mode("replace-all", pattern="(\\d)", text="a1b2", replacement="<$1$$$&>")
        self.assertEqual(response["replacedText"], "a<1$1>b<2$2>")
        self.assertEqual(response["substitutions"], ["<1$1>", "<2$2>"])


class ProtocolTestCase(unittest.TestCase):
    def test_request(self):
        packet = json.loads(rxx.request("python", "replace-all", "a", {"i": True, "l": True, "q": True}, "t", "r"))
        self.assertEqual(packet, {"operation": "replaceAll", "pattern": "a", "options": "il", "text": "t",
                                  "replacement": "r", "regexOptional": True})
        packet = json.loads(rxx.request("perl", "match", "a", {"u": True, "x": True}, "t", "", ("<", ">")))
        self.assertEqual((packet["options"], packet["openDelimiter"], packet["closeDelimiter"]), ("x", "<", ">"))
        self.assertNotIn("openDelimiter", json.loads(rxx.request("python", "match", "a", {}, "t", "", ("<", ">"))))

    def test_tcl_request(self):
        lines = rxx.request("tcl", "split", "ä", {"i": True}, "t").decode().split("\n")
        self.assertEqual(lines[:2], ["split", "i"])
        import base64
        self.assertEqual(base64.b64decode(lines[2]).decode(), "ä")

    def test_parse_response(self):
        self.assertEqual(rxx.parse_response("python", b"", b"Traceback: boom", "")["exception"], "Traceback: boom")
        php = b'Warning: oops\n{"status":"matchFailure"}'
        self.assertEqual(rxx.parse_response("php", php, b"", "")["status"], "matchFailure")
        self.assertEqual(rxx.parse_response("python", b"[1]", b"", "")["status"], "error")

    def test_command(self):
        with mock.patch("qtedit.interpolate._which", return_value=None):
            with self.assertRaises(rxx.NotInstalled):
                rxx.command("ruby", Prefs())
            self.assertFalse(rxx.available("tcl", Prefs()))
            self.assertTrue(rxx.command("python", Prefs())[-1].endswith("rxx_python.py"))
        argv = rxx.command("perl", Prefs(perlDefaultInterpreter="/opt/perl/bin/perl"))
        self.assertEqual(argv[0], "/opt/perl/bin/perl")
        self.assertTrue(os.path.isfile(argv[-1]))

    def test_shortcuts(self):
        python = [e[0] for e in rxx.regex_shortcuts("python") if e]
        ruby = [e[0] for e in rxx.regex_shortcuts("ruby") if e]
        self.assertIn("(?P=name)", python)
        self.assertNotIn("(?P=name)", ruby)
        self.assertNotIn("(?<=...)", ruby)
        self.assertIn("(?>...)", ruby)
        tcl = [e[1] for e in rxx.regex_shortcuts("tcl") if e and e[0] == "\\b"]
        self.assertEqual(tcl, ["match a backspace character (\\u0008)"])

    def test_replacement_shortcuts(self):
        self.assertEqual(rxx.replacement_shortcuts("python", 0, []), [("(no groups in regex)", None)])
        self.assertEqual(rxx.replacement_shortcuts("perl", 2, []), [("group 1: $1", "$1"), ("group 2: $2", "$2")])
        entries = rxx.replacement_shortcuts("python", 1, ["file"])
        self.assertEqual(entries, [("group 1: \\1", "\\1"), None, ("group 'file': \\g<file>", "\\g<file>")])

    def test_insert_shortcut(self):
        self.assertEqual(rxx.insert_shortcut(1, 1, "ab", "\\d"), ("a\\db", 3, 3))
        self.assertEqual(rxx.insert_shortcut(1, 1, "ab", "(...)"), ("a(...)b", 2, 5))
        self.assertEqual(rxx.insert_shortcut(0, 2, "ab", "(...)"), ("(ab)", 0, 4))
        self.assertEqual(rxx.insert_shortcut(2, 0, "ab", "^"), ("^", 1, 0))

    def test_check_delimiter(self):
        self.assertEqual(rxx.check_delimiter("{", True), (None, "}"))
        self.assertEqual(rxx.check_delimiter("#", True), (None, "#"))
        self.assertEqual(rxx.check_delimiter("a", True)[0], "Delimiters should be a punctuation character")
        self.assertEqual(rxx.check_delimiter("(", False)[0],
                         "You can't use a reserved opening delimiter to end a pattern")
        self.assertEqual(rxx.check_delimiter(")", False), (None, None))

    def test_results(self):
        matches = [[{"name": None, "span": [0, 3], "value": "a\tb"},
                    {"name": "x", "span": [0, 1], "value": "a"},
                    {"name": None, "span": [-1, -1], "value": None}]]
        (top, children), = rxx.match_rows(matches)
        self.assertEqual((top.group, top.value), ("Match 0 (Group 0)", "a\\tb"))
        self.assertEqual([c.group for c in children], ["Group 1 (x)"])
        self.assertEqual(rxx.split_spans(["a", "b", "zz"], "a:b"), [(0, 1), (2, 3), None])
        self.assertEqual(rxx.results_label("match", 1), "Match Results (match found)")
        self.assertEqual(rxx.results_label("match-all", 1), "Match Results (1 match found)")
        self.assertEqual(rxx.results_label("replace-all", 2), "Replace Results (2 matches found)")
        self.assertEqual(rxx.results_label("split", 3), "Split Results (3 matches found)")

    def test_menu(self):
        from qtedit import keybindings
        from qtedit.menus import load_menus
        tools = next(m for m in rxx.insert_menu(load_menus()) if m.get("id") == "menu_tools")
        ids = [c.get("id") for c in tools["children"]]
        self.assertEqual(ids.index("menu_toolsRx"), ids.index("menu_watchThread") + 1)
        self.assertEqual(keybindings.describe("cmd_toolsRx"), "Tools: Rx Toolkit")


@unittest.skipUnless(shutil.which("python3"), "no python3")
class EvaluationTestCase(unittest.TestCase):
    def test_runs_and_stops(self):
        argv = rxx.command("python", Prefs())
        results = []
        evaluation = rxx.Evaluation("python", argv, rxx.request("python", "match", "b", {}, "ab"), "ab")
        evaluation.finished.connect(results.append)
        evaluation.start()
        self.assertTrue(wait(lambda: results))
        self.assertEqual(results[0]["result"][0][0]["span"], [1, 2])
        # A catastrophic pattern, stopped: nothing comes.
        stopped = []
        slow = rxx.Evaluation("python", argv, rxx.request("python", "match", "(a+)+$", {}, "a" * 40 + "b"), "")
        slow.finished.connect(stopped.append)
        slow.start()
        wait(lambda: slow.running(), 2)
        slow.stop()
        wait(lambda: False, 0.3)
        self.assertEqual(stopped, [])
        self.assertFalse(slow.running())

    def test_missing_program(self):
        results = []
        evaluation = rxx.Evaluation("python", ["/nonexistent/python"], b"{}", "")
        evaluation.finished.connect(results.append)
        evaluation.start()
        self.assertTrue(wait(lambda: results))
        self.assertEqual(results[0]["status"], "error")


@unittest.skipUnless(shutil.which("python3"), "no python3")
class WindowTestCase(unittest.TestCase):
    def setUp(self):
        from qtedit.rxx import window as rx_window
        self.rx = rx_window
        self.prefs = Prefs()

    def make(self, **args):
        window = self.rx.RxWindow(args, prefs=self.prefs)
        self.addCleanup(lambda: window.isVisible() and window.close())
        self.assertTrue(wait(lambda: not window.busy()))
        return window

    def settle(self, window):
        window.update_results()
        self.assertTrue(wait(lambda: not window.busy()))

    def tree_rows(self, window):
        tree = window.match_tree
        rows = []
        for i in range(tree.topLevelItemCount()):
            item = tree.topLevelItem(i)
            rows.append([item.text(c) for c in range(4)])
            for j in range(item.childCount()):
                rows.append(["  " + item.child(j).text(0)] + [item.child(j).text(c) for c in range(1, 4)])
        return rows

    def indicator_ranges(self, view, indicator=None):
        indicator = self.rx.MATCH_INDICATOR if indicator is None else indicator
        ranges = []
        pos = 0
        end = view.length()
        while pos < end:
            if view.indicatorValueAt(indicator, pos):
                stop = view.indicatorEnd(indicator, pos)
                ranges.append((pos, stop))
                pos = stop
            else:
                nxt = view.indicatorEnd(indicator, pos)
                pos = nxt if nxt > pos else pos + 1
        return ranges

    def test_defaults(self):
        window = self.make()
        self.assertEqual(window.windowTitle(), "Rx Toolkit")
        self.assertEqual(window.mode, "match-all")
        self.assertTrue(window.mode_buttons["match-all"].isChecked())
        self.assertEqual(window.language, "python")
        self.assertEqual(window.regex_view.current_text(), rxx.SAMPLE_REGEX["python"])
        self.assertEqual(window.search_view.current_text(), SAMPLE)
        self.assertFalse(window.replacement_area.isVisibleTo(window))
        self.assertEqual(window.results_label.text(), "Match Results (3 matches found)")
        self.assertEqual(window.results_deck.currentIndex(), self.rx.MATCH_PAGE)
        rows = self.tree_rows(window)
        self.assertEqual(rows[0][:3], ["Match 0 (Group 0)", "0-21", "foo.pl:25:use strict;"])
        self.assertEqual(rows[1][:3], ["  Group 1 (file)", "0-6", "foo.pl"])
        self.assertTrue(window.match_tree.isColumnHidden(3))
        self.assertEqual(self.indicator_ranges(window.search_view), [(0, 21), (22, 61), (62, 106)])

    def test_regex_styles_and_lex_error(self):
        window = self.make(regex="(a)+\\d[x-z]")
        view = window.regex_view
        styles = [view.styleAt(i) for i in range(view.length())]
        self.assertEqual(styles[0], 7)  # operator
        self.assertEqual(styles[3], 3)  # quantifier
        self.assertEqual(styles[5], 5)  # charclass \d
        self.assertIsNone(window.lex_error_text)
        view.setText("(a")
        window.restyle_regex()
        self.assertEqual(window.lex_error_text, "unterminated group")
        self.assertTrue(window.lex_error_message.isVisibleTo(window))
        self.assertEqual(self.indicator_ranges(view, self.rx.ERROR_INDICATOR), [(0, 2)])
        self.settle(window)
        self.assertTrue(window.results_message.text().startswith("There is an error in your regular expression: "))
        self.assertEqual(window._status, "failure")

    def test_typing_updates_after_a_delay(self):
        window = self.make()
        window.regex_view.setText("\\d+")
        self.assertTrue(window._update_timer.isActive())
        self.assertTrue(wait(lambda: window.results_label.text() == "Match Results (3 matches found)"
                             and self.tree_rows(window)[0][2] == "25"))

    def test_empty_and_failing_regex(self):
        window = self.make(regex="")
        self.assertEqual(window.results_message.text(), "The regular expression is empty.")
        window.regex_view.setText("zzz")
        self.settle(window)
        self.assertEqual(window.results_message.text(), "Your regular expression does not match the search text.")
        self.assertEqual(self.indicator_ranges(window.search_view), [])

    def test_modes(self):
        window = self.make(regex="(\\w+)\\.p(l|m)", searchText="foo.pl bar.pm")
        window.set_mode("match")
        self.assertTrue(wait(lambda: not window.busy()))
        self.assertEqual(window.results_label.text(), "Match Results (match found)")
        window.set_mode("split")
        self.assertTrue(wait(lambda: not window.busy()))
        self.assertEqual(window.results_deck.currentIndex(), self.rx.SPLIT_PAGE)
        parts = [window.split_tree.topLevelItem(i).text(0) for i in range(window.split_tree.topLevelItemCount())]
        self.assertEqual(parts, ["", "foo", "l", " ", "bar", "m", ""])
        window.replacement_view.setText("<\\1>")
        window.set_mode("replace-all")
        self.assertTrue(wait(lambda: not window.busy()))
        self.assertTrue(window.replacement_area.isVisibleTo(window))
        self.assertTrue(window.replaced_area.isVisibleTo(window))
        self.assertFalse(window.match_tree.isColumnHidden(3))
        self.assertEqual(window.results_label.text(), "Replace Results (2 matches found)")
        self.assertEqual(window.replaced_view.current_text(), "<foo> <bar>")
        self.assertEqual(self.tree_rows(window)[0][3], "<foo>")
        self.assertEqual(self.indicator_ranges(window.replaced_view), [(0, 5), (6, 11)])
        window.replacement_view.setText("\\g<9>")
        self.settle(window)
        self.assertTrue(window.results_message.text().startswith(
            "There is an error in your replacement template: "))

    def test_collapsed_matches_stay_collapsed(self):
        window = self.make()
        window.match_tree.topLevelItem(1).setExpanded(False)
        self.settle(window)
        self.assertFalse(window.match_tree.topLevelItem(1).isExpanded())
        self.assertTrue(window.match_tree.topLevelItem(0).isExpanded())

    def test_jump_to_result(self):
        window = self.make(searchText="äx äx")
        window.regex_view.setText("x")
        self.settle(window)
        item = window.match_tree.topLevelItem(1)
        window.match_tree.itemActivated.emit(item, 0)
        self.assertEqual(window.search_view.textRange(window.search_view.selectionStart(),
                                                      window.search_view.selectionEnd()), "x")
        self.assertEqual(window.search_view.selectionStart(), len("äx ä".encode()))

    def test_language_and_options(self):
        window = self.make()
        self.assertTrue(window.option_boxes["l"].isVisibleTo(window))
        self.assertFalse(window.delimiters_button.isEnabled())
        window.change_language("javascript")
        self.assertFalse(window.option_boxes["x"].isVisibleTo(window))
        self.assertFalse(window.option_boxes["l"].isVisibleTo(window))
        window.change_language("perl")
        self.assertTrue(window.delimiters_button.isEnabled())
        self.assertEqual(window.current_delimiters(), ("{", "}"))
        window.change_language("klingon")
        self.assertEqual(window.language, "python")
        window.option_boxes["i"].setChecked(True)
        self.assertTrue(window.options["i"])

    def test_language_menu(self):
        window = self.make()
        with mock.patch.object(rxx, "available", side_effect=lambda key, prefs=None: key != "tcl"):
            window.language_menu.aboutToShow.emit()
        actions = {a.objectName(): a for a in window.language_menu.actions()}
        self.assertTrue(actions["Rxx_ChangeLanguage_python"].isChecked())
        self.assertEqual(actions["Rxx_ChangeLanguage_tcl"].text(), "Tcl (not installed)")
        with mock.patch.object(window, "language_not_installed") as not_installed:
            actions["Rxx_ChangeLanguage_tcl"].trigger()
        not_installed.assert_called_once_with("tcl")
        with mock.patch.object(window, "update_results"):
            actions["Rxx_ChangeLanguage_ruby"].trigger()
        self.assertEqual(window.language, "ruby")

    def test_delimiters(self):
        window = self.make(language="php")
        dialog = window.make_delimiters_dialog(["/", "/"])
        dialog.report_problem = lambda problem: None
        dialog.open_edit.textEdited.emit("(")
        self.assertEqual(dialog.close_edit.text(), ")")
        dialog.open_edit.textEdited.emit("a")
        self.assertEqual(dialog.problems, ["Delimiters should be a punctuation character"])
        dialog.reset()
        self.assertEqual(dialog.delimiters(), ("/", "/"))
        dialog.deleteLater()

        class Fake:
            def exec(self):
                return QDialog.DialogCode.Accepted

            def delimiters(self):
                return ("#", "#")
        with mock.patch.object(window, "make_delimiters_dialog", return_value=Fake()):
            window.launch_delimiter_picker()
        self.assertEqual(window.current_delimiters(), ("#", "#"))
        self.assertTrue(window._update_timer.isActive())

    def test_shortcut_menus(self):
        window = self.make(regex="ab")
        window.regex_view.setSel(0, 2)
        window.regex_shortcuts_menu.aboutToShow.emit()
        group = next(a for a in window.regex_shortcuts_menu.actions() if a.text() == "(...) : group")
        group.trigger()
        self.assertEqual(window.regex_view.current_text(), "(ab)")
        window.regex_view.setText(rxx.SAMPLE_REGEX["python"])
        self.settle(window)
        window.replacement_shortcuts_menu.aboutToShow.emit()
        labels = [a.text() for a in window.replacement_shortcuts_menu.actions() if not a.isSeparator()]
        self.assertEqual(labels, ["group 1: \\1", "group 2: \\2", "group 3: \\3", "group 'file': \\g<file>",
                                  "group 'line': \\g<line>", "group 'code': \\g<code>"])

    def test_help_menu(self):
        window = self.make()
        labels = [a.text() for a in window.help_menu.actions() if not a.isSeparator()]
        self.assertEqual(labels[0], "Rx Toolkit Help")
        self.assertEqual(labels[-1], "Load Sample Regex and Search Text")
        window.regex_view.setText("x")
        window.help_menu.actions()[-1].trigger()
        self.assertEqual(window.regex_view.current_text(), rxx.SAMPLE_REGEX["python"])

    def test_open_search_text(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
            f.write("one\r\ntwo 22\r\n")
        self.addCleanup(os.unlink, f.name)
        window = self.make(regex="\\d+")
        with mock.patch.object(window, "browse_for_file", return_value=f.name):
            window.open_search_text()
        self.assertEqual(window.search_view.current_text(), "one\ntwo 22\n")
        self.assertTrue(wait(lambda: not window.busy()))
        self.assertEqual(window.results_label.text(), "Match Results (1 match found)")

    def test_stop(self):
        window = self.make(regex="", searchText="a" * 40 + "b")
        window.regex_view.setText("(a+)+$")
        window.update_results()
        window._show_in_progress()
        self.assertTrue(window.stop_button.isEnabled())
        self.assertEqual(window.results_message.text(), "Pattern-match in progress....")
        window.stop()
        self.assertFalse(window.busy())
        self.assertEqual(window.results_message.text(), "Pattern-match halted.")

    def test_args_and_prefs(self):
        self.prefs.update({rxx.LANGUAGE_PREF: "perl", rxx.MODE_PREF: "split", rxx.REGEX_PREF: "x",
                           rxx.SEARCH_TEXT_PREF: "axb", rxx.modifier_pref("m"): True,
                           rxx.DELIMITERS_PREF: json.dumps({"perl": ["<", ">"]})})
        window = self.make()
        self.assertEqual((window.language, window.mode), ("perl", "split"))
        self.assertTrue(window.option_boxes["m"].isChecked())
        self.assertEqual(window.current_delimiters(), ("<", ">"))
        window.close()
        window = self.make(mode="replace", regex="b", replacement="c", searchText="abc", matchCase=False,
                           flagMultiline=False)
        self.assertEqual(window.mode, "replace")
        self.assertTrue(window.option_boxes["i"].isChecked())
        self.assertFalse(window.option_boxes["m"].isChecked())
        self.assertEqual(window.replaced_view.current_text(), "acc")
        window.close()
        self.assertEqual(self.prefs[rxx.REGEX_PREF], "b")
        self.assertEqual(self.prefs[rxx.MODE_PREF], "replace")
        self.assertTrue(self.prefs[rxx.modifier_pref("i")])
        self.assertEqual(json.loads(self.prefs[rxx.DELIMITERS_PREF])["perl"], ["<", ">"])

    def test_selection(self):
        window = self.rx.RxWindow({}, selection="foo", prefs=self.prefs)
        self.addCleanup(window.close)
        self.assertEqual(window.regex_view.current_text(), "foo")
        window.close()
        window = self.rx.RxWindow({}, selection="a\nb", prefs=self.prefs)
        self.addCleanup(window.close)
        self.assertEqual(window.search_view.current_text(), "a\nb")

    def test_open_once_and_modal(self):
        first = self.rx.open_rx_toolkit(None, prefs=self.prefs)
        self.addCleanup(lambda: self.rx.current_window() and self.rx.current_window().close())
        self.assertIs(self.rx.current_window(), first)
        self.assertIsNone(self.rx.open_rx_toolkit(None, prefs=self.prefs))
        first.close()
        self.assertIsNone(self.rx.current_window())

        def finish():
            window = self.rx.current_window()
            window.regex_view.setText("changed")
            window.close()
        QTimer.singleShot(200, finish)
        result = self.rx.open_rx_toolkit(None, regex="orig", match_case=True, modal=True, prefs=self.prefs)
        self.assertEqual(result["regex"], "changed")
        self.assertTrue(result["matchCase"])

    def test_search_text_for(self):
        from qtedit.editor import CodeEditor
        editor = CodeEditor()
        self.addCleanup(editor.deleteLater)
        editor.setText("".join(f"line {i}\n" for i in range(30)))
        self.assertEqual(self.rx.search_text_for(editor).count("\n"), 30)
        editor.gotoLine(15)
        text = self.rx.search_text_for(editor, line_limit=10)
        self.assertTrue(text.startswith("(10 lines skipped)\nline 10\n"))
        self.assertTrue(text.endswith("line 19\n(11 lines skipped)\n"))  # and the empty last line
        editor.setSel(0, 4)
        self.assertEqual(self.rx.search_text_for(editor), "line")


class FindBarTestCase(unittest.TestCase):
    def test_escape_for_textbox(self):
        from qtedit.find_bar import escape_for_textbox
        self.assertEqual(escape_for_textbox("a\nb\nc"), "a\\nb\\nc")
        self.assertEqual(escape_for_textbox("a\nb", crlf=True), "a\\r\\nb")

    def test_open_in_rx(self):
        from qtedit.editor import CodeEditor
        from qtedit.find_bar import FindFrame
        bar = FindFrame()
        self.addCleanup(bar.deleteLater)
        editor = CodeEditor()
        self.addCleanup(editor.deleteLater)
        editor.setText("one 1\ntwo 2\n")
        bar.set_editor(editor)
        self.assertEqual(bar._open_in_rx_btn.objectName(), "open-in-rx-btn")
        bar._pattern.setText("o")
        with mock.patch("qtedit.rxx.window.open_rx_toolkit",
                        return_value={"regex": "\\d\n", "replacement": "x"}) as opened:
            bar.open_in_rx()
        kwargs = opened.call_args.kwargs
        self.assertEqual((kwargs["mode"], kwargs["regex"], kwargs["replacement"]), ("match-all", "o", None))
        self.assertEqual(kwargs["search_text"], "one 1\ntwo 2\n")
        self.assertTrue(kwargs["modal"])
        self.assertTrue(kwargs["flag_multiline"])
        self.assertEqual(bar._pattern.text(), "\\d\\n")
        self.assertTrue(bar._opt_regex.isChecked())
        bar._opt_repl.setChecked(True)
        bar._repl.setText("y")
        with mock.patch("qtedit.rxx.window.open_rx_toolkit",
                        return_value={"regex": "\\d\n", "replacement": "z"}) as opened:
            bar.open_in_rx()
        self.assertEqual(opened.call_args.kwargs["mode"], "replace-all")
        self.assertEqual(opened.call_args.kwargs["replacement"], "y")
        self.assertEqual(bar._repl.text(), "z")


class MainWindowTestCase(unittest.TestCase):
    def test_menu_toolbar_and_command(self):
        from qtedit.main_window import MainWindow
        window = MainWindow(restore=False)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close_without_asking)
        tools = window.menuBar().findChild(QMenu, "menu_tools")
        data = [a.data() for a in tools.actions()]
        self.assertEqual(data.index("cmd_toolsRx"), data.index("cmd_toolsWatchFile") + 1)
        action = next(a for a in tools.actions() if a.data() == "cmd_toolsRx")
        self.assertEqual(action.text().replace("&", ""), "Rx Toolkit")
        from qtedit import toolbar
        self.assertIsNotNone(toolbar.find_button("buttonRxToolkit"))
        with mock.patch("qtedit.rxx.window.open_rx_toolkit") as opened:
            window._komodo_commands()["cmd_toolsRx"].run()
        opened.assert_called_once_with(window)


if __name__ == "__main__":
    unittest.main()

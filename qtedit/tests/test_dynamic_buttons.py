import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QStatusBar, QWidget  # noqa: E402

from qtedit import lint, preview, side_buttons, toolbar  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402
from qtedit.menus import Command  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])


class DynamicToolbarTestCase(unittest.TestCase):
    def setUp(self):
        self._saved = list(toolbar.DYNAMIC)
        del toolbar.DYNAMIC[:]
        self.ran = []
        self.can_go = True
        self.window = QWidget()
        commands = {"cmd_go": Command(lambda: self.ran.append("cmd_go"), enabled=lambda: self.can_go)}
        self.bar = toolbar.KomodoToolbar(PrefSet(), commands, parent=self.window)
        self.window.show()

    def tearDown(self):
        # Gone for good, or its timer goes on updating the bar from the
        # (global) toolbar rows in later tests.
        self.bar._timer.stop()
        self.window.close()
        self.window.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        del toolbar.DYNAMIC[:]
        toolbar.DYNAMIC.extend(self._saved)

    def side_order(self):
        layout = self.bar._side.layout()
        return [layout.itemAt(i).widget().objectName() for i in range(layout.count())]

    def test_groups_sorted_and_buttons_rebuilt(self):
        self.assertTrue(self.bar._side.isHidden())
        toolbar.register_dynamic(toolbar.DynamicButton("b", "B", command="cmd_go", group="late",
                                                       group_ordinal=200))
        toolbar.register_dynamic(toolbar.DynamicButton("a", "A", command="cmd_go", group="early",
                                                       group_ordinal=100))
        self.assertEqual(self.side_order(), ["dynamic-group-early", "dynamic-group-late"])
        self.assertFalse(self.bar._side.isHidden())
        toolbar.unregister_dynamic("a")
        self.assertEqual(list(self.bar.dynamic_buttons), ["b"])

    def test_command_enabled_decides_visibility(self):
        toolbar.register_dynamic(toolbar.DynamicButton("go", "Go", command="cmd_go"))
        tool = self.bar.dynamic_buttons["go"]
        self.assertFalse(tool.isHidden())
        tool.click()
        self.assertEqual(self.ran, ["cmd_go"])
        self.can_go = False
        self.bar.update_states()
        self.assertTrue(tool.isHidden())
        self.assertTrue(self.bar._side.isHidden())

    def test_add_button_offers_hidden_buttons_initialize(self):
        """Komodo IDE's "Add ..": a submenu per hidden button with
        menuitems_initialize, nothing for shown ones."""
        ran = []
        toolbar.ensure_add_button()
        toolbar.ensure_add_button()
        toolbar.register_dynamic(toolbar.DynamicButton(
            "pkg", "Package", icon="npm", menuitems=lambda w: [], is_enabled=lambda w: False,
            menuitems_initialize=lambda w: [{"label": "Initialize", "command": lambda: ran.append("init")}]))
        toolbar.register_dynamic(toolbar.DynamicButton(
            "shown", "Shown", menuitems=lambda w: [], is_enabled=lambda w: True,
            menuitems_initialize=[{"label": "Never"}]))
        self.assertEqual([b.id for b in toolbar.DYNAMIC].count(toolbar.ADD_BUTTON_ID), 1)
        self.assertEqual(self.side_order()[0], "dynamic-group-add")
        tool = self.bar.dynamic_buttons[toolbar.ADD_BUTTON_ID]
        self.assertFalse(tool.isHidden())
        tool.menu().aboutToShow.emit()
        actions = tool.menu().actions()
        self.assertEqual([a.text() for a in actions], ["Package"])
        sub = actions[0].menu()
        self.assertFalse(actions[0].icon().isNull())
        self.assertEqual([a.text() for a in sub.actions()], ["Initialize"])
        sub.actions()[0].trigger()
        self.assertEqual(ran, ["init"])

    def test_callables_get_the_window_and_set_the_badge(self):
        seen = []
        spec = toolbar.DynamicButton(
            "lint", "Lint", command=lambda w: seen.append(("run", w)),
            is_enabled=lambda w: True, state=lambda w: (3, "warning"),
            menuitems=lambda w: [{"label": "One", "command": lambda: seen.append("one")}, None,
                                 {"label": "Two", "acceltext": "ERROR", "enabled": False}])
        toolbar.register_dynamic(spec)
        tool = self.bar.dynamic_buttons["lint"]
        self.bar.update_states()
        self.assertEqual((tool.counter, tool.state), ("3", "warning"))
        tool.click()
        self.assertEqual(seen, [("run", self.window)])
        menu = tool.menu()
        menu.aboutToShow.emit()
        actions = menu.actions()
        self.assertEqual([a.text() for a in actions], ["One", "", "Two\tERROR"])
        self.assertTrue(actions[1].isSeparator())
        self.assertFalse(actions[2].isEnabled())
        actions[0].trigger()
        self.assertEqual(seen[-1], "one")

    def test_long_menu_labels_are_cropped(self):
        long = "x" * 400
        toolbar.register_dynamic(toolbar.DynamicButton(
            "m", "M", is_enabled=lambda w: True, menuitems=lambda w: [{"label": long}]))
        menu = self.bar.dynamic_buttons["m"].menu()
        menu.aboutToShow.emit()
        action = menu.actions()[0]
        self.assertTrue(action.text().endswith("…"))
        self.assertEqual(action.toolTip(), long)

    def test_a_failing_button_hides(self):
        toolbar.register_dynamic(toolbar.DynamicButton("bad", "Bad", is_enabled=lambda w: 1 / 0))
        self.bar.update_states()
        self.assertTrue(self.bar.dynamic_buttons["bad"].isHidden())

    def test_badge_colors_from_skin(self):
        self.assertNotEqual(toolbar.counter_color("error"), toolbar.counter_color("ok"))


def prefs(**values):
    result = PrefSet()
    for name, value in values.items():
        result.set(name, value)
    return result


class FakeWindow(QWidget):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.status_bar = QStatusBar(self)
        self.previewed = []

    def _editor(self):
        return self.editor

    def _browser_preview(self, browser_type=None):
        self.previewed.append(browser_type)


def result(line, severity=lint.SEV_ERROR, description="bad", line_end=None, column=1):
    return lint.LintResult(description, severity, line, column, line_end)


class SideButtonsTestCase(unittest.TestCase):
    def setUp(self):
        self.editor = CodeEditor()
        self.editor.use_prefs(prefs(editUseLinting=True, lintDelay=100000))
        self.editor.setText("one\ntwo\nthree\nfour\n")
        self.editor.lint = lint.LintBuffer(self.editor)
        self.window = FakeWindow(self.editor)

    def set_results(self, *results):
        self.editor.lint.results = lint.LintResults(results)

    def test_enabled_needs_a_lint_buffer_and_the_pref(self):
        self.assertTrue(side_buttons.lint_enabled(self.window))
        self.editor.prefs.set("editUseLinting", False)
        self.assertFalse(side_buttons.lint_enabled(self.window))
        self.window.editor = None
        self.assertFalse(side_buttons.lint_enabled(self.window))

    def test_state(self):
        self.assertEqual(side_buttons.lint_state(self.window), (0, "ok"))
        self.set_results(result(1, lint.SEV_WARNING), result(2, lint.SEV_INFO))
        self.assertEqual(side_buttons.lint_state(self.window), (1, "warning"))
        self.set_results(result(1, lint.SEV_WARNING), result(3))
        self.assertEqual(side_buttons.lint_state(self.window), (2, "error"))
        self.editor.lint.error = "no linter"
        self.assertEqual(side_buttons.lint_state(self.window), ("?", "error"))

    def test_menu_lists_results_and_jumps(self):
        self.set_results(result(2, lint.SEV_WARNING, "w", line_end=3, column=2))
        items = side_buttons.lint_menuitems(self.window, PrefSet())
        self.assertEqual([i and i["label"] for i in items],
                         ["Check Syntax Now", "Jump to Next Result", "Clear Results", None, "2-3:w"])
        self.assertEqual(items[4]["acceltext"], "WARNING")
        items[4]["command"]()
        self.assertEqual(self.editor.currentPos(), self.editor.positionFromLine(1) + 1)

    def test_menu_is_capped(self):
        self.set_results(*[result(1, description=str(n), column=n + 1) for n in range(3)])
        limit = prefs(**{side_buttons.MAX_LENGTH_PREF: 2})
        labels = [i and i["label"] for i in side_buttons.lint_menuitems(self.window, limit)]
        self.assertEqual(labels[4:], ["1:0", "1:1", "..."])

    def test_check_for_new_reports_the_worst_on_the_line(self):
        self.set_results(result(2, lint.SEV_WARNING, "warn"), result(1, lint.SEV_ERROR, "other"),
                         result(1, lint.SEV_INFO, "info", line_end=2))
        self.editor.gotoPos(self.editor.positionFromLine(1))
        text = side_buttons.check_for_new(self.window, self.editor)
        self.assertEqual(text, "Ln: 2, warn (WARNING)")
        self.assertEqual(self.window.status_bar.currentMessage(), text)
        self.editor.gotoPos(self.editor.positionFromLine(3))
        self.assertIsNone(side_buttons.check_for_new(self.window, self.editor))

    def test_preview_menu(self):
        items = side_buttons.preview_menuitems(self.window, browsers=[("/usr/bin/firefox", "firefox")])
        self.assertEqual([i["label"] for i in items], ["In a Komodo Tab", "/usr/bin/firefox"])
        self.assertEqual(items[1]["tooltip"], "firefox")
        items[0]["command"]()
        items[1]["command"]()
        self.assertEqual(self.window.previewed, [preview.KOMODO, "firefox"])

    def test_register(self):
        saved = list(toolbar.DYNAMIC)
        try:
            side_buttons.register()
            side_buttons.register()
            ids = [b.id for b in toolbar.DYNAMIC]
            self.assertEqual(ids.count(side_buttons.LINT_ID), 1)
            self.assertEqual(ids.count(toolbar.ADD_BUTTON_ID), 1)
            # Komodo IDE's "Add .." first, then Edit's lint button.
            self.assertEqual([g for g, _b in toolbar.dynamic_groups()[:2]], ["add", "default"])
        finally:
            del toolbar.DYNAMIC[:]
            toolbar.DYNAMIC.extend(saved)


if __name__ == "__main__":
    unittest.main()

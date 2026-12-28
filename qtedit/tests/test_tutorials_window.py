"""Komodo IDE's tutorials running: the steps (with a fake window), the
panel, docking and floating in a MainWindow, callouts, validators, the
properties dialog and Help > Tutorials."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import QApplication, QSplitter, QWidget  # noqa: E402

import qtedit.tutorials as tutorials  # noqa: E402
from qtedit.main_window import MainWindow  # noqa: E402
from qtedit.toolbox import model  # noqa: E402
from qtedit.tutorials import data_files, meta, panel as panel_mod, runtime  # noqa: E402

_app = QApplication.instance() or QApplication([])

YAML = """Placement: docked
Callouts:
    known:
        Element: "#thing"
        Message: Look here
        Fail: Show the thing first
Steps:
    - Title: One
      Summary: First *summary*
      Task: Do [it][callback:doIt]
      Tips:
        - tip one
        - tip two
      Validate: needle
      Validate Message: Type the needle
      Success: Well done
    - Title: Two
      Summary: Second
      Validate: !!js/regexp /^ab+c$/m
    - Title: Three
      Summary: Third
      Validate: checkIt
    - Title: Four
      Summary: Last
"""
LOGIC = """(function() {
    this.preStep = function() {}
    this.doIt = function() { ko.commands.doCommand('cmd_new'); ko.uilayout.ensureTabShown('placesViewbox'); };
    this.checkIt = function() { return somethingJs(); };
    this.opaque = function() { var a = 1; };
    this.calloutIt = function() { require("tutorials").logicCallout("known"); };
}).apply(module.exports);
"""


class FakeHost:
    def __init__(self):
        self.text = ""
        self.calls = []
        self.confirm_answer = True
        self.element = None

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.calls.append((name,) + args)
            return None
        return record

    def editor_text(self):
        return self.text

    def confirm(self, text):
        self.calls.append(("confirm", text))
        return self.confirm_answer

    def find_element(self, selector):
        return self.element

    def element_visible(self, element):
        return element == "visible"

    def element_shown(self, element):
        return element in ("visible", "shown")

    def grab_element(self, selector):
        return None

    def icon_image(self, name):
        return None


class FakeView:
    def __init__(self):
        self.pages = []
        self.validation = None
        self.closed = False

    def show_page(self, page):
        self.pages.append(page)

    def show_validation(self, message):
        self.validation = message

    def tutorial_closed(self, tutorial):
        self.closed = True


class RuntimeTestCase(unittest.TestCase):
    def make(self, yaml=YAML, logic=LOGIC):
        self.host, self.view = FakeHost(), FakeView()
        self.tutorial = runtime.Tutorial(meta.parse(yaml, "Test", logic), self.host, self.view)
        self.tutorial.start()
        return self.tutorial

    def page(self):
        return self.view.pages[-1]

    def test_steps_success_validation_and_finish(self):
        t = self.make()
        self.assertEqual((self.page()["number"], self.page()["count"], self.page()["prev"]), (1, 4, False))
        self.assertIn("<em>summary</em>", self.page()["summary"].html.replace("<span style=\" font-style:italic;\">",
                                                                              "<em>").replace("</span>", "</em>"))
        t.next_step()
        self.assertEqual(self.view.validation, "Type the needle")
        self.assertEqual(t.step, 1)
        self.host.text = "a needle here"
        t.next_step()
        self.assertTrue(self.page()["success"])
        self.assertIn("Well done", self.page()["success_html"].html)
        self.assertEqual((self.page()["number"], self.page()["prev"], self.page()["final"]), (1, True, False))
        t.prev_step()
        self.assertFalse(self.page()["success"])
        self.assertEqual(t.step, 1)
        t.next_step()  # valid already: no new check
        self.assertTrue(t.is_success_step)
        t.next_step()
        self.assertEqual(t.step, 2)
        t.next_step()
        self.assertEqual(self.view.validation, runtime.NOT_COMPLETED)
        self.host.text = "x\nabbbc\ny"
        t.next_step()
        self.assertEqual(t.step, 3)
        t.next_step()  # checkIt throws: its error is the failure
        self.assertIn("Error running checkIt: ReferenceError: somethingJs is not defined (line 4)",
                      self.view.validation)
        self.assertEqual(self.host.calls[-1][1], self.view.validation)
        self.host.confirm_answer = False
        t.next_step(force=True)
        self.assertEqual(t.step, 3)
        self.host.confirm_answer = True
        t.next_step(force=True)
        self.assertEqual(t.step, 4)
        self.assertEqual(self.host.calls[-1][0], "confirm")
        self.assertIn("anyway", self.host.calls[-1][1])
        self.assertTrue(self.page()["final"])
        t.prev_step()
        self.assertEqual(t.step, 3)
        t.next_step()
        t.next_step()
        self.assertTrue(t.closed and t.finished and self.view.closed)

    def test_tips(self):
        t = self.make()
        self.assertEqual((self.page()["tips_shown"], self.page()["tips_left"]), (0, 2))
        t.next_tip()
        t.next_tip()
        t.next_tip()
        self.assertEqual((self.page()["tips_shown"], self.page()["tips_left"]), (2, 0))
        html = panel_mod.TutorialPanel.html_for(self.page())
        self.assertIn("tip two", html)
        self.assertNotIn("Give me", html)
        t.tips_shown = 1
        self.assertIn("Give me another Tip!", panel_mod.TutorialPanel.html_for(t.page()))

    def test_callbacks_and_callouts(self):
        t = self.make()
        self.assertTrue(t.logic_callback("doIt"))
        self.assertIn(("run_command", "cmd_new"), self.host.calls)
        self.assertIn(("show_widget", "placesViewbox"), self.host.calls)
        self.assertFalse(t.logic_callback("nope"))
        self.assertIn("nope missing from tutorial logic.", self.host.calls[-1][1])
        self.assertTrue(t.logic_callback("opaque"))  # any JavaScript runs
        self.assertFalse(t.logic_callout("unknown"))
        self.assertEqual(self.host.calls[-1][1], "unknown missing from callouts.")
        self.assertTrue(t.logic_callback("calloutIt"))  # the element isn't there: its Fail
        self.assertEqual(self.host.calls[-1][1], "Show the thing first")
        self.host.element = "visible"
        self.assertTrue(t.logic_callout("known"))
        self.assertEqual(self.host.calls[-1], ("callout", "visible", "Look here"))
        self.make(logic="")
        self.assertFalse(self.tutorial.logic_callback("doIt"))
        self.assertEqual(self.host.calls[-1][1], runtime.NO_LOGIC)

    def test_vetoes_and_hidden_buttons(self):
        t = self.make(logic="this.preClose = function() { return false; }")
        self.assertFalse(t.close())
        self.assertFalse(t.closed)
        t = self.make(yaml="Hide Buttons: true\nSteps:\n  - Title: A\n",
                      logic="this.preStep = function() { return false }")
        self.assertEqual(t.step, 0)  # preStep vetoed the first step too
        t = self.make(yaml="Hide Buttons: true\nSteps:\n  - Title: A\n  - Title: B\n",
                      logic="this.step = function() {}\nthis.go = function() { require('tutorials').nextStep(); }")
        self.assertEqual((self.page()["prev"], self.page()["next"]), (False, False))
        t.logic_callback("go")
        self.assertEqual(t.step, 2)


def wait_for(condition, ms=2000):
    from PySide6.QtCore import QDeadlineTimer, QEventLoop
    deadline = QDeadlineTimer(ms)
    while not condition() and not deadline.hasExpired():
        _app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
    return condition()


class EditorHost(FakeHost):
    """A FakeHost with an editor and prefs, through the macro API."""

    def __init__(self):
        super().__init__()
        from qtedit import macro_api
        from qtedit.editor import CodeEditor
        from qtedit.prefs import PrefSet
        self.editor = CodeEditor()
        self.prefs = PrefSet()
        self._macro = macro_api.MacroHost(run_command=self.run_command, open_uri=self.open_uri,
                                          toolbox_trees=lambda: [], current_editor=lambda: self.editor,
                                          editors=lambda: [self.editor], global_prefs=self.prefs)

    def macro_host(self):
        return self._macro


THREE_STEPS = "Steps:\n  - Title: A\n  - Title: B\n  - Title: C\n"


class JsLogicTestCase(unittest.TestCase):
    """Custom logic with any JavaScript, run in the engine."""

    def make(self, logic, yaml=THREE_STEPS, host=None):
        self.host, self.view = host or FakeHost(), FakeView()
        self.tutorial = runtime.Tutorial(meta.parse(yaml, "Test", logic), self.host, self.view)
        self.tutorial.start()
        return self.tutorial

    def notes(self):
        return [c[1] for c in self.host.calls if c[0] == "notify"]

    def alerts(self):
        return [c[1] for c in self.host.calls if c[0] == "alert"]

    def test_conditions_loops_and_state(self):
        t = self.make("""
            var visits = [], allowed = false;
            this.preStep = function () {
                var active = require("tutorials")._getActive();
                visits.push(active.step);
                return active.step < 2 || allowed;
            };
            this.step = function (n) {
                for (var i = 0; i < n; i++) ko.commands.doCommand("cmd_step" + i);
            };
            this.unlock = function () { allowed = true; };
            this.report = function () {
                var sum = 0;
                [1, 2, 3, 4, 5].forEach(function (x) { if (x % 2) sum += x; });
                alert("sum " + sum + ", visits " + visits.join(",") + ", title " +
                      require("tutorials/tutorials")._getActive().title);
            };
        """)
        self.assertEqual(t.step, 1)
        t.next_step()
        self.assertEqual(t.step, 2)
        t.next_step()  # preStep vetoes until unlocked
        self.assertEqual(t.step, 2)
        self.assertTrue(t.logic_callback("unlock"))
        t.next_step()
        self.assertEqual(t.step, 3)
        commands = [c[1] for c in self.host.calls if c[0] == "run_command"]
        self.assertEqual(commands, ["cmd_step0", "cmd_step0", "cmd_step1", "cmd_step0", "cmd_step1", "cmd_step2"])
        t.logic_callback("report")
        self.assertEqual(self.alerts(), ["sum 9, visits 0,1,2,2, title Test"])

    def test_validators(self):
        yaml = ("Steps:\n  - Title: A\n    Validate: checkWords\n"
                "  - Title: B\n    Validate: notBoolean\n    Validate Message: Nope\n  - Title: C\n")
        t = self.make("""
            this.checkWords = function (value) {
                var words = value.split(/\\s+/).filter(function (w) { return w; });
                if (words.length >= 3) return true;
                return "Type " + (3 - words.length) + " more <b>words</b>";
            };
            this.notBoolean = function () { return 1; };
        """, yaml)
        self.host.text = "one"
        t.next_step()
        self.assertEqual(self.view.validation, "Type 2 more <b>words</b>")
        self.host.text = "one two  three"
        t.next_step()
        self.assertEqual(t.step, 2)
        t.next_step()  # only true passes
        self.assertEqual(self.view.validation, "Nope")
        self.assertEqual(t.step, 2)

    def test_dom_queries(self):
        yaml = "Steps:\n  - Title: A\n    Validate: thingShown\n  - Title: B\n"
        t = self.make("""
            var $ = require("ko/dom");
            var w = require("ko/windows").getMain();
            this.thingShown = function () {
                return $("#thing").visible() || "Show the thing";
            };
            this.hideThing = function () {
                var el = $("#thing");
                if (el.length && el.visible()) {
                    el.attr("hidden", "true");
                    alert("hid " + el.attr("id"));
                }
                $("#middle-toolboxrow", w).attr("kohidden", "false");
                w.require("tutorials").logicCallout({element: "#thing", message: "Here"});
            };
        """, yaml)
        t.next_step()
        self.assertEqual(self.view.validation, "Show the thing")
        self.host.element = "shown"
        self.assertTrue(t.logic_callback("hideThing"))
        self.assertIn(("set_element_attribute", "#thing", "shown", "hidden", "true"), self.host.calls)
        self.assertIn(("element_attribute", "shown", "id"), self.host.calls)
        self.assertEqual(self.alerts(), ["hid null"])  # the fake has no ids
        self.assertIn(("set_element_attribute", "#middle-toolboxrow", "shown", "kohidden", "false"),
                      self.host.calls)
        self.assertEqual(self.notes()[-1], runtime.NOT_VISIBLE)  # the callout's element has no size
        self.host.element = "visible"
        t.logic_callback("hideThing")
        self.assertEqual(self.host.calls[-1], ("callout", "visible", "Here"))
        t.next_step()
        self.assertEqual(t.step, 2)

    def test_editor_and_prefs_through_ko(self):
        host = EditorHost()
        self.addCleanup(host.editor.deleteLater)
        yaml = "Steps:\n  - Title: A\n    Validate: hasNeedle\n  - Title: B\n"
        t = self.make("""
            this.hasNeedle = function () {
                var view = ko.views.manager.currentView;
                if (!view) return "Open a file";
                var scimoz = view.scimoz;
                if (scimoz.text.indexOf("needle") >= 0) {
                    var line = scimoz.lineFromPosition(scimoz.text.indexOf("needle"));
                    ko.prefs.setString("tutorialNeedleLine", String(line));
                    return true;
                }
                return "No needle in " + scimoz.lineCount + " lines of " + require("ko/views").current().language;
            };
        """, yaml, host)
        host.editor.setText("a\nb\n")
        t.next_step()
        self.assertEqual(self.view.validation, "No needle in 3 lines of Text")
        host.editor.setText("a\nb needle\n")
        t.next_step()
        self.assertEqual(t.step, 2)
        self.assertEqual(host.prefs.get("tutorialNeedleLine"), "1")

    def test_errors_are_reported(self):
        t = self.make("""var a = 1;
            this.broken = function () {
                var x = null;
                return x.y;
            };
            this.noModule = function () {
                require("no/such/module");
            };
            this.preClose = function () { throw new Error("preClose failed"); };
            this.later = function () {
                setTimeout(function () {
                    undefinedFunction();
                }, 10);
            };
        """)
        self.assertFalse(t.logic_callback("broken"))
        self.assertRegex(self.notes()[-1], r"^Error running broken: TypeError: .* \(line 4\)$")
        self.assertFalse(t.logic_callback("noModule"))
        self.assertEqual(self.notes()[-1], "Error running noModule: Error: qtedit has no module no/such/module "
                                           "(line 7)")
        self.assertTrue(t.logic_callback("later"))
        self.assertTrue(wait_for(lambda: any("undefinedFunction" in n for n in self.notes())))
        self.assertEqual(self.notes()[-1], "Error in the tutorial logic: ReferenceError: undefinedFunction is not "
                                           "defined (line 12)")
        self.assertTrue(t.close())  # a preClose that threw doesn't veto
        self.assertIn("Error running preClose: Error: preClose failed (line 9)", self.notes())

    def test_broken_logic(self):
        self.make("this.a = function () {\n  return (;\n};")
        self.assertIn(runtime.LOGIC_FAILED.format(title="Test"), self.notes()[0])
        self.assertIn("SyntaxError", self.notes()[0])
        self.assertIn("(line 2)", self.notes()[0])
        self.assertFalse(self.tutorial.logic_callback("a"))
        self.assertEqual(self.notes()[-1], runtime.NO_LOGIC)
        self.make("var x = 1;\nthrow new Error('at load');")
        self.assertTrue(self.notes()[0].endswith("Error: at load (line 2)"))
        self.assertEqual(self.tutorial.step, 1)  # the tutorial runs without logic

    def test_module_exports_replaced_and_dialogs(self):
        t = self.make("""
            var tut = require("tutorials");
            module.exports = {
                ask: function () {
                    if (require("ko/dialogs").confirm("Go on?")) tut.nextStep();
                    else window.alert("staying");
                },
                back: function () { tut.prevStep(); },
                done: function () { require("notify/notify").send("bye", "tutorials", {priority: "warning"}); }
            };
        """)
        t.logic_callback("ask")
        self.assertEqual(t.step, 2)
        self.host.confirm_answer = False
        t.logic_callback("ask")
        self.assertEqual((t.step, self.alerts()), (2, ["staying"]))
        t.logic_callback("back")
        self.assertEqual(t.step, 1)
        t.logic_callback("done")
        self.assertEqual(self.host.calls[-1], ("notify", "bye"))


class PanelTestCase(unittest.TestCase):
    def test_panel_and_wide_layout(self):
        host, view = FakeHost(), FakeView()
        t = runtime.Tutorial(meta.parse(YAML, "Test", LOGIC), host, view)
        t.start()
        panel = panel_mod.TutorialPanel()
        self.addCleanup(panel.deleteLater)
        panel.show_page(view.pages[-1])
        self.assertEqual((panel.counter.text(), panel.next_button.text()), ("1 / 4", "Next"))
        self.assertTrue(panel.prev_button.isHidden())
        self.assertIn("Give me a Tip!", panel.page_html())
        wide = panel_mod.TutorialPanel.html_for(view.pages[-1], wide=True)
        self.assertIn("<table", wide)
        self.assertNotIn("<table", panel_mod.TutorialPanel.html_for(view.pages[-1]))
        links = []
        panel.link_activated.connect(links.append)
        from PySide6.QtCore import QUrl
        panel.content.anchorClicked.emit(QUrl("tutorial-callback:doIt"))
        self.assertEqual(links, ["tutorial-callback:doIt"])
        panel.show_validation("Oops")
        self.assertFalse(panel.validation.isHidden())
        panel.show_validation(None)
        self.assertTrue(panel.validation.isHidden())

    def test_floating_geometry(self):
        from PySide6.QtCore import QRect
        anchor = QRect(100, 50, 1000, 800)
        self.assertEqual(panel_mod.floating_geometry(anchor, "vertical"), QRect(780, 70, 300, 760))
        self.assertEqual(panel_mod.floating_geometry(anchor, "horizontal"), QRect(120, 530, 960, 300))
        self.assertEqual(panel_mod.floating_geometry(anchor, "vertical", position="start", width=200),
                         QRect(120, 70, 200, 760))


class WindowTestCase(unittest.TestCase):
    def setUp(self):
        self.window = MainWindow(restore=False)
        self.addCleanup(self.window.close_without_asking)
        self.window.resize(1400, 900)
        self.window.show()
        _app.processEvents()
        self.controller = tutorials.controller(self.window)
        self.host = self.controller.host

    def item(self, name="Getting_Started.ktf"):
        return model._parse_item(os.path.join(data_files.TUTORIALS_DIR, name))

    def splitter_names(self):
        hbox = self.window.findChild(QSplitter, "komodo-hbox")
        bottom = self.window.findChild(QSplitter, "bottom_splitter")
        return ([hbox.widget(i).objectName() for i in range(hbox.count())],
                [bottom.widget(i).objectName() for i in range(bottom.count())])

    def test_getting_started_docked_and_moved(self):
        original = self.splitter_names()
        # Hidden, as at a first start (an earlier test may have shown them).
        if self.host.toolbars_visible():
            self.host.run_command("cmd_toggleToolbars")
        self.assertFalse(self.host.toolbars_visible())
        tutorial = tutorials.start_item(self.window, self.item())
        _app.processEvents()
        panel = self.controller.panel
        self.assertEqual(panel.parentWidget().objectName(), "tutorialSplitter")
        hbox, _bottom = self.splitter_names()
        self.assertEqual(hbox, ["workspace_left_area", "tutorialSplitter", "workspace_right_area"])
        self.assertEqual(panel.width(), panel_mod.DOCKED_WIDTH)
        self.assertEqual(panel.counter.text(), "1 / 12")
        # The toolbars start hidden in qtedit: the first step says so.
        panel.next_button.click()
        self.assertIn("enable the Komodo toolbars", tutorial.validation)
        self.assertFalse(panel.validation.isHidden())
        panel.validation_message.linkActivated.emit("tutorial-callback:enableToolbars")
        _app.processEvents()
        self.assertTrue(self.host.toolbars_visible())
        panel.next_button.click()
        self.assertEqual((tutorial.step, panel.counter.text()), (2, "2 / 12"))
        self.assertTrue(panel.validation.isHidden())
        self.assertIn("tutorial-element:", panel.page_html())  # the toolbar's picture
        panel.orientation_button.click()
        _app.processEvents()
        self.assertEqual(self.splitter_names()[1], ["tutorialSplitter", "workspace_bottom_area"])
        self.assertEqual(self.splitter_names()[0][1], "bottom_splitter")
        self.assertEqual(panel.orientation_button.property("tutorialIcon"), "layout-right")
        panel.dock_button.click()
        _app.processEvents()
        self.assertIsNotNone(self.controller.floating)
        self.assertEqual(self.splitter_names(), original)
        self.assertEqual(self.controller.floating.height(), panel_mod.FLOAT_SIZE)
        self.assertEqual(tutorial.step, 2)  # moving keeps the step
        self.assertEqual(panel.dock_button.property("tutorialIcon"), "toggle-down")
        panel.orientation_button.click()
        self.assertEqual(self.controller.floating.width(), panel_mod.FLOAT_SIZE)
        panel.dock_button.click()
        _app.processEvents()
        self.assertIsNone(self.controller.floating)
        self.assertEqual(panel.parentWidget().objectName(), "tutorialSplitter")
        panel.close_button.click()
        _app.processEvents()
        self.assertIsNone(self.controller.tutorial)
        self.assertEqual(self.splitter_names(), original)

    def test_floating_window_close_and_veto(self):
        options = meta.parse("Placement: floating\nSteps:\n  - Title: A\n    Summary: x\n", "Float",
                             "var allowed = false;\nthis.preClose = function() { return allowed; }\n"
                             "this.allow = function() { allowed = undefined; }")
        tutorial = self.controller.start(options)
        _app.processEvents()
        floating = self.controller.floating
        self.assertTrue(floating.isVisible())
        self.assertTrue(floating.property("qteditTutorial"))
        floating.close()  # vetoed by preClose
        self.assertTrue(floating.isVisible())
        self.assertIs(self.controller.tutorial, tutorial)
        self.assertTrue(tutorial.logic_callback("allow"))
        floating.close()
        _app.processEvents()
        self.assertIsNone(self.controller.tutorial)

    def test_second_tutorial_asks(self):
        first = tutorials.start_item(self.window, self.item())
        with mock.patch.object(self.host, "confirm", return_value=False) as confirm:
            self.assertIsNone(tutorials.start_item(self.window, self.item("The_Toolbox.ktf")))
        self.assertIn("close Getting Started and start The Toolbox", confirm.call_args[0][0])
        self.assertIs(self.controller.tutorial, first)
        with mock.patch.object(self.host, "confirm", return_value=True):
            second = tutorials.start_item(self.window, self.item("The_Toolbox.ktf"))
        self.assertTrue(first.closed)
        self.assertIs(self.controller.tutorial, second)
        self.controller.close()

    def test_invalid_tutorial_notifies(self):
        bad = model.ToolboxItem(name="Bad", type=model.TUTORIAL, value="Steps: 3", data={})
        with mock.patch.object(self.host, "notify") as notify:
            self.assertIsNone(tutorials.start_item(self.window, bad))
        self.assertEqual(notify.call_args[0][0], "Tutorial could not start, check your error log for more info")

    def test_callout_overlay(self):
        tutorial = tutorials.start_item(self.window, self.item())
        tutorial.logic_callback("focusPlaces")
        _app.processEvents()
        overlay = self.host._callout
        self.assertIsNotNone(overlay)
        self.assertEqual(overlay.label.text(), "This is the Places widget.")
        places = self.host.find_element("#placesViewbox")
        center = places.mapTo(self.window, QPoint(places.width() // 2, places.height() // 2))
        self.assertFalse(overlay.mask().contains(center))  # the element stays clickable
        self.assertTrue(overlay.mask().contains(QPoint(self.window.width() - 5, self.window.height() - 5)))
        overlay.close_button.click()
        _app.processEvents()
        tutorial.logic_callback("focusToolbox")
        overlay = self.host._callout
        self.assertTrue(overlay.isVisible())
        self.window.resize(1300, 850)  # the window changed: the callout goes
        _app.processEvents()
        _app.processEvents()
        import shiboken6
        self.assertFalse(shiboken6.isValid(overlay) and overlay.isVisible())
        # A callout to a hidden element: the Focus Mode button, hidden here.
        button = self.host.find_element("#sdk_button_toggleLeftPanetoggleFocusMode")
        if button is not None:
            button.hide()
        with mock.patch.object(self.host, "notify") as notify:
            self.assertFalse(tutorial.logic_callout("focusMode"))
        self.assertEqual(notify.call_args[0][0], runtime.NOT_VISIBLE)
        self.controller.close()

    def test_validators(self):
        self.assertFalse(self.host.prefs_open())
        self.window.open_preferences()
        _app.processEvents()
        self.assertTrue(self.host.prefs_open())
        self.window._prefs_dialog.close()
        self.assertFalse(self.host.prefs_open())
        self.assertFalse(self.host.file_open())
        self.assertFalse(self.host.has_project())
        self.assertTrue(self.host.main_window_active())
        self.host.show_widget("toolbox2viewbox")
        _app.processEvents()
        self.assertTrue(self.host.widget_showing("toolbox2viewbox"))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.txt")
            with open(path, "w", encoding="utf-8") as f:
                f.write("hello needle")
            self.window.open_file(path)
            _app.processEvents()
            self.assertTrue(self.host.file_open())
            self.assertIn("needle", self.host.editor_text())
            self.assertIsNotNone(self.host.grab_element("#toolbox2viewbox"))

    def test_logic_in_the_window(self):
        """Custom and bundled logic on the real window: the editor through
        ko.views.manager, widgets through $() and ko.widgets."""
        yaml = "Steps:\n  - Title: A\n    Validate: hasNeedle\n  - Title: B\n"
        logic = """(function () {
            var $ = require("ko/dom");
            this.hasNeedle = function () {
                var view = ko.views.manager.currentView;
                if (!view) return "Open a file";
                var text = view.scimoz.text, count = 0;
                for (var i = text.indexOf("needle"); i >= 0; i = text.indexOf("needle", i + 1)) count++;
                return count >= 2 || "Found " + count + " needles in " + view.koDoc.baseName;
            };
            this.toolbox = function () {
                ko.uilayout.ensureTabShown("toolbox2viewbox", true);
                alert($("#toolbox2viewbox").visible() + " " + ko.widgets.getWidget("toolbox2viewbox").tab.selected +
                      " " + $("#toolbox2viewbox").attr("id") + " " + $("#noSuchThing").length);
            };
        }).apply(module.exports);"""
        tutorial = self.controller.start(meta.parse(yaml, "Needles", logic))
        tutorial.next_step()
        self.assertEqual(tutorial.validation, "Open a file")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "hay.txt")
            with open(path, "w", encoding="utf-8") as f:
                f.write("hay needle hay")
            self.window.open_file(path)
            _app.processEvents()
            tutorial.next_step()
            self.assertEqual(tutorial.validation, "Found 1 needles in hay.txt")
            self.window._editor().setText("needle needle")
            tutorial.next_step()
            self.assertEqual(tutorial.step, 2)
            with mock.patch.object(self.host, "alert") as alert:
                tutorial.logic_callback("toolbox")
            alert.assert_called_once_with("true true toolbox2viewbox 0")
            self.controller.close()
            bundled = tutorials.start_item(self.window, self.item())
            self.assertIs(bundled.logic.call("validateFileOpen", ""), True)
            self.assertIs(bundled.logic.call("validateIsMainWindow", ""), True)
            self.assertEqual(bundled.logic.call("validateHasProject", ""), "Please create a new Project first")
            self.assertEqual(bundled.logic.call("validatePrefsOpen", ""),
                             "You need to open the Preferences window first")
            self.controller.close()
            toolbox = tutorials.start_item(self.window, self.item("The_Toolbox.ktf"))
            self.assertIs(toolbox.logic.call("toolboxIsShowing", ""), True)
            self.controller.close()

    def test_links_and_window_warning(self):
        tutorials.start_item(self.window, self.item())
        with mock.patch.object(self.host, "open_url") as open_url:
            self.controller.link("https://example.com/")
            self.controller.link("")
        open_url.assert_called_once_with("https://example.com/")
        other = QWidget(None)
        self.addCleanup(other.deleteLater)
        with mock.patch.object(panel_mod.QTimer, "singleShot") as later:
            # The warning's timer (500 ms): other timers may fire as well.
            def warnings():
                return [c for c in later.call_args_list if c.args and c.args[0] == 500]
            other.show()
            _app.processEvents()
            self.assertEqual(len(warnings()), 1)
            self.assertFalse(self.controller.tutorial.opts["warnOnWindowOpen"])
            other.hide()
            other.show()  # once per tutorial
            _app.processEvents()
            self.assertEqual(len(warnings()), 1)
        self.assertNotIn("manager.Alternatively", panel_mod.WINDOW_OPEN_WARNING)
        self.controller.close()


class DialogTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_new_tutorial(self):
        from qtedit.toolbox.tutorial_dialog import TutorialPropertiesDialog
        dialog = TutorialPropertiesDialog(folder=self.tmp.name)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.name(), "New Tutorial")
        self.assertIn("First Step", dialog.value())
        self.assertIn("myCallback", dialog.logic())
        dialog.name_edit.setText("")
        self.assertFalse(dialog.buttons.button(dialog.buttons.StandardButton.Ok).isEnabled())
        dialog.name_edit.setText("My Tour")
        self.assertEqual(dialog.windowTitle(), "'My Tour' Properties")
        dialog.steps_editor.setText("A: 'open")
        self.assertFalse(dialog.apply())
        self.assertFalse(dialog.error_box.isHidden())
        dialog.steps_editor.setText("Steps:\n  - Title: Hello\n")
        self.assertTrue(dialog.apply())
        self.assertTrue(dialog.apply())  # saved again, not added again
        self.assertEqual(os.listdir(self.tmp.name), ["My_Tour.komodotool"])
        item = model._parse_item(dialog.path)
        self.assertEqual((item.name, item.type, item.value), ("My Tour", model.TUTORIAL, "Steps:\n  - Title: Hello"))
        self.assertIn("myCallback", item.data["logic"])

    def test_edit_rename_and_cancel(self):
        from qtedit.toolbox.tutorial_dialog import TutorialPropertiesDialog
        root = self.tmp.name
        data_files.import_tutorials(root)
        path = os.path.join(root, "Tutorials", "Version_Control.ktf")
        item = model._parse_item(path)
        dialog = TutorialPropertiesDialog(item)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.name(), "Version Control")
        dialog.logic_editor.setText(item.data["logic"] + "\n// changed\n")
        answers = []
        dialog.reject(ask=lambda: answers.append(1) or "Cancel")
        self.assertEqual(answers, [1])
        dialog.name_edit.setText("VCS Tour")
        self.assertTrue(dialog.save())
        saved = model._parse_item(dialog.path)
        self.assertEqual(saved.name, "VCS Tour")
        self.assertTrue(saved.data["logic"].endswith("// changed\n"))
        self.assertEqual(saved.value, item.value)
        self.assertFalse(os.path.exists(path))

    def test_logic_item(self):
        item = model._parse_item(os.path.join(data_files.TUTORIALS_DIR, "The_Toolbox.ktf"))
        logic = tutorials.logic_item(item)
        self.assertEqual((logic.type, logic.path, logic.language), (model.TUTORIAL_LOGIC, item.path, "JavaScript"))
        self.assertIn("showToolbox", logic.value)

    def test_tree_icon(self):
        from qtedit.toolbox.tree_model import _icon
        self.assertFalse(_icon("tutorial").isNull())


class HelpTestCase(unittest.TestCase):
    def test_menu_node(self):
        nodes = [{"type": "menu", "id": "help_menu", "children": [
            {"type": "menuitem", "id": "menu_helpHelp"}, {"type": "menu", "id": "helpLanguagesMenu"}]}]
        children = tutorials.insert_menu(nodes)[0]["children"]
        self.assertEqual([c["id"] for c in children], ["menu_helpHelp", "helpTutorialsMenu", "helpLanguagesMenu"])
        labels = [c["label"] for c in children[1]["children"]]
        self.assertEqual(labels, ["Perl Tutorial", "PHP Tutorial", "Python Tutorial", "Ruby Tutorial",
                                  "Ruby on Rails Tutorial", "XSLT Tutorial", "Regular Expressions",
                                  "Run Command Tutorial"])

    def test_commands(self):
        window = mock.Mock()
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(tutorials, "samples_dir", return_value=tmp), \
                mock.patch("qtedit.help_menu.open_url") as open_url:
            commands = tutorials.commands(window, prefs={"doc_site": "http://docs.example"})
            commands["cmd_helpPythonTutorial"].run()
            project = os.path.join(tmp, "python_tutorials", "python_tutorial.komodoproject")
            window.open_project_path.assert_called_once_with(project)
            open_url.assert_called_with("http://docs.example/12/tutorial/pythontut.html",
                                        {"doc_site": "http://docs.example"})
            commands["cmd_helpRegexPrimer"].run()
            open_url.assert_called_with("http://docs.example/12/manual/regex-intro.html",
                                        {"doc_site": "http://docs.example"})
            commands["cmd_helpRailsTutorial"].run()
            open_url.assert_called_with("http://docs.example/12/tutorial/rubytut.html",
                                        {"doc_site": "http://docs.example"})
        self.assertEqual(len(commands), 8)
        tutorials.ensure_registered()


if __name__ == "__main__":
    unittest.main()

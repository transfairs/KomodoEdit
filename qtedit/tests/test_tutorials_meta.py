"""Komodo IDE's tutorials without a window: the YAML subset, EJS, the
meta information, the logic's declarative subset, the tutorial tool
files and the bundled tutorials."""
import glob
import json
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit.toolbox import model  # noqa: E402
from qtedit.tutorials import data_files, ejs, logic, markdown, meta, yamlish  # noqa: E402

_app = QApplication.instance() or QApplication([])


class YamlTestCase(unittest.TestCase):
    def test_mappings_sequences_and_scalars(self):
        text = """# a comment
Description: An introduction
Version: 1.0
Count: 3
Flag: true
Nothing:
Callouts:
    panels:
        Element: "#workspace-toolbaritem1"
        Message: Toggle panels, using: the buttons.
    'quoted key': 'it''s'
Steps:
    -
        Title: One
        Tips:
            - first tip
            - "second \\"tip\\""
    - Title: Two
      Validate: some text   # trailing comment
List: [a, 'b c', 3]
Map: {x: 1, y: two}
Placement Options:
  orientation: horizontal
"""
        data = yamlish.load(text)
        self.assertEqual(data["Description"], "An introduction")
        self.assertEqual((data["Version"], data["Count"], data["Flag"], data["Nothing"]), (1.0, 3, True, None))
        self.assertEqual(data["Callouts"]["panels"], {"Element": "#workspace-toolbaritem1",
                                                      "Message": "Toggle panels, using: the buttons."})
        self.assertEqual(data["Callouts"]["quoted key"], "it's")
        self.assertEqual(data["Steps"], [{"Title": "One", "Tips": ["first tip", 'second "tip"']},
                                         {"Title": "Two", "Validate": "some text"}])
        self.assertEqual(data["List"], ["a", "b c", 3])
        self.assertEqual(data["Map"], {"x": 1, "y": "two"})
        self.assertEqual(data["Placement Options"], {"orientation": "horizontal"})

    def test_block_scalars(self):
        text = """A: >
    one
    two

    * item
      more
    ```
    code
        indented
    ```
B: |-
    keep
      this
C: >
    folded
    lines
D: plain
  continued
  lines
"""
        literal = yamlish.load(text, markdown_blocks=True)
        self.assertEqual(literal["A"], "one\ntwo\n\n* item\n  more\n```\ncode\n    indented\n```\n")
        self.assertEqual(literal["B"], "keep\n  this")
        self.assertEqual(literal["D"], "plain continued lines")
        folded = yamlish.load(text)
        self.assertEqual(folded["C"], "folded lines\n")
        self.assertTrue(folded["A"].startswith("one two\n* item\n  more"))

    def test_regexp_tag(self):
        data = yamlish.load("Validate: !!js/regexp /^checks? for this$/i\n")
        self.assertIsInstance(data["Validate"], yamlish.JsRegExp)
        self.assertTrue(data["Validate"].search("Check for THIS"))
        self.assertFalse(data["Validate"].search("nothing"))

    def test_errors(self):
        for text in ("A: b\nc\n", "A:\n\t- tab\n", "A: 'open\n", "- a\nb: c\n", "A: !!python/object x\n",
                     "A: &anchor x\n", "A: [1, 2\n"):
            with self.subTest(text=text), self.assertRaises(yamlish.YamlError):
                yamlish.load(text)
        try:
            yamlish.load("A: 1\n   B: 2\n  C: 3\n")
        except yamlish.YamlError as exc:
            self.assertGreater(exc.line, 0)
        else:
            self.fail("no error")

    def test_whitespace_only_lines_with_tabs_are_empty(self):
        # The Toolbox tutorial and Komodo's template have one.
        data = yamlish.load("A: >\n    text\n\t\t   \nB: x\n", markdown_blocks=True)
        self.assertEqual(data, {"A": "text\n", "B": "x"})


class EjsTestCase(unittest.TestCase):
    TEXT = ('<% if (require("sdk/system").platform == "darwin") { %>Mac<% } else if '
            '(require("sdk/system").platform == "winnt") { %>Win<% } else { %>Other<% } %> '
            '<%= require("sdk/system").platform == "darwin" ? "Cmd" : "Ctrl" %>')

    def test_platforms(self):
        self.assertEqual(ejs.render(self.TEXT, "darwin"), "Mac Cmd")
        self.assertEqual(ejs.render(self.TEXT, "winnt"), "Win Ctrl")
        self.assertEqual(ejs.render(self.TEXT, "linux"), "Other Ctrl")
        self.assertEqual(ejs.platform_name("win32"), "winnt")
        self.assertEqual(ejs.platform_name("linux"), "linux")

    def test_nesting_and_operators(self):
        text = ('<% if (!(require("sdk/system").platform != "linux") && true) { %>'
                '<% if (false || 1 == 1) { %>a<% } %>b<% } else { %>c<% } %>')
        self.assertEqual(ejs.render(text, "linux"), "ab")
        self.assertEqual(ejs.render(text, "darwin"), "c")
        self.assertEqual(ejs.render("x <%- 'a<b' %> <%= 'a<b' %>", "linux"), "x a<b a&lt;b")

    def test_unsupported(self):
        for text in ("<% for (var i = 0; i < 3; i++) { %>x<% } %>", "<% if (true) { %>x", "<% } %>",
                     "<%= window.location %>", "<% if (true) { %>"):
            with self.subTest(text=text), self.assertRaises(ejs.EjsError):
                ejs.render(text, "linux")


class MetaTestCase(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(meta.normalize_meta({"Placement Options": {"Orientation": "x"}, "Hide Buttons": True,
                                              "Files": {"Keep Me": 1}, "Steps": [{"Validate Message": "m"}]}),
                         {"placementOptions": {"orientation": "x"}, "hideButtons": True,
                          "files": {"Keep Me": 1}, "steps": [{"validateMessage": "m"}]})

    def test_defaults_and_tip_alias(self):
        options = meta.parse("Steps:\n  - Title: A\n    Tip: only one\n  - Title: B\n    Tips: [x, y]\n",
                             title="Mine", logic="this.x = function() {}")
        self.assertEqual(options["title"], "Mine")
        self.assertEqual((options["author"], options["version"], options["placement"]),
                         ("anonymous", "0.1", "docked"))
        self.assertEqual(options["placementOptions"], {"orientation": "vertical"})
        self.assertEqual(options["steps"][0]["tips"], ["only one"])
        self.assertEqual(options["steps"][1]["tips"], ["x", "y"])
        self.assertEqual(options["logic"], "this.x = function() {}")
        floating = meta.parse("Placement: floating\nPlacement Options:\n  Orientation: horizontal\nSteps: []\n")
        self.assertEqual((floating["placement"], floating["placementOptions"]["orientation"]),
                         ("floating", "horizontal"))

    def test_invalid(self):
        for text in ("", "just text", "Steps: 3", "Steps:\n  - a\n", "A: 'open"):
            with self.subTest(text=text), self.assertRaises(meta.MetaError):
                meta.parse(text)


LOGIC = """// Sample
(function() {
    var w = require("ko/windows").getMain();
    this.start = function() {}
    this.preClose = function() { return false; }
    /* this.commented = function() { ko.commands.doCommand('cmd_no'); } */
    this.focusPlaces = function()
    {
        ko.uilayout.ensureTabShown('placesViewbox', true);
        setTimeout(function() { w.require("tutorials").logicCallout("placesWidget"); }, 100);
    };
    this.docs = function() { ko.browse.openUrlInDefaultBrowser("http://example.com/a\\"b"); };
    this.many = function() {
        ko.commands.doCommand('cmd_new');
        window.alert("Hi there");
        require("ko/dialogs").alert('Bye');
        ko.uilayout.setToolbarsVisibility(true, 'toolbox_side');
        $("#middle-toolboxrow", w).attr("kohidden", "false");
        require("tutorials").logicCallback("docs");
        ko.open.URI("/tmp/x.txt");
        require("tutorials").nextStep();
    };
    this.opaque = function() { var x = 1; return x + 1; };
}).apply(module.exports);
"""


class LogicTestCase(unittest.TestCase):
    def test_functions_and_actions(self):
        parsed = logic.parse(LOGIC)
        self.assertEqual(sorted(parsed.functions), ["docs", "focusPlaces", "many", "opaque", "preClose", "start"])
        self.assertTrue(parsed.get("start").empty)
        self.assertTrue(parsed.get("preClose").vetoes)
        self.assertEqual(parsed.get("focusPlaces").actions, [("show", "placesViewbox"), ("callout", "placesWidget")])
        self.assertEqual(parsed.get("docs").actions, [("url", 'http://example.com/a"b')])
        self.assertEqual(parsed.get("many").actions, [
            ("command", "cmd_new"), ("alert", "Hi there"), ("alert", "Bye"), ("toolbar", "toolbox_side"),
            ("toolbar", "#middle-toolboxrow"), ("callback", "docs"), ("open", "/tmp/x.txt"), ("nextStep", "")])
        self.assertEqual(parsed.get("opaque").actions, [])
        self.assertFalse(parsed.get("opaque").empty)
        self.assertNotIn("commented", parsed)
        self.assertFalse(logic.parse(""))

    def test_validators(self):
        class Host:
            state = {}

            def __getattr__(self, name):
                return lambda *a: self.state.get(name, False)
        host = Host()
        for name, function in logic.VALIDATORS.items():
            with self.subTest(name=name):
                result = function(host, "")
                self.assertIsInstance(result, str)
        host.state = {"toolbars_visible": True, "prefs_open": True, "main_window_active": True, "has_project": True,
                      "file_open": True, "widget_showing": True, "under_vcs": True}
        for name in ("validateEnableToolbars", "validatePrefsOpen", "validateIsMainWindow", "validateHasProject",
                     "validateFileOpen", "toolboxIsShowing", "validateUnderVcs"):
            self.assertIs(logic.VALIDATORS[name](host, ""), True, name)
        self.assertEqual(logic.VALIDATORS["validatePrefsClosed"](host, ""),
                         "You need to close the Preferences window first")
        self.assertIn("tutorial-callback:enableToolbars", logic.validate_enable_toolbars(Host(), ""))


class MarkdownTestCase(unittest.TestCase):
    def test_links_images_icons_and_ejs(self):
        from PySide6.QtGui import QColor, QPixmap

        def picture(_name):
            pixmap = QPixmap(8, 8)
            pixmap.fill(QColor("red"))
            return pixmap
        text = ('A [places][callback:focusPlaces] and [panels][callout:panels] '
                '<i class="icon icon-bars"></i> <a href="javascript:topWindow.ko.browse.openUrlInDefaultBrowser('
                '\'https://example.com/\')">site</a> '
                '<% if (require("sdk/system").platform == "darwin") { %>mac<% } else { %>pc<% } %>\n\n'
                '![element:#newButton]\n\n![element:#missing]\n\n| A | B |\n|---|---|\n| 1 | 2 |\n')
        rendered = markdown.parse_markdown(text, grab_element=lambda s: picture(s) if s == "#newButton" else None,
                                           icon_image=picture, platform="linux")
        html = rendered.html
        self.assertIn('href="tutorial-callback:focusPlaces"', html)
        self.assertIn('href="tutorial-callout:panels"', html)
        self.assertIn('href="https://example.com/"', html)
        self.assertIn("pc", html)
        self.assertNotIn("mac", html)
        self.assertIn("tutorial-element:1", html)
        self.assertIn("tutorial-icon:bars", html)
        self.assertIn("<table", html)
        self.assertEqual(sorted(rendered.resources), ["tutorial-element:1", "tutorial-icon:bars"])
        self.assertNotIn("<body", html)

    def test_bad_ejs_is_shown_as_is(self):
        html = markdown.parse_markdown("<% while (true) { %>x<% } %>").html
        self.assertIn("while", html)


KTF = """// komodo tool: My Tutorial
// =========================
// is_clean: true
// type: tutorial
// version: 1.1.5
// =========================
Steps:
    - Title: One
=======
kept line

// =========================
// komodo meta: logic
// =========================
(function() {
    this.x = function() {}
}).apply(module.exports);"""


class ToolFileTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    def test_clean_file_with_logic(self):
        data = model.read_clean_data(KTF, "x.ktf")
        self.assertEqual(data["name"], "My Tutorial")
        self.assertEqual(data["type"], "tutorial")
        # A "===" line that starts no sub-section keeps the line after it.
        self.assertEqual(data["value"], "Steps:\n    - Title: One\n=======\nkept line\n")
        self.assertEqual(data["logic"], "(function() {\n    this.x = function() {}\n}).apply(module.exports);")

    def test_scan_edit_and_round_trip(self):
        path = os.path.join(self.root, "My_Tutorial.ktf")
        with open(path, "w", encoding="utf-8") as f:
            f.write(KTF)
        item, = model.scan_toolbox(self.root).items
        self.assertEqual((item.type, item.name), (model.TUTORIAL, "My Tutorial"))
        self.assertIn("this.x", item.data["logic"])
        model.update_item(path, item.name, item.type, "Steps: []\n")
        again = model._parse_item(path)
        self.assertEqual(again.value, "Steps: []\n")
        self.assertEqual(again.data["logic"], item.data["logic"])
        model.update_item(path, item.name, model.TUTORIAL_LOGIC, "this.y = function() {}\n")
        again = model._parse_item(path)
        self.assertEqual((again.value, again.data["logic"]), ("Steps: []\n", "this.y = function() {}\n"))
        # Saving again doesn't grow the value.
        for _ in range(3):
            model.write_tutorial(path, again.name, again.value, again.data["logic"])
            again = model._parse_item(path)
        self.assertEqual((again.value, again.data["logic"]), ("Steps: []\n", "this.y = function() {}\n"))
        with open(path, encoding="utf-8") as f:
            text = f.read()
        separator = "// " + "=" * len("komodo tool: My Tutorial")
        self.assertTrue(text.startswith(f"// komodo tool: My Tutorial\n{separator}\n"
                                        "// is_clean: true\n// type: tutorial\n// version: 1.1.5\n"), text)
        self.assertIn(f"\n{separator}\n// komodo meta: logic\n{separator}\n", text)

    def test_json_tutorial(self):
        data = model._item_data("New Tutorial", model.TUTORIAL, "Steps: []\n", "")
        data["logic"] = ["this.a = function() {}"]
        path = model.write_data(self.root, data)
        item = model._parse_item(path)
        self.assertEqual((item.type, item.value, item.data["logic"]),
                         (model.TUTORIAL, "Steps: []", "this.a = function() {}"))
        model.update_item(path, item.name, model.TUTORIAL, "Steps:\n  - Title: x\n")
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual((saved["value"], saved["logic"]), (["Steps:", "  - Title: x"], ["this.a = function() {}"]))

    def test_import_tutorials_once(self):
        self.assertTrue(data_files.import_tutorials(self.root))
        names = sorted(os.listdir(os.path.join(self.root, "Tutorials")))
        self.assertEqual(names, sorted(os.listdir(data_files.TUTORIALS_DIR)))
        os.remove(os.path.join(self.root, "Tutorials", "Getting_Started.ktf"))
        self.assertFalse(data_files.import_tutorials(self.root))
        self.assertNotIn("Getting_Started.ktf", os.listdir(os.path.join(self.root, "Tutorials")))

    def test_install_sample_project(self):
        project = data_files.install_sample_project(self.root, "python")
        self.assertEqual(project, os.path.join(self.root, "python_tutorials", "python_tutorial.komodoproject"))
        self.assertTrue(os.path.exists(os.path.join(self.root, "python_tutorials", "helloworld.py")))
        self.assertIsNone(data_files.install_sample_project(self.root, "cobol"))
        for name in ("perl", "php", "ruby", "runcmd", "xslt"):
            self.assertTrue(os.path.exists(data_files.install_sample_project(self.root, name)), name)


class BundledTutorialsTestCase(unittest.TestCase):
    """Every bundled tutorial reads, renders and has the logic it
    names."""

    def test_bundled(self):
        paths = sorted(glob.glob(os.path.join(data_files.TUTORIALS_DIR, "*.ktf")))
        self.assertEqual(len(paths), 10)
        for path in paths:
            with self.subTest(path=os.path.basename(path)):
                item = model._parse_item(path)
                self.assertEqual(item.type, model.TUTORIAL)
                options = meta.parse(item.value, item.name, item.data.get("logic"))
                self.assertGreater(len(options["steps"]), 3)
                parsed = logic.parse(options["logic"])
                text = item.value
                self.assertNotIn("12/ ", text)
                for step in options["steps"]:
                    self.assertTrue(step.get("title"))
                    if isinstance(step.get("validate"), str):
                        self.assertIn(step["validate"], parsed)
                        self.assertIn(step["validate"], logic.VALIDATORS)
                    for key in ("summary", "task", "success"):
                        if step.get(key):
                            html = markdown.parse_markdown(step[key], platform="linux").html
                            self.assertNotIn("<%", html)
                            self.assertNotIn("[callback:", html)
                            self.assertNotIn("[callout:", html)
                for name in set(__import__("re").findall(r"\[callback:([\w-]+)\]", text)):
                    self.assertTrue(parsed.get(name) and parsed.get(name).actions, name)
                for name in set(__import__("re").findall(r"\[callout:([\w-]+)\]", text)):
                    self.assertIn(name, options["callouts"], name)

    def test_templates(self):
        options = meta.parse(data_files.read(data_files.META_TEMPLATE), "New Tutorial",
                             data_files.read(data_files.LOGIC_TEMPLATE))
        self.assertEqual([s["title"] for s in options["steps"]], ["First Step", "Second Step"])
        parsed = logic.parse(options["logic"])
        self.assertEqual(parsed.get("myCallback").actions, [("alert", "My callback!")])
        self.assertEqual(sorted(logic.HOOKS), sorted(n for n in parsed.functions if n in logic.HOOKS))


if __name__ == "__main__":
    unittest.main()

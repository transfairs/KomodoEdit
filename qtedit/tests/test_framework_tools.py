"""Komodo IDE's framework toolboxes (Django, Flask, Drupal, WordPress,
Laravel) without a window: every tool reads, imports into a toolbox and
works: each snippet inserts (EJS ones through js_macros.render_ejs), the
PHP debugging userscripts run against the macro shim with fake dialogs,
and the Laravel commands and tutorial are sound. Also the parts of the
shim they brought: EJS, ko.snippets, callbacks into JavaScript,
ko.uriparse, ko.browse, ko.dbg.listener, ko.dialogs.selectFromList,
require("ko/dialogs").open/confirm, require("ko/file") and
ko.filepicker.remoteFileBrowser."""
import os
import re
import shutil
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import dialogs, framework_tools, js_macros, macro_api, macros, snippets, tabstops  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.toolbox import model, operations  # noqa: E402
from qtedit.tutorials import logic, markdown, meta  # noqa: E402

_app = QApplication.instance() or QApplication([])
SCRATCH = "/tmp/claude-1000/s/224960078932/scratchpad"
COUNTS = {"Django": 123, "Flask": 18, "Drupal": 7, "WordPress": 54, "Laravel": 22}
LICENSES = {"Django": ["LICENSE.md"], "Flask": ["LICENSE", "LICENSE (2)"], "Drupal": [],
            "WordPress": ["Snippets/LICENSE.md", "Snippets/LICENSE.txt"], "Laravel": ["Snippets/LICENSE.txt"]}
MACROS = ("Configure Mapped URI", "Debug File", "Generate Debug Config")


def scratch_dir():
    root = SCRATCH if os.path.isdir(os.path.dirname(SCRATCH)) else None
    if root:
        os.makedirs(root, exist_ok=True)
    return tempfile.mkdtemp(dir=root)


def items(name):
    return list(model.iter_items(model.scan_toolbox(framework_tools.tools_dir(name))))


def wait_for(predicate, timeout=5):
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        _app.processEvents()
        time.sleep(0.01)
    return predicate()


class ToolsTestCase(unittest.TestCase):
    def test_every_file_is_a_tool_or_license(self):
        for name, count in COUNTS.items():
            with self.subTest(name):
                root = framework_tools.tools_dir(name)
                found, others = 0, []
                for folder, _dirs, files in os.walk(root):
                    for file_name in files:
                        path = os.path.join(folder, file_name)
                        if file_name.endswith(model.CLEAN_EXTENSION):
                            self.assertIsNotNone(model._parse_item(path), path)
                            found += 1
                        elif file_name != ".folderdata":
                            others.append(os.path.relpath(path, root))
                self.assertEqual(found, count)
                self.assertEqual(len(items(name)), count)
                self.assertEqual(sorted(others), sorted(LICENSES[name]))
                for license_name in others:
                    with open(os.path.join(root, license_name), encoding="utf-8") as f:
                        self.assertIn("Permission is hereby granted, free of charge", f.read())

    def test_types(self):
        kinds = {}
        for name in COUNTS:
            for item in items(name):
                kinds.setdefault((name, item.type), []).append(item.name)
        self.assertEqual(sorted(kinds[("Drupal", "macro")]), list(MACROS))
        self.assertEqual(sorted(kinds[("WordPress", "macro")]), list(MACROS))
        self.assertEqual(sorted(kinds[("Laravel", "macro")]), list(MACROS))
        self.assertEqual(sorted(kinds[("Laravel", "command")]), ["Generate IDE-Helper", "Install IDE-Helper"])
        self.assertEqual(kinds[("Laravel", "tutorial")], ["Setup IDE-Helper"])
        self.assertEqual({k[1] for k in kinds} - {"snippet", "macro", "command", "tutorial"}, set())

    def test_registered_in_komodos_order(self):
        from qtedit import rails
        rails.ensure_registered()
        framework_tools.ensure_registered()
        names = [name for name, _label, _folder in operations.framework_tools()]
        self.assertEqual(names[:6], ["Django", "Flask", "Rails", "Drupal", "WordPress", "Laravel"])
        labels = {name: label for name, label, _folder in operations.framework_tools()}
        for name in COUNTS:
            self.assertEqual(labels[name], f"{name} Tools")

    def test_import_into_a_scratch_toolbox(self):
        framework_tools.ensure_registered()
        tmp = scratch_dir()
        self.addCleanup(shutil.rmtree, tmp, True)
        for name, count in COUNTS.items():
            with self.subTest(name):
                target = operations.import_framework(name, tmp)
                self.assertEqual(target, os.path.join(tmp, name))
                self.assertEqual(len(list(model.iter_items(model.scan_toolbox(target)))), count)
                # Again: merged, not doubled.
                operations.import_framework(name, tmp)
                self.assertEqual(len(list(model.iter_items(model.scan_toolbox(target)))), count)

    def test_no_textmate_syntax_left(self):
        leftovers = re.compile(r"\$\{\d|\$\{[A-Z_]+:|\[\[%tabstop\d+:placeholder \d+\]\]|(?<![\w\]])\$\d\b|\\\$|"
                               r"&amp;|\\\\\\\\|\\`")
        for name in COUNTS:
            for item in items(name):
                if item.type == model.SNIPPET:
                    with self.subTest(item.path):
                        self.assertIsNone(leftovers.search(item.value))
                        self.assertNotIn("komodo tool:", item.value)

    def test_wordpress_snippets_that_komodo_never_loaded(self):
        names = {item.name: item for item in items("WordPress")}
        for name in ("wp_plugin_wrapper", "wp_enqueue_scripts", "nav_menu", "wp_meta_box", "wp_enqueue",
                     "wp_admin_notice", "wp_submenu_page", "wp-config", "wp_plugin_sin", "wp_menu_page",
                     "wp_enqueue_script"):
            with self.subTest(name):
                self.assertIn(name, names)
                self.assertTrue(names[name].path.endswith(".ktf"))
                with open(names[name].path, encoding="utf-8") as f:
                    self.assertTrue(f.read().startswith("// komodo tool: "))
        self.assertEqual(names["nav_menu"].language, "PHP")
        self.assertEqual(names["RDH"].language, "PHP")

    def test_laravel_commands_and_tutorial(self):
        by_name = {item.name: item for item in items("Laravel")}
        for name in ("Install IDE-Helper", "Generate IDE-Helper"):
            self.assertEqual(by_name[name].cwd, "%p")
        self.assertEqual(by_name["Generate IDE-Helper"].value.strip(), "php artisan ide-helper:generate")
        self.assertEqual(by_name["Install IDE-Helper"].value.strip(), "composer require barryvdh/laravel-ide-helper")
        item = by_name["Setup IDE-Helper"]
        options = meta.parse(item.value, item.name, item.data.get("logic"))
        self.assertEqual(len(options["steps"]), 5)
        self.assertEqual(sorted(options["callouts"]), ["placesWidget", "toolboxWidget"])
        parsed = logic.parse(options["logic"])
        self.assertEqual(sorted(n for n in parsed.functions if n in logic.HOOKS), sorted(logic.HOOKS))
        for step in options["steps"]:
            for key in ("summary", "task"):
                if step.get(key):
                    for platform, start_in in (("linux", "%p/sitename"), ("winnt", "%p\\sitename")):
                        html = markdown.parse_markdown(step[key], platform=platform).html
                        self.assertNotIn("<%", html)
                        self.assertNotIn("i%/", html)
                        if "Start in" in step[key]:
                            self.assertIn(start_in, html)
        self.assertNotIn("Description:", item.data.get("logic"))


class ShimTestCase(unittest.TestCase):
    """The macro shim around a CodeEditor, with a host that records."""

    def setUp(self):
        self.editor = CodeEditor()
        self.addCleanup(self.editor.deleteLater)
        self.editor.setText("hello\n")
        self.prefs = PrefSet()
        self.commands = []
        self.messages = []
        self.mapped = []
        self.new_editors = []
        self.host = macro_api.MacroHost(
            run_command=self.run_command, open_uri=lambda uri: None, toolbox_trees=lambda: [],
            current_editor=lambda: self.editor, editors=lambda: [self.editor],
            editor_title=lambda editor: "Untitled-1", global_prefs=self.prefs,
            set_language=lambda editor, name: editor.set_komodo_language(name),
            status_message=lambda message, timeout=0: self.messages.append(message),
            add_mapped_uri=lambda uri, path=None: self.mapped.append((uri, path)) or True)

    def run_command(self, command):
        self.commands.append(command)
        if command == "cmd_new":
            self.editor = CodeEditor()
            self.addCleanup(self.editor.deleteLater)
            self.new_editors.append(self.editor)

    def api(self):
        return macro_api.KomodoAPI(self.host, None, self.editor)

    def run_js(self, code, name="test"):
        return js_macros.run(code, self.api(), name)

    def ejs(self, text):
        return js_macros.render_ejs(text, self.api(), "snippet")


class EjsTestCase(ShimTestCase):
    def test_render(self):
        self.assertEqual(self.ejs("<% /* name */ %>\nline\n"), "line\n")
        # As in Komodo's EJS, the newline after a comment tag goes too.
        self.assertEqual(self.ejs("a <%= 1 + 2 %> b<%# a comment %>\nc"), "a 3 bc")
        self.assertEqual(self.ejs("<% for (var i = 0; i < 3; i++) { %>x<%= i %>\n<% } %>"), "x0\nx1\nx2\n")
        self.assertEqual(self.ejs("<%% literal %>"), "<% literal %>")
        self.assertEqual(self.ejs('say "hi" \\ <%= "\\\\" %>'), 'say "hi" \\ \\')
        self.assertEqual(self.ejs("<%= null %>|<%= undefined %>|"), "||")
        # Komodo's EJS ran the next line into a "//" comment's line.
        self.assertEqual(self.ejs("<% // Flask Snippets  %>\nclass Config(object):\n"), "class Config(object):\n")

    def test_komodo_globals(self):
        self.editor.setText("    x")
        self.editor.gotoPos(4)
        self.assertEqual(self.ejs('[<%= require("ko/editor").getColumnNumber() %>]'), "[4]")
        self.assertEqual(self.ejs("<%= ko.views.manager.currentView.koDoc.language %>"), "Text")

    def test_rejected_and_errors(self):
        with self.assertRaises(snippets.RejectedSnippet) as cm:
            self.ejs('<% throw new ko.snippets.RejectedSnippet("not here") %>x')
        self.assertEqual(str(cm.exception), "not here")
        with self.assertRaises(snippets.EjsError) as cm:
            self.ejs("a\nb <% foo(")
        self.assertEqual(cm.exception.line, 2)
        with self.assertRaises(snippets.EjsError) as cm:
            self.ejs("<% noSuchThing() %>")
        self.assertIn("noSuchThing", str(cm.exception))

    def test_ko_snippets(self):
        self.editor.setText("class A:\n    # c\n\n    x")
        self.editor.gotoPos(self.editor.length())
        self.assertEqual(self.ejs("<%= ko.snippets.inPythonClass() %>"), "true")
        self.editor.setText("def f():\n    x")
        self.editor.gotoPos(self.editor.length())
        self.assertEqual(self.ejs("<%= ko.snippets.inPythonClass() %>"), "false")
        self.editor.setText("x = 3:")
        self.editor.gotoPos(self.editor.length())
        self.assertEqual(self.ejs("<%= ko.snippets.consumeLeadingNumericFactor() %>"), "3")
        self.assertEqual(self.editor.getText(), "x = ")
        self.editor.setText("  <di")
        self.editor.gotoPos(self.editor.length())
        self.assertEqual(self.ejs("<%= ko.snippets.HTML_emitLessThanIfNeeded() %>"), "")
        self.editor.setText("  di")
        self.editor.gotoPos(self.editor.length())
        self.assertEqual(self.ejs("<%= ko.snippets.HTML_emitLessThanIfNeeded() %>"), "<")
        # Explicitly (from the toolbox): nothing but blanks before the caret.
        self.editor.setText("x = ")
        self.editor.gotoPos(self.editor.length())
        self.assertEqual(self.ejs("ok<% ko.snippets.verifyAtRightOfFirstKeyword() %>"), "ok")
        self.editor.setText("puts ")
        self.editor.gotoPos(self.editor.length())
        with self.assertRaises(snippets.RejectedSnippet):
            self.ejs("<% ko.snippets.verifyAtRightOfFirstKeyword() %>")
        # As an abbreviation: the abbreviation's word is still there.
        self.editor.setText("  if")
        self.editor.gotoPos(self.editor.length())
        snippets.invoked_explicitly = False
        try:
            self.assertEqual(self.ejs("<%= ko.snippets.rightOfFirstKeyword() %>"), "true")
        finally:
            snippets.invoked_explicitly = True

    def test_markers_leave_ejs_tags(self):
        rendered = []
        text = snippets.text_from_ejs("<% var a = 1;!@#_currentPos!@#_anchor %>x",
                                      lambda t: rendered.append(t) or t, snippets.Snippet("s", ""),
                                      lambda *a: None)
        self.assertEqual(text, "<% var a = 1; %>!@#_anchor!@#_currentPosx")

    def test_insert_reports_errors(self):
        alerts = []
        snippet = snippets.Snippet("broken", "<% foo( %>", treat_as_ejs=True)
        result = snippets.insert(self.editor, snippet, ejs=self.ejs, alert=lambda m, t=None: alerts.append(m))
        self.assertIsNone(result)
        self.assertIn("In snippet: broken", alerts[0])
        self.assertEqual(self.editor.getText(), "hello\n")
        notes = []
        refused = snippets.insert(self.editor, snippets.Snippet("e", "<% %>x", treat_as_ejs=True),
                                  notify=notes.append)
        self.assertIsNone(refused)
        self.assertIn("not supported", notes[0])


class SnippetsTestCase(ShimTestCase):
    def test_every_snippet_inserts(self):
        for name in COUNTS:
            for item in items(name):
                if item.type != model.SNIPPET:
                    continue
                with self.subTest(item.path):
                    editor = CodeEditor()
                    self.addCleanup(editor.deleteLater)
                    self.editor = editor
                    editor.setText("    ")
                    editor.gotoPos(4)
                    alerts, notes = [], []
                    snippet = snippets.Snippet.from_data(item.name, item.value, item.data)
                    if snippet.treat_as_ejs and "<%" in snippet.value:
                        expanded = self.ejs(snippet.value)
                        self.assertNotIn("<%", expanded)
                    result = snippets.insert(editor, snippet, prefs=editor.prefs, ejs=self.ejs,
                                             alert=lambda m, t=None: alerts.append(m), notify=notes.append)
                    self.assertIsNotNone(result, notes)
                    self.assertEqual(alerts, [])
                    self.assertEqual(notes, [])
                    text = editor.getText()
                    self.assertNotIn("<%", text)
                    self.assertNotIn("[[%", text)
                    self.assertNotIn("!@#_", text)
                    self.assertGreater(len(text.strip()), 0)

    def test_tabstops_parse_cleanly(self):
        for name in COUNTS:
            for item in items(name):
                if item.type == model.SNIPPET:
                    with self.subTest(item.path):
                        text = self.ejs(item.value) if "<%" in item.value else item.value
                        tree = tabstops.parse(text.replace("!@#_currentPos", "").replace("!@#_anchor", ""))
                        self.assertEqual(tree.warnings, [])

    def test_some_expansions(self):
        def expand(framework, name):
            item = next(i for i in items(framework) if i.name == name)
            self.editor = CodeEditor()
            self.addCleanup(self.editor.deleteLater)
            snippet = snippets.Snippet.from_data(item.name, item.value, item.data)
            snippets.insert(self.editor, snippet, prefs=self.editor.prefs, ejs=self.ejs)
            return self.editor.getText()
        self.assertEqual(expand("Flask", "config").splitlines()[0], "class Config(object):")
        self.assertIn('return "Hello World"', expand("Flask", "Flask"))
        self.assertIn("unicode_literals", expand("Flask", "future"))
        self.assertIn("assert request.method == 'POST'", expand("Flask", "testReq"))
        self.assertIn("request.cookies.get('key')", expand("Flask", "reqCookie"))
        self.assertEqual(expand("Django", "load"), "{% load 1 %}")
        self.assertIn("on_delete=models.CASCADE", expand("Django", "fk"))
        self.assertIn("{% if 1 == 2 %}", expand("Django", "ifequal"))
        inline = expand("Django", "stackedinline")
        self.assertIn("\n    model = 1\n", inline)
        compile(inline.replace("1Inline", "AInline"), "inline", "exec")
        compile(expand("Django", "Model (full)" if any(i.name == "Model (full)" for i in items("Django"))
                       else "Model_full"), "model", "exec")
        self.assertIn("\\Illuminate\\Database\\Eloquent\\Relations\\HasMany", expand("Laravel", "hasmany"))
        self.assertNotIn("\\\\", expand("Laravel", "hasmany"))
        self.assertIn("return $query->where('column', 'value');", expand("Laravel", "scope"))
        self.assertIn(" */\n", expand("WordPress", "apply_filters"))
        query = expand("WordPress", "WP_Query")
        self.assertEqual(query.count("$args"), 2)
        self.assertEqual(query.count("("), query.count(")"))
        widget = expand("WordPress", "widget")
        self.assertIn("parent::__construct( 'CSS class name', 'Title', $widget_ops );", widget)
        self.assertNotIn("create_function", widget)
        self.assertIn("<?php if ( have_posts() )", expand("WordPress", "theloop"))
        self.assertIn("define('DB_NAME', 'putyourdbnamehere');", expand("WordPress", "wp-config"))
        self.assertIn("PRIMARY KEY (id)\n", expand("Drupal", "drinstall"))

    def test_linked_fields(self):
        item = next(i for i in items("WordPress") if i.name == "shortcode")
        snippet = snippets.Snippet.from_data(item.name, item.value, item.data)
        self.assertTrue(snippets.insert(self.editor, snippet, prefs=self.editor.prefs, ejs=self.ejs) is not None)
        text = self.editor.getText()
        self.assertIn("function func_name( $atts )", text)
        self.assertIn("add_shortcode( 'shortcode-id', 'func_name' );", text)


class CallbackTestCase(ShimTestCase):
    def test_functions_cross_both_ways(self):
        self.assertTrue(self.run_js(
            "var got = null;\n"
            "ko.views.manager.doNewViewAsync('Python', 'editor', function (view) { got = view; });\n"
            "return got !== null && got.koDoc.language == 'Python';"))
        self.assertEqual(self.commands, ["cmd_new"])
        self.assertEqual(self.editor.language_name(), "Python")

    def test_stringifier_and_single_choice(self):
        with mock.patch.object(js_macros.dialogs, "select_from_list", return_value=[1]) as select:
            self.assertTrue(self.run_js(
                "var r = ko.dialogs.selectFromList('T', 'P', [{n: 'a'}, {n: 'b'}], 'one',"
                " function (item) { return 'item ' + item.n; });\n"
                "return r.length == 1 && r[0].n == 'b';"))
        args, kwargs = select.call_args
        self.assertEqual(args[1:4], ("T", "P", ["item a", "item b"]))
        self.assertTrue(kwargs["single"])
        with mock.patch.object(js_macros.dialogs, "select_from_list", return_value=None):
            self.assertTrue(self.run_js("return ko.dialogs.selectFromList('T', 'P', ['a'], 'one') === null;"))

    def test_single_choice_dialog(self):
        dialog = dialogs.SelectFromListDialog("T", "P", ["a", "b", "c"], single=True, selected_index=2)
        self.addCleanup(dialog.deleteLater)
        QTimer.singleShot(0, lambda: dialog._clicked(dialog._accept))
        self.assertEqual(dialog.ask(), [2])

    def test_sdk_dialogs(self):
        answers = ["Correct", "Try Again", "Remote"]
        calls = []

        def custom_buttons(prefs, prompt, buttons, response=None, text=None, title=None, *a, **k):
            calls.append((prompt, buttons, response, k.get("tooltips")))
            return answers.pop(0)
        with mock.patch.object(js_macros.dialogs, "custom_buttons", side_effect=custom_buttons):
            self.assertTrue(self.run_js(
                "var d = require('ko/dialogs');\n"
                "return d.confirm('Sure?', {yes: 'Correct', no: 'Try Again'}) === true"
                " && d.confirm('Sure?', {yes: 'Correct', no: 'Try Again'}) === false"
                " && d.open('Where?', {buttons: [['Local', 'L', 'Here'], ['Remote', 'R', 'There'], 'Cancel']})"
                " == 'Remote';"))
        self.assertEqual(calls[0][1:3], (["Correct", "Try Again"], "Correct"))
        self.assertEqual(calls[2][1], ["&Local", "&Remote", "Cancel"])
        self.assertEqual(calls[2][3], {"Local": "Here", "Remote": "There"})

    def test_ko_file(self):
        tmp = scratch_dir()
        self.addCleanup(shutil.rmtree, tmp, True)
        self.assertTrue(self.run_js(
            f"var f = require('ko/file'); var dir = {tmp!r};\n"
            "f.create(dir, 'a.txt');\n"
            "f.mkpath(f.join(dir, 'sub/deep'));\n"
            "return f.exists(f.join(dir, 'a.txt')) && f.isFile(f.join(dir, 'a.txt'))"
            " && f.isDir(f.join(dir, 'sub')) && f.list(dir).join() == 'a.txt,sub'"
            " && f.basename(f.join(dir, 'a.txt')) == 'a.txt' && f.dirname(f.join(dir, 'a.txt')) == dir"
            " && f.read(f.join(dir, 'a.txt')) === '' && !f.isEmpty(dir) && f.isEmpty(f.join(dir, 'sub/deep'));"))

    def test_uriparse(self):
        self.prefs.set("mappedPaths", "http://localhost/##file:///var/www/::http://site/##file:///var/www/site/")
        self.assertTrue(self.run_js(
            "var u = ko.uriparse;\n"
            "return u.getMappedPath('file:///var/www/site/a.php?x=1') == 'http://site/a.php?x=1'"
            " && u.getMappedPath('/var/www/b.php') == 'http://localhost/b.php'"
            " && u.getMappedPath('file:///tmp/c.php') == 'file:///tmp/c.php'"
            " && u.getMappedURI('http://localhost/b.php') == 'file:///var/www/b.php'"
            " && u.URIToLocalPath('file:///tmp/x y') == '/tmp/x y'"
            " && u.baseName('file:///tmp/x.php') == 'x.php';"))
        self.run_js("ko.uriparse.addMappedURI('http://example.com', '/srv/www');")
        self.assertEqual(self.mapped, [("http://example.com", "/srv/www")])

    def test_browse_and_webbrowser(self):
        with mock.patch("qtedit.preview.open_external") as external, \
                mock.patch("qtedit.help_menu.open_url") as default:
            self.run_js("ko.browse.openUrlInDefaultBrowser('http://a/', '/usr/bin/firefox');"
                        "ko.browse.openUrlInDefaultBrowser('http://b/');")
        external.assert_called_once_with("http://a/", "/usr/bin/firefox")
        self.assertEqual(default.call_args[0][0], "http://b/")
        with mock.patch("qtedit.preview.possible_browsers", return_value=[("/usr/bin/firefox", "firefox")]):
            self.assertTrue(self.run_js(
                "var b = Cc['@activestate.com/koWebbrowser;1'].getService(Ci.koIWebbrowser);"
                "return b.get_possible_browsers({}).join() == '/usr/bin/firefox';"))

    def test_remote_file_browser(self):
        with mock.patch("qtedit.remote_ui.browse", return_value=["sftp://srv/var/www"]) as browse:
            self.assertTrue(self.run_js(
                "var r = ko.filepicker.remoteFileBrowser('', '', Ci.nsIFilePicker.modeGetFolder);"
                "return r.file == 'sftp://srv/var/www' && r.server == 'srv'"
                " && r.buttonStatus == Ci.nsIFilePicker.returnOK;"))
        self.assertEqual(browse.call_args[0][1], "folder")
        with mock.patch("qtedit.remote_ui.browse", return_value=[]):
            self.assertTrue(self.run_js("return ko.filepicker.remoteFileBrowser().file === null;"))

    def test_debugger_listener(self):
        from qtedit.debugger import listener
        self.prefs.set(listener.PORT_TYPE_PREF, "system")
        self.addCleanup(lambda: listener.listener().stop() if listener.listener().is_listening() else None)
        port = self.run_js("ko.dbg.listener.start(); return ko.dbg.listener.isListening()"
                           " && ko.dbg.listener.port > 0;")
        self.assertTrue(port)
        self.assertTrue(self.prefs.get(listener.LISTEN_PREF))
        self.run_js("ko.dbg.listener.stop();")
        self.assertFalse(listener.listener().is_listening())


class DebuggingMacrosTestCase(ShimTestCase):
    """The PHP debugging userscripts of the Drupal, WordPress and Laravel
    tools (one text in all three)."""

    def macro(self, framework, name):
        return next(i for i in items(framework) if i.name == name)

    def test_the_same_in_all_three(self):
        for name in MACROS:
            values = {self.macro(f, name).value for f in ("Drupal", "WordPress", "Laravel")}
            self.assertEqual(len(values), 1, name)
            self.assertNotIn("customButtons", values.pop())

    def test_debug_file(self):
        item = self.macro("WordPress", "Debug File")
        with mock.patch.object(js_macros.dialogs, "alert") as alert:
            self.run_js(item.value, item.name)
        self.assertIn("Open the PHP file to debug first", alert.call_args[0][1])
        self.editor.filepath = "/var/www/site/index.php"
        # Not mapped: the mapping userscript is named.
        self.prefs.set("browser", "/usr/bin/firefox")
        with mock.patch.object(js_macros.dialogs, "alert") as alert:
            self.run_js(item.value, item.name)
        self.assertIn("Configure Mapped URI", alert.call_args[0][1])
        self.prefs.set("mappedPaths", "http://localhost/##file:///var/www/")
        with mock.patch("qtedit.preview.open_external") as external:
            self.run_js(item.value, item.name)
        external.assert_called_once_with("http://localhost/site/index.php?XDEBUG_SESSION_START=1",
                                         "/usr/bin/firefox")
        # No browser set: one is asked for.
        self.prefs.set("browser", "")
        with mock.patch("qtedit.preview.possible_browsers", return_value=[("/usr/bin/chromium", "chromium")]), \
                mock.patch.object(js_macros.dialogs, "select_from_list", return_value=[0]) as select, \
                mock.patch("qtedit.preview.open_external") as external:
            self.run_js(item.value, item.name)
        self.assertTrue(select.call_args[1]["single"])
        external.assert_called_once_with("http://localhost/site/index.php?XDEBUG_SESSION_START=1",
                                         "/usr/bin/chromium")
        with mock.patch("qtedit.preview.possible_browsers", return_value=[]), \
                mock.patch.object(js_macros.dialogs, "select_from_list", return_value=None), \
                mock.patch.object(js_macros.dialogs, "alert") as alert, \
                mock.patch("qtedit.help_menu.open_url") as default:
            self.run_js(item.value, item.name)
        self.assertIn("No browser chosen", alert.call_args[0][1])
        self.assertEqual(default.call_args[0][0], "http://localhost/site/index.php?XDEBUG_SESSION_START=1")

    def answering(self, answers):
        def custom_buttons(prefs, prompt, buttons, response=None, *a, **k):
            self.asked.append((prompt, [b.replace("&", "") for b in buttons]))
            return answers.pop(0)
        self.asked = []
        return mock.patch.object(js_macros.dialogs, "custom_buttons", side_effect=custom_buttons)

    def test_configure_mapped_uri_local(self):
        item = self.macro("Drupal", "Configure Mapped URI")
        with self.answering(["Local", "Correct"]), \
                mock.patch("PySide6.QtWidgets.QFileDialog.getExistingDirectory", return_value="/var/www"), \
                mock.patch.object(js_macros.dialogs, "prompt", return_value="localhost") as prompt:
            self.run_js(item.value, item.name)
        self.assertEqual(self.mapped, [("http://localhost", "/var/www")])
        self.assertEqual(self.asked[0][1], ["Local", "Remote", "Cancel"])
        self.assertIn("Creating mapped URL: http://localhost maps to /var/www", self.asked[1][0])
        self.assertEqual(self.asked[1][1], ["Correct", "Try Again"])
        self.assertIn("If your server", prompt.call_args[0][0])

    def test_configure_mapped_uri_remote_and_cancelled(self):
        item = self.macro("WordPress", "Configure Mapped URI")
        with self.answering(["Remote", "Correct"]), \
                mock.patch("qtedit.remote_ui.browse", return_value=["sftp://srv/var/www"]), \
                mock.patch.object(js_macros.dialogs, "prompt", return_value="https://example.com"):
            self.run_js(item.value, item.name)
        self.assertEqual(self.mapped, [("https://example.com", "sftp://srv/var/www")])
        # The remote browser cancelled, then Exit.
        with self.answering(["Remote", "Exit"]), mock.patch("qtedit.remote_ui.browse", return_value=[]):
            self.run_js(item.value, item.name)
        self.assertEqual(len(self.mapped), 1)
        self.assertIn("No file path selected", self.asked[1][0])
        # No domain, twice.
        with self.answering(["Local", "Try again"]), \
                mock.patch("PySide6.QtWidgets.QFileDialog.getExistingDirectory", return_value="/var/www"), \
                mock.patch.object(js_macros.dialogs, "prompt", return_value=None):
            self.run_js(item.value, item.name)
        self.assertEqual(len(self.mapped), 1)

    def test_generate_debug_config(self):
        from qtedit.debugger import listener
        self.prefs.set(listener.PORT_TYPE_PREF, "system")
        self.addCleanup(lambda: listener.listener().stop() if listener.listener().is_listening() else None)
        item = self.macro("Laravel", "Generate Debug Config")
        for answer, path in (("Yes", "/usr/lib/php/xdebug.so"), ("No", "")):
            with self.subTest(answer):
                before = len(self.new_editors)
                with mock.patch.object(js_macros.dialogs, "yes_no", return_value=answer), \
                        mock.patch.object(js_macros.dialogs, "alert") as alert, \
                        mock.patch("PySide6.QtWidgets.QFileDialog.getOpenFileName", return_value=(path, "")):
                    self.run_js(item.value, item.name)
                    self.assertTrue(wait_for(lambda: len(self.new_editors) > before and self.new_editors[-1].getText()))
                text = self.new_editors[-1].getText()
                port = listener.listener().port()
                self.assertGreater(port, 0)
                self.assertIn("Now navigate to where you installed xdebug.so", alert.call_args[0][1])
                self.assertIn("xdebug.mode=debug\n", text)
                self.assertIn("xdebug.start_with_request=trigger\n", text)
                self.assertIn(f"xdebug.client_port={port}\n", text)
                self.assertIn(f";xdebug.remote_port={port}\n", text)
                self.assertNotIn("zend_extension_ts", text)
                if answer == "Yes":
                    self.assertIn('zend_extension="/usr/lib/php/xdebug.so"\n', text)
                    self.assertIn("xdebug.client_host=127.0.0.1\n", text)
                    self.assertNotIn("Accept connections", text)
                else:
                    self.assertIn("**Please enter the path of your xdebug.so here**", text)
                    self.assertIn("**Please enter your computer's IP address here**", text)
                    self.assertIn("Accept connections from other machines", text)
        self.assertFalse(js_macros._ACTIVE)

    def test_listener_failure_is_reported(self):
        from qtedit.debugger import listener
        item = self.macro("Drupal", "Generate Debug Config")
        current = listener.listener()
        with mock.patch.object(current, "start", return_value=False), \
                mock.patch.object(current, "is_listening", return_value=False), \
                mock.patch.object(js_macros.dialogs, "alert") as alert:
            self.run_js(item.value, item.name)
        self.assertIn("Couldn't start debug listener", alert.call_args[0][1])
        self.assertFalse(self.prefs.get(listener.LISTEN_PREF))
        self.assertEqual(self.new_editors, [])

    def test_no_reference_or_type_errors(self):
        """Every macro of the five toolboxes runs to its end with all
        dialogs cancelled."""
        from qtedit.debugger import listener
        self.prefs.set(listener.PORT_TYPE_PREF, "system")
        self.addCleanup(lambda: listener.listener().stop() if listener.listener().is_listening() else None)
        for name in COUNTS:
            for item in items(name):
                if item.type != model.MACRO:
                    continue
                with self.subTest(item.path), \
                        mock.patch.object(js_macros.dialogs, "custom_buttons", return_value="Cancel"), \
                        mock.patch.object(js_macros.dialogs, "prompt", return_value=None), \
                        mock.patch.object(js_macros.dialogs, "yes_no", return_value="No"), \
                        mock.patch.object(js_macros.dialogs, "alert"), \
                        mock.patch.object(js_macros.dialogs, "select_from_list", return_value=None), \
                        mock.patch("PySide6.QtWidgets.QFileDialog.getOpenFileName", return_value=("", "")), \
                        mock.patch("PySide6.QtWidgets.QFileDialog.getExistingDirectory", return_value=""), \
                        mock.patch("qtedit.help_menu.open_url"):
                    try:
                        self.run_js(item.value, item.name)
                    except macros.MacroError as exc:
                        self.fail(f"{item.name}: {exc}")
                    wait_for(lambda: not js_macros._ACTIVE)
                    self.assertFalse(js_macros._ACTIVE)


if __name__ == "__main__":
    unittest.main()

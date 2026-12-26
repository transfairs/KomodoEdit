"""Komodo IDE's Shell scope tool add-ons yarn, bower, grunt, gulp and
drush: their namespaces, the lists read from the tools' output, the side
toolbar buttons and Initialize."""

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import shell_scope, toolbar  # noqa: E402
from qtedit.shell_scope import bower, common, drush, grunt, gulp, yarn  # noqa: E402

_app = QApplication.instance() or QApplication([])


class FakePlaces:
    def __init__(self, path):
        self.path = path

    def place(self):
        return self.path


class FakeCommando:
    def __init__(self):
        self.searched = []

    def search(self, value=None, callback=None, no_delay=False):
        self.searched.append(value)


class FakeWindow:
    def __init__(self, root):
        self._project = None
        self._places = FakePlaces(root)
        self._commando = FakeCommando()
        self.ran = []
        self.opened = []
        window = self

        class Runner:
            def command(self, command, **options):
                window.ran.append((command, options))
                return True
        self._runner = Runner()

    def _editor(self):
        return None

    def open_file(self, path):
        self.opened.append(path)


class FakeTool:
    """common.run_tool: answers by the arguments, notes every call."""

    def __init__(self, answers, code=0):
        self.answers = answers
        self.code = code
        self.calls = []

    def __call__(self, program, args, cwd=None, env=None, timeout=None):
        self.calls.append((program, list(args), cwd))
        for key, out in self.answers.items():
            if list(key) == list(args)[:len(key)]:
                return self.code, out, ""
        return 1, "", "unknown"


def collect(subset, query=""):
    got = []
    value = subset(query, got.append)
    return got[0] if got else value


class ToolTestCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.window = FakeWindow(self.root)
        patcher = mock.patch.object(shell_scope, "active_window", lambda: self.window)
        patcher.start()
        self.addCleanup(patcher.stop)
        tool = mock.patch.object(common, "tool", lambda window, pref, default: default)
        tool.start()
        self.addCleanup(tool.stop)

    def write(self, name, text=""):
        path = os.path.join(self.root, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def patch_tool(self, answers, code=0):
        fake = FakeTool(answers, code)
        patcher = mock.patch.object(common, "run_tool", fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        return fake


class Response:
    status = 200

    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, *args):
        return self.body


class YarnTestCase(ToolTestCase):
    def test_namespace(self):
        space = yarn.namespace()
        self.assertEqual(space["command"](), '"yarn"')
        results = space["results"]
        self.assertEqual(list(results)[:4], ["add", "init", "publish", "remove"])
        self.assertEqual(results["init"]["command"], ["init", ":ot"])
        self.assertIs(results["add"]["results"], yarn.search_install)
        self.assertIs(results["remove"]["results"], yarn.list_installed)
        self.assertIs(results["run"]["results"], yarn.list_scripts)
        self.assertIs(results["global"]["results"]["remove"]["results"], yarn.list_global)
        self.assertEqual(set(results["cache"]["results"]), {"ls", "dir", "clean"})
        self.assertEqual(set(results["team"]["results"]), {"create", "destroy", "add", "rm", "ls"})
        self.assertNotIn("Publishes", results["remove"]["description"])
        for name in ("why", "upgrade", "upgrade-interactive", "unlink"):
            self.assertIs(results[name]["results"], yarn.list_installed)

    def test_installed_classic_json(self):
        out = ('{"type":"warning","data":"package.json: No license field"}\n'
               '{"type":"tree","data":{"type":"list","trees":[{"name":"left-pad@1.3.0","children":[],'
               '"hint":null,"color":"bold","depth":0},{"name":"@babel/core@7.24.0","children":[],'
               '"depth":0}]}}\n')
        fake = self.patch_tool({("--version",): "1.22.22\n", ("list",): out})
        got = collect(yarn.list_installed)
        self.assertEqual(got, {"left-pad@1.3.0": {"command": "left-pad"},
                               "@babel/core@7.24.0": {"command": "@babel/core"}})
        self.assertEqual(fake.calls[-1][1], ["list", "--depth=0", "--json"])
        self.assertEqual(fake.calls[-1][2], self.root)

    def test_installed_berry(self):
        out = '"left-pad@npm:1.3.0"\n"@types/node@npm:20.11.5"\n'
        fake = self.patch_tool({("--version",): "4.1.0\n", ("info",): out})
        self.assertEqual(collect(yarn.list_installed), {"left-pad@npm:1.3.0": {"command": "left-pad"},
                                                        "@types/node@npm:20.11.5": {"command": "@types/node"}})
        self.assertEqual(fake.calls[-1][1], ["info", "--name-only", "--json"])
        self.assertEqual(yarn.installed_from('{"value":"react@npm:18.2.0","children":{}}\n'),
                         {"react@npm:18.2.0": {"command": "react"}})

    def test_installed_tree_text(self):
        out = ("yarn list v1.22.19\n\u251c\u2500 left-pad@1.3.0\n\u2514\u2500 @scope/pkg@2.0.0\n"
               "Done in 0.05s.\n")
        self.assertEqual(yarn.installed_from(out), {"left-pad@1.3.0": {"command": "left-pad"},
                                                    "@scope/pkg@2.0.0": {"command": "@scope/pkg"}})

    def test_global(self):
        out = ('yarn global v1.22.19\ninfo "create-react-app@5.0.1" has binaries:\n   - create-react-app\n'
               'info "@vue/cli@5.0.8" has binaries:\n   - vue\nDone in 0.1s.\n')
        fake = self.patch_tool({("global", "list"): out})
        self.assertEqual(collect(yarn.list_global), {"create-react-app@5.0.1": {"command": "create-react-app"},
                                                     "@vue/cli@5.0.8": {"command": "@vue/cli"}})
        self.assertEqual(fake.calls[0][1], ["global", "list"])
        json_out = '{"type":"info","data":"\\"typescript@5.3.3\\" has binaries:"}\n'
        self.assertEqual(yarn.global_from(json_out), {"typescript@5.3.3": {"command": "typescript"}})

    def test_scripts_and_search(self):
        self.assertEqual(collect(yarn.list_scripts), {})
        self.write("package.json", '{"scripts": {"test": "jest", "build:prod": "webpack -p"}}')
        self.assertEqual(collect(yarn.list_scripts), {"test": {"description": "jest"},
                                                      "build:prod": {"description": "webpack -p"}})
        body = b'{"objects": [{"package": {"name": "left-pad", "description": "String left pad"}}]}'
        seen = []
        with mock.patch("urllib.request.urlopen", lambda url, timeout: seen.append(url) or Response(body)):
            got = collect(yarn.search_install, "left-pad x")
        self.assertEqual(got, {"left-pad": {"description": "String left pad"}})
        self.assertIn("text=left-pad", seen[0])

    def test_button_menu_and_initialize(self):
        self.assertFalse(yarn.is_enabled(self.window))
        os.makedirs(os.path.join(self.root, "node_modules"))
        self.assertTrue(yarn.is_enabled(self.window))
        items = yarn.menu_items(self.window)
        self.assertEqual([i["label"] for i in items], ["Initialize", "Add Package", "Run Command .."])
        self.write("package.json", '{"scripts": {"add": "node add.js", "build": "tsc"}}')
        items = yarn.menu_items(self.window)
        self.assertEqual([i["label"] if i else None for i in items],
                         ["Initialize", "Add Package", "Run Command ..", None, "Script: add", "Script: build"])
        self.assertEqual(items[4]["acceltext"], "node add.js")
        items[4]["command"]()
        self.assertEqual(self.window.ran[-1], ('"yarn" run add', {"cwd": self.root}))
        shown = []
        with mock.patch.object(common, "show_subscope", lambda window, *ids: shown.append(ids)):
            items[1]["command"]()
            items[2]["command"]()
        self.assertEqual(shown, [("yarn", "yarnadd"), ("yarn",)])

        target = os.path.join(self.root, "new")
        os.makedirs(target)
        runs = []
        with mock.patch.object(common, "ask_directory", lambda *a: target), \
                mock.patch.object(common, "run_in_hud", lambda window, command, cwd, env=None, on_success=None:
                                  runs.append((command, cwd)) or on_success()):
            with open(os.path.join(target, "package.json"), "w") as f:
                f.write("{}")
            yarn.initialize(self.window)
        self.assertEqual(runs, [('"yarn" init -y', target)])
        self.assertEqual(self.window.opened, [os.path.join(target, "package.json")])
        with mock.patch.object(common, "ask_directory", lambda *a: None):
            self.assertIsNone(yarn.initialize(self.window))


class BowerTestCase(ToolTestCase):
    def test_namespace(self):
        space = bower.namespace()
        self.assertEqual(space["command"](), '"bower"')
        results = space["results"]
        self.assertEqual(list(results)[:2], ["install", "uninstall"])
        self.assertIs(results["install"]["results"], bower.search_install)
        self.assertIs(results["uninstall"]["results"], bower.list_installed)
        self.assertEqual(results["cache"]["results"], ["clean", "list"])
        self.assertEqual(results["init"]["command"], ["init", ":ot"])
        self.assertIn("version", results)

    def test_search(self):
        out = ('[{"name": "jquery", "url": "https://github.com/jquery/jquery-dist.git"},'
               ' {"name": "jquery-ui", "url": "https://github.com/components/jqueryui.git"}]\n')
        fake = self.patch_tool({("search",): out})
        got = collect(bower.search_install, "jquery-u")
        self.assertEqual(set(got), {"jquery", "jquery-ui"})
        self.assertEqual(fake.calls[0][1], ["search", "jquery-u", "--json"])
        collect(bower.search_install, "")
        self.assertEqual(fake.calls[-1][1], ["search", "jquery", "--json"])

    def test_search_falls_back_to_registry(self):
        self.patch_tool({}, code=1)
        body = json.dumps([{"name": "font-awesome", "url": "https://github.com/FortAwesome/Font-Awesome.git"}])
        seen = []
        with mock.patch("urllib.request.urlopen", lambda url, timeout: seen.append(url) or Response(body.encode())):
            got = collect(bower.search_install, "font-awesome")
        self.assertEqual(list(got), ["font-awesome"])
        self.assertEqual(seen, ["https://registry.bower.io/packages/search/font-awesome"])

    def test_installed(self):
        out = json.dumps({"endpoint": {"name": "app"}, "pkgMeta": {
            "name": "app", "dependencies": {"jquery": "^3.7.1"}, "devDependencies": {"qunit": "~2.20.0"}}})
        fake = self.patch_tool({("list",): "bower cached stuff\n" + out})
        self.assertEqual(collect(bower.list_installed), {"jquery": {"description": "^3.7.1"},
                                                         "qunit": {"description": "~2.20.0"}})
        self.assertEqual(fake.calls[0][1], ["list", "--json", "--offline"])
        self.assertEqual(bower.installed_from('{"endpoint": {}}'), {})
        self.assertEqual(bower.installed_from("not json"), {})


GRUNT_HELP = """Grunt: The JavaScript Task Runner (v1.6.1)

Usage
 grunt [options] [task [task ...]]

Options
    --help, -h  Display this help text.

Available tasks
         jshint  Validate files with JSHint. *
         concat  Concatenate files.  *
         uglify  Minify files with UglifyJS. *
          watch  Run predefined tasks whenever watched files change.
        default  Alias for "jshint", "concat", "uglify" tasks, a long
                 description that grunt wrapped.

Tasks run in the order specified. Arguments may be passed to tasks that accept
them by using colons, like "lint:files".
"""


class GruntTestCase(ToolTestCase):
    def setUp(self):
        super().setUp()
        grunt._cache.clear()

    def test_namespace_and_tasks(self):
        space = grunt.namespace()
        self.assertEqual(space["command"](), '"grunt"')
        self.assertIs(space["results"], grunt.list_tasks)
        fake = self.patch_tool({("--help",): GRUNT_HELP})
        tasks = collect(grunt.list_tasks)
        self.assertEqual(list(tasks), ["jshint", "concat", "uglify", "watch", "default"])
        self.assertEqual(tasks["concat"], {"description": "Concatenate files.  *", "command": ["concat", "--no-color"]})
        self.assertEqual(tasks["default"]["description"],
                         'Alias for "jshint", "concat", "uglify" tasks, a long description that grunt wrapped.')
        self.assertEqual(fake.calls[0], ("grunt", ["--help", "--no-color"], self.root))
        self.assertEqual(grunt.tasks_from("Available tasks\n  build  Build it."), {
            "build": {"description": "Build it.", "command": ["build", "--no-color"]}})
        self.assertEqual(grunt.tasks_from("A valid Gruntfile could not be found."), {})

    def test_button_and_menu(self):
        self.assertFalse(grunt.is_enabled(self.window))
        self.write("Gruntfile.js", "module.exports = function(grunt) {};")
        self.assertTrue(grunt.is_enabled(self.window))
        fake = self.patch_tool({("--help",): GRUNT_HELP})
        items = grunt.menu_items(self.window)
        self.assertEqual([i["label"] if i else None for i in items],
                         ["Task: jshint", "Task: concat", "Task: uglify", "Task: watch", "Task: default", None,
                          "Install Task .."])
        self.assertEqual(items[0]["acceltext"], "Validate files with JSHint. *")
        items[0]["command"]()
        self.assertEqual(self.window.ran[-1], ('"grunt" jshint --no-color', {"cwd": self.root}))
        grunt.menu_items(self.window)
        self.assertEqual(len(fake.calls), 1)  # the Gruntfile didn't change
        shown = []
        with mock.patch.object(common, "show_subscope", lambda window, *ids: shown.append(ids)):
            items[-1]["command"]()
        self.assertEqual(shown[0][:2], ("npm", "npminstall"))
        shown[0][2]()
        self.assertEqual(self.window._commando.searched, ["grunt- "])

    def test_menu_without_tasks_and_button(self):
        self.write("Gruntfile.js")
        self.patch_tool({}, code=1)
        self.assertEqual([i["label"] for i in grunt.menu_items(self.window)], ["Install Task .."])
        registered = []
        with mock.patch.object(shell_scope, "register_namespace", lambda name, options: registered.append(name)), \
                mock.patch.object(shell_scope, "inject_interpreter_pref", lambda *a: registered.append(a)), \
                mock.patch.object(toolbar, "register_dynamic", lambda button: registered.append(button)):
            grunt.register()
        button = registered[-1]
        self.assertEqual((button.id, button.label, button.icon, button.group, button.group_ordinal, button.ordinal),
                         ("dynamic-button-grunt-tasks", "Grunt Tasks", "grunt", "buildSystems", 400, 200))
        self.assertEqual(registered[1], ("nodejs", "defaultNodejsInterpreterGroupBox", grunt.PREF, "Grunt Location"))


class GulpTestCase(ToolTestCase):
    def setUp(self):
        super().setUp()
        gulp._cache.clear()

    def test_namespace_and_tasks(self):
        space = gulp.namespace()
        self.assertEqual(space["command"](), '"gulp"')
        fake = self.patch_tool({("--tasks-simple",): "clean\nstyles\r\nscripts\n\ndefault\n"})
        self.assertEqual(collect(gulp.list_tasks), {"clean": {"command": "clean"}, "styles": {"command": "styles"},
                                                    "scripts": {"command": "scripts"},
                                                    "default": {"command": "default"}})
        self.assertEqual(fake.calls[0], ("gulp", ["--tasks-simple"], self.root))
        self.assertEqual(gulp.tasks_from("[10:42:01] Requiring external module @babel/register\nbuild\n"), ["build"])

    def test_failed_run_lists_nothing(self):
        self.patch_tool({("--tasks-simple",): "[10:42:01] No gulpfile found\n"}, code=1)
        self.assertEqual(collect(gulp.list_tasks), {})

    def test_button_and_menu(self):
        self.assertFalse(gulp.is_enabled(self.window))
        path = self.write("gulpfile.mjs", "export default function() {}")
        self.assertTrue(gulp.is_enabled(self.window))
        os.remove(path)
        self.write("gulpfile.babel.js")
        self.assertTrue(gulp.is_enabled(self.window))
        self.patch_tool({("--tasks-simple",): "build\nserve\n"})
        items = gulp.menu_items(self.window)
        self.assertEqual([i["label"] if i else None for i in items],
                         ["Task: build", "Task: serve", None, "Install Task .."])
        items[1]["command"]()
        self.assertEqual(self.window.ran[-1], ('"gulp" serve', {"cwd": self.root}))
        shown = []
        with mock.patch.object(common, "show_subscope", lambda window, *ids: shown.append(ids)):
            items[-1]["command"]()
        shown[0][2]()
        self.assertEqual(shown[0][:2], ("npm", "npminstall"))
        self.assertEqual(self.window._commando.searched, ["gulp- "])
        registered = []
        with mock.patch.object(shell_scope, "register_namespace", lambda name, options: registered.append(name)), \
                mock.patch.object(shell_scope, "inject_interpreter_pref", lambda *a: None), \
                mock.patch.object(toolbar, "register_dynamic", lambda button: registered.append(button)):
            gulp.register()
        button = registered[-1]
        self.assertEqual((button.id, button.icon, button.group, button.group_ordinal, button.ordinal),
                         ("dynamic-button-gulp-tasks", "gulp", "buildSystems", 400, 300))


class DrushTestCase(ToolTestCase):
    def setUp(self):
        super().setUp()
        drush._cache.clear()

    def test_namespace_and_static_list(self):
        space = drush.namespace()
        self.assertEqual(space["command"](), '"drush"')
        self.assertIs(space["results"], drush.list_commands)
        static = drush.static_results()
        self.assertEqual(len(static), 128)
        self.assertEqual(static["cache-rebuild"]["description"], "Rebuild a Drupal 8 site and clear all its caches.")
        self.assertIn("configuration", static["config-edit"]["description"])
        self.patch_tool({}, code=127)
        self.assertEqual(collect(drush.list_commands), static)

    def test_symfony_json(self):
        out = json.dumps({"application": {"name": "Drush Commandline Tool", "version": "12.4.3"}, "commands": [
            {"name": "cache:rebuild", "description": "Rebuild all caches.", "hidden": False},
            {"name": "_complete", "description": "Internal", "hidden": True},
            {"name": "pm:install", "description": "Enable one or more modules."},
            {"name": "_hidden_name", "description": ""}]})
        fake = self.patch_tool({("list",): out})
        got = collect(drush.list_commands)
        self.assertEqual(got, {"cache:rebuild": {"description": "Rebuild all caches."},
                               "pm:install": {"description": "Enable one or more modules."}})
        self.assertEqual(fake.calls[0], ("drush", ["list", "--format=json"], self.root))
        collect(drush.list_commands)
        self.assertEqual(len(fake.calls), 1)  # cached
        self.assertEqual(drush.commands_from('{"namespaces": [{"id": "cache", "commands": ["cache:clear"]}]}'),
                         {"cache:clear": {}})
        self.assertIsNone(drush.commands_from("Drush command terminated abnormally."))


if __name__ == "__main__":
    unittest.main()

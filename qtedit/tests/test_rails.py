"""Komodo IDE's Rails module (rails/) without a window: quoting and
Komodo's command templates, finding Ruby and Rails and their versions,
each Rails version's commands, database.yml, the mysqladmin commands,
colored logging in application.rb, the generators' output, the Rails
preferences page and ko.extensions.rails in userscripts, with fake
ruby and rails programs (rails_support)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from rails_support import APPLICATION_RB, WINDOWS, FakeRails  # noqa: E402

from qtedit import js_macros, macro_api, prefs_panels  # noqa: E402
from qtedit.prefs import PrefSet, get_global_prefs  # noqa: E402
from qtedit.rails import core, prefs_ui  # noqa: E402
from qtedit.rails.macro_api import RailsExtension  # noqa: E402


class TemplatesTestCase(unittest.TestCase):
    def test_quote_if_needed(self):
        self.assertEqual(core.quote_if_needed("/usr/bin/ruby"), "/usr/bin/ruby")
        self.assertEqual(core.quote_if_needed("C:\\Ruby 3\\bin\\ruby.exe"), '"C:\\Ruby 3\\bin\\ruby.exe"')
        self.assertEqual(core.quote_if_needed(None), "")

    def test_interpolate(self):
        values = {"rubyPath": "/opt/my ruby/ruby", "name": "Post title:string", "host": "db",
                  "empty": ""}
        self.assertEqual(core.interpolate("%(rubyPath) x %*(name) --skip", values),
                         '"/opt/my ruby/ruby" x Post title:string --skip')
        self.assertEqual(core.interpolate("%?(host) %?(socket) %(empty)!", values), "--host=db  !")
        self.assertEqual(core.interpolate("100%% %x %(missing)", values), "100% %x ")
        self.assertEqual(core.interpolate("50%", values), "50%")

    def test_command_line_and_env(self):
        self.assertEqual(core.command_line(["ruby", "a b", "100%"]), "ruby 'a b' 100%%")
        self.assertEqual(core.env_lines({"PATH": "/a%b"}), "PATH=/a%%b")
        self.assertEqual(core.env_text({"PATH": "/a%b"}), "PATH=/a%b")

    def test_strings(self):
        self.assertEqual(core.string("Database Xing done", "creation"), "Database creation done")
        self.assertEqual(core.string("No database specified for type X", "test"),
                         "No database specified for type test")
        self.assertEqual(core.string("Komodo needs to work with at least version X of Ruby", "1.8.6", "1.8.5"),
                         "Komodo needs to work with at least version 1.8.6, but is currently pointing at "
                         "version 1.8.5")
        self.assertEqual(core.string("unknown key"), "unknown key")

    def test_versions(self):
        self.assertEqual(core.version_tuple("7.1.3"), (7, 1, 3))
        self.assertEqual(core.version_tuple("2.3.0.beta"), (2, 3, 0))
        self.assertEqual(core.version_in_range("1.2.6"), 2)
        self.assertEqual(core.version_in_range("3.2.22"), 3)
        self.assertEqual(core.version_in_range("8.0.1"), 5)
        self.assertEqual(core.version_in_range("1.2.6", 1, 5), 1)

    def test_commands_by_version(self):
        self.assertEqual(core.generate_args(2, "model", ["Post"]), ["script/generate", "model", "Post", "--skip"])
        self.assertEqual(core.generate_args(3, "model", ["Post"]),
                         ["script/rails", "generate", "model", "Post", "--skip"])
        self.assertEqual(core.generate_args(5, "scaffold", ["Post", "title:string"]),
                         ["bin/rails", "generate", "scaffold", "Post", "title:string", "--skip"])
        self.assertEqual(core.plugin_args(2, "x"), ["script/plugin", "install", "x"])
        self.assertEqual(core.plugin_args(3, "x"), ["script/rails", "plugin", "install", "x"])
        with self.assertRaisesRegex(core.RailsError, "Rails 4 has no plugins"):
            core.plugin_args(4, "x")
        self.assertEqual(core.server_args(2), ["script/server"])
        self.assertEqual(core.server_args(4), ["bin/rails", "server"])
        self.assertEqual(core.debug_server_args(3), ["script/rails", "server", "webrick"])
        self.assertEqual(core.console_args(1), ["script/console"])
        self.assertEqual(core.console_args(5), ["bin/rails", "console"])
        self.assertEqual(core.new_project_args(2, "blog", "/w/blog", "/r/ruby", "mysql"),
                         ["blog", "--skip", "--database=mysql"])
        self.assertEqual(core.new_project_args(5, "blog", "/w/blog", "/r/ruby", "sqlite3"),
                         ["new", "/w/blog", "--ruby=/r/ruby", "--skip", "--database=sqlite3"])
        # No Ruby known: no empty --ruby=.
        self.assertEqual(core.new_project_args(4, "blog", "/w/blog", None, "sqlite3"),
                         ["new", "/w/blog", "--skip", "--database=sqlite3"])
        self.assertEqual(core.new_project_command_text(2, "blog"), "rails blog")
        self.assertEqual(core.new_project_command_text(5, "blog"), "rails new blog")


class DatabaseConfigTestCase(unittest.TestCase):
    def test_rails7_sqlite(self):
        config = core.parse_config("""# SQLite. Versions 3.8.0 and up are supported.
default: &default
  adapter: sqlite3
  pool: <%= ENV.fetch("RAILS_MAX_THREADS") { 5 } %>
  timeout: 5000

development:
  <<: *default
  database: storage/development.sqlite3

test:
  <<: *default
  database: storage/test.sqlite3

production:
  <<: *default
  database: storage/production.sqlite3
""")
        self.assertEqual(config["development"], {"adapter": "sqlite3", "pool": None, "timeout": "5000",
                                                 "database": "storage/development.sqlite3"})
        self.assertEqual(config["production"]["database"], "storage/production.sqlite3")

    def test_mysql_with_overrides_and_quotes(self):
        config = core.parse_config("""
default: &default
  adapter: mysql2
  encoding: utf8mb4
  username: root
  password: "s3cret"   # quoted
  host: localhost

development:
  <<: *default
  database: blog_development
  username: 'dev'

test:
  <<: *default
  database: blog_test
""")
        self.assertEqual(config["development"]["username"], "dev")
        self.assertEqual(config["development"]["password"], "s3cret")
        self.assertEqual(config["test"]["username"], "root")
        self.assertEqual(config["production"], {})

    def test_komodo_era_format_and_nested(self):
        config = core.parse_config("""development:
  adapter: mysql
  database: old_dev
  variables:
    sql_mode: TRADITIONAL
test:
  adapter: mysql
  database: old_test
""")
        # The nested mapping's keys stay out of the environment's settings.
        self.assertEqual(config["development"], {"adapter": "mysql", "database": "old_dev"})

    def test_multi_database(self):
        config = core.parse_config("""production:
  primary:
    adapter: postgresql
    database: app_production
  cache:
    adapter: postgresql
    database: app_cache
development:
  queue:
    adapter: sqlite3
    database: storage/queue.sqlite3
""")
        self.assertEqual(config["production"]["database"], "app_production")
        self.assertEqual(config["development"]["database"], "storage/queue.sqlite3")

    def test_mysqladmin_command(self):
        argv, env = core.mysqladmin_command("/usr/bin/mysqladmin", {
            "database": "blog_dev", "username": "root", "password": "pw", "host": "db", "port": "3307",
            "socket": "/tmp/s.sock"}, "create")
        self.assertEqual(argv, ["/usr/bin/mysqladmin", "--user=root", "--host=db", "--port=3307",
                                "--socket=/tmp/s.sock", "create", "blog_dev"])
        self.assertEqual(env, {"MYSQL_PWD": "pw"})
        argv, env = core.mysqladmin_command("/usr/bin/mysqladmin", {"database": "blog_test"}, "delete")
        self.assertEqual(argv, ["/usr/bin/mysqladmin", "--force", "drop", "blog_test"])
        self.assertEqual(env, {})


class FilesTestCase(FakeRails, unittest.TestCase):
    def test_update_config_file(self):
        root = self.rails_app()
        path = os.path.join(root, "config", "application.rb")
        with open(path, "w") as f:
            f.write(APPLICATION_RB)
        self.assertTrue(core.update_config_file(root))
        with open(path) as f:
            text = f.read()
        self.assertIn("  class Application < Rails::Application\n"
                      "    # This line added by Komodo's CreateRailsProject function\n"
                      "    config.colorize_logging = false\n\n"
                      "    # Initialize configuration", text)
        # Once only.
        self.assertFalse(core.update_config_file(root))

    def test_update_config_file_rails2_and_crlf(self):
        root = self.rails_app()
        with open(os.path.join(root, "config", "environment.rb"), "w", newline="") as f:
            f.write("Rails::Initializer.run do |config|\r\n  config.time_zone = 'UTC'\r\nend\r\n")
        self.assertTrue(core.update_config_file(root))
        with open(os.path.join(root, "config", "environment.rb"), newline="") as f:
            text = f.read()
        self.assertIn("|config|\r\n  # This line added", text)
        self.assertIn("  config.colorize_logging = false\r\n\r\n  config.time_zone", text)

    def test_update_config_file_without_files(self):
        self.assertFalse(core.update_config_file(os.path.join(self.tmp, "nothing")))

    def test_generated_files(self):
        root = self.rails_app()
        for rel in ("app/models/post.rb", "test/models/post_test.rb", "app/views/posts/index.html.erb"):
            os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
            open(os.path.join(root, rel), "w").close()
        output = ("      invoke  active_record\n      create    db/migrate/2024_create_posts.rb\n"
                  "      create    app/models/post.rb\n      invoke    test_unit\n"
                  "      create      test/models/post_test.rb\n      create    app/views/posts\n"
                  "      create    app/views/posts/index.html.erb\n")
        self.assertEqual(core.generated_files(output, root, [".rb"]),
                         [os.path.join(root, "app/models/post.rb"), os.path.join(root, "test/models/post_test.rb")])
        # Any extension; the migration doesn't exist and is left out.
        self.assertEqual(len(core.generated_files(output, root)), 3)


@unittest.skipIf(WINDOWS, "the fake programs are Python scripts with a #! line")
class FindingTestCase(FakeRails, unittest.TestCase):
    def prefs(self):
        return get_global_prefs()

    def test_rails_version(self):
        _ruby, rails = self.install()
        self.respond({"rails -v": {"stdout": "Rails 7.1.3\n", "stderr": "warning: something\n"}})
        self.assertEqual(core.rails_version(self.prefs(), rails), "7.1.3")
        self.respond({"rails -v": {"stdout": "", "stderr": "boom", "code": 1}})
        with self.assertRaisesRegex(core.RailsError, "Error getting rails version: boom"):
            core.rails_version(self.prefs(), rails)

    def test_no_rails(self):
        with self.assertRaisesRegex(core.RailsError, "Please use Preferences to specify rails location"):
            core.rails_version(self.prefs())

    def test_find_rails_order(self):
        # On PATH only.
        on_path = self.tool("rails")
        self.assertEqual(core.find_rails(self.prefs()), on_path)
        # Beside the Ruby pref's interpreter.
        other_bin = os.path.join(self.tmp, "other", "bin")
        ruby = self.tool("ruby", other_bin)
        beside = self.tool("rails", other_bin)
        self.set_pref(core.RUBY_PREF, ruby)
        self.assertEqual(core.find_rails(self.prefs()), beside)
        # rails.location first.
        chosen = self.tool("rails", os.path.join(self.tmp, "chosen"))
        self.set_pref(core.LOCATION_PREF, chosen)
        self.assertEqual(core.find_rails(self.prefs()), chosen)

    def test_rails_executable_checks(self):
        path, problem = core.rails_executable(self.prefs())
        self.assertIsNone(path)
        self.assertEqual(problem, ("Ruby not found.", "Komodo couldn't find any Ruby executable.", "rubyItem"))
        ruby = self.tool("ruby")
        self.respond({"ruby --version": {"stdout": "ruby 1.8.5 (2006) [i686]\n"}})
        _path, problem = core.rails_executable(self.prefs())
        self.assertEqual(problem[0], "Ruby version 1.8.5 isn't supported by Komodo")
        self.assertIn("at least version 1.8.6, but is currently pointing at version 1.8.5", problem[1])
        self.respond({"ruby --version": {"stdout": "Python 3.12\n"}})
        _path, problem = core.rails_executable(self.prefs())
        self.assertIn("gave unexpected output of Python 3.12", problem[1])
        self.respond({"ruby --version": {"stdout": ""}})
        _path, problem = core.rails_executable(self.prefs())
        self.assertIn("--version' failed to work", problem[1])
        self.respond({"ruby --version": {"stdout": "ruby 3.3.0 (2023-12-25) [x86_64-linux]\n"}})
        _path, problem = core.rails_executable(self.prefs())
        self.assertEqual(problem, ("Rails not found in the currently selected Ruby configuration.",
                                   f"Komodo is currently using the Ruby installation at {os.path.dirname(ruby)}, "
                                   "but Rails isn't installed there.", "RailsSettings"))
        rails = self.tool("rails")
        self.assertEqual(core.rails_executable(self.prefs()), (rails, None))

    def test_ruby_env(self):
        ruby = self.tool("ruby")
        env = core.ruby_env(ruby, self.prefs())
        name, value = next(iter(env.items()))
        self.assertEqual(name.upper(), "PATH")
        self.assertEqual(value.split(os.pathsep)[0], self.bin)
        self.assertEqual(core.ruby_env(None, self.prefs()), {})


@unittest.skipIf(WINDOWS, "the fake programs are Python scripts with a #! line")
class PrefsPageTestCase(FakeRails, unittest.TestCase):
    def setUp(self):
        super().setUp()
        prefs_ui.register_panel()

    def panel(self, prefs=None):
        panel = prefs_panels.Panel(prefs_ui.PANEL_URL)
        self.addCleanup(panel.deleteLater)
        panel.load(prefs or PrefSet())
        return panel, panel._script

    def test_database_paths_complete_file_paths(self):
        _panel, script = self.panel()
        for pref, edit in script.widget.paths.items():
            completer = edit.completer()
            self.assertIsNotNone(completer, pref)
            self.assertEqual(type(completer.model()).__name__, "QFileSystemModel")

    def test_registered_below_ruby_in_both_trees(self):
        ui = prefs_panels.load_ui()
        for tree in ("tree", "project_tree"):
            found = []

            def walk(entries):
                for entry in entries:
                    if entry.get("id") == "rubyItem":
                        found.append([c["id"] for c in entry.get("children") or []])
                    walk(entry.get("children") or [])
            walk(ui[tree])
            self.assertEqual(found, [["RailsSettings"]], tree)
        self.assertIsInstance(self.panel()[1], prefs_ui.RailsPrefsScript)
        self.assertTrue(set(core.PREFS) <= prefs_panels.SUPPORTED_PREFS)

    def test_values_and_changes(self):
        _ruby, rails = self.install(rails_version="6.1.7")
        prefs = PrefSet()
        prefs.set(core.LOCATION_PREF, rails)
        prefs.set(core.DATABASE_PREF, "mysql")
        prefs.set(core.MYSQL_PREF, "/usr/bin/mysql")
        panel, script = self.panel(prefs)
        self.assertEqual(script.widget.location.text(), rails)
        self.assertEqual(script.widget.version.text(), "6.1.7")
        self.assertTrue(script.widget.not_found.isHidden())
        self.assertEqual(script.widget.database.currentText(), "MySQL")
        self.assertEqual(script.widget.deck.currentWidget().objectName(), "railsDBDeck_mysql")
        self.assertEqual(panel.changes(prefs), {})
        script.widget.database.setCurrentIndex(script.widget.database.findData("postgresql"))
        self.assertEqual(script.widget.deck.currentWidget().objectName(), "railsDBDeck_postgresql")
        script.widget.paths[core.POSTGRESQL_PREF].setText("/usr/bin/psql")
        self.assertEqual(panel.changes(prefs), {core.DATABASE_PREF: "postgresql",
                                                core.POSTGRESQL_PREF: "/usr/bin/psql"})

    def test_no_rails_shows_none(self):
        _panel, script = self.panel()
        self.assertEqual(script.widget.location.text(), "")
        self.assertEqual(script.widget.version.text(), "None")
        self.assertFalse(script.widget.not_found.isHidden())

    def test_proposes_rails_beside_ruby(self):
        ruby, rails = self.install()
        prefs = PrefSet()
        prefs.set(core.RUBY_PREF, ruby)
        panel, script = self.panel(prefs)
        self.assertEqual(script.widget.location.text(), rails)
        self.assertEqual(script.widget.version.text(), "7.1.3")
        self.assertEqual(panel.changes(prefs), {core.LOCATION_PREF: rails})

    def test_browse_and_mysql_sibling(self):
        _ruby, rails = self.install()
        mysql_dir = os.path.join(self.tmp, "mysql", "bin")
        mysql = self.tool("mysql", mysql_dir)
        admin = self.tool("mysqladmin", mysql_dir)
        _panel, script = self.panel()
        starts = []
        script.browse_exe = lambda start, title=None: starts.append((start, title)) or rails
        self.assertEqual(script.locate_rails(), rails)
        self.assertEqual(script.widget.version.text(), "7.1.3")
        script.browse_exe = lambda start, title=None: starts.append((start, title)) or mysql
        self.assertEqual(script.browse_to_file(core.MYSQL_PREF), mysql)
        self.assertEqual(starts[-1], ("", "Where is mysql?"))
        # mysqladmin beside it was filled in.
        self.assertEqual(script.widget.paths[core.MYSQLADMIN_PREF].text(), admin)


@unittest.skipIf(WINDOWS, "the fake programs are Python scripts with a #! line")
class MacroApiTestCase(FakeRails, unittest.TestCase):
    """ko.extensions.rails in a userscript without a window: what needs
    no project."""

    def setUp(self):
        super().setUp()
        from qtedit import rails
        rails.ensure_registered()
        self.alerts = []
        self.host = macro_api.MacroHost(run_command=lambda c: None, open_uri=lambda u: None,
                                        toolbox_trees=lambda: [], current_editor=lambda: None,
                                        global_prefs=get_global_prefs())

    def run_js(self, code):
        return js_macros.run(code, macro_api.KomodoAPI(self.host), "test")

    def test_registered(self):
        self.assertIs(js_macros.EXTENSIONS["rails"], RailsExtension)

    def test_functions(self):
        _ruby, rails = self.install(rails_version="5.2.8")
        self.set_pref(core.LOCATION_PREF, rails)
        self.assertTrue(self.run_js(
            "var r = ko.extensions.rails;\n"
            "return r.getRailsVersion() == '5.2.8'"
            " && r.getRailsVersionAsTuple(true)[0] == 5"  # the scaffold tool's `true`
            " && r.getRailsVersionInRange(2, 4) == 4"
            " && r.quote_if_needed('a b') == '\"a b\"'"
            " && r.interpolate('%(x) %*(y)', {x: 'p q', y: 'r s'}) == '\"p q\" r s'"
            " && r.capitalize('model') == 'Model'"
            " && r.bundle.formatStringFromName('Database Xing done', ['creation'], 1) == 'Database creation done'"
            " && r.bundle.GetStringFromName('this') == 'this'"
            " && r.parseConfig('test:\\n  database: t\\n').test.database == 't'"
            " && r.get_path_by_ko_pref('ruby') == " + repr(os.path.join(self.bin, "ruby")) + ";"))

    def test_window_argument_and_errors(self):
        # `window` (the global object) passed along doesn't recurse forever.
        self.assertTrue(self.run_js(
            "try { ko.extensions.rails.generateRailsObject(window, {'.rb': null}, 'model'); }\n"
            "catch (ex) { return String(ex).indexOf('need a Komodo window') >= 0; }\n"
            "return false;"))
        self.assertTrue(self.run_js(
            "try { ko.extensions.rails.noRuby(); }\n"
            "catch (ex) { return ex.message == 'No Komodo pref for Ruby was found'; }"))

    def test_setup_associated_paths_env_fills_the_object(self):
        ruby = self.tool("ruby")
        rake = self.tool("rake")
        self.set_pref(core.RUBY_PREF, ruby)

        class Window:
            def rails(inner):
                from qtedit.rails.actions import RailsController
                return RailsController(inner)
        self.host.parent = Window()
        self.assertTrue(self.run_js(
            "var obj = {base: 'rake', ruby: null, rake: null, env: null};\n"
            "ko.extensions.rails.setup_associated_paths_env(obj);\n"
            f"return obj.rake == {rake!r} && obj.ruby == {ruby!r} && obj.env.indexOf('PATH=' + {self.bin!r}) == 0;"))


class ArgUpdatesTestCase(unittest.TestCase):
    def test_cycles_and_updates(self):
        class Api:
            def fill(self, obj, other):
                return js_macros.ArgUpdates("done", {1: {"x": 1, "y": [1, 2]}})

            def echo(self, value):
                return value
        host = macro_api.MacroHost(run_command=lambda c: None, open_uri=lambda u: None,
                                   toolbox_trees=lambda: [], current_editor=lambda: None, global_prefs=PrefSet())
        js_macros.register_extension("testapi", lambda runner: Api())
        self.addCleanup(js_macros.EXTENSIONS.pop, "testapi", None)
        self.assertTrue(js_macros.run(
            "var a = {}; var b = {keep: true};\n"
            "var r = ko.extensions.testapi.fill(a, b);\n"
            "var c = {n: 1}; c.self = c;\n"
            "var e = ko.extensions.testapi.echo(c);\n"
            "return r == 'done' && b.x == 1 && b.y[1] == 2 && b.keep && a.x === undefined"
            " && e.n == 1 && e.self === null;", macro_api.KomodoAPI(host), "test"))


if __name__ == "__main__":
    unittest.main()

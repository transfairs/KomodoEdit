"""Komodo IDE's Rails module in the main window: the command and its
menu item, Import > Rails Tools, the imported Rails tools run as
userscripts (generators, databases, rake, server, console, plugins,
debugging) and creating a Rails project, with fake ruby, rails, rake and
mysqladmin programs (rails_support)."""
import os
import shutil
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from rails_support import APPLICATION_RB, WINDOWS, FakeRails, wait_for  # noqa: E402

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QMenu  # noqa: E402

from qtedit import keybindings, rails, run  # noqa: E402
from qtedit.prefs import get_global_prefs  # noqa: E402
from qtedit.projects import model as project_model  # noqa: E402
from qtedit.rails import core  # noqa: E402
from qtedit.toolbox import model as toolbox_model, operations as toolbox_ops  # noqa: E402

DATABASE_YML = """default: &default
  adapter: mysql2
  username: root
  password: pw
  host: localhost

development:
  <<: *default
  database: blog_development

test:
  <<: *default
  database: blog_test

production:
  adapter: postgresql
  database: blog_production
"""


@unittest.skipIf(WINDOWS, "the fake programs are Python scripts with a #! line")
class RailsWindowTestCase(FakeRails, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from qtedit.main_window import MainWindow
        self.alerts = []
        self.answers = []
        patcher = mock.patch("qtedit.dialogs.alert",
                             side_effect=lambda prefs, prompt, text=None, title=None, *a, **k:
                             self.alerts.append((prompt, text, title)))
        patcher.start()
        self.addCleanup(patcher.stop)
        for target in ("qtedit.dialogs.custom_buttons", "qtedit.main_window.custom_buttons"):
            patcher = mock.patch(target, side_effect=self._custom_buttons)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch("qtedit.main_window.alert",
                             side_effect=lambda prefs, prompt, text=None, title=None, *a, **k:
                             self.alerts.append((prompt, text, title)))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.window = MainWindow(restore=False)
        self.addCleanup(self._close)
        self.console_runs = []
        runs = self.console_runs

        class ConsoleProcess(run.QProcess):
            """Console windows aren't opened: what they would run is kept."""
            def startDetached(self, *args):  # noqa: N802
                runs.append((self.program(), self.arguments(), self.workingDirectory()))
                return True
        patcher = mock.patch("qtedit.run.QProcess", ConsoleProcess)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _custom_buttons(self, prefs, prompt, buttons, response=None, text=None, title=None, *a, **k):
        self.alerts.append((prompt, text, title))
        return self.answers.pop(0) if self.answers else buttons[0]

    def _close(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def controller(self):
        return self.window.rails()

    def open_project(self, root):
        project = project_model.create_project(os.path.join(root, "blog.komodoproject"), "blog")
        self.window.open_project_path(project.path, skip_recent_open=True)
        return project

    def setup_app(self, version="7.1.3", database_yml=DATABASE_YML):
        ruby, rails_path = self.install(rails_version=version)
        self.set_pref(core.RUBY_PREF, ruby)
        root = self.rails_app(database_yml=database_yml)
        self.open_project(root)
        return root, ruby

    def wait_idle(self):
        self.assertTrue(wait_for(lambda: self.window._runner.process is None and
                                 not self.window._run_pane.running))

    def output(self):
        return self.window._run_pane.view.output_text()

    def import_tools(self):
        destination = self.window.toolbox_import_framework("Rails", os.path.join(self.tmp, "toolbox"))
        self.assertEqual(destination, os.path.join(self.tmp, "toolbox", "Rails"))
        return destination

    def run_tool(self, folder, name):
        tree = toolbox_model.scan_toolbox(folder)
        items = []

        def walk(node):
            items.extend(node.items)
            for sub in node.folders:
                walk(sub)
        walk(tree)
        item = next(i for i in items if i.name == name)
        self.window.run_macro_item(item)

    # -- wiring ------------------------------------------------------------------------

    def test_command_and_menu(self):
        self.assertIn(rails.COMMAND_CREATE_PROJECT, self.window._komodo_commands())
        self.assertEqual(keybindings.descriptions().get(rails.COMMAND_CREATE_PROJECT), rails.DESCRIPTION)
        menu = self.window.menuBar().findChild(QMenu, "menu_project_templates")
        labels = [a.text().replace("&", "") if not a.isSeparator() else "-" for a in menu.actions()]
        self.assertEqual(labels[:2], ["Create Komodo Language", "Create Ruby on Rails Project"])

    def test_import_menu_and_destinations(self):
        menu = QMenu()
        self.addCleanup(menu.deleteLater)
        self.window._fill_toolbox_cog_menu(menu)
        import_menu = next(a.menu() for a in menu.actions() if a.menu() and a.text() == "Import")
        names = [a.objectName() for a in import_menu.actions()]
        self.assertIn("toolbox2ContextMenu_importRailsTools", names)
        self.assertEqual([label for _n, label, _f in toolbox_ops.framework_tools() if _n == "Rails"],
                         ["Rails Tools"])
        # Into a folder.
        target = self.import_tools()
        self.assertTrue(os.path.isfile(os.path.join(target, "Generators", "model.ktf")))
        # From the cog menu with a project open: its toolbox if wanted...
        root = self.rails_app()
        self.open_project(root)
        self.answers = ["OK"]
        result = self.window.toolbox_import_framework("Rails")
        self.assertEqual(result, os.path.join(root, ".komodotools", "Rails"))
        self.assertIn("Install in currently open projects toolbox?", self.alerts[-1][0])
        # ...else the standard toolbox.
        self.answers = ["No"]
        result = self.window.toolbox_import_framework("Rails")
        self.addCleanup(shutil.rmtree, result, True)
        self.assertEqual(result, os.path.join(self.window._toolbox_root, "Rails"))

    # -- the tools ---------------------------------------------------------------------

    def test_generator_tool(self):
        root, ruby = self.setup_app()
        tools = self.import_tools()
        self.respond({"ruby bin/rails generate model": {
            "stdout": "      invoke  active_record\n      create    app/models/post.rb\n"
                      "      create    test/models/post_test.rb\n",
            "files": {"app/models/post.rb": "class Post\nend\n", "test/models/post_test.rb": "\n"}}})
        values = [["Post title:string"]]
        with mock.patch("qtedit.rails.dialogs.ask_values", side_effect=lambda *a, **k: values.pop(0)):
            self.run_tool(tools, "model")
        self.wait_idle()
        self.assertEqual(self.alerts, [])
        call = self.calls("ruby")[-1]
        self.assertEqual(call["args"], ["bin/rails", "generate", "model", "Post", "title:string", "--skip"])
        self.assertEqual(call["cwd"], root)
        self.assertEqual(call["PATH"].split(os.pathsep)[0], os.path.dirname(ruby))
        self.assertTrue(wait_for(lambda: any(
            getattr(e, "filepath", None) == os.path.join(root, "app/models/post.rb")
            for e in self.window._all_code_editors())))

    def test_scaffold_two_values_rails2(self):
        root, _ruby = self.setup_app(version="2.3.18")
        tools = self.import_tools()
        asked = []
        with mock.patch("qtedit.rails.dialogs.ask_values",
                        side_effect=lambda title, prompt, fields, *a: asked.append((title, prompt, fields))
                        or ["Post", "title:string body:text"]):
            self.run_tool(tools, "scaffold")
        self.wait_idle()
        self.assertEqual(asked[0][0], "Please enter values for the scaffold")
        self.assertEqual([f[0] for f in asked[0][2]], ["model:", "list of name:type attributes:"])
        self.assertEqual(self.calls("ruby")[-1]["args"],
                         ["script/generate", "scaffold", "Post", "title:string", "body:text", "--skip"])

    def test_rake_tools(self):
        root, ruby = self.setup_app()
        tools = self.import_tools()
        self.run_tool(tools, "db:migrate")
        self.wait_idle()
        self.run_tool(tools, "Stats")
        self.wait_idle()
        with mock.patch("qtedit.dialogs.prompt", return_value="20240101"):
            self.run_tool(tools, "db:migrate-to-version")
        self.wait_idle()
        with mock.patch("qtedit.dialogs.prompt", return_value=None):  # Cancel
            self.run_tool(tools, "db:migrate-to-version")
        self.wait_idle()
        self.assertEqual([c["args"] for c in self.calls("rake")],
                         [["db:migrate"], ["stats"], ["db:migrate", "VERSION=20240101"]])
        self.assertTrue(all(c["cwd"] == root for c in self.calls("rake")))
        self.assertEqual(self.alerts, [])

    def test_databases(self):
        root, _ruby = self.setup_app()
        admin = self.tool("mysqladmin", os.path.join(self.tmp, "mysql"))
        tools = self.import_tools()
        # Not a database the macros take.
        self.set_pref(core.DATABASE_PREF, "sqlite3")
        self.run_tool(tools, "Create Databases")
        self.assertIn("can't be used with the sqlite3 database", self.alerts[-1][0])
        self.assertIn("Create Databases", self.alerts[-1][0])
        # No database set: the OK / Help / Preferences dialog.
        self.set_pref(core.DATABASE_PREF, "")
        self.alerts.clear()
        self.answers = ["OK"]
        self.run_tool(tools, "Create Databases")
        self.assertEqual(self.alerts[-1][0], "No Rails Database has been set")
        self.assertEqual(self.alerts[-1][2], "Komodo needs more information to finish creation the database")
        # MySQL: mysqladmin browsed for and kept.
        self.set_pref(core.DATABASE_PREF, "mysql")
        self.alerts.clear()
        with mock.patch("qtedit.rails.actions.QFileDialog.getOpenFileName", return_value=(admin, "")):
            self.run_tool(tools, "Create Databases")
        self.assertTrue(wait_for(lambda: "Database creation done" in self.output()))
        self.assertEqual(get_global_prefs().get(core.MYSQLADMIN_PREF), admin)
        calls = self.calls("mysqladmin")
        self.assertEqual([c["args"] for c in calls],
                         [["--user=root", "--host=localhost", "create", "blog_development"],
                          ["--user=root", "--host=localhost", "create", "blog_test"]])
        self.assertEqual({c["MYSQL_PWD"] for c in calls}, {"pw"})
        out = self.output()
        self.assertIn('manually create database "blog_production"', out)
        self.assertNotIn("pw", out.replace("password", ""))
        self.run_tool(tools, "Delete Databases")
        self.assertTrue(wait_for(lambda: "Database deletion done" in self.output()))
        self.assertEqual(self.calls("mysqladmin")[-1]["args"],
                         ["--user=root", "--host=localhost", "--force", "drop", "blog_test"])

    def test_server_and_console_in_a_console(self):
        root, ruby = self.setup_app()
        tools = self.import_tools()
        self.run_tool(tools, "run server")
        self.run_tool(tools, "rails console")
        self.assertEqual(len(self.console_runs), 2, self.alerts)
        for (program, args, cwd), expected in zip(self.console_runs, ("bin/rails server", "bin/rails console")):
            self.assertEqual(cwd, root)
            script = args[-1]
            with open(script) as f:
                text = f.read()
            os.remove(script)
            self.assertIn(f"{ruby} {expected}", text)

    def test_console_rails1_on_macos_irb(self):
        _root, ruby = self.setup_app(version="1.2.6")
        controller = self.controller()
        with mock.patch.object(controller, "open_prefs") as open_prefs:
            self.assertFalse(controller.console(platform="darwin"))
        self.assertIn("can't find a version of irb", self.alerts[-1][0])
        open_prefs.assert_called_once_with("rubyItem")
        irb = self.tool("irb.sh")
        self.assertTrue(controller.console(platform="darwin"))
        script = self.console_runs[-1][1][-1]
        with open(script) as f:
            text = f.read()
        os.remove(script)
        self.assertIn(f"script/console --irb={irb}", text)

    def test_plugins(self):
        _root, _ruby = self.setup_app(version="3.2.22")
        tools = self.import_tools()
        self.run_tool(tools, "will_paginate")
        self.wait_idle()
        self.assertEqual(self.calls("ruby")[-1]["args"],
                         ["script/rails", "plugin", "install", "https://github.com/mislav/will_paginate.git"])
        self.respond({"rails -v": {"stdout": "Rails 7.1.3\n"}})
        self.run_tool(tools, "autocomplete")
        self.assertIn("Rails 5 has no plugins", self.alerts[-1][0])

    def test_debug_rails_app(self):
        root, ruby = self.setup_app()
        tools = self.import_tools()
        with mock.patch.object(type(self.window.debugger()), "launch", return_value=object()) as launch:
            self.run_tool(tools, "debug rails app")
        self.assertEqual(self.alerts, [])
        language, config, _prefs = launch.call_args[0]
        self.assertEqual(language, "Ruby")
        self.assertEqual(config.path, os.path.join(root, "bin/rails"))
        self.assertEqual(config.args, ["server"])
        self.assertEqual(config.cwd, root)
        self.assertEqual(config.interpreter, ruby)

    def test_no_project(self):
        self.install()
        tools = self.import_tools()
        self.run_tool(tools, "Stats")
        self.assertIn("Please open a Rails project", self.alerts[-1][0])

    def test_project_prefs_win(self):
        root, _ruby = self.setup_app()
        self.set_pref(core.MYSQLADMIN_PREF, self.tool("mysqladmin", os.path.join(self.tmp, "mysql")))
        self.window._project_prefs.set(core.DATABASE_PREF, "postgresql")
        self.assertEqual(self.controller().prefs().get(core.DATABASE_PREF), "postgresql")
        # postgresql is one the macros take: its databases are manual steps.
        self.assertTrue(self.controller().manage_databases("create"))
        self.assertTrue(wait_for(lambda: "Database creation done" in self.output()))
        self.assertIn('manually create database "blog_production"', self.output())
        self.assertEqual(len(self.calls("mysqladmin")), 2)

    # -- creating a project ------------------------------------------------------------

    def create(self, project_dir, answers=()):
        self.answers = list(answers)
        with mock.patch("qtedit.main_window.QFileDialog.getSaveFileName",
                        return_value=(os.path.join(project_dir, "blog"), "")):
            return self.window._komodo_commands()[rails.COMMAND_CREATE_PROJECT].run()

    def test_create_project(self):
        ruby, rails_path = self.install()
        self.set_pref(core.RUBY_PREF, ruby)
        project_dir = os.path.join(self.tmp, "work", "blog")
        os.makedirs(project_dir)
        self.respond({"rails new": {"stdout": "      create  app\n",
                                    "files": {"blog/config/application.rb": APPLICATION_RB,
                                              "blog/config/environment.rb": "\n"}}})
        self.create(project_dir)
        self.assertTrue(wait_for(lambda: "The blog project is built" in self.output()))
        call = self.calls("rails")[-1]
        self.assertEqual(call["args"], ["new", project_dir, f"--ruby={ruby}", "--skip", "--database=sqlite3"])
        self.assertEqual(call["cwd"], os.path.dirname(project_dir))
        with open(os.path.join(project_dir, "config", "application.rb")) as f:
            self.assertIn(core.COLORIZE_LINE, f.read())
        self.assertEqual(self.window._project.path, os.path.join(project_dir, "blog.komodoproject"))

    def test_create_project_problems(self):
        ruby, _rails = self.install()
        self.set_pref(core.RUBY_PREF, ruby)
        # A Rails application there already.
        existing = self.rails_app("existing", database_yml=DATABASE_YML)
        self.create(existing)
        self.assertEqual(self.alerts[-1][0], "Doing a partial install in a non-empty directory")
        self.assertIn("won't run `rails new existing'", self.alerts[-1][1])
        # Not an identifier: Cancel stops.
        odd = os.path.join(self.tmp, "my-app")
        os.makedirs(odd)
        self.create(odd, ["Cancel"])
        self.assertEqual(self.alerts[-1][0], "Install here anyway?")
        self.assertEqual([c for c in self.calls("rails") if c["args"][:1] == ["new"]], [])
        # No rails anywhere: the OK / Help / Preferences dialog, Preferences
        # opens the Rails page.
        os.remove(os.path.join(self.bin, "rails"))
        fresh = os.path.join(self.tmp, "fresh")
        os.makedirs(fresh)
        with mock.patch.object(self.window, "open_preferences") as open_preferences:
            self.create(fresh, ["Preferences"])
        self.assertEqual(self.alerts[-1][2], "Rails not found in the currently selected Ruby configuration.")
        open_preferences.assert_called_once_with("RailsSettings")


if __name__ == "__main__":
    unittest.main()

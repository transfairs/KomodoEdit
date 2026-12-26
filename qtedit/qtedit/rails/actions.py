"""What the Rails module does in a window (rails_init.js,
createRailsProject.js and the Rails tools' macros): creating a Rails
project, creating and deleting its databases, the generators, plugins,
rake tasks, the server, the console and debugging the server.

Commands run in the Command Output tab, as Komodo's ko.run.runCommand
ran them, in the Rails project's directory (the current project's, else
the directory above the current file that has config/environment.rb);
the server and the console get a console window of their own.
"""
import os
import re
import sys

from PySide6.QtWidgets import QFileDialog, QInputDialog

from qtedit.rails import core
from qtedit.rails.core import RailsError, string

RAILS_PANEL = core.RAILS_PANEL
RUBY_PANEL = core.RUBY_PANEL


def is_rails_root(path):
    return bool(path) and os.path.isfile(os.path.join(path, "config", "environment.rb"))


class RailsController:
    """The Rails module for one main window. The dialogs go through
    attributes (alert, buttons, ask_values, choose, browse_exe, ok_cancel)
    so they can be replaced."""

    def __init__(self, window):
        self.window = window
        self._mysqladmin = None

    # -- the window ------------------------------------------------------------------

    def prefs(self):
        """The current project's prefs (which inherit the global ones),
        else the global prefs."""
        project_prefs = getattr(self.window, "_project_prefs", None)
        if project_prefs is not None:
            return project_prefs
        from qtedit.prefs import get_global_prefs
        return get_global_prefs()

    def global_prefs(self):
        from qtedit.prefs import get_global_prefs
        return get_global_prefs()

    def root(self, required=True):
        """The Rails project's directory: the current project's base
        directory, else the closest directory above the current file with
        config/environment.rb."""
        project = getattr(self.window, "_project", None)
        if project is not None:
            return project.base_dir
        editor = self.window._editor() if hasattr(self.window, "_editor") else None
        path = getattr(editor, "filepath", None)
        directory = os.path.dirname(os.path.abspath(path)) if path else None
        while directory:
            if is_rails_root(directory):
                return directory
            parent = os.path.dirname(directory)
            directory = parent if parent != directory else None
        if required:
            raise RailsError(string("No Rails project"))
        return None

    def alert(self, prompt, text=None, title=None):
        from qtedit import dialogs
        dialogs.alert(self.global_prefs(), prompt, text, title, parent=self.window)

    def buttons(self, prompt, buttons, title=None):
        from qtedit import dialogs
        return dialogs.custom_buttons(self.global_prefs(), prompt, buttons, buttons[0], None, title,
                                      parent=self.window)

    def ok_cancel(self, prompt, text=None):
        from qtedit import dialogs
        return dialogs.custom_buttons(self.global_prefs(), prompt, ["OK", "Cancel"], "OK", text, None,
                                      parent=self.window)

    def ask_values(self, title, prompt, fields):
        from qtedit.rails import dialogs
        return dialogs.ask_values(title, prompt, fields, self.global_prefs(), self.window)

    def choose(self, title, prompt, items):
        """selectFromList(..., "one"): the item, or None for Cancel."""
        item, ok = QInputDialog.getItem(self.window, title, prompt, items, 0, False)
        return item if ok else None

    def browse_exe(self, start, title):
        path, _ = QFileDialog.getOpenFileName(self.window, title, start or "")
        return path or None

    def open_prefs(self, panel_id):
        """prefs_doGlobalPrefs(panel)."""
        self.window.open_preferences(panel_id)

    def open_help(self):
        from qtedit import help_menu
        help_menu.open_help(core.HELP_PAGE[0], core.HELP_PAGE[1], self.global_prefs())

    def missing_info(self, title, prompt, panel_id):
        """The OK / Help / Preferences dialog of a missing setting."""
        answer = self.buttons(prompt, ["OK", "Help", "Preferences"], title)
        if answer == "Preferences":
            self.open_prefs(panel_id)
        elif answer == "Help":
            self.open_help()
        return answer

    def open_file(self, path):
        self.window.open_file(path)

    def runner(self):
        return self.window._runner

    def append_output(self, text):
        """append_terminal_output: a line of stars and the text at the end
        of the Command Output tab."""
        pane = self.runner().pane
        current = pane.view.output_text()
        prefix = "" if not current or current.endswith("\n") else "\n"
        pane.append(f"{prefix}*************************************\n{text}\n")

    # -- running -----------------------------------------------------------------------

    def run(self, command, cwd=None, env=None, run_in=None, clear=True, on_done=None, name=None):
        """runCommand: `command` (an argument list, or a command line for
        the runner as is) in `cwd` (the Rails project's by default), with
        env ({name: value}, or NAME=VALUE lines) added to the
        environment. on_done(exit code) after a Command Output run. True
        when it started."""
        from qtedit import run
        runner = self.runner()
        if cwd is None:
            cwd = self.root()
        command_text = core.command_line(command) if isinstance(command, (list, tuple)) else command
        env_text = core.env_lines(env) if isinstance(env, dict) else (env or "")
        run_in = run_in or run.OUTPUT_WINDOW
        started = runner.command(command_text, cwd=cwd.replace("%", "%%") if cwd else "", env=env_text,
                                 runIn=run_in, clearOutputWindow=clear, name=name)
        if started and on_done is not None and run_in == run.OUTPUT_WINDOW:
            def finished(code):
                runner.finished.disconnect(finished)
                on_done(code)
            runner.finished.connect(finished)
        return started

    def run_sequence(self, commands, end_note=None, cwd=None):
        """CmdSequenceRunner: (argv, env) pairs one after the other in the
        Command Output tab, then end_note there."""
        commands = list(commands)

        def step(index, clear):
            if index >= len(commands):
                if end_note:
                    self.append_output(end_note)
                return
            argv, env = commands[index]
            self.run(argv, cwd=cwd, env=env, clear=clear, on_done=lambda _code: step(index + 1, False))
        step(0, True)

    # -- Ruby and Rails ----------------------------------------------------------------

    def ruby(self):
        """%(ruby), required (noRuby)."""
        ruby = core.ruby_path(self.prefs())
        if not ruby:
            raise RailsError(string("No Komodo pref for Ruby was found"))
        return ruby

    def ruby_env(self, ruby=None):
        return core.ruby_env(ruby or self.ruby(), self.prefs())

    def rails_version(self, rails_path=None):
        return core.rails_version(self.prefs(), rails_path)

    def version_in_range(self, start=core.MIN_VERSION, end=core.MAX_VERSION, rails_path=None):
        return core.version_in_range(self.rails_version(rails_path), start, end)

    def associated_paths(self, base=None):
        """setup_associated_paths_env: {"ruby", base (e.g. "rake": that
        program of the Ruby installation), "env"}, the paths quoted if
        needed, env the PATH line."""
        ruby = self.ruby()
        result = {"ruby": core.quote_if_needed(ruby)}
        if base:
            program = os.path.join(os.path.dirname(ruby), base)
            result[base] = core.quote_if_needed(core.executable_exists(program) or program)
        result["env"] = core.env_text(self.ruby_env(ruby)) or None
        return result

    def launch_ruby_in_console(self, args):
        """launchRubyAppInConsole: ruby <args> in a console window of its
        own, in the project's directory."""
        from qtedit import run
        ruby = self.ruby()
        return self.run([ruby] + list(args), env=self.ruby_env(ruby), run_in=run.NEW_CONSOLE)

    def rake(self, *task):
        """The rake tools (db:migrate, stats, test:units): the Ruby
        installation's rake, else the first on PATH."""
        ruby = self.ruby()
        rake = core.executable_exists(os.path.join(os.path.dirname(ruby), "rake")) or \
            core.find_on_path("rake", self.prefs()) or os.path.join(os.path.dirname(ruby), "rake")
        return self.run(core.program_argv(rake) + list(task), env=self.ruby_env(ruby))

    def migrate_to_version(self):
        """db:migrate-to-version.ktf: db:migrate, with VERSION=<n> when a
        number is entered."""
        values = self.ask_values("Komodo", string("migrate to which version"), [("", "", None)])
        if values is None:
            return False
        version = values[0].strip()
        task = ["db:migrate"] + ([f"VERSION={version}"] if version.isdigit() else [])
        return self.rake(*task)

    def run_server(self):
        """run server.ktf."""
        return self.launch_ruby_in_console(core.server_args(self.version_in_range()))

    def console(self, platform=None):
        """rails console.ktf: the console in a console window; with Rails 1
        on macOS, script/console with Ruby's irb."""
        version = self.version_in_range(1, core.MAX_VERSION)
        platform = platform or sys.platform
        if version >= 2 or platform != "darwin":
            return self.launch_ruby_in_console(core.console_args(version))
        ruby_dir = os.path.dirname(self.ruby())
        irb = core.find_irb(ruby_dir)
        if irb is None:
            self.alert(string("Sorry cant find a version of irb in the directory", ruby_dir))
            self.open_prefs(RUBY_PANEL)
            return False
        return self.launch_ruby_in_console(["script/console", f"--irb={irb}"])

    def debug_server(self):
        """debug rails app.ktf: the server under the debugger (Ruby's debug
        gem), in a debug session tab."""
        from qtedit.debugger.base import LaunchConfig
        root = self.root()
        ruby = self.ruby()
        args = core.debug_server_args(self.version_in_range())
        config = LaunchConfig(path=os.path.join(root, args[0]), args=args[1:], cwd=root,
                              env=self.ruby_env(ruby), interpreter=ruby)
        return self.window.debugger().launch("Ruby", config, self.prefs())

    # -- plugins and generators --------------------------------------------------------

    def install_plugin(self, plugin):
        """installPlugin: <ruby> script/plugin install <plugin>."""
        ruby = self.ruby()
        args = core.plugin_args(self.version_in_range(), plugin)
        return self.run([ruby] + args, env=self.ruby_env(ruby))

    def generate(self, kind, extensions=None, part_names=None):
        """generateRailsObject: ask for the names, run `rails generate`,
        then open the files it reported (with those extensions)."""
        root = self.root()
        if part_names and len(part_names) == 2:
            values = self.ask_values(string("Please enter values for the X", kind),
                                     f"{kind.capitalize()} values",
                                     [(f"{part_names[0]}:", "", f"rails:{part_names[0]}"),
                                      (f"{part_names[1]}:", "", f"rails:{part_names[1]}")])
            if not values or not values[0].strip():
                return False
        elif part_names:
            values = []
            for part in part_names:
                answer = self.ask_values(string("Please enter a name for the X", part),
                                         f"{kind.capitalize()} {part} name",
                                         [(f"{kind}/{part}", "", f"rails:{part}")])
                if not answer or not answer[0].strip():
                    return False
                values.append(answer[0])
        else:
            answer = self.ask_values(string("Please enter a name for a X", kind), f"{kind.capitalize()} name",
                                     [(kind, "", None)])
            if not answer or not answer[0].strip():
                return False
            values = answer
        from qtedit import shell
        words = [w for value in values for w in shell.split(value)]
        ruby = self.ruby()
        args = core.generate_args(self.version_in_range(), kind, words)

        def opened(_code):
            output = self.runner().pane.view.output_text()
            for path in core.generated_files(output, root, extensions):
                self.open_file(path)
        return self.run([ruby] + args, cwd=root, env=self.ruby_env(ruby), on_done=opened)

    # -- databases ---------------------------------------------------------------------

    def mysqladmin(self):
        """mysqlAdminFinder: rails.mysqladminPath, else one browsed for
        (and kept in that pref)."""
        prefs = self.prefs()
        path = prefs.get(core.MYSQLADMIN_PREF, "") or ""
        if path:
            return path
        path = self.browse_exe(os.path.dirname(prefs.get(core.MYSQL_PREF, "") or ""),
                               string("Where is mysqladmin located"))
        if not path:
            raise RailsError(string("Please specify the location of mysqladmin before continuing"))
        self.global_prefs().set(core.MYSQLADMIN_PREF, path)
        return path

    def manage_databases(self, operation, macro_name=None):
        """manageDatabases: create or delete the project's development,
        test and production databases."""
        gerund = core.OPERATIONS[operation]
        try:
            return self._manage_databases(operation, gerund, macro_name)
        except core.MissingInfoError as exc:
            self.missing_info(string("Komodo needs more information to finish Xing the database", gerund),
                              str(exc), exc.panel_id or RAILS_PANEL)
            return False

    def _manage_databases(self, operation, gerund, macro_name):
        config = core.read_config(self.root())
        preferred = self.prefs().get(core.DATABASE_PREF, "") or ""
        if not preferred:
            raise core.MissingInfoError(string("No Rails Database has been set"), RAILS_PANEL)
        if preferred not in core.SUPPORTED_DATABASES:
            raise RailsError(string("The macro X cant be used with the Y",
                                    macro_name or f"{operation.capitalize()} Databases", preferred))
        commands = []
        notes = []
        admin = None
        for environment in core.ENVIRONMENTS:
            settings = config.get(environment) or {}
            database = settings.get("database")
            if not database:
                notes.append(string("No database specified for type X", environment))
                continue
            adapter = (settings.get("adapter") or "").lower()
            if adapter not in core.MYSQL_ADAPTERS:
                notes.append(string("Sorry youll have to manually X database Y", operation, database,
                                    settings.get("adapter") or "unknown"))
                continue
            admin = admin or self.mysqladmin()
            commands.append(core.mysqladmin_command(admin, settings, operation))
        # After the commands: the first one clears the Command Output tab.
        if commands:
            self.run_sequence(commands, "\n".join(notes + [string("Database Xing done", gerund)]))
        elif notes:
            self.append_output("\n".join(notes))
        return bool(commands)

    # -- creating a project (createRailsProject.js) -------------------------------------

    def create_project(self):
        """runRailsCommand: a new project, then `rails new` in its
        directory, in the Command Output tab."""
        project = self.window.new_project()
        if project is None:
            return False
        project_dir = os.path.dirname(os.path.abspath(project.path))
        dir_name = os.path.basename(project_dir)
        prefs = self.prefs()
        if os.path.exists(core.config_path(project_dir)):
            version = self._version_or_latest(prefs)
            command = core.new_project_command_text(version, dir_name)
            self.alert(string("Doing a partial install in a nonempty directory"),
                       string("The directory X isnt empty", project_dir, command, command,
                              os.path.dirname(project_dir)),
                       string("Rails directory not empty"))
            return False
        if re.search(r"\W", dir_name):
            if self.ok_cancel(string("Install here anyway"),
                              string("This is not a recommended name for a Rails project")) != "OK":
                return False
        rails, problem = core.rails_executable(prefs)
        if rails is None:
            self.missing_info(*problem)
            return False
        database = prefs.get(core.DATABASE_PREF, "") or ""
        if not database:
            database = self.choose(string("Select a database"),
                                   string("Which database do you want to use for this project"),
                                   core.DATABASE_CHOICES)
            if database is None:
                return False
        try:
            version = core.version_in_range(core.rails_version(prefs, rails))
        except RailsError as exc:
            self.alert(str(exc))
            return False
        ruby = core.ruby_path(prefs)
        args = core.new_project_args(version, dir_name, project_dir, ruby, database)
        env = core.ruby_env(ruby, prefs) if ruby else {}

        def built(_code):
            self.append_output(string("The X project is built", dir_name))
            core.update_config_file(project_dir)
            places = getattr(self.window, "_places", None)
            if places is not None:
                places.refresh(project_dir)
        return self.run(core.program_argv(rails) + args, cwd=os.path.dirname(project_dir), env=env, on_done=built)

    @staticmethod
    def _version_or_latest(prefs):
        try:
            return core.version_in_range(core.rails_version(prefs))
        except RailsError:
            return core.MAX_VERSION

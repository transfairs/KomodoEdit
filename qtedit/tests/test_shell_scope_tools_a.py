"""Komodo IDE's Shell scope tool add-ons: pip, gem, composer, cpanm and
ppm (namespaces, their package lists, side toolbar buttons, Initialize
and gem's Gemfile question)."""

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

from qtedit import prefs as prefs_module, shell_scope, toolbar  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.shell_scope import common, composer, cpanm, gem, pip, ppm  # noqa: E402

_app = QApplication.instance() or QApplication([])


class FakePlaces:
    def __init__(self, path):
        self.path = path

    def place(self):
        return self.path


class FakeProject:
    def __init__(self, language):
        self.prefs = PrefSet()
        self.prefs.set("projectLanguage", language)


class FakeWindow:
    def __init__(self, root):
        self._places = FakePlaces(root)
        self._project = None
        self.opened = []
        self.subscopes = []
        window = self

        class Commando:
            def show_subscope(self, scope, *ids):
                window.subscopes.append((scope,) + ids)
        self._commando = Commando()

    def _editor(self):
        return None

    def open_file(self, path):
        self.opened.append(path)


class Response:
    status = 200

    def __init__(self, body):
        self.body = body.encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, *args):
        return self.body


def keys(results):
    return [k for k, _d in shell_scope.entries(results)]


def collect(function, *args):
    got = []
    function(*args, got.append)
    return got[0]


class ToolTestCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(dir=os.environ.get("TMPDIR"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.window = FakeWindow(self.root)
        self.prefs = PrefSet()
        patcher = mock.patch.object(prefs_module, "_global_prefs", self.prefs)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(shell_scope, "_active_window", self.window)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.calls = []
        self.outputs = {}

        def run_tool(program, args, cwd=None, env=None, timeout=None):
            self.calls.append((program, list(args), cwd))
            return self.outputs.get(tuple(args), (0, "", ""))
        patcher = mock.patch.object(common, "run_tool", run_tool)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(toolbar, "_dynamic_changed", lambda: self.calls.append("refresh"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def touch(self, name, text=""):
        path = os.path.join(self.root, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path


class PipTestCase(ToolTestCase):
    def test_namespaces(self):
        for name in ("pip", "pip3"):
            space = pip.namespace(name)
            self.assertEqual(space["command"](), f'"{name}"')
            names = keys(space["results"])
            self.assertEqual(names[:2], ["install", "uninstall"])
            for sub in ("freeze", "list", "show", "search", "wheel", "help"):
                self.assertIn(sub, names)
            self.assertEqual(space["results"]["uninstall"]["command"], "uninstall -y")
            self.assertTrue(all(d.get("description") for d in space["results"].values()))
        self.assertNotIn("Python 2", pip.namespace("pip")["description"])
        self.prefs.set("pip3DefaultInterpreter", "/opt/py 3/bin/pip3")
        self.assertEqual(pip.namespace("pip3")["command"](), '"/opt/py 3/bin/pip3"')

    def test_search_pypi(self):
        body = json.dumps({"info": {"name": "python-dateutil", "summary": "Extensions to datetime",
                                    "version": "2.9.0"}})
        seen = []
        with mock.patch("urllib.request.urlopen", lambda url, timeout: seen.append(url) or Response(body)):
            got = collect(pip.search_install, "pip3", "python-dateutil extra")
        self.assertEqual(got, {"python-dateutil": {"description": "Extensions to datetime (2.9.0)"}})
        self.assertEqual(seen, ["https://pypi.org/pypi/python-dateutil/json"])

        def missing(url, timeout):
            raise OSError("404")
        with mock.patch("urllib.request.urlopen", missing):
            self.assertEqual(collect(pip.search_install, "pip", "nosuchthing"), {})
        with mock.patch("urllib.request.urlopen", lambda url, timeout: self.fail("no query, no request")):
            self.assertEqual(collect(pip.search_install, "pip", ""), {})

    def test_list_installed(self):
        out = '[{"name": "requests", "version": "2.31.0"}, {"name": "zope.interface", "version": "6.2"}]'
        self.outputs[("list", "--format=json", "--disable-pip-version-check")] = (0, out, "")
        got = collect(pip.list_installed, "pip3", "")
        self.assertEqual(got, {"requests": {"description": "2.31.0"}, "zope.interface": {"description": "6.2"}})
        self.assertEqual(self.calls[-1][0], "pip3")
        self.assertEqual(pip.list_installed_from("not json"), {})

    def test_button(self):
        self.assertFalse(pip.is_enabled(self.window))
        self.touch("pyproject.toml")
        self.assertTrue(pip.is_enabled(self.window))
        os.remove(os.path.join(self.root, "pyproject.toml"))
        self.touch("requirements.txt")
        self.assertTrue(pip.is_enabled(self.window))
        items = pip.menu_items(self.window)
        self.assertEqual([i["label"] for i in items], ["Initialize", "Install Package", "Run Command .."])
        items[1]["command"]()
        items[2]["command"]()
        self.assertEqual(self.window.subscopes, [("scope-shell", "pip", "pipinstall"), ("scope-shell", "pip")])
        # Python projects: "pip" (no "pip2" namespace); Python 3 projects: "pip3".
        self.window._project = FakeProject("Python")
        self.assertEqual(pip.pip_suffix(self.window), "")
        self.window._project = FakeProject("Python3")
        self.prefs.set("pip3DefaultInterpreter", "/usr/bin/pip3")
        pip.menu_items(self.window)[1]["command"]()
        self.assertEqual(self.window.subscopes[-1], ("scope-shell", "pip3", "usrbinpip3install"))

    def test_initialize(self):
        target = os.path.join(self.root, "new")
        os.makedirs(target)
        with mock.patch.object(common, "ask_directory", lambda *a: target):
            path = pip.initialize(self.window)
        self.assertEqual(path, os.path.join(target, "requirements.txt"))
        self.assertTrue(os.path.exists(path))
        self.assertEqual(self.window.opened, [path])
        self.assertIn("refresh", self.calls)
        alerts = []
        with mock.patch.object(common, "ask_directory", lambda *a: target), \
                mock.patch.object(pip, "_alert", lambda window, text: alerts.append(text)):
            self.assertIsNone(pip.initialize(self.window))
        self.assertEqual(alerts, ["requirements.txt already exists at " + target])
        with mock.patch.object(common, "ask_directory", lambda *a: None):
            self.assertIsNone(pip.initialize(self.window))


GEM_SEARCH = """
*** REMOTE GEMS ***

rspec (3.13.0)
rspec-core (3.13.0)
rspec-rails (6.1.2)
"""

GEM_LIST = """
*** LOCAL GEMS ***

bigdecimal (default: 3.1.4)
json (2.7.1, default: 2.6.3)
nokogiri (1.16.2 x86_64-linux)
rake (13.1.0, 13.0.6)
"""


class GemTestCase(ToolTestCase):
    def test_namespace(self):
        space = gem.namespace()
        self.assertEqual(space["command"](), '"gem"')
        names = keys(space["results"])
        self.assertEqual(names[:2], ["install", "uninstall"])
        for sub in ("build", "cleanup", "specific_install", "yank", "search", "regenerate_binstubs"):
            self.assertIn(sub, names)
        self.assertEqual(space["results"]["uninstall"]["command"], "uninstall -x")

    def test_search(self):
        self.outputs[("search", "rspec-core")] = (0, GEM_SEARCH, "")
        got = collect(gem.search_install, "rspec-core")
        self.assertEqual(got, {"rspec": {"description": "3.13.0"}, "rspec-core": {"description": "3.13.0"},
                               "rspec-rails": {"description": "6.1.2"}})
        collect(gem.search_install, "")
        self.assertEqual(self.calls[-1][1], ["search", "ruby"])

    def test_list_installed(self):
        self.outputs[("list", "--local")] = (0, GEM_LIST, "")
        got = collect(gem.list_installed, "")
        self.assertEqual(got["bigdecimal"], {"description": "default: 3.1.4", "command": "bigdecimal"})
        self.assertEqual(got["json"], {"description": "2.7.1, default: 2.6.3", "command": "json"})
        self.assertEqual(got["nokogiri"], {"description": "1.16.2 x86_64-linux", "command": "nokogiri"})
        self.assertEqual(got["rake"], {"description": "13.1.0, 13.0.6 (all versions)", "command": ["rake", "--all"]})
        self.assertEqual(got["rake 13.0.6"], {"description": "13.0.6", "command": ["rake", "-v", "13.0.6"]})
        self.assertNotIn("*** LOCAL GEMS ***", got)

    def test_button_and_initialize(self):
        self.assertFalse(gem.is_enabled(self.window))
        self.touch("Gemfile")
        self.assertTrue(gem.is_enabled(self.window))
        items = gem.menu_items(self.window)
        self.assertEqual([i["label"] for i in items], ["Initialize", "Install Package", "Run Command .."])
        items[1]["command"]()
        self.assertEqual(self.window.subscopes[-1], ("scope-shell", "gem", "geminstall"))
        target = os.path.join(self.root, "new")
        os.makedirs(target)
        runs = []
        self.prefs.set("bundleDefaultInterpreter", "/opt/rb/bundle")
        with mock.patch.object(common, "ask_directory", lambda *a: target), \
                mock.patch.object(common, "run_in_hud", lambda w, cmd, cwd, env=None, on_success=None:
                                  runs.append((cmd, cwd, on_success))):
            gem.initialize(self.window)
        self.assertEqual(runs[0][:2], ('"/opt/rb/bundle" init', target))
        with open(os.path.join(target, "Gemfile"), "w") as f:
            f.write("source 'https://rubygems.org'\n")
        runs[0][2]()
        self.assertEqual(self.window.opened, [os.path.join(target, "Gemfile")])

    def test_add_to_gemfile(self):
        self.assertFalse(gem.after_command(['"gem"', "install", "rails"], self.window))  # no Gemfile
        path = self.touch("Gemfile", "source 'https://rubygems.org'\ngem 'rack'")
        asked = []
        with mock.patch.object(gem, "_confirm", lambda w, text: asked.append(text) or True):
            self.assertTrue(gem.after_command(['"gem"', "install", "rails"], self.window))
            self.assertFalse(gem.after_command(["gem", "install", "rack"], self.window))  # listed already
            self.assertFalse(gem.after_command(["gem", "install", "--user-install"], self.window))
            self.assertFalse(gem.after_command(["gem", "list"], self.window))
            self.assertFalse(gem.after_command(["npm", "install", "x"], self.window))
            self.assertTrue(gem.after_command(["gem", "install", "pry", "-v", "1.0"], self.window))
        self.assertEqual(asked, ["Would you like to add rails to your Gemfile?",
                                 "Would you like to add pry to your Gemfile?"])
        with open(path) as f:
            self.assertEqual(f.read(), "source 'https://rubygems.org'\ngem 'rack'\ngem \"rails\"\ngem \"pry\"\n")
        with mock.patch.object(gem, "_confirm", lambda w, text: False):
            self.assertFalse(gem.after_command(["gem", "install", "sinatra"], self.window))
        # The "Don't ask me again" answer is remembered in the donotask prefs.
        self.prefs.set("donotask_" + gem.ADD_TO_GEMFILE_PREF, True)
        self.prefs.set("donotask_action_" + gem.ADD_TO_GEMFILE_PREF, "No")
        self.assertFalse(gem.after_command(["gem", "install", "sinatra"], self.window))

    def test_register_listener(self):
        saved = dict(shell_scope.NAMESPACES)
        self.addCleanup(lambda: (shell_scope.NAMESPACES.clear(), shell_scope.NAMESPACES.update(saved)))
        listeners = shell_scope.scope().after_command
        with mock.patch.object(shell_scope, "inject_interpreter_pref"), \
                mock.patch.object(common, "register_button") as button:
            gem.register()
            gem.register()
        self.addCleanup(lambda: gem._after_command_listener in listeners
                        and listeners.remove(gem._after_command_listener))
        self.assertEqual(listeners.count(gem._after_command_listener), 1)
        self.assertIn("gem", shell_scope.NAMESPACES)
        self.assertEqual(button.call_args[0][:3], ("dynamic-button-gem", "Gem", "trophy4"))


COMPOSER_SEARCH_JSON = json.dumps([
    {"name": "laravel/framework", "description": "The Laravel Framework.", "url": "https://packagist.org/x"},
    {"name": "laravel/laravel", "description": "The skeleton application for the Laravel framework."},
])

COMPOSER_SEARCH_TEXT = """laravel/framework The Laravel Framework.
fuel/laravel ! Abandoned ! An old package
Some notice without a slash
"""

COMPOSER_SHOW_JSON = json.dumps({"installed": [
    {"name": "monolog/monolog", "direct-dependency": True, "version": "3.5.0", "description": "Logs"},
    {"name": "phpunit/phpunit", "version": "10.5.10", "description": "The PHP Unit Testing framework."},
]})


class ComposerTestCase(ToolTestCase):
    def test_namespace(self):
        space = composer.namespace()
        self.assertEqual(space["command"](), '"composer"')
        names = keys(space["results"])
        self.assertEqual(names[:2], ["require", "remove"])
        for sub in ("about", "clear-cache", "dump-autoload", "self-update", "validate", "why-not"):
            self.assertIn(sub, names)

    def test_search(self):
        self.outputs[("search", "--format=json", "laravel/fr", "--no-ansi", "--no-interaction")] = \
            (0, COMPOSER_SEARCH_JSON, "")
        got = collect(composer.search_install, "laravel/fr")
        self.assertEqual(got["laravel/framework"], {"command": "laravel/framework",
                                                    "description": "The Laravel Framework."})
        self.assertEqual(len(got), 2)
        self.assertEqual(composer.search_from(COMPOSER_SEARCH_JSON, 1), {
            "laravel/framework": {"command": "laravel/framework", "description": "The Laravel Framework."}})
        self.assertEqual(composer.search_from(COMPOSER_SEARCH_TEXT), {
            "laravel/framework": {"command": "laravel/framework", "description": "The Laravel Framework."},
            "fuel/laravel": {"command": "fuel/laravel", "description": "An old package"}})
        self.calls.clear()
        self.assertEqual(collect(composer.search_install, ""), {})
        self.assertEqual(self.calls, [])
        # An older composer without --format: the text output.
        self.outputs[("search", "--format=json", "laravel", "--no-ansi", "--no-interaction")] = \
            (1, "", 'The "--format" option does not exist.')
        self.outputs[("search", "laravel", "--no-ansi", "--no-interaction")] = (0, COMPOSER_SEARCH_TEXT, "")
        self.assertIn("fuel/laravel", collect(composer.search_install, "laravel"))

    def test_list_installed(self):
        self.outputs[("show", "--direct", "--format=json", "--no-ansi", "--no-interaction")] = \
            (0, COMPOSER_SHOW_JSON, "")
        got = collect(composer.list_installed, "")
        self.assertEqual(got, {"monolog/monolog": {"command": "monolog/monolog", "description": "3.5.0"},
                               "phpunit/phpunit": {"command": "phpunit/phpunit", "description": "10.5.10"}})
        self.assertEqual(composer.installed_from("monolog/monolog 3.5.0 Sends your logs\n"),
                         {"monolog/monolog": {"command": "monolog/monolog", "description": "3.5.0"}})
        # Nothing installed yet: composer.json's requirements.
        self.outputs.clear()
        self.touch("composer.json", json.dumps({"require": {"php": ">=8.1", "ext-json": "*",
                                                            "guzzlehttp/guzzle": "^7.8"},
                                                "require-dev": {"phpunit/phpunit": "^10"}}))
        got = collect(composer.list_installed, "")
        self.assertEqual(got, {"guzzlehttp/guzzle": {"command": "guzzlehttp/guzzle", "description": "^7.8"},
                               "phpunit/phpunit": {"command": "phpunit/phpunit", "description": "^10"}})

    def test_button_and_initialize(self):
        self.assertFalse(composer.is_enabled(self.window))
        self.touch("composer.json", "{}")
        self.assertTrue(composer.is_enabled(self.window))
        items = composer.menu_items(self.window)
        self.assertEqual([i["label"] for i in items], ["Initialize", "Install Package", "Run Command .."])
        items[1]["command"]()
        self.assertEqual(self.window.subscopes[-1], ("scope-shell", "composer", "composerrequire"))
        target = os.path.join(self.root, "new")
        os.makedirs(target)
        runs, alerts = [], []
        hud = mock.patch.object(common, "run_in_hud", lambda w, cmd, cwd, env=None, on_success=None:
                                runs.append((cmd, cwd, on_success)))
        with mock.patch.object(common, "ask_directory", lambda *a: target), hud, \
                mock.patch.object(composer, "_alert", lambda w, text: alerts.append(text)):
            with mock.patch.object(composer, "ask_name", lambda w: 'acme/x"; rm -rf ~; "'):
                self.assertIsNone(composer.initialize(self.window))
            with mock.patch.object(composer, "ask_name", lambda w: None):
                self.assertIsNone(composer.initialize(self.window))
            with mock.patch.object(composer, "ask_name", lambda w: " acme/hello-world "):
                composer.initialize(self.window)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(runs[0][:2], ('"composer" init -n --name acme/hello-world', target))
        with open(os.path.join(target, "composer.json"), "w") as f:
            f.write("{}")
        runs[0][2]()
        self.assertEqual(self.window.opened, [os.path.join(target, "composer.json")])


CPAN_LIST = """Moose\t2.2207
Moose::Role\t2.2207
Some::Module\tundef
Loading internal logger. Log::Log4perl recommended for better logging
"""


class CpanmTestCase(ToolTestCase):
    def test_namespace(self):
        space = cpanm.namespace()
        self.assertEqual(space["command"](), '"cpanm"')
        self.assertEqual(keys(space["results"]), ["install", "uninstall"])
        self.assertEqual(space["results"]["install"]["command"], "")
        self.assertEqual(space["results"]["uninstall"]["command"], "--uninstall")

    def test_search(self):
        body = json.dumps({"suggestions": [
            {"name": "Moose::Role", "author": "ETHER", "release": "Moose-2.2207", "distribution": "Moose"},
            {"name": "MooseX::Types", "author": "ETHER", "distribution": "MooseX-Types"},
        ]})
        seen = []
        with mock.patch("urllib.request.urlopen", lambda url, timeout: seen.append(url) or Response(body)):
            got = collect(cpanm.search_install, "Moose::Role")
        self.assertEqual(got, {"Moose::Role": {"description": "Moose-2.2207 (ETHER)"},
                               "MooseX::Types": {"description": "MooseX-Types (ETHER)"}})
        self.assertEqual(seen, [cpanm.SEARCH_URL.format("Moose%3A%3ARole")])

        def broken(url, timeout):
            raise OSError("down")
        with mock.patch("urllib.request.urlopen", broken):
            self.assertEqual(collect(cpanm.search_install, ""), {})

    def test_list_installed(self):
        self.outputs[("-l",)] = (0, CPAN_LIST, "")
        self.prefs.set("cpanDefaultInterpreter", "/opt/perl/bin/cpan")
        got = collect(cpanm.list_installed, "")
        self.assertEqual(got, {"Moose": {"description": "2.2207"}, "Moose::Role": {"description": "2.2207"},
                               "Some::Module": {"description": "undef"}})
        self.assertEqual(self.calls[-1][0], "/opt/perl/bin/cpan")

    def test_button_and_initialize(self):
        self.assertFalse(cpanm.is_enabled(self.window))
        items = cpanm.menu_items(self.window)
        self.assertEqual([i["label"] for i in items], ["Initialize", "Install Package", "Run Command .."])
        items[1]["command"]()
        self.assertEqual(self.window.subscopes[-1], ("scope-shell", "cpanm", "cpanminstall"))
        with mock.patch.object(common, "ask_directory", lambda *a: self.root):
            path = cpanm.initialize(self.window)
        self.assertEqual(path, os.path.join(self.root, "cpanfile"))
        self.assertTrue(cpanm.is_enabled(self.window))
        with open(path, "w") as f:
            f.write("requires 'Moose';\n")
        with mock.patch.object(common, "ask_directory", lambda *a: self.root):
            cpanm.initialize(self.window)  # kept as it is
        with open(path) as f:
            self.assertEqual(f.read(), "requires 'Moose';\n")
        self.assertEqual(self.window.opened, [path, path])


PPM_SEARCH = """Downloading ActiveState Package Repository packlist...done
 1: Moose 2.2011
 2: Moose-Autobox 0.16
 3: MooseX-Types 0.50
"""

PPM_LIST = """+-----------------+---------+-------+
| package         | version | files |
+-----------------+---------+-------+
| Moose           | 2.2011  |   210 |
| Try-Tiny        | 0.30    |     4 |
+-----------------+---------+-------+
(2 packages installed)
"""


class PpmTestCase(ToolTestCase):
    def test_namespace(self):
        space = ppm.namespace()
        self.assertEqual(space["command"](), '"ppm"')
        names = keys(space["results"])
        self.assertEqual(names[:4], ["install", "uninstall", "area", "repo"])
        self.assertIn("suggest", space["results"][3]["results"])
        self.assertNotIn("sugges", space["results"][3]["results"])
        for sub in ppm.COMMANDS:
            self.assertIn(sub, names)

    def test_lists(self):
        self.outputs[("search", "Moose")] = (0, PPM_SEARCH, "")
        got = collect(ppm.search_install, "Moose")
        self.assertEqual(got, {"Moose": {"description": "2.2011"}, "Moose-Autobox": {"description": "0.16"},
                               "MooseX-Types": {"description": "0.50"}})
        self.assertEqual(len(ppm.search_from(PPM_SEARCH, 2)), 2)
        self.prefs.set("commando_search_max_results", 1)
        self.assertEqual(list(collect(ppm.search_install, "Moose")), ["Moose"])
        collect(ppm.search_install, "")
        self.assertEqual(self.calls[-1][1], ["search", "perl"])
        self.outputs[("list",)] = (0, PPM_LIST, "")
        self.assertEqual(collect(ppm.list_installed, ""), {"Moose": {"description": "2.2011"},
                                                           "Try-Tiny": {"description": "0.30"}})


class RegisterTestCase(ToolTestCase):
    def test_register(self):
        saved = dict(shell_scope.NAMESPACES)
        self.addCleanup(lambda: (shell_scope.NAMESPACES.clear(), shell_scope.NAMESPACES.update(saved)))
        listeners = shell_scope.scope().after_command
        self.addCleanup(lambda: gem._after_command_listener in listeners
                        and listeners.remove(gem._after_command_listener))
        with mock.patch.object(shell_scope, "inject_interpreter_pref") as inject, \
                mock.patch.object(common, "register_button") as button:
            for module in (pip, gem, composer, cpanm, ppm):
                module.register()
        for name in ("pip", "pip3", "gem", "composer", "cpanm", "ppm"):
            self.assertIn(name, shell_scope.NAMESPACES)
        self.assertEqual([c[0] for c in inject.call_args_list], [
            ("python", "defaultPythonInterpreterGroupBox", "pipDefaultInterpreter", "Pip Location"),
            ("python3", "defaultPython3InterpreterGroupBox", "pip3DefaultInterpreter", "Pip Location"),
            ("ruby", "defaultRubyInterpreterGroupBox", "bundleDefaultInterpreter", "Bundle Location"),
            ("ruby", "defaultRubyInterpreterGroupBox", "gemDefaultInterpreter", "Gem Location"),
            ("php", "defaultPHPInterpreterGroupBox", "composerDefaultInterpreter", "Composer Location"),
            ("perl", "defaultPerlInterpreterGroupBox", "cpanmDefaultInterpreter", "cpanm Location"),
            ("perl", "defaultPerlInterpreterGroupBox", "cpanDefaultInterpreter", "cpan Location"),
            ("perl", "defaultPerlInterpreterGroupBox", "ppmDefaultInterpreter", "PPM Location"),
        ])
        self.assertEqual([c[0][:3] for c in button.call_args_list], [
            ("dynamic-button-pip", "Pip", "python"),
            ("dynamic-button-gem", "Gem", "trophy4"),
            ("dynamic-button-composer", "Composer", "php"),
            ("dynamic-button-cpanm", "Cpanm", "perl"),
        ])


if __name__ == "__main__":
    unittest.main()

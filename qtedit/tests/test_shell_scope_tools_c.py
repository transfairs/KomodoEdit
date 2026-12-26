"""The Shell scope's Docker, Vagrant, Cordova, PhoneGap and State Tool
namespaces: their subcommands, the lists read from the tools' output,
the side toolbar buttons and Create."""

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
from qtedit.shell_scope import common, cordova, docker, phonegap, state, vagrant  # noqa: E402

_app = QApplication.instance() or QApplication([])


class FakePlaces:
    def __init__(self, path):
        self.path = path

    def place(self):
        return self.path


class FakeWindow:
    def __init__(self, root):
        self._project = None
        self._places = FakePlaces(root)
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


def names(subset):
    return [k for k, _d in shell_scope.entries(subset)]


def collect(listing, query=""):
    got = []
    listing(query, got.append)
    return got[0]


class ToolTestCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(dir=os.environ.get("TMPDIR"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.window = FakeWindow(self.root)
        patcher = mock.patch.object(shell_scope, "active_window", lambda: self.window)
        patcher.start()
        self.addCleanup(patcher.stop)
        # The tools' locations are their defaults: no user prefs are read.
        prefs_patch = mock.patch.object(common, "file_pref", lambda window, name, default: default)
        prefs_patch.start()
        self.addCleanup(prefs_patch.stop)
        # A PrefSet of its own, not a stand-in function: a module first
        # imported meanwhile would keep the stand-in for good.
        from qtedit import prefs as prefs_module
        global_patch = mock.patch.object(prefs_module, "_global_prefs", prefs_module.PrefSet())
        global_patch.start()
        self.addCleanup(global_patch.stop)
        self.calls = []

    def registered(self, register, namespaces, buttons=()):
        """register(), its namespaces and buttons taken away again."""
        register()
        for name in namespaces:
            self.addCleanup(shell_scope.unregister_namespace, name)
        for button in buttons:
            self.addCleanup(toolbar.unregister_dynamic, button)

    def fake_tool(self, outputs, code=0):
        """common.run_tool answering by the first argument(s)."""
        def run(program, args, cwd=None, env=None, timeout=None):
            self.calls.append((program, list(args), cwd, env))
            for key, out in outputs.items():
                if list(args[:len(key)]) == list(key):
                    return code, out, ""
            return 1, "", "unknown"
        return mock.patch.object(common, "run_tool", run)


class FakeResponse:
    status = 200

    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, *args):
        return self.body


# -- Docker -----------------------------------------------------------------

PS_OUT = "\n".join(json.dumps(r) for r in [
    {"Command": "\"nginx -g\"", "ID": "3f4a5b6c7d8e", "Image": "nginx:latest", "Names": "web",
     "State": "running", "Status": "Up 2 hours"},
    {"ID": "aa11bb22cc33dd44", "Image": "postgres:16", "Names": "db,web/database",
     "State": "exited", "Status": "Exited (0) 3 days ago"},
    {"ID": "ffee00112233", "Image": "alpine", "Names": "old", "Status": "Up 5 minutes"},
]) + "\n"

IMAGES_OUT = "\n".join(json.dumps(r) for r in [
    {"Repository": "nginx", "Tag": "latest", "ID": "a8758716bb6a", "Size": "192MB"},
    {"Repository": "<none>", "Tag": "<none>", "ID": "0123456789ab"},
    {"Repository": "<none>", "Tag": "<none>", "ID": "ba9876543210"},
])


class DockerTestCase(ToolTestCase):
    def test_namespace(self):
        space = docker.namespace()
        self.assertEqual(space["command"](), "docker")
        results = space["results"]
        self.assertEqual(len(results), 40)
        self.assertEqual(results["attach"]["command"], ["attach", ":ot"])
        self.assertEqual(results["wait"]["command"], ["wait", ":ot"])
        self.assertIs(results["logs"]["results"], docker.list_containers)
        self.assertIs(results["run"]["results"], docker.list_images)
        self.assertIn("rmi", results["help"]["results"])
        self.assertEqual(results["ps"]["description"], "List containers")
        self.assertEqual(results["tag"]["placeholder"], "[OPTIONS] IMAGE[:TAG] [REGISTRYHOST/][USERNAME/]NAME[:TAG]")
        with mock.patch.object(common, "tool", lambda *a: "/opt/my docker/docker"):
            self.assertEqual(space["command"](), '"/opt/my docker/docker"')

    def test_containers(self):
        with self.fake_tool({("ps",): PS_OUT}):
            got = collect(docker.list_containers)
        self.assertEqual(self.calls[0][1], ["ps", "-a", "--format", "{{json .}}"])
        self.assertEqual(got["web (nginx:latest)"], {"command": "3f4a5b6c7d8e",
                                                     "description": "3f4a5b6c7d8e, Up 2 hours",
                                                     "data": {"running": True}})
        self.assertEqual(got["db (postgres:16)"]["command"], "aa11bb22cc33")
        self.assertFalse(got["db (postgres:16)"]["data"]["running"])
        self.assertTrue(got["old (alpine)"]["data"]["running"])

    def test_podman_json(self):
        out = json.dumps([{"Id": "abcdef0123456789", "Names": ["box"], "Image": "fedora", "State": "running"}])
        self.assertEqual(docker.containers_from(out)["box (fedora)"]["command"], "abcdef012345")

    def test_images(self):
        with self.fake_tool({("images",): IMAGES_OUT}):
            got = collect(docker.list_images)
        self.assertEqual(self.calls[0][1], ["images", "--format", "{{json .}}"])
        self.assertEqual(got["nginx:latest"], {"command": "a8758716bb6a", "description": "a8758716bb6a"})
        self.assertIn("<none>:<none> (0123456789ab)", got)
        self.assertIn("<none>:<none> (ba9876543210)", got)
        self.assertEqual(docker.images_from("Cannot connect to the Docker daemon"), {})

    def test_cp_parser(self):
        shell = docker.cp_parser({"command": "/usr/bin/docker cp my-app_1: /etc/hosts ."})
        self.assertEqual(shell["command"], "/usr/bin/docker cp my-app_1:/etc/hosts .")

    def test_register(self):
        self.registered(docker.register, ["docker"])
        self.assertIn("docker", shell_scope.NAMESPACES)
        self.assertIn(docker.PREF, shell_scope.PREF_PANELS)
        self.assertEqual(shell_scope.PREF_PANELS[docker.PREF][:2], ("environ", "environ-prefs-groupbox"))


# -- Vagrant ----------------------------------------------------------------

BOX_LIST = """generic/ubuntu2204 (libvirt, 4.3.12, (amd64))
ubuntu/jammy64     (virtualbox, 20240301.0.0)
ubuntu/jammy64     (virtualbox, 20230101.0.0)
"""

PLUGIN_LIST = """vagrant-libvirt (0.12.2, global)
  - Version Constraint: > 0
vagrant-vbguest (0.32.0, global)
"""

GLOBAL_STATUS = """id       name    provider   state       directory
-----------------------------------------------------------------------------
a1b2c3d  default virtualbox running     /home/user/project
e4f5a6b  web     libvirt    not created /home/user/my project

The above shows information about all known Vagrant environments
on this machine. This data is cached and may not be completely
up-to-date (use "vagrant global-status --prune" to prune invalid
entries). To interact with any of the machines, you can go to that
directory and run Vagrant, or you can use the ID directly with
Vagrant commands from any directory. For example:
"vagrant destroy 1a2b3c4d"
"""

GLOBAL_STATUS_EMPTY = """id       name   provider   state   directory
--------------------------------------------------------------------
There are no active Vagrant environments on this computer! Or,
you haven't destroyed and recreated Vagrant environments that were
started with an older version of Vagrant.
"""


class VagrantTestCase(ToolTestCase):
    def setUp(self):
        super().setUp()
        vagrant._box_cache.clear()
        vagrant._plugin_cache.clear()

    def test_namespace(self):
        space = vagrant.namespace()
        self.assertEqual(space["command"](), "vagrant")
        results = space["results"]
        self.assertEqual(sorted(results["box"]["results"]),
                         ["add", "list", "outdated", "remove", "repackage", "update"])
        self.assertEqual(sorted(results["plugin"]["results"]), ["install", "license", "list", "uninstall", "update"])
        self.assertIs(results["ssh"]["results"], vagrant.list_environments)
        self.assertEqual(results["ssh"]["command"], ["ssh", ":ot"])
        self.assertIs(results["init"]["results"], vagrant.list_available_boxes)
        self.assertIn("global-status", results)
        self.assertEqual(len(results), 20)

    def test_boxes_and_plugins(self):
        with self.fake_tool({("box", "list"): BOX_LIST, ("plugin", "list"): PLUGIN_LIST}):
            boxes = collect(vagrant.list_boxes)
            versions = collect(vagrant.list_box_versions)
            plugins = collect(vagrant.list_plugins)
        self.assertEqual(list(boxes), ["generic/ubuntu2204", "ubuntu/jammy64"])
        self.assertEqual(boxes["generic/ubuntu2204"]["description"], "libvirt, 4.3.12, (amd64)")
        self.assertEqual(boxes["ubuntu/jammy64"]["description"],
                         "virtualbox, 20240301.0.0; virtualbox, 20230101.0.0")
        self.assertEqual(versions["ubuntu/jammy64 (virtualbox, 20230101.0.0)"]["command"],
                         "ubuntu/jammy64 virtualbox 20230101.0.0")
        self.assertEqual(plugins, {"vagrant-libvirt": {"description": "0.12.2, global"},
                                   "vagrant-vbguest": {"description": "0.32.0, global"}})
        self.assertEqual(vagrant.items_from("There are no installed boxes! Use `vagrant box add` to add some."), {})

    def test_machines(self):
        with self.fake_tool({("global-status",): GLOBAL_STATUS}):
            got = collect(vagrant.list_environments)
        self.assertEqual(list(got), ["a1b2c3d", "e4f5a6b (web)"])
        self.assertEqual(got["a1b2c3d"]["command"], "a1b2c3d")
        self.assertEqual(got["a1b2c3d"]["description"], "/home/user/project")
        self.assertTrue(got["a1b2c3d"]["data"]["running"])
        self.assertEqual(got["e4f5a6b (web)"]["description"], "/home/user/my project")
        self.assertEqual(got["e4f5a6b (web)"]["data"]["state"], "not created")
        self.assertFalse(got["e4f5a6b (web)"]["data"]["running"])
        self.assertEqual(vagrant.machines_from(GLOBAL_STATUS_EMPTY), {})

    def test_available_boxes(self):
        body = json.dumps({"boxes": [{"tag": "hashicorp/bionic64", "short_description": "Ubuntu 18.04"},
                                     {"username": "generic", "name": "alpine38", "short_description": None}]})
        seen = []
        with mock.patch("urllib.request.urlopen",
                        lambda url, timeout: seen.append(url) or FakeResponse(body.encode())):
            got = collect(vagrant.list_available_boxes, "ubuntu 22")
            again = collect(vagrant.list_available_boxes, "ubuntu")
        self.assertEqual(got, {"hashicorp/bionic64": {"command": "hashicorp/bionic64", "description": "Ubuntu 18.04"},
                               "generic/alpine38": {"command": "generic/alpine38", "description": ""}})
        self.assertIs(again, got)
        self.assertEqual(len(seen), 1)
        self.assertIn("q=ubuntu", seen[0])

    def test_available_plugins(self):
        body = json.dumps([{"name": "vagrant-libvirt", "info": " libvirt provider "},
                           {"name": "libvirt-ruby", "info": "not a plugin"}])
        seen = []
        with mock.patch("urllib.request.urlopen",
                        lambda url, timeout: seen.append(url) or FakeResponse(body.encode())):
            got = collect(vagrant.list_available_plugins, "vagrant-lib")
        self.assertEqual(got, {"vagrant-libvirt": {"description": "libvirt provider"}})
        self.assertIn("query=vagrant-lib", seen[0])

    def test_offline(self):
        def fail(url, timeout):
            raise OSError("offline")
        with mock.patch("urllib.request.urlopen", fail):
            self.assertEqual(collect(vagrant.list_available_boxes), {})
            self.assertEqual(collect(vagrant.list_available_plugins), {})
        self.assertEqual(vagrant._box_cache, {})


# -- Cordova and PhoneGap ---------------------------------------------------

PLATFORMS_NEW = """Installed platforms:
  android 12.0.1
  ios 7.0.1
Available platforms:
  browser ^7.0.0
  electron ^4.0.0
"""

PLATFORMS_OLD = """Installed platforms: android 4.1.1, ios 3.8.0
Available platforms: amazon-fireos, blackberry10, browser, firefoxos, windows, wp8
"""

PLATFORMS_PHONEGAP = """[phonegap] executing 'cordova platform list'...
Installed platforms:
  android 6.2.3
Available platforms:
  blackberry10 ~3.8.0 (deprecated)
  ios ~4.4.0
[phonegap] completed 'cordova platform list'
"""

PLUGINS = """cordova-plugin-device 2.1.0 "Device"
cordova-plugin-file-transfer 1.7.1 "File Transfer"
"""

TARGETS = """Available android devices:
emulator-5554
Available android virtual devices:
Pixel_3a_API_30
Available iOS simulators:
iPhone-12, 14.4
"""


class CordovaTestCase(ToolTestCase):
    def test_namespace(self):
        space = cordova.namespace()
        self.assertEqual(space["command"](), "cordova")
        results = space["results"]
        self.assertEqual(sorted(results), sorted(["create", "help", "build", "emulate", "info", "requirements",
                                                  "platform", "plugin", "prepare", "compile", "clean", "run",
                                                  "serve"]))
        self.assertIs(results["platform"]["results"]["add"]["results"], cordova.list_available_platforms)
        self.assertIs(results["platform"]["results"]["remove"]["results"], cordova.list_installed_platforms)
        self.assertIs(results["plugin"]["results"]["remove"]["results"], cordova.list_plugins)
        self.assertIs(results["run"]["results"], cordova.list_targets)
        self.assertIn("search", results["plugin"]["results"])

    def test_platforms(self):
        self.assertEqual(cordova.platforms_from(PLATFORMS_NEW, "installed"),
                         {"android": {"description": "12.0.1"}, "ios": {"description": "7.0.1"}})
        self.assertEqual(list(cordova.platforms_from(PLATFORMS_NEW, "available")), ["browser", "electron"])
        self.assertEqual(cordova.platforms_from(PLATFORMS_OLD, "installed"),
                         {"android": {"description": "4.1.1"}, "ios": {"description": "3.8.0"}})
        self.assertEqual(len(cordova.platforms_from(PLATFORMS_OLD, "available")), 6)
        self.assertEqual(cordova.platforms_from(PLATFORMS_PHONEGAP, "available")["ios"], {"description": "~4.4.0"})
        with self.fake_tool({("platform", "list"): PLATFORMS_NEW}):
            self.assertEqual(list(collect(cordova.list_installed_platforms)), ["android", "ios"])
        self.assertEqual(self.calls[0][0], "cordova")

    def test_plugins_and_targets(self):
        self.assertEqual(cordova.plugins_from(PLUGINS), {
            "Device": {"description": "cordova-plugin-device 2.1.0", "command": "cordova-plugin-device"},
            "File Transfer": {"description": "cordova-plugin-file-transfer 1.7.1",
                              "command": "cordova-plugin-file-transfer"}})
        self.assertEqual(cordova.plugins_from("No plugins added. Use `cordova plugin add <plugin>`."), {})
        with self.fake_tool({("run", "--list"): TARGETS}):
            targets = collect(cordova.list_targets)
        self.assertEqual(targets["emulator-5554"],
                         {"description": "android device", "command": "--target=emulator-5554"})
        self.assertEqual(targets["Pixel_3a_API_30"]["description"], "android virtual device")
        self.assertEqual(targets["iPhone-12"], {"description": "iOS simulator, 14.4", "command": "--target=iPhone-12"})

    def write(self, name, text):
        path = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def test_button(self):
        self.assertFalse(cordova.is_enabled(self.window))
        self.write("config.xml", '<widget xmlns="http://www.w3.org/ns/widgets" '
                                 'xmlns:cdv="http://cordova.apache.org/ns/1.0" id="io.x"></widget>')
        self.assertTrue(cordova.is_enabled(self.window))
        self.assertFalse(phonegap.is_enabled(self.window))
        self.assertEqual([i["label"] for i in cordova.menu_items(self.window)], ["Run Command .."])
        self.write("platforms/platforms.json", '{"android": "12.0.1", "ios": "7.0.1"}')
        items = cordova.menu_items(self.window)
        self.assertEqual([i["label"] if i else None for i in items],
                         ["Run Command ..", None, "Emulate android", "Emulate ios", None, "Run android", "Run ios",
                          None, "Build android", "Build ios"])
        items[6]["command"]()
        self.assertEqual(self.window.ran[-1], ("cordova run ios", {"cwd": self.root}))
        shown = []
        with mock.patch.object(common, "show_subscope", lambda window, *ids: shown.append(ids)):
            items[0]["command"]()
        self.assertEqual(shown, [("cordova",)])
        self.window._places.path = None
        self.assertFalse(cordova.is_enabled(self.window))

    def test_installed_from_package_json_and_folder(self):
        self.write("package.json", '{"cordova": {"platforms": ["browser"]}}')
        self.assertEqual(cordova.installed_platforms_in(self.root), ["browser"])
        os.remove(os.path.join(self.root, "package.json"))
        os.makedirs(os.path.join(self.root, "platforms", "android"))
        self.assertEqual(cordova.installed_platforms_in(self.root), ["android"])
        self.assertEqual(cordova.installed_platforms_in(None), [])

    def test_create(self):
        items = cordova.initialize_menu_items(self.window)
        self.assertEqual([i["label"] for i in items], ["Create", "Run Command .."])
        target = os.path.join(self.root, "new", "app")
        runs = []

        def hud(window, command, cwd, env=None, on_success=None):
            runs.append((command, cwd))
            self.write("new/app/config.xml", "<widget/>")
            on_success()
        with mock.patch.object(cordova, "ask_project",
                               lambda *a: {"id": "io.ex.app", "name": 'My "App"', "path": target}), \
                mock.patch.object(common, "run_in_hud", hud):
            items[0]["command"]()
        self.assertEqual(runs, [(f'cordova create "{target}" io.ex.app "My \\"App\\""', self.root)])
        self.assertEqual(self.window.opened, [os.path.join(target, "config.xml")])
        with mock.patch.object(cordova, "ask_project", lambda *a: None), \
                mock.patch.object(common, "run_in_hud", hud):
            self.assertIsNone(cordova.create_project(self.window))
        self.assertEqual(len(runs), 1)
        command, _path, parent = cordova.create_command("cordova", {"id": "", "name": "x", "path": target})
        self.assertEqual(command, f'cordova create "{target}"')

    def test_register(self):
        self.registered(cordova.register, ["cordova"], [cordova.BUTTON_ID])
        self.registered(phonegap.register, ["phonegap"], [phonegap.BUTTON_ID])
        buttons = {b.id: b for b in toolbar.DYNAMIC}
        self.assertEqual((buttons[cordova.BUTTON_ID].group, buttons[cordova.BUTTON_ID].ordinal), ("buildSystems", 500))
        self.assertEqual(buttons[phonegap.BUTTON_ID].ordinal, 400)
        self.assertEqual(buttons[phonegap.BUTTON_ID].icon, "phonegap")
        self.assertIs(buttons[cordova.BUTTON_ID].menuitems_initialize, cordova.initialize_menu_items)
        self.assertIn("phonegap", shell_scope.NAMESPACES)
        self.assertIn(phonegap.PREF, shell_scope.PREF_PANELS)


class PhoneGapTestCase(ToolTestCase):
    def test_namespace(self):
        space = phonegap.namespace()
        self.assertEqual(space["command"](), "phonegap")
        results = space["results"]
        self.assertNotIn("requirements", results)
        self.assertNotIn("search", results["plugin"]["results"])
        self.assertEqual(sorted(results["remote"]["results"]), ["build", "install", "login", "logout", "run"])
        self.assertEqual(results["remote"]["results"]["login"]["command"], ["login", ":ot"])
        self.assertIs(results["run"]["results"], phonegap.list_installed_platforms)
        self.assertEqual(sorted(results["template"]["results"]), ["list", "search"])

    def test_lists_and_menu(self):
        with self.fake_tool({("platform", "list"): PLATFORMS_PHONEGAP, ("plugin", "list"): PLUGINS}):
            self.assertEqual(collect(phonegap.list_installed_platforms), {"android": {"description": "6.2.3"}})
            self.assertEqual(list(collect(phonegap.list_available_platforms)), ["blackberry10", "ios"])
            self.assertIn("Device", collect(phonegap.list_plugins))
        self.assertEqual({c[0] for c in self.calls}, {"phonegap"})
        with open(os.path.join(self.root, "config.xml"), "w") as f:
            f.write('<widget xmlns:gap="http://phonegap.com/ns/1.0"/>')
        os.makedirs(os.path.join(self.root, "platforms", "android"))
        self.assertTrue(phonegap.is_enabled(self.window))
        items = phonegap.menu_items(self.window)
        self.assertEqual([i["label"] if i else None for i in items],
                         ["Run Command ..", None, "Emulate android", None, "Run android", None, "Build android"])
        items[-1]["command"]()
        self.assertEqual(self.window.ran[-1][0], "phonegap build android")

    def test_create(self):
        runs = []
        target = os.path.join(self.root, "gap")
        with mock.patch.object(cordova, "ask_project", lambda *a: {"id": "", "name": "", "path": target}), \
                mock.patch.object(common, "run_in_hud",
                                  lambda window, command, cwd, env=None, on_success=None: runs.append((command, cwd))):
            phonegap.initialize_menu_items(self.window)[0]["command"]()
        self.assertEqual(runs, [(f'phonegap create "{target}"', self.root)])


# -- State Tool -------------------------------------------------------------

class StateTestCase(ToolTestCase):
    def test_namespace(self):
        space = state.namespace()
        self.assertEqual(space["command"](), '"state"')
        self.assertEqual(space["env"]["ACTIVESTATE_ACTIVATED"], "")
        results = space["results"]
        listed = names(results)
        for name in ("activate", "init", "push", "fork", "update", "invite", "events", "organizations", "projects",
                     "show", "pull", "auth", "install", "uninstall", "packages", "run", "secrets", "checkout"):
            self.assertIn(name, listed)
        self.assertNotIn("package", listed)
        entry = dict(shell_scope.entries(results))
        self.assertEqual(names(entry["auth"]["results"]), ["logout", "signup"])
        self.assertEqual(names(entry["update"]["results"]), ["lock", "unlock"])
        self.assertIs(entry["run"]["results"], state.get_scripts)
        self.assertIs(dict(shell_scope.entries(entry["secrets"]["results"]))["get"]["results"], state.get_secrets)

    def test_project_pref(self):
        class Project:
            prefs = {state.PREF: "/opt/ActiveState/bin/state"}
        self.window._project = Project()
        self.assertEqual(state.state(self.window), "/opt/ActiveState/bin/state")

    def test_scripts_and_secrets(self):
        scripts = json.dumps([{"name": "test", "description": "Runs the tests"}, {"name": "lint"}])
        secrets = json.dumps({"secrets": [{"name": "API_TOKEN", "scope": "project", "description": "token"},
                                          {"name": "ssh_key", "scope": "user"}]})
        with self.fake_tool({("scripts",): scripts, ("secrets",): secrets}):
            got_scripts = collect(state.get_scripts)
            got_secrets = collect(state.get_secrets)
        self.assertEqual(got_scripts, {"test": {"description": "Runs the tests"}, "lint": {"description": ""}})
        self.assertEqual(list(got_secrets), ["project.API_TOKEN", "user.ssh_key"])
        self.assertEqual(self.calls[0][1], ["scripts", "--output=json"])
        self.assertEqual(self.calls[0][3]["ACTIVESTATE_ACTIVATED"], "")

    def test_failure_calls_back(self):
        with self.fake_tool({}, code=1):
            self.assertEqual(collect(state.get_scripts), {})
        self.assertEqual(state.items_from("not json"), {})

    def test_register(self):
        self.registered(state.register, ["state"])
        self.assertIn("state", shell_scope.NAMESPACES)


if __name__ == "__main__":
    unittest.main()

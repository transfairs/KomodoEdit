"""qtedit/state/controller.py: activation, the button's menus, scripts,
packages, runtime updates, the install offer and the notifications, on
a stub window and the fake `state`."""
import os
import unittest
from unittest import mock

from test_state_support import FakeState, StubWindow, settle, wait_for

from qtedit import environ, notify
from qtedit.prefs import get_global_prefs
from qtedit.projects import model as project_model
from qtedit.state import controller as ctl
from qtedit.state import tool

ACTIVATED = 'Installing runtime...\n[activated-JSON]{"PATH": "/rt/bin:/usr/bin", "RT_HOME": "/rt", ' \
            '"ACTIVESTATE_ACTIVATED": "/p"}'


class ControllerTest(FakeState, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.proj = os.path.join(self.tmp, "proj")
        os.makedirs(self.proj)
        with open(os.path.join(self.proj, "activestate.yaml"), "w") as f:
            f.write("project: https://platform.activestate.com/acme/proj?commitID=abc\n"
                    "scripts:\n  - name: hello\n    value: echo hi\n")
        self.respond({"activate": {"stdout": ACTIVATED},
                      "scripts --output=json": {"stdout": '[{"name": "hello", "description": "Say hi"}]'}})

    def window(self, place=None, project=None):
        window = StubWindow(place=place, project=project)
        self.addCleanup(window.deleteLater)
        return window, window.state_tool()

    def project(self, directory=None):
        directory = directory or self.proj
        return project_model.create_project(os.path.join(directory, "proj.komodoproject"), "proj")

    def test_project_dir(self):
        window, state = self.window(place=self.tmp)
        self.assertIsNone(state.project_dir())
        window._places._place = os.path.join(self.proj)
        self.assertEqual(state.project_dir(), self.proj)
        window._project = self.project()
        self.assertEqual(state.project_dir(), self.proj)
        self.assertEqual(state.cwd(), self.proj)
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        window._project = self.project(other)
        window._places._place = self.proj
        self.assertIsNone(state.project_dir())  # a project without activestate.yaml

    def test_activation_applies_the_environment(self):
        window, state = self.window(place=self.proj)
        results = []
        state.activation_finished.connect(results.append)
        self.assertTrue(state.activate(self.proj))
        self.assertFalse(state.activate(self.proj))  # already activating
        self.assertTrue(settle(state))
        self.assertEqual(results, [True])
        self.assertEqual(state.active, self.proj)
        self.assertTrue(state.activated())
        self.assertEqual(environ.activated_environment(), {"PATH": "/rt/bin:/usr/bin", "RT_HOME": "/rt"})
        self.assertEqual(environ.user_environment(startup={"PATH": "/usr/bin"})["RT_HOME"], "/rt")
        self.assertIn(["activate", "--path=" + self.proj, "--output=json"], self.commands())
        self.assertIn(ctl.ACTIVATING, window.notifier.messages())
        self.assertEqual(window.notifier.messages()[-1], ctl.ACTIVATED)
        state.deactivate()
        self.assertEqual(environ.activated_environment(), {})
        self.assertIsNone(state.active)

    def test_activation_failure(self):
        self.respond({"activate": {"stderr": "runtime broken", "code": 1}})
        window, state = self.window(place=self.proj)
        state.activate(self.proj)
        settle(state)
        self.assertTrue(state.failing)
        self.assertIsNone(state.active)
        self.assertEqual(window.notifier.messages()[-1], ctl.ACTIVATION_FAILED)
        item = notify.notifications().find(window.notifier.sent[-1]["id"])
        self.assertIn("runtime broken", item.details)
        self.assertEqual(state.button_state(), ("!", "error"))
        labels = [i["label"] for i in state.menu_items() if i]
        self.assertEqual(labels[:2], [ctl.BTN_REACTIVATE, ctl.BTN_WHY_FAILED])
        # Output that isn't an environment fails too.
        self.respond({"activate": {"stdout": "no marker here"}})
        state.reactivate()
        settle(state)
        self.assertTrue(state.failing)
        self.assertEqual(environ.activated_environment(), {})

    def test_activation_unauthenticated(self):
        self.respond({"activate": {"stderr": "You are not authenticated", "code": 1}})
        window, state = self.window(place=self.proj)
        state.activate(self.proj)
        settle(state)
        auth = [s for s in window.notifier.sent if ctl.AUTH_BUT in s["message"]]
        self.assertEqual(len(auth), 1)
        self.assertIn("state auth", auth[0]["message"])
        auth[0]["command"]()
        self.assertTrue(window._runner.commands[-1]["command"].endswith('" auth'))
        self.assertEqual(window._runner.commands[-1]["runIn"], "new-console")

    def test_not_installed(self):
        get_global_prefs().set(tool.PREF, os.path.join(self.tmp, "missing"))
        window, state = self.window(place=self.proj)
        self.assertFalse(state.activate(self.proj))
        self.assertEqual(window.notifier.messages(), [ctl.NOT_INSTALLED])
        state.activate(self.proj)
        self.assertEqual(len(window.notifier.sent), 1)  # once per place
        labels = [i["label"] for i in state.menu_items() if i]
        self.assertIn(ctl.BTN_INSTALL, labels)
        self.assertFalse(state.offer_install(ask=lambda: "No"))

    def test_install(self):
        get_global_prefs().set(tool.PREF, os.path.join(self.tmp, "missing"))
        window, state = self.window()
        profile = os.path.join(self.tmp, "profile")
        script = (b"#!/bin/sh\nmkdir -p \"$4\"\nprintf '#!/bin/sh\\n' > \"$4/state\"\nchmod +x \"$4/state\"\n")
        called = []
        with mock.patch("qtedit.troubleshooting.data_dir", lambda: profile):
            state.install(callback=lambda: called.append(True), fetch=lambda url: script)
            self.assertTrue(settle(state))
        self.assertEqual(get_global_prefs().get(tool.PREF), os.path.join(profile, "state", "state"))
        self.assertEqual(called, [True])
        self.assertEqual(window.notifier.messages()[-1], ctl.INSTALLED)
        get_global_prefs().set(tool.PREF, os.path.join(self.tmp, "missing"))
        with mock.patch("qtedit.troubleshooting.data_dir", lambda: os.path.join(self.tmp, "p2")):
            state.install(fetch=lambda url: (_ for _ in ()).throw(OSError("offline")))
            settle(state)
        self.assertEqual(window.notifier.messages()[-1], ctl.INSTALL_FAILED)

    def test_refresh_follows_places_and_projects(self):
        window, state = self.window(place=self.tmp)
        state.refresh()
        settle(state)
        self.assertIsNone(state.active)
        window._places._place = os.path.join(self.proj)
        state.refresh()
        settle(state)
        self.assertEqual(state.active, self.proj)
        self.assertEqual(state.scripts, [{"name": "hello", "description": "Say hi"}])
        activations = len([c for c in self.commands() if c[0] == "activate"])
        state.refresh()  # the same place: not again (Komodo re-activated on every place change)
        settle(state)
        self.assertEqual(len([c for c in self.commands() if c[0] == "activate"]), activations)
        window._places._place = self.tmp
        state.refresh()
        self.assertIsNone(state.active)
        self.assertEqual(environ.activated_environment(), {})

    def test_project_open_and_close(self):
        project = self.project()
        window, state = self.window(project=project)
        state.project_opened()
        settle(state)
        self.assertEqual(state.active, self.proj)
        state.project_opened()  # reopened: activated again
        settle(state)
        self.assertEqual(len([c for c in self.commands() if c[0] == "activate"]), 2)
        state.project_closing(project)
        self.assertIsNone(state.active)

    def test_menus(self):
        prefs = get_global_prefs()
        prefs.set(tool.SEEN_PREF, False)
        window, state = self.window(place=self.tmp)
        self.assertTrue(state.button_enabled())
        self.assertEqual(state.button_state(), ("*", "info"))
        items = state.menu_items()
        self.assertEqual(items[0]["label"], ctl.BTN_WHAT_IS_THIS)
        self.assertIsNone(items[1])
        self.assertEqual(items[2]["label"], ctl.BTN_RUN_COMMAND)
        self.assertEqual(items[-1]["label"], ctl.BTN_CREATE_PROJECT)
        with mock.patch.object(ctl.QDesktopServices, "openUrl") as open_url:
            items[0]["command"]()
        self.assertEqual(open_url.call_args[0][0].toString(),
                         "https://docs.activestate.com/komodo/12/state-integration")
        self.assertTrue(prefs.get(tool.SEEN_PREF))
        self.assertFalse(state.button_enabled())
        self.assertIsNone(state.button_state())
        window._project = self.project(os.path.join(self.tmp))
        self.assertEqual(state.initialize_items()[0]["label"], ctl.BTN_ADD_PROJECT)

        window._places._place = self.proj
        window._project = None
        state.load_scripts()
        settle(state)
        items = state.menu_items()
        labels = [i["label"] if i else None for i in items]
        self.assertEqual(labels, [ctl.BTN_RUN_COMMAND, None, ctl.BTN_MANAGE_PACKAGES, ctl.BTN_UPDATE_RUNTIME, None,
                                  ctl.BTN_ADD_CONSTANT, ctl.BTN_ADD_SCRIPT, None, ctl.BTN_EDIT_SCRIPT,
                                  ctl.BTN_SET_SECRET, None, ctl.BTN_RUN_SCRIPT + "hello", None])
        edit = items[8]
        self.assertEqual([i["label"] for i in edit["items"]], ["hello"])
        self.assertEqual(items[11]["tooltip"], "Say hi")

    def test_scripts_failure(self):
        self.respond({"scripts --output=json": {"stderr": "bad yaml", "code": 1}})
        window, state = self.window(place=self.proj)
        state.load_scripts()
        settle(state)
        self.assertEqual(window.notifier.messages()[-1], ctl.SCRIPTS_FAILED)

    def test_run_script(self):
        window, state = self.window(place=self.proj)
        self.assertTrue(state.run_script("hello world"))
        command = window._runner.commands[-1]
        self.assertEqual(command["command"], f'"{self.state_bin}" run \'hello world\'')
        self.assertEqual(command["cwd"], self.proj)
        self.assertIn("ACTIVESTATE_ACTIVATED=", command["env"])

    def test_edit_script(self):
        self.respond({"scripts edit hello": {"sleep": 30}})
        window, state = self.window(place=self.proj)
        confirmed = []
        with mock.patch("qtedit.troubleshooting.data_dir", lambda: os.path.join(self.tmp, "data")):
            task = state.edit_script("hello", confirm=lambda: confirmed.append(True))
        self.assertTrue(wait_for(lambda: self.calls()))
        call = self.calls()[-1]
        self.assertEqual(call["args"], ["scripts", "edit", "hello"])
        self.assertEqual(call["env"]["ACTIVESTATE_NONINTERACTIVE"], "true")
        launcher = call["env"]["EDITOR"]
        self.assertTrue(os.access(launcher, os.X_OK))
        with open(launcher) as f:
            self.assertIn("-m qtedit", f.read())

        class View:
            filepath = os.path.join(self.tmp, "hello-12345.sh")
        view = View()
        state.view_opened(view)
        self.assertIs(state._editing["hello"]["editor"], view)
        state.view_closed(view)
        self.assertTrue(task.process.killed)
        self.assertTrue(settle(state))
        self.assertTrue(wait_for(lambda: confirmed, 5))

    def test_manage_packages(self):
        self.respond({"export jwt --output=json": {"stdout": '"TOKEN"'}})
        window, state = self.window(place=self.proj)
        opened = []
        self.assertTrue(state.manage_project_url(opened.append))
        settle(state)
        self.assertEqual(opened, [tool.manage_url("https://platform.activestate.com//api/v1", "TOKEN",
                                                  "https://platform.activestate.com/acme/proj")])
        self.respond({"export jwt --output=json": {"stderr": "please log in", "code": 1}})
        state.manage_project_url(opened.append)
        settle(state)
        self.assertEqual(len(opened), 1)
        self.assertIn(ctl.AUTH_BUT, window.notifier.messages()[-1])
        with open(os.path.join(self.proj, "activestate.yaml"), "w") as f:
            f.write("scripts: []\n")
        self.assertFalse(state.manage_project_url(opened.append))
        self.assertEqual(window.notifier.messages()[-1], ctl.NO_PROJECT_URL)

    def test_update_runtime(self):
        self.respond({"pull --output=json": {"stdout": '{"result": {"changed": false}}'}})
        window, state = self.window(place=self.proj)
        state.update_runtime()
        settle(state)
        self.assertEqual(window.notifier.messages()[-1], ctl.UPDATE_NONE)
        self.assertNotIn("activate", [c[0] for c in self.commands()])
        self.respond({"pull --output=json": {"stdout": '{"result": {"changed": true}}'}})
        state.update_runtime()
        settle(state)
        settle(state)
        self.assertIn(ctl.UPDATE_DONE, window.notifier.messages())
        self.assertEqual(state.active, self.proj)
        self.respond({"pull --output=json": {"stderr": "conflict", "code": 1}})
        state.update_runtime()
        settle(state)
        self.assertIn(ctl.UPDATE_FAILED, window.notifier.messages())

    def test_prompt_add_platform(self):
        directory = os.path.join(self.tmp, "pyproj")
        os.makedirs(directory)
        open(os.path.join(directory, "setup.py"), "w").close()
        window, state = self.window(project=self.project(directory))
        asked = []
        with mock.patch.object(ctl.StateTool, "open_wizard", lambda s, **k: k):
            result = state.prompt_add_platform(ask=lambda: asked.append(True) or "Add")
        self.assertEqual(result, {"language": tool.PYTHON3, "name": "proj", "path": directory})
        self.assertIsNone(state.prompt_add_platform(ask=lambda: "Cancel"))
        window._project = self.project()  # has activestate.yaml: no prompt
        self.assertIsNone(state.prompt_add_platform(ask=lambda: self.fail("asked")))
        window._project = self.project(directory)
        get_global_prefs().set(tool.PREF, os.path.join(self.tmp, "missing"))
        self.assertIsNone(state.prompt_add_platform(ask=lambda: self.fail("asked without the State Tool")))

    def test_section_line(self):
        text = "project: x\nscripts:  \n  - name: a\nconstants_x:\n"
        self.assertEqual(ctl.section_line(text, "scripts:"), 1)
        self.assertIsNone(ctl.section_line(text, "constants:"))


if __name__ == "__main__":
    unittest.main()

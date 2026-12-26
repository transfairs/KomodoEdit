"""The project wizard and the State Tool in a MainWindow: the command,
the menu item, its keys, creating and opening a project, the State Tool
button, activation when the place has an activestate.yaml, the YAML
snippets."""
import os
import unittest
from unittest import mock

from test_state_support import FakeState, app, settle

from qtedit import environ, keybindings, projectwizard, toolbar
from qtedit.prefs import get_global_prefs
from qtedit.projects import model as project_model
from qtedit.state import controller as ctl

ACTIVATED = '[activated-JSON]{"RT_HOME": "/runtime"}'


class WindowTest(FakeState, unittest.TestCase):
    def setUp(self):
        super().setUp()
        get_global_prefs().set("projects-dir", os.path.join(self.tmp, "Workspace"))
        self.respond({"activate": {"stdout": ACTIVATED}, "scripts --output=json": {"stdout": "[]"},
                      "organizations --output=json": {"stdout": "[]"}, "auth --output=json": {"stdout": "{}"}})
        from qtedit import scc_ui
        scc_ui._warned = True
        from qtedit.main_window import MainWindow
        self.window = MainWindow(restore=False)
        self.addCleanup(self._close)
        self.window.resize(900, 600)
        self.window.show()
        app.processEvents()

    def _close(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        app.processEvents()

    def test_command_menu_and_keys(self):
        commands = self.window._komodo_commands()
        self.assertIn(projectwizard.COMMAND, commands)
        action = self.window._menu_builder.actions.get(projectwizard.COMMAND)
        self.assertIsNotNone(action)
        with mock.patch.object(projectwizard, "open_wizard") as open_wizard:
            action.trigger()
        open_wizard.assert_called_once_with(self.window)
        self.assertEqual(keybindings.descriptions().get(projectwizard.COMMAND), projectwizard.DESCRIPTION)
        bindings = keybindings.load("Default")
        self.assertEqual(bindings.active_keys(projectwizard.COMMAND), ["Ctrl+Alt+N"])
        self.assertEqual(bindings.active_keys("cmd_newProject"), [])

    def test_create_and_open(self):
        wizard = projectwizard.open_wizard(self.window, show=False)
        self.addCleanup(wizard.deleteLater)
        wizard.name.setText("Demo")
        wizard._name_edited("Demo")
        wizard.advance()
        wizard.advance()
        self.assertTrue(wizard.creator.wait())
        wizard.finish()
        path = os.path.join(self.tmp, "Workspace", "Demo", "Demo.komodoproject")
        self.assertEqual(os.path.abspath(self.window._project.path), path)
        self.window.close_project()

    def test_state_button_and_activation(self):
        self.assertIn("state", [b.id for b in toolbar.DYNAMIC])
        state = self.window.state_tool()
        proj = os.path.join(self.tmp, "proj")
        os.makedirs(proj)
        config = os.path.join(proj, "activestate.yaml")
        with open(config, "w") as f:
            f.write("project: https://platform.activestate.com/acme/proj?commitID=1\nscripts:\n"
                    "  - name: old\n    value: x\n")
        self.window._places.set_place(proj)
        settle(state)
        self.assertEqual(state.active, proj)
        self.assertEqual(environ.user_environment()["RT_HOME"], "/runtime")
        self.assertTrue(state.button_enabled())
        # Add Script: below "scripts:".
        self.assertTrue(state.add_script())
        editor = self.window._editor()
        self.assertEqual(os.path.realpath(editor.filepath), os.path.realpath(config))
        text = editor.getText()
        self.assertIn("scripts:\n  - name: name\n    language: bash\n    value: echo hello\n  - name: old", text)
        editor.setText("project: x\n")
        self.assertTrue(state.add_constant())
        self.assertEqual(editor.getText(), "project: x\nconstants:\n  - name: NAME\n    value: value")
        self.window._places.set_place(self.tmp)
        self.assertIsNone(state.active)
        self.assertNotIn("RT_HOME", environ.user_environment())

    def test_project_opening_activates(self):
        proj = os.path.join(self.tmp, "proj")
        os.makedirs(proj)
        open(os.path.join(proj, "activestate.yaml"), "w").close()
        project = project_model.create_project(os.path.join(proj, "p.komodoproject"), "p")
        self.window.open_project_path(project.path)
        state = self.window.state_tool()
        settle(state)
        self.assertEqual(state.active, proj)
        self.window.close_project()
        settle(state)
        # The place still shows the project's folder: its activestate.yaml
        # keeps the runtime active until the place moves on.
        self.assertEqual(self.window._places.place(), proj)
        self.assertEqual(state.active, proj)
        self.window._places.set_place(self.tmp)
        settle(state)
        self.assertIsNone(state.active)
        self.assertEqual(environ.activated_environment(), {})

    def test_wizard_from_state_button(self):
        state = self.window.state_tool()
        items = state.initialize_items()
        self.assertEqual(items[0]["label"], ctl.BTN_CREATE_PROJECT)
        with mock.patch.object(projectwizard, "open_wizard") as open_wizard:
            items[0]["command"]()
            app.processEvents()
        open_wizard.assert_called_once_with(self.window)


if __name__ == "__main__":
    unittest.main()

"""The State Tool's secrets dialog, platform wizard and preferences page
(qtedit/state/secrets_dialog.py, platform_wizard.py, prefs_ui.py)."""
import os
import unittest
from unittest import mock

from test_state_support import FakeState, StubWindow, settle

from qtedit import prefs_panels
from qtedit.prefs import PrefSet
from qtedit.projects import model as project_model
from qtedit.projectwizard import dialog as wizard_dialog
from qtedit.state import platform_wizard, prefs_ui, secrets_dialog, tool

SECRETS = '[{"name": "token", "scope": "project", "description": "API"}, {"name": "pw", "scope": "user"}]'
ORGS = '[{"URLName": "acme", "name": "Acme", "privateProjects": true}]'
USER = '{"urlname": "jdoe", "username": "jdoe", "privateProjects": false}'


class SecretsDialogTest(FakeState, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.proj = os.path.join(self.tmp, "proj")
        os.makedirs(self.proj)
        open(os.path.join(self.proj, "activestate.yaml"), "w").close()
        self.window = StubWindow(place=self.proj)
        self.addCleanup(self.window.deleteLater)
        self.state = self.window.state_tool()

    def dialog(self):
        dialog = secrets_dialog.SecretsDialog(self.state, self.window)
        self.addCleanup(dialog.deleteLater)
        settle(self.state)
        return dialog

    def items(self, dialog):
        return [dialog.menu.itemText(i) for i in range(dialog.menu.count())]

    def test_load_select_and_save(self):
        self.respond({"secrets --output=json": {"stdout": SECRETS},
                      "secrets get project.token --output=json": {
                          "stdout": '{"name": "token", "scope": "project", "value": "s3cret"}'},
                      "secrets set": {"stdout": ""}})
        dialog = self.dialog()
        self.assertEqual(self.items(dialog), [secrets_dialog.SELECT_SECRET, "project.token", "user.pw"])
        self.assertTrue(dialog.menu.isEnabled())
        self.assertEqual(dialog.message.text(), secrets_dialog.LOADED)
        self.assertEqual(["secrets", "--output=json"], self.commands()[0])
        self.assertEqual(self.calls()[0]["cwd"], self.proj)
        dialog.menu.setCurrentIndex(1)
        dialog._menu_activated(1)
        settle(self.state)
        self.assertEqual((dialog.name.text(), dialog.scope(), dialog.value.text()), ("token", "project", "s3cret"))
        self.assertEqual(dialog.message.text(), secrets_dialog.LOADED_ONE)
        # Typing a known secret's name shows it (from the cache now).
        dialog.name.setText("token")
        dialog.scope_or_name_changed()
        self.assertEqual(dialog.menu.currentText(), "project.token")
        self.assertEqual(len([c for c in self.commands() if c[:2] == ["secrets", "get"]]), 1)
        dialog.name.setText("new")
        dialog.user_radio.setChecked(True)
        dialog.value.setText("v1")
        self.assertTrue(dialog.save())
        self.assertFalse(dialog.save_button.isEnabled())
        settle(self.state)
        self.assertIn(["secrets", "set", "user.new", "v1"], self.commands())
        self.assertEqual(dialog.message.text(), secrets_dialog.SECRET_SET)
        self.assertEqual(dialog.menu.currentText(), "user.new")
        self.assertTrue(dialog.save_button.isEnabled())

    def test_validation(self):
        self.respond({"secrets --output=json": {"stdout": "[]"}})
        dialog = self.dialog()
        self.assertEqual(self.items(dialog), [secrets_dialog.NO_SECRETS])
        self.assertFalse(dialog.menu.isEnabled())
        self.assertFalse(dialog.save())
        self.assertEqual(dialog.full_message, "'value' field and 'name' field must be filled in")
        self.assertEqual(dialog.status_kind, "warning")
        self.assertIn("red", dialog.name.styleSheet())
        dialog.name.setText("x")
        self.assertFalse(dialog.save())
        self.assertEqual(dialog.full_message, "'value' field must be filled in")

    def test_failures_leave_the_fields_usable(self):
        long_error = "E" * 100
        self.respond({"secrets --output=json": {"stderr": long_error, "code": 1},
                      "secrets set": {"stderr": "denied", "code": 1}})
        dialog = self.dialog()
        self.assertEqual(dialog.status_kind, "error")
        self.assertEqual(dialog.message.text(), "E" * 60 + "...")
        self.assertEqual(dialog.message.toolTip(), long_error)
        self.assertTrue(dialog.name.isEnabled())
        dialog.name.setText("a")
        dialog.value.setText("b")
        dialog.save()
        settle(self.state)
        self.assertEqual(dialog.full_message, "denied")
        self.assertTrue(dialog.save_button.isEnabled() and dialog.value.isEnabled())


class PlatformWizardTest(FakeState, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.respond({"organizations --output=json": {"stdout": ORGS}, "auth --output=json": {"stdout": USER},
                      "fork": {"stdout": "{}"}, "init": {"stdout": "ok"},
                      "pull --output=json": {"stdout": '{"result": {"changed": true}}'}})
        self.proj = os.path.join(self.tmp, "my proj")
        os.makedirs(self.proj)

    def make(self, project=None, **kwargs):
        window = StubWindow(project=project)
        self.addCleanup(window.deleteLater)
        wizard = platform_wizard.PlatformWizard(window, **kwargs)
        self.addCleanup(wizard.deleteLater)
        settle(window.state_tool())
        return window, wizard

    def test_destinations_and_visibility(self):
        project = project_model.create_project(os.path.join(self.proj, "web.komodoproject"), "web")
        window, wizard = self.make(project=project)
        section = wizard.platform
        labels = [section.organizations.itemText(i) for i in range(section.organizations.count())]
        self.assertEqual(labels, [wizard_dialog.CHOOSE_DESTINATION, "jdoe (Your Account)", "Acme (Organization)"])
        self.assertEqual(section.organization(), "jdoe")
        self.assertFalse(section.private_radio.isEnabled())
        section.organizations.setCurrentIndex(2)
        section.update_visibility()
        self.assertTrue(section.private_radio.isEnabled())
        self.assertEqual(wizard.name.text(), "web")
        self.assertEqual(wizard.project_path, self.proj)
        self.assertEqual(wizard.languages.currentData(), "Python3")
        self.assertTrue(wizard.next_button.isEnabled())
        self.assertEqual(wizard.next_button.text(), "Create")
        section.organizations.setCurrentIndex(0)
        wizard.validate()
        self.assertFalse(wizard.next_button.isEnabled())
        self.assertFalse(section.invalid_org.isHidden())

    def test_no_destinations(self):
        self.respond({"organizations --output=json": {"stdout": "[]"},
                      "auth --output=json": {"stderr": "x", "code": 1}})
        window, wizard = self.make(path=self.proj, name="x")
        labels = [wizard.platform.organizations.itemText(i) for i in range(wizard.platform.organizations.count())]
        self.assertEqual(labels, [wizard_dialog.CHOOSE_DESTINATION, wizard_dialog.NO_ORGS])

    def test_create_with_a_project(self):
        project = project_model.create_project(os.path.join(self.proj, "web.komodoproject"), "web")
        self.respond({"fork": [{"stdout": '{"error": {"code": -16}}', "code": 1}, {"stdout": "{}"}]})
        window, wizard = self.make(project=project, language="Perl")
        wizard.platform.organizations.setCurrentIndex(2)
        wizard.platform.update_visibility()
        wizard.platform.private_radio.setChecked(True)
        wizard.advance()
        self.assertEqual(wizard.page.header.text(), 'Creating project "web" in the acme organization')
        self.assertTrue(wizard.creator.wait())
        commands = self.commands()
        forks = [c for c in commands if c[0] == "fork"]
        self.assertEqual(forks, [
            ["fork", "ActiveState/Komodo-Perl", "--output=json", "--name=komodo-web", "--org=acme", "--private"],
            ["fork", "ActiveState/Komodo-Perl", "--output=json", "--name=komodo-web-1", "--org=acme", "--private"]])
        self.assertIn(["init", "acme/komodo-web-1", "--language", "Perl", "--path", self.proj, "--skeleton",
                       "editor"], commands)
        self.assertEqual(commands[-1], ["pull", "--output=json"])
        self.assertEqual(self.calls()[-1]["cwd"], self.proj)
        self.assertTrue(wizard.finish_button.isEnabled())
        self.assertEqual(wizard.finish_button.text(), "Open Project")
        self.assertIn("All done!", wizard.page.text())
        self.assertEqual(os.listdir(self.proj), ["web.komodoproject"])  # no second project file
        wizard.finish()
        self.assertEqual(window.closed_projects, [project])
        self.assertEqual(window.opened_projects, [project.path])

    def test_create_without_a_project(self):
        self.respond({"fork": {"stdout": "{}"}})
        window, wizard = self.make(path=self.proj, language="Python")
        self.assertFalse(wizard.next_button.isEnabled())  # no name
        wizard.name.setText("My App")
        wizard.validate()
        wizard.advance()
        self.assertTrue(wizard.creator.wait())
        self.assertIn(["init", "jdoe/komodo-My-App", "--language", "Python2", "--path", self.proj, "--skeleton",
                       "editor"], self.commands())
        path = os.path.join(self.proj, "My-App.komodoproject")
        self.assertTrue(os.path.exists(path))
        self.assertEqual(project_model.project_prefs(project_model.load_project(path))["projectLanguage"], "Python")
        wizard.finish()
        self.assertEqual(window.opened_projects, [path])

    def test_failure_and_retry(self):
        self.respond({"init": [{"stderr": "You are not authenticated", "code": 1}, {"stdout": "ok"}]})
        window, wizard = self.make(path=self.proj, name="x")
        wizard.advance()
        wizard.creator.wait()
        self.assertFalse(wizard.page.error.isHidden())
        self.assertIn("state auth", wizard.page.error.text())
        self.assertFalse(wizard.page.retry_button.isHidden())
        self.assertFalse(wizard.finish_button.isEnabled())
        self.assertTrue(wizard.back_button.isEnabled())
        wizard.page.retry_button.click()
        wizard.creator.wait()
        self.assertEqual(len([c for c in self.commands() if c[0] == "fork"]), 1)  # not forked again
        self.assertTrue(wizard.finish_button.isEnabled())


class PrefsPageTest(FakeState, unittest.TestCase):
    def setUp(self):
        super().setUp()
        prefs_ui.register_panel()

    def panel(self, prefs):
        panel = prefs_panels.Panel(prefs_ui.PANEL_URL)
        self.addCleanup(panel.deleteLater)
        panel.load(prefs)
        return panel, panel._script

    def test_registered_after_appearance(self):
        tree = prefs_panels.load_ui()["tree"]
        ids = [e.get("id") for e in tree]
        self.assertEqual(ids[ids.index("uiSettingsItem") + 1], prefs_ui.PANEL_ENTRY["id"])
        self.assertIs(prefs_panels.PANEL_SCRIPTS["prefs.xul"], prefs_ui.StatePrefsScript)

    def test_choices_and_validation(self):
        prefs = PrefSet()
        with mock.patch.object(tool, "known_paths", lambda: ["/usr/local/bin/state"]):
            panel, script = self.panel(prefs)
        items = [script.menu.itemText(i) for i in range(script.menu.count())]
        self.assertEqual(items, [prefs_ui.FIND_ON_PATH, "/usr/local/bin/state"])
        self.assertEqual(script.widget.output.text(), prefs_ui.ALL_IS_WELL)
        self.assertEqual(script.changes(prefs), {})
        notexec = os.path.join(self.tmp, "plain")
        open(notexec, "w").close()
        script.browse(ask=lambda start: notexec)
        self.assertEqual(script.value(), notexec)
        self.assertEqual(script.widget.output.text(), prefs_ui.NOT_EXECUTABLE)
        self.assertFalse(panel.ok())
        script.browse(ask=lambda start: self.state_bin)
        self.assertTrue(panel.ok())
        self.assertEqual(script.changes(prefs), {tool.PREF: self.state_bin})
        prefs.set(tool.PREF, self.state_bin)
        script.loaded()
        self.assertEqual(script.value(), self.state_bin)
        script.menu.setCurrentIndex(script.menu.findText(prefs_ui.FIND_ON_PATH))
        script.validate()
        self.assertEqual(script.changes(prefs), {tool.PREF: ""})
        script.applied()
        self.assertFalse(prefs.has_local(tool.PREF))


if __name__ == "__main__":
    unittest.main()

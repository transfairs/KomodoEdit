"""Komodo IDE's project wizard (qtedit/projectwizard/): the frameworks,
the creator's steps (with real git in scratch directories), the pages
and their validation, on a stub window."""
import json
import os
import unittest
from unittest import mock

from test_scc_ui_support import GitScratch
from test_state_support import FakeState, StubWindow

from PySide6.QtCore import Qt

from qtedit.prefs import get_global_prefs
from qtedit.projects import model as project_model
from qtedit.projectwizard import creator, defaults, dialog
from qtedit import projectwizard


class DataTest(unittest.TestCase):
    def test_frameworks(self):
        self.assertEqual(len(defaults.KNOWN_FRAMEWORKS), 77)
        self.assertEqual(defaults.KNOWN_FRAMEWORKS["Django"],
                         {"language": "Python", "initCommand": "django-admin startproject %name%"})
        self.assertEqual(dialog.frameworks_for("Python3")[:3], ["Bottle", "CherryPy", "Django"])
        self.assertIn("Express", dialog.frameworks_for("CoffeeScript"))  # through Node.js
        self.assertEqual(dialog.frameworks_for(""), [])
        self.assertEqual(dialog.associated_languages("HTML"), ["HTML", "HTML5", "JavaScript", "CSS", "SCSS", "Less"])

    def test_platform_new_until_the_date(self):
        from qtedit.prefs import PrefSet
        prefs = PrefSet()
        prefs.set("platform_not_new", "1609372800000")
        self.assertTrue(dialog.platform_is_new(prefs, now_ms=1600000000000))
        self.assertFalse(dialog.platform_is_new(prefs, now_ms=1700000000000))
        self.assertEqual(dialog.platform_title("X", prefs), "X")

    def test_names(self):
        self.assertEqual(creator.sanitize_project_name("  My App!! v2.0 -"), "My-App-v2.0")
        self.assertEqual(creator.platform_project_name("a b"), "komodo-a-b")
        self.assertEqual(creator.command_with_name("django-admin startproject %name%", "my-site 1"),
                         "django-admin startproject my_site_1")
        self.assertEqual(creator.command_with_name("x %name%", "1st"), "x _1st")
        self.assertEqual(creator.command_with_name("npm init -y", "x"), "npm init -y")

    def test_actions(self):
        spec = creator.Spec(name="a", directory="/x")
        self.assertEqual(creator.actions_for(spec), ["createDir", "createProject"])
        spec = creator.Spec(name="a", directory="/x", scc="git", init_repo=True, template={"name": "t", "url": "u"},
                            add_runtime=True, run_command=" ls ", create_project_file=False)
        self.assertEqual(creator.actions_for(spec),
                         ["createDir", "initRepo", "useTemplate", "fork", "init", "runCommand"])
        spec = creator.Spec(name="a", directory="/x", scc="git", repo_url="file:///r")
        self.assertEqual(creator.actions_for(spec), ["createDir", "checkout", "createProject"])

    def test_menu(self):
        nodes = [{"type": "menu", "id": "menu_project", "children": [
            {"type": "separator", "id": "menu_project_separator_1"},
            {"type": "menuitem", "id": "menu_projectNewProject", "label": "New Project...",
             "command": "cmd_newProject"},
            {"type": "menu", "id": "menu_project_templates", "children": []}]}]
        result = projectwizard.insert_menu(nodes)
        children = result[0]["children"]
        self.assertEqual([c["id"] for c in children],
                         ["menu_project_separator_1", "menu_projectNewProject", "menu_project_templates"])
        self.assertEqual(children[1]["command"], "cmd_openProjectwizard")
        self.assertEqual(nodes[0]["children"][1]["command"], "cmd_newProject")  # a copy


class CreatorGitTest(GitScratch, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.page = creator.CreatePage()
        self.addCleanup(self.page.deleteLater)
        self.creator = creator.Creator(self.page)
        self.target = os.path.join(self.tmp, "projects", "new one")

    def run_spec(self, spec, actions=None):
        self.creator.start(spec, actions)
        self.assertTrue(self.creator.wait())
        return self.page.text()

    def test_init_repo_and_project_file(self):
        spec = creator.Spec(name="new one", directory=self.target, language="Python3", framework="Flask",
                            scc="git", init_repo=True, prefs=get_global_prefs())
        text = self.run_spec(spec)
        self.assertTrue(os.path.isdir(os.path.join(self.target, ".git")))
        self.assertIn(f"Creating directory {self.target} .. Done\n", text)
        self.assertIn("Initializing Repository ..\n .. ", text)
        self.assertIn("Creating Project file .. Done", text)
        self.assertTrue(text.rstrip().endswith("All done!"))
        path = os.path.join(self.target, "new-one.komodoproject")
        self.assertEqual(self.creator.project_path, path)
        prefs = project_model.project_prefs(project_model.load_project(path))
        self.assertEqual((prefs["projectLanguage"], prefs["projectFramework"], prefs["projectSccComponent"]),
                         ("Python3", "Flask", "git"))
        self.assertTrue(self.page.retry_button.isHidden())

    def test_clone(self):
        with open(os.path.join(self.repo, "README"), "w") as f:
            f.write("hello\n")
        self.git("add", "README")
        self.git("commit", "-q", "-m", "first")
        spec = creator.Spec(name="clone", directory=self.target, scc="git", repo_url=self.repo,
                            prefs=get_global_prefs())
        text = self.run_spec(spec)
        self.assertTrue(os.path.exists(os.path.join(self.target, "README")))
        self.assertIn(f"Checking out {self.repo} to {self.target}..", text)

    def test_clone_failure_and_retry(self):
        spec = creator.Spec(name="clone", directory=self.target, scc="git",
                            repo_url=os.path.join(self.tmp, "missing-repo"), prefs=get_global_prefs())
        text = self.run_spec(spec)
        self.assertFalse(self.page.error.isHidden())
        self.assertIn("Error occurred: Checkout failed", self.page.error.text())
        self.assertFalse(self.page.retry_button.isHidden())
        self.assertEqual(self.creator.actions, ["checkout", "createProject"])
        self.assertNotIn("All done!", text)
        spec.repo_url = self.repo
        self.creator.spec = spec
        self.page.retry_button.click()
        self.assertTrue(self.creator.wait())
        self.assertTrue(self.page.error.isHidden())
        self.assertTrue(os.path.exists(os.path.join(self.target, "clone.komodoproject")))


class CreatorTest(FakeState, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.page = creator.CreatePage()
        self.addCleanup(self.page.deleteLater)
        self.creator = creator.Creator(self.page)
        self.target = os.path.join(self.tmp, "proj")

    def run_spec(self, spec, actions=None):
        self.creator.start(spec, actions)
        self.assertTrue(self.creator.wait())
        return self.page.text()

    def test_template_and_command(self):
        template = os.path.join(self.tmp, "template")
        os.makedirs(os.path.join(template, "src"))
        with open(os.path.join(template, "src", "main.py"), "w") as f:
            f.write("print(1)\n")
        spec = creator.Spec(name="my site", directory=self.target, template={"name": "Starter", "url": template},
                            run_command="echo made %name% && ls src", prefs=get_global_prefs())
        text = self.run_spec(spec)
        self.assertTrue(os.path.exists(os.path.join(self.target, "src", "main.py")))
        self.assertIn("Using template: Starter\n .. Done", text)
        self.assertIn('Running Command "echo made my_site && ls src" ..\n .. made my_site\n .. main.py\n .. Done',
                      text)

    def test_failing_command_stops(self):
        spec = creator.Spec(name="p", directory=self.target, run_command="echo oops; exit 4",
                            prefs=get_global_prefs())
        text = self.run_spec(spec)
        self.assertIn(" .. oops", text)
        self.assertIn("exited with code 4", self.page.error.text())
        self.assertFalse(os.path.exists(os.path.join(self.target, "p.komodoproject")))
        self.assertEqual(self.creator.actions, ["runCommand", "createProject"])

    def test_create_dir_failure(self):
        blocker = os.path.join(self.tmp, "file")
        open(blocker, "w").close()
        self.run_spec(creator.Spec(name="p", directory=os.path.join(blocker, "sub")))
        self.assertIn("Could not create directory", self.page.error.text())

    def test_runtime_steps(self):
        self.respond({"fork": {"stdout": "{}"}, "init": {"stdout": ""}, "pull --output=json": {"stdout": "{}"}})
        spec = creator.Spec(name="web app", directory=self.target, language="Python3", add_runtime=True,
                            organization="acme", prefs=get_global_prefs())
        text = self.run_spec(spec)
        self.assertIn("Creating Platform project 'acme/komodo-web-app'...", text)
        self.assertIn("Initializing project 'acme/komodo-web-app'...", text)
        self.assertEqual([c[0] for c in self.commands()], ["fork", "init", "pull"])

    def test_runtime_errors(self):
        self.respond({"fork": {"stderr": "server error", "code": 1}})
        spec = creator.Spec(name="x", directory=self.target, language="Python3", add_runtime=True,
                            organization="acme", prefs=get_global_prefs())
        self.run_spec(spec)
        self.assertIn("server error", self.page.error.text())
        self.creator = creator.Creator(self.page)
        self.run_spec(creator.Spec(name="x", directory=self.target, language="Ruby", add_runtime=True,
                                   organization="acme"))
        self.assertIn("no runtime for Ruby", self.page.error.text())
        self.creator = creator.Creator(self.page)
        self.run_spec(creator.Spec(name="x", directory=self.target, language="Perl", add_runtime=True))
        self.assertIn("Bad Project organization", self.page.error.text())

    def test_fork_gives_up(self):
        self.respond({"fork": {"stdout": '{"error": {"code": -16}}', "code": 1}})
        with mock.patch.object(creator, "FORK_ATTEMPTS", 3):
            self.run_spec(creator.Spec(name="x", directory=self.target, language="Perl", add_runtime=True,
                                       organization="acme", prefs=get_global_prefs()))
        self.assertEqual(len(self.commands()), 3)
        self.assertIn("No free project name", self.page.error.text())


class WizardTest(FakeState, unittest.TestCase):
    def setUp(self):
        super().setUp()
        get_global_prefs().set("projects-dir", os.path.join(self.tmp, "Workspace"))
        self.respond({"organizations --output=json": {"stdout": '[{"URLName": "acme", "name": "Acme"}]'},
                      "auth --output=json": {"stdout": '{"urlname": "jdoe", "username": "jdoe"}'}})
        self.toolbox = os.path.join(self.tmp, "toolbox")
        os.makedirs(self.toolbox)
        for name, language, url in (("Flask Starter", "Python", "py-tpl"), ("Site", "HTML", "html-tpl")):
            folder = os.path.join(self.tmp, url)
            os.makedirs(folder)
            with open(os.path.join(folder, "file-" + url), "w") as f:
                f.write("x")
            with open(os.path.join(self.toolbox, name + ".komodotool"), "w") as f:
                json.dump({"name": name, "type": "folder_template", "value": [folder], "language": language,
                           "author": "me", "license": "MIT"}, f)
        self.window = StubWindow(place=self.tmp)
        self.window._toolbox_root = self.toolbox
        self.addCleanup(self.window.deleteLater)

    def wizard(self):
        wizard = dialog.ProjectWizard(self.window)
        self.addCleanup(wizard.deleteLater)
        self.window.state_tool().wait_idle()
        return wizard

    def type_name(self, wizard, name):
        wizard.name.setText(name)
        wizard._name_edited(name)

    def test_start_page_validation(self):
        wizard = self.wizard()
        self.assertEqual(wizard.title_label.text(), "Project Properties")
        self.assertEqual(wizard.dir.value(), os.path.join(self.tmp, "Workspace"))
        self.assertFalse(wizard.next_button.isEnabled())
        self.type_name(wizard, "demo")
        self.assertEqual(wizard.dir.value(), os.path.join(self.tmp, "Workspace", "demo"))
        self.assertTrue(wizard.next_button.isEnabled())
        self.assertEqual(wizard.next_button.text(), "Next >")
        wizard.dir.set_value("relative/path")
        wizard._dir_edited("")
        self.assertFalse(wizard.invalid_path.isHidden())
        self.assertFalse(wizard.next_button.isEnabled())
        afile = os.path.join(self.tmp, "afile")
        open(afile, "w").close()
        wizard.dir.set_value(afile)
        wizard._dir_edited("")
        self.assertFalse(wizard.invalid_is_file.isHidden())
        self.type_name(wizard, "other")
        self.assertEqual(wizard.dir.value(), afile)  # edited by the user: kept
        wizard.dir.set_value("")
        wizard._dir_edited("")
        self.assertFalse(wizard.invalid_missing.isHidden())

    def test_platform_section(self):
        wizard = self.wizard()
        self.type_name(wizard, "demo")
        self.assertFalse(wizard.add_runtime.isEnabled())
        self.assertIn("Select Python, Python3, Perl to enable", wizard.platform_help.text())
        wizard.languages.setValue("Python3")
        wizard._language_changed("Python3")
        self.assertTrue(wizard.frameworks.isEnabled())
        self.assertIn("Django", [wizard.frameworks.item(i).text() for i in range(wizard.frameworks.count())])
        self.assertTrue(wizard.add_runtime.isEnabled())
        self.assertTrue(wizard.platform_help.isHidden())
        self.assertFalse(wizard.platform.organizations.isEnabled())
        wizard.add_runtime.setChecked(True)
        self.assertTrue(wizard.platform.organizations.isEnabled())
        self.assertEqual(wizard.platform.organization(), "jdoe")
        self.assertTrue(wizard.next_button.isEnabled())
        wizard.platform.organizations.setCurrentIndex(0)
        wizard.validate()
        self.assertFalse(wizard.next_button.isEnabled())
        self.assertFalse(wizard.platform.invalid_org.isHidden())
        # A location that already is a State Tool project.
        existing = os.path.join(self.tmp, "existing")
        os.makedirs(existing)
        open(os.path.join(existing, "activestate.yaml"), "w").close()
        wizard.dir.set_value(existing)
        wizard._dir_edited("")
        self.assertFalse(wizard.add_runtime.isEnabled())
        self.assertEqual(wizard.platform_help.text(), dialog.ALREADY_A_PROJECT)

    def test_runtime_offers_install(self):
        get_global_prefs().set("statetoolDefaultbinary", os.path.join(self.tmp, "missing"))
        wizard = self.wizard()
        wizard.languages.setValue("Perl")
        wizard._language_changed("Perl")
        with mock.patch.object(type(self.window.state_tool()), "offer_install") as offer:
            wizard.add_runtime.setChecked(True)
        self.assertEqual(offer.call_args.kwargs["callback"], wizard.install_done)

    def test_content_page(self):
        wizard = self.wizard()
        self.type_name(wizard, "demo")
        wizard.languages.setValue("Python3")
        wizard._language_changed("Python3")
        wizard.frameworks.setCurrentRow([wizard.frameworks.item(i).text()
                                         for i in range(wizard.frameworks.count())].index("Django"))
        wizard.advance()
        self.assertEqual(wizard.title_label.text(), "Project Content")
        self.assertEqual(wizard.next_button.text(), "Create")
        self.assertEqual(wizard.bootstrap_summary.text(),
                         f'Creating Django project "demo" in {os.path.join(self.tmp, "Workspace", "demo")}')
        self.assertEqual(wizard.run_command.text(), "django-admin startproject %name%")
        names = [wizard.templates.topLevelItem(i).text(0) for i in range(wizard.templates.topLevelItemCount())]
        self.assertEqual(names, ["None", "Flask Starter"])
        wizard.show_all.setChecked(True)
        names = [wizard.templates.topLevelItem(i).text(0) for i in range(wizard.templates.topLevelItemCount())]
        self.assertEqual(names, ["None", "Flask Starter", "Site"])
        self.assertTrue(wizard.templates.topLevelItem(0).flags() & Qt.ItemFlag.ItemIsEnabled)  # "None" choosable
        # Version control.
        self.assertFalse(wizard.new_repo.isEnabled())
        self.assertFalse(wizard.repo_url.isEnabled())
        wizard.scc.setCurrentIndex(wizard.scc.findData("git"))
        wizard.update_scc_status()
        self.assertTrue(wizard.new_repo.isEnabled())
        self.assertTrue(wizard.repo_url.isEnabled())
        self.assertEqual(wizard.run_command.text(), "")  # Komodo: cloning clears the command
        wizard.repo_url.setText("https://example.invalid/r.git")
        wizard.update_scc_status()
        self.assertFalse(wizard.templates.isEnabled())
        wizard.new_repo.setChecked(True)
        self.assertFalse(wizard.repo_url.isEnabled())
        self.assertTrue(wizard.templates.isEnabled())
        wizard.scc.setCurrentIndex(wizard.scc.findData("svn"))
        wizard.update_scc_status()
        self.assertFalse(wizard.new_repo.isChecked())
        spec = wizard.spec()
        self.assertEqual((spec.scc, spec.init_repo, spec.repo_url), ("svn", False, "https://example.invalid/r.git"))
        wizard.back()
        self.assertEqual(wizard.title_label.text(), "Project Properties")

    def test_create_and_open(self):
        wizard = self.wizard()
        self.type_name(wizard, "demo")
        wizard.advance()
        wizard.templates.setCurrentItem(wizard.templates.topLevelItem(0))
        wizard.show_all.setChecked(True)
        wizard.templates.setCurrentItem(wizard.templates.topLevelItem(2))  # Site
        wizard.run_command.setText("echo hi")
        wizard._command_edited("")
        wizard.advance()
        self.assertEqual(wizard.title_label.text(), "Create Project")
        self.assertFalse(wizard.cancel_button.isEnabled() and wizard.creator.running)
        self.assertTrue(wizard.creator.wait())
        target = os.path.join(self.tmp, "Workspace", "demo")
        self.assertTrue(os.path.exists(os.path.join(target, "file-html-tpl")))
        self.assertTrue(wizard.finish_button.isEnabled())
        self.assertEqual(wizard.finish_button.text(), "Open Project")
        self.assertIn(" .. hi", wizard.page.text())
        wizard.finish()
        self.assertEqual(self.window.opened_projects, [os.path.join(target, "demo.komodoproject")])

    def test_existing_folder_skips_content(self):
        target = os.path.join(self.tmp, "Workspace", "full")
        os.makedirs(target)
        open(os.path.join(target, "x.txt"), "w").close()
        wizard = self.wizard()
        self.type_name(wizard, "full")
        self.assertEqual(wizard.next_button.text(), "Create")
        wizard.advance()
        self.assertEqual(wizard.title_label.text(), "Create Project")
        self.assertTrue(wizard.creator.wait())
        self.assertTrue(os.path.exists(os.path.join(target, "full.komodoproject")))
        wizard.back()
        self.assertEqual(wizard.title_label.text(), "Project Properties")

    def test_folder_templates_of_projects(self):
        project_dir = os.path.join(self.tmp, "p")
        tools = os.path.join(project_dir, ".komodotools")
        os.makedirs(tools)
        with open(os.path.join(tools, "Mine.komodotool"), "w") as f:
            json.dump({"name": "Mine", "type": "folder_template", "value": ["/x"], "language": "Text"}, f)
        self.window._projects = [project_model.create_project(os.path.join(project_dir, "p.komodoproject"), "p")]
        self.assertEqual([t["name"] for t in dialog.folder_templates(self.window)],
                         ["Flask Starter", "Mine", "Site"])

    def test_directory_browse(self):
        field = dialog.DirectoryField()
        self.addCleanup(field.deleteLater)
        field.set_value(os.path.join(self.tmp, "nope", "deeper"))
        seen = []
        field.browse(ask=lambda start: seen.append(start) or self.tmp)
        self.assertEqual(seen, [self.tmp])
        self.assertEqual(field.value(), self.tmp)


class DefaultsTest(unittest.TestCase):
    def test_projects_dir_default(self):
        from qtedit.prefs import PrefSet
        self.assertEqual(dialog.projects_dir(PrefSet()), os.path.join(os.path.expanduser("~"), "Workspace"))


if __name__ == "__main__":
    unittest.main()

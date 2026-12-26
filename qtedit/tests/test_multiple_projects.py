"""places.multiple_project_view: several open projects, one current
(projectManager._projects, project_places.js)."""
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QInputDialog, QMenu  # noqa: E402

from qtedit import windows  # noqa: E402
from qtedit.main_window import MULTIPLE_PROJECTS_PREF, MainWindow  # noqa: E402
from qtedit.prefs import get_global_prefs  # noqa: E402
from qtedit.projects import model as project_model  # noqa: E402

_app = QApplication.instance() or QApplication([])


class _Base(unittest.TestCase):
    multiple = True

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        prefs = get_global_prefs()
        prefs.set(MULTIPLE_PROJECTS_PREF, self.multiple)
        self.addCleanup(prefs.delete, MULTIPLE_PROJECTS_PREF)
        self.paths = {}
        for name in ("alpha", "beta"):
            folder = os.path.join(self.tmp.name, name)
            os.makedirs(folder)
            with open(os.path.join(folder, f"{name}.txt"), "w") as f:
                f.write(name)
            path = os.path.join(folder, f"{name}.komodoproject")
            project = project_model.create_project(path, name)
            project_model.set_project_pref(project, "tabWidth", 3 if name == "alpha" else 5)
            project_model.save_project(project)
            self.paths[name] = path
        self.window = MainWindow(restore=False)

    def tearDown(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()

    def open(self, name):
        self.assertTrue(self.window.open_project_path(self.paths[name], skip_recent_open=True))

    def names(self):
        return [p.name for p in self.window.open_projects()]


class SingleProjectViewTestCase(_Base):
    multiple = False

    def test_opening_closes_the_current_one(self):
        self.open("alpha")
        self.open("beta")
        self.assertEqual(self.names(), ["beta"])
        self.assertEqual(self.window.current_project().name, "beta")
        model = self.window._places.projects_tree.model()
        rows = [model.item(i).text() for i in range(model.rowCount())]
        self.assertEqual(rows[0], "beta")
        self.assertIn("alpha", rows[1:])  # a recent project

    def test_cancelled_close_keeps_it(self):
        self.open("alpha")
        with mock.patch.object(self.window, "close_project", return_value=False):
            self.assertFalse(self.window.open_project_path(self.paths["beta"], skip_recent_open=True))
        self.assertEqual(self.names(), ["alpha"])


class MultipleProjectViewTestCase(_Base):
    def test_open_several(self):
        self.open("alpha")
        self.open("beta")
        self.assertEqual(self.names(), ["alpha", "beta"])
        self.assertEqual(self.window.current_project().name, "beta")
        tree = self.window._places.projects_tree
        self.assertEqual(tree.objectName(), "placesSubpanelProjects_MPV")
        model = tree.model()
        self.assertEqual([model.item(i).text() for i in range(model.rowCount())], ["alpha", "beta"])
        self.assertEqual([model.item(i).font().bold() for i in range(model.rowCount())], [False, True])
        # Opening an open one makes it current.
        self.open("alpha")
        self.assertEqual(self.names(), ["beta", "alpha"])
        self.assertEqual(self.window.current_project().name, "alpha")

    def test_make_current_and_close(self):
        self.open("alpha")
        self.open("beta")
        alpha = self.window.open_projects()[0]
        self.window.make_current_project(alpha)
        self.assertIs(self.window.current_project(), alpha)
        self.assertEqual(self.window._project_prefs.get("tabWidth"), 3)
        self.assertTrue(self.window.close_project(project=alpha))
        self.assertEqual(self.names(), ["beta"])
        self.assertEqual(self.window.current_project().name, "beta")

    def test_each_project_prefs_for_its_files(self):
        self.open("alpha")
        self.open("beta")
        alpha_file = os.path.join(os.path.dirname(self.paths["alpha"]), "alpha.txt")
        beta_file = os.path.join(os.path.dirname(self.paths["beta"]), "beta.txt")
        self.assertEqual(self.window._prefs_parent_for(alpha_file).get("tabWidth"), 3)
        self.assertEqual(self.window._prefs_parent_for(beta_file).get("tabWidth"), 5)
        self.assertIs(self.window._prefs_parent_for(os.path.join(self.tmp.name, "x.txt")),
                      get_global_prefs())

    def test_close_all(self):
        self.open("alpha")
        self.open("beta")
        self.window._komodo_commands()["cmd_closeAllProjects"].run()
        self.assertEqual(self.names(), [])
        self.assertIsNone(self.window.current_project())

    def test_toolbox_has_every_project(self):
        self.open("alpha")
        self.open("beta")
        model = self.window._toolbox_view.model()
        labels = [model.item(i).text() for i in range(model.rowCount())]
        self.assertEqual(labels[:2], ["alpha", "beta"])

    def test_switch_to_single_keeps_current(self):
        self.open("alpha")
        self.open("beta")
        get_global_prefs().set(MULTIPLE_PROJECTS_PREF, False)
        self.assertEqual(self.names(), ["beta"])
        self.assertEqual(self.window._places.projects_tree.objectName(), "placesSubpanelProjects_SPV")

    def test_workspace(self):
        self.open("alpha")
        self.open("beta")
        saved = {}
        with mock.patch.object(windows, "save", lambda _p, num, state, _r: saved.update(state)):
            self.window._save_open_files(restore_on_restart=True)
        self.assertEqual(saved["opened_projects"], [os.path.abspath(p) for p in
                                                    (self.paths["alpha"], self.paths["beta"])])
        self.assertEqual(saved["current_project"], os.path.abspath(self.paths["beta"]))
        other = MainWindow(restore=False)
        self.addCleanup(other.deleteLater)
        self.addCleanup(other.close_without_asking)
        with mock.patch.object(windows, "workspaces", return_value={7: saved}):
            other._restore_window_workspace(7)
        self.assertEqual([p.name for p in other.open_projects()], ["alpha", "beta"])
        self.assertEqual(other.current_project().name, "beta")

    def test_context_menu_of_other_project(self):
        self.open("alpha")
        self.open("beta")
        tree = self.window._places.projects_tree
        rect = tree.visualRect(tree.model().index(0, 0))
        actions = []

        class Menu(QMenu):
            def exec(self, *_args):
                actions.extend(a.text() for a in self.actions())
        with mock.patch("qtedit.main_window.QMenu", Menu):
            self.window._show_project_context_menu(rect.center())
        self.assertEqual([a for a in actions if a], [
            "Open Project In New Window", "Show Project in Places", "Make Active Project", "Close Project",
            "Save Project", "Save Project As...", "Rename Project...", "Revert Project", "Refresh Status",
            "Compare File With...", "Add", "Export Package...", "Create Template From Project...",
            "Source Code Control", "Show in File Manager", "Remove", "Project Preferences"])

    def mpv_menu(self, project, node=None):
        menu = QMenu()
        self._menus = getattr(self, "_menus", []) + [menu]
        self.window._fill_project_context_menu_mpv(menu, project, node)
        return {a.text(): a for a in menu.actions() if not a.isSeparator()}

    def test_mpv_menu(self):
        self.open("alpha")
        alpha = self.window.current_project()
        self.open("beta")
        beta = self.window.current_project()
        items = self.mpv_menu(alpha)
        self.assertFalse(items["Open Project In New Window"].isEnabled())
        self.assertTrue(items["Make Active Project"].isEnabled())
        self.assertFalse(self.mpv_menu(beta)["Make Active Project"].isEnabled())
        self.assertFalse(items["Save Project"].isEnabled())
        self.assertFalse(items["Remove"].isEnabled())
        # Every item acts on the clicked project, which stays inactive.
        with mock.patch.object(QInputDialog, "getText", return_value=("Added", True)):
            items["Add"].menu().actions()[1].trigger()
        self.assertEqual(alpha.folders[-1].name, "Added")
        self.assertIs(self.window.current_project(), beta)
        alpha.dirty = True
        reverted = self.mpv_menu(alpha)["Revert Project"]
        self.assertTrue(reverted.isEnabled())
        reverted.trigger()
        self.assertIs(self.window.current_project(), beta)
        alpha = next(p for p in self.window.open_projects() if p.name == "alpha")
        self.assertEqual(alpha.folders[-1].name, "Added")  # saved when added
        with mock.patch("qtedit.main_window.file_prefs.open_dialog") as dialog:
            self.mpv_menu(alpha)["Project Preferences"].trigger()
        self.assertIs(dialog.call_args.kwargs["project"], alpha)
        renamed = os.path.join(os.path.dirname(alpha.path), "renamed.komodoproject")
        with mock.patch("qtedit.main_window.prompt", return_value="renamed.komodoproject"):
            self.mpv_menu(alpha)["Rename Project..."].trigger()
        self.assertTrue(os.path.exists(renamed))
        self.assertIn(os.path.abspath(renamed), [os.path.abspath(p.path) for p in self.window.open_projects()])
        self.assertIn(beta, self.window.open_projects())
        # Groups and files of a project that isn't current.
        project_model.add_group(beta, "Group")
        group = beta.folders[-1]
        path = os.path.join(self.tmp.name, "beta", "beta.txt")
        open(path, "a").close()
        project_model.add_file(beta, path, group)
        self.assertEqual(list(self.mpv_menu(beta, group)),
                         ["Rename...", "Add", "Import Package...", "Export As Project File...",
                          "Export Package...", "Show in File Manager", "Remove"])
        self.window._rename_project_group(beta, group, ask=lambda _old: "Renamed")
        self.assertEqual(project_model.load_project(beta.path).folders[-1].name, "Renamed")
        file_items = self.mpv_menu(beta, group.files[0])
        self.assertEqual(list(file_items), ["Open File", "Refresh Status", "Compare File With...",
                                            "Source Code Control", "Show in File Manager", "Remove"])
        with mock.patch.object(self.window, "open_file") as opened:
            file_items["Open File"].trigger()
        opened.assert_called_once_with(path)
        file_items["Remove"].trigger()
        self.assertEqual(group.files, [])

    def test_mpv_packages(self):
        """The legacy package items, on a project that isn't current."""
        from qtedit import project_templates
        self.open("alpha")
        alpha = self.window.current_project()
        self.open("beta")
        beta = self.window.current_project()
        items = self.mpv_menu(alpha)
        self.assertEqual(list(items)[list(items).index("Add"):],
                         ["Add", "Export Package...", "Create Template From Project...", "Source Code Control",
                          "Show in File Manager", "Remove", "Project Preferences"])
        project_model.add_group(alpha, "Docs")
        group = alpha.folders[-1]
        project_model.add_file(alpha, os.path.join(self.tmp.name, "alpha", "alpha.txt"), group)
        kpz = os.path.join(self.tmp.name, "docs.kpz")
        self.assertEqual(self.window._export_project_package(alpha, group, ask=lambda: kpz), kpz)
        # Into a group of beta, the current project.
        project_model.add_group(beta, "Imports")
        imported = self.window._import_project_package(beta, beta.folders[-1], ask=lambda: kpz)
        self.assertEqual(imported.name, "docs")
        self.assertIs(beta.folders[-1].folders[-1], imported)
        copy = project_model.file_path(beta, imported.folders[0].files[0])
        with open(copy) as f:
            self.assertEqual(f.read(), "alpha")
        self.assertNotEqual(copy, os.path.join(self.tmp.name, "alpha", "alpha.txt"))
        # A group as a project file of its own.
        exported = os.path.join(self.tmp.name, "exported.komodoproject")
        self.window._export_group_as_project_file(alpha, group, ask=lambda: exported)
        loaded = project_model.load_project(exported)
        self.assertEqual(project_model.file_path(loaded, loaded.folders[0].files[0]),
                         os.path.join(self.tmp.name, "alpha", "alpha.txt"))
        self.assertIs(project_model.project_prefs(loaded)["import_live"], False)
        # A template, listed by Project > New From Template.
        alpha.dirty = True
        with mock.patch.object(self.window, "_save_project") as save:
            self.assertIsNone(self.window._create_project_template(alpha, ask_save=lambda: "No"))
            save.assert_not_called()
            template = self.window._create_project_template(
                alpha, ask=lambda: os.path.join(project_templates.user_dir(), "My Templates", "Alpha.kpz"),
                ask_save=lambda: "Yes")
            save.assert_called_once_with(alpha)
        self.addCleanup(os.remove, template)
        self.assertIn(template, project_templates.template_tree([], project_templates.user_dir())[1])
        new, _tools = project_templates.create_project(template, os.path.join(self.tmp.name, "new", "n.komodoproject"))
        self.assertEqual(new.folders[0].name, "Docs")
        self.assertTrue(os.path.isfile(project_model.file_path(new, new.folders[0].files[0])))
        self.assertEqual(self.window.current_project(), beta)
        # No templates of remote items.
        project_model.add_file(alpha, "sftp://host/x.txt")
        with mock.patch("qtedit.main_window.alert") as alert:
            self.assertIsNone(self.window._create_project_template(alpha, ask=lambda: self.fail()))
        self.assertIn("sftp://host/x.txt", alert.call_args.args[2])


class ProjectsContextMenuTestCase(_Base):
    """placesSubpanelProjectsContextMenu_SPV."""
    multiple = False

    def menu(self, project_path, node):
        menu = self._menu = QMenu()
        self.window._fill_project_context_menu(menu, project_path, node)
        return {a.text(): a for a in menu.actions() if not a.isSeparator()}

    def test_project_rows(self):
        self.open("alpha")
        current = self.menu(self.paths["alpha"], None)
        self.assertEqual(list(current), [
            "Show in Places", "Close Project", "Save Project", "Save Project As...", "Rename Project...",
            "Revert Project", "Add", "Source Code Control", "Open Project", "Open Project In New Window",
            "Remove from Recent Projects", "Project Preferences"])
        self.assertTrue(current["Close Project"].isEnabled())
        self.assertFalse(current["Save Project"].isEnabled())  # not dirty
        self.assertFalse(current["Open Project"].isEnabled())
        self.assertTrue(current["Project Preferences"].isEnabled())
        self.assertEqual([a.text() for a in current["Add"].menu().actions()], [
            "New File...", "New Group...", "Existing File...", "Existing Folder...",
            "Existing Remote File...", "Existing Remote Folder..."])

        recent = self.menu(self.paths["beta"], None)
        self.assertFalse(recent["Close Project"].isEnabled())
        self.assertFalse(recent["Add"].isEnabled())
        self.assertTrue(recent["Open Project"].isEnabled())
        self.assertTrue(recent["Remove from Recent Projects"].isEnabled())
        self.assertFalse(recent["Project Preferences"].isEnabled())

    def test_items(self):
        self.open("alpha")
        project = self.window._project
        project_model.add_group(project, "Group")
        group = project.folders[-1]
        path = os.path.join(self.tmp.name, "alpha", "alpha.txt")
        project_model.add_file(project, path, group)
        self.assertEqual(list(self.menu(None, group)), ["Add", "Show in File Manager", "Remove"])
        self.assertFalse(self.menu(None, group)["Show in File Manager"].isEnabled())
        file_menu = self.menu(None, group.files[0])
        self.assertEqual(list(file_menu), ["Source Code Control", "Show in File Manager", "Remove"])
        self.assertTrue(file_menu["Show in File Manager"].isEnabled())
        file_menu["Remove"].trigger()
        self.assertEqual(group.files, [])

        # New File... goes into the group and is opened.
        with mock.patch.object(self.window, "open_file") as open_file:
            new = self.window._new_project_file(group, ask=lambda: "new.txt")
        self.assertTrue(os.path.isfile(new))
        self.assertEqual(project_model.file_path(project, group.files[0]), new)
        open_file.assert_called_once_with(new)

    def test_remote_files_and_folders(self):
        self.open("alpha")
        project = self.window._project
        uri = "sftp://me@example.org/home/me/site"
        self.assertTrue(self.window._add_remote_to_project(
            browse=lambda mode, title: [uri + "/index.html"]))
        self.assertEqual(project.files[-1].url, uri + "/index.html")
        self.assertEqual(project_model.file_path(project, project.files[-1]), uri + "/index.html")
        listing = {uri: [("img", True), ("a b.txt", False), ("x.pyc", False)], uri + "/img": [("logo.png", False)]}

        class Service:
            def connection_for_uri(self, u):
                class Connection:
                    def list(self, _path, refresh=False):
                        return [SimpleNamespace(is_dir=d, name=n) for n, d in listing[u]]
                return Connection(), u, None
        self.window._places.remote_service = Service()
        self.assertTrue(self.window._add_remote_to_project(folder=True, browse=lambda mode, title: [uri]))
        folder = project.folders[-1]
        self.assertEqual((folder.name, folder.url), ("site", uri + "/"))
        self.assertEqual([f.url for f in folder.files], [uri + "/a%20b.txt"])
        self.assertEqual(folder.folders[0].files[0].url, uri + "/img/logo.png")
        # It survives a save and load.
        loaded = project_model.load_project(project.path)
        self.assertEqual(loaded.folders[-1].folders[0].files[0].url, uri + "/img/logo.png")

    def test_remove_from_recent_projects(self):
        from qtedit import mru
        self.open("alpha")
        self.open("beta")
        prefs = get_global_prefs()
        self.assertIn(os.path.abspath(self.paths["alpha"]),
                      [os.path.abspath(p) for p in mru.entries(prefs, mru.PROJECT_LIST)])
        self.menu(self.paths["alpha"], None)["Remove from Recent Projects"].trigger()
        self.assertNotIn(os.path.abspath(self.paths["alpha"]),
                         [os.path.abspath(p) for p in mru.entries(prefs, mru.PROJECT_LIST)])

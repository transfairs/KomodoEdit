import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from qtedit import mru  # noqa: E402
from qtedit.prefs import DEFAULT_PREFS, PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])


class MruTestCase(unittest.TestCase):
    def setUp(self):
        # Never the global (on-disk) prefs.
        self.prefs = PrefSet()
        for name, value in DEFAULT_PREFS.items():
            self.prefs.set(name, value)
        self.tmp = tempfile.TemporaryDirectory()
        self.paths = []
        for i in range(8):
            path = os.path.join(self.tmp.name, f"p{i}.komodoproject")
            open(path, "w").close()
            self.paths.append(path)
        self.menu = QMenu()

    def tearDown(self):
        self.menu.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def labels(self, menu):
        return [a.text() for a in menu.actions() if not a.isSeparator()]

    def test_add_moves_to_top_and_trims(self):
        self.prefs.set("mruFileSize", 3)
        for path in ("a", "b", "c", "a", "d"):
            mru.add(self.prefs, mru.FILE_LIST, path)
        self.assertEqual(mru.entries(self.prefs, mru.FILE_LIST), ["d", "a", "c"])

    def test_templates_listed_recent_first(self):
        from qtedit.toolbox.model import ToolboxItem
        from qtedit.toolbox.template_choice import TemplateChoiceDialog
        self.assertEqual(mru.size(self.prefs, mru.TEMPLATE_LIST), 10)  # Komodo's default
        self.prefs.set("mruTemplateSize", 2)
        for path in ("/t/a", "/t/b", "/t/c"):
            mru.add(self.prefs, mru.TEMPLATE_LIST, path)
        self.assertEqual(mru.entries(self.prefs, mru.TEMPLATE_LIST), ["/t/c", "/t/b"])
        items = [([], ToolboxItem(name=n, type="template", value="", path="/t/" + n)) for n in "abcd"]
        dialog = TemplateChoiceDialog(items, recent=mru.entries(self.prefs, mru.TEMPLATE_LIST))
        self.addCleanup(dialog.deleteLater)
        self.assertEqual([dialog.list.item(i).text() for i in range(4)], ["c", "b", "a", "d"])
        self.assertEqual(dialog.selected().name, "c")

    def test_empty_menu(self):
        mru.fill_menu(self.menu, self.prefs, mru.FILE_LIST, print)
        self.assertEqual(self.labels(self.menu), ["No Recent Files"])
        self.assertFalse(self.menu.actions()[0].isEnabled())

    def test_projects_menu_limit_more_and_missing_files(self):
        os.unlink(self.paths[0])
        for path in reversed(self.paths):
            mru.add(self.prefs, mru.PROJECT_LIST, path)
        opened = []
        mru.fill_menu(self.menu, self.prefs, mru.PROJECT_LIST, opened.append, limit=5,
                      manage=("&Manage the Most Recent Projects List", None))
        labels = self.labels(self.menu)
        self.assertEqual(labels[:5], ["&1 p1", "&2 p2", "&3 p3", "&4 p4", "&5 p5"])
        self.assertEqual(labels[5:], ["&More", "&Manage the Most Recent Projects List"])
        more = self.menu.actions()[5].menu()
        self.assertEqual(self.labels(more), ["&1 p6", "&2 p7"])
        self.menu.actions()[0].trigger()
        self.assertEqual(opened, [self.paths[1]])
        self.assertNotIn(self.paths[0], mru.entries(self.prefs, mru.PROJECT_LIST))

    def test_closed_tabs_stack(self):
        tabs = mru.ClosedTabs()
        tabs.fill_menu(self.menu, print)
        self.assertEqual(self.labels(self.menu), ["No tabs to reopen"])
        for path in ("/x/a.py", "/x/b.py", "/x/a.py"):
            tabs.note(path)
        self.menu.clear()
        tabs.fill_menu(self.menu, print, "Ctrl+Shift+T")
        self.assertEqual(self.labels(self.menu), ["&1 a.py\tCtrl+Shift+T", "&2 b.py"])
        self.assertEqual(tabs.pop(), "/x/a.py")

    def test_display_path(self):
        path = os.path.join(os.sep, "home", "u", "work", "app.komodoproject")
        self.assertEqual(mru.display_path(path), path)
        self.assertEqual(mru.display_path(path, "basename"), "app.komodoproject")
        self.assertEqual(mru.display_path(path, "parent_1"), os.path.join("...", "work", "app.komodoproject"))
        self.assertEqual(mru.display_path(path, "parent_2"), os.path.join("...", "u", "work", "app.komodoproject"))


class ManageTestCase(unittest.TestCase):
    def test_manage_projects_list(self):
        from unittest import mock
        from qtedit import main_window
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
        saved = (prefs.get(mru.PROJECT_LIST), prefs.get("mru_project_path_display"))
        window = main_window.MainWindow()
        try:
            prefs.set(mru.PROJECT_LIST, ["/a/b/one.komodoproject", "/a/c/two.komodoproject"])
            prefs.set("mru_project_path_display", "basename")
            with mock.patch.object(main_window, "select_from_list", return_value=[0]) as select:
                window.manage_mru_list(mru.PROJECT_LIST)
            args, kwargs = select.call_args
            self.assertEqual(args[1:4], ("Manage the projects MRU List",
                                         "Select the projects to remove from the Most-Recently-Used list",
                                         ["one.komodoproject", "two.komodoproject"]))
            self.assertTrue(kwargs["default_none"])
            self.assertEqual(prefs.get(mru.PROJECT_LIST), ["/a/c/two.komodoproject"])
        finally:
            prefs.set(mru.PROJECT_LIST, saved[0])
            prefs.set("mru_project_path_display", saved[1])
            window.close_without_asking()
            window.deleteLater()
            _app.processEvents()

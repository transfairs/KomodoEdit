import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu, QWidget  # noqa: E402

from qtedit.statusbar import Breadcrumbs, OverflowCrumb  # noqa: E402

_app = QApplication.instance() or QApplication([])


class BreadcrumbOverflowTestCase(unittest.TestCase):
    """breadcrumbs.js checkOverflow(): a "..." button for the leading
    crumbs that don't fit; the first crumb left gets the first-child
    margin."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "aaaa", "bbbb", "cccc", "file.py")
        os.makedirs(os.path.dirname(self.path))
        open(self.path, "w").close()
        # In a parent: a top-level window can't get narrower than its layout.
        self.window = QWidget()
        self.bar = Breadcrumbs(self.window)
        self.bar.set_path(self.path)
        self.window.show()

    def tearDown(self):
        self.window.deleteLater()

    def fit(self, width):
        self.bar.resize(width, 30)
        QApplication.processEvents()
        self.bar._update_overflow()

    def test_everything_fits(self):
        self.fit(5000)
        self.assertTrue(self.bar._overflow.isHidden())
        self.assertEqual(self.bar.overflown_crumbs(), [])
        self.assertEqual(self.bar._crumbs[0]._style["margin_left"], self.bar._first_margin)

    def test_leading_crumbs_go_into_the_overflow_menu(self):
        crumbs = self.bar._crumbs
        tail = sum(c.sizeHint().width() for c in crumbs[-2:])
        self.fit(tail + OverflowCrumb.WIDTH + 4 + 2)
        self.assertFalse(self.bar._overflow.isHidden())
        hidden = self.bar.overflown_crumbs()
        self.assertEqual(hidden, crumbs[:-2])
        self.assertEqual(crumbs[-2]._style["margin_left"], self.bar._first_margin)
        self.assertEqual(crumbs[0]._style["margin_left"], 0)
        self.assertEqual(self.bar._overflow.width(), OverflowCrumb.WIDTH)

    def test_the_file_crumb_always_stays(self):
        self.fit(10)
        self.assertEqual(self.bar.overflown_crumbs(), self.bar._crumbs[:-1])
        self.assertFalse(self.bar._crumbs[-1].isHidden())


class CrumbMenuTestCase(unittest.TestCase):
    """The breadcrumbMenupopupTemplate items, the filter, and the crumbs'
    modifier clicks."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = os.path.join(self.tmp.name, "proj")
        os.makedirs(os.path.join(self.dir, "src"))
        os.makedirs(os.path.join(self.dir, "empty"))
        for name in ("alpha.py", "beta.txt", "main.py"):
            open(os.path.join(self.dir, name), "w").close()
        self.path = os.path.join(self.dir, "main.py")
        self.window = QWidget()
        self.bar = Breadcrumbs(self.window)
        self.bar.set_path(self.path)
        self.got = []
        for name in ("fast_open_requested", "find_requested", "show_in_places_requested",
                     "open_requested", "file_menu_requested"):
            getattr(self.bar, name).connect(lambda value, n=name: self.got.append((n, value)))

    def tearDown(self):
        self.window.deleteLater()

    def menu(self, directory):
        menu = self._menu = QMenu()
        self.bar._fill_menu(menu, directory)
        return menu

    def test_items(self):
        menu = self.menu(self.dir)
        labels = [a.text() for a in menu.actions()]
        self.assertEqual(labels[:5], ["empty", "src", "alpha.py", "beta.txt", "main.py"])
        self.assertEqual(labels[6:10], ["Fast Open Here\tCtrl+Shift+Click", "Find in Folder\tCtrl+Click",
                                        "Show in Places\tShift+Click", "Reload"])
        self.assertTrue(menu.actions()[5].isSeparator())
        menu.actions()[6].trigger()
        menu.actions()[7].trigger()
        menu.actions()[8].trigger()
        self.assertEqual(self.got, [("fast_open_requested", self.dir), ("find_requested", self.dir),
                                    ("show_in_places_requested", self.dir)])
        # An empty folder: no entries, no separator before the items.
        empty = self.menu(os.path.join(self.dir, "empty"))
        self.assertEqual(empty.actions()[0].text(), "Fast Open Here\tCtrl+Shift+Click")

    def test_filter(self):
        menu = self.menu(self.dir)
        box = menu.actions()[-1].defaultWidget()
        self.assertEqual(box.placeholderText(), "Filter")
        box.setText("PY")
        visible = [a.text() for a in menu.actions()[:5] if a.isVisible()]
        self.assertEqual(visible, ["alpha.py", "main.py"])
        self.assertTrue(all(a.isVisible() for a in menu.actions()[6:10]))
        box.setText("a py")  # a space matches anything
        self.assertEqual([a.text() for a in menu.actions()[:5] if a.isVisible()], ["alpha.py", "main.py"])
        box.setText("ma")
        box.returnPressed.emit()
        self.assertEqual(self.got, [("open_requested", self.path)])
        menu.aboutToHide.emit()
        self.assertEqual(box.text(), "")

    def test_clicks(self):
        folder_crumb, file_crumb = self.bar._crumbs[-2], self.bar._crumbs[-1]
        for modifiers, signal in ((Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
                                   "fast_open_requested"),
                                  (Qt.KeyboardModifier.ShiftModifier, "show_in_places_requested"),
                                  (Qt.KeyboardModifier.ControlModifier, "find_requested")):
            self.got.clear()
            with mock.patch.object(QApplication, "keyboardModifiers", return_value=modifiers):
                folder_crumb.click()
            self.assertEqual(self.got, [(signal, self.dir)])
        self.got.clear()
        file_crumb.click()
        self.assertEqual(self.got[0][0], "file_menu_requested")

    def test_reload(self):
        old = list(self.bar._crumbs)
        self.bar.reload()
        self.assertEqual([c.text() for c in self.bar._crumbs], [c.text() for c in old])
        self.assertFalse(set(self.bar._crumbs) & set(old))

    def test_main_window(self):
        from qtedit.main_window import MainWindow
        window = MainWindow(restore=False)
        try:
            crumbs = window.status_bar.breadcrumbs
            crumbs.fast_open_requested.emit(self.dir)
            commando = window.commando()
            self.assertEqual(commando.scope.id, "scope-files")
            self.assertEqual(commando.subscope.data["path"], self.dir)
            commando.hide()
            with mock.patch.object(window, "open_find_bar") as find:
                crumbs.find_requested.emit(self.dir)
            self.assertEqual(find.call_args.kwargs["dirs"], self.dir)
            with mock.patch.object(window._places, "show_file") as show:
                crumbs.show_in_places_requested.emit(self.dir)
            show.assert_called_once_with(self.dir)
        finally:
            window.close_without_asking()
            window.deleteLater()
            _app.processEvents()

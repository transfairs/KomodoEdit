import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QIcon  # noqa: E402
from PySide6.QtWidgets import QApplication, QTabWidget, QWidget  # noqa: E402

from qtedit import openfiles  # noqa: E402
from qtedit.openfiles import OpenFilesOrder, OpenFilesView, OpenView, group_name  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.tabbar import KomodoTabBar  # noqa: E402

_app = QApplication.instance() or QApplication([])


def view(title, path="", language="Text", **kw):
    return OpenView(object(), title, path, language, **kw)


class OrderTestCase(unittest.TestCase):
    def order(self, views, **options):
        order = OpenFilesOrder(lambda v: views.index(v))
        for key, value in options.items():
            setattr(order, key, value)
        for v in views:
            order.insert(v)
        return order

    def test_grouped_by_language_then_name(self):
        """Komodo 12.10 with the demo files (docs/reference)."""
        views = [view("alpha.py", "/d/alpha.py", "Python3"), view("beta.py", "/d/beta.py", "Python3"),
                 view("gamma.js", "/d/gamma.js", "JavaScript"), view("style.css", "/d/style.css", "CSS"),
                 view("notes.txt", "/d/notes.txt", "Text"), view("beta.py", "/d/sub/beta.py", "Python3"),
                 view("index.html", "/d/index.html", "HTML")]
        rows = self.order(views).rows()
        self.assertEqual([r[1] if r[0] == "group" else r[1].title for r in rows], [
            "CSS", "style.css", "HTML", "index.html", "JavaScript", "gamma.js",
            "Python3", "alpha.py", "beta.py", "beta.py", "Text", "notes.txt"])
        self.assertEqual({v.path for v in self.order(views).duplicates()},
                         {"/d/beta.py", "/d/sub/beta.py"})

    def test_descending_and_ungrouped(self):
        views = [view("b"), view("a"), view("c")]
        order = self.order(views, grouping=False, direction="DESC")
        self.assertEqual([v.title for v in order.views], ["c", "b", "a"])
        self.assertTrue(all(r[0] == "file" for r in order.rows()))

    def test_by_index(self):
        views = [view("b"), view("a"), view("c")]
        order = self.order(views, sort_option="byIndex")
        self.assertEqual([v.title for v in order.views], ["b", "a", "c"])

    def test_usage_only_counts_on_resort(self):
        a, b = view("a"), view("b")
        order = self.order([a, b], grouping=False, sort_option="byAccessNo")
        self.assertEqual(order.views, [a, b])
        a.access_no = 5
        self.assertEqual(order.views, [a, b])
        order.resort()
        self.assertEqual(order.views, [a, b])
        b.access_no = 9
        self.assertEqual(order.views, [a, b])  # no reshuffle until re-sorted
        order.resort()
        self.assertEqual(order.views, [b, a])  # most used first

    def test_splits_come_in_pane_order_under_a_divider(self):
        """groupers.bySplit: the second pane's views follow the first's,
        each pane with its own groups, a split-item row between them."""
        views = [view("b.py", language="Python", split=1), view("a.py", language="Python"),
                 view("c.js", language="JavaScript", split=1), view("d.py", language="Python")]
        rows = self.order(views).rows()
        self.assertEqual([r[0] if r[0] == "split" else r[1] if r[0] == "group" else r[1].title
                          for r in rows],
                         ["Python", "a.py", "d.py", "split", "JavaScript", "c.js", "Python", "b.py"])
        unsplit = self.order([view("x"), view("y")]).rows()
        self.assertNotIn(("split",), unsplit)

    def test_group_names(self):
        v = view("x.py", "/p/app/models/x.py", "Python")
        self.assertEqual(group_name("byExt", v), ".py")
        self.assertEqual(group_name("byExt", view("Text-1.txt")), ".txt")
        self.assertEqual(group_name("byFolder", v), "models")
        self.assertEqual(group_name("byFolder", view("Text-1.txt")), "(root)")
        self.assertEqual(group_name("byLocation", v, "/p"), "/app/models")
        self.assertEqual(group_name("byPattern", v, "/p"), "Model")
        self.assertEqual(group_name("byPattern", view("y.py", "/p/y.py", "Python"), "/p"), "Python")
        self.assertEqual(group_name("byLanguage", view("Quick Start", is_editor=False)), "Other")


class ViewTestCase(unittest.TestCase):
    def setUp(self):
        self.tabs = QTabWidget()
        self.tabs.setTabBar(KomodoTabBar())
        self.info = {}
        self.prefs = PrefSet()
        self.view = OpenFilesView(self.tabs, self.prefs, self.describe, lambda v: QIcon())
        self.tabs.tabBar().tabs_changed.connect(self.view.refresh)
        self.tabs.currentChanged.connect(lambda _i: self.view.refresh())

    def tearDown(self):
        self.tabs.deleteLater()
        self.view.deleteLater()
        _app.processEvents()

    def describe(self, widget):
        return dict(self.info[widget])

    def add(self, title, language):
        widget = QWidget()
        self.info[widget] = dict(title=title, path=f"/d/{title}", language=language,
                                 is_editor=True, dirty=False)
        self.tabs.addTab(widget, title)
        return widget

    def rows(self):
        lst = self.view._list
        return [lst.item(i).data(openfiles.ROW_VIEW).title if lst.item(i).data(openfiles.ROW_VIEW)
                else lst.item(i).text() for i in range(lst.count())]

    def test_follows_tabs(self):
        self.assertEqual(self.view._label.text(), "Open Files: 0")
        a = self.add("a.py", "Python")
        self.add("b.js", "JavaScript")
        self.tabs.setCurrentIndex(0)
        self.assertEqual(self.rows(), ["JavaScript", "b.js", "Python", "a.py"])
        self.assertEqual(self.view._label.text(), "Open Files: 2")
        self.assertEqual(self.view._list.currentRow(), 3)
        self.info[a]["language"] = "Text"
        self.view.refresh()
        self.assertEqual(self.rows(), ["JavaScript", "b.js", "Text", "a.py"])
        self.tabs.removeTab(1)
        self.assertEqual(self.rows(), ["Text", "a.py"])

    def test_split_editor(self):
        from qtedit.split_tabs import SplitTabs
        tabs = SplitTabs(KomodoTabBar)
        self.addCleanup(tabs.deleteLater)
        view = OpenFilesView(tabs, self.prefs, self.describe, lambda v: QIcon())
        self.addCleanup(view.deleteLater)
        for bar in tabs.tab_bars():
            bar.tabs_changed.connect(view.refresh)
        tabs.currentChanged.connect(lambda _i: view.refresh())
        widgets = []
        for title in ("a.py", "b.py"):
            widget = QWidget()
            self.info[widget] = dict(title=title, path=f"/d/{title}", language="Python",
                                     is_editor=True, dirty=False)
            tabs.addTab(widget, title)
            widgets.append(widget)
        view.refresh()
        self.assertEqual(view._list.count(), 3)
        tabs.move_to_other_group(widgets[0])
        view.refresh()
        lst = view._list
        kinds = [lst.item(i).data(openfiles.ROW_KIND) for i in range(lst.count())]
        self.assertEqual(kinds, ["group", "file", "split", "group", "file"])
        self.assertEqual(lst.item(1).data(openfiles.ROW_VIEW).title, "b.py")
        self.assertEqual(lst.item(4).data(openfiles.ROW_VIEW).title, "a.py")
        delegate = lst.itemDelegate()
        self.assertEqual(delegate.sizeHint(None, lst.model().index(2, 0)).height(), 16)
        self.assertFalse(lst.item(2).flags() & openfiles.Qt.ItemFlag.ItemIsSelectable)
        lst.resize(200, 300)
        lst.grab()  # paints the divider

    def test_drag_and_drop(self):
        from PySide6.QtCore import QMimeData, QPoint, QPointF, QUrl, Qt
        from PySide6.QtGui import QDropEvent
        self.prefs.set(openfiles.PREF_SORTING_TYPE, "byIndex")
        self.prefs.set(openfiles.PREF_GROUPING, False)
        self.view._load_prefs()
        a, b, c = (self.add(t, "Python") for t in ("a.py", "b.py", "c.py"))
        self.view.resort()
        lst = self.view._list
        lst.resize(200, 300)
        self.assertEqual(self.rows(), ["a.py", "b.py", "c.py"])
        # Where a drop goes: the row, or past its lower half the next.
        rect = lst.visualItemRect(lst.item(1))
        self.assertEqual(lst.drop_target(QPoint(5, rect.top() + 1)), 1)
        self.assertEqual(lst.drop_target(QPoint(5, rect.bottom() - 1)), 2)
        self.assertEqual(lst.drop_target(QPoint(5, 290)), -1)
        lst._set_drop_row(1)
        lst.grab()  # paints the indicator
        lst.row_dropped.emit(2, 0)  # c before a
        self.assertEqual([self.tabs.widget(i) for i in range(3)], [c, a, b])
        self.assertEqual(self.rows(), ["c.py", "a.py", "b.py"])
        self.assertIs(self.tabs.currentWidget(), c)
        lst.row_dropped.emit(0, -1)  # c to the end
        self.assertEqual([self.tabs.widget(i) for i in range(3)], [a, b, c])
        lst.row_dropped.emit(0, 1)  # onto itself's next row: stays
        self.assertEqual([self.tabs.widget(i) for i in range(3)], [a, b, c])
        # Files from elsewhere are opened.
        dropped = []
        self.view.files_dropped.connect(dropped.append)
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile("/d/x.txt"), QUrl("https://example.com/y")])
        event = QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, mime, Qt.MouseButton.NoButton,
                           Qt.KeyboardModifier.NoModifier)
        lst.dropEvent(event)
        self.assertEqual(dropped, [["/d/x.txt"]])

    def test_drag_into_the_other_pane(self):
        from qtedit.split_tabs import SplitTabs
        tabs = SplitTabs(KomodoTabBar)
        self.addCleanup(tabs.deleteLater)
        view = OpenFilesView(tabs, self.prefs, self.describe, lambda v: QIcon())
        self.addCleanup(view.deleteLater)
        widgets = []
        for title in ("a.py", "b.py", "c.py"):
            widget = QWidget()
            self.info[widget] = dict(title=title, path=f"/d/{title}", language="Python",
                                     is_editor=True, dirty=False)
            tabs.addTab(widget, title)
            widgets.append(widget)
        a, b, c = widgets
        tabs.move_to_other_group(a)
        view.refresh()
        lst = view._list
        rows = [lst.item(i).data(openfiles.ROW_VIEW) for i in range(lst.count())]
        titles = [r.title if r else None for r in rows]
        self.assertEqual(titles, [None, "b.py", "c.py", None, None, "a.py"])
        # c onto the second pane's group row: before a, in that pane.
        lst.row_dropped.emit(2, 4)
        self.assertIs(tabs.group_of(c), tabs.groups[1])
        self.assertEqual([tabs.groups[1].widget(i) for i in range(2)], [c, a])
        # b below everything: the end of the last pane.
        lst.row_dropped.emit(1, -1)
        self.assertEqual([tabs.groups[1].widget(i) for i in range(3)], [c, a, b])

    def test_click_and_close(self):
        self.add("a.py", "Python")
        b = self.add("b.py", "Python")
        activated, closed = [], []
        self.view.activated.connect(activated.append)
        self.view.close_requested.connect(closed.append)
        self.view._list.itemClicked.emit(self.view._list.item(2))
        self.assertEqual(activated, [1])
        self.view._on_close_clicked(2)
        self.assertEqual(closed, [[b]])
        self.view._on_close_clicked(0)  # the group row
        self.assertEqual(len(closed[1]), 2)

    def test_menu_and_prefs(self):
        self.add("b.py", "Python")
        self.add("a.js", "JavaScript")
        self.view._fill_menu()
        labels = [a.text() for a in self.view._menu.actions() if not a.isSeparator()]
        self.assertEqual(labels, [
            "Group Open Files", "Sort Tabs", "Group By Language", "Group By Extension",
            "Group By Folder", "Group By Location", "Group By Pattern", "Sort By Name",
            "Sort By Tab Index", "Sort By Last Opened", "Sort By Usage", "Sort Ascending",
            "Sort Descending", "Re-Sort List"])
        self.view._menu.actions()[0].trigger()  # grouping off
        self.assertIs(self.prefs.get(openfiles.PREF_GROUPING), False)
        self.assertEqual(self.rows(), ["a.js", "b.py"])

    def test_tab_sorting(self):
        self.prefs.set(openfiles.PREF_TAB_SORTING, True)
        self.view._load_prefs()
        self.view._order.grouping = False
        self.add("c.py", "Python")
        self.add("a.py", "Python")
        self.add("b.py", "Python")
        self.assertEqual([self.tabs.tabText(i) for i in range(3)], ["a.py", "b.py", "c.py"])


if __name__ == "__main__":
    unittest.main()

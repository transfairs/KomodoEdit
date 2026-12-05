import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QTabWidget, QWidget  # noqa: E402

from qtedit.openfiles import OpenFilesView  # noqa: E402
from qtedit.tabbar import KomodoTabBar  # noqa: E402

_app = QApplication.instance() or QApplication([])


class OpenFilesTestCase(unittest.TestCase):
    def setUp(self):
        self.tabs = QTabWidget()
        self.tabs.setTabBar(KomodoTabBar())
        self.view = OpenFilesView(self.tabs)
        self.tabs.tabBar().tabs_changed.connect(self.view.refresh)
        self.tabs.currentChanged.connect(lambda _index: self.view.refresh())
        self.tabs.show()

    def tearDown(self):
        self.tabs.deleteLater()
        self.view.deleteLater()
        _app.processEvents()

    def rows(self):
        return [self.view._list.item(i).text() for i in range(self.view._list.count())]

    def test_follows_tabs(self):
        self.assertEqual(self.view._label.text(), "Open Files: 0")
        self.tabs.addTab(QWidget(), "a.py")
        self.tabs.addTab(QWidget(), "b.js")
        self.tabs.setCurrentIndex(1)
        self.assertEqual(self.rows(), ["a.py", "b.js"])
        self.assertEqual(self.view._label.text(), "Open Files: 2")
        self.assertEqual(self.view._list.currentRow(), 1)
        self.tabs.setTabText(0, "a.py*")
        _app.processEvents()
        self.assertEqual(self.rows(), ["a.py*", "b.js"])
        self.tabs.removeTab(0)
        self.assertEqual(self.rows(), ["b.js"])

    def test_click_activates_tab(self):
        self.tabs.addTab(QWidget(), "a.py")
        self.tabs.addTab(QWidget(), "b.js")
        activated = []
        self.view.activated.connect(activated.append)
        self.view._list.itemClicked.emit(self.view._list.item(1))
        self.assertEqual(activated, [1])


if __name__ == "__main__":
    unittest.main()

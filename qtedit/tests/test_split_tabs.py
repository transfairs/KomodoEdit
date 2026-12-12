import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QTabBar  # noqa: E402

from qtedit.split_tabs import SplitTabs  # noqa: E402

_app = QApplication.instance() or QApplication([])


class SplitTabsTestCase(unittest.TestCase):

    def setUp(self):
        self.tabs = SplitTabs(QTabBar)
        self.tabs.show()
        self.widgets = [QLabel(str(i)) for i in range(3)]
        for w in self.widgets:
            self.tabs.addTab(w, w.text())
        self.changes = []
        self.tabs.currentChanged.connect(self.changes.append)

    def tearDown(self):
        self.tabs.close()

    def test_one_group_like_a_tab_widget(self):
        t = self.tabs
        self.assertEqual(t.count(), 3)
        self.assertFalse(t.is_split())
        self.assertTrue(t.groups[1].isHidden())
        self.assertEqual(t.indexOf(self.widgets[2]), 2)
        t.setCurrentIndex(1)
        self.assertIs(t.currentWidget(), self.widgets[1])
        self.assertEqual(self.changes, [1])
        self.assertEqual(t.tabText(2), "2")

    def test_move_numbers_across_groups(self):
        t = self.tabs
        index = t.move_to_other_group(self.widgets[0])
        self.assertTrue(t.is_split())
        self.assertFalse(t.groups[1].isHidden())
        self.assertEqual(index, 2)  # after view-1's two tabs
        self.assertIs(t.widget(0), self.widgets[1])
        self.assertIs(t.widget(2), self.widgets[0])
        self.assertIs(t.currentWidget(), self.widgets[0])
        self.assertIs(t.tabBar(2), t.groups[1].tabBar())
        self.assertEqual(t.local_index(2), 0)
        self.assertEqual(t.global_index(t.groups[1].tabBar(), 0), 2)
        t.addTab(QLabel("new"), "new")  # into the current group
        self.assertEqual(t.groups[1].count(), 2)
        t.setCurrentIndex(0)
        self.assertIs(t.active, t.groups[0])
        t.removeTab(t.indexOf(self.widgets[0]))
        t.removeTab(t.count() - 1)
        self.assertFalse(t.is_split())
        self.assertTrue(t.groups[1].isHidden())

    def test_emptied_group_hands_over(self):
        t = self.tabs
        t.move_to_other_group(self.widgets[2])
        t.removeTab(t.indexOf(self.widgets[2]))
        self.assertIs(t.active, t.groups[0])
        self.assertIsNotNone(t.currentWidget())

    def test_rotate(self):
        self.assertEqual(self.tabs.orientation(), Qt.Orientation.Vertical)
        self.tabs.rotate()
        self.assertEqual(self.tabs.orientation(), Qt.Orientation.Horizontal)


if __name__ == "__main__":
    unittest.main()

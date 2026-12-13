import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from qtedit.workspace import TYPE_HORIZONTAL, TYPE_ICONS, WIDGET_MIME, KoPane  # noqa: E402

_app = QApplication.instance() or QApplication([])


class KoPaneTestCase(unittest.TestCase):
    def setUp(self):
        self.left = KoPane("workspace_left_area", TYPE_ICONS)
        self.bottom = KoPane("workspace_bottom_area", TYPE_HORIZONTAL)
        self.places = QLabel("places")
        self.left.add_widget("placesViewbox", "Places", self.places)
        self.left.add_widget("scc-widget", "Git", QLabel("git"), "code-fork", visible=False)
        self.bottom.add_widget("runoutput-desc-tabpanel", "Command Output", QLabel("out"))

    def tearDown(self):
        for pane in (self.left, self.bottom):
            pane.set_customizing(False)
            pane.deleteLater()

    def test_take_and_add_keeps_label_and_state(self):
        label, widget, fallback, visible = self.left.take_widget("scc-widget")
        self.assertEqual((label, fallback, visible), ("Git", "code-fork", False))
        self.assertEqual(self.left.widget_ids(), ["placesViewbox"])
        self.bottom.add_widget("scc-widget", label, widget, fallback, visible=visible)
        self.assertEqual(self.bottom.widget_ids(), ["runoutput-desc-tabpanel", "scc-widget"])
        # A horizontal pane labels its tabs.
        self.assertEqual(self.bottom._tabs.tabText(1), "Git")
        self.assertFalse(self.bottom._tabs.isTabVisible(1))

    def test_drop_only_while_customizing(self):
        dropped = []
        self.bottom.widget_dropped.connect(dropped.append)
        mime = QMimeData()
        mime.setData(WIDGET_MIME, b"placesViewbox")

        def drop():
            event = QDropEvent(QPointF(5, 5), Qt.DropAction.MoveAction, mime,
                               Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
            self.bottom.dropEvent(event)

        drop()
        self.assertEqual(dropped, [])
        self.bottom.set_customizing(True)
        self.assertTrue(self.bottom.acceptDrops())
        drop()
        self.assertEqual(dropped, ["placesViewbox"])
        self.bottom.set_customizing(False)
        self.assertFalse(self.bottom.acceptDrops())


if __name__ == "__main__":
    unittest.main()

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from PySide6.QtWidgets import QBoxLayout, QTabBar  # noqa: E402

from qtedit.workspace import (TYPE_HORIZONTAL, TYPE_ICONS, TYPE_SIDEBAR, TYPE_VERTICAL,  # noqa: E402
                              WIDGET_MIME, KoPane)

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

    def test_tab_styles(self):
        """ko-pane[type]: icon tabs; labels without icons on the side
        panes, with icons on the bottom one; vertical tabs on the outer
        edge; a sidebar's label and widget list."""
        tabs = self.left._tabs
        self.assertEqual(tabs.tabText(0), "")
        self.left.set_type(TYPE_HORIZONTAL)
        self.assertEqual(tabs.tabText(0), "Places")
        self.assertTrue(tabs.tabIcon(0).isNull())
        self.assertFalse(self.bottom._tabs.tabIcon(0).isNull())
        self.left.set_type(TYPE_VERTICAL)
        self.assertEqual(tabs.shape(), QTabBar.Shape.RoundedWest)
        self.assertEqual(self.left._layout.direction(), QBoxLayout.Direction.LeftToRight)
        right = KoPane("workspace_right_area", TYPE_VERTICAL)
        self.addCleanup(right.deleteLater)
        self.assertEqual(right._tabs.shape(), QTabBar.Shape.RoundedEast)
        self.assertEqual(right._layout.direction(), QBoxLayout.Direction.RightToLeft)
        self.left.set_type(TYPE_SIDEBAR)
        self.assertTrue(tabs.isHidden())
        self.assertFalse(self.left._sidebar.isHidden())
        self.assertEqual(self.left._sidebar.label.text(), "Places")
        self.left.set_widget_visible("scc-widget", True)
        self.left._sidebar._fill_menu()
        actions = self.left._sidebar.menu.actions()
        self.assertEqual([(a.text(), a.isChecked()) for a in actions], [("Places", True), ("Git", False)])
        actions[1].trigger()
        self.assertEqual(self.left.current_widget_id(), "scc-widget")
        self.assertEqual(self.left._sidebar.label.text(), "Git")
        self.left.set_label("scc-widget", "Git (main)")
        self.assertEqual(self.left._sidebar.label.text(), "Git (main)")
        self.left.set_type(TYPE_ICONS)
        self.assertFalse(tabs.isHidden())
        self.assertEqual(tabs.shape(), QTabBar.Shape.RoundedNorth)
        self.assertEqual(tabs.tabText(1), "")
        self.left.set_type("bogus")
        self.assertEqual(self.left.pane_type(), TYPE_ICONS)

    def test_labelled_tabs_and_close_button(self):
        """Bottom pane tabs: padding, glyph, 4px, label, 4px, padding; the
        strip ends in panel-close-button, which the side panes hide."""
        from qtedit import workspace
        tabs = self.bottom._tabs
        text = tabs.fontMetrics().horizontalAdvance("Command Output")
        expected = (2 * workspace.TAB_PADDING + tabs._glyph_advance(0) + workspace.TAB_TEXT_GAP
                    + text + workspace.TAB_TEXT_RIGHT)
        self.assertEqual(tabs.tabSizeHint(0).width(), expected)
        self.bottom.resize(600, 200)
        self.left.resize(200, 400)
        self.bottom.show()
        self.left.show()
        QApplication.processEvents()
        close = self.bottom._close_button
        self.assertTrue(close.isVisible())
        self.assertEqual(close.geometry().right(), self.bottom.width() - 1)
        self.assertFalse(self.left._close_button.isVisible())
        close.click()
        self.assertFalse(self.bottom.isVisible())
        self.bottom.show()
        self.bottom.set_type(TYPE_VERTICAL)
        QApplication.processEvents()
        self.assertFalse(self.bottom._close_button.isVisible())


if __name__ == "__main__":
    unittest.main()


class PaneTabMenuTestCase(unittest.TestCase):
    """pane.xml tabs_popup, in the main window."""

    def setUp(self):
        from qtedit.main_window import MainWindow
        self.window = MainWindow(restore=False)

    def tearDown(self):
        for floating in list(self.window._floating_panes):
            floating.close_quietly()
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()

    def menu(self, pane, widget_id):
        from PySide6.QtWidgets import QMenu
        menu = self._menu = QMenu()
        self.window._fill_pane_tab_menu(menu, pane, widget_id)
        return {a.text(): a for a in menu.actions() if not a.isSeparator()}

    def test_items(self):
        left = self.window.left_pane
        ids = left.widget_ids()
        items = self.menu(left, ids[0])
        self.assertEqual(list(items), ["Move To Pane", "Move Tab Left", "Move Tab Right", "Detach Pane",
                                       "Customize..."])
        self.assertFalse(items["Move Tab Left"].isEnabled())
        self.assertTrue(items["Move Tab Right"].isEnabled())
        panes = {a.text(): a for a in items["Move To Pane"].menu().actions()}
        self.assertEqual(list(panes), ["Left Pane", "Right Pane", "Bottom Pane", "New Floating Pane"])
        self.assertFalse(panes["Left Pane"].isEnabled())
        self.assertTrue(panes["Left Pane"].isChecked())

        items["Move Tab Right"].trigger()
        self.assertEqual(left.widget_ids()[:2], [ids[1], ids[0]])
        self.assertEqual(left._stack.indexOf(left._stack.widget(1)), 1)
        left.show_widget(ids[0])
        self.assertIs(left._stack.currentIndex(), 1)

        panes["Bottom Pane"].trigger()
        self.assertIn(ids[0], self.window.bottom_pane.widget_ids())
        self.assertNotIn(ids[0], left.widget_ids())

    def test_floating_pane(self):
        left = self.window.left_pane
        widget_id = left.widget_ids()[0]
        items = self.menu(left, widget_id)
        {a.text(): a for a in items["Move To Pane"].menu().actions()}["New Floating Pane"].trigger()
        floating = self.window._floating_panes[0]
        self.assertEqual(floating.pane.widget_ids(), [widget_id])
        self.assertEqual(floating.windowTitle(), "(Floating Pane)")
        self.assertEqual(self.window._floating_label(), "(Floating Pane 1)")
        # The floating pane is offered as a target, and closing it sends
        # the widget home.
        targets = [a.text() for a in self.menu(left, left.widget_ids()[0])["Move To Pane"].menu().actions()]
        self.assertIn("(Floating Pane)", targets)
        floating.close()
        self.assertEqual(self.window._floating_panes, [])
        self.assertIn(widget_id, left.widget_ids())

        # Detach Pane takes every tab; moving the last one out closes it.
        ids = self.window.bottom_pane.widget_ids()
        self.menu(self.window.bottom_pane, ids[0])["Detach Pane"].trigger()
        floating = self.window._floating_panes[0]
        self.assertEqual(floating.pane.widget_ids(), ids)
        self.assertEqual(self.window.bottom_pane.widget_ids(), [])
        for widget_id in ids:
            self.window._move_widget_to_pane(widget_id, self.window.bottom_pane)
        self.assertEqual(self.window._floating_panes, [])

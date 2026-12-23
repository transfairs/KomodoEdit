import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint  # noqa: E402
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget  # noqa: E402

from qtedit import notify  # noqa: E402
from qtedit.notifications_pane import NotificationsWidget, copy_text, detail_text, matches  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.toolbar import NotificationBox  # noqa: E402

_app = QApplication.instance() or QApplication([])


class CategoriesTestCase(unittest.TestCase):
    def test_sorted_by_label(self):
        labels = [c["label"] for c in notify.categories()]
        self.assertEqual(labels, sorted(labels))
        self.assertIn("Status Message", labels)

    def test_register(self):
        notify.register_category("zzTest", "A Test", duration=1234)
        self.addCleanup(notify.unregister_category, "zzTest")
        self.assertEqual(notify.category("zzTest")["opts"], {"duration": 1234})
        self.assertEqual(notify.categories()[0]["id"], "zzTest")

    def test_disabled_defaults_and_disable(self):
        prefs = PrefSet()
        self.assertEqual(notify.disabled_categories(prefs, notify.P_INFO),
                         ["codeintel-verbose", "codeintel-event"])
        notify.disable_category(prefs, notify.P_WARNING, "places")
        self.assertEqual(prefs.get("notify_disabled_categories_warning"), ["codeintel-event", "places"])
        notify.disable_category(prefs, notify.P_WARNING, "places")
        self.assertEqual(prefs.get("notify_disabled_categories_warning"), ["codeintel-event", "places"])


class NotificationListTestCase(unittest.TestCase):
    def test_same_identifier_updates(self):
        lst = notify.NotificationList()
        added, updated = [], []
        lst.added.connect(added.append)
        lst.updated.connect(updated.append)
        first = lst.add("one", ["a"], "x")
        again = lst.add("two", ["b"], "x", severity=notify.P_ERROR)
        self.assertIs(first, again)
        self.assertEqual((first.summary, first.tags, first.severity), ("two", ["b"], notify.P_ERROR))
        self.assertEqual((len(added), len(updated)), (1, 1))

    def test_text_and_remove(self):
        lst = notify.NotificationList()
        item = lst.add("Summary", description="more")
        self.assertEqual(item.text(), "Summary: more")
        lst.remove(item)
        self.assertEqual(lst.items(), [])

    def test_unknown_field(self):
        with self.assertRaises(TypeError):
            notify.NotificationList().add("x", bogus=1)


class NotifierTestCase(unittest.TestCase):
    def setUp(self):
        self.prefs = PrefSet()
        self.prefs.set("notify_use_animations", False)
        self.window = QWidget()
        self.window.resize(800, 600)
        layout = QVBoxLayout(self.window)
        self.box = NotificationBox()
        self.area = QWidget()
        layout.addWidget(self.box)
        layout.addWidget(self.area, 1)
        self.box_shown = True
        self.notifier = notify.Notifier(
            self.window, box=lambda: self.box if self.box_shown else None,
            area=lambda: self.area, editor=lambda: None, prefs=self.prefs)
        self.window.show()
        self.window.activateWindow()
        _app.processEvents()
        notify.notifications().clear()

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        _app.processEvents()

    def test_widget_when_box_visible(self):
        self.notifier.send("Saved", "editor")
        self.assertEqual(self.box.label.text(), "Saved")
        self.assertEqual(self.notifier.bubbles(), [])
        self.assertEqual([n.text() for n in notify.notifications().items()], ["Saved"])
        self.assertTrue(self.box.menu_button.isVisibleTo(self.box))  # has a category
        self.notifier.hide()
        self.assertEqual(self.box.label.text(), "")

    def test_bubble_bottom_right_without_box(self):
        self.box_shown = False
        self.notifier.send("Hello", "places", priority="warning")
        bubbles = self.notifier.bubbles()
        self.assertEqual(len(bubbles), 1)
        corner = self.area.mapTo(self.window, QPoint(self.area.width(), self.area.height()))
        geometry = bubbles[0].geometry()
        self.assertEqual(geometry.x() + geometry.width(), corner.x() - 5)
        self.assertEqual(geometry.y() + geometry.height(), corner.y())

    def test_disabled_category_only_listed(self):
        self.prefs.set("notify_disabled_categories", ["places"])
        self.notifier.send("Quiet", "places")
        self.assertIsNone(self.notifier.active("widget"))
        self.assertEqual([n.text() for n in notify.notifications().items()], ["Quiet"])

    def test_queue_and_truncation(self):
        for i in range(5):
            self.notifier.send(f"m{i}", "editor")
        self.assertEqual(self.box.label.text(), "m0")
        texts = []
        while self.notifier.active("widget") is not None:
            self.notifier.hide()
            texts.append(self.box.label.text())
        # m0 showing, m1 and m2 waiting; m3 brings the notice (forced in).
        self.assertEqual(texts, ["m1", "m2", notify.TRUNCATED, ""])

    def test_same_id_replaces(self):
        self.notifier.send("first", "editor", id="x")
        self.notifier.send("second", "editor", id="x")
        self.assertEqual(self.box.label.text(), "second")
        self.notifier.hide()
        self.assertIsNone(self.notifier.active("widget"))

    def test_inactive_window_drops_info_keeps_warning(self):
        self.box_shown = False
        other = QWidget()
        other.show()
        other.activateWindow()
        _app.processEvents()
        self.addCleanup(other.close)
        if self.window.isActiveWindow():
            self.skipTest("the platform did not move the activation")
        self.notifier.send("info", "places")
        self.notifier.send("warn", "places", priority="warning")
        self.assertEqual(self.notifier.bubbles(), [])
        self.notifier.eventFilter(self.window, QEvent(QEvent.Type.WindowActivate))
        # Still inactive: the warning waits again.
        self.assertEqual(self.notifier.bubbles(), [])

    def test_now_hides_active(self):
        self.notifier.send("slow", "editor")
        self.notifier.send("urgent", "editor", priority="now")
        self.assertEqual(self.box.label.text(), "urgent")
        self.assertFalse(self.box.menu_button.isVisibleTo(self.box))

    def test_animation_slides_and_fades(self):
        self.box_shown = False
        self.prefs.set("notify_use_animations", True)
        self.prefs.set("notify_use_opacity", True)
        self.notifier.send("anim", "places")
        bubble = self.notifier.bubbles()[0]
        self.assertIsNotNone(bubble.graphicsEffect())
        start = bubble.pos()
        # Run the animation to its end (the suite's timers can lag).
        animation = self.notifier._places["bottom-right"].animation
        animation.setCurrentTime(animation.totalDuration())
        self.assertEqual(bubble.pos(), start - QPoint(0, 30))
        self.assertAlmostEqual(bubble.graphicsEffect().opacity(), 1.0)

    def test_no_opacity_without_pref(self):
        self.box_shown = False
        self.prefs.set("notify_use_animations", True)
        self.prefs.set("notify_use_opacity", False)
        self.notifier.send("anim", "places")
        self.assertIsNone(self.notifier.bubbles()[0].graphicsEffect())

    def test_command_click(self):
        ran = []
        self.notifier.send("click me", "editor", command=lambda: ran.append(1))
        self.box._on_click()
        from PySide6.QtTest import QTest
        for _ in range(100):
            if ran:
                break
            QTest.qWait(50)
        self.assertEqual(ran, [1])
        self.assertIsNone(self.notifier.active("widget"))

    def test_menu_disables_category(self):
        self.notifier.send("x", "places", priority="error")
        menu = self.box.menu_button.menu()
        menu.actions()[0].trigger()
        self.assertIn("places", self.prefs.get("notify_disabled_categories_error"))


class NotificationsWidgetTestCase(unittest.TestCase):
    def setUp(self):
        self.list = notify.NotificationList()
        self.prefs = PrefSet()
        self.widget = NotificationsWidget(self.list, self.prefs)

    def tearDown(self):
        self.widget.deleteLater()
        _app.processEvents()

    def test_follows_list(self):
        a = self.list.add("first", ["places"])
        self.list.add("second", severity=notify.P_ERROR)
        self.assertEqual([n.summary for n in self.widget.notifications()], ["first", "second"])
        self.list.update(a, summary="changed")
        self.assertEqual(self.widget.tree.topLevelItem(0).text(0), "changed")
        self.list.remove(a)
        self.assertEqual([n.summary for n in self.widget.notifications()], ["second"])

    def test_max_items(self):
        self.prefs.set("notifications.ui.maxItems", 3)
        for i in range(5):
            self.list.add(f"n{i}")
        self.assertEqual([n.summary for n in self.widget.notifications()], ["n2", "n3", "n4"])

    def test_filters(self):
        self.list.add("plain info", ["places"])
        self.list.add("bad thing", ["linter"], severity=notify.P_ERROR)
        self.widget.filters[notify.P_ERROR].setChecked(True)
        self.assertEqual([n.summary for n in self.widget.visible_notifications()], ["bad thing"])
        self.widget.filters[notify.P_ERROR].setChecked(False)
        self.widget.search.setText("pla")
        self.assertEqual([n.summary for n in self.widget.visible_notifications()], ["plain info"])
        self.widget.search.setText("lin")  # a tag prefix
        self.assertEqual([n.summary for n in self.widget.visible_notifications()], ["bad thing"])

    def test_progress_filter(self):
        n = notify.Notification("task", max_progress=10, progress=3)
        self.assertTrue(matches(n, "", set(), True))
        n.progress = 10
        self.assertFalse(matches(n, "", set(), True))
        self.assertFalse(matches(notify.Notification("x"), "", set(), True))

    def test_details_child(self):
        self.list.add("with details", details="line1\nline2")
        item = self.widget.tree.topLevelItem(0)
        self.assertEqual(item.childCount(), 1)
        self.assertEqual(item.child(0).text(0), "line1\nline2")

    def test_detail_text_cut(self):
        text = detail_text("\n".join(str(i) for i in range(100)))
        lines = text.split("\n")
        self.assertEqual(len(lines), 41)
        self.assertIn("60 more lines", lines[10])

    def test_copy_text(self):
        n = notify.Notification("msg", details="d1\nd2", time=0)
        text = copy_text([n, notify.Notification("other", time=0)])
        first, second = text.split("\n" + "-" * 80 + "\n")
        lines = first.split("\n")
        self.assertEqual(lines[0], "msg")
        self.assertEqual(len(lines[1]), 80)
        self.assertEqual(lines[2:], ["  d1", "  d2"])
        self.assertTrue(second.startswith("other\n"))


class NotifyPrefsPanelTestCase(unittest.TestCase):
    def test_levels_and_categories(self):
        from qtedit.prefs_panels import Panel
        prefs = PrefSet()
        prefs.set("notify_disabled_categories_warning", ["codeintel-event", "places"])
        panel = Panel("chrome://notify/content/ui/pref-notify.xul")
        self.addCleanup(panel.deleteLater)
        panel.load(prefs)
        script = panel._script
        info = script.checks[notify.P_INFO]
        warning = script.checks[notify.P_WARNING]
        self.assertTrue(info["places"].isChecked())
        self.assertFalse(warning["places"].isChecked())
        self.assertFalse(script.boxes[notify.P_WARNING].isVisibleTo(panel))
        panel.elements["level"].setCurrentIndex(1)
        self.assertTrue(script.boxes[notify.P_WARNING].isVisibleTo(panel))
        self.assertFalse(script.boxes[notify.P_INFO].isVisibleTo(panel))
        info["linter"].setChecked(False)
        warning["places"].setChecked(True)
        changes = panel.changes(prefs)
        self.assertEqual(changes["notify_disabled_categories"],
                         ["codeintel-verbose", "codeintel-event", "linter"])
        self.assertEqual(changes["notify_disabled_categories_warning"], ["codeintel-event"])
        self.assertNotIn("notify_disabled_categories_error", changes)
        self.assertTrue(panel.elements["notify_use_opacity"].isEnabled())


class MainWindowTestCase(unittest.TestCase):
    def setUp(self):
        from qtedit.main_window import MainWindow
        self.window = MainWindow(restore=False)
        notify.notifications().clear()

    def tearDown(self):
        from qtedit.prefs import get_global_prefs
        get_global_prefs().delete("ui.classic.toolbar")
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()

    def test_status_messages_are_notifications(self):
        bar = self.window.status_bar
        bar.showMessage("first", 3000)
        bar.showMessage("second", 3000)
        # Komodo 12's statusbar shows no messages: its widgets stay.
        self.assertTrue(bar.breadcrumbs.isVisibleTo(bar))
        self.assertEqual(bar.currentMessage(), "second")
        texts = [n.text() for n in self.window._notifications.notifications()]
        self.assertEqual(texts, ["first", "second"])
        box = self.window._toolbar.notification_box
        if box.isVisibleTo(self.window):
            self.assertEqual(box.label.text(), "second")

    def test_notifications_widget_from_box(self):
        box = self.window._toolbar.notification_box
        box.notifications_requested.emit()
        pane = self.window.pane_with("notifications-widget")
        self.assertEqual(pane.current_widget_id(), "notifications-widget")

    def test_classic_toolbar_pref_applies(self):
        from qtedit.prefs import get_global_prefs
        box = self.window._toolbar.notification_box
        get_global_prefs().set("ui.classic.toolbar", True)
        # #notification-widget's max-width 350px holds the box and its
        # 12px margins on each side.
        self.assertEqual(box.maximumWidth(), 350 - 24)
        get_global_prefs().set("ui.classic.toolbar", False)
        self.assertNotEqual(box.maximumWidth(), 350 - 24)

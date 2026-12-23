import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from qtedit import place_views, places  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])


def values():
    return {
        "Default": {"exclude_matches": "*.pyc", "include_matches": "", "readonly": False},
        "View All": {"exclude_matches": "", "include_matches": "", "readonly": True},
        "Mine": {"exclude_matches": "*.o", "include_matches": "*.c", "readonly": False},
    }


class DialogTestCase(unittest.TestCase):
    def setUp(self):
        self.prefs = PrefSet()
        self.dialog = place_views.ManageViewsDialog(self.prefs, values(), "Mine")

    def tearDown(self):
        self.dialog.deleteLater()
        _app.processEvents()

    def test_shows_the_current_view(self):
        d = self.dialog
        self.assertEqual(d.config_menu.currentText(), "Mine")
        self.assertEqual(d.exclude_matches.text(), "*.o")
        self.assertEqual(d.include_matches.text(), "*.c")
        self.assertTrue(d.delete_button.isEnabled())
        d.change_filter("View All")
        self.assertTrue(d.exclude_matches.isReadOnly())
        self.assertFalse(d.delete_button.isEnabled())
        d.change_filter("Default")
        self.assertFalse(d.exclude_matches.isReadOnly())
        self.assertFalse(d.delete_button.isEnabled())  # built in

    def test_changed_filter_is_saved_on_ok(self):
        d = self.dialog
        d.exclude_matches.setText("*.o;*.a")
        d.accept()
        self.assertEqual(d.saves(), {"Mine": ("*.o;*.a", "*.c")})

    def test_switching_asks_to_save(self):
        d = self.dialog
        d.exclude_matches.setText("*.a")
        with mock.patch.object(place_views.dialogs, "yes_no_cancel", return_value="Cancel"):
            d.change_filter("Default")
        self.assertEqual(d.current_name, "Mine")
        with mock.patch.object(place_views.dialogs, "yes_no_cancel", return_value="Yes"):
            d.change_filter("Default")
        self.assertEqual(d.current_name, "Default")
        self.assertEqual(d.exclude_matches.text(), "*.pyc")
        d.accept()
        self.assertEqual(d.saves(), {"Mine": ("*.a", "*.c")})

    def test_switching_without_saving_drops_the_edit(self):
        d = self.dialog
        d.exclude_matches.setText("*.a")
        with mock.patch.object(place_views.dialogs, "yes_no_cancel", return_value="No"):
            d.change_filter("Default")
        d.change_filter("Mine")
        self.assertEqual(d.exclude_matches.text(), "*.o")
        d.accept()
        self.assertEqual(d.saves(), {})

    def test_new_filter_copies_the_shown_one(self):
        d = self.dialog
        answers = iter(["Mine", "Default", "Copy"])
        prompts = []

        def prompt(message, **_kw):
            prompts.append(message)
            return next(answers)
        with mock.patch.object(place_views.dialogs, "prompt", side_effect=prompt):
            d.new_filter()
        self.assertIn("There already is a filter named 'Mine'", prompts[1])
        self.assertIn("There already is a filter named 'Default'", prompts[2])
        self.assertEqual(d.current_name, "Copy")
        self.assertEqual(d.config_menu.currentText(), "Copy")
        self.assertEqual(d.exclude_matches.text(), "*.o")
        d.change_filter("Default")  # a new filter is kept without asking
        d.accept()
        self.assertEqual(d.saves(), {"Copy": ("*.o", "*.c")})

    def test_delete(self):
        d = self.dialog
        d.delete_filter()
        self.assertEqual(d.deleted, ["Mine"])
        self.assertEqual(d.current_name, "View All")  # the one before the last
        self.assertEqual([d.config_menu.itemText(i) for i in range(d.config_menu.count())],
                         ["Default", "View All"])


class PanelViewsTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        for name in ("a.c", "a.o", "b.py", "b.pyc"):
            open(os.path.join(self.root, name), "w").close()
        self.prefs = PrefSet()
        self.panel = places.PlacesPanel(self.prefs)
        self.panel.set_place(self.root, record=False)

    def tearDown(self):
        self.panel.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def filters(self):
        model = self.panel.filter_model
        return model._excludes, model._includes

    def run_dialog(self, drive):
        def fake_exec(dialog):
            drive(dialog)
            dialog.accept()
            return QDialog.DialogCode.Accepted
        with mock.patch.object(place_views.ManageViewsDialog, "exec", fake_exec):
            return self.panel.manage_views()

    def test_new_view_is_listed_and_used(self):
        def drive(d):
            with mock.patch.object(place_views.dialogs, "prompt", return_value="C only"):
                d.new_filter()
            d.include_matches.setText("*.c")
            d.exclude_matches.setText("")
        self.assertTrue(self.run_dialog(drive))
        self.assertEqual(self.prefs.get(place_views.FILTERS_PREF)["C only"],
                         {"exclude_matches": "", "include_matches": "*.c"})
        self.assertEqual(self.prefs.get(places.VIEW_PREF), "custom:C only")
        self.assertEqual(self.filters(), ([], ["*.c"]))
        self.assertEqual(self.panel.current_view_name(), "C only")
        self.panel._fill_tools_menu()
        actions = [a for a in self.panel._tools_menu.actions()]
        labels = [a.text() for a in actions]
        mine = actions[labels.index("C only")]
        self.assertTrue(mine.isChecked())
        self.assertTrue(actions[labels.index("C only") - 1].isSeparator())
        self.assertEqual(labels[-3:], ["Manage Views...", "", "Undo"])
        actions[labels.index("Default View")].trigger()
        self.assertEqual(self.prefs.get(places.VIEW_PREF), places.VIEW_DEFAULT)
        mine.trigger()
        self.assertEqual(self.filters(), ([], ["*.c"]))

    def test_default_view_can_be_edited(self):
        def drive(d):
            d.change_filter("Default")
            d.exclude_matches.setText("*.o")
        self.run_dialog(drive)
        self.assertEqual(self.filters(), (["*.o"], []))
        self.assertEqual(self.prefs.get(places.VIEW_PREF), places.VIEW_DEFAULT)

    def test_deleting_the_view_in_use_falls_back(self):
        self.prefs.set(place_views.FILTERS_PREF, {"Mine": {"exclude_matches": "*.o",
                                                           "include_matches": ""}})
        self.panel.select_view_name("Mine")
        self.assertEqual(self.filters(), (["*.o"], []))
        self.run_dialog(lambda d: d.delete_filter())
        self.assertNotIn("Mine", self.prefs.get(place_views.FILTERS_PREF))
        self.assertEqual(self.panel.current_view_name(), "View All")
        self.assertEqual(self.filters(), ([], []))

    def test_current_project_view_uses_the_project_prefs(self):
        project_prefs = PrefSet(self.prefs)
        project_prefs.set("import_exclude_matches", "*.py")
        project_prefs.set("import_include_matches", "")
        self.panel.project_prefs = lambda: project_prefs
        self.panel._set_view(places.VIEW_CURRENT_PROJECT)
        # No project yet: the default view.
        self.assertIn("*.pyc", self.filters()[0])
        self.panel.project = SimpleNamespace(base_dir=self.root)
        self.assertEqual(self.filters(), (["*.py"], []))

        def drive(d):
            self.assertEqual(d.current_name, "Current Project")
            d.exclude_matches.setText("*.o")
        self.run_dialog(drive)
        self.assertEqual(project_prefs.get("import_exclude_matches"), "*.o")
        self.assertNotIn("Current Project", self.prefs.get(place_views.FILTERS_PREF))
        self.assertEqual(self.filters(), (["*.o"], []))

    def test_cancel_changes_nothing(self):
        with mock.patch.object(place_views.ManageViewsDialog, "exec",
                               return_value=QDialog.DialogCode.Rejected):
            self.assertFalse(self.panel.manage_views())
        self.assertIsNone(self.prefs.get(place_views.FILTERS_PREF))


if __name__ == "__main__":
    unittest.main()

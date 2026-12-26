"""The Formatters preferences page and the Formatter Configuration dialog
(qtedit/formatters/prefs_ui.py)."""

import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import prefs_panels  # noqa: E402
from qtedit.formatters import defaults, prefs_ui, service  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])

JS_ID = "{466cb9a4-5d74-46b9-8fdf-eacfc6faf260}"
CSS_ID = "{d800c5d0-4d6e-4160-9d0b-a5b6437a640a}"
GOFMT_NAME = "GoFmt"


def _flush():
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


class DialogTestCase(unittest.TestCase):
    def setUp(self):
        self.prefs = PrefSet(PrefSet())
        self.alerts = []
        patcher = mock.patch.object(prefs_ui.FormatterEditorDialog, "alert",
                                    staticmethod(lambda parent, message: self.alerts.append(message)))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(_flush)

    def dialog(self, config, edit_type="new"):
        dialog = prefs_ui.FormatterEditorDialog(config, edit_type, prefs=self.prefs)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def test_validation(self):
        config = {"name": "", "lang": "", "formatter_name": ""}
        dialog = self.dialog(config)
        dialog.accept()
        self.assertEqual(self.alerts, [prefs_ui.NO_NAME])
        dialog.name.setText("Mine")
        dialog.accept()
        self.assertEqual(self.alerts[-1], prefs_ui.NO_FORMATTER)
        dialog.select_formatter(service.formatter_with_name("css_beautify"))
        dialog.accept()
        # No language: Komodo could save "-" (no language at all).
        self.assertEqual(self.alerts[-1], prefs_ui.NO_LANGUAGE)
        self.assertEqual(config["name"], "")
        dialog.select_language("CSS")
        dialog.accept()
        self.assertEqual(len(self.alerts), 3)
        self.assertEqual(dialog.result(), dialog.DialogCode.Accepted)
        self.assertEqual(config, {"name": "Mine", "lang": "CSS", "formatter_name": "css_beautify",
                                  service.CSS_PREFS: {"autosemicolon": False}})

    def test_language_menu_has_any_language(self):
        dialog = self.dialog({"name": "x", "lang": "*", "formatter_name": "generic"}, "edit")
        self.assertEqual(dialog.lang(), "*")
        self.assertIn(prefs_ui.ANY_LANGUAGE_LABEL, [label for label, _sub in dialog.language.popup_labels()])

    def test_formatter_menu(self):
        dialog = self.dialog({"name": "x", "lang": "JavaScript", "formatter_name": ""})
        menu = dialog.formatters.build_menu()
        self.addCleanup(menu.deleteLater)
        top = [a.text() for a in menu.actions() if a.menu() is None]
        self.assertEqual(top, ["Generic command-line formatter", "JS Beautifier"])
        other = next(a.menu() for a in menu.actions() if a.menu() is not None)
        self.assertEqual(menu.actions()[-1].text(), prefs_ui.OTHER)
        self.assertIn("CSS Beautify", [a.text() for a in other.actions()])
        self.assertEqual(dialog.formatters.label(), "")
        # Picking one shows its options.
        next(a for a in menu.actions() if a.text() == "JS Beautifier").trigger()
        self.assertEqual(dialog.formatters.label(), "JS Beautifier")
        self.assertIsInstance(dialog.options, prefs_ui.JavaScriptOptions)
        # A language change: its formatters.
        dialog.select_language("CSS")
        self.assertEqual([f.name for f in dialog.formatters.lang_formatters], ["generic", "css_beautify"])

    def test_options_follow_the_formatter(self):
        dialog = self.dialog({"name": "x", "lang": "HTML", "formatter_name": "generic",
                              service.GENERIC_PREFS: {"executable": "tidy", "arguments": "-q"}}, "edit")
        self.assertIsInstance(dialog.options, prefs_ui.GenericOptions)
        self.assertEqual(dialog.options.executable.text(), "tidy")
        self.assertEqual(dialog.options.arguments.text(), "-q")
        dialog.select_formatter(service.formatter_with_name("css_beautify"))
        _flush()
        self.assertIsInstance(dialog.options, prefs_ui.CSSOptions)
        self.assertEqual(len(dialog.findChildren(prefs_ui.FormatterOptions)), 1)

    def test_editing_keeps_other_settings(self):
        config = self.prefs.get(JS_ID)
        dialog = self.dialog(dict(config), "edit")
        dialog.name.setText("Renamed")
        dialog.accept()
        self.assertEqual(dialog.config["name"], "Renamed")
        self.assertEqual(dialog.config["lang"], "JavaScript")


class OptionsTestCase(unittest.TestCase):
    def setUp(self):
        self.addCleanup(_flush)

    def keep(self, widget):
        self.addCleanup(widget.deleteLater)
        return widget

    def test_generic(self):
        prefs = PrefSet(PrefSet())
        prefs.set(prefs_ui.EXECUTABLE_MRU, ["/usr/bin/old"])
        widget = self.keep(prefs_ui.GenericOptions(prefs))
        self.assertEqual(widget.executable.completer().model().stringList(), ["/usr/bin/old"])
        config = {}
        widget.load(config)
        self.assertEqual(widget.executable.text(), "")
        widget.executable.setText("/usr/bin/fmt")
        widget.arguments.setText("--in %(path)")
        widget.save(config)
        self.assertEqual(config[service.GENERIC_PREFS], {"executable": "/usr/bin/fmt", "arguments": "--in %(path)"})
        self.assertEqual(prefs.get(prefs_ui.EXECUTABLE_MRU), ["/usr/bin/fmt", "/usr/bin/old"])

    def test_generic_browse(self):
        widget = self.keep(prefs_ui.GenericOptions(PrefSet(PrefSet())))
        widget.executable.setText("/opt/tools/fmt")
        seen = []

        def pick(parent, directory):
            seen.append(directory)
            return "/opt/tools/better"
        with mock.patch.object(prefs_ui.GenericOptions, "pick_executable", staticmethod(pick)):
            widget.browse.click()
        self.assertEqual(seen, ["/opt/tools"])
        self.assertEqual(widget.executable.text(), "/opt/tools/better")
        with mock.patch.object(prefs_ui.GenericOptions, "pick_executable", staticmethod(lambda p, d: "")):
            widget.browse.click()  # cancelled
        self.assertEqual(widget.executable.text(), "/opt/tools/better")

    def test_javascript(self):
        widget = self.keep(prefs_ui.JavaScriptOptions())
        config = {service.JS_PREFS: {"brace_style": "end expand", "keep_array_indentation": True,
                                     "keep_function_indentation": True}}
        widget.load(config)
        # Komodo's own "end expand" value: js-beautify's end-expand.
        self.assertEqual(widget.brace_style.currentData(), "end-expand")
        self.assertTrue(widget.checkboxes["keep_array_indentation"].isChecked())
        self.assertTrue(widget.checkboxes["space_before_conditional"].isChecked())  # its default
        widget.brace_style.setCurrentIndex(widget.brace_style.findData("expand"))
        widget.checkboxes["keep_array_indentation"].setChecked(False)
        widget.save(config)
        options = config[service.JS_PREFS]
        self.assertEqual(options["brace_style"], "expand")
        self.assertFalse(options["keep_array_indentation"])
        self.assertTrue(options["keep_function_indentation"])  # not shown, kept
        urls = []
        with mock.patch.object(prefs_ui.JavaScriptOptions, "open_url", staticmethod(urls.append)):
            widget.website.click()
        self.assertEqual(urls, [prefs_ui.JS_WEBSITE])

    def test_css(self):
        widget = self.keep(prefs_ui.CSSOptions())
        config = {}
        widget.load(config)
        self.assertFalse(widget.autosemicolon.isChecked())
        widget.autosemicolon.setChecked(True)
        widget.save(config)
        self.assertEqual(config[service.CSS_PREFS], {"autosemicolon": True})


class PanelTestCase(unittest.TestCase):
    def setUp(self):
        prefs_ui.register_panel()
        self.global_prefs = PrefSet()
        self.prefs = PrefSet(self.global_prefs)
        self.dialogs = []
        self.answers = []
        patcher = mock.patch.object(prefs_ui.FormattersPanelScript, "run_dialog", staticmethod(self._run))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(_flush)

    def _run(self, dialog):
        self.dialogs.append(dialog)
        answer = self.answers.pop(0)
        return answer(dialog) if callable(answer) else answer

    def panel(self, language=None):
        panel = prefs_panels.Panel(prefs_ui.PANEL_URL)
        self.addCleanup(panel.deleteLater)
        panel.current_language = language
        panel.load(self.prefs)
        return panel, panel._script

    def rows(self, script):
        tree = script.tree
        return [[tree.topLevelItem(i).text(c) for c in (1, 2, 3)] + [tree.is_checked(tree.topLevelItem(i), 0)]
                for i in range(tree.topLevelItemCount())]

    def test_registered_after_find(self):
        entries = prefs_panels.load_ui()
        self.assertIn(prefs_ui.PANEL_URL, entries["panels"])
        self.assertIs(prefs_panels.PANEL_SCRIPTS["pref-formatters.xul"], prefs_ui.FormattersPanelScript)

    def test_rows(self):
        panel, script = self.panel()
        rows = self.rows(script)
        self.assertEqual(len(rows), len(defaults.DEFAULT_ORDER))
        self.assertEqual(rows[0], ["Tidy Document", "HTML", "Generic command-line formatter", True])
        self.assertEqual(rows[1][3], False)  # Tidy Fragment: not the first HTML one
        self.assertIn([GOFMT_NAME, "Go", "Generic command-line formatter", True], rows)
        self.assertFalse(script.editor.edit_button.isEnabled())
        self.assertEqual(script.changes(self.prefs), {})

    def test_current_language_selected(self):
        panel, script = self.panel("CSS")
        self.assertEqual(script.selected().id, CSS_ID)
        self.assertTrue(script.editor.edit_button.isEnabled())
        self.assertTrue(script.editor.delete_button.isEnabled())

    def test_create(self):
        panel, script = self.panel()
        changed = []
        panel.changed.connect(lambda: changed.append(1))

        def fill(dialog):
            dialog.name.setText("Any")
            dialog.select_language("*")
            dialog.select_formatter(service.formatter_with_name("generic"))
            dialog.options.executable.setText("cat")
            dialog.accept()
            return True
        self.answers = [False, fill]
        self.assertIsNone(script.create_new_formatter())
        self.assertEqual(changed, [])
        config = script.create_new_formatter()
        self.assertEqual(changed, [1])
        self.assertEqual(self.dialogs[-1].edit_type, "new")
        self.assertEqual(script.selected(), config)
        # Any language: the default for "*", the first of its language.
        self.assertEqual(self.rows(script)[-1], ["Any", "*", "Generic command-line formatter", True])
        changes = script.changes(self.prefs)
        self.assertEqual(changes[defaults.CONFIGURED_PREF][-1], config.id)
        self.assertEqual(changes[config.id]["formatter_name"], "generic")
        self.assertEqual(changes[config.id][service.GENERIC_PREFS]["executable"], "cat")
        self.assertEqual(len(changes), 2)

    def test_edit_keeps_the_position(self):
        panel, script = self.panel("JavaScript")
        index = script.selected_index()

        def rename(dialog):
            self.assertEqual(dialog.edit_type, "edit")
            dialog.name.setText("JS Pretty")
            dialog.accept()
            return True
        self.answers = [False, rename]
        self.assertFalse(script.edit_selected_formatter())
        self.assertEqual(script.selected().name, "JS Beautify")
        self.assertTrue(script.edit_selected_formatter())
        self.assertEqual(script.selected_index(), index)
        self.assertEqual(self.rows(script)[index][:2], ["JS Pretty", "JavaScript"])
        changes = script.changes(self.prefs)
        self.assertEqual(list(changes), [JS_ID])  # the order unchanged
        self.assertEqual(changes[JS_ID]["name"], "JS Pretty")
        # Written and loaded again.
        for name, value in changes.items():
            self.prefs.set(name, value)
        panel.load(self.prefs)
        self.assertEqual(script.changes(self.prefs), {})
        self.assertIn("JS Pretty", [r[0] for r in self.rows(script)])

    def test_double_click_edits(self):
        panel, script = self.panel("JavaScript")
        self.answers = [False]
        item = script.tree.currentItem()
        script.tree.itemDoubleClicked.emit(item, 1)
        self.assertEqual(len(self.dialogs), 1)

    def test_delete(self):
        panel, script = self.panel("CSS")
        index = script.selected_index()
        self.assertTrue(script.delete_selected_formatter())
        self.assertNotIn(CSS_ID, [c.id for c in script.configs])
        self.assertEqual(script.selected_index(), index)
        self.prefs.set(CSS_ID, {"name": "local copy", "lang": "CSS", "formatter_name": "css_beautify"})
        changes = script.changes(self.prefs)
        self.assertNotIn(CSS_ID, changes[defaults.CONFIGURED_PREF])
        for name, value in changes.items():
            self.prefs.set(name, value)
        script.applied()
        self.assertFalse(self.prefs.has_local(CSS_ID))
        self.assertEqual(service.configuration_ids(self.prefs), changes[defaults.CONFIGURED_PREF])
        script.tree.clearSelection()
        script.tree.setCurrentItem(None)
        self.assertFalse(script.delete_selected_formatter())

    def test_make_default(self):
        panel, script = self.panel()
        fragment = next(i for i, c in enumerate(script.configs) if c.name == "Tidy Fragment")
        script.select_index(fragment)
        self.assertTrue(script.mark_as_default_selected_formatter())
        rows = self.rows(script)
        self.assertEqual(rows[0], ["Tidy Fragment", "HTML", "Generic command-line formatter", True])
        self.assertEqual(rows[1][0], "Tidy Document")
        self.assertFalse(rows[1][3])
        changes = script.changes(self.prefs)
        self.assertEqual(changes[defaults.CONFIGURED_PREF][0], script.configs[0].id)
        for name, value in changes.items():
            self.prefs.set(name, value)
        config = service.configuration_for_language("HTML", self.prefs)
        self.assertEqual(config.name, "Tidy Fragment")

    def test_default_column_not_the_users(self):
        panel, script = self.panel()
        tree = script.tree
        first = tree.topLevelItem(0)
        tree.set_checked(first, 0, False)
        tree.toggled.emit()
        self.assertTrue(tree.is_checked(first, 0))

    def test_context_menu(self):
        panel, script = self.panel("CSS")
        menu = script.editor.context_menu()
        self.addCleanup(menu.deleteLater)
        texts = [a.text() for a in menu.actions()]
        self.assertEqual(texts, ["Edit", "Make Default", "", "Delete"])
        menu.actions()[1].trigger()
        self.assertEqual(script.configs[0].id, CSS_ID)
        self.answers = [False]
        menu.actions()[0].trigger()
        self.assertEqual(len(self.dialogs), 1)
        menu.actions()[3].trigger()
        self.assertNotIn(CSS_ID, [c.id for c in script.configs])

    def test_unknown_formatter_row(self):
        self.prefs.set(defaults.CONFIGURED_PREF, ["{gone}"])
        self.prefs.set("{gone}", {"name": "Old", "lang": "Perl", "formatter_name": "perltidy"})
        panel, script = self.panel()
        self.assertEqual(self.rows(script), [["Old", "Perl", "(Unknown formatter: perltidy)", True]])

    def test_buttons(self):
        panel, script = self.panel("CSS")
        self.answers = [False, False]
        script.editor.add_button.click()
        script.editor.edit_button.click()
        self.assertEqual([d.edit_type for d in self.dialogs], ["new", "edit"])
        script.editor.delete_button.click()
        self.assertNotIn(CSS_ID, [c.id for c in script.configs])


if __name__ == "__main__":
    unittest.main()

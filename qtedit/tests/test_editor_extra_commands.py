"""editor.js commands without a menu item: Rename Tag, more carets, the
colour picker, the internal browser preview and back to its source, the
breadcrumbs' menu and the alternate font (cmd_fontFixed); and that such
commands can have keys."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from qtedit import editor_keys, hyperlinks, preview, tag_match  # noqa: E402
from qtedit.editor import CodeEditor, editor_font_settings  # noqa: E402
from qtedit.main_window import MainWindow  # noqa: E402

_app = QApplication.instance() or QApplication([])

HTML = '<html>\n<body>\n<div class="a">text</div>\n</body>\n</html>\n'


class FakeBrowserView(QWidget):
    filepath = None
    toolbox_item = None

    def __init__(self, url, source=None, parent=None):
        super().__init__(parent)
        self.url = url
        self.source = source
        self.tab_title = os.path.basename(url.toLocalFile())

    def modify(self):
        return False


class EditorFunctionsTestCase(unittest.TestCase):
    def setUp(self):
        self.ed = CodeEditor()

    def tearDown(self):
        self.ed.deleteLater()

    def test_rename_tag(self):
        self.ed.setText(HTML)
        self.assertTrue(self.ed.set_komodo_language("HTML"))
        self.ed.colourise(0, -1)
        self.ed.gotoPos(HTML.index("<div") + 2)
        messages = []
        self.assertTrue(tag_match.rename_tag(self.ed, messages.append))
        self.assertEqual(self.ed.selections(), 2)
        QTest.keyClicks(self.ed, "span")
        self.assertEqual(self.ed.getText().rstrip("\0"), HTML.replace("div", "span"))
        self.assertEqual(messages, [])

    def test_rename_tag_outside_markup(self):
        self.ed.setText("x = 1\n")
        messages = []
        self.assertFalse(tag_match.rename_tag(self.ed, messages.append))
        self.assertEqual(messages, ["Invalid context for renaming a tag"])

    def test_next_substring_and_wrap(self):
        self.ed.setText("ab xab ab")
        self.ed.setSel(0, 2)
        editor_keys.add_next_substring_to_caret_set(self.ed)
        self.assertEqual(self.ed.selections(), 2)
        self.assertEqual((self.ed.selectionNStart(1), self.ed.selectionNEnd(1)), (4, 6))
        self.ed.setSel(3, 6)
        editor_keys.wrap_selection_with_carets(self.ed)
        self.assertEqual(self.ed.selections(), 2)
        self.assertEqual((self.ed.selectionNCaret(0), self.ed.selectionNCaret(1)), (3, 6))

    def test_color_picker_on_and_off_a_colour(self):
        self.ed.setText("a { color: #ff0000; }\n")
        self.ed.prefs.set("hyperlinksEnableColorPicker", True)
        self.ed.prefs.set("hyperlinksColorpickerAlwaysEnable", True)
        self.ed.gotoPos(13)
        with mock.patch.object(hyperlinks, "pick_color", return_value=QColor("#00ff00")):
            hyperlinks.launch_color_picker(self.ed)
        self.assertEqual(self.ed.getText().rstrip("\0"), "a { color: #00ff00; }\n")
        self.ed.gotoPos(0)
        with mock.patch.object(hyperlinks, "pick_color", return_value=QColor("#0000ff")):
            hyperlinks.launch_color_picker(self.ed)
        self.assertTrue(self.ed.getText().startswith("#0000ffa {"))

    def test_alternate_face(self):
        class Scheme:
            prefer_fixed = True
            common = {"default_fixed": {"face": "Mono A"}, "default_proportional": {"face": "Sans B"}}

            def default_style(self, language=None, alternate=False):
                return dict(self.common["default_proportional" if alternate else "default_fixed"], size=11)

        self.assertEqual(editor_font_settings(None, Scheme())[0], "Mono A")
        self.assertEqual(editor_font_settings(None, Scheme(), alternate=True)[0], "Sans B")
        self.ed.prefs.set("editUseAlternateFaceType", True)
        self.assertTrue(self.ed.alternate_face())


class WindowCommandsTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "page.html")
        with open(self.path, "w") as f:
            f.write(HTML)
        self.window = MainWindow(restore=False)
        self.window.open_file(self.path)
        self.ed = self.window._editor()
        self.commands = self.window._komodo_commands()

    def tearDown(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def test_internal_preview_and_source(self):
        with mock.patch.object(preview, "BrowserView", FakeBrowserView), \
                mock.patch.object(preview.PickPreviewDialog, "exec", return_value=True), \
                mock.patch.object(preview.PickPreviewDialog, "result_values",
                                  return_value={"preview": self.path, "browserType": "", "remember": False}):
            self.assertTrue(self.commands["cmd_browserPreviewInternalSameTabGroup"].enabled())
            self.commands["cmd_browserPreviewInternalSameTabGroup"].run()
        view = self.window.tabs.currentWidget()
        self.assertIsInstance(view, FakeBrowserView)
        self.assertIs(self.window.tabs.group_of(view), self.window.tabs.group_of(self.ed))
        self.commands["cmd_focusSource"].run()
        self.assertIs(self.window.tabs.currentWidget(), self.ed)

    def test_font_fixed_toggles_the_file_pref(self):
        self.commands["cmd_fontFixed"].run()
        self.assertTrue(self.ed.prefs.get("editUseAlternateFaceType"))
        self.commands["cmd_fontFixed"].run()
        self.assertFalse(self.ed.prefs.get("editUseAlternateFaceType"))

    def test_crumb_menu(self):
        with mock.patch("qtedit.statusbar.QMenu") as menu_class:
            self.commands["cmd_openCrumbMenu"].run()
        menu_class.return_value.exec.assert_called_once()

    def test_page_setup_and_tabstop_clear(self):
        from qtedit import printing, tabstops
        with mock.patch.object(printing, "page_setup") as page_setup:
            self.commands["cmd_printSetup"].run()
        page_setup.assert_called_once_with(self.window)
        self.ed.setText("")
        tree = tabstops.parse("for [[%tabstop1:i]] in [[%tabstop2:x]]:")
        tabstops.insert(self.ed, 0, tree)
        tabstops.set_table(self.ed, tree)
        self.assertIsNotNone(self.ed.tabstop_table)
        self.assertTrue(any(self.ed.indicatorAllOnFor(pos) & tabstops.TS_BITMASK
                            for pos in range(self.ed.length())))
        self.commands["cmd_tabstopClear"].run()
        self.assertIsNone(self.ed.tabstop_table)
        self.assertFalse(any(self.ed.indicatorAllOnFor(pos) & tabstops.TS_BITMASK
                             for pos in range(self.ed.length())))

    def test_commands_without_menu_items_can_have_keys(self):
        for name in ("cmd_buffer1", "cmd_focusProjectPane", "cmd_rename_tag", "cmd_openfilesGroupByExt"):
            self.assertIn(name, self.window._window_shortcuts)


if __name__ == "__main__":
    unittest.main()

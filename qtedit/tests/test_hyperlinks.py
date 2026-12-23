import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import hyperlinks, main_window  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _indicator_runs(ed):
    runs, pos = [], 0
    while pos < ed.length():
        end = ed.indicatorEnd(hyperlinks.INDICATOR, pos)
        if ed.indicatorValueAt(hyperlinks.INDICATOR, pos):
            runs.append((pos, end))
        if end <= pos:
            break
        pos = end
    return runs


class HandlersTestCase(unittest.TestCase):
    def setUp(self):
        self.ed = CodeEditor()
        self.ed.show()
        self.ed.open_file = mock.Mock()  # ed.window() is the editor itself

    def tearDown(self):
        self.ed.deleteLater()

    def show(self, text, pos):
        self.ed.setText(text)
        return hyperlinks.show(self.ed, pos, "manual")

    def test_url(self):
        handler = self.show("see https://example.com/a?b=1 here", 10)
        self.assertEqual(handler.name, "Image Previewer")
        self.assertEqual((self.ed.hyperlink.start, self.ed.hyperlink.end), (4, 29))
        self.assertEqual(_indicator_runs(self.ed), [(4, 29)])
        with mock.patch.object(hyperlinks, "open_url") as open_url:
            self.ed.hyperlink.jump(self.ed)
        open_url.assert_called_once_with("https://example.com/a?b=1")

    def test_image_preview(self):
        """ImagePreviewHandler.dwell: an image URL shows the image, shrunk
        into the 300x150 iframe; other URLs show nothing; the preview
        stays on mousemove and goes with the hyperlink."""
        from PySide6.QtGui import QImage
        handler = self.show("logo https://example.com/big.PNG end", 10)
        link = self.ed.hyperlink
        image = QImage(600, 100, QImage.Format.Format_RGB32)
        image.fill(QColor("red"))
        with mock.patch.object(type(handler), "_load", lambda _h, url, done: done(image)) as _:
            link.dwell(self.ed)
        panel = handler._panel
        self.assertTrue(panel.isVisible())
        self.assertEqual((panel.pixmap().width(), panel.pixmap().height()), (300, 50))
        self.ed.remove_hyperlinks("mousemove")
        self.assertTrue(panel.isVisible())
        self.ed.remove_hyperlinks("keyup")
        self.assertFalse(panel.isVisible())
        self.assertIsNone(self.ed.hyperlink)

        self.show("page https://example.com/index.html", 10)
        loads = []
        with mock.patch.object(type(handler), "_load", lambda _h, url, done: loads.append(url)):
            self.ed.hyperlink.dwell(self.ed)
        self.assertEqual(loads, [])
        small = QImage(20, 10, QImage.Format.Format_RGB32)
        self.assertEqual(hyperlinks.preview_pixmap(small).size().toTuple(), (20, 10))

    def test_disabled(self):
        self.ed.prefs.set("hyperlinksEnabled", False)
        self.assertIsNone(self.show("https://example.com", 3))
        self.assertIsNone(self.ed.hyperlink)

    def test_nothing_there(self):
        self.assertIsNone(self.show("plain words only", 3))

    def test_ip_address(self):
        self.show("host 10.0.0.1 up", 7)
        with mock.patch.object(hyperlinks, "open_url") as open_url:
            self.ed.hyperlink.jump(self.ed)
        open_url.assert_called_once_with("http://10.0.0.1")

    def test_byte_positions(self):
        handler = self.show("äö https://x.org", 10)
        self.assertEqual(handler.name, "Image Previewer")
        self.assertEqual((self.ed.hyperlink.start, self.ed.hyperlink.end), (5, 18))

    def test_relative_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.ed.filepath = os.path.join(tmp, "a.txt")
            self.show("see ./b.txt now", 6)
            self.ed.hyperlink.jump(self.ed)
        self.ed.open_file.assert_called_once_with(os.path.join(tmp, "./b.txt"))

    def test_href_anchor(self):
        text = '<a href="#top">x</a>\n<div id="top">'
        self.show(text, 10)
        self.ed.hyperlink.jump(self.ed)
        self.assertEqual(self.ed.currentPos(), text.index(' id="top"'))

    def test_missing_anchor_is_not_opened(self):
        self.show('<a href="#nowhere">x</a>', 10)
        self.ed.hyperlink.jump(self.ed)
        self.ed.open_file.assert_not_called()

    def test_django_template_alternative(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "templates"))
            open(os.path.join(tmp, "templates", "x.html"), "w").close()
            os.makedirs(os.path.join(tmp, "app"))
            self.ed.filepath = os.path.join(tmp, "app", "views.py")
            self.ed.set_lexer_for_filename(self.ed.filepath, "")
            self.show('render_to_response("x.html")', 22)
            self.ed.hyperlink.jump(self.ed)
        self.ed.open_file.assert_called_once_with(os.path.join(tmp, "templates", "x.html"))

    def test_remote_file_stays_on_server(self):
        self.ed.filepath = "sftp://host/home/u/a.html"
        self.assertEqual(hyperlinks.path_for(self.ed, "../b.html"), "sftp://host/home/b.html")

    def test_color_picker(self):
        self.show("a { color: #ff0000; }", 13)
        self.assertEqual(self.ed.hyperlink.handler.name, "Color picker")
        with mock.patch.object(hyperlinks, "pick_color", return_value=QColor(0, 128, 0)) as pick:
            self.ed.hyperlink.jump(self.ed)
        self.assertEqual(pick.call_args[0][1].name(), "#ff0000")
        self.assertEqual(self.ed.current_text(), "a { color: #008000; }")
        self.assertEqual(self.ed.currentPos(), 18)

    def test_color_picker_keeps_rgb_and_alpha(self):
        self.show("rgb(255, 0, 0)", 3)
        with mock.patch.object(hyperlinks, "pick_color", return_value=QColor(1, 2, 3)):
            self.ed.hyperlink.jump(self.ed)
        self.assertEqual(self.ed.current_text(), "rgb(1, 2, 3)")
        self.show("#fff", 1)
        with mock.patch.object(hyperlinks, "pick_color", return_value=QColor(1, 2, 3, 128)):
            self.ed.hyperlink.jump(self.ed)
        self.assertEqual(self.ed.current_text(), "rgba(1, 2, 3, 0.5)")

    def test_named_color_only_in_enabled_languages(self):
        self.ed.set_lexer_for_filename("x.css", "")
        self.assertEqual(self.show("a { color: red; }", 12).name, "Color picker")
        self.ed.set_lexer_for_filename("x.py", "")
        self.assertIsNone(self.show("red = 1", 1))

    def test_parse_color(self):
        self.assertEqual(hyperlinks.parse_color("rgb(100%, 0%, 50%)").getRgb(), (255, 0, 127, 255))
        self.assertEqual(hyperlinks.parse_color("hsl(120, 100%, 50%)").name(), "#00ff00")
        self.assertAlmostEqual(hyperlinks.parse_color("rgba(0,0,0,0.25)").alphaF(), 0.25, places=2)
        self.assertEqual(hyperlinks.parse_color("ReD").name(), "#ff0000")
        self.assertFalse(hyperlinks.parse_color("rgb(300, 0, 0)").isValid())

    def test_goto_definition(self):
        self.ed.codeintel_enabled = lambda ed: ed.language_name() in ("Python", "Python3")
        self.ed.go_to_definition = mock.Mock()
        self.ed.filepath = "/tmp/x.py"
        self.ed.set_lexer_for_filename(self.ed.filepath, "")
        self.show("os.path.join(a)\n", 9)
        self.assertEqual(self.ed.hyperlink.handler.name, "Goto Definition")
        self.assertEqual((self.ed.hyperlink.start, self.ed.hyperlink.end), (0, 12))
        self.ed.hyperlink.jump(self.ed)
        self.ed.go_to_definition.assert_called_once_with(self.ed)
        self.ed.remove_hyperlinks("mousemove")
        self.assertIsNotNone(self.ed.hyperlink)  # stays for its tooltip
        self.ed.remove_hyperlinks("keyup")
        self.assertIsNone(self.ed.hyperlink)

    def test_goto_definition_not_in_strings(self):
        self.ed.codeintel_enabled = lambda ed: ed.language_name() in ("Python", "Python3")
        self.ed.filepath = "/tmp/x.py"
        self.ed.set_lexer_for_filename(self.ed.filepath, "")
        self.assertIsNone(self.show("x = 'word'\n", 6))

    def test_definition_tooltip(self):
        html = hyperlinks.definition_tooltip({"name": "join", "ilk": "function", "signature": "join(a, *p)",
                                              "lang": "Python", "path": "/usr/lib/posixpath.py", "line": 71,
                                              "doc": "Join <paths>."})
        self.assertIn("<b>join</b>(a, *p)", html)
        self.assertIn("Defined in: /usr/lib/posixpath.py", html)
        self.assertIn("Join &lt;paths&gt;.", html)


class EditorEventsTestCase(unittest.TestCase):
    def setUp(self):
        self.ed = CodeEditor()
        self.ed.resize(400, 200)
        self.ed.show()
        self.ed.setText("go to https://example.com now")
        QTest.qWaitForWindowExposed(self.ed)
        self.point = QPoint(self.ed.pointXFromPosition(12) + 2,
                            self.ed.pointYFromPosition(12) + self.ed.textHeight(0) // 2)

    def tearDown(self):
        self.ed.deleteLater()

    def test_ctrl_shows_and_release_removes(self):
        self.ed.last_mouse_xy = (self.point.x(), self.point.y())
        QTest.keyPress(self.ed, Qt.Key.Key_Control)
        self.assertIsNotNone(self.ed.hyperlink)
        QTest.keyRelease(self.ed, Qt.Key.Key_Control)
        self.assertIsNone(self.ed.hyperlink)

    def test_mouse_move_while_ctrl_is_down(self):
        QTest.keyPress(self.ed, Qt.Key.Key_Control)
        QTest.mouseMove(self.ed.viewport(), self.point)
        self.assertEqual((self.ed.hyperlink.start, self.ed.hyperlink.end), (6, 25))
        QTest.mouseMove(self.ed.viewport(), QPoint(2, 5))
        self.assertIsNone(self.ed.hyperlink)

    def test_other_key_removes(self):
        self.ed.last_mouse_xy = (self.point.x(), self.point.y())
        QTest.keyPress(self.ed, Qt.Key.Key_Control)
        QTest.keyPress(self.ed, Qt.Key.Key_Left, Qt.KeyboardModifier.ControlModifier)
        self.assertIsNone(self.ed.hyperlink)

    def test_ctrl_click_jumps(self):
        self.ed.last_mouse_xy = (self.point.x(), self.point.y())
        QTest.keyPress(self.ed, Qt.Key.Key_Control)
        with mock.patch.object(hyperlinks, "open_url") as open_url:
            QTest.mouseClick(self.ed.viewport(), Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.ControlModifier, self.point)
        open_url.assert_called_once_with("https://example.com")
        self.assertIsNone(self.ed.hyperlink)
        self.assertEqual(self.ed.selections(), 1)


class InvokeHyperlinkTestCase(unittest.TestCase):
    def test_at_the_caret(self):
        window = main_window.MainWindow()
        try:
            editor = window.new_file("Text")
            editor.setText("x https://example.com")
            editor.gotoPos(5)
            with mock.patch.object(hyperlinks, "open_url") as open_url:
                window._run_command_id("cmd_invokeHyperlink")
            open_url.assert_called_once_with("https://example.com")
        finally:
            window.close_without_asking()
            window.deleteLater()
            _app.processEvents()


if __name__ == "__main__":
    unittest.main()

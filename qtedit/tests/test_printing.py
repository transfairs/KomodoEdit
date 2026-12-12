import unittest

from PySide6.QtWidgets import QApplication

from qtedit import printing
from qtedit.editor import CodeEditor

_app = QApplication.instance() or QApplication([])

SRC = 'def f(a):\n\treturn "x<y"  # c\n'


class PrintingTestCase(unittest.TestCase):
    def setUp(self):
        self.editor = CodeEditor()
        self.editor.set_lexer_for_filename("x.py", SRC)
        self.editor.setText(SRC)
        self.editor._rehighlight()

    def tearDown(self):
        self.editor.deleteLater()
        _app.processEvents()

    def test_black_and_white_html(self):
        html = printing.to_html(self.editor, "x.py")
        self.assertIn("<title>x.py</title>", html)
        self.assertIn("span.keywords {\n    font-weight: bold;\n}", html)
        self.assertIn("span.comments {\n    font-style: italic;\n}", html)
        self.assertIn('<span class="linenumbers">&nbsp;&nbsp;&nbsp;2&nbsp;&nbsp;&nbsp;&nbsp;</span>'
                      '<span class="default">&nbsp;&nbsp;&nbsp;&nbsp;</span><span class="keywords">return</span>',
                      html)
        self.assertIn('<span class="strings">"x&lt;y"</span>', html)
        self.assertNotIn("&nbsp;3&nbsp;", html)

    def test_color_selection_and_wrapping(self):
        self.editor.setSel(14, 20)
        html = printing.to_html(self.editor, "x.py", {"print_showLineNos": False, "print_lineLength": 0},
                                selection_only=True, force_color=True)
        self.assertIn("color: #", html.split("span.keywords")[1].split("}")[0])
        self.assertIn('<br /><span class="default">' + "&nbsp;" * 7 + '</span><span class="keywords">urn</span>',
                      html)
        wrapped = printing.to_html(self.editor, "x.py", {"print_lineLength": 12})
        self.assertIn('<br /><span class="linenumbers">' + "&nbsp;" * 8 + "</span>", wrapped)

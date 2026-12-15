import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import klint  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402
from qtedit.lint import SEV_ERROR, SEV_INFO, SEV_WARNING, LintResult, LintResults  # noqa: E402

_app = QApplication.instance() or QApplication([])


class FakeLint:
    def __init__(self, results):
        from PySide6.QtCore import QObject, Signal

        class Emitter(QObject):
            results_changed = Signal()
        self._emitter = Emitter()
        self.results_changed = self._emitter.results_changed
        self.results = LintResults(results)
        self.requested = 0

    def request(self, reason=""):
        self.requested += 1


def rows(pane):
    return [[pane.tree.topLevelItem(i).text(c) for c in range(3)] for i in range(pane.tree.topLevelItemCount())]


class KlintTestCase(unittest.TestCase):
    def setUp(self):
        self.ed = CodeEditor()
        self.ed.setText("a\n\tbad\nc\nd\n")
        self.ed.lint = FakeLint([
            LintResult("zeta warning", SEV_WARNING, 3, 1),
            LintResult("Alpha error", SEV_ERROR, 2, 2),
            LintResult("an info", SEV_INFO, 4, 1),
            LintResult("beta error", SEV_ERROR, 1, 1),
        ])
        self.pane = klint.KlintPane()
        self.pane.set_editor(self.ed)

    def tearDown(self):
        self.pane.deleteLater()
        self.ed.deleteLater()

    def test_rows_count_and_no_info(self):
        self.assertEqual(rows(self.pane), [["1", "Error", "beta error"], ["2", "Error", "Alpha error"],
                                           ["3", "Warning", "zeta warning"]])
        self.assertEqual(self.pane.count.text(), "2 Error(s), 1 Warning(s)")

    def test_filters(self):
        self.pane.filter_type.setCurrentIndex(self.pane.filter_type.findData(klint.WARNING))
        self.pane._filter_changed()
        self.assertEqual([r[2] for r in rows(self.pane)], ["zeta warning"])
        self.pane.filter_type.setCurrentIndex(self.pane.filter_type.findData(klint.ALL))
        self.pane.filter_pattern.setText("ERROR")
        self.assertEqual([r[2] for r in rows(self.pane)], ["beta error", "Alpha error"])
        self.pane.filter_type.setCurrentIndex(self.pane.filter_type.findData(klint.NONE))
        self.pane._filter_changed()
        self.assertEqual(rows(self.pane), [])

    def test_sorting(self):
        self.pane._sort(2)  # Description, ascending
        self.assertEqual([r[2] for r in rows(self.pane)], ["Alpha error", "beta error", "zeta warning"])
        self.pane._sort(2)
        self.assertEqual([r[2] for r in rows(self.pane)], ["zeta warning", "beta error", "Alpha error"])
        self.pane._sort(1)  # Type: warnings (1) before errors (2), ties by line
        self.assertEqual([r[0] for r in rows(self.pane)], ["3", "1", "2"])

    def test_per_view_settings(self):
        self.pane.filter_pattern.setText("zeta")
        other = CodeEditor()
        other.lint = FakeLint([LintResult("x", SEV_ERROR, 1, 1)])
        self.pane.set_editor(other)
        self.assertEqual(self.pane.filter_pattern.text(), "")
        self.pane.set_editor(self.ed)
        self.assertEqual(self.pane.filter_pattern.text(), "zeta")
        other.deleteLater()

    def test_double_click_and_refresh(self):
        item = self.pane.tree.topLevelItem(1)  # line 2, column 2 (after the tab)
        self.pane._double_clicked(item, 0)
        self.assertEqual(self.ed.currentPos(), self.ed.findColumn(1, 1))
        self.pane.refresh_lint()
        self.assertEqual(self.ed.lint.requested, 1)

    def test_new_results(self):
        self.ed.lint.results = LintResults([LintResult("new", SEV_WARNING, 1, 1)])
        self.ed.lint.results_changed.emit()
        self.assertEqual(rows(self.pane), [["1", "Warning", "new"]])


if __name__ == "__main__":
    unittest.main()

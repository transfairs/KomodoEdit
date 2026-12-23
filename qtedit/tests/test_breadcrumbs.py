import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from qtedit.statusbar import Breadcrumbs, OverflowCrumb  # noqa: E402

_app = QApplication.instance() or QApplication([])


class BreadcrumbOverflowTestCase(unittest.TestCase):
    """breadcrumbs.js checkOverflow(): a "..." button for the leading
    crumbs that don't fit; the first crumb left gets the first-child
    margin."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "aaaa", "bbbb", "cccc", "file.py")
        os.makedirs(os.path.dirname(self.path))
        open(self.path, "w").close()
        # In a parent: a top-level window can't get narrower than its layout.
        self.window = QWidget()
        self.bar = Breadcrumbs(self.window)
        self.bar.set_path(self.path)
        self.window.show()

    def tearDown(self):
        self.window.deleteLater()

    def fit(self, width):
        self.bar.resize(width, 30)
        QApplication.processEvents()
        self.bar._update_overflow()

    def test_everything_fits(self):
        self.fit(5000)
        self.assertTrue(self.bar._overflow.isHidden())
        self.assertEqual(self.bar.overflown_crumbs(), [])
        self.assertEqual(self.bar._crumbs[0]._style["margin_left"], self.bar._first_margin)

    def test_leading_crumbs_go_into_the_overflow_menu(self):
        crumbs = self.bar._crumbs
        tail = sum(c.sizeHint().width() for c in crumbs[-2:])
        self.fit(tail + OverflowCrumb.WIDTH + 4 + 2)
        self.assertFalse(self.bar._overflow.isHidden())
        hidden = self.bar.overflown_crumbs()
        self.assertEqual(hidden, crumbs[:-2])
        self.assertEqual(crumbs[-2]._style["margin_left"], self.bar._first_margin)
        self.assertEqual(crumbs[0]._style["margin_left"], 0)
        self.assertEqual(self.bar._overflow.width(), OverflowCrumb.WIDTH)

    def test_the_file_crumb_always_stays(self):
        self.fit(10)
        self.assertEqual(self.bar.overflown_crumbs(), self.bar._crumbs[:-1])
        self.assertFalse(self.bar._crumbs[-1].isHidden())

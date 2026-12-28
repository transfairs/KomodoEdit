"""Komodo IDE's scc-properties.xul: the file and project properties'
Source Code Control page."""
import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import file_prefs, prefs_panels  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.scc_ui import properties  # noqa: E402

_app = QApplication.instance() or QApplication([])


class FakeView:
    filepath = "/work/repo/a.py"


class SccPropertiesTestCase(unittest.TestCase):
    def setUp(self):
        properties.register()

    def panel(self, info, context=None):
        context = context or {"kind": "view", "view": FakeView()}
        panel = prefs_panels.Panel(properties.URL, context=context)
        self.addCleanup(panel.deleteLater)
        with mock.patch.object(properties.SccPropertiesScript, "info", lambda _self, path: info):
            panel.load(PrefSet())
        return panel

    def test_in_the_file_and_project_trees(self):
        for kind in ("view", "project"):
            top = file_prefs.category_tree(kind)[0]
            ids = [c["id"] for c in top.get("children") or []]
            self.assertIn("sccProperties", ids, kind)
            if "mappedURIsItem" in ids:
                self.assertEqual(ids.index("sccProperties"), ids.index("mappedURIsItem") + 1)

    def test_status_and_revisions(self):
        panel = self.panel({"sccType": "svn", "sccAction": "edit", "sccDepotRevision": "12",
                            "sccLocalRevision": "?"})
        e = panel.elements
        self.assertEqual(e["scc-name"].text(), "a.py")
        self.assertTrue(e["scc-name"].isReadOnly())
        self.assertEqual(e["scc-type"].text(), "Subversion")
        self.assertEqual(e["scc-status"].text(), "edit")
        self.assertEqual(e["scc-depotRevision"].text(), "12")
        self.assertFalse(e["scc-localRevision"].isVisibleTo(panel))
        self.assertFalse(e["scc-localRevision-label"].isVisibleTo(panel))

    def test_not_under_source_code_control(self):
        panel = self.panel(None)
        self.assertEqual(panel.elements["scc-name"].text(), "a.py")
        self.assertEqual(panel.elements["scc-type"].text(), "N/A")

    def test_project_uses_the_project_file(self):
        project = mock.Mock(path="/work/repo/site.komodoproject")
        panel = self.panel({"sccType": "git", "sccStatus": "ok"}, {"kind": "project", "project": project})
        self.assertEqual(panel.elements["scc-name"].text(), "site.komodoproject")
        self.assertEqual(panel.elements["scc-type"].text(), "Git")
        self.assertEqual(panel.elements["scc-status"].text(), "ok")


if __name__ == "__main__":
    unittest.main()

"""File > Source Control: blame in the editor, branches, merge
conflicts and the Git pane, in a window, against real repositories."""

import os
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from qtedit import blame, conflicts, scc, scc_dialogs, vcs  # noqa: E402
from qtedit.vcs_dock import PATH_ROLE, VCSPanel  # noqa: E402
from test_vcs import GIT, GitEnv  # noqa: E402

_app = QApplication.instance() or QApplication([])


def wait_for(predicate, timeout=20):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            return False
        _app.processEvents()
        time.sleep(0.01)
    return True


@unittest.skipUnless(GIT, "git is not installed")
class DialogsTestCase(GitEnv, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self._question = QMessageBox.question
        self._warning = QMessageBox.warning
        self.warnings = []
        QMessageBox.warning = lambda _p, title, text, *a: self.warnings.append((title, text))

    def tearDown(self):
        QMessageBox.question = self._question
        QMessageBox.warning = self._warning
        super().tearDown()

    def test_branches_dialog(self):
        self.commit("f.txt", "1\n", "one")
        dialog = scc_dialogs.BranchesDialog(self.root)
        changes = []
        dialog.changed.connect(lambda: changes.append(1))
        self.assertIn("main", dialog._current.text())
        self.assertTrue(dialog.create("topic", checkout=False))
        dialog.select("topic")
        self.assertEqual(dialog.selected(), ("topic", False))
        for key in ("checkout", "rename", "delete", "merge"):
            self.assertTrue(dialog.buttons[key].isEnabled(), key)
        dialog.select("main")  # the current one
        self.assertFalse(dialog.buttons["checkout"].isEnabled())
        self.assertFalse(dialog.buttons["delete"].isEnabled())
        self.assertTrue(dialog.checkout("topic"))
        self.assertEqual(vcs.current_branch(self.root), "topic")
        self.assertIn("topic", dialog._current.text())
        self.assertTrue(dialog.rename("main", "trunk"))
        self.assertFalse(dialog.create("bad name"))
        self.assertEqual(self.warnings[-1][0], "New Branch")
        self.assertEqual(len(changes), 3)
        dialog.deleteLater()

    def test_merge_reports_conflicts(self):
        self.commit("a.txt", "one\ntwo\n", "start")
        self.git("checkout", "-q", "-b", "feature")
        self.commit("a.txt", "one\nTWO\n", "feature")
        self.git("checkout", "-q", "main")
        self.commit("a.txt", "one\n2\n", "main")
        dialog = scc_dialogs.BranchesDialog(self.root)
        found = []
        dialog.conflictsFound.connect(found.append)
        self.assertFalse(dialog.merge("feature"))
        self.assertEqual(found, [["a.txt"]])
        self.assertEqual(self.warnings, [])
        dialog.deleteLater()

    def test_clean_merge(self):
        self.commit("a.txt", "a\n", "start")
        self.git("checkout", "-q", "-b", "feature")
        self.commit("b.txt", "b\n", "feature")
        self.git("checkout", "-q", "main")
        dialog = scc_dialogs.BranchesDialog(self.root)
        self.assertTrue(dialog.merge("feature"))
        self.assertTrue(os.path.exists(os.path.join(self.root, "b.txt")))
        dialog.deleteLater()

    def test_conflict_window(self):
        self.make_conflict()
        window = scc_dialogs.ConflictWindow(self.root, "a.txt")
        self.assertEqual(len(window.conflicts), 1)
        self.assertEqual(window.ours.toPlainText(), "two (main)\n")
        self.assertEqual(window.theirs.toPlainText(), "TWO (feature)\n")
        self.assertIn("Ours (HEAD)", window._ours_label.text())
        self.assertIn("Theirs (feature)", window._theirs_label.text())
        self.assertFalse(window.save_button.isEnabled())
        self.assertIn(conflicts.OURS_MARKER, window.result.toPlainText())
        window.choose(conflicts.THEIRS_THEN_OURS)
        self.assertEqual(window.result.toPlainText(), "TWO (feature)\ntwo (main)\n")
        self.assertTrue(window.save_button.isEnabled())
        # Written by hand.
        window.result.setPlainText("two, merged\n")
        resolved = []
        window.resolved.connect(resolved.append)
        self.assertTrue(window.save())
        with open(os.path.join(self.root, "a.txt")) as f:
            self.assertEqual(f.read(), "one\ntwo, merged\nthree\n")
        self.assertEqual(vcs.conflicted_files(self.root), [])
        self.assertEqual(resolved, [os.path.join(self.root, "a.txt")])
        window.deleteLater()

    def test_conflict_window_several_and_whole_file(self):
        self.commit("b.txt", "1\nx\n2\n3\n4\n5\n6\ny\n", "start")
        self.git("checkout", "-q", "-b", "feature")
        self.commit("b.txt", "1\nX feature\n2\n3\n4\n5\n6\nY feature\n", "feature")
        self.git("checkout", "-q", "main")
        self.commit("b.txt", "1\nX main\n2\n3\n4\n5\n6\nY main\n", "main")
        vcs.git_merge(self.root, "feature")
        window = scc_dialogs.ConflictWindow(self.root, "b.txt")
        self.assertEqual(len(window.conflicts), 2)
        self.assertFalse(window._previous.isEnabled())
        window.choose(conflicts.OURS)
        self.assertFalse(window.save_button.isEnabled())
        window.show_conflict(1)
        self.assertEqual(window.ours.toPlainText(), "Y main\n")
        self.assertIn("unresolved", window._position.text())
        self.assertTrue(window.take_side("theirs"))
        with open(os.path.join(self.root, "b.txt")) as f:
            self.assertEqual(f.read(), "1\nX feature\n2\n3\n4\n5\n6\nY feature\n")
        self.assertEqual(vcs.conflicted_files(self.root), [])
        window.deleteLater()

    def test_vcs_panel_merge_state(self):
        self.make_conflict()
        panel = VCSPanel(self.root)
        self.assertEqual(panel.branch_button.text(), "Branch: main")
        self.assertFalse(panel._merge_row.isHidden())
        self.assertIn("1 file(s) with conflicts", panel.merge_label.text())
        item = panel._tree.topLevelItem(0)
        self.assertEqual(item.text(0), "conflict")
        requested = []
        panel.conflict_requested.connect(requested.append)
        panel._on_double_clicked(item, 0)
        self.assertEqual(requested, ["a.txt"])
        vcs.git_merge_abort(self.root)
        panel.refresh()
        self.assertTrue(panel._merge_row.isHidden())
        panel.deleteLater()


@unittest.skipUnless(GIT, "git is not installed")
class BlameTestCase(GitEnv, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from qtedit.editor import CodeEditor
        self.commit("f.py", "a = 1\nb = 2\nc = 3\n", "first")
        self.commit("f.py", "a = 1\nb = 20\nc = 3\n", "change b")
        self.path = os.path.join(self.root, "f.py")
        self.editor = CodeEditor()
        self.editor.filepath = self.path
        with open(self.path) as f:
            self.editor.setText(f.read())

    def tearDown(self):
        self.editor.deleteLater()
        _app.processEvents()
        super().tearDown()

    def test_margin(self):
        view = blame.Blame(self.editor, self.root, self.path)
        updates = []
        view.updated.connect(lambda: updates.append(1))
        self.assertTrue(wait_for(lambda: updates))
        self.assertEqual([line.summary for line in view.lines], ["first", "change b", "first"])
        self.assertGreater(self.editor.marginWidthN(blame.BLAME_MARGIN), 0)
        self.assertIn("Ada Tester", self.editor.marginText(0))
        self.assertTrue(self.editor.marginText(1).startswith(view.lines[1].short_hash[:7]))
        self.assertIn("change b", blame.tooltip(view.lines[1]))
        # Unsaved edits: the new line is not committed yet.
        updates.clear()
        self.editor.insertText(0, "new = 0\n")
        self.assertTrue(wait_for(lambda: updates))
        self.assertEqual(self.editor.marginText(0), blame.NOT_COMMITTED)
        self.assertEqual(len(view.lines), 4)
        # A click shows the commit.
        clicked = []
        view.commitRequested.connect(clicked.append)
        view._on_margin_clicked(self.editor.positionFromLine(2), 0, blame.BLAME_MARGIN)
        self.assertEqual(clicked, [view.lines[2].commit])
        view._on_margin_clicked(self.editor.positionFromLine(0), 0, blame.BLAME_MARGIN)
        self.assertEqual(len(clicked), 1)  # not committed: nothing to show
        view.stop()
        self.assertEqual(self.editor.marginWidthN(blame.BLAME_MARGIN), 0)
        self.assertEqual(self.editor.marginText(1), "")

    def test_runs_share_one_label(self):
        self.commit("g.py", "1\n2\n3\n", "three lines")
        path = os.path.join(self.root, "g.py")
        with open(path) as f:
            self.editor.setText(f.read())
        view = blame.Blame(self.editor, self.root, path)
        self.assertTrue(wait_for(lambda: view.lines and not view.is_busy()))
        self.assertTrue(self.editor.marginText(0))
        self.assertEqual(self.editor.marginText(1), "")
        self.assertEqual(self.editor.marginText(2), "")
        view.stop()

    def test_untracked_file_fails(self):
        path = self.write("new.py", "x = 1\n")
        failures = []
        view = blame.Blame(self.editor, self.root, path)
        view.failed.connect(failures.append)
        self.assertTrue(wait_for(lambda: failures))
        self.assertEqual(view.lines, [])
        view.stop()


@unittest.skipUnless(GIT, "git is not installed")
class WindowTestCase(GitEnv, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from qtedit.main_window import MainWindow
        self.commit("f.py", "a = 1\nb = 2\n", "first")
        self.path = os.path.join(self.root, "f.py")
        self.window = MainWindow(restore=False)
        self.window.resize(1000, 700)
        self.window.show()
        self.window.open_file(self.path)
        self.commands = self.window._komodo_commands()
        self.scc = self.window.source_control()

    def tearDown(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        super().tearDown()

    def test_menu(self):
        file_menu = self.window.menuBar().findChild(type(self.window.menuBar().actions()[0].menu()), "menu_file")
        labels = [a.text().replace("&", "").split("\t")[0] for a in file_menu.actions()]
        self.assertEqual(labels[labels.index("Refresh Status") + 1], "Source Control")
        for command_id in ("cmd_SCCdiff", "cmd_SCCblame", "cmd_SCCbranches",
                           "cmd_SCCresolveConflicts", "cmd_SCCmergeAbort"):
            self.assertIn(command_id, self.window._menu_builder.actions)
        self.assertTrue(self.commands["cmd_SCCblame"].enabled())
        self.assertTrue(self.commands["cmd_SCCbranches"].enabled())
        self.assertFalse(self.commands["cmd_SCCresolveConflicts"].enabled())
        self.assertFalse(self.commands["cmd_SCCmergeAbort"].enabled())

    def test_context_menu(self):
        builder = self.window._menu_builder
        menu = builder.context_menu("editorContextMenu", self.window,
                                    insert=[(scc.EDITOR_CONTEXT_ANCHOR, scc.MENU)])
        nodes = [a.text().replace("&", "") for a in menu.actions()]
        self.assertEqual(nodes[nodes.index("Quick Bookmarks") + 1], "Source Control")
        menu.deleteLater()

    def test_blame_toggle_and_commit(self):
        editor = self.window._editor()
        self.assertFalse(self.commands["cmd_SCCblame"].checked())
        self.commands["cmd_SCCblame"].run()
        view = self.scc.blame_of(editor)
        self.assertIsNotNone(view)
        self.assertTrue(self.commands["cmd_SCCblame"].checked())
        self.assertTrue(wait_for(lambda: view.lines and not view.is_busy()))
        shown = []
        self.window.show_diff_window = lambda text, title, *a, **k: shown.append((title, text))
        view.commitRequested.emit(view.lines[0].commit)
        self.assertEqual(shown[0][0], f"Commit {view.lines[0].commit[:8]}")
        self.assertIn("first", shown[0][1])
        self.commands["cmd_SCCblame"].run()
        self.assertIsNone(self.scc.blame_of(editor))
        self.assertEqual(editor.marginWidthN(blame.BLAME_MARGIN), 0)

    def test_diff(self):
        editor = self.window._editor()
        editor.insertText(0, "# new\n")
        editor.setSavePoint()
        with open(self.path, "w") as f:
            f.write(editor.current_text())
        shown = []
        self.window.show_diff_window = lambda text, title, *a, **k: shown.append((title, text))
        self.commands["cmd_SCCdiff"].run()
        self.assertEqual(shown[0][0], "Diff: f.py")
        self.assertIn("+# new", shown[0][1])

    def test_resolve_and_checkout_reload(self):
        self.commit("a.txt", "one\ntwo\nthree\n", "start")
        self.git("checkout", "-q", "-b", "feature")
        self.commit("a.txt", "one\nTWO (feature)\nthree\n", "feature change")
        self.git("checkout", "-q", "main")
        self.commit("a.txt", "one\ntwo (main)\nthree\n", "main change")
        vcs.git_merge(self.root, "feature")
        self.assertTrue(self.commands["cmd_SCCresolveConflicts"].enabled())
        self.assertTrue(self.commands["cmd_SCCmergeAbort"].enabled())
        window = self.scc.resolve_conflicts()
        self.assertIsInstance(window, scc_dialogs.ConflictWindow)
        self.assertEqual(window.rel_path, "a.txt")
        self.assertIs(self.scc.resolve_conflicts(), window)  # one window per file
        window.choose(conflicts.OURS)
        self.assertTrue(window.save())
        _app.processEvents()
        self.assertFalse(self.commands["cmd_SCCresolveConflicts"].enabled())
        self.assertNotIn(window.path, self.scc._conflict_windows)

    def test_branch_checkout_reloads_open_files(self):
        self.git("checkout", "-q", "-b", "other")
        self.commit("f.py", "a = 1\nb = 2\nc = 3\n", "other change")
        self.git("checkout", "-q", "main")
        dialog = self.scc.branches()
        self.assertIsNotNone(dialog)
        self.assertTrue(dialog.checkout("other"))
        self.assertTrue(wait_for(lambda: "c = 3" in self.window._editor().current_text(), 10))
        dialog.close()

    def test_panel_follows_outside_changes(self):
        from qtedit.projects import model as project_model
        project = project_model.create_project(os.path.join(self.root, "p.komodoproject"), "p")
        project_model.save_project(project)
        self.git("add", "p.komodoproject")
        self.git("commit", "-q", "-m", "project")
        self.assertTrue(self.window.open_project_path(project.path, skip_recent_open=True))
        panel = self.window._vcs_panel
        self.assertIsNotNone(panel)
        watcher = self.window._repo_watcher
        self.assertEqual(watcher.root, self.root)
        self.assertTrue(watcher.watched())

        def paths():
            return [panel._tree.topLevelItem(i).data(0, PATH_ROLE)
                    for i in range(panel._tree.topLevelItemCount())]
        self.assertEqual(paths(), [])
        self.write("new.txt", "x\n")
        self.git("add", "new.txt")  # outside qtedit
        self.assertTrue(wait_for(lambda: paths() == ["new.txt"], 10))
        panel._tree.topLevelItem(0).setSelected(True)
        blames = []
        self.scc.refresh_blames = lambda: blames.append(1)
        self.git("commit", "-q", "-m", "outside")
        self.assertTrue(wait_for(lambda: paths() == [] and blames, 10))
        self.write("new.txt", "y\n")
        watcher.check()  # what coming back to the window does
        self.assertEqual(paths(), ["new.txt"])

    def test_watcher_stops_without_a_repository(self):
        watcher = self.window._repo_watcher
        watcher.watch(self.root)
        self.assertTrue(watcher.watched())
        watcher.watch(None)
        self.assertEqual(watcher.watched(), [])
        self.assertIsNone(watcher.root)


if __name__ == "__main__":
    unittest.main()

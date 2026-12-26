"""scc_ui in a window against real git repositories: File > Source
Code Control and its enable logic, the commands, the tab, editor,
Places and projects menus, the status colors, the status bar's
branch, the toolbar button, the Version Control pane, open for edit
on save, the ssh warning and the web service."""
import os
import unittest
from unittest import mock

from test_scc_ui_support import GIT, GitScratch, app, wait_for

from PySide6.QtWidgets import QMenu

from qtedit import dialogs, notify
from qtedit.prefs import get_global_prefs
from qtedit.scc_backends import base
from qtedit.scc_ui import common, controller as controller_module
from qtedit.scc_ui.service import color_for_var, service


class WindowBase(GitScratch):
    def setUp(self):
        super().setUp()
        self.commit("a.txt", "one\ntwo\n", "first")
        self.commit("sub/b.txt", "b\n", "second")
        self.answers = {"yes_no": "Yes", "yes_no_cancel": "Yes", "custom_buttons": None}
        self.alerts = []
        self.selected = None  # select_from_list: None for all
        for name in ("yes_no", "yes_no_cancel", "custom_buttons"):
            patcher = mock.patch.object(dialogs, name, side_effect=lambda *a, _n=name, **k: self.answers[_n])
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(dialogs, "alert", side_effect=lambda prefs, prompt, *a, **k:
                                    self.alerts.append(prompt))
        patcher.start()
        self.addCleanup(patcher.stop)

        def select(prefs, title, prompt, items, *a, **k):
            return list(range(len(items))) if self.selected is None else self.selected
        patcher = mock.patch.object(dialogs, "select_from_list", side_effect=select)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(common, "show", lambda window, message=None: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        from qtedit.main_window import MainWindow
        self.window = MainWindow(restore=False)
        self.addCleanup(self._close)
        self.window.resize(1000, 700)
        self.window.show()
        self.window._places.set_place(self.repo)
        self.controller = self.window.scc_ui()
        self.commands = self.window._komodo_commands()

    def _close(self):
        self.controller.close_dialogs()
        self.window.close_without_asking()
        self.window.deleteLater()
        app.processEvents()

    def open(self, name):
        self.window.open_file(self.path(name))
        editor = self.window._editor()
        self.assertEqual(editor.filepath, self.path(name))
        return editor

    def settle(self):
        # What the toolbar's polling asks for, then the checks.
        self.controller.current_backend()
        self.controller.file_backend()
        self.assertTrue(service().wait())
        self.controller.current_backend()
        service().refresh(forced=True)
        self.assertTrue(service().wait())
        app.processEvents()

    def run_command(self, command):
        self.assertTrue(self.commands[command].enabled(), command)
        self.commands[command].run()


@unittest.skipUnless(GIT, "git is not installed")
class MenuTest(WindowBase, unittest.TestCase):
    def test_file_menu(self):
        bar = self.window.menuBar()
        file_menu = bar.findChild(QMenu, "menu_file")
        labels = [a.text().replace("&", "").split("\t")[0] for a in file_menu.actions()]
        self.assertEqual(labels[labels.index("Refresh Status") + 1], "Source Code Control")
        scc_menu = bar.findChild(QMenu, controller_module.MENU_ID)
        for command in ("cmd_SCCcommit", "cmd_SCCpush", "cmd_SCCdiff", "cmd_SCCblame", "cmd_SCCbranches",
                        "cmd_SCCresolveConflicts", "cmd_SCCmergeAbort", "cmd_SCCcheckout"):
            self.assertIn(command, self.window._menu_builder.actions)
        self.open("a.txt")
        self.settle()
        scc_menu.aboutToShow.emit()
        shown = [a.text().replace("&", "").split("\t")[0] for a in scc_menu.actions()
                 if a.isVisible() and not a.isSeparator()]
        self.assertIn("Commit", shown)
        self.assertIn("Checkout / Clone", shown)
        self.assertNotIn("Abort Merge", shown)  # disabled items are hidden

    def test_enable_logic(self):
        outside = os.path.join(self.tmp, "plain")
        os.makedirs(outside)
        self.window._places.set_place(outside)
        self.settle()
        self.assertFalse(self.commands["cmd_SCCcommit"].enabled())
        self.assertFalse(self.commands["cmd_SCCadd_File"].enabled())  # no file: Komodo enabled it
        self.assertTrue(self.commands["cmd_SCCcheckout"].enabled())
        self.window._places.set_place(self.repo)
        self.settle()
        for command in ("cmd_SCCcommit", "cmd_SCCpush", "cmd_SCCpull", "cmd_SCCpullRebase", "cmd_SCCdiff",
                        "cmd_SCChistory", "cmd_SCCrevert", "cmd_SCCupdate"):
            self.assertTrue(self.commands[command].enabled(), command)
        self.assertFalse(self.commands["cmd_SCCedit"].enabled())  # git has no edit
        self.assertFalse(self.commands["cmd_SCCdiff_File"].enabled())
        self.open("a.txt")
        self.settle()
        self.assertTrue(self.commands["cmd_SCCdiff_File"].enabled())
        self.assertTrue(self.commands["cmd_SCCremove_File"].enabled())

    def test_editor_and_tab_menus(self):
        editor = self.open("a.txt")
        self.settle()
        builder = self.window._menu_builder
        menu = builder.context_menu("editorContextMenu", self.window,
                                    insert=[(controller_module.EDITOR_CONTEXT_ANCHOR, controller_module.EDITOR_MENU)])
        labels = [a.text().replace("&", "") for a in menu.actions()]
        self.assertEqual(labels[labels.index("Quick Bookmarks") + 1], "Source Code Control")
        sub = menu.findChild(QMenu, controller_module.EDITOR_MENU_ID)
        self.assertIn("Blame", [a.text().replace("&", "") for a in sub.actions()])
        menu.deleteLater()
        shown = []
        build = builder.context_menu

        def context_menu(*args, **kwargs):
            menu_ = build(*args, **kwargs)
            menu_.exec = lambda *a: shown.append(menu_)
            return menu_
        with mock.patch.object(builder, "context_menu", context_menu):
            self.window._show_tab_context_menu(self.window.tabs.indexOf(editor), self.window.pos())
        labels = [a.text().replace("&", "") for a in shown[0].actions()]
        self.assertIn("Source Code Control", labels)
        scc_menu = shown[0].findChild(QMenu, controller_module.TAB_MENU_ID)
        self.assertTrue(scc_menu.menuAction().isVisible())

    def test_places_menu(self):
        self.write("new.txt", "x\n")
        self.write("a.txt", "changed\n")
        self.settle()
        menu = QMenu()
        sub = self.controller.add_places_menu(menu, [self.path("new.txt")])
        actions = {a.objectName(): a for a in sub.actions() if a.objectName()}
        self.assertTrue(actions["placesContextMenu_sccButtonAdd"].isEnabled())
        self.assertFalse(actions["placesContextMenu_sccButtonCommit"].isEnabled())
        menu.clear()
        sub = self.controller.add_places_menu(menu, [self.path("a.txt")])
        actions = {a.objectName(): a for a in sub.actions() if a.objectName()}
        self.assertTrue(actions["placesContextMenu_sccButtonDiff"].isEnabled())
        self.assertTrue(actions["placesContextMenu_sccButtonCommit"].isEnabled())
        self.assertFalse(actions["placesContextMenu_sccButtonAdd"].isEnabled())
        # Komodo's places menu: the Add item runs Add on what was clicked.
        menu.clear()
        sub = self.controller.add_places_menu(menu, [self.path("new.txt")])
        actions = {a.objectName(): a for a in sub.actions() if a.objectName()}
        actions["placesContextMenu_sccButtonAdd"].trigger()
        self.assertTrue(wait_for(lambda: "new.txt" in self.git("diff", "--cached", "--name-only")))
        menu.deleteLater()
        # In the real Places menu, between Delete and Publishing.
        places_menu = QMenu()
        self.window._fill_places_context_menu(places_menu, [self.path("a.txt")])
        self.assertIsNotNone(places_menu.findChild(QMenu, "placesContextMenu_sccMenu"))
        places_menu.deleteLater()


@unittest.skipUnless(GIT, "git is not installed")
class CommandTest(WindowBase, unittest.TestCase):
    def test_diff_of_the_file(self):
        self.write("a.txt", "one\nTWO\n")
        self.open("a.txt")
        self.settle()
        shown = []
        self.window.show_diff_window = lambda text, title, *a, **k: shown.append((title, text))
        self.run_command("cmd_SCCdiff_File")
        self.assertTrue(wait_for(lambda: shown))
        self.assertEqual(shown[0][0], "git diff: a.txt")
        self.assertIn("+TWO", shown[0][1])

    def test_diff_in_a_tab_and_in_sync(self):
        self.write("a.txt", "one\nTWO\n")
        self.open("a.txt")
        self.settle()
        get_global_prefs().set("diffDisplayStyle", "tab")
        self.addCleanup(get_global_prefs().delete, "diffDisplayStyle")
        self.run_command("cmd_SCCdiff")
        self.assertTrue(wait_for(lambda: "+TWO" in (self.window._editor().current_text() or "")))
        self.assertEqual(self.window._editor().language_name(), "Diff")
        self.git("checkout", "--", "a.txt")
        done = []
        self.controller.diff(base.backend("git"), [self.repo], callback=lambda r, e: done.append(1))
        self.assertTrue(wait_for(lambda: done))
        self.assertEqual(self.alerts, [controller_module.IN_SYNC])

    def test_add_commit_and_status_colors(self):
        path = self.write("new.txt", "new\n")
        editor = self.open("new.txt")
        self.settle()
        self.assertIsNone(self.window.scc_color(path))
        self.run_command("cmd_SCCadd_File")
        self.assertTrue(wait_for(lambda: "new.txt" in self.git("diff", "--cached", "--name-only")))
        self.assertTrue(wait_for(lambda: self.window.scc_color(path) == color_for_var("scc-new")))
        index = self.window.tabs.indexOf(editor)
        bar = self.window.tabs.tabBar(index)
        self.assertTrue(wait_for(lambda: bar.scc_color(self.window.tabs.local_index(index))
                                 == color_for_var("scc-new")))
        dialog = self.controller.commit(base.backend("git"), [path])
        view = dialog.view
        self.assertTrue(wait_for(lambda: view.entries))
        view.toggle_all()
        view.summary.setPlainText("add new.txt")
        self.assertTrue(view.commit())
        self.assertTrue(wait_for(lambda: "add new.txt" in self.git("log", "--format=%s")))
        self.assertIn("add new.txt", get_global_prefs().get("commit_message_history"))
        self.assertTrue(wait_for(lambda: self.window.scc_color(path) == color_for_var("scc-ok")))
        notes = [n for n in notify.notifications().items() if "scc" in n.tags]
        self.assertTrue(any(n.description.startswith("commit on") for n in notes))

    def test_commit_without_message_or_files(self):
        self.write("a.txt", "changed\n")
        self.settle()
        dialog = self.controller.commit(base.backend("git"), [self.repo])
        view = dialog.view
        self.assertTrue(wait_for(lambda: view.entries))
        self.assertFalse(view.commit())
        self.assertEqual(self.alerts[-1], controller_module_commit_no_checked())
        view.toggle_all()
        self.answers["yes_no"] = "No"
        self.assertFalse(view.commit())  # no message: asked, declined
        self.answers["yes_no"] = "Yes"
        self.assertTrue(view.commit())
        self.assertTrue(wait_for(lambda: self.git("status", "--porcelain") == ""))

    def test_revert_and_remove(self):
        editor = self.open("a.txt")
        self.write("a.txt", "changed\n")
        self.settle()
        self.run_command("cmd_SCCrevert_File")
        self.assertTrue(wait_for(lambda: self.read("a.txt") == "one\ntwo\n"))
        self.assertTrue(wait_for(lambda: editor.current_text() == "one\ntwo\n"))
        self.selected = []  # nothing chosen: nothing removed
        self.run_command("cmd_SCCremove_File")
        app.processEvents()
        self.assertTrue(os.path.exists(self.path("a.txt")))
        self.selected = None
        self.settle()
        self.run_command("cmd_SCCremove_File")
        self.assertTrue(wait_for(lambda: "D  a.txt" in self.git("status", "--porcelain")))

    def test_history(self):
        self.commit("a.txt", "one\ntwo\nthree\n", "third")
        self.open("a.txt")
        self.settle()
        self.run_command("cmd_SCChistory_File")
        self.assertTrue(wait_for(lambda: self.controller.dialogs))
        dialog = self.controller.dialogs[-1]
        view = dialog.view
        self.assertTrue(wait_for(lambda: view.tree.topLevelItemCount() == 2))
        self.assertEqual(view.tree.topLevelItem(0).text(0), "third")
        shown = []
        self.window.show_diff_window = lambda text, title, *a, **k: shown.append((title, text))
        get_global_prefs().set("diffDisplayStyle", "diffwin")
        self.addCleanup(get_global_prefs().delete, "diffDisplayStyle")
        view.tree.setCurrentItem(view.tree.topLevelItem(0))
        view.diff_selected_revision()
        self.assertTrue(wait_for(lambda: shown or "+three" in view.diff_pane.text()))
        text = shown[0][1] if shown else view.diff_pane.text()
        self.assertIn("+three", text)

    def test_push_dialog(self):
        remote = self.bare_remote()
        self.git("push", "-q", "origin", "main")
        self.commit("a.txt", "pushed\n", "to push")
        self.settle()
        self.run_command("cmd_SCCpush")
        self.assertTrue(wait_for(lambda: self.controller.dialogs))
        dialog = self.controller.dialogs[-1]
        self.assertTrue(wait_for(lambda: dialog.repo.count() > 0 and dialog.branches.count() > 0))
        dialog.repo.setCurrentText(remote)
        for i in range(dialog.branches.count()):
            dialog.branches.item(i).setSelected(dialog.branches.item(i).text() == "main")
        dialog.preview()
        self.assertTrue(wait_for(lambda: "push" in dialog.command_line.text()))
        dialog.on_accept()
        self.assertTrue(wait_for(lambda: "to push" in self.git("log", "--format=%s", "main", cwd=remote)))

    def test_pull_with_rebase(self):
        remote = self.bare_remote()
        self.git("push", "-q", "-u", "origin", "main")
        other = os.path.join(self.tmp, "other")
        self.git("clone", "-q", remote, other, cwd=self.tmp)
        self.write("x.txt", "x\n", root=other)
        self.git("add", "x.txt", cwd=other)
        self.git("commit", "-q", "-m", "theirs", cwd=other)
        self.git("push", "-q", "origin", "main", cwd=other)
        self.commit("mine.txt", "m\n", "mine")
        self.settle()
        self.run_command("cmd_SCCpullRebase")
        self.assertTrue(wait_for(lambda: os.path.exists(self.path("x.txt"))))
        expected = ["mine", "theirs", "second", "first"]
        self.assertTrue(wait_for(lambda: self.git("log", "--format=%s").split() == expected))
        self.assertEqual(self.git("rev-list", "--merges", "HEAD"), "")  # rebased, not merged

    def test_checkout_wizard(self):
        remote = self.bare_remote()
        self.git("push", "-q", "origin", "main")
        target = os.path.join(self.tmp, "clone")
        wizard = self.controller.checkout([self.tmp])
        index = wizard.handler.findText("git")
        self.assertGreaterEqual(index, 0)
        wizard.handler.setCurrentIndex(index)
        wizard.url.setText(remote)
        wizard.location_edit.setText(target)
        wizard.next()
        wizard.next()
        self.assertIn("clone", wizard.command.text())
        wizard.create_project.setChecked(False)
        wizard.accept()
        self.assertTrue(wait_for(lambda: os.path.exists(os.path.join(target, "a.txt"))))

    def test_checkout_needs_one_folder(self):
        self.assertIsNone(self.controller.checkout([self.repo, self.tmp]))
        self.assertEqual(self.alerts, [controller_module.MULTIPLE_CHECKOUT])


@unittest.skipUnless(GIT, "git is not installed")
class DialogDetailTest(WindowBase, unittest.TestCase):
    def history_dialog(self):
        self.commit("a.txt", "one\ntwo\nthree\n", "third")
        self.settle()
        dialog = self.controller.history(base.backend("git"), [self.path("a.txt")], ["?"])
        view = dialog.view
        self.assertTrue(wait_for(lambda: view.tree.topLevelItemCount() == 2))
        return view

    def test_history_diffs_menu_and_filter(self):
        view = self.history_dialog()
        self.write("a.txt", "local\n")
        view.tree.clearSelection()
        view.tree.topLevelItem(0).setSelected(True)
        view.tree.setCurrentItem(view.tree.topLevelItem(0))
        menu = view.build_context_menu()
        self.assertEqual([a.isEnabled() for a in menu.actions()], [True, False, True, True])
        menu.deleteLater()
        view.diff_to_local_version()
        self.assertTrue(wait_for(lambda: "+local" in view.diff_pane.text()))
        view.copy_selected_revision()
        from PySide6.QtGui import QGuiApplication
        self.assertEqual(QGuiApplication.clipboard().text(), view._current().version)
        view.tree.topLevelItem(1).setSelected(True)
        self.assertFalse(view.buttons["selected"].isEnabled())
        self.assertTrue(view.buttons["between"].isEnabled())
        view.do_default_diff()
        self.assertTrue(wait_for(lambda: "+three" in view.diff_pane.text() and "+local" not in
                                 view.diff_pane.text()))
        view.tree.clearSelection()
        view.tree.setCurrentItem(view.tree.topLevelItem(1))
        view.diff_selected_revision()
        from qtedit.scc_ui import history
        self.assertEqual(view.diff_pane.text(), history.NO_PREVIOUS)
        view.filter("third")
        self.assertFalse(view.tree.topLevelItem(0).isHidden())
        self.assertTrue(view.tree.topLevelItem(1).isHidden())
        view.filter("")
        self.assertFalse(view.tree.topLevelItem(1).isHidden())

    def test_history_links(self):
        self.git("remote", "add", "origin", "git@github.com:ko/demo.git")
        self.settle()
        self.controller.web_service(self.repo)
        self.assertTrue(wait_for(lambda: self.controller.web_service(self.repo) is not None))
        view = self.history_dialog()
        self.assertEqual(view.link_template, "https://github.com/ko/demo/commit/%uuid%")
        opened = []
        with mock.patch("qtedit.help_menu.open_url", lambda url, prefs=None: opened.append(url)):
            view.on_click_uuid("abc")
        self.assertEqual(opened, ["https://github.com/ko/demo/commit/abc"])

    def test_history_failure(self):
        backend = base.backend("git")
        with mock.patch.object(backend, "history", side_effect=base.SCCError("no history")):
            dialog = self.controller.history(backend, [self.path("a.txt")], ["?"])
            self.assertTrue(wait_for(lambda: self.alerts))
        self.assertIn("no history", self.alerts[0])
        self.assertTrue(wait_for(lambda: dialog not in self.controller.dialogs or not dialog.isVisible()))

    def test_commit_view_menus(self):
        self.addCleanup(get_global_prefs().delete, "commit_message_history")
        self.write("a.txt", "changed\n")
        self.write("new.txt", "x\n")
        self.settle()
        dialog = self.controller.commit(base.backend("git"), [self.repo])
        view = dialog.view
        self.assertTrue(wait_for(lambda: len(view.entries) == 2))
        files = view._file_items()
        self.assertEqual(len(files), 2)
        view.selection.clearSelection()
        files[0].setSelected(True)
        view.toggle_selected()
        self.assertEqual(len(view.staged_paths()), 1)
        menu = view.build_context_menu()
        self.assertTrue(menu.actions())
        menu.deleteLater()
        get_global_prefs().set("commit_message_history", ["two\nlines"])
        view.load_recent_menu()
        view.recent_menu.actions()[0].trigger()
        self.assertEqual(view.summary.toPlainText(), "two\nlines")
        from qtedit.scc_ui import commit
        self.assertEqual(commit.history_label("x" * 60), "x" * 50 + "...")
        get_global_prefs().set("scc_commit_max_files", 1)
        self.addCleanup(get_global_prefs().delete, "scc_commit_max_files")
        view.sort_list()
        self.assertTrue(view.max_files_reached)
        self.assertFalse(view.max_files_warning.isHidden())

    def test_commit_failure(self):
        self.write("a.txt", "changed\n")
        self.settle()
        backend = base.backend("git")
        dialog = self.controller.commit(backend, [self.repo], message="msg")
        view = dialog.view
        self.assertTrue(wait_for(lambda: view.entries))
        view.toggle_all()
        with mock.patch.object(backend, "commit", side_effect=base.SCCError("hook declined")):
            self.assertTrue(view.commit())
            self.assertTrue(wait_for(lambda: self.alerts))
        self.assertIn("hook declined", self.alerts[-1])
        self.assertTrue(dialog.isVisible())  # stays open to try again

    def test_checkout_options(self):
        from qtedit.scc_ui import checkout
        svn = checkout.SvnOptions()
        svn.top_folder.setChecked(True)
        svn.omit_externals.setChecked(True)
        self.assertEqual(svn.arguments(), "--revision HEAD --non-recursive --ignore-externals")
        cvs = checkout.CvsOptions()
        self.assertFalse(cvs.validate())
        cvs.module.setText("-dmod")
        cvs.revision.setText("v1")
        cvs.date.setText("2020-01-01")
        cvs.export.setChecked(True)
        self.assertTrue(cvs.validate())
        self.assertEqual(cvs.arguments(), "--module mod -r v1 -D 2020-01-01 --export")
        git = checkout.GitOptions()
        git.bare.setChecked(True)
        git.no_checkout.setChecked(True)
        self.assertEqual(git.arguments(), "--no-checkout --bare")
        hg = checkout.HgOptions()
        hg.revision.setText("3")
        hg.no_update.setChecked(True)
        hg.pull.setChecked(True)
        hg.uncompressed.setChecked(True)
        self.assertEqual(hg.arguments(), "--rev 3 --noupdate --pull --uncompressed")
        bzr = checkout.BzrOptions()
        bzr.revision.setText("7")
        bzr.hardlink.setChecked(True)
        self.assertEqual(bzr.arguments(), "--revision 7 --hardlink")
        for widget in (svn, cvs, git, hg, bzr):
            widget.deleteLater()

    def test_checkout_wizard_checks(self):
        wizard = self.controller.checkout()
        self.assertFalse(wizard.validate_page1())
        wizard.url.setText("/srv/x.git")
        wizard.check_can_handle_url()
        wizard.handler.setCurrentIndex(0)  # "-"
        self.assertFalse(wizard.validate_page1())
        wizard.handler.setCurrentIndex(wizard.handler.findData("git"))
        self.assertFalse(wizard.validate_page1())  # no location
        self.assertEqual(len(self.alerts), 3)
        with mock.patch.object(type(wizard), "pick_directory", staticmethod(lambda parent, start: self.tmp)):
            wizard.location_on_browse()
        self.assertEqual(wizard.location_edit.text(), self.tmp)
        self.assertTrue(wizard.validate_page1())
        self.assertIn(self.tmp, get_global_prefs().get(checkout_mru("LOCATION_MRU")) or [])

    def test_checkout_failure_and_project(self):
        target = os.path.join(self.tmp, "clone")
        wizard = self.controller.checkout([self.tmp])
        wizard.handler.setCurrentIndex(wizard.handler.findData("git"))
        wizard.url.setText(os.path.join(self.tmp, "missing.git"))
        wizard.location_edit.setText(target)
        wizard.next()
        wizard.next()
        wizard.accept()
        self.assertTrue(wait_for(lambda: self.alerts))
        self.assertIn("checkout failure", self.alerts[-1])
        self.bare_remote()
        self.git("push", "-q", "origin", "main")
        wizard.back()
        wizard.back()
        wizard.url.setText(os.path.join(self.tmp, "remote.git"))
        wizard.next()
        wizard.next()
        wizard.accept()
        self.assertTrue(wait_for(lambda: wizard.state == "done"))
        project_path = os.path.join(target, "clone.komodoproject")
        with mock.patch.object(controller_module, "ask_project_path", return_value=project_path):
            wizard.accept()
        self.assertTrue(os.path.exists(project_path))
        self.assertEqual(os.path.abspath(self.window._project.path), project_path)


def checkout_mru(name):
    from qtedit.scc_ui import checkout
    return getattr(checkout, name)


@unittest.skipUnless(GIT, "git is not installed")
class ContextTest(WindowBase, unittest.TestCase):
    def test_statusbar_branch(self):
        self.git("branch", "other")
        self.open("a.txt")
        self.settle()
        self.controller.update_context()
        button = self.window.status_bar.scc_button
        self.assertTrue(wait_for(lambda: button.isVisible() and button.text() == "main"))
        menu = QMenu()
        self.controller.fill_branch_menu(menu)
        self.assertTrue(wait_for(lambda: sorted(a.text() for a in menu.actions()) == ["main", "other"]))
        checked = [a.text() for a in menu.actions() if a.isChecked()]
        self.assertEqual(checked, ["main"])
        [a for a in menu.actions() if a.text() == "other"][0].trigger()
        self.assertTrue(wait_for(lambda: self.git("branch", "--show-current").strip() == "other"))
        self.assertTrue(wait_for(lambda: button.text() == "other"))
        menu.deleteLater()
        self.window.new_file("Text")
        self.controller.update_context()
        self.assertFalse(button.isVisible())  # Komodo kept the last branch

    def test_dynamic_button(self):
        from qtedit import scc_ui, toolbar
        scc_ui.ensure_registered()
        spec = [b for b in toolbar.DYNAMIC if b.id == scc_ui.DYNAMIC_BUTTON_ID][0]
        self.write("a.txt", "changed\n")
        self.write("new.txt", "x\n")
        self.settle()
        self.assertTrue(spec.is_enabled(self.window))
        self.controller.update_context()
        # git's count leaves the untracked file out.
        self.assertTrue(wait_for(lambda: spec.state(self.window)[0] == 1))
        items = spec.menuitems(self.window)
        self.assertEqual(items[0]["command"], "cmd_SCCcommit")
        self.assertNotIn("cmd_SCCmergeAbort", [i["command"] for i in items if i])
        outside = os.path.join(self.tmp, "plain")
        os.makedirs(outside)
        self.window._places.set_place(outside)
        self.settle()
        self.assertFalse(spec.is_enabled(self.window))

    def test_version_control_pane(self):
        from qtedit.scc_ui.widget import WIDGET_ID
        self.write("a.txt", "changed\n")
        self.settle()
        self.window.pane_with(WIDGET_ID).show_widget(WIDGET_ID)
        widget = self.window._scc_widget
        widget.reload(force=True)
        self.assertTrue(wait_for(lambda: widget.deck.currentIndex() == 0 and widget.commit.entries))
        self.assertEqual([os.path.basename(p) for p in widget.commit.entries], ["a.txt"])
        widget.tabs.setCurrentIndex(1)
        self.assertTrue(wait_for(lambda: widget.history.tree.topLevelItemCount() == 2))
        common.scc_log().append("hello from the log")
        self.assertIn("hello from the log", widget.log.toPlainText())
        outside = os.path.join(self.tmp, "plain")
        os.makedirs(outside)
        self.window._places.set_place(outside)
        self.settle()
        widget.reload(force=True)
        self.assertEqual(widget.deck.currentIndex(), 1)

    def test_places_and_project_colors(self):
        from qtedit.places import SCC_COLOR_ROLE
        from qtedit.projects import model as project_model
        from qtedit.projects.tree_model import ProjectsTreeModel, build_project_model
        self.write("a.txt", "changed\n")
        self.settle()
        modified = color_for_var("scc-modified")
        self.assertEqual(self.window.scc_color(self.path("a.txt")), modified)
        model = self.window._places.filter_model
        source = model.sourceModel()
        index = model.mapFromSource(source.index(self.path("a.txt")))
        self.assertTrue(wait_for(lambda: index.isValid() or
                                 model.mapFromSource(source.index(self.path("a.txt"))).isValid()))
        index = model.mapFromSource(source.index(self.path("a.txt")))
        self.assertEqual(index.data(SCC_COLOR_ROLE), modified)
        folder = model.mapFromSource(source.index(self.path("sub")))
        self.assertIsNone(folder.data(SCC_COLOR_ROLE))
        project = project_model.create_project(self.path("p.komodoproject"), "p")
        project_model.add_file(project, self.path("a.txt"))
        contents = build_project_model(project, self.window.scc_color)
        self.assertIsInstance(contents, ProjectsTreeModel)
        self.assertEqual(contents.data(contents.index(0, 0), SCC_COLOR_ROLE), modified)
        plain = build_project_model(project)
        self.assertIsNone(plain.data(plain.index(0, 0), SCC_COLOR_ROLE))

    def test_open_files_color(self):
        self.open("a.txt")
        self.write("a.txt", "changed\n")
        self.settle()
        delegate = self.window._open_files._delegate
        self.assertEqual(delegate.color(self.path("a.txt")), color_for_var("scc-modified"))
        with mock.patch.object(self.window._open_files, "repaint_rows") as repaint:
            self.window.scc_status_changed([os.path.normcase(self.repo)])
        self.assertTrue(repaint.called)

    def test_project_menu(self):
        from qtedit.projects import model as project_model
        project = project_model.create_project(self.path("p.komodoproject"), "p")
        project_model.add_file(project, self.path("a.txt"))
        project_model.save_project(project)
        self.assertTrue(self.window.open_project_path(project.path, skip_recent_open=True))
        self.write("a.txt", "changed\n")
        self.settle()
        node = self.window._project.files[0]
        menu = QMenu()
        self.window._fill_project_context_menu(menu, None, node)
        sub = menu.findChild(QMenu, "placesContextMenu_sccMenu")
        actions = {a.objectName(): a for a in sub.actions() if a.objectName()}
        self.assertTrue(actions["placesContextMenu_sccButtonCommit"].isEnabled())
        self.assertTrue(actions["placesContextMenu_sccButtonDiff"].isEnabled())
        menu.deleteLater()

    def test_outside_changes_follow(self):
        self.write("new.txt", "x\n")
        self.settle()
        path = self.path("new.txt")
        self.assertIsNone(self.window.scc_color(path))
        self.assertEqual(self.window._repo_watcher.root, self.repo)
        self.git("add", "new.txt")  # outside qtedit
        self.window._repo_watcher.check()
        self.assertTrue(wait_for(lambda: self.window.scc_color(path) == color_for_var("scc-new")))

    def test_refresh_status(self):
        self.settle()
        self.write("a.txt", "changed\n")
        self.window._refresh_status()
        self.assertTrue(service().wait())
        self.assertEqual(self.window.scc_color(self.path("a.txt")), color_for_var("scc-modified"))


@unittest.skipUnless(GIT, "git is not installed")
class SaveAndStartupTest(WindowBase, unittest.TestCase):
    def p4_info(self, action=""):
        return base.base_scc_info(sccType="p4", sccDirType="p4", sccAction=action, sccOk=1)

    def test_edit_on_save(self):
        editor = self.open("a.txt")
        editor.insertText(0, "x")
        backend = mock.Mock()
        backend.name = "p4"
        backend.executable = "p4"
        with mock.patch.object(service(), "info", return_value=self.p4_info()), \
                mock.patch.object(base, "backend", return_value=backend):
            self.answers["yes_no_cancel"] = "Cancel"
            self.assertFalse(self.window._save_editor(editor))
            self.answers["yes_no_cancel"] = "Yes"
            self.assertTrue(self.window._save_editor(editor))
            backend.edit.assert_called_once_with([self.path("a.txt")])
            backend.edit.side_effect = base.SCCError("no such file")
            editor.insertText(0, "y")
            self.answers["custom_buttons"] = "Cancel"
            self.assertFalse(self.window._save_editor(editor))
            self.answers["custom_buttons"] = "Force Save"
            self.assertTrue(self.window._save_editor(editor))
        self.assertTrue(self.read("a.txt").startswith("yx"))
        # Opened for edit already: no question.
        with mock.patch.object(service(), "info", return_value=self.p4_info("edit")):
            editor.insertText(0, "z")
            self.answers["yes_no_cancel"] = "Cancel"
            self.assertTrue(self.window._save_editor(editor))

    def test_git_file_saves_without_asking(self):
        editor = self.open("a.txt")
        self.settle()
        editor.insertText(0, "x")
        self.answers["yes_no_cancel"] = "Cancel"
        self.assertTrue(self.window._save_editor(editor))

    def test_ssh_warning(self):
        prefs = get_global_prefs()
        self.addCleanup(prefs.delete, "svnEnabled")
        prefs.set("svnEnabled", True)
        self.answers["custom_buttons"] = "Keep Enabled"
        self.controller.warn_ssh_configuration({"SVN_SSH": "ssh -q"})
        self.assertTrue(prefs.get("svnEnabled"))
        self.answers["custom_buttons"] = "Disable"
        self.controller.warn_ssh_configuration({"SVN_SSH": "ssh -q"})
        self.assertFalse(prefs.get("svnEnabled"))
        dialogs.custom_buttons.reset_mock()
        self.controller.warn_ssh_configuration({})
        self.assertFalse(dialogs.custom_buttons.called)

    def test_web_service(self):
        self.git("remote", "add", "origin", "git@github.com:ko/demo.git")
        editor = self.open("sub/b.txt")
        self.settle()
        self.assertIsNone(self.controller.web_service_current_file())  # asked for now
        self.assertTrue(wait_for(lambda: self.controller.web_service_current_file() is not None))
        self.assertTrue(self.commands["cmd_SCC_openWebService_File"].enabled())
        opened = []
        with mock.patch("qtedit.help_menu.open_url", lambda url, prefs=None: opened.append(url)):
            editor.gotoLine(0)
            self.commands["cmd_SCC_openWebService_File"].run()
        self.assertEqual(opened, ["https://github.com/ko/demo/blob/main/sub/b.txt#L1"])


def controller_module_commit_no_checked():
    from qtedit.scc_ui import commit
    return commit.NO_CHECKED


if __name__ == "__main__":
    unittest.main()

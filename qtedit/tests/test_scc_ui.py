"""scc_ui without a window: the web service links, the Places menu's
enable logic, the menus, the status colors, the status service against
real git repositories, the worker tasks, the log and the messages."""
import os
import unittest
from unittest import mock

from test_scc_ui_support import GIT, GitScratch, app, wait_for

from qtedit import keybindings, notify
from qtedit.scc_backends import base
from qtedit.scc_ui import common, controller, service as service_module
from qtedit.scc_ui.service import color_var, run_async, scc_type, service


class FakeBackend:
    def __init__(self, name="git", supported=("add", "update", "remove", "pull", "pullRebase", "push",
                                              "checkout", "clone")):
        self.name = name
        self.supported = set(supported)

    def get_value(self, key, value=""):
        if key == "supports_command":
            return "Yes" if value in self.supported else ""
        return ""


class WebServiceTest(unittest.TestCase):
    def test_github_remotes(self):
        for remote in ("git@github.com:ko/komodo.git", "https://github.com/ko/komodo.git",
                       "https://user@github.com/ko/komodo", "ssh://git@github.com/ko/komodo.git"):
            info = controller.web_service_from(remote, "dev")
            self.assertEqual(info["name"], "GitHub", remote)
            self.assertEqual(info["commitTemplate"], "https://github.com/ko/komodo/commit/%uuid%", remote)
            self.assertEqual(info["fileTemplate"], "https://github.com/ko/komodo/blob/dev/%path%#L%line%")

    def test_bitbucket(self):
        info = controller.web_service_from("git@bitbucket.org:ko/komodo.git", "")
        self.assertEqual(info["name"], "BitBucket")
        self.assertTrue(info["commitTemplate"].startswith("https://bitbucket.org/ko/komodo/commits/"))
        self.assertIn("/src/master/%path%", info["fileTemplate"])

    def test_other_hosts(self):
        self.assertIsNone(controller.web_service_from("/srv/repo.git", "main"))
        self.assertIsNone(controller.web_service_from("https://gitlab.com/a/b.git", "main"))
        self.assertIsNone(controller.web_service_from("", "main"))

    def test_url(self):
        info = controller.web_service_from("git@github.com:ko/komodo.git", "main")
        url = controller.web_service_url(info, "/r", "/r/src/a b.py", 12)
        self.assertEqual(url, "https://github.com/ko/komodo/blob/main/src/a b.py#L12")
        info = controller.web_service_from("git@bitbucket.org:ko/komodo.git", "main")
        url = controller.web_service_url(info, "/r", "/r/x.py", 3)
        self.assertTrue(url.endswith("x.py?fileviewer=file-view-default#x.py-3"))


class PlacesStatusTest(unittest.TestCase):
    def info(self, **fields):
        return base.base_scc_info(**fields)

    def test_unknown_file(self):
        status = controller.places_status(self.info(sccDirType="git"), FakeBackend(), False)
        self.assertTrue(status["add"])
        self.assertFalse(status["commit"])
        self.assertFalse(status["history"])

    def test_modified_file(self):
        backend = FakeBackend()
        status = controller.places_status(self.info(sccType="git", sccAction="edit", sccOk=1), backend, False)
        self.assertEqual((status["add"], status["diff"], status["revert"], status["commit"], status["remove"]),
                         (False, True, True, True, False))
        clean = controller.places_status(self.info(sccType="git", sccOk=1), backend, False)
        self.assertEqual((clean["diff"], clean["commit"], clean["remove"], clean["history"]),
                         (False, False, True, True))

    def test_folder(self):
        backend = FakeBackend()
        status = controller.places_status(self.info(sccType="git", sccDirType="git"), backend, True)
        self.assertTrue(status["push"] and status["pull"] and status["commit"])
        self.assertFalse(status["add"])  # git keeps no folders
        self.assertFalse(status["clone"])
        svn = controller.places_status(self.info(sccType="svn"), FakeBackend("svn"), True)
        self.assertFalse(svn["add"])  # under svn already

    def test_checkout_outside_a_checkout(self):
        with mock.patch.object(controller, "active_backends", return_value=[FakeBackend()]):
            status = controller.places_status(None, None, True)
        self.assertTrue(status["checkout"])
        self.assertTrue(status["clone"])

    def test_excluded(self):
        self.assertEqual(controller.places_status(self.info(sccType="git", sccExclude=1), FakeBackend(), False), {})


class MenuTest(unittest.TestCase):
    def test_insert_menu(self):
        nodes = [{"id": "menu_file", "children": [{"id": "a"}, {"id": controller.FILE_MENU_ANCHOR}, {"id": "b"}]},
                 {"id": "menu_edit", "children": []}]
        result = controller.insert_menu(nodes)
        self.assertEqual([c.get("id") for c in result[0]["children"]],
                         ["a", controller.FILE_MENU_ANCHOR, controller.MENU_ID, "b"])
        self.assertEqual(len(nodes[0]["children"]), 3)  # a copy

    def test_file_menu(self):
        commands = [c.get("command") for c in controller.FILE_MENU["children"] if c.get("command")]
        self.assertEqual(commands[:8], ["cmd_SCCcommit", "cmd_SCCpush", "cmd_SCCpull", "cmd_SCCpullRebase",
                                        "cmd_SCCupdate", "cmd_SCCdiff", "cmd_SCCrevert", "cmd_SCChistory"])
        for extra in ("cmd_SCCblame", "cmd_SCCbranches", "cmd_SCCresolveConflicts", "cmd_SCCmergeAbort"):
            self.assertIn(extra, commands)
        self.assertGreater(commands.index("cmd_SCCblame"), commands.index("cmd_SCCcheckout"))

    def test_hide_disabled(self):
        from PySide6.QtWidgets import QMenu
        menu = QMenu()
        a = menu.addAction("a")
        first = menu.addSeparator()
        b = menu.addAction("b")
        b.setEnabled(False)
        second = menu.addSeparator()
        c = menu.addAction("c")
        c.setEnabled(False)
        controller.hide_disabled(menu)
        self.assertTrue(a.isVisible())
        self.assertFalse(b.isVisible())
        self.assertFalse(c.isVisible())
        self.assertTrue(first.isVisible() != second.isVisible() or not (first.isVisible() and second.isVisible()))
        self.assertFalse(second.isVisible())  # nothing after it
        menu.deleteLater()

    def test_descriptions_registered(self):
        from qtedit import scc_ui
        scc_ui.ensure_registered()
        self.assertEqual(keybindings._addon_descriptions["cmd_SCCcommit"], controller.DESCRIPTIONS["cmd_SCCcommit"])

    def test_under(self):
        self.assertTrue(controller.under("/a/b/c", "/a/b"))
        self.assertTrue(controller.under("/a/b", "/a/b/"))
        self.assertFalse(controller.under("/a/bc", "/a/b"))


class ColorTest(unittest.TestCase):
    def test_color_var(self):
        info = base.base_scc_info
        self.assertIsNone(color_var(None))
        self.assertIsNone(color_var(info(sccDirType="git")))
        self.assertEqual(color_var(info(sccType="git", sccAction="edit", sccConflict=1)), "scc-conflict")
        self.assertEqual(color_var(info(sccType="git", sccAction="edit")), "scc-modified")
        self.assertEqual(color_var(info(sccType="git", sccAction="delete")), "scc-deleted")
        self.assertEqual(color_var(info(sccType="git", sccAction="add")), "scc-new")
        self.assertEqual(color_var(info(sccType="git", sccNeedSync=1)), "scc-sync")
        self.assertEqual(color_var(info(sccType="git", sccOk=1)), "scc-ok")
        self.assertIsNone(color_var(info(sccType="git", sccAction="edit", sccExclude=1)))

    def test_scheme_colors(self):
        color = service_module.color_for_var("scc-modified")
        self.assertTrue(color is None or color.isValid())
        self.assertIsNone(service_module.color_for_var(None))

    def test_scc_type(self):
        self.assertEqual(scc_type(base.base_scc_info(sccDirType="hg")), "hg")
        self.assertEqual(scc_type(base.base_scc_info(sccType="git", sccDirType="hg")), "git")
        self.assertEqual(scc_type(None), "")


@unittest.skipUnless(GIT, "git is not installed")
class ServiceTest(GitScratch, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.commit("a.txt", "a\n", "first")
        self.commit("sub/b.txt", "b\n", "second")
        self.service = service()

    def test_status_of_a_directory(self):
        self.write("a.txt", "changed\n")
        self.write("new.txt", "new\n")
        changed = []
        self.service.changed.connect(changed.append)
        self.addCleanup(self.service.changed.disconnect, changed.append)
        self.assertIsNone(self.service.info(self.path("a.txt")))  # asked for now
        self.assertTrue(self.service.wait())
        self.assertTrue(any(os.path.normcase(self.repo) in batch for batch in changed))
        self.assertEqual(self.service.info(self.path("a.txt"))["sccAction"], "edit")
        self.assertEqual(scc_type(self.service.info(self.path("new.txt"))), "git")  # sccDirType
        self.assertEqual(self.service.info(self.path("new.txt"))["sccType"], "")
        self.assertEqual(self.service.backend_for(self.path("a.txt")).name, "git")
        self.assertEqual(self.service.root_for(self.path("a.txt")), self.repo)
        self.assertEqual(color_var(self.service.info(self.path("a.txt"))), "scc-modified")
        self.assertIsNone(color_var(self.service.info(self.path("new.txt"))))
        self.assertTrue(self.service.known(self.path("a.txt")))
        self.assertFalse(self.service.known(self.path("sub/b.txt")))

    def test_untracked_folder_is_not_controlled(self):
        self.write("loose/c.txt", "c\n")
        self.check(self.repo, self.path("loose"))
        self.assertEqual(self.service.info(self.path("loose"))["sccType"], "")
        self.assertEqual(self.service.info(self.path("sub"))["sccType"], "")  # its own check is asked for
        self.assertTrue(self.service.wait())
        self.assertEqual(self.service.info(self.path("sub"))["sccType"], "git")

    def test_outside_a_checkout(self):
        outside = os.path.join(self.tmp, "plain")
        os.makedirs(outside)
        self.check(outside)
        self.assertIsNone(self.service.info(outside))
        self.assertIsNone(self.service.backend_for(os.path.join(outside, "x.txt")))
        self.assertIsNone(self.service.root_for(outside))

    def test_refresh_below_and_invalidate(self):
        self.check(self.repo, self.path("sub"))
        self.write("sub/b.txt", "changed\n")
        self.assertEqual(self.service.info(self.path("sub/b.txt"))["sccAction"], "")
        self.service.refresh_below(self.repo)
        self.assertTrue(self.service.wait())
        self.assertEqual(self.service.info(self.path("sub/b.txt"))["sccAction"], "edit")
        self.service.invalidate()
        self.assertTrue(self.service.wait())
        self.assertEqual(self.service.info(self.path("sub/b.txt"), request=False)["sccAction"], "edit")

    def test_disabled_system(self):
        from qtedit.prefs import get_global_prefs
        get_global_prefs().set("gitEnabled", False)
        self.check(self.repo)
        self.assertIsNone(self.service.info(self.path("a.txt"), request=False))
        get_global_prefs().set("gitEnabled", True)

    def test_background_and_activation_checks(self):
        self.check(self.repo)
        record = self.service._dirs[os.path.normcase(self.repo)]
        record.time -= 16 * 60
        with mock.patch.object(self.service, "request") as request:
            self.service.background_check()
        request.assert_any_call(os.path.normcase(self.repo))
        record.time += 16 * 60
        with mock.patch.object(self.service, "request") as request:
            self.service.background_check()
            self.assertFalse(request.called)  # not due yet
            self.service.activation_check()
        request.assert_any_call(os.path.normcase(self.repo))
        from qtedit.prefs import get_global_prefs
        get_global_prefs().set("gitBackgroundCheck", False)
        self.addCleanup(get_global_prefs().delete, "gitBackgroundCheck")
        with mock.patch.object(self.service, "request") as request:
            self.service.activation_check()
            self.assertFalse(request.called)

    def test_git_diff_with_a_revision(self):
        """The history's "Diff with local copy": the work tree against
        the revision (the backend used to compare it with HEAD)."""
        first = self.git("rev-parse", "HEAD~1").strip()
        self.write("a.txt", "local\n")
        backend = base.backend("git")
        diff = backend.diff([self.path("a.txt")], backend.get_value("cmdline_arg_for_diff_revision", first))
        self.assertIn("+local", diff)
        self.assertIn("+local", backend.diff([self.path("a.txt")]))

    def test_cached_info_asks_for_the_parent(self):
        with mock.patch.object(self.service, "request") as request:
            self.assertIsNone(self.service.cached_info(self.path("sub/b.txt")))
        request.assert_called_once_with(self.path("sub"))


class TaskTest(unittest.TestCase):
    def test_result_output_and_error(self):
        results = []
        chunks = []

        def work(output):
            output("one\n")
            return 42
        task = run_async(work, lambda r, e: results.append((r, e)), on_output=chunks.append)
        self.assertTrue(wait_for(lambda: results))
        self.assertEqual(results, [(42, None)])
        self.assertEqual(chunks, ["one\n"])
        self.assertFalse(task.running)

        def fail(_output):
            raise base.SCCError("broken", stderr="fatal: nope")
        run_async(fail, lambda r, e: results.append((r, e)))
        self.assertTrue(wait_for(lambda: len(results) == 2))
        self.assertIsNone(results[1][0])
        self.assertIn("nope", service_module.error_text(results[1][1]))

    def test_stop_aborts_the_backend(self):
        import threading
        release = threading.Event()
        backend = mock.Mock()
        backend.abort.side_effect = lambda: release.set()
        results = []
        task = run_async(lambda _o: release.wait(5), lambda r, e: results.append((r, e)), backend)
        task.stop()
        self.assertTrue(backend.abort.called)
        self.assertTrue(wait_for(lambda: not task.running))


class CommonTest(unittest.TestCase):
    def test_log_and_messages(self):
        log = common.scc_log()
        appended = []
        log.appended.connect(appended.append)
        self.addCleanup(log.appended.disconnect, appended.append)
        item = common.add_message("git", notify.P_INFO, "commit on x.", "git commit\n    /x\n")
        self.assertTrue(log.text.endswith("-" * 67 + "\ngit commit\n    /x"))
        self.assertTrue(appended)
        self.assertEqual((item.summary, item.description), ("git", "commit on x."))
        self.assertIn("scc", item.tags)

    def test_report(self):
        backend = mock.Mock()
        backend.name = "git"
        backend.executable = "/usr/bin/git"
        item = common.report(None, backend, "commit", ["/r/a.txt", "/r/b.txt"], "done", common.SUCCESS)
        self.assertEqual(item.description, "commit on /r/a.txt, ... (2 files/directories).")
        self.assertIn("/usr/bin/git commit", item.details)
        failed = common.report(None, backend, "push", ["/r"], "rejected", common.FAILURE)
        self.assertEqual(failed.description, "push failure on /r.")
        self.assertEqual(failed.severity, notify.P_ERROR)


class PrefsTest(unittest.TestCase):
    def setUp(self):
        from qtedit import scc_ui
        from qtedit.prefs import PrefSet
        from qtedit.prefs_dialog import PreferencesDialog
        scc_ui.ensure_registered()
        self.prefs = PrefSet()
        self.dialog = PreferencesDialog(prefs=self.prefs)
        self.addCleanup(self.dialog.deleteLater)

    def test_pages_registered(self):
        from qtedit import prefs_panels
        from qtedit.scc_ui import prefs_ui
        self.assertIn(prefs_ui.PANEL_URL, prefs_panels.REGISTERED_URLS)
        self.assertIsNotNone(self.dialog.item_for("sccItem"))
        for name, label, url, *_rest in prefs_ui.SYSTEMS:
            self.assertIn(url, prefs_panels.REGISTERED_URLS, name)
        main = self.dialog.panel(prefs_ui.PANEL_URL)
        self.assertIn("diffDisplayStyle", main.elements)

    def test_git_page(self):
        from qtedit.scc_ui import prefs_ui
        url = [s[2] for s in prefs_ui.SYSTEMS if s[0] == "git"][0]
        panel = self.dialog.panel(url)
        combo = panel.elements["gitExecutable"]
        self.assertEqual(combo.itemText(0), "Find on Path")
        if GIT:
            self.assertGreater(combo.count(), 1)  # git on PATH
        enabled = panel.elements["gitEnabled"]
        self.assertTrue(enabled.isChecked())
        self.assertTrue(panel.elements["git_browse"].isEnabled())
        enabled.setChecked(False)
        self.assertFalse(panel.elements["gitBackgroundCheck"].isEnabled())
        with mock.patch.object(service(), "invalidate") as invalidate:
            self.dialog.accept()
        self.assertFalse(self.prefs.get("gitEnabled"))
        self.assertTrue(invalidate.called)

    def test_not_functional(self):
        from qtedit.scc_ui import prefs_ui
        self.prefs.set("bzrExecutable", "/nonexistent/bzr")
        url = [s[2] for s in prefs_ui.SYSTEMS if s[0] == "bzr"][0]
        panel = self.dialog.panel(url)
        text = panel.elements["bzrNotFunctional"].text()
        self.assertIn("Bzr integration has been disabled in Komodo because", text)  # pref-scc-bzr.js

    def test_perforce_page(self):
        from qtedit.scc_ui import prefs_ui
        url = [s[2] for s in prefs_ui.SYSTEMS if s[0] == "p4"][0]
        panel = self.dialog.panel(url)
        self.assertIn("p4_diff_type", panel.elements)
        self.assertIn("p4_edit_on_save", panel.elements)
        self.assertIn("p4Recursive", panel.elements)
        self.assertNotIn("p4DiffOptions_textbox", panel.elements)


if __name__ == "__main__":
    unittest.main()

# Keep the application object referenced.
_ = app

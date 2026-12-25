import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from qtedit import prefs_panels, remote_ui, remotefiles  # noqa: E402
from qtedit.remotefiles import ServerInfo  # noqa: E402
from tests.test_remotefiles import FakeUI, _Isolated  # noqa: E402

try:
    from tests import remote_servers
except ImportError:  # pragma: no cover
    remote_servers = None

_app = QApplication.instance() or QApplication([])

SERVERS_PANEL = "chrome://komodo/content/pref/pref-servers.xul"


class FilterTestCase(unittest.TestCase):
    def test_filter_regex(self):
        regex = remote_ui.filter_regex("*.py; *.pyw")
        self.assertTrue(regex.search("a.PY"))
        self.assertFalse(regex.search("a.txt"))
        self.assertTrue(remote_ui.filter_regex("*.*").search("Makefile"))


class ServersPanelTestCase(_Isolated):
    def panel(self):
        panel = prefs_panels.Panel(SERVERS_PANEL)
        self.addCleanup(panel.deleteLater)
        panel.elements["remotefiles_defaultConnectionTimeout"].setText("30")  # as loaded
        return panel, panel._script

    def test_add_update_delete(self):
        panel, script = self.panel()
        e = panel.elements
        self.assertEqual(e["password"].echoMode(), e["password"].EchoMode.Password)
        self.assertFalse(e["buttonAdd"].isEnabled())
        e["server_types"].setCurrentIndex(e["server_types"].findText("SFTP"))
        e["alias"].setText("web")
        e["hostname"].setText(" web.example.org ")
        e["username"].setText("deploy")
        e["password"].setText("pw")
        e["path"].setText("/srv")
        script.check_add_button()
        self.assertTrue(e["buttonAdd"].isEnabled())
        self.assertFalse(script._passive_box.isVisibleTo(panel))
        self.assertTrue(script._key_box.isVisibleTo(panel))
        self.assertTrue(script.on_add())
        self.assertEqual(e["buttonAdd"].text(), "Update")
        self.assertEqual([s.alias for s in script.servers], ["web"])
        self.assertEqual(script.servers[0].hostname, "web.example.org")
        self.assertEqual(script.servers[0].protocol, "SFTP")
        self.assertTrue(script.ok())
        saved = remotefiles.load_servers()
        self.assertEqual((saved[0].alias, remotefiles.server_password(saved[0]), saved[0].path),
                         ("web", "pw", "/srv"))

        # Update keeps the entry's id.
        guid = saved[0].guid
        panel2, script2 = self.panel()
        self.assertEqual(panel2.elements["alias"].text(), "web")
        panel2.elements["port"].setText("2222")
        self.assertTrue(script2.on_add())
        self.assertTrue(script2.ok())
        saved = remotefiles.load_servers()
        self.assertEqual((saved[0].port, saved[0].guid), (2222, guid))

        script2.on_delete()
        self.assertEqual(script2.servers, [])
        self.assertEqual(panel2.elements["alias"].text(), "")
        self.assertTrue(script2.ok())
        self.assertEqual(remotefiles.load_servers(), [])

    def test_unique_alias_and_required_fields(self):
        remotefiles.save_servers([ServerInfo(protocol="FTP", alias="a", hostname="h", username="u")])
        panel, script = self.panel()
        e = panel.elements
        script.on_clear()
        e["alias"].setText("a")
        e["hostname"].setText("h2")
        warnings = []
        original = QMessageBox.warning
        QMessageBox.warning = staticmethod(lambda *a, **k: warnings.append(a[2]))
        try:
            self.assertFalse(script.on_add())  # no user name
            e["username"].setText("u")
            self.assertFalse(script.on_add())  # alias taken
        finally:
            QMessageBox.warning = original
        self.assertIn("required fields", warnings[0])
        self.assertIn("must be unique", warnings[1])

    def test_anonymous(self):
        panel, script = self.panel()
        panel.elements["anonymousCheckbox"].setChecked(True)
        self.assertEqual(panel.elements["username"].text(), "anonymous")
        self.assertEqual(panel.elements["password"].text(), "user@anon.org")

    def test_ftp_shows_passive_mode(self):
        panel, script = self.panel()
        types = panel.elements["server_types"]
        types.setCurrentIndex(types.findText("FTP"))
        self.assertTrue(script._passive_box.isVisibleTo(panel))
        self.assertFalse(script._key_box.isVisibleTo(panel))


@unittest.skipIf(remote_servers is None, "paramiko is not installed")
@unittest.skipIf(sys.platform.startswith("win"), "the stand-in server serves a local directory under its local path")
class RemoteFileDialogTestCase(_Isolated):
    def setUp(self):
        super().setUp()
        self.server = remote_servers.SSHServer(self.home)
        self.service = remotefiles.RemoteService(ui=FakeUI(),
                                                 servers_file=os.path.join(self.config, "servers.json"))
        self.service.save_servers([ServerInfo(
            protocol="SFTP", alias="test", hostname="127.0.0.1", port=self.server.port,
            username=remote_servers.USER, password=remote_servers.PASSWORD, path=self.home)])
        self.write("a.txt", "a")
        self.write("b.py", "b")
        self.write("sub/c.txt", "c")

    def tearDown(self):
        self.service.clear_cache()
        self.server.stop()
        super().tearDown()

    def dialog(self, mode, uri="sftp://test" , name=""):
        dialog = remote_ui.RemoteFileDialog(self.service, mode, default_uri="", default_name=name,
                                            filters=[("All Files", "*.*"), ("Python", "*.py")])
        self.addCleanup(dialog.deleteLater)
        dialog._start(uri)
        return dialog

    def names(self, dialog):
        return [dialog.tree.topLevelItem(i).text(0) for i in range(dialog.tree.topLevelItemCount())]

    def select(self, dialog, name):
        for i in range(dialog.tree.topLevelItemCount()):
            item = dialog.tree.topLevelItem(i)
            if item.text(0) == name:
                dialog.tree.setCurrentItem(item)
                item.setSelected(True)
                return item
        raise AssertionError(name)

    def test_open_lists_server_path(self):
        dialog = self.dialog(remote_ui.MODE_OPEN)
        self.assertEqual(dialog.current_dir, self.home)
        self.assertEqual(dialog.server_combo.currentText(), "test")
        # Folders first, then files by name.
        self.assertEqual(self.names(dialog), ["sub", "a.txt", "b.py"])
        dialog.filter_combo.setCurrentIndex(1)
        self.assertEqual(self.names(dialog), ["sub", "b.py"])
        dialog.filter_combo.setCurrentIndex(0)

        self.select(dialog, "a.txt")
        self.assertEqual(dialog.text_input.text(), "a.txt")
        self.assertTrue(dialog.ok_button.isEnabled())
        dialog.do_ok()
        self.assertEqual(dialog.selected_uris, [f"sftp://test{self.home}/a.txt"])

    def test_open_navigates(self):
        dialog = self.dialog(remote_ui.MODE_OPEN)
        self.select(dialog, "sub")
        self.assertEqual(dialog.ok_button.text(), "Open")
        dialog.open_selected()
        self.assertEqual(dialog.current_dir, self.home + "/sub")
        self.assertEqual(self.names(dialog), ["c.txt"])
        self.assertEqual(dialog.look_in.itemText(0), self.home + "/sub")
        dialog.go_up()
        self.assertEqual(dialog.current_dir, self.home)
        dialog.go_last()
        self.assertEqual(dialog.current_dir, self.home + "/sub")

    def test_open_typed_names(self):
        dialog = self.dialog(remote_ui.MODE_OPEN)
        dialog.text_input.setText("a.txt; sub/c.txt")
        dialog.text_input_ok()
        self.assertEqual(dialog.selected_uris, [f"sftp://test{self.home}/a.txt",
                                                f"sftp://test{self.home}/sub/c.txt"])

    def test_start_at_file_goes_to_its_folder(self):
        dialog = self.dialog(remote_ui.MODE_SAVE, f"sftp://test{self.home}/sub/c.txt")
        self.assertEqual(dialog.current_dir, self.home + "/sub")
        self.assertEqual(dialog.text_input.text(), "c.txt")

    def test_save_new_file(self):
        dialog = self.dialog(remote_ui.MODE_SAVE)
        dialog.text_input.setText("new.txt")
        dialog.do_ok()
        self.assertEqual(dialog.selected_uris, [f"sftp://test{self.home}/new.txt"])

    def test_save_existing_asks(self):
        dialog = self.dialog(remote_ui.MODE_SAVE)
        dialog.text_input.setText("a.txt")
        asked = []
        original = QMessageBox.question
        QMessageBox.question = staticmethod(
            lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.Cancel)
        try:
            dialog.do_ok()
        finally:
            QMessageBox.question = original
        self.assertIn("already exists", asked[0])
        self.assertEqual(dialog.selected_uris, [])

    def test_folder_mode(self):
        dialog = self.dialog(remote_ui.MODE_FOLDER)
        self.assertEqual(self.names(dialog), ["sub"])
        self.assertTrue(dialog.ok_button.isEnabled())
        self.assertEqual(dialog.ok_button.text(), "Select")
        dialog.do_ok()
        self.assertEqual(dialog.selected_uris, [f"sftp://test{self.home}"])

    def test_typed_uri(self):
        dialog = self.dialog(remote_ui.MODE_OPEN)
        uri = (f"sftp://{remote_servers.USER}:{remote_servers.PASSWORD}@127.0.0.1:"
               f"{self.server.port}{self.home}/sub")
        dialog.on_server_changed(uri)
        self.assertEqual(dialog.current_dir, self.home + "/sub")
        self.select(dialog, "c.txt")
        dialog.do_ok()
        self.assertEqual(dialog.selected_uris,
                         [f"sftp://{remote_servers.USER}@127.0.0.1:{self.server.port}{self.home}/sub/c.txt"])

    def test_mkdir_and_rename(self):
        dialog = self.dialog(remote_ui.MODE_OPEN)
        original = remote_ui.prompt_dialog
        remote_ui.prompt_dialog = lambda *a, **k: "made"
        try:
            dialog.do_mkdir()
            self.assertTrue(os.path.isdir(os.path.join(self.home, "made")))
            self.assertIn("made", self.names(dialog))
            self.select(dialog, "a.txt")
            remote_ui.prompt_dialog = lambda *a, **k: "renamed.txt"
            dialog.do_rename()
        finally:
            remote_ui.prompt_dialog = original
        self.assertTrue(os.path.exists(os.path.join(self.home, "renamed.txt")))
        self.assertIn("renamed.txt", self.names(dialog))


@unittest.skipIf(remote_servers is None, "paramiko is not installed")
@unittest.skipIf(sys.platform.startswith("win"), "the stand-in server serves a local directory under its local path")
class RemoteDiskCheckTestCase(_Isolated):
    """checkNetworkDiskFile in a window: the server is asked in the
    background, by its own connection."""

    def setUp(self):
        super().setUp()
        from qtedit.main_window import MainWindow
        from qtedit.prefs import get_global_prefs
        self.server = remote_servers.SSHServer(self.home)
        self.service = remotefiles.RemoteService(ui=FakeUI(),
                                                 servers_file=os.path.join(self.config, "servers.json"))
        self.service.save_servers([ServerInfo(
            protocol="SFTP", alias="test", hostname="127.0.0.1", port=self.server.port,
            username=remote_servers.USER, password=remote_servers.PASSWORD, path=self.home)])
        self._saved_service = remotefiles._service
        remotefiles._service = self.service
        prefs = get_global_prefs()
        prefs.set("checkNetworkDiskFile", True)
        self.addCleanup(prefs.delete, "checkNetworkDiskFile")
        self.write("a.txt", "one\n")
        # The window's remote_ui.install_ui keeps a FakeUI then.
        from unittest import mock
        patcher = mock.patch.object(remote_ui, "QtRemoteUI", FakeUI)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.window = MainWindow(restore=False)
        self.uri = f"sftp://test{self.home}/a.txt"

    def tearDown(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        stats = self.window._remote_stats
        if stats._service is not None:
            stats._service.clear_cache()
        self.service.clear_cache()
        remotefiles._service = self._saved_service
        self.server.stop()
        super().tearDown()

    def wait(self, stats):
        import time
        # Generous: the full suite can load the machine heavily.
        deadline = time.monotonic() + 90
        while stats.is_running() and time.monotonic() < deadline:
            _app.processEvents()
            time.sleep(0.01)
        self.assertFalse(stats.is_running())

    def test_changed_on_the_server(self):
        from qtedit import disk_check
        self.window.open_file(self.uri)
        editor = self.window._editor()
        self.assertEqual(editor.filepath, self.uri)
        self.assertIsNotNone(editor.disk_md5)
        stats = self.window._remote_stats
        self.window._background_file_check()
        self.wait(stats)
        self.assertFalse(stats.differs([editor]))
        self.write("a.txt", "one\ntwo\n")
        self.window._background_file_check()
        self.wait(stats)
        self.assertTrue(stats.differs([editor]))
        self.assertIsNot(stats._service, self.service)  # its own connections
        self.assertEqual(disk_check.classify([editor], True, stats), ([editor], [], []))

    def test_restore_with_the_server_down(self):
        self.write("b.txt", "b\n")
        self.server.stop()
        tries = []
        connect = self.service.connect
        self.service.connect = lambda *a, **k: (tries.append(1), connect(*a, **k))[1]
        other = f"sftp://test{self.home}/b.txt"
        missing = os.path.join(self.tmp.name, "gone.txt")
        self.window._restore_open_files({"files": [{"path": self.uri}, {"path": other},
                                                   {"path": missing}]})
        self.assertEqual(len(tries), 1)  # the second file isn't tried
        self.assertFalse([e for e in self.window._all_code_editors()
                          if remotefiles.is_remote(e.filepath or "")])
        failures = self.window._reopen_failures
        self.assertEqual(len(failures), 3)
        self.assertTrue(failures[0].startswith(f"'{self.uri}' : "))
        self.assertEqual(failures[1], f"'{other}' : " + failures[0].split(" : ", 1)[1])
        self.assertEqual(failures[2], f"'{missing}' : it does not exist.")

    def test_server_of(self):
        self.assertEqual(remotefiles.server_of(self.uri), "sftp://test")
        self.assertEqual(remotefiles.server_of("ftp://ann@host:21/x/y"), "ftp://ann@host:21")
        self.assertIsNone(remotefiles.server_of("/local/file"))


if __name__ == "__main__":
    unittest.main()

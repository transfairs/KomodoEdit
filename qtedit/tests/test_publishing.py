import os
import shutil
import stat
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from qtedit import publishing, remotefiles  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.publishing import ops  # noqa: E402

_app = QApplication.instance() or QApplication([])

P = publishing


class LocalConnection(remotefiles.Connection):
    """A "remote" server that is a local folder: server paths are paths
    below `root`."""

    protocol = "sftp"

    def __init__(self, root):
        location = remotefiles.Location("sftp", "example.invalid", username="me")
        super().__init__(location, remotefiles.NoUI())
        self.root = root
        self.closed = False
        self.reads = []

    def _real(self, path):
        return os.path.join(self.root, path.lstrip("/"))

    def _login(self, attempt):
        return True

    def alive(self):
        return not self.closed

    def close(self):
        self.closed = True

    def _get_home(self):
        return "/"

    def _list(self, path):
        real = self._real(path)
        if not os.path.isdir(real):
            raise remotefiles.RemoteError(f"No such directory: {path}")
        entries = []
        for name in sorted(os.listdir(real)):
            st = os.stat(os.path.join(real, name))
            entries.append(remotefiles.RemoteInfo(name=name, path=path.rstrip("/") + "/" + name,
                                                  mode=st.st_mode, size=st.st_size, mtime=int(st.st_mtime)))
        return entries

    def read(self, path):
        self.reads.append(path)
        with open(self._real(path), "rb") as f:
            return f.read()

    def write(self, path, data):
        with open(self._real(path), "wb") as f:
            f.write(data)
        self._touched(path)

    def mkdir(self, path):
        os.mkdir(self._real(path))
        self._touched(path)

    def remove(self, path):
        os.remove(self._real(path))
        self._touched(path)

    def rmdir(self, path):
        os.rmdir(self._real(path))
        self._touched(path)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def read(path):
    with open(path) as f:
        return f.read()


def wait_for(condition, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.005)
    return condition()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.local = os.path.join(self.tmp, "local")
        self.server = os.path.join(self.tmp, "server")
        os.makedirs(os.path.join(self.server, "site"))
        os.makedirs(self.local)
        self.data_dir = os.path.join(self.tmp, "data")
        os.makedirs(self.data_dir)
        self.settings = P.Settings(name="Site", local_uri=P.path_to_uri(self.local),
                                   remote_uri="sftp://example.invalid/site")
        self.settings._data_dir = self.data_dir

    def connection(self):
        return LocalConnection(self.server)

    def changes(self, settings=None):
        found = []
        P.gen_changes(settings or self.settings, self.connection(), "/site", found.extend)
        return sorted(found, key=lambda change: change[1])

    def run_op(self, job):
        op = ops.Operation(self.connection(), job)
        results = []
        op.done.connect(lambda ok, message: results.append((ok, message)))
        op.start()
        self.assertTrue(wait_for(lambda: results))
        return op, results[0]

    def sync_all(self, changes):
        """The dialog's Synchronize for every change: downloads first."""
        settings = self.settings
        downloads = [(rel, t) for t, rel in changes if P.is_download(t)]
        uploads = [(rel, t) for t, rel in changes if P.is_upload(t)]
        removed_remote_types = (P.SYNC_REMOTE_DIR_REMOVED, P.SYNC_REMOTE_FILE_REMOVED)
        removed_local_types = (P.SYNC_LOCAL_DIR_REMOVED, P.SYNC_LOCAL_FILE_REMOVED)

        def triple(rel):
            return (rel, os.path.join(self.local, *rel.split("/")) if rel else self.local,
                    "/site/" + rel if rel else "/site")
        op, (ok, message) = self.run_op(ops.download_job(
            [triple(r) for r, t in downloads if t not in removed_remote_types],
            [triple(r) for r, t in downloads if t in removed_remote_types]))
        self.assertTrue(ok, message)
        settings.update_sync_data(op.result)
        op, (ok, message) = self.run_op(ops.upload_job(
            [triple(r) for r, t in uploads if t not in removed_local_types],
            [triple(r) for r, t in uploads if t in removed_local_types]))
        self.assertTrue(ok, message)
        settings.update_sync_data(op.result)


class SettingsTestCase(Base):
    def test_round_trip_and_prefs(self):
        prefs = PrefSet()
        prefs.set("import_exclude_matches", "*.bak;.git")
        made = P.Settings.new(prefs, name="B", local_uri="file:///w/b", remote_uri="ftp://h/b")
        self.assertEqual(made.excludes, "*.bak;.git")
        other = P.Settings(name="A", local_uri="file:///w/a", remote_uri="ftp://h/a", autopush_on_save=True)
        P.save_configurations(prefs, [made, other])
        loaded = P.load_configurations(prefs)
        self.assertEqual([c.name for c in loaded], ["A", "B"])
        self.assertEqual(loaded[0].to_dict(), other.to_dict())
        self.assertIs(P.settings_for_uri(prefs, "file:///w/b/x.html").id, made.id)
        self.assertIs(P.settings_for_uri(prefs, "ftp://h/a/index.php").id, other.id)
        self.assertIsNone(P.settings_for_uri(prefs, "file:///w/bc/x.html"))

    def test_matches_uri_filters(self):
        s = P.Settings(local_uri="file:///w/site", remote_uri="sftp://h/site", includes="*.html;*.css",
                       excludes="tmp*;.git")
        self.assertTrue(s.matches_uri("file:///w/site/index.html"))
        self.assertTrue(s.matches_uri("file:///w/site/css/main.css"))
        self.assertFalse(s.matches_uri("file:///w/site/run.py"))
        self.assertFalse(s.matches_uri("file:///w/site/.git/x.html"))
        self.assertFalse(s.matches_uri("file:///w/site/tmp1/x.html"))
        self.assertTrue(s.matches_uri("sftp://h/site/a/b.html"))
        self.assertTrue(s.matches_uri("file:///w/site"))
        self.assertTrue(s.matches_uri("file:///w/my%20site/x.html".replace("my%20site", "site")))

    def test_uri_mapping(self):
        s = P.Settings(local_uri="file:///w/site", remote_uri="sftp://h/var/www")
        self.assertEqual(s.remote_uri_for("file:///w/site/a/b.html"), "sftp://h/var/www/a/b.html")
        self.assertEqual(s.local_uri_for("sftp://h/var/www/a/b.html"), "file:///w/site/a/b.html")
        with self.assertRaises(ValueError):
            s.remote_uri_for("file:///elsewhere/x")

    def test_sync_data_persists_as_json(self):
        path = os.path.join(self.local, "a.txt")
        write(path, "hello")
        self.settings.add_local_sync_data(path, P.file_md5(path))
        self.settings.add_remote_sync_data("/site/a.txt", remotefiles.RemoteInfo("a.txt", "/site/a.txt",
                                                                                 stat.S_IFREG | 0o644, 5, 7))
        self.settings.save_sync_data()
        again = P.Settings(id=self.settings.id, local_uri=self.settings.local_uri)
        again._data_dir = self.data_dir
        self.assertFalse(again.local_sync_info(path).has_changed(path))
        self.assertEqual(again.remote_sync_info("/site/a.txt").size, 5)
        # Touched but the same content: not changed (the md5 decides).
        os.utime(path, (1, 1))
        self.assertFalse(again.local_sync_info(path).has_changed(path))
        write(path, "HELLO")
        self.assertTrue(again.local_sync_info(path).has_changed(path))

    def test_deleted_configuration_drops_its_sync_data(self):
        prefs = PrefSet()
        self.settings.save_sync_data()
        P.save_configurations(prefs, [self.settings])
        self.assertTrue(os.path.exists(self.settings.sync_data_path))
        loaded = P.load_configurations(prefs)
        for config in loaded:
            config._data_dir = self.data_dir
        orig = P.load_configurations
        P.load_configurations = lambda _prefs: loaded
        try:
            P.save_configurations(prefs, [])
        finally:
            P.load_configurations = orig
        self.assertFalse(os.path.exists(self.settings.sync_data_path))


class ChangesTestCase(Base):
    def test_first_check_and_sync(self):
        write(os.path.join(self.local, "index.html"), "local")
        write(os.path.join(self.local, "css", "a.css"), "a")
        write(os.path.join(self.server, "site", "remote.txt"), "remote")
        write(os.path.join(self.server, "site", "img", "x.png"), "png")
        write(os.path.join(self.local, "same.txt"), "same")
        write(os.path.join(self.server, "site", "same.txt"), "same")
        write(os.path.join(self.local, "differs.txt"), "one")
        write(os.path.join(self.server, "site", "differs.txt"), "two")
        changes = self.changes()
        self.assertEqual(changes, [
            (P.SYNC_LOCAL_DIR_ADDED, "css"),
            (P.SYNC_LOCAL_FILE_ADDED, "css/a.css"),
            (P.SYNC_CONFLICT_BOTH_MODIFIED, "differs.txt"),
            (P.SYNC_REMOTE_DIR_ADDED, "img"),
            (P.SYNC_REMOTE_FILE_ADDED, "img/x.png"),
            (P.SYNC_LOCAL_FILE_ADDED, "index.html"),
            (P.SYNC_REMOTE_FILE_ADDED, "remote.txt"),
        ])
        # Equal content was recorded as in sync.
        self.assertIsNotNone(self.settings.local_sync_info(os.path.join(self.local, "same.txt")))
        self.sync_all([c for c in changes if c[0] not in P.CONFLICTS])
        self.assertEqual(read(os.path.join(self.server, "site", "css", "a.css")), "a")
        self.assertEqual(read(os.path.join(self.server, "site", "index.html")), "local")
        self.assertEqual(read(os.path.join(self.local, "img", "x.png")), "png")
        self.assertEqual(read(os.path.join(self.local, "remote.txt")), "remote")
        self.assertEqual(self.changes(), [(P.SYNC_CONFLICT_BOTH_MODIFIED, "differs.txt")])

    def synced(self):
        write(os.path.join(self.local, "a.txt"), "a")
        write(os.path.join(self.local, "b.txt"), "b")
        write(os.path.join(self.local, "sub", "c.txt"), "c")
        self.sync_all(self.changes())
        self.assertEqual(self.changes(), [])

    def test_modifications_and_removals(self):
        self.synced()
        time.sleep(1.1)  # remote mtimes have whole seconds
        write(os.path.join(self.local, "a.txt"), "a2")
        write(os.path.join(self.server, "site", "b.txt"), "b-remote-2")
        os.remove(os.path.join(self.local, "sub", "c.txt"))
        self.assertEqual(self.changes(), [
            (P.SYNC_LOCAL_FILE_MODIFIED, "a.txt"),
            (P.SYNC_REMOTE_FILE_MODIFIED, "b.txt"),
            (P.SYNC_LOCAL_FILE_REMOVED, "sub/c.txt"),
        ])
        self.sync_all(self.changes())
        self.assertEqual(read(os.path.join(self.server, "site", "a.txt")), "a2")
        self.assertEqual(read(os.path.join(self.local, "b.txt")), "b-remote-2")
        self.assertFalse(os.path.exists(os.path.join(self.server, "site", "sub", "c.txt")))
        self.assertEqual(self.changes(), [])

    def test_conflicts(self):
        self.synced()
        time.sleep(1.1)
        write(os.path.join(self.local, "a.txt"), "a-local")
        write(os.path.join(self.server, "site", "a.txt"), "a-remote-changed")
        os.remove(os.path.join(self.server, "site", "b.txt"))
        write(os.path.join(self.local, "b.txt"), "b-local-changed")
        os.remove(os.path.join(self.local, "sub", "c.txt"))
        write(os.path.join(self.server, "site", "sub", "c.txt"), "c-remote-changed")
        self.assertEqual(self.changes(), [
            (P.SYNC_CONFLICT_BOTH_MODIFIED, "a.txt"),
            (P.SYNC_CONFLICT_REMOVED_REMOTELY_MODIFIED_LOCALLY, "b.txt"),
            (P.SYNC_CONFLICT_REMOVED_LOCALLY_MODIFIED_REMOTELY, "sub/c.txt"),
        ])

    def test_removed_folders(self):
        self.synced()
        shutil.rmtree(os.path.join(self.server, "site", "sub"))
        self.assertEqual(self.changes(), [
            (P.SYNC_REMOTE_DIR_REMOVED, "sub"),
            (P.SYNC_REMOTE_FILE_REMOVED, "sub/c.txt"),
        ])
        self.sync_all(self.changes())
        self.assertFalse(os.path.exists(os.path.join(self.local, "sub")))
        self.assertEqual(self.changes(), [])
        write(os.path.join(self.local, "gone", "x.txt"), "x")
        self.sync_all(self.changes())
        shutil.rmtree(os.path.join(self.local, "gone"))
        self.assertEqual(self.changes(), [
            (P.SYNC_LOCAL_DIR_REMOVED, "gone"),
            (P.SYNC_LOCAL_FILE_REMOVED, "gone/x.txt"),
        ])
        self.sync_all(self.changes())
        self.assertFalse(os.path.exists(os.path.join(self.server, "site", "gone")))

    def test_includes_keep_folders(self):
        """Includes match files only (Komodo's local walk also dropped the
        folders that didn't match)."""
        self.settings.includes = "*.html"
        self.settings.excludes = "*.bak"
        write(os.path.join(self.local, "a.html"), "a")
        write(os.path.join(self.local, "notes.txt"), "n")
        write(os.path.join(self.local, "pages", "b.html"), "b")
        write(os.path.join(self.local, "pages", "b.html.bak"), "old")
        write(os.path.join(self.server, "site", "remote.txt"), "r")
        self.assertEqual(self.changes(), [
            (P.SYNC_LOCAL_FILE_ADDED, "a.html"),
            (P.SYNC_LOCAL_DIR_ADDED, "pages"),
            (P.SYNC_LOCAL_FILE_ADDED, "pages/b.html"),
        ])

    def test_missing_both(self):
        shutil.rmtree(self.local)
        shutil.rmtree(os.path.join(self.server, "site"))
        with self.assertRaises(ValueError):
            self.changes()

    def test_missing_remote_folder_is_created(self):
        write(os.path.join(self.local, "deep", "x.txt"), "x")
        self.settings.remote_uri = "sftp://example.invalid/new/site"
        found = []
        P.gen_changes(self.settings, self.connection(), "/new/site", found.extend)
        self.assertIn((P.SYNC_LOCAL_DIR_ADDED, ""), found)
        pairs = [("", self.local, "/new/site"), ("deep", os.path.join(self.local, "deep"), "/new/site/deep"),
                 ("x", os.path.join(self.local, "deep", "x.txt"), "/new/site/deep/x.txt")]
        _op, (ok, message) = self.run_op(ops.upload_job(pairs))
        self.assertTrue(ok, message)
        self.assertEqual(read(os.path.join(self.server, "new", "site", "deep", "x.txt")), "x")


class OperationTestCase(Base):
    def test_signals_and_abort(self):
        for name in "abc":
            write(os.path.join(self.local, name), name)
        keys = []
        op = ops.Operation(self.connection(), ops.upload_job(
            [(name, os.path.join(self.local, name), "/site/" + name) for name in "abc"]))
        op.starting.connect(lambda key: keys.append(("start", key)))
        op.completed.connect(lambda key: keys.append(("done", key)))
        results = []
        op.done.connect(lambda ok, message: results.append((ok, message)))
        op.start()
        self.assertTrue(wait_for(lambda: results))
        self.assertEqual(results, [(True, "")])
        self.assertEqual(keys, [("start", "a"), ("done", "a"), ("start", "b"), ("done", "b"),
                                ("start", "c"), ("done", "c")])
        self.assertTrue(op.connection.closed)
        op = ops.Operation(self.connection(), lambda o: (o.stop(), o.check_aborted()))
        results = []
        op.done.connect(lambda ok, message: results.append((ok, message)))
        op.start()
        self.assertTrue(wait_for(lambda: results))
        self.assertEqual(results, [(False, "Aborted")])

    def test_missing_local_file_fails_its_item(self):
        failed = []
        op = ops.Operation(self.connection(), ops.upload_job(
            [("x", os.path.join(self.local, "nope"), "/site/nope")]))
        op.failed.connect(lambda key, message: failed.append(key))
        results = []
        op.done.connect(lambda ok, message: results.append(ok))
        op.start()
        self.assertTrue(wait_for(lambda: results))
        self.assertEqual(failed, ["x"])

    def test_push_check(self):
        path = os.path.join(self.local, "a.txt")
        write(path, "a")
        self.sync_all(self.changes())
        time.sleep(1.1)
        write(os.path.join(self.server, "site", "a.txt"), "changed remotely")
        write(path, "local edit")
        upload = ops.upload_job([(path, path, "/site/a.txt")])
        _op, (ok, message) = self.run_op(ops.push_check_job(self.settings, path, "/site/a.txt", upload))
        self.assertFalse(ok)
        self.assertEqual(message, "Conflict: The remote file has changed")
        prefs = PrefSet()
        prefs.set(P.CONFIGS_PREF, [self.settings.to_dict()])
        configs = [self.settings]
        self.assertEqual(P.file_status(prefs, path, configs), P.SYNC_CONFLICT_BOTH_MODIFIED)
        P.set_status_override(path, 0)
        self.assertEqual(P.file_status(prefs, path, configs), P.SYNC_LOCAL_FILE_MODIFIED)
        os.remove(os.path.join(self.server, "site", "a.txt"))
        _op, (ok, message) = self.run_op(ops.push_check_job(self.settings, path, "/site/a.txt", upload))
        self.assertEqual(message, "Conflict: The remote file was deleted")
        P.set_status_override(path, 0)

    def test_file_status(self):
        prefs = PrefSet()
        configs = [self.settings]
        path = os.path.join(self.local, "a.txt")
        write(path, "a")
        self.assertEqual(P.file_status(prefs, path, configs), P.SYNC_LOCAL_FILE_ADDED)
        self.assertEqual(P.file_status(prefs, os.path.join(self.tmp, "elsewhere.txt"), configs), 0)
        self.sync_all(self.changes())
        self.assertEqual(P.file_status(prefs, path, configs), P.SYNC_LOCAL_FILE_IN_SYNC)
        write(path, "changed")
        self.assertEqual(P.file_status(prefs, path, configs), P.SYNC_LOCAL_FILE_MODIFIED)


class MenuTestCase(unittest.TestCase):
    def test_insert_menu(self):
        nodes = [{"type": "menu", "id": "menu_tools", "label": "Tools", "children": [
            {"type": "menuitem", "id": "x", "label": "X", "children": []},
            {"type": "separator", "id": P.MENU_ANCHOR, "children": []},
        ]}]
        tools = P.insert_menu(nodes)[0]["children"]
        self.assertEqual([c["id"] for c in tools], ["x", P.MENU_ID, P.MENU_ANCHOR])
        labels = [c.get("label") for c in tools[1]["children"] if c["type"] == "menuitem"]
        self.assertEqual(labels, ["Publish ..", "Push File", "Push File (Force)", "Pull File",
                                  "Pull File (Force)", "Show Changes in File", "New Configuration"])


class DialogTestCase(Base):
    def setUp(self):
        super().setUp()
        from unittest import mock
        from qtedit.publishing import dialog as dialog_module
        self.dialog_module = dialog_module
        self.prefs = PrefSet()
        self.patches = []
        for name, value in (("alert", None), ("yes_no", "Yes"), ("custom_buttons", "OK")):
            patcher = mock.patch.object(dialog_module.dialogs, name, return_value=value)
            self.patches.append(patcher.start())
            self.addCleanup(patcher.stop)
        # The dialog's configurations are read from prefs: keep their sync
        # data in the test's folder.
        orig_load = P.load_configurations

        def load(prefs):
            configs = orig_load(prefs)
            for config in configs:
                config._data_dir = self.data_dir
            return configs
        patcher = mock.patch.object(P, "load_configurations", load)
        patcher.start()
        self.addCleanup(patcher.stop)

    def make(self, settings=None, kind="synchronize"):
        dialog = self.dialog_module.PublishDialog(None, self.prefs, settings, kind,
                                                  connect=lambda uri: (self.connection(), "/site"))
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.close)
        return dialog

    def wait_state(self, dialog, *states):
        self.assertTrue(wait_for(lambda: dialog.state in states and dialog.op is None),
                        f"state {dialog.state}")

    def saved(self):
        P.save_configurations(self.prefs, [self.settings])
        return P.load_configurations(self.prefs)[0]

    def test_new_configuration(self):
        write(os.path.join(self.local, "index.html"), "x")
        dialog = self.make(kind="new")
        self.assertEqual(dialog.deck.currentIndex(), 0)
        self.assertFalse(dialog.settings_save())
        self.assertFalse(dialog.validation_box.isHidden())
        self.assertFalse(dialog.invalid_labels["name"].isHidden())
        dialog.name_text.setText("Site")
        dialog.local_text.setText(self.local)
        dialog.remote_text.setText("sftp://example.invalid/site")
        dialog.includes_text.setText("*.html")
        dialog.autopush_check.setChecked(True)
        self.assertTrue(dialog.settings_save())
        configs = P.load_configurations(self.prefs)
        self.assertEqual([(c.name, c.local_path, c.includes, c.autopush_on_save) for c in configs],
                         [("Site", self.local, "*.html", True)])
        self.assertEqual(dialog.deck.currentIndex(), 1)
        self.wait_state(dialog, self.dialog_module.STATE_DISPLAYING_CHANGES)
        self.assertEqual([(i.sync_type, i.relpath) for i in dialog.file_items()],
                         [(P.SYNC_LOCAL_FILE_ADDED, "index.html")])
        self.assertEqual(dialog.settings_menu.currentText(), "Site")
        self.assertEqual(dialog.local_label.text(), self.local)

    def test_synchronize(self):
        write(os.path.join(self.local, "a.txt"), "a")
        write(os.path.join(self.local, "b.txt"), "b")
        write(os.path.join(self.server, "site", "r.txt"), "r")
        dialog = self.make(self.saved())
        self.wait_state(dialog, self.dialog_module.STATE_DISPLAYING_CHANGES)
        self.assertEqual(sorted(i.relpath for i in dialog.file_items()), ["a.txt", "b.txt", "r.txt"])
        self.assertTrue(dialog.ok_button.isEnabled())
        self.assertEqual(dialog.ok_button.text(), "Synchronize")
        unchecked = next(i for i in dialog.file_items() if i.relpath == "b.txt")
        dialog._tree_item(unchecked).setCheckState(0, Qt.CheckState.Unchecked)
        self.assertFalse(unchecked.checked)
        synced = []
        dialog.synchronized.connect(lambda: synced.append(True))
        dialog.ok()
        self.wait_state(dialog, self.dialog_module.STATE_FINISHED)
        self.assertEqual(read(os.path.join(self.server, "site", "a.txt")), "a")
        self.assertFalse(os.path.exists(os.path.join(self.server, "site", "b.txt")))
        self.assertEqual(read(os.path.join(self.local, "r.txt")), "r")
        self.assertEqual(dialog.ok_button.text(), "Close")
        self.assertEqual(synced, [True])
        done = [i for i in dialog.file_items() if i.transfer == self.dialog_module.TRANSFER_COMPLETED]
        self.assertEqual(sorted(i.relpath for i in done), ["a.txt", "r.txt"])
        dialog.refresh()
        self.wait_state(dialog, self.dialog_module.STATE_DISPLAYING_CHANGES)
        self.assertEqual([i.relpath for i in dialog.file_items()], ["b.txt"])

    def test_nothing_to_synchronize(self):
        dialog = self.make(self.saved())
        self.wait_state(dialog, self.dialog_module.STATE_FINISHED)
        self.assertEqual([i.relpath for i in dialog.rows()], ["Nothing requires synchronization"])
        self.assertEqual(dialog.ok_button.text(), "Close")

    def test_conflict_resolution_and_diff(self):
        write(os.path.join(self.local, "a.txt"), "one\n")
        write(os.path.join(self.server, "site", "a.txt"), "two\n")
        dialog = self.make(self.saved())
        self.wait_state(dialog, self.dialog_module.STATE_DISPLAYING_CHANGES)
        item = dialog.file_items()[0]
        self.assertTrue(item.has_conflict())
        self.assertFalse(dialog.do_synchronize())
        self.patches[0].assert_called_once()
        dialog.diff_items([item])
        self.assertTrue(wait_for(lambda: hasattr(dialog, "last_diff")))
        self.assertIn("-two", dialog.last_diff)
        self.assertIn("+one", dialog.last_diff)
        self.assertIn("sftp://example.invalid/site/a.txt", dialog.last_diff)
        dialog._tree_item(item).setSelected(True)
        menu = QMenu()
        dialog.fill_context_menu(menu, [item])
        resolve = menu.findChild(QMenu, "context_menu_conflict_resolve")
        self.assertTrue(resolve.isEnabled())
        dialog.resolve_selected("local wins")
        self.assertEqual(item.sync_type, P.SYNC_LOCAL_FILE_MODIFIED)
        self.assertEqual(item.had_conflict, P.SYNC_CONFLICT_BOTH_MODIFIED)
        self.assertTrue(dialog.do_synchronize())
        self.wait_state(dialog, self.dialog_module.STATE_FINISHED)
        self.assertEqual(read(os.path.join(self.server, "site", "a.txt")), "one\n")

    def test_force_pull_all(self):
        write(os.path.join(self.local, "a.txt"), "local")
        write(os.path.join(self.server, "site", "a.txt"), "remote")
        write(os.path.join(self.local, "new.txt"), "new")
        dialog = self.make(self.saved())
        self.wait_state(dialog, self.dialog_module.STATE_DISPLAYING_CHANGES)
        dialog.pull_all()
        types = {i.relpath: i.sync_type for i in dialog.file_items()}
        self.assertEqual(types, {"a.txt": P.SYNC_CONFLICT_RESOLVED_DOWNLOAD, "new.txt": P.SYNC_LOCAL_FILE_ADDED})
        menu = QMenu()
        new_item = next(i for i in dialog.file_items() if i.relpath == "new.txt")
        dialog.fill_context_menu(menu, [new_item])
        down = next(a for a in menu.actions() if a.objectName() == "context_menu_download")
        self.assertFalse(down.isEnabled())
        dialog.ok()
        self.wait_state(dialog, self.dialog_module.STATE_FINISHED)
        self.assertEqual(read(os.path.join(self.local, "a.txt")), "remote")
        self.assertEqual(read(os.path.join(self.server, "site", "new.txt")), "new")

    def test_space_toggles_and_check_all(self):
        write(os.path.join(self.local, "a.txt"), "a")
        write(os.path.join(self.local, "b.txt"), "b")
        dialog = self.make(self.saved())
        self.wait_state(dialog, self.dialog_module.STATE_DISPLAYING_CHANGES)
        dialog.tree.selectAll()
        QTest.keyClick(dialog.tree, Qt.Key.Key_Space)
        self.assertFalse(any(i.checked for i in dialog.file_items()))
        self.assertFalse(dialog.ok_button.isEnabled())
        dialog.set_checked(dialog.rows(), True)
        self.assertTrue(all(i.checked for i in dialog.file_items()))
        self.assertTrue(dialog.ok_button.isEnabled())

    def test_delete_and_edit(self):
        dialog = self.make(self.saved())
        self.wait_state(dialog, self.dialog_module.STATE_FINISHED)
        dialog.edit_current_settings()
        self.assertEqual(dialog.deck.currentIndex(), 0)
        self.assertEqual(dialog.name_text.text(), "Site")
        dialog.name_text.setText("Renamed")
        self.assertTrue(dialog.settings_save())
        self.assertEqual([c.name for c in P.load_configurations(self.prefs)], ["Renamed"])
        self.wait_state(dialog, self.dialog_module.STATE_FINISHED)
        self.assertTrue(dialog.delete_current_settings())
        self.assertEqual(P.load_configurations(self.prefs), [])
        self.assertEqual(dialog.settings_menu.count(), 0)

    def test_connection_failure(self):
        def fail(uri):
            raise remotefiles.RemoteError("no route")
        dialog = self.dialog_module.PublishDialog(None, self.prefs, self.saved(), connect=fail)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual([i.relpath for i in dialog.rows()], ["Connection failed: no route"])
        dialog.close()

    def test_abort(self):
        dialog = self.make(self.saved())
        dialog.abort_synchronizations()
        self.wait_state(dialog, self.dialog_module.STATE_DISPLAYING_CHANGES, self.dialog_module.STATE_FINISHED)


class MainWindowTestCase(Base):
    def setUp(self):
        super().setUp()
        from unittest import mock
        from qtedit.main_window import MainWindow
        from qtedit.prefs import get_global_prefs
        self.prefs = get_global_prefs()
        saved = self.prefs.get(P.CONFIGS_PREF)
        self.addCleanup(lambda: self.prefs.set(P.CONFIGS_PREF, saved))
        self.settings._data_dir = None
        P.save_configurations(self.prefs, [self.settings])
        self.addCleanup(self.settings.forget_sync_data)
        self.window = MainWindow(restore=False)
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.close_without_asking)
        self.controller = self.window.publishing()
        self.controller.connect = lambda uri: (self.connection(), "/site" + uri.split("/site", 1)[1])
        self.commands = self.window._komodo_commands()
        self.messages = []
        patcher = mock.patch.object(self.window.notifier, "send",
                                    side_effect=lambda message, *a, **k: self.messages.append(message))
        patcher.start()
        self.addCleanup(patcher.stop)

    def wait_ops(self):
        self.assertTrue(wait_for(lambda: not self.controller.operations))

    def test_menu_and_button(self):
        from qtedit import toolbar
        menu = self.window.menuBar().findChild(QMenu, P.MENU_ID)
        self.assertIsNotNone(menu)
        self.controller.fill_tools_menu(menu)
        labels = [a.text().split("\t")[0] for a in menu.actions() if not a.isSeparator()]
        self.assertEqual(labels[-1], "Publish Site")
        self.controller.fill_tools_menu(menu)
        self.assertEqual(sum(1 for a in menu.actions() if a.text() == "Publish Site"), 1)
        self.assertTrue(any(b.id == "Publishing" for b in toolbar.DYNAMIC))
        items = self.controller.dynamic_menuitems()
        self.assertEqual(items[-1]["label"], "Publish Site")
        tab_menu = self.window._menu_builder.context_menu(
            "tabContextMenu", self.window, insert=[(P.TAB_CONTEXT_ANCHOR, P.TAB_CONTEXT_MENU)])
        self.addCleanup(tab_menu.deleteLater)
        self.assertIsNotNone(tab_menu.findChild(QMenu, "tabContext_publishing_menu"))

    def test_push_pull_current_file(self):
        path = os.path.join(self.local, "page.html")
        write(path, "v1")
        other = os.path.join(self.tmp, "other.txt")
        write(other, "x")
        self.window.open_file(other)
        self.assertFalse(self.commands["cmd_publishingPushCurrentFile"].enabled())
        self.assertFalse(self.commands["cmd_publishingOpenDialog"].enabled())
        self.window.open_file(path)
        self.assertTrue(self.commands["cmd_publishingPushCurrentFile"].enabled())
        self.assertTrue(self.commands["cmd_publishingOpenDialog"].enabled())
        self.assertEqual(self.controller.status(path), P.SYNC_LOCAL_FILE_ADDED)
        self.assertEqual(self.controller.status_mark(path), "scc-new")
        self.commands["cmd_publishingPushCurrentFile"].run()
        self.wait_ops()
        self.assertEqual(read(os.path.join(self.server, "site", "page.html")), "v1")
        self.assertIn("Upload of 'page.html' completed".replace("page.html", self.controller._relative(path)),
                      self.messages)
        self.assertEqual(self.controller.status(path), P.SYNC_LOCAL_FILE_IN_SYNC)
        self.commands["cmd_publishingPushCurrentFile"].run()
        self.assertIn("Publishing: There are no changes to push.", self.messages)
        # A remote change, then pull.
        time.sleep(1.1)
        write(os.path.join(self.server, "site", "page.html"), "v2 remote")
        self.commands["cmd_publishingPullCurrentFile"].run()
        self.wait_ops()
        self.assertEqual(read(path), "v2 remote")
        self.assertTrue(wait_for(lambda: self.window._editor().getText() == "v2 remote"))
        # A local change makes a plain pull a conflict.
        write(path, "v3 local")
        self.commands["cmd_publishingPullCurrentFile"].run()
        self.assertIn("Conflict: Local file has changes.", self.messages)
        self.assertEqual(self.controller.status(path), P.SYNC_CONFLICT_BOTH_MODIFIED)
        self.assertEqual(self.controller.status_mark(path), "scc-conflict")
        P.set_status_override(path, 0)

    def test_diff_current_file(self):
        from unittest import mock
        path = os.path.join(self.local, "a.txt")
        write(path, "local\n")
        write(os.path.join(self.server, "site", "a.txt"), "remote\n")
        self.window.open_file(path)
        connection = self.connection()
        with mock.patch.object(remotefiles.service(), "read_bytes",
                               side_effect=lambda uri: connection.read(uri.split("example.invalid", 1)[1])), \
                mock.patch.object(self.window, "show_diff_window") as show:
            self.commands["cmd_publishingDiffCurrentFile"].run()
        text = show.call_args[0][0]
        self.assertIn("-remote", text)
        self.assertIn("+local", text)
        self.assertEqual(show.call_args[0][1], "Publishing Diff")

    def test_autopush_on_save(self):
        self.settings.autopush_on_save = True
        P.save_configurations(self.prefs, [self.settings])
        path = os.path.join(self.local, "auto.txt")
        write(path, "start")
        self.window.open_file(path)
        editor = self.window._editor()
        editor.insertText(editor.length(), " saved")
        self.commands["cmd_save"].run()
        self.assertTrue(wait_for(lambda: os.path.exists(os.path.join(self.server, "site", "auto.txt"))))
        self.wait_ops()
        self.assertEqual(read(os.path.join(self.server, "site", "auto.txt")), "start saved")

    def test_places_menu(self):
        path = os.path.join(self.local, "p.txt")
        write(path, "p")
        menu = QMenu()
        self.addCleanup(menu.deleteLater)
        sub = self.controller.add_places_menu(menu, [path])
        labels = [a.text() for a in sub.actions() if not a.isSeparator()]
        self.assertEqual(labels, ["Push", "Force Push", "Pull", "Force Pull", "Diff"])
        self.assertTrue(all(a.isEnabled() for a in sub.actions() if not a.isSeparator()))
        outside = QMenu()
        self.addCleanup(outside.deleteLater)
        sub = self.controller.add_places_menu(outside, [os.path.join(self.tmp, "x")])
        self.assertFalse(any(a.isEnabled() for a in sub.actions() if not a.isSeparator()))

    def test_open_dialog_command(self):
        path = os.path.join(self.local, "d.txt")
        write(path, "d")
        self.window.open_file(path)
        dialog = self.controller.open_dialog_for_current()
        self.assertIsNotNone(dialog)
        self.assertEqual(dialog.settings.id, self.settings.id)
        self.assertTrue(wait_for(lambda: dialog.op is None))
        self.assertEqual([i.relpath for i in dialog.file_items()], ["d.txt"])
        new = self.controller.new_configuration()
        self.assertEqual(new.deck.currentIndex(), 0)
        self.assertEqual(len(self.controller.dialogs), 2)
        self.controller.close_dialogs()
        self.assertFalse(dialog.isVisible())


if __name__ == "__main__":
    unittest.main()

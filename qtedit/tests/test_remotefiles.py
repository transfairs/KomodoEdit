import importlib.util
import json
import os
import sys
import stat
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qtedit import eol, remotefiles, server_passwords  # noqa: E402
from qtedit.remotefiles import Location, ServerInfo  # noqa: E402

if importlib.util.find_spec("paramiko") is not None:
    from tests import remote_servers
else:  # pragma: no cover
    remote_servers = None
HAVE_FTPD = importlib.util.find_spec("pyftpdlib") is not None


WINDOWS = sys.platform.startswith("win")


class FakeUI(remotefiles.NoUI):
    def __init__(self, accept_key=True, logins=()):
        self.accept_key = accept_key
        self.logins = list(logins)
        self.asked_keys = []
        self.asked_logins = []

    def confirm_host_key(self, host, key_type, fingerprint):
        self.asked_keys.append((host, key_type, fingerprint))
        return self.accept_key

    def ask_login(self, title, server, username):
        self.asked_logins.append((title, server, username))
        return self.logins.pop(0) if self.logins else None


class _Isolated(unittest.TestCase):
    """Keeps the tests away from the user's known_hosts, SSH agent and
    config directory."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.config = os.path.join(self.tmp.name, "config")
        self.home = os.path.join(self.tmp.name, "home")
        os.makedirs(self.home)
        self._saved = (remotefiles.SYSTEM_KNOWN_HOSTS, remotefiles.USE_AGENT, remotefiles._config_dir)
        remotefiles.SYSTEM_KNOWN_HOSTS = os.path.join(self.tmp.name, "no_known_hosts")
        remotefiles.USE_AGENT = False
        remotefiles._config_dir = lambda: self.config

    def tearDown(self):
        (remotefiles.SYSTEM_KNOWN_HOSTS, remotefiles.USE_AGENT, remotefiles._config_dir) = self._saved
        self.tmp.cleanup()

    def write(self, name, text):
        path = os.path.join(self.home, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path


class URITestCase(unittest.TestCase):
    def test_is_remote(self):
        self.assertTrue(remotefiles.is_remote("sftp://host/x"))
        self.assertTrue(remotefiles.is_remote("FTP://host/x"))
        self.assertFalse(remotefiles.is_remote("/tmp/x"))
        self.assertFalse(remotefiles.is_remote("http://host/x"))
        self.assertFalse(remotefiles.is_remote(None))
        self.assertEqual(remotefiles.abspath("scp://h/a"), "scp://h/a")

    def test_parse_full_uri(self):
        loc = remotefiles.parse_uri("sftp://bob:pw@example.org:2222/home/bob/a%20b.txt")
        self.assertEqual((loc.protocol, loc.username, loc.password, loc.hostname, loc.port, loc.path),
                         ("sftp", "bob", "pw", "example.org", 2222, "/home/bob/a b.txt"))
        self.assertEqual(loc.base_uri(), "sftp://bob@example.org:2222")
        self.assertEqual(loc.uri_for("/home/bob/a b.txt"),
                         "sftp://bob@example.org:2222/home/bob/a%20b.txt")

    def test_parse_default_port_and_no_path(self):
        loc = remotefiles.parse_uri("ftp://example.org")
        self.assertEqual((loc.hostname, loc.port, loc.effective_port, loc.path), ("example.org", -1, 21, ""))
        self.assertEqual(remotefiles.parse_uri("sftp://u@h:22/x").base_uri(), "sftp://u@h")

    def test_parse_alias(self):
        servers = [ServerInfo(protocol="SFTP", alias="web", hostname="web.example.org", port=2200,
                              username="deploy", password="pw", path="/srv/www")]
        loc = remotefiles.parse_uri("scp://web/etc/x.conf", servers)
        # The server's settings win, its protocol too (_getServerDetailsFromUri).
        self.assertEqual((loc.protocol, loc.alias, loc.hostname, loc.port, loc.username, loc.path),
                         ("sftp", "web", "web.example.org", 2200, "deploy", "/etc/x.conf"))
        self.assertEqual(loc.uri_for("/etc/x.conf"), "sftp://web/etc/x.conf")
        self.assertEqual(remotefiles.parse_uri("sftp://web", servers).path, "/srv/www")

    def test_not_remote(self):
        self.assertIsNone(remotefiles.parse_uri("/tmp/x"))

    def test_parent_path(self):
        self.assertEqual(remotefiles.parent_path("/a/b"), "/a")
        self.assertEqual(remotefiles.parent_path("/a"), "/")
        self.assertIsNone(remotefiles.parent_path("/"))

    def test_display_dir(self):
        self.assertEqual(remotefiles.display_dir("sftp://u@h/a/b.txt"), "sftp://u@h/a")


class ListingTestCase(unittest.TestCase):
    NOW = time.mktime((2026, 6, 1, 12, 0, 0, 0, 0, -1))

    def test_unix_file(self):
        info = remotefiles.parse_list_line("/srv", "-rw-r--r--  1 bob users 1234 Mar  5 10:20 notes.txt",
                                           self.NOW)
        self.assertEqual((info.name, info.path, info.size), ("notes.txt", "/srv/notes.txt", 1234))
        self.assertTrue(info.is_file)
        self.assertEqual(stat.S_IMODE(info.mode), 0o644)
        self.assertEqual(time.localtime(info.mtime)[:5], (2026, 3, 5, 10, 20))

    def test_recent_date_in_future_is_last_year(self):
        info = remotefiles.parse_list_line("/", "-rw-r--r-- 1 a b 1 Dec 24 10:00 x", self.NOW)
        self.assertEqual(time.localtime(info.mtime).tm_year, 2025)

    def test_directory_with_year_and_spaces(self):
        info = remotefiles.parse_list_line("/", "drwxr-xr-x  2 bob users 4096 Jan 31  2019 my dir",
                                           self.NOW)
        self.assertTrue(info.is_dir)
        self.assertEqual(info.name, "my dir")
        self.assertEqual(time.localtime(info.mtime)[:3], (2019, 1, 31))

    def test_symlink(self):
        info = remotefiles.parse_list_line("/home", "lrwxrwxrwx 1 a b 7 2024-02-03 04:05 www -> public",
                                           self.NOW)
        self.assertTrue(info.is_link)
        self.assertEqual((info.name, info.link_target), ("www", "/home/public"))

    def test_no_owner_columns(self):
        info = remotefiles.parse_list_line("/", "-rw-r--r-- 1 ftp 12 Jun 01 2020 a.txt", self.NOW)
        self.assertEqual((info.name, info.size), ("a.txt", 12))

    def test_dos(self):
        info = remotefiles.parse_list_line("/", "03-05-20  10:20AM       <DIR>          Docs")
        self.assertTrue(info.is_dir)
        info = remotefiles.parse_list_line("/", "03-05-20  10:20AM                 42 a.txt")
        self.assertEqual((info.name, info.size, info.is_file), ("a.txt", 42, True))

    def test_listing_skips_total_and_dots(self):
        lines = ["total 8", "drwxr-xr-x 2 a b 4096 Jan 1 2020 .",
                 "drwxr-xr-x 2 a b 4096 Jan 1 2020 ..", "-rw-r--r-- 1 a b 3 Jan 1 2020 f"]
        self.assertEqual([i.name for i in remotefiles.parse_listing("/", lines, self.NOW)], ["f"])


class ServerStoreTestCase(_Isolated):
    def test_round_trip_private_file(self):
        servers = [ServerInfo(protocol="SFTP", alias="b", hostname="h2"),
                   ServerInfo(protocol="FTP", alias="A", hostname="h1", password="pw", port=2121)]
        remotefiles.save_servers(servers)
        path = remotefiles.servers_path()
        if os.name != "nt":  # Windows has no POSIX modes
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        loaded = remotefiles.load_servers()
        self.assertEqual([s.alias for s in loaded], ["A", "b"])
        self.assertEqual((remotefiles.server_password(loaded[0]), loaded[0].port), ("pw", 2121))
        self.assertTrue(all(s.guid for s in loaded))

    def keyring(self):
        import keyring
        return keyring.get_keyring().passwords  # (conftest's MemoryKeyring)

    def file_text(self):
        with open(remotefiles.servers_path(), encoding="utf-8") as f:
            return f.read()

    def test_passwords_in_the_keyring(self):
        server = ServerInfo(protocol="SFTP", alias="web", hostname="h", username="u", password="s3cret")
        remotefiles.save_servers([server])
        self.assertNotIn("s3cret", self.file_text())
        self.assertEqual(self.keyring()[(server_passwords.SERVICE, server.guid)], "s3cret")
        loaded = remotefiles.load_servers()[0]
        self.assertEqual((loaded.keyring, loaded.password), (True, ""))  # not read yet
        self.assertEqual(remotefiles.parse_uri("sftp://web/x", [loaded]).password, "s3cret")
        # Saved again without reading it: the keyring keeps it.
        unread = remotefiles.load_servers()
        remotefiles.save_servers(unread)
        self.assertEqual(remotefiles.server_password(remotefiles.load_servers()[0]), "s3cret")
        # Cleared, then deleted: gone from the keyring too.
        cleared = remotefiles.load_servers()
        remotefiles.server_password(cleared[0])
        cleared[0].password = ""
        remotefiles.save_servers(cleared)
        self.assertNotIn((server_passwords.SERVICE, server.guid), self.keyring())
        again = remotefiles.load_servers()
        again[0].password = "new"
        remotefiles.save_servers(again)
        self.assertIn((server_passwords.SERVICE, server.guid), self.keyring())
        remotefiles.save_servers([])
        self.assertNotIn((server_passwords.SERVICE, server.guid), self.keyring())

    def test_passwords_in_the_file_move_to_the_keyring(self):
        os.makedirs(os.path.dirname(remotefiles.servers_path()), exist_ok=True)
        with open(remotefiles.servers_path(), "w", encoding="utf-8") as f:
            json.dump({"servers": [{"protocol": "FTP", "alias": "old", "hostname": "h", "username": "u",
                                    "password": "plain", "guid": "{g}"}]}, f)
        loaded = remotefiles.load_servers()[0]
        self.assertNotIn("plain", self.file_text())
        self.assertEqual(self.keyring()[(server_passwords.SERVICE, "{g}")], "plain")
        self.assertEqual(remotefiles.server_password(loaded), "plain")

    def test_without_a_keyring(self):
        from unittest import mock
        with mock.patch.object(server_passwords, "_keyring", lambda: None):
            server = ServerInfo(protocol="FTP", alias="a", hostname="h", password="pw")
            remotefiles.save_servers([server])
            self.assertIn('"password": "pw"', self.file_text())
            if os.name != "nt":  # Windows has no POSIX modes
                self.assertEqual(stat.S_IMODE(os.stat(remotefiles.servers_path()).st_mode), 0o600)
            loaded = remotefiles.load_servers()[0]
            self.assertEqual((loaded.keyring, remotefiles.server_password(loaded)), (False, "pw"))
        self.assertNotIn((server_passwords.SERVICE, server.guid), self.keyring())

    def test_missing_file(self):
        self.assertEqual(remotefiles.load_servers(), [])


@unittest.skipIf(remote_servers is None, "paramiko is not installed")
class SSHTestCase(_Isolated):
    protocol = "sftp"

    def setUp(self):
        super().setUp()
        self.server = remote_servers.SSHServer(self.home)
        self.service = remotefiles.RemoteService(ui=FakeUI(),
                                                 servers_file=os.path.join(self.config, "servers.json"))

    def tearDown(self):
        self.service.clear_cache()
        self.server.stop()
        super().tearDown()

    def uri(self, path="", password=True):
        auth = f"{remote_servers.USER}:{remote_servers.PASSWORD}" if password else remote_servers.USER
        return f"{self.protocol}://{auth}@127.0.0.1:{self.server.port}{path}"

    def connect(self):
        return self.service.connection_for_uri(self.uri("/"))[0]

    def test_unknown_host_key_refused(self):
        self.service.ui = FakeUI(accept_key=False)
        with self.assertRaises(remotefiles.LoginCancelled):
            self.connect()

    def test_accepted_host_key_is_remembered(self):
        ui = self.service.ui
        self.connect()
        self.assertEqual(len(ui.asked_keys), 1)
        host, key_type, fingerprint = ui.asked_keys[0]
        self.assertEqual(host, f"[127.0.0.1]:{self.server.port}")
        self.assertTrue(fingerprint.startswith("SHA256:"))
        self.service.clear_cache()
        self.connect()
        self.assertEqual(len(ui.asked_keys), 1)

    def test_changed_host_key_refused(self):
        self.connect()
        self.service.clear_cache()
        self.server.host_key = __import__("paramiko").RSAKey.generate(1024)
        with self.assertRaises(remotefiles.RemoteError) as ctx:
            self.connect()
        self.assertIn("has changed", str(ctx.exception))

    def test_wrong_password_asks_again(self):
        ui = FakeUI(logins=[(remote_servers.USER, remote_servers.PASSWORD)])
        self.service.ui = ui
        uri = f"{self.protocol}://{remote_servers.USER}:nope@127.0.0.1:{self.server.port}/"
        connection = self.service.connection_for_uri(uri)[0]
        self.assertEqual(connection.password, remote_servers.PASSWORD)
        self.assertEqual(ui.asked_logins[0][0], "Authentication, opening file: /. Failed, try again...")

    def test_cancelled_login(self):
        uri = f"{self.protocol}://127.0.0.1:{self.server.port}/"
        with self.assertRaises(remotefiles.LoginCancelled):
            self.service.connection_for_uri(uri)

    def test_session_password_reused(self):
        self.connect()
        self.service.clear_cache()
        connection = self.service.connection_for_uri(self.uri("/", password=False))[0]
        self.assertEqual(connection.password, remote_servers.PASSWORD)

    def test_connection_cached(self):
        self.assertIs(self.connect(), self.connect())

    @unittest.skipIf(WINDOWS, "the stand-in server serves a local directory under its local path")
    def test_file_operations(self):
        self.write("a.txt", "hello\r\nworld\n")
        os.mkdir(os.path.join(self.home, "sub"))
        links = set()
        if os.name != "nt":  # Windows: a privilege, and the SFTP stand-in lists none
            os.symlink("sub", os.path.join(self.home, "link"))
            links = {"link"}
        connection = self.connect()
        self.assertEqual(connection.home(), self.home)
        self.assertEqual(connection.fix_path("~/a.txt"), self.home + "/a.txt")
        entries = {e.name: e for e in connection.list(self.home)}
        self.assertEqual(set(entries), {"a.txt", "sub"} | links)
        self.assertTrue(entries["sub"].is_dir)
        if links:
            self.assertTrue(entries["link"].is_dir and entries["link"].is_link)
        self.assertEqual(entries["a.txt"].size, 13)

        uri = self.uri(self.home + "/a.txt")
        self.assertEqual(eol.read_text(uri), "hello\r\nworld\n")
        self.service.write_bytes(self.uri(self.home + "/b.txt"), "new ü\n".encode())
        with open(os.path.join(self.home, "b.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "new ü\n")
        self.assertIn("b.txt", [e.name for e in connection.list(self.home)])

        info = connection.stat(self.home + "/b.txt")
        self.assertTrue(info.is_file)
        self.assertIsNone(connection.stat(self.home + "/missing"))

        connection.mkdir(self.home + "/new")
        self.assertTrue(os.path.isdir(os.path.join(self.home, "new")))
        new_uri = self.service.rename(self.uri(self.home + "/b.txt"), "c.txt")
        self.assertTrue(new_uri.endswith(self.home + "/c.txt"))
        self.assertTrue(os.path.exists(os.path.join(self.home, "c.txt")))
        self.write("new/inner.txt", "x")
        connection.remove_tree(self.home + "/new")
        self.assertFalse(os.path.exists(os.path.join(self.home, "new")))
        connection.remove(self.home + "/c.txt")
        self.assertFalse(os.path.exists(os.path.join(self.home, "c.txt")))
        with self.assertRaises(remotefiles.RemoteError):
            connection.read(self.home + "/missing")


@unittest.skipIf(WINDOWS, "the stand-in SCP server runs ls and scp in a POSIX shell")
class SCPTestCase(SSHTestCase):
    protocol = "scp"

    def test_write_keeps_permissions(self):
        path = self.write("run.sh", "echo\n")
        os.chmod(path, 0o750)
        self.service.write_bytes(self.uri(path), b"echo hi\n")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o750)
        with open(path, "rb") as f:
            self.assertEqual(f.read(), b"echo hi\n")


@unittest.skipIf(not HAVE_FTPD, "pyftpdlib is not installed")
class FTPTestCase(_Isolated):
    def setUp(self):
        super().setUp()
        self.server = remote_servers.FTPServer(self.home)
        self.service = remotefiles.RemoteService(servers_file=os.path.join(self.config, "servers.json"))

    def tearDown(self):
        self.service.clear_cache()
        self.server.stop()
        super().tearDown()

    def uri(self, path):
        return (f"ftp://{remote_servers.USER}:{remote_servers.PASSWORD}@127.0.0.1:"
                f"{self.server.port}{path}")

    def test_file_operations(self):
        self.write("a.txt", "one\n")
        os.mkdir(os.path.join(self.home, "sub"))
        connection = self.service.connection_for_uri(self.uri("/"))[0]
        self.assertEqual(connection.home(), "/")
        entries = {e.name: e for e in connection.list("/")}
        self.assertEqual(set(entries), {"a.txt", "sub"})
        self.assertTrue(entries["sub"].is_dir)
        self.assertEqual(eol.read_text(self.uri("/a.txt")), "one\n")
        eol.write_text(self.uri("/sub/b.txt"), "two\n")
        with open(os.path.join(self.home, "sub", "b.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "two\n")
        self.assertEqual([e.name for e in connection.list("/sub")], ["b.txt"])
        self.assertTrue(connection.stat("/sub/b.txt").is_file)
        self.assertIsNone(connection.stat("/sub/nope"))
        connection.rename("/sub/b.txt", "/sub/c.txt")
        connection.mkdir("/sub/d")
        self.assertEqual(sorted(os.listdir(os.path.join(self.home, "sub"))), ["c.txt", "d"])
        connection.remove_tree("/sub")
        self.assertFalse(os.path.exists(os.path.join(self.home, "sub")))

    def test_list_without_mlsd(self):
        self.write("a.txt", "one\n")
        connection = self.service.connection_for_uri(self.uri("/"))[0]
        connection._use_mlsd = False
        self.assertEqual([e.name for e in connection.list("/", refresh=True)], ["a.txt"])

    def test_wrong_password_cancelled(self):
        uri = f"ftp://{remote_servers.USER}:wrong@127.0.0.1:{self.server.port}/"
        with self.assertRaises(remotefiles.LoginCancelled):
            self.service.connection_for_uri(uri)


class LocationTestCase(unittest.TestCase):
    def test_site_with_alias(self):
        self.assertEqual(Location("ftp", alias="x", hostname="h").site(), "x")


if __name__ == "__main__":
    unittest.main()

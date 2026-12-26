"""Remote Subversion (qtedit/scc_backends/svn_remote.py, Komodo IDE's
remotesvn extension) and what it needs of remotefiles.py, the status
service, the controller and the prefs.

No host is ever contacted: the backend gets a runner that runs the
remote shell commands locally ("sftp://testhost/<path>" is the local
<path>), against a temporary file:// repository, with HOME in a
temporary directory (never the user's ~/.subversion). The SSH parts of
remotefiles.py are tested with fake channels and connections.
"""
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import remotefiles  # noqa: E402
from qtedit.scc_backends import base, svn_remote  # noqa: E402
from qtedit.scc_backends.svn_remote import SvnRemoteBackend  # noqa: E402

app = QApplication.instance() or QApplication([])

SCRATCH = "/tmp/claude-1000/s/224960078932/scratchpad"
HAVE_SVN = bool(shutil.which("svn")) and bool(shutil.which("svnadmin"))
SITE = "sftp://testhost"


def _scratch_dir():
    root = SCRATCH if os.path.isdir(os.path.dirname(SCRATCH)) else None
    if root:
        os.makedirs(root, exist_ok=True)
    return os.path.realpath(tempfile.mkdtemp(prefix="scc-svn-remote-", dir=root))


def uri(path):
    return base.remote_uri(SITE, path)


class LocalRunner:
    """The "server": runs the command with /bin/sh locally."""

    def __init__(self, env=None, fail=False):
        self.env = env
        self.fail = fail
        self.calls = []
        self.aborted = 0

    def __call__(self, site, command, input=None, on_output=None):
        self.calls.append((site, command, input))
        if self.fail:
            raise base.SCCError("Connection to testhost:22 timed out.")
        result = subprocess.run(["/bin/sh", "-c", command], input=input or b"", capture_output=True,
                                env=self.env)
        if on_output is not None and result.stdout:
            on_output(result.stdout)
        return result.returncode, result.stdout, result.stderr

    def abort(self):
        self.aborted += 1


class HelpersTest(unittest.TestCase):

    def test_path_helpers(self):
        self.assertTrue(base.is_remote("sftp://h/a"))
        self.assertEqual(base.split_remote("sftp://u@h:2222/a%20b/c"), ("sftp://u@h:2222", "/a b/c"))
        self.assertEqual(base.split_remote("scp://h"), ("scp://h", "/"))
        self.assertEqual(base.remote_uri("sftp://h", "/a b/~c"), "sftp://h/a%20b/~c")
        self.assertEqual(base.path_norm("sftp://h/a/./b/"), "sftp://h/a/b")
        self.assertEqual(base.path_norm("sftp://h"), "sftp://h/")
        self.assertEqual(base.path_dirname("sftp://h/a/b"), "sftp://h/a")
        self.assertEqual(base.path_dirname("sftp://h/a"), "sftp://h/")
        self.assertEqual(base.path_dirname("sftp://h/"), "sftp://h/")
        self.assertEqual(base.path_basename("sftp://h/a/b%20c"), "b c")
        self.assertEqual(base.path_join("sftp://h/a", "b", "c d"), "sftp://h/a/b/c%20d")
        self.assertTrue(base.path_under("sftp://h/a/b", "sftp://h/a"))
        self.assertTrue(base.path_under("sftp://h/a", "sftp://h/a/"))
        self.assertFalse(base.path_under("sftp://h/ab", "sftp://h/a"))
        self.assertFalse(base.path_under("/a/b", "sftp://h/a"))
        self.assertEqual(base.path_key("sftp://h/A/b/"), "sftp://h/A/b")
        self.assertEqual(base.path_dirname("/x/y"), "/x")

    def test_quote_path(self):
        self.assertEqual(svn_remote.quote_path("/a b"), "'/a b'")
        self.assertEqual(svn_remote.quote_path("~"), "~")
        self.assertEqual(svn_remote.quote_path("~/a b"), "~/'a b'")

    def test_handles(self):
        backend = SvnRemoteBackend(prefs=lambda: {}, runner=LocalRunner())
        self.assertTrue(backend.handles("sftp://h/a"))
        self.assertTrue(backend.handles("scp://h/a"))
        self.assertFalse(backend.handles("ftp://h/a"))
        self.assertFalse(backend.handles("/local/a"))
        self.assertIsNone(backend.get_root("/local/a"))
        self.assertEqual(backend.file_status("/local"), {})
        local = base.SCCBackend()
        self.assertTrue(local.handles("/a"))
        self.assertFalse(local.handles("sftp://h/a"))

    def test_groups(self):
        groups = SvnRemoteBackend._groups([uri("/w/a.txt"), uri("/w/b.txt"), uri("/w/sub"), "scp://o/x/y"])
        self.assertEqual(groups, {(SITE, "/w"): ["a.txt", "b.txt", "sub"], ("scp://o", "/x"): ["y"]})
        self.assertEqual(SvnRemoteBackend._common_folder(["/w/a/x", "/w/b/y"]), ("/w", ["a/x", "b/y"]))
        self.assertEqual(SvnRemoteBackend._common_folder(["/w"]), ("/", ["w"]))
        with self.assertRaises(base.SCCError):
            SvnRemoteBackend._groups(["/local"])


class PrefsAndValuesTest(unittest.TestCase):

    def setUp(self):
        self.prefs = {}
        self.runner = LocalRunner()
        self.backend = SvnRemoteBackend(prefs=lambda: self.prefs, runner=self.runner)

    def test_prefs(self):
        backend = self.backend
        self.assertEqual(backend.name, "svn_remote")
        self.assertEqual(backend.ranking_weight, 90)
        self.assertTrue(backend.enabled)
        self.assertEqual(backend.executable, "svn")
        self.assertEqual(backend.background_minutes, 15)
        self.assertFalse(backend.recursive)
        self.assertFalse(backend.check_on_activation)
        self.prefs.update({"svnremoteEnabled": False, "svnremoteExecutable": "/opt/svn/bin/svn",
                           "svnremoteBackgroundMinutes": 3, "svnremoteRecursive": True,
                           "svn_remoteEnabled": True})
        self.assertFalse(backend.enabled)
        self.assertEqual(backend.executable, "/opt/svn/bin/svn")
        self.assertEqual(backend.background_minutes, 3)
        self.assertTrue(backend.recursive)

    def test_functional_without_local_svn(self):
        # Komodo needed a local svn for remote Subversion.
        with mock.patch.object(base.SCCBackend, "find_executable", staticmethod(lambda command: None)):
            self.assertTrue(self.backend.is_functional)
            self.assertEqual(self.backend.reason_not_functional, "")

    def test_get_value(self):
        backend = self.backend
        for command in ("add", "commit", "diff", "history", "remove", "revert", "status", "update"):
            self.assertEqual(backend.get_value("supports_command", command), "Yes", command)
        for command in ("checkout", "push", "pull", "edit", "clone"):
            self.assertEqual(backend.get_value("supports_command", command), "", command)
        self.prefs["svnremote_uses_externaldiff"] = True
        self.assertEqual(backend.get_value("external_diff"), "")
        self.assertEqual(backend.get_value("cmdline_arg_for_diff_revision", "7"), "--revision 7")
        self.assertEqual(backend.get_value("get_checkout_command_line", "{}"), "")
        self.assertEqual(backend.get_value("repository_root", uri("/nowhere")), "")
        self.assertEqual(self.runner.calls, [])  # nothing run for the values
        self.assertEqual(backend.edit([uri("/w/a")]).output, "")
        with self.assertRaises(base.SCCError):
            backend.checkout("file:///r", "/tmp/x")

    def test_unreachable_server_left_alone(self):
        self.runner.fail = True
        self.assertIsNone(self.backend.get_root(uri("/w")))
        self.assertIsNone(self.backend.get_root(uri("/w/other")))
        self.assertEqual(len(self.runner.calls), 1)
        self.backend.clear_cache()
        self.assertIsNone(self.backend.get_root(uri("/w")))
        self.assertEqual(len(self.runner.calls), 2)
        with self.assertRaises(base.SCCError):
            self.backend.update([uri("/w/a.txt")])  # commands still try

    def test_abort(self):
        self.backend.abort()
        self.assertEqual(self.runner.aborted, 1)

    def test_shell_command_shape(self):
        runner = mock.Mock(return_value=(0, b"", b""))
        backend = SvnRemoteBackend(prefs=lambda: {"svnremoteExecutable": "my svn"}, runner=runner)
        backend.update([uri("/a b/it's.txt")])
        site, command, _input, _out = runner.call_args[0]
        self.assertEqual(site, SITE)
        self.assertTrue(command.startswith("sh -c "))
        script = subprocess.run(["/bin/sh", "-c", "printf %s " + command[len("sh -c "):]], capture_output=True,
                                text=True).stdout
        self.assertIn("cd '/a b' && ", script)
        self.assertIn("LC_MESSAGES=C", script)
        self.assertIn("'my svn' --non-interactive update -- 'it'\"'\"'s.txt'", script)


class RootTest(unittest.TestCase):
    """The working copy root, found by the shell loop (no svn needed)."""

    def setUp(self):
        self.tmp = _scratch_dir()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.runner = LocalRunner()
        self.backend = SvnRemoteBackend(prefs=lambda: {}, runner=self.runner)

    def test_roots(self):
        old = os.path.join(self.tmp, "old")
        os.makedirs(os.path.join(old, ".svn"))
        os.makedirs(os.path.join(old, "sub", ".svn"))
        os.makedirs(os.path.join(old, "sub", "deeper", ".svn"))
        self.assertEqual(self.backend.get_root(uri(os.path.join(old, "sub", "deeper", "f.txt"))), uri(old))
        new = os.path.join(self.tmp, "new dir")
        os.makedirs(os.path.join(new, ".svn"))
        open(os.path.join(new, ".svn", "wc.db"), "w").close()
        os.makedirs(os.path.join(new, "a", "b"))
        self.assertEqual(self.backend.get_root(uri(os.path.join(new, "a", "b"))), uri(new))
        self.assertIsNone(self.backend.get_root(uri(os.path.join(self.tmp, "elsewhere"))))
        self.assertEqual(self.backend.file_status(uri(os.path.join(self.tmp, "elsewhere"))), {})
        # Cached: asked once per folder.
        count = len(self.runner.calls)
        self.backend.get_root(uri(os.path.join(new, "a", "b")))
        self.assertEqual(len(self.runner.calls), count)
        self.assertEqual(self.backend.get_value("repository_root", uri(os.path.join(new, "a", "b"))), uri(new))

    def test_banner_and_shell_characters(self):
        nasty = os.path.join(self.tmp, "x'; touch pwned; '$(touch pwned2)")
        os.makedirs(os.path.join(nasty, ".svn"))
        open(os.path.join(nasty, ".svn", "wc.db"), "w").close()

        def chatty(site, command, input=None, on_output=None):
            code, out, err = self.runner(site, command, input, on_output)
            return code, b"Welcome to testhost!\n" + out, err
        backend = SvnRemoteBackend(prefs=lambda: {}, runner=chatty)
        self.assertEqual(backend.get_root(uri(nasty)), uri(nasty))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "pwned")))
        self.assertFalse(os.path.exists("pwned2"))


@unittest.skipUnless(HAVE_SVN, "svn and svnadmin are needed")
class RealSvnTest(unittest.TestCase):

    def setUp(self):
        self.tmp = _scratch_dir()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.home, "LANG": "C.UTF-8",
                    "LC_ALL": "C.UTF-8", "TMPDIR": os.path.join(self.tmp, "remote-tmp")}
        os.makedirs(self.env["TMPDIR"])
        repo = os.path.join(self.tmp, "repo")
        subprocess.run(["svnadmin", "create", repo], check=True, env=self.env)
        self.url = "file://" + repo
        self.wc = os.path.join(self.tmp, "w c")
        self.svn_cmd("checkout", self.url, self.wc, cwd=self.tmp)
        self.runner = LocalRunner(self.env)
        self.prefs = {}
        self.backend = SvnRemoteBackend(prefs=lambda: self.prefs, runner=self.runner)

    def svn_cmd(self, *args, cwd=None):
        result = subprocess.run(["svn", "--non-interactive"] + list(args), cwd=cwd or self.wc, env=self.env,
                                capture_output=True, text=True)
        if result.returncode != 0:
            raise AssertionError(f"svn {args}: {result.stderr}")
        return result.stdout

    def write(self, name, text, wc=None):
        path = os.path.join(wc or self.wc, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as stream:
            stream.write(text)
        return path

    def committed(self, name="a.txt", text="one\ntwo\n"):
        path = self.write(name, text)
        self.backend.add([uri(path)])
        self.backend.commit([uri(self.wc)], "add " + name)
        return path

    def test_add_commit_status_history(self):
        path = self.write("a.txt", "one\n")
        self.write("junk.txt", "junk\n")
        result = self.backend.add([uri(path)])
        self.assertIn("a.txt", result.output)
        info = self.backend.file_status(uri(self.wc))
        self.assertEqual(info[uri(path)]["sccAction"], "add")
        self.assertEqual(info[uri(path)]["sccType"], "svn_remote")
        self.assertNotIn(uri(os.path.join(self.wc, "junk.txt")), info)
        self.assertIn(uri(self.wc), info)
        status = self.backend.status([uri(self.wc)])
        self.assertEqual([(i.path, i.relative_path, i.status) for i in status],
                         [(uri(path), "a.txt", base.STATUS_ADDED)])
        self.assertEqual(self.backend.status_count([uri(self.wc)]), 1)
        message = "first commit\nwith two lines, \u00fcn\u00efcode; $(touch pwned) 'quoted'"
        result = self.backend.commit([uri(path)], message)
        self.assertEqual(result.revision, "1")
        self.assertIn("Committed revision 1.", result.output)
        self.assertEqual(os.listdir(self.env["TMPDIR"]), [])  # the message file is gone
        self.assertFalse(os.path.exists(os.path.join(self.wc, "pwned")))
        info = self.backend.file_status(uri(self.wc))[uri(path)]
        self.assertEqual((info["sccAction"], info["sccStatus"], info["sccOk"]), ("", "ok", 1))
        self.assertEqual(info["sccLocalRevision"], "1")
        self.assertNotEqual(info["sccRevDate"], "?")
        history = self.backend.history(uri(path))
        self.assertEqual([(h.version, h.message, h.path) for h in history], [("1", message, uri(path))])
        self.assertEqual(len(self.backend.history(uri(self.wc), limit=1)), 1)
        self.assertEqual(self.backend.cat(uri(path)), "one\n")

    def test_diff_revert_and_revisions(self):
        path = self.committed()
        with open(path, "a", encoding="utf-8") as stream:
            stream.write("three\n")
        diff = self.backend.diff([uri(path)])
        self.assertIn("Index: " + uri(path), diff)
        self.assertIn("+three", diff)
        self.assertEqual(self.backend.diff_relative(uri(self.wc), ["a.txt"]), diff)
        self.backend.commit([uri(path)], "three")
        revisions = self.backend.diff_revisions(uri(path), "1", uri(path), "2", uri(path))
        self.assertIn("+three", revisions)
        with open(path, "a", encoding="utf-8") as stream:
            stream.write("four\n")
        self.write("sub/new.txt", "x\n")
        self.backend.add([uri(os.path.join(self.wc, "sub", "new.txt"))])  # with its folder (--parents)
        self.assertEqual(self.backend.file_status(uri(self.wc))[uri(path)]["sccAction"], "edit")
        self.backend.revert([uri(self.wc)])  # the folder, recursively
        with open(path, encoding="utf-8") as stream:
            self.assertEqual(stream.read(), "one\ntwo\nthree\n")
        self.assertEqual(self.backend.status([uri(self.wc)], recursive=True), [])

    def test_remove_and_update(self):
        path = self.committed()
        other = os.path.join(self.tmp, "other")
        self.svn_cmd("checkout", self.url, other, cwd=self.tmp)
        self.write("b.txt", "b\n", other)
        self.svn_cmd("add", "b.txt", cwd=other)
        self.svn_cmd("commit", "-m", "b", cwd=other)
        forced = self.backend.file_status(uri(self.wc), forced=True)
        self.assertEqual(forced[uri(self.wc)]["sccNeedSync"], 1)
        output = []
        result = self.backend.update([uri(self.wc)], on_output=output.append)
        self.assertIn("b.txt", result.output)
        self.assertIn("b.txt", "".join(output))
        self.assertTrue(os.path.exists(os.path.join(self.wc, "b.txt")))
        self.backend.remove([uri(path)])
        self.assertEqual(self.backend.file_status(uri(self.wc))[uri(path)]["sccAction"], "delete")
        result = self.backend.commit([uri(path)], "gone")
        self.assertEqual(result.revision, "3")

    def test_recursive_and_errors(self):
        self.committed("sub/deep.txt", "d\n")
        flat = self.backend.file_status(uri(self.wc))
        self.assertNotIn(uri(os.path.join(self.wc, "sub", "deep.txt")), flat)
        deep = self.backend.file_status(uri(self.wc), recursive=True)
        self.assertIn(uri(os.path.join(self.wc, "sub", "deep.txt")), deep)
        with self.assertRaises(base.SCCError):
            self.backend.history(uri(os.path.join(self.wc, "missing.txt")))
        with self.assertRaises(base.SCCError):
            self.backend.add([uri(os.path.join(self.wc, "missing.txt"))])
        self.prefs["svnremoteExecutable"] = "no-such-svn"
        with self.assertRaises(base.SCCError):
            self.backend.update([uri(self.wc)])

    def test_commit_on_two_servers(self):
        first = self.write("a.txt", "a\n")
        self.backend.add([uri(first)])
        other = os.path.join(self.tmp, "other")
        self.svn_cmd("checkout", self.url, other, cwd=self.tmp)
        second = self.write("b.txt", "b\n", other)
        second_uri = base.remote_uri("scp://otherhost", second)
        self.backend.add([second_uri])
        self.runner.calls.clear()
        self.backend.commit([uri(first), second_uri], "both")
        self.assertEqual([c[0] for c in self.runner.calls], [SITE, "scp://otherhost"])

    def test_status_service_and_controller_helpers(self):
        """The status service checks remote folders with the backend that
        works on them; local backends are not asked about them."""
        from qtedit.scc_ui import controller, service as service_module
        path = self.committed()
        registry = list(base._registry.backends)
        self.addCleanup(lambda: base._registry.backends.__setitem__(slice(None), registry))
        base._registry.backends[:] = []
        local = mock.Mock(spec=base.SCCBackend, name="local")
        local.name, local.enabled, local.is_functional, local.ranking_weight = "fake", True, True, 0
        local.handles.side_effect = lambda p: not base.is_remote(p)
        base.register(local)
        base.register(self.backend)
        status = service_module.StatusService()
        self.addCleanup(status.deleteLater)
        status._background.stop()
        status._check(uri(self.wc), False)
        local.get_root.assert_not_called()
        info = status.info(uri(path), request=False)
        self.assertEqual(info["sccType"], "svn_remote")
        self.assertIs(status.backend_for(uri(path), request=False), self.backend)
        self.assertEqual(status.root_for(uri(path)), uri(self.wc))
        self.assertEqual(status.root_for(uri(path) + "/"), uri(self.wc))
        self.assertTrue(status.known(uri(path)))
        # The controller's helpers.
        self.assertTrue(controller.remote_handled(uri(path)))
        self.assertTrue(controller.usable(uri(path)))
        self.assertFalse(controller.remote_handled("ftp://h/x"))
        places = controller.places_status(info, self.backend, False)
        self.assertTrue(places["history"])
        self.assertFalse(places["add"])
        folder = controller.places_status(status.info(uri(self.wc), request=False), self.backend, True)
        self.assertTrue(folder["commit"] and folder["update"])
        self.assertEqual(self.backend.prefix + "DiffOptions", "svnremoteDiffOptions")
        # The activation check leaves remote folders alone.
        requested = []
        with mock.patch.object(status, "request", lambda d, forced=False: requested.append(d)):
            status.activation_check()
            self.assertEqual(requested, [])
            status._dirs[service_module.norm(uri(self.wc))].time -= 16 * 60
            status.background_check()
            self.assertEqual(requested, [service_module.norm(uri(self.wc))])
        status.stop()

    def test_controller_with_a_remote_file(self):
        """The current remote file is the SCC context: Compare File shows
        its diff, History of File and the Places menu work on it."""
        from PySide6.QtWidgets import QMenu, QWidget
        from qtedit.scc_ui import controller as controller_module, service as service_module
        path = self.committed()
        with open(path, "a", encoding="utf-8") as stream:
            stream.write("more\n")
        registry = list(base._registry.backends)
        self.addCleanup(lambda: base._registry.backends.__setitem__(slice(None), registry))
        base._registry.backends[:] = [self.backend]

        class Window(QWidget):
            def __init__(self):
                super().__init__()
                self.editor = mock.Mock(filepath=uri(path))
                self._places = None
                self.diffs = []

            def _editor(self):
                return self.editor

            def _all_code_editors(self):
                return []

            def scc_status_changed(self, directories):
                pass

            def show_diff_window(self, diff, title="Diff", message=None, cwd=None):
                self.diffs.append((diff, title, cwd))

        window = Window()
        self.addCleanup(window.deleteLater)
        controller = controller_module.SCCController(window)
        self.assertEqual(controller.current_file(), uri(path))
        service = service_module.service()
        service.refresh([uri(self.wc)], forced=True)
        self.assertTrue(service.wait())
        self.assertIs(controller.file_backend(), self.backend)
        self.assertEqual(controller.context_path(), uri(path))
        self.assertEqual(controller.repository_root(), uri(self.wc))
        self.assertTrue(controller.supports_command("cmd_SCCdiff_File"))
        self.assertTrue(controller.supports_command("cmd_SCCcommit"))
        self.assertFalse(controller.supports_command("cmd_SCCpush"))
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
        saved = (prefs.has_local("diffDisplayStyle"), prefs.get("diffDisplayStyle"))
        prefs.set("diffDisplayStyle", "diffwin")
        self.addCleanup(lambda: prefs.set("diffDisplayStyle", saved[1]) if saved[0]
                        else prefs.delete("diffDisplayStyle") if prefs.has_local("diffDisplayStyle") else None)
        done = []
        controller.diff(self.backend, [uri(path)], callback=lambda r, e: done.append(e))
        self.assertTrue(_wait_for(lambda: done))
        self.assertIsNone(done[0])
        diff, title, cwd = window.diffs[-1]
        self.assertIn("Index: " + uri(path), diff)
        self.assertEqual(title, "svn_remote diff: a.txt")
        self.assertEqual(cwd, uri(self.wc))
        menu = QMenu()
        self.addCleanup(menu.deleteLater)
        sub = controller.add_places_menu(menu, [uri(path)])
        enabled = {a.objectName().replace("placesContextMenu_sccButton", ""): a.isEnabled()
                   for a in sub.actions() if not a.isSeparator()}
        self.assertTrue(enabled["Diff"] and enabled["Commit"] and enabled["History"])
        self.assertFalse(enabled["Checkout"] or enabled["Clone"] or enabled["Add"])
        window.editor.filepath = "ftp://testhost" + path  # no backend for FTP
        self.assertIsNone(controller.current_file())


def _wait_for(predicate, timeout=20):
    import time
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            return False
        app.processEvents()
        time.sleep(0.01)
    return True


class FakeChannel:
    def __init__(self, out=b"", err=b"", status=0):
        self.out, self.err, self.status = bytearray(out), bytearray(err), status
        self.closed = False
        self.command = None
        self.sent = b""
        self.status_event = threading.Event()

    def exec_command(self, command):
        self.command = command

    def sendall(self, data):
        self.sent += data

    def shutdown_write(self):
        pass

    def settimeout(self, timeout):
        pass

    def recv_ready(self):
        return bool(self.out)

    def recv_stderr_ready(self):
        return bool(self.err)

    def recv(self, size):
        chunk, self.out[:] = bytes(self.out[:3]), self.out[3:]
        return chunk

    def recv_stderr(self, size):
        chunk, self.err[:] = bytes(self.err), b""
        return chunk

    def exit_status_ready(self):
        return not self.out and not self.err

    def recv_exit_status(self):
        return self.status

    def close(self):
        self.closed = True


class FakeTransport:
    def __init__(self, channel):
        self.channel = channel

    def open_session(self, timeout=None):
        return self.channel

    def is_active(self):
        return True


class RemoteFilesTest(unittest.TestCase):

    def connection(self, channel):
        location = remotefiles.Location(protocol="sftp", hostname="testhost", username="me")
        connection = remotefiles.SFTPConnection(location, remotefiles.NoUI())
        connection._transport = FakeTransport(channel)
        return connection

    def test_run_command(self):
        channel = FakeChannel(b"hello world", b"warning\n", 3)
        connection = self.connection(channel)
        chunks, channels = [], []
        status, out, err = connection.run_command("ls", data=b"input", on_output=chunks.append,
                                                  on_channel=channels.append)
        self.assertEqual((status, out, err), (3, b"hello world", b"warning\n"))
        self.assertEqual(b"".join(chunks), b"hello world")
        self.assertEqual((channel.command, channel.sent), ("ls", b"input"))
        self.assertEqual(channels, [channel])
        self.assertTrue(channel.closed)
        self.assertTrue(connection.is_open())

    def test_run_command_timeout(self):
        channel = FakeChannel()
        channel.exit_status_ready = lambda: False
        connection = self.connection(channel)
        with self.assertRaises(remotefiles.RemoteError):
            connection.run_command("sleep", timeout=0.1)
        self.assertTrue(channel.closed)

    def test_open_connection_and_cached_is_dir(self):
        service = remotefiles.RemoteService(servers_file=os.devnull)
        connection = self.connection(FakeChannel())
        service._connections[("sftp", "testhost", 22, "me")] = connection
        location = remotefiles.Location(protocol="sftp", hostname="testhost", username="me")
        self.assertIs(service.open_connection(location), connection)
        self.assertIsNone(service.open_connection(remotefiles.Location(protocol="sftp", hostname="other")))
        connection._list_cache["/w"] = (0, [remotefiles.RemoteInfo("sub", "/w/sub", mode=0o040755),
                                            remotefiles.RemoteInfo("a.txt", "/w/a.txt", mode=0o100644)])
        self.assertTrue(service.cached_is_dir("sftp://me@testhost/w"))
        self.assertTrue(service.cached_is_dir("sftp://me@testhost/w/sub"))
        self.assertFalse(service.cached_is_dir("sftp://me@testhost/w/a.txt"))
        self.assertIsNone(service.cached_is_dir("sftp://me@testhost/w/unknown/x"))
        self.assertIsNone(service.cached_is_dir("sftp://else@testhost/w/sub"))
        self.assertTrue(service.cached_is_dir("sftp://me@testhost/"))
        connection._transport = None
        self.assertIsNone(service.open_connection(location))

    def test_ssh_runner_uses_open_connection(self):
        service = remotefiles.RemoteService(servers_file=os.devnull)
        channel = FakeChannel(b"out")
        connection = self.connection(channel)
        service._connections[("sftp", "testhost", 22, "me")] = connection
        runner = svn_remote.SSHRunner()
        with mock.patch.object(remotefiles, "service", lambda: service):
            self.assertEqual(runner("sftp://me@testhost", "true"), (0, b"out", b""))
            self.assertEqual(runner._channels, set())
            with self.assertRaises(base.SCCError):
                runner("ftp://me@testhost", "true")
            # No open connection: its own, which never asks (NoUI); the
            # connection fails here without contacting anything.
            with mock.patch.object(remotefiles.RemoteService, "connect",
                                   side_effect=remotefiles.RemoteError("no route")) as connect:
                with self.assertRaises(base.SCCError):
                    runner("sftp://you@otherhost", "true")
                self.assertIsInstance(runner._service.ui, remotefiles.NoUI)
                connect.assert_called_once()


class PrefsPageTest(unittest.TestCase):

    def test_page(self):
        from qtedit import prefs_panels
        from qtedit.prefs import PrefSet
        from qtedit.scc_ui import prefs_ui
        prefs_ui.register()
        self.assertIs(prefs_panels.PANEL_SCRIPTS["remotesvn_options.xul"], prefs_ui.RemoteSvnPanelScript)
        tree = prefs_panels.load_ui()["tree"]
        scc = next(e for e in tree if e.get("id") == "sccItem")
        self.assertIn(prefs_ui.REMOTE_SVN_URL, [c["url"] for c in scc["children"]])
        for name in ("svnremoteEnabled", "svnremoteExecutable", "svnremoteBackgroundCheck",
                     "svnremoteBackgroundMinutes", "svnremoteRecursive", "svnremoteDiffOptions"):
            self.assertIn(name, prefs_panels.SUPPORTED_PREFS)
        prefs = PrefSet(PrefSet())
        prefs.set("svnremoteExecutable", "/usr/local/bin/svn")
        prefs.set("svnremoteBackgroundCheck", False)
        panel = prefs_panels.Panel(prefs_ui.REMOTE_SVN_URL)
        self.addCleanup(panel.deleteLater)
        panel.load(prefs)
        script = panel._script
        self.assertIsInstance(script, prefs_ui.RemoteSvnPanelScript)
        self.assertEqual(script.e("svnremoteExecutable").text(), "/usr/local/bin/svn")
        self.assertTrue(script.e("svnremoteEnabled").isChecked())
        self.assertFalse(script.e("svnremoteBackgroundMinutes").isEnabled())
        script.e("svnremoteBackgroundCheck").setChecked(True)
        self.assertTrue(script.e("svnremoteBackgroundMinutes").isEnabled())
        script.e("svnremoteEnabled").setChecked(False)
        self.assertFalse(script.e("svnremoteExecutable").isEnabled())
        with mock.patch.object(prefs_ui.RemoteSvnPanelScript, "is_functional",
                               staticmethod(lambda: (False, "the paramiko module (SSH) is not installed"))):
            script.update_not_functional()
            self.assertFalse(script.e("svnremoteEnabled").isEnabled())
            self.assertIn("paramiko", script.e("svnremoteNotFunctional").text())


if __name__ == "__main__":
    unittest.main()

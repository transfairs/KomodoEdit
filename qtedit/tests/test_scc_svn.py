"""The Subversion backend (qtedit/scc_backends/svn.py) against the real
svn client and a temporary file:// repository. svn runs with HOME in a
temporary directory (never the user's ~/.subversion), without network.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from qtedit.scc_backends import base, svn

SCRATCH = "/tmp/claude-1000/s/224960078932/scratchpad"
HAVE_SVN = bool(shutil.which("svn")) and bool(shutil.which("svnadmin"))


def _scratch_dir():
    root = SCRATCH if os.path.isdir(SCRATCH) else None
    return tempfile.mkdtemp(prefix="scc-svn-", dir=root)


STATUS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<status>
<target path=".">
<entry path=".">
<wc-status item="normal" revision="3" props="none">
<commit revision="3"><author>alice</author><date>2026-12-26T10:11:12.123456Z</date></commit>
</wc-status>
</entry>
<entry path="a.txt">
<wc-status item="modified" revision="3" props="none">
<commit revision="2"><author>bob</author><date>2026-12-25T08:00:00.000000Z</date></commit>
</wc-status>
<repos-status item="modified" props="none"/>
</entry>
<entry path="b.txt">
<wc-status item="normal" revision="3" props="modified">
<commit revision="1"><author>bob</author><date>2026-12-24T08:00:00.000000Z</date></commit>
</wc-status>
</entry>
<entry path="c.txt">
<wc-status item="conflicted" revision="3" props="none"/>
</entry>
<entry path="d.txt">
<wc-status item="normal" revision="3" props="none" tree-conflicted="true"/>
</entry>
<entry path="new.txt">
<wc-status item="added" revision="-1" props="none"/>
</entry>
<entry path="junk.txt">
<wc-status item="unversioned" props="none"/>
</entry>
<entry path="gone.txt">
<wc-status item="missing" revision="3" props="none"/>
</entry>
<against revision="4"/>
</target>
</status>
"""

LOG_XML = """<?xml version="1.0" encoding="UTF-8"?>
<log>
<logentry revision="2">
<author>bob</author>
<date>2026-12-25T08:00:00.000000Z</date>
<msg>Second
line two</msg>
</logentry>
<logentry revision="1">
<date>2026-12-24T08:00:00Z</date>
<msg></msg>
</logentry>
</log>
"""


class ParsingTest(unittest.TestCase):

    def test_status_xml(self):
        entries = {e["path"]: e for e in svn.parse_status_xml(STATUS_XML)}
        self.assertEqual(entries["a.txt"]["item"], "modified")
        self.assertEqual(entries["a.txt"]["commit_revision"], "2")
        self.assertEqual(entries["a.txt"]["commit_author"], "bob")
        self.assertTrue(svn.entry_needs_sync(entries["a.txt"]))
        self.assertFalse(svn.entry_needs_sync(entries["b.txt"]))
        self.assertEqual(svn.entry_status(entries["a.txt"]), base.STATUS_MODIFIED)
        self.assertEqual(svn.entry_status(entries["b.txt"]), base.STATUS_MODIFIED_PROPERTY)
        self.assertEqual(svn.entry_status(entries["c.txt"]), base.STATUS_CONFLICT)
        self.assertEqual(svn.entry_status(entries["d.txt"]), base.STATUS_CONFLICT)
        self.assertEqual(svn.entry_status(entries["new.txt"]), base.STATUS_ADDED)
        self.assertIsNone(svn.entry_status(entries["."]))
        self.assertIsNone(svn.entry_status(entries["junk.txt"]))
        self.assertEqual(svn.parse_status_xml(""), [])

    def test_scc_info(self):
        entries = {e["path"]: e for e in svn.parse_status_xml(STATUS_XML)}
        info = svn.entry_scc_info(entries["a.txt"])
        self.assertEqual(set(info), set(base.BASE_SCC_INFO))
        self.assertEqual(info["sccType"], "svn")
        self.assertEqual(info["sccDirType"], "svn")
        self.assertEqual(info["sccAction"], "edit")
        self.assertEqual(info["sccLocalRevision"], "2")
        self.assertEqual(info["sccDepotRevision"], "3")
        self.assertEqual((info["sccNeedSync"], info["sccSync"], info["sccOk"]), (1, 1, 0))
        self.assertTrue(info["sccRevDate"].startswith("2026-12-2"))
        normal = svn.entry_scc_info(entries["."])
        self.assertEqual((normal["sccAction"], normal["sccStatus"], normal["sccOk"]), ("", "ok", 1))
        self.assertEqual(svn.entry_scc_info(entries["b.txt"])["sccAction"], "edit")
        conflict = svn.entry_scc_info(entries["c.txt"])
        self.assertEqual((conflict["sccAction"], conflict["sccConflict"]), ("conflict", 1))
        self.assertEqual(conflict["sccLocalRevision"], "?")
        self.assertEqual(svn.entry_scc_info(entries["d.txt"])["sccConflict"], 1)
        self.assertEqual(svn.entry_scc_info(entries["new.txt"])["sccAction"], "add")
        self.assertEqual(svn.entry_scc_info(entries["gone.txt"])["sccAction"], "incomplete")

    def test_log_xml(self):
        history = svn.parse_log_xml(LOG_XML)
        self.assertEqual([h["revision"] for h in history], ["2", "1"])
        self.assertEqual(history[0]["message"], "Second\nline two")
        self.assertEqual(history[1]["author"], "")
        # Day and month names follow the locale (Qt sets it from the system).
        self.assertRegex(history[0]["date"], r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4} \(\w+, ")

    def test_bad_xml(self):
        with self.assertRaises(base.SCCError):
            svn.parse_log_xml("<log><logentry")

    def test_helpers(self):
        self.assertEqual(svn.target("a@b.txt"), "a@b.txt@")
        self.assertEqual(svn.target("a.txt"), "a.txt")
        self.assertEqual(svn.split_options('--revision 3  -m "a b"'), ["--revision", "3", "-m", "a b"])
        self.assertEqual(svn.split_options(["-r", 2]), ["-r", "2"])
        self.assertEqual(svn.split_options(""), [])
        self.assertEqual(svn.clean_checkout_url("svn co http://x/repo/trunk extra"), "http://x/repo/trunk")
        self.assertEqual(svn.clean_checkout_url("checkout file:///r"), "file:///r")
        self.assertEqual(svn.clean_checkout_url("nocolon"), "nocolon")
        self.assertEqual(svn.local_path("file:///tmp/a%20b"), "/tmp/a b")
        self.assertEqual(svn.local_path("/tmp/x"), "/tmp/x")
        self.assertEqual(svn.format_date(""), "")
        self.assertEqual(svn.format_date("garbage"), "garbage")


class GetValueTest(unittest.TestCase):

    def setUp(self):
        self.prefs = {"svnExecutable": "/usr/bin/svn"}
        self.backend = svn.SvnBackend(prefs=lambda: self.prefs)

    def test_values(self):
        b = self.backend
        self.assertEqual(b.get_value("supports_command", "commit"), "Yes")
        self.assertEqual(b.get_value("supports_command", "push"), "")
        self.assertEqual(b.get_value("cmdline_arg_for_diff_revision", "12"), "--revision 12")
        self.assertEqual(b.get_value("supports_checkout_url", "svn://host/repo"), "Yes")
        self.assertEqual(b.get_value("supports_checkout_url", "git://host/repo"), "")
        self.assertEqual(b.get_value("external_diff"), "")
        self.prefs["svn_uses_externaldiff"] = True
        self.assertEqual(b.get_value("external_diff"), "1")
        line = b.get_value("get_checkout_command_line", json.dumps({
            "repositoryURL": "svn co http://host/repo/trunk", "locationURL": "file:///tmp/my%20wc",
            "options": "--revision 5 --ignore-externals"}))
        self.assertEqual(line, "/usr/bin/svn checkout --revision 5 --ignore-externals http://host/repo/trunk "
                               "'/tmp/my wc'")
        self.assertEqual(b.get_value("get_checkout_command_line", "{not json"), "")
        # Komodo raised UnboundLocalError here.
        self.assertIn("nocolon", b.get_value("get_checkout_command_line", json.dumps(
            {"repositoryURL": "nocolon", "locationURL": "/tmp/x"})))

    def test_register(self):
        registered = svn.register()
        self.assertIs(base.backend("svn"), registered)
        self.assertEqual(registered.ranking_weight, 30)

    def test_roots_without_svn(self):
        tmp = _scratch_dir()
        try:
            old = os.path.join(tmp, "old")
            os.makedirs(os.path.join(old, ".svn"))
            os.makedirs(os.path.join(old, "sub", ".svn"))
            os.makedirs(os.path.join(old, "sub", "deeper", ".svn"))
            self.assertEqual(self.backend.get_root(os.path.join(old, "sub", "deeper", "f.txt")), old)
            new = os.path.join(tmp, "new")
            os.makedirs(os.path.join(new, ".svn"))
            open(os.path.join(new, ".svn", "wc.db"), "w").close()
            os.makedirs(os.path.join(new, "a", "b"))
            self.assertEqual(self.backend.get_root(os.path.join(new, "a", "b")), new)
            self.assertIsNone(self.backend.get_root(os.path.join(tmp, "elsewhere")))
            self.assertEqual(self.backend.get_value("repository_root", os.path.join(new, "a")), new)
            self.assertEqual(self.backend.file_status(os.path.join(tmp, "elsewhere")), {})
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


@unittest.skipUnless(HAVE_SVN, "svn and svnadmin are needed")
class RealSvnTest(unittest.TestCase):

    def setUp(self):
        self.tmp = _scratch_dir()
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.home, "LANG": "C.UTF-8",
                    "LC_ALL": "C.UTF-8"}
        patcher = mock.patch.object(base, "user_env", lambda: dict(self.env))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        repo = os.path.join(self.tmp, "repo")
        subprocess.run(["svnadmin", "create", repo], check=True, env=self.env)
        self.url = "file://" + repo
        self.prefs = {}
        self.svn = svn.SvnBackend(prefs=lambda: self.prefs)
        self.wc = os.path.join(self.tmp, "wc")
        output = []
        self.svn.checkout(self.url, self.wc, on_output=output.append)
        self.assertIn("Checked out revision 0", "".join(output))

    def write(self, name, text, wc=None):
        path = os.path.join(wc or self.wc, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as stream:
            stream.write(text)
        return path

    def committed_file(self, name="a.txt", text="one\ntwo\n"):
        path = self.write(name, text)
        self.svn.add([path])
        self.svn.commit([self.wc], "add " + name)
        return path

    def test_root_and_controlled(self):
        sub = os.path.join(self.wc, "sub")
        os.makedirs(sub)
        self.assertTrue(self.svn.is_functional)
        self.assertEqual(self.svn.get_root(sub), self.wc)
        self.assertTrue(self.svn.is_controlled(os.path.join(sub, "x.txt")))
        self.assertFalse(self.svn.is_controlled(self.tmp))
        self.assertEqual(self.svn.file_status(self.tmp), {})

    def test_add_commit_and_file_status(self):
        path = self.write("a.txt", "one\n")
        self.write("junk.txt", "junk\n")
        result = self.svn.add([path])
        self.assertIn("a.txt", result.output)
        info = self.svn.file_status(self.wc)
        self.assertEqual(info[path]["sccAction"], "add")
        self.assertNotIn(os.path.join(self.wc, "junk.txt"), info)
        self.assertIn(self.wc, info)  # the directory itself
        self.assertEqual([i.status for i in self.svn.status([self.wc])], [base.STATUS_ADDED])
        result = self.svn.commit([path], "first commit\nwith two lines, ünïcode")
        self.assertEqual(result.revision, "1")
        self.assertIn("Committed revision 1.", result.output)
        info = self.svn.file_status(self.wc)[path]
        self.assertEqual(info["sccType"], "svn")
        self.assertEqual((info["sccAction"], info["sccStatus"], info["sccOk"]), ("", "ok", 1))
        self.assertEqual(info["sccLocalRevision"], "1")
        self.assertNotEqual(info["sccRevDate"], "?")
        history = self.svn.history(path)
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0].version, "1")
        self.assertEqual(history[0].message, "first commit\nwith two lines, ünïcode")
        self.assertEqual(history[0].path, path)

    def test_modify_diff_revert(self):
        path = self.committed_file()
        self.write("a.txt", "one\nTWO\n")
        self.assertEqual(self.svn.file_status(self.wc)[path]["sccAction"], "edit")
        items = self.svn.status([path])
        self.assertEqual([(i.path, i.status, i.relative_path) for i in items],
                         [(path, base.STATUS_MODIFIED, "a.txt")])
        self.assertEqual(self.svn.status_count([self.wc]), 1)
        diff = self.svn.diff([path])
        self.assertIn("Index: " + path, diff)
        self.assertIn("+TWO", diff)
        diff = self.svn.diff([self.wc])
        self.assertIn("Index: " + path, diff)
        self.assertEqual(self.svn.cat(path), "one\ntwo\n")
        self.svn.revert([path])
        with open(path, encoding="utf-8") as stream:
            self.assertEqual(stream.read(), "one\ntwo\n")
        self.assertEqual(self.svn.diff([path]), "")

    def test_revert_directory(self):
        path = self.committed_file("sub/a.txt")
        self.write("sub/a.txt", "changed\n")
        self.svn.revert([os.path.join(self.wc, "sub")])
        self.assertEqual(self.svn.status([self.wc], recursive=True), [])
        self.assertEqual(self.svn.file_status(os.path.dirname(path))[path]["sccAction"], "")

    def test_diff_revisions_and_history_limit(self):
        path = self.committed_file()
        self.write("a.txt", "one\nthree\n")
        self.svn.commit([path], "second")
        diff = self.svn.diff_revisions(path, "1", path, "2", path)
        self.assertIn("-two", diff)
        self.assertIn("+three", diff)
        self.assertEqual(len(self.svn.history(path, limit=1)), 1)
        self.assertEqual([h.version for h in self.svn.history(path)], ["2", "1"])
        self.assertEqual([h.version for h in self.svn.history(path, "-r 1:2")], ["1", "2"])
        self.assertEqual(self.svn.cat(path, "-r 1"), "one\ntwo\n")

    def test_remove(self):
        path = self.committed_file()
        self.svn.remove([path])
        self.assertFalse(os.path.exists(path))
        self.assertEqual(self.svn.file_status(self.wc)[path]["sccAction"], "delete")
        self.assertEqual([i.status for i in self.svn.status([self.wc])], [base.STATUS_DELETED])
        self.assertIn("Committed revision 2.", self.svn.commit([self.wc], "rm").output)

    def test_remove_modified_needs_force(self):
        path = self.committed_file()
        self.write("a.txt", "changed\n")
        with self.assertRaises(base.SCCError):
            self.svn.remove([path])
        self.svn.remove([path], force=True)
        self.assertFalse(os.path.exists(path))

    def test_update_out_of_date_and_conflict(self):
        path = self.committed_file()
        wc2 = os.path.join(self.tmp, "wc2")
        self.svn.checkout(self.url, wc2)
        other = os.path.join(wc2, "a.txt")
        self.write("a.txt", "one\nother\n", wc=wc2)
        self.svn.commit([other], "from wc2")
        # Without contacting the server the file looks up to date ...
        self.assertEqual(self.svn.file_status(self.wc)[path]["sccNeedSync"], 0)
        # ... a forced check asks the server.
        info = self.svn.file_status(self.wc, forced=True)[path]
        self.assertEqual((info["sccNeedSync"], info["sccSync"], info["sccOk"]), (1, 1, 0))
        self.write("a.txt", "one\nmine\n")
        items = self.svn.status([self.wc])
        self.assertEqual([(i.status, i.is_out_of_sync) for i in items], [(base.STATUS_MODIFIED, True)])
        output = []
        self.svn.update([path], "--accept postpone", on_output=output.append)
        self.assertIn("C", "".join(output))
        info = self.svn.file_status(self.wc)[path]
        self.assertEqual((info["sccAction"], info["sccConflict"]), ("conflict", 1))
        self.assertIn(base.STATUS_CONFLICT, [i.status for i in self.svn.status([path])])

    def test_update_directory(self):
        self.committed_file()
        wc2 = os.path.join(self.tmp, "wc2")
        self.svn.checkout(self.url, wc2)
        self.write("b.txt", "b\n")
        b = os.path.join(self.wc, "b.txt")
        self.svn.add([b])
        self.svn.commit([b], "b")
        result = self.svn.update([wc2])
        self.assertIn("Updated to revision 2", result.output)
        self.assertTrue(os.path.exists(os.path.join(wc2, "b.txt")))

    def test_recursive_file_status_and_properties(self):
        path = self.committed_file("sub/deep/a.txt")
        subprocess.run(["svn", "--non-interactive", "propset", "color", "red", path], check=True, env=self.env,
                       stdout=subprocess.DEVNULL)
        flat = self.svn.file_status(self.wc)
        self.assertNotIn(path, flat)
        deep = self.svn.file_status(self.wc, recursive=True)
        self.assertEqual(deep[path]["sccAction"], "edit")
        self.assertEqual([i.status for i in self.svn.status([path])], [base.STATUS_MODIFIED_PROPERTY])

    def test_at_sign_in_names(self):
        path = self.write("me@home.txt", "x\n")
        self.svn.add([path])
        self.assertEqual(self.svn.file_status(self.wc)[path]["sccAction"], "add")
        self.svn.commit([path], "at")
        self.assertEqual(self.svn.history(path)[0].version, "1")

    def test_symlinked_directory(self):
        path = self.committed_file()
        link = os.path.join(self.tmp, "link")
        os.symlink(self.wc, link)
        info = self.svn.file_status(link)
        self.assertIn(os.path.join(link, "a.txt"), info)
        self.assertNotIn(path, info)

    def test_errors(self):
        with self.assertRaises(base.SCCError):
            self.svn.history(os.path.join(self.wc, "missing.txt"))
        with self.assertRaises(base.SCCError):
            self.svn.add([os.path.join(self.tmp, "outside.txt")])


if __name__ == "__main__":
    unittest.main()

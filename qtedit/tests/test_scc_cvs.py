"""The CVS backend (qtedit/scc_backends/cvs.py): the parsers with captured
cvs output, the command lines with run() patched, and (when cvs is
installed) the real tool against a local repository.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from qtedit.scc_backends import base, cvs

SCRATCH = "/tmp/claude-1000/s/224960078932/scratchpad"


def _scratch_dir():
    return tempfile.mkdtemp(prefix="scc-cvs-", dir=SCRATCH if os.path.isdir(SCRATCH) else None)


STATUS_OUTPUT = """\
===================================================================
File: a.txt            \tStatus: Up-to-date

   Working revision:\t1.2\tMon Dec 25 08:00:00 2006
   Repository revision:\t1.2\t/cvsroot/proj/a.txt,v
   Commit Identifier:\t1004583C0B1F2A3B
   Sticky Tag:\t\t(none)
   Sticky Date:\t\t(none)
   Sticky Options:\t(none)

===================================================================
File: b.txt            \tStatus: Locally Modified

   Working revision:\t1.1\tMon Dec 25 08:00:00 2006
   Repository revision:\t1.1\t/cvsroot/proj/b.txt,v
   Sticky Tag:\t\tREL_1 (branch: 1.1.2)
   Sticky Date:\t\t(none)
   Sticky Options:\t-kb

===================================================================
File: no file gone.py  \tStatus: Locally Removed

   Working revision:\t-1.1.1.1\tThu Jul 11 19:24:37 2002
   Repository revision:\t1.1.1.1\t/cvsroot/proj/gone.py,v
   Sticky Tag:\t\t(none)
   Sticky Date:\t\t(none)
   Sticky Options:\t(none)

===================================================================
File: new.idl          \tStatus: Locally Added

   Working revision:\tNew file!
   Repository revision:\tNo revision control file
   Sticky Tag:\t\t(none)
   Sticky Date:\t\t(none)
   Sticky Options:\t(none)

===================================================================
File: c.txt            \tStatus: Needs Patch

   Working revision:\t1.3\tMon Dec 25 08:00:00 2006
   Repository revision:\t1.4\t/cvsroot/proj/sub/c.txt,v
   Sticky Tag:\t\t(none)
   Sticky Date:\t\t(none)
   Sticky Options:\t(none)

===================================================================
File: d.txt            \tStatus: Needs Merge

   Working revision:\t1.3\tMon Dec 25 08:00:00 2006
   Repository revision:\t1.4\t/cvsroot/proj/sub/d.txt,v
   Sticky Tag:\t\t(none)
   Sticky Date:\t\t(none)
   Sticky Options:\t(none)

===================================================================
File: e.txt            \tStatus: File had conflicts on merge

   Working revision:\t1.4\tResult of merge
   Repository revision:\t1.4\t/cvsroot/proj/e.txt,v
   Sticky Tag:\t\t(none)
   Sticky Date:\t\t(none)
   Sticky Options:\t(none)

===================================================================
File: old.txt          \tStatus: Up-to-date

   Working revision:\t1.1.2.1\tMon Dec 25 08:00:00 2006
   Repository revision:\t1.1.2.1\te:\\cvsroot/proj/Attic/old.txt,v
   Sticky Tag:\t\tREL_1 (branch: 1.1.2)
   Sticky Date:\t\t(none)
   Sticky Options:\t(none)

===================================================================
File: stray.txt        \tStatus: Unknown

   Working revision:\tNo entry for stray.txt
   Repository revision:\tNo revision control file

"""

LOG_OUTPUT = """
RCS file: /cvsroot/pydes/pyDes/README.txt,v
Working file: README.txt
head: 1.3
branch:
locks: strict
access list:
symbolic names:
\tREL_1: 1.2
keyword substitution: kv
total revisions: 3;\tselected revisions: 3
description:
----------------------------
revision 1.3
date: 2006-01-02 10:00:00 +0000;  author: alice;  state: Exp;  lines: +1 -1;  commitid: 10043B9D;
Multi line
message here
----------------------------
revision 1.2
date: 2005/09/13 17:25:46;  author: twhiteman;  state: Exp;  lines: +3 -3
branches:  1.2.2;
Version 1.2 - Fix Triple DES CCB mode.
----------------------------
revision 1.1
date: 2005/08/29 17:37:01;  author: twhiteman;  state: dead;
Initial creation.
=============================================================================
"""

UPDATE_STDOUT = "U a.txt\nP sub/b.txt\nM c.txt\nC d.txt\n? junk.txt\nnoise line\n"
UPDATE_STDERR = ("cvs update: Updating .\ncvs update: `old.txt' is no longer in the repository\n"
                 "cvs server: other.txt is no longer in the repository\n")


class ParsingTest(unittest.TestCase):

    def test_parse_root(self):
        root = cvs.parse_root(":pserver:anon:secret@cvs.example.org:/cvsroot/proj")
        self.assertEqual((root["method"], root["user"], root["password"], root["host"], root["path"]),
                         ("pserver", "anon", "secret", "cvs.example.org", "/cvsroot/proj"))
        root = cvs.parse_root(":ext:me@host:2401/var/cvs")
        self.assertEqual((root["method"], root["host"], root["port"], root["path"]),
                         ("ext", "host", "2401", "/var/cvs"))
        self.assertEqual(cvs.parse_root("/local/cvsroot")["path"], "/local/cvsroot")
        self.assertEqual(cvs.parse_root("/local/cvsroot")["method"], "local")
        self.assertEqual(cvs.parse_root(":local:C:\\cvs")["path"], "C:\\cvs")
        self.assertEqual(cvs.parse_root("me@host:/r")["path"], "/r")

    def test_parse_status(self):
        entries = {e["filename"]: e for e in cvs.parse_status(STATUS_OUTPUT)}
        self.assertEqual(len(entries), 9)
        a = entries["a.txt"]
        self.assertEqual((a["status"], a["rev"], a["rrev"], a["rpath"]),
                         ("Up-to-date", "1.2", "1.2", "/cvsroot/proj/a.txt"))
        # Komodo's fixed-order regex read the commit id as the sticky tag.
        self.assertEqual((a["commitid"], a["stickytag"], a["stickyoptions"]), ("1004583C0B1F2A3B", "(none)", "(none)"))
        self.assertEqual(entries["b.txt"]["stickytag"], "REL_1 (branch: 1.1.2)")
        self.assertEqual(entries["b.txt"]["stickyoptions"], "-kb")
        self.assertEqual(entries["gone.py"]["rev"], "-1.1.1.1")
        self.assertEqual((entries["new.idl"]["rev"], entries["new.idl"]["revdate"], entries["new.idl"]["rpath"]),
                         ("", "New file!", ""))
        self.assertEqual(entries["old.txt"]["rpath"], "e:/cvsroot/proj/Attic/old.txt")
        self.assertEqual(entries["stray.txt"]["status"], "Unknown")
        self.assertEqual(cvs.parse_status(""), [])

    def test_classify(self):
        entries = {e["filename"]: e for e in cvs.parse_status(STATUS_OUTPUT)}

        def c(name):
            return cvs.classify(entries[name])
        self.assertEqual(c("a.txt"), ("", None, False, False))
        self.assertEqual(c("b.txt"), ("edit", base.STATUS_MODIFIED, False, False))
        self.assertEqual(c("gone.py"), ("delete", base.STATUS_DELETED, False, False))
        self.assertEqual(c("new.idl"), ("add", base.STATUS_ADDED, False, False))
        self.assertEqual(c("c.txt"), ("", None, True, False))
        self.assertEqual(c("d.txt"), ("edit", base.STATUS_MODIFIED, True, False))
        self.assertEqual(c("e.txt"), ("conflict", base.STATUS_CONFLICT, False, True))
        zero = dict(entries["a.txt"], rev="0", status="Up-to-date")
        self.assertEqual(cvs.classify(zero)[0], "add")

    def test_scc_info(self):
        entries = {e["filename"]: e for e in cvs.parse_status(STATUS_OUTPUT)}
        info = cvs.entry_scc_info(entries["c.txt"])
        self.assertEqual(set(info), set(base.BASE_SCC_INFO))
        self.assertEqual((info["sccType"], info["sccDirType"]), ("cvs", "cvs"))
        self.assertEqual((info["sccLocalRevision"], info["sccDepotRevision"]), ("1.3", "1.4"))
        self.assertEqual((info["sccNeedSync"], info["sccSync"], info["sccOk"]), (1, 1, 0))
        self.assertEqual(info["sccStatus"], "Needs Patch")
        self.assertEqual(info["sccRevDate"], "Mon Dec 25 08:00:00 2006")
        ok = cvs.entry_scc_info(entries["a.txt"])
        self.assertEqual((ok["sccAction"], ok["sccOk"], ok["sccNeedSync"]), ("", 1, 0))
        self.assertEqual(cvs.entry_scc_info(entries["e.txt"])["sccConflict"], 1)

    def test_parse_log(self):
        files = cvs.parse_log(LOG_OUTPUT)
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0]["working_file"], "README.txt")
        self.assertEqual(files[0]["head"], "1.3")
        revs = files[0]["revisions"]
        self.assertEqual([r["revision"] for r in revs], ["1.3", "1.2", "1.1"])
        self.assertEqual(revs[0]["message"], "Multi line\nmessage here")
        self.assertEqual(revs[0]["date"], "2006-01-02 10:00:00 +0000")
        self.assertEqual(revs[0]["commitid"], "10043B9D")
        self.assertEqual(revs[1]["message"], "Version 1.2 - Fix Triple DES CCB mode.")
        self.assertEqual((revs[1]["author"], revs[1]["state"], revs[1]["lines"]), ("twhiteman", "Exp", "+3 -3"))
        self.assertEqual(revs[2]["state"], "dead")
        self.assertEqual(cvs.parse_log(""), [])

    def test_parse_update_output(self):
        items = cvs.parse_update_output(UPDATE_STDOUT, UPDATE_STDERR)
        self.assertEqual([(i["status"], i["file"]) for i in items],
                         [("U", "a.txt"), ("P", "sub/b.txt"), ("M", "c.txt"), ("C", "d.txt"), ("?", "junk.txt"),
                          ("D", "old.txt"), ("D", "other.txt")])

    def test_checkout_options(self):
        parse = cvs.CvsBackend.parse_checkout_options
        self.assertEqual(parse('--module proj -r REL_1 -D "2006-01-01 12:00" --export'),
                         (["proj"], "REL_1", "2006-01-01 12:00", True))
        self.assertEqual(parse("--module -dproj --module=other -rTAG"), (["proj", "other"], "TAG", None, False))
        self.assertEqual(parse(""), ([], None, None, False))


class FakeRunMixin:

    def setUp(self):
        self.tmp = _scratch_dir()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.calls = []
        self.replies = []
        self.backend = cvs.CvsBackend(prefs=lambda: {"cvsExecutable": "/usr/bin/cvs"})
        patcher = mock.patch.object(self.backend, "run", self.fake_run)
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake_run(self, args, cwd=None, input=None, env=None, on_output=None, check=True):
        self.calls.append((list(args), cwd))
        stdout, stderr, code = self.replies.pop(0) if self.replies else ("", "", 0)
        if on_output and stdout:
            on_output(stdout)
        if check and code:
            raise base.SCCError(stderr, stdout, stderr)
        return base.Result(output=stdout + stderr, code=code, stdout=stdout, stderr=stderr)

    def make_checkout(self, name="wc", repository="proj", root="/cvsroot", entries=()):
        directory = os.path.join(self.tmp, name)
        os.makedirs(os.path.join(directory, "CVS"), exist_ok=True)
        with open(os.path.join(directory, "CVS", "Repository"), "w") as stream:
            stream.write(repository + "\n")
        with open(os.path.join(directory, "CVS", "Root"), "w") as stream:
            stream.write(root + "\n")
        with open(os.path.join(directory, "CVS", "Entries"), "w") as stream:
            for line in entries:
                stream.write(line + "\n")
            stream.write("D\n")
        return directory


class CommandLineTest(FakeRunMixin, unittest.TestCase):

    def test_root(self):
        wc = self.make_checkout()
        sub = self.make_checkout("wc/sub", "proj/sub")
        os.makedirs(os.path.join(sub, "plain"))
        self.assertEqual(self.backend.get_root(os.path.join(sub, "f.txt")), wc)
        self.assertEqual(self.backend.get_root(os.path.join(sub, "plain")), wc)
        self.assertIsNone(self.backend.get_root(self.tmp))
        self.assertEqual(self.backend.repository_base(sub), "/cvsroot/proj/sub")
        self.assertTrue(self.backend.is_controlled(os.path.join(wc, "x")))
        self.assertEqual(self.backend.file_status(self.tmp), {})

    def test_file_status_paths(self):
        wc = self.make_checkout(root=":pserver:me@host:/cvsroot", entries=["/new.idl/0/dummy timestamp//"])
        self.replies = [(STATUS_OUTPUT, "cvs status: Examining .\n", 0)]
        info = self.backend.file_status(wc)
        self.assertEqual(self.calls, [(["status", "-l"], wc)])
        self.assertEqual(info[os.path.join(wc, "a.txt")]["sccAction"], "")
        self.assertEqual(info[os.path.join(wc, "gone.py")]["sccAction"], "delete")
        self.assertEqual(info[os.path.join(wc, "new.idl")]["sccAction"], "add")
        self.assertEqual(info[os.path.join(wc, "sub", "c.txt")]["sccNeedSync"], 1)
        # Attic and a drive letter in the repository path.
        self.assertIn(os.path.join(wc, "old.txt"), info)
        self.assertNotIn(os.path.join(wc, "stray.txt"), info)

    def test_recursive_added_file_in_subdirectory(self):
        wc = self.make_checkout()
        self.make_checkout("wc/sub", "proj/sub", entries=["/new.idl/0/Initial new.idl//"])
        self.replies = [(STATUS_OUTPUT, "", 0)]
        info = self.backend.file_status(wc, recursive=True)
        self.assertEqual(self.calls[0][0], ["status", "-R"])
        self.assertEqual(info[os.path.join(wc, "sub", "new.idl")]["sccAction"], "add")

    def test_status(self):
        wc = self.make_checkout()
        self.replies = [(STATUS_OUTPUT, "", 0)]
        items = self.backend.status([os.path.join(wc, "b.txt"), os.path.join(wc, "e.txt")])
        self.assertEqual(self.calls, [(["status", "-l", "b.txt", "e.txt"], wc)])
        by_name = {i.relative_path: i for i in items}
        self.assertEqual(by_name["b.txt"].status, base.STATUS_MODIFIED)
        self.assertEqual(by_name[os.path.join("sub", "d.txt")].is_out_of_sync, True)
        self.assertEqual(by_name["e.txt"].status, base.STATUS_CONFLICT)
        self.assertNotIn("a.txt", by_name)
        self.replies = [(STATUS_OUTPUT, "", 0)]
        self.backend.status([wc], recursive=True)
        self.assertEqual(self.calls[-1], (["status", "-R", "."], wc))

    def test_add_commit_remove_update(self):
        wc = self.make_checkout()
        a, b = os.path.join(wc, "a.txt"), os.path.join(wc, "-b.txt")
        self.backend.add([a, b], mode="b", message="new files")
        self.assertEqual(self.calls[-1], (["add", "-kb", "-m", "new files", "a.txt", "./-b.txt"], wc))
        self.replies = [("", "Checking in a.txt;\n/cvsroot/proj/a.txt,v  <--  a.txt\n"
                             "new revision: 1.2; previous revision: 1.1\ndone\n", 0)]
        result = self.backend.commit([a], "the message", "-f")
        argv, cwd = self.calls[-1]
        self.assertEqual((argv[0], argv[1], argv[3:], cwd), ("commit", "-F", ["-f", "a.txt"], wc))
        self.assertFalse(os.path.exists(argv[2]))  # the message file is gone
        self.assertEqual(result.revision, "1.2")
        self.backend.remove([a], force=True)
        self.assertEqual(self.calls[-1], (["remove", "-f", "-l", "a.txt"], wc))
        self.backend.remove([wc], recursive=True)
        self.assertEqual(self.calls[-1], (["remove", "-R"], wc))
        self.replies = [(UPDATE_STDOUT, UPDATE_STDERR, 0)]
        seen = []
        result = self.backend.update([wc], "-dP", on_output=seen.append)
        self.assertEqual(self.calls[-1], (["update", "-dP"], wc))
        self.assertIn("U a.txt " + os.path.join(wc, "a.txt"), result.output)
        self.assertIn("cvs update: Updating .", result.output)
        self.assertTrue(seen)

    def test_diff(self):
        wc = self.make_checkout()
        self.replies = [("Index: a.txt\n===\n-x\n+y\n", "cvs diff: Diffing .\n", 1)]
        diff = self.backend.diff([os.path.join(wc, "a.txt")], "-u")
        self.assertEqual(self.calls[-1], (["diff", "-u", "a.txt"], wc))
        self.assertTrue(diff.startswith("Index: " + os.path.join(wc, "a.txt")))
        # No changes: cvs's "Diffing ." notice is no error (Komodo raised it).
        self.replies = [("", "cvs diff: Diffing .\n", 0)]
        self.assertEqual(self.backend.diff([wc]), "")
        self.assertEqual(self.calls[-1], (["diff", "."], wc))
        self.replies = [("", "cvs [diff aborted]: no repository\n", 1)]
        with self.assertRaises(base.SCCError):
            self.backend.diff([wc])
        self.backend.diff_revisions(os.path.join(wc, "a.txt"), "1.1", None, "1.2", None, "-u")
        self.assertEqual(self.calls[-1], (["diff", "-u", "-r", "1.1", "-r", "1.2", "a.txt"], wc))

    def test_history(self):
        wc = self.make_checkout()
        path = os.path.join(wc, "README.txt")
        self.replies = [(LOG_OUTPUT, "", 0)]
        items = self.backend.history(path, limit=2)
        self.assertEqual(self.calls[-1], (["log", "README.txt"], wc))
        self.assertEqual([(i.version, i.author, i.action, i.path) for i in items],
                         [("1.3", "alice", "Exp", path), ("1.2", "twhiteman", "Exp", path)])
        self.replies = [(LOG_OUTPUT, "", 0)]
        items = self.backend.history(wc, "-b")
        self.assertEqual(self.calls[-1], (["log", "-b", "."], wc))
        self.assertEqual(items[0].path, path)
        self.replies = [("", "cvs log: nothing known about x\n", 1)]
        with self.assertRaises(base.SCCError):
            self.backend.history(os.path.join(wc, "x"))

    def test_revert(self):
        wc = self.make_checkout(entries=["/new.idl/0/dummy//"])
        with open(os.path.join(wc, "new.idl"), "w") as stream:
            stream.write("keep me")
        status = STATUS_OUTPUT
        self.replies = [(status, "", 0)]  # the status of wc
        self.backend.revert([os.path.join(wc, n) for n in ("b.txt", "gone.py", "new.idl", "a.txt")])
        argvs = [c[0] for c in self.calls]
        self.assertEqual(argvs, [["status", "-l"], ["unedit", "-l", "b.txt"], ["update", "-C", "b.txt"],
                                 ["add", "gone.py"], ["remove", "-f", "-l", "new.idl"]])
        with open(os.path.join(wc, "new.idl")) as stream:
            self.assertEqual(stream.read(), "keep me")
        self.calls.clear()
        self.backend.revert([wc])
        self.assertEqual(self.calls, [(["update", "-C"], wc)])

    def test_edit_cat_checkout(self):
        wc = self.make_checkout()
        self.backend.edit([os.path.join(wc, "a.txt")])
        self.assertEqual(self.calls[-1], (["edit", "-l", "a.txt"], wc))
        self.replies = [("content\n", "", 0)]
        self.assertEqual(self.backend.cat(os.path.join(wc, "a.txt"), "-r 1.1"), "content\n")
        self.assertEqual(self.calls[-1], (["-Q", "update", "-p", "-r", "1.1", "a.txt"], wc))
        target = os.path.join(self.tmp, "new", "co")
        self.backend.checkout(":pserver:anon@host:/cvsroot", target, '--module proj -D "2006-01-01 12:00"')
        self.assertEqual(self.calls[-1], (["-d", ":pserver:anon@host:/cvsroot", "checkout", "-D",
                                           "2006-01-01 12:00", "-d", "co", "proj"], os.path.dirname(target)))
        self.backend.checkout("/cvsroot", target, "--module proj --export")
        self.assertEqual(self.calls[-1][0], ["-d", "/cvsroot", "export", "-r", "HEAD", "-d", "co", "proj"])
        with self.assertRaises(base.SCCError):
            self.backend.checkout("/cvsroot", target, "")

    def test_get_value(self):
        b = self.backend
        self.assertEqual(b.get_value("supports_command", "update"), "Yes")
        self.assertEqual(b.get_value("supports_command", "edit"), "")
        self.assertEqual(b.get_value("cmdline_arg_for_diff_revision", "1.4"), "-r 1.4")
        self.assertEqual(b.get_value("supports_checkout_url", ":pserver:cvs.example.org:/cvsroot"), "Yes")
        line = b.get_value("get_checkout_command_line", json.dumps({
            "repositoryURL": ":pserver:anon@host:/cvsroot", "locationURL": "file:///tmp/dest/co",
            "options": "--module proj -r REL_1"}))
        self.assertEqual(line, "/usr/bin/cvs -d :pserver:anon@host:/cvsroot checkout -r REL_1 -d co proj")
        self.assertEqual(b.get_value("get_checkout_command_line", "x"), "")
        self.assertEqual(b.get_value("get_checkout_command_line", json.dumps({"repositoryURL": "/r"})), "")

    def test_register(self):
        registered = cvs.register()
        self.assertIs(base.backend("cvs"), registered)


@unittest.skipUnless(shutil.which("cvs"), "cvs is not installed")
class RealCvsTest(unittest.TestCase):

    def setUp(self):
        self.tmp = _scratch_dir()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        self.env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": home, "LANG": "C"}
        patcher = mock.patch.object(base, "user_env", lambda: dict(self.env))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = os.path.join(self.tmp, "cvsroot")
        subprocess.run(["cvs", "-d", self.root, "init"], check=True, env=self.env)
        os.makedirs(os.path.join(self.root, "proj"))
        self.backend = cvs.CvsBackend(prefs=lambda: {})
        self.wc = os.path.join(self.tmp, "wc")
        self.backend.checkout(self.root, self.wc, "--module proj")

    def write(self, name, text):
        with open(os.path.join(self.wc, name), "w") as stream:
            stream.write(text)
        return os.path.join(self.wc, name)

    def test_cycle(self):
        path = self.write("a.txt", "one\n")
        self.assertEqual(self.backend.get_root(path), self.wc)
        self.backend.add([path])
        self.assertEqual(self.backend.file_status(self.wc)[path]["sccAction"], "add")
        self.backend.commit([path], "first")
        info = self.backend.file_status(self.wc)[path]
        self.assertEqual((info["sccAction"], info["sccLocalRevision"]), ("", "1.1"))
        self.write("a.txt", "two\n")
        self.assertEqual(self.backend.file_status(self.wc)[path]["sccAction"], "edit")
        self.assertIn("+two", self.backend.diff([path], "-u"))
        self.assertEqual(self.backend.cat(path), "one\n")
        self.backend.revert([path])
        with open(path) as stream:
            self.assertEqual(stream.read(), "one\n")
        self.assertEqual(self.backend.history(path)[0].version, "1.1")


if __name__ == "__main__":
    unittest.main()

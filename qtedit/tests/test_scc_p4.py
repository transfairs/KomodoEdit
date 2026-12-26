"""The Perforce backend (qtedit/scc_backends/p4.py): the -ztag parsers
with captured p4 output and the command lines with run() patched (p4
and a server are not available here).
"""
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from unittest import mock

from qtedit.scc_backends import base, p4

SCRATCH = "/tmp/claude-1000/s/224960078932/scratchpad"


def _scratch_dir():
    return tempfile.mkdtemp(prefix="scc-p4-", dir=SCRATCH if os.path.isdir(SCRATCH) else None)


FSTAT_OUTPUT = """\
... depotFile //depot/proj/a.txt
... clientFile /ws/proj/a.txt
... path /ws/proj/a.txt
... isMapped
... headAction edit
... headType text
... headTime 1700000000
... headRev 3
... headChange 120
... headModTime 1700000000
... haveRev 3

... depotFile //depot/proj/b.txt
... clientFile /ws/proj/b.txt
... path /ws/proj/b.txt
... isMapped
... headAction edit
... headType text
... headRev 5
... headChange 130
... haveRev 4
... action edit
... change default
... type text
... actionOwner me
... unresolved

... depotFile //depot/proj/new.txt
... clientFile /ws/proj/new.txt
... path /ws/proj/new.txt
... isMapped
... action add
... change 140
... type text
... actionOwner me

... depotFile //depot/proj/old.txt
... clientFile /ws/proj/old.txt
... path /ws/proj/old.txt
... isMapped
... headAction delete
... headRev 2
... headChange 99

"""

FILELOG_OUTPUT = """\
... depotFile //depot/proj/a.txt
... rev0 3
... change0 120
... action0 edit
... type0 text
... time0 1700000000
... user0 alice
... client0 alice-ws
... desc0 Fix the thing

with a blank line in it
... rev1 2
... change1 110
... action1 integrate
... type1 text
... time1 1690000000
... user1 bob
... client1 bob-ws
... desc1 Merge
... how1,0 copy from
... file1,0 //depot/main/a.txt
... rev2 1
... change2 100
... action2 add
... type2 text
... time2 1680000000
... user2 bob
... client2 bob-ws
... desc2 Initial

"""

INFO_OUTPUT = """\
... userName me
... clientName me-ws
... clientRoot {root}
... clientCwd {cwd}
... clientHost box
... serverAddress perforce:1666
... serverRoot /p4root

"""


class ParsingTest(unittest.TestCase):

    def test_parse_ztag(self):
        records = p4.parse_ztag(FSTAT_OUTPUT)
        self.assertEqual([r["depotFile"] for r in records],
                         ["//depot/proj/a.txt", "//depot/proj/b.txt", "//depot/proj/new.txt", "//depot/proj/old.txt"])
        self.assertEqual(records[1]["unresolved"], "")
        self.assertEqual(records[0]["isMapped"], "")
        self.assertEqual(p4.parse_ztag(""), [])

    def test_parse_filelog(self):
        files = p4.parse_filelog(FILELOG_OUTPUT)
        self.assertEqual(len(files), 1)
        revs = files[0]["revs"]
        self.assertEqual([r["rev"] for r in revs], ["3", "2", "1"])
        self.assertEqual(revs[0]["desc"], "Fix the thing\n\nwith a blank line in it")
        self.assertEqual((revs[1]["action"], revs[1]["user"], revs[1]["change"]), ("integrate", "bob", "110"))

    def test_fstat_mapping(self):
        records = {r["depotFile"].rsplit("/", 1)[1]: r for r in p4.parse_ztag(FSTAT_OUTPUT)}
        self.assertEqual(p4.fstat_status(records["a.txt"]), (None, False))
        self.assertEqual(p4.fstat_status(records["b.txt"]), (base.STATUS_CONFLICT, True))
        self.assertEqual(p4.fstat_status(records["new.txt"]), (base.STATUS_ADDED, False))
        self.assertEqual(p4.fstat_status({"action": "delete", "haveRev": "1", "headRev": "1"}),
                         (base.STATUS_DELETED, False))
        self.assertEqual(p4.fstat_status({"action": "integrate", "haveRev": "1", "headRev": "1"}),
                         (base.STATUS_MODIFIED, False))
        self.assertEqual(p4.fstat_status({"action": "move/add"})[0], base.STATUS_ADDED)
        info = p4.fstat_scc_info(records["b.txt"])
        self.assertEqual(set(info), set(base.BASE_SCC_INFO))
        self.assertEqual((info["sccType"], info["sccDirType"]), ("p4", "p4"))
        self.assertEqual((info["sccLocalRevision"], info["sccDepotRevision"]), ("4", "5"))
        self.assertEqual((info["sccNeedSync"], info["sccSync"], info["sccOk"]), (1, 1, 0))
        self.assertEqual((info["sccStatus"], info["sccAction"], info["sccChange"]), ("out of date", "edit", "default"))
        self.assertEqual(info["sccConflict"], 1)
        ok = p4.fstat_scc_info(records["a.txt"])
        self.assertEqual((ok["sccStatus"], ok["sccOk"], ok["sccAction"], ok["sccConflict"]), ("up to date", 1, "", 0))
        added = p4.fstat_scc_info(records["new.txt"])
        self.assertEqual((added["sccLocalRevision"], added["sccDepotRevision"], added["sccNeedSync"]), ("0", "0", 0))

    def test_helpers(self):
        self.assertEqual(p4.escape("a%b@c#d*e.txt"), "a%25b%40c%23d%2Ae.txt")
        self.assertEqual(p4.unescape("a%25b%40c%23d%2Ae.txt"), "a%b@c#d*e.txt")
        self.assertEqual(p4.revision_spec("a.txt", "3"), "a.txt#3")
        self.assertEqual(p4.revision_spec("a.txt", "@120"), "a.txt@120")
        self.assertEqual(p4.revision_spec("a.txt", ""), "a.txt")
        self.assertEqual(p4.diff_options("u"), ["-du"])
        self.assertEqual(p4.diff_options("-dc -t"), ["-dc", "-t"])
        self.assertEqual(p4.diff_options(""), [])
        form = p4.make_change_form("Line one\nLine two", ["//depot/a.txt", "//depot/b%40x.txt"])
        self.assertEqual(form, "Change:\tnew\n\nDescription:\n\tLine one\n\tLine two\n\nFiles:\n"
                               "\t//depot/a.txt\n\t//depot/b%40x.txt\n")
        self.assertIn("Description:\n\t\n", p4.make_change_form("", ["//d/a"]))
        self.assertEqual(p4.format_time(None), "")
        self.assertRegex(p4.format_time("1700000000"), r"^\d{4}/\d\d/\d\d \d\d:\d\d:\d\d$")


class FakeP4Test(unittest.TestCase):

    def setUp(self):
        self.tmp = _scratch_dir()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.ws = os.path.join(self.tmp, "ws")
        self.proj = os.path.join(self.ws, "proj")
        os.makedirs(os.path.join(self.proj, "sub"))
        with open(os.path.join(self.ws, ".p4config"), "w") as stream:
            stream.write("P4CLIENT=me-ws\nP4PORT=perforce:1666\n")
        self.env = {"PATH": "/usr/bin:/bin", "P4CONFIG": ".p4config"}
        patcher = mock.patch.object(base, "user_env", lambda: dict(self.env))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.prefs = {"p4Executable": sys.executable}
        self.backend = p4.P4Backend(prefs=lambda: self.prefs)
        self.calls = []
        self.handlers = {}
        patcher = mock.patch.object(self.backend, "run", self.fake_run)
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake_run(self, args, cwd=None, input=None, env=None, on_output=None, check=True):
        self.calls.append({"args": list(args), "cwd": cwd, "input": input, "env": env})
        args = list(args)
        if args[:1] == ["-d"]:
            args = args[2:]
        command = args[1] if args[0] == "-ztag" else args[0]
        reply = self.handlers.get(command, ("", "", 0))
        if callable(reply):
            reply = reply(args, cwd)
        stdout, stderr, code = reply
        if on_output and stdout:
            on_output(stdout)
        if check and code:
            raise base.SCCError(stderr, stdout, stderr)
        return base.Result(output=stdout + stderr, code=code, stdout=stdout, stderr=stderr)

    def commands(self):
        return [c["args"] for c in self.calls]

    def serve_info(self, root=None):
        root = root or self.ws
        self.handlers["info"] = lambda args, cwd: (INFO_OUTPUT.format(root=root, cwd=cwd), "", 0)
        self.handlers["set"] = ("P4CLIENT=me-ws (config '%s')\nP4PORT=perforce:1666\n"
                                % os.path.join(self.ws, ".p4config"), "", 0)

    # -- the root -------------------------------------------------------------

    def test_root_with_p4config(self):
        self.serve_info()
        self.assertEqual(self.backend.get_root(os.path.join(self.proj, "a.txt")), self.ws)
        self.assertTrue(self.backend.is_controlled(self.proj))
        self.assertEqual(self.backend.get_value("repository_root", self.proj), self.ws)
        self.assertEqual(self.calls[0]["args"][:2], ["-d", self.proj])
        # Cached: no second "p4 info" for the same directory.
        count = len(self.calls)
        self.backend.get_root(self.proj)
        self.assertEqual(len(self.calls), count)
        self.backend.clear_cache()
        self.backend.get_root(self.proj)
        self.assertGreater(len(self.calls), count)

    def test_not_configured(self):
        self.env.pop("P4CONFIG")
        self.handlers["set"] = ("", "", 0)
        self.handlers["info"] = lambda args, cwd: self.fail("p4 info must not run without configuration")
        self.assertIsNone(self.backend.get_root(self.proj))
        self.assertEqual(self.backend.file_status(self.proj), {})

    def test_outside_client_root_and_unknown_client(self):
        self.serve_info(root=os.path.join(self.tmp, "elsewhere"))
        self.assertIsNone(self.backend.get_root(self.proj))
        self.backend.clear_cache()
        self.handlers["info"] = ("... userName me\n... clientName *unknown*\n", "", 0)
        self.assertIsNone(self.backend.get_root(self.proj))

    def test_p4client_in_environment(self):
        self.env = {"PATH": "/usr/bin", "P4CLIENT": "me-ws"}
        self.handlers["set"] = ("", "", 0)
        self.handlers["info"] = lambda args, cwd: (INFO_OUTPUT.format(root=self.ws, cwd=cwd), "", 0)
        self.assertEqual(self.backend.get_root(self.proj), self.ws)

    def test_no_executable(self):
        self.prefs["p4Executable"] = os.path.join(self.tmp, "no-p4")
        self.assertIsNone(self.backend.get_root(self.proj))
        self.assertEqual(self.calls, [])

    # -- the file status --------------------------------------------------------

    def test_file_status(self):
        self.serve_info()
        fstat = FSTAT_OUTPUT.replace("/ws/proj", self.proj)
        self.handlers["fstat"] = (fstat, "", 0)
        self.handlers["dirs"] = ("... dir //depot/proj/sub\n\n... dir //depot/proj/with%40at\n\n", "", 0)
        info = self.backend.file_status(self.proj)
        fstat_call = [c for c in self.calls if "fstat" in c["args"]][0]
        self.assertEqual(fstat_call["args"], ["-d", self.proj, "-ztag", "fstat", "-C", "*"])
        a = info[os.path.join(self.proj, "a.txt")]
        self.assertEqual((a["sccAction"], a["sccOk"], a["sccLocalRevision"]), ("", 1, "3"))
        b = info[os.path.join(self.proj, "b.txt")]
        self.assertEqual((b["sccAction"], b["sccConflict"], b["sccNeedSync"]), ("edit", 1, 1))
        self.assertEqual(info[os.path.join(self.proj, "new.txt")]["sccAction"], "add")
        self.assertNotIn(os.path.join(self.proj, "old.txt"), info)
        for directory in (self.proj, os.path.join(self.proj, "sub"), os.path.join(self.proj, "with@at")):
            self.assertEqual(info[directory]["sccLocalRevision"], "?")
            self.assertEqual(info[directory]["sccType"], "p4")
        self.backend.file_status(self.proj, recursive=True)
        self.assertEqual([c for c in self.calls if "fstat" in c["args"]][-1]["args"][-1], "...")

    def test_file_status_not_in_view(self):
        self.serve_info()
        self.handlers["fstat"] = ("", "//depot/... - file(s) not in client view.\n", 1)
        info = self.backend.file_status(self.proj)
        self.assertEqual(list(info), [self.proj])

    def test_status(self):
        fstat = FSTAT_OUTPUT.replace("/ws/proj", self.proj)
        self.handlers["fstat"] = (fstat, "", 0)
        items = self.backend.status([self.proj])
        self.assertEqual(self.calls[-1]["args"], ["-d", self.proj, "-ztag", "fstat", "-C", "-Ro", "*"])
        self.assertEqual([(i.relative_path, i.status, i.is_out_of_sync) for i in items],
                         [("b.txt", base.STATUS_CONFLICT, True), ("new.txt", base.STATUS_ADDED, False)])
        self.backend.status([self.proj], recursive=True)
        self.assertEqual(self.calls[-1]["args"][-1], "...")
        self.backend.status([os.path.join(self.proj, "a@b.txt")])
        self.assertEqual(self.calls[-1]["args"][-1], "a%40b.txt")
        self.handlers["fstat"] = ("", "Perforce password (P4PASSWD) invalid or unset.\n", 1)
        with self.assertRaises(base.SCCError):
            self.backend.status([self.proj])

    # -- commands -----------------------------------------------------------------

    def test_simple_commands(self):
        a = os.path.join(self.proj, "a.txt")
        hash_file = os.path.join(self.proj, "x#1.txt")
        self.backend.edit([a, hash_file])
        self.assertEqual(self.calls[-1]["args"], ["-d", self.proj, "edit", "a.txt", "x%231.txt"])
        self.backend.revert([a], "-a")
        self.assertEqual(self.calls[-1]["args"], ["-d", self.proj, "revert", "-a", "a.txt"])
        self.backend.remove([a])
        self.assertEqual(self.calls[-1]["args"], ["-d", self.proj, "delete", "a.txt"])
        seen = []
        self.handlers["sync"] = ("//depot/proj/a.txt#4 - updating /ws/proj/a.txt\n", "", 0)
        result = self.backend.update([self.proj], on_output=seen.append)
        # A directory means its files, not the whole workspace (Komodo).
        self.assertEqual(self.calls[-1]["args"], ["-d", self.proj, "sync", "..."])
        self.assertIn("updating", result.output)
        self.assertTrue(seen)
        self.handlers["print"] = ("text\n", "", 0)
        self.assertEqual(self.backend.cat(a, "#2"), "text\n")
        self.assertEqual(self.calls[-1]["args"], ["-d", self.proj, "print", "-q", "#2", "a.txt"])

    def test_add(self):
        with open(os.path.join(self.proj, "sub", "one.txt"), "w"):
            pass
        with open(os.path.join(self.proj, "sub", "two@x.txt"), "w"):
            pass
        self.backend.add([os.path.join(self.proj, "a.txt")], mode="binary")
        self.assertEqual(self.calls[-1]["args"], ["-d", self.proj, "add", "-t", "binary", "a.txt"])
        self.backend.add([os.path.join(self.proj, "sub")])
        self.assertEqual(self.calls[-1]["args"], ["-d", os.path.join(self.proj, "sub"), "add", "-f", "one.txt",
                                                  "two@x.txt"])

    def test_commit(self):
        opened = ("... depotFile //depot/proj/a.txt\n... clientFile //me-ws/proj/a.txt\n... action edit\n\n"
                  "... depotFile //depot/proj/sub/c.txt\n... action add\n\n")
        self.handlers["opened"] = (opened, "", 0)
        self.handlers["submit"] = ("Change 141 created with 2 open file(s).\nSubmitting change 141.\n"
                                   "Locking 2 files ...\nedit //depot/proj/a.txt#4\nadd //depot/proj/sub/c.txt#1\n"
                                   "Change 141 renamed change 145 and submitted.\n", "", 0)
        result = self.backend.commit([os.path.join(self.proj, "a.txt"), os.path.join(self.proj, "sub")],
                                     "Fix it\nproperly")
        opened_call, submit_call = self.calls[-2], self.calls[-1]
        self.assertEqual(opened_call["args"], ["-d", self.proj, "-ztag", "opened", "a.txt",
                                               os.path.join("sub", "...")])
        self.assertEqual(submit_call["args"], ["-d", self.proj, "submit", "-i"])
        self.assertEqual(submit_call["input"], "Change:\tnew\n\nDescription:\n\tFix it\n\tproperly\n\nFiles:\n"
                                               "\t//depot/proj/a.txt\n\t//depot/proj/sub/c.txt\n")
        self.assertEqual(result.revision, "145")
        self.handlers["opened"] = ("", "a.txt - file(s) not opened on this client.\n", 0)
        with self.assertRaises(base.SCCError):
            self.backend.commit([os.path.join(self.proj, "a.txt")], "msg")

    def test_diff(self):
        a = os.path.join(self.proj, "a.txt")
        self.handlers["diff"] = ("==== //depot/proj/a.txt#3 - %s ====\n@@ -1 +1 @@\n-x\n+y\n" % a, "", 0)
        text = self.backend.diff([a], "u")
        self.assertEqual(self.calls[-1]["args"], ["-d", self.proj, "diff", "-du", "a.txt"])
        self.assertIn("+y", text)
        self.assertEqual(self.calls[-1]["env"], {"P4DIFF": None})  # removed: p4 prints the diff
        self.backend.diff([a], "", external="p4merge")
        self.assertEqual(self.calls[-1]["env"], {"P4DIFF": "p4merge"})
        self.handlers["diff"] = ("", "a.txt - file(s) not opened on this client.\n", 0)
        self.assertEqual(self.backend.diff([self.proj]), "")
        self.assertEqual(self.calls[-1]["args"][-1], "...")
        self.handlers["diff"] = ("", "Connect to server failed\n", 1)
        with self.assertRaises(base.SCCError):
            self.backend.diff([a])
        self.handlers["diff2"] = ("==== //depot/proj/a.txt#1 (text) - //depot/proj/a.txt#3 (text) ==== content\n"
                                  "-x\n+y\n", "", 0)
        text = self.backend.diff_revisions(a, "1", a, "3", a, "u")
        self.assertEqual(self.calls[-1]["args"], ["-d", self.proj, "diff2", "-du", a + "#1", a + "#3"])
        self.assertIn("+y", text)
        self.backend.diff_revisions("//depot/proj/a.txt", "1", "//depot/proj/a.txt", "@120", a)
        self.assertEqual(self.calls[-1]["args"][-2:], ["//depot/proj/a.txt#1", "//depot/proj/a.txt@120"])

    def test_history(self):
        a = os.path.join(self.proj, "a.txt")
        self.handlers["filelog"] = (FILELOG_OUTPUT, "", 0)
        items = self.backend.history(a, "-i L", limit=10)
        self.assertEqual(self.calls[-1]["args"], ["-d", self.proj, "-ztag", "filelog", "-l", "-i", "-m", "10",
                                                  "a.txt"])
        self.assertEqual([(i.version, i.change, i.author, i.action) for i in items],
                         [("3", "120", "alice", "edit"), ("2", "110", "bob", "integrate"), ("1", "100", "bob", "add")])
        self.assertEqual(items[0].message, "Fix the thing\n\nwith a blank line in it")
        self.assertEqual(items[0].path, a)
        self.handlers["filelog"] = ("", "a.txt - no such file(s).\n", 1)
        with self.assertRaises(base.SCCError):
            self.backend.history(a)

    def test_get_value(self):
        b = self.backend
        self.assertEqual(b.get_value("supports_command", "edit"), "Yes")
        self.assertEqual(b.get_value("supports_command", "checkout"), "")
        self.assertEqual(b.get_value("supports_checkout_url", "p4://x"), "")
        self.assertEqual(b.get_value("cmdline_arg_for_diff_revision", "3"), "")
        self.assertEqual(b.get_value("get_checkout_command_line", json.dumps({"repositoryURL": "x"})), "")
        self.assertEqual(b.get_value("external_diff"), "")
        self.prefs["p4_diff_type"] = "externaldiffchoice"
        self.assertEqual(b.get_value("external_diff"), "p4diff")
        self.prefs["externaldiff"] = "p4merge"
        self.assertEqual(b.get_value("external_diff"), "p4merge")

    def test_register(self):
        registered = p4.register()
        self.assertIs(base.backend("p4"), registered)
        self.assertEqual(registered.ranking_weight, 65)


@unittest.skipIf(sys.platform.startswith("win"), "uses a shell script as the p4 executable")
class P4DiffEnvironmentTest(unittest.TestCase):
    """Without an external tool P4DIFF is removed from the environment
    (p4lib's p4diff=""), with one it is set."""

    def setUp(self):
        self.tmp = _scratch_dir()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        script = os.path.join(self.tmp, "p4")
        with open(script, "w") as stream:
            stream.write('#!/bin/sh\necho "P4DIFF=${P4DIFF-unset} ARGS=$*"\n')
        os.chmod(script, os.stat(script).st_mode | stat.S_IEXEC)
        env = {"PATH": "/usr/bin:/bin", "P4DIFF": "meld"}
        patcher = mock.patch.object(base, "user_env", lambda: dict(env))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.backend = p4.P4Backend(prefs=lambda: {"p4Executable": script})

    def test_p4diff(self):
        path = os.path.join(self.tmp, "a.txt")
        self.assertEqual(self.backend.diff([path], "u"), f"P4DIFF=unset ARGS=-d {self.tmp} diff -du a.txt\n")
        self.assertEqual(self.backend.diff([path], "", external="kdiff3"), "")
        self.assertIn("P4DIFF=unset", self.backend.diff_revisions(path, "1", path, "2", path))


if __name__ == "__main__":
    unittest.main()

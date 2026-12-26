"""The Bazaar backend (qtedit/scc_backends/bzr.py).

bzr is rarely installed today: the parsing functions run on captured
output and the commands with run() patched (the argument vectors are
recorded). The cases ported from Komodo IDE's scc/test/test_bzr.py that
need the real tool run only when bzr (or Breezy's brz) is installed.
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from qtedit.scc_backends import base
from qtedit.scc_backends import bzr as bzrmod

SCRATCH = "/tmp/claude-1000/s/224960078932/scratchpad"
BZR = shutil.which("bzr") or shutil.which("brz")


def _scratch_root():
    if os.path.isdir(os.path.dirname(SCRATCH)):
        os.makedirs(SCRATCH, exist_ok=True)
        return SCRATCH
    return None


STATUS_OUTPUT = """\
+N  added
 M  modified
-D  removed
?   new
 D  missing
+N  dir/
+N  dir/file.txt
R   old name.txt => new name.txt
RM  moved.txt => sub/moved.txt
 M* script.sh
  * tool
 K  kind
C   conflicted.txt
P   Ann 2026-12-24 merge from feature
"""

LOG_OUTPUT = """\
------------------------------------------------------------
revno: 3 [merge]
committer: Komodo Build <kb@example.com>
branch nick: repo
timestamp: Thu 2026-12-24 10:00:00 +0100
message:
  merged: feature
  second line
modified:
  hello.txt
    ------------------------------------------------------------
    revno: 1.1.1
    author: Ann <ann@example.com>
    committer: Komodo Build <kb@example.com>
    branch nick: feature
    timestamp: Wed 2026-12-23 10:00:00 +0100
    message:
      feature work
    modified:
      hello.txt
------------------------------------------------------------
revno: 2
committer: Komodo Build <kb@example.com>
branch nick: repo
timestamp: Tue 2026-12-22 10:00:00 +0100
message:
  commit 1
added:
  hello.txt
------------------------------------------------------------
Use --include-merged or -n0 to see merged revisions.
"""

INFO_OUTPUT = """\
Standalone tree (format: 2a)
Location:
  branch root: .

Related branches:
    push branch: bzr+ssh://example.com/srv/repo/
  parent branch: /srv/bzr/trunk/
  submit branch: /srv/bzr/submit/
"""

DIFF_OUTPUT = """\
=== modified file 'hello.txt'
--- hello.txt\t2026-12-24 10:00:00 +0000
+++ hello.txt\t2026-12-24 10:01:00 +0000
@@ -1,1 +1,1 @@
-0000
\\ No newline at end of file
+1111
\\ No newline at end of file

=== renamed file 'old.txt' => 'sub/new.txt'
=== added directory 'docs'
"""


class ParsingTest(unittest.TestCase):
    def test_short_status(self):
        entries = {e["path"]: e for e in bzrmod.parse_short_status(STATUS_OUTPUT)}
        self.assertEqual(sorted(entries), sorted([
            "added", "modified", "removed", "new", "missing", "dir", "dir/file.txt", "new name.txt",
            "sub/moved.txt", "script.sh", "tool", "kind", "conflicted.txt"]))
        self.assertTrue(entries["dir"]["is_dir"])
        self.assertEqual(entries["new name.txt"]["old_path"], "old name.txt")
        letters = {path: bzrmod.status_letter(e) for path, e in entries.items()}
        self.assertEqual(letters, {
            "added": "N", "modified": "M", "removed": "D", "new": "?", "missing": "D", "dir": "N",
            "dir/file.txt": "N", "new name.txt": "M", "sub/moved.txt": "M", "script.sh": "M", "tool": "M",
            "kind": "M", "conflicted.txt": "C"})

    def test_scc_info(self):
        self.assertEqual(bzrmod.scc_info_for_letter("M")["sccAction"], "edit")
        self.assertEqual(bzrmod.scc_info_for_letter("N")["sccAction"], "add")
        self.assertEqual(bzrmod.scc_info_for_letter("D")["sccAction"], "delete")
        clean = bzrmod.scc_info_for_letter("H")
        self.assertEqual((clean["sccType"], clean["sccAction"], clean["sccOk"], clean["sccStatus"]),
                         ("bzr", "", 1, "ok"))
        unknown = bzrmod.scc_info_for_letter("?")
        self.assertEqual((unknown["sccType"], unknown["sccDirType"], unknown["sccOk"]), ("", "bzr", 0))
        self.assertEqual(bzrmod.scc_info_for_letter("C")["sccConflict"], 1)
        self.assertEqual(set(clean), set(base.BASE_SCC_INFO))

    def test_log(self):
        items = bzrmod.parse_log(LOG_OUTPUT)
        self.assertEqual([(i.version, i.author, i.date, i.message) for i in items], [
            ("3", "Komodo Build <kb@example.com>", "Thu 2026-12-24 10:00:00 +0100", "merged: feature\nsecond line"),
            ("1.1.1", "Ann <ann@example.com>", "Wed 2026-12-23 10:00:00 +0100", "feature work"),
            ("2", "Komodo Build <kb@example.com>", "Tue 2026-12-22 10:00:00 +0100", "commit 1")])

    def test_info_remotes(self):
        self.assertEqual(bzrmod.parse_info_remotes(INFO_OUTPUT), {
            ":push": "bzr+ssh://example.com/srv/repo/", ":parent": "/srv/bzr/trunk/",
            ":submit": "/srv/bzr/submit/"})

    def test_fix_diff_paths(self):
        lines = bzrmod.fix_diff_paths(DIFF_OUTPUT, "/repo").split("\n")
        self.assertEqual(lines[0], "Index: " + os.path.join("/repo", "hello.txt"))
        self.assertTrue(lines[1].startswith("--- hello.txt\t"))
        self.assertEqual(lines[9], "Index: " + os.path.join("/repo", "sub", "new.txt"))
        self.assertEqual(lines[10], "Index: " + os.path.join("/repo", "docs"))

    def test_get_value(self):
        backend = bzrmod.BzrBackend(prefs=lambda: {"bzrExecutable": "/usr/bin/bzr", "bzr_uses_externaldiff": True})
        for cmd in ("add", "checkout", "commit", "diff", "history", "remove", "revert", "status", "update",
                    "push"):
            self.assertEqual(backend.get_value("supports_command", cmd), "Yes", cmd)
        for cmd in ("pants", "init", "checkout_branch", "pull"):
            self.assertEqual(backend.get_value("supports_command", cmd), "", cmd)
        self.assertEqual(backend.get_value("cmdline_arg_for_diff_revision", "5"), "-r 5")
        self.assertEqual(backend.get_value("external_diff"), "")
        self.assertEqual(backend.get_value("push_options"), [["--overwrite", "bool", "options.bzr.overwrite.label"]])
        self.assertEqual(backend.get_value("supports_push_feature", "branches"), "")
        self.assertEqual(backend.get_value("supports_checkout_url", "bzr+ssh://host/repo"), "Yes")
        self.assertEqual(backend.get_value(
            "get_checkout_command_line", '{"repositoryURL": "lp:foo", "locationURL": "/w/foo", "options": "-r 3"}'),
            "/usr/bin/bzr branch -r 3 lp:foo foo")

    def test_executable_falls_back_to_brz(self):
        backend = bzrmod.BzrBackend(prefs=lambda: {})
        found = {"brz": "/opt/bin/brz"}
        with mock.patch.object(base.SCCBackend, "find_executable", staticmethod(lambda name: found.get(name))):
            self.assertEqual(backend.executable, "/opt/bin/brz")
            found["bzr"] = "/usr/bin/bzr"
            self.assertEqual(backend.executable, "/usr/bin/bzr")
        configured = bzrmod.BzrBackend(prefs=lambda: {"bzrExecutable": "/x/bzr"})
        self.assertEqual(configured.executable, "/x/bzr")

    def test_register(self):
        backend = bzrmod.register()
        self.assertIs(base.backend("bzr"), backend)
        self.assertEqual(backend.label, "Bazaar")


class FakeRunTest(unittest.TestCase):
    """The commands with run() patched: what they run, and what they make
    of the output."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="scc-bzr-", dir=_scratch_root())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, ".bzr"))
        os.makedirs(os.path.join(self.repo, "sub"))
        for name in ("hello.txt", "clean.txt", os.path.join("sub", "deep.txt")):
            with open(os.path.join(self.repo, name), "w") as handle:
                handle.write("x")
        self.backend = bzrmod.BzrBackend(prefs=lambda: {"bzrExecutable": "/usr/bin/bzr"})
        self.calls = []
        self.outputs = {}
        patcher = mock.patch.object(self.backend, "run", self.fake_run)
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake_run(self, args, cwd=None, input=None, env=None, on_output=None, check=True):
        self.calls.append((list(args), cwd))
        self.assertEqual(env.get("LC_MESSAGES"), "C")
        output = self.outputs.get(args[0], "")
        if callable(output):
            output = output(args)
        if isinstance(output, base.Result):
            return output
        return base.Result(output=output, stdout=output)

    def path(self, name):
        return os.path.join(self.repo, name)

    def test_add_remove_update(self):
        self.backend.add([self.path("hello.txt"), self.path("sub/deep.txt")])
        self.assertEqual(self.calls[-1], (["add", "--", "hello.txt", os.path.join("sub", "deep.txt")], self.repo))
        self.backend.add([self.path("sub")])
        self.assertEqual(self.calls[-1], (["add", "--", "."], self.path("sub")))
        self.backend.remove([self.path("hello.txt")], force=True)
        self.assertEqual(self.calls[-1], (["remove", "--force", "--", "hello.txt"], self.repo))
        self.backend.update([self.path("hello.txt")], "--overwrite")
        self.assertEqual(self.calls[-1], (["pull", "--overwrite"], self.repo))

    def test_commit(self):
        seen = {}

        def commit(args):
            seen["message"] = open(args[args.index("--file") + 1], encoding="utf-8").read()
            seen["msgpath"] = args[args.index("--file") + 1]
            stderr = "Committing to: /repo/\nmodified hello.txt\nCommitted revision 5.\n"
            return base.Result(output="", stdout="", stderr=stderr)
        self.outputs["commit"] = commit
        result = self.backend.commit([self.path("hello.txt")], "Mess\u00e4ge\n\nbody", "--strict")
        args, cwd = self.calls[-1]
        self.assertEqual(args[:2], ["commit", "--strict"])
        self.assertEqual(args[-2:], ["--", "hello.txt"])
        self.assertEqual(seen["message"], "Mess\u00e4ge\n\nbody")
        self.assertFalse(os.path.exists(seen["msgpath"]))
        self.assertEqual(result.revision, "5")
        self.assertIn("Committed revision 5.", result.output)

    def test_status(self):
        self.outputs["status"] = " M  hello.txt\n?   new.txt\n M  sub/deep.txt\n+N  sub/\nP   Ann merge\n"
        items = self.backend.status([self.repo], False)
        self.assertEqual(self.calls[-1], (["status", "--short", "--", "."], self.repo))
        self.assertEqual([(i.relative_path, i.status) for i in items],
                         [("hello.txt", base.STATUS_MODIFIED), ("new.txt", base.STATUS_UNKNOWN),
                          ("sub", base.STATUS_ADDED)])
        items = self.backend.status([self.repo], True)
        self.assertIn((os.path.join("sub", "deep.txt"), base.STATUS_MODIFIED),
                      [(i.relative_path, i.status) for i in items])
        self.outputs["status"] = " M  sub/deep.txt\n"
        items = self.backend.status([self.path("sub/deep.txt")])
        self.assertEqual(self.calls[-1], (["status", "--short", "--", "sub/deep.txt"], self.repo))
        self.assertEqual([(i.path, i.relative_path) for i in items], [(self.path("sub/deep.txt"), "deep.txt")])

    def test_file_status(self):
        self.outputs["status"] = " M  hello.txt\n?   new.txt\n M  sub/deep.txt\nC   clash.txt\n"
        self.outputs["ls"] = "hello.txt\0clean.txt\0sub/\0"
        status = self.backend.file_status(self.repo)
        self.assertEqual(self.calls[0], (["status", "--short", "--", "."], self.repo))
        self.assertEqual(self.calls[1], (["ls", "--versioned", "--null"], self.repo))
        summary = {os.path.relpath(p, self.repo): (i["sccType"], i["sccAction"], i["sccConflict"])
                   for p, i in status.items()}
        self.assertEqual(summary, {
            "hello.txt": ("bzr", "edit", 0), "new.txt": ("", "", 0), "clean.txt": ("bzr", "", 0),
            "sub": ("bzr", "", 0), "clash.txt": ("bzr", "edit", 1)})
        self.calls.clear()
        self.outputs["status"] = " M  sub/deep.txt\n"
        self.outputs["ls"] = "deep.txt\0"
        status = self.backend.file_status(self.path("sub"), recursive=True)
        self.assertEqual(self.calls, [(["status", "--short", "--", "sub"], self.repo),
                                      (["ls", "--versioned", "--null", "--recursive"], self.path("sub"))])
        self.assertEqual(status[self.path("sub/deep.txt")]["sccAction"], "edit")
        self.assertEqual(self.backend.file_status(os.path.join(self.repo, ".bzr")), {})
        self.assertEqual(self.backend.file_status(self.tmp), {})

    def test_revert(self):
        def status(args):
            return ("+N  added/\n+N  added/file.txt\n M  modified/file.txt\n?   new/\n"
                    " D  missing/\n D  missing/file.txt\n")
        self.outputs["status"] = status
        files = [self.path(f"{d}/file.txt") for d in ("added", "modified", "new", "missing")]
        self.backend.revert(files)
        args, cwd = self.calls[-1]
        self.assertEqual(cwd, self.repo)
        self.assertEqual(args, ["revert", "--", "added", "added/file.txt", "missing/file.txt",
                                "modified/file.txt"])
        # Only untracked paths: nothing runs (bzr revert alone reverts it all).
        self.calls.clear()
        self.outputs["status"] = "?   new/\n"
        self.backend.revert([self.path("new/file.txt")])
        self.assertEqual([c[0][0] for c in self.calls], ["status"])
        # From a subdirectory the paths stay tree-relative.
        self.calls.clear()
        self.outputs["status"] = " M  sub/deep.txt\n"
        self.backend.revert([self.path("sub")], "--no-backup")
        self.assertEqual(self.calls[0], (["status", "--short", "--", "sub"], self.repo))
        self.assertEqual(self.calls[1], (["revert", "--no-backup", "--", "sub"], self.repo))

    def test_diff_and_revisions(self):
        self.outputs["diff"] = base.Result(output=DIFF_OUTPUT, stdout=DIFF_OUTPUT, code=1)
        diff = self.backend.diff([self.path("hello.txt")], "--diff-options -p")
        self.assertEqual(self.calls[-1], (["diff", "--diff-options", "-p", "--", "hello.txt"], self.repo))
        self.assertTrue(diff.startswith("Index: " + self.path("hello.txt") + "\n"))
        self.backend.diff_revisions(self.path("hello.txt"), "3 [merge]", self.path("hello.txt"), "5",
                                    self.path("hello.txt"))
        self.assertEqual(self.calls[-1], (["diff", "-r", "3..5", "--", "hello.txt"], self.repo))
        self.outputs["diff"] = base.Result(stderr="bzr: ERROR: bad", code=3)
        with self.assertRaises(base.SCCError):
            self.backend.diff([self.path("hello.txt")])

    def test_history(self):
        self.outputs["log"] = LOG_OUTPUT
        items = self.backend.history(self.path("hello.txt"), "", 10)
        self.assertEqual(self.calls[-1], (["log", "-v", "--long", "--limit", "10", "--", "hello.txt"], self.repo))
        self.assertEqual([i.version for i in items], ["3", "1.1.1", "2"])
        self.assertEqual({i.path for i in items}, {self.path("hello.txt")})

    def test_cat_checkout_push(self):
        self.outputs["cat"] = "content"
        self.assertEqual(self.backend.cat(self.path("sub/deep.txt"), "-r 2"), "content")
        self.assertEqual(self.calls[-1], (["cat", "-r", "2", "--", "deep.txt"], self.path("sub")))
        target = os.path.join(self.tmp, "clone")
        self.backend.checkout("lp:foo", target, "--stacked")
        self.assertEqual(self.calls[-1], (["branch", "--stacked", "--", "lp:foo", target], self.tmp))
        self.backend.push("bzr+ssh://h/r", self.repo, revisions=["4 [merge]"], options="--overwrite")
        self.assertEqual(self.calls[-1], (["push", "--overwrite", "--revision", "4", "--", "bzr+ssh://h/r"],
                                          self.repo))
        result = self.backend.push("", self.repo, dry_run=True)
        self.assertEqual(result.output, "/usr/bin/bzr push")
        with self.assertRaises(base.SCCError):
            self.backend.push("x", self.repo, revisions=["1", "2"])

    def test_remotes(self):
        self.outputs["info"] = INFO_OUTPUT
        self.assertEqual(self.backend.known_remotes(self.repo), [
            ["/srv/bzr/trunk/", ":parent"], ["bzr+ssh://example.com/srv/repo/", ":push"],
            ["/srv/bzr/submit/", ":submit"]])
        self.assertEqual(self.backend.push_default_repo(self.path("hello.txt")), "bzr+ssh://example.com/srv/repo/")
        self.assertEqual(self.backend.get_value("push_default_repo", self.repo), "bzr+ssh://example.com/srv/repo/")
        self.outputs["info"] = "Standalone tree (format: 2a)\n"
        self.assertEqual(self.backend.push_default_repo(self.repo), "")


@unittest.skipUnless(BZR, "neither bzr nor brz is installed")
class BzrRealToolTest(unittest.TestCase):
    """Komodo's test_bzr cases against the real tool."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="scc-bzr-real-", dir=_scratch_root())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        self.env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": home, "LANG": "C.UTF-8",
                    "BZR_HOME": home, "BRZ_HOME": home, "XDG_CONFIG_HOME": os.path.join(home, ".config"),
                    "BZR_EMAIL": "Komodo Build <kb@example.com>", "BRZ_EMAIL": "Komodo Build <kb@example.com>",
                    "BZR_PLUGIN_PATH": "-site:-user", "BRZ_PLUGIN_PATH": "-site:-user"}
        patcher = mock.patch.object(base, "user_env", lambda: dict(self.env))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.backend = bzrmod.BzrBackend(prefs=lambda: {"bzrExecutable": BZR})
        self.repo = os.path.join(self.tmp, "repo")
        self.bzr("init", "-q", self.repo, cwd=self.tmp)

    def bzr(self, *args, cwd=None):
        result = subprocess.run([BZR] + list(args), cwd=cwd or self.repo, env=self.env, capture_output=True,
                                text=True)
        if result.returncode != 0:
            raise AssertionError(f"bzr {args} failed: {result.stderr}")
        return result.stdout

    def write(self, name, text):
        path = os.path.join(self.repo, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            handle.write(text)
        return path

    def test_status_add_commit_revert(self):
        for name in ("modified", "removed", "missing", "clean"):
            self.write(name, "!")
        self.bzr("add", "-q")
        self.bzr("commit", "-q", "-m", "initial commit")
        for name in ("modified", "added", "new"):
            self.write(name, "@@")
        self.backend.add([os.path.join(self.repo, "added")])
        self.bzr("remove", "-q", "removed")
        os.unlink(os.path.join(self.repo, "missing"))
        items = self.backend.status([os.path.join(self.repo, n) for n in
                                     ("added", "modified", "removed", "missing", "clean")])
        self.assertEqual({i.relative_path: i.status for i in items}, {
            "added": base.STATUS_ADDED, "modified": base.STATUS_MODIFIED, "removed": base.STATUS_DELETED,
            "missing": base.STATUS_DELETED})
        status = self.backend.file_status(self.repo)
        self.assertEqual(status[os.path.join(self.repo, "clean")]["sccAction"], "")
        self.assertEqual(status[os.path.join(self.repo, "modified")]["sccAction"], "edit")
        self.assertEqual(status[os.path.join(self.repo, "new")]["sccType"], "")
        names = ("added", "modified", "removed", "missing", "new", "clean")
        self.backend.revert([os.path.join(self.repo, n) for n in names])
        for name in ("modified", "removed", "missing", "clean"):
            self.assertEqual(open(os.path.join(self.repo, name)).read(), "!")
        self.backend.add([os.path.join(self.repo, "new")])
        result = self.backend.commit([os.path.join(self.repo, "new")], "add new")
        self.assertEqual(result.revision, "2")

    def test_history_and_diff(self):
        name = os.path.join(self.repo, "hello.txt")
        for i in range(10):
            self.write("hello.txt", str(i) * 10)
            if i == 0:
                self.bzr("add", "-q", "hello.txt")
            self.bzr("commit", "-q", "-m", f"commit {i}")
        items = list(reversed(self.backend.history(name)))
        self.assertEqual([i.version for i in items], [str(n + 1) for n in range(10)])
        self.assertEqual([i.message for i in items], [f"commit {n}" for n in range(10)])
        diff = self.backend.diff_revisions(name, items[4].version, name, items[6].version, name)
        self.assertEqual(diff.splitlines()[0], f"Index: {name}")
        self.assertIn("+6666666666", diff)
        self.write("hello.txt", "changed")
        self.assertIn("+changed", self.backend.diff([name]))


if __name__ == "__main__":
    unittest.main()

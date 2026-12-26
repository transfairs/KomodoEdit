"""The Mercurial backend (qtedit/scc_backends/hg.py) against real hg
repositories in temporary directories, ported from Komodo IDE's
scc/test/test_hg.py plus the parsing functions on captured output.

hg runs with a private HOME, an empty HGRCPATH and HGUSER from the
environment; clones and pushes use local paths only.
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from qtedit.scc_backends import base
from qtedit.scc_backends import hg as hgmod

SCRATCH = "/tmp/claude-1000/s/224960078932/scratchpad"
HG = shutil.which("hg")


def _scratch_root():
    if os.path.isdir(os.path.dirname(SCRATCH)):
        os.makedirs(SCRATCH, exist_ok=True)
        return SCRATCH
    return None


class ParsingTest(unittest.TestCase):
    def test_status(self):
        output = "M a b.txt\0A sub/new\0R gone\0! missing\0? unknown\0I ignored\0C clean\0"
        self.assertEqual(hgmod.parse_status(output), [
            ("M", "a b.txt"), ("A", "sub/new"), ("R", "gone"), ("!", "missing"), ("?", "unknown"),
            ("I", "ignored"), ("C", "clean")])

    def test_log(self):
        output = "1\0Ann <a@x>\0002026-12-24 10:00 +0100\0two\nlines\0" "0\0bob\0002026-12-23 10:00 +0100\0one\0"
        items = hgmod.parse_log(output)
        self.assertEqual([(i.version, i.author, i.message) for i in items],
                         [("1", "Ann <a@x>", "two\nlines"), ("0", "bob", "one")])
        self.assertEqual(items[1].date, "2026-12-23 10:00 +0100")

    def test_paths(self):
        output = "default = https://hg.example.com/repo\ndefault:pushurl = ssh://hg@example.com/repo\nup = /srv/up\n"
        self.assertEqual(hgmod.parse_paths(output), {
            "default": "https://hg.example.com/repo", "default:pushurl": "ssh://hg@example.com/repo",
            "up": "/srv/up"})

    def test_scc_info(self):
        self.assertEqual(hgmod.scc_info_for_letter("M")["sccAction"], "edit")
        self.assertEqual(hgmod.scc_info_for_letter("A")["sccAction"], "add")
        self.assertEqual(hgmod.scc_info_for_letter("R")["sccAction"], "delete")
        clean = hgmod.scc_info_for_letter("C")
        self.assertEqual((clean["sccType"], clean["sccAction"], clean["sccOk"], clean["sccStatus"]),
                         ("hg", "", 1, "ok"))
        for letter in "?I":
            info = hgmod.scc_info_for_letter(letter)
            self.assertEqual((info["sccType"], info["sccDirType"], info["sccOk"]), ("", "hg", 0))
        self.assertEqual(hgmod.scc_info_for_letter("!")["sccConflict"], 1)
        self.assertEqual((hgmod.scc_info_for_letter("U")["sccConflict"],
                          hgmod.scc_info_for_letter("U")["sccAction"]), (1, "edit"))
        self.assertEqual(set(clean), set(base.BASE_SCC_INFO))

    def test_fix_diff_paths(self):
        diff = ("diff -r 92ee960a928d Makefile\n--- a/Makefile\n"
                "diff -r 92ee960a928d -r ee960a928d92 src/a b.c\n"
                "diff --git a/x.txt b/x.txt\n")
        lines = hgmod.fix_diff_paths(diff, "/repo").split("\n")
        self.assertEqual(lines[0], "Index: " + os.path.join("/repo", "Makefile"))
        self.assertEqual(lines[1], "--- a/Makefile")
        self.assertEqual(lines[2], "Index: " + os.path.join("/repo", "src", "a b.c"))
        self.assertEqual(lines[3], "Index: " + os.path.join("/repo", "x.txt"))

    def test_get_value(self):
        backend = hgmod.HgBackend(prefs=lambda: {"hgExecutable": "/usr/bin/hg", "hg_uses_externaldiff": True})
        for cmd in ("add", "checkout", "commit", "diff", "history", "remove", "revert", "status", "update",
                    "push", "init", "checkout_branch"):
            self.assertEqual(backend.get_value("supports_command", cmd), "Yes", cmd)
        for cmd in ("pants", "pull", "stage", "edit"):
            self.assertEqual(backend.get_value("supports_command", cmd), "", cmd)
        self.assertEqual(backend.get_value("cmdline_arg_for_diff_revision", "5"), "-r 5")
        self.assertEqual(backend.get_value("external_diff"), "")
        self.assertEqual(backend.get_value("supports_checkout_url", "https://hg.example.com/hg/r"), "Yes")
        self.assertEqual(backend.get_value("push_options"), [["--force", "bool", "options.hg.force.label"]])
        self.assertEqual(backend.get_value("supports_push_feature", "branches"), "Yes")
        self.assertEqual(backend.get_value("supports_push_feature", "tags"), "")
        self.assertEqual(backend.get_value(
            "get_checkout_command_line", '{"repositoryURL": "https://h/r", "locationURL": "/w/r", "options": ""}'),
            "/usr/bin/hg clone https://h/r r")

    def test_push_dry_run(self):
        backend = hgmod.HgBackend(prefs=lambda: {"hgExecutable": "/usr/bin/hg"})
        result = backend.push("/srv/r", "/work", revisions=["bookmark:feat", "default"], options="--force",
                              dry_run=True)
        self.assertEqual(result.output, "/usr/bin/hg push --force --bookmark feat --rev default -- /srv/r")
        with self.assertRaises(base.SCCError):
            backend.push("/srv/r", "/work", tags=["v1"], dry_run=True)

    def test_register(self):
        backend = hgmod.register()
        self.assertIs(base.backend("hg"), backend)


@unittest.skipUnless(HG, "hg is not installed")
class HgTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="scc-hg-", dir=_scratch_root())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        hgrc = os.path.join(self.tmp, "hgrc")
        open(hgrc, "w").close()
        self.env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.home, "LANG": "C.UTF-8",
                    "XDG_CONFIG_HOME": os.path.join(self.home, ".config"), "HGRCPATH": hgrc,
                    "HGUSER": "komodo-test", "HGENCODING": "utf-8"}
        patcher = mock.patch.object(base, "user_env", lambda: dict(self.env))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.backend = hgmod.HgBackend(prefs=lambda: {"hgExecutable": HG})
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        self.hg("init")

    def hg(self, *args, cwd=None, check=True):
        result = subprocess.run([HG] + list(args), cwd=cwd or self.repo, env=dict(self.env, HGPLAIN="1"),
                                capture_output=True, text=True)
        if check and result.returncode != 0:
            raise AssertionError(f"hg {args} failed: {result.stderr}")
        return result.stdout

    def write(self, name, text, root=None):
        path = os.path.join(root or self.repo, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            handle.write(text)
        return path

    def read(self, name, root=None):
        with open(os.path.join(root or self.repo, name)) as handle:
            return handle.read()

    def path(self, name):
        return os.path.join(self.repo, name)

    def commit_all(self, message="commit"):
        self.hg("commit", "-A", "-q", "-m", message)


class HgRepoTest(HgTestBase):
    def test_basics(self):
        self.assertTrue(self.backend.is_functional)
        os.makedirs(self.path("a/b"))
        self.assertEqual(self.backend.get_root(self.path("a/b")), self.repo)
        self.assertEqual(self.backend.get_value("repository_root", self.path("a/b")), self.repo)

    def _status_fixture(self):
        for filename in "modified", "removed", "missing", "clean":
            self.write(filename, "!")
        self.commit_all("initial commit")
        for filename in "modified", "added", "new":
            self.write(filename, "@@")
        self.hg("add", "added")
        self.hg("remove", "removed")
        os.unlink(self.path("missing"))

    def test_status(self):
        self._status_fixture()
        names = ["added", "modified", "removed", "new", "missing", "clean"]
        items = self.backend.status([self.path(n) for n in names], False, "")
        self.assertEqual({i.relative_path: i.status for i in items}, {
            "added": base.STATUS_ADDED, "modified": base.STATUS_MODIFIED, "removed": base.STATUS_DELETED,
            "missing": base.STATUS_CONFLICT})
        for item in items:
            self.assertEqual(item.path, self.path(item.relative_path))
        self.assertEqual(len(self.backend.status([self.repo], False)), 4)
        self.assertEqual(self.backend.status_count([self.repo]), 4)

    def test_status_directories(self):
        self.write("top", "x")
        self.write("sub/deep", "x")
        self.commit_all()
        self.write("top", "y")
        self.write("sub/deep", "y")
        os.makedirs(self.path("sub/inner"))
        flat = {i.relative_path for i in self.backend.status([self.repo], False)}
        self.assertEqual(flat, {"top"})
        deep = {i.relative_path for i in self.backend.status([self.repo], True)}
        self.assertEqual(deep, {"top", os.path.join("sub", "deep")})
        sub = self.backend.status([self.path("sub")], False)
        self.assertEqual([(i.relative_path, i.path) for i in sub], [("deep", self.path("sub/deep"))])
        # From inside a subdirectory too: the paths stay right.
        self.assertEqual([i.path for i in self.backend.status([self.path("sub/deep")])], [self.path("sub/deep")])

    def test_file_status(self):
        self._status_fixture()
        self.write(".hgignore", "syntax: glob\n*.log\n")
        self.hg("add", ".hgignore")
        self.write("debug.log", "x")
        self.write("sub/deep", "x")
        status = self.backend.file_status(self.repo)
        summary = {os.path.relpath(p, self.repo): (i["sccType"], i["sccAction"], i["sccConflict"])
                   for p, i in status.items()}
        self.assertEqual(summary, {
            "modified": ("hg", "edit", 0), "added": ("hg", "add", 0), "removed": ("hg", "delete", 0),
            "missing": ("hg", "", 1), "clean": ("hg", "", 0), "new": ("", "", 0), "debug.log": ("", "", 0),
            ".hgignore": ("hg", "add", 0)})
        for info in status.values():
            self.assertEqual(set(info), set(base.BASE_SCC_INFO))
            self.assertEqual(info["sccDirType"], "hg")
        sub = self.backend.file_status(self.path("sub"))
        self.assertEqual(list(sub), [self.path("sub/deep")])
        self.assertEqual(sub[self.path("sub/deep")]["sccType"], "")
        self.assertIn(self.path("sub/deep"), self.backend.file_status(self.repo, recursive=True))
        self.assertEqual(self.backend.file_status(os.path.join(self.repo, ".hg")), {})
        self.assertEqual(self.backend.file_status(self.home), {})

    def test_merge_conflict(self):
        self.write("c", "base\n")
        self.commit_all("base")
        self.write("c", "one\n")
        self.commit_all("one")
        self.hg("update", "-q", "0")
        self.write("c", "two\n")
        self.commit_all("two")
        self.hg("merge", "-q", "1", "--tool", "internal:fail", check=False)
        self.assertEqual(self.backend.file_status(self.repo)[self.path("c")]["sccConflict"], 1)
        self.assertEqual([(i.relative_path, i.status) for i in self.backend.status([self.repo])],
                         [("c", base.STATUS_CONFLICT)])

    def test_add_and_commit(self):
        name = self.write("hello.txt", "!")
        self.assertEqual(self.hg("status", "--all"), "? hello.txt\n")
        self.backend.add([name], "0644", "(unused)")
        self.assertEqual(self.hg("status", "--all"), "A hello.txt\n")
        result = self.backend.commit([name], "Testing add\n\nbody")
        self.assertEqual(self.hg("status", "--all"), "C hello.txt\n")
        self.assertRegex(result.revision, r"^[0-9a-f]{12}$")
        self.assertEqual(self.hg("log", "-T", "{desc}"), "Testing add\n\nbody")

    def test_add_and_commit_directory(self):
        self.write("outside", "x")
        self.write("sub/a", "a")
        self.backend.add([self.path("sub")])
        self.assertEqual(self.hg("status"), "A sub/a\n? outside\n")
        self.write("other", "o")
        self.hg("add", "other")
        self.backend.commit([self.path("sub")], "only sub")
        self.assertEqual(self.hg("status"), "A other\n? outside\n")

    def test_revert(self):
        self._status_fixture()
        names = ["added", "modified", "removed", "missing", "clean"]
        self.backend.revert([self.path(n) for n in names])
        self.assertEqual(self.read("modified"), "!")
        self.assertEqual(self.read("removed"), "!")
        self.assertEqual(self.read("missing"), "!")
        status = self.hg("status", "--all")
        for line in ("C modified", "C removed", "C missing", "C clean", "? added", "? new"):
            self.assertIn(line + "\n", status)

    def test_revert_directory(self):
        self.write("sub/a", "a")
        self.write("top", "t")
        self.commit_all()
        self.write("sub/a", "changed")
        self.write("top", "changed")
        self.backend.revert([self.path("sub")], "--no-backup")
        self.assertEqual(self.read("sub/a"), "a")
        self.assertEqual(self.read("top"), "changed")
        self.assertFalse(os.path.exists(self.path("sub/a.orig")))

    def test_remove(self):
        name = self.write("hello.txt", "!")
        self.backend.add([name])
        self.backend.commit([name], "About to test remove")
        self.backend.remove([name])
        self.assertEqual(self.hg("status", "--all"), "R hello.txt\n")
        self.assertFalse(os.path.exists(name))
        self.backend.revert([name])
        self.assertEqual(self.hg("status", "--all"), "C hello.txt\n")
        self.write("hello.txt", "changed")
        with self.assertRaises(base.SCCError):
            self.backend.remove([name])
        self.backend.remove([name], force=True)
        self.assertEqual(self.hg("status", "--all"), "R hello.txt\n")

    def test_edit_is_not_supported(self):
        with self.assertRaises(base.SCCError):
            self.backend.edit([self.path("x")])

    def _expected_diff(self, path, old, new):
        return "\n".join([f"Index: {path}", "--- a/hello.txt", "+++ b/hello.txt", "@@ -1,1 +1,1 @@",
                          "-" + old, r"\ No newline at end of file", "+" + new, r"\ No newline at end of file", ""])

    def test_diff(self):
        name = self.write("hello.txt", "0000")
        self.commit_all("initial commit")
        self.write("hello.txt", "1111")
        self.assertEqual(self.backend.diff([name], "--git").replace("\r", ""),
                         self._expected_diff(name, "0000", "1111"))
        plain = self.backend.diff([name])
        self.assertTrue(plain.startswith(f"Index: {name}\n--- a/hello.txt\t"), plain)
        self.assertEqual(self.backend.diff_relative(self.repo, ["hello.txt"], "--git"),
                         self._expected_diff(name, "0000", "1111"))
        self.assertIn("+1111", self.backend.diff([self.repo]))

    def test_history_and_diff_revisions(self):
        name = self.path("hello.txt")
        for i in range(10):
            self.write("hello.txt", str(i) * 10)
            if i == 0:
                self.hg("add", "hello.txt")
            self.hg("commit", "-m", f"commit {i}")
        items = self.backend.history(name, "", -1)
        self.assertEqual(len(items), 10)
        items = list(reversed(items))
        for index, item in enumerate(items):
            self.assertEqual(item.version, str(index))
            self.assertEqual(item.change, "")
            self.assertEqual(item.action, "")
            self.assertEqual(item.message, f"commit {index}")
            self.assertEqual(item.author, "komodo-test")
            self.assertEqual(item.path, name)
        self.assertEqual(len(self.backend.history(name, "", 4)), 4)
        diff = self.backend.diff_revisions(name, items[4].version, name, items[6].version, name, "--git")
        self.assertEqual(diff.replace("\r", ""), self._expected_diff(name, "4444444444", "6666666666"))

    def test_cat(self):
        name = self.write("sub/hello.txt", "one")
        self.commit_all("one")
        self.write("sub/hello.txt", "two")
        self.commit_all("two")
        self.write("sub/hello.txt", "working")
        self.assertEqual(self.backend.cat(name), "two")
        self.assertEqual(self.backend.cat(name, "-r 0"), "one")

    def test_branches_bookmarks_and_checkout_branch(self):
        self.write("hello.txt", "!")
        self.commit_all()
        self.hg("branch", "-q", "feature")
        self.write("hello.txt", "feature")
        self.commit_all("on feature")
        self.assertEqual(self.backend.current_branch(self.repo), "feature")
        self.backend.checkout_branch(self.repo, "default")
        self.assertEqual(self.read("hello.txt"), "!")
        self.assertEqual(self.backend.get_value("current_branch", self.repo), "default")
        self.hg("bookmark", "mark")
        self.assertEqual(self.backend.branches(self.repo), ["default", "feature", "bookmark:mark"])
        self.assertEqual(self.backend.current_branch(self.repo), "bookmark:mark")
        self.backend.checkout_branch(self.repo, "feature")
        self.assertEqual(self.backend.current_branch(self.repo), "feature")
        self.backend.checkout_branch(self.repo, "bookmark:mark")
        self.assertEqual(self.backend.current_branch(self.repo), "bookmark:mark")
        self.assertEqual(self.backend.local_branches_and_tags(self.repo),
                         (["default", "feature", "bookmark:mark"], []))

    def test_init(self):
        target = os.path.join(self.tmp, "new", "repo")
        self.backend.init_repo(target)
        self.assertTrue(os.path.isdir(os.path.join(target, ".hg")))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "new", ".hg")))


class HgRemoteTest(HgTestBase):
    def setUp(self):
        super().setUp()
        self.write("hello.txt", "initial")
        self.commit_all("initial")
        self.dest = os.path.join(self.tmp, "dest")

    def test_checkout_and_update(self):
        output = []
        self.backend.checkout(self.repo, self.dest, "", on_output=output.append)
        self.assertEqual(self.read("hello.txt", self.dest), "initial")
        self.assertIn("updating to branch default", "".join(output))
        self.write("hello.txt", "update")
        self.commit_all("update")
        self.backend.update([os.path.join(self.dest, "hello.txt")])
        self.assertEqual(self.read("hello.txt", self.dest), "update")

    def test_remotes_and_push(self):
        self.backend.checkout(self.repo, self.dest)
        self.assertEqual(self.backend.known_remotes(self.dest), [[self.repo, "default"]])
        self.assertEqual(self.backend.push_default_repo(self.dest), self.repo)
        self.write("hello.txt", "push", root=self.dest)
        self.hg("commit", "-m", "push", cwd=self.dest)
        self.backend.push(self.repo, self.dest)
        self.assertEqual(self.hg("log", "-r", "tip", "-T", "{desc}"), "push")
        # Nothing left to push: not an error.
        self.backend.push("", self.dest)
        with open(os.path.join(self.dest, ".hg", "hgrc"), "a") as handle:
            handle.write("\n[paths]\ndefault-push = /srv/elsewhere\n")
        self.assertEqual(self.backend.get_value("push_default_repo", self.dest), "/srv/elsewhere")
        with self.assertRaises(base.SCCError):
            self.backend.push(os.path.join(self.tmp, "nonexistent"), self.dest)


if __name__ == "__main__":
    unittest.main()

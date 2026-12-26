"""The git backend (qtedit/scc_backends/git.py) against real git
repositories in temporary directories, ported from Komodo IDE's
scc/test/test_git.py plus the parsing functions on captured output.

git runs with a private HOME, no global or system config and a commit
identity from the environment; clones and pushes use local paths only.
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from qtedit.scc_backends import base
from qtedit.scc_backends import git as gitmod

SCRATCH = "/tmp/claude-1000/s/224960078932/scratchpad"
GIT = shutil.which("git")


def _scratch_root():
    root = SCRATCH if os.path.isdir(os.path.dirname(SCRATCH)) else None
    if root:
        os.makedirs(root, exist_ok=True)
    return root


class ParsingTest(unittest.TestCase):
    def test_porcelain_renames_take_their_old_name_field(self):
        output = "R  new.txt\0old.txt\0 M a b.txt\0?? untracked/\0!! ignored.log\0UU both.txt\0"
        self.assertEqual(gitmod.parse_porcelain(output), [
            ("R ", "new.txt", "old.txt"), (" M", "a b.txt", None), ("??", "untracked/", None),
            ("!!", "ignored.log", None), ("UU", "both.txt", None)])

    def test_status_letters(self):
        cases = {"A ": "A", "AM": "A", "M ": "C", " M": "C", "MM": "C", "D ": "D", " D": "D",
                 "R ": "A", "C ": "A", " T": "C", "??": "?", "!!": "?", "UU": "U", "AA": "U",
                 "DD": "U", "UD": "U", "  ": ""}
        for xy, letter in cases.items():
            self.assertEqual(gitmod.status_letter(xy), letter, xy)

    def test_scc_info(self):
        info = gitmod.scc_info_for_letter("C")
        self.assertEqual(set(info), set(base.BASE_SCC_INFO))
        self.assertEqual((info["sccType"], info["sccDirType"], info["sccAction"], info["sccStatus"],
                          info["sccOk"], info["sccNeedSync"]), ("git", "git", "edit", "ok", 1, 0))
        self.assertEqual(gitmod.scc_info_for_letter("A")["sccAction"], "add")
        self.assertEqual(gitmod.scc_info_for_letter("D")["sccAction"], "delete")
        self.assertEqual(gitmod.scc_info_for_letter("H")["sccAction"], "")
        conflict = gitmod.scc_info_for_letter("U")
        self.assertEqual(conflict["sccConflict"], 1)
        unknown = gitmod.scc_info_for_letter("?")
        self.assertEqual((unknown["sccType"], unknown["sccDirType"], unknown["sccOk"], unknown["sccStatus"]),
                         ("", "git", 0, ""))

    def test_log(self):
        output = ("a" * 40 + "\0Ann <ann@x>\0" + "2026-12-24 10:00:00 +0100\0two\n\nbody: x\n\0"
                  + "b" * 40 + "\0Bob <bob@x>\0" + "2026-12-23 10:00:00 +0100\0one\n")
        items = gitmod.parse_log(output)
        self.assertEqual([i.version for i in items], ["a" * 40, "b" * 40])
        self.assertEqual(items[0].message, "two\n\nbody: x")
        self.assertEqual(items[0].author, "Ann <ann@x>")
        self.assertEqual(items[1].date, "2026-12-23 10:00:00 +0100")

    def test_remotes(self):
        output = ("origin\tgit@host:a.git (fetch)\norigin\tgit@host:a.git (push)\n"
                  "up\t/srv/b (fetch)\nup\t/srv/b-push (push)\n")
        self.assertEqual(gitmod.parse_remotes(output), {"origin": "git@host:a.git", "up": "/srv/b-push"})

    def test_fix_diff_paths(self):
        diff = ("diff --git a/x b y/z.txt b/x b y/z.txt\nindex 1..2 100644\n--- a/x\n"
                "diff --git a/old.txt b/new.txt\n"
                'diff --git "a/t\\303\\244b\\tx" "b/t\\303\\244b\\tx"\n')
        fixed = gitmod.fix_diff_paths(diff, "/repo").split("\n")
        self.assertEqual(fixed[0], "Index: " + os.path.join("/repo", "x b y/z.txt"))
        self.assertEqual(fixed[1], "index 1..2 100644")
        self.assertEqual(fixed[3], "Index: " + os.path.join("/repo", "new.txt"))
        self.assertEqual(fixed[4], "Index: " + os.path.join("/repo", "t\u00e4b\tx"))

    def test_get_value(self):
        backend = gitmod.GitBackend(prefs=lambda: {"gitExecutable": "/usr/bin/git"})
        self.assertEqual(backend.get_value("supports_command", "stage"), "Yes")
        self.assertEqual(backend.get_value("supports_command", "edit"), "")
        self.assertEqual(backend.get_value("supports_command", "pants"), "")
        for cmd in ("add", "checkout", "commit", "diff", "history", "remove", "revert", "status",
                    "update", "push", "pull", "pullRebase", "clone", "init", "checkout_branch"):
            self.assertEqual(backend.get_value("supports_command", cmd), "Yes", cmd)
        self.assertEqual(backend.get_value("supports_checkout_url", "git://localhost/hello.git"), "Yes")
        self.assertEqual(backend.get_value("supports_checkout_url", "ssh://localhost/hello.git"), "Yes")
        self.assertEqual(backend.get_value("supports_checkout_url", "svn://localhost/hello"), "")
        self.assertEqual(backend.get_value("cmdline_arg_for_diff_revision", "abc"), "abc")
        self.assertEqual(backend.get_value("external_diff"), "")
        self.assertEqual(backend.get_value("push_options"), [
            ["--force", "bool", "options.git.force.label"], ["--no-thin", "bool", "options.git.no-thin.label"]])
        for feature in ("branches", "multiple_branches", "tags", "multiple_tags"):
            self.assertEqual(backend.get_value("supports_push_feature", feature), "Yes")
        self.assertEqual(backend.get_value("supports_push_feature", "bookmarks"), "")
        self.assertEqual(backend.get_value(
            "get_checkout_command_line",
            '{"repositoryURL": "git://h/r.git", "locationURL": "/home/u/work/r", "options": "--depth 1"}'),
            "/usr/bin/git clone --depth 1 git://h/r.git r")
        self.assertEqual(backend.get_value("get_checkout_command_line", "not json"), "")
        external = gitmod.GitBackend(prefs=lambda: {"git_uses_externaldiff": True})
        self.assertEqual(external.get_value("external_diff"), "1")

    def test_push_dry_run_command_line(self):
        backend = gitmod.GitBackend(prefs=lambda: {"gitExecutable": "/usr/bin/git"})
        with mock.patch.object(backend, "remotes", return_value={"origin": "/srv/r.git"}):
            result = backend.push("/srv/r.git", "/work", revisions=["main"], tags=["v1"],
                                  options="--force", dry_run=True)
        self.assertEqual(result.output, "/usr/bin/git push --force origin main tags/v1")
        with self.assertRaises(base.SCCError):
            backend.push("", "/work", revisions=["main"], dry_run=True)

    def test_register(self):
        backend = gitmod.register()
        self.assertIs(base.backend("git"), backend)
        self.assertTrue(backend.is_dvcs)
        self.assertEqual(backend.ranking_weight, 35)


@unittest.skipUnless(GIT, "git is not installed")
class GitTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="scc-git-", dir=_scratch_root())
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.home, "LANG": "C.UTF-8",
            "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "", "SSH_ASKPASS": "",
            "GIT_AUTHOR_NAME": "Komodo Build", "GIT_AUTHOR_EMAIL": "komodo-build@example.com",
            "GIT_COMMITTER_NAME": "Komodo Build", "GIT_COMMITTER_EMAIL": "komodo-build@example.com",
            "GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "init.defaultBranch", "GIT_CONFIG_VALUE_0": "main",
            "GIT_CONFIG_KEY_1": "protocol.file.allow", "GIT_CONFIG_VALUE_1": "always",
        }
        patcher = mock.patch.object(base, "user_env", lambda: dict(self.env))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.backend = gitmod.GitBackend(prefs=lambda: {"gitExecutable": GIT})
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        self.git("init", "-q")

    def git(self, *args, cwd=None):
        result = subprocess.run([GIT] + list(args), cwd=cwd or self.repo, env=self.env,
                                capture_output=True, text=True)
        if result.returncode != 0:
            raise AssertionError(f"git {args} failed: {result.stderr}")
        return result.stdout

    def write(self, name, text, root=None):
        path = os.path.join(root or self.repo, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            handle.write(text)
        return path

    def read(self, name):
        with open(os.path.join(self.repo, name)) as handle:
            return handle.read()

    def path(self, name):
        return os.path.join(self.repo, name)

    def commit_all(self, message="commit"):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)


class GitRepoTest(GitTestBase):
    def test_basics(self):
        self.assertTrue(self.backend.is_functional)
        self.assertEqual(self.backend.reason_not_functional, "")
        self.assertEqual(self.backend.get_root(self.repo), self.repo)
        os.makedirs(self.path("a/b"))
        self.assertEqual(self.backend.get_root(self.path("a/b")), self.repo)
        self.assertEqual(self.backend.get_value("repository_root", self.path("a/b")), self.repo)
        self.assertIsNone(self.backend.get_root(self.home))

    def test_add_and_commit(self):
        name = self.write("hello.txt", "!")
        self.assertEqual(self.git("status", "--porcelain"), "?? hello.txt\n")
        self.backend.add([name])
        self.assertEqual(self.git("status", "--porcelain"), "A  hello.txt\n")
        result = self.backend.commit([name], "Testing add\n\nwith a body", "")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertRegex(result.revision, r"^[0-9a-f]{7,}$")
        self.assertTrue(self.git("rev-parse", "HEAD").startswith(result.revision))
        self.assertEqual(self.git("log", "-1", "--format=%B").strip(), "Testing add\n\nwith a body")

    def test_add_directory_and_stage_unstage(self):
        self.write("hello.txt", "!")
        self.commit_all()
        self.write("sub/a.txt", "a")
        self.write("sub/b.txt", "b")
        self.backend.add([self.path("sub")])
        self.assertEqual(self.git("status", "--porcelain"), "A  sub/a.txt\nA  sub/b.txt\n")
        self.backend.unstage([self.path("sub/a.txt")])
        self.assertEqual(self.git("status", "--porcelain"), "A  sub/b.txt\n?? sub/a.txt\n")
        self.backend.stage([self.path("sub/a.txt")])
        self.assertEqual(self.git("status", "--porcelain"), "A  sub/a.txt\nA  sub/b.txt\n")

    def test_unstage_without_commits(self):
        name = self.write("hello.txt", "!")
        self.backend.stage([name])
        self.backend.unstage([name])
        self.assertEqual(self.git("status", "--porcelain"), "?? hello.txt\n")

    def _status_fixture(self, sep):
        for prefix in "staged", "unstaged":
            for suffix in "modified", "removed":
                self.write(f"{prefix}{sep}{suffix}", "!")
        self.commit_all("initial commit")
        for prefix in "staged", "unstaged":
            for suffix in "modified", "added":
                self.write(f"{prefix}{sep}{suffix}", "@@")
                if prefix == "staged":
                    self.git("add", f"{prefix}{sep}{suffix}")
        self.git("rm", "-q", f"staged{sep}removed")
        os.unlink(self.path(f"unstaged{sep}removed"))
        return [self.path(f"{p}{sep}{s}") for p in ("staged", "unstaged") for s in ("added", "modified", "removed")]

    def test_status(self):
        files = self._status_fixture(" ")
        items = self.backend.status(files, False, "")
        statuses = {item.relative_path: item.status for item in items}
        self.assertEqual(statuses, {
            "staged added": base.STATUS_ADDED, "staged modified": base.STATUS_MODIFIED,
            "staged removed": base.STATUS_DELETED, "unstaged added": base.STATUS_UNKNOWN,
            "unstaged modified": base.STATUS_MODIFIED, "unstaged removed": base.STATUS_DELETED})
        for item in items:
            self.assertEqual(item.path, self.path(item.relative_path))
        self.assertEqual(self.backend.status_count([self.repo]), 5)

    def test_status_of_directory_recursive_and_ignored(self):
        self.write(".gitignore", "*.log\n")
        self.write("top.txt", "x")
        self.write("sub/deep.txt", "x")
        self.commit_all()
        self.write("sub/deep.txt", "changed")
        self.write("sub/new.txt", "new")
        self.write("debug.log", "ignored")
        flat = {i.relative_path for i in self.backend.status([self.repo], False)}
        self.assertEqual(flat, set())  # only changes in the directory itself
        self.write("fresh/x.txt", "x")
        flat = {i.relative_path for i in self.backend.status([self.repo], False)}
        self.assertEqual(flat, {"fresh"})  # an untracked directory, as git reports it
        os.unlink(self.path("fresh/x.txt"))
        os.rmdir(self.path("fresh"))
        deep = {i.relative_path: i.status for i in self.backend.status([self.repo], True)}
        self.assertEqual(deep, {os.path.join("sub", "deep.txt"): base.STATUS_MODIFIED,
                                os.path.join("sub", "new.txt"): base.STATUS_UNKNOWN})
        sub = {i.relative_path: i.status for i in self.backend.status([self.path("sub")], False)}
        self.assertEqual(sub, {"deep.txt": base.STATUS_MODIFIED, "new.txt": base.STATUS_UNKNOWN})

    def test_status_rename_and_conflict(self):
        self.write("old.txt", "content\n")
        self.write("c.txt", "base\n")
        self.commit_all()
        self.git("mv", "old.txt", "new.txt")
        statuses = {i.relative_path: i.status for i in self.backend.status([self.repo], True)}
        self.assertEqual(statuses, {"new.txt": base.STATUS_ADDED})
        self.git("commit", "-q", "-m", "rename")
        self.git("checkout", "-q", "-b", "other")
        self.write("c.txt", "other\n")
        self.commit_all("other")
        self.git("checkout", "-q", "main")
        self.write("c.txt", "main\n")
        self.commit_all("main")
        subprocess.run([GIT, "merge", "-q", "other"], cwd=self.repo, env=self.env, capture_output=True)
        statuses = {i.relative_path: i.status for i in self.backend.status([self.repo], True)}
        self.assertEqual(statuses, {"c.txt": base.STATUS_CONFLICT})
        info = self.backend.file_status(self.repo)
        self.assertEqual(info[self.path("c.txt")]["sccConflict"], 1)

    def test_file_status(self):
        self.write(".gitignore", "*.log\nbuild/\n")
        self.write("clean.txt", "x")
        self.write("modified.txt", "x")
        self.write("removed.txt", "x")
        self.write("sub/deep.txt", "x")
        self.commit_all()
        self.write("modified.txt", "y")
        self.write("added.txt", "y")
        self.git("add", "added.txt")
        self.git("rm", "-q", "removed.txt")
        self.write("untracked.txt", "y")
        self.write("debug.log", "y")
        self.write("build/out.o", "y")
        self.write("sub/deep.txt", "y")
        status = self.backend.file_status(self.repo)
        action = {os.path.relpath(p, self.repo): (i["sccType"], i["sccAction"]) for p, i in status.items()}
        self.assertEqual(action, {
            ".": ("git", ""), ".gitignore": ("git", ""), "clean.txt": ("git", ""),
            "modified.txt": ("git", "edit"), "added.txt": ("git", "add"), "removed.txt": ("git", "delete"),
            "untracked.txt": ("", ""), "debug.log": ("", ""), "build": ("", "")})
        for info in status.values():
            self.assertEqual(set(info), set(base.BASE_SCC_INFO))
            self.assertEqual(info["sccDirType"], "git")
        sub = self.backend.file_status(self.path("sub"))
        self.assertEqual({os.path.relpath(p, self.repo): i["sccAction"] for p, i in sub.items()},
                         {os.path.join("sub", "deep.txt"): "edit"})
        # An ignored directory: itself outside version control, as Komodo
        # cached it; a directory inside it too.
        build = self.backend.file_status(self.path("build"))
        self.assertEqual(list(build), [self.path("build")])
        self.assertEqual(build[self.path("build")]["sccType"], "")
        os.makedirs(self.path("build/inner"))
        self.write("build/inner/x.o", "x")
        self.assertEqual(list(self.backend.file_status(self.path("build/inner"))), [self.path("build/inner")])
        # The control directory: nothing.
        self.assertEqual(self.backend.file_status(os.path.join(self.repo, ".git")), {})
        self.assertEqual(self.backend.file_status(self.home), {})
        deep = self.backend.file_status(self.repo, recursive=True)
        self.assertEqual(deep[self.path("sub/deep.txt")]["sccAction"], "edit")
        self.assertNotIn(self.path("build/out.o"), deep)
        self.assertNotIn(os.path.join(self.repo, ".git", "HEAD"), deep)

    def test_revert(self):
        files = self._status_fixture("_")
        self.write("staged_modified", "@@@")  # staged, then modified again ("MM")
        self.backend.revert(files + [self.path("staged_modified")])
        self.assertEqual(set(self.git("status", "--porcelain").splitlines()),
                         {"?? staged_added", "?? unstaged_added"})
        for name in ("staged_modified", "staged_removed", "unstaged_modified", "unstaged_removed"):
            self.assertEqual(self.read(name), "!", name)

    def test_revert_directories(self):
        for prefix in "staged", "unstaged":
            for suffix in "modified", "removed":
                self.write(f"{prefix}_{suffix}/file.txt", "!")
        self.commit_all("initial commit")
        for prefix in "staged", "unstaged":
            for suffix in "modified", "added":
                self.write(f"{prefix}_{suffix}/file.txt", "@@")
                if prefix == "staged":
                    self.git("add", f"{prefix}_{suffix}/file.txt")
        self.git("rm", "-q", "staged_removed/file.txt")
        os.unlink(self.path("unstaged_removed/file.txt"))
        for prefix in "staged", "unstaged":
            if os.path.isdir(self.path(f"{prefix}_removed")):
                os.rmdir(self.path(f"{prefix}_removed"))
        files = [self.path(f"{p}_{s}") for p in ("staged", "unstaged") for s in ("added", "modified", "removed")]
        self.backend.revert(files)
        self.assertEqual(set(self.git("status", "--porcelain", "--untracked-files=all").splitlines()),
                         {"?? staged_added/file.txt", "?? unstaged_added/file.txt"})
        for p in ("staged", "unstaged"):
            for s in ("modified", "removed"):
                self.assertEqual(self.read(f"{p}_{s}/file.txt"), "!")
            self.assertEqual(self.read(f"{p}_added/file.txt"), "@@")

    def test_revert_all_and_rename(self):
        self.write("hello.txt", "!")
        self.write("old.txt", "old")
        self.commit_all()
        self.write("hello.txt", "@@")
        self.git("mv", "old.txt", "new.txt")
        self.backend.revert([self.repo])
        self.assertEqual(self.git("status", "--porcelain"), "?? new.txt\n")
        self.assertEqual(self.read("hello.txt"), "!")
        self.assertEqual(self.read("old.txt"), "old")

    def test_remove(self):
        name = self.write("hello.txt", "!")
        self.backend.add([name])
        self.backend.commit([name], "About to test remove")
        self.backend.remove([name])
        self.assertEqual(self.git("status", "--porcelain"), "D  hello.txt\n")
        self.assertFalse(os.path.exists(name))
        self.backend.revert([name])
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertTrue(os.path.exists(name))
        self.write("dir/a.txt", "a")
        self.commit_all()
        self.backend.remove([self.path("dir")])
        self.assertFalse(os.path.exists(self.path("dir")))
        self.write("forced.txt", "x")
        self.commit_all()
        self.write("forced.txt", "changed")
        with self.assertRaises(base.SCCError):
            self.backend.remove([self.path("forced.txt")])
        self.backend.remove([self.path("forced.txt")], force=True)
        self.assertFalse(os.path.exists(self.path("forced.txt")))

    def test_edit_is_not_supported(self):
        with self.assertRaises(base.SCCError):
            self.backend.edit([self.path("hello.txt")])

    def _diff_expected(self, old, new):
        return ["--- a/hello.txt", "+++ b/hello.txt", "@@ -1 +1 @@", "-" + old,
                r"\ No newline at end of file", "+" + new, r"\ No newline at end of file"]

    def test_diff(self):
        name = self.write("hello.txt", "0000")
        self.commit_all("initial commit")
        self.write("hello.txt", "1111")
        lines = self.backend.diff([name]).splitlines()
        self.assertEqual(lines.pop(0), f"Index: {name}")
        self.assertRegex(lines.pop(0), r"^index [0-9a-f]{7,}\.\.[0-9a-f]{7,} 100644$")
        self.assertEqual(lines, self._diff_expected("0000", "1111"))
        # Staged changes show too, and options come before the paths.
        self.git("add", "hello.txt")
        diff = self.backend.diff([name], "--stat")
        self.assertIn("hello.txt | 2 +-", diff)
        self.assertEqual(self.backend.diff([self.repo]).splitlines()[0], f"Index: {name}")

    def test_diff_relative_and_without_commits(self):
        self.write("hello.txt", "0000")
        self.commit_all("initial commit")
        self.write("hello.txt", "1111")
        lines = self.backend.diff_relative(self.repo, ["hello.txt"]).splitlines()
        self.assertEqual(lines.pop(0), "Index: " + self.path("hello.txt"))
        lines.pop(0)
        self.assertEqual(lines, self._diff_expected("0000", "1111"))
        fresh = os.path.join(self.tmp, "fresh")
        os.makedirs(fresh)
        self.git("init", "-q", cwd=fresh)
        self.write("new.txt", "n\n", root=fresh)
        self.git("add", "new.txt", cwd=fresh)
        self.assertIn("+n", self.backend.diff([os.path.join(fresh, "new.txt")]))

    def test_diff_external_runs_difftool(self):
        name = self.write("hello.txt", "0000")
        self.commit_all()
        self.write("hello.txt", "1111")
        marker = os.path.join(self.tmp, "difftool-ran")
        self.env["GIT_CONFIG_COUNT"] = "4"
        self.env.update({"GIT_CONFIG_KEY_2": "diff.tool", "GIT_CONFIG_VALUE_2": "mark",
                         "GIT_CONFIG_KEY_3": "difftool.mark.cmd", "GIT_CONFIG_VALUE_3": f"touch {marker}"})
        self.assertEqual(self.backend.diff([name], external="1"), "")
        self.assertTrue(os.path.exists(marker))

    def test_history_and_diff_revisions(self):
        name = self.path("hello.txt")
        for i in range(10):
            self.write("hello.txt", str(i) * 10)
            self.commit_all(f"commit {i}")
        items = self.backend.history(name, "", -1)
        self.assertEqual(len(items), 10)
        items = list(reversed(items))
        for index, item in enumerate(items):
            self.assertEqual(len(item.version), 40)
            self.assertEqual(item.change, "")
            self.assertEqual(item.action, "")
            self.assertEqual(item.message, f"commit {index}")
            self.assertEqual(item.author, "Komodo Build <komodo-build@example.com>")
            self.assertRegex(item.date, r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4}$")
            self.assertEqual(item.path, name)
        self.assertEqual(len(self.backend.history(name, "", 3)), 3)
        self.assertEqual(len(self.backend.history(self.repo, "", -1)), 10)
        lines = self.backend.diff_revisions(name, items[4].version, name, items[6].version, name).splitlines()
        self.assertEqual(lines.pop(0), f"Index: {name}")
        self.assertTrue(re.match(r"index [0-9a-f]{7,}\.\.[0-9a-f]{7,} 100644$", lines.pop(0)))
        self.assertEqual(lines, self._diff_expected("4444444444", "6666666666"))

    def test_cat(self):
        name = self.write("sub/hello.txt", "committed")
        self.commit_all("one")
        self.write("sub/hello.txt", "second")
        self.commit_all("two")
        self.write("sub/hello.txt", "working")
        self.assertEqual(self.backend.cat(name), "second")
        self.assertEqual(self.backend.cat(name, "HEAD~1"), "committed")

    def test_branches_and_checkout_branch(self):
        self.write("hello.txt", "!")
        self.commit_all()
        self.git("branch", "feature")
        self.git("tag", "v1.0")
        self.assertEqual(self.backend.branches(self.repo), ["feature", "main"])
        self.assertEqual(self.backend.get_value("branches", self.repo), ["feature", "main"])
        self.assertEqual(self.backend.current_branch(self.repo), "main")
        self.assertEqual(self.backend.get_value("tags", self.repo), ["v1.0"])
        self.assertEqual(self.backend.local_branches_and_tags(self.repo), (["feature", "main"], ["v1.0"]))
        self.backend.checkout_branch(self.path("hello.txt"), "feature")
        self.assertEqual(self.backend.get_value("current_branch", self.repo), "feature")
        self.git("checkout", "-q", "--detach")
        self.assertIsNone(self.backend.current_branch(self.repo))

    def test_init(self):
        target = os.path.join(self.tmp, "newrepo")
        output = []
        self.backend.init_repo(target, "", on_output=output.append)
        self.assertTrue(os.path.isdir(os.path.join(target, ".git")))
        self.assertIn("Initialized empty Git repository", "".join(output))
        self.assertEqual(self.git("status", "--porcelain", cwd=target), "")


class GitRemoteTest(GitTestBase):
    """Clone (checkout), pull, push against a local bare repository."""

    def setUp(self):
        super().setUp()
        self.write("hello.txt", "initial")
        self.commit_all("initial")
        self.bare = os.path.join(self.tmp, "remote.git")
        self.git("clone", "-q", "--bare", self.repo, self.bare)
        self.git("remote", "add", "origin", self.bare)
        self.git("fetch", "-q", "origin")
        self.git("branch", "-q", "--set-upstream-to=origin/main", "main")
        self.dest = os.path.join(self.tmp, "dest")

    def test_checkout_command_line(self):
        line = self.backend.checkout_command_line(self.bare, self.dest, "--depth 1")
        self.assertEqual(line, f"{GIT} clone --depth 1 {self.bare} dest")

    def test_checkout_update_and_pull_rebase(self):
        output = []
        self.backend.checkout(self.bare, self.dest, "", on_output=output.append)
        self.assertEqual(open(os.path.join(self.dest, "hello.txt")).read(), "initial")
        self.assertIn("Cloning into", "".join(output))
        self.write("hello.txt", "update")
        self.commit_all("update")
        self.git("push", "-q", "origin", "main")
        self.backend.update([self.dest])
        self.assertEqual(open(os.path.join(self.dest, "hello.txt")).read(), "update")
        self.write("hello.txt", "again")
        self.commit_all("again")
        self.git("push", "-q", "origin", "main")
        self.write("local.txt", "mine", root=self.dest)
        self.git("add", "local.txt", cwd=self.dest)
        self.git("commit", "-q", "-m", "local", cwd=self.dest)
        self.backend.pull_rebase([self.dest])
        self.assertEqual(open(os.path.join(self.dest, "hello.txt")).read(), "again")
        self.assertEqual(self.git("log", "--format=%s", "-1", cwd=self.dest).strip(), "local")
        self.assertEqual(self.git("rev-list", "--merges", "--count", "HEAD", cwd=self.dest).strip(), "0")

    def test_known_remotes_and_default(self):
        self.assertEqual(self.backend.known_remotes(self.repo), [[self.bare, "origin"]])
        self.assertEqual(self.backend.push_default_repo(self.path("hello.txt")), self.bare)
        self.assertEqual(self.backend.get_value("push_default_repo", self.repo), self.bare)
        self.git("remote", "add", "other", "/srv/other.git")
        self.git("config", "branch.main.pushRemote", "other")
        self.assertEqual(self.backend.push_default_repo(self.repo), "/srv/other.git")

    def test_push(self):
        self.write("hello.txt", "push")
        self.commit_all("push")
        self.backend.push(self.bare, self.repo)
        self.assertEqual(self.git("log", "--format=%s", "-1", "main", cwd=self.bare).strip(), "push")
        # Pushed by the remote's name, so origin/main moved too.
        self.assertEqual(self.git("rev-parse", "origin/main").strip(), self.git("rev-parse", "HEAD").strip())

    def test_push_no_remote_repo_and_tags(self):
        self.write("hello.txt", "push")
        self.commit_all("push")
        self.git("tag", "v2")
        self.backend.push("", self.repo)
        self.assertEqual(self.git("log", "--format=%s", "-1", "main", cwd=self.bare).strip(), "push")
        self.backend.push(self.bare, self.repo, revisions=["main"], tags=["v2"])
        self.assertEqual(self.git("tag", "-l", cwd=self.bare).split(), ["v2"])


if __name__ == "__main__":
    unittest.main()

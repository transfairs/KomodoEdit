"""vcs.py and conflicts.py against real temporary git repositories."""

import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest

from qtedit import conflicts, vcs

GIT = shutil.which("git")

# Neither the user's nor the system's git configuration.
GIT_ENV = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_AUTHOR_NAME": "Ada Tester",
    "GIT_AUTHOR_EMAIL": "ada@example.invalid",
    "GIT_COMMITTER_NAME": "Ada Tester",
    "GIT_COMMITTER_EMAIL": "ada@example.invalid",
    "GIT_TERMINAL_PROMPT": "0",
}


class GitEnv:
    """Mixin: an isolated git environment and a fresh repository."""

    def setUp(self):
        super().setUp()
        self._saved_env = {key: os.environ.get(key) for key in GIT_ENV}
        os.environ.update(GIT_ENV)
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.git("init", "-q", "-b", "main")

    def tearDown(self):
        for key, value in self._saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(self.root, ignore_errors=True)
        super().tearDown()

    def git(self, *args):
        return subprocess.run(["git", "-C", self.root, *args], check=True,
                              capture_output=True, text=True).stdout

    def write(self, name, text):
        path = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", newline="") as f:
            f.write(text)
        return path

    def commit(self, name, text, message):
        self.write(name, text)
        self.git("add", name)
        self.git("commit", "-q", "-m", message)

    def make_conflict(self, name="a.txt"):
        """main and feature changed the same line; main merges feature."""
        self.commit(name, "one\ntwo\nthree\n", "start")
        self.git("checkout", "-q", "-b", "feature")
        self.commit(name, "one\nTWO (feature)\nthree\n", "feature change")
        self.git("checkout", "-q", "main")
        self.commit(name, "one\ntwo (main)\nthree\n", "main change")
        return vcs.git_merge(self.root, "feature")


@unittest.skipUnless(GIT, "git is not installed")
class VcsTestCase(GitEnv, unittest.TestCase):
    def test_repo_root(self):
        path = self.write("sub/dir/f.txt", "x\n")
        self.assertEqual(vcs.repo_root(path), self.root)
        self.assertEqual(vcs.repo_root(os.path.dirname(path)), self.root)
        self.assertEqual(vcs.relative_path(self.root, path), "sub/dir/f.txt")
        outside = tempfile.mkdtemp()
        try:
            self.assertIsNone(vcs.repo_root(os.path.join(outside, "f.txt")))
        finally:
            shutil.rmtree(outside)

    def test_blame(self):
        self.commit("f.py", "a = 1\nb = 2\n", "first")
        self.commit("f.py", "a = 1\nb = 3\nc = 4\n", "second line changed")
        lines = vcs.git_blame(self.root, "f.py")
        self.assertEqual(len(lines), 3)
        self.assertEqual([line.summary for line in lines],
                         ["first", "second line changed", "second line changed"])
        self.assertEqual(lines[0].author, "Ada Tester")
        self.assertTrue(lines[0].committed)
        self.assertGreater(lines[0].author_time, 0)
        self.assertEqual(len(lines[0].short_hash), 8)
        # The buffer as it is now, unsaved lines included.
        lines = vcs.git_blame(self.root, "f.py", "new first line\na = 1\nb = 3\nc = 4\n")
        self.assertEqual(len(lines), 4)
        self.assertFalse(lines[0].committed)
        self.assertEqual(lines[1].summary, "first")

    def test_show(self):
        self.commit("f.py", "a = 1\n", "the subject")
        commit = vcs.git_blame(self.root, "f.py")[0].commit
        shown = vcs.git_show(self.root, commit)
        self.assertIn("the subject", shown)
        self.assertIn("+a = 1", shown)

    def test_branches(self):
        self.commit("f.txt", "1\n", "one")
        self.assertEqual(vcs.current_branch(self.root), "main")
        ok, _out = vcs.git_create_branch(self.root, "topic")
        self.assertTrue(ok)
        self.assertEqual(vcs.current_branch(self.root), "topic")
        ok, _out = vcs.git_create_branch(self.root, "later", checkout=False)
        self.assertTrue(ok)
        self.assertEqual(vcs.current_branch(self.root), "topic")
        branches = {b.name: b for b in vcs.git_branches(self.root)}
        self.assertEqual(set(branches), {"main", "topic", "later"})
        self.assertTrue(branches["topic"].current)
        self.assertEqual(branches["main"].subject, "one")
        self.assertTrue(vcs.git_checkout(self.root, "main")[0])
        self.assertTrue(vcs.git_rename_branch(self.root, "later", "renamed")[0])
        self.assertTrue(vcs.git_delete_branch(self.root, "renamed")[0])
        self.assertEqual({b.name for b in vcs.git_branches(self.root)}, {"main", "topic"})
        ok, output = vcs.git_create_branch(self.root, "bad name")
        self.assertFalse(ok)
        self.assertTrue(output)
        # Unmerged work needs the forced delete.
        vcs.git_checkout(self.root, "topic")
        self.commit("f.txt", "2\n", "two")
        vcs.git_checkout(self.root, "main")
        self.assertFalse(vcs.git_delete_branch(self.root, "topic")[0])
        self.assertTrue(vcs.git_delete_branch(self.root, "topic", force=True)[0])

    def test_remote_branches(self):
        self.commit("f.txt", "1\n", "one")
        self.git("checkout", "-q", "-b", "shared")
        self.commit("f.txt", "2\n", "two")
        self.git("checkout", "-q", "main")
        clone = os.path.realpath(tempfile.mkdtemp())
        try:
            subprocess.run(["git", "clone", "-q", self.root, clone], check=True, capture_output=True)
            names = {(b.name, b.remote) for b in vcs.git_branches(clone)}
            self.assertIn(("origin/shared", True), names)
            self.assertNotIn(("origin/HEAD", True), names)
            ok, output = vcs.git_checkout(clone, "origin/shared")
            self.assertTrue(ok, output)
            self.assertEqual(vcs.current_branch(clone), "shared")
            local = {b.name: b for b in vcs.git_branches(clone) if not b.remote}
            self.assertEqual(local["shared"].upstream, "origin/shared")
        finally:
            shutil.rmtree(clone)

    def test_detached(self):
        self.commit("f.txt", "1\n", "one")
        self.commit("f.txt", "2\n", "two")
        self.git("checkout", "-q", "HEAD~1")
        self.assertTrue(vcs.current_branch(self.root).startswith("(detached at "))

    def test_merge_conflict(self):
        ok, output = self.make_conflict()
        self.assertFalse(ok)
        self.assertIn("a.txt", output)  # in the locale's words
        self.assertTrue(vcs.merge_in_progress(self.root))
        self.assertEqual(vcs.conflicted_files(self.root), ["a.txt"])
        status = {s.path: s for s in vcs.git_status(self.root)}
        self.assertTrue(status["a.txt"].is_conflicted)
        self.assertFalse(status["a.txt"].is_staged)
        with open(os.path.join(self.root, "a.txt")) as f:
            self.assertTrue(conflicts.has_conflicts(f.read()))
        self.assertTrue(vcs.git_merge_abort(self.root)[0])
        self.assertFalse(vcs.merge_in_progress(self.root))

    def test_take_side_and_resolve(self):
        self.make_conflict()
        ok, _out = vcs.git_take_side(self.root, "a.txt", "theirs")
        self.assertTrue(ok)
        self.assertEqual(vcs.conflicted_files(self.root), [])
        with open(os.path.join(self.root, "a.txt")) as f:
            self.assertEqual(f.read(), "one\nTWO (feature)\nthree\n")
        ok, out = vcs.git_commit(self.root, "merged")
        self.assertTrue(ok, out)
        self.assertFalse(vcs.merge_in_progress(self.root))


class ConflictsTestCase(unittest.TestCase):
    TEXT = textwrap.dedent("""\
        before
        <<<<<<< HEAD
        ours 1
        ours 2
        =======
        theirs
        >>>>>>> feature
        middle
        <<<<<<< HEAD
        =======
        added
        >>>>>>> feature
        after
        """)

    def test_parse(self):
        parts = conflicts.parse(self.TEXT)
        self.assertEqual(len(parts), 5)
        self.assertEqual(parts[0], "before\n")
        first, second = conflicts.conflicts_of(parts)
        self.assertEqual(first.ours, "ours 1\nours 2\n")
        self.assertEqual(first.theirs, "theirs\n")
        self.assertIsNone(first.base)
        self.assertEqual((first.ours_label, first.theirs_label), ("HEAD", "feature"))
        self.assertEqual(second.ours, "")
        self.assertEqual(second.theirs, "added\n")
        self.assertEqual(conflicts.render(parts, [None, None]), self.TEXT)

    def test_resolutions(self):
        parts = conflicts.parse(self.TEXT)
        first, second = conflicts.conflicts_of(parts)
        text = conflicts.render(parts, [first.text_for(conflicts.THEIRS),
                                        second.text_for(conflicts.OURS_THEN_THEIRS)])
        self.assertEqual(text, "before\ntheirs\nmiddle\nadded\nafter\n")
        self.assertFalse(conflicts.has_conflicts(text))
        self.assertEqual(first.text_for(conflicts.THEIRS_THEN_OURS), "theirs\nours 1\nours 2\n")

    def test_diff3_base(self):
        text = "<<<<<<< ours\na\n||||||| base\nb\n=======\nc\n>>>>>>> theirs\n"
        (conflict,) = conflicts.conflicts_of(conflicts.parse(text))
        self.assertEqual((conflict.ours, conflict.base, conflict.theirs), ("a\n", "b\n", "c\n"))

    def test_crlf_and_missing_final_newline(self):
        text = "x\r\n<<<<<<< HEAD\r\na\r\n=======\r\nb\r\n>>>>>>> f\r\nlast"
        parts = conflicts.parse(text)
        (conflict,) = conflicts.conflicts_of(parts)
        self.assertEqual(conflict.ours, "a\r\n")
        self.assertEqual(conflicts.render(parts, [conflict.text_for(conflicts.OURS)]), "x\r\na\r\nlast")
        self.assertEqual(conflicts.render(parts, [None]), text)

    def test_not_conflicts(self):
        for text in ("<<<<<<< HEAD\nno end\n", "=======\n>>>>>>> x\n", "<<<<<<<<< long\n=======\n>>>>>>> x\n"):
            self.assertFalse(conflicts.has_conflicts(text), text)
            self.assertEqual(conflicts.render(conflicts.parse(text), []), text)

    def test_ours_without_final_newline_joined(self):
        conflict = conflicts.Conflict(ours="a", theirs="b\n")
        self.assertEqual(conflict.text_for(conflicts.OURS_THEN_THEIRS), "a\nb\n")


if __name__ == "__main__":
    unittest.main()

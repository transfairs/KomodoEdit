"""Git integration -- no Qt, no XPCOM.

Legacy Komodo Edit has no working VCS/SCC backend to port or reimplement
against: `koIFileStatusService.idl`'s `koIFileStatusChecker` interface only
ever got a disk-mtime implementation (`KoDiskFileChecker`,
src/filesystem/fileStatusUtils.p.py:263-297); `koChangeTracker.py` builds a
`koSCC?type=git` contract ID that resolves to nothing, and the one project-
tree SCC context-menu hook (project_places_SPV.js) calls a function that's
never defined anywhere in this tree. SCC was a commercial Komodo IDE
feature that never shipped in Edit's open-source code. This module is a
from-scratch build, informed only by the status vocabulary that survives in
skin/global/components/scc.less (ok/add/delete/edit/conflict) as rough
orientation, not a port of anything.

Thin subprocess wrapper around the `git` CLI -- no GitPython/pygit2
dependency, matching the rest of this project's "wrap the real tool" style
(codeintel_client.py drives a real process; this does too).
"""
import os
import subprocess
from dataclasses import dataclass

from qtedit import environ, shell


@dataclass
class FileStatus:
    path: str
    index_code: str  # git status --porcelain's X column (staged state)
    worktree_code: str  # Y column (unstaged state)

    @property
    def is_untracked(self):
        return self.index_code == "?" and self.worktree_code == "?"

    @property
    def is_staged(self):
        return self.index_code not in (" ", "?") and not self.is_conflicted

    @property
    def is_conflicted(self):
        """Unmerged (git status's DD AU UD UA DU AA UU)."""
        return f"{self.index_code}{self.worktree_code}" in CONFLICT_CODES


CONFLICT_CODES = ("DD", "AU", "UD", "UA", "DU", "AA", "UU")


@dataclass
class LogEntry:
    short_hash: str
    author: str
    date: str
    subject: str


def _run(base_dir, args, input=None):
    try:
        result = subprocess.run(
            ["git", "-C", base_dir, *args],
            capture_output=True,
            text=True,
            # git writes UTF-8, not the locale's encoding (cp1252 on Windows)
            encoding="utf-8",
            errors="replace",
            input=input,
            env=environ.user_environment(),
            creationflags=shell.NO_WINDOW,
        )
    except (FileNotFoundError, OSError) as exc:
        # `git` not on PATH at all (e.g. the packaged Snap's confinement
        # doesn't expose it) -- every caller already branches on a non-zero
        # code, so surface it the same way rather than letting an
        # unhandled exception blow up whatever UI action triggered this
        # (is_git_repo() is called from main_window.py's project-tree
        # refresh, so this used to take down the whole Project tab).
        return 1, "", str(exc)
    return result.returncode, result.stdout, result.stderr


def is_git_repo(base_dir):
    code, out, _err = _run(base_dir, ["rev-parse", "--is-inside-work-tree"])
    return code == 0 and out.strip() == "true"


def git_status(base_dir):
    code, out, _err = _run(base_dir, ["status", "--porcelain=v1"])
    if code != 0:
        return []
    statuses = []
    for line in out.splitlines():
        if not line:
            continue
        index_code, worktree_code = line[0], line[1]
        path = line[3:]
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        statuses.append(FileStatus(path=path, index_code=index_code, worktree_code=worktree_code))
    return statuses


def git_diff(base_dir, path, staged=False):
    args = ["diff", "--cached"] if staged else ["diff"]
    args += ["--", path]
    code, out, err = _run(base_dir, args)
    return out if code == 0 else err


def git_diff_head(base_dir, path):
    """The file's changes against the last commit, staged or not."""
    code, out, err = _run(base_dir, ["diff", "HEAD", "--", path])
    return out if code == 0 else err


def git_stage(base_dir, paths):
    _run(base_dir, ["add", "--", *paths])


def git_unstage(base_dir, paths):
    _run(base_dir, ["reset", "--", *paths])


def git_commit(base_dir, message):
    code, out, err = _run(base_dir, ["commit", "-m", message])
    return code == 0, out if code == 0 else err


def git_log(base_dir, limit=50):
    fmt = "%h\x1f%an\x1f%ad\x1f%s"
    code, out, _err = _run(
        base_dir, ["log", f"--pretty=format:{fmt}", "--date=short", f"-{limit}"]
    )
    if code != 0:
        return []
    entries = []
    for line in out.splitlines():
        if not line:
            continue
        parts = line.split("\x1f")
        if len(parts) != 4:
            continue
        short_hash, author, date, subject = parts
        entries.append(LogEntry(short_hash=short_hash, author=author, date=date, subject=subject))
    return entries


def repo_root(path):
    """The top directory of the git work tree holding path (a file or a
    directory), or None."""
    directory = path if os.path.isdir(path) else os.path.dirname(path)
    if not directory or not os.path.isdir(directory):
        return None
    code, out, _err = _run(directory, ["rev-parse", "--show-toplevel"])
    if code != 0 or not out.strip():
        return None
    return os.path.normpath(out.strip())


def relative_path(root, path):
    """path below root, as git wants it (forward slashes)."""
    rel = os.path.relpath(os.path.realpath(path), os.path.realpath(root))
    return rel.replace(os.sep, "/")


# -- blame ---------------------------------------------------------------------

UNCOMMITTED = "0" * 40


@dataclass
class BlameLine:
    commit: str  # full hash; UNCOMMITTED for lines not committed yet
    author: str
    author_time: int  # seconds since the epoch
    summary: str

    @property
    def short_hash(self):
        return self.commit[:8]

    @property
    def committed(self):
        return self.commit != UNCOMMITTED


def blame_args(rel_path, with_contents=True):
    """git blame's arguments for a file; with_contents reads the text to
    blame from stdin (the editor's buffer, saved or not)."""
    args = ["blame", "--porcelain"]
    if with_contents:
        args += ["--contents", "-"]
    return args + ["--", rel_path]


def parse_blame(output):
    """`git blame --porcelain` output: one BlameLine per line of the file,
    in order."""
    commits = {}
    lines = []
    current = None
    for line in output.splitlines():
        if current is None:
            parts = line.split()
            if len(parts) < 3:
                continue
            current = commits.setdefault(parts[0], {"commit": parts[0]})
        elif line.startswith("\t"):
            info = current
            lines.append(BlameLine(info["commit"], info.get("author", ""),
                                   int(info.get("author-time", "0") or 0), info.get("summary", "")))
            current = None
        else:
            key, _sep, value = line.partition(" ")
            if key in ("author", "author-time", "summary"):
                current[key] = value
    return lines


def git_blame(root, rel_path, text=None):
    """[BlameLine]; text: the contents to blame instead of the file's."""
    code, out, _err = _run(root, blame_args(rel_path, text is not None), input=text)
    return parse_blame(out) if code == 0 else []


def git_show(root, commit):
    """A commit's message and patch, for the diff window."""
    code, out, err = _run(root, ["show", "--stat", "--patch", "--format=medium", commit])
    return out if code == 0 else err


# -- branches ------------------------------------------------------------------

@dataclass
class Branch:
    name: str  # short name: main, origin/main
    remote: bool
    current: bool
    upstream: str
    commit: str  # short hash
    subject: str


def git_branches(root):
    """Local branches, then remote-tracking ones (without origin/HEAD)."""
    fmt = "%(HEAD)%00%(refname)%00%(refname:short)%00%(upstream:short)%00%(objectname:short)%00%(subject)"
    code, out, _err = _run(root, ["for-each-ref", f"--format={fmt}", "refs/heads", "refs/remotes"])
    if code != 0:
        return []
    branches = []
    for line in out.splitlines():
        parts = line.split("\0")
        if len(parts) != 6:
            continue
        head, refname, short, upstream, commit, subject = parts
        if refname.startswith("refs/remotes/") and refname.endswith("/HEAD"):
            continue
        branches.append(Branch(short, refname.startswith("refs/remotes/"), head == "*",
                               upstream, commit, subject))
    return branches


def current_branch(root):
    """The checked out branch's name; "(detached at abc1234)" without one;
    "" outside a repository."""
    code, out, _err = _run(root, ["symbolic-ref", "--short", "-q", "HEAD"])
    if code == 0 and out.strip():
        return out.strip()
    code, out, _err = _run(root, ["rev-parse", "--short", "HEAD"])
    if code == 0 and out.strip():
        return f"(detached at {out.strip()})"
    return ""


def _result(code, out, err):
    return code == 0, (out + err).strip()


def git_checkout(root, branch):
    """Switch to a branch; a remote-tracking one gets a local branch
    tracking it (git's DWIM)."""
    if "/" in branch and not _local_branch_exists(root, branch):
        remote_branch = branch.split("/", 1)[1]
        if not _local_branch_exists(root, remote_branch):
            return _result(*_run(root, ["checkout", "--track", branch]))
        branch = remote_branch
    return _result(*_run(root, ["checkout", branch]))


def _local_branch_exists(root, name):
    code, _out, _err = _run(root, ["show-ref", "--verify", "--quiet", f"refs/heads/{name}"])
    return code == 0


def git_create_branch(root, name, start="", checkout=True):
    if checkout:
        args = ["checkout", "-b", name]
    else:
        args = ["branch", name]
    return _result(*_run(root, args + ([start] if start else [])))


def git_rename_branch(root, old, new):
    return _result(*_run(root, ["branch", "-m", old, new]))


def git_delete_branch(root, name, force=False):
    return _result(*_run(root, ["branch", "-D" if force else "-d", name]))


def git_merge(root, branch):
    """Merge a branch into the current one. (ok, output); conflicts leave
    the merge in progress (merge_in_progress)."""
    return _result(*_run(root, ["merge", "--no-edit", branch]))


def merge_in_progress(root):
    code, _out, _err = _run(root, ["rev-parse", "-q", "--verify", "MERGE_HEAD"])
    return code == 0


def git_merge_abort(root):
    return _result(*_run(root, ["merge", "--abort"]))


# -- conflicts -----------------------------------------------------------------

def conflicted_files(root):
    """Paths (relative to root) with unresolved conflicts."""
    code, out, _err = _run(root, ["diff", "--name-only", "--diff-filter=U"])
    if code != 0:
        return []
    return [line for line in out.splitlines() if line]


def git_take_side(root, rel_path, side):
    """Resolve a whole file with one side: "ours" or "theirs"."""
    ok, output = _result(*_run(root, ["checkout", f"--{side}", "--", rel_path]))
    if ok:
        git_stage(root, [rel_path])
    return ok, output


def git_mark_resolved(root, rel_path):
    return _result(*_run(root, ["add", "--", rel_path]))

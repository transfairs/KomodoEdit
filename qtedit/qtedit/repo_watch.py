"""Notices when a git repository changes on disk, so the file status
(scc_ui's status service: Places, the tabs, the Version Control pane)
and the blame margins follow commits, checkouts and stages made outside
qtedit.

Komodo IDE's file status service did this with file notifications plus
a check whenever the window came back to the front. Here a
QFileSystemWatcher watches the git directory (index, HEAD, MERGE_HEAD
and packed-refs are entries of it, and git replaces them by renaming,
which a watch on the file itself would lose) and refs/heads, where a
commit moves the branch. The window also calls check() when it becomes
active, for changes to work tree files that no watch covers.
"""
import os

from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer, Signal

from qtedit import vcs

# git touches several entries per command (index.lock, then index):
# wait for it to finish.
DEBOUNCE_MS = 300


def git_dir(root):
    """The git directory of the work tree at root (a worktree's .git is
    a file naming it), or None."""
    code, out, _err = vcs._run(root, ["rev-parse", "--absolute-git-dir"])
    if code != 0 or not out.strip():
        return None
    return os.path.normpath(out.strip())


def head_commit(root):
    code, out, _err = vcs._run(root, ["rev-parse", "--verify", "-q", "HEAD"])
    return out.strip() if code == 0 else ""


class RepoWatcher(QObject):
    # Something in the repository changed; head_moved also says whether
    # HEAD now names another commit (commit, checkout, merge, reset).
    changed = Signal(bool)  # head_moved

    def __init__(self, parent=None):
        super().__init__(parent)
        self.root = None
        self._head = ""
        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(self._schedule)
        self._watcher.fileChanged.connect(self._schedule)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(DEBOUNCE_MS)
        self._timer.timeout.connect(self.check)

    def watched(self):
        return self._watcher.directories() + self._watcher.files()

    def watch(self, root):
        """Watch the repository at root (None stops watching)."""
        if root == self.root:
            return
        self.stop()
        self.root = root
        if root is None:
            return
        directory = git_dir(root)
        if directory is None:
            self.root = None
            return
        paths = [directory]
        heads = os.path.join(directory, "refs", "heads")
        if os.path.isdir(heads):
            paths.append(heads)
        self._watcher.addPaths(paths)
        self._head = head_commit(root)

    def stop(self):
        self._timer.stop()
        watched = self.watched()
        if watched:
            self._watcher.removePaths(watched)
        self.root = None
        self._head = ""

    def _schedule(self, _path=""):
        self._timer.start()

    def check(self):
        """Tell the listeners now (as after a change)."""
        self._timer.stop()
        if self.root is None:
            return
        head = head_commit(self.root)
        moved = head != self._head
        self._head = head
        self.changed.emit(moved)

"""File > Source Control for one window: blame, the file's diff,
branches and merge conflicts (git, through vcs.py).

Komodo Edit 12.10 has no source control. Komodo IDE kept its Source
Control submenu in the File menu after Refresh Status (which refreshes
the file status), so qtedit's goes there too, and into the editor's
context menu.
"""
import os

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QMessageBox

from qtedit import vcs
from qtedit.blame import Blame
from qtedit.menus import Command
from qtedit.scc_dialogs import BranchesDialog, ConflictWindow

MENU = {
    "type": "menu", "id": "menu_scc", "label": "Source Control", "accesskey": "o",
    "children": [
        {"type": "menuitem", "label": "Diff", "accesskey": "D", "command": "cmd_SCCdiff"},
        {"type": "menuitem", "label": "Blame", "accesskey": "B", "command": "cmd_SCCblame"},
        {"type": "separator"},
        {"type": "menuitem", "label": "Branches...", "accesskey": "r", "command": "cmd_SCCbranches"},
        {"type": "menuitem", "label": "Resolve Conflicts...", "accesskey": "C",
         "command": "cmd_SCCresolveConflicts"},
        {"type": "menuitem", "label": "Abort Merge", "accesskey": "A", "command": "cmd_SCCmergeAbort"},
    ],
}
# Where it goes: after this item of the File menu, and of the editor's
# context menu (for files in a repository).
FILE_MENU_ANCHOR = "menu_refreshStatus"
EDITOR_CONTEXT_ANCHOR = "editor_context_quick_bookmarks_menu"


def insert_menu(nodes):
    """menus.json's menubar nodes with the Source Control submenu in
    the File menu (a copy where changed)."""
    result = []
    for node in nodes:
        if node.get("id") == "menu_file":
            children = []
            for child in node["children"]:
                children.append(child)
                if child.get("id") == FILE_MENU_ANCHOR:
                    children.append(MENU)
            node = dict(node, children=children)
        result.append(node)
    return result


class SourceControl(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self._conflict_windows = {}  # path -> ConflictWindow

    # Where things are ------------------------------------------------------------------

    def _file(self):
        editor = self.window._editor()
        path = getattr(editor, "filepath", None) if editor is not None else None
        return editor, path

    def root(self):
        """The repository of the current file, else of the project."""
        _editor, path = self._file()
        if path:
            root = vcs.repo_root(path)
            if root:
                return root
        project_dir = self.window.current_project_dir()
        if project_dir:
            return vcs.repo_root(project_dir)
        return None

    def _file_in_repo(self):
        _editor, path = self._file()
        return bool(path) and vcs.repo_root(path) is not None

    # Commands ---------------------------------------------------------------------------

    def commands(self):
        return {
            "cmd_SCCdiff": Command(self.diff, enabled=self._file_in_repo),
            "cmd_SCCblame": Command(self.toggle_blame, enabled=self._file_in_repo,
                                    checked=self.blame_shown),
            "cmd_SCCbranches": Command(self.branches, enabled=lambda: self.root() is not None),
            "cmd_SCCresolveConflicts": Command(self.resolve_conflicts, enabled=self._has_conflicts),
            "cmd_SCCmergeAbort": Command(self.abort_merge, enabled=self._merging),
        }

    def _has_conflicts(self):
        root = self.root()
        return root is not None and bool(vcs.conflicted_files(root))

    def _merging(self):
        root = self.root()
        return root is not None and vcs.merge_in_progress(root)

    # Diff -----------------------------------------------------------------------------

    def diff(self):
        _editor, path = self._file()
        root = vcs.repo_root(path) if path else None
        if root is None:
            return
        rel = vcs.relative_path(root, path)
        text = vcs.git_diff_head(root, rel)
        self.window.show_diff_window(text or "(no changes)", f"Diff: {rel}", cwd=root)

    # Blame ----------------------------------------------------------------------------

    def blame_of(self, editor):
        return getattr(editor, "_scc_blame", None)

    def blame_shown(self):
        editor, _path = self._file()
        return editor is not None and self.blame_of(editor) is not None

    def toggle_blame(self):
        editor, path = self._file()
        if editor is None:
            return
        blame = self.blame_of(editor)
        if blame is not None:
            blame.stop()
            editor._scc_blame = None
            return
        root = vcs.repo_root(path) if path else None
        if root is None:
            return
        blame = Blame(editor, root, path)
        blame.commitRequested.connect(lambda commit, r=root: self.show_commit(r, commit))
        blame.failed.connect(lambda message: self.window.status_bar.showMessage(
            f"Blame: {message.splitlines()[0] if message else 'git failed'}", 6000))
        editor._scc_blame = blame
        return blame

    def show_commit(self, root, commit):
        self.window.show_diff_window(vcs.git_show(root, commit), f"Commit {commit[:8]}", cwd=root)

    def refresh_blames(self):
        """After a commit or a checkout: blame every blamed buffer again."""
        for editor in self.window._all_code_editors():
            blame = self.blame_of(editor)
            if blame is not None:
                blame.refresh()

    # Branches -------------------------------------------------------------------------

    def branches(self, root=None):
        root = root or self.root()
        if root is None:
            return None
        dialog = BranchesDialog(root, self.window)
        dialog.changed.connect(self.work_tree_changed)
        dialog.conflictsFound.connect(lambda paths, r=root: self._merge_conflicts(r, paths))
        dialog.setModal(True)
        dialog.show()
        return dialog

    def work_tree_changed(self):
        """Files may have changed on disk (checkout, merge, abort)."""
        self.window.check_disk_files()
        self.window._refresh_vcs()
        self.refresh_blames()

    def _merge_conflicts(self, root, paths):
        answer = QMessageBox.question(
            self.window, "Merge",
            f"The merge stopped with conflicts in {len(paths)} file(s):\n\n"
            + "\n".join(paths[:10]) + ("\n..." if len(paths) > 10 else "")
            + "\n\nResolve the first one now?")
        if answer == QMessageBox.StandardButton.Yes:
            self.open_conflict(root, paths[0])

    # Conflicts ------------------------------------------------------------------------

    def resolve_conflicts(self):
        root = self.root()
        if root is None:
            return None
        conflicted = vcs.conflicted_files(root)
        if not conflicted:
            return None
        _editor, path = self._file()
        rel = vcs.relative_path(root, path) if path else None
        return self.open_conflict(root, rel if rel in conflicted else conflicted[0])

    def open_conflict(self, root, rel_path):
        path = os.path.join(root, *rel_path.split("/"))
        window = self._conflict_windows.get(path)
        if window is not None:
            window.raise_()
            window.activateWindow()
            return window
        editor = self._editor_for(path)
        if editor is not None and editor.modify():
            QMessageBox.information(
                self.window, "Resolve Conflicts",
                f"{rel_path} has unsaved changes in the editor. Save or revert them first.")
            return None
        window = ConflictWindow(root, rel_path, self.window)
        window.resolved.connect(lambda _p: self.work_tree_changed())
        window.finished.connect(lambda _r, p=path: self._conflict_windows.pop(p, None))
        self._conflict_windows[path] = window
        window.show()
        return window

    def _editor_for(self, path):
        for editor in self.window._all_code_editors():
            if getattr(editor, "filepath", None) and os.path.realpath(editor.filepath) == os.path.realpath(path):
                return editor
        return None

    def abort_merge(self, root=None):
        root = root or self.root()
        if root is None:
            return
        answer = QMessageBox.question(
            self.window, "Abort Merge",
            "Abort the merge? Changes made while resolving conflicts are lost.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        ok, output = vcs.git_merge_abort(root)
        if not ok:
            QMessageBox.warning(self.window, "Abort Merge", output)
        self.work_tree_changed()

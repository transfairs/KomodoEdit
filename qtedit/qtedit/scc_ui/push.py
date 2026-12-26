"""Komodo IDE's push dialog (scc/push.xul, push.js): the remote (its
default, the known remotes and the ones pushed to before), the
branches and tags to push where the system can, its options, the
command line it will run, and the errors of a failed push.

Komodo bugs not copied:
- for a system without branch or tag pushing the dialog failed on
  rows that did not exist (rowBranches, rowTags).
"""

import os
import re

from PySide6.QtCore import QStringListModel, Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QCompleter, QDialog, QDialogButtonBox,
                               QFormLayout, QGroupBox, QLineEdit, QListWidget, QPlainTextEdit, QProgressBar,
                               QVBoxLayout)

from qtedit.scc_ui import common
from qtedit.scc_ui.service import error_text, run_async

# scc-push.properties
OPTION_LABELS = {
    "options.git.force.label": "Force overwrite existing data",
    "options.git.no-thin.label": "Do not use thin packs; use more bandwidth",
    "options.hg.force.label": "Force push new heads",
    "options.bzr.overwrite.label": "Force overwrite existing data",
}
ANSI_ERASE = re.compile(r"\x1B\[0?K")
MRU_SIZE = 10


def history_pref(root):
    return "scc-push-history-" + root


def option_label(value, key):
    """options.label.format: "%2$S: %1$S"."""
    return f"{value}: {OPTION_LABELS.get(key, key)}"


class PushDialog(QDialog):
    def __init__(self, controller, backend, root, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.backend = backend
        self.root = root
        self.task = None
        self.setObjectName("scc_push_window")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(f"SCC Push ({os.path.basename(os.path.normpath(root))})")
        self.setMinimumWidth(400)
        self.resize(500, 420)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.repo = QComboBox()
        self.repo.setObjectName("txtRepo")
        self.repo.setEditable(True)
        self.repo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.repo.lineEdit().textChanged.connect(self.schedule_preview)
        form.addRow("Remote Repo:", self.repo)
        self.branches = QListWidget()
        self.branches.setObjectName("lstBranches")
        self.branches.itemSelectionChanged.connect(self.schedule_preview)
        self.tags = QListWidget()
        self.tags.setObjectName("lstTags")
        self.tags.itemSelectionChanged.connect(self.schedule_preview)
        multiple_branches = backend.supports_push_feature("multiple_branches")
        multiple_tags = backend.supports_push_feature("multiple_tags")
        self.branches.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection if multiple_branches
                                       else QAbstractItemView.SelectionMode.SingleSelection)
        self.tags.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection if multiple_tags
                                   else QAbstractItemView.SelectionMode.SingleSelection)
        self.branches.setMaximumHeight(110)
        self.tags.setMaximumHeight(110)
        self.has_branches = backend.supports_push_feature("branches")
        self.has_tags = backend.supports_push_feature("tags")
        if self.has_branches:
            form.addRow("Branches:", self.branches)
        else:
            self.branches.hide()
        if self.has_tags:
            form.addRow("Tags:", self.tags)
        else:
            self.tags.hide()
        layout.addLayout(form)
        self.options_box = QGroupBox("Options:")
        self.options_box.setObjectName("grpOptions")
        options_layout = QVBoxLayout(self.options_box)
        self.options = []
        for value, kind, key in backend.push_options() or []:
            if kind != "bool":
                continue
            box = QCheckBox(option_label(value, key))
            box.setProperty("value", value)
            box.toggled.connect(self.schedule_preview)
            options_layout.addWidget(box)
            self.options.append(box)
        self.options_box.setVisible(bool(self.options))
        layout.addWidget(self.options_box)
        command_box = QGroupBox("Command Line:")
        command_layout = QVBoxLayout(command_box)
        self.command_line = QLineEdit()
        self.command_line.setObjectName("txtCommandLine")
        self.command_line.setReadOnly(True)
        command_layout.addWidget(self.command_line)
        layout.addWidget(command_box)
        self.progress = QProgressBar()
        self.progress.setObjectName("progress")
        self.progress.setRange(0, 0)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.errors = QPlainTextEdit()
        self.errors.setObjectName("viewErrors")
        self.errors.setReadOnly(True)
        self.errors.hide()
        layout.addWidget(self.errors, 1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Push")
        self.buttons.accepted.connect(self.on_accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(50)
        self._preview_timer.timeout.connect(self.preview)
        self.notification = None
        self.load()

    # -- filling ---------------------------------------------------------------------

    def load(self):
        backend, root = self.backend, self.root

        def work(_output):
            default = backend.push_default_repo(root)
            remotes = backend.known_remotes(root)
            branches, tags = backend.local_branches_and_tags(root) if (self.has_branches or self.has_tags) \
                else ([], [])
            if self.has_branches and not branches:
                branches = backend.branches(root)
            current = backend.current_branch(root) if self.has_branches else None
            return default, remotes, branches, tags, current
        run_async(work, self._loaded, backend)

    def _loaded(self, result, error):
        if error is not None:
            from qtedit import notify
            common.add_message("scc", notify.P_ERROR, "SCC Push dialog failed to determine repo", error_text(error))
            return
        default, remotes, branches, tags, current = result
        history = list(common.prefs().get(history_pref(self.root)) or [])
        choices = []
        for url in [default] + [url for url, _name in remotes] + history:
            if url and url not in choices:
                choices.append(url)
        self.repo.blockSignals(True)
        self.repo.addItems(choices)
        self.repo.setEditText(default or "")
        self.repo.blockSignals(False)
        completer = QCompleter(QStringListModel(choices, self), self.repo)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.repo.setCompleter(completer)
        self.branches.blockSignals(True)
        for branch in branches:
            self.branches.addItem(branch)
            if branch == current:
                item = self.branches.item(self.branches.count() - 1)
                item.setSelected(True)
                self.branches.scrollToItem(item)
        self.branches.blockSignals(False)
        self.tags.addItems(tags)
        self.preview()

    def remote(self):
        return self.repo.currentText().strip()

    def chosen(self):
        branches = [i.text() for i in self.branches.selectedItems()] if self.has_branches else []
        tags = [i.text() for i in self.tags.selectedItems()] if self.has_tags else []
        options = " ".join(b.property("value") for b in self.options if b.isChecked())
        return branches, tags, options

    def schedule_preview(self, *_args):
        self._preview_timer.start()

    def preview(self):
        """_doPreviewCommand: the dry run's command line."""
        remote = self.remote()
        if not remote:
            self.command_line.setText("")
            return None
        branches, tags, options = self.chosen()
        backend, root = self.backend, self.root

        def done(result, error):
            if error is None:
                self.command_line.setText(getattr(result, "output", "") or "")
        return run_async(lambda _o: backend.push(remote, root, branches, tags, options, True), done, backend)

    # -- pushing ---------------------------------------------------------------------

    def on_accept(self):
        """OnAccept: report the push with its command line, push, close
        on success or show the errors."""
        remote = self.remote()
        if not remote or (self.task is not None and self.task.running):
            return None
        branches, tags, options = self.chosen()
        backend, root = self.backend, self.root
        from qtedit import notify
        command_line = self.command_line.text()
        executable = backend.executable or ""
        if executable and command_line.startswith(executable):
            command_line = re.sub(r"^\s*(?:push\s+)?", "\t", command_line[len(executable):])
        window = self.controller.window if self.controller is not None else None
        self.notification = common.report(window, backend, "push", [root], command_line, common.SUCCESS)
        notify.notifications().update(self.notification, max_progress=notify.PROGRESS_INDETERMINATE)
        self.progress.show()
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        self.task = run_async(lambda output: backend.push(remote, root, branches, tags, options, False, output),
                              lambda result, error: self._pushed(remote, result, error), backend)
        return self.task

    def _pushed(self, remote, result, error):
        from qtedit import notify
        self.progress.hide()
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(True)
        changes = {"max_progress": self.notification.progress}
        try:
            if error is None:
                changes["details"] = self.notification.details + "\n" + (getattr(result, "output", "") or "")
                prefs = common.prefs()
                history = [u for u in list(prefs.get(history_pref(self.root)) or []) if u != remote]
                prefs.set(history_pref(self.root), ([remote] + history)[:MRU_SIZE])
                if self.controller is not None:
                    self.controller.status_changed([self.root])
                self.accept()
                return
            changes["severity"] = notify.P_ERROR
            text = "\n".join(ANSI_ERASE.sub("", line) for line in error_text(error).splitlines())
            self.errors.setPlainText(text)
            self.errors.show()
        finally:
            notify.notifications().update(self.notification, **changes)

    def reject(self):
        if self.task is not None and self.task.running:
            self.task.stop()
        super().reject()

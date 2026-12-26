"""Publishing in the main window (publishing.js, dynamicPublishing.js):
the commands for the current file and the Places selection, Tools >
Publishing with the configurations, the Publishing dialogs, auto-push
on save, the status of files, and the toolbar's Publishing button."""

import os

from PySide6.QtCore import QObject

from qtedit import dialogs, notify, publishing, remotefiles, toolbar
from qtedit.publishing import ops

P = publishing
DYNAMIC_BUTTON_ID = "Publishing"
DYNAMIC_ITEM = "dynamically_added_menuitem"

notify.register_category(P.CATEGORY, "Publishing")


class PublishingController(QObject):
    def __init__(self, window, prefs, connect=None):
        super().__init__(window)
        self.window = window
        self.prefs = prefs
        self.connect = connect or ops.open_connection
        self.dialogs = []
        self.operations = []
        self._configs = None
        self._statuses = {}  # path -> ((mtime, size), status)
        P.add_listener(self.invalidate)
        self.destroyed.connect(lambda *_a, f=self.invalidate: P.remove_listener(f))

    # Lookups ---------------------------------------------------------------------

    def invalidate(self):
        """The configurations or their sync data changed."""
        self._configs = None
        self._statuses.clear()

    def configurations(self):
        if self._configs is None:
            self._configs = P.load_configurations(self.prefs)
        return self._configs

    def settings_for(self, path):
        return P.settings_for_path(self.prefs, path, self.configurations())

    def status(self, path):
        if not path or remotefiles.is_remote(path):
            return 0
        try:
            st = os.stat(path)
            signature = (st.st_mtime_ns, st.st_size)
        except OSError:
            signature = None
        cached = self._statuses.get(path)
        if cached is not None and cached[0] == signature:
            return cached[1]
        status = P.file_status(self.prefs, path, self.configurations())
        self._statuses[path] = (signature, status)
        return status

    def status_mark(self, path):
        """Places' cloud: (state, color key) for a file of a
        configuration (koPlaceTreeView's publish_file_* properties)."""
        if os.path.isdir(path):
            return None
        status = self.status(path)
        if status == P.SYNC_LOCAL_FILE_IN_SYNC:
            return "scc-ok"
        if status == P.SYNC_LOCAL_FILE_ADDED:
            return "scc-new"
        if status == P.SYNC_LOCAL_FILE_MODIFIED:
            return "scc-modified"
        if status in P.CONFLICTS:
            return "scc-conflict"
        return None

    def current_path(self):
        editor = self.window._editor()
        path = getattr(editor, "filepath", None) if editor is not None else None
        return path if path and not remotefiles.is_remote(path) else None

    def places_dir(self):
        places = getattr(self.window, "_places", None)
        if places is None or places.is_remote():
            return None
        return places.place() or None

    def selected_paths(self):
        places = getattr(self.window, "_places", None)
        return [p for p in (places.selected_paths() if places is not None else []) if not remotefiles.is_remote(p)]

    # Commands --------------------------------------------------------------------

    def commands(self):
        """{command id: (run, enabled)} for the window's Komodo commands."""
        current = self.current_file_enabled
        return {
            "cmd_publishingNewConfiguration": (self.new_configuration, None),
            "cmd_publishingOpenDialog": (self.open_dialog_for_current, self.open_dialog_enabled),
            "cmd_publishingDiffCurrentFile": (lambda: self.diff([self.current_path()]), current),
            "cmd_publishingPushCurrentFile": (lambda: self.push(self.current_path()), current),
            "cmd_publishingForcePushCurrentFile": (self.force_push_current, current),
            "cmd_publishingPullCurrentFile": (lambda: self.pull(self.current_path()), current),
            "cmd_publishingForcePullCurrentFile": (self.force_pull_current, current),
            "cmd_publishingPlacesDiffFile": (lambda: self.diff(self.selected_paths()), None),
            "cmd_publishingPlacesPushFile": (lambda: [self.push(p) for p in self.selected_paths()], None),
            "cmd_publishingPlacesForcePushFile": (self.places_force_push, self.places_force_push_enabled),
            "cmd_publishingPlacesPullFile": (lambda: [self.pull(p) for p in self.selected_paths()], None),
            "cmd_publishingPlacesForcePullFile": (self.places_force_pull, None),
        }

    def current_file_enabled(self):
        path = self.current_path()
        return bool(path) and bool(self.status(path))

    def open_dialog_enabled(self):
        path = self.current_path()
        if path and self.settings_for(path):
            return True
        directory = self.places_dir()
        return bool(directory) and self.settings_for(directory) is not None

    def places_force_push_enabled(self):
        return any(self.status(p) in (P.SYNC_LOCAL_FILE_MODIFIED, P.SYNC_LOCAL_FILE_ADDED)
                   for p in self.selected_paths())

    def _confirm_force(self, message):
        answer = dialogs.custom_buttons(self.prefs, message, ["OK", "Cancel"], "OK",
                                        do_not_ask_pref=P.CONFIRM_FORCE_PREF, parent=self.window)
        return answer == "OK"

    def force_push_current(self):
        message = ("Force push current file will overwrite the remote files content even if the remote file "
                   "has changed.  Loss of data is possible.  Are you sure you want to proceed?")
        if self._confirm_force(message):
            self.push(self.current_path(), force=True)

    def force_pull_current(self):
        message = ("Force pull current file will overwrite the local files content even if the local file has "
                   "changed.  Are you sure you want to proceed?")
        if self._confirm_force(message):
            self.pull(self.current_path(), force=True)

    def places_force_push(self):
        message = ("Force pushing all selected files. This will overwrite all associated remote files.  This "
                   "could result in lost data on the remote machine.  Are you sure you want to proceed?")
        if self._confirm_force(message):
            for path in self.selected_paths():
                if self.status(path) in (P.SYNC_LOCAL_FILE_MODIFIED, P.SYNC_LOCAL_FILE_ADDED):
                    self.push(path, force=True)

    def places_force_pull(self):
        message = ("Force pulling all selected files. This will overwrite all local files with the remote if the "
                   "remote has changed.  This could result in lost local data.  Are you sure you want to "
                   "proceed?")
        if self._confirm_force(message):
            for path in self.selected_paths():
                self.pull(path, force=True)

    # The dialogs ---------------------------------------------------------------------

    def _open_dialog(self, settings, kind):
        from qtedit.publishing.dialog import PublishDialog
        dialog = PublishDialog(self.window, self.prefs, settings, kind, connect=self.connect)
        dialog.synchronized.connect(self._after_transfer)
        dialog.destroyed.connect(lambda *_a, d=dialog: self.dialogs.remove(d) if d in self.dialogs else None)
        self.dialogs.append(dialog)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog

    def new_configuration(self):
        return self._open_dialog(None, "new")

    def synchronize(self, config_id):
        settings = next((c for c in self.configurations() if c.id == config_id), None)
        return self._open_dialog(settings, "synchronize")

    def open_dialog_for_current(self):
        path = self.current_path()
        settings = self.settings_for(path) if path else None
        if settings is None and self.places_dir():
            settings = self.settings_for(self.places_dir())
        if settings is None:
            return None
        return self.synchronize(settings.id)

    def close_dialogs(self):
        for dialog in list(self.dialogs):
            dialog.close()
        for op in list(self.operations):
            op.stop()

    # Push, pull, diff --------------------------------------------------------------------

    def _relative(self, path):
        base = self.places_dir()
        try:
            return os.path.relpath(path, base) if base else path
        except ValueError:
            return path

    def _send(self, message, priority=None):
        self.window.notifier.send(message, P.CATEGORY, priority=priority)

    def _start(self, connection, job, path, remote_uri, upload, on_done):
        op = ops.Operation(connection, job, self)
        rel = self._relative(path)
        if upload:
            op.starting.connect(lambda _k: self._send(f"Starting upload of '{rel}'"))
            op.completed.connect(lambda _k: self._send(f"Upload of '{rel}' completed"))
            op.failed.connect(lambda _k, m: self._send(f"Upload of '{rel}' failed: {m}", "error"))
        else:
            op.starting.connect(lambda _k: self._send(f"Starting download of '{remote_uri}'"))
            op.completed.connect(lambda _k: self._send(f"Download of '{remote_uri}' completed"))
            op.failed.connect(lambda _k, m: self._send(f"Download of '{remote_uri}' failed: {m}", "error"))

        def done(ok, message):
            if op in self.operations:
                self.operations.remove(op)
            on_done(op, ok, message)
        op.done.connect(done)
        self.operations.append(op)
        op.start()
        return op

    def _connect_for(self, path, remote_uri, upload):
        try:
            return self.connect(remote_uri)
        except remotefiles.LoginCancelled:
            return None
        except Exception as exc:
            what = "Upload of" if upload else "Download of"
            self._send(f"{what} '{self._relative(path) if upload else remote_uri}' failed: {exc}", "error")
            return None

    def push(self, path, force=False, settings=None):
        """koPublishingService.pushLocalUri."""
        if not path:
            return None
        settings = settings or self.settings_for(path)
        if settings is None:
            self._send(f"Uri {P.path_to_uri(path)!r} does not belong to any publishing configurations", "warning")
            return None
        info = settings.local_sync_info(path)
        if not force and info is not None and os.path.isfile(path) and not info.has_changed(path):
            self._send("Publishing: There are no changes to push.", "warning")
            return None
        remote_uri = settings.remote_uri_for(P.path_to_uri(path))
        opened = self._connect_for(path, remote_uri, True)
        if opened is None:
            return None
        connection, remotepath = opened
        upload = ops.upload_job([(path, path, remotepath)])
        job = upload if force else ops.push_check_job(settings, path, remotepath, upload)

        def done(op, ok, message):
            if ok:
                settings.update_sync_data(op.result)
                P.set_status_override(path, 0)
            else:
                self._send(message or "Force push failed", "warning")
            self._after_transfer()
        return self._start(connection, job, path, remote_uri, True, done)

    def pull(self, path, force=False, settings=None):
        """koPublishingService.pullUri: unless forced, local changes are a
        conflict."""
        if not path:
            return None
        settings = settings or self.settings_for(path)
        if settings is None:
            self._send(f"Uri {P.path_to_uri(path)!r} does not belong to any publishing configurations", "warning")
            return None
        info = settings.local_sync_info(path)
        if not force and info is not None and os.path.isfile(path) and info.has_changed(path):
            P.set_status_override(path, P.SYNC_CONFLICT_BOTH_MODIFIED)
            self._send("Conflict: Local file has changes.", "warning")
            self._after_transfer()
            return None
        remote_uri = settings.remote_uri_for(P.path_to_uri(path))
        opened = self._connect_for(path, remote_uri, False)
        if opened is None:
            return None
        connection, remotepath = opened

        def done(op, ok, message):
            if ok:
                settings.update_sync_data(op.result)
                P.set_status_override(path, 0)
            else:
                self._send(message or "Force pull failed", "warning")
            self._after_transfer()
            self.window.check_disk_files()
        return self._start(connection, ops.download_job([(path, path, remotepath)]), path, remote_uri,
                           False, done)

    def diff_text(self, paths):
        """diffURIs: each file against its remote copy."""
        from qtedit import diff_view
        service = remotefiles.service()
        parts = []
        for path in paths:
            if not path:
                continue
            settings = self.settings_for(path)
            if settings is None:
                continue
            remote_uri = settings.remote_uri_for(P.path_to_uri(path))
            try:
                remote = service.read_bytes(remote_uri).decode("utf-8", "replace")
            except remotefiles.RemoteError:
                remote = ""
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    local = f.read()
            except OSError:
                local = ""
            parts.append(diff_view.unified_diff(remote, local, remote_uri, path))
        return "".join(parts) if parts else None

    def diff(self, paths):
        paths = [p for p in paths if p]
        text = self.diff_text(paths)
        if text is None:
            self._send(f"No publishing configs found for any of: {', '.join(paths)}")
            return None
        self.window.show_diff_window(text or "(no changes)", "Publishing Diff")
        return text

    # Saving ------------------------------------------------------------------------

    def on_file_saved(self, path):
        """observe("document_saved"): auto-push."""
        if not path or remotefiles.is_remote(path):
            return None
        settings = self.settings_for(path)
        if settings is None or not settings.autopush_on_save:
            return None
        return self.push(path, settings=settings)

    def _after_transfer(self):
        """The file status of Places and the tabs."""
        self.invalidate()
        refresh = getattr(self.window, "refresh_publishing_status", None)
        if refresh is not None:
            refresh()

    # Menus -------------------------------------------------------------------------------

    def fill_tools_menu(self, menu):
        """onMenuPopupShowing: "Publish <name>" for each configuration
        after the New Configuration separator."""
        for action in list(menu.actions()):
            if action.property(DYNAMIC_ITEM):
                menu.removeAction(action)
                action.deleteLater()
        for config in self.configurations():
            action = menu.addAction(f"Publish {config.name}")
            action.setProperty(DYNAMIC_ITEM, True)
            action.triggered.connect(lambda _c=False, cid=config.id: self.synchronize(cid))

    def add_places_menu(self, menu, paths):
        """overlay-places-pane.xul's Publishing submenu: enabled when one
        of the selected files belongs to a configuration."""
        sub = menu.addMenu("Publishing")
        sub.setObjectName("placesContextMenu_publishingMenu")
        commands = self.commands()
        for label, command in (("Push", "cmd_publishingPlacesPushFile"),
                               ("Force Push", "cmd_publishingPlacesForcePushFile"), (None, None),
                               ("Pull", "cmd_publishingPlacesPullFile"),
                               ("Force Pull", "cmd_publishingPlacesForcePullFile"), (None, None),
                               ("Diff", "cmd_publishingPlacesDiffFile")):
            if label is None:
                sub.addSeparator()
                continue
            action = sub.addAction(label)
            action.setObjectName(command)
            action.triggered.connect(lambda _c=False, run=commands[command][0]: run())
        enabled = any(self.status(p) for p in paths)
        for action in sub.actions():
            action.setEnabled(enabled)
        return sub

    def dynamic_menuitems(self, _window=None):
        """dynamicPublishing.js updateDynamicMenu: the Tools > Publishing
        items."""
        commands = self.window._komodo_commands()

        def item(label, command_id):
            command = commands.get(command_id)
            return {"label": label, "command": command_id,
                    "enabled": command is not None and (command.enabled is None or bool(command.enabled()))}
        items = [item("Publish ..", "cmd_publishingOpenDialog"), None,
                 item("Push File", "cmd_publishingPushCurrentFile"),
                 item("Push File (Force)", "cmd_publishingForcePushCurrentFile"),
                 item("Pull File", "cmd_publishingPullCurrentFile"),
                 item("Pull File (Force)", "cmd_publishingForcePullCurrentFile"),
                 item("Show Changes in File", "cmd_publishingDiffCurrentFile"), None,
                 item("New Configuration", "cmd_publishingNewConfiguration"), None]
        for config in self.configurations():
            items.append({"label": f"Publish {config.name}",
                          "command": lambda cid=config.id: self.synchronize(cid)})
        return items


def _controller(window):
    return window.publishing() if hasattr(window, "publishing") else None


def register_dynamic_button():
    """dynamicPublishing.js: the toolbar's Publishing button, for a Places
    folder or current file of a configuration."""
    def enabled(window):
        controller = _controller(window)
        return controller is not None and controller.open_dialog_enabled()

    def menuitems(window):
        controller = _controller(window)
        return controller.dynamic_menuitems() if controller is not None else []
    toolbar.register_dynamic(toolbar.DynamicButton(
        DYNAMIC_BUTTON_ID, "Publishing", "Open Publishing Dialog", icon="cloud",
        command="cmd_publishingOpenDialog", menuitems=menuitems, is_enabled=enabled, group_ordinal=300,
        menuitems_initialize=[{"label": "New Configuration", "command": "cmd_publishingNewConfiguration"}]))

"""Komodo IDE's Publishing (modules/publishing): configurations that pair
a local folder with a remote one (koPublishingSettings), the state of
both sides at the last transfer (the sync data), and finding what
changed on either side since then (koPublishingSyncOperation.gen_changes).

The transfers and the threads they run in are in publishing/ops.py, the
Publishing dialog in publishing/dialog.py.

Komodo kept the sync data as a Python 2 pickle in
<user data dir>/publishing/<config id>; qtedit keeps it as JSON in its
own data directory.
"""

import hashlib
import json
import logging
import os
import posixpath
import sys
import uuid as _uuid
from dataclasses import dataclass, field
from fnmatch import fnmatch, fnmatchcase
from urllib.parse import unquote

from qtedit import keybindings

log = logging.getLogger("qtedit.publishing")

IS_WINDOWS = sys.platform.startswith("win")

CONFIGS_PREF = "publishing_configurations"
CONFIRM_FORCE_PREF = "publishin_confirmedForce"  # (sic) publishing.js doNotAskPref
CATEGORY = "publishing"

# koISynchronizationCallback.
SYNC_REMOTE_DIR_ADDED = 1
SYNC_REMOTE_DIR_REMOVED = 3
SYNC_REMOTE_FILE_ADDED = 11
SYNC_REMOTE_FILE_MODIFIED = 12
SYNC_REMOTE_FILE_REMOVED = 13
SYNC_LOCAL_DIR_ADDED = 101
SYNC_LOCAL_DIR_REMOVED = 103
SYNC_LOCAL_FILE_IN_SYNC = 110
SYNC_LOCAL_FILE_ADDED = 111
SYNC_LOCAL_FILE_MODIFIED = 112
SYNC_LOCAL_FILE_REMOVED = 113
SYNC_CONFLICT_BOTH_MODIFIED = 201
SYNC_CONFLICT_REMOVED_REMOTELY_MODIFIED_LOCALLY = 202
SYNC_CONFLICT_REMOVED_LOCALLY_MODIFIED_REMOTELY = 203
SYNC_CONFLICT_RESOLVED_UPLOAD = 204
SYNC_CONFLICT_RESOLVED_DOWNLOAD = 205

DOWNLOAD_STATES = (SYNC_REMOTE_DIR_ADDED, SYNC_REMOTE_DIR_REMOVED, SYNC_REMOTE_FILE_ADDED,
                   SYNC_REMOTE_FILE_MODIFIED, SYNC_REMOTE_FILE_REMOVED, SYNC_CONFLICT_RESOLVED_DOWNLOAD)
UPLOAD_STATES = (SYNC_LOCAL_DIR_ADDED, SYNC_LOCAL_DIR_REMOVED, SYNC_LOCAL_FILE_ADDED,
                 SYNC_LOCAL_FILE_MODIFIED, SYNC_LOCAL_FILE_REMOVED, SYNC_CONFLICT_RESOLVED_UPLOAD)
CONFLICTS = (SYNC_CONFLICT_BOTH_MODIFIED, SYNC_CONFLICT_REMOVED_REMOTELY_MODIFIED_LOCALLY,
             SYNC_CONFLICT_REMOVED_LOCALLY_MODIFIED_REMOTELY)


def is_download(sync_type):
    return sync_type < SYNC_LOCAL_DIR_ADDED or sync_type == SYNC_CONFLICT_RESOLVED_DOWNLOAD


def is_upload(sync_type):
    return (SYNC_LOCAL_DIR_ADDED <= sync_type < SYNC_CONFLICT_BOTH_MODIFIED
            or sync_type == SYNC_CONFLICT_RESOLVED_UPLOAD)


# Paths and URIs ----------------------------------------------------------------

def path_to_uri(path):
    from PySide6.QtCore import QUrl
    return QUrl.fromLocalFile(path).toString()


def uri_to_path(uri):
    if not uri.startswith("file:"):
        return uri
    from PySide6.QtCore import QUrl
    return QUrl(uri).toLocalFile()


def _norm_local(path):
    """Windows compares local paths lowercased (koPublishing)."""
    return path.lower() if IS_WINDOWS else path


def should_include_path(path, includes=None, excludes=None, remote=False):
    """fileutils.should_include_path: the basename must match an include
    (if there are any) and no exclude; remote names compare case
    sensitively."""
    match = fnmatchcase if remote else fnmatch
    base = posixpath.basename(path) if remote else os.path.basename(path)
    if includes and not any(match(base, pattern) for pattern in includes):
        return False
    if excludes and any(match(base, pattern) for pattern in excludes):
        return False
    return True


def split_patterns(text):
    return [p for p in (text or "").split(";") if p] or None


# The sync data -----------------------------------------------------------------

def file_md5(path):
    digest = hashlib.md5()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


@dataclass
class LocalSyncInfo:
    """The local file at the last transfer."""
    ino: int = 0
    mode: int = 0
    mtime: float = 0
    size: int = 0
    md5hash: str = None

    @classmethod
    def from_stat(cls, st, md5hash=None):
        return cls(st.st_ino, st.st_mode, st.st_mtime, st.st_size, md5hash)

    def has_changed(self, localpath, st=None):
        """Changed stat values; when the content's hash is known, only a
        changed content counts."""
        if st is None:
            st = os.stat(localpath)
        changed = (self.ino != st.st_ino or self.mode != st.st_mode or self.mtime != st.st_mtime
                   or self.size != st.st_size)
        if changed and self.md5hash:
            return self.md5hash != file_md5(localpath)
        return changed


@dataclass
class RemoteSyncInfo:
    """The remote file at the last transfer."""
    mode: int = 0
    mtime: float = 0
    size: int = 0

    @classmethod
    def from_info(cls, info):
        return cls(info.mode, info.mtime, info.size)

    def has_changed(self, info):
        return self.mode != info.mode or self.mtime != info.mtime or self.size != info.size


def data_dir():
    from PySide6.QtCore import QStandardPaths
    from qtedit import userdata
    directory = os.path.join(userdata.location(QStandardPaths.StandardLocation.AppDataLocation), "publishing")
    os.makedirs(directory, mode=0o700, exist_ok=True)
    return directory


# Configurations ----------------------------------------------------------------

@dataclass
class Settings:
    """koPublishingSettings: local_uri is a file:// URI, remote_uri a
    remote one (sftp://server/path); includes and excludes are ';'
    separated patterns."""
    name: str = ""
    local_uri: str = ""
    remote_uri: str = ""
    includes: str = ""
    excludes: str = ""
    autopush_on_save: bool = False
    id: str = field(default_factory=lambda: str(_uuid.uuid4()))
    _sync_data: dict = field(default=None, repr=False, compare=False)
    _data_dir: str = field(default=None, repr=False, compare=False)

    FIELDS = ("id", "name", "local_uri", "remote_uri", "includes", "excludes", "autopush_on_save")

    @classmethod
    def new(cls, prefs=None, **values):
        """With the Places filters as the default includes and excludes."""
        settings = cls(**values)
        if prefs is not None:
            if not settings.includes:
                settings.includes = prefs.get("import_include_matches") or ""
            if not settings.excludes:
                settings.excludes = prefs.get("import_exclude_matches") or ""
        return settings

    @classmethod
    def from_dict(cls, data):
        values = {name: data[name] for name in cls.FIELDS if name in data}
        values["autopush_on_save"] = bool(values.get("autopush_on_save"))
        if not values.get("id"):
            values.pop("id", None)
        return cls(**values)

    def to_dict(self):
        return {name: getattr(self, name) for name in self.FIELDS}

    @property
    def local_path(self):
        return uri_to_path(self.local_uri) if self.local_uri else ""

    # The sync data -------------------------------------------------------

    @property
    def sync_data_path(self):
        return os.path.join(self._data_dir or data_dir(), self.id + ".json")

    @property
    def sync_data(self):
        """{'version', 'local': {path: LocalSyncInfo}, 'remote': {path:
        RemoteSyncInfo}}."""
        if self._sync_data is None:
            data = {"version": 2, "local": {}, "remote": {}}
            try:
                with open(self.sync_data_path, encoding="utf-8") as f:
                    stored = json.load(f)
                data["local"] = {path: LocalSyncInfo(**info) for path, info in stored.get("local", {}).items()}
                data["remote"] = {path: RemoteSyncInfo(**info) for path, info in stored.get("remote", {}).items()}
            except FileNotFoundError:
                pass
            except (OSError, ValueError, TypeError) as exc:
                log.warning("Failed to load publishing data for %r: %s", self.sync_data_path, exc)
            self._sync_data = data
        return self._sync_data

    def save_sync_data(self):
        data = self.sync_data
        stored = {"version": 2,
                  "local": {path: vars(info) for path, info in data["local"].items()},
                  "remote": {path: vars(info) for path, info in data["remote"].items()}}
        try:
            path = self.sync_data_path
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(stored, f)
            os.replace(path + ".tmp", path)
        except OSError as exc:
            log.warning("Could not write to publishing data file %r: %s", self.sync_data_path, exc)

    def forget_sync_data(self):
        try:
            os.remove(self.sync_data_path)
        except OSError:
            pass
        self._sync_data = None

    def add_local_sync_data(self, localpath, md5hash):
        self.sync_data["local"][_norm_local(localpath)] = LocalSyncInfo.from_stat(os.stat(localpath), md5hash)

    def add_remote_sync_data(self, remotepath, info):
        self.sync_data["remote"][remotepath] = RemoteSyncInfo.from_info(info)

    def update_sync_data(self, result):
        """_updateSyncDataFromTransferOp: what a transfer moved and
        removed (a TransferResult)."""
        data = self.sync_data
        for localpath, st, md5hash in result.local:
            key = _norm_local(localpath)
            data["local"][key] = LocalSyncInfo.from_stat(st, md5hash) if st is not None else None
        for remotepath, info in result.remote:
            if info is not None:
                data["remote"][remotepath] = RemoteSyncInfo.from_info(info)
        for localpath in result.removed_local:
            data["local"].pop(_norm_local(localpath), None)
        for remotepath in result.removed_remote:
            data["remote"].pop(remotepath, None)
        self.save_sync_data()

    def local_sync_info(self, localpath):
        return self.sync_data["local"].get(_norm_local(localpath))

    def remote_sync_info(self, remotepath):
        return self.sync_data["remote"].get(remotepath)

    # Matching ------------------------------------------------------------

    def matches_uri(self, uri):
        """matchesUri: under the local or the remote location, and not
        filtered out (includes apply to the file name, excludes to it
        and to the folders above it)."""
        local_uri = unquote(self.local_uri)
        target = unquote(uri)
        if IS_WINDOWS:
            local_uri, target = local_uri.lower(), target.lower()
        if local_uri and (target == local_uri or target.startswith(local_uri.rstrip("/") + "/")):
            matched = local_uri
        elif self.remote_uri and (uri == self.remote_uri or uri.startswith(self.remote_uri.rstrip("/") + "/")):
            matched, target = self.remote_uri, uri
        else:
            return False
        includes, excludes = split_patterns(self.includes), split_patterns(self.excludes)
        if not includes and not excludes:
            return True
        parts = target[len(matched):].lstrip("/").split("/")
        if excludes:
            for name in parts[:-1]:
                if not should_include_path(name, None, excludes):
                    return False
        if parts[-1] and not should_include_path(parts[-1], includes, excludes):
            return False
        return True

    def matches_path(self, path):
        return self.matches_uri(path_to_uri(path)) if not _is_remote(path) else self.matches_uri(path)

    def remote_uri_for(self, local_uri):
        """matchingRemoteUriFromLocalUri."""
        base = self.local_uri.rstrip("/")
        check, check_base = (local_uri.lower(), base.lower()) if IS_WINDOWS else (local_uri, base)
        if not check.startswith(check_base):
            raise ValueError(f"Given uri {local_uri!r} is outside of base {self.local_uri!r}")
        return self.remote_uri.rstrip("/") + local_uri[len(base):]

    def local_uri_for(self, remote_uri):
        """matchingLocalUriFromRemoteUri."""
        base = self.remote_uri.rstrip("/")
        if not remote_uri.startswith(base):
            raise ValueError(f"Given uri {remote_uri!r} is outside of base {self.remote_uri!r}")
        return self.local_uri.rstrip("/") + remote_uri[len(base):]


def _is_remote(path):
    from qtedit import remotefiles
    return remotefiles.is_remote(path)


def load_configurations(prefs):
    """koPublishingService.getPublishingSettings, sorted by name."""
    value = prefs.get(CONFIGS_PREF) or []
    configs = [Settings.from_dict(item) for item in value if isinstance(item, dict)]
    return sorted(configs, key=lambda c: c.name)


def save_configurations(prefs, configs):
    """savePublishingSettings; the sync data of a deleted configuration
    goes with it."""
    kept = {c.id for c in configs}
    for old in load_configurations(prefs):
        if old.id not in kept:
            old.forget_sync_data()
    prefs.set(CONFIGS_PREF, [c.to_dict() for c in configs])
    _listeners_notify()


def settings_for_uri(prefs, uri, configs=None):
    for config in configs if configs is not None else load_configurations(prefs):
        if config.matches_uri(uri):
            return config
    return None


def settings_for_path(prefs, path, configs=None):
    if not path:
        return None
    return settings_for_uri(prefs, path if _is_remote(path) else path_to_uri(path), configs)


_listeners = []


def add_listener(callback):
    """publishing_configurations_changed."""
    _listeners.append(callback)


def remove_listener(callback):
    if callback in _listeners:
        _listeners.remove(callback)


def _listeners_notify():
    for callback in list(_listeners):
        try:
            callback()
        except Exception:
            log.exception("publishing_configurations_changed listener")


# The file status (koPublishingStatus) --------------------------------------------

_status_overrides = {}  # local path -> status a failed push or pull left


def set_status_override(path, status):
    if status:
        _status_overrides[_norm_local(path)] = status
    else:
        _status_overrides.pop(_norm_local(path), None)


def file_status(prefs, path, configs=None):
    """koFileEx.publishingStatus: 0 for a file of no configuration, else
    in sync, added, modified (or the conflict a push or pull found)."""
    if not path or _is_remote(path):
        return 0
    settings = settings_for_path(prefs, path, configs)
    if settings is None:
        return 0
    override = _status_overrides.get(_norm_local(path))
    if override:
        return override
    info = settings.local_sync_info(path)
    if info is None:
        if os.path.isdir(path):
            return SYNC_LOCAL_DIR_ADDED
        return SYNC_LOCAL_FILE_ADDED if os.path.isfile(path) else 0
    if not os.path.isfile(path):
        return 0
    try:
        return SYNC_LOCAL_FILE_MODIFIED if info.has_changed(path) else SYNC_LOCAL_FILE_IN_SYNC
    except OSError:
        return 0


# Finding the changes (koPublishingSyncOperation.gen_changes) ---------------------

class Aborted(Exception):
    pass


def local_relpaths(local_dir, includes, excludes, aborted=lambda: False):
    """_get_local_relpaths: {relative dir ("/" separated): (dirs, files)},
    following links but not cycles. Folders are only matched against
    the excludes (Komodo also matched them against the includes, which
    dropped every folder from a "*.html" configuration)."""
    items = {}
    seen = {os.path.realpath(local_dir)}
    for root, dirs, files in os.walk(local_dir, followlinks=True):
        if aborted():
            raise Aborted()
        for name in dirs[:]:
            full = os.path.join(root, name)
            if os.path.islink(full):
                real = os.path.realpath(full)
                if real in seen:
                    dirs.remove(name)
                    continue
                seen.add(real)
        dirs[:] = [d for d in dirs if should_include_path(d, None, excludes)]
        files = [f for f in files if should_include_path(f, includes, excludes)]
        rel = os.path.relpath(root, local_dir)
        rel = "" if rel == "." else rel.replace(os.sep, "/")
        items[rel] = (list(dirs), list(files))
    return items


def remote_walk(connection, remote_dir, includes, excludes, aborted=lambda: False):
    """remoteFileGenerator: (relative dir, [file infos]) for the remote
    folder and the folders below it."""
    stack = [remote_dir]
    while stack:
        if aborted():
            raise Aborted()
        directory = stack.pop(0)
        entries = connection.list(directory, refresh=True)
        dirs = [e for e in entries if e.is_dir]
        files = [e for e in entries if not e.is_dir]
        if includes or excludes:
            dirs = [e for e in dirs if should_include_path(e.name, None, excludes, remote=True)]
            files = [e for e in files if should_include_path(e.name, includes, excludes, remote=True)]
        rel = directory[len(remote_dir):].lstrip("/")
        yield rel, files
        stack[0:0] = [e.path for e in sorted(dirs, key=lambda e: e.name)]


def remote_stat(connection, path):
    """The info for a remote path, None when it (or its folder) is not
    there."""
    from qtedit import remotefiles
    try:
        return connection.stat(path)
    except remotefiles.RemoteError:
        return None


def gen_changes(settings, connection, remote_dir, found, progress=lambda text, value: None,
                aborted=lambda: False, read_remote=None):
    """Compares the two folders with the sync data and reports each
    change as found([(sync type, relative path)]). Files both sides have
    but the sync data doesn't know are compared by content
    (read_remote(path) -> bytes); equal ones are recorded as in sync."""
    local_dir = settings.local_path.rstrip(os.sep) or os.sep
    if len(remote_dir) > 1:
        remote_dir = remote_dir.rstrip("/")
    includes, excludes = split_patterns(settings.includes), split_patterns(settings.excludes)
    local_sync = settings.sync_data["local"]
    remote_sync = settings.sync_data["remote"]
    local_exists = os.path.exists(local_dir)
    if local_exists and not os.path.isdir(local_dir):
        raise ValueError(f"Local path is not a directory: {local_dir!r}")
    remote_info = remote_stat(connection, remote_dir)
    if remote_info is None and not local_exists:
        raise ValueError("The local path and remote path do not exist")
    local_items = local_relpaths(local_dir, includes, excludes, aborted) if local_exists else {}
    unvisited = set(local_items)
    recorded = False
    read_remote = read_remote or connection.read
    checked = 1

    def local_key(*parts):
        return _norm_local(os.path.join(local_dir, *[p.replace("/", os.sep) for p in parts if p]))

    if remote_info is not None and remote_info.is_dir:
        for relpath, remote_files in remote_walk(connection, remote_dir, includes, excludes, aborted):
            progress(f"Checked {checked} remote files: '{relpath}'", -1)
            checked += 1
            local_hit = local_items.get(relpath)
            if local_hit is None:
                if local_sync.get(local_key(relpath)):
                    batch = [(SYNC_LOCAL_DIR_REMOVED, relpath)]
                    batch += [(SYNC_LOCAL_FILE_REMOVED, posixpath.join(relpath, f.name)) for f in remote_files]
                else:
                    batch = [(SYNC_REMOTE_DIR_ADDED, relpath)]
                    batch += [(SYNC_REMOTE_FILE_ADDED, posixpath.join(relpath, f.name)) for f in remote_files]
                found(batch)
                continue
            unvisited.discard(relpath)
            _dirs, local_files = local_hit
            local_files = list(local_files)
            for info in remote_files:
                name = info.name
                rel = posixpath.join(relpath, name)
                localpath = os.path.join(local_dir, *[p for p in relpath.split("/") if p], name)
                remotepath = posixpath.join(remote_dir, relpath, name) if relpath else posixpath.join(remote_dir, name)
                lsync = local_sync.get(_norm_local(localpath))
                if name not in local_files:
                    if lsync:
                        rsync = remote_sync.get(remotepath)
                        if rsync and rsync.has_changed(info):
                            found([(SYNC_CONFLICT_REMOVED_LOCALLY_MODIFIED_REMOTELY, rel)])
                        else:
                            found([(SYNC_LOCAL_FILE_REMOVED, rel)])
                    else:
                        found([(SYNC_REMOTE_FILE_ADDED, rel)])
                    continue
                local_files.remove(name)
                rsync = remote_sync.get(remotepath)
                if lsync is not None and rsync is not None:
                    local_changed = lsync.has_changed(localpath)
                    remote_changed = rsync.has_changed(info)
                    if local_changed:
                        found([(SYNC_LOCAL_FILE_MODIFIED if not remote_changed else SYNC_CONFLICT_BOTH_MODIFIED, rel)])
                    elif remote_changed:
                        found([(SYNC_REMOTE_FILE_MODIFIED, rel)])
                else:
                    with open(localpath, "rb") as f:
                        local_data = f.read()
                    if read_remote(remotepath) != local_data:
                        found([(SYNC_CONFLICT_BOTH_MODIFIED, rel)])
                    else:
                        settings.add_local_sync_data(localpath, hashlib.md5(local_data).hexdigest())
                        settings.add_remote_sync_data(remotepath, info)
                        recorded = True
            for name in local_files:
                rel = posixpath.join(relpath, name)
                remotepath = posixpath.join(remote_dir, rel)
                if remote_sync.get(remotepath):
                    lsync = local_sync.get(local_key(rel))
                    if lsync and lsync.has_changed(os.path.join(local_dir, *rel.split("/"))):
                        found([(SYNC_CONFLICT_REMOVED_REMOTELY_MODIFIED_LOCALLY, rel)])
                    else:
                        found([(SYNC_REMOTE_FILE_REMOVED, rel)])
                else:
                    found([(SYNC_LOCAL_FILE_ADDED, rel)])
    if recorded:
        settings.save_sync_data()
    total = len(unvisited)
    for number, relpath in enumerate(sorted(unvisited), 1):
        if aborted():
            raise Aborted()
        progress(f"Checking {number} of {total} local files: '{relpath}'", int(number * 100 / total))
        _dirs, local_files = local_items[relpath]
        if remote_sync.get(posixpath.join(remote_dir, relpath) if relpath else remote_dir):
            batch = [(SYNC_REMOTE_DIR_REMOVED, relpath)]
            batch += [(SYNC_REMOTE_FILE_REMOVED, posixpath.join(relpath, n)) for n in local_files]
        else:
            batch = [(SYNC_LOCAL_DIR_ADDED, relpath)]
            batch += [(SYNC_LOCAL_FILE_ADDED, posixpath.join(relpath, n)) for n in local_files]
        found(batch)
    progress("Status check finished.", 100)


# Commands --------------------------------------------------------------------------

COMMANDS = {
    "cmd_publishingNewConfiguration": "Publishing: Create a New Configuration",
    "cmd_publishingOpenDialog": "Publishing: Open Dialog",
    "cmd_publishingDiffCurrentFile": "Publishing: Show Changes (Diff) for the Current File",
    "cmd_publishingPushCurrentFile": "Publishing: Push the Current File",
    "cmd_publishingForcePushCurrentFile": "Publishing: Force Push the Current File. Overwrites remote!",
    "cmd_publishingPullCurrentFile": "Publishing: Pull the Current File",
    "cmd_publishingForcePullCurrentFile": "Publishing: Force Pull the Current File. Overwrites local!",
    "cmd_publishingPlacesDiffFile": "Publishing: Diff Selected Places Files",
    "cmd_publishingPlacesPushFile": "Publishing: Push Selected Places Files",
    "cmd_publishingPlacesForcePushFile": "Publishing: Force Push Selected Places Files. Overwrites remote!",
    "cmd_publishingPlacesPullFile": "Publishing: Pull Selected Places Files",
    "cmd_publishingPlacesForcePullFile": "Publishing: Force Pull Selected Places Files. Overwrites local!",
}
for _command, _description in COMMANDS.items():
    keybindings.register_description(_command, _description)

MENU_ID = "tools_publishing_menu"
MENU_ANCHOR = "menu_addons_separator"
NEWCONFIG_SEPARATOR = "tools_publishing_newconfig_separator"


def menu_node():
    """overlay.xul's Tools > Publishing; the configurations are added
    when it opens (onMenuPopupShowing)."""
    def item(item_id, label, accesskey, command):
        return {"type": "menuitem", "id": item_id, "label": label, "accesskey": accesskey,
                "command": command, "children": []}

    def separator(item_id):
        return {"type": "separator", "id": item_id, "children": []}
    return {"type": "menu", "id": MENU_ID, "label": "Publishing", "accesskey": "U", "children": [
        item("tools_publishing_open_dialog_menuitem", "Publish ..", "P", "cmd_publishingOpenDialog"),
        separator("tools_publishing_top_separator"),
        item("tools_publishing_push_file_menuitem", "Push File", "I", "cmd_publishingPushCurrentFile"),
        item("tools_publishing_force_push_file_menuitem", "Push File (Force)", "F",
             "cmd_publishingForcePushCurrentFile"),
        item("tools_publishing_pull_file_menuitem", "Pull File", "U", "cmd_publishingPullCurrentFile"),
        item("tools_publishing_force_pull_file_menuitem", "Pull File (Force)", "L",
             "cmd_publishingForcePullCurrentFile"),
        item("tools_publishing_diff_file_menuitem", "Show Changes in File", "C", "cmd_publishingDiffCurrentFile"),
        separator("tools_publishing_fileaction_separator"),
        item("tools_publishing_newconfig_menuitem", "New Configuration", "N", "cmd_publishingNewConfiguration"),
        separator(NEWCONFIG_SEPARATOR),
    ]}


def insert_menu(nodes):
    """menus.json's menubar nodes with Tools > Publishing before the
    add-ons separator."""
    def walk(children):
        result = []
        for child in children:
            if child.get("id") == MENU_ANCHOR:
                result.append(menu_node())
            if child.get("children"):
                child = dict(child, children=walk(child["children"]))
            result.append(child)
        return result
    return walk(nodes)


# The editor tab's context menu (insertbefore="buffertab-context-sep-properties").
TAB_CONTEXT_ANCHOR = "menu_tab_actions"
TAB_CONTEXT_MENU = {"type": "menu", "id": "tabContext_publishing_menu", "label": "Publishing", "children": [
    {"type": "menuitem", "id": "tabContextMenu_publishingPushFile", "label": "Push", "accesskey": "P",
     "command": "cmd_publishingPushCurrentFile", "children": []},
    {"type": "menuitem", "id": "tabContextMenu_publishingDiffFile", "label": "Diff", "accesskey": "D",
     "command": "cmd_publishingDiffCurrentFile", "children": []},
]}

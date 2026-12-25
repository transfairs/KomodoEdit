"""Publishing's transfers (koRemoteTransfer.py, koPublishing.py): the
status check, uploads, downloads and removals run in a thread of their
own and report back through Qt signals, which arrive in the main
thread. Each operation gets a connection of its own (Komodo's
getConnectionUsingUriNoCache), opened in the main thread first so that
logins and host keys can be asked for."""

import logging
import os
import posixpath
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, Signal

from qtedit import publishing, remotefiles

log = logging.getLogger("qtedit.publishing")


def open_connection(remote_uri, service=None):
    """(connection, path on the server): a new connection that no one
    else uses, with this session's login for the server."""
    service = service or remotefiles.service()
    location = service.parse(remote_uri)
    if location is None:
        raise remotefiles.RemoteError(f"Not a remote location: {remote_uri}")
    if location.protocol not in remotefiles.PROTOCOLS:
        raise remotefiles.RemoteError(f"Unhandled protocol type: {location.protocol}")
    session_key = (location.hostname, location.effective_port, location.username)
    sessions = getattr(service, "_sessions", {})
    password = location.password
    if location.username and not password and session_key in sessions:
        password = sessions[session_key]
    from dataclasses import asdict
    location = remotefiles.Location(**{**asdict(location), "password": password})
    connection = remotefiles.CONNECTION_CLASSES[location.protocol](location, service.ui, service.timeout)
    connection.open(location.path)
    sessions[(location.hostname, location.effective_port, connection.username)] = connection.password
    return connection, connection.fix_path(location.path or "~")


def remote_path_of(remote_uri, service=None):
    location = (service or remotefiles.service()).parse(remote_uri)
    return location.path if location is not None else ""


def time_taken(started):
    seconds = int(time.time() - started)
    if seconds < 1:
        return "less than a second"
    return "1 second" if seconds == 1 else f"{seconds} seconds"


@dataclass
class TransferResult:
    """What a transfer moved and removed, for the sync data."""
    local: list = field(default_factory=list)    # (local path, stat or None, md5 or None)
    remote: list = field(default_factory=list)   # (remote path, RemoteInfo or None)
    removed_local: list = field(default_factory=list)
    removed_remote: list = field(default_factory=list)


class Operation(QObject):
    """One job in a thread. progress(message, percent; -1 when unknown),
    found([(sync type, relative path)]) for a status check,
    starting/completed/failed(key) per transfer, then done(ok, message)."""

    progress = Signal(str, int)
    found = Signal(list)
    starting = Signal(str)
    completed = Signal(str)
    failed = Signal(str, str)
    done = Signal(bool, str)

    def __init__(self, connection, job, parent=None):
        super().__init__(parent)
        self.connection = connection
        self._job = job
        self._aborted = False
        self.result = TransferResult()
        self.finished = False
        self._thread = None

    def aborted(self):
        return self._aborted

    def stop(self):
        self._aborted = True

    def start(self):
        self._thread = threading.Thread(target=self._run, name="publishing", daemon=True)
        self._thread.start()
        return self

    def wait(self, timeout=None):
        if self._thread is not None:
            self._thread.join(timeout)

    def _run(self):
        ok, message = True, ""
        try:
            self._job(self)
        except publishing.Aborted:
            ok, message = False, "Aborted"
        except Exception as exc:  # reported to the user
            log.debug("publishing operation failed", exc_info=True)
            ok, message = False, str(exc) or exc.__class__.__name__
        finally:
            try:
                self.connection.close()
            except Exception as exc:
                log.warning("Error closing the connection: %r", exc)
        if self._aborted and ok:
            ok, message = False, "Aborted"
        self.finished = True
        self.done.emit(ok, message)

    def check_aborted(self):
        if self._aborted:
            raise publishing.Aborted()


# The jobs ----------------------------------------------------------------------

def status_job(settings, remote_dir):
    """koPublishingSyncOperation."""
    def job(op):
        op.progress.emit("Remote connection opened", 0)
        publishing.gen_changes(settings, op.connection, remote_dir, op.found.emit,
                               lambda text, value: op.progress.emit(text, value), op.aborted)
    return job


def _ensure_remote_dirs(op, remote_dir, local_dir):
    """_createRemoteDirsFromLocalDirs: the missing folders, with the
    local folders' permissions."""
    missing = []
    while publishing.remote_stat(op.connection, remote_dir) is None:
        op.check_aborted()
        parent = posixpath.dirname(remote_dir)
        if not remote_dir or parent == remote_dir:
            raise remotefiles.RemoteError(f"Could not find any parent directory for {remote_dir!r}")
        missing.append((remote_dir, local_dir))
        remote_dir, local_dir = parent, os.path.dirname(local_dir)
    for path, _local in reversed(missing):
        op.connection.mkdir(path)


def upload_job(pairs, removals=()):
    """koTransferUploadOperation, then the remote removals
    (syncRemovedLocalItems). pairs and removals: [(key, local path,
    remote path)]."""
    def job(op):
        started = time.time()
        total = 0
        stats = []
        for _key, localpath, _remotepath in pairs:
            try:
                st = os.stat(localpath)
                total += st.st_size
                stats.append((st, None))
            except OSError as exc:
                stats.append((None, str(exc)))
        done_size = 0
        value = 0
        uploaded = []
        for (key, localpath, remotepath), (st, error) in zip(pairs, stats):
            op.check_aborted()
            if st is None:
                op.failed.emit(key, error)
                continue
            op.progress.emit(f"Uploading {remotepath}", value)
            op.starting.emit(key)
            md5hash = None
            if os.path.isdir(localpath):
                if publishing.remote_stat(op.connection, remotepath) is None:
                    _ensure_remote_dirs(op, remotepath, localpath)
            else:
                parent = posixpath.dirname(remotepath)
                if parent and publishing.remote_stat(op.connection, parent) is None:
                    _ensure_remote_dirs(op, parent, os.path.dirname(localpath))
                with open(localpath, "rb") as f:
                    data = f.read()
                md5hash = publishing.hashlib.md5(data).hexdigest()
                op.check_aborted()
                op.connection.write(remotepath, data)
                done_size += len(data)
            op.result.local.append((localpath, os.stat(localpath), md5hash))
            uploaded.append(remotepath)
            if total:
                value = int(done_size * 100 / total)
            op.completed.emit(key)
        for remotepath in uploaded:
            op.connection.invalidate(posixpath.dirname(remotepath))
        for remotepath in uploaded:
            op.result.remote.append((remotepath, publishing.remote_stat(op.connection, remotepath)))
        for key, localpath, remotepath in removals:
            op.check_aborted()
            op.starting.emit(key)
            info = publishing.remote_stat(op.connection, remotepath)
            if info is not None:
                if info.is_dir:
                    op.connection.remove_tree(remotepath)
                else:
                    op.connection.remove(remotepath)
            op.result.removed_local.append(localpath)
            op.result.removed_remote.append(remotepath)
            op.completed.emit(key)
        op.progress.emit(f"Upload finished, time taken: {time_taken(started)}", 100)
    return job


def download_job(pairs, removals=(), keep_in_place=True):
    """koTransferDownloadOperation, then the local removals
    (syncRemovedRemoteItems). pairs and removals: [(key, local path,
    remote path)]. A file is written to a temporary file next to its
    place first and moved there when complete (Komodo downloaded into a
    temporary folder and renamed); keep_in_place=False writes the files
    where given (the diff's copies)."""
    def job(op):
        started = time.time()
        infos = []
        total = 0
        for _key, _localpath, remotepath in pairs:
            op.check_aborted()
            info = publishing.remote_stat(op.connection, remotepath)
            if info is None:
                raise remotefiles.RemoteError(f"No remote file info for: {remotepath!r}")
            infos.append(info)
            total += info.size or 0
        done_size = 0
        value = 0
        for (key, localpath, remotepath), info in zip(pairs, infos):
            op.check_aborted()
            op.progress.emit(f"Downloading {remotepath}", value)
            op.starting.emit(key)
            md5hash = None
            if info.is_dir:
                os.makedirs(localpath, exist_ok=True)
            else:
                data = op.connection.read(remotepath)
                op.check_aborted()
                os.makedirs(os.path.dirname(localpath) or ".", exist_ok=True)
                if keep_in_place:
                    handle, temp = tempfile.mkstemp(prefix=".publishing_", dir=os.path.dirname(localpath) or ".")
                    with os.fdopen(handle, "wb") as f:
                        f.write(data)
                    if os.path.exists(localpath):
                        shutil.copymode(localpath, temp)
                    os.replace(temp, localpath)
                else:
                    with open(localpath, "wb") as f:
                        f.write(data)
                md5hash = publishing.hashlib.md5(data).hexdigest()
                done_size += info.size or len(data)
            op.result.local.append((localpath, os.stat(localpath), md5hash))
            op.result.remote.append((remotepath, info))
            if total:
                value = int(done_size * 100 / total)
            op.completed.emit(key)
        for key, localpath, remotepath in removals:
            op.check_aborted()
            op.starting.emit(key)
            if os.path.isdir(localpath) and not os.path.islink(localpath):
                shutil.rmtree(localpath, ignore_errors=True)
            elif os.path.lexists(localpath):
                os.remove(localpath)
            op.result.removed_local.append(localpath)
            op.result.removed_remote.append(remotepath)
            op.completed.emit(key)
        op.progress.emit(f"Download finished, time taken: {time_taken(started)}", 100)
    return job


def push_check_job(settings, localpath, remotepath, then):
    """koFilePushOperation.run: unless forced, a remote file that is gone
    or changed since the last transfer is a conflict."""
    def job(op):
        rsync = settings.remote_sync_info(remotepath)
        if rsync is not None:
            info = publishing.remote_stat(op.connection, remotepath)
            if info is None:
                publishing.set_status_override(localpath,
                                               publishing.SYNC_CONFLICT_REMOVED_REMOTELY_MODIFIED_LOCALLY)
                raise ConflictError("Conflict: The remote file was deleted")
            if rsync.has_changed(info):
                publishing.set_status_override(localpath, publishing.SYNC_CONFLICT_BOTH_MODIFIED)
                raise ConflictError("Conflict: The remote file has changed")
        then(op)
    return job


class ConflictError(Exception):
    pass

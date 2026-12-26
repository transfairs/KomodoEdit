"""The file status of source code control (Komodo IDE's koFileStatusService
with its KoSCCChecker per system, filesystem/koFileStatusService.py) and
the worker threads the SCC commands run in.

The status service checks one directory at a time in a thread of its
own: the deepest checkout among the enabled and functional backends
claims it (scc_backends.base.backend_for_path), and that backend's
file_status() gives the scc info of its files, the same keys as
Komodo's koIFileEx.scc. The UI only reads the cache: a path whose
directory was not checked yet asks for a check and shows no status
until `changed` says the directory was done. Nothing runs a version
control tool on the GUI thread (p4 asks its server even for the
checkout root).

Directories are checked again when the window becomes active (Komodo's
REASON_ONFOCUS_CHECK), on File > Refresh Status (a forced check, which
also clears the backends' caches) and in the background, every
<name>BackgroundMinutes for the systems whose <name>BackgroundCheck is
on.

Remote files (sftp:// and scp:// URIs) are checked by the backends that
work on them (remote Subversion, svn_remote.py); their cache keys are
the URIs, normalized but not case folded.

Komodo bugs not copied: an untracked folder of a checkout counted as
under version control; a conflicted file that was also edited showed
the edit color.
"""

import logging
import queue
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from qtedit.scc_backends import base

log = logging.getLogger(__name__)

BACKGROUND_TICK_MS = 60 * 1000
CHANGED_DELAY_MS = 50  # batch the directories done close together
MAX_DIRECTORIES = 2000


def norm(path):
    """The cache key of a path (a remote URI keeps its case)."""
    return base.path_key(path)


def _dirname(path):
    return base.path_dirname(path)


def _isdir(path):
    return bool(base.path_isdir(path))


def active_backends():
    """getAvailableSCCComponents(true): the enabled, functional systems."""
    result = []
    for backend in base.backends():
        try:
            if backend.enabled and backend.is_functional:
                result.append(backend)
        except Exception:  # a broken pref must not stop the others
            log.exception("scc backend %s", backend.name)
    return result


def scc_type(info):
    """The system of a file or directory (sccType, else sccDirType), or
    "" for none or an excluded one."""
    if not info or info.get("sccExclude"):
        return ""
    return info.get("sccType") or info.get("sccDirType") or ""


def color_var(info):
    """The skin color variable Komodo's scc.less gives a file's text
    (file_scc_status / file_scc_status_extra), or None. A conflict wins
    over an edit (Komodo's style sheet had it the other way round)."""
    if not info or not info.get("sccType") or info.get("sccExclude"):
        return None
    action = info.get("sccAction") or ""
    if info.get("sccConflict") or action == "conflict":
        return "scc-conflict"
    if action in ("edit", "integrate"):
        return "scc-modified"
    if action == "delete":
        return "scc-deleted"
    if action == "add":
        return "scc-new"
    if info.get("sccNeedSync"):
        return "scc-sync"
    if info.get("sccOk"):
        return "scc-ok"
    return None


_colors = {}


def color_for_var(var):
    """The scheme's color for an scc-* variable (a QColor) or None."""
    if not var:
        return None
    if var not in _colors:
        from PySide6.QtGui import QColor
        try:
            from qtedit.skin.css import load_colors
            value = load_colors().get(var)
        except Exception:
            value = None
        _colors[var] = QColor(value) if value else None
    return _colors[var]


class _Directory:
    __slots__ = ("time", "name", "root")

    def __init__(self, checked, name, root):
        self.time = checked
        self.name = name
        self.root = root


class StatusService(QObject):
    """One per process: what every window shows."""

    # Directories (normcase'd) whose status was checked.
    changed = Signal(list)
    _checked = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lock = threading.Lock()
        self._infos = {}  # norm path -> scc info
        self._dirs = {}  # norm directory -> _Directory
        self._pending = set()  # norm directories queued
        self._queue = queue.Queue()
        self._busy = False
        self._stopped = False
        self._thread = None
        self._done = []
        self._checked.connect(self._on_checked)
        self._changed_timer = QTimer(self)
        self._changed_timer.setSingleShot(True)
        self._changed_timer.setInterval(CHANGED_DELAY_MS)
        self._changed_timer.timeout.connect(self._emit_changed)
        self._background = QTimer(self)
        self._background.setInterval(BACKGROUND_TICK_MS)
        self._background.timeout.connect(self.background_check)
        self._background.start()

    # -- reading the cache (GUI thread) -------------------------------------------

    def info(self, path, request=True):
        """The scc info of a file or directory, or None while it is not
        known (a check of its directory is then asked for). A file of a
        checked directory without an entry gets a base info with the
        directory's system as sccDirType."""
        if not path:
            return None
        p = norm(path)
        with self._lock:
            info = self._infos.get(p)
            if info is not None:
                return info
            directory = self._dirs.get(p)
            if directory is not None:
                return self._dir_info(directory)
            parent = self._dirs.get(_dirname(p))
        if parent is not None:
            if parent.name is None:
                return None
            if request and _isdir(path):
                # A folder's own record says whether it is controlled.
                self.request(path)
            return base.base_scc_info(sccDirType=parent.name)
        if request:
            self.request(path if _isdir(path) else _dirname(path))
        return None

    def cached_info(self, path):
        """info() without the directory check of the file itself (for
        the trees, which paint many rows): only the parent is asked
        for."""
        if not path:
            return None
        p = norm(path)
        with self._lock:
            info = self._infos.get(p)
            if info is not None:
                return info
            known = _dirname(p) in self._dirs
        if not known:
            self.request(_dirname(path))
        return None

    @staticmethod
    def _dir_info(directory):
        if directory.name is None:
            return None
        return base.base_scc_info(sccType=directory.name, sccDirType=directory.name)

    def color(self, path):
        return color_for_var(color_var(self.cached_info(path)))

    def backend_for(self, path, request=True):
        """The active backend that controls the path, from the cache."""
        name = scc_type(self.info(path, request))
        if not name:
            return None
        backend = base.backend(name)
        if backend is None or backend not in active_backends():
            return None
        return backend

    def root_for(self, path):
        """The checkout root of a path from the cache (its directory's
        record), or None."""
        if not path:
            return None
        p = norm(path)
        with self._lock:
            directory = self._dirs.get(p) or self._dirs.get(_dirname(p))
        return directory.root if directory is not None else None

    def known(self, path):
        """Whether the directory (of a file) was checked."""
        p = norm(path)
        with self._lock:
            return p in self._dirs or _dirname(p) in self._dirs

    def is_idle(self):
        with self._lock:
            return not self._pending and not self._busy and self._queue.empty()

    # -- checking ------------------------------------------------------------------

    def request(self, directory, forced=False):
        """Check a directory (again)."""
        if not directory:
            return
        p = norm(directory)
        with self._lock:
            if p in self._pending and not forced:
                return
            self._pending.add(p)
        self._queue.put((directory, forced))
        self._ensure_thread()

    def refresh(self, directories=None, forced=True):
        """Check these directories again, or all known ones. forced is
        Komodo's REASON_FORCED_CHECK: the backends forget their caches
        too."""
        if forced:
            for backend in base.backends():
                try:
                    backend.clear_cache()
                except Exception:
                    log.exception("clear_cache of %s", backend.name)
        if directories is None:
            with self._lock:
                directories = list(self._dirs)
        for directory in directories:
            self.request(directory, forced)

    def refresh_below(self, root, forced=False):
        """The known directories at and below root, checked again (after
        a command changed files there)."""
        if not root:
            return
        r = norm(root)
        with self._lock:
            below = [d for d in self._dirs if base.path_under(d, r)]
        if r not in below:
            below.append(root)
        self.refresh(below, forced)

    def invalidate(self):
        """A pref changed (a system enabled, an executable set): forget
        everything, check the known directories again."""
        with self._lock:
            directories = list(self._dirs)
            self._infos.clear()
            self._dirs.clear()
        self.refresh(directories, forced=True)

    def activation_check(self):
        """The window became active: the known directories again, for the
        systems with background checking (Komodo's on-focus check; not
        for remote Subversion, whose checker left it out)."""
        self._recheck(lambda backend, age: backend.background_check and backend.check_on_activation)

    def background_check(self):
        """Every minute: what is older than its system's
        BackgroundMinutes, for the systems with BackgroundCheck."""
        self._recheck(lambda backend, age: backend.background_check
                      and age >= backend.background_minutes * 60)

    def _recheck(self, wanted):
        now = time.monotonic()
        with self._lock:
            items = list(self._dirs.items())
        for directory, record in items:
            if record.name is None:
                continue
            backend = base.backend(record.name)
            if backend is not None and wanted(backend, now - record.time):
                self.request(directory)

    def _ensure_thread(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._work, name="scc-status", daemon=True)
        self._thread.start()

    def _work(self):
        while not self._stopped:
            try:
                directory, forced = self._queue.get(timeout=5)
            except queue.Empty:
                with self._lock:
                    if self._queue.empty():
                        self._thread = None
                        return
                continue
            with self._lock:
                self._busy = True
                self._pending.discard(norm(directory))
            try:
                self._check(directory, forced)
            except Exception:
                log.exception("scc status of %s", directory)
            finally:
                with self._lock:
                    self._busy = False
            try:
                self._checked.emit(norm(directory))
            except RuntimeError:  # the service is gone (exit)
                return

    def _check(self, directory, forced):
        """KoSCCChecker.updateSCCInfo for one directory (worker thread)."""
        best = None
        for backend in active_backends():
            if not backend.handles(directory):
                continue
            try:
                root = backend.get_root(directory)
            except Exception:
                log.exception("get_root of %s", backend.name)
                root = None
            if root and (best is None or len(norm(root)) > len(norm(best[1]))):
                best = (backend, root)
        status = {}
        if best is not None:
            backend, root = best
            try:
                status = backend.file_status(directory, recursive=backend.recursive, forced=forced) or {}
            except Exception:
                log.exception("file_status of %s in %s", backend.name, directory)
                status = {}
        d = norm(directory)
        with self._lock:
            for key in [k for k in self._infos if _dirname(k) == d or k == d]:
                del self._infos[key]
            if best is None:
                self._dirs[d] = _Directory(time.monotonic(), None, None)
            else:
                backend, root = best
                self._dirs[d] = _Directory(time.monotonic(), backend.name, root)
                for path, info in status.items():
                    self._infos[norm(path)] = info
                if d not in self._infos:
                    self._infos[d] = base.base_scc_info(sccType=backend.name, sccDirType=backend.name)
            while len(self._dirs) > MAX_DIRECTORIES:
                oldest = min(self._dirs, key=lambda k: self._dirs[k].time)
                del self._dirs[oldest]

    @Slot(str)
    def _on_checked(self, directory):
        self._done.append(directory)
        self._changed_timer.start()

    def _emit_changed(self):
        done, self._done = self._done, []
        if done:
            self.changed.emit(done)

    def wait(self, timeout=20):
        """Tests: until the queue is done and `changed` was sent."""
        from PySide6.QtWidgets import QApplication
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            QApplication.processEvents()
            if self.is_idle() and not self._done and not self._changed_timer.isActive():
                return True
            time.sleep(0.01)
        return False

    def stop(self):
        self._stopped = True


_service = None


def service():
    global _service
    if _service is None:
        _service = StatusService()
    return _service


# The commands' worker threads ------------------------------------------------------

_tasks = set()


class Task(QObject):
    """One SCC command in a thread of its own (Komodo's async operations
    with their koIAsyncCallback): fn(on_output) runs there; `done`
    (result, error) and `output` (text) come on the GUI thread. stop()
    kills the backend's running process (koIAsyncOperation.stop)."""

    done = Signal(object, object)
    output = Signal(str)
    _finished = Signal(object, object)
    _output = Signal(str)

    def __init__(self, fn, backend=None, parent=None):
        super().__init__(parent)
        self._fn = fn
        self.backend = backend
        self.running = False
        self.stopped = False
        self._finished.connect(self._on_finished)
        self._output.connect(self._on_output)

    def start(self):
        self.running = True
        _tasks.add(self)
        threading.Thread(target=self._run, name="scc-command", daemon=True).start()
        return self

    def _run(self):
        try:
            result = self._fn(self._output.emit)
        except Exception as exc:  # SCCError and the unexpected alike
            if not isinstance(exc, base.SCCError):
                log.exception("scc command")
            self._finished.emit(None, exc)
        else:
            self._finished.emit(result, None)

    def stop(self):
        self.stopped = True
        if self.backend is not None and self.running:
            self.backend.abort()

    @Slot(object, object)
    def _on_finished(self, result, error):
        self.running = False
        _tasks.discard(self)
        self.done.emit(result, error)

    @Slot(str)
    def _on_output(self, text):
        self.output.emit(text)


def run_async(fn, on_done, backend=None, on_output=None, parent=None):
    """fn(on_output) in a worker thread, then on_done(result, error)."""
    task = Task(fn, backend, parent)

    def deliver(result, error):
        try:
            on_done(result, error)
        except RuntimeError as exc:
            # The window or widget that asked is gone (closed meanwhile).
            if "already deleted" not in str(exc):
                raise
    task.done.connect(deliver)
    if on_output is not None:
        task.output.connect(on_output)
    return task.start()


def error_text(error):
    """An SCCError's message with the tool's output (Komodo's data)."""
    if error is None:
        return ""
    if isinstance(error, base.SCCError):
        parts = [str(error)]
        for extra in (getattr(error, "stderr", ""), getattr(error, "stdout", "")):
            extra = (extra or "").strip()
            if extra and extra not in parts[0]:
                parts.append(extra)
        return "\n".join(p for p in parts if p)
    return str(error)

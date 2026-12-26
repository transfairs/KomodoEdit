"""What Komodo IDE's source code control backends share (scc/koISCC.idl,
scc/koSCCBase.py, filesystem/fileStatusUtils.p.py's KoSCCChecker).

A backend is one version control system (git, hg, bzr, svn, cvs, p4). It
does two jobs, as Komodo's koSCC service and koFileStatusChecker pair did:

- the commands (koISCC): synchronous methods here, run by the UI in a
  worker thread (Komodo ran them as async operations). Paths are local
  paths, not URIs. Each command returns a Result (or the documented
  type); a failure raises SCCError with the tool's output.
- the file status (KoSCCChecker): ``file_status(directory)`` returns
  {path: scc info dict} for the files of one directory, the same keys as
  Komodo's koIFileEx.scc (``base_scc_info()``), which Places, Open Files,
  the tab icons and the status bar show.

Long commands (checkout, init, push, pull, update) pass their output to
``on_output(text)`` as it comes (Komodo's koITerminalHandler) and can be
stopped from another thread with ``abort()``.
"""

import os
import posixpath
import re
import shlex
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from typing import Callable, List, Optional
from urllib.parse import unquote, urlparse

from qtedit import which as which_module

# koISCC's file status constants.
STATUS_UNKNOWN = -1
STATUS_OK = 0
STATUS_MODIFIED = 1
STATUS_ADDED = 2
STATUS_DELETED = 3
STATUS_REPLACED = 4
STATUS_MODIFIED_PROPERTY = 5
STATUS_CONFLICT = 6

STATUS_NAMES = {
    STATUS_UNKNOWN: "Unknown", STATUS_OK: "Ok", STATUS_MODIFIED: "Modified", STATUS_ADDED: "Added",
    STATUS_DELETED: "Deleted", STATUS_REPLACED: "Replaced", STATUS_MODIFIED_PROPERTY: "Property modified",
    STATUS_CONFLICT: "Conflict",
}


class SCCError(Exception):
    """A command failed: message, and what the tool printed."""

    def __init__(self, message, stdout="", stderr="", argv=None, cwd=None):
        super().__init__(message)
        self.stdout = stdout or ""
        self.stderr = stderr or ""
        self.argv = argv
        self.cwd = cwd


@dataclass
class Result:
    """A command's outcome: the text Komodo showed in the SCC output
    widget (stdout and stderr together), and the exit code."""
    output: str = ""
    code: int = 0
    stdout: str = ""
    stderr: str = ""
    revision: str = ""  # a commit's new revision (Komodo's "as revision N"), else ""


@dataclass
class HistoryItem:
    """koISCCHistoryItem."""
    version: str = ""
    change: str = ""
    author: str = ""
    date: str = ""
    action: str = ""
    message: str = ""
    path: str = ""  # koISCCHistoryItem.uri, a local path here


@dataclass
class FileStatusItem:
    """koISCCFileStatusItem."""
    path: str = ""  # uriSpec, a local path here
    relative_path: str = ""
    status: int = STATUS_UNKNOWN
    is_out_of_sync: bool = False


# koIFileEx.scc's keys (KoSCCChecker.baseFileSCCInfo; sccHaveOnDisk was
# deprecated in Komodo 8.1 and is left out).
BASE_SCC_INFO = {
    "sccType": "", "sccDirType": "", "sccExclude": 0, "sccLocalRevision": "", "sccRevDate": "",
    "sccDepotRevision": "", "sccNeedSync": 0, "sccSync": 0, "sccOk": 0, "sccConflict": 0,
    "sccAction": "", "sccStatus": "", "sccChange": "",
}


def base_scc_info(**values):
    info = dict(BASE_SCC_INFO)
    info.update(values)
    return info


def user_env():
    """koprocessutils.getUserEnv: the environment the tools run in."""
    from qtedit import environ
    return dict(environ.user_environment())


_WINDOWS = sys.platform.startswith("win")


def split_options(options):
    """An options string as an argument list (a list is taken as is)."""
    if not options:
        return []
    if isinstance(options, (list, tuple)):
        return [str(option) for option in options]
    argv = shlex.split(options, posix=not _WINDOWS)
    if _WINDOWS:
        argv = [a[1:-1] if len(a) > 1 and a[0] == a[-1] and a[0] in "\"'" else a for a in argv]
    return argv


def join_command_line(argv):
    if _WINDOWS:
        return subprocess.list2cmdline(argv)
    return shlex.join(argv)


def local_path(location):
    """A local path or file:// URI (Komodo's locationURL) as a local path."""
    if location and location.startswith("file:"):
        parsed = urlparse(location)
        path = unquote(parsed.path)
        if _WINDOWS and re.match(r"^/[A-Za-z]:", path):
            path = path[1:]
        if parsed.netloc and parsed.netloc != "localhost":
            path = "//" + parsed.netloc + path
        return os.path.normpath(path)
    return location


# Remote paths (sftp://site/path URIs, the files of remotefiles.py): the
# path helpers below take local paths and such URIs alike.

def is_remote(path):
    from qtedit import remotefiles
    return remotefiles.is_remote(path)


def split_remote(uri):
    """(scheme://site, path on the server) of a remote URI ("/" for
    none); the path is unquoted."""
    from qtedit import remotefiles
    site = remotefiles.server_of(uri)
    if site is None:
        return None, None
    return site, unquote(uri[len(site):]) or "/"


def remote_uri(site, path):
    """The URI of a path on the server of site (scheme://site)."""
    from urllib.parse import quote
    return site + "/" + quote(path.lstrip("/"), safe="/~")


def path_norm(path):
    """os.path.normpath; a remote URI loses its trailing slash."""
    if is_remote(path):
        site, rest = split_remote(path)
        rest = posixpath.normpath(rest) if rest else "/"
        if rest.startswith("//"):
            rest = "/" + rest.lstrip("/")
        return remote_uri(site, rest)
    return os.path.normpath(path)


def path_key(path):
    """The key of a path in caches: normcase'd and normalized (a remote
    URI as path_norm has it)."""
    if is_remote(path):
        return path_norm(path)
    return os.path.normcase(os.path.normpath(path))


def path_dirname(path):
    if is_remote(path):
        site, rest = split_remote(path_norm(path))
        return remote_uri(site, posixpath.dirname(rest) or "/")
    return os.path.dirname(path)


def path_basename(path):
    if is_remote(path):
        return posixpath.basename(split_remote(path_norm(path))[1])
    return os.path.basename(path)


def path_join(directory, *names):
    if is_remote(directory):
        site, rest = split_remote(directory)
        return path_norm(remote_uri(site, posixpath.join(rest, *[n.replace(os.sep, "/") for n in names])))
    return os.path.join(directory, *names)


def path_isdir(path):
    """Whether the path is a folder: for a remote URI only from what was
    listed already (None when that does not say)."""
    if is_remote(path):
        from qtedit import remotefiles
        return remotefiles.service().cached_is_dir(path)
    return os.path.isdir(path)


def path_under(path, directory):
    """Whether path is directory or inside it."""
    if is_remote(path) != is_remote(directory):
        return False
    path, directory = path_key(path), path_key(directory)
    sep = "/" if is_remote(path) else os.sep
    return path == directory or path.startswith(directory.rstrip(sep) + sep)


def common_base(paths):
    """getCommonBaseAndRelativePathsFromURIs: (base directory, paths
    relative to it). A single directory is its own base."""
    paths = [os.path.normpath(p) for p in paths]
    if not paths:
        return "", []
    if len(paths) == 1:
        if os.path.isdir(paths[0]):
            return paths[0], []
        return os.path.dirname(paths[0]), [os.path.basename(paths[0])]
    base = os.path.commonpath(paths)
    if not os.path.isdir(base):
        base = os.path.dirname(base)
    return base, [os.path.relpath(p, base) for p in paths]


def group_by_directory(paths, split_directories=False):
    """groupFilesByDirectory: {directory: [names]} (a directory alone maps
    to an empty list unless split_directories)."""
    groups = {}
    for path in paths:
        path = os.path.normpath(path)
        if not split_directories and os.path.isdir(path):
            groups.setdefault(path, [])
            continue
        groups.setdefault(os.path.dirname(path), []).append(os.path.basename(path))
    return groups


def parent_containing(name, start, max_traversal=20):
    """getParentDirContainingName: the nearest directory from `start` up
    that holds `name` (a file or directory), or None."""
    directory = start if os.path.isdir(start) else os.path.dirname(start)
    for _ in range(max_traversal):
        if os.path.exists(os.path.join(directory, name)):
            return directory
        parent = os.path.dirname(directory)
        if not parent or parent == directory:
            return None
        directory = parent
    return None


class SCCBackend:
    """KoSCCBase plus KoSCCChecker for one system. Subclasses set the
    class attributes and implement the commands they support (the rest
    raise SCCError "not supported")."""

    name = "xxx"  # git, hg, bzr, svn, cvs, p4
    label = "Xxx"  # the UI name (Komodo's sccNameDict: Git, Mercurial, ...)
    executable_basename = "xxx"
    is_dvcs = False
    # The directory or file that marks a checkout (".git"), for the
    # repository root and the "is this file under version control" check.
    control_name = None
    # Commands this backend supports (getValue("supports_command")).
    supported_commands = ()
    # Komodo's file status ranking weight (higher wins when two checkers
    # claim a file).
    ranking_weight = 0
    # The prefs' prefix (<prefix>Enabled, <prefix>Executable, ...): the
    # name unless set.
    pref_prefix = None
    # Whether the backend works on remote files (sftp:// and scp:// URIs)
    # instead of local paths.
    remote = False
    # Whether the window becoming active checks its directories again
    # (Komodo's REASON_ONFOCUS_CHECK).
    check_on_activation = True

    def __init__(self, prefs=None):
        """prefs: a callable returning the global PrefSet (so pref changes
        apply at once); None uses qtedit's global prefs."""
        self._prefs = prefs
        self._process = None
        self._process_lock = threading.Lock()
        self._aborted = False

    # -- prefs ------------------------------------------------------------

    @property
    def prefs(self):
        if self._prefs is not None:
            return self._prefs()
        from qtedit.prefs import get_global_prefs
        return get_global_prefs()

    @property
    def prefix(self):
        return self.pref_prefix or self.name

    def pref(self, suffix, default=None):
        """The backend's own pref, e.g. pref("Executable") -> gitExecutable."""
        return self.prefs.get(self.prefix + suffix, default)

    def handles(self, path):
        """Whether the path is of the kind this backend works on (local,
        or remote for a remote backend); not whether it is controlled."""
        return bool(path) and is_remote(path) == self.remote

    @property
    def enabled(self):
        return bool(self.pref("Enabled", True))

    @property
    def background_check(self):
        return bool(self.pref("BackgroundCheck", True))

    @property
    def background_minutes(self):
        return int(self.pref("BackgroundMinutes", 15) or 15)

    @property
    def recursive(self):
        return bool(self.pref("Recursive", False))

    # -- the executable --------------------------------------------------

    @property
    def executable(self):
        """The executable pref, else the tool found on PATH (or None)."""
        configured = self.pref("Executable", "") or ""
        if configured:
            return configured
        return self.find_executable(self.executable_basename)

    @staticmethod
    def find_executable(command):
        exts = [".exe", ".com", ".bat", ".cmd"] if sys.platform.startswith("win") else None
        path = user_env().get("PATH", "").split(os.pathsep)
        try:
            return which_module.which(command, exts=exts, path=path)
        except which_module.WhichError:
            return None

    @property
    def is_functional(self):
        executable = self.executable
        return bool(executable) and os.path.exists(executable)

    @property
    def reason_not_functional(self):
        return "" if self.is_functional else f"no {self.name} executable could be found"

    # -- getValue ---------------------------------------------------------

    def get_value(self, name, data=""):
        """koISCC.getValue: supports_command, external_diff,
        cmdline_arg_for_diff_revision, supports_checkout_url,
        get_checkout_command_line, push_options, supports_push_feature,
        repository_root, push_default_repo; the DVCS backends also answer
        branches, current_branch and tags."""
        if name == "supports_command":
            return "Yes" if data in self.supported_commands else ""
        if name == "external_diff":
            return "1" if self.pref("_uses_externaldiff", False) else ""
        if name == "cmdline_arg_for_diff_revision":
            return str(data)
        if name == "supports_checkout_url":
            return "Yes" if self.name in (data or "") else ""
        if name == "repository_root":
            return self.get_root(data) or ""
        return ""

    # -- running the tool ---------------------------------------------------

    def run(self, args, cwd=None, input=None, env=None, on_output=None, check=True):
        """The executable with args in cwd: Result. With on_output, the
        output goes to it line by line as it comes. check raises SCCError
        on a non-zero exit code. A None value in env removes that
        variable from the environment."""
        executable = self.executable
        if not executable:
            raise SCCError(self.reason_not_functional)
        argv = [executable] + list(args)
        environment = user_env()
        for name, value in (env or {}).items():
            if value is None:
                for key in [k for k in environment if (k.upper() == name.upper() if _WINDOWS else k == name)]:
                    del environment[key]
            else:
                environment[name] = value
        kwargs = {}
        if sys.platform.startswith("win"):
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            process = subprocess.Popen(
                argv, cwd=cwd or None, env=environment, stdin=subprocess.PIPE if input is not None
                else subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs)
        except OSError as error:
            raise SCCError(str(error), argv=argv, cwd=cwd)
        with self._process_lock:
            self._process = process
            self._aborted = False
        try:
            if on_output is None:
                out, err = process.communicate(input.encode("utf-8") if isinstance(input, str) else input)
            else:
                out, err = self._stream(process, input, on_output)
        finally:
            with self._process_lock:
                self._process = None
        stdout = _decode(out)
        stderr = _decode(err)
        if self._aborted:
            raise SCCError("aborted", stdout, stderr, argv, cwd)
        result = Result(output=(stdout + ("\n" if stdout and stderr and not stdout.endswith("\n") else "")
                                + stderr), code=process.returncode, stdout=stdout, stderr=stderr)
        if check and process.returncode != 0:
            raise SCCError(stderr.strip() or stdout.strip() or f"{self.name} exited with {process.returncode}",
                           stdout, stderr, argv, cwd)
        return result

    @staticmethod
    def _stream(process, input, on_output):
        chunks = {"out": [], "err": []}

        def pump(stream, key):
            for raw in iter(stream.readline, b""):
                chunks[key].append(raw)
                on_output(_decode(raw))
            stream.close()
        threads = [threading.Thread(target=pump, args=(process.stdout, "out"), daemon=True),
                   threading.Thread(target=pump, args=(process.stderr, "err"), daemon=True)]
        for thread in threads:
            thread.start()
        if input is not None:
            process.stdin.write(input.encode("utf-8") if isinstance(input, str) else input)
            process.stdin.close()
        process.wait()
        for thread in threads:
            thread.join()
        return b"".join(chunks["out"]), b"".join(chunks["err"])

    def abort(self):
        """Stop the running command (koStoppableAsyncSccOperation.stop)."""
        with self._process_lock:
            process = self._process
            self._aborted = process is not None
        if process is not None:
            try:
                process.kill()
            except OSError:
                pass

    # -- the repository -----------------------------------------------------

    def get_root(self, path):
        """getRoot: the checkout's top directory for a path, or None."""
        if not self.control_name:
            return None
        return parent_containing(self.control_name, path)

    def is_controlled(self, path):
        """Whether the path lies in a checkout of this system."""
        return self.get_root(path) is not None

    # -- the commands (koISCC); subclasses implement what they support --------

    def _unsupported(self, command):
        raise SCCError(f"{self.label} does not support {command}")

    def add(self, paths, mode="", message=""):
        self._unsupported("add")

    def init_repo(self, path, options="", on_output=None):
        self._unsupported("init")

    def stage(self, paths):
        self._unsupported("stage")

    def unstage(self, paths):
        self._unsupported("unstage")

    def commit(self, paths, message, options=""):
        self._unsupported("commit")

    def remove(self, paths, force=False, recursive=False):
        self._unsupported("remove")

    def update(self, paths, options="", on_output=None):
        self._unsupported("update")

    def pull(self, paths, options="", on_output=None):
        self._unsupported("pull")

    def pull_rebase(self, paths, options="", on_output=None):
        self._unsupported("pullRebase")

    def revert(self, paths, options=""):
        self._unsupported("revert")

    def edit(self, paths):
        self._unsupported("edit")

    def diff(self, paths, options="", external=""):
        """The diff text of the paths (or the external tool started)."""
        self._unsupported("diff")

    def diff_relative(self, base, relative_paths, options="", external=""):
        return self.diff([os.path.join(base, p) for p in relative_paths] or [base], options, external)

    def diff_revisions(self, path1, revision1, path2, revision2, local_path, options="", external=""):
        self._unsupported("diffRevisions")

    def history(self, path, options="", limit=-1) -> List[HistoryItem]:
        self._unsupported("history")

    def status(self, paths, recursive=False, options="") -> List[FileStatusItem]:
        self._unsupported("status")

    def status_count(self, paths) -> int:
        """The number of changed files (the dynamic button's badge)."""
        return sum(1 for item in self.status(paths, True) if item.status not in (STATUS_OK, STATUS_UNKNOWN))

    def checkout_branch(self, path, branch):
        self._unsupported("checkout_branch")

    def branches(self, path) -> List[str]:
        """The local branches (for checkout_branch); [] when none."""
        return []

    def current_branch(self, path) -> Optional[str]:
        return None

    def checkout(self, repository_url, location, options="", on_output=None):
        self._unsupported("checkout")

    def cat(self, path, options=""):
        """The file's content at a revision (options) as text."""
        self._unsupported("cat")

    # koISCCDVCS
    def push(self, remote, local_path, revisions=(), tags=(), options="", dry_run=False, on_output=None):
        self._unsupported("push")

    def known_remotes(self, local_path) -> List[List[str]]:
        """getKnownRemotes: [[url, name]] pairs."""
        return []

    def push_options(self):
        """getValue("push_options"): [[option, "bool", label]]."""
        return []

    def supports_push_feature(self, feature):
        """getValue("supports_push_feature"): branches, multiple_branches,
        tags, multiple_tags."""
        return False

    def push_default_repo(self, local_path):
        return ""

    def local_branches_and_tags(self, local_path):
        """The push dialog's lists: (branches, tags)."""
        return [], []

    def checkout_command_line(self, repository_url, location, options=""):
        """getValue("get_checkout_command_line")."""
        return ""

    # -- the file status (KoSCCChecker.updateSCCInfo) --------------------------

    def file_status(self, directory, recursive=False, forced=False) -> dict:
        """{path: scc info} for the files in directory (and below with
        recursive), each a base_scc_info() dict with sccType=self.name.
        Untracked and ignored files of a checkout may come with sccType ""
        and sccDirType set (as Komodo cached them; the UI offers Add for
        them). {} when the directory is not in a checkout. forced is Komodo's REASON_FORCED_CHECK (a
        refresh asked for by the user: the server may be asked too)."""
        return {}

    def clear_cache(self):
        """Forget what the backend cached (repository roots, settings):
        a forced refresh or a pref change."""


@dataclass
class Registry:
    backends: List[SCCBackend] = field(default_factory=list)

    def by_name(self, name):
        return next((b for b in self.backends if b.name == name), None)


_registry = Registry()


def register(backend):
    """Add (or replace by name) a backend instance."""
    _registry.backends[:] = [b for b in _registry.backends if b.name != backend.name]
    _registry.backends.append(backend)
    _registry.backends.sort(key=lambda b: -b.ranking_weight)
    return backend


def backends() -> List[SCCBackend]:
    return list(_registry.backends)


def backend(name) -> Optional[SCCBackend]:
    return _registry.by_name(name)


def backend_for_path(path, only_enabled=True) -> Optional[SCCBackend]:
    """The system that controls path (the deepest checkout wins, then the
    ranking weight): Komodo's ko.scc.getServiceForFile."""
    best = None
    best_depth = -1
    for candidate in _registry.backends:
        if only_enabled and not candidate.enabled:
            continue
        if not candidate.handles(path):
            continue
        root = candidate.get_root(path)
        if root is None:
            continue
        depth = len(path_norm(root))
        if depth > best_depth:
            best, best_depth = candidate, depth
    return best


def _decode(data):
    if not data:
        return ""
    if isinstance(data, str):
        return data
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode(sys.getfilesystemencoding() or "latin-1", "replace")


OutputCallback = Callable[[str], None]

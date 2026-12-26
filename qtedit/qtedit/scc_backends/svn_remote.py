"""Subversion for remote files (Komodo IDE's remotesvn extension:
components/koRemoteSvn.py with its KoSVNRemote service and
koSvnRemoteFileChecker, pylib/svnremotelib.py).

The files are sftp:// and scp:// URIs (remotefiles.py). Their working
copy is on the server, so svn runs there: each command is a shell
command run over the file's SSH connection, "cd <folder> && svn ...".
The output is parsed as the local Subversion backend parses it (svn.py:
``svn status --xml``, ``svn log --xml``).

The SSH side: an open connection of the application's remote files
(remotefiles.service()) is used when there is one, else a connection of
this backend's own, which never asks anything (no login or host key
prompts: it runs in worker threads); it logs in with what the
application's connections were given this session, the server's saved
password or the SSH agent. Tests and other callers can give a runner
of their own instead (``SvnRemoteBackend(runner=...)``).

Prefs (Komodo's names): svnremoteEnabled, svnremoteExecutable (the svn
command on the server, "svn" by default), svnremoteBackgroundCheck,
svnremoteBackgroundMinutes and svnremoteRecursive; qtedit adds
svnremoteDiffOptions. Preferences > Source Code Control > Remote
Subversion shows them (prefs_ui.py).

The file status: a directory is under remote Subversion when it or a
folder above it on the server holds a ".svn" folder (found with one
shell command, no svn needed); then ``svn status --xml -v`` there gives
its files' status. A refresh asked for by the user also asks the svn
server whether the files are out of date (-u), as Komodo did. As in
Komodo, the window becoming active does not check remote folders again
(the background checks and File > Refresh Status do). A server that
can not be reached is left alone for a minute.

Not ported: koIRemoteSvn.idl (an interface with an initialize()
nobody implemented or called), install.rdf (the extension's install
manifest) and checkout (Komodo's remote service had none; qtedit's
checkout wizard checks out to a local folder).

Komodo bugs not copied:
- the commit message was written to a local temporary file and svn on
  the server was given that local path, so commits failed; the message
  goes to a temporary file on the server now.
- Remove always failed (it used an undefined raw_stderr and an
  unimported svnlib).
- Compare revisions (diffRevisions) always failed: it passed a remote=
  argument diff() did not take.
- the commands ran the local svn's path (the svnExecutable pref) on the
  server; only the file status used svnremoteExecutable. Both use
  svnremoteExecutable now.
- remote Subversion counted as not working when no local svn was found
  (isFunctional came from the local svn executable).
- the service had no getValue, status or checkout, so the SCC UI's
  "supports_command" checks failed and the commit window had no file
  list; getValue and status are there now.
- the folder and the arguments were put into the remote shell command
  unquoted ("cd %s && %s", quotes only around arguments with a space,
  ";" or "="): paths with spaces or shell characters broke, and file
  names could run shell commands. Everything is shell-quoted now, and
  the command runs in sh whatever the login shell is.
- LC_MESSAGES and LANGUAGE were set in the local environment, not on
  the server, so svn answered in the server's language.
- a commit of files on several servers ran on the first file's server
  only.
- the diff's "Index:" lines were made local paths (os.path.abspath of
  the server path); they name the file's URI now.
- the status checker ran svn status in every remote folder, also those
  outside a working copy, and reported every failure as an "SVN Status
  Error"; a folder without ".svn" above it is simply not controlled.
- the file checker wrote the date to "sccRevdate" (koIFileEx.scc has
  sccRevDate) and gave unmodified files sccStatus "" instead of "ok".
- svn ran with prompts enabled (it could wait for a password nobody
  could type); it runs with --non-interactive.
- add, update and revert reported a failure as success (only stderr was
  shown); a failing command is an error now.
- reverting a folder only reverted the folder's own properties; it
  reverts what is below it too (--depth infinity).
- paths containing "@" were taken as peg revisions by svn.
- the background check could open login dialogs from its thread; the
  backend's own connection never asks (see above).
- stopping a command did nothing (SvnAsyncOp.stop); it closes the SSH
  channel now.
"""

import posixpath
import re
import shlex
import threading
import time

from qtedit.scc_backends import base, svn
from qtedit.scc_backends.svn import parse_log_xml, target

SCHEMES = ("sftp", "scp")
DEFAULT_EXECUTABLE = "svn"
# How long a command may stay silent before it counts as hung (svn may
# wait for its server).
COMMAND_TIMEOUT = 600
# How long a server that could not be reached is left out of the file
# status checks.
UNREACHABLE_SECONDS = 60

# The svn root of a folder on the server, without svn: the nearest
# folder with a .svn holding wc.db (Subversion 1.7+), else the topmost
# of the folders with a .svn (one per folder before 1.7). Printed
# between markers, so a login banner or profile output does not count.
_ROOT_SCRIPT = """d={path}; r=; n=0
while [ $n -lt 40 ]; do
  if [ -d "$d/{name}" ]; then
    r=$d
    [ -e "$d/{name}/wc.db" ] && break
  elif [ -n "$r" ]; then
    break
  fi
  [ "$d" = / ] && break
  d=$(dirname "$d"); n=$((n+1))
done
printf '<<root>>%s<<end>>' "$r"
"""

# English messages (svn.py's _env), and LC_ALL moved to LC_CTYPE so it
# does not override them.
_LOCALE = ('if [ -n "$LC_ALL" ]; then LC_CTYPE=$LC_ALL; export LC_CTYPE; unset LC_ALL; fi; '
           'LC_MESSAGES=C; LANGUAGE=C; export LC_MESSAGES LANGUAGE; ')


def quote_path(path):
    """A server path for the shell: "~" and "~/..." keep their tilde."""
    if path == "~":
        return "~"
    if path.startswith("~/"):
        return "~/" + shlex.quote(path[2:])
    return shlex.quote(path)


def handles(path):
    """Whether the path is a remote file svn could run for (sftp, scp)."""
    if not base.is_remote(path):
        return False
    return path.split(":", 1)[0].lower() in SCHEMES


class SSHRunner:
    """Runs shell commands on the server of a remote URI's site (see the
    module docstring). Called as runner(site, command, input, on_output)
    -> (exit code, stdout bytes, stderr bytes); abort() stops what runs."""

    def __init__(self):
        self._lock = threading.Lock()
        self._service = None
        self._channels = set()
        self._local = threading.local()

    def _own_service(self):
        from qtedit import remotefiles
        main = remotefiles.service()
        if self._service is None:
            self._service = remotefiles.RemoteService(servers_file=main.servers_file)
        self._service.timeout, self._service.expiry = main.timeout, main.expiry
        self._service._sessions.update(main._sessions)
        return self._service

    def connection(self, site):
        from qtedit import remotefiles
        main = remotefiles.service()
        location = main.parse(site + "/")
        if location is None:
            raise base.SCCError(f"Not a remote file: {site}")
        if location.protocol not in SCHEMES:
            raise base.SCCError(f"{location.protocol.upper()} can not run commands on the server.")
        connection = main.open_connection(location)
        if connection is None:
            with self._lock:
                own = self._own_service()
                connection = own.connect(own.parse(site + "/"), "/")
        return connection

    def __call__(self, site, command, input=None, on_output=None):
        from qtedit import remotefiles
        try:
            connection = self.connection(site)
            return connection.run_command(
                command, data=input, timeout=max(COMMAND_TIMEOUT, connection.timeout), on_output=on_output,
                on_channel=self._track)
        except remotefiles.RemoteError as error:
            raise base.SCCError(str(error)) from None
        finally:
            self._untrack()

    def _track(self, channel):
        with self._lock:
            self._channels.add(channel)
        self._local.channel = channel

    def _untrack(self):
        channel = getattr(self._local, "channel", None)
        self._local.channel = None
        if channel is not None:
            with self._lock:
                self._channels.discard(channel)

    def abort(self):
        with self._lock:
            channels = list(self._channels)
        for channel in channels:
            try:
                channel.close()
            except Exception:  # noqa: BLE001
                pass


class SvnRemoteBackend(svn.SvnBackend):
    """KoSVNRemote with koSvnRemoteFileChecker: the paths are remote URIs."""

    name = "svn_remote"
    label = "Subversion (remote)"
    executable_basename = "svn"
    pref_prefix = "svnremote"
    remote = True
    check_on_activation = False  # koSvnRemoteFileChecker left out REASON_ONFOCUS_CHECK
    supported_commands = ("add", "commit", "diff", "history", "remove", "revert", "status", "update")
    ranking_weight = 90  # koSvnRemoteFileChecker.ranking_weight

    def __init__(self, prefs=None, runner=None):
        super().__init__(prefs)
        self._runner = runner
        self._default_runner = None
        self._roots = {}  # path key -> root URI or None
        self._unreachable = {}  # site -> monotonic time of the failure
        self._cache_lock = threading.Lock()
        self._aborted_flag = threading.Event()

    # -- the runner ----------------------------------------------------------------

    @property
    def runner(self):
        if self._runner is not None:
            return self._runner
        if self._default_runner is None:
            self._default_runner = SSHRunner()
        return self._default_runner

    @property
    def executable(self):
        """The svn command on the server (svnremoteExecutable)."""
        return (self.pref("Executable", DEFAULT_EXECUTABLE) or DEFAULT_EXECUTABLE).strip() or DEFAULT_EXECUTABLE

    @property
    def is_functional(self):
        if self._runner is not None:
            return True
        try:
            import paramiko  # noqa: F401
        except ImportError:
            return False
        return True

    @property
    def reason_not_functional(self):
        return "" if self.is_functional else "the paramiko module (SSH) is not installed"

    def handles(self, path):
        return handles(path)

    def _env(self):
        return {}

    def _exec(self, site, script, input=None, on_output=None, check=True, argv=None, cwd=None):
        """script run by sh on the server of site: a Result."""
        command = "sh -c " + shlex.quote(script)
        self._aborted_flag.clear()
        stream = None if on_output is None else (lambda data: on_output(base._decode(data)))
        data = input.encode("utf-8") if isinstance(input, str) else input
        code, out, err = self.runner(site, command, data, stream)
        stdout, stderr = base._decode(out), base._decode(err)
        if self._aborted_flag.is_set():
            raise base.SCCError("aborted", stdout, stderr, argv, cwd)
        result = base.Result(output=(stdout + ("\n" if stdout and stderr and not stdout.endswith("\n") else "")
                                     + stderr), code=code, stdout=stdout, stderr=stderr)
        if check and code != 0:
            raise base.SCCError(stderr.strip() or stdout.strip() or f"svn exited with {code}", stdout, stderr,
                                argv, cwd)
        return result

    def _svn_script(self, args, path):
        line = " ".join(shlex.quote(str(a)) for a in [self.executable] + list(args))
        return f"cd {quote_path(path)} && {_LOCALE}{line}"

    def run(self, args, cwd=None, input=None, env=None, on_output=None, check=True):
        """svn with args in the remote folder cwd (a URI)."""
        if not cwd or not base.is_remote(cwd):
            raise base.SCCError(f"Not a remote folder: {cwd}")
        site, path = base.split_remote(cwd)
        argv = [self.executable] + list(args)
        return self._exec(site, self._svn_script(args, path), input, on_output, check, argv, cwd)

    def abort(self):
        self._aborted_flag.set()
        abort = getattr(self.runner, "abort", None)
        if abort is not None:
            abort()

    # -- paths -------------------------------------------------------------------------

    @staticmethod
    def _groups(paths):
        """{(site, folder on the server): [names]}: each path as a name in
        its parent folder (Komodo's _splitFiles), in order."""
        groups = {}
        for path in paths:
            site, rest = base.split_remote(base.path_norm(path))
            if site is None:
                raise base.SCCError(f"Not a remote file: {path}")
            folder = posixpath.dirname(rest) or "/"
            name = posixpath.basename(rest) or "."
            groups.setdefault((site, folder), []).append(name)
        return groups

    @staticmethod
    def _by_site(paths):
        sites = {}
        for path in paths:
            site, rest = base.split_remote(base.path_norm(path))
            if site is None:
                raise base.SCCError(f"Not a remote file: {path}")
            sites.setdefault(site, []).append(rest)
        return sites

    @staticmethod
    def _common_folder(rests):
        """The folder the server paths share, and the paths relative to it."""
        folders = [posixpath.dirname(r) or "/" for r in rests]
        try:
            folder = posixpath.commonpath(folders)
        except ValueError:  # "~/x" and "/y"
            folder = "/"
        if not folder:
            folder = "/"
        relative = []
        for rest in rests:
            rel = posixpath.relpath(rest, folder) if rest != folder else "."
            relative.append(rel)
        return folder, relative

    # -- the repository --------------------------------------------------------------

    def _reachable(self, site):
        with self._cache_lock:
            failed = self._unreachable.get(site)
        return failed is None or time.monotonic() - failed > UNREACHABLE_SECONDS

    def _failed(self, site):
        with self._cache_lock:
            self._unreachable[site] = time.monotonic()

    def get_root(self, path):
        """The working copy root on the server (a URI), or None. Runs a
        shell command the first time for a folder (worker threads only:
        the UI reads the status service's cache)."""
        if not handles(path):
            return None
        key = base.path_key(path)
        with self._cache_lock:
            if key in self._roots:
                return self._roots[key]
        site, rest = base.split_remote(key)
        if not self._reachable(site):
            return None
        script = _ROOT_SCRIPT.format(path=quote_path(rest), name=self.control_dir_name)
        try:
            result = self._exec(site, script, check=False)
        except base.SCCError:
            self._failed(site)
            return None
        output = result.stdout
        start, end = output.rfind("<<root>>"), output.rfind("<<end>>")
        root = None
        if start >= 0 and end > start:
            found = output[start + len("<<root>>"):end]
            if found:
                root = base.remote_uri(site, found)
        with self._cache_lock:
            self._roots[key] = root
        return root

    @property
    def control_dir_name(self):
        return ".svn"  # the server's: SVN_ASP_DOT_NET_HACK is a local Windows setting

    def cached_root(self, path):
        with self._cache_lock:
            return self._roots.get(base.path_key(path)) if path else None

    def clear_cache(self):
        with self._cache_lock:
            self._roots.clear()
            self._unreachable.clear()

    # -- getValue ----------------------------------------------------------------------

    def get_value(self, name, data=""):
        if name == "external_diff":
            return ""  # a local diff tool can not be run on the server
        if name == "get_checkout_command_line":
            return ""
        if name == "repository_root":
            return self.cached_root(data) or ""
        return super().get_value(name, data)

    # -- commands ------------------------------------------------------------------------

    def _per_folder(self, paths, make_args, on_output=None):
        results = []
        for (site, folder), names in self._groups(paths).items():
            results.append(self._svn(make_args([target(n) for n in names]), cwd=base.remote_uri(site, folder),
                                     on_output=on_output))
        return self._combine(results)

    def add(self, paths, mode="", message=""):
        return self._per_folder(paths, lambda names: ["add", "--parents", "--"] + names)

    def remove(self, paths, force=False, recursive=False):
        return self._per_folder(paths, lambda names: ["delete"]
                                + (["--force"] if force else []) + ["--"] + names)

    def update(self, paths, options="", on_output=None):
        return self._per_folder(paths, lambda names: ["update"]
                                + base.split_options(options) + ["--"] + names, on_output)

    def revert(self, paths, options=""):
        return self._per_folder(paths, lambda names: ["revert", "--depth", "infinity"]
                                + base.split_options(options) + ["--"] + names)

    def edit(self, paths):
        """KoSVNRemote._do_edit: nothing to do for Subversion."""
        return base.Result()

    def commit(self, paths, message, options=""):
        results = []
        revision = ""
        for site, rests in self._by_site(paths).items():
            folder, relative = self._common_folder(rests)
            args = ["--non-interactive", "commit", "--file", "__MESSAGE__", "--encoding", "utf-8"] \
                + base.split_options(options) + ["--"] + [target(r) for r in relative]
            line = " ".join('"$f"' if a == "__MESSAGE__" else shlex.quote(str(a))
                            for a in [self.executable] + args)
            script = ('f=$(mktemp "${TMPDIR:-/tmp}/qtedit-svn.XXXXXX") || exit 1\n'
                      'cat > "$f"\n'
                      f'cd {quote_path(folder)} && {_LOCALE}{line}\n'
                      'rc=$?\nrm -f "$f"\nexit $rc\n')
            result = self._exec(site, script, input=message or "", argv=[self.executable] + args,
                                cwd=base.remote_uri(site, folder))
            results.append(result)
            match = re.search(r"^Committed revision (\d+)\.", result.stdout, re.MULTILINE)
            if match:
                revision = match.group(1)
        combined = self._combine(results)
        combined.revision = revision
        return combined

    def diff(self, paths, options="", external=""):
        """The diff of the paths; the "Index:" lines name the files' URIs."""
        chunks = []
        for (site, folder), names in self._groups(paths).items():
            cwd = base.remote_uri(site, folder)
            result = self._svn(["diff"] + base.split_options(options) + ["--"] + [target(n) for n in names],
                               cwd=cwd, check=False)
            if result.code != 0 and not result.stdout:
                raise base.SCCError(result.stderr.strip() or f"svn diff exited with {result.code}",
                                    result.stdout, result.stderr)

            def absolute(match, site=site, folder=folder):
                name = match.group(1)
                rest = name if name.startswith("/") else posixpath.normpath(posixpath.join(folder, name))
                return "Index: " + base.remote_uri(site, rest)
            chunks.append(self._INDEX_RE.sub(absolute, result.stdout))
        return "".join(chunks)

    def diff_relative(self, base_dir, relative_paths, options="", external=""):
        return self.diff([base.path_join(base_dir, p) for p in relative_paths] or [base_dir], options, external)

    def history(self, path, options="", limit=-1):
        (site, folder), names = next(iter(self._groups([path]).items()))
        extra = base.split_options(options)
        argv = ["log", "--xml"]
        if not any(o in ("-r", "--revision") or o.startswith(("-r", "--revision=")) for o in extra):
            argv += ["-r", "HEAD:0"]
        if limit and limit > 0:
            argv += ["--limit", str(limit)]
        result = self._svn(argv + extra + ["--", target(names[0])], cwd=base.remote_uri(site, folder), check=False)
        if result.code != 0 or (result.stderr.strip() and not result.stdout.strip()):
            raise base.SCCError(result.stderr.strip() or "No history results were found.",
                                result.stdout, result.stderr)
        uri = base.path_norm(path)
        return [base.HistoryItem(version=str(entry["revision"]), author=entry["author"], date=entry["date"],
                                 action="", message=entry["message"], path=uri)
                for entry in parse_log_xml(result.stdout)]

    def _status(self, paths, recursive, options, show_updates):
        items = []
        single = base.path_norm(paths[0]) if len(paths) == 1 else None
        for site, rests in self._by_site(paths).items():
            folder, relative = self._common_folder(rests)
            entries = self._status_entries(base.remote_uri(site, folder), relative,
                                           "infinity" if recursive else "immediates", show_updates,
                                           base.split_options(options))
            for entry in entries:
                status = svn.entry_status(entry)
                if status is None:
                    continue
                rest = entry["path"]
                if not rest.startswith("/"):
                    rest = posixpath.normpath(posixpath.join(folder, rest))
                uri = base.remote_uri(site, rest)
                if single is not None and base.path_under(uri, single) and uri != single:
                    shown = posixpath.relpath(rest, base.split_remote(single)[1])
                else:
                    shown = posixpath.relpath(rest, folder)
                items.append(base.FileStatusItem(path=uri, relative_path=shown, status=status,
                                                 is_out_of_sync=svn.entry_needs_sync(entry)))
        return items

    def status(self, paths, recursive=False, options=""):
        return self._status(paths, recursive, options, True)

    def status_count(self, paths):
        """The changed files, without asking the svn server (the toolbar
        button's counter is updated often)."""
        return sum(1 for item in self._status(paths, True, "", False)
                   if item.status not in (base.STATUS_OK, base.STATUS_UNKNOWN))

    def checkout(self, repository_url, location, options="", on_output=None):
        self._unsupported("checkout")

    def checkout_command_line(self, repository_url, location, options=""):
        return ""

    def cat(self, path, options=""):
        (site, folder), names = next(iter(self._groups([path]).items()))
        return self._svn(["cat"] + base.split_options(options) + ["--", target(names[0])],
                         cwd=base.remote_uri(site, folder)).stdout

    # -- the file status (koSvnRemoteFileChecker.updateSCCInfo) ------------------------------

    def file_status(self, directory, recursive=False, forced=False):
        """{URI: scc info} for the remote folder's versioned items (the
        folder itself included); forced asks the svn server too."""
        if not handles(directory):
            return {}
        directory = base.path_norm(directory)
        if self.get_root(directory) is None:
            return {}
        site, rest = base.split_remote(directory)
        try:
            entries = self._status_entries(directory, ["."], "infinity" if recursive else "immediates", forced,
                                           ["-v"])
        except base.SCCError as error:
            text = f"{error} {error.stderr}"
            if any(marker in text for marker in svn._NOT_A_WORKING_COPY):
                return {}
            raise
        infos = {}
        for entry in entries:
            if entry["item"] in svn._NOT_VERSIONED:
                continue
            path = entry["path"]
            full = path if path.startswith("/") else posixpath.normpath(posixpath.join(rest, path))
            infos[base.remote_uri(site, full)] = svn.entry_scc_info(entry, self.name)
        return infos


def register():
    return base.register(SvnRemoteBackend())

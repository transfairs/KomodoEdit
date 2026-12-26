"""Perforce (Komodo IDE's scc/p4/koP4.py, p4lib.py and the KoP4FileChecker
in koP4.py).

The commands run the p4 command line client with ``-d <directory>`` (as
p4lib did, so p4 finds the P4CONFIG file of the directory and works on
UNC paths) in the user environment (P4PORT, P4USER, P4CLIENT, P4CONFIG,
P4PASSWD are p4's own business). Where there is something to parse,
p4 runs with ``-ztag`` (fstat, filelog, opened, dirs, info, set), the
tagged output that stays the same between p4 versions (Komodo parsed
the text output of most commands).

Perforce has no marker directory: a directory is under Perforce when p4
is configured for it (a P4CONFIG file above it, or P4CLIENT/P4PORT set
in the environment or with "p4 set") and lies below the client root that
``p4 info`` reports. The answers are cached for a minute per directory,
so the server is not asked for every file.

Komodo bugs not copied:
- conflicts were never reported: p4 has no "conflict" action, files
  with unresolved integrations carry "unresolved"; they are conflicts
  now (STATUS_CONFLICT, sccConflict).
- updating, reverting, deleting or diffing a directory passed no file
  argument, which p4 takes as the whole client workspace (sync of
  everything); the directory's files ("dir/...") are used now.
- the commit listed every file "p4 where" mapped, not only the opened
  ones (p4 submit refuses files that are not opened), and ran in the
  common string prefix of the directories, which need not be a
  directory; it lists the opened files now and runs in the common base
  directory. The renamed change of "Change N renamed change M and
  submitted." is recognised.
- file names with Perforce wildcards (@ # % *) were escaped only for
  some commands, and "p4 add" got the escaped names (adding files with
  such names needs "add -f" with the literal names).
- the history options were looked up as substrings of the options string
  ("i" anywhere meant -i); the descriptions were cut at 31 characters
  unless "L" was among the options; HistoryItem.path was the depot path,
  not the local path asked for.
- getValue("supports_command") returned None instead of "" for commands
  it does not support.
- a diff without differences raised p4's notice as an error.
- the history and diff errors on stderr were raised even when p4 had
  printed the result too.
"""

import os
import re
import sys
import time

from qtedit.scc_backends import base
from qtedit.scc_backends.base import split_options

_WINDOWS = sys.platform.startswith("win")

# p4lib._filename_replacement_strings plus "*" ("%" first).
_ESCAPES = (("%", "%25"), ("@", "%40"), ("#", "%23"), ("*", "%2A"))

# p4 messages that mean "nothing here", not a failure.
_NOTHING_MESSAGES = ("no such file", "not in client view", "is not under client's root", "not opened on this client",
                     "not on client", "file(s) up-to-date", "no file(s) to", "not under client's root",
                     "must refer to client", "file(s) not opened")

_CACHE_SECONDS = 60.0


# -- helpers ---------------------------------------------------------------

def escape(name):
    """A local file name as a p4 file argument: the wildcard characters
    escaped (p4lib._escapeFilename)."""
    for character, replacement in _ESCAPES:
        name = name.replace(character, replacement)
    return name


def unescape(name):
    for character, replacement in reversed(_ESCAPES):
        name = name.replace(replacement, character).replace(replacement.lower(), character)
    return name


def has_wildcards(name):
    return any(c in name for c in "@#%*")


def revision_spec(path, revision):
    """path#rev (a revision given as "#3", "@1234" or "head" is kept)."""
    if not revision:
        return path
    revision = str(revision)
    if revision[0] in "#@":
        return path + revision
    return f"{path}#{revision}"


def parse_ztag(text):
    """``p4 -ztag`` output as a list of dicts. Records are separated by
    blank lines; lines that do not start with "... " continue the value
    before them (multi-line descriptions)."""
    records = []
    current = {}
    last = None
    blanks = 0
    for line in (text or "").splitlines():
        if not line.strip():
            blanks += 1
            continue
        if line.startswith("... "):
            if blanks and current:
                records.append(current)
                current = {}
            key, _, value = line[4:].partition(" ")
            current[key] = value
            last = key
        elif last is not None:
            current[last] += "\n" * (blanks + 1) + line
        blanks = 0
    if current:
        records.append(current)
    return records


def parse_filelog(text):
    """``p4 -ztag filelog`` as a list of dicts: depotFile, revs (dicts with
    rev, change, action, type, time, user, client, desc)."""
    files = []
    for record in parse_ztag(text):
        revs = {}
        for key, value in record.items():
            match = re.match(r"^(rev|change|action|type|time|user|client|desc|digest|fileSize)(\d+)$", key)
            if match:
                revs.setdefault(int(match.group(2)), {})[match.group(1)] = value
        files.append({"depotFile": record.get("depotFile", ""),
                      "revs": [revs[i] for i in sorted(revs)]})
    return files


def format_time(seconds):
    try:
        return time.strftime("%Y/%m/%d %H:%M:%S", time.localtime(int(seconds)))
    except (TypeError, ValueError, OverflowError):
        return str(seconds or "")


def make_change_form(description, depot_files):
    """p4lib.makeForm for a new change: Change, Description (always on
    lines of its own, Komodo bug 73103) and Files."""
    lines = ["Change:\tnew", "", "Description:"]
    lines += ["\t" + line for line in (description or "").splitlines() or [""]]
    lines += ["", "Files:"]
    lines += ["\t" + depot_file for depot_file in depot_files]
    return "\n".join(lines) + "\n"


def diff_options(options):
    """The p4DiffOptions value ("u", "c", "n", "s" or "") as -d<flag>;
    other options are passed on."""
    argv = []
    for option in split_options(options):
        if option in ("u", "n", "c", "s"):
            argv.append("-d" + option)
        elif option in ("-u", "-n", "-c"):
            argv.append("-d" + option[1:])
        else:
            argv.append(option)
    return argv


def fstat_status(record):
    """koP4._do_status's mapping: (STATUS_* or None, need_sync)."""
    action = record.get("action", "")
    need_sync = record.get("haveRev", "0") != record.get("headRev", "0")
    if "unresolved" in record:
        return base.STATUS_CONFLICT, need_sync
    if action in ("delete", "move/delete"):
        return base.STATUS_DELETED, need_sync
    if action in ("add", "branch", "move/add", "import"):
        return base.STATUS_ADDED, need_sync
    if action in ("edit", "integrate"):
        return base.STATUS_MODIFIED, need_sync
    return None, need_sync


def fstat_scc_info(record, name="p4"):
    """KoP4FileChecker._cacheSCCInfo for one fstat record."""
    have = str(record.get("haveRev", "0") or "0")
    head = str(record.get("headRev", "0") or "0")
    need_sync = int(have != head)
    return base.base_scc_info(
        sccType=name, sccDirType=name, sccLocalRevision=have, sccDepotRevision=head, sccNeedSync=need_sync,
        sccSync=need_sync, sccOk=int(not need_sync), sccConflict=int("unresolved" in record),
        sccStatus="out of date" if need_sync else "up to date", sccAction=record.get("action", ""),
        sccChange=record.get("change", ""))


def record_path(record):
    path = record.get("path") or record.get("clientFile", "")
    if not path or path.startswith("//"):
        return None
    return os.path.normpath(path)


def _is_nothing(text):
    lower = (text or "").lower()
    return any(message in lower for message in _NOTHING_MESSAGES)


# -- the backend -------------------------------------------------------------

class P4Backend(base.SCCBackend):
    name = "p4"
    label = "Perforce"
    executable_basename = "p4"
    is_dvcs = False
    control_name = None
    supported_commands = ("add", "commit", "diff", "edit", "history", "remove", "revert", "status", "update")
    ranking_weight = 65

    def __init__(self, prefs=None):
        super().__init__(prefs)
        self._root_cache = {}
        self._settings_cache = {}

    def clear_cache(self):
        self._root_cache.clear()
        self._settings_cache.clear()

    def _p4(self, args, cwd=None, check=True, input=None, env=None, on_output=None):
        argv = (["-d", cwd] if cwd else []) + list(args)
        return self.run(argv, cwd=cwd, input=input, env=env, check=check, on_output=on_output)

    def _diff_run(self, args, cwd, external):
        """p4lib's p4diff argument: an external tool sets P4DIFF, else
        P4DIFF is removed so p4 prints the diff."""
        if external:
            return self._p4(args, cwd=cwd, env={"P4DIFF": external}, check=False)
        return self._p4(args, cwd=cwd, env={"P4DIFF": None}, check=False)

    @staticmethod
    def _combine(results):
        return base.Result(output="".join(r.stderr + r.stdout for r in results),
                           code=max([r.code for r in results] or [0]),
                           stdout="".join(r.stdout for r in results), stderr="".join(r.stderr for r in results))

    @staticmethod
    def _specs(names):
        """File arguments for names relative to their directory; none
        means the directory's files ("...")."""
        return [escape(n) for n in names] or ["..."]

    # -- the repository -----------------------------------------------------

    def _settings(self, directory):
        """``p4 set``: the p4 settings that apply in directory (environment,
        P4ENVIRO, P4CONFIG file, registry)."""
        now = time.monotonic()
        cached = self._settings_cache.get(directory)
        if cached and now - cached[0] < _CACHE_SECONDS:
            return cached[1]
        settings = {}
        try:
            result = self._p4(["set", "-q"], cwd=directory, check=False)
            for line in result.stdout.splitlines():
                key, sep, value = line.partition("=")
                if sep:
                    settings[key.strip().upper()] = re.sub(r"\s+\((set|config|enviro).*\)$", "", value.strip())
        except base.SCCError:
            pass
        for key, value in base.user_env().items():
            if key.upper().startswith("P4") and value:
                settings.setdefault(key.upper(), value)
        self._settings_cache[directory] = (now, settings)
        return settings

    def _configured(self, directory):
        settings = self._settings(directory)
        config = settings.get("P4CONFIG")
        if config and not os.path.isabs(config) and base.parent_containing(config, directory, 64):
            return True
        return bool(settings.get("P4CLIENT") or settings.get("P4PORT"))

    def _config_dir(self, directory):
        config = self._settings(directory).get("P4CONFIG")
        if config and not os.path.isabs(config):
            return base.parent_containing(config, directory, 64)
        return None

    def get_root(self, path):
        """The client root (p4lib.workingDirectory asked "p4 info"), when
        path lies below it; None otherwise or when p4 is not configured."""
        if not path or not self.is_functional:
            return None
        directory = os.path.abspath(path)
        if not os.path.isdir(directory):
            directory = os.path.dirname(directory)
        now = time.monotonic()
        cached = self._root_cache.get(directory)
        if cached and now - cached[0] < _CACHE_SECONDS:
            return cached[1]
        root = self._query_root(directory)
        self._root_cache[directory] = (now, root)
        return root

    def _query_root(self, directory):
        if not self._configured(directory):
            return None
        try:
            result = self._p4(["-ztag", "info"], cwd=directory, check=False)
        except base.SCCError:
            return None
        records = parse_ztag(result.stdout)
        info = records[0] if records else {}
        client = info.get("clientName", "")
        root = info.get("clientRoot", "")
        if not client or client == "*unknown*" or not root:
            return None
        if root.lower() == "null":
            # A client without a root (AltRoots or full paths in the view).
            return self._config_dir(directory) or directory
        root = os.path.normpath(root)

        def norm(p):
            return os.path.normcase(os.path.realpath(p))
        try:
            inside = os.path.commonpath([norm(root), norm(directory)]) == norm(root)
        except ValueError:
            inside = False
        return root if inside else None

    # -- getValue -----------------------------------------------------------

    def get_value(self, name, data=""):
        if name == "external_diff":
            if (self.prefs.get("p4_diff_type", "komododiff") or "komododiff") != "komododiff":
                return self.prefs.get("externaldiff", "p4diff") or ""
            return ""
        if name in ("supports_checkout_url", "cmdline_arg_for_diff_revision", "get_checkout_command_line"):
            return ""
        return super().get_value(name, data)

    # -- commands -------------------------------------------------------------

    def add(self, paths, mode="", message=""):
        files = []
        for path in paths:
            path = os.path.normpath(path)
            if os.path.isdir(path):
                for directory, dirnames, filenames in os.walk(path):
                    dirnames.sort()
                    files += [os.path.join(directory, f) for f in sorted(filenames)]
            else:
                files.append(path)
        results = []
        for directory, names in base.group_by_directory(files).items():
            argv = ["add"]
            if any(has_wildcards(n) for n in names):
                argv.append("-f")
            if mode:
                argv += ["-t", mode]
            results.append(self._p4(argv + names, cwd=directory))
        return self._combine(results)

    def commit(self, paths, message, options=""):
        basedir, relpaths = base.common_base(paths)
        specs = []
        for relpath in relpaths:
            if os.path.isdir(os.path.join(basedir, relpath)):
                specs.append(os.path.join(escape(relpath), "..."))
            else:
                specs.append(escape(relpath))
        result = self._p4(["-ztag", "opened"] + (specs or ["..."]), cwd=basedir, check=False)
        depot_files = [r["depotFile"] for r in parse_ztag(result.stdout) if r.get("depotFile")]
        if not depot_files:
            raise base.SCCError(result.stderr.strip() or "None of the files is opened in Perforce.",
                                result.stdout, result.stderr)
        result = self._p4(["submit", "-i"] + split_options(options), cwd=basedir,
                          input=make_change_form(message, depot_files))
        result.output = result.stderr + result.stdout
        match = re.search(r"^Change (\d+) (?:renamed change (\d+) and )?submitted\.", result.stdout, re.MULTILINE)
        result.revision = (match.group(2) or match.group(1)) if match else ""
        return result

    def _per_directory(self, command, paths, options="", on_output=None):
        results = []
        for directory, names in base.group_by_directory(paths).items():
            results.append(self._p4([command] + split_options(options) + self._specs(names), cwd=directory,
                                    on_output=on_output))
        return self._combine(results)

    def remove(self, paths, force=False, recursive=False):
        return self._per_directory("delete", paths)

    def update(self, paths, options="", on_output=None):
        return self._per_directory("sync", paths, options, on_output)

    def revert(self, paths, options=""):
        return self._per_directory("revert", paths, options)

    def edit(self, paths):
        return self._per_directory("edit", paths)

    def diff(self, paths, options="", external=""):
        texts = []
        for directory, names in base.group_by_directory(paths).items():
            result = self._diff_run(["diff"] + diff_options(options) + self._specs(names), directory, external)
            if result.code != 0 and not result.stdout:
                raise base.SCCError(result.stderr.strip() or f"p4 diff exited with {result.code}",
                                    result.stdout, result.stderr)
            texts.append(result.stdout)
        return "" if external else "".join(texts)

    def diff_revisions(self, path1, revision1, path2, revision2, local_path, options="", external=""):
        def spec(path):
            path = path or path1
            return path if path.startswith("//") else escape(os.path.normpath(path))
        cwd = os.path.dirname(os.path.normpath(local_path or (path1 if not path1.startswith("//") else ""))) or None
        argv = ["diff2"] + diff_options(options) + [revision_spec(spec(path1), revision1),
                                                    revision_spec(spec(path2), revision2)]
        result = self._diff_run(argv, cwd, external)
        if result.code != 0 and not result.stdout:
            raise base.SCCError(result.stderr.strip() or f"p4 diff2 exited with {result.code}",
                                result.stdout, result.stderr)
        return "" if external else result.stdout

    def history(self, path, options="", limit=-1):
        path = os.path.normpath(path)
        if os.path.isdir(path):
            directory, spec = path, "..."
        else:
            directory, spec = os.path.dirname(path), escape(os.path.basename(path))
        argv = ["-ztag", "filelog", "-l"]
        for option in split_options(options):
            if option in ("-i", "i"):
                argv.append("-i")
            elif option in ("-t", "-h", "-s", "-p", "-c"):
                argv.append(option)
        if limit and limit > 0:
            argv += ["-m", str(limit)]
        result = self._p4(argv + [spec], cwd=directory, check=False)
        if result.code != 0 or (result.stderr.strip() and not result.stdout.strip()):
            raise base.SCCError(result.stderr.strip() or f"p4 filelog exited with {result.code}",
                                result.stdout, result.stderr)
        items = []
        for info in parse_filelog(result.stdout):
            if spec == "..." and info["depotFile"]:
                item_path = info["depotFile"]
            else:
                item_path = path
            for rev in info["revs"]:
                items.append(base.HistoryItem(version=rev.get("rev", ""), change=rev.get("change", ""),
                                              author=rev.get("user", ""), date=format_time(rev.get("time")),
                                              action=rev.get("action", ""),
                                              message=(rev.get("desc", "") or "").rstrip("\n"), path=item_path))
        return items

    def _fstat(self, directory, specs, opened_only=False):
        argv = ["-ztag", "fstat", "-C"] + (["-Ro"] if opened_only else []) + specs
        result = self._p4(argv, cwd=directory, check=False)
        if result.code != 0 and not result.stdout.strip() and not _is_nothing(result.stderr):
            raise base.SCCError(result.stderr.strip() or f"p4 fstat exited with {result.code}",
                                result.stdout, result.stderr)
        return [r for r in parse_ztag(result.stdout) if r.get("depotFile")]

    def status(self, paths, recursive=False, options=""):
        items = []
        for directory, names in base.group_by_directory(paths).items():
            specs = [escape(n) for n in names] or (["..."] if recursive else ["*"])
            for record in self._fstat(directory, specs, opened_only=True):
                status, need_sync = fstat_status(record)
                path = record_path(record)
                if status is None or path is None:
                    continue
                items.append(base.FileStatusItem(path=path, relative_path=os.path.relpath(path, directory),
                                                 status=status, is_out_of_sync=need_sync))
        return items

    def cat(self, path, options=""):
        path = os.path.normpath(path)
        result = self._p4(["print", "-q"] + split_options(options) + [escape(os.path.basename(path))],
                          cwd=os.path.dirname(path))
        return result.stdout

    # -- the file status (KoP4FileChecker.updateSCCInfo) -----------------------

    def file_status(self, directory, recursive=False, forced=False):
        directory = os.path.normpath(os.path.abspath(directory))
        if not os.path.isdir(directory) or self.get_root(directory) is None:
            return {}
        try:
            records = self._fstat(directory, ["..." if recursive else "*"])
        except base.SCCError as error:
            if _is_nothing(f"{error} {error.stderr}"):
                return {}
            raise
        infos = {}
        for record in records:
            path = record_path(record)
            if path is None:
                continue
            if record.get("headAction") in ("delete", "move/delete") and not record.get("haveRev") \
                    and not record.get("action"):
                continue  # deleted at head and not on the client
            infos[path] = fstat_scc_info(record, self.name)
        # fstat has no directories: the directory and its depot
        # subdirectories (Komodo added them the same way).
        dirs = [directory]
        result = self._p4(["-ztag", "dirs", "*"], cwd=directory, check=False)
        for record in parse_ztag(result.stdout):
            depot_dir = record.get("dir", "")
            if depot_dir:
                dirs.append(os.path.join(directory, unescape(depot_dir.rstrip("/").rsplit("/", 1)[-1])))
        for path in dirs:
            infos.setdefault(os.path.normpath(path), fstat_scc_info({"haveRev": "?", "headRev": "?"}, self.name))
        return infos


def register():
    return base.register(P4Backend())

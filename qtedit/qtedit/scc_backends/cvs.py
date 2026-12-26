"""CVS (Komodo IDE's scc/cvs/koCVS.py, cvslib.py and the KoCVSFileChecker
in koCVS.py).

CVS has no machine readable output: ``cvs status``, ``cvs log`` and the
update/checkout lines are parsed as text, line by line and keyed by the
field names (Komodo used one regular expression per status block that
assumed a fixed line order).

A checkout has a CVS directory (with Repository, Root and Entries) in
every directory; the root is the topmost directory of the unbroken chain
of such directories.

Komodo bugs not copied:
- the status regular expression assumed exactly five lines after the
  "File:" line; CVS 1.12's "Commit Identifier:" line shifted the sticky
  tag, date and options by one.
- a locally added file was recognised by the revision date "New File!",
  but CVS prints "New file!" (it worked only through the status text).
- a working revision of "0" (how CVS/Entries marks an added file) was
  taken for a removal.
- a file that needed a merge ("Needs Merge": changed here and in the
  repository) was not shown as modified.
- the log's state was always empty (a lazy group matched nothing), and
  the log's options were ignored.
- a diff with no changes raised an error with cvs's "Diffing ." notice.
- the checkout options were split on spaces, so a date such as
  "2006-01-01 12:00" broke them; an export without revision or date
  failed (cvs export needs one: HEAD is used then).
- the paths of files added in subdirectories were wrong in a recursive
  status; they are looked up in the subdirectories' CVS/Entries now.
- a status path that did not match the repository path raised an error
  for the whole directory; such a file falls back to its name now.
- reverting a modified file ran "cvs unedit" first and failed when the
  file was not being watched; reverting an added file ran "update -C",
  which fails for a file the repository does not have (it is unadded
  now, the file stays as an unversioned file); reverting a directory did
  nothing.
- "cvs update: X is no longer in the repository" was only recognised
  from a remote server ("cvs server:"), not from a local repository.
- cvs edit/unedit left out the global options.
"""

import os
import posixpath
import re
import tempfile

from qtedit.scc_backends import base
from qtedit.scc_backends.base import join_command_line, local_path, split_options

_SEPARATOR_RE = re.compile(r"^={20,}\s*$", re.MULTILINE)
_LOG_FILE_SEPARATOR_RE = re.compile(r"^={77}\s*$", re.MULTILINE)
_LOG_REVISION_SEPARATOR = "-" * 28
_FILE_LINE_RE = re.compile(r"^File:\s*(?P<file>.*?)\s+Status:\s*(?P<status>.*?)\s*$")
_FIELD_RE = re.compile(r"^\s+(?P<key>[A-Za-z][A-Za-z ]*?):\s*(?P<value>.*?)\s*$")
_REVISION_RE = re.compile(r"^(?P<rev>-?[\d.]+)?\s*(?P<rest>.*)$")
_UPDATE_LINE_RE = re.compile(r"^(?P<status>[UPARMC?]) (?P<file>.+)$")
_NO_LONGER_RE = re.compile(r"^cvs(?:\.exe)? \w+: (?P<file>.+?) is no longer in the repository\s*$")

NEEDS_SYNC_STATES = ("Needs Patch", "Needs Checkout", "Needs Merge")


# -- parsing ---------------------------------------------------------------

def parse_root(cvsroot):
    """cvslib._cvs_root_parser: a CVSROOT (":pserver:user@host:/path",
    ":ext:user@host:2401/path", "/local/path", ":local:C:\\cvs") as a dict
    with method, user, password, host, port, path."""
    root = {"method": "", "user": "", "password": "", "host": "", "port": "", "path": ""}
    text = (cvsroot or "").strip()
    match = re.match(r"^:(?P<method>[\w;=,]+):(?P<rest>.*)$", text)
    if match:
        root["method"] = match.group("method").split(";")[0]
        text = match.group("rest")
    if root["method"] in ("", "local", "fork") and (re.match(r"^[A-Za-z]:[\\/]", text) or text.startswith("/")):
        root["method"] = root["method"] or "local"
        root["path"] = text
        return root
    match = re.match(r"^(?:(?P<user>[^@:]*)(?::(?P<password>[^@]*))?@)?(?P<host>[^:/]*)"
                     r":?(?P<port>\d*)(?P<path>(?:[A-Za-z]:)?[\\/].*)$", text)
    if match:
        root.update({k: v or "" for k, v in match.groupdict().items()})
    else:
        root["path"] = text
    return root


def parse_status(text):
    """``cvs status`` output as a list of dicts: filename, status, rev,
    revdate, rrev, rpath (the repository file without ",v", "/"
    separated), stickytag, stickydate, stickyoptions, commitid."""
    entries = []
    for block in _SEPARATOR_RE.split(text or ""):
        entry = None
        for line in block.splitlines():
            match = _FILE_LINE_RE.match(line)
            if match:
                filename = match.group("file")
                if filename.startswith("no file "):
                    filename = filename[len("no file "):]
                entry = {"filename": filename, "status": match.group("status"), "rev": "", "revdate": "",
                         "rrev": "", "rpath": "", "stickytag": "", "stickydate": "", "stickyoptions": "",
                         "commitid": ""}
                entries.append(entry)
                continue
            if entry is None:
                continue
            match = _FIELD_RE.match(line)
            if not match:
                continue
            key, value = match.group("key").lower(), match.group("value")
            if key == "working revision":
                parts = _REVISION_RE.match(value)
                entry["rev"] = parts.group("rev") or ""
                entry["revdate"] = parts.group("rest").strip()
            elif key == "repository revision":
                parts = _REVISION_RE.match(value)
                entry["rrev"] = parts.group("rev") or ""
                rpath = parts.group("rest").strip() if entry["rrev"] else ""
                if rpath.endswith(",v"):
                    rpath = rpath[:-2]
                entry["rpath"] = rpath.replace("\\", "/")
            elif key == "sticky tag":
                entry["stickytag"] = value
            elif key == "sticky date":
                entry["stickydate"] = value
            elif key == "sticky options":
                entry["stickyoptions"] = value
            elif key == "commit identifier":
                entry["commitid"] = value
    return entries


def parse_log(text):
    """``cvs log`` output as a list of dicts: working_file, rcs_file, head,
    revisions (dicts: revision, date, author, state, lines, commitid,
    message), newest first as cvs prints them."""
    files = []
    for block in _LOG_FILE_SEPARATOR_RE.split(text or ""):
        if _LOG_REVISION_SEPARATOR not in block and "Working file:" not in block:
            continue
        chunks = re.split(r"^" + _LOG_REVISION_SEPARATOR + r"\s*$", block, flags=re.MULTILINE)
        header, revisions = chunks[0], []
        info = {"working_file": "", "rcs_file": "", "head": "", "revisions": revisions}
        for line in header.splitlines():
            for key, name in (("Working file:", "working_file"), ("RCS file:", "rcs_file"), ("head:", "head")):
                if line.startswith(key):
                    info[name] = line[len(key):].strip()
        for chunk in chunks[1:]:
            lines = chunk.strip("\n").split("\n")
            if not lines or not lines[0].startswith("revision "):
                continue
            revision = {"revision": lines[0][len("revision "):].split()[0] if lines[0].split()[1:] else "",
                        "date": "", "author": "", "state": "", "lines": "", "commitid": "", "message": ""}
            body = lines[1:]
            if body and body[0].startswith("date:"):
                for field in body[0].split(";"):
                    key, _, value = field.strip().partition(":")
                    key = key.strip().lower()
                    if key in ("date", "author", "state", "lines", "commitid"):
                        revision[key] = value.strip()
                body = body[1:]
            if body and body[0].startswith("branches:"):
                body = body[1:]
            revision["message"] = "\n".join(body).rstrip("\n")
            revisions.append(revision)
        files.append(info)
    return files


def parse_update_output(stdout, stderr=""):
    """cvslib._getCheckoutUpdateFiles: [{"status": letter, "file": name}]
    for the U/P/A/R/M/C/? lines, plus "D" for files no longer in the
    repository."""
    results = []
    for line in (stdout or "").splitlines():
        match = _UPDATE_LINE_RE.match(line)
        if match:
            results.append(match.groupdict())
    for line in (stderr or "").splitlines():
        match = _NO_LONGER_RE.match(line)
        if match:
            results.append({"status": "D", "file": match.group("file").strip("`'\"\u2018\u2019")})
    return results


def classify(entry):
    """(action, STATUS_* or None, need_sync, conflict) for a status entry:
    koCVS._do_status and KoCVSFileChecker._cacheSCCInfo's rules."""
    status = entry["status"]
    lower = status.lower()
    rev = entry["rev"]
    need_sync = status in NEEDS_SYNC_STATES
    if "conflict" in lower:
        return "conflict", base.STATUS_CONFLICT, need_sync, True
    if "removed" in lower or rev.startswith("-"):
        return "delete", base.STATUS_DELETED, need_sync, False
    if "added" in lower or entry["revdate"].lower() == "new file!" or rev == "0":
        return "add", base.STATUS_ADDED, need_sync, False
    if status in ("Locally Modified", "Needs Merge"):
        return "edit", base.STATUS_MODIFIED, need_sync, False
    return "", None, need_sync, False


def entry_scc_info(entry, name="cvs"):
    action, _status, need_sync, conflict = classify(entry)
    return base.base_scc_info(
        sccType=name, sccDirType=name, sccLocalRevision=entry["rev"], sccRevDate=entry["revdate"],
        sccDepotRevision=entry["rrev"], sccNeedSync=int(need_sync), sccSync=int(need_sync),
        sccOk=int(not need_sync), sccConflict=int(conflict), sccAction=action, sccStatus=entry["status"],
        sccChange="")


def read_first_line(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as stream:
            return stream.readline().strip()
    except OSError:
        return None


def read_entries(directory):
    """cvslib.getEntries: {name: {"type", "name", "rev", "date",
    "options"}} from directory/CVS/Entries."""
    entries = {}
    try:
        with open(os.path.join(directory, "CVS", "Entries"), encoding="utf-8", errors="replace") as stream:
            lines = stream.readlines()
    except OSError:
        return entries
    for line in lines:
        info = line.rstrip("\r\n").split("/")
        if len(info) < 5:
            continue
        entries[info[1]] = {"type": info[0] or "F", "name": info[1], "rev": info[2], "date": info[3],
                            "options": info[4]}
    return entries


def _cvs_name(name):
    """A file name cvs does not take for an option."""
    return "./" + name if name.startswith("-") else name


# -- the backend -------------------------------------------------------------

class CvsBackend(base.SCCBackend):
    name = "cvs"
    label = "CVS"
    executable_basename = "cvs"
    is_dvcs = False
    control_name = "CVS"
    supported_commands = ("add", "checkout", "commit", "diff", "history", "remove", "revert", "status",
                          "update")
    ranking_weight = 80

    def _cvs(self, args, cwd=None, check=True, on_output=None):
        return self.run(list(args), cwd=cwd, check=check, on_output=on_output)

    @staticmethod
    def _combine(results):
        return base.Result(output="".join(r.stderr + r.stdout for r in results),
                           code=max([r.code for r in results] or [0]),
                           stdout="".join(r.stdout for r in results), stderr="".join(r.stderr for r in results))

    # -- the repository -----------------------------------------------------

    @staticmethod
    def _is_cvs_dir(directory):
        return os.path.isfile(os.path.join(directory, "CVS", "Repository"))

    def get_root(self, path):
        """The topmost directory of the checkout (cvslib._getRootDirectory
        stopped at the nearest directory with CVS/Repository)."""
        if not path:
            return None
        directory = os.path.abspath(path)
        if not os.path.isdir(directory):
            directory = os.path.dirname(directory)
        nearest = None
        for _ in range(64):
            if self._is_cvs_dir(directory):
                nearest = directory
                break
            parent = os.path.dirname(directory)
            if parent == directory:
                return None
            directory = parent
        if nearest is None:
            return None
        root = nearest
        while True:
            parent = os.path.dirname(root)
            if parent == root or not self._is_cvs_dir(parent):
                return root
            root = parent

    def repository_base(self, directory):
        """cvslib._getBaseDirectory: the directory's path in the repository
        ("/cvsroot/module/sub"), or "" when unknown."""
        repository = read_first_line(os.path.join(directory, "CVS", "Repository"))
        if not repository:
            return ""
        if not (repository.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", repository)):
            root = parse_root(read_first_line(os.path.join(directory, "CVS", "Root")) or "")
            if root["path"]:
                repository = posixpath.join(root["path"].replace("\\", "/"), repository)
        return posixpath.normpath(repository.replace("\\", "/"))

    # -- getValue -----------------------------------------------------------

    def get_value(self, name, data=""):
        if name == "cmdline_arg_for_diff_revision":
            return f"-r {data}"
        if name == "get_checkout_command_line":
            import json
            try:
                values = json.loads(data) if isinstance(data, str) else dict(data or {})
            except (ValueError, TypeError):
                return ""
            return self.checkout_command_line(values.get("repositoryURL", ""), values.get("locationURL", ""),
                                              values.get("options", ""))
        return super().get_value(name, data)

    # -- status parsing with paths ---------------------------------------------

    def _added_files(self, cwd):
        """{name: [paths]} of the files added (Entries revision 0) in cwd
        and below."""
        added = {}
        for directory, dirnames, _files in os.walk(cwd):
            if "CVS" not in dirnames:
                dirnames[:] = []
                continue
            dirnames[:] = [d for d in dirnames if d != "CVS"]
            for name, entry in read_entries(directory).items():
                if entry["type"] == "F" and entry["rev"] == "0":
                    added.setdefault(name, []).append(os.path.join(directory, name))
        return added

    def resolve_paths(self, entries, cwd, recursive=False):
        """Each entry gets "path", the local path: the repository path
        relative to cwd's repository directory, else (added files) the
        name looked up in CVS/Entries, else cwd/name."""
        repo_base = self.repository_base(cwd).rstrip("/")
        module = (read_first_line(os.path.join(cwd, "CVS", "Repository")) or "").replace("\\", "/").strip("/")
        added = None
        for entry in entries:
            path = None
            rpath = entry["rpath"]
            if rpath:
                head, tail = posixpath.split(rpath)
                if posixpath.basename(head) == "Attic":
                    rpath = posixpath.join(posixpath.dirname(head), tail)
                for prefix in (repo_base, "/" + module if module else ""):
                    if not prefix:
                        continue
                    index = rpath.find(prefix + "/")
                    if index >= 0:
                        path = os.path.join(cwd, *rpath[index + len(prefix) + 1:].split("/"))
                        break
            if path is None:
                candidates = []
                if recursive and not os.path.exists(os.path.join(cwd, entry["filename"])):
                    if added is None:
                        added = self._added_files(cwd)
                    candidates = added.get(entry["filename"], [])
                path = candidates[0] if len(candidates) == 1 else os.path.join(cwd, entry["filename"])
            entry["path"] = os.path.normpath(path)
        return entries

    def _status_entries(self, cwd, names, recursive, options=()):
        result = self._cvs(["status", "-R" if recursive else "-l"] + list(options)
                           + [_cvs_name(n) for n in names], cwd=cwd, check=False)
        if result.code != 0 and not result.stdout.strip():
            raise base.SCCError(result.stderr.strip() or f"cvs status exited with {result.code}",
                                result.stdout, result.stderr)
        return self.resolve_paths(parse_status(result.stdout), cwd, recursive)

    # -- commands -------------------------------------------------------------

    def add(self, paths, mode="", message=""):
        results = []
        for directory, names in base.group_by_directory(paths, split_directories=True).items():
            argv = ["add"]
            if mode:
                argv.append("-k" + mode[2:] if mode.startswith("-k") else "-k" + mode)
            if message:
                argv += ["-m", message]
            results.append(self._cvs(argv + [_cvs_name(n) for n in names], cwd=directory))
        return self._combine(results)

    def commit(self, paths, message, options=""):
        handle, message_file = tempfile.mkstemp(suffix=".cvs")
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
                stream.write(message or "")
            results = []
            for directory, names in base.group_by_directory(paths).items():
                argv = ["commit", "-F", message_file] + split_options(options) + [_cvs_name(n) for n in names]
                results.append(self._cvs(argv, cwd=directory))
        finally:
            try:
                os.remove(message_file)
            except OSError:
                pass
        result = self._combine(results)
        revisions = re.findall(r"^new revision: ([\d.]+);", result.output, re.MULTILINE)
        result.revision = revisions[-1] if len(revisions) == 1 else ""
        return result

    def remove(self, paths, force=False, recursive=False):
        results = []
        for directory, names in base.group_by_directory(paths).items():
            argv = ["remove"] + (["-f"] if force else []) + ["-R" if recursive else "-l"]
            results.append(self._cvs(argv + [_cvs_name(n) for n in names], cwd=directory))
        return self._combine(results)

    def update(self, paths, options="", on_output=None):
        output = []
        results = []
        for directory, names in base.group_by_directory(paths).items():
            result = self._cvs(["update"] + split_options(options) + [_cvs_name(n) for n in names],
                               cwd=directory, on_output=on_output)
            results.append(result)
            # koCVS._do_update: cvs's messages, then a line per file.
            output.append(result.stderr)
            for item in parse_update_output(result.stdout, result.stderr):
                output.append(f"{item['status']} {item['file']} "
                              f"{os.path.normpath(os.path.join(directory, item['file']))}\n")
        combined = self._combine(results)
        combined.output = "".join(output)
        return combined

    def revert(self, paths, options=""):
        """koCVS._do_revert: what reverting means depends on the file's
        state (modified: a clean update, removed: added again, added:
        unadded)."""
        results = []
        status_by_dir = {}
        for path in paths:
            path = os.path.normpath(path)
            if os.path.isdir(path):
                results.append(self._cvs(["update", "-C"] + split_options(options), cwd=path))
                continue
            directory, name = os.path.dirname(path), os.path.basename(path)
            if directory not in status_by_dir:
                status_by_dir[directory] = self.file_status(directory)
            info = status_by_dir[directory].get(path)
            action = info["sccAction"] if info else ""
            if action == "delete":
                results.append(self._cvs(["add", _cvs_name(name)], cwd=directory))
            elif action == "add":
                results.append(self._unadd(directory, name))
            elif action in ("edit", "conflict") or (info and info["sccNeedSync"]):
                # A watched file is released first; an unwatched one makes
                # unedit complain, which does not matter.
                self._cvs(["unedit", "-l", _cvs_name(name)], cwd=directory, check=False)
                results.append(self._cvs(["update", "-C"] + split_options(options) + [_cvs_name(name)],
                                         cwd=directory))
        return self._combine(results)

    def _unadd(self, directory, name):
        """Undo "cvs add": cvs remove -f deletes the file, which is put back
        as an unversioned file."""
        path = os.path.join(directory, name)
        content = None
        if os.path.isfile(path):
            with open(path, "rb") as stream:
                content = stream.read()
        try:
            return self._cvs(["remove", "-f", "-l", _cvs_name(name)], cwd=directory)
        finally:
            if content is not None and not os.path.exists(path):
                with open(path, "wb") as stream:
                    stream.write(content)

    def edit(self, paths):
        results = []
        for directory, names in base.group_by_directory(paths).items():
            results.append(self._cvs(["edit", "-l"] + [_cvs_name(n) for n in names], cwd=directory))
        return self._combine(results)

    _INDEX_RE = re.compile(r"^Index: ", re.MULTILINE)

    def diff(self, paths, options="", external=""):
        basedir, relpaths = base.common_base(paths)
        return self.diff_relative(basedir, relpaths, options, external)

    def diff_relative(self, base_dir, relative_paths, options="", external=""):
        relpaths = list(relative_paths) or ["."]
        result = self._cvs(["diff"] + split_options(options) + [_cvs_name(p) for p in relpaths], cwd=base_dir,
                           check=False)
        # cvs diff exits with 1 when there are differences (or errors).
        if result.code > 1 or (result.code == 1 and not result.stdout):
            raise base.SCCError(result.stderr.strip() or f"cvs diff exited with {result.code}",
                                result.stdout, result.stderr)
        if external:
            return ""
        prefix = (os.path.abspath(base_dir) + os.sep).replace("\\", "\\\\")
        return self._INDEX_RE.sub("Index: " + prefix, result.stdout)

    def diff_revisions(self, path1, revision1, path2, revision2, local_path, options="", external=""):
        argv = split_options(options)
        for revision in (revision1, revision2):
            if revision:
                argv += ["-r", str(revision)]
        return self.diff([path1], argv, external)

    def history(self, path, options="", limit=-1):
        path = os.path.normpath(path)
        if os.path.isdir(path):
            directory, name = path, "."
        else:
            directory, name = os.path.dirname(path), os.path.basename(path)
        result = self._cvs(["log"] + split_options(options) + [_cvs_name(name)], cwd=directory, check=False)
        if result.code != 0 and not result.stdout.strip():
            raise base.SCCError(result.stderr.strip() or f"cvs log exited with {result.code}",
                                result.stdout, result.stderr)
        items = []
        for info in parse_log(result.stdout):
            item_path = path if name != "." else os.path.join(directory, info["working_file"] or "")
            for revision in info["revisions"]:
                items.append(base.HistoryItem(version=revision["revision"], author=revision["author"],
                                              date=revision["date"], action=revision["state"],
                                              message=revision["message"], path=os.path.normpath(item_path)))
                if limit and 0 < limit <= len(items):
                    return items
        return items

    def status(self, paths, recursive=False, options=""):
        items = []
        for directory, names in base.group_by_directory(paths).items():
            entries = self._status_entries(directory, names or ["."], recursive, split_options(options))
            for entry in entries:
                _action, status, need_sync, _conflict = classify(entry)
                if status is None:
                    continue
                items.append(base.FileStatusItem(path=entry["path"],
                                                 relative_path=os.path.relpath(entry["path"], directory),
                                                 status=status, is_out_of_sync=need_sync))
        return items

    @staticmethod
    def parse_checkout_options(options):
        """koCVS._processCheckoutArgumentsFromOptions: (modules, revision,
        date, export) out of the cvs_checkout binding's options
        ("--module m -r rev -D date --export")."""
        modules, rev, date, export = [], None, None, False
        argv = split_options(options)
        i = 0
        while i < len(argv):
            arg = argv[i]
            value = argv[i + 1] if i + 1 < len(argv) else None
            if arg == "--export":
                export = True
            elif arg.startswith("--module="):
                modules.append(arg.split("=", 1)[1])
            elif arg in ("--module", "-r", "-D") and value is not None:
                if arg == "--module":
                    modules.append(value[2:].strip() if value.startswith("-d") else value)
                elif arg == "-r":
                    rev = value
                else:
                    date = value
                i += 1
            elif arg.startswith("-r") and len(arg) > 2:
                rev = arg[2:]
            elif arg.startswith("-D") and len(arg) > 2:
                date = arg[2:]
            i += 1
        return modules, rev, date, export

    def _checkout_argv(self, cvsroot, location, options):
        modules, rev, date, export = self.parse_checkout_options(options)
        if not modules:
            raise base.SCCError("You must specify the module you wish to checkout.")
        argv = ["-d", cvsroot.strip(), "export" if export else "checkout"]
        if rev:
            argv += ["-r", rev]
        if date:
            argv += ["-D", date]
        if export and not rev and not date:
            argv += ["-r", "HEAD"]
        leaf = os.path.basename(os.path.normpath(location))
        return argv + ["-d", leaf] + modules

    def checkout(self, repository_url, location, options="", on_output=None):
        location = os.path.abspath(local_path(location))
        parent = os.path.dirname(location)
        os.makedirs(parent, exist_ok=True)
        return self._cvs(self._checkout_argv(repository_url, location, options), cwd=parent, on_output=on_output)

    def checkout_command_line(self, repository_url, location, options=""):
        try:
            argv = self._checkout_argv(repository_url, local_path(location), options)
        except base.SCCError:
            return ""
        return join_command_line([self.executable or self.executable_basename] + argv)

    def cat(self, path, options=""):
        path = os.path.normpath(path)
        result = self._cvs(["-Q", "update", "-p"] + split_options(options) + [_cvs_name(os.path.basename(path))],
                           cwd=os.path.dirname(path))
        return result.stdout

    # -- the file status (KoCVSFileChecker.updateSCCInfo) ----------------------

    def file_status(self, directory, recursive=False, forced=False):
        directory = os.path.normpath(os.path.abspath(directory))
        if not self._is_cvs_dir(directory):
            return {}
        entries = self._status_entries(directory, [], recursive)
        infos = {}
        for entry in entries:
            if entry["status"] == "Unknown":
                continue
            infos[entry["path"]] = entry_scc_info(entry, self.name)
        return infos


def register():
    return base.register(CvsBackend())

"""Bazaar, from Komodo IDE's scc/bzr (components/koBzr.py: KoBzr and
KoBzrFileChecker; pylib/koBzrlib.py).

The commands run the bzr command line tool, or Breezy's brz (Bazaar's
successor, the same commands and output) when there is no bzr. Bazaar
has no machine readable status or log output without the xmloutput
plugin, so the parse reads ``bzr status --short`` by its fixed columns
and the ``bzr log`` long format; ``bzr ls`` uses ``--null``.

Komodo bugs not copied:

- the short status was parsed with a regular expression that wanted
  whitespace after the second column, so a change of the executable bit
  (" M*", "  *") was lost; renames ("R   old => new") were kept under
  the name "old => new" and pending merge lines ("P   author date
  message") became files. The columns are read by position now, a
  rename is its new name, pending merges are skipped.
- a renamed file showed as unmodified in the file status (the R flag
  had no action): it is an edit now, as the commit status called it.
- update ran ``bzr pull FILES``: bzr pull takes a location, not files,
  so the first selected file was taken for the branch to pull from.
- revert compared the paths of ``bzr status`` (relative to the tree
  root) with paths relative to the directory it ran in, so from a
  subdirectory it reverted the wrong set; and when every path was
  unversioned it ran ``bzr revert`` without paths, which reverts the
  whole tree. It works with tree-relative paths now and reverts nothing
  when nothing is left.
- the commit status gave the paths relative to the tree root where the
  other backends give them relative to the common base of the files.
- the history read the committer as the author, and merged revisions
  (indented in the long log format) were glued into the message of the
  revision before them; revision numbers kept their " [merge]" suffix.
- "=== renamed file 'old' => 'new'" in a diff became the index path
  "old' => 'new".
- with bzr_uses_externaldiff set, getValue("external_diff") said "1"
  while the diff ran internally and its text was thrown away: nothing
  showed. The internal diff shows now (external_diff is "" for bzr).
- the generic commands dropped the options the UI passed; the file
  status filled in ``sccRevdate`` (a typo) and used the strings "0" and
  "1" for sccOk and sccNeedSync: numbers now.
"""

import json
import os
import re
import sys
import tempfile

from qtedit.scc_backends import base

_WINDOWS = sys.platform.startswith("win")

# Komodo bugs 45677 and 68615: messages in English.
_ENV = {"LC_MESSAGES": "C", "LANGUAGE": "C"}

_SEPARATOR_RE = re.compile(r"^(?P<indent>[ \t]*)-{60}$")
_RENAME_SEP = " => "


def parse_short_status(output):
    """``bzr status --short`` output: a list of dicts with "flags" (the
    versioning column: + - R ? C X), "content" (N D K M), "executable"
    ("*" when the executable bit changed), "path" (relative to the tree
    root, "/" separated, no trailing slash), "old_path" (renames) and
    "is_dir"."""
    entries = []
    for line in output.splitlines():
        line = line.rstrip("\r")
        if len(line) < 5 or line[3] != " ":
            continue
        flags, content, executable, path = line[0], line[1], line[2], line[4:]
        if flags == "P":
            # A pending merge ("P   author date message"), not a file.
            continue
        old_path = None
        if flags == "R" and _RENAME_SEP in path:
            old_path, path = path.split(_RENAME_SEP, 1)
            old_path = old_path.rstrip("/")
        is_dir = path.endswith("/")
        path = path.rstrip("/")
        if not path:
            continue
        entries.append({"flags": flags, "content": content, "executable": executable, "path": path,
                        "old_path": old_path, "is_dir": is_dir})
    return entries


def status_letter(entry):
    """The status of a short status entry: "C" conflict, "?" unknown,
    "M" modified, "N" added, "D" deleted, "" nothing to report
    (KoBzr._do_status's order)."""
    flags, content = entry["flags"], entry["content"]
    if flags == "C":
        return "C"
    if flags == "?":
        return "?"
    if content in ("M", "K") or flags == "R":
        return "M"
    if content == "N" or flags == "+":
        return "N"
    if content == "D" or flags == "-":
        return "D"
    if entry.get("executable") == "*":
        return "M"
    return ""


_STATUS_FOR_LETTER = {
    "C": base.STATUS_CONFLICT, "?": base.STATUS_UNKNOWN, "M": base.STATUS_MODIFIED, "N": base.STATUS_ADDED,
    "D": base.STATUS_DELETED, "H": base.STATUS_OK,
}


def scc_info_for_letter(letter, name="bzr"):
    """KoBzrFileChecker._cacheSCCInfo: koIFileEx.scc for a status letter
    (H: versioned and unmodified)."""
    info = base.base_scc_info(
        sccType=name, sccDirType=name, sccLocalRevision="?", sccRevDate="?", sccDepotRevision="?",
        sccNeedSync=0, sccSync=0, sccOk=1, sccConflict=0, sccAction="", sccStatus="ok", sccChange="")
    if letter == "?":
        # Not versioned.
        info["sccType"] = ""
        info["sccOk"] = 0
        info["sccStatus"] = ""
    elif letter == "M":
        info["sccAction"] = "edit"
    elif letter == "N":
        info["sccAction"] = "add"
    elif letter == "D":
        info["sccAction"] = "delete"
    elif letter == "C":
        info["sccAction"] = "edit"
        info["sccConflict"] = 1
    return info


def _strip_revno(revno):
    """ "15 [merge]" -> "15" (Komodo bug 87618)."""
    return revno.split(" ", 1)[0].strip()


def _log_item(lines):
    """One revision of the long log format (its lines without the
    indentation of a merged revision)."""
    fields = {}
    message = []
    files = {}
    mode = None
    section = None
    for line in lines:
        if line[:1] not in (" ", "\t") and ":" in line:
            key, value = line.split(":", 1)
            key = key.strip()
            mode = None
            if key == "message":
                mode = "message"
                continue
            if key in ("added", "modified", "removed", "renamed", "kind changed"):
                mode, section = "files", key
                continue
            fields[key] = value.strip()
            continue
        if mode == "message":
            message.append(line[2:] if line.startswith("  ") else line.lstrip())
        elif mode == "files" and line.strip():
            files.setdefault(section, []).append(line.strip())
    if "revno" not in fields:
        return None
    return {
        "revision": _strip_revno(fields["revno"]),
        "author": fields.get("author") or fields.get("committer", ""),
        "committer": fields.get("committer", ""),
        "date": fields.get("timestamp", ""),
        "message": "\n".join(message).strip("\n"),
        "files": files,
    }


def parse_log(output):
    """``bzr log -v`` (long format) output: [HistoryItem], merged
    revisions included, newest first."""
    chunks = []
    current = None
    indent = ""
    for line in output.splitlines():
        line = line.rstrip("\r")
        match = _SEPARATOR_RE.match(line)
        if match:
            current = []
            indent = match.group("indent")
            chunks.append(current)
            continue
        if current is None:
            continue
        current.append(line[len(indent):] if line.startswith(indent) else line.lstrip())
    items = []
    for chunk in chunks:
        item = _log_item(chunk)
        if item is not None:
            # Ignore entries without a revision (Komodo bug 87618).
            items.append(base.HistoryItem(version=item["revision"], author=item["author"], date=item["date"],
                                          message=item["message"]))
    return items


def parse_info_remotes(output):
    """``bzr info``'s "Related branches:" section: {":parent": url, ...}
    (koBzrlib.Bzr.getremotes)."""
    remotes = {}
    in_section = False
    for line in output.splitlines():
        if not line.startswith(" "):
            in_section = line.strip() == "Related branches:"
            continue
        if not in_section or ": " not in line:
            continue
        key, value = line.split(": ", 1)
        if not key.endswith("branch"):
            continue
        name = key.rsplit(" ", 1)[0].strip()
        if name in ("parent", "submit", "public", "bound", "push", "this"):
            remotes[f":{name}"] = value.strip()
    return remotes


_DIFF_HEADER_RE = re.compile(
    r"^=== (?:added|modified|removed|renamed|kind changed|executable changed)"
    r"(?: \S+)*? (?:file|directory|symlink|tree-reference) '(?P<path>.*)'(?P<rest>.*)$")


def fix_diff_paths(diff, repodir):
    """KoBzr's diffUpdatePathRegex: each "=== modified file 'path'" line
    becomes "Index: <repodir>/path" (the new name for a rename)."""
    if not diff:
        return diff
    prefix = os.path.abspath(repodir) + os.sep
    lines = diff.split("\n")
    for number, line in enumerate(lines):
        if not line.startswith("=== "):
            continue
        match = _DIFF_HEADER_RE.match(line.rstrip("\r"))
        if not match:
            continue
        path = match.group("path")
        if "' => '" in path:
            path = path.split("' => '", 1)[1]
        path = path.rstrip("/")
        if os.sep != "/":
            path = path.replace("/", os.sep)
        lines[number] = "Index: " + prefix + path
    return "\n".join(lines)


def _posix(relative):
    relative = relative.replace(os.sep, "/")
    return "." if relative in ("", ".") else relative


class BzrBackend(base.SCCBackend):
    name = "bzr"
    label = "Bazaar"
    executable_basename = "bzr"
    is_dvcs = True
    control_name = ".bzr"
    supported_commands = ("add", "checkout", "commit", "diff", "history", "remove", "revert", "status",
                          "update", "push")
    ranking_weight = 35

    # -- the executable -------------------------------------------------------------

    @property
    def executable(self):
        """The bzrExecutable pref, else bzr or Breezy's brz on PATH, else
        (Windows) the official installer's registry entry."""
        executable = self.pref("Executable", "") or ""
        if not executable:
            executable = self.find_executable("bzr") or self.find_executable("brz") or _registry_bzr()
        if executable and _WINDOWS:
            last = os.path.basename(executable)
            if "." not in last and os.path.exists(executable + ".bat"):
                executable += ".bat"
        return executable or None

    # -- helpers ----------------------------------------------------------------------

    def _bzr(self, args, cwd=None, **kwargs):
        env = dict(_ENV)
        env.update(kwargs.pop("env", None) or {})
        return self.run(args, cwd=cwd, env=env, **kwargs)

    def _base(self, paths):
        basedir, relpaths = base.common_base(paths)
        return basedir, relpaths or ["."]

    def _require_root(self, path):
        root = self.get_root(path)
        if not root:
            raise base.SCCError(f"No {self.control_name!r} base repository could be found.", cwd=path)
        return os.path.normpath(root)

    def _short_status(self, root, relpaths, options=()):
        output = self._bzr(["status", "--short"] + list(options) + ["--"] + list(relpaths), cwd=root).stdout
        return parse_short_status(output)

    # -- getValue ------------------------------------------------------------------------

    def get_value(self, name, data=""):
        if name == "cmdline_arg_for_diff_revision":
            return f"-r {data}"
        if name == "external_diff":
            return ""
        if name == "get_checkout_command_line":
            try:
                values = json.loads(data or "")
            except ValueError:
                return ""
            if not isinstance(values, dict):
                return ""
            return self.checkout_command_line(values.get("repositoryURL") or "",
                                              values.get("locationURL") or "", values.get("options") or "")
        if name == "push_options":
            return self.push_options()
        if name == "supports_push_feature":
            return ""
        if name == "push_default_repo":
            return self.push_default_repo(data)
        return super().get_value(name, data)

    def checkout_command_line(self, repository_url, location, options=""):
        location = base.local_path(location)
        parts = [self.executable or self.executable_basename, "branch", options, repository_url,
                 os.path.basename(os.path.normpath(location)) if location else ""]
        return " ".join(part for part in parts if part)

    def push_options(self):
        return [["--overwrite", "bool", "options.bzr.overwrite.label"]]

    # -- the repository --------------------------------------------------------------------

    def remotes(self, path):
        path = base.local_path(path)
        directory = path if os.path.isdir(path) else os.path.dirname(path)
        return parse_info_remotes(self._bzr(["info"], cwd=directory).stdout)

    def known_remotes(self, local_path):
        """[[url, name]] as koISCCDVCS.getKnownRemotes (names such as
        ":parent" and ":push")."""
        return [[url, name] for name, url in sorted(self.remotes(local_path).items())]

    def push_default_repo(self, local_path):
        return self.remotes(self._require_root(base.local_path(local_path))).get(":push", "")

    # -- the commands -------------------------------------------------------------------------

    def add(self, paths, mode="", message=""):
        basedir, relpaths = self._base(paths)
        return self._bzr(["add", "--"] + relpaths, cwd=basedir)

    def commit(self, paths, message, options=""):
        basedir, relpaths = self._base(paths)
        handle, msgpath = tempfile.mkstemp(prefix="qtedit-bzr-", suffix=".txt")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(message or "")
            result = self._bzr(["commit"] + base.split_options(options) + ["--file", msgpath, "--"] + relpaths,
                               cwd=basedir)
        finally:
            try:
                os.unlink(msgpath)
            except OSError:
                pass
        # bzr reports on stderr, the revision last.
        result.output = result.stderr + result.stdout
        lines = result.stderr.strip().splitlines()
        match = re.match(r"Committed revision (\d+)\.", lines[-1]) if lines else None
        if match:
            result.revision = match.group(1)
        return result

    def remove(self, paths, force=False, recursive=False):
        basedir, relpaths = self._base(paths)
        return self._bzr(["remove"] + (["--force"] if force else []) + ["--"] + relpaths, cwd=basedir)

    def update(self, paths, options="", on_output=None):
        basedir, _ = self._base(paths)
        # bzr pull takes a location, not files.
        return self._bzr(["pull"] + base.split_options(options), cwd=basedir, on_output=on_output)

    def revert(self, paths, options=""):
        """koBzrlib.Bzr.revert: leaves untracked paths alone (bzr refuses
        them) and reverts added directories left without changes (bzr
        older than 2.4 kept them)."""
        paths = [os.path.normpath(base.local_path(p)) for p in paths]
        basedir, _ = base.common_base(paths)
        root = self._require_root(basedir)
        files = {_posix(os.path.relpath(p, root)) for p in paths} or {_posix(os.path.relpath(basedir, root))}
        entries = self._short_status(root, sorted(files))
        added_dirs = set()
        changes = set()
        unknown = set()
        for entry in entries:
            if entry["is_dir"]:
                if entry["flags"] == "+":
                    added_dirs.add(entry["path"])
            else:
                changes.add(entry["path"])
            if entry["flags"] == "?":
                unknown.add(entry["path"])

        def inside(path, directory):
            return directory == "." or path == directory or path.startswith(directory + "/")

        files = {f for f in files if not any(inside(f, u) for u in unknown)}
        changes = {c for c in changes if not any(inside(c, f) for f in files)}
        for directory in added_dirs:
            if not any(inside(change, directory) for change in changes):
                files.add(directory)
        if not files:
            return base.Result()
        return self._bzr(["revert"] + base.split_options(options) + ["--"] + sorted(files), cwd=root)

    def diff(self, paths, options="", external=""):
        basedir, relpaths = self._base(paths)
        return self.diff_relative(basedir, relpaths, options, external)

    def _diff(self, args, cwd):
        # 1: there are differences, 2: some could not be shown (binary).
        result = self._bzr(["diff"] + args, cwd=cwd, check=False)
        if result.code not in (0, 1, 2):
            raise base.SCCError(result.stderr.strip() or f"bzr diff exited with {result.code}",
                                result.stdout, result.stderr)
        return result.stdout

    def diff_relative(self, base_dir, relative_paths, options="", external=""):
        base_dir = base.local_path(base_dir)
        repodir = self._require_root(base_dir)
        output = self._diff(base.split_options(options) + ["--"] + (list(relative_paths) or ["."]), base_dir)
        return fix_diff_paths(output, repodir)

    def diff_revisions(self, path1, revision1, path2, revision2, local_path, options="", external=""):
        local_path = base.local_path(local_path)
        basedir, filename = os.path.dirname(local_path), os.path.basename(local_path)
        if os.path.isdir(local_path):
            basedir, filename = local_path, "."
        repodir = self._require_root(basedir)
        # "bzr log" can show revisions as "15 [merge]" (Komodo bug 87618).
        revisions = f"{_strip_revno(revision1)}..{_strip_revno(revision2)}"
        output = self._diff(base.split_options(options) + ["-r", revisions, "--", filename], basedir)
        return fix_diff_paths(output, repodir)

    def history(self, path, options="", limit=-1):
        path = base.local_path(path)
        if os.path.isdir(path):
            basedir, filename = path, "."
        else:
            basedir, filename = os.path.dirname(path), os.path.basename(path)
        args = ["log", "-v", "--long"] + base.split_options(options)
        if limit is not None and limit > 0:
            args += ["--limit", str(int(limit))]
        items = parse_log(self._bzr(args + ["--", filename], cwd=basedir).stdout)
        for item in items:
            item.path = path
        return items

    def _status_files(self, root, directories_and_files, recursive, options=()):
        """{full path: letter} of what bzr status reports for the paths
        (direct children only of directories when not recursive)."""
        relpaths = [_posix(os.path.relpath(p, root)) for p in directories_and_files]
        files = {}
        for entry in self._short_status(root, relpaths, options):
            letter = status_letter(entry)
            if not letter:
                continue
            path = entry["path"]
            if not recursive:
                keep = False
                for given, absolute in zip(relpaths, directories_and_files):
                    if not os.path.isdir(absolute):
                        keep = keep or path == given
                        continue
                    parent = path.rsplit("/", 1)[0] if "/" in path else "."
                    keep = keep or parent == given
                if not keep:
                    continue
            files[os.path.normpath(os.path.join(root, path.replace("/", os.sep)))] = letter
        return files

    def status(self, paths, recursive=False, options=""):
        paths = [os.path.normpath(base.local_path(p)) for p in paths]
        basedir, _ = base.common_base(paths)
        root = self._require_root(basedir)
        files = self._status_files(root, paths, recursive, base.split_options(options))
        return [base.FileStatusItem(path=fullpath, relative_path=os.path.relpath(fullpath, basedir),
                                    status=_STATUS_FOR_LETTER.get(letter, base.STATUS_UNKNOWN))
                for fullpath, letter in sorted(files.items())]

    def checkout(self, repository_url, location, options="", on_output=None):
        location = os.path.normpath(base.local_path(location))
        parent = os.path.dirname(location)
        cwd = parent if os.path.isdir(parent) else None
        return self._bzr(["branch"] + base.split_options(options) + ["--", repository_url, location],
                         cwd=cwd, on_output=on_output)

    def cat(self, path, options=""):
        path = base.local_path(path)
        return self._bzr(["cat"] + base.split_options(options) + ["--", os.path.basename(path)],
                         cwd=os.path.dirname(path)).stdout

    def push(self, remote, local_path, revisions=(), tags=(), options="", dry_run=False, on_output=None):
        local_path = base.local_path(local_path)
        revisions = list(revisions or [])
        if len(revisions) > 1:
            raise base.SCCError("Bazaar cannot push multiple revisions")
        if tags:
            raise base.SCCError("Bazaar cannot push single tags")
        args = ["push"] + base.split_options(options)
        if revisions:
            args += ["--revision", _strip_revno(revisions[0])]
        if remote:
            args += ["--", remote]
        if dry_run:
            command = base.join_command_line([self.executable or self.executable_basename] + args)
            return base.Result(output=command, stdout=command)
        return self._bzr(args, cwd=local_path, on_output=on_output)

    # -- the file status -----------------------------------------------------------------------

    def file_status(self, directory, recursive=False, forced=False):
        """KoBzrFileChecker.updateSCCInfo: {path: scc info}: what bzr
        status reports for the directory, then the other versioned files
        there (bzr ls --versioned) as unmodified."""
        directory = os.path.normpath(base.local_path(directory))
        if not os.path.isdir(directory):
            return {}
        root = self.get_root(directory)
        if not root:
            return {}
        root = os.path.normpath(root)
        relative = os.path.relpath(directory, root)
        if relative != "." and ".bzr" in relative.split(os.sep):
            return {}
        status = {path: scc_info_for_letter(letter, self.name)
                  for path, letter in self._status_files(root, [directory], recursive).items()}
        args = ["ls", "--versioned", "--null"] + (["--recursive"] if recursive else [])
        output = self._bzr(args, cwd=directory).stdout
        for relpath in output.replace("\n", "\0").split("\0"):
            relpath = relpath.strip().rstrip("/")
            if not relpath:
                continue
            fullpath = os.path.normpath(os.path.join(directory, relpath.replace("/", os.sep)))
            # bzr status knows more than "versioned".
            if fullpath not in status:
                status[fullpath] = scc_info_for_letter("H", self.name)
        return status


def _registry_bzr():
    """Windows: bzr.exe where the official installer put it."""
    if not _WINDOWS:
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"Software\Bazaar", 0, winreg.KEY_QUERY_VALUE) as key:
            path, kind = winreg.QueryValueEx(key, "InstallPath")
    except OSError:
        return None
    if kind != winreg.REG_SZ:
        return None
    path = os.path.join(path, "bzr.exe")
    return path if os.path.exists(path) else None


def register():
    return base.register(BzrBackend())

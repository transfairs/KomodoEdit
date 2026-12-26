"""Mercurial, from Komodo IDE's scc/hg (components/koHg.py: KoHG and
KoHgFileChecker; pylib/hglib.py).

The reading commands run with HGPLAIN=1 (no user aliases, defaults or
localised messages) and machine formats: ``hg status -0`` with
root-relative file patterns, ``hg log`` / ``hg branches`` /
``hg bookmarks`` / ``hg resolve`` with templates.

Komodo bugs not copied:

- the file status ran ``hg status . -X */**`` in the directory and took
  the printed paths as relative to it; hg prints them relative to the
  repository root in some versions and setups. The status runs in the
  root with ``rootfilesin:`` / ``path:`` patterns now, whose output is
  root-relative always.
- unresolved merge conflicts never showed (``hg status`` does not report
  them): ``hg resolve --list`` marks them now (sccConflict,
  STATUS_CONFLICT).
- the current branch was "bookmark:NAME" for an active bookmark while
  the branch list had the bare bookmark names, so the current one was
  never found in the list, and checking out "bookmark:NAME" ran
  ``hg update bookmark:NAME``. The list has "bookmark:NAME" entries
  now, and checkout_branch and push understand them. The bookmark
  support check (``hg debugcommands``) is gone: bookmarks are core
  Mercurial since 1.8.
- ``hg push`` exits with 1 when there is nothing to push; that was an
  error, it is a success now.
- revert, add and commit of a directory ran the command without paths:
  hg refuses the revert ("use --all") and adds or commits everything in
  the whole repository; they name the directory now.
- init of a directory that does not exist yet created the repository in
  its parent directory.
- with hg_uses_externaldiff set, getValue("external_diff") said "1", so
  the UI waited for an external tool, but the diff ran internally and
  its text was thrown away: nothing showed at all. The internal diff
  shows now (external_diff is "" for hg).
- the generic commands dropped the options the UI passed; the file
  status filled in ``sccRevdate`` (a typo) and used the strings "0" and
  "1" for sccOk and sccNeedSync (true in JavaScript and Python alike):
  numbers now.
"""

import json
import os
import re

from qtedit.scc_backends import base

# Komodo bugs 45677 and 68615: messages in English.
_ENV = {"LC_MESSAGES": "C", "LANGUAGE": "en_US"}
_PLAIN_ENV = dict(_ENV, HGPLAIN="1")

_BOOKMARK = "bookmark:"


def parse_status(output):
    """``hg status -0`` output: [(letter, path)]."""
    entries = []
    for field in output.split("\0"):
        if len(field) >= 3 and field[1] == " ":
            entries.append((field[0], field[2:]))
    return entries


def parse_log(output):
    """``hg log -T '{rev}\\0{author}\\0{date|isodate}\\0{desc}\\0'`` output:
    [HistoryItem]."""
    items = []
    fields = output.split("\0")
    for index in range(0, len(fields) - 3, 4):
        revision, author, date, message = fields[index:index + 4]
        revision = revision.strip()
        if revision:
            items.append(base.HistoryItem(version=revision, author=author, date=date,
                                          message=message.strip("\n")))
    return items


def parse_paths(output):
    """``hg paths``: {name: url} (sub-options such as default:pushurl
    included under their full name)."""
    paths = {}
    for line in output.splitlines():
        if " = " not in line:
            continue
        name, url = line.split(" = ", 1)
        paths[name.strip()] = url.strip()
    return paths


_STATUS_FOR_LETTER = {
    "M": base.STATUS_MODIFIED, "A": base.STATUS_ADDED, "R": base.STATUS_DELETED,
    "C": base.STATUS_OK, "!": base.STATUS_CONFLICT, "U": base.STATUS_CONFLICT,
}


def scc_info_for_letter(letter, name="hg"):
    """KoHgFileChecker._cacheSCCInfo: koIFileEx.scc for an hg status
    letter (and "U" for an unresolved merge conflict)."""
    info = base.base_scc_info(
        sccType=name, sccDirType=name, sccLocalRevision="?", sccRevDate="?", sccDepotRevision="?",
        sccNeedSync=0, sccSync=0, sccOk=1, sccConflict=0, sccAction="", sccStatus="ok", sccChange="")
    if letter == "M":
        info["sccAction"] = "edit"
    elif letter == "A":
        info["sccAction"] = "add"
    elif letter == "R":
        info["sccAction"] = "delete"
    elif letter in ("?", "I"):
        # Not in the repository, or ignored (.hgignore).
        info["sccStatus"] = ""
        info["sccOk"] = 0
        info["sccType"] = ""
    elif letter == "!":
        # Deleted, but still tracked.
        info["sccConflict"] = 1
    elif letter == "U":
        info["sccAction"] = "edit"
        info["sccConflict"] = 1
    return info


def _pattern_path(relative):
    relative = relative.replace(os.sep, "/")
    return "." if relative in ("", ".") else relative


class HgBackend(base.SCCBackend):
    name = "hg"
    label = "Mercurial"
    executable_basename = "hg"
    is_dvcs = True
    control_name = ".hg"
    supported_commands = ("add", "checkout", "commit", "diff", "history", "checkout_branch", "remove",
                          "revert", "status", "update", "push", "init")
    ranking_weight = 35

    # -- helpers --------------------------------------------------------------

    def _hg(self, args, cwd=None, plain=False, **kwargs):
        env = dict(_PLAIN_ENV if plain else _ENV)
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

    def _unresolved(self, root):
        """The root-relative paths of unresolved merge conflicts."""
        merge = os.path.join(root, ".hg", "merge")
        if not (os.path.exists(os.path.join(merge, "state")) or os.path.exists(os.path.join(merge, "state2"))):
            return set()
        result = self._hg(["resolve", "--list", "-T", "{mergestatus}\\0{path}\\0"], cwd=root, plain=True,
                          check=False)
        fields = result.stdout.split("\0")
        return {fields[i + 1] for i in range(0, len(fields) - 1, 2) if fields[i] == "U"}

    # -- getValue ------------------------------------------------------------------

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
            return "Yes" if self.supports_push_feature(data) else ""
        if name == "push_default_repo":
            return self.push_default_repo(data)
        if name == "branches":
            return self.branches(data)
        if name == "current_branch":
            return self.current_branch(data)
        return super().get_value(name, data)

    def checkout_command_line(self, repository_url, location, options=""):
        location = base.local_path(location)
        parts = [self.executable or self.executable_basename, "clone", options, repository_url,
                 os.path.basename(os.path.normpath(location)) if location else ""]
        return " ".join(part for part in parts if part)

    def push_options(self):
        return [["--force", "bool", "options.hg.force.label"]]

    def supports_push_feature(self, feature):
        return feature in ("branches", "multiple_branches")

    # -- the repository ----------------------------------------------------------

    def bookmarks(self, path):
        """[(name, active)]."""
        root = self._require_root(path)
        output = self._hg(["bookmarks", "-T", "{bookmark}\\0{active}\\0"], cwd=root, plain=True).stdout
        fields = output.split("\0")
        return [(fields[i], fields[i + 1] == "True") for i in range(0, len(fields) - 1, 2) if fields[i]]

    def branches(self, path):
        """The open named branches, then the bookmarks as "bookmark:NAME"."""
        root = self._require_root(path)
        output = self._hg(["branches", "-T", "{branch}\\0"], cwd=root, plain=True).stdout
        names = sorted({name for name in output.split("\0") if name})
        return names + sorted(_BOOKMARK + name for name, _active in self.bookmarks(root))

    def current_branch(self, path):
        """The active bookmark ("bookmark:NAME"), else the named branch."""
        root = self._require_root(path)
        for name, active in self.bookmarks(root):
            if active:
                return _BOOKMARK + name
        return self._hg(["branch"], cwd=root, plain=True).stdout.strip() or None

    def paths(self, path):
        directory = path if os.path.isdir(path) else os.path.dirname(path)
        return parse_paths(self._hg(["paths"], cwd=directory, plain=True).stdout)

    def known_remotes(self, local_path):
        """[[url, name]] as koISCCDVCS.getKnownRemotes."""
        return [[url, name] for name, url in sorted(self.paths(local_path).items()) if ":" not in name]

    def push_default_repo(self, local_path):
        remotes = self.paths(self._require_root(local_path))
        for name in ("default-push", "default:pushurl", "default"):
            if name in remotes:
                return remotes[name]
        return "default"

    def local_branches_and_tags(self, local_path):
        # Mercurial cannot push single tags.
        return self.branches(local_path), []

    # -- the commands ----------------------------------------------------------------

    def add(self, paths, mode="", message=""):
        basedir, relpaths = self._base(paths)
        return self._hg(["add", "--"] + relpaths, cwd=basedir)

    def init_repo(self, path, options="", on_output=None):
        path = base.local_path(path)
        os.makedirs(path, exist_ok=True)
        return self._hg(["init"] + base.split_options(options), cwd=path, on_output=on_output)

    def commit(self, paths, message, options=""):
        basedir, relpaths = self._base(paths)
        result = self._hg(["commit", "-v"] + base.split_options(options) + ["-l", "-", "--"] + relpaths,
                          cwd=basedir, input=message or "")
        lines = result.stdout.strip().splitlines()
        match = re.match(r"committed changeset \d+:([0-9a-f]{12,40})", lines[-1]) if lines else None
        if match:
            result.revision = match.group(1)
        return result

    def remove(self, paths, force=False, recursive=False):
        basedir, relpaths = self._base(paths)
        return self._hg(["remove"] + (["-f"] if force else []) + ["--"] + relpaths, cwd=basedir)

    def update(self, paths, options="", on_output=None):
        basedir, _ = self._base(paths)
        # hg update takes no list of files (Komodo bug 90477): pull and update.
        return self._hg(["pull", "-u"] + base.split_options(options), cwd=basedir, on_output=on_output)

    def revert(self, paths, options=""):
        basedir, relpaths = self._base(paths)
        return self._hg(["revert"] + base.split_options(options) + ["--"] + relpaths, cwd=basedir)

    def diff(self, paths, options="", external=""):
        basedir, relpaths = self._base(paths)
        return self.diff_relative(basedir, relpaths, options, external)

    def diff_relative(self, base_dir, relative_paths, options="", external=""):
        base_dir = base.local_path(base_dir)
        repodir = self._require_root(base_dir)
        result = self._hg(["diff"] + base.split_options(options) + ["--"] + (list(relative_paths) or ["."]),
                          cwd=base_dir)
        return fix_diff_paths(result.stdout, repodir)

    def diff_revisions(self, path1, revision1, path2, revision2, local_path, options="", external=""):
        local_path = base.local_path(local_path)
        basedir, filename = os.path.dirname(local_path), os.path.basename(local_path)
        if os.path.isdir(local_path):
            basedir, filename = local_path, "."
        repodir = self._require_root(basedir)
        revisions = []
        for revision in (revision1, revision2):
            if revision:
                revisions += ["-r", revision]
        result = self._hg(["diff"] + base.split_options(options) + revisions + ["--", filename], cwd=basedir)
        return fix_diff_paths(result.stdout, repodir)

    def history(self, path, options="", limit=-1):
        path = base.local_path(path)
        if os.path.isdir(path):
            basedir, filename = path, "."
        else:
            basedir, filename = os.path.dirname(path), os.path.basename(path)
        args = ["log", "-T", "{rev}\\0{author}\\0{date|isodate}\\0{desc}\\0"] + base.split_options(options)
        if limit is not None and limit > 0:
            args += ["--limit", str(int(limit))]
        items = parse_log(self._hg(args + ["--", filename], cwd=basedir, plain=True).stdout)
        for item in items:
            item.path = path
        return items

    def _status_entries(self, root, patterns, args=()):
        """{full path: letter} for root-relative hg patterns."""
        output = self._hg(["status", "-0"] + list(args) + ["--"] + patterns, cwd=root, plain=True).stdout
        files = {}
        for letter, relpath in parse_status(output):
            files[os.path.normpath(os.path.join(root, relpath))] = letter
        unresolved = self._unresolved(root)
        for relpath in unresolved:
            fullpath = os.path.normpath(os.path.join(root, relpath))
            if fullpath in files:
                files[fullpath] = "U"
        return files

    def _patterns(self, root, paths, recursive):
        patterns = []
        for path in paths:
            relative = _pattern_path(os.path.relpath(path, root))
            if os.path.isdir(path) and not recursive:
                patterns.append("rootfilesin:" + relative)
            else:
                patterns.append("path:" + relative)
        return patterns

    def status(self, paths, recursive=False, options=""):
        """The modified, added, removed and deleted (missing) files."""
        paths = [os.path.normpath(base.local_path(p)) for p in paths]
        basedir, _ = base.common_base(paths)
        root = self._require_root(basedir)
        files = self._status_entries(root, self._patterns(root, paths, recursive),
                                     ["-m", "-a", "-r", "-d"] + base.split_options(options))
        items = []
        for fullpath, letter in sorted(files.items()):
            items.append(base.FileStatusItem(path=fullpath, relative_path=os.path.relpath(fullpath, basedir),
                                             status=_STATUS_FOR_LETTER.get(letter, base.STATUS_UNKNOWN)))
        return items

    def checkout(self, repository_url, location, options="", on_output=None):
        location = os.path.normpath(base.local_path(location))
        parent = os.path.dirname(location)
        cwd = parent if os.path.isdir(parent) else None
        return self._hg(["clone"] + base.split_options(options) + ["--", repository_url, location],
                        cwd=cwd, on_output=on_output)

    def checkout_branch(self, path, branch):
        root = self._require_root(path)
        if branch.startswith(_BOOKMARK):
            branch = branch[len(_BOOKMARK):]
        return self._hg(["update", "-r", branch], cwd=root)

    def cat(self, path, options=""):
        path = base.local_path(path)
        return self._hg(["cat"] + base.split_options(options) + ["--", os.path.basename(path)],
                        cwd=os.path.dirname(path)).stdout

    def push(self, remote, local_path, revisions=(), tags=(), options="", dry_run=False, on_output=None):
        local_path = base.local_path(local_path)
        if tags:
            raise base.SCCError("Mercurial cannot push single tags")
        args = ["push"] + base.split_options(options)
        for revision in revisions or []:
            if revision.startswith(_BOOKMARK):
                args += ["--bookmark", revision[len(_BOOKMARK):]]
            else:
                args += ["--rev", revision]
        if remote:
            args += ["--", remote]
        if dry_run:
            command = base.join_command_line([self.executable or self.executable_basename] + args)
            return base.Result(output=command, stdout=command)
        # 1: nothing to push.
        result = self._hg(args, cwd=local_path, on_output=on_output, check=False)
        if result.code not in (0, 1):
            raise base.SCCError(result.stderr.strip() or result.stdout.strip()
                                or f"hg exited with {result.code}", result.stdout, result.stderr)
        return result

    # -- the file status ---------------------------------------------------------------

    def file_status(self, directory, recursive=False, forced=False):
        """KoHgFileChecker.updateSCCInfo: {path: scc info} for the files
        hg knows in directory (hg status --all), ignored and unknown ones
        outside version control."""
        directory = os.path.normpath(base.local_path(directory))
        if not os.path.isdir(directory):
            return {}
        root = self.get_root(directory)
        if not root:
            return {}
        root = os.path.normpath(root)
        relative = os.path.relpath(directory, root)
        if relative != "." and ".hg" in relative.split(os.sep):
            return {}
        pattern = ("path:" if recursive else "rootfilesin:") + _pattern_path(relative)
        files = self._status_entries(root, [pattern], ["-A"])
        return {path: scc_info_for_letter(letter, self.name) for path, letter in files.items()}


_DIFF_GIT_RE = re.compile(r"^diff --git a/(.*) b/(.*)$")
_DIFF_REV_RE = re.compile(r"^diff(?: -r \w+)+ (.*)$")


def fix_diff_paths(diff, repodir):
    """KoHG._fixDiffPaths: each file's "diff -r REV path" (or, with --git,
    "diff --git a/path b/path") line becomes "Index: <repodir>/path"."""
    if not diff:
        return diff
    prefix = os.path.abspath(repodir) + os.sep
    lines = diff.split("\n")
    for number, line in enumerate(lines):
        if not line.startswith("diff "):
            continue
        stripped = line.rstrip("\r")
        match = _DIFF_GIT_RE.match(stripped) or _DIFF_REV_RE.match(stripped)
        if match:
            path = match.group(match.lastindex)
            if os.sep != "/":
                path = path.replace("/", os.sep)
            lines[number] = "Index: " + prefix + path
    return "\n".join(lines)


def register():
    return base.register(HgBackend())

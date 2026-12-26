"""Git, from Komodo IDE's scc/git (components/koGit.py: KoGIT and
KoGITFileChecker; pylib/gitlib.py).

The commands run the git command line tool. Komodo parsed its human
output in places; here every parse uses a machine format: ``git status
--porcelain=v1 -z``, ``git log -z`` with NUL separated fields,
``git for-each-ref`` and ``git symbolic-ref``.

Komodo bugs not copied:

- ``git diff`` put the user's diff options after ``--``, so git took
  them for paths; the options now come before ``--``.
- ``diffRevisions`` ran ``git diff -- rev1 rev2 file``: the revisions
  were taken for paths and the diff came out empty. Now
  ``git diff rev1 rev2 -- file``.
- the diff compared the work tree with the index, so staged changes
  never showed ("Files are in sync" right after Stage). The diff is
  against HEAD now (against the index in a repository without commits).
- ``git difftool`` was started without ``--no-prompt`` and waited for an
  answer on a stdin nobody could write to.
- the status parse took the second NUL field of a rename (its old name)
  for an entry of its own, and knew neither renames, copies, type
  changes nor merge conflicts: renames and copies are added files now,
  type changes edits and unmerged paths conflicts (sccConflict,
  STATUS_CONFLICT).
- ignored files in a directory were reported as unmodified files under
  git control (the status ran without ``--ignored``); they are left out
  of version control now, as untracked files are.
- revert left a file that was staged and then modified again ("MM")
  modified, since ``"MM" in "MD"`` is false; it also read the
  non ``-z`` porcelain, which quotes unusual file names.
- ``getcurrentbranch`` parsed ``git branch`` and answered
  "(HEAD detached at ...)" for a detached HEAD; the default remote
  used ``git describe``, which fails in a repository without commits.
  Both use ``git symbolic-ref`` now; the default remote also honours
  ``branch.<name>.pushRemote`` and ``remote.pushDefault``.
- add, unstage and revert of a directory ran ``git add`` / ``git
  reset`` without paths (git refuses the add; the reset reset the whole
  index); they name the directory now. remove ignored its force and
  recursive arguments.
- the generic commands dropped the options the UI passed (pull, update,
  commit); they are passed on now.
- init of a directory that does not exist yet created the repository in
  its parent directory.
- the file status filled in ``sccRevdate`` (a typo for sccRevDate, not
  a koIFileEx.scc key) and used the strings "0" and "1" for sccOk and
  sccNeedSync (and "0" is true in JavaScript and Python): numbers now.
- supports_command lacked add, remove, update and unstage, which the
  backend implements (and Komodo's own test_git expected add, remove
  and update).
"""

import json
import os
import re
import sys

from qtedit.scc_backends import base

_WINDOWS = sys.platform.startswith("win")

# Komodo bugs 45677 and 68615: messages in English.
_ENV = {"LC_MESSAGES": "C", "LANGUAGE": "en_US"}
# Reading commands must not take the index lock from the user's git.
_READ_ENV = dict(_ENV, GIT_OPTIONAL_LOCKS="0")
# Plain diff headers ("a/" and "b/", no quoting of non-ASCII names).
_DIFF_CONFIG = ["-c", "core.quotepath=false", "-c", "diff.noprefix=false",
                "-c", "diff.mnemonicprefix=false"]


def _git_unquote(text):
    """A file name as git's diff headers write it: plain, or in double
    quotes with C escapes."""
    if not (len(text) >= 2 and text.startswith('"') and text.endswith('"')):
        return text
    body = text[1:-1]
    out = bytearray()
    index = 0
    escapes = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}
    while index < len(body):
        char = body[index]
        if char == "\\" and index + 1 < len(body):
            nxt = body[index + 1]
            if nxt in escapes:
                out.append(escapes[nxt])
                index += 2
                continue
            if re.match(r"[0-7]{3}", body[index + 1:index + 4]):
                out.append(int(body[index + 1:index + 4], 8))
                index += 4
                continue
        out.extend(char.encode("utf-8"))
        index += 1
    return out.decode("utf-8", "replace")


def _diff_git_header_path(rest):
    """The (new) file name of a "diff --git a/X b/Y" line (rest is what
    follows "diff --git ")."""
    if rest.startswith('"') or rest.endswith('"'):
        match = re.match(r'^("(?:[^"\\]|\\.)*"|\S+) ("(?:[^"\\]|\\.)*"|\S+)$', rest)
        if match:
            new = _git_unquote(match.group(2))
            return new[2:] if new[:2] in ("b/", "a/") else new
    # "a/X b/X": the same name twice (anything but a rename or copy).
    if rest.startswith("a/") and len(rest) > 5 and (len(rest) - 5) % 2 == 0:
        size = (len(rest) - 5) // 2
        first, second = rest[2:2 + size], rest[-size:]
        if first == second and rest[2 + size:2 + size + 3] == " b/":
            return second
    match = re.match(r"^a/(.*) b/(.*)$", rest)
    if match:
        return match.group(2)
    return None


def fix_diff_paths(diff, repodir):
    """Komodo's diffUpdatePathRegex: each "diff --git a/X b/X" line
    becomes "Index: <repodir>/X", so the diff viewer's "Reveal in Editor"
    finds the file."""
    if not diff:
        return diff
    prefix = os.path.abspath(repodir) + os.sep
    lines = diff.split("\n")
    for number, line in enumerate(lines):
        if line.startswith("diff --git "):
            path = _diff_git_header_path(line[len("diff --git "):].rstrip("\r"))
            if path is not None:
                if _WINDOWS:
                    path = path.replace("/", "\\")
                lines[number] = "Index: " + prefix + path
    return "\n".join(lines)


def parse_porcelain(output):
    """``git status --porcelain=v1 -z`` output: a list of
    (xy, path, original_path) with paths relative to the repository root
    (original_path for renames and copies, else None)."""
    entries = []
    fields = output.split("\0")
    index = 0
    while index < len(fields):
        field = fields[index]
        index += 1
        if len(field) < 4 or field[2] != " ":
            continue
        xy, path = field[:2], field[3:]
        original = None
        if xy[0] in "RC" or xy[1] in "RC":
            # The old name follows in a field of its own.
            if index < len(fields):
                original = fields[index]
                index += 1
        entries.append((xy, path, original))
    return entries


_UNMERGED = {"DD", "AU", "UD", "UA", "DU", "AA", "UU"}


def status_letter(xy):
    """Komodo's gitlib status letter for a porcelain XY: "A" added,
    "D" deleted, "C" changed, "U" unmerged (conflict), "?" untracked or
    ignored, "" nothing to report."""
    x, y = xy[0], xy[1]
    if xy in _UNMERGED or "U" in xy:
        return "U"
    if xy in ("??", "!!"):
        return "?"
    if x in "AC" or x == "R":
        return "A"
    if x == "D" or y == "D":
        return "D"
    if x in "MT" or y in "MT" or y in "RC":
        return "C"
    return ""


_STATUS_FOR_LETTER = {
    "C": base.STATUS_MODIFIED, "A": base.STATUS_ADDED, "D": base.STATUS_DELETED,
    "H": base.STATUS_OK, "U": base.STATUS_CONFLICT, "?": base.STATUS_UNKNOWN,
}


def scc_info_for_letter(letter, name="git"):
    """KoGITFileChecker._cacheSCCInfo: koIFileEx.scc for a status letter
    (H: under git control and unmodified)."""
    info = base.base_scc_info(
        sccType=name, sccDirType=name, sccLocalRevision="?", sccRevDate="?", sccDepotRevision="?",
        sccNeedSync=0, sccSync=0, sccOk=1, sccConflict=0, sccAction="", sccStatus="ok", sccChange="")
    if letter == "C":
        info["sccAction"] = "edit"
    elif letter == "A":
        info["sccAction"] = "add"
    elif letter == "D":
        info["sccAction"] = "delete"
    elif letter == "U":
        info["sccAction"] = "edit"
        info["sccConflict"] = 1
    elif letter == "?":
        info["sccStatus"] = ""
        info["sccType"] = ""
        info["sccOk"] = 0
    return info


def parse_log(output):
    """``git log -z --format=%H%x00%an <%ae>%x00%ad%x00%B`` output:
    [HistoryItem]."""
    items = []
    fields = output.split("\0")
    for index in range(0, len(fields) - 3, 4):
        revision, author, date, message = fields[index:index + 4]
        revision = revision.strip()
        if not revision:
            continue
        items.append(base.HistoryItem(version=revision, author=author, date=date,
                                      message=message.strip("\n")))
    return items


def parse_remotes(output):
    """``git remote -v``: {name: push url}."""
    remotes = {}
    for line in output.splitlines():
        if not line.endswith(" (push)"):
            continue
        parts = line[:-len(" (push)")].split(None, 1)
        if len(parts) == 2:
            remotes[parts[0]] = parts[1].strip()
    return remotes


class GitBackend(base.SCCBackend):
    name = "git"
    label = "Git"
    executable_basename = "git"
    is_dvcs = True
    control_name = ".git"
    supported_commands = ("add", "commit", "diff", "history", "stage", "unstage", "checkout",
                          "checkout_branch", "remove", "revert", "status", "update", "push",
                          "pull", "pullRebase", "clone", "init")
    ranking_weight = 35

    # -- helpers ------------------------------------------------------------

    def _git(self, args, cwd=None, read=False, **kwargs):
        env = dict(_READ_ENV if read else _ENV)
        env.update(kwargs.pop("env", None) or {})
        return self.run(args, cwd=cwd, env=env, **kwargs)

    def _base(self, paths):
        """(directory, relative paths) for paths; "." for a directory."""
        basedir, relpaths = base.common_base(paths)
        return basedir, relpaths or ["."]

    def _require_root(self, path):
        root = self.get_root(path)
        if not root:
            raise base.SCCError(f"No {self.control_name!r} base repository could be found.", cwd=path)
        return root

    def _has_head(self, cwd):
        result = self._git(["rev-parse", "--verify", "-q", "HEAD"], cwd=cwd, read=True, check=False)
        return result.code == 0

    # -- getValue ---------------------------------------------------------------

    def get_value(self, name, data=""):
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
        if name == "tags":
            return self.tags(data)
        return super().get_value(name, data)

    def checkout_command_line(self, repository_url, location, options=""):
        location = base.local_path(location)
        parts = [self.executable or self.executable_basename, "clone", options, repository_url,
                 os.path.basename(os.path.normpath(location)) if location else ""]
        return " ".join(part for part in parts if part)

    def push_options(self):
        return [["--force", "bool", "options.git.force.label"],
                ["--no-thin", "bool", "options.git.no-thin.label"]]

    def supports_push_feature(self, feature):
        return feature in ("branches", "multiple_branches", "tags", "multiple_tags")

    # -- the repository -------------------------------------------------------------

    def branches(self, path):
        root = self._require_root(path)
        output = self._git(["for-each-ref", "--format=%(refname)", "refs/heads/"], cwd=root, read=True).stdout
        names = set()
        for line in output.splitlines():
            line = line.strip()
            if line.startswith("refs/heads/"):
                line = line[len("refs/heads/"):]
            if line:
                names.add(line)
        return sorted(names)

    def current_branch(self, path):
        root = self._require_root(path)
        result = self._git(["symbolic-ref", "-q", "--short", "HEAD"], cwd=root, read=True, check=False)
        if result.code != 0:
            return None
        return result.stdout.strip() or None

    def tags(self, path):
        root = self._require_root(path)
        output = self._git(["for-each-ref", "--format=%(refname)", "refs/tags/"], cwd=root, read=True).stdout
        return sorted({line[len("refs/tags/"):] for line in output.splitlines() if line.startswith("refs/tags/")})

    def remotes(self, path):
        """{name: push url} (getremotes)."""
        directory = path if os.path.isdir(path) else os.path.dirname(path)
        return parse_remotes(self._git(["remote", "-v"], cwd=directory, read=True).stdout)

    def known_remotes(self, local_path):
        """[[url, name]] as koISCCDVCS.getKnownRemotes."""
        return [[url, name] for name, url in sorted(self.remotes(local_path).items())]

    def _config(self, cwd, key):
        result = self._git(["config", "--get", key], cwd=cwd, read=True, check=False)
        return result.stdout.strip() if result.code == 0 else ""

    def push_default_repo(self, local_path):
        root = self._require_root(local_path)
        branch = self.current_branch(root)
        remote = ""
        if branch:
            remote = self._config(root, f"branch.{branch}.pushRemote")
        remote = remote or self._config(root, "remote.pushDefault")
        if branch and not remote:
            remote = self._config(root, f"branch.{branch}.remote")
        remote = remote or "origin"
        return self.remotes(root).get(remote, remote)

    def local_branches_and_tags(self, local_path):
        return self.branches(local_path), self.tags(local_path)

    # -- the commands ----------------------------------------------------------------

    def add(self, paths, mode="", message=""):
        basedir, relpaths = self._base(paths)
        return self._git(["add", "--"] + relpaths, cwd=basedir)

    def stage(self, paths):
        return self.add(paths)

    def unstage(self, paths):
        basedir, relpaths = self._base(paths)
        if not self._has_head(basedir):
            return self._git(["rm", "--cached", "-r", "-q", "--"] + relpaths, cwd=basedir)
        return self._git(["reset", "-q", "--"] + relpaths, cwd=basedir)

    def init_repo(self, path, options="", on_output=None):
        path = base.local_path(path)
        os.makedirs(path, exist_ok=True)
        return self._git(["init"] + base.split_options(options), cwd=path, on_output=on_output)

    def commit(self, paths, message, options=""):
        basedir, relpaths = base.common_base(paths)
        args = ["commit"] + base.split_options(options) + ["-F", "-"]
        if relpaths:
            args += ["--"] + relpaths
        result = self._git(args, cwd=basedir, input=message or "")
        first = result.stdout.splitlines()[0] if result.stdout.strip() else ""
        # "[master (root-commit) 1a2b3c4] message"
        if first.startswith("[") and "]" in first:
            parts = first[1:].split("]", 1)[0].rsplit(None, 1)
            if len(parts) == 2:
                result.revision = parts[1]
        return result

    def remove(self, paths, force=False, recursive=False):
        basedir, relpaths = base.common_base(paths)
        if not relpaths:
            basedir, relpaths = os.path.dirname(basedir), [os.path.basename(basedir)]
        args = ["rm"]
        if force:
            args.append("-f")
        if recursive or any(os.path.isdir(os.path.join(basedir, p)) for p in relpaths):
            args.append("-r")
        return self._git(args + ["--"] + relpaths, cwd=basedir)

    def update(self, paths, options="", on_output=None):
        return self.pull(paths, options, on_output)

    def pull(self, paths, options="", on_output=None):
        basedir, _ = self._base(paths)
        # Files make no sense for git pull.
        return self._git(["pull"] + base.split_options(options), cwd=basedir, on_output=on_output)

    def pull_rebase(self, paths, options="", on_output=None):
        basedir, _ = self._base(paths)
        return self._git(["pull", "--rebase"] + base.split_options(options), cwd=basedir, on_output=on_output)

    def revert(self, paths, options=""):
        """Unstage what is staged and check out what is modified or
        deleted; added files stay in the work tree, untracked."""
        basedir, relpaths = self._base(paths)
        root = self._require_root(basedir)
        output = self._git(["status", "--porcelain=v1", "-z", "--untracked-files=normal", "--"] + relpaths,
                           cwd=basedir, read=True).stdout
        to_reset, to_checkout = set(), set()
        for xy, path, original in parse_porcelain(output):
            x, y = xy[0], xy[1]
            if xy in ("??", "!!"):
                continue
            if x in "AMDRCTU":
                to_reset.add(path)
                if original:
                    to_reset.add(original)
            if x in "RC" and original:
                if x == "R":
                    to_checkout.add(original)
            elif x != "A" and (x in "MDTU" or y in "MDT"):
                to_checkout.add(path)
        outputs = []
        if to_reset:
            if self._has_head(root):
                result = self._git(["reset", "-q", "--"] + sorted(to_reset), cwd=root)
            else:
                result = self._git(["rm", "--cached", "-q", "--"] + sorted(to_reset), cwd=root)
            outputs.append(result)
        if to_checkout:
            outputs.append(self._git(["checkout", "--"] + sorted(to_checkout), cwd=root))
        return base.Result(output="\n".join(r.output for r in outputs if r.output),
                           stdout="\n".join(r.stdout for r in outputs if r.stdout),
                           stderr="\n".join(r.stderr for r in outputs if r.stderr))

    def _diff_base_args(self, cwd, options):
        """The options, then what the work tree is compared with: HEAD, or
        the index in a repository without commits."""
        options = base.split_options(options)
        if "--cached" in options or "--staged" in options:
            return options
        if any(not option.startswith("-") for option in options):
            # A revision (the history's diff with the local copy): the
            # work tree against it, not it against HEAD.
            return options
        return options + (["HEAD"] if self._has_head(cwd) else ["--cached"])

    def diff(self, paths, options="", external=""):
        basedir, relpaths = self._base(paths)
        return self.diff_relative(basedir, relpaths, options, external)

    def diff_relative(self, base_dir, relative_paths, options="", external=""):
        base_dir = base.local_path(base_dir)
        repodir = self._require_root(base_dir)
        relpaths = list(relative_paths) or ["."]
        args = self._diff_base_args(base_dir, options)
        if external:
            self._git(["difftool", "--no-prompt"] + args + ["--"] + relpaths, cwd=base_dir)
            return ""
        result = self._git(_DIFF_CONFIG + ["diff", "--no-color", "--no-ext-diff"] + args + ["--"] + relpaths,
                           cwd=base_dir, read=True)
        return fix_diff_paths(result.stdout, repodir)

    def diff_revisions(self, path1, revision1, path2, revision2, local_path, options="", external=""):
        local_path = base.local_path(local_path)
        basedir, filename = os.path.dirname(local_path), os.path.basename(local_path)
        if os.path.isdir(local_path):
            basedir, filename = local_path, "."
        revisions = [r for r in (revision1, revision2) if r]
        if external:
            self._git(["difftool", "--no-prompt"] + base.split_options(options) + revisions + ["--", filename],
                      cwd=basedir)
            return ""
        repodir = self._require_root(basedir)
        result = self._git(_DIFF_CONFIG + ["diff", "--no-color", "--no-ext-diff"] + base.split_options(options)
                           + revisions + ["--", filename], cwd=basedir, read=True)
        return fix_diff_paths(result.stdout, repodir)

    def history(self, path, options="", limit=-1):
        path = base.local_path(path)
        if os.path.isdir(path):
            basedir, filename = path, "."
        else:
            basedir, filename = os.path.dirname(path), os.path.basename(path)
        args = ["log", "-z", "--no-color", "--no-decorate", "--no-show-signature", "--date=iso",
                "--format=%H%x00%an <%ae>%x00%ad%x00%B"] + base.split_options(options)
        if limit is not None and limit > 0:
            args.append(f"--max-count={int(limit)}")
        output = self._git(args + ["--", filename], cwd=basedir, read=True).stdout
        items = parse_log(output)
        for item in items:
            item.path = path
        return items

    def _porcelain(self, cwd, relpaths, recursive, options=""):
        args = ["status", "--porcelain=v1", "-z", "--ignored=matching",
                "--untracked-files=all" if recursive else "--untracked-files=normal"]
        args += base.split_options(options)
        return parse_porcelain(self._git(args + ["--"] + relpaths, cwd=cwd, read=True).stdout)

    def _status_files(self, root, cwd, relpaths, recursive, options=""):
        """{full path: (letter, path relative to cwd, xy)} of what git
        status reports (gitlib.GIT.status's parse)."""
        files = {}
        cwd = os.path.normpath(cwd)
        for xy, repo_relpath, _original in self._porcelain(cwd, relpaths, recursive, options):
            letter = status_letter(xy)
            if not letter:
                continue
            if _WINDOWS:
                repo_relpath = repo_relpath.replace("/", "\\")
            fullpath = os.path.normpath(os.path.join(root, repo_relpath.rstrip("/\\")))
            if not (fullpath == cwd or fullpath.startswith(cwd.rstrip(os.sep) + os.sep)):
                continue
            cwd_relpath = os.path.relpath(fullpath, cwd)
            if not recursive and os.sep in cwd_relpath:
                # This file resides in another directory.
                continue
            files[fullpath] = (letter, cwd_relpath, xy)
        return files

    def status(self, paths, recursive=False, options=""):
        """The changed files (and the untracked ones, as Komodo listed
        them for the commit dialog; ignored files are left out)."""
        basedir, relpaths = self._base(paths)
        root = self._require_root(basedir)
        items = []
        for fullpath, (letter, relpath, xy) in sorted(
                self._status_files(root, basedir, relpaths, recursive, options).items()):
            if xy == "!!":
                continue
            items.append(base.FileStatusItem(path=fullpath, relative_path=relpath,
                                             status=_STATUS_FOR_LETTER.get(letter, base.STATUS_UNKNOWN)))
        return items

    def checkout(self, repository_url, location, options="", on_output=None):
        location = os.path.normpath(base.local_path(location))
        parent = os.path.dirname(location)
        cwd = parent if os.path.isdir(parent) else None
        return self._git(["clone"] + base.split_options(options) + ["--", repository_url, location],
                         cwd=cwd, on_output=on_output)

    def checkout_branch(self, path, branch):
        root = self._require_root(path)
        return self._git(["checkout", branch, "--"], cwd=root)

    def cat(self, path, options=""):
        path = base.local_path(path)
        revision = " ".join(base.split_options(options))
        if revision.startswith("-r "):
            revision = revision[3:].strip()
        revision = revision or "HEAD"
        return self._git(["show", f"{revision}:./{os.path.basename(path)}"], cwd=os.path.dirname(path),
                         read=True).stdout

    def push(self, remote, local_path, revisions=(), tags=(), options="", dry_run=False, on_output=None):
        local_path = base.local_path(local_path)
        revisions, tags = list(revisions or []), list(tags or [])
        if not remote and (revisions or tags):
            raise base.SCCError("Cannot push specific local revisions or tags without a remote repository")
        args = ["push"] + base.split_options(options)
        refs = revisions + [f"tags/{tag}" for tag in tags]
        if remote:
            # A remote with a name is pushed to by its name, so the
            # remote-tracking branches get updated too (Komodo bug 99920).
            for name, url in self.remotes(local_path).items():
                if url == remote:
                    remote = name
                    break
            args.append(remote)
            args += refs or [self.current_branch(local_path) or "HEAD"]
        if dry_run:
            command = base.join_command_line([self.executable or self.executable_basename] + args)
            return base.Result(output=command, stdout=command)
        return self._git(args, cwd=local_path, on_output=on_output)

    # -- the file status ----------------------------------------------------------------

    def file_status(self, directory, recursive=False, forced=False):
        """KoGITFileChecker.updateSCCInfo: {path: scc info} for the files of
        directory: what git status reports, and every other file there as
        under git control and unmodified."""
        directory = os.path.normpath(base.local_path(directory))
        if not os.path.isdir(directory):
            return {}
        root = self.get_root(directory)
        if not root:
            return {}
        root = os.path.normpath(root)
        relative = os.path.relpath(directory, root)
        if relative != "." and ".git" in relative.split(os.sep):
            # Inside the control directory; git errors out there.
            return {}
        files = self._status_files(root, directory, ["."], recursive)
        if files.get(directory, ("",))[0] == "?":
            # The directory itself is untracked or ignored: so is all in it.
            return {directory: scc_info_for_letter("?", self.name)}
        if not files and directory != root:
            # No changes here: also what a directory inside an ignored one
            # looks like.
            parent, leaf = os.path.split(directory)
            result = self._git(["check-ignore", "-q", "--", leaf], cwd=parent, read=True, check=False)
            if result.code == 0:
                return {directory: scc_info_for_letter("?", self.name)}
        status = {}
        skip_dirs = set()
        for fullpath, (letter, _relpath, _xy) in files.items():
            if letter == "?" and os.path.isdir(fullpath):
                skip_dirs.add(fullpath)
            status[fullpath] = scc_info_for_letter(letter, self.name)
        if directory == root:
            status[root] = scc_info_for_letter("H", self.name)
        # Everything else is under git control and unmodified.
        if recursive:
            for current, dirnames, filenames in os.walk(directory):
                dirnames[:] = [d for d in dirnames if d != ".git" and os.path.join(current, d) not in skip_dirs
                               and not os.path.exists(os.path.join(current, d, ".git"))]
                for filename in filenames:
                    fullpath = os.path.join(current, filename)
                    if fullpath not in status:
                        status[fullpath] = scc_info_for_letter("H", self.name)
        else:
            try:
                names = os.listdir(directory)
            except OSError:
                names = []
            for filename in names:
                fullpath = os.path.join(directory, filename)
                if fullpath not in status and os.path.isfile(fullpath):
                    status[fullpath] = scc_info_for_letter("H", self.name)
        return status


def register():
    return base.register(GitBackend())

"""Subversion (Komodo IDE's scc/svn/koSVN.py, svnlib.py and the
KoSVNFileChecker in koSVN.py).

The commands run the svn command line client. Where svn has a machine
format it is used: ``svn status --xml`` for the status and the file
status, ``svn log --xml`` for the history (Komodo parsed the text
output of status, info and log).

The working copy root: Subversion 1.7 and later keep one ``.svn``
directory (with ``wc.db``) at the root of the working copy, older ones a
``.svn`` in every directory; both are recognised without running svn
(``_svn`` with SVN_ASP_DOT_NET_HACK on Windows, as Komodo did).

Komodo bugs not copied:
- getValue("get_checkout_command_line") raised UnboundLocalError for a
  repository URL without a colon; the URL cleanup ("svn co URL" pasted
  into the URL field) now applies to the checkout itself too, not only
  to the command line shown.
- the checkout options were split on single spaces (empty arguments for
  double spaces, no quoting); they are split like a shell line now.
- the file checker wrote the revision date to "sccRevdate", a key
  koIFileEx.scc does not have; it is sccRevDate now, and filled per file
  (Komodo only had the date of the directory itself).
- an unmodified file got sccStatus "" (actionNames[" "]) instead of the
  intended "ok".
- a file with only property changes showed no action in the file status
  (Places offered neither diff nor commit); it is "edit" now.
- tree conflicts were not reported as conflicts.
- reverting a directory ran "svn revert" without a target and failed; it
  reverts the directory recursively now.
- paths containing "@" were taken as peg revisions by svn.
- the status with server contact (-u) failed completely when the server
  could not be reached; it falls back to the local status now.
- adding a file in a directory not yet under version control failed;
  the parent directories are added with it now (svn add --parents).
- svn ran with prompts enabled (it could wait for a password nobody
  could type); it runs with --non-interactive.
"""

import json
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ElementTree
from datetime import datetime, timezone

from qtedit.scc_backends import base
from qtedit.scc_backends.base import join_command_line, local_path, split_options  # noqa: F401

_WINDOWS = sys.platform.startswith("win")

# svnlib.actionNames: the status letter (first column of "svn status").
ACTION_NAMES = {
    " ": "", "A": "add", "C": "conflict", "D": "delete", "G": "merged", "I": "ignored", "M": "edit",
    "R": "replaced", "X": "unversioned", "?": "", "!": "incomplete", "~": "conflict",
}

# svn status --xml's wc-status item attribute -> the status letter.
ITEM_LETTERS = {
    "normal": " ", "added": "A", "conflicted": "C", "deleted": "D", "merged": "G", "ignored": "I",
    "modified": "M", "replaced": "R", "external": "X", "unversioned": "?", "missing": "!",
    "incomplete": "!", "obstructed": "~", "none": " ",
}

# Items that are not (or no longer) in the working copy: left out of the
# file status.
_NOT_VERSIONED = {"unversioned", "ignored", "external", "none"}

_NOT_A_WORKING_COPY = ("E155007", "E155010", "is not a working copy", "not a working copy",
                       "Could not display info for all targets")


# -- helpers ---------------------------------------------------------------

def target(path):
    """A local path as an svn target: a path with "@" gets a trailing "@"
    so svn does not read the part after it as a peg revision."""
    return path + "@" if "@" in path else path


def format_date(iso_date):
    """svn's XML date (UTC, ISO 8601) as svn's own text format in local
    time: "2006-06-13 18:10:41 -0700 (Tue, 13 Jun 2006)"."""
    if not iso_date:
        return ""
    text = iso_date.strip()
    for pattern in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            moment = datetime.strptime(text, pattern).replace(tzinfo=timezone.utc)
            break
        except ValueError:
            continue
    else:
        return text
    return moment.astimezone().strftime("%Y-%m-%d %H:%M:%S %z (%a, %d %b %Y)")


_CHECKOUT_URL_RE = re.compile(r"^(svn\s+)?(co\s+|checkout\s+)?(\S*)(\s+.*)?$")


def clean_checkout_url(url):
    """KoSVN._re_checkout_data: the URL out of a pasted "svn co URL ..."."""
    match = _CHECKOUT_URL_RE.match((url or "").strip())
    return match.group(3) if match else (url or "").strip()


# -- parsing ---------------------------------------------------------------

def _xml_root(text):
    try:
        return ElementTree.fromstring(text.encode("utf-8") if isinstance(text, str) else text)
    except ElementTree.ParseError as error:
        raise base.SCCError(f"could not parse the svn output: {error}", text)


def parse_status_xml(text):
    """``svn status --xml`` as a list of dicts: path (as svn printed it),
    item, props, revision, commit_revision, commit_author, commit_date,
    tree_conflicted, copied, switched, locked (wc lock), lock_owner,
    repos_item, repos_props."""
    entries = []
    if not text.strip():
        return entries
    for entry in _xml_root(text).iter("entry"):
        wc_status = entry.find("wc-status")
        repos_status = entry.find("repos-status")
        info = {
            "path": entry.get("path", ""), "item": "none", "props": "none", "revision": "",
            "commit_revision": "", "commit_author": "", "commit_date": "", "tree_conflicted": False,
            "copied": False, "switched": False, "locked": False, "lock_owner": "",
            "repos_item": "none", "repos_props": "none",
        }
        if wc_status is not None:
            info["item"] = wc_status.get("item", "none")
            info["props"] = wc_status.get("props", "none")
            info["revision"] = wc_status.get("revision", "")
            info["tree_conflicted"] = wc_status.get("tree-conflicted") == "true"
            info["copied"] = wc_status.get("copied") == "true"
            info["switched"] = wc_status.get("switched") == "true"
            info["locked"] = wc_status.get("wc-locked") == "true"
            commit = wc_status.find("commit")
            if commit is not None:
                info["commit_revision"] = commit.get("revision", "")
                info["commit_author"] = commit.findtext("author", "") or ""
                info["commit_date"] = commit.findtext("date", "") or ""
            lock = wc_status.find("lock")
            if lock is not None:
                info["lock_owner"] = lock.findtext("owner", "") or ""
        if repos_status is not None:
            info["repos_item"] = repos_status.get("item", "none")
            info["repos_props"] = repos_status.get("props", "none")
        entries.append(info)
    return entries


def parse_log_xml(text):
    """``svn log --xml`` as a list of dicts: revision, author, date (svn's
    text format), iso_date, message."""
    history = []
    if not text.strip():
        return history
    for entry in _xml_root(text).iter("logentry"):
        iso_date = entry.findtext("date", "") or ""
        history.append({
            "revision": entry.get("revision", ""), "author": entry.findtext("author", "") or "",
            "date": format_date(iso_date), "iso_date": iso_date, "message": entry.findtext("msg", "") or "",
        })
    return history


def entry_conflicted(entry):
    return entry["item"] in ("conflicted", "obstructed") or entry["props"] == "conflicted" \
        or entry["tree_conflicted"]


def entry_status(entry):
    """koSVN._do_status's mapping: a STATUS_* constant, or None for an
    unchanged (or unversioned) item."""
    item, props = entry["item"], entry["props"]
    if entry_conflicted(entry) and item != "obstructed":
        return base.STATUS_CONFLICT
    if item == "modified":
        return base.STATUS_MODIFIED
    if item == "added":
        return base.STATUS_ADDED
    if item == "deleted":
        return base.STATUS_DELETED
    if item == "replaced":
        return base.STATUS_REPLACED
    if props == "modified":
        return base.STATUS_MODIFIED_PROPERTY
    return None


def entry_needs_sync(entry):
    return entry["repos_item"] not in ("none", "") or entry["repos_props"] not in ("none", "")


def entry_scc_info(entry, name="svn"):
    """KoSVNFileChecker._cacheSCCInfo for one status entry."""
    need_sync = int(entry_needs_sync(entry))
    action = ACTION_NAMES.get(ITEM_LETTERS.get(entry["item"], " "), "")
    if not action and entry["props"] == "modified":
        action = "edit"
    if entry_conflicted(entry):
        action = "conflict"
    return base.base_scc_info(
        sccType=name, sccDirType=name, sccLocalRevision=entry["commit_revision"] or "?",
        sccRevDate=format_date(entry["commit_date"]) or "?", sccDepotRevision=entry["revision"] or "?",
        sccNeedSync=need_sync, sccSync=need_sync, sccOk=int(not need_sync),
        sccConflict=int(action == "conflict"), sccAction=action, sccStatus=action or "ok", sccChange="")


# -- the backend -------------------------------------------------------------

class SvnBackend(base.SCCBackend):
    name = "svn"
    label = "Subversion"
    executable_basename = "svn"
    is_dvcs = False
    control_name = ".svn"
    supported_commands = ("add", "checkout", "commit", "diff", "history", "remove", "revert", "status",
                          "update")
    ranking_weight = 30

    @property
    def control_dir_name(self):
        """".svn", or "_svn" with SVN_ASP_DOT_NET_HACK on Windows
        (Subversion 1.3's _svn hack)."""
        if _WINDOWS and "SVN_ASP_DOT_NET_HACK" in base.user_env():
            return "_svn"
        return ".svn"

    def _env(self):
        """svnlib._svnrun: svn's messages in English (Komodo matches some
        of them), the file name encoding left as it is."""
        env = {"LC_MESSAGES": "C", "LANGUAGE": "C"}
        user = base.user_env()
        if user.get("LC_ALL"):
            env["LC_ALL"] = ""
            env["LC_CTYPE"] = user.get("LC_CTYPE") or user["LC_ALL"]
        return env

    def _svn(self, args, cwd=None, check=True, on_output=None):
        return self.run(["--non-interactive"] + list(args), cwd=cwd, env=self._env(), check=check,
                        on_output=on_output)

    # -- the repository -----------------------------------------------------

    def get_root(self, path):
        """The working copy root: the nearest directory with a .svn holding
        wc.db (1.7+), else the topmost of the directories with a .svn
        (one per directory before 1.7)."""
        if not path:
            return None
        name = self.control_dir_name
        path = os.path.abspath(path)
        nearest = base.parent_containing(name, path)
        if nearest is None or not os.path.isdir(os.path.join(nearest, name)):
            return None
        if os.path.exists(os.path.join(nearest, name, "wc.db")):
            return nearest
        root = nearest
        while True:
            parent = os.path.dirname(root)
            if not parent or parent == root or not os.path.isdir(os.path.join(parent, name)):
                break
            root = parent
            if os.path.exists(os.path.join(parent, name, "wc.db")):
                break
        return root

    # -- getValue -----------------------------------------------------------

    def get_value(self, name, data=""):
        if name == "cmdline_arg_for_diff_revision":
            return f"--revision {data}"
        if name == "get_checkout_command_line":
            try:
                values = json.loads(data) if isinstance(data, str) else dict(data or {})
            except (ValueError, TypeError):
                return ""
            return self.checkout_command_line(values.get("repositoryURL", ""), values.get("locationURL", ""),
                                              values.get("options", ""))
        return super().get_value(name, data)

    # -- commands -------------------------------------------------------------

    @staticmethod
    def _combine(results):
        output = "".join(r.stderr + r.stdout for r in results)
        return base.Result(output=output, code=max([r.code for r in results] or [0]),
                           stdout="".join(r.stdout for r in results), stderr="".join(r.stderr for r in results))

    def add(self, paths, mode="", message=""):
        results = []
        for directory, names in base.group_by_directory(paths, split_directories=True).items():
            results.append(self._svn(["add", "--parents", "--"] + [target(n) for n in names], cwd=directory))
        return self._combine(results)

    def commit(self, paths, message, options=""):
        basedir, relpaths = base.common_base(paths)
        relpaths = relpaths or ["."]
        handle, message_file = tempfile.mkstemp(suffix=".svn")
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
                stream.write(message or "")
            result = self._svn(["commit", "--file", message_file, "--encoding", "utf-8"]
                               + split_options(options) + ["--"] + [target(p) for p in relpaths], cwd=basedir)
        finally:
            try:
                os.remove(message_file)
            except OSError:
                pass
        result.output = result.stderr + result.stdout
        match = re.search(r"^Committed revision (\d+)\.", result.stdout, re.MULTILINE)
        # Komodo's "extra" text (" as revision N"): Result has no field for it.
        result.revision = match.group(1) if match else ""
        return result

    def remove(self, paths, force=False, recursive=False):
        results = []
        for directory, names in base.group_by_directory(paths, split_directories=True).items():
            argv = ["delete"] + (["--force"] if force else []) + ["--"] + [target(n) for n in names]
            results.append(self._svn(argv, cwd=directory))
        return self._combine(results)

    def update(self, paths, options="", on_output=None):
        results = []
        for directory, names in base.group_by_directory(paths).items():
            argv = ["update"] + split_options(options) + ["--"] + [target(n) for n in names or ["."]]
            results.append(self._svn(argv, cwd=directory, on_output=on_output))
        return self._combine(results)

    def revert(self, paths, options=""):
        results = []
        for directory, names in base.group_by_directory(paths).items():
            argv = ["revert"] + split_options(options)
            if names:
                argv += ["--"] + [target(n) for n in names]
            else:
                argv += ["--depth", "infinity", "--", "."]
            results.append(self._svn(argv, cwd=directory))
        return self._combine(results)

    _INDEX_RE = re.compile(r"^Index:\s+(.*)$", re.MULTILINE)

    def diff(self, paths, options="", external=""):
        basedir, relpaths = base.common_base(paths)
        return self.diff_relative(basedir, relpaths, options, external)

    def diff_relative(self, base_dir, relative_paths, options="", external=""):
        relpaths = list(relative_paths) or ["."]
        result = self._svn(["diff"] + split_options(options) + ["--"] + [target(p) for p in relpaths],
                           cwd=base_dir, check=False)
        if result.code != 0 and not result.stdout:
            raise base.SCCError(result.stderr.strip() or f"svn diff exited with {result.code}",
                                result.stdout, result.stderr)
        if external:
            # svn ran the diff-cmd of the user's svn config.
            return ""
        prefix = os.path.abspath(base_dir) + os.sep

        def absolute(match):
            name = match.group(1)
            if _WINDOWS:
                name = name.replace("/", "\\")
            if os.path.isabs(name):
                return "Index: " + name
            return "Index: " + prefix + name
        return self._INDEX_RE.sub(absolute, result.stdout)

    def diff_revisions(self, path1, revision1, path2, revision2, local_path, options="", external=""):
        argv = split_options(options)
        if revision1 and revision2:
            argv += ["--revision", f"{revision1}:{revision2}"]
        elif revision1 or revision2:
            argv += ["--revision", str(revision1 or revision2)]
        return self.diff([path1], argv, external)

    def history(self, path, options="", limit=-1):
        path = os.path.normpath(path)
        if os.path.isdir(path):
            directory, name = path, "."
        else:
            directory, name = os.path.dirname(path), os.path.basename(path)
        extra = split_options(options)
        argv = ["log", "--xml"]
        if not any(o in ("-r", "--revision") or o.startswith(("-r", "--revision=")) for o in extra):
            # All revisions, also those newer than the working copy's.
            argv += ["-r", "HEAD:0"]
        if limit and limit > 0:
            argv += ["--limit", str(limit)]
        result = self._svn(argv + extra + ["--", target(name)], cwd=directory, check=False)
        if result.code != 0 or (result.stderr.strip() and not result.stdout.strip()):
            raise base.SCCError(result.stderr.strip() or "No history results were found.",
                                result.stdout, result.stderr)
        return [base.HistoryItem(version=str(entry["revision"]), author=entry["author"], date=entry["date"],
                                 action="", message=entry["message"], path=path)
                for entry in parse_log_xml(result.stdout)]

    def _status_entries(self, directory, targets, depth, show_updates, extra=()):
        argv = ["status", "--xml", "--depth", depth] + list(extra)
        result = None
        if show_updates:
            result = self._svn(argv + ["-u", "--"] + [target(t) for t in targets], cwd=directory, check=False)
            if result.code != 0:
                result = None  # the server is out of reach: the local status then
        if result is None:
            result = self._svn(argv + ["--"] + [target(t) for t in targets], cwd=directory, check=False)
        if result.code != 0:
            raise base.SCCError(result.stderr.strip() or f"svn status exited with {result.code}",
                                result.stdout, result.stderr)
        return parse_status_xml(result.stdout)

    def status(self, paths, recursive=False, options=""):
        basedir, relpaths = base.common_base(paths)
        relpaths = relpaths or ["."]
        entries = self._status_entries(basedir, relpaths, "infinity" if recursive else "immediates", True,
                                       split_options(options))
        items = []
        for entry in entries:
            status = entry_status(entry)
            if status is None:
                continue
            path = entry["path"]
            if not os.path.isabs(path):
                path = os.path.join(basedir, path)
            path = os.path.normpath(path)
            items.append(base.FileStatusItem(path=path, relative_path=os.path.relpath(path, basedir),
                                             status=status, is_out_of_sync=entry_needs_sync(entry)))
        return items

    def checkout(self, repository_url, location, options="", on_output=None):
        location = local_path(location)
        parent = os.path.dirname(os.path.abspath(location))
        argv = ["checkout"] + split_options(options) + ["--", clean_checkout_url(repository_url), location]
        return self._svn(argv, cwd=parent if os.path.isdir(parent) else None, on_output=on_output)

    def checkout_command_line(self, repository_url, location, options=""):
        url = clean_checkout_url(repository_url)
        if not url:
            return ""
        argv = [self.executable or self.executable_basename, "checkout"] + split_options(options)
        return join_command_line(argv + [url, local_path(location)])

    def cat(self, path, options=""):
        path = os.path.normpath(path)
        result = self._svn(["cat"] + split_options(options) + ["--", target(os.path.basename(path))],
                           cwd=os.path.dirname(path))
        return result.stdout

    # -- the file status (KoSVNFileChecker.updateSCCInfo) ----------------------

    def file_status(self, directory, recursive=False, forced=False):
        """{path: scc info} for the directory's versioned items (the
        directory itself included). forced asks the server whether the
        files are out of date (Komodo's REASON_FORCED_CHECK)."""
        directory = os.path.normpath(os.path.abspath(directory))
        if not os.path.isdir(directory) or self.get_root(directory) is None:
            return {}
        try:
            # The real path: svn fails in symlinked folders (Komodo bug 96306).
            entries = self._status_entries(os.path.realpath(directory), ["."],
                                           "infinity" if recursive else "immediates", forced, ["-v"])
        except base.SCCError as error:
            text = f"{error} {error.stderr}"
            if any(marker in text for marker in _NOT_A_WORKING_COPY):
                return {}
            raise
        infos = {}
        for entry in entries:
            if entry["item"] in _NOT_VERSIONED:
                continue
            path = os.path.normpath(os.path.join(directory, entry["path"]))
            infos[path] = entry_scc_info(entry, self.name)
        return infos


def register():
    return base.register(SvnBackend())

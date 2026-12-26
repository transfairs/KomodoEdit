"""Source code control for one window: Komodo IDE's ko.scc (scc/scc.js)
and the projects extension that runs the SCC commands (peSCC.p.js), the
File > Source Code Control menu and the tab menu of scc/overlay.xul,
the Places and projects context menus (places.js setupSCCStatus), the
status bar's branch button, the dynamic toolbar button, the open web
service (GitHub, Bitbucket) and the "open for edit" offer on save
(views-editor.p.xml, projectManager.p.js).

The SCC context is the current file when it is under version control,
else the Places directory (_getSCCContext). The commands without
"_File" act on the repository root of the context, the "_File" ones on
the current file, the context menus' on what was clicked.

qtedit's own git tools (Blame, Branches, Resolve Conflicts, Abort
Merge, scc.py) follow Komodo's items in the File menu's Source Code
Control submenu.

Remote files (sftp:// and scp:// URIs) take part when a backend works on
them (remote Subversion, scc_backends/svn_remote.py): as the current
file, the Places folder and in the Places menu.

Komodo bugs not copied:
- Pull with Rebase pulled without rebasing;
- the web service: Bitbucket remotes made bitbucket.com links, ssh://
  GitHub remotes and remotes without ".git" none or broken ones, the
  file link took the 0-based cursor line and "//" was replaced in the
  whole URL ("https://" too);
- the "_File" commands were enabled without a current file;
- the Places menu's Checkout and Clone were never enabled outside a
  checkout;
- the status bar kept the previous file's branch for a file outside
  version control;
- the projects tree's menu (menu_projCtxt_SCCmenu) had no element.
"""

import os
import re

from PySide6.QtCore import QEventLoop, QObject, QTimer
from PySide6.QtGui import QAction, QActionGroup, QGuiApplication
from PySide6.QtWidgets import QFileDialog

from qtedit import dialogs, remotefiles
from qtedit.menus import Command
from qtedit.scc_backends import base
from qtedit.scc_ui import common
from qtedit.scc_ui.service import active_backends, error_text, run_async, scc_type, service

SUCCESS, ABORTED, FAILURE = common.SUCCESS, common.ABORTED, common.FAILURE

# scc/overlay.xul's commands, scc.dtd's descriptions.
DESCRIPTIONS = {
    "cmd_SCCedit": "Source Code Control: Edit",
    "cmd_SCCdiff": "Source Code Control: Compare",
    "cmd_SCCdiff_File": "Source Code Control: Compare File",
    "cmd_SCChistory": "Source Code Control: History",
    "cmd_SCChistory_File": "Source Code Control: History of File",
    "cmd_SCCrevert": "Source Code Control: Revert Changes",
    "cmd_SCCrevert_File": "Source Code Control: Revert Changes in File",
    "cmd_SCCupdate": "Source Code Control: Update",
    "cmd_SCCcommit": "Source Code Control: Commit Changes",
    "cmd_SCCadd_File": "Source Code Control: Add File",
    "cmd_SCCremove_File": "Source Code Control: Remove File",
    "cmd_SCCcheckout": "Source Code Control: Checkout Repository",
    "cmd_SCCpush": "Source Code Control: Push Repository",
    "cmd_SCCpull": "Source Code Control: Pull Repository",
    "cmd_SCCpullRebase": "Source Code Control: Pull Repository with Rebase",
    "cmd_SCCclone": "Source Code Control: Clone Repository",
    "cmd_SCC_openWebService_File": "Source Code Control: Open Web Service",
}
COMMANDS = list(DESCRIPTIONS)


def _item(label, command):
    return {"type": "menuitem", "label": label, "command": command}


SEPARATOR = {"type": "separator"}
FILE_ITEMS = [
    _item("Open Web Service", "cmd_SCC_openWebService_File"),
    _item("Add File", "cmd_SCCadd_File"),
    _item("Remove File", "cmd_SCCremove_File"),
    _item("Show Changes in File", "cmd_SCCdiff_File"),
    _item("Revert Changes in File", "cmd_SCCrevert_File"),
    _item("History of File", "cmd_SCChistory_File"),
]
# qtedit's git tools (scc.py), after Komodo's items.
EXTRA_ITEMS = [
    {"type": "menuitem", "label": "Blame", "accesskey": "B", "command": "cmd_SCCblame"},
    {"type": "menuitem", "label": "Branches...", "accesskey": "r", "command": "cmd_SCCbranches"},
    {"type": "menuitem", "label": "Resolve Conflicts...", "accesskey": "C", "command": "cmd_SCCresolveConflicts"},
    {"type": "menuitem", "label": "Abort Merge", "accesskey": "A", "command": "cmd_SCCmergeAbort"},
]
MENU_ID = "menu_SCCmenu"
FILE_MENU = {
    "type": "menu", "id": MENU_ID, "label": "Source Code Control", "accesskey": "U",
    "children": [
        _item("Commit", "cmd_SCCcommit"),
        SEPARATOR,
        _item("Push", "cmd_SCCpush"),
        _item("Pull", "cmd_SCCpull"),
        _item("Pull with Rebase", "cmd_SCCpullRebase"),
        _item("Update", "cmd_SCCupdate"),
        SEPARATOR,
        _item("Show Changes", "cmd_SCCdiff"),
        _item("Revert Changes", "cmd_SCCrevert"),
        _item("History", "cmd_SCChistory"),
        SEPARATOR,
    ] + FILE_ITEMS + [
        SEPARATOR,
        _item("Checkout / Clone", "cmd_SCCcheckout"),
        SEPARATOR,
    ] + EXTRA_ITEMS,
}
FILE_MENU_ANCHOR = "menu_refreshStatus"
TAB_MENU_ID = "menu_SCCmenu3"
TAB_MENU = {"type": "menu", "id": TAB_MENU_ID, "label": "Source Code Control", "children": list(FILE_ITEMS)}
TAB_CONTEXT_ANCHOR = "menu_tab_actions"
# The editor's context menu (qtedit's): the file's items and the git tools.
EDITOR_MENU_ID = "editor_context_scc_menu"
EDITOR_MENU = {"type": "menu", "id": EDITOR_MENU_ID, "label": "Source Code Control", "accesskey": "U",
               "children": list(FILE_ITEMS) + [SEPARATOR] + EXTRA_ITEMS}
EDITOR_CONTEXT_ANCHOR = "editor_context_quick_bookmarks_menu"

# places_panel.xul's places-scc-popup: (id suffix, label).
PLACES_ITEMS = [("clone", "Clone"), ("checkout", "Checkout / Clone"), ("commit", "Commit"), None,
                ("update", "Update"), None, ("add", "Add"), ("remove", "Remove"),
                ("diff", "Diff (Compare Files)"), ("history", "History"), ("revert", "Revert Changes")]

SAVE_PROMPT = "Save Modified Files Before Source Code Control Action"
REMOVE_TITLE = "Remove Files from Source Control"
REMOVE_PROMPT = "Select the file you would like to remove from the repository."
REMOVE_PROMPT_P4 = ("Select the file you would like to remove from the repository. (The selected files will be "
                    "removed from your disk.)")
REVERT_TITLE = "Revert Files to Repository"
REVERT_PROMPT = ("Select the files to revert to the repository version. (Changes in opened documents will be "
                 "lost).")
IN_SYNC = "Files are in sync with repository."
MULTIPLE_CHECKOUT = "Cannot perform a SCC checkout to multiple target folders"
EDIT_ON_SAVE = ("The file '{}' is under source control. Would you like Komodo to open it for edit before saving "
                "it?")
EDIT_FAILED = "There was a problem opening '{}' for edit:\n{}.\n\nWould you like to save the file anyway?"
EDIT_PROJECT = ("The project '{}' is under source control. Would you like Komodo to open it for edit before "
                "saving it?")
EDIT_PROJECT_FAILED = "There was a problem opening '{}' for edit: {}. Would you like to save the project anyway?"

# scc.js warnSSHConfiguration.
SSH_WARNINGS = [
    ("cvs", "CVS_RSH", "Komodo CVS Integration", "cvs_ssh_setup_warning", "scc.html#config_cvs",
     "The CVS_RSH environment variable is set to '{}' and CVS Background Status Checking is currently turned on.  "
     "Failure to properly configure CVS authentication may result in process lockups within Komodo.  Please read "
     "the Komodo documentation regarding the use of external protocols, such as SSH, with Komodo.  \nIf you are "
     "sure you have properly configured CVS/SSH authentication on your machine, click 'Keep Enabled'.  Otherwise "
     "click 'Disable' to disable Komodo's CVS integration for now. When you are sure you have setup CVS properly "
     "you can re-enable CVS integration in Edit|Preferences|Source Control|CVS."),
    ("svn", "SVN_SSH", "Komodo Subversion Integration", "svn_ssh_setup_warning", "scc.html#config_svn",
     "The SVN_SSH environment variable is set to '{}' and Subversion Background Status Checking is currently "
     "turned on.  Failure to properly configure Subversion authentication may result in process lockups within "
     "Komodo.  Please read the Komodo documentation regarding the use of external protocols, such as SSH, with "
     "Komodo.  \nIf you are sure you have properly configured Subversion/SSH authentication on your machine, "
     "click 'Keep Enabled'.  Otherwise click 'Disable' to disable Komodo's Subversion integration for now. When "
     "you are sure you have setup Subversion properly you can re-enable Subversion integration in "
     "Edit|Preferences|Source Control|Subversion."),
]

# scc.js _handleChanges: CVS update output.
CHANGES_PATTERN = re.compile(r"^([UCDP?])\s+(.*?)\s+(.*?)$", re.MULTILINE)


def insert_menu(nodes):
    """menus.json's menubar with File > Source Code Control after Refresh
    Status (a copy where changed)."""
    result = []
    for node in nodes:
        if node.get("id") == "menu_file":
            children = []
            for child in node["children"]:
                children.append(child)
                if child.get("id") == FILE_MENU_ANCHOR:
                    children.append(FILE_MENU)
            node = dict(node, children=children)
        result.append(node)
    return result


def hide_disabled(menu):
    """.scc-menu menuitem[disabled] { visibility: collapse }, and the
    separators that leaves at the ends or doubled."""
    previous_separator = True
    last_visible_separator = None
    for action in menu.actions():
        if action.isSeparator():
            action.setVisible(not previous_separator)
            if not previous_separator:
                last_visible_separator = action
            previous_separator = True
            continue
        if action.menu() is None:
            action.setVisible(action.isEnabled())
        if action.isVisible():
            previous_separator = False
            last_visible_separator = None
    if last_visible_separator is not None and previous_separator:
        last_visible_separator.setVisible(False)


def is_local(path):
    return bool(path) and not remotefiles.is_remote(path)


def remote_handled(path):
    """A remote file an active backend works on (remote Subversion)."""
    if not path or not remotefiles.is_remote(path):
        return False
    # Only the remote backends are looked at (this runs as rows are painted).
    return any(b.remote and b.handles(path) and b.enabled and b.is_functional for b in base.backends())


def usable(path):
    """A local path, or a remote one a backend works on."""
    return is_local(path) or remote_handled(path)


def under(path, directory):
    """Whether path is directory or inside it."""
    return base.path_under(path, directory)


def diff_options(backend):
    """_getDiffOptions: p4 only uses its options for Komodo's own diff."""
    prefs = common.prefs()
    if backend.name != "p4" or prefs.get("p4_diff_type", "komododiff") == "komododiff":
        return prefs.get(backend.prefix + "DiffOptions", "") or ""
    return ""


def web_service_from(remote, branch):
    """getWebService's templates for a GitHub or Bitbucket remote: a dict
    with name, commitTemplate and fileTemplate, or None."""
    if not remote:
        return None
    for host, name, commit, file_template in (
            ("github.com", "GitHub", "commit/%uuid%", "blob/{branch}/%path%#L%line%"),
            ("bitbucket.org", "BitBucket", "commits/%uuid%",
             "src/{branch}/%path%?fileviewer=file-view-default#%filename%-%line%")):
        data = remote.replace(f"git@{host}:", f"https://{host}/")
        data = re.sub(r"//([^/]*?)@", "//", data, count=1)
        if data.endswith(".git"):
            data = data[:-4]
        if f"://{host}/" not in data:
            continue
        data = re.sub(r"^.*?://" + re.escape(host) + "/", f"https://{host}/", data, count=1)
        if not data.endswith("/"):
            data += "/"
        return {"name": name, "commitTemplate": data + commit,
                "fileTemplate": data + file_template.format(branch=branch or "master")}
    return None


def web_service_url(service_info, root, path, line):
    """openWebService's URL for a file (its path relative to the
    repository) at a 1-based line."""
    relative = os.path.relpath(path, root).replace(os.sep, "/")
    url = service_info["fileTemplate"]
    url = url.replace("%path%", relative)
    url = url.replace("%filename%", os.path.basename(path))
    return url.replace("%line%", str(line))


def places_status(info, backend, is_folder):
    """places.js setupSCCStatus: which of the Places menu's items apply to
    one file or folder (info its scc info, backend its system)."""
    name = scc_type(info)
    if info and info.get("sccExclude"):
        return {}
    has_scc = bool(info and info.get("sccType"))
    can_scc = True  # a Places item always can (isscc_file/isscc_directory)

    def supports(command):
        return backend is not None and backend.get_value("supports_command", command) == "Yes"
    action = (info or {}).get("sccAction") or ""
    need_sync = bool((info or {}).get("sccNeedSync"))
    status = {}
    if not is_folder:
        status["add"] = can_scc and not has_scc and supports("add")
        status["update"] = has_scc and supports("update")
        status["remove"] = has_scc and not need_sync and action == "" and supports("remove")
        status["history"] = has_scc
        status["diff"] = has_scc and (need_sync or action in ("edit", "integrate", "conflict"))
        status["revert"] = has_scc and (need_sync or action != "")
        status["commit"] = has_scc and action != "" and (not need_sync or action == "delete")
    else:
        folders_in_repository = name in ("cvs", "svn", "svn_remote")
        foldercmd_ok = True if folders_in_repository else can_scc
        status["add"] = can_scc and not has_scc and folders_in_repository and supports("add")
        for command in ("update", "pull", "pullRebase", "push"):
            status[command] = foldercmd_ok and has_scc and supports(command)
        for command in ("diff", "revert", "commit"):
            status[command] = foldercmd_ok and has_scc
        # Komodo's dummy service made these false outside a checkout.
        # (A checkout goes to a local folder.)
        status["checkout"] = (backend is None and any(
            b.get_value("supports_command", "checkout") == "Yes" for b in active_backends())) or supports("checkout")
        status["clone"] = not has_scc and any(
            b.get_value("supports_command", "clone") == "Yes" for b in active_backends())
    return status


class SCCController(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        from qtedit import scc_ui
        scc_ui.register_backends()  # before the first status check
        self.service = service()
        self.service.changed.connect(self._on_status_changed)
        self._web_services = {}  # repository root -> dict, or None while asked / when none
        self._web_pending = set()
        self._count = None
        self._count_root = None
        self._count_task = None
        self._count_again = False
        self._branch_task = None
        self.dialogs = []  # open commit, history, push and checkout windows
        self._status_timer = QTimer(self)
        self._status_timer.setSingleShot(True)
        self._status_timer.setInterval(500)  # updateStatuspanel's debounce
        self._status_timer.timeout.connect(self.update_context)
        self._last_context = None

    # -- the context (scc.js _getSCCContext) ------------------------------------

    def current_file(self):
        editor = self.window._editor()
        path = getattr(editor, "filepath", None) if editor is not None else None
        return path if usable(path) else None

    def place(self):
        places = getattr(self.window, "_places", None)
        path = places.place() if places is not None else None
        if remote_handled(path):
            return path
        return path if is_local(path) and os.path.isdir(path) else None

    def context_path(self):
        """The current file when it is under version control, else the
        Places directory when that is, else None."""
        for path in (self.current_file(), self.place()):
            if path and self.service.backend_for(path) is not None:
                return path
        return None

    def current_backend(self):
        path = self.context_path()
        return self.service.backend_for(path) if path else None

    def repository_root(self):
        path = self.context_path()
        return self.service.root_for(path) if path else None

    def file_backend(self):
        path = self.current_file()
        return self.service.backend_for(path) if path else None

    # -- commands -------------------------------------------------------------------

    def commands(self):
        commands = {}
        for command in COMMANDS:
            commands[command] = Command(lambda c=command: self.do_command(c),
                                        enabled=lambda c=command: self.supports_command(c))
        return commands

    def supports_command(self, command):
        """peSCC.supportsCommand."""
        if not command.startswith("cmd_SCC"):
            return False
        if command == "cmd_SCC_openWebService_File":
            return self.web_service_current_file() is not None
        if not active_backends():
            return False
        is_file_command = command.endswith("_File")
        command = command[:-5] if is_file_command else command
        if command in ("cmd_SCCclone", "cmd_SCCcheckout"):
            return True
        backend = self.file_backend() if is_file_command else self.current_backend()
        if backend is None:
            return False
        return backend.get_value("supports_command", command[len("cmd_SCC"):]) == "Yes"

    def do_command(self, command, paths=None):
        """peSCC.doCommand: paths are what a context menu acted on; else
        the projects tree's selection when it has the focus, the current
        file for the _File commands and the repository root otherwise."""
        if command.startswith(("cmd_SCCcheckout", "cmd_SCCclone")):
            return self.checkout(paths)
        if paths is None:
            paths = self._focused_project_selection()
            if paths:
                pass
            elif command == "cmd_SCC_openWebService_File":
                return self.open_web_service()
            elif command.endswith("_File"):
                current = self.current_file()
                if not current:
                    return False
                paths = [current]
                command = command[:-5]
            else:
                root = self.repository_root()
                paths = [root] if root else []
            if not paths:
                return False
        elif command.endswith("_File"):
            command = command[:-5]
        return self._run_on_paths(command, paths)

    def _focused_project_selection(self):
        places = getattr(self.window, "_places", None)
        tree = getattr(places, "projects_tree", None)
        if tree is None or not tree.hasFocus() or tree.selectionModel() is None:
            return []
        from qtedit.projects import model as project_model
        from qtedit.projects.tree_model import NODE_ROLE, PROJECT_PATH_ROLE
        paths = []
        for index in tree.selectionModel().selectedRows():
            node = index.data(NODE_ROLE)
            project = self.window._project_for_index(index)
            if node is not None and project is not None and getattr(node, "url", ""):
                paths.append(project_model.file_path(project, node))
            elif node is None and index.data(PROJECT_PATH_ROLE):
                paths.append(os.path.dirname(index.data(PROJECT_PATH_ROLE)))
        return [p for p in paths if is_local(p)]

    def _run_on_paths(self, command, paths):
        """peSCC._doCommand from the gathered items on."""
        is_folder_command = command.endswith("_folder")
        if is_folder_command:
            command = command[:-len("_folder")]
        groups = {}  # backend name -> ([paths], [local revisions])
        unsupported = []
        last_type = ""
        for path in paths:
            info = self.service.info(path)
            name = scc_type(info)
            if base.path_isdir(path) and not name:
                # Folders lag behind in the status: the current system.
                current = self.current_backend()
                name = current.name if current is not None else ""
            if not name or (info or {}).get("sccExclude"):
                unsupported.append(path)
                continue
            last_type = name
            urls, revisions = groups.setdefault(name, ([], []))
            urls.append(path)
            revisions.append((info or {}).get("sccLocalRevision") or "?")
        if groups:
            if unsupported:
                from qtedit import notify
                common.add_message(last_type or "SCC", notify.P_WARNING, "No SCC handler found",
                                   "No SCC handler found for: \n" + "\n".join("    " + p for p in unsupported))
        else:
            if command == "cmd_SCCadd" and unsupported:
                return self.add_with_parents(unsupported)
            return False
        if command not in ("cmd_SCCrevert", "cmd_SCChistory"):
            all_paths = [p for urls, _r in groups.values() for p in urls]
            if not self._offer_to_save(all_paths):
                return False
        for name, (urls, revisions) in groups.items():
            backend = base.backend(name)
            if backend is None or not backend.is_functional:
                continue
            self.perform(command, backend, urls, revisions)
        return True

    def _offer_to_save(self, paths):
        """offerToSave(urls, "Save Modified Files?", ..., "save_on_scc")."""
        editors = [e for e in self.window._all_code_editors()
                   if getattr(e, "filepath", None) and any(under(e.filepath, p) for p in paths)]
        if not editors:
            return True
        return self.window._offer_to_save(editors, SAVE_PROMPT, "save_on_scc")

    def perform(self, command, backend, paths, revisions=None):
        """_perform_scc_command_on_urls."""
        name = command[len("cmd_SCC"):]
        if name in ("edit", "add", "remove", "revert"):
            if name == "remove":
                prompt = REMOVE_PROMPT_P4 if backend.name == "p4" else REMOVE_PROMPT
                chosen = dialogs.select_from_list(common.prefs(), REMOVE_TITLE, prompt,
                                                  [common.display_path(p) for p in paths], parent=self.window)
                if chosen is None:
                    return None
                paths = [paths[i] for i in chosen]
            elif name == "revert":
                chosen = dialogs.select_from_list(common.prefs(), REVERT_TITLE, REVERT_PROMPT,
                                                  [common.display_path(p) for p in paths], parent=self.window)
                if chosen is None:
                    return None
                paths = [paths[i] for i in chosen]
            if not paths:
                return None
            return self.generic_command(backend, name, paths)
        if name in ("update", "pull", "pullRebase"):
            return self.update(backend, paths, name)
        if name == "diff":
            return self.diff(backend, paths)
        if name == "commit":
            return self.commit(backend, paths)
        if name == "history":
            return self.history(backend, paths, revisions or ["?"] * len(paths))
        if name == "push":
            return self.push(backend, paths)
        return None

    # -- running commands -----------------------------------------------------------

    def generic_command(self, backend, name, paths, callback=None):
        """_genericAsyncSccCommand: edit, add, remove, revert."""
        def work(_output):
            if name == "edit":
                return backend.edit(paths)
            if name == "add":
                return backend.add(paths)
            if name == "remove":
                return backend.remove(paths, force=True, recursive=False)
            return backend.revert(paths)

        def done(result, error):
            text = getattr(result, "output", "") if error is None else error_text(error)
            common.report(self.window, backend, name, paths, text, FAILURE if error else SUCCESS)
            if error is None:
                if name == "revert":
                    self.revert_views(paths, discard=True)
                    for path in paths:
                        if path.lower().endswith(".komodoproject"):
                            self._revert_project(path)
            else:
                title = f"{backend.name} {name} failure"
                dialogs.alert(common.prefs(), title, text or f"{name} could not be completed.", title,
                              parent=self.window)
            self.status_changed(paths)
            if callback is not None:
                callback(result, error)
        return run_async(work, done, backend)

    def update(self, backend, paths, name="update"):
        """ko.scc.Update / ko.scc.Pull (with rebase for pullRebase)."""
        def work(output):
            if name == "update":
                return backend.update(paths, "", output)
            if name == "pullRebase":
                return backend.pull_rebase(paths, "", output)
            return backend.pull(paths, "", output)
        report_name = "update" if name == "update" else "pull"

        def done(result, error):
            text = getattr(result, "output", "") if error is None else error_text(error)
            common.report(self.window, backend, report_name, paths, text, FAILURE if error else SUCCESS)
            if error is None:
                self.revert_views(paths)
                self.window.check_disk_files()
                if text:
                    self.handle_changes(text, paths)
            else:
                title = f"{backend.name} {report_name} failure"
                dialogs.alert(common.prefs(), title, text or ("Update could not be completed." if name == "update"
                                                              else "Pull could not be completed."),
                              title, parent=self.window)
            self.status_changed(paths)
            self._refresh_blames()
        return run_async(work, done, backend)

    def handle_changes(self, text, paths):
        """_handleChanges: files an update added or removed, for the
        current project, and the merge conflicts to open."""
        base_dir = paths[0] if paths and base.path_isdir(paths[0]) else base.path_dirname(paths[0]) if paths else ""
        conflicts, removed, added = [], [], []
        project = getattr(self.window, "_project", None)
        from qtedit.projects import model as project_model
        for match in CHANGES_PATTERN.finditer(text):
            path = base.path_join(base_dir, match.group(3))
            if match.group(1) == "C":
                conflicts.append(path)
            elif match.group(1) == "D":
                removed.append(path)
            elif match.group(1) == "U" and project is not None and not project_model.contains_path(project, path):
                added.append(path)
        prefs = common.prefs()
        if added and project is not None:
            chosen = dialogs.select_from_list(
                prefs, "Add New Files", "Some new files from the repository are not in your project.  Select the "
                "files to add to your project.", added, parent=self.window)
            if chosen is None:
                return False
            for i in chosen:
                project_model.add_file(project, added[i])
            if chosen:
                project_model.save_project(project)
                self.window._show_project_tree()
        if removed:
            chosen = dialogs.select_from_list(
                prefs, "Remove Old Files", "Some files have been removed from the repository. Select the files to "
                "remove from your projects and toolbox.", removed, parent=self.window)
            if chosen is None:
                return False
            if project is not None and chosen:
                self._remove_from_project(project, [removed[i] for i in chosen])
        if conflicts:
            chosen = dialogs.select_from_list(
                prefs, "Merge Conflicts", "There are conflicts in some updated file(s). Would you like to open "
                "those file(s)?", conflicts, parent=self.window)
            if chosen is None:
                return False
            for i in chosen:
                self.window.open_file(conflicts[i])
        return True

    def _remove_from_project(self, project, paths):
        from qtedit.projects import model as project_model
        wanted = {os.path.normcase(os.path.normpath(p)) for p in paths}

        def walk(files, folders):
            for node in list(files):
                if os.path.normcase(project_model.file_path(project, node)) in wanted:
                    project_model.remove_node(project, node)
            for folder in folders:
                walk(folder.files, folder.folders)
        walk(project.files, project.folders)
        project_model.save_project(project)
        self.window._show_project_tree()

    def diff(self, backend, paths, additional_options="", callback=None):
        """_DiffHandler('Diff')."""
        options = diff_options(backend)
        if additional_options:
            options += " " + additional_options
        external = backend.get_value("external_diff", "")
        if len(paths) == 1:
            cwd = paths[0] if base.path_isdir(paths[0]) else base.path_dirname(paths[0])
        elif all(is_local(p) for p in paths):
            cwd = base.common_base(paths)[0] or None
        else:
            cwd = base.path_dirname(paths[0])
        title = f"{backend.name} diff: " + ", ".join(base.path_basename(base.path_norm(p)) for p in paths)

        def done(result, error):
            try:
                if external:
                    return  # the external tool shows it
                if error is not None:
                    dialogs.alert(common.prefs(), error_text(error) or "Diff could not be retrieved.",
                                  parent=self.window)
                    return
                if not result:
                    dialogs.alert(common.prefs(), IN_SYNC, title="Diff", parent=self.window)
                    return
                self.show_diff(result, title, cwd)
            finally:
                if callback is not None:
                    callback(result, error)
        return run_async(lambda _o: backend.diff(paths, options.strip(), external), done, backend)

    def show_diff(self, diff, title, cwd=None):
        """diffDisplayStyle: a diff window (diffwin) or an editor tab."""
        if common.prefs().get("diffDisplayStyle", "diffwin") == "tab":
            editor = self.window.new_file("Diff")
            editor.setText(diff)
            editor.setSavePoint()
            return editor
        return self.window.show_diff_window(diff, title, cwd=cwd)

    def add_with_parents(self, paths):
        """_scc_add_parent_directories: files whose folder is not under
        version control yet (CVS and Subversion keep folders): the
        nearest controlled ancestor (at most 3 levels up) names the
        system, the folders below it are added first, then the files."""
        from qtedit import notify
        self.window.notifier.send("Checking SCC status of the parent folder...", "scc")
        notification = common.add_message(
            "scc", notify.P_INFO, "Checking SCC status of the parent folder...",
            "Attempting to add items:\n" + "\n".join("   " + p for p in paths) + "\n")
        found = {}

        def work(_output):
            names = set()
            folders = []
            for path in paths:
                directory = base.path_dirname(path)
                chain = []
                backend = None
                for _depth in range(4):
                    backend = next((b for b in active_backends() if b.handles(directory) and b.get_root(directory)),
                                   None)
                    if backend is not None and self._controlled(backend, directory):
                        break
                    chain.append(directory)
                    backend = None
                    directory = base.path_dirname(directory)
                if backend is None:
                    raise base.SCCError("Failed: No parent directory is under SCC control")
                names.add(backend.name)
                if len(names) > 1:
                    a, b = sorted(names)
                    raise base.SCCError(f"Failed: Mixed SCC types found: '{a}', and '{b}'")
                found["backend"] = backend
                for folder in reversed(chain):
                    if folder not in folders:
                        folders.append(folder)
            backend = found["backend"]
            if backend.name != "p4":
                for folder in folders:
                    backend.add([folder])
            return backend.add(paths)

        def done(result, error):
            backend = found.get("backend")
            if error is None:
                message = f"Added parent folders to {backend.name}"
                self.window.notifier.send(message, "scc")
                notify.notifications().update(notification, description=message,
                                              details=notification.details + "\n" + message)
                common.report(self.window, backend, "add", paths, getattr(result, "output", ""), SUCCESS)
            else:
                message = error_text(error)
                self.window.notifier.send(message, "scc")
                notify.notifications().update(notification, description=message, severity=notify.P_ERROR,
                                              details=notification.details + "-" * 67 + "\n" + message + "\n")
            self.status_changed(paths)
        return run_async(work, done)

    @staticmethod
    def _controlled(backend, directory):
        """Whether the directory itself is known to its system (not
        untracked)."""
        try:
            status = backend.file_status(directory)
            key = base.path_key(directory)
            info = next((v for k, v in status.items() if base.path_key(k) == key), None)
        except Exception:
            return False
        return info is None or bool(info.get("sccType"))

    # -- the windows ---------------------------------------------------------------

    def _keep(self, dialog):
        self.dialogs.append(dialog)
        dialog.destroyed.connect(lambda _o=None, d=dialog: self.dialogs.remove(d) if d in self.dialogs else None)
        dialog.show()
        return dialog

    def commit(self, backend, paths, message=None, callback=None):
        from qtedit.scc_ui.commit import CommitDialog
        return self._keep(CommitDialog(self, backend, paths, message, callback, parent=self.window))

    def history(self, backend, paths, revisions):
        from qtedit.scc_ui.history import HistoryDialog
        return self._keep(HistoryDialog(self, backend, paths, revisions, parent=self.window))

    def push(self, backend, paths):
        from qtedit.scc_ui.push import PushDialog
        root = backend.get_root(paths[0]) if backend.name != "p4" else paths[0]
        return self._keep(PushDialog(self, backend, root or paths[0], parent=self.window))

    def checkout(self, paths=None):
        """peSCC._doSccCheckout."""
        location = None
        if paths is not None:
            if not paths:
                return None
            if len(paths) != 1:
                dialogs.alert(common.prefs(), MULTIPLE_CHECKOUT, parent=self.window)
                return None
            location = paths[0]
        from qtedit.scc_ui.checkout import CheckoutWizard
        return self._keep(CheckoutWizard(self, location, parent=self.window))

    def close_dialogs(self):
        for dialog in list(self.dialogs):
            dialog.close()

    # -- after a command -----------------------------------------------------------

    def status_changed(self, paths):
        """Komodo's "SCC" event: the status of what a command touched."""
        directories = set()
        for path in paths:
            is_dir = base.path_isdir(path)
            if is_dir or (is_dir is None and remotefiles.is_remote(path)):
                # (A remote path may be a folder: both then.)
                self.service.refresh_below(path)
            if not is_dir:
                directories.add(base.path_dirname(path))
        if directories:
            self.service.refresh(sorted(directories), forced=False)
        self._web_services.clear()
        self.schedule_update()

    def revert_views(self, paths, discard=False):
        """revertViewsByURL: reload the open files a command changed.
        Unmodified buffers inside the paths are reloaded; with discard
        (Revert Changes, which says so) modified ones too."""
        for editor in self.window._all_code_editors():
            path = getattr(editor, "filepath", None)
            if not usable(path) or (is_local(path) and not os.path.isfile(path)):
                continue
            if not any(under(path, p) for p in paths):
                continue
            if editor.modify() and not discard:
                continue
            self.window._revert_unconditionally(editor)

    def _revert_project(self, path):
        for project in list(getattr(self.window, "_projects", [])):
            if os.path.normcase(os.path.abspath(project.path)) == os.path.normcase(os.path.abspath(path)):
                self.window._revert_project(project)

    def _refresh_blames(self):
        scc = getattr(self.window, "source_control", None)
        if scc is not None:
            scc().refresh_blames()

    # -- open web service (scc.js getWebService, peSCC openWebService) -------------

    def web_service(self, path):
        """The web service of the repository of path, from the cache
        (asked for in the background the first time), or None."""
        if not path:
            return None
        backend = self.service.backend_for(path)
        root = self.service.root_for(path)
        if backend is None or root is None or backend.name not in ("git", "hg", "bzr"):
            return None
        if root in self._web_services:
            return self._web_services[root]
        if root not in self._web_pending:
            self._web_pending.add(root)

            def work(_output):
                remote = backend.push_default_repo(root)
                if not remote:
                    return None
                return web_service_from(remote, backend.current_branch(root) or "")

            def done(result, error, r=root):
                self._web_pending.discard(r)
                self._web_services[r] = result if error is None else None
            run_async(work, done, backend)
        return None

    def web_service_current_file(self):
        return self.web_service(self.current_file())

    def open_web_service(self, path=None, line=None):
        path = path or self.current_file()
        info = self.web_service(path)
        root = self.service.root_for(path) if path else None
        if info is None or root is None or not under(path, root):
            return None
        if line is None:
            editor = self.window._editor()
            line = editor.lineFromPosition(editor.currentPos()) + 1 if editor is not None else 1
        url = web_service_url(info, root, path, line)
        from qtedit import help_menu
        help_menu.open_url(url, common.prefs())
        return url

    # -- the context changes: status bar, toolbar button ------------------------------

    def schedule_update(self):
        self._status_timer.start()

    def _on_status_changed(self, directories):
        file = self.current_file()
        place = self.place()
        relevant = [d for d in directories
                    if (file and base.path_key(base.path_dirname(file)) == d)
                    or (place and base.path_key(place) == d)]
        root = self._count_root
        if relevant or (root and any(under(d, root) for d in directories)):
            self.schedule_update()
        self.window.scc_status_changed(directories)

    def update_context(self):
        """updateStatuspanel, the dynamic button's counter and the
        Version Control pane (widget.js reloads on view changes)."""
        self.update_statusbar()
        widget = getattr(self.window, "_scc_widget", None)
        if widget is not None:
            widget.schedule_reload()
        backend = self.current_backend()
        root = self.repository_root()
        if backend is None or root is None:
            self._count, self._count_root = None, None
            return
        self._count_root = root
        if self._count_task is not None and self._count_task.running:
            self._count_again = True  # count once more when it is done
            return
        self._count_again = False

        def done(result, error, r=root):
            self._count_task = None
            if r == self._count_root:
                self._count = result if error is None else None
            if self._count_again:
                self.update_context()
        self._count_task = run_async(lambda _o: backend.status_count([root]), done, backend)

    def change_count(self):
        return self._count

    def has_context(self):
        return self.current_backend() is not None

    def dynamic_menuitems(self):
        """updateDynamicMenu: the File menu's Source Code Control items,
        the disabled ones left out (.scc-menu)."""
        commands = self.window._komodo_commands()
        items = []
        for node in FILE_MENU["children"]:
            if node["type"] == "separator":
                if items and items[-1] is not None:
                    items.append(None)
                continue
            command = commands.get(node["command"])
            if command is None or (command.enabled is not None and not command.enabled()):
                continue
            items.append({"label": node["label"], "command": node["command"]})
        while items and items[-1] is None:
            items.pop()
        return items

    # -- the status bar's branch (scc.js loadStatusbar) -----------------------------

    def update_statusbar(self):
        bar = getattr(self.window, "status_bar", None)
        button = getattr(bar, "scc_button", None)
        if button is None:
            return
        path = self.current_file()
        backend = self.service.backend_for(path) if path else None
        if backend is None:
            button.setVisible(False)  # Komodo kept the last file's branch
            return

        def done(result, error, p=path):
            if p != self.current_file():
                return
            if error is not None or not result:
                button.setVisible(False)
                return
            button.setText(result)
            button.setVisible(True)
        run_async(lambda _o: backend.current_branch(path), done, backend)

    def fill_branch_menu(self, menu):
        """updateStatuspanelMenu: "Loading ..", then the branches, radio
        items (disabled without checkout_branch)."""
        menu.clear()
        loading = menu.addAction("Loading ..")
        loading.setEnabled(False)
        path = self.current_file()
        backend = self.service.backend_for(path) if path else None
        if backend is None:
            return
        supports = backend.get_value("supports_command", "checkout_branch") == "Yes"
        current = self.window.status_bar.scc_button.text()

        def done(result, error):
            if error is not None:
                return
            try:
                menu.clear()
            except RuntimeError:
                return
            group = QActionGroup(menu)
            for branch in result or []:
                action = QAction(branch, menu)
                action.setCheckable(True)
                action.setChecked(branch == current)
                action.setEnabled(supports)
                group.addAction(action)
                if supports:
                    action.triggered.connect(lambda _c=False, b=branch: self.checkout_branch(backend, path, b))
                menu.addAction(action)
        run_async(lambda _o: backend.branches(path), done, backend)

    def checkout_branch(self, backend, path, branch):
        def done(_result, error):
            if error is not None:
                dialogs.alert(common.prefs(), f'Selecting the "{branch}" branch failed.', error_text(error),
                              parent=self.window)
                return
            self.window.check_disk_files()
            root = self.service.root_for(path) or base.path_dirname(path)
            self.status_changed([root])
            self._refresh_blames()
            self.update_statusbar()
        return run_async(lambda _o: backend.checkout_branch(path, branch), done, backend)

    # -- context menus ----------------------------------------------------------------

    def _places_menu(self, menu, paths, folder_command):
        """places-scc-popup for these paths: every item enabled that
        applies to any of them (initMultipleFilesSCC_ContextMenu)."""
        sub = menu.addMenu("Source Code Control")
        sub.setObjectName("placesContextMenu_sccMenu")
        overall = {}
        enabled = bool(paths) and all(usable(p) for p in paths) and bool(active_backends())
        remote = any(remotefiles.is_remote(p) for p in paths)
        kinds = {}
        if enabled:
            for path in paths:
                is_folder = bool(base.path_isdir(path))
                kinds[path] = is_folder
                info = self.service.info(path)
                backend = self.service.backend_for(path)
                for key, on in places_status(info, backend, is_folder).items():
                    overall[key] = overall.get(key, False) or bool(on)
            if remote:
                # A checkout or clone goes to a local folder.
                overall["checkout"] = overall["clone"] = False
        for entry in PLACES_ITEMS:
            if entry is None:
                sub.addSeparator()
                continue
            key, label = entry
            action = sub.addAction(label)
            action.setObjectName("placesContextMenu_sccButton" + key[0].upper() + key[1:])
            action.setEnabled(enabled and overall.get(key, False))
            action.triggered.connect(lambda _c=False, k=key: self._places_action(k, paths, kinds, folder_command))
        return sub

    def add_places_menu(self, menu, paths):
        return self._places_menu(menu, paths, True)

    def add_project_menu(self, menu, paths):
        """The projects tree's Source Code Control menu (peSCC's
        menu_projCtxt_SCCmenu)."""
        return self._places_menu(menu, paths, True)

    def _places_action(self, key, paths, kinds, folder_command):
        """do_scc_multi_item_action: cmd_SCC<action>, _folder when the
        (last) item is a folder."""
        command = "cmd_SCC" + key
        if folder_command and paths and kinds.get(paths[-1]):
            command += "_folder"
        if key in ("checkout", "clone"):
            return self.checkout(paths)
        return self._run_on_paths(command, paths)

    # -- saving: open for edit (views-editor.p.xml, projectManager.p.js) ---------------

    def _wait(self, fn, backend):
        loop = QEventLoop()
        outcome = {}

        def done(result, error):
            outcome["result"], outcome["error"] = result, error
            loop.quit()
        task = run_async(fn, done, backend)
        if task.running:
            loop.exec()
        return outcome.get("result"), outcome.get("error")

    @staticmethod
    def _supports_edit(info, path):
        name = (info or {}).get("sccType") or ""
        return name == "p4" or (name == "cvs" and os.path.exists(path) and not os.access(path, os.W_OK))

    def before_save(self, editor):
        """True to go on writing the file, False to stop the save. A
        Perforce (or read-only CVS) file not opened for edit is offered
        "p4 edit" first."""
        path = getattr(editor, "filepath", None)
        if not is_local(path):
            return True
        info = self.service.info(path, request=False)
        if not self._supports_edit(info, path) or info.get("sccAction") not in ("", None, "integrate"):
            return True
        base_name = os.path.basename(path)
        answer = dialogs.yes_no_cancel(common.prefs(), EDIT_ON_SAVE.format(base_name), "Yes",
                                       do_not_ask_pref="p4_edit_on_save", parent=self.window)
        if answer == "Cancel":
            return False
        if answer != "Yes":
            return True
        backend = base.backend(info.get("sccType"))
        _result, error = self._wait(lambda _o: backend.edit([path]), backend)
        common.report(self.window, backend, "edit", [path], error_text(error) if error else "",
                      FAILURE if error else SUCCESS)
        self.status_changed([path])
        if error is None:
            return True
        choice = dialogs.custom_buttons(common.prefs(), EDIT_FAILED.format(base_name, error_text(error)),
                                        ["Save &As...", "&Force Save", "Cancel"], "Save As...",
                                        title="Source Control Error", do_not_ask_pref="force_save_on_error",
                                        parent=self.window)
        if choice == "Save As...":
            self.window._save_editor_as(editor)
            return False
        return choice == "Force Save"

    def before_project_save(self, project):
        path = getattr(project, "path", None)
        if not is_local(path):
            return True
        info = self.service.info(path, request=False)
        if not self._supports_edit(info, path) or info.get("sccAction"):
            return True
        answer = dialogs.yes_no_cancel(common.prefs(), EDIT_PROJECT.format(project.name), None,
                                       do_not_ask_pref="p4_edit_on_save", parent=self.window)
        if answer == "Cancel":
            return False
        if answer != "Yes":
            return True
        backend = base.backend(info.get("sccType"))
        _result, error = self._wait(lambda _o: backend.edit([path]), backend)
        self.status_changed([path])
        if error is None:
            return True
        return dialogs.yes_no(common.prefs(), EDIT_PROJECT_FAILED.format(project.name, error_text(error)), "Yes",
                              title="Source Control Error", parent=self.window) == "Yes"

    # -- startup -------------------------------------------------------------------------

    def warn_ssh_configuration(self, environ=None):
        """warnSSHConfiguration: CVS_RSH / SVN_SSH with background checks
        can hang the tools on a password prompt."""
        from qtedit import environ as environ_module, help_menu
        env = environ if environ is not None else environ_module.user_environment()
        prefs = common.prefs()
        for name, variable, title, pref, topic, message in SSH_WARNINGS:
            value = env.get(variable)
            if not (value and prefs.get(name + "Enabled", True) and prefs.get(name + "BackgroundCheck", True)
                    and not prefs.get("donotask_" + pref, False)):
                continue
            answer = dialogs.custom_buttons(prefs, message.format(value),
                                            ["Disable", "Disable and Tell Me More", "Keep Enabled"], "Disable",
                                            title=title, do_not_ask_pref=pref, parent=self.window)
            if answer == "Keep Enabled":
                continue
            if answer == "Disable and Tell Me More":
                help_menu.open_help(topic)
            prefs.set(name + "Enabled", False)


def copy_to_clipboard(text):
    QGuiApplication.clipboard().setText(text)


def ask_project_path(parent, directory):
    """createNewProject at a checkout: where the project file goes."""
    name = os.path.basename(os.path.normpath(directory)) or "project"
    path, _ = QFileDialog.getSaveFileName(parent, "New Project", os.path.join(directory, name + ".komodoproject"),
                                          "Komodo Project (*.komodoproject)")
    return path


def menu_with_hidden_disabled(menu):
    """Hide the disabled items of an SCC menu each time it opens (after
    the menu builder updated them)."""
    menu.aboutToShow.connect(lambda m=menu: hide_disabled(m))
    return menu

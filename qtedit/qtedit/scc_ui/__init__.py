"""The user interface of Komodo IDE's source code control (scc/ and the
places, projects and views parts that show the file status), on the
backends of qtedit/scc_backends/ (git, Mercurial, Bazaar, Subversion,
CVS, Perforce, and Subversion over SSH for remote files, Komodo IDE's
remotesvn extension):

- service.py: the file status of the directories shown, checked in a
  worker thread, and the commands' worker threads;
- controller.py: a window's commands (File > Source Code Control, the
  tab, editor, Places and projects menus), the status bar's branch,
  the toolbar button, the web service, open-for-edit on save;
- commit.py, history.py, push.py, checkout.py: Komodo's dialogs;
- widget.py: the Version Control pane (Commit Changes, Project
  History, File History, Log);
- prefs_ui.py: Preferences > Source Code Control and its pages.

Komodo bugs not copied:
- Pull with Rebase pulled without rebasing (peSCC passed the flag, Pull
  ignored it).
- The web service: Bitbucket remotes were turned into
  "https://bitbucket.com/" links, ssh:// GitHub remotes and remotes
  without ".git" made no or broken links, the file link used the
  0-based cursor line, and "//" was replaced everywhere in the URL,
  breaking "https://".
- "_File" commands (Add File, History of File, ...) were enabled
  without a current file, from the Places directory's system.
- The Places menu's Checkout and Clone were never enabled outside a
  checkout (a dummy service object always looked present).
- The status bar kept the previous file's branch for a file outside
  version control.
- An untracked folder of a checkout counted as under version control.
- A conflicted file that was also edited showed the edit color.
- Default.p.kkf and VSCode.p.kkf bound cmd_SCCadd_File_File and
  cmd_SCCremove_File_File, which do not exist.
- The projects tree's Source Code Control menu never showed:
  project_places.js and peSCC fill menu_projCtxt_SCCmenu, but no
  overlay defined it.
- A message from the commit dialog's history came back without its
  lines after the first.
- Committing with git after confirming "no commit message" failed (git
  needs --allow-empty-message).
- The push dialog for a system without branch or tag pushing failed on
  rows that did not exist; a failed commit raised an error instead of
  showing the failure (commit.py, push.py).

Not ported: the project preferences' Source Code Control page
(scc-properties.xul, read-only information Places' tooltips give) and
the project wizard's SCC component (projectSccComponent), which
qtedit's project creation has no place for.
"""

from qtedit.scc_backends import base

DYNAMIC_BUTTON_ID = "scc"
_registered = False


def register_backends():
    """The six systems and remote Subversion, each once (a test may have
    put its own in)."""
    from qtedit.scc_backends import bzr, cvs, git, hg, p4, svn, svn_remote
    for module in (git, hg, bzr, svn, cvs, p4):
        name = module.__name__.rsplit(".", 1)[-1]
        if base.backend(name) is None:
            module.register()
    if base.backend(svn_remote.SvnRemoteBackend.name) is None:
        svn_remote.register()


def _controller(window):
    return window.scc_ui() if hasattr(window, "scc_ui") else None


def register_dynamic_button():
    """scc.js initDynamicButtons: "Source Code Control", shown while the
    context is under version control, with the number of changed files
    and the File menu's items."""
    from qtedit import toolbar

    def enabled(window):
        controller = _controller(window)
        return controller is not None and controller.has_context()

    def state(window):
        controller = _controller(window)
        return (controller.change_count() if controller is not None else None), "info"

    def menuitems(window):
        controller = _controller(window)
        return controller.dynamic_menuitems() if controller is not None else []
    toolbar.register_dynamic(toolbar.DynamicButton(
        DYNAMIC_BUTTON_ID, "Source Code Control", "Source Code Control", icon="scc", menuitems=menuitems,
        is_enabled=enabled, state=state, group_ordinal=300,
        menuitems_initialize=[{"label": "Checkout / Clone Repository", "command": "cmd_SCCcheckout"}]))


def ensure_registered():
    global _registered
    if _registered:
        return
    _registered = True
    from qtedit import keybindings
    from qtedit.scc_ui import controller, prefs_ui
    register_backends()
    for command, description in controller.DESCRIPTIONS.items():
        keybindings.register_description(command, description)
    prefs_ui.register()
    from qtedit.scc_ui import properties
    properties.register()
    register_dynamic_button()


_warned = False


def warn_at_startup(window, delay_ms=3000):
    """scc.js onload: warnSSHConfiguration once per session, a moment
    after the first window opened."""
    global _warned
    if _warned:
        return
    _warned = True
    from PySide6.QtCore import QTimer

    def warn():
        try:
            window.scc_ui().warn_ssh_configuration()
        except RuntimeError:  # the window is gone
            pass
    QTimer.singleShot(delay_ms, window, warn)

"""Preferences > Source Code Control with its pages per system (Komodo
IDE's pref-scc.xul, pref-scc-cvs.xul/.p.js, pref-scc-perforce.xul/.p.js,
pref-scc-svn.xul/.p.js and the git, hg and bzr overlays' pages).

Each system's page: the integration on or off, the executable (found
on PATH, or browsed for), the background status checks and their
interval, the diff options; when the tool can not be run, why, with a
link to download it and Check Again. Remote Subversion (svn over SSH
for remote files) has a page of its own.
"""

import os

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QFileDialog, QPushButton

from qtedit import dialogs

PANEL_URL = "chrome://komodo/content/pref/pref-scc.xul"
PANEL_ENTRY = {"label": "Source Code Control", "id": "sccItem", "url": PANEL_URL,
               "helptag": "prefs.html#scc"}

# (name, label, page url, executable label, download label, download url, integration label)
SYSTEMS = [
    ("cvs", "CVS", "chrome://komodo/content/pref/pref-scc-cvs.xul", "CVS executable used: ", "Download CVS",
     "http://www.nongnu.org/cvs/", "CVS Integration"),
    ("p4", "Perforce", "chrome://komodo/content/pref/pref-scc-perforce.xul", "Perforce executable used: ",
     "Download Perforce", "http://www.perforce.com/downloads/", "Perforce Integration"),
    ("svn", "Subversion", "chrome://komodo/content/pref/pref-scc-svn.xul", "SVN executable used: ",
     "Download SVN", "http://subversion.apache.org/packages.html", "SVN Integration"),
    ("git", "Git", "chrome://git/content/pref-scc-git.xul", "Git executable used: ", "Download Git",
     "http://git-scm.com/", "Git Integration"),
    ("hg", "Mercurial", "chrome://hg/content/pref-scc-hg.xul", "Mercurial executable used (hg): ",
     "Download Mercurial", "http://mercurial.selenic.com/", "Mercurial Integration"),
    ("bzr", "Bazaar", "chrome://bzr/content/pref-scc-bzr.xul", "Bazaar executable used (bzr): ",
     "Download Bazaar", "http://bazaar.canonical.com/", "Bazaar Integration"),
]
# The not-functional text names them like this (pref-scc-*.js).
REASON_NAMES = {"cvs": "CVS", "p4": "Perforce", "svn": "SVN", "git": "Git", "hg": "Mercurial", "bzr": "Bzr"}
EXECUTABLES = {"cvs": "cvs", "p4": "p4", "svn": "svn", "git": "git", "hg": "hg", "bzr": "bzr"}

DEFAULTS = {
    "donotask_show_scc_tab": False, "donotask_action_show_scc_tab": "",
    "donotask_save_on_scc": False, "donotask_action_save_on_scc": "",
    "donotask_scc_no_commit_message": False, "donotask_action_scc_no_commit_message": "",
    "donotask_p4_edit_on_save": False, "donotask_action_p4_edit_on_save": "",
    "donotask_cvs_ssh_setup_warning": False, "donotask_svn_ssh_setup_warning": False,
    "commit_message_history": [],
    "scc_commit_max_files": 250, "scc_history_widget_limit": 25,
    "p4_diff_type": "komododiff", "externaldiff": "p4diff",
}
for _name, *_rest in SYSTEMS:
    DEFAULTS.update({_name + "Enabled": True, _name + "Executable": "", _name + "BackgroundCheck": True,
                     _name + "BackgroundMinutes": 15, _name + "DiffOptions": "",
                     _name + "_uses_externaldiff": False, _name + "Recursive": False})
DEFAULTS["cvsDiffOptions"] = "-u"
DEFAULTS["p4BackgroundCheck"] = False
DEFAULTS["p4DiffOptions"] = "u"

# Remote Subversion (Komodo IDE's remotesvn extension,
# koSvnRemoteFileChecker._ensurePrefsExist; svnremoteDiffOptions is
# qtedit's). Its options dialog (remotesvn_options.xul) was a copy of
# another extension's and set nothing of it: the page below has its prefs.
REMOTE_SVN_URL = "chrome://remotesvn/content/remotesvn_options.xul"
REMOTE_SVN_PREFS = {
    "svnremoteEnabled": True, "svnremoteExecutable": "svn", "svnremoteBackgroundCheck": True,
    "svnremoteBackgroundMinutes": 15, "svnremoteRecursive": False, "svnremoteDiffOptions": "",
}
DEFAULTS.update(REMOTE_SVN_PREFS)

PREFS = sorted(set(DEFAULTS) - {"commit_message_history", "scc_commit_max_files", "scc_history_widget_limit"}
               | {"diffDisplayStyle"})


def _el(tag, attrs=None, children=None, text=None):
    node = {"tag": tag, "attrs": dict(attrs or {})}
    if children:
        node["children"] = children
    if text is not None:
        node["text"] = text
    return node


def _menulist(element_id, items, prefstrings=None):
    attrs = {"id": element_id, "pref": "true", "prefattribute": "data"}
    if prefstrings:
        attrs["prefstrings"] = prefstrings
    return _el("menulist", attrs, [_el("menupopup", children=[
        _el("menuitem", {"data": data, "label": label}) for data, label in items])])


ASK_YES_NO = [("false,", "Ask me each time"), ("true,Yes", "Yes"), ("true,No", "No")]


def main_node():
    """pref-scc.xul."""
    return _el("window", {"id": "scc-prefs-window", "orient": "vertical"}, [
        _el("vbox", {"id": "scc-prefs-vbox", "flex": "1", "class": "autoscroll"}, [
            _el("groupbox", {"orient": "vertical"}, [
                _el("caption", {"label": "General"}),
                _el("hbox", {"align": "center"}, [
                    _el("label", {"value": "Show SCC Output on commands:"}),
                    _menulist("show_scc_tab", ASK_YES_NO, "donotask_show_scc_tab,donotask_action_show_scc_tab"),
                ]),
            ]),
            _el("groupbox", {"orient": "vertical"}, [
                _el("caption", {"label": "Source Code Control Actions"}),
                _el("label", {"value": "When executing a Source Code Control command:"}),
                _el("hbox", {"align": "center"}, [
                    _menulist("save_on_scc", [("false,", "Ask me what files to save"),
                                              ("true,All", "Save all modified files"),
                                              ("true,None", "Save no files")],
                              "donotask_save_on_scc,donotask_action_save_on_scc"),
                ]),
            ]),
            _el("groupbox", {"orient": "vertical"}, [
                _el("caption", {"label": "Diff Display Style"}),
                _el("hbox", {"align": "center"}, [
                    _el("label", {"value": "Method used to display 'diff' output:"}),
                    _menulist("diffDisplayStyle", [("tab", "Open editor tab"), ("diffwin", "Create new window")]),
                ]),
            ]),
        ]),
    ])


def system_node(name, executable_label, download_label, integration_label):
    """pref-scc-<system>.xul."""
    functional = [
        _el("checkbox", {"id": name + "BackgroundCheck", "pref": "true",
                         "label": "Check for status changes from outside of Komodo"}),
        _el("vbox", {"style": "padding-left: 20px;"}, [
            _el("hbox", {"align": "center"}, [
                _el("label", {"value": "Check every "}),
                _el("textbox", {"id": name + "BackgroundMinutes", "pref": "true", "size": "3"}),
                _el("label", {"value": " minutes"}),
            ]),
        ] + ([_el("checkbox", {"id": name + "Recursive", "pref": "true", "label": "Do recursive status checks"})]
             if name in ("cvs", "p4") else [])),
        _el("separator", {"class": "thin"}),
    ]
    if name == "p4":
        functional += [
            _el("radiogroup", {"id": "p4_diff_type", "pref": "true", "prefattribute": "value",
                               "orient": "vertical"}, [
                _el("hbox", {"align": "center"}, [
                    _el("radio", {"id": "komododiff", "value": "komododiff", "label": "Show diff in Komodo"}),
                    _menulist("p4DiffOptions", [("", "Default"), ("u", "Unified (-du)"), ("n", "RCS (-dn)"),
                                                ("c", "Context (-dc)"), ("s", "Summary (-ds)")]),
                ]),
                _el("hbox", {"align": "center"}, [
                    _el("radio", {"id": "externaldiffchoice", "value": "externaldiffchoice",
                                  "label": "Use external diff tool"}),
                    _el("textbox", {"id": "externaldiff", "pref": "true", "size": "20"}),
                ]),
            ]),
            _el("separator", {}),
            _el("label", {"value": "Automatically open files for edit before save:"}),
            _el("hbox", {}, [_menulist("p4_edit_on_save", ASK_YES_NO,
                                       "donotask_p4_edit_on_save,donotask_action_p4_edit_on_save")]),
        ]
    else:
        functional += [
            _el("hbox", {"align": "center"}, [
                _el("label", {"value": "Diff options"}),
                _el("textbox", {"id": name + "DiffOptions", "pref": "true", "flex": "1"}),
            ]),
            _el("checkbox", {"id": name + "_uses_externaldiff", "pref": "true",
                             "label": "Uses an external diff tool",
                             "tooltiptext": "When enabled, Komodo will not display it's normal diff window."}),
        ]
        if name in ("cvs", "svn"):
            variable = "CVS_RSH" if name == "cvs" else "SVN_SSH"
            functional.append(_el("checkbox", {
                "id": f"donotask_{name}_ssh_setup_warning", "pref": "true",
                "label": f"Do not warn about {name.upper()} external protocols ({variable}) at startup."}))
    return _el("window", {"id": f"scc-{name}-prefs-window", "orient": "vertical"}, [
        _el("vbox", {"id": f"scc-{name}-prefs-vbox", "flex": "1", "class": "autoscroll"}, [
            _el("groupbox", {"orient": "vertical"}, [
                _el("checkbox", {"id": name + "Enabled", "pref": "true", "label": integration_label}),
                _el("label", {"value": executable_label}),
                _el("hbox", {}, [
                    _menulist(name + "Executable", [("", "Find on Path")]),
                    _el("button", {"id": name + "_browse", "label": "Browse..."}),
                ]),
                _el("separator", {"class": "thin"}),
                _el("deck", {"id": name + "Deck"}, [
                    _el("vbox", {"id": name + "_functional_vbox"}, functional),
                    _el("vbox", {"id": name + "_not_functional_vbox"}, [
                        _el("description", {"id": name + "NotFunctional", "style": "font-weight: bold;"}, text=""),
                        _el("hbox", {"pack": "center"}, [
                            _el("button", {"id": name + "_download", "label": download_label}),
                            _el("button", {"id": name + "_check_again", "label": "Check Again"}),
                        ]),
                    ]),
                ]),
            ]),
        ]),
    ])


def remote_svn_node():
    """Preferences > Source Code Control > Remote Subversion."""
    name = "svnremote"
    return _el("window", {"id": "scc-svnremote-prefs-window", "orient": "vertical"}, [
        _el("vbox", {"id": "scc-svnremote-prefs-vbox", "flex": "1", "class": "autoscroll"}, [
            _el("groupbox", {"orient": "vertical"}, [
                _el("checkbox", {"id": name + "Enabled", "pref": "true", "label": "Remote SVN Integration"}),
                _el("description", {"id": "svnremoteDescription"},
                    text="Subversion for files opened over SFTP or SCP: svn runs on the server, in the "
                         "working copy there."),
                _el("description", {"id": name + "NotFunctional", "style": "font-weight: bold;",
                                    "collapsed": "true"}, text=""),
                _el("hbox", {"align": "center"}, [
                    _el("label", {"value": "SVN command on the server: "}),
                    _el("textbox", {"id": name + "Executable", "pref": "true", "flex": "1"}),
                ]),
                _el("separator", {"class": "thin"}),
                _el("checkbox", {"id": name + "BackgroundCheck", "pref": "true",
                                 "label": "Check for status changes from outside of Komodo"}),
                _el("vbox", {"style": "padding-left: 20px;"}, [
                    _el("hbox", {"align": "center"}, [
                        _el("label", {"value": "Check every "}),
                        _el("textbox", {"id": name + "BackgroundMinutes", "pref": "true", "size": "3"}),
                        _el("label", {"value": " minutes"}),
                    ]),
                    _el("checkbox", {"id": name + "Recursive", "pref": "true", "label": "Do recursive status checks"}),
                ]),
                _el("separator", {"class": "thin"}),
                _el("hbox", {"align": "center"}, [
                    _el("label", {"value": "Diff options"}),
                    _el("textbox", {"id": name + "DiffOptions", "pref": "true", "flex": "1"}),
                ]),
            ]),
        ]),
    ])


class RemoteSvnPanelScript(QObject):
    """The Remote Subversion page: the controls follow the integration
    and background check boxes; without SSH support (paramiko) it says
    why the integration is off."""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self._hooked = False

    def e(self, element_id):
        return self.panel.elements.get(element_id)

    def loaded(self):
        if not self._hooked:
            self._hooked = True
            for suffix in ("Enabled", "BackgroundCheck"):
                box = self.e("svnremote" + suffix)
                if box is not None:
                    box.toggled.connect(lambda _on: self.update_enabled())
        self.update_not_functional()
        self.update_enabled()

    @staticmethod
    def is_functional():
        from qtedit.scc_backends import base
        backend = base.backend("svn_remote")
        if backend is None:
            from qtedit.scc_backends.svn_remote import SvnRemoteBackend
            backend = SvnRemoteBackend()
        return backend.is_functional, backend.reason_not_functional

    def update_not_functional(self):
        functional, reason = self.is_functional()
        label = self.e("svnremoteNotFunctional")
        enabled = self.e("svnremoteEnabled")
        if enabled is not None:
            enabled.setEnabled(functional)
        if label is not None:
            label.setVisible(not functional)
            if not functional:
                label.setText(f"Remote SVN integration has been disabled in Komodo because {reason}.")

    def update_enabled(self):
        enabled_box = self.e("svnremoteEnabled")
        on = enabled_box is None or (enabled_box.isChecked() and enabled_box.isEnabled())
        for suffix in ("Executable", "BackgroundCheck", "Recursive", "DiffOptions"):
            widget = self.e("svnremote" + suffix)
            if widget is not None:
                widget.setEnabled(on)
        background = self.e("svnremoteBackgroundCheck")
        minutes = self.e("svnremoteBackgroundMinutes")
        if minutes is not None:
            minutes.setEnabled(on and (background is None or background.isChecked()))

    def applied(self):
        from qtedit.scc_ui.service import service
        service().invalidate()


class SystemPanelScript(QObject):
    """pref-scc-<system>.js: the executables, the enabled states and the
    not-functional page."""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        url = getattr(panel, "url", "")
        self.system = next(s for s in SYSTEMS if s[2] == url or os.path.basename(s[2]) == os.path.basename(url))
        self.name = self.system[0]
        self._hooked = False
        self._startup = True

    def e(self, suffix):
        return self.panel.elements.get(suffix)

    def _binding(self, widget):
        return next((b for b in self.panel.bindings if b.widget is widget), None)

    def loaded(self):
        name = self.name
        combo = self.e(name + "Executable")
        prefs = self.panel.prefs
        if combo is not None:
            from qtedit import which
            from qtedit.scc_backends import base
            try:
                found = list(which.whichall(EXECUTABLES[name],
                                            path=base.user_env().get("PATH", "").split(os.pathsep)))
            except Exception:
                found = []
            configured = (prefs.get(name + "Executable") or "") if prefs is not None else ""
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("Find on Path", "")
            for exe in found:
                combo.addItem(exe, exe)
            if configured and configured not in found:
                combo.addItem(configured, configured)
            combo.blockSignals(False)
            binding = self._binding(combo)
            if binding is not None:
                binding.load(prefs)
        if not self._hooked:
            self._hooked = True
            self._hook()
        self._startup = True
        self.update_not_functional()
        self.update_enabled()
        self._startup = False

    def _button(self, element_id, slot):
        button = self.e(element_id)
        if isinstance(button, QPushButton):
            button.setEnabled(True)
            button.setToolTip("")
            button.clicked.connect(slot)

    def _hook(self):
        name = self.name
        self._button(name + "_browse", self.browse)
        self._button(name + "_download", self.download)
        self._button(name + "_check_again", self.check_again)
        for suffix in ("Enabled", "BackgroundCheck"):
            box = self.e(name + suffix)
            if box is not None:
                box.toggled.connect(lambda _on: self.update_enabled())
        combo = self.e(name + "Executable")
        if combo is not None:
            combo.currentIndexChanged.connect(lambda _i: self.check_again())
        if name == "p4":
            for radio_id in ("komododiff", "externaldiffchoice"):
                radio = self.e(radio_id)
                if radio is not None:
                    radio.toggled.connect(lambda _on: self.update_diff_type())

    def _backend(self):
        from qtedit.scc_backends import base
        return base.backend(self.name)

    def _chosen_executable(self):
        combo = self.e(self.name + "Executable")
        return (combo.currentData() or "") if combo is not None else ""

    def is_functional(self):
        """The tool the page names can be run: (ok, reason)."""
        backend = self._backend()
        executable = self._chosen_executable() or (backend.find_executable(EXECUTABLES[self.name])
                                                   if backend is not None else None)
        if executable and os.path.exists(executable):
            return True, ""
        return False, f"no {self.name} executable could be found"

    def update_not_functional(self):
        """UpdateNotFunctionalUI: the deck's page and the reason."""
        functional, reason = self.is_functional()
        deck = self.e(self.name + "Deck")
        enabled = self.e(self.name + "Enabled")
        if deck is not None:
            deck.setCurrentIndex(0 if functional else 1)
        if enabled is not None:
            enabled.setEnabled(functional)
        label = self.e(self.name + "NotFunctional")
        if label is not None and not functional:
            label.setText(f"{REASON_NAMES[self.name]} integration has been disabled in Komodo because {reason}. "
                          f"Visit the following site for more information on {REASON_NAMES[self.name]}.")

    def update_enabled(self):
        """UpdateEnabledUI and UpdateBackgroundEnabledUI."""
        name = self.name
        enabled_box = self.e(name + "Enabled")
        on = enabled_box is None or enabled_box.isChecked()
        for suffix in ("BackgroundCheck", "DiffOptions", "Recursive", "_uses_externaldiff"):
            widget = self.e(name + suffix)
            if widget is not None:
                widget.setEnabled(on)
        background = self.e(name + "BackgroundCheck")
        minutes = self.e(name + "BackgroundMinutes")
        if minutes is not None:
            minutes.setEnabled(on and (background is None or background.isChecked()))
        if name == "p4":
            for element_id in ("komododiff", "externaldiffchoice", "p4_edit_on_save"):
                widget = self.e(element_id)
                if widget is not None:
                    widget.setEnabled(on)
            self.update_diff_type()
        if name in ("cvs", "svn") and not self._startup and on:
            self.warn_about_ssh()

    def update_diff_type(self):
        komodo = self.e("komododiff")
        enabled_box = self.e("p4Enabled")
        on = enabled_box is None or enabled_box.isChecked()
        internal = komodo is not None and komodo.isChecked()
        for element_id, wanted in (("p4DiffOptions", internal), ("externaldiff", not internal)):
            widget = self.e(element_id)
            if widget is not None:
                widget.setEnabled(on and wanted)

    def warn_about_ssh(self):
        """doSCCWarnAboutSSH: turning CVS or SVN on with CVS_RSH/SVN_SSH set."""
        from qtedit import environ
        from qtedit.scc_ui.controller import SSH_WARNINGS
        name, variable, title, pref, _topic, message = next(w for w in SSH_WARNINGS if w[0] == self.name)
        value = environ.user_environment().get(variable)
        background = self.e(name + "BackgroundCheck")
        donotask = self.e(f"donotask_{name}_ssh_setup_warning")
        if not value or (background is not None and not background.isChecked()) or \
                (donotask is not None and donotask.isChecked()):
            return
        answer = dialogs.custom_buttons(self.panel.prefs, message.format(value),
                                        ["Disable", "Disable and Tell Me More", "Keep Enabled"], "Disable",
                                        title=title, parent=self.panel)
        if answer != "Keep Enabled":
            if answer == "Disable and Tell Me More":
                from qtedit import help_menu
                help_menu.open_help(_topic)
            box = self.e(name + "Enabled")
            if box is not None:
                box.setChecked(False)

    @staticmethod
    def pick_executable(parent, start):
        path, _ = QFileDialog.getOpenFileName(parent, "Select Executable", start or "")
        return path

    def browse(self):
        combo = self.e(self.name + "Executable")
        if combo is None:
            return
        path = self.pick_executable(self.panel, self._chosen_executable())
        if not path:
            return
        index = combo.findData(path)
        if index < 0:
            combo.addItem(path, path)
            index = combo.count() - 1
        combo.setCurrentIndex(index)

    def download(self):
        from qtedit import help_menu
        help_menu.open_url(self.system[5])

    def check_again(self):
        self.update_not_functional()
        self.update_enabled()

    def applied(self):
        """The systems' prefs changed: the status is checked again."""
        from qtedit.scc_ui.service import service
        service().invalidate()


def register():
    from qtedit import prefs as prefs_module, prefs_panels
    for name, value in DEFAULTS.items():
        prefs_module.DEFAULT_PREFS.setdefault(name, value)
    entry = dict(PANEL_ENTRY)
    entry["children"] = [{"label": label, "id": f"scc{name.capitalize()}Item", "url": url}
                         for name, label, url, *_rest in SYSTEMS]
    entry["children"].append({"label": "Remote Subversion", "id": "sccSvnremoteItem", "url": REMOTE_SVN_URL})
    prefs_panels.register_panel(entry, main_node(), after="serversItem")
    ui = prefs_panels.load_ui()
    for name, _label, url, executable_label, download_label, _download, integration in SYSTEMS:
        prefs_panels.REGISTERED_URLS.add(url)
        ui["panels"][url] = system_node(name, executable_label, download_label, integration)
        prefs_panels.PANEL_SCRIPTS[os.path.basename(url)] = SystemPanelScript
    prefs_panels.REGISTERED_URLS.add(REMOTE_SVN_URL)
    ui["panels"][REMOTE_SVN_URL] = remote_svn_node()
    prefs_panels.PANEL_SCRIPTS[os.path.basename(REMOTE_SVN_URL)] = RemoteSvnPanelScript
    prefs_panels.SUPPORTED_PREFS.update(PREFS)
    prefs_panels.SUPPORTED_PREFS.update(name + suffix for name, *_r in SYSTEMS
                                        for suffix in ("Enabled", "Executable", "BackgroundCheck",
                                                       "BackgroundMinutes", "DiffOptions", "_uses_externaldiff",
                                                       "Recursive"))

"""Komodo IDE's Tcl Dev Kit integration (modules/tcldevkit).

Tools > Tcl Dev Kit launches the TDK's tools while they are installed:
TclApp and TclCompiler (with -gui and the current Tcl file's
<name>.tclapp / <name>.tclcompiler or <name>.tpj project file when there
is one), TclSvc (Windows only, hidden elsewhere as in Komodo), TclXref,
TclVFSE, TclInspector, and the Tcl Package Editor (with the file's
<name>.tclpe, <name>.tap or teapot.txt, else the file itself when it is
a .tcl, .tm, .zip, .exe or .kit). TDK Community, TDK Email Lists and
TDK Bug Database open ActiveState's pages. The toolbar's Tcl Dev Kit
button (in the tools group) has the same items; it is shown by default
while a TDK is installed. Preferences > Languages > TDK (prefs_ui.py)
chooses the installation; see info.py for how it is found.

The tools are started on their own (Komodo's "no console"), without a
shell, so file names reach them unchanged.

Not ported: _runApp (a tool with the current file and its project
file), which no command used.

Komodo bugs not copied:
- Tools > Tcl Dev Kit labelled TclXref "TclCtrl" and TclVFSE "TclTray"
  (the toolbar's items had the right names);
- the commands went through interpolation, so a "%" in a path was taken
  for a code, and an argument was quoted only when it had a space;
- at every start the toolbar button was shown or hidden by whether a TDK
  is installed, overriding View > Toolbars > Customize; that is now the
  button's default and the user's choice wins;
- the "Komodo must be restarted" note of the prefs page's download link
  was wrong: the page looks for installations each time it opens.
"""
from qtedit.perldevkit.info import WINDOWS
from qtedit.tcldevkit import info as tdk_info

CMD_TCLAPP = "cmd_tdkLaunchTclApp"
CMD_TCLCOMPILER = "cmd_tdkLaunchTclCompiler"
CMD_TCLSVC = "cmd_tdkLaunchTclSvc"
CMD_TCLXREF = "cmd_tdkLaunchTclXref"
CMD_TCLVFSE = "cmd_tdkLaunchTclVFSE"
CMD_TCLINSPECTOR = "cmd_tdkLaunchTclInspector"
CMD_TCLPE = "cmd_tdkLaunchTclPE"
CMD_COMMUNITY = "cmd_tdkCommunity"
CMD_MAILINGLIST = "cmd_tdkMailinglist"
CMD_BUGS = "cmd_tdkBugs"

APPS = {
    CMD_TCLAPP: "tclapp",
    CMD_TCLCOMPILER: "tclcompiler",
    CMD_TCLSVC: "tclsvc",
    CMD_TCLXREF: "tclxref",
    CMD_TCLVFSE: "tclvfse",
    CMD_TCLINSPECTOR: "tclinspector",
    CMD_TCLPE: "tclpe",
}
RESOURCES = {
    CMD_BUGS: "http://bugs.activestate.com/query.cgi?format=specific&product=TclDevKit",
    CMD_COMMUNITY: "http://community.activestate.com/products/TclDevKit",
    CMD_MAILINGLIST: "http://code.activestate.com/lists/tdk/",
}
URL = "http://www.activestate.com/tcl-dev-kit"

# overlay.xul's #popup_tdk and #tb_tdkTclMenuPopup: (command, menu id,
# menu label, toolbar item id, toolbar label, Windows only). Their images
# (tcldevkit.css) don't show: Komodo 12's skin collapses the icons of
# menu items (global.css .menu-iconic-left).
ITEMS = [
    (CMD_TCLAPP, "menu_tdkTclApp", "TclApp", "tb_tdkTclApp", "Run TclApp", False),
    (CMD_TCLCOMPILER, "menu_tdkTclCompiler", "TclCompiler", "tb_tdkTclCompiler", "Run TclCompiler", False),
    (CMD_TCLSVC, "menu_tdkTclSvc", "TclSvc", "tb_tdkTclSvc", "Run TclSvc", True),
    (CMD_TCLXREF, "menu_tdkTclXref", "TclXref", "tb_tdkTclXref", "Run TclXref", False),
    (CMD_TCLVFSE, "menu_tdkTclVFSE", "TclVFSE", "tb_tdkTclVFSE", "Run TclVFSE", False),
    (CMD_TCLINSPECTOR, "menu_tdkTclInspector", "TclInspector", "tb_tdkTclInspector", "Run TclInspector", False),
    (CMD_TCLPE, "menu_tdkTclPE", "Tcl Package Editor", "tb_tdkTclPE", "Run Tcl Package Editor", False),
    (CMD_COMMUNITY, "menu_tdkCommunity", "TDK Community", "tb_tdkCommunity", "TDK Community", False),
    (CMD_MAILINGLIST, "menu_tdkMailinglist", "TDK Email Lists", "tb_tdkMailinglist", "TDK Email Lists", False),
    (CMD_BUGS, "menu_tdkBugs", "TDK Bug Database", "tb_tdkBugs", "TDK Bug Database", False),
]
DESCRIPTIONS = {
    CMD_TCLAPP: "TDK: Launch TclApp",
    CMD_TCLCOMPILER: "TDK: Launch TclCompiler",
    CMD_TCLSVC: "TDK: Launch TclSvc",
    CMD_TCLXREF: "TDK: Launch TclXref",
    CMD_TCLVFSE: "TDK: Launch TclVFSE",
    CMD_TCLINSPECTOR: "TDK: Launch TclInspector",
    CMD_TCLPE: "TDK: Launch Tcl Package Editor",
    CMD_COMMUNITY: "TDK Community",
    CMD_MAILINGLIST: "TDK Email Lists",
    CMD_BUGS: "TDK Bug Database",
}

MENU_ID = "menu_tdk"
POPUP_ID = "popup_tdk"
MENU_ANCHOR = "menu_watchThread"  # insertbefore
TOOLBAR_BUTTON_ID = "tb_tdkTclMenu"
TOOLBAR_ANCHOR = "openDocs"  # after the Perl Dev Kit's, before the DevDocs add-on's button
TOOLBAR_GLYPH = ".icon-quill4:before"  # .tcl-toolbar-icon > .box-inherit { .icon-quill4() }


# -- the menus ----------------------------------------------------------------------------

def menu_node():
    """Tools > Tcl Dev Kit as a menus.json node."""
    children = []
    for command, menu_id, label, _tb_id, _tb_label, windows_only in ITEMS:
        node = {"type": "menuitem", "id": menu_id, "label": label, "command": command, "children": []}
        if windows_only and not WINDOWS:
            node["hidden"] = True
        children.append(node)
    return {"type": "menu", "id": MENU_ID, "label": "Tcl Dev Kit", "popup_id": POPUP_ID, "children": children}


def insert_menu(nodes):
    """menus.json's menubar with Tools > Tcl Dev Kit before Watch File."""
    def walk(children):
        result = []
        for child in children:
            if child.get("id") == MENU_ANCHOR:
                result.append(menu_node())
            if child.get("children"):
                child = dict(child, children=walk(child["children"]))
            result.append(child)
        return result
    return walk(nodes)


# -- the toolbar --------------------------------------------------------------------------

def toolbar_button():
    from qtedit import toolbar
    return toolbar.Button(TOOLBAR_BUTTON_ID, None, TOOLBAR_GLYPH, "Tcl Dev Kit", "Tcl Dev Kit",
                          hidden=True, kind="menu")


def ensure_toolbar_button():
    """overlay.xul's #tb_tdkTclMenu in #toolsToolbarGroup."""
    from qtedit import toolbar
    if toolbar.find_button(TOOLBAR_BUTTON_ID) is None:
        toolbar.add_button(toolbar_button(), before=TOOLBAR_ANCHOR)


def fill_toolbar_menu(menu, commands):
    """#tb_tdkTclMenuPopup, with the commands' state of the moment."""
    for command_id, _menu_id, _label, tb_id, tb_label, windows_only in ITEMS:
        if windows_only and not WINDOWS:
            continue
        action = menu.addAction(tb_label)
        action.setObjectName(tb_id)
        command = commands.get(command_id)
        action.setEnabled(command is not None and (command.enabled is None or bool(command.enabled())))
        if command is not None:
            action.triggered.connect(lambda _c=False, c=command: c.run())


def update_toolbar_visibility(window=None, prefs=None):
    """UpdateToolbarVisibility: the button shows by default while a TDK
    is installed; tdk_installed records whether one is."""
    from qtedit import toolbar
    from qtedit.prefs import get_global_prefs
    prefs = prefs or get_global_prefs()
    available = bool(tdk_info.info().location())
    found = toolbar.find_button(TOOLBAR_BUTTON_ID)
    if found is not None:
        found[1].hidden = not available
    if prefs.get(tdk_info.INSTALLED_PREF) != available:
        prefs.set(tdk_info.INSTALLED_PREF, available)
    bar = getattr(window, "_toolbar", None) if window is not None else None
    if bar is not None:
        bar.apply_prefs()
    return available


# -- wiring -------------------------------------------------------------------------------

_registered = False


def ensure_registered():
    global _registered
    if _registered:
        return
    _registered = True
    from qtedit import keybindings, prefs
    from qtedit.tcldevkit import prefs_ui
    for command, description in DESCRIPTIONS.items():
        keybindings.register_description(command, description)
    prefs.DEFAULT_PREFS.setdefault(tdk_info.LOCATION_PREF, "")
    prefs.DEFAULT_PREFS.setdefault(tdk_info.INSTALLED_PREF, False)
    ensure_toolbar_button()
    prefs_ui.register_panel()


def pref_changed(window, name):
    """observe(): tdkLocation changed."""
    if name != tdk_info.LOCATION_PREF:
        return False
    tdk_info.location_pref_changed()
    update_toolbar_visibility(window)
    return True


def controller(window):
    from qtedit.tcldevkit.launcher import TDKController
    existing = getattr(window, "_tdk_controller", None)
    if existing is None:
        existing = TDKController(window)
        window._tdk_controller = existing
    return existing


def commands(window):
    from qtedit.menus import Command
    tdk = controller(window)
    return {command_id: Command(lambda c=command_id: tdk.do(c), enabled=lambda c=command_id: tdk.is_enabled(c))
            for command_id, *_rest in ITEMS}

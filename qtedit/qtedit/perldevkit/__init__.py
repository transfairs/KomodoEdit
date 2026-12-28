"""Komodo IDE's Perl Dev Kit integration (modules/perldevkit) and its
Build Standalone Perl Application dialog (modules/perlapp).

Tools > Perl Dev Kit launches the PDK's tools: PerlApp, PerlSvc,
PerlCtrl, PerlTray and PerlNET (plc) with the current Perl file (and
its <name>.<tool> project file when there is one), PerlCov, the
VBScript Converter and the Filter Builder from the Productivity
installation. PerlSvc, PerlCtrl, PerlTray, PerlNET and the VBScript
Converter exist on Windows only and are hidden elsewhere, as in Komodo.
The toolbar's Perl Dev Kit button (in the tools group) has the same
items; it is shown by default while a PDK is installed.

Tools > Build Standalone Perl Application opens the PerlApp dialog of
the PDKs before 6 (perlapp.py, perlapp_dialog.py). Preferences >
Languages > Perl > PDK (prefs_ui.py) chooses the installations; see
info.py for how they are found.

The tools are run without a shell (an argument list), so file names
with spaces, quotes or "%" reach them unchanged. While Komodo listens
for debugging connections and a Perl DBGP library is known
(perl_dbgp_dir), PerlApp and its siblings get PAI_OPT=--debug
"Komodo:host:port:dir" for debugging the built program, as Komodo did.
The library is the Perl debugger's (debugger/perl.py): the folder in
Preferences > Languages > Perl > Perl Debugger Library, else the CPAN
module Devel::Debug::DBGp as the Perl interpreter finds it; without
one, the tools run without PAI_OPT.

Not ported: PDKItemsController._runPAI (launching through PAI with
--packer), which nothing in Komodo called, and the --debug/--lib
options of _getOptions without PAI_OPT, which no command used either.

Komodo bugs not copied:
- an argument was quoted only when it had a space and only its first
  double quote was escaped; the TDK's and PerlApp's commands also went
  through interpolation, so a "%" in a path was taken for a code;
- PerlCov was enabled when the Deployment installation had it but run
  from the Productivity one; both use the Productivity installation;
- the menu and toolbar items of an untitled buffer failed (koDoc.file
  was missing) instead of being disabled or running without a file;
- each info only forgot its location when its own pref changed, though
  it falls back to the other one; the toolbar button only followed
  pdkLocation; both follow either pref now;
- the same installation was listed twice when both perlapp and perlfb
  were found in it;
- at every start the toolbar button was shown or hidden by whether a PDK
  is installed, overriding View > Toolbars > Customize; that is now the
  button's default and the user's choice wins;
- the "Komodo must be restarted" note of the prefs page's download link
  was wrong: the page looks for installations each time it opens;
- hasLicense showed "This feature requires that you have Perl on your
  PATH" and carried on, failing silently later; it stops there now.
See perlapp.py and perlapp_dialog.py for the PerlApp dialog's.
"""
import logging

from qtedit.perldevkit import info as pdk_info

log = logging.getLogger("qtedit.perldevkit")

WINDOWS = pdk_info.WINDOWS

CMD_PERLAPP = "cmd_pdkLaunchPerlApp"
CMD_PERLCOV = "cmd_pdkLaunchPerlCov"
CMD_PERLSVC = "cmd_pdkLaunchPerlSvc"
CMD_PERLCTRL = "cmd_pdkLaunchPerlCtrl"
CMD_PERLTRAY = "cmd_pdkLaunchPerlTray"
CMD_VBSCONVERTER = "cmd_pdkLaunchVBScriptConverter"
CMD_FILTERBUILDER = "cmd_pdkLaunchFilterBuilder"
CMD_PERLNET = "cmd_pdkLaunchPerlNET"
CMD_BUILD_PERLAPP = "cmd_toolsBuildPerlAppCommand"  # modules/perlapp

# overlay.xul's #popup_pdk and #tb_pdkPerlMenuPopup: (command, menu id,
# menu label, toolbar item id, toolbar label, Windows only). Their images
# (perldevkit.css) don't show: Komodo 12's skin collapses the icons of
# menu items (global.css .menu-iconic-left).
ITEMS = [
    (CMD_PERLAPP, "menu_pdkPerlApp", "PerlApp", "tb_pdkPerlApp", "Run PerlApp", False),
    (CMD_PERLCOV, "menu_pdkPerlCov", "PerlCov", "tb_pdkPerlCov", "Run PerlCov", False),
    (CMD_PERLSVC, "menu_pdkPerlSvc", "PerlSvc", "tb_pdkPerlSvc", "Run PerlSvc", True),
    (CMD_PERLCTRL, "menu_pdkPerlCtrl", "PerlCtrl", "tb_pdkPerlCtrl", "Run PerlCtrl", True),
    (CMD_PERLTRAY, "menu_pdkPerlTray", "PerlTray", "tb_pdkPerlTray", "Run PerlTray", True),
    (CMD_VBSCONVERTER, "menu_pdkPerlVBConverter", "VBScript Converter", "tb_pdkPerlVBConverter",
     "Run VBScript Converter", True),
    (CMD_FILTERBUILDER, "menu_pdkPerlFilterBuilder", "Filter Builder", "tb_pdkPerlFilterBuilder",
     "Run Filter Builder", False),
    (CMD_PERLNET, "menu_pdkPerlNET", "PerlNET", "tb_pdkPerlNET", "Run PerlNET", True),
]
DESCRIPTIONS = {
    CMD_PERLAPP: "PDK: Launch PerlApp",
    CMD_PERLCOV: "PDK: Launch PerlCov",
    CMD_PERLSVC: "PDK: Launch PerlSvc",
    CMD_PERLCTRL: "PDK: Launch PerlCtrl",
    CMD_PERLTRAY: "PDK: Launch PerlTray",
    CMD_VBSCONVERTER: "PDK: Launch VBScript Converter",
    CMD_FILTERBUILDER: "PDK: Launch Filter Builder",
    CMD_PERLNET: "PDK: Launch PerlNET",
    CMD_BUILD_PERLAPP: "Tools: Build Standalone Perl Application...",
}

MENU_ID = "menu_pdk"
POPUP_ID = "popup_pdk"
MENU_ANCHOR = "menu_watchThread"  # insertbefore
TOOLS_MENU_ID = "menu_tools"
BUILD_MENU_ITEM = {"type": "menuitem", "id": "menu_toolsBuildPerlAppCommand",
                   "label": "Build Standalone Perl Application", "accesskey": "B",
                   "command": CMD_BUILD_PERLAPP, "children": []}

TOOLBAR_BUTTON_ID = "tb_pdkPerlMenu"
TOOLBAR_ANCHOR = "openDocs"  # appended to toolsToolbarGroup, before the DevDocs add-on's button
TOOLBAR_GLYPH = ".icon-perl:before"  # .perl-toolbar-icon > .box-inherit { .icon-perl() }

URL = "http://www.activestate.com/perl-dev-kit"


# -- the menus ----------------------------------------------------------------------------

def menu_node():
    """Tools > Perl Dev Kit as a menus.json node."""
    children = []
    for command, menu_id, label, _tb_id, _tb_label, windows_only in ITEMS:
        node = {"type": "menuitem", "id": menu_id, "label": label, "command": command, "children": []}
        if windows_only and not WINDOWS:
            node["hidden"] = True
        children.append(node)
    return {"type": "menu", "id": MENU_ID, "label": "Perl Dev Kit", "popup_id": POPUP_ID, "children": children}


def insert_menu(nodes):
    """menus.json's menubar with Tools > Perl Dev Kit before Watch File
    and Build Standalone Perl Application at the end of Tools."""
    def walk(children):
        result = []
        for child in children:
            if child.get("id") == MENU_ANCHOR:
                result.append(menu_node())
            if child.get("children"):
                child = dict(child, children=walk(child["children"]))
                if child.get("id") == TOOLS_MENU_ID:
                    child["children"] = child["children"] + [dict(BUILD_MENU_ITEM)]
            result.append(child)
        return result
    return walk(nodes)


# -- the toolbar --------------------------------------------------------------------------

def toolbar_button():
    from qtedit import toolbar
    return toolbar.Button(TOOLBAR_BUTTON_ID, None, TOOLBAR_GLYPH, "Perl Dev Kit", "Perl Dev Kit",
                          hidden=True, kind="menu")


def ensure_toolbar_button():
    """overlay.xul's #tb_pdkPerlMenu in #toolsToolbarGroup."""
    from qtedit import toolbar
    if toolbar.find_button(TOOLBAR_BUTTON_ID) is None:
        toolbar.add_button(toolbar_button(), before=TOOLBAR_ANCHOR)


def fill_toolbar_menu(menu, commands):
    """#tb_pdkPerlMenuPopup, with the commands' state of the moment."""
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
    """UpdateToolbarVisibility: the button shows by default while a PDK
    is installed; pdk_installed records whether one is."""
    from qtedit import toolbar
    from qtedit.prefs import get_global_prefs
    prefs = prefs or get_global_prefs()
    available = bool(pdk_info.info().location())
    found = toolbar.find_button(TOOLBAR_BUTTON_ID)
    if found is not None:
        found[1].hidden = not available
    if prefs.get(pdk_info.INSTALLED_PREF) != available:
        prefs.set(pdk_info.INSTALLED_PREF, available)
    bar = getattr(window, "_toolbar", None) if window is not None else None
    if bar is not None:
        bar.apply_prefs()
    return available


# -- wiring -------------------------------------------------------------------------------

_registered = False


def ensure_registered():
    """The commands' descriptions, the prefs' defaults, the toolbar
    button and Preferences > Languages > Perl > PDK."""
    global _registered
    if _registered:
        return
    _registered = True
    from qtedit import keybindings, prefs
    from qtedit.perldevkit import perlapp, prefs_ui
    for command, description in DESCRIPTIONS.items():
        keybindings.register_description(command, description)
    for name, value in ((pdk_info.LOCATION_PREF, ""), (pdk_info.GUI_LOCATION_PREF, ""),
                        (pdk_info.INSTALLED_PREF, False)):
        prefs.DEFAULT_PREFS.setdefault(name, value)
    perlapp.register_defaults()
    ensure_toolbar_button()
    prefs_ui.register_panel()


def is_location_pref(name):
    return name in (pdk_info.LOCATION_PREF, pdk_info.GUI_LOCATION_PREF)


def pref_changed(window, name):
    """observe(): a location pref changed."""
    if not is_location_pref(name):
        return False
    pdk_info.location_pref_changed()
    update_toolbar_visibility(window)
    return True


def controller(window):
    from qtedit.perldevkit.launcher import PDKController
    existing = getattr(window, "_pdk_controller", None)
    if existing is None:
        existing = PDKController(window)
        window._pdk_controller = existing
    return existing


def commands(window):
    """The PDK's and the PerlApp dialog's commands, as menus.Command
    objects."""
    from qtedit.menus import Command
    from qtedit.perldevkit import perlapp
    pdk = controller(window)
    result = {}
    for command_id in (CMD_PERLAPP, CMD_PERLCOV, CMD_PERLSVC, CMD_PERLCTRL, CMD_PERLTRAY, CMD_VBSCONVERTER,
                       CMD_FILTERBUILDER, CMD_PERLNET):
        result[command_id] = Command(lambda c=command_id: pdk.do(c),
                                     enabled=lambda c=command_id: pdk.is_enabled(c))
    result[CMD_BUILD_PERLAPP] = Command(lambda: perlapp.do_build_command(window),
                                        enabled=lambda: perlapp.is_build_enabled(window))
    return result

"""Komodo IDE's Build Standalone Perl Application (modules/perlapp):
Tools > Build Standalone Perl Application builds the current Perl file
with the PDK's PerlApp (on Windows also PerlCtrl, PerlSvc, PerlNET or
PerlTray), with the options of the dialog (perlapp_dialog.py). This
module has its command (controller.js), the settings and the command
line the dialog builds (perlapp.p.js's generators).

The settings are the "PDK" pref set of the file (prefs.p.xml), so each
script keeps its own.

Komodo bugs not copied:
- the option tables were looked up by the PDK version's first number
  ("3.0" or "4.2" found none and the dialog broke); the newest table not
  newer than the version is used, else the oldest;
- PerlSvc's 3.1 table was PerlApp's, changed in place, so PerlApp 3.1
  lost --gui;
- an option that takes its value after "=" (PerlApp 3.1's "-exe=")
  became two words, and an option of no value (an empty target name)
  or one the version lacks was still written, as "--exe" alone or as
  an empty word followed by its value; such options are left out;
- of the bound files only the second and later ones got ",extract" for
  a .dll or .so;
- Build with "Yes" to the overwrite question added a literal " --force"
  (wrong for PerlApp 3.1);
- the proxy key fell back to $USER but never to %USERNAME%.
"""
import copy
import logging
import os

from qtedit import shell
from qtedit.perldevkit import info as pdk_info

log = logging.getLogger("qtedit.perldevkit")

PREF = "PDK"
SAVE_BEFORE_PREF = "save_before_perlapp"  # ko.dialogs doNotAsk name
XPI_UPDATE_PREF = "pdk_xpi_update"
WINDOWS = pdk_info.WINDOWS

# prefs.p.xml's <preference-set id="PDK">.
DEFAULTS = {
    "scriptname": "",
    "extras": "",
    "pdkType": "app",
    "targetname": "",
    "dependencies": "freestanding",
    "verbose": True,
    "failedUses": False,
    "hideConsole": False,
    "clean": False,
    "buildDCOM": False,
    "forceOverwrite": False,
    "autoRun": False,  # whether to register com/svc or run app/net/tray after build
    "debugging": "none",
    "hostname": "localhost",
    "port": "0",
    "extraModules": [],
    "trimModules": [],
    "dataFiles": [],  # [{"sourceFile", "destinationFile"}]
    "libs": [],
    "blibs": [],
    "icons": [],
    "versionInfo": {},
}

# The dialog's pdkType menulist (Windows only): (value, label).
TYPES = [
    ("app", "PerlApp - build executable from Perl scripts"),
    ("ctrl", "PerlCtrl - build ActiveX control from Perl scripts"),
    ("svc", "PerlSvc - build Windows service from Perl scripts"),
    ("net", "PerlNET - build .NET Components from Perl scripts"),
    ("tray", "PerlTray - build Windows system tray applications from Perl scripts"),
]
DEPENDENCIES = [
    ("freestanding", "None -- largest executables (--freestanding)"),
    ("freestanding_noperl56", "Perl DLL required on target machine (--xclude)"),
    ("dependent", "ActivePerl required on target machine -- smallest executables (--dependent)"),
]
DEBUGGING = [
    ("none", "No debugging"),
    ("localKomodo", "Komodo debugging (--debug localhost:...)"),
    ("localPdk", "Use local PDK debugger (--debug ...)"),
    ("other", "Use other debugger (--debug <host>:<:port>)"),
]
DEFAULT_OTHER_HOST = "localhost"
DEFAULT_OTHER_PORT = "2000"
DEFAULT_DEBUGGER_PORT = 9000

# gVersionInfo: (field name, label, description).
VERSION_INFO = [
    ("internalname", "Internal name", "Specify the internal name of the script, if one exists e.g. MyScript.pl"),
    ("originalfilename", "Original filename", "Specify the original name of the script, not including a path."),
    ("companyname", "Company name", "Specify the company that produced the script e.g. ActiveState Software Inc"),
    ("productname", "Product name",
     "Specify the name of the product with which the script is distributed e.g. Komodo"),
    ("filenumber", "Binary file version",
     "Specify the binary version number of the script, must in be in form number.number.number.number "
     "e.g. 12.3.2.1"),
    ("comments", "Comments", "Specify additional information that should be displayed for diagnostic purposes"),
    ("productnumber", "Binary product version",
     "Specify the binary version number of the product with which the script is distributed, must in be in "
     "form number.number.number.number e.g. 1.0.2.1"),
    ("legaltrademarks", "Legal trademarks",
     "Specify all trademarks and registered trademarks that apply to the script"),
    ("fileversion", "File version", 'Specify the version number of the script e.g. "1.23"'),
    ("productversion", "Product version",
     'Specify the version number of the product with which the script is distributed e.g. "1.23 Beta"'),
    ("filedescription", "File description",
     "Specify a description of the script that is presented to the uset e.g. Perl application for analysing "
     "sales data"),
    ("legalcopyright", "Legal copyright",
     "Specify all copyright notices that apply to the script e.g. Copyright (C) 2006 ActiveState Software Inc"),
]
USE_DEFAULT = "<Use default>"
SELECT_VERSION_FIELD = "Select a version field to see information about it"

# gOptions: the tools' option names by PDK version.
_APP_31 = {"add": "-add=", "bind": "-bind=", "clean": "-clean", "debug": "-debug=", "dependent": "",
           "exclude": "-xclude", "exe": "-exe=", "freestanding": "-freestanding", "gui": "-gui",
           "info": "-info=", "report": "-report", "script": "-script=", "verbose": "-verbose"}
_APP_4 = {"add": "--add", "bind": "--bind", "blib": "--blib", "clean": "--clean", "debug": "--debug",
          "dependent": "--dependent", "exclude": "--xclude", "exe": "--exe", "explain": "--explain",
          "force": "--force", "freestanding": "--freestanding", "gui": "--gui", "icon": "--icon",
          "info": "--info", "lib": "--lib", "nocompress": "--nocompress", "nologo": "--nologo",
          "tmpdir": "--tmpdir", "trim": "--trim", "script": "", "verbose": "--verbose", "version": "--version"}
_CTRL_31 = {"add": "-add=", "bind": "-bind=", "clean": "-clean", "debug": "-debug=", "exclude": "-xclude",
            "exe": "-exe=", "freestanding": "-freestanding", "info": "-info=", "nodeps": "-nodeps",
            "report": "-report", "script": "-script=", "template": "-template", "verbose": "-verbose"}
_CTRL_4 = dict(_APP_4, template="--template")
del _CTRL_4["gui"]
_SVC_31 = dict(_APP_31, gui="")
_SVC_41 = {"add": "--add", "bind": "--bind", "blib": "--blib", "clean": "--clean", "debug": "--debug",
           "dependent": "--dependent", "exclude": "--xclude", "exe": "--exe", "explain": "--explain",
           "force": "--force", "freestanding": "--freestanding", "help": "--help", "icon": "--icon",
           "info": "--info", "lib": "--lib", "nocompress": "--nocompress", "nologo": "--nologo",
           "tmpdir": "--tmpdir", "trim": "--trim", "verbose": "--verbose", "gui": ""}
OPTIONS = {
    "app": {3.1: _APP_31, 4.0: _APP_4, 4.1: _APP_4, 5.0: _APP_4},
    "ctrl": {3.1: _CTRL_31, 4.0: _CTRL_4, 4.1: _CTRL_4, 5.0: _CTRL_4},
    "svc": {3.1: _SVC_31, 4.0: _SVC_31, 4.1: _SVC_41, 5.0: _SVC_41},
    "net": {4.0: _APP_4, 5.0: _APP_4},
    "tray": {5.0: _APP_4},
}
LAST_VERSION = 5.0  # pdkLastVersion
MIN_VERSION = 3
NEW_GUI_VERSION = 6


def options_for(kind, version):
    """gOptions[kind][version]: the newest table not newer than the
    version (at most 5), else the oldest."""
    tables = OPTIONS.get(kind) or OPTIONS["app"]
    version = min(version or LAST_VERSION, LAST_VERSION)
    usable = [v for v in tables if v <= version + 1e-9]
    return tables[max(usable)] if usable else tables[min(tables)]


def settings_from_prefs(prefs):
    """The "PDK" pref set of `prefs` (a PrefSet), the defaults filled in."""
    stored = prefs.get(PREF) if prefs is not None else None
    result = copy.deepcopy(DEFAULTS)
    if isinstance(stored, dict):
        for key, value in stored.items():
            result[key] = copy.deepcopy(value)
    return result


def save_settings(prefs, settings):
    """savePrefs: the file's own "PDK" pref set."""
    prefs.set(PREF, copy.deepcopy(settings))


def target_from_script(script, kind):
    """setTargetnameFromSourcename: the script without extension, plus
    .dll for PerlCtrl or .exe on Windows."""
    base = os.path.splitext(script)[0]
    if not WINDOWS:
        return base
    return base + (".dll" if kind == "ctrl" else ".exe")


def script_dir(script):
    """updateDirname: the directory the command runs in: the script's
    (the current one for a name starting with a backslash)."""
    if not script:
        return ""
    if not script.startswith("\\"):
        directory = os.path.dirname(script)
    else:
        directory = os.getcwd()
    return directory or os.getcwd()


class Ask(str):
    """An interpolation code the command keeps as it is (%(ask:...))."""


def _option(options, name, value=None):
    """The option and its value as words; [] when the version has no
    such option or there is no value to give."""
    opt = options.get(name, "")
    if not opt:
        return []
    if value is None:
        return [opt]
    if value == "":
        return []
    if opt.endswith("="):
        return [opt + value] if not isinstance(value, Ask) else [Ask(opt + value)]
    return [opt, value]


def files_value(files):
    """--bind's value: dest[file=source] (with ",extract" for a .dll or
    .so), separated by ";"."""
    parts = []
    for entry in files:
        source = entry.get("sourceFile", "")
        extract = source.lower().endswith(".dll") or source.lower().endswith(".so")
        parts.append(f"{entry.get('destinationFile', '')}[file={source}{',extract' if extract else ''}]")
    return ";".join(parts)


def version_info_value(version_info):
    """--info's value: field=value;... in the dialog's order."""
    return ";".join(f"{name}={version_info[name]}" for name, _label, _desc in VERSION_INFO
                    if version_info.get(name) is not None)


class Command:
    """generateRunCommand for the dialog's settings. tool: the build
    tool's path (getPdkCommand); version: the PDK's; debugger: (host,
    port) for Komodo debugging; perllib: the Perl DBGP library."""

    def __init__(self, settings, tool, version, debugger=None, perllib=None):
        self.settings = settings
        self.tool = tool or ""
        self.version = version
        self.debugger = debugger
        self.perllib = perllib

    @property
    def kind(self):
        return self.settings.get("pdkType") or "app" if WINDOWS else "app"

    @property
    def options(self):
        return options_for(self.kind, self.version)

    @property
    def directory(self):
        return script_dir(self.settings.get("scriptname", ""))

    def script_args(self, insert_ask):
        name = self.settings.get("scriptname", "")
        if not os.path.basename(name):
            return []
        if not name.startswith("\\"):
            name = os.path.basename(name)
        return ["--script", Ask(f"%(ask:Script Name:{name})") if insert_ask else name]

    def target_args(self, insert_ask):
        target = self.settings.get("targetname", "")
        if not target:
            return []
        value = os.path.basename(target) if os.path.dirname(target) == self.directory else target
        return _option(self.options, "exe", Ask(f"%(ask:Executable:{value})") if insert_ask else value)

    def debugging_args(self):
        mode = self.settings.get("debugging", "none")
        if mode == "localPdk":
            return _option(self.options, "debug")
        if mode == "localKomodo":
            host, port = self.debugger or ("localhost", DEFAULT_DEBUGGER_PORT)
            return _option(self.options, "debug", f"{host}:{port}")
        if mode == "other":
            return _option(self.options, "debug", f"{self.settings.get('hostname', '')}:"
                                                  f"{self.settings.get('port', '')}")
        return []

    def dependencies_args(self):
        mode = self.settings.get("dependencies", "freestanding")
        if mode == "freestanding":
            return _option(self.options, "freestanding")
        if mode == "freestanding_noperl56":
            return _option(self.options, "freestanding") + _option(self.options, "exclude")
        return _option(self.options, "dependent")

    def flag_args(self, setting, name):
        return _option(self.options, name) if self.settings.get(setting) else []

    def list_args(self, setting, name):
        values = self.settings.get(setting) or []
        if not values:
            return []
        return _option(self.options, name, ";".join(values))

    def hacks_args(self):
        """generateHacksCommand: debugging a freestanding build in Komodo
        needs overload and Komodo's perl5db.pl."""
        if self.settings.get("debugging") != "localKomodo" or not self.perllib:
            return []
        return _option(self.options, "add", "overload") + _option(self.options, "lib", self.perllib)

    def args(self, insert_ask=False):
        """The tool and its words, in commandGenerators' order."""
        s = self.settings
        hide_console = s.get("hideConsole") and self.kind == "app"
        words = [self.tool]
        words += self.script_args(insert_ask)
        words += self.target_args(insert_ask)
        words += self.debugging_args()
        words += self.dependencies_args()
        words += self.flag_args("forceOverwrite", "force")
        words += self.flag_args("verbose", "verbose")
        words += _option(self.options, "gui") if hide_console else []
        words += self.flag_args("clean", "clean")
        words += self.list_args("extraModules", "add")
        words += self.list_args("trimModules", "trim")
        files = s.get("dataFiles") or []
        words += _option(self.options, "bind", files_value(files)) if files else []
        info = version_info_value(s.get("versionInfo") or {})
        words += _option(self.options, "info", info) if info else []
        words += self.list_args("libs", "lib")
        words += self.list_args("blibs", "blib")
        words += self.list_args("icons", "icon")
        words += self.hacks_args()
        return words

    def extras(self):
        extras = self.settings.get("extras", "")
        return " " + extras if extras else ""

    def text(self, insert_ask=False):
        """The command as shown (joinargv, then the extra parameters as
        typed)."""
        return " ".join(shell.quote(w) for w in self.args(insert_ask)) + self.extras()

    def for_interpolation(self, insert_ask=False):
        """The command for ko.run.command and the toolbox: its "%" kept
        from interpolation, the ask codes and the extra parameters as
        they are."""
        words = []
        for word in self.args(insert_ask):
            words.append(word if isinstance(word, Ask) else word.replace("%", "%%"))
        return " ".join(shell.quote(w) for w in words) + self.extras()

    def force_args(self):
        return _option(self.options, "force")

    def status(self):
        """updateCommandString's status text."""
        script = self.settings.get("scriptname", "")
        if not os.path.basename(script):
            return "Status: Need script name"
        if not os.path.dirname(script):
            return "Status: Need directory for script name"
        return "Status: Ready to build"


# -- the command (controller.js) ------------------------------------------------------

NO_PERL = ("This feature requires that you have Perl on your PATH or that the Perl default interpreter "
           "preference be correctly set, and that a licensed copy of Perl Dev Kit 3.0 or later be installed "
           "in the same directory.")
NO_LICENSE = "This feature requires that you have a license for the Perl Dev Kit installed."
NEW_GUI = ("Perl Dev Kit version 6 and later includes GUI interfaces to its tools that is available under the "
           "'Tools->Perl Dev Kit' menu. The built in interface, which was designed for earlier versions of the "
           "PDK, will still work with the PDK 6, but may not support new features in the PDK.")


def register_defaults():
    from qtedit import prefs
    prefs.DEFAULT_PREFS.setdefault(PREF, copy.deepcopy(DEFAULTS))
    for name, value in ((f"donotask_{XPI_UPDATE_PREF}", False), (f"donotask_action_{XPI_UPDATE_PREF}", ""),
                        (f"donotask_{SAVE_BEFORE_PREF}", False), (f"donotask_action_{SAVE_BEFORE_PREF}", "")):
        prefs.DEFAULT_PREFS.setdefault(name, value)


def _current_editor(window):
    getter = getattr(window, "_editor", None)
    return getter() if getter is not None else None


def is_build_enabled(window):
    """is_cmd_toolsBuildPerlAppCommand_enabled: a saved local Perl file
    is current."""
    from qtedit import remotefiles
    from qtedit.editor import CodeEditor
    editor = _current_editor(window)
    return (isinstance(editor, CodeEditor) and editor.language_name() == "Perl" and bool(editor.filepath)
            and not remotefiles.is_remote(editor.filepath))


def alert(window, prompt, text=None, title=None, do_not_ask_pref=None):
    from qtedit import dialogs
    from qtedit.prefs import get_global_prefs
    dialogs.alert(get_global_prefs(), prompt, text, title=title, do_not_ask_pref=do_not_ask_pref, parent=window)


def find_build_tools(prefs=None):
    """do_cmd_toolsBuildPerlAppCommand's pdk.perlbinpath: (bin directory
    shown in messages, the tools) from <pdkLocation>/bin, else the Perl
    interpreter's directory, else PATH; None when there is no Perl."""
    from qtedit.prefs import get_global_prefs
    prefs = prefs or get_global_prefs()
    location = prefs.get(pdk_info.LOCATION_PREF, "") or ""
    if location:
        return location, pdk_info.find_tools(os.path.join(location, "bin"), prefs)
    interp = pdk_info.perl_interpreter(prefs)
    if not interp:
        return None
    bin_dir = os.path.dirname(interp)
    tools = pdk_info.find_tools(bin_dir, prefs)
    if not tools["app"]:
        # PDK 6 is not installed beside Perl: found on PATH then.
        tools = pdk_info.find_tools(None, prefs)
    return bin_dir, tools


def do_build_command(window):
    """do_cmd_toolsBuildPerlAppCommand: a licensed PDK 3 or later, then
    the dialog."""
    if not is_build_enabled(window):
        return None
    found = find_build_tools()
    if found is None:
        alert(window, NO_PERL)
        return None
    bin_dir, tools = found
    if not tools["app"]:
        alert(window, f"Komodo could not find an installation of Perl Dev Kit in: '{bin_dir}'.")
        return None
    licensed, version = pdk_info.license_and_version(tools["app"])
    if not licensed:
        alert(window, NO_LICENSE)
        return None
    number = pdk_info.version_number(version)
    if not number:
        alert(window, "Komodo could not determine the version number for Perl Dev Kit.")
        return None
    if number < MIN_VERSION:
        alert(window, "Komodo requires Perl Dev Kit version 3 or later.")
        return None
    if number >= NEW_GUI_VERSION:
        alert(window, NEW_GUI, title="Perl Dev Kit", do_not_ask_pref=XPI_UPDATE_PREF)
    return open_dialog(window, number, tools)


def open_dialog(window, version, tools):
    """openOrFocusDialog("komodo_perlapp"): one dialog per window."""
    from qtedit.perldevkit.perlapp_dialog import PerlAppDialog
    dialog = getattr(window, "_perlapp_dialog", None)
    try:
        if dialog is not None and dialog.isVisible():
            dialog.raise_()
            dialog.activateWindow()
            return dialog
    except RuntimeError:  # deleted
        pass
    dialog = PerlAppDialog(window, version, tools)
    window._perlapp_dialog = dialog
    dialog.show()
    return dialog

"""Komodo IDE's Perl debugging (koInvokeInterpreters.koPerlInvocation)
over DBGP, with the CPAN module Devel::Debug::DBGp as the debugger
library: a maintained derivative of the Perl DBGP library Komodo
shipped (koDirs.perlDBGPDir, dbgp/perllib), whose
Devel::Debug::DBGp->debugger_path is the folder with its perl5db.pl.

A session is a DbgpSession whose program is

    perl -d <Perl options> -I <library> <-I perlExtraPaths> <script> <args>

run with the library's folder first in PERL5LIB, PERL5DB requiring its
perl5db.pl, PERLDB_OPTS="RemotePort=127.0.0.1:<port>" (and LogFile while
Preferences > Languages > Perl > Debugger Logging is on) and DBGP_IDEKEY.
Its perl5db.pl connects to the session's port and the session runs as
for PHP: breakpoints set on init, stepping, variables, eval, Inspect.

The Perl options are the Debugging Options' interpreter arguments
(Komodo's executable-params) and the warnings choice: -w (Komodo's
default, "enabled"), -X ("disabled") or -W ("all"), unless the arguments
have one of those already. Run Without Debugging runs the same command
without -d and the library (koPerlInvocation.getExecutable).

The library is the folder in Preferences > Languages > Perl > Perl
Debugger Library (perlDBGPDir, qtedit's: Komodo had its own copy),
else the one the Perl interpreter reports for Devel::Debug::DBGp. qtedit
never installs it: a missing one is explained (cpanm Devel::Debug::DBGp,
or set the folder).

Not ported:
- the CGI emulation (sim-cgi) of Komodo's Debugging Options: qtedit's
  Debugging Options have no CGI page for any language yet;
- the Perl interactive shell as a "perl -d -e 1" DBGP session
  (INVOKE_INTERACTIVE): qtedit's Interactive Shell (ishell/) runs Perl
  with its own driver, and a stopped session's Inspect evaluates Perl;
- the MSYS Perl refusal (Windows, bug 72659): it applied to Komodo's
  own library, Devel::Debug::DBGp says nothing about MSYS.

Komodo bugs not copied:
- PERLDB_OPTS from the environment was split at os.pathsep, not at
  spaces, so "RemotePort=host:port" (on Unix) and any list of several
  options came apart; it is split at spaces now, the user's options kept
  and RemotePort and LogFile replaced;
- the folder in PERL5DB's require was not escaped, so a path with a
  quote or backslash broke perl5db.pl's loading;
- the Debugger Log Path's Browse picks a folder, but the pref was used as
  the log file itself; a folder now gets perl-dbgp.log in it;
- with the log path empty, the log went to $TEMP or $TMP only, so on
  Unix (where neither is usually set) logging was silently off; the
  temporary directory is used.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import urllib.parse

from qtedit.debugger import base, dbgp

MODULE = "Devel::Debug::DBGp"
LIBRARY_PREF = "perlDBGPDir"  # the folder with perl5db.pl; empty: ask perl
LOG_ENABLED_PREF = "perl_debuggerlogenabled"
LOG_PATH_PREF = "perl_debuggerlogpath"
PADWALKER_PREF = "perlDebugger.RecommendPadWalker"
INTERPRETER_PREF = "perlDefaultInterpreter"
EXTRA_PATHS_PREF = "perlExtraPaths"
PREFS = (LIBRARY_PREF, LOG_ENABLED_PREF, LOG_PATH_PREF, PADWALKER_PREF)
DEFAULTS = {LIBRARY_PREF: "", LOG_ENABLED_PREF: False, LOG_PATH_PREF: "", PADWALKER_PREF: True}
LOG_NAME = "perl-dbgp.log"
DEFAULT_WARNINGS = "enabled"
DETECT_TIMEOUT = 20
PREFS_PLACE = "Preferences > Languages > Perl"

NO_PERL = (f"Komodo could not find a Perl interpreter. Install Perl, or point {PREFS_PLACE} "
           "(Use this interpreter) to one.")

_found = {}  # (perl, extra paths, PERL5LIB) -> the library folder, or None


class LibraryMissing(Exception):
    """No usable Devel::Debug::DBGp: str() says how to get one."""


def interpreter(prefs=None, config=None):
    """_determineExecutable: the Debugging Options' interpreter, the
    perlDefaultInterpreter pref when it exists, else the first Perl on
    the user's PATH; None when there is none."""
    if config is not None and config.interpreter:
        return config.interpreter
    exe = (prefs.get(INTERPRETER_PREF) or "") if prefs is not None else ""
    if exe and os.path.isfile(exe):
        return exe
    from qtedit import interpreters
    found = interpreters.APP_INFOS["Perl"].find_executables(prefs)
    return found[0] if found else None


def extra_paths(prefs):
    """perlExtraPaths (Preferences > Languages > Perl), in order."""
    value = (prefs.get(EXTRA_PATHS_PREF) or "") if prefs is not None else ""
    return [p.strip() for p in value.split(os.pathsep) if p.strip()]


def inc_args(prefs):
    """_getPerlIncArgv."""
    args = []
    for path in extra_paths(prefs):
        args += ["-I", path.replace("\\", "/") if sys.platform.startswith("win") else path]
    return args


def perl_options(config):
    """_getExtraPerlOptions: the interpreter arguments, with the warnings
    choice's switch unless they have -w, -W or -X already."""
    args = list(config.interpreter_args)
    if not any(flag in args for flag in ("-w", "-W", "-X")):
        flag = {"enabled": "-w", "all": "-W", "disabled": "-X"}.get(config.warnings or DEFAULT_WARNINGS)
        if flag:
            args.append(flag)
    return args


def environment(prefs):
    from qtedit import environ
    return environ.user_environment(prefs)


def has_perl5db(folder):
    return bool(folder) and os.path.isfile(os.path.join(folder, "perl5db.pl"))


def missing_message(perl):
    return (f"Debugging Perl needs the CPAN module {MODULE}, which {perl} cannot find.\n\n"
            f"Install it for that Perl, e.g. with\n\n    cpanm {MODULE}\n\n"
            f"or set the folder with its perl5db.pl ({MODULE}->debugger_path) in "
            f"{PREFS_PLACE} > Perl Debugger Library.")


def _detect_command(perl, prefs):
    return [perl] + inc_args(prefs) + [f"-M{MODULE}", "-e", f"print {MODULE}->debugger_path"]


def find_library(prefs=None, perl=None, refresh=False):
    """The folder with Devel::Debug::DBGp's perl5db.pl: the pref's, else
    what the Perl interpreter reports (remembered; refresh asks again).
    Raises LibraryMissing."""
    configured = ((prefs.get(LIBRARY_PREF) or "") if prefs is not None else "").strip()
    if configured:
        folder = os.path.abspath(os.path.expanduser(configured))
        if has_perl5db(folder):
            return folder
        raise LibraryMissing(f"The Perl debugger library folder {folder} ({PREFS_PLACE} > Perl Debugger "
                             f"Library) has no perl5db.pl.\n\nSet it to the folder {MODULE}->debugger_path "
                             f"names, or clear it to have the Perl interpreter find {MODULE}.")
    perl = perl or interpreter(prefs)
    if not perl:
        raise LibraryMissing(NO_PERL)
    if not os.path.isfile(perl) and shutil.which(perl) is None:
        raise LibraryMissing(f"The Perl interpreter {perl} was not found.")
    env = environment(prefs)
    key = (perl, tuple(extra_paths(prefs)), env.get("PERL5LIB", ""))
    if not refresh and key in _found:
        folder = _found[key]
        if folder is None:
            raise LibraryMissing(missing_message(perl))
        if has_perl5db(folder):
            return folder
    folder = None
    try:
        result = subprocess.run(_detect_command(perl, prefs), env=env, stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=DETECT_TIMEOUT,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out = result.stdout.decode("utf-8", errors="replace").strip()
        if result.returncode == 0 and has_perl5db(out):
            folder = os.path.abspath(out)
    except (OSError, subprocess.SubprocessError):
        folder = None
    _found[key] = folder
    if folder is None:
        raise LibraryMissing(missing_message(perl))
    return folder


def library_dir(prefs=None, perl=None, refresh=False):
    """find_library, or None."""
    try:
        return find_library(prefs, perl, refresh)
    except LibraryMissing:
        return None


def forget():
    """Tests, and a changed interpreter: ask perl again."""
    _found.clear()


def log_file(prefs):
    """_getLogFile: the LogFile for PERLDB_OPTS while debugger logging is
    on ("" otherwise), URI-quoted as Komodo passed it."""
    if prefs is None or not prefs.get(LOG_ENABLED_PREF):
        return ""
    path = os.path.expanduser((prefs.get(LOG_PATH_PREF) or "").strip())
    if not path:
        path = os.path.join(tempfile.gettempdir(), LOG_NAME)
    elif os.path.isdir(path):
        path = os.path.join(path, LOG_NAME)
    return urllib.parse.quote(path.replace("\\", "/"))


def perldb_opts(existing, port, logfile=""):
    """PERLDB_OPTS: the user's options (space separated, NAME or
    NAME=VALUE) with RemotePort and LogFile set."""
    options = {}
    for word in (existing or "").split():
        name, sep, value = word.partition("=")
        options[name] = value if sep else None
    options["RemotePort"] = f"127.0.0.1:{port}"
    if logfile:
        options["LogFile"] = logfile
    return " ".join(name if value is None else f"{name}={value}" for name, value in options.items())


def perl5db_require(library):
    """PERL5DB: perl5db.pl loaded from the library's folder."""
    path = os.path.join(library, "perl5db.pl")
    if sys.platform.startswith("win"):
        path = path.replace("\\", "/")
    return "BEGIN { require '" + path.replace("\\", "\\\\").replace("'", "\\'") + "' }"


def ide_key(prefs):
    from qtedit.debugger import proxy
    key = ((prefs.get(proxy.KEY_PREF) or "") if prefs is not None else "").strip()
    return key or proxy.default_key()


def debug_arguments(config, prefs, library):
    """_launchForDebug's argv after the interpreter."""
    return (["-d"] + perl_options(config) + ["-I", library] + inc_args(prefs)
            + [config.path] + list(config.args))


def debug_environment(env, port, library, prefs):
    """_getDebuggerEnvironment: env (a dict) with the debugger's
    variables added."""
    env = dict(env)
    old = env.get("PERL5LIB", "")
    env["PERL5LIB"] = library + (os.pathsep + old if old else "")
    env["PERL5DB"] = perl5db_require(library)
    env["PERLDB_OPTS"] = perldb_opts(env.get("PERLDB_OPTS", ""), port, log_file(prefs))
    env["DBGP_IDEKEY"] = ide_key(prefs)
    return env


def run_command(config, prefs):
    """getExecutable: Run Without Debugging's (program, arguments)."""
    perl = interpreter(prefs, config) or "perl"
    return perl, perl_options(config) + inc_args(prefs) + [config.path] + list(config.args)


# PadWalker -----------------------------------------------------------------------

def has_padwalker(perl, prefs):
    try:
        result = subprocess.run([perl] + inc_args(prefs) + ["-MPadWalker", "-e", "1"], env=environment(prefs),
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=DETECT_TIMEOUT,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return True  # can't tell: don't nag
    return result.returncode == 0


def padwalker_prompt(parent, perl):
    """alertCheck: True when "Don't show this message again" was
    checked (tests replace it)."""
    from PySide6.QtWidgets import QCheckBox, QMessageBox
    box = QMessageBox(QMessageBox.Icon.Information, "PadWalker not found for Perl Debugger",
                      f"The Komodo Perl Debugger works better if PadWalker is installed for the current "
                      f"Perl {perl}", QMessageBox.StandardButton.Ok, parent)
    check = QCheckBox("Don't show this message again")
    box.setCheckBox(check)
    box.exec()
    return check.isChecked()


def recommend_padwalker(parent, perl, prefs, global_prefs):
    """_padWalkerCheck: suggests PadWalker (which the debugger uses for
    lexical variables) until it is installed or the user says not to."""
    if not global_prefs.get(PADWALKER_PREF, True):
        return
    if has_padwalker(perl, prefs):
        global_prefs.set(PADWALKER_PREF, False)
    elif padwalker_prompt(parent, perl):
        global_prefs.set(PADWALKER_PREF, False)


# The session -----------------------------------------------------------------------

class PerlDbgpSession(dbgp.DbgpSession):
    """A local Perl program under Devel::Debug::DBGp's perl5db.pl."""

    language = "Perl"
    can_pause = False  # until the engine says it supports_async

    def __init__(self, prefs=None, parent=None, library=None, perl=None):
        super().__init__(prefs, parent)
        self.library = library
        self.perl = perl

    def _command(self, config):
        perl = self.perl or interpreter(self._prefs, config) or "perl"
        return perl, debug_arguments(config, self._prefs, self.library)

    def _environment(self, config):
        env = super()._environment(config)
        current = {name: env.value(name) for name in env.keys()}
        for name, value in debug_environment(current, self._server.serverPort(), self.library,
                                             self._prefs).items():
            env.insert(name, value)
        return env

    def _on_init(self):
        def answered(root):
            if root is not None and root.get("supported") == "1" and (root.text or "").strip() == "1":
                self.can_pause = True
        self._send("feature_get", {"n": "supports_async"}, answered)
        super()._on_init()

    def pause(self):
        """Break Now: an engine that reads commands while running stops
        at the next statement."""
        if self.can_pause and self.state == base.RUNNING:
            self._send("break", {}, None)

    def _variable(self, prop, depth, ctx):
        variable = super()._variable(prop, depth, ctx)
        if prop.get("type") == "undef" and variable.ref is None:
            variable.value = "undef"
        return variable


# Preferences ------------------------------------------------------------------------

PERL_PANEL_URL = "chrome://komodo/content/pref/pref-perl.xul"
GROUP_ID = "perlDebuggerGroupBox"
LOG_BROWSE_ID = "perl_debuggerlogpathBrowse"
LIBRARY_BROWSE_ID = LIBRARY_PREF + "Browse"
LIBRARY_STATUS_ID = LIBRARY_PREF + "Status"


def _overlay_node():
    """pref-perl.p.xul's Debugger Logging group (WITH_DEBUGGING) and
    qtedit's Perl Debugger Library."""
    return {"tag": "vbox", "attrs": {"id": GROUP_ID}, "children": [
        {"tag": "groupbox", "attrs": {"orient": "vertical"}, "children": [
            {"tag": "caption", "attrs": {"label": "Perl Debugger Library"}, "children": []},
            {"tag": "description", "text": (
                f"Debugging Perl uses the CPAN module {MODULE} (install it with: cpanm {MODULE}). "
                f"Leave the folder empty to have the Perl interpreter find it, or set the folder "
                f"with its perl5db.pl."), "children": []},
            {"tag": "hbox", "attrs": {"align": "center"}, "children": [
                {"tag": "textbox", "attrs": {"id": LIBRARY_PREF, "flex": "1", "pref": "true",
                                             "prefstring": LIBRARY_PREF, "preftype": "string"},
                 "children": []},
                {"tag": "button", "attrs": {"id": LIBRARY_BROWSE_ID, "label": "Browse..."}, "children": []},
            ]},
            {"tag": "label", "attrs": {"id": LIBRARY_STATUS_ID, "value": ""}, "children": []},
        ]},
        {"tag": "groupbox", "attrs": {"orient": "vertical"}, "children": [
            {"tag": "caption", "attrs": {"label": "Debugger Logging"}, "children": []},
            {"tag": "checkbox", "attrs": {"id": LOG_ENABLED_PREF, "label": "Enable Debugger Log",
                                          "pref": "true", "prefstring": LOG_ENABLED_PREF,
                                          "prefattribute": "checked"}, "children": []},
            {"tag": "label", "attrs": {"value": "Debugger Log Path (temporary directory if empty)"},
             "children": []},
            {"tag": "hbox", "attrs": {"align": "center"}, "children": [
                {"tag": "textbox", "attrs": {"id": LOG_PATH_PREF, "flex": "1", "pref": "true",
                                             "prefstring": LOG_PATH_PREF, "preftype": "string"},
                 "children": []},
                {"tag": "button", "attrs": {"id": LOG_BROWSE_ID, "label": "Browse..."}, "children": []},
            ]},
        ]},
    ]}


def library_status(prefs, folder_text):
    """The Perl Debugger Library group's note for the folder typed (or
    the interpreter's, when empty)."""
    folder = os.path.abspath(os.path.expanduser(folder_text.strip())) if folder_text.strip() else ""
    if folder:
        return "perl5db.pl found." if has_perl5db(folder) else "This folder has no perl5db.pl."
    perl = interpreter(prefs)
    if not perl:
        return "No Perl interpreter found."
    found = library_dir(prefs, perl)
    return f"Found: {found}" if found else f"{MODULE} is not installed for {perl}."


def _panel_script_class():
    from PySide6.QtWidgets import QFileDialog, QPushButton

    from qtedit import prefs_panels

    class PerlPrefsScript(prefs_panels.InterpreterPanelScript):
        """pref-perl.js with loadPerlLogpath, and the library folder."""

        def __init__(self, panel):
            super().__init__(panel)
            self.pick_folder = lambda title, start: QFileDialog.getExistingDirectory(panel, title, start)
            for button_id, edit_id, title in ((LOG_BROWSE_ID, LOG_PATH_PREF, "Debugger Log Path"),
                                              (LIBRARY_BROWSE_ID, LIBRARY_PREF, "Perl Debugger Library")):
                button = panel.elements.get(button_id)
                if isinstance(button, QPushButton):
                    button.setEnabled(True)
                    button.setToolTip("")
                    button.clicked.connect(lambda _=False, e=edit_id, t=title: self.browse_folder(e, t))
            edit = panel.elements.get(LIBRARY_PREF)
            if edit is not None:
                edit.editingFinished.connect(self.update_library_status)

        def browse_folder(self, edit_id, title):
            edit = self.panel.elements.get(edit_id)
            if edit is None:
                return None
            folder = self.pick_folder(title, edit.text() or os.path.expanduser("~"))
            if folder:
                edit.setText(folder)
                if edit_id == LIBRARY_PREF:
                    self.update_library_status()
            return folder

        def loaded(self):
            super().loaded()
            self.update_library_status()

        def update_library_status(self):
            label = self.panel.elements.get(LIBRARY_STATUS_ID)
            edit = self.panel.elements.get(LIBRARY_PREF)
            if label is None or edit is None:
                return
            label.setText(library_status(self.panel.prefs, edit.text()))

    return PerlPrefsScript


_registered = False


def register_prefs():
    """The prefs' defaults and their place on the Perl preferences page."""
    global _registered
    if _registered:
        return
    _registered = True
    from qtedit import prefs, prefs_panels
    for name, value in DEFAULTS.items():
        prefs.DEFAULT_PREFS.setdefault(name, value)
    prefs_panels.SUPPORTED_PREFS.update(PREFS)
    prefs_panels.add_overlay(__name__, PERL_PANEL_URL, _overlay_node(), after="defaultPerlInterpreterGroupBox")
    prefs_panels.PANEL_SCRIPTS[PERL_PANEL_URL] = _panel_script_class()

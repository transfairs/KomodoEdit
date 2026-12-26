"""ko.perldevkit.info and .guiInfo (perldevkit/content/info.js): where
a Perl Dev Kit is installed and which of its tools are there, plus the
sysdata/pdk.py checks (the PerlApp found, its license and version) that
the launchers and the PerlApp dialog make.

A PDK installation is a directory with the tools in bin/ (perlapp,
perlfb, ...; .exe on Windows) and PAI in lib/pai (bin/lib/pai.exe on
Windows). Its location is the pref's, else the other pref's, else the
first installation found on PATH (from where perlapp or perlfb is).
"""
import logging
import os
import re
import subprocess
import sys

from qtedit import shell, which

log = logging.getLogger("qtedit.perldevkit")

WINDOWS = sys.platform.startswith("win")
MAC = sys.platform == "darwin"

# The Deployment/Pro installation (perlapp & co.) and the Productivity
# one (the GUI tools: Filter Builder, VBScript Converter, PerlCov).
LOCATION_PREF = "pdkLocation"
GUI_LOCATION_PREF = "pdkGuiLocation"
INSTALLED_PREF = "pdk_installed"
PERL_PREF = "perlDefaultInterpreter"
MAC_INSTALL_DIR = "/usr/local/PDK"  # bug 80816: hard to find otherwise

# Tests point this at their fake installations: the directories searched
# instead of the user environment's PATH.
SEARCH_PATH = None


def search_path(prefs=None):
    if SEARCH_PATH is not None:
        return list(SEARCH_PATH)
    from qtedit import environ
    env = environ.user_environment(prefs) if prefs is not None else environ.user_environment()
    return [p for p in env.get("PATH", "").split(os.pathsep) if p]


def exe_name(app):
    return app + ".exe" if WINDOWS else app


def which_all(name, path):
    try:
        return which.whichall(name, path=path, exts=[".exe"] if WINDOWS else None)
    except Exception:  # an unreadable PATH entry: nothing found there
        return []


def which_one(name, path):
    found = which_all(name, path)
    return found[0] if found else None


class DevKitInfo:
    """PDKInfo / TDKInfo: one installation's location (memoized until
    its prefs change) and its tools."""

    mac_install_dir = MAC_INSTALL_DIR

    def __init__(self, primary_pref, fallback_pref, primary_exe, fallback_exe, prefs=None):
        self.primary_pref = primary_pref
        self.fallback_pref = fallback_pref
        self.primary_exe = primary_exe
        self.fallback_exe = fallback_exe
        self._prefs = prefs
        self._cache = {}
        self._installation_paths = None

    @property
    def prefs(self):
        if self._prefs is not None:
            return self._prefs
        from qtedit.prefs import get_global_prefs
        return get_global_prefs()

    def watched_prefs(self):
        return tuple(p for p in (self.primary_pref, self.fallback_pref) if p)

    def clear(self):
        """The observer's reset when a location pref changed."""
        self._cache = {}

    def cached(self, key):
        return self._cache.get(key)

    def remember(self, key, value):
        self._cache[key] = value

    def location(self):
        """getLocation: the pref's directory, the fallback pref's, else
        the first installation found; None without any."""
        if "location" in self._cache:
            return self._cache["location"]
        location = self.prefs.get(self.primary_pref, "") or ""
        if not location and self.fallback_pref:
            location = self.prefs.get(self.fallback_pref, "") or ""
        if not location:
            found = self.installation_paths()
            location = found[0] if found else ""
        location = location or None
        self._cache["location"] = location
        return location

    def app_path(self, location, app):
        """appPath: <location>/bin/<app>[.exe]."""
        if not location:
            return None
        return os.path.join(location, "bin", exe_name(app))

    def get_app_path(self, app):
        entry = self._cache.setdefault(("app", app), {})
        if "path" not in entry:
            entry["path"] = self.app_path(self.location(), app)
        return entry["path"]

    def has_app(self, app):
        """hasApp: the tool exists in the installation (only a found one
        is remembered, so an installation made later is noticed)."""
        entry = self._cache.setdefault(("app", app), {})
        if entry.get("exists"):
            return True
        path = self.get_app_path(app)
        if not path:
            return False
        entry["exists"] = os.path.isfile(path)
        return entry["exists"]

    def exists(self, location):
        """Is `location` an installation (overridden)."""
        raise NotImplementedError

    @staticmethod
    def base_dir(exe):
        """<installation>/bin/<exe> -> <installation>."""
        return os.path.dirname(os.path.dirname(exe))

    def installation_paths(self, refresh=False):
        """installationPaths: the installations of the tools found on
        PATH (and the Mac's hard-wired one), each once."""
        if not refresh and self._installation_paths is not None:
            return list(self._installation_paths)
        path = search_path(self._prefs)
        found = []
        for exe in which_all(self.primary_exe, path) + which_all(self.fallback_exe, path):
            base = self.base_dir(os.path.abspath(exe))
            if base not in found:
                found.append(base)
        if MAC:
            bin_dir = os.path.join(self.mac_install_dir, "bin")
            if (os.path.exists(os.path.join(bin_dir, self.primary_exe))
                    or os.path.exists(os.path.join(bin_dir, self.fallback_exe))) \
                    and self.mac_install_dir not in found:
                found.append(self.mac_install_dir)
        self._installation_paths = found
        if refresh:
            # A location taken from the old list is looked for again.
            self._cache.pop("location", None)
        return list(found)


class PDKInfo(DevKitInfo):
    def pai_path(self, location):
        """PAIPath: <location>/lib/pai, <location>/bin/lib/pai.exe on
        Windows."""
        if not location:
            return None
        if WINDOWS:
            return os.path.join(location, "bin", "lib", "pai.exe")
        return os.path.join(location, "lib", "pai")

    def get_pai_path(self):
        return self.pai_path(self.location())

    def exists(self, location):
        path = self.pai_path(location)
        return bool(path) and os.path.exists(path)


_info = None
_gui_info = None


def info():
    """ko.perldevkit.info: the Deployment/Pro installation."""
    global _info
    if _info is None:
        _info = PDKInfo(LOCATION_PREF, GUI_LOCATION_PREF, "perlapp", "perlfb")
    return _info


def gui_info():
    """ko.perldevkit.guiInfo: the Productivity installation."""
    global _gui_info
    if _gui_info is None:
        _gui_info = PDKInfo(GUI_LOCATION_PREF, LOCATION_PREF, "perlfb", "perlapp")
    return _gui_info


def reset():
    """Forget the installations (tests; a pref change clears less)."""
    global _info, _gui_info
    _info = _gui_info = None


def location_pref_changed():
    """The observer of pdkLocation and pdkGuiLocation. Each info falls
    back to the other pref, so both forget their location."""
    for item in (_info, _gui_info):
        if item is not None:
            item.clear()


# -- sysdata/pdk.py ---------------------------------------------------------------------

# The tools the PerlApp dialog builds with (sysdata "pdk.perlapp" ...):
# dialog type -> executable.
TOOLS = {"app": "perlapp", "ctrl": "perlctrl", "svc": "perlsvc", "net": "plc", "tray": "perltray"}
LICENSE_WARNINGS = ("You don't seem to have a valid license.",
                    "Your license does not cover this version of the product.")
# "PerlApp 5.0.3 build 503 ...", "(PerlApp version: 3.0.1 ..." (Komodo's
# second pattern wanted ")" right after the number, which its own example
# doesn't have).
VERSION_PATTERNS = (r"PerlApp (?P<version>[0-9.]+)", r"\(PerlApp version: (?P<version>[0-9.]+)")


def find_tools(bin_dir=None, prefs=None):
    """{type: path or None}, found in `bin_dir` (pdk.perlbinpath), else
    on PATH."""
    path = [bin_dir] if bin_dir else search_path(prefs)
    return {kind: which_one(exe, path) for kind, exe in TOOLS.items()}


def license_and_version(perlapp, env=None):
    """_getLicenseAndVersionInfo: (have a license, version string or
    None) from `perlapp --version`."""
    if not perlapp:
        return False, None
    try:
        proc = subprocess.run([perlapp, "--version"], stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=30, env=env, creationflags=shell.NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("%s --version: %s", perlapp, exc)
        return False, None
    output = proc.stdout.decode("utf-8", "replace")
    error = proc.stderr.decode("utf-8", "replace")
    # PerlApp 4.x put the license warning on stdout.
    first_lines = [text.splitlines()[0] for text in (output, error) if text.strip()]
    if any(warning in line for warning in LICENSE_WARNINGS for line in first_lines):
        return False, None
    for pattern in VERSION_PATTERNS:
        match = re.search(pattern, output)
        if match:
            return True, match.group("version")
    return True, None


def version_number(version):
    """parseFloat: "5.0.3" -> 5.0, "4.1.2" -> 4.1; 0.0 if unknown."""
    match = re.match(r"\s*(\d+(?:\.\d+)?)", version or "")
    return float(match.group(1)) if match else 0.0


def perl_interpreter(prefs=None):
    """The perlDefaultInterpreter pref, else perl on PATH."""
    from qtedit.prefs import get_global_prefs
    prefs = prefs or get_global_prefs()
    interp = prefs.get(PERL_PREF, "") or ""
    if interp:
        return interp
    return which_one("perl", search_path(prefs))

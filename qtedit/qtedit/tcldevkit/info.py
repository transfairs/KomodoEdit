"""ko.tcldevkit.info (tcldevkit/content/info.js): where the Tcl Dev Kit
is installed: the tdkLocation pref, else the first installation found
on PATH (from where tclapp or tclchecker is). An installation has its
tools in bin/ (.exe on Windows) and is recognized by its TclApp."""
import os

from qtedit.perldevkit.info import DevKitInfo

LOCATION_PREF = "tdkLocation"
INSTALLED_PREF = "tdk_installed"
MAC_INSTALL_DIR = "/usr/local/TDK"


class TDKInfo(DevKitInfo):
    mac_install_dir = MAC_INSTALL_DIR

    def exists(self, location):
        path = self.app_path(location, "tclapp")
        return bool(path) and os.path.exists(path)


_info = None


def info():
    global _info
    if _info is None:
        _info = TDKInfo(LOCATION_PREF, None, "tclapp", "tclchecker")
    return _info


def reset():
    global _info
    _info = None


def location_pref_changed():
    if _info is not None:
        _info.clear()

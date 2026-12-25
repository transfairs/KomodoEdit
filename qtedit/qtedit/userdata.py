"""qtedit's profile directories: Qt's standard locations, or the one
directory QTEDIT_USERDATADIR names (Komodo's KOMODO_USERDATADIR). The
tests use it on Windows and macOS, where Qt does not read the XDG
variables that keep them out of the user's own profile on Linux."""
import os

from PySide6.QtCore import QStandardPaths

ENV = "QTEDIT_USERDATADIR"


def location(kind):
    """QStandardPaths.writableLocation(kind), under QTEDIT_USERDATADIR
    when that is set (the cache in its "cache" subdirectory)."""
    base = os.environ.get(ENV)
    if not base:
        return QStandardPaths.writableLocation(kind)
    if kind == QStandardPaths.StandardLocation.CacheLocation:
        return os.path.join(base, "cache")
    return base

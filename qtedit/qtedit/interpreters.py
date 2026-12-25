"""koAppInfoEx for the interpreter preference pages: which interpreters
are installed (FindExecutables) and which versions they are
(getVersionForBinary, isSupportedBinary).

The candidates are looked up on the user's PATH (the environment
toolbox commands and linters run with), as Komodo's _userPath.
"""
import os
import re
import subprocess

from qtedit import environ, shell, which


class AppInfo:
    """One koAppInfoEx?app=... class."""

    def __init__(self, language, exenames, pref, min_version=None, max_version=None,
                 version_check_listing=False, version_args=None, version_pattern=None, go_tool=False):
        self.language = language
        self.exenames = exenames
        self.pref = pref  # defaultInterpreterPrefName
        self.min_version = min_version  # minVersionSupported
        self.max_version = max_version  # maxVersionTuple
        # versionCheckExecutables: list only supported versions.
        self.version_check_listing = version_check_listing
        self.version_args = version_args
        self.version_pattern = version_pattern
        # installed by `go install`: also looked for in $GOPATH/bin
        self.go_tool = go_tool

    def version(self, exe, prefs=None):
        """getVersionForBinary: the version string, "" if unknown."""
        if not exe or not os.path.isfile(exe):
            return ""
        key = (exe, _mtime(exe))
        if key not in _version_cache:
            _version_cache[key] = self._version(exe, prefs)
        return _version_cache[key]

    def _version(self, exe, prefs):
        env = environ.user_environment(prefs) if prefs is not None else dict(os.environ)
        cwd = None
        if self.language == "Go":
            env["GOROOT"] = os.path.dirname(os.path.dirname(exe))
        elif self.language in ("Python", "Python3"):
            cwd = os.path.dirname(exe)  # no stray DLL from the cwd
        try:
            proc = subprocess.run([exe] + self.version_args, cwd=cwd, env=env,
                                  stdin=subprocess.DEVNULL, capture_output=True, timeout=10,
                                  creationflags=shell.NO_WINDOW)
        except (OSError, subprocess.SubprocessError):
            return ""
        out = proc.stdout.decode("utf-8", "replace")
        m = re.search(self.version_pattern, out)
        return m.group(1) if m else ""

    def is_supported(self, exe, prefs=None):
        """isSupportedBinary: min_version <= version <= max_version."""
        if self.min_version is None:
            return True
        parts = version_tuple(self.version(exe, prefs))
        if not parts:
            return False
        if parts < self.min_version:
            return False
        return self.max_version is None or parts <= self.max_version

    def find_executables(self, prefs=None):
        """FindExecutables: every exename on the user's PATH (only the
        supported ones where Komodo checks), the configured interpreter
        first."""
        path = _user_path(prefs)
        if self.go_tool:
            path += go_bin_dirs(environ.user_environment(prefs) if prefs is not None else os.environ)
        found = []
        for count, name in enumerate(self.exenames):
            for exe in which.whichall(name, path=path):
                if self.version_check_listing and not self.is_supported(exe, prefs):
                    continue
                found.append(os.path.normpath(exe))
            if count == 0 and prefs is not None:
                pref_exe = prefs.get(self.pref) or ""
                if pref_exe and os.path.exists(pref_exe):
                    if pref_exe in found:
                        found.remove(pref_exe)
                    found.insert(0, pref_exe)
        unique = []
        for exe in found:
            if exe not in unique:
                unique.append(exe)
        return unique


_version_cache = {}


def _mtime(path):
    try:
        return os.stat(path).st_mtime
    except OSError:
        return None


def _user_path(prefs):
    env = environ.user_environment(prefs) if prefs is not None else os.environ
    return env.get("PATH", "").split(os.pathsep)


def go_bin_dirs(env):
    """Where `go install` puts tools: the bin directory of each $GOPATH
    entry, $HOME/go/bin when GOPATH is not set (Go's default)."""
    gopath = env.get("GOPATH") or os.path.join(os.path.expanduser("~"), "go")
    return [os.path.join(d, "bin") for d in gopath.split(os.pathsep) if d]


def version_tuple(version):
    """split_short_ver(intify=True): "5.36.0" -> (5, 36, 0), "2.6rc2" ->
    (2, 6)."""
    parts = []
    for piece in version.split("."):
        m = re.match(r"\d+", piece)
        if not m:
            break
        parts.append(int(m.group()))
        if m.end() != len(piece):
            break
    return tuple(parts)


_PYTHON_VERSION = (["-c", "import sys; sys.stdout.write(sys.version)"], r"^(\d+\.\d+)")

APP_INFOS = {
    "Perl": AppInfo("Perl", ["perl"], "perlDefaultInterpreter", (5, 6),
                    version_args=["-v"],
                    version_pattern=r"This is perl(?:, v(?:ersion )?| \d+, version \d+, subversion \d+ \(v)([0-9._]+)"),
    "Python": AppInfo("Python", ["python", "python2"], "pythonDefaultInterpreter", (2, 4), (2, 99, 99),
                      version_check_listing=True, version_args=_PYTHON_VERSION[0],
                      version_pattern=_PYTHON_VERSION[1]),
    "Python3": AppInfo("Python3", ["python3", "python"], "python3DefaultInterpreter", (3, 0), (3, 99, 99),
                       version_check_listing=True, version_args=_PYTHON_VERSION[0],
                       version_pattern=_PYTHON_VERSION[1]),
    "Ruby": AppInfo("Ruby", ["ruby"], "rubyDefaultInterpreter", (1, 8, 4),
                    version_args=["-v"], version_pattern=r"ruby ([\w.]+) "),
    "PHP": AppInfo("PHP", ["php", "php4", "php-cli", "php-cgi"], "phpDefaultInterpreter", (4, 4),
                   version_args=["-n", "-r", 'echo phpversion(), "\\n";'], version_pattern=r"^(\S+)"),
    "NodeJS": AppInfo("NodeJS", ["node"], "nodejsDefaultInterpreter", (0, 4),
                      version_args=["-v"], version_pattern=r"^v([\w.]+)"),
    "Go": AppInfo("Go", ["go"], "golangDefaultLocation", (1, 0),
                  version_args=["version"], version_pattern=r"go version\s+go\s*(\d+(?:\.\d+){0,2})"),
    "Gocode": AppInfo("Gocode", ["gocode"], "gocodeDefaultLocation", go_tool=True),
    "Godef": AppInfo("Godef", ["godef"], "godefDefaultLocation", go_tool=True),
}

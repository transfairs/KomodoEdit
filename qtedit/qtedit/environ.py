"""The user environment of the processes qtedit starts (koEnviron.py).

Komodo keeps the environment it started with (the "startup
environment", koUserEnviron._origStartupEnv) and overrides it with the
pref userEnvironmentStartupOverride: lines of NAME=VALUE, where an
empty value removes the variable and $NAME / $(NAME) refer to the
variables so far (KoEnvironUtils.MergeEnvironmentStrings). Without
overrides, /usr/local/bin is appended to PATH on Linux and macOS
(userEnvironmentAllowImplicitPATHAdditions, Komodo bug 80656).
"""
import os
import re
import sys

_WINDOWS = sys.platform.startswith("win")
if _WINDOWS:
    _ENV_STR_RE = re.compile(r"^(?P<name>[^&=\r\n\t]+)=(?P<value>.*)$")
    _SKIP_RES = []
    _REF_RE = re.compile(r"(?P<ref>%(?P<name>[^&=\r\n\t%]+)%)")
else:
    _ENV_STR_RE = re.compile(r"^(?P<name>\w+)=(?P<value>.*)$")
    _SKIP_RES = [re.compile(r"^[_\w]+=\(\).*$"), re.compile(r"^\s+.*$"),
                 re.compile(r"^{.*$"), re.compile(r"^}$")]  # shell function definitions
    _REF_RE = re.compile(r"(?P<ref>\$\b(?P<name>\w+)\b|\$\((?P<name2>\w+)\))")

_IMPLICIT_PATH_ADDITIONS = {
    "darwin": ["/usr/local/bin", "/opt/local/bin"],
    "linux": ["/usr/local/bin"],
}

# koUserEnviron._removeProtectedVars: the launcher's own variables.
_PROTECTED_NAMES = {"_"}
_PROTECTED_PREFIXES = ("MOZILLA_", "XRE_", "MRE_", "MOZ_", "KOMODO_")


def _startup_environment(environ):
    return {name: value for name, value in environ.items()
            if name not in _PROTECTED_NAMES and not name.startswith(_PROTECTED_PREFIXES)}


STARTUP_ENVIRONMENT = _startup_environment(os.environ)


def normalize_name(name):
    """Names are case-insensitive on Windows (koEnvView)."""
    return name.upper() if _WINDOWS else name


def parse_env_str(line):
    """koEnviron._ParseBashEnvStr: (name, value), or None."""
    if any(skip.search(line) for skip in _SKIP_RES):
        return None
    match = _ENV_STR_RE.search(line)
    if not match:
        return None
    return normalize_name(match.group("name")), match.group("value")


def _interpolate(value, env):
    """KoEnvironUtils._Interpolate: undefined references stay as they are."""
    replacements = {}
    for match in _REF_RE.finditer(value):
        name = normalize_name(match.group("name") or match.group("name2"))
        if name in env:
            replacements[match.group("ref")] = env[name]
    for old, new in replacements.items():
        value = value.replace(old, new)
    return value


def merge(base, lines):
    """KoEnvironUtils.MergeEnvironmentStrings, on a dict."""
    env = dict(base)
    for line in lines:
        item = parse_env_str(line)
        if item is None:
            continue
        name, value = item
        if value == "":
            env.pop(name, None)
        else:
            env[name] = _interpolate(value, env)
    return env


def override_lines(text):
    return re.split(r"\r?\n|\r", text or "")


def user_environment(prefs=None, startup=None):
    """koUserEnviron._updateWithUserOverrides: the environment for the
    processes qtedit starts, as a dict."""
    if prefs is None:
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
    env = dict(STARTUP_ENVIRONMENT if startup is None else startup)
    have_path_override = False
    overrides = prefs.get("userEnvironmentStartupOverride", "") or ""
    if overrides:
        env = merge(env, override_lines(overrides))
        # Komodo checks the merged environment, not the override lines: any
        # override with a PATH left counts as a PATH override.
        have_path_override = "PATH" in env
    platform = "linux" if sys.platform.startswith("linux") else sys.platform
    additions = _IMPLICIT_PATH_ADDITIONS.get(platform, [])
    if (additions and not have_path_override
            and prefs.get("userEnvironmentAllowImplicitPATHAdditions", True) is not False):
        path = env.get("PATH", "").split(os.pathsep)
        for directory in additions:
            if directory not in path:
                path.append(directory)
        env["PATH"] = os.pathsep.join(p for p in path if p)
    return env


def process_environment(prefs=None):
    """user_environment() as a QProcessEnvironment."""
    from PySide6.QtCore import QProcessEnvironment
    result = QProcessEnvironment()
    for name, value in user_environment(prefs).items():
        result.insert(name, value)
    return result

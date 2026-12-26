"""Komodo IDE's state tool SDK (modules/state/content/js/sdk/tool.js):
ActiveState's `state` command line tool, run for its JSON output.

The calls are Komodo's, with `--output=json` where Komodo asked for
its own `--output=editor.v0` format (either shape is read: a list, or
an object holding the list or the object). Everything here runs the
tool synchronously: the window's controller (controller.py) calls it
in worker threads.

The State Tool's own login (`state auth`) is used. Komodo set
ACTIVESTATE_CLI_CONFIGDIR to a directory of its profile and passed the
API and private keys of its own ActiveState account
(ACTIVESTATE_API_KEY, ACTIVESTATE_PRIVATE_KEY); qtedit has no such
account, so a command the Platform refuses for want of a login says so
(unauthenticated(), the controller's notification) instead.
"""
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import threading
import urllib.parse
from dataclasses import dataclass

WINDOWS = sys.platform.startswith("win")

PREF = "statetoolDefaultbinary"
VERBOSE_PREF = "state.verbose"
UNSAFE_VERBOSE_PREF = "state.verbose.unsafe"
INSTALL_URL_PREF = "state.install.url"
SEEN_PREF = "state.dynbtn.seen"
EDIT_SCRIPT_DONOTASK = "state.editscript.donotask"
ADD_PLATFORM_DONOTASK = "add_platform"

CONFIG_NAMES = ("activestate.yaml", "activestate.yml")
ACTIVATED_MARKER = "[activated-JSON]"
# The variables an activated shell sets: the State Tool refuses to run
# "inside an activated state" while they are there.
ACTIVATED_NAMES = ("ACTIVESTATE_ACTIVATED", "ACTIVESTATE_ACTIVATED_ID")

PYTHON3 = "Python3"  # state.properties python3
PERL = "Perl"  # state.properties perl

# prefs.p.xml
DEFAULT_PREFS = {
    PREF: "",
    VERBOSE_PREF: False,
    UNSAFE_VERBOSE_PREF: False,
    SEEN_PREF: False,
    "platform.doc.site": "https://docs.activestate.com/",
    "state.doc.site.path": "komodo/12/state-integration",
    "platform.api.url": "https://platform.activestate.com//api/v1",
    "platform.url": "https://platform.activestate.com/",
    INSTALL_URL_PREF: ("https://platform.activestate.com/dl/cli/install.ps1" if WINDOWS
                       else "https://platform.activestate.com/dl/cli/install.sh"),
    # One year from 2019 Dec 31 (ms): the platform sections said "New!"
    # before then.
    "platform_not_new": "1609372800000",
}

# Komodo's commands.
SCRIPTS = ["scripts", "--output=json"]
SECRETS = ["secrets", "--output=json"]
ORGANIZATIONS = ["organizations", "--output=json"]
AUTH = ["auth", "--output=json"]
JWT = ["export", "jwt", "--output=json"]
PULL = ["pull", "--output=json"]
PUSH = ["push"]
VERSION = ["--version"]
FORK_NAME_TAKEN = -16  # the Platform's error code for a project name in use


def get_secret_args(namespace):
    return ["secrets", "get", namespace, "--output=json"]


def set_secret_args(scope, name, value):
    return ["secrets", "set", f"{scope}.{name}", value]


def fork_args(namespace, name=None, org=None, private=False):
    args = ["fork", namespace, "--output=json"]
    if name is not None:
        args.append("--name=" + name)
    if org is not None:
        args.append("--org=" + org)
    if private:
        args.append("--private")
    return args


def init_args(organization, project, language, path):
    return ["init", f"{organization}/{project}", "--language", language, "--path", path, "--skeleton", "editor"]


def activate_args(path):
    return ["activate", "--path=" + path, "--output=json"]


def run_script_args(name, args=()):
    return ["run", name] + list(args)


def edit_script_args(name):
    return ["scripts", "edit", name]


# The binary -------------------------------------------------------------------


def _global_prefs():
    from qtedit.prefs import get_global_prefs
    return get_global_prefs()


def binary(prefs=None):
    """getStateBin: the statetoolDefaultbinary pref, else "state"."""
    prefs = prefs if prefs is not None else _global_prefs()
    return prefs.get(PREF, "") or "state"


def _search_path():
    try:
        from qtedit import environ
        return environ.user_environment().get("PATH", os.environ.get("PATH", ""))
    except Exception:  # no prefs yet: the process's own PATH
        return os.environ.get("PATH", "")


def find_on_path(name, path=None):
    from qtedit import which
    exts = [".exe", ".com", ".bat", ".cmd"] if WINDOWS else None
    try:
        return which.which(name, exts=exts, path=(path if path is not None else _search_path()).split(os.pathsep))
    except which.WhichError:
        return None


def is_executable(path):
    return bool(path) and os.path.isfile(path) and os.access(path, os.X_OK)


def resolved_binary(prefs=None):
    """The executable to start: the pref's file, else "state" on PATH;
    None when neither is there."""
    program = binary(prefs)
    if os.path.dirname(program):
        return program if is_executable(program) else None
    return find_on_path(program)


def installed(prefs=None):
    """installed: the binary exists and is executable, or is on PATH."""
    return resolved_binary(prefs) is not None


def known_paths():
    """deps.getDependencyPaths("state") (prefs.p.xml's dependency "state":
    the executable on PATH, in /usr/local/bin and ~/.local/bin, or in
    %APPDATA%\\ActiveState\\bin)."""
    found = []
    name = "state.exe" if WINDOWS else "state"
    dirs = ([os.path.join(os.environ.get("APPDATA", ""), "ActiveState", "bin")] if WINDOWS
            else ["/usr/local/bin", os.path.expanduser("~/.local/bin")])
    candidates = [find_on_path("state")] + [os.path.join(d, name) for d in dirs]
    for path in candidates:
        if path and is_executable(path) and path not in found:
            found.append(path)
    return found


def env_overrides(prefs=None):
    """getEnv's own variables: never "already activated", VERBOSE with
    the state.verbose pref."""
    result = {name: "" for name in ACTIVATED_NAMES}
    try:
        prefs = prefs if prefs is not None else _global_prefs()
        if prefs.get(VERBOSE_PREF, False):
            result["VERBOSE"] = "true"
    except Exception:  # no prefs yet (early start): not verbose
        pass
    return result


def environment(prefs=None, extra=None):
    """getEnv: the user environment (with the activated runtime's
    variables) without the activated-shell variables."""
    from qtedit import environ
    try:
        env = environ.user_environment(prefs)
    except Exception:  # no prefs: the process's own
        env = dict(os.environ)
    for name in ACTIVATED_NAMES:
        env.pop(name, None)
    for name, value in env_overrides(prefs).items():
        if value:
            env[name] = value
    for name, value in (extra or {}).items():
        if value is None:
            env.pop(name, None)
        else:
            env[name] = str(value)
    return env


# Running it ------------------------------------------------------------------------


@dataclass
class Result:
    code: int
    stdout: str = ""
    stderr: str = ""

    @property
    def ok(self):
        return self.code == 0


class Process:
    """A running `state` command (runSh), killable from another thread."""

    def __init__(self):
        self._process = None
        self._lock = threading.Lock()
        self.killed = False

    def kill(self):
        with self._lock:
            self.killed = True
            if self._process is not None and self._process.poll() is None:
                self._process.kill()

    def attach(self, process):
        with self._lock:
            self._process = process
            if self.killed:
                process.kill()


_ANSI = re.compile(r"\x1B\[[0-9;?]*[A-Za-z]")
_CURSOR = re.compile(r"\[\dA\[J")


def filter_ansi(text):
    """filterANSI: colors and the cursor movements of the progress bars."""
    if not text:
        return text or ""
    return _CURSOR.sub("", _ANSI.sub("", text))


def run(args, cwd=None, prefs=None, env=None, on_output=None, process=None, timeout=None):
    """runSh: `state` with args in cwd (None: the home directory), a
    Result (code -1 with the reason when it can't start). on_output gets
    the output (both streams) as it comes, without colors."""
    program = resolved_binary(prefs)
    if program is None:
        return Result(-1, "", f"The State Tool ({binary(prefs)}) could not be found.")
    environment_ = environment(prefs, env)
    kwargs = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if WINDOWS else {}
    try:
        popen = subprocess.Popen([program] + list(args), cwd=cwd or os.path.expanduser("~"), env=environment_,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs)
    except OSError as exc:
        return Result(-1, "", str(exc))
    if process is not None:
        process.attach(popen)
    chunks = {"out": [], "err": []}

    def pump(stream, key):
        for raw in iter(stream.readline, b""):
            text = filter_ansi(raw.decode("utf-8", "replace"))
            chunks[key].append(text)
            if on_output is not None:
                on_output(text)
        stream.close()
    threads = [threading.Thread(target=pump, args=(popen.stdout, "out"), daemon=True),
               threading.Thread(target=pump, args=(popen.stderr, "err"), daemon=True)]
    for thread in threads:
        thread.start()
    try:
        code = popen.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        popen.kill()
        code = popen.wait()
    for thread in threads:
        thread.join()
    # proc.kill() gave Komodo a null code, a success.
    if process is not None and process.killed:
        code = 0
    return Result(code, "".join(chunks["out"]), "".join(chunks["err"]))


# Reading the output ------------------------------------------------------------------


def load_json(text):
    """loadJson: the JSON the tool printed (the whole output, else its last
    line that is JSON, else from its first "{" or "["), or None."""
    text = filter_ansi(text or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        pass
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line[:1] in "{[":
            try:
                return json.loads(line)
            except ValueError:
                continue
    starts = [i for i in (text.find("{"), text.find("[")) if i != -1]
    if starts:
        try:
            return json.loads(text[min(starts):])
        except ValueError:
            pass
    return None


def rows(data):
    """A list from either shape: the list itself, or the first list in an
    object (its "data" first)."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        if "data" in data:
            return rows(data["data"])
        for value in data.values():
            if isinstance(value, list):
                return value
    return []


def _field(row, *names, default=""):
    lowered = {str(k).lower().replace("_", ""): v for k, v in row.items()}
    for name in names:
        key = name.lower().replace("_", "")
        if key in lowered and lowered[key] is not None:
            return lowered[key]
    return default


def scripts_from(data):
    """state scripts: [{name, description}]."""
    result = []
    for row in rows(data):
        if isinstance(row, str):
            result.append({"name": row, "description": ""})
        elif isinstance(row, dict) and _field(row, "name"):
            result.append({"name": str(_field(row, "name")), "description": str(_field(row, "description"))})
    return result


def secret_from(row):
    """A secret: {name, scope, value, description} (scope "user" or
    "project"; a "scope.name" name split)."""
    if not isinstance(row, dict):
        return None
    if "secret" in row and isinstance(row["secret"], dict):
        row = row["secret"]
    name = str(_field(row, "name"))
    scope = str(_field(row, "scope")).lower()
    if not scope and "." in name:
        scope, name = name.split(".", 1)
    if not name:
        return None
    value = _field(row, "value", default=None)
    return {"name": name, "scope": scope or "user", "value": "" if value is None else str(value),
            "description": str(_field(row, "description"))}


def secrets_from(data):
    return [s for s in (secret_from(row) for row in rows(data)) if s is not None]


def organizations_from(data):
    """state organizations: [{label, value, private}] for the destination
    lists ("<name> (Organization)")."""
    result = []
    for row in rows(data):
        if not isinstance(row, dict):
            continue
        urlname = _field(row, "URLName", "url_name", "urlname", "orgName")
        if not urlname:
            continue
        result.append({"value": str(urlname), "name": str(_field(row, "name", default=urlname) or urlname),
                       "private": bool(_field(row, "privateProjects", "private", default=False))})
    return result


def user_from(data):
    """state auth: the user, {value, name, private}, or None."""
    if isinstance(data, dict) and isinstance(data.get("data"), dict):
        data = data["data"]
    if not isinstance(data, dict):
        return None
    urlname = _field(data, "urlname", "URLName", "url_name", "username")
    if not urlname:
        return None
    return {"value": str(urlname), "name": str(_field(data, "username", default=urlname) or urlname),
            "private": bool(_field(data, "privateProjects", "private", default=False))}


def pull_changed(data):
    """state pull: whether the runtime changed (result.changed)."""
    if isinstance(data, dict):
        if isinstance(data.get("result"), dict):
            return bool(data["result"].get("changed"))
        return bool(data.get("changed"))
    return False


def error_code(data):
    """result.error.code (also a top level "code")."""
    if not isinstance(data, dict):
        return None
    error = data.get("error")
    if isinstance(error, dict) and "code" in error:
        return error.get("code")
    return data.get("code")


def fork_name_taken(stdout, stderr=""):
    """A fork refused because the name is in use: error code -16 (or the
    message saying so, for a tool that prints no code)."""
    if error_code(load_json(stdout)) == FORK_NAME_TAKEN:
        return True
    return bool(re.search(r"already (exists|in use|taken)", (stdout or "") + (stderr or ""), re.I))


_UNAUTHENTICATED = re.compile(r"not (been )?authenticated|not logged in|unauthori[sz]ed|please (log ?in|"
                              r"authenticate)|state auth\b|login required|authentication required", re.I)


def unauthenticated(text):
    """Whether a failure says the user is not logged in to the Platform."""
    return bool(_UNAUTHENTICATED.search(text or ""))


def activated_environment(stdout):
    """activate's processOutput: the variables after "[activated-JSON]"
    (or a JSON object of name/value strings, a "env"/"environment"
    object in it), or None."""
    text = filter_ansi(stdout or "")
    if ACTIVATED_MARKER in text:
        text = text.split(ACTIVATED_MARKER, 1)[1]
    data = load_json(text)
    if isinstance(data, dict):
        for key in ("env", "environment", "variables"):
            if isinstance(data.get(key), dict):
                data = data[key]
                break
        if data and all(isinstance(k, str) for k in data):
            return {k: "" if v is None else str(v) for k, v in data.items()
                    if k and k != "undefined" and not isinstance(v, (dict, list))}
    return None


def jwt_from(stdout):
    data = load_json(stdout)
    if isinstance(data, str):
        return data.strip()
    if isinstance(data, dict):
        value = _field(data, "jwt", "token", "data", default="")
        if isinstance(value, str):
            return value.strip()
    return (stdout or "").strip()


def first_line(text):
    return (text or "").split("\n")[0]


# activestate.yaml --------------------------------------------------------------------


def _local(path):
    if path and path.startswith("file:"):
        from PySide6.QtCore import QUrl
        return QUrl(path).toLocalFile()
    return path


def config_file(path):
    """getConfigFile: the activestate.yaml (or .yml) in path's directory or
    one above it, or None."""
    path = _local(path)
    if not path or not os.path.exists(path):
        return None
    path = os.path.abspath(path)
    if os.path.isfile(path):
        path = os.path.dirname(path)
    while True:
        for name in CONFIG_NAMES:
            candidate = os.path.join(path, name)
            if os.path.isfile(candidate):
                return candidate
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


def is_project(path):
    return config_file(path) is not None


_PROJECT_URL = re.compile(r"^\s*project:\s*['\"]?([^?\s'\"]+)", re.M)


def project_url(config_path):
    """getProjectURL: the activestate.yaml's project URL (without its
    query), or None."""
    try:
        with open(config_path, encoding="utf-8") as f:
            text = f.read()
    except (OSError, TypeError):
        return None
    match = _PROJECT_URL.search(text)
    return match.group(1) if match else None


def manage_url(api_url, jwt, project):
    """manageProjectURL's address: log in with the JWT, then the project's
    customize page."""
    return f"{api_url}/login/jwt/{jwt}?redirectURL=" + urllib.parse.quote(project + "/customize", safe="")


# detectLanguage ------------------------------------------------------------------------

PYTHON_MARKERS = ("setup.py", "requirements.txt", "pyproject.toml", "tox.ini", "Pipfile", "pytest.ini", "pylintrc")
PERL_MARKERS = ("Makefile.pl", "Build.pl", "Construct", "Conscript")
TOTAL_CAP = 1000
MAX_DEPTH = 10


def language_extensions():
    """The extensions the factory file associations give Python3 and Perl,
    and the compiled Python ones."""
    exts = {PYTHON3: {"pyo", "pyc"}, PERL: set()}
    try:
        from qtedit import file_associations
        pairs = file_associations.factory_associations().items()
    except Exception:  # no association data: the usual ones
        pairs = [("*.py", PYTHON3), ("*.pyw", PYTHON3), ("*.pl", PERL), ("*.pm", PERL), ("*.t", PERL)]
    for pattern, language in pairs:
        if language in exts and pattern.startswith("*.") and "*" not in pattern[2:]:
            exts[language].add(pattern[2:].lower())
    return exts


def _marker_language(names):
    lowered = {n.lower() for n in names}
    if lowered & {m.lower() for m in PYTHON_MARKERS}:
        return PYTHON3
    if lowered & {m.lower() for m in PERL_MARKERS}:
        return PERL
    return None


def detect_language(directory):
    """detectLanguage: Python3 or Perl from the marker files in the
    directory, else from the more numerous of their files (at most 1000,
    10 levels down); None."""
    if not directory or not os.path.isdir(directory):
        return None
    try:
        names = os.listdir(directory)
    except OSError:
        return None
    language = _marker_language(names)
    if language:
        return language
    exts = language_extensions()
    counts = {PYTHON3: 0, PERL: 0}
    seen = 0
    base_depth = directory.rstrip(os.sep).count(os.sep)
    for root, dirs, files in os.walk(directory):
        if root.rstrip(os.sep).count(os.sep) - base_depth >= MAX_DEPTH:
            dirs[:] = []
        for name in files:
            ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
            matched = [lang for lang in (PYTHON3, PERL) if ext in exts[lang]]
            if not matched and _marker_language([name]) is None:
                continue
            seen += 1
            for lang in matched:
                counts[lang] += 1
            if seen >= TOTAL_CAP:
                break
        if seen >= TOTAL_CAP:
            break
    if not counts[PYTHON3] and not counts[PERL]:
        return None
    return PYTHON3 if counts[PYTHON3] > counts[PERL] else PERL


# install ----------------------------------------------------------------------------------


def install_location(profile_dir):
    """Where the installer puts the binary."""
    if WINDOWS:
        return os.path.join(os.environ.get("APPDATA", ""), "ActiveState", "bin", "state.exe")
    return os.path.join(profile_dir, "state", "state")


def install(url, profile_dir, fetch, on_output=None, prefs=None):
    """install: download the installer (fetch(url) -> bytes), run it (on
    Unix "-n -f -t <profile>/state", on Windows with PowerShell and
    NOPROMPT_INSTALL) and return the installed binary's path, or raise
    OSError with the reason."""
    data = fetch(url)
    name = os.path.basename(urllib.parse.urlparse(url).path) or ("install.ps1" if WINDOWS else "install.sh")
    with tempfile.TemporaryDirectory(prefix="qtedit-state-") as tmp:
        path = os.path.join(tmp, name)
        with open(path, "wb") as f:
            f.write(data if isinstance(data, bytes) else str(data).encode("utf-8"))
        target = install_location(profile_dir)
        env = environment(prefs)
        if WINDOWS:
            env["NOPROMPT_INSTALL"] = "true"
            powershell = r"C:\WINDOWS\SysNative\WindowsPowerShell\v1.0\powershell.exe"  # 64 bit
            argv = [powershell, "-ExecutionPolicy", "ByPass", "-File", path]
        else:
            os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            argv = [path, "-n", "-f", "-t", os.path.dirname(target)]
        try:
            done = subprocess.run(argv, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=1800)
        except (OSError, subprocess.SubprocessError) as exc:
            raise OSError(f"State tool install failed: {exc}") from exc
        if on_output is not None:
            for text in (done.stdout, done.stderr):
                if text:
                    on_output(filter_ansi(text.decode("utf-8", "replace")))
    if not os.path.exists(target):
        raise OSError("State tool install failed.  Please contact ActiveState support or review your logs.")
    return target

"""The Rails module's logic without a window (rails_init.js,
createRailsProject.js, pref-rails.js): the prefs, finding Ruby and
Rails, Rails' version, the commands of each Rails version, reading
config/database.yml and the strings of rails.properties.
"""
import os
import re
import subprocess
import sys

from qtedit import environ, shell

WINDOWS = sys.platform.startswith("win")

# -- prefs (setDefaultPreferences) --------------------------------------------------------

LOCATION_PREF = "rails.location"
DATABASE_PREF = "rails.database"
MYSQL_PREF = "rails.mysqlPath"
MYSQLADMIN_PREF = "rails.mysqladminPath"
ORACLE_PREF = "rails.oraclePath"
POSTGRESQL_PREF = "rails.postgresqlPath"
SQLITE2_PREF = "rails.sqlite2Path"
SQLITE3_PREF = "rails.sqlite3Path"
RUBY_PREF = "rubyDefaultInterpreter"
DEFAULTS = {
    LOCATION_PREF: "", DATABASE_PREF: "sqlite3",
    ORACLE_PREF: "", MYSQL_PREF: "", MYSQLADMIN_PREF: "", POSTGRESQL_PREF: "",
    SQLITE2_PREF: "", SQLITE3_PREF: "",
}
PREFS = tuple(DEFAULTS)

# pref-rails.xul's database menulist (data, label) and the path field of
# each database's deck page (pref, label).
DATABASES = [("mysql", "MySQL"), ("oracle", "Oracle"), ("postgresql", "PostgreSQL"),
             ("sqlite2", "SQLite2"), ("sqlite3", "SQLite3")]
DATABASE_PATHS = {
    "mysql": [(MYSQL_PREF, "Location of MySQL:"), (MYSQLADMIN_PREF, "Location of MySQLadmin:")],
    "oracle": [(ORACLE_PREF, "Location of oracle:")],
    "postgresql": [(POSTGRESQL_PREF, "Location of postgresql:")],
    "sqlite2": [(SQLITE2_PREF, "Location of Sqlite2:")],
    "sqlite3": [(SQLITE3_PREF, "Location of Sqlite3:")],
}
# createRailsProject's choice when rails.database is empty.
DATABASE_CHOICES = ["sqlite3", "mysql", "postgresql", "oracle", "sqlite2"]

# The Rails versions the commands differ for (getRailsVersionInRange(2, 5)):
# 2 (script/generate), 3 (script/rails), 4 and later (bin/rails).
MIN_VERSION, MAX_VERSION = 2, 5
MIN_RUBY = (1, 8, 6)

HELP_PAGE = ("railstut.html", "tutorial/")  # ko.help.open('railstut.html', 'tutorial/')
RAILS_PANEL = "RailsSettings"  # the Rails page's tree id
RUBY_PANEL = "rubyItem"  # the Ruby page's

# -- rails.properties ---------------------------------------------------------------------

STRINGS = {
    "Please use Preferences to specify rails location": "Please use Preferences to specify rails location.",
    "Where is mysqladmin located": "Where is mysqladmin located?",
    "Please specify the location of mysqladmin before continuing":
        "Please specify the location of mysqladmin before continuing.",
    "Komodo needs more information to finish Xing the database":
        "Komodo needs more information to finish %S the database",
    "No Rails Database has been set": "No Rails Database has been set",
    "The macro X cant be used with the Y": "The macro '%S' can't be used with the %S database",
    "No database specified for type X": "No database specified for type %S",
    "Sorry youll have to manually X database Y":
        "Sorry, you'll have to manually %S database \"%S\". Komodo Rails projects do not yet support automatic "
        "database manipulation for %S databases.",
    "Database Xing done": "Database %S done",
    "Please enter values for the X": "Please enter values for the %S",
    "Please enter a name for the X": "Please enter a name for the %S",
    "Please enter a name for a X": "Please enter a name for a %S",
    "No Komodo pref for Ruby was found": "No Komodo pref for Ruby was found",
    "Cant find file X": "Can't find file %S",
    "Komodo couldnt find any Ruby executable": "Komodo couldn't find any Ruby executable.",
    "Ruby not found": "Ruby not found.",
    "Running X e puts RUBY_VERSION failed to work": "Running `%S --version' failed to work.",
    "Unexpected result from running the current selected ruby":
        "Unexpected result from running the current selected ruby.",
    "Running rubyPath version gave unexpected output of Y": "Running `%S --version' gave unexpected output of %S.",
    "Komodo needs to work with at least version X of Ruby":
        "Komodo needs to work with at least version %S, but is currently pointing at version %S",
    "Ruby version X isnt supported by Komodo": "Ruby version %S isn't supported by Komodo",
    "Komodo is currently using the Ruby installation at X":
        "Komodo is currently using the Ruby installation at %S, but Rails isn't installed there.",
    "Rails not found in the currently selected Ruby configuration":
        "Rails not found in the currently selected Ruby configuration.",
    "Doing a partial install in a nonempty directory": "Doing a partial install in a non-empty directory",
    "The directory X isnt empty":
        "The directory %S isn't empty, so Komodo won't run `%S' there. If you need to, please switch to a "
        "command-line and run `%S' in the directory %S.",
    "Rails directory not empty": "Rails directory not empty",
    "Install here anyway": "Install here anyway?",
    "This is not a recommended name for a Rails project":
        "This is not a recommended name for a Rails project. The final part of a Rails directory project should "
        "be a valid identifier.",
    "Select a database": "Select a database",
    "Which database do you want to use for this project": "Which database do you want to use for this project?",
    "Sorry cant find a version of irb in the directory":
        "Sorry, can't find a version of irb in the directory %S. Please check the path to Ruby in the "
        "preferences section.",
    "Sorry debugging isnt available in Komodo":
        "Sorry, debugging isn't available in Komodo %S. Komodo IDE supports debugging.",
    "Internal error debugging isnt available in Komodo":
        "Internal error: debugging currently isn't available in Komodo %S. Komodo IDE supports debugging.",
    "Debugging not supported": "Debugging not supported",
    "Debugging is not supported in X edition of Komodo": "Debugging is not supported in %S edition of Komodo",
    "this": "this",
    "the X_productType_": "the %S",
    "Please choose a different port and retry this command": "Please choose a different port, and retry this command",
    "migrate to which version": "migrate to which version (blank=current)?",
    # qtedit's own
    "No Rails project": "Please open a Rails project (or a file in one) first.",
    "Rails 4 has no plugins":
        "Rails %S has no plugins: add the gem to the project's Gemfile and run `bundle install' instead.",
    "The X project is built": "The %S project is built",
}


def string(key, *args):
    """GetStringFromName / formatStringFromName: each %S by the next
    argument."""
    text = STRINGS.get(key, key)
    values = iter(str(a) for a in args)
    return re.sub(r"%S", lambda _m: next(values, "%S"), text)


class RailsError(Exception):
    """A problem shown to the user as is."""


class MissingInfoError(RailsError):
    """MissingInfoException: something to set in Preferences first."""

    def __init__(self, message, panel_id=None):
        super().__init__(message)
        self.panel_id = panel_id


# -- quoting and Komodo's command templates -----------------------------------------------

_NEEDS_QUOTES = re.compile(r"[^\w.:\-\"'\\/]")


def quote_if_needed(text):
    """quote_if_needed: in double quotes when it has more than word
    characters and . : - " ' \\ /."""
    text = "" if text is None else str(text)
    return f'"{text}"' if _NEEDS_QUOTES.search(text) else text


_CODE = re.compile(r"%([?*]?)\((.*?)\)")


def interpolate(raw, values):
    """interpolate: %(name) is values[name] quoted if necessary, %*(name)
    never quoted, %?(name) --name=<quoted value>, %% a "%"; a name
    without a value gives nothing. Anything else stays as it is."""
    result = []
    pos = 0
    while pos < len(raw):
        m = _CODE.match(raw, pos)
        if m:
            prefix, name = m.group(1), m.group(2)
            value = values.get(name) if values else None
            if value:
                value = str(value)
                if prefix == "*":
                    result.append(value)
                elif prefix == "?":
                    result.append(f"--{name}={quote_if_needed(value)}")
                else:
                    result.append(quote_if_needed(value))
            pos = m.end()
        elif raw.startswith("%%", pos):
            result.append("%")
            pos += 2
        else:
            nxt = raw.find("%", pos + 1 if raw[pos] == "%" else pos)
            if nxt < 0:
                nxt = len(raw)
            result.append(raw[pos:nxt])
            pos = nxt
    return "".join(result)


def command_line(argv):
    """An argument list as a shell command line, for the Command Output
    tab (its runner fills in %-codes: a "%" of ours is doubled)."""
    return " ".join(shell.quote(str(a)) for a in argv).replace("%", "%%")


def env_text(env):
    """{name: value} as NAME=VALUE lines."""
    return "\n".join(f"{name}={value}" for name, value in env.items())


def env_lines(env):
    """env_text for the runner, which fills in %-codes: "%" doubled."""
    return env_text(env).replace("%", "%%")


# -- finding programs ---------------------------------------------------------------------

SEARCH_PATH = None  # tests: the directories PATH lookups use instead of the user's PATH


def search_path(prefs=None):
    if SEARCH_PATH is not None:
        return list(SEARCH_PATH)
    return environ.user_environment(prefs).get("PATH", "").split(os.pathsep)


def find_on_path(name, prefs=None):
    """The first executable `name` on the user's PATH (looked at afresh
    each time: which.which keeps directory listings for a while)."""
    for directory in search_path(prefs):
        if not directory:
            continue
        found = executable_exists(os.path.join(directory, name))
        if found and (WINDOWS or os.access(found, os.X_OK)):
            return found
    return None


def executable_exists(path):
    """executableExists: the path, or on Windows with .cmd, .bat, .exe or
    .com added; the one found, else None."""
    if not path:
        return None
    if os.path.isfile(path):
        return path
    if WINDOWS:
        for suffix in (".cmd", ".bat", ".exe", ".com"):
            if os.path.isfile(path + suffix):
                return path + suffix
    return None


def ruby_path(prefs):
    """%(ruby): the Ruby pref, else the first ruby on PATH."""
    return (prefs.get(RUBY_PREF, "") or "") or find_on_path("ruby", prefs)


def rails_beside(ruby):
    """The rails of that Ruby installation (in its bin directory)."""
    return executable_exists(os.path.join(os.path.dirname(ruby), "rails")) if ruby else None


def find_rails(prefs):
    """The rails executable: rails.location, else the Ruby installation's,
    else the first on PATH."""
    location = prefs.get(LOCATION_PREF, "") or ""
    found = executable_exists(location)
    if found:
        return found
    return rails_beside(ruby_path(prefs)) or find_on_path("rails", prefs)


def run_capture(argv, prefs=None, cwd=None, timeout=60):
    """RunAndCaptureOutput: (exit code, stdout, stderr); (None, "", why)
    when it could not run."""
    env = environ.user_environment(prefs)
    try:
        proc = subprocess.run([str(a) for a in argv], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=timeout, creationflags=shell.NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as exc:
        return None, "", str(exc)
    return proc.returncode, shell.decode(proc.stdout), shell.decode(proc.stderr)


def program_argv(path):
    """A program to run: a Windows batch file through cmd.exe."""
    if WINDOWS and path.lower().endswith((".bat", ".cmd")):
        return [shell.comspec(), "/c", path]
    return [path]


# -- versions -----------------------------------------------------------------------------

def version_tuple(text):
    """"7.1.3" -> (7, 1, 3); "2.3.0.beta" -> (2, 3, 0)."""
    parts = []
    for piece in (text or "").split("."):
        m = re.match(r"\d+", piece)
        if not m:
            break
        parts.append(int(m.group()))
    return tuple(parts)


def rails_version(prefs, rails_path=None):
    """getRailsVersion: "7.1.3" from `rails -v`."""
    rails_path = rails_path or find_rails(prefs)
    if not rails_path:
        raise RailsError(string("Please use Preferences to specify rails location"))
    code, out, err = run_capture(program_argv(rails_path) + ["-v"], prefs)
    m = re.search(r"Rails\s+(\d[\w.]*)", out, re.I) or re.match(r"\s*(\d+\.[\w.]+)", out)
    if not m:
        detail = (err or out).strip() or f"exit code {code}"
        raise RailsError(f"Error getting rails version: {detail}")
    return m.group(1)


def version_in_range(version, start=MIN_VERSION, end=MAX_VERSION):
    """getRailsVersionInRange: the major version, kept between start and
    end."""
    parts = version_tuple(version) if isinstance(version, str) else tuple(version)
    major = parts[0] if parts else start
    return max(start, min(end, major))


def ruby_check(ruby, prefs):
    """getRailsExecutable's Ruby checks: None if that Ruby will do, else
    (title, prompt, the Preferences page to fix it on)."""
    if not ruby:
        return string("Ruby not found"), string("Komodo couldnt find any Ruby executable"), RUBY_PANEL
    _code, out, _err = run_capture(program_argv(ruby) + ["--version"], prefs)
    if not out:
        return (string("Unexpected result from running the current selected ruby"),
                string("Running X e puts RUBY_VERSION failed to work", quote_if_needed(ruby)), RUBY_PANEL)
    m = re.match(r"ruby\s+([\d.]+)", out)
    if not m:
        return (string("Unexpected result from running the current selected ruby"),
                string("Running rubyPath version gave unexpected output of Y", quote_if_needed(ruby), out.strip()),
                RUBY_PANEL)
    version = m.group(1).rstrip(".")
    if (version_tuple(version) + (0, 0, 0))[:3] < MIN_RUBY:
        return (string("Ruby version X isnt supported by Komodo", version),
                string("Komodo needs to work with at least version X of Ruby",
                       ".".join(map(str, MIN_RUBY)), version), RUBY_PANEL)
    return None


def rails_executable(prefs):
    """getRailsExecutable: (rails path, None), or (None, (title, prompt,
    Preferences page)) for the OK/Help/Preferences dialog."""
    found = executable_exists(prefs.get(LOCATION_PREF, "") or "")
    if found:
        return found, None
    ruby = ruby_path(prefs)
    problem = ruby_check(ruby, prefs)
    if problem is not None:
        return None, problem
    found = rails_beside(ruby) or find_on_path("rails", prefs)
    if found:
        return found, None
    return None, (string("Rails not found in the currently selected Ruby configuration"),
                  string("Komodo is currently using the Ruby installation at X", os.path.dirname(ruby)),
                  RAILS_PANEL)


def ruby_env(ruby, prefs):
    """fixUserEnvPath: PATH with the Ruby installation's bin directory
    first (rake, bundle and the scripts' "env ruby" are that Ruby's), as
    {"PATH": ...}; {} when it is first already."""
    if not ruby:
        return {}
    bin_dir = os.path.dirname(ruby)
    env = environ.user_environment(prefs)
    name = next((k for k in env if k.upper() == "PATH"), "PATH")
    dirs = [d for d in env.get(name, "").split(os.pathsep) if d]
    if dirs and os.path.normcase(dirs[0]) == os.path.normcase(bin_dir):
        return {}
    return {name: os.pathsep.join([bin_dir] + dirs)}


# -- commands of each Rails version -------------------------------------------------------

def generate_script(version):
    """The project's generator: script/generate (2), script/rails generate
    (3), bin/rails generate (4 and later), relative to the project."""
    return {2: ["script/generate"], 3: ["script/rails", "generate"]}.get(version, ["bin/rails", "generate"])


def generate_args(version, kind, words):
    """generateRailsObject: <ruby> <script> generate <kind> <words> --skip."""
    return generate_script(version) + [kind] + list(words) + ["--skip"]


def plugin_args(version, plugin):
    """installPlugin: script/plugin install (2), script/rails plugin
    install (3). Rails 4 dropped plugins."""
    if version >= 4:
        raise RailsError(string("Rails 4 has no plugins", version))
    if version == 2:
        return ["script/plugin", "install", plugin]
    return ["script/rails", "plugin", "install", plugin]


def server_args(version):
    """run server.ktf."""
    return {2: ["script/server"], 3: ["script/rails", "server"]}.get(version, ["bin/rails", "server"])


def debug_server_args(version):
    """debug rails app.ktf: WEBrick for Rails 2 and 3."""
    return {2: ["script/server", "webrick"], 3: ["script/rails", "server", "webrick"]}.get(
        version, ["bin/rails", "server"])


def console_args(version):
    """rails console.ktf (Rails 1 used Rails 2's script/console)."""
    return {1: ["script/console"], 2: ["script/console"], 3: ["script/rails", "console"]}.get(
        version, ["bin/rails", "console"])


def find_irb(ruby_dir):
    """rails console.ktf on macOS with Rails 1: irb, else irb.sh, irb.bat
    or irb.cmd in Ruby's directory."""
    for name in ("irb", "irb.sh", "irb.bat", "irb.cmd"):
        path = os.path.join(ruby_dir, name)
        if os.path.isfile(path):
            return path
    return None


def new_project_args(version, dir_name, project_dir, ruby, database):
    """createRailsProject's command after the rails executable: Rails 2
    `rails <dir> ...` in the parent directory, later `rails new <path>`."""
    if version == 2:
        return [dir_name, "--skip", f"--database={database}"]
    args = ["new", project_dir]
    if ruby:
        args.append(f"--ruby={ruby}")
    return args + ["--skip", f"--database={database}"]


def new_project_command_text(version, dir_name):
    """What to run by hand in a directory that isn't empty."""
    return f"rails {dir_name}" if version == 2 else f"rails new {dir_name}"


_APP_ANCHORS = (re.compile(r"^([ \t]*)class\s+Application\s*<\s*Rails::Application[^\r\n]*(\r?\n|$)", re.M),
                re.compile(r"^([ \t]*)Rails::Initializer\.run\s+do\s*\|config\|[^\r\n]*(\r?\n|$)", re.M))
COLORIZE_COMMENT = "# This line added by Komodo's CreateRailsProject function"
COLORIZE_LINE = "config.colorize_logging = false"


def update_config_file(project_dir):
    """update_config_file: turn off colored logging (the escapes would show
    in Komodo) at the top of the application's configuration,
    config/application.rb (Rails 2: environment.rb's initializer block).
    True when the file was changed."""
    for name in ("application.rb", "environment.rb"):
        path = os.path.join(project_dir, "config", name)
        try:
            with open(path, encoding="utf-8", newline="") as f:
                data = f.read()
        except OSError:
            continue
        if "colorize_logging" in data:
            return False
        for anchor in _APP_ANCHORS:
            m = anchor.search(data)
            if not m:
                continue
            eol = m.group(2) or ("\r\n" if "\r\n" in data else "\n")
            rest = data[m.end():]
            following = re.search(r"^([ \t]*)\S", rest, re.M)
            indent = following.group(1) if following and len(following.group(1)) > len(m.group(1)) \
                else m.group(1) + "  "
            insert = f"{indent}{COLORIZE_COMMENT}{eol}{indent}{COLORIZE_LINE}{eol}{eol}"
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(data[:m.end()] + ("" if m.group(2) else eol) + insert + rest)
            return True
    return False


def generated_files(output, root, extensions=None):
    """generateRailsObject's termination: the files a generator reported
    ("      create  app/models/post.rb"), those ending with one of the
    extensions (any when None), that exist."""
    found = []
    for line in output.splitlines():
        words = line.split()
        if len(words) < 2 or "." not in words[1]:
            continue
        rel = words[1]
        if extensions and not any(rel.endswith(ext) for ext in extensions):
            continue
        path = os.path.normpath(os.path.join(root, rel))
        if os.path.isfile(path) and path not in found:
            found.append(path)
    return found


# -- config/database.yml ------------------------------------------------------------------

ENVIRONMENTS = ("development", "test", "production")


def _scalar(text):
    text = text.strip()
    m = re.match(r"""("[^"]*"|'[^']*')\s*(?:#.*)?$""", text)
    if m:
        return m.group(1)[1:-1]
    if " #" in text:
        text = text.split(" #", 1)[0].rstrip()
    return text


def _parse_yaml(text):
    """The YAML of database.yml: nested mappings by indentation, scalars,
    anchors (&name), merges (<<: *name) and aliases; comments and ERB
    lines skipped."""
    root = {}
    anchors = {}
    stack = [(-1, root)]
    for raw in text.splitlines():
        line = raw.rstrip()
        stripped = line.lstrip()
        if not stripped or stripped.startswith(("#", "<%", "---")):
            continue
        m = re.match(r"(<<|[\w.\-]+|\"[^\"]*\"|'[^']*')\s*:(?:\s+(.*))?$", stripped)
        if not m:
            continue
        indent = len(line) - len(stripped)
        while stack and stack[-1][0] >= indent:
            stack.pop()
        parent = stack[-1][1] if stack else root
        key, value = _scalar(m.group(1)), (m.group(2) or "").strip()
        anchor = None
        am = re.match(r"&([\w\-]+)\s*(.*)$", value)
        if am:
            anchor, value = am.group(1), am.group(2).strip()
        if key == "<<":
            ref = re.match(r"\*([\w\-]+)", value)
            if ref and isinstance(anchors.get(ref.group(1)), dict):
                for k, v in anchors[ref.group(1)].items():
                    parent.setdefault(k, v)
            continue
        if not value or value.startswith("#"):
            child = {}
            parent[key] = child
            stack.append((indent, child))
            if anchor:
                anchors[anchor] = child
            continue
        ref = re.match(r"\*([\w\-]+)\s*$", value)
        if ref:
            parent[key] = anchors.get(ref.group(1))
            continue
        parent[key] = None if "<%" in value else _scalar(value)
        if anchor:
            anchors[anchor] = parent[key]
    return root


def parse_config(text):
    """parseConfig: {environment: {setting: value}} for development, test
    and production. A Rails 6 multi-database environment gives its
    primary (else first) database's settings."""
    data = _parse_yaml(text)
    result = {}
    for name in ENVIRONMENTS:
        section = data.get(name)
        section = section if isinstance(section, dict) else {}
        if "database" not in section:
            subs = [v for v in section.values() if isinstance(v, dict) and "database" in v]
            primary = section.get("primary") if isinstance(section.get("primary"), dict) else None
            if primary is not None or subs:
                section = primary if primary is not None else subs[0]
        result[name] = {k: v for k, v in section.items() if not isinstance(v, dict)}
    return result


def config_path(root):
    return os.path.join(root, "config", "database.yml")


def read_config(root):
    """getConfig + parseConfig of the project's config/database.yml."""
    path = config_path(root)
    if not os.path.isfile(path):
        raise RailsError(string("Cant find file X", path))
    with open(path, encoding="utf-8", errors="replace") as f:
        return parse_config(f.read())


# -- databases (manageDatabases) ----------------------------------------------------------

OPERATIONS = {"create": "creation", "delete": "deletion"}
# _supportsManageDatabases: the rails.database values the macros take.
SUPPORTED_DATABASES = ("mysql", "oracle", "postgresql")
MYSQL_ADAPTERS = ("mysql", "mysql2", "trilogy")


def mysqladmin_command(admin, config, operation):
    """db_adapter_commands.mysql: (argv, env) creating or dropping the
    database. The password goes in MYSQL_PWD, not on the command line
    (which the Command Output tab shows)."""
    argv = program_argv(admin)
    if config.get("username"):
        argv.append(f"--user={config['username']}")
    for name in ("host", "port", "socket"):
        if config.get(name):
            argv.append(f"--{name}={config[name]}")
    env = {"MYSQL_PWD": config["password"]} if config.get("password") else {}
    if operation == "create":
        argv += ["create", config["database"]]
    else:
        argv += ["--force", "drop", config["database"]]
    return argv, env

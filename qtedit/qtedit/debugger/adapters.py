"""How each language's debug adapter is started and spoken to.

- Python: debugpy's adapter (qtedit's own dependency) on stdin/stdout.
  The program runs under the user's Python interpreter: the adapter's
  runInTerminal request hands qtedit the command line (debugpy's
  launcher, which needs no debugpy installed in that interpreter), so
  qtedit owns the program's stdin, stdout and stderr.
- Go: delve's "dlv dap" on a TCP port it prints on startup; the program's
  output comes on delve's stdout.
- Ruby: the debug gem (rdbg, bundled with Ruby >= 3.1) opened on a UNIX
  socket by "ruby -r debug/open"; the process is the program itself.
"""

import os
import shutil
import sys
import tempfile

from qtedit import interpreters

PYTHON_LANGUAGES = ("Python", "Python3")


def debugpy_available():
    try:
        import debugpy  # noqa: F401
    except ImportError:
        return False
    return True


def _interpreter(prefs, app_name):
    """The configured interpreter, else the first one on the PATH."""
    found = interpreters.APP_INFOS[app_name].find_executables(prefs)
    return found[0] if found else None


class Adapter:
    language = ""
    adapter_id = ""
    transport = "stdio"  # "stdio", "tcp" or "unix"
    program_output = False  # the process's stdout is the program's
    supports_hit_conditions = True
    run_in_terminal = False
    # Step In without a session: a function breakpoint instead of the
    # adapter's stopOnEntry (delve's stops before main's goroutine).
    entry_function = None

    def command(self, config, prefs):
        """(program, arguments, extra environment) of the process."""
        raise NotImplementedError

    def launch(self, config):
        """The request ("launch" or "attach") and its arguments."""
        raise NotImplementedError

    def hit_condition(self, hit_value, hit_condition):
        if not hit_value:
            return None
        op = {">=": ">=", "==": "==", "%": "%"}.get(hit_condition, ">=")
        return f"{op}{hit_value}"

    def missing(self, prefs):
        """Why this adapter can't run, or None."""
        return None

    def assignment(self, name, value):
        """An expression that sets a variable, for adapters without
        setVariable; None if there's none."""
        return None


class PythonAdapter(Adapter):
    language = "Python"
    adapter_id = "debugpy"
    run_in_terminal = True

    def interpreter(self, config, prefs):
        if config.interpreter:
            return config.interpreter
        return _interpreter(prefs, "Python3") or sys.executable

    def command(self, config, prefs):
        self._python = self.interpreter(config, prefs)
        return sys.executable, ["-m", "debugpy.adapter"], {}

    def launch(self, config):
        args = {
            "program": config.path,
            "args": list(config.args),
            "cwd": config.cwd or os.path.dirname(config.path),
            "console": "integratedTerminal",
            "python": [self._python] + list(config.interpreter_args),
            "justMyCode": True,
            "stopOnEntry": config.stop_on_entry,
        }
        if config.env:
            args["env"] = dict(config.env)
        return "launch", args

    def missing(self, prefs):
        if not debugpy_available():
            return "debugpy is not installed (pip install debugpy)"
        return None


class GoAdapter(Adapter):
    language = "Go"
    adapter_id = "go"
    transport = "tcp"
    program_output = True
    entry_function = "main.main"

    def dlv(self):
        return shutil.which("dlv") or next(
            (os.path.join(d, "dlv") for d in interpreters.go_bin_dirs(os.environ)
             if os.access(os.path.join(d, "dlv"), os.X_OK)), None)

    def command(self, config, prefs):
        return self.dlv(), ["dap", "--listen=127.0.0.1:0"], {}

    def launch(self, config):
        test = config.path.endswith("_test.go")
        args = {
            "mode": "test" if test else "debug",
            "program": os.path.dirname(config.path),
            "args": list(config.args),
            "cwd": config.cwd or os.path.dirname(config.path),
        }
        if config.env:
            args["env"] = dict(config.env)
        return "launch", args

    def hit_condition(self, hit_value, hit_condition):
        if not hit_value:
            return None
        op = {">=": ">=", "==": "==", "%": "%"}.get(hit_condition, ">=")
        return f"{op} {hit_value}"

    def missing(self, prefs):
        if self.dlv() is None:
            return ("delve is not installed "
                    "(go install github.com/go-delve/delve/cmd/dlv@latest)")
        return None


class RubyAdapter(Adapter):
    language = "Ruby"
    adapter_id = "rdbg"
    transport = "unix"
    program_output = True
    supports_hit_conditions = False

    def ruby(self, config, prefs):
        if config.interpreter:
            return config.interpreter
        return _interpreter(prefs, "Ruby")

    def missing(self, prefs):
        if _interpreter(prefs, "Ruby") is None:
            return "no Ruby interpreter found"
        return None

    def command(self, config, prefs):
        self.socket_dir = tempfile.mkdtemp(prefix="qtedit-rdbg-")
        self.socket_path = os.path.join(self.socket_dir, "rdbg.sock")
        # debug/open waits for qtedit to attach before the script runs.
        env = {"RUBY_DEBUG_SOCK_PATH": self.socket_path}
        args = list(config.interpreter_args) + ["-r", "debug/open", config.path] + list(config.args)
        return self.ruby(config, prefs), args, env

    def launch(self, config):
        # "attach" on the local file system: the gem refuses breakpoints
        # in files it can't map otherwise.
        return "attach", {"localfs": True, "nonstop": not config.stop_on_entry}

    def hit_condition(self, hit_value, hit_condition):
        return None

    def assignment(self, name, value):
        return f"{name} = {value}"


ADAPTERS = {
    "Python": PythonAdapter,
    "Python3": PythonAdapter,
    "Go": GoAdapter,
    "Ruby": RubyAdapter,
}


def adapter_for(language):
    cls = ADAPTERS.get(language)
    return cls() if cls is not None else None

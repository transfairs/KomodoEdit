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
- Node.js: Microsoft's js-debug (downloaded, see jsdebug.py) as a DAP
  server; the program runs from runInTerminal, its debugging is a child
  session (startDebugging) on a second connection.
"""

import os
import shutil
import tempfile

from qtedit import interpreters, shell

PYTHON_LANGUAGES = ("Python", "Python3")
ALL = "*"  # every exception (breakpoints.ALL_EXCEPTIONS)


def debugpy_available():
    try:
        import debugpy  # noqa: F401
    except ImportError:
        return False
    return True


def default_filters(capabilities):
    return [f["filter"] for f in capabilities.get("exceptionBreakpointFilters") or []
            if f.get("default") and f.get("filter")]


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
    child_sessions = False  # the adapter asks for the debugging with startDebugging
    drop_output_events = ()  # output event categories qtedit has from the program itself
    console_lines = ()  # the program's stderr lines that are the runtime's own
    server = False  # the adapter outlives the debugging: ended by qtedit
    stale_scopes = False  # scope variables keep their values from the stop
    ready_line = None  # what the process says on stderr once it can be connected to
    # The exception breakpoints the session starts with (set before
    # command(), for adapters that take them on the command line).
    start_exceptions = ()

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

    def exception_arguments(self, names, capabilities):
        """setExceptionBreakpoints' arguments for the exception names
        ("*": every exception), and [(name, why it is ignored)]. The
        adapter's default filters stay on (e.g. debugpy's uncaught
        exceptions, delve's unrecovered panics)."""
        filters = default_filters(capabilities)
        return {"filters": filters}, [(name, "this debugger has no exception breakpoints")
                                      for name in names]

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
        return _interpreter(prefs, "Python3") or shell.python_executable()

    def command(self, config, prefs):
        self._python = self.interpreter(config, prefs)
        return shell.python_executable(), ["-m", "debugpy.adapter"], {}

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

    def exception_arguments(self, names, capabilities):
        filters = default_filters(capabilities)
        args = {"filters": filters}
        if ALL in names:
            filters.append("raised")
        elif names:
            # (named classes break wherever they are raised)
            args["exceptionOptions"] = [{"path": [{"names": ["Python Exceptions"]}, {"names": list(names)}],
                                         "breakMode": "always"}]
        return args, []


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

    def exception_arguments(self, names, capabilities):
        return {"filters": default_filters(capabilities)}, [
            (name, "delve stops on unrecovered panics only") for name in names]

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
    ready_line = "DEBUGGER: wait for debugger connection"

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
        # The gem's DAP server only knows "any" and RuntimeError: named
        # classes are its "catch" command, run at the first stop.
        self.caught = [name for name in self.start_exceptions if name != ALL]
        if self.caught:
            script = os.path.join(self.socket_dir, "init.rdbg")
            with open(script, "w", encoding="utf-8") as f:
                f.write("".join(f"catch {name}\n" for name in self.caught))
            env["RUBY_DEBUG_INIT_SCRIPT"] = script
        args = list(config.interpreter_args) + ["-r", "debug/open", config.path] + list(config.args)
        return self.ruby(config, prefs), args, env

    def launch(self, config):
        # "attach" on the local file system: the gem refuses breakpoints
        # in files it can't map otherwise.
        return "attach", {"localfs": True, "nonstop": not config.stop_on_entry}

    def hit_condition(self, hit_value, hit_condition):
        return None

    def exception_arguments(self, names, capabilities):
        caught = getattr(self, "caught", [])
        filters = ["any"] if ALL in names else []
        return {"filters": filters}, [(name, "takes effect when the next session starts")
                                      for name in names if name != ALL and name not in caught]

    def assignment(self, name, value):
        return f"{name} = {value}"


class NodeAdapter(Adapter):
    """Microsoft's js-debug (jsdebug.py) as a DAP server on a TCP port.
    Its launch only makes the program (started by qtedit through
    runInTerminal); the program's debugging is a child session the
    server asks for with startDebugging, on a second connection."""

    language = "Node.js"
    adapter_id = "pwa-node"
    transport = "tcp"
    run_in_terminal = True
    child_sessions = True
    # The program's stdout and stderr are qtedit's already: js-debug's
    # copies of them (its console capture) are dropped.
    drop_output_events = ("stdout", "stderr")
    # What node itself says about the debugger, on the program's stderr.
    console_lines = ("Debugger attached.", "Waiting for the debugger to disconnect...",
                     "Debugger listening on ", "For help, see: https://nodejs.org/en/docs/inspector")
    server = True  # it doesn't end when the debugging does
    stale_scopes = True

    def node(self, config, prefs):
        if config.interpreter:
            return config.interpreter
        return _interpreter(prefs, "NodeJS")

    def missing(self, prefs):
        if _interpreter(prefs, "NodeJS") is None:
            return "no Node.js interpreter found"
        from qtedit.debugger import jsdebug
        if not jsdebug.installed():
            return "js-debug is not installed"
        return None

    def command(self, config, prefs):
        from qtedit.debugger import jsdebug
        self._node = self.node(config, prefs) or "node"
        return self._node, [jsdebug.server_script(), "0", "127.0.0.1"], {}

    def launch(self, config):
        args = {
            "type": "pwa-node",
            "request": "launch",
            "name": os.path.basename(config.path),
            "program": config.path,
            "args": list(config.args),
            "cwd": config.cwd or os.path.dirname(config.path),
            "console": "integratedTerminal",
            "runtimeExecutable": self._node,
            "runtimeArgs": list(config.interpreter_args),
            "stopOnEntry": config.stop_on_entry,
            "skipFiles": ["<node_internals>/**"],
        }
        if config.env:
            args["env"] = dict(config.env)
        return "launch", args

    def hit_condition(self, hit_value, hit_condition):
        if not hit_value:
            return None
        op = {">=": ">=", "==": "=", "%": "%"}.get(hit_condition, ">=")
        return f"{op}{hit_value}"

    def exception_arguments(self, names, capabilities):
        filters = default_filters(capabilities)
        args = {"filters": filters}
        if ALL in names:
            filters.append("all")
        elif names:
            # The "all" filter takes a condition on the thrown `error`.
            condition = " || ".join(f"(error && error.name === {_js_string(name)})" for name in names)
            args["filterOptions"] = [{"filterId": "all", "condition": condition}]
        return args, []


def _js_string(text):
    import json
    return json.dumps(text)


ADAPTERS = {
    "Python": PythonAdapter,
    "Python3": PythonAdapter,
    "Go": GoAdapter,
    "Ruby": RubyAdapter,
    "Node.js": NodeAdapter,
}


def adapter_for(language):
    cls = ADAPTERS.get(language)
    return cls() if cls is not None else None

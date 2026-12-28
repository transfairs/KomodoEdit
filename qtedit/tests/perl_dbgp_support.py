"""A fake `perl` for the Perl debugger tests: a Python script in a temp
folder that logs each call (argv, cwd, the debugger's environment
variables) and, per its fake.json beside it:

- answers `-MDevel::Debug::DBGp -e "print ...->debugger_path"` with the
  library folder, or fails as a perl without the module does;
- answers `-MPadWalker -e 1` (exit 0 when PadWalker is "installed");
- under `-d`, plays a DBGP engine: it connects to PERLDB_OPTS's
  RemotePort, sends the init packet and runs the script's lines one by
  one (each line of the script is a statement), honouring line
  breakpoints, step_into, step_over, step_out, run, break, stack_get,
  context_names, context_get, property_get, eval, property_set and stop;
  every command it gets goes to commands.jsonl;
- otherwise prints its arguments (Run Without Debugging).
"""

import json
import os
import stat
import sys

ENGINE = r'''
import base64, json, os, shlex, socket, sys, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "fake.json")) as f:
    CONFIG = json.load(f)
NAMES = ("PERL5LIB", "PERL5DB", "PERLDB_OPTS", "DBGP_IDEKEY", "PERL5OPT")
with open(os.path.join(HERE, "calls.jsonl"), "a") as f:
    f.write(json.dumps({"argv": sys.argv, "cwd": os.getcwd(),
                        "env": {n: os.environ[n] for n in NAMES if n in os.environ}}) + "\n")
argv = sys.argv[1:]
if "-MDevel::Debug::DBGp" in argv:
    if CONFIG.get("library"):
        sys.stdout.write(CONFIG["library"])
        sys.exit(0)
    sys.stderr.write("Can't locate Devel/Debug/DBGp.pm in @INC.\nBEGIN failed--compilation aborted.\n")
    sys.exit(2)
if "-MPadWalker" in argv:
    sys.exit(0 if CONFIG.get("padwalker", True) else 2)
if "-d" not in argv:
    print("ran " + " ".join(argv))
    sys.exit(0)

# The script: the first argument after the options (and -I's values).
rest = argv[argv.index("-d") + 1:]
i = 0
while i < len(rest) and rest[i].startswith("-"):
    i += 2 if rest[i] == "-I" else 1
script = os.path.abspath(rest[i])
uri = "file://" + urllib.parse.quote(script)
lines = len(open(script).read().splitlines())
opts = dict(w.partition("=")[::2] for w in os.environ.get("PERLDB_OPTS", "").split())
host, _, port = opts["RemotePort"].rpartition(":")
sock = socket.create_connection((host, int(port)))
NS = 'xmlns="urn:debugger_protocol_v1"'


def send(xml):
    data = ('<?xml version="1.0" encoding="UTF-8"?>\n' + xml).encode()
    sock.sendall(str(len(data)).encode() + b"\0" + data + b"\0")


def log(entry):
    with open(os.path.join(HERE, "commands.jsonl"), "a") as f:
        f.write(json.dumps(entry) + "\n")


send(f'<init {NS} appid="1" idekey="{os.environ.get("DBGP_IDEKEY", "")}" language="Perl" '
     f'protocol_version="1.0" fileuri="{uri}"/>')
state = {"line": 0, "depth": 1, "bps": {}, "next_id": 1, "x": "42"}


def response(command, tid, attrs="", body=""):
    send(f'<response {NS} command="{command}" transaction_id="{tid}" {attrs}>{body}</response>')


def advance(mode):
    """Runs from the current line; returns True at a stop, False at the end."""
    start_depth = state["depth"]
    while True:
        state["line"] += 1
        if state["line"] > lines:
            return False
        line = state["line"]
        hit = [b for b in state["bps"].values() if b["n"] == line]
        for bp in hit:
            if bp.get("r"):
                del state["bps"][bp["id"]]
        if mode in ("step_into", "step_over") or hit:
            return True
        if mode == "step_out" and state["depth"] < start_depth:
            return True


buf = b""
while True:
    while b"\0" not in buf:
        chunk = sock.recv(65536)
        if not chunk:
            sys.exit(0)
        buf += chunk
    raw, buf = buf.split(b"\0", 1)
    text = raw.decode()
    data = None
    if " -- " in text:
        text, encoded = text.split(" -- ", 1)
        data = base64.b64decode(encoded).decode()
    words = shlex.split(text)
    command, flags = words[0], {}
    for j in range(1, len(words) - 1, 2):
        flags[words[j].lstrip("-")] = words[j + 1]
    log({"command": command, "flags": flags, "data": data})
    tid = flags.get("i")
    if command == "feature_set":
        response(command, tid, f'feature="{flags.get("n")}" success="1"')
    elif command == "feature_get":
        supported = "1" if flags.get("n") == "supports_async" and CONFIG.get("async") else "0"
        response(command, tid, f'feature_name="{flags.get("n")}" supported="{supported}"', supported)
    elif command == "breakpoint_set":
        bp_id = str(state["next_id"])
        state["next_id"] += 1
        state["bps"][bp_id] = {"id": bp_id, "n": int(flags.get("n", 0)), "r": flags.get("r") == "1"}
        response(command, tid, f'state="enabled" id="{bp_id}"')
    elif command == "breakpoint_remove":
        state["bps"].pop(flags.get("d"), None)
        response(command, tid)
    elif command in ("run", "step_into", "step_over", "step_out"):
        if advance(command):
            response(command, tid, 'status="break" reason="ok"')
        else:
            sys.stdout.write("fake perl: the end\n")
            sys.stdout.flush()
            response(command, tid, 'status="stopping" reason="ok"')
    elif command == "break":
        response(command, tid, 'success="1"')
    elif command == "stack_get":
        response(command, tid, body=f'<stack level="0" type="file" filename="{uri}" lineno="{state["line"]}" '
                                    f'where="main::"/>')
    elif command == "context_names":
        response(command, tid, body='<context name="Locals" id="0"/><context name="Globals" id="1"/>')
    elif command == "context_get":
        body = ""
        if flags.get("c") == "0":
            body = (f'<property name="$x" fullname="$x" type="int" children="0">{state["x"]}</property>'
                    '<property name="$u" fullname="$u" type="undef" children="0"></property>'
                    '<property name="%h" fullname="%h" type="HASH" children="1" numchildren="1"></property>')
        response(command, tid, f'context="{flags.get("c")}"', body)
    elif command == "property_get":
        response(command, tid, body=(
            f'<property name="{flags.get("n")}" fullname="{flags.get("n")}" type="HASH" children="1" '
            f'numchildren="1"><property name="a" fullname="$h{{a}}" type="string" children="0" '
            f'encoding="base64">{base64.b64encode(b"apple").decode()}</property></property>'))
    elif command == "property_set":
        state["x"] = data
        response(command, tid, 'success="1"')
    elif command == "eval":
        value = base64.b64encode(("<" + data + ">").encode()).decode()
        response(command, tid, body=f'<property type="string" children="0" encoding="base64">{value}</property>')
    elif command == "stop":
        response(command, tid, 'status="stopped" reason="ok"')
        sock.close()
        sys.exit(0)
    else:
        response(command, tid, body=f'<error code="4"><message>unknown command {command}</message></error>')
'''


class FakePerl:
    """A fake perl in `folder`/bin; configure() writes fake.json."""

    def __init__(self, folder, library=None, padwalker=True, async_=False):
        self.bin = os.path.join(folder, "bin")
        os.makedirs(self.bin, exist_ok=True)
        self.path = os.path.join(self.bin, "perl")
        with open(self.path, "w") as f:
            f.write(f"#!{sys.executable}\n{ENGINE}")
        os.chmod(self.path, os.stat(self.path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        self.configure(library=library, padwalker=padwalker, async_=async_)

    def configure(self, library=None, padwalker=True, async_=False):
        with open(os.path.join(self.bin, "fake.json"), "w") as f:
            json.dump({"library": library, "padwalker": padwalker, "async": async_}, f)

    def _read(self, name):
        path = os.path.join(self.bin, name)
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return [json.loads(line) for line in f if line.strip()]

    def calls(self):
        return self._read("calls.jsonl")

    def debug_calls(self):
        return [c for c in self.calls() if "-d" in c["argv"]]

    def commands(self):
        return self._read("commands.jsonl")


def make_library(folder):
    """A Devel::Debug::DBGp debugger_path folder: just its perl5db.pl."""
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "perl5db.pl"), "w") as f:
        f.write("1;\n")
    return folder

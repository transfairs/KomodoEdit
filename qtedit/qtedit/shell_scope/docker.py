"""Komodo IDE's scope_shell_docker: the "docker" namespace (its
subcommands, the containers and images they take) and the Docker
Location on the Environment preferences page.

The containers' entries carry data {"running": bool}: Komodo gave them
a green or red bullet icon, which the Shell scope's results don't take
per entry yet.

Komodo bugs not copied:
- containers and images were read from `docker ps` and `docker images`
  tables split at runs of spaces, which broke on columns with spaces
  and on today's column layout; `--format '{{json .}}'` is read instead
  (Podman's JSON with Id and a Names list too);
- a container's name was the last word of NAMES, so linked containers
  (comma separated names) got their link alias; the first name without
  "/" is taken;
- untagged images all were "<none>:<none>", so only one of them was
  listed; their image id is added to the name;
- the `docker cp` parser only joined "CONTAINER: PATH" when the program
  was literally "docker" and the container name had no "-", "_" or ".";
- a Docker Location with spaces broke the command line; it is quoted.
"""

import json
import re

from qtedit import shell_scope
from qtedit.shell_scope import common

PREF = "dockerBinary"
_CP_RE = re.compile(r"(\bcp\s+[\w.-]+:)\s+")

CONTAINER = "containers"
IMAGE = "images"

# name: (description, placeholder, results ("containers", "images" or
# None), command or None)
SUBCOMMANDS = [
    ("attach", "Attach to a running container", "[OPTIONS] CONTAINER", CONTAINER, ["attach", ":ot"]),
    ("build", "Build an image from a Dockerfile", "[OPTIONS] PATH | URL | - ", None, None),
    ("commit", "Create a new image from a container's changes", "[OPTIONS] CONTAINER [REPOSITORY[:TAG]] ",
     CONTAINER, None),
    ("cp", "Copy files/folders from a container's filesystem to the host path", "[OPTIONS] CONTAINER:PATH HOSTDIR|-",
     None, None),
    ("create", "Create a new container", "[OPTIONS] IMAGE [COMMAND] [ARG...]", IMAGE, None),
    ("diff", "Inspect changes on a container's filesystem", "[OPTIONS] CONTAINER", CONTAINER, None),
    ("events", "Get real time events from the server", "[OPTIONS]", None, None),
    ("exec", "Run a command in a running container", "[OPTIONS] CONTAINER COMMAND [ARG...]", CONTAINER, None),
    ("export", "Stream the contents of a container as a tar archive", "[OPTIONS] CONTAINER", CONTAINER, None),
    ("help", "Show help for a command", "", None, None),
    ("history", "Show the history of an image", "[OPTIONS] IMAGE", IMAGE, None),
    ("images", "List images", "[OPTIONS] [REPOSITORY]", None, None),
    ("import", "Create a new filesystem image from the contents of a tarball", "[OPTIONS] URL|- [REPOSITORY[:TAG]]",
     None, None),
    ("info", "Display system-wide information", "", None, None),
    ("inspect", "Return low-level information on a container or image",
     "[OPTIONS] CONTAINER|IMAGE [CONTAINER|IMAGE...]", CONTAINER, None),
    ("kill", "Kill a running container", "[OPTIONS] CONTAINER [CONTAINER...]", CONTAINER, None),
    ("load", "Load an image from a tar archive", "[OPTIONS]", None, None),
    ("login", "Register or log in to a Docker registry server", "[OPTIONS] [SERVER]", None, ["login", ":ot"]),
    ("logout", "Log out from a Docker registry server", "[SERVER]", None, ["logout", ":ot"]),
    ("logs", "Fetch the logs of a container", "[OPTIONS] CONTAINER", CONTAINER, None),
    ("pause", "Pause all processes within a container", "CONTAINER [CONTAINER...]", CONTAINER, None),
    ("port", "Lookup the public-facing port that is NAT-ed to PRIVATE_PORT",
     "[OPTIONS] CONTAINER [PRIVATE_PORT[/PROTO]]", CONTAINER, None),
    ("ps", "List containers", "[OPTIONS]", None, None),
    ("pull", "Pull an image or a repository from a Docker registry server", "[OPTIONS] NAME[:TAG|@DIGEST]",
     None, None),
    ("push", "Push an image or a repository to a Docker registry server", "[OPTIONS] NAME[:TAG]", None, None),
    ("rename", "Rename an existing container", "OLD_NAME NEW_NAME", None, None),
    ("restart", "Restart a running container", "[OPTIONS] CONTAINER [CONTAINER...]", CONTAINER, None),
    ("rm", "Remove one or more containers", "[OPTIONS] CONTAINER [CONTAINER...]", CONTAINER, None),
    ("rmi", "Remove one or more images", "[OPTIONS] IMAGE [IMAGE...]", IMAGE, None),
    ("run", "Run a command in a new container", "IMAGE [COMMAND] [ARG...]", IMAGE, None),
    ("save", "Save an image to a tar archive", "[OPTIONS] IMAGE [IMAGE...]", IMAGE, None),
    ("search", "Search for an image on the Docker Hub", "[OPTIONS] TERM", None, None),
    ("start", "Start a stopped container", "[OPTIONS] CONTAINER [CONTAINER...]", CONTAINER, None),
    ("stats", "Display a stream of a containers' resource usage statistics", "[OPTIONS] CONTAINER [CONTAINER...]",
     CONTAINER, None),
    ("stop", "Stop a running container", "[OPTIONS] CONTAINER [CONTAINER...]", CONTAINER, None),
    ("tag", "Tag an image into a repository", "[OPTIONS] IMAGE[:TAG] [REGISTRYHOST/][USERNAME/]NAME[:TAG]",
     IMAGE, None),
    ("top", "Lookup the running processes of a container", "[OPTIONS] CONTAINER [ps OPTIONS]", CONTAINER, None),
    ("unpause", "Unpause a paused container", "CONTAINER [CONTAINER...]", CONTAINER, None),
    ("version", "Show the Docker version information", "", None, None),
    ("wait", "Block until a container stops, then print its exit code", "[OPTIONS] CONTAINER [CONTAINER...]",
     CONTAINER, ["wait", ":ot"]),
]

HELP_TOPICS = ["attach", "build", "commit", "cp", "create", "diff", "events", "exec", "export", "help", "history",
               "images", "import", "info", "inspect", "kill", "load", "login", "logout", "logs", "pause", "port",
               "ps", "pull", "push", "rename", "restart", "rm", "rmi", "run", "save", "search", "start", "stats",
               "stop", "tag", "top", "unpause", "version", "wait"]


def docker(window=None):
    return common.tool(window or shell_scope.active_window(), PREF, "docker")


def _json_rows(text):
    """`--format '{{json .}}'` output: a JSON object a line (or one JSON
    array, as `--format json` gives on Podman)."""
    text = (text or "").strip()
    if text.startswith("["):
        try:
            rows = json.loads(text)
        except ValueError:
            rows = []
        return [r for r in rows if isinstance(r, dict)]
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _container_name(names):
    if isinstance(names, list):
        names = ",".join(str(n) for n in names)
    parts = [n.strip().lstrip("/") for n in str(names or "").split(",") if n.strip()]
    plain = [n for n in parts if "/" not in n]
    return (plain or parts or [""])[0]


def containers_from(text):
    """`docker ps -a --format '{{json .}}'`: {"name (image)": {command:
    id, description, data: {running}}}."""
    result = {}
    for row in _json_rows(text):
        ident = str(row.get("ID") or row.get("Id") or "")
        if not ident:
            continue
        ident = ident[:12]
        name = _container_name(row.get("Names")) or ident
        status = str(row.get("Status") or "")
        state = str(row.get("State") or "").lower()
        running = state == "running" if state else status.startswith("Up")
        result[f"{name} ({row.get('Image', '')})"] = {
            "command": ident,
            "description": f"{ident}, {status}" if status else ident,
            "data": {"running": running},
        }
    return result


def images_from(text):
    """`docker images --format '{{json .}}'`: {"repository:tag":
    {command: id, description: id}}."""
    result = {}
    for row in _json_rows(text):
        ident = str(row.get("ID") or row.get("Id") or "")
        if ident.startswith("sha256:"):
            ident = ident[7:19]
        if not ident:
            continue
        repository = str(row.get("Repository") or "<none>")
        tag = str(row.get("Tag") or "<none>")
        name = f"{repository}:{tag}"
        if repository == "<none>" or tag == "<none>":
            name = f"{name} ({ident})"
        result[name] = {"command": ident, "description": ident}
    return result


def list_containers(_query, callback):
    window = shell_scope.active_window()
    _code, out, _err = common.run_tool(docker(window), ["ps", "-a", "--format", "{{json .}}"],
                                       cwd=shell_scope.cwd(window))
    return callback(containers_from(out))


def list_images(_query, callback):
    window = shell_scope.active_window()
    _code, out, _err = common.run_tool(docker(window), ["images", "--format", "{{json .}}"],
                                       cwd=shell_scope.cwd(window))
    return callback(images_from(out))


def cp_parser(shell):
    """`docker cp CONTAINER: PATH` as one argument, CONTAINER:PATH."""
    shell["command"] = _CP_RE.sub(r"\1", shell["command"], count=1)
    return shell


def namespace():
    results = {}
    lists = {CONTAINER: list_containers, IMAGE: list_images}
    for name, description, placeholder, listing, command in SUBCOMMANDS:
        entry = {"description": description, "placeholder": placeholder}
        if command is not None:
            entry["command"] = command
        if listing is not None:
            entry["results"] = lists[listing]
        results[name] = entry
    results["help"]["results"] = list(HELP_TOPICS)
    del results["help"]["placeholder"]
    results["info"].pop("placeholder")
    results["cp"]["parser"] = cp_parser
    return {
        "command": lambda: common.word(docker()),
        "description": "Create and Manage Docker images and containers",
        "env": {},
        "results": results,
    }


def register():
    shell_scope.register_namespace("docker", namespace())
    shell_scope.inject_interpreter_pref("environ", "environ-prefs-groupbox", PREF, "Docker Location")

"""qtedit's command line and its single instance: Komodo's launcher
(koStart.c: KoStart_HandleArgV, KoStart_IssueCommandments) and its
commandment service (koCommandmentService, views.p.js handle_open_file).

    qtedit [options] [<files>...]

A qtedit already running for this profile gets the files as "open"
commandments (and "new_window" for -n) over a local socket, Komodo's
commandments pipe, and the new process exits. Otherwise this process
becomes the one running and listens for later ones.
"""
import getopt
import hashlib
import os
import re
from dataclasses import dataclass, field

from PySide6.QtCore import QDeadlineTimer, QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

VERSION = "0.0.1"
CONNECT_MS = 1000
END = "end"  # the last line a later qtedit sends
ACK = "ok"  # the running qtedit's answer

USAGE = """\
Usage:

    qtedit [options] [<files>...]

Options:
    -h, --help   \tshow this help and exit
    -V, --version\tprint the qtedit version and exit
    -v, --verbose\tshow verbose startup and runtime info

    -n, --new-window\topen a new qtedit window
    -l <line>, --line=<line>
        Open the given file(s) at a specific line; use
        <line>,<column> to open at a specific line and column.
        Alternatively, a line can be specified with a
        pseudo-HTML-anchor syntax, e.g.: 'qtedit myscript.pl#42'
        will open 'myscript.pl' at line 42.
    -s <range>, --selection=<range>
        Select a specific range in the given file(s);
        <range> must be one of the following forms:
            1,5-2,15\tselect from line 1 and column 5
                    \tto line 2 column 15
            15-22   \tselect from character 15 to 22
    -P, --use-position
        Interpret column coordinates in --line and --selection as positions,
        not columns, so tabs are counted as one character.
"""

XML_VERSION = """\
<?xml version="1.0"?>
<komodo-version>
    <product-type>edit</product-type>
    <version>{version}</version>
    <build-number>0</build-number>
</komodo-version>
"""

# koCommandmentService: 1  1,2  1-3  1,2-3  1,2-3,4  1-3,4; a comma can be
# followed by a "p" (positions, not columns).
_SELECTION_RE = re.compile(r"^\d+(?:,p?\d+)?(?:-\d+(?:,p?\d+)?)?$")
# open.p.js fileLineNoRE: file.txt#24, file.txt:24
_FILE_LINE_RE = re.compile(r"^(.*)(?:[#:]|%23|%3A)(\d+)$")


class UsageError(Exception):
    pass


@dataclass
class Options:
    new_window: bool = False
    line: str = None
    selection: str = None
    use_position: bool = False
    verbose: bool = False
    files: list = field(default_factory=list)
    # -h, -V, -X: the text to print before exiting
    exit_text: str = None


def parse(argv):
    """KoStart_HandleArgV: argv (without the program) as Options. Raises
    UsageError for what Komodo refused."""
    options = Options()
    try:
        opts, args = getopt.gnu_getopt(argv, "hVvnXPl:s:", [
            "version", "help", "verbose", "line=", "selection=", "xml-version", "new-window",
            "use-position"])
    except getopt.GetoptError as exc:
        raise UsageError(str(exc)) from exc
    for opt, arg in opts:
        if opt in ("-V", "--version"):
            options.exit_text = f"qtedit {VERSION}\n"
            return options
        if opt in ("-X", "--xml-version"):
            options.exit_text = XML_VERSION.format(version=VERSION)
            return options
        if opt in ("-h", "--help"):
            options.exit_text = USAGE
            return options
        if opt in ("-v", "--verbose"):
            options.verbose = True
        elif opt in ("-l", "--line"):
            if options.selection:
                raise UsageError("cannot use both -l|--line and -s|--selection options")
            options.line = arg
        elif opt in ("-s", "--selection"):
            if options.line:
                raise UsageError("cannot use both -l|--line and -s|--selection options")
            options.selection = arg
        elif opt in ("-P", "--use-position"):
            options.use_position = True
        elif opt in ("-n", "--new-window"):
            options.new_window = True
    if options.use_position and not options.line and not options.selection:
        raise UsageError("used -P|--use-position but not either -l|--line or -s|--selection options")
    options.files = list(args)
    return options


def _use_position(coordinates, use_position):
    """insertUsePosition: a "p" after each comma."""
    return coordinates.replace(",", ",p") if use_position else coordinates


def commandments(options, cwd=None):
    """KoStart_IssueCommandments: the lines for the running qtedit. Paths
    are made absolute here, as that process has a cwd of its own."""
    cwd = cwd or os.getcwd()
    lines = ["new_window"] if options.new_window else []
    for name in options.files:
        path = name if "://" in name else os.path.normpath(os.path.join(cwd, name))
        if options.line and "," in options.line:
            selection = _use_position(options.line, options.use_position)
        elif options.line:
            selection = options.line + ",1"
        elif options.selection:
            selection = _use_position(options.selection, options.use_position)
        else:
            selection = None
        lines.append(f"open\t--selection={selection}\t{path}" if selection else f"open\t{path}")
    return lines


def parse_commandment(line):
    """_handleCommandment: (name, path, selection). An invalid selection
    is dropped (Komodo said so in the status bar and opened the file)."""
    parts = line.rstrip("\r\n").split("\t")
    name, args = parts[0], parts[1:]
    if name != "open":
        return name, None, None
    selection = None
    try:
        opts, args = getopt.getopt(args, "s:", ["selection="])
    except getopt.GetoptError:
        return name, None, None
    for _opt, arg in opts:
        if _SELECTION_RE.match(arg):
            selection = arg
    return name, (args[0] if args else None), selection


def split_line_number(path):
    """open.p.js URIAtLine: (path, line) for "file#24" and "file:24";
    line is None without one."""
    m = _FILE_LINE_RE.match(path)
    if m and m.group(1):
        return m.group(1), int(m.group(2))
    return path, None


def _position(editor, desc):
    """A selection end: a character index, or "line,col" (columns, tabs
    expanded) or "line,pN" (characters)."""
    if "," not in desc:
        return int(desc)
    line, col = desc.split(",", 1)
    line = max(int(line) - 1, 0)
    if col.startswith("p"):
        start = editor.positionFromLine(line)
        return editor.positionRelative(start, max(int(col[1:]) - 1, 0))
    return editor.findColumn(line, max(int(col) - 1, 0))


def apply_selection(editor, selection):
    """handle_open_file and ensureAtLine: select <anchor>-<currentPos>
    (or put the caret at the one position given), its line a third of
    the way down."""
    parts = selection.split("-")
    if len(parts) > 2:
        return
    anchor = _position(editor, parts[0])
    current = _position(editor, parts[-1])
    editor.gotoLine(max(editor.lineFromPosition(current), 0))
    editor.setAnchor(anchor)
    editor.setCurrentPos(current)
    first = max(editor.lineFromPosition(current) - editor.linesOnScreen() // 3, 0)
    editor.setFirstVisibleLine(editor.visibleFromDocLine(first))


def server_name(profile_dir):
    """The local socket for this profile: one qtedit per user data
    directory, as Komodo's commandments pipe lived in it."""
    digest = hashlib.sha1(os.path.normcase(os.path.abspath(profile_dir)).encode("utf-8")).hexdigest()[:16]
    return f"qtedit-{digest}"


def send_to_running(name, lines, timeout=CONNECT_MS):
    """The commandments to the qtedit listening on `name`; False if none
    is (this process is to be the one)."""
    socket = QLocalSocket()
    socket.connectToServer(name)
    if not socket.waitForConnected(timeout):
        return False
    # The lines, then END; the server's ACK says it has them all (a
    # Windows named pipe closed at once may lose what is still in it).
    socket.write("".join(line + "\n" for line in lines + [END]).encode("utf-8"))
    socket.flush()
    socket.waitForBytesWritten(timeout)
    deadline = QDeadlineTimer(5 * timeout)
    while not bytes(socket.peek(64)).startswith(ACK.encode()) and not deadline.hasExpired():
        if not socket.waitForReadyRead(max(deadline.remainingTime(), 0)):
            break
    socket.disconnectFromServer()
    if socket.state() != QLocalSocket.LocalSocketState.UnconnectedState:
        socket.waitForDisconnected(timeout)
    return True


class CommandmentServer(QObject):
    """koCommandmentService's reader: each connection's lines, once END
    came (answered with ACK) or it closed, as `received` (an empty list:
    a plain second start)."""

    received = Signal(list)

    def __init__(self, name, parent=None):
        super().__init__(parent)
        self._server = QLocalServer(self)
        self._sockets = {}  # the open connections and what came so far
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._on_connection)
        if not self._server.listen(name):
            # A socket file left by a qtedit that crashed (Unix).
            QLocalServer.removeServer(name)
            self._server.listen(name)

    def is_listening(self):
        return self._server.isListening()

    def close(self):
        for socket in list(self._sockets):
            self._finish(socket, emit=False)
        self._server.close()

    def _on_connection(self):
        while self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            self._sockets[socket] = bytearray()
            socket.readyRead.connect(lambda s=socket: self._read(s))
            socket.disconnected.connect(lambda s=socket: self._finish(s))
            if socket.state() != QLocalSocket.LocalSocketState.ConnectedState:
                self._finish(socket)

    def _read(self, socket):
        if socket not in self._sockets:
            return
        data = self._sockets[socket]
        data.extend(bytes(socket.readAll()))
        if data == END.encode() + b"\n" or data.endswith(b"\n" + END.encode() + b"\n"):
            socket.write(ACK.encode() + b"\n")
            socket.flush()
            self._finish(socket)

    def _finish(self, socket, emit=True):
        """A connection's end: once, whichever comes first."""
        if socket not in self._sockets:
            return
        data = self._sockets.pop(socket)
        data.extend(bytes(socket.readAll()))
        socket.readyRead.disconnect()
        socket.disconnected.disconnect()
        # The client hangs up once it has the ACK.
        socket.disconnected.connect(socket.deleteLater)
        if socket.state() != QLocalSocket.LocalSocketState.ConnectedState:
            socket.deleteLater()
        if emit:
            lines = [line for line in data.decode("utf-8", "replace").split("\n") if line.strip()]
            self.received.emit([line for line in lines if line != END])

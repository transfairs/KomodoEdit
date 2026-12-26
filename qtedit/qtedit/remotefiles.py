"""Remote files over FTP, FTPS, SFTP and SCP: a port of Komodo's
koRemoteConnectionService, remotefilelib, koFTP, koSFTP and koSCP.

A remote file is named by a URI, as in Komodo:

    protocol://server_alias/path          (a server from the Servers prefs)
    protocol://[user[:password]@]host[:port]/path

The path in a URI is percent-quoted. A connection is opened once per
protocol, host, port and user and kept for reuse until it has been idle
for the remotefiles_inactiveConnectionExpirySeconds pref.

This module has no Qt in it. Whatever needs to ask the user (a login, an
unknown SSH host key, an untrusted FTPS certificate, a key passphrase)
goes through `RemoteService.ui`, an object with the methods of `NoUI`.

Deliberate deviations from Komodo:
- SSH host keys are checked. Komodo accepted any host key. Keys come
  from the user's known_hosts (read only) and qtedit's own known_hosts,
  where a key the user accepts is added. A changed key is refused.
- FTPS certificates are verified. An untrusted one is used only if the
  user accepts it, for that connection.
- Server passwords are kept in the system's keyring (server_passwords),
  read when a connection needs them; Komodo kept them in the Mozilla
  password manager. Without a usable keyring they stay in servers.json
  (mode 0600) in qtedit's config directory, as qtedit had them first;
  passwords found there are moved to the keyring once there is one.
"""
import base64
import ftplib
import hashlib
import json
import os
import posixpath
import re
import shlex
import socket
import ssl
import stat
import time
import uuid
from dataclasses import asdict, dataclass, field
from urllib.parse import quote, unquote

from qtedit import server_passwords

PROTOCOLS = ("ftp", "ftps", "sftp", "scp")
# remotefilelib.koRFProtocolDefaultPort
DEFAULT_PORTS = {"ftp": 21, "ftps": 21, "sftp": 22, "scp": 22}
# The pref panel's labels; Komodo stores the protocol as its label.
PROTOCOL_LABELS = {"ftp": "FTP", "ftps": "FTPS", "sftp": "SFTP", "scp": "SCP"}

DEFAULT_TIMEOUT = 30          # remotefiles_defaultConnectionTimeout
DEFAULT_EXPIRY = 900          # remotefiles_inactiveConnectionExpirySeconds
VERIFY_INTERVAL = 30          # koRemoteSSH.do_verifyConnected

# Set by tests: the user's known_hosts (read only) and SSH agent.
SYSTEM_KNOWN_HOSTS = os.path.join(os.path.expanduser("~"), ".ssh", "known_hosts")
USE_AGENT = True

_URI_RE = re.compile(r"^(ftp|ftps|sftp|scp)://", re.IGNORECASE)


class RemoteError(OSError):
    """A remote operation failed; the message is shown to the user. An
    OSError, so code reading or writing a file handles it as well."""


class LoginCancelled(RemoteError):
    def __init__(self):
        super().__init__("Login cancelled by user.")


def is_remote(path):
    return isinstance(path, str) and bool(_URI_RE.match(path))


def abspath(path):
    """os.path.abspath, but a remote URI stays as it is."""
    return path if is_remote(path) else os.path.abspath(path)


# Server prefs ----------------------------------------------------------


@dataclass
class ServerInfo:
    """koServerInfo: one entry of the Servers pref panel."""
    protocol: str = "FTP"       # the label: FTP, FTPS, SFTP or SCP
    alias: str = ""
    hostname: str = ""
    port: int = -1
    username: str = ""
    password: str = ""
    path: str = ""
    passive: int = 1
    privatekey: str = ""
    guid: str = ""
    keyring: bool = False  # the password is in the keyring, not in servers.json
    # (whether `password` was read from the keyring: an empty one then
    # means "none", not "not read")
    password_loaded: bool = field(default=False, compare=False, repr=False)

    @property
    def scheme(self):
        return self.protocol.lower()


def _config_dir():
    from PySide6.QtCore import QStandardPaths
    from qtedit import userdata
    return userdata.location(QStandardPaths.StandardLocation.AppConfigLocation)


def servers_path():
    return os.path.join(_config_dir(), "servers.json")


def known_hosts_path():
    return os.path.join(_config_dir(), "known_hosts")


def _read_servers(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    servers = []
    for entry in data.get("servers", []):
        entry = {k: v for k, v in entry.items() if k in ServerInfo.__dataclass_fields__}
        entry.pop("password_loaded", None)
        try:
            info = ServerInfo(**entry)
        except TypeError:
            continue
        try:
            info.port = int(info.port)
        except (TypeError, ValueError):
            info.port = -1
        if info.keyring:
            info.password = ""  # read when needed: server_password()
        servers.append(info)
    return servers


def load_servers(path=None):
    """koRemoteConnectionService.getServerInfoList: sorted by alias.
    Passwords still in the file move to the keyring, if there is one."""
    path = path or servers_path()
    servers = _read_servers(path)
    if any(s.password and not s.keyring for s in servers) and server_passwords.available():
        save_servers(servers, path)
        servers = _read_servers(path)
    servers.sort(key=lambda s: s.alias.lower())
    return servers


def server_password(server):
    """The server's password, from the keyring if it is kept there."""
    if server.keyring and not server.password_loaded:
        server.password = server_passwords.get(server.guid) or ""
        server.password_loaded = True
    return server.password


def save_servers(servers, path=None):
    """saveServerInfoList. Passwords go to the keyring; without one the
    file holds them, so only the user may read it."""
    path = path or servers_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    before = {s.guid: s for s in _read_servers(path) if s.guid}
    keyring = server_passwords.available()
    entries = []
    for server in servers:
        if not server.guid:
            server.guid = "{%s}" % uuid.uuid4()
        entry = asdict(server)
        entry.pop("password_loaded")
        unread = server.keyring and not server.password_loaded and not server.password
        if unread:
            entry["keyring"] = True  # unchanged where it is
        elif keyring and server.password and server_passwords.set(server.guid, server.password):
            entry["password"], entry["keyring"] = "", True
        else:
            entry["keyring"] = False
            old = before.get(server.guid)
            if old is not None and old.keyring:
                server_passwords.delete(server.guid)  # cleared, or the keyring failed
        entries.append(entry)
    kept = {server.guid for server in servers}
    for guid, old in before.items():
        if old.keyring and guid not in kept:
            server_passwords.delete(guid)
    data = {"servers": entries}
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


# URIs ------------------------------------------------------------------


@dataclass
class Location:
    """Where a URI points: the server details and the path on it."""
    protocol: str               # lower case scheme
    hostname: str = ""
    port: int = -1
    username: str = ""
    password: str = ""
    path: str = ""
    alias: str = ""             # set when the URI names a configured server
    passive: int = 1
    privatekey: str = ""
    server_path: str = ""       # the server's default path (from the prefs)

    @property
    def effective_port(self):
        return self.port if self.port and self.port > 0 else DEFAULT_PORTS[self.protocol]

    def site(self):
        """The URI's server part: the alias, or user@host[:port]."""
        if self.alias:
            return self.alias
        site = quote(self.username, safe="") + "@" if self.username else ""
        site += self.hostname
        if self.port and self.port > 0 and self.port != DEFAULT_PORTS[self.protocol]:
            site += f":{self.port}"
        return site

    def base_uri(self):
        return f"{self.protocol}://{self.site()}"

    def uri_for(self, path):
        """getUriForConnectionAndRfInfo."""
        return self.base_uri() + "/" + quote(path.lstrip("/"), safe="/~")


def parse_uri(uri, servers=None):
    """filebrowser.js getURIInfo with _getServerDetailsFromUri: a server
    alias brings in that server's settings. Returns None for a URI that
    isn't remote."""
    match = _URI_RE.match(uri or "")
    if not match:
        return None
    protocol = match.group(1).lower()
    rest = uri[match.end():]
    site, slash, path = rest.partition("/")
    path = unquote(slash + path) if slash else ""
    server = next((s for s in servers or () if s.alias == unquote(site)), None)
    if server is not None:
        return Location(protocol=server.scheme if server.scheme in PROTOCOLS else protocol,
                        hostname=server.hostname.strip(), port=server.port,
                        username=server.username, password=server_password(server),
                        path=path or server.path, alias=server.alias,
                        passive=server.passive, privatekey=server.privatekey,
                        server_path=server.path)
    user, at, host = site.rpartition("@")
    username, _, password = user.partition(":")
    hostname, _, port = host.partition(":")
    try:
        port = int(port) if port else -1
    except ValueError:
        port = -1
    return Location(protocol=protocol, hostname=hostname, port=port,
                    username=unquote(username), password=unquote(password), path=path)


def server_of(uri):
    """The "scheme://site" a remote URI is on (site: an alias, or
    user@host:port), or None."""
    match = _URI_RE.match(uri or "")
    if not match:
        return None
    return uri[:match.end()] + uri[match.end():].partition("/")[0]


def join(dirname, name):
    """koRemoteFileInfo._join_path."""
    return dirname + name if dirname.endswith("/") else dirname + "/" + name


def parent_path(path):
    """getParentPath: "/" has no parent."""
    path = path.rstrip("/")
    if not path:
        return None
    parent = posixpath.dirname(path)
    return parent or "/"


# File info ---------------------------------------------------------------


@dataclass
class RemoteInfo:
    """koRemoteFileInfo."""
    name: str
    path: str
    mode: int = 0
    size: int = 0
    mtime: float = 0
    link_target: str = None
    is_link: bool = False       # originalIsSymlink: a symlink, now followed

    @property
    def is_dir(self):
        return stat.S_ISDIR(self.mode)

    @property
    def is_file(self):
        return not self.is_dir


_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_TYPE_BITS = {"d": stat.S_IFDIR, "-": stat.S_IFREG, "l": stat.S_IFLNK, "s": stat.S_IFSOCK,
              "b": stat.S_IFBLK, "c": stat.S_IFCHR}
_UNIX_LINE = re.compile(
    r"^(?P<mode>[-dlsbcp][-rwxXsStTl+.@]{9})\S*\s+"
    r"(?:\d+\s+)?(?:(?P<owner>\S+)\s+)?(?:(?P<group>\S+)\s+)?(?P<size>\d+)\s+"
    r"(?P<date>(?:[A-Za-z]{3}\s+\d{1,2}|\d{1,2}\s+[A-Za-z]{3})\s+(?:\d{4}|\d{1,2}:\d{2})"
    r"|\d{4}-\d{2}-\d{2}\s+\d{1,2}:\d{2})\s(?P<name>.*)$")
_DOS_LINE = re.compile(r"^(\d\d-\d\d-\d\d\s+\d\d:\d\d[AP]M)\s+(\S+)\s+(.*)$")


def _mode_from_string(mode_str):
    """koRemoteFileInfo.initFromDirectoryListing's permission bits."""
    mode = _TYPE_BITS.get(mode_str[0], stat.S_IFREG)
    bits = ((1, "r", stat.S_IRUSR), (2, "w", stat.S_IWUSR), (3, "x", stat.S_IXUSR),
            (4, "r", stat.S_IRGRP), (5, "w", stat.S_IWGRP), (6, "x", stat.S_IXGRP),
            (7, "r", stat.S_IROTH), (8, "w", stat.S_IWOTH), (9, "x", stat.S_IXOTH))
    for index, char, bit in bits:
        if mode_str[index:index + 1] == char:
            mode |= bit
    specials = ((3, stat.S_IXUSR, stat.S_ISUID), (6, stat.S_IXGRP, stat.S_ISGID),
                (9, stat.S_IXOTH, stat.S_ISVTX))
    for index, exec_bit, special in specials:
        char = mode_str[index:index + 1]
        if char in ("s", "t"):
            mode |= exec_bit | special
        elif char in ("S", "T"):
            mode |= special
    return mode


def _parse_date(date, now=None):
    """The listing's date: "Mon DD HH:MM" (this year, or last year if
    that would be in the future), "Mon DD YYYY", "DD Mon ..." or
    "YYYY-MM-DD HH:MM". 0 if it can't be read."""
    now = time.time() if now is None else now
    parts = date.split()
    try:
        if len(parts) == 2:  # ISO
            return time.mktime(time.strptime(" ".join(parts), "%Y-%m-%d %H:%M"))
        first, second, year_or_time = parts
        month, day = (first, second) if first[0].isalpha() else (second, first)
        month_no = _MONTHS.index(month.lower()) + 1
        if ":" in year_or_time:
            hour, minute = (int(x) for x in year_or_time.split(":"))
            year = time.localtime(now).tm_year
            stamp = time.mktime((year, month_no, int(day), hour, minute, 0, 0, 0, -1))
            if stamp >= now + 2 * 24 * 3600:
                stamp = time.mktime((year - 1, month_no, int(day), hour, minute, 0, 0, 0, -1))
            return stamp
        return time.mktime((int(year_or_time), month_no, int(day), 0, 0, 0, 0, 0, -1))
    except (ValueError, IndexError):
        return 0


def parse_list_line(dirname, line, now=None):
    """koRemoteFileInfo.initFromDirectoryListing: one line of an "ls -l"
    style (Unix) or DOS style listing. None for a line it can't read
    ("total 12", blank lines)."""
    line = line.rstrip("\r\n")
    match = _UNIX_LINE.match(line)
    if match:
        mode = _mode_from_string(match.group("mode"))
        name, target = match.group("name"), None
        if stat.S_ISLNK(mode) and " -> " in name:
            name, target = name.split(" -> ", 1)
            if not target.startswith(("/", "~")):
                target = join(dirname, target)
        return RemoteInfo(name=name, path=join(dirname, name), mode=mode,
                          size=int(match.group("size")), mtime=_parse_date(match.group("date"), now),
                          link_target=target, is_link=stat.S_ISLNK(mode))
    match = _DOS_LINE.match(line)
    if match:
        date, size, name = match.groups()
        mode = stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR
        if size.startswith("<DIR>"):
            mode |= stat.S_IFDIR
            size = "0"
        else:
            mode |= stat.S_IFREG
        try:
            mtime = time.mktime(time.strptime(date, "%m-%d-%y  %I:%M%p"))
        except ValueError:
            try:
                mtime = time.mktime(time.strptime(re.sub(r"\s+", " ", date), "%m-%d-%y %I:%M%p"))
            except ValueError:
                mtime = 0
        return RemoteInfo(name=name, path=join(dirname, name), mode=mode,
                          size=int(size) if size.isdigit() else 0, mtime=mtime)
    return None


def parse_listing(dirname, lines, now=None):
    """The entries of a directory listing, without "." and ".."."""
    result = []
    for line in lines:
        info = parse_list_line(dirname, line, now)
        if info is not None and info.name not in (".", ".."):
            result.append(info)
    return result


# Talking to the user ---------------------------------------------------------


class NoUI:
    """What a connection asks the user. Without a UI every question gets
    "no": logins are cancelled, unknown host keys refused."""

    def ask_login(self, title, server, username):
        """Returns (username, password), or None if cancelled."""
        return None

    def confirm_host_key(self, host, key_type, fingerprint):
        return False

    def ask_passphrase(self, key_path):
        return None

    def confirm_certificate(self, host, error):
        return False


# Connections ----------------------------------------------------------------


class Connection:
    """koRFConnection: one logged-in connection. Paths are absolute paths
    on the server ("~" and "~/x" are taken from the home directory)."""

    protocol = ""

    def __init__(self, location, ui, timeout=DEFAULT_TIMEOUT):
        self.hostname = location.hostname
        self.port = location.effective_port
        self.username = location.username
        self.password = location.password
        self.passive = location.passive
        self.privatekey = location.privatekey
        self.alias = location.alias
        self.ui = ui
        self.timeout = timeout
        self.last_used = time.time()
        self._home = None
        self._list_cache = {}       # dir path -> (time listed, [RemoteInfo])

    # The login loop (remotefilelib.open) -----------------------------

    def open(self, path=""):
        error = ""
        for attempt in range(1, 4):
            if not self.username or attempt > 1:
                title = "Authentication"
                if path:
                    shown = "..." + path[-40:] if len(path) > 40 else path
                    title += ", opening file: " + shown
                if error:
                    title += ". Failed, try again..."
                answer = self.ui.ask_login(title, self.hostname, self.username)
                if answer is None:
                    self.close()
                    raise LoginCancelled()
                self.username, self.password = answer
            if self._login(attempt):
                return self
            error = "failed"
        self.close()
        raise RemoteError("Authentication failed.")

    def _login(self, attempt):
        """One login try: True if logged in, False for a wrong username
        or password; raises RemoteError otherwise."""
        raise NotImplementedError

    def alive(self):
        raise NotImplementedError

    def close(self):
        raise NotImplementedError

    # Paths -----------------------------------------------------------

    def home(self):
        if self._home is None:
            self._home = self._get_home()
        return self._home

    def _get_home(self):
        raise NotImplementedError

    def fix_path(self, path):
        """remotefilelib._fixPath: "~" paths from the home directory,
        no trailing slash, "/" for an empty path."""
        if not path:
            return "/"
        if path == "~" or path.startswith("~/"):
            path = self.home().rstrip("/") + path[1:]
        if len(path) > 1:
            path = path.rstrip("/") or "/"
        return path

    # Operations ------------------------------------------------------

    def list(self, path, refresh=False):
        """The entries of the directory; a listing younger than the
        cache is reused unless `refresh`."""
        path = self.fix_path(path)
        if not refresh and path in self._list_cache:
            return self._list_cache[path][1]
        entries = self._list(path)
        for entry in entries:
            if entry.is_link:
                self._follow_link(entry)
        self._list_cache[path] = (time.time(), entries)
        return entries

    def listed_at(self, path):
        """When the directory was last listed (filebrowser's "Cached at")."""
        cached = self._list_cache.get(self.fix_path(path))
        return cached[0] if cached else 0

    def invalidate(self, path):
        self._list_cache.pop(self.fix_path(path), None)

    def _follow_link(self, entry):
        """_followSymlink: a link takes the mode of what it points to (a
        broken link stays a file)."""
        try:
            target = self.stat(entry.link_target or entry.path, follow=False)
        except RemoteError:
            target = None
        if target is not None and not stat.S_ISLNK(target.mode):
            entry.mode = target.mode

    def stat(self, path, follow=True):
        """The info for the path, None if there is nothing there."""
        path = self.fix_path(path)
        if path == "/":
            return RemoteInfo(name="/", path="/", mode=stat.S_IFDIR | 0o755)
        parent = parent_path(path)
        name = posixpath.basename(path)
        for entry in self.list(parent, refresh=True) if follow else self._list(parent):
            if entry.name == name:
                return entry
        return None

    def read(self, path):
        raise NotImplementedError

    def write(self, path, data):
        raise NotImplementedError

    def mkdir(self, path):
        raise NotImplementedError

    def rename(self, old, new):
        raise NotImplementedError

    def remove(self, path):
        raise NotImplementedError

    def rmdir(self, path):
        raise NotImplementedError

    def remove_tree(self, path):
        """removeDirectoryRecursively."""
        for entry in self.list(path, refresh=True):
            if entry.is_dir and not entry.is_link:
                self.remove_tree(entry.path)
            else:
                self.remove(entry.path)
        self.rmdir(path)

    def _touched(self, *paths):
        for path in paths:
            parent = parent_path(self.fix_path(path))
            if parent:
                self._list_cache.pop(parent, None)


def _socket_error(exc, host, port):
    if isinstance(exc, socket.timeout):
        return RemoteError(f"Connection to {host}:{port} timed out.")
    if isinstance(exc, socket.gaierror):
        return RemoteError(f"Unknown host: {host}")
    return RemoteError(str(exc) or exc.__class__.__name__)


# SSH (SFTP and SCP) -------------------------------------------------------------


def _fingerprint(key):
    digest = hashlib.sha256(key.asbytes()).digest()
    return "SHA256:" + base64.b64encode(digest).decode().rstrip("=")


class _SSHConnection(Connection):
    """koRemoteSSH: the SSH transport and its login."""

    def __init__(self, location, ui, timeout=DEFAULT_TIMEOUT):
        super().__init__(location, ui, timeout)
        self._transport = None
        self._last_verified = time.time()

    def open(self, path=""):
        self._open_transport()
        return super().open(path)

    def _open_transport(self):
        import paramiko
        try:
            sock = socket.create_connection((self.hostname, self.port), timeout=self.timeout)
        except OSError as exc:
            raise _socket_error(exc, self.hostname, self.port) from None
        try:
            transport = paramiko.Transport(sock)
            transport.banner_timeout = self.timeout
            transport.use_compression(True)  # remotefiles_sftp_compression_enabled
            transport.start_client(timeout=self.timeout)
        except (paramiko.SSHException, OSError) as exc:
            sock.close()
            if "banner" in str(exc).lower():
                raise RemoteError(
                    f"{self.hostname}:{self.port} is not a recognized SSH server. Please recheck "
                    f"your {self.protocol.upper()} server and port configuration.") from None
            raise RemoteError(str(exc) or "SSH negotiation failed") from None
        self._transport = transport
        self._check_host_key()

    def _host_key_name(self):
        return self.hostname if self.port == 22 else f"[{self.hostname}]:{self.port}"

    def _check_host_key(self):
        """Not in Komodo: the server's key must be known, or accepted by
        the user; a known host with a different key is refused."""
        import paramiko
        key = self._transport.get_remote_server_key()
        name = self._host_key_name()
        known = paramiko.HostKeys()
        for path in (SYSTEM_KNOWN_HOSTS, known_hosts_path()):
            if path and os.path.exists(path):
                try:
                    known.load(path)
                except (OSError, paramiko.SSHException):
                    pass
        entries = known.lookup(name)
        if entries is not None and key.get_name() in entries:
            if entries[key.get_name()] == key:
                return
            self.close()
            raise RemoteError(
                f"The {key.get_name()} host key of {name} has changed (it is now "
                f"{_fingerprint(key)}). This can mean someone is intercepting the connection; "
                f"qtedit won't connect. Check the server's key and update your known_hosts.")
        if not self.ui.confirm_host_key(name, key.get_name(), _fingerprint(key)):
            self.close()
            raise LoginCancelled()
        own = paramiko.HostKeys()
        path = known_hosts_path()
        if os.path.exists(path):
            try:
                own.load(path)
            except (OSError, paramiko.SSHException):
                pass
        own.add(name, key.get_name(), key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        own.save(path)

    def _reopen_if_closed(self):
        if self._transport is None or not self._transport.is_active():
            self.close()
            self._open_transport()

    def _login(self, attempt):
        import paramiko
        self._reopen_if_closed()
        if USE_AGENT and self._auth_agent():
            return True
        # Agent authentication can close the transport.
        self._reopen_if_closed()
        if self.privatekey and attempt == 1 and self._auth_key():
            return True
        try:
            self._transport.auth_password(self.username, self.password or "")
        except paramiko.BadAuthenticationType as exc:
            allowed = getattr(exc, "allowed_types", [])
            if "password" not in allowed and "keyboard-interactive" not in allowed:
                raise RemoteError("Remote SSH server does not allow password authentication. "
                                  f"Allowed types are: {', '.join(allowed)}") from None
            return False
        except paramiko.AuthenticationException:
            return False
        except (paramiko.SSHException, OSError) as exc:
            raise RemoteError(str(exc)) from None
        if not self._transport.is_authenticated():
            return False
        self._after_login()
        return True

    def _auth_agent(self):
        import paramiko
        try:
            keys = paramiko.Agent().get_keys()
        except (paramiko.SSHException, OSError):
            return False
        for key in keys:
            try:
                self._transport.auth_publickey(self.username, key)
            except paramiko.BadAuthenticationType:
                return False
            except paramiko.SSHException:
                continue
            if self._transport.is_authenticated():
                self._after_login()
                return True
        return False

    _loaded_keys = {}

    def _load_key(self):
        """load_private_key: asks for the passphrase if the key has one."""
        import paramiko
        path = os.path.expanduser(self.privatekey)
        if path in self._loaded_keys:
            return self._loaded_keys[path]
        passphrase = None
        for _ in range(3):
            try:
                key = paramiko.PKey.from_path(path, passphrase=passphrase)
            except paramiko.PasswordRequiredException:
                key = None
            except (OSError, paramiko.SSHException, ValueError) as exc:
                if passphrase is None or "passphrase" not in str(exc).lower():
                    raise RemoteError(f"Private key authentication error.\nKey file: '{path}'\n"
                                      f"Reason: {exc}") from None
                key = None
            if key is not None:
                self._loaded_keys[path] = key
                return key
            passphrase = self.ui.ask_passphrase(path)
            if passphrase is None:
                return None
        return None

    def _auth_key(self):
        import paramiko
        key = self._load_key()
        if key is None:
            return False
        try:
            self._transport.auth_publickey(self.username, key)
        except paramiko.BadAuthenticationType:
            return False
        except paramiko.SSHException:
            return False
        if self._transport.is_authenticated():
            self._after_login()
            return True
        return False

    def _after_login(self):
        pass

    def alive(self):
        """do_verifyConnected: every 30 seconds of reuse, a cheap request
        proves the connection still works."""
        if self._transport is None or not self._transport.is_active():
            return False
        if time.time() - self._last_verified < VERIFY_INTERVAL:
            return True
        try:
            self._ping()
        except Exception:  # noqa: BLE001 (any failure means: reconnect)
            return False
        self._last_verified = time.time()
        return True

    def _ping(self):
        raise NotImplementedError

    def is_open(self):
        """Whether the transport is up (no request is made, unlike alive())."""
        return self._transport is not None and self._transport.is_active()

    def run_command(self, command, data=None, timeout=None, on_output=None, on_channel=None):
        """koISSHConnection.runCommand: the command run by the server's
        shell, `data` (bytes) as its input. Returns (exit status, stdout
        bytes, stderr bytes). on_output(bytes) gets stdout as it comes;
        on_channel(channel) is told the channel (closing it stops the
        command). `timeout` is how long the command may stay silent
        (default: the connection timeout). Safe to call from several
        threads: each call has a channel of its own."""
        import paramiko
        timeout = self.timeout if timeout is None else timeout
        try:
            channel = self._transport.open_session(timeout=self.timeout)
        except (paramiko.SSHException, OSError, AttributeError) as exc:
            raise RemoteError(str(exc) or exc.__class__.__name__) from None
        if on_channel is not None:
            on_channel(channel)
        out, err = bytearray(), bytearray()
        try:
            channel.exec_command(command)
            if data is not None:
                channel.sendall(data)
            channel.shutdown_write()
            silent_since = time.monotonic()
            while True:
                got = False
                if channel.recv_ready():
                    chunk = channel.recv(65536)
                    if chunk:
                        got = True
                        out += chunk
                        if on_output is not None:
                            on_output(bytes(chunk))
                if channel.recv_stderr_ready():
                    chunk = channel.recv_stderr(65536)
                    if chunk:
                        got = True
                        err += chunk
                if got:
                    silent_since = time.monotonic()
                    continue
                if channel.exit_status_ready() or channel.closed:
                    break
                if time.monotonic() - silent_since > timeout:
                    raise RemoteError(f"The command on {self.hostname} timed out.")
                channel.status_event.wait(0.05)
            # What is still buffered after the exit status.
            channel.settimeout(self.timeout)
            for receive, buffer in ((channel.recv, out), (channel.recv_stderr, err)):
                while True:
                    try:
                        chunk = receive(65536)
                    except (socket.timeout, TimeoutError, OSError):
                        break
                    if not chunk:
                        break
                    buffer += chunk
                    if receive == channel.recv and on_output is not None:
                        on_output(bytes(chunk))
            status = channel.recv_exit_status() if channel.exit_status_ready() else -1
            return status, bytes(out), bytes(err)
        except RemoteError:
            raise
        except Exception as exc:  # noqa: BLE001 (paramiko.SSHException, OSError)
            raise RemoteError(str(exc) or exc.__class__.__name__) from None
        finally:
            try:
                channel.close()
            except Exception:  # noqa: BLE001
                pass

    def close(self):
        if self._transport is not None:
            try:
                self._transport.close()
            except Exception:  # noqa: BLE001
                pass
            self._transport = None


class SFTPConnection(_SSHConnection):
    """koSFTP."""

    protocol = "sftp"

    def __init__(self, location, ui, timeout=DEFAULT_TIMEOUT):
        super().__init__(location, ui, timeout)
        self._sftp = None

    def _after_login(self):
        import paramiko
        self._sftp = paramiko.SFTPClient.from_transport(self._transport)
        self._sftp.get_channel().settimeout(self.timeout)

    def _ping(self):
        self._sftp.stat(".")

    def _call(self, func, *args):
        """Runs func(*args), or func() if it is a closure over the path
        given as the only argument."""
        try:
            return func(*args) if func.__name__ not in ("read", "write") else func()
        except FileNotFoundError as exc:
            raise RemoteError(f"No such file or directory: {exc.filename or args[0]}") from None
        except PermissionError as exc:
            raise RemoteError(f"Permission denied: {exc.filename or args[0]}") from None
        except OSError as exc:
            raise RemoteError(str(exc) or exc.__class__.__name__) from None
        except Exception as exc:  # paramiko.SSHException and friends
            raise RemoteError(str(exc) or exc.__class__.__name__) from None

    def _get_home(self):
        return self._call(self._sftp.normalize, ".")

    def _info(self, dirname, attr):
        return RemoteInfo(name=attr.filename, path=join(dirname, attr.filename),
                          mode=attr.st_mode or 0, size=attr.st_size or 0,
                          mtime=attr.st_mtime or 0, is_link=stat.S_ISLNK(attr.st_mode or 0))

    def _list(self, path):
        entries = [self._info(path, a) for a in self._call(self._sftp.listdir_attr, path)]
        return [e for e in entries if e.name not in (".", "..")]

    def _follow_link(self, entry):
        try:
            entry.link_target = self._sftp.readlink(entry.path)
            entry.mode = self._sftp.stat(entry.path).st_mode
        except Exception:  # noqa: BLE001 (a broken link)
            pass

    def stat(self, path, follow=True):
        path = self.fix_path(path)
        try:
            attr = self._sftp.stat(path) if follow else self._sftp.lstat(path)
        except FileNotFoundError:
            return None
        except Exception as exc:  # noqa: BLE001
            raise RemoteError(str(exc) or exc.__class__.__name__) from None
        name = posixpath.basename(path) or "/"
        return RemoteInfo(name=name, path=path, mode=attr.st_mode or 0, size=attr.st_size or 0,
                          mtime=attr.st_mtime or 0)

    def read(self, path):
        path = self.fix_path(path)

        def read():
            with self._sftp.open(path, "rb") as f:
                f.prefetch()
                return f.read()
        return self._call(read, path)

    def write(self, path, data):
        path = self.fix_path(path)

        def write():
            with self._sftp.open(path, "wb") as f:
                f.write(data)
        self._call(write, path)
        self._touched(path)

    def mkdir(self, path):
        self._call(self._sftp.mkdir, self.fix_path(path))
        self._touched(path)

    def rename(self, old, new):
        self._call(self._sftp.rename, self.fix_path(old), self.fix_path(new))
        self._touched(old, new)

    def remove(self, path):
        self._call(self._sftp.remove, self.fix_path(path))
        self._touched(path)

    def rmdir(self, path):
        self._call(self._sftp.rmdir, self.fix_path(path))
        self._touched(path)

    def close(self):
        if self._sftp is not None:
            try:
                self._sftp.close()
            except Exception:  # noqa: BLE001
                pass
            self._sftp = None
        super().close()


def _shell_quote(path):
    """koSCP._escapePath, but with a "~/" prefix left for the shell."""
    if path == "~":
        return "~"
    if path.startswith("~/"):
        return "~/" + shlex.quote(path[2:])
    return shlex.quote(path)


class SCPConnection(_SSHConnection):
    """koSCP: shell commands over SSH ("ls -la", "mv", ...) and the scp
    protocol ("scp -f" / "scp -t") for the file contents."""

    protocol = "scp"

    def _run(self, command, data=None):
        """runCommand: (exit status, stdout bytes, stderr bytes)."""
        try:
            channel = self._transport.open_session(timeout=self.timeout)
            channel.settimeout(self.timeout)
            channel.exec_command(command)
            if data is not None:
                channel.sendall(data)
                channel.shutdown_write()
            out, err = bytearray(), bytearray()
            while True:
                chunk = channel.recv(65536)
                if not chunk:
                    break
                out += chunk
            while True:
                chunk = channel.recv_stderr(65536)
                if not chunk:
                    break
                err += chunk
            status = channel.recv_exit_status()
            channel.close()
            return status, bytes(out), bytes(err)
        except (socket.timeout, TimeoutError):
            raise RemoteError(f"Connection to {self.hostname}:{self.port} timed out.") from None
        except Exception as exc:  # noqa: BLE001 (paramiko.SSHException, OSError)
            raise RemoteError(str(exc) or exc.__class__.__name__) from None

    def _command(self, command):
        status, out, err = self._run(command)
        if status != 0:
            raise RemoteError(err.decode("utf-8", "replace").strip() or f"'{command}' failed")
        return out.decode("utf-8", "replace")

    def _ping(self):
        self._command("true")

    def _get_home(self):
        """_setHomeDirectory."""
        return self._command("pwd").strip() or "/"

    def _list(self, path):
        out = self._command(f"ls -la {_shell_quote(path)}")
        return parse_listing(path, out.splitlines())

    def stat(self, path, follow=True):
        path = self.fix_path(path)
        if path == "/":
            return RemoteInfo(name="/", path="/", mode=stat.S_IFDIR | 0o755)
        status, out, _err = self._run(f"ls -lad {_shell_quote(path)}")
        if status != 0:
            return None
        info = parse_list_line(parent_path(path), out.decode("utf-8", "replace").splitlines()[0]) \
            if out.strip() else None
        if info is None:
            return None
        info.name = posixpath.basename(path)
        info.path = path
        if follow and info.is_link:
            self._follow_link(info)
        return info

    def _follow_link(self, entry):
        status, out, _err = self._run(f"ls -ladL {_shell_quote(entry.path)}")
        if status == 0 and out.strip():
            target = parse_list_line("/", out.decode("utf-8", "replace").splitlines()[0])
            if target is not None:
                entry.mode = target.mode

    @staticmethod
    def _expect_ok(channel, what):
        """_getAcknowledgement: a 0 byte, or 1/2 and a message."""
        code = channel.recv(1)
        if code == b"\0":
            return
        message = bytearray()
        while not message.endswith(b"\n"):
            chunk = channel.recv(1)
            if not chunk:
                break
            message += chunk
        text = message.decode("utf-8", "replace").strip() or f"scp {what} failed"
        raise RemoteError(text)

    def read(self, path):
        """_scpReadFile: "C<mode> <length> <name>", the bytes, a 0 byte."""
        path = self.fix_path(path)
        try:
            channel = self._transport.open_session(timeout=self.timeout)
            channel.settimeout(self.timeout)
            channel.exec_command(f"scp -f {_shell_quote(path)}")
            channel.sendall(b"\0")
            header = bytearray()
            while not header.endswith(b"\n"):
                chunk = channel.recv(1)
                if not chunk:
                    break
                header += chunk
            if not header.startswith(b"C"):
                text = bytes(header[1:] if header[:1] in (b"\1", b"\2") else header)
                raise RemoteError(text.decode("utf-8", "replace").strip()
                                  or f"Could not read {path}")
            length = int(header.split()[1])
            channel.sendall(b"\0")
            data = bytearray()
            while len(data) < length:
                chunk = channel.recv(min(65536, length - len(data)))
                if not chunk:
                    raise RemoteError(f"Connection closed while reading {path}")
                data += chunk
            self._expect_ok(channel, "read")
            channel.sendall(b"\0")
            channel.close()
            return bytes(data)
        except RemoteError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RemoteError(str(exc) or exc.__class__.__name__) from None

    def write(self, path, data, permissions=0o644):
        """_scpWriteFile. An existing file keeps its permissions."""
        path = self.fix_path(path)
        existing = self.stat(path)
        if existing is not None:
            permissions = stat.S_IMODE(existing.mode) or permissions
        try:
            channel = self._transport.open_session(timeout=self.timeout)
            channel.settimeout(self.timeout)
            channel.exec_command(f"scp -t {_shell_quote(path)}")
            self._expect_ok(channel, "write")
            name = posixpath.basename(path)
            channel.sendall(f"C{permissions:04o} {len(data)} {name}\n".encode())
            self._expect_ok(channel, "write")
            channel.sendall(data)
            channel.sendall(b"\0")
            self._expect_ok(channel, "write")
            channel.shutdown_write()
            channel.close()
        except RemoteError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RemoteError(str(exc) or exc.__class__.__name__) from None
        self._touched(path)

    def mkdir(self, path):
        self._command(f"mkdir {_shell_quote(self.fix_path(path))}")
        self._touched(path)

    def rename(self, old, new):
        self._command(f"mv {_shell_quote(self.fix_path(old))} {_shell_quote(self.fix_path(new))}")
        self._touched(old, new)

    def remove(self, path):
        self._command(f"rm {_shell_quote(self.fix_path(path))}")
        self._touched(path)

    def rmdir(self, path):
        self._command(f"rmdir {_shell_quote(self.fix_path(path))}")
        self._touched(path)


# FTP and FTPS ------------------------------------------------------------------


class FTPConnection(Connection):
    """koFTP."""

    protocol = "ftp"

    def __init__(self, location, ui, timeout=DEFAULT_TIMEOUT):
        super().__init__(location, ui, timeout)
        self._ftp = None
        self._use_mlsd = True
        self._last_verified = time.time()

    def _new_ftp(self):
        return ftplib.FTP(timeout=self.timeout)

    def _connect(self):
        ftp = self._new_ftp()
        try:
            ftp.connect(self.hostname, self.port, timeout=self.timeout)
        except OSError as exc:
            raise _socket_error(exc, self.hostname, self.port) from None
        except ftplib.Error as exc:
            raise RemoteError(str(exc)) from None
        ftp.encoding = "utf-8"
        return ftp

    def open(self, path=""):
        self._ftp = self._connect()
        return super().open(path)

    def _login(self, attempt):
        if self._ftp is None:
            self._ftp = self._connect()
        try:
            self._ftp.login(self.username or "anonymous", self.password or "")
        except ftplib.error_perm as exc:
            if str(exc).startswith("530"):
                # The server may drop the connection after a failed login.
                self.close()
                return False
            raise RemoteError(str(exc)) from None
        except (ftplib.Error, OSError, EOFError) as exc:
            raise RemoteError(str(exc) or exc.__class__.__name__) from None
        self._ftp.set_pasv(bool(self.passive))
        self._after_login()
        return True

    def _after_login(self):
        pass

    def _call(self, func, *args, **kwargs):
        try:
            return func(*args, **kwargs)
        except (ftplib.Error, OSError, EOFError) as exc:
            raise RemoteError(str(exc) or exc.__class__.__name__) from None

    def alive(self):
        if self._ftp is None or self._ftp.sock is None:
            return False
        if time.time() - self._last_verified < VERIFY_INTERVAL:
            return True
        try:
            self._ftp.voidcmd("NOOP")
        except (ftplib.Error, OSError, EOFError):
            return False
        self._last_verified = time.time()
        return True

    def _get_home(self):
        return self._call(self._ftp.pwd) or "/"

    def _list(self, path):
        if self._use_mlsd:
            try:
                return self._mlsd(path)
            except ftplib.error_perm as exc:
                if not str(exc).startswith(("500", "501", "502", "504")):
                    raise RemoteError(str(exc)) from None
                self._use_mlsd = False  # not supported: LIST from now on
            except (ftplib.Error, OSError, EOFError) as exc:
                raise RemoteError(str(exc) or exc.__class__.__name__) from None
        # koFTP: "LIST -la" in the directory (some servers take "-la /dir"
        # for a path); plain "LIST" where the option isn't understood.
        self._call(self._ftp.cwd, path)
        lines = []
        try:
            self._ftp.retrlines("LIST -la", lines.append)
        except ftplib.error_perm:
            lines = []
            self._call(self._ftp.retrlines, "LIST", lines.append)
        except (ftplib.Error, OSError, EOFError) as exc:
            raise RemoteError(str(exc) or exc.__class__.__name__) from None
        return parse_listing(path, lines)

    def _mlsd(self, path):
        entries = []
        for name, facts in self._ftp.mlsd(path, facts=["type", "size", "modify", "unix.mode"]):
            kind = facts.get("type", "file").lower()
            if kind in ("cdir", "pdir") or name in (".", ".."):
                continue
            mode = stat.S_IFDIR if kind == "dir" else stat.S_IFREG
            is_link = "os.unix=symlink" in kind or kind == "os.unix=slink"
            if is_link:
                mode = stat.S_IFLNK
            try:
                mode |= int(facts.get("unix.mode", ""), 8)
            except ValueError:
                mode |= 0o644 if mode == stat.S_IFREG else 0o755
            mtime = 0
            modify = facts.get("modify", "")
            if modify:
                try:
                    mtime = time.mktime(time.strptime(modify[:14], "%Y%m%d%H%M%S")) - time.timezone
                except ValueError:
                    mtime = 0
            entries.append(RemoteInfo(name=name, path=join(path, name), mode=mode,
                                      size=int(facts.get("size", 0) or 0), mtime=mtime,
                                      is_link=is_link))
        return entries

    def _follow_link(self, entry):
        """A link to a directory can be changed into."""
        try:
            current = self._ftp.pwd()
            self._ftp.cwd(entry.path)
            self._ftp.cwd(current)
            entry.mode = stat.S_IFDIR | 0o755
        except (ftplib.Error, OSError, EOFError):
            entry.mode = stat.S_IFREG | 0o644

    def read(self, path):
        chunks = []
        self._call(self._ftp.retrbinary, f"RETR {self.fix_path(path)}", chunks.append)
        return b"".join(chunks)

    def write(self, path, data):
        import io
        path = self.fix_path(path)
        self._call(self._ftp.storbinary, f"STOR {path}", io.BytesIO(data))
        self._touched(path)

    def mkdir(self, path):
        self._call(self._ftp.mkd, self.fix_path(path))
        self._touched(path)

    def rename(self, old, new):
        self._call(self._ftp.rename, self.fix_path(old), self.fix_path(new))
        self._touched(old, new)

    def remove(self, path):
        self._call(self._ftp.delete, self.fix_path(path))
        self._touched(path)

    def rmdir(self, path):
        self._call(self._ftp.rmd, self.fix_path(path))
        self._touched(path)

    def close(self):
        if self._ftp is not None:
            try:
                self._ftp.quit()
            except Exception:  # noqa: BLE001
                try:
                    self._ftp.close()
                except Exception:  # noqa: BLE001
                    pass
            self._ftp = None


class FTPSConnection(FTPConnection):
    """koFTPS: "AUTH TLS" on the control connection, then "PROT P" for
    the data (in clear text if the server refuses it, as in Komodo)."""

    protocol = "ftps"

    def __init__(self, location, ui, timeout=DEFAULT_TIMEOUT):
        super().__init__(location, ui, timeout)
        self._context = ssl.create_default_context()
        self.data_encrypted = False

    def _new_ftp(self):
        return ftplib.FTP_TLS(context=self._context, timeout=self.timeout)

    def _connect(self):
        ftp = super()._connect()
        try:
            ftp.auth()
        except ssl.SSLCertVerificationError as exc:
            ftp.close()
            if not self.ui.confirm_certificate(self.hostname, exc.verify_message or str(exc)):
                raise LoginCancelled() from None
            self._context = ssl.create_default_context()
            self._context.check_hostname = False
            self._context.verify_mode = ssl.CERT_NONE
            ftp = super()._connect()
            try:
                ftp.auth()
            except (ftplib.Error, OSError) as exc2:
                raise RemoteError(f"TLS negotiation failed: {exc2}") from None
        except (ftplib.Error, OSError) as exc:
            ftp.close()
            raise RemoteError(f"TLS negotiation failed: {exc}") from None
        return ftp

    def _after_login(self):
        try:
            self._ftp.prot_p()
            self.data_encrypted = True
        except ftplib.Error:
            self.data_encrypted = False


CONNECTION_CLASSES = {"ftp": FTPConnection, "ftps": FTPSConnection,
                      "sftp": SFTPConnection, "scp": SCPConnection}


# The service ------------------------------------------------------------------


@dataclass
class RemoteService:
    """koRemoteConnectionService: the server prefs, open connections and
    the logins given this session."""

    ui: object = field(default_factory=NoUI)
    servers_file: str = None
    timeout: int = DEFAULT_TIMEOUT
    expiry: int = DEFAULT_EXPIRY
    _connections: dict = field(default_factory=dict)
    _sessions: dict = field(default_factory=dict)

    def servers(self):
        return load_servers(self.servers_file)

    def save_servers(self, servers):
        save_servers(servers, self.servers_file)

    def server(self, alias):
        return next((s for s in self.servers() if s.alias == alias), None)

    def parse(self, uri):
        return parse_uri(uri, self.servers())

    def connect(self, location, path=""):
        """_getConnection: a cached connection if one is still good, else
        a new one (with this session's login for the server, if any)."""
        if location.protocol not in PROTOCOLS:
            raise RemoteError(f"Unhandled protocol type: {location.protocol}")
        if not location.hostname:
            raise RemoteError(f"No server information for uri: {location.base_uri()}")
        self._expire()
        key = (location.protocol, location.hostname, location.effective_port, location.username)
        connection = self._connections.get(key)
        if connection is not None:
            if connection.alive():
                connection.last_used = time.time()
                connection.alias = location.alias
                return connection
            connection.close()
            del self._connections[key]
        session_key = (location.hostname, location.effective_port, location.username)
        if location.username and not location.password and session_key in self._sessions:
            location = Location(**{**asdict(location), "password": self._sessions[session_key]})
        connection = CONNECTION_CLASSES[location.protocol](location, self.ui, self.timeout)
        connection.open(path)
        self._connections[key] = connection
        self._sessions[(location.hostname, location.effective_port, connection.username)] = \
            connection.password
        return connection

    def connection_for_uri(self, uri):
        """(connection, path on the server, location) for a remote URI."""
        location = self.parse(uri)
        if location is None:
            raise RemoteError(f"Not a remote file: {uri}")
        connection = self.connect(location, location.path)
        return connection, connection.fix_path(location.path or "~"), location

    def open_connection(self, location):
        """The connection already open for the location, or None: no
        login, no request (other threads may use it for commands)."""
        if location is None or location.protocol not in PROTOCOLS:
            return None
        key = (location.protocol, location.hostname, location.effective_port, location.username)
        connection = self._connections.get(key)
        if connection is None:
            return None
        is_open = getattr(connection, "is_open", None)
        if is_open is not None and not is_open():
            return None
        return connection

    def cached_is_dir(self, uri):
        """Whether a remote URI is a folder, from the listings made
        already: True, False, or None when nothing says (no network)."""
        location = parse_uri(uri)  # no server prefs read: the URI's own site
        if location is None:
            return None
        if location.path in ("", "/"):
            return True
        target = location.path.rstrip("/")
        site = location.site()
        for connection in list(self._connections.values()):
            if connection.protocol != location.protocol or site not in (
                    connection.alias, connection.hostname,
                    f"{quote(connection.username, safe='')}@{connection.hostname}",
                    f"{quote(connection.username, safe='')}@{connection.hostname}:{connection.port}",
                    f"{connection.hostname}:{connection.port}"):
                continue
            if target in connection._list_cache:
                return True
            parent = parent_path(target)
            cached = connection._list_cache.get(parent)
            if cached is not None:
                for entry in cached[1]:
                    if entry.name == posixpath.basename(target):
                        return entry.is_dir
        return None

    def _expire(self):
        """RemoteConnectionCache._timer_callback."""
        now = time.time()
        for key, connection in list(self._connections.items()):
            if now - connection.last_used > self.expiry:
                connection.close()
                del self._connections[key]

    def clear_cache(self):
        for connection in self._connections.values():
            connection.close()
        self._connections.clear()

    # Files -----------------------------------------------------------

    def read_bytes(self, uri):
        connection, path, _ = self.connection_for_uri(uri)
        return connection.read(path)

    def write_bytes(self, uri, data):
        connection, path, _ = self.connection_for_uri(uri)
        connection.write(path, data)

    def stat(self, uri):
        connection, path, _ = self.connection_for_uri(uri)
        return connection.stat(path)

    def rename(self, uri, new_name):
        """MoreKomodoCommon.renameFile for a remote file: the new URI."""
        connection, path, location = self.connection_for_uri(uri)
        new_path = join(parent_path(path) or "/", new_name)
        connection.rename(path, new_path)
        return location.uri_for(new_path)

    def remove(self, uri):
        connection, path, _ = self.connection_for_uri(uri)
        connection.remove(path)


_service = None


def service():
    """The application's RemoteService; its timeout and expiry come from
    the prefs each time."""
    global _service
    if _service is None:
        _service = RemoteService()
    try:
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
        _service.timeout = int(prefs.get("remotefiles_defaultConnectionTimeout") or DEFAULT_TIMEOUT)
        _service.expiry = int(prefs.get("remotefiles_inactiveConnectionExpirySeconds")
                              or DEFAULT_EXPIRY)
    except (ImportError, TypeError, ValueError):
        pass
    return _service


def read_text(uri):
    return service().read_bytes(uri).decode("utf-8", errors="replace")


def write_text(uri, text):
    service().write_bytes(uri, text.encode("utf-8"))


def display_dir(uri):
    """morekomodo onCopyDirectoryPath for a remote file:
    scheme://server + the directory."""
    location = parse_uri(uri)
    if location is None:
        return os.path.dirname(uri)
    return location.base_uri() + (posixpath.dirname(location.path) or "/")

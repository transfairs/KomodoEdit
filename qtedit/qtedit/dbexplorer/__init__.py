"""Komodo IDE's Database Explorer (modules/dbexplorer): database
connections in a left pane ("Databases") with their databases, tables,
indexes, triggers and columns, a window per table with its rows (sorted,
added, edited, copied and deleted), free SQL queries and the schema, and
windows showing an index's or a trigger's SQL.

The connections are kept like Komodo's in the "ko-dbexplorer" pref
(currentDatabaseConnections, keyed by dbexplorer:// URIs); passwords go
into the system keyring (server_passwords), as Komodo's went into its
login manager.

Opening a .db, .sqlite or .sqlite3 file that is an SQLite database adds
it to the pane (ko.open.loadSqliteDatabase).
"""

import os

from qtedit.dbexplorer import backends

MAIN_PREF = "ko-dbexplorer"
CONNECTIONS_KEY = "currentDatabaseConnections"
LAST_TYPE_KEY = "addConnection-last-dbtype"
OPEN_NODES_KEY = "openNodes"
SELECTED_KEY = "selectedNode"
WINDOWS_KEY = "window_ids"
CONFIRM_DELETIONS_PREF = "dbexplorer_confirm_deletions"
URI_PREFIX = "dbexplorer://"
SQLITE_EXTENSIONS = ("db", "sqlite", "sqlite3")
MAX_WINDOW_PREFS = 20  # _sweepOldPrefs keeps the most recent table windows' settings

WIDGET_ID = "dbexplorer_viewbox"
LABEL = "Databases"
SHORT_LABEL = "DB"
PASSWORD_PREFIX = "dbexplorer:"
COMMAND_REFRESH = "cmd_dbexplorer_refreshConnection"
DESCRIPTIONS = {COMMAND_REFRESH: "Database Explorer: Refresh the Selected Connection"}
_registered = False


def ensure_registered():
    """The commands' descriptions (Key Bindings preferences)."""
    global _registered
    if _registered:
        return
    _registered = True
    from qtedit import keybindings
    for command, description in DESCRIPTIONS.items():
        keybindings.register_description(command, description)


def main_prefs(prefs):
    value = prefs.get(MAIN_PREF, None)
    return dict(value) if isinstance(value, dict) else {}


def _set_main(prefs, data):
    prefs.set(MAIN_PREF, data)


class ConnectionInfo:
    """One saved connection (the pref object addConnection.js writes)."""

    FIELDS = ("db_type", "dbPath", "hostname", "port", "username", "socket", "hasPassword", "showPassword")

    def __init__(self, db_type="SQLite3", dbPath="", hostname="", port="", username="", socket="",
                 hasPassword=False, showPassword=False, password=""):
        self.db_type = db_type
        self.dbPath = dbPath
        self.hostname = hostname
        self.port = str(port or "")
        self.username = username
        self.socket = socket
        self.hasPassword = bool(hasPassword)
        self.showPassword = bool(showPassword)
        self.password = password

    @property
    def driver(self):
        return backends.driver(self.db_type)

    @property
    def file_based(self):
        driver = self.driver
        return driver.file_based if driver is not None else bool(self.dbPath)

    @property
    def uri(self):
        """_connectionURIFromPrefObj."""
        uri = URI_PREFIX + self.db_type
        if self.file_based:
            return f"{uri}/{self.dbPath}"
        uri += f"/{self.hostname}"
        if self.port:
            uri += f":{self.port}"
        return f"{uri}/{self.username}"

    @property
    def display_name(self):
        if self.file_based:
            return f"{self.db_type}:{self.dbPath}"
        host = self.hostname or "localhost"
        if self.port:
            host += f":{self.port}"
        user = f"{self.username}@" if self.username else ""
        return f"{self.db_type}:{user}{host}"

    def to_pref(self):
        data = {"db_type": self.db_type}
        if self.file_based:
            data["dbPath"] = self.dbPath
        else:
            data.update(hostname=self.hostname, port=self.port, username=self.username, socket=self.socket,
                        hasPassword=self.hasPassword, showPassword=self.showPassword)
        return data

    @classmethod
    def from_pref(cls, data):
        data = data if isinstance(data, dict) else {}
        return cls(**{k: data[k] for k in cls.FIELDS if k in data})

    def params(self):
        """What backends.Database takes."""
        params = {k: getattr(self, k) for k in ("dbPath", "hostname", "port", "username", "socket")}
        if self.hasPassword:
            params["password"] = self.password if self.password else load_password(self)
        return params

    def database(self):
        driver = self.driver
        if driver is None:
            raise backends.DBXception(f"Unknown database type {self.db_type}")
        if not driver.is_enabled():
            raise backends.DBXception(
                f"The database adapter {driver.display_name} currently isn't available: {driver.disabled_reason}")
        return driver.database(self.params())


# Passwords ----------------------------------------------------------------------


def _password_key(info):
    return PASSWORD_PREFIX + info.uri


def load_password(info):
    from qtedit import server_passwords
    try:
        return server_passwords.get(_password_key(info)) or ""
    except Exception:  # keyring trouble: no password
        return ""


def store_password(info, password):
    from qtedit import server_passwords
    key = _password_key(info)
    try:
        if password:
            server_passwords.set(key, password)
        else:
            server_passwords.delete(key)
    except Exception:
        pass


# The saved connections --------------------------------------------------------


def connections(prefs):
    """[(uri, ConnectionInfo)] in the order they were added."""
    saved = main_prefs(prefs).get(CONNECTIONS_KEY)
    if not isinstance(saved, dict):
        return []
    return [(uri, ConnectionInfo.from_pref(data)) for uri, data in saved.items()]


def connection(prefs, uri):
    return dict(connections(prefs)).get(uri)


def save_connection(prefs, info, old_uri=None, password=None):
    """Adds or (old_uri) replaces a connection; returns its URI."""
    data = main_prefs(prefs)
    saved = dict(data.get(CONNECTIONS_KEY) or {})
    if old_uri and old_uri != info.uri:
        old = ConnectionInfo.from_pref(saved.get(old_uri))
        saved = {(info.uri if k == old_uri else k): v for k, v in saved.items()}
        if old.hasPassword:
            store_password(old, "")
    saved[info.uri] = info.to_pref()
    data[CONNECTIONS_KEY] = saved
    data[LAST_TYPE_KEY] = info.db_type
    _set_main(prefs, data)
    if not info.file_based:
        store_password(info, password if info.hasPassword and password else "")
    return info.uri


def remove_connection(prefs, uri):
    data = main_prefs(prefs)
    saved = dict(data.get(CONNECTIONS_KEY) or {})
    removed = saved.pop(uri, None)
    data[CONNECTIONS_KEY] = saved
    data[OPEN_NODES_KEY] = [u for u in data.get(OPEN_NODES_KEY) or [] if not u.startswith(uri)]
    _set_main(prefs, data)
    if removed is not None:
        info = ConnectionInfo.from_pref(removed)
        if info.hasPassword:
            store_password(info, "")
    return removed is not None


def last_db_type(prefs):
    return main_prefs(prefs).get(LAST_TYPE_KEY) or "SQLite3"


def open_nodes(prefs):
    return set(main_prefs(prefs).get(OPEN_NODES_KEY) or [])


def save_tree_state(prefs, opened, selected):
    data = main_prefs(prefs)
    data[OPEN_NODES_KEY] = sorted(opened)
    data[SELECTED_KEY] = selected or ""
    _set_main(prefs, data)


def selected_node(prefs):
    return main_prefs(prefs).get(SELECTED_KEY) or ""


def window_prefs(prefs, window_id):
    """A table window's settings (allow-row-deletion, hidden-columns,
    column-converters)."""
    windows = main_prefs(prefs).get(WINDOWS_KEY)
    value = windows.get(window_id) if isinstance(windows, dict) else None
    return dict(value) if isinstance(value, dict) else {}


def save_window_prefs(prefs, window_id, values):
    import time
    data = main_prefs(prefs)
    windows = dict(data.get(WINDOWS_KEY) or {})
    values = dict(values, timestamp=int(time.time() * 1000))
    windows[window_id] = values
    if len(windows) > MAX_WINDOW_PREFS:
        oldest = sorted(windows, key=lambda k: (windows[k] or {}).get("timestamp", 0))
        for key in oldest[:len(windows) - MAX_WINDOW_PREFS]:
            del windows[key]
    data[WINDOWS_KEY] = windows
    _set_main(prefs, data)


def sqlite_connection_for(path):
    """addSqliteDatabaseFromURI: the ConnectionInfo of an SQLite file, or
    None when it isn't one."""
    if os.path.splitext(path)[1].lstrip(".").lower() not in SQLITE_EXTENSIONS:
        return None
    version = backends.is_sqlite_file(path)
    if version is None:
        return None
    # SQLite format 3 is the SQLite3 type; the old 2 format can't be read.
    return ConnectionInfo(db_type="SQLite" + version, dbPath=os.path.abspath(path))


# Value converters (the table window's column menus) --------------------------


def _js_date(milliseconds):
    import datetime
    try:
        moment = datetime.datetime.fromtimestamp(milliseconds / 1000).astimezone()
    except (OverflowError, OSError, ValueError):
        return None
    return moment.strftime("%a %b %d %Y %H:%M:%S GMT%z")


class Converter:
    label = ""
    supported_type = "integer"  # or "float"

    def convert(self, text):
        return text


class AbsoluteDate(Converter):
    """absoluteJSDateConverter: milliseconds since 1970."""
    name = "absolute"
    label = "as absolute JS date"

    def convert(self, text):
        try:
            return _js_date(int(text)) or text
        except (TypeError, ValueError):
            return text


class AbsoluteDateSeconds(Converter):
    """kiloAbsoluteJSDateConverter, as its name means: seconds since 1970
    (Komodo divided by 1000 instead, reading microseconds)."""
    name = "absolute-seconds"
    label = "as absolute date in seconds"

    def convert(self, text):
        try:
            return _js_date(int(text) * 1000) or text
        except (TypeError, ValueError):
            return text


class RelativeDate(Converter):
    """relativeJSDateConverter: milliseconds from now."""
    name = "relative"
    label = "as relative JS date"

    def convert(self, text):
        import time
        try:
            return _js_date(time.time() * 1000 + int(text)) or text
        except (TypeError, ValueError):
            return text


class SqliteTimestamp(Converter):
    """sqliteTimestampPyConverter: a Julian day number through SQLite's
    date functions."""
    supported_type = "float"

    def __init__(self, function):
        self.function = function
        self.name = f"sqlite-{function}"
        self.label = f"as SQLite {function}"

    def convert(self, text):
        import sqlite3
        try:
            conn = sqlite3.connect(":memory:")
            try:
                value = conn.execute(f"SELECT {self.function}(?)", (float(text),)).fetchone()[0]
            finally:
                conn.close()
        except (sqlite3.Error, TypeError, ValueError):
            return text
        return value if value is not None else text


CONVERTERS = [AbsoluteDate(), AbsoluteDateSeconds(), RelativeDate(), SqliteTimestamp("datetime"),
              SqliteTimestamp("date"), SqliteTimestamp("time")]


def converter(name):
    return next((c for c in CONVERTERS if c.name == name), None)

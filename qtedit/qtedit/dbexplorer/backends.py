"""The Database Explorer's database adaptors (dbx_sqlite3.py,
dbx_oracledb.py and the MySQL and PostgreSQL add-ons' modules): one
Database class per kind of database over its Python DB-API driver.

SQLite3 always works (Python's sqlite3). MySQL needs PyMySQL or
mysqlclient, PostgreSQL psycopg (3) or psycopg2, Oracle python-oracledb
or cx_Oracle; without one the database type shows why it can't be used.

Komodo bugs not copied:
- table and column names went into SQL unquoted (or in single quotes,
  a string in most databases): names with spaces, quotes or keywords
  failed, and a name could inject SQL; identifiers are quoted;
- the BLOB affinity test looked at the wrong variable, so BLOB columns
  showed as reprs of bytes;
- values in the add and edit SQL were quoted by hand (a quote in a value
  broke the statement); they go as query parameters;
- integer columns holding text crashed the display.
"""

import contextlib
import datetime
import importlib
import sqlite3

SCHEMA_COLUMNS = ["id", "name", "type", "nullable?", "default value", "primary key?"]
ROW_LIMIT = 100000  # query results kept


class DBXception(Exception):
    pass


class ColumnInfo:
    def __init__(self, position, name, type_name, nullable, default_value, is_primary_key):
        self.position = position
        self.name = name
        self.type = type_name or ""
        self.nullable = bool(nullable)
        self.default_value = default_value
        self.has_default_value = default_value is not None
        self.is_primary_key = bool(is_primary_key)

    def schema_row(self):
        """The Schema tab's cells (getSchemaColumnNames order)."""
        return [str(self.position), self.name, self.type, "1" if self.nullable else "0",
                "" if self.default_value is None else str(self.default_value),
                "1" if self.is_primary_key else "0"]

    def __repr__(self):
        return f"<ColumnInfo {self.position} {self.name!r} {self.type!r}>"


def type_is_integer(type_name):
    name = (type_name or "").lower()
    return "int" in name or name in ("long", "serial", "bigserial", "smallserial") or name == "number(38)"


def type_is_real(type_name):
    name = (type_name or "").lower()
    return any(part in name for part in ("real", "floa", "doub", "numeric", "decimal")) or name == "number"


def type_is_blob(type_name):
    name = (type_name or "").lower()
    return any(part in name for part in ("blob", "bytea", "binary", "raw"))


def type_is_string(type_name):
    name = (type_name or "").lower()
    return any(part in name for part in ("char", "text", "clob", "string")) or name == ""


def display_value(value, type_name=""):
    """A cell's text."""
    if value is None:
        return ""
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"<BLOB: {len(bytes(value))} chars>"
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, (datetime.date, datetime.time, datetime.datetime)):
        return value.isoformat(" ") if isinstance(value, datetime.datetime) else value.isoformat()
    return str(value)


class Driver:
    """koIDBXPreference: a kind of database."""

    name = ""
    display_name = ""
    file_based = False
    default_port = ""
    modules = ()  # DB-API module names to try, in order

    def __init__(self):
        self._module = None
        self._reason = None

    def module(self):
        if self._module is None and self._reason is None:
            errors = []
            for name in self.modules:
                try:
                    self._module = importlib.import_module(name)
                    break
                except ImportError as exc:
                    errors.append(f"{name}: {exc}")
            if self._module is None:
                self._reason = "no Python driver installed (" + ", ".join(self.modules) + ")"
        return self._module

    def is_enabled(self):
        return self.module() is not None

    @property
    def disabled_reason(self):
        self.module()
        return self._reason or ""

    def database(self, params):
        raise NotImplementedError


class Database:
    """CommonDatabase: queries over one connection per operation."""

    placeholder = "?"
    has_databases = False  # a level of databases (schemas) under the connection
    quote_char = '"'

    def __init__(self, driver, params):
        self.driver = driver
        self.params = dict(params)
        self._columns = {}

    # Connections ---------------------------------------------------------------

    def _connect(self, database=None):
        raise NotImplementedError

    @contextlib.contextmanager
    def cursor(self, database=None, commit=False):
        conn = self._connect(database)
        try:
            cu = conn.cursor()
            try:
                yield cu
                if commit:
                    conn.commit()
            finally:
                cu.close()
        finally:
            conn.close()

    def test(self):
        """Raises when the database can't be reached."""
        with self.cursor() as cu:
            cu.execute(self.ping_sql)
            cu.fetchall()

    ping_sql = "SELECT 1"

    def quote(self, name):
        q = self.quote_char
        return q + str(name).replace(q, q + q) + q

    def qualified(self, table, database=None):
        return self.quote(table)

    def marks(self, count):
        return ", ".join([self.placeholder] * count)

    def condition(self, names):
        return " AND ".join(f"{self.quote(n)} = {self.placeholder}" for n in names)

    # Structure -----------------------------------------------------------------

    def list_databases(self):
        return []

    def list_tables(self, database=None):
        raise NotImplementedError

    def list_indexes(self, database=None):
        return []

    def list_triggers(self, database=None):
        return []

    def columns(self, table, database=None, refresh=False):
        key = (database, table)
        if refresh or key not in self._columns:
            self._columns[key] = self._column_info(table, database)
        return self._columns[key]

    def _column_info(self, table, database=None):
        raise NotImplementedError

    def index_info(self, name, database=None):
        """(table name, SQL) of an index."""
        return "", ""

    def trigger_info(self, name, database=None):
        return "", ""

    # Rows ------------------------------------------------------------------------

    def row_count(self, table, database=None):
        with self.cursor(database) as cu:
            cu.execute(f"SELECT COUNT(*) FROM {self.qualified(table, database)}")
            return cu.fetchone()[0]

    def _limit(self, sql, limit, offset):
        return f"{sql} LIMIT {int(limit)} OFFSET {int(offset)}"

    def rows(self, table, offset, limit, sort_column=None, sort_direction=0, database=None):
        """Raw values of rows offset .. offset+limit, sorted (1 ascending,
        -1 descending) by a column."""
        sql = f"SELECT * FROM {self.qualified(table, database)}"
        if sort_direction and sort_column:
            sql += f" ORDER BY {self.quote(sort_column)} {'DESC' if sort_direction < 0 else 'ASC'}"
        sql = self._limit(sql, limit, offset)
        with self.cursor(database) as cu:
            cu.execute(sql)
            return [list(row) for row in cu.fetchall()]

    def key_columns(self, table, database=None):
        """The primary key's columns: rows of a table without one can't be
        changed or deleted (editRowNoKeysFound)."""
        return [c.name for c in self.columns(table, database) if c.is_primary_key]

    def raw_row(self, table, key_names, key_values, database=None):
        sql = f"SELECT * FROM {self.qualified(table, database)} WHERE {self.condition(key_names)}"
        with self.cursor(database) as cu:
            cu.execute(sql, list(key_values))
            row = cu.fetchone()
        return list(row) if row is not None else None

    def insert_row(self, table, names, values, database=None):
        sql = (f"INSERT INTO {self.qualified(table, database)} ({', '.join(self.quote(n) for n in names)}) "
               f"VALUES ({self.marks(len(names))})")
        with self.cursor(database, commit=True) as cu:
            cu.execute(sql, list(values))
            return cu.rowcount

    def update_row(self, table, names, values, key_names, key_values, database=None):
        sets = ", ".join(f"{self.quote(n)} = {self.placeholder}" for n in names)
        sql = f"UPDATE {self.qualified(table, database)} SET {sets} WHERE {self.condition(key_names)}"
        with self.cursor(database, commit=True) as cu:
            cu.execute(sql, list(values) + list(key_values))
            return cu.rowcount

    def delete_row(self, table, key_names, key_values, database=None):
        sql = f"DELETE FROM {self.qualified(table, database)} WHERE {self.condition(key_names)}"
        with self.cursor(database, commit=True) as cu:
            cu.execute(sql, list(key_values))
            return cu.rowcount

    def statement_text(self, kind, table, names, values, key_names=(), key_values=(), database=None):
        """The SQL shown for confirmation, values written in."""
        def literal(value):
            if value is None:
                return "NULL"
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return str(value)
            return "'" + str(value).replace("'", "''") + "'"
        target = self.qualified(table, database)
        where = " AND ".join(f"{self.quote(n)} = {literal(v)}" for n, v in zip(key_names, key_values))
        if kind == "insert":
            return (f"INSERT INTO {target} ({', '.join(self.quote(n) for n in names)}) "
                    f"VALUES ({', '.join(literal(v) for v in values)})")
        if kind == "update":
            sets = ", ".join(f"{self.quote(n)} = {literal(v)}" for n, v in zip(names, values))
            return f"UPDATE {target} SET {sets} WHERE {where}"
        return f"DELETE FROM {target} WHERE {where}"

    # Queries ---------------------------------------------------------------------

    def run_query(self, sql, database=None):
        """(column names, rows) of a statement with results, else (None,
        number of rows changed)."""
        with self.cursor(database, commit=True) as cu:
            cu.execute(sql)
            if cu.description is None:
                return None, cu.rowcount
            names = [d[0] for d in cu.description]
            rows = cu.fetchmany(ROW_LIMIT) if hasattr(cu, "fetchmany") else cu.fetchall()
            return names, [list(r) for r in rows]


# SQLite ----------------------------------------------------------------------


class SQLiteDatabase(Database):
    placeholder = "?"

    def _connect(self, database=None):
        return sqlite3.connect(self.params["dbPath"])

    def _names(self, kind):
        with self.cursor() as cu:
            cu.execute("SELECT name FROM sqlite_master WHERE type = ? AND name NOT LIKE 'sqlite_%' "
                       "ORDER BY name COLLATE NOCASE", (kind,))
            return [row[0] for row in cu.fetchall()]

    def list_tables(self, database=None):
        return self._names("table") + self._names("view")

    def list_indexes(self, database=None):
        return self._names("index")

    def list_triggers(self, database=None):
        return self._names("trigger")

    def _column_info(self, table, database=None):
        with self.cursor() as cu:
            cu.execute(f"PRAGMA table_info({self.quote(table)})")
            # (cid, name, type, notnull, dflt_value, pk); pk counts key columns from 1.
            return [ColumnInfo(cid, name, type_name, not notnull, default, pk)
                    for cid, name, type_name, notnull, default, pk in cu.fetchall()]

    def _sql_of(self, kind, name):
        with self.cursor() as cu:
            cu.execute("SELECT tbl_name, sql FROM sqlite_master WHERE type = ? AND name = ?", (kind, name))
            row = cu.fetchone()
        return (row[0], row[1] or "") if row else ("", "")

    def index_info(self, name, database=None):
        return self._sql_of("index", name)

    def trigger_info(self, name, database=None):
        return self._sql_of("trigger", name)


class SQLiteDriver(Driver):
    name = "sqlite3"
    display_name = "SQLite3"
    file_based = True
    modules = ("sqlite3",)

    def database(self, params):
        return SQLiteDatabase(self, params)


# MySQL -----------------------------------------------------------------------


class MySQLDatabase(Database):
    placeholder = "%s"
    has_databases = True
    quote_char = "`"
    SYSTEM = ("information_schema", "performance_schema", "mysql", "sys")

    def _connect(self, database=None):
        module = self.driver.module()
        p = self.params
        kwargs = {"host": p.get("hostname") or "localhost", "user": p.get("username") or ""}
        if p.get("password"):
            kwargs["password" if module.__name__ == "pymysql" else "passwd"] = p["password"]
        if p.get("port"):
            kwargs["port"] = int(p["port"])
        if p.get("socket"):
            kwargs["unix_socket"] = p["socket"]
        if database:
            kwargs["database" if module.__name__ == "pymysql" else "db"] = database
        kwargs["charset"] = "utf8mb4"
        return module.connect(**kwargs)

    def qualified(self, table, database=None):
        return f"{self.quote(database)}.{self.quote(table)}" if database else self.quote(table)

    def list_databases(self):
        with self.cursor() as cu:
            cu.execute("SHOW DATABASES")
            return sorted((r[0] for r in cu.fetchall()), key=str.lower)

    def list_tables(self, database=None):
        with self.cursor() as cu:
            cu.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = %s "
                       "ORDER BY table_name", (database,))
            return [r[0] for r in cu.fetchall()]

    def list_indexes(self, database=None):
        with self.cursor() as cu:
            cu.execute("SELECT DISTINCT index_name FROM information_schema.statistics "
                       "WHERE table_schema = %s AND index_name <> 'PRIMARY' ORDER BY index_name", (database,))
            return [r[0] for r in cu.fetchall()]

    def list_triggers(self, database=None):
        with self.cursor() as cu:
            cu.execute("SELECT trigger_name FROM information_schema.triggers WHERE trigger_schema = %s "
                       "ORDER BY trigger_name", (database,))
            return [r[0] for r in cu.fetchall()]

    def _column_info(self, table, database=None):
        with self.cursor() as cu:
            cu.execute("SELECT ordinal_position, column_name, column_type, is_nullable, column_default, "
                       "column_key FROM information_schema.columns WHERE table_schema = %s AND table_name = %s "
                       "ORDER BY ordinal_position", (database, table))
            return [ColumnInfo(pos - 1, name, ctype, nullable == "YES", default, key == "PRI")
                    for pos, name, ctype, nullable, default, key in cu.fetchall()]

    def index_info(self, name, database=None):
        with self.cursor() as cu:
            cu.execute("SELECT table_name, non_unique, column_name FROM information_schema.statistics "
                       "WHERE table_schema = %s AND index_name = %s ORDER BY seq_in_index", (database, name))
            rows = cu.fetchall()
        if not rows:
            return "", ""
        table, non_unique = rows[0][0], rows[0][1]
        columns = ", ".join(self.quote(r[2]) for r in rows)
        unique = "" if int(non_unique) else "UNIQUE "
        return table, f"CREATE {unique}INDEX {self.quote(name)} ON {self.quote(table)} ({columns})"

    def trigger_info(self, name, database=None):
        with self.cursor() as cu:
            cu.execute("SELECT event_object_table, action_timing, event_manipulation, action_statement "
                       "FROM information_schema.triggers WHERE trigger_schema = %s AND trigger_name = %s",
                       (database, name))
            row = cu.fetchone()
        if not row:
            return "", ""
        table, timing, event, statement = row
        return table, (f"CREATE TRIGGER {self.quote(name)} {timing} {event} ON {self.quote(table)} "
                       f"FOR EACH ROW {statement}")


class MySQLDriver(Driver):
    name = "mysql"
    display_name = "MySQL"
    default_port = "3306"
    modules = ("pymysql", "MySQLdb")

    def database(self, params):
        return MySQLDatabase(self, params)


# PostgreSQL ------------------------------------------------------------------


class PostgreSQLDatabase(Database):
    placeholder = "%s"
    has_databases = True

    def _connect(self, database=None):
        module = self.driver.module()
        p = self.params
        kwargs = {"host": p.get("socket") or p.get("hostname") or "localhost", "user": p.get("username") or "",
                  "dbname": database or p.get("database") or "postgres"}
        if p.get("password"):
            kwargs["password"] = p["password"]
        if p.get("port"):
            kwargs["port"] = int(p["port"])
        return module.connect(**kwargs)

    @staticmethod
    def _split(table):
        schema, dot, name = table.partition(".")
        return (schema, name) if dot else ("public", table)

    def qualified(self, table, database=None):
        schema, name = self._split(table)
        return f"{self.quote(schema)}.{self.quote(name)}"

    def list_databases(self):
        with self.cursor() as cu:
            cu.execute("SELECT datname FROM pg_database WHERE NOT datistemplate AND datallowconn ORDER BY datname")
            return [r[0] for r in cu.fetchall()]

    def _table_name(self, schema, name):
        return name if schema == "public" else f"{schema}.{name}"

    def list_tables(self, database=None):
        with self.cursor(database) as cu:
            cu.execute("SELECT table_schema, table_name FROM information_schema.tables "
                       "WHERE table_schema NOT IN ('pg_catalog', 'information_schema') "
                       "ORDER BY table_schema <> 'public', table_schema, table_name")
            return [self._table_name(s, n) for s, n in cu.fetchall()]

    def list_indexes(self, database=None):
        with self.cursor(database) as cu:
            cu.execute("SELECT schemaname, indexname FROM pg_indexes "
                       "WHERE schemaname NOT IN ('pg_catalog', 'information_schema') ORDER BY 1, 2")
            return [self._table_name(s, n) for s, n in cu.fetchall()]

    def list_triggers(self, database=None):
        with self.cursor(database) as cu:
            cu.execute("SELECT DISTINCT trigger_schema, trigger_name FROM information_schema.triggers ORDER BY 1, 2")
            return [self._table_name(s, n) for s, n in cu.fetchall()]

    def _column_info(self, table, database=None):
        schema, name = self._split(table)
        with self.cursor(database) as cu:
            cu.execute("SELECT c.ordinal_position, c.column_name, c.data_type, c.is_nullable, c.column_default, "
                       "EXISTS (SELECT 1 FROM information_schema.table_constraints t "
                       "JOIN information_schema.key_column_usage k ON t.constraint_name = k.constraint_name "
                       "AND t.table_schema = k.table_schema "
                       "WHERE t.constraint_type = 'PRIMARY KEY' AND k.table_schema = c.table_schema "
                       "AND k.table_name = c.table_name AND k.column_name = c.column_name) "
                       "FROM information_schema.columns c WHERE c.table_schema = %s AND c.table_name = %s "
                       "ORDER BY c.ordinal_position", (schema, name))
            return [ColumnInfo(pos - 1, cname, ctype, nullable == "YES", default, pk)
                    for pos, cname, ctype, nullable, default, pk in cu.fetchall()]

    def index_info(self, name, database=None):
        schema, index = self._split(name)
        with self.cursor(database) as cu:
            cu.execute("SELECT tablename, indexdef FROM pg_indexes WHERE schemaname = %s AND indexname = %s",
                       (schema, index))
            row = cu.fetchone()
        return (row[0], row[1]) if row else ("", "")

    def trigger_info(self, name, database=None):
        schema, trigger = self._split(name)
        with self.cursor(database) as cu:
            cu.execute("SELECT c.relname, pg_get_triggerdef(t.oid) FROM pg_trigger t "
                       "JOIN pg_class c ON c.oid = t.tgrelid JOIN pg_namespace n ON n.oid = c.relnamespace "
                       "WHERE n.nspname = %s AND t.tgname = %s", (schema, trigger))
            row = cu.fetchone()
        return (row[0], row[1]) if row else ("", "")


class PostgreSQLDriver(Driver):
    name = "postgresql"
    display_name = "PostgreSQL"
    default_port = "5432"
    modules = ("psycopg", "psycopg2")

    def database(self, params):
        return PostgreSQLDatabase(self, params)


# Oracle ----------------------------------------------------------------------


class OracleDatabase(Database):
    placeholder = ":1"
    has_databases = True
    ping_sql = "SELECT 1 FROM DUAL"

    def marks(self, count):
        return ", ".join(f":{i + 1}" for i in range(count))

    def _numbered(self, names, start=1, separator=" AND "):
        return separator.join(f"{self.quote(n)} = :{start + i}" for i, n in enumerate(names))

    def condition(self, names):
        return self._numbered(names)

    def _connect(self, database=None):
        module = self.driver.module()
        p = self.params
        host = p.get("hostname") or "localhost"
        port = p.get("port") or "1521"
        service = p.get("socket") or p.get("database") or "XE"  # the service name
        dsn = f"{host}:{port}/{service}"
        return module.connect(user=p.get("username") or "", password=p.get("password") or "", dsn=dsn)

    def qualified(self, table, database=None):
        return f"{self.quote(database)}.{self.quote(table)}" if database else self.quote(table)

    def list_databases(self):
        return [(self.params.get("username") or "").upper()]

    def list_tables(self, database=None):
        with self.cursor() as cu:
            cu.execute("SELECT table_name FROM all_tables WHERE owner = :1 ORDER BY table_name", [database])
            return [r[0] for r in cu.fetchall()]

    def list_indexes(self, database=None):
        with self.cursor() as cu:
            cu.execute("SELECT index_name FROM all_indexes WHERE owner = :1 ORDER BY index_name", [database])
            return [r[0] for r in cu.fetchall()]

    def list_triggers(self, database=None):
        with self.cursor() as cu:
            cu.execute("SELECT trigger_name FROM all_triggers WHERE owner = :1 ORDER BY trigger_name", [database])
            return [r[0] for r in cu.fetchall()]

    def _column_info(self, table, database=None):
        with self.cursor() as cu:
            cu.execute("SELECT c.column_id, c.column_name, c.data_type, c.nullable, c.data_default, "
                       "(SELECT COUNT(*) FROM all_constraints k JOIN all_cons_columns kc "
                       "ON k.constraint_name = kc.constraint_name AND k.owner = kc.owner "
                       "WHERE k.constraint_type = 'P' AND k.owner = c.owner AND k.table_name = c.table_name "
                       "AND kc.column_name = c.column_name) "
                       "FROM all_tab_columns c WHERE c.owner = :1 AND c.table_name = :2 ORDER BY c.column_id",
                       [database, table])
            return [ColumnInfo(pos - 1, name, ctype, nullable == "Y",
                               default.strip() if isinstance(default, str) else default, pk)
                    for pos, name, ctype, nullable, default, pk in cu.fetchall()]

    def _limit(self, sql, limit, offset):
        return f"{sql} OFFSET {int(offset)} ROWS FETCH NEXT {int(limit)} ROWS ONLY"

    def update_row(self, table, names, values, key_names, key_values, database=None):
        sets = self._numbered(names, 1, ", ")
        sql = (f"UPDATE {self.qualified(table, database)} SET {sets} "
               f"WHERE {self._numbered(key_names, len(names) + 1)}")
        with self.cursor(database, commit=True) as cu:
            cu.execute(sql, list(values) + list(key_values))
            return cu.rowcount

    def _ddl(self, kind, name, database):
        with self.cursor() as cu:
            table_column = "table_name"
            cu.execute(f"SELECT {table_column} FROM all_{kind}s WHERE owner = :1 AND {kind}_name = :2",
                       [database, name])
            row = cu.fetchone()
            if not row:
                return "", ""
            try:
                cu.execute("SELECT DBMS_METADATA.GET_DDL(:1, :2, :3) FROM DUAL", [kind.upper(), name, database])
                ddl = cu.fetchone()[0]
                ddl = ddl.read() if hasattr(ddl, "read") else ddl
            except Exception as exc:  # no rights for DBMS_METADATA
                ddl = f"-- {exc}"
        return row[0], ddl or ""

    def index_info(self, name, database=None):
        return self._ddl("index", name, database)

    def trigger_info(self, name, database=None):
        return self._ddl("trigger", name, database)


class OracleDriver(Driver):
    name = "oracle"
    display_name = "Oracle"
    default_port = "1521"
    modules = ("oracledb", "cx_Oracle")

    def database(self, params):
        return OracleDatabase(self, params)


DRIVERS = {d.display_name: d for d in (SQLiteDriver(), MySQLDriver(), OracleDriver(), PostgreSQLDriver())}


def driver(display_name):
    return DRIVERS.get(display_name)


def sorted_drivers():
    """addConnection.js's list: by display name, case-insensitive."""
    return sorted(DRIVERS.values(), key=lambda d: d.display_name.lower())


def is_sqlite_file(path):
    """open.p.js loadSqliteDatabase / addSqliteDatabaseFromURI: the
    "SQLite format N" header; N or None."""
    try:
        with open(path, "rb") as f:
            head = f.read(30)
    except OSError:
        return None
    head = head.split(b"\x00", 1)[0]
    if head.startswith(b"SQLite format "):
        number = head[len(b"SQLite format "):].strip()
        return number.decode("ascii", "replace") if number.isdigit() else None
    return None

"""Komodo IDE's Database Explorer: connections, the Databases pane, the
table windows and the backends (SQLite for real, the server databases
on fake DB-API modules)."""

import os
import shutil
import sqlite3
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from qtedit import dbexplorer as dbx  # noqa: E402
from qtedit.dbexplorer import backends, dialogs as dbx_dialogs, table_window  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])


def make_sqlite(path):
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE people (id INTEGER PRIMARY KEY, name TEXT NOT NULL, born INTEGER, photo BLOB);
        CREATE TABLE notes (body TEXT);
        CREATE INDEX people_name ON people (name);
        CREATE TRIGGER people_trigger AFTER INSERT ON people BEGIN SELECT 1; END;
        CREATE VIEW grown AS SELECT * FROM people WHERE born < 2000;
        INSERT INTO people (name, born, photo) VALUES ('Ada', 1815, x'0102'), ('Grace', 1906, NULL),
            ('Linus', 1969, NULL);
        INSERT INTO notes VALUES ('one');
    """)
    conn.commit()
    conn.close()


class FakePasswords:
    def __init__(self):
        self.store = {}

    def get(self, key):
        return self.store.get(key)

    def set(self, key, value):
        self.store[key] = value

    def delete(self, key):
        self.store.pop(key, None)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "test.db")
        make_sqlite(self.path)
        self.prefs = PrefSet()
        from qtedit import dialogs, server_passwords
        self.passwords = FakePasswords()
        for name in ("get", "set", "delete"):
            original = getattr(server_passwords, name)
            setattr(server_passwords, name, getattr(self.passwords, name))
            self.addCleanup(setattr, server_passwords, name, original)
        self.alerts, self.questions = [], []
        self.answer = "Yes"
        for name in ("alert", "yes_no", "yes_no_cancel"):
            original = getattr(dialogs, name)
            self.addCleanup(setattr, dialogs, name, original)
        dialogs.alert = lambda prefs, prompt, text=None, title=None, **kw: self.alerts.append((prompt, text, title))

        def ask(prefs, prompt, response="Yes", text=None, title=None, **kw):
            self.questions.append((prompt, text, title))
            return self.answer
        dialogs.yes_no = ask
        dialogs.yes_no_cancel = ask
        self.addCleanup(self._close_windows)

    def _close_windows(self):
        table_window.close_all()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        _app.processEvents()

    def sqlite_info(self):
        return dbx.ConnectionInfo(db_type="SQLite3", dbPath=self.path)


class ConnectionTestCase(Base):
    def test_uri_and_name(self):
        info = self.sqlite_info()
        self.assertEqual(info.uri, f"dbexplorer://SQLite3/{self.path}")
        self.assertEqual(info.display_name, f"SQLite3:{self.path}")
        server = dbx.ConnectionInfo(db_type="MySQL", hostname="db.example", port="3307", username="bob")
        self.assertEqual(server.uri, "dbexplorer://MySQL/db.example:3307/bob")
        self.assertEqual(server.display_name, "MySQL:bob@db.example:3307")
        self.assertEqual(dbx.ConnectionInfo(db_type="PostgreSQL").display_name, "PostgreSQL:localhost")

    def test_save_modify_remove(self):
        info = dbx.ConnectionInfo(db_type="MySQL", hostname="h", username="u", hasPassword=True)
        uri = dbx.save_connection(self.prefs, info, password="secret")
        self.assertEqual(self.passwords.store, {"dbexplorer:" + uri: "secret"})
        self.assertEqual(dbx.last_db_type(self.prefs), "MySQL")
        saved = dbx.connection(self.prefs, uri)
        self.assertEqual((saved.hostname, saved.username, saved.hasPassword), ("h", "u", True))
        self.assertEqual(saved.params()["password"], "secret")
        moved = dbx.ConnectionInfo(db_type="MySQL", hostname="h2", username="u", hasPassword=True)
        new_uri = dbx.save_connection(self.prefs, moved, old_uri=uri, password="other")
        self.assertEqual([u for u, _i in dbx.connections(self.prefs)], [new_uri])
        self.assertEqual(self.passwords.store, {"dbexplorer:" + new_uri: "other"})
        dbx.save_tree_state(self.prefs, {new_uri, new_uri + "/db"}, new_uri)
        self.assertTrue(dbx.remove_connection(self.prefs, new_uri))
        self.assertEqual(dbx.connections(self.prefs), [])
        self.assertEqual(dbx.open_nodes(self.prefs), set())
        self.assertEqual(self.passwords.store, {})

    def test_window_prefs_keep_the_latest(self):
        for i in range(dbx.MAX_WINDOW_PREFS + 3):
            dbx.save_window_prefs(self.prefs, f"w{i}", {"allow-row-deletion": True})
        windows = dbx.main_prefs(self.prefs)[dbx.WINDOWS_KEY]
        self.assertEqual(len(windows), dbx.MAX_WINDOW_PREFS)
        self.assertTrue(dbx.window_prefs(self.prefs, f"w{dbx.MAX_WINDOW_PREFS + 2}")["allow-row-deletion"])

    def test_sqlite_file_detection(self):
        self.assertEqual(dbx.sqlite_connection_for(self.path).uri, self.sqlite_info().uri)
        text = os.path.join(self.dir, "notes.db")
        with open(text, "w") as f:
            f.write("not a database")
        self.assertIsNone(dbx.sqlite_connection_for(text))
        other = os.path.join(self.dir, "data.bin")
        shutil.copy(self.path, other)
        self.assertIsNone(dbx.sqlite_connection_for(other))

    def test_converters(self):
        self.assertEqual(dbx.converter("absolute-seconds").convert("x"), "x")
        self.assertEqual(dbx.converter("sqlite-date").convert("2440587.5"), "1970-01-01")
        seconds = dbx.converter("absolute-seconds").convert("0")
        millis = dbx.converter("absolute").convert("0")
        self.assertEqual(seconds, millis)
        self.assertIn("1970", seconds + " " + dbx.converter("absolute").convert("86400000"))
        self.assertTrue(dbx.converter("relative").convert("90"))

    def test_disabled_driver(self):
        info = dbx.ConnectionInfo(db_type="MySQL", hostname="h")
        driver = info.driver
        if driver.is_enabled():
            self.skipTest("a MySQL driver is installed")
        with self.assertRaises(backends.DBXception) as caught:
            info.database()
        self.assertIn("currently isn't available", str(caught.exception))


class SQLiteBackendTestCase(Base):
    def test_structure(self):
        db = self.sqlite_info().database()
        self.assertEqual(db.list_tables(), ["notes", "people", "grown"])  # tables, then views
        self.assertEqual(db.list_indexes(), ["people_name"])
        self.assertEqual(db.list_triggers(), ["people_trigger"])
        columns = db.columns("people")
        self.assertEqual([c.name for c in columns], ["id", "name", "born", "photo"])
        self.assertEqual(db.key_columns("people"), ["id"])
        self.assertEqual(db.key_columns("notes"), [])
        table, sql = db.index_info("people_name")
        self.assertEqual(table, "people")
        self.assertIn("CREATE INDEX people_name", sql)
        self.assertEqual(db.trigger_info("people_trigger")[0], "people")

    def test_rows(self):
        db = self.sqlite_info().database()
        self.assertEqual(db.row_count("people"), 3)
        self.assertEqual([r[1] for r in db.rows("people", 0, 10, "born", -1)], ["Linus", "Grace", "Ada"])
        self.assertEqual([r[1] for r in db.rows("people", 1, 1)], ["Grace"])
        db.insert_row("people", ["name", "born"], ["Barbara", 1939])
        db.update_row("people", ["born"], [1940], ["id"], [4])
        self.assertEqual(db.raw_row("people", ["id"], [4])[1:3], ["Barbara", 1940])
        self.assertEqual(db.delete_row("people", ["id"], [4]), 1)
        self.assertEqual(db.statement_text("insert", "people", ["name", "born"], ["O'Hara", None]),
                         """INSERT INTO "people" ("name", "born") VALUES ('O''Hara', NULL)""")
        self.assertEqual(backends.display_value(b"\x01\x02", "BLOB"), "<BLOB: 2 chars>")

    def test_query(self):
        db = self.sqlite_info().database()
        names, rows = db.run_query("SELECT name FROM people WHERE born > 1900 ORDER BY name")
        self.assertEqual((names, rows), (["name"], [["Grace"], ["Linus"]]))
        self.assertEqual(db.run_query("UPDATE people SET born = born + 1"), (None, 3))


class FakeCursor:
    def __init__(self, module):
        self.module = module
        self.description = None
        self.rowcount = 0
        self._rows = []

    def execute(self, sql, params=None):
        self.module.executed.append((sql, list(params) if params is not None else None))
        for prefix, rows in self.module.results:
            if sql.startswith(prefix):
                self._rows = list(rows)
                break
        else:
            self._rows = []
        self.rowcount = len(self._rows) or 1

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def close(self):
        pass


class FakeConnection:
    def __init__(self, module):
        self.module = module

    def cursor(self):
        return FakeCursor(self.module)

    def commit(self):
        self.module.commits += 1

    def close(self):
        pass


class FakeModule:
    def __init__(self, name):
        self.__name__ = name
        self.connects, self.executed, self.results = [], [], []
        self.commits = 0

    def connect(self, **kwargs):
        self.connects.append(kwargs)
        return FakeConnection(self)


class ServerBackendTestCase(unittest.TestCase):
    def fake(self, display_name, module_name):
        driver = backends.driver(display_name)
        saved = driver._module, driver._reason
        module = FakeModule(module_name)
        driver._module, driver._reason = module, None
        self.addCleanup(lambda: setattr(driver, "_module", saved[0]) or setattr(driver, "_reason", saved[1]))
        return driver, module

    def test_mysql(self):
        driver, module = self.fake("MySQL", "pymysql")
        db = driver.database({"hostname": "h", "port": "3307", "username": "u", "password": "p"})
        module.results = [("SHOW DATABASES", [("shop",), ("Archive",)]),
                          ("SELECT table_name", [("orders",)]),
                          ("SELECT ordinal_position", [(1, "id", "int(11)", "NO", None, "PRI"),
                                                       (2, "note", "text", "YES", None, "")])]
        self.assertEqual(db.list_databases(), ["Archive", "shop"])
        self.assertEqual(module.connects[0], {"host": "h", "user": "u", "password": "p", "port": 3307,
                                              "charset": "utf8mb4"})
        self.assertEqual(db.list_tables("shop"), ["orders"])
        self.assertEqual(module.executed[-1][1], ["shop"])
        self.assertEqual(db.key_columns("orders", "shop"), ["id"])
        db.rows("orders", 200, 200, "note", 1, "shop")
        self.assertEqual(module.executed[-1][0],
                         "SELECT * FROM `shop`.`orders` ORDER BY `note` ASC LIMIT 200 OFFSET 200")
        self.assertEqual(module.connects[-1]["database"], "shop")
        db.delete_row("orders", ["id"], [7], "shop")
        self.assertEqual(module.executed[-1], ("DELETE FROM `shop`.`orders` WHERE `id` = %s", [7]))
        self.assertEqual(module.commits, 1)

    def test_mysqldb_names(self):
        driver, module = self.fake("MySQL", "MySQLdb")
        db = driver.database({"hostname": "", "username": "u", "password": "p", "socket": "/run/m.sock"})
        db.list_tables("x")
        self.assertEqual(module.connects[0]["passwd"], "p")
        self.assertEqual(module.connects[0]["unix_socket"], "/run/m.sock")

    def test_postgresql(self):
        driver, module = self.fake("PostgreSQL", "psycopg")
        db = driver.database({"hostname": "pg", "username": "u"})
        module.results = [("SELECT COUNT", [(5,)])]
        self.assertTrue(db.has_databases)
        db.row_count("sales.orders", "shop")
        self.assertEqual(module.connects[-1]["dbname"], "shop")
        self.assertIn('"sales"."orders"', module.executed[-1][0])
        db.row_count("orders", "shop")
        self.assertIn('"public"."orders"', module.executed[-1][0])

    def test_oracle(self):
        driver, module = self.fake("Oracle", "oracledb")
        db = driver.database({"hostname": "ora", "username": "scott", "password": "tiger"})
        self.assertEqual(db.list_databases(), ["SCOTT"])
        db.rows("EMP", 0, 50, None, 0, "SCOTT")
        self.assertEqual(module.connects[0], {"user": "scott", "password": "tiger", "dsn": "ora:1521/XE"})
        self.assertEqual(module.executed[-1][0],
                         'SELECT * FROM "SCOTT"."EMP" OFFSET 0 ROWS FETCH NEXT 50 ROWS ONLY')
        db.update_row("EMP", ["SAL", "COMM"], [1, 2], ["EMPNO"], [7], "SCOTT")
        self.assertEqual(module.executed[-1], ('UPDATE "SCOTT"."EMP" SET "SAL" = :1, "COMM" = :2 '
                                               'WHERE "EMPNO" = :3', [1, 2, 7]))
        db.insert_row("EMP", ["A", "B"], [1, 2], "SCOTT")
        self.assertIn("VALUES (:1, :2)", module.executed[-1][0])


class ConnectionDialogTestCase(Base):
    def test_add_sqlite(self):
        dialog = dbx_dialogs.ConnectionDialog(self.prefs)
        self.addCleanup(dialog.deleteLater)
        dialog.dbPath.setText(self.path)
        self.assertTrue(dialog.ok_button.isEnabled())
        self.assertEqual(dialog.ok_button.text(), "Add")
        dialog.accept()
        self.assertEqual(dialog.result_info.uri, self.sqlite_info().uri)
        self.assertEqual(self.questions, [])

    def test_missing_file_asks(self):
        dialog = dbx_dialogs.ConnectionDialog(self.prefs)
        self.addCleanup(dialog.deleteLater)
        dialog.dbPath.setText(os.path.join(self.dir, "new.db"))
        self.answer = "No"
        dialog.accept()
        self.assertIsNone(dialog.result_info)
        self.assertEqual(self.questions[0][0], "The specified database is empty. Create the entry anyway?")

    def test_duplicate(self):
        dbx.save_connection(self.prefs, self.sqlite_info())
        dialog = dbx_dialogs.ConnectionDialog(self.prefs)
        self.addCleanup(dialog.deleteLater)
        dialog.dbPath.setText(self.path)
        dialog.accept()
        self.assertIsNone(dialog.result_info)
        self.assertIn("already", dialog.error_message.text())


class TableWindowTestCase(Base):
    def open(self, table="people"):
        return table_window.open_table(self.sqlite_info(), table, None, self.prefs)

    def rows_dialog(self, texts):
        """RowDialog answers with texts (None: cancel); returns the
        dialogs seen."""
        seen = []
        original = dbx_dialogs.RowDialog.exec

        def run(dialog):
            seen.append(dialog)
            if texts is None:
                return QDialog.DialogCode.Rejected
            for field, text in zip(dialog.fields, texts):
                if text is not None:
                    (field.setPlainText if hasattr(field, "setPlainText") else field.setText)(text)
            return QDialog.DialogCode.Accepted
        dbx_dialogs.RowDialog.exec = run
        self.addCleanup(setattr, dbx_dialogs.RowDialog, "exec", original)
        return seen

    def test_full_table(self):
        window = self.open()
        self.assertEqual(window.windowTitle(), f"SQLite3://{self.path}/people - Database Explorer")
        self.assertEqual(window.model.names, ["id", "name", "born", "photo"])
        self.assertEqual(window.row_count_label.text(), "3 rows")
        self.assertEqual(window.model.text(0, 3), "<BLOB: 2 chars>")
        window.model.cycle_sort(2)
        self.assertEqual(window.model.text(0, 1), "Ada")
        self.assertEqual(window.model.headerData(2, __import__("PySide6.QtCore").QtCore.Qt.Orientation.Horizontal),
                         "born \u25b2")
        window.model.cycle_sort(2)
        self.assertEqual(window.model.text(0, 1), "Linus")
        self.assertEqual(window.schema_table.rowCount(), 4)
        self.assertIs(self.open(), window)

    def test_add_edit_delete(self):
        window = self.open()
        seen = self.rows_dialog(["", "Barbara", "1939", None])
        self.assertTrue(window.add_row())
        self.assertEqual(seen[0].windowTitle(), "Adding Row to Table people")
        self.assertEqual(self.questions[-1][1], """INSERT INTO "people" ("name", "born") VALUES ('Barbara', 1939)""")
        self.assertEqual(window.model.count, 4)
        seen = self.rows_dialog([None, None, "1940", None])
        self.assertTrue(window.edit_row(3))
        self.assertEqual(seen[0].windowTitle(), "Editing Table people")
        self.assertFalse(seen[0].fields[0].isEnabled())
        self.assertFalse(seen[0].fields[3].isEnabled())
        self.assertEqual(self.questions[-1][1], """UPDATE "people" SET "born" = 1940 WHERE "id" = 4""")
        self.assertEqual(window.model.text(3, 2), "1940")
        self.assertFalse(window.delete_rows([3]))  # deletions not allowed
        window.allow_deletions.setChecked(True)
        self.assertTrue(window.delete_rows([3]))
        self.assertEqual(self.questions[-1], ("Are you sure you want to delete this row?",
                                              "Deleting data can't be undone", "Last chance before deletion"))
        self.assertEqual(window.model.count, 3)
        window.close()
        self.assertTrue(dbx.window_prefs(self.prefs, window.window_id)["allow-row-deletion"])

    def test_copy_and_add_keeps_blob(self):
        window = self.open()
        self.rows_dialog([None, None, None, None])
        self.assertTrue(window._copy_and_add(0))
        db = self.sqlite_info().database()
        self.assertEqual(db.raw_row("people", ["id"], [4])[1:], ["Ada", 1815, b"\x01\x02"])

    def test_no_keys(self):
        window = self.open("notes")
        self.assertFalse(window.edit_row(0))
        self.assertEqual(self.alerts[-1][0], "Sorry, this table has no keys, and can't be modified.")

    def test_query(self):
        window = self.open()
        self.assertEqual(window.query_sql("select name where born > 1900"),
                         'select name FROM "people" where born > 1900')
        self.assertEqual(window.query_sql("SELECT 1 FROM notes;"), "SELECT 1 FROM notes")
        window.run_query("select name where born > 1900")
        self.assertEqual(window.query_model.names, ["name"])
        self.assertEqual(window.query_count_label.text(), "2 rows")
        self.assertEqual(table_window._rows_text(window.query_model, [0, 1], [0]),
                         table_window.EOL.join(["Grace", "Linus"]))
        window.run_query("delete from notes")
        self.assertEqual(window.query_count_label.text(), "1 row changed")
        window.run_query("select nonsense from nowhere")
        self.assertIn("Problems running custom action", self.alerts[-1][0])

    def test_converter_and_hidden_columns_saved(self):
        window = self.open()
        window.set_converter("born", "absolute-seconds")
        window.set_column_hidden(3, True)
        window_id = window.window_id
        window.close()
        self._close_windows()
        again = self.open()
        self.assertEqual(again.model.converters, {"born": "absolute-seconds"})
        self.assertTrue(again.full_view.isColumnHidden(3))
        self.assertEqual(again.window_id, window_id)

    def test_leaf_windows(self):
        index = table_window.open_leaf("index", self.sqlite_info(), "people_name")
        self.assertEqual(index.table_edit.text(), "people")
        self.assertIn("CREATE INDEX", index.sql.toPlainText())
        trigger = table_window.open_leaf("trigger", self.sqlite_info(), "people_trigger")
        self.assertIn("CREATE TRIGGER", trigger.sql.toPlainText())


class PaneTestCase(Base):
    def pane(self):
        from qtedit.dbexplorer.pane import DatabasesPane
        pane = DatabasesPane(self.prefs)
        self.addCleanup(pane.deleteLater)
        return pane

    def names(self, pane):
        return [(i.data(0, 257), i.text(0)) for i in pane.items()]

    def test_tree(self):
        from qtedit.dbexplorer import pane as pane_module
        uri = dbx.save_connection(self.prefs, self.sqlite_info())
        pane = self.pane()
        self.assertEqual(self.names(pane), [("connection", f"SQLite3:{self.path}")])
        connection = pane.find(uri)
        connection.setExpanded(True)
        pane.wait()
        self.assertEqual(self.names(pane)[1:], [("table", "notes"), ("table", "people"), ("table", "grown"),
                                                ("index", "people_name"), ("trigger", "people_trigger")])
        people = pane.find(uri + "/people")
        people.setExpanded(True)
        pane.wait()
        self.assertEqual([people.child(i).text(0) for i in range(people.childCount())],
                         ["id", "name", "born", "photo"])
        self.assertEqual(people.child(0).data(0, pane_module.ROLE_KIND), "column")
        pane.tree.setCurrentItem(people)
        self.assertEqual(dbx.open_nodes(self.prefs), {uri, uri + "/people"})
        self.assertEqual(dbx.selected_node(self.prefs), uri + "/people")
        # A new pane opens what was open.
        again = self.pane()
        again.wait()
        again.wait()
        self.assertTrue(again.find(uri + "/people").isExpanded())
        self.assertIs(again.tree.currentItem(), again.find(uri + "/people"))

    def test_open_leaves_and_menus(self):
        uri = dbx.save_connection(self.prefs, self.sqlite_info())
        pane = self.pane()
        pane.find(uri).setExpanded(True)
        pane.wait()
        window = pane._activated(pane.find(uri + "/people"))
        self.assertIsInstance(window, table_window.TableWindow)
        leaf = pane._activated(pane.find(uri + "/index:people_name"))
        self.assertEqual(leaf.name_edit.text(), "people_name")
        labels = [a.text() for a in pane.context_menu(pane.find(uri)).actions()]
        self.assertEqual(labels, ["&Refresh", "&Modify", "R&emove"])
        labels = [a.text() for a in pane.context_menu(pane.find(uri + "/trigger:people_trigger")).actions()]
        self.assertEqual(labels, ["view trigger people_trigger"])
        menu = pane.context_menu(pane.find(uri + "/people/id"))
        self.assertEqual([(a.text(), a.isEnabled()) for a in menu.actions()], [("no menu items yet", False)])

    def test_refresh_keeps_open_nodes(self):
        uri = dbx.save_connection(self.prefs, self.sqlite_info())
        pane = self.pane()
        pane.find(uri).setExpanded(True)
        pane.wait()
        pane.find(uri + "/people").setExpanded(True)
        pane.wait()
        conn = sqlite3.connect(self.path)
        conn.execute("CREATE TABLE added (x)")
        conn.commit()
        conn.close()
        pane.refresh_connection(pane.find(uri))
        pane.wait()
        pane.wait()
        self.assertIsNotNone(pane.find(uri + "/added"))
        self.assertTrue(pane.find(uri + "/people").isExpanded())

    def test_errors_show_as_nodes(self):
        info = dbx.ConnectionInfo(db_type="SQLite3", dbPath=os.path.join(self.dir, "gone", "x.db"))
        uri = dbx.save_connection(self.prefs, info)
        pane = self.pane()
        pane.find(uri).setExpanded(True)
        pane.wait()
        kinds = self.names(pane)[1:]
        self.assertEqual(kinds[0][0], "error")
        self.assertTrue(kinds[0][1].startswith("Error: "))

    def test_add_sqlite_file_and_remove(self):
        pane = self.pane()
        self.assertTrue(pane.add_sqlite_file(self.path))
        uri = self.sqlite_info().uri
        self.assertIsNotNone(dbx.connection(self.prefs, uri))
        pane.wait()
        self.assertTrue(pane.find(uri).isExpanded())
        self.assertTrue(pane.add_sqlite_file(self.path))  # again: selected, not added twice
        self.assertEqual(pane.tree.topLevelItemCount(), 1)
        pane.remove_connection(pane.find(uri))
        self.assertEqual(pane.tree.topLevelItemCount(), 0)
        self.assertEqual(dbx.connections(self.prefs), [])
        text = os.path.join(self.dir, "plain.db")
        with open(text, "w") as f:
            f.write("text")
        self.assertFalse(pane.add_sqlite_file(text))


class MainWindowTestCase(Base):
    def setUp(self):
        super().setUp()
        from qtedit.main_window import MainWindow
        from qtedit.prefs import get_global_prefs
        global_prefs = get_global_prefs()
        saved = global_prefs.get(dbx.MAIN_PREF, None)
        self.addCleanup(global_prefs.set, dbx.MAIN_PREF, saved if saved is not None else {})
        global_prefs.set(dbx.MAIN_PREF, {})
        self.window = MainWindow(restore=False)
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.close_without_asking)
        self.window.show()

    def test_open_sqlite_file(self):
        pane = self.window.dbexplorer_pane()
        self.assertIn(dbx.WIDGET_ID, [w for w, _label in self.window.left_pane.visible_widgets()]
                      + list(self.window.left_pane._widgets))
        self.window.open_file(self.path)
        self.assertNotIn(self.path, [self.window.tabs.widget(i).filepath for i in range(self.window.tabs.count())])
        self.assertEqual(self.window.left_pane.current_widget_id(), dbx.WIDGET_ID)
        uri = self.sqlite_info().uri
        pane.wait()
        self.assertIsNotNone(pane.find(uri + "/people"))
        text = os.path.join(self.dir, "plain.db")
        with open(text, "w") as f:
            f.write("just text")
        self.window.open_file(text)
        self.assertEqual(self.window.tabs.currentWidget().filepath, text)
        pane.tree.setCurrentItem(pane.find(uri))
        self.window._komodo_commands()[dbx.COMMAND_REFRESH].run()
        pane.wait()
        self.assertIsNotNone(pane.find(uri + "/people"))
        table_window.open_table(self.sqlite_info(), "people")
        self.window.close_without_asking()
        _app.processEvents()
        self.assertEqual(table_window.windows(), [])


if __name__ == "__main__":
    unittest.main()

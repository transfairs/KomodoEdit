"""Preferences > Languages > Ruby > Rails (pref-rails.xul, pref-rails.js,
pref_overlay_rails.xul), in the global and the project preferences:
where Rails is (rails.location, its version shown below), which
database new projects use (rails.database) and where that database's
programs are (rails.mysqlPath, rails.mysqladminPath, rails.oraclePath,
rails.postgresqlPath, rails.sqlite2Path, rails.sqlite3Path).

Without a Rails location the page proposes the rails beside the Ruby
interpreter chosen on the Ruby page (even before that page's OK), else
beside the Ruby pref's or the first ruby on PATH.
"""
import os

from PySide6.QtCore import QDir, QObject
from PySide6.QtWidgets import (QCompleter, QFileDialog, QFileSystemModel, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from qtedit.rails import core
from qtedit.skin.menulist import Menulist

PANEL_URL = "chrome://railstools/content/pref-rails.xul"
PANEL_ENTRY = {"label": "Rails", "id": core.RAILS_PANEL, "url": PANEL_URL}
PARENT_IDS = ("rubyItem",)
RUBY_PANEL_URL = "chrome://komodo/content/pref/pref-ruby.xul"
BOX_ID = "rails-prefs-vbox"
NOT_FOUND = "Rails was not found on your system."
NO_VERSION = "None"


def panel_node():
    return {"tag": "window", "attrs": {"id": "rails-prefs-window", "orient": "vertical"}, "children": [
        {"tag": "vbox", "attrs": {"id": BOX_ID, "flex": "1", "class": "autoscroll"}}]}


class RailsPrefsWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        header = QLabel("Ruby on Rails")
        header.setObjectName("rails-prefs-header")
        header.setStyleSheet("font-weight: bold;")
        layout.addWidget(header)
        group = QGroupBox("Rails Install Locations")
        box = QVBoxLayout(group)
        self.not_found = QLabel(NOT_FOUND)
        self.not_found.setObjectName("no-avail-interps-message")
        self.not_found.setStyleSheet("font-weight: bold;")
        self.not_found.hide()
        box.addWidget(self.not_found)
        box.addWidget(QLabel("Rails location"))
        row = QHBoxLayout()
        self.location = QLineEdit()
        self.location.setObjectName(core.LOCATION_PREF)
        row.addWidget(self.location, 1)
        self.browse = QPushButton("Browse...")
        self.browse.setObjectName("railsLocationBrowse")
        row.addWidget(self.browse)
        box.addLayout(row)
        echo = QHBoxLayout()
        echo.addWidget(QLabel("Version: "))
        self.version = QLabel("?")
        self.version.setObjectName("railsVersion")
        echo.addWidget(self.version)
        echo.addStretch(1)
        box.addLayout(echo)
        box.addWidget(QLabel("Which type of database to use?"))
        db_row = QHBoxLayout()
        self.database = Menulist()
        self.database.setObjectName(core.DATABASE_PREF)
        for data, label in core.DATABASES:
            self.database.addItem(label, data)
        db_row.addWidget(self.database)
        db_row.addStretch(1)
        box.addLayout(db_row)
        self.deck = QStackedWidget()
        self.deck.setObjectName("railsDBDeck")
        self.paths = {}
        self.path_buttons = {}
        for data, _label in core.DATABASES:
            page = QWidget()
            page.setObjectName(f"railsDBDeck_{data}")
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(0, 6, 0, 0)
            for pref, label in core.DATABASE_PATHS[data]:
                page_layout.addWidget(QLabel(label))
                path_row = QHBoxLayout()
                edit = QLineEdit()
                edit.setObjectName(pref)
                edit.setCompleter(_path_completer(edit))
                path_row.addWidget(edit, 1)
                button = QPushButton("Browse...")
                button.setObjectName(pref + "Browse")
                path_row.addWidget(button)
                page_layout.addLayout(path_row)
                self.paths[pref] = edit
                self.path_buttons[pref] = button
            page_layout.addStretch(1)
            self.deck.addWidget(page)
        box.addWidget(self.deck)
        layout.addWidget(group)
        layout.addStretch(1)


def _path_completer(edit):
    """autocompletesearch="filepath": the database fields complete file
    paths. (Their "mru:rails_<db>" lists were never filled in Komodo, so
    they had no entries to offer and are left out.)"""
    model = QFileSystemModel(edit)
    model.setFilter(QDir.Filter.AllEntries | QDir.Filter.NoDotAndDotDot)
    model.setRootPath("")
    completer = QCompleter(model, edit)
    completer.setMaxVisibleItems(10)
    return completer


class RailsPrefsScript(QObject):
    """pref-rails.js."""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.widget = RailsPrefsWidget()
        box = panel.elements.get(BOX_ID)
        target = box.layout() if box is not None and box.layout() is not None else panel.layout()
        while box is not None and target.count():
            target.takeAt(0)
        target.addWidget(self.widget, 1)
        self.browse_exe = self._browse_exe
        self.widget.browse.clicked.connect(self.locate_rails)
        self.widget.location.editingFinished.connect(lambda: self.update_version(self.widget.location.text()))
        self.widget.database.currentIndexChanged.connect(self.widget.deck.setCurrentIndex)
        for pref, button in self.widget.path_buttons.items():
            button.clicked.connect(lambda _c=False, p=pref: self.browse_to_file(p))
        for pref in (core.MYSQL_PREF, core.MYSQLADMIN_PREF):
            self.widget.paths[pref].editingFinished.connect(lambda p=pref: self.check_mysql_values(p))

    def _browse_exe(self, start, title=None):
        path, _ = QFileDialog.getOpenFileName(self.widget, title or "Select Executable", start or "")
        return path or None

    def _prefs(self):
        from qtedit.prefs import get_global_prefs
        return self.panel.prefs if self.panel.prefs is not None else get_global_prefs()

    def current_ruby(self):
        """getCurrentRubyInterpreterPath: the Ruby page's interpreter, as
        chosen there (before its OK) when that page has been shown."""
        widget = self.panel.parentWidget()
        while widget is not None and not hasattr(widget, "_panels"):
            widget = widget.parentWidget()
        ruby_panel = getattr(widget, "_panels", {}).get(RUBY_PANEL_URL) if widget is not None else None
        prefs = self._prefs()
        if ruby_panel is None:
            return None
        changed = ruby_panel.changes(prefs)
        if core.RUBY_PREF in changed:
            return changed[core.RUBY_PREF] or None
        return prefs.get(core.RUBY_PREF, "") or None

    def loaded(self):
        """OnPreferencePageLoading."""
        prefs = self._prefs()
        location = prefs.get(core.LOCATION_PREF, "") or ""
        self.widget.location.setText(location)
        database = prefs.get(core.DATABASE_PREF, "") or ""
        index = self.widget.database.findData(database)
        self.widget.database.setCurrentIndex(index if index >= 0 else -1)
        self.widget.deck.setCurrentIndex(max(index, 0))
        for pref, edit in self.widget.paths.items():
            edit.setText(prefs.get(pref, "") or "")
        if not location:
            current = self.current_ruby()
            guess = core.rails_beside(current) if current else None
            if guess is None:
                default = prefs.get(core.RUBY_PREF, "") or core.find_on_path("ruby", prefs)
                if default and default != current:
                    guess = core.rails_beside(default)
            if guess:
                self.widget.location.setText(guess)
        self.update_version(self.widget.location.text())

    def update_version(self, rails_path):
        """updateRailsVersion: the version of that rails, else "None"."""
        version = None
        if rails_path and core.executable_exists(rails_path):
            try:
                version = core.rails_version(self._prefs(), core.executable_exists(rails_path))
            except core.RailsError:
                version = None
        self.widget.version.setText(version or NO_VERSION)
        self.widget.not_found.setVisible(not version)
        return version

    def locate_rails(self):
        """locateRails: browse for rails, starting in the Ruby page's
        interpreter's directory when it changed there, else the current
        location's, else Ruby's."""
        current_ruby = self.current_ruby()
        preferred = self._prefs().get(core.RUBY_PREF, "") or ""
        if current_ruby and current_ruby != preferred:
            start = os.path.dirname(current_ruby)
        elif self.widget.location.text():
            start = os.path.dirname(self.widget.location.text())
        elif current_ruby or preferred:
            start = os.path.dirname(current_ruby or preferred)
        else:
            start = ""
        path = self.browse_exe(start, "Rails location")
        if path:
            self.widget.location.setText(path)
            self.update_version(path)
        return path

    def browse_to_file(self, pref):
        """browseToFile: "Where is <program>?"."""
        edit = self.widget.paths[pref]
        current = edit.text()
        name = pref.split(".", 1)[1]
        name = name[:name.index("Path")] if "Path" in name else name
        path = self.browse_exe(current, f"Where is {name}?")
        if path:
            edit.setText(path)
            if name.startswith("mysql"):
                self.check_mysql_values(pref)
        return path

    def check_mysql_values(self, pref):
        """checkMysqlValues: with mysql or mysqladmin set and the other one
        empty, the other one beside it if it is there."""
        other = core.MYSQLADMIN_PREF if pref == core.MYSQL_PREF else core.MYSQL_PREF
        value = self.widget.paths[pref].text()
        other_edit = self.widget.paths[other]
        if not value or other_edit.text():
            return None
        ext = os.path.splitext(value)[1]  # mysql.exe: mysqladmin.exe
        other_name = "mysqladmin" if other == core.MYSQLADMIN_PREF else "mysql"
        proposed = os.path.join(os.path.dirname(value), other_name + ext)
        if os.path.isfile(proposed):
            other_edit.setText(proposed)
            return proposed
        return None

    def values(self):
        result = {core.LOCATION_PREF: self.widget.location.text().strip(),
                  core.DATABASE_PREF: self.widget.database.currentData() or ""}
        for pref, edit in self.widget.paths.items():
            result[pref] = edit.text().strip()
        return result

    def changes(self, prefs):
        result = {}
        for pref, value in self.values().items():
            if (prefs.get(pref, "") or "") != value:
                result[pref] = value
        return result


def register_panel():
    """Below Ruby, in Preferences and in the project preferences
    (pref_overlay_rails.xul overlaid pref.xul and project.xul)."""
    from qtedit import prefs_panels
    prefs_panels.register_child_panel(dict(PANEL_ENTRY), panel_node(), PARENT_IDS)
    prefs_panels.register_child_panel(dict(PANEL_ENTRY), panel_node(), PARENT_IDS, tree="project_tree")
    prefs_panels.PANEL_SCRIPTS[PANEL_URL] = RailsPrefsScript
    prefs_panels.SUPPORTED_PREFS.update(core.PREFS)

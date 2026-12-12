"""View > Preview in Browser and Reload Browser Preview
(views-editor.p.xml viewPreview, dialogs/pickPreview.xul, koWebbrowser).

The preview goes to an internal browser tab (QtWebEngine; Komodo's
"browser" view) in the other tab group, the same group, or an external
browser, as the browser_preview_method pref says. Which URL previews a
file, and with what, can be remembered per file.
"""
import os

from PySide6.QtCore import QProcess, Qt, QUrl
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPushButton, QVBoxLayout, QWidget)

from qtedit import which
from qtedit.skin.menulist import Menulist

METHOD_PREF = "browser_preview_method"
OTHER_GROUP = "in-tab-other-group"
SAME_GROUP = "in-tab-same-group"
EXTERNAL = "external"
KOMODO = "komodo"

# koWebbrowser._exe_name_from_browser_type (Linux)
_EXE_NAMES = {"firefox": "firefox", "konqueror": "konqueror", "mozilla": "mozilla",
              "googlechrome": "google-chrome", "chromium": "chromium-browser", "opera": "opera",
              "flock": "flock-bin", "kfm": "kfm"}
_LINUX_ORDER = ("firefox", "konqueror", "mozilla", "googlechrome", "chromium", "opera", "flock", "kfm")


def possible_browsers(path=None):
    """get_possible_browsers_and_types: [(path, type)] on the PATH."""
    if path is None:
        from qtedit import environ
        path = environ.user_environment().get("PATH", "").split(os.pathsep)
    seen, result = set(), []
    for browser_type in _LINUX_ORDER:
        for browser in which.whichall(_EXE_NAMES[browser_type], path=path):
            real = os.path.realpath(browser)
            if real not in seen:
                seen.add(real)
                result.append((browser, browser_type))
    return result


def browser_items(browsers=None):
    """uilayout.populatePreviewToolbarButton (Linux): (label, value)."""
    items = [("In a Komodo Tab", KOMODO)]
    for path, browser_type in (possible_browsers() if browsers is None else browsers):
        items.append((path, browser_type))
    return items


def method_and_path(browser_type, prefs, browsers=None):
    """_browserMethodAndPathForBrowserType."""
    method = prefs.get(METHOD_PREF) or OTHER_GROUP
    if browser_type == KOMODO:
        if method == EXTERNAL:
            method = OTHER_GROUP
        return method, None
    if browser_type in ("configured", "default", "", None):
        return method, None
    for path, kind in (possible_browsers() if browsers is None else browsers):
        if kind == browser_type:
            return EXTERNAL, path
    return EXTERNAL, None


def remembered(prefs):
    """viewPreview: the file's preview_path/preview_browser (its own
    prefs, or its project's), or None."""
    if not prefs.get("preview_path") and not prefs.get("preview_browser"):
        return None
    return {"preview_path": prefs.get("preview_path") or "",
            "preview_browser": prefs.get("preview_browser") or ""}


def remember(prefs, preview, browser_type):
    prefs.set("preview_path", preview)
    prefs.set("preview_browser", browser_type or "")


def open_external(url, browser_path):
    """ko.browse.openUrlInDefaultBrowser with an explicit browser."""
    if browser_path:
        return QProcess.startDetached(browser_path, [url])[0]
    from qtedit import help_menu
    return help_menu.open_url(url)


def to_url(path_or_url):
    if "://" in path_or_url:
        return QUrl(path_or_url)
    return QUrl.fromLocalFile(os.path.abspath(os.path.expanduser(path_or_url)))


class PickPreviewDialog(QDialog):
    """pickPreview.xul."""

    def __init__(self, path, browser_type=None, browsers=None, parent=None):
        super().__init__(parent)
        name = os.path.basename(path)
        self._name = name
        self.setWindowTitle(f"Preview '{name}'in Browser")  # sic: pickPreview.properties
        self.resize(600, 10)
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        label = QLabel("URL:")
        label.setMinimumWidth(100)
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.file_edit = QLineEdit(path)
        self.file_edit.setMinimumWidth(400)
        browse = QPushButton("&Browse...")
        browse.clicked.connect(self.browse)
        row.addWidget(label)
        row.addWidget(self.file_edit, 1)
        row.addWidget(browse)
        layout.addLayout(row)
        row = QHBoxLayout()
        label = QLabel("Preview using:")
        label.setMinimumWidth(100)
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.browser_list = Menulist()
        for text, value in browser_items(browsers):
            self.browser_list.addItem(text, value)
        index = self.browser_list.findData(browser_type or "configured")
        if index >= 0:
            self.browser_list.setCurrentIndex(index)
        row.addWidget(label)
        row.addWidget(self.browser_list, 1)
        layout.addLayout(row)
        layout.addSpacing(10)
        self.remember = QCheckBox("Remember selection for this file")
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.remember)
        row.addStretch(1)
        layout.addLayout(row)
        buttons = QDialogButtonBox()
        ok = buttons.addButton("&Preview", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("&Cancel", QDialogButtonBox.ButtonRole.RejectRole)
        ok.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def browse(self):
        start = self.file_edit.text()
        if "://" in start:
            start = ""
        path, _ = QFileDialog.getOpenFileName(self, f"Select File to Preview '{self._name}'",
                                              os.path.dirname(start) or "")
        if path:
            self.file_edit.setText(path)

    def accept(self):
        value = self.file_edit.text().strip()
        if value and "://" not in value and not os.path.exists(os.path.expanduser(value)):
            QMessageBox.warning(self, "Komodo", f"'{value}' does not exist.")
            return
        super().accept()

    def result_values(self):
        return {"preview": self.file_edit.text().strip(), "browserType": self.browser_list.currentData(),
                "remember": self.remember.isChecked()}


class BrowserView(QWidget):
    """Komodo's "browser" view: a web page in a tab."""

    # What main_window's tab loops read from views.
    filepath = None
    toolbox_item = None

    def __init__(self, url, source=None, parent=None):
        super().__init__(parent)
        from PySide6.QtWebEngineWidgets import QWebEngineView
        self.source = source
        self.url = url
        self.tab_title = os.path.basename(url.toLocalFile()) if url.isLocalFile() else url.toString()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.web = QWebEngineView(self)
        layout.addWidget(self.web)
        self.web.load(url)

    def modify(self):
        return False

    def reload(self):
        self.web.reload()

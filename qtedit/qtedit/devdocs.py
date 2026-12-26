"""Komodo IDE's DevDocs add-on (modules/devdocs): devdocs.io in its own
window, searching for the word at the cursor (cmd_doc_open_current,
the toolbar's "Open devdocs.io" button). The first time it turns on the
documentation for Go, Node.js, Perl, PHP, Python, Ruby and Tcl/Tk;
links devdocs opens in a new window go to the default browser.

The page keeps its data (the documentation turned on, what was
downloaded for offline use) in a profile of its own under qtedit's
data directory.

Unlike Komodo, the scripts wait until devdocs has built its search box
and documentation list (Komodo typed into them when the document was
loaded), a second Open searches in the open page instead of loading it
again, and new windows are caught where the page makes them (Komodo
replaced window.open every 250 ms for as long as the window was open).
"""

import json
import os
import re

from PySide6.QtCore import Qt, QUrl

COMMAND = "cmd_doc_open_current"
DESCRIPTIONS = {COMMAND: "Documentation: Open devdocs.io"}
BUTTON_ID = "openDocs"
URL = "https://devdocs.io/"
INSTALLED_PREF = "devdocs.installed"  # ko/simple-storage "devdocs".installed
# enable: data-enable prefixes of the documentation turned on first.
ENABLE = ["go", "node", "perl~", "php", "python~", "ruby~", "tcl_tk"]
WAIT_MS = 10000  # how long the scripts wait for devdocs to build its page
_WORD_RE = re.compile(r"[\w\-]+$")


def word_at_cursor(editor):
    """ko/editor getWord: the letters, digits, _ and - before the end of
    the word at the cursor, on its line."""
    if editor is None:
        return ""
    pos = editor.wordEndPosition(editor.currentPos(), True)
    line_start = editor.positionFromLine(editor.lineFromPosition(pos))
    match = _WORD_RE.search(editor.textRange(line_start, pos))
    return match.group(0) if match else ""


def enable_script(names=ENABLE, wait_ms=WAIT_MS):
    """enableDefaults: clicks each doc's enable link once the list is
    there, and notes in the page how many it found (window.qteditEnabled).
    It gives back nothing: QtWebEngine can't take a Promise as a result."""
    return f"""(function(names) {{
    var waited = 0;
    (function attempt() {{
        var found = names.map(function(n) {{ return document.querySelector('[data-enable^="' + n + '"]'); }})
                         .filter(function(e) {{ return e; }});
        if (found.length || waited >= {wait_ms}) {{
            found.forEach(function(e) {{ e.click(); }});
            window.qteditEnabled = found.length;
            return;
        }}
        waited += 100;
        setTimeout(attempt, 100);
    }})();
}})({json.dumps(list(names))});"""


def search_script(query, wait_ms=WAIT_MS):
    """The query typed into devdocs's search box (input[name=q]), once
    the box is there."""
    return f"""(function(query) {{
    var waited = 0;
    (function attempt() {{
        var input = document.querySelector("input[name=q]");
        if (!input) {{
            if (waited < {wait_ms}) {{ waited += 100; setTimeout(attempt, 100); }}
            return;
        }}
        input.value = query;
        input.dispatchEvent(new Event("input", {{bubbles: true}}));
        input.focus();
    }})();
}})({json.dumps(query)});"""


_window_class = None


def window_class():
    """DevDocsWindow: a QWebEngineView that is the window itself, made on
    first use so qtedit starts without loading QtWebEngine."""
    global _window_class
    if _window_class is not None:
        return _window_class
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
    from PySide6.QtWebEngineWidgets import QWebEngineView

    class DevDocsWindow(QWebEngineView):
        def __init__(self, prefs, url=URL, open_external=None, storage=None, parent=None):
            super().__init__(parent)
            self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            self.prefs = prefs
            self.url = url
            self.open_external = open_external or _open_in_default_browser
            self.setWindowTitle("devdocs")
            if storage is None:
                from PySide6.QtCore import QStandardPaths
                from qtedit import userdata
                storage = os.path.join(userdata.location(QStandardPaths.StandardLocation.AppDataLocation),
                                       "devdocs")
            self.profile = QWebEngineProfile("qtedit-devdocs", self)
            self.profile.setPersistentStoragePath(storage)
            self.profile.setCachePath(os.path.join(storage, "cache"))
            window = self

            class Page(QWebEnginePage):
                def createWindow(self, _type):
                    """window.open and target=_blank: the default browser."""
                    return _external_page(window.profile, window.open_external, window)

            self.page_ = Page(self.profile, self)
            self.setPage(self.page_)
            self.page_.titleChanged.connect(lambda title: self.setWindowTitle(title or "devdocs"))
            self.page_.loadFinished.connect(self._loaded)
            self.ready = False
            self._pending = None
            self.resize(1000, 750)
            self.load(QUrl(url))

        def search(self, query):
            """this.open's query: now, or when the page is there."""
            if not self.ready:
                self._pending = query
                return
            if query:
                self.page_.runJavaScript(search_script(query))

        def run_script(self, code, callback=None):
            if callback is None:
                self.page_.runJavaScript(code)
            else:
                self.page_.runJavaScript(code, 0, callback)

        def _loaded(self, ok):
            if not ok:
                return
            self.ready = True
            if not self.prefs.get(INSTALLED_PREF, False):
                self.prefs.set(INSTALLED_PREF, True)
                self.page_.runJavaScript(enable_script())
            query, self._pending = self._pending, None
            self.search(query)

        def closeEvent(self, event):
            global _window
            if _window is self:
                _window = None
            super().closeEvent(event)
            # The page goes before its profile.
            self.setPage(None)
            self.page_.deleteLater()

    _window_class = DevDocsWindow
    return DevDocsWindow


def _external_page(profile, open_external, parent):
    """A page for one new window: its first URL goes to open_external."""
    from PySide6.QtWebEngineCore import QWebEnginePage
    page = QWebEnginePage(profile, parent)

    def changed(url):
        if url.isValid() and not url.isEmpty() and url.toString() != "about:blank":
            open_external(url.toString())
            page.deleteLater()
    page.urlChanged.connect(changed)
    return page


def _open_in_default_browser(url):
    from qtedit import hyperlinks
    hyperlinks.open_url(url)


_window = None


def open_docs(prefs, query=None, editor=None, **window_options):
    """this.open: the window (shown, the query or the word at the cursor
    searched)."""
    global _window
    query = query or word_at_cursor(editor)
    if _window is None:
        _window = window_class()(prefs, **window_options)
    _window.show()
    _window.raise_()
    _window.activateWindow()
    _window.search(query)
    return _window


def current_window():
    return _window


def close():
    if _window is not None:
        _window.close()


_registered = False


def ensure_registered():
    global _registered
    if _registered:
        return
    _registered = True
    from qtedit import keybindings
    for command, description in DESCRIPTIONS.items():
        keybindings.register_description(command, description)

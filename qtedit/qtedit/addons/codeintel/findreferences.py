"""Find References, Komodo IDE's codeintel/feature/findreferences.js:
Navigation > Find References (and the editor context menu, after Go to
Definition) asks which directory to search, then lists the places the
symbol at the caret is used in Commando's Symbol References scope,
"file:line" with the line, filterable; choosing one opens it there.

Komodo IDE asked its codeintel server (getReferences); qtedit's
codeintel has no such query, so the references are the whole-word
occurrences of the symbol's name in the files of the view's language
under the directory (koFileEx's language for each file), the editor's
own unsaved text included. The search runs in a thread; the scope fills
as files are scanned."""
import os
import re
import threading

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QFileDialog

from qtedit import icons, symbols
from qtedit.commando import Result
from qtedit.skin.css import load_colors

SCOPE_ID = "scope-symbol-references"
SCOPE_NAME = "Symbol References"
SCOPE_DESCRIPTION = "Find the current symbol's references in the current project"
LABEL = "Find References"
COMMAND_LABEL = "CodeIntel: Find References"
PROMPT = ("Finding references can be very slow when searching your entire project, "
          "please select what directory you are interested in")
SCANNING = "Scanning {}"
DONE = "Scan Finished"

# Never descended into (VCS metadata, dependency caches).
SKIP_DIRS = {".git", ".hg", ".svn", "CVS", "__pycache__", "node_modules", ".tox", ".venv", "venv"}
MAX_FILE_SIZE = 2 * 1024 * 1024
DEFAULT_MAX_DEPTH = 10

# Languages one search covers together (one analyzer serves both).
LANGUAGE_FAMILIES = [{"Python", "Python3"}, {"JavaScript", "Node.js", "JSX"}]

_IDENT_CHARS = r"\w$"


def same_language(a, b):
    if a == b:
        return True
    return any(a in family and b in family for family in LANGUAGE_FAMILIES)


def word_pattern(word):
    """A whole-word match of the symbol ($ counts as a word character,
    for PHP and Perl variables and JavaScript names)."""
    return re.compile(rf"(?<![{_IDENT_CHARS}]){re.escape(word)}(?![{_IDENT_CHARS}])")


def word_at(editor, pos=None):
    """The identifier at (or just before) the byte position."""
    pos = editor.currentPos() if pos is None else pos
    start = editor.wordStartPosition(pos, True)
    end = editor.wordEndPosition(pos, True)
    if start == end and pos > 0:
        start = editor.wordStartPosition(pos - 1, True)
        end = editor.wordEndPosition(pos - 1, True)
    word = editor.textRange(start, end) if end > start else ""
    # $name: the sigil is part of PHP's and Perl's variables.
    if word and start > 0 and editor.textRange(start - 1, start) in ("$", "@", "%"):
        if editor.language_name() in ("PHP", "Perl"):
            word = editor.textRange(start - 1, start) + word
    return word


def language_of(path, tables=None):
    from qtedit.file_associations import suggest_language_for_file
    try:
        return suggest_language_for_file(os.path.basename(path), tables)
    except Exception:
        return None


def iter_files(root, language, max_depth=DEFAULT_MAX_DEPTH, cancelled=lambda: False, tables=None):
    """The files of the language under root, nearest first. tables: the
    file associations (file_associations.language_tables()), taken on the
    main thread when this runs on another."""
    root = os.path.abspath(root)
    base_depth = root.rstrip(os.sep).count(os.sep)
    for dirpath, dirnames, filenames in os.walk(root):
        if cancelled():
            return
        depth = dirpath.rstrip(os.sep).count(os.sep) - base_depth
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
        if depth >= max_depth:
            dirnames[:] = []
        for name in sorted(filenames):
            path = os.path.join(dirpath, name)
            if same_language(language_of(path, tables) or "", language):
                yield path


def references_in_text(text, word, path):
    """The references of word in one file's text: dicts with name, path,
    line (1-based), pos (the character column) and lineData."""
    pattern = word_pattern(word)
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        if word not in line:
            continue
        for match in pattern.finditer(line):
            found.append({"name": word, "path": path, "line": number, "pos": match.start(),
                          "lineData": line})
    return found


def find_references(word, root, language, on_file, limit=None, max_depth=DEFAULT_MAX_DEPTH,
                    buffers=None, cancelled=lambda: False, tables=None):
    """service.getReferences: on_file(path, references) for each file
    scanned that has some. buffers: {path: text} of the open views, read
    instead of the files on disk. Stops at limit references."""
    buffers = buffers or {}
    total = 0
    for path in iter_files(root, language, max_depth, cancelled, tables):
        if cancelled():
            return
        text = buffers.get(os.path.abspath(path))
        if text is None:
            try:
                if os.path.getsize(path) > MAX_FILE_SIZE:
                    continue
                with open(path, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
        found = references_in_text(text, word, path)
        if limit is not None:
            found = found[:max(0, limit - total)]
        if found:
            total += len(found)
            on_file(path, found)
        if limit is not None and total >= limit:
            return


class _Bridge(QObject):
    found = Signal(object, object, object)  # search id, path, references
    finished = Signal(object)  # search id


class FindReferencesScope:
    """scope-symbol-references: a fresh search when the command opened
    it (onShow sets invoking), else a filter over the references found
    (onSearchCurrentSet)."""

    sort_by_name = False

    def __init__(self, notify=None):
        self.invoking = False
        self.references = []
        self.word = ""
        self.root = ""
        self.language = ""
        self.buffers = {}
        self.max_results = 200
        self.notify = notify or (lambda message: None)
        self._search_id = 0
        self._cancel = threading.Event()
        self._bridge = _Bridge()
        self._bridge.found.connect(self._on_found)
        self._bridge.finished.connect(self._on_finished)
        self._live = None  # (commando, uuid, done) of the running search
        self.thread = None

    def start(self, word, root, language, buffers=None, max_results=200):
        """onShow: the next search scans."""
        self.invoking = True
        self.word = word
        self.root = root
        self.language = language
        self.buffers = buffers or {}
        self.max_results = max_results

    def result(self, ref):
        """getResult."""
        return Result(id=f"ref-{ref['name']}{ref['line']}{ref['path']}",
                      name=f"{os.path.basename(ref['path'])}:{ref['line']}",
                      description=ref["path"], description_prefix=ref["lineData"].strip(),
                      icon=icons.ko_svg("fontawesome", "code", 16, load_colors()["textbox-foreground"]),
                      scope=SCOPE_ID, allow_expand=False,
                      data={"path": ref["path"], "line": ref["line"], "pos": ref["pos"]})

    def search(self, c, query, uuid, done):
        if not self.invoking:
            query = query.lower()
            results = [self.result(ref) for ref in self.references
                       if query in ref["name"].lower() or query in ref["path"].lower()
                       or query in ref["lineData"].lower()]
            if results:
                c.render_results(results, uuid)
            done()
            return
        self.invoking = False
        self.references = []
        self._cancel.set()
        self._cancel = threading.Event()
        cancel = self._cancel
        self._search_id += 1
        search_id = self._search_id
        self._live = (c, uuid, done)
        word, root, language, buffers, limit = (self.word, self.root, self.language, self.buffers,
                                                self.max_results)
        bridge = self._bridge
        from qtedit.file_associations import language_tables
        tables = language_tables()  # the prefs are read here, not in the thread

        def run():
            try:
                find_references(word, root, language,
                                lambda path, refs: bridge.found.emit(search_id, path, refs),
                                limit=limit, buffers=buffers, cancelled=cancel.is_set, tables=tables)
            finally:
                bridge.finished.emit(search_id)

        self.thread = threading.Thread(target=run, name="findreferences", daemon=True)
        self.thread.start()

    def _on_found(self, search_id, path, refs):
        if search_id != self._search_id or self._live is None:
            return
        c, uuid, _done = self._live
        self.notify(SCANNING.format(path))
        self.references.extend(refs)
        c.render_results([self.result(ref) for ref in refs], uuid)

    def _on_finished(self, search_id):
        if search_id != self._search_id or self._live is None:
            return
        _c, _uuid, done = self._live
        self._live = None
        self.notify(DONE)
        done()

    def cancel(self):
        self._cancel.set()

    def select(self, c, selected):
        """onSelectResult: the file opened at the line, the caret on the
        reference."""
        data = selected[0].data
        c.hide()
        window = c.window
        window.open_file(data["path"])
        editor = window._editor() if hasattr(window, "_editor") else None
        if editor is None or getattr(editor, "filepath", None) is None:
            return
        line = max(0, int(data.get("line") or 1) - 1)
        start = editor.positionFromLine(line)
        text = editor.getLine(line) if hasattr(editor, "getLine") else ""
        column = len(text[:data.get("pos") or 0].encode("utf-8"))
        editor.gotoPos(start + column)
        editor.verticalCentreCaret()
        focus = getattr(window, "_return_focus_to_editor", None)
        if focus:
            QTimer.singleShot(0, window, focus)


# -- registration --------------------------------------------------------------------

_addon = None
_scope = None


def supported(editor):
    """FEATURE_FINDREFERENCES: the languages codeintel scans."""
    return editor is not None and hasattr(editor, "language_name") and \
        symbols.uses_codeintel(editor.language_name())


def _open_buffers(window):
    buffers = {}
    editors = getattr(window, "_all_code_editors", None)
    for editor in (editors() if editors else []):
        if getattr(editor, "filepath", None) and editor.modify():
            buffers[os.path.abspath(editor.filepath)] = editor.current_text()
    return buffers


def ask_directory(window, start):
    """dialogs.filepicker(prompt, {type: "dir", path: view.dirname})."""
    return QFileDialog.getExistingDirectory(window, PROMPT, start)


def invoke(window=None, editor=None):
    """cmd_findReferences."""
    window = window or (_addon.window() if _addon is not None else None)
    editor = editor or (window._editor() if window is not None else None)
    if window is None or not supported(editor):
        return
    word = word_at(editor)
    if not word:
        return
    start = os.path.dirname(editor.filepath) if editor.filepath else (
        window.current_project_dir() if hasattr(window, "current_project_dir") else "") or os.getcwd()
    path = ask_directory(window, start)
    if not path:
        return
    try:
        max_results = int(_addon.prefs.get("commando_search_max_results", 50)) if _addon else 50
    except (TypeError, ValueError):
        max_results = 50
    _scope.handler.start(word, path, editor.language_name(), _open_buffers(window),
                         max_results=max(max_results, 200))
    commando = window.commando()
    commando.show_commando(SCOPE_ID)
    commando.search("")


def _notify(message):
    if _addon is not None:
        _addon.notify(message, timeout=1000 if message == DONE else 10000, category="codeintel")


def start(addon):
    global _addon, _scope
    _addon = addon
    _scope = addon.register_scope(SCOPE_ID, SCOPE_NAME, FindReferencesScope(_notify),
                                  icon=("fontawesome", "code"), description=SCOPE_DESCRIPTION,
                                  invisible=True)
    addon.register_command("findReferences", invoke, label=COMMAND_LABEL,
                           enabled=lambda: supported(addon.editor()))
    addon.register_menu(LABEL, "cmd_findReferences", menu="editorContextMenu",
                        id="editor-find-references", after="cmd_goToDefinition")
    addon.register_menu(LABEL, "cmd_findReferences", menu="naviation_menupopup",
                        id="menu_findReferences", after="cmd_goToDefinition")


def stop(addon):
    global _addon, _scope
    if _scope is not None:
        _scope.handler.cancel()
    _addon = None
    _scope = None

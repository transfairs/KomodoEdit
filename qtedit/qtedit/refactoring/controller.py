"""The Refactoring commands: refactoringController.js and refactoring.js.

Komodo asked its codeintel service for the definition of a name
(getDefinition) and for the scope around a line (getCaretScope,
getNextScope); here the window's definition_info and qtedit.symbols
answer, the latter from codeintel's CIX tree or the language's section
regexes.

Fixed against Komodo: Extract Method looks at the scope the selection is
in (Komodo always read from line 1) and resolves the names the scan
couldn't place, Rename Variable works without a definition too (in the
caret's scope then) and takes the hits in comments and strings the
prefs allow without asking codeintel about them, a scope reaches to its
own end instead of to the next scope's start, and Rename Class Member
passes the definition it looks up to its dialog.
"""
import hashlib
import re

from PySide6.QtCore import QObject, QTimer

from qtedit import dialogs, remotefiles, symbols
from qtedit.refactoring import (
    CATEGORY, DEFINED_AFTER_SELECTION, DEFINED_BEFORE_SELECTION, DEFINED_IN_SELECTION, DEFINED_SOMEWHERE,
    DEFAULT_STYLES, MSG_CLOSE_RENAME, MSG_DOCUMENT_CHANGED, MSG_EXTRACT_METHOD, MSG_HITS, MSG_NO_SUPPORT,
    MSG_NOT_A_VARIABLE, MSG_NOT_FULL_NAME, MSG_ONE_HIT, MSG_REMOTE, MSG_RENAME_IN_PROGRESS, PREF_DEFAULTS,
    PREF_IN_COMMENTS, PREF_IN_STRINGS, STYLE_CLASSES, STYLE_COMMENTS, STYLE_FUNCTIONS, STYLE_IDENTIFIERS,
    STYLE_STRINGS, STYLE_VARIABLES, USAGE_BITS, USED_AFTER_SELECTION, USED_AS_PARAMETER_NAME,
    USED_BEFORE_SELECTION, USED_IN_SELECTION, USED_SOMEWHERE, RefactoringError, encode_bytes, styled_text,
)
from qtedit.refactoring import langs

# koILintResult.DECORATOR_FIND_HIGHLIGHT: the new code flashes in it.
FLASH_INDICATOR = 27
FLASH_INTERVALS = ((150, 75), (150, 75), (150, 75), (150, 75), (100, 50))
# refactoring.js: how long a definition lookup may take (bug 99301).
LOOKUP_TIMEOUT_MS = 1000
RENAME_MEMBER_TIMEOUT_MS = 3000

STRING_STYLES = (STYLE_STRINGS, 16)  # strings, regex
COMMENT_STYLES = (STYLE_COMMENTS, 18)  # comments, preprocessor


def document_state(editor):
    """koDoc.md5Hash: what tells that the buffer changed meanwhile."""
    return hashlib.md5(editor.current_text().encode("utf-8")).hexdigest()


def scope_lines(result, line, line_count):
    """(first line, last line), 1-based, of the innermost scope around
    the 1-based line; the whole buffer outside any."""
    scope = symbols.caret_scope(result or [], line)
    if scope is None:
        return None, (1, line_count)
    end = scope.get("lineend") or line_count
    return scope, (scope["line"], max(scope["line"], min(end, line_count)))


def categorize(variables):
    """gda_onGetVariables: (in, out, first-use out variables, possible
    globals used in the selection, by name, with their first position)."""
    in_vars, out_vars, first_use, possible_globals = [], [], [], {}
    for info in variables:
        flags = info.flags & (USAGE_BITS & ~USED_AS_PARAMETER_NAME)
        if flags == 0:
            continue
        if not flags & DEFINED_SOMEWHERE:
            if flags & USED_IN_SELECTION:
                possible_globals[info.name] = info.pos
            continue
        if not flags & USED_SOMEWHERE:
            continue
        if flags & (USED_IN_SELECTION | DEFINED_BEFORE_SELECTION) == USED_IN_SELECTION | DEFINED_BEFORE_SELECTION:
            in_vars.append(info.name)
        if flags & DEFINED_IN_SELECTION and flags & (USED_BEFORE_SELECTION | USED_AFTER_SELECTION):
            out_vars.append(info.name)
            if (flags & (DEFINED_BEFORE_SELECTION | DEFINED_IN_SELECTION | DEFINED_AFTER_SELECTION
                         | USED_AFTER_SELECTION)) == DEFINED_IN_SELECTION | USED_AFTER_SELECTION:
                first_use.append(info.name)
    return in_vars, out_vars, first_use, possible_globals


def _defn_name(defn):
    return defn.get("symbol") or defn.get("name") or ""


class RefactoringController(QObject):
    """The refactoring commands of a window."""

    def __init__(self, window, prefs):
        super().__init__(window)
        self.window = window
        self.prefs = prefs
        self._generation = 0
        self._flash = None
        self.rename_dialogs = []
        # How definitions and scopes are found; tests put their own in.
        self.definitions = self._definitions
        self.fetch_symbols = self._fetch_symbols

    # -- plumbing ---------------------------------------------------------
    def _definitions(self, editor, pos, callback):
        info = getattr(self.window, "definition_info", None)
        enabled = getattr(self.window, "codeintel_enabled", None)
        if info is None or (enabled is not None and not enabled(editor)):
            callback([])
            return
        info(editor, pos, lambda defns, _message: callback(defns or []))

    def _fetch_symbols(self, editor, callback):
        symbols.fetch(getattr(self.window, "codeintel", None), editor, lambda result, _error: callback(result))

    def _pref(self, name):
        value = self.prefs.get(name)
        return PREF_DEFAULTS.get(name) if value is None else bool(value)

    def notify(self, message, interact=False):
        notifier = getattr(self.window, "notifier", None)
        if notifier is None:
            return
        if interact and hasattr(notifier, "interact"):
            notifier.interact(message, CATEGORY)
        else:
            notifier.send(message, CATEGORY)

    def _editor(self):
        editor = self.window._editor() if hasattr(self.window, "_editor") else None
        return editor if editor is not None and hasattr(editor, "language_name") else None

    def _with_timeout(self, lookup, editor, pos, on_result, on_timeout, timeout=LOOKUP_TIMEOUT_MS):
        """A definition lookup that gives up after `timeout` ms."""
        state = {"done": False}
        timer = QTimer(self)
        timer.setSingleShot(True)

        def finish(defns, timed_out):
            if state["done"]:
                return
            state["done"] = True
            timer.stop()
            timer.deleteLater()
            if timed_out:
                on_timeout()
            else:
                on_result(defns)

        timer.timeout.connect(lambda: finish(None, True))
        timer.start(timeout)
        lookup(editor, pos, lambda defns: finish(defns, False))

    # -- enabling (refactoringController.js) ------------------------------
    def _common(self, allow_remote, spew):
        """is_common_cmd_enabled_aux: (editor, service) or None."""
        editor = self._editor()
        if editor is None:
            return None
        if not allow_remote and editor.filepath and remotefiles.is_remote(editor.filepath):
            if spew:
                self.notify(MSG_REMOTE % (editor.filepath,), interact=True)
            return None
        language = editor.language_name()
        if not langs.supported(language):
            if spew:
                self.notify(MSG_NO_SUPPORT % (language,), interact=True)
            return None
        return editor, langs.service_for(language)

    @staticmethod
    def _on_recognized_style(styles, editor, pos):
        if editor.styleAt(pos) in styles:
            return True
        return pos > 0 and editor.styleAt(editor.positionBefore(pos)) in styles

    def _check_name(self, editor, styles, spew):
        pos = editor.currentPos()
        if not self._on_recognized_style(styles, editor, pos):
            if spew:
                start = editor.wordStartPosition(pos, True)
                end = editor.wordEndPosition(pos, True)
                self.notify(MSG_NOT_A_VARIABLE % (editor.textRange(start, end),), interact=True)
            return False
        start, end = editor.selectionStart(), editor.selectionEnd()
        if start < end:
            text = editor.textRange(start, end)
            if not re.fullmatch(r"[\$@%\w]+", text):
                if spew:
                    fixed = text.replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t")
                    self.notify(MSG_NOT_A_VARIABLE % (fixed,), interact=True)
                return False
        return True

    def variable_styles(self, editor):
        """The styles a name to rename may have: variables, identifiers,
        classes, functions, and strings and comments as the prefs say."""
        styles = [STYLE_VARIABLES, STYLE_IDENTIFIERS, STYLE_CLASSES, STYLE_FUNCTIONS]
        if self._pref(PREF_IN_STRINGS):
            styles += STRING_STYLES
        if self._pref(PREF_IN_COMMENTS):
            styles += COMMENT_STYLES
        return styles

    def rename_variable_parts(self, spew=False):
        common = self._common(True, spew)
        if common is None:
            return None
        editor, service = common
        styles = self.variable_styles(editor)
        if not self._check_name(editor, styles, spew):
            return None
        return editor, service, styles

    def rename_member_parts(self, spew=False):
        common = self._common(False, spew)
        if common is None:
            return None
        editor, service = common
        styles = [STYLE_IDENTIFIERS, STYLE_CLASSES, STYLE_FUNCTIONS]
        if editor.language_name() != "Perl":
            styles.append(STYLE_VARIABLES)
        if not self._check_name(editor, styles, spew):
            return None
        return editor, service, styles

    def extract_method_parts(self, spew=False):
        common = self._common(True, spew)
        if common is None:
            return None
        editor, service = common
        start, end = editor.selectionStart(), editor.selectionEnd()
        if start == end:
            return None
        return editor, service, start, end

    def commands(self):
        """cmd_refactoring_*: (run, enabled)."""
        return {
            "cmd_refactoring_renameClassMember": (self.rename_class_member,
                                                  lambda: self.rename_member_parts() is not None),
            "cmd_refactoring_renameVariable": (self.rename_variable,
                                               lambda: self.rename_variable_parts() is not None),
            "cmd_refactoring_extractMethod": (self.extract_method,
                                              lambda: self.extract_method_parts() is not None),
        }

    # -- Rename Variable ----------------------------------------------------
    def _ranges(self, editor, pos):
        """_getRanges: the word at pos, or the selection when it isn't
        that word."""
        start = editor.wordStartPosition(pos, True)
        end = editor.wordEndPosition(pos, True)
        sel_start, sel_end = editor.selectionStart(), editor.selectionEnd()
        if sel_start != sel_end and (sel_start != start or sel_end != end):
            self.notify(MSG_NOT_FULL_NAME)
            start, end = sel_start, sel_end
        return start, end

    def rename_variable(self, done=None):
        """goRenameVariable: the uses of the variable at the caret in the
        scope it is defined in, as one multiple selection. done(ranges)
        once it is over (for tests)."""
        parts = self.rename_variable_parts(spew=True)
        if parts is None:
            return
        editor, service, styles = parts
        from qtedit.scimoz import SciMoz
        scimoz = SciMoz(editor)
        current_pos = editor.selectionStart()
        range_start, range_end = self._ranges(editor, current_pos)
        search_text = editor.textRange(range_start, range_end)
        line_end = editor.lineEndPosition(editor.lineFromPosition(range_end))
        rest = editor.textRange(range_end, line_end).lstrip(" \t")
        next_char = rest[:1] or " "
        search_re, compare_re = service.get_search_term_for_variable(search_text, next_char)
        state = document_state(editor)
        self._generation += 1
        generation = self._generation
        caret_line = editor.lineFromPosition(current_pos) + 1

        def hit_matches(text):
            return re.fullmatch(compare_re, text) is not None

        def on_source(defns):
            if generation != self._generation:
                return
            source = None
            for defn in defns or []:
                name = _defn_name(defn)
                if hit_matches(name) or name.lstrip("$@%") == search_text.lstrip("$@%"):
                    source = defn
                    break
            line = int(source["line"]) if source and source.get("line") else caret_line
            self.fetch_symbols(editor, lambda result: on_scope(source, result, line))

        def on_scope(source, result, line):
            if generation != self._generation:
                return
            _scope, (first, last) = scope_lines(result, line, editor.lineCount())
            scope_start = editor.positionFromLine(first - 1)
            scope_end = editor.positionFromLine(last) if last < editor.lineCount() else editor.length()
            editor.colourise(0, scope_end)
            text = encode_bytes(editor.getBytes(scope_start, scope_end).data())
            candidates = []
            for m in re.finditer(search_re, text):
                start, end = scope_start + m.start(), scope_start + m.end()
                if start == end or not hit_matches(editor.textRange(start, end)):
                    continue
                if service.word_is_attribute(scimoz, start):
                    continue
                if editor.styleAt(start) not in styles:
                    continue
                candidates.append((start, end))
            check(source, candidates, [])

        def check(source, candidates, final):
            """checkOtherScopes: each hit whose definition is the
            variable's own."""
            if generation != self._generation:
                return
            if not candidates:
                finish(final)
                return
            start, end = candidates[0]
            rest_ = candidates[1:]
            style = editor.styleAt(start)
            if source is None or start == range_start or style in STRING_STYLES + COMMENT_STYLES:
                check(source, rest_, final + [(start, end)])
                return

            def on_defns(defns):
                if any(int(d.get("line") or 0) == int(source.get("line") or -1)
                       and (not d.get("path") or not source.get("path") or d["path"] == source["path"])
                       and hit_matches(_defn_name(d)) for d in defns or []):
                    check(source, rest_, final + [(start, end)])
                else:
                    check(source, rest_, final)

            def on_timeout():
                # The comments and plain text codeintel stays silent about.
                if style in COMMENT_STYLES or style in DEFAULT_STYLES:
                    check(source, rest_, final + [(start, end)])
                else:
                    check(source, rest_, final)

            self._with_timeout(self.definitions, editor, end, on_defns, on_timeout)

        def finish(ranges):
            if document_state(editor) != state:
                self.notify(MSG_DOCUMENT_CHANGED % ("Rename-Variable",))
                ranges = []
            elif ranges:
                self.work_with_hits(editor, ranges)
            if done is not None:
                done(ranges)

        self.definitions(editor, range_end, on_source)

    def work_with_hits(self, editor, ranges):
        """workWithHits: tell what changes and select every hit."""
        if len(ranges) == 1:
            message = MSG_ONE_HIT % (editor.lineFromPosition(ranges[0][0]) + 1,)
        else:
            message = MSG_HITS % (len(ranges), editor.lineFromPosition(ranges[0][0]) + 1,
                                  editor.lineFromPosition(ranges[-1][0]) + 1)
        self.notify("Refactoring: " + message)
        start, end = ranges[0]
        editor.setSelection(end, start)
        for start, end in ranges[1:]:
            editor.addSelection(end, start)
        editor.setMainSelection(0)

    # -- Extract Method -------------------------------------------------------
    def extract_method(self, name=None, done=None):
        """goExtractMethod: the selected lines into a new method. name:
        the method's name instead of asking; done(sel_points) at the end
        (for tests)."""
        parts = self.extract_method_parts(spew=True)
        if parts is None:
            return
        editor, service, sel_start, sel_end = parts
        from qtedit.scimoz import SciMoz
        scimoz = SciMoz(editor)
        state = document_state(editor)
        self._generation += 1
        generation = self._generation

        def fail(message):
            self.notify(MSG_EXTRACT_METHOD + message)
            if done is not None:
                done(None)

        try:
            editor.colourise(0, -1)
            sel_start = service.adjust_start_position(scimoz, sel_start)
            sel_end = service.adjust_end_position(scimoz, sel_end)
            if sel_end <= sel_start:
                raise RefactoringError("no code lines in this block")
            words = service.categorize_variables(scimoz, editor, sel_start, sel_end)
        except RefactoringError as ex:
            fail(str(ex))
            return
        line = service.lineStart + 1

        def on_scope(result):
            if generation != self._generation:
                return
            scope, (first, last) = scope_lines(result, line, editor.lineCount())
            try:
                variables = service.find_all_hits(words, first - 1, last, scimoz)
            except RefactoringError as ex:
                fail(str(ex))
                return
            in_vars, out_vars, first_use, possible = categorize(variables)
            possible = sorted(possible.items(), key=lambda kv: kv[1])
            resolve(scope, (first, last), in_vars, out_vars, first_use, possible)

        def resolve(scope, lines, in_vars, out_vars, first_use, possible):
            """filterPossibleGlobals: a name the scan didn't see defined
            but codeintel finds defined before the selection in the same
            scope is passed in."""
            if generation != self._generation:
                return
            if not possible:
                ask(scope, in_vars, out_vars, first_use)
                return
            (name, pos), rest = possible[0], possible[1:]

            def on_defns(defns):
                for defn in defns or []:
                    if _defn_name(defn) != name:
                        continue
                    if defn.get("path") and editor.filepath and defn["path"] != editor.filepath:
                        continue
                    defn_line = int(defn.get("line") or 0)
                    if lines[0] <= defn_line <= service.lineStart and name not in in_vars:
                        in_vars.append(name)
                    break
                resolve(scope, lines, in_vars, out_vars, first_use, rest)

            def on_timeout():
                resolve(scope, lines, in_vars, out_vars, first_use, rest)

            end = pos + len(name.encode("utf-8"))
            self._with_timeout(self.definitions, editor, end, on_defns, on_timeout)

        def ask(scope, in_vars, out_vars, first_use):
            if document_state(editor) != state:
                self.notify(MSG_DOCUMENT_CHANGED % ("Extract-Method",))
                if done is not None:
                    done(None)
                return
            method_name = name if name is not None else dialogs.prompt("New method name:", parent=self.window)
            if not method_name:
                if done is not None:
                    done(None)
                return
            if document_state(editor) != state:
                self.notify(MSG_DOCUMENT_CHANGED % ("Extract-Method",))
                if done is not None:
                    done(None)
                return
            section_line_start = scope["line"] - 1 if scope is not None else 0
            try:
                points = service.extract_method(scimoz, sel_start, sel_end, section_line_start, method_name,
                                                in_vars, out_vars, first_use)
            except RefactoringError as ex:
                fail(str(ex))
                return
            if points:
                editor.gotoPos(points[0])
                editor.scrollCaret()
                editor.setSelection(points[1], points[0])
                ranges = [(points[0], points[1])]
                if len(points) >= 4:
                    ranges.append((points[2], points[3]))
                self.flash(editor, ranges)
            if done is not None:
                done(points)

        self.fetch_symbols(editor, on_scope)

    def flash(self, editor, ranges, index=0, on=True):
        """highlightIntervalsOn/Off: the new code blinks a few times."""
        if index >= len(FLASH_INTERVALS):
            return
        editor.setIndicatorCurrent(FLASH_INDICATOR)
        for start, end in ranges:
            if on:
                editor.indicatorFillRange(start, end - start)
            else:
                editor.indicatorClearRange(start, end - start)
        delay = FLASH_INTERVALS[index][0 if on else 1]
        QTimer.singleShot(delay, editor, lambda: self.flash(editor, ranges, index + (0 if on else 1), not on))

    # -- Rename Class Member --------------------------------------------------
    def rename_class_member(self):
        """goRenameClassMember: files saved, the definition looked up,
        then the Rename Class Member dialog."""
        parts = self.rename_member_parts(spew=True)
        if parts is None:
            return
        editor, service, _styles = parts
        dirty = [e for e in self._file_editors() if e.filepath and e.modify()]
        if dirty:
            answer = dialogs.custom_buttons(
                self.prefs, "The following files need to be saved before we can refactor your files:",
                ["Save and Continue", "Cancel"], "Save and Continue",
                text="\n".join(e.filepath for e in dirty), parent=self.window)
            if answer != "Save and Continue":
                return
            save = getattr(self.window, "_save_editor", None)
            for view in dirty:
                if save is not None and not save(view):
                    return
        current_pos = editor.currentPos()
        range_start, range_end = self._ranges(editor, current_pos)
        search_text = editor.textRange(range_start, range_end)
        self.rename_dialogs = [d for d in self.rename_dialogs if d.isVisible()]
        if self.rename_dialogs:
            if dialogs.yes_no(self.prefs, MSG_CLOSE_RENAME, "No", title=MSG_RENAME_IN_PROGRESS,
                              parent=self.window) != "Yes":
                return
            self.close_dialogs()

        def open_dialog(defns):
            defn = next((d for d in defns or [] if _defn_name(d) == search_text.lstrip("$")), None)
            if defn is None and defns:
                defn = defns[0]
            self.open_rename_dialog(editor, search_text, defn, service)

        self._with_timeout(self.definitions, editor, range_end, open_dialog, lambda: open_dialog(None),
                           RENAME_MEMBER_TIMEOUT_MS)

    def open_rename_dialog(self, editor, search_text, defn, service):
        from qtedit.refactoring.rename_member import RenameClassMemberDialog
        dialog = RenameClassMemberDialog(self, editor, search_text, defn, service)
        self.rename_dialogs.append(dialog)
        dialog.show()
        dialog.raise_()
        return dialog

    def track(self, dialog):
        self.rename_dialogs = [d for d in self.rename_dialogs if d.isVisible()] + [dialog]

    def close_dialogs(self):
        for dialog in list(self.rename_dialogs):
            dialog.close()
        self.rename_dialogs = []

    def _file_editors(self):
        editors = getattr(self.window, "_file_editors", None)
        return editors() if editors is not None else []

    def editor_for(self, path):
        for editor in self._file_editors():
            if editor.filepath == path:
                return editor
        return None


__all__ = ["RefactoringController", "categorize", "scope_lines", "styled_text"]

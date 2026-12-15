"""Variable highlighting: ko.codeintel.highlightVariable (codeintel.p.js).

The word at the caret is marked everywhere it occurs as the same
variable (the tag-match indicator). Automatic highlighting (a click, or
typing with codeintel_highlight_variables_auto_keyboard) only takes
words in a variable style and at least min_auto_length long, and with
codeintel_highlight_variables_use_scope only the hits whose definition
is the word's own, inside its scope. cmd_findHighlightVariableManual
takes any word, in comments too.

Positions are Scintilla byte positions; styles are qtedit's common
style numbers (identifiers 19, variables 8).
"""
import re

INDICATOR = 29  # DECORATOR_TAG_MATCH_HIGHLIGHT
VARIABLE_STYLES = frozenset((8, 19))
REASONS = ("mouse", "keyboard", "manual")
_DEFN_ATTRS = ("lang", "path", "blobname", "lpath", "name", "line", "ilk",
               "citdl", "doc", "signature", "attributes", "returns")
_IDENT_RE = re.compile(r"\w", re.UNICODE)


def same_definition(a, b):
    """codeintel2 Definition.equals."""
    return all(a.get(attr) == b.get(attr) for attr in _DEFN_ATTRS)


def _is_ident_text(text):
    return all(_IDENT_RE.match(c) or ord(c) > 0x80 for c in text)


def clear(ed):
    ed.setIndicatorCurrent(INDICATOR)
    ed.indicatorClearRange(0, ed.length())


class VariableHighlighter:
    """One per editor. `defns_at(pos, callback)` looks up the
    definitions at byte `pos` (callback(defns)); `scoped()` says whether
    codeintel can do that for this buffer."""

    def __init__(self, ed, defns_at=None, scoped=lambda: False):
        self.ed = ed
        self.defns_at = defns_at
        self.scoped = scoped
        self._generation = 0

    def _text(self, start, end):
        return bytes(self.ed.textRange(start, end)).decode("utf-8", "replace")

    def _styles(self, start, end):
        return [self.ed.styleAt(p) for p in range(start, end)]

    def highlight(self, reason="manual"):
        """True when highlighting started (hits come in later when they
        need definitions)."""
        ed = self.ed
        self._generation += 1
        generation = self._generation
        if ed.selections() > 1:
            return False
        if reason not in REASONS:
            reason = "manual"
        prefs = ed.prefs
        caret = ed.currentPos()
        range_start = ed.wordStartPosition(caret, True)
        range_end = ed.wordEndPosition(caret, True)
        sel_start, sel_end = ed.selectionStart(), ed.selectionEnd()
        if sel_start != sel_end and (sel_start != range_start or sel_end != range_end):
            return False  # a selection that isn't the word
        if range_start >= range_end:
            return False
        if reason != "manual":
            if (ed.indicatorStart(INDICATOR, range_start) == range_start
                    and ed.indicatorEnd(INDICATOR, range_start) == range_end
                    and ed.indicatorValueAt(INDICATOR, range_start)):
                return False  # already highlighted
            if any(s not in VARIABLE_STYLES for s in self._styles(range_start, range_end)):
                return False
        match_prefix = (reason == "keyboard" and sel_start == range_end
                        and bool(prefs.get("codeintel_highlight_variables_match_prefix")))
        if reason != "manual":
            min_length = prefs.get("codeintel_highlight_variables_min_auto_length")
            if range_end - range_start < (3 if min_length is None else int(min_length)):
                return False
        search = bytes(ed.textRange(range_start, range_end))
        use_scopes = (reason != "manual" and bool(prefs.get("codeintel_highlight_variables_use_scope"))
                      and self.defns_at is not None and self.scoped())

        if use_scopes and not match_prefix:
            word = search.decode("utf-8", "replace")

            def on_source(defns):
                if generation == self._generation:
                    sources = [d for d in defns if d.get("name") == word]
                    self._search(generation, reason, search, match_prefix, use_scopes, sources)
            self.defns_at(range_end, on_source)
        else:
            self._search(generation, reason, search, match_prefix, use_scopes, [])
        return True

    def _search(self, generation, reason, search, match_prefix, use_scopes, sources):
        ed = self.ed
        start_pos, end_pos = 0, ed.length()
        if sources and sources[0].get("scopestart") and sources[0]["scopestart"] > 0:
            defn = sources[0]
            start_pos = ed.positionFromLine(defn["scopestart"] - 1)
            end_pos = ed.positionFromLine(defn["scopeend"]) if defn.get("scopeend") else -1
            if end_pos <= 0:
                end_pos = ed.length()
        ed.colourise(0, end_pos)
        text = bytes(ed.textRange(start_pos, end_pos))
        ranges, queued = [], []

        def paint():
            if generation != self._generation:
                return
            clear(ed)
            ed.setIndicatorCurrent(INDICATOR)
            ed.setIndicatorValue(1)
            for start, length in ranges:
                ed.indicatorFillRange(start, length)

        def check_next():
            """One definition lookup at a time: the codeintel driver drops
            a trg-from-pos for a file when a newer one is waiting."""
            if generation != self._generation:
                return
            if not queued:
                paint()
                return
            start, end = queued.pop(0)

            def on_defns(defns):
                if any(same_definition(s, d) for s in sources for d in defns):
                    ranges.append((start, end - start))
                check_next()
            self.defns_at(end, on_defns)

        def accept(start, end):
            if not match_prefix and use_scopes and sources:
                queued.append((start, end))
                return
            if start > 0 and _is_ident_text(self._text(ed.positionBefore(start), ed.positionAfter(start))):
                return
            if (not match_prefix and end < ed.length()
                    and _is_ident_text(self._text(ed.positionBefore(end), ed.positionAfter(end)))):
                return
            ranges.append((start, end - start))

        index = text.find(search)
        while index >= 0 and search:
            start = start_pos + index
            end = start + len(search)
            index = text.find(search, index + len(search))
            if match_prefix:
                if start > 0 and ed.styleAt(ed.positionBefore(start)) in VARIABLE_STYLES:
                    continue
                if any(s not in VARIABLE_STYLES for s in self._styles(start, end)):
                    continue
            elif reason != "manual":
                if start > 0 and ed.styleAt(start) == ed.styleAt(ed.positionBefore(start)):
                    continue  # doesn't start a style run
                if end > 0 and ed.styleAt(ed.positionBefore(end)) == ed.styleAt(end):
                    continue  # doesn't end one
                if any(s not in VARIABLE_STYLES for s in self._styles(start, end)):
                    continue
            accept(start, end)
        check_next()

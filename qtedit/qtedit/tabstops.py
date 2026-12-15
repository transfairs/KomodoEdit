"""Komodo's tabstops: snippet and template "live text" with fields the
Tab key visits, and linked fields that copy what is typed into the first.

Ported from Komodo 12.10 src/chrome/komodo/content/library/tabstops.js
(the parser, insertLiveText, moveToNextTabstop, updateLinkedBackrefs and
the Backspace/Delete/undo hooks), with the onModified dispatch of
views-buffer.p.xml and koDocument's tabstop insertion table, which here
lives on the editor (ed.tabstop_table, None when there is none).

Grammar:
    LiveText ::= (Text | Tabstop | Soft)*
    Tabstop  ::= '[[%tabstop' (\\d+ (':' Text)? ']]' | ':' Text ']]'
                 | ':' LiveText ']]' | ']]')
    Soft     ::= '[[%soft:' Text ']]'

Positions and lengths are Scintilla's (UTF-8 bytes); the parser works on
str. Komodo's undo grouping while in a linked set is kept, guarded so
the group is never ended twice.
"""
import logging
import re
from dataclasses import dataclass, field

from PySide6.QtCore import QTimer
from pyside6_scintilla import Scintilla

log = logging.getLogger(__name__)

SOFT_CHAR = 17  # koILintResult.DECORATOR_SOFT_CHAR
TSZW = 19  # zero-width
TSC = 20  # current
TSCZW = 21  # current, zero-width
TS1, TS2, TS3, TS4, TS5 = 22, 23, 24, 25, 26
TS_BITMASK = 0x07f80000
LINKED_TABSTOP_BITMASK = (1 << TSC) | (1 << TSCZW)

TARGET_START = "[[%tabstop"
TARGET_END = "]]"
SOFT_CHAR_START = "[[%soft:"
_TABSTOP_RE = re.compile(r"\[\[%tabstop[\d:]")
_DROPPED_MARKERS = "!@#_currentPos!@#_anchor"

_MOD = Scintilla.ModificationFlags
_INSERT, _DELETE, _BEFORE_DELETE = int(_MOD.InsertText), int(_MOD.DeleteText), int(_MOD.BeforeDelete)
_USER, _UNDO = int(_MOD.User), int(_MOD.Undo)


def text_has_tabstops(text):
    return bool(_TABSTOP_RE.search(text))


class LiveTextParserError(Exception):
    def __init__(self, message, snippet=""):
        super().__init__(message)
        self.message = message
        self.snippet = snippet


@dataclass
class InsertionNode:
    """TabstopInsertionNode: one entry of the order Tab visits fields in."""
    indicator: int
    is_backref: bool = False
    backref_number: int = None
    is_anchor: bool = False


@dataclass
class Plain:
    text: str


@dataclass
class SoftChars:
    text: str
    indicator: int = SOFT_CHAR


@dataclass
class Empty:
    indicator: int = TSZW


@dataclass
class Field:
    """LiveTextTabstopText, ...BackrefDef and ...BackrefUse: text under
    an indicator (or an empty indicator when there is no text)."""
    indicator: int
    text: str
    backref: int = None


@dataclass
class Nested:
    indicator: int
    nodes: list = field(default_factory=list)
    # On the root only:
    backrefs: dict = field(default_factory=dict)
    insertion_table: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def parse(live_text):
    """parseLiveText: the tree insert() takes. Raises LiveTextParserError."""
    return _Parser(live_text).parse()


class _Parser:
    def __init__(self, text):
        self.text = text
        self.idx = 0
        self.lim = len(text)
        # Two touching or nested regions must not share an indicator, or
        # Scintilla sees one region.
        self.avail = [TS5, TS4, TS3, TS2, TS1]
        self.last_in_use = None
        self.nested_in_use = []
        self.ending_in_use = []
        self.backrefs = {}
        self.table = []
        self.warnings = []

    def parse(self):
        root = Nested(-1)
        self._nested(root)
        root.backrefs = self.backrefs
        root.insertion_table = self.table
        root.warnings = self.warnings
        return root

    def _nested(self, parent, inner=False):
        while self.idx < self.lim:
            if inner and self.text.startswith(TARGET_END, self.idx):
                self.idx += len(TARGET_END)
                if self.last_in_use:
                    self.ending_in_use.append(self.last_in_use)
                    self.last_in_use = None
                return
            if self.text.startswith(TARGET_START, self.idx):
                node = self._tabstop()
            elif self.text.startswith(SOFT_CHAR_START, self.idx):
                node = self._soft()
            else:
                node = self._text_block(inner)
                self._release()
            parent.nodes.append(node)
        if inner:
            self._error(TARGET_END, "Parsing error")

    def _error(self, expecting, reason):
        snippet, idx = self.text, self.idx
        dropped = snippet.find(_DROPPED_MARKERS)
        if dropped >= 0:
            if idx > dropped:
                idx -= len(_DROPPED_MARKERS)
            snippet = snippet[:dropped] + snippet[dropped + len(_DROPPED_MARKERS):]
        line = snippet[:idx].count("\n") + 1
        raise LiveTextParserError(
            f"Snippet parsing error: {reason}:  expecting {expecting} at line {line}:", snippet)

    def _take_indicator(self):
        if not self.avail:
            raise LiveTextParserError("The snippet is too complex: ", self.text)
        return self.avail.pop()

    def _release(self):
        if self.last_in_use:
            self.avail.append(self.last_in_use)
            self.last_in_use = None
        while self.ending_in_use:
            self.avail.append(self.ending_in_use.pop())

    def _shuffle(self, indicator):
        self._release()
        self.last_in_use = indicator

    def _text_block(self, inner):
        target = self.text.find(TARGET_START, self.idx)
        soft = self.text.find(SOFT_CHAR_START, self.idx)
        end = self.text.find(TARGET_END, self.idx) if inner else -1
        if soft != -1 and (target == -1 or soft < target) and (end == -1 or soft < end):
            stop = soft
        else:
            stops = [p for p in (target, end) if p != -1]
            stop = min(stops) if stops else self.lim
        text = self.text[self.idx:stop]
        self.idx = stop
        return Plain(text)

    def _name_sequence(self):
        """_parseTabstopNameSequence: up to "]]", with "\\]" and "\\\\"
        escaping a bracket and a backslash."""
        parts = []
        prev = self.idx
        while self.idx < self.lim:
            p1 = self.text.find("\\", self.idx)
            p2 = self.text.find(TARGET_END, self.idx)
            if p1 == -1:
                if p2 == -1:
                    self._error(TARGET_END, "Parsing error")
                parts.append(self.text[prev:p2])
                self.idx = p2 + len(TARGET_END)
                return "".join(parts)
            if p1 < p2 or p2 == -1:
                if self.text[p1 + 1:p1 + 2] in ("]", "\\"):
                    parts.append(self.text[prev:p1])
                    prev = self.idx = p1 + 1
            else:
                parts.append(self.text[prev:p2])
                self.idx = p2 + len(TARGET_END)
                return "".join(parts)
            self.idx += 1
        return "".join(parts)

    def _tabstop(self):
        self.idx += len(TARGET_START)
        rest = self.text[self.idx:]
        if rest.startswith(TARGET_END):
            self.idx += len(TARGET_END)
            self.table.append(InsertionNode(TSZW))
            return Empty()
        m = re.match(r"\d+", rest)
        if m:
            # Numbered tabstops don't contain nested content.
            number = int(m.group())
            self.idx += len(m.group())
            have = number in self.backrefs
            if self.text[self.idx:self.idx + 1] == ":":
                self.idx += 1
                text = self._name_sequence()
                if not have:
                    self.backrefs[number] = text
                elif text != self.backrefs[number]:
                    self.warnings.append(
                        f"Tabstop back-reference #{number} has default text {self.backrefs[number]}, "
                        f"supplied value of <{text}> will be ignored.\n")
                    text = self.backrefs[number]
            else:
                text = self.backrefs.setdefault(number, "")
                if not self.text.startswith(TARGET_END, self.idx):
                    self._error(TARGET_END, "Parsing error")
                self.idx += len(TARGET_END)
            if text:
                indicator = self._take_indicator()
                self._shuffle(indicator)
            else:
                indicator = TSZW
            self.table.append(InsertionNode(indicator, True, number, not have))
            return Field(indicator, text, number)
        if rest.startswith(":"):
            self.idx += 1
            target = rest.find(TARGET_START)
            soft = rest.find(SOFT_CHAR_START)
            end = rest.find(TARGET_END)
            if end == -1:
                self._error(TARGET_END, "Parsing error")
            if (target == -1 or end < target) and (soft == -1 or end < soft):
                text = self._name_sequence()
                if not text:
                    self.table.append(InsertionNode(TSZW))
                    return Empty()
                indicator = self._take_indicator()
                self._shuffle(indicator)
                self.table.append(InsertionNode(indicator))
                return Field(indicator, text)
            indicator = self._take_indicator()
            self.nested_in_use.append(indicator)
            if self.last_in_use:
                self.avail.append(self.last_in_use)
                self.last_in_use = None
            self.table.append(InsertionNode(indicator))
            node = Nested(indicator)
            self._nested(node, inner=True)
            self.last_in_use = self.nested_in_use.pop()
            return node
        self._error("a numeric sequence or ':'", "Parsing error")

    def _soft(self):
        self.idx += len(SOFT_CHAR_START)
        # Searching from idx + 1 lets "[[%soft:]]]" give a soft "]".
        end = self.text.find("]]", self.idx + 1)
        if end == -1:
            self._error("']]'", "Expected ']]'")
        chars = self.text[self.idx:end]
        self.idx = end + 2
        return SoftChars(chars)


# ---- insertion

def _blen(text):
    return len(text.encode("utf-8"))


def _text(ed, start, end):
    return bytes(ed.textRange(start, end)).decode("utf-8", "replace") if end > start else ""


def _fill(ed, indicator, start, length):
    if length > 0:
        ed.setIndicatorCurrent(indicator)
        ed.indicatorFillRange(start, length)


def _clear(ed, indicator, start, length):
    if length > 0:
        ed.setIndicatorCurrent(indicator)
        ed.indicatorClearRange(start, length)


def insert(ed, pos, tree):
    """insertLiveText: the tree's text at `pos`, with its indicators.
    Returns the number of bytes inserted."""
    return _insert_parts(ed, pos, tree.nodes)


def _insert_parts(ed, pos, nodes):
    # Backwards, so empty indicators land right and pos never moves.
    return sum(_insert_node(ed, pos, node) for node in reversed(nodes))


def _insert_node(ed, pos, node):
    if isinstance(node, Plain):
        if node.text:
            ed.insertText(pos, node.text)
        return _blen(node.text)
    if isinstance(node, SoftChars):
        ed.insertText(pos, node.text)
        _fill(ed, node.indicator, pos, _blen(node.text))
        return _blen(node.text)
    if isinstance(node, Nested):
        length = _insert_parts(ed, pos, node.nodes)
        _fill(ed, node.indicator, pos, length)
        return length
    if isinstance(node, Empty) or not node.text:
        return insert_empty_indicator(ed, pos, node.indicator)
    ed.insertText(pos, node.text)
    _fill(ed, node.indicator, pos, _blen(node.text))
    return _blen(node.text)


def insert_empty_indicator(ed, pos, indicator):
    """An empty field marks the character after it (a newline is added
    at the end of the buffer). Returns the bytes inserted."""
    if pos == ed.length():
        eol = ("\r\n", "\r", "\n")[ed.eOLMode()] if 0 <= ed.eOLMode() <= 2 else "\n"
        ed.insertText(pos, eol)
        length = inserted = len(eol)
    else:
        inserted = 0
        length = ed.positionAfter(pos) - pos
    _fill(ed, indicator, pos, length)
    return inserted


def set_table(ed, tree):
    """koDocument.setTabstopInsertionTable (a copy: navigation consumes it)."""
    ed.tabstop_table = list(tree.insertion_table) or None


# ---- navigation

def find_by_indicator(ed, indicator, start):
    start = max(0, start)
    spos = ed.indicatorStart(indicator, start)
    epos = ed.indicatorEnd(indicator, spos)
    if ed.indicatorValueAt(indicator, spos):
        return spos, epos
    spos = ed.indicatorStart(indicator, epos)
    if ed.indicatorValueAt(indicator, spos):
        return spos, ed.indicatorEnd(indicator, spos)
    return -1, -1


def _contains_active_link(ed, indicator):
    end = ed.indicatorEnd(indicator, 0)
    return end != 0 and end != ed.length()


def _has_other_links(table, number, idx):
    return any(ts.is_backref and ts.backref_number == number for ts in table[idx:])


def _use_indicator(ed, indicator, spos, epos, is_backref=False):
    current = min(ed.currentPos(), ed.anchor())
    if spos > current:
        # Harden soft characters skipped over (the one before the field
        # may stay soft).
        prev = ed.positionBefore(current)
        _clear(ed, SOFT_CHAR, prev, ed.positionBefore(spos) - prev)
    _clear(ed, indicator, spos, epos - spos)
    if is_backref:
        new = TSCZW if indicator == TSZW else TSC
        _fill(ed, new, spos, epos - spos)
        if new == TSC:
            with _changing(ed):
                insert_empty_indicator(ed, epos, TSCZW)


def move_to_next(ed):
    """moveToNextTabstop: select the next field (and link the copies of a
    backref). False when there is none and Tab is still to be handled."""
    table = getattr(ed, "tabstop_table", None)
    if table is None:
        return False
    contains_links = _contains_active_link(ed, TSCZW)
    if contains_links:
        clear_linked(ed)
    if not table:
        ed.tabstop_table = None
        # Move off the last field's selection.
        if ed.selectionStart() < ed.selectionEnd():
            ed.setSelectionStart(ed.selectionEnd())
        return contains_links
    starting = spos = 0
    final_spos = final_epos = -1
    saw_backref0 = False
    ts = None
    idx = 0
    lim = len(table)
    while idx < lim:
        ts = table[idx]
        if ts.is_backref:
            if ts.backref_number == 0:
                # Backref #0 is visited last.
                saw_backref0 = True
                if idx == 0:
                    starting = 0
                spos, epos = find_by_indicator(ed, ts.indicator, starting)
                if spos == -1:
                    log.error("moveToNextTabstop: no indicator %s after %s", ts.indicator, starting)
                    idx += 1
                    continue
                starting = epos
                idx += 1
                continue
            break
        del table[idx]
        spos, epos = find_by_indicator(ed, ts.indicator, starting)
        if spos == -1:
            log.error("moveToNextTabstop: no indicator %s after %s", ts.indicator, starting)
            return False
        _use_indicator(ed, ts.indicator, spos, epos)
        ed.setSel(spos, spos if ts.indicator == TSZW else epos)
        ed.scrollCaret()
        return True
    if idx == lim and saw_backref0:
        idx = 0
        ts = table[idx]
        spos = 0
    if ts is None or not ts.is_backref:
        log.error("moveToNextTabstop: expected a backref at %s", idx)
        return False
    number = ts.backref_number
    has_other = _has_other_links(table, number, idx + 1)
    last_point = {}  # nested regions: where to resume per indicator
    linked = False
    lim = len(table)
    while idx < lim:
        ts = table[idx]
        indicator = ts.indicator
        last_point.setdefault(indicator, spos)
        starting = last_point[indicator]
        spos, epos = find_by_indicator(ed, indicator, starting)
        if final_spos == -1:
            final_spos, final_epos = spos, (spos if indicator == TSZW else epos)
        if spos == -1:
            log.error("moveToNextTabstop: no indicator %s after %s", indicator, starting)
            idx += 1
            continue
        last_point[indicator] = epos
        if ts.backref_number == number:
            _use_indicator(ed, indicator, spos, epos, has_other)
            del table[idx]
            if not has_other:
                break
            linked = True
            lim -= 1
        else:
            idx += 1
    if final_spos != -1:
        ed.setSel(final_spos, final_epos)
        ed.scrollCaret()
    if linked:
        ed.in_linked_tabstop = True
        if not getattr(ed, "_tabstop_undo_open", False):
            ed.beginUndoAction()
            ed._tabstop_undo_open = True
    return True


def visible_tabstop_in_sight(ed, selection_end):
    """koLanguageCommandHandler._visible_tabstop_in_sight."""
    return any(ed.indicatorEnd(ts, selection_end) for ts in range(TS1, TS5 + 1))


def _end_undo(ed):
    if getattr(ed, "_tabstop_undo_open", False):
        ed._tabstop_undo_open = False
        ed.endUndoAction()


def check_for_obsolete(ed):
    """checkForObsoleteTabstops (on caret moves): leaving the linked
    fields ends their undo group."""
    if getattr(ed, "_tabstop_undo_open", False) and \
            not ed.indicatorAllOnFor(ed.selectionStart()) & TS_BITMASK:
        _end_undo(ed)


def clear_linked(ed):
    """clearLinkedTabstops."""
    if getattr(ed, "in_linked_tabstop", False):
        _end_undo(ed)
        ed.in_linked_tabstop = False
        _clear(ed, TSC, 0, ed.length())
        _clear(ed, TSCZW, 0, ed.length())


def clear_info(ed):
    """clearTabstopInfo: no more fields (Escape, a new snippet)."""
    if _contains_active_link(ed, TSCZW) or _contains_active_link(ed, TSC):
        clear_linked(ed)
    ed.tabstop_table = None
    length = ed.length()
    for indicator in range(TSZW, TS5 + 1):
        _clear(ed, indicator, 0, length)


# ---- keeping linked fields in step

class _changing:
    """ko.views.wrapScintillaChange: our own edits aren't handled again."""

    def __init__(self, ed):
        self.ed = ed

    def __enter__(self):
        self.prev = getattr(self.ed, "_tabstop_changing", False)
        self.ed._tabstop_changing = True

    def __exit__(self, *exc):
        self.ed._tabstop_changing = self.prev


def handle_backspace(ed):
    """Backspacing out of the front of a linked field unlinks them, or
    it would be unclear what to copy."""
    if ed.selectionStart() < ed.selectionEnd():
        return
    pos = ed.currentPos()
    if pos > 0 and ed.indicatorAllOnFor(pos) & LINKED_TABSTOP_BITMASK and \
            not ed.indicatorAllOnFor(ed.positionBefore(pos)) & LINKED_TABSTOP_BITMASK:
        clear_linked(ed)


def handle_delete(ed):
    """Deleting the end marker of a linked field unlinks them."""
    if ed.selectionStart() < ed.selectionEnd():
        return
    if ed.indicatorAllOnFor(ed.currentPos()) & (1 << TSCZW):
        clear_linked(ed)


def on_modified(ed, mod_type, position, length, text):
    """views-buffer onModified's tabstop part."""
    if getattr(ed, "tabstop_table", None) is None or getattr(ed, "_tabstop_changing", False):
        return
    if not mod_type & (_INSERT | _DELETE | _BEFORE_DELETE) or not mod_type & (_USER | _UNDO):
        return
    if mod_type & _USER:
        kind = mod_type & (_BEFORE_DELETE | _INSERT | _DELETE)
        unicode_text = bytes(text or b"").decode("utf-8", "replace")
        if kind == _BEFORE_DELETE:
            # Before events can't modify the buffer: run now.
            _remove_before_delete(ed, position, position + length)
        elif kind == _INSERT and at_empty_linked_tabstop(ed, position, length):
            QTimer.singleShot(0, lambda: _deferred(ed, force_update_zero_width_links,
                                                   position, unicode_text, length))
        else:
            QTimer.singleShot(0, lambda: _deferred(ed, update_linked_backrefs,
                                                   kind, position, unicode_text, length))
    elif mod_type & _DELETE:
        # An undo that deletes text: moved out of a field?
        if getattr(ed, "in_linked_tabstop", False) and not _contains_active_link(ed, TSC):
            QTimer.singleShot(0, lambda: _deferred(ed, clear_linked))


def _deferred(ed, func, *args):
    try:
        with _changing(ed):
            func(ed, *args)
    except RuntimeError:
        pass  # the editor is gone


def update_linked_backrefs(ed, kind, position, unicode_text, utf8_length):
    """updateLinkedBackrefs: a change to the current field goes to its
    linked copies."""
    if kind == _BEFORE_DELETE:
        _remove_before_delete(ed, position, position + utf8_length)
    elif kind == _DELETE:
        if position > 0 and ed.indicatorValueAt(TSC, position - 1):
            prev = ed.positionBefore(position)
            spos, epos = ed.indicatorStart(TSC, prev), ed.indicatorEnd(TSC, prev)
            _update_all_hits(ed, position + (epos - spos), TSC, _text(ed, spos, epos), epos - spos)
        elif ed.indicatorValueAt(TSC, position) and ed.indicatorStart(TSC, position) == position:
            spos, epos = position, ed.indicatorEnd(TSC, position)
            _update_all_hits(ed, epos, TSC, _text(ed, spos, epos), epos - spos)
        elif ed.indicatorValueAt(TSCZW, position):
            _clear_all_current_hits(ed, position)
    elif kind == _INSERT:
        prev = ed.positionBefore(position) if position > 0 else -1
        if prev >= 0 and ed.indicatorValueAt(TSC, prev):
            spos, epos = ed.indicatorStart(TSC, prev), ed.indicatorEnd(TSC, prev)
            current = _text(ed, spos, epos)
            count = epos - spos
            if not ed.indicatorValueAt(TSC, position):
                # Typed at the right edge of the field.
                count += utf8_length
                current += unicode_text
                _fill(ed, TSC, spos, count)
            _update_all_hits(ed, spos + count, TSC, current, count)
        elif ed.indicatorValueAt(TSC, position):
            # Inside, or at the left of the field.
            spos, epos = ed.indicatorStart(TSC, position), ed.indicatorEnd(TSC, position)
            current = unicode_text + _text(ed, spos, epos)
            start = position - utf8_length
            _fill(ed, TSC, start, epos - start)
            _update_all_hits(ed, start, TSC, current, epos - start)
        elif ed.indicatorValueAt(TSC, position + utf8_length):
            # At the start of the field.
            at = position + utf8_length
            spos, epos = ed.indicatorStart(TSC, at), ed.indicatorEnd(TSC, at)
            current = unicode_text + _text(ed, spos, epos)
            _fill(ed, TSC, position, epos - position)
            _update_all_hits(ed, epos, TSC, current, utf8_length + epos - spos)
        elif ed.indicatorValueAt(TSCZW, position + utf8_length):
            _fill(ed, TSC, position, utf8_length)
            _update_all_zero_width_hits(ed, ed.indicatorEnd(TSCZW, position + utf8_length),
                                        unicode_text, utf8_length)


def at_empty_linked_tabstop(ed, position, utf8_length):
    """The first text typed into an empty linked field?"""
    if not ed.indicatorValueAt(TSCZW, position + utf8_length):
        return False
    return position == 0 or not ed.indicatorValueAt(TSC, ed.positionBefore(position))


def force_update_zero_width_links(ed, position, unicode_text, utf8_length):
    """forceUpdateAllZeroWidthLinks: by the time this runs more may have
    been typed; copy all of it."""
    if ed.indicatorValueAt(TSC, position):
        update_linked_backrefs(ed, _INSERT, position, unicode_text, utf8_length)
        return
    marker = ed.indicatorStart(TSCZW, ed.indicatorEnd(TSCZW, position))
    _fill(ed, TSC, position, marker - position)
    new_text = _text(ed, ed.indicatorStart(TSC, position), ed.indicatorEnd(TSC, position))
    _update_all_zero_width_hits(ed, ed.indicatorEnd(TSCZW, marker), new_text, _blen(new_text))


def _replace(ed, start, end, text):
    ed.setTargetRange(start, end)
    ed.replaceTarget(_blen(text), text)


def _update_all_hits(ed, position, indicator, new_text, new_length):
    spos = position
    length = ed.length()
    while spos < length:
        spos, epos = find_by_indicator(ed, indicator, spos)
        if spos == -1:
            break
        following = prev = 0
        if spos > 0:
            following = ed.indicatorAllOnFor(spos)
            prev = ed.indicatorAllOnFor(ed.positionBefore(spos))
        _replace(ed, spos, epos, new_text)
        _fill(ed, indicator, spos, new_length)
        if spos > 0:
            _restore_dropped(ed, following, prev, spos, new_length)
        length += spos - epos + new_length
        spos += new_length


def _update_all_zero_width_hits(ed, position, new_text, new_length):
    spos = position
    length = ed.length()
    while spos < length:
        spos, epos = find_by_indicator(ed, TSCZW, spos)
        if spos == -1:
            break
        prev = following = 0
        if spos > 0 and ed.indicatorValueAt(TSC, spos - 1):
            prev_s, prev_e = find_by_indicator(ed, TSC, spos - 1)
            if prev_e > 0:
                following = ed.indicatorAllOnFor(prev_s)
                prev = ed.indicatorAllOnFor(ed.positionBefore(prev_s))
            _replace(ed, prev_s, prev_e, "")
            length -= prev_e - prev_s
            spos -= prev_e - prev_s
        elif spos > 0:
            following = ed.indicatorAllOnFor(spos)
            prev = ed.indicatorAllOnFor(ed.positionBefore(spos))
        _replace(ed, spos, spos, new_text)
        _fill(ed, TSC, spos, new_length)
        _restore_dropped(ed, following, prev, spos, new_length)
        length += new_length
        spos = epos + new_length + 1


def _restore_dropped(ed, following, prev, pos, length):
    """Text added at the front of a region doesn't get its indicators."""
    needed = (following & ~prev) & TS_BITMASK
    indicator = 0
    while needed:
        if needed & 1:
            _fill(ed, indicator, pos, length)
        needed >>= 1
        indicator += 1


def _remove_before_delete(ed, start, end):
    """_removeIndicatorsBeforeDelete: fields about to be deleted leave
    the table."""
    table = getattr(ed, "tabstop_table", None)
    if not table:
        return
    idx = 0
    starting = 0
    while idx < len(table):
        ts = table[idx]
        spos, epos = find_by_indicator(ed, ts.indicator, starting)
        if 0 <= spos < end and epos >= start:
            _clear(ed, ts.indicator, spos, epos - spos)
            del table[idx]
            if not table:
                break
        elif spos >= end:
            break
        else:
            idx += 1
        # Two indicators can start at the same spot.
        starting = spos


def _clear_all_current_hits(ed, position):
    spos = position
    length = ed.length()
    while spos < length:
        spos, epos = find_by_indicator(ed, TSC, spos)
        if spos == -1:
            break
        _replace(ed, spos, epos, "")
        length -= epos - spos
        epos = spos

"""The breakpoints of all files, as Komodo's breakpoint manager kept
them: enabled or disabled, with an optional condition and hit count.
Exception breakpoints (Komodo's "Exception" breakpoint type) belong to
no file: they name an exception class ("*" for every exception) and
optionally the language they are for.

Lines are 1-based. In an open editor every breakpoint is a Scintilla
marker, so it moves with the text; the line is read back from the marker
when the buffer's line count changes. They are saved to breakpoints.json
in the profile, keyed by file, so they come back with the file.
"""

import json
import os
from dataclasses import asdict, dataclass

from PySide6.QtCore import QObject, Signal

from qtedit.debugger.base import HIT_CONDITIONS

FILENAME = "breakpoints.json"
VERSION = 2
LINE = "line"
EXCEPTION = "exception"
ALL_EXCEPTIONS = "*"
EXCEPTIONS_PATH = ""  # what `changed` emits for exception breakpoints


@dataclass
class Breakpoint:
    path: str
    line: int  # 1-based
    enabled: bool = True
    condition: str = ""
    hit_value: int = 0  # 0: break on every hit
    hit_condition: str = ">="
    type: str = LINE
    exception: str = ""  # EXCEPTION: the class name, or ALL_EXCEPTIONS
    language: str = ""  # EXCEPTION: the debugger language, "" for all

    @property
    def is_exception(self):
        return self.type == EXCEPTION

    def describe(self):
        """The Breakpoints tab's first column."""
        if self.is_exception:
            name = "All exceptions" if self.exception == ALL_EXCEPTIONS else self.exception
            return f"{name} ({self.language})" if self.language else name
        return f"{os.path.basename(self.path)}, line {self.line}"

    @property
    def is_conditional(self):
        return bool(self.condition or self.hit_value)

    def describe_hits(self):
        if not self.hit_value:
            return ""
        return {">=": "break when hit count >= {}", "==": "break when hit count == {}",
                "%": "break when hit count is a multiple of {}"}.get(
                    self.hit_condition, "{}").format(self.hit_value)


def load(store_path):
    """[Breakpoint] from the store. The first format (breakpoint lists
    with 0-based lines and an ignore count, keyed by path) is read too."""
    try:
        with open(store_path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    result = []
    if isinstance(data, dict) and data.get("version") == VERSION:
        for entry in data.get("breakpoints", []):
            try:
                bp = Breakpoint(**{k: v for k, v in entry.items()
                                   if k in Breakpoint.__dataclass_fields__})
            except TypeError:
                continue
            if bp.hit_condition not in HIT_CONDITIONS:
                bp.hit_condition = ">="
            if bp.type not in (LINE, EXCEPTION) or (bp.is_exception and not bp.exception):
                continue
            result.append(bp)
    elif isinstance(data, dict):
        for path, entries in data.items():
            for entry in entries if isinstance(entries, list) else []:
                try:
                    ignore = int(entry.get("ignore_count") or 0)
                    result.append(Breakpoint(path, int(entry["line"]) + 1,
                                             condition=entry.get("condition") or "",
                                             hit_value=ignore + 1 if ignore else 0))
                except (KeyError, TypeError, ValueError):
                    continue
    return result


def save(store_path, breakpoints):
    os.makedirs(os.path.dirname(store_path), exist_ok=True)
    data = {"version": VERSION, "breakpoints": [asdict(bp) for bp in breakpoints]}
    tmp = store_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, store_path)


class BreakpointManager(QObject):
    """All breakpoints; `changed(path)` after any change to a file's,
    `changed(EXCEPTIONS_PATH)` after one to the exception breakpoints."""

    changed = Signal(str)

    def __init__(self, store_path=None, parent=None):
        super().__init__(parent)
        self.store_path = store_path
        self._by_path = {}  # path -> {line: Breakpoint}
        self._exceptions = []  # exception breakpoints, in the order made
        if store_path:
            for bp in load(store_path):
                if bp.is_exception:
                    self._exceptions.append(bp)
                else:
                    self._by_path.setdefault(bp.path, {})[bp.line] = bp

    # Reading -------------------------------------------------------------------

    def for_path(self, path):
        return sorted(self._by_path.get(path, {}).values(), key=lambda bp: bp.line)

    def get(self, path, line):
        return self._by_path.get(path, {}).get(line)

    def all(self):
        """Line breakpoints by file, then the exception breakpoints."""
        return [bp for path in sorted(self._by_path) for bp in self.for_path(path)] + list(self._exceptions)

    def exceptions(self):
        return list(self._exceptions)

    def enabled_exceptions(self, language):
        """The exception names a `language` session breaks on."""
        names = []
        for bp in self._exceptions:
            if bp.enabled and bp.language in ("", language) and bp.exception not in names:
                names.append(bp.exception)
        return names

    def paths(self):
        return [path for path in sorted(self._by_path) if self._by_path[path]]

    def enabled_for_path(self, path):
        return [bp for bp in self.for_path(path) if bp.enabled]

    # Changing ------------------------------------------------------------------

    def _changed(self, path):
        if path != EXCEPTIONS_PATH and not self._by_path.get(path):
            self._by_path.pop(path, None)
        if self.store_path:
            save(self.store_path, self.all())
        self.changed.emit(path)

    def add(self, path, line, **props):
        bp = Breakpoint(path, line, **props)
        self._by_path.setdefault(path, {})[line] = bp
        self._changed(path)
        return bp

    def add_exception(self, exception, language="", **props):
        bp = Breakpoint(EXCEPTIONS_PATH, 0, type=EXCEPTION, exception=exception,
                        language=language, **props)
        self._exceptions.append(bp)
        self._changed(EXCEPTIONS_PATH)
        return bp

    def update(self, bp, **props):
        """Changes bp's properties, its line included."""
        if bp.is_exception:
            for name, value in props.items():
                setattr(bp, name, value)
            self._changed(EXCEPTIONS_PATH)
            return
        lines = self._by_path.get(bp.path, {})
        if lines.get(bp.line) is bp:
            del lines[bp.line]
        for name, value in props.items():
            setattr(bp, name, value)
        self._by_path.setdefault(bp.path, {})[bp.line] = bp
        self._changed(bp.path)

    def remove(self, bp):
        if bp.is_exception:
            kept = [other for other in self._exceptions if other is not bp]
            if len(kept) != len(self._exceptions):
                self._exceptions = kept
                self._changed(EXCEPTIONS_PATH)
            return
        lines = self._by_path.get(bp.path, {})
        if lines.get(bp.line) is bp:
            del lines[bp.line]
            self._changed(bp.path)

    def cycle(self, path, line):
        """A click in the breakpoint margin (and cmd_dbgBreakpointToggle):
        none -> enabled -> disabled -> none."""
        bp = self.get(path, line)
        if bp is None:
            return self.add(path, line)
        if bp.enabled:
            self.update(bp, enabled=False)
        else:
            self.remove(bp)
        return bp

    def set_enabled(self, bp, enabled):
        if bp.enabled != enabled:
            self.update(bp, enabled=enabled)

    def clear_path(self, path):
        if self._by_path.pop(path, None):
            self._changed(path)

    def clear_all(self):
        paths = list(self._by_path)
        if self._exceptions:
            paths.append(EXCEPTIONS_PATH)
        self._by_path.clear()
        self._exceptions = []
        if self.store_path:
            save(self.store_path, [])
        for path in paths:
            self.changed.emit(path)

    def move_lines(self, path, moves):
        """moves: {old line: new line}, from the editor's markers; lines
        that merged keep one breakpoint."""
        lines = self._by_path.get(path)
        if not lines or not moves:
            return
        moved = {}
        for old, bp in lines.items():
            bp.line = moves.get(old, old)
            moved.setdefault(bp.line, bp)
        self._by_path[path] = moved
        self._changed(path)

    def rename(self, old_path, new_path):
        lines = self._by_path.pop(old_path, None)
        if lines:
            for bp in lines.values():
                bp.path = new_path
            self._by_path[new_path] = lines
            self._changed(old_path)
            self._changed(new_path)

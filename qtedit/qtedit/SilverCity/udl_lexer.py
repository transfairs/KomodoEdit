"""SilverCity's SCLEX_UDL (LexUDL.cxx) for codeintel3's udl.py, on top of
qtedit's own Python port of the UDL runtime (qtedit/udl/interpreter.py,
the same one the editor colours HTML, PHP and friends with).

UDLLexer hands over the .lexres path, %-escaped, as the only word of its
first keyword list (see codeintel3/udl.py's _urlescape); this module
unescapes it, parses the file once and colours the buffer with it.
"""
import bisect
import re
import threading

from .ScintillaConstants import SCE_UDL_M_DEFAULT

_lock = threading.Lock()
_interpreters = {}


def _unescape(path):
    return re.sub(r"%([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), path)


def _interpreter(path):
    with _lock:
        interp = _interpreters.get(path)
        if interp is None:
            from qtedit.udl.interpreter import UDLInterpreter
            from qtedit.udl.lexres import parse_lexres
            interp = _interpreters[path] = UDLInterpreter(parse_lexres(path))
        return interp


def _runs(text, spans):
    """(start, end, style) runs covering all of `text`: gaps the
    interpreter left unpainted are markup default, adjacent spans with
    one style are merged (SilverCity yields one token per style run)."""
    runs = []
    pos = 0
    for start, end, style in sorted(spans):
        start = max(start, pos)
        if end <= start:
            continue
        if start > pos:
            runs.append([pos, start, SCE_UDL_M_DEFAULT])
        runs.append([start, end, style])
        pos = end
    if pos < len(text):
        runs.append([pos, len(text), SCE_UDL_M_DEFAULT])
    merged = []
    for run in runs:
        if merged and merged[-1][2] == run[2] and merged[-1][1] == run[0]:
            merged[-1][1] = run[1]
        else:
            merged.append(run)
    return merged


class UDLLexerModule:
    """What SilverCity's find_lexer_module_by_id(SCLEX_UDL) gives."""

    def tokenize_by_style(self, buffer, keyword_lists, properties, call_back=None):
        text = buffer.decode("utf-8", errors="replace") if isinstance(buffer, bytes) else buffer
        path = _unescape(keyword_lists[0].raw.strip())
        spans = _interpreter(path).colorize(text)
        line_starts = [0] + [i + 1 for i, c in enumerate(text) if c == "\n"]

        def line_col(index):
            line = bisect.bisect_right(line_starts, index) - 1
            return line, index - line_starts[line]

        tokens = []
        for start, end, style in _runs(text, spans):
            start_line, start_column = line_col(start)
            end_line, end_column = line_col(end - 1)
            token = {
                "style": style,
                "text": text[start:end],
                "start_index": start,
                "end_index": end - 1,
                "start_line": start_line,
                "start_column": start_column,
                "end_line": end_line,
                "end_column": end_column,
            }
            if call_back is not None:
                call_back(**token)
            else:
                tokens.append(token)
        return tokens if call_back is None else None

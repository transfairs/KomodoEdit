"""Codeintel calltips in an editor: Komodo 12.10's
CompletionUIHandler._setCallTipInfo and updateCallTip
(src/chrome/komodo/content/codeintel/codeintel.p.js).

A calltip shows at its trigger (moved to the caret's line), cut to
codeintel_calltip_max_line_width columns and codeintel_calltip_max_lines
lines, with the argument at the caret highlighted. It goes when the caret
leaves the call (the "calltip-arg-range" request answers -1), and the
calltip of an enclosing call comes back.

`arg_range(trigger_pos, calltip, pos, callback)` asks codeintel for the
highlight; callback(start, end).
"""
import textwrap


def break_up_lines(text, max_line_width=80):
    """textutils.break_up_lines."""
    lines = []
    for line in text.split("\n"):
        if not line:
            lines.append(line)
        else:
            lines += textwrap.wrap(line, max_line_width)
    return "\n".join(lines)


def fit(calltip, prefs):
    width = int(prefs.get("codeintel_calltip_max_line_width") or 60)
    max_lines = int(prefs.get("codeintel_calltip_max_lines") or 15)
    lines = [line for line in break_up_lines(calltip, width).replace("\r\n", "\n").replace("\r", "\n")
             .split("\n")]
    return "\n".join(lines[:max_lines])


class CallTips:
    """One editor's calltip stack."""

    def __init__(self, editor, arg_range):
        self.editor = editor
        self.arg_range = arg_range
        self.stack = []  # [(trigger_pos, calltip)]

    def _show_at(self, trigger_pos, calltip):
        ed = self.editor
        line = ed.lineFromPosition(ed.currentPos())
        if ed.lineFromPosition(trigger_pos) != line:
            # Relative to the caret's line (bug 87587).
            trigger_pos = ed.findColumn(line, ed.column(trigger_pos))
        if ed.autoCActive():
            ed.autoCCancel()
        ed.callTipShow(trigger_pos, calltip)

    def set_info(self, calltip, trigger_pos, prefs, explicit=False):
        """_setCallTipInfo."""
        ed = self.editor
        if not explicit and ed.currentPos() < trigger_pos:
            return  # the caret went back before the trigger

        def show(start, end):
            if ed.currentPos() < trigger_pos:
                return
            if ed.callTipActive():
                ed.callTipCancel()
            text = fit(calltip, prefs)
            self._show_at(trigger_pos, text)
            ed.callTipSetHlt(start, end)
            self.stack.append((trigger_pos, text))

        if explicit:
            show(0, 0)
        else:
            self.arg_range(trigger_pos, calltip, ed.currentPos(),
                           lambda start, end: start != -1 and show(start, end))

    def update(self):
        """updateCallTip: on caret moves."""
        ed = self.editor
        if not ed.callTipActive():
            self.stack = []
            return
        if not self.stack:
            return
        pos = ed.currentPos()
        trigger_pos, calltip = self.stack[-1]
        if pos < trigger_pos:
            self._cancel(pos)
            return

        def highlight(start, end):
            if start < 0:
                self._cancel(ed.currentPos())
                return
            if ed.lineFromPosition(ed.callTipPosStart()) != ed.lineFromPosition(ed.currentPos()):
                ed.callTipCancel()
                self._show_at(trigger_pos, calltip)
            ed.callTipSetHlt(start, end)
        self.arg_range(trigger_pos, calltip, pos, highlight)

    def _cancel(self, pos):
        ed = self.editor
        ed.callTipCancel()
        if self.stack:
            self.stack.pop()
        if self.stack:
            trigger_pos, calltip = self.stack[-1]
            if pos >= trigger_pos:
                self._show_at(trigger_pos, calltip)
                self.update()

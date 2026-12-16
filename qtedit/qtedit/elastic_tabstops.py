"""Komodo's elastic_tabstops add-on (enableElasticTabstops, Preferences >
Editor > Indentation): the tab characters of a block of lines line up
as columns, each as wide as its widest cell (Nick Gravgaard's
ElasticTabstopsForScintilla, which the add-on cloned).

A block is a run of lines with tabs, ended by a line without any. A
change re-stretches the blocks around the changed lines: per column
(the cells before the n-th tab) the lines that have that tab share the
widest cell's width, at least tabWidth spaces, plus 12 pixels.
Komodo's port read the whole text on every change; this one reads the
block's lines.
"""

TAB_WIDTH_PADDING = 12
STYLE_DEFAULT = 32


def _line_bytes(editor, line):
    """The line's text without its end of line."""
    data = editor.getLine(line).encode("utf-8")
    return data.rstrip(b"\r\n")


def _tab_count(editor, line):
    return _line_bytes(editor, line).count(b"\t")


def _boundary(editor, line, forward):
    """_getBlockBoundary: (the line ending the block, the most tabs on
    a line on the way): the first line without tabs past `line`, or the
    document's first or last line."""
    last = editor.lineCount() - 1
    max_tabs = 0
    first_line = True
    while True:
        tabs = _tab_count(editor, line)
        max_tabs = max(max_tabs, tabs)
        if tabs == 0 and not first_line:
            return line, max_tabs
        first_line = False
        if (line >= last) if forward else (line <= 0):
            return line, max_tabs
        line += 1 if forward else -1


def _cell_width(editor, line_start, start, cell):
    """_getTextWidth: the cell's text in the style it starts with."""
    style = editor.styleAt(line_start + start)
    return editor.textWidth(style, cell.decode("utf-8", "replace"))


def _tab_width(editor, text_width):
    """_calcTabWidth."""
    minimum = editor.tabWidth() * editor.textWidth(STYLE_DEFAULT, " ") - TAB_WIDTH_PADDING
    return max(text_width, minimum) + TAB_WIDTH_PADDING


def stretch(editor, first, last):
    """_stretchTabstops for lines first..last."""
    # widths[l]: the width of each cell ended by a tab
    widths = []
    for line in range(first, last + 1):
        data = _line_bytes(editor, line)
        line_start = editor.positionFromLine(line)
        cells = []
        start = 0
        while True:
            tab = data.find(b"\t", start)
            if tab < 0:
                break
            cell = data[start:tab]
            text_width = _cell_width(editor, line_start, start, cell) if cell else 0
            cells.append(_tab_width(editor, text_width))
            start = tab + 1
        widths.append(cells)
    # Per column, a run of lines that have that tab shares its widest.
    columns = max((len(cells) for cells in widths), default=0)
    stops = [[] for _ in widths]
    for column in range(columns):
        index = 0
        while index < len(widths):
            if len(widths[index]) <= column:
                index += 1
                continue
            end = index
            while end < len(widths) and len(widths[end]) > column:
                end += 1
            widest = max(widths[i][column] for i in range(index, end))
            for i in range(index, end):
                stops[i].append(widest)
            index = end
    for offset, line_widths in enumerate(stops):
        line = first + offset
        editor.clearTabStops(line)
        position = 0
        for width in line_widths:
            position += width
            editor.addTabStop(line, position)


def update(editor, start_line, end_line):
    """_onModify: re-stretch the blocks lines start_line..end_line
    touch."""
    if editor.lineCount() <= 0:
        return
    last = editor.lineCount() - 1
    start_line = max(0, min(start_line, last))
    end_line = max(start_line, min(end_line, last))
    first, _ = _boundary(editor, start_line, False)
    end, _ = _boundary(editor, end_line, True)
    stretch(editor, first, end)


def update_all(editor):
    update(editor, 0, editor.lineCount() - 1)


def clear(editor):
    """_disableElasticTabstops: back to the plain tab width."""
    for line in range(editor.lineCount()):
        editor.clearTabStops(line)

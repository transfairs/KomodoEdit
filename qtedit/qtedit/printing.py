"""File > Print, Print Preview, Page Setup and Export as HTML.

Komodo (src/chrome/komodo/content/sdk/printing.js) turns the buffer into
an XHTML file with koScintillaSchemeService.convertToHTMLFile and prints
or previews that through Mozilla; export writes it next to the file.
to_html() follows convertToHTMLFile: a CSS class per scheme style (here
the editor's own Scintilla style attributes), a "linenumbers" span with
'%4d    ' before each line (print_showLineNos), lines wrapped at
print_lineLength characters (tabs expanded first), font sizes scaled by
print_scalingRatio, and without color (print_useColor, always on for
export) keywords turn bold and comments and strings italic.

Printing renders that HTML with a QTextDocument, page by page, with the
Mozilla print settings Komodo kept: the file path in the header's left
(printHeaderFilepath), "N of M" left and the time stamp right in the
footer (printFooterPageNumber, printFooterTimeStamp).
"""
import datetime
import html as html_mod

from PySide6.QtCore import QRectF, QSizeF, Qt
from PySide6.QtGui import QFont, QPainter, QTextDocument
from PySide6.QtPrintSupport import (
    QPageSetupDialog, QPrintDialog, QPrinter, QPrintPreviewDialog)

STYLE_DEFAULT = 32

# qtedit's style ids (editor.TOKEN_STYLES) -> the scheme's common names.
COMMON_NAMES = {
    1: "comments",
    2: "strings",
    3: "numbers",
    4: "keywords",
    5: "functions",
    6: "keywords2",
    7: "operators",
    8: "functions",
}

PREF_DEFAULTS = {
    "printHeaderFilepath": True,
    "printFooterPageNumber": True,
    "printFooterTimeStamp": True,
    "print_showLineNos": True,
    "print_useColor": False,
    "print_scalingRatio": 1.5,
    "print_lineLength": 132,
}


def _pref(prefs, name):
    value = prefs.get(name, PREF_DEFAULTS[name]) if prefs is not None else None
    return PREF_DEFAULTS[name] if value is None else value


def _css_color(bgr):
    bgr = int(bgr) & 0xFFFFFF
    return "#%02x%02x%02x" % (bgr & 0xFF, (bgr >> 8) & 0xFF, (bgr >> 16) & 0xFF)


def _style(ed, style):
    font = ed.styleFont(style)
    font = font.data().decode() if hasattr(font, "data") else str(font)
    return {
        "face": font,
        "fore": _css_color(ed.styleFore(style)),
        "back": _css_color(ed.styleBack(style)),
        "size": ed.styleSizeFractional(style) / 100.0,
        "bold": ed.styleWeight(style) >= 600,
        "italic": bool(ed.styleItalic(style)),
    }


def _class_name(style):
    return COMMON_NAMES.get(style, "default" if style in (0, STYLE_DEFAULT) else f"style{style}")


def create_css(ed, styles, use_color, scale):
    """koScintillaSchemeService.createCSS."""
    default = _style(ed, STYLE_DEFAULT)
    if not use_color:
        # Komodo took the scheme's default colors even for black and
        # white; with qtedit's dark scheme that prints white on nothing.
        default["fore"], default["back"] = "#000000", "#ffffff"
    size = default["size"] * scale
    css = ["""body.default {
    font-family: %s;
    color: %s;
    background-color: %s;
    font-size: %spx;
    font-weight: %s;
    font-style: %s;
}\n\n""" % (default["face"], default["fore"], default["back"], size,
            "bold" if default["bold"] else "normal", "italic" if default["italic"] else "normal")]
    done = {"default"}
    for style in sorted(styles):
        name = _class_name(style)
        if name in done:
            continue
        done.add(name)
        attrs = _style(ed, style)
        rules = []
        if attrs["face"] != default["face"]:
            rules.append(f"    font-family: {attrs['face']};\n")
        if use_color and attrs["fore"] != default["fore"]:
            rules.append(f"    color: {attrs['fore']};\n")
        if attrs["size"] != default["size"]:
            rules.append(f"    font-size: {attrs['size'] * scale}px;\n")
        bold, italic = attrs["bold"], attrs["italic"]
        if not use_color:
            if name == "keywords":
                bold = not default["bold"]
            elif name in ("comments", "strings"):
                italic = not default["italic"]
        if bold != default["bold"]:
            rules.append("    font-weight: %s;\n" % ("bold" if bold else "normal"))
        if italic != default["italic"]:
            rules.append("    font-style: %s;\n" % ("italic" if italic else "normal"))
        css.append("span.%s {\n%s}\n\n" % (name, "".join(rules)))
    return "".join(css)


def _escape(text):
    return (text.replace("&", "&amp;").replace(" ", "&nbsp;")
            .replace("<", "&lt;").replace(">", "&gt;"))


def _styled_line(ed, start, end):
    """(characters, styles) of [start, end) without the line end."""
    raw = bytes(ed.textRange(start, end))
    chars, styles = [], []
    pos = 0
    text = raw.decode("utf-8", "replace")
    for ch in text:
        width = len(ch.encode("utf-8"))
        if ch not in "\r\n":
            chars.append(ch)
            styles.append(ed.styleAt(start + pos))
        pos += width
    return chars, styles


def _expand_tabs(chars, styles, tab_width, column=0):
    out_c, out_s = [], []
    for ch, st in zip(chars, styles):
        if ch == "\t":
            n = tab_width - (column % tab_width)
            out_c.extend(" " * n)
            out_s.extend([st] * n)
            column += n
        else:
            out_c.append(ch)
            out_s.append(st)
            column += 1
    return out_c, out_s


def _regions(chars, styles):
    regions = []
    for ch, st in zip(chars, styles):
        if regions and regions[-1][1] == st:
            regions[-1][0].append(ch)
        else:
            regions.append([[ch], st])
    return regions


def to_html(ed, title, prefs=None, selection_only=False, force_color=False):
    """convertToHTMLFile's document for the buffer (or the lines of the
    selection, cut to it)."""
    use_color = force_color or bool(_pref(prefs, "print_useColor"))
    line_nos = bool(_pref(prefs, "print_showLineNos"))
    max_len = max(0, int(_pref(prefs, "print_lineLength")))
    scale = float(_pref(prefs, "print_scalingRatio"))
    ed.colourise(0, -1)
    if selection_only:
        sel_start, sel_end = ed.selectionStart(), ed.selectionEnd()
        first, last = ed.lineFromPosition(sel_start), ed.lineFromPosition(sel_end)
    else:
        sel_start, sel_end = 0, ed.length()
        first, last = 0, ed.lineCount() - 1
        if last > 0 and ed.positionFromLine(last) == ed.length():
            last -= 1  # convertToHTMLFile stops at the end of the text
    body = []
    used = set()
    for line in range(first, last + 1):
        start = max(ed.positionFromLine(line), sel_start)
        end = min(ed.lineEndPosition(line), sel_end)
        chars, styles = _styled_line(ed, start, end) if end > start else ([], [])
        lead = ed.column(start) if start > ed.positionFromLine(line) else 0
        chars, styles = [" "] * lead + chars, [STYLE_DEFAULT] * lead + styles
        chars, styles = _expand_tabs(chars, styles, ed.tabWidth())
        used.update(styles)
        prefix = "%4d    " % (line + 1) if line_nos else ""
        width = max(1, max_len - len(prefix)) if max_len else max(1, len(chars))
        segments = [(chars[i:i + width], styles[i:i + width])
                    for i in range(0, len(chars), width)] or [([], [])]
        for n, (seg_c, seg_s) in enumerate(segments):
            body.append("<br />")
            if line_nos:
                label = prefix if n == 0 else " " * 8
                body.append('<span class="linenumbers">%s</span>' % label.replace(" ", "&nbsp;"))
            for region_chars, style in _regions(seg_c, seg_s):
                body.append('<span class="%s">%s</span>' % (_class_name(style), _escape("".join(region_chars))))
        body.append("\n")
    css = create_css(ed, used, use_color, scale)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE html\n     PUBLIC "-//W3C//DTD XHTML 1.0 Strict//EN"\n'
            '    "http://www.w3.org/TR/xhtml1/DTD/xhtml1-strict.dtd">\n'
            '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="en" lang="en">\n'
            '<head>\n    <meta http-equiv="Content-Type" content="text/html; charset=UTF-8" />\n'
            f'    <title>{html_mod.escape(title)}</title>\n'
            f'    <style type="text/css">\n    {css}\n    </style>\n    </head>\n'
            '<body class="default"><p>\n' + "".join(body) + "</p></body></html>\n")


_printer = None


def printer():
    """One QPrinter for the session, so Page Setup sticks (PrintUtils'
    print settings)."""
    global _printer
    if _printer is None:
        _printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    return _printer


def page_setup(parent=None):
    QPageSetupDialog(printer(), parent).exec()


def render(html, printer_, header="", prefs=None):
    """Paint the document on the printer's pages with the header and
    footer Mozilla prints."""
    doc = QTextDocument()
    doc.setHtml(html)
    painter = QPainter()
    if not painter.begin(printer_):
        return
    try:
        page = printer_.pageRect(QPrinter.Unit.DevicePixel)
        dpi = printer_.resolution()
        # Lay out in CSS pixels (96 per inch), like Mozilla, then scale.
        scale = dpi / 96.0
        width, height = page.width() / scale, page.height() / scale
        band = 28.0  # header/footer band, CSS px
        body = QSizeF(width, height - 2 * band)
        doc.setPageSize(body)
        pages = max(1, doc.pageCount())
        small = QFont("Sans Serif")
        small.setPixelSize(12)
        stamp = datetime.datetime.now().strftime("%x %X")
        align = Qt.AlignmentFlag
        for i in range(pages):
            if i:
                printer_.newPage()
            painter.save()
            painter.scale(scale, scale)
            painter.setFont(small)
            if header and _pref(prefs, "printHeaderFilepath"):
                painter.drawText(QRectF(0, 0, width, band), align.AlignLeft | align.AlignVCenter, header)
            footer = QRectF(0, height - band, width, band)
            if _pref(prefs, "printFooterPageNumber"):
                painter.drawText(footer, align.AlignLeft | align.AlignVCenter, f"{i + 1} of {pages}")
            if _pref(prefs, "printFooterTimeStamp"):
                painter.drawText(footer, align.AlignRight | align.AlignVCenter, stamp)
            painter.translate(0, band - i * body.height())
            doc.drawContents(painter, QRectF(0, i * body.height(), body.width(), body.height()))
            painter.restore()
    finally:
        painter.end()


def print_document(html, header, prefs=None, parent=None):
    dialog = QPrintDialog(printer(), parent)
    if dialog.exec() == QPrintDialog.DialogCode.Accepted:
        render(html, printer(), header, prefs)


def preview(html, header, prefs=None, parent=None):
    dialog = QPrintPreviewDialog(printer(), parent)
    dialog.setWindowTitle("Print Preview")
    dialog.paintRequested.connect(lambda p: render(html, p, header, prefs))
    dialog.resize(800, 900)
    dialog.exec()

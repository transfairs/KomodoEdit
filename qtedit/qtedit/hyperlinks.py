"""Hyperlinks in the editor: a port of Komodo's chrome/komodo/content/
hyperlinks/ (hyperlinks.js, regexhandler.js, filehandler.js,
csscolorpicker.js, gotodefinition.js).

While Ctrl is held, the text under the mouse pointer is offered to the
handlers in order; the first that recognizes it underlines it (indicator
28) and Ctrl+click jumps: a URL opens in the browser, a file path or
include opens the file, a CSS colour opens a colour picker, a symbol goes
to its definition. cmd_invokeHyperlink does the same at the caret.

Dwelling on a web URL that names an image shows the image in a popup
(regexhandler.js ImagePreviewHandler). Not ported: the chrome:// preview
(Mozilla's internal URLs) and the handler for the retired
bugs.activestate.com.

Positions are Scintilla byte positions. Style checks use qtedit's common
style numbers (schemes.STYLE_COMMON_NAMES).
"""
import os
import posixpath
import re
from types import SimpleNamespace
from urllib.parse import urlsplit

from PySide6.QtCore import QPoint, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QImage, QPixmap
from PySide6.QtWidgets import QColorDialog, QLabel, QToolTip

INDICATOR = 28  # DECORATOR_HYPERLINK
INDIC_PLAIN = 0
LINK_COLOR = (0x60, 0x90, 0xff)
COMMENT_STYLES = (1,)
STRING_STYLES = (2, 20)
NO_ANCHOR = "Could not find anchor named: {}"


def open_url(url):
    """ko.browse.openUrlInDefaultBrowser."""
    QDesktopServices.openUrl(QUrl(url))


def _notify(ed, message):
    bar = getattr(ed.window(), "status_bar", None)
    if bar is not None:
        bar.showMessage(message, 5000)


def _text(ed, start, end):
    return ed.textRange(start, end)


def _blen(s):
    return len(s.encode("utf-8"))


class Hyperlink:
    def __init__(self, handler, start, end, args=None):
        self.handler = handler
        self.start = start
        self.end = end
        self.args = args

    def jump(self, ed):
        self.handler.jump(ed, self)

    def dwell(self, ed):
        self.handler.dwell(ed, self)

    def remove(self, ed, reason):
        return self.handler.remove(ed, self, reason)


class Handler:
    """BaseHandler. `lang_names` None: every language."""

    def __init__(self, name, jump_fn=None, lang_names=None, indic_style=INDIC_PLAIN, indic_color=LINK_COLOR):
        self.name = name
        self.func = jump_fn
        self.lang_names = lang_names
        self.indic_style = indic_style
        self.indic_color = indic_color

    def languages(self, prefs):
        return self.lang_names

    def show(self, ed, position, line, line_start, line_end, reason):
        return None

    def dwell(self, ed, link):
        pass

    def remove(self, ed, link, reason):
        return True

    def set_hyperlink(self, ed, start, end, args=None):
        link = Hyperlink(self, start, end, args)
        ed.set_hyperlink(link)
        return link

    def jump(self, ed, link):
        self.func(ed, *(link.args or ()))


class RegexHandler(Handler):
    """The jump function gets (editor, match, arg): arg is the match, or
    the match with `replace_str` applied."""

    def __init__(self, name, regex, jump_fn=None, replace_str=None, lang_names=None,
                 indic_style=INDIC_PLAIN, indic_color=LINK_COLOR):
        super().__init__(name, jump_fn, lang_names, indic_style, indic_color)
        self.regex = regex
        self.replace_str = replace_str
        self.limit_to_styles = None

    def show(self, ed, position, line, line_start, line_end, reason):
        if self.limit_to_styles is not None and ed.styleAt(position) not in self.limit_to_styles:
            return None
        for match in self.regex.finditer(line):
            start = line_start + _blen(line[:match.start()])
            if start > position:
                break
            end = start + _blen(match.group(0))
            if end >= position:
                arg = match.group(0)
                if self.replace_str is not None:
                    arg = self.regex.sub(self.replace_str, arg)
                return self.set_hyperlink(ed, start, end, (match, arg))
        return None


# regexhandler.js ImagePreviewHandler ----------------------------------

# open.p.js _imageUrlREs
IMAGE_URL_RE = re.compile(r".*\.(png|gif|jpg|jpeg|bmp|ico)$", re.I)
# The panel's <iframe>: Gecko's default 300x150, in which an image
# document shrinks a larger image to fit.
PREVIEW_SIZE = QSize(300, 150)


def is_image_url(url):
    return bool(IMAGE_URL_RE.match(url))


def preview_pixmap(image, size=PREVIEW_SIZE):
    """The image as the iframe shows it: shrunk to fit, never enlarged."""
    pixmap = QPixmap.fromImage(image)
    if pixmap.width() > size.width() or pixmap.height() > size.height():
        pixmap = pixmap.scaled(size, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
    return pixmap


class ImagePreviewHandler(RegexHandler):
    """A URL handler that, on dwelling over an image URL, shows the image
    in a popup after the pointer (#hyperlink_preview_panel)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._panel = None
        self._network = None
        self._reply = None
        self._shown_url = None

    def _load(self, url, done):
        """Fetch `url`, then done(QImage) (a null image on failure)."""
        from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest
        if self._network is None:
            self._network = QNetworkAccessManager()
        if self._reply is not None:
            self._reply.abort()
        request = QNetworkRequest(QUrl(url))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy)
        reply = self._reply = self._network.get(request)

        def finished():
            if self._reply is reply:
                self._reply = None
            image = QImage()
            if reply.error() == reply.NetworkError.NoError:
                image.loadFromData(reply.readAll())
            reply.deleteLater()
            done(image)
        reply.finished.connect(finished)

    def dwell(self, ed, link):
        url = link.args[0].group(0) if link.args else _text(ed, link.start, link.end)
        if not is_image_url(url):
            return
        point = ed.mapToGlobal(QPoint(*ed.last_mouse_xy))
        if url == self._shown_url and self._panel is not None and self._panel.isVisible():
            return

        def show(image):
            if ed.hyperlink is not link or image.isNull():
                return
            if self._panel is None:
                self._panel = QLabel(None, Qt.WindowType.ToolTip)
                self._panel.setObjectName("hyperlink_preview_panel")
                self._panel.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pixmap = preview_pixmap(image)
            self._panel.setPixmap(pixmap)
            self._panel.setFixedSize(pixmap.size())
            # openPopup(view, "after_pointer"): below and right of the pointer.
            self._panel.move(point + QPoint(0, 21))
            self._panel.show()
            self._shown_url = url
        self._load(url, show)

    def hide_preview(self):
        self._shown_url = None
        if self._reply is not None:
            self._reply.abort()
        if self._panel is not None:
            self._panel.hide()

    def remove(self, ed, link, reason):
        # Komodo keeps every URL link on mousemove, so a Ctrl+click
        # anywhere later opened that URL; here only a shown preview stays.
        if reason == "mousemove" and self._panel is not None and self._panel.isVisible():
            return False
        self.hide_preview()
        return True


# filehandler.js --------------------------------------------------------

def jump_to_html_id(ed, element_id):
    text = ed.current_text()
    m = re.search(r"\sid\s?=\s?['\"]" + re.escape(element_id) + r"['\"][\s>]", text, re.I)
    if m is None:
        return False
    ed.gotoPos(_blen(text[:m.start()]))
    return True


def path_for(ed, filepath, alternatives=()):
    """getUriForPath: absolute, a URI, or relative to the file's folder
    (the first existing alternative when it doesn't exist). A remote
    file's links stay on its server."""
    from qtedit import remotefiles

    view_path = ed.filepath
    remote = remotefiles.is_remote(view_path)
    if filepath[0] in "\\/":
        result = filepath
    elif re.match(r"\w+://", filepath):
        url = QUrl(filepath)
        return url.toLocalFile() if url.isLocalFile() else filepath
    elif not view_path:
        return None
    elif remote:
        result = posixpath.normpath(posixpath.join(posixpath.dirname(urlsplit(view_path).path), filepath))
    else:
        view_dir = os.path.dirname(view_path)
        result = os.path.join(view_dir, filepath)
        if alternatives and not os.path.exists(result):
            for alt in alternatives:
                alt = os.path.normpath(os.path.join(view_dir, alt))
                if os.path.exists(alt):
                    result = alt
                    break
    if remote:
        parts = urlsplit(view_path)
        return f"{parts.scheme}://{parts.netloc}{result.replace(os.sep, '/')}"
    return result


def open_path(ed, filepath, alternatives=()):
    """filename_jump_handler: "#name" is an anchor in this document."""
    if not filepath:
        return
    if filepath[0] == "#":
        name = filepath[1:]
        if jump_to_html_id(ed, name):
            return
        text = ed.current_text()
        m = re.search(r"<a\s+(.*?\s)?name\s?=\s?['\"]" + re.escape(name) + r"['\"][\s>]", text, re.I)
        if m is not None:
            ed.gotoPos(_blen(text[:m.start()]))
        else:
            _notify(ed, NO_ANCHOR.format(filepath))
        return
    path = path_for(ed, filepath, alternatives)
    opener = getattr(ed.window(), "open_file", None)
    if path and opener is not None:
        opener(path)


def _django_alternatives(templatepath):
    alternatives = [os.path.join("..", templatepath)]
    for _ in range(4):
        alternatives.append(os.path.join("..", alternatives[-1]))
    return alternatives


def _django_view(ed, match, _arg):
    templatepath = os.path.join("templates", match.group(3))
    open_path(ed, templatepath, _django_alternatives(templatepath))


def _django_extends(ed, match, _arg):
    templatepath = os.path.join("templates", match.group(1))
    open_path(ed, templatepath, _django_alternatives(templatepath))


def _smarty_include(ed, match, _arg):
    filepath = match.group(2)
    if filepath[0] != "/":
        m = re.match(r"^(.*[/\\]templates[/\\])", ed.filepath or "")
        if m is not None:
            filepath = m.group(1) + filepath
    open_path(ed, filepath)


def _get_element_by_id(ed, match, _arg):
    element_id = match.group(2)
    if element_id.startswith("#"):
        element_id = element_id[1:]
    if element_id:
        jump_to_html_id(ed, element_id)


# csscolorpicker.js -----------------------------------------------------

NAMED_CSS_COLORS = frozenset("""
aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown
burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan
darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid
darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey darkturquoise darkviolet
deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro
ghostwhite gold goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki
lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow
lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray
lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine
mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise
mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite navy oldlace olive olivedrab
orange orangered orchid palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru
pink plum powderblue purple red rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell
sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan teal thistle
transparent tomato turquoise violet wheat white whitesmoke yellow yellowgreen
""".split())

_FUNC_COLOR_RE = re.compile(r"^(rgba?|hsla?)\((.*)\)$", re.I)


def _component(value, scale):
    value = value.strip()
    if value.endswith("%"):
        return float(value[:-1]) * scale / 100.0
    return float(value)


def parse_color(text):
    """colorToRGB: a CSS colour (hex, name, rgb(), rgba(), hsl(),
    hsla()) as a QColor; invalid if it isn't one."""
    text = text.strip()
    m = _FUNC_COLOR_RE.match(re.sub(r"\s+", "", text))
    if m is None:
        if text.lower() == "transparent":
            return QColor(0, 0, 0, 0)
        return QColor.fromString(text)
    kind, parts = m.group(1).lower(), m.group(2).split(",")
    try:
        alpha = float(parts[3]) if len(parts) == 4 else 1.0
        if len(parts) not in (3, 4) or not 0.0 <= alpha <= 1.0:
            return QColor()
        if kind.startswith("rgb"):
            rgb = [int(_component(p, 255)) for p in parts[:3]]
            if not all(0 <= c <= 255 for c in rgb):
                return QColor()
            color = QColor(*rgb)
        else:
            hue = float(parts[0]) % 360
            sat, light = (min(max(_component(p, 1.0), 0.0), 1.0) for p in parts[1:3])
            color = QColor.fromHslF(hue / 360.0, sat, light)
    except ValueError:
        return QColor()
    color.setAlphaF(alpha)
    return color


def color_text(color, old_text):
    """The picked colour as the picker callback writes it: rgba() with
    some transparency, rgb() for an rgb colour, else hex."""
    rgb = [color.red(), color.green(), color.blue()]
    alpha = color.alphaF()
    if alpha < 1.0:
        return "rgba({}, {}, {}, {:g})".format(*rgb, round(alpha, 2))
    if old_text.lower().startswith("rgb"):
        return "rgb({}, {}, {})".format(*rgb)
    return color.name()


def pick_color(ed, initial):
    """koIColorPickerAsync.pickColorAsync, as a Qt colour dialog."""
    return QColorDialog.getColor(initial, ed, "Pick a color", QColorDialog.ColorDialogOption.ShowAlphaChannel)


class ColorPickerHandler(RegexHandler):
    def __init__(self):
        super().__init__(
            "Color picker",
            re.compile(r"#(([0-9a-f]{3}){1,2})\b|(rgba?|hsla?)\(\s*(\d+%?)\s*,\s*(\d+%?)\s*,\s*(\d+%?)\s*"
                       r"(,\s*(\d|\d?\.\d+)\s*)?\)", re.I),
            indic_color=(0xd0, 0x40, 0xff))
        self._swatch = None
        self._hide_timer = None

    @staticmethod
    def _enabled_languages(prefs):
        return (prefs.get("hyperlinksColorpickerEnabled") or "").split(",")

    def languages(self, prefs):
        if prefs.get("hyperlinksColorpickerAlwaysEnable"):
            return None
        return self._enabled_languages(prefs)

    def show(self, ed, position, line, line_start, line_end, reason):
        prefs = ed.prefs
        if not prefs.get("hyperlinksEnableColorPicker"):
            return None
        start = ed.wordStartPosition(position, True)
        end = ed.wordEndPosition(position, True)
        prev_char = _text(ed, ed.positionBefore(start), start) if start > 0 else ""
        if start < end and _text(ed, start, end).lower() in NAMED_CSS_COLORS and prev_char not in ("@", "$"):
            link = None
            if ed.language_name() in self._enabled_languages(prefs):
                link = self.set_hyperlink(ed, start, end)
        else:
            link = super().show(ed, position, line, line_start, line_end, reason)
        if link is not None:
            self._show_swatch(ed, link)
        return link

    def _show_swatch(self, ed, link):
        if self._hide_timer is not None:
            self._hide_timer.stop()
        if self._swatch is None:
            self._swatch = QLabel(None, Qt.WindowType.ToolTip)
            self._swatch.setObjectName("colorpicker_swatch")
        color = parse_color(_text(ed, link.start, link.end))
        side = max(ed.textHeight(ed.lineFromPosition(link.end)), 12)
        self._swatch.setFixedSize(side * 2, side)
        self._swatch.setStyleSheet(
            "QLabel { border: 1px solid palette(mid); background: %s; }"
            % (color.name(QColor.NameFormat.HexArgb) if color.isValid() else "#000000"))
        x = ed.pointXFromPosition(link.end) + ed.textWidth(0, " ")
        y = ed.pointYFromPosition(link.end) + 1
        self._swatch.move(ed.mapToGlobal(QPoint(x, y)))
        self._swatch.show()

    def _hide_swatch(self, delay):
        if self._swatch is None:
            return
        if self._hide_timer is None:
            self._hide_timer = QTimer()
            self._hide_timer.setSingleShot(True)
            self._hide_timer.timeout.connect(lambda: self._swatch is not None and self._swatch.hide())
        self._hide_timer.stop()
        if delay:
            self._hide_timer.start(delay)
        else:
            self._swatch.hide()

    def remove(self, ed, link, reason):
        self._hide_swatch(0 if reason == "mouseup" else 200)
        return True

    def jump(self, ed, link):
        self._hide_swatch(200)
        old_text = _text(ed, link.start, link.end)
        initial = parse_color(old_text)
        picked = pick_color(ed, initial if initial.isValid() else QColor("black"))
        if not picked.isValid():
            return
        new_text = color_text(picked, old_text)
        ed.setTargetRange(link.start, link.end)
        ed.replaceTarget(new_text)
        caret = link.start + _blen(new_text)
        ed.setEmptySelection(caret)


def launch_color_picker(ed):
    """editor.js do_cmd_launchColorPicker: the colour at the caret, picked
    anew; elsewhere a picked colour replaces the selection."""
    handler = next(h for h in HANDLERS if isinstance(h, ColorPickerHandler))
    pos = ed.currentPos()
    line_no = ed.lineFromPosition(pos)
    line_start, line_end = ed.positionFromLine(line_no), ed.lineEndPosition(line_no)
    link = handler.show(ed, pos, _text(ed, line_start, line_end), line_start, line_end, "command")
    if link is not None:
        handler.jump(ed, link)
        ed.remove_hyperlinks("command")
    else:
        handler.jump(ed, SimpleNamespace(start=ed.selectionStart(), end=ed.selectionEnd()))


# gotodefinition.js -----------------------------------------------------

class GotoDefinitionHandler(Handler):
    def __init__(self):
        super().__init__("Goto Definition", indic_color=(0xa0, 0x00, 0xf0))
        self._last = None

    @staticmethod
    def _codeintel_enabled(ed):
        """view.isCICitadelStuffEnabled."""
        enabled = getattr(ed.window(), "codeintel_enabled", None)
        return bool(enabled and enabled(ed))

    def show(self, ed, position, line, line_start, line_end, reason):
        if not ed.prefs.get("hyperlinksEnableGotoDefinition") or not self._codeintel_enabled(ed):
            return None
        if ed.styleAt(position) in COMMENT_STYLES + STRING_STYLES:
            return None
        start = ed.wordStartPosition(position, True)
        end = ed.wordEndPosition(position, True)
        if start >= end:
            return None
        while True:
            next_start = ed.wordStartPosition(start, False)
            if next_start < start and _text(ed, next_start, start) in (".", "->", "::"):
                start = ed.wordStartPosition(next_start, True)
                continue
            break
        return self.set_hyperlink(ed, start, end)

    def jump(self, ed, link):
        goto = getattr(ed.window(), "go_to_definition", None)
        if goto is not None:
            goto(ed)

    def remove(self, ed, link, reason):
        if reason == "mousemove":
            return False  # the definition tooltip stays
        self._last = None
        QToolTip.hideText()
        return True

    def dwell(self, ed, link):
        """A tooltip on the definition (_getDefinition), asked once per
        word and place."""
        if not self._codeintel_enabled(ed):
            return
        info = getattr(ed.window(), "definition_info", None)
        if info is None:
            return
        word = _text(ed, link.start, link.end)
        key = (ed.filepath, word, ed.styleAt(link.end), link.end // 20)
        if key == self._last:
            return
        self._last = key
        point = QPoint(*ed.last_mouse_xy)

        def show(defns):
            if defns and ed.hyperlink is link:
                QToolTip.showText(ed.mapToGlobal(point), definition_tooltip(defns[0]), ed)
        info(ed, link.end, show)


def _escape(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def definition_tooltip(defn):
    """_setDefinitionsInfo's panel, as tooltip rich text."""
    lines = [f"<b>{_escape(defn.get('name') or '')}</b>"]
    if defn.get("ilk") == "function" and "(" in (defn.get("signature") or ""):
        lines[0] += _escape("(" + defn["signature"].split("(", 1)[1])
    data = [f"Lang:  {defn.get('lang') or ''}"]
    path = defn.get("path")
    if path and (defn.get("line") or 0) >= 0:
        if len(path) > 60:
            path = path[:20] + " ... " + path[-40:]
        data.append(f"Defined in: {path}")
    ilk = defn.get("ilk")
    if ilk == "variable" or (ilk == "argument" and defn.get("citdl")):
        data.append(f"Type:  {defn.get('citdl')}")
    elif ilk == "blob":
        data.append("Type:  module")
    else:
        data.append(f"Type:  {ilk}")
    if defn.get("attributes"):
        data.append(f"Attr:  {defn['attributes']}")
    html = lines[0] + "<hr>" + "<br>".join(_escape(d) for d in data)
    if defn.get("doc"):
        html += "<hr>" + _escape(defn["doc"]).replace("\n", "<br>")
    return html


# The handlers, in Komodo's order (loader.js) ---------------------------

def _url(ed, match, _arg):
    open_url(match.group(0))


def _network_uri(ed, match, _arg):
    opener = getattr(ed.window(), "open_file", None)
    if opener is not None:
        opener(match.group(0))


_FILE_RE = (r"(file:|[\.]{1,2}/|/|[A-Z]:\\|\\\\)[^'\"<>(){}[\]\$\s]+" if os.name == "nt"
            else r"(file:|[\.]{1,2}/|/)[^'\"<>(){}[\]\$\s]+")


def _make_handlers():
    by_id = RegexHandler("getElementById handler", re.compile(r"(getElementById|\$)\s*\(\s*[\"'](.*?)[\"']", re.I),
                         _get_element_by_id, lang_names=["JavaScript"])
    by_id.limit_to_styles = STRING_STYLES
    return [
        ImagePreviewHandler("Image Previewer", re.compile(r"https?://[^'\"<>()[\]\s]+", re.I), _url),
        RegexHandler("Other File URIs", re.compile(r"(ftp?|sftp|scp)://[^'\"<>()[\]\s]+", re.I), _network_uri),
        RegexHandler("IP address", re.compile(r"(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})"),
                     lambda ed, match, _arg: open_url("http://" + match.group(0))),
        RegexHandler("Src and Href handler", re.compile(r"\b(src|href)=[\"'](.*?)[\"']", re.I),
                     lambda ed, match, _arg: open_path(ed, match.group(2))),
        by_id,
        RegexHandler("Smarty include handler", re.compile(r"{include\s+(.*\s)?file=[\"']([^'\"}]+)[\"']", re.I),
                     _smarty_include, lang_names=["Smarty"]),
        RegexHandler("PHP include handler",
                     re.compile(r"(include|require|include_once|require_once)(\s+|\().*?[\"'](.*?)[\"']\s*\)?", re.I),
                     lambda ed, match, _arg: open_path(ed, match.group(3))),
        RegexHandler("Django render_to_response handler",
                     re.compile(r"(render_to_response|render_to_string|template)\s*(\(\s*)?[\"'](.*?)[\"']", re.I),
                     _django_view, lang_names=["Python", "Python3"]),
        RegexHandler("Django extends handler", re.compile(r"\{\%\s*extends\s+[\"'](.*?)[\"']", re.I),
                     _django_extends, lang_names=["Django"]),
        RegexHandler("File handler", re.compile(_FILE_RE, re.I), lambda ed, _match, arg: open_path(ed, arg)),
        ColorPickerHandler(),
        GotoDefinitionHandler(),
    ]


HANDLERS = _make_handlers()


def handlers_for_language(lang_name, prefs):
    if not lang_name:
        return list(HANDLERS)
    result = []
    for handler in HANDLERS:
        languages = handler.languages(prefs)
        if not languages or lang_name in languages:
            result.append(handler)
    return result


def show(ed, position, reason):
    """ko.hyperlinks.show: the first handler with a hyperlink at
    `position`, which it has set on the editor."""
    if not ed.prefs.get("hyperlinksEnabled"):
        return None
    line_no = ed.lineFromPosition(position)
    line_start = ed.positionFromLine(line_no)
    line_end = ed.lineEndPosition(line_no)
    line = _text(ed, line_start, line_end)
    lang_name = ed.indent_rules(position).get("name") or ed.language_name()
    for handler in handlers_for_language(lang_name, ed.prefs):
        if handler.show(ed, position, line, line_start, line_end, reason):
            return handler
    return None

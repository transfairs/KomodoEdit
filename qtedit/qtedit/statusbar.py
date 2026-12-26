"""Komodo's editor statusbar (views-editor.p.xml's <statusbar>): above the
editor, below the current view group's tabs, or in classic statusbar mode
(ui.classic.statusbar) below the editor, above the find frame
(MainWindow._apply_statusbar_mode).

Panels, left to right, as in the XBL binding:
- statusbar-message-panel: the breadcrumb bar (modules/breadcrumbs), which
  temporary messages replace while shown
- statusbar-pos-info: "Pos: N" (dev builds) or the selection size, then
  "Ln: L Col: C" (statusbar.p.js _updateSelectionInformation/_updateLineCol)
- statusbar-encoding: encoding menu button
- statusbar-language: language menu button
"""
import os
import re

from PySide6.QtCore import QByteArray, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QSizePolicy,
    QStatusBar,
    QToolButton,
    QWidget,
    QWidgetAction,
)

from qtedit import file_encoding, icons
from qtedit.random_color import random_color
from qtedit.skin.css import komodo_stylesheet, load_colors

from qtedit.paths import KOMODO_ROOT

FOLDER_ICON_PATH = os.path.join(KOMODO_ROOT, "src", "images", "icons", "folder_closed.svg")
FILEICONS_DIR = os.path.join(KOMODO_ROOT, "src", "images", "fileicons")

CLASSIC_PREF = "ui.classic.statusbar"

# Menus list at most this many directory entries, like a breadcrumb menu
# that stays usable on huge folders.
MAX_MENU_ENTRIES = 200


def _tinted_svg(path, size, color):
    """Komodo serves skin SVGs through koicon://...?scheme-color=icons,
    i.e. recolored to the interface's icon color; do the same."""
    pixmap = QIcon(path).pixmap(QSize(size, size))
    if pixmap.isNull():
        return QIcon()
    tinted = QPixmap(pixmap.size())
    tinted.fill(Qt.GlobalColor.transparent)
    painter = QPainter(tinted)
    painter.drawPixmap(0, 0, pixmap)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(tinted.rect(), color)
    painter.end()
    return QIcon(tinted)


# prefs.p.xml fileicons_presets: language -> colour for generated icons.
FILEICON_PRESET_COLORS = {
    "text": "#A1A1A1", "unknown": "#A1A1A1", "php": "#A075B2", "ruby": "#EB594C",
    "javascript": "#37A63A", "node.js": "#4B8850", "html": "#F2A935", "html5": "#F25D5A",
    "python": "#424B9C", "python3": "#296A9C", "css": "#5C8AB9", "less": "#362397",
}
FILEICON_TEMPLATE_SIZE = 14  # sdk/icons.js: size defaults to 14, scale = size / 14
_file_icon_cache = {}


def file_icon(language_name):
    """sdk/icons.js fileicon handler: the language's own SVG where Komodo
    ships one, else template.svg filled with the language's preset colour
    or, failing that, randomColor({luminosity: 'dark'}, language).

    'dark' is the file-URI branch (tabs, breadcrumbs). Language-URI icons
    (statusbar language menu) ask for 'light', but Komodo caches the PNG
    as language + ext + size, so whichever comes first wins; that is the
    file tab, and the screenshot shows the dark colour in both places."""
    language = language_name or "Text"  # a buffer without a language
    cached = _file_icon_cache.get(language)
    if cached is not None:
        return cached
    path = os.path.join(FILEICONS_DIR, f"{language.lower()}.svg")
    if os.path.isfile(path):
        icon = QIcon(path)
    else:
        color = FILEICON_PRESET_COLORS.get(language.lower()) or random_color(language, luminosity="dark")
        with open(os.path.join(FILEICONS_DIR, "template.svg"), encoding="utf-8") as f:
            svg = (f.read().replace("{{size}}", str(FILEICON_TEMPLATE_SIZE))
                   .replace("{{scale}}", "1").replace("{{color}}", color))
        pixmap = QPixmap(FILEICON_TEMPLATE_SIZE, FILEICON_TEMPLATE_SIZE)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        QSvgRenderer(QByteArray(svg.encode("utf-8"))).render(painter)
        painter.end()
        icon = QIcon(pixmap)
    _file_icon_cache[language] = icon
    return icon


class StatusbarMenuButton(QToolButton):
    """A statusbar toolbarbutton type="menu" in its statusbarpanel, drawn
    as Gecko lays it out: panel padding (toolkit default 0 4px), button
    padding, icon + 4px margin-right, the 0.6-opacity label, then the
    skin's `dropmarker:before` glyph (white, 14px) 6px after the label, or
    at the right edge when the panel's min-width is wider than that."""

    PANEL_PADDING = 4
    # Room for the dropmarker after the label (measured against Komodo
    # 12.10: 7px from the label's ink to the glyph's 4px of ink).
    MARKER_SPACE = 6
    ICON_GAP = 4  # .toolbarbutton-icon margin-right

    def __init__(self, parent=None):
        super().__init__(parent)
        css = komodo_stylesheet()
        self._marker = icons.glyph(icons.css_glyph(css.value("dropmarker:before", "content")), 16,
                                   QColor(css.value("dropmarker:before", "color")),
                                   int(css.value("dropmarker", "font-size", "14px").rstrip("px")))
        self._padding = int(css.value('[anonid="breadcrumbBar"] .breadcrumb .toolbarbutton-text',
                                      "padding", "2px").rstrip("px"))
        self._menu = None
        self.clicked.connect(self._popup)

    def _content_width(self):
        width = self.fontMetrics().horizontalAdvance(self.text())
        if not self.icon().isNull():
            width += self.iconSize().width() + self.ICON_GAP
        return width

    def sizeHint(self):
        width = 2 * (self.PANEL_PADDING + self._padding) + self._content_width() + self.MARKER_SPACE
        return QSize(width, super().sizeHint().height())

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, event):
        painter = QPainter(self)
        box = self.rect().adjusted(self.PANEL_PADDING, 0, -self.PANEL_PADDING, 0)
        if self.underMouse():
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.palette().button())
            painter.drawRoundedRect(box, self._padding, self._padding)
        x = box.left() + self._padding
        if not self.icon().isNull():
            size = self.iconSize()
            self.icon().paint(painter, QRect(x, (self.height() - size.height()) // 2,
                                             size.width(), size.height()))
            x += size.width() + self.ICON_GAP
        painter.setPen(self.palette().buttonText().color())
        painter.drawText(QRect(x, 0, box.right() - x, self.height()), Qt.AlignmentFlag.AlignVCenter,
                         self.text())
        # The glyph's ink is columns 6-9 of its 16px box; Komodo's ends 2px
        # before the button padding.
        marker_x = box.right() + 1 - self._padding - self.MARKER_SPACE - 2
        self._marker.paint(painter, QRect(marker_x, (self.height() - 16) // 2, 16, 16))
        painter.end()

    # QToolButton.setMenu() makes sizeHint reserve room for Qt's own menu
    # indicator, so the menu is kept and shown here instead.
    def setMenu(self, menu):
        self._menu = menu

    def menu(self):
        return self._menu

    def setPopupMode(self, _mode):
        pass

    def _popup(self):
        """position="before_end": above the button, right edges aligned."""
        if self._menu is None:
            return
        hint = self._menu.sizeHint()
        self._menu.exec(self.mapToGlobal(QPoint(self.width() - hint.width(), -hint.height())))


class Crumb(QAbstractButton):
    """One `.breadcrumb` toolbarbutton, painted with the breadcrumbs skin's
    geometry: icon, icon margin, text box (padding + rounded hover
    background), then the arrow glyph with its own margins."""

    def __init__(self, label, icon, icon_gap, style, parent=None):
        super().__init__(parent)
        self.setText(label)
        self._icon = icon
        self._icon_gap = icon_gap
        self._style = style
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def _text_width(self):
        return self.fontMetrics().horizontalAdvance(self.text())

    def sizeHint(self):
        st = self._style
        arrow_w = QFontMetrics(st["arrow_font"]).horizontalAdvance(st["arrow"])
        width = (st["margin_left"] + 14 + self._icon_gap + 2 * st["text_pad"]
                 + self._text_width() + st["arrow_margin"] * 2 + arrow_w)
        return QSize(width, self.fontMetrics().height() + 2 * st["text_pad"])

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, _event):
        st = self._style
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        h = self.height()
        x = st["margin_left"]
        self._icon.paint(painter, QRect(x, (h - 14) // 2, 14, 14))
        x += 14 + self._icon_gap
        text_w = self._text_width() + 2 * st["text_pad"]
        text_h = self.fontMetrics().height() + 2 * st["text_pad"]
        text_rect = QRect(x, (h - text_h) // 2, text_w, text_h)
        if self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(st["hover_bg"])
            painter.drawRoundedRect(text_rect, st["radius"], st["radius"])
        painter.setPen(st["hover_fg"] if self.underMouse() else st["fg"])
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, self.text())
        x += text_w + st["arrow_margin"]
        painter.setFont(st["arrow_font"])
        painter.setPen(st["arrow_color"])
        painter.drawText(QRect(x, 0, self.width() - x, h), Qt.AlignmentFlag.AlignVCenter, st["arrow"])
        painter.end()


class OverflowCrumb(QAbstractButton):
    """`breadcrumbOverflowBtn`: the "..." toolbarbutton Komodo shows before
    the crumbs once leading ones are collapsed; its menu lists them."""

    WIDTH = 21  # measured in Komodo 12.10
    TEXT_X = 2  # the first dot's ink starts 3px into the button

    def __init__(self, style, parent=None):
        super().__init__(parent)
        self.setText("...")
        self._style = style
        self.setObjectName("breadcrumbOverflowBtn")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def sizeHint(self):
        return QSize(self.WIDTH, self.fontMetrics().height() + 2 * self._style["text_pad"])

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, _event):
        st = self._style
        painter = QPainter(self)
        painter.setPen(st["hover_fg"] if self.underMouse() else st["fg"])
        painter.drawText(QRect(self.TEXT_X, 0, self.width() - self.TEXT_X, self.height()),
                         Qt.AlignmentFlag.AlignVCenter, self.text())
        painter.end()


def _css_px(value, default=0):
    try:
        return int(float(str(value).replace("px", "").split()[0]))
    except (ValueError, IndexError):
        return default


class Breadcrumbs(QWidget):
    """modules/breadcrumbs: one crumb per path segment of the current file.
    Clicking a folder crumb lists that folder; picking a file opens it.
    Leading crumbs that don't fit are hidden, as Komodo's
    `.breadcrumb.overflown { visibility: collapse }` does."""

    open_requested = Signal(str)
    # A folder's menu items and modifier clicks (doCommandFastOpen,
    # doCommandFind, doCommandShowPlaces), each with the folder.
    fast_open_requested = Signal(str)
    find_requested = Signal(str)
    show_in_places_requested = Signal(str)
    # The file crumb: the tab context menu, at this global position.
    file_menu_requested = Signal(QPoint)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("breadcrumbBar")
        self._path = None
        self._language = None
        # Never force the statusbar wider; overflow is handled by hiding.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        css = komodo_stylesheet()
        colors = load_colors()
        folder_rule = css.rule('[anonid="breadcrumbBar"] .breadcrumb.folder .breadcrumb-icon')
        icon_color = QColor(colors["icons"])
        icon_color.setAlphaF(float(folder_rule.get("opacity", 1)))
        self._folder_icon = _tinted_svg(FOLDER_ICON_PATH, 14, icon_color)
        self._folder_gap = _css_px(folder_rule.get("margin-right"), 2)
        self._file_gap = _css_px(
            css.value('[anonid="breadcrumbBar"] .breadcrumb .toolbarbutton-icon', "margin-right"), 4
        )
        text_rule = css.rule('[anonid="breadcrumbBar"] .breadcrumb .toolbarbutton-text')
        hover_rule = css.rule('[anonid="breadcrumbBar"] .breadcrumb:hover .toolbarbutton-text')
        arrow_rule = css.rule('[anonid="breadcrumbBar"] .breadcrumb .breadcrumb-arrow')
        fg = QColor(colors["foreground"])
        fg.setAlphaF(float(css.value("#komodo_main statusbar .toolbarbutton-text", "opacity", 1)))
        arrow_font = QFont(icons.font_family())
        arrow_font.setPixelSize(_css_px(arrow_rule.get("font-size"), 14))
        arrow_margins = [_css_px(v) for v in arrow_rule.get("margin", "0 2px").split()]
        self._style = {
            "fg": fg,
            "hover_fg": QColor(hover_rule["color"]),
            "hover_bg": QColor(hover_rule["background"]),
            "radius": _css_px(text_rule.get("border-radius"), 2),
            "text_pad": _css_px(text_rule.get("padding"), 2),
            "arrow": icons.css_glyph(css.value(".breadcrumb-arrow:before", "content")),
            "arrow_font": arrow_font,
            "arrow_color": QColor(arrow_rule["color"]),
            "arrow_margin": arrow_margins[1] if len(arrow_margins) > 1 else arrow_margins[0],
            "margin_left": 0,
        }
        self._first_margin = _css_px(
            css.value('[anonid="breadcrumbBar"] .breadcrumb.first-child', "margin-left"), 6
        )
        self._crumbs = []
        self._overflow = OverflowCrumb(self._style, self)
        self._overflow.hide()
        self._overflow.clicked.connect(self._show_overflow_menu)
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(
            _css_px(css.value('[anonid="breadcrumbBar"]', "margin", "0 0 0 4px").split()[-1]), 0, 0, 0
        )
        self._layout.setSpacing(0)
        self._layout.addWidget(self._overflow)
        self._layout.addStretch(1)

    def set_path(self, path, language_name=None):
        self._path, self._language = path, language_name
        for crumb in self._crumbs:
            self._layout.removeWidget(crumb)
            crumb.deleteLater()
        self._crumbs = []
        if not path:
            return
        path = os.path.abspath(path)
        parts = []
        head = path
        while True:
            head, tail = os.path.split(head)
            if not tail:
                parts.append(("(root)", head))
                break
            parts.append((tail, os.path.join(head, tail)))
        parts.reverse()
        for i, (label, crumb_path) in enumerate(parts):
            is_file = i == len(parts) - 1
            style = dict(self._style, margin_left=self._first_margin if i == 0 else 0)
            crumb = Crumb(
                label,
                file_icon(language_name) if is_file else self._folder_icon,
                self._file_gap if is_file else self._folder_gap,
                style,
            )
            menu_dir = os.path.dirname(crumb_path) if is_file else crumb_path
            crumb.clicked.connect(lambda _checked=False, b=crumb, d=menu_dir, f=is_file: self._crumb_clicked(b, d, f))
            crumb.crumb_path = crumb_path
            crumb.menu_dir = menu_dir
            self._layout.insertWidget(len(self._crumbs) + 1, crumb)
            self._crumbs.append(crumb)
        self._update_overflow()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_overflow()

    def _set_first_margin(self, crumb, first):
        margin = self._first_margin if first else 0
        if crumb._style["margin_left"] != margin:
            crumb._style = dict(crumb._style, margin_left=margin)
            crumb.updateGeometry()
            crumb.update()

    def _update_overflow(self):
        """breadcrumbs.js checkOverflow(): when the crumbs don't fit, show
        the overflow button and collapse crumbs from the start until the
        rest fits; the first one left gets the `.first-child` margin."""
        available = self.width() - self._layout.contentsMargins().left()
        widths = [c.sizeHint().width() - c._style["margin_left"] for c in self._crumbs]
        hidden = 0
        if sum(widths) + self._first_margin > available:
            # Collapse from the start; the file crumb always stays.
            width = OverflowCrumb.WIDTH + sum(widths) + self._first_margin
            while width > available and hidden < len(self._crumbs) - 1:
                width -= widths[hidden]
                hidden += 1
        for i, crumb in enumerate(self._crumbs):
            self._set_first_margin(crumb, i == hidden)
            crumb.setVisible(i >= hidden)
        self._overflow.setVisible(hidden > 0)

    def overflown_crumbs(self):
        return [c for c in self._crumbs if c.isHidden()]

    def _show_overflow_menu(self):
        """drawOverflowMenu(): one submenu per collapsed crumb, listing
        that folder."""
        menu = QMenu(self)
        for crumb in self.overflown_crumbs():
            sub = menu.addMenu(self._folder_icon, crumb.text())
            sub.setProperty("folderItem", True)
            sub.aboutToShow.connect(lambda m=sub, d=crumb.menu_dir: m.isEmpty() and self._fill_menu(m, d))
        menu.exec(self._overflow.mapToGlobal(self._overflow.rect().topLeft()))

    def open_crumb_menu(self):
        """do_cmd_openCrumbMenu: the menu of the file's folder, for the
        keyboard."""
        if len(self._crumbs) < 2:
            return
        crumb = self._crumbs[-2]
        self._show_menu(crumb if crumb.isVisible() else self._overflow, crumb.menu_dir)

    def reload(self):
        """breadcrumbs reload: the crumbs drawn again."""
        if self._path:
            self.set_path(self._path, self._language)

    def _crumb_clicked(self, button, directory, is_file):
        """crumbMousedown: a file crumb shows the tab context menu; a
        folder's Ctrl+Shift+click fast-opens in it, Shift+click shows it
        in Places, Ctrl+click finds in it, a plain click lists it."""
        if is_file:
            self.file_menu_requested.emit(button.mapToGlobal(button.rect().bottomLeft()))
            return
        modifiers = QApplication.keyboardModifiers()
        ctrl = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        if ctrl and shift:
            self.fast_open_requested.emit(directory)
        elif shift:
            self.show_in_places_requested.emit(directory)
        elif ctrl:
            self.find_requested.emit(directory)
        else:
            self._show_menu(button, directory)

    def _show_menu(self, button, directory):
        menu = QMenu(self)
        self._fill_menu(menu, directory)
        menu.exec(button.mapToGlobal(button.rect().topLeft()))

    def _fill_menu(self, menu, directory):
        """drawCrumbMenuItems with the breadcrumbMenupopupTemplate's
        items: the folder's entries, then Fast Open Here, Find in Folder,
        Show in Places, Reload and the filter box."""
        try:
            names = sorted(os.listdir(directory), key=str.lower)
        except OSError:
            names = []
        dirs = [n for n in names if os.path.isdir(os.path.join(directory, n))]
        files = [n for n in names if n not in dirs]
        for name in (dirs + files)[:MAX_MENU_ENTRIES]:
            full = os.path.join(directory, name)
            if name in dirs:
                sub = menu.addMenu(self._folder_icon, name)
                sub.setProperty("folderItem", True)
                sub.aboutToShow.connect(
                    lambda m=sub, d=full: m.isEmpty() and self._fill_menu(m, d)
                )
            else:
                action = menu.addAction(name)
                action.triggered.connect(lambda _c=False, p=full: self.open_requested.emit(p))
        entries = len(menu.actions())
        if entries:
            menu.addSeparator()  # reloadSeparator, collapsed without entries
        for label, accel, signal in (("Fast Open Here", "Ctrl+Shift+Click", self.fast_open_requested),
                                     ("Find in Folder", "Ctrl+Click", self.find_requested),
                                     ("Show in Places", "Shift+Click", self.show_in_places_requested)):
            action = menu.addAction(f"{label}\t{accel}")
            action.setProperty("crumbPreserve", True)
            action.triggered.connect(lambda _c=False, s=signal, d=directory: s.emit(d))
        reload_action = menu.addAction("Reload")
        reload_action.setProperty("crumbPreserve", True)
        reload_action.triggered.connect(self.reload)
        menu.addSeparator()
        box = QLineEdit()
        box.setObjectName("breadcrumbFilter")
        box.setPlaceholderText("Filter")
        filter_action = QWidgetAction(menu)
        filter_action.setDefaultWidget(box)
        filter_action.setProperty("crumbPreserve", True)
        menu.addAction(filter_action)
        menu.setProperty("crumbEntries", entries)
        box.textChanged.connect(lambda text, m=menu: self._filter_menu(m, text))
        box.returnPressed.connect(lambda m=menu: self._activate_first(m))
        # onCrumbMenuShown: the filter has the keys; onCrumbMenuHidden: it empties.
        menu.aboutToShow.connect(lambda b=box: b.setFocus())
        menu.aboutToHide.connect(box.clear)

    @staticmethod
    def _filter_menu(menu, text):
        """onCrumbMenuFilter: the entries whose names match, case
        ignored, a space matching anything."""
        pattern = re.escape(text.lower())
        pattern = re.compile(re.sub(r"\\\s", ".*?", pattern, count=1))
        for action in menu.actions()[:menu.property("crumbEntries") or 0]:
            action.setVisible(bool(pattern.search(action.text().lower())))
        first = next((a for a in menu.actions()[:menu.property("crumbEntries") or 0] if a.isVisible()), None)
        if first is not None:
            menu.setActiveAction(first)

    @staticmethod
    def _activate_first(menu):
        action = menu.activeAction()
        entries = menu.actions()[:menu.property("crumbEntries") or 0]
        if action not in entries or not action.isVisible():
            action = next((a for a in entries if a.isVisible()), None)
        if action is None:
            return
        if action.menu() is not None:
            menu.setActiveAction(action)
            action.menu().popup(menu.actionGeometry(action).topRight() + menu.pos())
        else:
            menu.close()
            action.trigger()


class EditorStatusBar(QStatusBar):
    open_requested = Signal(str)
    # ko.statusBar.AddMessage: Komodo 12's statusbar shows no messages,
    # they go to notify (MainWindow sends them as "status-message").
    message_sent = Signal(str, int)  # text, timeout (ms, 0: none)

    # Measured against Komodo 12.10: the last panel ends 3px before the edge.
    RIGHT_MARGIN = 5

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setContentsMargins(0, 0, self.RIGHT_MARGIN, 0)
        self.setSizeGripEnabled(False)
        self._editor = None

        self.breadcrumbs = Breadcrumbs()
        self.breadcrumbs.open_requested.connect(self.open_requested)
        self.addWidget(self.breadcrumbs, 1)

        self._selection_label = QLabel()
        self._selection_label.setObjectName("statusbar-selection")
        self._line_col_label = QLabel()
        self._line_col_label.setObjectName("statusbar-line-col")
        # QLabel indents by half an "x" once the style sheet gives it a box
        # (indent -1 + a frame); XUL labels only have their margin/padding.
        for label in (self._selection_label, self._line_col_label):
            label.setIndent(0)
        pos_info = QWidget()
        pos_info.setObjectName("statusbar-pos-info")
        pos_layout = QHBoxLayout(pos_info)
        # statusbarpanel { padding: 0 4px } (toolkit global.css); XUL's
        # min-width below counts it, like Qt's minimum width does.
        pos_layout.setContentsMargins(StatusbarMenuButton.PANEL_PADDING, 0,
                                      StatusbarMenuButton.PANEL_PADDING, 0)
        pos_layout.setSpacing(0)
        pos_layout.addStretch(1)
        pos_layout.addWidget(self._selection_label)
        pos_layout.addWidget(self._line_col_label)
        min_width = komodo_stylesheet().value(
            '#komodo_main statusbar statusbarpanel[anonid="statusbar-pos-info"]', "min-width"
        )
        if min_width:
            pos_info.setMinimumWidth(int(min_width.rstrip("px")))

        # Both panels: min-width 5rem (views-editor.p.xml).
        # Gecko keeps the fractional rem (11pt = 14.67px) and floors: 73px.
        rem = self.font().pointSizeF() * self.logicalDpiY() / 72
        panel_min_width = int(5 * rem + 1e-6)
        self._encoding_button = StatusbarMenuButton()
        # Measured against Komodo: the 5rem include the panel padding.
        self._encoding_button.setMinimumWidth(panel_min_width)
        self._encoding_button.setObjectName("statusbar-encoding-label")
        self._encoding_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._encoding_button.setMenu(QMenu(self._encoding_button))
        self.encoding_changer = None  # MainWindow: change_encoding(name)
        self._fill_encoding_menu(self._encoding_button.menu(), file_encoding.HIERARCHY)

        self._language_button = StatusbarMenuButton()
        self._language_button.setObjectName("statusbar-language-menu")
        self._language_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._language_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._language_button.setMenu(QMenu(self._language_button))
        self.language_menu_filler = None
        self._language_button.menu().aboutToShow.connect(self._fill_language_menu)
        # Komodo IDE's statusbar-scc: the current file's branch, with the
        # repository's branches to switch to (scc.js loadStatusbar).
        self.scc_button = StatusbarMenuButton()
        self.scc_button.setObjectName("statusbar-scc")
        self.scc_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.scc_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.scc_button.setIcon(icons.icon("code-fork"))
        self.scc_button.setToolTip("Source Code Control Branch")
        self.scc_button.setMenu(QMenu(self.scc_button))
        self.scc_menu_filler = None  # MainWindow: SCCController.fill_branch_menu(menu)
        self.scc_button.menu().aboutToShow.connect(self._fill_scc_menu)
        self.scc_button.setVisible(False)
        # XUL statusbarpanels sit edge to edge, but QStatusBar spaces its
        # items (and resets any spacing set on its layout), so the
        # position panel and the two menu panels share one container.
        menus = QWidget()
        menus_layout = QHBoxLayout(menus)
        menus_layout.setContentsMargins(0, 0, 0, 0)
        menus_layout.setSpacing(0)
        menus_layout.addWidget(pos_info)
        menus_layout.addWidget(self._encoding_button)
        menus_layout.addWidget(self._language_button)
        menus_layout.addWidget(self.scc_button)
        self.addPermanentWidget(menus)

    def add_message_widget(self, widget):
        """Something for statusbar-message-deck-default, after the
        breadcrumbs, sharing the panel's width with them (flex="1" both,
        like Komodo IDE's symbol list)."""
        # The breadcrumbs are the first of the (non-permanent) widgets.
        self._message_widgets = getattr(self, "_message_widgets", 0) + 1
        self.insertWidget(self._message_widgets, widget, 1)

    def remove_message_widget(self, widget):
        self.removeWidget(widget)
        self._message_widgets = max(0, getattr(self, "_message_widgets", 0) - 1)

    _message = ""

    def showMessage(self, text, timeout=0):
        self._message = text or ""
        if text:
            self.message_sent.emit(text, timeout)
        self.messageChanged.emit(self._message)

    def currentMessage(self):
        return self._message

    def clearMessage(self):
        if self._message:
            self._message = ""
            self.messageChanged.emit("")

    def _fill_encoding_menu(self, menu, items):
        """ko.widgets.getEncodingPopup: the encodings, by category."""
        for item in items:
            if isinstance(item[1], list):
                self._fill_encoding_menu(menu.addMenu(item[0]), item[1])
            else:
                action = menu.addAction(item[1])
                action.triggered.connect(lambda _c=False, name=item[0]: self._encoding_chosen(name))

    def _encoding_chosen(self, name):
        if self.encoding_changer is not None:
            self.encoding_changer(name)

    def _fill_language_menu(self):
        """statusbar-filetype-menu: the same list as View > View as Language."""
        menu = self._language_button.menu()
        menu.clear()
        if self.language_menu_filler is not None:
            self.language_menu_filler(menu)

    def _fill_scc_menu(self):
        menu = self.scc_button.menu()
        menu.clear()
        if self.scc_menu_filler is not None:
            self.scc_menu_filler(menu)

    def set_editor(self, editor):
        if self._editor is not None:
            try:
                self._editor.updateUi.disconnect(self._update_position)
            except (RuntimeError, TypeError):
                pass
        self._editor = editor
        if editor is None:
            self.breadcrumbs.set_path(None)
            return
        editor.updateUi.connect(self._update_position)
        self.refresh()

    def refresh(self):
        """Re-read file path and language of the current editor (after
        open/save-as/language change)."""
        editor = self._editor
        if editor is None:
            return
        language = editor.language_name()
        self.breadcrumbs.set_path(editor.filepath, language)
        self._encoding_button.setText(file_encoding.info(getattr(editor, "encoding", "utf-8")).short_name)
        self._language_button.setText(language or "Text")
        self._language_button.setIcon(file_icon(language))
        self._update_position()

    def _update_position(self, *_args):
        editor = self._editor
        if editor is None:
            return
        pos = editor.currentPos()
        start, end = editor.selectionStart(), editor.selectionEnd()
        if start != end:
            chars = editor.countCharacters(start, end)
            text = f"Sel: {chars} ch"
            if chars != end - start:
                text += f", {end - start} by"
            last_line = editor.lineFromPosition(editor.positionBefore(end))
            text += f", {abs(last_line - editor.lineFromPosition(start)) + 1} ln"
        else:
            # Komodo shows the raw position only in dev builds; 12.10-devel
            # is what qtedit is compared against, so keep it.
            text = f"Pos: {pos}"
        self._selection_label.setText(text)
        line = editor.lineFromPosition(pos) + 1
        column = editor.column(pos) + 1
        self._line_col_label.setText(f"Ln: {line} Col: {column}")

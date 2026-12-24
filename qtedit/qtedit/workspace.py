"""Komodo's workspace panes (<ko-pane>, see komodo.p.xul's #komodo-hbox).

The main window is laid out the way komodo.p.xul does it:

    workspace_left_area | editor (+ statusbar, find frame) | workspace_right_area
                        | workspace_bottom_area             |

Each pane is a tab strip over a stack of widgets ("ko-widgets"), and the
whole pane collapses rather than being a free-floating dock. Pane tabs use
the IcoMoon glyph Komodo's skin assigns to that widget id
(`tab[widget="placesViewbox"]:before { content: "\\e9dc" }`), so the ids
passed to add_widget() are Komodo's own where one exists.
"""
import math
import os
import zipfile

from PySide6.QtCore import QByteArray, QMimeData, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QFont, QFontMetricsF, QIcon, QPainter, QPen, QRawFont
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QAbstractButton, QApplication, QBoxLayout, QHBoxLayout, QLabel, QMenu,
                               QSizePolicy, QSplitter,
                               QStackedWidget, QStyle, QStyleOptionTab, QStylePainter, QTabBar,
                               QToolButton, QVBoxLayout, QWidget)

from qtedit import icons
from qtedit.skin.css import komodo_stylesheet

# Pane layout types (ko-pane[type=...], the ui.tabs.sidepanes.*.layout
# prefs): side panes default to icon-only tabs, the bottom pane to icon +
# label. "vertical" has rotated labels along the pane's outer edge,
# "sidebar" the current widget's name with a list of the others.
TYPE_ICONS = "icons"
TYPE_HORIZONTAL = "horizontal"
TYPE_VERTICAL = "vertical"
TYPE_SIDEBAR = "sidebar"
TYPES = (TYPE_SIDEBAR, TYPE_VERTICAL, TYPE_HORIZONTAL, TYPE_ICONS)
# The pref per pane (uilayout.setTabPaneLayout).
LAYOUT_PREFS = {
    "workspace_left_area": "ui.tabs.sidepanes.left.layout",
    "workspace_right_area": "ui.tabs.sidepanes.right.layout",
    "workspace_bottom_area": "ui.tabs.sidepanes.bottom.layout",
}


ICON_GLYPH_PX = 14  # tab[widget="..."] { font-size: 14px }
# What a widget drag carries (pane.xml's dragstart): the widget's id.
WIDGET_MIME = "application/x-komodo-widget"
ICONS_JAR = os.path.join(icons.KOMODO_ROOT, "src", "modules", "icomoon", "content", "icons.jar")
UNDERLINE = 2  # tab border-bottom, reserved on every tab
# A labelled tab (the bottom pane): `tab { padding: 2px 6px }`, the glyph,
# `tab[widget] .tab-text { margin-left: 4px }`, the label and its right
# margin, measured against Komodo 12.10.
TAB_PADDING = 6
TAB_TEXT_GAP = 4
TAB_TEXT_RIGHT = 4


def _widget_glyph_px(widget_id):
    value = komodo_stylesheet().value(f'tab[widget="{widget_id}"]', "font-size")
    return int(value.rstrip("px")) if value else ICON_GLYPH_PX


def widget_glyph(widget_id, fallback_name=None):
    """The QIcon Komodo's skin gives a pane tab for `widget_id`."""
    content = komodo_stylesheet().value(f'tab[widget="{widget_id}"]:before', "content")
    if content:
        return icons.glyph(icons.css_glyph(content))
    if fallback_name:
        return icons.icon(fallback_name)
    return icons.glyph(" ")


def gecko_baseline(top, height, font):
    """Where Gecko puts the baseline of one line of text centred in a box:
    a line box of the font's ascent and descent, each rounded up, centred
    with the odd pixel going down. Qt's AlignVCenter can land 1px off.

    The metrics are taken at the font's CSS size: Qt renders 11pt at a
    whole 15px, Gecko lays it out at 14.67px."""
    # Design metrics: full hinting rounds Qt's ascent up to a whole pixel.
    unhinted = QFont(font)
    unhinted.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    metrics = QFontMetricsF(unhinted)
    scale = 1.0
    if font.pixelSize() <= 0:
        rendered = QRawFont.fromFont(font).pixelSize()
        if rendered > 0:
            scale = font.pointSizeF() * 96 / 72 / rendered
    ascent = math.ceil(metrics.ascent() * scale - 1e-6)
    descent = math.ceil(metrics.descent() * scale - 1e-6)
    return top + (height - ascent - descent + 1) // 2 + ascent


class KoPaneTabBar(QTabBar):
    """A pane's tab strip. In an icon pane (ko-pane[type="icons"]) each
    tab is the widget's IcoMoon glyph as `tab:before` content, 14px and
    centred in its share of the pane's width (`-moz-box-flex: 1`); the
    strip keeps the editor tabs' height. The style draws only the tab
    shape (background, underline), the glyph is painted here."""

    def __init__(self, pane_type, parent=None):
        super().__init__(parent)
        self.pane = None  # the KoPane, for dragging tabs while customizing
        self._press = None
        self._icons = pane_type == TYPE_ICONS
        self._glyphs = []  # (codepoint, px) per tab, icon panes only
        self._strip_height = None

    def set_glyph(self, index, widget_id, fallback_name=None):
        content = komodo_stylesheet().value(f'tab[widget="{widget_id}"]:before', "content")
        glyph = (icons.css_glyph(content), _widget_glyph_px(widget_id)) if content else None
        self._glyphs.insert(index, (glyph, fallback_name))

    def tabRemoved(self, index):
        if index < len(self._glyphs):
            self._glyphs.pop(index)
        super().tabRemoved(index)

    def contextMenuEvent(self, event):
        """A tab's contextmenu: the pane's tabs_popup."""
        index = self.tabAt(event.pos())
        if self.pane is not None and index >= 0:
            self.pane.tab_context_menu.emit(self.pane.widget_ids()[index], event.globalPos())
            event.accept()
            return
        super().contextMenuEvent(event)

    def mousePressEvent(self, event):
        self._press = event.position().toPoint() if self.pane and self.pane.customizing else None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        """Customizing: dragging a tab drags its widget (dragstart)."""
        if (self._press is not None and (event.position().toPoint() - self._press).manhattanLength()
                >= QApplication.startDragDistance()):
            index = self.tabAt(self._press)
            self._press = None
            if index >= 0:
                self.pane.start_drag(self.pane.widget_ids()[index])
            return
        super().mouseMoveEvent(event)

    def _file_tab_height(self):
        """Height of a file tab (`tab { padding: 2px 6px }`), which the
        icon tabs share in Komodo despite their own 6px padding."""
        if self._strip_height is None:
            probe = QTabBar()
            probe.setProperty("koTabs", True)
            probe.addTab("x")
            probe.ensurePolished()
            self._strip_height = probe.tabSizeHint(0).height()
            probe.deleteLater()
        return self._strip_height

    def _labelled(self, index):
        """A tab with both glyph and label, which Qt would centre and space
        its own way."""
        return not self._icons and bool(self.tabText(index)) and not self.tabIcon(index).isNull()

    def _glyph_px(self, index):
        glyph = self._glyphs[index][0] if index < len(self._glyphs) else None
        return glyph[1] if glyph else ICON_GLYPH_PX

    def _glyph_advance(self, index):
        """The `tab:before` box: the glyph's own advance (IcoMoon glyphs
        differ), or the icon size for a fallback icon."""
        glyph = self._glyphs[index][0] if index < len(self._glyphs) else None
        if glyph is None:
            return ICON_GLYPH_PX
        font = QFont(icons.font_family())
        font.setPixelSize(glyph[1])
        return int(QFontMetricsF(font).horizontalAdvance(glyph[0]))

    def tabSizeHint(self, index):
        hint = super().tabSizeHint(index)
        if self._labelled(index):
            hint.setWidth(TAB_PADDING + self._glyph_advance(index) + TAB_TEXT_GAP
                          + self.fontMetrics().horizontalAdvance(self.tabText(index))
                          + TAB_TEXT_RIGHT + TAB_PADDING)
        if self._icons:
            hint.setHeight(self._file_tab_height())
            visible = [i for i in range(self.count()) if self.isTabVisible(i)]
            if index in visible and self.width() > 0:
                # Flexed boxes share the width with the spare pixels going
                # to the last ones (61 + 62 for 123px), unlike Qt's
                # expanding tabs, which give them to the first.
                n, k, width = len(visible), visible.index(index), self.width()
                hint.setWidth(width * (k + 1) // n - width * k // n)
        return hint

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._icons:
            # Tab widths depend on the bar's width: lay them out again.
            self.setIconSize(self.iconSize())

    def minimumTabSizeHint(self, index):
        hint = super().minimumTabSizeHint(index)
        if self._icons:
            return QSize(ICON_GLYPH_PX, hint.height())
        return hint

    def paintEvent(self, event):
        if not self._icons and not any(self._labelled(i) for i in range(self.count())):
            return super().paintEvent(event)
        painter = QStylePainter(self)
        color = QColor(komodo_stylesheet().value('tab[widget="placesViewbox"]:before', "color", "#ffffff"))
        text_color = QColor(komodo_stylesheet().value("tab", "color", "#ffffff"))
        for index in range(self.count()):
            if not self.isTabVisible(index):
                continue
            option = QStyleOptionTab()
            self.initStyleOption(option, index)
            painter.drawControl(QStyle.ControlElement.CE_TabBarTabShape, option)
            glyph, fallback = self._glyphs[index] if index < len(self._glyphs) else (None, None)
            rect = option.rect.adjusted(0, 0, 0, -UNDERLINE)
            if self._labelled(index):
                self._paint_labelled(painter, index, rect, glyph, color, text_color)
                continue
            if glyph is not None:
                self._paint_glyph(painter, rect, *glyph, color)
                continue
            icon = self.tabIcon(index)
            px = ICON_GLYPH_PX
            box = QRect(rect.left() + (rect.width() - px + 1) // 2,
                        rect.top() + (rect.height() - px) // 2, px, px)
            icon.paint(painter, box, Qt.AlignmentFlag.AlignCenter)

    def _paint_labelled(self, painter, index, rect, glyph, color, text_color):
        """Glyph, then the label, from the tab's left padding."""
        px = self._glyph_px(index)
        glyph_rect = QRect(rect.left() + TAB_PADDING, rect.top(), px, rect.height())
        if glyph is not None:
            codepoint = glyph[0]
            font = QFont(icons.font_family())
            font.setPixelSize(px)
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setFont(font)
            painter.setPen(color)
            painter.drawText(QPointF(glyph_rect.left(), gecko_baseline(rect.top(), rect.height(), font)),
                             codepoint)
            painter.restore()
        else:
            box = QRect(glyph_rect.left(), rect.top() + (rect.height() - px) // 2, px, px)
            self.tabIcon(index).paint(painter, box, Qt.AlignmentFlag.AlignCenter)
        painter.save()
        painter.setFont(self.font())
        painter.setPen(text_color)
        x = glyph_rect.left() + self._glyph_advance(index) + TAB_TEXT_GAP
        painter.drawText(QPointF(x, gecko_baseline(rect.top(), rect.height(), self.font())),
                         self.tabText(index))
        painter.restore()

    @staticmethod
    def _paint_glyph(painter, rect, codepoint, px, color):
        """The glyph as Gecko lays out `tab:before`: a line box of the
        font's ascent and descent, each rounded up (13.125 + 0.875 -> 14 +
        1 for IcoMoon at 14px), centred in the tab with the odd pixel
        going left and down, the text on its baseline. Qt's AlignCenter
        would put the baseline 1px higher."""
        font = QFont(icons.font_family())
        font.setPixelSize(px)
        metrics = QFontMetricsF(font)
        advance = round(metrics.horizontalAdvance(codepoint))
        left = rect.left() + (rect.width() - advance + 1) // 2
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(font)
        painter.setPen(color)
        painter.drawText(QPointF(left, gecko_baseline(rect.top(), rect.height(), font)), codepoint)
        painter.restore()


def _jar_svg(name):
    """An IcoMoon SVG of src/modules/icomoon's icons.jar, or None."""
    try:
        with zipfile.ZipFile(ICONS_JAR) as jar:
            return jar.read(f"skin/{name}.svg").decode("utf-8")
    except (OSError, KeyError):
        return None


class _DropTarget(QWidget):
    """pane.xml's .pane-drop-target over a customizing pane: the current
    widget as a dashed placeholder with the move icon, to drag it away; a
    drop area with the download icon while a widget is being dragged."""

    _svgs = {}

    def __init__(self, pane):
        super().__init__(pane)
        self._pane = pane
        self._press = None
        self.setMouseTracking(True)
        self._hover = False
        css = komodo_stylesheet()
        self._background = QColor(32, 32, 36, 178)
        value = css.value("ko-pane .pane-drop-target", "background-color")
        if value and value.startswith("rgba("):
            r, g, b, a = (float(v) for v in value[5:-1].split(","))
            self._background = QColor(int(r), int(g), int(b), int(a * 255))
        self._border = QColor("#303036")
        self._special = QColor("#3f8aff")
        placeholder = css.value("ko-pane:not([ko-pane-drag-status]) .pane-drop-placeholders > :not(splitter)",
                                "border")
        if placeholder:
            self._border = QColor(placeholder.split()[-1])
        hover = css.value("ko-pane:not([ko-pane-drag-status]) .pane-drop-placeholders > :not(splitter):hover",
                          "border-color")
        if hover:
            self._special = QColor(hover)

    def _renderer(self, name):
        if name not in self._svgs:
            text = _jar_svg(name)
            if text is not None:
                # scheme-color=special
                text = text.replace('fill="#000000"', f'fill="{self._special.name()}"')
            self._svgs[name] = QSvgRenderer(QByteArray(text.encode())) if text else None
        return self._svgs[name]

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), self._background)
        status = self._pane.drag_status
        inner = self.rect().adjusted(2, 2, -2, -2)  # margin: 2px
        if status is None:
            if self._pane.current_widget_id() is not None:
                painter.setPen(QPen(self._special if self._hover else self._border, 2, Qt.PenStyle.DashLine))
                painter.drawRect(QRectF(inner).adjusted(1, 1, -1, -1))
            icon = "move"
        else:
            if status == "dragover":
                painter.setPen(QPen(self._special, 2, Qt.PenStyle.DashLine))
                painter.drawRect(QRectF(self.rect()).adjusted(1, 1, -1, -1))
            icon = "download3"
        renderer = self._renderer(icon)
        if renderer is not None and (status is not None or self._pane.current_widget_id() is not None):
            size = 48
            renderer.render(painter, QRectF(inner.center().x() - size / 2, inner.center().y() - size / 2,
                                            size, size))

    def enterEvent(self, event):
        self._hover = True
        self.update()

    def leaveEvent(self, event):
        self._hover = False
        self.update()

    def mousePressEvent(self, event):
        self._press = event.position().toPoint()

    def mouseMoveEvent(self, event):
        if (self._press is not None and (event.position().toPoint() - self._press).manhattanLength()
                >= QApplication.startDragDistance()):
            self._press = None
            widget_id = self._pane.current_widget_id()
            if widget_id is not None:
                self._pane.start_drag(widget_id)

    def mouseReleaseEvent(self, event):
        self._press = None


class SidebarHeader(QWidget):
    """scrolltabs.xml's tabs-droplist, the tab strip of a "sidebar" pane:
    the current widget's name and a button listing the pane's widgets
    (checked: the current one) to switch to."""

    def __init__(self, pane):
        super().__init__()
        self.pane = pane
        self.setObjectName("koSidebarTabs")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.label = QLabel()
        self.label.setObjectName("koSidebarLabel")
        self.button = QToolButton()
        self.button.setObjectName("tabs-list")
        self.button.setAutoRaise(True)
        self.button.setToolTip("List all tabs")
        self.button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.button.setIcon(icons.glyph(icons.css_glyph(
            komodo_stylesheet().value(".tabs-select-button > .toolbarbutton-icon-box:before", "content")
            or '"\\e01c"')))
        self.menu = QMenu(self.button)
        self.menu.aboutToShow.connect(self._fill_menu)
        self.button.setMenu(self.menu)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.label, 1)
        layout.addWidget(self.button)

    def sizeHint(self):
        hint = super().sizeHint()
        hint.setHeight(max(hint.height(), self.pane._tabs._file_tab_height()))
        return hint

    def update_label(self):
        widget_id = self.pane.current_widget_id()
        labels = dict(self.pane.visible_widgets())
        self.label.setText(labels.get(widget_id, ""))

    def _fill_menu(self):
        """getTabList: a checkbox item per widget."""
        self.menu.clear()
        current = self.pane.current_widget_id()
        for widget_id, label in self.pane.visible_widgets():
            action = self.menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(widget_id == current)
            action.triggered.connect(lambda _checked=False, w=widget_id: self.pane.show_widget(w))


class PaneCloseButton(QAbstractButton):
    """tabs' `panel-close-button` (.tabs-closebutton): the close glyph at
    16px at the end of the bottom pane's tab strip; it collapses the pane.
    The side panes hide it (#workspace_left_area .tabs-closebutton)."""

    PX = 16

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("panel-close-button")
        css = komodo_stylesheet()
        self._glyph = icons.css_glyph(css.value(".tabs-closebutton:before", "content") or '"\\ed6e"')
        self._color = QColor(css.value(".tabs-closebutton:before", "color", "#ffffff"))
        self.setToolTip("Close Pane")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self):
        return QSize(self.PX, self.PX)

    def paintEvent(self, _event):
        font = QFont(icons.font_family())
        font.setPixelSize(self.PX)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(font)
        painter.setPen(self._color)
        painter.drawText(QPointF(0, gecko_baseline(0, self.height(), font)), self._glyph)
        painter.end()


class _TabPage(QSplitter):
    """A tab's tabpanel: its widgets, split (widget_splitter), stacked
    in a side pane and side by side in the bottom one."""


class KoPane(QWidget):
    # A widget dragged onto this pane while customizing: its id.
    widget_dropped = Signal(str)
    # A tab's context menu: the widget's id, the global position.
    tab_context_menu = Signal(str, object)
    _customizing_panes = []

    def __init__(self, pane_id, pane_type, parent=None):
        super().__init__(parent)
        self.setObjectName(pane_id)
        self._type = pane_type
        self._ids = []  # per tab: its first widget's id
        self._groups = {}  # tab id -> the tab's widget ids, the tab's own first
        self._widgets = {}  # widget id -> widget
        self._widget_labels = {}  # widget id -> label
        self._fallbacks = {}  # widget id -> glyph fallback name
        self.customizing = False
        self.drag_status = None  # ko-pane-drag-status: None, "waiting", "dragover"
        self._drop_target = None

        self._position = {"workspace_left_area": "left", "workspace_right_area": "right"}.get(
            pane_id, "bottom")
        self._labels = []  # per tab
        self._tabs = KoPaneTabBar(pane_type)
        self._tabs.pane = self
        self._tabs.setProperty("koTabs", True)
        self._tabs.setProperty("koPaneType", pane_type)
        self._tabs.setProperty("koPanePosition", self._position)
        self._tabs.setDrawBase(False)
        self._tabs.setDocumentMode(True)
        # ko-pane[type="icons"] tab { -moz-box-flex: 1 }: icon tabs share
        # the pane's width instead of packing to the left.
        # KoPaneTabBar sizes icon tabs to their exact share itself.
        self._tabs.setExpanding(False)
        self._tabs.currentChanged.connect(self._on_tab_changed)

        self._close_button = PaneCloseButton(self)
        self._close_button.clicked.connect(self.hide)

        self._stack = QStackedWidget()
        self._sidebar = SidebarHeader(self)
        self._sidebar.hide()

        # tabs over the widgets; vertical tabs beside them, on the
        # window's outer edge (#workspace_right_area[type="vertical"]
        # .pane-container's reversed direction).
        self._tab_box = QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self._tab_box.setContentsMargins(0, 0, 0, 0)
        self._tab_box.setSpacing(0)
        self._tab_box.addWidget(self._tabs)
        self._tab_box.addStretch(0)
        self._layout = QBoxLayout(QBoxLayout.Direction.TopToBottom, self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        self._layout.addWidget(self._sidebar)
        self._layout.addLayout(self._tab_box)
        self._layout.addWidget(self._stack, 1)
        if pane_type != TYPE_ICONS:
            self.set_type(pane_type)

    def pane_type(self):
        return self._type

    def set_type(self, pane_type):
        """uilayout._setTabPaneLayoutForTabbox: switch the tab style."""
        if pane_type not in TYPES:
            return
        self._type = pane_type
        vertical = pane_type == TYPE_VERTICAL
        tabs = self._tabs
        tabs._icons = pane_type == TYPE_ICONS
        tabs.setProperty("koPaneType", pane_type)
        if vertical:
            # rotation 270 on the left (and bottom), 90 on the right
            right = self._position == "right"
            tabs.setShape(QTabBar.Shape.RoundedEast if right else QTabBar.Shape.RoundedWest)
            self._layout.setDirection(QBoxLayout.Direction.RightToLeft if right
                                      else QBoxLayout.Direction.LeftToRight)
            self._tab_box.setDirection(QBoxLayout.Direction.TopToBottom)
            self._tab_box.setStretch(1, 1)
            # setShape keeps the horizontal policy: the bar's whole length
            # would become the pane's minimum height.
            tabs.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        else:
            tabs.setShape(QTabBar.Shape.RoundedNorth)
            tabs.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
            self._layout.setDirection(QBoxLayout.Direction.TopToBottom)
            self._tab_box.setStretch(1, 0)
        tabs.setVisible(pane_type != TYPE_SIDEBAR)
        self._sidebar.setVisible(pane_type == TYPE_SIDEBAR)
        for index, label in enumerate(self._labels):
            self._style_tab(index, label)
        tabs.style().unpolish(tabs)
        tabs.style().polish(tabs)
        tabs.updateGeometry()
        self._sidebar.update_label()
        self._place_close_button()

    def _style_tab(self, index, label):
        """The tab's text and icon for the pane type: icon panes only the
        glyph; side panes' other types only the label (`:not([type=
        "icons"]) tab:before { display: none }`), the bottom pane both."""
        self._tabs.setTabText(index, "" if self._type == TYPE_ICONS else label)
        side = self._position != "bottom"
        if side and self._type != TYPE_ICONS:
            self._tabs.setTabIcon(index, QIcon())
        else:
            widget_id = self._ids[index]
            self._tabs.setTabIcon(index, widget_glyph(widget_id, self._fallbacks.get(widget_id)))

    def _orientation(self):
        return Qt.Orientation.Horizontal if self._position == "bottom" else Qt.Orientation.Vertical

    def add_widget(self, widget_id, label, widget, glyph_fallback=None, visible=True, tab=None,
                   before=None):
        """Add a ko-widget, as a new tab or (`tab`: a widget id of an
        existing tab) into that tab, before the widget `before` or at its
        end (pane.xml addWidget's tab and insertBefore). Hidden
        (visible=False) widgets keep their tab slot and appear via
        show_widget(), like Komodo's debug session and find results
        widgets that only exist while in use."""
        self._widgets[widget_id] = widget
        self._widget_labels[widget_id] = label
        self._fallbacks[widget_id] = glyph_fallback
        if tab is not None:
            head = self.tab_of(tab)
            group = self._groups[head]
            at = group.index(before) if before in group else len(group)
            group.insert(at, widget_id)
            page = self._stack.widget(self._ids.index(head))
            page.insertWidget(at, widget)
            widget.setVisible(visible)
            if at == 0:
                self._retab(head, widget_id)
            return self._ids.index(group[0])
        # The bookkeeping first: adding the first tab selects it.
        index = self._tabs.count()
        self._ids.insert(index, widget_id)
        self._groups[widget_id] = [widget_id]
        self._labels.insert(index, label)
        self._tabs.addTab("")
        self._style_tab(index, label)
        self._tabs.set_glyph(index, widget_id, glyph_fallback)
        self._tabs.setTabToolTip(index, label)
        if not visible:
            # Only ever hide here: setTabVisible(True) on a tab bar's sole
            # tab leaves the bar laid out at zero height (Qt 6.10).
            self._tabs.setTabVisible(index, False)
        page = _TabPage(self._orientation())
        page.setChildrenCollapsible(False)
        page.addWidget(widget)
        widget.setVisible(True)
        self._stack.addWidget(page)
        self._sidebar.update_label()
        return index

    def _retab(self, old_head, new_head):
        """_refreshTab: the tab follows its (new) first widget."""
        index = self._ids.index(old_head)
        group = self._groups.pop(old_head)
        self._ids[index] = new_head
        self._groups[new_head] = group
        label = self._widget_labels[new_head]
        self._labels[index] = label
        self._style_tab(index, label)
        if index < len(self._tabs._glyphs):
            self._tabs._glyphs.pop(index)
        self._tabs.set_glyph(index, new_head, self._fallbacks.get(new_head))
        self._tabs.setTabToolTip(index, label)
        self._tabs.update()
        self._sidebar.update_label()

    def widget_ids(self):
        """Every widget's id, tab by tab."""
        return [widget_id for head in self._ids for widget_id in self._groups[head]]

    def tab_ids(self):
        """Each tab's id: its first widget's."""
        return list(self._ids)

    def tab_widgets(self, widget_id):
        """The ids of the widgets in the tab holding `widget_id`."""
        return list(self._groups[self.tab_of(widget_id)])

    def tab_of(self, widget_id):
        for head, group in self._groups.items():
            if widget_id in group:
                return head
        raise KeyError(widget_id)

    def widget(self, widget_id):
        """The content widget of a widget id."""
        return self._widgets[widget_id]

    def widget_label(self, widget_id):
        return self._widget_labels.get(widget_id, "")

    def layout_state(self):
        """The pane's tabs for ui.paneLayout: a widget id per one-widget
        tab, a list of ids per combined tab."""
        return [self._groups[h][0] if len(self._groups[h]) == 1 else list(self._groups[h])
                for h in self._ids]

    def move_widget_in_tab(self, widget_id, delta):
        """Move Widget Up/Down: within its tab."""
        head = self.tab_of(widget_id)
        group = self._groups[head]
        index = group.index(widget_id)
        target = index + delta
        if not 0 <= target < len(group):
            return False
        group.insert(target, group.pop(index))
        page = self._stack.widget(self._ids.index(head))
        page.insertWidget(target, self._widgets[widget_id])
        if group[0] != head:
            self._retab(head, group[0])
        return True

    def separate_widget(self, widget_id):
        """_separateWidget: the widget in a new tab of its own, selected."""
        if len(self.tab_widgets(widget_id)) < 2:
            return False
        label, widget, fallback, visible = self.take_widget(widget_id)
        self.add_widget(widget_id, label, widget, fallback, visible=True)
        self.show_widget(widget_id)
        return True

    def combine_widget(self, widget_id, tab):
        """Combine With Tab: the widget into another tab, at its end."""
        if self.tab_of(widget_id) == self.tab_of(tab):
            return False
        label, widget, fallback, _visible = self.take_widget(widget_id)
        self.add_widget(widget_id, label, widget, fallback, tab=tab)
        self.show_widget(widget_id)
        return True

    def label(self):
        """ko-pane label: "Left Pane", or a floating pane's."""
        return self.property("koPaneLabel") or ""

    def move_tab(self, widget_id, delta):
        """_moveTabUpDown: the widget's tab one place left (-1) or
        right (+1), its widget and bookkeeping along."""
        index = self._ids.index(self.tab_of(widget_id))
        target = index + delta
        if not 0 <= target < len(self._ids):
            return False
        current = self.current_widget_id()
        bar = self._tabs
        bar.blockSignals(True)
        bar.moveTab(index, target)
        bar.blockSignals(False)
        for items in (self._ids, self._labels, bar._glyphs):
            if index < len(items):
                items.insert(target, items.pop(index))
        widget = self._stack.widget(index)
        self._stack.removeWidget(widget)
        self._stack.insertWidget(target, widget)
        if current is not None:
            bar.setCurrentIndex(self._ids.index(current))
            self._stack.setCurrentIndex(self._ids.index(current))
        bar.update()
        return True

    def take_widget(self, widget_id):
        """Remove a widget (and its tab if it was the tab's only one):
        (label, widget, glyph fallback, visible), for add_widget on
        another pane."""
        head = self.tab_of(widget_id)
        group = self._groups[head]
        index = self._ids.index(head)
        widget = self._widgets.pop(widget_id)
        label = self._widget_labels.pop(widget_id)
        fallback = self._fallbacks.pop(widget_id, None)
        if len(group) > 1:
            visible = not widget.isHidden()
            group.remove(widget_id)
            widget.setParent(None)
            if widget_id == head:
                self._retab(head, group[0])
            return label, widget, fallback, visible
        visible = self._tabs.isTabVisible(index)
        page = self._stack.widget(index)
        self._stack.removeWidget(page)
        widget.setParent(None)
        page.deleteLater()
        del self._groups[head]
        self._ids.pop(index)
        self._labels.pop(index)
        self._tabs.removeTab(index)
        self._sidebar.update_label()
        return label, widget, fallback, visible

    # Customizing (the customizing property and the drag handlers) ------

    def set_customizing(self, on):
        if on == self.customizing:
            return
        self.customizing = on
        self.setAcceptDrops(on)
        if on:
            KoPane._customizing_panes.append(self)
            self._drop_target = _DropTarget(self)
            self._place_drop_target()
            self._drop_target.show()
            self._drop_target.raise_()
        else:
            if self in KoPane._customizing_panes:
                KoPane._customizing_panes.remove(self)
            self._drop_target.deleteLater()
            self._drop_target = None
            self.drag_status = None

    def _place_drop_target(self):
        if self._drop_target is not None:
            self._drop_target.setGeometry(self._stack.geometry())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_drop_target()
        self._place_close_button()

    def _place_close_button(self):
        """At the strip's end, flush with the pane's edge, centred in the
        strip (min-height 32px, the inset underline included)."""
        button = self._close_button
        shown = (self._position == "bottom" and self._type != TYPE_VERTICAL
                 and not self._tabs.isHidden())
        button.setVisible(shown)
        if not shown:
            return
        strip = self._tabs.geometry()
        size = PaneCloseButton.PX
        button.setGeometry(self.width() - size, strip.top() + (strip.height() - size) // 2, size, size)
        button.raise_()

    def _set_drag_status(self, status):
        self.drag_status = status
        if self._drop_target is not None:
            self._drop_target.update()

    def start_drag(self, widget_id):
        """dragstart: every customizing pane waits for the drop."""
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(WIDGET_MIME, widget_id.encode())
        drag.setMimeData(mime)
        drag.setPixmap(self._widgets[widget_id].grab().scaledToWidth(
            min(200, max(1, self._stack.width()))))
        panes = list(KoPane._customizing_panes)
        for pane in panes:
            pane._set_drag_status("waiting")
        try:
            drag.exec(Qt.DropAction.MoveAction)
        finally:
            for pane in panes:  # dragend
                pane._set_drag_status(None)

    def dragEnterEvent(self, event):
        if self.customizing and event.mimeData().hasFormat(WIDGET_MIME):
            event.acceptProposedAction()
            self._set_drag_status("dragover")

    def dragMoveEvent(self, event):
        if self.customizing and event.mimeData().hasFormat(WIDGET_MIME):
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        if self.customizing:
            self._set_drag_status("waiting")

    def dropEvent(self, event):
        if not (self.customizing and event.mimeData().hasFormat(WIDGET_MIME)):
            return
        widget_id = bytes(event.mimeData().data(WIDGET_MIME)).decode()
        event.acceptProposedAction()
        self._set_drag_status("waiting")
        self.widget_dropped.emit(widget_id)

    def set_label(self, widget_id, label):
        self._widget_labels[widget_id] = label
        if widget_id not in self._ids:
            return  # not its tab's first widget
        index = self._ids.index(widget_id)
        self._tabs.setTabToolTip(index, label)
        self._labels[index] = label
        if self._type != TYPE_ICONS:
            self._tabs.setTabText(index, label)
        self._sidebar.update_label()

    def set_widget(self, widget_id, widget):
        """Replace a tab's content widget (e.g. a panel rebuilt for a new
        project), keeping its tab."""
        old = self._widgets[widget_id]
        page = self._stack.widget(self._ids.index(self.tab_of(widget_id)))
        page.replaceWidget(page.indexOf(old), widget)
        old.setParent(None)
        self._widgets[widget_id] = widget

    def set_widget_visible(self, widget_id, visible):
        head = self.tab_of(widget_id)
        group = self._groups[head]
        if len(group) > 1:
            self._widgets[widget_id].setVisible(visible)
            visible = any(not self._widgets[w].isHidden() for w in group)
        index = self._ids.index(head)
        if self._tabs.isTabVisible(index) != visible:
            self._tabs.setTabVisible(index, visible)

    def show_widget(self, widget_id):
        """Select a widget's tab and uncollapse the pane, as Komodo's
        ko.widgets.getWidgetAsync(...).show() does."""
        self.set_widget_visible(widget_id, True)
        self._tabs.setCurrentIndex(self._ids.index(self.tab_of(widget_id)))
        self.setVisible(True)

    def visible_widgets(self):
        """(widget id, label) for each widget currently shown, in tab order."""
        shown = []
        for i, head in enumerate(self._ids):
            if not self._tabs.isTabVisible(i):
                continue
            group = self._groups[head]
            shown.extend((w, self._widget_labels[w]) for w in group
                         if len(group) == 1 or not self._widgets[w].isHidden())
        return shown

    def current_widget_id(self):
        index = self._tabs.currentIndex()
        return self._ids[index] if 0 <= index < len(self._ids) else None

    def toggle(self):
        self.setVisible(not self.isVisible())

    def _on_tab_changed(self, index):
        if index >= 0:
            self._stack.setCurrentIndex(index)
        self._sidebar.update_label()


class FloatingPane(QWidget):
    """widgetFloating.xul: a window of its own holding a floating
    <ko-pane>, made over (and like) the pane its widgets came from.
    Closing it sends `closed`, upon which the widgets go home."""

    closed = Signal()
    _count = 0

    def __init__(self, parent, template, label):
        super().__init__(parent, Qt.WindowType.Tool)
        FloatingPane._count += 1
        self._quiet = False
        self.setWindowTitle(label)
        self.pane = KoPane(f"floating_pane_{FloatingPane._count}", template.pane_type())
        self.pane.setProperty("koPaneLabel", label)
        self.pane.floating = True
        self.pane._close_button.clicked.disconnect()
        self.pane._close_button.clicked.connect(self.close)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.pane)
        # createPane: the template pane's size and screen position.
        rect = template.rect()
        if rect.width() > 1 and rect.height() > 1:
            self.resize(rect.size())
            self.move(template.mapToGlobal(rect.topLeft()))
        else:
            self.resize(300, 400)

    def closeEvent(self, event):
        if not self._quiet:
            self._quiet = True
            self.closed.emit()
        super().closeEvent(event)

    def close_quietly(self):
        """Gone without sending the widgets anywhere (it is empty)."""
        self._quiet = True
        self.close()
        self.deleteLater()


def make_splitter(orientation, object_name):
    """A QSplitter styled as Komodo's .workspace_splitter."""
    splitter = QSplitter(orientation)
    splitter.setObjectName(object_name)
    splitter.setChildrenCollapsible(False)
    splitter.setProperty("koWorkspaceSplitter", True)
    return splitter

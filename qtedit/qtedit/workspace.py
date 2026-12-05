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

from PySide6.QtCore import QPointF, QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QRawFont
from PySide6.QtWidgets import (QSplitter, QStackedWidget, QStyle, QStyleOptionTab, QStylePainter,
                               QTabBar, QVBoxLayout, QWidget)

from qtedit import icons
from qtedit.skin.css import komodo_stylesheet

# Pane layout types (ko-pane[type=...]) as persisted by Komodo's xulstore:
# side panes default to icon-only tabs, the bottom pane to icon + label.
TYPE_ICONS = "icons"
TYPE_HORIZONTAL = "horizontal"


ICON_GLYPH_PX = 14  # tab[widget="..."] { font-size: 14px }
UNDERLINE = 2  # tab border-bottom, reserved on every tab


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
        self._icons = pane_type == TYPE_ICONS
        self._glyphs = []  # (codepoint, px) per tab, icon panes only
        self._strip_height = None

    def set_glyph(self, index, widget_id, fallback_name=None):
        content = komodo_stylesheet().value(f'tab[widget="{widget_id}"]:before', "content")
        glyph = (icons.css_glyph(content), _widget_glyph_px(widget_id)) if content else None
        self._glyphs.insert(index, (glyph, fallback_name))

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

    def tabSizeHint(self, index):
        hint = super().tabSizeHint(index)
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
        if not self._icons:
            return super().paintEvent(event)
        painter = QStylePainter(self)
        color = QColor(komodo_stylesheet().value('tab[widget="placesViewbox"]:before', "color", "#ffffff"))
        for index in range(self.count()):
            if not self.isTabVisible(index):
                continue
            option = QStyleOptionTab()
            self.initStyleOption(option, index)
            painter.drawControl(QStyle.ControlElement.CE_TabBarTabShape, option)
            glyph, fallback = self._glyphs[index] if index < len(self._glyphs) else (None, None)
            rect = option.rect.adjusted(0, 0, 0, -UNDERLINE)
            if glyph is not None:
                self._paint_glyph(painter, rect, *glyph, color)
                continue
            icon = self.tabIcon(index)
            px = ICON_GLYPH_PX
            box = QRect(rect.left() + (rect.width() - px + 1) // 2,
                        rect.top() + (rect.height() - px) // 2, px, px)
            icon.paint(painter, box, Qt.AlignmentFlag.AlignCenter)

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


class KoPane(QWidget):
    def __init__(self, pane_id, pane_type, parent=None):
        super().__init__(parent)
        self.setObjectName(pane_id)
        self._type = pane_type
        self._ids = []

        self._tabs = KoPaneTabBar(pane_type)
        self._tabs.setProperty("koTabs", True)
        self._tabs.setProperty("koPaneType", pane_type)
        self._tabs.setDrawBase(False)
        self._tabs.setDocumentMode(True)
        # ko-pane[type="icons"] tab { -moz-box-flex: 1 }: icon tabs share
        # the pane's width instead of packing to the left.
        # KoPaneTabBar sizes icon tabs to their exact share itself.
        self._tabs.setExpanding(False)
        self._tabs.currentChanged.connect(self._on_tab_changed)

        self._stack = QStackedWidget()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._tabs)
        layout.addWidget(self._stack, 1)

    def add_widget(self, widget_id, label, widget, glyph_fallback=None, visible=True):
        """Add a ko-widget tab. Hidden (visible=False) widgets keep their
        tab slot and appear via show_widget(), like Komodo's debug session
        and find results widgets that only exist while in use."""
        icon = widget_glyph(widget_id, glyph_fallback)
        text = "" if self._type == TYPE_ICONS else label
        index = self._tabs.addTab(icon, text)
        self._tabs.set_glyph(index, widget_id, glyph_fallback)
        self._tabs.setTabToolTip(index, label)
        if not visible:
            # Only ever hide here: setTabVisible(True) on a tab bar's sole
            # tab leaves the bar laid out at zero height (Qt 6.10).
            self._tabs.setTabVisible(index, False)
        self._stack.addWidget(widget)
        self._ids.append(widget_id)
        return index

    def set_label(self, widget_id, label):
        index = self._ids.index(widget_id)
        self._tabs.setTabToolTip(index, label)
        if self._type != TYPE_ICONS:
            self._tabs.setTabText(index, label)

    def set_widget(self, widget_id, widget):
        """Replace a tab's content widget (e.g. a panel rebuilt for a new
        project), keeping its tab."""
        index = self._ids.index(widget_id)
        old = self._stack.widget(index)
        self._stack.insertWidget(index, widget)
        self._stack.removeWidget(old)
        if self._tabs.currentIndex() == index:
            self._stack.setCurrentIndex(index)

    def set_widget_visible(self, widget_id, visible):
        index = self._ids.index(widget_id)
        if self._tabs.isTabVisible(index) != visible:
            self._tabs.setTabVisible(index, visible)

    def show_widget(self, widget_id):
        """Select a widget's tab and uncollapse the pane, as Komodo's
        ko.widgets.getWidgetAsync(...).show() does."""
        self.set_widget_visible(widget_id, True)
        self._tabs.setCurrentIndex(self._ids.index(widget_id))
        self.setVisible(True)

    def visible_widgets(self):
        """(widget id, label) for each tab currently shown, in tab order."""
        return [
            (widget_id, self._tabs.tabToolTip(i))
            for i, widget_id in enumerate(self._ids)
            if self._tabs.isTabVisible(i)
        ]

    def current_widget_id(self):
        index = self._tabs.currentIndex()
        return self._ids[index] if index >= 0 else None

    def toggle(self):
        self.setVisible(not self.isVisible())

    def _on_tab_changed(self, index):
        if index >= 0:
            self._stack.setCurrentIndex(index)


def make_splitter(orientation, object_name):
    """A QSplitter styled as Komodo's .workspace_splitter."""
    splitter = QSplitter(orientation)
    splitter.setObjectName(object_name)
    splitter.setChildrenCollapsible(False)
    splitter.setProperty("koWorkspaceSplitter", True)
    return splitter


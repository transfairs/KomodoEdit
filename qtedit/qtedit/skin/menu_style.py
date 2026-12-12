"""Popup menus drawn like Komodo's menupopup (global.css, menu.xml's
menuitem-iconic binding).

QSS can't do it: it has no color of its own for the accelerator text
(Komodo's .menu-accel-container has opacity 0.6), no font glyph as
submenu arrow (Komodo's .menu-right is IcoMoon "\\f105") and sizes items
by the widest label plus the widest accelerator, where each XUL menuitem
lays out its own label and accelerator. So menus get no QSS of their own
(qss.py resets QMenu's background, which makes the stylesheet style hand
menu drawing to this one) and are painted here from the values qss.py
reads out of Komodo's CSS.

A menuitem is an hbox: padding, [checker glyph + margin], label (flex),
[accelerator with margin-left], [submenu arrow glyph], padding.

Form checkboxes and radios (icons.less: `checkbox:not(.label-only)
.checkbox-spacer-box`, `radio .radio-label-box`) are IcoMoon glyphs as
well, so the same style draws their indicators (ControlSpec), and so is
a menulist's dropmarker (draw_dropmarker, for skin/menulist.py).
"""
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QComboBox, QMenu, QProxyStyle, QStyle, QStyleOptionMenuItem

from qtedit import icons
from qtedit.workspace import gecko_baseline


@dataclass
class MenuSpec:
    background: str
    border_color: str
    border_width: int
    radius: float
    color: str
    active_background: str
    active_color: str
    separator: str
    item_height: int
    padding: int  # left and right
    accel_opacity: float
    accel_margin: int
    disabled_opacity: float
    glyph_px: int
    glyph_color: str
    arrow: str
    checker_margin: int
    checkbox: tuple  # (unchecked, checked)
    radio: tuple
    dropmarker: str = ""  # menulist dropmarker glyph (icons.less: dropmarker)
    dropmarker_px: int = 0
    dropmarker_color: str = ""
    dropmarker_right: int = 0  # menulist padding-right + margin-right
    dropmarker_top: int = 0  # menulist padding-top + margin-top


@dataclass
class ControlSpec:
    glyph_px: int
    color: str
    checkbox: tuple  # (unchecked, checked)
    checkbox_spacing: int
    radio: tuple
    radio_spacing: int
    disabled_opacity: float


def split_accel(text):
    """'&Close\\tCtrl+W' -> ('&Close', 'Ctrl+W')."""
    label, _, accel = text.partition("\t")
    return label, accel


def strip_mnemonic(label):
    return label.replace("&&", "\0").replace("&", "").replace("\0", "&")


def action_accel(action, context_menu):
    """The accelerator text QMenu reserves room for (updateActionRects)."""
    text = action.text()
    if "\t" in text:
        return text.split("\t", 1)[1]
    if not action.shortcut().isEmpty() and (action.isShortcutVisibleInContextMenu() or not context_menu):
        return action.shortcut().toString(action.shortcut().SequenceFormat.NativeText)
    return ""


class KomodoMenuStyle(QProxyStyle):
    def __init__(self, spec, base, controls=None):
        super().__init__(base)
        self.spec = spec
        self.controls = controls

    # Metrics ------------------------------------------------------------

    def pixelMetric(self, metric, option=None, widget=None):
        pm = QStyle.PixelMetric
        if metric == pm.PM_MenuPanelWidth:
            return self.spec.border_width
        if metric in (pm.PM_MenuHMargin, pm.PM_MenuVMargin, pm.PM_MenuDesktopFrameWidth):
            return 0
        controls = self.controls
        if controls is not None:
            if metric in (pm.PM_IndicatorWidth, pm.PM_IndicatorHeight):
                return self._control_extent(controls.checkbox, metric == pm.PM_IndicatorWidth)
            if metric in (pm.PM_ExclusiveIndicatorWidth, pm.PM_ExclusiveIndicatorHeight):
                return self._control_extent(controls.radio, metric == pm.PM_ExclusiveIndicatorWidth)
            if metric == pm.PM_CheckBoxLabelSpacing:
                return controls.checkbox_spacing
            if metric == pm.PM_RadioButtonLabelSpacing:
                return controls.radio_spacing
        return super().pixelMetric(metric, option, widget)

    def _glyph_font(self, px=None):
        font = QFont(icons.font_family())
        font.setPixelSize(px or self.spec.glyph_px)
        return font

    def _control_extent(self, glyphs, horizontal):
        """A glyph box with line-height: 1: its advance wide, font-size high."""
        if not horizontal:
            return self.controls.glyph_px
        metrics = QFontMetricsF(self._glyph_font(self.controls.glyph_px))
        return int(max(metrics.horizontalAdvance(g) for g in glyphs) + 0.999)

    def _glyph_advance(self, glyph):
        return QFontMetricsF(self._glyph_font()).horizontalAdvance(glyph)

    def _checker(self, option):
        kind = option.checkType
        if kind == QStyleOptionMenuItem.CheckType.NotCheckable:
            return None
        glyphs = self.spec.radio if kind == QStyleOptionMenuItem.CheckType.Exclusive else self.spec.checkbox
        return glyphs[1 if option.checked else 0]

    def _item_width(self, option, accel_column):
        """The width the item's own hbox needs."""
        fm = QFontMetricsF(option.font)
        label, accel = split_accel(option.text)
        width = 2 * self.spec.padding + fm.horizontalAdvance(strip_mnemonic(label))
        checker = self._checker(option)
        if checker:
            width += self._glyph_advance(checker) + self.spec.checker_margin
        # .menu-accel-container keeps its margin-left without an accel.
        width += self.spec.accel_margin
        if accel:
            width += accel_column
        if option.menuItemType == QStyleOptionMenuItem.MenuItemType.SubMenu:
            width += self._glyph_advance(self.spec.arrow)
        return int(width + 0.999)

    def menu_item_width(self, font, label, submenu=False):
        """A popup item's width for `label` (no checker, no accelerator):
        what a menulist sizes itself to (Menulist)."""
        option = QStyleOptionMenuItem()
        option.font = font
        option.text = label
        option.checkType = QStyleOptionMenuItem.CheckType.NotCheckable
        option.menuItemType = (QStyleOptionMenuItem.MenuItemType.SubMenu if submenu
                               else QStyleOptionMenuItem.MenuItemType.Normal)
        return self._item_width(option, 0)

    def dropmarker_width(self):
        if not self.spec.dropmarker:
            return 0
        font = self._glyph_font(self.spec.dropmarker_px)
        return int(QFontMetricsF(font).horizontalAdvance(self.spec.dropmarker) + 0.999)

    @staticmethod
    def _menulist_item(option, widget):
        """A QComboBox's popup item: Gecko's menulist items show no
        checker (the current one is just highlighted)."""
        if isinstance(widget, QComboBox):
            option = QStyleOptionMenuItem(option)
            option.checkType = QStyleOptionMenuItem.CheckType.NotCheckable
        return option

    def sizeFromContents(self, contents, option, size, widget=None):
        if contents != QStyle.ContentsType.CT_MenuItem or not isinstance(option, QStyleOptionMenuItem):
            return super().sizeFromContents(contents, option, size, widget)
        option = self._menulist_item(option, widget)
        if option.menuItemType == QStyleOptionMenuItem.MenuItemType.Separator:
            return QSize(1, 1)  # QMenu hides empty sizes
        width = self._item_width(option, self._accel_column(option, widget))
        if isinstance(widget, QMenu):
            # QMenu adds the widest accelerator to the widest item; each
            # item here already includes its own.
            width = max(1, width - self._qmenu_tab_width(widget))
        return QSize(width, self.spec.item_height)

    @staticmethod
    def _qmenu_tab_width(menu):
        fm = QFontMetrics(menu.font())
        return max((fm.horizontalAdvance(action_accel(a, False)) for a in menu.actions()
                    if a.isVisible() and not a.isSeparator()), default=0)

    @staticmethod
    def _accel_column(option, widget):
        """Gecko gives every accelerator of a popup the width of the widest
        one; the text sits at the column's left."""
        fm = QFontMetricsF(option.font)
        accels = [split_accel(option.text)[1]]
        if isinstance(widget, QMenu):
            accels += [action_accel(a, False) for a in widget.actions()
                       if a.isVisible() and not a.isSeparator()]
        return max(fm.horizontalAdvance(a) for a in accels)

    # Drawing ------------------------------------------------------------

    def drawPrimitive(self, element, option, painter, widget=None):
        pe = QStyle.PrimitiveElement
        if element == pe.PE_PanelMenu:
            painter.fillRect(option.rect, QColor(self.spec.background))
            return
        if element == pe.PE_FrameMenu:
            self._draw_frame(option.rect, painter)
            return
        if self.controls is not None and element in (pe.PE_IndicatorCheckBox, pe.PE_IndicatorRadioButton):
            self._draw_indicator(element == pe.PE_IndicatorRadioButton, option, painter)
            return
        super().drawPrimitive(element, option, painter, widget)

    def draw_dropmarker(self, painter, rect, enabled):
        """A menulist's dropmarker (Menulist.paintEvent): it fills the
        height of the padding box at its right, its glyph (line-height: 1)
        at the top. `rect` is the menulist's whole (margin) box."""
        if not self.spec.dropmarker:
            return
        painter.save()
        if not enabled:
            painter.setOpacity(painter.opacity() * self.spec.disabled_opacity)
        width = self.dropmarker_width()
        x = rect.right() + 1 - self.spec.dropmarker_right - width
        box = QRect(x, rect.top() + self.spec.dropmarker_top, width, self.spec.dropmarker_px)
        self._draw_glyph(painter, self.spec.dropmarker, x, box, self.spec.dropmarker_px, self.spec.dropmarker_color)
        painter.restore()

    def _draw_frame(self, rect, painter):
        """.popup-internal-box: border with border-radius."""
        width = self.spec.border_width
        if width <= 0:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(self.spec.border_color), width)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        half = width / 2
        painter.drawRoundedRect(QRectF(rect).adjusted(half, half, -half, -half),
                                self.spec.radius, self.spec.radius)
        painter.restore()

    def drawControl(self, element, option, painter, widget=None):
        ce = QStyle.ControlElement
        if element == ce.CE_MenuEmptyArea:
            painter.fillRect(option.rect, QColor(self.spec.background))
            return
        if element == ce.CE_MenuItem and isinstance(option, QStyleOptionMenuItem):
            self._draw_item(self._menulist_item(option, widget), painter, widget)
            return
        super().drawControl(element, option, painter, widget)

    def _draw_item(self, option, painter, widget):
        spec = self.spec
        rect = QRect(option.rect)
        if option.menuItemType == QStyleOptionMenuItem.MenuItemType.Separator:
            painter.fillRect(rect, QColor(spec.separator))
            return
        if option.menuItemType == QStyleOptionMenuItem.MenuItemType.EmptyArea:
            painter.fillRect(rect, QColor(spec.background))
            return
        enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
        active = bool(option.state & QStyle.StateFlag.State_Selected)
        painter.save()
        if not enabled:
            painter.setOpacity(spec.disabled_opacity)
        # A menulist whose items carry their own colors (koItemColors:
        # Komodo's scheme lists style each menuitem with its scheme).
        own_fore = own_back = None
        if isinstance(widget, QComboBox) and widget.property("koItemColors"):
            index = widget.findText(option.text)
            if index >= 0:
                own_fore = widget.itemData(index, Qt.ItemDataRole.ForegroundRole)
                own_back = widget.itemData(index, Qt.ItemDataRole.BackgroundRole)
        painter.fillRect(rect, own_back if own_back is not None else QColor(spec.background))
        if active:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            path = QPainterPath()
            path.addRoundedRect(QRectF(rect), spec.radius, spec.radius)
            painter.fillPath(path, QColor(spec.active_background))
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        color = QColor(spec.active_color if active else spec.color)
        if own_fore is not None and not active:
            color = own_fore.color()

        font = option.font
        fm = QFontMetrics(font)
        baseline = gecko_baseline(rect.top(), rect.height(), font)
        x = rect.left() + spec.padding
        right = rect.right() + 1 - spec.padding

        checker = self._checker(option)
        if checker:
            x += self._draw_glyph(painter, checker, x, rect) + spec.checker_margin
        if option.menuItemType == QStyleOptionMenuItem.MenuItemType.SubMenu:
            advance = self._glyph_advance(spec.arrow)
            self._draw_glyph(painter, spec.arrow, right - advance, rect)
            right -= advance

        label, accel = split_accel(option.text)
        painter.setFont(font)
        painter.setPen(color)
        flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextSingleLine
        show = self.proxy().styleHint(QStyle.StyleHint.SH_UnderlineShortcut, option, widget)
        flags |= Qt.TextFlag.TextShowMnemonic if show else Qt.TextFlag.TextHideMnemonic
        top = baseline - fm.ascent()
        if accel:
            column = int(self._accel_column(option, widget) + 0.999)
            painter.save()
            painter.setOpacity(painter.opacity() * spec.accel_opacity)
            painter.drawText(QRect(right - column, top, column, fm.height()),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop), accel)
            painter.restore()
            right -= column + spec.accel_margin
        painter.drawText(QRect(int(x), top, max(0, int(right - x)), fm.height()), int(flags), label)
        painter.restore()

    def _draw_indicator(self, radio, option, painter):
        controls = self.controls
        on = bool(option.state & (QStyle.StateFlag.State_On | QStyle.StateFlag.State_NoChange))
        glyph = (controls.radio if radio else controls.checkbox)[1 if on else 0]
        painter.save()
        if not option.state & QStyle.StateFlag.State_Enabled:
            painter.setOpacity(painter.opacity() * controls.disabled_opacity)
        self._draw_glyph(painter, glyph, option.rect.left(), option.rect,
                         controls.glyph_px, controls.color)
        painter.restore()

    def _draw_glyph(self, painter, glyph, x, rect, px=None, color=None):
        """An IcoMoon glyph in a line-height: 1 box centred in the item
        (-moz-box-align: center). Returns its advance."""
        px = px or self.spec.glyph_px
        font = self._glyph_font(px)
        metrics = QFontMetricsF(font)
        box_top = rect.top() + (rect.height() - px) / 2
        baseline = box_top + (px - metrics.ascent() - metrics.descent()) / 2 + metrics.ascent()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(font)
        painter.setPen(QColor(color or self.spec.glyph_color))
        painter.drawText(QPointF(x, round(baseline)), glyph)
        painter.restore()
        return metrics.horizontalAdvance(glyph)

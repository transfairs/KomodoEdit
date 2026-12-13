"""View > Toolbars > Customize (ko.uilayout.customize): the editor area
shows dialogs/customizeToolbar.xul, every toolbar button with an eye to
hide or show it, and the panes stay open until Done."""

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QFrame, QHBoxLayout, QLabel, QPushButton, QToolButton, QVBoxLayout, QWidget,
)

from qtedit import icons, toolbar
from qtedit.skin.css import komodo_stylesheet
from qtedit.skin.menulist import Menulist

PLACEHOLDER = "Please use the mouse to drag panes into the desired configuration and press Done."
_ROOT = "#window-customize-toolbar .list-box"
DIALOG_ROOT = ":root:not(#komodo_main):not(page):not(.embedded)"


def _rule(selector):
    return komodo_stylesheet()._rules.get(selector, {})


def _eye(hidden):
    """The toggle's glyph: an eye, crossed out while hidden."""
    css = komodo_stylesheet()
    selector = (f'{_ROOT} .list-item > vbox[ishidden="true"] > button:before' if hidden
                else f"{_ROOT} .list-item > vbox > button:before")
    return icons.glyph(icons.css_glyph(css.value(selector, "content")), 14, QColor("#ffffff"))


class CustomizeView(QWidget):
    """The placeholder page. Changes apply at once, like Komodo's."""

    done = Signal()

    def __init__(self, prefs, toolbar_widget, parent=None):
        super().__init__(parent)
        self.setObjectName("window-customize-toolbar")
        self._prefs = prefs
        self._toolbar = toolbar_widget
        self.toggles = {}  # element id -> eye QToolButton
        self.previews = {}  # button id -> its icon QToolButton

        list_box = _rule(f"{_ROOT}")
        item = _rule(f"{_ROOT} .list-item")
        hover = _rule(f"{_ROOT} .list-item > button:hover").get("background", "#2858a4")
        self.setStyleSheet(
            f"QFrame[koListBox=\"true\"] {{ background: {list_box.get('background', '#3f8aff')};"
            f" border-radius: {list_box.get('border-radius', '3px')}; }}"
            f" QFrame[koListItem=\"true\"] {{ background: {item.get('background', '#326ecd')};"
            f" border-radius: {item.get('border-radius', '3px')}; }}"
            f" QFrame[koListItem=\"true\"][ishidden=\"true\"] {{ background: rgba(50, 110, 205, 0.4); }}"
            f" QFrame[koListItem=\"true\"] QToolButton {{ background: transparent; border: 0;"
            f" border-radius: 0; color: #ffffff; }}"
            f" QFrame[koListItem=\"true\"] QToolButton:hover {{ background: {hover}; }}"
            f" QFrame[koListItem=\"true\"] QToolButton[koEye=\"true\"] {{ border-top: 1px solid"
            f" {list_box.get('background', '#3f8aff')}; }}"
            f" QFrame[koListItemSeparator=\"true\"] {{ background: {list_box.get('background', '#3f8aff')}; }}"
            # The page is a dialog window's :root; the options box colour
            # is measured in Komodo.
            f" QWidget#customize-wrapper {{ background: {_rule(DIALOG_ROOT).get('background', '#202024')}; }}"
            f" QFrame#customize-options {{ background: #28282e; }}"
            f" QFrame#customize-options QLabel, QFrame#customize-options QCheckBox,"
            f" QFrame#customizingStatusbar QLabel, QLabel[koCaption=\"true\"] {{ background: transparent; }}"
            f" QFrame#customizingStatusbar {{ background: {_rule('.statusbar').get('background', '#202024')}; }}")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        wrapper = QWidget()
        wrapper.setObjectName("customize-wrapper")
        layout = QVBoxLayout(wrapper)
        layout.setContentsMargins(10, 10, 10, 10)  # #window-customize-toolbar .wrapper
        layout.setSpacing(0)
        outer.addWidget(wrapper, 1)

        options = QFrame()
        options.setObjectName("customize-options")
        row = QHBoxLayout(options)
        row.setContentsMargins(15, 10, 15, 10)
        row.setSpacing(10)
        self.classic = QCheckBox("Use classic layout")
        self.classic.setChecked(bool(prefs.get(toolbar.CLASSIC_PREF)))
        self.classic.toggled.connect(self._toggle_classic)
        self.notification = QCheckBox("Show Notification Box")
        self.notification.setChecked(bool(prefs.get(toolbar.NOTIFICATION_PREF, True)))
        self.notification.toggled.connect(self._toggle_notification)
        self.show_toolbar = QCheckBox("Show Toolbar")
        self.show_toolbar.setChecked(not toolbar_widget.isHidden())
        self.show_toolbar.toggled.connect(self._toggle_toolbar)
        self.mode = Menulist()
        for label, value in toolbar.MODES:
            self.mode.addItem(label, value)
        self.mode.setCurrentIndex([v for _l, v in toolbar.MODES].index(toolbar.mode(prefs)))
        self.mode.currentIndexChanged.connect(self._change_mode)
        for widget in (self.classic, self.notification, self.show_toolbar):
            row.addWidget(widget)
        row.addWidget(QLabel("Toolbar Mode: "))
        row.addWidget(self.mode)
        row.addStretch(1)
        layout.addWidget(options)

        for _row_id, title, groups in toolbar.ROWS:
            caption = QLabel(title)
            caption.setProperty("koCaption", True)
            layout.addSpacing(10)  # caption { margin-top: 10px }
            layout.addWidget(caption)
            box = QFrame()
            box.setProperty("koListBox", True)
            box_layout = QHBoxLayout(box)
            box_layout.setContentsMargins(3, 3, 3, 3)  # .list-item { margin: 3px }
            box_layout.setSpacing(6)
            for group in groups:
                box_layout.addWidget(self._list_item(group))
            box_layout.addStretch(1)
            layout.addWidget(box)
        layout.addStretch(1)

        statusbar = QFrame()
        statusbar.setObjectName("customizingStatusbar")
        bar = QHBoxLayout(statusbar)
        bar.setContentsMargins(4, 2, 4, 2)
        bar.addStretch(1)
        bar.addWidget(QLabel(PLACEHOLDER))
        done = QPushButton("Done")
        done.clicked.connect(self.done.emit)
        bar.addWidget(done)
        bar.addStretch(1)
        outer.addWidget(statusbar)
        self.refresh()

    def _list_item(self, group):
        """populateList: a list-item per toolbaritem, a column per button
        (its icon over an eye) and the whole item's eye on the right."""
        frame = QFrame()
        frame.setProperty("koListItem", True)
        frame.setObjectName(f"customize-{group.id}")
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(2, 2, 2, 2)  # .list-item { padding: 2px }
        layout.setSpacing(0)
        for button in group.buttons:
            column = QVBoxLayout()
            column.setSpacing(0)
            preview = QToolButton()
            preview.setIcon(toolbar.icon_for(button))
            preview.setIconSize(QSize(16, 16))
            preview.setFixedSize(26, 26)
            preview.setToolTip(button.tooltip)
            preview.setEnabled(True)
            eye = QToolButton()
            eye.setProperty("koEye", True)
            eye.setFixedSize(26, 24)
            eye.setToolTip(f"Show/Hide {button.label or button.tooltip}")
            eye.clicked.connect(lambda _c=False, b=button: self._toggle(b))
            preview.clicked.connect(lambda _c=False, b=button: self._toggle(b))
            self.toggles[button.id] = eye
            self.previews[button.id] = preview
            column.addWidget(preview, 0, Qt.AlignmentFlag.AlignHCenter)
            column.addWidget(eye, 0, Qt.AlignmentFlag.AlignHCenter)
            layout.addLayout(column)
        separator = QFrame()
        separator.setProperty("koListItemSeparator", True)
        separator.setFixedSize(1, 45)
        layout.addSpacing(3)
        layout.addWidget(separator)
        layout.addSpacing(3)
        toggle = QToolButton()
        toggle.setFixedSize(26, 45)
        toggle.setToolTip("Show/Hide this group")
        toggle.clicked.connect(lambda _c=False, g=group: self._toggle(g))
        self.toggles[group.id] = toggle
        layout.addWidget(toggle)
        frame._group = group
        return frame

    def _toggle(self, element):
        """hideElem, then updateToolbarViewState: a group whose buttons
        are all hidden is hidden too, and shown again with any of them."""
        prefs = self._prefs
        if isinstance(element, toolbar.Group):
            hide = not toolbar.group_hidden(prefs, element)
        else:
            hide = not toolbar.is_hidden(prefs, element)
        toolbar.set_hidden(prefs, element.id, hide)
        for _row_id, _title, groups in toolbar.ROWS:
            for group in groups:
                if element in group.buttons:
                    all_hidden = all(toolbar.is_hidden(prefs, b) for b in group.buttons)
                    if all_hidden or toolbar.is_hidden(prefs, group):
                        toolbar.set_hidden(prefs, group.id, all_hidden)
        self._toolbar.apply_prefs()
        self.refresh()

    def refresh(self):
        prefs = self._prefs
        for _row_id, _title, groups in toolbar.ROWS:
            for group in groups:
                for button in group.buttons:
                    hidden = toolbar.is_hidden(prefs, button)
                    self.toggles[button.id].setIcon(_eye(hidden))
                    # vbox[ishidden="true"] > toolbarbutton { opacity: 0.4 }
                    icon = toolbar.icon_for(button)
                    self.previews[button.id].setIcon(_faded(icon) if hidden else icon)
                group_hidden = toolbar.group_hidden(prefs, group)
                self.toggles[group.id].setIcon(_eye(group_hidden))
                frame = self.toggles[group.id].parentWidget()
                frame.setProperty("ishidden", "true" if group_hidden else "false")
                frame.style().unpolish(frame)
                frame.style().polish(frame)

    def _toggle_classic(self, checked):
        self._prefs.set(toolbar.CLASSIC_PREF, checked)
        self._toolbar.apply_prefs()

    def _toggle_notification(self, checked):
        self._prefs.set(toolbar.NOTIFICATION_PREF, checked)
        if not checked:
            # Without the box only the classic layout makes sense.
            self.classic.setChecked(True)
        self._toolbar.apply_prefs()

    def _toggle_toolbar(self, checked):
        self._toolbar.setVisible(checked)

    def _change_mode(self, index):
        self._prefs.set(toolbar.MODE_PREF, self.mode.itemData(index))
        self._toolbar.apply_prefs()


def _faded(icon):
    """The icon at 40% opacity."""
    source = icon.pixmap(16, 16)
    result = QPixmap(source.size())
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.setOpacity(0.4)
    painter.drawPixmap(0, 0, source)
    painter.end()
    return QIcon(result)

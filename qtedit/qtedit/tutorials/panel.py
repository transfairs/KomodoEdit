"""The tutorial panel (views/tutorial.html, sdk/ui.js, less/tutorial.less)
and the callouts (ui.callout, skin/tutorials.less).

The panel is docked (beside the editor column, before the right pane,
350px wide, when vertical; below the editor, above the bottom pane, 300px
high, when horizontal) or floating (a window of its own over the end of
the editor area, 300px wide or high, 20px in from its edges). Its
buttons turn it (orientation), dock or undock it and stop the tutorial;
below the step are the validation message ("Uh oh", Continue Anyway)
and Previous, the step counter and Next / Finish. A wide panel (800px
and more) shows the summary, the task and the tips side by side.

A callout darkens the window but for the element (5px around it, which
stays clickable) and shows the message, with a Close button, over the
largest dark part; it closes when the window moves or is resized.

Komodo bugs not copied:
- the floating panel's code to open a new file first when there was no
  editor returned an undefined variable (a JavaScript error); the panel
  anchors to the editor area, which is always there.
- the warning shown when another window opened while the panel was
  docked ran its sentences together ("window manager.Alternatively").
"""
import html

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QPainter, QRegion, QTextDocument
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QFrame, QHBoxLayout, QInputDialog,
                               QLabel, QMessageBox, QPushButton, QSizePolicy, QSplitter, QTextBrowser,
                               QToolButton, QVBoxLayout, QWidget)

from qtedit.tutorials.host import TUTORIAL_PROPERTY

DOCKED_WIDTH = 350  # ui.js createDockedPanel
DOCKED_HEIGHT = 300
FLOAT_SIZE = 300  # createFloatingPanel's size
FLOAT_MARGIN = 20
WIDE_LAYOUT = 800  # tutorial.less @media (min-width: 800px)
CALLOUT_PADDING = 5
WINDOW_OPEN_WARNING = (
    "A tutorial is open in the main Komodo window. You can return to it by pressing Alt+Tab, or by "
    "using your window manager. Alternatively, you can click the \"Undock\" button at the top right of "
    "the tutorial window to launch the tutorial in its own window.")
_STYLE = """
h1 { font-size: x-large; font-weight: bold; margin-top: 0px; margin-bottom: 8px; }
h2 { font-size: large; font-weight: bold; margin-top: 12px; margin-bottom: 6px; }
h3 { font-size: medium; font-weight: bold; }
pre { background-color: rgba(127, 127, 127, 40); }
"""


def _icon_button(icon_name, tooltip, object_name):
    from qtedit import icons
    button = QToolButton()
    button.setObjectName(object_name)
    button.setIcon(icons.icon(icon_name, 16))
    button.setToolTip(tooltip)
    button.setAutoRaise(True)
    button.setProperty("tutorialIcon", icon_name)
    return button


class TutorialPanel(QFrame):
    """tutorial.html. Signals go to the controller; show_page() /
    show_validation() come from the runtime (through the controller)."""

    link_activated = Signal(str)
    prev_clicked = Signal()
    next_clicked = Signal()
    continue_clicked = Signal()
    close_clicked = Signal()
    dock_clicked = Signal()
    orientation_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("tutorialWrapper")
        self.setProperty("class", "tutorial")
        self._page = None
        self._resources = {}
        self._wide = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QHBoxLayout()
        header.setContentsMargins(4, 4, 8, 0)
        header.addStretch(1)
        self.orientation_button = _icon_button("layout-bottom", "Change Orientation", "tutorial-orientation")
        self.dock_button = _icon_button("toggle-down", "Dock/Undock Tutorial Pane", "tutorial-dock")
        self.close_button = _icon_button("close", "Stop this Tutorial", "tutorial-close")
        for button in (self.orientation_button, self.dock_button, self.close_button):
            header.addWidget(button)
        self.orientation_button.clicked.connect(self.orientation_clicked)
        self.dock_button.clicked.connect(self.dock_clicked)
        self.close_button.clicked.connect(self.close_clicked)
        layout.addLayout(header)

        self.content = _Browser(self)
        self.content.setObjectName("tutorial-content")
        self.content.setOpenLinks(False)
        self.content.setOpenExternalLinks(False)
        self.content.setFrameShape(QFrame.Shape.NoFrame)
        self.content.document().setDefaultStyleSheet(_STYLE)
        self.content.document().setDocumentMargin(10)
        self.content.anchorClicked.connect(self._anchor)
        layout.addWidget(self.content, 1)

        self.validation = QFrame()
        self.validation.setObjectName("tutorial-validation")
        v_layout = QVBoxLayout(self.validation)
        v_layout.setContentsMargins(10, 10, 10, 10)
        title = QLabel("Uh oh")
        font = title.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.17)
        title.setFont(font)
        v_layout.addWidget(title)
        self.validation_message = QLabel()
        self.validation_message.setObjectName("tutorial-validation-message")
        self.validation_message.setWordWrap(True)
        self.validation_message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.validation_message.setTextFormat(Qt.TextFormat.RichText)
        self.validation_message.linkActivated.connect(self.link_activated)
        v_layout.addWidget(self.validation_message)
        self.continue_link = QLabel('<a href="tutorial:continue">Continue Anyway</a>')
        self.continue_link.setObjectName("tutorial-continue")
        self.continue_link.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.continue_link.linkActivated.connect(lambda _l: self.continue_clicked.emit())
        v_layout.addWidget(self.continue_link)
        self.validation.hide()
        layout.addWidget(self.validation)

        bar = QFrame()
        bar.setObjectName("tutorial-buttons")
        bar.setFrameShape(QFrame.Shape.NoFrame)
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(10, 6, 10, 6)
        self.prev_button = QPushButton("Previous")
        self.prev_button.setObjectName("tutorial-prev")
        self.prev_button.clicked.connect(self.prev_clicked)
        self.counter = QLabel()
        self.counter.setObjectName("tutorial-counter")
        self.counter.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bold = self.counter.font()
        bold.setBold(True)
        self.counter.setFont(bold)
        self.next_button = QPushButton("Next")
        self.next_button.setObjectName("tutorial-next")
        self.next_button.clicked.connect(self.next_clicked)
        # The buttons keep their place when one of them is hidden.
        for button in (self.prev_button, self.next_button):
            policy = button.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            button.setSizePolicy(policy)
        bar_layout.addWidget(self.prev_button)
        bar_layout.addWidget(self.counter, 1)
        bar_layout.addWidget(self.next_button)
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFrameShadow(QFrame.Shadow.Plain)
        separator.setEnabled(False)
        layout.addWidget(separator)
        layout.addWidget(bar)
        self.setMinimumSize(200, 150)

    # -- state from the controller --------------------------------------------------------

    def set_placement(self, placement, orientation):
        """onPanelReady's icons: the dock button shows where it goes."""
        from qtedit import icons
        dock_icon = "toggle-up" if placement == "docked" else "toggle-down"
        turn_icon = "layout-right" if orientation == "horizontal" else "layout-bottom"
        for button, name in ((self.dock_button, dock_icon), (self.orientation_button, turn_icon)):
            button.setIcon(icons.icon(name, 16))
            button.setProperty("tutorialIcon", name)
        self.setProperty("placement", placement)

    def show_page(self, page):
        self._page = page
        self._render()
        self.prev_button.setVisible(bool(page["prev"]))
        self.next_button.setVisible(bool(page["next"]))
        self.next_button.setText("Finish" if page["final"] else "Next")
        self.counter.setText(f"{page['number']} / {page['count']}")

    def show_validation(self, message):
        if message:
            self.validation_message.setText(message)
            self.validation.show()
        else:
            self.validation.hide()

    def page_html(self):
        return self.content.toHtml()

    # -- rendering ------------------------------------------------------------------

    def resizeEvent(self, event):
        super().resizeEvent(event)
        wide = self.width() >= WIDE_LAYOUT
        if wide != self._wide:
            self._wide = wide
            if self._page is not None:
                QTimer.singleShot(0, self._render)

    def _render(self):
        page = self._page
        if page is None:
            return
        resources = {}
        for part in self._parts(page):
            resources.update(part.resources)
        self._resources = resources
        self.content.resources = resources
        document = self.content.document()
        for url, image in resources.items():
            document.addResource(QTextDocument.ResourceType.ImageResource, QUrl(url), image)
        key = (page["number"], page["success"])
        new_tip = key == getattr(self, "_shown_key", None) and page.get("tips_shown", 0) > getattr(
            self, "_shown_tips", 0)
        scroll = self.content.verticalScrollBar().value() if key == getattr(self, "_shown_key", None) else 0
        self._shown_key, self._shown_tips = key, page.get("tips_shown", 0)
        self.content.setHtml(self.html_for(page, self.width() >= WIDE_LAYOUT))
        bar = self.content.verticalScrollBar()
        # nextTip scrolls to the new tip; a new page starts at the top.
        bar.setValue(bar.maximum() if new_tip else scroll)

    @staticmethod
    def _parts(page):
        if page["success"]:
            return [page["success_html"]]
        parts = [p for p in (page.get("summary"), page.get("task")) if p is not None]
        return parts + list(page.get("tips") or [])

    @staticmethod
    def html_for(page, wide=False):
        """#tpl-step / #tpl-success as HTML a QTextBrowser shows."""
        if page["success"]:
            return f"<div>{page['success_html'].html}</div>"
        blocks = [f"<h1>{html.escape(page['title'])}</h1>"
                  + (f"<div>{page['summary'].html}</div>" if page.get("summary") else "")]
        if page.get("task"):
            blocks.append(f"<h2>Task</h2><div>{page['task'].html}</div>")
        tips = page.get("tips") or []
        if tips:
            shown = "".join(f"<li>{tip.html}</li>" for tip in tips[:page["tips_shown"]])
            tip_html = "<h2>Tips</h2>" + (f"<ul>{shown}</ul>" if shown else "")
            if page["tips_left"] > 0:
                label = "Give me another Tip!" if page["tips_shown"] else "Give me a Tip!"
                tip_html += f'<p align="center"><a href="tutorial:tip">{label}</a></p>'
            blocks.append(tip_html)
        if wide and len(blocks) > 1:
            width = 100 // len(blocks)
            cells = "".join(f'<td valign="top" width="{width}%" style="padding: 0px 10px;">{b}</td>'
                            for b in blocks)
            return f'<table width="100%" cellspacing="0" cellpadding="0"><tr>{cells}</tr></table>'
        return "".join(blocks)

    def _anchor(self, url):
        self.link_activated.emit(url.toString())


class _Browser(QTextBrowser):
    """The step's pictures (element grabs, icons) come from the page."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.resources = {}

    def loadResource(self, kind, url):
        image = self.resources.get(url.toString())
        if image is not None:
            return image
        return super().loadResource(kind, url)


class FloatingWindow(QWidget):
    """createFloatingPanel's window: always above the main window."""

    close_requested = Signal()

    def __init__(self, main_window, title):
        super().__init__(main_window, Qt.WindowType.Tool)
        self.setObjectName("tutorialFloating")
        self.setProperty(TUTORIAL_PROPERTY, True)
        self.setWindowTitle(title)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._closing = False

    def set_panel(self, panel):
        self.layout().addWidget(panel)
        panel.show()

    def take_panel(self, panel):
        self.layout().removeWidget(panel)
        panel.setParent(None)

    def close_for_good(self):
        self._closing = True
        self.close()

    def closeEvent(self, event):
        if not self._closing:
            # The window's close button stops the tutorial (ui.js's
            # "close" listener), unless the logic vetoes.
            event.ignore()
            self.close_requested.emit()
            return
        super().closeEvent(event)


def floating_geometry(anchor_rect, orientation, size=FLOAT_SIZE, margin=FLOAT_MARGIN, width=None, height=None,
                      position="end"):
    """createFloatingPanel's position and size over the anchor (global
    coordinates): along its end (right when vertical, bottom when
    horizontal), `margin` in from its edges."""
    if orientation == "horizontal":
        h = height or size
        w = anchor_rect.width() - 2 * margin
        x = anchor_rect.x() + margin
        y = (anchor_rect.bottom() + 1 - h - margin) if position == "end" else anchor_rect.y() + margin
    else:
        w = width or size
        h = anchor_rect.height() - 2 * margin
        y = anchor_rect.y() + margin
        x = (anchor_rect.right() + 1 - w - margin) if position == "end" else anchor_rect.x() + margin
    return QRect(x, y, max(w, 150), max(h, 150))


# -- docking ------------------------------------------------------------------------------

class Dock:
    """The docked panel's place: a splitter put where the editor column
    (vertical) or the editor (horizontal) was, holding it and the panel,
    so the window's own splitters keep their children."""

    def __init__(self, window, panel, orientation):
        self.window = window
        self.panel = panel
        self.orientation = orientation
        self.splitter = None
        self.parent_splitter = None
        self.original = None

    def _target(self):
        if self.orientation == "horizontal":
            parent = self.window.findChild(QSplitter, "bottom_splitter")
            name = "komodo-editor-vbox-inner"
        else:
            parent = self.window.findChild(QSplitter, "komodo-hbox")
            name = "bottom_splitter"
        if parent is None:
            return None, None
        for i in range(parent.count()):
            if parent.widget(i).objectName() == name:
                return parent, i
        return None, None

    def attach(self):
        parent, index = self._target()
        if parent is None:
            return False
        sizes = parent.sizes()
        vertical = self.orientation != "horizontal"
        splitter = QSplitter(Qt.Orientation.Horizontal if vertical else Qt.Orientation.Vertical)
        splitter.setObjectName("tutorialSplitter")
        splitter.setChildrenCollapsible(False)
        original = parent.replaceWidget(index, splitter)
        splitter.addWidget(original)
        splitter.addWidget(self.panel)
        splitter.setStretchFactor(0, 1)
        original.show()
        self.panel.show()
        splitter.show()
        parent.setSizes(sizes)
        total = sizes[index] if index < len(sizes) and sizes[index] > 0 else (
            splitter.width() if vertical else splitter.height())
        extent = DOCKED_WIDTH if vertical else DOCKED_HEIGHT
        splitter.setSizes([max(total - extent, 100), extent])
        self.splitter, self.parent_splitter, self.original = splitter, parent, original
        return True

    def detach(self):
        if self.splitter is None:
            return
        parent, splitter, original = self.parent_splitter, self.splitter, self.original
        sizes = parent.sizes()
        index = parent.indexOf(splitter)
        self.panel.setParent(None)
        original.setParent(None)
        parent.replaceWidget(index, original)
        original.show()
        parent.setSizes(sizes)
        splitter.setParent(None)
        splitter.deleteLater()
        self.splitter = self.parent_splitter = self.original = None


# -- callouts -----------------------------------------------------------------------------

class CalloutOverlay(QWidget):
    """ui.callout: the window darkened but for the element, the message
    and a Close button over the largest dark part."""

    def __init__(self, element, message):
        top = element.window()
        super().__init__(top)
        self.setObjectName("tutorial-callout")
        self.element = element
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.message = QWidget(self)
        self.message.setObjectName("tutorial-callout-message")
        layout = QVBoxLayout(self.message)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label = QLabel(message or "")
        self.label.setObjectName("tutorial-callout-text")
        self.label.setWordWrap(True)
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setStyleSheet("color: #FFF; font-weight: bold; font-size: 15pt; background: transparent;")
        layout.addWidget(self.label)
        self.close_button = QPushButton("Close")
        self.close_button.setObjectName("tutorial-callout-close")
        self.close_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.close_button.clicked.connect(self.close)
        layout.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignHCenter)
        self._watcher = _MoveWatcher(top, self.close)
        self.layout_overlay()

    def hole(self):
        """The element's rectangle in the overlay, with the padding."""
        top_left = self.element.mapTo(self.parentWidget(), QPoint(0, 0))
        return QRect(top_left, self.element.size()).adjusted(
            -CALLOUT_PADDING, -CALLOUT_PADDING, CALLOUT_PADDING, CALLOUT_PADDING).intersected(self.rect())

    def dark_parts(self):
        """The four blackout panels: top, right, bottom, left."""
        r, hole = self.rect(), self.hole()
        top = QRect(0, 0, r.width(), max(hole.top(), 0))
        right = QRect(hole.right() + 1, top.height(), max(r.width() - hole.right() - 1, 0),
                      max(r.height() - top.height(), 0))
        bottom = QRect(0, hole.bottom() + 1, max(r.width() - right.width(), 0), max(r.height() - hole.bottom() - 1, 0))
        left = QRect(0, top.height(), max(hole.left(), 0), max(r.height() - top.height() - bottom.height(), 0))
        return [top, right, bottom, left]

    def layout_overlay(self):
        parent = self.parentWidget()
        self.setGeometry(parent.rect())
        self.setMask(QRegion(self.rect()).subtracted(QRegion(self.hole())))
        largest = max(self.dark_parts(), key=lambda rect: rect.width() * rect.height())
        self.message.setGeometry(largest)
        self.raise_()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 204))  # rgba(0,0,0,0.8)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        if self._watcher is not None:
            self._watcher.stop()
            self._watcher = None
        super().closeEvent(event)


class _MoveWatcher(QObject):
    """Calls back when the window moves or is resized (the callout's
    DOMAttrModified listener on x, y, width and height)."""

    def __init__(self, window, callback):
        super().__init__(window)
        self._window = window
        self._callback = callback
        window.installEventFilter(self)

    def stop(self):
        self._window.removeEventFilter(self)
        self.deleteLater()

    def eventFilter(self, obj, event):
        if obj is self._window and event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
            QTimer.singleShot(0, self, self._callback)
        return False


# -- the warning when another window opens -------------------------------------------------

_DIALOG_TYPES = (QMessageBox, QFileDialog, QInputDialog)


class WindowOpenWatcher(QObject):
    """onWindowOpen: while the panel is docked, the first other window
    that opens gets a note that the tutorial is in the main window
    (once per tutorial; opts.warnOnWindowOpen false turns it off).
    Simple dialogs (messages, file pickers, prompts) don't count, as
    Komodo left out its dialogs folder."""

    def __init__(self, controller):
        super().__init__(controller.window)
        self.controller = controller
        QApplication.instance().installEventFilter(self)

    def stop(self):
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow():
            self.controller.window_opened(obj)
        return False


def is_counted_window(widget, main_window):
    if widget is main_window or isinstance(widget, _DIALOG_TYPES) or widget.property(TUTORIAL_PROPERTY):
        return False
    if widget.windowType() in (Qt.WindowType.Popup, Qt.WindowType.ToolTip, Qt.WindowType.SplashScreen):
        return False
    if widget.inherits("QMenu") or widget.inherits("QComboBoxPrivateContainer"):
        return False
    return isinstance(widget, (QDialog, QWidget)) and widget.windowType() in (
        Qt.WindowType.Window, Qt.WindowType.Dialog)


def window_open_warning(parent):
    box = QMessageBox(QMessageBox.Icon.Information, "Komodo", WINDOW_OPEN_WARNING, QMessageBox.StandardButton.Ok,
                      parent)
    box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    box.open()
    return box

"""Recently viewed tabs: a port of viewhistory.p.js.

A stack of the views, most recent first. cmd_bufferNextMostRecent
(Ctrl+Tab) and cmd_bufferNextLeastRecent step through it; while Ctrl is
held that is one buffer switching session and the stack stays as it
was, so repeated Ctrl+Tab goes further back. Releasing Ctrl ends the
session and the view arrived at becomes the most recent.
select_most_recent_buffer_on_buffer_close uses it to choose the tab
that follows a closed one.
"""
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QApplication


class ViewHistory(QObject):
    def __init__(self, make_current, parent=None):
        super().__init__(parent)
        self._make_current = make_current
        self.views = []
        self.current = None
        self.in_session = False
        self._listening = False

    def view_changed(self, view):
        """handle_current_view_changed."""
        self.current = view
        if view is not None:
            self.set_most_recent(view)

    def view_opened(self, view):
        self.set_most_recent(view)

    def view_closed(self, view):
        """removeRecentView."""
        if view in self.views:
            self.views.remove(view)
        if view is self.current:
            self.current = None

    def set_most_recent(self, view):
        if self.in_session:
            return  # the stack stays while switching
        if view in self.views:
            self.views.remove(view)
        self.views.insert(0, view)

    def _current_index(self):
        if len(self.views) < 2 or self.current not in self.views:
            return -1
        return self.views.index(self.current)

    def next_most_recent(self):
        index = self._current_index()
        return None if index < 0 else self.views[(index + 1) % len(self.views)]

    def next_least_recent(self):
        index = self._current_index()
        return None if index < 0 else self.views[(index - 1) % len(self.views)]

    def do_next_most_recent(self):
        self._switch(self.next_most_recent())

    def do_next_least_recent(self):
        self._switch(self.next_least_recent())

    def _switch(self, view):
        if view is None:
            return
        self.in_session = True
        if not self._listening:
            QApplication.instance().installEventFilter(self)
            self._listening = True
        self._make_current(view)
        held = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier
        if not QApplication.queryKeyboardModifiers() & held:
            self.end_session()  # Ctrl was already up (a menu, a macro)

    def end_session(self):
        """ctrlup: exitBufferSwitchingSession, then the view switched to
        is the most recent."""
        if self._listening:
            QApplication.instance().removeEventFilter(self)
            self._listening = False
        self.in_session = False
        if self.current is not None:
            self.set_most_recent(self.current)

    def eventFilter(self, obj, event):
        if (event.type() == QEvent.Type.KeyRelease
                and event.key() in (Qt.Key.Key_Control, Qt.Key.Key_Meta)):
            self.end_session()
        return False

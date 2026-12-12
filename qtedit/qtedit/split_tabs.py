"""Komodo's two tabbed views (bindings/views-multi.xml: view-1 and view-2
in a splitter), behind the QTabWidget calls main_window makes.

Tabs are numbered across both groups, the first group's first. New tabs
go into the current group. The second group is collapsed while it holds
no tab (Komodo collapses view-2 then, too). cmd_splittab, cmd_movetab
and cmd_rotateSplitter work on it.
"""
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QSplitter, QSplitterHandle, QTabWidget, QVBoxLayout, QWidget


class _Handle(QSplitterHandle):
    """views-multi.xml's splitter: a double click changes the orientation."""

    def mouseDoubleClickEvent(self, event):
        self.splitter().parent().rotate()


class _Splitter(QSplitter):
    def createHandle(self):
        handle = _Handle(self.orientation(), self)
        handle.setToolTip("Double-click to change orientation")
        return handle


class SplitTabs(QWidget):
    currentChanged = Signal(int)

    def __init__(self, make_tab_bar, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        # Komodo's default: view-2 below view-1 (views-multi orient).
        self.splitter = _Splitter(Qt.Orientation.Vertical)
        self.splitter.setChildrenCollapsible(False)
        layout.addWidget(self.splitter)
        self.groups = []
        for _ in range(2):
            group = QTabWidget()
            group.setTabBar(make_tab_bar())
            group.currentChanged.connect(lambda _i, g=group: self._group_changed(g))
            self.splitter.addWidget(group)
            self.groups.append(group)
        self.groups[1].hide()
        self.active = self.groups[0]
        self._focus_watch = _FocusWatcher(self)

    # Indexing -------------------------------------------------------------

    def _locate(self, index):
        if index < 0:
            return None, -1
        first = self.groups[0].count()
        if index < first:
            return self.groups[0], index
        if index - first < self.groups[1].count():
            return self.groups[1], index - first
        return None, -1

    def _global(self, group, local):
        if local < 0:
            return -1
        return local if group is self.groups[0] else self.groups[0].count() + local

    def group_of(self, widget):
        for group in self.groups:
            if group.indexOf(widget) >= 0:
                return group
        return None

    def count(self):
        return self.groups[0].count() + self.groups[1].count()

    def widget(self, index):
        group, local = self._locate(index)
        return group.widget(local) if group is not None else None

    def indexOf(self, widget):
        for group in self.groups:
            local = group.indexOf(widget)
            if local >= 0:
                return self._global(group, local)
        return -1

    def currentIndex(self):
        return self._global(self.active, self.active.currentIndex())

    def currentWidget(self):
        return self.active.currentWidget()

    def setCurrentIndex(self, index):
        group, local = self._locate(index)
        if group is None:
            return
        changed = group is not self.active
        self.active = group
        if group.currentIndex() != local:
            group.setCurrentIndex(local)  # emits through _group_changed
        elif changed:
            self.currentChanged.emit(self.currentIndex())

    def setCurrentWidget(self, widget):
        self.setCurrentIndex(self.indexOf(widget))

    def addTab(self, widget, *args):
        """addTab(widget, title) or addTab(widget, icon, title)."""
        local = self.active.addTab(widget, *args)
        self._update_visibility()
        return self._global(self.active, local)

    def insert_into(self, group, widget, title, icon=None):
        local = group.addTab(widget, title) if icon is None else group.addTab(widget, icon, title)
        self._update_visibility()
        return self._global(group, local)

    def removeTab(self, index):
        group, local = self._locate(index)
        if group is None:
            return
        group.removeTab(local)
        self._update_visibility()

    def _update_visibility(self):
        second = self.groups[1]
        show = second.count() > 0
        if show and second.isHidden():
            second.show()
            total = sum(self.splitter.sizes()) or 2
            self.splitter.setSizes([total // 2, total - total // 2])  # Komodo splits evenly
        elif not show:
            second.hide()
        if self.active.count() == 0:
            other = self.other_group(self.active)
            if other.count():
                self.active = other
                self.currentChanged.emit(self.currentIndex())

    # Per-tab properties ------------------------------------------------------

    def tabText(self, index):
        group, local = self._locate(index)
        return group.tabText(local) if group is not None else ""

    def setTabText(self, index, text):
        group, local = self._locate(index)
        if group is not None:
            group.setTabText(local, text)

    def tabIcon(self, index):
        group, local = self._locate(index)
        return group.tabIcon(local)

    def setTabIcon(self, index, icon):
        group, local = self._locate(index)
        if group is not None:
            group.setTabIcon(local, icon)

    def setTabToolTip(self, index, tip):
        group, local = self._locate(index)
        if group is not None:
            group.setTabToolTip(local, tip)

    def tabToolTip(self, index):
        group, local = self._locate(index)
        return group.tabToolTip(local) if group is not None else ""

    def tabBar(self, index=None):
        """The tab bar holding tab `index` (default: the current group's)."""
        if index is None:
            return self.active.tabBar()
        group, _local = self._locate(index)
        return (group or self.active).tabBar()

    def local_index(self, index):
        return self._locate(index)[1]

    def tab_bars(self):
        return [group.tabBar() for group in self.groups]

    def global_index(self, bar, local):
        for group in self.groups:
            if group.tabBar() is bar:
                return self._global(group, local)
        return -1

    # Whole-widget settings, for both groups ------------------------------------

    def setDocumentMode(self, on):
        for group in self.groups:
            group.setDocumentMode(on)

    def setTabsClosable(self, on):
        for group in self.groups:
            group.setTabsClosable(on)

    def set_corner_widgets(self, factory):
        for group in self.groups:
            group.setCornerWidget(factory(group.tabBar()), Qt.Corner.TopRightCorner)

    # Groups ---------------------------------------------------------------

    def other_group(self, group):
        return self.groups[1] if group is self.groups[0] else self.groups[0]

    def is_split(self):
        return self.groups[1].count() > 0

    def _group_changed(self, group):
        if group is self.active:
            self.currentChanged.emit(self.currentIndex())

    def activate_group_of(self, widget):
        """A click into the other group's view makes it current (lastFocused)."""
        group = self.group_of(widget)
        if group is not None and group is not self.active:
            self.active = group
            self.currentChanged.emit(self.currentIndex())

    def move_to_other_group(self, widget):
        """views-multi moveView: the tab goes to the end of the other group."""
        group = self.group_of(widget)
        if group is None:
            return -1
        local = group.indexOf(widget)
        title, icon, tip = group.tabText(local), group.tabIcon(local), group.tabToolTip(local)
        target = self.other_group(group)
        group.removeTab(local)
        new_local = target.addTab(widget, icon, title)
        target.setTabToolTip(new_local, tip)
        self.active = target
        target.setCurrentIndex(new_local)
        self._update_visibility()
        self.currentChanged.emit(self.currentIndex())
        return self._global(target, new_local)

    def rotate(self):
        """changeOrient: side by side <-> one above the other."""
        horizontal = self.splitter.orientation() == Qt.Orientation.Horizontal
        self.splitter.setOrientation(Qt.Orientation.Vertical if horizontal else Qt.Orientation.Horizontal)

    def orientation(self):
        return self.splitter.orientation()


class _FocusWatcher(QObject):
    """Focus moving into a tab of the other group switches the group."""

    def __init__(self, tabs):
        super().__init__(tabs)
        self._tabs = tabs
        from PySide6.QtWidgets import QApplication
        QApplication.instance().focusChanged.connect(self._focus_changed)

    def _focus_changed(self, _old, new):
        tabs = self._tabs
        while new is not None:
            if tabs.group_of(new) is not None:
                tabs.activate_group_of(new)
                return
            new = new.parentWidget()



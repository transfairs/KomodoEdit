"""A checkbox whose label wraps, as a XUL checkbox's does (its label is
a text node, which Gecko wraps when the box is narrower than the text;
e.g. Komodo's "Include all files and directories from the project base
directory"). At its full width it paints exactly like a QCheckBox."""
from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QCheckBox, QSizePolicy, QStyle, QStyleOptionButton


class WrappingCheckBox(QCheckBox):
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def _text_x(self):
        option = QStyleOptionButton()
        self.initStyleOption(option)
        return self.style().subElementRect(QStyle.SubElement.SE_CheckBoxContents, option, self).left()

    def _text_flags(self):
        return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap
                   | Qt.TextFlag.TextShowMnemonic)

    def _wrapped_height(self, width):
        text_width = max(1, width - self._text_x())
        bounds = self.fontMetrics().boundingRect(QRect(0, 0, text_width, 100000), self._text_flags(),
                                                 self.text())
        full = QCheckBox.sizeHint(self).height()
        return max(full, full + bounds.height() - self.fontMetrics().height())

    def sizeHint(self):
        hint = super().sizeHint()
        if 0 < self.width() < hint.width():
            return QSize(hint.width(), self._wrapped_height(self.width()))
        return hint

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        words = self.text().replace("&", "").split()
        longest = max((self.fontMetrics().horizontalAdvance(w) for w in words), default=0)
        return QSize(min(hint.width(), self._text_x() + longest + 4), hint.height())

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        if width >= QCheckBox.sizeHint(self).width():
            return QCheckBox.sizeHint(self).height()
        return self._wrapped_height(width)

    def paintEvent(self, event):
        if self.width() >= QCheckBox.sizeHint(self).width():
            super().paintEvent(event)
            return
        option = QStyleOptionButton()
        self.initStyleOption(option)
        text = option.text
        option.text = ""
        painter = QPainter(self)
        self.style().drawControl(QStyle.ControlElement.CE_CheckBox, option, painter, self)
        option.text = text
        contents = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxContents, option, self)
        full_height = QCheckBox.sizeHint(self).height()
        top = (full_height - self.fontMetrics().height()) // 2
        rect = QRect(contents.left(), top, self.width() - contents.left(), self.height() - top)
        self.style().drawItemText(painter, rect, self._text_flags(), option.palette, self.isEnabled(), text,
                                  self.foregroundRole())
        painter.end()

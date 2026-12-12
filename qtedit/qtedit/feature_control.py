"""Help > Check Configuration: featureControlPanel.xul.

One row per language whose syntax checking needs an interpreter, with
koFeatureStatusService's verdict: "Ready" when the interpreter the linter
would use exists (the pref'd one, else the one on PATH), else "Not
Functional" with the reason as tooltip. The checks run off the GUI
thread and again when an interpreter pref changes. The help button opens
the manual's Linting section, the cog the language's preferences page.

Unlike Komodo, the "Other Languages" row names what qtedit checks
without an interpreter (XML, JSON); JavaScript goes through Node.js
(linters.lint_javascript), and Komodo's Python row checks the "python"
that the Python linter would use, which may be a python3.
"""
import os
import threading

from PySide6.QtCore import QObject, QSize, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from qtedit import icons, linters
from qtedit.prefs import get_global_prefs
from qtedit.skin import qss

HELP_TOPIC = "editor.html#Linting"
READY_COLOR = QColor("#3cb73c")
ERROR_COLOR = QColor("#e0352b")

# (row label, feature name, interpreter pref, prefs panel id)
FEATURES = [
    ("Node.js", "Node.js Syntax Checking", "nodejsDefaultInterpreter", "nodejsItem"),
    ("Perl", "Perl Syntax Checking", "perlDefaultInterpreter", "perlItem"),
    ("Php", "PHP Syntax Checking", "phpDefaultInterpreter", "phpItem"),
    ("Python", "Python Syntax Checking", "pythonDefaultInterpreter", "pythonItem"),
    ("Python3", "Python3 Syntax Checking", "python3DefaultInterpreter", "python3Item"),
    ("Ruby", "Ruby Syntax Checking", "rubyDefaultInterpreter", "rubyItem"),
]
STATIC_ROWS = [
    ("XSLT", "Syntax Checking: Ready"),
    ("Other Languages", "Syntax Checking for XML, JSON: Ready"),
]
_INSTALLATION = {"Node.js": "NodeJS", "Php": "PHP"}


def interpreter_for(label, prefs):
    if label in ("Python", "Python3"):
        return linters.PythonLinter(label).interpreter(prefs)
    names = {"Node.js": ("node", "nodejs"), "Perl": ("perl",), "Php": ("php",), "Ruby": ("ruby",)}
    pref = next(f[2] for f in FEATURES if f[0] == label)
    return linters._executable(prefs, pref, *names[label])


def feature_status(label, prefs):
    """koFeatureStatusService._fsAcquirer for one feature: (status,
    reason or None)."""
    exe = interpreter_for(label, prefs)
    if exe and os.path.isfile(exe) and os.access(exe, os.X_OK):
        return "Ready", None
    return "Not Functional", f"Could not find a suitable {_INSTALLATION.get(label, label)} installation."


def _toolbar_button(button):
    """.button-toolbar-a: a bare icon in a row of label height."""
    button.setIconSize(QSize(16, 16))
    button.setFixedSize(QSize(20, 20))
    button.setStyleSheet("QToolButton { padding: 0; margin: 0; border: none; }")


class _Acquirer(QObject):
    ready = Signal(str, str, object)  # label, status, reason


class FeatureControlPanel(QDialog):
    def __init__(self, parent=None, prefs=None, open_help=None, open_prefs=None):
        super().__init__(parent)
        self.setObjectName("dialog-featurecontrolpanel")
        self.setProperty("koDialog", True)  # the dialog root's background (qss)
        self.setWindowTitle("Feature Control Panel")
        self.prefs = prefs if prefs is not None else get_global_prefs()
        self._open_help = open_help
        self._open_prefs = open_prefs
        self._acquirer = _Acquirer(self)
        self._acquirer.ready.connect(self._update, Qt.ConnectionType.QueuedConnection)
        self.status_labels = {}
        self.status_images = {}

        box = QFrame()
        box.setProperty("koGroupbox", True)
        box_layout = QVBoxLayout(box)
        box_layout.setContentsMargins(0, 0, 0, 0)
        caption = QLabel("Language Features")
        caption.setProperty("koCaption", True)
        box_layout.addWidget(caption)
        body = QFrame()
        body.setProperty("koGroupboxBody", True)
        grid = QGridLayout(body)
        metrics = qss.groupbox_metrics(qss.rem_px())
        grid.setContentsMargins(*metrics["body_padding"])
        grid.setHorizontalSpacing(0)
        grid.setVerticalSpacing(0)
        grid.setColumnMinimumWidth(0, 200)
        grid.setColumnStretch(1, 1)
        box_layout.addWidget(body)

        row = 0
        for label, _feature, _pref, panel in FEATURES:
            grid.addWidget(QLabel(label), row, 0)
            status = QLabel("Syntax Checking: Status Unknown")
            image = QLabel()
            self.status_labels[label] = status
            self.status_images[label] = image
            grid.addLayout(self._status_row(status, image, panel), row, 1)
            row += 1
        for label, text in STATIC_ROWS:
            grid.addWidget(QLabel(label), row, 0)
            image = QLabel()
            image.setPixmap(icons.icon("checkmark", 16, READY_COLOR).pixmap(16, 16))
            grid.addLayout(self._status_row(QLabel(text), image, None), row, 1)
            row += 1

        buttons = QDialogButtonBox()
        close = buttons.addButton("&Close", QDialogButtonBox.ButtonRole.RejectRole)
        close.clicked.connect(self.reject)
        button_row = QHBoxLayout()
        button_row.addStretch(1)
        button_row.addWidget(buttons)
        button_row.addStretch(1)  # buttonpack="center"

        layout = QVBoxLayout(self)
        layout.addWidget(box)
        layout.addSpacing(40)
        layout.addStretch(1)
        layout.addLayout(button_row)
        self.resize(640, self.sizeHint().height())

        self.prefs.changed.connect(self._pref_changed)
        self.request_status()

    def _status_row(self, status, image, panel):
        row = QHBoxLayout()
        row.setSpacing(4)
        row.addWidget(status)
        row.addWidget(image)
        help_button = QToolButton()
        help_button.setIcon(icons.icon("question4"))
        help_button.setToolTip("Help on Background Syntax Checking")
        help_button.setAutoRaise(True)
        _toolbar_button(help_button)
        help_button.clicked.connect(lambda: self._open_help and self._open_help(HELP_TOPIC))
        row.addWidget(help_button)
        row.addStretch(1)
        if panel is not None:
            cog = QToolButton()
            cog.setIcon(icons.icon("cog"))
            label = next(f[0] for f in FEATURES if f[3] == panel)
            cog.setToolTip(f"Configure {'PHP' if label == 'Php' else label}")
            cog.setAutoRaise(True)
            _toolbar_button(cog)
            cog.clicked.connect(lambda _c=False, p=panel: self._open_prefs and self._open_prefs(p))
            row.addWidget(cog)
        row.setContentsMargins(0, 2, 0, 2)
        holder = QWidget()
        holder.setLayout(row)
        wrap = QHBoxLayout()
        wrap.setContentsMargins(0, 0, 0, 0)
        wrap.addWidget(holder)
        return wrap

    def request_status(self, labels=None):
        """_requestFeatureStatus: the checks on a worker thread."""
        labels = labels or [f[0] for f in FEATURES]
        prefs = self.prefs

        def work():
            for label in labels:
                status, reason = feature_status(label, prefs)
                try:
                    self._acquirer.ready.emit(label, status, reason)
                except RuntimeError:  # the dialog is gone
                    return
        threading.Thread(target=work, name="feature-status", daemon=True).start()

    def _pref_changed(self, name):
        for label, _feature, pref, _panel in FEATURES:
            if name == pref:
                self.request_status([label])

    def _update(self, label, status, reason):
        """_updateFeatureControlPanel."""
        widget = self.status_labels.get(label)
        if widget is None:
            return
        widget.setText(f"Syntax Checking: {status}")
        widget.setToolTip(reason or "")
        image = self.status_images[label]
        if status == "Ready":
            image.setPixmap(icons.icon("checkmark", 16, READY_COLOR).pixmap(16, 16))
            image.setToolTip("")
        else:
            image.setPixmap(icons.icon("cross3", 16, ERROR_COLOR).pixmap(16, 16))
            image.setToolTip(reason or "")

    def done(self, result):
        try:
            self.prefs.changed.disconnect(self._pref_changed)
        except (RuntimeError, TypeError):
            pass
        super().done(result)

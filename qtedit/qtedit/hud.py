"""ko/shell's "hud": a floating panel over the editor area with a
command's output, its stop button turning into close when the command
ends (showOutputInHud). Run In-line and the Shell scope show their
commands in it.

Komodo's panel kept taking the focus back for a second after every
piece of output; this one takes it once when it opens.
"""

import re
import shutil

from PySide6.QtCore import QPoint, QProcess, QProcessEnvironment, Qt
from PySide6.QtGui import QFontDatabase, QTextCursor
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

_COLOR_RE = re.compile(r"\x1b?\[\d{0,2}m")


class OutputHud(QFrame):
    """ko/shell showOutputInHud: "$ command", the output and a stop (then
    close) button, over the middle of the editor area."""

    def __init__(self, anchor, description):
        super().__init__(anchor.window(), Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("hud-shell-output-panel")
        self.setProperty("class", "hud shell-output")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.anchor = anchor
        self.process = None
        self.temp_dir = None
        self.running = False
        self.editor_for_focus = None
        self.closed_callback = None
        self.finished_callback = None
        layout = QVBoxLayout(self)
        self.label = QLabel("$ " + description)
        layout.addWidget(self.label)
        self.output = QPlainTextEdit()
        self.output.setObjectName("hud-shell-output")
        self.output.setReadOnly(True)
        self.output.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.output.setFixedHeight(self.output.fontMetrics().lineSpacing() * 15 + 12)
        layout.addWidget(self.output)
        row = QHBoxLayout()
        row.addStretch(1)
        self.button = QPushButton("stop")
        self.button.clicked.connect(self._button_clicked)
        row.addWidget(self.button)
        layout.addLayout(row)
        self.setFixedWidth(500)

    def show_over(self):
        anchor = self.anchor
        self.adjustSize()
        top_left = anchor.mapToGlobal(QPoint(0, 0))
        self.move(top_left.x() + (anchor.width() - self.width()) // 2, top_left.y() + 100)
        self.show()
        self.raise_()
        self.output.setFocus()

    def append(self, text):
        bar = self.output.verticalScrollBar()
        at_bottom = bar.value() >= bar.maximum()
        cursor = self.output.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(_COLOR_RE.sub("", text))
        if at_bottom:
            bar.setValue(bar.maximum())

    def text(self):
        return self.output.toPlainText()

    def run(self, program, argv, cwd, env=None, temp_dir=None):
        """program with its arguments."""
        process = self._process(cwd, env, temp_dir)
        process.start(program, argv)

    def run_shell(self, command, cwd, env=None, shell=None):
        """A command line through the shell (ko/shell exec)."""
        from qtedit import shell as shell_module
        process = self._process(cwd, env, None)
        shell_module.setup(process, command, shell)
        process.start()

    def _process(self, cwd, env, temp_dir):
        from qtedit import shell
        self.temp_dir = temp_dir
        process = QProcess(self)
        process.setWorkingDirectory(cwd)
        environment = QProcessEnvironment.systemEnvironment()
        for name, value in (env or {}).items():
            environment.insert(name, value)
        process.setProcessEnvironment(environment)
        process.readyReadStandardOutput.connect(
            lambda: self.append(shell.decode(process.readAllStandardOutput())))
        process.readyReadStandardError.connect(
            lambda: self.append(shell.decode(process.readAllStandardError())))
        process.finished.connect(self._finished)
        process.errorOccurred.connect(self._error)
        self.process = process
        self.running = True
        return process

    def _finished(self, code, status):
        if not self.running:
            return
        self.running = False
        self.button.setText("close")
        if status == QProcess.ExitStatus.CrashExit:
            self.append("\nFAIL: SIGTERM")
        elif code != 0:
            self.append(f"\nFAIL: {code}")
        self._cleanup()
        if self.finished_callback is not None:
            self.finished_callback(code if status == QProcess.ExitStatus.NormalExit else -1)

    def _error(self, error):
        if error == QProcess.ProcessError.FailedToStart and self.running:
            self.running = False
            self.append(f"FAIL: {self.process.errorString()}")
            self.button.setText("close")
            self._cleanup()

    def _cleanup(self):
        if self.temp_dir:
            shutil.rmtree(self.temp_dir, ignore_errors=True)
            self.temp_dir = None

    def _button_clicked(self):
        if self.running and self.process is not None:
            self.process.terminate()
        else:
            self.close()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and not self.running:
            self.close()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        if self.running and self.process is not None:
            self.running = False
            self.process.kill()
            self.process.waitForFinished(2000)
        self._cleanup()
        if self.closed_callback is not None:
            self.closed_callback(self)
        editor = self.editor_for_focus
        if editor is not None:
            QWidget.setFocus(editor)
        super().closeEvent(event)

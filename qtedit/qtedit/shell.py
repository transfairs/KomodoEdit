"""The system shell for user commands, as Komodo's koRunService used it:
/bin/sh -c on Linux and macOS, %ComSpec% /c (cmd.exe) on Windows."""
import os
import shlex
import sys

WINDOWS = sys.platform.startswith("win")
# subprocess creationflags for a console program started from the GUI:
# CREATE_NO_WINDOW on Windows, where pythonw.exe has no console for it to
# share and each call would flash a console window of its own.
NO_WINDOW = 0x08000000 if WINDOWS else 0


def python_executable():
    """sys.executable for running Python helpers (codeintel's driver, the
    debugpy adapter): python.exe where qtedit itself runs under
    pythonw.exe. Programs those start would each open a console window
    of their own under pythonw; under python.exe they share the hidden
    one QProcess gives it."""
    exe = sys.executable
    if WINDOWS:
        folder, name = os.path.split(exe)
        console = os.path.join(folder, "python.exe")
        if name.lower() == "pythonw.exe" and os.path.isfile(console):
            return console
    return exe


def comspec():
    """The Windows command interpreter (koRunService: ComSpec)."""
    return os.environ.get("ComSpec") or "cmd.exe"


def setup(proc, command, shell=None):
    """Make the QProcess run `command` through the shell: its program and
    arguments, for proc.start() or proc.startDetached() without arguments.
    `shell` replaces /bin/sh (not on Windows)."""
    if WINDOWS:
        # QProcess would quote a single argument again; cmd.exe wants the
        # command line as typed. /s: strip exactly the outer quotes, so a
        # command with quotes of its own stays intact.
        proc.setProgram(comspec())
        proc.setArguments([])
        proc.setNativeArguments(f'/s /c "{command}"')
    else:
        proc.setProgram(shell or "/bin/sh")
        proc.setArguments(["-c", command])


def quote(text):
    """`text` as one word for the shell."""
    if not WINDOWS:
        return shlex.quote(text)
    if text and not any(c in text for c in ' \t"&|<>^()%!'):
        return text
    return '"' + text.replace('"', '""') + '"'


def split(text):
    """A command line split into words (koRunService.argvSplit)."""
    return shlex.split(text, posix=not WINDOWS)


def decode(data):
    """A command's output as text: UTF-8, else (on Windows) the console's
    OEM code page, which cmd.exe and its builtins write."""
    data = bytes(data)
    if WINDOWS:
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            return data.decode("oem", "replace")
    return data.decode("utf-8", "replace")


def kill_tree(proc):
    """End a running QProcess with the processes it started: on Windows
    taskkill /T (Komodo's job object), as killing cmd.exe leaves its
    program running; elsewhere SIGTERM, then SIGKILL. Waits for it."""
    if WINDOWS:
        import subprocess
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.processId())],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=NO_WINDOW, timeout=10)
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        proc.terminate()
    if not proc.waitForFinished(1000):
        proc.kill()
        proc.waitForFinished(1000)

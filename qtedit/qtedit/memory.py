"""Help > Troubleshooting > Memory Usage (ko.help.memoryUsage).

Komodo opened Gecko's about:memory in a browser tab. qtedit's tab reports
what it can measure the same way, as a tree of sizes per process: qtedit
itself and the processes it started (code intelligence, linters, Qt
WebEngine), from /proc (resident, proportional and private memory, swap;
on Windows the working set and private bytes from the process API, on
macOS ps and libproc's resident size and footprint),
then qtedit's Python objects by type and the open documents' text. As in
about:memory, "Measure" measures again and "Minimize memory usage" frees
what it can (a garbage collection and malloc_trim, on Windows emptying
the working set, on macOS malloc's pressure relief) before measuring.
"""
import ctypes
import gc
import os
import subprocess
import sys
from collections import Counter

from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QHBoxLayout, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

TOP_TYPES = 15
WINDOWS = sys.platform.startswith("win")
MACOS = sys.platform == "darwin"


# -- Windows: the Toolhelp snapshot and GetProcessMemoryInfo -------------

if WINDOWS:
    from ctypes import wintypes

    class _PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]

    class _PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
                    ("PrivateUsage", ctypes.c_size_t)]

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _psapi = ctypes.WinDLL("psapi", use_last_error=True)


def _win_processes():
    """{pid: (parent pid, exe name)} of all processes."""
    found = {}
    snapshot = _kernel32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if not snapshot or snapshot == wintypes.HANDLE(-1).value:
        return found
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        ok = _kernel32.Process32FirstW(wintypes.HANDLE(snapshot), ctypes.byref(entry))
        while ok:
            found[entry.th32ProcessID] = (entry.th32ParentProcessID, entry.szExeFile)
            ok = _kernel32.Process32NextW(wintypes.HANDLE(snapshot), ctypes.byref(entry))
    finally:
        _kernel32.CloseHandle(wintypes.HANDLE(snapshot))
    return found


def _win_memory(pid):
    sizes = {}
    # PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ
    handle = _kernel32.OpenProcess(0x1000 | 0x0010, False, pid)
    if not handle:
        return sizes
    try:
        counters = _PROCESS_MEMORY_COUNTERS_EX()
        counters.cb = ctypes.sizeof(counters)
        if _psapi.GetProcessMemoryInfo(wintypes.HANDLE(handle), ctypes.byref(counters), counters.cb):
            sizes["rss"] = counters.WorkingSetSize
            sizes["private"] = counters.PrivateUsage
    finally:
        _kernel32.CloseHandle(wintypes.HANDLE(handle))
    return sizes


# -- macOS: ps for the process tree, libproc for the sizes ---------------

def _ps_processes(run=subprocess.run):
    """{pid: (parent pid, command line)} from ps."""
    try:
        out = run(["/bin/ps", "-axo", "pid=,ppid=,command="], capture_output=True, text=True,
                  timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    found = {}
    for line in out.splitlines():
        fields = line.split(None, 2)
        if len(fields) >= 2 and fields[0].isdigit() and fields[1].isdigit():
            found[int(fields[0])] = (int(fields[1]), fields[2] if len(fields) > 2 else "?")
    return found


def _mac_memory(pid):
    """proc_pid_rusage(RUSAGE_INFO_V0): the resident size and the footprint
    (Activity Monitor's "Memory"), as rss and private."""
    try:
        libproc = ctypes.CDLL("/usr/lib/libproc.dylib")
    except OSError:
        return {}
    # rusage_info_v0: a 16 byte uuid, then ten uint64: user and system time,
    # idle and interrupt wakeups, pageins, wired, resident, footprint, ...
    info = (ctypes.c_uint64 * 12)()
    if libproc.proc_pid_rusage(int(pid), 0, ctypes.byref(info)) != 0:
        return {}
    return {"rss": info[2 + 6], "private": info[2 + 7]}


def _program(cmdline):
    """A process's name from its command line; for "python
    .../oop_driver_main.py" the script, which says more than python."""
    cmdline = [a for a in cmdline if a]
    if not cmdline:
        return None
    program = os.path.basename(cmdline[0])
    if program.startswith("python") and len(cmdline) > 1:
        rest = [a for a in cmdline[1:] if not a.startswith("-")]
        if rest:
            return f"{program} {os.path.basename(rest[0])}"
    return program


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def process_name(pid):
    if WINDOWS:
        return _win_processes().get(pid, (0, "?"))[1]
    if MACOS:
        return _program(_ps_processes().get(pid, (0, "?"))[1].split()) or "?"
    program = _program((_read(f"/proc/{pid}/cmdline") or "").split("\0"))
    return program or (_read(f"/proc/{pid}/comm") or "?").strip()


def children(pid):
    """All descendants of pid, from /proc/*/stat's parent ids (Windows:
    the process snapshot's, macOS: ps's)."""
    parents = {}
    if WINDOWS or MACOS:
        for child, (parent, _name) in (_win_processes() if WINDOWS else _ps_processes()).items():
            if child != parent:
                parents.setdefault(parent, []).append(child)
    for entry in os.listdir("/proc") if os.path.isdir("/proc") else ():
        if not entry.isdigit():
            continue
        stat = _read(f"/proc/{entry}/stat")
        if not stat:
            continue
        # "pid (comm) state ppid ...": comm may hold spaces and parentheses.
        fields = stat[stat.rfind(")") + 2:].split()
        if len(fields) > 1 and fields[1].isdigit():
            parents.setdefault(int(fields[1]), []).append(int(entry))
    found, todo = [], [pid]
    while todo:
        for child in sorted(parents.get(todo.pop(0), [])):
            found.append(child)
            todo.append(child)
    return found


def process_memory(pid):
    """Bytes by kind: rss, pss, private, swap (what /proc has; Windows:
    rss, the working set, and private; macOS: rss and the footprint as
    private)."""
    if WINDOWS:
        return _win_memory(pid)
    if MACOS:
        return _mac_memory(pid)
    sizes = {}
    rollup = _read(f"/proc/{pid}/smaps_rollup")
    if rollup:
        keys = {"Rss": "rss", "Pss": "pss", "Swap": "swap",
                "Private_Clean": "private", "Private_Dirty": "private"}
        for line in rollup.splitlines():
            name, _, value = line.partition(":")
            if name in keys and value.split():
                sizes[keys[name]] = sizes.get(keys[name], 0) + int(value.split()[0]) * 1024
    if "rss" not in sizes:
        for line in (_read(f"/proc/{pid}/status") or "").splitlines():
            name, _, value = line.partition(":")
            if name in ("VmRSS", "VmSwap") and value.split():
                sizes["rss" if name == "VmRSS" else "swap"] = int(value.split()[0]) * 1024
    return sizes


def python_objects(limit=TOP_TYPES):
    """(count, [(type name, count)]) of the objects the collector tracks."""
    counts = Counter(type(o).__name__ for o in gc.get_objects())
    return sum(counts.values()), counts.most_common(limit)


def format_size(size):
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.2f} MB"
    if size >= 1024:
        return f"{size / 1024:.2f} KB"
    return f"{size} B"


def _size_line(size, total, label, indent=1):
    percent = f" ({100.0 * size / total:.1f}%)" if total else ""
    return f"{'  ' * indent}{format_size(size):>10}{percent} -- {label}"


def report(documents=()):
    """The report's text; documents: [(title, text length in bytes)]."""
    pid = os.getpid()
    lines = []
    kinds = (("rss", "resident"), ("pss", "proportional (resident, shared pages divided)"),
             ("private", "private (resident, not shared)"), ("swap", "swap"))
    total_rss = 0
    for number, proc in enumerate([pid] + children(pid)):
        sizes = process_memory(proc)
        total_rss += sizes.get("rss", 0)
        title = "Main Process" if number == 0 else process_name(proc)
        lines.append(f"{title} (pid {proc})" + (f": {process_name(proc)}" if number == 0 else ""))
        lines.append("")
        for key, label in kinds:
            if key in sizes:
                lines.append(_size_line(sizes[key], 0, label))
        if number == 0:
            count, top = python_objects()
            lines.append("")
            lines.append(f"  {count:>10} -- Python objects (by type)")
            for name, n in top:
                lines.append(f"  {n:>12} ({100.0 * n / count:.1f}%) -- {name}")
            if hasattr(sys, "getallocatedblocks"):
                lines.append(f"  {sys.getallocatedblocks():>10} -- Python allocated blocks")
            if documents:
                text_total = sum(size for _title, size in documents)
                lines.append("")
                lines.append(_size_line(text_total, 0, f"documents ({len(documents)}, text only)"))
                for title, size in sorted(documents, key=lambda d: -d[1]):
                    lines.append(_size_line(size, text_total, title, indent=2))
        lines.append("")
    lines.append(_size_line(total_rss, 0, "resident, all processes", indent=0))
    return "\n".join(lines) + "\n"


def minimize():
    """about:memory's "Minimize memory usage": collect garbage, and give
    freed heap back to the system where glibc can."""
    gc.collect()
    if WINDOWS:
        _psapi.EmptyWorkingSet(wintypes.HANDLE(_kernel32.GetCurrentProcess()))
        return
    if MACOS:
        try:
            ctypes.CDLL(None).malloc_zone_pressure_relief(None, 0)
        except (OSError, AttributeError):
            pass
        return
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass


class MemoryView(QWidget):
    """The report as a tab."""

    filepath = None
    toolbox_item = None
    tab_title = "about:memory"

    def __init__(self, documents=None, parent=None):
        super().__init__(parent)
        self._documents = documents or (lambda: [])
        self.text = QPlainTextEdit(self)
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        measure = QPushButton("Measure")
        measure.clicked.connect(self.measure)
        minimize_button = QPushButton("Minimize memory usage")
        minimize_button.clicked.connect(self.minimize)
        buttons = QHBoxLayout()
        buttons.addWidget(measure)
        buttons.addWidget(minimize_button)
        buttons.addStretch(1)
        layout = QVBoxLayout(self)
        layout.addLayout(buttons)
        layout.addWidget(self.text, 1)
        self.measure()

    def modify(self):
        return False

    def measure(self):
        self.text.setPlainText(report(self._documents()))

    def minimize(self):
        minimize()
        self.measure()

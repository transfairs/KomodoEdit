"""Build qtedit for Windows: a folder that runs where it is copied, and
a zip of it. Run it with the Windows Python to ship (python.org's or the
nuget package's, 3.11 or later; under Wine works too):

    python tools\\build_windows.py [DEST] [--no-zip] [--installer [--iscc ISCC.exe]]

DEST (default: build-windows\\qtedit) gets

    python\\     a copy of this interpreter, with qtedit and its
                dependencies installed into its own site-packages
    komodo\\     the parts of the Komodo tree qtedit reads
                (tools/stage_komodo_data.py)
    qtedit.exe  starts python\\pythonw.exe -m qtedit with
                QTEDIT_KOMODO_ROOT pointing at komodo\\
    qtedit.ico  Komodo Edit's icon, for shortcuts

--installer also builds qtedit-<version>-setup.exe beside DEST with Inno
Setup (tools/windows/qtedit.iss): ISCC from --iscc, the ISCC environment
variable or Inno Setup's usual install folders.

A real interpreter rather than a frozen one (PyInstaller and the like):
qtedit runs sys.executable itself, for codeintel's driver and the
debugpy adapter.

qtedit.exe is distlib's GUI launcher (pip's own, the one it puts in front
of gui-scripts) with the interpreter given as <launcher_dir>\\python\\
pythonw.exe, so the folder can move. Installing needs pip and the network
(the dependencies' wheels).
"""
import argparse
import io
import os
import shutil
import subprocess
import sys
import tomllib
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
QTEDIT_DIR = os.path.dirname(HERE)
sys.path.insert(0, QTEDIT_DIR)
sys.path.insert(0, HERE)

from qtedit.paths import REPO_ROOT  # noqa: E402
from stage_komodo_data import stage  # noqa: E402

ICON = "src/main/xre/app/komodo.edit.ico"
ISS = os.path.join(HERE, "windows", "qtedit.iss")

# Not needed at run time: the C headers and import libraries, the
# interpreter's own tests, Tk and IDLE, and whatever site-packages the
# building interpreter has (pytest and such): qtedit's are installed anew.
_SKIP_TOP = {"include", "libs", "tcl", "Tools", "Doc", "Scripts"}
_SKIP_LIB = {"site-packages", "test", "idlelib", "tkinter", "turtledemo", "__pycache__"}

# The launcher's script: the folder's komodo\ for qtedit.paths, then
# qtedit's own __main__.
LAUNCHER_MAIN = """\
import os
import sys

here = os.path.dirname(os.path.abspath(sys.argv[0]))
os.environ.setdefault("QTEDIT_KOMODO_ROOT", os.path.join(here, "komodo"))
from qtedit.__main__ import main
sys.exit(main())
"""


def copy_interpreter(dest, prefix=None):
    """sys.base_prefix (the interpreter, its DLLs and standard library)
    to `dest`, without the parts listed above."""
    prefix = prefix or sys.base_prefix

    def ignore(directory, names):
        rel = os.path.relpath(directory, prefix)
        if rel == ".":
            return {n for n in names if n in _SKIP_TOP}
        skipped = {n for n in names if n == "__pycache__" or n.endswith(".pyc")}
        if rel.lower() == "lib":
            skipped |= {n for n in names if n in _SKIP_LIB}
        return skipped
    shutil.copytree(prefix, dest, ignore=ignore)
    os.makedirs(os.path.join(dest, "Lib", "site-packages"), exist_ok=True)


def install_qtedit(python):
    """qtedit (this checkout) and its dependencies into `python`'s
    site-packages, with the building interpreter's pip. setuptools' build/
    goes before and after: it would bring along modules deleted since."""
    build_dir = os.path.join(QTEDIT_DIR, "build")
    shutil.rmtree(build_dir, ignore_errors=True)
    try:
        subprocess.run([sys.executable, "-m", "pip", "--python", python, "install",
                        "--no-warn-script-location", "--disable-pip-version-check",
                        QTEDIT_DIR], check=True)
    finally:
        shutil.rmtree(build_dir, ignore_errors=True)


def launcher(kind="w"):
    """distlib's launcher binary from pip: "w" the GUI one, "t" the
    console one."""
    import pip._vendor.distlib as distlib
    with open(os.path.join(os.path.dirname(distlib.__file__), f"{kind}64.exe"), "rb") as f:
        return f.read()


def launcher_exe(launcher_bytes, interpreter, script):
    """An .exe in distlib's layout: launcher, "#!" line, then a zip whose
    __main__.py the interpreter runs. `interpreter` may start with
    <launcher_dir>\\, the folder the .exe is in."""
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as zf:
        zf.writestr("__main__.py", script)
    return launcher_bytes + f"#!{interpreter}\r\n".encode("utf-8") + stream.getvalue()


def build(dest):
    if os.path.isdir(dest):
        shutil.rmtree(dest)
    os.makedirs(dest)
    python_dir = os.path.join(dest, "python")
    copy_interpreter(python_dir)
    install_qtedit(os.path.join(python_dir, "python.exe"))
    missing = stage(os.path.join(dest, "komodo"))
    shutil.copy2(os.path.join(REPO_ROOT, ICON), os.path.join(dest, "qtedit.ico"))
    with open(os.path.join(dest, "qtedit.exe"), "wb") as f:
        f.write(launcher_exe(launcher("w"), r"<launcher_dir>\python\pythonw.exe", LAUNCHER_MAIN))
    return missing


def version():
    with open(os.path.join(QTEDIT_DIR, "pyproject.toml"), "rb") as f:
        return tomllib.load(f)["project"]["version"]


def find_iscc(given=None):
    """Inno Setup's compiler: `given`, $ISCC, or where its installer puts
    it (for all users or just this one, Inno Setup 6 or 7)."""
    candidates = [given, os.environ.get("ISCC")]
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
        if base:
            candidates += [os.path.join(base, f"Inno Setup {n}", "ISCC.exe") for n in (7, 6)]
    return next((c for c in candidates if c and os.path.isfile(c)), None)


def build_installer(dest, iscc):
    """ISCC on qtedit.iss for the folder `dest`: the setup .exe beside it."""
    out = os.path.dirname(dest)
    subprocess.run([iscc, f"/DSourceDir={dest}", f"/DAppVersion={version()}", f"/O{out}", ISS], check=True)
    return os.path.join(out, f"qtedit-{version()}-setup.exe")


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("dest", nargs="?", default=os.path.join(QTEDIT_DIR, "build-windows", "qtedit"))
    parser.add_argument("--no-zip", action="store_true", help="only the folder")
    parser.add_argument("--installer", action="store_true", help="also the Inno Setup installer")
    parser.add_argument("--iscc", help="Inno Setup's ISCC.exe")
    args = parser.parse_args(argv[1:])
    if not sys.platform.startswith("win"):
        parser.error("run this with the Windows Python to ship")
    iscc = find_iscc(args.iscc) if args.installer else None
    if args.installer and not iscc:
        parser.error("no ISCC.exe: install Inno Setup or pass --iscc")
    dest = os.path.abspath(args.dest)
    missing = build(dest)
    for rel in missing:
        print(f"missing: {rel}", file=sys.stderr)
    print(dest)
    if not args.no_zip:
        print(shutil.make_archive(dest, "zip", os.path.dirname(dest), os.path.basename(dest)))
    if iscc:
        print(build_installer(dest, iscc))
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

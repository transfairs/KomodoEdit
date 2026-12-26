"""The tutorials' bundled files: Komodo IDE's sample tutorials
(src/samples/tools/Tutorials, copied into the toolbox once, as
koInitService.installSampleTools and koToolbox2 _add_tutorials did), the
new tutorial's templates (project/tutorialMetaTemplate.yaml and
tutorialLogicTemplate.js), the toolbox icon, and the sample projects of
Help > Tutorials (src/samples/*_tutorials).

In the bundled tutorials the documentation links had a space after
"komodo/12/" ("komodo/12/ manual/scc.html"), which broke them; the
copies here have it removed (a Komodo bug not copied).
"""
import os
import shutil

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
TUTORIALS_DIR = os.path.join(DATA_DIR, "Tutorials")
SAMPLES_DIR = os.path.join(DATA_DIR, "samples")
META_TEMPLATE = os.path.join(DATA_DIR, "tutorialMetaTemplate.yaml")
LOGIC_TEMPLATE = os.path.join(DATA_DIR, "tutorialLogicTemplate.js")
ICON = os.path.join(DATA_DIR, "tutorial.svg")
TUTORIALS_FOLDER = "Tutorials"
_IMPORTED = ".tutorials-imported"


def tutorial_icon():
    from PySide6.QtGui import QIcon
    return QIcon(ICON) if os.path.isfile(ICON) else QIcon()


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def import_tutorials(root_path, src_dir=TUTORIALS_DIR):
    """The "Tutorials" folder copied into the toolbox, once (a marker
    file remembers it, so deleted tutorials stay deleted). Tutorials the
    folder already has are kept."""
    marker = os.path.join(root_path, _IMPORTED)
    if os.path.exists(marker) or not os.path.isdir(src_dir):
        return False
    dest = os.path.join(root_path, TUTORIALS_FOLDER)
    os.makedirs(dest, exist_ok=True)
    for name in sorted(os.listdir(src_dir)):
        target = os.path.join(dest, name)
        if name.endswith(".ktf") and not os.path.exists(target):
            shutil.copyfile(os.path.join(src_dir, name), target)
    with open(marker, "w", encoding="utf-8"):
        pass
    return True


def install_sample_project(dest_dir, name, src_dir=SAMPLES_DIR):
    """<dest_dir>/<name>_tutorials with its sample files, when missing
    (installSamples); the project file's path, or None if there is no
    such tutorial."""
    folder = f"{name}_tutorials"
    src = os.path.join(src_dir, folder)
    if not os.path.isdir(src):
        return None
    dest = os.path.join(dest_dir, folder)
    project = os.path.join(dest, f"{name}_tutorial.komodoproject")
    if not os.path.exists(project):
        os.makedirs(dest, exist_ok=True)
        for entry in sorted(os.listdir(src)):
            target = os.path.join(dest, entry)
            if not os.path.exists(target):
                shutil.copyfile(os.path.join(src, entry), target)
    return project

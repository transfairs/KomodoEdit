"""Copy the parts of the Komodo tree qtedit reads at run time
(qtedit.paths.KOMODO_DATA) into a directory of their own, for an
installed qtedit that has no checkout around it: the snap stages
build-data/komodo and points QTEDIT_KOMODO_ROOT at it.

    python tools/stage_komodo_data.py [DEST]   (default: build-data/komodo)
"""
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from qtedit.paths import KOMODO_DATA, REPO_ROOT  # noqa: E402

# Build leftovers. (The add-ons' XUL, DTD and .properties files stay:
# qtedit reads their menus and strings.)
IGNORE = shutil.ignore_patterns(".consign", "*.pyc", "__pycache__", "Conscript")


def stage(dest, root=REPO_ROOT):
    """Copy KOMODO_DATA from `root` to `dest` (emptied first). Returns
    the relative paths that were missing."""
    if os.path.isdir(dest):
        shutil.rmtree(dest)
    missing = []
    for rel in KOMODO_DATA:
        src = os.path.join(root, rel)
        target = os.path.join(dest, rel)
        if os.path.isdir(src):
            shutil.copytree(src, target, ignore=IGNORE)
        elif os.path.isfile(src):
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy2(src, target)
        else:
            missing.append(rel)
    return missing


def main(argv):
    dest = os.path.abspath(argv[1] if len(argv) > 1 else os.path.join(os.path.dirname(HERE), "build-data", "komodo"))
    missing = stage(dest)
    for rel in missing:
        print(f"missing: {rel}", file=sys.stderr)
    print(dest)
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

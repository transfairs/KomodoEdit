"""Running from an installed qtedit (the snap): Komodo's files come from
QTEDIT_KOMODO_ROOT, a copy tools/stage_komodo_data.py makes of
qtedit.paths.KOMODO_DATA."""
import ast
import os
import subprocess
import sys
import tempfile
import unittest

from qtedit import paths

HERE = os.path.dirname(os.path.abspath(__file__))
QTEDIT_DIR = os.path.dirname(HERE)
PACKAGE_DIR = os.path.join(QTEDIT_DIR, "qtedit")
sys.path.insert(0, os.path.join(QTEDIT_DIR, "tools"))

import stage_komodo_data  # noqa: E402


# Komodo's tutorial sample files: data (some of it Python 2), not qtedit's modules.
TUTORIAL_SAMPLES = os.path.join(PACKAGE_DIR, "tutorials", "data")


def komodo_paths_in_source():
    """(file, line, relative path) of every os.path.join(...KOMODO_ROOT,
    "literal", ...) in qtedit's own modules (the literal leading parts)."""
    found = []
    for root, dirs, files in os.walk(PACKAGE_DIR):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", "codeintel3", "SilverCity")
                   and os.path.join(root, d) != TUTORIAL_SAMPLES]
        for name in files:
            if not name.endswith(".py"):
                continue
            path = os.path.join(root, name)
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read(), path)
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr == "join" and node.args):
                    continue
                first = node.args[0]
                name_of_first = first.id if isinstance(first, ast.Name) else getattr(first, "attr", None)
                if name_of_first != "KOMODO_ROOT":
                    continue
                parts = []
                for arg in node.args[1:]:
                    if not (isinstance(arg, ast.Constant) and isinstance(arg.value, str)):
                        break
                    parts.append(arg.value)
                found.append((path, node.lineno, "/".join(parts)))
    return found


class PathsTestCase(unittest.TestCase):
    def test_default_is_the_checkout(self):
        self.assertEqual(paths.REPO_ROOT, os.path.dirname(QTEDIT_DIR))
        self.assertTrue(os.path.isdir(os.path.join(paths.REPO_ROOT, "src", "chrome")))

    def test_environment_overrides(self):
        code = "from qtedit import icons, linters; print(icons.KOMODO_ROOT); print(linters.JSHINT)"
        out = subprocess.run(
            [sys.executable, "-c", code],
            cwd=QTEDIT_DIR, env=dict(os.environ, QTEDIT_KOMODO_ROOT="/opt/komodo-data", QT_QPA_PLATFORM="offscreen"),
            capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(out, ["/opt/komodo-data", os.path.join("/opt/komodo-data", "contrib", "jslint", "jshint.js")])

    def test_every_komodo_path_is_staged(self):
        found = komodo_paths_in_source()
        self.assertGreater(len(found), 15)
        for path, line, rel in found:
            with self.subTest(f"{os.path.relpath(path, QTEDIT_DIR)}:{line} {rel}"):
                self.assertTrue(rel, "a KOMODO_ROOT path without literal parts")
                self.assertTrue(any(rel == entry or rel.startswith(entry + "/") for entry in paths.KOMODO_DATA),
                                f"{rel} is not in paths.KOMODO_DATA")


class StageTestCase(unittest.TestCase):
    def test_stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "komodo")
            self.assertEqual(stage_komodo_data.stage(dest), [])
            for rel in ("contrib/jslint/jshint.js",
                        "src/codeintel/lib/codeintel2/catalogs/jquery.cix",
                        "src/main/komodo128.edit.png",
                        "src/udl/skel/MXML/xmlcatalogs/catalog.xml",
                        "src/chrome/komodo/skin/global/icons/fonts/icomoon.ttf",
                        "src/schemes/color_schemes/Solarized.ksf"):
                self.assertTrue(os.path.isfile(os.path.join(dest, rel)), rel)
            self.assertFalse(os.path.exists(os.path.join(dest, "build")))
            leftovers = [name for _root, _dirs, files in os.walk(dest) for name in files if name == ".consign"]
            self.assertEqual(leftovers, [])

    def test_missing_part(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(stage_komodo_data.stage(os.path.join(tmp, "out"), root=tmp),
                             list(paths.KOMODO_DATA))

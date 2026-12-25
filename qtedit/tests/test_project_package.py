"""Komodo packages (.kpz) of projects and groups (koProjectPackageService)."""
import json
import os
import tempfile
import unittest
import zipfile

from qtedit import project_templates
from qtedit.projects import model, package

FLAT_KPF = """<?xml version="1.0" encoding="UTF-8"?>
<project id="p1" kpf_version="4" name="old.kpf">
<file id="f1" idref="p1" name="top.txt" url="top.txt"/>
<folder id="d1" idref="p1" name="Sources"/>
<file id="f2" idref="d1" name="a.py" url="src/a.py"/>
<folder id="d2" idref="p1" name="Snippets"/>
<snippet id="s1" idref="d2" name="hello" set_selection="false">hello</snippet>
<folder id="d3" idref="p1" name="Empty"/>
</project>
"""


def write(path, text=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    return path


class PackageTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "proj")
        for name in ("proj", "other", "new"):
            os.makedirs(self.path(name))
        self.project = model.create_project(os.path.join(self.root, "proj.komodoproject"), "proj.komodoproject")

    def path(self, *parts):
        return os.path.join(self.tmp.name, *parts)

    def test_group_package_round_trip(self):
        model.add_group(self.project, "G")
        group = self.project.folders[0]
        model.add_file(self.project, write(self.path("proj", "a.txt"), "A"), group)
        model.add_group(self.project, "Inner", group)
        model.add_file(self.project, write(self.path("proj", "sub", "b.txt"), "B"), group.folders[0])
        model.add_file(self.project, "sftp://host/r.txt", group)
        kpz = package.package_items([(self.project, group)], self.path("out", "g"))
        self.assertTrue(kpz.endswith("g.kpz"))  # .kpz added
        with zipfile.ZipFile(kpz) as zf:
            self.assertEqual(sorted(zf.namelist()), ["g/a.txt", "g/package.kpf", "g/sub/b.txt"])
        with self.assertRaises(package.PackageError):
            package.package_items([(self.project, group)], kpz, overwrite=False)

        other = model.create_project(self.path("other", "o.komodoproject"), "o")
        extract = self.path("profile", package.EXTRACT_DIR_NAME)
        new_group, tools = package.import_package(kpz, other, None, extract)
        self.assertEqual(tools, {})
        self.assertEqual(new_group.name, "g")
        loaded = model.load_project(other.path)
        g = loaded.folders[0].folders[0]
        self.assertEqual(g.name, "G")
        with open(model.file_path(loaded, g.files[0])) as f:
            self.assertEqual(f.read(), "A")
        self.assertTrue(model.file_path(loaded, g.files[0]).startswith(extract))
        with open(model.file_path(loaded, g.folders[0].files[0])) as f:
            self.assertEqual(f.read(), "B")
        self.assertEqual(g.files[1].url, "sftp://host/r.txt")
        self.assertFalse(os.path.exists(os.path.join(extract, "g", package.PACKAGE_KPF)))

    def test_project_package_as_template(self):
        write(os.path.join(self.root, ".komodotools", "t.komodotool"),
              json.dumps({"type": "snippet", "name": "t", "value": ["x"]}))
        model.add_file(self.project, write(self.path("proj", "in", "a.txt"), "inside"))
        model.add_file(self.project, write(self.path("elsewhere", "b.txt"), "outside"))
        model.set_project_pref(self.project, "tabWidth", 7)
        model.save_project(self.project)
        kpz = package.package_project(self.project, self.path("templates", "T.kpz"))
        with zipfile.ZipFile(kpz) as zf:
            self.assertEqual(sorted(zf.namelist()),
                             [".komodotools/t.komodotool", "b.txt", "in/a.txt", "package.kpf"])
        new, _tools = project_templates.create_project(kpz, self.path("new", "n.komodoproject"))
        self.assertEqual([model.file_path(new, f) for f in new.files],
                         [self.path("new", "in", "a.txt"), self.path("new", "b.txt")])
        with open(self.path("new", "b.txt")) as f:
            self.assertEqual(f.read(), "outside")
        self.assertEqual(model.project_prefs(new)["tabWidth"], 7)

    def test_flat_kpf_parts(self):
        folders, files = package.kpf_parts(FLAT_KPF, "/base")
        self.assertEqual([(f.name, f.url) for f in files], [("top.txt", os.path.normpath("/base/top.txt"))])
        self.assertEqual([f.name for f in folders], ["Sources", "Empty"])  # tools stay out
        self.assertEqual(folders[0].files[0].url, os.path.normpath("/base/src/a.py"))

    def test_import_a_kpf_and_its_tools(self):
        kpf = write(self.path("pkg", "old.kpf"), FLAT_KPF)
        write(self.path("pkg", "top.txt"), "t")
        group, tools = package.import_package(kpf, self.project, None, self.path("extract"))
        self.assertEqual(group.name, "old")
        self.assertEqual(model.file_path(self.project, group.files[0]), self.path("pkg", "top.txt"))
        self.assertTrue(os.path.exists(kpf))  # not a temporary one
        self.assertEqual(list(tools), ["hello"])
        self.assertTrue(tools["hello"].startswith(os.path.join(self.root, ".komodotools", "old")))

    def test_nothing_outside_the_extract_folder(self):
        kpz = self.path("evil.kpz")
        with zipfile.ZipFile(kpz, "w") as zf:
            zf.writestr("../escaped.txt", "x")
            zf.writestr("package.kpf", '<project id="p" kpf_version="5" name="e"/>')
        package.import_package(kpz, self.project, None, self.path("extract"))
        self.assertFalse(os.path.exists(self.path("escaped.txt")))


if __name__ == "__main__":
    unittest.main()

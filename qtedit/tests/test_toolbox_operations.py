import json
import os
import tempfile
import unittest
import zipfile

from qtedit.toolbox import model, operations as ops


def write_tool(folder, name, item_type="snippet", value="x"):
    return model.create_item(folder, name, item_type, value)


class OperationsTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = os.path.join(self._tmp.name, "tools")
        os.makedirs(self.root)

    def test_containers(self):
        menu = ops.create_container(self.root, "My Menu", ops.MENU)
        toolbar = ops.create_container(self.root, "Bar", ops.TOOLBAR)
        folder = ops.create_container(self.root, "plain", ops.FOLDER)
        self.assertEqual(ops.folder_data(menu), {"name": "My Menu", "type": "menu", "accesskey": "",
                                                 "priority": 100})
        self.assertEqual(ops.container_type(toolbar), ops.TOOLBAR)
        self.assertEqual(ops.container_type(folder), ops.FOLDER)
        self.assertFalse(os.path.exists(os.path.join(folder, ops.FOLDER_DATA)))
        sub = ops.create_container(menu, "sub")
        self.assertTrue(ops.in_menu_or_toolbar(sub, self.root))
        self.assertFalse(ops.in_menu_or_toolbar(folder, self.root))
        tree = model.scan_toolbox(self.root)
        self.assertEqual({f.name: f.type for f in tree.folders},
                         {"My Menu": "menu", "Bar": "toolbar", "plain": "folder"})

    def test_url_items(self):
        path = write_tool(self.root, "Docs", model.URL, "https://example.com")
        item = model.scan_toolbox(self.root).items[0]
        self.assertEqual((item.type, item.value, item.path), (model.URL, "https://example.com", path))

    def test_sorting_and_filtering(self):
        entries = [("b", False), ("Z", True), ("a", False), ("c", True)]
        self.assertEqual(ops.sort_entries(entries, ops.SORT_NATURAL),
                         [("c", True), ("Z", True), ("a", False), ("b", False)])
        self.assertEqual(ops.sort_entries(entries, ops.SORT_ASCENDING),
                         [("a", False), ("b", False), ("c", True), ("Z", True)])
        self.assertEqual(ops.sort_entries(entries, ops.SORT_DESCENDING)[0], ("Z", True))
        self.assertTrue(ops.name_matches("Hello Snippet", "snip"))
        self.assertFalse(ops.name_matches("Hello", "x"))

    def test_rename(self):
        path = write_tool(self.root, "Old")
        new = ops.rename(path, "New name")
        self.assertEqual(os.path.basename(new), "New_name.komodotool")
        self.assertEqual(model.scan_toolbox(self.root).items[0].name, "New name")
        folder = ops.create_container(self.root, "Menu", ops.MENU)
        new_folder = ops.rename(folder, "Other Menu")
        self.assertEqual(ops.folder_data(new_folder)["name"], "Other Menu")
        self.assertEqual(ops.folder_data(new_folder)["type"], "menu")
        with self.assertRaises(ops.ToolboxError):
            ops.rename(new, "  ")

    def test_paste(self):
        a = ops.create_container(self.root, "a")
        b = ops.create_container(self.root, "b")
        tool = write_tool(a, "T")
        self.assertEqual(ops.paste([tool], b, copying=True), [os.path.join(b, "T.komodotool")])
        self.assertTrue(os.path.exists(tool))
        name, start, end = ops.suggested_copy_name("T.komodotool", b)
        self.assertEqual((name, name[start:end]), ("T_Copy.komodotool", "_Copy"))
        ops.paste([tool], b, copying=True, new_name=name)
        self.assertEqual(model._read_data(os.path.join(b, name))["name"], "T_Copy")
        self.assertEqual(ops.suggested_copy_name("T.komodotool", b)[0], "T_Copy_2.komodotool")
        # A folder doesn't go into itself; a cut one moves.
        self.assertEqual(ops.paste([a], a, copying=False), [])
        ops.paste([a], b, copying=False)
        self.assertFalse(os.path.exists(a))
        self.assertTrue(os.path.exists(os.path.join(b, "a", "T.komodotool")))

    def test_save_as_and_zip(self):
        folder = ops.create_container(self.root, "F")
        tool = write_tool(folder, "T")
        out = os.path.join(self._tmp.name, "out")
        os.makedirs(out)
        self.assertEqual(ops.save_as([tool], os.path.join(out, "copy.komodotool"))[:2], (1, 0))
        self.assertEqual(ops.save_as([folder], out), (0, 1, []))
        self.assertEqual(ops.save_as([folder], out)[2], [folder])
        self.assertEqual(ops.overwrite([folder], out), (0, 1))

        archive = os.path.join(self._tmp.name, "tools.zip")
        self.assertEqual(ops.export_zip([folder], archive), 1)
        with zipfile.ZipFile(archive) as zf:
            self.assertEqual(zf.namelist(), ["F/T.komodotool"])
        other = ops.create_container(self.root, "other")
        self.assertEqual(ops.import_files(other, [archive, os.path.join(out, "copy.komodotool"),
                                                  __file__]), [__file__])
        self.assertTrue(os.path.exists(os.path.join(other, "F", "T.komodotool")))
        self.assertTrue(os.path.exists(os.path.join(other, "copy.komodotool")))
        bad = os.path.join(self._tmp.name, "bad.zip")
        with zipfile.ZipFile(bad, "w") as zf:
            zf.writestr("../evil.komodotool", "{}")
        ops.import_files(other, [bad])
        self.assertFalse(os.path.exists(os.path.join(self.root, "evil.komodotool")))
        imported = ops.import_directory(other, folder)
        self.assertTrue(os.path.exists(os.path.join(imported, "T.komodotool")))

    def test_v5_package(self):
        kpf = """<?xml version="1.0" encoding="UTF-8"?>
<project id="p1" kpf_version="5" name="pkg.kpf">
<folder id="f1" idref="p1" name="Stuff"></folder>
<snippet id="s1" idref="f1" name="Hi" set_selection="false">
hello
world
</snippet>
<URL id="u1" idref="f1" name="Site">https://example.com</URL>
<menu id="m1" idref="p1" name="Menu" accesskey="M" priority="50"></menu>
<macro id="k1" idref="m1" name="Run it" language="JavaScript">alert(1);</macro>
<livefolder id="l1" idref="p1" name="gone"/>
<preference-set idref="p1"><string id="x">y</string></preference-set>
</project>"""
        kpz = os.path.join(self._tmp.name, "pkg.kpz")
        with zipfile.ZipFile(kpz, "w") as zf:
            zf.writestr("Project/package.kpf", kpf)
        destination = ops.import_v5_package(self.root, kpz)
        self.assertEqual(os.path.basename(destination), "pkg")
        tree = model.scan_toolbox(destination)
        by_name = {f.name: f for f in tree.folders}
        self.assertEqual(sorted(by_name), ["Menu", "Stuff"])
        self.assertEqual(by_name["Menu"].type, "menu")
        self.assertEqual(by_name["Menu"].data["accesskey"], "M")
        snippet = [i for i in by_name["Stuff"].items if i.name == "Hi"][0]
        self.assertEqual(snippet.value, "hello\nworld\n")  # the tail newline, as in Komodo
        url = [i for i in by_name["Stuff"].items if i.name == "Site"][0]
        self.assertEqual((url.type, url.value), ("URL", "https://example.com"))
        self.assertEqual(by_name["Menu"].items[0].value, "alert(1);")
        with open(os.path.join(by_name["Menu"].path, ops.FOLDER_DATA)) as f:
            self.assertEqual(json.load(f)["children"], ["Run it"])
        empty = os.path.join(self._tmp.name, "empty.kpz")
        with zipfile.ZipFile(empty, "w") as zf:
            zf.writestr("readme.txt", "")
        with self.assertRaises(ops.ToolboxError):
            ops.import_v5_package(self.root, empty)

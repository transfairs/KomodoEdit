import os
import tempfile
import unittest
import zipfile
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QUrl  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import folder_templates as ft  # noqa: E402
from qtedit.main_window import MainWindow  # noqa: E402
from qtedit.toolbox import model  # noqa: E402

_app = QApplication.instance() or QApplication([])


class FolderTemplatesTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.src = os.path.join(self.root, "src")
        os.makedirs(os.path.join(self.src, "sub"))
        with open(os.path.join(self.src, "a.txt"), "w") as f:
            f.write("a")
        with open(os.path.join(self.src, "sub", "b.txt"), "w") as f:
            f.write("b")
        self.target = os.path.join(self.root, "target")

    def tearDown(self):
        self.tmp.cleanup()

    def read(self, *parts):
        with open(os.path.join(*parts)) as f:
            return f.read()

    def test_create_from_dir(self):
        templates = os.path.join(self.root, "folder-templates")
        url = ft.create_from_dir(self.src, templates, "web")
        self.assertEqual(os.path.normpath(QUrl(url).toLocalFile()), os.path.join(templates, "web"))
        self.assertEqual(self.read(templates, "web", "sub", "b.txt"), "b")
        url = ft.create_from_dir(self.src, templates, "web")
        self.assertTrue(url.endswith("/web-1"))
        with self.assertRaises(ft.TemplateError):
            ft.create_from_dir(os.path.join(self.src, "a.txt"), templates, "x")

    def test_use_folder_overwrites(self):
        os.makedirs(self.target)
        with open(os.path.join(self.target, "a.txt"), "w") as f:
            f.write("old")
        with open(os.path.join(self.target, "keep.txt"), "w") as f:
            f.write("keep")
        ft.use(QUrl.fromLocalFile(self.src).toString(), self.target, fetch=None)
        self.assertEqual(self.read(self.target, "a.txt"), "a")
        self.assertEqual(self.read(self.target, "sub", "b.txt"), "b")
        self.assertEqual(self.read(self.target, "keep.txt"), "keep")

    def test_use_zip_with_its_folder(self):
        path = os.path.join(self.root, "site.zip")
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("site/", "")
            archive.writestr("site/index.html", "<p>")
            archive.writestr("site/css/a.css", "a{}")
            archive.writestr("other.txt", "not this")
        ft.use(QUrl.fromLocalFile(path).toString(), self.target, fetch=None)
        self.assertEqual(sorted(os.listdir(self.target)), ["css", "index.html"])
        self.assertEqual(self.read(self.target, "css", "a.css"), "a{}")

    def test_use_flat_zip(self):
        path = os.path.join(self.root, "flat.zip")
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("x.txt", "x")
        ft.use(path, self.target, fetch=None)
        self.assertEqual(self.read(self.target, "x.txt"), "x")

    def test_zip_cannot_write_outside(self):
        path = os.path.join(self.root, "evil.zip")
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("evil/../../escaped.txt", "x")
        with self.assertRaises(ft.TemplateError):
            ft.use(path, self.target, fetch=None)
        self.assertFalse(os.path.exists(os.path.join(self.root, "escaped.txt")))

    def test_download(self):
        path = os.path.join(self.root, "dl.zip")
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("repo-main/README", "hi")
        with open(path, "rb") as f:
            data = f.read()
        fetched = []
        ft.use("https://github.com/someone/repo/archive/main.zip", self.target,
               fetch=lambda url: fetched.append(url) or data)
        self.assertEqual(self.read(self.target, "README"), "hi")
        self.assertEqual(fetched, ["https://github.com/someone/repo/archive/main.zip"])

    def test_errors(self):
        with self.assertRaises(ft.TemplateError) as cm:
            ft.use(QUrl.fromLocalFile(os.path.join(self.root, "nope")).toString(), self.target, fetch=None)
        self.assertIn("Local path does not exist", str(cm.exception))

        def fail(_url):
            raise OSError("offline")
        with self.assertRaises(ft.TemplateError) as cm:
            ft.use("https://example.com/t.zip", self.target, fetch=fail)
        self.assertIn("Download of folder template failed with message: offline", str(cm.exception))

    def test_github_subfolder(self):
        self.assertEqual(ft.github_subfolder("https://github.com/a/b/archive/v1.0.zip"), "b-v1.0")
        self.assertEqual(ft.github_subfolder("https://example.com/a/b/archive/v1.zip"), "")


class FolderTemplateWindowTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.src = os.path.join(self.tmp.name, "site")
        os.makedirs(self.src)
        with open(os.path.join(self.src, "index.html"), "w") as f:
            f.write("<p>")
        self.window = MainWindow(restore=False)

    def tearDown(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def test_template_from_folder_and_back(self):
        tool = self.window.new_template_from_folder(self.src, ask_name=lambda: "Site")
        self.assertTrue(tool.endswith(".komodotool"))
        found = model.templates(model.scan_toolbox(self.window._toolbox_root), model.FOLDER_TEMPLATE)
        item = next(i for _trail, i in found if i.path == tool)
        self.assertEqual(item.name, "Site")
        target = os.path.join(self.tmp.name, "new")
        asked = []
        self.assertTrue(self.window.new_folder_from_template(
            self.tmp.name, choose=lambda: item, ask_dir=lambda d: asked.append(d) or target))
        self.assertEqual(asked, [self.tmp.name])
        with open(os.path.join(target, "index.html")) as f:
            self.assertEqual(f.read(), "<p>")

    def test_add_and_edit(self):
        def fill(dialog):
            dialog.name_edit.setText("Remote")
            dialog.url_edit.setText("https://example.com/t.zip")
            dialog.author_edit.setText("me")
            return True
        path = self.window.add_folder_template(self.window._toolbox_root, ask=fill)
        item = model._parse_item(path)
        self.assertEqual((item.type, item.value, item.data["author"]),
                         (model.FOLDER_TEMPLATE, "https://example.com/t.zip", "me"))

        def edit(dialog):
            self.assertEqual(dialog.url_edit.text(), "https://example.com/t.zip")
            dialog.url_edit.setText("https://example.com/u.zip")
            return True
        self.window.edit_folder_template(item, ask=edit)
        self.assertEqual(model._parse_item(path).value, "https://example.com/u.zip")

    def test_errors_are_alerts(self):
        with mock.patch("qtedit.main_window.alert") as alert:
            self.assertFalse(self.window.use_folder_template(
                "https://example.com/t.zip", ask_dir=lambda d: self.tmp.name,
                fetch=lambda u: (_ for _ in ()).throw(OSError("offline"))))
        self.assertIn("offline", alert.call_args[0][1])

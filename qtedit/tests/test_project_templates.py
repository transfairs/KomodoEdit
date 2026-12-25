import importlib.util
import json
import os
import shutil
import tempfile
import unittest
import zipfile
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog, QWidget  # noqa: E402

from qtedit import macros, project_templates  # noqa: E402
from qtedit.projects import model as project_model  # noqa: E402

_app = QApplication.instance() or QApplication([])

ADDON_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "qtedit", "addons", "zendframework")
ZEND_KPZ = os.path.join(ADDON_DIR, "project-templates", "Zend Framework", "Zend_MVC_Project.kpz")


def load_zend():
    spec = importlib.util.spec_from_file_location("zend_addon_main", os.path.join(ADDON_DIR, "main.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TempCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def kpz(self, relative, kpf, files=None):
        path = os.path.join(self.tmp, *relative.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("package.kpf", kpf)
            for name, data in (files or {}).items():
                zf.writestr(name, data)
        return path


KPF = """<?xml version="1.0" encoding="UTF-8"?>
<project id="p" kpf_version="4" name="T.kpf">
<folder id="f" idref="p" name="Tools"></folder>
<snippet id="s" idref="f" name="Hi" set_selection="false">Hello
world</snippet>
<macro id="m" idref="p" name="oncreate" language="JavaScript">komodo.assertMacroVersion(3);</macro>
<preference-set idref="p">
  <boolean id="import_live">1</boolean>
  <string id="phpExtraPaths">/x</string>
</preference-set>
</project>"""


class TemplateListTestCase(TempCase):
    def test_tree_and_labels(self):
        addon = os.path.join(self.tmp, "addon")
        b = self.kpz("addon/project-templates/X/b10.kpz", KPF)
        a = self.kpz("addon/project-templates/X/b9.kpz", KPF)
        self.kpz("addon/top.kpz", KPF)  # not in a folder of the add-on: not listed
        # _sortPaths: its pattern doesn't split "b10" (Komodo's order).
        user = self.kpz("user/My Templates/Mine.kpz", KPF)
        self.assertEqual(project_templates.template_tree([addon], os.path.join(self.tmp, "user")),
                         [[b, a], [user]])
        self.assertEqual(project_templates.template_label(user), "Mine")

    def test_the_zend_add_on_brings_its_template(self):
        system, user = project_templates.template_tree([ADDON_DIR], os.path.join(self.tmp, "none"))
        self.assertEqual(system, [ZEND_KPZ])
        self.assertEqual(user, [])


class CreateProjectTestCase(TempCase):
    def test_files_prefs_and_tools(self):
        kpz = self.kpz("t/T.kpz", KPF, {"README.txt": b"read me", "../evil.txt": b"no"})
        path = os.path.join(self.tmp, "new", "Mine.komodoproject")
        project, tools = project_templates.create_project(kpz, path)
        self.assertEqual(project.name, "Mine")
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(open(os.path.join(self.tmp, "new", "README.txt")).read(), "read me")
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "evil.txt")))
        prefs = project_model.project_prefs(project_model.load_project(path))
        self.assertIs(prefs["import_live"], True)
        self.assertEqual(prefs["phpExtraPaths"], "/x")
        toolbox = os.path.join(self.tmp, "new", ".komodotools")
        snippet = project_templates.find_tool(toolbox, "snippet", "Hi")
        self.assertEqual(snippet.value, "Hello\nworld")
        self.assertEqual(snippet.path, os.path.join(toolbox, "Tools", "Hi.komodotool"))
        with open(snippet.path) as f:
            self.assertEqual(json.load(f)["set_selection"], "false")
        self.assertEqual(tools["oncreate"], os.path.join(toolbox, "oncreate.komodotool"))
        renamed = project_templates.rename_tool(tools["oncreate"], "Configure")
        self.assertFalse(os.path.exists(tools["oncreate"]))
        self.assertEqual(project_templates.find_tool(toolbox, "macro", "Configure").path, renamed)

    def test_not_a_package(self):
        kpz = os.path.join(self.tmp, "bad.kpz")
        with zipfile.ZipFile(kpz, "w") as zf:
            zf.writestr("other.txt", "x")
        with self.assertRaises(project_templates.TemplateError):
            project_templates.create_project(kpz, os.path.join(self.tmp, "p.komodoproject"))


class MacroBridgeTestCase(unittest.TestCase):
    def setUp(self):
        self.calls = []
        test = self

        class Utils:
            def addView(self):
                test.calls.append("addView")
        macros.GLOBALS["utils"] = Utils()
        self.addCleanup(macros.GLOBALS.pop, "utils")

    def test_a_global_s_method(self):
        macros.run("/*\n * header\n */\n\nutils.addView();\n", None, None)
        self.assertEqual(self.calls, ["addView"])
        with self.assertRaises(macros.MacroError):
            macros.parse("utils._private();")
        with self.assertRaises(macros.MacroError):
            macros.parse("other.addView();")

    def test_a_known_script(self):
        macros.SCRIPTS[macros.normalize_script("if (x) {\n  y();\n}")] = lambda: self.calls.append("script")
        self.addCleanup(macros.SCRIPTS.clear)
        macros.run("\n   if (x) {\n\n y();\n}  \n", None, None)
        self.assertEqual(self.calls, ["script"])


class FakeWindow(QWidget):
    def __init__(self, project):
        super().__init__()
        self.project = project
        self.opened = []
        self.changed = 0

    def current_project(self):
        return self.project

    def open_file(self, path):
        self.opened.append(path)

    def project_changed(self):
        self.changed += 1


class FakeAddon:
    def __init__(self, window):
        self._window = window
        self.prefs = {}
        self.globals = {}
        self.scripts = {}

    def window(self):
        return self._window

    def register_macro_global(self, name, obj):
        self.globals[name] = obj

    def register_macro_script(self, code, run):
        self.scripts[macros.normalize_script(code)] = run


class ZendTestCase(TempCase):
    def setUp(self):
        super().setUp()
        self.zend = load_zend()
        path = os.path.join(self.tmp, "site", "site.komodoproject")
        self.project, self.tools = project_templates.create_project(ZEND_KPZ, path)
        self.window = FakeWindow(self.project)
        self.addCleanup(self.window.deleteLater)
        self.addon = FakeAddon(self.window)
        self.zend.activate(self.addon)
        self.site = os.path.join(self.tmp, "site")

    def run_tool(self, name):
        item = project_templates.find_tool(os.path.join(self.site, ".komodotools"), "macro", name)
        with mock.patch.dict(macros.GLOBALS, self.addon.globals), \
                mock.patch.dict(macros.SCRIPTS, self.addon.scripts):
            macros.run(item.value, None, None)

    def test_helpers(self):
        z = self.zend
        self.assertEqual(z.fix_view_path("showAll"), "show-all")
        self.assertEqual(z.fix_view_path("show_all.now"), "show-all-now")
        self.assertEqual(z.capitalize("bLOG"), "Blog")
        self.assertEqual(z.tabstop_replace("blog", "class [[%tabstop:Name]]Controller [[%tabstop:Name]] "
                                                   "[[%tabstop:low]]!@#_currentPos!@#_anchor"),
                         "class BlogController Blog blog")
        self.assertIsNone(z.tabstop_replace("x", "no tabstops"))
        fw = os.path.join(self.tmp, "fw", "Zend")
        os.makedirs(fw)
        open(os.path.join(fw, "Version.php"), "w").close()
        self.assertEqual(z.replace_fw_path("", fw), fw)
        self.assertEqual(z.replace_fw_path("/a", fw), "/a" + os.pathsep + fw)
        self.assertEqual(z.replace_fw_path(fw, "/new/Zend"), "/new/Zend")
        self.assertEqual(z.replace_fw_path(os.pathsep.join(["/a", fw]), "/n"), os.pathsep.join(["/a", "/n"]))

    def test_configure_scaffolds_the_project(self):
        self.assertIn(macros.normalize_script(self.zend._template_macro("oncreate")), self.addon.scripts)
        with mock.patch.object(self.zend.ZendWizard, "exec", return_value=QDialog.DialogCode.Accepted):
            self.run_tool("oncreate")
        app = os.path.join(self.site, "application")
        for folder in ("controllers", "models", "views/scripts/index", "views/helpers", "views/filters"):
            self.assertTrue(os.path.isdir(os.path.join(app, folder)), folder)
        self.assertTrue(os.path.isdir(os.path.join(self.site, "library")))
        self.assertFalse(os.path.exists(os.path.join(self.site, "library", "Zend")))
        controller = os.path.join(app, "controllers", "IndexController.php")
        with open(controller) as f:
            text = f.read()
        self.assertIn("class IndexController extends Zend_Controller_Action", text)
        self.assertNotIn("!@#", text)
        with open(os.path.join(app, "views", "scripts", "index", "index.phtml")) as f:
            self.assertIn("<title>Index</title>", f.read())
        with open(os.path.join(self.site, "public", "index.php")) as f:
            self.assertEqual(f.read(), "<?php \nrequire '../application/bootstrap.php';")
        self.assertTrue(os.path.isfile(os.path.join(app, "bootstrap.php")))
        self.assertEqual(len(self.window.opened), 4)
        self.assertEqual(self.window.changed, 1)
        toolbox = os.path.join(self.site, ".komodotools")
        self.assertIsNone(project_templates.find_tool(toolbox, "macro", "oncreate"))
        self.assertIsNotNone(project_templates.find_tool(toolbox, "macro", "Configure"))
        # Configure again: the existing project stays as it is.
        with mock.patch.object(self.zend.ZendWizard, "exec", return_value=QDialog.DialogCode.Accepted), \
                mock.patch.object(self.zend.QMessageBox, "information") as alert:
            self.run_tool("Configure")
        alert.assert_not_called()

    def test_cancel_only_renames(self):
        with mock.patch.object(self.zend.ZendWizard, "exec", return_value=QDialog.DialogCode.Rejected):
            self.run_tool("oncreate")
        self.assertFalse(os.path.exists(os.path.join(self.site, "application")))
        self.assertIsNotNone(project_templates.find_tool(os.path.join(self.site, ".komodotools"),
                                                         "macro", "Configure"))

    def test_wizard_finds_the_framework(self):
        os.makedirs(os.path.join(self.site, "application"))
        os.makedirs(os.path.join(self.site, "public"))
        fw = os.path.join(self.site, "library", "Zend")
        os.makedirs(fw)
        open(os.path.join(fw, "Version.php"), "w").close()
        wizard = self.zend.ZendWizard(self.site, {})
        self.addCleanup(wizard.deleteLater)
        self.assertFalse(wizard.has_fs_desc.isHidden())
        self.assertTrue(wizard.use_default_fw.isChecked())
        self.assertEqual(wizard.result_args(), {"zendFwPath": fw, "hasFS": True, "scaffold": False,
                                                "projPath": self.site})
        wizard.use_default_path.setChecked(False)
        wizard.project_location.setText(os.path.join(self.tmp, "nowhere"))
        self.assertFalse(wizard.ok.isEnabled())

    def test_configure_sets_the_framework_path(self):
        fw = os.path.join(self.tmp, "zf", "Zend")
        os.makedirs(fw)
        open(os.path.join(fw, "Version.php"), "w").close()

        def run(wizard):
            wizard.framework_location.setText(fw)
            return QDialog.DialogCode.Accepted
        with mock.patch.object(self.zend.ZendWizard, "exec", run):
            self.run_tool("oncreate")
        prefs = project_model.project_prefs(project_model.load_project(self.project.path))
        self.assertEqual(prefs["phpExtraPaths"], fw)

    def test_new_controller_and_view(self):
        with mock.patch("qtedit.dialogs.prompt", return_value="blogPost"):
            self.run_tool("New Controller")
        path = os.path.join(self.site, "application", "controllers", "BlogpostController.php")
        with open(path) as f:
            self.assertIn("class BlogpostController", f.read())
        with mock.patch.object(self.zend, "prompt2", return_value=("Blog", "showAll")):
            self.run_tool("New View")
        path = os.path.join(self.site, "application", "views", "scripts", "blog", "show-all.phtml")
        with open(path) as f:
            self.assertIn("<h1>Showall</h1>", f.read())
        # A second time: the file stays, Komodo's alert.
        with mock.patch.object(self.zend, "prompt2", return_value=("Blog", "showAll")), \
                mock.patch.object(self.zend.QMessageBox, "information") as alert:
            self.run_tool("New View")
        self.assertIn("already exists", alert.call_args[0][2])


if __name__ == "__main__":
    unittest.main()

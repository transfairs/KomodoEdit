import os
import re
import stat
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QPushButton  # noqa: E402

from qtedit import interpreters  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.prefs_dialog import PreferencesDialog  # noqa: E402
from qtedit.prefs_panels import NOT_SUPPORTED_TIP  # noqa: E402

_app = QApplication.instance() or QApplication([])

PERL = "chrome://komodo/content/pref/pref-perl.xul"
PYTHON3 = "chrome://komodo/content/pref/pref-python3.xul"
RUBY = "chrome://komodo/content/pref/pref-ruby.xul"
PHP = "chrome://komodo/content/pref/pref-php.xul"
GOLANG = "chrome://golang/content/pref/pref-golang.xul"


class FakeTools:
    """Executables that print a version, in temp directories."""

    def __init__(self, case):
        self.root = tempfile.mkdtemp()
        case.addCleanup(lambda: __import__("shutil").rmtree(self.root))
        self.dirs = []
        interpreters._version_cache.clear()
        patcher = mock.patch.object(interpreters, "_user_path", side_effect=lambda prefs: list(self.dirs))
        patcher.start()
        case.addCleanup(patcher.stop)
        self.go_dirs = []  # stands in for $GOPATH/bin: no real ~/go/bin
        patcher = mock.patch.object(interpreters, "go_bin_dirs", side_effect=lambda env: list(self.go_dirs))
        patcher.start()
        case.addCleanup(patcher.stop)

    def add(self, dirname, name, output):
        directory = os.path.join(self.root, dirname)
        os.makedirs(directory, exist_ok=True)
        if directory not in self.dirs:
            self.dirs.append(directory)
        if sys.platform.startswith("win"):
            # A batch file (PATHEXT), echoing the lines with cmd's escapes.
            path = os.path.join(directory, name + ".bat")
            with open(path, "w") as f:
                f.write("@echo off\n")
                for line in output.splitlines():
                    line = re.sub(r"([&|<>^])", r"^\1", line).replace("%", "%%")
                    f.write(("echo " + line if line.strip() else "echo.") + "\n")
            return path
        path = os.path.join(directory, name)
        with open(path, "w") as f:
            f.write("#!/bin/sh\ncat <<'EOF'\n%s\nEOF\n" % output)
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        return path


class GoBinDirsTestCase(unittest.TestCase):
    def test_go_bin_dirs(self):
        self.assertEqual(interpreters.go_bin_dirs({"GOPATH": os.pathsep.join(["/a", "/b"])}),
                         [os.path.join("/a", "bin"), os.path.join("/b", "bin")])
        # expanduser("~") reads USERPROFILE on Windows
        with mock.patch.dict(os.environ, {"HOME": "/home/someone", "USERPROFILE": "/home/someone"}):
            self.assertEqual(interpreters.go_bin_dirs({}), [os.path.join("/home/someone", "go", "bin")])


class AppInfoTestCase(unittest.TestCase):
    def setUp(self):
        self.tools = FakeTools(self)

    def test_version_tuple(self):
        self.assertEqual(interpreters.version_tuple("5.36.0"), (5, 36, 0))
        self.assertEqual(interpreters.version_tuple("2.6rc2"), (2, 6))
        self.assertEqual(interpreters.version_tuple(""), ())

    def test_versions(self):
        perl = self.tools.add("a", "perl", "\nThis is perl 5, version 36, subversion 0 (v5.36.0) built for x")
        go = self.tools.add("a", "go", "go version go1.21.5 linux/amd64")
        node = self.tools.add("a", "node", "v20.1.0")
        ruby = self.tools.add("a", "ruby", "ruby 3.2.2 (2023-03-30) [x86_64-linux]")
        apps = interpreters.APP_INFOS
        self.assertEqual(apps["Perl"].version(perl), "5.36.0")
        self.assertEqual(apps["Go"].version(go), "1.21.5")
        self.assertEqual(apps["NodeJS"].version(node), "20.1.0")
        self.assertEqual(apps["Ruby"].version(ruby), "3.2.2")
        self.assertTrue(apps["Ruby"].is_supported(ruby))
        self.assertEqual(apps["Perl"].version("/no/such/perl"), "")

    def test_find_executables_puts_the_pref_first(self):
        first = self.tools.add("a", "perl", "This is perl, v5.8.8 built")
        second = self.tools.add("b", "perl", "This is perl, v5.8.8 built")
        prefs = PrefSet()
        self.assertEqual(interpreters.APP_INFOS["Perl"].find_executables(prefs), [first, second])
        prefs.set("perlDefaultInterpreter", second)
        self.assertEqual(interpreters.APP_INFOS["Perl"].find_executables(prefs), [second, first])

    def test_go_tools_from_gopath_bin(self):
        gocode = self.tools.add("a", "gocode", "")
        installed = self.tools.add("gopath", "gocode", "")
        self.tools.dirs.remove(os.path.dirname(installed))
        self.tools.go_dirs.append(os.path.dirname(installed))
        self.assertEqual(interpreters.APP_INFOS["Gocode"].find_executables(PrefSet()), [gocode, installed])
        self.assertEqual(interpreters.APP_INFOS["Perl"].find_executables(PrefSet()), [])

    def test_python_lists_only_its_major_version(self):
        py3 = self.tools.add("a", "python3", "3.12.1 (main) [GCC]")
        py = self.tools.add("a", "python", "2.7.18 (default) [GCC]")
        apps = interpreters.APP_INFOS
        self.assertEqual(apps["Python3"].find_executables(PrefSet()), [py3])
        self.assertEqual(apps["Python"].find_executables(PrefSet()), [py])


class InterpreterPanelTestCase(unittest.TestCase):
    def setUp(self):
        self.tools = FakeTools(self)
        self.prefs = PrefSet()
        self.dialogs = []

    def tearDown(self):
        for dialog in self.dialogs:
            dialog.deleteLater()
        _app.processEvents()

    def panel(self, url):
        dialog = PreferencesDialog(prefs=self.prefs)
        self.dialogs.append(dialog)
        return dialog, dialog.panel(url)

    def items(self, combo):
        return [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())]

    def browse_button(self, combo):
        row = combo.parentWidget().layout()
        return next(row.itemAt(i).widget() for i in range(row.count())
                    if isinstance(row.itemAt(i).widget(), QPushButton))

    def test_lists_interpreters_and_saves_the_choice(self):
        perl = self.tools.add("a", "perl", "This is perl, v5.8.8 built")
        dialog, panel = self.panel(PERL)
        combo = panel.elements["perlDefaultInterpreter"]
        self.assertTrue(combo.isEnabled())
        self.assertEqual(self.items(combo), [("Find on Path", ""), (perl, perl)])
        self.assertEqual(combo.currentIndex(), 0)
        self.assertTrue(panel.elements["no-avail-interps-message"].isHidden())
        self.assertEqual(dialog.changes(), {})
        combo.setCurrentIndex(1)
        self.assertEqual(dialog.changes(), {"perlDefaultInterpreter": perl})
        self.assertTrue(panel.elements["perlExtraPaths"].isEnabled())
        self.assertTrue(panel.elements["perlExcludePaths"].isEnabled())  # codeintel uses it

    def test_a_configured_interpreter_not_found_is_listed(self):
        self.prefs.set("perlDefaultInterpreter", "/opt/perl/bin/perl")
        _dialog, panel = self.panel(PERL)
        combo = panel.elements["perlDefaultInterpreter"]
        self.assertEqual(combo.currentData(), "/opt/perl/bin/perl")
        self.assertTrue(panel.elements["no-avail-interps-message"].isHidden())

    def test_none_found(self):
        _dialog, panel = self.panel(PERL)
        note = panel.elements["no-avail-interps-message"]
        self.assertFalse(note.isHidden())
        link = note.findChildren(QPushButton)[0]
        self.assertTrue(link.isEnabled())
        with mock.patch("qtedit.prefs_panels.QDesktopServices.openUrl") as open_url:
            link.click()
        self.assertEqual(open_url.call_args[0][0].toString(), "http://www.activestate.com/activeperl/")

    def test_browse_adds_and_chooses(self):
        _dialog, panel = self.panel(PERL)
        combo = panel.elements["perlDefaultInterpreter"]
        button = self.browse_button(combo)
        self.assertTrue(button.isEnabled())
        self.assertNotEqual(button.toolTip(), NOT_SUPPORTED_TIP)
        with mock.patch.object(QFileDialog, "getOpenFileName", return_value=("/x/perl", "")):
            button.click()
        self.assertEqual(combo.currentData(), "/x/perl")
        self.assertTrue(panel.elements["no-avail-interps-message"].isHidden())

    def test_browsed_python_of_the_wrong_version_asks(self):
        old = self.tools.add("old", "python", "2.7.18 (default)")
        _dialog, panel = self.panel(PYTHON3)
        combo = panel.elements["python3DefaultInterpreter"]
        with mock.patch.object(QFileDialog, "getOpenFileName", return_value=(old, "")), \
                mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as ask:
            self.browse_button(combo).click()
        self.assertIn("version 2.7, which should not work as a Python 3 interpreter", ask.call_args[0][2])
        self.assertEqual(combo.currentIndex(), 0)

    def test_ok_with_a_missing_interpreter_asks_fix_or_ignore(self):
        dialog, panel = self.panel(PERL)
        dialog.show_panel("editorItem")
        combo = panel.elements["perlDefaultInterpreter"]
        combo.addItem("/gone/perl", "/gone/perl")
        combo.setCurrentIndex(combo.count() - 1)

        def answer(text):
            return lambda box: next(b for b in box.buttons() if b.text() == text)
        with mock.patch.object(QMessageBox, "exec"), \
                mock.patch.object(QMessageBox, "clickedButton", answer("Fix")):
            self.assertFalse(dialog.apply())
        self.assertFalse(self.prefs.get("perlDefaultInterpreter"))
        self.assertIs(dialog.stack.currentWidget().widget(), panel)
        with mock.patch.object(QMessageBox, "exec"), \
                mock.patch.object(QMessageBox, "clickedButton", answer("Ignore")):
            self.assertTrue(dialog.apply())
        self.assertEqual(self.prefs.get("perlDefaultInterpreter"), "/gone/perl")

    def test_old_ruby_shows_the_version_note(self):
        self.tools.add("a", "ruby", "ruby 1.8.2 (2004-12-25) [i386]")
        new = self.tools.add("b", "ruby", "ruby 3.2.2 (2023-03-30) [x86_64-linux]")
        _dialog, panel = self.panel(RUBY)
        note = panel.elements["invalid-version-message"]
        self.assertFalse(note.isHidden())  # "Find on Path": the first found
        panel.elements["rubyDefaultInterpreter"].setCurrentIndex(2)
        self.assertEqual(panel.elements["rubyDefaultInterpreter"].currentData(), new)
        self.assertTrue(note.isHidden())

    def test_php_page(self):
        php = self.tools.add("a", "php", "8.3.6")
        _dialog, panel = self.panel(PHP)
        self.assertEqual(self.items(panel.elements["phpDefaultInterpreter"])[1], (php, php))
        self.assertTrue(panel.elements["phpConfigFile"].isEnabled())  # codeintel uses it

    def test_go_page(self):
        go = self.tools.add("a", "go", "go version go1.21.5 linux/amd64")
        self.prefs.set("userEnvironmentStartupOverride", "GOPATH=")
        dialog, panel = self.panel(GOLANG)
        e = panel.elements
        self.assertEqual(self.items(e["golangDefaultLocation"]), [("Find on Path", ""), (go, go)])
        self.assertTrue(e["golangDefaultLocation"].isEnabled())
        self.assertTrue(e["gocodeDefaultLocation"].isEnabled())  # codeintel3/lang_go.py
        self.assertTrue(e["godefDefaultLocation"].isEnabled())
        self.assertTrue(e["invalid-version-message"].isHidden())
        self.assertFalse(e["gopath-not-set"].isHidden())
        e["gopath-not-set"].findChildren(QPushButton)[0].click()
        self.assertEqual(dialog.tree.currentItem().data(0, 0x100 + 1), "environItem")


if __name__ == "__main__":
    unittest.main()

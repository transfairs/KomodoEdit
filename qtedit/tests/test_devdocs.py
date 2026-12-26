"""Komodo IDE's DevDocs add-on: the word at the cursor, the page scripts
and the window (QtWebEngine in a process of its own, on a local page
standing in for devdocs.io)."""

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import devdocs  # noqa: E402

_app = QApplication.instance() or QApplication([])

# devdocs.io's parts the add-on uses, built late like devdocs builds them.
PAGE = """<!DOCTYPE html>
<html><head><title>DevDocs Stand-in</title></head><body>
<script>
window.log = [];
setTimeout(function() {
    ["go", "node", "perl~5.38", "python~3.12", "ruby~3.3", "tcl_tk", "elixir"].forEach(function(name) {
        var a = document.createElement("a");
        a.setAttribute("data-enable", name);
        a.textContent = name;
        a.addEventListener("click", function() { window.log.push("enable " + name); });
        document.body.appendChild(a);
    });
    var input = document.createElement("input");
    input.name = "q";
    input.addEventListener("input", function() { window.log.push("search " + input.value); });
    document.body.appendChild(input);
}, 400);
</script>
<a id="out" href="https://example.org/doc" target="_blank">out</a>
</body></html>
"""

CHILD = textwrap.dedent("""
    import json, sys, time
    sys.path.insert(0, sys.argv[1])
    from PySide6.QtCore import QCoreApplication, Qt
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    from qtedit import devdocs
    from qtedit.prefs import PrefSet

    def wait(condition, timeout=20):
        end = time.monotonic() + timeout
        while not condition() and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)
        return condition()

    def js(window, code):
        box = []
        window.run_script(code, lambda value: box.append(value))
        wait(lambda: box)
        return box[0] if box else None

    prefs = PrefSet()
    opened = []
    from PySide6.QtCore import QUrl
    window = devdocs.open_docs(prefs, "os.path", url=QUrl.fromLocalFile(sys.argv[2]).toString(),
                               open_external=opened.append, storage=sys.argv[3])
    result = {}
    result["loaded"] = wait(lambda: window.ready)
    result["installed"] = prefs.get(devdocs.INSTALLED_PREF)
    wait(lambda: js(window, "window.qteditEnabled === undefined ? -1 : window.qteditEnabled") != -1)
    result["enabled"] = js(window, "window.qteditEnabled")
    wait(lambda: "search os.path" in (js(window, "JSON.stringify(window.log)") or ""))
    again = devdocs.open_docs(prefs, "json")
    result["same_window"] = again is window
    wait(lambda: "search json" in (js(window, "JSON.stringify(window.log)") or ""))
    result["log"] = json.loads(js(window, "JSON.stringify(window.log)"))
    result["title"] = window.windowTitle()
    js(window, "document.getElementById('out').click(); 1")
    wait(lambda: opened)
    result["opened"] = opened
    window.close()
    app.processEvents()
    result["closed"] = devdocs.current_window() is None
    print("RESULT " + json.dumps(result))
""")


def _drop(widget):
    """A test's editor really goes: a shown one left for later would be the
    focus a main window takes for its current editor."""
    from PySide6.QtCore import QCoreApplication, QEvent
    widget.close()
    widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    _app.processEvents()


class WordTestCase(unittest.TestCase):
    def setUp(self):
        from qtedit.editor import CodeEditor
        self.editor = CodeEditor()
        self.addCleanup(_drop, self.editor)

    def test_word_at_cursor(self):
        self.editor.setText("import os.path\nx = array_map-like(1)\n")
        self.editor.gotoPos(len("import os.pa"))
        self.assertEqual(devdocs.word_at_cursor(self.editor), "path")
        line2 = len("import os.path\n")
        self.editor.gotoPos(line2 + len("x = arr"))
        self.assertEqual(devdocs.word_at_cursor(self.editor), "array_map")  # Scintilla words end at "-"
        self.editor.gotoPos(line2)
        self.assertEqual(devdocs.word_at_cursor(self.editor), "x")
        self.assertEqual(devdocs.word_at_cursor(None), "")

    def test_scripts_quote_their_data(self):
        self.assertIn(json.dumps('a"b</script>'), devdocs.search_script('a"b</script>'))
        self.assertIn(json.dumps(devdocs.ENABLE), devdocs.enable_script())


class WindowTestCase(unittest.TestCase):
    def test_window_in_its_own_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            page = os.path.join(tmp, "devdocs.html")
            with open(page, "w", encoding="utf-8") as f:
                f.write(PAGE)
            # Chromium's GPU path dies under the offscreen platform once a
            # text field is drawn.
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu")
            proc = subprocess.run([sys.executable, "-c", CHILD, ROOT, page, os.path.join(tmp, "profile")],
                                  capture_output=True, text=True, timeout=120, env=env)
        lines = [line for line in proc.stdout.splitlines() if line.startswith("RESULT ")]
        if not lines and "WebEngine" in proc.stderr and "abort" in proc.stderr.lower():
            self.skipTest("QtWebEngine can't run here")
        self.assertTrue(lines, proc.stdout[-2000:] + proc.stderr[-3000:])
        result = json.loads(lines[0][len("RESULT "):])
        self.assertTrue(result["loaded"])
        self.assertTrue(result["installed"])
        self.assertEqual(result["enabled"], 6)
        self.assertEqual(result["log"][:6], ["enable go", "enable node", "enable perl~5.38", "enable python~3.12",
                                             "enable ruby~3.3", "enable tcl_tk"])
        self.assertIn("search os.path", result["log"])
        self.assertEqual(result["log"][-1], "search json")
        self.assertTrue(result["same_window"])
        self.assertEqual(result["title"], "DevDocs Stand-in")
        self.assertEqual(result["opened"], ["https://example.org/doc"])
        self.assertTrue(result["closed"])


class MainWindowTestCase(unittest.TestCase):
    def test_command_and_button(self):
        from unittest import mock
        from qtedit import toolbar
        from qtedit.main_window import MainWindow
        window = MainWindow(restore=False)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close_without_asking)
        window.new_file()
        editor = window._editor()
        editor.setText("json.dumps")
        editor.gotoPos(len("json.du"))
        with mock.patch.object(devdocs, "open_docs") as open_docs:
            window._komodo_commands()[devdocs.COMMAND].run()
        self.assertIs(open_docs.call_args.kwargs["editor"], editor)
        buttons = [b.id for g in toolbar.LEFT for b in g.buttons]
        # The add-on's button is appended after the overlays' (the HTTP
        # Inspector's, the Perl and Tcl Dev Kits').
        self.assertEqual(buttons[buttons.index("httpInspectorButton") + 1:buttons.index("openDocs")],
                         ["tb_pdkPerlMenu", "tb_tdkTclMenu"])
        self.assertEqual(devdocs.word_at_cursor(editor), "dumps")


if __name__ == "__main__":
    unittest.main()

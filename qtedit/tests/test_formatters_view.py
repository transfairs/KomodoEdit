"""ko.formatters on an editor: formatting the document, a selection or a
sub-language block, putting the caret back, the Format menu's regions
and items, format on save choices and the block highlighting."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from qtedit.formatters import defaults, service, view  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])

JS_ID = "{466cb9a4-5d74-46b9-8fdf-eacfc6faf260}"
CSS_ID = "{d800c5d0-4d6e-4160-9d0b-a5b6437a640a}"
TIDY_ID = "{e58137f6-341f-4363-a43d-afdece483c5d}"


class FakeNotifier:
    def __init__(self):
        self.messages = []

    def send(self, message, category=None, **opts):
        self.messages.append((message, category, opts.get("priority")))


class FakeWindow:
    def __init__(self):
        self.notifier = FakeNotifier()

    def current_project(self):
        return None


class UpperFormatter(service.Formatter):
    """Upper-cases, records what it got."""
    name = "upper"
    pretty_name = "Upper"
    languages = ("*",)

    def __init__(self):
        self.seen = []

    def format(self, context):
        self.seen.append(context.text)
        context.text = context.text.upper()


class EditorTestCase(unittest.TestCase):
    language = "JavaScript"

    def setUp(self):
        from qtedit.editor import CodeEditor
        self.global_prefs = PrefSet()
        self.prefs = PrefSet(self.global_prefs)
        self.editor = CodeEditor()
        self.editor.use_prefs(self.prefs)
        self.editor.set_komodo_language(self.language)
        self.editor.resize(600, 400)
        self.addCleanup(self._drop)
        self.window = FakeWindow()

    def _drop(self):
        self.editor.close()
        self.editor.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def set_text(self, text, caret=None):
        self.editor.setText(text)
        self.editor.emptyUndoBuffer()
        self.editor.setSavePoint()
        if caret is not None:
            self.editor.gotoPos(len(text[:caret].encode("utf-8")))

    def text(self):
        return self.editor.textRange(0, self.editor.length())

    def caret(self):
        """(line, column in characters)."""
        pos = self.editor.currentPos()
        line = self.editor.lineFromPosition(pos)
        return line, len(self.editor.textRange(self.editor.positionFromLine(line), pos))

    def messages(self):
        return [m for m, _c, _p in self.window.notifier.messages]


class DocumentTestCase(EditorTestCase):
    def test_format_document_and_caret_found_again(self):
        self.set_text("function f(a){if(a){return 1}else{return 2}}\nvar x=[1,2];\n", caret=50)
        self.assertTrue(view.format_view(self.editor, self.window))
        self.assertEqual(self.text(), "function f(a) {\n    if (a) {\n        return 1\n    } else {\n"
                                      "        return 2\n    }\n}\nvar x = [1, 2];")
        # Between "x" and "=" as before.
        self.assertEqual(self.caret(), (7, 5))
        self.assertTrue(self.editor.modify())

    def test_one_undo_step(self):
        self.set_text("if(a){b()}")
        view.format_view(self.editor, self.window)
        self.editor.undo()
        self.assertEqual(self.text(), "if(a){b()}")

    def test_unchanged_text_stays_untouched(self):
        self.set_text("var x = 1;", caret=4)
        self.assertTrue(view.format_view(self.editor, self.window))
        self.assertFalse(self.editor.modify())
        self.assertFalse(self.editor.canUndo())
        self.assertEqual(self.caret(), (0, 4))

    def test_caret_on_blank_line_keeps_line_number(self):
        self.set_text("var a=1;\n\nvar b=2;", caret=9)
        view.format_view(self.editor, self.window)
        self.assertEqual(self.text(), "var a = 1;\n\nvar b = 2;")
        self.assertEqual(self.caret(), (1, 0))

    def test_caret_found_by_part_of_the_line(self):
        self.set_text("if(a){foo(1,2);bar()}", caret=12)  # foo(1,|2)
        view.format_view(self.editor, self.window)
        self.assertEqual(self.text(), "if (a) {\n    foo(1, 2);\n    bar()\n}")
        # Right after the comma: the caret sticks to the character before it.
        self.assertEqual(self.caret(), (1, 10))

    def test_caret_not_found_goes_to_the_line_end(self):
        self.prefs.set(defaults.SCAN_MAX_LINES_PREF, 0)
        self.set_text("var a=1;\nvar b=2;\n", caret=13)
        view.format_view(self.editor, self.window)
        # Line 1 plus the line difference (-1: js-beautify drops the last EOL).
        self.assertEqual(self.text(), "var a = 1;\nvar b = 2;")
        self.assertEqual(self.caret(), (0, 10))

    def test_non_ascii_caret_column(self):
        self.set_text('f("\u00e4\u00f6",x);', caret=7)  # after the comma
        view.format_view(self.editor, self.window)
        self.assertEqual(self.text(), 'f("\u00e4\u00f6", x);')
        # Seven characters, nine bytes.
        self.assertEqual(self.caret(), (0, 7))

    def test_crlf_and_tabs(self):
        self.editor.setEOLMode(0)
        self.prefs.set("useTabs", True)
        self.prefs.set("tabWidth", 4)
        self.set_text("if(a){b()}\r\n")
        view.format_view(self.editor, self.window)
        self.assertEqual(self.text(), "if (a) {\r\n\tb()\r\n}")

    def test_first_visible_line_kept(self):
        lines = "".join(f"var v{i}={i};\n" for i in range(200))
        self.set_text(lines)
        self.editor.show()
        self.editor.gotoPos(self.editor.positionFromLine(100) + 4)
        self.editor.setFirstVisibleLine(90)
        view.format_view(self.editor, self.window)
        self.assertEqual(self.editor.firstVisibleLine(), 90)
        self.assertEqual(self.caret(), (100, 4))

    def test_no_formatter(self):
        self.editor.set_komodo_language("Perl")
        self.set_text("print 1;")
        self.assertFalse(view.format_view(self.editor, self.window))
        self.assertEqual(self.messages(), ["No formatter configured for language: Perl"])

    def test_formatter_error_notified(self):
        self.prefs.set(JS_ID, {"lang": "JavaScript", "name": "bad", "formatter_name": "generic"})
        self.set_text("x")
        self.assertFalse(view.format_view(self.editor, self.window))
        self.assertEqual(self.window.notifier.messages,
                         [("The formatter is not yet configured for 'JavaScript'.", "formatting", "error")])
        self.assertEqual(self.text(), "x")

    def test_formatter_crash_notified(self):
        class Broken(service.Formatter):
            def format(self, context):
                raise RuntimeError("boom")
        self.set_text("x")
        ctx = view.context_from_editor(self.editor, self.window)
        with self.assertLogs("qtedit.formatters.view", "ERROR"):
            self.assertFalse(view.format_with_context(self.editor, Broken(), ctx, self.window))
        self.assertEqual(self.messages(), ["Formatting failed: boom"])

    def test_rectangular_selection(self):
        self.set_text("a\nb\n")
        self.editor.setSelectionMode(view.SC_SEL_RECTANGLE)
        self.assertFalse(view.is_formatting_enabled(self.editor))
        self.assertFalse(view.check_formatting_enabled(self.window, self.editor))
        self.assertEqual(self.messages(), [view.RECTANGULAR_WARNING])
        self.assertEqual(view.menu_items(self.editor, self.window),
                         [{"label": view.RECTANGULAR_NOT_SUPPORTED, "enabled": False}])
        self.editor.setSelectionMode(view.SC_SEL_STREAM)
        self.assertTrue(view.is_formatting_enabled(self.editor))
        self.assertFalse(view.is_formatting_enabled(None))


class SelectionTestCase(EditorTestCase):
    def test_context_selection_rules(self):
        self.set_text("var a=1;\nvar b=2;\n")
        self.editor.setSel(0, 3)  # part of a line: the document
        self.assertEqual(view.context_from_editor(self.editor).type, service.FORMAT_TEXT)
        self.editor.setSel(0, 8)  # a whole line
        ctx = view.context_from_editor(self.editor)
        self.assertEqual((ctx.type, ctx.text), (service.FORMAT_SELECTION, "var a=1;"))
        self.editor.setSel(4, 12)  # spanning lines
        self.assertEqual(view.context_from_editor(self.editor).type, service.FORMAT_SELECTION)

    def test_indented_selection(self):
        self.set_text("function f() {\n    if(a){b()}\n    c();\n}\n")
        self.editor.setSel(15, 39)  # the two inner lines with their EOLs
        view.format_view(self.editor, self.window)
        self.assertEqual(self.text(), "function f() {\n    if (a) {\n        b()\n    }\n    c();\n}\n")
        # The selection covers the result, the caret where it was (at the end).
        self.assertEqual(self.editor.anchor(), 15)
        self.assertEqual(self.editor.currentPos(), 15 + len("    if (a) {\n        b()\n    }\n    c();\n"))

    def test_selection_started_in_the_indentation(self):
        formatter = UpperFormatter()
        self.set_text("x\n    a\n      b\ny")
        self.editor.setSel(8, 4)  # from "    |a" back...: caret first
        self.editor.setSel(4, 15)
        ctx = view.context_from_editor(self.editor)
        self.assertEqual(ctx.text, "  a\n      b")
        view.format_with_context(self.editor, formatter, ctx, self.window)
        # The formatter got the text without the indentation.
        self.assertEqual(formatter.seen, ["a\n  b"])
        self.assertEqual(self.text(), "x\n    A\n      B\ny")

    def test_last_eol_state_kept_without_indentation(self):
        self.set_text("var a=1;\nvar b=2;\nz")
        self.editor.setSel(0, 17)  # no EOL at the end of the selection
        view.format_view(self.editor, self.window)
        self.assertEqual(self.text(), "var a = 1;\nvar b = 2;\nz")

    def test_python_reindent_of_indented_selection(self):
        import sys
        self.editor.set_komodo_language("Python3")
        self.prefs.set("python3DefaultInterpreter", sys.executable)
        self.set_text("def f():\n    if x:\n      y = 1\n      z = 2\n")
        self.editor.setSel(9, self.editor.length())
        view.format_view(self.editor, self.window)
        self.assertEqual(self.text(), "def f():\n    if x:\n        y = 1\n        z = 2\n")

    def test_caret_before_anchor(self):
        self.set_text("a\nb\nc")
        self.editor.setSel(3, 0)
        view.format_with_context(self.editor, UpperFormatter(), view.context_from_editor(self.editor), self.window)
        self.assertEqual(self.text(), "A\nB\nc")
        self.assertEqual((self.editor.anchor(), self.editor.currentPos()), (3, 0))


class HTMLTestCase(EditorTestCase):
    language = "HTML"
    PAGE = "<html><head><style>\nbody{color:red;margin:0}\n</style></head><body><p>x</p></body></html>\n"

    def test_segments_and_blocks(self):
        self.set_text(self.PAGE)
        segments = view.language_segments(self.editor)
        self.assertEqual([s[2] for s in segments], ["HTML", "CSS", "HTML"])
        css_start, css_end = segments[1][:2]
        self.assertEqual(self.text()[css_start:css_end], "body{color:red;margin:0}\n")
        pos = self.PAGE.index("color")
        self.assertEqual(view.block_at(self.editor, pos), (css_start, css_end))
        self.assertEqual(view.transition_points(self.editor, pos, pos), [css_start, css_end])
        self.assertEqual(len(view.transition_points(self.editor, 0, pos)), 3)
        self.assertIsNone(view.language_segments(_plain_editor(self)))

    def test_format_sub_language_block(self):
        self.set_text(self.PAGE, caret=self.PAGE.index("color"))
        self.assertTrue(view.format_sub_language_block(self.editor, self.window))
        self.assertEqual(self.text(), "<html><head><style>\nbody {\n    color: red;\n    margin: 0\n}\n"
                                      "</style></head><body><p>x</p></body></html>\n")
        # The caret stays in the block.
        start, end = view.block_at(self.editor, self.editor.currentPos())
        self.assertLessEqual(start, self.editor.currentPos())
        self.assertLessEqual(self.editor.currentPos(), end)

    def test_block_outside_a_sub_language_formats_like_cmd_format(self):
        self.set_text(self.PAGE, caret=self.PAGE.index("<p>"))
        self.assertEqual(self.editor.sub_language(), "HTML")
        # The HTML formatter is tidy, which isn't installed in the tests'
        # PATH override: it is the document that gets formatted.
        self.prefs.set("userEnvironmentStartupOverride", "PATH=")
        self.assertFalse(view.format_sub_language_block(self.editor, self.window))
        self.assertIn("Could not locate the formatter executable: 'tidy'", self.messages()[0])

    def test_block_positions_after_the_block_move(self):
        self.set_text(self.PAGE)
        start, end = view.block_at(self.editor, self.PAGE.index("color"))
        tail = self.PAGE.index("<p>")
        self.editor.setSel(tail, tail)
        config = service.configuration_with_id(self.prefs, CSS_ID)
        view.format_view_using_config(self.editor, config, "sublang", start, end, self.window)
        self.assertEqual(self.text()[self.editor.currentPos():].split(">")[0], "<p")

    def test_menu_regions(self):
        self.set_text(self.PAGE, caret=self.PAGE.index("color"))
        items = view.menu_items(self.editor, self.window)
        labels = [i["label"] if i else None for i in items]
        self.assertEqual(labels, [
            "On File Save using Tidy Document", "On File Save using Tidy Fragment",
            "On File Save using Convert Document to XHTML", "On File Save using", None,
            "CSS block using CSS Beautify", "CSS block using", None,
            "Document using Tidy Document", "Document using Tidy Fragment",
            "Document using Convert Document to XHTML", "Document using"])
        self.assertEqual(items[0]["tooltip"], "Generic command-line formatter (HTML)")
        self.assertIs(items[0]["checked"], False)
        auto_other = items[3]["items"]
        self.assertEqual([i["label"] if i else None for i in auto_other[-3:]],
                         ["GoFmt", None, view.USE_FROM_PARENT])
        self.assertTrue(auto_other[-1]["checked"])
        block_item = items[5]
        self.assertIn("hovered", block_item)
        self.assertIn("shown", items[6])
        # The other configurations of the block's menu format the block.
        js = next(i for i in items[6]["items"] if i["label"] == "JS Beautify")
        js["command"]()
        self.assertEqual(self.text(), self.PAGE.replace(
            "body{color:red;margin:0}", "body {\n    color: red;margin: 0\n}"))

    def test_menu_with_selection(self):
        self.set_text(self.PAGE)
        start = self.PAGE.index("body{")
        self.editor.setSel(start, start + 4)
        labels = [i["label"] if i else None for i in view.menu_items(self.editor, self.window)]
        self.assertIn("Selection using CSS Beautify", labels)
        self.assertIn("CSS block using CSS Beautify", labels)
        # Over several languages: the document's language's configurations.
        self.editor.setSel(0, start + 4)
        labels = [i["label"] if i else None for i in view.menu_items(self.editor, self.window)]
        self.assertIn("Selection using Tidy Document", labels)
        self.assertNotIn("Selection using CSS Beautify", labels)
        self.assertNotIn("CSS block using CSS Beautify", labels)  # the selection starts in HTML

    def test_highlight_region(self):
        self.set_text(self.PAGE, caret=self.PAGE.index("color"))
        items = view.menu_items(self.editor, self.window)
        start, end = view.block_at(self.editor, self.editor.currentPos())

        def lit(pos):
            return bool(self.editor.indicatorValueAt(view.HIGHLIGHT_INDICATOR, pos))
        items[5]["hovered"]()
        self.assertTrue(lit(start) and lit(end - 1))
        self.assertFalse(lit(end))
        # Hovered again before the other's mouseout: stays lit.
        items[6]["shown"]()
        items[5]["unhovered"]()
        self.assertTrue(lit(start))
        items[6]["hidden"]()
        self.assertFalse(lit(start))


def _plain_editor(test):
    from qtedit.editor import CodeEditor
    editor = CodeEditor()
    editor.set_komodo_language("JavaScript")
    editor.setText("var a;")
    test.addCleanup(editor.deleteLater)
    return editor


class MenuTestCase(EditorTestCase):
    def test_document_menu_items(self):
        self.set_text("if(a){b()}")
        items = view.menu_items(self.editor, self.window)
        labels = [i["label"] if i else None for i in items]
        self.assertEqual(labels, ["On File Save using JS Beautify", "On File Save using", None,
                                  "Document using JS Beautify", "Document using"])
        items[3]["command"]()
        self.assertEqual(self.text(), "if (a) {\n    b()\n}")

    def test_document_item_with_a_selection_formats_the_document(self):
        self.set_text("if(a){b()}\nif(c){d()}\n")
        self.editor.setSel(0, 12)
        items = view.menu_items(self.editor, self.window)
        labels = [i["label"] if i else None for i in items]
        self.assertIn("Selection using JS Beautify", labels)
        next(i for i in items if i and i["label"] == "Document using JS Beautify")["command"]()
        self.assertEqual(self.text(), "if (a) {\n    b()\n}\nif (c) {\n    d()\n}")

    def test_selection_item(self):
        self.set_text("if(a){b()}\nif(c){d()}\n")
        self.editor.setSel(0, 4)  # part of a line: still the selection
        items = view.menu_items(self.editor, self.window)
        next(i for i in items if i and i["label"] == "Selection using JS Beautify")["command"]()
        self.assertEqual(self.text(), "if (a){b()}\nif(c){d()}\n")

    def test_other_configurations(self):
        self.set_text("a{b:c}")
        items = view.menu_items(self.editor, self.window)
        other = items[-1]["items"]
        css = next(i for i in other if i["label"] == "CSS Beautify")
        self.assertEqual(css["tooltip"], "CSS Beautify (CSS)")
        css["command"]()
        self.assertEqual(self.text(), "a {\n    b: c\n}")

    def test_unknown_formatter_left_out(self):
        self.prefs.set("{x}", {"lang": "JavaScript", "name": "X", "formatter_name": "none"})
        self.prefs.set(defaults.CONFIGURED_PREF, ["{x}", JS_ID])
        self.set_text("x")
        with self.assertLogs("qtedit.formatters.view", "WARNING"):
            items = view.menu_items(self.editor, self.window)
        self.assertNotIn("Document using X", [i["label"] if i else None for i in items])
        self.assertFalse(view.format_view_using_config(
            self.editor, service.configuration_with_id(self.prefs, "{x}"), window=self.window))
        self.assertEqual(self.messages(), ["No formatter exists with the name: 'none', from preference 'X'"])

    def test_fill_menu(self):
        self.set_text(HTMLTestCase.PAGE, caret=HTMLTestCase.PAGE.index("color"))
        self.editor.set_komodo_language("HTML")
        menu = QMenu()
        self.addCleanup(menu.deleteLater)
        view.fill_menu(menu, view.menu_items(self.editor, self.window))
        actions = menu.actions()
        texts = [a.text() for a in actions]
        self.assertEqual(texts[0], "On File Save using Tidy Document")
        self.assertTrue(actions[0].isCheckable())
        self.assertTrue(actions[3].menu() is not None)
        self.assertTrue(actions[4].isSeparator())
        block = actions[5]
        self.assertEqual(block.text(), "CSS block using CSS Beautify")
        self.assertFalse(block.isCheckable())
        # Hovering highlights, another item or closing clears.
        menu.hovered.emit(block)
        self.assertTrue(self.editor.indicatorValueAt(view.HIGHLIGHT_INDICATOR, self.PAGE_CSS()))
        menu.hovered.emit(actions[0])
        self.assertFalse(self.editor.indicatorValueAt(view.HIGHLIGHT_INDICATOR, self.PAGE_CSS()))
        menu.hovered.emit(block)
        menu.aboutToHide.emit()
        self.assertFalse(self.editor.indicatorValueAt(view.HIGHLIGHT_INDICATOR, self.PAGE_CSS()))
        # Filling again forgets the old items.
        menu.clear()
        view.fill_menu(menu, [{"label": "A & B", "command": lambda: None, "enabled": False}])
        self.assertEqual(menu.actions()[0].text(), "A && B")
        self.assertFalse(menu.actions()[0].isEnabled())

    def PAGE_CSS(self):
        return len(HTMLTestCase.PAGE[:HTMLTestCase.PAGE.index("color")].encode())

    def test_insert_menu(self):
        nodes = [{"id": "menu_code", "children": [{"id": "codeConvert_menu", "children": []},
                                                  {"id": "code_codeintel_menuseparator"}]}]
        result = view.insert_menu(nodes)
        self.assertEqual([c["id"] for c in result[0]["children"]],
                         ["codeConvert_menu", view.CODE_MENU_ID, "code_codeintel_menuseparator"])
        self.assertEqual(result[0]["children"][1]["label"], "Format")
        self.assertEqual(len(nodes[0]["children"]), 2)  # a copy


class FormatOnSaveTestCase(EditorTestCase):
    def test_choices_inherit_and_override(self):
        self.global_prefs.set("format-on-save-JavaScript", {JS_ID: True})
        self.assertEqual(view.on_save_choices(self.prefs, "JavaScript"), {JS_ID: True})
        self.set_text("x")
        items = view.menu_items(self.editor, self.window)
        self.assertTrue(items[0]["checked"])
        items[0]["command"]()  # unchecks: the file gets its own choices
        self.assertTrue(self.prefs.has_local("format-on-save-JavaScript"))
        self.assertEqual(self.prefs.get("format-on-save-JavaScript"), {JS_ID: False})
        self.assertEqual(self.global_prefs.get("format-on-save-JavaScript"), {JS_ID: True})
        other = view.menu_items(self.editor, self.window)[1]["items"]
        labels = [i["label"] if i else None for i in other]
        self.assertEqual(labels[-3:], [None, view.USE_FROM_PARENT, "Apply these settings to all JavaScript files"])
        self.assertFalse(other[-2]["checked"])
        other[-2]["command"]()  # use the global choice again
        self.assertFalse(self.prefs.has_local("format-on-save-JavaScript"))

    def test_apply_to_all(self):
        view.set_on_save(self.prefs, "JavaScript", CSS_ID, True)
        view.use_on_all(self.prefs, "JavaScript")
        self.assertFalse(self.prefs.has_local("format-on-save-JavaScript"))
        self.assertEqual(self.global_prefs.get("format-on-save-JavaScript"), {CSS_ID: True})
        view.use_on_all(self.prefs, "JavaScript")  # nothing of its own: nothing to do
        self.assertEqual(self.global_prefs.get("format-on-save-JavaScript"), {CSS_ID: True})

    def test_format_on_save(self):
        self.set_text("if(a){b()}")
        self.assertFalse(view.format_on_save(self.editor, self.window))
        self.assertEqual(self.text(), "if(a){b()}")
        view.set_on_save(self.prefs, "JavaScript", JS_ID, True)
        view.set_on_save(self.prefs, "JavaScript", CSS_ID, False)
        self.editor.setSel(0, 3)
        self.assertTrue(view.format_on_save(self.editor, self.window))
        self.assertEqual(self.text(), "if (a) {\n    b()\n}")
        # A configuration that is gone is skipped.
        view.set_on_save(self.prefs, "JavaScript", "{gone}", True)
        view.format_on_save(self.editor, self.window)
        self.assertEqual(self.messages(), [])
        self.assertFalse(view.format_on_save(None))

    def test_by_name_and_id(self):
        self.set_text("if(a){b()}")
        self.assertFalse(view.format_view_using_config_name(self.editor, "Nothing", self.window))
        self.assertTrue(view.format_view_using_config_name(self.editor, "JS Beautify", self.window))
        self.assertFalse(view.format_view_using_config_id(self.editor, "{gone}"))
        self.assertFalse(view.format_view_using_config_id(None, JS_ID))


class RegistrationTestCase(unittest.TestCase):
    def test_button(self):
        from qtedit import toolbar
        saved = list(toolbar.DYNAMIC)
        self.addCleanup(lambda: (toolbar.DYNAMIC.clear(), toolbar.DYNAMIC.extend(saved)))
        view.register_button()
        button = next(b for b in toolbar.DYNAMIC if b.id == view.BUTTON_ID)
        self.assertEqual((button.label, button.icon, button.group, button.group_ordinal, button.ordinal),
                         ("Format Current File/Selection", "paragraph-left3", "linters", 100, 200))
        self.assertIsNone(button.command)
        self.assertIs(button.menuitems, button.menuitems_initialize)

        class Window:
            def _editor(self):
                return None
        self.assertFalse(button.is_enabled(Window()))
        self.assertEqual(button.menuitems(Window()), [])

    def test_descriptions_and_panel(self):
        from qtedit import keybindings, prefs_panels
        view.ensure_registered()
        self.assertEqual(keybindings._addon_descriptions[view.COMMAND], "Editor: Format Code or Text")
        ids = [e.get("id") for e in prefs_panels.load_ui()["tree"]]
        self.assertEqual(ids[ids.index("findItem") + 1], "prefs_formatter_treeitem")
        self.assertIn("pref-formatters.xul", prefs_panels.PANEL_SCRIPTS)


if __name__ == "__main__":
    unittest.main()

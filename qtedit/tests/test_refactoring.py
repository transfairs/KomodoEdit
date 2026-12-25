import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from qtedit import refactoring  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402
from qtedit.refactoring import controller as rc  # noqa: E402
from qtedit.refactoring import langs, rename_member  # noqa: E402
from qtedit.scimoz import SciMoz  # noqa: E402

_app = QApplication.instance() or QApplication([])


def scope(name, line, lineend, members=(), kind="FUN"):
    return {"name": name, "type": kind, "line": line, "lineend": lineend, "isScope": True,
            "members": list(members), "pos": -1, "active": False, "api": None}


def editor_for(filename, text):
    ed = CodeEditor()
    ed.set_lexer_for_filename(filename, "")
    ed.setText(text)
    ed._rehighlight()
    return ed


class FakeWindow(QWidget):
    def __init__(self, ed=None):
        super().__init__()
        self.ed = ed
        self.notifier = mock.Mock()
        self.editors = [ed] if ed is not None else []
        self.diffs = []

    def _editor(self):
        return self.ed

    def _file_editors(self):
        return [e for e in self.editors if e is not None and e.filepath]

    def show_diff_window(self, diff, title="Diff"):
        self.diffs.append((diff, title))


def controller(ed, symbols=None, defns=None):
    window = FakeWindow(ed)
    c = rc.RefactoringController(window, ed.prefs)
    c.fetch_symbols = lambda _ed, callback: callback(symbols or [])
    c.definitions = defns or (lambda _ed, _pos, callback: callback([]))
    return c


class SearchTermTestCase(unittest.TestCase):
    """test_pyrefacBasic, with the look-behinds Komodo garbled fixed."""

    def check(self, language, cases):
        service = langs.service_for(language)
        for var_name, next_char, search, compare in cases:
            self.assertEqual(service.get_search_term_for_variable(var_name, next_char), (search, compare),
                             (language, var_name, next_char))

    def test_python(self):
        self.check("Python", [("foo", "", "\\bfoo\\b", "foo"), ("foo", "[", "\\bfoo\\b", "foo")])

    def test_perl(self):
        self.check("Perl", [
            ("$foo", "", "\\$foo\\b", "\\$foo"),
            ("$foo", "[", "(?:(?<=\\$)foo(?=\\[))|(?<=@)foo\\b", "foo"),
            ("$foo", "{", "(?:(?<=\\$)foo(?=\\{))|(?<=%)foo\\b", "foo"),
            ("*foo", "", "(?<=[\\$@%\\*])foo\\b", "foo"),
            ("&foo", "", "(?:\\b|(?<=\\&))foo\\b", "foo"),
        ])

    def test_ruby(self):
        self.check("Ruby", [
            ("foo", "", "\\bfoo\\b", "foo"),
            ("@foo", "", "(?:^|(?<=[^\\w]))@foo\\b", "@foo"),
            ("@@foo", "[", "(?:^|(?<=[^\\w]))@@foo\\b", "@@foo"),
            ("$foo", "", "(?:^|(?<=[^\\w]))\\$foo\\b", "\\$foo"),
        ])

    def test_php(self):
        for var in ("$foo", "foo"):
            self.check("PHP", [(var, "", "(?:^|\\$|(?<=\\W))foo\\b", "\\$?foo")])

    def test_javascript(self):
        self.check("JavaScript", [
            ("foo", "", "(?:^|(?<=[^\\w\\$]))foo(?=$|[^\\w\\$])", "foo"),
            ("$foo", "", "(?:^|(?<=[^\\w\\$]))\\$foo(?=$|[^\\w\\$])", "\\$foo"),
            ("foo$xyz", "", "(?:^|(?<=[^\\w\\$]))foo\\$xyz(?=$|[^\\w\\$])", "foo\\$xyz"),
        ])

    def test_tcl(self):
        self.check("Tcl", [("foo", "", "(?:\\$|\\b)foo\\b", "foo"), ("$foo", "", "(?:\\$|\\b)foo\\b", "foo")])

    def test_supported_languages(self):
        for language in ("Python", "Python3", "JavaScript", "Node.js", "PHP", "Perl", "Ruby"):
            self.assertTrue(langs.supported(language), language)
        for language in ("Tcl", "C++", "Java", "HTML", "Text"):
            self.assertFalse(langs.supported(language), language)
        self.assertFalse(langs.service_for("Text").supports_refactoring)


class AcceptHitTestCase(unittest.TestCase):
    """test_accept*Hits."""

    def check(self, language, cases):
        service = langs.service_for(language)
        for case in cases:
            expected, target, before, after = case[:4]
            in_defn = case[4] if len(case) > 4 else False
            self.assertEqual(service.accept_hit(target, before + after, len(before), "<no path>", -1, None,
                                                in_defn), expected, (language, case))

    def test_perl(self):
        self.check("Perl", [
            (True, "Foo", "my $a = Bar::", "Foo;"),
            (False, "Foo", "my $a = Bar::", "Food;"),
            (True, "foo", "my $a = $obj->{", "foo};"),
            (True, "foo", 'my $a = $obj->{"', 'foo"};'),
            (False, "foo", "my $a = $obj->{'", "food'};"),
            (True, "foo", "sub ", "foo};"),
            (True, "foo", "package ", "foo};"),
            (True, "Foo", "@ISA=", "Foo;"),
            (False, "Food", "@ISA = ", "Foo;"),
            (True, "Féooท", "my $a = Bar::", "Féooท;"),
            (False, "Féooท", "my $a = Bar::", "Féooทd;"),
        ])

    def test_javascript(self):
        self.check("JavaScript", [
            (True, "bar", "var a = foo.", "bar"),
            (False, "bar", "var a = foo + ", "bar"),
            (False, "bar", "var a = foo.", "bard"),
            (True, "bar", "", "bar: function ", True),
            (False, "bar", "", "barf: function ", True),
            (True, "$bar", "var a = foo.", "$bar"),
            (True, "§ЌϋЊЋ", "var a = foo.", "§ЌϋЊЋ"),
        ])

    def test_php(self):
        self.check("PHP", [
            (True, "bar", "$a = $this->", "bar"),
            (False, "bar", "$a = $this->", "bard"),
            (True, "bar", 'echo("this is bar: $', 'bar, ok?\n");'),
            (True, "bar", "function ", "bar", True),
            (False, "bar", "function ", "barf", True),
        ])

    def test_ruby(self):
        self.check("Ruby", [
            (True, "bar", "def ", "bar", True),
            (True, "@bar", "", "@bar = 33"),
            (False, "@bar", "", "@bard = 33"),
            (True, "bar", "f(Foo::", "bar"),
            (True, "bar", "f(@", "bar"),
            (True, "Bar", "class ", "Bar", True),
            (False, "Bar", "module ", "Bard", True),
        ])

    def test_python(self):
        self.check("Python", [
            (True, "bar", "foo.", "bar"),
            (False, "bar", "foo. ", "bard"),
            (True, "bar", "(", "bar=33"),
            (True, "bar", "(a, ", "bar=33"),
            (True, "bar", "        ", "bar = 33"),
            (False, "bar", "        ", "bard = 33"),
        ])

    def test_python_class_members_by_definition(self):
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
            f.write("class A:\n    count = 0\n    def bump(self):\n        pass\n")
        self.addCleanup(os.unlink, f.name)
        service = langs.service_for("Python")
        self.assertTrue(service.accept_hit("bump", "    def bump(self):", 8, f.name, 3, "function", True))
        self.assertTrue(service.accept_hit("count", "    count = 0", 4, f.name, 2, "variable", True))
        self.assertFalse(service.accept_hit("bump", "x = bump", 4, f.name, 3, "function", False))

    def test_tcl_has_none(self):
        with self.assertRaises(NotImplementedError):
            langs.service_for("Tcl").accept_hit("bar", "foo::bar", 5, "<path>", -1, None, False)


class PositionsTestCase(unittest.TestCase):
    """test_adjustPositions."""

    def test_adjust_positions(self):
        code = "\n".join(['def foo(a, b):', '    if a:  ', '        print "Selected partial line on left"',
                          '        print "This line selected correctly."     ', '    return a + b',
                          'print(foo(3, 4))'])
        ed = editor_for("x.py", code)
        self.addCleanup(ed.deleteLater)
        scimoz = SciMoz(ed)
        service = langs.service_for("Python")

        def pos(pt):
            return ed.positionFromLine(pt[0]) + pt[1]

        for pair in ([[0, 0]], [[0, 14], [1, 0]], [[1, 0]], [[1, 3], [1, 0]], [[1, 4], [1, 0]], [[1, 5], [1, 5]],
                     [[1, 9], [2, 0]], [[4, 16], [5, 0]], [[5, 16]]):
            self.assertEqual(service.adjust_start_position(scimoz, pos(pair[0])), pos(pair[-1]), pair)
        for pair in ([[3, 0], [2, 45]], [[3, 7], [2, 45]], [[3, 8], [2, 45]], [[3, 9]], [[3, 45], [3, 50]],
                     [[3, 50]]):
            self.assertEqual(service.adjust_end_position(scimoz, pos(pair[0])), pos(pair[-1]), pair)


class StructureTestCase(unittest.TestCase):
    def categorize(self, filename, text, start, end):
        ed = editor_for(filename, text)
        self.addCleanup(ed.deleteLater)
        service = langs.service_for(ed.language_name())
        scimoz = SciMoz(ed)
        start = service.adjust_start_position(scimoz, start)
        end = service.adjust_end_position(scimoz, end)
        return service.categorize_variables(scimoz, ed, start, end)

    def test_python_text_left_and_right(self):
        text = 'if 1:\n    print("Selected partial line on left")\n    print("This line")    \n'
        start = text.index("Sele")
        with self.assertRaisesRegex(refactoring.RefactoringError, "significant text to left of selection"):
            self.categorize("x.py", text, start, len(text) - 1)
        with self.assertRaisesRegex(refactoring.RefactoringError, "significant text to right of selection"):
            self.categorize("x.py", text, text.index("    print"), text.index("line\")"))

    def test_python_children(self):
        text = ("def foo(a, b):\n    if a:\n        print(1)\n        print(2)\n    return a + b\n"
                "print(foo(3, 4))\n")
        with self.assertRaisesRegex(refactoring.RefactoringError, "Block starts with a child"):
            self.categorize("x.py", text, text.index("        print(1)"), text.index("print(foo"))
        with self.assertRaisesRegex(refactoring.RefactoringError, "does not contain all children of line 2"):
            self.categorize("x.py", text, text.index("    if a"), text.index("        print(2)"))
        words = self.categorize("x.py", text, text.index("    if a"), text.index("    return"))
        self.assertEqual(words, {"a"})

    def test_python_split_blocks_and_break(self):
        text = "try:\n    x = 1\nexcept Exception:\n    x = 2\n"
        with self.assertRaisesRegex(refactoring.RefactoringError, "try/except/finally block cut off at bottom"):
            self.categorize("x.py", text, 0, text.index("except"))
        with self.assertRaisesRegex(refactoring.RefactoringError, "multi-part block cut off at top"):
            self.categorize("x.py", text, text.index("except"), len(text))
        text = "while x:\n    if y:\n        break\n    z = 1\n"
        with self.assertRaisesRegex(refactoring.RefactoringError, "Found a break not contained in a while"):
            self.categorize("x.py", text, text.index("    if"), text.index("    z"))

    def test_javascript_braces(self):
        text = "function f(a) {\n    if (a) {\n        a = 1;\n    }\n    return a;\n}\n"
        with self.assertRaisesRegex(refactoring.RefactoringError, "block ends in middle of brace block"):
            self.categorize("x.js", text, text.index("    if"), text.index("        a = 1"))
        with self.assertRaisesRegex(refactoring.RefactoringError, "return in selection not contained"):
            self.categorize("x.js", text, text.index("    if"), text.index("}\n", text.index("return")))

    def test_php_structure(self):
        text = "<?php\nfunction f($a) {\n    while ($a) {\n        $a--;\n        break;\n    }\n    return $a;\n}\n"
        words = self.categorize("x.php", text, text.index("    while"), text.index("    return"))
        self.assertEqual(words, {"$a"})
        with self.assertRaisesRegex(refactoring.RefactoringError, "Can't extract return statements"):
            self.categorize("x.php", text, text.index("    while"), text.index("}\n", text.index("return")))
        with self.assertRaisesRegex(refactoring.RefactoringError, "Can't extract break statements outside a loop"):
            self.categorize("x.php", text, text.index("        break"), text.index("    }"))


class CategorizeTestCase(unittest.TestCase):
    def test_categorize(self):
        infos = [
            refactoring.VariableInfo("a", (5 << 8) | refactoring.DEFINED_BEFORE_SELECTION
                                     | refactoring.USED_IN_SELECTION),
            refactoring.VariableInfo("b", (7 << 8) | refactoring.DEFINED_IN_SELECTION
                                     | refactoring.USED_AFTER_SELECTION),
            refactoring.VariableInfo("c", (9 << 8) | refactoring.USED_IN_SELECTION),
            refactoring.VariableInfo("d", (11 << 8) | refactoring.USED_AS_PARAMETER_NAME),
        ]
        in_vars, out_vars, first_use, possible = rc.categorize(infos)
        self.assertEqual(in_vars, ["a"])
        self.assertEqual(out_vars, ["b"])
        self.assertEqual(first_use, ["b"])
        self.assertEqual(possible, {"c": 9})

    def test_encode_bytes(self):
        data = "naïve = 1".encode("utf-8")
        text = refactoring.encode_bytes(data)
        self.assertEqual(len(text), len(data))
        import re
        word = re.match(r"\w+", text).group(0)
        self.assertEqual(refactoring.decode_word(word), "naïve")


PY_METHOD = '''class A:
    def run(self, a, b):
        total = a + b
        for i in range(3):
            total += i
        print(total)
        return total
'''


class ExtractMethodTestCase(unittest.TestCase):
    def run_extract(self, filename, text, start, end, symbols, name="extracted", defns=None):
        ed = editor_for(filename, text)
        self.addCleanup(ed.deleteLater)
        c = controller(ed, symbols, defns)
        ed.setSel(start, end)
        result = []
        c.extract_method(name=name, done=result.append)
        self.assertEqual(len(result), 1)
        return ed, c, result[0]

    def test_python_method(self):
        start = PY_METHOD.index("        for")
        end = PY_METHOD.index("        print")
        symbols = [scope("A", 1, 7, [scope("run", 2, 7, kind="MTH")], kind="CLS")]
        ed, c, points = self.run_extract("x.py", PY_METHOD, start, end, symbols, "add_up")
        self.assertEqual(ed.getText(), '''class A:
    def add_up(self, total):
        for i in range(3):
            total += i
        return total

    def run(self, a, b):
        total = a + b
        total = self.add_up(total)
        print(total)
        return total
''')
        self.assertEqual(points[0], ed.positionFromLine(1))
        self.assertEqual((ed.selectionStart(), ed.selectionEnd()), (points[0], points[1]))
        c._generation += 1

    def test_python_top_level(self):
        text = "x = 1\ny = x + 2\nz = y * 3\nprint(z)\n"
        ed, _c, points = self.run_extract("x.py", text, text.index("y ="), text.index("print"), [], "calc")
        self.assertEqual(ed.getText(), "x = 1\ndef calc(x):\n    y = x + 2\n    z = y * 3\n    return z\n\n"
                                       "z = calc(x)\nprint(z)\n")
        self.assertTrue(points)

    def test_python_decorated_method(self):
        text = "class A:\n    @property\n    def v(self):\n        n = 1\n        m = n + 1\n        return m\n"
        symbols = [scope("A", 1, 6, [scope("v", 3, 6, kind="MTH")], kind="CLS")]
        ed, _c, _points = self.run_extract("x.py", text, text.index("        m ="), text.index("        return"),
                                           symbols, "inc")
        self.assertEqual(ed.getText(), "class A:\n    def inc(self, n):\n        m = n + 1\n        return m\n\n"
                                       "    @property\n    def v(self):\n        n = 1\n        m = self.inc(n)\n"
                                       "        return m\n")

    def test_name_resolved_by_codeintel(self):
        text = "def f():\n    with open('x') as fh:\n        data = fh.read()\n        print(data)\n"
        symbols = [scope("f", 1, 4)]
        lookups = []

        def defns(_ed, pos, callback):
            lookups.append(ed_text[pos - 2:pos])
            callback([{"name": "fh", "line": 2, "path": None}] if ed_text[pos - 2:pos] == "fh" else [])

        ed_text = text
        ed, _c, _points = self.run_extract("x.py", text, text.index("        data"), len(text), symbols, "show",
                                           defns)
        self.assertIn("def show(fh):", ed.getText())
        self.assertIn("show(fh)\n", ed.getText())
        self.assertIn("fh", lookups)

    def test_errors_are_reported(self):
        text = "def f():\n    return 1\n"
        ed, c, points = self.run_extract("x.py", text, text.index("    return"), len(text), [scope("f", 1, 2)])
        self.assertIsNone(points)
        c.window.notifier.send.assert_called_with(
            "Refactoring: ExtractMethod: Found a return not contained in a def", "refactoring")
        self.assertEqual(ed.getText(), text)

    def test_disabled_without_selection_or_support(self):
        ed = editor_for("x.py", "x = 1\n")
        self.addCleanup(ed.deleteLater)
        c = controller(ed)
        self.assertIsNone(c.extract_method_parts())
        ed.setSel(0, 5)
        self.assertIsNotNone(c.extract_method_parts())
        tcl = editor_for("x.tcl", "set x 1\n")
        self.addCleanup(tcl.deleteLater)
        c = controller(tcl)
        tcl.setSel(0, 5)
        self.assertIsNone(c.extract_method_parts())
        c.extract_method()
        c.window.notifier.interact.assert_called_with("Language Tcl doesn't support refactoring", "refactoring")

    def test_javascript(self):
        text = ("function outer(a) {\n    var sum = 0;\n    for (var i = 0; i < a; i++) {\n        sum += i;\n"
                "    }\n    return sum;\n}\n")
        start = text.index("    for")
        end = text.index("    return")
        ed, _c, _points = self.run_extract("x.js", text, start, end, [scope("outer", 1, 7)])
        self.assertEqual(ed.getText(), "function extracted(a, sum) {\n    for (var i = 0; i < a; i++) {\n"
                                       "        sum += i;\n    }\n    return sum;\n}\n\n"
                                       "function outer(a) {\n    var sum = 0;\n    sum = extracted(a, sum);\n"
                                       "    return sum;\n}\n")

    def test_php(self):
        text = ("<?php\nfunction outer($a) {\n    $sum = 0;\n    for ($i = 0; $i < $a; $i++) {\n"
                "        $sum += $i;\n    }\n    return $sum;\n}\n")
        start = text.index("    for")
        end = text.index("    return")
        ed, _c, _points = self.run_extract("x.php", text, start, end, [scope("outer", 2, 8)])
        self.assertIn("function extracted($a, $sum) {\n", ed.getText())
        self.assertIn("        $sum += $i;\n", ed.getText())
        self.assertIn("    return $sum;\n}\n\nfunction outer($a) {", ed.getText())
        self.assertIn("    $sum = extracted($a, $sum);\n    return $sum;\n}\n", ed.getText())

    def test_perl(self):
        text = "sub outer {\n    my $n = shift;\n    my $sum = 0;\n    $sum += $n;\n    print $sum;\n}\n"
        start = text.index("    $sum +=")
        end = text.index("    print")
        ed, _c, _points = self.run_extract("x.pl", text, start, end, [scope("outer", 1, 6)])
        self.assertIn("sub extracted {\n    my $n = $_[0];\n    my $sum = $_[1];\n    $sum += $n;\n", ed.getText())
        self.assertIn("    $sum = extracted($n, $sum);\n    print $sum;\n", ed.getText())

    def test_ruby(self):
        text = "def outer(n)\n  sum = 0\n  sum += n\n  puts sum\nend\n"
        start = text.index("  sum +=")
        end = text.index("  puts")
        ed, _c, _points = self.run_extract("x.rb", text, start, end, [scope("outer", 1, 5)])
        self.assertIn("def extracted(n, sum)\n", ed.getText())
        self.assertIn("  sum = extracted(n, sum)\n  puts sum\nend\n", ed.getText())


class RenameVariableTestCase(unittest.TestCase):
    def rename(self, ed, pos, symbols=None, defns=None):
        c = controller(ed, symbols, defns)
        ed.gotoPos(pos)
        result = []
        c.rename_variable(done=result.append)
        return c, result[0] if result else None

    def test_without_a_definition_the_caret_scope(self):
        text = "def f(total):\n    total = total + 1\n    return total\n\ndef g(total):\n    return total\n"
        ed = editor_for("x.py", text)
        self.addCleanup(ed.deleteLater)
        c, ranges = self.rename(ed, text.index("total = "), [scope("f", 1, 3), scope("g", 5, 6)])
        starts = [r[0] for r in ranges]
        self.assertEqual(len(ranges), 4)
        self.assertTrue(all(s < text.index("def g") for s in starts))
        self.assertEqual(ed.selections(), 4)
        self.assertEqual([(ed.selectionNStart(i), ed.selectionNEnd(i)) for i in range(4)], ranges)
        c.window.notifier.send.assert_called_with("Refactoring: Changing 4 hits from line 1 - 3", "refactoring")

    def test_definitions_decide(self):
        text = "x = 1\ndef f():\n    x = 2\n    return x\nprint(x)\n"
        ed = editor_for("x.py", text)
        self.addCleanup(ed.deleteLater)

        def defns(_ed, pos, callback):
            line = ed.lineFromPosition(pos) + 1
            callback([{"name": "x", "line": 3 if line in (3, 4) else 1, "path": None}])

        _c, ranges = self.rename(ed, 0, [scope("f", 2, 4)], defns)
        self.assertEqual([r[0] for r in ranges], [0, text.index("print(x)") + 6])

    def test_attributes_and_comments(self):
        text = "def f(name):\n    # name here\n    obj.name = name\n    return 'name'\n"
        ed = editor_for("x.py", text)
        self.addCleanup(ed.deleteLater)
        _c, ranges = self.rename(ed, text.index("name"), [scope("f", 1, 4)])
        found = [text[s:e] for s, e in ranges]
        self.assertEqual(len(ranges), 3)  # the parameter, the comment, the assigned value
        self.assertEqual(set(found), {"name"})
        self.assertNotIn(text.index(".name") + 1, [s for s, _e in ranges])
        ed.prefs.set(refactoring.PREF_IN_COMMENTS, False)
        ed.prefs.set(refactoring.PREF_IN_STRINGS, True)
        _c, ranges = self.rename(ed, text.index("name"), [scope("f", 1, 4)])
        self.assertEqual(len(ranges), 3)
        self.assertIn(text.index("'name'") + 1, [s for s, _e in ranges])

    def test_not_a_variable(self):
        ed = editor_for("x.py", "import os\n")
        self.addCleanup(ed.deleteLater)
        c, ranges = self.rename(ed, 1)
        self.assertIsNone(ranges)
        c.window.notifier.interact.assert_called_with("Refactoring: 'import' is not a valid variable name",
                                                      "refactoring")


class RenameClassMemberTestCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.dir)
        self.a = os.path.join(self.dir, "a.py")
        self.b = os.path.join(self.dir, "sub", "b.py")
        os.makedirs(os.path.dirname(self.b))
        with open(self.a, "w") as f:
            f.write("class A:\n    def bump(self):\n        self.bump2()\n        return self.bump()\n")
        with open(self.b, "w") as f:
            f.write("from a import A\nA().bump()\nbump = 3\n")
        with open(os.path.join(self.dir, "notes.txt"), "w") as f:
            f.write("bump\n")

    def test_search_and_accept(self):
        service = langs.service_for("Python")
        defn = {"path": self.a, "line": 2, "scopestart": 1, "scopeend": 4, "ilk": "function"}
        results = rename_member.search([self.dir], "bump", ["*.py"], [], service, defn)
        self.assertEqual(sorted(results), [self.a, self.b])
        self.assertEqual([(h.line_no, h.accepted) for h in results[self.a]], [(2, True), (4, True)])
        self.assertEqual([(h.line_no, h.accepted) for h in results[self.b]], [(2, True), (3, True)])

    def test_language_patterns_and_starting_dir(self):
        self.assertIn("*.py", rename_member.language_patterns("Python3"))
        self.assertNotIn("*.ksf", rename_member.language_patterns("Python"))
        self.assertEqual(rename_member.starting_dir("/p/x", "/p/x/y"), "/p/x")
        self.assertEqual(rename_member.starting_dir("/p/x/y", "/p/x"), "/p/x")
        self.assertEqual(rename_member.starting_dir("/p/x", "/p/y"), "/p")
        self.assertEqual(rename_member.starting_dir("", "", "/home"), "/home")

    def test_line_manager(self):
        line = "a.bump + b.bump"
        hits = [rename_member.Hit(1, line, 2, 4, True), rename_member.Hit(1, line, 11, 4, True)]
        manager = rename_member.LineManager("a.bump + b.bump", "kick", hits)
        self.assertEqual(manager.get_text(), "a.bump + b.bump")
        manager.set_change(1, True)
        self.assertEqual(manager.get_text(), "a.bump + b.kick")
        manager.set_change(0, True)
        self.assertEqual(manager.get_text(), "a.kick + b.kick")

    def confirm(self, force=False):
        ed = editor_for("a.py", "")
        self.addCleanup(ed.deleteLater)
        window = FakeWindow(ed)
        c = rc.RefactoringController(window, ed.prefs)
        defn = {"path": self.a, "line": 2, "scopestart": 1, "scopeend": 4, "ilk": "function"}
        dialog = rename_member.ConfirmChangesDialog(c, "bump", "kick", [self.dir], ["*.py"], [], defn,
                                                    langs.service_for("Python"), force=force, parent=window)
        dialog.wait(10)
        QCoreApplication.processEvents()
        self.addCleanup(dialog.deleteLater)
        return window, dialog

    def test_confirm_and_apply(self):
        window, dialog = self.confirm()
        self.assertEqual(dialog.tree.topLevelItemCount(), 2)
        file_b = [dialog.tree.topLevelItem(i) for i in range(2)
                  if dialog.tree.topLevelItem(i).text(1) == self.b][0]
        self.assertEqual(file_b.child(0).text(1), "A().kick()")
        file_b.child(1).setCheckState(0, Qt.CheckState.Unchecked)  # bump = 3 stays
        self.assertEqual(file_b.checkState(0), Qt.CheckState.PartiallyChecked)
        dialog.show_marked_changes()
        self.assertEqual(window.diffs[-1][1], "Marked Changes")
        self.assertIn("+A().kick()", window.diffs[-1][0])
        dialog.make_changes()
        with open(self.b) as f:
            self.assertEqual(f.read(), "from a import A\nA().kick()\nbump = 3\n")
        with open(self.a) as f:
            self.assertEqual(f.read(), "class A:\n    def kick(self):\n        self.bump2()\n"
                                       "        return self.kick()\n")
        window.notifier.send.assert_called_with("Updated 2 files", "editor")

    def test_force(self):
        _window, dialog = self.confirm(force=True)
        self.assertEqual(sorted(dialog.updated), [self.a, self.b])
        with open(self.b) as f:
            self.assertEqual(f.read(), "from a import A\nA().kick()\nkick = 3\n")

    def test_open_file_changes_in_its_editor(self):
        ed = editor_for("a.py", open(self.a).read())
        ed.filepath = self.a
        self.addCleanup(ed.deleteLater)
        window = FakeWindow(ed)
        c = rc.RefactoringController(window, ed.prefs)
        defn = {"path": self.a, "line": 2, "scopestart": 1, "scopeend": 4, "ilk": "function"}
        dialog = rename_member.ConfirmChangesDialog(c, "bump", "kick", [self.dir], ["a.py"], [], defn,
                                                    langs.service_for("Python"), force=True, parent=window)
        dialog.wait(10)
        QCoreApplication.processEvents()
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(ed.getText(), "class A:\n    def kick(self):\n        self.bump2()\n"
                                       "        return self.kick()\n")
        ed.undo()
        self.assertEqual(ed.getText(), open(self.a).read())

    def test_rename_dialog(self):
        ed = editor_for("a.py", open(self.a).read())
        ed.filepath = self.a
        self.addCleanup(ed.deleteLater)
        ed.setSavePoint()
        ed.prefs.set(rename_member.REPLACEMENT_MRU, [])
        ed.prefs.set(rename_member.FOLDERS_MRU, [])
        ed.gotoPos(ed.getText().index("bump"))
        c = controller(ed, defns=lambda _ed, _pos, callback: callback(
            [{"name": "bump", "path": self.a, "line": 2, "ilk": "function", "lang": "Python",
              "scopestart": 1, "scopeend": 4}]))
        self.assertIsNotNone(c.rename_member_parts())
        c.rename_class_member()
        self.assertEqual(len(c.rename_dialogs), 1)
        dialog = c.rename_dialogs[0]
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.windowTitle(), "Rename Class Member: bump")
        self.assertEqual(dialog.dirs.currentText(), self.dir)
        self.assertFalse(dialog.replace_all_button.isEnabled())
        dialog.repl.setCurrentText("kick")
        self.assertTrue(dialog.replace_all_button.isEnabled())
        confirm = dialog.replace_all(False)
        self.addCleanup(confirm.deleteLater)
        confirm.wait(10)
        QCoreApplication.processEvents()
        self.assertEqual(ed.prefs.get(rename_member.REPLACEMENT_MRU), ["kick"])
        self.assertEqual(confirm.tree.topLevelItemCount(), 2)
        confirm.reject()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


class MenuTestCase(unittest.TestCase):
    def test_menu_nodes(self):
        nodes = refactoring.insert_menu([{"id": "menu_code", "children": [
            {"id": "x"}, {"id": refactoring.MENU_ANCHOR}]}])
        children = nodes[0]["children"]
        self.assertEqual([c["id"] for c in children], ["x", refactoring.MENU_ID, refactoring.MENU_ANCHOR])
        self.assertEqual([i["command"] for i in children[1]["children"]],
                         ["cmd_refactoring_renameClassMember", "cmd_refactoring_renameVariable",
                          "cmd_refactoring_extractMethod"])
        self.assertEqual(children[1]["children"][2]["label"], "Extract Method...")
        self.assertEqual(refactoring.context_menu_node()["id"], refactoring.CONTEXT_MENU_ID)


class MainWindowTestCase(unittest.TestCase):
    def test_wired(self):
        from qtedit.main_window import MainWindow
        from PySide6.QtWidgets import QMenu
        window = MainWindow()
        self.addCleanup(lambda: (window.close_without_asking() if hasattr(window, "close_without_asking")
                                 else window.close()))
        menu = window.menuBar().findChild(QMenu, refactoring.MENU_ID)
        self.assertIsNotNone(menu)
        labels = [a.text().replace("&", "").split("\t")[0] for a in menu.actions()]
        self.assertEqual(labels[:3], ["Rename Class Member", "Rename Variable", "Extract Method..."])
        commands = window._komodo_commands()
        for command in refactoring.COMMANDS:
            self.assertIn(command, commands)
        self.assertIs(window.refactoring(), window.refactoring())

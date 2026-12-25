"""js_linters.py and the Go, ActionScript and Perl::Critic linters of
linters.py: the tools' output parsed as Komodo did, the tools mocked
(none of them is needed to run these tests)."""
import json
import os
import sys
import shutil
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qtedit import eol, js_linters, lint, linters  # noqa: E402
from qtedit.lint import SEV_ERROR, SEV_INFO, SEV_WARNING  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402


def request(text, language, path=None, cwd=None, **prefs):
    p = PrefSet()
    p.set("lintEOLs", False)
    for name, value in prefs.items():
        p.set(name, value)
    return lint.LintRequest(1, text, language, path, cwd, p, eol.EOL_LF, False)


def found(results):
    return [(r.line_start, r.column_start, r.line_end, r.column_end, r.severity, r.description)
            for r in results]


class FakeRun:
    """linters._run: records argv, cwd and stdin; answers (code, out, err)."""

    def __init__(self, code=0, out="", err="", reply=None):
        self.calls = []
        self.answer = (code, out, err)
        self.reply = reply

    def __call__(self, argv, cwd=None, env=None, stdin=None):
        self.calls.append({"argv": argv, "cwd": cwd, "stdin": stdin})
        if self.reply:
            return self.reply(argv)
        return self.answer


class RegistrationTestCase(unittest.TestCase):
    def test_languages(self):
        for language in ("CoffeeScript", "TypeScript", "JSX", "Komodo Snippet", "Go", "ActionScript"):
            self.assertIsNotNone(linters.linter_for(language), language)


class CoffeeScriptTestCase(unittest.TestCase):
    def test_compile_error(self):
        err = "/tmp/#x.coffee:2:5: error: unexpected indentation\n  foo\n    ^\n"
        run = FakeRun(1, "", err)
        with mock.patch.object(linters, "_which", return_value="/usr/bin/coffee"), \
                mock.patch.object(linters, "_run", run):
            results = linters.linter_for("CoffeeScript")(
                request("a = 1\n    foo\n", "CoffeeScript", lint_coffee_script=True))
        self.assertEqual(found(results),
                         [(2, 5, 2, 8, SEV_ERROR, "error: unexpected indentation (on column 5)")])
        self.assertEqual(run.calls[0]["argv"][:3], ["/usr/bin/coffee", "-c", "-p"])

    def test_off_or_missing(self):
        with mock.patch.object(linters, "_which", return_value=None):
            self.assertEqual(js_linters.lint_coffeescript(
                request("x\n", "CoffeeScript", lint_coffee_script=True)), [])
        self.assertEqual(js_linters.lint_coffeescript(
            request("x\n", "CoffeeScript", lint_coffee_script=False)), [])


class TypeScriptTestCase(unittest.TestCase):
    def test_tslint_report(self):
        out = "ERROR: /tmp/#x.ts[1, 7]: Missing semicolon\n/tmp/#x.ts[2, 1]: no-var-keyword\n"
        run = FakeRun(2, out, "")
        with mock.patch.object(linters, "_which", return_value="/bin/tslint"), \
                mock.patch.object(linters, "_run", run):
            results = js_linters.lint_typescript(request(
                "let a = 1\nvar b\n", "TypeScript", lint_typescript=True,
                tslintConfigFile="/w/tslint.json"))
        self.assertEqual([(r.line_start, r.column_start, r.description) for r in results],
                         [(1, 7, "Missing semicolon (on column 7)"), (2, 1, "no-var-keyword (on column 1)")])
        self.assertEqual(run.calls[0]["argv"][:3], ["/bin/tslint", "-c", "/w/tslint.json"])


class JSXTestCase(unittest.TestCase):
    def test_off_by_default(self):
        with mock.patch.object(linters, "_run") as run:
            self.assertEqual(js_linters.lint_jsxhint(request("<a/>\n", "JSX")), [])
        run.assert_not_called()

    def test_report(self):
        run = FakeRun(1, "/tmp/#x.jsx:1:3: Missing semicolon.\n", "")
        with mock.patch.object(linters, "_which", return_value="/bin/jsxhint"), \
                mock.patch.object(linters, "_run", run):
            results = js_linters.lint_jsxhint(request("x()\n", "JSX", lint_jsx=True))
        self.assertEqual([r.description for r in results], ["Missing semicolon. (on column 3)"])
        self.assertEqual(run.calls[0]["argv"][1], "--reporter=unix")


class ESLintTestCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def touch(self, *parts):
        path = os.path.join(self.dir, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").close()
        return path

    REPORT = json.dumps([{"messages": [
        {"ruleId": "no-unused-vars", "severity": 2, "message": "'a' is defined but never used.",
         "line": 1, "column": 5, "endLine": 1, "endColumn": 6},
        {"ruleId": None, "severity": 1, "message": "Parsing warning", "line": 2, "column": 3},
        {"ruleId": "x", "severity": 0, "message": "note", "line": 3, "column": 1},
    ]}])

    def test_results(self):
        self.assertEqual(found(js_linters.eslint_results(self.REPORT)), [
            (1, 5, 1, 6, SEV_ERROR, "no-unused-vars: 'a' is defined but never used."),
            (2, 2, 2, 3, SEV_WARNING, "Parsing warning"),
            (3, 1, 3, 2, SEV_INFO, "x: note"),
        ])
        self.assertIsNone(js_linters.eslint_results("Oops"))

    def test_project_eslint_and_config(self):
        # npm's wrapper on Windows is eslint.cmd
        eslint = self.touch("node_modules", ".bin", "eslint.cmd" if sys.platform.startswith("win") else "eslint")
        config = self.touch(".eslintrc.json")
        run = FakeRun(1, self.REPORT, "")
        r = request("var a;\n", "JavaScript", path="/elsewhere/a.js", cwd="/elsewhere",
                    lint_eslint_enabled=True)
        r.project_dir = self.dir
        with mock.patch.object(linters, "_run", run):
            results = js_linters.lint_eslint(r)
        self.assertEqual(len(results), 3)
        call = run.calls[0]
        self.assertEqual(call["argv"], [eslint, "--no-color", "--format", "json", "--config", config,
                                        "--stdin", "--stdin-filename", "/elsewhere/a.js"])
        self.assertEqual(call["cwd"], self.dir)
        self.assertEqual(call["stdin"], "var a;\n")

    def test_flat_config_and_binary_pref(self):
        config = self.touch("eslint.config.mjs")
        binary = self.touch("bin", "my-eslint")
        prefs = PrefSet()
        prefs.set("eslint_binary", binary)
        self.assertEqual(js_linters.eslint_executable(prefs, self.dir), binary)
        self.assertEqual(js_linters.eslint_config(prefs, self.dir), config)

    def test_nothing_without_config_or_pref(self):
        self.touch("node_modules", ".bin", "eslint")
        with mock.patch.object(linters, "_run") as run:
            self.assertEqual(js_linters.lint_eslint(
                request("x\n", "JavaScript", cwd=self.dir, lint_eslint_enabled=True)), [])
            self.touch(".eslintrc.js")
            self.assertEqual(js_linters.lint_eslint(request("x\n", "JavaScript", cwd=self.dir)), [])
        run.assert_not_called()

    def test_javascript_runs_both(self):
        r = request("x\n", "JavaScript")
        with mock.patch.object(linters, "lint_javascript", return_value=[]), \
                mock.patch.object(js_linters, "lint_eslint", return_value=[]) as es:
            # _all_of looks lint_javascript up at definition time; the ESLint
            # part through the module.
            linters.linter_for("JavaScript")(r)
        es.assert_called_once_with(r)


class SnippetTestCase(unittest.TestCase):
    def test_javascript(self):
        js, problems = js_linters.snippet_javascript("Hi <%= name %>!\n<% if (x) { %>yes<% } %>\n")
        self.assertEqual(problems, [])
        self.assertEqual(js.splitlines()[0],
                         "var __ViewO = []; __ViewO.push('Hi ');   __ViewO.push( name );  __ViewO.push('!\\n');")
        self.assertIn(" if (x) { ", js.splitlines()[1])
        self.assertIn("__ViewO.push('yes');", js.splitlines()[1])

    def test_plain_text_no_javascript(self):
        self.assertEqual(js_linters.snippet_javascript("it's [[%tabstop:x]]\n"), ("", []))

    def test_comment_and_escapes(self):
        js, problems = js_linters.snippet_javascript("<%# note %>a<%% b\n")
        self.assertEqual(js, "")  # only a comment: nothing to check
        self.assertEqual(problems, [])

    def test_missing_close(self):
        _js, problems = js_linters.snippet_javascript("a\n<% if (x) {\n\n")
        self.assertEqual(problems, [(4, "Missing closing '%>'")])
        with mock.patch.object(linters, "lint_javascript", return_value=[]):
            results = js_linters.lint_snippet(request("a\n<% if (x) {\nb\n", "Komodo Snippet"))
        self.assertEqual([(r.line_start, r.description) for r in results], [(3, "Missing closing '%>'")])

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_javascript_error(self):
        text = "a\n<% var = 1; %>\n"
        results = list(js_linters.lint_snippet(request(text, "Komodo Snippet", lintWithJSHint=True)))
        self.assertEqual([r.line_start for r in results], [2])
        self.assertIn("SyntaxError", results[0].description)


class GoTestCase(unittest.TestCase):
    def test_results(self):
        err = ("/tmp/#a.go:3:9: expected ';', found 'IDENT' foo\n"
               "/tmp/#a.go:5:1: expected declaration, found '}'\n"
               "/other.go:1:1: elsewhere\n")
        self.assertEqual(found(linters.gofmt_results(err, "/tmp/#a.go")), [
            (3, 9, 3, 12, SEV_ERROR, "expected ';', found 'IDENT' foo"),
            (5, 1, 5, 2, SEV_ERROR, "expected declaration, found '}'"),
        ])

    def test_gofmt_next_to_go(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        go = os.path.join(tmp, "go")
        prefs = PrefSet()
        prefs.set("golangDefaultLocation", go)
        self.assertIsNone(linters.gofmt_executable(prefs))
        open(go + "fmt", "w").close()
        self.assertEqual(linters.gofmt_executable(prefs), go + "fmt")
        run = FakeRun(2, "", "")
        with mock.patch.object(linters, "_run", run):
            self.assertEqual(linters.lint_go(request("package main\n", "Go", golangDefaultLocation=go)), [])
        self.assertEqual(run.calls[0]["argv"][:2], [go + "fmt", "-e"])


class ActionScriptTestCase(unittest.TestCase):
    def test_no_interpreter(self):
        results = linters.lint_actionscript(request("class A {}\n", "ActionScript"))
        self.assertEqual(found(results),
                         [(1, 1, 1, 11, SEV_WARNING, "Can't find an ActionScript interpreter")])

    def test_mtasc_in_the_file_directory(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        seen = {}

        def reply(argv):
            seen["exists"] = os.path.exists(os.path.join(tmp, argv[-1]))
            return 1, "", f"{argv[-1]}:2: characters 4-7 : type error Unknown variable foo\n"
        run = FakeRun(reply=reply)
        with mock.patch.object(linters, "_run", run):
            results = linters.lint_actionscript(request(
                "class A {\n  x foo;\n}\n", "ActionScript", cwd=tmp,
                actionScriptDefaultInterpreter="/opt/mtasc"))
        self.assertTrue(seen["exists"])
        self.assertEqual(os.listdir(tmp), [])  # the copy is gone
        self.assertEqual(run.calls[0]["argv"], ["/opt/mtasc", "-strict", "tmp_ko_aslint_qtedit.as"])
        self.assertEqual(found(results), [(2, 5, 2, 8, SEV_ERROR, "type error Unknown variable foo")])

    def test_warnings_when_it_compiled(self):
        results = linters.actionscript_results("a.as:1: characters 0-3 : warning x\n", "a.as", "abc\n", 0)
        self.assertEqual([r.severity for r in results], [SEV_WARNING])


class PerlCriticTestCase(unittest.TestCase):
    def setUp(self):
        linters._perl_critic_status.clear()
        self.addCleanup(linters._perl_critic_status.clear)

    def test_off_by_default(self):
        with mock.patch.object(linters, "_run") as run:
            self.assertEqual(linters.lint_perl_critic(request("1;\n", "Perl")), [])
        run.assert_not_called()

    def test_not_installed(self):
        run = FakeRun(2, "", "Can't locate criticism.pm in @INC")
        with mock.patch.object(linters, "_executable", return_value="/usr/bin/perl"), \
                mock.patch.object(linters, "_run", run):
            self.assertEqual(linters.lint_perl_critic(
                request("1;\n", "Perl", perl_lintOption_perlCriticLevel="gentle")), [])
            self.assertEqual(len(run.calls), 1)

    def test_critic_run(self):
        calls = []

        def reply(argv):
            calls.append(argv)
            if argv[-1] == "print $Perl::Critic::VERSION":
                return 0, "1.140", ""
            tmp = argv[-1]
            return 0, "", (f"Code before strictures are enabled at {tmp} line 2, column 1.  "
                           f"See page 429 of PBP.  (Severity: 5)\n{tmp} syntax OK\n")
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        rc = os.path.join(tmp, ".perlcriticrc")
        open(rc, "w").close()
        with mock.patch.object(linters, "_executable", return_value="/usr/bin/perl"), \
                mock.patch.object(linters, "_run", FakeRun(reply=reply)):
            results = linters.lint_perl_critic(request(
                "$x = 1;\n", "Perl", path="/w/Foo.pm", cwd="/w",
                perl_lintOption_perlCriticLevel="brutal", perlcritic_checking_rcfile=rc))
        argv = calls[1]
        self.assertEqual(argv[:2], ["/usr/bin/perl", "-cw"])
        self.assertEqual(argv[2], "-Mcriticism ('-severity' => 'brutal', 'as-filename' => 'Foo', "
                                  f"'-profile' => '{rc}')")
        # "#line 1 Foo.pm" in front keeps the lines.
        self.assertEqual([(r.line_start, r.severity) for r in results], [(2, SEV_WARNING)])
        self.assertIn("Code before strictures", list(results)[0].description)

    def test_old_perl_critic_inhibits_filename_match(self):
        calls = []

        def reply(argv):
            calls.append(argv)
            if argv[-1] == "print $Perl::Critic::VERSION":
                return 0, "1.083", ""
            with open(argv[-1]) as f:
                calls.append(f.read())
            return 0, "", ""
        with mock.patch.object(linters, "_executable", return_value="/usr/bin/perl"), \
                mock.patch.object(linters, "_run", FakeRun(reply=reply)):
            linters.lint_perl_critic(request("package My::Foo;\n1;\n", "Perl", path="/w/Foo.pm",
                                             perl_lintOption_perlCriticLevel="stern"))
        self.assertEqual(calls[1][2], "-Mcriticism=stern")
        self.assertEqual(calls[2], "package My::Foo; ##no critic(RequireFilenameMatchesPackage)\n1;\n")


if __name__ == "__main__":
    unittest.main()

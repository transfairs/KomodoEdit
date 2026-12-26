"""Komodo IDE's formatter service and formatters: the default
configurations, picking a configuration, the generic command line
formatter (with fake executables), JS Beautify, CSS Beautify (the
cssbeautify.js port) and the Python 3 reindent.py."""
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qtedit import interpolate  # noqa: E402
from qtedit.formatters import cssbeautify, defaults, service  # noqa: E402
from qtedit.formatters.service import FormatterContext, FormatterError  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

REINDENT = os.path.join(interpolate.SUPPORT_DIR, "reindent.py")


def context(text, lang="JavaScript", prefs=None, config=None, path=None, **kwargs):
    return FormatterContext(text=text, lang=lang, prefs=prefs if prefs is not None else PrefSet(),
                            formatter_prefs=config or {}, path=path, **kwargs)


class DefaultsTestCase(unittest.TestCase):
    def test_every_listed_configuration_exists_with_a_formatter(self):
        prefs = PrefSet()
        ids = service.configuration_ids(prefs)
        self.assertEqual(ids, defaults.DEFAULT_ORDER)
        configs = service.all_configurations(prefs)
        self.assertEqual([c.id for c in configs], ids)
        for config in configs:
            self.assertIsNotNone(config.formatter, config)
            self.assertTrue(config.name and config.lang)

    def test_komodo_ids_and_names(self):
        prefs = PrefSet()
        names = {c.id: (c.name, c.lang, c.formatter_name) for c in service.all_configurations(prefs)}
        self.assertEqual(names["{e58137f6-341f-4363-a43d-afdece483c5d}"], ("Tidy Document", "HTML", "generic"))
        self.assertEqual(names["{466cb9a4-5d74-46b9-8fdf-eacfc6faf260}"],
                         ("JS Beautify", "JavaScript", "js_beautifier"))
        self.assertEqual(names["{d800c5d0-4d6e-4160-9d0b-a5b6437a640a}"], ("CSS Beautify", "CSS", "css_beautify"))
        self.assertEqual(names["{a5b90f01-8d7b-4006-8b44-e59ea21c968d}"], ("Python Reindent", "Python", "generic"))
        self.assertEqual(names["{cf500001-ec59-4047-86e7-369d257f4b80}"], ("GoFmt", "Go", "generic"))
        self.assertEqual(prefs.get(defaults.SCAN_MAX_LINES_PREF), 50)

    def test_tidy_runs_from_the_path(self):
        config = PrefSet().get("{e58137f6-341f-4363-a43d-afdece483c5d}")
        self.assertEqual(config["genericFormatterPrefs"]["executable"], "tidy")
        self.assertIn("%(pref:indentWidth)", config["genericFormatterPrefs"]["arguments"])

    def test_support_dir_paths_resolve(self):
        prefs = PrefSet()
        _queries, strings = interpolate.interpolate1(
            ["%(path:supportDir)", "%(path:komodoPythonLibDir)/reindent.py"], prefs=prefs)
        self.assertEqual(strings[0], interpolate.SUPPORT_DIR)
        self.assertTrue(os.path.isfile(strings[2]))

    def test_defaults_are_not_shared_mutably(self):
        prefs = PrefSet()
        ctx = context("x", lang="JavaScript", prefs=prefs)
        service.formatter_for_context(ctx)
        ctx.formatter_prefs["name"] = "changed"
        self.assertEqual(prefs.get("{466cb9a4-5d74-46b9-8fdf-eacfc6faf260}")["name"], "JS Beautify")


class ServiceTestCase(unittest.TestCase):
    def setUp(self):
        self.prefs = PrefSet()

    def configure(self, *configs):
        ids = []
        for i, (lang, name, formatter) in enumerate(configs):
            config_id = "{id-%d}" % i
            self.prefs.set(config_id, {"lang": lang, "name": name, "formatter_name": formatter})
            ids.append(config_id)
        self.prefs.set(defaults.CONFIGURED_PREF, ids)
        return ids

    def test_registry(self):
        self.assertEqual([f.name for f in service.all_formatters()], ["generic", "js_beautifier", "css_beautify"])
        self.assertEqual(service.formatter_with_name("css_beautify").pretty_name, "CSS Beautify")
        self.assertEqual(service.formatter_with_pretty_name("JS Beautifier").name, "js_beautifier")
        self.assertIsNone(service.formatter_with_name("astyle"))
        # The generic formatter supports any language (Komodo looked for "all").
        self.assertEqual([f.name for f in service.formatters_for_language("HTML")], ["generic"])
        self.assertEqual([f.name for f in service.formatters_for_language("JSON")], ["generic", "js_beautifier"])
        self.assertEqual([f.name for f in service.formatters_for_language("SCSS")], ["generic", "css_beautify"])

    def test_first_configuration_for_the_language_or_any(self):
        ids = self.configure(("HTML", "a", "generic"), ("*", "any", "generic"), ("CSS", "c", "css_beautify"),
                             ("CSS", "c2", "css_beautify"))
        ctx = context("", lang="HTML", prefs=self.prefs)
        self.assertEqual(service.formatter_for_context(ctx).name, "generic")
        self.assertEqual(ctx.formatter_prefs["name"], "a")
        ctx = context("", lang="CSS", prefs=self.prefs)
        service.formatter_for_context(ctx)
        self.assertEqual(ctx.formatter_prefs["name"], "any")
        self.assertEqual(service.configuration_with_id(self.prefs, ids[2]).name, "c")
        self.assertEqual([c.name for c in service.configurations_for_language("CSS", self.prefs)], ["c", "c2"])

    def test_unknown_formatter_and_missing_configuration_are_skipped(self):
        self.prefs.set("{x}", {"lang": "CSS", "name": "x", "formatter_name": "nothing"})
        self.prefs.set("{y}", {"lang": "CSS", "name": "y", "formatter_name": "css_beautify"})
        self.prefs.set(defaults.CONFIGURED_PREF, ["{gone}", "{x}", "{y}"])
        self.assertEqual([c.id for c in service.all_configurations(self.prefs)], ["{x}", "{y}"])
        ctx = context("", lang="CSS", prefs=self.prefs)
        self.assertEqual(service.formatter_for_context(ctx).name, "css_beautify")
        self.assertIsNone(service.formatter_for_context(context("", lang="Perl", prefs=self.prefs)))

    def test_default_flags(self):
        def flags(*langs):
            return service.default_flags([service.Configuration(str(i), {"lang": lang})
                                          for i, lang in enumerate(langs)])
        self.assertEqual(flags("HTML", "HTML", "CSS"), [True, False, True])
        # A "*" one first is everyone's default; later ones are not.
        self.assertEqual(flags("*", "HTML", "*"), [True, False, False])
        self.assertEqual(flags("HTML", "*", "CSS"), [True, True, False])

    def test_new_id(self):
        new = service.new_id()
        self.assertTrue(new.startswith("{") and new.endswith("}") and len(new) == 38)


class JavaScriptTestCase(unittest.TestCase):
    def test_indent_and_defaults(self):
        prefs = PrefSet()
        prefs.set("indentWidth", 2)
        ctx = context("function f(a){if(a){return 1}else{return 2}}", prefs=prefs)
        service.formatter_with_name("js_beautifier").format(ctx)
        self.assertEqual(ctx.text, "function f(a) {\n  if (a) {\n    return 1\n  } else {\n    return 2\n  }\n}")

    def test_use_tabs(self):
        prefs = PrefSet()
        prefs.set("useTabs", True)
        ctx = context("if(a){b()}", prefs=prefs)
        service.formatter_with_name("js_beautifier").format(ctx)
        self.assertEqual(ctx.text, "if (a) {\n\tb()\n}")

    def test_options(self):
        config = {"jsBeautifyFormatterPrefs": {"brace_style": "end expand", "space_before_conditional": False,
                                               "jslint_happy": True, "preserve_newlines": False,
                                               "break_chained_methods": True}}
        ctx = context("if(a){b()}else{c()}\n\n\nx.y().z();var f=function(){};", config=config)
        service.formatter_with_name("js_beautifier").format(ctx)
        self.assertEqual(ctx.text, "if(a) {\n    b()\n}\nelse {\n    c()\n}\nx.y()\n    .z();\n"
                                   "var f = function () {};")

    def test_js_options_defaults_and_unknown_brace_style(self):
        options = service.js_options({})
        self.assertEqual(options["brace_style"], "collapse")
        self.assertTrue(options["preserve_newlines"] and options["space_before_conditional"])
        self.assertEqual(service.js_options({"jsBeautifyFormatterPrefs": {"brace_style": "odd"}})["brace_style"],
                         "collapse")

    def test_unescape_strings_and_keep_array_indentation(self):
        config = {"jsBeautifyFormatterPrefs": {"unescape_strings": True, "keep_array_indentation": True}}
        ctx = context('var s = "\\x41";\nvar a = [\n        1,\n  2];', config=config)
        service.formatter_with_name("js_beautifier").format(ctx)
        self.assertEqual(ctx.text, 'var s = "A";\nvar a = [\n        1,\n  2];')


class CSSTestCase(unittest.TestCase):
    def test_komodo_layout(self):
        text = "a{color:red;background:url(x.png)}b,c{margin:0}\n@media print{d{e:f}}"
        self.assertEqual(cssbeautify.beautify(text),
                         "a {\n    color: red;\n    background: url(x.png)\n}\n\nb,c {\n    margin: 0\n}\n\n"
                         "@media print {\n    d {\n        e: f\n    }\n}")

    def test_autosemicolon_and_indent(self):
        self.assertEqual(cssbeautify.beautify("a{color:red}", indent="  ", autosemicolon=True),
                         "a {\n  color: red;\n}")

    def test_openbrace_separate_line(self):
        self.assertEqual(cssbeautify.beautify("a{b:c}", openbrace="separate-line"), "a\n{\n    b: c\n}")

    def test_strings_comments_and_font_face(self):
        text = '/* x{y} */a{content:"a;}b"}@font-face{font-family:x}'
        self.assertEqual(cssbeautify.beautify(text),
                         '/* x{y} */a {\n    content: "a;}b"\n}\n\n@font-face {\n    font-family: x\n}')

    def test_font_face_after_a_rule(self):
        # cssbeautify.js compared "\n\n@font-face" with "@font-face".
        self.assertEqual(cssbeautify.beautify("@font-face{a:b}"), "@font-face {\n    a: b\n}")

    def test_crlf_input(self):
        # cssbeautify.js read past the end of a CRLF text.
        self.assertEqual(cssbeautify.beautify("a{b:c}\r\n\r\n"), cssbeautify.beautify("a{b:c}\n\n"))

    def test_escaped_backslash_in_string(self):
        self.assertEqual(cssbeautify.beautify('a{content:"x\\\\";b:c}'),
                         'a {\n    content: "x\\\\";\n    b: c\n}')

    def test_url_with_escaped_paren(self):
        self.assertEqual(cssbeautify.beautify("a{b:url(x\\).png);c:d}"),
                         "a {\n    b: url(x\\).png);\n    c: d\n}")

    def test_formatter_uses_prefs(self):
        prefs = PrefSet()
        prefs.set("indentWidth", 3)
        ctx = context("a{b:c}", lang="CSS", prefs=prefs,
                      config={"cssBeautifyFormatterPrefs": {"autosemicolon": True}})
        service.formatter_with_name("css_beautify").format(ctx)
        self.assertEqual(ctx.text, "a {\n   b: c;\n}")
        prefs.set("useTabs", True)
        # Komodo's own place for the option still counts.
        ctx = context("a{b:c}", lang="CSS", prefs=prefs, config={"jsBeautifyFormatterPrefs": {"autosemicolon": True}})
        service.formatter_with_name("css_beautify").format(ctx)
        self.assertEqual(ctx.text, "a {\n\tb: c;\n}")


def _script(directory, name, body):
    path = os.path.join(directory, name)
    with open(path, "w") as f:
        f.write(f"#!{sys.executable}\n" + body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


@unittest.skipIf(sys.platform.startswith("win"), "fake executables are POSIX scripts")
class GenericTestCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.prefs = PrefSet()
        # The user's environment: only the fake tools on the PATH.
        self.prefs.set("userEnvironmentStartupOverride", f"PATH={self.dir}")
        self.formatter = service.formatter_with_name("generic")

    def config(self, executable, arguments=""):
        return {"formatter_name": "generic", "genericFormatterPrefs": {"executable": executable,
                                                                       "arguments": arguments}}

    def test_stdin_to_stdout_with_interpolated_arguments(self):
        _script(self.dir, "tidy", "import sys\nsys.stdout.write(sys.stdin.read().upper() + ' '.join(sys.argv[1:]))\n")
        self.prefs.set("indentWidth", 3)
        ctx = context("<p>hi</p>", lang="HTML", prefs=self.prefs,
                      config=self.config("tidy", "-i --indent-spaces %(pref:indentWidth) 'a b'"))
        self.formatter.format(ctx)
        self.assertEqual(ctx.text, "<P>HI</P>-i --indent-spaces 3 a b")

    def test_runs_in_the_files_directory_with_file_codes(self):
        _script(self.dir, "fmt", "import os, sys\nsys.stdin.read()\nprint(os.getcwd(), sys.argv[1])\n")
        path = os.path.join(self.dir, "page.html")
        ctx = context("", lang="HTML", prefs=self.prefs, path=path, config=self.config("fmt", "%f"))
        self.formatter.format(ctx)
        self.assertEqual(ctx.text.strip(), f"{os.path.realpath(self.dir)} page.html")

    def test_executable_path_and_encoding(self):
        path = _script(self.dir, "latin", "import sys\ndata = sys.stdin.buffer.read()\n"
                                          "sys.stdout.buffer.write(data + b'|' + str(len(data)).encode())\n")
        ctx = context("\u00e9", lang="Text", prefs=self.prefs, config=self.config(path), encoding="latin-1")
        self.formatter.format(ctx)
        self.assertEqual(ctx.text, "\u00e9|1")

    def test_not_installed(self):
        ctx = context("<p/>", lang="HTML", prefs=self.prefs, config=self.config("tidy"))
        with self.assertRaises(FormatterError) as cm:
            self.formatter.format(ctx)
        self.assertIn("Could not locate the formatter executable: 'tidy'", str(cm.exception))
        self.assertIn("not installed", str(cm.exception))

    def test_not_configured(self):
        ctx = context("x", lang="Perl", prefs=self.prefs, config={"formatter_name": "generic"})
        with self.assertRaises(FormatterError) as cm:
            self.formatter.format(ctx)
        self.assertEqual(str(cm.exception), "The formatter is not yet configured for 'Perl'.")

    def test_failure_with_and_without_output(self):
        _script(self.dir, "fails", "import sys\nsys.stdin.read()\nsys.stderr.write('bad input')\nsys.exit(2)\n")
        _script(self.dir, "warns", "import sys\nsys.stdout.write(sys.stdin.read() + '!')\nsys.exit(1)\n")
        ctx = context("x", prefs=self.prefs, config=self.config("fails"))
        with self.assertRaises(FormatterError) as cm:
            self.formatter.format(ctx)
        self.assertEqual(str(cm.exception), "Format error: 'bad input'")
        # tidy exits with 1 for warnings: its output still counts.
        ctx = context("x", prefs=self.prefs, config=self.config("warns"))
        self.formatter.format(ctx)
        self.assertEqual(ctx.text, "x!")

    def test_bad_interpolation(self):
        ctx = context("x", prefs=self.prefs, config=self.config("%(pref:noSuchPref)"))
        with self.assertRaises(FormatterError) as cm:
            self.formatter.format(ctx)
        self.assertIn("noSuchPref", str(cm.exception))

    def test_ask_codes_are_asked(self):
        _script(self.dir, "echo", "import sys\nsys.stdin.read()\nprint(sys.argv[1])\n")
        ctx = context("x", prefs=self.prefs, config=self.config("echo", "%(ask:Width:80)"))

        def answer(queries, title, prefs, parent=None):
            queries[0].answer = "120"
            return True
        with mock.patch.object(interpolate.InterpolationQueryDialog, "ask", side_effect=answer):
            self.formatter.format(ctx)
        self.assertEqual(ctx.text.strip(), "120")
        with mock.patch.object(interpolate.InterpolationQueryDialog, "ask", return_value=False):
            with self.assertRaises(service.FormatterCancelled):
                self.formatter.format(context("x", prefs=self.prefs, config=self.config("echo", "%(ask)")))

    def test_timeout(self):
        _script(self.dir, "slow", "import sys, time\ntime.sleep(5)\n")
        ctx = context("x", prefs=self.prefs, config=self.config("slow"))
        with mock.patch.object(service, "GENERIC_TIMEOUT", 0.5):
            with self.assertRaises(FormatterError) as cm:
                self.formatter.format(ctx)
        self.assertIn("took longer", str(cm.exception))

    def test_python_reindent_default(self):
        prefs = PrefSet()
        prefs.set("python3DefaultInterpreter", sys.executable)
        prefs.set("indentWidth", 2)
        ctx = context("def f():\n    if x:\n\treturn 1   \n\n\n", lang="Python3", prefs=prefs)
        formatter = service.formatter_for_context(ctx)
        self.assertEqual(ctx.formatter_prefs["name"], "Python3 Reindent")
        formatter.format(ctx)
        self.assertEqual(ctx.text, "def f():\n  if x:\n    return 1\n")

    def test_reindent_error(self):
        prefs = PrefSet()
        prefs.set("python3DefaultInterpreter", sys.executable)
        ctx = context('x = """\n', lang="Python", prefs=prefs)
        formatter = service.formatter_for_context(ctx)
        with self.assertRaises(FormatterError) as cm:
            formatter.format(ctx)
        self.assertIn("cannot tokenize", str(cm.exception))


class ReindentScriptTestCase(unittest.TestCase):
    def run_filter(self, data, *args):
        return subprocess.run([sys.executable, REINDENT, *args], input=data, capture_output=True)

    def test_filter(self):
        result = self.run_filter(b"if 1:\r\n  x = 1  \r\n  # c\r\n  y = '''\r\n  z'''\r\n", "-i", "8")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, b"if 1:\n        x = 1\n        # c\n        y = '''\n        z'''\n")

    def test_encoding_kept(self):
        result = self.run_filter("# -*- coding: latin-1 -*-\nif 1:\n s = '\u00e9'\n".encode("latin-1"))
        self.assertEqual(result.stdout, "# -*- coding: latin-1 -*-\nif 1:\n    s = '\u00e9'\n".encode("latin-1"))
        result = self.run_filter("if 1:\n s = '\u00e9'\n".encode("latin-1"))  # not UTF-8: Latin-1
        self.assertEqual(result.stdout, "if 1:\n    s = '\u00e9'\n".encode("latin-1"))

    def test_files_and_backup(self):
        directory = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, directory, True)
        path = os.path.join(directory, "a.py")
        with open(path, "w") as f:
            f.write("if 1:\n  pass\n")
        result = subprocess.run([sys.executable, REINDENT, "-v", directory], capture_output=True, text=True)
        self.assertIn("changed.", result.stdout)
        with open(path) as f:
            self.assertEqual(f.read(), "if 1:\n    pass\n")
        self.assertTrue(os.path.exists(path + ".bak"))
        result = subprocess.run([sys.executable, REINDENT, "-v", "-n", path], capture_output=True, text=True)
        self.assertIn("unchanged.", result.stdout)

    def test_bad_option(self):
        result = subprocess.run([sys.executable, REINDENT, "-i", "x"], input=b"", capture_output=True)
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()

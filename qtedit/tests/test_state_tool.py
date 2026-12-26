"""qtedit/state/tool.py (Komodo IDE's state tool SDK) and the activated
runtime's variables in environ.user_environment."""
import os
import stat
import threading
import unittest
from unittest import mock

from test_state_support import FakeState, scratch_root  # noqa: F401  (sets QT_QPA_PLATFORM)

from qtedit import environ
from qtedit.prefs import PrefSet
from qtedit.state import tool


class ParsingTest(unittest.TestCase):
    def test_load_json_shapes(self):
        self.assertEqual(tool.load_json('[{"name": "a"}]'), [{"name": "a"}])
        self.assertEqual(tool.load_json('progress\n\x1b[32m{"a": 1}\x1b[0m\n'), {"a": 1})
        self.assertEqual(tool.load_json('noise {"a": [1, 2]}'), {"a": [1, 2]})
        self.assertIsNone(tool.load_json(""))
        self.assertIsNone(tool.load_json("not json"))

    def test_rows_both_shapes(self):
        self.assertEqual(tool.rows([1, 2]), [1, 2])
        self.assertEqual(tool.rows({"scripts": [1]}), [1])
        self.assertEqual(tool.rows({"data": {"items": [3]}}), [3])
        self.assertEqual(tool.rows("x"), [])

    def test_scripts(self):
        data = [{"name": "test", "description": "Run tests"}, "lint", {"description": "no name"}]
        self.assertEqual(tool.scripts_from(data), [{"name": "test", "description": "Run tests"},
                                                   {"name": "lint", "description": ""}])
        self.assertEqual(tool.scripts_from({"scripts": [{"Name": "x"}]}), [{"name": "x", "description": ""}])

    def test_secrets(self):
        data = {"secrets": [{"name": "token", "scope": "Project", "description": "d"},
                            {"name": "user.key", "value": "v"}, {"scope": "user"}]}
        self.assertEqual(tool.secrets_from(data), [
            {"name": "token", "scope": "project", "value": "", "description": "d"},
            {"name": "key", "scope": "user", "value": "v", "description": ""}])
        self.assertEqual(tool.secret_from({"secret": {"name": "a", "scope": "user", "value": 3}})["value"], "3")

    def test_organizations_and_user(self):
        orgs = tool.organizations_from([{"URLName": "acme", "name": "Acme Inc", "privateProjects": True},
                                        {"url_name": "free", "name": "Free"}, {"name": "no url"}])
        self.assertEqual(orgs, [{"value": "acme", "name": "Acme Inc", "private": True},
                                {"value": "free", "name": "Free", "private": False}])
        self.assertEqual(tool.user_from({"urlname": "jdoe", "username": "jdoe", "privateProjects": False}),
                         {"value": "jdoe", "name": "jdoe", "private": False})
        self.assertEqual(tool.user_from({"data": {"username": "x"}})["value"], "x")
        self.assertIsNone(tool.user_from([]))

    def test_pull_and_errors(self):
        self.assertTrue(tool.pull_changed({"result": {"changed": True}}))
        self.assertTrue(tool.pull_changed({"changed": True}))
        self.assertFalse(tool.pull_changed(None))
        self.assertTrue(tool.fork_name_taken('{"error": {"code": -16, "message": "taken"}}'))
        self.assertTrue(tool.fork_name_taken('{"code": -16}'))
        self.assertTrue(tool.fork_name_taken("", "The project name already exists"))
        self.assertFalse(tool.fork_name_taken('{"error": {"code": -1}}', "boom"))

    def test_unauthenticated(self):
        self.assertTrue(tool.unauthenticated("You are not authenticated, please run `state auth`"))
        self.assertTrue(tool.unauthenticated("Error: not logged in"))
        self.assertFalse(tool.unauthenticated("network unreachable"))

    def test_activated_environment(self):
        out = 'Downloading...\n[activated-JSON]{"PATH": "/rt/bin:/usr/bin", "ACTIVESTATE_ACTIVATED": "x", "N": 1}'
        self.assertEqual(tool.activated_environment(out),
                         {"PATH": "/rt/bin:/usr/bin", "ACTIVESTATE_ACTIVATED": "x", "N": "1"})
        self.assertEqual(tool.activated_environment('{"env": {"A": "b"}}'), {"A": "b"})
        self.assertIsNone(tool.activated_environment("[activated-JSON]broken"))

    def test_jwt(self):
        self.assertEqual(tool.jwt_from('"abc"'), "abc")
        self.assertEqual(tool.jwt_from('{"jwt": "t"}'), "t")
        self.assertEqual(tool.jwt_from("plain\n"), "plain")

    def test_commands_as_komodo_made_them(self):
        self.assertEqual(tool.fork_args("ActiveState/Komodo-Python3", "komodo-x", "acme", True),
                         ["fork", "ActiveState/Komodo-Python3", "--output=json", "--name=komodo-x", "--org=acme",
                          "--private"])
        self.assertEqual(tool.init_args("acme", "p", "Python3", "/d"),
                         ["init", "acme/p", "--language", "Python3", "--path", "/d", "--skeleton", "editor"])
        self.assertEqual(tool.activate_args("/d"), ["activate", "--path=/d", "--output=json"])
        self.assertEqual(tool.set_secret_args("user", "k", "v"), ["secrets", "set", "user.k", "v"])
        self.assertEqual(tool.get_secret_args("project.k"), ["secrets", "get", "project.k", "--output=json"])
        self.assertEqual(tool.run_script_args("s", ["a"]), ["run", "s", "a"])
        self.assertEqual(tool.edit_script_args("s"), ["scripts", "edit", "s"])

    def test_manage_url(self):
        self.assertEqual(tool.manage_url("https://p/api/v1", "J", "https://p/acme/proj"),
                         "https://p/api/v1/login/jwt/J?redirectURL=https%3A%2F%2Fp%2Facme%2Fproj%2Fcustomize")

    def test_filter_ansi(self):
        self.assertEqual(tool.filter_ansi("\x1b[1;32mok\x1b[0m [1A[J"), "ok ")


class FilesTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        import shutil
        self.tmp = os.path.realpath(tempfile.mkdtemp(dir=scratch_root()))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def write(self, rel, text=""):
        path = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        return path

    def test_config_file_walks_up(self):
        config = self.write("proj/activestate.yml", "project: https://platform.activestate.com/acme/p?commitID=1\n")
        sub = os.path.join(self.tmp, "proj", "a", "b")
        os.makedirs(sub)
        self.assertEqual(tool.config_file(sub), config)
        self.assertEqual(tool.config_file(self.write("proj/a/f.py")), config)
        self.assertTrue(tool.is_project(sub))
        self.assertIsNone(tool.config_file(self.tmp))
        self.assertIsNone(tool.config_file(os.path.join(self.tmp, "missing")))
        self.assertEqual(tool.project_url(config), "https://platform.activestate.com/acme/p")

    def test_project_url_without_commit(self):
        path = self.write("activestate.yaml", "scripts: []\nproject: 'https://platform.activestate.com/a/b'\n")
        self.assertEqual(tool.project_url(path), "https://platform.activestate.com/a/b")
        self.assertIsNone(tool.project_url(self.write("other.yaml", "x: 1")))
        self.assertIsNone(tool.project_url(os.path.join(self.tmp, "none.yaml")))

    def test_detect_language_markers(self):
        self.write("py/tox.ini")
        self.write("pl/Makefile.PL")
        self.assertEqual(tool.detect_language(os.path.join(self.tmp, "py")), tool.PYTHON3)
        self.assertEqual(tool.detect_language(os.path.join(self.tmp, "pl")), tool.PERL)
        self.assertIsNone(tool.detect_language(os.path.join(self.tmp, "nothing")))

    def test_detect_language_counts(self):
        for name in ("a.pl", "b.pm", "sub/c.t"):
            self.write("mix/" + name)
        self.write("mix/sub/d.py")
        self.write("mix/x.tar.py")
        self.assertEqual(tool.detect_language(os.path.join(self.tmp, "mix")), tool.PERL)
        self.write("mix/e.py")
        self.write("mix/f.py")
        self.assertEqual(tool.detect_language(os.path.join(self.tmp, "mix")), tool.PYTHON3)
        self.write("txt/readme.txt")
        self.assertIsNone(tool.detect_language(os.path.join(self.tmp, "txt")))

    def test_detect_language_depth_and_symlink_loop(self):
        deep = os.path.join(self.tmp, "deep", *["d"] * 12)
        os.makedirs(deep)
        self.write(os.path.join(deep, "x.py"))
        self.assertIsNone(tool.detect_language(os.path.join(self.tmp, "deep")))
        self.write("loop/a.py")
        os.symlink(os.path.join(self.tmp, "loop"), os.path.join(self.tmp, "loop", "again"))
        self.assertEqual(tool.detect_language(os.path.join(self.tmp, "loop")), tool.PYTHON3)


class BinaryTest(FakeState, unittest.TestCase):
    def test_binary_pref_and_path(self):
        prefs = PrefSet()
        self.assertEqual(tool.binary(prefs), "state")
        prefs.set(tool.PREF, self.state_bin)
        self.assertEqual(tool.resolved_binary(prefs), self.state_bin)
        self.assertTrue(tool.installed(prefs))
        prefs.set(tool.PREF, os.path.join(self.tmp, "nope"))
        self.assertFalse(tool.installed(prefs))
        prefs.set(tool.PREF, "")
        with mock.patch.object(tool, "_search_path", lambda: self.bin_dir):
            self.assertEqual(tool.resolved_binary(prefs), self.state_bin)
        with mock.patch.object(tool, "_search_path", lambda: self.tmp):
            self.assertFalse(tool.installed(prefs))

    def test_known_paths(self):
        with mock.patch.object(tool, "_search_path", lambda: self.bin_dir):
            self.assertEqual(tool.known_paths()[0], self.state_bin)

    def test_run_environment(self):
        self.respond({"scripts --output=json": {"stdout": '[{"name": "x"}]'}})
        prefs = PrefSet()
        prefs.set(tool.PREF, self.state_bin)
        prefs.set(tool.VERBOSE_PREF, True)
        with mock.patch.dict(environ.STARTUP_ENVIRONMENT, {"ACTIVESTATE_ACTIVATED": "/old"}):
            lines = []
            result = tool.run(tool.SCRIPTS, cwd=self.tmp, prefs=prefs, on_output=lines.append,
                              env={"STATE_TEST_MARK": "1"})
        self.assertTrue(result.ok)
        self.assertEqual(tool.scripts_from(tool.load_json(result.stdout)), [{"name": "x", "description": ""}])
        self.assertEqual(lines, ['[{"name": "x"}]'])
        call = self.calls()[-1]
        self.assertEqual(call["args"], ["scripts", "--output=json"])
        self.assertEqual(call["cwd"], self.tmp)
        self.assertIsNone(call["env"]["ACTIVESTATE_ACTIVATED"])
        self.assertEqual(call["env"]["VERBOSE"], "true")
        self.assertEqual(call["env"]["STATE_TEST_MARK"], "1")

    def test_run_failure_and_missing(self):
        self.respond({"push": {"stderr": "nope", "code": 3}})
        prefs = PrefSet()
        prefs.set(tool.PREF, self.state_bin)
        result = tool.run(tool.PUSH, prefs=prefs)
        self.assertEqual((result.code, result.stderr), (3, "nope"))
        prefs.set(tool.PREF, os.path.join(self.tmp, "missing"))
        result = tool.run(tool.PUSH, prefs=prefs)
        self.assertEqual(result.code, -1)

    def test_kill(self):
        self.respond({"scripts edit x": {"sleep": 30}})
        prefs = PrefSet()
        prefs.set(tool.PREF, self.state_bin)
        process = tool.Process()
        results = []
        thread = threading.Thread(target=lambda: results.append(
            tool.run(tool.edit_script_args("x"), prefs=prefs, process=process)))
        thread.start()
        import time
        deadline = time.monotonic() + 10
        while not self.calls() and time.monotonic() < deadline:
            time.sleep(0.05)
        process.kill()
        thread.join(15)
        self.assertEqual(results[0].code, 0)  # Komodo: a killed process counts as done

    def test_install(self):
        target_dir = os.path.join(self.tmp, "profile")
        script = "#!/bin/sh\n[ \"$1 $2 $3\" = \"-n -f -t\" ] || exit 9\nmkdir -p \"$4\"\n" \
                 "printf '#!/bin/sh\\n' > \"$4/state\"\nchmod +x \"$4/state\"\necho installed\n"
        fetched = []

        def fetch(url):
            fetched.append(url)
            return script.encode()
        out = []
        path = tool.install("https://example.invalid/dl/cli/install.sh", target_dir, fetch, out.append)
        self.assertEqual(path, os.path.join(target_dir, "state", "state"))
        self.assertTrue(os.stat(path).st_mode & stat.S_IXUSR)
        self.assertEqual(fetched, ["https://example.invalid/dl/cli/install.sh"])
        self.assertIn("installed", "".join(out))
        with self.assertRaises(OSError):
            tool.install("https://example.invalid/install.sh", os.path.join(self.tmp, "p2"),
                         lambda url: b"#!/bin/sh\nexit 0\n")


class EnvironTest(unittest.TestCase):
    def tearDown(self):
        environ.set_activated_environment(None)

    def test_activated_on_top(self):
        prefs = PrefSet()
        prefs.set("userEnvironmentStartupOverride", "MINE=1\nPATH=/override")
        environ.set_activated_environment({"PATH": "/runtime/bin:/usr/bin", "PYTHONHOME": "/runtime"})
        env = environ.user_environment(prefs, startup={"PATH": "/usr/bin", "HOME": "/h"})
        self.assertEqual(env["PATH"], "/runtime/bin:/usr/bin")  # no implicit /usr/local/bin either
        self.assertEqual(env["PYTHONHOME"], "/runtime")
        self.assertEqual(env["MINE"], "1")
        environ.set_activated_environment(None)
        env = environ.user_environment(prefs, startup={"PATH": "/usr/bin"})
        self.assertNotIn("PYTHONHOME", env)
        self.assertEqual(environ.activated_environment(), {})

    def test_state_environment_has_no_activated_marker(self):
        environ.set_activated_environment({"RT": "1"})
        with mock.patch.dict(environ.STARTUP_ENVIRONMENT, {"ACTIVESTATE_ACTIVATED_ID": "x"}):
            env = tool.environment(PrefSet(), {"A": "b", "PATH": None})
        self.assertEqual(env["RT"], "1")
        self.assertNotIn("ACTIVESTATE_ACTIVATED_ID", env)
        self.assertNotIn("PATH", env)
        self.assertEqual(env["A"], "b")


class ShellScopeTest(FakeState, unittest.TestCase):
    def test_shell_scope_uses_the_tool(self):
        from qtedit.shell_scope import state as scope_state
        self.assertEqual(scope_state.PREF, tool.PREF)
        self.assertEqual(scope_state.env(), tool.env_overrides())
        self.assertEqual(scope_state.state(object()), self.state_bin)


if __name__ == "__main__":
    unittest.main()

"""qtedit/scc_backends/base.py: running the tool, the shared helpers and
the registry."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from qtedit.scc_backends import base  # noqa: E402

SCRATCH = os.environ.get("TMPDIR")


class Python(base.SCCBackend):
    """A backend whose "tool" is this Python."""
    name = "py"
    label = "Py"
    executable_basename = "python"
    control_name = ".pyscc"
    supported_commands = ("status",)

    @property
    def executable(self):
        return sys.executable


class BaseTestCase(unittest.TestCase):
    def setUp(self):
        self.backend = Python(prefs=lambda: {})
        patcher = mock.patch.object(base, "user_env", lambda: {"PATH": os.environ.get("PATH", ""), "DROP": "x"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_run_env_and_errors(self):
        code = "import os; print(os.environ.get('DROP', 'gone'), os.environ.get('ADD'))"
        self.assertEqual(self.backend.run(["-c", code]).stdout.split(), ["x", "None"])
        self.assertEqual(self.backend.run(["-c", code], env={"DROP": None, "ADD": "1"}).stdout.split(),
                         ["gone", "1"])
        with self.assertRaises(base.SCCError) as caught:
            self.backend.run(["-c", "import sys; sys.stderr.write('bad'); sys.exit(3)"])
        self.assertEqual(str(caught.exception), "bad")
        result = self.backend.run(["-c", "import sys; sys.exit(3)"], check=False)
        self.assertEqual(result.code, 3)
        lines = []
        self.backend.run(["-c", "print('a'); print('b')"], on_output=lines.append)
        self.assertEqual([line.strip() for line in lines], ["a", "b"])

    def test_helpers_and_registry(self):
        self.assertEqual(base.split_options('-m "two words"'), ["-m", "two words"])
        self.assertEqual(base.split_options(["-x", 1]), ["-x", "1"])
        self.assertEqual(base.local_path("file:///tmp/a%20b"), os.path.normpath("/tmp/a b"))
        self.assertEqual(self.backend.get_value("supports_command", "status"), "Yes")
        self.assertEqual(self.backend.get_value("supports_command", "push"), "")
        root = tempfile.mkdtemp(dir=SCRATCH)
        self.addCleanup(lambda: __import__("shutil").rmtree(root, True))
        os.makedirs(os.path.join(root, ".pyscc"))
        os.makedirs(os.path.join(root, "sub", "deeper"))
        saved = base.backends()
        self.addCleanup(lambda: (base._registry.backends.clear(), base._registry.backends.extend(saved)))
        base.register(self.backend)
        self.assertIs(base.backend_for_path(os.path.join(root, "sub", "deeper")), self.backend)
        self.assertEqual(self.backend.get_root(os.path.join(root, "sub")), root)
        self.assertIsNone(base.backend_for_path(tempfile.gettempdir() + "/nowhere-xyz"))
        with self.assertRaises(base.SCCError):
            self.backend.commit([root], "msg")


if __name__ == "__main__":
    unittest.main()

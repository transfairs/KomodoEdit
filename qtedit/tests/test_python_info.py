"""lang_python's Python info: a virtualenv's standard library is in its
base installation (sys.base_prefix), not under sys.prefix."""
import os
import subprocess
import sys
import tempfile
import unittest
import venv

from codeintel3.environment import SimplePrefsEnvironment
from codeintel3.lang_python import PythonLangIntel

WINDOWS = sys.platform == "win32"


class PythonInfoTestCase(unittest.TestCase):
    def test_virtualenv_stdlib_is_in_the_base_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            venv.create(tmp, with_pip=False, symlinks=not WINDOWS)
            python = os.path.join(tmp, "Scripts", "python.exe") if WINDOWS else os.path.join(tmp, "bin", "python")
            base = subprocess.run([python, "-c", "import sys; print(sys.base_prefix)"],
                                  capture_output=True, text=True, check=True).stdout.strip()
            intel = PythonLangIntel.__new__(PythonLangIntel)
            ver, prefix, libdir, sitelibdir, sys_path = intel._python_info_from_python(
                python, SimplePrefsEnvironment())
        short = f"{sys.version_info[0]}.{sys.version_info[1]}"
        self.assertEqual(ver, short)
        self.assertEqual(os.path.realpath(prefix), os.path.realpath(tmp))
        if WINDOWS:  # Lib, without the version
            self.assertEqual(libdir, os.path.join(base, "Lib"))
            self.assertEqual(sitelibdir, os.path.join(prefix, "Lib", "site-packages"))
        else:
            self.assertEqual(libdir, os.path.join(base, "lib", "python" + short))
            self.assertEqual(sitelibdir, os.path.join(prefix, "lib", "python" + short, "site-packages"))
        self.assertIn(libdir, sys_path)


if __name__ == "__main__":
    unittest.main()

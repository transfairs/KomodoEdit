"""Perl debugging against the real Devel::Debug::DBGp and perl (skipped
where the module is not installed): the library is found, a breakpoint
stops, variables, eval, stepping, and the program runs to its end."""
import os
import shutil
import subprocess
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit.debugger import base, perl  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])

PERL = shutil.which("perl")


def _module_installed():
    if not PERL:
        return False
    try:
        return subprocess.run([PERL, "-MDevel::Debug::DBGp", "-e", "1"], capture_output=True,
                              timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


SCRIPT = """use strict;
my $x = 21;
my %h = (a => 'apple');
my $y = double($x);
print "result $y\\n";

sub double {
    my ($n) = @_;
    return $n * 2;
}
"""


def wait_for(predicate, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def collect(call, *args, timeout=30):
    results = []
    call(*args, lambda *r: results.append(r))
    assert wait_for(lambda: results, timeout), "no answer"
    return results[0]


@unittest.skipUnless(_module_installed(), "Devel::Debug::DBGp is not installed")
class RealPerlDebuggingTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="qtedit-perl-real-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.script = os.path.join(self.tmp, "hello.pl")
        with open(self.script, "w") as f:
            f.write(SCRIPT)
        self.prefs = PrefSet()
        perl.forget()
        self.addCleanup(perl.forget)

    def test_a_session(self):
        library = perl.find_library(self.prefs, perl=PERL)
        self.assertTrue(library and perl.has_perl5db(library), library)
        session = perl.PerlDbgpSession(self.prefs, library=library, perl=PERL)
        output = []
        session.output.connect(lambda text, category: output.append((text, category)))

        def finish():
            if session.is_running():
                session.stop()
                wait_for(lambda: not session.is_running(), 10)
            session.shutdown()
            session.deleteLater()
        self.addCleanup(finish)
        bps = {self.script: [{"line": 4, "condition": None, "hit_value": 0, "hit_condition": ">="}]}
        session.start(base.LaunchConfig(self.script), bps)
        self.assertTrue(wait_for(lambda: session.state in (base.BREAK, base.DONE)), "no break")
        self.assertEqual(session.state, base.BREAK, output)
        self.assertEqual((os.path.realpath(session.frames[0].path), session.frames[0].line),
                         (os.path.realpath(self.script), 4))
        (scopes,) = collect(session.scopes, 0)
        (variables,) = collect(session.variables, scopes[0].ref)
        values = {v.name: v.value for v in variables}
        self.assertEqual(values.get("$x"), "21", values)
        hash_var = next(v for v in variables if v.name == "%h")
        (children,) = collect(session.variables, hash_var.ref)
        self.assertEqual([(c.name, c.value) for c in children], [("{a}", '"apple"')])  # Komodo's names for hash keys
        ok, text, _variable = collect(session.evaluate, "$x * 3", 0)
        self.assertTrue(ok, text)
        self.assertIn("63", text)
        session.step_in()
        self.assertTrue(wait_for(lambda: session.state == base.BREAK and session.frames[0].line != 4))
        self.assertEqual(session.frames[0].line, 8)  # into double()
        session.continue_()
        self.assertTrue(wait_for(lambda: session.state == base.DONE), output)
        self.assertIn("result 42", "".join(t for t, c in output if c == "stdout"))


if __name__ == "__main__":
    unittest.main()

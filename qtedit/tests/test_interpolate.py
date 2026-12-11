import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import interpolate as ip  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])


def run(strings=(), bracketed=(), answers=None, prefs=None, **view):
    """Komodo's test_interpolate doTest: the for-use strings."""
    prefs = prefs or PrefSet()

    def ask(queries, _title):
        for q in queries:
            if answers and q.question in answers:
                q.answer = answers[q.question]
        return True
    return ip.interpolate(list(strings), list(bracketed), prefs=prefs, ask=ask, **view)[::2]


class InterpolateTestCase(unittest.TestCase):
    """The cases of src/run/test/test_interpolate.py."""

    def test_file_codes(self):
        self.assertEqual(run(["%F", "%f", "%D", "%d", "%b"], ["[[%F]]", "[[%f]]"],
                             file_name="/home/shanec/test.txt"),
                         ["/home/shanec/test.txt", "test.txt", "/home/shanec", "shanec", "test",
                          "/home/shanec/test.txt", "test.txt"])

    def test_prefs(self):
        prefs = PrefSet()
        prefs.set("tabWidth", 7)
        prefs.set("useTabs", True)
        prefs.set("x", "y")
        self.assertEqual(run(["%(pref:tabWidth)", "%(pref:useTabs)", "%(pref:x)", "%(pref:nope:dflt)"],
                             prefs=prefs), ["7", "1", "y", "dflt"])
        with self.assertRaises(ip.InterpolationError):
            run(["%(pref:nope)"])

    def test_ask_and_default(self):
        self.assertEqual(run(["%(ask:User Data Dir:)"], answers={"User Data Dir": "/x"}), ["/x"])
        self.assertEqual(run(["%(ask:Dir:/y)"]), ["/y"])
        self.assertEqual(run(["%(ask:Q:%f)"], file_name="/a/b.txt"), ["b.txt"])

    def test_askpass_is_starred_for_display(self):
        result = ip.interpolate(["login %(askpass:Password)"], prefs=PrefSet(),
                                ask=lambda qs, _t: setattr(qs[0], "answer", "secret") or True)
        self.assertEqual(result, ["login secret", "login ******"])

    def test_cancel(self):
        with self.assertRaises(ip.InterpolationCancelled):
            ip.interpolate(["%(ask)"], prefs=PrefSet(), ask=lambda qs, t: False)

    def test_bracketed_indent(self):
        template = "@ 1\n@  2\n@   3"
        res = template + "\n"
        self.assertEqual(run(bracketed=["[[%s]]\n [[%s]]\n     [[%s]]\n"], selection=template.replace("@", "")),
                         [res.replace("@", "") + res.replace("@", " ") + res.replace("@", " " * 5)])
        self.assertEqual(run(["if (1) {\r\n    %s\r\n}"], ["if (1) {\r\n    [[%s]]\r\n}"],
                             selection="cashew\n  brazil\nalmonds"),
                         ["if (1) {\r\n    cashew\n  brazil\nalmonds\r\n}",
                          "if (1) {\r\n    cashew\n      brazil\n    almonds\r\n}"])

    def test_interpreters(self):
        prefs = PrefSet()
        prefs.set("python3DefaultInterpreter", "/opt/py3")
        prefs.set("pythonDefaultInterpreter", "/opt/py2")
        prefs.set("nodejsDefaultInterpreter", "/opt/node")
        self.assertEqual(run(["%python3", "%(python)", "%node", "%nodejs", "%node.js"], prefs=prefs),
                         ["/opt/py3", "/opt/py2", "/opt/node", "/opt/node", "/opt/node"])

    def test_missing_values_alternatives_and_modifiers(self):
        with self.assertRaises(ip.InterpolationError):
            run(["%F"])
        self.assertEqual(run(["%(F:else:none)", "%(w:else)"]), ["none", ""])
        self.assertEqual(run(["%(F:orask:Which file)"], answers={"Which file": "/q"}), ["/q"])
        self.assertEqual(run(["%(F:orask:Which file)"], file_name="/a/b"), ["/a/b"])
        self.assertEqual(run(["%(f:uppercase)", "%(F:dirname)", "%%"], file_name="/a/b.txt"),
                         ["B.TXT", "/a", "%"])
        self.assertEqual(run(["%(ask1:Q) %(ask1)"], answers={"Q": "v"}), ["v v"])
        self.assertEqual(run(["%(debugger)"]), ["%(debugger)"])

    def test_selection_codes(self):
        self.assertEqual(run(["%s", "%S", "%w", "%t"], selection="a b&c", word="zz"),
                         ["a b&c", "a+b%26c", "a b&c", "a b&c"])
        self.assertEqual(run(["%w", "%L", "%l", "%t"], word="zz", line_num=3, line_text='  say "hi"\n'),
                         ["zz", "3", '  say "hi"\n', 'say \\"hi\\"'])
        self.assertEqual(run(["%P", "%p", "%i"], project_file="/p/x.komodoproject", project_dir="/p"),
                         ["/p/x.komodoproject", "/p", "/p"])

    def test_query_dialog_stores_mru(self):
        prefs = PrefSet()
        queries, _ = ip.interpolate1(["%(ask:Name:Bob)", "%(askpass:Pw)"], prefs=prefs)
        dialog = ip.InterpolationQueryDialog.build(queries, None, prefs)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.windowTitle(), "Interpolation Query")
        dialog.fields[0].setEditText("Alice")
        dialog.fields[1].setText("pw")
        ip.InterpolationQueryDialog.store(dialog, queries, prefs)
        self.assertEqual([q.answer for q in queries], ["Alice", "pw"])
        self.assertEqual(prefs.get("dialog-interpolationquery-NameMru"), ["Alice"])
        self.assertIsNone(prefs.get("dialog-interpolationquery-PwMru"))


if __name__ == "__main__":
    unittest.main()

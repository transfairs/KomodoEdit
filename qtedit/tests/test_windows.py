import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qtedit import windows  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402


class FakeWindow:
    def __init__(self, num, cancel=False):
        self.window_num = num
        self.cancel = cancel
        self.closed = False

    def offer_to_save_all(self):
        return not self.cancel

    def close_without_asking(self):
        self.closed = True
        windows.unregister(self)
        return True


class WindowsTestCase(unittest.TestCase):
    def setUp(self):
        self.prefs = PrefSet()
        for window in windows.open_windows():
            windows.unregister(window)

    def tearDown(self):
        for window in windows.open_windows():
            windows.unregister(window)

    def test_old_single_window_state_is_window_one(self):
        self.prefs.set(windows.PREF, {"files": [{"path": "/x/a.py"}], "current": "/x/a.py"})
        spaces = windows.workspaces(self.prefs)
        self.assertEqual(list(spaces), [1])
        self.assertEqual(spaces[1]["current"], "/x/a.py")
        self.assertEqual(windows.to_restore(self.prefs), [1])
        self.assertEqual(windows.next_window_num(self.prefs), 2)

    def test_next_window_num_skips_stored_and_open(self):
        self.assertEqual(windows.next_window_num(self.prefs), 1)
        windows.save(self.prefs, 3, {"current": "/x/a.py"}, False)
        windows.register(FakeWindow(5))
        self.assertEqual(windows.next_window_num(self.prefs), 6)

    def test_closed_windows_are_recent_until_reopened(self):
        windows.save(self.prefs, 1, {"current": "/x/a.py"}, True)
        windows.save(self.prefs, 2, {"current": "/x/b.py"}, False)
        windows.save(self.prefs, 3, {"files": [{"path": "/x/c.py"}], "current": None}, False)
        windows.save(self.prefs, 4, {"files": [], "current": None}, False)
        self.assertEqual(windows.to_restore(self.prefs), [1])
        self.assertEqual(sorted(windows.recent_closed(self.prefs)), [(2, "/x/b.py"), (3, "/x/c.py")])
        windows.register(FakeWindow(2))
        self.assertEqual(windows.recent_closed(self.prefs), [(3, "/x/c.py")])

    def test_mark_closed(self):
        windows.save(self.prefs, 1, {"current": "/x/a.py"}, True)
        windows.save(self.prefs, 2, {"current": "/x/b.py"}, True)
        windows.register(FakeWindow(1))
        windows.mark_closed(self.prefs)
        self.assertEqual(windows.to_restore(self.prefs), [1])
        self.assertEqual(windows.recent_closed(self.prefs), [(2, "/x/b.py")])

    def test_closed_windows_are_capped(self):
        for num in range(1, windows.MAX_CLOSED + 4):
            windows.save(self.prefs, num, {"current": f"/x/{num}.py"}, False)
        self.assertEqual(len(windows.workspaces(self.prefs)), windows.MAX_CLOSED)

    def test_quit_asks_every_window_first(self):
        first, second = FakeWindow(1), FakeWindow(2, cancel=True)
        windows.register(first)
        windows.register(second)
        self.assertFalse(windows.quit_application())
        self.assertFalse(first.closed or second.closed)
        second.cancel = False
        self.assertTrue(windows.quit_application())
        self.assertTrue(first.closed and second.closed)
        self.assertEqual(windows.open_windows(), [])


if __name__ == "__main__":
    unittest.main()

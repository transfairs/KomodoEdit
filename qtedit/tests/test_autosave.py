import os
import tempfile
import time
import unittest

from qtedit import autosave
from qtedit.prefs import PrefSet


class AutosaveTestCase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self._dir.name, "a file.txt")
        with open(self.path, "w") as f:
            f.write("on disk\n")

    def tearDown(self):
        autosave.remove(self.path)
        self._dir.cleanup()

    def test_backup_name_is_komodos(self):
        backup = autosave.backup_path(self.path)
        self.assertTrue(backup.endswith("-a file.txt"))
        self.assertEqual(os.path.dirname(backup), autosave.directory())
        # md5 of the file URI, with the space encoded as Komodo's URIs had it.
        import hashlib
        # (file:///C:/... on Windows)
        uri = "file://" + ("/" if os.name == "nt" else "") + self.path.replace(os.sep, "/").replace(" ", "%20")
        self.assertEqual(os.path.basename(backup), hashlib.md5(uri.encode()).hexdigest() + "-a file.txt")

    def test_save_have_read_remove(self):
        self.assertFalse(autosave.have(self.path))
        self.assertTrue(autosave.save(self.path, "unsaved\r\nchanges"))
        self.assertTrue(autosave.have(self.path))
        self.assertEqual(autosave.read(self.path), "unsaved\r\nchanges")
        autosave.remove(self.path)
        self.assertFalse(autosave.have(self.path))
        autosave.remove(self.path)  # no backup: nothing to do

    def test_a_backup_older_than_the_file_is_stale(self):
        autosave.save(self.path, "old")
        past = time.time() - 60
        os.utime(autosave.backup_path(self.path), (past, past))
        self.assertFalse(autosave.have(self.path))
        self.assertFalse(os.path.exists(autosave.backup_path(self.path)))

    def test_interval(self):
        prefs = PrefSet()
        prefs.set(autosave.PREF, 45)
        self.assertEqual(autosave.interval(prefs), 45)
        prefs.set(autosave.PREF, 0)
        self.assertIsNone(autosave.interval(prefs))
        prefs.set(autosave.PREF, "x")
        self.assertIsNone(autosave.interval(prefs))


if __name__ == "__main__":
    unittest.main()

import os
import tempfile
import unittest
from unittest import mock

from qtedit import find_in_files
from qtedit.prefs import PrefSet


class SizeLimitTestCase(unittest.TestCase):
    def test_size_limit_follows_the_prefs(self):
        prefs = PrefSet()
        self.assertEqual(find_in_files.size_limit(prefs), 100 * 1024 * 1024)  # Komodo's default
        prefs.set("find-skipFileSizesLargerThan", 10)
        self.assertEqual(find_in_files.size_limit(prefs), 10)
        prefs.set("find-skipLargeFilesEnabled", False)
        self.assertIsNone(find_in_files.size_limit(prefs))

    def test_larger_files_are_skipped(self):
        prefs = PrefSet()
        prefs.set("find-skipFileSizesLargerThan", 10)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(find_in_files, "get_global_prefs", return_value=prefs):
            small, large = os.path.join(tmp, "small.txt"), os.path.join(tmp, "large.txt")
            for path, text in ((small, "needle\n"), (large, "needle " * 10)):
                with open(path, "w") as f:
                    f.write(text)
            hits = list(find_in_files.search_files([small, large], "needle"))
            self.assertEqual([h.path for h in hits], [small])
            prefs.set("find-skipLargeFilesEnabled", False)
            hits = list(find_in_files.search_files([small, large], "needle"))
            self.assertEqual(len(hits), 11)


if __name__ == "__main__":
    unittest.main()

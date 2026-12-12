import os
import tempfile
import unittest

from qtedit.projects import model


class SamplesTestCase(unittest.TestCase):

    def test_install_samples_drops_the_p_infix(self):
        with tempfile.TemporaryDirectory() as d:
            dest = os.path.join(d, "samples")
            os.makedirs(dest)
            with open(os.path.join(dest, "stale"), "w"):
                pass
            model.install_samples(dest)
            names = os.listdir(dest)
            self.assertIn("sample_project.komodoproject", names)
            self.assertIn("python_sample.py", names)
            self.assertNotIn("stale", names)
            self.assertNotIn("Conscript", names)
            project = model.load_project(os.path.join(dest, "sample_project.komodoproject"))
            self.assertEqual(project.base_dir, dest)


if __name__ == "__main__":
    unittest.main()

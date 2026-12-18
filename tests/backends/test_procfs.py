import os
import tempfile
import unittest

from lcc.backends.procfs import FileSource


class FileSourceTests(unittest.TestCase):
    def test_cannot_escape_root(self):
        with tempfile.TemporaryDirectory() as d:
            fs = FileSource(d)
            self.assertIsNone(fs.read("../../etc/passwd"))
            self.assertIsNone(fs.read("/../../etc/passwd"))
            self.assertIsNone(fs.readlink_name("../x"))

    def test_symlink_escape_refused(self):
        with tempfile.TemporaryDirectory() as d:
            os.symlink("/etc/hostname", os.path.join(d, "leak"))
            self.assertIsNone(FileSource(d).read("leak"))

    def test_missing_file_is_none(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(FileSource(d).read("nope"))
            self.assertEqual(FileSource(d).listdir("nope"), [])


if __name__ == "__main__":
    unittest.main()

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from check_splits import check


class SplitTests(unittest.TestCase):
    def manifests(self, *contents):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        paths = []
        for i, rows in enumerate(contents):
            p = Path(tmp.name) / f"{i}.csv"
            p.write_text("dataset,image_id,split\n" + rows, encoding="utf-8-sig")
            paths.append(p)
        return paths

    def test_dataset_is_part_of_identity(self):
        self.assertEqual(check(self.manifests("PASCAL-S,1,statistics", "BSDS500,1,test")), 2)

    def test_cross_file_overlap(self):
        with self.assertRaisesRegex(ValueError, "overlap"):
            check(self.manifests("PASCAL-S,01,statistics", "PASCAL-S,1,test"))

    def test_duplicate(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            check(self.manifests("BSDS500,10,test\nBSDS500,10,test"))

    def test_invalid_manifest(self):
        for data in ["", "PASCAL-S,851,test", "PASCAL-S,1,", "BSDS500,1,test,extra"]:
            with self.subTest(data=data), self.assertRaises(ValueError):
                check(self.manifests(data))


if __name__ == "__main__":
    unittest.main()

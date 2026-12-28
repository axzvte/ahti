import importlib.util
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

spec = importlib.util.spec_from_file_location("dataset_manager", Path(__file__).with_name("manage.py"))
manager = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manager)


class ImportChecks(unittest.TestCase):
    def test_pairs_and_existing_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "sample.zip"
            with ZipFile(source, "w") as archive:
                for i in range(1, 851):
                    archive.writestr(f"datasets/imgs/pascal/{i}.jpg", b"x")
                    archive.writestr(f"datasets/masks/pascal/{i}.png", b"y")
                archive.writestr("datasets/fixations/pascalFix.mat", b"z")
                archive.writestr("../not-an-image", b"skip")
            manager.install("PASCAL-S", source, root=root)
            self.assertFalse((root / "not-an-image").exists())
            self.assertIn("present", manager.inspect(root / "PASCAL-S", "PASCAL-S"))
            with self.assertRaises(FileExistsError):
                manager.install("PASCAL-S", source, root=root)

    def test_missing_files_never_published(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "partial.zip"
            with ZipFile(source, "w") as archive:
                archive.writestr("BSR/BSDS500/data/images/test/1.jpg", b"x")
            with self.assertRaises(ValueError):
                manager.install("BSDS500", source, root=root)
            self.assertFalse((root / "BSDS500").exists())
            self.assertEqual(list(root.glob(".import-*")), [])

    def test_copy_native_structure(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("imgs/pascal/1.jpg", "masks/pascal/1.png", "fixations/pascalFix.mat"):
                path = root / "datasets" / name
                path.parent.mkdir(parents=True)
                path.write_bytes(b"x")
            dest = root / "copy"
            manager.import_directory(root, "PASCAL-S", dest, copy=True)
            self.assertTrue((dest / "images/1.jpg").is_file())
            self.assertTrue((dest / "ground_truth/1.png").is_file())
            self.assertTrue((dest / "fixations/pascalFix.mat").is_file())

    def test_berkeley_paths(self):
        mapped = manager.member_path("BSDS500", "BSR/BSDS500/data/groundTruth/val/12003.mat")
        self.assertEqual(mapped, Path("ground_truth/val/12003.mat"))
        self.assertIsNone(manager.member_path("BSDS500", "BSR/bin/tool"))


if __name__ == "__main__":
    unittest.main()

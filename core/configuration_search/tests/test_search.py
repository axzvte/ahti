import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from search import METADATA, profiles, read, report
from unit_policy import select, with_units


class SearchTests(unittest.TestCase):
    def test_all_configs(self):
        catalog = profiles()
        self.assertEqual(len(catalog), 10)
        for name, path in catalog.items():
            with self.subTest(name=name):
                before = read(path)["baseline"]
                result = report(path, None)
                self.assertEqual([i["node"] for i in before], [i["node"] for i in result["baseline"]])
                for a, b in zip(before, result["baseline"]):
                    if a["unit"] == "exact":
                        self.assertEqual(a, b)
                for row in result["changes"]:
                    self.assertLessEqual(row["wce_after"], row["wce_before"])
                    self.assertLessEqual(row["unit_area_after_um2"], row["unit_area_before_um2"])

    def test_tighten_bound(self):
        result = report(profiles()["fir7"], 1)
        self.assertEqual([r["unit"] for r in result["baseline"]], ["5QC"] * 3)

    def test_infeasible(self):
        with self.assertRaisesRegex(ValueError, "No approximate unit"):
            report(profiles()["fir7"], 0)

    def test_missing_area(self):
        areas = read(METADATA / "nangate45_unit_costs.json")
        del areas["unit_area_um2"]["5QC"]
        with self.assertRaises(ValueError):
            select(read(profiles()["fir7"]), read(METADATA / "unit_error_bounds.json")["units"], areas)

    def test_copy_and_protection(self):
        source = {"baseline": [{"node": 0, "unit": "exact"}, {"node": 1, "unit": "5TE"}]}
        change = {"node": 1, "unit": "5QC"}
        units = {"5TE", "5QC"}
        result = with_units(source, [change], units)
        self.assertEqual(source["baseline"][1]["unit"], "5TE")
        self.assertEqual(result["baseline"][1]["unit"], "5QC")
        for invalid in [[dict(change, node=0)], [change, change]]:
            with self.assertRaises(ValueError):
                with_units(source, invalid, units)

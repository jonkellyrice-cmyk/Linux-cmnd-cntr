import csv
import io
import json
import unittest

from lcc.core.export import render, to_csv, to_json, to_markdown
from lcc.core.model import Gauge, KeyValue, Result, Status, Table

RESULT = Result(Status.WARNING, "One drive is nearly full.",
                (Table("Drives", ("Name", "Note"), (("sda", "a|b"), ("=cmd|' /C calc'!A0", "-1+1"))),
                 KeyValue("About", (("Kernel", "6.9"),)),
                 Gauge("Memory", "3.2 of 16 GB", 0.2)),
                technical="lsblk --json")


class Export(unittest.TestCase):
    def test_markdown(self):
        md = to_markdown("Show Drives", RESULT, "2026-12-18 10:00:00")
        self.assertIn("# Show Drives", md)
        self.assertIn("**Warning:** One drive is nearly full.", md)
        self.assertIn("| sda | a\\|b |", md)  # pipes escaped so the table stays intact
        self.assertIn("- **Kernel:** 6.9", md)
        self.assertIn("3.2 of 16 GB (20%)", md)
        self.assertIn("lsblk --json", md)

    def test_json_is_structured(self):
        doc = json.loads(to_json("Show Drives", RESULT, "t"))
        self.assertEqual(doc["status"], "warning")
        self.assertEqual(doc["sections"][0]["rows"][0], {"Name": "sda", "Note": "a|b"})
        self.assertEqual(doc["sections"][1]["values"], {"Kernel": "6.9"})
        self.assertEqual(doc["sections"][2]["fraction"], 0.2)

    def test_csv_neutralises_spreadsheet_formulas(self):
        rows = list(csv.reader(io.StringIO(to_csv("Show Drives", RESULT))))
        cells = [c for row in rows for c in row]
        self.assertIn("'=cmd|' /C calc'!A0", cells)
        self.assertIn("'-1+1", cells)
        self.assertIn("sda", cells)
        self.assertFalse(any(c[:1] in "=+-@" for c in cells if c))

    def test_unknown_format(self):
        with self.assertRaises(ValueError):
            render("html", "x", RESULT)

    def test_empty_result(self):
        self.assertIn("Nothing", render("markdown", "x", Result(Status.OK, "Nothing found.")))


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import csv
import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import adapt_greenhouse
import analyze_workforce
import render_report
import table_io


class TableIoTest(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def workbook(self, rows: list[list], *extra_sheets: str) -> Path:
        book = Workbook()
        book.active.title = "Data"
        for row in rows:
            book.active.append(row)
        for name in extra_sheets:
            book.create_sheet(name)
        path = self.root / "input.xlsx"
        book.save(path)
        return path

    def test_xlsx_with_real_date_cells_matches_csv(self) -> None:
        with (ROOT / "examples" / "workforce" / "employee-spells.csv").open(encoding="utf-8", newline="") as handle:
            rows = list(csv.reader(handle))
        typed = [rows[0]] + [
            [row[0], *(dt.datetime.fromisoformat(value) if value else None for value in row[1:3]), *row[3:6], float(row[6])]
            for row in rows[1:]
        ]
        settings = analyze_workforce.load_json_yaml(ROOT / "configs" / "workforce.example.yaml")
        output = self.root / "output"
        analyze_workforce.analyze(self.workbook(typed), settings, output)
        for expected in (ROOT / "examples" / "workforce" / "output").glob("*.csv"):
            self.assertEqual((output / expected.name).read_bytes(), expected.read_bytes(), expected.name)

    def test_xlsx_cells_and_sheet_choice(self) -> None:
        path = self.workbook([["Application ID", "Stage Name", "Stage Entered At"], [1001, "初筛", dt.datetime(2026, 1, 5, 9, 30)]], "Notes")
        with self.assertRaisesRegex(ValueError, "Choose one with --sheet: Data, Notes"):
            table_io.read_rows(path)
        output = self.root / "events.csv"
        adapt_greenhouse.adapt(path, output, {}, sheet="Data")
        row = table_io.read_rows(output)[1][0]
        self.assertEqual((row["application_id"], row["stage"], row["stage_entered_at"]), ("1001", "初筛", "2026-01-05 09:30:00"))

        path.write_bytes(b"not a workbook")
        with self.assertRaisesRegex(ValueError, "cannot be opened as XLSX"):
            table_io.read_rows(path)

    def test_only_non_english_output_gets_the_excel_marker(self) -> None:
        path = self.root / "out.csv"
        table_io.write_csv(path, ["team"], [{"team": "Sales"}])
        self.assertEqual(path.read_bytes(), b"team\nSales\n")
        table_io.write_csv(path, ["team"], [{"team": "销售部"}])
        self.assertTrue(path.read_bytes().startswith(b"\xef\xbb\xbf"))
        self.assertEqual(render_report.read_csv(path), [{"team": "销售部"}])

    def test_rows_wider_than_the_header_are_refused(self) -> None:
        path = self.root / "wide.csv"
        path.write_text("a,b\n1,2,,\n", encoding="utf-8")
        self.assertEqual(table_io.read_rows(path)[1], [{"a": "1", "b": "2"}])
        path.write_text("a,b\n1,2,3\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "more cells than the header"):
            table_io.read_rows(path)


if __name__ == "__main__":
    unittest.main()

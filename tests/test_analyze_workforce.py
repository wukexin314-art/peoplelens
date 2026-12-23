from __future__ import annotations

import csv
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
SPEC = importlib.util.spec_from_file_location("analyze_workforce", ROOT / "scripts" / "analyze_workforce.py")
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class WorkforceTest(unittest.TestCase):
    @staticmethod
    def read_rows(path: Path) -> list[dict[str, str]]:
        with path.open(newline="", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))

    def run_text(self, text: str, encoding: str = "utf-8", **overrides) -> str:
        settings = MODULE.load_json_yaml(ROOT / "configs" / "workforce.example.yaml") | overrides
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "workforce.csv"
            source.write_bytes(text.encode(encoding))
            output = Path(directory) / "output"
            MODULE.analyze(source, settings, output)
            return "".join((output / name).read_text(encoding="utf-8") for name in ("analysis_summary.md", "segment_summary.csv"))

    def test_slash_dates_need_an_order_when_ambiguous(self) -> None:
        self.assertEqual(MODULE.parse_date("2026/1/5 9:30"), MODULE.dt.date(2026, 1, 5))
        self.assertIsNone(MODULE.parse_date("01/05/2026"))
        self.assertEqual(MODULE.parse_date("01/05/2026", "month_first"), MODULE.dt.date(2026, 1, 5))
        self.assertEqual(MODULE.parse_date("01/05/2026 2:15 PM", "day_first"), MODULE.dt.date(2026, 5, 1))

        header = "employee_id,hire_date,separation_date,separation_type,business_unit,employment_type,fte\n"
        mixed = header + "E1,2025-01-01,,,A,Regular,1\nE2,01/05/2025,,,A,Regular,1\n"
        self.assertIn("Warning: 1 of 2 source rows (50%) were excluded", self.run_text(mixed))
        self.assertNotIn("Warning", self.run_text(mixed, date_order="month_first"))
        with self.assertRaisesRegex(ValueError, "date_order must be"):
            self.run_text(mixed, date_order="us")

    def test_gbk_is_read_and_other_encodings_are_refused(self) -> None:
        header = "employee_id,hire_date,separation_date,separation_type,business_unit,employment_type,fte\n"
        rows = "".join(f"E{n},2025-01-01,,,{{}},Regular,1\n" for n in range(6))
        self.assertIn("销售部", self.run_text(header + rows.format(*["销售部"] * 6), "gbk"))
        with self.assertRaisesRegex(ValueError, "not UTF-8 or GBK"):
            self.run_text(header + rows.format(*["Müller"] * 6), "cp1252")

    def test_workforce_metrics_and_mature_cohort(self) -> None:
        settings = MODULE.load_json_yaml(ROOT / "configs" / "workforce.example.yaml")
        settings["minimum_cell_size"] = 1
        rows = [
            ["E1", "2025-01-01", "", "", "A", "Regular", "1"],
            ["E2", "2025-01-01", "2026-02-01", "Resignation", "A", "Regular", "1"],
            ["E3", "2025-01-01", "", "", "B", "Part Time", "0.5"],
            ["E4", "2026-01-01", "2026-01-20", "Termination", "A", "Regular", "1"],
            ["E5", "2026-03-01", "", "", "B", "Regular", "1"],
        ]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "workforce.csv"
            with source.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(["employee_id", "hire_date", "separation_date", "separation_type", "business_unit", "employment_type", "fte"])
                writer.writerows(rows)
            output = root / "output"
            MODULE.analyze(source, settings, output)
            metrics = {row["metric_name"]: row for row in self.read_rows(output / "workforce_metrics.csv")}
            cohort = self.read_rows(output / "cohort_summary.csv")[0]
            separation_types = self.read_rows(output / "separation_summary.csv")
            rendered = " ".join(path.read_text(encoding="utf-8") for path in output.iterdir() if path.suffix in {".csv", ".md", ".json"})

        self.assertEqual(metrics["opening_headcount"]["value"], "3")
        self.assertEqual(metrics["closing_headcount"]["value"], "3")
        self.assertEqual(metrics["period_hires"]["value"], "2")
        self.assertEqual(metrics["period_separations"]["value"], "2")
        self.assertEqual(metrics["turnover_rate"]["value"], "0.6667")
        self.assertEqual(metrics["closing_fte"]["value"], "2.50")
        self.assertEqual(cohort["mature_hires"], "1")
        self.assertEqual(cohort["early_attrition_rate"], "1.0000")
        self.assertTrue(all(row["suppressed"] == "false" for row in separation_types))
        self.assertNotIn("E1", rendered)

    def test_hidden_segment_cannot_be_recovered_by_subtraction(self) -> None:
        fields = ("opening", "hires")
        def group(opening, hires, reason=""):
            return {"opening": opening, "hires": hires, "suppression_reason": reason}

        # An empty group must not count as cover for the small one.
        groups = [group(50, 0), group(0, 0), group(3, 0, "small_cell")]
        MODULE.hide_recoverable_groups(groups, fields, 5)
        self.assertEqual([row["suppression_reason"] for row in groups], ["complementary", "", "small_cell"])

        # Two small cells that still sum below the minimum need more cover.
        groups = [group(50, 0), group(20, 0), group(1, 0, "small_cell"), group(2, 0, "small_cell")]
        MODULE.hide_recoverable_groups(groups, fields, 5)
        self.assertEqual([row["suppression_reason"] for row in groups], ["", "complementary", "small_cell", "small_cell"])

        # A small public total must not hide every group.
        groups = [group(50, 0), group(20, 0), group(30, 2, "small_cell")]
        MODULE.hide_recoverable_groups(groups, fields, 5)
        self.assertEqual([row["suppression_reason"] for row in groups], ["", "complementary", "small_cell"])

    def test_example_hides_composition_everywhere_and_flags_small_samples(self) -> None:
        settings = MODULE.load_json_yaml(ROOT / "configs" / "workforce.example.yaml")
        settings["involuntary_separation_values"] = []
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            MODULE.analyze(ROOT / "examples" / "workforce" / "employee-spells.csv", settings, output)
            metrics = {row["metric_name"]: row for row in self.read_rows(output / "workforce_metrics.csv")}
            quality = {row["check"]: row["count"] for row in self.read_rows(output / "data_quality.csv")}
            summary = (output / "analysis_summary.md").read_text(encoding="utf-8")
        for name in ("voluntary_turnover_rate", "involuntary_turnover_rate"):
            row = metrics[name]
            self.assertEqual((row["value"], row["numerator"], row["denominator"], row["suppressed"]), ("", "", "", "true"))
        self.assertEqual(metrics["turnover_rate"]["suppressed"], "false")
        self.assertEqual(quality["unclassified_separations"], "")
        self.assertIn("fewer than 30 employees on average", summary)
        self.assertIn("fewer than 30 mature hires", summary)

    def test_small_separation_types_do_not_hide_safe_class_totals(self) -> None:
        def run(**counts: int) -> tuple[dict, dict, str]:
            settings = MODULE.load_json_yaml(ROOT / "configs" / "workforce.example.yaml")
            settings["segments"] = []
            settings["columns"] = {"employee_id": "id", "hire_date": "hired", "separation_date": "left", "separation_type": "type"}
            settings["voluntary_separation_values"] = ["Resignation", "Retirement", "Relocation"]
            settings["involuntary_separation_values"] = ["Termination", "Layoff"]
            rows = [[f"S{index}", "2025-01-01", "", ""] for index in range(100)]
            for kind, count in counts.items():
                rows += [[f"{kind}{index}", "2025-01-01", "2026-02-01", kind] for index in range(count)]
            with tempfile.TemporaryDirectory() as directory:
                source = Path(directory) / "spells.csv"
                with source.open("w", newline="", encoding="utf-8") as handle:
                    csv.writer(handle).writerows([["id", "hired", "left", "type"], *rows])
                output = Path(directory) / "output"
                MODULE.analyze(source, settings, output)
                metrics = {row["metric_name"]: row["numerator"] for row in self.read_rows(output / "workforce_metrics.csv")}
                types = {row["separation_type"]: row["separation_count"] for row in self.read_rows(output / "separation_summary.csv")}
                quality = {row["check"]: row["count"] for row in self.read_rows(output / "data_quality.csv")}
            return metrics, types, quality["unclassified_separations"]

        # Relocation is small, but both class totals are safe; Retirement covers it within the voluntary total.
        metrics, types, unclassified = run(Resignation=20, Retirement=8, Relocation=2, Termination=9, Layoff=6)
        self.assertEqual((metrics["voluntary_turnover_rate"], metrics["involuntary_turnover_rate"], unclassified), ("30", "15", "0"))
        self.assertEqual(types, {"Resignation": "20", "Retirement": "", "Relocation": "", "Termination": "9", "Layoff": "6"})

        # A small unclassified group hides the involuntary total too, otherwise it could be subtracted.
        metrics, types, unclassified = run(Resignation=30, Termination=9, Layoff=6, Correction=2)
        self.assertEqual((metrics["voluntary_turnover_rate"], metrics["involuntary_turnover_rate"], unclassified), ("30", "", ""))
        self.assertEqual(types, {"Resignation": "30", "Termination": "9", "Layoff": "", "Correction": ""})

    def run_spells(self, rows: list[list[str]], **columns: str) -> tuple[dict, dict]:
        settings = MODULE.load_json_yaml(ROOT / "configs" / "workforce.example.yaml")
        settings["segments"] = []
        settings["columns"] = {"employee_id": "id", "hire_date": "hired", "separation_date": "left", **columns}
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "spells.csv"
            with source.open("w", newline="", encoding="utf-8") as handle:
                csv.writer(handle).writerows([["id", "hired", "left", "snapshot"], *rows])
            output = Path(directory) / "output"
            MODULE.analyze(source, settings, output)
            metrics = {row["metric_name"]: row["value"] for row in self.read_rows(output / "workforce_metrics.csv")}
            quality = {row["check"]: row["count"] for row in self.read_rows(output / "data_quality.csv")}
        return metrics, quality

    def test_dates_with_a_time_part_are_accepted(self) -> None:
        metrics, quality = self.run_spells([
            ["E1", "2025-01-01T00:00:00.000", "2026-02-01T00:00:00.000", ""],
            ["E2", "2025-01-01 00:00:00", "", ""],
            ["E3", "2025-12-31T23:30:00-05:00", "", ""],
        ])
        self.assertEqual(quality["invalid_hire_date"], "0")
        self.assertEqual((metrics["opening_headcount"], metrics["period_separations"]), ("3", "1"))

    def test_repeated_spells_keep_the_latest_information(self) -> None:
        # The separation is only filled in on a later row, and row order must not matter.
        rows = [["E1", "2025-01-01", "", "2025-12-31"], ["E1", "2025-01-01", "2026-02-01", "2026-03-31"], ["E2", "2025-01-01", "", "2026-03-31"]]
        for ordered in (rows, rows[::-1]):
            metrics, quality = self.run_spells(ordered)
            self.assertEqual((metrics["period_separations"], metrics["closing_headcount"]), ("1", "1"))
            self.assertEqual(quality["conflicting_separation_dates"], "1")
        # With snapshot dates the newest row wins, even when a separation was withdrawn.
        withdrawn = [["E1", "2025-01-01", "2026-02-01", "2025-12-31"], ["E1", "2025-01-01", "", "2026-03-31"]]
        for ordered in (withdrawn, withdrawn[::-1]):
            metrics, quality = self.run_spells(ordered, snapshot_date="snapshot")
            self.assertEqual((metrics["period_separations"], metrics["closing_headcount"]), ("0", "1"))
            self.assertEqual(quality["conflicting_separation_dates"], "0")

    def test_active_status_with_a_past_separation_is_flagged(self) -> None:
        check = "active_status_with_past_separation"
        rows = [
            ["id", "hired", "left", "snapshot", "status"],
            ["E1", "2025-01-01", "2026-02-01", "2026-03-31", "active"],
            ["E2", "2025-01-01", "2026-02-01", "2026-03-31", "Terminated"],
            ["E3", "2025-01-01", "", "2026-03-31", "Active"],
            ["E4", "2025-01-01", "2026-03-01", "2026-01-31", "Active"],  # left after this snapshot
        ]
        settings = MODULE.load_json_yaml(ROOT / "configs" / "workforce.example.yaml")
        settings["segments"] = []
        settings["columns"] = {"employee_id": "id", "hire_date": "hired", "separation_date": "left", "snapshot_date": "snapshot", "employment_status": "status"}
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "spells.csv"
            with source.open("w", newline="", encoding="utf-8") as handle:
                csv.writer(handle).writerows(rows)
            with self.assertRaisesRegex(ValueError, "active_status_values"):
                MODULE.analyze(source, settings, Path(directory) / "unset")
            MODULE.analyze(source, dict(settings, active_status_values=["Active"]), Path(directory) / "output")
            quality = {row["check"]: row["count"] for row in self.read_rows(Path(directory) / "output" / "data_quality.csv")}
        self.assertEqual(quality[check], "1")
        self.assertNotIn(check, self.run_spells([["E1", "2025-01-01", "", ""]])[1])

    def test_all_rows_excluded_is_an_error(self) -> None:
        with self.assertRaisesRegex(ValueError, "No valid employment spells in 1 source rows .invalid_hire_date: 1."):
            self.run_spells([["E1", "01/02/2025", "", ""]])

    def test_invalid_input_leaves_no_outputs(self) -> None:
        settings = MODULE.load_json_yaml(ROOT / "configs" / "workforce.example.yaml")
        settings["period_end"] = "2027-01-01"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "workforce.csv"
            source.write_text(
                "employee_id,hire_date,separation_date,separation_type,business_unit,employment_type,fte\n"
                "E1,2026-01-01,,,A,Regular,1\n",
                encoding="utf-8",
            )
            output = root / "output"
            with self.assertRaisesRegex(ValueError, "period_end cannot be after"):
                MODULE.analyze(source, settings, output)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()

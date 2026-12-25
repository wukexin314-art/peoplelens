from __future__ import annotations

import csv
import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ADAPTER = load("adapt_greenhouse")
REPORT = load("render_report")


class CliAdapterReportTest(unittest.TestCase):
    def test_greenhouse_adapter_and_funnel_report(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "greenhouse.csv"
            with source.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=[
                        "Application ID",
                        "Candidate ID",
                        "Requisition ID",
                        "Department Name",
                        "Application Source Name",
                        "Recruiter Name",
                        "Application Stage Name",
                        "Application Stage Entered At",
                        "Application Stage Exited At",
                    ],
                )
                writer.writeheader()
                writer.writerow(
                    {
                        "Application ID": "A1",
                        "Candidate ID": "C1",
                        "Requisition ID": "R1",
                        "Department Name": "Operations",
                        "Application Source Name": "Referral",
                        "Recruiter Name": "Recruiter A",
                        "Application Stage Name": "Application Review",
                        "Application Stage Entered At": "2026-01-01",
                        "Application Stage Exited At": "2026-01-02",
                    }
                )
            adapted = root / "canonical.csv"
            manifest = ADAPTER.adapt(source, adapted, {})
            with adapted.open(newline="", encoding="utf-8") as handle:
                row = next(csv.DictReader(handle))
            report = root / "report.html"
            REPORT.render(ROOT / "examples" / "recruiting-funnel" / "output", report)
            document = report.read_text(encoding="utf-8")

        self.assertEqual(manifest["output_rows"], 1)
        self.assertEqual(row["stage"], "Application Review")
        self.assertEqual(row["source"], "Referral")
        self.assertIn("Recruiting funnel", document)
        self.assertIn("Decision snapshot", document)
        self.assertIn("Candidate journey", document)
        self.assertIn("Quality gate", document)
        self.assertIn("Protected", document)
        self.assertIn("n=6, directional", document)
        self.assertIn("Interviewed · 6.00 days", document)
        self.assertIn("Wait to start", document)
        self.assertNotIn("<script", document)

    def adapt_rows(self, rows: list[list[str]], overrides: dict[str, str] | None = None) -> tuple[dict, list[dict]]:
        with tempfile.TemporaryDirectory() as directory:
            source, output = Path(directory) / "export.csv", Path(directory) / "canonical.csv"
            with source.open("w", newline="", encoding="utf-8") as handle:
                csv.writer(handle).writerows(rows)
            manifest = ADAPTER.adapt(source, output, overrides or {})
            with output.open(newline="", encoding="utf-8") as handle:
                return manifest, list(csv.DictReader(handle))

    def test_greenhouse_official_names_and_rejections(self) -> None:
        header = ["Application ID", "Stage name", "Application stage entered at", "Application stage exited at", "Application rejected at", "Source public name", "Recruiter full name", "Job requisition number"]
        manifest, rows = self.adapt_rows([
            header,
            ["A1", "Application Review", "2026-01-01 09:00:00", "2026-01-03 09:00:00", "2026-01-08 09:00:00", "Referral", "Recruiter A", "R1"],
            ["A1", "Phone Screen", "2026-01-03 09:00:00", "", "2026-01-08 09:00:00", "Referral", "Recruiter A", "R1"],
            ["A2", "Application Review", "2026-01-02 09:00:00", "", "", "Agency", "Recruiter B", "R2"],
        ])
        self.assertEqual((manifest["source_rows"], manifest["output_rows"], manifest["rejection_rows_added"], manifest["warnings"]), (3, 4, 1, []))
        self.assertEqual((rows[0]["source"], rows[0]["recruiter"], rows[0]["requisition_id"]), ("Referral", "Recruiter A", "R1"))
        self.assertEqual([(row["application_id"], row["stage_entered_at"]) for row in rows if row["stage"] == "Rejected"], [("A1", "2026-01-08 09:00:00")])

    def test_greenhouse_warns_without_rejection_data(self) -> None:
        rows = [["Application ID", "Stage name", "Application stage entered at", "Declined"], ["A1", "Phone Screen", "2026-01-01", "2026-01-05"]]
        self.assertIn("Application rejected at", self.adapt_rows(rows)[0]["warnings"][0])
        manifest, _ = self.adapt_rows(rows, {"rejected_at": "Declined"})
        self.assertEqual((manifest["warnings"], manifest["rejection_rows_added"]), ([], 1))

    def test_report_only_labels_acceptance_as_wait_to_start(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fields = ["stage", "reached_applications", "later_stage_conversion_rate", "median_time_in_stage_days"]
            with (root / "funnel_summary.csv").open("w", newline="", encoding="utf-8") as handle:
                csv.writer(handle).writerows([fields, ["applied", 90, "0.6", 1], ["client_interview", 50, "0.5", 9], ["hired", 25, "", ""]])
            _, _, _, content = REPORT.render_funnel(root)
        self.assertNotIn("Wait to start", content)
        self.assertIn("Client Interview · 9 days", content)

    def test_partly_protected_turnover_keeps_the_safe_rate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with (root / "workforce_metrics.csv").open("w", newline="", encoding="utf-8") as handle:
                csv.writer(handle).writerows([
                    ["metric_name", "value", "numerator", "denominator", "suppressed"],
                    ["turnover_rate", "0.2", 20, 100, "false"],
                    ["voluntary_turnover_rate", "0.15", 15, 100, "false"],
                    ["involuntary_turnover_rate", "", "", "", "true"],
                ])
            _, _, _, content = REPORT.render_workforce(root)
        self.assertIn("<span>Voluntary</span><strong>15.0%</strong>", content)
        self.assertIn("<span>Involuntary</span><strong>Protected</strong>", content)

    def test_stage_outcomes_cannot_be_reconstructed_from_stage_totals(self) -> None:
        rows = [
            {"stage": "screened", "outcome": "rejected", "application_count": "7"},
            {"stage": "screened", "outcome": "candidate_withdrew", "application_count": "2"},
            {"stage": "assessed", "outcome": "rejected", "application_count": "1"},
            {"stage": "offered", "outcome": "offer_declined", "application_count": "6"},
        ]
        result = REPORT.protected_outcomes(rows, 5)

        self.assertEqual(
            [(row["stage"], row["outcome"], row["application_count"]) for row in result],
            [("screened", "detail protected", ""), ("assessed", "detail protected", ""), ("offered", "offer_declined", "6")],
        )

    def test_workforce_report_is_rich_and_privacy_aware(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "workforce-report.html"
            REPORT.render(ROOT / "examples" / "workforce" / "output", report)
            document = report.read_text(encoding="utf-8")

        self.assertIn("Workforce movement", document)
        self.assertIn("Cohort retention", document)
        self.assertIn("Breakdown protected", document)
        self.assertNotIn("23.5%", document)
        self.assertIn("Approximate average headcount · n=8.5, directional", document)
        self.assertIn("Mature hire cohort · n=2, directional", document)
        self.assertNotIn("<script", document)

    def test_opm_report_renders_the_reference_run(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "opm-report.html"
            REPORT.render(ROOT / "examples" / "public-data-validation" / "opm-workforce-flow" / "expected", report)
            document = report.read_text(encoding="utf-8")

        self.assertIn("Federal workforce flow", document)
        self.assertIn("Accessions exceeded separations by <b>8,018</b> personnel actions", document)
        self.assertIn("not headcount growth or turnover", document)
        self.assertIn("<strong>50.4%</strong><small>NEW HIRE - COMPETITIVE SERVICE APPOINTMENT</small>", document)
        self.assertIn("53 of 88 groups are protected and not listed", document)
        self.assertNotIn("AFRICAN DEVELOPMENT FOUNDATION", document)
        self.assertIn("5 checks completed with no errors or warnings", document)
        self.assertNotIn("<script", document)

    def test_opm_report_hides_small_months_and_protected_counts(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            files = {
                "monthly_flow.csv": [
                    ["effective_month", "accessions", "separations", "net_action_flow"],
                    ["2026-05", 41, 3, 38],
                    ["2026-06", 47, 58, -11],
                    ["2026-07", 900, 700, 200],
                ],
                "category_summary.csv": [
                    ["event_type", "category", "action_count", "share_of_event_type", "suppressed", "suppression_reason", "minimum_cell_size"],
                    ["accessions", "NEW HIRE", "", "", "true", "small_cell", 5],
                ],
                "data_quality.csv": [["severity", "check", "count", "detail"], ["warning", "blank_category", "", "Protected."]],
            }
            for name, rows in files.items():
                with (root / name).open("w", newline="", encoding="utf-8") as handle:
                    csv.writer(handle).writerows(rows)
            months = REPORT.protected_months(REPORT.read_csv(root / "monthly_flow.csv"), 5)
            _, _, _, content = REPORT.render_opm(root)

        # May is small; June is hidden too, because the period total minus June and July would give May.
        self.assertEqual([row["suppressed"] for row in months], ["true", "true", "false"])
        self.assertNotIn("+38", content)
        self.assertNotIn("-11", content)
        self.assertIn('aria-label="2026-05 separations: Protected"', content)
        self.assertIn('aria-label="NEW HIRE: Protected"', content)
        self.assertIn("Review advised", content)

    def test_gbk_exports_are_read_by_adapter_and_profiler(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "greenhouse.csv"
            source.write_bytes("Application ID,Stage Name,Stage Entered At,Department\n1,初筛,2026/1/5,销售部\n".encode("gbk"))
            output = Path(directory) / "events.csv"
            ADAPTER.adapt(source, output, {})
            self.assertIn("销售部", output.read_text(encoding="utf-8"))
            rows, delimiter = load("profile_hr_data").read_delimited(source, None)
            self.assertEqual((rows[1][1], delimiter), ("初筛", ","))

    def test_unified_cli_help(self) -> None:
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "peoplelens.py"), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("adapt-greenhouse", result.stdout)
        self.assertIn("workforce", result.stdout)


if __name__ == "__main__":
    unittest.main()

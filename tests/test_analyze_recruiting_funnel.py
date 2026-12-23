from __future__ import annotations

import csv
import importlib.util
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
SPEC = importlib.util.spec_from_file_location(
    "analyze_recruiting_funnel", ROOT / "scripts" / "analyze_recruiting_funnel.py"
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class RecruitingFunnelTest(unittest.TestCase):
    def settings(self) -> dict:
        return MODULE.merge_settings(
            MODULE.load_json_yaml(ROOT / "configs" / "recruiting-funnel.example.yaml"),
            MODULE.load_json_yaml(
                ROOT / "configs" / "mappings" / "canonical-event-history.yaml"
            ),
        )

    def run_rows(self, rows: list[dict[str, str]], settings: dict) -> tuple[dict, Path]:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        input_path = root / "input.csv"
        fieldnames = [
            "application_id",
            "stage",
            "stage_entered_at",
            "stage_exited_at",
            "stage_outcome",
            "business_unit",
            "source",
        ]
        with input_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
        output = root / "output"
        return MODULE.analyze(input_path, settings, output), output

    @staticmethod
    def read_rows(path: Path) -> list[dict[str, str]]:
        with path.open(newline="", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))

    def test_unreadable_dates_stop_the_run_unless_an_order_is_set(self) -> None:
        rows = [
            {"application_id": "A1", "stage": "Applied", "stage_entered_at": "01/05/2026 9:30 AM", "stage_exited_at": "01/13/2026 9:30 AM"},
            {"application_id": "A1", "stage": "Screened", "stage_entered_at": "01/13/2026 9:30 AM"},
        ]
        with self.assertRaisesRegex(ValueError, r"No usable stage events in 2 source rows \(invalid_stage_entered_at: 2\)"):
            self.run_rows(rows, self.settings())
        manifest, output = self.run_rows(rows, self.settings() | {"date_order": "month_first"})
        self.assertEqual(manifest["valid_event_rows"], 2)
        self.assertEqual(self.read_rows(output / "funnel_summary.csv")[0]["median_time_in_stage_days"], "8.00")

        rows[1]["stage_entered_at"] = "2026/1/13"
        _, output = self.run_rows(rows, self.settings())
        self.assertIn("Warning: 1 of 2 source rows (50%)", (output / "analysis_summary.md").read_text(encoding="utf-8"))
        self.assertEqual(MODULE.parse_as_of_datetime("2026/3/1").hour, 23)

        rows[0].update(stage_entered_at="2026/1/5", stage_exited_at="2026/1/13", stage="Request received")
        _, output = self.run_rows(rows, self.settings())
        summary = (output / "analysis_summary.md").read_text(encoding="utf-8")
        self.assertNotIn("Warning", summary)
        self.assertIn("Rows with an unmapped status: 1.", summary)

    def test_synthetic_example(self) -> None:
        settings = self.settings()
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            manifest = MODULE.analyze(
                ROOT / "examples" / "recruiting-funnel" / "applications.csv",
                settings,
                output,
            )
            self.assertEqual(manifest["distinct_applications"], 12)
            self.assertEqual(manifest["mature_cohort_applications"], 12)

            funnel = {
                row["stage"]: row
                for row in self.read_rows(output / "funnel_summary.csv")
            }
            self.assertEqual(funnel["applied"]["reached_applications"], "12")
            self.assertEqual(funnel["started"]["reached_applications"], "4")
            self.assertEqual(funnel["offered"]["adjacent_conversion_rate"], "0.6667")
            summary = (output / "analysis_summary.md").read_text(encoding="utf-8")
            self.assertIn("(n=6). Treat this as directional", summary)

            quality = self.read_rows(output / "data_quality.csv")
            self.assertFalse(
                any(int(row["count"]) for row in quality if row["severity"] == "error")
            )
            segments = self.read_rows(output / "segment_summary.csv")
            self.assertTrue(all(row["suppressed"] == "true" for row in segments))
            self.assertTrue(all(row["application_count"] == "" for row in segments))
            for name, detail in (("stage_outcomes.csv", "outcome"), ("backlog_aging.csv", "age_band")):
                rows = self.read_rows(output / name)
                self.assertTrue(rows)
                self.assertTrue(all(row[detail] == "detail protected" and row["application_count"] == "" for row in rows))

    def test_stage_detail_suppression_hides_whole_stage(self) -> None:
        rows = [
            {"stage": "screened", "outcome": "rejected", "application_count": 7},
            {"stage": "screened", "outcome": "candidate_withdrew", "application_count": 2},
            {"stage": "offered", "outcome": "offer_declined", "application_count": 6},
        ]
        result = MODULE.protect_stage_detail(rows, "outcome", 5)
        self.assertEqual(
            [(row["stage"], row["outcome"], row["application_count"], row["suppressed"]) for row in result],
            [("screened", "detail protected", "", "true"), ("offered", "offer_declined", 6, "false")],
        )

    def test_conversion_uses_same_applications_and_reports_mapping_gaps(self) -> None:
        settings = self.settings()
        settings["cohort"] = {"minimum_followup_days": 0}
        rows = [
            {"application_id": "A1", "stage": "Applied", "stage_entered_at": "2026-01-01", "stage_exited_at": "2026-01-02"},
            {"application_id": "A1", "stage": "Screened", "stage_entered_at": "2026-01-02"},
            {"application_id": "A2", "stage": "Applied", "stage_entered_at": "2026-01-03"},
            {"application_id": "B1", "stage": "Screened", "stage_entered_at": "2026-01-04"},
            {"application_id": "U1", "stage": "Phone Screen", "stage_entered_at": "2026-01-05"},
            {"application_id": "F1", "stage": "Applied", "stage_entered_at": "2026-04-01"},
        ]
        _, output = self.run_rows(rows, settings)

        funnel = {
            row["stage"]: row
            for row in self.read_rows(output / "funnel_summary.csv")
        }
        self.assertEqual(funnel["applied"]["reached_applications"], "2")
        self.assertEqual(funnel["applied"]["adjacent_conversion_rate"], "0.5000")
        quality = {
            row["check"]: int(row["count"])
            for row in self.read_rows(output / "data_quality.csv")
        }
        self.assertEqual(quality["missing_first_stage"], 1)
        self.assertEqual(quality["unknown_stage"], 1)
        self.assertEqual(quality["future_stage_entered_at"], 1)
        mappings = self.read_rows(output / "mapping_report.csv")
        phone_screen = next(
            row for row in mappings if row["source_value"] == "Phone Screen"
        )
        self.assertEqual(phone_screen["status"], "unmapped")
        self.assertEqual(phone_screen["event_count"], "1")

    def test_timezone_duration_and_exited_stage_is_not_backlog(self) -> None:
        settings = self.settings()
        settings["as_of_date"] = "2026-01-31"
        settings["cohort"] = {"minimum_followup_days": 0}
        rows = [
            {
                "application_id": "A1",
                "stage": "Applied",
                "stage_entered_at": "2026-01-01T23:00:00-05:00",
                "stage_exited_at": "2026-01-02T05:00:00Z",
            }
        ]
        _, output = self.run_rows(rows, settings)
        funnel = {
            row["stage"]: row
            for row in self.read_rows(output / "funnel_summary.csv")
        }
        self.assertEqual(funnel["applied"]["median_time_in_stage_days"], "0.04")
        self.assertEqual(funnel["applied"]["active_backlog"], "0")
        quality = {
            row["check"]: int(row["count"])
            for row in self.read_rows(output / "data_quality.csv")
        }
        self.assertEqual(quality["exited_without_next_stage"], 1)
        self.assertIsNone(MODULE.parse_datetime("03/04/2026"))

    def test_future_exit_is_open_at_as_of_date(self) -> None:
        settings = self.settings()
        settings["cohort"] = {"minimum_followup_days": 0}
        rows = [
            {
                "application_id": "A1",
                "stage": "Applied",
                "stage_entered_at": "2026-01-01",
                "stage_exited_at": "2026-04-01",
                "stage_outcome": "rejected",
            }
        ]
        _, output = self.run_rows(rows, settings)
        funnel = {
            row["stage"]: row
            for row in self.read_rows(output / "funnel_summary.csv")
        }
        self.assertEqual(funnel["applied"]["active_backlog"], "1")
        self.assertEqual(funnel["applied"]["terminal_drop_offs"], "0")
        quality = {
            row["check"]: int(row["count"])
            for row in self.read_rows(output / "data_quality.csv")
        }
        self.assertEqual(quality["stage_exit_after_as_of"], 1)

    def test_small_cell_uses_complementary_suppression(self) -> None:
        settings = self.settings()
        settings["cohort"] = {"minimum_followup_days": 0}
        settings["segments"] = ["source"]
        rows = []
        for index, source in enumerate(["Large A"] * 5 + ["Large B"] * 5 + ["Small"]):
            rows.append(
                {
                    "application_id": f"A{index}",
                    "stage": "Applied",
                    "stage_entered_at": "2026-01-01",
                    "source": source,
                }
            )
        _, output = self.run_rows(rows, settings)
        segments = self.read_rows(output / "segment_summary.csv")
        suppressed = [row for row in segments if row["suppressed"] == "true"]
        self.assertEqual(len(suppressed), 2)
        self.assertEqual(
            {row["suppression_reason"] for row in suppressed},
            {"small_cell", "complementary"},
        )

    def test_hidden_segments_cannot_be_recovered_from_public_totals(self) -> None:
        settings = self.settings()
        settings["cohort"] = {"minimum_followup_days": 0}
        settings["segments"] = ["source"]

        def visible_sources(groups: dict[str, tuple[int, int]]) -> set[str]:
            rows = []
            for source, (applied, started) in groups.items():
                for index in range(applied):
                    row = {"application_id": f"{source}{index}", "stage": "Applied", "stage_entered_at": "2026-01-01", "source": source}
                    rows.append(row)
                    if index < started:
                        rows.append(dict(row, stage="Started", stage_entered_at="2026-01-10"))
            _, output = self.run_rows(rows, settings)
            return {row["value"] for row in self.read_rows(output / "segment_summary.csv") if row["suppressed"] == "false"}

        # Two tiny sources total 3, so a larger one must be hidden with them.
        self.assertEqual(visible_sources({"Big": (50, 0), "Mid": (20, 0), "Tiny1": (1, 0), "Tiny2": (2, 0)}), {"Big"})
        # A source without starts is no cover for one with 2 starts.
        self.assertEqual(visible_sources({"Big": (50, 20), "NoStarts": (10, 0), "FewStarts": (12, 2)}), {"NoStarts"})

    def test_terminal_status_rows_and_inferred_exits(self) -> None:
        def row(application, stage, day):
            stamp = f"2026-01-{day:02d}T09:00:00"
            return {"application_id": application, "stage": stage, "stage_entered_at": stamp, "stage_exited_at": stamp}

        rows = [
            row("A1", "Applied", 1), row("A1", "Screened", 4), row("A1", "Rejected", 10),
            row("A2", "Applied", 1), row("A2", "Screened", 6), row("A2", "Pulled out", 8),
            row("A3", "Applied", 1), row("A3", "Rejected", 3), row("A3", "Screened", 5),
            row("A4", "Applied", 1), row("A4", "Rejected", 2),
        ]
        settings = self.settings()
        settings["cohort"] = {"minimum_followup_days": 0}
        settings["minimum_cell_size"] = 1
        settings["stage_mapping"] = dict(settings["stage_mapping"], **{"Pulled out": "candidate_withdrew"})

        def run(**extra):
            _, output = self.run_rows(rows, dict(settings, **extra))
            funnel = {item["stage"]: item for item in self.read_rows(output / "funnel_summary.csv")}
            quality = {item["check"]: int(item["count"]) for item in self.read_rows(output / "data_quality.csv")}
            outcomes = {(item["stage"], item["outcome"]): item["application_count"] for item in self.read_rows(output / "stage_outcomes.csv")}
            mapping = {item["source_value"]: item["status"] for item in self.read_rows(output / "mapping_report.csv")}
            return funnel, quality, outcomes, mapping, (output / "analysis_summary.md").read_text(encoding="utf-8")

        # Entry equals exit on every row: durations are withheld, never shown as 0.00.
        funnel, quality, outcomes, mapping, summary = run()
        self.assertEqual(outcomes, {("applied", "rejected"): "1", ("screened", "candidate_withdrew"): "1", ("screened", "rejected"): "1"})
        self.assertEqual((mapping["Rejected"], mapping["Pulled out"], mapping["Applied"]), ("terminal", "terminal", "mapped"))
        self.assertEqual(quality["unknown_stage"], 0)
        self.assertEqual(quality["exit_equals_entry"], 7)
        self.assertEqual(funnel["screened"]["median_time_in_stage_days"], "")
        self.assertIn("Time in stage: not reported", summary)

        # A3 was reopened after its rejection, so it is still open in Screened.
        funnel, quality, _, _, _ = run(stage_exit_source="next_event")
        self.assertEqual(quality["exit_equals_entry"], 0)
        self.assertEqual(funnel["applied"]["median_time_in_stage_days"], "2.50")
        self.assertEqual(funnel["screened"]["median_time_in_stage_days"], "4.00")
        self.assertEqual(funnel["screened"]["active_backlog"], "1")

    def test_skipped_stage_does_not_look_like_the_bottleneck(self) -> None:
        def path(application, *stages):
            return [
                {"application_id": application, "stage": stage, "stage_entered_at": f"2026-01-{day:02d}"}
                for day, stage in enumerate(stages, 1)
            ]

        # Three of four screened applications skip Assessment; only one of four interviews leads to an offer.
        rows = [
            *path("A1", "Applied", "Screened", "Assessment", "Interview", "Offer"),
            *path("A2", "Applied", "Screened", "Interview"),
            *path("A3", "Applied", "Screened", "Interview"),
            *path("A4", "Applied", "Screened", "Interview"),
        ]
        settings = self.settings()
        settings["cohort"] = {"minimum_followup_days": 0}
        settings["stage_order"] = ["applied", "screened", "assessed", "interviewed", "offered"]
        settings["started_stage"] = "offered"
        settings["stage_mapping"] = {key: value for key, value in settings["stage_mapping"].items() if value in settings["stage_order"]}
        settings["metrics"] = []
        _, output = self.run_rows(rows, settings)
        funnel = {row["stage"]: row for row in self.read_rows(output / "funnel_summary.csv")}
        self.assertEqual((funnel["screened"]["adjacent_conversion_rate"], funnel["screened"]["later_stage_conversion_rate"]), ("0.2500", "1.0000"))
        self.assertEqual(funnel["offered"]["later_stage_conversion_rate"], "")
        self.assertIn("starts at `interviewed`: 25.0%", (output / "analysis_summary.md").read_text(encoding="utf-8"))

    def test_cohort_window_and_maturity(self) -> None:
        settings = self.settings()
        settings["cohort"] = {
            "start_date": "2026-01-01",
            "end_date": "2026-03-31",
            "minimum_followup_days": 30,
        }
        rows = [
            {"application_id": "A1", "stage": "Applied", "stage_entered_at": "2026-01-01", "stage_exited_at": "2026-01-10"},
            {"application_id": "A1", "stage": "Started", "stage_entered_at": "2026-01-10"},
            {"application_id": "A2", "stage": "Applied", "stage_entered_at": "2026-03-20", "stage_exited_at": "2026-03-25"},
            {"application_id": "A2", "stage": "Started", "stage_entered_at": "2026-03-25"},
        ]
        manifest, output = self.run_rows(rows, settings)
        self.assertEqual(manifest["eligible_cohort_applications"], 2)
        self.assertEqual(manifest["mature_cohort_applications"], 1)
        cohort = self.read_rows(output / "cohort_summary.csv")[0]
        self.assertEqual(cohort["immature_applications"], "1")
        funnel = {
            row["stage"]: row
            for row in self.read_rows(output / "funnel_summary.csv")
        }
        self.assertEqual(funnel["applied"]["reached_applications"], "1")
        self.assertEqual(funnel["started"]["reached_applications"], "1")

    def test_invalid_metric_config_writes_no_partial_outputs(self) -> None:
        settings = self.settings()
        settings["metrics"] = [{"name": "bad", "type": "not_supported"}]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            with self.assertRaisesRegex(ValueError, "Unsupported configured metric type"):
                MODULE.analyze(
                    ROOT / "examples" / "recruiting-funnel" / "applications.csv",
                    settings,
                    output,
                )
            self.assertFalse(output.exists())

    def test_failed_forced_run_preserves_previous_outputs(self) -> None:
        settings = self.settings()
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            output.mkdir()
            previous = output / "funnel_summary.csv"
            previous.write_text("previous successful run\n", encoding="utf-8")
            original_write = MODULE.write_csv
            calls = 0

            def fail_after_first_file(*args, **kwargs):
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise OSError("simulated write failure")
                return original_write(*args, **kwargs)

            with mock.patch.object(MODULE, "write_csv", side_effect=fail_after_first_file):
                with self.assertRaisesRegex(OSError, "simulated write failure"):
                    MODULE.analyze(
                        ROOT / "examples" / "recruiting-funnel" / "applications.csv",
                        settings,
                        output,
                        force=True,
                    )
            self.assertEqual(previous.read_text(encoding="utf-8"), "previous successful run\n")
            self.assertEqual([path.name for path in output.iterdir()], ["funnel_summary.csv"])

    def test_segment_attribution_defaults_to_entry_stage(self) -> None:
        settings = self.settings()
        settings["cohort"] = {"minimum_followup_days": 0}
        settings["segments"] = ["source"]
        settings["minimum_cell_size"] = 1
        rows = [
            {"application_id": "A1", "stage": "Applied", "stage_entered_at": "2026-01-01", "source": "Referral"},
            {"application_id": "A1", "stage": "Started", "stage_entered_at": "2026-01-10", "source": "Corrected Source"},
        ]
        _, output = self.run_rows(rows, settings)
        segments = self.read_rows(output / "segment_summary.csv")
        self.assertEqual(segments[0]["value"], "Referral")
        quality = {row["check"]: int(row["count"]) for row in self.read_rows(output / "data_quality.csv")}
        self.assertEqual(quality["segment_value_changes"], 1)


if __name__ == "__main__":
    unittest.main()

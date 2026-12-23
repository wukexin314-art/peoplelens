from __future__ import annotations

import csv
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
SPEC = importlib.util.spec_from_file_location(
    "analyze_opm_workforce_flow", ROOT / "scripts" / "analyze_opm_workforce_flow.py"
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class OpmWorkforceFlowTest(unittest.TestCase):
    @staticmethod
    def read_rows(path: Path) -> list[dict[str, str]]:
        with path.open(newline="", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))

    def test_effective_month_filter_and_small_cell_suppression(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            accessions = root / "accessions.parquet"
            separations = root / "separations.parquet"
            pq.write_table(
                pa.table(
                    {
                        "count": ["4", "6", "3"],
                        "personnel_action_effective_date_yyyymm": ["202608", "202608", "202607"],
                        "accession_category": ["NEW HIRE", "TRANSFER IN", "NEW HIRE"],
                        "department": ["Department A", "Department B", "Department A"],
                    }
                ),
                accessions,
            )
            pq.write_table(
                pa.table(
                    {
                        "count": ["6"],
                        "personnel_action_effective_date_yyyymm": ["202608"],
                        "separation_category": ["QUIT"],
                        "department": ["Department B"],
                    }
                ),
                separations,
            )
            output = root / "output"
            manifest = MODULE.analyze(
                accessions,
                separations,
                output,
                start_month="2026-08",
                end_month="2026-08",
            )

            monthly = self.read_rows(output / "monthly_flow.csv")
            segments = self.read_rows(output / "segment_summary.csv")
            quality = {row["check"]: int(row["count"]) for row in self.read_rows(output / "data_quality.csv")}

        self.assertEqual(manifest["accessions"], 10)
        self.assertEqual(manifest["separations"], 6)
        self.assertEqual(manifest["net_action_flow"], 4)
        self.assertEqual(monthly[0]["effective_month"], "2026-08")
        self.assertEqual(monthly[0]["net_action_flow"], "4")
        self.assertEqual(quality["outside_period"], 1)
        self.assertTrue(all(row["suppressed"] == "true" for row in segments))
        self.assertEqual(
            {row["suppression_reason"] for row in segments},
            {"small_cell", "complementary"},
        )

    def test_hidden_segments_cannot_be_recovered_from_monthly_totals(self) -> None:
        departments = ["Big", "Mid", "Tiny 1", "Tiny 2"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for kind, counts in (("accession", ["50", "20", "1", "2"]), ("separation", ["50", "20", "0", "0"])):
                pq.write_table(
                    pa.table(
                        {
                            "count": counts,
                            "personnel_action_effective_date_yyyymm": ["202608"] * 4,
                            f"{kind}_category": ["ANY"] * 4,
                            "department": departments,
                        }
                    ),
                    root / f"{kind}.parquet",
                )
            output = root / "output"
            MODULE.analyze(root / "accession.parquet", root / "separation.parquet", output, start_month="2026-08", end_month="2026-08")
            segments = self.read_rows(output / "segment_summary.csv")
        # The tiny departments total 3 accessions, so a larger one must be hidden with them.
        self.assertEqual([row["value"] for row in segments if row["suppressed"] == "false"], ["Big"])

    def test_small_categories_are_hidden_and_cannot_be_recovered(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for kind, categories, counts in (
                ("accession", ["NEW HIRE", "TRANSFER IN"], ["50", "20"]),
                ("separation", ["QUIT", "RETIREMENT", ""], ["50", "20", "2"]),
            ):
                pq.write_table(
                    pa.table(
                        {
                            "count": counts,
                            "personnel_action_effective_date_yyyymm": ["202608"] * len(counts),
                            f"{kind}_category": categories,
                            "department": ["Department A" if category else "" for category in categories],
                        }
                    ),
                    root / f"{kind}.parquet",
                )
            output = root / "output"
            MODULE.analyze(root / "accession.parquet", root / "separation.parquet", output, start_month="2026-08", end_month="2026-08")
            rows = {row["category"]: row for row in self.read_rows(output / "category_summary.csv")}
            quality = {row["check"]: row["count"] for row in self.read_rows(output / "data_quality.csv")}
        self.assertEqual(
            {name: (row["action_count"], row["share_of_event_type"], row["suppression_reason"]) for name, row in rows.items()},
            {
                "NEW HIRE": ("50", "0.7143", ""),
                "TRANSFER IN": ("20", "0.2857", ""),
                "QUIT": ("50", "0.6944", ""),
                "RETIREMENT": ("", "", "complementary"),
                "Unknown": ("", "", "small_cell"),
            },
        )
        # Row counts for hidden Unknown groups would reveal the same small numbers.
        self.assertEqual((quality["blank_category"], quality["blank_segment"]), ("", ""))


if __name__ == "__main__":
    unittest.main()

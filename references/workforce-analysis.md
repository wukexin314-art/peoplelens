# Workforce analysis

Use the workforce analyzer for a CSV or XLSX file with one row per employment spell. A rehire should be a new row with the same employee ID and a new hire date.

```bash
python3 scripts/analyze_workforce.py INPUT.csv \
  --config configs/workforce.example.yaml \
  --output-dir OUTPUT_DIR
```

The analyzer calculates opening and closing headcount, period hires and separations, net change, headcount growth, approximate turnover, closing FTE, separation mix, and mature-cohort early attrition and retention. It produces aggregate-only segment results with small-cell and complementary suppression. Voluntary and involuntary turnover are shown when their totals are safe, even if a detailed separation type is hidden. If the voluntary, involuntary, or unclassified total is below the minimum, it is blank in every output, together with any other total needed to stop recovery by subtraction. Rates based on fewer than 30 employees or mature hires are labeled directional.

Opening headcount is measured on the day before `period_start`; closing headcount is measured on `period_end`. Turnover uses period separations divided by `(opening headcount + closing headcount) / 2` and labels that denominator as an approximation. Use regular snapshots instead when available.

If the file stacks several snapshots, map `snapshot_date` in `columns`. The newest snapshot then decides each spell's separation date and segments. Without it, repeated rows for the same employee and hire date keep the latest recorded separation date, and `conflicting_separation_dates` counts the spells that disagreed. An employee who disappears from later snapshots without a separation date still counts as active, so compare headcount with the source system.

If the export has an employment status, map `employment_status` in `columns` and list the active labels in `active_status_values`, such as `["Active", "On leave"]`. The analyzer then warns with `active_status_with_past_separation` when someone is marked active but already has a past separation date. Headcount and turnover still follow the dates, so resolve these records in the source system. An inactive status without a separation date is not flagged.

Dates may be `YYYY-MM-DD`, `YYYY/M/D`, or ISO timestamps; only the calendar date is used. For exports that write `01/05/2026`, set `"date_order"` to `"month_first"` or `"day_first"` in the config. Confirm the order with the data owner, because a wrong order swaps day and month without an error whenever both are 12 or lower. The run stops with an error when no row yields a valid spell, and `analysis_summary.md` opens with a warning when at least 5% of source rows were excluded.

The input must contain stable employee IDs and hire dates. Optional fields include separation date, separation type, FTE, and configured segments. The analyzer does not reconstruct effective-dated transfers from a single employment-spell row, so segment turnover is descriptive of the stored segment value. Do not interpret it as historical organizational attribution when employees moved during the period.

For an N-day early attrition or retention rate, the denominator contains period hires whose full N-day observation window has elapsed by `as_of_date`. A separation on or before the N-day milestone counts as early attrition.

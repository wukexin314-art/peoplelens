#!/usr/bin/env python3
"""Analyze ATS stage-event history and produce auditable funnel outputs.

The configuration files use JSON-compatible YAML, so the script needs only the
Python standard library. Input and outputs contain aggregate recruiting data;
the script never prints candidate-level rows.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import math
import re
import tempfile
import sys
from collections import Counter, defaultdict
from functools import wraps
from pathlib import Path
from typing import Any, Iterable


OUTPUT_FILES = (
    "funnel_summary.csv",
    "stage_outcomes.csv",
    "backlog_aging.csv",
    "segment_summary.csv",
    "cohort_summary.csv",
    "mapping_report.csv",
    "configured_metrics.csv",
    "metric_dictionary.csv",
    "data_quality.csv",
    "analysis_summary.md",
    "run_manifest.json",
)


def staged_outputs(function):
    @wraps(function)
    def wrapper(input_path: Path, settings: dict[str, Any], output_dir: Path, force: bool = False):
        existing = [name for name in OUTPUT_FILES if (output_dir / name).exists()]
        if existing and not force:
            raise FileExistsError(
                f"Output files already exist: {', '.join(existing)}. Use --force to replace them."
            )
        output_dir.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=f".{output_dir.name}-", dir=output_dir.parent) as directory:
            write_dir = Path(directory)
            manifest = function(input_path, settings, write_dir, force)
            output_dir.mkdir(parents=True, exist_ok=True)
            for name in OUTPUT_FILES:
                (write_dir / name).replace(output_dir / name)
            return manifest

    return wrapper


def load_json_yaml(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"{path} must use JSON-compatible YAML: {exc.msg} at line {exc.lineno}"
        ) from exc
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain an object at the top level")
    return value


def merge_settings(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge_settings(merged[key], value)
        else:
            merged[key] = value
    return merged


DATE_ORDERS = {"month_first": "%m/%d/%Y", "day_first": "%d/%m/%Y"}
TIME_FORMATS = ("", " %H:%M", " %H:%M:%S", " %I:%M %p", " %I:%M:%S %p")


def parse_local_datetime(text: str, date_order: str) -> dt.datetime | None:
    """Parse year-first dates, and 01/05/2026 only when date_order says which part is the month."""
    for date_format in ("%Y/%m/%d", "%Y-%m-%d", DATE_ORDERS.get(date_order)):
        for time_format in TIME_FORMATS if date_format else ():
            try:
                return dt.datetime.strptime(text, date_format + time_format)
            except ValueError:
                pass
    return None


def parse_datetime(value: str, date_order: str = "") -> dt.datetime | None:
    text = value.strip()
    if not text:
        return None
    try:
        parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo:
            return parsed.astimezone(dt.timezone.utc).replace(tzinfo=None)
        return parsed
    except ValueError:
        pass
    return parse_local_datetime(text, date_order)


def parse_as_of_datetime(value: str) -> dt.datetime | None:
    parsed = parse_datetime(value)
    if parsed and re.fullmatch(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", value.strip()):
        return dt.datetime.combine(parsed.date(), dt.time.max)
    return parsed


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def format_number(value: float | int | None, digits: int = 4) -> str:
    if value is None:
        return ""
    if isinstance(value, int):
        return str(value)
    return f"{value:.{digits}f}"


def write_csv(path: Path, fieldnames: list[str], rows: Iterable[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=fieldnames, extrasaction="ignore", lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(rows)


def decode_text(path: Path) -> str:
    """Read UTF-8, or the GBK that Chinese Excel writes; refuse anything else instead of garbling it."""
    data = path.read_bytes()
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        text = data.decode("gb18030")
    except UnicodeDecodeError:
        text = ""
    # Western encodings can also decode as GB18030, but only into characters outside everyday Chinese.
    foreign = re.sub(r"[\x00-\x7f]+", "", text)
    if foreign and len(foreign.encode("gb2312", "ignore")) / 2 >= 0.9 * len(foreign):
        return text
    raise ValueError(f"{path.name} is not UTF-8 or GBK text. Save it as CSV UTF-8 and run again.")


def read_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with io.StringIO(decode_text(path), newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError("The input CSV has no header row")
        headers = [header.strip() for header in reader.fieldnames]
        rows = []
        for raw in reader:
            row = {(key or "").strip(): (value or "").strip() for key, value in raw.items()}
            if any(row.values()):
                rows.append(row)
        return headers, rows


def validate_settings(settings: dict[str, Any], headers: list[str]) -> None:
    required = {"application_id", "stage", "stage_entered_at"}
    columns = settings.get("columns")
    if not isinstance(columns, dict):
        raise ValueError("Configuration requires a columns object")
    missing_mappings = sorted(
        canonical for canonical in required if not columns.get(canonical)
    )
    if missing_mappings:
        raise ValueError(f"Missing required column mappings: {', '.join(missing_mappings)}")
    missing_headers = sorted(
        columns[canonical]
        for canonical in required
        if columns.get(canonical) and columns[canonical] not in headers
    )
    if missing_headers:
        raise ValueError(f"Mapped input columns not found: {', '.join(missing_headers)}")
    stage_order = settings.get("stage_order")
    if not isinstance(stage_order, list) or len(stage_order) < 2:
        raise ValueError("Configuration requires at least two stages in stage_order")
    if len(stage_order) != len(set(stage_order)):
        raise ValueError("stage_order contains duplicate stages")
    if not isinstance(settings.get("stage_mapping"), dict):
        raise ValueError("Configuration requires a stage_mapping object")
    started_stage = settings.get("started_stage", stage_order[-1])
    if started_stage not in stage_order:
        raise ValueError("started_stage must appear in stage_order")
    minimum_cell_size = settings.get("minimum_cell_size", 5)
    if not isinstance(minimum_cell_size, int) or minimum_cell_size < 1:
        raise ValueError("minimum_cell_size must be a positive integer")
    if settings.get("stage_exit_source", "exit_column") not in {"exit_column", "next_event"}:
        raise ValueError("stage_exit_source must be exit_column or next_event")
    if settings.get("date_order") not in {None, *DATE_ORDERS}:
        raise ValueError("date_order must be month_first or day_first")
    cohort = settings.get("cohort", {})
    if not isinstance(cohort, dict):
        raise ValueError("cohort must be an object")
    followup = cohort.get("minimum_followup_days", 0)
    if not isinstance(followup, int) or followup < 0:
        raise ValueError("cohort.minimum_followup_days must be a non-negative integer")
    for metric in settings.get("metrics", []):
        if metric.get("type") != "stage_yield":
            raise ValueError(f"Unsupported configured metric type: {metric.get('type')!r}")
        if metric.get("numerator_stage") not in stage_order or metric.get("denominator_stage") not in stage_order:
            raise ValueError(f"Metric {metric.get('name')!r} references an unknown stage")
    attribution = settings.get("segment_attribution", "entry_stage")
    rules = attribution.values() if isinstance(attribution, dict) else [attribution]
    invalid_rules = sorted({str(rule) for rule in rules} - {"entry_stage", "first_known", "latest_known"})
    if invalid_rules:
        raise ValueError(f"Unsupported segment attribution rule: {', '.join(invalid_rules)}")


# shortcut: fixed rule-of-thumb share, make it configurable if teams accept more excluded rows.
EXCLUDED_ROW_WARNING_SHARE = 0.05
DATE_ORDER_HINT = "For dates such as 01/05/2026, set date_order to month_first or day_first."


def excluded_rows_warning(issues: Counter[str], checks: tuple[str, ...], source_rows: int) -> list[str]:
    counts = {check: issues[check] for check in checks if issues[check]}
    excluded = sum(counts.values())
    if not excluded or excluded / source_rows < EXCLUDED_ROW_WARNING_SHARE:
        return []
    reasons = ", ".join(f"{check}: {count:,}" for check, count in counts.items())
    hint = f" {DATE_ORDER_HINT}" if any(check.startswith("invalid_") for check in counts) else ""
    return [
        f"> **Warning: {excluded:,} of {source_rows:,} source rows ({excluded / source_rows:.0%}) were excluded, so the figures below may be wrong.** {reasons}.{hint}",
        "",
    ]


def segment_value(events: list[dict[str, Any]], segment: str, rule: str, entry_stage: str) -> str:
    candidates = events
    if rule == "entry_stage":
        candidates = [event for event in events if event["stage"] == entry_stage]
    if rule == "latest_known":
        candidates = reversed(candidates)
    for event in candidates:
        value = event["segments"].get(segment, "Unknown")
        if value != "Unknown":
            return value
    return "Unknown"


def band_label(age: int, cutoffs: list[int]) -> str:
    previous = 0
    for cutoff in cutoffs:
        if age <= cutoff:
            return f"{previous}-{cutoff} days"
        previous = cutoff + 1
    return f"{previous}+ days"


def quality_row(severity: str, check: str, count: int, detail: str) -> dict[str, Any]:
    return {"severity": severity, "check": check, "count": count, "detail": detail}


def suppress_small_cell(denominator: int, numerator: int, minimum: int) -> bool:
    remainder = denominator - numerator
    return (
        denominator < minimum
        or 0 < numerator < minimum
        or 0 < remainder < minimum
    )


def hide_recoverable_groups(groups: list[dict[str, Any]], fields: tuple[str, ...], minimum: int) -> None:
    """Hide further groups until subtracting visible rows from public totals no longer yields a small cell."""
    while True:
        hidden = [group for group in groups if group["suppression_reason"]]
        visible = [group for group in groups if not group["suppression_reason"]]
        if not hidden or not visible:
            return
        exposed = [field for field in fields if 0 < sum(group[field] for group in hidden) < minimum]
        candidates = [group for group in visible if any(group[field] for field in exposed)]
        if not candidates:
            # The remaining hidden sums equal the public totals, so only a lone hidden group is still identifiable.
            if len(hidden) > 1:
                return
            candidates = visible
        min(candidates, key=lambda group: sum(group[field] for field in fields))["suppression_reason"] = "complementary"


# shortcut: fixed rule-of-thumb threshold, make it configurable if a team's policy differs.
DIRECTIONAL_SAMPLE_SIZE = 30

# shortcut: when this share of exits equals the entry time the export logs status changes, not stage spans; tune if real same-moment exits are common.
ZERO_DURATION_SHARE = 0.9


def protect_stage_detail(rows: list[dict[str, Any]], detail_field: str, minimum: int) -> list[dict[str, Any]]:
    # Stage totals are published in funnel_summary.csv, so any small cell hides that stage's whole breakdown.
    result: list[dict[str, Any]] = []
    for stage in dict.fromkeys(row["stage"] for row in rows):
        group = [row for row in rows if row["stage"] == stage]
        if any(0 < row["application_count"] < minimum for row in group):
            result.append({"stage": stage, detail_field: "detail protected", "application_count": "", "suppressed": "true", "suppression_reason": "small_cell", "minimum_cell_size": minimum})
        else:
            result.extend(dict(row, suppressed="false", suppression_reason="", minimum_cell_size=minimum) for row in group)
    return result


@staged_outputs
def analyze(
    input_path: Path,
    settings: dict[str, Any],
    output_dir: Path,
    force: bool = False,
) -> dict[str, Any]:
    headers, source_rows = read_rows(input_path)
    validate_settings(settings, headers)
    write_dir = output_dir

    columns: dict[str, str] = settings["columns"]
    stage_order: list[str] = settings["stage_order"]
    stage_index = {stage: index for index, stage in enumerate(stage_order)}
    raw_stage_mapping = settings["stage_mapping"]
    stage_mapping = {
        str(key).strip().casefold(): str(value).strip()
        for key, value in raw_stage_mapping.items()
    }
    terminal_outcomes = {
        str(value).strip().casefold()
        for value in settings.get("terminal_outcomes", [])
    }

    def terminal_status(raw_stage: str) -> str:
        """Return the terminal outcome when an ATS logs it as a status row, such as Rejected."""
        value = stage_mapping.get(raw_stage.casefold(), raw_stage.replace(" ", "_")).casefold()
        return value if value in terminal_outcomes else ""

    infer_exits = settings.get("stage_exit_source", "exit_column") == "next_event"
    started_stage = settings.get("started_stage", stage_order[-1])
    as_of = parse_as_of_datetime(str(settings.get("as_of_date", "")))
    if as_of is None:
        raise ValueError("Configuration requires a valid as_of_date")
    aging_bands = sorted(
        {int(value) for value in settings.get("aging_bands_days", [7, 14, 30])}
    )
    if any(value < 0 for value in aging_bands):
        raise ValueError("aging_bands_days cannot contain negative values")
    minimum_cell_size = settings.get("minimum_cell_size", 5)
    segment_attribution = settings.get("segment_attribution", "entry_stage")
    cohort = settings.get("cohort", {})
    cohort_start = parse_datetime(str(cohort.get("start_date", "")))
    cohort_end = parse_datetime(str(cohort.get("end_date", "")))
    if cohort.get("start_date") and cohort_start is None:
        raise ValueError("cohort.start_date is invalid")
    if cohort.get("end_date") and cohort_end is None:
        raise ValueError("cohort.end_date is invalid")
    if cohort_start and cohort_end and cohort_start.date() > cohort_end.date():
        raise ValueError("cohort.start_date cannot be after cohort.end_date")
    minimum_followup_days = cohort.get("minimum_followup_days", 0)
    maturity_cutoff = as_of.date() - dt.timedelta(days=minimum_followup_days)

    def cell(row: dict[str, str], canonical: str) -> str:
        source = columns.get(canonical, "")
        return row.get(source, "") if source else ""

    date_order = settings.get("date_order") or ""
    issues: Counter[str] = Counter()
    applications: dict[str, list[dict[str, Any]]] = defaultdict(list)
    terminal_events_by_application: dict[str, list[tuple[dt.datetime, str]]] = defaultdict(list)
    recorded_exits = zero_length_exits = 0
    seen_rows: Counter[tuple[str, ...]] = Counter()
    raw_stage_counts: Counter[str] = Counter()
    valid_event_rows = 0

    for row in source_rows:
        application_id = cell(row, "application_id")
        raw_stage = cell(row, "stage")
        if raw_stage:
            raw_stage_counts[raw_stage] += 1
        entered_text = cell(row, "stage_entered_at")
        exited_text = cell(row, "stage_exited_at")
        if not application_id:
            issues["missing_application_id"] += 1
            continue
        if not raw_stage:
            issues["blank_stage"] += 1
            continue
        stage = stage_mapping.get(raw_stage.casefold())
        status_outcome = "" if stage in stage_index else terminal_status(raw_stage)
        if stage not in stage_index and not status_outcome:
            issues["unknown_stage"] += 1
            continue
        entered = parse_datetime(entered_text, date_order)
        exited = parse_datetime(exited_text, date_order) if exited_text else None
        if entered is None:
            issues["invalid_stage_entered_at"] += 1
            continue
        if entered > as_of:
            issues["future_stage_entered_at"] += 1
            continue
        if status_outcome:
            terminal_events_by_application[application_id].append((entered, status_outcome))
            applications.setdefault(application_id, [])  # still counted when it has no other mapped stage
            valid_event_rows += 1
            continue
        if infer_exits:
            exited_text, exited = "", None
        if exited_text and exited is None:
            issues["invalid_stage_exited_at"] += 1
        if exited and exited < entered:
            issues["exit_before_entry"] += 1
            exited = None
        outcome = cell(row, "stage_outcome").casefold()
        if exited and exited > as_of:
            issues["stage_exit_after_as_of"] += 1
            exited = None
            outcome = ""
        if exited:
            recorded_exits += 1
            zero_length_exits += exited == entered
        signature = (application_id, stage, entered_text, exited_text, cell(row, "stage_outcome"))
        seen_rows[signature] += 1
        event = {
            "application_id": application_id,
            "stage": stage,
            "stage_index": stage_index[stage],
            "entered": entered,
            "exited": exited,
            "outcome": outcome,
            "segments": {
                segment: cell(row, segment) or "Unknown"
                for segment in settings.get("segments", [])
            },
        }
        applications[application_id].append(event)
        valid_event_rows += 1

    if not applications:
        excluded = ", ".join(f"{name}: {count:,}" for name, count in issues.most_common()) or "the file has no data rows"
        raise ValueError(f"No usable stage events in {len(source_rows):,} source rows ({excluded}). {DATE_ORDER_HINT}")

    durations_unreliable = recorded_exits > 0 and zero_length_exits / recorded_exits >= ZERO_DURATION_SHARE
    if durations_unreliable:
        issues["exit_equals_entry"] = zero_length_exits
    issues["duplicate_event_rows"] = sum(count - 1 for count in seen_rows.values() if count > 1)
    reached: dict[str, set[str]] = {stage: set() for stage in stage_order}
    durations: dict[str, list[float]] = {stage: [] for stage in stage_order}
    stage_outcomes: Counter[tuple[str, str]] = Counter()
    backlog: Counter[str] = Counter()
    backlog_aging: Counter[tuple[str, str]] = Counter()
    application_segments: dict[str, dict[str, str]] = {}
    application_entry: dict[str, dt.datetime] = {}
    eligible_applications: set[str] = set()
    mature_applications: set[str] = set()
    progression: dict[tuple[str, str], set[str]] = defaultdict(set)
    moved_on: dict[str, set[str]] = defaultdict(set)

    for application_id, events in applications.items():
        events.sort(key=lambda event: (event["entered"], event["stage_index"]))
        unique_events = []
        seen_signatures: set[tuple[Any, ...]] = set()
        for event in events:
            signature = (event["stage"], event["entered"], event["exited"], event["outcome"])
            if signature not in seen_signatures:
                unique_events.append(event)
                seen_signatures.add(signature)
        events = unique_events
        applications[application_id] = events
        terminal_rows = sorted(terminal_events_by_application.get(application_id, []))
        if infer_exits:
            for index, event in enumerate(events):
                later = [entered for entered, _ in terminal_rows if entered >= event["entered"]]
                later.extend(following["entered"] for following in events[index + 1 : index + 2])
                event["exited"] = min(later, default=None)
        # A terminal row closes the latest stage unless the application was reopened afterwards.
        if events and terminal_rows and terminal_rows[-1][0] >= events[-1]["entered"]:
            events[-1]["outcome"] = terminal_rows[-1][1]
            events[-1]["exited"] = events[-1]["exited"] or terminal_rows[-1][0]
        previous_index = None
        for event in events:
            if previous_index is not None:
                if event["stage_index"] < previous_index:
                    issues["stage_regressions"] += 1
                elif event["stage_index"] - previous_index > 1:
                    issues["skipped_stage_transitions"] += 1
            previous_index = event["stage_index"]

        entry_events = [event for event in events if event["stage"] == stage_order[0]]
        if not entry_events:
            issues["missing_first_stage"] += 1
            continue
        entry = min(event["entered"] for event in entry_events)
        application_entry[application_id] = entry
        if (
            (cohort_start and entry.date() < cohort_start.date())
            or (cohort_end and entry.date() > cohort_end.date())
        ):
            issues["outside_cohort_window"] += 1
            continue
        eligible_applications.add(application_id)
        if entry.date() > maturity_cutoff:
            issues["immature_cohort"] += 1
            continue
        mature_applications.add(application_id)

    for application_id in eligible_applications:
        entry = application_entry[application_id]
        events = [event for event in applications[application_id] if event["entered"] >= entry]
        latest = events[-1]
        application_segments[application_id] = {}
        for segment in settings.get("segments", []):
            values = {
                event["segments"].get(segment, "Unknown")
                for event in events
                if event["segments"].get(segment, "Unknown") != "Unknown"
            }
            if len(values) > 1:
                issues["segment_value_changes"] += 1
            rule = (
                segment_attribution.get(segment, segment_attribution.get("default", "entry_stage"))
                if isinstance(segment_attribution, dict)
                else segment_attribution
            )
            application_segments[application_id][segment] = segment_value(
                events, segment, rule, stage_order[0]
            )
        terminal_events = [
            event for event in events if event["outcome"] in terminal_outcomes
        ]
        status_outcomes = {outcome for _, outcome in terminal_events_by_application.get(application_id, [])}
        if len({event["outcome"] for event in terminal_events} | status_outcomes) > 1:
            issues["multiple_terminal_outcomes"] += 1

        if latest["outcome"] in terminal_outcomes:
            if application_id in mature_applications:
                stage_outcomes[(latest["stage"], latest["outcome"])] += 1
        elif not any(event["stage"] == started_stage for event in events):
            if latest["exited"] is None:
                backlog[latest["stage"]] += 1
                age = max(0, (as_of - latest["entered"]).days)
                backlog_aging[(latest["stage"], band_label(age, aging_bands))] += 1
            else:
                issues["exited_without_next_stage"] += 1

        if application_id not in mature_applications:
            continue
        for event in events:
            reached[event["stage"]].add(application_id)
            if event["exited"] and not durations_unreliable:
                durations[event["stage"]].append(
                    (event["exited"] - event["entered"]).total_seconds() / 86400
                )
        for index, current_stage in enumerate(stage_order[:-1]):
            next_stage = stage_order[index + 1]
            current_times = [
                event["entered"] for event in events if event["stage"] == current_stage
            ]
            next_times = [
                event["entered"] for event in events if event["stage"] == next_stage
            ]
            if current_times and next_times and any(
                next_time >= current_time
                for current_time in current_times
                for next_time in next_times
            ):
                progression[(current_stage, next_stage)].add(application_id)
            if current_times and any(
                event["stage_index"] > index and event["entered"] >= min(current_times) for event in events
            ):
                moved_on[current_stage].add(application_id)

    first_stage_count = len(reached[stage_order[0]])
    funnel_rows = []
    for index, stage in enumerate(stage_order):
        current_count = len(reached[stage])
        next_count = (
            len(progression[(stage, stage_order[index + 1])])
            if index + 1 < len(stage_order)
            else None
        )
        adjacent = next_count / current_count if next_count is not None and current_count else None
        cumulative = current_count / first_stage_count if first_stage_count else None
        drop_offs = sum(count for (outcome_stage, _), count in stage_outcomes.items() if outcome_stage == stage)
        funnel_rows.append(
            {
                "stage": stage,
                "reached_applications": current_count,
                "adjacent_conversion_rate": format_number(adjacent),
                "later_stage_conversion_rate": format_number(
                    len(moved_on[stage]) / current_count if next_count is not None and current_count else None
                ),
                "cumulative_yield_rate": format_number(cumulative),
                "terminal_drop_offs": drop_offs,
                "active_backlog": backlog[stage],
                "median_time_in_stage_days": format_number(percentile(durations[stage], 0.5), 2),
                "p75_time_in_stage_days": format_number(percentile(durations[stage], 0.75), 2),
            }
        )
    write_csv(
        write_dir / "funnel_summary.csv",
        list(funnel_rows[0]),
        funnel_rows,
    )

    outcome_rows = [
        {"stage": stage, "outcome": outcome, "application_count": count}
        for (stage, outcome), count in sorted(
            stage_outcomes.items(), key=lambda item: (stage_index[item[0][0]], item[0][1])
        )
    ]
    write_csv(write_dir / "stage_outcomes.csv", ["stage", "outcome", "application_count", "suppressed", "suppression_reason", "minimum_cell_size"], protect_stage_detail(outcome_rows, "outcome", minimum_cell_size))

    band_order = [band_label(0 if index == 0 else aging_bands[index - 1] + 1, aging_bands) for index in range(len(aging_bands) + 1)]
    backlog_rows = [
        {"stage": stage, "age_band": band, "application_count": backlog_aging.get((stage, band), 0)}
        for stage in stage_order
        for band in band_order
        if backlog_aging.get((stage, band), 0)
    ]
    write_csv(write_dir / "backlog_aging.csv", ["stage", "age_band", "application_count", "suppressed", "suppression_reason", "minimum_cell_size"], protect_stage_detail(backlog_rows, "age_band", minimum_cell_size))

    segment_rows = []
    for segment in settings.get("segments", []):
        values: dict[str, set[str]] = defaultdict(set)
        started: dict[str, set[str]] = defaultdict(set)
        for application_id, segment_values in application_segments.items():
            if application_id not in mature_applications:
                continue
            value = segment_values.get(segment, "Unknown")
            values[value].add(application_id)
            if application_id in reached.get(started_stage, set()):
                started[value].add(application_id)
        group_metrics = []
        for value in sorted(values):
            denominator = len(values[value])
            numerator = len(started[value])
            group_metrics.append(
                {
                    "value": value,
                    "denominator": denominator,
                    "numerator": numerator,
                    "remainder": denominator - numerator,
                    "suppression_reason": (
                        "small_cell"
                        if suppress_small_cell(
                            denominator, numerator, minimum_cell_size
                        )
                        else ""
                    ),
                }
            )
        hide_recoverable_groups(group_metrics, ("denominator", "numerator", "remainder"), minimum_cell_size)
        for group in group_metrics:
            denominator = group["denominator"]
            numerator = group["numerator"]
            suppressed = bool(group["suppression_reason"])
            segment_rows.append(
                {
                    "segment": segment,
                    "value": group["value"],
                    "application_count": "" if suppressed else denominator,
                    "started_count": "" if suppressed else numerator,
                    "application_to_start_rate": (
                        ""
                        if suppressed
                        else format_number(numerator / denominator if denominator else None)
                    ),
                    "suppressed": str(suppressed).lower(),
                    "suppression_reason": group["suppression_reason"],
                    "minimum_cell_size": minimum_cell_size,
                }
            )
    write_csv(
        write_dir / "segment_summary.csv",
        [
            "segment",
            "value",
            "application_count",
            "started_count",
            "application_to_start_rate",
            "suppressed",
            "suppression_reason",
            "minimum_cell_size",
        ],
        segment_rows,
    )

    cohort_rows = [
        {
            "entry_stage": stage_order[0],
            "start_date": cohort_start.date().isoformat() if cohort_start else "",
            "end_date": cohort_end.date().isoformat() if cohort_end else "",
            "minimum_followup_days": minimum_followup_days,
            "eligible_applications": len(eligible_applications),
            "mature_applications": len(mature_applications),
            "immature_applications": len(eligible_applications - mature_applications),
            "excluded_without_entry_stage": issues["missing_first_stage"],
            "excluded_outside_window": issues["outside_cohort_window"],
        }
    ]
    write_csv(
        write_dir / "cohort_summary.csv",
        list(cohort_rows[0]),
        cohort_rows,
    )

    mapping_rows = [
        {
            "mapping_type": "column",
            "source_value": source,
            "canonical_value": canonical,
            "status": "found" if source in headers else "missing",
            "event_count": "",
        }
        for canonical, source in sorted(columns.items())
        if source
    ]
    mapping_rows.extend(
        {
            "mapping_type": "stage",
            "source_value": raw_stage,
            "canonical_value": stage_mapping.get(raw_stage.casefold(), "") or terminal_status(raw_stage),
            "status": "terminal" if stage_mapping.get(raw_stage.casefold()) not in stage_index and terminal_status(raw_stage) else "mapped" if raw_stage.casefold() in stage_mapping else "unmapped",
            "event_count": count,
        }
        for raw_stage, count in sorted(raw_stage_counts.items())
    )
    write_csv(
        write_dir / "mapping_report.csv",
        ["mapping_type", "source_value", "canonical_value", "status", "event_count"],
        mapping_rows,
    )

    metric_rows = []
    metric_dictionary_rows = []
    for metric in settings.get("metrics", []):
        numerator_stage = metric.get("numerator_stage")
        denominator_stage = metric.get("denominator_stage")
        numerator = len(reached[numerator_stage])
        denominator = len(reached[denominator_stage])
        metric_rows.append(
            {
                "metric_name": metric["name"],
                "value": format_number(numerator / denominator if denominator else None),
                "numerator": numerator,
                "denominator": denominator,
                "as_of_date": as_of.date().isoformat(),
            }
        )
        metric_dictionary_rows.append(
            {
                "metric_name": metric["name"],
                "metric_type": "stage_yield",
                "population": f"Applications reaching {denominator_stage}",
                "numerator": f"Distinct applications reaching {numerator_stage}",
                "denominator": f"Distinct applications reaching {denominator_stage}",
                "desired_direction": metric.get("desired_direction", "contextual"),
                "known_limitations": "Requires complete stage history and a mature observation window.",
            }
        )
    write_csv(
        write_dir / "configured_metrics.csv",
        ["metric_name", "value", "numerator", "denominator", "as_of_date"],
        metric_rows,
    )
    write_csv(
        write_dir / "metric_dictionary.csv",
        [
            "metric_name",
            "metric_type",
            "population",
            "numerator",
            "denominator",
            "desired_direction",
            "known_limitations",
        ],
        metric_dictionary_rows,
    )

    quality_rows = [
        quality_row("error", "missing_application_id", issues["missing_application_id"], "Rows excluded because the application key is blank."),
        quality_row("error", "invalid_stage_entered_at", issues["invalid_stage_entered_at"], "Rows excluded because the stage entry timestamp is invalid."),
        quality_row("error", "exit_before_entry", issues["exit_before_entry"], "Stage exit precedes entry; duration was not calculated."),
        quality_row("warning", "future_stage_entered_at", issues["future_stage_entered_at"], "Rows after the as-of timestamp were excluded."),
        quality_row("warning", "blank_stage", issues["blank_stage"], "Rows excluded because the raw stage is blank."),
        quality_row("warning", "unknown_stage", issues["unknown_stage"], "Rows excluded because the raw stage is not mapped."),
        quality_row("warning", "invalid_stage_exited_at", issues["invalid_stage_exited_at"], "Duration was not calculated for invalid exit timestamps."),
        quality_row("warning", "exit_equals_entry", issues["exit_equals_entry"], "Nearly every stage exit equals its entry, so time in stage is not reported. If each row marks a status change, set stage_exit_source to next_event."),
        quality_row("warning", "duplicate_event_rows", issues["duplicate_event_rows"], "Exact duplicate stage events were counted once."),
        quality_row("warning", "stage_regressions", issues["stage_regressions"], "Applications moved to an earlier canonical stage."),
        quality_row("warning", "missing_first_stage", issues["missing_first_stage"], "Applications without the configured cohort entry stage were excluded from cohort metrics."),
        quality_row("warning", "exited_without_next_stage", issues["exited_without_next_stage"], "The latest stage was exited without a terminal outcome or next stage; it was not counted as active backlog."),
        quality_row("info", "skipped_stage_transitions", issues["skipped_stage_transitions"], "Applications skipped at least one canonical stage."),
        quality_row("info", "stage_exit_after_as_of", issues["stage_exit_after_as_of"], "Stage exits after the as-of timestamp were treated as still open."),
        quality_row("info", "outside_cohort_window", issues["outside_cohort_window"], "Applications entered the funnel outside the configured cohort window."),
        quality_row("info", "immature_cohort", issues["immature_cohort"], "Applications lack the configured minimum follow-up and were excluded from mature-cohort rates."),
        quality_row("warning", "multiple_terminal_outcomes", issues["multiple_terminal_outcomes"], "Applications contain conflicting terminal outcomes."),
        quality_row("info", "segment_value_changes", issues["segment_value_changes"], "Application-segment fields changed across events; the configured attribution rule selected one value."),
    ]
    write_csv(write_dir / "data_quality.csv", ["severity", "check", "count", "detail"], quality_rows)

    conversion_candidates = [
        (row["stage"], float(row["later_stage_conversion_rate"]), row["reached_applications"], float(row["adjacent_conversion_rate"]))
        for row in funnel_rows[:-1]
        if row["later_stage_conversion_rate"]
    ]
    bottleneck = min(conversion_candidates, key=lambda item: item[1]) if conversion_candidates else None
    error_count = sum(row["count"] for row in quality_rows if row["severity"] == "error")
    warning_count = sum(row["count"] for row in quality_rows if row["severity"] == "warning")
    summary_lines = [
        "# Recruiting funnel summary",
        "",
        *excluded_rows_warning(
            issues,
            ("missing_application_id", "blank_stage", "invalid_stage_entered_at"),
            len(source_rows),
        ),
        f"- As-of date: {as_of.date().isoformat()}",
        f"- Source rows: {len(source_rows)}",
        f"- Distinct applications analyzed: {len(applications)}",
        f"- Eligible cohort applications: {len(eligible_applications)}; mature: {len(mature_applications)}",
        f"- Applications reaching {started_stage}: {len(reached.get(started_stage, set()))}",
        f"- Active backlog: {sum(backlog.values())}",
        f"- Terminal outcomes: {sum(stage_outcomes.values())}",
        f"- Data-quality errors: {error_count}; warnings: {warning_count}",
        f"- Suppressed segment rows: {sum(row['suppressed'] == 'true' for row in segment_rows)}",
    ]
    if issues["unknown_stage"]:
        # Often intentional, such as requisition-level statuses, so this is a prompt to check rather than a warning.
        summary_lines.append(f"- Rows with an unmapped status: {issues['unknown_stage']:,}. Check in `mapping_report.csv` that none of them is a real stage.")
    if durations_unreliable:
        summary_lines.append("- Time in stage: not reported, because nearly every stage exit equals its entry. See `exit_equals_entry` in `data_quality.csv`.")
    if bottleneck:
        summary_lines.append(
            f"- Lowest stage conversion starts at `{bottleneck[0]}`: {bottleneck[1]:.1%} reached any later stage and {bottleneck[3]:.1%} the next stage (n={bottleneck[2]})."
            + (f" Treat this as directional: fewer than {DIRECTIONAL_SAMPLE_SIZE} applications reached this stage." if bottleneck[2] < DIRECTIONAL_SAMPLE_SIZE else "")
        )
    summary_lines.extend(
        [
            "",
            "Funnel rates use the mature entry cohort and require the same application to progress in chronological order. Backlog uses all eligible cohort applications as of the configured timestamp. Review `data_quality.csv` before interpreting results.",
        ]
    )
    (write_dir / "analysis_summary.md").write_text("\n".join(summary_lines) + "\n", encoding="utf-8")

    manifest = {
        "source_file": input_path.name,
        "as_of_date": as_of.date().isoformat(),
        "source_rows": len(source_rows),
        "valid_event_rows": valid_event_rows,
        "distinct_applications": len(applications),
        "eligible_cohort_applications": len(eligible_applications),
        "mature_cohort_applications": len(mature_applications),
        "minimum_followup_days": minimum_followup_days,
        "minimum_cell_size": minimum_cell_size,
        "segment_attribution": segment_attribution,
        "stage_exit_source": "next_event" if infer_exits else "exit_column",
        "stage_order": stage_order,
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "output_files": list(OUTPUT_FILES),
    }
    (write_dir / "run_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="CSV containing one row per application-stage event")
    parser.add_argument("--config", type=Path, required=True, help="JSON-compatible YAML analysis configuration")
    parser.add_argument("--mapping", type=Path, help="Optional JSON-compatible YAML column/stage mapping override")
    parser.add_argument("--as-of-date", help="Override the configuration as-of date")
    parser.add_argument("--output-dir", type=Path, required=True, help="Directory for aggregate outputs")
    parser.add_argument("--force", action="store_true", help="Replace known generated files in the output directory")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if not args.input.is_file():
            raise FileNotFoundError(f"Input file not found: {args.input}")
        if not args.config.is_file():
            raise FileNotFoundError(f"Config file not found: {args.config}")
        settings = load_json_yaml(args.config)
        if args.mapping:
            if not args.mapping.is_file():
                raise FileNotFoundError(f"Mapping file not found: {args.mapping}")
            settings = merge_settings(settings, load_json_yaml(args.mapping))
        if args.as_of_date:
            settings["as_of_date"] = args.as_of_date
        manifest = analyze(args.input, settings, args.output_dir, force=args.force)
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

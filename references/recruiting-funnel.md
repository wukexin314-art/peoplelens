# Recruiting funnel analysis

Use this reference for stage conversion, drop-off, stage aging, time-in-stage, pipeline health, and funnel dashboards.

## Executable workflow

For a CSV or XLSX file with one row per application-stage event, run:

```bash
python3 scripts/analyze_recruiting_funnel.py INPUT.csv \
  --config configs/recruiting-funnel.example.yaml \
  --mapping configs/mappings/canonical-event-history.yaml \
  --output-dir OUTPUT_DIR
```

Use a mapping under `configs/mappings/` as a starting point and adapt it to the actual export. The files use JSON-compatible YAML so the workflow has no third-party dependency. Do not run conversion analysis on a current-status-only export; without stage history it can support backlog and aging only.

The analyzer writes aggregate funnel, outcome, aging, segment, cohort, mapping-diagnostic, configured-metric, metric-dictionary, quality, summary, and run-manifest outputs. Review `data_quality.csv`, `mapping_report.csv`, and `cohort_summary.csv` before using the metrics. It excludes rows with blank application keys, unmapped stages, invalid stage-entry timestamps, or events after the as-of timestamp and reports the excluded counts.

For a Greenhouse Analytics export based on the [**Application stage changes** subject](https://support.greenhouse.io/hc/en-us/articles/40130069504667-Analytics-field-glossary), normalize the file first with `python3 scripts/peoplelens.py adapt-greenhouse INPUT.csv --output CANONICAL.csv`. The adapter recognizes the documented application-stage name, entered-at, and exited-at fields plus common application, department, source, and recruiter labels. Use `--column canonical=source_header` for custom labels. Include **Application rejected at** in the export: Greenhouse stores a rejection on the application rather than in its stage history, so the adapter adds a closing `Rejected` row from that field. Without it, rejected applications can look active, and the adapter prints a warning. Withdrawals that Greenhouse records as rejections are also counted as `rejected`. Confirm the resulting stage mapping against the organization's interview plan. Do not use a current-pipeline report as event history: it can infer skipped stages and cannot reliably reconstruct backward movement.

The normalized CSV is still row-level recruiting data. Keep it in an approved local location, apply the organization's retention policy, and publish only the aggregate analyzer outputs.

Configure `cohort.start_date`, `cohort.end_date`, and `cohort.minimum_followup_days` for entry-cohort analysis. Funnel rates use only mature applications entering at the first configured stage. Backlog uses all eligible cohort applications as of the configured timestamp. Use `minimum_cell_size` (default `5`) to suppress small segment denominators, numerators, and complementary cells. Further segments are hidden until the hidden ones cannot be recovered by subtracting visible rows from the funnel totals.

Stage totals in `funnel_summary.csv` (reached, drop-offs, and active backlog) are always shown, even when they are small. Blanking them would hide little, because the reached counts and conversion rates already reveal how many applications stopped at each stage. The details that describe those people, outcome reasons and age bands, are hidden for the whole stage when any count is small. For a small funnel, combine periods or requisition families before sharing the stage table widely.

Configure `segment_attribution` as `entry_stage`, `first_known`, or `latest_known`, either globally or per segment with a `default` rule. Prefer `entry_stage` for source and originating business-unit attribution; use `latest_known` only for fields such as current ownership when that interpretation is intended. The quality report counts applications whose segment values changed across events.

Many ATS exports log a rejection or withdrawal as its own status row. A status whose name matches a `terminal_outcomes` value (for example `Rejected`) is treated as the end of the application automatically. For other names, map the status to the outcome in `stage_mapping`, such as `"Withdrawn by candidate": "candidate_withdrew"`. A stage entered after the terminal row counts as a reopened application. `mapping_report.csv` marks these statuses `terminal`.

By default a stage ends at `stage_exited_at`. If the export only records the moment of each status change, set `"stage_exit_source": "next_event"` so that a stage ends when the next status begins. When nearly every exit equals its entry, the analyzer withholds time in stage and raises `exit_equals_entry` instead of reporting 0 days.

Use ISO dates and timestamps, or year-first dates such as `2026/3/4 9:30`. Offset-aware timestamps are normalized to UTC. Ambiguous dates such as `03/04/2026` are rejected unless the config sets `"date_order"` to `"month_first"` or `"day_first"`; confirm the order with the data owner first. The run stops with an error when no row is usable, and `analysis_summary.md` opens with a warning when at least 5% of source rows had a missing ID, a blank stage, or an unreadable entry date. Rows with an unmapped status are listed separately, because leaving requisition-level statuses unmapped is often intentional.

## Model the funnel before calculating it

Build a stage map from the user's actual ATS workflow. A common high-level sequence is:

`applied -> screened -> assessed -> interviewed -> offered -> accepted -> started`

Do not force this sequence onto a different process. Preserve raw statuses and map them to canonical stages with explicit rules. Keep terminal outcomes such as `rejected`, `candidate_withdrew`, `offer_declined`, `no_show`, `cancelled`, and `requisition_closed` separate from forward progression.

Use `application_id` or another application-requisition key as the preferred grain. One candidate may apply to multiple requisitions, re-enter a stage, skip stages, or move backward. State how each case is handled.

## Choose the analytical view

Use one or more views, but do not mix their denominators silently:

- **Period activity:** events that occurred during the reporting period. Good for operational workload.
- **Entry cohort:** applications or requisitions that entered the funnel during a defined period, followed through later outcomes. Good for end-to-end yield.
- **Stage-entry cohort:** applications entering a specific stage during a period, followed to the next outcome. Good for stage conversion and SLA.
- **Current snapshot:** active records at an as-of date. Good for backlog and aging.

Exclude immature cohorts from final-outcome rates or label the result as provisional. Report cohort maturity or observation coverage.

## Core funnel metrics

### Stage volume

Count distinct eligible applications entering or present in each stage. Label whether the count represents entries, exits, unique records ever reaching the stage, or current backlog.

### Adjacent-stage conversion

`distinct applications reaching next stage / distinct eligible applications reaching current stage`

Define how skipped stages, direct hires, reopened applications, and duplicate events are treated.

### Later-stage conversion

`distinct applications reaching any later stage / distinct eligible applications reaching current stage`

When a stage is optional, applications that skip it lower the adjacent rate of the stage before it even though they moved forward. The analyzer therefore reports both rates and ranks the bottleneck on `later_stage_conversion_rate`. A large gap between the two means the next stage is often skipped, not that applications are lost.

### Cumulative yield

`distinct applications reaching selected outcome / distinct applications entering the funnel cohort`

Examples include application-to-offer, application-to-acceptance, and application-to-start yield. Use mature cohorts for final outcomes.

### Stage drop-off

`eligible applications ending at a stage / eligible applications reaching that stage`

Show employer rejection, candidate withdrawal, administrative closure, and unknown reason separately where possible. Do not calculate drop-off as `1 - conversion` when records can remain active, skip stages, or have other outcomes.

### Time in stage

`stage exit timestamp - stage entry timestamp`

For open records, stage age is `as-of timestamp - stage entry timestamp`. Report median, P75, and aging bands; avoid relying on the mean alone. Define business-calendar handling and paused time.

### End-to-end cycle time

Measure between named events, such as application-to-offer, application-to-acceptance, or application-to-start. Report completed cohorts separately from active records.

### SLA attainment

`eligible stage events completed within threshold / eligible completed stage events`

Name the stage, threshold, owner, calendar, exclusions, and clock-stopping rules.

### Backlog and aging

Count active applications in each stage at the as-of date, split into agreed age bands. Show unknown or stale statuses separately. Backlog is a stock measure and should not be added to period event counts.

## Diagnostic cuts

Useful dimensions include requisition family, business unit, job level, location, source, recruiter, hiring-manager organization, application cohort, and requisition cohort. Start broad, show counts beside rates, and suppress small or sensitive cells.

Compare like-for-like cohorts. Role mix, hiring volume, process design, ownership changes, and observation time can materially affect funnel rates; do not use raw conversion or speed as an individual recruiter ranking.

## Funnel quality checks

- Every stage event has a stable application or application-requisition key.
- Stage timestamps are parseable and sequences are possible.
- Repeated stages and reopened records follow an explicit rule.
- The same application is counted once per metric-defined stage population.
- Active, terminal, and unknown records reconcile to the stage population.
- Skipped stages, direct moves, and missing history are quantified.
- Final-outcome cohorts have enough observation time.
- Funnel totals reconcile to source activity within documented exclusions.

## Recommended outputs

- Funnel table with stage entries, adjacent and later-stage conversion, cumulative yield, drop-off outcomes, and counts.
- Trend view by stage-entry or application cohort.
- Time-in-stage chart using median, P75, and aging bands.
- Current backlog table by stage and age band.
- Diagnostic cuts for the few dimensions that explain meaningful variation.
- Notes covering stage mapping, cohort basis, maturity, exclusions, and data gaps.

Avoid a decorative funnel chart as the only output: its widths can obscure denominator changes and do not show active or immature records.

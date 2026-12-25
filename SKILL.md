---
name: peoplelens
description: Analyze recruiting and workforce data, reconcile HR trackers, define defensible people metrics, and create privacy-aware dashboards or recurring HR reports. Use for recruiting funnels, requisitions, sourcing, offers, hiring efficiency, headcount, mobility, turnover, retention, workforce planning, data-quality, and HR workbook update requests. Also use for quick questions about how to calculate, label or present an HR metric in a slide, board deck or QBR, because metrics such as turnover and new-hire attrition are easy to mislabel. Do not use to rank people or make individual employment decisions.
---

# PeopleLens HR Analyst

Turn HR data into an auditable, decision-ready analysis. Preserve the user's business definitions, separate facts from interpretation, and make every reported rate traceable to a population, event, date window, numerator, and denominator.

## Route the request

- For dataset inspection or field mapping, read [references/data-contract.md](references/data-contract.md). Run `scripts/profile_hr_data.py` when a local CSV, TSV, XLSX, or Parquet file needs a privacy-preserving structural audit.
- For KPI calculation, cohort design, or metric review, read [references/metrics.md](references/metrics.md).
- For headcount, hires, separations, turnover, FTE, or early-retention analysis from employee-spell data, read [references/workforce-analysis.md](references/workforce-analysis.md) and use `scripts/analyze_workforce.py`.
- For recruiting funnel, stage conversion, stage aging, drop-off, or time-in-stage analysis, also read [references/recruiting-funnel.md](references/recruiting-funnel.md). When the input is a CSV or XLSX file with one row per application-stage event, use `scripts/analyze_recruiting_funnel.py` with an explicit config and mapping.
- For OPM Federal Workforce Data accessions, separations, net action flow, or category mix, read [references/workforce-flow.md](references/workforce-flow.md) and use `scripts/analyze_opm_workforce_flow.py`. Do not call net action flow headcount growth or turnover without a compatible headcount denominator.
- For dashboards, monthly reports, charts, findings, or executive summaries, read [references/reporting.md](references/reporting.md).
- For row-level data, demographic cuts, small cohorts, or publication outside the organization, read [references/privacy.md](references/privacy.md).

Use only the references relevant to the request. For an end-to-end recruiting and workforce report, read all relevant references.

Prefer `scripts/peoplelens.py` as the unified executable entry point. Use its `adapt-greenhouse` command only for Greenhouse Analytics exports based on the Application stage changes subject, and its `report` command to turn aggregate funnel, workforce, or OPM outputs into a self-contained HTML report.

The metric catalog is a starting point, not a closed list. When the user requests a metric that is not documented, define it with the same metric contract, confirm or surface material assumptions, and add it to the output metric dictionary. Prefer the user's established policy over a generic formula.

Use the executable funnel workflow only when stage history is available. A current-status snapshot can support backlog analysis but cannot reconstruct historical conversion or time in stage. Keep generated aggregate outputs separate from source data and review the generated quality and cohort diagnostics before interpreting results. Preserve the default minimum cell size of 5 unless the user's governing policy requires a different threshold.

## Work from a metric contract

Before calculating a KPI, establish or infer the following and surface material assumptions:

1. Business question and decision the analysis should support.
2. Grain of each source: employee, candidate, requisition, offer, or snapshot.
3. Population, exclusions, event date, reporting window, and as-of date.
4. Deduplication key and source-of-truth precedence.
5. Numerator, denominator, cohort maturity rule, and treatment of zero denominators.
6. Segments, targets, and privacy threshold.
7. Whether the measure is a stock, flow, cohort, duration, rate, or currency metric, and the comparison direction that represents improvement.

Do not silently mix event-based and snapshot-based data. Do not label a cohort rate as workforce turnover if its denominator is hires rather than average headcount. For any N-day cohort rate, check that every cohort member had the full N days of observation; people hired in the last N days of the period cannot yet count as retained or separated.

## Analyze in an auditable order

1. Inventory files, sheets, row counts, date ranges, and likely identifiers without exposing raw personal values.
2. Map source columns to canonical fields. Keep the original columns unchanged.
3. Normalize whitespace, dates, statuses, business units, levels, recruiting channels, and source categories through explicit mappings.
4. Reconcile duplicates and updates with stable IDs. If only names are available, mark matches as uncertain and do not overwrite ambiguous rows.
5. Create eligibility flags for every exclusion rule. Retain excluded-row counts by reason.
6. Calculate aggregate metrics from a reusable analysis table.
7. Reconcile totals to the source and test invariants before presenting results.
8. Produce the requested artifact plus a concise methodology and data-quality note.

For tracker updates, work on a copy and produce a change log containing match key, field, before value, after value, rule, and unresolved records. Never overwrite a workbook merely because a fuzzy name match looks plausible. When only names are available, say that the matches are uncertain and recommend capturing a stable ID in both sources.

## Quality gates

At minimum, verify:

- unique keys are actually unique at the claimed grain;
- dates parse consistently and event sequences are possible;
- mutually exclusive statuses do not overlap;
- segment totals reconcile to overall totals;
- numerator records are eligible for the denominator cohort;
- percentages use unrounded values and zero denominators display as `N/A`, not `0%`;
- mature-cohort metrics exclude people who have not had enough observation time;
- targets and thresholds are labeled as user-provided, policy-based, or analytical benchmarks;
- suppressed cells cannot be reconstructed from totals.

Stop and explain the limitation when a missing key, ambiguous definition, or incomplete observation window would make the requested conclusion misleading. A directional result is acceptable only when clearly labeled.

## Interpret responsibly

Describe what changed, where, how large the change is, and how confident the analysis is. "Bottleneck" can mean the lowest conversion or the slowest stage, so when asked for one, report both the lowest conversion (with the number of records that reached it; use the rate to any later stage when the next stage can be skipped) and the slowest process stage, and say which one you lead with. Offer plausible drivers as hypotheses, not facts, unless the data directly supports them. Prefer operational next steps such as validating a process stage, reviewing a cohort, or improving data capture.

Keep analysis findings and reports at the aggregate level; tracker change logs are the exception, since they work record by record. Do not describe the status, dates or age of a single application or employee (for example, "one interview has been open for 7 weeks"), because in a small team that singles out a person. Leaving out the ID is not enough: "at least one has been waiting for several weeks" and "review the open offer" still point to one person. Report stalled work as counts by stage or aging band, and suggest the user follow up on specific records in their own ATS or HRIS.

Do not recommend hiring, firing, promotion, compensation, discipline, or candidate selection decisions about an individual. Do not infer protected or sensitive traits. Use demographic analysis only for legitimate aggregate fairness or compliance work, with the user's governing policy and appropriate suppression.

## Deliverables

Match the requested format, but normally include:

- an executive summary with 3-5 decision-relevant findings;
- a KPI table showing value, prior period or target, delta, population, and definition;
- charts or tables at the lowest useful level of detail;
- data-quality and methodology notes;
- a reproducible output or change log when data was transformed.

Use [assets/analysis-brief-template.md](assets/analysis-brief-template.md) when a structured written brief is useful. Use [assets/metric-dictionary-template.csv](assets/metric-dictionary-template.csv) to capture recurring KPI definitions.

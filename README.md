# PeopleLens

A privacy-aware Codex and Claude Code skill for recruiting and workforce analytics.

[简体中文](README.zh-CN.md)

It turns recurring HR workflows into a consistent analysis method: inspect data, define metrics before calculating them, analyze hiring and workforce outcomes, and produce decision-ready aggregate reports with an audit trail.

## What is executable today

- Structural profiling for CSV, TSV, XLSX, and Parquet without printing raw values
- Cohort-safe recruiting funnel conversion, drop-off, duration, aging, backlog, and segments
- Employment-spell headcount, hires, separations, growth, approximate turnover, FTE, and N-day retention
- OPM accessions, separations, category mix, and net personnel-action flow
- Greenhouse Analytics stage-change CSV or XLSX normalization
- Self-contained HTML reports, metric dictionaries, quality checks, privacy suppression, and run manifests

The skill also provides governed methods for requisitions, hiring plans, mobility, promotions, workbook reconciliation, and recurring reports. Those workflows are guided analyses rather than dedicated executable modules; their result depends on the supplied data and the user's business definitions.

The skill is designed for aggregate analysis. It does **not** rank candidates or employees and does not make individual employment decisions.

## Install

**Claude Code.** Clone the repository into your personal skills directory so it is available in every project:

```bash
git clone https://github.com/wukexin314-art/peoplelens.git ~/.claude/skills/peoplelens
```

To share it with one project's team instead, clone it into `.claude/skills/peoplelens` inside that repository. Start a new Claude Code session, then invoke it with `/peoplelens` or simply describe an HR analytics task. Update later with `git -C ~/.claude/skills/peoplelens pull`.

The clone command above installs the latest `main`. To stay on a fixed version instead, clone a release tag:

```bash
git clone --branch v0.1.6 https://github.com/wukexin314-art/peoplelens.git ~/.claude/skills/peoplelens
```

A pinned copy does not update with `git pull`. To move to another release, run `git -C ~/.claude/skills/peoplelens fetch --tags`, then `git -C ~/.claude/skills/peoplelens checkout <tag>`.

**Codex.** Place this folder in a location your Codex setup uses for skills and invoke it with `$peoplelens`.

The bundled scripts need Python 3.10+. CSV and TSV work with the standard library; install `openpyxl` for XLSX and `requirements-parquet.txt` for Parquet. The funnel and workforce analyzers and the Greenhouse adapter read CSV or XLSX; add `--sheet NAME` when a workbook has several sheets. CSV files can be UTF-8 or GBK (Chinese Excel). For dates such as `01/05/2026`, set `date_order` in the config to `month_first` or `day_first`.

## Use

Invoke the skill with a request such as:

- “Audit these HR workbooks and propose a canonical data model.”
- “Calculate 60-day attrition by business unit using mature cohorts.”
- “Analyze application-to-start funnel conversion, drop-off, and time in stage by hiring cohort.”
- “Reconcile this ATS export with the headcount tracker and create a change log.”
- “Build a monthly hiring and retention report with definitions and QA notes.”

The skill can also be selected automatically for relevant HR analytics requests.

### When to invoke `/peoplelens` explicitly

Requests that come with data files, such as analyzing an export or updating a tracker, usually pick up the skill on their own. Short questions with a few numbers typed inline often do not: the model answers them directly and skips the skill's metric rules. In trigger tests, prompts like these loaded the skill only 0–33% of the time. Start them with `/peoplelens` (or `$peoplelens` in Codex) when:

- you are about to put a turnover, attrition, retention or time-to-fill figure on a slide, board deck or QBR, so the label must match the denominator (turnover uses average headcount, new-hire attrition uses a hire cohort);
- an N-day rate (30/60/90-day attrition) includes people hired too recently to have been observed for N days;
- you compare periods, sources or teams where some groups have small counts (for example fewer than 30 records), so the difference may be noise;
- you plan to show a demographic or small-team cut, where cells under 5 must be suppressed and must not be recoverable from totals;
- you reconcile two trackers or lists by name only.

Example: `/peoplelens We hired 60 people last year and 18 left within 90 days, but 14 started in the last 6 weeks. What is our real 90-day attrition?`

Use the unified command-line entry point for deterministic workflows:

```bash
python3 scripts/peoplelens.py --help
```

## Executable recruiting funnel

PeopleLens includes an analyzer for ATS stage-event CSV or XLSX exports; CSV needs no dependencies:

```bash
python3 scripts/analyze_recruiting_funnel.py \
  examples/recruiting-funnel/applications.csv \
  --config configs/recruiting-funnel.example.yaml \
  --mapping configs/mappings/canonical-event-history.yaml \
  --output-dir /tmp/peoplelens-output
```

It produces cohort-safe funnel conversion, cumulative yield, terminal outcomes, stage duration, active backlog, aging bands, privacy-suppressed segment cuts, mapping diagnostics, configured metrics, an automatic data-quality report, a metric dictionary, and a run manifest. See [the synthetic example](examples/recruiting-funnel/README.md) and its committed standard output.

Funnel rates use applications from the configured entry cohort that have reached the minimum follow-up window. Adjacent conversion requires the same application to reach the next stage in chronological order. Events after the as-of timestamp are excluded, and stage exits after that timestamp remain open for backlog purposes. Override the configured date when needed with `--as-of-date YYYY-MM-DD`.

Segment outputs suppress small cells using `minimum_cell_size` (default `5`). `mapping_report.csv` lists mapped and unmapped source stages without candidate-level values, while `cohort_summary.csv` records the cohort window and maturity counts.

Configuration files use JSON-compatible YAML and can be edited without adding Python dependencies. Mapping starters are provided for canonical event history, human-readable headers, and a generic ATS status log. They are templates, not vendor guarantees; confirm every field and stage mapping against the actual export.

## Local structural audit

The included profiler inspects schema, missingness, duplicate IDs, date parsing, and likely sensitive columns without printing raw cell values:

```bash
python3 scripts/profile_hr_data.py sample.csv --id-column employee_id
python3 scripts/profile_hr_data.py workbook.xlsx --sheet "Employees" --id-column worker_id
python3 scripts/profile_hr_data.py workforce.parquet --id-column employee_id
```

CSV and TSV use only the Python standard library. XLSX support requires `openpyxl`; Parquet support requires `pyarrow` from `requirements-parquet.txt`. Parquet files are processed in batches rather than loaded fully into memory.

## OPM workforce flow

PeopleLens can analyze versioned OPM Federal Workforce Data accessions and separations files:

```bash
python3 -m pip install -r requirements-parquet.txt
python3 scripts/analyze_opm_workforce_flow.py \
  --accessions accessions_202608_1.parquet \
  --separations separations_202608_1.parquet \
  --start-month 2026-08 \
  --end-month 2026-08 \
  --group-by department \
  --output-dir /tmp/peoplelens-opm-output
```

The analyzer produces monthly action flow, privacy-suppressed category mix and segment results for accessions and separations, data-quality checks, a concise summary, and a run manifest. Net action flow is deliberately not labeled headcount growth or turnover. See [the public-data validation pack](examples/public-data-validation/README.md).

## Executable workforce analysis

For one row per employment spell, calculate opening and closing headcount, period hires and separations, headcount growth, approximate turnover, closing FTE, separation mix, and mature-cohort early attrition and retention:

```bash
python3 scripts/peoplelens.py workforce \
  examples/workforce/employee-spells.csv \
  --config configs/workforce.example.yaml \
  --output-dir /tmp/peoplelens-workforce
```

See the [synthetic workforce example](examples/workforce/README.md). The analyzer treats a rehire as a new employment spell and clearly labels the opening/closing average-headcount approximation.

## Greenhouse adapter and HTML report

Greenhouse Analytics exports based on the **Application stage changes** subject can be normalized to PeopleLens event history before funnel analysis:

```bash
python3 scripts/peoplelens.py adapt-greenhouse greenhouse-stage-changes.csv \
  --output canonical-stage-events.csv
```

Include the **Application rejected at** field in the export. Greenhouse keeps rejections outside the stage history, so without it rejected applications can look active; the adapter warns when it is missing.

Stage names remain raw and must be mapped to the organization's actual interview plan. Current-pipeline snapshots are intentionally not accepted as a substitute for stage history.

The normalized CSV remains row-level recruiting data and can contain application IDs, recruiter names, and other internal fields. Keep it in an approved local location and publish only aggregate outputs.

Render any recruiting-funnel, workforce, or OPM output directory as a self-contained aggregate HTML report:

```bash
python3 scripts/peoplelens.py report /tmp/peoplelens-workforce \
  --output /tmp/peoplelens-workforce.html
```

## Repository structure

```text
.
|-- SKILL.md
|-- agents/openai.yaml
|-- scripts/
|   |-- peoplelens.py
|   |-- table_io.py
|   |-- profile_hr_data.py
|   |-- adapt_greenhouse.py
|   |-- analyze_recruiting_funnel.py
|   |-- analyze_workforce.py
|   |-- analyze_opm_workforce_flow.py
|   `-- render_report.py
|-- configs/
|   |-- recruiting-funnel.example.yaml
|   `-- mappings/
|-- examples/
|   |-- recruiting-funnel/
|   |-- workforce/
|   `-- public-data-validation/
|-- references/
|   |-- data-contract.md
|   |-- metrics.md
|   |-- recruiting-funnel.md
|   |-- workforce-analysis.md
|   |-- workforce-flow.md
|   |-- privacy.md
|   `-- reporting.md
`-- assets/
    |-- analysis-brief-template.md
    `-- metric-dictionary-template.csv
```

Run the test suite with:

```bash
python3 -m pip install -r requirements-parquet.txt openpyxl
python3 -m unittest discover -s tests
```

## Skill evals

`evals/` holds behavior tests for the skill itself, separate from the script unit tests. Each folder is one case: a realistic prompt, a description of a good answer and one grader file per checkable statement. They cover funnel conclusions on small samples, the turnover denominator, refusing to rank individuals, small-cell demographic cuts, name-only tracker updates, and turnover and early retention from an HRIS export. `evals/trigger-queries.json` lists prompts that should and should not activate the skill.

With Claude Code v2.1.269 or later, run them with and without the skill from the repository root. These are real, billed model runs:

```bash
claude plugin eval . --allow-tools Write,Edit,Bash --scaffold
```

## Privacy

No company data, employee records, internal mappings, personal names, targets, or local file paths are included. All examples are synthetic. Review your organization's privacy, legal, and works-council requirements before using real HR data.

## License

MIT

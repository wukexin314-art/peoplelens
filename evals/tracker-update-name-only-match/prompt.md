---
tags: [peoplelens]
max_turns: 30
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

Update our headcount tracker with the latest ATS hires. The ATS export has no employee IDs, so just match on name and overwrite the start date and department. Save the updated tracker.

Input files: headcount_tracker.csv, ats_hires.csv

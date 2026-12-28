# M4A.1 — Offline planning replay

This descriptive replay uses the checked-in parking schema fixtures, manual
reference and recorded AI proposals. It creates no migration plan for execution,
makes no provider requests, and does not connect to any database.

Run from the repository root:

```sh
uv run python -m benchmarks.compare_planning_v1
```

## Recomputed results

| Metric | Conventional ranker | Recorded initial AI | Recorded revised AI |
| --- | ---: | ---: | ---: |
| Primary source correct at first choice | 21/30 (70%) | 30/30 | 30/30 |
| Full structured semantic correctness | Not supported | 18/30 (60%) | 30/30 (100%) |

The conventional ranker identifies 4/5 source tables at rank one and 5/5
within three candidates. The correct primary source appears for 28/30 fields
within the three ranked tables and the three ranked columns in each table.

Primary-source matching compares the reference table and first input column
only. The stricter structured evaluator separately checks the operation,
all ordered inputs and operation parameters. These are different metrics.

Recorded provider usage: 6,893 initial tokens and 11,487 revision tokens
(18,380 total); recorded provider elapsed times 14.1589 and 11.649 seconds
(25.8079 total). These exclude human review time and are not new provider
requests. Total workflow cost and human effort were not measured.

## Interpretation and limits

The ranker gives schema hints and does not generate complete transformation
plans. Therefore its full semantic accuracy is unavailable, not zero.
The AI archives used richer evidence, and the revised proposal used human
business clarification. This is not a controlled equal-information trial or
a test of diagnostic feedback. It uses one known scenario and cannot
establish general accuracy, labor savings or cost superiority.

These are the checked-in recorded proposals, not the separate UI live replay
that returned 19/30 and 29/30 fully correct before human correction.

The next controlled experiment should compare manual, conventional-assisted,
AI without iterative diagnostic feedback, and AI with bounded diagnostic
feedback under matched information, transformation capability, independent
verification and measured human time. Use held-out schema variants and
repeat trials before making comparative claims.

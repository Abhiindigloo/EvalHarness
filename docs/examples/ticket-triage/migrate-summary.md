# Model evaluation summary

- Task: Classify a support ticket as billing, refund, bug or other
- Run started (UTC): (recorded run)
- Examples: 6 × repeats: 2
- Eligibility: attempt pass rate ≥ 90%; at least 90 days before retirement (as of 2026-12-16)

| Candidate | Model | Pass rate (attempts) | Example pass rate | Errors | Rate-limited | Median latency | p95 latency | Total cost | Cost / passing attempt |
|---|---|---|---|---|---|---|---|---|---|
| current | `legacy-model` | 12/12 (100%) | 6/6 (100%) | 0 | 0 | 201 ms | 203 ms | $0.001613 | $0.000134 |
| successor-a ✅ | `succ-a` | 12/12 (100%) | 6/6 (100%) | 0 | 0 | 101 ms | 101 ms | $0.001008 | $0.000084 |
| successor-b | `succ-b` | 12/12 (100%) | 6/6 (100%) | 0 | 0 | 101 ms | 102 ms | $0.000605 | $0.000050 |
| successor-c ❔ | `succ-c` | 12/12 (100%) | 6/6 (100%) | 0 | 0 | 101 ms | 102 ms | $0.000403 | $0.000034 |

## Coverage and evidence

- **current**: 6 unique examples, 2 configured repeats, 12 completed attempts. Examples: 6 pass, 0 mixed, 0 fail, 0 no data.
- **successor-a**: 6 unique examples, 2 configured repeats, 12 completed attempts. Examples: 6 pass, 0 mixed, 0 fail, 0 no data.
- **successor-b**: 6 unique examples, 2 configured repeats, 12 completed attempts. Examples: 6 pass, 0 mixed, 0 fail, 0 no data.
- **successor-c**: 6 unique examples, 2 configured repeats, 12 completed attempts. Examples: 6 pass, 0 mixed, 0 fail, 0 no data.

Example pass rate = examples where every completed attempt passed ÷ unique examples. Cost per passing attempt is attempt-based.

### By tag

Examples with several tags count in each group, so group totals can overlap.

| Tag | Examples | current | successor-a | successor-b | successor-c |
|---|---|---|---|---|---|
| billing | 1 | 1/1 (100%) | 1/1 (100%) | 1/1 (100%) | 1/1 (100%) |
| bug | 3 | 3/3 (100%) | 3/3 (100%) | 3/3 (100%) | 3/3 (100%) |
| other | 1 | 1/1 (100%) | 1/1 (100%) | 1/1 (100%) | 1/1 (100%) |
| refund | 1 | 1/1 (100%) | 1/1 (100%) | 1/1 (100%) | 1/1 (100%) |

## Eligibility

✅ eligible · ❔ unknown (evidence missing; never counted as a pass) · no mark = ineligible

- **current**: ineligible (min_days_before_retirement fail: retires 2027-01-31 (46 days from 2026-12-16), needs at least 90 days).
- **successor-a**: eligible (all rules pass).
- **successor-b**: ineligible (min_days_before_retirement fail: retires 2027-02-15 (61 days from 2026-12-16), needs at least 90 days).
- **successor-c**: unknown (min_days_before_retirement unknown: no verified retirement date (add lifecycle from the provider's deprecations page)).

## Result

Cheapest eligible candidate on this sample (by cost per passing call): **successor-a**.
Eligibility unknown because evidence is missing (never counted as a pass): successor-c.

## Caveats

- Only 6 examples: treat this as a smoke test, not evidence of fit.
- Deterministic checks verify format and required content, not open-ended quality. Review saved outputs for tasks like writing or summarization.
- Latency is measured from this machine and includes network time.
- Costs use the prices in the config; confirm the source and date before relying on them.

## Data protection

- No personal data or secrets detected in sent inputs by pattern checks (names, addresses and free-text personal details are not detectable this way).
- Model outputs saved in results.json: yes.

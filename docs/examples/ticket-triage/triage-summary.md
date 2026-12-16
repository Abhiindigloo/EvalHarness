# Model evaluation summary

- Task: Classify a support ticket as billing, refund, bug or other
- Run started (UTC): (recorded run)
- Examples: 6 × repeats: 2
- Eligibility: attempt pass rate ≥ 90%; p95 latency ≤ 1,000 ms

| Candidate | Model | Pass rate (attempts) | Example pass rate | Errors | Rate-limited | Median latency | p95 latency | Total cost | Cost / passing attempt |
|---|---|---|---|---|---|---|---|---|---|
| mini | `mini-model` | 10/12 (83%) | 5/6 (83%) | 0 | 0 | 51 ms | 53 ms | $0.000202 | $0.000020 |
| standard ✅ | `std-model` | 12/12 (100%) | 6/6 (100%) | 0 | 0 | 122 ms | 124 ms | $0.000806 | $0.000067 |
| premium ✅ | `big-model` | 12/12 (100%) | 6/6 (100%) | 0 | 0 | 351 ms | 354 ms | $0.006048 | $0.000504 |

## Coverage and evidence

- **mini**: 6 unique examples, 2 configured repeats, 12 completed attempts. Examples: 5 pass, 0 mixed, 1 fail, 0 no data.
- **standard**: 6 unique examples, 2 configured repeats, 12 completed attempts. Examples: 6 pass, 0 mixed, 0 fail, 0 no data.
- **premium**: 6 unique examples, 2 configured repeats, 12 completed attempts. Examples: 6 pass, 0 mixed, 0 fail, 0 no data.

Example pass rate = examples where every completed attempt passed ÷ unique examples. Cost per passing attempt is attempt-based.

### By tag

Examples with several tags count in each group, so group totals can overlap.

| Tag | Examples | mini | standard | premium |
|---|---|---|---|---|
| billing | 1 | 1/1 (100%) | 1/1 (100%) | 1/1 (100%) |
| bug | 3 | 2/3 (67%) | 3/3 (100%) | 3/3 (100%) |
| other | 1 | 1/1 (100%) | 1/1 (100%) | 1/1 (100%) |
| refund | 1 | 1/1 (100%) | 1/1 (100%) | 1/1 (100%) |

## Eligibility

✅ eligible · ❔ unknown (evidence missing; never counted as a pass) · no mark = ineligible

- **mini**: ineligible (min_pass_rate fail: attempt pass rate 83.3%, needs 90%).
- **standard**: eligible (all rules pass).
- **premium**: eligible (all rules pass).

## Result

Cheapest eligible candidate on this sample (by cost per passing call): **standard**.

## Caveats

- Only 6 examples: treat this as a smoke test, not evidence of fit.
- Deterministic checks verify format and required content, not open-ended quality. Review saved outputs for tasks like writing or summarization.
- Latency is measured from this machine and includes network time.
- Costs use the prices in the config; confirm the source and date before relying on them.

## Data protection

- No personal data or secrets detected in sent inputs by pattern checks (names, addresses and free-text personal details are not detectable this way).
- Model outputs saved in results.json: yes.

## Sample failures

- mini / tickets-10 (run 1): missing '"bug"'
- mini / tickets-10 (run 2): missing '"bug"'

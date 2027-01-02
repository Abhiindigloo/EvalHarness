# Example: ticket triage

The files used in the [walkthrough](../../WALKTHROUGH.md). The task: sort support tickets from `evaluations/fixture-repo` into `billing`, `refund`, `bug` or `other`.

| File | What it is |
|---|---|
| [`triage-eval.json`](triage-eval.json) | Example 1: eval config with three candidates, six tickets with checks and tags, and the quality bar `{"min_pass_rate": 0.9, "max_p95_ms": 1000}` |
| [`triage-summary.md`](triage-summary.md) | Its results: pass rates, cost per passing answer, evidence, per-tag results, eligibility |
| [`triage-real-eval.json`](triage-real-eval.json) | The same task for three real Claude models, ready to run with `ANTHROPIC_API_KEY` set: 42 calls, a few cents. It uses the seven tickets that hold no personal data or key |
| [`guards.json`](guards.json) | The routing guards: every live reply must be JSON with a known `category` |
| [`migrate-eval.json`](migrate-eval.json) | Example 2: the same tickets, with a retiring model, three possible successors, each with its `lifecycle`, and a 90-day retirement window |
| [`migrate-summary.md`](migrate-summary.md) | Its results: why `successor-a` is eligible, `successor-b` ineligible and `successor-c` unknown |

Except in `triage-real-eval.json`, the candidates are **mock models** (`base_url` `http://127.0.0.1:8765`) with made-up prices and retirement dates. Those configs only run against the mock provider that the recording script starts. Running them reproduces every number here, offline and with no real keys:

```bash
python3 docs/scripts/record_walkthrough.py . /tmp/mf-demo     # outputs in /tmp/mf-demo/out
```

**To use these configs with real models**, edit each candidate:
- `provider`: `anthropic`, `openai`, `gemini` or `openai_compatible`
- `model`: the exact model ID
- `base_url`: remove it for `anthropic`, `openai` and `gemini`
- `api_key_env`: for example `ANTHROPIC_API_KEY`
- `price_per_million`: from the provider's pricing page, with its URL and the date you checked
- for Example 2, `lifecycle`: from the provider's deprecations page

Then run `eval_models.py <config> --dry-run` before the real run. [Getting started](../../GETTING-STARTED.md) walks through it.

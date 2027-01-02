# Eval config schema (model-finder eval)

A JSON object. Unknown top-level fields are ignored.

| Field | Required | Rules |
|---|---|---|
| `task` | no | Short description, up to 2,000 chars. |
| `settings.max_output_tokens` | yes | Integer 1–64,000. Applied to every candidate. |
| `settings.timeout_s` | no | 1–600, default 60. |
| `settings.temperature` | no | 0–2. Omit for models that reject it (some reasoning models do). |
| `settings.system` | no | System prompt, up to 50,000 chars. |
| `pass_threshold` | no | 0–1, default 1.0. Fraction of calls that must pass every check. Used as the eligibility rule when `eligibility` is not set; when `eligibility` sets no pass-rate rule of its own, an explicitly set `pass_threshold` is added to it as `min_pass_rate`. Eligibility with no pass-rate rule and no `pass_threshold` is rejected, so the pass-rate floor is always one you chose and the 1.0 default is never a hidden floor. |
| `eligibility` | no | Rules a model must meet to be recommended or routed to; see [Eligibility](#eligibility). Default: `{"min_pass_rate": pass_threshold}`. |
| `repeats` | no | 1–10, default 1. Use 3+ for noisy tasks. |
| `candidates` | yes | 1–10 objects, below. |
| `examples` | yes | 1–500 objects, below. |

## Candidate

| Field | Rules |
|---|---|
| `id` | Unique label: letters, digits, `.`, `_`, `-` (max 64). |
| `provider` | `anthropic`, `openai`, `gemini`, or `openai_compatible`. |
| `model` | Exact provider model ID, verified from official docs. |
| `api_key_env` | Name of the environment variable holding the key (UPPER_SNAKE). Required except for keyless `openai_compatible` local servers. |
| `base_url` | Optional for anthropic/openai/gemini (defaults to the official API); required for `openai_compatible`. HTTPS only, except `http://localhost` or loopback IPs. No credentials, query strings, or fragments. |
| `price_per_million` | `null`, or `{"input", "output", "cached_input"?, "source", "checked"}` in USD per million tokens. `source` and `checked` are required. |
| `lifecycle` | `null`, or `{"retires_on": "YYYY-MM-DD", "source", "checked": "YYYY-MM-DD"}` from the provider's official deprecations page for this exact route. All three are required. `"retires_on": null` records that the page was checked and announces no retirement date. The tool never looks dates up or guesses them. `source` must be the web address of that page, and `checked` cannot be in the future. A check older than 90 days still counts, and the reason says to check the page again. |

Fields named `api_key`, `key`, `token`, `secret`, or `authorization` are rejected so keys never live in the file.

### Provider endpoints used

- `anthropic`: `POST {base_url}/v1/messages` with `x-api-key` and `anthropic-version: 2023-06-01`.
- `openai`: `POST {base_url}/v1/chat/completions` with `max_completion_tokens`.
- `gemini`: `POST {base_url}/v1beta/models/{model}:generateContent` with `x-goog-api-key`.
- `openai_compatible`: `POST {base_url}/v1/chat/completions` with `max_tokens` (OpenRouter, Ollama, vLLM, LM Studio, gateways).

Cloud-hosted routes (Bedrock, Vertex AI, Azure OpenAI) are reached through an OpenAI-compatible gateway or proxy; verify that gateway's terms separately.

### Token accounting

- Cached input is separated from uncached input (OpenAI `cached_tokens`, Anthropic `cache_read_input_tokens`, Gemini `cachedContentTokenCount`) and billed at `cached_input` if given, otherwise at the full input price, with a note.
- Gemini thinking tokens and OpenAI reasoning tokens are counted as output, as billed.
- If a provider omits usage, cost is reported as unknown.

## Example

| Field | Rules |
|---|---|
| `id` | Unique, up to 64 chars (defaults to `ex-N`). |
| `input` | The user prompt, up to 200,000 chars. Redacted or synthetic. |
| `checks` | 1–50 checks, all must pass. |
| `tags` | Optional groups for per-tag results, e.g. `["extraction", "hindi"]`. Lowercase letters, digits and `-`, up to 32 chars each (the whole tag must match: no spaces or line breaks), at most 8 distinct tags per example; duplicates are removed and tags are sorted. `untagged` is reserved for examples without tags. |

### Check types

| `type` | Fields | Passes when |
|---|---|---|
| `contains` | `value`, `ignore_case`? | reply includes `value` |
| `not_contains` | `value`, `ignore_case`? | reply does not include `value` |
| `exact` | `value`, `ignore_case`? | trimmed reply equals trimmed `value` |
| `regex` | `pattern` (≤500 chars; a pattern that backtracks exponentially, such as `(a+)+$`, is rejected) | pattern found (first 100,000 chars searched). A pattern with a repeat around a repeat, alternation, lookaround or backreference is matched in a separate process with a 2 s limit; hitting the limit fails the check |
| `json_keys` | `keys` | reply parses as a JSON object (one fenced block allowed) containing every key |
| `max_chars` | `value` | reply length ≤ `value` |

## Outputs

- `results.json` (`schema: model-finder-eval/2`, `schema_version: 2`): settings, configured `repeats`, the `examples` list (id, tags, fingerprint), candidates (env var names only), per-candidate summary with `evidence`, recommendation, and per-call records with tokens, cost, latency, failed checks, errors, and output previews (first 4,000 chars unless `--no-outputs`).
- `summary.md`: table, coverage and evidence (with a by-tag table when examples are tagged), result, caveats, and sample failures.

Version 1 results files (`model-finder-eval/1`) still load in the ranking and routing tools; they have no example list, so tags are empty and fingerprints unknown.

### Example fingerprint

`sha256:` + SHA-256 of the example's normalised input (Unicode NFC, LF line endings, surrounding whitespace trimmed), its validated checks (order does not matter) and its sorted tags. Any change to the input, checks or tags gives a new fingerprint, so two runs are compared example by example only where fingerprints match.

### Evidence per candidate (`summary[].evidence`)

| Field | Meaning |
|---|---|
| `unique_examples`, `configured_repeats`, `scheduled_attempts`, `completed_attempts`, `incomplete_attempts` | Examples vs attempts, e.g. "4 unique examples, 2 configured repeats, 7 completed attempts". |
| `errored_attempts` | Completed attempts that errored; they count as failures. |
| `rate_limited_attempts` | Attempts the provider still answered with HTTP 429 after retries. Their quality was never measured, so they are not completed attempts and not failures: they count as incomplete evidence, and a rate or latency rule they could change comes out `unknown`. |
| `missing_measurements` | Non-errored attempts with no `cost`, `usage` or `latency`. |
| `per_example` | Status per example id: `pass` (every completed attempt passed), `fail` (every completed attempt failed), `mixed`, or `no_data` (no completed attempts). `pass` describes observed attempts only. |
| `statuses`, `example_pass_rate` | Counts of each status; passing examples ÷ unique examples. |
| `by_tag` | Per tag, plus `untagged`: the status counts and example pass rate, and the attempt-level fields above (scheduled, completed, incomplete, errored and rate-limited attempts, missing measurements). An example with several tags counts in each group, so groups can overlap; overall figures always come from unique examples. |

`pass_rate` and `cost_per_pass_usd` are attempt-based (`cost_per_pass_basis: "passing attempts"`). Rate-limited attempts are left out of both: `pass_rate` = passed ÷ (calls − `rate_limited`), and cost covers the attempts that reached the model. Each summary row has `rate_limited`, and each record that ended on HTTP 429 has `error_kind: "rate_limited"` (other failed calls: `"error"`). Version 1 files have no `error_kind`, so every error there still counts as a failure.

## Eligibility

One evaluator decides which models qualify, for the recommendation, `modelfinder_rank_eval_results`, `modelfinder_generate_routing` / `make_routing.py`, and (later) the CI gate. Rules (all optional, at least one; at least one pass-rate rule unless the config sets `pass_threshold`):

| Rule | Meaning |
|---|---|
| `min_pass_rate` | Attempt pass rate (passing attempts ÷ attempts), 0–1. |
| `min_example_pass_rate` | Example pass rate (examples where every attempt passed ÷ unique examples), 0–1. |
| `min_tag_pass_rate` | `{tag: 0–1}`: example pass rate within each tag (`untagged` allowed). |
| `max_p95_ms`, `max_median_ms` | Latency limits in milliseconds. |
| `min_days_before_retirement` | Whole days a model must still be available. Uses the candidate's `lifecycle.retires_on`; closer than this, or already past = `ineligible`; `lifecycle: null` (not verified) = `unknown`; a verified `"retires_on": null` (none announced) passes. Optional `as_of` (`YYYY-MM-DD`). With it, every verdict uses that date, including when the saved results.json is re-read. Without it, `eval_models.py` uses the run's date and records it as `judged_on` (written by the tool, not by you); ranking or routing the saved file later judges the rule again on that day's date (UTC), so a model that has since retired or come inside the minimum is no longer eligible. |
| `require` | Evidence that must be present: any of `cost`, `usage`, `latency`, `complete` (every scheduled attempt finished). |

Each model gets `eligibility: {status, reasons}` in `summary[]`, with one reason per rule (`pass`, `fail` or `unknown`, plus a detail). Precedence: any known rule failure → `ineligible`; otherwise any missing evidence → `unknown`; otherwise `eligible`. Missing evidence is never counted as a pass: when attempts are missing, a rate is checked against its best and worst possible values, and only a result that holds either way is a pass or a fail. An example counts as passing for sure only when all its configured repeats completed and passed. Latency limits stay `unknown` until every scheduled attempt has finished, because a percentile can move either way as attempts arrive. Errored attempts (timeouts included) have no latency: each row stores `latency_bounds_ms`, the median and p95 with those attempts counted as 0 ms (low) and as unbounded (high), and a limit passes only if the high bound is within it, fails if even the low bound exceeds it, and is `unknown` in between. `require: usage` needs at least one successful attempt, so an all-error run is never `eligible`, and `require: complete` needs a known number of scheduled attempts, so version 1 files without `repeats` are `unknown`.

The rules used are stored as `eligibility_rules` in `results.json`. Both MCP tools and `make_routing.py --eligibility rules.json` can re-apply different rules to existing results. Version 1 results files fall back to `pass_threshold`; rules that need per-example evidence come out `unknown` when the file has no records.


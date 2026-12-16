# Model Finder roadmap

## Current release — 1.4.0

Model Finder runs locally over `stdio`. The current release has no hosted MCP endpoint. Use the [local listing fields](listings.md#local-mcp-listing-fields) for directory submissions. A remote service would require a separate product decision.

[1.4.0](https://github.com/Abhiindigloo/EvalHarness/tree/v1.4.0) shipped on 16 December 2026 with **5 skills** and **11 read-only MCP tools**. It adds migration planning, evaluation evidence reports and eligibility rules.

[Release PR #75](https://github.com/Abhiindigloo/EvalHarness/pull/75) records successful reruns of all three 1.3.7 QA cases. Provider read timeouts are recorded per call, regex checks have bounded execution, and generated routers fall back on timeout.

## Retirement QA follow-up

The 16 December report recorded 58 of 59 checks passing on `32b783f`. E28 also reproduces on the shipped tag. These are follow-up proposals.

- **E28** — Reject non-URL sources in new configs and mark them unknown in saved results. Distinguish URL syntax from provider verification. Preserve the full source or report a length error instead of silently truncating it.
- Show known dates for passing models in summaries and rankings. Distinguish unknown dates from no announced retirement. Fix singular “day” wording.
- Explain that automatic routing checks retirement at generation time using UTC unless a date is pinned. Warn about explicit overrides and document when to refresh the chain. Decide whether stale evidence needs a warning.

## Later release

These two QA observations are deferred for later review. They were not classified as bugs.

- Decide how the eval CLI should signal that every call failed. It currently exits with status 0 in that case.
- Review MCP initialization and batching. The server currently accepts requests before `initialize` and accepts batched requests.

Track directory updates and rescans in [listings.md](listings.md).

# Walkthrough: one real session, start to finish

This page follows one complete session with Model Finder 1.4.0, step by step, with the **real output** of each step. New to Model Finder? Read [Getting started](GETTING-STARTED.md) first. It covers installing it and the words used here.

**The setup.** The project is the sample repository in [`evaluations/fixture-repo`](../evaluations/fixture-repo), a small support app. One of its services sorts customer tickets into `billing`, `refund`, `bug` or `other`. The question: *which model is the cheapest one that still sorts tickets correctly?*

> [!IMPORTANT]
> To keep this page reproducible and free, the three candidate models (`mini`, `standard`, `premium`) are **mock models** served on this machine, with made-up prices. Every output below is genuine Model Finder output, but the numbers describe these mock models, not any real provider. With your own project you would list real model IDs and prices, and set your own API keys. To re-create this page, run the scripts in [`docs/scripts`](scripts/).

In an AI coding assistant (Claude Code, Cursor, Codex, Copilot, Gemini CLI), you just ask in plain English and the assistant calls the tools shown below. Each step shows what you might type, the tool the assistant calls, and what comes back.

---

## 1. Find out which models the project uses

> **You:** *Which AI models does this repo use?*

The assistant calls `modelfinder_audit_models`. It reads the code locally and returns file and line locations, never the code itself:

{{file:01-audit.md}}

Already useful on its own: `claude-2.1` and `gpt-3.5-turbo` in `legacy/old_bot.py` are old model IDs worth checking against the providers' deprecation pages. The triage service (`services/triage/classify.py`) is the one we want to make cheaper.

## 2. Draft test examples from the project's own files

> **You:** *Draft eval examples from our prompts and test files.*

The assistant calls `modelfinder_draft_eval_examples`. It finds `evals/tickets.jsonl` and other prompt files, and **drops any example containing personal data or secrets** before you see it:

{{between:02-draft.md:## Eval:### summaries-1}}

*(three more drafts follow: two summary examples and the triage prompt template, which are not used here)*

Five drafts were left out because they held personal data or a secret (two email addresses, a phone number, a PAN and an access key). The six clean tickets become our test set. The assistant then agrees **checks** with you: here, every reply must be JSON with a `category` key, and must name the expected category.

## 3. Build the eval config

> **You:** *Test mini, standard and premium on those six tickets, twice each. I need at least 90% correct and replies under one second.*

The assistant calls `modelfinder_create_eval_config`. It checks everything **before any paid call**: how many calls the run will make, which providers will receive the examples, which keys you need, and whether every price is verified:

{{head:03-config.md:7}}

The quality bar you stated becomes the `eligibility` rule in the config:

```json
"eligibility": {"min_pass_rate": 0.9, "max_p95_ms": 1000}
```

## 4. Dry run (free)

The dry run validates the saved config and makes no calls:

```text
{{file:04-dry-run.txt}}
```

## 5. Run the eval

This is the only step that calls model providers, with **your** keys, so the assistant asks before running it. Here it calls the local mock models:

```text
{{head:05-eval-run.txt:14}}
  … (36 calls in all)
{{tail:05-eval-run.txt:1}}
```

`mini` failed one ticket both times: *"Exported PDF invoices are missing the GST number."* It filed this bug report as `billing`. The run writes `results/results.json` and a readable `results/summary.md`:

{{between:05-summary.md:| Candidate:## Caveats}}

## 6. Rank the results

> **You:** *Which one should we use?*

`modelfinder_rank_eval_results` ranks by **cost per passing answer**, not by price alone. A cheap model that fails often is not a cheap solution:

{{file:06-rank.md}}

`mini` is the cheapest per call, but it missed the 90% bar, so it is not eligible. `standard` is the cheapest model that meets your rules. `premium` passes too, but it costs about 7× more per passing answer and is no more reliable, so it is marked *dominated*.

## 7. Check how much evidence backs the pick

> **You:** *How sure can we be?*

`modelfinder_evidence_report` shows what the decision rests on: examples vs attempts, every rule's outcome, and per-tag results. A model with missing evidence is `unknown`, never a pass.

{{file:07-evidence.md}}

Six examples is a smoke test, not proof. Before switching a production workload, add more real tickets, especially the `bug` kind that `mini` got wrong.

## 8. Generate routing: cheapest first, with a fallback

> **You:** *Set up routing: standard first, premium as a fallback, and escalate if a reply isn't valid JSON with a known category.*

The **guards** are generic checks run on every live reply (`guards.json`):

```json
{"checks": [{"type": "json_keys", "keys": ["category"]},
            {"type": "regex", "pattern": "\"category\":\\s*\"(billing|refund|bug|other)\""}]}
```

```text
{{file:09-make-routing.txt}}
```

This writes `routing/routing.json`, a LiteLLM config (`routing/litellm.config.yaml`) and a small standalone router (`routing/router.py`). Nothing is deployed.

## 9. Try the router

```text
{{file:10-router.txt}}
```

`standard` answered and passed the guards, so there was no escalation. If it had errored, returned an empty reply or failed a guard, the router would have retried with `premium` and reported why.

---

## What you end up with

- An inventory of every model ID in the project, with locations.
- A test set built from your own data, with personal data removed.
- Results that show, for each model, whether it met your rules, why, and on how much evidence.
- A routing setup you can review, test and adopt yourself. Model Finder never changes your code or your active model.

Next: [Getting started](GETTING-STARTED.md) · [README](../README.md) · [eval config reference](../skills/eval-models/references/config-schema.md)

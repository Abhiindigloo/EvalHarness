# Walkthrough: one real session, start to finish

This page follows one complete session with Model Finder 1.4.0, step by step, with the **real output** of each step. Example 1 picks the cheapest model that is good enough; [Example 2](#example-2-the-model-you-use-is-being-retired) plans a move off a model that is being retired. New to Model Finder? Read [Getting started](GETTING-STARTED.md) first. It covers installing it and the words used here.

**The setup.** The project is the sample repository in [`evaluations/fixture-repo`](../evaluations/fixture-repo), a small support app. One of its services sorts customer tickets into `billing`, `refund`, `bug` or `other`. The question: *which model is the cheapest one that still sorts tickets correctly?*

> [!IMPORTANT]
> To keep this page reproducible and free, all candidate models (`mini`, `standard` and `premium`, and in Example 2 `current` and `successor-a/b/c`) are **mock models** served on this machine, with made-up prices and retirement dates. Every output below is genuine Model Finder output, but the numbers describe these mock models, not any real provider. With your own project you would list real model IDs and prices, and set your own API keys. To re-create this page, run the scripts in [`docs/scripts`](scripts/).

In an AI coding assistant (Claude Code, Cursor, Codex, Copilot, Gemini CLI), you just ask in plain English and the assistant calls the tools shown below. Each step shows what you might type, the tool the assistant calls, and what comes back.

---

**Example 1: the cheapest model that is good enough.**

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

`mini` is the cheapest per call, but it missed the 90% bar, so it is not eligible. `standard` is the cheapest model that meets your rules. `premium` passes too, but it costs about 7.5× more per passing answer and is no more reliable, so it is marked *dominated*.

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

## Example 2: the model you use is being retired

Same project, a new situation: the provider has announced that the model the triage service uses (`current` here) retires on **31 January 2027**. You want a replacement that is at least as good on your tickets **and** that will still be around for a while.

> **You:** *Our triage model retires on 31 January. Test successor-a, successor-b and successor-c against it on the same tickets. A replacement must be at least 90% right and have 90+ days left.*

The `migrate-model` skill guides this. Each candidate carries its **`lifecycle`**, copied from the provider's deprecations page with the link and the date it was checked (synthetic here). Model Finder never guesses a retirement date:

| Candidate | `lifecycle` |
|---|---|
| current | `retires_on: 2027-01-31` |
| successor-a | `retires_on: null`: the page was checked and announces no retirement |
| successor-b | `retires_on: 2027-02-15` |
| successor-c | `lifecycle: null`: nobody checked |

The retirement window becomes one more eligibility rule. `as_of` fixes the planning date; without it, the run's date is used and saved results are judged again on later days:

```json
"eligibility": {"min_pass_rate": 0.9, "min_days_before_retirement": 90, "as_of": "2026-12-16"}
```

{{head:11-migrate-config.md:7}}

After the run (48 calls), every candidate classified every ticket correctly, so quality alone can't separate them. The retirement rule does:

{{between:12-migrate-summary.md:## Eligibility:## Result}}

`modelfinder_rank_eval_results` puts it together:

{{file:13-migrate-rank.md}}

What to read from this:
- **successor-a** is the replacement to plan for. It passes your quality bar, and its provider's page, checked on a known date, announces no retirement.
- **successor-b** is cheaper but retires 61 days from the planning date, so switching to it would mean planning another migration soon. It is `ineligible`, not hidden: change the window and it comes back.
- **successor-c** is the cheapest, but nobody checked its lifecycle, so it is `unknown`, never a silent pass. Check its deprecations page, add `lifecycle`, and re-rank the saved results. You don't need to run it again.
- **current** fails its own retirement window, which is the point of the exercise.

The migrate-model skill then plans the switch (where `current` is used, from the audit in step 1, and what to change). It does not make the change for you.

---

## What you end up with

- An inventory of every model ID in the project, with locations.
- A test set built from your own data, with personal data removed.
- Results that show, for each model, whether it met your rules, why, and on how much evidence.
- A routing setup you can review, test and adopt yourself. Model Finder never changes your code or your active model.

Next: [Getting started](GETTING-STARTED.md) · [README](../README.md) · [eval config reference](../skills/eval-models/references/config-schema.md)

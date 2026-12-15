---
name: migrate-model
description: Plan a move off an AI model that is being retired, deprecated or sunset, using the user's own examples. Finds every place the retiring model ID is used, records verified retirement dates, tests replacements against the user's quality rules with a minimum-days-before-retirement rule, and reports each candidate as eligible, ineligible, unknown or untested before generating new routing. Use whenever the user says a provider is retiring, deprecating or shutting down a model, a model ID stopped working or will stop on a date, an AI feature broke after a model was removed, or asks what should replace a model or how to migrate from one model to another, even if they don't say "migration". Never looks dates up, never switches models or deploys anything.
metadata:
  author: Indigloo
  homepage: https://github.com/Abhiindigloo/EvalHarness
---

# Migrate off a retiring model

Turn "my model is going away" into a tested replacement. This skill strings the existing steps together for one purpose: find where the retiring model is used, test replacements on the user's own examples, and keep anything that retires too soon out of the pick. It adds no new network access: dates come from the user or the provider's official pages, never from memory, and model calls happen only when the user runs the eval.

## Workflow

1. **Find every use of the retiring model.** In a repository, call the `modelfinder_audit_models` MCP tool (or run `python3 ../eval-models/scripts/repo_scan.py audit .` from this skill's folder). It lists each model ID with its provider family, route hints, file:line locations and whether the ID is hard-coded or an environment-variable default. Confirm with the user which ID and route are retiring; the same family can retire on one route (for example Bedrock) and not another. The audit does not know retirement status, so never infer it from the inventory or from memory.

2. **Record the retirement date from an official source.** Ask the user for the provider's deprecations page for that exact route, or for the date they were given, and record it as `lifecycle` on the candidate:

   ```json
   "lifecycle": {"retires_on": "2027-03-31", "source": "https://<provider>/deprecations", "checked": "2026-12-16"}
   ```

   All three fields are required. If nobody can confirm a date, leave `lifecycle` as `null`: the model is then reported as `unknown` under the retirement rule, never as safe. Do not guess a date, and say plainly when a date is the user's statement rather than a page you were shown.

3. **Choose replacements.** Use find-model for a shortlist, or the user's own list: usually the provider's suggested successor plus one or two alternatives on routes the user can use. Record each replacement's own `lifecycle` when its retirement date is published; otherwise `null`. A suggested replacement is untested until it has run on the user's examples, however official the suggestion.

4. **Reuse the examples.** If the project already has an eval config or saved results for this task, reuse the same examples and checks so the new run is comparable; example fingerprints in results.json show whether two runs used identical examples. Otherwise build examples with eval-models (step 2 of its workflow), drafting them from the repository's prompts where possible.

5. **Set the rules.** Put the user's quality bar and a retirement window together in `eligibility`:

   ```json
   "eligibility": {"min_pass_rate": 0.9, "min_days_before_retirement": 90}
   ```

   Agree the window with the user (90 days is a common starting point, not a rule). The retiring model itself then comes out `ineligible` once it is inside the window, and so does any replacement that retires soon after. Leave `as_of` out: the eval run records its own date with the rules, so the saved verdicts stay the same when the results are re-read later.

6. **Include the retiring model while it still answers.** Keep it in the run as the baseline so the replacements can be read against today's behaviour. If it has already stopped working, leave it out, say that the baseline is unavailable, and judge the replacements on the absolute rules only. Saved results from an earlier run can be shown beside the new ones only when the example fingerprints match.

7. **Dry run, then consent.** Follow eval-models: write the config (`modelfinder_create_eval_config`), validate it (`modelfinder_validate_eval_config`), run `python3 ../eval-models/scripts/eval_models.py config.json --dry-run`, then state the number of calls, the providers that receive the examples and the cost, and run only after the user agrees.

8. **Report each candidate.** Use summary.md, `modelfinder_rank_eval_results` and `modelfinder_evidence_report`. Give every candidate one status with its reasons:
   - **eligible**: met every rule, including the retirement window;
   - **ineligible**: a known rule failed (quality, latency, or it retires inside the window);
   - **unknown**: evidence is missing (no verified retirement date, incomplete attempts); never treat it as a pass;
   - **untested**: considered but not run.

   Lead with the cheapest eligible replacement, then the others, then the caveats (sample size, what the checks cannot judge, unknown costs or dates).

9. **Plan the switch, don't make it.** List the file:line locations from step 1 that would change, and suggest moving hard-coded IDs into configuration so the next migration is one edit. Offer route-models to build a cheapest-first chain from the new results, with a fallback that is not inside the retirement window. Recommend re-running this eval before the retirement date and after any prompt change. Do not edit the user's code, change any default model, deploy anything or claim the migration is done.

## When code cannot run here

If the host cannot execute code or reach the network, give the user the finished config with the lifecycle fields and rules, and the exact commands to run locally, and offer to read results.json when they share it. Never present predicted results as measured ones.

## Guarantees and limits

- Model Finder never looks up retirement dates, never bundles them, and runs no alert service: dates come only from the user or official pages they supply, with `source` and `checked` recorded.
- A missing date is `unknown`, never a pass. The retirement rule uses whole days from the run's date.
- The MCP tools named here never call providers, read keys or write files. Only `eval_models.py` calls providers, and only when the user runs it, with keys read from environment variables.
- The skill only advises: no code edits, no default-model changes, no deployment.

---
name: migrate-model
description: Plan a move off an AI model that is being retired, deprecated or sunset, using the user's own examples. Locates where the retiring model ID is used, records retirement dates confirmed by an official notice, tests replacements against the user's quality rules with a minimum-days-before-retirement rule, and reports each candidate as eligible, ineligible, unknown or untested before planning new routing. Use whenever the user says a provider is retiring, deprecating or shutting down a model, a model ID stopped working or will stop on a date, an AI feature broke after a model was removed, or asks what should replace a model or how to migrate from one model to another, even if they don't say "migration". Never looks dates up, never switches models or deploys anything.
metadata:
  author: Indigloo
  homepage: https://github.com/Abhiindigloo/EvalHarness
---

# Migrate off a retiring model

Turn "my model is going away" into a tested replacement. This skill strings the existing steps together for one purpose: locate where the retiring model is used, test replacements on the user's own examples, and keep anything that retires too soon out of the pick. It adds no new network access: retirement dates come only from official notices the user supplies, never from memory, and model calls happen only when the user runs the eval.

## Workflow

1. **Locate the retiring model.** In a repository, call the `modelfinder_audit_models` MCP tool, or from the repository root run `python3 <eval-models skill folder>/scripts/repo_scan.py audit .` (the path argument is resolved from the current directory, so pass the repository, never the skill's own folder). It lists each recognised model ID literal with its provider family, route hints, file:line locations and whether it is hard-coded or an environment-variable default. Treat it as a starting point, not a complete list:
   - follow `pagination.next_offset` until `has_more` is false;
   - an ID lists at most 20 locations, and `truncated: true` means files were skipped, so search the repository for the exact ID as well;
   - IDs built at runtime, read from deployment configuration, secrets managers, gateways or environment files are not in the audit: ask the user where else the model is set.

   Confirm with the user which ID and route are retiring; the same family can retire on one route (for example Bedrock) and not another. The audit does not know retirement status, so never infer it from the inventory or from memory.

2. **Record the retirement date only from an official notice.** Ask for the provider's deprecations page for that exact model and route, or the provider's written notice to the user, and record it as `lifecycle` on the candidate:

   ```json
   "lifecycle": {"retires_on": "2027-03-31", "source": "https://<provider>/deprecations", "checked": "2026-12-16"}
   ```

   All three fields are required. A date the user remembers or heard second-hand is a planning note, not a verified date: keep it in the plan, leave `lifecycle` as `null`, and the model is reported as `unknown` under the retirement rule. Never guess a date, and never mark a date verified that you were not shown evidence for.

3. **Choose replacements.** Use find-model for a shortlist, or the user's own list: usually the provider's suggested successor plus one or two alternatives on routes the user can use. Record each replacement's own `lifecycle` from its official deprecations page: the published retirement date, or `"retires_on": null` with `source` and `checked` when the page was checked and announces none (this passes the retirement rule). Use `lifecycle: null` only when the page was not checked; that replacement is then `unknown` under the rule. A suggested replacement is untested until it has run on the user's examples, however official the suggestion.

4. **Reuse the test suite.** If the project has the original eval config, reuse it so the new run uses the same examples, checks, system prompt and settings. `results.json` alone is not enough: it keeps example IDs, tags and fingerprints, not the inputs or checks, so it cannot rebuild the suite. Fingerprints show whether two runs used identical examples; compare the stored `settings` and `repeats` separately before reading two runs side by side. With no config, build examples with eval-models (step 2 of its workflow), drafting them from the repository's prompts where possible.

5. **Set the rules.** Put the user's quality bar and a retirement window together in `eligibility`:

   ```json
   "eligibility": {"min_pass_rate": 0.9, "min_days_before_retirement": 90}
   ```

   Agree the window with the user (90 days is a common starting point, not a rule). The retiring model itself comes out `ineligible` once it is inside the window, and so does any replacement that retires soon after. Leave `as_of` out of the eval config: the run records its own date with the rules, so saved verdicts stay the same when the results are re-read later.

   Most current models have no announced retirement date, so a replacement often comes out `unknown` under this rule even though it is not retiring. Treat that one case separately: when the retirement rule is a replacement's only `unknown` reason ("no verified retirement date") and every other rule passes, it **passes quality, no announced retirement**. It can be recommended and routed to, with that caveat stated. Any other `unknown` (incomplete attempts, unknown cost, errored attempts without latency) still blocks it, and this never applies to the retiring model.

6. **Include the retiring model only on its own route.** Keep it in the run as the baseline while it still answers, but only if the eval can reach that exact route: the eval script calls Anthropic, OpenAI and Gemini directly, and anything else (Bedrock, Vertex AI, Azure, other gateways) only through an OpenAI-compatible endpoint the user already uses. Never substitute the same model on a different route as if it were the baseline; if that is the only option, add it as a separate, clearly named candidate. If the original route can't be reached or the model has stopped working, leave it out, say that the baseline is unavailable, and judge the replacements on the absolute rules only.

7. **Dry run, then consent.** Follow eval-models: write the config (`modelfinder_create_eval_config`), validate it (`modelfinder_validate_eval_config`), dry-run `eval_models.py` from the eval-models skill folder, then state the number of calls, the providers that receive the examples and the cost, and run only after the user agrees.

8. **Report each candidate.** Use summary.md, `modelfinder_rank_eval_results` and `modelfinder_evidence_report`. Give every candidate one status with its reasons:
   - **eligible**: met every rule, including the retirement window;
   - **ineligible**: a known rule failed (quality, latency, or it retires inside the window);
   - **passes quality, no announced retirement**: every rule passed except that no official retirement date exists (step 5);
   - **unknown**: other evidence is missing (incomplete attempts, unknown cost); never treat it as a pass;
   - **untested**: considered but not run.

   Lead with the cheapest eligible replacement (or, if none, the cheapest that passes quality with no announced retirement, saying so), then the others, then the caveats (sample size, what the checks cannot judge, unknown costs or dates, references the audit may have missed).

9. **Plan the switch, don't make it.** List the locations to change (from step 1, plus any the user named), and suggest moving hard-coded IDs into configuration so the next migration is one edit. For new routing, ask the planned switch date, then build the chain from the replacements only:
   - first re-rank with the same rules and `as_of` set to the switch date (`modelfinder_rank_eval_results` with `eligibility`), and note which replacements are still eligible, or pass quality with no announced retirement, on that date; one that retires soon after the switch drops out here;
   - then build the chain only from those (`make_routing.py --eligibility rules.json --chain <ids>`, or `modelfinder_generate_routing` with `eligibility` and `chain`). An explicit chain is used as given and is not filtered by eligibility, so never list the retiring model, even if it still passes today, or a replacement that is neither eligible nor passing quality with no announced retirement on the switch date; keep their results in the report only;
   - if no replacement qualifies on the switch date, say so and stop: no routing.

   Recommend re-running this eval before the retirement date and after any prompt change. Do not edit the user's code, change any default model, deploy anything or claim the migration is done.

## When code cannot run here

If the host cannot execute code or reach the network, give the user the finished config with the lifecycle fields and rules, and the exact commands to run locally, and offer to read results.json when they share it. Never present predicted results as measured ones.

## Guarantees and limits

- Model Finder never looks up retirement dates, never bundles them, and runs no alert service. `lifecycle` holds only dates confirmed by an official notice, with `source` and `checked`; anything else stays a planning note and the model stays `unknown`.
- A missing date is `unknown`, never a pass. The retirement rule uses whole days from the run's date, or from the `as_of` you set for the switch.
- The audit is a starting point: it recognises quoted model ID literals, pages its results, caps locations per ID and skips secret-like files, so confirm the full list with the user and a direct search.
- The MCP tools named here never call providers, read keys or write files. Only `eval_models.py` calls providers, and only when the user runs it, with keys read from environment variables.
- The skill only advises: no code edits, no default-model changes, no deployment.

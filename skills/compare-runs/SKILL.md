---
name: compare-runs
description: Show what changed between two eval runs after a model switch, a prompt edit or a settings change - which examples got worse, which got better, and the change in cost and latency. Use when the user asks "did the new model or prompt break anything", wants a before-and-after or regression check, or has two results.json files. Never switches models.
metadata:
  author: Indigloo
  homepage: https://github.com/Abhiindigloo/EvalHarness
---

# Compare two eval runs

Answer one question: did this change make anything worse?

## Workflow

1. **Get two runs of the same examples.** Before the change, keep the `results.json` that eval-models wrote. After it, run the same config again into another folder, for example `--out after`. Change one thing at a time, or the comparison cannot say what caused a difference. With no earlier run, run the old version first. To compare two models that were in one run, that single file is enough.

2. **Compare.** Call the `modelfinder_compare_runs` MCP tool with `before` and `after` (the full JSON objects), or run `python3 <eval-models skill folder>/scripts/run_analysis.py compare before/results.json after/results.json`. By default every model id found in both runs is compared. For different models, add `before_model` and `after_model` (`--before-model`, `--after-model`).

3. **Read the verdict.**
   - `got_worse`: at least one example that passed now fails, or passes only sometimes.
   - `not_worse`: no compared example got worse.
   - `cannot_tell`: an example has no result, for example after a rate limit, or the runs share no examples. Run again. Never report this as a pass.

4. **Look at what broke.** Lead with the examples that got worse, then the ones that got better, then cost and latency. Show the user the two replies for each broken example if the runs saved them. For causes, use fix-failures.

5. **Recommend.** One broken example can matter more than a better average, so ask the user how important each one is. When the result says the difference could be chance, say so, and suggest more examples or `repeats` of 3 or more.

## What is compared

- Examples are matched by their content, not their id. An edited example, or one with changed checks or tags, is listed as `changed` and left out.
- Cost and latency cover only the examples both runs share.
- Settings that differ are named, without their values.
- Runs from before 1.4.0 have no fingerprints and cannot be matched with another run. Run them again.

The result covers these examples and checks only. It is not proof of equal quality elsewhere. Do not change the user's model, prompt or code without their approval.

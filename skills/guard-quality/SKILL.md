---
name: guard-quality
description: Set up a CI or pre-release check that blocks a prompt or model change when it breaks examples that passed before. Use when the user wants evals in CI, a quality gate, regression protection for prompts, or to stop a bad prompt or model change from shipping. Prepares the files - the user adds the keys and turns it on.
metadata:
  author: Indigloo
  homepage: https://github.com/Abhiindigloo/EvalHarness
---

# Guard quality in CI

Run the eval on every change to a prompt or model, compare it with an accepted baseline, and fail the build when an example got worse.

## Before you start

The user needs an eval config that passes today (see eval-models). Each CI run calls the providers and costs money. Work out the calls per run (`--dry-run` prints them), estimate the monthly cost with `modelfinder_estimate_cost`, and get approval before adding anything.

## Workflow

1. **Record the baseline twice.** Run the config two times with `--no-outputs`, into `evals/baseline` and `evals/check`, and compare them. An example that changes between two identical runs is unstable and would fail builds at random: make its check clearer, raise `repeats`, or leave it out of the gate. Then delete `evals/check`.

2. **Read the baseline before committing it.** Even with `--no-outputs`, `results.json` holds the system message, the check texts and the model IDs. Do not commit it to a public repository if any of that is private.

3. **Add the scripts.** Copy `eval_models.py`, `run_analysis.py`, `repo_scan.py` and `mf_core.py` from the eval-models skill's `scripts` folder into `evals/tools/` and commit them. They use only the Python standard library, so CI installs nothing and runs code the user has reviewed. Copy all four again when updating Model Finder.

4. **Add the check.** For GitHub Actions, adapt this:

   ```yaml
   name: eval-gate
   on:
     pull_request:
       paths: ["prompts/**", "evals/**"]
   permissions:
     contents: read
   jobs:
     gate:
       runs-on: ubuntu-latest
       timeout-minutes: 20
       steps:
         - uses: actions/checkout@v4
           with: {persist-credentials: false}
         - uses: actions/setup-python@v5
           with: {python-version: "3.12"}
         - env:
             ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
           run: |
             python evals/tools/eval_models.py evals/config.json --out evals/current --no-outputs
             python evals/tools/run_analysis.py compare evals/baseline/results.json evals/current/results.json --fail-if-worse
   ```

   The eval config holds its own copy of the prompt, so make sure it is updated together with the prompt the product uses.

5. **Explain the result.** Exit code 0 means nothing got worse. 1 means an example got worse, or could not be measured, for example after a rate limit. 2 means the input could not be read. To see why an example failed, use fix-failures.

6. **Update the baseline on purpose.** When a change is accepted, commit the new baseline in the same pull request, so that reviewers see it. Never update it automatically, and never to turn a failing build green.

## Safety

- Keys live in the CI system's secret store and are passed as environment variables. Never write one into a file.
- Do not use `pull_request_target` to run code from a fork: it would give a stranger's change access to the keys. Without it, GitHub passes no secrets to pull requests from forks, so this check fails there and a maintainer has to run it.
- Prepare the files and let the user add the secret and turn on the required check. Do not push, merge or change repository settings without approval.

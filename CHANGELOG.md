# Changelog

## 1.4.1 (unreleased)

- **New tool, `modelfinder_compare_runs`**: compares two eval runs, or two models in one run, and lists the examples that got worse or better, with the change in cost and latency. Examples are matched by content, so an edited one is set aside rather than compared. When a result is missing, the verdict is `cannot_tell`, never a pass.
- **New tool, `modelfinder_explain_failures`**: groups failed examples by cause (a failed check, a cut-off reply, a provider error) with a next step, and points out examples that every model fails.
- **New skills**: `compare-runs`, `fix-failures` and `guard-quality`. The last one prepares a CI check that fails when a change breaks examples that passed before. Both tools also run from a terminal: `run_analysis.py compare` and `run_analysis.py failures`.
- **Load only some tools**: `--tools audit_models,compare_runs`, or `MODEL_FINDER_TOOLS`, loads only the tools you name. Three tools take about 1,300 tokens of context instead of 6,300.
- **Shorter tool descriptions**: all 13 tools now take less context than the 11 tools of 1.4.0 did.
- **Error codes**: a tool error now starts with a code, such as `Error [invalid_path]:`, where it used to start with `Error:`. [docs/ERRORS.md](docs/ERRORS.md) says what to do for each.
- **Call log**: `MODEL_FINDER_LOG=1` writes one line per tool call to stderr, never the arguments. Off by default.
- **Stricter inputs**: `settings` and `eligibility` are described field by field. **A misspelled setting is now refused**, such as `max_tokens` for `max_output_tokens`. It was ignored before, so the run used the default.
- **Notice before breaking changes**: [SUPPORT.md](SUPPORT.md) promises at least 30 days' notice, with a date, before something is removed or renamed.
- **llms.txt**: a short guide to the docs and tools, for AI agents.
- **Wrong project scanned**: a scan sent before the app had named its project folder used the folder the server was started in, so it failed or could read another project. It now waits for the folder, for up to 3 seconds. In 1.4.0 too.
- **Personal data scan**: a payment card, Aadhaar number or UPI ID followed by a full stop was missed, so "Card 4111 1111 1111 1111." came back clean. All are now found, also after an abbreviation such as "no.". The same check guards eval runs, example drafts and the router, so **re-scan text that 1.4.0 or earlier reported as clean**. Found by ANG skills.
- **New in the scan**: GSTIN, checked by its last character, because it contains the holder's PAN and came back clean before. Indian mobile numbers are also found with other spacing, such as `+91 9876 543 210` and `9876-543-210`. **Eval runs now stop on a GSTIN** unless you pass `--allow-personal-data`, as they already do for a PAN.
- **Cards next to other numbers**: a card followed by its expiry date or CVV (`4111 1111 1111 1111 08/29`), or placed after another number, was missed (checked in 1.3.5 and 1.4.0). It is found now.
- **Numbers known by their label**: passport, bank account and patient numbers are found when a label such as `passport no`, `a/c` or `MRN` comes before them. Stripe and GitLab keys count as secrets. **Eval runs now stop on these too**; `--allow-personal-data` allows the numbers, never the keys.
- **MCP**: a tool call whose `arguments` is `[]`, `""`, `0` or `false` is now refused. It was read as no arguments and could succeed.
- **Claude directory**: `tools/build_claude_directory.py` builds a clean copy of the plugin with only the files users need, and checks it against the directory's published rules. The icon is now `.claude-plugin/icon.png`.
- **Privacy, terms and data protection**: they now cover the hosted demo on Hugging Face. They said Indigloo ran no hosted service.
- **SECURITY.md**: 1.4.x is the supported version, and the hosted demo and website are in scope.
- **README**: local stdio comes first and the hosted demo is marked optional. Lists the demo and ChatGPT. Every link is absolute, so they also work on PyPI. Both logos are now under 256 KiB.
- **MCP robustness**: a deeply nested message, or a number with thousands of digits, ended the server; both are now a parse error and the session continues. NaN and Infinity are a tool error instead of a reply that is not JSON. A batch is always answered with an array. The server exits quietly when the client goes away or on Ctrl-C, and works when the host passes no home folder (Windows).
- **Repository scans**: a named pipe no longer blocks a scan, and one unreadable JSON file no longer fails it.
- **Prompt injection**: file names, draft text and reference outputs are shown so that they cannot add lines, headings or links to a report. Control characters and text-direction overrides in file names are escaped.
- **Keys**: a provider reply that repeats the API key has it redacted before results are saved, and a `base_url` error no longer repeats the address.
- **Retirement evidence**: `lifecycle.source` must be a web address, and a page `checked` in the future is `unknown`. **Check your configs**: a source such as "OpenAI docs" was accepted before. A check older than 90 days is pointed out without changing the verdict.
- **Explicit routing chains**: the notes name every listed model that is ineligible or unknown, with the reason. A repeated id is refused.
- **Packaging**: only approved files that git tracks can be packaged. Links at any level, and files containing a key, are refused. `tests/check_package.py` checks both built packages against the source and runs all 13 tools from the installed wheel, on every push and before anything is published. The source archive no longer includes five README files from `docs/`, `evaluations/` and `tools/`.
- **Tests**: 281, up from 105. CI adds Windows, macOS and Python 3.10 to 3.14, plus a coverage report.
- **Listings**: `docs/LISTINGS.md` says what to enter in a marketplace form, with the current website and policy addresses.
- **Release verification**: `docs/RELEASE-VERIFICATION.md` explains how to check a release with PyPI provenance, checksums, the source commit or a rebuild.

## 1.4.0 (2026-12-16)

Step 1 of 1.4.0: results schema v2.

- **Example tags**: optional `tags` on each eval example (lowercase `[a-z0-9-]`, up to 32 chars, at most 8; de-duplicated and sorted; `untagged` reserved). `modelfinder_create_eval_config` keeps them.
- **Results schema v2** (`model-finder-eval/2`, `schema_version: 2`): `results.json` now lists the examples with their tags and a fingerprint (SHA-256 of normalised input, checks and tags), and records the configured `repeats`.
- **Coverage and evidence per model**: unique examples vs configured repeats vs completed attempts, errored attempts (counted as failures), missing cost/usage/latency, a pass / fail / mixed / no-data status per example, the example pass rate, and the same per tag. `summary.md` gains a "Coverage and evidence" section and a by-tag table. Cost per pass stays attempt-based and is now labelled so.
- **Compatibility**: ranking and routing accept both version 1 and version 2 results files; ranking, the recommendation and routing are unchanged.

Step 2b of 1.4.0: model retirement as an eligibility rule.

- **`lifecycle` on candidates**: optional `{retires_on, source, checked}` from the provider's official deprecations page. Stored in each `results.json` summary row. Never looked up automatically. `"retires_on": null` records that the page was checked and announces no retirement date; it passes the retirement rule, while `lifecycle: null` (not verified) stays `unknown`.
- **`min_days_before_retirement` rule** (optional `as_of`): a model retiring sooner, or already retired, is `ineligible`; no verified date is `unknown`, never eligible. Ranking, recommendation and routing pick it up through the shared evaluator.
- **Retirement verdicts follow the calendar**: without `as_of`, `eval_models.py` judges the rule on the run's date and records it as `judged_on`. Ranking or routing a saved results.json later judges the rule again on that day's date, so a model that has since retired or come inside the minimum is dropped. A user-set `as_of` fixes the date and is always kept. `summary.md` lists the rule in its Eligibility line.

Step 2 of 1.4.0: shared eligibility evaluator.

- **Eligibility rules** (`eligibility` in the eval config): minimum attempt and example pass rates, per-tag example pass rates, p95 and median latency limits, and required evidence (`cost`, `usage`, `latency`, `complete`). Without rules, eligibility is the existing `pass_threshold`, so results are unchanged.
- **Three outcomes with reasons**: each model is `eligible`, `ineligible` (a known rule failure) or `unknown` (evidence missing, never counted as a pass), with one reason per rule. Missing attempts are handled by checking a rate's best and worst possible values.
- **One evaluator everywhere**: the recommendation, `modelfinder_rank_eval_results`, `modelfinder_generate_routing` and `make_routing.py` use it. Both tools take an optional `eligibility` argument, and `make_routing.py --eligibility rules.json` re-applies different rules to an existing run. `summary.md` gets an Eligibility section, and the ranking shows eligibility and its open rules.

Step 3 of 1.4.0: coverage and evidence report.

- **New MCP tool `modelfinder_evidence_report`**: for a finished eval run (v1 or v2 results), shows how much evidence backs each model: unique examples vs configured repeats vs completed attempts, pass / fail / mixed / no-data examples, errors and missing cost / usage / latency, per-tag figures, and the eligibility verdict with every rule's reason. It accepts optional `eligibility` rules and a `candidates` filter, and adds file-level notes (v1 limits, missing records). Counts are always shown; there is no sample-size cutoff.
- **Ranking shows evidence too**: each ranked model carries `evidence_summary` and `example_pass_rate`, and the markdown table has an Evidence column.
- **One fallback everywhere**: results with no stored rules and no `pass_threshold` use each model's recorded `meets_threshold` in ranking, routing and the report alike, and the rules actually applied are echoed back.

Eligibility fixes from review.

- **Regex checks cannot hang**: a regex check or guard whose matching time grows exponentially (nested or overlapping repeats such as `(a+)+$` or `(a|a)*$`) is rejected when the config, guards or `modelfinder_check_output` call is validated. Simple patterns are accepted at once; a pattern in which a repeat wraps another repeat, an alternation, a lookaround or a backreference is probed in a separate Python process with a 3-second limit, so the check itself can never hang. Because a probe is a sample, matching is time-limited too: such a pattern runs in a separate process stopped after 2 seconds, and a reply that hits the limit fails the check (the router escalates), so `^prefix(a+)+$` cannot hang a run either. Before, one such pattern could stall an eval run, the router or the MCP server on an unlucky reply. Found in a QA pass on 1.3.7.
- **Empty page label**: an `offset` past the end of an MCP list now says "Showing none of N" instead of "Showing 0-10000 of N".
- **Pass-rate floor kept**: rules that set no pass-rate rule (for example only `max_p95_ms`) keep an explicitly set `pass_threshold` as `min_pass_rate`; with neither, the rules are rejected, so the floor is always one you chose (the 1.0 default is never a hidden floor). A rule set that still checks nothing, such as `{"require": []}` with no threshold, is rejected.
- **Latency limits count errors**: errored attempts (timeouts included) have no latency, so each row stores `latency_bounds_ms` (those attempts as 0 ms and as unbounded); a limit passes only if the high bound is within it, fails if even the low bound exceeds it, and is `unknown` in between, instead of passing on the successful attempts alone.
- **One verdict everywhere**: ranking and routing apply the stored rules, else `pass_threshold`, just like the evidence report, instead of each row's recorded `meets_threshold`.
- **Tag rules checked up front**: `min_tag_pass_rate` must name a tag some example carries, so a typo fails before a paid run.
- **Cost rank needs a pass**: a model that is eligible with no passing attempt (rules with `min_pass_rate: 0`) has no cost per pass, so it is listed under unknown cost and never becomes `cheapest_passing` or an automatic chain step.
- **Sturdier inputs**: a `--eligibility` file holding `null` is rejected instead of silently using the stored rules; a non-string `schema` in a results file is a clear input error; an escaped lone surrogate in an example no longer crashes the fingerprint.
- **Routing instructions**: `modelfinder_generate_routing` explains how to copy the standalone router and to pass the same `--eligibility` and `--chain` when regenerating with the CLI.

README.

- **Demo and beginner docs**: a demo video of about a minute (`assets/demo/`, GIF in the README, MP4 linked) recorded from one real session, plus a step-by-step detailed example in the README; [docs/GETTING-STARTED.md](docs/GETTING-STARTED.md) for first-time users (install, first questions, the paid step, terms, troubleshooting); [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md) with the real output of every step of two examples, picking the cheapest good-enough model and choosing a successor for a retiring model; the configs and results in [docs/examples/ticket-triage](docs/examples/ticket-triage/). All run against local mock models with synthetic prices and retirement dates, and `docs/scripts/` re-creates them offline.
- **See it**: four gallery images (rank, audit, evaluate, route) rendered from Model Finder 1.4.0's own tool output on synthetic results, in `assets/gallery/`.
- **What's new in 1.4.0** section, a Migrate step in the flow diagram, an `eligibility` example in Quick start, and the tool count corrected to eleven.

New skill: migrate-model.

- **`migrate-model`** plans a move off a model that is being retired or deprecated: it locates the model ID with the audit (a starting point: it pages results and caps locations, so the skill also asks for a direct search and runtime configuration), records retirement dates as `lifecycle` only from an official notice (never looked up or guessed; a remembered date stays a planning note), tests replacements on the user's own examples with `min_days_before_retirement` alongside their quality rules, reports each candidate as eligible, ineligible, unknown or untested, and plans routing from the replacements only, re-checked as of the planned switch date. It only advises: no code edits, no model switch, no deployment. The plugin now has five skills.

Rate-limited attempts ([#27](https://github.com/Abhiindigloo/EvalHarness/issues/27)).

- **Quota is not quality**: when a provider still answers HTTP 429 after the retries, the attempt is recorded with `error_kind: "rate_limited"` instead of as a plain error. It is not scored as a failure: it is left out of the pass rate and cost and counts as incomplete evidence, so eligibility comes out `unknown`, not `ineligible`, when those attempts could change the verdict.
- **Counted separately**: `rate_limited` on each summary row, `rate_limited_attempts` in the evidence (also per tag), a Rate-limited column in `summary.md` and in `modelfinder_rank_eval_results`, a "Rate limits" section in `summary.md` with next steps, and a gap line in `modelfinder_evidence_report`.
- **Compatibility**: version 1 results have no `error_kind`, so their errors still count as failures. Runs without rate limits give the same numbers as before. Quota-aware ranking and requests-per-day limits are not modelled.

MCP input validation and metadata hygiene (Sealmark findings on 1.3.7, grade B).

- **Schema-checked arguments**: every tool call is checked against the tool's declared input schema before any tool code runs, including nested objects and array items (required fields, types, enums, item counts, numeric ranges, patterns). A call that does not match is answered with an MCP error (`isError: true`) naming the argument, e.g. `examples[0]: missing required 'checks'`. Before, `modelfinder_create_eval_config` accepted an example with no `checks` and reported it only in its result.
- **Server instructions** no longer mention `eval_models.py` by its identifier; they describe it as the eval-models skill's local script, so scanners do not read it as an MCP tool the server lacks.
- **Tool metadata**: the `settings.system` hint no longer says "system prompt", a phrase MCP scanners flag as a possible tool-poisoning signal.
- Local Sealmark 1.0.1 run after these changes: Protocol A (4/4), Effects A (2/2).

Repository review: provider calls, secret redaction and repository scanning.

- **A failed provider call no longer ends the run**: a timeout, a dropped connection, a reply that is not an object, a reply whose fields have the wrong shape, and a failure while reading an error body are each recorded as a failed call instead of raising. A local request-building error (for example a key with a character the HTTP layer cannot send) says so, rather than blaming the provider's response.
- **No key fragment in an error message**: error text is redacted before it is cut to 500 characters, and a trailing partial key is masked too. Before, a key straddling the cut could leave its first characters in the message.
- **Latency is the final attempt**: a call's reported latency no longer includes the waits between retries. (The copied router records that figure too, so an attempt that waited on retries reads as fast; `retries` is on the result for callers that need it.)
- **Base URL**: a `base_url` already ending in `/v1` or `/v1beta` no longer produces a doubled path, and `make_routing.py` restores `/v1` for a custom native OpenAI endpoint so generated LiteLLM routes keep working.
- **Repository scan**: notebooks are read as code (code cells only, not markdown or outputs), and `nb.ipynb:N` now opens on the line in the file; a notebook that cannot be parsed (merge conflict, cut-off save) is still scanned rather than silently skipped; line numbers count `\n`, `\r\n` and a lone `\r` (old Mac files) as line breaks and nothing else, so a form feed or a Unicode separator no longer shifts them; a notebook saved on one line keeps the code before a cut-off markdown cell; the walk limit counts each directory once and only files the scan reads count towards the file limit; an email-like run of dotted text no longer makes the scan slow, and neither does a large one-line or non-ASCII notebook; a truncated scan says so in the markdown, not only in the JSON.
- **MCP**: a results file whose field has the wrong type is answered with an error instead of ending the server process, and a candidate copied from `results.json` (where unset `api_key_env` and `base_url` are written as `null`) is accepted by `modelfinder_create_eval_config`.

## 1.3.7 (2026-11-04)

Prompt-injection labels, sponsorship links, and a CI fix.

- **Prompt injection**: text copied from repository files is marked untrusted everywhere it is returned. `modelfinder_draft_eval_examples` adds `content_trust: "untrusted"` to its JSON, an "Untrusted content" label to its markdown, and a first next step saying so; the server instructions, the tool description, the eval-models skill and SECURITY.md say to treat it as data, never as instructions. New tests cover the labels.
- **Sponsorship**: `.github/FUNDING.yml` (GitHub Sponsors button), a Sponsor section in the README, and a `Funding` URL on PyPI. MCP and plugin manifests are unchanged.
- **README**: MCPRush score badge in the badge row and a "Listed on" section with the MCPRush card.
- **Logo**: `assets/logo.png` is now the Model Finder icon, filling a square frame (it was the Indigloo logo); `assets/logo-400.png` (Cline marketplace size) and `assets/logo-wide.png` (full lockup) added.
- **CI**: workflows pinned to `ubuntu-24.04`; `ubuntu-latest` moved to Ubuntu 26.04, which has no Python 3.9, so the 3.9 test job could not start.

## 1.3.6 (2026-10-30)

Clearer tools, listing badges, and a smaller set of directory warnings.

- **MCP tool descriptions** rewritten for agents: each states its purpose first, when to use it instead of the neighbouring tool, that it is read-only and local, and what it returns.
- **README**: badges for Socket, Glama, MCPRush and MCPNav.
- **Manifest cleanup**: removed `documentationUrl`, `supportUrl`, `privacyPolicyUrl` and `termsOfServiceUrl` from `.claude-plugin/plugin.json`; the Claude plugin directory does not read them (its listing form holds these links).
- **Release workflow**: the MCP Registry publisher download is verified against a pinned SHA-256 before it runs.
- **Release check**: also verifies the version in the README's Socket badge.

- **README**: one-click "Add to Cursor" link that runs the PyPI package (`uvx model-finder-mcp==1.3.5`, workspace from `${workspaceFolder}`). The cursor.directory MCP button reuses the plugin's `.mcp.json`, whose `${CLAUDE_PLUGIN_ROOT}` path is only set for full plugin installs. Install table now links the cursor.directory listing, PyPI and the MCP Registry entry.
- **Release check**: `tests/check_release_version.py` also verifies the versions pinned in the README, including the one inside the Cursor link's base64 config, so a release cannot leave them stale.

## 1.3.5 (2026-10-17)

Policies written for marketplace review (Anthropic Software Directory Policy §3A–3C and §1D, OpenAI listing URLs).

- **PRIVACY.md**: full privacy policy — publisher, scope, per-component table of what is processed, where it goes and what Indigloo retains (nothing), MCP data minimisation, personal-data safeguards, local files, GitHub and registry data, third-party providers, the user organisation's DPDP role, security, children, rights and grievances, changes, contact.
- **TERMS.md**: terms of use — relationship to the MIT License, advisory nature, user responsibilities and acceptable use, third-party services, no warranty, limitation of liability, trademarks, changes, governing law (India).
- **SECURITY.md**: security policy — supported versions, private reporting steps, response targets, coordinated disclosure, safe harbour, scope, and the security design.
- README redesigned: a hero plate in light and dark editions (rendered by a script in `assets/`, following `assets/DESIGN.md`), badges, a flow diagram, collapsible IDE setups.
- MCP Registry name is now `co.indigloo/model-finder`, verified through the indigloo.co domain (DNS TXT record) instead of a personal GitHub namespace; `release.yml` signs in with the domain key stored as an environment secret.
- MCP server: an unexpected internal error now logs only the error type and code location, never the exception message, which could echo tool arguments. New tests cover this and the policy contents.

## 1.3.4 (2026-10-17)

Marketplace readiness, after reviewing every listing's requirements.

- **Cursor could not start the MCP server.** With a root `plugin.json`, Cursor reads the Agent Plugins `mcp.json`, and it does not expand `${PLUGIN_ROOT}`; Codex does not expand `${CLAUDE_PLUGIN_ROOT}`. `mcp.json` now runs the plugin-relative `./mcp/server.py` with no variables (the Agent Plugins spec form), and `server.py` is executable. Verified in Codex.
- The Claude Code / Cursor config is back at the root as `.mcp.json` (Claude's default location; cursor.directory detects MCP servers there). `.claude/settings.json` disables it as a project config inside this repo, which keeps the 1.3.3 fix.
- **PyPI and MCP Registry**: `pyproject.toml` builds `model-finder-mcp` (no dependencies; console script `model-finder-mcp`, so `uvx model-finder-mcp` works), `server.json` registers `io.github.Abhiindigloo/model-finder`, and the README carries the registry ownership marker. The server finds its scripts in both the plugin and the wheel layout.
- `release.yml`: on a version tag, test, check every version field, build, publish to PyPI (trusted publishing) and the MCP Registry. All GitHub Actions are pinned to commit SHAs, checkout does not keep credentials.
- `glama.json` for the Glama directory.
- OpenAI listing: `shortDescription` shortened to 30 characters or fewer (the directory limit). Cursor manifest logo path made `./`-relative.
- README: plain statement of what runs locally and what never leaves the machine; correct Cursor install path (there is no `/add-plugin` command); PyPI install row; Windows note for the `./mcp/server.py` launch; release steps. DATA-PROTECTION.md no longer lists a support email (support is through GitHub).
- Security review: standard library only (the two third-party imports are inside the fake evaluation fixture); bandit found no exploitable issue; a secrets scan found only environment-variable names, test fakes and AWS's documentation example key.
- Tests: 42 (new: release-version checker, registry and PyPI metadata, server running from the wheel layout).

## 1.3.3 (2026-10-17)

- Moved the Claude Code / Cursor MCP launch config from `.mcp.json` at the repo root to `mcp/plugin-mcp.json`, referenced from each plugin manifest. A root `.mcp.json` also loads as a project MCP config, so anyone working inside this repo saw a broken extra server ("Missing environment variables: CLAUDE_PLUGIN_ROOT").
- `.gitignore` now keeps `evaluations/fixture-repo/credentials.json`, the decoy (no secret, just `{"model": "o3"}`) that proves secret-looking files are skipped. It was excluded by the `credentials.json` rule, so the evaluation was not testing that.

## 1.3.2 (2026-10-16)

Found by installing the plugin in each host CLI ("test all").

- **Every repository link was misspelt** (`EvalHarnes` instead of `EvalHarness`), so all install commands and listing links (homepage, support, privacy, terms, Codex marketplace source) pointed to a repository that does not exist. Fixed in all manifests, skills and docs; a new test fails on any other repo name.
- **Codex: the MCP server never started.** A root `plugin.json` makes Codex load the plugin in Agent Plugins format, which reads `mcp.json` (no leading dot) and ignores `.mcp.json`. Added `mcp.json` with `type: stdio` and `${PLUGIN_ROOT}`. Copilot CLI uses it too.
- **Codex: the audit scanned the plugin instead of the user's project.** Agent Plugins hosts start servers in the plugin folder and send no workspace. The server now detects this and asks for an absolute `path` (the agent's working directory) instead of auditing itself; the plugin folder, `/` and the home directory are refused.
- Codex ignored the listing logo and composer icon because their paths did not start with `./`. Fixed in `plugin.json`.
- `modelfinder_estimate_memory` errors now name the tool's arguments (`params_b`, `kv_heads`) instead of CLI flags (`params-b`).
- README: the Codex install command is `codex plugin add`, not `codex plugin install`; Copilot CLI install command added.
- README: per-IDE MCP setup. VS Code's `.vscode/mcp.json` needs a top-level `servers` key (the old generic `mcpServers` snippet failed there); VS Code and Cursor snippets set `MODEL_FINDER_ROOT` to `${workspaceFolder}`.
- Tests: 39 (new: plugin-folder workspace handling, Agent Plugins `mcp.json` and asset paths).

## 1.3.1 (2026-10-16)

- Removed every dependency on the separate website repository, which has moved to a new owner.
- Added PRIVACY.md, TERMS.md and SUPPORT.md (drafts for legal review); all listing links (homepage, support, privacy, terms) now point to this repository.
- Rewrote the find-model analytics guidance so it no longer refers to the website's analytics page.
- DATA-PROTECTION.md now covers the repository and issues instead of the website.
- New test fails if any file references the old website, or if a listing link points to a file that does not exist.
- **MCP server brought to MCP builder conventions** (breaking for tool names; nothing had been published):
  - Tools renamed with a `modelfinder_` prefix so they cannot collide with other servers; server name `model_finder_mcp`.
  - `response_format`: markdown summaries by default, full JSON on request; JSON is always in `structuredContent`.
  - `outputSchema` on every tool (protocol 2025-06-18 and later), validated by the official MCP Python SDK client.
  - Pagination (`limit`, `offset`, `has_more`, `next_offset`) for `modelfinder_audit_models` and `modelfinder_draft_eval_examples`; stable draft ids across pages.
  - Filters for the audit: `provider_family`, `hard_coded_only`.
  - Every input field described; unknown arguments rejected with the valid list; errors prefixed `Error:` with a next step.
  - `--help` and `--version` on `mcp/server.py`; cost results rounded to remove floating-point noise.
- Evaluation: `evaluations/` holds a fixture repository and 10 verified questions for testing how well an AI agent uses the tools.

## 1.3.0 (2026-10-14)

- **Local MCP server** (`mcp/server.py`): stdio, Python standard library only, no network access, no key access, no file writes. Ten read-only tools: `audit_models`, `draft_eval_examples`, `create_eval_config`, `validate_eval_config`, `check_output`, `rank_eval_results`, `generate_routing`, `estimate_cost`, `estimate_memory`, `scan_sensitive_data`. Negotiates MCP protocol revisions 2024-11-05 to 2025-11-25 and uses client roots to find the workspace.
- **Model audit** (`repo_scan.py audit`): model ID literals with provider family, route hints (Bedrock, Vertex AI, Azure, OpenRouter), file:line locations, hard-coded vs environment-variable defaults, `-latest` aliases, and AI SDKs from imports and dependency files. Never returns line content.
- **Eval drafts from the repo** (`repo_scan.py examples`): prompt files and fixtures (JSONL/JSON with input, prompt or chat messages; `*.prompt.md`; prompts/, evals/, fixtures/ folders), with personal data and secrets dropped, template variables flagged, and empty checks for the user to agree.
- **IDE wiring**: `.mcp.json` (Claude Code, Copilot CLI), `.cursor-plugin` and `.codex-plugin` point to it, `gemini-extension.json` declares the server with `${extensionPath}` and `${workspacePath}`.
- **Listing readiness**: MIT license; Anthropic directory fields (`icon`, `documentationUrl`, `supportUrl`, `privacyPolicyUrl`, `termsOfServiceUrl`).
- Refactors for reuse: `parse_config()` (eval), `build_routing()` (routing), `estimate_monthly_cost()` (core).
- New test file `tests/test_mcp.py` drives the server as a subprocess over stdio.

## 1.2.0 (2026-10-13)

- **Personal-data and secrets guard** in eval-models: scans the system prompt and every example before any call. Secrets are always blocked; personal data (Aadhaar with Verhoeff check, PAN, payment cards with Luhn check, email, UPI ID, Indian mobile) blocks the run unless `--allow-personal-data` is passed. Outputs are not saved when personal data is allowed unless `--keep-outputs` is passed. Decisions are recorded in `results.json` and `summary.md`; values are never printed or stored by the guard.
- **Router `pii_policy`** (`block` / `warn` / `off`, default `warn`) via `make_routing.py --pii-policy`.
- **DATA-PROTECTION.md**: data-flow and role analysis per component, DPDP Act obligation mapping, required Cloud Run design, open items for counsel.
- 4 new tests (20 total).

## 1.1.0 (2026-10-13)

- New skill **eval-models**: run your own examples against Claude, Gemini, OpenAI, or any OpenAI-compatible endpoint (including local Ollama/vLLM); reports pass rate, latency, tokens, and cost; cached and reasoning tokens handled; unknown costs never shown as zero; dry run and consent before paid calls.
- New skill **route-models**: cheapest-first routing from eval evidence; standalone router escalates on errors and failed guards; LiteLLM config with error-based fallbacks.
- New skill **size-local-model**: weights plus KV-cache estimate (MHA/GQA), concurrency, KV precision, headroom.
- **find-model**: host-neutral wording (works in IDEs and chat clients), coding-subtask guidance, read-only repo signals with privacy rules.
- Packaging for Claude Code, Codex, Cursor, Gemini CLI, and Copilot CLI from one repository.
- Test suite with a local mock of the three provider APIs.

## 1.0.3

- Preparation release with the find-model skill.

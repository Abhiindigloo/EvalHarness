<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/Abhiindigloo/EvalHarness/main/assets/readme-hero-dark.png">
    <img alt="Model Finder: a field of test results across sixteen candidate models ordered by cost, with the cheapest model that passes the threshold marked in vermilion" src="https://raw.githubusercontent.com/Abhiindigloo/EvalHarness/main/assets/readme-hero-light.png" width="100%">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/Abhiindigloo/EvalHarness/actions/workflows/test.yml"><img alt="tests" src="https://github.com/Abhiindigloo/EvalHarness/actions/workflows/test.yml/badge.svg"></a>
  <img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B-1c1b19?labelColor=f3f0e8">
  <img alt="dependencies: none" src="https://img.shields.io/badge/dependencies-none-1c1b19?labelColor=f3f0e8">
  <img alt="MCP: local stdio" src="https://img.shields.io/badge/MCP-local%20stdio-cd462a?labelColor=f3f0e8">
  <a href="https://github.com/Abhiindigloo/EvalHarness/blob/main/LICENSE"><img alt="license MIT" src="https://img.shields.io/badge/license-MIT-1c1b19?labelColor=f3f0e8"></a>
  <a href="https://socket.dev/pypi/package/model-finder-mcp"><img alt="Socket" src="https://badge.socket.dev/pypi/package/model-finder-mcp/1.4.1?artifact_id=tar-gz"></a>
  <a href="https://glama.ai/mcp/servers/Abhiindigloo/EvalHarness"><img alt="Glama" src="https://img.shields.io/badge/Glama-tool%20quality%20A-1c1b19?labelColor=f3f0e8"></a>
  <a href="https://mcprush.com/to/model-finder-mcp?ref=badge"><img alt="Model Finder MCP on mcprush" src="https://mcprush.com/badge/model-finder-mcp/score.svg" height="20"></a>
  <a href="https://mcpnav.net/server/model-finder/"><img alt="Listed on MCPNav" src="https://mcpnav.net/badge/model-finder.svg" height="20"></a>
  <a href="https://www.producthunt.com/products/model-finder-mcp"><img alt="Product Hunt" src="https://img.shields.io/badge/Product%20Hunt-launched-1c1b19?labelColor=f3f0e8"></a>
  <a href="https://huggingface.co/spaces/AGIbuild/model-finder-mcp"><img alt="Open in Hugging Face Spaces" src="https://huggingface.co/datasets/huggingface/badges/resolve/main/open-in-hf-spaces-sm.svg" height="20"></a>
  <a href="https://chatgpt.com/plugins/plugin_asdk_app_6b28ec14f200819199bdb6d9a8e13fea"><img alt="Listed in ChatGPT" src="https://img.shields.io/badge/ChatGPT-listed-1c1b19?labelColor=f3f0e8"></a>
</p>

<p align="center">
  <b>Find the cheapest AI model that passes your own tests, and keep it that way.</b><br>
  <sub>Claude · Gemini · OpenAI · Bedrock · Vertex AI · local models — published by Indigloo</sub>
</p>

<p align="center">
  <a href="https://github.com/Abhiindigloo/EvalHarness/blob/main/docs/GETTING-STARTED.md">New here? Start here</a> &nbsp;·&nbsp;
  <a href="#demo">Demo</a> &nbsp;·&nbsp;
  <a href="#install">Install</a> &nbsp;·&nbsp;
  <a href="#how-it-works">How it works</a> &nbsp;·&nbsp;
  <a href="#see-it">See it</a> &nbsp;·&nbsp;
  <a href="#whats-new-in-141">What's new</a> &nbsp;·&nbsp;
  <a href="#mcp-tools">MCP tools</a> &nbsp;·&nbsp;
  <a href="#quick-start">Quick start</a> &nbsp;·&nbsp;
  <a href="https://github.com/Abhiindigloo/EvalHarness/blob/main/PRIVACY.md">Privacy</a> &nbsp;·&nbsp;
  <a href="https://github.com/Abhiindigloo/EvalHarness/blob/main/SECURITY.md">Security</a>
</p>

<!-- mcp-name: co.indigloo/model-finder -->

> [!NOTE]
> **Runs locally.** Model Finder is a set of eight Agent Skills plus a local MCP server (`mcp/server.py`, Python 3.9+ standard library, no dependencies). The server makes no network calls, needs no API keys, never writes files and never sends anything to Indigloo. Only the eval script and the router it generates call model providers, with your own keys, when you run them.

## Demo

<p align="center">
  <a href="https://github.com/Abhiindigloo/EvalHarness/blob/main/assets/demo/model-finder-demo.mp4"><img alt="Demo: auditing a sample repo, drafting tests with personal data dropped, setting a 90% quality bar, running the eval, ranking by cost per passing answer, checking the evidence, generating a cheapest-first route and choosing a successor for a retiring model" src="https://raw.githubusercontent.com/Abhiindigloo/EvalHarness/main/assets/demo/model-finder-demo.gif" width="100%"></a>
</p>

<sub>One real session: audit → draft tests → set the bar → evaluate → rank → evidence → route, then a retiring model and its replacements. Recorded with Model Finder 1.4.0 on the sample repo in <code>evaluations/fixture-repo</code>, against local mock models with synthetic prices, so it is not a provider benchmark. <a href="https://github.com/Abhiindigloo/EvalHarness/blob/main/assets/demo/model-finder-demo.mp4">MP4</a> · step-by-step with full output: <a href="https://github.com/Abhiindigloo/EvalHarness/blob/main/docs/WALKTHROUGH.md">walkthrough</a>.</sub>

<details>
<summary><b>Detailed example: what the demo does, step by step</b></summary>

The sample repo's ticket triage service: which model should sort support tickets into `billing`, `refund`, `bug` or `other`?

1. **Audit.** *"Which AI models does this repo use?"* `modelfinder_audit_models` finds 10 model IDs with file:line locations. These include `claude-sonnet-4-5` in `services/triage/classify.py`, and old IDs such as `claude-2.1` in `legacy/old_bot.py`.
2. **Draft tests.** *"Draft eval examples from our test files."* Six tickets from `evals/tickets.jsonl` become examples. Five drafts are dropped before you see them, because they held an email address, a phone number, a PAN or an access key.
3. **Set the bar.** Each reply must be JSON with the right `category`, and the rule is `{"min_pass_rate": 0.9, "max_p95_ms": 1000}`. `modelfinder_create_eval_config` checks the config before any paid call: 36 calls (3 models × 6 tickets × 2 repeats), one API key to set, every price verified, no personal data. ([config](https://github.com/Abhiindigloo/EvalHarness/blob/main/docs/examples/ticket-triage/triage-eval.json))
4. **Evaluate.** `eval_models.py` runs the 36 calls with your key:

| Candidate | Model | Pass rate (attempts) | Example pass rate | Errors | Rate-limited | Median latency | p95 latency | Total cost | Cost / passing attempt |
|---|---|---|---|---|---|---|---|---|---|
| mini | `mini-model` | 10/12 (83%) | 5/6 (83%) | 0 | 0 | 51 ms | 53 ms | $0.000202 | $0.000020 |
| standard ✅ | `std-model` | 12/12 (100%) | 6/6 (100%) | 0 | 0 | 122 ms | 124 ms | $0.000806 | $0.000067 |
| premium ✅ | `big-model` | 12/12 (100%) | 6/6 (100%) | 0 | 0 | 351 ms | 354 ms | $0.006048 | $0.000504 |

5. **Rank.** `mini` is cheapest per call but filed *"Exported PDF invoices are missing the GST number"* as `billing` both times (83% < 90%), so it is ineligible. **`standard` is the cheapest model that meets the bar.** `premium` costs about 7.5× more per passing answer for the same reliability.
6. **Evidence.** 6 unique examples × 2 repeats, 12 completed attempts per model, and per-tag results (`mini`: `bug` 2/3). That's enough for a smoke test, not for production; add more real tickets first.
7. **Route.** `standard` first and `premium` as the fallback, with guards that every reply is JSON with a known category. For *"My card was charged twice this month."* the router returns `{"category": "billing"}` from `standard`, with no escalation.

**Example 2: the model in use is retiring.** The same tickets are run with a 90-day retirement window. Each candidate's `lifecycle` comes from the provider's deprecations page. ([config](https://github.com/Abhiindigloo/EvalHarness/blob/main/docs/examples/ticket-triage/migrate-eval.json))

| Model | Pass rate | Eligible | Cost per pass | Open rules |
|---|---|---|---|---|
| successor-a | 100% | eligible | $0.000084 | - |
| successor-c | 100% | unknown | $0.000034 | min_days_before_retirement: no verified retirement date (add lifecycle from the provider's deprecations page) |
| successor-b | 100% | ineligible | $0.000050 | min_days_before_retirement: retires 2027-02-15 (61 days from 2026-12-16), needs at least 90 days |
| current | 100% | ineligible | $0.000134 | min_days_before_retirement: retires 2027-01-31 (46 days from 2026-12-16), needs at least 90 days |

All four classified every ticket correctly; the retirement rule decides. `successor-c` is cheapest but unverified, so it is `unknown`, never a silent pass.

Full output of every step: [walkthrough](https://github.com/Abhiindigloo/EvalHarness/blob/main/docs/WALKTHROUGH.md) · configs and results: [docs/examples/ticket-triage](https://github.com/Abhiindigloo/EvalHarness/tree/main/docs/examples/ticket-triage/) · re-run all of it offline: `python3 docs/scripts/record_walkthrough.py . /tmp/mf-demo`

</details>

**New to this?** [Getting started](https://github.com/Abhiindigloo/EvalHarness/blob/main/docs/GETTING-STARTED.md) explains what Model Finder does, installs it in a few minutes, lists first questions to ask, and explains the terms used in the results. The [walkthrough](https://github.com/Abhiindigloo/EvalHarness/blob/main/docs/WALKTHROUGH.md) follows two full examples with the real output of every step.

## How it works

```mermaid
flowchart LR
    A["Audit<br/><sub>models and SDKs in your repo</sub>"] --> B["Draft evals<br/><sub>from your prompts, PII dropped</sub>"]
    B --> C["Evaluate<br/><sub>your keys · pass rate · latency · cost</sub>"]
    C --> D["Rank<br/><sub>cost per passing answer</sub>"]
    D --> E["Route<br/><sub>cheapest first, escalate on failure</sub>"]
    F["Size<br/><sub>weights + KV cache vs your GPU</sub>"] -.-> C
    G["Migrate<br/><sub>retiring model → tested replacement</sub>"] -.-> A
    classDef step fill:#f3f0e8,stroke:#1c1b19,color:#1c1b19;
    classDef pick fill:#f3f0e8,stroke:#cd462a,color:#cd462a;
    class A,B,C,E,F,G step;
    class D pick;
```

| Skill | What it does |
|---|---|
| `find-model` | Recommends models across Claude, Gemini, OpenAI, cloud, and local options for your task, budget, and route, including coding subtasks in an IDE. |
| `eval-models` | Runs your examples against shortlisted models and measures pass rate, latency, and billed cost with your own keys. |
| `route-models` | Builds a cheapest-first routing setup: a standalone router with quality guards plus a LiteLLM config. |
| `size-local-model` | Estimates memory for weights and KV cache and compares it with your hardware. |
| `migrate-model` | Plans a move off a retiring model: finds where it's used, tests replacements on your examples with a retirement-window rule, and plans the switch. |
| `compare-runs` | Shows which examples got worse or better between two eval runs, and the change in cost and latency. |
| `fix-failures` | Finds out why examples fail and whether to fix the check, the prompt, a setting or the model. |
| `guard-quality` | Prepares a CI check that fails when a prompt or model change breaks examples that passed before. |

Advisory only: nothing is deployed, your active model is never changed, and data goes only to providers you configure and approve. Personal data and secrets are blocked before sending by default; see [DATA-PROTECTION.md](https://github.com/Abhiindigloo/EvalHarness/blob/main/DATA-PROTECTION.md) for how this maps to India's DPDP Act.

## See it

<table>
  <tr>
    <td><img alt="Rank: four candidate models ordered by cost per passing answer; the cheapest one meeting the 90% threshold is highlighted" src="https://raw.githubusercontent.com/Abhiindigloo/EvalHarness/main/assets/gallery/1-rank.png"></td>
    <td><img alt="Audit: model IDs found in a sample repository with file and line locations and hard-coded IDs flagged" src="https://raw.githubusercontent.com/Abhiindigloo/EvalHarness/main/assets/gallery/2-audit.png"></td>
  </tr>
  <tr>
    <td><img alt="Evaluate: an eval config with examples, checks and candidates, validated before any paid call" src="https://raw.githubusercontent.com/Abhiindigloo/EvalHarness/main/assets/gallery/3-evaluate.png"></td>
    <td><img alt="Route: a cheapest-first chain with quality guards, and the LiteLLM fallback config generated from it" src="https://raw.githubusercontent.com/Abhiindigloo/EvalHarness/main/assets/gallery/4-route.png"></td>
  </tr>
</table>

<sub>Illustrative: synthetic candidates and costs, run through Model Finder 1.4.0's own tools; the audit scans the sample repository in <code>evaluations/fixture-repo</code>. Not a provider benchmark.</sub>

## What's new in 1.4.1

- **Did my change break anything?** `modelfinder_compare_runs` compares two eval runs and lists the examples that got worse, and `modelfinder_explain_failures` says why examples fail. Three new skills use them: `compare-runs`, `fix-failures` and `guard-quality` (a CI check).
- **Scans the right project**: a scan sent before the app had named its folder could fail or read another folder. It now waits.
- **Harder to break**: a malformed, deeply nested or oversized message can no longer end the server, and neither a named pipe nor an unreadable file in a repository can stop a scan.
- **Safer with unknown repositories**: file names and draft text cannot pose as headings or instructions in a report.
- **Clearer routing**: an explicit chain tells you which of its models are ineligible or retired, and why.
- **Tested more widely**: Linux, Windows and macOS, Python 3.9 to 3.14, and the built package itself before every release.

<details>
<summary><b>What's new in 1.4.0</b></summary>

- **Your quality bar, explicitly**: `eligibility` rules in the eval config: attempt, example and per-tag pass rates, p50/p95 latency limits, required cost/usage/latency evidence, and a minimum number of days before a model retires. Each model comes out `eligible`, `ineligible` or `unknown`, with every reason listed. Missing evidence is never a pass.
- **How much evidence backs a pick**: results record example tags and fingerprints; the new `modelfinder_evidence_report` tool shows unique examples vs repeats vs completed attempts, gaps and per-tag figures.
- **Quota is not quality**: a final HTTP 429 is counted as rate-limited, not as a failure, in results, ranking and the evidence report.
- **Retiring models**: the new `migrate-model` skill finds where a retiring model is used, tests replacements on your examples with a retirement-window rule, and plans the switch without making it.
- **Stricter MCP inputs**: every tool call is checked against its declared input schema before any tool code runs.

</details>

Full list in the [CHANGELOG](https://github.com/Abhiindigloo/EvalHarness/blob/main/CHANGELOG.md).

## Install

**Model Finder runs on your own computer.** Your MCP client starts it as a local process over stdio: no account, no key and no network connection. Every row below installs it that way.

Requires Python 3.9+ on your PATH as `python3` (see [Windows](#windows)). Nothing to `pip install`.

| Client | Command | Skills | MCP tools |
|---|---|:-:|---|
| **Claude Code** | `/plugin marketplace add Abhiindigloo/EvalHarness` then `/plugin install model-finder@model-finder` | ✅ | ✅ via `.mcp.json` |
| **OpenAI Codex CLI** | `codex plugin marketplace add Abhiindigloo/EvalHarness` then `codex plugin add model-finder@model-finder` | ✅ | ✅ via `mcp.json` (Agent Plugins format, runs `./mcp/server.py`). Codex gives the server no workspace, so the agent passes the project path |
| **GitHub Copilot CLI** | `copilot plugin marketplace add Abhiindigloo/EvalHarness` then `copilot plugin install model-finder@model-finder` | ✅ | ✅ via `mcp.json` |
| **Gemini CLI** | `gemini extensions install https://github.com/Abhiindigloo/EvalHarness` | ✅ | ✅ via `gemini-extension.json` |
| **Cursor** | Plugin with skills: [cursor.directory/plugins/model-finder](https://cursor.directory/plugins/model-finder), or clone into `~/.cursor/plugins/local/model-finder` and reload the window | ✅ | ✅ via `mcp.json` or `.cursor-plugin/plugin.json` → `.mcp.json` |
| **Cursor, MCP only** | [<img alt="Add to Cursor" src="https://img.shields.io/badge/Add%20to-Cursor-1c1b19?labelColor=f3f0e8">](https://cursor.com/en/install-mcp?name=model-finder&config=eyJjb21tYW5kIjoidXZ4IiwiYXJncyI6WyJtb2RlbC1maW5kZXItbWNwPT0xLjQuMSJdLCJlbnYiOnsiTU9ERUxfRklOREVSX1JPT1QiOiIke3dvcmtzcGFjZUZvbGRlcn0ifX0%3D) (one click; runs `uvx model-finder-mcp==1.4.1`, needs [uv](https://docs.astral.sh/uv/)) | — | ✅ |
| **Any MCP client, from PyPI** | `uvx model-finder-mcp==1.4.1` ([PyPI](https://pypi.org/project/model-finder-mcp/), [MCP Registry](https://registry.modelcontextprotocol.io/v0/servers?search=co.indigloo): `co.indigloo/model-finder`) | — | ✅ |
| **VS Code, JetBrains, Windsurf, others** | Add the server to the client's MCP settings ([manual setup](#manual-mcp-setup)) | — | ✅ |
| **Other Agent Skills clients** | Copy `skills/<name>/` into the client's skills directory | ✅ | — |

Gemini CLI only starts extension MCP servers in folders you have trusted; it asks the first time you open a project.

**Just want to try it?** An optional hosted demo runs on [Hugging Face](https://huggingface.co/spaces/AGIbuild/model-finder-mcp) (Streamable HTTP: `https://agibuild-model-finder-mcp.hf.space/gradio_api/mcp/`). Nothing above depends on it. Use public or synthetic data only: Hugging Face processes the requests, and the two repository tools read the demo's own sample project, not yours.

### Manual MCP setup

<details>
<summary><b>VS Code</b> — <code>.vscode/mcp.json</code> (top-level key is <code>servers</code>)</summary>

```json
{
  "servers": {
    "model-finder": {
      "type": "stdio",
      "command": "python3",
      "args": ["/absolute/path/to/EvalHarness/mcp/server.py"],
      "env": { "MODEL_FINDER_ROOT": "${workspaceFolder}" }
    }
  }
}
```
</details>

<details>
<summary><b>Cursor</b> — <code>.cursor/mcp.json</code> in your project, or <code>~/.cursor/mcp.json</code></summary>

```json
{
  "mcpServers": {
    "model-finder": {
      "command": "python3",
      "args": ["/absolute/path/to/EvalHarness/mcp/server.py"],
      "env": { "MODEL_FINDER_ROOT": "${workspaceFolder}" }
    }
  }
}
```
</details>

<details>
<summary><b>JetBrains, Windsurf, Claude Desktop and others</b> — <code>mcpServers</code></summary>

If the client has no workspace variable, write the project path:

```json
{
  "mcpServers": {
    "model-finder": {
      "command": "python3",
      "args": ["/absolute/path/to/EvalHarness/mcp/server.py"],
      "env": { "MODEL_FINDER_ROOT": "/absolute/path/to/your/project" }
    }
  }
}
```
</details>

Clone the repo once and replace `/absolute/path/to/EvalHarness`. Repository tools read only inside the workspace: the roots your client shares over MCP, else `MODEL_FINDER_ROOT`, else the server's working directory. A filesystem root or home directory is refused.

### Windows

Codex, Copilot CLI and Cursor start the server as `./mcp/server.py`, which relies on its `#!/usr/bin/env python3` line; on Windows use the manual setup or `uvx model-finder-mcp`. If `python3` is not on your PATH, the MCP server will not start. Install Python from python.org (tick "Add python.exe to PATH") and either create a `python3` alias or use the manual setup with `"command": "py"` and `"args": ["-3", "C:/path/to/EvalHarness/mcp/server.py"]`.

## MCP tools

Thirteen read-only tools, so the same features work as tools in every supported IDE:

| Tool | What it does |
|---|---|
| `modelfinder_audit_models` | Lists AI model IDs and SDKs in your repo with file:line locations, routes and hard-coded IDs |
| `modelfinder_draft_eval_examples` | Drafts eval examples from prompt files and fixtures, dropping anything with personal data or secrets |
| `modelfinder_create_eval_config` · `modelfinder_validate_eval_config` | Builds and checks an eval config: call count, env var names, unpriced models, guard verdict |
| `modelfinder_check_output` | Tests a reply against eval checks or routing guards |
| `modelfinder_evidence_report` | How much evidence backs each result: examples vs repeats vs attempts, gaps, per-tag figures and eligibility reasons |
| `modelfinder_compare_runs` | Compares two eval runs, or two models in one run: what got worse, what got better, cost and latency |
| `modelfinder_explain_failures` | Groups failed examples by cause, such as cut-off replies, a failed check or a provider error, with the next step |
| `modelfinder_rank_eval_results` | Ranks results by cost per passing answer, with the cost/reliability cascade |
| `modelfinder_generate_routing` | Returns routing.json and a LiteLLM config from eval results |
| `modelfinder_estimate_cost` | Monthly token cost and cost per accepted result |
| `modelfinder_estimate_memory` | Local memory for weights and KV cache |
| `modelfinder_scan_sensitive_data` | Personal-data and secrets scan (categories and counts only) |

Every tool returns a readable markdown summary by default and the full result as structured JSON (`response_format: "json"` puts the JSON in the text too). Large results are paginated (`limit`, `offset`, `has_more`, `next_offset`), `modelfinder_audit_models` can filter by provider family or hard-coded IDs, and unknown arguments are rejected with the list of valid ones. Errors start with a code, explained in [docs/ERRORS.md](https://github.com/Abhiindigloo/EvalHarness/blob/main/docs/ERRORS.md). The server never opens a network connection, never reads API keys and never writes files. Only `eval_models.py` and the generated `router.py` call model providers, with your keys, when you run them.

**Load only the tools you use.** Each tool's description takes up context in every chat. Start the server with `--tools`, or set `MODEL_FINDER_TOOLS`, to load a few: `uvx model-finder-mcp==1.4.1 --tools audit_models,rank_eval_results,compare_runs` takes about 1,300 tokens instead of 6,300.

**See what was called.** `MODEL_FINDER_LOG=1` writes one line per tool call to stderr with the time, tool, result and duration, never the arguments.

## Quick start

First time? Follow [Getting started](https://github.com/Abhiindigloo/EvalHarness/blob/main/docs/GETTING-STARTED.md), then see a full session in the [walkthrough](https://github.com/Abhiindigloo/EvalHarness/blob/main/docs/WALKTHROUGH.md).

In your IDE, ask: *"Audit which AI models this repo uses, then draft evals from our prompts and test whether a cheaper model passes."* The assistant uses the MCP tools to audit and draft, agrees checks with you, and asks before the paid run.

From a terminal:

```bash
cp skills/eval-models/assets/example-config.json my-eval.json   # fill in verified model IDs and prices
export ANTHROPIC_API_KEY=... GEMINI_API_KEY=... OPENAI_API_KEY=...
python3 skills/eval-models/scripts/repo_scan.py audit .            # what the repo uses
python3 skills/eval-models/scripts/repo_scan.py examples .         # draft examples from prompt files
python3 skills/eval-models/scripts/eval_models.py my-eval.json --dry-run
python3 skills/eval-models/scripts/eval_models.py my-eval.json --out results
python3 skills/route-models/scripts/make_routing.py --results results/results.json --guards guards.json --out routing
python3 routing/router.py routing/routing.json "your prompt"
```

**Set your own quality bar** (optional; without it, `pass_threshold` decides). In the eval config:

```json
"eligibility": {"min_pass_rate": 0.9, "min_tag_pass_rate": {"extraction": 0.95}, "max_p95_ms": 2000, "require": ["cost"]}
```

Re-rank or route saved results under different rules with `make_routing.py --eligibility rules.json`, or the `eligibility` argument of the rank, routing and evidence-report tools.

**Size a local model:**

```bash
python3 skills/size-local-model/scripts/estimate_memory.py --params-b 8.03 --bits 16 \
  --layers 32 --kv-heads 8 --head-dim 128 --context 8192 --available-gib 24
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

End-to-end tests run against a local mock of the OpenAI-compatible, Anthropic, and Gemini APIs, and drive the MCP server over stdio; no key or network access is needed. CI runs them on Linux (Python 3.9 to 3.14), Windows and macOS, measures coverage, and installs the built package to run all thirteen tools from it. [`evaluations/`](https://github.com/Abhiindigloo/EvalHarness/tree/main/evaluations/) holds a 10-question agent evaluation of the MCP tools.

## Listed on

[![Model Finder MCP server](https://mcprush.com/badge/model-finder-mcp/card.svg)](https://mcprush.com/to/model-finder-mcp?ref=badge)

Also on [Hugging Face Spaces](https://huggingface.co/spaces/AGIbuild/model-finder-mcp) (a hosted demo of the eleven tools in 1.4.0), in [ChatGPT](https://chatgpt.com/plugins/plugin_asdk_app_6b28ec14f200819199bdb6d9a8e13fea) (uses that demo, so it works on sample data, not your repository), [Product Hunt](https://www.producthunt.com/products/model-finder-mcp) (launched 8 December 2026), [Glama](https://glama.ai/mcp/servers/Abhiindigloo/EvalHarness), [MCPNav](https://mcpnav.net/server/model-finder/), [Socket](https://socket.dev/pypi/package/model-finder-mcp), [PyPI](https://pypi.org/project/model-finder-mcp/) and the [MCP Registry](https://registry.modelcontextprotocol.io/v0/servers?search=co.indigloo).

## Sponsor

Model Finder is free and MIT-licensed. If it saves you money on model calls, you can support its maintenance through [GitHub Sponsors](https://github.com/sponsors/Abhiindigloo). Sponsorship funds maintenance and new features; it does not buy priority support or change what the tools recommend.

## Releases

1. Bump the version everywhere (`python3 tests/check_release_version.py` lists any field that differs) and add a CHANGELOG entry.
2. Push a tag `vX.Y.Z`. `release.yml` runs the tests, checks the versions, builds the package, checks its contents and runs it once installed, publishes it to PyPI with trusted publishing, then publishes `server.json` to the official MCP Registry. [Verify a release](https://github.com/Abhiindigloo/EvalHarness/blob/main/docs/RELEASE-VERIFICATION.md) explains how to check the result.
3. Update the Claude directory copy: run `python3 tools/build_claude_directory.py <empty folder>` and commit the result to the `claude-directory` branch, which the Claude directory follows. That copy leaves out tests, fixtures, build files and videos, which the directory refuses.
4. One-time setup:
   - **PyPI**: add a pending trusted publisher for project `model-finder-mcp` (owner `Abhiindigloo`, repository `EvalHarness`, workflow `release.yml`, environment `pypi`), ideally from the Indigloo PyPI organization, and create the `pypi` environment in the repository settings.
   - **MCP Registry** (`co.indigloo/model-finder`, verified through the indigloo.co domain). On your own machine, with OpenSSL 3:
     ```bash
     openssl genpkey -algorithm Ed25519 -out mcp-registry-key.pem
     echo "TXT record for indigloo.co: v=MCPv1; k=ed25519; p=$(openssl pkey -in mcp-registry-key.pem -pubout -outform DER | tail -c 32 | base64)"
     echo "GitHub secret MCP_REGISTRY_PRIVATE_KEY: $(openssl pkey -in mcp-registry-key.pem -noout -text | grep -A3 'priv:' | tail -n +2 | tr -d ' :\n')"
     ```
     Add the TXT record at the apex of indigloo.co, create a repository environment `mcp-registry`, store the hex key as its secret `MCP_REGISTRY_PRIVATE_KEY`, then delete `mcp-registry-key.pem` or keep it in a password manager.

<details>
<summary><b>Repository layout</b></summary>

```
skills/                      shared Agent Skills (single source of truth)
mcp/server.py                local MCP server (stdio, standard library only)
.mcp.json                    MCP launch config for Claude Code and Cursor (${CLAUDE_PLUGIN_ROOT}); disabled as a
                             project config inside this repo by .claude/settings.json
mcp.json                     Agent Plugins MCP launch config (Codex, Copilot CLI, Cursor): runs ./mcp/server.py
server.json, pyproject.toml  MCP Registry entry and PyPI package (model-finder-mcp); pypi/ holds the package marker
glama.json                   Glama directory ownership
tests/, tools/               test suite and package checks; tools/package_files.py lists every file that ships
.github/workflows/           tests on every push; release.yml publishes tags to PyPI and the MCP Registry
.claude-plugin/              Claude Code (and Copilot CLI) plugin + marketplace manifests
.codex-plugin/               Codex plugin manifest
.agents/plugins/             Codex repository marketplace
.cursor-plugin/              Cursor plugin + marketplace manifests
gemini-extension.json        Gemini CLI extension (context: GEMINI.md)
plugin.json                  Agent Plugins manifest with OpenAI listing metadata
AGENTS.md, GEMINI.md         skill index for agents that read root instructions
PRIVACY.md, TERMS.md, SUPPORT.md  pages the marketplace listings link to
assets/                      logo, README plates, and DESIGN.md (the visual language)
```

`skills/eval-models/scripts/mf_core.py` is duplicated in `skills/route-models/scripts/` so each skill works on its own. The test suite fails if the copies differ.
</details>

---

<p align="center">
  <sub>
    <a href="https://github.com/Abhiindigloo/EvalHarness/blob/main/SUPPORT.md">Support</a> · <a href="https://github.com/Abhiindigloo/EvalHarness/blob/main/PRIVACY.md">Privacy</a> · <a href="https://github.com/Abhiindigloo/EvalHarness/blob/main/TERMS.md">Terms</a> · <a href="https://github.com/Abhiindigloo/EvalHarness/blob/main/SECURITY.md">Security</a> · <a href="https://github.com/Abhiindigloo/EvalHarness/blob/main/DATA-PROTECTION.md">Data protection</a><br>
    MIT License · © 2026 Indigloo Softwares Private Limited
  </sub>
</p>

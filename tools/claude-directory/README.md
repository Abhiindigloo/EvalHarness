# Model Finder

Find the cheapest AI model that passes your own tests. Model Finder audits the models your repository uses, drafts tests from your prompts, measures quality, speed and cost, and builds a cheapest-first route with a fallback. Published by [Indigloo](https://indigloo.co). Free and MIT-licensed.

## Try it

Open a project in Claude Code and ask:

- "Audit which AI models this repo uses, and flag any that are retiring."
- "Draft eval examples from our prompts and test whether a cheaper model passes."
- "Turn these eval results into a cheapest-first route with a fallback."
- "Will an 8B model at 16-bit fit in 24 GiB with an 8K context?"

## What it adds

| Skill | Use it to |
|---|---|
| `find-model` | Compare models across providers for a task and budget |
| `eval-models` | Test candidate models on your own examples |
| `route-models` | Build cheapest-first routing with quality checks |
| `size-local-model` | Estimate memory for a local model |
| `migrate-model` | Plan a move off a retiring model |
| `compare-runs` | See what got worse or better after a change |
| `fix-failures` | Find out why examples fail and what to fix |
| `guard-quality` | Add a CI check that stops a change that breaks examples |

A local MCP server adds thirteen read-only tools for the same work.

## What runs, and what is sent

- **The MCP server** (`mcp/server.py`) runs on your computer with Python 3.9 or later. It makes no network connections, needs no API key and writes no files. It reads files only inside the project you have open, and skips secret-like files.
- **The eval script** (`skills/eval-models/scripts/eval_models.py`) is the only part of the plugin that calls model providers. Claude shows you a dry run first and asks before any paid call. The script then sends the examples in your config to the providers you listed, and to nobody else.
- **Your API keys** stay in environment variables that you set. Your config holds only the variable's name. The script reads that variable and sends the key only to its own provider, over HTTPS (local runtimes excepted). Keys are never printed or saved.
- **The router** that `route-models` can generate is a file for your own application. It calls the providers in your routing file when you run it.
- **Personal data and secrets** found in your examples block the run before anything is sent. The check uses patterns, so it can miss names and addresses. Use redacted or synthetic examples.

Nothing is sent to Indigloo. The plugin has no telemetry, accounts or third-party packages, and it never changes your active model or deploys anything.

## Good to know

- Results reflect only your examples. A small set is a smoke test, not proof of quality.
- Prices, model IDs and retirement dates can change. Check the provider's official page before relying on them.

## Help and policies

[Support](SUPPORT.md) · [Privacy](PRIVACY.md) · [Terms](TERMS.md) · [Security](SECURITY.md) · [Data protection](DATA-PROTECTION.md) · [Source code and full documentation](https://github.com/Abhiindigloo/EvalHarness)

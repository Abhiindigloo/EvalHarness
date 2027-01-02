# Getting started with Model Finder

New to Model Finder, or to AI models in general? This page takes you from nothing to your first useful answer in about ten minutes. To see a complete session with real output, read the [walkthrough](WALKTHROUGH.md).

## What it does, in one minute

Every AI feature in your app (a chatbot, a ticket sorter, a summariser) calls a **model** such as Claude, Gemini or GPT. Models differ a lot in price, speed and quality, and new ones come out all the time. Teams often pay for a big model where a smaller one would do just as well.

Model Finder answers one question with **your own data**: *which model is the cheapest one that still does this job well enough?* It:

1. **Finds** which models your code already uses (and where).
2. **Builds a test** from examples in your own project, leaving out anything with personal data.
3. **Runs the test** on the models you choose and measures how often each one is right, how fast it is and what it costs.
4. **Recommends** the cheapest model that meets *your* quality bar, and can set up a cheap-first fallback chain.

It is advice only. It never changes your code, never switches your model, and the part that runs inside your editor never goes online.

## What you need

- **An AI coding assistant**, such as [Claude Code](https://claude.com/claude-code), Cursor, OpenAI Codex CLI, GitHub Copilot CLI or Gemini CLI. You talk to Model Finder through it in plain English.
- **Python 3.9 or newer.** Nothing else to install: Model Finder uses only Python's standard library.
- **API keys, only for step 3 (running the test).** Everything else works without keys and costs nothing.

### Check Python

Open a terminal and run:

```bash
python3 --version
```

You should see `Python 3.9` or higher. If the command is not found:

- **macOS:** `brew install python`, or the installer from [python.org](https://www.python.org/downloads/).
- **Windows:** install from [python.org](https://www.python.org/downloads/) and tick **"Add python.exe to PATH"**. Then see [Windows notes](../README.md#windows).
- **Linux:** `sudo apt install python3` (Debian/Ubuntu) or your distribution's package.

## Install

### Claude Code (recommended)

In Claude Code, type these two commands:

```text
/plugin marketplace add Abhiindigloo/EvalHarness
/plugin install model-finder@model-finder
```

Restart Claude Code in your project folder. That installs the eight skills and the thirteen tools.

### Other assistants

Cursor, Codex CLI, Copilot CLI, Gemini CLI, VS Code, JetBrains, Windsurf and Claude Desktop are all supported. Each takes one or two commands or a short settings entry: see the [install table](../README.md#install).

### Check that it works

Ask your assistant:

> *What Model Finder tools do you have?*

It should list tools whose names start with `modelfinder_`, such as `modelfinder_audit_models`. If it doesn't, see [Troubleshooting](#troubleshooting).

## Your first questions

Open your own project in the assistant and try any of these. None of them costs money or sends your data anywhere.

| You want to… | Ask |
|---|---|
| See what you already use | *"Which AI models does this repo use, and where?"* |
| Get a shortlist | *"Recommend three models for classifying support tickets, cheapest first."* |
| Estimate a bill | *"What would 50,000 requests a month cost on these models, at about 800 input and 200 output tokens each?"* |
| Check a local GPU | *"Will Llama 3.1 8B fit on my 24 GB GPU with an 8k context?"* |
| Plan for a retiring model | *"Our model is being retired. Plan a migration."* |
| Prepare a fair test | *"Draft eval examples from our prompts and test files."* |

The assistant shows you what it found and asks before doing anything that costs money.

## Running a real test (the only paid step)

To compare models on your data, the assistant prepares an **eval config**: your examples, the checks a good answer must pass, the models to try and their prices. Then:

1. **Agree the checks.** Example: "the reply must be JSON with a `category` field, and the category must be right". The assistant suggests checks but never invents them for you.
2. **Free dry run.** It checks the config and tells you exactly how many calls the run will make and which API keys to set. No calls are made.
3. **Set your keys** as environment variables, in the terminal where the run happens. Keys are never put in files or sent to Indigloo.

   ```bash
   # macOS / Linux
   export ANTHROPIC_API_KEY=...  OPENAI_API_KEY=...  GEMINI_API_KEY=...
   ```

   ```powershell
   # Windows PowerShell
   $env:ANTHROPIC_API_KEY = "..."
   ```

4. **Run it** when you're happy with the cost. What it costs depends on the models' prices: the dry run tells you the number of calls (for example 3 models × 10 examples × 2 repeats = 60 calls), and the assistant can estimate the cost with `modelfinder_estimate_cost` before you spend anything.

You get `results/summary.md`: a table of pass rate, speed and cost for each model, and the recommendation.

## Words you'll see

| Word | Meaning |
|---|---|
| **Example** | One test input, such as a real ticket, with the checks its answer must pass. |
| **Check** | A rule a good answer must follow: contains a word, is valid JSON with certain fields, matches a pattern, is short enough. |
| **Repeat** | Running the same example more than once, because models don't always answer the same way. |
| **Pass rate** | The share of answers that passed every check. |
| **Cost per passing answer** | Total cost ÷ answers that passed. A cheap model that fails often is not cheap. This is how Model Finder ranks. |
| **Eligibility** | Your quality bar, for example "at least 90% pass rate and answers under 1 second". Each model is **eligible**, **ineligible**, or **unknown** (not enough evidence; never treated as a pass). |
| **Evidence** | How much the result rests on: unique examples, repeats and completed attempts. Six examples is a smoke test, not proof. |
| **Tag** | A group label on examples, such as `refund` or `hindi`, so you can see results per group. |
| **Routing / cascade** | Try the cheapest good model first, and move to a stronger one only if a reply errors or fails a **guard** (a format check run on every live reply). |
| **Dominated** | Costs more per passing answer than another model without being more reliable, so it's left out of the chain. |

## Privacy and safety

- The tools inside your editor work **offline**: no network calls, no API keys, no files written.
- Example drafts leave out anything that looks like personal data (email addresses, Indian mobile numbers, UPI IDs, Aadhaar, PAN, GSTIN, payment card numbers, labelled passport, bank account and patient numbers) or secrets (API keys, private keys) **before** you see them.
- Only the test run and the router call model providers, **with your keys, when you run them**.
- Nothing is ever sent to Indigloo. Details: [PRIVACY.md](../PRIVACY.md) and [DATA-PROTECTION.md](../DATA-PROTECTION.md).

## Troubleshooting

| Problem | Fix |
|---|---|
| The assistant has no `modelfinder_` tools | Restart the assistant inside your project folder. In Gemini CLI, trust the folder when asked. Check that `python3 --version` works in the same terminal. |
| `python3: command not found` (Windows) | Use the manual setup with `"command": "py"`; see [Windows notes](../README.md#windows). |
| The audit finds nothing | Model IDs must be written as text in the code (for example `"gpt-4o"`). IDs built at run time or stored in a database can't be seen. |
| A model shows `unknown` | Some evidence is missing: an unverified price, errored or rate-limited calls, or an unverified retirement date. The reasons list says which. |
| Cost shows `unknown` | Add the model's price, with the pricing page URL and the date you checked it. Model Finder never guesses prices. |
| Everything failed | Usually the checks are too strict or the instructions don't ask for the format the checks expect. Look at one saved reply in `results/` and adjust. |

## Next steps

- [Walkthrough](WALKTHROUGH.md): one full session with real output, from audit to routing.
- [README](../README.md): all install options, the tool list and the command-line quick start.
- Questions or problems: [SUPPORT.md](../SUPPORT.md).

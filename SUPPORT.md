# Support

## Get help

- **Questions and bugs:** open an issue at https://github.com/Abhiindigloo/EvalHarness/issues. Include your AI tool and version (for example Claude Code 2.1, Gemini CLI 0.64), your Python version, and what you ran. Issues are public: remove API keys, personal data and confidential code first.
- **Security problems:** do not open a public issue. Follow [SECURITY.md](SECURITY.md).
- **Privacy questions or complaints:** see [PRIVACY.md](PRIVACY.md). To raise one privately, ask in an issue for a private contact channel without including personal details.

## Before you open an issue

1. Run the tests: `python3 -m unittest discover -s tests -v`.
2. Check that `python3 --version` is 3.9 or later and on your PATH. On Windows, see the README.
3. If the MCP tools are missing in Gemini CLI, trust the project folder when prompted.
4. For eval problems, run with `--dry-run` first and include its output.

## Changes that could break your setup

From 1.4.1 on, these are announced **at least 30 days before** they are released:

- removing or renaming a tool, a skill, a command-line option or an environment variable
- removing or renaming a tool input, a field in an eval config or a field in `results.json`
- making an optional input required, or lowering a documented limit
- dropping support for a Python version

The notice is an entry under "Deprecated" in the [changelog](https://github.com/Abhiindigloo/EvalHarness/blob/main/CHANGELOG.md), with the date of the change and what to use instead. Until that date the old way keeps working.

One exception: a fix for a security or personal-data problem can change behaviour at once. The changelog then says what changed and why. New tools, new optional inputs, reworded messages and better detection can arrive in any release.

Older versions stay on PyPI, so you can stay on an exact version. Security fixes go into the [supported version](SECURITY.md#supported-versions) only.

Nothing is deprecated at the moment.

## Response

Issues are answered on a best-effort basis. There is no paid support plan.

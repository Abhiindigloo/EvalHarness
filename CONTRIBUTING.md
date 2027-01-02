# Contributing to Model Finder

Thanks for taking the time. Model Finder is MIT-licensed and maintained on a
best-effort basis by Indigloo, without a paid support plan.

By taking part you agree to the [Code of Conduct](CODE_OF_CONDUCT.md).

## Before you start

- **Security problems do not belong in a pull request or a public issue.**
  Follow [SECURITY.md](SECURITY.md) and use GitHub private vulnerability
  reporting.
- **Questions and bug reports:** see [SUPPORT.md](SUPPORT.md).
- For anything larger than a small fix, open an issue first so we can agree on
  the approach before you write code.

## What the project is

Model Finder is a local MCP server plus eight Agent Skills. Its tools are
read-only: they never call model providers, never read API keys and never write
files. The separate `eval_models.py` script and the generated router do call
providers, with the user's own keys, when the user runs them.

Please keep that boundary. A change that makes an MCP tool reach the network or
touch credentials needs to be discussed in an issue first.

## Setting up

No installation is needed. The project is **standard library only** and targets
**Python 3.9+**, which CI enforces on 3.9 and 3.12.

```bash
git clone https://github.com/Abhiindigloo/EvalHarness
cd EvalHarness
python3 -m unittest discover -s tests
```

Please do not add a third-party runtime dependency. "No dependencies" is a
feature of this project, and the plugin directory checks for it.

## Checks to run before you push

```bash
python3 -m unittest discover -s tests      # the whole suite
python3 tests/check_release_version.py     # every version field agrees
claude plugin validate .                   # plugin manifests, if you have Claude Code
```

All three should pass. CI runs the test suite on Python 3.9 and 3.12, plus
CodeQL.

## Things that are easy to get wrong

- **`mf_core.py` exists twice**, at `skills/eval-models/scripts/mf_core.py` and
  `skills/route-models/scripts/mf_core.py`, and the two copies must stay
  **byte-identical**. A test enforces it. Edit one, then copy it over the other.
- **Version numbers live in 14 places.** Do not change them by hand for a
  release; `tests/check_release_version.py` lists every one and fails if they
  disagree.
- **Bundled files have limits.** The Claude plugin directory holds a submission
  for review if any bundled file is over 256 KiB, or is outside text, SVG, PNG,
  JPEG, GIF, WebP and fonts. Keep new assets small.
- **Never commit a credential**, not even in a test fixture or a documentation
  example. Use an environment variable name, never a value.

## Pull requests

- Branch from `dev` and open the pull request against `dev`.
- One change per pull request. A pull request that fixes a review finding on
  another one should say which.
- Add a test that fails without your change. For a bug fix, say in the
  description how you confirmed it failed before and passes after.
- Update `CHANGELOG.md` under the unreleased heading when the change is
  user-visible.
- Describe what you actually ran. "Tests pass" is less useful than the command
  and its result.

Repository rules reject pushes to a branch that already has an open pull
request, so a follow-up fix goes on a new branch with its own pull request
rather than as another commit on the old one.

## Reporting a problem in someone else's review

Automated reviewers comment on pull requests here. A finding marked optional is
not a blocker; say so on the thread rather than silently ignoring it, and carry
the correct ones into a later change.

## Licence

Contributions are accepted under the [MIT License](LICENSE).

## Summary

What changes, and why. If this fixes a review finding on another pull request, say which.

## Testing

Say what you actually ran and what it printed.

- [ ] `python3 -m unittest discover -s tests`
- [ ] `python3 tests/check_release_version.py` (if any version field changed)
- [ ] `claude plugin validate .` (if a manifest changed)

For a bug fix, confirm the new test fails without the change.

## Checklist

- [ ] Branched from `dev` and targeting `dev`
- [ ] No third-party runtime dependency added
- [ ] Both copies of `mf_core.py` are still byte-identical, if either was touched
- [ ] No credential in the diff, including fixtures and examples
- [ ] MCP tools stay read-only: no provider calls, no credentials, no file writes
- [ ] `CHANGELOG.md` updated, if the change is user-visible

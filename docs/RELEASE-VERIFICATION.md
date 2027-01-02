# Verify a release

How to check that the `model-finder-mcp` you downloaded is the one this repository published. Every command below was run against 1.4.0. Set the version you want to check first:

```bash
VERSION=1.4.0
```

| Check | What it proves |
|---|---|
| [Provenance](#1-provenance) | The file was built by this repository's `release.yml` workflow and has not changed since |
| [Checksum](#2-checksum) | Your file is the one PyPI lists |
| [Source commit](#3-source-commit) | Which commit the release was tagged from, and that GitHub verified its signature |
| [Rebuild](#4-rebuild-it-yourself) | The published files come from that source, and nothing else |

Provenance is the strongest single check. None of them says the code is free of bugs: see [SECURITY.md](../SECURITY.md) for the security design and how to report a problem.

## 1. Provenance

PyPI stores a signed statement (a [PEP 740](https://peps.python.org/pep-0740/) attestation) of which repository and workflow published each file. [`pypi-attestations`](https://pypi.org/project/pypi-attestations/) checks it; install it in a virtual environment.

```bash
python3 -m pip install pypi-attestations
pypi-attestations verify pypi --repository https://github.com/Abhiindigloo/EvalHarness \
  "pypi:model_finder_mcp-$VERSION-py3-none-any.whl"
```

Expected: `OK: model_finder_mcp-1.4.0-py3-none-any.whl`. For a file you already have, give its path instead of `pypi:...`. For the source archive, use `model_finder_mcp-$VERSION.tar.gz`.

## 2. Checksum

```bash
python3 -m pip download --no-deps "model-finder-mcp==$VERSION"
python3 -m pip hash "model_finder_mcp-$VERSION-py3-none-any.whl"
```

Compare the result with the SHA-256 on the [PyPI files page](https://pypi.org/project/model-finder-mcp/#files). From 1.4.1, the release workflow also prints both checksums in its "Check the package contents" step, before anything is uploaded.

## 3. Source commit

Open `https://github.com/Abhiindigloo/EvalHarness/commits/vVERSION` and check that the newest commit is marked **Verified**. Release tags are not signed themselves, so check the commit, not the tag.

## 4. Rebuild it yourself

The build is reproducible: the same commit and the same build backend version give byte-for-byte the same files.

```bash
git clone --depth 1 --branch "v$VERSION" https://github.com/Abhiindigloo/EvalHarness
cd EvalHarness
python3 -m pip install build==1.3.0
python3 -m build
python3 -m pip hash dist/*
```

If the checksums differ, compare the `Generator:` line in both wheels' `WHEEL` file first. A newer `hatchling` can change the output without any change to the source. 1.4.0 was built with hatchling 1.33.0.

## If a check fails

Do not install the file. Report it privately through the repository's **Security** tab → **Report a vulnerability**, with the file name, its checksum and the command output.

## For maintainers: what the release workflow checks

Pushing a tag runs [`release.yml`](../.github/workflows/release.yml). Nothing is uploaded unless all of these pass:

1. The full test suite.
2. `tests/check_release_version.py`: the tag matches every version field.
3. `tests/check_package.py`: both packages hold exactly the approved files, each tracked by git, identical to the source and free of keys, links and dependencies. It then installs the wheel into an empty environment without a package index and checks the version and the 8 skills, runs all 13 tools, and checks that an invalid call is refused and the exit is clean.

The third check also runs on every push and pull request. To run it before tagging:

```bash
python3 -m pip install build==1.3.0
rm -rf dist && python3 -m build && python3 tests/check_package.py dist
```

To ship a new file, add it to the approved list in `tools/package_files.py`.

After publishing, run checks 1 and 2 above on the new version, and confirm that the MCP Registry lists it:

```bash
curl -s "https://registry.modelcontextprotocol.io/v0/servers?search=co.indigloo/model-finder"
```

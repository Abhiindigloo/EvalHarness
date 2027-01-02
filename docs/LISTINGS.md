# Listing Model Finder in a directory

What to enter when a marketplace or MCP directory asks about Model Finder, so every listing says the same thing.

Model Finder runs on the user's computer. Choose **Local** or **stdio** wherever there is a choice.

| Field | Value |
| --- | --- |
| Name | Model Finder |
| Publisher | Indigloo Softwares Private Limited |
| Short description | Find the cheapest AI model that passes your own tests |
| Transport | `stdio` (local) |
| Command | `uvx model-finder-mcp` |
| Contents | 5 skills and 11 read-only MCP tools |
| Authentication | None |
| Runtime dependencies | None (Python 3.9 or later) |
| License | MIT |
| Website | https://model-finder.indigloo.co/ |
| Source | https://github.com/Abhiindigloo/EvalHarness |
| Package | https://pypi.org/project/model-finder-mcp/ |
| MCP Registry name | `co.indigloo/model-finder` |
| Privacy policy | https://model-finder.indigloo.co/privacy.html |
| Terms | https://model-finder.indigloo.co/terms.html |
| Support | https://model-finder.indigloo.co/support.html |
| Security | https://github.com/Abhiindigloo/EvalHarness/security |

Use the exact privacy and terms pages, not the home page: reviewers check that each link opens the policy itself.

For clients that take a JSON configuration:

```json
{
  "mcpServers": {
    "model-finder": {
      "command": "uvx",
      "args": ["model-finder-mcp"]
    }
  }
}
```

## Directories that need a web address

Some directories, such as ChatGPT, accept only a remote server. Give them the optional hosted demo, and say in the listing that it works on sample data:

- Endpoint: `https://agibuild-model-finder-mcp.hf.space/gradio_api/mcp/` (Streamable HTTP)
- Source and policies: https://huggingface.co/spaces/AGIbuild/model-finder-mcp

The demo has no path argument and reads only its own sample project. It must stay optional: no installation may depend on it.

## Claude plugin directory

Submit the `claude-directory` branch, not `main`. `python3 tools/build_claude_directory.py <empty folder>` builds its content and checks it against the directory's rules. It contains Python and a local MCP server, which the directory accepts only from a Verified organization.

## After each release

1. Update the pinned version on the website and in the hosted demo's `requirements.txt`.
2. Check that each listing shows the new version, 5 skills and 11 tools.

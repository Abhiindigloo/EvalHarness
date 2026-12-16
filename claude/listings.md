# Model Finder listings

Current release as of 16 December 2026 — [1.4.0](https://pypi.org/project/model-finder-mcp/1.4.0/) · **5 skills** · **11 read-only MCP tools**.

The skills are `find-model`, `eval-models`, `route-models`, `size-local-model` and `migrate-model`. The new MCP tool is `modelfinder_evidence_report`.

## Local MCP listing fields

Model Finder runs on the user's machine. Choose **Local** or **stdio** when available. There is no hosted MCP URL. If a form requires an HTTPS endpoint, leave that connection unconfigured. The website, registry and package links cannot serve MCP requests.

| Field | Value |
| --- | --- |
| Install command | `uvx model-finder-mcp` |
| Pinned command | `uvx model-finder-mcp==1.4.0` |
| Transport | `stdio` |
| Registry name | [`co.indigloo/model-finder`](https://registry.modelcontextprotocol.io/v0/servers?search=co.indigloo) |
| Package | [PyPI](https://pypi.org/project/model-finder-mcp/) |
| Website | [Model Finder by Indigloo](https://abhiindigloo.github.io/EvalHarness/) |
| Source | [Abhiindigloo/EvalHarness](https://github.com/Abhiindigloo/EvalHarness) |

For clients that accept a local MCP configuration, use the following JSON.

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

## Directory follow-up

| Listing | Verified state and next action |
| --- | --- |
| ChatGPT | The portal showed an untitled draft with zero skills. Its identity is unconfirmed. Check whether the submission flow supports local plugins before proceeding. An upload alone cannot run a local process on web or mobile. |
| [Cursor](https://cursor.directory/plugins/model-finder) | The redirect shows 4 skills and pins 1.3.7. Wait for admin republication before updating. |
| [Anthropic](https://claude.ai/directory/manage/plugins/b0b7d40c-6e6e-49dc-9037-64987fd5a38f?tab=versions) | The repository manifest is at 1.4.0. Check the signed-in listing and update any stale version or count. |
| [Glama](https://glama.ai/mcp/servers/Abhiindigloo/EvalHarness) | README shows 1.4.0 and five skills. The catalog still lists 10 tools. Use the [owner controls](https://glama.ai/mcp/servers/Abhiindigloo/EvalHarness/admin) to sync the release and verify the evidence report appears. |
| [awesome-mcp-servers #16934](https://github.com/punkpeye/awesome-mcp-servers/pull/16934) | The proposed README entry has no count or version. Update the PR description from 10 tools to 11 and mention the five skills. |

[Sealmark rescan requested](https://github.com/Abhiindigloo/EvalHarness/issues/15#issuecomment-7777462021). Check Sealmark, VerifyMCP, Socket and MCPRush on 22 December for scan evidence tied to 1.4.0.

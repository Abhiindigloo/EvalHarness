# Errors

A tool that cannot do what was asked returns a result with `isError: true` and one text, which starts with a code:

```
Error [invalid_arguments]: Invalid arguments for modelfinder_audit_models: limit must be at least 1.
```

The code says what kind of problem it is. The text after it names the field and, where it can, the accepted values. Every tool only reads, so calling it again is always safe.

| Code | What happened | What to do |
|---|---|---|
| `invalid_arguments` | An argument is missing, unknown, of the wrong type or out of range | Fix the argument named in the message and call again |
| `invalid_config` | A config, its checks or its eligibility rules could be read, but the content is not valid | Fix the field named in the message. `modelfinder_validate_eval_config` checks a whole config |
| `invalid_results` | The object is not a complete `results.json`, or it lacks the model or records that were asked for | Read the file that `eval_models.py` wrote and pass all of it, unchanged |
| `invalid_path` | The folder does not exist, is outside the workspace, or is too broad to scan, such as a home folder | Pass a project folder inside the workspace, or open the project folder in the app |
| `project_unknown` | The app did not say which project is open. Codex does this | Call again with `path` set to the absolute path of the project |
| `unknown_tool` | No tool with this name is loaded | Use a name from `tools/list`. The server may have been started with `--tools` |
| `internal_error` | A bug in Model Finder | Call again once. If it returns, [open an issue](https://github.com/Abhiindigloo/EvalHarness/issues) without private data |

`modelfinder_create_eval_config` and `modelfinder_validate_eval_config` do not fail on an invalid config: they answer with `valid: false` and the reason, because finding that out is their job.

## Protocol errors

These come back as JSON-RPC errors instead of a tool result.

| Number | Meaning |
|---|---|
| -32700 | The message is not valid JSON, or is nested too deeply |
| -32600 | The message is not a valid request, or is larger than 8 MiB |
| -32601 | The method is not supported |
| -32602 | The tool name is unknown. This is `unknown_tool` in the call log |
| -32603 | A bug in Model Finder |

None of them ends the session.

## See what was called

Set `MODEL_FINDER_LOG=1` in the server's environment to get one line per tool call on stderr, which most apps keep in their MCP log:

```
{"time": "2027-01-02T12:00:00Z", "tool": "modelfinder_audit_models", "result": "ok", "ms": 41}
```

`result` is `ok` or one of the codes above. Arguments, file names and results are never logged.

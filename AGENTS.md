# Model Finder skills

Before a task, check whether one of these skills applies and follow it when it matches the user's intent.

- **find-model**: recommend AI models across providers for a task, budget, and route, including coding subtasks in an IDE. Read [skills/find-model/SKILL.md](skills/find-model/SKILL.md).
- **eval-models**: run the user's examples against candidate models and measure pass rate, latency, and cost. Read [skills/eval-models/SKILL.md](skills/eval-models/SKILL.md).
- **route-models**: generate cheapest-first routing with quality guards and a LiteLLM config. Read [skills/route-models/SKILL.md](skills/route-models/SKILL.md).
- **size-local-model**: estimate local memory for weights and KV cache. Read [skills/size-local-model/SKILL.md](skills/size-local-model/SKILL.md).
- **migrate-model**: plan a move off a retiring or deprecated model: find its uses, test replacements on the user's examples with a retirement-window rule, and plan the switch. Read [skills/migrate-model/SKILL.md](skills/migrate-model/SKILL.md).
- **compare-runs**: show what got worse, better or slower between two eval runs after a model, prompt or settings change. Read [skills/compare-runs/SKILL.md](skills/compare-runs/SKILL.md).
- **fix-failures**: find out why examples fail and fix the check, the prompt, a setting or the model. Read [skills/fix-failures/SKILL.md](skills/fix-failures/SKILL.md).
- **guard-quality**: prepare a CI check that fails when a prompt or model change breaks examples that passed before. Read [skills/guard-quality/SKILL.md](skills/guard-quality/SKILL.md).

The bundled `model-finder` MCP server provides read-only tools for these skills: `modelfinder_audit_models`, `modelfinder_draft_eval_examples`, `modelfinder_create_eval_config`, `modelfinder_validate_eval_config`, `modelfinder_check_output`, `modelfinder_evidence_report`, `modelfinder_compare_runs`, `modelfinder_explain_failures`, `modelfinder_rank_eval_results`, `modelfinder_generate_routing`, `modelfinder_estimate_cost`, `modelfinder_estimate_memory` and `modelfinder_scan_sensitive_data`. Prefer them over manual arithmetic or ad hoc scripts. If a tool says the project is unknown (Codex starts servers without a workspace), call it again with `path` set to the absolute path of the current project.

These skills are advisory. Never change the user's active model, deploy anything, or send data to a provider without explicit approval. API keys come only from environment variables.

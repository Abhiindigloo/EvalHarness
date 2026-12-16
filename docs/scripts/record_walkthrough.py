"""Record a real Model Finder 1.4.0 session for the docs and the demo video.

Runs the MCP server over stdio and the CLI scripts against a copy of evaluations/fixture-repo, with a
local mock OpenAI-compatible provider (three synthetic models). Nothing leaves this machine.
Usage: python3 run_demo.py <EvalHarness root> <work dir>
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(sys.argv[1]).resolve()
WORK = Path(sys.argv[2]).resolve()
REPO = WORK / "support-app"
OUT = WORK / "out"

LABELS = {"charged": "billing", "bill": "billing", "refund": "refund", "freezes": "bug", "empty": "bug",
          "fails": "bug", "missing": "bug", "language": "other"}


def label_for(prompt: str, model: str) -> str:
    text = prompt.lower()
    if model == "mini-model" and "invoice" in text:
        return "billing"  # the small model confuses invoice bugs with billing questions
    for word, label in LABELS.items():
        if word in text:
            return label
    return "other"


class Mock(BaseHTTPRequestHandler):
    def log_message(self, *args: Any) -> None:
        pass

    def do_POST(self) -> None:
        req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        model = req.get("model", "")
        prompt = req["messages"][-1]["content"]
        time.sleep({"mini-model": 0.05, "std-model": 0.12, "big-model": 0.35, "legacy-model": 0.2}.get(model, 0.1))
        body = json.dumps({
            "choices": [{"message": {"content": json.dumps({"category": label_for(prompt, model)})},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 12}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def run(cmd: List[str], name: str, env: Optional[Dict[str, str]] = None) -> str:
    proc = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, env={**os.environ, **(env or {})})
    text = (proc.stdout + proc.stderr).replace(str(ROOT), "<model-finder>").replace(str(WORK), "~/demo")
    shown = " ".join(("python3" if c == sys.executable else f'"{c}"' if " " in c else c) for c in cmd)
    (OUT / f"{name}.txt").write_text(f"$ {shown}\n{text}".replace(str(ROOT), "<model-finder>"))
    if proc.returncode:
        raise SystemExit(f"{name} failed:\n{text}")
    return text


def main() -> None:
    if REPO.exists():
        shutil.rmtree(REPO)
    shutil.copytree(ROOT / "evaluations" / "fixture-repo", REPO)
    OUT.mkdir(parents=True, exist_ok=True)
    httpd = ThreadingHTTPServer(("127.0.0.1", 8765), Mock)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:8765"

    server = subprocess.Popen([sys.executable, "-I", str(ROOT / "mcp/server.py")], cwd=REPO, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                              env={"MODEL_FINDER_ROOT": str(REPO), "PATH": os.environ["PATH"]})
    seq = [0]

    def rpc(method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        seq[0] += 1
        server.stdin.write(json.dumps({"jsonrpc": "2.0", "id": seq[0], "method": method, "params": params or {}}) + "\n")
        server.stdin.flush()
        return json.loads(server.stdout.readline())

    def tool(name: str, args: Dict[str, Any], save: str) -> Dict[str, Any]:
        res = rpc("tools/call", {"name": name, "arguments": args})["result"]
        if res.get("isError"):
            raise SystemExit(f"{name}: {res['content'][0]['text']}")
        text = res["content"][0]["text"].replace(str(WORK), "~/demo").replace(str(ROOT), "<model-finder>")
        (OUT / f"{save}.md").write_text(text)
        return res.get("structuredContent") or {}

    try:
        rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                           "clientInfo": {"name": "demo", "version": "1"}})
        server.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        server.stdin.flush()

        tool("modelfinder_audit_models", {}, "01-audit")
        drafts = tool("modelfinder_draft_eval_examples", {}, "02-draft")["drafts"]

        examples, seen = [], set()
        for d in drafts:
            if not d["id"].startswith("tickets-") or d["input"] in seen:
                continue
            seen.add(d["input"])
            label = d["reference_output"]
            examples.append({"id": d["id"], "input": d["input"], "tags": [label],
                             "checks": [{"type": "json_keys", "keys": ["category"]},
                                        {"type": "contains", "value": f'"{label}"'}]})

        def cand(cid: str, model: str, pin: float, pout: float) -> Dict[str, Any]:
            return {"id": cid, "provider": "openai_compatible", "model": model, "base_url": base,
                    "api_key_env": "MF_DEMO_KEY",
                    "price_per_million": {"input": pin, "output": pout, "source": "https://example.com/pricing",
                                          "checked": "2026-12-16"}}

        config_args = {
            "task": "Classify a support ticket as billing, refund, bug or other",
            "settings": {"system": 'Reply with JSON only: {"category": "billing" | "refund" | "bug" | "other"}.',
                         "max_output_tokens": 50},
            "pass_threshold": 0.9, "repeats": 2,
            "candidates": [cand("mini", "mini-model", 0.10, 0.40), cand("standard", "std-model", 0.40, 1.60),
                           cand("premium", "big-model", 3.00, 12.00)],
            "examples": examples,
            "eligibility": {"min_pass_rate": 0.9, "max_p95_ms": 1000},
        }
        created = tool("modelfinder_create_eval_config", config_args, "03-config")
        config = created.get("config") or created.get("eval_config")
        (REPO / "triage-eval.json").write_text(json.dumps(config, indent=2))

        py = sys.executable
        evalpy = str(ROOT / "skills/eval-models/scripts/eval_models.py")
        run([py, evalpy, "triage-eval.json", "--dry-run"], "04-dry-run")
        run([py, evalpy, "triage-eval.json", "--out", "results"], "05-eval-run", {"MF_DEMO_KEY": "demo-not-a-real-key"})
        (OUT / "05-summary.md").write_text((REPO / "results" / "summary.md").read_text())
        results = json.loads((REPO / "results" / "results.json").read_text())

        tool("modelfinder_rank_eval_results", {"results": results}, "06-rank")
        tool("modelfinder_evidence_report", {"results": results}, "07-evidence")
        tool("modelfinder_generate_routing", {"results": results}, "08-routing")

        # Example 2: the model in use is being retired. Each candidate carries its lifecycle from the provider's
        # deprecations page (synthetic here); the retirement rule needs 90 days left as of the planning date.
        def life(retires_on: Optional[str]) -> Dict[str, Any]:
            return {"retires_on": retires_on, "source": "https://example.com/deprecations", "checked": "2026-12-16"}

        migrate_candidates = [
            {**cand("current", "legacy-model", 0.80, 3.20), "lifecycle": life("2027-01-31")},
            {**cand("successor-a", "succ-a", 0.50, 2.00), "lifecycle": life(None)},
            {**cand("successor-b", "succ-b", 0.30, 1.20), "lifecycle": life("2027-02-15")},
            {**cand("successor-c", "succ-c", 0.20, 0.80), "lifecycle": None},
        ]
        migrate_args = {
            **{k: v for k, v in config_args.items() if k not in ("candidates", "eligibility")},
            "candidates": migrate_candidates,
            "eligibility": {"min_pass_rate": 0.9, "min_days_before_retirement": 90, "as_of": "2026-12-16"},
        }
        created = tool("modelfinder_create_eval_config", migrate_args, "11-migrate-config")
        (REPO / "migrate-eval.json").write_text(json.dumps(created.get("config") or created.get("eval_config"), indent=2))
    finally:
        server.terminate()

    run([py, evalpy, "migrate-eval.json", "--out", "migrate-results"], "12-migrate-run", {"MF_DEMO_KEY": "demo-not-a-real-key"})
    (OUT / "12-migrate-summary.md").write_text((REPO / "migrate-results" / "summary.md").read_text())
    routepy = str(ROOT / "skills/route-models/scripts/make_routing.py")
    (REPO / "guards.json").write_text(json.dumps({"checks": [
        {"type": "json_keys", "keys": ["category"]},
        {"type": "regex", "pattern": '"category":\\s*"(billing|refund|bug|other)"'}]}, indent=2))
    run([py, routepy, "--results", "results/results.json", "--guards", "guards.json",
         "--chain", "standard,premium", "--out", "routing"], "09-make-routing")
    run([py, "routing/router.py", "routing/routing.json", "My card was charged twice this month."],
        "10-router", {"MF_DEMO_KEY": "demo-not-a-real-key"})
    migrate = json.loads((REPO / "migrate-results" / "results.json").read_text())
    server2 = subprocess.Popen([sys.executable, "-I", str(ROOT / "mcp/server.py")], cwd=REPO, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                               env={"MODEL_FINDER_ROOT": str(REPO), "PATH": os.environ["PATH"]})
    try:
        for i, (method, params) in enumerate([
                ("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                "clientInfo": {"name": "demo", "version": "1"}}),
                ("tools/call", {"name": "modelfinder_rank_eval_results", "arguments": {"results": migrate}}),
                ("tools/call", {"name": "modelfinder_evidence_report", "arguments": {"results": migrate}})], 1):
            server2.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}) + "\n")
            server2.stdin.flush()
            reply = json.loads(server2.stdout.readline())
            if method == "tools/call":
                name = "13-migrate-rank" if "rank" in params["name"] else "14-migrate-evidence"
                (OUT / f"{name}.md").write_text(reply["result"]["content"][0]["text"])
    finally:
        server2.terminate()
    httpd.shutdown()
    print("ok", sorted(p.name for p in OUT.iterdir()))


if __name__ == "__main__":
    main()

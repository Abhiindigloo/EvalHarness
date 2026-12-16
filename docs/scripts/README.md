# Re-creating the walkthrough and the demo video

These scripts produce [`docs/WALKTHROUGH.md`](../WALKTHROUGH.md) and `assets/demo/model-finder-demo.{mp4,gif}` from one real Model Finder session. The session runs on a copy of `evaluations/fixture-repo`, against three mock models served on `127.0.0.1:8765`. It makes no network calls and uses no real API keys.

```bash
# 1. Record a session: MCP tools over stdio, plus the eval, routing and router CLIs
python3 docs/scripts/record_walkthrough.py . /tmp/mf-demo

# 2. Render the walkthrough page from the recorded outputs
python3 docs/scripts/render_walkthrough.py /tmp/mf-demo/out docs/scripts/walkthrough.tmpl.md > docs/WALKTHROUGH.md

# 3. Render the demo video (needs Pillow and ffmpeg, plus the Geist Mono, Instrument Sans and Instrument Serif fonts)
npm install --prefix /tmp/mf-fonts @fontsource/geist-mono @fontsource/instrument-sans @fontsource/instrument-serif
python3 docs/scripts/make_demo_video.py /tmp/mf-demo/out /tmp/mf-fonts/node_modules/@fontsource assets/demo
```

Latencies change slightly from run to run. Everything else is deterministic: pass rates, costs and the recommendation.

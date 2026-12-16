"""Render the Model Finder demo video (MP4 + GIF) from a recorded walkthrough session.

Every figure shown comes from the recorded outputs in <out dir> (see record_walkthrough.py); the models are
local mock models with synthetic prices. Usage: python3 make_video.py <out dir> <fonts dir> <dest dir>
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

OUT, FONTS, DEST = (Path(a) for a in sys.argv[1:4])
W, H, FPS = 1280, 720, 30
PAPER, INK, GRAPHITE, RULE, PANEL, SIGNAL = "#f3f0e8", "#1c1b19", "#6b675e", "#d9d3c4", "#ebe6da", "#cd462a"


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / name), size)


MONO = font("geist-mono/files/geist-mono-latin-400-normal.woff2", 17)
MONO_B = font("geist-mono/files/geist-mono-latin-600-normal.woff2", 17)
MONO_S = font("geist-mono/files/geist-mono-latin-400-normal.woff2", 14)
SANS = font("instrument-sans/files/instrument-sans-latin-400-normal.woff2", 24)
SANS_B = font("instrument-sans/files/instrument-sans-latin-600-normal.woff2", 24)
SERIF = font("instrument-serif/files/instrument-serif-latin-400-normal.woff2", 54)
SERIF_XL = font("instrument-serif/files/instrument-serif-latin-400-normal.woff2", 96)

Line = Tuple[str, str]  # (text, style): style in "", "b", "dim", "sig"


@dataclass
class Scene:
    plate: str
    title: str
    prompt: str
    tool: str
    lines: List[Line]
    seconds: float
    reveal: float = 0.08  # seconds per output line
    special: Optional[str] = None
    note: str = ""
    extra: dict = field(default_factory=dict)


def md_table(path: Path, start: str) -> List[List[str]]:
    rows, on = [], False
    for raw in path.read_text().splitlines():
        if raw.startswith(start):
            on = True
        if on:
            if not raw.startswith("|"):
                break
            if set(raw.replace("|", "").strip()) <= set("-: "):
                continue
            rows.append([c.strip().strip("`") for c in raw.strip("|").split("|")])
    return rows


def pad(cells: List[str], widths: List[int]) -> str:
    return "  ".join(c[:w].ljust(w) for c, w in zip(cells, widths)).rstrip()


def build_scenes() -> List[Scene]:
    audit = md_table(OUT / "01-audit.md", "| Model")
    a_lines: List[Line] = [(pad(["MODEL", "PROVIDER", "HARD-CODED", "FIRST LOCATION"], [28, 10, 17, 25]), "dim")]
    for r in audit[1:8]:
        a_lines.append((pad([r[0], r[1], r[5], r[6].split(",")[0]], [28, 10, 17, 25]), ""))
    a_lines.append((f"… {len(audit) - 8} more · line content never returned, only file:line", "dim"))

    draft = (OUT / "02-draft.md").read_text()
    dropped = re.search(r"Dropped for privacy: (\d+) \(([^)]*)\)", draft)
    tickets = re.findall(r"### (tickets-\d+)\nSource: `[^`]*`\n\n> ([^\n]*)\nReference output: `([^`]*)`", draft)
    d_lines: List[Line] = [(f"Dropped for privacy: {dropped.group(1)} drafts ({dropped.group(2).replace('×', 'x ')})", "sig"), ("", "")]
    for tid, text, ref in tickets:
        d_lines.append((pad([tid, text[:58], ref], [11, 58, 8]), ""))

    cfg = (OUT / "03-config.md").read_text().splitlines()
    c_lines: List[Line] = [("Config is valid.", "b")] + [(l[2:], "") for l in cfg[1:6]]
    c_lines += [("", ""), ('"eligibility": {"min_pass_rate": 0.9, "max_p95_ms": 1000}', "sig")]

    run = (OUT / "05-eval-run.txt").read_text().splitlines()
    e_lines: List[Line] = [(run[1], "dim")]
    calls = [l.split() for l in run[2:-1]]  # candidate, example, "run", "N:", outcome
    first = calls[0][0]
    for c in calls:
        if c[0] == first:
            e_lines.append((pad([c[0], c[1], f"run {c[3]}", c[4]], [10, 12, 8, 6]), "sig" if c[4] == "fail" else ""))
    for cand in dict.fromkeys(c[0] for c in calls if c[0] != first):
        mine = [c for c in calls if c[0] == cand]
        ok = sum(1 for c in mine if c[4] == "pass")
        e_lines.append((pad([cand, "all examples", f"{len(mine)} runs", f"{ok}/{len(mine)} pass"], [10, 12, 8, 12]), ""))
    e_lines += [("", ""), (run[-1], "b")]

    rank = md_table(OUT / "06-rank.md", "| Model")
    r_lines: List[Line] = [(pad(["MODEL", "PASS RATE", "ELIGIBLE", "COST / PASS", "MEDIAN"], [10, 10, 11, 12, 8]), "dim")]
    for r in rank[1:]:
        r_lines.append((pad([r[0], r[1], r[2], r[3], r[4]], [10, 10, 11, 12, 8]), "sig" if r[2] == "eligible" and r is rank[1] else ""))
    reason = rank[-1][7]
    r_lines += [("", ""), (f"{rank[-1][0]}: {reason}", "dim")]
    cascade = next(l for l in (OUT / "06-rank.md").read_text().splitlines() if l.startswith("Cascade"))
    r_lines.append((cascade, "dim"))
    best = re.search(r"\*\*Cheapest eligible model:\*\* (\S+)", (OUT / "06-rank.md").read_text()).group(1)

    tags = md_table(OUT / "07-evidence.md", "| Tag")
    ev = (OUT / "07-evidence.md").read_text()
    v_lines: List[Line] = [(re.sub(r"\*\*", "", ev.splitlines()[0]).split(", fingerprints")[0], "dim"), ("", "")]
    v_lines.append((pad(["TAG"] + [h.upper() for h in tags[0][1:]], [8, 14, 14, 14]), "dim"))
    for r in tags[1:]:
        v_lines.append((pad(r, [8, 14, 14, 14]), "sig" if "67%" in " ".join(r) else ""))
    v_lines += [("", ""), ("Missing evidence is never a pass: a model without it is 'unknown'.", "dim")]

    mk = (OUT / "09-make-routing.txt").read_text().splitlines()
    rt = json.loads((OUT / "10-router.txt").read_text().split("\n", 1)[1])
    o_lines: List[Line] = [(mk[1], "b"), ("Guards: reply is JSON with a known category", "dim"), ("", ""),
                           ('$ router.py routing.json "My card was charged twice this month."', "dim"),
                           (f"reply      {rt['text']}", "sig"), (f"model      {rt['model_id']}", ""),
                           (f"escalated  {str(rt['escalated']).lower()}", ""),
                           (f"latency    {rt['attempts'][0]['latency_ms']:.0f} ms", "")]

    mig = md_table(OUT / "13-migrate-rank.md", "| Model")
    g_lines: List[Line] = [("lifecycle from each provider's deprecations page; window: 90 days", "dim"), ("", ""),
                           (pad(["MODEL", "PASS", "ELIGIBLE", "COST / PASS", "WHY"], [13, 6, 11, 12, 40]), "dim")]
    for r in mig[1:]:
        why = r[7].replace("min_days_before_retirement: ", "") if r[7] != "-" else "passes; no retirement announced"
        why = re.sub(r"\(add lifecycle.*\)", "", why).replace(", needs at least 90 days", "").strip()
        why = re.sub(r"retires (\S+) \((\d+) days from \S+\)", r"retires \1: \2 days left", why)
        g_lines.append((pad([r[0], r[1], r[2], r[3], why], [13, 6, 11, 12, 44]), "sig" if r[2] == "eligible" else ""))
    g_lines += [("", ""), ("Unverified lifecycle = unknown, never a silent pass.", "dim")]

    return [
        Scene("", "", "", "", [], 4.0, special="title"),
        Scene("01", "Audit", "Which AI models does this repo use?", "modelfinder_audit_models", a_lines, 7.0),
        Scene("02", "Draft tests", "Draft eval examples from our test files.", "modelfinder_draft_eval_examples", d_lines, 6.5),
        Scene("03", "Set the bar", "Test mini, standard and premium. I need 90% right, p95 under 1 s.",
              "modelfinder_create_eval_config", c_lines, 6.5, note="Checked before any paid call."),
        Scene("04", "Evaluate", "Run it.", "eval_models.py · your keys · your machine", e_lines, 7.5, reveal=0.1,
              note="The only step that calls providers."),
        Scene("05", "Rank", "Which one should we use?", "modelfinder_rank_eval_results", r_lines, 7.5,
              note=f"Cheapest eligible: {best}", extra={"best": best}),
        Scene("06", "Evidence", "How sure can we be?", "modelfinder_evidence_report", v_lines, 6.5),
        Scene("07", "Route", "Standard first, premium as fallback.", "make_routing.py · router.py", o_lines, 7.0,
              note="Nothing deployed. You decide."),
        Scene("08", "Migrate", "Our model retires on 31 Jan. Which successor?", "migrate-model · rank with a retirement rule",
              g_lines, 8.0, reveal=0.12, note="Same tickets. The retirement window decides.", extra={"best": "x"}),
        Scene("", "", "", "", [], 5.0, special="end"),
    ]


def draw_text(d: ImageDraw.ImageDraw, xy: Tuple[int, int], text: str, f: ImageFont.FreeTypeFont, fill: str) -> None:
    d.text(xy, text, font=f, fill=fill)


def frame_title(d: ImageDraw.ImageDraw, t: float, end: bool) -> None:
    a = min(1.0, t / 0.6)
    ink = INK if a >= 1 else _mix(PAPER, INK, a)
    gr = _mix(PAPER, GRAPHITE, a)
    if not end:
        draw_text(d, (120, 250), "Model Finder", SERIF_XL, ink)
        draw_text(d, (124, 380), "The cheapest model that passes your own tests.", SANS, gr)
        draw_text(d, (124, 440), "1.4.0  ·  runs locally  ·  no keys for the tools", MONO_S, gr)
        d.ellipse((1090, 300, 1110, 320), fill=_mix(PAPER, SIGNAL, a))
    else:
        draw_text(d, (120, 230), "Advice only.", SERIF, ink)
        draw_text(d, (120, 300), "It never changes your code or your model.", SERIF, ink)
        draw_text(d, (124, 410), "github.com/Abhiindigloo/EvalHarness", MONO_B, _mix(PAPER, SIGNAL, a))
        draw_text(d, (124, 450), "pip: model-finder-mcp  ·  Claude Code · Cursor · Codex · Copilot · Gemini CLI", MONO_S, gr)
        draw_text(d, (124, 600), "Demo with local mock models, synthetic prices and retirement dates. Not a provider benchmark.", MONO_S, gr)


def _mix(a: str, b: str, k: float) -> str:
    ca, cb = [int(a[i:i + 2], 16) for i in (1, 3, 5)], [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * k):02x}" for x, y in zip(ca, cb))


def frame_scene(d: ImageDraw.ImageDraw, s: Scene, t: float) -> None:
    # left rail: plate and title
    draw_text(d, (64, 64), f"PLATE {s.plate}", MONO_S, GRAPHITE)
    d.line((64, 90, 230, 90), fill=RULE, width=1)
    draw_text(d, (64, 104), s.title, SERIF, INK)
    if s.note:
        words, rows, cur = s.note.split(), [], ""
        for w in words:  # wrap to the left rail
            if len(cur) + len(w) + 1 > 24 and cur:
                rows.append(cur)
                cur = w
            else:
                cur = f"{cur} {w}".strip()
        rows.append(cur)
        for i, row in enumerate(rows):
            draw_text(d, (64, 196 + i * 20), row, MONO_S, SIGNAL if s.extra.get("best") else GRAPHITE)
    # prompt typed
    x0 = 300
    typed = s.prompt[: int(max(0.0, t - 0.2) * 38)]
    draw_text(d, (x0, 64), "YOU", MONO_S, GRAPHITE)
    draw_text(d, (x0 + 48, 60), typed + ("▌" if len(typed) < len(s.prompt) and int(t * 4) % 2 == 0 else ""), SANS, INK)
    t_tool = 0.2 + len(s.prompt) / 38 + 0.3
    if t < t_tool:
        return
    draw_text(d, (x0, 112), "TOOL", MONO_S, GRAPHITE)
    draw_text(d, (x0 + 48, 110), s.tool, MONO, GRAPHITE)
    d.rectangle((x0, 150, W - 64, H - 64), fill=PANEL)
    shown = int((t - t_tool - 0.25) / s.reveal) + 1 if t > t_tool + 0.25 else 0
    lines = s.lines[:shown]
    max_rows = 20
    if len(lines) > max_rows:  # scroll like a terminal
        lines = lines[-max_rows:]
    y = 172
    for text, style in lines:
        f = MONO_B if style in ("b",) else MONO
        fill = {"": INK, "b": INK, "dim": GRAPHITE, "sig": SIGNAL}[style]
        if style == "sig" and text and not text.startswith(('"', "reply", "Dropped")):
            d.ellipse((x0 + 8, y + 7, x0 + 16, y + 15), fill=SIGNAL)
        draw_text(d, (x0 + 28, y), text, f, fill)
        y += 23


def render(scenes: List[Scene], sink: Callable[[bytes], None]) -> int:
    count = 0
    for s in scenes:
        n = int(s.seconds * FPS)
        for i in range(n):
            t = i / FPS
            img = Image.new("RGB", (W, H), PAPER)
            d = ImageDraw.Draw(img)
            if s.special:
                frame_title(d, t, s.special == "end")
            else:
                frame_scene(d, s, t)
            # progress hairline
            d.line((64, H - 32, 64 + (W - 128) * (count / total_frames(scenes)), H - 32), fill=INK, width=1)
            sink(img.tobytes())
            count += 1
    return count


def total_frames(scenes: List[Scene]) -> int:
    return sum(int(s.seconds * FPS) for s in scenes)


def main() -> None:
    DEST.mkdir(parents=True, exist_ok=True)
    scenes = build_scenes()
    mp4 = DEST / "model-finder-demo.mp4"
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
                           "-crf", "23", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(mp4)],
                          stdin=subprocess.PIPE)
    n = render(scenes, ff.stdin.write)
    ff.stdin.close()
    if ff.wait():
        raise SystemExit("ffmpeg failed")
    gif = DEST / "model-finder-demo.gif"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp4), "-vf",
                    "fps=10,scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=32[p];[b][p]paletteuse=dither=none",
                    str(gif)], check=True)
    print(f"{n} frames, {n / FPS:.1f}s ->", mp4, gif)


if __name__ == "__main__":
    main()

"""Probe-Reels für @onebetterthought mit berechneten Hintergründen (postet nichts).

Läuft im Workflow 'OBT-Vorschau'. Lädt die Videos in den Release "reels" und schickt die Links per Telegram.
"""
import json, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from autopilot.obt import render  # noqa: E402
from autopilot.aktien import pipeline as ap  # noqa: E402
from autopilot.core import tg_text  # noqa: E402

PROBES = [
    ("rain", 4711, ["You don't owe everyone an explanation.", "Some people only understand", "what benefits them.",
                    "Silence is also an answer.", "Protect your peace."]),
    ("dust", 815, ["You kept giving.", "They kept taking.", "That's not kindness anymore.",
                   "Choosing yourself is not selfish."]),
    ("ocean", 2027, ["Not everyone will choose you.", "Let them go quietly.", "The right ones stay",
                     "without being asked."]),
]
tmp = Path(tempfile.gettempdir())
links = {}
for style, seed, texts in PROBES:
    n = len(texts)
    lines = [{"text": t, "size": 116 if i == n - 1 else (104 if i == 0 else 90), "gap": 1.1 if i == n - 2 else 0.75}
             for i, t in enumerate(texts)]
    stills = [f"gen:{style}:{seed + 97 * i}" for i in range(n)]
    out = tmp / f"preview_obt_{style}.mp4"
    render.render(lines, stills, out, handle="@onebetterthought", seed=seed, cover_path=tmp / f"preview_obt_{style}.jpg",
                  rain=style == "rain")
    ap.store_video(out)
    links[out.stem] = ap.video_url(out.name)
out_dir = ROOT / "data" / "obt_preview"
out_dir.mkdir(parents=True, exist_ok=True)
(out_dir / "links.json").write_text(json.dumps(links, indent=1), encoding="utf-8")
print(json.dumps(links, indent=1))
try:
    tg_text("🎬 OBT-Vorschau (berechnete Hintergründe, nichts gepostet):\n" + "\n".join(f"{k}: {v}" for k, v in links.items()))
except Exception as e:
    print("Telegram:", e)

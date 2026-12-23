"""Probe-Reel für @onebetterthought aus einem eigenen Video (postet nichts).

Aufruf: python tools/obt_own_preview.py <video-asset-name im Release "reels">
"""
import sys, tempfile
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from autopilot.obt import render  # noqa: E402
from autopilot.aktien import pipeline as ap  # noqa: E402
from autopilot.core import tg_text  # noqa: E402

asset = sys.argv[1]
tmp = Path(tempfile.gettempdir())
src = ROOT / "data" / "own_clips" / asset          # eigene Clips liegen im Repo (vom Nutzer freigegeben, öffentlich)
if not src.exists():
    src = tmp / asset
    r = requests.get(ap.video_url(asset), timeout=300)
    r.raise_for_status()
    src.write_bytes(r.content)
texts = ["Some paths you walk alone.", "Not because no one cares.", "Because it's yours to walk.", "Keep going."]
n = len(texts)
lines = [{"text": t, "size": 116 if i == n - 1 else (104 if i == 0 else 90), "gap": 1.1 if i == n - 2 else 0.75}
         for i, t in enumerate(texts)]
out = tmp / "preview_obt_own.mp4"
render.render(lines, [f"vid:{src}"] * n, out, handle="@onebetterthought", seed=23, cover_path=tmp / "preview_obt_own.jpg")
ap.store_video(out)
link = ap.video_url(out.name)
print(link)
try:
    tg_text(f"🎬 OBT-Probe aus eigenem Video (nichts gepostet):\n{link}")
except Exception as e:
    print("Telegram:", e)

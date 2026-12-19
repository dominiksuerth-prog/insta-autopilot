"""Vorher/Nachher-Vorschau für den neuen Aktien-Look (läuft im Workflow 'Aktien-Vorschau', postet nichts).

Rendert mit echten Kursen:
  1. Duell Rheinmetall vs. DAX (5 Jahre) – alter Look links, neuer rechts, als ein Video nebeneinander
  2. Neues Hauptformat Sparplan: 100 € im Monat seit 2016 in Nvidia
Die Videos kommen in den Release "reels", die Links per Telegram und nach data/aktien_preview/links.json.
"""
import json, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OLD_REV = sys.argv[1] if len(sys.argv) > 1 else "aecacfd"

# alter Look: reel.py aus dem Stand vor dem Umbau als Nachbarmodul laden
old_src = subprocess.run(["git", "show", f"{OLD_REV}:autopilot/aktien/reel.py"], cwd=ROOT, check=True,
                         capture_output=True, text=True).stdout
(ROOT / "autopilot" / "aktien" / "reel_old.py").write_text(old_src, encoding="utf-8")

from autopilot.aktien import reel, reel_old, pipeline, music  # noqa: E402
from autopilot.aktien.assets import setup_fonts  # noqa: E402
from autopilot.core import tg_text  # noqa: E402

setup_fonts()
OUT = ROOT / "data" / "aktien_preview"
OUT.mkdir(parents=True, exist_ok=True)
tmp = Path(tempfile.gettempdir())
opts = {"handle": "@aktien_nachgerechnet", "use_logo": True}


def render(mod, fmt, params, name):
    d = mod.FORMATS[fmt].prepare(params)
    trk = music.track_for(name, mod.FORMATS[fmt].total(d) + 2, str(tmp))
    path = tmp / f"{name}.mp4"
    mod.render_format(fmt, d, str(path), opts=opts, music=trk)
    return path


duel = {"tickers": ["RHM.DE", "^GDAXI"], "period": "5", "eur": True, "question": ""}
old = render(reel_old, "duell", duel, "preview_duell_alt")
m200 = render(reel, "mythos", {"ticker": "^GSPC", "myth": "zweihundert", "eur": False, "question": ""}, "preview_mythos_200")
new = render(reel, "duell", duel, "preview_duell_neu")
side = tmp / "preview_vorher_nachher.mp4"
ff = reel._ffmpeg()
subprocess.run([ff, "-y", "-i", str(old), "-i", str(new), "-filter_complex",
                "[0:v]scale=540:-2,pad=iw+12:ih:0:0:black[a];[1:v]scale=540:-2[b];[a][b]hstack=inputs=2[v]",
                "-map", "[v]", "-map", "1:a?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                "-pix_fmt", "yuv420p", "-shortest", str(side)], check=True)
idea = pipeline._validate({"format": "sparplan", "tickers": ["NVDA"], "start": 2016, "monthly": 100})
spar = render(reel, "sparplan", pipeline._params(idea), "preview_sparplan_nvda")
app = render(reel, "sparplan_app", pipeline._params(idea), "preview_sparplan_app_nvda")
app2 = render(reel, "sparplan_app", {"ticker": "BAYN.DE", "start": 2015, "monthly": 100, "eur": True, "question": ""},
              "preview_sparplan_app_bayer")

links = {}
for p in (side, new, spar, m200, app, app2):
    pipeline.store_video(p)
    links[p.stem] = pipeline.video_url(p.name)
(OUT / "links.json").write_text(json.dumps(links, indent=1), encoding="utf-8")
print(json.dumps(links, indent=1))
try:
    tg_text("🎬 Aktien-Vorschau (neuer Look, nichts gepostet):\n" + "\n".join(f"{k}: {v}" for k, v in links.items()))
except Exception as e:
    print("Telegram:", e)

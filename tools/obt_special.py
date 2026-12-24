"""Sonder-Reel für @onebetterthought aus einem eigenen Video – freigegeben und eingeplant.

Aufruf: python tools/obt_special.py <spec.json>
spec: {"clip": "...mp4", "lines": [...], "mood": "calm", "caption": "...", "scheduled": "ISO", "shift_queue": true}
"""
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from autopilot import core  # noqa: E402
from autopilot.obt import pipeline  # noqa: E402

spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
cfg = core.load_config()
ch = cfg["channels_by_id"]["onebetterthought"]
state = core.load_state()
if any(p.get("special_key") == spec["key"] for p in state["posts"].values()):
    print("schon angelegt"); sys.exit(0)
script = {"format": "sermon", "theme": spec.get("theme", "special"), "lines": spec["lines"], "mood": spec.get("mood", "calm"),
          "caption": spec["caption"], "no_clip": True, "own_clip": spec["clip"], "special": True}
post_id = core.now().strftime("%Y%m%d-%H%M") + "-special"
fields = pipeline.build(cfg, ch, post_id, script)
if spec.get("shift_queue"):
    core.shift_queue(cfg, state, ch, spec["scheduled"], 1)
state["posts"][post_id] = {"channel": ch["id"], "status": "approved", "created": core.now().isoformat(), **fields,
                           "scheduled": spec["scheduled"], "special_key": spec["key"]}
core.save_state(state)
print(post_id, fields["video_url"])
try:
    core.tg_text(f"🎄 Sonder-Reel eingeplant für {spec['scheduled'][:16]}:\n{fields['video_url']}")
except Exception as e:
    print("Telegram:", e)

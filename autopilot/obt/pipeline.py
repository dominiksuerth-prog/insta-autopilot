"""@onebetterthought-Reels: Text von Claude, Bilder aus dem Archiv, Clip von Google, Stimme/Musik/Schnitt lokal."""
import json, random, tempfile, time
from pathlib import Path

from .. import genai
from . import library, render

ROOT = Path(__file__).resolve().parent.parent.parent
MAX_CLIPS_PER_MONTH = 9          # je Clip ca. 0,42 $ (Omni 1.2, 5 s) – hält den Monat unter der 4,50-€-Bremse

THEMES = ["self-respect", "keeping promises to yourself", "boundaries", "walking alone for a while",
          "consistency over intensity", "restraint and staying quiet", "discipline when motivation is gone",
          "starting again after failing", "the quiet work nobody sees", "running your own race",
          "patience with slow progress", "owning your mornings"]

PROMPT = """You write short, cinematic voice-over scripts for the faceless Instagram account {handle}
(black-and-white, quiet mentor voice, deep male narrator). Tone: calm, honest, a little hard – never shouting,
never cheesy. No clichés like "grind", "hustle", "beast mode", no soft therapy words ("healing", "you deserve",
"soul"), no emojis in the script.

Theme for this reel: {theme}
Format: {fmt}
- "sermon": 5 to 7 short spoken lines (max 12 words each, most shorter), building to one hard, quotable last line.
- "short": exactly 2 or 3 short spoken lines (max 10 words each) – a quick, screenshot-worthy thought.

Hook and loop rules (important):
- Line 1 is the hook: 3 to 5 words, it appears on screen in the first second. Make it stop the scroll
  (a hard truth or a contrast, not a question like "Did you know").
- Strong patterns (vary them): "X is not Y. It is Z." / "A and B are two different things." / one hard consequence.
- The LAST line repeats one key word from line 1, so the reel loops naturally back to the start.
- Speak to "you". English.

Rules:
- Original words only. No quotes from real people, no names, no statistics, no medical or psychological claims.
- Never mention self-harm, suicide, death wishes or giving up on life. Struggle = discipline, setbacks, doubt.
- No religion, no politics.
- Do not repeat ideas from these recent scripts:
{recent}

Also choose:
- "mood": one of alone, struggle, rise, calm (the images will be picked from this mood).
- "clip_mood": mood for the final moving shot (sermon only).
- "clip_motion": one sentence describing subtle, slow, realistic motion for animating a still photo of that mood
  (breathing, rain, dust in light, slow push-in). No fast moves, no cuts.
- "caption": line 1 adds ONE new thought (max 12 words, not a copy of the script).{question}
  Then exactly this line: "Send this to someone who needs it tonight."
  Then exactly 3 relevant lowercase hashtags on one line.

Answer with JSON only: {{"lines": [...], "mood": "...", "clip_mood": "...", "clip_motion": "...", "caption": "..."}}"""


def _models():
    try:
        return json.loads((ROOT / "data" / "obt" / "chosen.json").read_text())
    except Exception:
        ms = genai.list_models()
        return {"image": genai.pick(ms, genai.IMAGE_MODELS, ["image"]), "video": genai.pick(ms, genai.VIDEO_MODELS, ["omni"])}


def recent_scripts(state, ch_id, n=12):
    posts = sorted((p for p in state["posts"].values() if p["channel"] == ch_id and p.get("format") == "reel_obt"),
                   key=lambda p: p.get("created", ""), reverse=True)
    return [" / ".join(p.get("script", [])) for p in posts[:n]]


def plan(cfg, ch, state, wish="", fmt=None):
    import anthropic
    from ..core import _extract_json
    n = sum(1 for p in state["posts"].values() if p["channel"] == ch["id"] and p.get("format") == "reel_obt")
    fmt = fmt or "sermon"   # Reel-Tag: Sermon mit KI-Clip; sonst "short" (ohne Clip, fast kostenlos)
    month = time.strftime("%Y-%m")
    sermons = sum(1 for p in state["posts"].values() if p["channel"] == ch["id"] and p.get("format") == "reel_obt"
                  and (p.get("idea") or {}).get("format") == "sermon" and (p.get("created") or "").startswith(month)
                  and p.get("status") != "replaced")
    if fmt == "sermon" and sermons >= MAX_CLIPS_PER_MONTH:
        fmt = "short"   # Budget: max. ~9 KI-Clips im Monat (≈ 3,50 €), Rest als Kurz-Reel
    question = ("\n  Line 2 of the caption: one calm, short question to the reader (no yes/no question)."
                if n % 3 == 2 else "")
    theme = wish or random.choice(THEMES)
    rec = "\n".join("- " + r for r in recent_scripts(state, ch["id"])) or "- (none yet)"
    msg = anthropic.Anthropic().messages.create(
        model=cfg.get("claude_model", "claude-sonnet-5-5"), max_tokens=900,
        messages=[{"role": "user", "content": PROMPT.format(handle=ch["handle"], theme=theme, fmt=fmt, recent=rec, question=question)}])
    data = _extract_json("".join(b.text for b in msg.content if getattr(b, "type", "") == "text"))
    lines = [str(x).strip() for x in data.get("lines", []) if str(x).strip()][: (3 if fmt == "short" else 7)]
    if not lines:
        raise RuntimeError("Claude hat kein Skript geliefert")
    mood = data.get("mood") if data.get("mood") in library.MOODS else "struggle"
    cm = data.get("clip_mood") if data.get("clip_mood") in library.MOODS else mood
    return {"format": fmt, "theme": theme, "lines": lines, "mood": mood, "clip_mood": cm,
            "clip_motion": data.get("clip_motion", "slow push-in, subtle natural motion"),
            "caption": data.get("caption", "").strip()}


def build(cfg, ch, post_id, script):
    rng = random.Random(post_id)
    notes = []
    sizes = lambda i, n: 116 if i == n - 1 else (104 if i == 0 else 90)
    lines = [{"text": t, "size": sizes(i, len(script["lines"])), "gap": 1.1 if i == len(script["lines"]) - 2 else 0.75}
             for i, t in enumerate(script["lines"])]
    clip_path = None
    if script["format"] == "sermon":
        stills = library.pick(script["mood"], 3, rng)
        hero = library.pick(script["clip_mood"], 1, rng)
        if hero:
            try:
                m = _models()
                prompt = (f"Animate this black and white photograph: {script['clip_motion']} Very slow, subtle, "
                          "realistic motion, almost still. Keep the exact look: black and white 35mm film, deep blacks, "
                          "film grain. Faces stay turned away or in shadow. One continuous shot, no cuts, no text.")
                b = genai.video(prompt, m["video"], first_frame=("image/jpeg", hero[0].read_bytes()), seconds=5,
                                what=f"Clip {post_id}")
                clip_path = Path(tempfile.gettempdir()) / f"{post_id}_clip.mp4"
                clip_path.write_bytes(b)
            except genai.GenAILimit as e:
                notes.append(f"ℹ️ Ohne Video-Clip: {e}")
                stills += hero
            except Exception as e:
                notes.append(f"ℹ️ Video-Clip fehlgeschlagen, nur Bilder: {str(e)[:150]}")
                stills += hero
    else:   # "short": 2 Bilder, Schnitt pro Zeile, endet wieder auf Bild 1 (Loop)
        stills = library.pick(script["mood"], 2, rng)[:2]
    if not stills:
        raise RuntimeError("Bildarchiv ist leer – erst Nachschub abwarten")
    out_dir = ROOT / "docs" / "insta" / ch["id"] / post_id
    out_dir.mkdir(parents=True, exist_ok=True)
    name = f"{ch['id']}_{post_id}.mp4"
    tmp = Path(tempfile.gettempdir()) / name
    t0 = time.time()
    total = render.render(lines, stills, tmp, clip_path=clip_path, handle=ch["handle"], seed=rng.randint(1, 999),
                          cover_path=out_dir / "cover.jpg", rain=script["mood"] == "alone")
    print(f"OBT-Reel gerendert in {time.time() - t0:.0f} s ({total:.1f} s lang): {name}")
    from ..aktien.pipeline import store_video, video_url
    store_video(tmp)
    base = cfg["public_base_url"].rstrip("/")
    caption = script["caption"] or "Send this to someone who needs it tonight."
    return {"urls": [f"{base}/{ch['id']}/{post_id}/cover.jpg"], "video": name, "video_url": video_url(name),
            "caption": caption, "topic": "Reel: " + script["lines"][0][:60], "script": script["lines"],
            "idea": {k: script[k] for k in ("format", "theme", "mood")}, "format": "reel_obt",
            "ai_generated": True, "check": notes}

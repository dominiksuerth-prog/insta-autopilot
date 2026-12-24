import re
"""@onebetterthought-Reels: Text von Claude, Bilder aus dem Archiv, Clip von Google, Stimme/Musik/Schnitt lokal."""
import json, random, tempfile, time
from pathlib import Path

from .. import genai
from . import library, render

ROOT = Path(__file__).resolve().parent.parent.parent
MAX_CLIPS_PER_MONTH = 9          # je Clip ca. 0,42 $ (Omni 1.2, 5 s) – hält den Monat unter der 4,50-€-Bremse

THEMES = [  # 12/2026: Fokus auf Selbstwert & Menschen – laut Wettbewerbs-Analyse die stärksten Themen der Nische
    "boundaries with people who drain you", "people-pleasing and always saying yes", "self-respect",
    "letting go of people who don't choose you", "being the one who always gives", "silence as an answer",
    "not explaining yourself to everyone", "outgrowing people", "being underestimated",
    "keeping promises to yourself", "trusting yourself again", "staying calm when provoked",
    "walking alone for a while", "choosing peace over being right"]

PROMPT = """You write short, cinematic voice-over scripts for the faceless Instagram account {handle}
(black-and-white, quiet mentor voice, deep male narrator). Tone: calm, honest, a little hard – never shouting,
never cheesy. No clichés like "grind", "hustle", "beast mode", no soft therapy words ("healing", "you deserve",
"soul"), no emojis in the script.

Theme for this reel: {theme}
Format: {fmt}
- "sermon": 4 or 5 short spoken lines (max 10 words each, most shorter), building to one hard, quotable last line.
  The whole reel must stay under 20 seconds – cut every word that is not needed.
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
  Then exactly 3 relevant lowercase hashtags on one line. No calls to share, follow, like or comment.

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
    no_clip = fmt == "sermon_noclip"
    fmt = "sermon" if fmt in (None, "sermon", "sermon_noclip") else fmt
    month = time.strftime("%Y-%m")
    sermons = sum(1 for p in state["posts"].values() if p["channel"] == ch["id"] and p.get("format") == "reel_obt"
                  and (p.get("idea") or {}).get("format") == "sermon" and (p.get("created") or "").startswith(month)
                  and p.get("status") != "replaced")
    if fmt == "sermon" and sermons >= MAX_CLIPS_PER_MONTH:
        no_clip = True   # Budget: max. ~9 KI-Clips im Monat (≈ 3,50 €), Rest als langer Reel ohne Clip
    question = ("\n  Line 2 of the caption: one calm, short question to the reader (no yes/no question)."
                if n % 3 == 2 else "")
    theme = wish or random.choice(THEMES)
    rec = "\n".join("- " + r for r in recent_scripts(state, ch["id"])) or "- (none yet)"
    data, err = None, None
    for _ in range(3):   # das Modell denkt teils lange nach -> genug Tokens und bis zu 3 Versuche
        try:
            msg = anthropic.Anthropic().messages.create(
                model=cfg.get("claude_model", "claude-sonnet-5-5"), max_tokens=6000,
                messages=[{"role": "user", "content": PROMPT.format(handle=ch["handle"], theme=theme, fmt=fmt,
                                                                    recent=rec, question=question)}])
            data = _extract_json("".join(b.text for b in msg.content if getattr(b, "type", "") == "text"))
            if data.get("lines"):
                break
        except Exception as e:
            err = e
            print("Skript-Versuch fehlgeschlagen:", str(e)[:200], getattr(locals().get("msg"), "stop_reason", ""))
    if not data:
        raise RuntimeError(f"Claude hat kein JSON geliefert ({err})")
    lines = [str(x).strip() for x in data.get("lines", []) if str(x).strip()][: (3 if fmt == "short" else 7)]
    if not lines:
        raise RuntimeError("Claude hat kein Skript geliefert")
    mood = data.get("mood") if data.get("mood") in library.MOODS else "struggle"
    cm = data.get("clip_mood") if data.get("clip_mood") in library.MOODS else mood
    return {"format": fmt, "theme": theme, "lines": lines, "mood": mood, "clip_mood": cm,
            "clip_motion": data.get("clip_motion", "slow push-in, subtle natural motion"),
            "caption": data.get("caption", "").strip(), "no_clip": no_clip}


def series_info(ch, day):
    """Serie „Day X / 30“ ab ch['series_start'] – jeder Tag eine Folge, danach nächste Staffel."""
    import datetime as _dt
    st = ch.get("series_start")
    if not st or day is None:
        return None
    d = (day - _dt.date.fromisoformat(st)).days
    if d < 0:
        return None
    n, season = d % 30 + 1, d // 30 + 1
    return {"n": n, "season": season,
            "tag": f"DAY {n} / 30" + (f"  ·  S{season}" if season > 1 else ""),
            "outro": f"Day {n + 1} tomorrow." if n < 30 else "Season complete. New one tomorrow."}


SHARE_LINE = "📩 Send this to someone who needs to hear it today."


def series_caption(caption, si):
    """Caption um Serien-Zeile, Folge-Grund und Teilen-Aufruf ergänzen (idempotent)."""
    lines = [l for l in (caption or "").splitlines()
             if not re.match(r"^Day \d+/30", l) and not l.startswith("Follow so you don't miss")
             and not l.startswith("📩 Send this") and l.strip() != "Send this to someone who needs it tonight."]
    tags = [l for l in lines if l.strip().startswith("#")]
    body = [l for l in lines if not l.strip().startswith("#")]
    while body and not body[-1].strip():
        body.pop()
    while body and not body[0].strip():
        body.pop(0)
    head = [f"Day {si['n']}/30 · one better thought a day.", ""] if si else []
    foot = []      # 12/2026: keine „Send this …“/„Follow …“-Aufrufe mehr – Instagram stuft das als Engagement-Köder ein
    return "\n".join(head + body + foot + ([""] + tags if tags else []))


OWN_DIR = ROOT / "data" / "own_clips"


def _own_clip(post_id):
    """Nächstes unbenutztes eigenes Video (data/own_clips). Gleicher Post -> gleicher Clip (Neu-Rendern)."""
    if not OWN_DIR.exists():
        return None
    reg = OWN_DIR / "used.json"
    used = json.loads(reg.read_text(encoding="utf-8")) if reg.exists() else {}
    for name, pid in used.items():
        if name != "_turn" and pid == post_id and (OWN_DIR / name).exists():
            return OWN_DIR / name
    free = sorted(p for p in OWN_DIR.glob("*.mp4") if p.name not in used)
    turn = used.get("_turn", 0)
    used["_turn"] = turn + 1                      # Mischung: eigenes Video höchstens jedes 2. Reel
    pick = free[0] if free and turn % 2 == 0 else None
    if pick:
        used[pick.name] = post_id
    reg.write_text(json.dumps(used, indent=1), encoding="utf-8")
    return pick


def build(cfg, ch, post_id, script, day=None):
    rng = random.Random(post_id)
    notes = []
    sizes = lambda i, n: 116 if i == n - 1 else (104 if i == 0 else 90)
    lines = [{"text": t, "size": sizes(i, len(script["lines"])), "gap": 1.1 if i == len(script["lines"]) - 2 else 0.75}
             for i, t in enumerate(script["lines"])]
    clip_path = None
    if script.get("clip"):   # Recycling: gespeicherten Clip wiederverwenden (keine neuen Kosten)
        try:
            import requests
            from ..aktien.pipeline import video_url
            r = requests.get(video_url(script["clip"]), timeout=120)
            r.raise_for_status()
            clip_path = Path(tempfile.gettempdir()) / script["clip"]
            clip_path.write_bytes(r.content)
        except Exception as e:
            if not script.get("no_clip"):
                notes.append(f"ℹ️ Gespeicherter Clip nicht ladbar, nur Bilder: {str(e)[:120]}")
            clip_path = None
    gen_style = None
    own = (OWN_DIR / script["own_clip"]) if script.get("own_clip") else \
        _own_clip(post_id) if ch.get("backgrounds") == "generated" and not clip_path else None
    if own:
        # 12/2026: eigenes Handy-Video – jeder Clip nur für ein Reel
        stills = [f"vid:{own}"] * max(2, len(lines))
        notes.append(f"🎥 Eigenes Video: {own.name}")
    elif ch.get("backgrounds") == "generated" and not clip_path:
        # 12/2026: berechnete Hintergründe statt Bildarchiv – jedes Reel einmalig, kostenlos, kein KI-Clip
        from . import genbg
        pref = {"alone": ["rain"], "calm": ["ocean", "dust"], "struggle": ["dust", "rain"], "rise": ["dust", "ocean"]}
        gen_style = rng.choice(pref.get(script.get("mood"), genbg.STYLES))
        base = rng.randint(1, 10 ** 6)
        stills = [f"gen:{gen_style}:{base + 97 * i}" for i in range(max(2, len(lines)))]
    elif script["format"] == "sermon" and script.get("clip"):
        stills = library.pick(script["mood"], 3, rng, avoid=script.get("avoid_stills"))
        if clip_path is None:
            stills += library.pick(script["clip_mood"], 1, rng)
    elif script["format"] == "sermon" and script.get("no_clip"):   # langer Reel ohne KI-Clip: 4 Bilder, kostenlos
        stills = library.pick(script["mood"], 4, rng, avoid=script.get("avoid_stills"))
    elif script["format"] == "sermon":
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
                clip_path = Path(tempfile.gettempdir()) / f"{ch['id']}_clip_{post_id}.mp4"
                clip_path.write_bytes(b)
            except genai.GenAILimit as e:
                notes.append(f"ℹ️ Ohne Video-Clip: {e}")
                stills += hero
            except Exception as e:
                notes.append(f"ℹ️ Video-Clip fehlgeschlagen, nur Bilder: {str(e)[:150]}")
                stills += hero
    else:   # "short": 2 Bilder, Schnitt pro Zeile, endet wieder auf Bild 1 (Loop)
        stills = library.pick(script["mood"], 2, rng, avoid=script.get("avoid_stills"))[:2]
    if not stills:
        raise RuntimeError("Bildarchiv ist leer – erst Nachschub abwarten")
    out_dir = ROOT / "docs" / "insta" / ch["id"] / post_id
    out_dir.mkdir(parents=True, exist_ok=True)
    name = f"{ch['id']}_{post_id}.mp4"
    tmp = Path(tempfile.gettempdir()) / name
    t0 = time.time()
    si = None if script.get("special") else series_info(ch, day)   # Sonder-Reel (z. B. Feiertag): ohne „Day X“
    total = render.render(lines, stills, tmp, clip_path=clip_path, handle=ch["handle"], seed=rng.randint(1, 999),
                          cover_path=out_dir / "cover.jpg", rain=(gen_style == "rain") if gen_style else script["mood"] == "alone",
                          tag=si and si["tag"], outro=si and si["outro"])
    print(f"OBT-Reel gerendert in {time.time() - t0:.0f} s ({total:.1f} s lang): {name}")
    from ..aktien.pipeline import store_video, video_url
    store_video(tmp)
    clip_name = script.get("clip") if clip_path else None   # nicht ladbarer Clip -> nicht als gespeichert eintragen
    if clip_path and not clip_name:   # KI-Clip aufheben -> kann beim Recycling erneut genutzt werden
        try:
            store_video(clip_path)
            clip_name = clip_path.name
        except Exception as e:
            print("Clip nicht gespeichert:", e)
    base = cfg["public_base_url"].rstrip("/")
    caption = series_caption(script["caption"] or "", si)
    return {"urls": [f"{base}/{ch['id']}/{post_id}/cover.jpg"], "video": name, "video_url": video_url(name),
            "caption": caption, "topic": "Reel: " + script["lines"][0][:60], "script": script["lines"],
            "idea": dict({k: script[k] for k in ("format", "theme", "mood")}, no_clip=bool(script.get("no_clip"))),
            "format": "reel_obt",
            "clip": clip_name, "stills": [getattr(s, "name", str(s)) for s in stills], "recycled_from": script.get("recycled_from"),
            "ai_generated": True, "check": notes}


# ---------------------------------------------------------------- Recycling (ab Mitte Januar 2027)
RECYCLE_FROM = "2027-01-15"
RECYCLE_MIN_AGE_DAYS = 45
RECYCLE_EVERY = 4            # höchstens jeder 4. Post ist recycelt (Instagram wertet „Originalität“ im 30-Tage-Fenster)
RECYCLE_TOP_SHARE = 0.2      # nur die besten 20 % nach Aufrufen

CAPTION_PROMPT = """Write a fresh Instagram caption for this reel on {handle} (black-and-white, calm mentor voice).
Script: {script}
Line 1: one new thought (max 12 words, not a copy of the script).{question}
Then exactly 3 relevant lowercase hashtags on one line. No calls to share, follow, like or comment.
Answer with the caption text only."""


def recycle_candidate(state, ch, today):
    """Bester alter Reel, der wieder dran sein darf – sonst None."""
    from datetime import datetime, timedelta
    if today.isoformat() < RECYCLE_FROM:
        return None
    mine = sorted((p for p in state["posts"].values() if p["channel"] == ch["id"] and p.get("status") != "replaced"),
                  key=lambda p: p.get("created", ""), reverse=True)
    if any(p.get("recycled_from") for p in mine[:RECYCLE_EVERY - 1]):
        return None
    pub = [(pid, p) for pid, p in state["posts"].items() if p["channel"] == ch["id"] and p.get("status") == "published"
           and p.get("format") == "reel_obt" and p.get("script") and (p.get("stats") or {}).get("views") is not None]
    if len(pub) < 5:
        return None
    pub.sort(key=lambda kv: kv[1]["stats"]["views"], reverse=True)
    top = pub[:max(1, int(len(pub) * RECYCLE_TOP_SHARE))]
    used = {p.get("recycled_from") for p in state["posts"].values() if p.get("recycled_from")
            and (p.get("created") or "") > (today - timedelta(days=90)).isoformat()}
    cutoff = (today - timedelta(days=RECYCLE_MIN_AGE_DAYS)).isoformat()
    for pid, p in top:
        if pid in used or (p.get("published") or "9999") > cutoff or p.get("recycled_from"):
            continue
        return pid, p
    return None


def remix(cfg, ch, state, old_id, old, post_id):
    """Gleicher Text und Ton, neue Bilder, neue Musik, neue Caption -> für Instagram ein neues Video."""
    import anthropic
    idea = old.get("idea") or {}
    script = {"format": idea.get("format", "sermon" if len(old["script"]) > 3 else "short"),
              "theme": idea.get("theme", ""), "lines": list(old["script"]), "mood": idea.get("mood", "struggle"),
              "clip_mood": idea.get("mood", "struggle"), "clip_motion": "", "clip": old.get("clip"),
              "avoid_stills": old.get("stills") or [], "recycled_from": old_id}
    try:
        q = "\nLine 2: one calm, short question to the reader." if random.random() < 0.34 else ""
        msg = anthropic.Anthropic().messages.create(
            model=cfg.get("claude_model", "claude-sonnet-5-5"), max_tokens=3000,
            messages=[{"role": "user", "content": CAPTION_PROMPT.format(handle=ch["handle"],
                                                                           script=" / ".join(script["lines"]), question=q)}])
        script["caption"] = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
    except Exception as e:
        print("Neue Caption fehlgeschlagen:", e)
        script["caption"] = old.get("caption", "")
    fields = build(cfg, ch, post_id, script)
    fields["check"] = [f"♻️ Neu geschnittene Version eines starken Reels ({old.get('topic', old_id)})"] + fields.get("check", [])
    return fields

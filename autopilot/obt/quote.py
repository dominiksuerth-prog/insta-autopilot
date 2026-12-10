"""@onebetterthought-Bildposts: ein S/W-Foto aus der Bildbibliothek + ein eigener Spruch (an Nicht-Reel-Tagen).

Kosten: nur ein kurzer Claude-Aufruf. Die Bilder kommen aus dem Archiv (Batch-Tarif, wird mehrfach genutzt).
"""
import random
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import library, render

ROOT = Path(__file__).resolve().parent.parent.parent
W, H = 1080, 1350          # 4:5 – größtes Feed-Format

PROMPT = """You write one original line for a black-and-white quote image on the faceless Instagram account {handle}
(discipline, mindset, quiet strength; calm mentor voice, a little hard, never cheesy).

Theme: {theme}
Rules:
- One line, 6 to 14 words, that people want to screenshot and send to a friend. English. Speak to "you" or state a truth.
- Original words only. No quotes or names of real people, no statistics, no medical or psychological claims.
- No clichés like "grind", "hustle", "beast mode", no emojis, no hashtags in the line.
- Never mention self-harm, suicide, death wishes or giving up on life.
- Do not repeat ideas from these recent lines:
{recent}

Also choose "mood": one of alone, struggle, rise, calm (the photo is picked from this mood),
and write "caption": 1-2 short lines in English that add one thought (not a copy of the line), then exactly this line:
"Send this to someone who needs it tonight." then 5 relevant lowercase hashtags on one line.

Answer with JSON only: {{"line": "...", "mood": "...", "caption": "..."}}"""


def recent_lines(state, ch_id, n=20):
    posts = sorted((p for p in state["posts"].values() if p["channel"] == ch_id and p.get("format") == "quote_obt"),
                   key=lambda p: p.get("created", ""), reverse=True)
    return [p.get("line", "") for p in posts[:n]]


def plan(cfg, ch, state, wish=""):
    import anthropic
    from ..core import _extract_json
    from .pipeline import THEMES
    theme = wish or random.choice(THEMES)
    rec = "\n".join("- " + r for r in recent_lines(state, ch["id"]) if r) or "- (none yet)"
    data, err = None, None
    for _ in range(3):   # gelegentlich kommt kein sauberes JSON – dann neu fragen
        try:
            msg = anthropic.Anthropic().messages.create(
                model=cfg.get("claude_model", "claude-sonnet-5-5"), max_tokens=4000,
                messages=[{"role": "user", "content": PROMPT.format(handle=ch["handle"], theme=theme, recent=rec)}])
            data = _extract_json("".join(b.text for b in msg.content if getattr(b, "type", "") == "text"))
            if isinstance(data, dict) and data.get("line"):
                break
        except Exception as e:
            err = e
    if not isinstance(data, dict):
        raise RuntimeError(f"Claude hat kein JSON geliefert ({err})")
    line = str(data.get("line", "")).strip().strip('"“”')
    if not line:
        raise RuntimeError("Claude hat keinen Spruch geliefert")
    mood = data.get("mood") if data.get("mood") in library.MOODS else "calm"
    return {"theme": theme, "line": line, "mood": mood, "caption": str(data.get("caption", "")).strip()}


def _wrap_balanced(d, text, f, maxw):
    """Zeilen möglichst gleich lang statt eines einzelnen Worts in der letzten Zeile."""
    words = text.split()
    best = render._wrap(d, words, f, maxw)
    n = len(best)
    for w in range(int(maxw * 0.6), maxw, 20):
        trial = render._wrap(d, words, f, w)
        if len(trial) == n:
            return trial
    return best


def render_image(img_path, text, out_path, handle="@onebetterthought", seed=1):
    src = Image.open(img_path).convert("L")
    # 9:16 -> 4:5, Ausschnitt etwas oberhalb der Mitte (dort ist der dunkle Himmel/Raum für den Text)
    s = W / src.width
    src = src.resize((W, round(src.height * s)), Image.LANCZOS)
    top = max(0, min(src.height - H, int(src.height * 0.12)))
    a = np.asarray(src.crop((0, top, W, top + H))).astype(np.float32)
    # Kontrast, Abdunklung oben für Lesbarkeit, Vignette, Korn
    a = np.clip((a - 128) * 1.08 + 120, 0, 255)
    y = np.linspace(0, 1, H)[:, None]
    a *= 0.45 + 0.55 * np.clip((y - 0.08) / 0.5, 0, 1)
    xx, yy = np.meshgrid(np.linspace(-1, 1, W), np.linspace(-1, 1, H))
    a *= np.clip(1.15 - 0.45 * (xx ** 2 + yy ** 2), 0.55, 1)
    rng = np.random.default_rng(seed)
    g = rng.normal(0, 9, (H // 2, W // 2)).astype(np.float32)
    a += np.asarray(Image.fromarray(g).resize((W, H), Image.BILINEAR))
    im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).convert("RGB")

    d = ImageDraw.Draw(im)
    size = 92 if len(text) < 45 else (80 if len(text) < 70 else 70)
    f = render.font("serif", size, "SemiBold")
    lines = _wrap_balanced(d, text, f, 860)
    lh = int(size * 1.16)
    y0 = int(H * 0.27 - len(lines) * lh / 2)
    shadow = Image.new("L", (W, H), 0)
    sd = ImageDraw.Draw(shadow)
    for i, ln in enumerate(lines):
        t = " ".join(ln)
        x = (W - d.textlength(t, font=f)) / 2
        sd.text((x, y0 + i * lh), t, font=f, fill=200)
    shadow = shadow.filter(ImageFilter.GaussianBlur(14))
    im = Image.composite(Image.new("RGB", (W, H), 0), im, shadow.point(lambda v: int(v * 0.6)))
    d = ImageDraw.Draw(im)
    for i, ln in enumerate(lines):
        t = " ".join(ln)
        x = (W - d.textlength(t, font=f)) / 2
        d.text((x, y0 + i * lh), t, font=f, fill=(244, 242, 238))
    fh = render.font("cinzel", 26, "Regular")
    h = handle.upper()
    d.text(((W - d.textlength(h, font=fh)) / 2, H - 86), h, font=fh, fill=(200, 198, 194))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    im.save(out_path, "JPEG", quality=92)
    return out_path


def build(cfg, ch, post_id, q):
    img = library.pick(q["mood"], 1, random.Random(post_id))
    if not img:
        raise RuntimeError("Bildbibliothek ist leer")
    out = ROOT / "docs" / "insta" / ch["id"] / post_id / "1.jpg"
    render_image(img[0], q["line"], out, ch["handle"], seed=hash(post_id) % 10000)
    base = cfg["public_base_url"].rstrip("/")
    return {"format": "quote_obt", "topic": "Bild: " + q["line"][:60], "line": q["line"], "theme": q["theme"],
            "photo": img[0].name, "urls": [f"{base}/{ch['id']}/{post_id}/1.jpg"], "caption": q["caption"],
            "check": []}

"""Bildarchiv für @onebetterthought: KI-Bilder einmal erzeugen, mehrfach nutzen (Motiv höchstens alle 28 Tage).

data/obt/library/<name>.jpg + index.json {name: {mood, subject, created, used: [Datum, ...]}}
Nachschub kommt gesammelt über den Batch-Tarif (halber Preis, Ergebnis meist nach Minuten bis Stunden).
"""
import io, json, random
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .. import genai

ROOT = Path(__file__).resolve().parent.parent.parent
LIB = ROOT / "data" / "obt" / "library"
INDEX = LIB / "index.json"
PENDING = ROOT / "data" / "obt" / "batch.json"

MOODS = ["alone", "struggle", "rise", "calm"]
STYLE = ("Cinematic black and white photograph, shot on 35mm film (Kodak Tri-X 400), deep inky blacks, soft natural "
         "film grain, low-key lighting with a strong rim light, shallow depth of field, quiet and emotional mood. "
         "Keep the upper third of the frame dark and empty (night sky, shadow or plain wall) so white text can sit "
         "there. Vertical 9:16 frame. Photorealistic, award-winning cinematography. No text, no letters, no "
         "watermark, no logos. Faces turned away, in shadow or out of focus.")
SUBJECTS = {
    "alone": ["a man seen from behind at a rain-streaked window at night, city lights blurred outside",
              "an empty city street after rain, one streetlamp, a single person walking away far in the distance",
              "a person sitting on the edge of a bed at 4 a.m., pale window light on the floor",
              "a lone figure on an empty subway platform late at night, fluorescent light",
              "a person sitting alone on a bench by a dark lake in fog"],
    "struggle": ["a boxer sitting alone on a wooden bench in an empty old gym, head lowered, single hard top light",
                 "close-up of hands wrapping boxing tape around knuckles, side light, sweat",
                 "a runner climbing endless concrete stairs at night, breath visible in the cold",
                 "a man doing push-ups on a wet rooftop at dawn, city below in mist",
                 "a fighter's silhouette hitting a heavy bag in a dark gym, dust in a beam of light"],
    "rise": ["a lone figure on a mountain ridge above a sea of clouds, backlit by the low sun",
             "a runner on an empty coastal road at dawn, thick fog, long road into the mist",
             "a person standing at the top of a stadium staircase at sunrise, arms at their sides",
             "a climber's hand reaching the top edge of a rock face, sky behind",
             "a person opening a heavy door into bright light from a dark hallway"],
    "calm": ["a weathered marble statue of a Roman philosopher, half the face in shadow, rain drops on the stone",
             "an old wooden desk with a single candle and an open notebook in a dark room",
             "ocean waves breaking on dark rocks at night under moonlight",
             "a cup of coffee steaming on a windowsill at dawn, rain outside",
             "a person walking alone through a misty forest path, tall trees"],
}


def _today():
    return datetime.now(timezone.utc).date()


SEED = {"regenfenster": "alone", "strasse": "alone", "bettkante": "alone", "boxer": "struggle", "haende": "struggle",
        "laeufer": "rise", "grat": "rise", "statue": "calm"}


def load():
    try:
        return json.loads(INDEX.read_text())
    except Exception:
        return _seed()


def _seed():
    """Beim ersten Mal die 8 Ankerbilder aus data/obt/anchors als Grundstock übernehmen."""
    idx = {}
    for n, mood in SEED.items():
        src = ROOT / "data" / "obt" / "anchors" / f"{n}.jpg"
        if src.exists():
            LIB.mkdir(parents=True, exist_ok=True)
            (LIB / f"anchor-{n}.jpg").write_bytes(src.read_bytes())
            idx[f"anchor-{n}"] = {"mood": mood, "subject": n, "created": _today().isoformat(), "used": []}
    if idx:
        save(idx)
    return idx


def save(idx):
    LIB.mkdir(parents=True, exist_ok=True)
    INDEX.write_text(json.dumps(idx, indent=1, ensure_ascii=False))


def fresh(idx, mood, days=28):
    lim = (_today() - timedelta(days=days)).isoformat()
    return [n for n, m in idx.items() if m["mood"] == mood and (LIB / f"{n}.jpg").exists()
            and all(u < lim for u in m.get("used", []))]


def pick(mood, n, rng=None, mark=True, avoid=None):
    """Bis zu n Bilder einer Stimmung, die 28 Tage nicht genutzt wurden; notfalls die am längsten ungenutzten.
    avoid: Dateinamen, die nicht vorkommen sollen (z. B. Bilder der Originalversion beim Recycling)."""
    rng = rng or random.Random()
    idx = load()
    skip = {Path(a).stem for a in (avoid or [])}
    idx = {k: v for k, v in idx.items() if k not in skip} if skip else idx
    full = load() if skip else idx
    cand = fresh(idx, mood)
    rng.shuffle(cand)
    if len(cand) < n:
        rest = sorted((x for x in idx if idx[x]["mood"] == mood and x not in cand and (LIB / f"{x}.jpg").exists()),
                      key=lambda x: max(idx[x].get("used") or [""]))
        cand += rest
    if len(cand) < n:   # andere Stimmungen auffüllen
        others = [x for x in idx if x not in cand and (LIB / f"{x}.jpg").exists()]
        rng.shuffle(others)
        cand += others
    out = cand[:n]
    if mark:
        for x in out:
            full[x].setdefault("used", []).append(_today().isoformat())
        save(full)
    return [LIB / f"{x}.jpg" for x in out]


def to_jpg(b, width=1080, q=90):
    from PIL import Image
    im = Image.open(io.BytesIO(b)).convert("L").convert("RGB")
    if im.width > width:
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    buf = io.BytesIO(); im.save(buf, "JPEG", quality=q)
    return buf.getvalue()


def add(name, mood, subject, jpg_bytes):
    idx = load()
    (LIB / f"{name}.jpg").parent.mkdir(parents=True, exist_ok=True)
    (LIB / f"{name}.jpg").write_bytes(jpg_bytes)
    idx[name] = {"mood": mood, "subject": subject, "created": _today().isoformat(), "used": []}
    save(idx)


LIBRARY_FULL = 60   # ab so vielen Bildern kein automatischer Nachkauf mehr (spart ca. 1,30 $/Monat)


def needs():
    """Welche Stimmungen brauchen Nachschub (weniger als 4 frische Bilder)?"""
    idx = load()
    have = {m: sum(1 for v in idx.values() if v["mood"] == m) for m in MOODS}
    if len(idx) >= LIBRARY_FULL:   # Archiv reicht: Bilder werden rotiert statt nachgekauft
        return [m for m in MOODS if have[m] < 6]
    return [m for m in MOODS if len(fresh(idx, m)) < 4]


def refill(model, per_batch=8, log=print):
    """Einmal pro Lauf: fertigen Batch abholen oder bei Bedarf einen neuen starten. Kostet nur, wenn Nachschub fehlt."""
    try:
        pend = json.loads(PENDING.read_text())
    except Exception:
        pend = None
    if pend:
        res = genai.batch_poll(pend["name"])
        if res is None:
            return
        if res == "failed":
            log("Bild-Batch fehlgeschlagen – nächster Lauf startet neu")
        else:
            meta = {k["key"]: k for k in pend["items"]}
            for key, b in res.items():
                m = meta.get(key)
                if m:
                    add(key, m["mood"], m["subject"], to_jpg(b))
            log(f"Bildarchiv: {len(res)} neue Bilder")
        PENDING.unlink(missing_ok=True)
        return
    moods = needs()
    if not moods:
        return
    idx = load()
    used_subjects = {m["subject"] for m in idx.values()}
    items, rng = [], random.Random()
    while len(items) < per_batch:
        mood = moods[len(items) % len(moods)]
        subj = [s for s in SUBJECTS[mood] if s not in used_subjects] or SUBJECTS[mood]
        s = rng.choice(subj)
        variant = rng.choice(["", " Different angle and framing than usual.", " Wide shot.", " Close, intimate framing."])
        key = f"{mood}-{datetime.now(timezone.utc).strftime('%y%m%d%H%M')}-{len(items)}"
        items.append({"key": key, "mood": mood, "subject": s, "prompt": f"{s}.{variant}\n\n{STYLE}"})
    name = genai.batch_images([(i["key"], i["prompt"]) for i in items], model, size="1K")
    PENDING.parent.mkdir(parents=True, exist_ok=True)
    PENDING.write_text(json.dumps({"name": name, "items": [{k: i[k] for k in ("key", "mood", "subject")} for i in items]}))
    log(f"Bild-Batch gestartet ({len(items)} Bilder, halber Preis)")

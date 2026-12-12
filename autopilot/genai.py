"""Google-KI für Bilder (Nano Banana) und Videos (Veo) – mit eigener Kostenbremse.

Der Schlüssel kommt nur aus dem GitHub-Secret GEMINI_API_KEY. Jede Erzeugung wird vorher geschätzt und in
data/genai_spend.json mitgezählt (pro Monat). Ab WARN_EUR gibt es eine Telegram-Warnung, ab LIMIT_EUR wird
nichts Kostenpflichtiges mehr erzeugt (GenAILimit) – der Aufrufer nimmt dann den Look ohne KI-Bilder.
"""
import base64, json, os, time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
SPEND = ROOT / "data" / "genai_spend.json"
BASE = "https://generativelanguage.googleapis.com/v1beta"

USD_TO_EUR = 0.93
WARN_EUR = (3.0, 4.0)          # Warnungen per Telegram
LIMIT_EUR = 4.5                # harte Grenze pro Monat (Guthaben: 5 €)

# Schätzpreise in USD (Google-Preisliste, Stand Herbst 2026). Unbekannte Modelle werden vorsichtig hoch angesetzt.
IMAGE_USD = {"512": 0.045, "1K": 0.067, "2K": 0.101, "4K": 0.151}
VIDEO_USD_PER_S = [("omni-1.2", 0.07), ("omni", 0.10), ("lite", 0.05), ("fast", 0.15)]   # 720p
VIDEO_USD_UNKNOWN = 0.40

IMAGE_MODELS = ["gemini-nano-banana-2.1", "gemini-3.1-flash-image", "gemini-3.1-flash-image-preview"]
VIDEO_MODELS = ["gemini-omni-1.2-flash", "gemini-omni-1.1-flash", "veo-3.1-lite-generate-001"]


class GenAILimit(RuntimeError):
    pass


def _key():
    k = os.getenv("GEMINI_API_KEY", "")
    if not k:
        raise RuntimeError("GEMINI_API_KEY fehlt (GitHub-Secret)")
    return k


def _hdr():
    return {"x-goog-api-key": _key(), "Content-Type": "application/json"}


# ---------------------------------------------------------------- Kostenbremse

def _month():
    return datetime.now(timezone.utc).strftime("%Y-%m")


def _load():
    try:
        return json.loads(SPEND.read_text())
    except Exception:
        return {}


def spent_eur(month=None):
    return round(_load().get(month or _month(), {}).get("usd", 0.0) * USD_TO_EUR, 3)


def _notify(text):
    try:
        from .core import tg_text
        tg_text(text)
    except Exception as e:
        print("Telegram-Warnung nicht gesendet:", e)


def _post(*a, **k):
    """requests.post mit Erkennung „Guthaben leer“ (402): einmal pro Tag Telegram-Hinweis, dann sauber abbrechen."""
    r = requests.post(*a, **k)
    if r.status_code == 402:
        refund()   # nicht berechnet
        data = _load()
        day = datetime.now(timezone.utc).date().isoformat()
        if data.get("_credit_empty") != day:
            data["_credit_empty"] = day
            SPEND.parent.mkdir(parents=True, exist_ok=True)
            SPEND.write_text(json.dumps(data, indent=1))
            _notify("⚠️ Gemini-Guthaben ist aufgebraucht. Stimme läuft bis zum Aufladen mit der Ersatzstimme, "
                    "KI-Clips und -Bilder pausieren. Aufladen: aistudio.google.com → Billing.")
        raise GenAILimit("Gemini-Guthaben aufgebraucht (402)")
    return r


_LAST = {"usd": 0.0}


def refund(usd=None):
    """Nicht berechneten Aufruf (z. B. Guthaben leer) wieder abziehen."""
    usd = _LAST["usd"] if usd is None else usd
    if not usd:
        return
    data = _load()
    m = data.setdefault(_month(), {"usd": 0.0, "warned": [], "items": 0})
    m["usd"] = round(max(0.0, m["usd"] - usd), 4)
    m["items"] = max(0, m["items"] - 1)
    _LAST["usd"] = 0.0
    SPEND.parent.mkdir(parents=True, exist_ok=True)
    SPEND.write_text(json.dumps(data, indent=1))


def charge(usd, what, hard=True):
    """Vor jeder Erzeugung: prüfen, ob noch Budget da ist, dann mitzählen und ggf. warnen.
    hard=False (Stimme, < 1 Cent): wird mitgezählt, aber nie blockiert."""
    data = _load()
    m = data.setdefault(_month(), {"usd": 0.0, "warned": [], "items": 0})
    before = m["usd"] * USD_TO_EUR
    after = (m["usd"] + usd) * USD_TO_EUR
    if hard and after > LIMIT_EUR:
        raise GenAILimit(f"KI-Budget erreicht: {before:.2f} € von {LIMIT_EUR:.2f} € diesen Monat – {what} übersprungen")
    m["usd"] = round(m["usd"] + usd, 4)
    m["items"] += 1
    _LAST["usd"] = usd
    for w in WARN_EUR:
        if after >= w and w not in m["warned"]:
            m["warned"].append(w)
            _notify(f"⚠️ KI-Kosten diesen Monat: ca. {after:.2f} € (Warnschwelle {w:.0f} €). "
                    f"Bei {LIMIT_EUR:.2f} € stoppt der Autopilot die KI-Bilder automatisch.")
    SPEND.parent.mkdir(parents=True, exist_ok=True)
    SPEND.write_text(json.dumps(data, indent=1))
    return after


# ---------------------------------------------------------------- Modelle

def list_models():
    out, token = [], None
    for _ in range(10):
        r = requests.get(f"{BASE}/models", headers=_hdr(), params={"pageSize": 200, **({"pageToken": token} if token else {})}, timeout=60)
        r.raise_for_status()
        j = r.json()
        out += [{"name": m["name"].split("/", 1)[-1], "methods": m.get("supportedGenerationMethods", []),
                 "display": m.get("displayName", "")} for m in j.get("models", [])]
        token = j.get("nextPageToken")
        if not token:
            break
    return out


def pick(models, prefs, must):
    names = {m["name"] for m in models}
    for p in prefs:
        if p in names:
            return p
    cand = [m["name"] for m in models if all(s in m["name"] for s in must)]
    return sorted(cand)[-1] if cand else None


# ---------------------------------------------------------------- Bilder

def image(prompt, model, refs=(), aspect="9:16", size="1K", what="Bild"):
    """Erzeugt ein Bild, gibt Bytes zurück. refs = Liste von (mime, bytes) als Stil-Vorlagen."""
    charge(IMAGE_USD.get(size, 0.15), what)
    parts = [{"text": prompt}] + [{"inline_data": {"mime_type": mt, "data": base64.b64encode(b).decode()}} for mt, b in refs]
    body = {"contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": aspect, "imageSize": size}}}
    for attempt in range(3):
        r = _post(f"{BASE}/models/{model}:generateContent", headers=_hdr(), json=body, timeout=180)
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(10 * (attempt + 1)); continue
        if r.status_code != 200:
            raise RuntimeError(f"Bild-Fehler {r.status_code}: {r.text[:400]}")
        for c in r.json().get("candidates", []):
            for p in c.get("content", {}).get("parts", []):
                d = p.get("inlineData") or p.get("inline_data")
                if d and d.get("data"):
                    return base64.b64decode(d["data"])
        raise RuntimeError(f"Kein Bild in der Antwort: {r.text[:400]}")
    raise RuntimeError("Bild-Erzeugung mehrfach fehlgeschlagen")


# ---------------------------------------------------------------- Videos

def video_price(model, seconds):
    rate = next((p for k, p in VIDEO_USD_PER_S if k in model), VIDEO_USD_UNKNOWN)
    return rate * seconds


def video(prompt, model, first_frame=None, seconds=8, aspect="9:16", resolution="720p", what="Video"):
    """Erzeugt ein Video (optional aus einem Startbild), gibt MP4-Bytes zurück."""
    if "omni" in model:
        return omni_video(prompt, model, first_frame, seconds, aspect, resolution, what)
    charge(video_price(model, seconds), what)
    inst = {"prompt": prompt}
    if first_frame:
        mt, b = first_frame
        inst["image"] = {"inlineData": {"mimeType": mt, "data": base64.b64encode(b).decode()}}
    body = {"instances": [inst], "parameters": {"aspectRatio": aspect, "durationSeconds": str(seconds), "resolution": resolution}}
    r = _post(f"{BASE}/models/{model}:predictLongRunning", headers=_hdr(), json=body, timeout=120)
    if r.status_code != 200 and first_frame:
        # manche Versionen erwarten das Vertex-Format für Bilder
        inst["image"] = {"bytesBase64Encoded": base64.b64encode(first_frame[1]).decode(), "mimeType": first_frame[0]}
        r = _post(f"{BASE}/models/{model}:predictLongRunning", headers=_hdr(), json=body, timeout=120)
    if r.status_code != 200:
        raise RuntimeError(f"Video-Fehler {r.status_code}: {r.text[:400]}")
    op = r.json()["name"]
    for _ in range(90):
        time.sleep(10)
        s = requests.get(f"{BASE}/{op}", headers=_hdr(), timeout=60).json()
        if s.get("done"):
            if "error" in s:
                raise RuntimeError(f"Video-Fehler: {s['error']}")
            resp = s.get("response", {})
            samples = (resp.get("generateVideoResponse") or resp).get("generatedSamples") or resp.get("generatedVideos") or []
            uri = samples[0]["video"]["uri"]
            v = requests.get(uri, headers={"x-goog-api-key": _key()}, timeout=300, allow_redirects=True)
            v.raise_for_status()
            return v.content
    raise RuntimeError("Video nach 15 Minuten nicht fertig")


def omni_video(prompt, model, first_frame=None, seconds=8, aspect="9:16", resolution="720p", what="Video"):
    """Gemini Omni Flash über die Interactions-API (synchron). Länge wird über den Prompt gesteuert;
    berechnet wird vorsorglich 1 Sekunde mehr. Der Ton des Modells wird später ohnehin ersetzt."""
    charge(video_price(model, seconds + 1), what)
    inp = []
    if first_frame:
        mt, b = first_frame
        inp.append({"type": "image", "data": base64.b64encode(b).decode(), "mime_type": mt})
    inp.append({"type": "text", "text": f"{prompt} Duration: about {seconds} seconds. No dialogue."})
    body = {"model": model, "input": inp, "store": False, "background": False, "stream": False,
            "response_format": {"type": "video", "aspect_ratio": aspect, "resolution": resolution}}
    r = _post(f"{BASE}/interactions", headers=_hdr(), json=body, timeout=900)
    if r.status_code != 200:
        raise RuntimeError(f"Video-Fehler {r.status_code}: {r.text[:500]}")
    j = r.json()
    for step in j.get("steps", []):
        for c in step.get("content", []) or []:
            if c.get("type") == "video":
                if c.get("data"):
                    return base64.b64decode(c["data"])
                if c.get("uri"):
                    v = requests.get(c["uri"], headers={"x-goog-api-key": _key()}, timeout=300)
                    v.raise_for_status()
                    return v.content
    raise RuntimeError(f"Kein Video in der Antwort: {str(j)[:500]}")


# ---------------------------------------------------------------- Batch (halber Preis, Ergebnis später)

def batch_images(items, model, aspect="9:16", size="1K"):
    """items: [(key, prompt)]. Startet einen Batch-Auftrag und gibt dessen Namen zurück."""
    charge(IMAGE_USD.get(size, 0.15) * 0.5 * len(items), f"Bild-Batch ({len(items)} Bilder)")
    reqs = [{"request": {"contents": [{"role": "user", "parts": [{"text": p}]}],
                         "generationConfig": {"responseModalities": ["IMAGE"],
                                              "imageConfig": {"aspectRatio": aspect, "imageSize": size}}},
             "metadata": {"key": k}} for k, p in items]
    body = {"batch": {"display_name": f"obt-{int(time.time())}", "input_config": {"requests": {"requests": reqs}}}}
    r = _post(f"{BASE}/models/{model}:batchGenerateContent", headers=_hdr(), json=body, timeout=120)
    if r.status_code != 200:
        raise RuntimeError(f"Batch-Fehler {r.status_code}: {r.text[:400]}")
    return r.json()["name"]


def _find_images(obj, out, key=None):
    if isinstance(obj, dict):
        k = (obj.get("metadata") or {}).get("key") if isinstance(obj.get("metadata"), dict) else None
        key = k or key
        d = obj.get("inlineData") or obj.get("inline_data")
        if isinstance(d, dict) and d.get("data") and key:
            out.setdefault(key, base64.b64decode(d["data"]))
        for v in obj.values():
            _find_images(v, out, key)
    elif isinstance(obj, list):
        for v in obj:
            _find_images(v, out, key)


def batch_poll(name):
    """None = läuft noch, "failed" = gescheitert, sonst {key: bildbytes}."""
    r = requests.get(f"{BASE}/{name}", headers=_hdr(), timeout=120)
    if r.status_code != 200:
        print("Batch-Status nicht lesbar:", r.status_code, r.text[:200])
        return None
    j = r.json()
    state = str((j.get("metadata") or {}).get("state") or j.get("state") or "")
    if not j.get("done") and "SUCCEEDED" not in state:
        return "failed" if any(x in state for x in ("FAILED", "CANCELLED", "EXPIRED")) else None
    if "error" in j:
        return "failed"
    out = {}
    _find_images(j.get("response") or j, out)
    return out


TTS_MODELS = ["gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview", "gemini-2.5-flash-preview-tts"]


def speech(text, voice="Charon", style="", model=None, what="Stimme", system=""):
    """Gemini-Sprachausgabe -> (pcm16-Bytes, Samplerate). Sehr günstig (Bruchteil eines Cents pro Satz)."""
    import base64, re
    charge(0.003, what, hard=False)
    prompt = f"{style.strip()}\n\n{text}" if style else text
    last = None
    for m in ([model] if model else TTS_MODELS):
        body = {"contents": [{"parts": [{"text": prompt}]}],
                **({"systemInstruction": {"parts": [{"text": system}]}} if system else {}),
                "generationConfig": {"responseModalities": ["AUDIO"],
                                     "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}}
        r = _post(f"{BASE}/models/{m}:generateContent", headers=_hdr(), json=body, timeout=180)
        if r.status_code != 200:
            last = f"{m}: {r.status_code} {r.text[:200]}"
            continue
        for c in r.json().get("candidates", []):
            for part in c.get("content", {}).get("parts", []):
                d = part.get("inlineData") or part.get("inline_data")
                if d and d.get("data"):
                    mt = d.get("mimeType") or d.get("mime_type") or ""
                    sr = int((re.search(r"rate=(\d+)", mt) or [None, 24000])[1])
                    return base64.b64decode(d["data"]), sr
        last = f"{m}: keine Audiodaten"
    raise RuntimeError(f"Sprachausgabe fehlgeschlagen ({last})")

"""Schnitt für @onebetterthought-Reels: KI-Bilder (Ken Burns) + optionaler KI-Clip, Stimme, Musik, Untertitel.

Schwarz-weiß, Filmkorn, Vignette, Untertitel Wort für Wort im oberen Drittel. Stimme: Kokoro (frei, läuft lokal).
"""
import os, subprocess, urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H, FPS, SR = 1080, 1920, 30, 44100
CACHE = Path(os.getenv("OBT_CACHE", Path.home() / ".cache" / "obt"))
KOKORO = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
FONTS = {"serif": "ofl/cormorantgaramond/CormorantGaramond%5Bwght%5D.ttf",
         "cinzel": "ofl/cinzel/Cinzel%5Bwght%5D.ttf"}
VOICE = "am_onyx"


def ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def _fetch(url, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.stat().st_size < 1000:
        req = urllib.request.Request(url, headers={"User-Agent": "insta-autopilot"})
        path.write_bytes(urllib.request.urlopen(req, timeout=600).read())
    return path


def font(kind, size, var="SemiBold"):
    p = _fetch("https://raw.githubusercontent.com/google/fonts/main/" + FONTS[kind], CACHE / f"{kind}.ttf")
    f = ImageFont.truetype(str(p), size)
    try:
        f.set_variation_by_name(var)
    except Exception:
        pass
    return f


# ---------------------------------------------------------------- Stimme
_k = None


VOICE_GEMINI = "Charon"
# Das Sprachmodell liest jede Regieanweisung mit vor -> nur der reine Text; Tiefe und Tempo machen wir per Klangbearbeitung
VOICE_STYLE = ""
VOICE_TEMPO = 0.9          # 10 % langsamer
EPIC_FX = ("highpass=f=55,equalizer=f=110:t=q:w=1.2:g=5,equalizer=f=3200:t=q:w=1:g=2,lowpass=f=9000,"
           "acompressor=threshold=-20dB:ratio=3:attack=8:release=200:makeup=3,aecho=0.85:0.45:60|130:0.10|0.05")


def tts(text, speed=0.86):
    """Gemini-Stimme „Charon“ als Trailer-Erzähler (ca. 0,3 Cent pro Zeile); fällt Google aus -> Kokoro."""
    if os.getenv("GEMINI_API_KEY"):
        try:
            return tts_gemini(text)
        except Exception as e:
            print("Gemini-Stimme nicht verfügbar, nutze Kokoro:", str(e)[:160])
    return tts_kokoro(text, speed)


def tts_gemini(text):
    """Gemini „Charon“: holen, tiefer legen, Pausen kürzen, dann Länge prüfen (bis zu 3 Versuche)."""
    import hashlib, wave
    import soundfile as sf
    h = hashlib.sha1(f"{VOICE_GEMINI}|{VOICE_STYLE}|{text}".encode()).hexdigest()[:16]
    raw = CACHE / "tts" / f"{h}.wav"
    words = max(1, len(text.split()))
    max_s = 1.5 + words * 0.75           # ca. 0,5 s pro Wort – deutlich mehr heißt: Modell hat zusätzlich etwas gesprochen
    last = None
    for attempt in range(3):
        if not raw.exists():   # gleiche Zeile nicht doppelt bezahlen (z. B. beim Neu-Rendern)
            from .. import genai
            pcm, sr = genai.speech(text, VOICE_GEMINI, "", what="Stimme")
            raw.parent.mkdir(parents=True, exist_ok=True)
            with wave.open(str(raw), "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes(pcm)
        raw_v, sr_in = sf.read(raw, dtype="float32")
        tin, tout = CACHE / "_v_clean.wav", CACHE / "_v_out.wav"
        sf.write(tin, _tame_breaths(raw_v, sr_in), sr_in)
        subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(tin), "-af",
                        f"asetrate={int(sr_in * 0.94)},aresample={SR},atempo={VOICE_TEMPO / 0.94 * 0.94:.3f}," + EPIC_FX,
                        "-ac", "1", str(tout)], check=True)
        v, _ = sf.read(tout, dtype="float32")
        v = _squeeze_silence(v, SR, keep=0.45)
        nz = np.where(np.abs(v) > 0.02 * np.abs(v).max())[0]
        if len(nz):
            v = v[max(0, nz[0] - 600): nz[-1] + int(0.35 * SR)].copy()
            fl = int(0.012 * SR); v[:fl] *= np.linspace(0, 1, fl); v[-fl:] *= np.linspace(1, 0, fl)
        dur = len(v) / SR
        if dur <= max_s:
            return v / (np.abs(v).max() + 1e-6) * 0.9
        last = f"{dur:.1f} s für {words} Wörter (roh {sf.info(raw).duration:.1f} s)"
        print("Gemini-Zeile zu lang:", last, "– neuer Versuch")
        raw.unlink(missing_ok=True)
    raise RuntimeError(f"Gemini-Stimme zu lang ({last})")


def _cut_end_click(v, sr):
    """Gemini hängt an jede Aufnahme ein übersteuertes Rauschen (~0,15 s) nach kurzer Stille – das „Tsch“ zwischen
    den Sätzen. Erkennung: in den letzten 0,35 s springt der Pegel aus fast Stille schlagartig auf Höchstpegel."""
    fr = int(0.01 * sr)
    n = len(v) // fr
    if n < 40:
        return v
    e = np.sqrt((v[: n * fr].reshape(n, fr) ** 2).mean(axis=1))
    top = e.max()
    for j in range(max(1, n - 35), n):
        if e[j] > 0.3 * top and e[j] > 20 * (e[j - 1] + 1e-6):
            v = v[: (j - 1) * fr].copy()
            fl = min(int(0.015 * sr), len(v))
            v[-fl:] *= np.linspace(1, 0, fl)
            break
    return v


def _tame_breaths(v, sr, keep_db=-14):
    """Atmer/Zischen raus, bevor Kompressor und Höhen sie hochziehen.
    Stimmlose Stellen (kaum Energie 150–1000 Hz) werden um 14 dB abgesenkt, das Einatmen
    vor dem ersten Wort ganz entfernt. Echte s/t-Laute bleiben hörbar, nur leiser."""
    from scipy.signal import stft, istft
    if len(v) < sr // 5:
        return v
    v = _cut_end_click(v, sr)
    v = v.copy(); z = int(0.01 * sr); fl = int(0.015 * sr)   # Knacken in den ersten 10 ms
    v[:z] = 0; v[z:z + fl] *= np.linspace(0, 1, fl)
    nper = int(0.02 * sr)
    f, t, Z = stft(v, sr, nperseg=nper, noverlap=nper // 2)
    A = np.abs(Z)
    low = A[(f > 150) & (f < 1000)].sum(0)
    voiced = low > 0.08 * np.percentile(low, 95)
    # Lücken < 60 ms in stimmhaften Passagen schließen (Konsonanten mitten im Wort)
    idx = np.where(voiced)[0]
    for a, b in zip(idx[:-1], idx[1:]):
        if b - a <= 6:
            voiced[a:b] = True
    g = np.where(voiced, 1.0, 10 ** (keep_db / 20))
    if len(idx):
        g[: max(0, idx[0] - 2)] = 0.0            # Einatmen vor dem ersten Wort weg
    g = np.convolve(g, np.ones(3) / 3, "same")   # weiche Übergänge (~30 ms)
    _, y = istft(Z * g[None, :], sr, nperseg=nper, noverlap=nper // 2)
    y = y[: len(v)].astype(np.float32)
    fl = int(0.012 * sr)
    y[:fl] *= np.linspace(0, 1, fl); y[-fl:] *= np.linspace(1, 0, fl)
    return y


def _squeeze_silence(v, sr, keep=0.45, thr=0.02):
    """Kürzt Pausen innerhalb einer Zeile auf höchstens `keep` Sekunden."""
    fr = int(0.02 * sr)
    if len(v) < fr * 3:
        return v
    n = len(v) // fr
    e = np.sqrt((v[: n * fr].reshape(n, fr) ** 2).mean(axis=1))
    loud = e > thr * (e.max() + 1e-9)
    out, i, kf = [], 0, int(keep / 0.02)
    while i < n:
        j = i
        while j < n and loud[j] == loud[i]:
            j += 1
        seg = v[i * fr: j * fr]
        if not loud[i] and (j - i) > kf:
            seg = np.concatenate([seg[: kf // 2 * fr], seg[-(kf - kf // 2) * fr:]])
        out.append(seg)
        i = j
    out.append(v[n * fr:])
    return np.concatenate(out)


def tts_kokoro(text, speed=0.86):
    global _k
    import soundfile as sf
    if _k is None:
        from kokoro_onnx import Kokoro
        m = _fetch(KOKORO + "kokoro-v1.0.onnx", CACHE / "kokoro-v1.0.onnx")
        v = _fetch(KOKORO + "voices-v1.0.bin", CACHE / "voices-v1.0.bin")
        _k = Kokoro(str(m), str(v))
    s, sr = _k.create(text, voice=VOICE, speed=speed, lang="en-us")
    s = np.asarray(s, np.float32)
    nz = np.where(np.abs(s) > 0.01)[0]
    if len(nz):
        s = s[max(0, nz[0] - 600): nz[-1] + 2400]
    tin, tout = CACHE / "_v_in.wav", CACHE / "_v_out.wav"
    sf.write(tin, s, sr)
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(tin), "-af",
                    f"asetrate={int(sr * 0.95)},aresample={SR},atempo=1.0526,"
                    "equalizer=f=120:t=q:w=1:g=3,aecho=0.8:0.5:60|120:0.18|0.10", "-ac", "1", str(tout)], check=True)
    v, _ = sf.read(tout, dtype="float32")
    return v / (np.abs(v).max() + 1e-6) * 0.9


# ---------------------------------------------------------------- Musik (dunkle Fläche, sparsames Klavier, Schlag)
def music(total, hit_at, seed=1, key=0):
    from scipy.signal import lfilter
    rng = np.random.default_rng(seed)
    n = int(total * SR)
    t = np.arange(n) / SR
    base = 55 * 2 ** (key / 12)
    drone = np.sin(2 * np.pi * base * t) * 0.5 + np.sin(2 * np.pi * base * 1.5 * t) * 0.18 + np.sin(2 * np.pi * base * 2 * t) * 0.12
    drone *= 0.55 + 0.45 * np.sin(2 * np.pi * t / 9.0) ** 2
    out = drone * 0.22 + lfilter([0.02], [1, -0.98], rng.normal(0, 1, n)) * 0.25
    scale = [0, 3, 7, 10, 12, 15]
    nt = 1.6
    while nt < hit_at - 0.8:
        f = base * 4 * 2 ** (scale[rng.integers(len(scale))] / 12)
        i0 = int(nt * SR); L = min(int(3.5 * SR), n - i0)
        tt = np.arange(L) / SR
        out[i0:i0 + L] += (np.sin(2 * np.pi * f * tt) + 0.35 * np.sin(4 * np.pi * f * tt) + 0.12 * np.sin(6 * np.pi * f * tt)) * np.exp(-tt * 1.6) * 0.10
        nt += rng.choice([1.6, 2.4, 3.2])
    i0 = int(hit_at * SR)
    L = min(int(3.0 * SR), n - i0)
    if L > 0:
        tt = np.arange(L) / SR
        out[i0:] *= 0.3
        out[i0:i0 + L] += np.sin(2 * np.pi * (48 * np.exp(-tt * 3) + 32) * tt) * np.exp(-tt * 2.2) * 1.5
    fi = int(1.2 * SR); out[:fi] *= np.linspace(0, 1, fi)
    fo = int(1.5 * SR); out[-fo:] *= np.linspace(1, 0, fo)
    return out.astype(np.float32)


# ---------------------------------------------------------------- Text
def _wrap(draw, words, f, maxw):
    lines, cur = [], []
    for w in words:
        if cur and draw.textlength(" ".join(cur + [w]), font=f) > maxw:
            lines.append(cur); cur = [w]
        else:
            cur.append(w)
    return lines + ([cur] if cur else [])


def phrase(layer, text, t0, dur, t, f, color=245, y_center=0.3, maxw=880):
    d = ImageDraw.Draw(layer)
    words = text.split()
    total = sum(len(w) + 1 for w in words)
    lines = _wrap(d, words, f, maxw)
    lh = int(f.size * 1.18)
    y = int(H * y_center - len(lines) * lh / 2)
    acc = 0
    for ln in lines:
        x = (W - d.textlength(" ".join(ln), font=f)) / 2
        for w in ln:
            ws = t0 + dur * 0.92 * acc / total
            a = min(1.0, max(0.0, (t - ws) / 0.18))
            if a > 0:
                d.text((x, y), w, font=f, fill=int(color * a))
            x += d.textlength(w + " ", font=f)
            acc += len(w) + 1
        y += lh


# ---------------------------------------------------------------- Bilder
def load_still(path):
    im = Image.open(path).convert("L")
    s = max(W * 1.12 / im.width, H * 1.12 / im.height)
    im = im.resize((int(im.width * s), int(im.height * s)), Image.LANCZOS)
    return np.asarray(im, np.float32)


def ken_burns(arr, p, zoom=(1.0, 1.08), pan=(0.0, 0.0)):
    z = zoom[0] + (zoom[1] - zoom[0]) * p
    h0, w0 = arr.shape
    cw, ch = min(W * 1.0 / z * 1.0, w0), min(H * 1.0 / z, h0)
    cx = w0 / 2 + pan[0] * p * w0 * 0.03
    cy = h0 / 2 + pan[1] * p * h0 * 0.03
    box = tuple(int(round(v)) for v in (cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2))
    return np.asarray(Image.fromarray(arr.astype(np.uint8)).crop(box).resize((W, H), Image.BICUBIC), np.float32)


def load_clip(path):
    raw = subprocess.run([ffmpeg(), "-loglevel", "error", "-i", str(path), "-vf",
                          f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},format=gray",
                          "-r", "24", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, H, W)


MOVES = [((1.0, 1.07), (0, -1)), ((1.06, 1.0), (1, 0)), ((1.0, 1.08), (0, 0.5)), ((1.05, 1.0), (-1, 0))]


def render(lines, stills, out_path, clip_path=None, handle="@onebetterthought", seed=1, cover_path=None, rain=False,
           tag=None, outro=None):
    """lines: [{text, size?, gap?}] – stills: Bildpfade (eins pro Abschnitt) – clip: optional für den Schluss."""
    import soundfile as sf
    from scipy.signal import lfilter
    voice_parts, tl, t = [], [], 0.35
    voices = None
    if os.getenv("GEMINI_API_KEY"):
        try:   # alle Zeilen mit derselben Stimme – sonst komplett Kokoro
            voices = [tts_gemini(it["text"]) for it in lines]
        except Exception as e:
            print("Gemini-Stimme nicht verfügbar, ganzer Reel mit Kokoro:", str(e)[:160])
    if voices is None:
        voices = [tts_kokoro(it["text"]) for it in lines]
    for it, v in zip(lines, voices):
        d = len(v) / SR
        voice_parts.append((t, v)); tl.append(dict(it, t0=t, dur=d))
        t += d + it.get("gap", 0.7)
    total = t + 2.6
    if total > 75:
        raise RuntimeError(f"Reel wäre {total:.0f} s lang – abgebrochen")
    hit = tl[-1]["t0"] - 0.05
    # Ton
    mus = music(total, hit, seed=seed, key=int(seed) % 5 - 2)
    n = len(mus)
    voice = np.zeros(n, np.float32)
    for t0, v in voice_parts:
        i0 = int(t0 * SR); voice[i0:i0 + len(v)] += v[:n - i0]
    rng = np.random.default_rng(seed)
    mix = voice * 0.95 + mus * (1 - np.clip(np.convolve(np.abs(voice), np.ones(4410) / 4410, "same") * 4, 0, 0.5)) * 0.6
    if rain:
        mix += lfilter([0.3, -0.3], [1, -0.6], rng.normal(0, 1, n)).astype(np.float32) * 0.04
    mix = mix / (np.abs(mix).max() + 1e-6) * 0.89
    wav = CACHE / "_mix.wav"; CACHE.mkdir(parents=True, exist_ok=True)
    sf.write(wav, mix, SR)
    # Szenen: Bilder verteilt auf die Sätze, der Clip (falls da) übernimmt das letzte Drittel
    from . import genbg
    vids = {}

    def own_video(spec):
        """'vid:<pfad>' – eigenes Handy-Video, schwarz-weiß, leicht verlangsamt, etwas dunkler (Text lesbar)."""
        path, *opt = spec[4:].split("|")             # Optionen: "|dim=0.55|blur=3" (stärker abdunkeln / weichzeichnen)
        o = dict(x.split("=") for x in opt if "=" in x)
        dim, blur = float(o.get("dim", 0.82)), float(o.get("blur", 0))
        if path not in vids:
            vids[path] = load_clip(path)
        fr = vids[path]
        hh = fr[0].shape[0]
        yy = np.linspace(0, 1, hh, dtype=np.float32)[:, None]
        band = 1 - 0.45 * np.exp(-((yy - 0.3) / 0.13) ** 2)   # Textzone (oben) abdunkeln – lesbar auch vor unruhigem Bild

        def f(tt):
            k = int(tt * 0.85 * 24)
            n = len(fr)
            k = k % (2 * n - 2) if n > 1 else 0          # Ping-Pong statt Sprung, falls das Video zu kurz ist
            img = fr[k if k < n else 2 * n - 2 - k]
            if blur > 0:
                import cv2
                img = cv2.GaussianBlur(img, (0, 0), blur)
            return img.astype(np.float32) * dim * band
        return f

    imgs = [genbg.make(*str(p)[4:].split(":")[:1], int(str(p).split(":")[2])) if str(p).startswith("gen:")
            else own_video(str(p)) if str(p).startswith("vid:")
            else load_still(p) for p in stills]      # "gen:<stil>:<seed>" = berechnet, "vid:<pfad>" = eigenes Video
    clip = load_clip(clip_path) if clip_path else None
    n_img = len(imgs)
    starts = [0.0]
    if clip is not None and len(tl) >= 3:
        cut = tl[max(1, len(tl) - 3)]["t0"] - 0.2
        per = [tl[i]["t0"] - 0.15 for i in range(1, len(tl) - 2)]
        bounds = sorted(set([b for b in per if 0 < b < cut]))[:max(0, n_img - 1)]
        scenes = []
        edges = [0.0] + bounds + [cut]
        for i in range(len(edges) - 1):
            scenes.append((edges[i], edges[i + 1], ("img", i % n_img)))
        scenes.append((cut, total, ("vid",)))
    else:
        b = [tl[i]["t0"] - 0.15 for i in range(1, len(tl))]   # Schnitt pro Zeile; Bilder wechseln reihum (Loop zu Bild 1)
        edges = [0.0] + b + [total]
        scenes = [(edges[i], edges[i + 1], ("img", i % n_img)) for i in range(len(edges) - 1)]
    rate = 1.0
    if clip is not None:
        rate = min(1.0, (len(clip) / 24 - 0.1) / (total - scenes[-1][0]))

    def frame(sc, tt):
        a, b, src = sc
        p = min(max((tt - a) / max(b - a, 0.01), 0), 1.2)
        if src[0] == "img" and callable(imgs[src[1]]):
            return imgs[src[1]](tt)
        if src[0] == "img":
            z, pan = MOVES[src[1] % len(MOVES)]
            return ken_burns(imgs[src[1]], p, z, pan)
        return clip[min(max(int((tt - a) * rate * 24), 0), len(clip) - 1)].astype(np.float32)

    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    vign = 1 - 0.55 * (((xx / W - 0.5) ** 2 + (yy / H - 0.5) ** 2 * 0.6) / 0.35).clip(0, 1) ** 1.6
    # Korn halb aufgelöst und hochskaliert: wirkt wie Film, bläht die Datei aber nicht auf
    grains = [np.asarray(Image.fromarray(np.clip(rng.normal(128, 7, (H // 2, W // 2)), 0, 255).astype(np.uint8))
                         .resize((W, H), Image.BILINEAR), np.float32) - 128 for _ in range(6)]
    lut = np.clip(((np.arange(256) / 255) ** 1.12) * 255 * 1.04, 0, 255).astype(np.float32)
    f_hand = font("cinzel", 30, "Regular")
    f_tag = font("cinzel", 38, "Regular")
    proc = subprocess.Popen([ffmpeg(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}",
                             "-r", str(FPS), "-i", "-", "-i", str(wav), "-c:v", "libx264", "-preset", "veryfast",
                             "-crf", "21", "-maxrate", "9M", "-bufsize", "18M", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest",
                             "-movflags", "+faststart", str(out_path)], stdin=subprocess.PIPE)
    XF = 0.45
    cover_at = tl[0]["t0"] + tl[0]["dur"] + 0.1
    for fi in range(int(total * FPS)):
        tt = fi / FPS
        k = max(i for i, s in enumerate(scenes) if s[0] <= tt)
        base = frame(scenes[k], tt)
        if k + 1 < len(scenes) and scenes[k + 1][0] - tt < XF:
            al = 1 - (scenes[k + 1][0] - tt) / XF
            base = base * (1 - al) + frame(scenes[k + 1], tt) * al
        if hit - 0.35 < tt < hit + 0.1:
            base *= max(0.0, abs(tt - (hit - 0.12)) / 0.23)
        base = lut[np.clip(base, 0, 255).astype(np.uint8)] * vign
        layer = Image.new("L", (W, H), 0)
        for it in tl:
            last = it is tl[-1]
            first = it is tl[0] and len(tl) > 1   # Hook steht ab dem ersten Bild komplett da
            end = it["t0"] + it["dur"] + it.get("gap", 0.7)
            if (first or it["t0"] - 0.05 <= tt) and (tt < end or last):
                fade = 1.0 if last else min(1.0, max(0.0, (end - tt) / 0.25))
                phrase(layer, it["text"], -1.0 if first else it["t0"], 0.01 if first else it["dur"], tt,
                       font("serif", it.get("size", 90)),
                       color=int(245 * fade), y_center=0.28 if last else 0.30)
        dr = ImageDraw.Draw(layer)
        dr.text((W / 2, H * 0.94), handle, font=f_hand, fill=120, anchor="mm")
        if tag:     # Serien-Kennung ab dem ersten Bild (Grund zu folgen)
            dr.text((W / 2, H * 0.09), tag, font=f_tag, fill=175, anchor="mm")
        if outro and tt > total - 2.3:
            dr.text((W / 2, H * 0.86), outro, font=f_tag, fill=int(215 * min(1.0, (tt - (total - 2.3)) / 0.4)), anchor="mm")
        small = layer.resize((W // 4, H // 4), Image.BILINEAR)
        shade = np.clip(np.asarray(small.filter(ImageFilter.GaussianBlur(12)).resize((W, H), Image.BILINEAR), np.float32) / 255 * 3, 0, 1)
        glow = np.asarray(small.filter(ImageFilter.GaussianBlur(4)).resize((W, H), Image.BILINEAR), np.float32) * 0.25
        out = np.maximum(base * (1 - shade * 0.55) + glow, np.asarray(layer, np.float32)) + grains[fi % 6]
        out = np.clip(out, 0, 255).astype(np.uint8)
        if cover_path and abs(tt - cover_at) < 0.5 / FPS:
            Image.fromarray(out).convert("RGB").save(cover_path, quality=90)
        proc.stdin.write(out.tobytes())
    proc.stdin.close(); proc.wait()
    if proc.returncode != 0:
        raise RuntimeError("ffmpeg-Fehler beim Schnitt")
    return total

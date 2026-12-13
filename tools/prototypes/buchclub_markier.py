"""Alpha Buchclub – Format „Markier-Moment“: gezeichnete Buchseite, Textmarker streicht den Kernsatz an."""
import math, random, subprocess, wave
import numpy as np
import cairocffi as cairo

W, H, FPS = 1080, 1920, 30
OUT = "/tmp/sat/buchclub_probe.mp4"
HOOK = ["Seneca über die Zeit,", "die du verschwendest"]
LINES = [  # eigene Übersetzung aus dem Lateinischen (Ep. 1,1–3)
    "Manche Zeit wird uns entrissen,",
    "manche heimlich gestohlen,",
    "manche verrinnt einfach.",
    "Alles, Lucilius, gehört anderen –",
    "nur die Zeit gehört uns.",
]
MARK = [3, 4]                     # diese Zeilen werden markiert
SOURCE = "Seneca, Briefe an Lucilius 1 · eigene Übersetzung"
CTA = "Schick das jemandem, der das lesen muss."
T_READ, T_MARK, T_ZOOM, T_END = 3.6, 2.8, 2.2, 4.0
TOTAL = T_READ + T_MARK + T_ZOOM + T_END
N = int(TOTAL * FPS)
random.seed(4)

PX, PY, PW, PH = 90, 560, 900, 1020      # Seite
SERIF, SANS = "Lora", "Inter"
FS, LH = 47, 84
TX, TY = PX + 80, PY + 200

# ---------- Papier (einmal) ----------
rng = np.random.default_rng(1)
noise = rng.normal(0, 1, (PH // 4, PW // 4)).astype(np.float32)
import cv2
noise = cv2.resize(cv2.GaussianBlur(noise, (0, 0), 1.2), (PW, PH))
fine = rng.normal(0, 1, (PH, PW)).astype(np.float32)
paper = np.empty((PH, PW, 4), np.uint8)
base = np.array([236, 243, 246], np.float32)          # BGR, warmes Creme
yy, xx = np.mgrid[0:PH, 0:PW]
vign = 1 - 0.07 * (((xx - PW / 2) / (PW / 2)) ** 2 + ((yy - PH / 2) / (PH / 2)) ** 2)
for k in range(3):
    paper[..., k] = np.clip((base[k] + noise * 5 + fine * 2.5) * vign, 0, 255)
paper[..., 3] = 255
paper_s = cairo.ImageSurface.create_for_data(memoryview(bytearray(paper.tobytes())), cairo.FORMAT_ARGB32, PW, PH, PW * 4)


def text_w(ctx, s):
    return ctx.text_extents(s)[4]


def draw_page(mark_prog):
    """Seite inkl. Text und Marker auf eigene Fläche (für Zoom)."""
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, PW, PH)
    c = cairo.Context(s)
    c.set_source_surface(paper_s); c.paint()
    # Kopfzeile
    c.select_font_face(SERIF, cairo.FONT_SLANT_ITALIC, cairo.FONT_WEIGHT_NORMAL); c.set_font_size(28)
    c.set_source_rgba(0.35, 0.33, 0.3, 0.8); c.move_to(80, 95); c.show_text("Briefe an Lucilius")
    c.move_to(PW - 80 - text_w(c, "17"), 95); c.show_text("17")
    c.set_source_rgba(0.35, 0.33, 0.3, 0.35); c.set_line_width(1.5); c.move_to(80, 120); c.line_to(PW - 80, 120); c.stroke()
    c.select_font_face(SERIF, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL); c.set_font_size(FS)
    widths = [text_w(c, l) for l in LINES]
    # Marker (unter dem Text, Multiplizieren)
    total = sum(widths[i] for i in MARK)
    done = mark_prog * total
    for i in MARK:
        w = min(widths[i], max(0.0, done))
        done -= widths[i]
        if w <= 0:
            continue
        y = (TY - PY) + i * LH
        x0 = 80 - 10
        c.set_operator(cairo.OPERATOR_MULTIPLY)
        c.set_source_rgba(1.0, 0.62, 0.22, 0.75)
        c.move_to(x0, y - FS * 0.78 + random.Random(i).uniform(-3, 3))
        steps = max(2, int(w / 25))
        for k in range(steps + 1):
            c.line_to(x0 + w * k / steps + 14 * (k == steps), y - FS * 0.78 + math.sin(k * 1.7 + i) * 2.5)
        for k in range(steps, -1, -1):
            c.line_to(x0 + w * k / steps + 14 * (k == steps), y + FS * 0.25 + math.sin(k * 2.3 + i) * 2.5)
        c.close_path(); c.fill()
        c.set_operator(cairo.OPERATOR_OVER)
    c.set_source_rgb(0.13, 0.12, 0.11)
    for i, l in enumerate(LINES):
        c.move_to(80, TY - PY + i * LH + 0 * 0 + (PY - PY))
        c.move_to(80, (TY - PY) + i * LH)
        c.show_text(l)
    # Quelle
    c.select_font_face(SERIF, cairo.FONT_SLANT_ITALIC, cairo.FONT_WEIGHT_NORMAL); c.set_font_size(30)
    c.set_source_rgba(0.35, 0.33, 0.3, 0.85)
    yq = (TY - PY) + len(LINES) * LH + 60
    c.move_to(PW - 80 - text_w(c, "– " + SOURCE.split(" · ")[0]), yq); c.show_text("– " + SOURCE.split(" · ")[0])
    c.set_font_size(24); c.set_source_rgba(0.35, 0.33, 0.3, 0.6)
    c.move_to(PW - 80 - text_w(c, SOURCE.split(" · ")[1]), yq + 40); c.show_text(SOURCE.split(" · ")[1])
    c.set_font_size(26); c.set_source_rgba(0.35, 0.33, 0.3, 0.6); c.move_to(PW / 2 - 10, PH - 50); c.show_text("17")
    return s


# Marker-Zeilen-Position in Seitenkoordinaten (für Zoom)
mark_cy = (TY - PY) + (MARK[0] + MARK[-1]) / 2 * LH - FS * 0.3

bg = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
c = cairo.Context(bg)
g = cairo.RadialGradient(W / 2, H * 0.55, 100, W / 2, H * 0.55, 1300)
g.add_color_stop_rgb(0, 0.11, 0.1, 0.09); g.add_color_stop_rgb(1, 0.02, 0.02, 0.02)
c.set_source(g); c.paint()


def ease(x):
    x = min(1, max(0, x)); return x * x * (3 - 2 * x)


def label(ctx, s, x, y, size, rgb=(1, 1, 1), weight=cairo.FONT_WEIGHT_BOLD, alpha=1, font=SANS):
    ctx.select_font_face(font, cairo.FONT_SLANT_NORMAL, weight); ctx.set_font_size(size)
    xb, yb, tw, th, xa, ya = ctx.text_extents(s)
    ctx.move_to(x - tw / 2 - xb, y); ctx.text_path(s)
    ctx.set_source_rgba(0, 0, 0, 0.5 * alpha); ctx.set_line_width(size * 0.1); ctx.stroke_preserve()
    ctx.set_source_rgba(*rgb, alpha); ctx.fill()


surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
ctx = cairo.Context(surf)
ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}",
                       "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                       "-pix_fmt", "yuv420p", "/tmp/sat/bc_v.mp4"], stdin=subprocess.PIPE)
cache = {}
for f in range(N):
    t = f / FPS
    mp = ease((t - T_READ) / T_MARK) if t > T_READ else 0.0
    mp = round(mp, 3)
    page = cache.get(mp) or cache.setdefault(mp, draw_page(mp))
    ctx.set_source_surface(bg); ctx.paint()
    z = ease((t - T_READ - T_MARK) / T_ZOOM)
    scale = 1 + 0.1 * z + 0.015 * t / TOTAL
    ang = math.radians(-1.2) * (1 - z)
    # Zoompunkt: von Seitenmitte zur markierten Stelle
    fy = PH / 2 + (mark_cy - PH / 2) * z
    cx, cy = W / 2, PY + PH / 2 + (H * 0.47 - (PY + PH / 2)) * z
    ctx.save()
    ctx.translate(cx, cy); ctx.rotate(ang); ctx.scale(scale, scale); ctx.translate(-PW / 2, -fy)
    ctx.set_source_rgba(0, 0, 0, 0.55); ctx.rectangle(14, 22, PW, PH); ctx.fill()   # Schatten
    ctx.set_source_surface(page); ctx.paint()
    ctx.restore()
    # Hook oben (ab Frame 1), blendet beim Zoom aus
    a = 1 - z
    if a > 0.01:
        label(ctx, HOOK[0], W / 2, 250, 76, alpha=a)
        label(ctx, HOOK[1], W / 2, 345, 76, (1.0, 0.66, 0.28), alpha=a)
    # Ende: CTA + Marke
    e = ease((t - T_READ - T_MARK - T_ZOOM + 0.2) / 0.6)
    if e > 0:
        y = 1700 + 20 * (1 - e)
        ctx.set_source_rgba(0.06, 0.05, 0.05, 0.88 * e)
        ctx.rectangle(60, y - 62, W - 120, 92); ctx.fill()
        label(ctx, CTA, W / 2, y, 44, alpha=e, weight=cairo.FONT_WEIGHT_NORMAL)
    label(ctx, "ALPHA BUCHCLUB", W / 2, 1830, 30, (0.75, 0.72, 0.68), alpha=0.8, font=SERIF)
    ff.stdin.write(bytes(surf.get_data()))
ff.stdin.close(); ff.wait()

# ---------- Ton: ruhige Akkorde + Marker-Geräusch + Seitenrascheln ----------
SR = 44100
n = int(SR * (TOTAL + 0.5)); tt = np.arange(n) / SR
audio = np.zeros(n, np.float32)
chords = [(57, 60, 64), (53, 57, 60), (48, 52, 55, 59), (55, 59, 62)]   # Am F Cmaj7 G
cl = 3.0
for k in range(int(TOTAL / cl) + 1):
    t0 = k * cl
    seg = (tt >= t0) & (tt < t0 + cl + 1.5)
    ts = tt[seg] - t0
    env = np.minimum(1, ts / 0.8) * np.exp(-np.maximum(0, ts - cl) / 0.6)
    for note in chords[k % 4]:
        fr = 440 * 2 ** ((note - 69) / 12)
        audio[seg] += (np.sin(2 * np.pi * fr * ts) * 0.6 + np.sin(2 * np.pi * fr * 2 * ts) * 0.12) * env * 0.05
# Klaviertöne obendrauf (sanft)
mel = [69, 72, 76, 74, 72, 69, 67, 69]
for k, m in enumerate(mel):
    t0 = 0.4 + k * 1.5
    if t0 > TOTAL - 1: break
    i0 = int(t0 * SR); L = int(SR * 2.5); ts = np.arange(L) / SR
    fr = 440 * 2 ** ((m - 69) / 12)
    sig = (np.sin(2 * np.pi * fr * ts) + 0.3 * np.sin(4 * np.pi * fr * ts)) * np.exp(-ts / 0.7) * 0.07
    audio[i0:i0 + L] += sig[: len(audio) - i0]
# Marker: gefiltertes Rauschen mit Strich-Modulation
i0, i1 = int(T_READ * SR), int((T_READ + T_MARK) * SR)
nz = rng.normal(0, 1, i1 - i0).astype(np.float32)
nz = np.convolve(nz, np.ones(6) / 6, "same") - np.convolve(nz, np.ones(60) / 60, "same")
ts = np.arange(i1 - i0) / SR
mod = 0.6 + 0.4 * np.abs(np.sin(2 * np.pi * 7 * ts))
gap = np.where(np.abs(ts - T_MARK * 0.52) < 0.12, 0.1, 1.0)      # kurze Pause beim Zeilenwechsel
audio[i0:i1] += nz * mod * gap * np.minimum(1, ts / 0.05) * np.minimum(1, (ts[-1] - ts) / 0.08) * 0.35
# Seitenrascheln beim Zoom
i0 = int((T_READ + T_MARK) * SR); L = int(0.5 * SR)
nz = rng.normal(0, 1, L).astype(np.float32); nz = nz - np.convolve(nz, np.ones(30) / 30, "same")
audio[i0:i0 + L] += nz * np.sin(np.linspace(0, np.pi, L)) * 0.08
d = int(0.11 * SR); audio[d:] += audio[:-d] * 0.2
audio = audio / np.abs(audio).max() * 0.85
with wave.open("/tmp/sat/bc_a.wav", "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes((audio * 32767).astype(np.int16).tobytes())
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", "/tmp/sat/bc_v.mp4", "-i", "/tmp/sat/bc_a.wav",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", OUT], check=True)
print("fertig", OUT, f"{TOTAL:.1f}s")

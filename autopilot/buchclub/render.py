"""Rendering der Buchclub-Reels (cairo + ffmpeg). Alles lokal erzeugt: Bild, Musik, Geräusche."""
import math, os, random, subprocess, tempfile, urllib.request, wave
from pathlib import Path

import numpy as np

W, H, FPS = 1080, 1920, 30
SERIF, SANS = "Lora", "Inter"
ORANGE = (1.0, 0.66, 0.28)
SR = 44100
FONT_FILES = {  # Fontsource (OFL), Latin inkl. Umlaute und „“
    "lora-latin-400-normal": "lora", "lora-latin-700-normal": "lora", "lora-latin-400-italic": "lora",
    "inter-latin-400-normal": "inter", "inter-latin-700-normal": "inter",
}
FONT_URL = "https://raw.githubusercontent.com/fontsource/font-files/main/fonts/google/{fam}/files/{name}.woff"


def setup_fonts():
    """Lora + Inter für cairo/fontconfig bereitstellen (einmalig, danach im Cache)."""
    import io
    d = Path.home() / ".fonts"
    d.mkdir(exist_ok=True)
    new = False
    for name, fam in FONT_FILES.items():
        out = d / (name + ".ttf")
        if out.exists():
            continue
        from fontTools.ttLib import TTFont
        data = urllib.request.urlopen(FONT_URL.format(fam=fam, name=name), timeout=30).read()
        f = TTFont(io.BytesIO(data)); f.flavor = None; f.save(str(out)); new = True
    if new:
        subprocess.run(["fc-cache", "-f"], capture_output=True)


def ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


# ------------------------------------------------------------------ Hilfen

def ease(x):
    x = min(1, max(0, x)); return x * x * (3 - 2 * x)


def back(x):
    x = min(1, max(0, x)); c = 1.7; return 1 + (c + 1) * (x - 1) ** 3 + c * (x - 1) ** 2


def _cairo():
    import cairocffi as cairo
    return cairo


def label(ctx, s, x, y, size, rgb=(1, 1, 1), bold=True, alpha=1.0, font=SANS, italic=False):
    cairo = _cairo()
    ctx.select_font_face(font, cairo.FONT_SLANT_ITALIC if italic else cairo.FONT_SLANT_NORMAL,
                         cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(size)
    xb, yb, tw, th, xa, ya = ctx.text_extents(s)
    if tw > W - 80:                                   # zu breit -> verkleinern
        size *= (W - 80) / tw; ctx.set_font_size(size); xb, yb, tw, th, xa, ya = ctx.text_extents(s)
    ctx.move_to(x - tw / 2 - xb, y); ctx.text_path(s)
    ctx.set_source_rgba(0, 0, 0, 0.5 * alpha); ctx.set_line_width(size * 0.1); ctx.stroke_preserve()
    ctx.set_source_rgba(*rgb, alpha); ctx.fill()


def hook(ctx, lines, alpha=1.0):
    label(ctx, lines[0], W / 2, 225, 76, alpha=alpha)
    if len(lines) > 1:
        label(ctx, lines[1], W / 2, 320, 76, ORANGE, alpha=alpha)


def brand(ctx):
    label(ctx, "ALPHA BUCHCLUB", W / 2, 1845, 30, (0.75, 0.72, 0.68), bold=False, alpha=0.8, font=SERIF)


def make_bg():
    cairo = _cairo()
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H); c = cairo.Context(s)
    g = cairo.RadialGradient(W / 2, H * 0.55, 100, W / 2, H * 0.55, 1300)
    g.add_color_stop_rgb(0, 0.11, 0.1, 0.09); g.add_color_stop_rgb(1, 0.02, 0.02, 0.02)
    c.set_source(g); c.paint(); return s


def surface_from_bgr(bgr):
    cairo = _cairo()
    h, w = bgr.shape[:2]
    a = np.dstack([bgr, np.full((h, w), 255, np.uint8)])
    return cairo.ImageSurface.create_for_data(memoryview(bytearray(a.tobytes())), cairo.FORMAT_ARGB32, w, h, w * 4)


def paper(pw, ph, seed=1):
    import cv2
    r = np.random.default_rng(seed)
    nz = cv2.resize(cv2.GaussianBlur(r.normal(0, 1, (ph // 4, pw // 4)).astype(np.float32), (0, 0), 1.2), (pw, ph))
    fine = r.normal(0, 1, (ph, pw)).astype(np.float32)
    yy, xx = np.mgrid[0:ph, 0:pw]
    vign = 1 - 0.06 * (((xx - pw / 2) / (pw / 2)) ** 2 + ((yy - ph / 2) / (ph / 2)) ** 2)
    p = np.empty((ph, pw, 3), np.uint8)
    for k, b in enumerate((236, 243, 246)):
        p[..., k] = np.clip((b + nz * 5 + fine * 2.5) * vign, 0, 255)
    return surface_from_bgr(p)


def marker(c, x, y_top, y_bot, w, seed=0, alpha=0.74):
    cairo = _cairo()
    if w <= 0:
        return
    c.set_operator(cairo.OPERATOR_MULTIPLY); c.set_source_rgba(1.0, 0.62, 0.22, alpha)
    steps = max(2, int(w / 25))
    c.move_to(x - 10, y_top)
    for k in range(steps + 1):
        c.line_to(x - 10 + (w + 20) * k / steps, y_top + math.sin(k * 1.7 + seed) * 2.5)
    for k in range(steps, -1, -1):
        c.line_to(x - 10 + (w + 20) * k / steps, y_bot + math.sin(k * 2.3 + seed) * 2.5)
    c.close_path(); c.fill(); c.set_operator(cairo.OPERATOR_OVER)


class Video:
    """Rohbilder -> ffmpeg; am Ende Ton dazumischen."""
    def __init__(self, out):
        self.out = Path(out); self.tmp = self.out.with_suffix(".v.mp4")
        cairo = _cairo()
        self.surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H); self.ctx = cairo.Context(self.surf)
        self.p = subprocess.Popen([ffmpeg(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra",
                                   "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
                                   "-crf", "19", "-pix_fmt", "yuv420p", str(self.tmp)], stdin=subprocess.PIPE)
        self.cover_png = None

    def frame(self, cover=False):
        if cover:
            self.cover_png = self.out.with_suffix(".cover.png"); self.surf.write_to_png(str(self.cover_png))
        self.p.stdin.write(bytes(self.surf.get_data()))

    def finish(self, audio):
        self.p.stdin.close(); self.p.wait()
        d = int(0.11 * SR); audio[d:] += audio[:-d] * 0.18
        audio = audio / max(1e-6, np.abs(audio).max()) * 0.85
        wav = self.out.with_suffix(".wav")
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes((audio * 32767).astype(np.int16).tobytes())
        subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(self.tmp), "-i", str(wav), "-c:v", "copy",
                        "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(self.out)], check=True)
        self.tmp.unlink(missing_ok=True); wav.unlink(missing_ok=True)


# ------------------------------------------------------------------ Ton

CHORDS = [[(57, 60, 64), (53, 57, 60), (48, 52, 55, 59), (55, 59, 62)],
          [(50, 53, 57), (46, 50, 53), (53, 57, 60), (48, 52, 55)],
          [(52, 55, 59), (48, 52, 55), (55, 59, 62), (50, 54, 57)]]
MELS = [[69, 72, 76, 74, 72, 69, 67, 69, 72, 74], [62, 65, 69, 67, 65, 62, 60, 62, 65, 67],
        [64, 67, 71, 69, 67, 64, 62, 64, 67, 69]]


def music(total, variant=0, melody=True):
    n = int(SR * (total + 0.5)); tt = np.arange(n) / SR; a = np.zeros(n, np.float32)
    chords, mel = CHORDS[variant % 3], MELS[variant % 3]
    cl = 3.0
    for k in range(int(total / cl) + 1):
        t0 = k * cl; seg = (tt >= t0) & (tt < t0 + cl + 1.5); ts = tt[seg] - t0
        env = np.minimum(1, ts / 0.8) * np.exp(-np.maximum(0, ts - cl) / 0.6)
        for note in chords[k % len(chords)]:
            fr = 440 * 2 ** ((note - 69) / 12)
            a[seg] += (np.sin(2 * np.pi * fr * ts) * 0.6 + np.sin(4 * np.pi * fr * ts) * 0.12) * env * 0.045
    if melody:
        for k, m in enumerate(mel):
            t0 = 0.4 + k * 1.5
            if t0 > total - 1: break
            i0 = int(t0 * SR); L = int(SR * 2.5); ts = np.arange(L) / SR; fr = 440 * 2 ** ((m - 69) / 12)
            sig = (np.sin(2 * np.pi * fr * ts) + 0.3 * np.sin(4 * np.pi * fr * ts)) * np.exp(-ts / 0.7) * 0.06
            a[i0:i0 + L] += sig[: len(a) - i0]
    return a


def add(a, t, sig):
    i = int(t * SR); j = min(len(a), i + len(sig))
    if 0 <= i < len(a): a[i:j] += sig[: j - i]


def sfx_marker(rng, dur):
    L = int(dur * SR); ts = np.arange(L) / SR; z = rng.normal(0, 1, L).astype(np.float32)
    z = np.convolve(z, np.ones(6) / 6, "same") - np.convolve(z, np.ones(60) / 60, "same")
    return z * (0.6 + 0.4 * np.abs(np.sin(2 * np.pi * 7 * ts))) * np.minimum(1, ts / 0.05) * np.minimum(1, (ts[-1] - ts) / 0.08) * 0.33


def sfx_woosh(rng, amp=0.12):
    L = int(0.6 * SR); nz = rng.normal(0, 1, L).astype(np.float32); nz -= np.convolve(nz, np.ones(40) / 40, "same")
    return nz * np.sin(np.linspace(0, np.pi, L)) ** 2 * amp


def sfx_tick(freq=1320, amp=0.05):
    L = int(0.12 * SR); ts = np.arange(L) / SR
    return (np.sin(2 * np.pi * freq * ts) * np.exp(-ts / 0.03) * amp).astype(np.float32)


def sfx_chord(base=523.25):
    out = np.zeros(int(3.4 * SR), np.float32)
    for k, st in enumerate((0, 4, 7, 12, 16)):
        L = int(3 * SR); ts = np.arange(L) / SR; i = int(k * 0.07 * SR)
        out[i:i + L] += (np.sin(2 * np.pi * base * 2 ** (st / 12) * ts) * np.exp(-ts / 1.0) * 0.08).astype(np.float32)
    return out


# ------------------------------------------------------------------ Format: stoiker (Markier-Moment)

def render_stoiker(item, out, variant=0):
    cairo = _cairo()
    rng = np.random.default_rng(abs(hash(item["key"])) % 2 ** 31)
    T_READ = 2.6 + 0.25 * len(item["lines"]); T_MARK = 2.6; T_ZOOM = 2.2; T_END = 4.0
    TOTAL = T_READ + T_MARK + T_ZOOM + T_END
    N = int(TOTAL * FPS)
    PX, PY, PW, PH = 90, 560, 900, 1020
    FS, LH = 47, 84
    lines, mark = item["lines"], item["mark"]
    TY = 200 + (5 - len(lines)) * LH * 0.5
    pap = paper(PW, PH, seed=len(item["key"]))

    def page(mp):
        s = cairo.ImageSurface(cairo.FORMAT_ARGB32, PW, PH); c = cairo.Context(s)
        c.set_source_surface(pap); c.paint()
        c.select_font_face(SERIF, cairo.FONT_SLANT_ITALIC, cairo.FONT_WEIGHT_NORMAL); c.set_font_size(28)
        c.set_source_rgba(0.35, 0.33, 0.3, 0.8); c.move_to(80, 95); c.show_text(item["book"])
        c.set_source_rgba(0.35, 0.33, 0.3, 0.35); c.set_line_width(1.5); c.move_to(80, 120); c.line_to(PW - 80, 120); c.stroke()
        c.select_font_face(SERIF, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL); c.set_font_size(FS)
        widths = [c.text_extents(l)[4] for l in lines]
        total = sum(widths[i] for i in mark); done = mp * total
        for i in mark:
            w = min(widths[i], max(0.0, done)); done -= widths[i]
            y = TY + i * LH
            marker(c, 80, y - FS * 0.78, y + FS * 0.25, w, seed=i)
        c.set_source_rgb(0.13, 0.12, 0.11)
        for i, l in enumerate(lines):
            c.move_to(80, TY + i * LH); c.show_text(l)
        yq = TY + len(lines) * LH + 60
        c.select_font_face(SERIF, cairo.FONT_SLANT_ITALIC, cairo.FONT_WEIGHT_NORMAL)
        c.set_font_size(30); c.set_source_rgba(0.35, 0.33, 0.3, 0.85)
        s1 = "– " + item["source"]; c.move_to(PW - 80 - c.text_extents(s1)[4], yq); c.show_text(s1)
        c.set_font_size(24); c.set_source_rgba(0.35, 0.33, 0.3, 0.6)
        s2 = "eigene Übersetzung aus dem Original"; c.move_to(PW - 80 - c.text_extents(s2)[4], yq + 40); c.show_text(s2)
        return s

    mark_cy = TY + (mark[0] + mark[-1]) / 2 * LH - FS * 0.3
    bg = make_bg(); v = Video(out); ctx = v.ctx; cache = {}
    for f in range(N):
        t = f / FPS
        mp = round(ease((t - T_READ) / T_MARK), 3) if t > T_READ else 0.0
        pg = cache.get(mp) or cache.setdefault(mp, page(mp))
        ctx.set_source_surface(bg); ctx.paint()
        z = ease((t - T_READ - T_MARK) / T_ZOOM)
        scale = 1 + 0.1 * z + 0.015 * t / TOTAL; ang = math.radians(-1.2) * (1 - z)
        fy = PH / 2 + (mark_cy - PH / 2) * z
        cx, cy = W / 2, PY + PH / 2 + (H * 0.47 - (PY + PH / 2)) * z
        ctx.save(); ctx.translate(cx, cy); ctx.rotate(ang); ctx.scale(scale, scale); ctx.translate(-PW / 2, -fy)
        ctx.set_source_rgba(0, 0, 0, 0.55); ctx.rectangle(14, 22, PW, PH); ctx.fill()
        ctx.set_source_surface(pg); ctx.paint(); ctx.restore()
        if 1 - z > 0.01:
            hook(ctx, item["hook"], alpha=1 - z)
        e = ease((t - T_READ - T_MARK - T_ZOOM + 0.2) / 0.6)
        if e > 0:
            y = 1700 + 20 * (1 - e)
            ctx.set_source_rgba(0.06, 0.05, 0.05, 0.88 * e); ctx.rectangle(60, y - 62, W - 120, 92); ctx.fill()
            label(ctx, item["cta"], W / 2, y, 44, bold=False, alpha=e)
        brand(ctx)
        v.frame(cover=(f == int(0.5 * FPS)))
    a = music(TOTAL, variant)
    add(a, T_READ, sfx_marker(rng, T_MARK))
    add(a, T_READ + T_MARK, sfx_woosh(rng, 0.08))
    v.finish(a)
    return v.cover_png, TOTAL


# ------------------------------------------------------------------ Format: lies_das

def render_lies_das(item, out, variant=0):
    cairo = _cairo()
    rng = np.random.default_rng(abs(hash(item["key"])) % 2 ** 31)
    lines, MARK_LINE = item["lines"], item["mark"]
    T_LINES, T_MARK, T_END, TOTAL = 2.4, 2.4 + 0.75 * len(lines) + 0.8, 8.6, 12.8
    N = int(TOTAL * FPS)
    BW, BH, CW, CH = 340, 480, 920, 560
    card = paper(CW, CH, 2)
    col = tuple(item.get("color", (0.12, 0.33, 0.35)))
    light = sum(col) / 3 > 0.55
    ink = (0.15, 0.13, 0.1) if light else (0.97, 0.82, 0.45)
    FS, LH = 50, 92
    bg = make_bg(); v = Video(out); ctx = v.ctx
    for f in range(N):
        t = f / FPS
        ctx.set_source_surface(bg); ctx.paint()
        hook(ctx, item["hook"])
        e = back((t - 0.15) / 0.9)
        by = 455 + (1 - e) * 700 + math.sin(t * 1.3) * 6; bx = W / 2 - BW / 2
        ctx.save(); ctx.translate(bx + BW / 2, by + BH / 2); ctx.rotate(math.radians(-4 + 2 * math.sin(t * 0.8)))
        ctx.translate(-BW / 2, -BH / 2)
        ctx.set_source_rgba(0, 0, 0, 0.5); ctx.rectangle(16, 20, BW, BH); ctx.fill()
        ctx.set_source_rgb(0.93, 0.92, 0.88); ctx.rectangle(BW - 6, 8, 16, BH - 16); ctx.fill()
        g = cairo.LinearGradient(0, 0, BW, 0)
        g.add_color_stop_rgb(0, *(c_ * 0.6 for c_ in col)); g.add_color_stop_rgb(0.08, *col); g.add_color_stop_rgb(1, *(c_ * 0.8 for c_ in col))
        ctx.set_source(g); ctx.rectangle(0, 0, BW, BH); ctx.fill()
        ctx.set_source_rgba(0, 0, 0, 0.25); ctx.rectangle(22, 0, 4, BH); ctx.fill()
        ctx.set_source_rgba(*ink, 0.85); ctx.set_line_width(2); ctx.rectangle(40, 40, BW - 70, BH - 80); ctx.stroke()
        tl = item["title"]
        for i, s_ in enumerate(tl):
            ctx.select_font_face(SERIF, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            sz = 52
            ctx.set_font_size(sz)
            while ctx.text_extents(s_)[4] > BW - 100: sz -= 2; ctx.set_font_size(sz)
            tw = ctx.text_extents(s_)[4]; ctx.move_to(BW / 2 + 5 - tw / 2, 190 + i * 62 - (len(tl) - 2) * 30)
            ctx.set_source_rgb(*ink); ctx.show_text(s_)
        ctx.select_font_face(SERIF, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD); ctx.set_font_size(22)
        au = item["author"].upper(); tw = ctx.text_extents(au)[4]
        ctx.move_to(BW / 2 + 5 - tw / 2, 400); ctx.show_text(au)
        ctx.restore()
        ce = ease((t - T_LINES + 0.4) / 0.6)
        if ce > 0:
            cx0, cy0 = (W - CW) / 2, 1000 + (1 - ce) * 60
            ctx.set_source_rgba(0, 0, 0, 0.5 * ce); ctx.rectangle(cx0 + 12, cy0 + 16, CW, CH); ctx.fill()
            ctx.save(); ctx.rectangle(cx0, cy0, CW, CH); ctx.clip(); ctx.set_source_surface(card, cx0, cy0); ctx.paint_with_alpha(ce); ctx.restore()
            mp = ease((t - T_MARK) / 1.3)
            if mp > 0:
                ctx.select_font_face(SERIF, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD); ctx.set_font_size(FS)
                tw = ctx.text_extents(lines[MARK_LINE])[4]; y = cy0 + 120 + MARK_LINE * LH
                marker(ctx, cx0 + 70, y - FS * 0.78, y + FS * 0.25, tw * mp, 3)
            for i, l in enumerate(lines):
                a = ease((t - T_LINES - i * 0.75) / 0.5)
                if a <= 0: continue
                ctx.select_font_face(SERIF, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD if i == MARK_LINE else cairo.FONT_WEIGHT_NORMAL)
                sz = FS; ctx.set_font_size(sz)
                while ctx.text_extents(l)[4] > CW - 130: sz -= 2; ctx.set_font_size(sz)
                ctx.move_to(cx0 + 70, cy0 + 120 + i * LH + (1 - a) * 14); ctx.set_source_rgba(0.13, 0.12, 0.11, a); ctx.show_text(l)
            a = ease((t - T_LINES - 3.2) / 0.6)
            if a > 0:
                ctx.select_font_face(SERIF, cairo.FONT_SLANT_ITALIC, cairo.FONT_WEIGHT_NORMAL)
                ctx.set_font_size(30); ctx.set_source_rgba(0.35, 0.33, 0.3, 0.9 * a)
                ctx.move_to(cx0 + 70, cy0 + CH - 90); ctx.show_text("– " + item["src1"])
                sz = 26; ctx.set_font_size(sz)
                while ctx.text_extents(item["src2"])[4] > CW - 130: sz -= 1; ctx.set_font_size(sz)
                ctx.move_to(cx0 + 70, cy0 + CH - 50); ctx.show_text(item["src2"])
        ea = ease((t - T_END) / 0.6)
        if ea > 0:
            label(ctx, item["cta"], W / 2, 1700 + 20 * (1 - ea), 48, bold=False, alpha=ea)
        brand(ctx)
        v.frame(cover=(f == int(1.4 * FPS)))
    a = music(TOTAL, variant)
    add(a, 0.15, sfx_woosh(rng))
    for i in range(len(lines)):
        add(a, T_LINES + i * 0.75, sfx_tick())
    add(a, T_MARK, sfx_marker(rng, 1.3))
    v.finish(a)
    return v.cover_png, TOTAL


# ------------------------------------------------------------------ Format: regal (Bücher-Physik)

def render_regal(item, out, variant=0):
    cairo = _cairo()
    rng = np.random.default_rng(abs(hash(item["key"])) % 2 ** 31); rnd = random.Random(item["key"])
    pages_day, BOOK_PAGES = item["pages"], 250
    DAY_S, T0 = 18.0 / 365, 0.8
    END = T0 + 18.0; TOTAL = END + 4.5; N = int(TOTAL * FPS)
    n_books = int(pages_day * 365 / BOOK_PAGES)
    drops = [T0 + (k + 1) * BOOK_PAGES / pages_day * DAY_S for k in range(n_books)]
    MONTHS = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"]
    COLS = [(0.55, 0.16, 0.14), (0.12, 0.27, 0.36), (0.78, 0.6, 0.3), (0.16, 0.33, 0.24), (0.2, 0.2, 0.22),
            (0.62, 0.35, 0.18), (0.36, 0.2, 0.36), (0.85, 0.82, 0.74), (0.1, 0.18, 0.28), (0.5, 0.12, 0.1),
            (0.25, 0.42, 0.45), (0.7, 0.5, 0.2), (0.3, 0.3, 0.32), (0.18, 0.3, 0.2)]
    SX, SW = 110, 860
    per_row = 14
    rows = max(1, math.ceil(n_books / per_row))
    hmin, hmax = (300, 390) if rows == 1 else (230, 290)
    SHELVES = [1330] if rows == 1 else [1000 + r * 360 for r in range(rows)]
    books, x, row, k_in = [], SX + 14, 0, 0
    for k in range(n_books):
        w = rnd.randint(50, 62) if rows == 1 else rnd.randint(42, 54)
        h = rnd.randint(hmin, hmax)
        if x + w > SX + SW - 14 or (rows > 1 and k_in >= math.ceil(n_books / rows)):
            row += 1; x = SX + 14; k_in = 0
        books.append({"x": x, "w": w, "h": h, "row": min(row, rows - 1), "c": COLS[(k * 5 + variant) % len(COLS)],
                      "t": drops[k], "band": rnd.random() < 0.6, "tilt": rnd.uniform(-0.04, 0.04)})
        x += w + rnd.randint(2, 5); k_in += 1
    bg = make_bg()
    shelf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H); c = cairo.Context(shelf)
    for sy in SHELVES:
        g = cairo.LinearGradient(0, sy, 0, sy + 34)
        g.add_color_stop_rgb(0, 0.45, 0.3, 0.18); g.add_color_stop_rgb(1, 0.25, 0.16, 0.09)
        c.set_source(g); c.rectangle(SX - 20, sy, SW + 40, 34); c.fill()
        c.set_source_rgba(0, 0, 0, 0.45); c.rectangle(SX - 20, sy + 34, SW + 40, 16); c.fill()
    v = Video(out); ctx = v.ctx
    end_y = SHELVES[-1] + 230
    for f in range(N):
        t = f / FPS
        ctx.set_source_surface(bg); ctx.paint()
        hook(ctx, item["hook"])
        day = min(365, max(0, int((t - T0) / DAY_S) + 1)) if t >= T0 else 0
        pages = day * pages_day
        mon = MONTHS[min(11, int((day - 1) / 365 * 12))] if day else "Jan"
        label(ctx, f"Tag {day}  ·  {mon}", W / 2, 470, 50, (0.82, 0.8, 0.78), bold=False)
        label(ctx, f"{pages:,} Seiten".replace(",", "."), W / 2, 560, 64)
        if t < END:
            prog = (pages % BOOK_PAGES) / BOOK_PAGES
            ctx.set_source_rgba(1, 1, 1, 0.12); ctx.rectangle(W / 2 - 220, 610, 440, 14); ctx.fill()
            ctx.set_source_rgb(*ORANGE); ctx.rectangle(W / 2 - 220, 610, 440 * prog, 14); ctx.fill()
        ctx.set_source_surface(shelf); ctx.paint()
        for b in books:
            dt_ = t - b["t"]
            if dt_ < 0: continue
            sy = SHELVES[b["row"]]; fall = min(1, dt_ / 0.35)
            y = (sy - 700) + ((sy - b["h"]) - (sy - 700)) * fall ** 2
            y -= abs(math.exp(-dt_ * 9) * math.sin(dt_ * 30) * 10) if dt_ > 0.35 else 0
            ctx.save(); ctx.translate(b["x"] + b["w"] / 2, y + b["h"]); ctx.rotate(b["tilt"] * (1 if dt_ > 0.35 else 3))
            ctx.translate(-b["w"] / 2, -b["h"])
            r, g_, bl = b["c"]
            grad = cairo.LinearGradient(0, 0, b["w"], 0)
            grad.add_color_stop_rgb(0, r * 0.7, g_ * 0.7, bl * 0.7); grad.add_color_stop_rgb(0.35, r, g_, bl)
            grad.add_color_stop_rgb(1, r * 0.75, g_ * 0.75, bl * 0.75)
            ctx.set_source(grad); ctx.rectangle(0, 0, b["w"], b["h"]); ctx.fill()
            ctx.set_source_rgba(0.95, 0.8, 0.45, 0.85)
            ctx.rectangle(6, 22, b["w"] - 12, 3); ctx.fill(); ctx.rectangle(6, b["h"] - 28, b["w"] - 12, 3); ctx.fill()
            if b["band"]:
                ctx.set_source_rgba(0, 0, 0, 0.2); ctx.rectangle(0, b["h"] * 0.42, b["w"], b["h"] * 0.12); ctx.fill()
            ctx.restore()
        if t >= END:
            a = ease((t - END) / 0.5); s = 1 + 0.2 * max(0, 1 - (t - END) / 0.4)
            label(ctx, f"= {n_books} Bücher", W / 2, end_y, 96 * s, ORANGE, alpha=a)
            a2 = ease((t - END - 1.0) / 0.5)
            if a2 > 0:
                label(ctx, item["end"], W / 2, end_y + 110, 46, bold=False, alpha=a2)
        brand(ctx)
        v.frame(cover=(f == int(9 * FPS)))
    a = music(TOTAL, variant, melody=False)
    for d in range(0, 365, 3):
        L = int(0.04 * SR); ts = np.arange(L) / SR
        add(a, T0 + d * DAY_S, (rng.normal(0, 1, L) * np.exp(-ts / 0.006) * 0.025).astype(np.float32))
    for k, b in enumerate(books):
        L = int(0.4 * SR); ts = np.arange(L) / SR
        thump = np.sin(2 * np.pi * (95 + 20 * math.sin(k)) * ts) * np.exp(-ts / 0.07) * 0.5
        knock = np.sin(2 * np.pi * 720 * ts) * np.exp(-ts / 0.025) * 0.18 + rng.normal(0, 1, L) * np.exp(-ts / 0.01) * 0.15
        add(a, b["t"] + 0.35, (thump + knock).astype(np.float32) * 0.6)
    add(a, END, sfx_chord())
    v.finish(a)
    return v.cover_png, TOTAL


# ------------------------------------------------------------------ Format: foto (eigene Buchfotos)

def render_foto(book, book_dir, out, variant=0):
    """book_dir enthält cover.jpg (entzerrt) und page.jpg (Ausschnitt, außerhalb des Zitats bereits unscharf).
    book: hook, title, author, page, marks [[x0,x1,y_top,y_bot] in page.jpg-Pixeln], thought_h, thought, cta."""
    import cv2
    cairo = _cairo()
    rng = np.random.default_rng(abs(hash(book["key"])) % 2 ** 31)
    T_PAGE, T_MARK1 = 3.2, 4.1
    marks = book["marks"]
    durs = [max(0.7, (m[1] - m[0]) / 700) for m in marks]
    starts, t_ = [], T_MARK1
    for d in durs:
        starts.append(t_); t_ += d + 0.5
    MARK_END = starts[-1] + durs[-1]
    T_THOUGHT = MARK_END + 1.2; T_CTA = T_THOUGHT + 3.6; TOTAL = T_CTA + 3.4
    N = int(TOTAL * FPS)
    cov = cv2.imread(str(Path(book_dir) / "cover.jpg")); CW, CHh = 640, int(640 * cov.shape[0] / cov.shape[1])
    cov = cv2.resize(cov, (CW, CHh), interpolation=cv2.INTER_AREA); cover_s = surface_from_bgr(cov)
    pg = cv2.imread(str(Path(book_dir) / "page.jpg")); PH_, PW_ = pg.shape[:2]; page_s = surface_from_bgr(pg)
    PS = 1000 / PW_
    src = f"– {book['author']}, „{book['title']}“" + (f", S. {book['page']}" if book.get("page") else "")
    bg = make_bg(); v = Video(out); ctx = v.ctx
    fx_s = None
    for f in range(N):
        t = f / FPS
        ctx.set_source_surface(bg); ctx.paint()
        hook(ctx, book["hook"])
        ca = 1 - ease((t - T_PAGE) / 0.5)
        if ca > 0:
            e = back((t - 0.1) / 0.8); sc = min(1.0, 960 / CHh) * (0.98 + 0.03 * t / T_PAGE)
            ctx.save(); ctx.translate(W / 2, 1010 + (1 - e) * 600); ctx.rotate(math.radians(-3)); ctx.scale(sc, sc)
            ctx.translate(-CW / 2, -CHh / 2)
            ctx.set_source_rgba(0, 0, 0, 0.5 * ca); ctx.rectangle(16, 22, CW, CHh); ctx.fill()
            ctx.set_source_surface(cover_s); ctx.paint_with_alpha(ca); ctx.restore()
            label(ctx, f"{book['title']} – {book['author']}", W / 2, 1600, 34, (0.8, 0.78, 0.75), bold=False, alpha=ca, font=SERIF)
        pa = ease((t - T_PAGE) / 0.5)
        if pa > 0:
            # Markerspitze bestimmen (Kamera folgt)
            hx, hy = marks[0][0], (marks[0][2] + marks[0][3]) / 2
            for k, m in enumerate(marks):
                if t >= starts[k]:
                    p = ease((t - starts[k]) / durs[k]); hx = m[0] + (m[1] - m[0]) * p; hy = (m[2] + m[3]) / 2
            fx_s = hx if fx_s is None else fx_s + (hx - fx_s) * 0.18
            zin = ease((t - T_MARK1 + 0.5) / 0.6) * (1 - ease((t - MARK_END - 0.2) / 0.6))
            z = 1 + 0.9 * zin
            fx = PW_ / 2 + (fx_s - PW_ / 2) * zin; fy = PH_ / 2 + (hy - PH_ / 2) * zin
            if PW_ * PS * z <= W:
                fx = PW_ / 2
            else:
                mrg = (W / 2) / (PS * z); fx = min(max(fx, mrg), PW_ - mrg)
            cy_scr = 880 if t < T_THOUGHT else 880 - 310 * ease((t - T_THOUGHT) / 0.6)
            ctx.save(); ctx.translate(W / 2, cy_scr); ctx.scale(PS * z, PS * z); ctx.translate(-fx, -fy)
            ctx.set_source_rgba(0, 0, 0, 0.5 * pa); ctx.rectangle(14, 18, PW_, PH_); ctx.fill()
            ctx.set_source_surface(page_s); ctx.paint_with_alpha(pa)
            for k, m in enumerate(marks):
                p = ease((t - starts[k]) / durs[k])
                if p > 0:
                    marker(ctx, m[0] + 2, m[2], m[3], (m[1] - m[0]) * p - 4, seed=k, alpha=0.72 * pa)
            ctx.restore()
            label(ctx, src, W / 2, cy_scr + PH_ * PS / 2 + 70, 32, (0.8, 0.78, 0.75), bold=False,
                  alpha=pa * (1 - min(1, zin * 3)), font=SERIF)
        ta = ease((t - T_THOUGHT) / 0.5)
        if ta > 0:
            ty = 1040
            ctx.set_source_rgba(1, 1, 1, 0.06 * ta); ctx.rectangle(80, ty - 70, W - 160, 470); ctx.fill()
            ctx.set_source_rgba(*ORANGE, ta); ctx.rectangle(80, ty - 70, 8, 470); ctx.fill()
            ctx.select_font_face(SANS, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL); ctx.set_font_size(36)
            ctx.set_source_rgba(0.8, 0.78, 0.75, ta); ctx.move_to(130, ty); ctx.show_text(book.get("thought_h", "Was ich daraus mitnehme:"))
            for i, l in enumerate(book["thought"]):
                a = ease((t - T_THOUGHT - 0.4 - i * 0.55) / 0.4)
                if a <= 0: continue
                ctx.select_font_face(SERIF, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD if i < 2 else cairo.FONT_WEIGHT_NORMAL)
                sz = 52 if i < 2 else 44; ctx.set_font_size(sz)
                while ctx.text_extents(l)[4] > W - 260: sz -= 2; ctx.set_font_size(sz)
                yy_ = ty + 90 + i * 82 + (20 if i >= 2 else 0)
                ctx.move_to(130, yy_ + (1 - a) * 12); ctx.set_source_rgba(1, 1, 1, a); ctx.show_text(l)
        ea = ease((t - T_CTA) / 0.6)
        if ea > 0:
            label(ctx, book["cta"], W / 2, 1710 + 20 * (1 - ea), 42, bold=False, alpha=ea)
        brand(ctx)
        v.frame(cover=(f == int(1.5 * FPS)))
    a = music(TOTAL, variant)
    add(a, 0.1, sfx_woosh(rng)); add(a, T_PAGE, sfx_woosh(rng, 0.09))
    for k in range(len(marks)):
        add(a, starts[k], sfx_marker(rng, durs[k]))
    v.finish(a)
    return v.cover_png, TOTAL


def prepare_photos(cover_src, cover_corners, page_src, crop, focus, out_dir):
    """Einmalig beim Einspielen neuer Fotos: Cover entzerren, Seite zuschneiden und außerhalb des Zitats
    unscharf machen. Im Repo landen nur diese bearbeiteten Bilder, nie die vollen Seitenfotos."""
    import cv2
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    cov = cv2.imread(str(cover_src))
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = cover_corners
    w = int(max(math.hypot(x1 - x0, y1 - y0), math.hypot(x2 - x3, y2 - y3)))
    h = int(max(math.hypot(x3 - x0, y3 - y0), math.hypot(x2 - x1, y2 - y1)))
    sc = 900 / h; w, h = int(w * sc), int(h * sc)
    M = cv2.getPerspectiveTransform(np.float32(cover_corners), np.float32([(0, 0), (w, 0), (w, h), (0, h)]))
    cv2.imwrite(str(out_dir / "cover.jpg"), cv2.warpPerspective(cov, M, (w, h), flags=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 90])
    pg = cv2.imread(str(page_src))
    cx0, cy0, cx1, cy1 = crop
    c = pg[cy0:cy1, cx0:cx1].copy()
    blur = cv2.GaussianBlur(c, (0, 0), 9)
    yy = np.arange(c.shape[0])[:, None] + cy0
    m = np.clip(np.minimum(yy - (focus[0] - 25), (focus[1] + 25) - yy) / 25, 0, 1).astype(np.float32)
    c = (c * m[..., None] + blur * (1 - m[..., None])).astype(np.uint8)
    c = cv2.convertScaleAbs(c, alpha=1.08, beta=6)
    cv2.imwrite(str(out_dir / "page.jpg"), c, [cv2.IMWRITE_JPEG_QUALITY, 90])


FORMATS = {"stoiker": render_stoiker, "lies_das": render_lies_das, "regal": render_regal}

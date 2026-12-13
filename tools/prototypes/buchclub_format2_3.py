"""Alpha Buchclub – Format 2 „Lies das, wenn …“ und Format 3 „Bücher-Physik“.  Aufruf: python3 bc2.py 2|3"""
import math, random, subprocess, sys, wave
import numpy as np
import cairocffi as cairo

W, H, FPS = 1080, 1920, 30
SERIF, SANS = "Lora", "Inter"
ORANGE = (1.0, 0.66, 0.28)
MODE = sys.argv[1] if len(sys.argv) > 1 else "2"
rng = np.random.default_rng(5)
random.seed(5)


def ease(x):
    x = min(1, max(0, x)); return x * x * (3 - 2 * x)


def back(x):  # Überschwingen
    x = min(1, max(0, x)); c = 1.7; return 1 + (c + 1) * (x - 1) ** 3 + c * (x - 1) ** 2


def label(ctx, s, x, y, size, rgb=(1, 1, 1), weight=cairo.FONT_WEIGHT_BOLD, alpha=1.0, font=SANS, slant=cairo.FONT_SLANT_NORMAL):
    ctx.select_font_face(font, slant, weight); ctx.set_font_size(size)
    xb, yb, tw, th, xa, ya = ctx.text_extents(s)
    ctx.move_to(x - tw / 2 - xb, y); ctx.text_path(s)
    ctx.set_source_rgba(0, 0, 0, 0.5 * alpha); ctx.set_line_width(size * 0.1); ctx.stroke_preserve()
    ctx.set_source_rgba(*rgb, alpha); ctx.fill()


def make_bg():
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H); c = cairo.Context(s)
    g = cairo.RadialGradient(W / 2, H * 0.55, 100, W / 2, H * 0.55, 1300)
    g.add_color_stop_rgb(0, 0.11, 0.1, 0.09); g.add_color_stop_rgb(1, 0.02, 0.02, 0.02)
    c.set_source(g); c.paint(); return s


def writer(path):
    return subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}",
                             "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                             "-pix_fmt", "yuv420p", path], stdin=subprocess.PIPE)


SR = 44100


def music(total, chords, mel):
    n = int(SR * (total + 0.5)); tt = np.arange(n) / SR; a = np.zeros(n, np.float32)
    cl = 3.0
    for k in range(int(total / cl) + 1):
        t0 = k * cl; seg = (tt >= t0) & (tt < t0 + cl + 1.5); ts = tt[seg] - t0
        env = np.minimum(1, ts / 0.8) * np.exp(-np.maximum(0, ts - cl) / 0.6)
        for note in chords[k % len(chords)]:
            fr = 440 * 2 ** ((note - 69) / 12)
            a[seg] += (np.sin(2 * np.pi * fr * ts) * 0.6 + np.sin(4 * np.pi * fr * ts) * 0.12) * env * 0.045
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


def finish(a, vpath, out):
    d = int(0.11 * SR); a[d:] += a[:-d] * 0.18
    a = a / np.abs(a).max() * 0.85
    with wave.open("/tmp/sat/_a.wav", "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes((a * 32767).astype(np.int16).tobytes())
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", vpath, "-i", "/tmp/sat/_a.wav", "-c:v", "copy",
                    "-c:a", "aac", "-b:a", "192k", "-shortest", out], check=True)
    print("fertig", out)


def paper_surface(pw, ph, seed=1):
    import cv2
    r = np.random.default_rng(seed)
    nz = cv2.resize(cv2.GaussianBlur(r.normal(0, 1, (ph // 4, pw // 4)).astype(np.float32), (0, 0), 1.2), (pw, ph))
    fine = r.normal(0, 1, (ph, pw)).astype(np.float32)
    p = np.empty((ph, pw, 4), np.uint8)
    for k, b in enumerate((236, 243, 246)):
        p[..., k] = np.clip(b + nz * 5 + fine * 2.5, 0, 255)
    p[..., 3] = 255
    return cairo.ImageSurface.create_for_data(memoryview(bytearray(p.tobytes())), cairo.FORMAT_ARGB32, pw, ph, pw * 4)


def marker(c, x, y, w, fs, seed=0):
    c.set_operator(cairo.OPERATOR_MULTIPLY); c.set_source_rgba(1.0, 0.62, 0.22, 0.75)
    steps = max(2, int(w / 25))
    c.move_to(x - 10, y - fs * 0.78)
    for k in range(steps + 1):
        c.line_to(x - 10 + (w + 20) * k / steps, y - fs * 0.78 + math.sin(k * 1.7 + seed) * 2.5)
    for k in range(steps, -1, -1):
        c.line_to(x - 10 + (w + 20) * k / steps, y + fs * 0.25 + math.sin(k * 2.3 + seed) * 2.5)
    c.close_path(); c.fill(); c.set_operator(cairo.OPERATOR_OVER)


# =====================================================================
if MODE == "2":
    HOOK = ["Lies das, wenn du", "ständig aufschiebst."]
    LINES = ["Fang nicht mit dem Ziel an.", "Fang mit 2 Minuten an.", "Eine Seite statt „mehr lesen“.",
             "Schuhe an statt „Sport machen“."]
    MARK_LINE = 1
    SRC1, SRC2 = "Die 2-Minuten-Regel", "aus „Die 1%-Methode“ von James Clear"
    CTA = "Speicher das für Montag."
    T_BOOK, T_LINES, T_MARK, T_END = 0.0, 2.4, 6.2, 8.4
    TOTAL = 12.5
    N = int(TOTAL * FPS)
    bg = make_bg()
    BW, BH = 340, 480
    CW, CH = 920, 560
    card = paper_surface(CW, CH, 2)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H); ctx = cairo.Context(surf)
    ff = writer("/tmp/sat/f2_v.mp4")
    FS, LH = 50, 92
    for f in range(N):
        t = f / FPS
        ctx.set_source_surface(bg); ctx.paint()
        label(ctx, HOOK[0], W / 2, 225, 78)
        label(ctx, HOOK[1], W / 2, 320, 78, ORANGE)
        # Buch (eigene, stilisierte Darstellung)
        e = back((t - 0.15) / 0.9)
        by = 455 + (1 - e) * 700 + math.sin(t * 1.3) * 6
        bx = W / 2 - BW / 2
        ctx.save(); ctx.translate(bx + BW / 2, by + BH / 2); ctx.rotate(math.radians(-4 + 2 * math.sin(t * 0.8)))
        ctx.translate(-BW / 2, -BH / 2)
        ctx.set_source_rgba(0, 0, 0, 0.5); ctx.rectangle(16, 20, BW, BH); ctx.fill()
        ctx.set_source_rgb(0.93, 0.92, 0.88); ctx.rectangle(BW - 6, 8, 16, BH - 16); ctx.fill()     # Seitenschnitt
        g = cairo.LinearGradient(0, 0, BW, 0)
        g.add_color_stop_rgb(0, 0.07, 0.2, 0.22); g.add_color_stop_rgb(0.08, 0.12, 0.33, 0.35); g.add_color_stop_rgb(1, 0.09, 0.27, 0.29)
        ctx.set_source(g); ctx.rectangle(0, 0, BW, BH); ctx.fill()
        ctx.set_source_rgba(0, 0, 0, 0.25); ctx.rectangle(22, 0, 4, BH); ctx.fill()
        ctx.set_source_rgba(0.95, 0.78, 0.4, 0.9); ctx.set_line_width(2); ctx.rectangle(40, 40, BW - 70, BH - 80); ctx.stroke()
        for s_, y_, sz in (("DIE 1%-", 190, 52), ("METHODE", 252, 52), ("JAMES CLEAR", 400, 24)):
            ctx.select_font_face(SERIF, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD); ctx.set_font_size(sz)
            tw = ctx.text_extents(s_)[4]; ctx.move_to(BW / 2 + 5 - tw / 2, y_)
            ctx.set_source_rgb(0.97, 0.82, 0.45); ctx.show_text(s_)
        ctx.restore()
        # Karte mit Lektion
        ce = ease((t - T_LINES + 0.4) / 0.6)
        if ce > 0:
            cx0, cy0 = (W - CW) / 2, 1000 + (1 - ce) * 60
            ctx.set_source_rgba(0, 0, 0, 0.5 * ce); ctx.rectangle(cx0 + 12, cy0 + 16, CW, CH); ctx.fill()
            ctx.save(); ctx.rectangle(cx0, cy0, CW, CH); ctx.clip()
            ctx.set_source_surface(card, cx0, cy0); ctx.paint_with_alpha(ce); ctx.restore()
            ctx.select_font_face(SERIF, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL); ctx.set_font_size(FS)
            mp = ease((t - T_MARK) / 1.3)
            if mp > 0:
                tw = ctx.text_extents(LINES[MARK_LINE])[4]
                marker(ctx, cx0 + 70, cy0 + 120 + MARK_LINE * LH, tw * mp, FS, 3)
            for i, l in enumerate(LINES):
                a = ease((t - T_LINES - i * 0.75) / 0.5)
                if a <= 0: continue
                ctx.select_font_face(SERIF, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD if i == MARK_LINE else cairo.FONT_WEIGHT_NORMAL)
                ctx.set_font_size(FS); ctx.move_to(cx0 + 70, cy0 + 120 + i * LH + (1 - a) * 14)
                ctx.set_source_rgba(0.13, 0.12, 0.11, a); ctx.show_text(l)
            a = ease((t - T_LINES - 3.2) / 0.6)
            if a > 0:
                ctx.select_font_face(SERIF, cairo.FONT_SLANT_ITALIC, cairo.FONT_WEIGHT_NORMAL)
                ctx.set_font_size(30); ctx.set_source_rgba(0.35, 0.33, 0.3, 0.9 * a)
                ctx.move_to(cx0 + 70, cy0 + CH - 90); ctx.show_text("– " + SRC1)
                ctx.set_font_size(26); ctx.move_to(cx0 + 70, cy0 + CH - 50); ctx.show_text(SRC2)
        ea = ease((t - T_END) / 0.6)
        if ea > 0:
            label(ctx, CTA, W / 2, 1700 + 20 * (1 - ea), 50, alpha=ea, weight=cairo.FONT_WEIGHT_NORMAL)
        label(ctx, "ALPHA BUCHCLUB", W / 2, 1830, 30, (0.75, 0.72, 0.68), alpha=0.8, font=SERIF)
        ff.stdin.write(bytes(surf.get_data()))
    ff.stdin.close(); ff.wait()
    a = music(TOTAL, [(57, 60, 64), (53, 57, 60), (48, 52, 55, 59), (55, 59, 62)], [69, 72, 76, 74, 72, 69, 67, 69])
    # Woosh beim Buch, sanfte Klicks bei Zeilen, Marker
    L = int(0.6 * SR); nz = rng.normal(0, 1, L).astype(np.float32); nz -= np.convolve(nz, np.ones(40) / 40, "same")
    add(a, 0.15, nz * np.sin(np.linspace(0, np.pi, L)) ** 2 * 0.12)
    for i in range(len(LINES)):
        L = int(0.12 * SR); ts = np.arange(L) / SR
        add(a, T_LINES + i * 0.75, (np.sin(2 * np.pi * 1320 * ts) * np.exp(-ts / 0.03) * 0.05).astype(np.float32))
    L = int(1.3 * SR); ts = np.arange(L) / SR; nz = rng.normal(0, 1, L).astype(np.float32)
    nz = np.convolve(nz, np.ones(6) / 6, "same") - np.convolve(nz, np.ones(60) / 60, "same")
    add(a, T_MARK, nz * (0.6 + 0.4 * np.abs(np.sin(2 * np.pi * 7 * ts))) * np.minimum(1, ts / 0.05) * np.minimum(1, (ts[-1] - ts) / 0.08) * 0.33)
    finish(a, "/tmp/sat/f2_v.mp4", "/tmp/sat/buchclub_format2.mp4")

# =====================================================================
if MODE == "3":
    PAGES_DAY, BOOK_PAGES = 10, 250
    DAY_S = 18.0 / 365
    T0 = 0.8
    TOTAL = T0 + 18.0 + 4.5
    N = int(TOTAL * FPS)
    n_books = int(PAGES_DAY * 365 / BOOK_PAGES)            # 14
    drops = [T0 + (k + 1) * BOOK_PAGES / PAGES_DAY * DAY_S for k in range(n_books)]
    MONTHS = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"]
    COLS = [(0.55, 0.16, 0.14), (0.12, 0.27, 0.36), (0.78, 0.6, 0.3), (0.16, 0.33, 0.24), (0.2, 0.2, 0.22),
            (0.62, 0.35, 0.18), (0.36, 0.2, 0.36), (0.85, 0.82, 0.74), (0.1, 0.18, 0.28), (0.5, 0.12, 0.1),
            (0.25, 0.42, 0.45), (0.7, 0.5, 0.2), (0.3, 0.3, 0.32), (0.18, 0.3, 0.2)]
    SHELF_X0, SHELF_W = 110, 860
    SHELVES = [1330]                                   # Oberkante der Regalböden
    books = []
    x, row = SHELF_X0 + 14, 0
    for k in range(n_books):
        w = random.randint(50, 62); h = random.randint(300, 390)
        if x + w > SHELF_X0 + SHELF_W - 14:
            row += 1; x = SHELF_X0 + 14
        books.append({"x": x, "w": w, "h": h, "row": row, "c": COLS[k % len(COLS)], "t": drops[k],
                      "band": random.random() < 0.6, "tilt": random.uniform(-0.04, 0.04)})
        x += w + random.randint(2, 5)
    bg = make_bg()
    # Regal einmal zeichnen
    shelf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H); c = cairo.Context(shelf)
    for sy in SHELVES:
        g = cairo.LinearGradient(0, sy, 0, sy + 34)
        g.add_color_stop_rgb(0, 0.45, 0.3, 0.18); g.add_color_stop_rgb(1, 0.25, 0.16, 0.09)
        c.set_source(g); c.rectangle(SHELF_X0 - 20, sy, SHELF_W + 40, 34); c.fill()
        c.set_source_rgba(0, 0, 0, 0.45); c.rectangle(SHELF_X0 - 20, sy + 34, SHELF_W + 40, 16); c.fill()
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H); ctx = cairo.Context(surf)
    ff = writer("/tmp/sat/f3_v.mp4")
    END = T0 + 18.0
    for f in range(N):
        t = f / FPS
        ctx.set_source_surface(bg); ctx.paint()
        label(ctx, "10 Seiten am Tag.", W / 2, 220, 92)
        label(ctx, "Ein Jahr lang.", W / 2, 320, 92, ORANGE)
        day = min(365, max(0, int((t - T0) / DAY_S) + 1)) if t >= T0 else 0
        pages = day * PAGES_DAY
        mon = MONTHS[min(11, int((day - 1) / 365 * 12))] if day else "Jan"
        label(ctx, f"Tag {day}  ·  {mon}", W / 2, 470, 50, (0.82, 0.8, 0.78), cairo.FONT_WEIGHT_NORMAL)
        label(ctx, f"{pages:,} Seiten".replace(",", "."), W / 2, 560, 64, (1, 1, 1))
        # aktuelles Buch füllt sich (Fortschrittsbalken)
        if t < END:
            prog = (pages % BOOK_PAGES) / BOOK_PAGES
            ctx.set_source_rgba(1, 1, 1, 0.12); ctx.rectangle(W / 2 - 220, 610, 440, 14); ctx.fill()
            ctx.set_source_rgb(*ORANGE); ctx.rectangle(W / 2 - 220, 610, 440 * prog, 14); ctx.fill()
        ctx.set_source_surface(shelf); ctx.paint()
        for b in books:
            dt_ = t - b["t"]
            if dt_ < 0: continue
            sy = SHELVES[b["row"]]
            fall = min(1, dt_ / 0.35)
            y_target = sy - b["h"]
            y = (sy - 700) + (y_target - (sy - 700)) * fall ** 2
            bounce = math.exp(-dt_ * 9) * math.sin(dt_ * 30) * 10 if dt_ > 0.35 else 0
            y -= abs(bounce)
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
            a = ease((t - END) / 0.5)
            s = 1 + 0.2 * max(0, 1 - (t - END) / 0.4)
            label(ctx, f"= {n_books} Bücher", W / 2, 1560, 96 * s, ORANGE, alpha=a)
            a2 = ease((t - END - 1.0) / 0.5)
            if a2 > 0:
                label(ctx, "Wie viele waren es bei dir 2026?", W / 2, 1680, 46, alpha=a2, weight=cairo.FONT_WEIGHT_NORMAL)
        label(ctx, "ALPHA BUCHCLUB", W / 2, 1845, 30, (0.75, 0.72, 0.68), alpha=0.8, font=SERIF)
        ff.stdin.write(bytes(surf.get_data()))
    ff.stdin.close(); ff.wait()
    a = music(TOTAL, [(57, 60, 64), (53, 57, 60), (48, 52, 55, 59), (55, 59, 62)], [])
    # Seiten-Ticken (gedämpft) + Buch-„Plopp“ auf Holz + Schlussakkord
    for d in range(0, 365, 3):
        L = int(0.04 * SR); ts = np.arange(L) / SR
        add(a, T0 + d * DAY_S, (rng.normal(0, 1, L) * np.exp(-ts / 0.006) * 0.025).astype(np.float32))
    for k, b in enumerate(books):
        L = int(0.4 * SR); ts = np.arange(L) / SR
        thump = np.sin(2 * np.pi * (95 + 20 * math.sin(k)) * ts) * np.exp(-ts / 0.07) * 0.5
        knock = np.sin(2 * np.pi * 720 * ts) * np.exp(-ts / 0.025) * 0.18 + rng.normal(0, 1, L) * np.exp(-ts / 0.01) * 0.15
        add(a, b["t"] + 0.35, (thump + knock).astype(np.float32) * 0.6)
    for k, st in enumerate((0, 4, 7, 12, 16)):
        L = int(3 * SR); ts = np.arange(L) / SR
        add(a, END + k * 0.07, (np.sin(2 * np.pi * 523.25 * 2 ** (st / 12) * ts) * np.exp(-ts / 1.0) * 0.08).astype(np.float32))
    finish(a, "/tmp/sat/f3_v.mp4", "/tmp/sat/buchclub_format3.mp4")

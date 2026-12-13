"""Alpha Buchclub – Foto-Format: echtes Cover + kurzer Seitenausschnitt mit Marker + eigener Gedanke."""
import math, subprocess, sys, wave
import numpy as np, cv2
import cairocffi as cairo
sys.argv = [sys.argv[0], "x"]
sys.path.insert(0, "/tmp/sat")
from bc2 import (W, H, FPS, SERIF, SANS, ORANGE, ease, back, label, make_bg, writer, music, add, finish, SR, rng)

HOOK = ["Lies das, wenn du Angst", "vorm Scheitern hast."]
TITLE, AUTHOR = "Rock Your Life", "Rudolf Schenker & Lars Amend"
THOUGHT_H = "Was ich daraus mitnehme:"
THOUGHT = ["Scheitern ist kein Urteil.", "Es ist ein Zwischenstand.", "Diese Woche: Wag eine Sache,", "bei der du scheitern kannst."]
CTA = "Schick das jemandem, der gerade hingefallen ist."
# Markierte Stellen im Seitenfoto (Originalpixel): (x0, x1, y_oben, y_unten)
MARKS = [(1188, 1508, 1150, 1203), (198, 1418, 1222, 1278)]
CROP = (110, 960, 1630, 1460)          # x0, y0, x1, y1 – nur dieser Ausschnitt wird gezeigt
FOCUS = (1140, 1290)                   # scharf; Rest unscharf (nicht lesbar)
T_COVER, T_PAGE, T_MARK1, T_MARK2, T_THOUGHT, T_CTA, TOTAL = 0.0, 3.2, 4.1, 5.5, 8.4, 12.0, 15.4
D1, D2 = 0.9, 1.8
fx_s = None
N = int(TOTAL * FPS)


def to_surface(bgr):
    h, w = bgr.shape[:2]
    a = np.dstack([bgr, np.full((h, w), 255, np.uint8)])
    return cairo.ImageSurface.create_for_data(memoryview(bytearray(a.tobytes())), cairo.FORMAT_ARGB32, w, h, w * 4), w, h


# Cover entzerren
cov = cv2.imread("/tmp/sat/bc_in/cover.jpg")
src = np.float32([(197, 264), (1476, 206), (1478, 2128), (204, 2122)])
CW, CHh = 640, 960
M = cv2.getPerspectiveTransform(src, np.float32([(0, 0), (CW, 0), (CW, CHh), (0, CHh)]))
cover = cv2.warpPerspective(cov, M, (CW, CHh), flags=cv2.INTER_AREA)
cover_s, _, _ = to_surface(cover)

# Seitenausschnitt: Unschärfe außerhalb des Fokus-Bands
pg = cv2.imread("/tmp/sat/bc_in/page.jpg")
x0, y0, x1, y1 = CROP
crop = pg[y0:y1, x0:x1].copy()
blur = cv2.GaussianBlur(crop, (0, 0), 9)
yy = np.arange(crop.shape[0])[:, None] + y0
m = np.clip(np.minimum(yy - (FOCUS[0] - 25), (FOCUS[1] + 25) - yy) / 25, 0, 1).astype(np.float32)
crop = (crop * m[..., None] + blur * (1 - m[..., None])).astype(np.uint8)
# leicht aufhellen/entsättigen (Papierlook)
crop = cv2.convertScaleAbs(crop, alpha=1.08, beta=6)
page_s, PW, PH = to_surface(crop)
PS = 1000 / PW                                        # Anzeige-Skalierung

bg = make_bg()
surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H); ctx = cairo.Context(surf)
ff = writer("/tmp/sat/fo_v.mp4")
for f in range(N):
    t = f / FPS
    ctx.set_source_surface(bg); ctx.paint()
    label(ctx, HOOK[0], W / 2, 225, 74)
    label(ctx, HOOK[1], W / 2, 315, 74, ORANGE)
    # --- Cover ---
    ca = 1 - ease((t - T_PAGE) / 0.5)
    if ca > 0:
        e = back((t - 0.1) / 0.8)
        sc = 0.98 + 0.03 * t / T_PAGE
        ctx.save(); ctx.translate(W / 2, 1010 + (1 - e) * 600); ctx.rotate(math.radians(-3)); ctx.scale(sc, sc)
        ctx.translate(-CW / 2, -CHh / 2)
        ctx.set_source_rgba(0, 0, 0, 0.5 * ca); ctx.rectangle(16, 22, CW, CHh); ctx.fill()
        ctx.set_source_surface(cover_s); ctx.paint_with_alpha(ca)
        ctx.restore()
        label(ctx, f"{TITLE} – {AUTHOR}", W / 2, 1600, 34, (0.8, 0.78, 0.75), cairo.FONT_WEIGHT_NORMAL, alpha=ca, font=SERIF)
    # --- Seite ---
    pa = ease((t - T_PAGE) / 0.5)
    if pa > 0:
        # Kamera folgt der Markerspitze
        p1 = ease((t - T_MARK1) / D1); p2 = ease((t - T_MARK2) / D2)
        l1, l2 = MARKS
        if t < T_MARK1 + D1:
            hx = l1[0] + (l1[1] - l1[0]) * p1; hy = (l1[2] + l1[3]) / 2
        elif t < T_MARK2:
            q = ease((t - T_MARK1 - D1) / (T_MARK2 - T_MARK1 - D1))
            hx = l1[1] + (l2[0] + 250 - l1[1]) * q; hy = (l1[2] + l1[3]) / 2 + ((l2[2] + l2[3]) / 2 - (l1[2] + l1[3]) / 2) * q
        else:
            hx = max(l2[0] + 250, l2[0] + (l2[1] - l2[0]) * p2); hy = (l2[2] + l2[3]) / 2
        hx = min(max(hx, x0 + 330), x1 - 330)
        globals()["fx_s"] = hx if fx_s is None else fx_s + (hx - fx_s) * 0.18
        zin = ease((t - T_MARK1 + 0.5) / 0.6) * (1 - ease((t - T_MARK2 - D2 - 0.2) / 0.6))
        z = 1 + 0.9 * zin
        fx = PW / 2 + ((fx_s - x0) - PW / 2) * zin
        fy = PH / 2 + ((hy - y0) - PH / 2) * zin
        if PW * PS * z <= W:
            fx = PW / 2
        else:
            mrg = (W / 2) / (PS * z); fx = min(max(fx, mrg), PW - mrg)
        cy_scr = 880 if t < T_THOUGHT else 880 - 310 * ease((t - T_THOUGHT) / 0.6)
        py = cy_scr - PH * PS / 2
        ctx.save(); ctx.translate(W / 2, cy_scr); ctx.scale(PS * z, PS * z); ctx.translate(-fx, -fy)
        ctx.set_source_rgba(0, 0, 0, 0.5 * pa); ctx.rectangle(14, 18, PW, PH); ctx.fill()
        ctx.set_source_surface(page_s); ctx.paint_with_alpha(pa)
        # Marker (multiplizieren) über das Originalfoto
        for k, (mx0, mx1, mt, mb) in enumerate(MARKS):
            p = ease((t - (T_MARK1 if k == 0 else T_MARK2)) / (D1 if k == 0 else D2))
            if p <= 0: continue
            w = (mx1 - mx0) * p
            ctx.set_operator(cairo.OPERATOR_MULTIPLY); ctx.set_source_rgba(1.0, 0.62, 0.22, 0.72 * pa)
            steps = max(2, int(w / 30)); X = mx0 - x0 - 8; T_ = mt - y0; B_ = mb - y0
            ctx.move_to(X, T_ + math.sin(k) * 2)
            for i in range(steps + 1): ctx.line_to(X + (w + 16) * i / steps, T_ + math.sin(i * 1.7 + k) * 3)
            for i in range(steps, -1, -1): ctx.line_to(X + (w + 16) * i / steps, B_ + math.sin(i * 2.3 + k) * 3)
            ctx.close_path(); ctx.fill(); ctx.set_operator(cairo.OPERATOR_OVER)
        ctx.restore()
        label(ctx, f"– {AUTHOR}, „{TITLE}“", W / 2, cy_scr + PH * PS / 2 + 70, 32, (0.8, 0.78, 0.75),
              cairo.FONT_WEIGHT_NORMAL, alpha=pa * (1 - min(1, zin * 3)), font=SERIF)
    # --- Eigener Gedanke ---
    ta = ease((t - T_THOUGHT) / 0.5)
    if ta > 0:
        ty = 1040
        ctx.set_source_rgba(1, 1, 1, 0.06 * ta); ctx.rectangle(80, ty - 70, W - 160, 470); ctx.fill()
        ctx.set_source_rgba(*ORANGE, ta); ctx.rectangle(80, ty - 70, 8, 470); ctx.fill()
        ctx.select_font_face(SANS, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL); ctx.set_font_size(36)
        ctx.set_source_rgba(0.8, 0.78, 0.75, ta); ctx.move_to(130, ty); ctx.show_text(THOUGHT_H)
        for i, l in enumerate(THOUGHT):
            a = ease((t - T_THOUGHT - 0.4 - i * 0.55) / 0.4)
            if a <= 0: continue
            ctx.select_font_face(SERIF, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD if i < 2 else cairo.FONT_WEIGHT_NORMAL)
            ctx.set_font_size(52 if i < 2 else 44)
            yy_ = ty + 90 + i * 82 + (20 if i >= 2 else 0)
            ctx.move_to(130, yy_ + (1 - a) * 12); ctx.set_source_rgba(1, 1, 1, a); ctx.show_text(l)
    ea = ease((t - T_CTA) / 0.6)
    if ea > 0:
        label(ctx, CTA, W / 2, 1710 + 20 * (1 - ea), 42, alpha=ea, weight=cairo.FONT_WEIGHT_NORMAL)
    label(ctx, "ALPHA BUCHCLUB", W / 2, 1840, 30, (0.75, 0.72, 0.68), alpha=0.8, font=SERIF)
    ff.stdin.write(bytes(surf.get_data()))
ff.stdin.close(); ff.wait()

a = music(TOTAL, [(57, 60, 64), (53, 57, 60), (48, 52, 55, 59), (55, 59, 62)], [69, 72, 76, 74, 72, 69, 67, 69, 72, 74])
L = int(0.6 * SR); nz = rng.normal(0, 1, L).astype(np.float32); nz -= np.convolve(nz, np.ones(40) / 40, "same")
add(a, 0.1, nz * np.sin(np.linspace(0, np.pi, L)) ** 2 * 0.12)
add(a, T_PAGE, nz * np.sin(np.linspace(0, np.pi, L)) ** 2 * 0.09)
for tm, dd in ((T_MARK1, D1), (T_MARK2, D2)):
    L = int(dd * SR); ts = np.arange(L) / SR; z = rng.normal(0, 1, L).astype(np.float32)
    z = np.convolve(z, np.ones(6) / 6, "same") - np.convolve(z, np.ones(60) / 60, "same")
    add(a, tm, z * (0.6 + 0.4 * np.abs(np.sin(2 * np.pi * 7 * ts))) * np.minimum(1, ts / 0.05) * np.minimum(1, (ts[-1] - ts) / 0.08) * 0.33)
finish(a, "/tmp/sat/fo_v.mp4", "/tmp/sat/buchclub_foto_probe.mp4")

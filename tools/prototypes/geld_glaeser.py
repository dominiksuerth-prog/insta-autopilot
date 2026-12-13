"""Geld-Satisfying: 1 € am Tag, 30 Jahre – Sparschwein (0 %) vs. angelegt (7 % p.a. angenommen).
Münzen fallen mit Physik in zwei Gläser, Zinsmünzen regnen zum Ende immer schneller."""
import math, random, subprocess, wave
import numpy as np
import cairocffi as cairo

W, H, FPS = 1080, 1920, 60
YEARS, YEAR_S, HOLD_S, INTRO_S = 30, 0.8, 4.5, 0.6
RATE, COIN_EUR = 0.07, 200
COIN_R = 17
SUB, ITER = 4, 3
GRAV = 2600.0
FONT = "Inter"
random.seed(7)

# Gläser (Innenmaße)
JW, JH, JTOP = 400, 560, 760
JARS = [{"x0": 70, "label": "Sparschwein", "sub": "0 % Zinsen"},
        {"x0": W - 70 - JW, "label": "Angelegt", "sub": "7 % pro Jahr*"}]
JBOT = JTOP + JH

# ---------- Zahlen & Münz-Fahrplan ----------
mrate = (1 + RATE) ** (1 / 12) - 1
spawns = []          # (t, jar, kind)  kind 0 = Einzahlung, 1 = Zinsen
bal_l = bal_r = 0.0
dep_r = int_r = 0.0
series = []          # (t, bal_l, bal_r)
next_dep_coin = COIN_EUR
next_int_coin = COIN_EUR
for m in range(YEARS * 12):
    t = INTRO_S + (m + 1) / 12 * YEAR_S
    dep = 365 / 12
    bal_l += dep; dep_r += dep
    interest = (dep_r + int_r) * mrate
    int_r += interest
    bal_r = dep_r + int_r
    while bal_l >= next_dep_coin:
        jt = t + random.uniform(-0.02, 0.02)
        spawns.append((jt, 0, 0)); spawns.append((jt + 0.03, 1, 0))
        next_dep_coin += COIN_EUR
    while int_r >= next_int_coin:
        spawns.append((t + random.uniform(0, 1 / 12 * YEAR_S), 1, 1))
        next_int_coin += COIN_EUR
    series.append((t, bal_l, bal_r, int_r))
spawns.sort()
END_T = INTRO_S + YEARS * YEAR_S
TOTAL = END_T + HOLD_S
N = int(TOTAL * FPS)
print(f"Endstand links {bal_l:,.0f} €, rechts {bal_r:,.0f} € (Zinsen {int_r:,.0f} €), Münzen {len(spawns)}")

# ---------- Physik (Verlet, vektorisiert) ----------
MAXC = len(spawns)
pos = np.zeros((MAXC, 2)); prev = np.zeros((MAXC, 2))
jar = np.zeros(MAXC, int); kind = np.zeros(MAXC, int); alive = np.zeros(MAXC, bool)
landed = np.zeros(MAXC, bool)
spawn_i = 0
clinks = []          # (t, kind, stärke)
frames = []
dt = 1 / FPS / SUB
for f in range(N):
    t = f / FPS
    while spawn_i < MAXC and spawns[spawn_i][0] <= t:
        st, j, k = spawns[spawn_i]
        x = JARS[j]["x0"] + COIN_R + random.uniform(0, JW - 2 * COIN_R)
        pos[spawn_i] = (x, JTOP - 140); prev[spawn_i] = (x + random.uniform(-1.5, 1.5), JTOP - 148)
        jar[spawn_i] = j; kind[spawn_i] = k; alive[spawn_i] = True
        spawn_i += 1
    idx = np.where(alive)[0]
    if len(idx):
        for _ in range(SUB):
            p, q = pos[idx], prev[idx]
            v = (p - q) * 0.995
            q[:] = p
            p += v; p[:, 1] += GRAV * dt * dt
            for _ in range(ITER):
                # Wände je Glas
                x0 = np.array([JARS[j]["x0"] for j in jar[idx]])
                p[:, 0] = np.clip(p[:, 0], x0 + COIN_R, x0 + JW - COIN_R)
                p[:, 1] = np.minimum(p[:, 1], JBOT - COIN_R)
                # Münze-Münze
                d = p[:, None, :] - p[None, :, :]
                dist = np.sqrt((d ** 2).sum(-1)) + np.eye(len(idx)) * 1e6
                same = jar[idx][:, None] == jar[idx][None, :]
                ov = np.where(same & (dist < 2 * COIN_R), 2 * COIN_R - dist, 0.0)
                if ov.any():
                    push = (d / dist[..., None]) * (ov[..., None] * 0.5)
                    p += push.sum(1) * 0.9
            pos[idx], prev[idx] = p, q
        # Landungen erkennen (für Klirren)
        vy = pos[idx, 1] - prev[idx, 1]
        newly = (~landed[idx]) & (pos[idx, 1] > JTOP) & (vy < 2.0) & (vy > -2.0)
        for i in idx[newly]:
            landed[i] = True
            clinks.append((t, kind[i], jar[i]))
    frames.append(pos[idx].copy() if len(idx) else np.zeros((0, 2)))
    frames[-1] = (frames[-1], idx.copy())

# ---------- Zeichnen ----------
bg = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
c = cairo.Context(bg)
g = cairo.LinearGradient(0, 0, 0, H)
g.add_color_stop_rgb(0, 0.06, 0.07, 0.09); g.add_color_stop_rgb(1, 0.02, 0.02, 0.03)
c.set_source(g); c.paint()

GOLD = (1.0, 0.78, 0.25); GOLD_D = (0.72, 0.5, 0.1)
MINT = (0.45, 1.0, 0.62); MINT_D = (0.15, 0.62, 0.32)


def text(ctx, s, x, y, size, rgb=(1, 1, 1), weight=cairo.FONT_WEIGHT_BOLD, alpha=1.0, align="c"):
    ctx.select_font_face(FONT, cairo.FONT_SLANT_NORMAL, weight)
    ctx.set_font_size(size)
    xb, yb, tw, th, xa, ya = ctx.text_extents(s)
    xx = x - tw / 2 - xb if align == "c" else x
    ctx.move_to(xx, y); ctx.text_path(s)
    ctx.set_source_rgba(0, 0, 0, 0.6 * alpha); ctx.set_line_width(size * 0.1); ctx.stroke_preserve()
    ctx.set_source_rgba(*rgb, alpha); ctx.fill()


def eur(v):
    return f"{v:,.0f} €".replace(",", ".")


def coin(ctx, x, y, k):
    face, edge = (GOLD, GOLD_D) if k == 0 else (MINT, MINT_D)
    ctx.set_source_rgb(*edge); ctx.arc(x, y, COIN_R, 0, 2 * math.pi); ctx.fill()
    ctx.set_source_rgb(*face); ctx.arc(x, y, COIN_R - 3.5, 0, 2 * math.pi); ctx.fill()
    ctx.set_source_rgba(1, 1, 1, 0.35); ctx.arc(x - 5, y - 6, COIN_R * 0.32, 0, 2 * math.pi); ctx.fill()
    ctx.select_font_face(FONT, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD); ctx.set_font_size(17)
    s = "€" if k == 0 else "%"
    xb, yb, tw, th, _, _ = ctx.text_extents(s)
    ctx.move_to(x - tw / 2 - xb, y - th / 2 - yb); ctx.set_source_rgba(*edge, 0.9); ctx.show_text(s)


surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
ctx = cairo.Context(surf)
ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}",
                       "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                       "-pix_fmt", "yuv420p", "/tmp/sat/money_v.mp4"], stdin=subprocess.PIPE)
si = 0
cur = (0, 0, 0, 0)
for f in range(N):
    t = f / FPS
    while si < len(series) and series[si][0] <= t:
        cur = series[si]; si += 1
    year = min(YEARS, max(0, int((t - INTRO_S) / YEAR_S) + 1)) if t >= INTRO_S else 0
    ctx.set_source_surface(bg); ctx.paint()
    text(ctx, "1 € am Tag.", W / 2, 190, 100)
    text(ctx, "30 Jahre lang.", W / 2, 300, 100, GOLD)
    text(ctx, f"Jahr {year}" if year else "Jahr 0", W / 2, 430, 64, (0.85, 0.85, 0.9), cairo.FONT_WEIGHT_NORMAL)
    # Gläser
    for j, J in enumerate(JARS):
        x0 = J["x0"]
        ctx.set_source_rgba(1, 1, 1, 0.05); ctx.rectangle(x0, JTOP - 60, JW, JH + 60); ctx.fill()
        text(ctx, J["label"], x0 + JW / 2, 545, 50)
        text(ctx, J["sub"], x0 + JW / 2, 605, 38, (0.75, 0.75, 0.8), cairo.FONT_WEIGHT_NORMAL)
    pts, ids = frames[f]
    for (x, y), i in zip(pts, ids):
        coin(ctx, x, y, kind[i])
    for j, J in enumerate(JARS):
        x0 = J["x0"]
        ctx.set_line_width(7); ctx.set_source_rgba(0.85, 0.92, 1, 0.55)
        ctx.move_to(x0 - 4, JTOP - 70); ctx.line_to(x0 - 4, JBOT + 4); ctx.line_to(x0 + JW + 4, JBOT + 4)
        ctx.line_to(x0 + JW + 4, JTOP - 70); ctx.stroke()
        ctx.set_source_rgba(1, 1, 1, 0.12); ctx.rectangle(x0 + 14, JTOP - 50, 10, JH - 20); ctx.fill()
        val = cur[1] if j == 0 else cur[2]
        col = (1, 1, 1) if j == 0 else MINT
        text(ctx, eur(val), x0 + JW / 2, JBOT + 105, 76 if t < END_T else 76 + 10 * min(1, (t - END_T) / 0.3), col)
    if t >= END_T:
        a = min(1, (t - END_T - 0.5) / 0.4)
        if a > 0:
            text(ctx, f"Davon Zinsen: {eur(cur[3])}", W / 2, 1640, 58, MINT, alpha=a)
    text(ctx, "*angenommene Rendite, Beispielrechnung – keine Anlageberatung", W / 2, 1830, 27,
         (0.6, 0.6, 0.65), cairo.FONT_WEIGHT_NORMAL)
    ff.stdin.write(bytes(surf.get_data()))
ff.stdin.close(); ff.wait()

# ---------- Ton: Münzklirren, Jahres-Tick, Schlussakkord ----------
SR = 44100
audio = np.zeros(int(SR * (TOTAL + 1)), np.float32)
rng = np.random.default_rng(3)


def add(t, sig):
    i = int(t * SR); j = min(len(audio), i + len(sig))
    if 0 <= i < len(audio):
        audio[i:j] += sig[: j - i]


def clink(k, pan_amp):
    n = int(SR * 0.35); tt = np.arange(n) / SR
    base = rng.uniform(2300, 3400) * (1.25 if k == 1 else 1.0)
    y = sum(a * np.sin(2 * np.pi * base * m * tt) * np.exp(-tt / d)
            for m, a, d in ((1, 1, 0.09), (1.51, 0.6, 0.05), (2.37, 0.35, 0.03), (0.52, 0.4, 0.12)))
    y += rng.standard_normal(n) * np.exp(-tt / 0.004) * 0.6
    return (y * pan_amp).astype(np.float32)


last = -1
for t, k, j in clinks:
    if t - last < 0.018:
        continue
    last = t
    add(t, clink(k, 0.09))
for y in range(1, YEARS + 1):
    tt = np.arange(int(SR * 0.08)) / SR
    add(INTRO_S + y * YEAR_S, (np.sin(2 * np.pi * 880 * tt) * np.exp(-tt / 0.02) * 0.05).astype(np.float32))
for k, st in enumerate((0, 4, 7, 12, 16, 19)):
    tt = np.arange(int(SR * 3)) / SR
    add(END_T + 0.05 + k * 0.07, (np.sin(2 * np.pi * 523.25 * 2 ** (st / 12) * tt) * np.exp(-tt / 1.0) * 0.09).astype(np.float32))
d = int(0.07 * SR)
audio[d:] += audio[:-d] * 0.22
audio = audio / np.abs(audio).max() * 0.89
with wave.open("/tmp/sat/money_a.wav", "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
    w.writeframes((audio * 32767).astype(np.int16).tobytes())
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", "/tmp/sat/money_v.mp4", "-i", "/tmp/sat/money_a.wav",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "/tmp/sat/geld_probe.mp4"], check=True)
print("fertig", f"{TOTAL:.1f}s")

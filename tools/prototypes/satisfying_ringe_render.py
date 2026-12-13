"""Rendert die Simulation als 1080x1920-Reel (60 fps) mit erzeugtem Ton."""
import math, random, subprocess, sys, wave
import numpy as np
import cairocffi as cairo
sys.path.insert(0, "/tmp/sat")
import sim

SEED = int(sys.argv[1]) if len(sys.argv) > 1 else 16
OUT = sys.argv[2] if len(sys.argv) > 2 else "/tmp/sat/satisfying_probe.mp4"
W, H, FPS = sim.W, sim.H, sim.FPS
frames, events, winner = sim.simulate(SEED, max_s=45)
N = len(frames)
NR = len(frames[0]["rings"])
rings0 = sim.make_rings.__defaults__  # nur für n
random.seed(SEED)
R = [110 + i * 42 for i in range(NR)]
GAP = [math.radians(30 - i * 0.6) for i in range(NR)]
FONT = "Inter"


def hsv(h, s=0.75, v=1.0):
    i = int(h * 6) % 6; f = h * 6 - int(h * 6)
    p, q, t = v * (1 - s), v * (1 - f * s), v * (1 - (1 - f) * s)
    return [(v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q)][i]


RING_COL = [hsv(0.55 + i / NR * 0.9) for i in range(NR)]

# Ereignisse nach Frame
hits = {}   # (ring) -> letzte Trefferzeit
pops = [e for e in events if e["type"] == "pop"]
bounces = [e for e in events if e["type"] == "bounce"]
win_t = [e["t"] for e in events if e["type"] == "win"][0]

# Partikel für jeden Pop vorberechnen
particles = []
for e in pops:
    ri = e["ring"]
    for k in range(90):
        a = random.uniform(0, 2 * math.pi)
        sp = random.uniform(120, 520)
        particles.append({"t0": e["t"], "x": sim.CX + R[ri] * math.cos(a), "y": sim.CY + R[ri] * math.sin(a),
                          "vx": math.cos(a) * sp, "vy": math.sin(a) * sp - 150, "c": RING_COL[ri],
                          "s": random.uniform(2.5, 6)})

# Hintergrund einmal zeichnen
bg = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
c = cairo.Context(bg)
g = cairo.RadialGradient(sim.CX, sim.CY, 50, sim.CX, sim.CY, 1100)
g.add_color_stop_rgb(0, 0.07, 0.07, 0.12); g.add_color_stop_rgb(1, 0.01, 0.01, 0.02)
c.set_source(g); c.paint()


def text(ctx, s, x, y, size, rgb=(1, 1, 1), weight=cairo.FONT_WEIGHT_BOLD, alpha=1.0):
    ctx.select_font_face(FONT, cairo.FONT_SLANT_NORMAL, weight)
    ctx.set_font_size(size)
    xb, yb, tw, th, xa, ya = ctx.text_extents(s)
    ctx.move_to(x - tw / 2 - xb, y)
    ctx.text_path(s)
    ctx.set_source_rgba(0, 0, 0, 0.55 * alpha); ctx.set_line_width(size * 0.12); ctx.stroke_preserve()
    ctx.set_source_rgba(*rgb, alpha); ctx.fill()


surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
ctx = cairo.Context(surf)
ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}",
                       "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                       "-pix_fmt", "yuv420p", "/tmp/sat/video.mp4"], stdin=subprocess.PIPE)
trail = [[] for _ in range(4)]
bi = 0
last_hit = [-9.0] * NR
for f, fr in enumerate(frames):
    t = f / FPS
    while bi < len(bounces) and bounces[bi]["t"] <= t:
        last_hit[bounces[bi]["ring"]] = bounces[bi]["t"]; bi += 1
    ctx.set_source_surface(bg); ctx.paint()
    # Ringe
    for i, (rot, alive) in enumerate(fr["rings"]):
        if not alive:
            continue
        flash = max(0.0, 1 - (t - last_hit[i]) / 0.15)
        col = tuple(min(1, x + flash * (1 - x)) for x in RING_COL[i])
        a0, a1 = rot + GAP[i] / 2, rot - GAP[i] / 2 + 2 * math.pi
        ctx.new_path(); ctx.arc(sim.CX, sim.CY, R[i], a0, a1)
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        ctx.set_source_rgba(*col, 0.18 + 0.25 * flash); ctx.set_line_width(18); ctx.stroke_preserve()
        ctx.set_source_rgba(*col, 1); ctx.set_line_width(6); ctx.stroke()
    # Partikel
    for p in particles:
        dt = t - p["t0"]
        if 0 <= dt < 1.1:
            x = p["x"] + p["vx"] * dt; y = p["y"] + p["vy"] * dt + 0.5 * 700 * dt * dt
            ctx.set_source_rgba(*p["c"], 1 - dt / 1.1)
            ctx.arc(x, y, p["s"], 0, 2 * math.pi); ctx.fill()
    # Kugeln mit Spur
    for k, (x, y, lvl, free) in enumerate(fr["balls"]):
        trail[k].append((x, y)); trail[k] = trail[k][-14:]
        col = sim.COLORS[k][1]
        for j, (tx, ty) in enumerate(trail[k][:-1]):
            a = (j + 1) / len(trail[k])
            ctx.set_source_rgba(*col, 0.35 * a); ctx.arc(tx, ty, sim.BALL_R * (0.4 + 0.6 * a), 0, 2 * math.pi); ctx.fill()
        if -60 < x < W + 60 and -60 < y < H + 60:
            gl = cairo.RadialGradient(x, y, 0, x, y, sim.BALL_R * 2.6)
            gl.add_color_stop_rgba(0, *col, 0.55); gl.add_color_stop_rgba(1, *col, 0)
            ctx.set_source(gl); ctx.arc(x, y, sim.BALL_R * 2.6, 0, 2 * math.pi); ctx.fill()
            ctx.set_source_rgb(*col); ctx.arc(x, y, sim.BALL_R, 0, 2 * math.pi); ctx.fill()
            ctx.set_source_rgba(1, 1, 1, 0.55); ctx.arc(x - 6, y - 6, sim.BALL_R * 0.3, 0, 2 * math.pi); ctx.fill()
    # Texte
    text(ctx, "Welche Farbe", W / 2, 215, 92)
    text(ctx, "entkommt zuerst?", W / 2, 320, 92)
    left = sum(1 for _, al in fr["rings"] if al)
    text(ctx, f"Noch {left} Ringe", W / 2, 420, 48, (0.8, 0.8, 0.85), cairo.FONT_WEIGHT_NORMAL)
    # Farb-Legende unten
    for k, (name, col) in enumerate(sim.COLORS):
        x = W / 2 + (k - 1.5) * 230
        ctx.select_font_face(FONT, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL); ctx.set_font_size(44)
        tw = ctx.text_extents(name)[2]
        x0 = x - (tw + 44) / 2
        ctx.set_source_rgb(*col); ctx.arc(x0 + 14, 1641, 15, 0, 2 * math.pi); ctx.fill()
        ctx.move_to(x0 + 44, 1657); ctx.set_source_rgb(1, 1, 1); ctx.show_text(name)
    if t < win_t:
        text(ctx, "Tipp in die Kommentare!", W / 2, 1770, 52, (1, 0.85, 0.3))
    else:
        a = min(1, (t - win_t) / 0.3)
        name, col = sim.COLORS[winner]
        s = 1 + 0.25 * max(0, 1 - (t - win_t) / 0.4)
        text(ctx, f"{name.upper()} GEWINNT!", W / 2, 1770, 92 * s, col, alpha=a)
    ff.stdin.write(bytes(surf.get_data()))
ff.stdin.close(); ff.wait()

# ---------- Ton ----------
SR = 44100
dur = N / FPS + 0.5
audio = np.zeros(int(SR * dur), np.float32)
scale = [0, 2, 4, 7, 9, 12, 14, 16, 19, 21, 24]   # Dur-Pentatonik


def tone(freq, length, decay, amp, harm=(1, 0.35, 0.12)):
    n = int(SR * length); tt = np.arange(n) / SR
    env = np.exp(-tt / decay) * np.minimum(1, tt / 0.004)
    y = sum(a * np.sin(2 * np.pi * freq * (h + 1) * tt) for h, a in enumerate(harm))
    return (y * env * amp).astype(np.float32)


def add(t, sig):
    i = int(t * SR); j = min(len(audio), i + len(sig))
    if i < len(audio):
        audio[i:j] += sig[: j - i]


melody_i = 0
last_t = -1
for e in bounces:
    if e["t"] - last_t < 0.045:          # zu dichte Treffer zusammenfassen
        continue
    last_t = e["t"]
    st = scale[(melody_i * 2 + (melody_i // 5)) % len(scale)]
    melody_i += 1
    base = 330 * 2 ** ((st - e["ring"] * 0.0) / 12)
    add(e["t"], tone(base, 0.5, 0.16, 0.22))
for e in pops:
    for k, st in enumerate((0, 7, 12)):
        add(e["t"] + k * 0.03, tone(660 * 2 ** ((st + e["ring"]) / 12), 1.2, 0.45, 0.13, (1, 0.2)))
    n = int(SR * 0.35); nz = np.random.default_rng(int(e["t"] * 100)).standard_normal(n).astype(np.float32)
    add(e["t"], nz * np.exp(-np.arange(n) / SR / 0.08) * 0.08)
for k, st in enumerate((0, 4, 7, 12, 16)):
    add(win_t + k * 0.08, tone(440 * 2 ** (st / 12), 2.5, 0.9, 0.12, (1, 0.3, 0.1)))
# Hall light
d = int(0.09 * SR)
wet = np.zeros_like(audio); wet[d:] = audio[:-d] * 0.25; wet[2 * d:] += audio[:-2 * d] * 0.12
audio = audio + wet
audio = audio / max(1e-6, np.abs(audio).max()) * 0.89
with wave.open("/tmp/sat/audio.wav", "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
    w.writeframes((audio * 32767).astype(np.int16).tobytes())
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", "/tmp/sat/video.mp4", "-i", "/tmp/sat/audio.wav",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", OUT], check=True)
print("fertig", OUT, f"{N / FPS:.1f}s", "Gewinner", sim.COLORS[winner][0], "Bounces", len(bounces), "Pops", len(pops))

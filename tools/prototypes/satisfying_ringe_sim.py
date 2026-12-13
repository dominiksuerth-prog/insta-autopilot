"""Satisfying-Simulation: 4 Kugeln in rotierenden Ringen mit Lücke. Wer entkommt zuerst allen Ringen?
Schritt 1: Simulation (deterministisch per Seed) -> Ereignisliste + Positionen pro Frame."""
import math, random, json, sys

W, H = 1080, 1920
CX, CY = W / 2, H / 2 + 60
FPS = 60
SUB = 8                       # Physik-Teilschritte pro Frame
G = 900.0                     # Schwerkraft px/s²
SPEED = 1150.0                # Ziel-Geschwindigkeit (Energie wird gehalten)
BALL_R = 18
COLORS = [("Rot", (1.0, 0.27, 0.33)), ("Blau", (0.25, 0.6, 1.0)),
          ("Grün", (0.25, 0.95, 0.5)), ("Gelb", (1.0, 0.84, 0.2))]


def make_rings(n=10):
    rings = []
    for i in range(n):
        R = 110 + i * 42
        rings.append({"R": R, "gap": math.radians(30 - i * 0.6),
                      "rot": (-math.pi / 2 if i == 0 else random.uniform(0, 2 * math.pi)),
                      "w": (0.9 + 0.12 * i) * (1 if i % 2 == 0 else -1),   # rad/s, abwechselnd
                      "alive": True, "pop_t": None})
    return rings


def angdiff(a, b):
    return (a - b + math.pi) % (2 * math.pi) - math.pi


def simulate(seed, max_s=40):
    random.seed(seed)
    rings = make_rings()
    balls = []
    for k in range(4):
        a = k * math.pi / 2 + 0.4
        balls.append({"x": CX + 35 * math.cos(a), "y": CY + 35 * math.sin(a),
                      "vx": SPEED * math.cos(a + 1.3), "vy": SPEED * math.sin(a + 1.3),
                      "level": 0, "free": False, "free_t": None})
    frames, events = [], []
    dt = 1 / FPS / SUB
    t = 0.0
    winner = None
    for f in range(int(max_s * FPS)):
        for _ in range(SUB):
            t += dt
            for r in rings:
                r["rot"] += r["w"] * dt
            for bi, b in enumerate(balls):
                b["vy"] += G * dt
                b["x"] += b["vx"] * dt
                b["y"] += b["vy"] * dt
                if b["free"]:
                    continue
                # innersten noch lebenden Ring außerhalb der Kugel finden
                for ri, r in enumerate(rings):
                    if not r["alive"] or ri < b["level"]:
                        continue
                    dx, dy = b["x"] - CX, b["y"] - CY
                    d = math.hypot(dx, dy)
                    if d + BALL_R >= r["R"]:
                        ang = math.atan2(dy, dx)
                        in_gap = abs(angdiff(ang, r["rot"])) < r["gap"] / 2
                        if in_gap and d > r["R"] - BALL_R * 0.2:
                            # durchgebrochen: Ring zerplatzt
                            r["alive"] = False
                            r["pop_t"] = t
                            b["level"] = ri + 1
                            events.append({"t": t, "type": "pop", "ring": ri, "ball": bi})
                        elif not in_gap:
                            nx, ny = dx / d, dy / d
                            vn = b["vx"] * nx + b["vy"] * ny
                            if vn > 0:
                                b["vx"] -= 2 * vn * nx
                                b["vy"] -= 2 * vn * ny
                                b["x"] = CX + nx * (r["R"] - BALL_R - 0.5)
                                b["y"] = CY + ny * (r["R"] - BALL_R - 0.5)
                                # Energie halten + leichte Zufälligkeit gegen Endlosschleifen
                                sp = math.hypot(b["vx"], b["vy"]) or 1
                                k = SPEED / sp
                                b["vx"] *= k; b["vy"] *= k
                                th = random.uniform(-0.08, 0.08)
                                c, s = math.cos(th), math.sin(th)
                                b["vx"], b["vy"] = b["vx"] * c - b["vy"] * s, b["vx"] * s + b["vy"] * c
                                events.append({"t": t, "type": "bounce", "ring": ri, "ball": bi})
                    break
                if all(not r["alive"] for r in rings[b["level"]:]) and b["level"] >= len(rings) and not b["free"]:
                    b["free"] = True; b["free_t"] = t
                    if winner is None:
                        winner = bi
                        events.append({"t": t, "type": "win", "ball": bi})
            # Kugel-Kugel-Stöße
            for i in range(4):
                for j in range(i + 1, 4):
                    a, c = balls[i], balls[j]
                    if a["free"] or c["free"]:
                        continue
                    dx, dy = c["x"] - a["x"], c["y"] - a["y"]
                    d = math.hypot(dx, dy)
                    if 0 < d < 2 * BALL_R:
                        nx, ny = dx / d, dy / d
                        rv = (c["vx"] - a["vx"]) * nx + (c["vy"] - a["vy"]) * ny
                        if rv < 0:
                            a["vx"] += rv * nx; a["vy"] += rv * ny
                            c["vx"] -= rv * nx; c["vy"] -= rv * ny
                            events.append({"t": t, "type": "clack", "ball": i})
                        ov = 2 * BALL_R - d
                        a["x"] -= nx * ov / 2; a["y"] -= ny * ov / 2
                        c["x"] += nx * ov / 2; c["y"] += ny * ov / 2
        frames.append({"balls": [(b["x"], b["y"], b["level"], b["free"]) for b in balls],
                       "rings": [(r["rot"], r["alive"]) for r in rings]})
        if winner is not None and t > balls[winner]["free_t"] + 3.0:
            break
    return frames, events, winner


if __name__ == "__main__":
    # Seed suchen: Gewinner zwischen 18 und 32 s, spannend (mind. 2 Farben mit vielen Ringen)
    best = None
    for seed in range(1, 600):
        fr, ev, w = simulate(seed)
        if w is None:
            continue
        tw = [e["t"] for e in ev if e["type"] == "win"][0]
        pops = [e for e in ev if e["type"] == "pop"]
        others = {e["ball"] for e in pops}
        ts = [0] + [e["t"] for e in pops]
        diffs = [b - a for a, b in zip(ts, ts[1:])]
        if 20 <= tw <= 30 and len(others) >= 3 and min(diffs) >= 1.4 and max(diffs) <= 6.5:
            print("seed", seed, "Gewinner", COLORS[w][0], f"{tw:.1f}s", "Pops", [(round(e['t'], 1), COLORS[e['ball']][0]) for e in pops])
            best = seed
            break
    json.dump({"seed": best}, open("/tmp/sat/seed.json", "w"))

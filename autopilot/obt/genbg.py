"""Berechnete Hintergründe für @onebetterthought (statt wiederkehrender Bilder).

Jeder Hintergrund wird aus einem Zufallswert erzeugt und sieht dadurch nie zweimal gleich aus.
Gerechnet wird in 1/4-Auflösung und weich hochskaliert (ruhig, filmisch, schnell).
Stile: smoke (Rauch), rain (Regen auf Glas vor Lichtern), dust (Staub im Lichtstrahl), ocean (Meer bei Nacht).
Rückgabe pro Bild: float32 (H, W), 0–255, Graustufen – Korn/Vignette/Kontrast macht render.py.
"""
import cv2
import numpy as np

W, H = 1080, 1920
LW, LH = 270, 480
STYLES = ["smoke", "rain", "dust", "ocean"]


def _noise(rng, cells, size):
    """Weiches Rauschen: grobes Zufallsgitter, kubisch hochskaliert."""
    g = rng.random((cells[1], cells[0])).astype(np.float32)
    return cv2.resize(g, size, interpolation=cv2.INTER_CUBIC)


def _up(img):
    img = cv2.GaussianBlur(img, (0, 0), 0.8)
    return cv2.resize(img, (W, H), interpolation=cv2.INTER_CUBIC)


class Smoke:
    def __init__(self, seed):
        rng = np.random.default_rng(seed)
        self.big = (LW * 2, LH * 2)
        self.f = [(_noise(rng, (c, int(c * 1.8)), self.big), a) for c, a in ((5, 0.5), (11, 0.3), (26, 0.2))]
        self.wx = _noise(rng, (6, 10), self.big) - 0.5
        self.wy = _noise(rng, (6, 10), self.big) - 0.5
        self.gx, self.gy = np.meshgrid(np.arange(LW, dtype=np.float32), np.arange(LH, dtype=np.float32))
        self.dir = float(rng.choice([-1, 1]))
        self.light = rng.uniform(0.3, 0.7)

    def __call__(self, t):
        acc = np.zeros((LH, LW), np.float32)
        for k, (f, a) in enumerate(self.f):
            sp = 6 + 5 * k
            wx = cv2.remap(self.wx, self.gx + np.float32(LW * 0.5), self.gy + np.float32(LH * 0.5 - t * 3), cv2.INTER_LINEAR)
            wy = cv2.remap(self.wy, self.gx + np.float32(LW * 0.5 + t * 2), self.gy + np.float32(LH * 0.5), cv2.INTER_LINEAR)
            mx = self.gx + LW * 0.5 + self.dir * t * sp * 0.4 + wx * 80
            my = self.gy + LH * 0.5 + t * sp + wy * 80        # Rauch steigt: Feld wandert nach unten
            acc += cv2.remap(f, mx.astype(np.float32), my.astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT) * a
        s = np.clip((acc - 0.38) * 2.6, 0, 1) ** 1.5
        side = np.linspace(1.0, 0.35, LW, dtype=np.float32)[None, :] if self.dir > 0 else \
            np.linspace(0.35, 1.0, LW, dtype=np.float32)[None, :]
        vert = np.linspace(0.6, 1.0, LH, dtype=np.float32)[:, None] ** 1.5
        s = cv2.GaussianBlur(s, (0, 0), 1.3)
        return _up(8 + s * 190 * side * vert * (0.8 + 0.4 * self.light))


class Rain:
    def __init__(self, seed):
        rng = np.random.default_rng(seed)
        self.rng = rng
        n = 26
        self.bokeh = [(rng.uniform(0, LW), rng.uniform(LH * 0.2, LH * 0.95), rng.uniform(6, 22), rng.uniform(40, 130),
                       rng.uniform(-0.6, 0.6)) for _ in range(n)]
        self.static = [(rng.uniform(0, LW), rng.uniform(0, LH), rng.uniform(0.6, 1.8)) for _ in range(160)]
        self.slide = [(rng.uniform(0, LW), rng.uniform(-LH, LH), rng.uniform(25, 80), rng.uniform(1.4, 2.6),
                       rng.uniform(0, 6)) for _ in range(14)]

    def __call__(self, t):
        bg = np.full((LH, LW), 6, np.float32)
        for x, y, r, b, vx in self.bokeh:
            cv2.circle(bg, (int(x + vx * t * 4) % LW, int(y)), int(r), float(b), -1, cv2.LINE_AA)
        bg = cv2.GaussianBlur(bg, (0, 0), 5)
        glass = np.zeros((LH, LW), np.float32)
        for x, y, r in self.static:
            cv2.circle(glass, (int(x), int(y)), max(1, int(r)), 110.0, -1, cv2.LINE_AA)
        for x, y0, v, r, d in self.slide:
            if t < d:
                y = y0
            else:
                y = (y0 + (t - d) * v) % (LH * 1.3) - LH * 0.15
            cv2.line(glass, (int(x), int(y - 40)), (int(x), int(y)), 45.0, max(1, int(r * 0.6)), cv2.LINE_AA)
            cv2.circle(glass, (int(x), int(y)), int(r) + 1, 190.0, -1, cv2.LINE_AA)
        glass = cv2.GaussianBlur(glass, (0, 0), 0.7)
        return _up(bg * 0.9 + glass * (0.55 + bg / 160))


class Dust:
    def __init__(self, seed):
        rng = np.random.default_rng(seed)
        n = 420
        self.p = np.stack([rng.uniform(0, LW, n), rng.uniform(0, LH, n)], 1).astype(np.float32)
        self.v = rng.normal(0, 1, (n, 2)).astype(np.float32) * [2.5, 1.5] + [0, -1.2]
        self.z = rng.uniform(0.3, 1.0, n).astype(np.float32)
        self.ph = rng.uniform(0, 6.28, n)
        ang = rng.uniform(0.35, 0.65) * (1 if rng.random() < 0.5 else -1)
        gx, gy = np.meshgrid(np.arange(LW, dtype=np.float32), np.arange(LH, dtype=np.float32))
        cx = LW * (0.5 + rng.uniform(-0.15, 0.15))
        d = (gx - cx) * np.cos(ang) - gy * np.sin(ang) * 0.35
        width = LW * rng.uniform(0.18, 0.28) * (0.6 + gy / LH)
        self.beam = np.exp(-(d / width) ** 2).astype(np.float32) * np.linspace(1.0, 0.45, LH, dtype=np.float32)[:, None]

    def __call__(self, t):
        img = 5 + self.beam * 55
        pos = self.p + self.v * t + np.stack([np.sin(t * 0.7 + self.ph) * 3, np.cos(t * 0.5 + self.ph) * 2], 1)
        pos[:, 0] %= LW; pos[:, 1] %= LH
        layer = np.zeros((LH, LW), np.float32)
        xi, yi = pos[:, 0].astype(int), pos[:, 1].astype(int)
        lit = self.beam[yi, xi]
        np.add.at(layer, (yi, xi), (40 + 215 * lit) * self.z)
        fine = cv2.GaussianBlur(layer, (0, 0), 0.6)
        soft = cv2.GaussianBlur(layer, (0, 0), 1.6) * 4
        return _up(img + fine * 1.6 + soft * 0.8)


class Ocean:
    """Meer bei Nacht: Horizont, Mondlicht-Bahn, glitzernde Wellen."""

    def __init__(self, seed):
        rng = np.random.default_rng(seed)
        self.hor = rng.uniform(0.54, 0.6) * LH   # Mond unter dem Text (Text sitzt bei ~30 %)
        self.mx = rng.uniform(0.3, 0.7) * LW
        gx, gy = np.meshgrid(np.arange(LW, dtype=np.float32), np.arange(LH, dtype=np.float32))
        self.gx, self.gy = gx, gy
        dy = np.maximum(gy - self.hor, 0.5)
        self.z = (40.0 / dy).astype(np.float32)                     # Tiefe: klein = nah
        self.waves = [(rng.uniform(0.6, 1.4), rng.uniform(-0.6, 0.6), rng.uniform(0.6, 1.3), rng.uniform(0, 6.28))
                      for _ in range(6)]
        sky = np.clip(1 - np.abs(gy - self.hor) / (LH * 0.35), 0, 1) ** 2 * 45 + 6
        self.sky = np.where(gy < self.hor, sky, 0).astype(np.float32)
        my = self.hor - LH * 0.09
        d = np.hypot(gx - self.mx, gy - my)
        self.moon = (np.clip(9 - d, 0, 1) * 200 + np.exp(-(d / 30) ** 2) * 40).astype(np.float32)
        self.path = np.exp(-((gx - self.mx) / (LW * 0.03 + (gy - self.hor).clip(0) * 0.3)) ** 2).astype(np.float32)

    def __call__(self, t):
        u = self.gx / (1 + self.z) * 0.18
        v = (self.gy - self.hor).clip(0) ** 0.5 * 2.2
        h = np.zeros((LH, LW), np.float32)
        for fx, fy, sp, ph in self.waves:
            h += np.sin(u * fx * 3 + v * (fy + 1.6) * 3 - t * sp * 1.6 + ph)
        glint = np.clip(h / 4, 0, 1) ** 4
        water = (8 + 18 * np.clip(h / 6 + 0.5, 0, 1)) * (self.gy > self.hor) * 0.6
        img = self.sky + self.moon + water + glint * (10 + 330 * self.path) * (self.gy > self.hor)
        img[np.abs(self.gy - self.hor) < 0.8] += 30
        return _up(img.astype(np.float32))


KINDS = {"smoke": Smoke, "rain": Rain, "dust": Dust, "ocean": Ocean}


def make(style, seed):
    return KINDS[style](seed)


def pick(seed):
    """Stil für ein Reel – reihum, damit aufeinanderfolgende Reels verschieden aussehen."""
    return STYLES[int(seed) % len(STYLES)]

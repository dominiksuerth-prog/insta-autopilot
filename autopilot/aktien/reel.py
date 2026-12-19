"""Reel-Werkstatt: Instagram-Videos (9:16, 1080x1920, 30 fps) in festen Formaten.

Formate (FORMATS):
  jahre   – Jahre einer Aktie/eines Index nacheinander uebereinander, aktuelles Jahr zuletzt in Gelb
  duell   – 2–3 Kurse laufen gegeneinander, am Ende "10.000 € wurden zu ..."
  mythos  – Boersenweisheit Jahr fuer Jahr geprueft (Sell in May, Dezember, Januar-Effekt, Minus-Jahre)
  fonds   – groesste Neukaeufe der Hedgefonds im letzten 13F-Quartal

Gemeinsamer Look: Stage (Hintergrund, Kopf, Story-Balken, Fuss). Jedes Format liefert prepare/total/draw/caption.
Gleiche Bausteine im Video, in der Sofort-Vorschau (ein Standbild) und spaeter im Autopilot auf GitHub.
Braucht matplotlib + imageio-ffmpeg; beides wird erst beim Rendern importiert.
"""
import io
import math
import os
import re
import subprocess
import threading
import time
from datetime import datetime

import numpy as np

from .config import INSTANCE_DIR, FONT_DIR

REEL_DIR = os.path.join(INSTANCE_DIR, "reels")
MUSIC_DIR = os.path.join(INSTANCE_DIR, "reel_musik")
FPS, W, H = 30, 1080, 1920
BG = np.array([7, 8, 13]) / 255
WHITE, DIM, INK = "#ffffff", "#7d8597", "#0b0b10"
UP, DOWN = "#00f5a0", "#ff3d68"
CUR_COL = "#ffd60a"
CLEAN_BG, CLEAN_DIM, CLEAN_LINE = "#0c0c0e", "#6e6e78", "#2a2a30"
YEAR_COL = ["#00e5ff", "#b388ff", "#ff4ecd", "#7cff4f", "#ff9f1c", "#4d9fff", "#ff6b6b"]
DUEL_COL = ["#00e5ff", "#ff4ecd", CUR_COL]
MAX_YEARS = 7

JOB = {"running": False, "progress": 0.0, "msg": "", "file": None, "ticker": None, "error": None}

_CORP = re.compile(r"[,.]?\s+(Inc\.?|Incorporated|Corporation|Corp\.?|Company|Co\.?|Ltd\.?|plc|PLC|N\.V\.|S\.A\.|SE|AG|"
                   r"Holdings?|Group|Class [A-C]|\(The\)|& Co\.?|Com|Cl [A-C]|Del|New)$", re.I)

clamp = lambda u: min(max(u, 0.0), 1.0)
ease = lambda u: 1 - (1 - clamp(u)) ** 3


def back(u):
    """Ueberschwingen fuer 'Pop'-Effekte."""
    u = clamp(u)
    c = 1.9
    return 1 + (c + 1) * (u - 1) ** 3 + c * (u - 1) ** 2


def short_name(name: str) -> str:
    """'NVIDIA Corporation' -> 'NVIDIA', 'Alphabet Inc. Class A' -> 'Alphabet', 'S&P 500 (Kursindex)' -> 'S&P 500'."""
    n = (name or "").split(" (")[0].strip()
    for _ in range(4):
        m = _CORP.sub("", n).strip(" ,.")
        if m == n:
            break
        n = m
    return n


def pct(v, dec=1):
    return f"{v:+.{dec}f}%".replace(".", ",").replace("-", "−")


def euro(v):
    return f"{v:,.0f} €".replace(",", ".")


def is_stock(sym: str) -> bool:
    s = (sym or "").upper()
    return bool(s) and not s.startswith("^") and "=" not in s


def missing_packages() -> list:
    out = []
    try:
        import matplotlib  # noqa: F401
    except ImportError:
        out.append("matplotlib")
    if not _ffmpeg():
        out.append("imageio-ffmpeg")
    return out


def _ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        import shutil
        return shutil.which("ffmpeg")


def positions():
    """Kuerzel deiner echten Positionen – im Autopiloten aus dem GitHub-Secret AKTIEN_POSITIONEN
    (kommagetrennt, z. B. "NVDA,SAP.DE"). Nicht gesetzt -> None (dann neutraler Hinweis)."""
    raw = os.getenv("AKTIEN_POSITIONEN")
    if raw is None or not raw.strip():
        return None
    if raw.strip() == "-":
        return set()
    return {t.strip().upper() for t in raw.split(",") if t.strip()}


def disclosure(shown: list) -> str:
    stocks = [s for s in dict.fromkeys(shown) if is_stock(s)]
    if not stocks:
        return ""
    mine = positions()
    if mine is None:
        return "Transparenz: Ich kann in gezeigten Aktien investiert sein."
    held = [s for s in stocks if s.upper() in mine]
    if held:
        return f"Transparenz: Ich halte selbst {', '.join(held)}."
    return "Transparenz: Ich halte keine der gezeigten Aktien."


# ======================================================================= Zeichenflaeche

# Instagram legt unten Caption/Name/Ton und rechts die Knöpfe über das Video. Alles Wichtige muss darüber liegen.
# Ursprüngliches Layout (y von unten) -> neues Layout: Ergebnisblock und Grafik rücken nach oben, Titel bleibt.
SAFE_X = [0.0, 0.022, 0.09, 0.15, 0.185, 0.295, 0.375, 0.725, 0.78, 1.0]
SAFE_Y = [0.19, 0.20, 0.232, 0.283, 0.315, 0.415, 0.485, 0.735, 0.785, 1.0]


def safe_y(y):
    return float(np.interp(y, SAFE_X, SAFE_Y))


class Stage:
    """Eine Figure fuer alle Bilder eines Videos; Hintergrund je Akzentfarbe nur einmal gerechnet."""

    def __init__(self, safe=True):
        self.safe = safe            # False für Titelbilder (Raster): dort legt Instagram nichts darüber
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import matplotlib.patheffects as pe
        from matplotlib.font_manager import FontProperties
        self.mpl, self.plt, self.pe = matplotlib, plt, pe
        F = lambda n: FontProperties(fname=os.path.join(FONT_DIR, n + ".ttf"))
        self.ANTON, self.GROT, self.GROT_M = F("anton-latin-400-normal"), F("space-grotesk-latin-700-normal"), \
            F("space-grotesk-latin-500-normal")
        self.MONO, self.MONO_M = F("jetbrains-mono-latin-700-normal"), F("jetbrains-mono-latin-500-normal")
        yy, xx = np.mgrid[0:H, 0:W]
        grain = np.random.default_rng(7).normal(0, 1, (H, W, 1)) * 0.012
        vign = np.clip(1 - (((xx - W / 2) / (W * 0.9)) ** 2 + ((yy - H / 2) / (H * 0.75)) ** 2), 0, 1)[..., None]
        self.glow_map = np.exp(-(((xx - W * 0.55) / (W * 0.55)) ** 2 + ((yy - H * 0.47) / (H * 0.22)) ** 2))[..., None]
        glow_top = np.exp(-(((xx - W * 0.1) / (W * 0.6)) ** 2 + ((yy - H * 0.08) / (H * 0.12)) ** 2))[..., None]
        self.base = BG * (0.55 + 0.45 * vign) + glow_top * self.rgb("#5b3dff") * 0.10 + grain
        self.bg_cache, self.logo_cache, self.font_cache = {}, {}, {}
        self.fig = plt.figure(figsize=(W / 100, H / 100), dpi=100)
        _add = self.fig.add_axes
        self._add_raw = _add

        def add_axes(rect, *a, **k):          # Achsen (Grafik, Logos) in die sichtbare Zone verschieben
            if self.safe and isinstance(rect, (list, tuple)) and len(rect) == 4:
                y0, y1 = safe_y(rect[1]), safe_y(rect[1] + rect[3])
                rect = [rect[0], y0, rect[2], y1 - y0]
            return _add(rect, *a, **k)
        self.fig.add_axes = add_axes

    @staticmethod
    def rgb(h):
        return np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)]) / 255

    def begin(self, accent, strength=1.0):
        self.fig.clf()
        key = (accent, round(strength, 2))
        if key not in self.bg_cache:
            self.bg_cache[key] = (np.clip(self.base + self.glow_map * self.rgb(accent) * 0.20 * strength, 0, 1) * 255).astype(np.uint8)
        self.fig.figimage(self.bg_cache[key], 0, 0, zorder=-10)

    @staticmethod
    def safe_x(x, y, ha):
        """Rechts unten liegen Instagrams Knöpfe (Like, Kommentar, Teilen) – rechtsbündiges dort etwas nach innen."""
        return min(x, 0.85) if ha == "right" and y < 0.56 else x

    def text(self, x, y, s, fp, size, color=WHITE, **kw):
        if not self.safe:
            return self.fig.text(x, y, s, fontproperties=fp, fontsize=size, color=color, **kw)
        y = safe_y(y)
        return self.fig.text(self.safe_x(x, y, kw.get("ha")), y, s, fontproperties=fp, fontsize=size, color=color, **kw)

    def countdown(self, tt, t0, t1, label="SCHÄTZ MAL!"):
        """Schätz-Pause: 3 – 2 – 1 groß in der Grafik-Fläche, bevor die Daten laufen (hält Zuschauer, bringt Kommentare)."""
        if not (t0 <= tt < t1):
            return
        step = (t1 - t0) / 3
        k = int((tt - t0) / step)
        u = (tt - t0 - k * step) / step
        a = clamp(min(u / 0.15, (1 - u) / 0.2, 1.0))
        self.text(0.5, 0.60, label, self.ANTON, 46, CUR_COL, ha="center", va="center", alpha=clamp((tt - t0) / 0.2))
        self.text(0.5, 0.445, str(3 - k), self.ANTON, 240 * (0.85 + 0.25 * back(min(1, u / 0.35))), CUR_COL,
                  ha="center", va="center", alpha=a)

    # ------------------------------------------------------------ ruhiger Look (seit 12/2026)
    # Absolute Bildkoordinaten (keine Safe-Zone-Umrechnung): alles liegt zwischen y 0.26 und 0.93, x 0.07–0.86.

    def clean_begin(self):
        self.fig.clf()
        if not hasattr(self, "_flat"):
            g = np.random.default_rng(3).normal(0, 1, (H, W, 1)) * 0.006
            self._flat = (np.clip(np.ones((H, W, 3)) * self.rgb(CLEAN_BG) + g, 0, 1) * 255).astype(np.uint8)
        self.fig.figimage(self._flat, 0, 0, zorder=-10)
        if not hasattr(self, "I8"):
            from matplotlib.font_manager import FontProperties
            F = lambda n: FontProperties(fname=os.path.join(FONT_DIR, n + ".ttf"))
            self.I8, self.I6, self.I5 = F("inter-latin-800-normal"), F("inter-latin-600-normal"), F("inter-latin-500-normal")

    def neon_begin(self, accent, center=(0.47, 0.58), strength=1.0):
        """Ruhiger Grund + weiches Leuchten in der Akzentfarbe hinter der Grafik (Neon, aber dezent)."""
        self.clean_begin()
        key = ("neon", accent, round(strength, 2))
        if key not in self.bg_cache:
            yy, xx = np.mgrid[0:H, 0:W]
            cy = (1 - center[1]) * H
            g = np.exp(-(((xx - W * center[0]) / (W * 0.55)) ** 2 + ((yy - cy) / (H * 0.17)) ** 2))[..., None]
            base = self._flat.astype(float) / 255
            self.bg_cache[key] = (np.clip(base + g * self.rgb(accent) * 0.16 * strength, 0, 1) * 255).astype(np.uint8)
        self.fig.images.clear()
        self.fig.figimage(self.bg_cache[key], 0, 0, zorder=-10)

    def round_logo(self, img, cx, cy, r, ring=None):
        """Firmenlogo in einem weißen Kreis (wie in Broker-Apps)."""
        h = 2 * r * W / H
        ax = self._add_raw([cx - r, cy - h / 2, 2 * r, h])
        ax.axis("off"); ax.set_xlim(0, 1); ax.set_ylim(0, 1)
        circ = self.mpl.patches.Circle((0.5, 0.5), 0.5, transform=ax.transAxes, fc="#ffffff", ec=ring or "none",
                                       lw=3 if ring else 0)
        ax.add_patch(circ)
        ins = ax.inset_axes([0.17, 0.17, 0.66, 0.66])
        ins.axis("off")
        ins.imshow(img, interpolation="lanczos")
        ins.set_aspect("equal")

    def ctext(self, x, y, s, fp, size, color=WHITE, **kw):
        return self.fig.text(x, y, s, fontproperties=fp, fontsize=size, color=color, **kw)

    def headline(self, accent_lines, white_line="", meta="", accent=None):
        """Schlagzeile: 1–2 Zeilen farbig, darunter eine weiße Zeile; kleine graue Zeile für den Kontext."""
        accent = accent or CUR_COL
        if isinstance(accent_lines, str):
            accent_lines = [accent_lines]
        rows = [(t, accent) for t in accent_lines] + ([(white_line, WHITE)] if white_line else [])
        base = 96 if len(rows) <= 2 else 78
        size = min(self.fit(t, self.I8, base, 0.86) for t, _ in rows)
        lh = size * 1.3 / H
        y = 0.865
        for k, (t, c) in enumerate(rows):
            self.ctext(0.07, y - k * lh, t, self.I8, size, c)
        y -= (len(rows) - 1) * lh
        if meta:
            self.ctext(0.07, y - 0.042, meta, self.I5, 25, CLEAN_DIM)

    def _w(self, txt, fp, size):
        r = self.fig.canvas.get_renderer()
        t = self.ctext(0, 0, txt, fp, size, "none")
        w = t.get_window_extent(r).width / W
        t.remove()
        return w

    def subtitle(self, text, y=0.295, hl=None, alpha=1.0, accent=None, size=30):
        """Ein Satz in einem dunklen Kasten unter der Grafik (wie Untertitel); `hl` = farbig hervorgehobener Teil."""
        if alpha <= 0 or not text:
            return
        parts = [(text, WHITE)]
        if hl and hl in text:
            pre, post = text.split(hl, 1)
            parts = [(pre, WHITE), (hl, accent or CUR_COL), (post, WHITE)]
        ws = [self._w(t.replace(" ", "\u00a0"), self.I6, size) for t, _ in parts]
        tw = sum(ws)
        x = 0.5 - tw / 2
        hgt = size * 2.1 / H
        self.fig.add_artist(self.mpl.patches.FancyBboxPatch(
            (x - 0.03, y - hgt / 2), tw + 0.06, hgt, boxstyle="round,pad=0,rounding_size=0.012",
            transform=self.fig.transFigure, fc="#18181c", ec="none", alpha=alpha))
        for (t, c), w in zip(parts, ws):
            self.ctext(x, y, t.replace(" ", "\u00a0"), self.I6, size, c, va="center", alpha=alpha)
            x += w

    def clean_axes(self, rect=(0.07, 0.47, 0.80, 0.25)):
        ax = self._add_raw(list(rect))
        ax.set_facecolor("none")
        for sp in ax.spines.values():
            sp.set_visible(False)
        ax.set_xticks([]); ax.set_yticks([])
        return ax

    def clean_footer(self, handle, note=""):
        if handle:
            self.ctext(0.07, 0.245, handle, self.I6, 22, CLEAN_DIM)
        self.ctext(0.07, 0.224, note or "Daten: Yahoo Finance · keine Anlageberatung", self.I5, 17, "#4c4c55")

    def pill(self, x, y, s, fg, bg, size, fp=None, alpha=1.0, ha="left", pad=0.45, va="center"):
        if self.safe:
            y = safe_y(y)
            x = self.safe_x(x, y, ha)
        self.fig.text(x, y, s, color=fg, fontproperties=fp or self.MONO, fontsize=size, ha=ha, va=va, alpha=alpha,
                      bbox=dict(boxstyle=f"round,pad={pad},rounding_size=0.8", fc=bg, ec="none", alpha=alpha))

    def fit(self, s, fp, size, max_w, min_size=40):
        """Schriftgroesse, bei der s hoechstens max_w (Anteil der Breite) breit ist."""
        key = (s, id(fp), size, round(max_w, 3))
        if key not in self.font_cache:
            t = self.fig.text(0, 0.5, s, fontproperties=fp, fontsize=size)
            self.fig.canvas.draw()
            w = t.get_window_extent().width
            t.remove()
            self.font_cache[key] = size if w <= max_w * W else max(min_size, size * max_w * W / w)
        return self.font_cache[key]

    def logo(self, ticker):
        if ticker in self.logo_cache:
            return self.logo_cache[ticker]
        img = None
        try:
            from . import logos
            p = logos.cached(ticker) or logos.fetch(ticker)
            if p:
                img = self.plt.imread(p)
                if img.ndim == 3 and img.shape[2] == 3:
                    img = np.dstack([img, np.ones(img.shape[:2])])
        except Exception:
            img = None
        self.logo_cache[ticker] = img
        return img

    def logo_tile(self, img, rect, pad=0.14):
        ax = self.fig.add_axes(rect)
        ax.axis("off")
        ax.add_patch(self.mpl.patches.FancyBboxPatch((0.02, 0.02), 0.96, 0.96, boxstyle="round,pad=0,rounding_size=0.18",
                                                     transform=ax.transAxes, fc="#ffffff14", ec="#ffffff30", lw=2))
        ins = ax.inset_axes([pad, pad, 1 - 2 * pad, 1 - 2 * pad])
        ins.axis("off")
        ins.imshow(img, interpolation="lanczos")
        ins.set_aspect("equal")

    def story(self, segments, tt):
        """segments: [(start, dauer, farbe)] – Fortschrittsbalken wie bei Instagram-Stories."""
        if not getattr(self, "show_story", False):    # seit 12/2026 aus: Instagram zeigt eigene Leiste, weniger Ballast
            return
        wseg, gap = 0.9 / len(segments), 0.008
        for k, (st, du, col) in enumerate(segments):
            ax = self.fig.add_axes([0.05 + k * wseg + gap / 2, 0.972, wseg - gap, 0.004])
            ax.axis("off"); ax.set_xlim(0, 1); ax.set_ylim(0, 1)
            ax.barh(0.5, 1, height=1, color="#ffffff", alpha=0.18)
            f = clamp((tt - st) / du)
            if f > 0:
                ax.barh(0.5, f, height=1, color=col, alpha=0.95)

    def header(self, tag, title_lines, tt, question="", logo=None, title_size=150):
        """Kleines Etikett, grosser Titel (1–2 Zeilen, ggf. mit Logo), Frage als gelber Sticker."""
        x0 = 0.06 + (0.19 if logo is not None else 0)
        if logo is not None:
            self.logo_tile(logo, [0.06, 0.822, 0.16, 0.09])
        n = min(len(title_lines), 3)
        base = {1: title_size, 2: 110, 3: 84}[n]
        size = min(self.fit(ln, self.ANTON, base, 0.94 - x0) for ln in title_lines[:3])
        lh = size * 1.39 / H                       # Zeilenhoehe als Anteil der Bildhoehe (Punkt -> Pixel)
        y0 = 0.912 - 0.78 * lh
        ys = [y0]
        for ln in title_lines[1:n]:                # Zeile mit Umlaut: etwas mehr Abstand, sonst kleben die Punkte oben an
            ys.append(ys[-1] - lh * (1.08 if any(c in ln for c in "ÄÖÜ") else 0.98))
        qy = ys[-1] - 0.048
        for ln, y in zip(title_lines[:3], ys):
            self.text(x0, y, ln, self.ANTON, size)
        if question:                               # Hook als zweite Zeile in Gelb – kein Kasten (weniger Elemente)
            qs = min(self.fit(question, self.ANTON, 84, 0.94 - x0), size * 0.8)
            self.text(x0, ys[-1] - max(lh * 0.62, qs * 1.25 / H), question, self.ANTON, qs, CUR_COL, alpha=min(1, clamp((tt + 0.1) / 0.15)))

    def footer(self, handle, source="Daten: Yahoo Finance"):
        if handle:
            self.text(0.065, 0.022, handle, self.GROT, 26, alpha=0.85)
        self.text(0.935, 0.0, f"{source} · keine Anlageberatung", self.GROT_M, 17, DIM, ha="right", alpha=0.8)

    def chart_axes(self, rect=(0.14, 0.375, 0.73, 0.35)):
        ax = self.fig.add_axes(list(rect))
        ax.set_facecolor("none")
        for sp in ax.spines.values():
            sp.set_visible(False)
        ax.tick_params(colors=DIM, length=0, pad=8)
        ax.grid(axis="y", color="#ffffff", alpha=0.07, lw=1.5, ls=(0, (2, 4)))
        return ax

    def style_ticks(self, ax, size=21):
        for lab in ax.get_xticklabels() + ax.get_yticklabels():
            lab.set_fontproperties(self.MONO_M)
            lab.set_fontsize(size)

    def glow(self, col, lw):
        pe = self.pe
        return [pe.Stroke(linewidth=lw * 4.5, foreground=col, alpha=0.08),
                pe.Stroke(linewidth=lw * 2.4, foreground=col, alpha=0.18), pe.Normal()]

    def rgb_frame(self):
        self.fig.canvas.draw()
        return np.asarray(self.fig.canvas.buffer_rgba())[:, :, :3]

    def close(self):
        self.plt.close(self.fig)


def wrap(s: str, width: int = 14, lines: int = 2) -> list:
    """Titel auf hoechstens zwei Zeilen umbrechen (an Wortgrenzen)."""
    words, out, cur = s.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > width and len(out) < lines - 1:
            out.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    out.append(cur)
    return out


class Smooth:
    """Achsengrenzen gleiten weich nach (im Video); in der Vorschau springen sie sofort ans Ziel."""

    def __init__(self, lo, hi):
        self.lo, self.hi = lo, hi

    def to(self, lo, hi, snap):
        k = 1.0 if snap else 0.14
        self.lo += (lo - self.lo) * k
        self.hi += (hi - self.hi) * k
        return self.lo, self.hi


# ======================================================================= Format: Jahre

def headline(final: dict, years: list, readable: bool = False) -> str:
    h = _headline(final, years)
    if not readable:
        return h
    return (h.capitalize().replace("jahre", "Jahre").replace("jahren", "Jahren").replace(" jahr ", " Jahr ")
            .replace("Platz", "Platz"))


def _headline(final: dict, years: list) -> str:
    cur, prev = years[-1], years[:-1]
    c = final[cur]

    def since(better):
        for y in reversed(prev):
            if not better(final[y]):
                return y
    n = len(years)
    if all(final[y] > c for y in prev):
        return f"SCHWÄCHSTES DER LETZTEN {n} JAHRE"
    if all(final[y] < c for y in prev):
        return f"BESTES DER LETZTEN {n} JAHRE"
    if len(prev) >= 2 and final[prev[-1]] > c and final[prev[-2]] > c:
        return f"SCHWÄCHSTES JAHR SEIT {since(lambda v: v > c)}"
    if len(prev) >= 2 and final[prev[-1]] < c and final[prev[-2]] < c:
        return f"BESTES JAHR SEIT {since(lambda v: v < c)}"
    rank = sorted(years, key=lambda y: final[y], reverse=True).index(cur) + 1
    return f"PLATZ {rank} VON {n} JAHREN"


def build_data(symbol: str, years: list, eur: bool = False) -> dict:
    """Jahres-Format: Linien je Jahr (Tag im Jahr, % seit Jahresanfang). Nur Jahre mit Vorjahresschluss."""
    from . import indices
    r = indices.seasonal(symbol, eur)
    if not r:
        raise ValueError(f"Keine Kurse für {symbol}")
    partial_first = {t["year"] for t in r["table"] if t["partial"] and not t["to_date"]}
    ok = [y for y in sorted(set(years)) if y in r["lines"] and y not in partial_first]
    if len(ok) < 2:
        raise ValueError("Mindestens zwei Jahre mit Kursen nötig")
    ok = ok[-MAX_YEARS:]
    series = {}
    for y in ok:
        pts = r["lines"][y]
        doy = np.array([(datetime.strptime(p["time"], "%Y-%m-%d") - datetime(2000, 1, 1)).days for p in pts])
        vals = np.array([p["value"] for p in pts])
        series[y] = (np.concatenate([[0], doy]), np.concatenate([[0.0], vals]))
    last_date = indices.close(symbol, eur).index[-1] if ok[-1] == r["cur_year"] else None
    return {"format": "jahre", "symbol": symbol, "name": r["name"], "years": ok, "series": series,
            "final": {y: float(series[y][1][-1]) for y in ok}, "cur_running": ok[-1] == r["cur_year"],
            "last_date": last_date, "eur": eur}


class Jahre:
    key, label = "jahre", "📅 Jahre übereinander"
    hint = "Die Jahre einer Aktie bauen sich nacheinander auf, das letzte zuletzt in Gelb – mit Pointe am Ende."
    HOOK, PER, LAST, END = 2.4, 2.1, 2.8, 4.0

    def prepare(self, p):
        d = build_data(p["ticker"], p["years"], p.get("eur", False))
        d["title"] = (p.get("title") or short_name(d["name"]) or d["symbol"]).upper()
        d["question"] = (p.get("question") or "EIN JAHR STICHT HERAUS.").upper()
        plan, t = [], self.HOOK
        for y in d["years"]:
            du = self.LAST if y == d["years"][-1] else self.PER
            plan.append((t, du, y))
            t += du
        d["plan"], d["end_start"] = plan, t + 0.2
        d["shown"] = [d["symbol"]]
        return d

    def total(self, d):
        return d["end_start"] + self.END

    def preview_times(self, d):
        return [d["plan"][-2][0] + d["plan"][-2][1] * 0.9, self.total(d) - 0.2]

    def draw(self, S, d, tt, st, snap=False):
        years, series, final = d["years"], d["series"], d["final"]
        cur = years[-1]
        prog = {y: (ease((tt - s) / du) if tt >= s else None) for s, du, y in d["plan"]}
        drawn = [y for y in years if prog[y] is not None]
        active = drawn[-1] if drawn else None
        in_end = tt >= d["end_start"]
        S.clean_begin()
        S.headline(short_name(d["name"]).upper() + ".", d["question"],
                   f"{len(years)} Jahre übereinander · Kurs seit Jahresbeginn" + (" · in Euro" if d["eur"] else ""))
        ax = S.clean_axes()
        lo = min(min(series[y][1].min() for y in years), -5.0)
        hi = max(max(series[y][1].max() for y in years), 10.0)
        pad = (hi - lo) * 0.08
        ax.set_xlim(-4, 400); ax.set_ylim(lo - pad, hi + pad)
        ax.axhline(0, color=CLEAN_LINE, lw=2)
        for y in drawn:
            xs, vs = series[y]
            m = max(2, int(len(xs) * prog[y]))
            hot = y == cur or (y == active and not in_end)
            col = CUR_COL if y == cur else ("#b5b5c0" if hot else "#3e3e47")
            ax.plot(xs[:m], vs[:m], color=col, lw=3.5 if hot else 2.0, zorder=6 if hot else 3, solid_capstyle="round")
            if hot:
                ax.annotate(str(y), (xs[m - 1], vs[m - 1]), xytext=(8, 0), textcoords="offset points", va="center",
                            color=col, fontproperties=S.I6, fontsize=18)
        S.ctext(0.07, 0.445, "Januar", S.I5, 22, CLEAN_DIM)
        S.ctext(0.87, 0.445, "Dezember", S.I5, 22, CLEAN_DIM, ha="right")
        stand = f"Stand {d['last_date']:%d.%m.%Y}" if d.get("cur_running") and d.get("last_date") is not None else ""
        if tt < self.HOOK:
            S.subtitle(f"Tipp vorher: Welches Jahr war das beste?", y=0.38, alpha=clamp(tt / 0.3))
        elif not in_end and active:
            xs, vs = series[active]
            v = vs[max(2, int(len(xs) * prog[active])) - 1]
            S.ctext(0.07, 0.38, f"{active}: {pct(v)}", S.I8, 64, CUR_COL if active == cur else WHITE, va="center")
            S.ctext(0.07, 0.335, "seit Jahresbeginn", S.I5, 24, CLEAN_DIM, va="center")
        elif in_end:
            u = tt - d["end_start"]
            g = ease(u / 0.35)
            S.ctext(0.07, 0.38, f"{cur}: {pct(final[cur])}", S.I8, 88 * (0.92 + 0.08 * g),
                    CUR_COL if final[cur] >= 0 else DOWN, va="center", alpha=g)
            if stand:
                S.ctext(0.07, 0.335, stand, S.I5, 24, CLEAN_DIM, va="center", alpha=g)
            h = headline(final, years, readable=True)
            S.subtitle(h[:1].upper() + h[1:] + ".", alpha=ease((u - 0.6) / 0.4))
        S.clean_footer(st.get("handle"))

    def caption(self, d):
        years, final = d["years"], d["final"]
        cur = years[-1]
        name = short_name(d["name"])
        lines = [f"{name}: {len(years)} Jahre übereinander gelegt 📈", ""]
        lines.append(f"{cur}{' bisher' if d.get('cur_running') else ''}: {pct(final[cur]).replace('−', '-')} "
                     f"– {headline(final, years, readable=True)}.")
        lines += [f"{y}: {pct(final[y]).replace('−', '-')}" for y in years[:-1]]
        lines += ["", "Jede Linie = ein Kalenderjahr, Kurs seit Jahresbeginn (Vorjahresschluss = 0 %)"
                  + (", in Euro." if d["eur"] else ".")]
        if d.get("last_date") is not None:
            lines.append(f"Stand: {d['last_date']:%d.%m.%Y}.")
        lines.append("Saison-Muster einzelner Jahre sind kein Beweis für die Zukunft.")
        return lines


# ======================================================================= Format: Duell

PERIODS = [("1", "1 Jahr", 12), ("3", "3 Jahre", 36), ("5", "5 Jahre", 60), ("10", "10 Jahre", 120),
           ("20", "20 Jahre", 240)]


class Duell:
    key, label = "duell", "⚔️ Duell"
    hint = "2–3 Aktien oder Indizes laufen gegeneinander, alle starten bei 0 %. Am Ende: Was aus 10.000 € wurde."
    HOOK, RUN, END = 2.4, 8.0, 4.2

    def prepare(self, p):
        import pandas as pd
        from . import indices
        syms = [s for s in p.get("tickers", []) if s][:3]
        if len(syms) < 2:
            raise ValueError("Bitte zwei oder drei Kurse wählen")
        months = dict((k, m) for k, _, m in PERIODS).get(p.get("period", "10"), 120)
        eur = p.get("eur", False)
        start = pd.Timestamp.today() - pd.DateOffset(months=months)
        res = indices.compare(syms, start, eur)
        ser = res.get("series") or []
        if len(ser) < 2:
            raise ValueError("Für mindestens zwei der Kurse fehlen Daten")
        lines = []
        for k, s in enumerate(ser):
            v = pd.Series([x["value"] for x in s["data"]], index=pd.to_datetime([x["time"] for x in s["data"]]))
            v = v.resample("W-FRI").last().dropna()          # Wochenpunkte reichen fuer die Animation
            lines.append({"symbol": s["symbol"], "name": short_name(s["name"]), "tr": s.get("tr"),
                          "dates": v.index, "vals": v.values, "col": DUEL_COL[k], "final": float(v.values[-1])})
        t0, t1 = max(l["dates"][0] for l in lines), min(l["dates"][-1] for l in lines)
        span = (t1 - t0).days or 1
        for l in lines:
            l["x"] = np.array([(t - t0).days / span for t in l["dates"]])
        yrs = span / 365.25
        names = [l["name"] for l in lines]
        title = p.get("title") or " VS. ".join(n.upper() for n in names)
        q = p.get("question") or (f"{round(yrs)} JAHRE. EIN KLARER SIEGER." if yrs >= 1.5 else "EIN KLARER SIEGER.")
        return {"format": "duell", "lines": lines, "t0": t0, "t1": t1, "years": yrs, "eur": eur,
                "title_lines": wrap(title.upper(), 16), "question": q.upper(), "shown": [l["symbol"] for l in lines],
                "price_only": any(not l["tr"] for l in lines)}

    def total(self, d):
        return self.HOOK + self.RUN + 0.2 + self.END

    def preview_times(self, d):
        return [self.HOOK + self.RUN * 0.6, self.total(d) - 0.2]

    def draw(self, S, d, tt, st, snap=False):
        import pandas as pd
        lines = d["lines"]
        prog = ease((tt - self.HOOK) / self.RUN) if tt >= self.HOOK else 0.0
        end_start = self.HOOK + self.RUN + 0.2
        in_end = tt >= end_start
        cur = []
        for l in lines:
            n = max(1, int(np.searchsorted(l["x"], prog, side="right")))
            cur.append((n, l["vals"][n - 1]))
        lead = int(np.argmax([v for _, v in cur]))
        win = int(np.argmax([l["final"] for l in lines]))
        S.clean_begin()
        names = [l["name"].upper() for l in lines]
        S.headline(" VS. ".join(names) if len(" VS. ".join(names)) <= 22 else [names[0] + " VS.", " VS. ".join(names[1:])],
                   d["question"], f"{round(d['years'])} Jahre · je 10.000 € angelegt" + (" · in Euro" if d["eur"] else ""))
        ax = S.clean_axes()
        lo = min(min(l["vals"].min() for l in lines), 0.0)
        hi = max(l["vals"].max() for l in lines)
        pad = (hi - lo) * 0.08
        ax.set_xlim(0, 1.32); ax.set_ylim(lo - pad, hi + pad)
        ax.axhline(0, color=CLEAN_LINE, lw=2)
        grey = ["#9a9aa6", "#5d5d68"]
        if prog > 0:
            for k, l in enumerate(lines):
                n, v = cur[k]
                hot = k == (win if in_end else lead)
                col = CUR_COL if hot else grey[min(k, 1)]
                ax.plot(l["x"][:n], l["vals"][:n], color=col, lw=3.5 if hot else 2.4, zorder=6 if hot else 4,
                        solid_capstyle="round")
                ax.scatter([l["x"][n - 1]], [v], s=60, color=col, zorder=7)
                ax.annotate(l["name"][:14], (l["x"][n - 1], v), xytext=(10, 0), textcoords="offset points",
                            va="center", color=col, fontproperties=S.I6, fontsize=20, zorder=8)
        S.ctext(0.07, 0.445, str(d["t0"].year), S.I5, 22, CLEAN_DIM)
        S.ctext(0.87, 0.445, str(d["t1"].year), S.I5, 22, CLEAN_DIM, ha="right")
        if tt < self.HOOK:
            S.subtitle("Tipp vorher: Wer liegt vorn?", y=0.38, alpha=clamp(tt / 0.3))
        elif not in_end:
            cur_t = d["t0"] + pd.Timedelta(days=prog * ((d["t1"] - d["t0"]).days or 1))
            S.ctext(0.07, 0.38, f"{lines[lead]['name']} {pct(cur[lead][1], 0)}", S.I8, 56, WHITE, va="center")
            S.ctext(0.07, 0.335, f"vorn  ·  {cur_t:%m/%Y}", S.I5, 24, CLEAN_DIM, va="center")
        else:
            u = tt - end_start
            g = ease(u / 0.35)
            w = lines[win]
            S.ctext(0.07, 0.38, euro(10000 * (1 + w["final"] / 100)), S.I8, 96 * (0.92 + 0.08 * g), CUR_COL,
                    va="center", alpha=g)
            S.ctext(0.07, 0.335, f"aus 10.000 € in {w['name']}", S.I5, 24, CLEAN_DIM, va="center", alpha=g)
            others = [l for k, l in enumerate(lines) if k != win]
            o = others[0]
            val = euro(10000 * (1 + o["final"] / 100))
            S.subtitle(f"{o['name']} im selben Zeitraum: {val}.", hl=val, accent="#b5b5c0", alpha=ease((u - 0.6) / 0.4))
        note = "ohne Dividenden" if d["price_only"] else "mit Dividenden"
        S.clean_footer(st.get("handle"), f"Kursentwicklung {note} · Daten: Yahoo Finance · keine Anlageberatung")

    def _row(self, S, l, y, value, vcol, st, alpha=1.0, size=56):
        x = 0.07
        if st.get("use_logo") and is_stock(l["symbol"]):
            img = S.logo(l["symbol"])
            if img is not None:
                S.logo_tile(img, [x, y - 0.024, 0.075, 0.042], pad=0.16)
                x += 0.09
        S.fig.add_artist(S.mpl.patches.Ellipse((x + 0.012, y), 0.02, 0.02 * W / H, transform=S.fig.transFigure,
                                               color=l["col"], alpha=alpha))
        S.text(x + 0.035, y, l["name"].upper(), S.ANTON, 46, WHITE, va="center", alpha=alpha)
        S.text(0.93, y, value, S.ANTON, size, vcol, va="center", ha="right", alpha=alpha)

    def caption(self, d):
        lines = sorted(d["lines"], key=lambda l: -l["final"])
        yrs = round(d["years"])
        out = [f"{' vs. '.join(l['name'] for l in d['lines'])} – {yrs} Jahre im direkten Vergleich ⚔️", ""]
        for l in lines:
            out.append(f"{l['name']}: {pct(l['final']).replace('−', '-')} → aus 10.000 € wurden {euro(10000 * (1 + l['final'] / 100))}")
        out += ["", f"Zeitraum: {d['t0']:%m/%Y} bis {d['t1']:%m/%Y}, Kursentwicklung "
                f"{'ohne' if d['price_only'] else 'mit'} Dividenden{', in Euro' if d['eur'] else ''}.",
                "Vergangene Renditen sind keine Garantie für die Zukunft."]
        return out


# ======================================================================= Format: Mythos

MYTHS = {
    "sellinmay": {"claim": "SELL IN MAY AND GO AWAY", "short": "Sell in May",
                  "what": "Mai bis Oktober läuft schlechter als November bis April",
                  "bar": "Vorsprung Nov–Apr gegenüber Mai–Okt"},
    "dezember": {"claim": "DER DEZEMBER IST IMMER GRÜN", "short": "Dezember-Rally",
                 "what": "Der Dezember endet im Plus", "bar": "Rendite im Dezember"},
    "januar": {"claim": "WIE DER JANUAR, SO DAS JAHR", "short": "Januar-Barometer",
               "what": "Rest des Jahres (Feb–Dez) geht in dieselbe Richtung wie der Januar",
               "bar": "Rendite Feb–Dez (Farbe: Januar)"},
    "nachminus": {"claim": "NACH EINEM MINUS-JAHR KOMMT EIN PLUS-JAHR", "short": "Erholung nach Minus-Jahr",
                  "what": "Das Jahr nach einem Minus-Jahr endet im Plus", "bar": "Rendite im Folgejahr"},
    "september": {"claim": "IM SEPTEMBER FÄLLT DIE BÖRSE", "short": "September-Effekt",
                  "what": "Der September endet im Minus", "bar": "Rendite im September"},
    "rekord": {"claim": "NACH EINEM REKORDHOCH GEHT ES BERGAB", "short": "Nie am Rekordhoch kaufen",
               "what": "Endet ein Jahr auf Rekordhoch, schließt das Folgejahr im Minus",
               "bar": "Rendite im Jahr nach Rekord-Jahresende"},
    "zweihundert": {"claim": "UNTER DER 200-TAGE-LINIE VERKAUFEN SCHÜTZT", "short": "200-Tage-Linie",
                    "what": "Wer unter der 200-Tage-Linie aussteigt und darüber wieder einsteigt, schlägt Kaufen und "
                            "Halten (ohne Kosten und Steuern)",
                    "bar": "Vorsprung 200-Tage-Regel gegenüber Halten", "daily": True},
    "bestetage": {"claim": "DIE BESTEN TAGE KOMMEN IN DER PANIK", "short": "Beste Tage in der Panik",
                  "what": "Der beste Börsentag des Jahres kommt in einer Schwächephase (Kurs unter der 200-Tage-Linie)",
                  "bar": "Bester Tag des Jahres (grün = in Schwächephase)", "daily": True},
    "zehnjahre": {"claim": "WER 10 JAHRE HÄLT, VERLIERT NIE", "short": "10 Jahre halten",
                  "what": "Über jeden 10-Jahres-Zeitraum (Jahresende bis Jahresende) steht ein Plus",
                  "bar": "Rendite über 10 Jahre bis Jahresende"},
}


def _month_end(s):
    try:
        return s.resample("ME").last().dropna()
    except ValueError:                      # aeltere pandas-Versionen
        return s.resample("M").last().dropna()


def myth_rows(s, key, n_years):
    """Je Jahr: Wert fuer den Balken und ob die Behauptung stimmte. Nur abgeschlossene Monate zaehlen."""
    if key in ("zweihundert", "bestetage"):
        return _daily_rows(s, key, n_years)
    m = _month_end(s)
    last = s.index[-1]
    m = m[m.index.to_period("M") < last.to_period("M")]       # laufender Monat ist noch nicht fertig
    rows = []
    at = lambda y, mo: m[(m.index.year == y) & (m.index.month == mo)]
    for y in sorted(set(m.index.year)):
        if key == "sellinmay":
            o0, a, o = at(y - 1, 10), at(y, 4), at(y, 10)
            if o0.empty or a.empty or o.empty:
                continue
            winter = (a.iloc[0] / o0.iloc[0] - 1) * 100
            summer = (o.iloc[0] / a.iloc[0] - 1) * 100
            rows.append({"year": y, "value": winter - summer, "hit": summer < winter, "a": summer, "b": winter})
        elif key == "dezember":
            n, d = at(y, 11), at(y, 12)
            if n.empty or d.empty:
                continue
            r = (d.iloc[0] / n.iloc[0] - 1) * 100
            rows.append({"year": y, "value": r, "hit": r > 0})
        elif key == "januar":
            dp, j, dz = at(y - 1, 12), at(y, 1), at(y, 12)
            if dp.empty or j.empty or dz.empty:
                continue
            jr = (j.iloc[0] / dp.iloc[0] - 1) * 100
            rest = (dz.iloc[0] / j.iloc[0] - 1) * 100
            rows.append({"year": y, "value": rest, "hit": (jr > 0) == (rest > 0), "jan": jr})
        elif key == "nachminus":
            p2, p1, c = at(y - 2, 12), at(y - 1, 12), at(y, 12)
            if p2.empty or p1.empty or c.empty:
                continue
            prev = (p1.iloc[0] / p2.iloc[0] - 1) * 100
            if prev >= 0:
                continue
            r = (c.iloc[0] / p1.iloc[0] - 1) * 100
            rows.append({"year": y, "value": r, "hit": r > 0, "prev": prev})
        elif key == "september":
            a, sp = at(y, 8), at(y, 9)
            if a.empty or sp.empty:
                continue
            r = (sp.iloc[0] / a.iloc[0] - 1) * 100
            rows.append({"year": y, "value": r, "hit": r < 0})
        elif key == "rekord":
            p1, c = at(y - 1, 12), at(y, 12)
            if p1.empty or c.empty:
                continue
            before = m[m.index <= p1.index[0]]
            if len(before) < 24 or p1.iloc[0] < before.max() * 0.999:      # Jahresende nicht auf Rekordhoch
                continue
            r = (c.iloc[0] / p1.iloc[0] - 1) * 100
            rows.append({"year": y, "value": r, "hit": r < 0})
        elif key == "zehnjahre":
            b, c = at(y - 10, 12), at(y, 12)
            if b.empty or c.empty:
                continue
            r = (c.iloc[0] / b.iloc[0] - 1) * 100
            rows.append({"year": y, "value": r, "hit": r > 0})
    if key in ("nachminus", "rekord"):
        return rows[-25:]                 # wenige Faelle: alle nehmen, die es gibt (max. 25 Balken)
    return rows[-n_years:]


def _daily_rows(s, key, n_years):
    """Mythen auf Tageskursen (200-Tage-Linie). Nur abgeschlossene Kalenderjahre mit voller 200-Tage-Historie."""
    s = s.dropna()
    sma = s.rolling(200).mean()
    above = (s > sma).shift(1)                 # Signal vom Vortag, sonst Blick in die Zukunft
    r = s.pct_change()
    rows = []
    for y in sorted(set(s.index.year)):
        if y >= s.index[-1].year:
            break
        m = s.index.year == y
        if sma[m].isna().any() or m.sum() < 200:
            continue
        ry, ay = r[m].fillna(0), above[m].fillna(False).astype(bool)
        if key == "zweihundert":
            bh = float((1 + ry).prod() - 1) * 100
            st = float((1 + ry.where(ay, 0.0)).prod() - 1) * 100
            rows.append({"year": y, "value": st - bh, "hit": st >= bh, "a": st, "b": bh})
        else:
            d = ry.idxmax()
            rows.append({"year": y, "value": float(ry[d]) * 100, "hit": not bool(ay[d]), "day": d})
    return rows[-n_years:]


def verdict(hits, n):
    q = hits / n if n else 0
    if q >= 0.75:
        return "STIMMT MEISTENS", UP
    if q <= 0.4:
        return "STIMMT NICHT", DOWN
    return "EHER MÜNZWURF", CUR_COL


class Mythos:
    key, label = "mythos", "🔎 Mythos-Check"
    hint = "Eine Börsenweisheit, Jahr für Jahr mit echten Kursen geprüft. Balken grün = stimmte, rot = stimmte nicht."
    HOOK, RUN, END = 2.4, 7.0, 4.2

    def prepare(self, p):
        from . import indices
        key = p.get("myth") if p.get("myth") in MYTHS else "sellinmay"
        sym = (p.get("ticker") or "^GSPC").upper()
        eur = p.get("eur", False)
        s = indices.close(sym, eur)
        if s.empty:
            raise ValueError(f"Keine Kurse für {sym}")
        n_years = int(p.get("n_years") or 20)
        rows = myth_rows(s, key, n_years)
        if len(rows) < 4:
            raise ValueError("Zu wenige abgeschlossene Jahre für diesen Test")
        hits = sum(r["hit"] for r in rows)
        meta = MYTHS[key]
        name = short_name(indices.name_of(sym))
        return {"format": "mythos", "myth": key, "meta": meta, "symbol": sym, "name": name, "rows": rows, "hits": hits,
                "eur": eur, "title_lines": wrap(p.get("title", "").upper() or meta["claim"], 16, 3),
                "question": (p.get("question") or "WIR HABEN NACHGEZÄHLT.").upper(), "shown": [sym],
                "tr": (indices.META.get(sym, {}) or {}).get("tr")}

    def total(self, d):
        return self.HOOK + self.RUN + 0.2 + self.END

    def preview_times(self, d):
        return [self.HOOK + self.RUN * 0.6, self.total(d) - 0.2]

    def draw(self, S, d, tt, st, snap=False):
        rows = d["rows"]
        n = len(rows)
        per = self.RUN / n
        shown = sum(1 for k in range(n) if tt >= self.HOOK + k * per)
        end_start = self.HOOK + self.RUN + 0.2
        in_end = tt >= end_start
        hits_now = sum(r["hit"] for r in rows[:shown])
        v_text, _ = verdict(d["hits"], n)
        S.clean_begin()
        claim = wrap(d["meta"]["claim"].rstrip(".") + ".", 19, 3)
        S.headline(claim, d["question"], f"{d['name']} · {rows[0]['year']}–{rows[-1]['year']} · Jahr für Jahr geprüft")
        ax = S.clean_axes()
        vals = np.array([r["value"] for r in rows])
        lim = max(5.0, float(np.abs(vals).max()) * 1.1)
        ax.set_xlim(-0.7, n - 0.3); ax.set_ylim(-lim, lim)
        if d["myth"] in ("zehnjahre", "bestetage"):
            ax.set_ylim(min(-0.1 * lim, float(vals.min()) * 1.1), lim)
        ax.axhline(0, color=CLEAN_LINE, lw=2)
        for k in range(shown):
            r = rows[k]
            g = back((tt - self.HOOK - k * per) / 0.3) if not snap else 1.0
            ax.bar(k, r["value"] * g, width=0.62, color=CUR_COL if r["hit"] else "#4a4a54", zorder=5)
        S.ctext(0.07, 0.445, str(rows[0]["year"]), S.I5, 22, CLEAN_DIM)
        S.ctext(0.87, 0.445, str(rows[-1]["year"]), S.I5, 22, CLEAN_DIM, ha="right")
        S.ctext(0.07, 0.425, "gelb = stimmt · grau = stimmt nicht", S.I5, 19, "#4c4c55")
        if tt < self.HOOK:
            S.subtitle("Tipp vorher: Stimmt das?", y=0.37, alpha=clamp(tt / 0.3))
        elif not in_end:
            if shown:
                S.ctext(0.07, 0.37, f"{hits_now} von {shown}", S.I8, 64, WHITE, va="center")
                S.ctext(0.07, 0.325, "Jahren stimmt es", S.I5, 24, CLEAN_DIM, va="center")
        else:
            u = tt - end_start
            g = ease(u / 0.35)
            S.ctext(0.07, 0.37, f"{d['hits']} von {n}", S.I8, 96 * (0.92 + 0.08 * g), CUR_COL, va="center", alpha=g)
            S.ctext(0.07, 0.325, "Jahren stimmte es", S.I5, 24, CLEAN_DIM, va="center", alpha=g)
            vt = v_text.capitalize()
            S.subtitle(f"Urteil: {vt}.", y=0.285, hl=vt, alpha=ease((u - 0.6) / 0.4))
        note = "Tageskurse" if d["meta"].get("daily") else "Monatsschlusskurse"
        S.clean_footer(st.get("handle"), f"{note}{', ohne Dividenden' if not d['tr'] else ''} · Daten: Yahoo Finance · "
                                         f"keine Anlageberatung")

    def _fact(self, d):
        rows = d["rows"]
        avg = lambda xs: sum(xs) / len(xs) if xs else 0
        if d["myth"] == "sellinmay":
            return (f"Ø Mai–Okt {pct(avg([r['a'] for r in rows]))}\n"
                    f"Ø Nov–Apr {pct(avg([r['b'] for r in rows]))}")
        if d["myth"] == "nachminus":
            return f"Ø Rendite im Folgejahr {pct(avg([r['value'] for r in rows]))}\n{len(rows)} Minus-Jahre seit {rows[0]['year'] - 1}"
        if d["myth"] == "rekord":
            return f"Ø Rendite im Folgejahr {pct(avg([r['value'] for r in rows]))}"
        if d["myth"] == "zehnjahre":
            worst = min(rows, key=lambda r: r["value"])
            return f"Schlechteste 10 Jahre: {worst['year'] - 10}–{worst['year']} {pct(worst['value'], 0)}"
        if d["myth"] == "zweihundert":
            ta = 1.0
            tb = 1.0
            for r in rows:
                ta *= 1 + r["a"] / 100; tb *= 1 + r["b"] / 100
            return (f"Gesamt {rows[0]['year']}–{rows[-1]['year']}:\n200-Tage-Regel {pct((ta - 1) * 100, 0)} · "
                    f"Halten {pct((tb - 1) * 100, 0)}")
        if d["myth"] == "bestetage":
            return f"Ø bester Tag {pct(avg([r['value'] for r in rows]))}"
        if d["myth"] == "september":
            return f"Ø September {pct(avg([r['value'] for r in rows]))}"
        return f"Ø {pct(avg([r['value'] for r in rows]))} je Jahr"

    def caption(self, d):
        n, h = len(d["rows"]), d["hits"]
        v_text, _ = verdict(h, n)
        rows = d["rows"]
        out = [f"„{d['meta']['short']}“ – nachgerechnet 🔎", "",
               f"Behauptung: {d['meta']['what']}.",
               f"Geprüft mit dem {d['name']}, {rows[0]['year']}–{rows[-1]['year']}: stimmte in {h} von {n} Jahren "
               f"({round(h / n * 100)} %).", f"Urteil: {v_text.capitalize()}.", "",
               self._fact(d).replace("\n", " · ") + ".",
               f"Grundlage: {'Tageskurse' if d['meta'].get('daily') else 'Monatsschlusskurse'}{', ohne Dividenden' if not d['tr'] else ''}{', in Euro' if d['eur'] else ''}.",
               "Eine Regel, die in der Vergangenheit oft stimmte, muss es in Zukunft nicht."]
        return out


# ======================================================================= Format: Fonds (13F)

def _funds_line(funds, max_len=44):
    """Fondsnamen bis zur Laenge; Rest als '+N' (nie mitten im Namen abschneiden)."""
    names = [f.split(" (")[0] for f in funds]
    out = ""
    for k, n in enumerate(names):
        nxt = (out + ", " if out else "") + n
        if len(nxt) > max_len and out:
            return f"{out} +{len(names) - k}"
        out = nxt
    return out


class Fonds:
    key, label = "fonds", "🏦 Hedgefonds-Käufe"
    hint = "Die größten Neukäufe der Hedgefonds aus deiner 13F-Liste im letzten Quartal, mit Logos."
    HOOK, ROW, HOLD, END = 2.4, 1.0, 0.8, 4.0

    def prepare(self, p):
        from . import f13
        mv = f13.market_moves()
        if not mv or not mv.get("new"):
            raise ValueError("Keine 13F-Daten – erst unter Smart Money › Fonds laden")
        agg = {}
        for it in mv["new"]:
            k = it["ticker"] or it["name"]
            a = agg.setdefault(k, {"ticker": it["ticker"], "name": it["name"], "funds": [], "weight": 0.0})
            if it["fund"] not in a["funds"]:
                a["funds"].append(it["fund"])
            a["weight"] += it["weight"]
        rows = sorted(agg.values(), key=lambda r: (-len(r["funds"]), -r["weight"]))[:int(p.get("n_rows") or 6)]
        for r in rows:
            r["short"] = short_name((r["name"] or r["ticker"] or "").title() if r["name"] and r["name"].isupper()
                                    else (r["name"] or r["ticker"]))
        per = mv["period"]
        q = (per.month - 1) // 3 + 1
        filed = max(f for _, f in mv["reported"]) if mv.get("reported") else None
        return {"format": "fonds", "rows": rows, "period": per, "q_label": f"Q{q} {per.year}", "filed": filed,
                "n_funds": len(mv["reported"]), "eur": False,
                "title_lines": wrap((p.get("title") or "DAS HABEN HEDGEFONDS GEKAUFT").upper(), 16),
                "question": (p.get("question") or f"NEU IM DEPOT · Q{q} {per.year}").upper(),
                "shown": [r["ticker"] for r in rows if r["ticker"]]}

    def total(self, d):
        return self.HOOK + len(d["rows"]) * self.ROW + self.HOLD + self.END

    def preview_times(self, d):
        return [self.HOOK + len(d["rows"]) * self.ROW + 0.3, self.total(d) - 0.2]

    def draw(self, S, d, tt, st, snap=False):
        rows = d["rows"]
        end_start = self.HOOK + len(rows) * self.ROW + self.HOLD
        in_end = tt >= end_start
        S.begin(CUR_COL if in_end else "#00e5ff", 1.0)
        S.story([(self.HOOK, len(rows) * self.ROW + self.HOLD, "#00e5ff"), (end_start, self.END, CUR_COL)], tt)
        S.header(f"13F  ·  {d['q_label']}  ·  {d['n_funds']} FONDS", d["title_lines"], tt, d["question"])
        top = 0.665
        for k, r in enumerate(rows):
            g = 1.0 if snap else back((tt - self.HOOK - k * self.ROW) / 0.4)
            if tt < self.HOOK + k * self.ROW and not snap:
                continue
            y = top - k * 0.078
            a = 0.35 if in_end else 1.0
            x = 0.07
            img = S.logo(r["ticker"]) if (st.get("use_logo") and r["ticker"]) else None
            if img is not None:
                S.logo_tile(img, [x, y - 0.03, 0.09, 0.055], pad=0.15)
            else:
                lab = r["ticker"] or "".join(w[0] for w in r["short"].split()[:2]).upper()
                S.pill(x + 0.045, y, lab[:5], INK, "#ffffff", 20, alpha=a, ha="center", pad=0.5)
            nm = r["short"].upper()
            S.text(0.19, y + 0.008, nm, S.ANTON, S.fit(nm, S.ANTON, 50, 0.56, 30) * max(g, 0.01), WHITE, va="center",
                   alpha=a)
            S.text(0.19, y - 0.022, _funds_line(r["funds"]), S.GROT_M, 19, DIM, va="center", alpha=a)
            nf = len(r["funds"])
            S.pill(0.93, y, f"{nf} FONDS" if nf > 1 else "1 FONDS", INK, CUR_COL if nf > 1 else "#ffffff", 22,
                   alpha=a, ha="right", pad=0.4)
        if in_end:
            u = tt - end_start
            g = ease(u / 0.4)
            S.pill(0.07, 0.205, " ACHTUNG ", INK, DOWN, 40, fp=S.ANTON, alpha=g, pad=0.3)
            g2 = ease((u - 0.4) / 0.4)
            S.text(0.07, 0.178, "Gemeldet bis zu 45 Tage nach\nQuartalsende – die Fonds können\nlängst wieder verkauft haben.",
                   S.GROT, 32, WHITE, alpha=g2, linespacing=1.25, va="top")
        S.text(0.935, 0.065, f"Quelle: SEC-13F-Meldungen{', zuletzt ' + d['filed'].strftime('%d.%m.%Y') if d['filed'] else ''}",
               S.GROT_M, 17, DIM, ha="right", alpha=0.8)
        S.countdown(tt, 0.3, self.HOOK)
        S.footer(st.get("handle"), "Daten: SEC")

    def caption(self, d):
        out = [f"Das haben Hedgefonds im {d['q_label']} neu gekauft 🏦", ""]
        for r in d["rows"]:
            out.append(f"{r['short']}{' (' + r['ticker'] + ')' if r['ticker'] else ''}: {', '.join(r['funds'])}")
        out += ["", f"Quelle: 13F-Meldungen von {d['n_funds']} Fonds an die US-Börsenaufsicht SEC.",
                "Wichtig: Die Meldungen kommen bis zu 45 Tage nach Quartalsende – die Fonds können längst wieder "
                "verkauft haben. Erfasst sind nur US-Aktienpositionen, keine Leerverkäufe."]
        return out


# ======================================================================= Format: Sparplan

class Sparplan:
    key, label = "sparplan", "💶 Sparplan"
    hint = "Fester Betrag jeden Monat seit einem Startjahr: eingezahlt gegen Depotwert. Am Ende: Was daraus wurde."
    HOOK, RUN, END = 2.4, 8.0, 4.4

    def prepare(self, p):
        import pandas as pd
        from . import indices
        sym = p.get("ticker")
        if not sym:
            raise ValueError("Bitte einen Kurs wählen")
        rate = float(p.get("monthly") or 100)
        eur = p.get("eur", True)
        s = indices.close(sym, eur).dropna()
        if s.empty:
            raise ValueError(f"Keine Kurse für {sym}")
        start_year = int(p.get("start") or (s.index[-1].year - int(p.get("years") or 10)))
        start_year = max(start_year, s.index[0].year + (0 if s.index[0].month == 1 else 1))
        s = s[s.index >= pd.Timestamp(start_year, 1, 1)]
        if len(s) < 250:
            raise ValueError(f"Zu wenig Kurse für {sym}")
        # Kauf jeweils am ersten Handelstag des Monats (ohne Kosten, ohne Steuern)
        buy = s.groupby(s.index.to_period("M")).head(1)
        units = (rate / buy).cumsum()
        paid = pd.Series(rate * np.arange(1, len(buy) + 1), index=buy.index)
        wk = s.resample("W-FRI").last().dropna()
        u = units.reindex(wk.index.union(units.index)).ffill().reindex(wk.index).fillna(0)
        pd_ = paid.reindex(wk.index.union(paid.index)).ffill().reindex(wk.index).fillna(0)
        val = (u * wk).values
        t0, t1 = wk.index[0], s.index[-1]
        span = (t1 - t0).days or 1
        x = np.array([(t - t0).days / span for t in wk.index])
        final, invested = float(units.iloc[-1] * s.iloc[-1]), float(paid.iloc[-1])
        name = short_name(indices.name_of(sym))
        title = p.get("title") or f"{int(rate)} € IM MONAT IN {name.upper()}"
        q = p.get("question") or f"SEIT {start_year}. SCHÄTZ MAL."
        return {"format": "sparplan", "symbol": sym, "name": name, "rate": rate, "start": start_year,
                "dates": wk.index, "x": x, "val": val, "paid": pd_.values, "t0": t0, "t1": t1,
                "final": final, "invested": invested, "months": len(buy), "eur": eur,
                "title_lines": wrap(title.upper(), 16, 3), "question": q.upper(), "shown": [sym]}

    def total(self, d):
        return self.HOOK + self.RUN + 0.2 + self.END

    def preview_times(self, d):
        return [self.HOOK + self.RUN * 0.6, self.total(d) - 0.2]

    def draw(self, S, d, tt, st, snap=False):
        import pandas as pd
        prog = ease((tt - self.HOOK) / self.RUN) if tt >= self.HOOK else 0.0
        end_start = self.HOOK + self.RUN + 0.2
        in_end = tt >= end_start
        n = max(1, int(np.searchsorted(d["x"], prog, side="right")))
        v, pdv = d["val"][n - 1], d["paid"][n - 1]
        acc = CUR_COL
        S.clean_begin()
        S.headline(f"{int(d['rate'])} € IM MONAT", f"IN {d['name'].upper()}.",
                   f"Seit {d['start']} · jeden Monat gekauft · in Euro")
        ax = S.clean_axes()
        hi = max(float(np.max(d["val"])), float(np.max(d["paid"]))) * 1.08
        ax.set_xlim(0, 1.0); ax.set_ylim(0, hi)
        ax.axhline(0, color=CLEAN_LINE, lw=2)
        if prog > 0:
            xs = d["x"][:n]
            ax.plot(xs, d["paid"][:n], color=CLEAN_DIM, lw=2.2, ls=(0, (3, 3)))
            ax.plot(xs, d["val"][:n], color=acc, lw=3.5, solid_capstyle="round", zorder=5)
            ax.scatter([xs[-1]], [v], s=70, color=acc, zorder=6)
        S.ctext(0.07, 0.445, str(d["t0"].year), S.I5, 22, CLEAN_DIM)
        S.ctext(0.87, 0.445, str(d["t1"].year), S.I5, 22, CLEAN_DIM, ha="right")
        if tt < self.HOOK:
            S.subtitle("Schätz mal, was daraus wurde.", y=0.38, alpha=clamp(tt / 0.3))
        elif not in_end:
            cur_t = d["t0"] + pd.Timedelta(days=prog * ((d["t1"] - d["t0"]).days or 1))
            S.ctext(0.07, 0.38, euro(v), S.I8, 64, WHITE, va="center")
            S.ctext(0.07, 0.335, f"eingezahlt {euro(pdv)}  ·  {cur_t:%m/%Y}", S.I5, 24, CLEAN_DIM, va="center")
        else:
            u = tt - end_start
            g = ease(u / 0.35)
            good = d["final"] >= d["invested"]
            S.ctext(0.07, 0.38, euro(d["final"]), S.I8, 96 * (0.92 + 0.08 * g), acc if good else DOWN,
                    va="center", alpha=g)
            mult = d["final"] / d["invested"] if d["invested"] else 0
            fx = (f"{mult:.1f}".replace(".", ",") + "-fach") if good else pct((mult - 1) * 100, 0)
            S.subtitle(f"Eingezahlt: {euro(d['invested'])}. Heute: {fx}.", hl=fx,
                       alpha=ease((u - 0.6) / 0.4), accent=acc if good else DOWN)
        S.clean_footer(st.get("handle"), "Ohne Kosten und Steuern · Daten: Yahoo Finance · keine Anlageberatung")

    def caption(self, d):
        mult = d["final"] / d["invested"] if d["invested"] else 0
        return [f"{int(d['rate'])} € im Monat in {d['name']} – seit {d['start']} 💶", "",
                f"Eingezahlt: {euro(d['invested'])} ({d['months']} Monate)",
                f"Depotwert heute: {euro(d['final'])} → {str(round(mult, 1)).replace('.', ',')}-fach",
                "", f"Beispielrechnung: Kauf jeweils am ersten Handelstag des Monats, Kurse"
                f"{' in Euro' if d['eur'] else ''}, ohne Kosten, Steuern und Dividenden.",
                "Vergangene Renditen sind keine Garantie für die Zukunft."]



class SparplanApp(Sparplan):
    """Entwurf 12/2026: Sparplan im neutralen Broker-App-Look (kein Name, kein Logo eines echten Brokers)."""
    key, label = "sparplan_app", "📱 Sparplan (App-Look)"
    HOOK = 1.6

    @staticmethod
    def _eur2(v):
        return f"{v:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")

    def draw(self, S, d, tt, st, snap=False):
        import pandas as pd
        acc, card, dim = CUR_COL, "#16161a", CLEAN_DIM
        prog = ease((tt - self.HOOK) / self.RUN) if tt >= self.HOOK else 0.0
        end_start = self.HOOK + self.RUN + 0.2
        in_end = tt >= end_start
        n = max(1, int(np.searchsorted(d["x"], prog, side="right")))
        v, pdv = (d["final"], d["invested"]) if in_end else (d["val"][n - 1], d["paid"][n - 1])
        if tt < self.HOOK:                  # Anker zum Schätzen: so viel wurde insgesamt eingezahlt
            pdv = d["invested"]
        cur_t = d["t0"] + pd.Timedelta(days=prog * ((d["t1"] - d["t0"]).days or 1))
        good_now = (v >= pdv) if tt >= self.HOOK else True
        S.neon_begin(acc if good_now else DOWN, strength=0.5 if tt < self.HOOK else 1.0)
        mpl = S.mpl
        # Kopf: Bereich + Kennzeichnung
        S.ctext(0.07, 0.905, "Sparplan", S.I6, 26, dim, va="center")
        S.ctext(0.87, 0.905, "BEISPIELRECHNUNG", S.I6, 17, dim, ha="right", va="center",
                bbox=dict(boxstyle="round,pad=0.5,rounding_size=0.8", fc="none", ec="#3a3a42", lw=1.5))
        # Wertpapier-Zeile mit neutralem Kürzel-Kreis
        r = 0.036
        img = S.logo(d["symbol"]) if st.get("use_logo") and is_stock(d["symbol"]) else None
        if img is not None:
            S.round_logo(img, 0.07 + r, 0.855, r)
        else:
            S.fig.add_artist(mpl.patches.Ellipse((0.07 + r, 0.855), 2 * r, 2 * r * W / H, transform=S.fig.transFigure,
                                                 fc="#22222a", ec="none"))
            ini = "".join(w[0] for w in d["name"].split()[:2]).upper() if len(d["name"].split()) > 1 else d["name"][:2].upper()
            S.ctext(0.07 + r, 0.855, ini, S.I8, 24, acc, ha="center", va="center")
        S.ctext(0.155, 0.866, d["name"], S.I8, 36, WHITE, va="center")
        S.ctext(0.155, 0.842, f"{int(d['rate'])} € monatlich · seit 01/{d['start']}", S.I5, 22, dim, va="center")
        # Depotwert
        if tt < self.HOOK:
            S.ctext(0.07, 0.765, "••••••• €", S.I8, 104, WHITE, va="center")
            S.ctext(0.07, 0.715, "Schätz mal, was es heute wert ist.", S.I6, 28, acc, va="center",
                    alpha=clamp(tt / 0.3))
        else:
            size = 104 if not in_end else 104 * (1 + 0.04 * (1 - ease((tt - end_start) / 0.4)))
            S.ctext(0.07, 0.765, self._eur2(v), S.I8, min(size, S.fit(self._eur2(v), S.I8, size, 0.8)),
                    WHITE, va="center")
            gain = v - pdv
            gp = gain / pdv * 100 if pdv else 0
            up = gain >= 0
            S.ctext(0.07, 0.715, f"{'+' if up else '−'}{self._eur2(abs(gain))}  ({pct(gp, 2)})", S.I6, 28,
                    acc if up else DOWN, va="center")
            S.ctext(0.87, 0.715, f"{cur_t:%m/%Y}" if not in_end else "heute", S.I5, 22, dim, ha="right", va="center")
        # Chart mit Fläche
        ax = S.clean_axes((0.07, 0.47, 0.80, 0.2))
        hi = max(float(np.max(d["val"])), float(np.max(d["paid"]))) * 1.05
        ax.set_xlim(0, 1.0); ax.set_ylim(0, hi)
        if prog > 0:
            xs = d["x"][:n]
            col = acc if d["val"][n - 1] >= d["paid"][n - 1] else DOWN
            ax.fill_between(xs, 0, d["val"][:n], color=col, alpha=0.14, lw=0)
            ax.plot(xs, d["paid"][:n], color="#5a5a64", lw=1.8, ls=(0, (3, 3)))
            ax.plot(xs, d["val"][:n], color=col, lw=3.2, solid_capstyle="round", zorder=5, path_effects=S.glow(col, 4))
            ax.scatter([xs[-1]], [d["val"][n - 1]], s=420, color=col, alpha=0.18, zorder=6, lw=0)
            ax.scatter([xs[-1]], [d["val"][n - 1]], s=70, color="#ffffff", edgecolor=col, linewidth=3, zorder=7)
        # Zeitraum-Knöpfe wie in Broker-Apps (MAX aktiv)
        chips = ["1T", "1W", "1M", "1J", "5J", "MAX"]
        for k, c in enumerate(chips):
            x = 0.07 + k * 0.8 / (len(chips) - 1) * 0.97
            on = c == "MAX"
            S.ctext(x + (0.02 if k == 0 else 0), 0.43, c, S.I6, 22, INK if on else dim, ha="center", va="center",
                    bbox=dict(boxstyle="round,pad=0.45,rounding_size=0.9", fc=acc if on else "none", ec="none"))
        # Karte mit Details
        S.fig.add_artist(mpl.patches.FancyBboxPatch((0.07, 0.285), 0.8, 0.115, transform=S.fig.transFigure,
                                                    boxstyle="round,pad=0,rounding_size=0.018", fc=card, ec="none"))
        rows = [("Sparrate", f"{int(d['rate'])} € / Monat"), ("Eingezahlt", euro(pdv)),
                ("Ausführungen", str(int(round(pdv / d["rate"]))))]
        for k, (a, b) in enumerate(rows):
            y = 0.378 - k * 0.035
            S.ctext(0.1, y, a, S.I5, 24, dim, va="center")
            S.ctext(0.84, y, b, S.I6, 24, WHITE, ha="right", va="center")
        S.clean_footer(st.get("handle"), "Echte Kurse, ohne Kosten und Steuern · keine Anlageberatung")

FORMATS = {f.key: f for f in (Jahre(), Duell(), Mythos(), Fonds(), Sparplan(), SparplanApp())}
HASHTAGS = "#aktien #börse #investieren #etf #finanzen #aktienmarkt #nachgerechnet"


def caption(fmt_key: str, d: dict) -> str:
    lines = FORMATS[fmt_key].caption(d)
    disc = disclosure(d.get("shown", []))
    lines += ["", disc] if disc else [""]
    lines += ["Keine Anlageberatung.", "", HASHTAGS]
    return "\n".join(l for l in lines).replace("\n\n\n", "\n\n").strip()


# ======================================================================= Rendern

def _state(opts):
    return {"lim": Smooth(-15.0, 35.0), "handle": opts.get("handle", ""), "use_logo": opts.get("use_logo", True)}


def preview_png(fmt_key: str, d: dict, which: str = "end", opts=None, width: int = 540) -> bytes:
    """Ein Standbild (Mitte oder Ende) – in ~1 s, damit man vor dem langen Rendern sieht, ob alles passt."""
    fmt = FORMATS[fmt_key]
    S = Stage()
    try:
        times = fmt.preview_times(d)
        tt = times[0] if which == "mitte" else times[-1]
        st = _state(opts or {})
        fmt.draw(S, d, tt, st, snap=True)
        img = S.rgb_frame()
    finally:
        S.close()
    from PIL import Image
    im = Image.fromarray(img)
    if width and width < W:
        im = im.resize((width, int(H * width / W)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def render_format(fmt_key: str, d: dict, out_path: str, *, opts=None, progress=None, fps: int = FPS,
                  music=None) -> str:
    fmt = FORMATS[fmt_key]
    opts = opts or {}
    exe = _ffmpeg()
    if not exe:
        raise RuntimeError("ffmpeg fehlt – bitte start.bat neu starten (installiert imageio-ffmpeg)")
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    total = fmt.total(d)
    nf = int(total * fps)
    S = Stage()
    st = _state(opts)
    tmp = out_path[:-4] + ".tmp.mp4"
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    p = subprocess.Popen([exe, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                          "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17",
                          "-pix_fmt", "yuv420p", "-movflags", "+faststart", tmp],
                         stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags)
    try:
        for i in range(nf):
            fmt.draw(S, d, i / fps, st)
            p.stdin.write(S.rgb_frame().tobytes())
            if progress:
                progress((i + 1) / nf * (0.95 if music else 1.0))
        p.stdin.close()
        err = p.stderr.read().decode(errors="replace")
        p.stderr.close()
        if p.wait() != 0:
            raise RuntimeError(f"ffmpeg: {err[-300:]}")
    except Exception:
        p.kill()
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    finally:
        S.close()
    if music and os.path.exists(music):
        mixed = out_path[:-4] + ".mix.mp4"
        r = subprocess.run([exe, "-y", "-loglevel", "error", "-i", tmp, "-stream_loop", "-1", "-i", music,
                            "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                            "-af", f"afade=t=in:d=0.4,afade=t=out:st={max(0, total - 1.5):.2f}:d=1.5",
                            "-shortest", "-movflags", "+faststart", mixed],
                           capture_output=True, creationflags=flags)
        if r.returncode == 0:
            os.replace(mixed, tmp)
        elif os.path.exists(mixed):
            os.remove(mixed)
    os.replace(tmp, out_path)
    return out_path


def render(data: dict, out_path: str, *, title: str = "", question: str = "", handle: str = "",
           logo_path=None, progress=None, fps: int = FPS, eur: bool = False) -> str:
    """Kurzform fuer das Jahres-Format (aeltere Aufrufe)."""
    p = {"ticker": data["symbol"], "years": data["years"], "eur": data.get("eur", eur), "title": title,
         "question": question}
    d = FORMATS["jahre"].prepare(p)
    return render_format("jahre", d, out_path, opts={"handle": handle, "use_logo": bool(logo_path)},
                         progress=progress, fps=fps)


# ======================================================================= Dateien & Hintergrund-Job

def file_name(fmt_key: str, d: dict) -> str:
    if fmt_key == "jahre":
        base = f"{d['symbol']}_{d['years'][0]}-{d['years'][-1]}"
    elif fmt_key == "duell":
        base = "duell_" + "-".join(l["symbol"] for l in d["lines"])
    elif fmt_key == "mythos":
        base = f"mythos_{d['myth']}_{d['symbol']}"
    else:
        base = f"fonds_{d['q_label'].replace(' ', '')}"
    safe = re.sub(r"[^A-Za-z0-9.\-_]", "", base.replace("^", ""))
    return f"{safe}_{datetime.now():%Y%m%d-%H%M%S}.mp4"


def list_reels() -> list:
    if not os.path.isdir(REEL_DIR):
        return []
    out = []
    for f in os.listdir(REEL_DIR):
        if f.endswith(".mp4") and not (f.endswith(".tmp.mp4") or f.endswith(".mix.mp4")):
            p = os.path.join(REEL_DIR, f)
            cap = p[:-4] + ".txt"
            out.append({"name": f, "size_mb": os.path.getsize(p) / 1e6, "time": datetime.fromtimestamp(os.path.getmtime(p)),
                        "caption": open(cap, encoding="utf-8").read() if os.path.exists(cap) else ""})
    return sorted(out, key=lambda r: r["time"], reverse=True)


def list_music() -> list:
    if not os.path.isdir(MUSIC_DIR):
        return []
    return sorted(f for f in os.listdir(MUSIC_DIR) if f.lower().endswith((".mp3", ".m4a", ".wav", ".aac")))


def start(app, fmt_key: str, params: dict, opts: dict, music=None) -> bool:
    """Rendern im Hintergrund (je nach Rechner 1–2 Minuten). Fortschritt in JOB."""
    if JOB["running"]:
        return False
    JOB.update(running=True, progress=0.0, msg="Bereite vor …", file=None, ticker=params.get("ticker"), error=None)

    def run():
        with app.app_context():
            t0 = time.time()
            try:
                d = FORMATS[fmt_key].prepare(params)
                out = os.path.join(REEL_DIR, file_name(fmt_key, d))
                JOB["msg"] = "Zeichne Video …"
                mp = os.path.join(MUSIC_DIR, music) if music else None
                render_format(fmt_key, d, out, opts=opts, music=mp, progress=lambda f: JOB.update(progress=f))
                with open(out[:-4] + ".txt", "w", encoding="utf-8") as f:
                    f.write(caption(fmt_key, d))
                JOB.update(file=os.path.basename(out), msg=f"Fertig in {time.time() - t0:.0f} s")
            except Exception as e:
                JOB.update(error=str(e), msg=f"Fehler: {e}")
            finally:
                JOB["running"] = False
    threading.Thread(target=run, daemon=True).start()
    return True

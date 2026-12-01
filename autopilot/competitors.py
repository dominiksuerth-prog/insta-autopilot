"""Wettbewerbs-Analyse: öffentliche Daten anderer Business-/Creator-Profile über die Instagram-API
(Business Discovery) holen, die stärksten Posts finden und von Claude auswerten lassen.

Liste je Kanal: channels/<kanal>/competitors.txt (ein Profilname pro Zeile, # = Kommentar).
Ergebnis: data/competitors/<kanal>/<datum>.md (Bericht) und latest.json (Kennzahlen).
Es werden KEINE fremden Bilder im Repo gespeichert – nur Kennzahlen, Captions und Links.
"""
import base64, json, re, statistics
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "competitors"
FIELDS = ("username,name,biography,followers_count,media_count,"
          "media.limit(40){caption,like_count,comments_count,media_type,media_product_type,permalink,"
          "timestamp,media_url,thumbnail_url}")


def handles(ch):
    f = ROOT / "channels" / ch["id"] / "competitors.txt"
    if not f.exists():
        return []
    out = []
    for line in f.read_text(encoding="utf-8").splitlines():
        h = line.split("#")[0].strip().lstrip("@")
        if h:
            out.append(h)
    return out


def fetch(cfg, ch, username):
    """Abfrage läuft über ein mit einer Facebook-Seite verknüpftes Konto (Pflicht bei Business Discovery)."""
    from .core import _graph, _ig_call, get_token
    via = cfg["channels_by_id"].get(cfg.get("discovery_channel", "onebetterthought"), ch)
    data = _ig_call("GET", _graph(cfg, f"/{via['ig_user_id']}"),
                    fields=f"business_discovery.username({username}){{{FIELDS}}}", access_token=get_token(via))
    return data["business_discovery"]


def _fmt(m):
    if m.get("media_product_type") == "REELS":
        return "Reel"
    return {"CAROUSEL_ALBUM": "Karussell", "IMAGE": "Bild", "VIDEO": "Video"}.get(m.get("media_type"), m.get("media_type"))


def summarize(bd):
    media = (bd.get("media") or {}).get("data") or []
    fol = max(1, int(bd.get("followers_count") or 1))
    posts = []
    for m in media:
        eng = int(m.get("like_count") or 0) + int(m.get("comments_count") or 0)
        cap = m.get("caption") or ""
        posts.append({"format": _fmt(m), "likes": m.get("like_count"), "comments": m.get("comments_count"),
                      "er": round(100 * eng / fol, 2), "date": (m.get("timestamp") or "")[:10],
                      "permalink": m.get("permalink"), "caption": cap[:600],
                      "caption_len": len(cap), "hashtags": len(re.findall(r"#\w+", cap)),
                      "img": m.get("thumbnail_url") or m.get("media_url")})
    dates = sorted(p["date"] for p in posts if p["date"])
    weeks = 1.0
    if len(dates) > 1:
        d0, d1 = (datetime.fromisoformat(d) for d in (dates[0], dates[-1]))
        weeks = max(1.0, (d1 - d0).days / 7)
    mix = {}
    for p in posts:
        mix[p["format"]] = mix.get(p["format"], 0) + 1
    by_fmt = {f: round(statistics.mean(p["er"] for p in posts if p["format"] == f), 2) for f in mix}
    top = sorted(posts, key=lambda p: p["er"], reverse=True)
    return {"username": bd.get("username"), "name": bd.get("name"), "bio": bd.get("biography"),
            "followers": bd.get("followers_count"), "media_count": bd.get("media_count"),
            "posts_per_week": round(len(posts) / weeks, 1), "format_mix": mix, "er_by_format": by_fmt,
            "er_median": round(statistics.median([p["er"] for p in posts]), 2) if posts else 0,
            "avg_caption_len": round(statistics.mean([p["caption_len"] for p in posts])) if posts else 0,
            "avg_hashtags": round(statistics.mean([p["hashtags"] for p in posts]), 1) if posts else 0,
            "top": top[:5]}


def _image_block(url):
    try:
        r = requests.get(url, timeout=30)
        if r.status_code == 200 and r.headers.get("content-type", "").startswith("image/") and len(r.content) < 4_500_000:
            return {"type": "image", "source": {"type": "base64", "media_type": r.headers["content-type"].split(";")[0],
                                                "data": base64.b64encode(r.content).decode()}}
    except Exception:
        pass
    return None


PROMPT = """Du bist Content-Stratege für Instagram. Analysiere die Wettbewerber des Kanals {handle} und leite ab,
was dieser Kanal konkret übernehmen sollte – inhaltlich und gestalterisch.

Über unseren Kanal (Stil-Leitfaden):
{style}

Aktuelle Produktion unseres Kanals: {ours}

Kennzahlen der Wettbewerber (ER = (Likes+Kommentare)/Follower in %, Basis: letzte bis zu 40 Posts):
{table}

Die jeweils stärksten Posts (Caption gekürzt) folgen unten, zu vielen gibt es das Vorschaubild.

Schreibe auf Deutsch, knapp und konkret, als Markdown:
## Kurzfazit (3 Sätze)
## Was bei den anderen funktioniert
- Formate, Hooks/erste Zeile, Themen, Länge, Posting-Frequenz – jeweils mit Beleg (Profil + Zahl)
## Design-Beobachtungen
- Bildsprache, Schrift, Textmenge auf dem Bild, Farben, Wiedererkennung
## Übernehmen – Top 5 Maßnahmen für {handle}
Nummeriert, jeweils: Maßnahme · warum (Beleg) · wie umsetzen im Autopilot (konkret: Prompt, Format, Design, Frequenz)
## Nicht übernehmen
- was nicht zu unserem Kanal passt oder rechtlich/inhaltlich heikel ist (z. B. fremde Zitate, Anlageberatung)

Regeln: Keine Texte oder Bilder der anderen kopieren – nur Muster ableiten. Keine erfundenen Zahlen.
Wichtig: ER misst nur Likes+Kommentare pro Follower. Reels erreichen vor allem Nicht-Follower (Aufrufe, Shares),
das bildet ER nicht ab – Format-Vergleiche Reel vs. Bild daher vorsichtig formulieren.
Unsere eigenen Zahlen sind bei kleinem Kanal nicht aussagekräftig – nicht darauf herumreiten.
{current}"""


CURRENT = {
    "onebetterthought": "Aktuelles Konzept: englisch, Schwarz-Weiß, gesichtslos. Täglich 19 Uhr im Wechsel: KI-Reel (S/W-Bilder + "
                        "kurzer KI-Clip, tiefe KI-Stimme, Wort-für-Wort-Untertitel, ~20 s) und Einzelbild (S/W-Foto + eigener Spruch).",
    "aktien_nachgerechnet": "Aktuelles Konzept: deutsch, gesichtslos, Reels mit berechneten Kursvergleichen (Mythos-Check, "
                            "Aktien-Duell, 5-Jahres-Rückblick), Diagramm-Animation, keine Anlageberatung.",
}


def analyze(cfg, ch, summaries, ours=""):
    import anthropic
    style_f = ROOT / "channels" / ch["id"] / "style.md"
    style = style_f.read_text(encoding="utf-8")[:3000] if style_f.exists() else "(kein Leitfaden)"
    rows = ["Profil | Follower | Posts/Woche | Format-Mix | ER Median | ER je Format | Ø Caption | Ø Hashtags"]
    for s in summaries:
        rows.append(f"@{s['username']} | {s['followers']} | {s['posts_per_week']} | {s['format_mix']} | "
                    f"{s['er_median']} | {s['er_by_format']} | {s['avg_caption_len']} | {s['avg_hashtags']}")
    content = [{"type": "text", "text": PROMPT.format(handle=ch["handle"], style=style, ours=ours or "-",
                                                      table="\n".join(rows),
                                                      current=CURRENT.get(ch["id"], ""))}]
    images = 0
    for s in summaries:
        for i, p in enumerate(s["top"][:3]):
            content.append({"type": "text", "text": f"\n@{s['username']} · Top {i + 1} · {p['format']} · ER {p['er']} % · "
                                                    f"{p['likes']} Likes · {p['date']}\nCaption: {p['caption'][:400]}"})
            if images < 15 and p.get("img"):
                b = _image_block(p["img"])
                if b:
                    content.append(b)
                    images += 1
    msg = anthropic.Anthropic().messages.create(model=cfg.get("claude_model", "claude-sonnet-5-5"), max_tokens=9000,
                                                messages=[{"role": "user", "content": content}])
    return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()


def _ours(state, ch):
    posts = sorted((p for p in state.get("posts", {}).values() if p.get("channel") == ch["id"]
                    and p.get("status") == "published"), key=lambda p: p.get("published", ""), reverse=True)[:10]
    return "; ".join(f"{p.get('format', 'Karussell')}: {p.get('line') or p.get('topic', '')}"
                     + (f" ({p['stats']})" if p.get("stats") else "") for p in posts)


def run(cfg, ch, state, log=print):
    """Holt alle Wettbewerber eines Kanals, schreibt Bericht + Kennzahlen. Gibt (Pfad, Kurzfazit) zurück."""
    names = handles(ch)
    if not names:
        raise RuntimeError(f"Keine Wettbewerber eingetragen (channels/{ch['id']}/competitors.txt)")
    summaries, missing = [], []
    for n in names:
        try:
            summaries.append(summarize(fetch(cfg, ch, n)))
        except Exception as e:
            missing.append(f"@{n}: {str(e)[:120]}")
            log(f"Wettbewerber @{n} nicht abrufbar: {e}")
    if not summaries:
        raise RuntimeError("Kein Wettbewerber abrufbar: " + "; ".join(missing))
    report = analyze(cfg, ch, summaries, _ours(state, ch))
    day = datetime.now(timezone.utc).date().isoformat()
    d = OUT / ch["id"]
    d.mkdir(parents=True, exist_ok=True)
    lines = [f"# Wettbewerbs-Analyse {ch['handle']} – {day}", "", report, "", "## Kennzahlen", "",
             "| Profil | Follower | Posts/Woche | ER Median % | Format-Mix |", "|---|---|---|---|---|"]
    for s in sorted(summaries, key=lambda s: s["er_median"], reverse=True):
        fol = f"{s['followers'] or 0:,}".replace(",", ".")
        mix = ", ".join(f"{k} {v}" for k, v in s["format_mix"].items())
        lines.append(f"| @{s['username']} | {fol} | {s['posts_per_week']} | {s['er_median']} | {mix} |")
    lines += ["", "## Stärkste Posts", ""]
    for s in summaries:
        for p in s["top"][:3]:
            lines.append(f"- @{s['username']} · {p['format']} · ER {p['er']} % · {p['date']} · {p['permalink']}")
    if missing:
        lines += ["", "## Nicht abrufbar (privat, kein Business-/Creator-Profil oder Name falsch)", ""] + [f"- {m}" for m in missing]
    path = d / f"{day}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    for s in summaries:
        for p in s["top"]:
            p.pop("img", None)   # CDN-Links laufen ab und gehören nicht ins Repo
    (d / "latest.json").write_text(json.dumps({"date": day, "profiles": summaries, "missing": missing},
                                              ensure_ascii=False, indent=1), encoding="utf-8")
    m = re.search(r"## Kurzfazit[^\n]*\n(.+?)(\n## |\Z)", report, re.S)
    return path, (m.group(1).strip() if m else report[:500])

"""Täglicher Kommentar-Spickzettel: frische Posts großer Accounts aus der Nische + Kommentar-Vorschläge per Telegram.

Gepostet wird NICHT automatisch – Dominik kommentiert selbst in der App (automatisches Kommentieren verstößt gegen
die Instagram-Regeln). Quelle: channels/<kanal>/competitors.txt (+ optional engage.txt), Abruf über Business Discovery.
Einstellungen je Kanal (settings.json): "engage_daily": true, "engage_hour": 8, "engage_count": 5
"""
import json, re, traceback
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIELDS_LIGHT = "username,followers_count,media.limit(6){caption,like_count,comments_count,permalink,timestamp,media_product_type}"
LANG = {"de": "Deutsch, du-Form, locker aber sachlich", "en": "English, natural and conversational"}


def _targets(ch):
    from .competitors import handles
    out = list(handles(ch))
    extra = ROOT / "channels" / ch["id"] / "engage.txt"
    if extra.exists():
        for line in extra.read_text(encoding="utf-8").splitlines():
            h = line.split("#")[0].strip().lstrip("@")
            if h and h not in out:
                out.append(h)
    return out


def _fetch(cfg, username):
    from .core import _graph, _ig_call, get_token
    via = cfg["channels_by_id"].get(cfg.get("discovery_channel", "onebetterthought"))
    data = _ig_call("GET", _graph(cfg, f"/{via['ig_user_id']}"),
                    fields=f"business_discovery.username({username}){{{FIELDS_LIGHT}}}", access_token=get_token(via))
    return data["business_discovery"]


def candidates(cfg, ch, seen, max_age_h=30, log=print):
    """Frische Posts (< max_age_h) aller Ziel-Accounts, sortiert nach Likes pro Stunde."""
    now = datetime.now(timezone.utc)
    out = []
    for u in _targets(ch):
        try:
            bd = _fetch(cfg, u)
        except Exception as e:
            log(f"  {u}: nicht abrufbar ({str(e)[:80]})")
            continue
        for m in (bd.get("media") or {}).get("data", []):
            ts = datetime.strptime(m["timestamp"][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
            age = (now - ts).total_seconds() / 3600
            if age > max_age_h or m.get("permalink") in seen:
                continue
            likes = m.get("like_count") or 0
            out.append({"user": bd.get("username", u), "followers": bd.get("followers_count") or 0,
                        "age_h": age, "likes": likes, "comments": m.get("comments_count") or 0,
                        "link": m.get("permalink"), "caption": (m.get("caption") or "")[:600],
                        "reel": m.get("media_product_type") == "REELS",
                        "score": likes / max(1.0, age) + (5 if age < 6 else 0)})
    out.sort(key=lambda x: -x["score"])
    # höchstens 2 Posts pro Account, damit es abwechslungsreich bleibt
    picked, per = [], {}
    for c in out:
        if per.get(c["user"], 0) >= 2:
            continue
        per[c["user"]] = per.get(c["user"], 0) + 1
        picked.append(c)
    return picked


def suggest(cfg, ch, posts):
    """Ein Claude-Aufruf: je Post ein konkreter, inhaltlicher Kommentar (ohne Eigenwerbung)."""
    import anthropic
    lang = LANG.get(ch.get("language", "de"), LANG["de"])
    items = "\n\n".join(f"[{i + 1}] @{p['user']}: {p['caption'][:500]}" for i, p in enumerate(posts))
    prompt = f"""Du hilfst dem Instagram-Account {ch['handle']} ({ch.get('name', '')}) beim Kommentieren unter Posts
größerer Accounts derselben Nische. Ziel: echte, inhaltliche Kommentare, die neugierig auf den Account machen.

Regeln für jeden Kommentar:
- Sprache: {lang}. 1–2 Sätze, max. 220 Zeichen.
- Bezieht sich konkret auf den Inhalt des Posts (eine eigene Beobachtung, eine Zahl, eine Gegenfrage oder Ergänzung).
- Keine Eigenwerbung, keine Links, kein „Follow me“, kein „Great post!“, keine Hashtags, höchstens 1 Emoji.
- Bei Aktien: keine Kauf-/Verkaufsempfehlung, keine Kursprognose.
- Wenn ein Post nichts hergibt (z. B. Gewinnspiel, reine Werbung): "skip".

Posts:
{items}

Antworte nur mit JSON: {{"comments": ["…", "…", …]}} in derselben Reihenfolge."""
    client = anthropic.Anthropic()
    for _ in range(3):
        msg = client.messages.create(model=cfg.get("claude_model", "claude-sonnet-5-5"), max_tokens=4000,
                                     messages=[{"role": "user", "content": prompt}])
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            continue
        try:
            c = json.loads(m.group(0)).get("comments") or []
            if len(c) == len(posts):
                return c
        except Exception:
            continue
    return [""] * len(posts)


def _ago(h):
    return f"vor {int(h * 60)} Min." if h < 1 else f"vor {int(h)} Std."


def daily(cfg, state, force=False, log=print):
    """Einmal pro Tag und Kanal ab engage_hour (Berliner Zeit). Gibt die Anzahl gesendeter Zettel zurück."""
    from .core import now, save_state, tg_text
    sent = 0
    for ch in cfg["channels"]:
        if not (ch.get("active") and ch.get("engage_daily")):
            continue
        last = state.setdefault("engage_last", {})
        today = now().date().isoformat()
        if not force and (last.get(ch["id"]) == today or now().hour < int(ch.get("engage_hour", 8))):
            continue
        last[ch["id"]] = today
        save_state(state)                      # nur ein Versuch pro Tag, auch bei Fehlern
        try:
            seen = set(state.setdefault("engage_seen", []))
            posts = candidates(cfg, ch, seen, log=log)
            posts = posts[: int(ch.get("engage_count", 5))]
            if not posts:
                log(f"{ch['handle']}: keine frischen Posts für den Kommentar-Zettel")
                continue
            comments = suggest(cfg, ch, posts)
            lines = [f"💬 Kommentar-Runde für {ch['handle']} (ca. 5 Min.)",
                     "Mit diesem Account einloggen, Post öffnen, Vorschlag anpassen und kommentieren. "
                     "Je früher, desto mehr Profilbesuche.\n"]
            n = 0
            for p, c in zip(posts, comments):
                if not c or c.strip().lower() == "skip":
                    continue
                n += 1
                lines.append(f"{n}) @{p['user']} · {_ago(p['age_h'])} · {p['likes']} Likes\n{p['link']}\n✏️ {c.strip()}\n")
            if not n:
                continue
            tg_text("\n".join(lines))
            state["engage_seen"] = (state["engage_seen"] + [p["link"] for p in posts])[-300:]
            save_state(state)
            sent += 1
        except Exception as e:
            traceback.print_exc()
            log(f"{ch['handle']}: Kommentar-Zettel fehlgeschlagen – {str(e)[:150]}")
    return sent

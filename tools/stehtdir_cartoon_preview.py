"""Probe: @stehtdir.zu-Karussells mit eigener Cartoon-Figur (postet nichts).

1. Figur-Vorlage (Referenzbild) erzeugen  2. Szenen mit derselben Figur  3. Folien rendern (docs/insta/stehtdirzu/preview-cartoon-*)
"""
import base64, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from autopilot import core, genai  # noqa: E402

STYLE = ("Modern flat cartoon illustration, clean bold dark outlines, soft cel shading, expressive friendly faces, "
         "warm cinematic lighting, slightly cozy, high quality editorial illustration like a webcomic. "
         "No text, no letters, no numbers, no logos, no watermark anywhere in the image.")
MASCOT = ("The main character: a friendly, confident young adult woman around 30 with a shoulder-length dark brown bob, "
          "a mustard-yellow beanie (#FFD43B), round black glasses, a black hoodie with a small yellow badge, "
          "dark jeans and white sneakers. Smart, a little cheeky, always on the side of ordinary people.")

CAROUSELS = {
    "a": {"caption": "Flug 3 Stunden zu spät? Dann steht dir je nach Strecke bis zu 600 € zu – egal, was das Ticket gekostet hat. ✈️\n\nKeine Rechtsberatung im Einzelfall.",
          "hashtags": ["#fluggastrechte", "#flugverspätung", "#verbraucherrechte", "#stehtdirzu"],
          "slides": [
        {"type": "scene_cover", "kicker": "FLUGGASTRECHTE", "title": "Flug *3 Stunden* zu spät?",
         "body": "Dann steht dir Geld zu. So holst du es dir.",
         "scene": "At an airport gate. A big departure board above shows a flight in red as delayed (only red symbols, no readable text). Other passengers slump bored on the seats. The main character stands in front, holding her phone and a boarding pass, raising one eyebrow, determined. Keep the lower 40% of the image calm (floor, seats) for text overlay."},
        {"type": "scene", "title": "Bis zu *600 €* pro Person",
         "body": "250 € bis 1.500 km, 400 € bis 3.500 km, 600 € darüber. Egal, was das Ticket gekostet hat.",
         "scene": "At an airline service counter. A tired airline clerk in uniform shrugs apologetically. The main character leans on the counter, calm and confident, holding a folder of documents. Lower 40% calm for text."},
        {"type": "point", "label": "WICHTIG", "contra": "„Streik – da können wir nichts machen.“",
         "title": "Streik der *eigenen* Crew zählt meist nicht",
         "body": "Streikt das Personal der Airline selbst, gilt das in der Regel nicht als außergewöhnlicher Umstand. Anders bei Unwetter oder Streik der Fluglotsen."},
        {"type": "list", "title": "So holst du *dein Geld*",
         "items": ["Ankunftszeit am Ziel festhalten", "Bordkarte und Buchung aufheben", "Airline schriftlich auffordern – mit Frist", "Keine Reaktion? Verbraucherzentrale fragen"]},
        {"type": "scene", "title": "Kein Geschenk. *Dein Recht.*", "body": "Speichern, bevor du es brauchst.",
         "scene": "The main character at home on a cozy sofa in the evening, smiling, looking at her phone which shows a big green checkmark and a small stack of coins floating above it. Warm lamp light. Lower 40% calm for text."},
    ]},
    "b": {"caption": "Zug 60 Minuten zu spät? Dann gibt es 25 % vom Fahrpreis zurück, ab 120 Minuten 50 %. 🚆\n\nKeine Rechtsberatung im Einzelfall.",
          "hashtags": ["#bahn", "#fahrgastrechte", "#verbraucherrechte", "#stehtdirzu"],
          "slides": [
        {"type": "scene_cover", "kicker": "FAHRGASTRECHTE", "title": "Zug *60 Minuten* zu spät?",
         "body": "Dann gibt es Geld zurück. Die meisten holen es sich nie.",
         "scene": "On a crowded, grey train platform in winter. A display board above shows a delay with only red symbols (no readable text). Commuters look annoyed at their watches. The main character stands calmly with a coffee to go and her phone, smirking knowingly. Lower 40% calm for text."},
        {"type": "scene", "title": "*25 %* ab 60, *50 %* ab 120 Minuten",
         "body": "Gemessen wird die Verspätung am Ziel. Gilt auch für Pendler mit Zeitkarte.",
         "scene": "Inside a train, the main character sits by the window, relaxed, typing on her phone, while the passenger next to her sighs dramatically. Lower 40% calm for text."},
        {"type": "point", "label": "WICHTIG", "contra": "„Streik – da gibt es nichts.“",
         "title": "Streik ist *keine* höhere Gewalt",
         "body": "Bei Streik bekommst du deine Entschädigung. Keine gibt es seit 2023 bei höherer Gewalt wie extremem Unwetter oder Personen im Gleis."},
        {"type": "list", "title": "So holst du *dein Geld*",
         "items": ["Verspätung am Ziel festhalten", "Ticket aufheben", "Antrag innerhalb von 3 Monaten stellen", "Unter 4 € wird nichts ausgezahlt"]},
        {"type": "scene", "title": "Klein? Läppert sich.", "body": "Speichern, bevor der nächste Zug zu spät kommt.",
         "scene": "The main character at home putting a few coins into a big glass jar that is already half full, smiling proudly. Warm evening light. Lower 40% calm for text."},
    ]},
}

cfg = core.load_config()
ch = cfg["channels_by_id"]["stehtdirzu"]
model = genai.pick(genai.list_models(), genai.IMAGE_MODELS, ["image"])
out = ROOT / "docs" / "insta" / "stehtdirzu" / "preview-cartoon"
out.mkdir(parents=True, exist_ok=True)
ref = genai.image(f"{STYLE}\nCharacter reference sheet on a plain off-white background: {MASCOT} "
                  "Show her full body in a front view and a three-quarter view, standing confidently, arms crossed in one pose.",
                  model, aspect="1:1", what="Figur-Vorlage")
(out / "figur.jpg").write_bytes(ref)
for key, c in CAROUSELS.items():
    slides = []
    for s in c["slides"]:
        s = dict(s)
        if s.get("scene"):
            img = genai.image(f"{STYLE}\n{MASCOT}\nUse exactly the same character as in the reference image (face, hair, "
                              f"yellow beanie, glasses, hoodie).\nScene: {s.pop('scene')}", model,
                              refs=[("image/jpeg", ref)], aspect="4:5", what="Cartoon-Szene")
            s["img"] = "data:image/jpeg;base64," + base64.b64encode(img).decode()
        slides.append(s)
    data = {"slides": slides, "caption": c["caption"], "hashtags": c["hashtags"]}
    paths, urls = core.render_post(cfg, ch, data, f"preview-cartoon-{key}")
    (ROOT / "docs" / "insta" / "stehtdirzu" / f"preview-cartoon-{key}" / "data.json").unlink(missing_ok=True)
    print(key, urls)
print("Kosten diesen Monat:", genai.spent_eur())
try:
    core.tg_text("🎨 Cartoon-Probe @stehtdir.zu fertig (nichts gepostet): docs/insta/stehtdirzu/preview-cartoon-a / -b")
except Exception as e:
    print("Telegram:", e)

"""Probe-Erzeugung für den neuen @onebetterthought-Look (läuft im GitHub-Workflow 'Media', nicht im Autopilot).

python tools/media_probe.py models    -> listet verfügbare Bild-/Video-Modelle (kostenlos)
python tools/media_probe.py anchors   -> 8 Kandidaten für Ankerbilder (ca. 0,50 €)
python tools/media_probe.py video     -> 1 Test-Video aus dem Ankerbild "boxer" (ca. 0,65 €)
Ergebnisse landen in data/obt/ (öffentliches Repo: nur Bilder, keine Zugangsdaten).
"""
import io, json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from autopilot import genai  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "data" / "obt"

STYLE = ("Cinematic black and white photograph, shot on 35mm film (Kodak Tri-X 400), deep inky blacks, soft natural "
         "film grain, low-key lighting with a strong rim light, shallow depth of field, quiet and emotional mood, "
         "minimal composition with generous dark negative space in the upper third, vertical 9:16 frame. "
         "Photorealistic, award-winning cinematography. No text, no letters, no watermark, no logos. "
         "Faces never in sharp focus or turned away from camera.")

ANCHORS = [
    ("regenfenster", "A man seen from behind, standing at a tall rain-streaked window at night, blurred city lights outside, his silhouette dark against the glass."),
    ("boxer", "A boxer sitting alone on a wooden bench in an empty old gym, head lowered, hands wrapped, a single hard light from above, dust in the air."),
    ("laeufer", "A lone runner on an empty coastal road at dawn, thick fog, the figure small in the frame, long road leading into the mist."),
    ("haende", "Close-up of hands slowly wrapping boxing tape around knuckles, dramatic side light, sweat on the skin."),
    ("grat", "A lone figure standing on a mountain ridge above a sea of clouds, backlit by the low sun, wind in the coat."),
    ("statue", "A weathered marble statue of an ancient Roman philosopher, half the face in deep shadow, rain drops running down the stone."),
    ("bettkante", "A person sitting on the edge of a bed at 4 a.m., elbows on knees, pale window light falling across the floor, the room otherwise dark."),
    ("strasse", "An empty city street at night after rain, wet asphalt reflecting a single streetlamp, one person walking away in the distance."),
]


def to_jpg(b, width=1080, q=88):
    from PIL import Image
    im = Image.open(io.BytesIO(b)).convert("L").convert("RGB")
    if im.width > width:
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    buf = io.BytesIO(); im.save(buf, "JPEG", quality=q)
    return buf.getvalue()


def main(job):
    OUT.mkdir(parents=True, exist_ok=True)
    models = genai.list_models()
    (OUT / "models.json").write_text(json.dumps(models, indent=1))
    img_model = genai.pick(models, genai.IMAGE_MODELS, ["image"])
    vid_model = genai.pick(models, genai.VIDEO_MODELS, ["omni"]) or genai.pick(models, [], ["veo"])
    print("Bildmodell:", img_model, "| Videomodell:", vid_model)
    (OUT / "chosen.json").write_text(json.dumps({"image": img_model, "video": vid_model}, indent=1))
    if job == "models":
        return
    if job == "breath_test":
        import wave
        import numpy as np, soundfile as sf
        from autopilot.obt import render as R
        d = OUT / "voices"
        d.mkdir(parents=True, exist_ok=True)
        lines = ["Again is not zero.", "You lost, yes. But you did not leave empty.", "Zero has no lessons. Again always does."]
        for i, line in enumerate(lines):
            pcm, sr = genai.speech(line, "Charon", "", what="Atemtest")
            with wave.open(str(d / f"breath_raw_{i}.wav"), "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes(pcm)
            v = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768
            sf.write(d / f"breath_clean_{i}.wav", R._tame_breaths(v, sr), sr)
            print("Atemtest", i, round(len(v) / sr, 1), "s")
        return
    if job == "voices_test":
        import wave
        d = OUT / "voices"
        d.mkdir(parents=True, exist_ok=True)
        line = "Their pace is not yours."
        sysi = ("You are a voice actor. Read ONLY the user's text aloud, nothing else. Delivery: epic movie trailer "
                "narrator, very deep, slow and resonant, with quiet intensity.")
        variants = {"plain": dict(style=""), "system": dict(style="", system=sysi),
                    "say": dict(style="", system=""), }
        for k, kw in variants.items():
            txt = line if k != "say" else f"Say slowly and deeply: {line}"
            try:
                pcm, sr = genai.speech(txt, "Charon", what=f"Stimmtest {k}", **kw)
                with wave.open(str(d / f"test_{k}.wav"), "wb") as w:
                    w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes(pcm)
                print("Stimmtest", k, round(len(pcm) / 2 / sr, 1), "s")
            except Exception as e:
                print("Stimmtest fehlgeschlagen", k, e)
        return
    if job == "voices_epic":
        import wave
        d = OUT / "voices"
        d.mkdir(parents=True, exist_ok=True)
        line = "Nobody is coming to save you. Get up anyway. That is where self-respect begins."
        styles = {
            "trailer": ("You are the narrator of an epic movie trailer. Speak in a very deep, slow, resonant voice with "
                        "gravitas and quiet intensity. Long, dramatic pauses between sentences. Lower your pitch at the "
                        "end of each sentence. Weighty, cinematic, almost whispered power – never cheerful, never fast."),
            "warrior": ("Speak like an old, battle-scarred commander addressing his soldiers before dawn: low, grave, "
                        "controlled, every word deliberate and heavy. Pause after each sentence as if the words cost "
                        "something. Calm but unshakable. Slow tempo."),
        }
        for v in ["Charon", "Algenib"]:
            for sk, st in styles.items():
                try:
                    pcm, sr = genai.speech(line, v, st, what=f"Stimmprobe {v} {sk}")
                    with wave.open(str(d / f"epic_{v}_{sk}.wav"), "wb") as w:
                        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes(pcm)
                    print("Stimme ok:", v, sk)
                except Exception as e:
                    print("Stimme fehlgeschlagen:", v, sk, e)
        return
    if job == "voices":
        import wave
        d = OUT / "voices"
        d.mkdir(parents=True, exist_ok=True)
        style = ("Read this like a calm, deep-voiced mentor in a black-and-white film: slow, low, controlled, "
                 "a little hard, with short pauses between the sentences. Never cheerful.")
        line = ("Nobody is coming to save you. Get up anyway. That is where self-respect begins.")
        for v in ["Charon", "Orus", "Algenib", "Gacrux", "Enceladus", "Alnilam", "Iapetus", "Fenrir"]:
            try:
                pcm, sr = genai.speech(line, v, style, what=f"Stimmprobe {v}")
                with wave.open(str(d / f"gemini_{v}.wav"), "wb") as w:
                    w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes(pcm)
                print("Stimme ok:", v)
            except Exception as e:
                print("Stimme fehlgeschlagen:", v, e)
        return
    if job == "anchors":
        d = OUT / "anchors"; d.mkdir(exist_ok=True)
        done = []
        for name, subject in ANCHORS:
            try:
                b = genai.image(f"{subject}\n\n{STYLE}", img_model, size="1K", what=f"Anker {name}")
            except genai.GenAILimit as e:
                print(e); break
            except Exception as e:
                print(f"{name}: {e}"); continue
            p = d / f"{name}.jpg"
            p.write_bytes(to_jpg(b))
            done.append(str(p))
            print("ok", name)
        print(f"{len(done)} Ankerbilder, KI-Kosten diesen Monat: {genai.spent_eur():.2f} €")
        try:
            from autopilot.core import tg_album, tg_text
            tg_text(f"🎨 {len(done)} Ankerbilder für @onebetterthought sind fertig – such dir 3–4 aus.")
            tg_album(done[:10])
        except Exception as e:
            print("Telegram:", e)


    if job == "video":
        d = OUT / "video"; d.mkdir(exist_ok=True)
        frame = (OUT / "anchors" / "boxer.jpg").read_bytes()
        prompt = ("Animate this black and white photograph with slow, realistic cinematic motion. The boxer breathes "
                  "heavily, shoulders slowly rising and falling, head still lowered. Dust drifts slowly through the light "
                  "beam, the hanging lamp flickers very subtly. Very slow camera push-in. Keep the exact look of the "
                  "photo: black and white 35mm film, deep blacks, film grain. No text, no cuts, one continuous shot.")
        b = genai.video(prompt, vid_model, first_frame=("image/jpeg", frame), seconds=8, what="Test-Video boxer")
        (d / "boxer.mp4").write_bytes(b)
        print(f"Video: {len(b)//1024} KB, KI-Kosten diesen Monat: {genai.spent_eur():.2f} €")
        try:
            from autopilot.core import _tg
            import os
            with open(d / "boxer.mp4", "rb") as f:
                _tg("sendVideo", data={"chat_id": os.getenv("TELEGRAM_CHAT_ID"), "caption": "🎬 Test-Video aus dem Boxer-Bild"},
                    files={"video": f})
        except Exception as e:
            print("Telegram:", e)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "models")

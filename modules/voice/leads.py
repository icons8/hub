"""The leads the hub has of its own (spec d4704025): a few seconds of speech in each language of the catalogs, heard before
the person's first words of a talk. Those have no speech of their own before them, and a first short word alone is taken
for another language ("yes" in Russian came out as "Dach.", "Ta.", "The."); after the lead it comes in the letters of its
language or not at all.

The speech is synthesized (eSpeak NG, tools/voice_leads.py: no person's voice is in it), one file a language:
modules/voice/leads/<language>.pcm.z - PCM, 16 kHz, 16 bits, one channel, packed by zlib with nothing lost: the very sound
the texts were chosen by (squeezed as the page's sound is, four bits a sample, the same lead was made out in other words).
What is said in it is the catalog's text `voice.lead` of that language: the recognition makes out the lead together with
the person's words, and the lead is cut out by its text (stream.beyond). leads.json keeps, for each file, the mark of the
text it was made from: a text changed since has no sound of its own, and the first words are heard alone, as before."""
import hashlib
import json
import os
import zlib

from modules.voice import sound

FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "leads")
KEY = "voice.lead"
MOST = 6 * sound.RATE * 2   # bytes of a lead's sound: no more is taken out of a file, whatever it says of itself


def mark(text):
    """The mark of a text in leads.json."""
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()[:16]


def _made():
    try:
        with open(os.path.join(FOLDER, "leads.json"), encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def built(language, text):
    """(PCM, what is said in it) of the hub's own lead in this language (its base code: pt, zh), None - it has none, or
    none made from this text. text - the catalog's `voice.lead` in the hub's language."""
    made = _made().get(language)
    if not isinstance(made, dict) or not text or made.get("text") != mark(text):
        return None
    try:
        with open(os.path.join(FOLDER, f"{language}.pcm.z"), "rb") as f:
            pcm = zlib.decompressobj().decompress(f.read(MOST), MOST)
    except (OSError, zlib.error):
        return None
    return (pcm[:len(pcm) // 2 * 2], text) if len(pcm) > 1 else None

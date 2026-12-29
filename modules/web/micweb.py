"""The microphone's sound as a page sends it, a piece in a request's JSON: `pcm` - base64 of PCM, 16 kHz, 16 bits, one channel;
or `adpcm` - the same squeezed four times, `size` - its samples (modules/voice/sound.py). For voice control (diveweb.py) and the
draft of a dictation (draftweb.py)."""
import base64
import binascii

from modules.voice import sound

PCM_MAX = 200_000     # base64 characters of a piece of the sound: four seconds of it


def count(v):
    """The number, or 0 where it is not one: whole, not negative."""
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0


def decoded(text):
    """base64 of a piece -> its bytes; None - it is not one, or too long."""
    if not isinstance(text, str) or len(text) > PCM_MAX:
        return None
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        return None


def sound_of(body):
    """-> the PCM of a piece, or None - no sound in it."""
    packed, size = "adpcm" in body, body.get("size")
    raw = decoded(body.get("adpcm" if packed else "pcm"))
    if raw is None or not packed:
        return raw
    return sound.spread(raw, size) if count(size) == size and not isinstance(size, bool) else None

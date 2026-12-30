"""The hub's own leads of voice control (modules/voice/leads.py): a few seconds of synthesized speech for each language of
the catalogs, made anew from the catalog's text `voice.lead`.

    python3 tools/voice_leads.py [language ...]     - all of them, or these (catalog codes: ru, pt-BR)

The voice is eSpeak NG (https://github.com/espeak-ng/espeak-ng), a formant synthesizer: no person's voice and no recorded
speech is in what it says. It is not a part of the hub and is not shipped with it - only the sound made here is, and the
license of the program (GPL-3.0-or-later) does not reach what the program says (THIRD-PARTY-NOTICES.md). To run this:
`pip install espeakng-loader` (the library with its data, 1.52.0 here) and ffmpeg on the PATH.

Two languages the recognition did not make out in that voice, and their leads are said by Piper voices
(https://huggingface.co/rhasspy/piper-voices): Arabic by ar_JO-clartts-medium (trained on the ClArTTS recordings, CC BY 4.0:
the credit is in THIRD-PARTY-NOTICES.md), Russian by ru_RU-denis-medium (CC0). For them: `pip install piper-tts` (1.9.3
here) and the two files of the voice in the folder PIPER_VOICES. Such a voice says a text a little differently each time: the
sound in the repository is the one that was heard.

A text is chosen by what the recognition makes of the sound, not by how it reads: the lead is cut out of what is heard by
its words (modules/voice/stream.py beyond), so the catalog has the words the recognition writes, and a text it heard in
another way each time was not taken. The sound is kept as it is made, nothing lost: squeezed, the same lead was heard in
other words. After a change of a text here: hear the new sound a few times with the recognition voice control has in that
language (modules/voice/control.py), alone and with a short word after it, laid out as the stream lays it out.

stdlib and the things above; nothing of a running hub is touched."""
import array
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import wave
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from modules.voice import leads, sound  # noqa: E402

# catalog code -> the eSpeak NG voice, words a minute (slower where the recognition lost words at the usual pace); the Piper
# voice, None
VOICES = {"ar": ("ar_JO-clartts-medium", None), "de": ("de", 150), "en": ("en-us", 150), "es": ("es", 150), "fr": ("fr", 150), "hi": ("hi", 120),
          "ja": ("ja", 150), "ko": ("ko", 150), "pt-BR": ("pt-br", 150), "ru": ("ru_RU-denis-medium", None), "tr": ("tr", 150), "uk": ("uk", 130),
          "zh-CN": ("cmn", 150)}
# what is given to the synthesizer where it is not the catalog's text: eSpeak NG reads Japanese written in kana alone, and
# the recognition writes the same words as the catalog has them
SAY = {"ja": "\u3053\u3093\u306b\u3061\u306f\u3002\u304d\u3087\u3046\u306f \u306b\u307b\u3093\u3054\u3067 \u306f\u306a\u3057\u307e\u3059\u3002"}
QUIET = 300   # a sample under this at either end is silence, and is cut off


_ONE = []   # the synthesizer of this run: the library, its rate, what it has said, and the callback it keeps calling


def _espeak():
    if not _ONE:
        import espeakng_loader
        lib, got = ctypes.CDLL(espeakng_loader.get_library_path()), array.array("h")
        rate = lib.espeak_Initialize(1, 0, espeakng_loader.get_data_path().encode(), 0)   # (the sound is given back, not played)

        def take(wav, n, events):   # 0 - go on
            if wav and n > 0:
                got.extend(wav[:n])
            return 0
        heard = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.POINTER(ctypes.c_short), ctypes.c_int, ctypes.c_void_p)(take)
        lib.espeak_SetSynthCallback(heard)
        _ONE.extend((lib, rate, got, heard))
    return _ONE[:3]


def _said(voice, pace, text, raw):
    """The text said by eSpeak NG, into the file raw."""
    lib, rate, got = _espeak()
    del got[:]
    if lib.espeak_SetVoiceByName(voice.encode()):
        raise SystemExit(f"eSpeak NG has no voice {voice}")
    lib.espeak_SetParameter(1, pace, 0)
    data = text.encode("utf-8")
    lib.espeak_Synth(data, len(data) + 1, 0, 0, 0, 1, None, None)
    lib.espeak_Synchronize()
    with wave.open(raw, "wb") as f:
        f.setnchannels(1), f.setsampwidth(2), f.setframerate(rate), f.writeframes(got.tobytes())


def _read(voice, text, raw):
    """The text said by a Piper voice (its .onnx and .onnx.json in the folder PIPER_VOICES), into the file raw."""
    model = os.path.join(os.environ.get("PIPER_VOICES") or ".", voice + ".onnx")
    subprocess.run([sys.executable, "-m", "piper", "-m", model, "-f", raw], input=text.encode("utf-8"), check=True, capture_output=True)


def speech(voice, pace, text):
    """PCM of the text said by that voice: 16 kHz, 16 bits, one channel, no silence at its ends. pace None - a Piper voice."""
    with tempfile.TemporaryDirectory() as tmp:
        raw, out = os.path.join(tmp, "raw.wav"), os.path.join(tmp, "out.wav")
        if pace is None:
            _read(voice, text, raw)
        else:
            _said(voice, pace, text, raw)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", raw, "-ar", str(sound.RATE), "-ac", "1", out], check=True)
        with wave.open(out, "rb") as f:
            pcm = array.array("h", f.readframes(f.getnframes()))
    loud = [i for i, s in enumerate(pcm) if abs(s) > QUIET]
    return pcm[loud[0]:loud[-1] + 1].tobytes() if loud else b""


def main(argv):
    path = os.path.join(leads.FOLDER, "leads.json")
    try:
        with open(path, encoding="utf-8") as f:
            made = json.load(f)
    except OSError:
        made = {}
    os.makedirs(leads.FOLDER, exist_ok=True)
    for code in argv or sorted(VOICES):
        with open(os.path.join(ROOT, "i18n", f"{code}.json"), encoding="utf-8") as f:
            text = json.load(f).get(leads.KEY)
        if not text:
            raise SystemExit(f"{code}: the catalog has no {leads.KEY}")
        voice, pace = VOICES[code]
        base = code.split("-")[0].lower()   # as modules/voice/install.py base names a language
        pcm = speech(voice, pace, SAY.get(base, text))
        packed = zlib.compress(pcm, 9)
        with open(os.path.join(leads.FOLDER, f"{base}.pcm.z"), "wb") as f:
            f.write(packed)
        made[base] = {"text": leads.mark(text), "voice": voice, "pace": pace, "seconds": round(len(pcm) / 2 / sound.RATE, 1)}
        print(f"{code}: {made[base]['seconds']} s, {len(packed)} bytes")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(dict(sorted(made.items())), f, indent=1)
        f.write("\n")


if __name__ == "__main__":
    main(sys.argv[1:])

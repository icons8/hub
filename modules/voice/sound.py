"""How a sound sounds, by its frequencies: a voice has its vowels under a thousand hertz and its consonants above. A sound with
nothing above - a microphone behind a closed lid, a voice the browser has taken for an echo - is muffled: no recognition makes
out of it the words that were said, and some make up words that were not. PCM, 16 bits, one channel."""
import cmath
import math

RATE = 16000
# Hz: a voice has its vowels in the first two and its consonants above them
BANDS = ((60, 300), (300, 1000), (1000, 2000), (2000, 4000), (4000, 7500))
DULL = 30      # dB the voice's consonants (1-4 kHz) may be under its vowels (60-1000 Hz); more - muffled. Clean speech
               # has up to 13-17 between them, a word of low sounds alone ("uh-huh") more; a microphone behind a lid 32-50
SILENT = -70   # dB: under it there is no sound to tell of


def _spectrum(frame):
    """The power of each frequency of a frame (its length a power of two), by the fast Fourier transform."""
    n = len(frame)
    x = [complex(frame[int(f"{i:0{n.bit_length() - 1}b}"[::-1], 2)]) for i in range(n)]
    size = 2
    while size <= n:
        turn = [cmath.exp(-2j * cmath.pi * k / size) for k in range(size // 2)]
        for at in range(0, n, size):
            for k in range(size // 2):
                a, b = x[at + k], x[at + k + size // 2] * turn[k]
                x[at + k], x[at + k + size // 2] = a + b, a - b
        size *= 2
    return [abs(v) ** 2 for v in x[:n // 2]]


def bands(pcm, rate=RATE, frame=1024, most=24):
    """How loud a sound (PCM, 16 bits) is in each of BANDS: dB, where a sine of the full height is -3; -120 - nothing there.
    Up to `most` frames of it, spread over its whole length. None - shorter than a frame."""
    view = memoryview(bytes(pcm[:len(pcm) // 2 * 2])).cast("h")
    count = len(view) // frame
    if not count:
        return None
    hann = [0.5 - 0.5 * math.cos(2 * math.pi * i / frame) for i in range(frame)]
    weight, power = sum(w * w for w in hann), [0.0] * len(BANDS)
    picked = [i * count // min(count, most) for i in range(min(count, most))]
    for f in picked:
        got = _spectrum([view[f * frame + i] / 32768 * hann[i] for i in range(frame)])
        for b, (lo, hi) in enumerate(BANDS):
            power[b] += 2 * sum(got[lo * frame // rate:hi * frame // rate + 1]) / (frame * weight)
    return [round(10 * math.log10(max(p / len(picked), 1e-12)), 1) for p in power]


def muffled(pcm, rate=RATE):
    """There is a sound, and it has nothing where the consonants of a voice are: next to nothing over a thousand hertz
    against what is under it."""
    got = bands(pcm, rate, most=8)
    if not got:
        return False
    low, high = max(got[0], got[1]), max(got[2], got[3])
    return low > SILENT and low - high > DULL


# the letters a language is written in, for telling a word of the hub's language from one the recognition made up
_SCRIPTS = {"ru": "\u0400-\u04ff", "uk": "\u0400-\u04ff", "ar": "\u0600-\u06ff", "hi": "\u0900-\u097f", "ja": "\u3040-\u30ff\u4e00-\u9fff",
            "zh": "\u4e00-\u9fff", "ko": "\uac00-\ud7af"}


def native(text, language):
    """The text is written in the letters of this language (most of its letters are): a word the recognition made out, not
    a name or a word of another language that it makes up from a sound with nothing in it. A language written in Latin
    letters cannot be told so: every text is taken for its own."""
    import re
    letters = [c for c in text if c.isalpha()]
    own = _SCRIPTS.get((language or "").split("-")[0].lower())
    if not own or not letters:
        return bool(letters)
    return sum(bool(re.match(f"[{own}]", c)) for c in letters) * 2 > len(letters)

"""How a sound sounds, by its frequencies: a voice has its vowels under a thousand hertz and its consonants above. A sound with
nothing above - a microphone behind a closed lid, a voice the browser has taken for an echo - is muffled: no recognition makes
out of it the words that were said, and some make up words that were not. PCM, 16 bits, one channel."""
import array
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


def scripted(language):
    """The language is written in letters of its own, not in Latin ones: a text of it is told from another's by them."""
    return bool(_SCRIPTS.get((language or "").split("-")[0].lower()))


def native(text, language):
    """The text is written in the letters of this language (most of its letters are): a word the recognition made out, not
    a name or a word of another language that it makes up from a sound with nothing in it. A language written in Latin
    letters cannot be told so: every text is taken for its own."""
    import re
    letters = [c for c in text if c.isalpha()]
    own = _SCRIPTS.get((language or "").split("-")[0].lower())
    if not own or not letters:
        return bool(letters) or any(c.isdigit() for c in text)   # ("2" is the number of an option in any language)
    return sum(bool(re.match(f"[{own}]", c)) for c in letters) * 2 > len(letters)


# The sound as it comes from the page: four bits a sample instead of sixteen (IMA ADPCM), a quarter of the traffic - on a
# phone the stream of a talk is the phone's network. A piece begins with the state it is told from (the sample before it,
# two bytes, and the step, one), so each is told by itself: one that never came spoils no other.
_STEPS = (7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143, 157, 173,
          190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066,
          2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818,
          18500, 20350, 22385, 24623, 27086, 29794, 32767)
_TURNS = (-1, -1, -1, -1, 2, 4, 6, 8)


def spread(data, size):
    """A squeezed piece (modules/web/static/js/tape.js squeeze) -> its PCM, `size` samples; None - it is not one."""
    if len(data) < 3 or not 0 <= size <= (len(data) - 3) * 2 or data[2] > 88:
        return None
    pred, index, out = int.from_bytes(data[:2], "little", signed=True), data[2], array.array("h")
    for i in range(size):
        code = data[3 + (i >> 1)] >> 4 if i & 1 else data[3 + (i >> 1)] & 15
        step = _STEPS[index]
        d = (step >> 3) + (step if code & 4 else 0) + (step >> 1 if code & 2 else 0) + (step >> 2 if code & 1 else 0)
        pred = max(-32768, min(32767, pred - d if code & 8 else pred + d))
        index = max(0, min(88, index + _TURNS[code & 7]))
        out.append(pred)
    return out.tobytes()


def squeeze(pcm, state=None):
    """PCM -> a squeezed piece, as the page makes it (for the tests and the probes of this side). state - [the sample, the
    step] the piece before ended in; it is moved on."""
    a, state = array.array("h"), [0, 0] if state is None else state
    a.frombytes(bytes(pcm[:len(pcm) // 2 * 2]))
    pred, index = state
    out = bytearray(pred.to_bytes(2, "little", signed=True) + bytes([index]) + bytes((len(a) + 1) // 2))
    for i, s in enumerate(a):
        step, diff, code = _STEPS[index], s - pred, 0
        if diff < 0:
            code, diff = 8, -diff
        d = step >> 3
        for bit, part in ((4, step), (2, step >> 1), (1, step >> 2)):
            if diff >= part:
                code, diff, d = code | bit, diff - part, d + part
        pred = max(-32768, min(32767, pred - d if code & 8 else pred + d))
        index = max(0, min(88, index + _TURNS[code & 7]))
        out[3 + (i >> 1)] |= code << 4 if i & 1 else code
    state[0], state[1] = pred, index
    return bytes(out)

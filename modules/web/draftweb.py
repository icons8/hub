"""The draft of a dictation on the page: the words in the message field while the person still speaks (modules/voice/draft.py;
the setting voice.live, off by default). The recording itself and its exact text go their own way, as without a draft: POST
/api/voice after the stop, with the draft's `draft` id in it.

- the snapshot's voice_draft: true - the setting is on and the recognition of this hub can give a draft; the page does not
  ask which recognition it is;
- POST /api/voice/draft {id, pieces: [{n, pcm | adpcm + size, still}]} -> {text, off?} - the next pieces of the
  microphone's sound (micweb.py; n - the piece's number, in order; still - ms since the last loud moment, none before the
  first) and the words so far. A piece that came already is not taken twice. off - no more words will come: "busy" (another
  recording has the draft: one process holds the model, not two), "gap" (a piece never came), "disabled", or why the
  recognition ended it (slow, changed, died);
- POST /api/voice/draft {id, stop: true} - the recording is over, or cancelled.

The sound is kept in memory, for the time of the recording. The exact text never waits for a draft: its process is ended,
and the lock of the recognition with it, before the exact recognition starts, whichever request comes first."""
import re
import sys
import threading

from modules.voice import draft
from modules.voice import transcribe as voice
from modules.web import micweb

PATHS = ("/api/voice/draft",)
ID = re.compile(r"[0-9a-f]{16}")
PIECES = 64     # in one request at most
LEFT = 3        # s without a word from a page: its draft gives way to another recording (it was reloaded, or closed)
OVER = 16       # recordings that are over, remembered: a request of one still on its way does not begin its draft anew
_lock = threading.Lock()
_now = None     # the recording that has the draft
_over = []


class _Recording:
    def __init__(self, id_, words):
        self.id, self.words, self.next, self.samples = id_, words, 0, 0


def wanted(cfg):
    return ((cfg or {}).get("voice") or {}).get("live") is True


def field(web, cfg, voice_on):
    """The snapshot's part. voice_on - the hub has a recognition."""
    return {"voice_draft": True} if voice_on and wanted(cfg) and draft.opener(cfg, web.state_dir) else {}


def act(web, body):
    id_ = body.get("id")
    if not isinstance(id_, str) or not ID.fullmatch(id_):
        return 400, {"error": "id"}
    if body.get("stop") is True:
        over(id_)
        return 200, {"ok": True}
    got = _pieces(body.get("pieces"))
    if got is None:
        return 400, {"error": "pieces"}
    with _lock:
        rec, off = _recording(web, id_)
        if off:
            return 200, {"text": "", "off": off}
        for n, pcm, still in got:
            if n > rec.next:   # the words before the hole and after it put together are a phrase nobody said
                _end("gap")
                return 200, {"text": rec.words.text(), "off": "gap"}
            if n == rec.next:
                rec.words.feed(pcm, still)
                rec.next, rec.samples = n + 1, rec.samples + len(pcm) // 2
        why = rec.words.off()
        return 200, {"text": rec.words.text(), **({"off": why} if why else {})}


def exact(web, body):
    """POST /api/voice: the draft of this recording ends, then its exact text."""
    if isinstance(body.get("draft"), str):
        over(body["draft"])
    return web.transcribe(body)


def over(id_):
    with _lock:
        if _now and _now.id == id_:
            _end("over")
        elif id_ not in _over:
            _remember(id_)


def _recording(web, id_):
    """-> (the recording that has the draft, "") or (None, why this one has none)."""
    global _now
    if _now and _now.id == id_:
        return _now, ""
    if id_ in _over:
        return None, "over"
    if _now and not _now.words.off() and _now.words.quiet() < LEFT:
        return None, "busy"
    cfg = web.config()
    opener = draft.opener(cfg, web.state_dir) if wanted(cfg) and voice.enabled(cfg, state=web.state_dir) else None
    if not opener:
        return None, "disabled"
    if _now:
        _end("left")
    _now = _Recording(id_, opener())
    return _now, ""


def _end(why):
    global _now
    rec, _now = _now, None
    off = rec.words.off()   # why it ended by itself, before this end of it
    rec.words.stop()
    _remember(rec.id)
    print(f"voice draft: {rec.samples / draft.RATE:.1f} s of sound, {rec.words.passes()}, {off or why}", file=sys.stderr, flush=True)


def _remember(id_):
    _over.append(id_)
    del _over[:-OVER]


def _pieces(pieces):
    """-> [(its number, its PCM, ms since the last loud moment or None)], or None - one of them is no piece of sound."""
    if not isinstance(pieces, list) or not 0 < len(pieces) <= PIECES:
        return None
    got = []
    for x in pieces:
        pcm = micweb.sound_of(x) if isinstance(x, dict) else None
        if pcm is None or micweb.count(x.get("n")) != x.get("n"):
            return None
        got.append((x["n"], pcm[:len(pcm) // 2 * 2], None if x.get("still") is None else micweb.count(x["still"])))
    return got

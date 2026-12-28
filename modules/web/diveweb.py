"""Voice control of the page (specs d4041261, d4704025; the bundled plugin "dive"): the page's way to the hub's own
recognition of speech, the one its dictation has (modules/voice/transcribe.py), and to the model that runs the hub by the
person's words (modules/voice/talk.py). The page finds by itself when somebody speaks and records the phrase; nothing
listens to the microphone but the page. While the plugin is off, as it is by default, nothing starts or goes on: why
"disabled"; with no recognition set up in Settings - why "no_voice".

- GET /api/dive - can it start on this machine: {ok, v, head} or {ok: false, why: code}; head - which model it is now;
- POST /api/dive/start {v, said} -> {run, v, wait}, 409 {why: code} when it cannot. v - CONTRACT: a page of another release
  is told "old" and starts nothing. wait - s a phrase may take to be made out here: the page waits for its text that long and
  a little more, never less. The model's conversation begins here, with the hub in words (modules/voice/feeds.py);
- POST /api/dive/heard {run, wav} - a phrase as the page recorded it (base64 of a WAV, 16 kHz mono) -> {text}: what was
  said, "" - no words in it; 409 {why} when it cannot be made out;
- GET /api/dive/events?run=&after=N - past event N (waits up to 25 s): what the model answers, {k: "part", no, text} a
  piece at a time, then {k: "line", no, text, why?} whole;
- POST /api/dive/ask {run, no, text, ctx} - a phrase to the model: ctx.screen - the page in words (lines of parts as they
  stand on the screen, the mask of keys goes over each before it is cleaned and cut), ctx.did - what became of its last lines;
- POST /api/dive/drop {run, no} - nobody waits for the answer about this phrase any more;
- POST /api/dive/stop {run};
- POST /api/dive/log {k, n, len, wait, ms, how, first, seen, kind} - a line for the hub's log (stderr, logs/hub-up.log): what
  became of a phrase, in ms from the last sound of it. Numbers and the codes of HOW and KINDS only: what was said, a name or
  a sound has no way into it.
- POST /api/dive/trace {run, k, text?, to?, why?} - a line of the owner's trace of the talk (modules/voice/trace.py): what was
  heard, what the plate said, what went where. Kept only where the owner has turned the trace on (hub.json voice_control.trace;
  the answer of start says so, and only then the page sends them); else dropped.
Nothing here writes to the journal, sends a message or answers a card: the page does, as the person's own hand would. The
recording of a phrase is kept nowhere: it lives for the time it is being made out.

ChatGPT as the model holds its conversation in a process of the build's embed (the slot "listen": hold, talk, stop)."""
import base64
import binascii
import json
import os
import sys
import threading
import time
from urllib.parse import parse_qs, urlsplit

from core import cutout, spoken
from modules.voice import decide, feeds, head_claude, heard, talk, trace
from modules.voice import transcribe as voice
from modules.web import spokenweb

PATHS = ("/api/dive/start", "/api/dive/heard", "/api/dive/ask", "/api/dive/drop", "/api/dive/stop", "/api/dive/log", "/api/dive/trace")
CONTRACT = 4   # what the page and this server say to each other
TEXT_MAX = 2000
WAV_MAX = 8_000_000   # base64 characters of a phrase: three minutes of it
WAIT = 25             # s one question for events may stay open
MAKE_OUT = 30         # s a phrase may take to be made out

# how a phrase ended, as the plate showed it (modules/web/bundled/dive/main.js)
HOW = {"answer", "done", "passed", "kept", "stopped", "nothing", "not_mine", "more", "lost", "exact", "remarks", "off"}
# what the model's lines were (modules/web/bundled/dive/decide.js), the first three of them
KINDS = {"say", "open", "back", "press", "find", "scroll", "pass", "send", "undo", "off", "ok", "none", "more", "note"}
OFF = {"asked", "quiet", "network", "failed", "limit", "no_login", "mic_none", "mic_denied", "other_tab", "old", "browser", "https", "no_codex", "no_wall", "no_ears", "no_voice", "disabled"}


def carried(slot):
    """The build has the code of the slot. A page started on an earlier release keeps that release's core/embed.py in
    memory, with no such slot in its table: for it the answer is no, until its restart."""
    try:
        return cutout.present(slot)
    except KeyError:
        return False


def _ears():
    """The embed's part: needed only when ChatGPT is the model (it holds the conversation there)."""
    if not carried("listen"):
        return None
    from modules.voice import listen
    return listen if hasattr(listen, "hold") and hasattr(listen, "talk") else None   # an embed of before: Claude holds it


class _Air:
    """What the page of one conversation is told: the pieces of the model's answers, in their order."""

    def __init__(self):
        self.events, self.cond, self.over = [], threading.Condition(), None

    def tell(self, event):
        with self.cond:
            self.events.append(event)
            self.cond.notify_all()

    def after(self, n, wait=WAIT):
        end = time.monotonic() + wait
        with self.cond:
            while not self.events[n:] and not self.over and (left := end - time.monotonic()) > 0:
                self.cond.wait(left)
            return {"events": self.events[n:], "next": len(self.events), **({"over": self.over} if self.over else {})}

    def end(self, why):
        with self.cond:
            self.over = self.over or why
            self.cond.notify_all()


def _off(web):
    """The plugin is off (it is until turned on in Settings → Plugins): nothing starts, and a conversation that was on
    when it was turned off ends with the page's next request (within 25 s, the wait of events)."""
    return bool((web.ext_config().get("dive") or {"disabled": True}).get("disabled"))


_talks = {}   # the run on the air -> the conversation of its model (modules/voice/talk.py)
_airs = {}    # ... -> what its page is told
_traces = {}  # ... -> the owner's trace of it, where they have turned it on (modules/voice/trace.py)


def _quiet(run=None, why="other_tab"):
    """That conversation is over (None - every one before the next)."""
    for r in [r for r in list(_talks) if run in (None, r)]:
        _talks.pop(r).end()
        _traces.pop(r, None)
        air = _airs.pop(r, None)
        if air:
            air.end(why)
        ears = _ears()
        if ears:
            ears.stop(r)


def status(web, handler=None):
    if not carried("listen"):   # the plugin comes with a build that has this slot (hub-plugin.json "needs")
        return {"ok": False, "why": "no_ears"}
    if _off(web):
        return {"ok": False, "why": "disabled"}
    if not voice.enabled(web.config(), state=web.state_dir):   # the hub's dictation is what hears: nothing is chosen there
        return {"ok": False, "why": "no_voice"}
    who = _who(web)
    if who not in head_claude.MODELS:   # ChatGPT holds the conversation in the embed's process: can it start here
        can = _ears().status(web.state_dir)
        if not can.get("ok"):
            return can
    return {"ok": True, "v": CONTRACT, "head": who}


def events(web, handler):
    q = parse_qs(urlsplit(handler.path).query)
    run, after = (q.get("run") or [""])[0], (q.get("after") or [""])[0]
    if not after.isdecimal():
        return 400, json.dumps({"error": "run and after"})
    head, air = _talks.get(run), _airs.get(run)
    if head:
        head.touch()
    if _off(web):   # turned off before the request
        _quiet(run, "disabled")
        return 200, json.dumps({"events": [], "next": int(after), "over": "disabled"})
    # nobody is on the air: the page's server has started anew, the conversation went with the old one
    got = air.after(int(after)) if air else {"events": [], "next": int(after), "over": "other_tab" if _talks else "network"}
    if head and head.over and not got.get("over"):
        got["over"] = "network"
    if _off(web):   # ... or while it waited
        got = {"events": [], "next": int(after), "over": "disabled"}
    if got.get("over"):
        _quiet(run, got["over"])
    return 200, json.dumps(got, ensure_ascii=False)


def _feeds(web):
    """The hub in words for one conversation, from what this server holds already."""
    def read(fn):
        got = web.tail.peek(fn, 2)
        return None if got is web.tail.BUSY else got
    return feeds.Feeds(lambda: web.tail.snapshot, read)


def _who(web):
    """The model that holds the conversation, as it is: ChatGPT only with an embed that can hold one, else Claude."""
    who = decide.head(web.config())
    return who if who in head_claude.MODELS or _ears() else head_claude.MODELS[0]


def _backend(web, who, run):
    """-> (open(prompt), stamp()): who holds the conversation. ChatGPT is the embed's own process."""
    if who not in head_claude.MODELS:
        return (lambda prompt: _ears().talk(run, prompt)), None

    def account():
        return dict(web.tail.reader.state.get("account") or {}).get("active")
    return (lambda prompt: head_claude.Conversation(who, prompt, account())), account


def _start(web, body):
    # said - the page names the phrases its words come from (modules/voice/heard.py). Where words by voice are the owner's, a tab
    # from before that starts nothing; the page of now works with a server and a core from before it
    if body.get("v") != CONTRACT or (body.get("said") is not True and spoken.FULL in spokenweb.features(web)):
        return 409, {"error": "old", "why": "old"}
    can = status(web)
    if not can.get("ok"):
        return 409, {"error": can["why"], "why": can["why"]}
    who = can["head"]
    _quiet()
    run = os.urandom(8).hex()
    if who not in head_claude.MODELS:
        ears = _ears()
        try:
            run = ears.hold(web.state_dir)["run"]
        except ears.Failure as e:
            return 409, {"error": e.code, "why": e.code}
    air = _airs[run] = _Air()
    open_, stamp = _backend(web, who, run)
    kept = trace.Trace(web.state_dir, run, who) if trace.wanted(web.config()) else None   # the owner's own, off by default
    _talks[run] = talk.Talk(open_, lambda: _feeds(web), air.tell, stamp, trace=kept)
    if kept:
        _traces[run] = kept
    return 200, {"run": run, "v": CONTRACT, "wait": MAKE_OUT, **({"trace": True} if kept else {})}


def _heard(web, run, body):
    """A phrase as the page recorded it -> what was said, by the hub's own recognition (the one its dictation has)."""
    wav = body.get("wav")
    if run not in _talks:
        return 409, {"error": "over", "why": "over"}
    if not isinstance(wav, str) or not 0 < len(wav) <= WAV_MAX:
        return 400, {"error": "wav"}
    try:
        raw = base64.b64decode(wav, validate=True)
    except (binascii.Error, ValueError):
        return 400, {"error": "wav"}
    _talks[run].touch()
    try:
        return 200, {"text": voice.transcribe(raw, web.config(), suffix=".wav", state=web.state_dir, deadline=time.monotonic() + MAKE_OUT)}
    except voice.Empty:
        return 200, {"text": ""}
    except voice.VoiceError as e:
        print(f"voice control: a phrase of {len(raw)} B was not made out ({e.kind or 'other'})", file=sys.stderr, flush=True)
        return 409, {"error": "failed", "why": "no_voice" if not voice.enabled(web.config(), state=web.state_dir) else "failed"}


def _ask(run, body):
    text, no = body.get("text"), body.get("no")
    if not isinstance(text, str) or not 0 < len(text) <= TEXT_MAX or not isinstance(no, int) or isinstance(no, bool):
        return 400, {"error": "no and text"}
    head = _talks.get(run)
    if head:
        heard.keep(run, no, text)   # before its answer: what leaves for a session is compared with it (spokenweb.send)
    if not head or not head.ask(no, text, body.get("ctx")):   # the page has not asked for anything for a minute: it is taken for gone
        return 409, {"error": "over", "why": "over"}
    return 200, {"ok": True}


def line(body):
    """The line of the log, or "": whatever is not a number or a known code is left out, so no word gets in."""
    def num(k, most=600_000):
        v = body.get(k)
        return min(max(v, 0), most) if isinstance(v, int) and not isinstance(v, bool) else 0

    def code(k, known):
        v = body.get(k)
        return v if isinstance(v, str) and v in known else "other"
    k = body.get("k")
    if k == "on":
        return "on"
    if k == "off":
        return f"off ({code('how', OFF)})"
    if k == "sound":
        return f"a sound of {num('ms')} ms, no words came of it"
    if k != "phrase":
        return ""
    kinds = [k for k in str(body.get("kind") or "").split(",") if k in KINDS][:3]
    return (f"phrase {num('n')}: {num('len')} characters, text {num('wait')} ms after the voice, {code('how', HOW)} in {num('ms')} ms"
            + (f", the first word at {num('first')} ms" if num("first") else "")
            + (f", seen {num('seen')} ms after the voice" if num("seen") else "") + (f", read as {' '.join(kinds)}" if kinds else ""))


def act(web, path, body):
    if path == "/api/dive/log":
        said = line(body)
        if said:
            print(f"voice control: {said}", file=sys.stderr, flush=True)
        return 200, {"ok": bool(said)}
    run = str(body.get("run") or "")
    if path == "/api/dive/trace":   # the owner keeps the talks: with the trace off there is nowhere for the words to go
        kept = _traces.get(run)
        return 200, {"ok": bool(kept and kept.note(body))}
    if path == "/api/dive/stop":
        _quiet(run, "off")
        return 200, {"ok": True}
    if _off(web):
        _quiet(run, "disabled")
        return 409, {"error": "disabled", "why": "disabled"}
    if path == "/api/dive/start":
        return _start(web, body)
    if path == "/api/dive/heard":
        return _heard(web, run, body)
    if path == "/api/dive/drop":
        head = _talks.get(run)
        if head:
            head.drop(body.get("no"))
        return 200, {"ok": True}
    return _ask(run, body)

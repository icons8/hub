"""Voice control of the page (specs d4041261, d4704025; the bundled plugin "dive"): the page's way to its ears, the slot
"listen" (modules/voice/listen.py of a build's embed), and to the model that runs the hub by the person's words
(modules/voice/talk.py). A build without the ears answers {ok: false, why: "no_ears"}; while the plugin is off, as it is
by default, nothing starts or goes on: why "disabled".

- GET /api/dive - can it start on this machine: {ok, v, head} or {ok: false, why: code}; head - which model it is now;
- POST /api/dive/start {sdp, v, names?} - the browser's WebRTC offer -> {run, sdp, v} (the sound goes to OpenAI from
  the browser), 409 {why: code} when it cannot. v - CONTRACT: a page of another release is told "old" and starts nothing.
  The model's conversation begins here, with the hub in words (modules/voice/feeds.py);
- GET /api/dive/events?run=&after=N - past event N (waits up to 25 s): what was heard, and what the model answers:
  {k: "part", no, text} a piece at a time, then {k: "line", no, text, why?} whole;
- POST /api/dive/ask {run, no, text, ctx} - a phrase to the model: ctx.screen - the page in words (lines of parts as they
  stand on the screen, the mask of keys goes over each before it is cleaned and cut), ctx.did - what became of its last lines;
- POST /api/dive/drop {run, no} - nobody waits for the answer about this phrase any more;
- POST /api/dive/stop {run};
- POST /api/dive/log {k, n, len, wait, ms, how, first, early, seen, kind} - a line for the hub's log (stderr, logs/hub-up.log): what
  became of a phrase, in ms from the last sound of it. Numbers and the codes of HOW and KINDS only: what was said, a name or
  a sound has no way into it.
Nothing here writes to the journal, sends a message or answers a card: the page does, as the person's own hand would."""
import json
import sys
from urllib.parse import parse_qs, urlsplit

from core import cutout, spoken
from modules.voice import decide, feeds, head_claude, heard, talk, trace
from modules.web import spokenweb

PATHS = ("/api/dive/start", "/api/dive/ask", "/api/dive/drop", "/api/dive/stop", "/api/dive/log")
CONTRACT = 3   # what the page and this server say to each other
SDP_MAX, TEXT_MAX, NAMES_MAX = 64_000, 2000, 120

# how a phrase ended, as the plate showed it (modules/web/bundled/dive/main.js)
HOW = {"answer", "done", "passed", "kept", "stopped", "nothing", "not_mine", "more", "lost", "exact", "remarks", "off"}
# what the model's lines were (modules/web/bundled/dive/decide.js), the first three of them
KINDS = {"say", "open", "back", "press", "find", "scroll", "pass", "send", "undo", "off", "ok", "none", "more", "note"}
OFF = {"asked", "quiet", "network", "failed", "limit", "no_login", "mic_none", "mic_denied", "other_tab", "old", "browser", "https", "no_codex", "no_wall", "no_ears", "disabled"}


def carried(slot):
    """The build has the code of the slot. A page started on an earlier release keeps that release's core/embed.py in
    memory, with no such slot in its table: for it the answer is no, until its restart."""
    try:
        return cutout.present(slot)
    except KeyError:
        return False


def _ears():
    if not carried("listen"):
        return None
    from modules.voice import listen
    return listen if hasattr(listen, "tell") else None   # an embed of the Embed API before 1.6


def _off(web):
    """The plugin is off (it is until turned on in Settings → Plugins): nothing starts, and a conversation that was on
    when it was turned off ends with the page's next request (within 25 s, the wait of events)."""
    return bool((web.ext_config().get("dive") or {"disabled": True}).get("disabled"))


_talks = {}   # the run on the air -> the conversation of its model (modules/voice/talk.py)


def _quiet(run=None):
    """That conversation is over (None - every one before the next)."""
    for r in [r for r in list(_talks) if run in (None, r)]:
        _talks.pop(r).end()


def status(web, handler=None):
    ears = _ears()
    if ears and _off(web):
        return {"ok": False, "why": "disabled"}
    return {**ears.status(web.state_dir), "v": CONTRACT, "head": _who(web, ears)} if ears else {"ok": False, "why": "no_ears"}


def events(web, handler):
    q = parse_qs(urlsplit(handler.path).query)
    run, after = (q.get("run") or [""])[0], (q.get("after") or [""])[0]
    ears = _ears()
    if not ears or not after.isdecimal():
        return 400, json.dumps({"error": "run and after"})
    head = _talks.get(run)
    if head:
        head.touch()
    got = None if _off(web) else ears.events(run, int(after))
    if got is None or _off(web):   # turned off before the request or while it waited
        ears.stop(run)
        got = {"events": [], "next": int(after), "over": "disabled"}
    if got.get("over"):
        _quiet(run)
    return 200, json.dumps(got, ensure_ascii=False)


def _feeds(web):
    """The hub in words for one conversation, from what this server holds already."""
    def read(fn):
        got = web.tail.peek(fn, 2)
        return None if got is web.tail.BUSY else got
    return feeds.Feeds(lambda: web.tail.snapshot, read)


def _who(web, ears):
    """The model that holds the conversation, as it is: ChatGPT only with ears that can hold one (an embed of the Embed API
    before its talk leaves it to Claude)."""
    who = decide.head(web.config())
    return who if who in head_claude.MODELS or hasattr(ears, "talk") else head_claude.MODELS[0]


def _backend(web, ears, run):
    """-> (open(prompt), stamp()): who holds the conversation. ChatGPT is the ears' own process."""
    who = _who(web, ears)
    if who not in head_claude.MODELS:
        return (lambda prompt: ears.talk(run, prompt)), None

    def account():
        return dict(web.tail.reader.state.get("account") or {}).get("active")
    return (lambda prompt: head_claude.Conversation(who, prompt, account())), account


def _start(web, ears, body):
    sdp, names = body.get("sdp"), body.get("names")
    if not isinstance(sdp, str) or not 0 < len(sdp) <= SDP_MAX:
        return 400, {"error": "sdp"}
    names = [n for n in names if isinstance(n, str)][:NAMES_MAX] if isinstance(names, list) else []
    # said - the page names the phrases its words come from (modules/voice/heard.py). Where words by voice are the owner's, a tab
    # from before that starts nothing; the page of now works with a server and a core from before it
    if body.get("v") != CONTRACT or (body.get("said") is not True and spoken.FULL in spokenweb.features(web)):
        return 409, {"error": "old", "why": "old"}
    try:
        got = ears.start(web.state_dir, sdp, names, "")
    except ears.Failure as e:
        return 409, {"error": e.code, "why": e.code}
    _quiet()
    run = got["run"]
    open_, stamp = _backend(web, ears, run)
    kept = trace.Trace(web.state_dir, run, _who(web, ears)) if trace.wanted(web.config()) else None   # the owner's own, off by default
    _talks[run] = talk.Talk(open_, lambda: _feeds(web), lambda event: ears.tell(run, event), stamp, trace=kept)
    return 200, {**got, "v": CONTRACT}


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
            + (f", asked {num('early')} ms before the text" if num("early") else "")
            + (f", seen {num('seen')} ms after the voice" if num("seen") else "") + (f", read as {' '.join(kinds)}" if kinds else ""))


def act(web, path, body):
    if path == "/api/dive/log":
        said = line(body)
        if said:
            print(f"voice control: {said}", file=sys.stderr, flush=True)
        return 200, {"ok": bool(said)}
    ears = _ears()
    if not ears:
        return 409, {"error": "no_ears", "why": "no_ears"}
    run = str(body.get("run") or "")
    if path == "/api/dive/stop" or _off(web):
        _quiet(run)
    if path == "/api/dive/stop":
        ears.stop(run)
        return 200, {"ok": True}
    if _off(web):
        ears.stop(run)
        return 409, {"error": "disabled", "why": "disabled"}
    if path == "/api/dive/start":
        return _start(web, ears, body)
    if path == "/api/dive/drop":
        head = _talks.get(run)
        if head:
            head.drop(body.get("no"))
        return 200, {"ok": True}
    return _ask(run, body)

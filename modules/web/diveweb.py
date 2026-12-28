"""Voice control of the page (spec d4041261; the bundled plugin "dive"): the page's way to its ears, the slot "listen"
(modules/voice/listen.py of a build's embed). A build without them answers {ok: false, why: "no_ears"}; while the plugin
is off, as it is by default, nothing starts or goes on: why "disabled".

- GET /api/dive — can it start on this machine: {ok} or {ok: false, why: code};
- POST /api/dive/start {sdp, names?} — the browser's WebRTC offer → {run, sdp} (the sound goes to OpenAI from the browser), 409
  {why: code} when it cannot;
- GET /api/dive/events?run=&after=N — past event N (waits up to 25 s): what was heard, what the small model wants done on
  the page {k: "call", no, id, tool, args}, how it ended {k: "answer", no, text};
- POST /api/dive/ask {run, no, text, ctx, kind?} — a phrase to the small model; kind "answer" — a question about one session
  with its data in ctx: one round, no tools, the words come as they are written {k: "part", no, text};
- POST /api/dive/tool {run, id, text, ok} — what came of a call. The page read it from the hub's own pages, masked
  already; it leaves for OpenAI, so the mask of keys goes over it once more;
- POST /api/dive/drop {run, no} — nobody waits for the answer about this phrase any more;
- POST /api/dive/stop {run};
- POST /api/dive/log {k, n, len, wait, ms, how, rule, first, act, pieces, pause, alike, kind} — a line for the hub's log (stderr,
  logs/hub-up.log): what became of a phrase, in ms from the last sound of it. Numbers and the codes of HOW, RULES and KINDS
  only: what was said, a name or a sound has no way into it.
Nothing here writes to the journal, sends a message or answers a card."""
import json
import sys
from urllib.parse import parse_qs, urlsplit

from core import cutout, redact

PATHS = ("/api/dive/start", "/api/dive/ask", "/api/dive/tool", "/api/dive/drop", "/api/dive/stop", "/api/dive/log")
SDP_MAX, TEXT_MAX, NAMES_MAX, RESULT_MAX = 64_000, 2000, 120, 16_000

# how a phrase ended, as the plate showed it, and by which rule of the page (modules/web/bundled/dive/book.js, main.js)
HOW = {"answer", "ask", "stopped", "done", "unheard", "not_mine", "lost", "newer", "off", "no_text", "joined"}
RULES = {"live", "live_words", "unfinished", "joined", "stop", "after_stop", "off", "send", "undo", "resume", "yes", "no", "remarks", "retold", "model", "insisted", "direct",
         "nothing_shown", "ask", "more", "info", "which", "open", "press", "find", "theirs", "back", "close", "home", "list", "down", "up",
         "end", "top", "next", "prev", "lost_slow", "lost_failed", "lost_limit", "lost_no_login", "lost_over"}
# what the small model was at last for the phrase: the tools of the build's live/tools.json
KINDS = {"session", "sessions", "hub", "search", "read", "look", "open", "press", "type", "scroll", "back", "undo", "draft", "note", "collect", "show"}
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
    return listen


def _off(web):
    """The plugin is off (it is until turned on in Settings → Plugins): nothing starts, and a conversation that was on
    when it was turned off ends with the page's next request (within 25 s, the wait of events)."""
    return bool((web.ext_config().get("dive") or {"disabled": True}).get("disabled"))


def status(web, handler=None):
    ears = _ears()
    if ears and _off(web):
        return {"ok": False, "why": "disabled"}
    return ears.status(web.state_dir) if ears else {"ok": False, "why": "no_ears"}


def events(web, handler):
    q = parse_qs(urlsplit(handler.path).query)
    run, after = (q.get("run") or [""])[0], (q.get("after") or [""])[0]
    ears = _ears()
    if not ears or not after.isdecimal():
        return 400, json.dumps({"error": "run and after"})
    got = None if _off(web) else ears.events(run, int(after))
    if got is None or _off(web):   # turned off before the request or while it waited
        ears.stop(run)
        got = {"events": [], "next": int(after), "over": "disabled"}
    return 200, json.dumps(got, ensure_ascii=False)


def _start(web, ears, body):
    sdp, names = body.get("sdp"), body.get("names")
    if not isinstance(sdp, str) or not 0 < len(sdp) <= SDP_MAX:
        return 400, {"error": "sdp"}
    names = [n for n in names if isinstance(n, str)][:NAMES_MAX] if isinstance(names, list) else []
    try:
        return 200, ears.start(web.state_dir, sdp, names)
    except ears.Failure as e:
        return 409, {"error": e.code, "why": e.code}


def _tool(ears, run, body):
    text, key = body.get("text"), body.get("id")
    if not isinstance(text, str) or not isinstance(key, str):
        return 400, {"error": "id and text"}
    return 200, {"ok": ears.tool(run, key, redact.mask_head(text, RESULT_MAX), body.get("ok") is not False)}


def _ask(ears, run, body):
    text, no = body.get("text"), body.get("no")
    if not isinstance(text, str) or not 0 < len(text) <= TEXT_MAX or not isinstance(no, int) or isinstance(no, bool):
        return 400, {"error": "no and text"}
    try:
        return (200, {"ok": True}) if ears.ask(run, no, text, redact.mask_data(body.get("ctx")), body.get("kind") == "answer") else (409, {"error": "over", "why": "over"})
    except ears.Failure as e:
        return 409, {"error": e.code, "why": e.code}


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
    return (f"phrase {num('n')}: {num('len')} characters, text {num('wait')} ms after the voice, "
            f"{code('how', HOW)} by {code('rule', RULES)} in {num('ms')} ms" + _more(body, num, code))


def _more(body, num, code):
    """The rest of a phrase's line, only what there is: when the plate first answered, whether the live words were the
    finished text, in how many pieces it was said, what the model did last."""
    out = [f"seen at {num('first')} ms" if num("first") else "",
           "" if not isinstance(body.get("alike"), bool) else "the live words the same" if body["alike"] else "the live words other",
           f"passing on at {num('act')} ms" if num("act") else "",
           f"{num('pieces', 50)} pieces, up to {num('pause')} ms apart" if num("pieces", 50) > 1 else "",
           f"tool {code('kind', KINDS)}" if body.get("kind") else ""]
    return "".join(f", {x}" for x in out if x)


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
    if path == "/api/dive/stop":
        ears.stop(run)
        return 200, {"ok": True}
    if _off(web):
        ears.stop(run)
        return 409, {"error": "disabled", "why": "disabled"}
    if path == "/api/dive/start":
        return _start(web, ears, body)
    if path == "/api/dive/tool":
        return _tool(ears, run, body)
    if path == "/api/dive/drop":
        ears.drop(run, body.get("no"))
        return 200, {"ok": True}
    return _ask(ears, run, body)

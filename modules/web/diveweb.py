"""Voice control of the page (specs d4041261, d4704025; the bundled plugin "dive"): the page's way to the hub's own
recognition of speech on this machine - one model of voice control's own on every hub (modules/voice/control.py,
modules/web/divemodel.py), whatever the dictation hears with; in a language that model does not know, what the dictation
has (modules/voice/transcribe.py) - and to the model that runs the hub by the
person's words (modules/voice/talk.py). The page finds by itself when somebody speaks and records the phrase; nothing
listens to the microphone but the page. While the plugin is off, as it is by default, nothing starts or goes on: why
"disabled".

- GET /api/dive - can it start on this machine: {ok, v, head} or {ok: false, why: code}; head - which model it is now;
- POST /api/dive/start {v, said} -> {run, v, wait}, 409 {why: code} when it cannot. v - CONTRACT: a page of another release
  is told "old" and starts nothing. why "model" - nothing hears on this machine yet: the plate offers to download the
  model and shows how it goes (GET and POST /api/dive/model, modules/web/divemodel.py; GET /api/dive says the same under
  `model`, after every reason a download would not mend). wait - s a phrase may take to be made out here: the page waits for its text that long and
  a little more, never less. The model's conversation begins here, with the hub in words (modules/voice/feeds.py);
- POST /api/dive/sound {run, pieces: [{n, adpcm, size, speaking, still}]} - the next pieces of the microphone's sound, all the
  time it is on (adpcm - base64 of the sound squeezed four times, size - its samples; or pcm - base64 of PCM, 16 kHz, 16 bits,
  one channel; n - its number, in order; speaking - a voice sounds now, still - ms since its last loud
  moment). Nothing is cut out and made out alone: the sound is one stream (modules/voice/stream.py), and what is said comes
  back as events - {k: "words", text} as a thought grows, {k: "said", text} when it has ended ("" - a sound with no words),
  {k: "missed"} when it could not be made out (text - the beginning of a long one that was made out: not done, not lost).
  why: "muffled" - the sound had nothing of a voice's consonants in it (a microphone behind a closed lid): what the
  recognition made of it is not told.
  Every sound ends in one `said` or one `missed`, and they name it (sound - its number by the page's count); last - the
  sound has stopped, no piece follows for a while;
- GET /api/dive/events?run=&after=N - past event N (waits up to 25 s): those, and what the model answers, {k: "part", no, text} a
  piece at a time, then {k: "line", no, text, why?} whole;
  {k: "ears", why, name} - ChatGPT, chosen to hear, refused; `name` hears for now ("" - nobody);
- POST /api/dive/ask {run, no, text, ctx} - a phrase to the model: ctx.screen - the page in words (lines of parts as they
  stand on the screen, the mask of keys goes over each before it is cleaned and cut), ctx.did - what became of its last lines;
- POST /api/dive/drop {run, no} - nobody waits for the answer about this phrase any more;
- POST /api/dive/stop {run};
- POST /api/dive/log {k, n, len, wait, ms, how, first, seen, kind} - a line for the hub's log (stderr, logs/hub-up.log): what
  became of a phrase, in ms from the last sound of it. Numbers and the codes of HOW and KINDS only: what was said, a name or
  a sound has no way into it.
- POST /api/dive/read {run, path, cwd?} - the model asked to read a file a feed names or the screen shows -> {ok, name, chars,
  cut, open} or {ok: false, why}: only what "Files" would open (modules/web/diveread.py). Its text is not told to the page:
  it goes to the model with the next phrase, as data;
- POST /api/dive/trace {run, k, text?, to?, why?} - a line of the owner's trace of the talk (modules/voice/trace.py): what was
  heard, what the plate said, what went where. Kept only where the owner has turned the trace on (hub.json voice_control.trace;
  the answer of start says so, and only then the page sends them); else dropped.
Nothing here writes to the journal, sends a message or answers a card: the page does, as the person's own hand would. The
recording of a phrase is kept nowhere: it lives for the time it is being made out.

ChatGPT as the model holds its conversation in a process of the build's embed (the slot "listen": hold, talk, stop)."""
import io
import json
import os
import sys
import threading
import time
import wave
from urllib.parse import parse_qs, urlsplit

from core import cutout, spoken
from modules.voice import cloudears, decide, feeds, head_claude, heard, leads, people, sound, stream, talk, trace
from modules.voice import transcribe as voice
from modules.web import divemodel, diveread, micweb, spokenweb

PATHS = ("/api/dive/start", "/api/dive/sound", "/api/dive/ask", "/api/dive/drop", "/api/dive/stop", "/api/dive/log", "/api/dive/trace", "/api/dive/read", "/api/dive/model")
CONTRACT = 6   # what the page and this server say to each other
TEXT_MAX = 2000
AHEAD = 20            # pieces (two seconds of them) that came before the one awaited: it is taken for lost
PIECES = 64           # ... in one request at most
HOLE_MOST = 4         # s of sound that never came and has silence put in its place (longer - the sound goes on from where it is)
HOLE_SHORT = 0.25     # s of it that are only silence: a piece or two. Longer, what is being said is not made out
LEAD_MOST = 6         # s of the speech heard before the person's first words: no more than is heard again at all (stream.CONTEXT)
WAIT = 25             # s one question for events may stay open
MAKE_OUT = 30         # s a phrase may take to be made out

# how a phrase ended, as the plate showed it (modules/web/bundled/dive/main.js)
HOW = {"answer", "done", "passed", "kept", "stopped", "nothing", "not_mine", "more", "lost", "exact", "remarks", "off"}
# what the model's lines were (modules/web/bundled/dive/decide.js), the first three of them
KINDS = {"say", "open", "back", "close", "press", "fold", "choose", "type", "enter", "menu", "act", "look", "find", "scroll", "pass", "send", "undo", "off", "ok", "none", "more", "note", "read"}
OFF = {"asked", "quiet", "network", "failed", "limit", "no_login", "mic_none", "mic_denied", "mic_system", "other_tab", "old", "browser", "https", "no_codex", "no_wall", "no_ears", "no_voice", "model", "disabled"}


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
_streams = {} # ... -> its sound as one stream, and the text of it (modules/voice/stream.py)
_files = {}   # ... -> a file the model asked to read, until the phrase it goes with: {name, text, cut}
_warm = {}    # ... -> voice control's model, loaded for as long as the talk goes on (modules/voice/warm.py); it runs only while that model hears
_cloud = {}   # ... -> ChatGPT in it, for as long as the person has it chosen (modules/voice/cloudears.py)
_by = {}      # ... -> what made out its last request and its last phrase, for the hub's log: [request, phrase]
_langs = {}   # ... -> the hub's language it began in: what hears is chosen by it to the talk's end (divemodel.lang)


def _quiet(run=None, why="other_tab"):
    """That conversation is over (None - every one before the next)."""
    for r in [r for r in list(_talks) if run in (None, r)]:
        _talks.pop(r).end()
        _traces.pop(r, None)
        _files.pop(r, None)
        _langs.pop(r, None)
        _cloud.pop(r, None)
        _by.pop(r, None)
        flow = _streams.pop(r, None)
        if flow:
            flow.end()
        held = _warm.pop(r, None)
        if held:
            held.stop()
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
    who = _who(web)
    if who not in head_claude.MODELS:   # ChatGPT holds the conversation in the embed's process: can it start here
        can = _ears().status(web.state_dir)
        if not can.get("ok"):
            return can
    # last, after all that a download would not mend: nothing hears here yet - the plate offers the model (divemodel)
    if not divemodel.hears(web):
        return {"ok": False, "why": "model", "model": divemodel.status(web)}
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
    return feeds.Feeds(lambda: web.tail.snapshot, read, book=people.book)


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
    # the owner's own, off by default (off - what an earlier trace left still goes when its week is over)
    kept = trace.Trace(web.state_dir, run, who) if trace.wanted(web.config()) else trace.sweep(web.state_dir)
    head = _talks[run] = talk.Talk(open_, lambda: _feeds(web), air.tell, stamp, trace=kept)
    if kept:
        _traces[run] = kept
    _langs[run] = divemodel.lang(web)
    _cloud[run] = cloudears.Ears(web.state_dir, web.config, _langs[run], air.tell)
    held = _warm[run] = divemodel.hold(web, _langs[run])   # now: the first words do not wait for the model
    # the page that went without a word (the browser fell, the network is gone) ends the conversation by its silence
    # (talk.py), and the stream with it: no sound is kept or made out for nobody
    flow = _streams[run] = stream.Stream(lambda pcm, cancel, until: _make_out(web, run, pcm, cancel, until), lambda event: _told(run, event),
                                         lead=_lead(web), gone=lambda: _left(head, held), most=MAKE_OUT, dull=_dull(_langs[run]))
    flow.order, flow.late, flow.awaited = threading.Lock(), {}, 0   # the pieces of the sound in the order of their numbers
    flow.heard = None   # the sample of the stream the next piece is to begin at; None - the sound has not begun, or had stopped
    return 200, {"run": run, "v": CONTRACT, "wait": MAKE_OUT, **({"trace": True} if kept else {})}


def _left(head, held):
    """The talk is over with no word from its page: its model goes too."""
    if head.over and held:
        held.stop()
    return head.over


def _make_out(web, run, pcm, cancel, until):
    """The sound -> its text, by the hub's own recognition (modules/web/divemodel.py), by the moment `until` at the latest;
    "" - no words in it. What hears is gone in the middle of the talk (the model's files, or what the dictation has removed
    where it is the one that hears): nothing hears any more, and the talk is over with that reason - not a voice
    that stays on and makes nothing out. Turned off in the middle of it - nothing of its model is started again."""
    if _off(web):
        _quiet(run, "disabled")
        raise stream.Cancelled()
    if not divemodel.hears(web, _langs.get(run)):
        _quiet(run, "model")
        raise stream.Cancelled()
    kept = _traces.get(run)   # the owner keeps the talks: the sound of the request as it went, and the whole of its answer
    try:
        text = _recognise(web, run, pcm, cancel, until)
    except stream.Cancelled:
        raise
    except Exception as e:
        if kept:
            kept.request(pcm, why="too many requests" if isinstance(e, stream.TooMany) else str(e) or type(e).__name__)
        raise
    if kept:
        kept.request(pcm, text=text)
    return text


def _at_hand(web, run, pcm, cancel, until):
    """The text by what a talk keeps at hand: ChatGPT where it is chosen, the loaded model where one on this machine is; None
    - neither gives one now: this request goes by the command, as one of no talk's model."""
    kind, held, cloud = divemodel.who(web), _warm.get(run), _cloud.get(run)
    text = cloud.hear(pcm, cancel, until) if kind == "cloud" and cloud else None
    now, (was, phrase) = cloudears.NAME if text is not None else divemodel.name(web), _by.get(run, ("", ""))
    if run in _talks:
        _by[run] = [now, phrase]
    if was and was != now and run in _streams:   # another one hears: whether a lead stands before the words is a matter of who
        _streams[run].relead(_lead(web, _langs.get(run)))
    if held and (text is not None or kind == "cmd"):
        if divemodel.who(web) != "local":   # (chosen while ChatGPT was being asked: it loads already)
            held.release()   # the model of the talk does not stay in memory for nothing
        return text
    return text if text is not None or not held else held.hear(pcm, cancel, until)


def _recognise(web, run, pcm, cancel, until):
    text = _at_hand(web, run, pcm, cancel, until)
    if text is not None:
        return text
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1), f.setsampwidth(2), f.setframerate(stream.RATE), f.writeframes(pcm)
    try:
        return divemodel.make_out(web, out.getvalue(), cancel, until)
    except voice.Empty:
        return ""
    except voice.Stopped as e:
        if cancel.is_set():
            raise stream.Cancelled() from None
        raise e
    except voice.VoiceError as e:
        many = e.kind == "cloud_limit" or e.status == 429 or " 429" in str(e)   # a command of the owner's own names it in its last line
        print(f"voice control: {len(pcm) // 2 / stream.RATE:.1f} s of sound were not made out ({'too many requests' if many else e.kind or 'other'})", file=sys.stderr, flush=True)
        if many:
            raise stream.TooMany() from None
        raise


def _dull(said=None):
    """-> dull(pcm, text, short, bare) for the stream: whether the text made of a sound was said (modules/voice/stream.py).
    Words in the letters of the hub's language were: a muffled microphone (modules/voice/sound.py) that the recognition
    still makes out is heard - a whole right phrase was thrown away for the sound of the microphone, and the person was
    asked to say it again. What the recognition makes up of a sound with no speech in it is another language's: a name, "Na.",
    "Yo." - out of a muffled sound it is not made out, out of a short one heard with nothing before it (a cough) it is no
    words at all. A language written in Latin letters cannot be told so: there a long muffled sound that gave a word or
    two is not made out, as before."""
    from core import i18n
    from modules.voice import install
    language = install.base(said or i18n.current()) or "en"   # said - the language the talk is made out in

    def judge(pcm, text, short, bare=False):
        if not sound.scripted(language):
            return "muffled" if sound.muffled(pcm) and not short and len(text.split()) < 3 else ""
        if sound.native(text, language):
            return ""
        return "muffled" if sound.muffled(pcm) else "none" if text and short and bare else ""
    return judge


def _lead(web, said=None):
    """A few seconds of speech in the hub's language that are heard before the person's first words, which have no speech of
    their own before them: alone, a first short word ("file", "yes") is taken for another language. The owner's own files
    with the hub come first, <state>/runtime/voice-lead-<language>.wav (16 kHz, 16 bits, one channel, up to LEAD_MOST s) and
    .txt (what is said in it); without them, the lead the hub has of its own in that language (modules/voice/leads.py);
    with neither the first words are heard alone. The hub's own is only for a recognition that hears a request as one
    (divemodel.in_one); one that does not write it as its words are loses it (stream.py _count). -> (pcm, text) or None."""
    from core import i18n
    from modules.voice import install, local
    said = said or divemodel.lang(web)   # the language the talk is made out in
    language = install.base(said) or "en"
    base = os.path.join(local.runtime(web.state_dir), f"voice-lead-{language}")
    try:
        with wave.open(base + ".wav", "rb") as f:
            fits = (f.getframerate(), f.getsampwidth(), f.getnchannels()) == (stream.RATE, 2, 1) and f.getnframes() <= LEAD_MOST * stream.RATE
            pcm = f.readframes(f.getnframes()) if fits else b""
        with open(base + ".txt", encoding="utf-8") as f:
            text = f.read(1000).strip()
        if pcm and text:
            return pcm, text
    except (OSError, EOFError, wave.Error, ValueError):
        pass
    return leads.built(language, i18n.tr(said, leads.KEY)) if divemodel.in_one(web) else None


def _told(run, event):
    """What the stream tells goes to the page, and into the owner's trace of the talk where it is kept."""
    air, kept = _airs.get(run), _traces.get(run)
    if kept and event.get("k") == "words":
        kept.note(event)
    if run in _by and event.get("k") == "said" and event.get("text"):
        _by[run][1] = _by[run][0]
    if air:
        air.tell(event)


def _sound(run, body):
    """The next pieces of the microphone's sound, in the order of the numbers the page gives them. A page sends them a
    request at a time: those that came while it was on its way are in the next one together (`pieces`)."""
    flow, pieces = _streams.get(run), body.get("pieces") if isinstance(body.get("pieces"), list) else [body]
    if not flow or run not in _talks:
        return 409, {"error": "over", "why": "over"}
    got = _pieces(pieces)
    if got is None:
        return 400, {"error": "pcm"}
    _talks[run].touch()
    with flow.order:
        for n, piece, last in got:
            if n >= flow.awaited:   # (one that comes after its place was stepped over is dropped)
                flow.late[n] = piece
            # the piece awaited is lost: the sound goes on without it. So it does at once when this piece is the last for a
            # while (the sound has stopped): no later one will come to step over the gap, nor over any gap before it
            while flow.late and (flow.awaited in flow.late or last or len(flow.late) > AHEAD):
                flow.awaited = flow.awaited if flow.awaited in flow.late else min(flow.late)
                _fed(run, flow)
    return 200, {"ok": True}


def _pieces(pieces):
    """-> [(its number, the piece, it is the last for a while)], or None - one of them is no piece of sound."""
    if not pieces or len(pieces) > PIECES:
        return None
    got = []
    for x in pieces:
        n, piece = (x.get("n"), _piece(x)) if isinstance(x, dict) else (None, None)
        if piece is None or micweb.count(n) != n or isinstance(n, bool):
            return None
        got.append((n, piece, x.get("last") is True))
    return got


def _piece(body):
    """-> (the sound, a voice sounds, ms since its last loud moment, the sounds the page has found so far, the sample it
    begins at, the same moment untouched), or None - no sound in it. The sound comes squeezed (adpcm and size, its samples:
    modules/voice/sound.py spread), or as it is (pcm)."""
    raw = micweb.sound_of(body)
    if raw is None:
        return None
    at = body.get("at")   # the sample of the stream it begins at; a page that does not say goes without
    # (a page that does not count its sounds: a sound is each time the voice begins)
    return (raw[:len(raw) // 2 * 2], body.get("speaking") is True, micweb.count(body.get("still")), micweb.count(body["begun"]) if "begun" in body else None,
            at if micweb.count(at) == at and not isinstance(at, bool) else None, _bare(body))


def _bare(body):
    """The same moment of the microphone with nothing done to it by the browser, for the owner's trace alone (a page sends it
    only where the trace is kept): b"" - none."""
    return micweb.decoded(body.get("bare")) or b""


def _fed(run, flow):
    """The piece awaited goes into the stream. It says the sample it begins at: where a piece before it never came (lost on
    its way, here over a tunnel or a slow network), that much of the sound is missing, and silence stands in its place -
    two halves of a word put together are another word. Not after the sound had stopped. Of more than a piece or two
    nobody knows the words: a thought being said then - before the hole, after it, or all of it inside - is not made out.
    Told with silence in the hole it would pass for the whole of what was said."""
    raw, speaking, still, begun, at, bare = flow.late.pop(flow.awaited)
    kept = _traces.get(run)
    if kept and bare:   # the owner looks into a talk that went wrong: what was sent, and what the microphone gave
        kept.heard(raw, bare)
    hole = at - flow.heard if at is not None and flow.heard is not None else 0
    flow.heard = at + len(raw) // 2 if at is not None else None
    if 0 < hole <= HOLE_MOST * stream.RATE:
        raw = bytes(hole * 2) + raw
    if hole:
        _noted(run, "hole", n=flow.awaited, ms=round(hole * 1000 / stream.RATE))
    flow.feed(raw, speaking, still, begun, hole > HOLE_SHORT * stream.RATE)
    flow.awaited += 1


def switched(web):
    """The person chose who hears («Settings → Modules → Voice», modules/web/voiceweb.py): a talk that goes on hears so from
    its next request, and the model on this machine begins to load at once where it is the one."""
    for run, cloud in list(_cloud.items()):
        cloud.fresh()
        held = _warm.get(run)
        if held and divemodel.who(web) == "local":
            held.wake()


def _heard_by():
    """What the newest phrase of the talk was made out by: for the hub's log."""
    who = next((x[1] for x in list(_by.values())), "")
    return f", heard by {who}" if who else ""


def _noted(run, k, **row):
    kept = _traces.get(run)
    if kept:
        kept.row(k, **row)


def _ask(run, body):
    text, no = body.get("text"), body.get("no")
    if not isinstance(text, str) or not 0 < len(text) <= TEXT_MAX or not isinstance(no, int) or isinstance(no, bool):
        return 400, {"error": "no and text"}
    head = _talks.get(run)
    if head:
        heard.keep(run, no, text)   # before its answer: what leaves for a session is compared with it (spokenweb.send)
    # a file the model asked to read goes with the phrase it was asked about, said to it once more: the page names the file
    # by the mark it was given for it. Any other phrase - one said meanwhile, one after a "stop" - goes without it
    mine = run in _files and isinstance(body.get("file"), str) and body["file"] == _files[run]["mark"]
    by = _by.get(run, ("", ""))[1]   # what made the phrase out: asked who hears them, the model answers by it
    if not head or not head.ask(no, text, body.get("ctx"), **({"file": _files.pop(run)} if mine else {}), **({"by": by} if by else {})):   # the page has not asked for anything for a minute: it is taken for gone
        return 409, {"error": "over", "why": "over"}
    return 200, {"ok": True}


def _read(web, run, body):
    """The model asked to read a file a feed names or the screen shows: found and read as "Files" would open it
    (modules/web/diveread.py), kept for the next phrase. The page is told where it is and how much, never its text."""
    if run not in _talks:
        return 409, {"error": "over", "why": "over"}
    cwd = body.get("cwd")   # the folder of the session on the screen, or a list: that one first, then those of the others
    got = diveread.read(web, body.get("path"), cwd if isinstance(cwd, (str, list)) else "")
    kept = _traces.get(run)
    if kept:
        kept.note({"k": "read", "to": str(body.get("path"))[:200], "text": f"{len(got['text'])} characters" if got["ok"] else f"not read: {got['why']}"})
    if not got["ok"]:
        return 200, got
    mark = os.urandom(6).hex()
    # the model is told whose file it is and where, not its name alone: of two "README.md" it would not know which it got
    _files[run] = {"mark": mark, "name": got["place"], "text": got["text"], "cut": got["cut"]}
    return 200, {"ok": True, "name": got["name"], "place": got["place"], "chars": len(got["text"]), "cut": got["cut"], "open": got["open"], "file": mark}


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
            + (f", seen {num('seen')} ms after the voice" if num("seen") else "") + (f", read as {' '.join(kinds)}" if kinds else "") + _heard_by())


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
    if path == "/api/dive/model":
        return divemodel.act(web, body)
    if path == "/api/dive/sound":
        return _sound(run, body)
    if path == "/api/dive/read":
        return _read(web, run, body)
    if path == "/api/dive/drop":
        head = _talks.get(run)
        if head:
            head.drop(body.get("no"))
        return 200, {"ok": True}
    return _ask(run, body)

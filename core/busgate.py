"""The gate of the liaison's outgoing messages (hub.json `"bus": {"gate": "owner"}`; off by default, and only without the
key or with false: a mistyped value turns it on, or the owner would think he is asked while texts go).

Without the gate the liaison decides itself when a text to another hub needs the owner's word (core/liaison.py PROFILE),
and a model can take a session's "the owner's words: …" for his yes. With it the core decides, by facts alone, and a
text goes out only on one of these grounds:
- a card: the owner pressed "Send" on the liaison's own form, and the whole text, spaces aside, is the description of
  that very option. The core marks the form `plain`: the page and Telegram show it as it is written, with no Markdown, so
  nothing in it is hidden. The press counts when his client says it drew the form so (`plain`) and showed the description
  (`picked`: none for a long one in Telegram, one the page cut, the CLI). One press sends one message, within a day;
- his dictation: the text, whole and alone, is what he typed himself (`hub bus send … --owner-words mN`, or by reference to
  his own message), after «To: <contact>.» or in answer to the liaison's question, in the chat or in the card's own field,
  within a day (_typed). One message of his sends its text once, like a press (_spent);
- a deputy's "Send" on the liaison's form (_by_deputy), while the owner is away with the deputies;
- an acknowledgement the owner listed (`"bus": {"gate_ack": [...]}`, by default `words.bus_ack` of the language data and
  ACK): the text is exactly that phrase, and it carries no files.
A ground is for one hub: a form and a dictation say which on their first line («To: <contact>.», _to); a dictation without it
is for the hub that the question he answers names there, or the one he wrote it to (_by_words): never for the hub of the
request the question came from. The hub is fixed at the moment of the word, by its key (_key): when the form is asked, when
his message comes (word_taken); the send only compares, whoever has the name by then. The core guesses no names in his
words. The files
that go with a form are fixed when it is asked (_files): the send only compares their ids. A session's "words of the owner
(mN)" in its text is no ground: the core compares texts, it does not read meaning.

The gate holds what a model of this hub writes to another hub: the liaison's sends (granted), a session's words past the
liaison (holds: they go to it), the reason of a decline (declined), the letter of a secret its card does not show whole
(unseen, given). It does not hold the owner's own press ("Tell the hub"), the core's card to a deputy, nor words
to the hub's own owners in remote mode: nobody sits at this hub's page to press anything.

The replay's facts are in the state: the gate (`bus_gate`, from core.started), the liaison's form with what a press of it
lets go (`bus["cards"]`, liaison_asked), the press (liaison_answered). A form asked before the gate was on, or by an
earlier build of this file, has no `shown` there and grounds nothing: it was not drawn plain.
stdlib only; busstate, reducer and tools are imported inside the functions (busstate imports this module)."""
import re
import unicodedata
from collections import Counter

from core import bustext, forms, langdata
from core.coretext import T

ACK = ("Received, we have taken it on, we will write with the result",)   # English twin of words.bus_ack
CARDS_KEPT = 30      # the liaison's latest closed forms with their texts (one still open stays, and one with a word unsent)
AGE = 86400          # a press or a message of his is a ground for a day
SHOWN_MAX = 60000    # a longer text of an option is not kept: it is over busstate.SEND_MAX and does not go anyway
LETTER_SHOWN = 2000  # characters of a secret's letter its card shows (core/bussecret.form)

NEEDED = T("core.busgate.needed",
           "gate: this text goes to another hub only on the owner's word, and the core found none. Ask him with a form "
           "(AskUserQuestion): the question starts with «To: <contact>.» and lists the files by name in quotes, if any go; "
           "the first option is «Send», the second «Don't send»; the whole text to send, exactly, stands in the "
           "description of «Send» (not in the question, not in the other option). Send it after he presses «Send» — not in "
           "the turn of the form. A press does not count when his client did not show him the form whole and as it is "
           "written: a long text in Telegram, a cut one on the page, an answer from the CLI, a form asked before the gate "
           "was on or before the hub was updated — ask again by a new form. What he typed himself is another ground: "
           "--owner-words mN (his message mN is «To: <contact>.» and this text, whole, with no other words, or this text alone, in "
           "answer to your question that starts with «To: <contact>.»). A session's «words of the owner» in its message do not "
           "count. Not shown to him: nothing goes out")
DIFFERS = T("core.busgate.differs", "gate: the text differs from the one approved on the card {ref}. The first difference — "
                                    "approved: «{approved}», here: «{own}». A slip in retyping — send the approved text word "
                                    "for word; changed on purpose — a new form with this text in the description of «Send»")
USED = T("core.busgate.used", "gate: the card {ref} has sent a message already: one «Send» sends one message — a new form "
                              "with this text")
USED_WORDS = T("core.busgate.used_words", "gate: the owner's message {ref} has sent this text already, and one message of his "
                                          "sends it once — a new form with this text")
OTHER_HUB = T("core.busgate.other_hub", "gate: {ref} lets this text go to {to}, not to {name}: the owner's word is for one "
                                        "hub — a new form that starts with «To: {name}.»")
NO_HUB = T("core.busgate.no_hub", "gate: {ref} holds this text, but the core cannot tell which hub it is for: a form says it on its "
                                  "first line; the owner's own message is «To: <contact>.» and this text, or this text "
                                  "alone, in answer to your question that starts with «To: <contact>.»; other words of his "
                                  "around the text and the hub of a session's request do not tell it, and a hub not "
                                  "checked yet or changed since his word does not count — a new form that starts with "
                                  "«To: {name}.», with this very name")
FILES = T("core.busgate.files", "gate: {ref} holds this text, but does not let these files go: {files}. A file goes when the "
                                "form, or the owner's own message, names it in quotes, it waited in a request to {name} when "
                                "the form was asked, and no other file of that name waits there: a new form that lists the "
                                "files by name in quotes. Two different files of one name wait: first hub bus decline {src} "
                                "--why 'send the words and the file again, the file under another name'. Or send the words "
                                "without them (--text)")
HIDDEN = T("core.busgate.hidden", "gate: the card {ref} holds hidden characters ({chars}), and the owner did not see them — a "
                                  "new form without them in the question and in the text")
MARKED = T("core.busgate.marked", "gate: the card {ref} holds a label of the core ([hub:m…]) in the text: the core takes it off, so "
                                  "the owner approved another text than the one that would go — a new form without it")
UNSEEN = T("core.busgate.unseen", "gate: the owner's card shows {most} characters of the letter (one inside a compound emoji "
                                  "takes 8 of them) and no hidden characters (here: {chars}), and a text he does not see does "
                                  "not go to another hub: shorten it, or take the hidden ones out")
GIVEN_UNSEEN = T("core.busgate.given_unseen", "gate: this page did not show the letter as it is written: reload the page and "
                                              "press again. If that does not help, press «Do not give»: the session can ask "
                                              "again")
KEYS = T("core.busgate.keys", "gate: the reason has a key-like text, the bus does not carry it: a reason without it (a new "
                              "form), or decline without --why")
# to the liaison, in the frame of a deputy's answer on its form, after «They ask back — answer them» (deputyroute.reply)
ASK_BACK = T("core.busgate.ask_back", " only by a new form: it starts with «To: {hub}.», and the answer is the description of "
                                      "«Send»; after the press — hub bus send {hub} --thread {thread} --text '…'")
ASK_BACK_VIA = T("core.busgate.ask_back_via", " only by a new form with the answer in its question: you have no command that "
                                              "writes to {session}. A «Send» that comes through {session} does not let the "
                                              "text go either: that takes the owner's press")
# to a deputy, under the liaison's form in their frame (core/deputyroute.py)
DEPUTY_HOW = T("core.busgate.deputy_how", " To let the text go, the answer is exactly «Send»; any other words do not "
                                          "send it.")


def on(st):
    return (st or {}).get("bus_gate") is not None   # {} — on, with the default acknowledgements


def holds(st, name, owned=None):
    """The gate holds words to this contact: it is on, and the contact is not one of the hub's own owners in remote mode
    (nobody sits at this hub's page to press «Send»; owned — busstate.owners(st), if the caller has it)."""
    from core import busstate
    return on(st) and name not in (busstate.owners(st) if owned is None else owned)


def started(config):
    """The field core.started carries for the gate of hub.json: {"bus_gate": the owner's acknowledgements, if listed}, or
    nothing — no gate: no key, or false. Any other value is the gate («true», «Owner»: he meant it on), and a list of
    acknowledgements that is no list lets none go."""
    bus = config.get("bus") if isinstance(config, dict) else None
    if not isinstance(bus, dict) or bus.get("gate") in (None, False):
        return {}
    ack = bus.get("gate_ack")
    return {"bus_gate": {} if ack is None else {"ack": [p for p in ack if isinstance(p, str)][:20] if isinstance(ack, list) else []}}


def fold(st, data):
    """core.started: the gate of this core (`bus_gate`), or none — a core that does not ask for it folds as before."""
    got = data.get("bus_gate")
    if isinstance(got, dict):
        st["bus_gate"] = {"ack": got["ack"]} if isinstance(got.get("ack"), list) else {}
    else:
        st.pop("bus_gate", None)


# --- texts ----------------------------------------------------------------------------------------------------------

SPACES = re.compile(r"[^\S\x0b\x0c\x1c-\x1f\x85]+")   # a control character is not a space he saw


def flat(text):
    """The words with every run of spaces and line breaks one space: a card shows a text the way its form was typed."""
    return SPACES.sub(" ", str(text or "")).strip(" ")


def _own(text):
    """A text as the gate compares it: one space, no quotes around it."""
    text = flat(text)
    for a, b in (("«", "»"), ("\"", "\"")):
        if len(text) >= 2 and text[0] == a and text[-1] == b:
            return text[1:-1].strip()
    return text


def _plain(text):
    return flat(text).casefold().rstrip(".!")


def _said_in(key, *english):
    """The core's words of this key in every language, in lower case, with their English twins."""
    return {flat(w).casefold() for w in (*english, *langdata.words("words", key))}


def _yes(label):
    """The label is exactly «Send» (or its translation, words.bus_send), spaces and case aside: the liaison writes the
    labels, so a prefix («Send later», «Send nothing yet») is no consent."""
    return flat(label).casefold() in _said_in("bus_send", "send")


def _acks(st):
    """The acknowledgements that go without a card: the owner's list, or the default."""
    got = (st.get("bus_gate") or {}).get("ack")
    return {_plain(p) for p in (got if isinstance(got, list) else (*ACK, *langdata.words("words", "bus_ack")))} - {""}


JOINS = {0x200C, 0x200D}                                          # between the parts of an emoji, in some scripts
VARIANTS = {*range(0xFE00, 0xFE10), *range(0xE0100, 0xE01F0)}      # the look of the character before
BLANKS = {0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, *range(0x180B, 0x1810), 0x2065, 0x2800, 0x3164, 0xFFA0,
          *range(0xFFF0, 0xFFF9), 0x16FE4, 0x1D159}   # letters with no look


IDEOGRAPHS = ((0x3400, 0xA000), (0xF900, 0xFB00), (0x20000, 0x33480))
UNJOINED = (*IDEOGRAPHS, (0x2E80, 0x3400), (0xA000, 0xA4D0), (0xAC00, 0xD800))   # scripts of East Asia: no joiners


def _joins(c):
    """An emoji, or a letter or a mark of a script that uses joiners."""
    return c >= 0x0590 and unicodedata.category(chr(c)) in ("Lo", "Mn", "Mc", "So", "Sk") and not any(a <= c < b for a, b in UNJOINED)


def _glue(c, before, after):
    """c is how the characters around it are written: a joiner beside an emoji or a letter of a script that uses them, the emoji
    or text look of a sign, a variant of an ideograph. After any other character it changes nothing and can only carry
    a text of its own; what an ideograph's variant could carry the core does not tell."""
    if c in JOINS:
        return before not in JOINS and (_joins(before) or _joins(after))
    if c in (0xFE0E, 0xFE0F):
        return before == 0x2139 or before not in VARIANTS | JOINS and not (chr(before).isalpha() or chr(before).isspace())
    return c in VARIANTS and any(a <= before < b for a, b in IDEOGRAPHS)


def _hidden_at(text):
    """The characters of a text that no client shows: control, direction, zero-width, blank and tag ones, and variants
    and joiners where they change nothing (a whole instruction can be written in them): {their place: U+XXXX}."""
    out, before, codes = {}, None, [*map(ord, text)]
    for n, (c, after) in enumerate(zip(codes, [*codes[1:], 0])):
        if before is None or not _glue(c, before, after):
            if c in JOINS | VARIANTS | BLANKS or c >> 12 == 0xE0 or unicodedata.category(chr(c)) in ("Cc", "Cf", "Co", "Cs"):
                out[n] = f"U+{c:04X}"
        before = c
    return out


def _hidden(text):
    """The hidden characters of a text (_hidden_at), the first five kinds as a line; "" — none."""
    return ", ".join(sorted(set(_hidden_at(flat(text)).values()))[:5])


# --- which hub a ground is for --------------------------------------------------------------------------------------

# what may follow the name after «To:»: the line's end, a mark or a dash — not a word («To: Anna Lee» is not «anna»)
ENDS = re.compile(r"\s*(?:$|[,:;!?…()\[\]—–|·]|[.\"'»”](?!\w)|-(?=\s))")


def _contacts(st):
    return (st.get("bus") or {}).get("contacts") or {}


def _key(st, hubs):
    """The key of the hub, if these names are of one, known and checked; None — not so."""
    c = _contacts(st).get(next(iter(hubs))) if len(hubs) == 1 else None
    return c.get("fp") if c and c.get("status") == "known" and c.get("verified") else None


def _holder(st, fp):
    """The local name of the hub with this key now; None — there is none, or it is no more known and checked."""
    return next((n for n in _contacts(st) if fp and _key(st, {n}) == fp), None)


def _to(st, text):
    """Whom a text says outright it is for, «To: <contact>.» on its first line: (the hub's key or None, the words after it);
    None — it does not start so. By its local name, which wins, or a name the owner gave it (his alias, the person he
    linked), the longest; never by its label (busstate.shown): the other hub chose it and can change it any day. A name of
    a contact not known or not checked counts too: it is not a shorter name of another."""
    said = re.match(r"\s*(?:" + "|".join(map(re.escape, _said_in("bus_to", "to"))) + r")\s*:[^\S\n]*(.*)", text, re.IGNORECASE)
    if not said:
        return None
    head, best, hubs, rest = flat(said[1]), (), set(), ""
    for n, c in _contacts(st).items():
        for name in filter(None, (n, flat(c.get("alias")), flat((c.get("person") or {}).get("name")))):
            hit = re.match(re.escape(name), head, re.IGNORECASE)
            end = hit and ENDS.match(head, hit.end())
            rank = (name == n, hit.end()) if end else ()
            if rank > best:
                best, hubs, rest = rank, set(), head[end.end():]
            if rank and rank == best:
                hubs.add(n)
    return _key(st, hubs), rest + text[said.end():]


def _alone(text):
    """A text without the spaces, the quotes and the marks around it; a question mark and a minus are words of their own."""
    return flat(text).strip(" «»“”\"'`.,:;!…—–")


# --- the turn, its requests and their files -------------------------------------------------------------------------

def _requests(st, msgs):
    """The sessions' requests these messages of the liaison are about, by the core's facts: a request, the owner's answer
    to the liaison's question about one, or an answer to its earlier form about one."""
    from core import busstate
    about, cards = busstate._asked(st).get("about") or {}, st["bus"].get("cards") or {}
    out = set()
    for m in msgs:
        out.update([m["id"]], (r["id"] for r, _ in about.get(m["id"], ())))
        out.update(cards.get(m.get("answers_question") or (m.get("hubbus") or {}).get("route"), {}).get("reqs", ()))
    return out


def _turn(st, sess):
    """The messages the liaison's turn is on: what it took and the prompt put into it, as busstate._turn_words reads them,
    and every other message inserted since the turn began — the session keeps the mark of the last one only, and Claude
    Code does not report each."""
    from core import busstate
    msgs = st.get("messages") or {}
    ids = busstate.turn_marks(st, sess) + [
        i for i, m in msgs.items() if m.get("session") == sess["name"] and m.get("injected")
        and (m.get("delivered_at") or 0) >= (sess.get("turn_ts") or float("inf"))]
    return [msgs[i] for i in dict.fromkeys(ids) if i in msgs and msgs[i].get("state") != "failed"]


QUOTED = ("«([^«»\n]+)»", "“([^“”\n]+)”", "\"([^\"\n]+)\"", "`([^`\n]+)`", r"(?<!\w)'([^'\n]+)'(?!\w)")


def _waiting(st, name):
    """The files still to go to this hub (`asked`), in every request to it, each with its names in lower case: its own and
    its safe label, by which the liaison sees it."""
    from core import liaison
    return [(r, (flat(r["name"]).casefold(), liaison.safe_label(r["name"]).casefold()))
            for r in (st["bus"].get("files_out") or {}).values() if r["state"] == "asked" and r["contact"] == name]


def _files(st, name, text, reqs):
    """The ids of the files the text lets go to this hub, as they are at this moment: what stands in quotes, whole, is the
    name of a waiting file («report.pdf» is not found in «final report.pdf», nor in a link). Of two different files of one
    name — the one of the requests the text is about (reqs), else neither."""
    waiting, out = _waiting(st, name), set()
    for said in {flat(x).casefold() for form in QUOTED for x in re.findall(form, str(text or ""))}:
        rows = [r for r, names in waiting if said in names]
        kinds = {r["sha256"] for r in rows}
        if len(kinds) > 1:
            kinds = {r["sha256"] for r in rows if r["msg"] in reqs}
        out.update(r["id"] for r in rows if kinds == {r["sha256"]})
    return sorted(out)


# --- the liaison's form and the owner's press -----------------------------------------------------------------------

def plain(form):
    """A form (the input of AskUserQuestion) with the mark `plain` on each question: the page and Telegram show it as it is
    written, and the answer says so."""
    return {**form, "questions": [{**q, "plain": True} if isinstance(q, dict) else q for q in form.get("questions") or []]}


def liaison_asked(st, sess, rid, ts):
    """The liaison asked a form (reducer): the bus's own bookkeeping of it, then what a press on it would let go."""
    from core import busstate
    busstate.liaison_asked(st, sess, rid, ts)
    ask = next((a for a in sess.get("asks") or [] if rid and a.get("request_id") == rid), None)
    if not (on(st) and ask and ask.get("id")) or not st.get("bus"):
        return
    ask["input"] = plain(ask.get("input") or {})
    reqs, cards = _requests(st, _turn(st, sess)), st["bus"].setdefault("cards", {})
    cards[ask["id"]] = {"ts": ts, "reqs": sorted(reqs),
                        "qs": [_question(st, q, reqs) for q in ask["input"]["questions"] if isinstance(q, dict)]}
    waits = {a.get("id") for a in sess["asks"]}   # he may answer it after thirty later ones
    for old in sorted(cards.keys() - waits - _unsent(st, ts), key=lambda k: cards[k]["ts"])[:-CARDS_KEPT]:
        cards.pop(old)


def _unsent(st, ts):
    """The liaison's forms that still let a message go: with a «Send» he pressed, or words he typed in the form's field,
    within a day, that have sent nothing yet. Thirty later forms may be asked before that message goes."""
    pressed = {qid for qid, card in _cards(st) if any(not _spent(st, qid, n) for n in _pressed(card, ts))}
    return pressed | {m["answers_question"] for mid, m in (st.get("messages") or {}).items()
                      if _in_field(st, m) and _typed(st, mid, ts) and not _spent(st, mid)}


def _question(st, q, reqs):
    """What the gate keeps of one question: its text, the key of the hub it names, and what a press of its «Send» lets go — the
    option's index, its description and the ids of the files. No `shown`: nothing here to press (no «Send», two of
    them, or an empty or oversized text)."""
    send = [n for n, o in enumerate(q.get("options") or []) if isinstance(o, dict) and _yes(o.get("label"))]
    text = _own(q["options"][send[0]].get("description")) if len(send) == 1 else ""
    said = q.get("question")
    fp = (_to(st, str(said or "")) or (None,))[0]
    if not text or len(text) > SHOWN_MAX:
        return {"q": said, "fp": fp}
    return {"q": said, "send": send[0], "shown": text, "fp": fp, "files": _files(st, _holder(st, fp), said, reqs)}


def liaison_answered(st, ask, data, ts):
    """The owner answered the liaison's form (reducer): the bus's own bookkeeping of it, then the questions whose «Send» he
    pressed himself — his own channel, not a module's request in his name; the client drew the form plain and names the
    press by the option's index (`picked`), and his answer is that option alone, with no words of his."""
    from core import busstate, guards, owner
    busstate.liaison_answered(st, ask.get("request_id"), ts)
    card = ((st.get("bus") or {}).get("cards") or {}).get(ask.get("id"))
    if not on(st) or card is None or data.get("behavior") != "allow" or guards.from_owner_strict(st, data) is not None:
        return
    picks, answers, keys = owner.picks(data.get("picked")), data.get("answers") or {}, [q.get("q") for q in card["qs"]]
    _field_typed(st, ask, card, data)
    if data.get("plain") is not True:
        return
    card["pressed"] = {"ts": ts, "n": [
        n for n, q in enumerate(card["qs"]) if "shown" in q and keys.count(q["q"]) == 1
        and picks.get(q["q"]) == [q["send"]] and _yes(owner.answer_words(str(answers.get(q["q"]))))]}


def _field_typed(st, ask, card, data):
    """What he typed in the field of a card with one question, on the page or by a reply in Telegram: the message about his
    answer is the core's note, so the card keeps his words, for _typed. None from the CLI: `hub answer` does not say
    whether a person typed it. None that starts with an option's label either: a press with a comment comes as «label —
    comment», with no `picked` when the page cut the description, and the label is the liaison's text."""
    from core import owner
    answers = data.get("answers") or {}
    if len(card["qs"]) != 1 or data.get("channel") == "cli" or owner.picks(data.get("picked")) or not owner.own_words(ask, answers):
        return
    words = str(answers.get(card["qs"][0].get("q")) or "")
    if words and not flat(words).casefold().startswith(_labels(ask)):
        card["typed"] = {"text": words, "word": _word(st, words, {card["qs"][0].get("fp")} - {None})}


def _labels(ask):
    """The labels of a card's options, as they are compared."""
    options = [o for q in (ask.get("input") or {}).get("questions") or [] if isinstance(q, dict) for o in q.get("options") or []]
    return tuple(filter(None, (flat(o.get("label")).casefold() for o in options if isinstance(o, dict))))


# --- the grounds ----------------------------------------------------------------------------------------------------
# each — {"gate": what the message carries, "to": the hub it is for, "files": the ids of the files that may go with it,
#         "used": it has sent its message, "hidden": what of it the owner did not see, "marked": he saw a label of the core
#         in the text, and it does not go}

def _spent(st, ref, n=0):
    """This word of his has sent its message: one word — one message, and a refused one is none. (One nobody took expires in
    a week, when the word is no ground any more: AGE.)"""
    return any((g := o.get("gate") or {}).get("ref") == ref and g.get("n", 0) == n and o.get("status") != "refused"
               for o in ((st.get("bus") or {}).get("out") or {}).values())


def _ground(st, by, qid, card, n, own, **who):
    gate, q = {"by": by, "ref": qid, **({"n": n} if n else {}), **who}, card["qs"][n]
    return {"gate": gate, "to": _holder(st, q.get("fp")), "files": q["files"], "used": _spent(st, qid, n),
            "hidden": _hidden(f"{q['q']} {q['shown']}"), "marked": own != q["shown"] != bustext.own_words(q["shown"])}


def _cards(st):
    return sorted(((st.get("bus") or {}).get("cards") or {}).items(), key=lambda kv: -kv[1]["ts"])


def _holds_text(approved, own):
    """The approved text is the whole text to send, or was before busstate.own_words took the core's labels off the liaison's
    text (_ground: "marked", refused with the way out). own=None — any approved text (_differs)."""
    return bool(approved) and (own is None or own in (approved, _own(bustext.own_words(approved))))


def _pressed(card, ts):
    """The numbers of the form's questions whose «Send» the owner pressed, within a day."""
    press = card.get("pressed") or {}
    return press.get("n") or () if ts - (press.get("ts") or 0) <= AGE else ()


def _by_card(st, ts, own):
    """The liaison's forms on which the owner pressed «Send» with exactly this text, the latest first."""
    for qid, card in _cards(st):
        for n in _pressed(card, ts):
            if _holds_text(card["qs"][n].get("shown"), own):
                yield _ground(st, "card", qid, card, n, own)


def _by_deputy(st, ts, own):
    """The liaison's forms a deputy answered «Send» to, with exactly this text: the form has one question, it is still at
    the deputy or was closed on this answer (deputy_decided), the core itself sent it to them and it held the question
    and the text whole; their latest words, within a day, are exactly «Send»."""
    from core import liaison
    asks = {a["id"]: a for a in ((st.get("sessions") or {}).get(liaison.NAME) or {}).get("asks") or []}
    for qid, card in _cards(st):
        dep = asks.get(qid, card).get("deputy") or {}
        if len(card["qs"]) == 1 and _holds_text(card["qs"][0].get("shown"), own) and ts - (dep.get("answered") or 0) <= AGE \
                and _acts(st, dep) and _saw(st, dep, card["qs"][0]) and _yes(_own(_plain(dep["words"][-1])).rstrip(".!")):
            yield _ground(st, "deputy", qid, card, 0, own, name=dep["name"])


def _saw(st, dep, q):
    """The core's message with the form to the deputy (kept with its text, busstate._delivered) held the question and the
    text to send whole: a longer form is cut (reducer._card_text), and what they did not see they did not approve."""
    shown = flat((st["bus"]["out"].get(dep.get("out")) or {}).get("text"))
    return flat(q["q"]) in shown and q["shown"] in shown


def _acts(st, dep):
    """The deputy who answered acts for the owner now: he is away with the deputies, they decide everything in their area,
    under the same appointment and in the same away; the answer came from their hub on the bus — through a session of
    this hub the core has nobody's word but that session's."""
    from core import deputies, deputyroute
    return dep.get("state") in (deputyroute.ANSWERED, deputyroute.DECIDED) and dep.get("kind") == "bus" \
        and dep.get("all") is True and deputyroute._ground(st, {"deputy": dep}) is None \
        and dep["pid"] in deputies.included(st) and deputyroute.this_away(st, {"deputy": dep}) == dep["pid"]


def deputy_reply(st, ev, item):
    """A deputy's answer on the liaison's form, come in the thread the core opened for it: the frame the liaison reads
    (deputyroute.reply records their words on the card), and the item is closed by it. None — an ordinary message. The
    thread has no source session (the form is the liaison's own), so without the gate the liaison gets such an answer as
    any message of another hub, and the card stays without it. Hidden characters in it are told, as in any message."""
    from core import coretext, deputyroute, liaison
    frame = deputyroute.reply(st, ev, item, liaison.NAME) if on(st) and item.get("route") else None
    if frame:
        item["passed_to"] = [*(n for n in item.get("passed_to") or () if n != liaison.NAME), liaison.NAME]
        item.update(outcome="passed", done=ev["ts"], direct=True)
        if item.get("finding"):
            frame = coretext.join(frame, liaison.IN_FINDING.format(finding=item["finding"]))
    return frame


def to_give(st, item):
    """The item still has to reach the liaison: it has no outcome, or it is a deputy's answer, closed as it was given
    (was_given), and the message with it did not reach the liaison."""
    if item.get("outcome") is None or not was_given(item):
        return item.get("outcome") is None
    return ((st.get("messages") or {}).get(item.get("message")) or {}).get("state") == "failed"


def was_given(item):
    """A deputy's answer the liaison was given (deputy_reply): nothing else is ever passed to the liaison. Given again, it
    is not said again: their words on the card stay in the order they came (deputyroute.reply), or an old «Send» would
    stand after their «Don't send»."""
    from core import liaison
    return liaison.NAME in (item.get("passed_to") or ())


def deputy_decided(st, ask, ts):
    """`hub decided --card qN` closes the liaison's form on its deputy's answer: the bus's own bookkeeping of it, and the
    answer stays with the card."""
    from core import busstate
    busstate.liaison_answered(st, ask.get("request_id"), ts)
    card = ((st.get("bus") or {}).get("cards") or {}).get(ask["id"])
    if on(st) and card is not None:
        card["deputy"] = dict(ask["deputy"])


def deputy_text(st, sess, ask, text_of):
    """The card's questions as the deputy's frame shows them (text_of — reducer._card_text): the liaison's form under the
    gate goes whole, not cut, as a block of code (their hub draws a message as Markdown, and a block of code as it is
    written), with the answer that lets it go."""
    from core import busstate, coretext, liaison
    if not on(st) or not liaison.is_liaison(st, sess["name"]):
        return text_of(ask)
    text = text_of(ask, busstate.SEND_MAX)
    fence = "`" * max(3, 1 + max(map(len, re.findall("`+", text)), default=0))
    return coretext.join(f"\n{fence}\n", text, f"\n{fence}\n", DEPUTY_HOW)


def _said_at(m):
    """When the owner said the words of a message: a copy of an errand's words is as old as the words (core/errands.py)."""
    return m.get("said_at") or m.get("created") or 0


def _typed(st, mid, ts):
    """The words the owner typed in message mid, within a day; None — it is not such a message: not his own channel (a
    session, a module's request in his name, another hub), a script's with no terminal (`no_tty`: nobody typed it), one
    sent by voice to a core that did not take it for his (core/spoken.py sent), a note of the core in his name (a press
    on a card, a ×, a decline), a page button, or a comment in «Files» (it carries a
    quote of the file). Of an answer to a card — only his answer, without the core's head with the question; one typed in
    the card's own field is on the card (liaison_answered)."""
    from core import guards, spoken, tools
    m = (st.get("messages") or {}).get(mid or "") or {}
    if not m.get("from_owner") or m.get("channel") not in guards.OWNER_CHANNELS or tools.dismissal(m) \
            or any(m.get(k) for k in ("card_declined", "action", "comment", "no_tty")) or spoken.sent(m) \
            or ts - _said_at(m) > AGE:
        return None
    return _in_field(st, m).get("text") if m.get("on_behalf") else str((m.get("answer_body") if m.get("answers_question") else spoken.words(m)) or "")


def _in_field(st, m):
    """What he typed in the field of the liaison's card, for the core's note about that answer; {} — nothing."""
    card = ((st.get("bus") or {}).get("cards") or {}).get(m.get("answers_question")) or {}
    return card.get("typed") or {} if m.get("on_behalf") else {}


def _word(st, typed, asked):
    """The hub his words are for, by key, and the words without its name: the one after their «To:», or the one hub of the
    question (asked); None — no hub."""
    fp, words = _to(st, typed) or (next(iter(asked)) if len(asked) == 1 else None, typed)
    return {"fp": fp, "words": _alone(words)} if fp else None


def word_taken(st, msg):
    """The owner's message is received (reducer): the hub its words are for is kept with it, by key — the one after its «To:», or
    the one hub that the liaison's question he answers names there, or that he wrote it to himself (--to). The hub of the
    request that question came from is not whom he answered."""
    if not on(st) or not (typed := _typed(st, msg["id"], msg["created"])):
        return
    card = ((st.get("bus") or {}).get("cards") or {}).get(msg.get("answers_question"), {})
    asked, to = {q.get("fp") for q in card.get("qs", ())}, msg.get("bus_to")
    asked = asked - {None} | {_key(st, {to})} if to else asked   # a question that names no hub: his --to does; with none — no hub
    if word := _word(st, typed, asked):
        msg["bus_word"] = word


def _by_words(st, ts, own, mid):
    """The owner's message mid, if the text stands in what he typed: a ground when it is all he typed, after «To: <contact>.» or
    alone, for the hub kept with it (word_taken). The hub of a request a session brings with his words afterwards is not
    whom he meant. Any other words of his may turn the text over («do not say yet that …») or name another hub («Pat asked,
    tell Marina: …»): the core does not read them. It has no card, so its files are those that wait at the send."""
    typed = _typed(st, mid, ts)
    if not own or not typed or not bustext.stands(own, flat(typed)):
        return
    m, all_ = st["messages"][mid], _alone(typed)
    word = m.get("bus_word") or _in_field(st, m).get("word") or {}
    whole = _alone(own) in (word.get("words"), all_) and all_.endswith(word.get("words") or "")   # nothing was added to it since
    to = _holder(st, word.get("fp")) if whole else None
    yield {"gate": {"by": "owner", "ref": mid}, "to": to, "files": _files(st, to, typed, _requests(st, [m])),
           "used": _spent(st, mid), "marked": False, "hidden": ""}   # what he typed himself is his


def _missing(ground, name, files, src):
    """Why this ground does not let the message go to this hub with these files; None — it does."""
    ref = ground["gate"]["ref"]
    if ground["hidden"]:
        return HIDDEN.format(ref=ref, chars=ground["hidden"])
    if ground["marked"]:
        return MARKED.format(ref=ref)
    if ground["to"] is None:
        return NO_HUB.format(ref=ref, name=name)
    if ground["to"] != name:
        return OTHER_HUB.format(ref=ref, to=ground["to"], name=name)
    if ground["used"]:
        return (USED_WORDS if ground["gate"]["by"] == "owner" else USED).format(ref=ref)
    other = [f["name"] for f in files or () if f["id"] not in ground["files"]]
    return FILES.format(ref=ref, files=", ".join(other), name=name, src=src) if other else None


def decide(st, ts, name, text, data=None, files=None, src=None):
    """What lets this text go to the hub `name` under the gate: ({"by": "card"|"owner"|"deputy"|"ack", "ref": …}, None), or
    (None, why). data — the liaison's request (text_from, owner_words); files — those it carries, of the request src."""
    own, data, why = _own(text), data or {}, None
    if not files and _plain(text) in _acks(st):
        return {"by": "ack"}, None
    for ground in (*_by_words(st, ts, own, data.get("text_from")), *_by_words(st, ts, own, data.get("owner_words")),
                   *_by_card(st, ts, own), *_by_deputy(st, ts, own)):
        missing = _missing(ground, name, files, src)
        if missing is None:
            return ground["gate"], None
        why = why or missing
    return None, why or NEEDED


# --- how far the text is from an approved one -----------------------------------------------------------------------

PART = 40    # characters shown on each side of the first difference
ALIKE = 0.5  # the share of the texts in common, from which one is the other retyped; below it — another text


def _differs(st, ts, name, own):
    """The refusal of a text with no ground when a card would let another text go to this hub right now: it names the card
    and the first place the two differ, as the gate compares them. Of several cards — the one most alike, then the latest.
    None — there is no such card, only one with files, or the text is another one (ALIKE). It explains a refusal and
    decides nothing."""
    near, best = None, 0
    for ground in (*_by_card(st, ts, None), *_by_deputy(st, ts, None)):
        if ground["files"] or _missing(ground, name, None, None):
            continue
        gate = ground["gate"]
        shown = st["bus"]["cards"][gate["ref"]]["qs"][gate.get("n", 0)]["shown"]
        at = _same(shown, own)
        alike = _alike(shown, own, at)
        if alike >= ALIKE and alike > best:
            best, near = alike, DIFFERS.format(ref=gate["ref"], approved=_part(shown, at), own=_part(own, at))
    return near


def _same(a, b):
    """How many characters two texts start with in common."""
    return next((n for n, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))


def _alike(a, b, at):
    """The share of two texts in common, 0…1: their words, or their start (at characters) and end — a script with no
    spaces has one word. By counting: a text may be long, and there may be dozens of cards."""
    words, others = Counter(a.split(" ")), Counter(b.split(" "))
    ends = at + _same(a[at:][::-1], b[at:][::-1])
    return 2 * max((words & others).total() / (words.total() + others.total()), ends / (len(a) + len(b)))


def _part(text, at):
    """A few words of a text around the place `at`, hidden characters by their codes; … — the text goes on there."""
    start = at + 1
    for _ in range(3):   # the word of the place and two before it
        start = text.rfind(" ", 0, max(start - 1, 0)) + 1
    start, end = max(start, at - PART), min(len(text), at + PART)
    if end < len(text):
        end = max(text.rfind(" ", at + 1, end + 1), 0) or end
    codes = _hidden_at(text)
    said = "".join(f"<{codes[n]}>" if n in codes else text[n] for n in range(start, end))
    return ("…" if start else "") + said + ("…" if end < len(text) else "")


# --- where the gate stands ------------------------------------------------------------------------------------------

def granted(st, ts, name, text, data, files, src):
    """What busstate._send_request writes on the outgoing message: {} — the gate does not hold it, {"gate": the ground}
    under it, or the refusal (a forms.Why with the code `gate`)."""
    if not holds(st, name):
        return {}
    ground, why = decide(st, ts, name, text, data, files, src)
    his = any(_typed(st, (data or {}).get(k), ts) for k in ("owner_words", "text_from"))   # his message, not a card
    if why is NEEDED and not files and not his:   # here, not in decide: `declined` reads NEEDED as «no ground»
        why = _differs(st, ts, name, _own(text)) or why
    return {"gate": ground} if ground else forms.Why(why, "gate")


def declined(st, ts, item, why, notice):
    """The liaison closes an item with this reason, whole: what its notice to the other hub takes from the gate
    (busstate._decline_notice), or the refusal, before the item is closed. Under the gate the reason goes only on a
    ground, like any other text, and whole (the state keeps its start); with none the notice says «no explanation». A
    reason he approved that cannot go (its form is spent, for another hub; a key in it; its size) is a refusal: it is
    never dropped in silence. notice — the other hub gets one."""
    from core import busstate, redact
    if not (notice and why and holds(st, item["contact"])):
        return {}
    ground, missing = decide(st, ts, item["contact"], why)
    if ground is None:
        return {"why": None} if missing is NEEDED else forms.Why(missing, "gate")
    bad = KEYS if redact.mask(why) != why else busstate._text_refusal(why)
    return forms.Why(bad, "gate") if bad else {"why": why, "grant": {"gate": ground}}


def ask_back(st, name, usual, **who):
    """How the session that asked answers a deputy who asks back (usual — deputyroute's BACK_BUS, BACK_VIA; who — their hub
    and the thread, or the session of their channel). The liaison under the gate: its guard runs no `hub send`, and its
    words need a ground."""
    from core import liaison
    if on(st) and liaison.is_liaison(st, name):
        usual = ASK_BACK if "hub" in who else ASK_BACK_VIA
    return usual.format(**who)


def letter(text):
    """The words of a secret's letter as its card shows them (core/bussecret.form): hidden characters by their codes, and
    a long text cut."""
    from core import buscards
    return buscards._visible(text, LETTER_SHOWN)[:LETTER_SHOWN + 1]


def unseen(st, name, data):
    """Why the letter of a secret a session gives (bus.secret_requested, core/bussecret.py) cannot go under the gate: its
    card does not show it whole, and the owner's «Give» would send the rest unseen; None — it is shown whole, or the
    owner wrote it himself (press)."""
    from core import buscards
    text = data["text"]
    if data.get("press") is True or not holds(st, name):
        return None
    hidden = _hidden(text)
    return UNSEEN.format(most=LETTER_SHOWN, chars=hidden or "—") if hidden \
        or letter(text) != buscards._visible(text, len(text)) else None


def given(st, o, data):
    """The owner's «Give» on the card of the letter o is refused under the gate if the page did not draw the card plain
    (one opened before an update, a card asked before the gate was on)."""
    from core.reducer import Rejected
    if o and data.get("pick") == "give" and data.get("plain") is not True and holds(st, o["contact"]):
        raise Rejected(GIVEN_UNSEEN)


def raised(st):
    """The liaison's mark in its launch (reducer.spawn_action): "gate" — with the gate's instructions (core/liaison.GATE)."""
    return "gate" if on(st) else True

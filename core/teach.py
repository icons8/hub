"""How the person learns of directions and specialists: one line under a result in the hub's feed, at the moment the word
is of use to them. It offers to make the helper that has just answered a direction (its project goes on) or a specialist
(the third matter in one folder within a week). The fold; hubd's part (git, a day gone by) is core/teachjob.py.

The case is a result with no error that lands in the hub's feed: the reply of a session that stands in it
(core/infeed.py), or the hub's words on what its executor brought, both in a chain the owner began. What the state says is
weighed at once (kind_of), the rest a tick later (due): git with a commit, not the hub's own folder, no open question,
nobody at work, nothing in the queues, a day since the last offer. A case that does not pass is not kept: the next
result is another one.

- direction: they came back to it - the matter is from "Continue where you left off" (core/resume.py), or they gave words
  about this folder on two of their days. Not where a session leads one already.
- specialist: HELPERS helpers of one folder within a week; only once the direction is settled there (it is led, refused,
  or not offered on this hub at all).
- no direction where the catalog has no directions tool: what the line promises could not be kept.
- the line teaches a word: a hub with KNOWN directions (specialists) is offered none, so a big hub hears nothing.

The facts: teach.offered, teach.made, teach.written and teach.expired (hubd), teach.shown (the page: it was on a screen), teach.dismissed ("Not
needed": for this folder and kind, for good) and teach.restored (its "Undo"). "Yes" has no event of its own: it is
task.backlog or session.role_set with `teach`: the id of the offer, so an earlier core after a rollback folds a direction
as a direction. A direction is `making` until hubd has given the session the folder's name (session.renamed) and said
teach.made: the name and the new line come together, and a name is never given for a direction that was refused. Then the
session gets what makes "I will remember" true: the directions tool, and the core's message to write down now what this
conversation decided and left (DIRECTION, SPECIALIST). `write` waits for it: nothing on the disk after that turn - the message
goes once more (teach.written).

st["teach"] = {folders, case?, offer?, write?, last?, said?}
folders - {folder: {days: [the last two of their days with words about it], born: [[ts, name] of the last helpers],
          asked: {kind: {ts, n}}, no: [kinds]}}; n - offers shown and left with no answer: the second is a refusal
said    - the hub's last words, the row a line stands under when the hub tells what its executor brought
offer   - {id, kind, session, folder, at, n, ts, state: open | declined | making | made, shown?, name?}; gone when the person writes on,
          a day later, or when the folder gets its direction another way
It is on only after a core that says so (core.started MARK): an earlier journal folds as before."""
import re

from core import chain, forms, guards, minihub, owner, sessionrows
from core.coretext import T
from core.dispatch import NEXT

MARK = "teach_on"
KINDS = ("direction", "specialist")
KNOWN = 3                # so many of a kind on the hub: they know the word
HELPERS = 3
DAY, WEEK = 86400, 7 * 86400
STRIKES = 2
LOOK = 60                # s: a case older than this is no moment any more (hubd was down, a long tick)
FOLDERS = 200            # records kept; what they refused and were asked is never dropped
TOOL = "directions"
GONE = ("removed", "closed", "failed")
WORKING = ("starting", "busy", "dialog", "held")

OVER = T("core.teach.over", "this offer is over: the person wrote on, a day went by, or it is settled already")
OVER_CODE = "teach_over"
DIRECTION = T("core.msg.teach_direction",
              "The owner pressed \u00abMake it a direction\u00bb under your result: from now on you lead the direction {slug} (its repo: "
              "{folder}), in this same conversation. They were promised that you remember what was decided and what is left, "
              "and its backlog is empty. Fill it now, from this whole conversation{others}, before anything else:\n"
              "1. the goal: hub direction {slug} doc create \"Goal\" --content \"<what this project is and where it goes, how the owner "
              "wants it done>\";\n"
              "2. every decision of the owner that holds from now on, one by one, their exact terms, numbers and dates in it: hub "
              "direction decide {slug} \"<title>\" --decision \"\u2026\" --context \"<why>\";\n"
              "3. everything that is not done yet, and every question that waits for the owner: hub direction {slug} task create \"<what>\" "
              "-d \"<what is known, what it waits for>\".\n"
              "Write what a colleague who has not read this conversation needs to go on; nothing you are not sure of, no secrets. "
              "Then check with hub direction resume {slug} that nothing is missing. Do not begin the work itself. End with one to three "
              "short plain sentences to the owner, so that they see what you remember and can put it right: what is decided, what is "
              "left. More than three things of a kind: the main ones \"and N more\". For example: \"Written down. Decided: three goods in "
              "a row, a filter by size. Left: the delivery page, it needs the price out of town.\"",
              "You made this session a direction. It is writing down what was decided and what is left to do.")
SPECIALIST = T("core.msg.teach_specialist",
               "The owner pressed \u00abMake it a specialist\u00bb under your result: from now on you are the hub's specialist for this "
               "kind of work, in this same conversation, and more of it will come to you. They were promised that you remember their "
               "rules, and were asked for no description. Now, before anything else:\n{line}"
               "- write into your own CLAUDE.md (the agent file named in your instructions, not one in the repo), with Edit: what you are "
               "for in its title and profile; how the owner wants this work done, every rule they have given, in their exact terms; where "
               "the things for it are; what they decide themselves. Take it from this conversation{others}.\n"
               "Nothing you are not sure of, no secrets, no diary of what was done. Do not begin new work. End with one to three short "
               "plain sentences to the owner, so that they see what you remember and can put it right: their rules. More than three: the main "
               "ones \"and N more\". For example: \"Written down your rules: polite and by name, no discounts, three sentences at most.\"",
               "You made this session a specialist. It is writing down how you want this work done.")
LINE = T("core.msg.teach_line",
         "- say what you are for, in the owner's language, up to 100 characters: the kind of work, not this one matter (the hub picks "
         "you by this line): hub session role {name} agent --about \"<what you do>\";\n")
OTHERS = T("core.msg.teach_others", " and from the earlier matters in the same folder: {shows}")


def record(st):
    got = st.get("teach")
    return got if isinstance(got, dict) else {}


def started(st, data):
    """core.started: the mark of a core that offers; one that does not takes it away."""
    if data.get(MARK):
        st[MARK] = True
    else:
        st.pop(MARK, None)


def folder_of(sess):
    """The folder a session's work is about: the repo of its working copy, else where it works."""
    copy = (sess or {}).get("worktree")
    path = copy.get("repo") if isinstance(copy, dict) and copy.get("repo") else (sess or {}).get("cwd")
    return (path.rstrip("/\\") or path) if isinstance(path, str) else ""


def short(folder):
    return re.split(r"[\\/]", folder)[-1]


def _is(kind, st, name, sess):
    if kind == "direction":
        return bool(sess.get("backlog"))
    return sess.get("role") == "agent" and name not in (st.get("system") or ()) and not sess.get("liaison")


def learning(st, kind):
    """The word is new here: the hub has fewer than KNOWN of the kind."""
    if not st.get(MARK) or kind == "direction" and TOOL not in (st.get("catalog") or {}):
        return False
    return sum(1 for n, s in sessionrows.listed(st) if s["state"] not in GONE and _is(kind, st, n, s)) < KNOWN


def learns(st):
    return any(learning(st, kind) for kind in KINDS)


def speaks(st):
    """The page tells of directions by itself."""
    return learning(st, "direction")


def onboards(st, d):
    """The result of this task tells the hub how to offer a direction (executors.ONBOARD): once, where the page does not
    (and to the one who asked from Telegram: there is no line there)."""
    return not d.get("onboarded") and (not speaks(st) or chain.channel(st, chain.task_root(d)) == "telegram")


def hush(st, sess, pending):
    """What a session waits for to become a mini-hub, for the page: a word a newcomer has no use for. A folder git refuses is
    said to everybody."""
    newcomer = pending and not sess.get("folder_error") and all(learning(st, kind) for kind in KINDS)
    return None if newcomer else pending


# --- what the person did in a folder -------------------------------------------------------------------------------

def _today(st, ts):
    return owner._local(ts, st["owner"].get("tz") or "UTC").date().isoformat()


def _entry(st, folder, ts):
    folders = st.setdefault("teach", {}).setdefault("folders", {})
    if folder not in folders and len(folders) >= FOLDERS:
        idle = [f for f, e in folders.items() if not e.get("no") and not e.get("asked")]
        for f in sorted(idle, key=lambda f: folders[f].get("seen") or 0)[:len(folders) - FOLDERS + 1]:
            del folders[f]
    entry = folders.setdefault(folder, {})
    entry["seen"] = ts
    return entry


def _plain(sess):
    """Neither the hub nor one of the two already."""
    return sess.get("kind") == "work" and sess.get("role") != "agent" and not sess.get("backlog")


def _helper(st, sess):
    """One raised for a matter of the person: from the first screen or the card, or an executor of the hub - not of a
    schedule job."""
    from core import reducer
    if not _plain(sess) or sess.get("critic") or sess.get("liaison"):
        return False
    if sess.get("in_feed") or sess.get("deal"):
        return True
    return minihub.runner(sess) and sess.get("raised_by") == reducer._hub(st) and not sess.get("task_sched")


def _born(st, ev, data):
    sess = st["sessions"].get(ev.get("entity") or "")
    if sess and not sess.get("ever_started") and _helper(st, sess) and folder_of(sess) and learns(st):   # not one brought back
        entry = _entry(st, folder_of(sess), ev["ts"])
        entry["born"] = [*(b for b in entry.get("born") or [] if b[1] != sess["name"]), [ev["ts"], sess["name"]]][-10:]


def _spoke(st, ev, sess):
    """Their words were about the folder of this session: the day."""
    if not sess or sess.get("kind") == "hub" or not folder_of(sess) or not learns(st):
        return
    entry, day = _entry(st, folder_of(sess), ev["ts"]), _today(st, ev["ts"])
    if day not in entry.setdefault("days", []):
        entry["days"] = [*entry["days"], day][-2:]


def _tasked(st, ev, data):
    d = st["delegations"].get(f"d{ev['seq']}") or {}
    if chain.task_root(d) and not d.get("via_schedule"):
        _spoke(st, ev, st["sessions"].get(d.get("session") or ""))


def _wrote(st, ev, data):
    if data.get("owner") is not True:
        return
    sess = st["sessions"].get((st["messages"].get(f"m{ev['seq']}") or {}).get("session") or "")
    _spoke(st, ev, sess)
    _written_on(st, sess)


def _written_on(st, sess):
    """They went on without an answer: the offer goes, in the hub's feed and in the session's own chat."""
    offer = record(st).get("offer")
    if offer and sess and (sess.get("kind") == "hub" or sess["name"] == offer["session"]):
        _unanswered(st, offer)


def _unanswered(st, offer):
    """The offer ends with no answer; the second one they saw and left so is a refusal."""
    if offer["state"] == "making":
        return   # answered: hubd is about to say teach.made
    if offer["state"] == "open" and offer.get("shown"):
        entry = st["teach"]["folders"].get(offer["folder"]) or {}
        asked = (entry.get("asked") or {}).get(offer["kind"])
        if asked:
            asked["n"] += 1
            if asked["n"] >= STRIKES:
                _refuse(entry, offer["kind"])
    st["teach"].pop("offer", None)


def _refuse(entry, kind):
    if kind not in entry.setdefault("no", []):
        entry["no"].append(kind)


# --- the case ------------------------------------------------------------------------------------------------------

def _led(st, folder, kind):
    return any(s["state"] not in GONE and _is(kind, st, n, s) and folder_of(s) == folder for n, s in sessionrows.listed(st))


def _ready(entry, kind, ts):
    asked = (entry.get("asked") or {}).get(kind)
    return kind not in (entry.get("no") or ()) and (not asked or ts - asked["ts"] >= WEEK)


def helpers(entry, ts):
    return [n for at, n in entry.get("born") or [] if ts - at < WEEK]


def kind_of(st, sess, ts):
    """What may be offered under this session's result now, by the state alone; None - nothing."""
    if not sess or sess["state"] in GONE or not _plain(sess):
        return None
    folder = folder_of(sess)
    entry = (record(st).get("folders") or {}).get(folder)
    if entry is None or _led(st, folder, "specialist"):
        return None
    settled = not learning(st, "direction") or "direction" in (entry.get("no") or ()) or _led(st, folder, "direction")
    kind = "specialist" if settled else "direction"   # the direction first
    return kind if _reason(st, sess, entry, kind, ts) and _ready(entry, kind, ts) else None


def _reason(st, sess, entry, kind, ts):
    """What makes the word of use: they came back to the folder; the third helper there within a week."""
    if kind == "direction":
        return bool(sess.get("deal")) or len(entry.get("days") or ()) > 1
    from core import reducer
    # a Codex session: that it writes the rules down has been seen on no Codex model yet (evals/teach is claude's)
    return learning(st, "specialist") and len(helpers(entry, ts)) >= HELPERS and reducer.engine_of(st, sess) != "codex"


def _brought(st, hub):
    """The task of the person whose result the hub's turn was on, or None."""
    from core import reducer
    took = [st["messages"].get(m) or {} for m in reducer._took(st["sessions"][hub])]
    done = [st["delegations"].get(m.get("task") or "") for m in took if m.get("cause") == forms.RESULT]
    done = [d for d in done if d and d["state"] in ("replied", "done") and chain.task_root(d) and not d.get("via_schedule")
            and d["session"] in st["sessions"]]   # not one that broke off (STOPPED comes to the hub the same way)
    return done[-1] if done else None


def _landed(st, ev, data):
    """The row of the hub's feed this result became, and the session it is of: (seq, session), or None."""
    from core import reducer
    seq, hub = ev["seq"], reducer._hub(st)
    for d in st["delegations"].values():
        if d.get("in_feed") and d.get("replied_seq") == seq:
            return seq, d["session"]
    d = _brought(st, hub) if hub and ev.get("entity") == hub else None
    if not d:
        return None
    told = (st["messages"].get(d.get("for") or "") or {}).get("session") == hub and d.get("replied_seq")
    if told:   # its own reply is the row there, the hub only retold it (views._task_reply)
        return d["replied_seq"], d["session"]
    words = str(data.get("text") or "").strip() not in ("", "\u2014")
    return (record(st).get("said") or seq, d["session"]) if words else None


def _said(st, ev, data):
    """The hub's words: its row in the feed is of this event, not of the turn's result (views._items)."""
    from core import reducer
    if ev.get("entity") == reducer._hub(st) and not data.get("parent") and str(data.get("text") or "").strip() and learns(st):
        st.setdefault("teach", {})["said"] = ev["seq"]


def _case(st, ev, data):
    if record(st):
        st["teach"].pop("case", None)
    if data.get("is_error") or not learns(st):
        return
    at = _landed(st, ev, data)
    if at and kind_of(st, st["sessions"].get(at[1]), ev["ts"]):
        st.setdefault("teach", {})["case"] = {"at": at[0], "session": at[1], "seq": ev["seq"], "ts": ev["ts"]}


def quiet(st, now):
    """No question waits for them, nobody works, nothing is on its way, and they are here."""
    if st["owner"].get("state") == "away" or owner.questions(st, now) \
            or any(r.get("state") in ("queued", "ready") for r in (st.get("runs") or {}).values()):
        return False
    return not any(s["state"] in WORKING for _, s in sessionrows.listed(st)) \
        and not any(m["state"] in ("queued", "typing") for m in sessionrows.pending(st))


def due(st, now):
    """The offer that may be made now: {kind, session, folder, at, seq}, or None. hubd looks at the folder before it says so."""
    rec = record(st)
    case = rec.get("case")
    if not st.get(MARK) or not case or not 0 <= now - case["ts"] < LOOK or rec.get("offer") \
            or now - rec.get("last", -DAY) < DAY or not quiet(st, now):
        return None
    sess = st["sessions"].get(case["session"])
    kind = kind_of(st, sess, now)
    return {"kind": kind, "session": sess["name"], "folder": folder_of(sess), "at": case["at"], "seq": case["seq"]} if kind else None


def expired(st, now):
    offer = record(st).get("offer")
    return offer if offer and now - offer["ts"] >= DAY else None


# --- the facts ----------------------------------------------------------------------------------------------------

def _over():
    from core.reducer import Rejected
    return Rejected(forms.Why(OVER, OVER_CODE))


def _offered(st, ev, data):
    now = due(st, ev["ts"])
    if not now or any(now[k] != data.get(k) for k in ("kind", "session", "folder", "at")):
        raise _over()
    entry = _entry(st, now["folder"], ev["ts"])
    asked = entry.setdefault("asked", {}).setdefault(now["kind"], {"n": 0})
    asked["ts"] = st["teach"]["last"] = ev["ts"]
    st["teach"].pop("case")
    st["teach"]["offer"] = {"id": ev["seq"], **{k: now[k] for k in ("kind", "session", "folder", "at")},
                            "n": len(helpers(entry, ev["ts"])), "ts": ev["ts"], "state": "open"}


def _mine(st, data, *states):
    offer = record(st).get("offer")
    if not offer or data.get("id") != offer["id"] or offer["state"] not in states:
        raise _over()
    return offer


def _by_owner(st, data):
    from core.reducer import Rejected
    if guards.from_owner_strict(st, data):
        raise Rejected(guards.OWNER_WORD)


def _shown(st, ev, data):
    _by_owner(st, data)
    _mine(st, data, "open")["shown"] = True


def _dismissed(st, ev, data):
    _by_owner(st, data)
    offer = _mine(st, data, "open")
    offer["state"] = "declined"
    _refuse(st["teach"]["folders"][offer["folder"]], offer["kind"])


def _restored(st, ev, data):
    _by_owner(st, data)
    offer = _mine(st, data, "declined")
    offer["state"] = "open"
    st["teach"]["folders"][offer["folder"]]["no"].remove(offer["kind"])


def _made(st, ev, data):
    """hubd: the direction is led, the name is given - or stays."""
    offer = _mine(st, data, "making")
    offer["state"] = "made"
    offer.pop("name", None)
    _tell(st, ev, offer)


def _written(st, ev, data):
    """hubd looked, once the turn was over, whether anything was written down: no - once more."""
    w = record(st).get("write")
    if not w or data.get("message") != w["message"]:
        raise _over()
    st["teach"].pop("write")
    if data.get("ok") is True and w["kind"] == "specialist":
        st["sessions"][w["session"]]["dirty"] = True   # what it wrote is in its instructions from the next launch on (/clear keeps the old ones)
    elif data.get("ok") is not True and not w.get("again"):
        _tell(st, ev, w, again=True)


def _expired(st, ev, data):
    offer = _mine(st, data, "open", "declined", "made")
    if not expired(st, ev["ts"]):
        raise _over()
    _unanswered(st, offer)


FOLD = {"teach.offered": _offered, "teach.expired": _expired, "teach.shown": _shown, "teach.dismissed": _dismissed,
        "teach.restored": _restored, "teach.made": _made, "teach.written": _written}


def apply(st, ev, kind, data, actions, ctx):
    if kind.startswith("teach.") and kind in FOLD:
        return FOLD[kind](st, ev, data)
    return NEXT


# --- "yes" --------------------------------------------------------------------------------------------------------

def _pressed(st, ev, data):
    """task.backlog or session.role_set (folded already) with `teach`: the answer to this offer, or the event is refused
    whole."""
    kind = "direction" if ev["type"] == "task.backlog" else "specialist"
    if data.get("teach") is None:
        if kind == "specialist":   # its line is said, by itself or by the owner over it: nobody writes over that
            (st["sessions"].get(ev.get("entity") or "") or {}).pop("names_work", None)
        return
    _by_owner(st, data)
    offer = _mine(st, {"id": data["teach"]}, "open")
    name = data.get("session") if kind == "direction" else ev.get("entity")
    if offer["kind"] != kind or offer["session"] != name:
        raise _over()
    if kind == "direction":
        offer.update(state="making", slug=data["slug"], **({"name": data["name"]} if isinstance(data.get("name"), str) else {}))
        return
    offer["state"] = "made"
    st["sessions"][name]["names_work"] = True
    _tell(st, ev, offer)


def _tell(st, ev, offer, again=False):
    """What the line promised, asked of the session; `write` waits for what it leaves on the disk."""
    from core import reducer
    name, kind, sess = offer["session"], offer["kind"], st["sessions"][offer["session"]]
    earlier = [n for _, n in (st["teach"]["folders"].get(offer["folder"]) or {}).get("born") or [] if n != name and n in st["sessions"]]
    others = OTHERS.format(shows=", ".join(f"hub show {n}" for n in earlier)) if earlier else ""
    if kind == "direction":
        text = DIRECTION.format(slug=offer["slug"], folder=offer["folder"], others=others)
        _give(st, sess, ev["ts"])
    else:
        text = SPECIALIST.format(line=LINE.format(name=name) if sess.get("names_work") else "", others=others)
        sess["dirty"] = True   # its own CLAUDE.md is in the instructions from the next launch on: before this message
    msg = reducer.new_message(st, f"m{ev['seq']}", name, text, ev["ts"], origin=forms.ORIGIN_CORE)
    st["teach"]["write"] = {**{k: offer[k] for k in ("kind", "session", "folder", "slug") if k in offer}, "message": msg["id"],
                            **({"again": True} if again else {})}


HELD = ("limit_cut", "net_cut", "cut_turn", "trouble")   # a turn that goes on later (core/resume.HELD)


def to_check(st):
    """The write-down whose turn is over: hubd looks whether anything is there."""
    w = record(st).get("write")
    if not w:
        return None
    sess = st["sessions"].get(w["session"]) or {}
    if sess.get("state") in WORKING or any(sess.get(k) for k in HELD) \
            or any(m["session"] == w["session"] and m["state"] in ("queued", "typing") for m in sessionrows.pending(st)):
        return None
    return w


def _wrote_file(st, ev, data):
    """A step of a new specialist that writes into its own CLAUDE.md (a template until then: its being there says nothing).
    Reading it is none, a redirect somewhere else neither."""
    w = record(st).get("write")
    if not w or w["kind"] != "specialist" or ev.get("entity") != w["session"]:
        return
    from core import reducer
    file = rf"agents/{re.escape(str(reducer.profile_of(st['sessions'].get(w['session']))))}/CLAUDE\.md"
    text = re.sub(r"[\\/]+", "/", str(data.get("input") or {}))
    shell = rf"(?:>>?|\btee(?: -a)?|\bsed -i[^|;&]*)\s*[\"']?[^\s\"'|;&<>]*{file}|apply_patch.*{file}"
    if re.search(file if data.get("name") in EDITS else shell, text, re.S) and data.get("name") not in ("Read", "Grep", "Glob"):
        w["step"] = data.get("id")


EDITS = ("Edit", "Write", "MultiEdit", "NotebookEdit", "apply_patch")


def _step_over(st, ev, data):
    w = record(st).get("write")
    if w and w.get("step") and data.get("id") == w["step"] and ev.get("entity") == w["session"]:
        w.pop("step")
        if not data.get("error"):
            w["done"] = True


def _stopped(st, ev, data):
    """A person stopped the turn: what they have just stopped is not asked again."""
    if (record(st).get("write") or {}).get("session") == ev.get("entity"):
        st["teach"].pop("write")


def who_names(st, sess, data):
    """Who may set a role or its line: the owner or the hub (guards.from_owner_or_hub), and a session just made a
    specialist here - its own line, once: the person was asked for no description, it knows the work. -> why not, or None."""
    own = sess.get("names_work") and data.get("channel") == "session" and data.get("sender") == sess["name"]
    if own and data.get("role") == "agent" == sess.get("role") and data.get("about") and not data.get("icon"):
        return None
    return guards.from_owner_or_hub(st, data)


def _give(st, sess, ts):
    from core import tools
    if TOOL in (st.get("catalog") or {}) and TOOL not in (sess.get("tools") or []):
        tools._grant(sess, None, TOOL, ts, st, wake=False)


# --- the followers ------------------------------------------------------------------------------------------------

def _requested(st, ev, data):
    _born(st, ev, data)
    sess = st["sessions"].get(ev.get("entity") or "")
    if sess and data.get("in_feed") is True:   # from their page: its task is folded with it (infeed.task)
        _spoke(st, ev, sess)
        if data.get("words") is True:   # a task from the first screen: they went on
            _written_on(st, st["sessions"].get(sess.get("in_feed") or ""))


AFTER = {"session.requested": _requested, "delegation.created": _tasked, "message.received": _wrote, "turn.result": _case, "session.said": _said, "turn.tool": _wrote_file, "turn.tool_result": _step_over, "session.interrupt_requested": _stopped,
         "task.backlog": _pressed, "session.role_set": _pressed}


def follow(st, ev, out=None):
    """After an event is folded (reducer._apply, which returns what this returns - its own result)."""
    if not st.get(MARK):
        return out
    if ev["type"] in AFTER:
        AFTER[ev["type"]](st, ev, ev.get("data") or {})
    for key in ("offer", "write"):
        x = record(st).get(key)
        if x and _settled(st, x, x.get("state") in ("open", "declined")):
            st["teach"].pop(key)
    return out


def _settled(st, x, waits):
    """Its session went; one that waits for an answer (waits): it became one of the two another way, or the folder got its
    direction; one that is made: it is a direction or a specialist no more."""
    sess = st["sessions"].get(x["session"])
    if not sess or sess["state"] in GONE:
        return True
    if waits:
        return not _plain(sess) or x["kind"] == "direction" and _led(st, x["folder"], "direction")
    return not _is(x["kind"], st, x["session"], sess)


def renamed(st, old, new):
    rec = record(st)
    for x in (rec.get("case"), rec.get("offer"), rec.get("write")):
        if x and x["session"] == old:
            x["session"] = new
    for entry in (rec.get("folders") or {}).values():
        entry["born"] = [[at, new if n == old else n] for at, n in entry.get("born") or []]


def view(st):
    """The snapshot's `teach`: the line and its row (`at`), {} when there is none. n - which matter of the week it is."""
    offer = record(st).get("offer")
    if not st.get(MARK) or not offer:
        return {}
    return {"teach": {**{k: offer[k] for k in ("id", "kind", "session", "at", "n", "ts")},
                      "state": "open" if offer["state"] == "making" else offer["state"], "name": short(offer["folder"]),
                      "shown": bool(offer.get("shown"))}}

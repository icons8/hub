"""A secret of the Secrets over the hub bus: from this hub's vault into another hub's vault, the value seen by no model,
in no fact, log, state, transcript or page — only inside the sealed box of a letter of version 4 (core/bus.py).

The sender's side:
- `bus.secret_requested` — a session (`hub send liaison --to <hub> --secret <name>`) or the owner's press on the
  Secrets tab ("Give to a hub…"). The request carries the secret's name, the name it should have there, its version
  (`rev`) and what it holds (the parts: password, login, fields by key and kind, sites, «into commands») — what the
  card shows; the core reads no vault in the fold. A session's request puts a card to the owner (owner's alone: no
  deputy, no hub in away); the owner's press is his word.
- «Give» on the card counts only from its own path on the page (POST /api/secrets/send, behind the Secrets' PIN when
  one is set: the fact `secret.send_answered`); the general answer of a card, Telegram and words take only «Do not
  give», and an answer by voice too (core/spoken.py RIGHTS: each secret given is the owner's press). The owner closing it or a decline — the session hears it.
- At sealing (the daemon, `letter`): the contact must have the same fingerprint the card named, the secret the same
  version and the same parts — else `contact_changed` / `secret_changed`; the values are read in one read of the vault.

The receiver's side (`before_fact`, the daemon, before the letter's fact): the secret goes into the vault as a new record
(modules/secrets/vault.take: the name it came with when free, else -2, -3…; nothing of this hub changed; its mark
`from` with the letter's id, so a letter repeated after a failure finds its record), then the fact without values and
the receipt on its outcome. Refused (Secrets off, the key lost, a value the vault does not take) — a refused receipt,
nothing kept, the letter goes to no session.
"""
import re

from core import busgate, busstate, coretext, i18n, spoken
from core.coretext import T

KIND = "secret_send"      # the card's hubbus.kind (busstate.CORE_CARDS)
GIVE, NO = "give", "no"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,39}")   # modules/secrets/vault.NAME (fullmatch)
FIELD = re.compile(r"[a-z][a-z0-9-]{0,23}")                # (fullmatch)
KINDS = ("text", "secret", "totp")
REV = re.compile(r"^[0-9a-f]{8}$")
ORIGIN = re.compile(r"^https?://[A-Za-z0-9._\[\]:-]{1,253}$")
V = 4                     # core/bus.V4: the contact's core and the relay read a letter with a secret from it on
# the vault's own trouble (modules/web/secretsweb.BROKEN): the receipt says secrets_off; any other refusal — bad_secret
VAULT_DOWN = ("cli.secrets.lost", "cli.secrets.key_store", "cli.secrets.no_lib", "cli.secrets.vault_broken",
              "cli.secrets.key_inside")

NOT_FROM = T("core.bussecret.not_from", "a secret goes to another hub only from a session of this hub or by the owner's "
                                        "press on the Secrets tab")
NO_LIAISON = T("core.bussecret.no_liaison", "the liaison gives no secrets: a session asks, the owner decides")
BAD = T("core.bussecret.bad", "--secret: {what}")
NOT_KNOWN = T("core.bussecret.not_known", "not_known: {name} is no accepted contact of the bus")
QUARANTINE = T("core.bussecret.quarantine", "quarantine: {name} sent broken envelopes — no secret goes to it now")
OLD_HUB = T("core.bussecret.old_hub", "old_hub: the core of {name} is older — secrets go over the bus from version {v}; "
                                      "ask its owner to update")
RELAY_OLD = T("core.bussecret.relay_old", "relay_no_secrets: the relay of this hub carries no secrets yet (an earlier "
                                          "relay)")
GIVEN = T("core.bussecret.given", "The owner gave {item} to {name} ({out}): it goes as a letter with your words; a "
                                  "refusal of that hub comes here.")
TOO_BIG = T("core.bussecret.too_big", "the words are over 60 KB")
OWNER_ONLY = T("core.bussecret.owner_only", "only the owner gives a secret to another hub")
NO_CARD = T("core.bussecret.no_card", "no open card {id} for a secret to a hub")
PAGE_ONLY = T("core.bussecret.page_only", "«Give» is pressed on the hub's page (with the Secrets' PIN when one is set): "
                                          "this card gives nothing from here")

CARD_HEADER = T("core.bussecret.card_header", "A secret to a hub")
CARD_ASK = T("core.bussecret.card_ask", "{who} gives the hub {name} the secret {item}:")
CARD_SESSION = T("core.bussecret.card_session", "The session {session}")
CARD_PARTS = T("core.bussecret.card_parts", "{parts}; into commands — {commands}; sites — {sites}")
CARD_AS = T("core.bussecret.card_as", "there it will be named after this hub: «…-{name}» (with a number, if that name "
                                      "is taken)")
CARD_TOTP = T("core.bussecret.card_totp", "⚠ with it, a one-time code (TOTP): {name} will pass the second step of the "
                                          "sign-in by itself, until the code's key is changed at the service")
CARD_WHAT = T("core.bussecret.card_what", "The owner of {name} can copy it, its agents can use it. It cannot be taken "
                                          "back: if needed, change it at the service.")
CARD_ASKED_BY = T("core.bussecret.card_asked_by", "The session was asked for it in a turn on the words of the hub {name}.")
CARD_TEXT = T("core.bussecret.card_text", "The letter's words:")
CARD_GIVE = T("core.bussecret.card_give", "Give")
CARD_GIVE_WHY = T("core.bussecret.card_give_why", "only on the hub's page or in its app")
CARD_NO = T("core.bussecret.card_no", "Do not give")
CARD_NO_WHY = T("core.bussecret.card_no_why", "the session hears it")
PART_PASSWORD = T("core.bussecret.part_password", "password")
PART_LOGIN = T("core.bussecret.part_login", "login")
PART_FIELD = T("core.bussecret.part_field", "field «{label}»")
PART_TOTP = T("core.bussecret.part_totp", "one-time code «{label}»")
YES = T("core.bussecret.yes", "yes")
NO_WORD = T("core.bussecret.no", "no")
NONE = T("core.bussecret.none", "none")

FRAME = T("core.bussecret.frame", "With these words the hub {contact} put a secret into this hub's Secrets: {name} "
                                  "(that hub calls it «{asked}»; {parts}; into commands — {commands}; sites — "
                                  "{sites}). You never see its value: "
                                  "`hub secret fill {name}` into the focused field on its site, `hub secret exec --env "
                                  "VAR={name} -- <command>` when it may go into commands.")
FRAME_LIAISON = T("core.bussecret.frame_liaison", "A secret came with these words, the core put it into the Secrets as "
                                                  "{name}: it goes with the message when you pass it on.")


# --- the request (the fold) ------------------------------------------------------------------------------------------

def parts_of(data):
    """The parts of a secret as a request names them (the CLI and the page read them from the vault's names, no
    values): {password, login, fields: [[key, kind, label]], sites, commands}, checked for form; None — malformed."""
    p = data.get("parts")
    if not isinstance(p, dict) or type(p.get("password")) is not bool or type(p.get("login")) is not bool \
            or type(p.get("commands")) is not bool:
        return None
    fields, sites = p.get("fields"), p.get("sites")
    if not (_fields_ok(fields) and isinstance(sites, list) and len(sites) <= 20
            and all(isinstance(s, str) and ORIGIN.fullmatch(s) for s in sites) and (p["password"] or fields)):
        return None
    return {"password": p["password"], "login": p["login"] and p["password"], "fields": [list(f) for f in fields],
            "sites": list(sites), "commands": p["commands"]}


def _fields_ok(fields):
    return isinstance(fields, list) and len(fields) <= 12 and all(
        isinstance(f, list) and len(f) == 3 and isinstance(f[0], str) and FIELD.fullmatch(f[0]) and f[1] in KINDS
        and isinstance(f[2], str) and 0 < len(f[2]) <= 40 for f in fields)


def _asker(st, data):
    """Who asks: a session of this hub (not the liaison) or the owner's press on the page. -> (source, press) or a
    refusal."""
    from core import liaison, tools
    sender = data.get("sender")
    if data.get("press") is True:
        return ("owner", True) if tools.from_owner(data) and data.get("channel") == "web" else NOT_FROM
    if data.get("channel") != "session" or not sender or sender not in (st.get("sessions") or {}):
        return NOT_FROM
    return NO_LIAISON if sender == liaison.NAME else (sender, False)


def _contact_refusal(st, name):
    b = st.get("bus") or {}
    c = (b.get("contacts") or {}).get(name or "")
    if not b.get("enabled"):
        return busstate.BUS_OFF
    if c is None or c.get("status") != "known":
        return NOT_KNOWN.format(name=name)
    if not c.get("verified"):
        return busstate.NOT_VERIFIED.format(name=name)
    if c.get("quarantine"):
        return QUARANTINE.format(name=name)
    if ((b.get("relay") or {}).get("bus_v") or 1) < V:
        return RELAY_OLD
    if busstate.effective_v(b, c) < V:
        return OLD_HUB.format(name=name, v=V)
    return None


def _request_refusal(data, parts):
    text = data.get("text")
    if not (isinstance(data.get("item"), str) and NAME.fullmatch(data["item"])):
        return BAD.format(what="the name of a secret of this hub")
    if not (isinstance(data.get("as"), str) and NAME.fullmatch(data["as"])):
        return BAD.format(what="the name it gets there")
    if not (isinstance(data.get("rev"), str) and REV.fullmatch(data["rev"])) or parts is None:
        return BAD.format(what="the secret's version and parts (the command reads them from the vault)")
    if not isinstance(text, str) or not text.strip():
        return busstate.EMPTY_TEXT
    if len(text.encode("utf-8")) > busstate.SEND_MAX:
        return TOO_BIG
    return None


def requested(st, ev, data, actions):
    """bus.secret_requested: the letter is put down held, with the card to the owner (a session's) or approved (the
    owner's press) and sealed by the daemon; a refusal goes back at once."""
    spoken.press_only(data, "secret")
    who = _asker(st, data)
    if isinstance(who, str):
        return who
    source, press = who
    name, parts = data.get("contact"), parts_of(data)
    why = _contact_refusal(st, name) or _request_refusal(data, parts) or busgate.unseen(st, name, data)
    if why:
        return why
    bus = busstate._bus(st)
    ts, contact = ev["ts"], bus["contacts"][name]
    thread = None if press else data.get("thread")
    if thread is not None:
        why = busstate.thread_refusal(bus, thread, name, source, ts)
        if why:
            return why
    auto = not press and thread is None
    if auto:   # the core chose it: checked again at sealing (busd._seal), the card may wait for hours
        thread = busstate.reply_thread(st, source, name, ts)
    oid = f"o{ev['seq']}"
    o = bus["out"][oid] = {"kind": "message", "status": "held", "contact": name, "fp": contact["fp"], "source": source,
                           "basis": None, "via": "local", "text": data["text"], "agent_to": None, "thread": thread,
                           "ts": ts, "of": ev["seq"], "direct": True,
                           "secret": {"item": data["item"], "as": data["as"], "rev": data["rev"], "parts": parts},
                           **({"press": True} if press else {}),
                           **({"thread_auto": True, "thread_chose": True} if auto and thread else {})}
    if press:   # his press is his word: no card
        o.update(status="requested", approved="owner")
        actions.append({"do": "bus_seal", "session": None, "out": oid})
        return busstate._last(bus, {"of": ev["seq"]}, "ok")
    o["card"] = busstate._card(st, ev, busstate.CARD_TAG + oid, form(i18n.state_lang(st), st, o, source), KIND)
    if o["card"] is None:
        del bus["out"][oid]
        return busstate.BUS_OFF
    busstate._last(bus, {"of": ev["seq"]}, "held")
    return None


def form(lang, st, o, source):
    """The card: who gives what to whom, what it holds (names, never values), what the other side can do with it, a
    hint of a request from that very hub, the letter's words."""
    t = lambda key, **p: i18n.tr(lang, key, **p)  # noqa: E731
    from core import deputyroute
    name, s = o["contact"], o["secret"]
    person = (((st.get("bus") or {}).get("contacts") or {}).get(name) or {}).get("person") or {}
    p = s["parts"]
    sess = (st.get("sessions") or {}).get(source) or {}
    asked_by = name in deputyroute.bus_from(st, sess)
    lines = [t(CARD_ASK.key, who=t(CARD_SESSION.key, session=source),
               name=f"{name} ({person['name']})" if person.get("name") else name, item=s["item"]),
             "  " + t(CARD_PARTS.key, parts=", ".join(_shown(t, p)), commands=t((YES if p["commands"] else NO_WORD).key),
                      sites=", ".join(p["sites"]) or t(NONE.key)),
             "  " + t(CARD_AS.key, name=s["as"]),
             *(["  " + t(CARD_TOTP.key, name=name)] if any(f[1] == "totp" for f in p["fields"]) else []),
             t(CARD_WHAT.key, name=name),
             *([t(CARD_ASKED_BY.key, name=name)] if asked_by else []),
             "", t(CARD_TEXT.key), busgate.letter(o["text"])]
    labels = {GIVE: t(CARD_GIVE.key), NO: t(CARD_NO.key)}
    shown = {"questions": [{"question": "\n".join(lines), "header": t(CARD_HEADER.key), "multiSelect": False,
                            "bussecret": {"give": labels[GIVE]},   # the page: «Give» by its own path
                            "options": [{"label": labels[GIVE], "description": t(CARD_GIVE_WHY.key)},
                                        {"label": labels[NO], "description": t(CARD_NO_WHY.key)}]}]}
    return {"input": busgate.plain(shown) if busgate.holds(st, name) else shown, "labels": labels}


def _shown(t, p):
    """What a secret holds, by name: the password, the login, each field of its own by its label."""
    return ([t(PART_PASSWORD.key)] if p["password"] else []) + ([t(PART_LOGIN.key)] if p["login"] else []) + \
        [t((PART_TOTP if kind == "totp" else PART_FIELD).key, label=label) for _, kind, label in p["fields"]]


def _out_of(st, ask):
    bus = (st.get("bus") or {})
    oid = str(ask.get("request_id") or "")[len(busstate.CARD_TAG):]
    o = (bus.get("out") or {}).get(oid)
    return (oid, o) if o and o.get("status") == "held" and o.get("secret") else (oid, None)


def _his_press(data, pick):
    """Each secret given is a press of the owner's; not to give one goes by voice too."""
    if pick != NO:
        spoken.press_only(data, "secret")


def answered(st, ev, ask, pick, actions):
    """The general answer of the card (busstate.card_answered has taken it off): «Do not give», the close button, a
    withdrawal — the session hears it; «Give» from here is refused, the card stays (its own path: send_answered)."""
    from core.reducer import Rejected
    oid, o = _out_of(st, ask)
    if ev["type"] == "permission.answered" and pick != NO and (ev.get("data") or {}).get("behavior") != "deny":
        _his_press(ev["data"], pick)
        raise Rejected(PAGE_ONLY)
    if o is not None:
        o.pop("card", None)
        busstate._refused(st, ev, oid, "declined")


def send_answered(st, ev, data, actions):
    """secret.send_answered — the card's own path on the page (modules/web/secretsweb.py: the owner, the PIN checked
    there, never in the fact): «Give» approves the letter, the daemon seals it; «Do not give» refuses it."""
    from core import tools
    from core.reducer import Rejected
    if not (tools.from_owner(data) and data.get("channel") == "web"):
        raise Rejected(OWNER_ONLY)
    qid, pick = data.get("card"), data.get("pick")
    _his_press(data, pick)
    holder, ask = next(((s, a) for s in (st.get("sessions") or {}).values() for a in s.get("asks") or []
                        if a.get("id") == qid and (a.get("hubbus") or {}).get("kind") == KIND), (None, None))
    if ask is None:
        raise Rejected(NO_CARD.format(id=qid))
    oid, o = _out_of(st, ask)
    busgate.given(st, o, data)   # refused — the card stays: he may press again on a page that shows the letter as it is written
    busstate._drop_card(st, {"session": holder["name"], "request_id": ask["request_id"]})
    if o is None:
        return None
    o.pop("card", None)
    if pick != GIVE or not (st.get("bus") or {}).get("enabled"):
        busstate._refused(st, ev, oid, "declined")
        return None
    o.update(status="requested", approved="owner")
    busstate._say(st, ev, o["source"], GIVEN.format(item=o["secret"]["item"], name=o["contact"], out=oid), "g")
    actions.append({"do": "bus_seal", "session": None, "out": oid})
    return None


# --- sealing (the daemon) --------------------------------------------------------------------------------------------

def _parts_now(whole):
    return {"password": whole["password"] is not None, "login": whole["login"] is not None,
            "fields": [[f["key"], f["kind"], f["label"]] for f in whole["fields"]], "sites": list(whole["sites"]),
            "commands": whole["commands"] is True}


def secret_of(state_dir, o, contact):
    """(the secret for the letter's inner layer, None) or (None, the code of the refusal): the contact the card named
    (its fingerprint), the version and the parts it showed, the values of one read of the vault."""
    from modules.secrets import vault
    s = o["secret"]
    if contact.get("fp") != o.get("fp"):
        return None, "contact_changed"
    try:
        whole = vault.whole(state_dir, s["item"])
    except vault.Error:
        return None, "secrets_off"
    if whole is None or whole["rev"] != s["rev"] or _parts_now(whole) != s["parts"]:
        return None, "secret_changed"
    return {"name": s["as"], "sites": whole["sites"], "commands": whole["commands"], "login": whole["login"],
            "password": whole["password"],
            "fields": [{"key": f["key"], "label": f["label"], "kind": f["kind"],
                        **({"seed": f["seed"]} if f["kind"] == "totp" else {"value": f["value"]})}
                       for f in whole["fields"]]}, None


def letter(hub, b, o, contact, inner):
    """What a letter carries besides its words, at sealing: its files (v3, spec bus-files) or its secret (v4). ->
    (inner, None, version, extra of the fact core.bus_out, the files' ids) or (None, the refusal's code, …)."""
    from core import bus
    if o.get("secret"):
        code = None if busstate.effective_v(b, contact) >= V and ((b.get("relay") or {}).get("bus_v") or 1) >= V \
            else "old_hub"
        code = code or _words_refusal(o)
        got, code = secret_of(hub.state_dir, o, contact) if code is None else (None, code)
        inner = {**inner, "secret": got} if got else inner
        # the receiver's own check before it goes: a letter it would count as a broken box (its quarantine of this hub
        # after three a day) does not go; nor one over the box's size
        code = code or (None if bus._secret_ok(got) else "bad_secret")
        sized = {**inner, "thread": inner.get("thread") or "0" * 32}   # seal() fills a new thread's id in
        code = code or (None if len(bus.encode_inner(sized)) <= bus.INNER_MAX else "too_big")
        if code:
            return None, code, None, {}, []
        return inner, None, bus.V4, {"secret": o["secret"]["item"]}, []
    return _with_files(hub, b, o, contact, inner)


def _words_refusal(o):
    """A session's words with a secret go out as any send of its does (busd.send): key-like words do not go (code
    `secret`); the owner's press carries his own words."""
    from core import redact
    text = o.get("text") or ""
    return "secret" if not o.get("press") and redact.mask(text) != text else None


def _with_files(hub, b, o, contact, inner):
    """letter() for a letter with files (spec bus-files §4.4), or without anything besides its words."""
    import os
    from core import bus, busfiles, busfilesfold
    files = o.get("files") or []
    if not files:
        return inner, None, None, {}, []
    code = busfilesfold.send_code(b, contact, busstate.effective_v(b, contact))
    given = [busfiles.read_secret(busfiles.out_key_path(hub.state_dir, f["id"])) for f in files]
    if code is None and not all(k and os.path.isfile(busfiles.serve_path(hub.state_dir, f["id"]))
                                for f, k in zip(files, given)):
        code = "files_gone"
    if code:
        return None, code, None, {}, []
    return {**inner, "files": [{"id": f["id"], "name": f["name"], "size": f["size"], "padded": f["padded"],
                                "parts": f["parts"], "type": f["type"], "sha256": f["sha256"], "key": bus._b64(k)}
                               for f, k in zip(files, given)]}, None, bus.V3, {"files": [f["id"] for f in files]}, files


# --- receiving (the daemon) ------------------------------------------------------------------------------------------

def before_fact(hub, v, now):
    """A verdict of bus.receive before its fact is written: a letter's files' keys to files of the core; its secret
    into the vault (modules/secrets/vault.take), then the fact with the outcome and no values, and the receipt on it.
    Refused — core.bus_rejected `secret_refused` and a refused receipt: nothing kept, no session gets the letter."""
    from core import busfiles
    for fid, key in (v.get("file_keys") or {}).items():   # a letter's files: their keys before its fact, never in it
        busfiles.write_secret(busfiles.in_key_path(hub.state_dir, v["fact"][1]["hub"], fid), key)
    if "secret" not in v:
        return v
    kind, data = v["fact"]
    contact = (hub.state["bus"]["contacts"].get(data.get("contact") or "") or {})
    name, code = _take(hub, v["secret"], data)
    from core import bus, busd
    keys = busd._keys(hub)
    if code:
        fact = ("core.bus_rejected", {**{k: data[k] for k in ("hub", "contact", "id", "exp", "cls", "size") if k in data},
                                      "code": "secret_refused", "why": code})
        reply = bus.receipt(keys, contact, data["id"], "refused", now, code=code, cls=data.get("cls"))[1]
        return {"code": "secret_refused", "fact": fact, "reply": reply}
    data = {**data, "secret": {**data["secret"], "as": name[0], "outcome": "added" if name[1] else "again"}}
    reply = bus.receipt(keys, contact, data["id"], "ok", now, cls=data.get("cls"))[1]
    return {"code": v["code"], "fact": (kind, data), "reply": reply}


def _take(hub, secret, data):
    """((name here, new), None) or (None, the receipt's code)."""
    from modules.secrets import engine, vault
    if not engine.enabled(hub.config if isinstance(hub.config, dict) else {}):
        return None, "secrets_off"
    origin = {"hub": data.get("contact"), "fp": data.get("hub"), "session": data.get("agent_from") or "",
              "op": f"{data.get('hub')}:{data.get('id')}"}
    try:
        return vault.take(hub.state_dir, secret, origin), None
    except vault.Error as e:
        return None, "secrets_busy" if e.key == "cli.secrets.busy" else "secrets_off" if e.key in VAULT_DOWN \
            else "bad_secret"


# --- the frame of the letter ----------------------------------------------------------------------------------------

def block(bus, item, liaison=False):
    """The lines under another hub's words: its files (core/liaison.files_block) and the secret it put into the
    Secrets — its name here, what it holds and how to use it; the liaison only hears that it goes with the message."""
    from core import busfilesfold
    from core import liaison as lia
    parts = []
    if item.get("files"):
        parts.append(lia.files_block(busfilesfold.rows(bus, item), liaison=liaison))
    s = item.get("secret") if isinstance(item.get("secret"), dict) else None
    if s and s.get("as"):
        parts.append(FRAME_LIAISON.format(name=s["as"]) if liaison else _frame(item.get("contact"), s))
    return coretext.join(*[p for x in parts for p in ("\n\n", x)][1:]) if parts else ""


def _frame(contact, s):
    """The session's line about the secret a letter put into the Secrets: its name here, what it holds, how to use it."""
    held = ([PART_PASSWORD] if s.get("password") else []) + ([PART_LOGIN] if s.get("login") else []) + \
        [f.get("key") for f in s.get("fields") or [] if isinstance(f, dict)]
    shown = coretext.join(*[p for i, x in enumerate(held) for p in ((", ", x) if i else (x,))]) if held else "—"
    return FRAME.format(contact=contact, name=s["as"], asked=s.get("name") or s["as"], parts=shown,
                        commands=YES if s.get("commands") else NO_WORD, sites=", ".join(s.get("sites") or []) or NONE)

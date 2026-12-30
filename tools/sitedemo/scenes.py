"""The story of the site demo (spec d3646897 §3.6): Nora runs a shop and launches a new checkout; Theo's studio writes the
copy for it. Each has a hub and agents of their own. Every name, path and address here is invented.

The visitor opens Nora's hub on api, which found the slow cart query and asks before it migrates production (the
landing's frame). Her hub gave the launch to three executors and reported with a table and a diagram; the copy came
from Theo's hub over the bus (Theo approved it on his phone), and her hub asks her whether to ship it. Everything after
that is the visitor's: the answers to those cards (a shorter headline goes back to Theo's phone), a task by voice, a
restart of the hub.

A scene is what the visitor does on the page (`do`, steps of tests/e2e/cdp.mjs) and what the agents do after it
(`after`, events the stand records into its core). A scene with branches is recorded once per branch, each from the
same start; the player plays the branch of the answer the visitor picked."""

NORA, THEO = "nora", "theo"
TITLES = {NORA: "Nora's hub", THEO: "Theo's studio"}

AGENTS = {
    NORA: [("api", "Backend of the shop: REST API, migrations, deploys", "/work/shop-api"),
           ("web", "Storefront: React app, checkout, design system", "/work/shop-web"),
           ("infra", "Terraform, CI pipelines, on-call", "/work/infra"),
           ("docs", "Docs site and changelog", "/work/docs")],
    THEO: [("copy", "Copywriting for clients: product pages, checkout, emails", "/work/copy"),
           ("legal", "Terms, privacy and consent texts for clients", "/work/legal")],
}

# the three executors Nora's hub raised for the launch: (name, its task, its folder, its report)
EXECUTORS = [
    ("checkout-ui", "Build the new checkout behind a flag, mobile first", "/work/shop-web",
     "Checkout is ready behind the `new_checkout` flag: 3 steps instead of 5, Apple Pay on mobile."),
    ("cart-speed", "Make the cart fast enough for launch", "/work/shop-api",
     "`/cart/shipping` p95 **640 → 38 ms** on staging with a new index (`0042_cart_shipping_idx`)."),
    ("launch-plan", "Write the launch plan and the changelog", "/work/docs",
     "Plan in `plans/checkout-launch.md`, changelog drafted: 10% → 50% → 100% over three days."),
]
# the icons Nora gave her specialists (each one a head of Clean: faces.js FACES), and so their gradients (web/faces.css)
ICONS = {"api": "🤖", "web": "🌙", "infra": "🐜", "docs": "🌊", "catalog": "📋", "marketing": "🎨"}
# Nora's directions (long sessions with a board, "Directions" in the list): (name, its topic, its folder, its last word)
DIRECTIONS = [
    ("checkout", "One-page checkout", "/work/shop-web", "One-page checkout: 6 of 9 steps done"),
    ("catalog", "Catalog: filters and search", "/work/shop-web", "Size filters are ready for review"),
    ("marketing", "Marketing pages and campaigns", "/work/docs", "Holiday sale banner is live"),
]
# the file each of them edited (the invented files of tools/sitedemo/files/nora)
EDITS = {"checkout-ui": "src/checkout/Summary.tsx", "cart-speed": "migrations/0042_cart_shipping_idx.sql",
         "launch-plan": "plans/checkout-launch.md"}

# api's card, the first thing the visitor sees (the landing's frame): it found the slow query, the index is ready,
# production waits for Nora's yes; each answer plays its own branch
API_ASK = "Check the cart API. Is it what slows checkout down?"
API_FOUND = ("`GET /cart` p95 is 212 ms, not the bottleneck. One slow query on `/cart/shipping` (640 ms): an index "
             "fixes it.")
API_QUESTION = "Run the index migration on production now?"
API_ANSWERS = ("Yes, now", "Tonight at 03:00", "No, staging first")
MIGRATION = "/work/shop-api/migrations/0042_cart_shipping_idx.sql"
# the limits line at the bottom of the list (the landing's frame: "5 h 42%  week 28%"); no reset time — the recording
# plays at any hour, and a window past its reset reads 0%
LIMITS = {"status": "allowed", "windows": {"five_hour": {"used": 0.42}, "seven_day": {"used": 0.28}}}
# the hub's own agents a real hub always has (Hub Developer, Agent Developer, the liaison): the demo keeps them out of
# the session list, as the landing's frame shows the list (the liaison still carries the bus)
HIDDEN = ("hub-dev", "agent-dev", "liaison")

# the hub's card: the copy came from Theo's hub, ship it?
QUESTION = "Put Theo's copy on the new checkout?"
ANSWERS = ("Ship it", "Ask Theo for a shorter headline")
# Theo's card on his phone after Nora asked for a shorter headline
THEO_QUESTION = "Nora's hub asks for a shorter headline. Send this one?"
THEO_ANSWERS = ("Send it", "Keep the first one")


def config(hub):
    """hub.json of a stand: its title only; everything else as a fresh install has it."""
    return {"title": TITLES[hub]}


def _session(name, about, cwd, role="agent"):
    return [("session.requested", name, {"session_id": f"s-{name}", "cwd": cwd, "role": role, "about": about,
                                          "channel": "core", "owner": True}),
            ("session.started", name, {"session_id": f"s-{name}"}),
            ("session.info", name, {"model": "claude-opus-5-5", "effort": "high", "mode": "bypassPermissions"}),
            ("session.folder", name, {"channel": "core", "git": "ok", "dirty": 0})]


def _executor(name, task, cwd):
    """An executor the hub raised for a task (`hub task run`): under the hub in the list."""
    return [("session.requested", name, {"session_id": f"s-{name}", "cwd": cwd, "executor": True, "raised_by": "hub",
                                          "about": task, "channel": "core"}),
            ("session.started", name, {"session_id": f"s-{name}"}),
            ("session.info", name, {"model": "claude-opus-5-5", "effort": "high", "mode": "bypassPermissions"})]


def _hub_session():
    return [("session.requested", "hub", {"session_id": "s-hub", "cwd": "/work/hub", "kind": "hub", "channel": "core"}),
            ("session.started", "hub", {"session_id": "s-hub"}),
            ("session.info", "hub", {"model": "claude-opus-5-5", "effort": "high", "mode": "bypassPermissions"})]


def _owner_says(to, text, channel="web"):
    return ("message.received", None, {"to": to, "channel": channel, "owner": True, "text": text})


def _hub_says(to, text):
    return ("message.received", None, {"to": to, "channel": "session", "owner": False, "sender": "hub", "text": text})


def _gist(name, text):
    """What a session says it is doing now (`hub gist`): said by the session itself."""
    return ("session.gist", name, {"text": text, "channel": "session", "sender": name})


def _turn(name, head, steps):
    """A turn of a session: its start on the next message the session has not taken (the stand names it, as a real
    session's hook does), tools, words and its result."""
    out = [("turn.started", name, {"prompt_head": head, "marker": "@next"})]
    for i, (kind, value) in enumerate(steps):
        if kind == "bash":
            out += [("turn.tool", name, {"id": f"{name}{i}", "name": "Bash", "input": {"command": value}}),
                    ("turn.tool_result", name, {"id": f"{name}{i}", "text": "ok", "error": False})]
        elif kind == "edit":
            out += [("turn.tool", name, {"id": f"{name}{i}", "name": "Edit", "input": {"file_path": value}}),
                    ("turn.tool_result", name, {"id": f"{name}{i}", "text": "ok", "error": False})]
        elif kind == "say":
            out.append(("session.said", name, {"text": value}))
        elif kind == "result":   # the feed shows what the session said; the result ends the turn with the same words
            out += [("session.said", name, {"text": value}), ("turn.result", name, {"context": 20000, "text": value})]
    return out


LAUNCH = ("Launch the new checkout this week. Ask me before anything touches prod, and get the final copy from "
          "Theo's studio.")
# the hub's report: who did what (a table), how the launch goes (a diagram), the plan in "Files"
REPORT = """The launch is ready: three executors did their parts, the copy is coming from Theo's studio.

| Part | Who | Result |
|---|---|---|
| Checkout UI | **checkout-ui** | behind the `new_checkout` flag, 3 steps instead of 5 |
| Cart speed | **cart-speed** | `/cart/shipping` p95 640 → 38 ms on staging |
| Launch plan | **launch-plan** | `/work/docs/plans/checkout-launch.md` |
| Copy | Theo's studio | asked over the bus |

```mermaid
flowchart LR
  UI[checkout-ui] --> GO{Nora says ship}
  CART[cart-speed] --> GO
  PLAN[launch-plan] --> GO
  COPY[Theo's studio: copy] --> GO
  GO --> A[10%] --> B[50%] --> C[100%]
```

Nothing touches prod without your yes."""


def seed_nora():
    ev = [("owner.settings", None, {"timezone": "UTC", "parallel": 3, "channel": "core"})]
    ev += _hub_session()
    for name, about, cwd in AGENTS[NORA]:
        ev += _session(name, about, cwd)
        if name in ICONS:   # the owner gave them icons: Clean draws each its own head (the landing's frame: one per agent)
            ev.append(("session.iconed", name, {"icon": ICONS[name], "channel": "cli", "owner": True}))
    ev.append(_owner_says("infra", "Rotate the staging certificates"))
    ev += _turn("infra", "Rotate the staging certificates", [("bash", "terraform plan -target=module.staging_certs")])
    ev.append(_owner_says("docs", "Draft the changelog for the new checkout"))
    ev += _turn("docs", "Draft the changelog for the new checkout", [
        ("edit", "/work/docs/CHANGELOG.md"),
        ("result", "Changelog drafted in `CHANGELOG.md`: 6 entries, the new checkout at the top. The launch plan is in "
                   "`plans/checkout-launch.md`. I'll add the final copy when it lands.")])
    ev.append(_owner_says("hub", LAUNCH))
    ev += _turn("hub", "Launch the new checkout this week…", [
        ("say", "On it: three executors for the checkout, the cart and the plan; the copy from Theo's studio "
                "through our hubs."),
        *[("bash", f'hub task run {name} "{task}"') for name, task, _, _ in EXECUTORS]])
    for name, task, cwd, report in EXECUTORS:
        ev += _executor(name, task, cwd)
        ev.append(_hub_says(name, task))
        ev += _turn(name, task, [("edit", f"{cwd}/{EDITS[name]}"), ("result", report)])
    for name, topic, cwd, last in DIRECTIONS:
        ev += _executor(name, topic, cwd)
        ev.append(("task.backlog", None, {"slug": name, "session": name, "channel": "cli", "owner": True}))
        if name in ICONS:
            ev.append(("session.iconed", name, {"icon": ICONS[name], "channel": "cli", "owner": True}))
        ev.append(_hub_says(name, topic))
        ev += _turn(name, topic, [("result", last)])
    ev += [_gist("infra", "Rotating staging certificates"), ("account.limits", None, LIMITS)]
    return ev


def seed_theo():
    ev = [("owner.settings", None, {"timezone": "UTC", "parallel": 3, "channel": "core"})]
    ev += _hub_session()
    for name, about, cwd in AGENTS[THEO]:
        ev += _session(name, about, cwd)
    ev.append(_owner_says("copy", "Nora's shop launches a new checkout this week: prepare the copy for it"))
    ev += _turn("copy", "Nora's shop launches a new checkout…", [
        ("edit", "clients/nora-shop/checkout.md"),
        ("result", "Draft ready: headline, three trust lines and the button text. Waiting for their hub to ask.")])
    ev.append(_owner_says("legal", "Update the consent text for the EU clients"))
    ev += _turn("legal", "Update the consent text for the EU clients", [("edit", "templates/consent-eu.md")])
    ev.append(_gist("legal", "Updating the EU consent text"))
    return ev


def seed(hub, label):
    """The hub's story before the visitor comes, and its name (a link between hubs needs it)."""
    return [("bus.name_requested", None, {"name": TITLES[hub], "channel": "cli", "owner": True}),
            *{NORA: seed_nora, THEO: seed_theo}[hub]()]


def sessions(hub):
    """The sessions of a hub whose feeds the player serves (the liaison is the core's own: it carries the bus)."""
    return ["hub", "liaison"] + [name for name, _, _ in AGENTS[hub]] + \
        ([name for name, _, _, _ in EXECUTORS + DIRECTIONS] if hub == NORA else [])


# marks a session's row in the list (its text starts with the avatar, not the name), for a real click on it after
PICK = ("(() => { document.querySelectorAll('[data-demo-pick]').forEach((e) => e.removeAttribute('data-demo-pick'));"
        " const b = [...document.querySelectorAll('.srow')].find((r) => r.innerText.split('\\n').includes('%s'));"
        " if (b) b.dataset.demoPick = '1'; return !!b; })()")


def row(name):
    """Steps of a person's click on a session's row."""
    return [{"until": PICK % name, "ms": 10000}, {"mclick": "[data-demo-pick]"}]


# marks the option of a question card whose text starts with the answer, once a press reaches it: the page holds a card
# unseen and unpressed while the feed's rows are on their way (css/dock.css, .feed-loading), its words are there already
OPTION = ("(() => { const o = [...document.querySelectorAll('form.ask-card label.opt')]"
          ".find((e) => e.innerText.trim().startsWith(%s) && getComputedStyle(e).pointerEvents !== 'none'); "
          "if (o) o.dataset.demoPick = '1'; return !!o; })()")


def answer(label):
    """Steps of a person's tap on an answer of the card."""
    import json
    return [{"until": OPTION % json.dumps(label), "ms": 10000}, {"mclick": "label.opt[data-demo-pick]"}]


def storage():
    """What the page's browser holds before the demo opens: Clean in its light look whatever the visitor's system says
    (the demo shows one look), the hub's "Enjoying Hub?" plates closed (they ask for a review of this hub, not of the
    demo)."""
    return {"localStorage": {"hub.theme": '{"id":"core:clean-light"}', "hub.star": "gone", "hub.review": "gone",
                             # Clean's "Detailed session list": two lines and a head to a row, as the landing's frame
                             "hub.opt.core:clean": '{"detail":true}'}}


def triggers(hub=NORA):
    """What starts a scene in a hub's player: the page's request (method, path) to a session (`session`) whose body
    names the branch (and holds `has`, when given), or "external" — the stage starts it (the other hub's scene led to
    it, the visitor's link "restart the hub" in the feed; `outage`: the hub is away for a moment first); a scene not
    named here has no story of its own (its answers are served as the page asks). The visitor may do them in any
    order: a scene passed by is caught up first."""
    return {NORA: {"api-card": {"method": "POST", "path": "/api/answer", "session": "api"},
                   "card": {"method": "POST", "path": "/api/answer", "session": "hub"},
                   "theo-card": {"external": True},
                   "voice": {"method": "POST", "path": "/api/send", "session": "hub", "has": VOICE_TEXT},
                   "restart": {"external": True, "outage": True, "path": "/api/restart"}},
            THEO: {"card": {"external": True},
                   "theo-card": {"method": "POST", "path": "/api/answer", "session": "copy"}}}[hub]


# Nora speaks a task to her hub (the page sends a voice message as "🎤 voice: <words>"); her hub gives it to docs,
# then the hub restarts while docs works on it (the visitor's link in the hub's answer), and docs finishes after it
VOICE_TEXT = "Add the new checkout copy to the changelog and say who wrote it"
VOICE = {NORA: VOICE_TEXT}
# the link of the hub's answer that restarts the hub (the player plays the scene "restart" on its click)
RESTART_LINK = "#demo-restart"


def _voice_sent():
    """The page's own send of a voice message: the words in the hub's field as the page puts them, then Enter."""
    import json
    put = ("(() => { const f = document.querySelector('main .composer textarea'); f.value = %s; "
           "f.dispatchEvent(new Event('input', {bubbles: true})); f.focus(); return true; })()")
    return [{"until": "!!document.querySelector('main .composer textarea')", "ms": 10000},
            {"eval": put % json.dumps(f"\U0001f3a4 voice: {VOICE_TEXT}")}, {"key": "Enter"}, {"sleep": 1500}]


# ---- the two hubs: linked by an invitation through a relay, each knows the other by the name its own core made
CONTACT = {NORA: "theo-s-studio", THEO: "nora-s-hub"}
COPY_ASK = "Please send the final copy for our new checkout: headline, trust lines, button. We ship this week."
DRAFT = ("**Checkout, in one breath.** Free returns for 30 days · Pay later with no fees · Delivered by Friday. "
         "Button: *Place the order*")
SHORTER = "**One tap to yours.** Free returns · Pay later · Friday delivery. Button: *Order*"
SHORTER_ASK = "Nora asks for a shorter headline: the checkout is mobile first."
FIRST_QUESTION = "Nora's hub asks for the checkout copy. Send them this draft?"


def _to_liaison(sender, contact, text, thread=None):
    """A session's words for another hub, as `hub send liaison --to <hub>` records them."""
    return ("message.received", None, {"to": "liaison", "text": text, "bus_to": contact, "bus_to_via": "local",
                                        "channel": "session", "owner": False, "sender": sender,
                                        **({"bus_thread": thread} if thread else {})})


def _liaison_sends(contact, thread=None):
    """The liaison's turn on the newest message for it: the words go to the other hub as they are (text_from)."""
    return [("turn.started", "liaison", {"prompt_head": "a message for another hub", "marker": "@next"}),
            ("bus.send_requested", "liaison", {"contact": contact, "text_from": "@msg", **AS_LIAISON,
                                               **({"thread": thread} if thread else {})}),
            ("turn.result", "liaison", {"context": 9000, "text": "Sent."})]


def _liaison_passes(head, session):
    """The liaison's turn on what came over the bus: to the session that does it."""
    return [("turn.started", "liaison", {"prompt_head": head, "marker": "@next"}),
            ("bus.pass_requested", "liaison", {"inbox": "@inbox", "session": session, **AS_LIAISON}),
            ("turn.result", "liaison", {"context": 9000, "text": f"Passed to {session}."})]


# a bus command of the liaison, as `hub bus send|pass` puts it (core/liaison.from_liaison)
AS_LIAISON = {"channel": "session", "sender": "liaison"}


def _system_up():
    """The hub's own agents (Hub Developer, Agent Developer, the liaison) came up: on a stand their processes are names,
    so their start is told, as a running hub's host tells it."""
    return [("session.started", n, {"session_id": f"s-{n}"}) for n in ("hub-dev", "agent-dev", "liaison")]


# a short piece of work of each session that has no part in the story, so that no feed a visitor opens is empty:
# (session, the owner's words, its steps)
SIDE_WORK = {
    NORA: [("api", "Add the pay-later fields to the order API", [
                ("edit", "/work/shop-api/orders/schema.py"), ("bash", "pytest tests/orders -q"),
                ("result", "Orders carry `pay_later` and `due_date` now; 48 tests pass. The web app can read them.")]),
           ("web", "The cart badge is cut off on Safari", [
                ("edit", "/work/shop-web/src/cart/Badge.tsx"),
                ("result", "Fixed: the badge kept a fixed width. It fits two digits on Safari and Chrome now.")])],
    THEO: [("hub", "Tell me when Nora's hub writes", [
                ("result", "I will: their words come to **copy** through the liaison, and every draft waits for your "
                           "tap on the phone before it goes.")])],
}
# work still going when the visitor comes (the list says "working"): (session, the owner's words, its first step)
GOING = {NORA: [("web", "Profile the checkout page on a mid-range phone",
                 ("bash", "npx lighthouse /checkout --preset=perf"))]}


def _side_work(hub):
    ev = []
    for name, said, steps in SIDE_WORK[hub]:
        ev += [_owner_says(name, said), *_turn(name, said, steps)]
    for name, said, step in GOING.get(hub, []):
        ev += [_owner_says(name, said), *_turn(name, said, [step])]
    return ev


def _api_asks():
    """Nora asked api about the cart; it found the slow query and asks before it touches production. A question card
    does not hold the turn (core/machines.py, detach_question): the turn ends, the card waits, her answer comes as the
    next message (AFTER_API)."""
    return [_owner_says("api", API_ASK),
            *_turn("api", API_ASK, [("bash", "k6 run load/cart.js --duration 2m"), ("result", API_FOUND)]),
            ("permission.requested", "api", {"request_id": "a1", "tool": "AskUserQuestion", "interactive": True,
                                             "input": {"questions": [{"question": API_QUESTION, "header": "Prod",
                                                                      "options": [
                {"label": API_ANSWERS[0], "description": "Takes ~2 s, no downtime"},
                {"label": API_ANSWERS[1], "description": "When the shop is quiet"},
                {"label": API_ANSWERS[2], "description": "One more run on staging before prod"}]}]}})]


# what follows each answer to api's card (one recording per branch)
def _api_goes_on(command, words):
    """api's turn on Nora's answer: one command, its words."""
    return [(NORA, _turn("api", API_QUESTION, [("bash", command), ("result", words)]))]


AFTER_API = {
    API_ANSWERS[0]: _api_goes_on(f"psql $PROD_DB -f {MIGRATION}",
                                 "Done on production in 1.8 s, no downtime: `/cart/shipping` p95 is **640 → 38 ms**."),
    API_ANSWERS[1]: _api_goes_on(f'hub schedule add --at 03:00 --session api "Run {MIGRATION} on production"',
                                 "Scheduled for 03:00 tonight. You'll have the timings in the morning."),
    API_ANSWERS[2]: _api_goes_on(f"psql $STAGING_DB -f {MIGRATION} && k6 run load/cart.js --duration 2m",
                                 "Staging again: p95 **38 ms**, no errors under load. I'll ask once more before "
                                 "production."),
}


def _theo_asked(request_id, question, options):
    """copy asks Theo (his phone shows the card)."""
    return ("permission.requested", "copy", {"request_id": request_id, "tool": "AskUserQuestion", "interactive": True,
                                             "input": {"questions": [{"question": question, "header": "Copy",
                                                                      "options": options}]}})


def _theo_answers(request_id, question, label):
    """Theo's answer on his phone, as the page of the Hub app records it."""
    return ("permission.answered", "copy", {"request_id": request_id, "behavior": "allow",
                                            "answers": {question: label}, "channel": "web", "owner": True})


def prelude():
    """Before the visitor comes: Nora's hub asked Theo's studio for the copy, Theo's liaison gave it to copy, copy asked
    Theo, Theo approved it on his phone, the draft came back over the bus and Nora's hub asks her. Items: (hub, events)
    or ("inbox", hub) — wait until that hub got something over the bus."""
    return [
        (NORA, _system_up()), (THEO, _system_up()), (NORA, _side_work(NORA)), (THEO, _side_work(THEO)),
        (NORA, [("turn.tool", "hub", {"id": "hub9", "name": "Bash", "input": {
                    "command": f'hub send liaison --to "{TITLES[THEO]}" "{COPY_ASK}"'}}),
                ("turn.tool_result", "hub", {"id": "hub9", "text": "queued for the liaison", "error": False}),
                ("session.said", "hub", {"text": REPORT}), ("turn.result", "hub", {"context": 30000, "text": REPORT}),
                _to_liaison("hub", CONTACT[NORA], COPY_ASK), *_liaison_sends(CONTACT[NORA])]),
        ("inbox", THEO),
        (THEO, [*_liaison_passes("Nora's hub asks for the checkout copy", "copy"),
                *_turn("copy", "Nora's hub asks for the checkout copy", [
                    ("result", f"Here is the draft for Nora's checkout:\n\n{DRAFT}\n\nAsking Theo before it goes.")]),
                _theo_asked("t1", FIRST_QUESTION, [{"label": "Send it", "description": "The draft as it is"},
                                                   {"label": "Not yet"}])]),
        (THEO, [_theo_answers("t1", FIRST_QUESTION, "Send it"),
                *_turn("copy", FIRST_QUESTION, [("result", "Theo approved it on his phone: sent to Nora's hub.")]),
                _to_liaison("copy", CONTACT[THEO], f"Theo approved this on his phone:\n\n{DRAFT}", thread="@thread"),
                *_liaison_sends(CONTACT[THEO], "@thread")]),
        ("inbox", NORA),
        (NORA, [*_turn("hub", "Theo's studio sent the copy", [
                    ("result", "Theo approved the copy on his phone. Your call.")]),
                ("permission.requested", "hub", {"request_id": "n1", "tool": "AskUserQuestion", "interactive": True,
                                                 "input": {"questions": [{"question": QUESTION, "header": "Copy",
                                                                          "options": [
                    {"label": ANSWERS[0], "description": "checkout-ui puts it on the checkout behind the flag"},
                    {"label": ANSWERS[1], "description": "Theo gets the request on his phone"}]}]}})]),
        (NORA, _api_asks()),
    ]


def _shipped(words, by):
    """Nora's hub puts the copy on the checkout: its executor does it and reports."""
    return [(NORA, [*_turn("hub", QUESTION, [("bash", 'hub send checkout-ui "Put the copy from Theo\'s studio on the '
                                                      'checkout"'),
                                            ("result", f"**checkout-ui** puts the copy {by} on the checkout.")]),
                    _hub_says("checkout-ui", "Put the copy from Theo's studio on the checkout"),
                    *_turn("checkout-ui", "Put the copy from Theo's studio on the checkout", [
                        ("edit", "/work/shop-web/src/checkout/copy.ts"),
                        ("result", f"The copy is on the new checkout behind the `new_checkout` flag:\n\n{words}")])])]


# what follows each answer to the hub's card (one recording per branch)
AFTER_CARD = {
    ANSWERS[0]: _shipped(DRAFT, "Theo approved"),
    ANSWERS[1]: [
        (NORA, [*_turn("hub", QUESTION, [
                    ("bash", f'hub send liaison --to "{TITLES[THEO]}" "{SHORTER_ASK}"'),
                    ("result", "Asked Theo's studio for a shorter headline: Theo gets it on his phone.")]),
                _to_liaison("hub", CONTACT[NORA], SHORTER_ASK, thread="@thread"),
                *_liaison_sends(CONTACT[NORA], "@thread")]),
        ("inbox", THEO),
        (THEO, [*_liaison_passes("Nora's hub asks for a shorter headline", "copy"),
                *_turn("copy", "Nora's hub asks for a shorter headline", [
                    ("result", f"A shorter one:\n\n{SHORTER}\n\nAsking Theo.")]),
                _theo_asked("t2", THEO_QUESTION, [{"label": THEO_ANSWERS[0], "description": "The shorter one"},
                                                  {"label": THEO_ANSWERS[1]}])]),
    ],
}


def _theo_reply(words, note):
    """After Theo's answer on his phone: copy sends the copy back in the thread, Theo's liaison carries it, Nora's
    executor puts it on the checkout."""
    return [
        (THEO, [*_turn("copy", THEO_QUESTION, [("result", note)]),
                _to_liaison("copy", CONTACT[THEO], f"Theo answered from his phone:\n\n{words}", thread="@thread"),
                *_liaison_sends(CONTACT[THEO], "@thread")]),
        ("inbox", NORA),
        *_shipped(words, "Theo answered with"),
    ]


AFTER_THEO = {
    THEO_ANSWERS[0]: _theo_reply(SHORTER, "Sent the shorter headline to Nora's hub."),
    THEO_ANSWERS[1]: _theo_reply(DRAFT, "Sent the first draft again to Nora's hub."),
}


def scenes():
    """The scenes of the story in order: {id, page (whose page the visitor's steps are on), branches, needs}; a branch
    is (key, steps on that page, what follows: [(hub, events) or ("inbox", hub)]); `needs` (scene, key): the scene has
    a story only after that branch (another pass records it empty)."""
    return [
        {"id": "load", "page": NORA,
         "branches": [("", [{"go": OPENS[NORA], "look": None, "feed": None}, {"wait": API_QUESTION, "ms": 15000}],
                       [])]},
        {"id": "api-card", "page": NORA,
         "branches": [(a, [*answer(a), {"gone": "waiting for your answer", "ms": 10000}], AFTER_API[a])
                      for a in API_ANSWERS]},
        {"id": "card", "page": NORA,
         # (the pane's view transition runs a moment after the jump: a click into it hits the page, not the card)
         "branches": [(a, [{"eval": f"location.hash = '{HUB_PAGE[1:]}', 1"}, {"wait": QUESTION, "ms": 15000},
                           {"sleep": 1500}, *answer(a), {"gone": "waiting for your answer", "ms": 10000}], AFTER_CARD[a])
                      for a in ANSWERS]},
        {"id": "theo-card", "page": THEO, "needs": ("card", ANSWERS[1]),
         "branches": [(a, [*answer(a), {"gone": "waiting for your answer", "ms": 10000}], AFTER_THEO[a])
                      for a in THEO_ANSWERS]},
        {"id": "voice", "page": NORA, "branches": [("", [{"go": HUB_PAGE, "look": None, "feed": None},
                                                         *_voice_sent()], [
            (NORA, [*_turn("hub", VOICE_TEXT, [
                        ("bash", f'hub send docs "{VOICE_TEXT}"'),
                        ("result", f"Gave it to **docs**: the changelog entry is on its way. Hubs restart for updates, "
                                   f"often in the middle of work: [restart this hub now]({RESTART_LINK}), and docs "
                                   f"carries on where it was.")]),
                    _hub_says("docs", VOICE_TEXT),
                    ("turn.started", "docs", {"prompt_head": VOICE_TEXT, "marker": "@next"}),
                    ("turn.tool", "docs", {"id": "docs1", "name": "Edit", "input": {"file_path": "CHANGELOG.md"}})])])]},
        {"id": "restart", "page": NORA, "branches": [("", [], [
            ("restart", NORA),
            (NORA, [("turn.tool_result", "docs", {"id": "docs1", "text": "ok", "error": False}),
                    *_turn_end("docs", "The changelog has the new checkout copy, credited to Theo's studio.")])])]},
        # what a visitor may open on their own (no story), on each hub's page: every session's feed (where the paths of
        # its words lead is asked when it is open), Settings and the other sections, the linked hub's thread, the
        # session list — what the page asks there is recorded
        *[{"id": f"look-{hub}", "page": hub, "branches": [("", _look_around(hub), [])]} for hub in (NORA, THEO)],
    ]


# the sections of Settings and the other places recorded for the visitor's own look (the phone paired through
# hub-connect is in General; "About" with the stand's places made neutral: tools/sitedemo/bundle.py)
SETTINGS_TABS = ("about", "general", "accounts", "secrets", "hubs", "modules", "plugins", "theme")
PLACES = ("#/x/usage", "#/x/files", "#/schedule", "#/flow", "#/updates")


def _look_around(hub):
    go = lambda where, ms: ({"eval": f"location.hash = '{where}', 1"}, {"sleep": ms})  # noqa: E731
    return [*[s for name in sessions(hub) for s in go(f"#/s/{name}", 2000)],
            *[s for tab in SETTINGS_TABS for s in go(f"#/settings/{tab}", 3000)],
            *[s for where in PLACES for s in go(where, 3000)],
            *go(f"#/hub/{CONTACT[hub]}", 3000), *go("#/sessions", 1000), *go(OPENS[hub][1:], 1000)]


def _turn_end(name, text):
    """The end of a turn that is already going: its words and its result."""
    return [("session.said", name, {"text": text}), ("turn.result", name, {"context": 20000, "text": text})]


# Nora's own phone, paired with her hub through a hub-connect server (Settings → General → Devices): what the core's
# connect.json holds after a pairing; the server's address is a reserved example one, the stand never reaches it
CONNECT = "https://connect.example.com"   # every demo hub's server, set as an owner sets one: not the build's own
PHONE = {NORA: {"server": CONNECT,
                "device": {"id": "d-nora-iphone", "name": "Nora's iPhone", "model": "iPhone 16", "os": "iOS 19"}}}
# a catalog of plugins the hub is connected to (Settings → Plugins): an invented one in tools/sitedemo/catalog
CATALOG = {NORA: "catalog"}


# "Files" of a hub (modules/files): its agents' folders with the invented files of tools/sitedemo/files/<hub>, and a
# thread there — the owner's comment on a line of a file, the session's answer (the same exchange is in its feed)
FILES = {NORA: {"comment": {"root": "docs", "path": "plans/checkout-launch.md", "session": "docs",
                            "quote": "the error rate stays under 0.5%",
                            "text": "Watch the share of pay-later orders too: if it jumps, hold the next step."},
                "reply": "Added to the rule: a jump of more than 5 points in pay-later orders holds the next step."}}


def comment_thread(hub):
    """Before the visitor comes: the owner's comment in "Files" and the session's turn on it. Items as prelude()."""
    got = FILES.get(hub)
    if not got:
        return []
    c = got["comment"]
    return [("comment", hub, c),
            (hub, _turn(c["session"], f"A comment on {c['path']}", [
                ("edit", f"/work/{c['root']}/{c['path']}"), ("result", got["reply"])]))]


# the first page each hub's browser opens: Nora's api with its card (the list beside it, the landing's frame), Theo's
# phone (the session the card is in)
OPENS = {NORA: "/#/s/api", THEO: "/#/s/copy"}
# Nora's hub session: the copy from Theo's hub, her card, the report
HUB_PAGE = "/#/s/hub"
# a hub seen from the Hub app on a phone: the app's User-Agent (static/js/first-paint.js reads it)
APP_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
          "Mobile/15E148 AgentsHub/1.0 (iOS) AgentsHubSwitch/1")
AGENTS_UA = {THEO: APP_UA}

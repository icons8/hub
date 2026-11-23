"""A card's number in the text (qN) is a link with a dotted underline. A hub that tells a card by its number (feature
space.references.cards, GET /api/space/question) makes every number a link and a press shows the card: the title, the
state · the session · how long ago, the question, the options with the chosen one checked, the comment, "Open the thread";
a card the hub does not know — "no such card", any other failure — "did not load". Without the feature only an open
card is a link and the press leads to its session, as before."""
import tests  # noqa: F401
import json
import unittest

from core import i18n
from tests.test_web_e2e import PageInChrome

FEATURE = "space.references.cards"
GONE = "q9001"   # a number the page does not know as open: a closed card
LOST = "q9002"   # a number whose card does not load


class CardPeek(PageInChrome):
    # every card number in the reply: its text, whether it is a link, how it is underlined
    LINKS = r"""(() => [...document.querySelectorAll('main .feed .row')].filter((r) => r.textContent.includes('Cards:'))
      .flatMap((r) => [...r.querySelectorAll('a.card-ref')]).map((a) => ({text: a.textContent, card: a.dataset.card,
        line: getComputedStyle(a).textDecorationStyle})))()"""
    # the number in code: code, not a link
    CODE = r"""(() => [...document.querySelectorAll('main .feed .row code')].filter((c) => /^q\d+$/.test(c.textContent))
      .map((c) => [c.textContent, !!c.closest('a')]))()"""
    # where the dialog stands in the window: a sheet from the bottom across the whole width on a phone
    PLACE = r"""(() => { const r = document.getElementById('card-peek').getBoundingClientRect();
      return [Math.round(r.left), Math.round(innerWidth - r.right), Math.round(innerHeight - r.bottom)]; })()"""
    # what the dialog shows
    PEEK = r"""(() => { const d = document.getElementById('card-peek'); if (!d || !d.open) return null;
      return {title: d.querySelector('h2').textContent, state: d.querySelector('.cp-state')?.textContent || '',
        none: d.querySelector('.cp-none')?.textContent || '',
        chosen: [...d.querySelectorAll('.cp-opt.chosen .cp-label')].map((x) => x.textContent),
        options: [...d.querySelectorAll('.cp-opt .cp-label')].map((x) => x.textContent),
        comment: d.querySelector('.cp-comment')?.textContent || '', buttons: [...d.querySelectorAll('.btns button')].map((b) => b.textContent)}; })()"""

    FROM = 0   # the journal's number the cards start from: a number with fewer than four digits is no card to the page

    def setUp(self):
        super().setUp()
        self.j.seq = max(self.j.seq, self.FROM)
        for name in ("a", "b"):
            self.ev("session.requested", name, session_id="s-" + name, cwd="/w", channel="cli", owner=True)
            self.ev("session.started", name, session_id="s-" + name)
        # an open card of "a"; "b" names it, a closed one and one the hub does not know
        m = self.j.append("message.received", None, {"to": "a", "text": "which road?", "channel": "web", "owner": True})
        self.ev("turn.started", "a", marker=f"m{m['seq']}")
        ask = self.j.append("permission.requested", "a", {"request_id": "r1", "tool": "AskUserQuestion", "interactive": True,
                                                          "input": {"questions": [{"question": "Which road?", "options": [
                                                              {"label": "Northern"}, {"label": "Southern"}]}]}})
        self.open = f"q{ask['seq']}"
        m = self.j.append("message.received", None, {"to": "b", "text": "what is waiting?", "channel": "web", "owner": True})
        self.ev("turn.started", "b", marker=f"m{m['seq']}")
        self.ev("session.said", "b", text=f"Cards: the open one {self.open}, the old one {GONE}, the lost one {LOST}, "
                                          f"in code `{self.open}`.")
        self.ev("turn.result", "b", is_error=False)
        self.url = f"http://127.0.0.1:{self.port}/#/s/b"

    @staticmethod
    def words(peek):
        """The page's language, by the dialog's "Close" (Russian with a browser in Russian, English where the browser
        does not pass its language): the texts are compared in it."""
        lang = next((x for x in ("ru", "en") if i18n.tr(x, "web.cardpeek.close") in (peek or {}).get("buttons", [])), "ru")
        return lambda k, **kw: i18n.tr(lang, k, **kw)

    def features(self, on):
        real = self.web.with_clock

        def snap(*a, **kw):
            out = real(*a, **kw)
            out["features"] = [f for f in out.get("features") or [] if f != FEATURE] + ([FEATURE] if on else [])
            return out
        self.web.with_clock = snap

    @staticmethod
    def answer(cards):
        """The page asks /api/space/question: answered from the map id → [status, body], the rest go on as they were."""
        return ("(() => { const cards = %s; const real = window.fetch; window.fetch = (u, o) => { const m = String(u).match("
                "/\\/api\\/space\\/question\\?id=(q\\d+)/); if (!m) return real(u, o); const [st, body] = cards[m[1]] || [404, "
                "{error: 'no such card'}]; return Promise.resolve(new Response(JSON.stringify(body), {status: st, headers: "
                "{'Content-Type': 'application/json'}})); }; return 1; })()") % json.dumps(cards)

    @staticmethod
    def press(card, nth=0):
        return (f"(() => {{ const a = [...document.querySelectorAll('main .feed a.card-ref[data-card=\"{card}\"]')][{nth}];"
                " if (!a) return null; a.click(); return location.hash; })()")

    def test_without_the_feature_only_the_open_card_is_a_link_to_its_session(self):
        self.features(False)
        got = self.page({"go": self.url}, {"wait": "Cards:"}, {"eval": self.LINKS}, {"eval": self.CODE}, {"eval": self.press(self.open)},
                        {"until": f"location.hash === '#/s/a/{self.open}'", "ms": 5000},
                        {"eval": "[location.hash, !!document.getElementById('card-peek')?.open]"})
        links = got[2]["eval"]
        self.assertEqual([x["card"] for x in links], [self.open], links)   # the open one only
        self.assertEqual(got[3]["eval"], [[self.open, False]], got)   # code stays code
        self.assertEqual({x["line"] for x in links}, {"dotted"}, links)
        self.assertEqual(got[-1]["eval"], [f"#/s/a/{self.open}", False], got)   # at the card, not at the session's start

    def test_with_the_feature_every_number_is_a_link_and_shows_the_card(self):
        self.features(True)
        answered = {"id": GONE, "session": "a", "ts": 1, "closed_ts": 2, "state": "answered", "how": "button",
                    "questions": [{"question": "Which road?\nThe bridge is closed.", "header": "Road",
                                   "options": [{"label": "Northern"}, {"label": "Southern", "description": "longer"}]}],
                    "answer": [{"question": "Which road?\nThe bridge is closed.", "choice": ["Southern"], "comment": "take water"}]}
        got = self.page({"go": self.url}, {"wait": "Cards:"}, {"eval": self.LINKS}, {"eval": self.answer({GONE: [200, answered]})},
                        {"eval": self.press(GONE)}, {"until": "!!document.querySelector('#card-peek .cp-state')", "ms": 5000},
                        {"eval": self.PEEK}, {"shot": f"{self.profile}/peek-1440.png", "width": 1440, "height": 900}, {"eval": self.CODE})
        links = got[2]["eval"]
        self.assertEqual([x["card"] for x in links], [self.open, GONE, LOST], links)
        self.assertEqual([x["text"] for x in links], [self.open, GONE, LOST], links)   # the number itself is the link's text
        self.assertEqual(got[8]["eval"], [[self.open, False]], got)   # code stays code
        self.assertEqual({x["line"] for x in links}, {"dotted"}, links)
        peek = got[6]["eval"]
        tr = self.words(peek)
        self.assertEqual(peek["title"], "Road", peek)
        self.assertTrue(peek["state"].startswith(tr("web.cardpeek.answered_as", answer="Southern") + " · a · "), peek)
        self.assertEqual((peek["options"], peek["chosen"]), (["Northern", "Southern"], ["Southern"]), peek)
        self.assertEqual(peek["comment"], tr("web.cardpeek.comment", text="take water"), peek)
        self.assertEqual(peek["buttons"], [tr("web.cardpeek.thread"), tr("web.cardpeek.close")], peek)
        # "Open the thread" leads to the card itself, in its session
        got = self.page({"eval": "(() => { document.querySelector('#card-peek .btns button').click(); return 1; })()"},
                        {"until": f"location.hash === '#/s/a/{GONE}' && !document.getElementById('card-peek').open", "ms": 5000},
                        {"eval": "[location.hash, document.getElementById('card-peek').open]"})
        self.assertEqual(got[-1]["eval"], [f"#/s/a/{GONE}", False], got)

    def test_a_card_the_hub_does_not_know_and_a_failed_load_say_so(self):
        self.features(True)
        got = self.page({"go": self.url}, {"wait": "Cards:"}, {"eval": self.answer({LOST: [500, {"error": "down"}]})},
                        {"eval": self.press(GONE)}, {"until": "!!document.querySelector('#card-peek .cp-none')", "ms": 5000},
                        {"eval": self.PEEK}, {"shot": f"{self.profile}/none-390.png", "width": 390, "height": 844}, {"eval": self.PLACE},
                        {"eval": "document.getElementById('card-peek').close(), 1"},
                        {"eval": self.press(LOST)}, {"until": "!!document.querySelector('#card-peek .cp-none')", "ms": 5000},
                        {"eval": self.PEEK})
        tr = self.words(got[5]["eval"])
        self.assertEqual(got[5]["eval"]["none"], tr("web.cardpeek.none"), got)
        self.assertEqual(got[5]["eval"]["buttons"], [tr("web.cardpeek.close")], got)   # no session known: no thread to open
        self.assertEqual(got[7]["eval"], [0, 0, 0], got)   # a phone: a sheet from the bottom edge, the whole width
        self.assertEqual(got[11]["eval"]["none"], tr("web.cardpeek.failed"), got)


class CardJump(CardPeek):
    """The address #/s/<session>/q<id> opens the session at the card: an open one in the dock, a closed one at its place
    in the feed; a link in the text shows the card's header, its number in the tooltip."""
    HEAD = "Road to take"
    FROM = 2000
    STEPS = 40

    def setUp(self):
        super().setUp()
        # "a": the first card is answered, a long stretch of work follows, then a second card with a header
        self.ev("permission.answered", "a", request_id="r1", behavior="allow", answers={"Which road?": "Northern"}, channel="web",
                owner=True)
        self.done = self.open
        for i in range(self.STEPS):
            self.ev("session.said", "a", text=f"Step {i}: " + "word " * 40)
            self.tool("a", f"t{i}", f"echo {i}")
        ask = self.j.append("permission.requested", "a", {"request_id": "r2", "tool": "AskUserQuestion", "interactive": True,
                                                          "input": {"questions": [{"question": "Which road?", "header": self.HEAD,
                                                                                   "options": [{"label": "Northern"}, {"label": "Southern"}]}]}})
        self.live = f"q{ask['seq']}"
        m = self.j.append("message.received", None, {"to": "b", "text": "and now?", "channel": "web", "owner": True})
        self.ev("turn.started", "b", marker=f"m{m['seq']}")
        self.ev("session.said", "b", text=f"Waiting: {self.live}, answered: {self.done}.")
        self.ev("turn.result", "b", is_error=False)

    # whether the element is wholly inside the window
    SEEN = ("(sel) => { const e = document.querySelector(sel); if (!e) return null; const r = e.getBoundingClientRect(); "
            "return r.top >= 0 && r.bottom <= innerHeight && r.height > 0; }")
    # where the reader is: the card the focus is in, whether the feed is not at its end
    WHERE = r"""(() => { const f = document.querySelector('main .feed:not(.boards-body)');
      return {card: document.activeElement?.closest?.('.ask-card')?.dataset.ask || null, hash: location.hash,
        main: document.getElementById('main').dataset.for, apart: !!f && f.scrollTop + f.clientHeight < f.scrollHeight - 100}; })()"""
    LABELS = r"""(() => [...document.querySelectorAll('main .feed .row a.card-ref')].filter((a) => a.closest('.row').textContent.match(/Waiting|Cards:/))
      .map((a) => [a.dataset.card, a.textContent, a.title]))()"""

    def seen(self, sel):
        return f"({self.SEEN})({json.dumps(sel)})"

    def test_an_address_with_an_open_card_opens_the_session_at_its_card(self):
        sel = ".ask-card[data-session=\"a\"][data-ask=\"r2\"]"
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a/{self.live}"}, {"wait": f"Step {self.STEPS - 1}"},
                        {"until": self.seen(sel), "ms": 8000}, {"until": f"document.activeElement?.closest?.('.ask-card')?.dataset.ask === 'r2'", "ms": 3000},
                        {"eval": self.WHERE}, {"eval": self.seen(sel)}, {"shot": f"{self.profile}/jump-open.png", "width": 1300, "height": 900})
        self.assertEqual(got[4]["eval"]["main"], "a", got)
        self.assertEqual((got[4]["eval"]["card"], got[5]["eval"]), ("r2", True), got)
        # the card asked for again at the address the page is already at: no hashchange, still lands on it
        got = self.page({"eval": "document.activeElement.blur(); document.querySelector('main .feed').scrollTop = 0; 1"},
                        {"eval": f"import('/static/js/dialogs.js').then((m) => m.goCard('a', '{self.live}')); 1"},
                        {"until": f"document.activeElement?.closest?.('.ask-card')?.dataset.ask === 'r2' && ({self.SEEN})({json.dumps(sel)})",
                         "ms": 5000})
        self.assertIs(got[-1]["until"], True, got)

    def test_a_link_to_a_card_among_hidden_questions_shows_them_and_lands_on_it(self):
        self.j.append("permission.requested", "a", {"request_id": "r3", "tool": "AskUserQuestion", "interactive": True,
                                                    "input": {"questions": [{"question": "Which sea?", "header": "Sea",
                                                                             "options": [{"label": "Black"}]}]}})
        sel = ".ask-card[data-session=\"a\"][data-ask=\"r2\"]"
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a"}, {"wait": f"Step {self.STEPS - 1}"},
                        {"until": f"document.querySelectorAll('.ask-card[data-session=\"a\"]').length === 2", "ms": 8000},
                        {"eval": "document.querySelector('.fold-toggle-btn').click(); 1"},
                        {"until": "document.querySelectorAll('.ask-card').length === 0", "ms": 3000},
                        {"eval": f"import('/static/js/dialogs.js').then((m) => m.goCard('a', '{self.live}')); 1"},
                        {"until": f"document.activeElement?.closest?.('.ask-card')?.dataset.ask === 'r2' && ({self.SEEN})({json.dumps(sel)})",
                         "ms": 5000})
        self.assertIs(got[-1]["until"], True, got)

    def test_an_address_with_an_answered_card_lands_on_its_place_in_the_feed(self):
        self.land_on_the_answered_card()

    def land_on_the_answered_card(self):
        key = f"[data-key=\"{self.done[1:]}ask\"]"
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a/{self.done}"}, {"wait": f"Step {self.STEPS - 1}"},
                        {"until": self.seen(key), "ms": 8000}, {"eval": self.WHERE},
                        {"eval": f"document.querySelector('{key}').classList.contains('flash')"},
                        {"shot": f"{self.profile}/jump-closed.png", "width": 1300, "height": 900})
        self.assertIs(got[2]["until"], True, got)
        self.assertTrue(got[3]["eval"]["apart"], got)   # the feed did not stay at its end
        self.assertEqual(got[3]["eval"]["main"], "a", got)

    def test_an_address_with_a_card_nobody_knows_is_just_the_session(self):
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a/q99999"}, {"wait": f"Step {self.STEPS - 1}"},
                        {"until": "document.getElementById('main').dataset.for === 'a'", "ms": 5000}, {"eval": self.WHERE}, {"errors": 300})
        self.assertEqual((got[3]["eval"]["main"], got[3]["eval"]["card"]), ("a", None), got)
        self.assertEqual(got[-1]["errors"], [], got)

    def test_open_the_thread_leads_to_the_card_in_another_session(self):
        self.features(True)
        card = {"id": self.done, "session": "a", "ts": 1, "closed_ts": 2, "state": "answered",
                "questions": [{"question": "Which road?", "header": "Road", "options": [{"label": "Northern"}]}],
                "answer": [{"question": "Which road?", "choice": ["Northern"]}]}
        key = f"[data-key=\"{self.done[1:]}ask\"]"
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/b", "init": self.answer({self.done: [200, card]})}, {"wait": "Waiting"},
                        {"eval": self.press(self.done)}, {"until": "!!document.querySelector('#card-peek .cp-state')", "ms": 5000},
                        {"eval": "document.querySelector('#card-peek .btns button').click(); 1"},
                        {"until": self.seen(key), "ms": 8000}, {"eval": self.WHERE})
        self.assertEqual(got[-1]["eval"]["hash"], f"#/s/a/{self.done}", got)
        self.assertIs(got[-2]["until"], True, got)

    def test_a_link_shows_the_cards_header_and_its_number_in_the_tooltip(self):
        self.features(True)
        card = {"id": self.done, "session": "a", "ts": 1, "closed_ts": 2, "state": "answered",
                "questions": [{"question": "Which road?", "header": "Road", "options": []}]}
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/b", "init": self.answer({self.done: [200, card]})}, {"wait": "Waiting"},
                        {"until": f"[...document.querySelectorAll('a.card-ref[data-card=\"{self.done}\"]')].some((a) => a.textContent === 'Road')", "ms": 5000},
                        {"eval": self.LABELS})
        labels = {c: [t, ti] for c, t, ti in got[-1]["eval"]}
        self.assertEqual(labels[self.live], [self.HEAD, self.live], got)   # open: from the snapshot
        self.assertEqual(labels[self.done], ["Road", self.done], got)   # closed: the hub's card, loaded once

    def test_without_the_feature_only_the_open_card_is_a_link_and_it_carries_its_header(self):
        self.features(False)
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/b"}, {"wait": "Waiting"}, {"eval": self.LABELS})
        self.assertEqual(got[-1]["eval"], [[self.live, self.HEAD, self.live]], got)


class CardJumpFar(CardJump):
    """The answered card is older than the live tail of the timeline: the page seeks it in the past."""
    STEPS = 120

    def test_an_address_with_a_card_older_than_the_live_tail_is_sought_in_the_past(self):
        self.land_on_the_answered_card()


def load_tests(loader, standard, pattern):
    return unittest.TestSuite([CardPeek(name) for name in CardPeek.__dict__ if name.startswith("test_")]
                              + [CardJump(name) for name in CardJump.__dict__ if name.startswith("test_")]
                              + [CardJumpFar("test_an_address_with_a_card_older_than_the_live_tail_is_sought_in_the_past")])

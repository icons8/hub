"""The line under a result that offers a direction or a specialist, and "How to work with Hub", in Chrome (js/teach.js, js/how.js):
the line stands right after its answer, one node through all it says; a press goes to the core and waits for it; the page of
five thoughts leads where its buttons say. HUB_TEST_SHOTS=<folder> - the snapshots, HUB_TEST_LANG=ru - their language."""
import tests  # noqa: F401 - keep the machine's settings out
import json
import os
import subprocess
import time
import unittest
from unittest import mock

import platforms
from tests import test_web
from tests.test_web_e2e import PageInChrome

SHOTS = os.environ.get("HUB_TEST_SHOTS")
LANG = os.environ.get("HUB_TEST_LANG") or "en"
OWNER = {"channel": "web", "owner": True}
CORE = {"channel": "core"}
DAY = 86400
LINE = "main .feed-inner > .teach"
WIDE = "[...document.querySelectorAll('main .feed-inner *')].filter((n) => n.getClientRects().length && (n.getBoundingClientRect().right > innerWidth + 1 || n.getBoundingClientRect().left < -1)).map((n) => n.className).join('|')"


class Teach(PageInChrome):
    def setUp(self):
        super().setUp()
        self.web._setup = test_web.ReadySetup()
        self.web.decide_wait = 0
        p = mock.patch.dict(os.environ, {"HUB_DIRECTIONS": os.path.join(self.state, "directions")})
        p.start()
        self.addCleanup(p.stop)
        self.now = time.time() - 2 * DAY
        self.put("core.started", None, pid=1, i18n=1, first_run=1, hub_batch=1, teach_on=1)
        self.put("catalog.loaded", None, tools={"directions": {"kind": "plugin", "risk": [], "path": "/p"}})
        self.put("session.requested", "hub", session_id="s-hub", cwd="/w", kind="hub", **CORE)
        self.put("session.started", "hub", session_id="s-hub", source="startup")
        self.shop = os.path.join(self.state, "work", "shop-site")
        os.makedirs(self.shop)
        for cmd in (("init", "-q"), ("-c", "user.name=x", "-c", "user.email=x@example.com", "commit", "-q", "--allow-empty", "-m", "first")):
            subprocess.run(["git", "-C", self.shop, *cmd], check=True)

    def put(self, kind, entity=None, **data):
        self.now += 1
        ev = self.j.event(kind, entity, data)
        ev["ts"] = self.now
        self.j.write(ev)
        return ev["seq"]

    def matter(self, name, icon, said, cwd=None, words="Finish the catalog"):
        seq = self.put("session.requested", name, session_id=f"s-{name}", cwd=cwd or self.shop, icon=icon, task=words, deliver=True, in_feed=True,
                       words=True, **OWNER)
        self.put("session.started", name, session_id=f"s-{name}", source="startup")
        self.put("turn.started", name, marker=f"m{seq}")
        self.put("session.said", name, text=said)
        at = self.put("turn.result", name, text=said)
        self.put("turn.stopped", name)
        return at

    def offer(self, kind="direction", session="shop-site", folder=None):
        self.id = self.put("teach.offered", session, kind=kind, session=session, folder=folder or self.shop, at=self.at, **CORE)

    def back(self, session="shop-site"):
        self.matter("photos", "\U0001f58c", "Done: 48 photos are in `photos/small`, the pages with them open faster.")
        self.now += DAY
        self.at = self.matter(session, "\U0001f52c", "The catalog is ready: goods stand three in a row, the filter by size works on a phone too.\n\n"
                                                     "I have not begun the delivery page: you have not decided what delivery out of town costs.")

    def open(self, *steps, size=(1300, 900), look="core:clean", at="#/", **local):
        return self.page({"size": list(size)}, {"go": "about:blank"}, {"local": {"hub.theme": json.dumps({"id": look}), "hub.lang": LANG, **local}},
                         {"go": f"http://127.0.0.1:{self.port}/{at}"}, *steps)

    def shot(self, name):
        return [{"sleep": 900}, {"shot": os.path.join(SHOTS, name + ".png")}] if SHOTS else []

    @staticmethod
    def until(js, ms=8000):
        return {"until": js, "ms": ms}

    @staticmethod
    def text(css=LINE):
        return {"eval": f"(document.querySelector({css!r}) || {{}}).innerText || ''"}

    def says(self, words):
        return self.until(f"(document.querySelector({LINE!r})?.innerText || '').includes({words!r})")

    def fact(self, kind):
        return [e for e in self.spooled_until(lambda ev: any(e["type"] == kind for e in ev), 8) if e["type"] == kind][-1]


class Line(Teach):
    def test_from_the_offer_to_the_direction(self):
        self.back()
        self.offer()
        got = self.open(self.says("Keep going with shop-site?"), {"sleep": 500},
                        {"eval": f"[document.querySelectorAll({LINE!r}).length, document.querySelector({LINE!r}).previousElementSibling.innerText.includes('The catalog is ready'), "
                                 f"(document.querySelector({LINE!r}).__same = 1), Math.abs(document.querySelector({LINE!r} + ' .teach-say').getBoundingClientRect().left - "
                                 f"document.querySelector({LINE!r}).previousElementSibling.querySelector('.md').getBoundingClientRect().left) < 1.5]"},
                        *self.shot("offer"), {"mclick": LINE + " .btn:not(.linkbtn)"}, self.says("Setting up"),
                        {"eval": f"document.querySelector({LINE!r} + ' .btn').getAttribute('aria-disabled')"}, *self.shot("wait"))
        self.assertTrue(got[4]["until"])
        self.assertEqual(got[6]["eval"], [1, True, 1, True])
        rest = got[7 + len(self.shot("offer")):]
        self.assertEqual((rest[1]["until"], rest[2]["eval"]), (True, "true"))
        self.assertEqual(self.fact("teach.shown")["data"]["id"], self.id)
        yes = self.fact("task.backlog")["data"]
        self.assertEqual({k: yes[k] for k in ("slug", "session", "name", "teach", "owner")},
                         {"slug": "shop-site", "session": "shop-site", "name": "shop-site", "teach": self.id, "owner": True})
        self.put("task.backlog", None, **{k: v for k, v in yes.items() if k != "req"})
        self.put("teach.made", "shop-site", id=self.id, **CORE)
        got = self.page(self.says("shop-site is now in Directions"), {"eval": f"document.querySelector({LINE!r}).__same"}, *self.shot("made"),
                        {"sleep": 500}, {"mclick": LINE + " .btn"}, self.until("location.hash === '#/s/shop-site'"))
        self.assertEqual((got[0]["until"], got[1]["eval"], got[-1]["until"]), (True, 1, True))

    def test_not_needed_and_undo(self):
        self.back()
        self.offer()
        self.open(self.says("Keep going"), {"sleep": 500}, {"mclick": LINE + " .linkbtn"})
        self.fact("teach.dismissed")
        self.put("teach.dismissed", None, id=self.id, **OWNER)
        self.page(self.says("I won't offer this for shop-site again."), *self.shot("declined"), {"sleep": 500}, {"mclick": LINE + " .btn"})
        self.fact("teach.restored")
        self.put("teach.restored", None, id=self.id, **OWNER)
        self.assertTrue(self.page(self.says("Keep going"))[0]["until"])

    def test_a_second_press_of_a_double_click_is_not_taken(self):
        self.back()
        self.offer()
        got = self.open(self.says("Keep going"), {"sleep": 500}, {"eval": f"document.querySelector({LINE!r} + ' .linkbtn').click()"})
        self.fact("teach.dismissed")
        self.put("teach.dismissed", None, id=self.id, **OWNER)
        got = self.page({"eval": f"(async () => {{ for (let i = 0; i < 400; i++) {{ const b = document.querySelector({LINE!r} + ' .btn'); "
                                 "if (b?.textContent === 'Undo') { b.click(); window.__early = 1; return; } await new Promise((r) => setTimeout(r, 10)); } })(); 1"},
                        self.until("window.__early === 1"), {"sleep": 700})
        self.assertTrue(got[1]["until"])
        self.assertEqual([e for e in self.spooled() if e["type"] == "teach.restored"], [])

    def test_the_folder_is_gone(self):
        self.back()
        self.offer()
        self.open(self.says("Keep going"))
        platforms.current.rmtree(self.shop)
        got = self.page({"sleep": 500}, {"mclick": LINE + " .btn:not(.linkbtn)"}, self.says("the folder shop-site is no longer in its place"), self.text(), *self.shot("folder"))
        self.assertTrue(got[2]["until"])
        self.assertEqual(got[3]["eval"].split("\n")[-2:], ["Try again", "Not needed"])

    def test_it_does_not_come_over_what_is_being_typed(self):
        self.back()
        self.open(self.until("!!document.querySelector('#msg')"), {"mclick": "#msg"}, {"typed": "And the prices"})
        self.offer()
        self.put("owner.seen", "hub", seq=1, **OWNER)
        got = self.page({"sleep": 1500}, self.text(), {"eval": "const m = document.querySelector('#msg'); m.value = ''; m.dispatchEvent(new Event('input', {bubbles: true})); 1"})
        self.assertEqual(got[1]["eval"], "")
        self.put("owner.seen", "hub", seq=2, **OWNER)
        got = self.page(self.says("Keep going"), {"mclick": "#msg"}, {"typed": "Later"})
        self.assertTrue(got[0]["until"])
        self.put("owner.seen", "hub", seq=3, **OWNER)
        self.assertIn("Keep going", self.page({"sleep": 1200}, self.text())[1]["eval"])   # shown already: typing does not take it away

    def test_a_specialist_and_another_name(self):
        reviews = os.path.join(self.state, "work", "reviews")
        for name in ("reviews", "reviews-2", "reviews-3"):
            self.at = self.matter(name, "\U0001f9ed", "Replies to 5 reviews are ready: polite and with no discounts, as you asked.", cwd=reviews, words="Answer the new reviews")
        # the direction is settled there: a refusal in its time is the fold's matter (tests/test_teach.py)
        got = self.open(self.until("!!document.querySelector('.row.out')"))
        self.web.tail.reader.state["teach"]["folders"][reviews]["no"] = ["direction"]
        self.offer("specialist", "reviews-3", reviews)
        got = self.page(self.says("Third job in reviews this week."), self.text(), *self.shot("specialist"))
        self.assertTrue(got[0]["until"])
        self.assertEqual(got[1]["eval"].split("\n")[-2:], ["Make me a specialist", "Not needed"])

    def test_on_a_phone_it_fits_and_its_buttons_are_for_a_finger(self):
        self.back()
        self.offer()
        got = self.open(self.says("Keep going"), {"sleep": 400}, {"eval": WIDE},
                        {"eval": f"[...document.querySelectorAll({LINE!r} + ' .btn')].map((b) => Math.round(b.getBoundingClientRect().height))"}, *self.shot("offer-390"),
                        size=(390, 844))
        self.assertEqual((got[6]["eval"], got[7]["eval"]), ("", [44, 44]))

    def test_in_classic(self):
        self.back()
        self.offer()
        got = self.open(self.says("Keep going"), {"sleep": 400}, {"eval": WIDE}, *self.shot("offer-classic"), look="core:classic")
        self.assertEqual((got[4]["until"], got[6]["eval"]), (True, ""))


class How(Teach):
    HEADS = "[...document.querySelectorAll('.how section h2')].map((h) => h.textContent)"

    def test_the_page_and_the_way_to_it(self):
        self.back()
        got = self.open(self.until("!!document.querySelector('#navmenu')"), {"mclick": "#navmenu"}, {"sleep": 300}, *self.shot("menu"),
                        {"eval": "const all = [...document.querySelectorAll('#nav-extra .srow.nav')], b = all.at(-1); b.click(); b.textContent"},
                        self.until("document.querySelectorAll('.how section').length >= 4"), {"sleep": 600}, {"eval": self.HEADS}, {"eval": WIDE},
                        {"eval": "[document.querySelector('main .head h2').textContent, document.querySelectorAll('.how .pic[aria-hidden=true] .first-face').length, "
                                 "document.querySelector('.how .calm')?.textContent, !!document.querySelector('.how .how-card[inert]'), "
                                 "[...document.querySelectorAll('.how img')].every((i) => i.naturalWidth > 0)]"}, *self.shot("how-1300"))
        at = 7 + len(self.shot("menu"))
        self.assertEqual(got[at]["eval"], "How to work with Hub")
        self.assertTrue(got[at + 1]["until"])
        self.assertEqual(got[at + 3]["eval"], ["Hand it over and get on with your day", "Decide only what waits for you", "A direction runs one project",
                                               "A specialist takes what repeats"])
        self.assertEqual(got[at + 4]["eval"], "")
        self.assertEqual(got[at + 5]["eval"], ["How to work with Hub", 5, "Nothing is waiting for you now.", True, True])

    def test_its_button_puts_words_into_the_field_once_and_keeps_what_is_typed(self):
        self.back()
        press = {"eval": "document.querySelector('#how-direction .btn').click(); 1"}
        there = self.until("document.activeElement?.id === 'msg'")
        value = {"eval": "[document.querySelector('#msg').value, document.querySelector('#msg').selectionStart]"}
        got = self.open(self.until("!!document.querySelector('#how-direction .btn')"), press, there, {"sleep": 200}, value,
                        {"eval": "location.hash = '#/how'; 1"}, self.until("!!document.querySelector('#how-direction .btn')"), press, there, {"sleep": 200}, value, at="#/how")
        words = "Start a direction for this project: "
        self.assertEqual((got[8]["eval"], got[14]["eval"]), ([words, len(words)], [words, len(words)]))

    def test_a_question_waits(self):
        self.back()
        self.put("permission.requested", "shop-site", request_id="r1", tool="AskUserQuestion", interactive=True,
                 input={"questions": [{"question": "How do we deliver out of town?", "options": [{"label": "By courier"}, {"label": "By post"}]}]})
        got = self.open(self.until("!!document.querySelector('#how-ask .btn')"), {"eval": "document.querySelector('#how-ask .btn').click(); 1"},
                        self.until("location.hash.startsWith('#/s/shop-site')"), at="#/how")
        self.assertEqual((got[4]["until"], got[6]["until"]), (True, True))

    def test_on_a_phone(self):
        self.back()
        got = self.open(self.until("document.querySelectorAll('.how section').length >= 4"), {"sleep": 600}, {"eval": WIDE},
                        {"eval": "[...document.querySelectorAll('.how .say > .btn')].every((b) => b.getBoundingClientRect().height >= 44)"},
                        {"eval": "[getComputedStyle(document.querySelector('.how section')).gridTemplateColumns.split(' ').length]"}, *self.shot("how-390"),
                        {"mclick": "main .head .back"}, self.until("location.hash === '#/sessions'"), size=(390, 844), at="#/how")
        self.assertEqual((got[6]["eval"], got[7]["eval"], got[8]["eval"], got[-1]["until"]), ("", True, [1], True))

    def test_the_first_screen_has_the_quiet_link(self):
        got = self.open(self.until("!!document.querySelector('.first-start .how-link')"), *self.shot("first"), {"mclick": ".first-start .how-link"},
                        self.until("location.hash === '#/how'"))
        self.assertEqual((got[4]["until"], got[-1]["until"]), (True, True))


if __name__ == "__main__":
    unittest.main()

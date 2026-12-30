"""The site demo (spec d3646897, tools/site_demo.py): the hub's page on a recording of the real core, played in a browser
from a folder of plain files. Built once from this tree, served as a static host would, walked in headless Chrome:

- the page draws the recorded hub and asks nothing of any server: no request leaves the folder, none reaches /api/,
  the CSP of index.html is never violated, no JS error;
- the first screen of the stage, with no click, on a wide screen and a phone, in English and Russian: Nora's hub with
  the copy from Theo's hub and her card, the report with its table and diagram, the executors; no tour over it, the
  install link in its corner, nothing wider than the screen; Theo's phone only on the wide screen;
- every answer to the card plays its own recorded branch (what the agents did after that answer), Theo's answer on his
  phone lands at Nora's — tapped by the visitor, or by itself on a phone;
- the visitor's own text is refused in the demo's words, not swallowed — after the story's own voice message too;
- a task by voice and a restart from the link in the feed: the voice message is in docs's feed once;
- a file's link opens Nora's "Files" on an address of its own: the invented folders, a comment thread, a picture — all
  from the recording, nothing on the network;
- every place a visitor clicks (each row of the list, ☰, Settings, Flow, "More", the other hub's page — on Nora's hub and
  on Theo's phone) shows something: no "Loading…" left, no empty feed, every request answered from the recording; the
  other hub's page is the thread of the two hubs;
- the demo is light only; the folder carries posters of the first frame (wide, phone);
- the account pool is nowhere: not in the pack, not on the page (the owner keeps it out of the demo).

A change to the page that the demo does not survive (a request the recording has no answer for, a selector of the
story) turns this red before it reaches the site."""
import tests  # noqa: F401 — keeps the machine's settings out
import http.client
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import platforms
from modules.testchrome import chrome as testchrome
from tests.fakes import stands
from tools import site_demo
from tools.sitedemo import clean, record, scenes

READY = bool(testchrome.find()) and bool(shutil.which("node"))
# the two hubs talk over the bus: its library is found where it is kept (never downloaded); none — the test is skipped
from tools.sitedemo import link  # noqa: E402
LIB = link.pylib()
# how long a step may wait for the page: a scene plays for a few seconds, a loaded machine stretches it (HUB_TEST_SLOW)
WAIT = int(30000 * max(1.0, float(os.environ.get("HUB_TEST_SLOW") or 1)))

# what the page did to the outside, read on the page itself: resources of other origins, anything that went to /api/ on
# the network (the player answers those without one), CSP violations (collected from the first script on, see INIT)
OUTSIDE = ("JSON.stringify({outside: performance.getEntriesByType('resource').map((e) => e.name)"
           ".filter((u) => !u.startsWith(location.origin)), api: performance.getEntriesByType('resource')"
           ".map((e) => e.name).filter((u) => u.includes('/api/')), csp: window.__csp || []})")
# the same for "Files": its server's own addresses (/api, /raw, /open) never on the network, and what its player answered
FILES_OUTSIDE = ("JSON.stringify({outside: performance.getEntriesByType('resource').map((e) => e.name)"
                 ".filter((u) => !u.startsWith(location.origin)), server: performance.getEntriesByType('resource')"
                 ".map((e) => new URL(e.name).pathname).filter((p) => /^\\/(api\\/|raw|open)/.test(p)), "
                 "csp: window.__csp || [], log: window.__demoFilesLog || []})")
# the windows of the stage: Nora's hub, Theo's phone
NORA = "document.getElementById('nora').contentWindow"
THEO = "document.getElementById('theo').contentWindow"
# what sticks out of the window on the right (the reason of a page wider than the screen)
WIDER = ("JSON.stringify([innerWidth, [...document.querySelectorAll('body *')].filter((e) => e.getBoundingClientRect()"
         ".right > innerWidth + 1).map((e) => `${e.tagName}#${e.id}.${e.className} ${Math.round(e.getBoundingClientRect()"
         ".right)} ${e.getAttribute('style') || ''}`).slice(0, 6)])")
INIT = ("window.__csp = []; document.addEventListener('securitypolicyviolation', "
        "(e) => window.__csp.push(e.violatedDirective + ' ' + e.blockedURI))")
# a walk over every place of a hub's page a visitor may click, on that page (a window of the stage, __WHERE__: run from
# the stage, its CSP has no eval): each row of the list (sessions, executors, specialists, linked hubs, the items of ☰),
# the extra addresses, then "More" of a feed and ☰ themselves. A place is bad when after a while it still says
# "Loading…" or "Could not load", shows the demo's refusal (the visitor asked nothing), shows an empty feed, or a
# request of it had no recorded answer. -> <window>.__walk
WALK = """((win) => {
  const document = win.document, location = win.location, __demo = win.__demo, KeyboardEvent = win.KeyboardEvent;
  const W = window.__walk = { done: false, rows: [] };   // the stage's: the hub's window may load anew
  const M = win.__demoPack.i18n.messages, sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  // the page's own words for "still loading" and "could not load" (up to a placeholder: long enough to be only that)
  const pick = (re, least) => Object.entries(M).filter(([k]) => re.test(k)).map(([, v]) => String(v).split("{")[0].trim())
    .filter((v) => v.length >= least);
  const waiting = pick(/[._]loading$/, 5), failed = [...pick(/load_failed$|[._]failed$/, 14), M["web.main.feed_empty"]];
  const main = () => (document.querySelector("main") || document.body).innerText.trim();
  // a node on the screen that says only "Loading…" (not the words quoted in a text, as "What is new" quotes the changes)
  const loading = () => [...(document.querySelector("main") || document.body).querySelectorAll("*")].some((n) =>
    !n.children.length && n.checkVisibility() && waiting.some((w) => n.textContent.trim().startsWith(w)));   // a closed <details> holds it unseen
  // a drawing is content too (Flow is a canvas with a few words over it)
  const drawn = () => [...document.querySelectorAll("canvas")].some((c) => c.offsetParent && c.width * c.height > 40000);
  const look = async (place, home) => {
    const n0 = __demo.log.length;
    let text = "", stuck = true;
    for (let t = 0; t < 9000 && stuck; t += 250) {
      await sleep(250);
      text = main();
      stuck = t < 1500 || loading();
    }
    const bad = [...(stuck ? ["still loading"] : []), ...(text.includes(__demo.refusal) ? ["the demo's refusal"] : []),
      ...failed.filter((f) => f && text.includes(f)).map((f) => "says: " + f), ...(text.length < 40 && !drawn() ? ["empty"] : []),
      ...__demo.log.slice(n0).filter((r) => r[2] >= 400).map((r) => r.join(" "))];
    W.rows.push({ place, bad, text: text.slice(0, 90).replace(/\\n+/g, " | ") });
    if (home) { location.hash = home; await sleep(500); }
  };
  (async () => {
    try {
      const home = location.hash;
      // a row by its place in the list (its text moves: "working, 29 s"), named by its first words
      const name = (r) => (r.querySelector(".nm") || r).textContent.replace(/\\s+/g, " ").trim().slice(0, 40);
      // a link out of the page (the app's own "Hubs": hub-app:) is the app's, not the page's
      const rows = () => [...document.querySelectorAll(".srow")].filter((r) => !/^[a-z-]+:/.test(r.getAttribute("href") || ""));
      const count = rows().length;
      for (let i = 0; i < count; i++) {
        const r = rows()[i];
        if (!r) { W.rows.push({ place: "row " + i, bad: ["gone from the list"], text: "" }); continue; }
        const n = name(r);
        r.click();
        await look("row " + n, home);
      }
      for (const h of __EXTRA__) { location.hash = h; await look(h, home); }
      location.hash = home;
      await sleep(800);
      const more = [...document.querySelectorAll("main button")].find((b) => b.innerText.trim() === M["web.menu.more"]);
      if (more) {
        more.click();
        await sleep(600);
        const items = [...document.querySelectorAll("[role=menu] [role^=menuitem]")].length;
        W.rows.push({ place: "More", bad: items ? [] : ["no menu"], text: items + " items" });
        document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      } else W.rows.push({ place: "More", bad: ["no button"], text: "" });
      const nav = document.getElementById("navmenu");
      if (nav) {
        nav.click();
        await sleep(600);
        const box = document.getElementById("nav-extra");
        W.rows.push({ place: "☰", bad: box && !box.hidden && box.children.length ? [] : ["no menu"],
          text: box ? box.innerText.slice(0, 90).replace(/\\n+/g, " | ") : "" });
        nav.click();
      }
    } catch (e) { W.error = String(e && e.stack || e); }
    W.done = true;
  })();
  return 1;
})(__WHERE__)"""
# the places a visitor reaches by address or from Settings' own list (each hub's walk takes these after its rows)
PLACES = ["#/settings/about", "#/settings/general", "#/settings/accounts", "#/settings/secrets", "#/settings/hubs",
          "#/settings/modules", "#/settings/plugins", "#/settings/theme", "#/x/usage", "#/x/files", "#/schedule", "#/flow",
          "#/updates", "#/sessions"]


STARTED = time.time()


def recorded(out, shared, started=STARTED):
    """Build the demo into `out`. One that failed is told to the other chunks of the run by a note in the folder they share:
    they waited for it, and a recording of their own after that would pass the runner's limit as hung, the reason unseen.
    A process started after the note is the runner's retry: it records anew. An ordinary error in every case: on a
    SystemExit unittest ends with no result, and the runner then retries nothing."""
    note = os.path.join(shared, "site-demo.failed") if shared else None
    if note and os.path.exists(note):
        with open(note, encoding="utf-8") as f:
            failed = json.load(f)
        if failed["at"] >= started:
            raise RuntimeError(f"the demo was not recorded, in another chunk of this run: {failed['why']}")
    try:
        site_demo.build(out)
    except (Exception, SystemExit) as e:
        if note:
            with open(note, "w", encoding="utf-8") as f:
                json.dump({"at": time.time(), "why": f"{type(e).__name__}: {e}"}, f)
        raise RuntimeError(f"the demo was not recorded: {e}") from e


@unittest.skipUnless(READY, f"node and headless Chrome are needed; {testchrome.INSTALL}")
@unittest.skipUnless(LIB, "the bus of the demo's hubs needs cryptography >= 47: .pylib or HUB_TEST_PYLIB")
class SiteDemo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = cls.out = tempfile.mkdtemp(prefix="site-demo-test-")
        # recorded once for a run of tools/test.py: the class goes in several chunks, and each recorded the story anew
        stands.cached(["site-demo"], root, ["demo"], lambda: recorded(os.path.join(root, "demo"), stands.enabled()))
        cls.out = os.path.join(root, "demo")
        # the folder and its "Files" on the next port, as `site_demo.py serve` shows them
        cls.srv, cls.side = site_demo.servers(cls.out, 0)
        for s in (cls.srv, cls.side):
            threading.Thread(target=s.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}/"
        cls.files = f"http://127.0.0.1:{cls.side.server_address[1]}"
        cls.work = tempfile.mkdtemp(prefix="site-demo-chrome-")
        cls.browser = record.Browser(cls.work)

    @classmethod
    def tearDownClass(cls):
        cls.browser.stop()
        cls.srv.shutdown()
        cls.side.shutdown()
        platforms.current.rmtree(os.path.dirname(cls.out))
        platforms.current.rmtree(cls.work)

    window = None   # [w, h]: the window of the steps (cdp.mjs keeps a "size" only while one run of it lasts)

    def page(self, *steps):
        got = self.browser.steps(self.base, ([{"size": self.window}] if self.window else []) + list(steps))
        return got[1:] if self.window else got

    loads = 0

    @staticmethod
    def shows(words, ms=10000):
        """A step that waits for words anywhere on the page (cdp.mjs "wait" reads <main> only, not the session list)."""
        return {"until": f"document.body.innerText.includes({json.dumps(words)})", "ms": ms}

    def open(self, where, expect="Nora's hub"):
        """A fresh load of the demo (its own address, so the same hash is a new document, not a same-page jump)."""
        SiteDemo.loads += 1
        got = self.page({"eval": "window.__before = 1"},
                        {"go": f"/?load={self.loads}{where.lstrip('/')}", "look": None, "feed": None, "init": INIT},
                        {"until": "!window.__before", "ms": WAIT}, self.shows(expect, WAIT))
        self.assertTrue(got[-1]["until"], f"the demo did not draw {expect!r}")
        return got

    def quiet(self):
        got = json.loads(self.page({"eval": OUTSIDE})[0]["eval"])
        self.assertEqual(got, {"outside": [], "api": [], "csp": []})

    def test_the_page_draws_the_recorded_hub_and_asks_nothing_outside(self):
        # Nora's hub on its own feed: the report with a table and a drawn diagram, a link to the plan in "Files", the
        # copy from Theo's hub in the thread, her card; the executors in the list
        self.open("/#/s/hub", expect=scenes.QUESTION)
        # the link comes when the page's question about the paths of the words is answered, after the diagram
        got = self.page({"until": "!!document.querySelector('main .mermaid-box svg')", "ms": WAIT},
                        {"until": "[...document.querySelectorAll('main a[href]')].some((a) => "
                                  "a.textContent.includes('checkout-launch.md'))", "ms": WAIT},
                        {"eval": "JSON.stringify([!!document.querySelector('main table'), "
                                 "!!document.querySelector('main .row.hubth'), "
                                 "[...document.querySelectorAll('main a[href]')].some((a) => "
                                 "a.textContent.includes('checkout-launch.md') && a.href.startsWith("
                                 f"{json.dumps(self.files)})), document.body.innerText])"})
        self.assertTrue(got[0]["until"], "the report's diagram is not drawn")
        table, thread, plan, text = json.loads(got[-1]["eval"])
        self.assertEqual((table, thread, plan), (True, True, True))
        for words in ("Theo approved", "Checkout, in one breath", *[e[0] for e in scenes.EXECUTORS]):
            self.assertIn(words, text)
        self.quiet()
        self.assertEqual(self.page({"errors": 4000})[0]["errors"], [])

    def test_every_answer_to_the_card_plays_its_own_branch(self):
        said = {scenes.ANSWERS[0]: "puts the copy Theo approved on the checkout",
                scenes.ANSWERS[1]: "Asked Theo's studio for a shorter headline"}
        for label, words in said.items():
            with self.subTest(label):
                self.open("/#/s/hub", expect=scenes.QUESTION)
                self.page(*scenes.answer(label), self.shows(words, WAIT), {"gone": "waiting for your answer", "ms": WAIT})
                for other in set(said.values()) - {words}:
                    self.assertNotIn(other, self.page({"eval": "document.body.innerText"})[0]["eval"])
                self.quiet()

    def test_every_answer_to_apis_card_plays_its_own_branch(self):
        # the first frame's card (api asks before it migrates production): each answer its own recorded branch
        said = {scenes.API_ANSWERS[0]: "Done on production in 1.8 s", scenes.API_ANSWERS[1]: "Scheduled for 03:00",
                scenes.API_ANSWERS[2]: "Staging again"}
        for label, words in said.items():
            with self.subTest(label):
                self.open(scenes.OPENS[scenes.NORA], expect=scenes.API_QUESTION)
                got = self.page(*scenes.answer(label), self.shows(words, WAIT))
                self.assertTrue(got[-1]["until"], f"no branch of {label!r}")
                text = self.page({"eval": "document.body.innerText"})[0]["eval"]
                for other in set(said.values()) - {words}:
                    self.assertNotIn(other, text)
                self.quiet()

    def test_no_company_or_tailnet_address_in_the_folder(self):
        # a company build's own servers (its embed's addresses the open tree never names) and a tailnet's addresses
        # stop the build (clean.check); the folder as built carries none of them, "Files" included
        self.assertTrue(clean.check("see https://hub-connect.corp-sample.net/x", domains={"corp-sample.net"}))
        tailnet = ".".join(map(str, (100, 101, 2, 3)))   # an address of RFC 6598, as a tailnet gives its machines
        self.assertTrue(clean.addresses(f"open http://{tailnet}:8799/try/", set()))
        self.assertEqual(clean.addresses("the docs at https://connect.example.com, 203.0.113.7", {"corp-sample.net"}),
                         [])
        domains = clean.company_domains()
        for top, _, names in os.walk(self.out):
            for name in names:
                if name.endswith((".js", ".html", ".json", ".css")):
                    with open(os.path.join(top, name), encoding="utf-8", errors="ignore") as f:
                        self.assertEqual(clean.addresses(f.read(), domains), [], os.path.join(top, name))

    def own_text(self, where="", words="hello there"):
        """Steps of the visitor's own words in the open session's field, sent by Enter (in a frame of the stage: where)."""
        w = f"{where}." if where else ""
        return [{"until": f"!!{w}document.querySelector('main .composer textarea')", "ms": WAIT},
                {"eval": f"(() => {{ const t = {w}document.querySelector('main .composer textarea'); t.focus(); "
                         f"t.value = {json.dumps(words)}; t.dispatchEvent(new Event('input', {{bubbles: true}})); "
                         "t.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); return 1; })()"}]

    def test_the_visitors_own_words_go_in_as_sent_and_the_hub_answers_in_the_script(self):
        # the approved state "Own message": the words in the chat as sent, the hub's answer in the demo's words with a
        # link to install Hub, nothing red; a chat with a recorded next message offers it as a chip, one without — none
        reply = "This demo follows a script"
        state = ("JSON.stringify([document.querySelector('main').innerText, "
                 "[...document.querySelectorAll('main a[href]')].map((a) => a.href), "
                 "document.getElementById('demo-next')?.textContent ?? null, "
                 "[...document.querySelectorAll('main .composer .err, main .composer [role=alert]')].map((n) => n.innerText)"
                 ".filter(Boolean), document.activeElement?.tagName ?? null])")
        self.open("/#/s/docs")
        got = self.page(*self.own_text(), self.shows(reply), {"sleep": 800}, {"eval": state})
        self.assertTrue(got[-3]["until"], "the hub did not answer the visitor's own words")
        feed, links, chip, errors, focused = json.loads(got[-1]["eval"])
        self.assertIn("hello there", feed)
        self.assertNotIn("This is a demo", feed)
        # the hub's answer signed as in its own chat; the field lets go after it (a phone's field keeps its second row
        # while focused: the chat would jump); the path in the owner's comment is plain text, no backticks
        self.assertIn("Hub just now", feed)
        self.assertNotIn("Hub, just now", feed)
        self.assertNotEqual(focused, "TEXTAREA")
        self.assertNotIn("`", feed)
        # docs has no open card: the answer points to Files and the other chats
        self.assertIn("Open Files, or answer a card in another chat", feed)
        # the owner's comment on the plan as the owner wrote it, without the core's words to the session under it
        self.assertIn(scenes.FILES[scenes.NORA]["comment"]["text"], feed)
        for tail in clean.TAILS:
            self.assertNotIn(tail.split(":")[0].strip(), feed)
        self.assertNotIn("Do not start work wider than this file", feed)
        self.assertIn("https://github.com/icons8/hub#quick-start", links)
        self.assertIsNone(chip, "docs has no recorded message to offer")
        self.assertEqual(errors, [])
        self.quiet()
        # the Hub's chat: its recorded next message (the changelog) as a chip; a tap plays that scene as recorded
        self.open("/#/s/hub")
        got = self.page(*self.own_text(), self.shows(reply),
                        {"until": "!!document.getElementById('demo-next')", "ms": WAIT}, {"eval": state},
                        {"eval": "document.getElementById('demo-next').click(), 1"},
                        {"until": "__demo.past('voice') && !__demo.playing", "ms": WAIT},
                        {"eval": "JSON.stringify([!!document.getElementById('demo-next'), "
                                 "__demo.log.filter((r) => r[1] === '/api/send').map((r) => r[2])])"})
        self.assertEqual(json.loads(got[-4]["eval"])[2], scenes.VOICE_TEXT)
        self.assertIn("Answer the card below, or open Files", json.loads(got[-4]["eval"])[0])   # its card is open
        self.assertTrue(got[-2]["until"], "the chip did not play the Hub's recorded next message")
        self.assertEqual(json.loads(got[-1]["eval"]), [False, [202, 202]])
        self.quiet()

    def stage(self, query="", init=""):
        """A fresh load of the stage (/try/) with its hubs' windows ready (on a phone Nora's only: Theo's hub comes
        when the story needs it)."""
        SiteDemo.loads += 1
        # the mark on the page before: "go" returns before the next page is there (cdp.mjs)
        got = self.page({"eval": "window.__before = 1"},
                        {"go": f"/try/?load={self.loads}{query}", "look": None, "feed": None, "init": init},
                        {"until": f"!window.__before && !!window.__stage && !!{NORA}.__demo && "
                                  f"(innerWidth < 1100 || !!{THEO}.__demo)", "ms": WAIT},
                        # wide: api's chat with its card; a phone: her list (the card is in api's row); then the
                        # stage's "ready" (the pictures in sight decoded: the landing drops its poster on it)
                        {"until": f"{NORA}.document.body.innerText.includes(innerWidth < 1100 ? "
                                  f"{json.dumps(scenes.DIRECTIONS[0][0])} : {json.dumps(scenes.API_QUESTION)}) && "
                                  "document.documentElement.dataset.ready === '1'", "ms": WAIT},
                        {"sleep": 1500})
        self.assertTrue(got[-2]["until"], "Nora's hub did not show api's card (on a phone: her list), or the stage "
                                          "did not say it is ready")

    def nora_shows(self, words):
        return {"until": f"{NORA}.document.body.innerText.includes({json.dumps(words)})", "ms": WAIT}

    def nora_answers(self, label):
        """The visitor's tap on an answer of Nora's card, in her window."""
        return {"eval": f"[...{NORA}.document.querySelectorAll('form.ask-card label.opt')].find((o) => "
                        f"o.innerText.trim().startsWith({json.dumps(label)})).click(), 1"}

    def test_the_first_screen_on_a_wide_screen_and_a_phone_in_both_languages(self):
        # no click: Nora's hub with the copy from Theo's hub and her card, the report; no tour over it, the install link
        # in the corner, nothing wider than the screen; Theo's phone beside it only on the wide screen
        for width, height in ((1440, 900), (390, 844)):
            for lang in ("en", "ru"):
                with self.subTest(width=width, lang=lang):
                    self.window = [width, height]
                    self.addCleanup(setattr, self, "window", None)
                    self.stage(f"&lang={lang}")
                    # the window was the browser's own between two runs of cdp.mjs: the stage lays out anew first
                    got = self.page({"sleep": 1000},
                                    {"eval": "JSON.stringify([document.documentElement.scrollHeight, "
                                             "document.documentElement.scrollWidth, "
                                             "document.getElementById('install').href, "
                                             "!!document.querySelector('#tip, #veil, #end, #skip, #next'), "
                                             "getComputedStyle(document.getElementById('win-theo')).display, "
                                             f"{NORA}.document.body.innerText, "
                                             f"{NORA}.document.documentElement.className, "
                                             f"{NORA}.document.documentElement.lang, "
                                             "document.querySelector('#screen-nora .island').checkVisibility(), "
                                             "document.querySelector('#screen-theo .pt').textContent])"},
                                    {"eval": WIDER})
                    tall, scroll, install, tour, theo, feed, look, page_lang, island, pill = json.loads(got[1]["eval"])
                    self.assertLessEqual(scroll, width, got[2]["eval"])
                    self.assertLessEqual(tall, height, "the stage scrolls: the windows do not fit the screen")
                    self.assertEqual(install, "https://github.com/icons8/hub#quick-start")
                    self.assertFalse(tour, "the tour's elements are still on the stage")
                    self.assertEqual(theo == "none", width < 1100, theo)
                    self.assertIn("th-clean", look)
                    self.assertNotIn("th-clean-dark", look, "the demo is light only")
                    self.assertEqual(page_lang, lang)
                    # wide: her hub's chat with the card, Theo's phone captioned in its status bar; a phone: her list
                    # (her specialists and directions) under an iPhone's status bar with the camera's island
                    self.assertEqual(island, width < 1100, "the camera's island: only on the whole screen of a phone")
                    # the list as the landing's frame has it: the owner's four specialists and all three directions,
                    # not the hub's own agents; the limits line under it
                    lines = feed.split("\n")
                    for words in ("api", "web", "infra", "docs", *[d[0] for d in scenes.DIRECTIONS]):
                        self.assertIn(words, lines)
                    for name in ("hub-dev", "agent-dev", "Liaison", "Hub Developer", "Agent Developer"):
                        self.assertNotIn(name, lines)
                    for share in ("42%", "28%"):
                        self.assertIn(share, feed)
                    if width < 1100:   # the Hub app's look: "Hub ▾" and ☰ at the top
                        self.assertIn("app-switch", look)
                        continue
                    self.assertTrue(pill, "Theo's phone has no caption")
                    for words in (scenes.API_QUESTION, "not the bottleneck", *scenes.API_ANSWERS):
                        self.assertIn(words, feed)
                    # every head in the feed is drawn: a byline's head of a specialist is its own background-image,
                    # the demo's gradient under it (faces.css) must not wipe it
                    empty = self.page({"eval": f"JSON.stringify([...{NORA}.document.querySelectorAll('.row .byline .av')]"
                                               ".filter((a) => (a.getAttribute('style') || '').includes('/static/clean/a/') "
                                               f"&& !{NORA}.getComputedStyle(a).backgroundImage.includes('/static/clean/a/'))"
                                               ".map((a) => a.parentElement.textContent))"})
                    self.assertEqual(json.loads(empty[0]["eval"]), [], "a head in the feed is an empty plate")
                    # the times shown do not grow old while the page stays open: the frame's clock 10 min on, the
                    # page's own refresh of its times (every 30 s), and every time on the screen says what it said
                    times = (f"JSON.stringify([...{NORA}.document.querySelectorAll('.ago[data-ts]')].map((n) => n.textContent)"
                             f".concat([...{NORA}.document.querySelectorAll('#list .srow[data-clean-ago]')]"
                             ".map((r) => r.dataset.cleanAgo)))")
                    later = self.page({"eval": times},
                                      {"eval": f"(({NORA}).Date.now = ((n) => () => n() + 600000)({NORA}.Date.now), 1)"},
                                      {"sleep": 32000}, {"eval": times})
                    self.assertTrue(json.loads(later[0]["eval"]), "no times on the first screen")
                    self.assertEqual(later[0]["eval"], later[3]["eval"], "the times on the screen grew old")

    def test_a_shorter_headline_goes_to_theos_phone_and_his_answer_lands_at_noras(self):
        # Nora asks for a shorter headline: Theo's phone gets the card, the visitor taps his other answer there; his
        # hub plays that branch, Nora's hub its own of it
        self.window = [1440, 900]
        self.addCleanup(setattr, self, "window", None)
        self.stage()
        self.page({"eval": f"{NORA}.location.hash = '#/s/hub', 1"}, self.nora_shows(scenes.QUESTION))
        got = self.page(self.nora_answers(scenes.ANSWERS[1]),
                        {"until": f"!!{THEO}.document.querySelector('form.ask-card label.opt')", "ms": WAIT},
                        {"eval": f"{THEO}.document.body.innerText.includes({json.dumps(scenes.THEO_QUESTION)})"},
                        {"eval": f"[...{THEO}.document.querySelectorAll('form.ask-card label.opt')].find((o) => "
                                 f"o.innerText.trim().startsWith({json.dumps(scenes.THEO_ANSWERS[1])})).click(), 1"},
                        {"until": f"{NORA}.__demo.past('theo-card') && !{NORA}.__demo.playing", "ms": WAIT},
                        self.nora_shows("Theo answered with"))
        self.assertTrue(got[1]["until"], "Theo's phone did not get the card")
        self.assertTrue(got[2]["eval"], "Theo's card is not the shorter headline's")
        self.assertTrue(got[-1]["until"], "Nora's hub did not get Theo's answer")
        feed = self.page({"eval": f"{NORA}.document.querySelector('main').innerText"})[0]["eval"]
        self.assertNotIn("One tap to yours", feed)
        self.assertEqual(json.loads(self.page({"eval": f"JSON.stringify([{NORA}.__demo.choice('theo-card'), "
                                                       f"{THEO}.__demo.choice('theo-card')])"})[0]["eval"]),
                         [scenes.THEO_ANSWERS[1]] * 2)

    def test_a_card_answered_while_another_scene_plays_waits_for_it(self):
        # a card answered before the scene on screen ends (Nora answers api's card, then at once the Hub's while api
        # still works; Theo's card may come in the middle of its scene the same way): the answer waits for that scene's
        # end and plays its own branch — never "Answer not sent"
        self.window = [1440, 900]
        self.addCleanup(setattr, self, "window", None)
        self.stage()
        got = self.page({"eval": f"{NORA}.location.hash = '#/s/api', 1"}, self.nora_shows(scenes.API_QUESTION),
                        self.nora_answers(scenes.API_ANSWERS[0]),
                        {"until": f"{NORA}.__demo.playing === 'api-card'", "ms": WAIT},
                        {"eval": f"{NORA}.location.hash = '#/s/hub', 1"},
                        {"until": f"[...{NORA}.document.querySelectorAll('form.ask-card label.opt')].some((o) => o.checkVisibility())",
                         "ms": WAIT},
                        {"eval": f"{NORA}.__demo.playing"},
                        self.nora_answers(scenes.ANSWERS[0]),
                        {"until": f"{NORA}.__demo.past('card') && !{NORA}.__demo.playing", "ms": WAIT},
                        {"eval": f"JSON.stringify([{NORA}.document.body.innerText.includes('Answer not sent'), "
                                 f"{NORA}.__demo.log.filter((r) => r[1] === '/api/answer').map((r) => r[2]), "
                                 f"{NORA}.__demo.choice('card')])"})
        self.assertFalse([g for g in got if g.get("until") is False], got)
        self.assertEqual(got[6]["eval"], "api-card", "api's scene ended before the Hub's card was answered")
        refused, codes, chosen = json.loads(got[-1]["eval"])
        self.assertFalse(refused)
        self.assertTrue(len(codes) == 2 and all(c < 400 for c in codes), codes)
        self.assertEqual(chosen, scenes.ANSWERS[0])

    def test_own_words_while_a_scene_starts_get_their_answer_under_them(self):
        # the visitor writes in api while Theo's answer is on its way to Nora's hub: her scene of it starts between the
        # words and the hub's answer (the player's clock moves to that scene's recording) — the answer still comes under
        # the words within a moment, and nothing is left "sending"
        self.window = [1440, 900]
        self.addCleanup(setattr, self, "window", None)
        self.stage()
        words = "Can you also check the search page?"
        after = f"({NORA}.document.querySelector('main')?.innerText || '').split({json.dumps(words)}).slice(1).join('')"
        # the moment is the stage's own: when Theo's answer reaches Nora's hub, the stage starts her scene — the words
        # go in right then, the scene a moment after them (as a visitor typing at that moment)
        hook = (f"(() => {{ const d = {NORA}.__demo, real = d.play; d.play = (...a) => {{ d.play = real; "
                f"const t = {NORA}.document.querySelector('main .composer textarea'); t.focus(); t.value = {json.dumps(words)}; "
                "t.dispatchEvent(new Event('input', {bubbles: true})); "
                "t.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); "
                "window.__hooked = a; setTimeout(() => real(...a), 300); return true; }; return 1; })()")
        got = self.page({"eval": f"{NORA}.location.hash = '#/s/api', 1"}, self.nora_shows(scenes.API_QUESTION),
                        self.nora_answers(scenes.API_ANSWERS[0]),
                        {"until": f"{NORA}.__demo.past('api-card') && !{NORA}.__demo.playing", "ms": WAIT},
                        {"eval": f"{NORA}.location.hash = '#/s/hub', 1"}, self.nora_shows(scenes.QUESTION),
                        self.nora_answers(scenes.ANSWERS[1]),
                        {"until": f"{NORA}.__demo.past('card') && !{NORA}.__demo.playing && "
                                  f"!!{THEO}.document.querySelector('form.ask-card label.opt')", "ms": WAIT})
        self.assertFalse([g for g in got if g.get("until") is False], got)
        got = self.page({"eval": f"{NORA}.location.hash = '#/s/api', 1"}, {"sleep": 1300}, {"eval": hook},
                        {"eval": f"[...{THEO}.document.querySelectorAll('form.ask-card label.opt')].find((o) => "
                                 f"o.innerText.startsWith({json.dumps(scenes.THEO_ANSWERS[0])})).click(), 1"},
                        {"until": f"{NORA}.__demo.playing === 'theo-card' && !!window.__hooked", "ms": WAIT},
                        {"until": f"{after}.includes('This demo follows')", "ms": 2500},
                        {"eval": f"!!{NORA}.document.querySelector('main .outgoing')"})
        self.assertTrue(got[-3]["until"], "Nora's scene did not start right after the words")
        self.assertTrue(got[-2]["until"], "no answer under the visitor's words while the scene plays")
        self.assertFalse(got[-1]["eval"], "the words still show as sending")

    def test_own_words_in_the_hubs_chat_while_and_after_the_chip_plays_get_their_answer(self):
        # the story played up to the chip (every card answered, Theo's by himself; own words in api, docs, web and the
        # Hub's chat), the chip pressed with the mouse and words written at once, while its scene plays; then words again
        # after it. Each gets the Hub's answer within a moment, nothing stays "sending", and the answer points the right
        # way: "below" while the restart link is still to come under it, "above" once it is there. (The scene starts
        # later than it did in the recording: the clock must not go back to it — the page holds its redraw for a pressed
        # button by that clock, and the words stayed "sending" for as long as the visitor had lingered)
        for width, height in ((1440, 900), (390, 844)):
            for branch in scenes.ANSWERS:
                with self.subTest(width=width, branch=branch):
                    self.chip_and_words(width, height, branch)

    def chip_and_words(self, width, height, branch):
        self.window = [width, height]
        self.addCleanup(setattr, self, "window", None)
        self.stage()
        got = self.page({"eval": f"{NORA}.location.hash = '#/s/api', 1"}, self.nora_shows(scenes.API_QUESTION),
                        self.nora_answers(scenes.API_ANSWERS[0]),
                        {"until": f"{NORA}.__demo.past('api-card') && !{NORA}.__demo.playing", "ms": WAIT},
                        {"eval": f"{NORA}.location.hash = '#/s/hub', 1"}, self.nora_shows(scenes.QUESTION),
                        self.nora_answers(branch),
                        {"until": f"{NORA}.__demo.past('card') && !{NORA}.__demo.playing", "ms": WAIT})
        if branch == scenes.ANSWERS[1]:   # Theo answers by himself (the stage taps his card in a few seconds)
            got += self.page({"until": f"{NORA}.__demo.past('theo-card') && !{NORA}.__demo.playing", "ms": 2 * WAIT})
        self.assertFalse([g for g in got if g.get("until") is False], got)
        for chat in ("api", "docs", "web", "hub"):
            self.reply_in(NORA, chat)
        link = f"{NORA}.document.querySelector('main a[href=\"{scenes.RESTART_LINK}\"]')"
        main = f"({NORA}.document.querySelector('main')?.innerText || '')"

        def words_now(words):
            return {"eval": f"(() => {{ const t = {NORA}.document.querySelector('main .composer textarea'); t.focus(); "
                            f"t.value = {json.dumps(words)}; t.dispatchEvent(new Event('input', {{bubbles: true}})); "
                            "t.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); return 1; })()"}

        def answered(words):
            return [{"until": f"{main}.split({json.dumps(words)}).slice(1).join('').includes('This demo follows') && "
                              f"!{NORA}.document.querySelector('main .outgoing')", "ms": 2000},
                    {"eval": f"JSON.stringify([!!{NORA}.document.querySelector('main .outgoing'), "
                             f"{main}.split({json.dumps(words)}).slice(1).join('').slice(0, 160)])"}]
        # the chip as a mouse presses it (the page holds its redraws while a button is down), the words right after
        during, after = f"Search page too ({width})?", f"And the footer ({width})?"
        press = (f"(() => {{ const w = {NORA}, c = w.document.getElementById('demo-next'), o = {{bubbles: true, "
                 "composed: true, pointerId: 1, isPrimary: true, button: 0}; c.dispatchEvent(new w.PointerEvent('pointerdown', o)); "
                 "c.dispatchEvent(new w.PointerEvent('pointerup', o)); c.click(); return 1; })()")
        # the visitor reads a while first: longer than the recording waited before the chip's words (9–17 s)
        got = self.page({"eval": f"{NORA}.location.hash = '#/s/hub', 1"},
                        {"until": f"!!{NORA}.document.getElementById('demo-next')", "ms": WAIT}, {"sleep": 20000},
                        {"eval": press},
                        words_now(during), {"until": f"{NORA}.__demo.playing === 'voice'", "ms": 2000}, *answered(during))
        self.assertTrue(got[1]["until"], "no chip in the Hub's chat")
        self.assertTrue(got[5]["until"], "the chip did not start its scene")
        self.assertTrue(got[-2]["until"], f"no answer to the words sent while the chip plays: {got[-1]['eval']}")
        got = self.page({"until": f"{NORA}.__demo.past('voice') && !{NORA}.__demo.playing && !!{link}", "ms": WAIT},
                        {"sleep": 1000}, words_now(after), *answered(after),
                        {"eval": f"(() => {{ const m = {main}, at = (w) => [...m.matchAll(new RegExp(w, 'g'))].map((x) => x.index); "
                                 "return JSON.stringify([at('restart this hub now'), at('next step below'), at('next step above')]); })()"})
        self.assertTrue(got[0]["until"], "the chip's scene did not end with its restart link")
        self.assertTrue(got[-3]["until"], f"no answer to the words sent after the chip's scene: {got[-2]['eval']}")
        self.assertIn("Tap its next step above", json.loads(got[-2]["eval"])[1])
        (restart,), below, above = json.loads(got[-1]["eval"])
        self.assertTrue(below and all(i < restart for i in below), (restart, below))
        self.assertTrue(above and all(i > restart for i in above), (restart, above))

    def test_own_words_while_the_hub_restarts_get_the_end_and_its_plate_keeps_clear_of_the_field(self):
        # the story played to its restart link, the link pressed and words written while the page says "Connecting to
        # the hub…": they wait only for the hub to be back (it is away 2.6 s), then the Hub's answer is the end of the
        # story — nothing is left below or anywhere. On a phone in the landing's dialog (its close button at the bottom
        # right) the plate stands over the field, clear of the field and of that button
        for width, height in ((1440, 900), (390, 844)):
            for branch in scenes.ANSWERS:
                with self.subTest(width=width, branch=branch):
                    self.restart_and_words(width, height, branch)

    def restart_and_words(self, width, height, branch):
        self.window = [width, height]
        self.addCleanup(setattr, self, "window", None)
        self.stage("&embed=1")
        got = self.page({"eval": f"{NORA}.location.hash = '#/s/api', 1"}, self.nora_shows(scenes.API_QUESTION),
                        self.nora_answers(scenes.API_ANSWERS[0]),
                        {"until": f"{NORA}.__demo.past('api-card') && !{NORA}.__demo.playing", "ms": WAIT},
                        {"eval": f"{NORA}.location.hash = '#/s/hub', 1"}, self.nora_shows(scenes.QUESTION),
                        self.nora_answers(branch),
                        {"until": f"{NORA}.__demo.past('card') && !{NORA}.__demo.playing", "ms": WAIT})
        if branch == scenes.ANSWERS[1]:   # Theo answers by himself (the stage taps his card in a few seconds)
            got += self.page({"until": f"{NORA}.__demo.past('theo-card') && !{NORA}.__demo.playing", "ms": 2 * WAIT})
        self.assertFalse([g for g in got if g.get("until") is False], got)
        for chat in ("api", "docs", "web", "hub"):
            self.reply_in(NORA, chat)
        link = f"{NORA}.document.querySelector('main a[href=\"{scenes.RESTART_LINK}\"]')"
        main = f"({NORA}.document.querySelector('main')?.innerText || '')"
        plate = f"{NORA}.document.querySelector('main > .banner.on[data-conn]')"
        words = f"Is it back ({width})?"
        after = f"{main}.split({json.dumps(words)}).slice(1).join('')"
        got = self.page({"eval": f"{NORA}.location.hash = '#/s/hub', 1"},
                        {"until": f"!!{NORA}.document.getElementById('demo-next')", "ms": WAIT},
                        {"eval": f"{NORA}.document.getElementById('demo-next').click(), 1"},
                        {"until": f"{NORA}.__demo.past('voice') && !{NORA}.__demo.playing && !!{link}", "ms": WAIT},
                        {"sleep": 1000}, {"eval": f"{link}.click(), 1"},
                        {"until": f"!!{plate}", "ms": 2000},
                        # where the plate is, on the stage's screen: the field, and the landing's close button over the
                        # dialog the stage fills (44 px, 16 from the right, 24 from the bottom: index.html .dm-x)
                        {"eval": f"(() => {{ const w = document.getElementById('nora').getBoundingClientRect(), "
                                 f"s = w.width / document.getElementById('nora').offsetWidth, on = (e) => {{ const r = "
                                 "e.getBoundingClientRect(); return [w.left + r.left * s, w.top + r.top * s, w.left + r.right * s, "
                                 f"w.top + r.bottom * s]; }}; return JSON.stringify([on({plate}), on({NORA}.document.querySelector("
                                 "'main form.composer:not(.ask-card form)')), [innerWidth - 60, innerHeight - 68, innerWidth - 16, "
                                 "innerHeight - 24]]); })()"},
                        {"eval": f"window.__sent = performance.now(); (() => {{ const t = {NORA}.document.querySelector("
                                 f"'main .composer textarea'); t.focus(); t.value = {json.dumps(words)}; "
                                 "t.dispatchEvent(new Event('input', {bubbles: true})); "
                                 "t.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); return 1; })()"},
                        {"until": f"{after}.includes('This demo follows') && !{NORA}.document.querySelector('main .outgoing')",
                         "ms": 4000},
                        {"eval": f"JSON.stringify([Math.round(performance.now() - window.__sent), "
                                 f"!!{NORA}.document.querySelector('main .outgoing'), {after}.slice(0, 200)])"})
        self.assertTrue(got[1]["until"], "no chip in the Hub's chat")
        self.assertTrue(got[3]["until"], "the chip's scene did not end with its restart link")
        self.assertTrue(got[6]["until"], "the restart did not say it is connecting")
        p, f, x = json.loads(got[7]["eval"])
        self.assertLessEqual(p[3], f[1] + 0.5, f"the plate lies over the field: {got[7]['eval']}")
        if width < 1100:   # only a phone has the dialog and its button
            self.assertTrue(p[2] <= x[0] or p[3] <= x[1], f"the close button lies over the plate: {got[7]['eval']}")
        # [ms since the words, still "sending", the feed after them]: the hub is back 2.6 s after the link, the words wait no
        # longer than that (they waited for the page's next try, seconds later)
        self.assertTrue(got[-2]["until"], f"no answer to the words sent while the hub restarts: {got[-1]['eval']}")
        self.assertIn("and it has played to the end", json.loads(got[-1]["eval"])[2])

    said = 0

    def reply_in(self, win, chat):
        """The visitor's own words in a chat of a stage's frame: the first line of the hub's answer to them."""
        SiteDemo.said += 1
        words = f"note {SiteDemo.said} for {chat}"
        after = f"({win}.document.querySelector('main')?.innerText || '').split({json.dumps(words)}).slice(1).join('')"
        got = self.page({"eval": f"{win}.location.hash = '#/s/{chat}', 1"}, {"sleep": 1200}, *self.own_text(win, words),
                        {"until": f"{after}.includes('This demo follows')", "ms": WAIT},
                        {"eval": f"(() => {{ const t = {after}, i = t.indexOf('This demo follows'); "
                                 "return t.slice(i, (t.indexOf('\\n', i) + 1 || t.length + 1) - 1); })()"})
        self.assertTrue(got[-2]["until"], f"no answer to own words in {chat}")
        return got[-1]["eval"]

    def test_after_the_story_the_answer_points_to_what_is_left(self):
        # every card answered (both branches, Theo's too), the visitor's own words in each chat: no answer names a card
        # that is not there — the story's next step (the chip in the Hub's chat) while it is left, then the end; Theo's
        # phone has no step of its own: the end. Nothing stays "Sending" on his phone; a reply from the other hub has no
        # gap before its comma
        nxt, here, end = ("Open Files, or take its next step in Hub's own chat.", "Tap its next step below, or open Files.",
                          "and it has played to the end. Open Files, or install Hub to run your own.")
        self.window = [1440, 900]
        self.addCleanup(setattr, self, "window", None)
        for branch in scenes.ANSWERS:
            with self.subTest(branch=branch):
                self.stage()
                steps = [{"eval": f"{NORA}.location.hash = '#/s/api', 1"}, self.nora_shows(scenes.API_QUESTION),
                         self.nora_answers(scenes.API_ANSWERS[0]),
                         {"until": f"{NORA}.__demo.past('api-card') && !{NORA}.__demo.playing", "ms": WAIT},
                         {"eval": f"{NORA}.location.hash = '#/s/hub', 1"}, self.nora_shows(scenes.QUESTION),
                         self.nora_answers(branch),
                         {"until": f"{NORA}.__demo.past('card') && !{NORA}.__demo.playing", "ms": WAIT}]
                if branch == scenes.ANSWERS[1]:
                    steps += [{"until": f"!!{THEO}.document.querySelector('form.ask-card label.opt')", "ms": WAIT},
                              {"eval": f"[...{THEO}.document.querySelectorAll('form.ask-card label.opt')].find((o) => "
                                       f"o.innerText.startsWith({json.dumps(scenes.THEO_ANSWERS[0])})).click(), 1"},
                              {"until": f"{NORA}.__demo.past('theo-card') && !{NORA}.__demo.playing && "
                                        f"!{THEO}.document.querySelector('form.ask-card')", "ms": WAIT}]
                got = self.page(*steps, {"sleep": 2500})
                self.assertFalse([g for g in got if g.get("until") is False], got)
                said = {chat: self.reply_in(NORA, chat) for chat in ("api", "docs", "web", "hub")}
                for chat, words in said.items():
                    self.assertTrue(words.endswith(here if chat == "hub" else nxt), f"{chat}: {words}")
                self.assertTrue(self.reply_in(THEO, "copy").endswith(end))
                # his phone's field folds back to its one row once the hub has answered (it opened for the words)
                self.assertTrue(self.page({"until": f"!!{THEO}.document.querySelector('.dock-inner.clean-rest')",
                                           "ms": 5000})[0]["until"], "Theo's field stayed open after the hub's answer")
                theo, gap = json.loads(self.page({"eval": (
                    f"(() => {{ const b = {NORA}.document.querySelector('.hubth-m.in .hubth-by > b'); "
                    f"return JSON.stringify([{THEO}.document.querySelector('main').innerText, b && "
                    "Math.round(b.nextElementSibling.getBoundingClientRect().left - b.getBoundingClientRect().right)]); })()")})
                    [0]["eval"])
                self.assertNotIn("Sending", theo)
                self.assertNotIn("The user's answer to question", theo)
                self.assertIsNotNone(gap, "no reply from Theo's hub in the Hub's chat")
                self.assertLessEqual(abs(gap), 1)
        # the chip's scene: its answer carries the restart link — in the Hub's chat the step is that link above the
        # visitor's words, elsewhere the Hub's own chat
        link = f"{NORA}.document.querySelector('main a[href=\"{scenes.RESTART_LINK}\"]')"
        got = self.page({"until": f"!!{NORA}.document.getElementById('demo-next')", "ms": WAIT},
                        {"eval": f"{NORA}.document.getElementById('demo-next').click(), 1"},
                        {"until": f"{NORA}.__demo.past('voice') && !{NORA}.__demo.playing", "ms": WAIT},
                        {"until": f"!!{link}", "ms": WAIT})
        self.assertFalse([g for g in got if g.get("until") is False], got)
        with self.subTest(step="the restart link"):
            self.assertTrue(self.reply_in(NORA, "hub").endswith("Tap its next step above, or open Files."))
            self.assertTrue(self.reply_in(NORA, "api").endswith(nxt))
        # the restart after it: nothing is left anywhere — the end, in the Hub's chat too (no chip)
        got = self.page({"eval": f"{NORA}.location.hash = '#/s/hub', 1"}, {"until": f"!!{link}", "ms": WAIT},
                        {"eval": f"{link}.click(), 1"},
                        {"until": f"{NORA}.__demo.scene === 'restart' && !{NORA}.__demo.playing", "ms": WAIT},
                        {"sleep": 2000})
        self.assertFalse([g for g in got if g.get("until") is False], got)
        for chat in ("hub", "api"):
            self.assertTrue(self.reply_in(NORA, chat).endswith(end), chat)
        self.assertIsNone(json.loads(self.page({"eval": f"JSON.stringify({NORA}.document.getElementById('demo-next')"
                                                        "?.textContent ?? null)"})[0]["eval"]))
        # the link has done its part: plain words, the colour of the text around it, nothing to press or tab to; a
        # press on it starts nothing
        # its attributes come with the page's next frame after the link itself (player.js spent)
        got = self.page({"eval": f"{NORA}.location.hash = '#/s/hub', 1"},
                        {"until": f"{link}?.getAttribute('aria-disabled') === 'true'", "ms": WAIT},
                        {"eval": f"(() => {{ const a = {link}, s = {NORA}.getComputedStyle(a), p = {NORA}.getComputedStyle(a.parentElement); "
                                 "return JSON.stringify([s.color === p.color, s.textDecorationLine, s.pointerEvents, a.tabIndex, "
                                 "a.getAttribute('aria-disabled')]); })()"},
                        {"eval": f"{link}.click(), 1"}, {"sleep": 1500},
                        {"eval": f"JSON.stringify([{NORA}.__demo.scene, {NORA}.__demo.playing, "
                                 f"{NORA}.document.body.innerText.includes('Connecting')])"})
        self.assertEqual(json.loads(got[2]["eval"]), [True, "none", "none", -1, "true"])
        self.assertEqual(json.loads(got[-1]["eval"]), ["restart", None, False])

    def test_in_the_landings_dialog_the_close_button_covers_no_row(self):
        # the dialog's close button (44 px, 16 from the right, 24 from the bottom) lies over the frame: no row's time or
        # status dot under it, wherever the list scrolls, and the list's end comes clear above it
        self.window = [390, 844]
        self.addCleanup(setattr, self, "window", None)
        SiteDemo.loads += 1
        got = self.page({"go": f"/try/?embed=1&load={self.loads}", "look": None, "feed": None},
                        {"until": "document.documentElement.dataset.ready === '1'", "ms": WAIT},
                        {"eval": f"(() => {{ const d = {NORA}.document; return JSON.stringify([d.documentElement.dataset"
                                 ".demoX ?? null, Math.max(...[...d.querySelectorAll('#list .srow, #list .sgroup-h')]"
                                 ".map((r) => r.getBoundingClientRect().right)), getComputedStyle(d.getElementById('list'))"
                                 ".paddingBottom]); })()"})
        demo_x, right, bottom = json.loads(got[-1]["eval"])
        self.assertEqual(demo_x, "1")
        self.assertLessEqual(right, 390 - 16 - 44 - 4)
        self.assertGreaterEqual(float(bottom.rstrip("px")), 24 + 44 + 34)

    def test_on_a_phone_theos_answer_comes_by_itself(self):
        # Theo's window is not shown on a phone: a few seconds after his card, his answer comes to Nora's hub alone
        self.window = [390, 844]
        self.addCleanup(setattr, self, "window", None)
        self.stage()
        # on a phone Nora's hub opens on its list: the visitor taps the hub's row (its chat holds the card)
        # the answer comes after the whole chain at the recording's own pace: her card's scene, his, the few seconds the
        # stage leaves him to tap, his answer's scene and hers. About half a minute, more when the recording machine was slow
        got = self.page({"eval": f"{NORA}.location.hash = '#/s/hub', 1"}, self.nora_shows(scenes.QUESTION),
                        self.nora_answers(scenes.ANSWERS[1]), {**self.nora_shows("One tap to yours"), "ms": 2 * WAIT})
        self.assertTrue(got[1]["until"], "Nora's card is not in her hub's chat")
        self.assertTrue(got[-1]["until"], "Theo's shorter headline did not come to Nora's hub")

    # the stage's own clock (the stage only, not its frames): when Nora's hub has its rows, when the stage says it is ready
    MARKS = ("if (window.top === window) { window.__marks = {}; const t = setInterval(() => { try { "
             "const d = document.getElementById('nora').contentDocument; if (!__marks.drawn && d && "
             "d.querySelector('.srow, main .row') && !d.querySelector('#sk-list, .sk-feed')) "
             "__marks.drawn = performance.now(); } catch {} if (document.documentElement.dataset.ready === '1') { "
             "__marks.ready = performance.now(); clearInterval(t); } }, 50); }")

    def test_the_stage_is_ready_as_soon_as_its_hubs_are_drawn(self):
        # a direction with no emoji of its own has no picture of its own (Clean's compass tile): it once kept the
        # stage from "ready" for the whole 10 s of its pictures' wait, the landing's poster over a demo long drawn
        for width, height in ((1440, 900), (390, 844)):
            with self.subTest(width=width):
                self.window = [width, height]
                self.addCleanup(setattr, self, "window", None)
                self.stage(init=self.MARKS)
                tile, marks = json.loads(self.page({"eval": f"JSON.stringify([!!{NORA}.document.querySelector("
                                                            "'#list .srow[data-clean-k=dir][data-clean-tile]'), "
                                                            "window.__marks])"})[0]["eval"])
                self.assertTrue(tile, "no direction drawn as a tile: the case is not on the screen")
                self.assertLess(marks["ready"] - marks["drawn"], 3000, marks)

    def test_the_skeleton_holds_each_window_until_the_stage_is_ready(self):
        # the approved state "Loading": grey plates in the page's layout over each frame (the window's list and chat,
        # Theo's chat; on a phone Nora's list), taking the clicks; said to the landing ("shell"); gone once ready
        look = ("JSON.stringify([document.documentElement.dataset.shell || '', [...document.querySelectorAll('.sk')]"
                ".map((s) => [s.dataset.kind, s.querySelectorAll('i').length, getComputedStyle(s).opacity, "
                "getComputedStyle(s).pointerEvents]), ['nora', 'theo'].map((f) => document.getElementById(f)"
                ".getAttribute('src')), (() => { const r = document.getElementById('nora').getBoundingClientRect(); "
                "return !!document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)?.closest('.sk'); })()])")
        for (width, height), kinds in (((1440, 900), ["desk", "chat"]), ((390, 844), ["list"])):
            with self.subTest(width=width):
                self.window = [width, height]
                self.addCleanup(setattr, self, "window", None)
                SiteDemo.loads += 1
                got = self.page({"go": f"/try/?load={self.loads}&embed=1&hold=skeleton", "look": None, "feed": None},
                                {"until": "document.documentElement.dataset.shell === '1'", "ms": WAIT}, {"eval": look})
                shell, plates, srcs, covered = json.loads(got[-1]["eval"])
                self.assertEqual(shell, "1")
                self.assertEqual([p[0] for p in plates], kinds)
                self.assertTrue(all(p[1] > 10 and p[2] == "1" and p[3] == "auto" for p in plates), plates)
                self.assertEqual(srcs, ["about:blank", "about:blank"], "a hub loaded under the skeleton alone")
                self.assertTrue(covered, "a click in Nora's window goes past the skeleton")
                self.stage()
                plates = json.loads(self.page({"sleep": 600}, {"eval": look})[-1]["eval"])[1]
                self.assertTrue(all(p[2] == "0" and p[3] == "none" for p in plates), plates)

    def test_on_a_phone_only_noras_hub_loads_and_the_builds_files_have_their_own_address(self):
        # a phone shows Nora's hub alone: Theo's hub is not fetched while the visitor waits for hers. The demo's own
        # files and the hubs' pages carry the build in their address (a server keeps them for good)
        # one run of the steps: between two runs the browser's window is its own size again — wide, and a stage turned
        # wide loads Theo's hub as it should
        self.window = [390, 844]
        self.addCleanup(setattr, self, "window", None)
        SiteDemo.loads += 1
        # ... and the diagrams' library (the Hub's report under the list asks it) only once the visitor opens a feed
        mermaid = (f"{NORA}.performance.getEntriesByType('resource')"
                   ".some((e) => e.name.includes('mermaid.min.js'))")
        got = self.page(
            {"go": f"/try/?load={self.loads}", "look": None, "feed": None},
            {"until": "document.documentElement.dataset.ready === '1'", "ms": WAIT},
            {"until": f"{NORA}.performance.getEntriesByType('resource').some((e) => e.name.includes('/rest-'))",
             "ms": WAIT},
            {"sleep": 2000},
            {"eval": "JSON.stringify([document.getElementById('theo').getAttribute('src'), "
                     "document.getElementById('nora').src, [...performance.getEntriesByType('resource'), "
                     f"...{NORA}.performance.getEntriesByType('resource')].map((e) => new URL(e.name).pathname)])"},
            {"eval": f"{NORA}.location.hash = '#/s/hub', 1"},
            {"until": mermaid, "ms": WAIT},
            # the Hub's chat head shows the Hub's mark as its row in the list does, not the emoji under it
            {"until": f"!!{NORA}.document.querySelector('main > .head .head-av[data-clean-av]')", "ms": WAIT},
            # ... and the feed scrolled under its glass capsules does not show above them: the page's colour fades in
            {"eval": f"(() => {{ const a = {NORA}.document.querySelector('main > .head .head-av'), "
                     f"s = a && {NORA}.getComputedStyle(a), h = {NORA}.getComputedStyle("
                     f"{NORA}.document.querySelector('main > .head'), '::before'); return JSON.stringify(s ? "
                     "[s.fontSize, s.backgroundImage, h.backgroundImage] : [null, null, null]); })()"})
        theo, nora, files = json.loads(got[-5]["eval"])
        self.assertFalse([p for p in files if p.endswith("mermaid.min.js")], "the list alone fetched the diagrams' library")
        self.assertTrue(got[-3]["until"], "the opened feed did not get the diagrams' library")
        self.assertIn("eval", got[-1], got[-3:])
        size, picture, band = json.loads(got[-1]["eval"])
        self.assertEqual(size, "0px")
        self.assertIn("/a/hub.png", picture)
        self.assertIn("70%", band)   # whole down to the capsules' bottom (the app's own fade is thinner from the top)
        self.assertEqual(theo, "about:blank")
        self.assertFalse([p for p in files if p.startswith(("/theo/", "/ru/theo/"))], files)
        (build,) = os.listdir(os.path.join(self.out, "demo", "v"))
        self.assertIn(f"v={build}", nora)
        own = [p for p in files if p.startswith("/demo/")]
        self.assertTrue(own and all(p.startswith(f"/demo/v/{build}/") for p in own), own)
        self.assertNotIn("/i18n.json", files, "the page's plain strings file is fetched: the build has its own")

    def walk(self, where, extra):
        """WALK in a window of the stage: [{place, bad, text}]."""
        self.page({"eval": WALK.replace("__EXTRA__", json.dumps(extra)).replace("__WHERE__", where)})
        # one run of the steps lasts at most 3 minutes (record.Browser): the walk is waited for in several
        for _ in range(6):
            if self.page({"until": "window.__walk.done", "ms": 120000})[0]["until"]:
                break
        else:
            self.fail("the walk did not end")
        walked = json.loads(self.page({"eval": "JSON.stringify(window.__walk)"})[0]["eval"])
        self.assertNotIn("error", walked, walked.get("error"))
        return walked["rows"]

    def test_every_place_a_visitor_clicks_shows_something(self):
        # every row of Nora's list (her sessions, specialists, executors, Theo's hub, the items of ☰), Settings and the
        # other sections, "More" and ☰; then the same on Theo's phone: no "Loading…" left, no empty feed, no refusal the
        # visitor did not ask for, every request answered from the recording. Theo's hub at Nora's (and Nora's at Theo's)
        # is the thread of the two hubs: the copy asked, Theo's approval, the draft
        self.window = [1440, 900]
        self.addCleanup(setattr, self, "window", None)
        self.stage()
        for where, extra in ((NORA, PLACES), (THEO, ["#/settings/about", "#/settings/hubs", "#/flow"])):
            rows = self.walk(where, extra)
            with self.subTest(hub=where):
                table = "\n".join(f"{'BAD' if r['bad'] else 'ok '} {r['place']}: {r['bad'] or r['text']}" for r in rows)
                self.assertEqual([r for r in rows if r["bad"]], [], table)
                other = scenes.TITLES[{NORA: scenes.THEO, THEO: scenes.NORA}[where]]
                linked = [r for r in rows if r["place"].startswith("row ") and other in r["place"]]
                self.assertEqual(len(linked), 1, table)
                self.assertGreater(len(rows), 12, table)
            # the other hub's page: the thread with the words of both hubs, and its card's answer (a thread of several
            # messages shows its newest one: the visitor's "Show the whole thread" unfolds it)
            unfold = (f"{where}.document.querySelectorAll('main .bus-ex-head[aria-expanded=\"false\"]')"
                      ".forEach((b) => b.click()), ")
            got = self.page({"eval": f"{where}.location.hash = '#/hub/' + "
                                     f"{json.dumps(scenes.CONTACT[{NORA: scenes.NORA, THEO: scenes.THEO}[where]])}, 1"},
                            {"until": f"!!{where}.document.querySelector('main .bus-ex')", "ms": WAIT},
                            {"eval": unfold + "1"},
                            {"until": " && ".join(f"{where}.document.querySelector('main').innerText.includes("
                                                  f"{json.dumps(w)})" for w in (scenes.COPY_ASK[:30], "Theo approved this")),
                             "ms": WAIT},
                            {"eval": f"{where}.document.querySelector('main').innerText"})
            self.assertTrue(got[-2]["until"], got[-1]["eval"][:600])

    def press_mic(self, where=""):
        """The visitor's tap on the microphone of the open session's field and "stop and send" after (the page listens
        to the press, not a click; the player hears silence and gives the story's words). The page has had a person's
        click first, as a visitor's has: with none Chrome keeps the player's sound suspended, the recording is a header
        with no sound in it, and the page does not send one."""
        w = f"{where}." if where else ""
        # the field's own microphone: a card that waits has one of its own (an answer by voice)
        return [{"mclick": "#bar-nora"},
                {"until": f"!!{w}document.querySelector('main .composer button.mic')", "ms": WAIT},
                {"eval": f"(() => {{ const d = {w}document, v = d.defaultView, "
                         "m = d.querySelector('main .composer button.mic'); "
                         "m.dispatchEvent(new v.PointerEvent('pointerdown', {button: 0, bubbles: true, pointerId: 7})); "
                         "v.dispatchEvent(new v.PointerEvent('pointerup', {button: 0, bubbles: true, pointerId: 7})); "
                         "return 1; })()"},
                {"until": f"!!{w}document.querySelector('main .composer button.stop')", "ms": WAIT}, {"sleep": 1500},
                {"eval": f"{w}document.querySelector('main .composer button.stop').click(), 1"}]

    def test_a_voice_task_survives_the_hubs_restart_once(self):
        # the microphone in the hub's field gives silence, the player the story's words; the hub's answer has the link
        # that restarts the hub: the stream drops, the page connects again, docs finishes, and the voice message is in
        # its feed once; the visitor's own text after it goes in as their own and the hub answers in the demo's words
        # (the recorded "accepted" is for those words only)
        self.stage()
        self.page({"eval": f"{NORA}.location.hash = '#/s/hub', 1"}, self.nora_shows(scenes.QUESTION))
        got = self.page(*self.press_mic(NORA),
                        {"until": f"{NORA}.__demo.past('voice') && !{NORA}.__demo.playing", "ms": WAIT},
                        {"until": f"!!{NORA}.document.querySelector('main a[href=\"{scenes.RESTART_LINK}\"]')",
                         "ms": WAIT},
                        {"eval": f"JSON.stringify({NORA}.__demo.log.filter((r) => /api.(voice|send)/.test(r[1])))"},
                        {"eval": f"{NORA}.document.querySelector('main a[href=\"{scenes.RESTART_LINK}\"]').click(), 1"},
                        {"sleep": 1200},
                        {"eval": f"{NORA}.document.body.innerText.includes('Connecting')"},
                        {"until": f"{NORA}.__demo.scene === 'restart' && !{NORA}.__demo.playing", "ms": WAIT},
                        {"sleep": 1500},
                        {"eval": f"{NORA}.location.hash = '#/s/docs', 1"}, self.nora_shows("credited to Theo's studio"),
                        {"eval": f"{NORA}.document.querySelector('main').innerText"})
        self.assertEqual([r[:3] for r in json.loads(got[-9]["eval"])],
                         [["POST", "/api/voice", 200], ["POST", "/api/send", 202]])
        self.assertTrue(got[-6]["eval"], "the page did not lose its hub during the restart")
        feed = got[-1]["eval"]
        self.assertEqual(feed.count(scenes.VOICE_TEXT), 1, feed[-800:])
        got = self.page(*self.own_text(NORA),
                        {"until": f"{NORA}.__demo.log.filter((r) => r[1] === '/api/send').length >= 2", "ms": WAIT},
                        {"eval": f"JSON.stringify({NORA}.__demo.log.filter((r) => r[1] === '/api/send'))"},
                        self.nora_shows("This demo follows a script"),
                        {"eval": f"{NORA}.document.querySelector('main').innerText"})
        self.assertEqual([r[2] for r in json.loads(got[-3]["eval"])], [202, 202], got[-3]["eval"])
        self.assertTrue(got[-2]["until"], "no answer in the demo's words after the voice message")
        # the restart was the story's last scene: the answer points to no card — Files, or Hub itself
        feed = got[-1]["eval"]
        self.assertIn("it has played to the end. Open Files, or install Hub to run your own.", feed)
        self.assertNotIn("answer a card in another chat", feed)

    def test_the_phone_and_the_catalog_are_live_off_the_story(self):
        # Settings opened on the visitor's own: Nora's phone paired through hub-connect, the catalog's plugins
        self.open("/#/settings/general", expect="Nora's iPhone")
        self.open("/#/settings/plugins", expect="Available to install")
        got = self.page({"eval": "fetch('/api/marketplaces').then((r) => r.json()).then((j) => { window.__cat = "
                                 "JSON.stringify((j.entries || []).map((e) => e.name)); }), 1"},
                        {"until": "!!window.__cat", "ms": WAIT}, {"eval": "window.__cat"})
        self.assertEqual(json.loads(got[-1]["eval"]), ["standup", "pr-radar", "warm-paper"])
        self.quiet()

    def files_page(self, url, expect):
        """A load of a page of the demo's "Files" (its own address) until it shows `expect`."""
        SiteDemo.loads += 1
        got = self.browser.steps("", [{"eval": "window.__before = 1"}, {"go": url, "look": None, "init": INIT},
                                      {"until": "!window.__before", "ms": WAIT}, self.shows(expect, WAIT),
                                      {"sleep": 1500}])
        self.assertTrue(got[-2]["until"], f"Files did not draw {expect!r} at {url}")

    def quiet_files(self):
        """Nothing of "Files" left the folder: no resource of another origin, none of its server's addresses on the
        network (/api, /raw: the player answers them, pictures included), no CSP violation, every request answered from
        the recording (a 404 the server itself gave — /api/list of a file — is recorded too)."""
        got = json.loads(self.browser.steps("", [{"eval": FILES_OUTSIDE}])[0]["eval"])
        self.assertEqual({k: got[k] for k in ("outside", "server", "csp")}, {"outside": [], "server": [], "csp": []})
        self.assertEqual([r for r in got["log"] if not r[3]], [], got["log"])
        return got

    def test_files_open_from_the_feed_with_the_comment_and_ask_nothing_outside(self):
        # a path in docs's message is a link into Nora's "Files", on the folder's next port; there: the invented
        # folders, the launch plan with the owner's comment and docs's answer, a picture from the recording
        self.open("/#/s/docs", expect="plans/checkout-launch.md")
        link = self.page({"until": "!![...document.querySelectorAll('main a[href]')].find((a) => "
                                   "a.textContent.includes('plans/checkout-launch.md'))", "ms": WAIT},
                         {"eval": "[...document.querySelectorAll('main a[href]')].find((a) => "
                                  "a.textContent.includes('plans/checkout-launch.md')).href"})[-1]["eval"]
        self.assertTrue(link.startswith(self.files + "/"), link)
        comment = scenes.FILES[scenes.NORA]
        self.files_page(link, comment["reply"])
        text = self.browser.steps("", [{"eval": "document.body.innerText"}])[0]["eval"]
        for words in ("Launch plan", comment["comment"]["text"], "docs"):
            self.assertIn(words, text)
        self.quiet_files()
        # a step's file by its absolute path (/open), the roots, a picture
        self.files_page(f"{self.files}/open?path=%2Fwork%2Fshop-web%2Fsrc%2Fcheckout%2FSummary.tsx&session=web&hl=en",
                        "useCart")
        self.files_page(f"{self.files}/#/", "shop-api")
        self.files_page(f"{self.files}/#/docs/plans/checkout-flow.svg", "checkout-flow.svg")
        got = self.browser.steps("", [{"until": "[...document.images].some((i) => i.src.startsWith('data:image/svg') "
                                                "&& i.naturalWidth > 0)", "ms": WAIT}])
        self.assertTrue(got[0]["until"], "the picture of the recording is not shown")
        self.quiet_files()
        # the Russian hub page's link (its player adds hl before the hash) opens "Files" in Russian
        self.files_page(f"{self.files}/?hl=ru#/docs/CHANGELOG.md", "New checkout")
        self.assertEqual(self.browser.steps("", [{"eval": "location.pathname + document.documentElement.lang"}])[0]
                         ["eval"], "/ru/ru")
        with open(os.path.join(self.out, "files", "demo", "files-en.js"), encoding="utf-8") as f:
            self.assertIsNone(clean.POOL.search(f.read()))

    def test_the_posters_are_the_first_frame_wide_and_on_a_phone(self):
        import struct
        for name, ((w, h), *_) in site_demo.POSTERS.items():
            with open(os.path.join(self.out, name), "rb") as f:
                head = f.read(24)
            self.assertEqual(head[:8], b"\x89PNG\r\n\x1a\n", name)
            self.assertEqual(struct.unpack(">II", head[16:24]), (2 * w, 2 * h), name)

    def own(self, *ends):
        """The build's own files ending so (/demo/v/<build>/), with their text."""
        (build,) = os.listdir(os.path.join(self.out, "demo", "v"))
        where = os.path.join(self.out, "demo", "v", build)
        for name in sorted(os.listdir(where)):
            if name.endswith(ends):
                with open(os.path.join(where, name), encoding="utf-8") as f:
                    yield name, f.read()

    def test_the_account_pool_is_nowhere(self):
        packs = dict(self.own(".js", ".json"))
        self.assertTrue({"pack-nora-en.js", "rest-nora-en.json"} <= set(packs), sorted(packs))
        for name, text in packs.items():
            self.assertIsNone(clean.POOL.search(text), name)
        self.open("/#/settings/accounts", expect="Claude Code")
        text = self.page({"sleep": 1500}, {"eval": "document.body.innerText"})[-1]["eval"]
        self.assertIsNone(clean.POOL.search(text), text[:500])

    def test_the_demo_never_calls_itself_made_up(self):
        # the designer's word: no "invented data" mark anywhere a visitor reads (frame titles, catalog texts)
        texts = [(n, t) for n, t in self.own(".js", ".json")
                 if "-en." in n or n.startswith("i18n-en-") or n == "stage-text.js"]
        self.assertTrue(any(n.startswith("rest-") for n, _ in texts) and any(n.startswith("i18n-en") for n, _ in texts))
        for name, text in texts:
            # (the hub's own "What is new" may say "fictional" of a test's folder: the mark is of the data)
            self.assertNotRegex(text, r"(?i)\b(invented|fictional|made[- ]up|fake) (data|catalog)\b"
                                      r"|\bon invented\b", name)


class Cleaning(unittest.TestCase):
    """What the cleaner does with the recording's text (tools/sitedemo/clean.py): no browser needed."""

    def test_the_stands_folders_go_whole_by_either_of_their_names(self):
        # macOS: the temp folder is a link (/var/… to /private/var/…) and the stand names its places both ways. The longer
        # name holds the shorter one; many folders, as two names taken in no fixed order can come out right by chance
        resolve = os.path.realpath
        for n in range(32):
            work = f"/var/tmp/rec-{n}/pass-0"
            real = "/private" + work
            with mock.patch.object(os.path, "realpath", lambda p, work=work, real=real: real if p == work else resolve(p)):
                for name in (work, real):
                    self.assertEqual(clean.text(f"{name}/nora/stand-nora/work/shop-web", work), "/work/shop-web")
                    self.assertEqual(clean.text(f"{name}/relay.log", work), f"{clean.HOME}/relay.log")

    def test_a_contributors_signature_is_not_a_leak_of_this_machine(self):
        # CHANGES.md signs an item "thanks: @login" and the recording carries it (/api/about): a contributor whose login
        # is their user name on this machine must be able to build the demo. The same name anywhere else still stops it
        import readme_demo   # tools/dev, on the path since `clean`
        with mock.patch.object(readme_demo, "live_names", lambda: ["quillwright"]):
            def found(words):
                return clean.check(clean.pack_text({"items": [words]}), domains=set())
            for signed in ("Fixed — thanks: @quillwright (PR #1)", "Fixed — thanks: @theo, @quillwright (PR #2)",
                           "Fixed — thanks: @quillwright.", "Fixed — thanks:  @quillwright"):
                self.assertEqual(found(signed), [], signed)
            # not under a home folder: publishing refuses those whatever the name, and the name is what is checked here
            for leak in ("/srv/quillwright/hub", "https://quillwright.example.com/x", "ask @quillwright",
                         "thanks: quillwright", "@quillwright, thanks", "thanks: @theo (PR #1), quillwright",
                         "thanks: @quillwright.local", "thanks: @theo, @quillwright/hub",
                         "thanks: @quillwright (PR #1) in /srv/quillwright/x"):
                self.assertTrue(found(leak), leak)
            # the forms publishing refuses are looked for in the whole text, the signature included
            with mock.patch.object(readme_demo, "deny_forms", lambda: (re.compile("quillwright"),)):
                self.assertTrue(found("Fixed — thanks: @quillwright (PR #1)"))


# a stand under a spy: a call of /usr/bin/security is written down and answered here, the Keychain is never reached
SPY = """import os, runpy, subprocess, sys
real = subprocess.run
def run(args, *a, **k):
    if args and args[0] == "/usr/bin/security":
        with open(%(calls)r, "a", encoding="utf-8") as f:
            f.write(args[1] + chr(10))
        return subprocess.CompletedProcess(args, 44, "", "")
    return real(args, *a, **k)
subprocess.run = run
sys.argv[0] = %(stand)r
runpy.run_path(%(stand)r, run_name="__main__")
"""


@unittest.skipUnless(sys.platform == "darwin", "only macOS keeps the vault's key in the Keychain")
@unittest.skipUnless(LIB, "the vault needs cryptography >= 47: .pylib or HUB_TEST_PYLIB")
class StandKeys(unittest.TestCase):
    """The vault of a stand hub (tools/sitedemo/stand.py): no browser needed."""

    def test_a_stand_keeps_its_vaults_key_in_its_own_folder(self):
        # a stand is a process of its own: the tests' stand-in for the vault's key does not reach into it
        work = tempfile.mkdtemp(prefix="site-demo-keys-")
        self.addCleanup(platforms.current.rmtree, work)
        calls, spy = os.path.join(work, "calls"), os.path.join(work, "spy.py")
        with open(spy, "w", encoding="utf-8") as f:
            f.write(SPY % {"calls": calls, "stand": record.STAND})
        with mock.patch.object(record, "STAND", spy):
            stand = record.Stand(work, scenes.NORA, record.stand_env(work), LIB)
        self.addCleanup(stand.stop)
        web = http.client.HTTPConnection("127.0.0.1", stand.port, timeout=30)
        self.addCleanup(web.close)
        web.request("POST", "/api/secrets/add", json.dumps({"session": "", "name": "a-key", "password": "a value",
                                                            "source": "a test"}),
                    {"Content-Type": "application/json", "X-Hub": "1"})
        answer = web.getresponse()
        said = answer.read().decode()
        asked = open(calls, encoding="utf-8").read().split() if os.path.exists(calls) else []
        self.assertEqual((asked, answer.status), ([], 200), said)
        key = platforms.current.secret_key_file(os.path.join(stand.root, "config"), "linux")
        self.assertTrue(key.startswith(stand.root + os.sep), key)
        self.assertEqual(os.stat(key).st_mode & 0o777, 0o600)


class Words(unittest.TestCase):
    """The demo's own words on the screen (no browser needed)."""

    def test_no_long_dash_in_what_the_demo_says(self):
        # the interface's texts carry no long dash (a comma, a colon or a full stop instead), in every language of the
        # demo's strings: the story's words (the agents' messages, cards, the files the visitor opens) and the stage's
        dashes = "—–"
        found = []

        def walk(where, v):
            if isinstance(v, str):
                if any(d in v for d in dashes):
                    found.append(f"{where}: {v[:80]!r}")
            elif isinstance(v, dict):
                for k, x in v.items():
                    walk(f"{where}.{k}", x)
            elif isinstance(v, (list, tuple, set)):
                for i, x in enumerate(v):
                    walk(f"{where}[{i}]", x)

        walk("scenes()", scenes.scenes())
        for name, v in vars(scenes).items():
            if name.isupper():
                walk(f"scenes.{name}", v)
        top = os.path.join(os.path.dirname(scenes.__file__), "files")
        for root, _, names in os.walk(top):
            for n in names:
                try:
                    with open(os.path.join(root, n), encoding="utf-8") as f:
                        walk(os.path.relpath(os.path.join(root, n), top), f.read())
                except UnicodeDecodeError:
                    pass   # a picture
        i18n = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(scenes.__file__))), "i18n")
        for n in sorted(os.listdir(i18n)):
            if n.endswith(".json") and n not in ("sync.json", "glossary.json"):
                with open(os.path.join(i18n, n), encoding="utf-8") as f:
                    walk(n, {k: v for k, v in json.load(f).items() if k.startswith("sitedemo.")})
        # ... and the hub page's own English texts the demo shows: every text of the page and of Files (the feed, the cards,
        # the field, the list, every section of Settings, what a visitor opens there, the states and the errors the page and
        # its server say) and the core's few that the page itself shows: the demo is the page itself. A range (10–40 s,
        # 9:00–18:00) is not a dash between words; the words the page sends a session in the owner's name (a task, a
        # question) are the model's
        with open(os.path.join(i18n, "en.json"), encoding="utf-8") as f:
            en = json.load(f)
        model = {"web.main.ask_waiting_prompt", "web.groups.auto_task", "web.boards.run_text_many", "web.boards.run_text_one"}
        shown = [k for k in en if k.startswith(("web.", "files.")) and k not in model] + [
            "core.bus.linked_text", "cli.instance.no_main", "core.providers.none_speech"]
        from core import system
        bundled = os.path.join(os.path.dirname(i18n), "modules", "web", "bundled")
        for p in ("components", "files", "flow", "tools", "usage"):
            with open(os.path.join(bundled, p, "hub-plugin.json"), encoding="utf-8") as f:
                shown_text = {f"{p}/hub-plugin.json": json.load(f)["description"]}
            walk("bundled", shown_text)
        walk("core.system", {k: v["prompt"].replace("“—”", "").replace('"—"', "") for k, v in
                             (("review", system.REVIEW), ("stops", system.STOPS))})
        bare = lambda v: {n: bare(x) for n, x in v.items()} if isinstance(v, dict) else v.replace("–", "")   # plural forms
        walk("en.json", {k: bare(en[k]) for k in shown})
        self.assertEqual(found, [])


class Packing(unittest.TestCase):
    """The recording in two parts (tools/sitedemo/packing.py): no browser needed."""

    @staticmethod
    def scene(name, snap):
        return {"id": name, "at": 1.5, "stream": [[0.1, "snapshot", json.dumps(snap)], [0.2, "patch", "{\"a\": 1}"]],
                "http": [["GET", "/api/x", "", 200, "application/json", json.dumps(snap)],
                         ["GET", "/raw", "", 200, "text/plain", "plain words"],
                         ["GET", "/api/icon", "", 200, "image/svg+xml", "<svg/>"]],
                "timelines": {"s1": {"rev": 3, "items": [snap]}}, "state": snap}

    def test_the_visitors_look_is_walked_in_the_first_pass_only(self):
        # the pack keeps the look of the first pass alone (bundle.shared_look); every pass walked it, two minutes each,
        # and the recording ran past the test runner's limit of five
        looks = [[len(steps) for scene, _, _, steps, _ in plan if scene.startswith("look-")]
                 for plan in record.plans(scenes.scenes())]
        self.assertTrue(looks[0] and all(looks[0]), looks)
        self.assertEqual(looks[1:], [[0] * len(looks[0])] * (len(looks) - 1))

    def test_a_recording_that_failed_is_not_tried_by_the_chunks_that_waited_for_it(self):
        with tempfile.TemporaryDirectory() as shared, \
                mock.patch.object(site_demo, "build", side_effect=SystemExit("a scene step failed")) as build:
            out, before = os.path.join(shared, "demo"), time.time() - 60
            for _ in range(2):
                with self.assertRaisesRegex(RuntimeError, "a scene step failed"):
                    recorded(out, shared, before)
            self.assertEqual(build.call_count, 1)
            with self.assertRaisesRegex(RuntimeError, "a scene step failed"):   # the runner's retry, a later process
                recorded(out, shared, time.time() + 60)
            self.assertEqual(build.call_count, 2)

    def test_repeated_parts_go_once_and_come_back_whole(self):
        from tools.sitedemo import packing
        snap = {"sessions": [{"name": f"s{i}", "text": "a word or two " * 8} for i in range(6)]}
        scenes_ = [self.scene(f"x{i}", {**snap, "n": i}) for i in range(5)]
        passes = [{"choices": {}, "scenes": scenes_}, {"choices": {"x2": "b"}, "scenes": scenes_}]
        got = packing.packed(passes)
        self.assertTrue(packing.same(passes, got))
        self.assertLess(len(json.dumps(got)), len(json.dumps(passes)) / 8)

    def test_a_recorded_object_like_a_reference_is_refused(self):
        from tools.sitedemo import packing
        for odd in ({"$r": 1}, {"$j": [1]}):
            with self.subTest(odd=odd), self.assertRaises(SystemExit):
                packing.packed([{"choices": {}, "scenes": [{**self.scene("a", {}), "state": {"x": [odd]}}]}])

    def test_the_opening_holds_the_scenes_the_page_opens_on(self):
        from tools.sitedemo import packing
        snap = {"sessions": []}
        pack = {"hub": "n", "i18n": {"messages": {}}, "triggers": {"c": {"method": "POST"}},
                "passes": [{"choices": {}, "scenes": [self.scene(x, snap) for x in "abcd"]},
                           {"choices": {"c": "y"}, "scenes": [self.scene(x, snap) for x in "abcd"]}]}
        opening, passes = packing.split(pack)
        self.assertIs(passes, pack["passes"])
        self.assertNotIn("i18n", opening)
        first, second = opening["passes"]
        # the page opens on the scene before the first with a trigger (b): a and b whole; c (a read looks there
        # first) with its answers; the rest their ids and their pictures only
        self.assertEqual(first["scenes"][:2], pack["passes"][0]["scenes"][:2])
        self.assertEqual(first["scenes"][2], {"id": "c", "at": 1.5, "stream": [], "timelines": {},
                                              "http": pack["passes"][0]["scenes"][2]["http"]})
        for s in first["scenes"][3:] + second["scenes"]:
            self.assertEqual(s, {"id": s["id"], "at": 1.5, "stream": [], "timelines": {},
                                 "http": [["GET", "/api/icon", "", 200, "image/svg+xml", "<svg/>"]]})
        self.assertEqual(second["choices"], {"c": "y"})

    def test_only_json_answers_are_read_and_a_json_text_like_a_reference_is_refused(self):
        from tools.sitedemo import packing
        scene = self.scene("a", {"x": 1})
        scene["http"] += [["GET", "/raw2", "", 200, "text/plain", "{\"10\": 1.0, \"a\": 2}"],
                          ["GET", "/api/n", "", 200, "application/json", "{\"v\": NaN}"]]
        got = packing.packed([{"choices": {}, "scenes": [scene]}])
        flat = packing.unpacked(got)[0]["scenes"][0]["http"]
        self.assertEqual(flat[-2][5], "{\"10\": 1.0, \"a\": 2}")   # not JSON by its type: as recorded
        self.assertEqual(flat[-1][5], "{\"v\": NaN}")             # no strict JSON: as recorded
        self.assertEqual(flat[0][5], {"$j": {"x": 1}})
        odd = self.scene("b", {"x": 1})
        odd["stream"].append([0.3, "patch", "{\"k\": {\"$r\": 0}}"])
        with self.assertRaises(SystemExit):
            packing.packed([{"choices": {}, "scenes": [odd]}])

    def test_words_still_on_their_way_when_the_story_ends_show_as_delivered(self):
        # the answer to Theo's card stayed "typing" to the end of its pass: his phone kept "Sending <the core's words>"
        # over the field for good; one handed over within the story keeps its moment of "Sending"
        from tools.sitedemo import bundle
        typing = {"state": "typing", "label": "sending", "delivered_at": None}
        snap = lambda stuck, brief: {"messages": {"m1": stuck, "m2": brief}}
        scenes_ = [{**self.scene("a", snap(typing, typing)), "state": snap(typing, typing)},
                   {**self.scene("b", snap(typing, {"state": "delivered", "label": "delivered"})),
                    "state": snap(typing, {"state": "delivered", "label": "delivered"})},
                   {**self.scene("look-x", {}), "state": snap(typing, typing)}]
        got = bundle.settled({"choices": {}, "scenes": scenes_})
        for s in got["scenes"]:
            self.assertEqual(s["state"]["messages"]["m1"]["state"], "delivered", s["id"])
            first = json.loads(s["stream"][0][2])
            if "messages" in first:
                self.assertEqual(first["messages"]["m1"]["state"], "delivered")
        self.assertEqual(got["scenes"][0]["state"]["messages"]["m2"]["state"], "typing")
        self.assertEqual(json.loads(got["scenes"][0]["http"][0][5])["messages"]["m1"]["state"], "typing")   # not a snapshot


if __name__ == "__main__":
    unittest.main()

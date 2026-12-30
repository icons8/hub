"""Voice remarks with pictures in Chrome (spec d4041261, slice 4; the bundled plugin "dive", shots.js and pip.js): the small
window, one frame per "snap", the list with its pictures as a draft. No ears: the phrases are handed over as text."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import subprocess
import threading
import time
import unittest
import urllib.parse
import urllib.request

from core import cutout
from tests import test_dive_e2e as D
from tests import test_web_e2e as E

SHOTS = os.environ.get("HUB_TEST_SHOTS")
SITE = "<title>shop-page</title><body style='margin:0;background:rgb(192,48,32)'><h1>Shop</h1>"
LINE = D.LINE
SMALL = "documentPictureInPicture.window.document"
# the tab behind another one, as the page is told of it
HIDE = ("Object.defineProperty(document, 'hidden', { configurable: true, get: () => %s });"
        " Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => (document.hidden ? 'hidden' : 'visible') });"
        " document.dispatchEvent(new Event('visibilitychange', { bubbles: true })), 1")
LITTLE = "document.querySelector('.dive-first').textContent + '|' + document.querySelector('.dive-more').textContent".replace("document.", SMALL + ".")   # one line there, the plate and the bubble together
# the parts of the mode as the page puts them together, the ears a stub (tests/test_dive_e2e.py); P — the part of remarks
PART = "ears: () => ({ start"
LOAD = """(Promise.all(['main', 'shots', 'send'].map((f) => import(`/ext/dive/${f}.js`))).then(([m, r, s]) => { window.R = m.dive && { ...r, ...s }; }), !!window.R)"""
UP = [{"eval": x["eval"].replace("{ " + PART, "{ parts: [R.attachSend, (d, h) => (window.P = R.attach(d, h))], " + PART)} if PART in x.get("eval", "") else x
      # a build without the ears has no item in the menu: the plugin itself is waited for
      for x in ({"until": LOAD, "ms": 8000} if ".live-nav" in x.get("until", "") else x for x in D.UP)]
# the color of the middle of a picture that is a blob or a file of the hub
COLOR = """(async (url) => { const b = await createImageBitmap(await (await fetch(url)).blob()), c = new OffscreenCanvas(b.width, b.height).getContext('2d');
  c.drawImage(b, 0, 0); return [...c.getImageData(b.width >> 1, b.height >> 1, 1, 1).data].slice(0, 3).map((x) => x > 128 ? 1 : 0).join(''); })"""


def js(code):
    return {"eval": f"({code}, 1)"}


def said(text):
    return {"eval": f"(phrase({json.dumps(text)}), 1)"}


def line(want, where=LINE, ms=6000):
    return {"until": f"({where}) === {json.dumps(want)}", "ms": ms}


@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class Shots(D.Dive):
    CHROME_FLAGS = ("--auto-select-tab-capture-source-by-title=shop-page",)

    def setUp(self):
        if not cutout.present("listen"):
            self.skipTest("a build without the ears has no voice control")
        super().setUp()
        self.home = self.first()
        self.site = self.tab("data:text/html," + SITE)

    def at(self, name="design"):
        return [{"go": "about:blank"}, {"go": f"http://127.0.0.1:{self.port}/#/s/{name}"}, *UP]

    def tab(self, url):
        req = urllib.request.Request(f"http://127.0.0.1:{self.cdp}/json/new?{urllib.parse.quote(url, safe=':/,%')}", method="PUT")
        with urllib.request.urlopen(req, timeout=10) as r:
            tab = json.load(r)
        # the hub's tab is the one the steps go to: it comes to the front again
        urllib.request.urlopen(f"http://127.0.0.1:{self.cdp}/json/activate/{self.home}", timeout=10).close()
        return tab["id"]

    def first(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.cdp}/json", timeout=10) as r:
            return next(t["id"] for t in json.load(r) if t["type"] == "page")

    def picked(self):
        return [*self.at(), said("Remark."), line("The list of remarks is open|Choose a window"), {"mclick": ".dive-press"},
                line("The window is chosen|Say “snap”", LITTLE)]

    def test_remarks_with_pictures_become_a_draft(self):
        got = self.page(*self.picked(), said("Remark: the label is small, snap"), line("Snapped, 1 in all|The label is small", LITTLE),
                        said("Also: the gap is wide"), line("No. 2 has no picture|Say “snap”", LITTLE),
                        said("Snap"), line("Snapped, 2 in all|The gap is wide", LITTLE),
                        said("That's all for billing"), D.mode("answer", 9000), {"until": "D.runner.state().mode === 'done'", "ms": 9000},
                        {"eval": "[location.hash, document.getElementById('msg').value, document.querySelectorAll('#main .pchip img').length, P.notes()]"},
                        {"eval": f"({COLOR}(document.querySelector('#main .pchip img').src).then((c) => {{ window.color = c; }}), 1)"}, {"until": "!!window.color", "ms": 5000}, {"eval": "color"},
                        {"eval": "D.undo().undone.join()"}, {"eval": "[document.getElementById('msg').value, document.querySelectorAll('#main .pchip').length, P.notes()]"})
        self.assertEqual(got[-6]["eval"], ["#/s/billing", "1. The label is small [Image #1]\n2. The gap is wide [Image #2]", 2, False])
        self.assertEqual(got[-3]["eval"], "100")   # the shop's red, not the hub's page
        self.assertEqual(got[-2]["eval"], "collect,open")
        self.assertEqual(got[-1]["eval"], ["", 0, True])

    def test_without_the_word_no_picture_is_kept(self):
        got = self.page(*self.picked(), said("Remark: the label is small, don't snap"), line("No. 1 has no picture|Say “snap”", LITTLE),
                        said("Open maps"), {"eval": "asked.map((x) => x[1]).join()"},
                        said("That's all for design"), {"until": "D.runner.state().mode === 'done'", "ms": 9000},
                        {"eval": "[document.getElementById('msg').value, document.querySelectorAll('#main .pchip').length]"})
        self.assertEqual(got[-1]["eval"], ["The label is small", 0])

    def test_the_list_goes_by_voice_with_its_pictures(self):
        self.ev("core.started", None, i18n=1, spoken=1)
        # no core runs here: its answer that the message has arrived is played
        accepted = """(window.f1 = fetch, window.fetch = (u, o) => String(u.url || u).includes('/api/send/receipt')
          ? Promise.resolve(new Response('{"receipt":"accepted"}', { headers: { 'content-type': 'application/json' } })) : f1(u, o), 1)"""
        chips = "document.querySelectorAll('#main .pchip').length"
        got = self.page(*self.picked(), {"until": "(D.hub.snapshot().features || []).includes('message.spoken')", "ms": 5000}, {"eval": accepted},
                        said("Remark: the label is small, snap"), line("Snapped, 1 in all|The label is small", LITTLE), said("That's all for billing"),
                        {"until": "D.runner.state().mode === 'done'", "ms": 9000},
                        # one more file by hand goes too: what stands in the field is what is sent
                        {"eval": "(import('/static/js/attachments.js').then((m) => m.addFiles('billing', [new File(['x'], 'x.txt')])), 1)"},
                        {"until": f"{chips} === 2", "ms": 4000}, {"until": "!document.querySelector('#main .pchip.up, #main .pchip[data-up]')", "ms": 4000}, {"sleep": 700},
                        said("send"), {"until": f"{SMALL}.querySelector('.dive').dataset.mode === 'sending'", "ms": 5000}, {"eval": f"[{SMALL}.querySelector('.dive-goes').textContent, document.querySelector('.dive-told').textContent]"},
                        {"until": f"{chips} === 0", "ms": 9000}, {"eval": f"[document.getElementById('msg').value, {LITTLE}]"})
        self.assertEqual(got[-3]["eval"], ["billing: The label is small [Image #1]", "Pictures: 2"])   # to whom and what goes; the remark's picture and the file added by hand
        self.assertEqual(got[-1]["eval"][0], "")
        (data,) = self.sent()
        self.assertEqual((data["to"], "The label is small [Image #1]" in data["text"], data["spoken"], len(data["attachments"])), ("billing", True, "sent", 2))

    def test_what_is_said_after_a_remark_is_the_next_one_and_the_model_tells_whose_the_list_is(self):
        got = self.page(*self.at(), said("Remark: the label is small"), said("The gap is wide as well"),
                        line("No. 2 has no picture|Choose a window"), said("Give them to the design people"), {"eval": "(window.line('pass design'), 1)"},
                        {"until": "D.runner.state().mode === 'done'", "ms": 9000},
                        {"eval": f"[document.getElementById('msg').value, D.draft?.name, D.draft?.text === document.getElementById('msg').value, ({LINE}).split('|')[0]]"},
                        # with no list there is nothing to hand over: the model's word for it does nothing
                        said("Give them to billing"), {"eval": "(window.line('pass hub'), 1)"}, {"sleep": 400}, {"eval": "[location.hash, asked.length]"})
        self.assertEqual(got[-5]["eval"], ["1. The label is small\n2. The gap is wide as well", "design", True, "The remarks are in the field"])
        self.assertEqual(got[-1]["eval"], ["#/s/design", 2])

    def test_a_remark_in_the_words_of_a_question_is_not_lost(self):
        # without a list it is the model's; with one begun it is the next remark
        got = self.page(*self.at(), said("Is it me or the header is too dark"), {"eval": "asked.length"}, said("Remark: the button is small"), {"sleep": 300}, said("Is it me or the header is too dark"),
                        {"until": f"({LINE}).startsWith('No. 2')", "ms": 3000}, {"eval": "asked.map((x) => x[1]).join()"})
        self.assertTrue(got[-2]["until"], got)
        self.assertEqual(got[-1]["eval"], "Is it me or the header is too dark")

    def test_taking_back_a_snap_that_took_nothing_keeps_the_remark(self):
        got = self.page(*self.at(), said("Remark: the label is small"), {"sleep": 500}, said("Snap"), {"sleep": 500}, said("undo"), {"sleep": 200}, said("That's all for design"),
                        {"until": "document.getElementById('msg').value !== ''", "ms": 6000}, {"eval": "import('/static/js/state.js').then((m) => { window.dic = m.S.dictated.design; }), 1"},
                        {"until": "!!window.dic", "ms": 3000}, {"eval": "[document.getElementById('msg').value, dic]"})
        self.assertEqual(got[-1]["eval"], ["The label is small"] * 2)   # and the list is marked as dictated: sent by the button it answers no card

    def test_two_remarks_in_a_row_keep_their_own_pictures(self):
        # the text comes a second or two after its words: by then the frame of the next ones may be there
        blue = threading.Thread(target=self.blue_when_asked, daemon=True)
        blue.start()
        got = self.page(*self.picked(), js("(D.hear.speech(true), D.hear.speech(false), window.next = 1)"),
                        {"eval": f"""(window.seen = 0, setInterval(() => {{ const c = new OffscreenCanvas(1, 1).getContext('2d'); c.drawImage({SMALL}.querySelector('video'), 0, 0, 1, 1);
                          const [r, , b] = c.getImageData(0, 0, 1, 1).data; if (b > 128 && r < 128) window.seen = 1; }}, 50), 1)"""},
                        {"until": "seen === 1", "ms": 15000}, {"sleep": 700}, js("(D.hear.speech(true), D.hear.speech(false))"), {"sleep": 100},
                        js("D.hear.final('Remark: the header is off, snap')"), {"sleep": 700}, js("D.hear.final('Remark: the footer is off, snap')"), {"sleep": 700},
                        said("That's all for billing"), {"until": "document.querySelectorAll('#main .pchip img').length === 2 && D.runner.state().mode === 'done'", "ms": 9000},
                        {"eval": f"(Promise.all([...document.querySelectorAll('#main .pchip img')].map((i) => {COLOR}(i.src))).then((c) => {{ window.colors = c.join(); }}), 1)"},
                        {"until": "!!window.colors", "ms": 5000}, {"eval": "colors"})
        self.assertEqual(got[-1]["eval"], "100,001")   # red for the header, blue for the footer

    def blue_when_asked(self):
        end = time.time() + 40
        while time.time() < end and self.tell(self.home, "window.next") != 1:
            time.sleep(0.2)
        self.tell(self.site, "document.body.style.background = 'rgb(0,0,255)'")

    def tell(self, tab, code):
        """The value of code in a tab, next to the steps that go in the hub's one."""
        ask = f"""const w = new WebSocket((await (await fetch('http://127.0.0.1:{self.cdp}/json')).json()).find((x) => x.id === '{tab}').webSocketDebuggerUrl);
          await new Promise((r) => {{ w.onopen = r; }}); w.send(JSON.stringify({{ id: 1, method: 'Runtime.evaluate', params: {{ expression: {json.dumps(code)} }} }}));
          console.log(JSON.stringify(JSON.parse((await new Promise((r) => {{ w.onmessage = r; }})).data).result.result.value ?? null)); w.close();"""
        return json.loads(subprocess.run([E.NODE, "--input-type=module", "-e", ask], capture_output=True, text=True, timeout=20).stdout or "null")

    def test_the_small_window_closed_stops_the_pictures(self):
        got = self.page(*self.picked(), {"eval": f"(window.v = {SMALL}.querySelector('video').srcObject.getVideoTracks()[0], v.readyState)"},
                        {"eval": "(documentPictureInPicture.window.close(), 1)"}, line("No more pictures|Choose a window"),
                        {"eval": "[v.readyState, P.seen(), D.on]"}, said("Remark: the label is small, snap"), line("No. 1 has no picture|Choose a window"),
                        {"mclick": ".dive-press"}, line("No. 1 has no picture|Say “snap”", LITTLE), said("Snap"), line("Snapped, 1 in all|The label is small", LITTLE))
        self.assertIn("live", [g.get("eval") for g in got])
        self.assertIn(["ended", False, True], [g.get("eval") for g in got])

    def test_the_page_behind_is_drawn_while_the_small_window_is_seen_and_not_after(self):
        # a tab in the background draws nothing (js/unseen.js); under the small window the voice goes on and works on the page
        shown = "document.body.innerText.includes(%s)"
        watched = "document.documentElement.hasAttribute('data-hub-watched')"
        self.page(*self.picked(), {"eval": HIDE % "true"})
        urllib.request.urlopen(f"http://127.0.0.1:{self.cdp}/json/close/{self.site}", timeout=10).close()   # the steps go to the hub's tab alone
        self.ev("session.said", "design", text="written under the small window")
        got = self.page({"until": shown % "'written under the small window'", "ms": 6000}, {"eval": watched},
                        js("D.runner.start([D.acts.open('billing')])"),
                        {"until": "location.hash === '#/s/billing' && !!document.querySelector('#main form.composer')", "ms": 8000},
                        {"eval": f"[document.hidden, D.on, P.seen(), {SMALL}.querySelector('.dive-first').textContent !== '']"})
        self.assertTrue(got[0]["until"], "the page behind the small window is not drawn")
        self.assertTrue(got[1]["eval"])
        self.assertTrue(got[3]["until"], "a step of the voice did not reach the page")
        self.assertEqual(got[4]["eval"], [True, True, True, True])
        # another window over the small one: nobody sees either; seen again, it shows what came meanwhile, with no new event
        over = ("(() => { const d = documentPictureInPicture.window.document; Object.defineProperty(d, 'visibilityState', { configurable: true, get: () => '%s' });"
                " d.dispatchEvent(new Event('visibilitychange')); return 1; })()")
        self.page({"eval": over % "hidden"})
        self.ev("session.said", "billing", text="written with the small window covered")
        covered = shown % "'written with the small window covered'"
        back = self.page({"sleep": 1500}, {"eval": covered}, {"eval": over % "visible"}, {"until": covered, "ms": 5000}, {"eval": watched})
        self.assertEqual([back[1]["eval"], back[3]["until"], back[4]["eval"]], [False, True, True])
        got = self.page({"eval": "(documentPictureInPicture.window.close(), 1)"}, {"until": "!P.seen()"}, {"sleep": 300}, {"eval": watched})
        self.assertFalse(got[-1]["eval"])
        self.ev("session.said", "billing", text="written with nobody looking")
        got = self.page({"sleep": 1500}, {"eval": shown % "'written with nobody looking'"}, {"eval": HIDE % "false"},
                        {"until": shown % "'written with nobody looking'", "ms": 6000}, {"eval": LINE}, {"eval": "D.on"})
        self.assertFalse(got[1]["eval"])
        self.assertTrue(got[3]["until"])
        self.assertTrue(got[-1]["eval"], "the voice went off with the tab")

    def test_the_window_that_was_captured_is_gone(self):
        self.page(*self.picked())
        urllib.request.urlopen(f"http://127.0.0.1:{self.cdp}/json/close/{self.site}", timeout=10).close()
        got = self.page(line("No more pictures|Choose a window", LITTLE), line("No more pictures|Choose a window"),
                        {"eval": f"[{SMALL}.querySelector('.dive-face').hidden, P.seen()]"})
        self.assertEqual(got[-1]["eval"], [True, True])

    def test_the_page_does_not_reload_by_itself_while_it_has_pictures(self):
        held = {"eval": "document.documentElement.getAttribute('data-hub-hold')"}
        got = self.page(*self.picked(), held, said("Remark: the label is small, snap"),
                        {"until": "document.documentElement.getAttribute('data-hub-hold') === 'remarks'", "ms": 6000}, {"mclick": ".dive-off"}, {"sleep": 200}, held)
        self.assertTrue(got[-4]["until"])
        self.assertEqual([g["eval"] for g in got if "eval" in g][-1], None)   # the voice is off: an update of the hub goes on

    def test_the_page_is_held_while_the_pictures_go_to_the_field(self):
        held = {"eval": "document.documentElement.getAttribute('data-hub-hold')"}
        slow = """(() => { const was = OffscreenCanvas.prototype.convertToBlob;
          OffscreenCanvas.prototype.convertToBlob = function (o) { return new Promise((go) => { window.ready = () => go(was.call(this, o)); }); }; return 1; })()"""
        got = self.page(*self.picked(), {"eval": slow}, said("Remark: the label is small, snap"), line("Snapped, 1 in all|The label is small", LITTLE),
                        said("That's all for billing"), {"until": "!P.notes()", "ms": 6000}, {"eval": "(P.show({}), 1)"}, held,
                        {"eval": "(ready(), 1)"}, {"until": "document.querySelectorAll('#main .pchip').length === 1", "ms": 9000}, held)
        self.assertEqual([g["eval"] for g in got if "eval" in g][-3], "remarks")   # out of the list, not in the field yet
        self.assertEqual(got[-1]["eval"], None)   # in the field the page holds them as any attached file

    def test_the_hold_of_another_plugin_is_left_alone(self):
        got = self.page(*self.picked(), {"eval": "(document.documentElement.setAttribute('data-hub-hold', 'my-draft'), 1)"},
                        said("Remark: the label is small, snap"), line("Snapped, 1 in all|The label is small", LITTLE),
                        {"eval": "(document.documentElement.removeAttribute('data-hub-hold'), P.show({}), document.documentElement.getAttribute('data-hub-hold'))"},
                        {"eval": "(document.documentElement.setAttribute('data-hub-hold', 'my-draft'), 1)"}, {"mclick": ".dive-off"}, {"sleep": 200},
                        {"eval": "document.documentElement.getAttribute('data-hub-hold')"})
        self.assertEqual([g["eval"] for g in got if "eval" in g][-3::2], ["remarks", "my-draft"])

    def test_the_mode_off_lets_go_of_the_window_and_comes_back_from_there(self):
        got = self.page(*self.picked(), {"eval": f"(window.v = {SMALL}.querySelector('video').srcObject.getVideoTracks()[0], 1)"}, {"mclick": ".dive-off"},
                        line("The microphone is off|Turn it on", LITTLE), {"eval": f"[v.readyState, D.on, {SMALL}.querySelector('.dive-face').hidden]"},
                        {"eval": f"({SMALL}.querySelector('.dive-press').click(), D.on)"}, line("No more pictures|Choose a window", LITTLE))
        self.assertEqual([g["eval"] for g in got if "eval" in g][-2:], [["ended", False, True], True])

    def test_a_browser_without_the_small_window_says_so_and_keeps_the_words(self):
        got = self.page(*self.at(), {"eval": "(delete window.documentPictureInPicture, 1)"}, said("Remark: the label is small, snap"),
                        line("Written down, 1 in all|No pictures here: the small window works in Chrome, Edge and Firefox on a computer"),
                        {"eval": "document.querySelectorAll('.dive-press').length"}, said("That's all for design"),
                        {"until": "D.runner.state().mode === 'done'", "ms": 9000}, {"eval": "document.getElementById('msg').value"})
        self.assertEqual([g["eval"] for g in got if "eval" in g][-3:], [0, True, "The label is small"])

    def test_a_first_frame_that_was_lost_is_asked_for_again(self):
        # the first stream given to the video is an empty one: no frame ever comes from it
        lost = """(window.given = 0, window.real = Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype, 'srcObject'),
          Object.defineProperty(HTMLMediaElement.prototype, 'srcObject', { configurable: true, get() { return real.get.call(this); },
            set(s) { real.set.call(this, s && !given++ ? new MediaStream() : s); } }), 1)"""
        got = self.page(*self.at(), {"eval": lost}, said("Remark."), {"mclick": ".dive-press"}, line("The window is chosen|Say “snap”", LITTLE),
                        said("Remark: the label is small, snap"), line("Snapped, 1 in all|The label is small", LITTLE), {"eval": "given"})
        self.assertGreaterEqual(got[-1]["eval"], 2)
        self.assertTrue(got[-2]["until"])

    def test_the_small_window_has_the_colors_of_the_page(self):
        # Chrome tells the small window that the system is dark while the page is told it is light
        for theme in ("classic", "clean"):
            with self.subTest(theme):
                got = self.page({"go": "about:blank"}, {"local": {"hub.theme": json.dumps({"id": f"core:{theme}"})}}, *self.picked(), {"sleep": 300},
                                {"eval": f"[document, {SMALL}].map((d) => d.defaultView.getComputedStyle(d.body)).map((c) => c.backgroundColor + c.color)"},
                                {"eval": "(documentPictureInPicture.window.close(), sessionStorage.clear(), 1)"})
                self.assertEqual(*got[-2]["eval"])

    def test_what_is_about_to_leave_stands_in_the_small_window_with_the_same_keys_and_presses(self):
        self.ev("core.started", None, i18n=1, spoken=1)
        key = "%s.dispatchEvent(new (%s.defaultView.KeyboardEvent)('keydown', { key: '%%s', bubbles: true, cancelable: true }))" % (SMALL, SMALL)
        press = SMALL + ".querySelector('%s').click()"
        slow = json.loads(json.dumps(self.picked()).replace("window.leaves ?? 200", "20000"))   # nothing goes by its time here
        for how, act, went in (("Tab", key % "Tab", 1), ("Esc", key % "Escape", 0), ("Send", press % ".dive-go", 1), ("Cancel", press % ".dive-cancel", 0)):
            with self.subTest(how):
                got = self.page(*slow, D.WIRE, said("Tell maps to count the north"), {"eval": "(line('pass maps | count the north'), 1)"}, {"until": f"!!{SMALL}.querySelector('.dive-go')", "ms": 5000}, {"sleep": 300},
                                {"eval": f"[{SMALL}.querySelector('.dive-goes').textContent, sent.length]"}, js(act), {"sleep": 1200},
                                {"eval": f"[sent.length, !!{SMALL}.querySelector('.dive-go'), !!document.querySelector('.dive-go')]"}, {"eval": "(documentPictureInPicture.window.close(), sessionStorage.clear(), 1)"})
                self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)], [["maps: count the north", 0], [went, False, False]])

    def test_a_picture_that_did_not_reach_the_hub_brings_the_list_back(self):
        got = self.page(*self.picked(), said("Remark: the label is small, snap"), line("Snapped, 1 in all|The label is small", LITTLE),
                        {"eval": "(window.f0 = fetch, window.fetch = (u, o) => String(u.url || u).includes('upload') ? Promise.reject(new TypeError('x')) : f0(u, o), 1)"},
                        said("That's all for design"), {"until": "D.runner.state().mode === 'stopped'", "ms": 20000},
                        {"eval": f"[document.getElementById('msg').value, document.querySelectorAll('#main .pchip').length, P.notes(), {LINE}]"},
                        {"eval": "(window.fetch = f0, 1)"}, said("That's all for design"), {"until": "D.runner.state().mode === 'done'", "ms": 9000},
                        {"eval": "document.getElementById('msg').value"})
        self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)][-1],
                         ["", 0, True, "Opened design, the remarks are not in the field|"])
        self.assertEqual(got[-1]["eval"], "The label is small [Image #1]")

    def test_the_words_outlive_a_reload_and_the_strip_says_the_pictures_did_not(self):
        got = self.page(*self.picked(), said("Remark: the label is small, snap"), line("Snapped, 1 in all|The label is small", LITTLE),
                        *self.at(), line("The pictures are gone, the words are here|Choose a window"), said("That's all for design"),
                        {"until": "D.runner.state().mode === 'done'", "ms": 9000}, {"eval": "document.getElementById('msg').value"})
        self.assertEqual(got[-1]["eval"], "The label is small")


def load_tests(loader, standard, pattern):
    return unittest.TestSuite([Shots(n) for n in loader.getTestCaseNames(Shots) if n in vars(Shots)])


if __name__ == "__main__":
    unittest.main()

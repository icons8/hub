"""What the page says of the keyboard and of the Hub's own sign is true.

"Esc: stop" in the row of a running turn is there only while Esc does stop the turn: not on a touch screen, which has no such
key, and not while voice control is on, which takes Esc for itself. The chat's header wears the same picture as the row of
the list. With HUB_TEST_SHOTS (a folder): both places as pictures, Classic and Clean, light and dark, 390 and 1300."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import unittest
from unittest import mock

from tests import test_web_e2e as E
from tests.test_phone_exits_e2e import APP

SHOTS = os.environ.get("HUB_TEST_SHOTS")
LOOKS = ("core:classic", "core:clean")
# the row of the turn: is the hint about Esc seen, and the box of the row
ROW = """(() => { const h = [...document.querySelectorAll('main .row.working .muted')].find((n) => n.textContent.includes('Esc')), w = document.querySelector('main .row.working');
  const r = w.getBoundingClientRect(), on = (n) => n.checkVisibility({ visibilityProperty: true });
  return { seen: !!h && on(h), marks: [...w.querySelectorAll('.clean-sep')].filter(on).length, box: [r.x, r.y, r.width, r.height] }; })()"""
# the picture of a chat's header in Clean: [the box, the emoji's size, the picture]
HEAD = """(() => { const n = document.querySelector('main > .head h2 .head-av'), c = getComputedStyle(n); return [n.offsetWidth, n.offsetHeight, c.fontSize, c.backgroundImage.split('/').pop()]; })()"""
READY = {"until": "!!document.querySelector('main .row.working') && document.readyState === 'complete'", "ms": 15000}
VOICE = {"eval": "document.documentElement.classList.toggle('dive-on')"}   # what voice control does (bundled/dive/main.js turn)


class PageHints(E.PageInChrome):
    def setUp(self):
        super().setUp()
        for name, kind in (("hub", "hub"), ("maps", None)):
            self.ev("session.requested", name, session_id="s-" + name, cwd="/w", **({"kind": kind} if kind else {}), **self.OWNER)
            self.ev("session.started", name, session_id="s-" + name)
            self.ev("session.said", name, text="Noted: the map stays on the old server.")

    def go(self, name, look, app=False):
        return {"go": f"http://127.0.0.1:{self.port}/#/s/{name}", "look": None,
                "init": f"localStorage.setItem('hub.theme', JSON.stringify({{id: '{look}'}}));" + (APP if app else "")}

    def works(self, name="maps"):
        self.ev("turn.started", name, marker=None, prompt_head="x")

    def test_a_touch_screen_has_no_hint_about_esc(self):
        self.works()
        for look in LOOKS:
            for app in (True, False):
                with self.subTest(look=look, app=app):
                    got = self.page({"touch": False}, {"size": [390, 844]}, {"go": "about:blank", "look": None}, self.go("maps", look, app), READY,
                                    {"eval": ROW}, {"touch": True}, {"eval": ROW})
                    self.assertTrue(got[5]["eval"]["seen"], ("a mouse and a keyboard: the hint stays", got))
                    self.assertFalse(got[7]["eval"]["seen"], got)
                    if look == "core:clean":
                        self.assertEqual([got[n]["eval"]["marks"] for n in (5, 7)], [2, 1], ("the dot before the hint goes with it", got))

    def test_the_hint_goes_and_comes_back_with_voice_control_and_the_row_stands_still(self):
        self.works()
        for look in LOOKS:
            with self.subTest(look=look):
                got = self.page({"touch": False}, {"go": "about:blank", "look": None}, self.go("maps", look), READY, {"sleep": 600}, {"eval": ROW},
                                VOICE, {"eval": ROW}, VOICE, {"eval": ROW})
                before, on, off = (got[n]["eval"] for n in (5, 7, 9))
                self.assertEqual([before["seen"], on["seen"], off["seen"]], [True, False, True], got)
                self.assertEqual(before["box"], on["box"], got)
                if look == "core:clean":
                    self.assertEqual([before["marks"], on["marks"], off["marks"]], [2, 1, 2], got)

    def test_the_phone_apps_head_wears_the_picture_of_the_list(self):
        """Clean's list drew the Hub's sign, the header of its chat the core's emoji: the sign was put on it, but no style drew it."""
        def look(name):
            return self.page({"size": [390, 844]}, {"touch": True}, {"go": "about:blank", "look": None}, self.go(name, "core:clean", True),
                             {"until": "!!document.querySelector('main > .head h2 .head-av:is([data-clean-av], [data-clean-kit])')", "ms": 9000}, {"eval": HEAD})[-1]["eval"]
        self.assertEqual(look("hub"), [32, 32, "0px", 'hub.png")'])
        self.ev("session.iconed", "hub", icon="\U0001F3A8", channel="web", owner=True)   # the owner's own pick stays
        self.settle()
        got = look("hub")
        self.assertEqual(got[:2], [32, 32], got)
        self.assertRegex(got[3], r"^clay-.*\.png")

    def shoot(self, tag):
        for look in LOOKS:
            for theme in ("light", "dark"):
                for width in (390, 1300):
                    phone = width == 390
                    base = os.path.join(SHOTS, f"{tag}-{look[5:]}-{theme}-{width}")
                    start = ({"touch": phone}, {"size": [width, 844], "scheme": theme}, {"go": "about:blank", "look": None})
                    lst = [{"eval": "location.hash = '#/sessions', 1"}, {"sleep": 900}, {"shot": base + "-list.png", "width": width, "height": 844, "theme": theme}] if phone else []
                    self.page(*start, self.go("hub", look, phone), READY, {"sleep": 1200},
                              {"shot": base + "-chat.png", "width": width, "height": 844, "theme": theme}, *([] if phone else [VOICE, {"sleep": 200},
                               {"shot": base + "-voice.png", "width": width, "height": 844, "theme": theme}]), *lst)

    def test_shots(self):
        if not SHOTS:
            self.skipTest("HUB_TEST_SHOTS: a folder for the pictures")
        cfg = os.path.join(self.state, "hub-lang.json")
        with open(cfg, "w") as f:
            json.dump({"update": {"enabled": False}, "language": "ru"}, f)
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": cfg})
        env.start()
        self.addCleanup(env.stop)
        self.works("hub")
        self.settle()
        self.hub_speaks("ru")
        self.shoot(os.environ.get("HUB_TEST_SHOTS_TAG", "now"))


def load_tests(loader, standard, pattern):
    """Only its own tests: the class inherits the page's whole suite, which runs in tests.test_web_e2e."""
    return unittest.TestSuite(PageHints(n) for n in PageHints.__dict__ if n.startswith("test"))


if __name__ == "__main__":
    unittest.main()

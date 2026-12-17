"""The bundled plugin "Components" (a catalog of the page's controls as they are today): shipped but off until the owner turns
it on; once on, a view with a tree "Group / Component" and one story for every value of every prop, each drawn in a light
and a dark frame side by side. The first PR of the hub.ui series: nothing on the page changes for a hub that leaves it off."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import unittest
from unittest import mock

from core import version
from modules.market import market
from modules.web import server
from tests.test_web_e2e import PageInChrome

NAMES = ["Button", "Badge", "Switch", "Dropdown", "Empty", "Alert"]


class ComponentsCatalog(PageInChrome):
    def config(self, extensions=None):
        cfg = os.path.join(self.state, "hub.json")
        with open(cfg, "w") as f:
            json.dump({"extensions": extensions or {}}, f)
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": cfg})
        env.start()
        self.addCleanup(env.stop)
        self.seed()

    def clean(self):
        """Steps that open the catalog in Clean, light (a new profile starts in the earlier look)."""
        base = f"http://127.0.0.1:{self.port}/"
        return [{"go": base + "#/theme/core:clean-light"}, {"sleep": 400}, {"go": "about:blank"}, {"go": base + "#/x/components"}]

    def plugins(self):
        return {p["name"]: p for p in json.loads(self.req("GET", "/api/snapshot")[1])["plugins"]}

    def test_it_ships_valid_and_stays_off_until_turned_on(self):
        with open(os.path.join(server.BUNDLED, "components", "hub-plugin.json")) as f:
            raw = json.load(f)
        man = market.valid(dict(raw))
        self.assertEqual((man["name"], man["web"], man["missing"]), ("components", "main.js", []))
        self.assertIs(raw["default_off"], True)
        self.assertEqual(version.compat(man["hub"])[0], "ok")
        self.config()
        self.assertTrue(self.plugins()["components"]["disabled"])
        self.assertEqual(self.req("GET", "/ext/components/main.js")[0], 404)
        self.assertEqual(self.req("POST", "/api/plugins/toggle", {"name": "components", "enabled": True})[0], 200)
        self.assertEqual(self.req("GET", "/ext/components/main.js")[0], 200)
        self.assertEqual(self.req("GET", "/ext/components/stories.js")[0], 200)

    def test_every_value_of_every_prop_has_a_story_in_a_light_and_a_dark_frame(self):
        self.config({"components": {"enabled": True}})
        steps = [*self.clean(), {"until": "!!document.querySelector('.cat-item')"},
                 {"eval": "document.documentElement.classList.contains('th-clean')"}]
        for name in NAMES:
            steps += [{"eval": f"[...document.querySelectorAll('.cat-item')].find((b) => b.textContent === '{name}').click(); 1"},
                      {"until": f"document.querySelector('.cat-title')?.textContent.endsWith('/ {name}')"},
                      {"eval": "[...document.querySelectorAll('.cat-story')].map((s) => [s.dataset.story, "
                               "[...s.querySelectorAll('.cat-frame')].map((f) => f.dataset.scheme + ':' + (f.firstElementChild ? 1 : 0))])"}]
        steps += [{"errors": 800}]
        got = self.page(*steps)
        self.assertTrue(got[5]["eval"], "the catalog is drawn in Clean, the look the default theme has")
        self.assertEqual(got[-1]["errors"], [])
        seen = []
        for i, name in enumerate(NAMES):
            stories = got[8 + i * 3]["eval"]
            self.assertTrue(stories, name)
            for story, frames in stories:
                self.assertTrue(story.split("/")[1] == name, story)
                self.assertEqual(frames, ["light:1", "dark:1"], story)
            seen += [s for s, _ in stories]
        self.assertEqual(len(seen), len(set(seen)), "a story per value, none twice")
        for story in ("common/Button/kind=primary", "common/Button/kind=danger", "common/Badge/pill data-s=stopped",
                      "data-entry/Switch/checked=true", "data-entry/Dropdown/menu=.gpop", "feedback/Alert/tone=info"):
            self.assertIn(story, seen)

    def test_the_dark_frame_is_dark_in_a_light_page_and_the_bands_are_one_tone_as_today(self):
        self.config({"components": {"enabled": True}})
        paint = ("(() => { const c = (story, sel) => [...document.querySelectorAll(`[data-story='${story}'] .cat-frame`)]"
                 ".map((f) => getComputedStyle(f.querySelector(sel)).backgroundColor); return %s; })()")
        got = self.page(*self.clean(), {"until": "!!document.querySelector('.cat-item')"},
                        {"eval": paint % "c('common/Button/kind=primary', '.btn')"},
                        {"eval": "document.querySelectorAll('.cat-item').forEach((b) => b.textContent === 'Alert' && b.click()); 1"},
                        {"until": "!!document.querySelector(\"[data-story='feedback/Alert/tone=warn']\")"},
                        {"eval": paint % "['warn', 'ok', 'bad', 'info'].map((t) => c('feedback/Alert/tone=' + t, '.sp-alert'))"})
        light, dark = got[5]["eval"]
        self.assertNotEqual(light, dark, "the same button, two schemes")
        tones = got[8]["eval"]
        self.assertEqual(len({json.dumps(t) for t in tones}), 1, "today every band is one colour whatever its class")


def load_tests(loader, standard, pattern):
    return unittest.TestSuite(ComponentsCatalog(n) for n in ComponentsCatalog.__dict__ if n.startswith("test_"))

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

NAMES = ["Button", "Badge", "Switch", "Dropdown", "Empty", "Alert", "hub.ui.button", "hub.ui.iconButton"]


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
        """Steps that open the catalog in Clean, light (a new profile starts in the earlier look): the choice is in the
        browser before the page loads, so a slow machine has no moment to miss. Four steps: the tests count from them."""
        return [{"local": {"hub.theme": '{"id":"core:clean-light"}'}}, {"go": "about:blank"},
                {"go": f"http://127.0.0.1:{self.port}/#/x/components"},
                {"until": "!!document.querySelector('.cat-item')", "ms": 20000}]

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

    def test_a_story_of_a_settings_row_or_menu_is_drawn_with_the_settings_look(self):
        # the rules of .sp-row, .sp-link and .sp-menu hold only inside .set-page: a story outside it would show a bare list
        self.config({"components": {"enabled": True}})
        outside = ("[...document.querySelectorAll('.cat-frame :is(.sp-row, .sp-link, .sp-menu, .sp-menu-list, .sp-menu-item)')]"
                   ".filter((e) => !e.closest('.set-page')).map((e) => e.className)")
        steps = [*self.clean(), {"until": "!!document.querySelector('.cat-item')"}]
        for name in NAMES:
            steps += [{"eval": f"[...document.querySelectorAll('.cat-item')].find((b) => b.textContent === '{name}').click(); 1"},
                      {"until": f"document.querySelector('.cat-title')?.textContent.endsWith('/ {name}')"}, {"eval": outside}]
        steps += [{"eval": "[...document.querySelectorAll('.cat-item')].find((b) => b.textContent === 'Dropdown').click(); 1"},
                  {"until": "!!document.querySelector('.cat-frame .sp-menu-list')"},
                  {"eval": "(() => { const l = getComputedStyle(document.querySelector('.cat-frame .sp-menu-list'));"
                           " return [l.position, getComputedStyle(document.querySelector('.cat-frame .sp-menu-item')).display]; })()"}]
        got = self.page(*steps)
        for i, name in enumerate(NAMES):
            self.assertEqual(got[7 + i * 3]["eval"], [], f"{name}: a part of Settings is drawn outside .set-page")
        self.assertEqual(got[-1]["eval"][0], "absolute", "the open menu of a settings row is a floating list")

    def switch(self, theme):
        """A step that chooses a built-in theme the way the page does: the saved choice applied, then the event the core listens to."""
        return {"eval": f"(localStorage.setItem('hub.theme', JSON.stringify({{ id: '{theme}' }})), import('/static/js/themes.js')"
                        ".then((m) => { m.applySavedTheme(); window.dispatchEvent(new CustomEvent('hub-theme')); }), 1)"}

    def test_the_catalog_is_drawn_again_when_the_theme_changes_under_an_open_view(self):
        self.config({"components": {"enabled": True}})
        frames = ("[...document.querySelector('.cat-story').querySelectorAll('.cat-frame')]"
                  ".map((f) => [f.dataset.scheme || '', f.style.length > 4 ? 'tokens' : 'plain'].join(':'))")
        note = "!!document.querySelector('.cat-note')"
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/x/components"}, {"until": "!!document.querySelector('.cat-item')"},
                        self.switch("core:classic"), {"until": note}, {"eval": frames},
                        self.switch("core:clean-light"), {"until": f"!{note}"}, {"eval": frames},
                        self.switch("core:clean-dark"), {"until": "document.documentElement.classList.contains('th-clean-dark')"},
                        {"sleep": 300}, {"eval": f"[{note}, {frames}]"},
                        self.switch("core:classic"), {"until": note}, {"eval": frames}, {"errors": 800})
        self.assertEqual(got[4]["eval"], [":plain"], "Classic: one frame and the note")
        self.assertEqual(got[7]["eval"], ["light:tokens", "dark:tokens"], "Clean after a switch, no reload")
        self.assertEqual(got[11]["eval"], [False, ["light:tokens", "dark:tokens"]], "the dark Clean page keeps both frames")
        self.assertEqual(got[14]["eval"], [":plain"], "back in Classic the frames let go of Clean's tokens")
        self.assertEqual(got[-1]["errors"], [])

    def test_tokens_survive_a_selector_the_split_cannot_read_a_feature_the_page_lacks_and_a_late_rule(self):
        self.config({"components": {"enabled": True}})
        css = ("html.th-clean .zz:where(:not(.a, .b)) { color: red }\n"
               ".nope, html.th-clean { --probe-list: 1 }\n"
               ":is(.nope, html.th-clean) { --probe-is: 1 }\n"
               "html.th-clean { --probe-after: 1 }\n"
               "@supports (display: grid) { html.th-clean { --probe-yes: 1 } }\n"
               "@supports not (display: grid) { html.th-clean { --probe-no: 1 } }\n"
               "@supports (display: grid) { @media (min-width: 1px) { html.th-clean { --probe-nested: 1 } } }\n"
               "html.th-clean.th-clean-dark { --probe-dark: 1 }")
        mount = (f"(() => {{ const s = document.createElement('style'); s.textContent = {json.dumps(css)}; document.head.append(s);"
                 " window.__m = null; import('/ext/components/tokens.js').then((m) => { window.__m = m; }); return 1; })()")
        read = ("(() => { const m = window.__m; const names = (d) => m.tokens(d).map(([k]) => k).filter((k) => k.startsWith('--probe'));"
                " const before = names(false), dark = names(true); const s = document.createElement('style');"
                " s.textContent = 'html.th-clean { --probe-late: 1 }'; document.head.append(s);"
                " return { light: before, dark, late: names(false), split: m.selectors('.a:where(:not(.b, .c)), d, [x=\\'y,z\\']') }; })()")
        got = self.page(*self.clean(), {"until": "!!document.querySelector('.cat-item')"}, {"eval": mount},
                        {"until": "!!window.__m"}, {"eval": read}, {"errors": 800})
        r = got[-2]["eval"]
        self.assertEqual(r["light"], ["--probe-list", "--probe-is", "--probe-after", "--probe-yes", "--probe-nested"])
        self.assertEqual(r["dark"], r["light"] + ["--probe-dark"], "the dark rule is for the dark frame only")
        self.assertEqual(r["late"], r["light"] + ["--probe-late"], "a rule added after the first reading is read, nothing is remembered")
        self.assertEqual(r["split"], [".a:where(:not(.b, .c))", "d", "[x='y,z']"])
        self.assertEqual(got[-1]["errors"], [])

    def test_the_round_buttons_wear_the_icons_the_voice_button_draws(self):
        self.config({"components": {"enabled": True}})
        icon = ("(() => Object.fromEntries([...document.querySelectorAll(\"[data-story^='common/Button/shape=']\")]"
                ".map((s) => [s.dataset.story.split('=')[1], s.querySelector('.cat-frame .btn .icon')?.outerHTML || ''])))()")
        got = self.page(*self.clean(), {"until": "!!document.querySelector('.cat-story')"}, {"eval": icon}, {"errors": 800})
        icons = got[-2]["eval"]
        self.assertEqual(list(icons), ["round", "round quiet", "round send", "round mic", "round stop", "round stop (held)"])
        for story, name in (("round send", "send"), ("round mic", "mic"), ("round stop", "stop"), ("round stop (held)", "mic")):
            self.assertRegex(icons[story], rf"/{name}\.svg", story)
        self.assertNotIn("close", "".join(icons.values()), "no cross where the voice button draws a stop")
        self.assertEqual(got[-1]["errors"], [])


def load_tests(loader, standard, pattern):
    return unittest.TestSuite(ComponentsCatalog(n) for n in ComponentsCatalog.__dict__ if n.startswith("test_"))

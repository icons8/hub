"""How the components of hub.ui look and how their folder is laid out: every one has its function, test and stories and is in
hub.ui and in the catalog; its CSS is linked and acts only in Clean; with no CSS of the plugin's own the buttons look like the
core's. Dev only (tools/test.py DEV_ONLY): a hub's own edit of a button's CSS is no reason to roll an update back."""
import tests  # noqa: F401 — keep the machine's settings out
import re
import unittest

from tests.test_hub_ui import ROOT, UI, WithPlugins
from tests.test_web_e2e import PageInChrome

PARTS = sorted(p for p in UI.glob("*/*") if p.is_dir())   # a component is <group>/<name>/

LOOK = """(() => {
  const look = (id) => { const n = document.getElementById(id), c = getComputedStyle(n), r = n.getBoundingClientRect();
    return [r.width, r.height, c.color, c.backgroundColor, c.borderColor, c.borderRadius, c.padding, c.font, c.cursor].join(" | "); };
  // iconButton: "text" beside the magnifier of a chat's header, "filled" beside the core's plate with an icon alone
  const face = (n) => { const c = getComputedStyle(n), r = n.getBoundingClientRect(); return [r.width, r.height, c.color, c.backgroundColor, c.borderRadius].join(" | "); };
  const mark = (n) => { const c = getComputedStyle(n.querySelector(".icon")), r = n.querySelector(".icon").getBoundingClientRect(); return [r.width, r.height, c.color].join(" | "); };
  const twin = (cls, where) => { const b = document.createElement("button"); b.className = cls; b.append(document.querySelector("#find .icon").cloneNode(true)); where.append(b); return b; };
  const head = document.createElement("div"); head.className = "head"; document.querySelector("main").append(head);   // a view has no chat header
  const lupa = twin("btn quiet fs-lupa", head), plate = twin("btn small bus-icon", document.getElementById("find").parentNode);
  const icons = { text: [face(document.getElementById("find")), face(lupa)], textIcon: [mark(document.getElementById("find")), mark(lupa)],
    filled: [face(document.getElementById("find-filled")), face(plate)] };
  const box = (id) => { const r = document.getElementById(id).getBoundingClientRect(); return [r.width, r.height]; };
  const spin = document.querySelector("#busy > .spin-dot").getBoundingClientRect(), busy = document.getElementById("busy").getBoundingClientRect();
  return { icons, pairs: ["primary", "neutral", "danger", "text"].map((k) => [look(k), look("core-" + k)]), find: box("find"), busy: box("busy"), neutral: box("neutral"),
    label: getComputedStyle(document.querySelector("#busy > span:not(.spin-dot)")).opacity,
    off: Math.abs(spin.x + spin.width / 2 - busy.x - busy.width / 2), scheme: document.documentElement.className };
})()"""


class Files(unittest.TestCase):
    def test_every_component_is_whole_and_in_hub_ui_and_in_the_catalog(self):
        self.assertTrue(PARTS)
        index, stories = (UI / "index.js").read_text(encoding="utf-8"), (UI / "stories.js").read_text(encoding="utf-8")
        for p in PARTS:
            for ending in (".js", ".test.mjs", ".stories.js"):
                self.assertTrue((p / (p.name + ending)).is_file(), f"{p.name}: no {p.name}{ending}")
            rel = p.relative_to(UI).as_posix()
            self.assertIn(f'"./{rel}/{p.name}.js"', index)
            self.assertIn(f'"./{rel}/{p.name}.stories.js"', stories)

    def test_the_css_of_a_component_is_linked_after_clean_and_acts_only_in_clean(self):
        page = (UI.parent / "index.html").read_text(encoding="utf-8")
        for f in sorted(UI.rglob("*.css")):
            link = f'href="/static/ui/{f.relative_to(UI).as_posix()}"'
            self.assertIn(link, page)
            self.assertGreater(page.index(link), page.index("/static/clean/clean.css"))
            css = re.sub(r"/\*.*?\*/", "", f.read_text(encoding="utf-8"), flags=re.S)
            for selector in re.findall(r"([^{}]+)\{", css):
                if not selector.strip().startswith("@"):
                    self.assertTrue(selector.strip().startswith("html.th-clean "), f"{f.name}: {selector.strip()}")

    def test_the_update_self_check_does_not_run_it(self):
        text = (ROOT / "tools" / "test.py").read_text(encoding="utf-8")
        self.assertIn('"tests.test_hub_ui_look."', re.search(r"^DEV_ONLY = \((.*?)\)", text, re.S | re.M).group(1))


class Look(WithPlugins, PageInChrome):
    def test_with_no_css_of_the_plugins_own_the_buttons_look_like_the_cores(self):
        for theme, got in self.views({"eval": LOOK}):
            look = got[0]["eval"]
            with self.subTest(theme):
                self.assertEqual("th-clean" in look["scheme"], theme != "core:classic", look["scheme"])
                for mine, core in look["pairs"]:
                    self.assertEqual(mine, core)
                if theme != "core:classic":
                    for kind, (mine, core) in look["icons"].items():
                        self.assertEqual(mine, core, f"iconButton, {kind}")
                    self.assertEqual(look["find"][0], look["find"][1], "a square")
                    self.assertEqual(look["find"][1], look["neutral"][1], "as high as a button")
                    self.assertEqual((look["busy"], look["label"]), (look["neutral"], "0"), "the spinner does not move the button")
                    self.assertLess(look["off"], 0.6, "the spinner is in the middle")


def load_tests(loader, standard, pattern):
    suite = unittest.TestSuite([loader.loadTestsFromTestCase(Files)])
    suite.addTests(Look(n) for n in Look.__dict__ if n.startswith("test_"))
    return suite

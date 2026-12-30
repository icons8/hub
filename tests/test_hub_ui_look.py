"""How the components of hub.ui look and how their folder is laid out: every one has its function, test and stories and is in
hub.ui and in the catalog; their CSS is one sheet that acts only in Clean; with no CSS of the plugin's own the buttons look like the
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

# every look three times: waiting for its onClick, disabled, at rest
KINDS = ("neutral", "primary", "danger", "text", "text-danger", "icon", "icon-filled")
WAITING = """(() => {
  const of = { "neutral": {}, "primary": { tone: "primary" }, "danger": { tone: "danger" }, "text": { variant: "text" }, "text-danger": { variant: "text", tone: "danger" },
    "icon": { icon: "search" }, "icon-filled": { icon: "search", variant: "filled" } };
  const root = document.getElementById("find").parentNode;
  for (const [kind, props] of Object.entries(of)) for (const state of ["waiting", "disabled", "rest"]) {
    const b = __ui[props.icon ? "iconButton" : "button"]({ label: "Save", iconLeft: "plus", disabled: state === "disabled", onClick: () => new Promise(() => {}), ...props });
    b.id = `${state}-${kind}`; root.append(b);
    if (state === "waiting") b.click();
  }
  globalThis.__look = (id) => { const n = document.getElementById(id), c = getComputedStyle(n), r = n.getBoundingClientRect(), i = getComputedStyle(n.querySelector(".icon"));
    return [r.width, r.height, c.color, c.backgroundColor, c.borderColor, c.opacity, c.cursor, c.transform, i.color, i.opacity].join(" | "); };
  return 1;
})()"""

# a label of one long word in a place 300px wide, and a usual button beside the core's own in a row with no room
FIT = """(() => {
  const root = document.getElementById("find").parentNode, out = { long: {} };
  const place = (css) => { const p = document.createElement("div"); p.style.cssText = `width: 300px; overflow-wrap: normal; ${css}`; root.append(p); return p; };
  for (const css of ["", "display: flex", "display: flex; flex-direction: column", "display: flex; flex-direction: column; align-items: flex-start"]) {
    const p = place(css), b = __ui.button({ label: "W".repeat(120), iconLeft: "plus", iconRight: "copy" }); p.append(b);
    const range = document.createRange(); range.selectNodeContents(b.querySelector(".ui-label"));   // the letters, not their box
    const box = b.getBoundingClientRect(), word = range.getBoundingClientRect();
    out.long[css || "block"] = [box.width <= 300, word.right <= box.right, word.bottom <= box.bottom, [...b.querySelectorAll(".icon")].map((i) => i.getBoundingClientRect().width).join()];
  }
  const tight = (b) => { const p = place("display: flex; align-items: center"), name = document.createElement("span"); name.textContent = "a name longer than its row ".repeat(6);
    p.append(name, b); const r = b.getBoundingClientRect(); return [r.width, r.height]; };
  const own = (label) => { const p = place(""), star = document.createElement("span"); star.textContent = "WW"; p.append(__ui.button({ label, iconLeft: star })); return star.getBoundingClientRect().width; };
  out.own = [own("a label of many words ".repeat(6)), own("Save")];   // an icon of the plugin's own is not squeezed by the label
  const core = document.createElement("button"); core.className = "btn small"; core.textContent = "Save";
  out.tight = [tight(__ui.button({ label: "Save" })), tight(core)];
  return out;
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

    def test_the_css_of_the_components_is_one_sheet_after_clean_that_acts_only_in_clean_and_only_on_them(self):
        page = (UI.parent / "index.html").read_text(encoding="utf-8")
        self.assertEqual([f.relative_to(UI).as_posix() for f in UI.rglob("*.css")], ["ui.css"], "a component adds no request of its own")
        self.assertEqual(re.findall(r'href="/static/ui/([^"]+)"', page), ["ui.css"])
        self.assertGreater(page.index("/static/ui/ui.css"), page.index("/static/clean/clean.css"))
        css = re.sub(r"/\*.*?\*/", "", (UI / "ui.css").read_text(encoding="utf-8"), flags=re.S)
        selectors = [s.strip() for s in re.findall(r"([^{}]+)\{", css) if not s.strip().startswith("@")]
        self.assertTrue(selectors)
        for selector in selectors:
            self.assertRegex(selector, r"^html\.th-clean \S*\.ui-")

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

    def test_a_waiting_button_looks_disabled_and_does_not_answer_the_pointer(self):
        looks = {"eval": f"{list(KINDS)}.map((k) => [__look('waiting-' + k), __look('disabled-' + k), __look('rest-' + k)])"}
        steps = [{"eval": WAITING}, {"sleep": 300}, looks]
        for kind in KINDS:   # a real mouse over it, then pressed
            one = {"eval": f"__look('waiting-{kind}')"}
            steps += [{"hover": f"#waiting-{kind}"}, {"sleep": 200}, one, {"mdown": f"#waiting-{kind}"}, {"sleep": 200}, one, {"drop": 1}]
        for theme, got in self.views(*steps):
            seen = [r["eval"] for r in got if "eval" in r][1:]
            for i, kind in enumerate(KINDS):
                with self.subTest(theme, kind=kind):
                    waiting, disabled, rest = seen[0][i]
                    if theme == "core:classic":
                        self.assertEqual(waiting, rest, "Classic gets no rules")
                    else:
                        self.assertEqual(waiting, disabled)
                        self.assertNotEqual(waiting, rest)
                        self.assertEqual(seen[1 + 2 * i:3 + 2 * i], [waiting, waiting], "under the pointer and pressed")

    def test_a_long_word_stays_in_its_place_and_a_usual_label_is_not_broken(self):
        for theme, got in self.views({"eval": FIT}):
            if theme != "core:classic":
                with self.subTest(theme):
                    fit = got[0]["eval"]
                    self.assertEqual(fit["long"], dict.fromkeys(fit["long"], [True, True, True, "16,16"]))
                    self.assertEqual(*fit["tight"])
                    self.assertEqual(*fit["own"])


def load_tests(loader, standard, pattern):
    suite = unittest.TestSuite([loader.loadTestsFromTestCase(Files)])
    suite.addTests(Look(n) for n in Look.__dict__ if n.startswith("test_"))
    return suite

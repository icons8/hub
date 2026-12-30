"""hub.ui, the page's components for plugins (modules/web/static/ui): in Chrome a plugin places the buttons and they press, and a
plugin written for an earlier API works beside it. The markup of each component is checked by its own <name>.test.mjs, a test
here for each. How they look and how the folder is laid out is in test_hub_ui_look.py, which the update self-check leaves out."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest import mock

from modules.testchrome import chrome as testchrome
from tests.test_web_e2e import PageInChrome

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "modules" / "web" / "static" / "ui"
NODE, NODE_WHY = testchrome.node()

NEW = """export default function register(hub) {
  let n = 0;
  hub.addView({ id: "new", title: "New", render(root) {
    if (root.firstChild) return;
    const add = (id, node) => { node.id = id; root.append(node); };
    add("primary", hub.ui.button({ label: "Save", tone: "primary", onClick: () => { n++; document.body.dataset.pressed = n; } }));
    add("neutral", hub.ui.button({ label: "Save it now" }));
    add("busy", hub.ui.button({ label: "Save it now", loading: true }));
    add("danger", hub.ui.button({ label: "Save", tone: "danger" }));
    add("text", hub.ui.button({ label: "Save", variant: "text" }));
    add("find", hub.ui.iconButton({ icon: "search", label: "Search" }));
    add("find-filled", hub.ui.iconButton({ icon: "search", label: "Search", variant: "filled" }));
    for (const [id, cls] of [["core-primary", "primary"], ["core-neutral", ""], ["core-danger", "danger"], ["core-text", "quiet"]])
      add(id, hub.el("button", `btn small ${cls}`.trim(), id === "core-neutral" ? "Save it now" : "Save"));
    const done = { asked: 0, sent: 0, once: 0 }, form = hub.el("form"), field = hub.el("input");
    const wait = () => new Promise((resolve) => { globalThis.__answer = resolve; });
    form.addEventListener("submit", (event) => { event.preventDefault(); done.sent++; });
    const send = hub.ui.button({ label: "Send", onClick: () => { done.asked++; return wait(); } });
    const once = hub.ui.button({ label: "Once", onClick: async () => { done.once++; once.disabled = true; await wait(); } });
    send.type = "submit"; field.id = "field"; form.append(field, send);
    add("form", form); add("once", once); send.id = "send";
    Object.assign(globalThis, { __ui: hub.ui, __now: () => [done.asked, done.sent, document.activeElement.id], __once: () => [done.once, once.disabled] });
    root.dataset.api = hub.capabilities.ui;
  } });
}
"""
OLD = """export default function register(hub) {
  hub.addSlot("topbar", { id: "old", render(root) { if (!root.firstChild) root.append(hub.el("button", "btn small old-one", "Old"), hub.icon("plus")); } });
}
"""


@unittest.skipUnless(NODE, NODE_WHY or "Node is required for the components' own checks")
class Components(unittest.TestCase):
    pass


def _check(path):
    def test(self):
        r = subprocess.run([NODE, "--test", path.relative_to(ROOT).as_posix()], cwd=ROOT, capture_output=True, text=True,
                           encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, (r.stdout[-4000:] + "\n" + r.stderr[-2000:]).strip())
    test.__doc__ = f"node --test {path.name}"
    return test


for _file in sorted(UI.glob("*/*/*.test.mjs")):   # <group>/<name>/<name>.test.mjs
    setattr(Components, "test_" + _file.parent.name.replace("-", "_"), _check(_file))


class WithPlugins(PageInChrome):
    def plugins(self):
        found = {}
        for name, code, api in (("newer", NEW, "^1.54"), ("older", OLD, "^1.48")):
            path = os.path.join(self.state, "plug-" + name)
            os.makedirs(path)
            for file, text in (("main.js", code), ("hub-plugin.json", json.dumps({"name": name, "version": "1.0.0", "hub": api, "web": "main.js"}))):
                with open(os.path.join(path, file), "w", encoding="utf-8") as f:
                    f.write(text)
            found[name] = {"path": path, "web": "main.js"}
        cfg = os.path.join(self.state, "hub.json")
        with open(cfg, "w", encoding="utf-8") as f:
            json.dump({"extensions": found}, f)
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": cfg})
        env.start()
        self.addCleanup(env.stop)
        self.seed()

    def views(self, *steps):
        """The view of the newer plugin in each theme: (the theme, the results of the steps after its buttons are there)."""
        self.plugins()
        for theme in ("core:clean-light", "core:clean-dark", "core:classic"):
            yield theme, self.page({"go": f"http://127.0.0.1:{self.port}/"}, {"local": {"hub.theme": json.dumps({"id": theme})}},
                                   {"go": "about:blank"}, {"go": f"http://127.0.0.1:{self.port}/#/x/new"},
                                   {"until": "!!document.getElementById('core-text') && !!document.querySelector('.old-one')", "ms": 20000},
                                   *steps)[5:]


class InThePage(WithPlugins):
    def test_a_plugin_places_buttons_that_press_and_an_older_plugin_works_beside_it(self):
        press = ("document.getElementById('primary').click(); document.getElementById('busy').click(); "
                 "[document.body.dataset.pressed, document.querySelector('[data-api]').dataset.api]")
        for theme, got in self.views({"eval": press}, {"errors": 300}):
            with self.subTest(theme):
                self.assertEqual(got[0]["eval"], ["1", "1"], "one press, none on the busy one, and the capability")
                self.assertEqual(got[-1]["errors"], [])

    def test_a_button_whose_answer_is_awaited_keeps_the_focus_and_takes_no_second_press(self):
        now, answer = {"eval": "__now()"}, {"eval": "(__answer(), 1)"}
        steps = ({"eval": "(document.getElementById('send').focus(), 1)"}, {"key": "Enter"}, now,
                 {"key": "Enter"}, {"key": " "}, {"mclick": "#send"}, {"eval": "(document.getElementById('send').click(), 1)"}, now,
                 {"eval": "(document.getElementById('field').focus(), 1)"}, {"key": "Enter"}, now,
                 {"eval": "(document.getElementById('send').focus(), 1)"}, answer, now, {"key": "Enter"}, now, answer,
                 {"mclick": "#once"}, answer, {"mclick": "#once"}, {"eval": "__once()"})
        for theme, got in self.views(*steps):
            with self.subTest(theme):
                seen = [r["eval"] for r in got if isinstance(r.get("eval"), list)]
                self.assertEqual(seen, [[1, 1, "send"],    # the form's button: Enter asks and sends, the focus stays
                                        [1, 1, "send"],    # Enter, Space, the mouse, click(): nothing while it waits
                                        [1, 1, "field"],   # nor Enter in the form's field
                                        [1, 1, "send"], [2, 2, "send"],   # answered: the next Enter works, no click between
                                        [1, True]])        # a button the plugin turned off by itself stays off


def load_tests(loader, standard, pattern):
    suite = unittest.TestSuite([loader.loadTestsFromTestCase(Components)])
    suite.addTests(InThePage(n) for n in InThePage.__dict__ if n.startswith("test_"))
    return suite

"""The color ratchet of the page (tools/page_colors.py): a color written by value may go, not come. Dev only (tools/test.py
DEV_ONLY): it reads the working copy, and a hub's own edits are no reason to roll an update back."""
import tests  # noqa: F401 — hide the machine's settings
import contextlib
import io
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import page_colors  # noqa: E402

FEED, DOCK = "modules/web/static/css/feed.css", "modules/web/static/css/dock.css"


class Page(unittest.TestCase):
    def test_the_page_has_no_color_beyond_the_record(self):
        new, stale = page_colors.compare(page_colors.measure(), page_colors.load())
        self.assertEqual(new + stale, [], "\n" + "\n".join(new + stale))

    def test_every_used_name_of_a_color_or_a_duration_is_defined(self):
        # beside test_web's test_every_used_token_is_defined, not in it: that one runs in the self-check of an update too, and
        # a hub whose own edit reads such a name undefined would have its update rolled back
        with open(os.path.join(ROOT, *page_colors.NAMES[0].split("/")), encoding="utf-8") as f:
            known = set(re.findall(r"(--[\w-]+)\s*:", f.read()))
        for folder, _, names in os.walk(os.path.join(ROOT, *page_colors.WEB.split("/"))):
            for n in names:
                if n.endswith(".css") and n != "tokens.css":
                    with open(os.path.join(folder, n), encoding="utf-8") as f:
                        text = f.read()
                    own = set(re.findall(r"(--[\w-]+)\s*:", text))
                    used = set(re.findall(r"var\(\s*(--(?:background|border|icon|duration)-[\w-]+)", text))
                    self.assertEqual(sorted(used - known - own), [], n)


class Read(unittest.TestCase):
    def css(self, text, *want):
        self.assertEqual([c for _, c, _ in page_colors.css_places(text)], list(want), text)

    def test_every_way_to_write_a_color_counts(self):
        self.css("a { color: #FFF; background: rgb(0 0 0  /  .2); border: 1px solid tomato }", "#fff", "rgb(0 0 0 / .2)", "tomato")
        self.css("a { box-shadow: 0 1px 2px oklch(0 0 0 / 0.1), 0 0 0 1px var(--border) }", "oklch(0 0 0 / 0.1)")
        self.css("a { --mine: #123456; color: var(--text-base-default, #e33) }", "#123456", "#e33")
        self.css("a { background: color-mix(in oklab, var(--primary) 10%, white) }", "white")
        self.css("@media (hover: hover) { a:hover { fill: red } }", "red")

    def test_what_is_no_color_by_value_does_not_count(self):
        self.css("a { color: var(--red-500); background: transparent; border-color: currentColor }")
        self.css("a { color: oklch(from var(--primary) l c h / .5); background: rgb(var(--mine)) }")
        self.css("a { mask: linear-gradient(#000, transparent); -webkit-mask-image: linear-gradient(black, #0000) }")
        self.css("a { animation: gold 1s; grid-area: tan } #add:hover, a#fed { gap: 1px } /* color: #fff; */")
        self.css("a { background: url(data:image/svg+xml;fill=#fff); content: \"#fff\" }")

    def test_a_color_inside_a_string_of_a_script_counts(self):
        read = page_colors.string_places
        self.assertEqual(read("""b.style.color = "#E33";\nsvg.setAttribute("fill", '#000'); // "#fff" """),
                         [("color", "#e33", 1), ("fill", "#000", 2)])
        self.assertEqual(read("b.style.cssText = `border: 1px solid #ccc; background: #000`"),
                         [("border", "#ccc", 1), ("background", "#000", 1)])
        self.assertEqual(read("""b.style.backgroundColor = "white"; b.style.setProperty("--x", "black"); html = `<path fill="#fff">` """),
                         [("background-color", "white", 1), ("--x", "black", 1), ("fill", "#fff", 1)])
        self.assertEqual(read("""const COLORS = { light: "#f1f1f3" }; ctx.shade("rgb(0 0 0 / .5)")"""),
                         [("", "#f1f1f3", 1), ("", "rgb(0 0 0 / .5)", 1)])
        self.assertEqual(read("""t("see #294"); go("/x#abc"); $("#add-row"); /* "#fff" */ "var(--primary)"; state = "red" """), [])
        self.assertEqual(read("""t("The state: red card"); `<a href="#add">`; s = "mask: linear-gradient(#000, red)" """), [])

    def test_a_quote_inside_a_regular_expression_opens_no_string(self):
        # read as a string, it swapped the code and the strings after it, and a color there went unseen
        for before in ("x.replace(/`/g, '')", "const R = /[\"/]/g", "f = s => { return /it's/.test(s) }", "f = s => /\"/.test(s)", "a = [\n  /\"/,\n]"):
            self.assertEqual([c for _, c, _ in page_colors.string_places(before + '; b.style.color = "#e33";')], ["#e33"], before)
        self.assertEqual(page_colors.string_places('w = a / 2; b.style.color = "#e33"; h = c / 2'), [("color", "#e33", 1)])

    def test_the_id_of_an_element_is_no_color(self):
        self.assertEqual(page_colors.string_places('$("#add"); document.querySelector("#fed"); row.closest("#cafe .x")'), [])

    def test_a_color_keeps_its_line_and_property(self):
        self.assertEqual(page_colors.css_places("/* a\nnote */\na {\n  color: #111;\n  background: url(\n) #222 }"),
                         [("color", "#111", 4), ("background", "#222", 6)])


class Ratchet(unittest.TestCase):
    BASE = {FEED: {"#fff": 2, "#111": 1}}

    def test_another_color_in_place_of_an_old_one_is_new(self):
        # the count is the same: a record of the number alone would stay green
        new, stale = page_colors.compare({FEED: {"#fff": 2, "#222": 1}}, self.BASE)
        self.assertEqual(len(new), 1)
        self.assertIn(f"{FEED}: `#222` is a new color", new[0])
        self.assertEqual(len(stale), 1)

    def test_one_more_of_a_recorded_color_is_new(self):
        self.assertEqual(len(page_colors.compare({FEED: {"#fff": 3, "#111": 1}}, self.BASE)[0]), 1)
        self.assertEqual(len(page_colors.compare({**self.BASE, DOCK: {"#fff": 1}}, self.BASE)[0]), 1)

    def test_a_move_to_another_file_only_leaves_the_record_behind(self):
        new, stale = page_colors.compare({FEED: {"#fff": 2}, DOCK: {"#111": 1}}, self.BASE)
        self.assertEqual(new, [])
        self.assertIn("--update", stale[0])
        self.assertEqual(len(page_colors.compare({FEED: {"#fff": 2}, DOCK: {"#111": 2}}, self.BASE)[0]), 1)

    def test_a_removed_color_leaves_the_record(self):
        # left there, it would let the same color back in
        new, stale = page_colors.compare({FEED: {"#fff": 2}}, self.BASE)
        self.assertEqual((new, len(stale)), ([], 1))


class Tree(unittest.TestCase):
    """The three edits a person makes, on a small tree of their own."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.record = os.path.join(self.tmp.name, "record.json")
        self.write(FEED, ".note { color: #111; background: var(--background) }\n")
        self.write(page_colors.NAMES[0], ":root { --background: #fff }\n")
        page_colors.save(page_colors.measure(self.tmp.name), self.record)

    def write(self, rel, text):
        path = os.path.join(self.tmp.name, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def run_tool(self, *argv):
        found = page_colors.measure(self.tmp.name)
        with mock.patch.object(page_colors, "BASELINE", self.record), mock.patch.object(page_colors, "measure", lambda: found), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            return page_colors.main(list(argv)), out.getvalue()

    def test_the_record_as_written_is_green(self):
        self.assertEqual(self.run_tool(), (0, ""))

    def test_a_replaced_color_is_red_and_cannot_be_written_into_the_record(self):
        self.write(FEED, ".note { color: #222; background: var(--background) }\n")
        self.assertEqual(self.run_tool()[0], 1)
        code, out = self.run_tool("--update")
        self.assertEqual(code, 1)
        self.assertIn("`#222` is a new color", out)
        self.assertEqual(page_colors.load(self.record), {FEED: {"#111": 1}})

    def test_the_failure_names_the_tokens_to_read(self):
        self.write(page_colors.NAMES[0], ":root { --background: #fff; --background-base-elevated: var(--card); --text-base-default: "
                                         "var(--foreground); --text-sm: 14px; --shadow-2: 0 1px 2px; --icon-base-default: var(--foreground) }\n")
        self.write(FEED, ".note { background: #222 }\n")
        lines, said = page_colors.advice(FEED, "#222", self.tmp.name)
        self.assertEqual(lines, "1")
        self.assertIn("--background-base-elevated", said)
        self.assertNotRegex(said, "--text-|--icon-|--shadow-")
        self.assertIn(page_colors.NAMES[0], said)      # where to add one
        self.write(FEED, ".note { color: #222 }\n.other { color: white }\n")
        said = page_colors.advice(FEED, "#222", self.tmp.name)[1]
        self.assertIn("--text-base-default", said)
        self.assertNotIn("--text-sm", said)            # a size, not a color
        lines, said = page_colors.advice(FEED, "white", self.tmp.name)
        self.assertEqual(lines, "2")
        self.assertIn("the same value today: --background)", said)
        script = "modules/web/static/js/a.js"
        self.write(script, 'b.style.background = "#222";\nconst mark = "#333";\n')
        self.assertIn("--background-base-elevated", page_colors.advice(script, "#222", self.tmp.name)[1])
        self.assertIn("--icon-* or --border-* by what it paints", page_colors.advice(script, "#333", self.tmp.name)[1])

    def test_the_first_record_is_not_written_over(self):
        self.write(FEED, ".note { color: #222 }\n")
        self.assertEqual(self.run_tool("--init")[0], 2)
        os.remove(self.record)
        self.assertEqual(self.run_tool("--init")[0], 0)
        self.assertEqual(page_colors.load(self.record), {FEED: {"#222": 1}})

    def test_a_new_token_is_green(self):
        self.write(page_colors.NAMES[0], ":root { --background: #fff; --note: #0a7 }\n")
        self.assertEqual(self.run_tool()[0], 0)

    def test_a_button_of_its_own_is_red_for_its_color_only(self):
        # a class of its own is no fault by itself (a row, a card); painted by value it is caught, painted by tokens it is not
        self.write(DOCK, ".my-button { background: #07f; padding: var(--space-200) }\n")
        self.assertIn(f"{DOCK}: `#07f`", self.run_tool()[1])
        self.write(DOCK, ".my-button { background: var(--primary); padding: var(--space-200) }\n")
        self.assertEqual(self.run_tool()[0], 0)

    def test_update_writes_a_removal(self):
        self.write(FEED, ".note { color: var(--foreground) }\n")
        self.assertEqual(self.run_tool()[0], 1)
        self.assertEqual(self.run_tool("--update")[0], 0)
        self.assertEqual(page_colors.load(self.record), {})
        self.assertEqual(self.run_tool()[0], 0)


if __name__ == "__main__":
    unittest.main()

"""Tables in the feed: a wide column title over short values wraps to two lines at most, the rest of it is in its hint,
and the table does not grow past the feed for it."""
import tests  # noqa: F401
import unittest
from tests.test_web_e2e import PageInChrome


class FeedTables(PageInChrome):
    # each title of the table: its lines, whether its text is cut, its hint, whether it is a button and shown whole; and
    # whether the table is wider than its box
    PROBE = r"""(() => {
      const tbl = document.querySelector('main .feed .md .tbl');
      const heads = [...tbl.querySelectorAll('thead th')].map((th) => {
        const t = th.querySelector('.th-t') || th;
        const line = parseFloat(getComputedStyle(t).lineHeight);
        return {text: th.textContent.trim(), lines: Math.round(t.getBoundingClientRect().height / line),
                cut: t.scrollHeight > t.clientHeight + 1, hint: t.title || '',
                button: t.getAttribute('role') === 'button' && t.tabIndex === 0, expanded: t.getAttribute('aria-expanded')};
      });
      return {heads, wide: tbl.scrollWidth > tbl.clientWidth + 1};
    })()"""
    CUT = "document.querySelectorAll('main .feed .md .th-t')[1]"

    def test_a_wide_title_over_short_values_wraps_with_the_rest_in_its_hint(self):
        self.ev("session.requested", "maps", session_id="s-maps", cwd="/w", channel="cli", owner=True)
        self.ev("session.started", "maps", session_id="s-maps")
        long = "Number of guests who asked for a late checkout during the whole of the last summer season"
        table = ("Totals:\n\n| Room | " + long + " | Nights booked in advance by repeat guests |\n|---|---|---|\n"
                 "| 4 | 3 | 12 |\n| 7 | 1 | 9 |\n")
        m = self.j.append("message.received", None, {"to": "maps", "text": table, "channel": "session", "owner": False, "sender": "hub"})
        self.ev("turn.started", "maps", marker=f"m{m['seq']}")
        self.ev("turn.stopped", "maps")
        # every check at 390 px is in this one call: the width a shot sets lasts only to the end of its call
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/maps"}, {"wait": "Totals:"},
                        {"shot": f"{self.profile}/table-390.png", "width": 390, "height": 900}, {"sleep": 300},
                        {"eval": self.PROBE},
                        # a phone has no hover: a tap on the cut title shows it whole, another one cuts it again
                        {"eval": f"({self.CUT}.click(), 1)"}, {"sleep": 200}, {"eval": self.PROBE},
                        {"eval": f"({self.CUT}.click(), 1)"}, {"sleep": 200}, {"eval": self.PROBE},
                        # the keyboard: the cut title takes the focus, Enter shows it whole
                        {"eval": f"({self.CUT}.focus(), document.activeElement === {self.CUT})"}, {"key": "Enter"},
                        {"sleep": 200}, {"eval": self.PROBE},
                        # Space cuts it again, the focus stays on it
                        {"key": " "}, {"sleep": 200}, {"eval": self.PROBE}, {"eval": f"document.activeElement === {self.CUT}"})
        res = got[4]["eval"]
        room, guests, nights = res["heads"]
        self.assertFalse(res["wide"], res)              # no sideways scroll for a title
        self.assertEqual(room["lines"], 1, res)         # a short title stays on one line
        self.assertLessEqual(guests["lines"], 2, res)
        self.assertTrue(guests["cut"], res)
        self.assertEqual(guests["hint"], long, res)     # the whole title is in the hint
        self.assertEqual((guests["button"], guests["expanded"]), (True, "false"), res)
        self.assertLessEqual(nights["lines"], 2, res)
        self.assertEqual((room["hint"], room["button"]), ("", False), res)   # a title shown whole: no hint, not a button
        whole = got[7]["eval"]["heads"][1]
        self.assertFalse(whole["cut"], whole)
        self.assertGreater(whole["lines"], 2, whole)
        self.assertEqual((whole["hint"], whole["expanded"]), ("", "true"), whole)
        self.assertTrue(got[10]["eval"]["heads"][1]["cut"], got[10])
        self.assertTrue(got[11]["eval"], got[11])
        keyed = got[14]["eval"]["heads"][1]
        self.assertEqual((keyed["cut"], keyed["expanded"]), (False, "true"), keyed)
        spaced = got[17]["eval"]["heads"][1]
        self.assertEqual((spaced["cut"], spaced["expanded"], spaced["button"]), (True, "false", True), spaced)
        self.assertTrue(got[18]["eval"], got[18])
        # the desktop: there is room, the short titles are on one line, no hint and no button
        got = self.page({"eval": "1"}, {"shot": f"{self.profile}/table-1440.png", "width": 1440, "height": 900},
                        {"sleep": 300}, {"eval": self.PROBE})
        res = got[-1]["eval"]
        self.assertEqual((res["heads"][0]["hint"], res["heads"][0]["button"]), ("", False), res)
        self.assertFalse(res["wide"], res)


def load_tests(loader, standard, pattern):
    return unittest.TestSuite(FeedTables(name) for name in FeedTables.__dict__ if name.startswith("test_"))


if __name__ == "__main__":
    unittest.main()

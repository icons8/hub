"""A file a helper sent the owner is on the card that asks about it, by its name.

An executor sent the owner a PDF (`hub send-file`) and told its lead "sent it as a file"; the lead asked "which set to
order?" in a card, and the owner searched the chat for the PDF. The card's "Files" block carries it: its name, a
link built from its path the way the feed's file row opens it (sentfile.js) — a name in any script or with spaces opens
too, where the text linker leaves such a path as text. Classic and Clean.

With HUB_TEST_SHOTS (a folder): the card as pictures, Classic and Clean, light and dark, 390 and 1440."""
import tests  # noqa: F401 — keep the machine's settings out
import os
import unittest

from tests import test_web_e2e as E

S = {"channel": "session", "owner": False}
ASK = {"questions": [{"question": "Which set to order? The comparison is in the executor's PDF.", "multiSelect": False,
                      "options": [{"label": "Small", "description": "ten a day"},
                                  {"label": "Large", "description": "a hundred a day"}]}]}
RESULTS = """JSON.stringify([...document.querySelectorAll('.card .ask-results li')].map((li) => {
  const a = li.querySelector('a');
  return a ? { text: a.textContent, href: a.getAttribute('href'), title: a.title } : { text: li.textContent };
}))"""


class CardFilesPage(E.PageInChrome):
    def setUp(self):
        super().setUp()
        att = os.path.join(self.state, "attachments")
        self.pdf = os.path.join(att, "a1", "Τιμές σετ.pdf")
        self.png = os.path.join(att, "a2", "after.png")
        self.mp4 = os.path.join(att, "a3", "demo.mp4")
        for p in (self.pdf, self.png, self.mp4):
            os.makedirs(os.path.dirname(p))
            with open(p, "wb") as f:
                f.write(b"%PDF-1.4\n" if p.endswith(".pdf") else b"\x89PNG\r\n\x1a\n")
        for n in ("maps", "maps-pdf"):
            self.ev("session.requested", n, session_id=f"s-{n}", cwd="/w", **self.OWNER)
            self.ev("session.started", n, session_id=f"s-{n}")
        m = self.j.append("message.received", None, {"to": "maps", "text": "pick a set", **self.OWNER})
        self.ev("turn.started", "maps", marker=f"m{m['seq']}")
        d = self.j.append("delegation.created", None, {"session": "maps-pdf", "for_session": "maps", "context": "compare",
                                                      **S, "sender": "maps"})
        self.ev("turn.result", "maps", text="gave it on")
        self.ev("turn.started", "maps-pdf", marker=f"m{d['seq']}")
        self.ev("owner.file", None, path=self.pdf, source="/w/out/Τιμές σετ.pdf", caption=None, **S, sender="maps-pdf")
        self.ev("owner.file", None, path=self.png, caption=None, **S, sender="maps-pdf")
        self.ev("owner.file", None, path=self.mp4, caption=None, **S, sender="maps-pdf")
        # the sources it read are named in the report: they are not on the card, only the sent files are
        r = self.j.append("turn.result", "maps-pdf", {"text": "Sent the comparison as a file. Read https://example.com/rules "
                                                              "and `/w/out/notes.md`."})
        self.ev("turn.started", "maps", marker=f"m{r['seq']}x1")
        self.ev("permission.requested", "maps", request_id="r1", tool="AskUserQuestion", interactive=True, input=ASK)
        self.settle()

    def go(self, look):
        theme = "core:clean" if look == "clean" else "core:classic"
        return {"go": f"http://127.0.0.1:{self.port}/#/s/maps", "look": None,
                "init": f"localStorage.setItem('hub.theme', JSON.stringify({{id: '{theme}'}}))"}

    def test_the_sent_files_are_on_the_card_by_name_and_open(self):
        import json
        from urllib.parse import parse_qs, urlparse
        for look in ("classic", "clean"):
            with self.subTest(look=look):
                got = self.page({"go": "about:blank", "look": None}, self.go(look),
                                {"until": "document.querySelectorAll('.card .ask-results li a').length === 3", "ms": 15000},
                                {"eval": RESULTS},
                                {"eval": "document.querySelector('.card .ask-results-head').textContent"})
                self.assertTrue(got[2]["until"], got)
                self.assertEqual(got[4]["eval"], "Files")
                rows = json.loads(got[3]["eval"])
                self.assertEqual([r["text"] for r in rows], ["demo.mp4", "after.png", "Τιμές σετ.pdf"])
                # a video and a picture open from the page, the document its source in "Files" with the copy as the fallback
                self.assertTrue(all(r["href"].startswith("/api/file?path=") for r in rows[:2]), rows)
                q = parse_qs(urlparse(rows[2]["href"]).query)
                self.assertEqual((q["path"], q["alt"]), (["/w/out/Τιμές σετ.pdf"], [self.pdf]))
        status, body = self.req("GET", rows[1]["href"])
        self.assertEqual((status, body[:4]), (200, b"\x89PNG"))   # the picture's link opens it

    def test_shots(self):
        shots = os.environ.get("HUB_TEST_SHOTS")
        if not shots:
            self.skipTest("HUB_TEST_SHOTS: a folder for the pictures")
        import json
        from unittest import mock
        cfg = os.path.join(self.state, "hub-lang.json")   # the owner's page is Russian (the other tests speak English)
        with open(cfg, "w") as f:
            json.dump({"update": {"enabled": False}, "language": "ru"}, f)
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": cfg})
        env.start()
        self.addCleanup(env.stop)
        self.hub_speaks("ru")
        for look in ("classic", "clean"):
            for theme in ("light", "dark"):
                for width in (390, 1440):
                    self.page({"go": "about:blank", "look": None}, self.go(look),
                              {"until": "document.querySelectorAll('.card .ask-results li a').length === 3", "ms": 15000},
                              {"eval": "(document.querySelector('.card .ask-results') || document.querySelector('.card fieldset'))"
                                       ".scrollIntoView({block: 'center'}); 1"},
                              {"sleep": 800},
                              {"shot": os.path.join(shots, f"cardfiles-{look}-{theme}-{width}.png"), "theme": theme,
                               "width": width, "height": 1300 if width < 500 else 900})   # the phone's card whole


def load_tests(loader, standard, pattern):
    """Only its own tests: the class inherits the page's whole suite, which runs in tests.test_web_e2e."""
    return unittest.TestSuite(CardFilesPage(n) for n in CardFilesPage.__dict__ if n.startswith("test"))


if __name__ == "__main__":
    unittest.main()

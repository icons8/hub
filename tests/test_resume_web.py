"""POST /api/resume through the page's server (modules/web/resumeweb.py): the press names the service of the button and becomes the
person's own fact; the page's process opens no conversation."""
import tests  # noqa: F401 - keep the machine's settings out
import json
import unittest

from tests import test_web


class Press(unittest.TestCase):
    def setUp(self):
        self.h = test_web.WebTest("test_page_and_snapshot")
        self.h.setUp()
        self.addCleanup(self.h.tearDown)

    def post(self, **body):
        code, out = self.h.req("POST", "/api/resume", body)
        return code, json.loads(out or b"{}")

    def test_the_press_is_the_persons_fact_with_the_name_on_the_button(self):
        code, _ = self.post(service="claude")
        self.assertEqual(code, 202)
        [e] = [e for e in self.h.spooled() if e["type"] == "resume.requested"]
        self.assertEqual({k: e["data"][k] for k in ("service", "channel", "owner")}, {"service": "claude", "channel": "web", "owner": True})

    def test_no_name_or_an_unknown_one_is_no_press(self):
        for body in ({}, {"service": "gemini"}, {"service": ["claude"]}):
            self.assertEqual(self.post(**body)[0], 400)
        self.assertEqual(self.h.spooled(), [])

    def test_the_cores_refusal_comes_with_its_code(self):
        from core import forms, resume
        self.h.web.put_decided = lambda *a, **kw: (409, forms.Why(resume.CHANGED, resume.CODE))
        code, out = self.post(service="claude")
        self.assertEqual((code, out["code"]), (409, "service_changed"))
        self.assertTrue(out["error"])


if __name__ == "__main__":
    unittest.main()

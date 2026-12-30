"""The leads the hub has of its own (modules/voice/leads.py, spec d4704025): a few seconds of synthesized speech in each
language of the catalogs, heard before a person's first words, and cut out of what is made out by the catalog's text."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import tempfile
import types
import unittest
import wave
import zlib
from unittest import mock

import platforms
from core import i18n
from modules.voice import install, leads, local, stream
from modules.web import diveweb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def catalogs():
    return sorted(f[:-5] for f in os.listdir(os.path.join(ROOT, "i18n")) if f.endswith(".json") and f[:-5] not in ("sync", "glossary", "pending", "stage"))


class Built(unittest.TestCase):
    def test_every_language_of_the_catalogs_has_a_lead_made_from_its_own_text(self):
        english = i18n.tr("en", leads.KEY)
        for code in catalogs():
            with self.subTest(code):
                text = i18n.tr(code, leads.KEY)
                self.assertTrue(code == "en" or text != english, "the language has words of its own")
                got = leads.built(install.base(code), text)
                # a text changed in the catalog has no sound: make it anew (tools/voice_leads.py) and hear it before it goes
                self.assertIsNotNone(got, "the sound was made from another text than the catalog has")
                pcm, said = got
                self.assertEqual((said, len(pcm) % 2), (text, 0))
                self.assertTrue(2 * stream.RATE * 2 < len(pcm) <= diveweb.LEAD_MOST * stream.RATE * 2, len(pcm) / stream.RATE / 2)
                self.assertGreater(max(abs(int.from_bytes(pcm[i:i + 2], "little", signed=True)) for i in range(0, 32000, 2)), 3000)   # speech, at once

    def test_the_lead_is_cut_out_by_the_text_of_the_catalog(self):
        # the recognition writes the lead and the person's words as one text: what is theirs begins where the lead's words end
        for code in catalogs():
            with self.subTest(code):
                text = i18n.tr(code, leads.KEY)
                self.assertEqual(stream.beyond(text, f"{text} maps", firm=True), "maps")
                self.assertEqual(stream.beyond(text, text, firm=True), "")

    def test_no_sound_of_another_text_of_no_language_or_of_a_broken_file(self):
        self.assertIsNone(leads.built("en", "Another text altogether."))
        self.assertIsNone(leads.built("en", ""))
        self.assertIsNone(leads.built("xx", "A text."))
        folder = tempfile.mkdtemp()
        self.addCleanup(platforms.current.rmtree, folder)
        with mock.patch.object(leads, "FOLDER", folder):
            self.assertIsNone(leads.built("en", "A text."))   # no folder of leads at all
            with open(os.path.join(folder, "leads.json"), "w") as f:
                json.dump({"en": {"text": leads.mark("A text.")}, "de": "odd"}, f)
            self.assertIsNone(leads.built("en", "A text."))   # its file is not there
            self.assertIsNone(leads.built("de", "A text."))
            with open(os.path.join(folder, "en.pcm.z"), "wb") as f:
                f.write(b"not packed sound")
            self.assertIsNone(leads.built("en", "A text."))
            with open(os.path.join(folder, "en.pcm.z"), "wb") as f:
                f.write(zlib.compress(bytes(5 * 60 * stream.RATE * 2), 9))   # a file that says it is five minutes long
            self.assertEqual(len(leads.built("en", "A text.")[0]), leads.MOST)   # no more is taken out of it than a lead may be
            with open(os.path.join(folder, "leads.json"), "w") as f:
                f.write("{")
            self.assertIsNone(leads.built("en", "A text."))


class Heard(unittest.TestCase):
    """What a talk begins with (modules/web/diveweb.py _lead)."""

    def setUp(self):
        self.state = tempfile.mkdtemp()
        self.addCleanup(platforms.current.rmtree, self.state)
        self.cfg = {}
        self.web = types.SimpleNamespace(state_dir=self.state, config=lambda: self.cfg)
        self.enterContext(mock.patch.object(install, "engine_pin", return_value={"version": "1"}))   # a machine the engine has a build for

    def test_a_hub_gets_the_lead_of_its_language_with_no_file_of_its_owner(self):
        self.cfg = {"voice": {"cmd": "hear {wav}"}}   # what hears where voice control's own model does not know the language
        for code in ("en", "pt-BR", "zh-CN"):
            with mock.patch.object(i18n, "current", return_value=code):
                self.assertEqual(diveweb._lead(self.web), leads.built(install.base(code), i18n.tr(code, leads.KEY)))
        with mock.patch.object(i18n, "current", return_value="xx"):   # a language the hub has no lead in: the first words alone
            self.assertIsNone(diveweb._lead(self.web))

    def test_the_lead_is_in_the_language_the_talk_is_made_out_in(self):
        # a hub with no language of its own speaks the browser's: the page and the talk were in one, the lead in another
        self.web.lang_now = lambda: "de"
        with mock.patch.object(i18n, "current", return_value="en"):
            self.assertEqual(diveweb._lead(self.web)[1], i18n.tr("de", leads.KEY))

    def test_a_model_that_cuts_a_request_at_its_pauses_gets_no_lead(self):
        # it hears the new words apart from the lead, so it writes the same with it and without it - only later
        from modules.voice import transcribe
        own = [("local", ["hear"])]
        with mock.patch.object(i18n, "current", return_value="ko"), mock.patch.object(transcribe, "recognizers", return_value=own) as who:
            with mock.patch.object(local, "installed", return_value={"model": "one-that-cuts"}):
                self.assertIsNone(diveweb._lead(self.web))
            with mock.patch.object(local, "installed", return_value={"model": local.WHOLE[0]}):
                self.assertIsNotNone(diveweb._lead(self.web))
            who.return_value = [("cloud", ["hear"]), *own]   # the cloud row hears it as it is
            with mock.patch.object(local, "installed", return_value={"model": "one-that-cuts"}):
                self.assertIsNotNone(diveweb._lead(self.web))

    def test_the_owners_own_file_comes_first_and_one_that_does_not_fit_is_not_taken(self):
        os.makedirs(local.runtime(self.state))
        base = os.path.join(local.runtime(self.state), "voice-lead-en")
        with wave.open(base + ".wav", "wb") as f:
            f.setnchannels(1), f.setsampwidth(2), f.setframerate(stream.RATE), f.writeframes(bytes(stream.RATE * 2 * 2))
        with open(base + ".txt", "w") as f:
            f.write("A few words said before.\n")
        with mock.patch.object(i18n, "current", return_value="en"):
            os.rename(base + ".txt", base + ".off")   # the sound without its text is of no use: the text is cut out of what is heard
            self.assertEqual(diveweb._lead(self.web)[1], i18n.tr("en", leads.KEY))
            os.rename(base + ".off", base + ".txt")
            self.assertEqual([(len(p), t) for p, t in [diveweb._lead(self.web)]], [(stream.RATE * 2 * 2, "A few words said before.")])
            with wave.open(base + ".wav", "wb") as f:   # not the sound the stream is made of: the hub's own lead, as with no file
                f.setnchannels(1), f.setsampwidth(2), f.setframerate(48000), f.writeframes(bytes(48000 * 2))
            self.assertEqual(diveweb._lead(self.web)[1], i18n.tr("en", leads.KEY))
            with wave.open(base + ".wav", "wb") as f:   # too long: every request would carry it
                f.setnchannels(1), f.setsampwidth(2), f.setframerate(stream.RATE), f.writeframes(bytes((diveweb.LEAD_MOST + 1) * stream.RATE * 2))
            self.assertEqual(diveweb._lead(self.web)[1], i18n.tr("en", leads.KEY))


if __name__ == "__main__":
    unittest.main()

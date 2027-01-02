"""The owner's language from his words (core/ownerlang.py): what is not speech is left out, a sentence typed in the
wrong layout counts as the language it was typed in, and a short run of such messages does not switch a Russian hub
to English for the sessions started meanwhile; an owner who really writes another language still switches it.

The Russian words come from the language data (tests/fakes/lang.py); the wrong layout is made from them through the
layout of the same data."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import re
import unittest

from core import langdata, ownerlang, reducer
from tests.fakes import lang

KEYS = langdata.keyboards()["ru"]
_BACK = {v: k for k, v in KEYS.items()}
_BACK.update({v.upper(): k.upper() for k, v in KEYS.items() if k.isalpha()})


def wrong_layout(text):
    """Russian text as typed with the English layout on."""
    return "".join(_BACK.get(c, c) for c in text)


RU_LONG = lang.legacy("dismissed")         # a Russian sentence of four words
RU_TAIL = lang.legacy("nothing")           # two Russian words
RU_TWO = lang.legacy("more_context").rsplit(" ", 1)[0]   # two short Russian words, under the 12 letters
ENGLISH = "Let us switch to English for this project, please"
DAY = 24 * 3600   # how long another language has to lead before it is the owner's


class Replay(unittest.TestCase):
    def setUp(self):
        self.st, self.seq, self.now = reducer.empty(), 0, 100
        self.ev("session.requested", "a", cwd="/w", session_id="s-a", channel="web", owner=True)
        self.ev("session.started", "a")

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, acts, why = reducer.reduce(self.st, {"seq": self.seq, "ts": self.now + self.seq, "type": type,
                                                      "entity": entity, "data": data})
        self.assertIsNone(why)
        return acts

    def say(self, text):
        self.ev("message.received", None, to="a", text=text, channel="web", owner=True)

    def lang(self):
        return reducer.spawn_action(self.st["sessions"]["a"], st=self.st).get("lang")

    def test_three_short_messages_with_layout_identifier_and_image_keep_a_russian_hub_russian(self):
        # a colleague's report: a Russian-speaking owner wrote three messages in 40 seconds, they counted as Latin
        # (3 of the 5 votes), and the sessions started that minute got "The owner's language is English"
        for _ in range(5):
            self.say(f"{RU_LONG}, {RU_TAIL}")
        self.assertEqual(self.lang(), "ru")
        self.say(f"{wrong_layout(RU_LONG)} {RU_TAIL}")            # the wrong layout, a Russian tail
        self.say(f"{RU_TWO} sample-tile-proxy?")                  # a hyphenated identifier outweighed the Cyrillic
        self.say(f"[Image #1] [Image #2] {wrong_layout(RU_TAIL.split()[0])}")   # the image marker counted as speech
        self.assertEqual(self.st["owner"]["lang"], "ru")
        self.assertEqual(self.lang(), "ru")
        self.assertEqual(self.st["owner"]["langs"][-1], "ru")    # the wrong layout is a vote for Russian

    def test_a_few_messages_in_another_language_do_not_switch_the_owners(self):
        # journal: three English messages about a picture in a row, one night, to one session, made the owner "English" until
        # the next morning: the sessions started meanwhile and the watchdog's lines were in English
        for _ in range(5):
            self.say(f"{RU_LONG}, {RU_TAIL}")
        for text in (ENGLISH, "Please check the build, it fails again", "Make the sky in this picture a bit darker"):
            self.say(text)
            self.assertEqual(self.lang(), "ru")

    def russian(self, times):
        for _ in range(times):
            self.say(f"{RU_LONG}, {RU_TAIL}")

    def test_a_day_of_work_in_another_language_does_not_switch_the_owners(self):
        # the same journal: 54 messages in English from noon to the evening, Russian again the next morning
        self.russian(ownerlang.KEEP + 3)
        self.assertEqual(len(self.st["owner"]["langs"]), ownerlang.KEEP)
        for _ in range(54):
            self.say(ENGLISH)
            self.assertEqual(self.lang(), "ru")
            self.now += 480
        self.now += 12 * 3600
        self.russian(ownerlang.KEEP // 2 + 1)
        self.assertNotIn("lang_next", self.st["owner"])   # English leads no more: the next time the day starts anew
        self.now += 48 * 3600
        for _ in range(ownerlang.KEEP):
            self.say(ENGLISH)
        self.assertEqual(self.lang(), "ru")

    def test_a_burst_before_a_silent_day_does_not_switch_the_owners(self):
        # silence is not a day of the other language: eight English messages on Friday evening, the next word on Sunday
        self.russian(ownerlang.KEEP)
        for _ in range(ownerlang.KEEP // 2 + 1):
            self.say(ENGLISH)
        self.now += 2 * DAY
        self.russian(1)
        self.assertEqual(self.lang(), "ru")
        self.say(ENGLISH)
        self.say(ENGLISH)
        self.assertEqual(self.lang(), "ru")

    def test_an_owner_who_switches_to_english_switches_the_hub_and_back(self):
        self.russian(ownerlang.KEEP)
        for _ in range(ownerlang.KEEP):
            self.say(ENGLISH)
        self.now += DAY
        self.say("Why did you try my fix? Run it by the tests and DNS checks")
        self.assertEqual(self.st["owner"]["lang"], "latin")
        self.assertEqual(self.lang(), "en")
        self.assertNotIn("lang_next", self.st["owner"])
        self.russian(ownerlang.KEEP)
        self.assertEqual(self.lang(), "en")
        self.now += DAY
        self.russian(1)
        self.assertEqual(self.lang(), "ru")

    def test_a_new_hub_takes_the_first_language_at_once_and_keeps_it_from_the_full_vote_on(self):
        self.say(ENGLISH)
        self.assertEqual(self.lang(), "en")
        self.russian(2)
        self.assertEqual(self.lang(), "ru")
        self.russian(ownerlang.KEEP)
        for _ in range(ownerlang.KEEP):
            self.say(ENGLISH)                 # all the votes, but not a day yet
        self.assertEqual(self.lang(), "ru")

    def test_a_state_of_a_hub_with_five_votes_is_read_and_goes_on(self):
        self.st["owner"].update(lang="latin", langs=["ru", "ru", "latin", "latin", "latin"])   # saved in the middle of a burst
        self.assertEqual(self.lang(), "en")
        self.say(f"{RU_LONG}, {RU_TAIL}")
        self.assertEqual(self.lang(), "ru")
        self.assertEqual(self.st["owner"]["langs"], ["ru", "ru", "latin", "latin", "latin", "ru"])

    def test_an_english_owner_stays_english_with_commands_and_identifiers(self):
        for text in ("Please make the release today", "Deploy tile-proxy v2.1 to staging, then run npm ls",
                     "Check the CI logs on GitHub and the README.md, why is it red?", "ok",
                     "[Image #1] look at this screen, the button is gone"):
            self.say(text)
        self.assertEqual(self.st["owner"]["langs"], ["latin"] * 4)
        self.assertEqual(self.lang(), "en")


class Detect(unittest.TestCase):
    def test_rows(self):
        yo = "`"
        self.assertIn(yo, KEYS)   # the backtick key types a letter in the Russian layout
        rows = [(wrong_layout(f"{RU_LONG} {RU_TAIL}"), "ru"),                       # all in the wrong layout
                (wrong_layout(f"{RU_LONG[0].upper()}{RU_LONG[1:]}"), "ru"),         # with a capital
                # two letters on the backtick key are not a code span
                (f"{wrong_layout(RU_LONG)}{yo} {wrong_layout(RU_TAIL)}{yo}", "ru"),
                # a letter on the backtick key at the start of one word and the end of another is not a code span
                (f"{yo}{wrong_layout(RU_LONG)} {wrong_layout(RU_TAIL)}{yo} {wrong_layout(RU_TWO)}", "ru"),
                (f"{RU_TWO} release-all-{RU_TAIL[:2]}", "ru"),           # a case ending on an identifier is speech
                (f"{RU_TWO} `git push origin main`{RU_TAIL[:2]}", "ru"),   # so is one on code
                # the wrong layout with a code span of English words in it
                (f"{wrong_layout(RU_LONG)} `git rebase origin main --onto release`", "ru"),
                ("don't cry, it's ok", "latin"),                          # a contraction is one word
                (f"don{chr(0x2019)}t cry, it{chr(0x2019)}s ok", "latin"),   # with a typographic apostrophe too
                (f"{RU_TWO} sample-tile-proxy", None),                               # the identifier is not speech
                (f"{RU_TWO} maps_v2 maps.example.org", None),
                (f"{RU_TWO} infrastructure/frontend", None),    # a name with a slash: no path cut out of it
                (f"{RU_TWO} /home/x/maps ~/maps ../maps", None),                     # paths are still noise
                (f"[Pasted text #1 +40 lines] {RU_TWO}", None),
                ("[Image #1] [Image #2] [Image #3]", None),
                ("Please make the release today", "latin"),
                ("why did you try my fix today, please", "latin"),                   # words whose only vowel is y
                ("npm ls, git status, then cd into the repo and try again", "latin"),
                ("DNS and SSH for the CI are broken again", "latin"),
                ("Bitte mach heute das Release fertig, danke", "latin"),
                ("Bitte prüfe die Größe des Fensters", "latin"),                    # not ASCII: no layout types it
                ("Schöne Grüße für dich", "latin"),                                  # a word is whole with its accents
                ("Hazır mısın? Bugün sürümü çıkaralım", "latin"),
                ("Por favor, revisa la compilación hoy", "latin")]
        for text, want in rows:
            with self.subTest(text=text):
                self.assertEqual(ownerlang.detect(text, prefer="ru"), want)
        # a letter on a punctuation key at the end of a word is read too
        self.assertTrue(ownerlang.speech(wrong_layout(f"{RU_LONG}{KEYS['.']}"), "ru").endswith(KEYS["."]))

    def test_a_layout_keeps_the_current_language_and_never_switches_to_one(self):
        # an English owner's shorthand and command lists have words with no vowel: not a layout for him
        for text in ("ok thx, will chk tmrw and pls rm the tmp dir", "cd ~ && ls -la && pwd && npm ci && tsc",
                     "brb, gtg, ttyl, thx"):
            for prefer in ("latin", None):
                with self.subTest(text=text, prefer=prefer):
                    self.assertNotEqual(ownerlang.detect(text, prefer=prefer), "ru")
        st = reducer.empty()
        st["owner"].update(lang="latin", langs=["latin"] * 4)
        for _ in range(3):
            ownerlang.note(st, "ok thx, will chk tmrw and pls rm the tmp dir", 100)
        self.assertEqual(st["owner"]["lang"], "latin")
        # a language with no layout of its own is not read through another's (it would give Russian letters)
        text = wrong_layout(f"{RU_LONG} {RU_TAIL}")
        self.assertNotIn(ownerlang.detect(text, prefer="uk"), ("ru", "uk"))
        self.assertEqual(ownerlang.detect(text, prefer="ru"), "ru")

    def test_no_interface_text_of_a_latin_language_reads_as_another_layout(self):
        # the threshold was measured on these catalogs (and commit subjects, release notes): no text of them is read
        # as a wrong layout
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "i18n")

        def walk(x):
            if isinstance(x, str):
                yield x
            elif isinstance(x, dict):
                for v in x.values():
                    yield from walk(v)
            elif isinstance(x, list):
                for v in x:
                    yield from walk(v)
        for code in ("en", "de", "es", "fr", "pt-BR", "tr"):
            with open(os.path.join(root, f"{code}.json"), encoding="utf-8") as f:
                texts = list(walk(json.load(f)))
            plain = [ownerlang.NOISE_TEXT.sub(" ", re.sub(r"\{\w+\}", " ", t)) for t in texts]
            wrong = [t for t in plain + [ownerlang.CODE_APART.sub(" ", t) for t in plain] if ownerlang.typed_in_layout(t)]
            self.assertEqual(wrong, [], code)


if __name__ == "__main__":
    unittest.main()

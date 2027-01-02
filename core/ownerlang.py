"""The owner's language from his own words: the script of each message (`detect`), the vote over his latest messages
(`note`) and the language the core names to a session at launch (`known`). The prompt of every session started takes
it (hosts/streamjson.py: LANGUAGE_KNOWN), so a wrong vote reaches the next session and stays in its prompt.

What is not speech is left out before the letters are counted: links, paths, code, email, the hub's own labels, the
markers Claude Code puts for a pasted image or text, identifiers (letters joined by - _ . / or with digits) and Latin
words with no vowel (commands and abbreviations). Latin text typed in another layout (a Russian sentence with the
English layout on) is read through the layout of the owner's current language (the `keyboard` of the language data,
core/langdata.py) and counts as that language: the layout can keep a language, never switch to one (an English owner's
"thx, pls cd back" is shorthand, not a layout; a language without a layout of its own is not read through another's).
A colleague's report: three short messages of a Russian-speaking owner in 40 seconds —
one in the wrong layout, one with a hyphenated identifier, one with an image marker — counted as Latin and switched
the language to English for the sessions started that minute.

stdlib and language data only."""
import re

from core import forms, langdata

_MARKS = r"|\[hub:[^\]]*\]|\[(?:Image|Pasted text) #\d+[^\]]*\]"
# a path starts a word: in owner/repo the tail is not a path, the whole name is an identifier (`_ident`)
_PATH = r"|(?<![\w.~-])(?:~|\.{0,2})/[\w./~-]+"
# what is not speech, in one pass (code spans pair up in the order they are found among links and email)
NOISE = re.compile(r"https?://\S+|`[^`]*`" + _PATH + r"|\S+@\S+" + _MARKS)
# the same without code, for the layout check: in a layout the backtick key types a letter; a code span that stands
# apart from words (CODE_APART) is tried cut first, the text with every backtick kept second (a letter on the backtick
# key at the start of one word and the end of another looks like a span)
NOISE_TEXT = re.compile(r"https?://\S+" + _PATH + r"|\S+@\S+" + _MARKS)
CODE_APART = re.compile(r"(?<!\w)`[^`]*`(?!\w)")
# The owner's language is the most frequent of his latest KEEP messages with a recognizable language, and another one takes
# its place only after it has led for HOLD seconds and the latest AGAIN messages are in it (a burst before a silent day is not
# a day of it): an owner of two languages writes in the second one for hours (a picture,
# a letter, a whole project), and every session started meanwhile would keep it in its prompt. Measured on three months of
# such an owner (8048 messages, 919 of them English): by the latest five alone the language was wrong 88 times for 161
# hours; by 15 alone, 24 times for 92 hours; by 15 with a day of lead, never, and a real switch takes a day and a half.
# (The first two days of that journal, when the owner did write mostly English, are left out of the hours.)
KEEP = 15
HOLD = 24 * 3600
AGAIN = 3
SHORT = 12   # fewer letters than this tell no language

# scripts that name a single language (code ranges); Latin is not a language: English, German and Turkish cannot be
# told apart by letters (languages spec section 4.2: "latin", then down the chain)
SCRIPTS = (("ru", ((0x400, 0x4FF),)),
           ("ar", ((0x600, 0x6FF), (0x750, 0x77F), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF))),
           ("hi", ((0x900, 0x97F),)),
           ("ko", ((0x1100, 0x11FF), (0x3130, 0x318F), (0xAC00, 0xD7AF))),
           ("ja", ((0x3040, 0x30FF),)),
           ("zh-CN", ((0x3400, 0x4DBF), (0x4E00, 0x9FFF))))
SCRIPT_LANGS = {"uk", *(code for code, _ in SCRIPTS)}   # the languages letters tell from Latin
WIDE = {"ko": 2, "ja": 2, "zh-CN": 2}   # a character of these scripts is a syllable or a word, not a letter
# the letters are language data (core/langdata.py, `letters`)
UK = set(langdata.get("uk", "letters", "own", ""))          # letters used only in Ukrainian
RU = set(langdata.get("ru", "letters", "own", ""))          # letters used only in Russian (of the two)
RU_OWN = set(langdata.get("ru", "letters", "own_not_south", ""))   # of those, the ones absent from South Slavic
SOUTH = set(langdata.get("ru", "letters", "south", ""))     # letters of Serbian and Macedonian
# Bulgarian: the hard sign before a consonant (in Russian it is only a separator)
SOUTH_HARD = re.compile(langdata.get("ru", "letters", "south_hard_sign") or langdata.NEVER)

# Another layout: Latin words of a language with vowels have a vowel in nearly every word; a Russian sentence typed
# with the English layout has none in most (its vowels sit on other keys). Measured on a week of the owner's messages
# turned into the wrong layout and on the Latin interface catalogs, commit subjects and release notes: a share of 0.4
# of the letters in words without a vowel catches nine in ten, and no Latin text. A word whose only vowel is "y" (my,
# why, try) is left out of both sides: English has many, and the key of y types a common letter in the Russian layout.
VOWELS = frozenset("aeiou")
LAYOUT_SHARE = 0.4
LAYOUTS = langdata.keyboards()
_PUNCT = "".join(sorted({k for keys in LAYOUTS.values() for k in keys if not k.isalpha()}))
_P = re.escape(_PUNCT) if _PUNCT else ""
# a word typed in a layout: Latin letters and the layout's other keys inside and around it (a letter can sit on a
# punctuation key at either end)
LAYOUT_WORD = re.compile(rf"[{_P}]?[A-Za-z](?:[A-Za-z{_P}]*[A-Za-z{_P}])?" if _P else r"[A-Za-z]+")
TOKEN = re.compile(r"\S+")
_ACCENTED = "".join(f"{chr(a)}-{chr(b)}" for a, b in ((0xC0, 0xD6), (0xD8, 0xF6), (0xF8, 0x24F)))
# a whole Latin word: its accented letters and an apostrophe inside it too (don't)
LATIN_WORD = re.compile(f"[A-Za-z{_ACCENTED}]+(?:['{chr(0x2019)}][A-Za-z{_ACCENTED}]+)*")
NOT_LATIN = re.compile(f"[{chr(0)}-{chr(0x24F)}]")   # what is left of an identifier: the letters of another script


def _ident(token, dots):
    """An identifier, not speech: an ASCII letter and a digit, or letters joined by - _ / (and by a dot when the text
    is not in another layout: there the dot is a letter's key)."""
    word = token.strip("()[]{}<>\"'«»,;:!?*").strip("./-")
    if not re.search(r"[A-Za-z]", word):
        return False
    return bool(re.search(r"\d", word) or "_" in word.strip("_") or re.search(r"\w[-/]\w", word)
                or (dots and re.search(r"\w\.\w", word)))


def _strip_idents(text, dots):
    """Identifiers left out; the letters of another script in one stay (a case ending after a hyphen is speech)."""
    return TOKEN.sub(lambda m: f" {NOT_LATIN.sub('', m.group())} " if _ident(m.group(), dots) else m.group(), text)


def _layout_words(text):
    """The words of a text that may be typed in another layout: no abbreviations (two capitals or more)."""
    return [w for w in LAYOUT_WORD.findall(text) if not (len(w) > 1 and w.isupper())]


def typed_in_layout(text):
    """Whether the Latin of a text (noise already removed) is another script typed in the wrong layout: no Latin letter
    outside ASCII (a layout types only ASCII), and LAYOUT_SHARE of the letters of its words in words without a vowel."""
    if not LAYOUTS or any(c.isalpha() and not c.isascii() and ord(c) < 0x250 for c in text):
        return False
    words = [w.lower() for w in _layout_words(_strip_idents(text, dots=False))]
    return sum(c.isalpha() for w in words for c in w) >= SHORT and _bare_share(words) >= LAYOUT_SHARE


def _bare_share(words):
    """The share of the letters in words without a vowel (the keys of other characters do not count); words whose only
    vowel is "y" are left out."""
    words = [w for w in words if not ("y" in w and not VOWELS.intersection(w))]
    letters = sum(c.isalpha() for w in words for c in w)
    return sum(c.isalpha() for w in words if not VOWELS.intersection(w) for c in w) / letters if letters else 0


def retyped(text, keys):
    """A text with its Latin words read through a layout (identifiers and abbreviations are noise)."""
    def word(m):
        w = m.group()
        if len(w) > 1 and w.isupper():
            return " "
        return "".join((keys.get(c.lower(), c).upper() if c.isupper() else keys.get(c, c)) for c in w)
    return LAYOUT_WORD.sub(word, _strip_idents(text, dots=False))


def speech(text, prefer=None):
    """The text with what is not speech left out, and the layout of prefer (the owner's current language) read
    through. A word with a letter outside ASCII is a word of a language, not an abbreviation."""
    keys = LAYOUTS.get(prefer)
    if keys:
        words = NOISE_TEXT.sub(" ", text or "")
        for each in (CODE_APART.sub(" ", words), words):
            if typed_in_layout(each):
                return retyped(each, keys)
    words = _strip_idents(NOISE.sub(" ", text or ""), dots=True)
    return LATIN_WORD.sub(lambda m: m.group() if not m.group().isascii() or set("aeiouy").intersection(
        m.group().lower()) else " ", words)


def _counts(words):
    counts = {}
    for c in words:
        o = ord(c)
        code = "latin" if o < 0x250 and c.isalpha() else \
            next((k for k, spans in SCRIPTS if any(a <= o <= b for a, b in spans)), None)
        if code:
            counts[code] = counts.get(code, 0) + WIDE.get(code, 1)
    if "ja" in counts:   # Japanese is also written with han characters
        counts["ja"] += counts.pop("zh-CN", 0)
    return counts


def _cyrillic(words):
    """Russian, Ukrainian or None for Cyrillic text."""
    low = words.lower()
    # Serbian, Macedonian (their own letters), Bulgarian (the hard sign is a vowel, before a consonant): the hub
    # has no such languages, so we do not count them as Russian; the Russian hard sign is only a separator
    # (as in "podyezd")
    if not any(c in RU_OWN for c in low) and (any(c in SOUTH for c in low) or SOUTH_HARD.search(low)):
        return None
    return "uk" if sum(c in UK for c in low) > sum(c in RU for c in low) else "ru"


def detect(text, prefer=None):
    """The language of the owner's text by script: a code (ru, uk, ar, hi, ko, ja, zh-CN) or "latin" for Latin script,
    language unknown. Cyrillic is Russian or Ukrainian by letters that only one of them has (Bulgarian, Serbian,
    Macedonian give None, we do not guess); kana means Japanese, han characters without kana mean Chinese. What is not
    speech is left out (`speech`; 09.10: a Russian message with an MR link was classed as "English"); short text
    (under SHORT letters) gives None. A tie is not Latin: a couple of English words do not make a message English.
    prefer: the owner's current language, whose layout reads a text typed in the wrong one; without it, or for a
    language with no layout, no layout is read."""
    words = speech(text, prefer)
    counts = _counts(words)
    if sum(counts.values()) < SHORT:
        return None
    code = max(counts, key=lambda k: (counts[k], k != "latin"))
    return _cyrillic(words) if code == "ru" else code


def vote(value):
    """A history vote: old words become codes; the old "English" and the code en (the pre-language detector called any
    Latin text that) become "latin"."""
    code = forms.lang_code(value)
    return "latin" if code == "en" else code


def note(st, text, ts):
    """A message of the owner at ts: its language is a vote. Until there are KEEP votes (a new hub) the most frequent one
    is the owner's at once; then another one has to lead for HOLD (`lang_next`: which one leads and since when) and still
    be written in (AGAIN)."""
    me = st["owner"]
    lang = detect(text, prefer=forms.lang_code(me.get("lang")))
    if not lang:
        return
    # old words in the vote history become codes: the vote is not thrown off at the seam
    seen = [vote(x) for x in (me.get("langs") or [])[-(KEEP - 1):]] + [lang]
    me["langs"] = seen
    leads = max(dict.fromkeys(reversed(seen)), key=seen.count)   # a tie goes to the latest
    now, ahead = vote(me.get("lang")), me.pop("lang_next", None)
    if now and leads != now and len(seen) == KEEP:
        if not ahead or ahead["lang"] != leads:
            ahead = {"lang": leads, "since": ts}
        if ts - ahead["since"] < HOLD or seen[-AGAIN:] != [leads] * AGAIN:
            me["lang_next"] = ahead
            return
    me["lang"] = leads


def known(st):
    """The owner's language: from his last message; after a restart, until he has written, from his messages in the
    state, newest first (09.10: the language rule with no language, and the secretary answered in English again);
    there no language is known yet, so no layout is read."""
    if not st:
        return None
    lang = (st.get("owner") or {}).get("lang")
    if lang:
        lang = forms.lang_code(lang)
        # Latin in the rule to sessions means "English", as before languages (spec section 4.2, "only the general
        # rule", with the prompt slice S3 and its evals)
        return "en" if lang == "latin" else lang
    mine = sorted((m for m in (st.get("messages") or {}).values() if m.get("from_owner")),
                  key=lambda m: m.get("created") or 0, reverse=True)
    lang = next((x for x in (detect(m.get("own_words") or m.get("text")) for m in mine) if x), None)
    return "en" if lang == "latin" else lang

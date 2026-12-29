// The few phrases the page does by itself (phrases.js): only when the phrase is the form and nothing else.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { createPhrases } from "../../modules/web/bundled/dive/phrases.js";

const catalog = (lang) => JSON.parse(readFileSync(new URL(`../../i18n/${lang}.json`, import.meta.url), "utf8"));
const phrases = (lang) => { const c = catalog(lang); return createPhrases((key) => c[key] ?? key); };

test("\"show my errands\" is the page's own: the list opens with no line of it in the model's instruction", () => {
  // a line about the list there made the model act on words said to somebody else ("let us go on with the agenda")
  const en = phrases("en");
  assert.equal(en.exact("Show my errands."), "errands");
  assert.equal(en.exact("The list of errands"), "errands");
  assert.equal(en.exact("is my errand with maps done?"), "");   // anything longer is the model's to read
  assert.equal(en.exact("stop"), "stop");
});

test("in every language the phrase is said with the word the plate has for errands", () => {
  for (const lang of ["en", "ru", "uk", "de", "es", "fr", "pt-BR", "tr", "ja", "ko", "zh-CN", "hi", "ar"]) {
    const c = catalog(lang), low = (s) => s.toLocaleLowerCase(lang);   // (the capital dotted I of one language is not "i" with a dot after it)
    const word = low(c["web.dive.errands"]), forms = low(c["web.dive.say_errands"]).split("|");
    assert.ok(forms.length > 2 && forms.every(Boolean), lang);
    // the plate's own word, or a form of it (a case ending), is in the forms
    assert.ok(forms.some((f) => f.includes(word.slice(0, Math.max(2, word.length - 2)))), `${lang}: ${word} | ${forms.join(", ")}`);
  }
});

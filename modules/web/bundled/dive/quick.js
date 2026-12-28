// What the page does without asking any model: the plain requests people make most, in the many ways they say them. "Open
// <name>", "go back", "close it", "scroll down", "the next one", "find …", "press <a button's words>". The words are in the
// catalogs (web.dive.say_*): "core|core+more|more" — a phrase is of that kind when one of the core words is in it and
// nothing is left of it but the "more" ones and politeness. Anything else is not ours: null, and the small model reads it.
import { plain } from "./sounds.js";

const EN = {
  back: "back|return+go|get|take|me|to|the|previous|page|screen|where|i|was",
  close: "close+it|this|that|the|window|menu|panel|sheet|dialog|settings",
  home: "home+go|take|me|to|the|page|main|hub",
  list: "session list|list of sessions|all sessions|to the list+go|back|show|open|me|the",
  down: "down|lower|further+scroll|go|page|a|bit|little|more",
  up: "up|higher+scroll|go|page|a|bit|little|more",
  end: "end|bottom+scroll|go|to|the|very",
  top: "top|beginning+scroll|go|to|the|very",
  next: "next+open|show|go|to|the|session|one|chat",
  prev: "previous session|previous one|previous chat+open|show|go|to|the",
};
// what the page knows by itself and says at once; two of them may stand in one phrase: "who is working and who waits for me"
const EN_INFO = {
  working: "who is working|who s working|who works|who is busy|what is running+now|right|at|the|moment|currently",
  waiting: "who is waiting|who s waiting|who waits|what is waiting|what s waiting|who needs me+for|me|now",
  speed: "how fast|how quick|how quickly|what speed+is|does|do|are|it|this|that|all|you|your|the|function|feature|voice|control|hub|work|working|works|answer|react|here|run",
  can: "what can you do|what do you do|who are you|what are you|what can i say|what can i ask|how do you work+you|for|me|here|else|all|at",
  news: "what is new|what s new|any news+in|the|last|past|hour|today|now|for|over|within|here|on|hub",
  limits: "limit|limits+how much|how many|what|is|s|are|left|of|the|my|our|do|i|we|have|week|weekly|remaining",
};
// questions about one session, * is its name
const EN_ASK = "what is * doing|what s * doing|what does * do|what is * working on|what s * working on|what is * up to|what about *|what s up with *|what s with *|how is *|how s * doing|how is * doing|status of *|what is the status of *|has * finished|is * done|did * finish|is * working|why has * stopped|why did * stop|why is * waiting|what is * waiting for|where did we leave off with *|what did * say|what has * done";
const EN_WORDS = { open: "open|show|show me|go to|switch to|take me to", press: "press|click|choose|select|turn on|turn off|enable|disable|expand|collapse|switch to|set", off: "turn off|disable|collapse",
  on: "turn on|enable|expand", find: "find|search for|search|look for", about: "everything about|all about|about", reply: "answer|reply to", tell: "tell|ask|let|write to|say to|remind|remark|note", let: "let|remark|note", what: "what|why|who|when|how|where|which|has|is|did|does", more: "more details|details|more|tell me more|in detail", kind: "the|session|chat|agent|section|tab|page|button|menu|to", polite: "please|now|well|okay|ok|so|then|let s|can you|could you", repeat: "i said|i told you", send: "send", again: "again|once more|repeat", hey: "hub|hey hub|okay hub", one: "which session|what session|who|which one", which: "that|which|who|whose|where|when", it: "it|he|she|him|her|that one|this one" };

const SOLID = /[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]/u;   // written without spaces, or with endings joined to the word
const NOBODY = new Set(["me", "us", "them"]);   // "tell me how billing is doing" is a question about billing
const FAINT = 0.45;   // a name alike enough to ask about, too little to open
const ABOUT = 14;     // words: a longer phrase is no question about one session, and to look through it for names takes long
const SOLE = 0.55;    // alike enough to open, when no other name is anywhere near; "show me the details" is 0.53 of "tiles"

export function createQuick(t, sounds) {
  const forms = (key, en) => [...new Set([...en.split("|"), ...t(`web.dive.${key}`).split("|")].map(plain).filter(Boolean))].sort((a, b) => b.length - a.length);
  const bags = Object.fromEntries(Object.entries(EN).map(([k, en]) => {
    const [core, more = ""] = t(`web.dive.say_go_${k}`).split("+"), [enCore, enMore = ""] = en.split("+");
    const list = (...x) => x.join("|").split("|").map(plain).filter(Boolean);
    return [k, [[list(enCore), list(enMore)], [list(core), list(more)]]];
  }));
  const words = Object.fromEntries(Object.entries(EN_WORDS).map(([k, en]) => [k, forms(k === "off" ? "say_off_it" : `say_${k}`, en)]));
  const without = (text, list) => list.reduce((s, f) => { while (` ${s} `.includes(` ${f} `)) s = ` ${s} `.replace(` ${f} `, " ").trim(); return s; }, text);
  const head = (text, list) => list.find((f) => text === f || text.startsWith(f + " "));
  const cut = (text, f) => text.slice(f.length).trim();
  const says = (p, list) => list.some((f) => (SOLID.test(f) ? p.includes(f) : ` ${p} `.includes(` ${f} `)));   // its own words are among them
  // "press", "switch to the": nothing is named yet
  function verbOnly(text) {
    const verb = head(text, words.press) || head(text, words.open);
    return !!verb && cut(text, verb).split(" ").every((w) => !w || words.kind.includes(w));
  }
  // `hey` — the hub called by its name, before a request only: after "open" it is the session of that name
  // `repeat` — "I said open maps", "go back, I said"; at the end of a search or a question they are its own words
  const last = (text) => (head(text, words.find) || words.what.includes(text.split(" ")[0]) ? words.polite : [...words.repeat, ...words.polite]);
  function polite(text, hey = []) {
    for (;;) {
      const f = head(text, hey) || head(text, words.repeat) || head(text, words.polite), g = last(text).find((x) => text.endsWith(" " + x));
      const left = g && text.slice(0, -g.length).trim();
      // a verb alone is no request: "press now" is about the tab "Now"
      if (f && f !== text) text = cut(text, f); else if (g && !verbOnly(left)) text = left; else return text;
    }
  }
  const facts = Object.fromEntries(Object.entries(EN_INFO).map(([k, en]) => { const both = [en, t(`web.dive.say_go_${k}`)].map((x) => x.split("+").map((y) => y.split("|").map(plain).filter(Boolean)));
    return [k, both.map(([core, more = []]) => [core.sort((a, b) => b.length - a.length), more])]; }));
  function infoOf(text) {
    let left = text; const what = [], extra = ["and", ...plain(t("web.dive.say_and")).split(" ")];
    for (const [k, both] of Object.entries(facts)) for (const [core, more] of both) {
      const c = core.find((x) => ` ${left} `.includes(` ${x} `));
      if (c && !what.includes(k)) { what.push(k); left = without(left, [c]); extra.push(...more); }
    }
    return what.length && !without(left, extra.sort((a, b) => b.length - a.length)) ? what : null;
  }
  const asks = `${EN_ASK}|${t("web.dive.say_ask")}`.split("|").filter((x) => x.includes("*")).map((x) => x.split("*").map(plain)).sort((a, b) => b.join("").length - a.join("").length);
  const asking = new Set(asks.flat().join(" ").split(" "));   // the words questions are made of
  // the session a plain question is about; its words are all known and its name is near enough
  // people nearby ask each other the same: a session asleep for days counts only by its whole name
  const awake = (text, items) => items.filter((x) => x.session && (!x.idle || x.names.some((n) => ` ${text} `.includes(` ${plain(n)} `))));
  function asked(text, all, focus) {
    const items = awake(text, all);
    for (const [before, after] of asks) {
      if ((before && !text.startsWith(before + " ")) || (after && !text.endsWith(" " + after)) || before.length + after.length + 1 >= text.length) continue;
      const rest = text.slice(before.length, text.length - after.length).trim();
      if (focus && words.it.includes(rest)) return { id: focus, score: 1 };
      const got = named(rest, items);
      if (got?.id && got.score >= 0.8) return got;
    }
    return null;
  }
  const bagOf = (text) => Object.keys(bags).find((k) => bags[k].some(([core, more]) => core.some((c) => ` ${text} `.includes(` ${c} `)
    && !without(without(without(text, [c]), more), core))));
  function named(rest, items, choose = (text) => sounds.pick(text, items)) {
    const kinds = () => { for (let f; (f = head(rest, words.kind)) && f !== rest;) rest = cut(rest, f); };
    kinds(); rest = polite(rest); kinds();
    const last = words.kind.find((f) => f.length > 2 && rest.endsWith(" " + f));   // "the plugins section"
    if (last) rest = rest.slice(0, -last.length).trim();
    return rest && choose(rest);
  }
  // "the session that mended the relay", "who did the tiles", "… and open it": not words to look for but a task
  function task(rest) {
    const all = rest.split(" "), ands = new Set(["and", "then", ...plain(t("web.dive.say_and")).split(" ")]);
    if (words.one.some((x) => rest.startsWith(x + " ")) && words.what.includes(all[0])) return true;
    return all.some((w, i) => (words.kind.includes(w) && !words.which.includes(w) && words.which.includes(all[i + 1]))
      || (ands.has(w) && [words.open, words.press, words.tell].some((list) => head(all.slice(i + 1).join(" "), list))));
  }
  function faint(text, items) {
    const p = polite(plain(text), words.hey), open = head(p, words.open);
    return (open && named(cut(p, open), items, (rest) => sounds.rank(rest, items, FAINT).map((x) => ({ ...x, long: sounds.long(rest) })))) || [];
  }
  return {
    // "open the settings and turn on …": the place the phrase begins with, when a request with a verb of its own comes after
    // it → { id, rest: the words after it as they were written }. Only a place: to open it twice does no harm
    lead(text, world) {
      const whole = plain(text).split(" "), all = polite(plain(text), words.hey).split(" ");
      const ands = new Set(["and", "then", ...plain(t("web.dive.say_and")).split(" ")]), i = all.findIndex((w, n) => n > 1 && ands.has(w));
      let from = i;
      while (from > 0 && ands.has(all[from])) from += 1;
      const rest = i > 0 ? all.slice(from).join(" ") : "";
      if (!rest || !([words.open, words.press, words.tell, words.reply, words.find].some((list) => head(rest, list)) || bagOf(rest))) return null;
      const got = this.read(all.slice(0, i).join(" "), world);
      if (got?.do !== "open" || !got.sure || got.wait) return null;
      // a written word may be several here ("hub-dev"), and politeness stands before them
      let left = ` ${whole.join(" ")} `.indexOf(` ${all.join(" ")} `);
      left = whole.join(" ").slice(0, left).split(" ").filter(Boolean).length + from;
      const raw = text.trim().split(/\s+/), at = raw.findIndex((w) => { if (left <= 0 && plain(w)) return true; left -= plain(w).split(" ").filter(Boolean).length; return false; });
      return at > 0 ? { id: got.id, rest: raw.slice(at).join(" ") } : null;
    },
    // world: { places: [{ id, names }], controls: [{ id, names }] } → { do, … } or null
    read(text, world) {
      const p = polite(plain(text), words.hey);
      if (!p) return null;
      const bag = bagOf(p);
      if (bag) return { do: bag, sure: true, brief: true };
      const what = infoOf(p);
      if (what) return { do: "info", id: what.join("+"), sure: true };
      const about = asked(p, world.places, world.focus);
      if (about) return { do: "ask", id: about.id, sure: true };   // it only shows a line: a name that goes on corrects it
      if (world.focus && words.more.includes(p)) return { do: "more", id: world.focus, sure: true };
      const find = head(p, words.find);
      if (find) {
        let rest = cut(p, find);
        if (task(rest)) return null;
        const about = head(rest, words.about);
        if (about) rest = cut(rest, about);
        // how many words to look for, and how many of politeness stand after them
        const whole = plain(text), after = whole.slice(whole.lastIndexOf(p) + p.length).trim();
        return rest ? { do: "find", words: rest.split(" ").length, after: after ? after.split(" ").length : 0, wait: true } : null;
      }
      const open = head(p, words.open), press = head(p, words.press);
      const verb = open && press ? [open, press].sort((a, b) => b.length - a.length)[0] : open || press;
      // "open it": the session last spoken of
      if (open && world.focus && words.it.includes(polite(cut(p, open)))) return { do: "open", id: world.focus, sure: true };
      // a button may be called by its whole caption, its verb with it: "show all"
      const best = (list) => verb && [named(cut(p, verb), list), sounds.pick(p, list)].filter((x) => x?.id).sort((a, b) => b.score - a.score)[0];
      const got = open && named(cut(p, open), world.places), hit = best(world.controls || []), own = best(world.theirs || []);
      if (own?.score >= 0.85 && own.score > Math.max(got?.score || 0, hit?.score || 0)) return { do: "theirs", id: own.id, wait: true };
      if (got?.id && !(hit?.score > got.score)) return { do: "open", id: got.id, longer: got.longer, sure: got.score >= 0.85 };
      if (hit && (press || hit.score >= 0.85)) return { do: "press", id: hit.id, want: head(p, words.off) ? false : head(p, words.on) ? true : null, sure: hit.score >= 0.85 };
      return got?.ids ? { do: "which", ids: got.ids, wait: true } : null;
    },
    // it asks to press, turn on or off, set something; a verb that opens too ("switch to") is not taken for it
    presses(text) { const p = polite(plain(text), words.hey); return !!head(p, words.press) && !head(p, words.open); },
    // it begins as a question and asks to do nothing: for it the page is not touched, whatever the model makes of it
    question(text) {
      const p = polite(plain(text), words.hey), has = (list) => list.some((w) => ` ${p} `.includes(` ${w} `));
      // a mark at its end: a question, unless a request stands at the beginning; "tell me how many" asks too
      if (/[?\uff1f\u061f]\s*$/u.test(text)) {
        const tell = head(p, words.tell), next = tell ? cut(p, tell).split(" ")[0] : "";
        return tell ? NOBODY.has(next) || words.polite.includes(next) || words.what.includes(next) : ![words.reply, words.open, words.find, words.press, words.send].some((x) => head(p, x));
      }
      return words.what.includes(p.split(" ")[0]) && !head(p, words.reply) && !has(words.tell) && !has(words.open) && !has(words.find) && !has(words.press);
    },
    // it says "it" or "there" instead of a name; it has a verb of opening, of pressing
    bare: (text) => polite(plain(text), words.hey),
    means(text) {
      const p = polite(plain(text), words.hey), has = (list) => list.some((w) => ` ${p} `.includes(` ${w} `));
      return { points: has(words.it), opens: has(words.open), presses: has(words.press), wants: has(words.off) ? false : has(words.on) ? true : null, sends: says(p, words.send), repeats: p.split(" ").length < 5 && says(p, words.again) };
    },
    // the beginning of a plain question whose name has not been said yet: nothing to ask about so far
    begun: (text) => { const p = polite(plain(text), words.hey); return asks.some(([before]) => before === p); },
    // a question of other words that names one session and asks to do nothing: its data goes with the first request
    about(text, items) {
      const p = polite(plain(text), words.hey), has = (list) => list.some((w) => ` ${p} `.includes(` ${w} `));
      const who = words.one.some((w) => p.startsWith(w + " "));   // "which session mended the relay": the name itself is asked for
      if (p.split(" ").length > ABOUT || !has(words.what) || head(p, words.reply) || has(words.tell) || has(words.open) || has(words.find) || has(words.press)) return "";
      const all = p.split(" ").filter((w) => !asking.has(w)), out = new Map(), near = awake(p, items);
      for (let i = 0; i < all.length; i++) for (const n of [1, 2, 3]) {
        const part = all.slice(i, i + n);
        if (part.length < n || part.join("").length < 4 || part.some((w) => words.what.includes(w))) continue;
        const [first, next] = sounds.rank(part.join(" "), near);
        if (first?.score >= 0.9 && first.score - (next?.score || 0) >= 0.05) out.set(first.id, 1);
      }
      const [only] = out.size === 1 ? out.keys() : [];
      return only && (!who || near.find((x) => x.id === only).names.some((n) => ` ${p} `.includes(` ${plain(n)} `))) ? only : "";
    },
    // nothing was near enough and the model has not understood either: the nearest names, to ask about
    guess(text, items, most = 2) {
      const near = faint(text, items);
      return near.filter((x) => x.score >= FAINT && x.rate >= near[0].rate - 0.05 * most).slice(0, most).map((x) => x.id);
    },
    // the only name it can be: far ahead of any other
    sole(text, items) { const [first, next] = faint(text, items); return first?.long && first.score >= SOLE && first.rate - (next?.rate || 0) >= 0.15 ? first.id : ""; },
    // the names that sound like some words of a longer request, for the model: "tell billin to check…" → billing
    near(text, items) {
      const said = plain(text).split(" ").slice(0, 8), out = new Set();
      for (let i = 0; i < said.length; i++) for (const n of [1, 2]) {
        const part = said.slice(i, i + n);
        // the words of a question sound like names too, and stand in every other question: "how is" names nobody, unless a
        // session is called exactly that
        if (part.length === n && (!part.every((w) => asking.has(w)) || items.some((x) => x.names.some((name) => plain(name) === part.join(" ")))) && part.join("").length > 3) { const [first] = sounds.rank(part.join(" "), items); if (first?.score >= 0.6) out.add(first.id); }
      }
      return [...new Set([...this.guess(text, items, 4), ...out])].slice(0, 5);
    },
    // "tell billing to …", "billing, …": the session the words are said to by its name → its id, "hub" for the hub. "Let mail go
    // out at nine" is said to nobody by name: it is the open session's
    told(text, items) {
      const near = items.filter((x) => x.session), p = polite(plain(text)), verbs = words.tell.filter((v) => !words.let.includes(v)), verb = head(p, verbs);
      const isHub = (w) => words.hey.some((h) => !h.includes(" ") && w.startsWith(h) && w.length - h.length < 3);
      const first = (all) => {
        const hub = isHub(all[0]);   // "the hub" itself, unless the name goes on: "hub dev"
        let best = null;
        for (let n = hub ? 2 : 1; n <= Math.min(3, all.length); n++) { const got = sounds.pick(all.slice(0, n).join(" "), near); if (got?.id && got.score >= (hub ? 0.9 : 0.85) && got.score > (best?.score || 0)) best = got; }
        return best?.id || (hub ? "hub" : "");
      };
      if (verb && verb !== p) {
        // an article, a preposition or "the session" may stand before the name, "session" after it is not looked at
        const all = cut(p, verb).split(" ");
        for (let i = 0; i < Math.min(3, all.length); i++) { const got = first(all.slice(i)); if (got) return got; if ((all[i].length > 3 && !words.kind.includes(all[i])) || NOBODY.has(all[i]) || words.it.includes(all[i]) || words.what.includes(all[i])) break; }
        return "";
      }
      const call = /^([^,:\u060c\u3001\uff0c\uff1a\n]{2,40})[,:\u060c\u3001\uff0c\uff1a]\s*(\S.{3,})$/u.exec(text.trim());   // called by its name, and something is said to it
      const name = call ? polite(plain(call[1])) : "";
      if (name && name.split(" ").length < 4) {
        if (words.hey.includes(name)) return "hub";
        const got = sounds.pick(name, near), hub = isHub(name.split(" ")[0]);
        if (got?.id && got.score >= 0.9 && !(hub && !name.includes(" "))) return got.id;   // "hub 2" is a session, "hub" is the hub
        if (hub) return "hub";
      }
      // languages that put the verb last or write without spaces: the exact name at the beginning, and a "tell" after it
      const solid = verbs.find((v) => SOLID.test(v) && p.startsWith(v)), rest = solid ? p.slice(solid.length).trim() : p, tells = solid || verbs.some((v) => (SOLID.test(v) ? v.length > 1 && p.includes(v) : p.endsWith(" " + v)));
      const own = tells && near.filter((x) => x.names.some((n) => rest.startsWith(plain(n)) && !/^[a-z0-9]/.test(rest.slice(plain(n).length)))).sort((x, y) => y.id.length - x.id.length)[0];
      return own ? own.id : tells && solid && isHub(rest.slice(0, 3)) ? "hub" : "";
    },
    // with a session open the words are said to it, unless they are plainly for the page: short, and nothing else than a request
    // of the page. In doubt they are the session's
    plainly(text, got, { open, told }) {
      if (!got || got.do === "find") return false;
      if (got.do === "info") return got.id.split("+").every((x) => ["waiting", "working", "limits"].includes(x));
      if (got.do === "ask") return got.id !== open;
      if (got.do === "more") return told;
      return !["open", "which", "press", "theirs"].includes(got.do) || got.sure || polite(plain(text), words.hey).split(" ").length < 4;
    },
    // the name alone, as an answer to "which one?" — "open dmg2" is one too
    name(text, items) { const p = polite(plain(text)), f = head(p, words.open); return named(f && f !== p ? cut(p, f) : p, items)?.id || ""; },
  };
}

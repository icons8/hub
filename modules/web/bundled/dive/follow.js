// The window follows the talk (watch.js), on the page: the session the words went to is opened, and when it answers the
// feed is put where its answer begins. Where the person was busy or had gone elsewhere, the session is not opened and the
// plate says the answer's first line instead; it stands until the next thing the plate says, or its cross.
import { S } from "/static/js/state.js";
import { receiptOf } from "/static/js/api.js";
import { go, goCard } from "/static/js/dialogs.js";
import { shown } from "./screen.js";
import { createWatch } from "./watch.js";

const EVERY = 400;     // ms between two looks at the snapshot while an answer is waited for
const TYPED = 5000;    // ms after a key: the person is typing
const DRAWN = 3000;    // ms the session that is opened may take to come onto the screen
const GAP = 16;        // px over the beginning of the answer (--space-4)
const ASKED = 40;      // times the core is asked for the number of a message that went
const nap = (ms) => new Promise((r) => setTimeout(r, ms));

export function attachWatch(dive) {
  const news = [];       // what the plate is to say, the newest alone: { note, seen, name, request - the card it tells of }
  let timer = 0, key = 0, mine = "", landing = 0, moves = 0, round = 0;
  const asked = new Map();   // the page's number of a message → times the core was asked for its own

  function open(name, card) {
    if (/^q\d+$/.test(card || "")) goCard(name, card); else go(name);
    mine = location.hash;   // the voice's own move, not the person's
  }
  // the feed of the session, once it is on the screen: at its end (their message), or where the last answer begins - an
  // answer shorter than the window is seen whole at the end
  async function land(name, where) {
    const turn = ++landing, at = moves;
    for (const end = Date.now() + DRAWN; shown() !== name && Date.now() < end;) await nap(100);
    await nap(200);   // the page has drawn the feed and put it by its own rules
    const f = document.querySelector("main .feed");
    if (turn !== landing || at !== moves || shown() !== name || !f) return;   // they have moved meanwhile: it stays where they put it
    const last = where === "answer" && [...f.querySelectorAll(".row.out")].at(-1);
    const top = last ? last.getBoundingClientRect().top - f.getBoundingClientRect().top + f.scrollTop - GAP : 0;
    f.scrollTop = last && f.scrollHeight - top > f.clientHeight ? top : f.scrollHeight;
  }
  function tell({ name, text, card, moved, request = "", messages = [] }) {
    const line = [dive.t(card ? "web.dive.asks" : "web.dive.answered", { name: dive.named(name) }), text].filter(Boolean).join(": ");
    dive.clear();   // what stood under the plate and waited for nothing gives way: a session has answered (not a word that asks them to say it again)
    // one news at a time: the newest stands at once, with no press on the one before it; and what a session said earlier
    // (its question) is over once it says more
    for (let i = news.length - 1; i >= 0; i -= 1) if (!moved || news[i].name === name) news.splice(i, 1);
    // the answer that is open on the screen needs no word of the plate: the same line would stand over it and cover the feed.
    // The plate tells only of what was not shown - the person was busy, or had gone elsewhere
    if (!moved) { dive.only?.(self); news.push({ note: { line, more: "", stay: true }, seen: false, name, request }); }
    dive.told?.(name, { messages, card });   // the news of the errand these words began is this very answer (errands.js)
    dive.happened(`${name} ${card ? "asks the person a question, a card" : "has answered what the person passed to it"}: ${moved
      ? "it is on the screen now" : "the plate says so, the session was not opened - the person is busy with something else; \"show\" opens it"}`);
    dive.redraw();
  }
  const watch = createWatch({ sessions: () => S.snap?.sessions || [], messages: () => S.snap?.messages || {}, shown, open, land, tell,
    typing: () => Date.now() - key < TYPED, engaged: () => dive.engaged() });

  // the core's number of a message that went: by it the snapshot says when the session's turn on these words begins
  async function number(name, id, turn = round) {
    if (asked.get(id) === -1 || (asked.get(id) || 0) >= ASKED) return;
    const n = (asked.get(id) || 0) + 1;
    asked.set(id, -1);   // (it is being asked for)
    const got = await receiptOf(name, id);
    if (turn !== round) return;
    asked.set(id, got.receipt === "refused" || got.receipt === "unknown" ? ASKED : n);
    if (got.receipt === "accepted" && (got.id || got.seq)) watch.sent(id, got.id || `m${got.seq}`);
  }
  function rest() { clearInterval(timer); timer = 0; asked.clear(); }
  function look() {
    for (const [name, id] of watch.owes()) if (id) number(name, id);
    watch.look();
    // a question that has been answered, here or anywhere, is news no more: its line goes by itself
    const open = (n) => !n.request || (S.snap?.sessions || []).some((s) => s.name === n.name && (s.pending || []).some((p) => p.request_id === n.request));
    const stood = news.length;
    for (let i = stood - 1; i >= 0; i -= 1) if (!open(news[i])) news.splice(i, 1);
    if (news.length !== stood) dive.redraw();
    if (watch.idle() && !news.some((n) => n.request)) rest();
  }
  const self = {
    awaits: (name) => watch.waiting().includes(name),   // its answer is still to be shown or told of
    // another part has a newer news: the one that was read here gives way; one that has not stood on the plate yet (it came
    // while a list was open) is still to be told
    hush() { for (let i = news.length - 1; i >= 0; i -= 1) if (news[i].seen) news.splice(i, 1); },
    // words have gone to this session, under the page's number `id` of their message; moved - the person has asked for another
    // place since they said them: the window stays there
    passed(name, id = "", moved = false) {
      watch.passed(name, id, moved);
      if (id) number(name, id);
      if (!timer && !watch.idle()) timer = setInterval(look, EVERY);
    },
    // all of a phrase has been done: the window goes where it is owed at once, not at the next look
    settled() { if (timer) look(); },
    // the person's own hand on the page (main.js tells: a press, a scroll, a key - not on the plate)
    hand(kind) {
      if (kind === "keydown") key = Date.now();
      moves += 1; watch.touched();
    },
    // a place the voice did not open itself: by their hand, or by their word
    went() { if (location.hash !== mine) { moves += 1; watch.touched(); } },
    // free - nothing else stands under the plate: the news is said; something else has come over a news already said - it is done
    news(free) {
      if (!news.length) return null;
      if (free) { news[0].seen = true; return news[0].note; }
      if (news[0].seen) news.shift();
      return null;
    },
    read: () => !!news.shift(),
    off() { rest(); watch.clear(); news.length = 0; landing += 1; round += 1; },
  };
  return self;
}

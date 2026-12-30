// The window follows the talk. Words that went to a session open it; when it answers, its answer is shown: the session is
// opened, its feed stands where the answer begins. Nothing is taken from under the person's hands: while they type or
// speak, while something of theirs is still being done, or when they have gone elsewhere themselves since, the window
// stays, and the plate says the answer's first line instead; the name on it opens the session.
// The window moves between the person's phrases, never inside one: what they say is done on the screen they said it at.
// An answer is the result of the turn that began on the person's words, by the core's own facts: the message is delivered
// and read (the snapshot's record of it), and the session's result for the owner (owner_reply, its first line in
// reply_head) came after that. The result of a turn that was going on when the words came is none, however long the pause
// before the next turn; what a session says on its way is none either. A question card it puts meanwhile is shown as the card.
// Nothing of the page is touched here: what is looked at and what is done comes from outside (follow.js); a test gives its own.
const GONE = ["closed", "failed", "removed"];
const HEAD = 160;   // characters of a question on the plate

const first = (text) => { const line = String(text || "").trim().split("\n")[0].trim(); return line.length > HEAD ? `${line.slice(0, HEAD).replace(/\s+\S*$/, "")}\u2026` : line; };
const asked = (s) => (s.pending || []).filter((p) => p.tool === "AskUserQuestion");
// what the answer says first: its own first line, the gist the core keeps of a result (the sessions begin a result with it);
// a gist of something else since - the beginning of the answer as the core cut it
const gist = (s) => (s.gist?.text && (s.gist.ts || 0) >= (s.reply_ts || 0) ? s.gist.text : s.reply_head);

// sessions() - the snapshot's; messages() - its records of the messages, by their numbers; shown() - the session on the
// screen; open(name, card) and land(name, where) move the window; typing(), engaged() - the person types; they speak, or
// something of theirs is still being done; tell({ name, text, card, moved }) - the plate's word
export function createWatch({ sessions, messages = () => ({}), shown, open, land, typing, engaged, tell, now = () => Date.now() }) {
  // the words that went and are not answered yet: { name, key - the page's own number of the message, msg - the core's,
  // reply - the session's owner_reply when they went, read - the turn on them has begun, from - its owner_reply then }
  let waits = [];
  const cards = new Map();   // session → the cards it had when words went to it, and those told of since
  let want = null;           // { name, at }: the session the words went to last is still to be opened
  let placed = 0;            // when the voice last put the window somewhere
  let hand = 0;              // when the person last moved on the page themselves
  const of = (name) => sessions().find((s) => s.name === name && !GONE.includes(s.state));
  const busy = () => typing() || engaged();

  function put(name, card, where) {
    if (card || shown() !== name) open(name, card);
    if (where) land(name, where);
    placed = now(); want = null;
  }
  // request - the card's own number: the plate's word of it lasts while it is open; messages - those the answer is to
  function show(name, text, card = "", request = "", messages = []) {
    const moved = !busy() && hand <= placed;
    if (moved) put(name, card, card ? "" : "answer");
    else if (want?.name === name) want = null;   // the plate tells of it, and its name opens it
    tell({ name, text, card: !!card, moved, ...(request ? { request } : {}), ...(messages.length ? { messages } : {}) });
  }
  // the session the words went to comes onto the screen once all of the phrase is done and the person is silent: opened
  // under a phrase, the window took its "send", its "scroll up", its press to another screen
  function settle() {
    if (!want || engaged()) return;
    const { name, at } = want;
    want = null;
    if (typing() || hand > at || !of(name)) return;   // they are busy, or have gone somewhere themselves since
    put(name, "", "end");
  }
  // true - it has answered these words: the turn on them had begun, and a result for the owner came after that
  function answered(s, w) {
    const m = w.msg ? messages()[w.msg] : null, reply = s.owner_reply || 0;
    if (!w.read) {
      if (!m) return false;
      w.unread ||= !!m.inserted_unread;   // put into a turn that goes on, and not read by it yet
      if (m.state !== "delivered" || m.inserted_unread) return false;
      w.read = true;
      // the result that stands there when the turn is first seen begun is an earlier turn's - unless it is dated after
      // this one began (a turn shorter than the time between two looks)
      w.from = reply > w.reply && !w.unread && (s.reply_ts || 0) >= (m.delivered_at ?? Infinity) ? w.reply : reply;
    }
    return reply > w.from;
  }
  function look() {
    for (const name of new Set(waits.map((w) => w.name))) {
      const s = of(name), known = cards.get(name);
      if (!s) { waits = waits.filter((w) => w.name !== name); cards.delete(name); continue; }
      const card = asked(s).find((p) => !known.has(p.request_id));
      const done = waits.filter((w) => w.name === name && answered(s, w));
      if (card) {   // it waits for the person now; its answer comes after theirs
        known.add(card.request_id);
        show(name, first(card.input?.questions?.[0]?.question), card.qid || card.id || name, card.request_id);
      } else if (done.length) {
        waits = waits.filter((w) => !done.includes(w));
        show(name, first(gist(s)), "", "", done.map((w) => w.msg));
      }
    }
    settle();
  }
  return {
    // the words have gone to this session, under the page's number `key`: it is to come onto the screen, its feed at their message.
    // stay - the person has asked for another place since: it does not, and the plate tells of the answer
    passed(name, key = "", stay = false) {
      const s = of(name);
      if (!s) return;
      waits.push({ name, key, msg: "", reply: s.owner_reply || 0, read: false, from: 0, unread: false });
      cards.set(name, new Set([...(cards.get(name) || []), ...asked(s).map((p) => p.request_id)]));
      if (stay) { want = null; hand = now(); return; }
      want = { name, at: now() };
      settle();
    },
    // the core's number of that message: its record in the snapshot says when the turn on it begins
    sent(key, msg) { for (const w of waits) if (w.key === key && !w.msg) w.msg = msg; },
    touched() { hand = now(); },
    // the snapshot as it is now: who has answered, who asks; and the window goes where it is owed, once it may
    look,
    waiting: () => [...new Set(waits.map((w) => w.name))],
    owes: () => waits.filter((w) => !w.msg).map((w) => [w.name, w.key]),   // messages whose number is still to be asked for
    idle: () => !waits.length && !want,
    clear() { waits = []; cards.clear(); want = null; placed = hand = 0; },
  };
}

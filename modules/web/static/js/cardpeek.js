// A press on a card's number in the text (markdown.js:linkCards) shows what the card is: its title, its state (open,
// the answer, withdrawn with the reason) · the session · how long ago, the question, the options with the chosen one
// marked, the comment; "Open the thread" leads to the card's session. The card comes from the hub by its number —
// GET /api/space/question?id=qN (feature space.references.cards). Without the feature only an open card is a link and
// the press leads straight to its session, as before.
import { el, icon, ago } from "./dom.js";
import { md, cardsByNumber, noteHead, onWantHead, openCards } from "./markdown.js";
import { goCard } from "./dialogs.js";
import { t } from "./i18n.js";

// a list from the card's JSON: only its objects, anything else is no list
const items = (x) => (Array.isArray(x) ? x.filter((o) => o && typeof o === "object") : []);

// the card's header (the first question's), "" without one
export const cardHeader = (c) => String((items(c.questions)[0] || {}).header || "").trim();

// the title: the header, else the first line of its first question
export function cardTitle(c) {
  const q = items(c.questions)[0] || {};
  return cardHeader(c) || String(q.question || "").split("\n")[0].trim();
}

// a reason in the core's words without the message and card numbers it names
const plainWhy = (why) => String(why || "").replace(/\s*\((?:[mqd]\d+(?:,\s*)?)+\)/g, "").replace(/\s+/g, " ").trim().replace(/[.;:,]+$/, "");

// the line under the title, one line, the empty parts left out
export function cardState(c) {
  let head;
  if (c.state === "answered") {
    const picks = items(c.answer).flatMap((a) => (a.choice && a.choice.length ? [].concat(a.choice) : a.text ? [a.text] : []));
    head = picks.length ? t("web.cardpeek.answered_as", { answer: picks.join(", ") }) : t("web.cardpeek.answered");
  } else if (c.state === "closed") {
    const why = plainWhy(c.why);
    head = why ? t("web.cardpeek.closed_why", { why }) : t("web.cardpeek.closed");
  } else head = t("web.cardpeek.open");
  const when = c.closed_ts || c.ts;
  return [head, c.session, when ? ago(when) : ""].filter(Boolean).join(" · ");
}

// the options of a question chosen in the answer (an answer without a question is the card's only one)
const chosen = (c, q) => new Set(items(c.answer).filter((a) => !a.question || a.question === q.question)
  .flatMap((a) => [].concat(a.choice || [])).filter(Boolean));

let dlg = null, asked = 0;
const phone = matchMedia("(max-width: 760px)");
function dialog() {
  if (dlg) return dlg;
  dlg = el("dialog", "card-peek");
  dlg.id = "card-peek";
  dlg.setAttribute("aria-labelledby", "card-peek-title");
  dlg.addEventListener("click", (e) => {   // a press on the backdrop closes it, not one on the dialog's own padding
    if (e.target !== dlg) return;
    const r = dlg.getBoundingClientRect();
    if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) dlg.close();
  });
  // on a phone it is a sheet from the bottom (dock.css): a swipe down from its top closes it
  let y0 = null;
  const dy = (e) => e.changedTouches[0].clientY - y0;
  dlg.addEventListener("touchstart", (e) => { y0 = phone.matches && dlg.scrollTop <= 0 ? e.touches[0].clientY : null; }, { passive: true });
  dlg.addEventListener("touchmove", (e) => { if (y0 !== null) dlg.style.transform = `translateY(${Math.max(0, dy(e))}px)`; }, { passive: true });
  dlg.addEventListener("touchend", (e) => {
    if (y0 === null) return;
    const far = dy(e) > 80;
    y0 = null;
    dlg.style.transform = "";
    if (far) dlg.close();
  });
  document.body.append(dlg);
  return dlg;
}

function fill(id, got) {
  const d = dialog(), c = got.card;
  const title = el("h2", null, c ? cardTitle(c) || id : id);
  title.id = "card-peek-title";
  const body = el("div", "cp-body");
  if (c) {
    body.append(el("p", "cp-state", cardState(c)));
    items(c.questions).forEach((q, i) => {
      const box = el("div", "cp-q");
      const text = String(q.question || "").trim();
      if (text && !(i === 0 && !text.includes("\n") && text === cardTitle(c))) box.append(md(text));
      const marked = chosen(c, q), ul = el("ul", "cp-opts");
      for (const o of items(q.options)) {
        const li = el("li", marked.has(o.label) ? "cp-opt chosen" : "cp-opt");
        li.append(icon("allow"));
        const words = el("div", "cp-words");
        words.append(el("div", "cp-label", o.label));
        if (o.description) words.append(el("div", "cp-desc", o.description));
        li.append(words);
        ul.append(li);
      }
      if (ul.children.length) box.append(ul);
      body.append(box);
    });
    for (const a of items(c.answer)) if (a.comment) body.append(el("p", "cp-comment", t("web.cardpeek.comment", { text: a.comment })));
  } else if (got.load) body.append(el("p", "cp-none", t(got.load === "none" ? "web.cardpeek.none" : "web.cardpeek.failed")));
  else d.setAttribute("aria-busy", "true");
  if (c || got.load) d.removeAttribute("aria-busy");
  const btns = el("div", "btns");
  const session = c?.session || openCards().get(id);
  if (session) {
    const thread = el("button", "btn", t("web.cardpeek.thread"));
    thread.type = "button";
    thread.addEventListener("click", () => { d.close(); goCard(session, id); });
    btns.append(thread);
  }
  const close = el("button", "btn quiet", t("web.cardpeek.close"));
  close.type = "button";
  close.addEventListener("click", () => d.close());
  btns.append(close);
  d.replaceChildren(title, body, btns);
}

// the card by its number: {card} | {load: "none"} (the hub has no such card, 404) | {load: "failed"} (any other failure)
export async function loadCard(id) {
  try {
    const r = await fetch("/api/space/question?" + new URLSearchParams({ id }), { headers: { "X-Hub": "1" } });
    if (r.status === 404) return { load: "none" };
    if (!r.ok) return { load: "failed" };
    const card = await r.json();
    if (!card || typeof card !== "object" || Array.isArray(card)) return { load: "failed" };
    noteHead(id, cardHeader(card));   // the links to this number now say what the card is
    return { card };
  } catch {
    return { load: "failed" };
  }
}

// the text of a link to a card the snapshot does not hold is its header: loaded once, a few at a time (every number in a
// long feed asks); a card that does not load leaves its number
const queue = [], wanted = new Set();
let running = 0;
function pump() {
  while (running < 4 && queue.length) {
    const id = queue.shift();
    running++;
    loadCard(id).then((got) => { if (!got.card) noteHead(id, ""); }).finally(() => { running--; pump(); });
  }
}
onWantHead((id) => { if (!wanted.has(id)) { wanted.add(id); queue.push(id); pump(); } });

export async function peekCard(id) {
  const n = ++asked;
  fill(id, {});
  const d = dialog();
  if (!d.open) d.showModal();
  const got = await loadCard(id);
  if (n !== asked || !d.open) return;   // a later press or a closed dialog: this answer is not shown
  try {
    fill(id, got);
  } catch {
    fill(id, { load: "failed" });
  }
}

// the page goes elsewhere (back, a link in the question): the card does not stay over it
addEventListener("hashchange", () => dlg?.open && dlg.close());

document.addEventListener("click", (e) => {
  const a = e.target.closest?.("a.card-ref[data-card]");
  if (!a || e.defaultPrevented) return;
  e.preventDefault();   // the link's "#" leads nowhere, with a modifier key too
  const id = a.dataset.card;
  if (cardsByNumber()) { peekCard(id); return; }
  const session = openCards().get(id);
  if (session) goCard(session, id);
});

// A message too long for the chat: folded to its first lines with "more", and with a second "Reply" under it. Both are decided once the page
// has measured it (foldTall).
import { cutAt } from "./cutat.js";
import { el, OWN } from "./dom.js";
import { replyBtn } from "./feed.js";
import { t } from "./i18n.js";
import { carried, carry, on, swap, wrote } from "./parts.js";
import { S, renderPane } from "./state.js";

// a long message from another participant: whole while it fits two thirds of the feed's height, taller — cut to half that
// bar with "more". Decided once, on the page at first show (foldTall): a message shown whole stays whole when new ones
// come or the window gets smaller, an opened one stays open. An answered one (fold, the "Fold the answered" checkbox) is
// gray, two lines: so there is no guessing whether the owner has replied to it
const FOLD = 140;
const cuts = new Map();   // message key → the height it is cut to, px; 0 — shown whole
// a second "Reply" under a message taller than the feed's visible area: there is no wish to scroll back up having read it to
// the end. It is not drawn until the page has measured the message (foldTall, together with the fold): the text node is marked
// data-tall and carries what the button needs. Once the message was taller it keeps the button; one that was not is measured
// again at the next render
const talls = new Set();   // keys of the messages that were taller than the feed
export function replyBottom(it, body, label, target, after) {
  const id = it.id ?? it.seq, key = "t" + it.kind + id;
  if (id == null) return null;
  if (talls.has(key)) return replyBtn(label, target, "reply-btn-bottom");
  body.dataset.tall = key;
  carry(body, { low: { label, target } });
  carry(after, { above: key });   // the one after which it comes
  return null;
}
export function clamped(it, body, fold = false) {
  const text = String(it.text || ""), lines = text.split("\n").length;
  // short — below the bar on any screen, not measured
  if (fold ? !(text.length > FOLD || lines > 2) : text.length < 500 && lines < 10) return body;
  const key = "m" + (it.id ?? it.seq), open = S.openSteps.has(key), cut = fold ? null : cuts.get(key);
  if (cut === 0) return body;
  const box = el("div", open ? "" : fold ? "clamp-2" : "clamp");
  box.append(body);
  const more = el("button", "linkbtn clamp-more", open ? t("web.feed.show_less") : t("web.feed.show_all"));
  more.type = "button";
  more.setAttribute("aria-expanded", String(open));
  on(more, "click", "more", () => { open ? S.openSteps.delete(key) : S.openSteps.add(key); renderPane(); });
  const wrap = el("div");
  if (!fold && cut == null) { wrap.dataset.cut = key; more.hidden = true; }   // not decided yet: whole, foldTall measures it
  else if (!fold && !open) box.style.maxHeight = cut + "px";
  wrap.append(box, more);
  return wrap;
}

// the feed is on the page: messages not decided yet are measured against two thirds of its height (not less than half the
// window, so an open keyboard does not cut everything short) — "more" only for very long messages, as in the app; the cut
// ends on a whole line. All measured first, then all written: one layout, not one per message
export function foldTall(feed) {
  if (!feed?.clientHeight) return;
  const bar = Math.max(feed.clientHeight, window.innerHeight / 2) * 2 / 3;
  const todo = [], tall = [];
  for (const body of feed.querySelectorAll(`[data-tall]${OWN}`)) {
    if (body.getClientRects().length) tall.push([body, body.getBoundingClientRect().height > feed.clientHeight]);
  }
  for (const wrap of feed.querySelectorAll(`[data-cut]${OWN}`)) {
    const box = wrap.firstElementChild;
    if (!box.getClientRects().length) continue;   // in a closed step: measured when shown
    todo.push([wrap, box, box.scrollHeight > bar ? cutAt(box, bar / 2) : 0]);
  }
  for (const [wrap, box, cut] of todo) {
    const key = wrap.dataset.cut;
    cuts.set(key, cut);
    delete wrap.dataset.cut;
    if (!cut) { swap(wrap, [...box.childNodes]); continue; }   // whole: as the next build makes it (clamped)
    if (!S.openSteps.has(key)) box.style.maxHeight = cut + "px";
    wrap.lastElementChild.hidden = false;
    for (const n of [wrap, box, wrap.lastElementChild]) wrote(n);
  }
  for (const [body, high] of tall) {
    if (!high) continue;   // not tall now: stays marked and is measured again at the next render (the feed may have changed its size)
    const { label, target } = carried(body).low, key = body.dataset.tall;
    const after = [...body.parentElement.children].find((n) => carried(n).above === key);
    talls.add(key);
    delete body.dataset.tall;
    if (after) swap(after, [after, replyBtn(label, target, "reply-btn-bottom")]);
  }
}

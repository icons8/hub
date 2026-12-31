// "How to work with Hub" (#/how): five thoughts on one made-up shop, each with a button that does it - the way to the words
// "direction" and "specialist" for whoever asks what they are. It opens only by itself being asked for: the last line of ☰ and a
// quiet link on the first screen. The pictures are pieces of the hub in its own styles with its characters (js/firstface.js);
// they are hidden from a screen reader whole, the heading and the text say it all.
import { el, icon, kit } from "./dom.js";
import { S, render } from "./state.js";
import { t } from "./i18n.js";
import { banner } from "./api.js";
import { boxes } from "./boxes.js";
import { askCard } from "./cards.js";
import { goCard, toList } from "./dialogs.js";
import { face } from "./firstface.js";
import { FACES, DIR } from "../clean/faces.js";
import { waitingItems } from "./notify.js";
import { drawParts, live, on, part } from "./parts.js";
import { blocked } from "./recorder.js";
import { frame } from "./screen.js";

const SAY = {
  title: t("web.how.title"), task_head: t("web.how.task_head"), task_text: t("web.how.task_text"),
  task_go: t("web.how.task_go"), ask_head: t("web.how.ask_head"), ask_text: t("web.how.ask_text"),
  ask_go: t("web.how.ask_go"), ask_none: t("web.how.ask_none"), direction_head: t("web.how.direction_head"),
  direction_text: t("web.how.direction_text"), direction_go: t("web.how.direction_go"), direction_say: t("web.how.direction_say"),
  specialist_head: t("web.how.specialist_head"), specialist_text: t("web.how.specialist_text"), specialist_go: t("web.how.specialist_go"),
  specialist_say: t("web.how.specialist_say"), voice_head: t("web.how.voice_head"), voice_text: t("web.how.voice_text"),
  voice_phone: t("web.how.voice_phone"), voice_go: t("web.how.voice_go"), pic_task_me: t("web.how.pic_task_me"),
  pic_task_reply: t("web.how.pic_task_reply"), pic_task_left: t("web.how.pic_task_left"), pic_ask_q: t("web.how.pic_ask_q"),
  pic_ask_yes: t("web.how.pic_ask_yes"), pic_ask_no: t("web.how.pic_ask_no"), pic_dir_a: t("web.how.pic_dir_a"),
  pic_dir_b: t("web.how.pic_dir_b"), pic_dir_day1: t("web.how.pic_dir_day1"), pic_dir_me1: t("web.how.pic_dir_me1"),
  pic_dir_day2: t("web.how.pic_dir_day2"), pic_dir_me2: t("web.how.pic_dir_me2"), pic_dir_reply: t("web.how.pic_dir_reply"),
  pic_spec_me1: t("web.how.pic_spec_me1"), pic_spec_day1: t("web.how.pic_spec_day1"), pic_spec_reply1: t("web.how.pic_spec_reply1"),
  pic_spec_me2: t("web.how.pic_spec_me2"), pic_spec_day2: t("web.how.pic_spec_day2"), pic_spec_reply2: t("web.how.pic_spec_reply2"),
  pic_voice_day1: t("web.how.pic_voice_day1"), pic_voice_me: t("web.how.pic_voice_me"), pic_voice_day2: t("web.how.pic_voice_day2"),
  pic_voice_reply: t("web.how.pic_voice_reply"),
};
const T = (k) => SAY[k];
const button = (label, cls, key, act) => { const b = el("button", cls, label); b.type = "button"; return on(b, "click", key, act); };

// ---- where the buttons lead
const hubOf = () => (S.snap?.sessions || []).find((s) => s.kind === "hub")?.name;
// the hub's chat, and its field: drawn within the press itself, for a phone gives the microphone only to a press (recorder.js);
// the address follows, and finds the page there already. Not there at once (the feed waits for its first snapshot) - as it comes
function chat(then, add = "") {
  const name = hubOf();
  if (!name) return;
  const now = (S.drafts[name] || "").trimEnd();
  if (add && !now.includes(add.trim())) S.drafts[name] = now ? `${now}\n${add}` : add;   // what is typed stays, ours goes under it
  S.selected = name;
  location.hash = `#/s/${encodeURIComponent(name)}`;
  render();
  const end = Date.now() + 5000;
  (function look() {
    const box = boxes.get(name), ta = box?.ta;
    if (S.cur?.name !== name || !ta?.isConnected) { if (Date.now() < end) requestAnimationFrame(look); return; }
    if (add && ta.value !== S.drafts[name]) { ta.value = S.drafts[name]; box.refresh?.(); }
    then(ta);
  })();
}
const type = (ta) => { ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length); };
// into an empty field - a voice message, as its own microphone; into typed words - dictation beside them
function speak(ta) {
  const why = blocked();   // no https, no recorder: said, as its own button does
  if (why) return banner(t(why));
  const form = ta.closest("form"), rec = [...form.querySelectorAll("button")].find((b) => b.hubRecord);
  if (ta.value.trim() || !rec) form.querySelector(".dictate")?.click(); else rec.hubRecord();
}
function firstQuestion() {
  const [q] = waitingItems();
  if (q?.card) goCard(q.name, q.card); else if (q) location.hash = `#/s/${encodeURIComponent(q.name)}`;
}

// the Hub app on a phone: only where the hub has the section that pairs it (js/phone.js: the same answer, the same rule)
let phone = null;
function asksPhone() {
  if (phone !== null) return;
  phone = false;
  fetch("/api/connect", { headers: { "X-Hub": "1" } }).then((r) => (r.ok ? r.json() : null))
    .then((got) => { phone = !!got?.available; if (phone) render(); }).catch(() => { phone = null; });
}

// ---- the pictures
const CREW = { photos: "🖌", site: "🔬", reviews: "🧭", asks: "🧪", stock: "📊" };
const head = (who, cls) => face(CREW[who], `teach-head ${cls}`);
const line = (cls, text) => el("div", cls, text);
const when = (k) => line("when", T(k));
const mine = (k, sign) => { const n = line("me-line", T(k)); if (sign) n.prepend(icon(sign)); return n; };
function from(name, k, day) {
  const n = el("div", "once"), top = el("div");
  top.append(el("b", null, name), ...(day ? [el("time", null, T(day))] : []));
  n.append(top, line(null, T(k)));
  return n;
}
const bit = (...x) => { const n = el("div", "bit"); n.append(...x); return n; };
function pic(cls, who, ...x) {
  const n = el("div", `pic ${cls}`);
  n.style.setProperty("--teach-face", `url("${DIR}${FACES[CREW[who]]}")`);   // the plate is the colour of the character (clean.css: by the file's name)
  n.setAttribute("aria-hidden", "true");
  n.append(...x);
  return n;
}
const top = (...x) => { const n = el("div", "top-row"); n.append(...x); return n; };
function direction() {
  const r = el("div", "reply"), w = el("div");
  w.append(el("b", null, "shop-site"), el("p", null, T("pic_dir_reply")));
  r.append(el("span", "tile"), w);
  return r;
}
// the very card of a question, a copy with nothing alive in it
function card() {
  const f = askCard({ name: "shop-site", state: "dialog" }, { request_id: "how", tool: "AskUserQuestion", input: { questions: [
    { question: T("pic_ask_q"), options: [{ label: T("pic_ask_yes") }, { label: T("pic_ask_no") }] }] } }).cloneNode(true);
  for (const n of f.querySelectorAll(".card-aim, .card-x, .other-row, .ask-chips, .btns, p[role=alert], .dictate-note")) n.remove();
  for (const n of [f, ...f.querySelectorAll("*")]) for (const a of ["data-ask", "data-asker", "data-session", "data-key", "id", "name"]) n.removeAttribute(a);
  f.classList.add("how-card");
  f.inert = true;
  return f;
}

function thought(id, act, picture, more) {
  const s = el("section"), say = el("div", "say"), w = el("div");
  s.id = `how-${id}`;
  w.append(el("h2", null, T(`${id}_head`)), el("p", null, T(`${id}_text`)), ...(more ? [el("p", null, more)] : []));
  say.append(w, act);
  s.append(say, picture);
  return s;
}
const go = (id, act) => button(T(`${id}_go`), "btn", id, act);
function thoughts() {
  const asks = waitingItems().length > 0;
  return [
    thought("task", go("task", () => chat(type)), pic("beside", "photos", bit(mine("pic_task_me"), from("photos", "pic_task_reply"), when("pic_task_left")), head("photos", "big"))),
    thought("ask", asks ? go("ask", firstQuestion) : el("p", "calm", T("ask_none")), pic("over right", "asks", top(head("asks", "mid")), card())),
    thought("direction", go("direction", () => chat(type, T("direction_say"))), pic("over", "site",
      top(head("site", "small"), el("span", "did", T("pic_dir_a")), head("photos", "small"), el("span", "did", T("pic_dir_b"))),
      bit(when("pic_dir_day1"), mine("pic_dir_me1"), when("pic_dir_day2"), mine("pic_dir_me2"), direction()))),
    thought("specialist", go("specialist", () => chat(type, T("specialist_say"))), pic("beside left", "reviews", head("reviews", "big"),
      bit(mine("pic_spec_me1"), from("reviews", "pic_spec_reply1", "pic_spec_day1"), mine("pic_spec_me2"), from("reviews", "pic_spec_reply2", "pic_spec_day2")))),
    ...(S.snap?.voice ? [thought("voice", go("voice", () => chat(speak)), pic("beside", "stock",
      bit(when("pic_voice_day1"), mine("pic_voice_me", "mic"), when("pic_voice_day2"), from("stock", "pic_voice_reply")), head("stock", "big")), phone ? T("voice_phone") : "")] : []),
  ];
}

let entered = false;
export function howView() {
  const { head: top, feed, page } = frame("how", { page: "feed-inner how-page" });
  asksPhone();
  drawParts(top, [
    part("back", null, () => button(t("web.nav.all_sessions"), "btn quiet back", "back", toList)),
    part("title", null, () => { const h = el("h2", "page-title", T("title")); h.tabIndex = -1; return h; }),
  ]);
  drawParts(page, [live("how", () => { const n = el("div", "how"); n.append(...thoughts()); return n; }, [phone])]);
  if (!entered) {   // the heading takes the focus: the keyboard goes on from here
    entered = true;
    requestAnimationFrame(() => { if (top.isConnected && (document.activeElement === document.body || !document.activeElement)) top.querySelector("h2")?.focus({ preventScroll: true }); });
  }
  return [top, feed];
}
addEventListener("hashchange", () => { if (location.hash !== "#/how") entered = false; });

// ---- the ways in
const open = () => { location.hash = "#/how"; };
export const howLink = () => { const b = el("button", "linkbtn how-link", T("title")); b.type = "button"; b.addEventListener("click", open); return b; };
let nav = null;   // the same node between snapshots, as the other sections of ☰ (schedule.js)
export function howNav() {
  const sign = kit.icons.info || "";
  if (!nav) {
    const b = el("button", "srow nav"), g = el("span", "glyph"), txt = el("span", "txt"), nm = el("span", "nm", T("title"));
    b.type = "button";
    b.dataset.view = "how";
    txt.append(nm, el("span", "lb"));   // as every line of ☰ has one; nothing to say in it
    b.append(g, txt);
    b.addEventListener("click", open);
    nav = { b, g, sign: null };
  }
  if (nav.sign !== sign) { nav.sign = sign; nav.g.replaceChildren(icon("info")); }
  const cur = String(S.selected === ":how");
  if (nav.b.getAttribute("aria-current") !== cur) nav.b.setAttribute("aria-current", cur);
  return nav.b;
}

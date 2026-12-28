// From a request to the steps of the page: a plain one read by the page itself (quick.js), or what the deciding model names
// (decide.js). Whether it is here and what stays a press of the person is decided here.
import { acts } from "/static/js/pageacts.js";
import { S, sessionName } from "/static/js/state.js";
import { t } from "/static/js/i18n.js";
import { sectionNames } from "/static/js/settings.js";
import { alone, controls, press, theirs } from "./controls.js";
import { ending, plain, without } from "./phrases.js";

export const live = () => (S.snap?.sessions || []).filter((s) => !["closed", "failed", "removed"].includes(s.state));
export const has = (name) => live().some((s) => s.name === name);
export const ofWaiting = (s) => s.status === "waiting";
export const waiting = () => live().filter(ofWaiting).map((s) => s.name);
export const cards = () => live().flatMap((s) => (s.pending || []).filter((r) => r.tool === "AskUserQuestion").map((r) => ({ id: r.qid || r.id, name: s.name }))).filter((c) => /^q\d+$/.test(c.id || ""));
const PAGES = { "to-settings": "#/settings", "to-schedule": "#/schedule", "to-sessions": "#/sessions" };
const pageOf = (id) => PAGES[id] || (id.startsWith("set-") && sectionNames().some((x) => `set-${x.id}` === id) ? `#/settings/${id.slice(4)}` : "");
// what can be pressed on the page now
export const pressable = () => controls();
export { theirs };
const byId = (id) => controls().find((x) => x.id === id);
const pressing = (id, want) => { const c = byId(id); return c ? { steps: [press(c, want, t("web.dive.press_only"), () => alone(id))] } : say("clarify"); };
// what is on the screen: a section by its id, else the session
export function here() {
  const section = /^#\/settings\/([\w-]+)/.exec(location.hash)?.[1];
  return section ? `set-${section}` : Object.keys(PAGES).find((id) => location.hash === PAGES[id]) || S.cur?.name || "";
}
// the names for the model that decides, given once when the microphone is turned on: the sessions, the hub and the agents first,
// the rest from the newest, then the pages
export function known_() {
  const rank = (s) => (s.kind === "hub" || s.system ? 2 : s.role === "agent" ? 1 : 0);
  const rows = live().sort((a, b) => rank(b) - rank(a) || (b.last_out || 0) - (a.last_out || 0)).slice(0, MOST), of = (list) => Object.fromEntries(list.map(([id, title]) => [id, title.slice(0, 80)]));
  return { sessions: of(rows.map((x) => [x.name, sessionName(x.name)])), places: of(places().filter((x) => !x.session).map((x) => [x.id, x.title])) };
}

// the views the ☰ menu leads to (Files, Flow, a plugin's own), open or closed; what else is there is not a place
const MOST = 160;   // each name costs the model time
const views = () => [...document.querySelectorAll("#nav-extra .srow.nav[data-view]")].map((node) => ({ id: `view-${node.dataset.view}`, title: node.querySelector(".nm")?.textContent.trim() || "", node })).filter((v) => v.title);
const viewStep = (v) => acts.view(`#/x/${v.node.dataset.view}`, v.title, () => v.node.click());

// every place that can be asked for by its name: { id, names, title }; two of one name — the first
export function places() {
  const known = new Set(), out = [];
  const put = (id, title, ...names) => { const p = plain(title); if (p && !known.has(p)) { known.add(p); out.push({ id, title, names: [title, ...names] }); } };
  for (const s of live()) put(s.name, sessionName(s.name), ...(sessionName(s.name) === s.name ? [] : [s.name]));
  // three days in one state: a session asleep, not one the person works with now. One that waits for them or works is not asleep
  const old = Date.now() / 1000 - 3 * 86_400, awake = (s) => s.role === "agent" || s.name === S.cur?.name || ["waiting", "working"].includes(s.status);
  const asleep = new Set(live().filter((s) => !awake(s) && s.since && s.since < old).map((s) => s.name));
  for (const p of out) { p.idle = asleep.has(p.id); p.session = true; }
  for (const id of Object.keys(PAGES)) put(id, t(`web.dive.${id.replace("-", "_")}`));
  for (const x of sectionNames()) put(`set-${x.id}`, x.title, `${t("web.dive.to_settings")} ${x.title}`);
  for (const v of views()) put(v.id, v.title);
  return out;
}
// what the recognizer is told to expect: the places, then the sessions from the newest. Names only
export function spoken(most = 80) {
  const rows = live().sort((a, b) => (b.name === S.cur?.name) - (a.name === S.cur?.name) || (b.role === "agent") - (a.role === "agent") || (b.last_out || 0) - (a.last_out || 0));
  return [...new Set([...Object.keys(PAGES).map((id) => t(`web.dive.${id.replace("-", "_")}`)), ...sectionNames().map((x) => x.title), ...views().map((v) => v.title), ...rows.map((s) => s.name)])].slice(0, most);
}

const title = (id) => sectionNames().find((x) => `set-${x.id}` === id)?.title || t(`web.dive.${id.replace("-", "_")}`);
const say = (key, args) => ({ say: key, args });
const oneOf = {
  open(id) {
    if (has(id)) return { steps: [acts.open(id)], about: id };
    const card = cards().find((c) => c.id === id);
    if (card) return { steps: [acts.card(card.name, card.id)], about: card.name };
    if (pageOf(id)) return { steps: [acts.view(pageOf(id), title(id))] };
    if (/^c\d+$/.test(id)) return pressing(id, null);
    const view = views().find((v) => v.id === id);
    if (view) return { steps: [viewStep(view)] };
    return say("clarify");
  },
  back() { const step = acts.close() || acts.back(); return step ? { steps: [step] } : say("nothing"); },
};

// a plain request (quick.js) → the steps; the words of a search are the end of the text itself
// a phone hides the whole list while a session is open: its order still holds
const beside = (n) => { const shown = !!document.getElementById("list")?.getClientRects().length, rows = [...document.querySelectorAll("#list li[data-s]")].filter((r) => !shown || r.getClientRects().length).map((r) => r.dataset.s), at = rows.indexOf(S.cur?.name); return at < 0 ? "" : rows[at + n] || ""; };
const plainOne = {
  open: (got, text, state) => oneOf.open(got.id),
  home() { const hub = live().find((s) => s.kind === "hub" || s.system && s.name === "hub"); return hub ? { steps: [acts.open(hub.name)], about: hub.name } : plainOne.list(); },
  list: () => ({ steps: [acts.view("#/sessions", t("web.dive.to_sessions"))] }),
  close() { const step = acts.close() || (/^#\/s\/|^(#\/?)?$/.test(location.hash) ? null : acts.back()); return step ? { steps: [step] } : say("nothing"); },
  back: () => oneOf.back(),
  press: (got) => pressing(got.id, got.want),
  theirs: (got) => ({ ...say("press_only"), aim: theirs().find((c) => c.id === got.id)?.node }),
  next: () => { const name = beside(1); return name ? { steps: [acts.open(name)], about: name } : say("nothing"); },
  prev: () => { const name = beside(-1); return name ? { steps: [acts.open(name)], about: name } : say("nothing"); },
  find: (got, text) => ({ steps: [acts.find(ending(got.after ? without(text, got.after) : text, got.words))] }),
};
export const obey = (got, text, state) => (["down", "up", "end", "top"].includes(got.do) ? { steps: [acts.scroll(got.do)] } : plainOne[got.do](got, text, state));

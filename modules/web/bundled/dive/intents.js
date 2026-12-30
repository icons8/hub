// From what the model names (decide.js) to the steps of the page: a session, a card or a place to open, a button to press.
// What is named must be here: the model is never taken at its word about a name.
import { acts } from "/static/js/pageacts.js";
import { S, sessionName } from "/static/js/state.js";
import { t } from "/static/js/i18n.js";
import { sectionNames } from "/static/js/settings.js";
import { choices, closed, controls, fields, aside, folds, inView, stateOf, theirs } from "./controls.js";
import { choose, enter, menuOf, point, press, shut, type } from "./deeds.js";
import { plain } from "./phrases.js";
import { travel } from "./travel.js";

export const live = () => (S.snap?.sessions || []).filter((s) => !["closed", "failed", "removed"].includes(s.state));
export const has = (name) => live().some((s) => s.name === name);
export const hubName = () => live().find((s) => s.kind === "hub" || (s.system && s.name === "hub"))?.name || "";
// who reads what is said to a session: an executor's lead, whoever raised one that has handed in its work, else itself
export function reader(name) {
  const s = (S.snap?.sessions || []).find((x) => x.name === name);
  return s?.relay || (s?.retired && s.raised_by) || name;
}
export const cards = () => live().flatMap((s) => (s.pending || []).filter((r) => r.tool === "AskUserQuestion").map((r) => ({ id: r.qid || r.id, name: s.name }))).filter((c) => /^q\d+$/.test(c.id || ""));
const PAGES = { "to-settings": "#/settings", "to-schedule": "#/schedule", "to-sessions": "#/sessions" };
const pageOf = (id) => PAGES[id] || (id.startsWith("set-") && sectionNames().some((x) => `set-${x.id}` === id) ? `#/settings/${id.slice(4)}` : "");
const title = (id) => sectionNames().find((x) => `set-${x.id}` === id)?.title || t(`web.dive.${id.replace("-", "_")}`);

// the views the ☰ menu leads to (Files, Flow, a plugin's own), open or closed
const views = () => [...document.querySelectorAll("#nav-extra .srow.nav[data-view]")].map((node) => ({ id: `view-${node.dataset.view}`, title: node.querySelector(".nm")?.textContent.trim() || "", node })).filter((v) => v.title);

// the places of the page that are no sessions, for the model: [id, title]
export const places = () => [...Object.keys(PAGES).map((id) => [id, title(id)]), ...sectionNames().map((x) => [`set-${x.id}`, `${t("web.dive.to_settings")}: ${x.title}`]), ...views().map((v) => [v.id, v.title])];
// a session by the id the model wrote: as it is, in other capitals, or by its title
export function session(id) {
  const want = plain(id), all = live();
  return (all.find((s) => s.name === id) || all.find((s) => plain(s.name) === want) || all.find((s) => plain(sessionName(s.name)) === want))?.name || (id === "hub" ? hubName() : "");
}
// { steps, about? } — what opens it; null — there is no such thing here
export function opening(id) {
  const card = cards().find((c) => c.id === id);
  if (card) return { steps: [acts.card(card.name, card.id)], about: card.name };
  if (pageOf(id)) return { steps: [acts.view(pageOf(id), title(id))] };
  const view = views().find((v) => v.id === id) || views().find((v) => plain(v.title) === plain(id));
  if (view) return { steps: [acts.view(`#/x/${view.node.dataset.view}`, view.title, () => view.node.click())] };
  const name = session(id);
  return name ? { steps: [acts.open(name)], about: name } : null;
}
export function back() { const step = shut(false) || acts.close() || acts.back(); return step ? { steps: [step] } : null; }
const closing = () => { const step = shut() || acts.close(); return step ? { steps: [step] } : null; };

// the one of these a caption names: whole, by another of its names, by its beginning, by a part of it. Several fit alike -
// the one in sight where nothing tells them apart; those of different rows ("Choose" of each model) are never guessed at: { many }
const WHOLE = [(said) => (c) => plain(c.title) === said, (said) => (c) => (c.names || []).some((n) => plain(n) === said)];
const PART = [(said) => (c) => plain(c.title).startsWith(said), (said) => (c) => plain(c.title).includes(said)];
function named(all, words, ways = [...WHOLE, ...PART]) {
  const said = plain(words);
  if (!said) return null;
  for (const fits of ways.map((way) => way(said))) {
    const got = all.filter(fits), apart = new Set(got.map((c) => c.of || "")).size > 1, near = got.length > 1 && !apart ? got.filter((c) => inView(c.node)) : got;
    if (got.length) return near.length === 1 ? { c: near[0] } : { many: got.map((c) => c.title) };
  }
  return null;
}
const steps = (got, make) => (got?.c ? { steps: [make(got.c)] } : got);
const say = () => t("web.dive.stopped");   // what the page is told of a write that was kept back
// a button by its words, as the screen in words gave them; want - the state a switch is wanted in
export function pressing(words, want = null) {
  const all = controls().filter((c) => want === null || stateOf(c) !== null), own = theirs();
  // what is seen before the items of the closed menus, those before the sections of the \u2630 menu; what folds is pressed when nothing
  // else is so called. The words whole, wherever they stand, before a part of them
  const tiers = [(c) => !c.item && !folds(c) && !aside(c), (c) => c.item, aside, () => true].map((fits) => all.filter(fits));
  for (const ways of [WHOLE, PART]) {
    for (const some of tiers) { const got = named(some, words, ways); if (got) return steps(got, (c) => press(c, want, say())); }
    const got = named(own, words, ways);
    if (got) return steps(got, point);
  }
  return null;
}
const folding = (words, open) => steps(named(controls().filter(folds), words), (c) => press(c, open, say()));
const SOLID = /[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]/;
// the block the control stands in is headed by a word of these
function under(node, words) {
  // (a script with no spaces between the words has them in two characters)
  const whole = plain(words), said = whole.split(" ").filter((w) => w.length > 2 || SOLID.test(w));
  for (let up = node.parentElement; up && !up.matches("main, body, dialog"); up = up.parentElement) {
    const head = up.matches("details") ? up.querySelector("summary .sp-lb") || up.querySelector("summary") : up.querySelector(":scope > h2, :scope > h3, :scope > h4, :scope > .sp-gh");
    if (head) { const text = ` ${plain(head.textContent)} `; if (text.trim() === whole || said.some((w) => text.includes(SOLID.test(w) ? w : ` ${w} `))) return true; }
  }
  return false;
}
function choosing(list, option) {
  const got = named(choices(), list);
  if (!got) {   // a menu is a list to choose from too, and so are the rows under one heading with a button in each ("Select")
    const menu = named(closed(), list), all = controls(), said = plain(option);
    if (menu?.c) return steps(named(all.filter((c) => c.item && c.node === menu.c.node), option), (c) => press(c, null, say()));
    return steps(named(all.filter((c) => plain(c.of || "") === said && under(c.node, list) && !c.node.matches(".danger")), option), (c) => press(c, null, say()));
  }
  if (!got.c) return got;
  const said = plain(option), at = [(o) => o === said, (o) => o.startsWith(said), (o) => o.includes(said)].map((fits) => got.c.options.findIndex((o) => fits(plain(o)))).find((i) => i >= 0);
  return at === undefined || !said ? null : { steps: [choose(got.c, at, say())] };
}
const typing = (field, text) => steps(named(fields(), field), (c) => type(c, text, say()));
// the menu of a session's row, or of a group's head, by the list
const seen = (n) => n && n.getClientRects().length > 0;
function menu(id) {
  const group = /^group\s+(.+)$/i.exec(id)?.[1], name = group ? "" : session(id), row = name && [...document.querySelectorAll("#list li > .srow")].find((n) => [n.parentElement.dataset.s, n.parentElement.dataset.m].includes(name));
  const head = row || [...document.querySelectorAll("#list .sgroup-hw")].find((n) => plain(n.querySelector(".gt")?.textContent || "") === plain(group || id));
  return seen(head) ? { steps: [menuOf(head, name || group || id, !row)] } : null;
}
// what a line of the model (decide.js) comes to: { steps }, { many: [captions] } - several fit it, null - there is no such thing here
const DO = {
  open: (x) => opening(x.id), enter: () => { const s = enter(say()); return s && { steps: [s] }; }, back, close: closing, press: (x) => pressing(x.title, x.want), fold: (x) => folding(x.title, x.open), choose: (x) => choosing(x.list, x.option),
  type: (x) => typing(x.field, x.text), menu: (x) => menu(x.id), find: (x) => ({ steps: [acts.find(x.words)] }), scroll: (x) => { const s = travel(x); return s && { steps: [s] }; },
};
export const doing = (x) => (DO[x.do] ? DO[x.do](x) : null);

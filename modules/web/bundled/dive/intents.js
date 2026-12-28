// From what the model names (decide.js) to the steps of the page: a session, a card or a place to open, a button to press.
// What is named must be here: the model is never taken at its word about a name.
import { acts } from "/static/js/pageacts.js";
import { S, sessionName } from "/static/js/state.js";
import { t } from "/static/js/i18n.js";
import { sectionNames } from "/static/js/settings.js";
import { alone, controls, press } from "./controls.js";
import { plain } from "./phrases.js";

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
// what the recognizer is told to expect: the places, then the sessions from the newest. Names only
export function spoken(most = 80) {
  const rows = live().sort((a, b) => (b.name === S.cur?.name) - (a.name === S.cur?.name) || (b.role === "agent") - (a.role === "agent") || (b.last_out || 0) - (a.last_out || 0));
  return [...new Set([...Object.keys(PAGES).map(title), ...sectionNames().map((x) => x.title), ...views().map((v) => v.title), ...rows.map((s) => s.name)])].slice(0, most);
}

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
export function back() { const step = acts.close() || acts.back(); return step ? { steps: [step] } : null; }
// a button by its words, as the screen in words gave them; want — the state a switch is wanted in
export function pressing(words, want = null) {
  const said = plain(words), all = said ? controls() : [], c = all.find((x) => plain(x.title) === said) || all.find((x) => plain(x.title).startsWith(said));
  return c ? { steps: [press(c, want, t("web.dive.press_only"), () => alone(c.id))] } : null;
}

// Components: a catalog of the page's controls as they are today (stories.js) and of the components a plugin takes from hub.ui
// (their stories lie beside them, static/ui). A view of the ☰ menu: a tree "Group / Component"
// on the left, and for the chosen component one example for every value of every prop, each in a light and a dark frame side by
// side. It changes nothing on the page and sends nothing anywhere. It is built for Clean, the look new components are drawn in.
import { components } from "./stories.js";
import { tokens } from "./tokens.js";
import { stories } from "/static/ui/stories.js";

let hub = null, list = [], chosen = "", root = null, drawn = "";
const GROUPS = () => ({ common: hub.t("web.components.group_common"), "data-entry": hub.t("web.components.group_data_entry"),
  "data-display": hub.t("web.components.group_data_display"), feedback: hub.t("web.components.group_feedback") });
const clean = () => document.documentElement.classList.contains("th-clean");

// the tokens of both schemes, read once per drawing: a theme or a scheme that changed gets a fresh reading, not a remembered one
let schemes = { light: [], dark: [] };
const seen = () => `${document.documentElement.className}|${matchMedia("(prefers-color-scheme: dark)").matches}|${document.styleSheets.length}`;

function frame(dark, node) {
  const f = hub.el("div", "cat-frame");
  if (clean()) {
    for (const [k, v] of dark ? schemes.dark : schemes.light) f.style.setProperty(k, v);
    f.style.colorScheme = dark ? "dark" : "light";
    f.dataset.scheme = dark ? "dark" : "light";
  }
  f.append(node);
  return f;
}

// `code` between backticks in a story's description
function prose(text) {
  const p = hub.el("p", "cat-about");
  text.split("`").forEach((part, i) => p.append(i % 2 ? hub.el("code", null, part) : document.createTextNode(part)));
  return p;
}

function story(c, prop, v) {
  const card = hub.el("figure", "cat-story");
  card.dataset.story = `${c.group}/${c.name}/${prop.prop}=${v.value}`;
  const cap = hub.el("figcaption", "cat-cap");
  cap.append(hub.el("b", null, String(v.value)));
  card.append(cap);
  const both = hub.el("div", "cat-pair");
  both.append(...(clean() ? [false, true] : [false]).map((dark) => frame(dark, v.make())));
  card.append(both);
  return card;
}

function page(c) {
  const box = hub.el("section", "cat-page");
  box.append(hub.el("h2", "cat-title", `${GROUPS()[c.group]} / ${c.name}`), prose(c.about));
  if (!clean()) box.append(hub.el("p", "cat-note", hub.t("web.components.note_classic")));
  for (const prop of c.props) {
    const h = hub.el("h3", "cat-prop", prop.prop);
    if (prop.note) h.append(hub.el("span", null, ` (${prop.note})`));
    const grid = hub.el("div", `cat-grid${c.wide ? " wide" : ""}`);
    grid.append(...prop.values.map((v) => story(c, prop, v)));
    box.append(h, grid);
  }
  return box;
}

function tree() {
  const nav = hub.el("nav", "cat-tree");
  nav.setAttribute("aria-label", hub.t("web.components.title"));
  const names = GROUPS();
  for (const g of Object.keys(names)) {
    const mine = list.filter((c) => c.group === g);
    if (!mine.length) continue;
    const grp = hub.el("div", "cat-group");
    grp.append(hub.el("div", "cat-gname", names[g]));
    for (const c of mine) {
      const b = hub.el("button", "cat-item", c.name);
      b.type = "button";
      b.dataset.id = `${c.group}/${c.name}`;
      if (b.dataset.id === chosen) b.setAttribute("aria-current", "true");
      b.addEventListener("click", () => { chosen = b.dataset.id; paint(); });
      grp.append(b);
    }
    nav.append(grp);
  }
  return nav;
}

function paint() {
  schemes = { light: tokens(false), dark: tokens(true) };
  drawn = seen();
  const c = list.find((x) => `${x.group}/${x.name}` === chosen) || list[0];
  chosen = `${c.group}/${c.name}`;
  const main = hub.el("div", "cat-main");
  main.append(page(c));
  root.replaceChildren(tree(), main);
}

export default function register(h) {
  hub = h;
  list = [...components(hub), ...stories.map((make) => make(hub))];
  hub.addView({
    id: "components", title: hub.t("web.components.title"), subtitle: hub.t("web.components.hint"), icon: "icon.svg",
    // the core calls render with the same root when the theme changes: draw again then, not only for a new root
    render(el) { if (root !== el || drawn !== seen()) { root = el; el.classList.add("cat"); paint(); } },
  });
}

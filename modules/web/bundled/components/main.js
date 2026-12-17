// Components: a catalog of the page's controls as they are today (stories.js). A view of the ☰ menu: a tree "Group / Component"
// on the left, and for the chosen component one example for every value of every prop, each in a light and a dark frame side by
// side. It changes nothing on the page and sends nothing anywhere. It is built for Clean, the look new components are drawn in.
import { components } from "./stories.js";

let hub = null, list = [], chosen = "", root = null;
const GROUPS = { common: "Common", "data-entry": "Data entry", "data-display": "Data display", feedback: "Feedback", navigation: "Navigation" };
const clean = () => document.documentElement.classList.contains("th-clean");

// the custom properties of the page's own theme for one scheme, read from the stylesheets: every rule that sets variables on the
// root counts, in document order, and a rule of the dark variant only for the dark frame. A frame that carries them is a small
// page of its own, so the derived colours (a mix of the background and the text) are worked out inside it, not inherited
const tokenCache = new Map();
function tokens(dark) {
  const key = `${document.documentElement.className}|${dark}`;
  if (tokenCache.has(key)) return tokenCache.get(key);
  const out = [], rootEl = document.documentElement;
  const wanted = (sel) => { const plain = sel.trim().replace(/\.th-clean-dark/g, ""); return (dark || plain === sel.trim()) && rootEl.matches(plain); };
  const walk = (rules) => {
    for (const r of rules) {
      if (r.media && !matchMedia(r.media.mediaText).matches) continue;
      if (r.selectorText) {
        if (!r.selectorText.split(",").some(wanted)) continue;
        for (const name of r.style) if (name.startsWith("--")) out.push([name, r.style.getPropertyValue(name)]);
      } else if (r.cssRules) walk(r.cssRules);
    }
  };
  for (const sheet of document.styleSheets) { try { walk(sheet.cssRules); } catch { /* a sheet from another address */ } }
  tokenCache.set(key, out);
  return out;
}

function frame(dark, node) {
  const f = hub.el("div", "cat-frame");
  if (clean()) {
    for (const [k, v] of tokens(dark)) f.style.setProperty(k, v);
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
  box.append(hub.el("h2", "cat-title", `${GROUPS[c.group]} / ${c.name}`), prose(c.about));
  if (!clean()) box.append(hub.el("p", "cat-note", "The catalog is drawn in the Clean look: choose it in Settings → Appearance to see both schemes."));
  for (const prop of c.props) {
    const h = hub.el("h3", "cat-prop", prop.prop);
    if (prop.note) h.append(hub.el("span", null, ` · ${prop.note}`));
    const grid = hub.el("div", `cat-grid${c.wide ? " wide" : ""}`);
    grid.append(...prop.values.map((v) => story(c, prop, v)));
    box.append(h, grid);
  }
  return box;
}

function tree() {
  const nav = hub.el("nav", "cat-tree");
  nav.setAttribute("aria-label", "Components");
  for (const g of Object.keys(GROUPS)) {
    const mine = list.filter((c) => c.group === g);
    if (!mine.length) continue;
    const grp = hub.el("div", "cat-group");
    grp.append(hub.el("div", "cat-gname", GROUPS[g]));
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
  const c = list.find((x) => `${x.group}/${x.name}` === chosen) || list[0];
  chosen = `${c.group}/${c.name}`;
  const main = hub.el("div", "cat-main");
  main.append(page(c));
  root.replaceChildren(tree(), main);
}

export default function register(h) {
  hub = h;
  list = components(hub);
  hub.addView({
    id: "components", title: "Components", subtitle: "the page's controls as they are", icon: "icon.svg",
    render(el) { if (root !== el) { root = el; el.classList.add("cat"); paint(); } },
  });
}

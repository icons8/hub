// The parts of a Settings section (redesign 20A): groups with a heading and thin lines; a row is "name and line on the
// left, value and action on the right"; reference lines are rows with a chevron that open in place or lead elsewhere; a
// band on top says what the section asks of the person. Classes .sp-* (css/settings.css, Clean in clean.css)
import { el, icon } from "./dom.js";
import { keepOpen } from "./keepopen.js";
import { named, on } from "./parts.js";

// a group: a heading (optional, with a count beside it) and its rows
// (and an action on the right of the heading, a small button)
export function group(title, rows, { count = null, cls = "", action = null } = {}) {
  const sec = el("section", `sp-group${cls ? " " + cls : ""}`);
  if (title) {
    const h = el("div", "sp-gh");
    const name = el("h3", null, title);
    if (count !== null) name.append(el("span", "sp-cnt", String(count)));
    h.append(name, ...(action ? [action] : []));
    sec.append(h);
  }
  sec.append(...rows.filter(Boolean));
  return named(sec, title || cls);
}

// a row: label and hint on the left, a value and the actions on the right (any of them may be absent)
export function row({ label, hint = "", value = "", actions = [], cls = "" }) {
  const r = el("div", `sp-row${cls ? " " + cls : ""}`);
  r.append(left(label, hint));
  const acts = actions.filter(Boolean);
  if (value !== "" && value !== null || acts.length) {
    const right = el("div", "sp-r");
    if (value !== "" && value !== null) right.append(typeof value === "string" ? el("span", "sp-v", value) : value);
    right.append(...acts);
    r.append(right);
  }
  return named(r, typeof label === "string" ? label : cls);
}
function left(label, hint) {
  const l = el("div", "sp-l");
  l.append(typeof label === "string" ? el("span", "sp-lb", label) : label);
  if (hint) l.append(typeof hint === "string" ? el("span", "sp-h", hint) : hint);
  return l;
}

const chevron = () => { const c = el("span", "sp-chev"); c.append(icon("chevron")); return c; };

// a reference line that leads elsewhere (an address)
export function linkRow(label, href, value = "") {
  const a = el("a", "sp-row sp-link");
  a.href = href;
  a.append(el("span", "sp-lb", label));
  const right = el("span", "sp-r");
  if (value) right.append(el("span", "sp-v", value));
  right.append(chevron());
  a.append(right);
  return a;
}

// a reference line that opens in place: its body is under the row; the open state survives the section's redraw
export function foldRow(label, body, key, value = "") {
  const d = el("details", "sp-fold");
  const s = el("summary", "sp-row sp-link");
  s.append(el("span", "sp-lb", label));
  const right = el("span", "sp-r");
  if (value) right.append(el("span", "sp-v", value));
  right.append(chevron());
  s.append(right);
  const inner = el("div", "sp-fold-body");
  inner.append(...[body].flat().filter(Boolean));
  d.append(s, inner);
  keepOpen(d, key);
  return d;
}

// what the section asks of the person, on top of it: a title, a line, the action
export function band(title, text, actions = [], { tone = "warn" } = {}) {
  const b = el("div", `sp-alert ${tone}`);
  b.setAttribute("role", "status");
  const ic = el("span", "sp-aic");
  ic.append(icon("warn"));
  const body = el("div", "sp-at");
  body.append(el("p", "sp-atl", title));
  if (text) body.append(typeof text === "string" ? el("p", "sp-h", text) : text);
  b.append(ic, body, ...actions.filter(Boolean));
  return b;
}

// a small button of a row (24 high); what it does is known by its words (parts.js on)
export function rowButton(label, onClick, cls = "") {
  const b = el("button", `btn small${cls ? " " + cls : ""}`, label);
  b.type = "button";
  return on(b, "click", label, (n, e) => onClick(e));
}

// a "…" button of a row with a short menu under it: items are {label, onClick | href, danger, blank, cls}; a press elsewhere, Esc or a
// chosen item closes it
export function menuButton(label, items) {
  const d = el("details", "sp-menu");
  const sum = el("summary", "btn small quiet sp-menu-btn");
  sum.setAttribute("aria-label", label);
  sum.title = label;
  sum.append(icon("more"));
  const list = el("div", "sp-menu-list");
  list.setAttribute("role", "menu");
  for (const it of items.filter(Boolean)) {
    const x = el(it.href ? "a" : "button", `sp-menu-item${it.danger ? " danger" : ""}${it.cls ? " " + it.cls : ""}`, it.label);
    x.setAttribute("role", "menuitem");
    if (it.href) { x.href = it.href; if (it.blank) { x.target = "_blank"; x.rel = "noopener"; } }
    else x.type = "button";
    list.append(on(x, "click", it.label, (n) => { n.closest("details").open = false; it.onClick?.(); }));
  }
  d.append(sum, list);
  // the press elsewhere is listened to only while the menu is open: a tab that redraws its rows keeps no listener of a dead one
  const away = (n) => { const press = (e) => { if (n.isConnected && n.open && n.contains(e.target)) return; n.open = false; removeEventListener("pointerdown", press, true); }; addEventListener("pointerdown", press, true); };
  on(d, "toggle", "menu:" + label, (n) => { if (n.open) away(n); });
  return on(d, "keydown", "menu:" + label, (n, e) => { if (e.key === "Escape" && n.open) { e.stopPropagation(); n.open = false; n.firstChild.focus(); } });
}

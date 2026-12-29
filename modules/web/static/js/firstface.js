// The characters of a new hub's first run (js/first.js): a head that stands by itself, with no plate, beside a task, in the
// feed while its session waits or works, on a card. The icon says which one; in Clean the theme's head of that icon
// (clean/faces.js), in any other theme the icon itself. The size is --first-face of whoever holds it (css/first.css).
import { el, elapsed, SPIN } from "./dom.js";
import { characterOf, headOf, hubCharacter } from "../clean/faces.js";
import { S, sessionOf } from "./state.js";

// The heads are drawn with different margins and hats: every body stands at one width and on one line, a hat is as tall as
// it is. {file: [width, middle, bottom] of the body}, shares of the picture's side, measured on the pictures
const BODY = {
  "aqua-hard-hat": [.59, .5, .86], "bubblegum-sunglasses": [.59, .5, .89], "cherry-sailor": [.6, .49, .88], "cocoa-trapper": [.6, .5, .86],
  "coral-beanie": [.59, .49, .89], "forest-sweatband": [.59, .5, .82], "indigo-beret": [.59, .5, .84], "ivory-captain": [.59, .5, .86],
  "lemon-party-hat": [.59, .5, .92], "lilac-daisies": [.62, .49, .82], "lime-propeller": [.6, .49, .88], "magenta-cat-ears": [.62, .5, .83],
  "mint-souwester": [.58, .5, .86], "mustard-headset": [.56, .49, .84], "peach-bandana": [.59, .5, .81], "plum-crown": [.63, .5, .86],
  "powder-headlamp": [.61, .5, .82], "sage-goggles": [.63, .5, .81], "sand-straw-hat": [.6, .5, .86], "sky-cap": [.61, .5, .85],
  "slate-bow": [.64, .5, .86], "teal-earmuffs": [.57, .49, .83], "tomato-glasses": [.62, .5, .8], "violet-scarf": [.66, .5, .89],
};
const WIDE = .76, LINE = .9;   // the body's width and its bottom line in the place of the face

const clean = () => document.documentElement.classList.contains("th-clean");

function picture(url, icon, cls, id) {
  const n = url ? el("img", "first-face") : el("span", "first-face first-emoji", icon || "");
  if (url) {
    n.src = url;
    n.alt = "";
    n.draggable = false;
    const b = BODY[/clay-([\w-]+)\.png/.exec(url)?.[1]];
    if (b) {
      const z = WIDE / b[0], x = .5 - b[1] * z, y = LINE - b[2] * z, em = (v) => `calc(var(--first-face) * ${v.toFixed(3)})`;
      n.style.cssText = `width:${em(z)};height:${em(z)};margin-block:${em(y)} ${em(1 - z - y)};margin-inline:${em(x)} ${em(1 - z - x)}`;
    } else n.classList.add("first-hub");
  }
  if (cls) n.classList.add(...cls.split(" "));
  n.setAttribute("aria-hidden", "true");
  n.dataset.face = id;
  return n;
}
// the face of an icon: a task that has no session yet, an option of a card
export const face = (icon, cls = "") => picture(clean() ? headOf(icon) : "", icon, cls, icon || "");
// the face of a session, the one its row in the list has
export function faceOf(name, cls = "") {
  const s = sessionOf(name);
  if (!s) return face("", cls);
  const by = { get: sessionOf };
  const url = clean() ? (s.kind === "hub" ? hubCharacter(s) : characterOf(s, by)) : "";
  return picture(url, s.icon || (s.kind === "hub" ? "🧠" : ""), cls, s.in_feed ? s.icon || name : name);
}

// "who": the head, the name and what is under it — words, the sign-in, or the line of work with its clock. One node per key
// for as long as it is in the feed: a node made anew would start its breathing and lose the focus of a button inside
//   {key, faces: [nodes], name, state: "wait" | "queue" | "read" | "work", line, since, note, body: a node}
export function whoRow(o) {
  const r = el("div", "first-who"), b = el("div", "first-body");
  r.dataset.key = o.key;
  r.append(el("span", "first-faces"), b);
  updateWho(r, o);
  return r;
}
export function updateWho(r, o) {
  const b = r.lastChild, faces = r.firstChild, look = (o.faces || []).map((n) => n.src || n.textContent).join(" ");
  if (faces.__look !== look) { faces.replaceChildren(...(o.faces || [])); faces.__look = look; }
  r.dataset.st = o.state;
  const parts = [];
  if (o.name) parts.push(part(b, "name", () => el("b"), (n) => put(n, o.name)));
  if (o.line) parts.push(part(b, "line", busy, (n) => {
    put(n.querySelector(".first-line"), o.line);
    const e = n.querySelector(".first-clock");   // .elapsed only with a time: the page's clock writes into every such node
    e.classList.toggle("elapsed", !!o.since);
    if (o.since) { e.dataset.since = o.since; put(e, elapsed(o.since)); } else { delete e.dataset.since; put(e, ""); }
  }));
  if (o.note) parts.push(part(b, "note", () => el("p", "first-note"), (n) => put(n, o.note)));
  if (o.body) parts.push(o.body);
  for (const n of [...b.childNodes]) if (!parts.includes(n)) n.remove();
  parts.forEach((n, i) => { if (b.childNodes[i] !== n) b.insertBefore(n, b.childNodes[i] || null); });
  return r;
}
const put = (n, text) => { if (n.textContent !== text) n.textContent = text; };
function part(b, id, make, fill) {
  let n = [...b.children].find((x) => x.dataset.part === id);
  if (!n) { n = make(); n.dataset.part = id; }
  fill(n);
  return n;
}
function busy() {
  const w = el("div", "row working"), g = el("span", "g spin", SPIN[0]), b = el("span", "b");
  g.setAttribute("aria-hidden", "true");
  b.append(el("span", "first-line"), el("span", "muted first-clock"));
  w.append(g, b);
  return w;
}
export const inFirst = () => S.snap?.first_run || null;

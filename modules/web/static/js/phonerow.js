// Rows of Settings on a phone (css/phone-settings.css). A phone has no tooltip: what a wide screen says in one, or cuts to a
// line, opens under the row by a press on it. A wide screen and a mouse get none of it.
import { el, icon } from "./dom.js";
import { t } from "./i18n.js";
import { keepOpen } from "./keepopen.js";
import { on } from "./parts.js";

export const phone = matchMedia("(max-width: 760px) and (pointer: coarse)");

const opened = new Set();   // the rows opened now
const OWN = "button, a, input, select, label, summary, details, .plugin-review";   // a press on these is theirs, not the row's

// a press that only closes an open "…" menu is not a press on the row under it. The menu closes on the same pointerdown
// (setrows.js), from a listener of the window added later than this one
let closing = false;
addEventListener("pointerdown", () => { closing = phone.matches && !!document.querySelector(".plugins .sp-menu[open]"); }, true);

// a plugin's row opens in place: its description whole, and `lines` under it; the chevron stands at the row's end
export function pluginOpens(r, key, name, main, bar, lines) {
  const more = el("div", "plugin-whole");
  more.append(...lines.filter(Boolean).map((x) => el("p", "plugin-meta", x)));
  const b = el("button", "plugin-open");
  b.type = "button";
  b.setAttribute("aria-label", name);
  b.append(icon("chevron"));
  const show = (n) => { n.toggleAttribute("data-open", opened.has(key)); n.querySelector(".plugin-open").setAttribute("aria-expanded", String(opened.has(key))); };
  const flip = (n) => { if (!opened.delete(key)) opened.add(key); show(n); };
  on(b, "click", "open", (n) => flip(n.closest(".plugin-row")));
  on(r, "click", "row", (n, e) => {
    const own = e.target.closest(OWN);   // the row itself may stand in the fold of the rest: that <details> is not a control of the row
    if (phone.matches && !closing && !(own && n.contains(own))) flip(n);
  });
  main.append(more);
  bar.append(b);
  r.append(bar);
  show(r);
}

// the sessions a browser is given to: dozens of names filled the phone's screen, so there they are a number that opens
export function usersFold(name, users, links) {
  if (!phone.matches || users.length < 4) return null;
  const d = el("details", "brow-users"), all = el("div", "meta");
  d.append(el("summary", null, t("web.browsers.connected") + t("web.engines.sessions", { count: users.length })), all);
  all.append(...links);
  keepOpen(d, "browser:" + name);
  return d;
}

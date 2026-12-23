// The header of a linked hub's page (hubs.js). Wide: the name, the chips and the actions as buttons in a row. On a phone: one
// row with the hub's avatar, the name over the chips, and «More» alone — the same actions as items of a sheet. The parts of
// both are always in the header: css/hubs.css shows one set or the other by the width.
import { el, icon, kit } from "./dom.js";
import { menuAt, closePop, popOpen } from "./groups.js";
import { t } from "./i18n.js";
import { paint, whoOf } from "./who.js";

// two letters of whose hub it is (without a person — of the hub's name), in the hue its threads have
const initials = (s) => s.split(/\s+/).map((w) => w.match(/[\p{L}\p{N}]/u)?.[0]).filter(Boolean).slice(0, 2).join("").toUpperCase();
export function headAvatar(name) {
  const av = paint(el("span", "bus-hav"), whoOf(name));
  av.setAttribute("aria-hidden", "true");
  return { node: av, of: (c) => { av.textContent = initials(c?.person || c?.label || name); } };
}

// the name in the header; the arrow stands before it on a wide screen only: a phone has the avatar there
export const headName = (text) => [el("span", "bus-arrow", "↔ "), text];

// what the hub calls itself, when its name here is another one
const stated = (c) => (c.alias && c.stated ? t("web.bus.stated", { label: c.stated }) : "");

// the status chip has a check for a phone, where its plate has no colour
export function headChips(c, status, chip) {
  if (c.verified) status.prepend(icon("allow"));
  return stated(c) ? [status, chip(stated(c), "mute bus-stated")] : [status];
}

// the pictures a theme gives the header's icons: icon() picks one when it is built, so another theme means a new header
export const headIcons = () => [kit.icons.more, kit.icons.allow];

// the chips' row: on a phone it is one line, and its end fades (.over) only while the chips do not fit. Their sizes change
// after they are put in too (the font arrives, "Text size", a turn of the screen), so each chip is watched, not only the row
export function chipRow() {
  const node = el("span", "bus-hchips");
  const seen = new ResizeObserver(() => node.classList.toggle("over", node.scrollWidth > node.clientWidth));
  return { node, set: (...chips) => {
    seen.disconnect();
    node.replaceChildren(...chips);
    for (const n of [node, ...chips]) seen.observe(n);
  } };
}

export function headTools(c, button, fullName, { rename, person, unlink }) {
  const acts = [{ label: t("web.bus.rename"), icon: "edit", run: rename },
    { label: t(c.person ? "web.bus.person_change" : "web.bus.person_link"), icon: "person", run: person },
    { label: t("web.bus.unlink"), icon: "broken-link", run: unlink, danger: true }];
  const more = button("", "quiet bus-more", () => {
    if (popOpen()) return closePop();   // the second tap
    const list = acts.map(({ run, ...it }) => ({ ...it, onClick: () => { closePop(); run(); } }));
    list.splice(2, 0, { sep: true });
    menuAt(more, fullName, [{ sep: true }, ...list], { sub: stated(c) });
  });
  more.append(icon("more"));
  more.title = t("web.menu.more");
  more.setAttribute("aria-label", more.title);
  more.setAttribute("aria-haspopup", "menu");
  return [...acts.map(({ label, danger, run }) => button(label, danger ? "quiet danger" : "quiet", run)), more];
}

// Settings → External hubs, the heading «Linked hubs»: «Invite a hub» and «Accept an invitation», a button for each of
// the two blocks under it. One block is open at a time; a hub with no link starts with both. A block opens by itself
// when something arrives in it. The blocks are folded, not removed: their fields keep their text.
import { el } from "./dom.js";
import { t } from "./i18n.js";

let open = "";   // "" | "link" | "paste" | "both"
let seen = null;   // {link: Set, paste: Set}: what the blocks held in the last drawing; null before the first one

const shown = (part) => open === part || open === "both";
// opens a block and folds the other one; a block already open stays as it is
export function showInvite(part) { if (!shown(part)) open = part; }

// the owner is in the middle of something in this block: a pasted text he has not accepted yet, a field of the invitation
const busy = (part, now) => part === "paste" ? now.paste.has("paste") : !!document.activeElement?.matches(".bus-invite :is(input, select)");

// what each block holds now: a thing that was not there opens its block, one that went away opens nothing. The block the
// owner is busy in is not folded for it: the other one opens beside it
function notice(held, linked) {
  const now = { link: new Set(held.link.filter(Boolean)), paste: new Set(held.paste.filter(Boolean)) };
  for (const [part, other] of [["link", "paste"], ["paste", "link"]]) {
    if (shown(part) || ![...now[part]].some((x) => !seen?.[part].has(x))) continue;
    open = shown(other) && busy(other, now) ? "both" : part;
  }
  if (!seen && !linked) open = "both";   // the first drawing of a hub with no links: connecting is the thing to do
  seen = now;
}

// panels: {link, paste}, the two blocks; held(): {link: [...], paste: [...]}, what each holds now ("" and false — nothing)
export function inviteArea({ panels, held, linked, redraw }) {
  notice(held(), linked);
  const action = el("div", "bus-invite-acts");
  for (const [part, label] of [["link", t("web.bus.invite_card")], ["paste", t("web.bus.paste_title")]]) {
    const b = el("button", "btn small", label);
    b.type = "button";
    b.dataset.focusKey = "invite:" + part;
    b.setAttribute("aria-expanded", String(shown(part)));
    b.addEventListener("click", () => {
      const was = open;   // what was open when the owner pressed
      notice(held(), linked);   // what has come since the drawing (a typed text) does not take the block back afterwards
      open = was === part ? "" : part;
      redraw();
      if (part === "paste" && open === part) document.querySelector(".bus-tab .bus-paste")?.focus();
    });
    action.append(b);
  }
  const wrap = el("div", "bus-invite-wrap");
  wrap.hidden = !open;
  for (const part of ["link", "paste"]) panels[part].hidden = !shown(part);
  wrap.append(panels.link, panels.paste);
  return { action, wrap };
}

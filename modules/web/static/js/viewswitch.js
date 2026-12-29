// "Brief | Detailed": how much of the work the feed shows. A switch in the chat's header; on a phone, and on a new hub with one
// row (calmlist.js), the same choice stands in the "More" menu.
import { S, renderPane, setCompact } from "./state.js";
import { el } from "./dom.js";
import { t } from "./i18n.js";
import { calm } from "./calmlist.js";

const FOLDED = "head-fold head-fold-view";   // an item of the menu that only a phone shows (css/base.css)
const cls = () => (calm() ? "" : FOLDED);
const pick = (on) => { setCompact(on); renderPane(); };

export function viewSeg() {
  const seg = el("div", "seg fold-seg");   // fold-seg: a phone moves the switch into the "More" menu (base.css)
  seg.setAttribute("role", "group");
  seg.setAttribute("aria-label", t("web.main.view"));
  for (const [on, label, title] of [[true, t("web.main.view_brief"), t("web.main.view_brief_tip")],
    [false, t("web.main.view_full"), t("web.main.view_full_hint")]]) {
    const b = el("button", null, label);
    b.type = "button";
    b.title = title;
    b.setAttribute("aria-pressed", String(S.compact === on));
    b.addEventListener("click", () => pick(on));
    seg.append(b);
  }
  return calm() ? [] : [seg];
}

// the menu's items; more: something follows them, a line between
export const viewItems = (more) => [
  ...[[t("web.main.view_brief"), t("web.main.view_brief_tip"), true], [t("web.main.view_full"), t("web.main.view_full_hint"), false]]
    .map(([label, title, on]) => ({ label, title, checked: S.compact === on, cls: cls(), onClick: () => pick(on) })),
  ...(more ? [{ sep: true, cls: cls() }] : [])];

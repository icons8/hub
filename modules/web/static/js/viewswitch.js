// "Brief | Detailed": how much of the work the feed shows. A switch in the chat's header (chathead.js); on a phone, and on a new hub with one
// row (calmlist.js), the same choice stands in the "More" menu.
import { S, renderPane, setCompact } from "./state.js";
import { t } from "./i18n.js";
import { calm } from "./calmlist.js";

const FOLDED = "head-fold head-fold-view";   // an item of the menu that only a phone shows (css/base.css)
const cls = () => (calm() ? "" : FOLDED);
const pick = (on) => { setCompact(on); renderPane(); };

// the menu's items; more: something follows them, a line between
export const viewItems = (more) => [
  ...[[t("web.main.view_brief"), t("web.main.view_brief_tip"), true], [t("web.main.view_full"), t("web.main.view_full_hint"), false]]
    .map(([label, title, on]) => ({ label, title, checked: S.compact === on, cls: cls(), onClick: () => pick(on) })),
  ...(more ? [{ sep: true, cls: cls() }] : [])];

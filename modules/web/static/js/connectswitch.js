// "The server does not answer: use the other one meanwhile?" (modules/connect/watch.py, spec d4690251 §4). The hub's notice in
// its feed carries the two buttons while the offer is open, and Settings -> Phone shows the same offer on top. Whether it is open
// only the server knows (answered in Telegram or on another screen, the server back): the buttons come after its word.
import { el } from "./dom.js";
import { post } from "./api.js";
import { t } from "./i18n.js";
import { rowButton } from "./setrows.js";

const FRESH = 5000;
let asked = 0, last = null;
function offerNow() {
  if (!last || Date.now() - asked > FRESH) {
    asked = Date.now();
    last = fetch("/api/connect", { headers: { "X-Hub": "1" } }).then((r) => (r.ok ? r.json() : null), () => null).then((j) => j?.offer || null);
  }
  return last;
}

// the two buttons; `done(result)` — the server's answer to the press
export function switchButtons(done) {
  const press = async (yes, all) => {
    for (const b of all) b.disabled = true;
    last = null;
    done(await post("/api/connect/switch", { yes }));
    for (const b of all) b.disabled = false;
  };
  const both = [];
  both.push(rowButton(t("web.connect.down_yes"), () => press(true, both), "primary"), rowButton(t("web.connect.down_no"), () => press(false, both), "quiet"));
  return both;
}

// under the hub's notice: nothing for any other notice
export function switchLine(it) {
  if (it.connect?.kind !== "down") return "";
  const box = el("div", "phone-link");
  offerNow().then((offer) => {
    if (!offer) return;
    box.append(...switchButtons((r) => box.replaceChildren(el("span", "sp-h", r.error || t("web.connect.answered")))));
  });
  return box;
}

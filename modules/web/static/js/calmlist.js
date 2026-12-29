// The list of a hub born with the new first run (core/calmlist.py: the snapshot's `calm_list`, a row's `tucked`). An earlier hub
// sends none of them, and every answer here is the one the list had before.
import { S, isRunner } from "./state.js";
import { parentOf } from "./parents.js";
import { t } from "./i18n.js";

const HANDED = 5;   // executors that did their work and stay in their group; earlier ones go to "Asleep or failed"
const OPENED = "hub.tucked.opened";

// one row of the owner's own at most: no buttons that arrange, filter or shorten what is not there yet
export const calm = () => !!S.snap?.calm_list;
// nobody has answered the person yet: the line under the field (model, folder, tokens) has nothing to tell
export const unanswered = () => !!S.snap?.first_run?.on;

// Hub Developer and Agent Developer before their first work: opened by a link or from a search, a row is there from then on
let opened = null;
function wasOpened(name) {
  if (!opened) { try { opened = new Set(JSON.parse(localStorage.getItem(OPENED)) || []); } catch { opened = new Set(); } }
  if (name === S.selected && !opened.has(name)) {
    opened.add(name);
    try { localStorage.setItem(OPENED, JSON.stringify([...opened])); } catch { /* no storage: until the page is reloaded */ }
  }
  return opened.has(name);
}
// no row in the list (a search shows it all the same). What needs the person is never hidden
// and an executor of theirs stands under them: without their row it would have none
export const tucked = (s) => !!s.tucked && !wasOpened(s.name) && !s.attention && !["waiting", "failed"].includes(s.status)
  && !S.snap.sessions.some((x) => x.raised_by === s.name);

// An executor that handed its work in falls asleep, and the list took it to "Asleep or failed", under a red "Remove all": the
// work done well looked like a failure. On such a hub the last of them stay where they worked
let of = null, stay = new Set();
export function staysPut(s) {
  if (!S.snap.first_run) return false;
  if (of !== S.snap.sessions) {
    of = S.snap.sessions;
    stay = new Set(of.filter((x) => isRunner(x) && x.retired && !x.stopped && x.status === "asleep" && !parentOf(x))
      .reverse()   // of one moment: the later made (sort keeps their order)
      .sort((a, b) => (b.since || 0) - (a.since || 0)).slice(0, HANDED).map((x) => x.name));
  }
  return stay.has(s.name);
}

// the search field names no "session" to someone who has not met the word: the short hint Clean has for everybody
export function plainFind() {
  const f = document.getElementById("filter");
  if (f && S.snap.first_run && !f.dataset.view && !document.documentElement.classList.contains("th-clean")
      && f.placeholder !== t("web.clean.find")) f.placeholder = t("web.clean.find");
}

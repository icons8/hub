// The last rows of a chat: what the session is doing now — its turn, its commands and agents in the background, the executors that work
// for it. A row stands while it says the same (keptturns.js keptRow): its spinner and its clock tick by themselves (main.js tick).
import { el, elapsed, SPIN } from "./dom.js";
import { keptRow } from "./keptturns.js";
import { shortName } from "./sidebar.js";
import { t } from "./i18n.js";

function line(cls, fill) {
  const w = el("div", "row working" + cls), sp = el("span", "g spin", SPIN[0]), txt = el("span", "b");
  sp.setAttribute("aria-hidden", "true");
  fill(txt);
  w.append(sp, txt);
  return w;
}
function clock(since) {
  const tm = el("span", "muted elapsed", `, ${elapsed(since)}`);
  tm.dataset.since = since;
  return tm;
}

export function workRows(s, crew) {
  const out = [];
  if (["busy", "starting"].includes(s.state)) {
    // recap — what it is working on now, like the line next to the spinner in Claude Code
    const recap = s.state === "busy" && s.recap && s.recap.ts >= s.since ? s.recap.text : "";
    const says = recap || (s.state === "starting" ? t("web.main.starting") : t("web.main.working"));
    // Esc closes an open question first. Where Esc does nothing here (a touch screen, voice control on) feed.css hides the hint
    const esc = s.state !== "busy" ? "" : (s.pending || []).some((r) => r.tool === "AskUserQuestion") ? `, ${t("web.main.esc_close")}` : `, ${t("web.main.esc_stop")}`;
    out.push(keptRow("working", [], [says, s.since, esc], () => line("", (txt) => txt.append(document.createTextNode(says), clock(s.since), el("span", "muted esc-hint", esc)))));
  }
  // the session's background commands and agents, as in Claude Code (otherwise it is unclear whether it is waiting or stuck)
  for (const b of s.background || []) {
    const hint = s.state === "idle" ? t("web.main.bg_idle_hint") : "";
    out.push(keptRow("bg:" + b.id, [], [b.kind, b.title, b.since, hint], () => line(" bg", (txt) => {
      txt.append(el("span", "muted", (b.kind === "agent" ? t("web.main.bg_row_agent") : t("web.main.bg_row_command")) + " "), document.createTextNode(b.title || b.id), clock(b.since));
      txt.title = hint;
    })));
  }
  // executors work on behalf of an idle session — like "Working": shows who exactly, a click goes to them
  if (crew.length) out.push(keptRow("crew", [], [crew.join("\0")], () => line(" crew", (txt) => {
    txt.append(document.createTextNode((crew.length === 1 ? t("web.main.crew_one") : t("web.main.crew_many", { count: crew.length })) + " "));
    crew.forEach((n, i) => {
      const a = el("a", null, shortName(n, s.name));
      a.href = "#/s/" + encodeURIComponent(n);
      a.title = n;
      txt.append(...(i ? [document.createTextNode(", "), a] : [a]));
    });
  })));
  return out;
}

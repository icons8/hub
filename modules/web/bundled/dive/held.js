// What a press by voice was about to write and the same control does not take back (guard.js keeps the request): what will be
// done and to what stands on the plate in one line, with the button's own words on its press. Five seconds, and that very
// request goes, the page none the wiser; "Cancel" or "no" - the page is told that it was not sent, and puts itself back.
// Several requests of one press ("Connect all", "Remove" of many) are one line.
import { S, sessionName } from "/static/js/state.js";
import { t } from "/static/js/i18n.js";
import { allow } from "./guard.js";

const OF = { "/api/codex/logout": "Codex" };   // what a request without a word in it is of
const THINGS = ["tool", "entry", "plugin", "name", "repo", "version", "account", "device"];
const LABEL = 28;   // characters on the press of the plate: a longer caption stands in the line alone
const bare = (s) => String(s || "").toLowerCase();
const read = (body) => { try { return JSON.parse(body || "{}") || {}; } catch { return {}; } };

const hubOf = (n) => (S.snap?.bus?.contacts || []).find((c) => c.name === n)?.label || n;   // another hub by its name, not by its code
// to whom something is given: said always, whatever else the line says
const whom = (b) => [...(typeof b.contact === "string" ? [hubOf(b.contact)] : []), ...(Array.isArray(b.deputies) ? b.deputies : b.deputies ? (S.snap?.owner?.deputy_list || []).map((d) => d.name) : [])];

// about - { label, title: of the page's own window that asked, of: what the row is of, flips: what a switch is about to be } → { name: the session it is about, text, label }
export function lineOf(about, writes) {
  const all = writes.map((w) => { const b = read(w.body); return w.path === "/api/bus/act" && typeof b.name === "string" ? { ...b, name: hubOf(b.name) } : b; }), label = about?.label || "", title = about?.title || "", has = (x) => bare(title).includes(bare(x));
  const names = [...new Set(all.map((b) => b.session).filter((x) => typeof x === "string" && x))], state = typeof about?.flips === "boolean" ? t(about.flips ? "web.plugins.enable" : "web.plugins.disable") : "", short = state || (label.length <= LABEL ? label : "");
  if (writes[0].path === "/api/send") return { name: names[0] || "", text: all[0].text || label, label: short };
  const to = [...new Set(all.flatMap(whom)), state].filter(Boolean);
  const of = [OF[writes[0].path] || about?.of].filter(Boolean), things = [...new Set(all.flatMap((b) => [...THINGS.map((k) => b[k]), ...(b.items || []).map((i) => i?.tool)]).filter((x) => typeof x === "string" && x))];
  // one session: it stands before the line, a press that opens it
  if (names.length === 1 && (!title || has(names[0]) || has(sessionName(names[0])))) return { name: names[0], text: line(label, [...things, ...to]), label: short };
  // the window's title says it all as a rule; what it is about is put to it when it does not
  if (title) return { name: "", text: line(title, [...([...things, ...of].some(has) ? [] : of), ...to]), label: short };
  return { name: "", text: line(label, [...(names.length ? names.map(sessionName) : things.length ? things : of), ...to]), label: short };
}
const line = (said, what) => [said, what.filter((x) => !bare(said).includes(bare(x))).join(", ")].filter(Boolean).join(": ");
const answerOf = async (r) => { const data = await r.clone().json().catch(() => ({})); return r.ok ? { data } : { error: data?.error || String(r.status), data }; };

// a thing for the plate (hold.js "ask"); more(write) - the same press has one more; drop() - none of it goes
export function heldOf(deed, write) {
  const writes = [write], h = { deed, asked: [deed.about?.name, deed.about?.title, write.asked, write.body].join("\n"), what: `press ${deed.about?.name || deed.about?.label || write.path}`, over: () => false,
    more(w) { writes.push(w); Object.assign(h, lineOf(deed.about, writes)); },
    drop() { deed.off = true; for (const w of writes.splice(0)) w.drop(); },
    async go() {
      allow(deed);
      const all = await Promise.all(writes.map((w) => w.go().then(answerOf, () => ({ error: "no answer" }))));
      return all.find((r) => r.error) || all[0];
    } };
  return Object.assign(h, lineOf(deed.about, writes));
}

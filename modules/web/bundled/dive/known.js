// What the page knows of the sessions without asking anybody: how a session stands, what it waits for, its line for the plate,
// who works and who waits, what is left of the limits. From the snapshot alone.
import { S } from "/static/js/state.js";
import { limitEngines } from "/static/js/engines.js";
import { windowName } from "/static/js/limits.js";

const ROW = 400;   // characters
const live = () => (S.snap?.sessions || []).filter((s) => !["closed", "failed", "removed"].includes(s.state));

export const cut = (s, n) => { const one = String(s ?? "").replace(/\s+/g, " ").trim(); return one.length > n ? `${one.slice(0, n)}…` : one; };
export function ago(ts, now = Date.now() / 1000) {
  if (!ts) return "";
  const m = Math.max(0, Math.round((now - ts) / 60));
  return m < 1 ? "just now" : m < 120 ? `${m} min ago` : m < 2880 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} days ago`;
}
const asked = (p) => (p.input?.questions || []).map((q) => cut([q.question, (q.options || []).map((o) => o.label).join(" / ")].filter(Boolean).join(" — "), ROW));
// what a session waits for from the person: a question, a permission, a tool, a spec — whatever the page shows it by
export const waitsFor = (s) => (s.status !== "waiting" ? [] : [...(s.pending || []).flatMap((p) => { const q = asked(p); return q.length ? q : [cut(["permission", p.tool, p.input?.description || p.input?.command].filter(Boolean).join(": "), ROW)]; }),
  ...(s.requests || []).filter((r) => r.state === "needs-owner").map((r) => cut(`tool ${r.tool}: ${r.why || ""}`, ROW)), ...(s.label ? [cut(s.label, ROW)] : [])]);
const needed = (s) => [...(s.pending || []), ...(s.requests || []).filter((r) => r.state === "needs-owner")].map((x) => x.tool).filter(Boolean).join(", ");
// a session's line as a person reads it: without markup, code, addresses and the numbers of the inside
const TAG = /<\/?(?:feed|b|i|code|pre|a|br|p|div|span|details|summary|system|[a-z]+(?:-[a-z]+)+)(?:\s[^<>]*)?>/gi;
const NUMBER = /\b(?:[mqd]\d{4,}(?:x\d+)?|[0-9a-f]{7,40})\b/g;   // of a message, a card, a task; of a commit
export const clean = (s) => String(s ?? "").replace(TAG, " ").replace(/\{\s*"[^{}]*\}?/g, " ").replace(/`+/g, "").replace(/(?<![\w*])(\*{1,3})(?=\S)([^*]+?)(?<=\S)\1(?![\w*])/g, "$2")
  .replace(/https?:\/\/([^/\s)]+)\S*/g, "$1").replace(NUMBER, (x) => (/^\d+$/.test(x) || /^[a-f]+$/.test(x) ? x : ""))
  .replace(/\(\s*[,;]?\s*\)/g, " ").replace(/\s+([,.;:!?])/g, "$1").replace(/\s+/g, " ").trim();
const gist = (s) => clean(s.gist?.text || s.out_head || "");

// "works on it now, 4 min": the state in a word, for the screen in words (screen.js)
export const stateLine = (s) => `${{ waiting: "waits for the person", working: "works now", idle: "its turn is over", asleep: "asleep" }[s.status] || s.status || ""}, ${ago(s.since)}`;
// its line for the plate, in its own words: { kind, text, ts }; null — it has said nothing yet
export function headline(id) {
  const s = live().find((x) => x.name === id), one = (kind, text, ts) => (text ? { id, kind, text: cut(text, 220), ts } : null);
  return s && (one("waits", s.status === "waiting" && ((s.pending || []).flatMap(asked)[0] || s.label || needed(s)), s.since) || (s.status === "working" && one("works", clean(s.recap?.text), s.recap?.ts)) || one(s.status === "working" ? "works" : "rests", gist(s), s.gist?.ts || s.out_head_ts));
}
const byState = (state) => live().filter((s) => s.status === state).sort((a, b) => (b.last_out || 0) - (a.last_out || 0)).map((s) => s.name);
const heard = () => live().filter((s) => (s.gist?.ts || 0) > Date.now() / 1000 - 3600 && clean(s.gist.text).replace(/[^\p{L}]/gu, "").length > 3).sort((a, b) => (b.role === "agent") - (a.role === "agent") || b.gist.ts - a.gist.ts)
  .map((s) => ({ id: s.name, text: cut(clean(s.gist.text), 90).replace(/([^.!?\u2026])$/, "$1.") }));
export const known = { news: heard, working: () => byState("working"), waiting: () => byState("waiting"),
  limits: () => windows().map(([id, n, w]) => ({ id, window: windowName(n), left: 100 - Math.round(w.used * 100) })) };

function windows() {
  const engines = limitEngines(), all = engines.length ? engines.map((e) => [e.id, e.limits]) : [[S.snap?.limits?.engine || "claude", S.snap?.limits]];
  return all.flatMap(([id, lim]) => Object.entries(lim?.windows || {}).filter(([, w]) => typeof w.used === "number" && !(w.resets && w.resets <= Date.now() / 1000)).map(([n, w]) => [id, n, w]));   // a window that has started anew has no reading yet
}

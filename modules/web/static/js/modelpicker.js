// A session's model and reasoning level under the input field — one button, "Opus 5.5 high" (spec d3193556): a click
// opens one menu above the row, the models of each engine as the engine lists them (their names and words, the
// snapshot's commands), and beside the model under the pointer — its levels (on a phone, in the list's place). A level
// picks the model and the level at once: one /api/session/model {model, level}, one restart with the same conversation;
// the model itself — with the level the session has, fitted to what the model takes.
import { S, isRunner, renderPane } from "./state.js";
import { moreMenu } from "./menu.js";
import { banner, post } from "./api.js";
import { t } from "./i18n.js";
import { engineLabel, shortEngine, twoEngines } from "./engines.js";
import { windowInfo } from "./codexwindow.js";

const changing = new Set();   // "model|effort" + the session whose change is still waiting for the core's answer: a second choice is not sent

// id → a human-readable name: claude-opus-5-5[-YYYYMMDD] → "Opus 5.5", the old form claude-3-5-sonnet → "Sonnet 3.5",
// the [1m] suffix → "(1M)"; gpt-... → uppercase; an alias and anything else — capitalized
function parse(id) {
  const wide = /\[1m\]$/i.test(id), base = id.replace(/\[1m\]$/i, "");
  const m = /^claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?$/.exec(base);
  const old = /^claude-(\d+)(?:-(\d{1,2}))?-([a-z]+)(?:-\d{8})?$/.exec(base);
  const [fam, major, minor] = m ? m.slice(1) : old ? [old[3], old[1], old[2]] : [];
  return fam && { family: fam[0].toUpperCase() + fam.slice(1), version: major + (minor ? "." + minor : ""), wide };
}
// a hub entirely on Codex: its models are codex/<id> in the snapshot with their names (commands.titles);
// the session reports the bare id it runs on
const codexTitle = (id) => S.snap?.commands?.titles?.[id.startsWith("codex/") ? id : "codex/" + id]
  || S.snap?.commands?.titles?.[id];   // a Claude Code model by the name its list gives it
export function modelTitle(id) {
  if (id === "default") return t("web.dock.model_default");
  const cx = codexTitle(id);
  if (cx) return cx;
  if (id.startsWith("codex/")) id = id.slice(6) || id;
  const p = parse(id);
  if (p) return `${p.family} ${p.version}${p.wide ? " (1M)" : ""}`;
  if (/^[a-z]+\[1m\]$/i.test(id)) return id[0].toUpperCase() + id.slice(1, -4) + " (1M)";
  if (/^gpt-[\w.-]+$/.test(id)) return id.toUpperCase();
  return id[0].toUpperCase() + id.slice(1);
}
const shortTitle = (id) => parse(id)?.family || modelTitle(id).replace(/ \(1M\)$/, "");   // narrow — "Opus"

// what to caption the button with: the model the session is running on, while it is also the chosen one (or nothing
// is chosen); if another was chosen and the session has not restarted yet — the chosen one, otherwise the menu and the
// button disagree
function shown(s) {
  const own = s.model || "default", run = s.info?.model;
  const same = run === own || "codex/" + run === own   // a Codex session reports the bare id
    || parse(run || "")?.family.toLowerCase() === own.replace(/\[1m\]$/i, "");   // an alias matches by family
  return run && (own === "default" || same) ? run : own;
}
export const modelLabel = (s) => modelTitle(shown(s));

// the levels a model takes by its engine's list (commands.model_efforts; "default" — those of the model a default session
// runs on); a model the lists lack — every level the core knows
const levelsOf = (id) => S.snap?.commands?.model_efforts?.[id] || S.snap?.commands?.efforts || [];
const ORDER = ["none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"];   // core/modellist.ORDER
// the level a model is run with when only the model is picked: the session's own if the model takes it, else the
// strongest it takes that is not stronger, else its weakest (core/modellist.fit)
function fit(levels, level) {
  if (!level || !levels.length || levels.includes(level)) return level;
  const weaker = levels.filter((e) => ORDER.includes(e) && ORDER.indexOf(e) <= ORDER.indexOf(level));
  return weaker.length ? weaker[weaker.length - 1] : levels[0];
}

// one pick: the model and its level at once — /api/session/model {model, level}, one restart; the level alone (the same
// model) — /api/session/effort; until the core answers, the button is disabled and a second pick is not sent
async function choose(s, model, level) {
  const own = s.model || "default", mine = s.effort || "default";
  if (model === own && (level === undefined || level === mine)) return;
  if (changing.has("model" + s.name)) return;
  changing.add("model" + s.name);
  renderPane();
  const r = model === own ? await post("/api/session/effort", { session: s.name, level })
    : await post("/api/session/model", { session: s.name, model, ...(level !== undefined ? { level } : {}) });
  changing.delete("model" + s.name);
  if (r.error) banner(r.error);
  else if (r.data?.queued) banner(r.data.text);
  renderPane();
}

// a model's row for any pick of a model and its level (a session's, the critic's): its name, the engine's words on it,
// the tick on the own one; its own list — its levels with the engine's words on each, "(default)" on the model's own
// default level and, where there is one (dflt — its caption), the level from the settings. own, level — the pick now
// (level null: none of its own); pick(model, level) — level undefined: the model alone, with the level it has, fitted;
// foot — the line under the levels
export function pairItem(id, title, { own, level, pick, dflt, foot }) {
  const c = S.snap?.commands || {}, here = id === own;
  const levels = levelsOf(id), notes = c.effort_notes?.[id] || {}, mine = c.effort_defaults?.[id];
  const keep = level && level !== "default" ? fit(levels, level) : undefined;
  return { label: title, note: id === "default" ? undefined : c.descriptions?.[id], checked: here,
    onClick: () => pick(id, keep === level ? undefined : keep),
    sub: { head: t("web.dock.effort_for", { model: title }), foot,
      items: [...levels.map((e) => ({ label: e, mark: e === mine ? t("web.dock.effort_default_mark") : "", note: notes[e],
        checked: here && level === e, onClick: () => pick(id, e) })),
      ...(dflt ? [{ sep: true }, { label: dflt, checked: here && (level || "default") === "default", onClick: () => pick(id, "default") }] : [])] } };
}

// the model the session runs, when it is not what its own alias stands for now (resolved, Claude Code's list): Claude
// Code updated (opus — 5.6 now), the session started before keeps 5.5 until a restart — its row is named by the list
// ("Opus", with the list's "Opus 5.6 · …" under it) and this model is a mark of its own
const bare = (id) => modelTitle(id || "").replace(/ \(1M\)$/, "");
function stillOn(s, id) {
  const run = s.info?.model, now = S.snap?.commands?.resolved?.[id];
  return id === (s.model || "default") && now && run && shown(s) === run && bare(run) !== bare(now) ? modelTitle(run) : "";
}

// a session's model row: the pair is its model and level, a pick restarts it once
function modelItem(s, id, title) {
  const it = pairItem(id, title, { own: s.model || "default", level: s.effort || "default",
    pick: (m, l) => choose(s, m, l), dflt: t("web.dock.effort_default"), foot: t("web.dock.pair_note") });
  const old = stillOn(s, id);
  return old ? { ...it, mark: t("web.dock.model_until_restart", { model: old }) } : it;
}

// a hub with two engines (spec d3155086 §4.3): the models by engine, the main one first; under the other engine's heading
// one line says the session gets its own conversation there; "Default" — the main engine's default model
function grouped(s, groups, ids, title) {
  const main = S.snap?.commands?.main, mine = s.engine || "claude", out = [];
  const listed = new Set(Object.values(groups).flat());
  for (const [engine, models] of Object.entries(groups)) {
    if (!models.length) continue;
    if (out.length) out.push({ sep: true });
    out.push({ text: engine === main ? t("web.dock.model_group_main", { engine: engineLabel(engine) }) : engineLabel(engine), cls: "mod-group" });
    if (engine !== mine) out.push({ text: t("web.dock.model_other_engine", { engine: engineLabel(engine) }), cls: "mod-note" });
    out.push(...models.map((id) => modelItem(s, id, title(id))));
  }
  // its own id the lists lack (a full claude-… one) and "Default" close the menu
  const last = (id) => (id === "default" ? t("web.dock.model_default_engine", { engine: engineLabel(main) }) : title(id));
  out.push({ sep: true }, ...ids.filter((id) => !listed.has(id)).map((id) => modelItem(s, id, last(id))));
  return out;
}

// the engine the button's model belongs to: a chosen Codex model (codex/…) or another model at once, before the session
// has restarted on it; "Default" and nothing chosen — the engine the session runs on
const engineOf = (s, own) => own.startsWith("codex/") ? "codex" : own !== "default" ? "claude" : s.engine || "claude";

// the button under the input field: the model and, quieter, its level ("Opus 5.5 high"); shorter when narrow; the menu
// above the row, focus on the marked model
export function modelControl(s) {
  // the choice is only s.model; info.model merely captions the button and the marked row
  const own = s.model || "default", now = shown(s), label = modelTitle(now);
  const ids = [...new Set([...(S.snap?.commands?.models || []), "default"])];
  if (!ids.includes(own)) ids.splice(-1, 0, own);   // the full id as its own row — before "Default"
  // the own row is named as the button only when the lists lack it (a full id); a listed one — by the list, as the rest
  const listed = (id) => !!S.snap?.commands?.titles?.[id];
  const title = (id) => id === own && own !== "default" && !listed(id) ? label : modelTitle(id);
  const groups = S.snap?.commands?.groups;
  const items = groups ? grouped(s, groups, ids, title) : ids.map((id) => modelItem(s, id, title(id)));
  const fallback = engineOf(s, own) === "codex" && s.info?.context_window_fallback;
  const warning = fallback ? t("web.settings.codex_window_fallback") : "";
  if (warning) items.unshift({ text: warning, cls: "mod-note" });
  if (isRunner(s)) items.unshift({ text: t("web.dock.model_executor_note") }, { sep: true });
  // a hub with two engines: the button says which engine the session runs on (the list of sessions does not)
  const eng = twoEngines() ? shortEngine(engineOf(s, own)) : "";
  // the level: the session's own (the chosen one until it has restarted), else the one it was started with; none known
  // (before the first start) — the model alone
  const cap = (x) => (eng ? `${x} (${eng})` : x), level = s.effort || s.info?.effort || "";
  const parts = [["mod-long", cap(label)], ["mod-short", cap(shortTitle(now))], ...(level ? [" ", ["mod-level", level]] : [])];
  const attrs = { title: t("web.dock.model_change"),
    "aria-label": t("web.dock.model_aria", { model: [cap(label), level].filter(Boolean).join(" ") }) };
  if (engineOf(s, own) === "codex") {
    const limit = S.snap?.context_limit_for?.[s.name] || S.snap?.context_limit;
    const info = windowInfo(S.snap, now, limit, fallback);
    if (warning) {
      parts.push([null, " ⚠"]);
      attrs["aria-description"] = warning;
    }
    attrs.title = [attrs.title, warning, info?.text, info?.warning].filter(Boolean).join("\n");
  }
  return moreMenu("model:" + s.name, items, cap(label), { up: true, focusChecked: true, cls: "stat-mod",
    button: { cls: "linkbtn menu-btn stat-model", parts, disabled: changing.has("model" + s.name), attrs } });
}

// reasoning level: its own (s.effort) — until the session has restarted with it, the chosen one is captioned; without
// its own — the one the core started the session with (info.effort), marked "Default"; before the first start —
// just "effort"
export const effortLabel = (s) => s.effort || s.info?.effort || t("web.dock.effort_unset");

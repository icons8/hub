// A hub setting row (allowlist in modules/web/settings.py) — shared by the "General" tab and the "Modules" cards.
// Kept in its own file: settings.js and modules.js both import it from here, with no circular imports.
import { el } from "./dom.js";
import { post } from "./api.js";
import { S } from "./state.js";
import { t } from "./i18n.js";
import { keepOpen } from "./keepopen.js";
import { named, on } from "./parts.js";
import { windowInfo } from "./codexwindow.js";

// saves one setting and says how it went in the note next to the field (n — the field on the page)
async function saveSetting(n, key, value) {
  const note = n.closest(".set-row, .opt").querySelector(".set-note");
  note.textContent = "…";
  const res = await post("/api/settings/set", { key, value });
  note.textContent = res.error ? t("web.updates.failed", { error: res.error }) : t("web.updates.saved");
  // page language: the server renders strings and static text in it — reload (a second is enough for the core to pick up hub.json)
  if (!res.error && key === "language") setTimeout(() => location.reload(), 1500);
  setTimeout(() => { if (note.textContent === t("web.updates.saved")) note.textContent = ""; }, 2500);
  return !res.error;   // not taken: the control says what the hub has (parts.js on)
}

// A tick of a choice kept in this browser ("Look": the feed, plugin groups, a theme's own settings): o is { key, label,
// hint? }, value(key) reads the choice, set(key, on) keeps it; sync() of the row re-reads it
export function tickRow(o, value, set) {
  // a row of the page (setrows.js): the name and its line on the left, the switch on the right; the whole row is the label
  const l = el("label", "opt sp-row sp-tick"), box = el("input", "switch"), txt = el("span", "sp-l");
  box.type = "checkbox";
  box.checked = value(o.key);
  on(box, "change", "tick:" + o.key, (n) => set(o.key, n.checked));
  txt.append(el("span", "sp-lb", o.label), ...(o.hint ? [el("span", "sp-h", o.hint)] : []));
  l.append(txt, box);
  l.sync = () => { box.checked = value(o.key); };
  return l;
}

// One line per agent: the model and the effort of its executors (executors.agents.<agent>.*, the two rows the server
// sends) are two ordinary select rows, each saved under its own key and with its own note, a short caption before
// each list; empty — the kind of work decides.
export function agentRow(model, effort) {
  const row = el("div", "set-row set-agent");
  row.dataset.agent = model.agent;
  const same = { "": t("web.settings.executors_agent_same") };
  const [m, e] = [settingRow({ ...model, names: same }, t("web.settings.executors_agent_caption_model")),
    settingRow({ ...effort, names: same }, t("web.settings.executors_agent_caption_effort"))];
  row.append(el("span", "set-label", model.agent), m, e);
  return row;
}

// A manual window is a token count. Choosing Manual only reveals the input, without saving a made-up size.
let manual = null;   // chosen, its count not saved yet: {over — the hub's value then, at — the list it was chosen in}
function windowRow(r, note, save) {
  const row = el("div", "set-row"), label = el("span", "set-label", r.label), info = el("small");
  label.append(el("small", null, r.hint), info);
  const controls = el("span", "set-window"), mode = el("select"), count = el("input");
  mode.setAttribute("aria-label", r.label);
  for (const c of r.choices) {
    const option = el("option", null, r.names?.[c] || c);
    option.value = c;
    mode.append(option);
  }
  count.type = "number";
  count.min = String(r.min ?? 50000);
  count.max = String(Number.MAX_SAFE_INTEGER);
  count.setAttribute("aria-label", t("web.settings.codex_window_tokens"));
  on(mode, "change", r.key + ":mode", (n) => {
    const field = n.nextElementSibling;
    manual = n.value === "manual" ? { over: r.value, at: n } : null;
    field.hidden = !manual;
    if (field.hidden) return save(n, n.value);
    field.focus();
  });
  on(count, "change", r.key + ":count", (n) => save(n, Number(n.value)));
  controls.append(mode, count);
  row.append(label, controls, note);
  info.textContent = windowInfo(S.snap, null, S.snap?.context_limit)?.text || "";
  const sized = typeof r.value === "number";
  if (manual && (manual.over !== r.value || manual.at.isConnected === false)) manual = null;   // the hub has another one, or the section was left
  count.hidden = !sized && !manual;
  mode.value = count.hidden ? r.value : "manual";
  count.value = sized ? r.value : "";
  return named(row, r.key);
}

// The row with the value the hub has now (the field the person is in keeps what is typed: parts.js fill).
// shown: the text next to the control, the label by default (the aria-label stays the label)
export function settingRow(r, shown = r.label) {
  const note = el("span", "hint set-note");
  const save = (n, value) => saveSetting(n, r.key, value);
  if (r.key === "codex.context_window") return windowRow(r, note, save);
  let control;
  if (r.kind === "bool") {
    const l = el("label", "opt");
    const box = el("input");
    box.type = "checkbox";
    on(box, "change", r.key, (n) => save(n, n.checked));
    const txt = el("span");
    txt.append(document.createTextNode(shown), ...(r.hint ? [el("small", null, r.hint)] : []), note);
    l.append(box, txt);
    box.checked = !!r.value;
    box.disabled = !!r.locked;
    control = l;
  } else {
    const row = el("label", "set-row");
    const txt = el("span", "set-label");
    txt.append(document.createTextNode(shown), ...(r.hint ? [el("small", null, r.hint)] : []));
    let input;
    if (r.kind === "enum") {
      input = el("select");
      // names — option labels from the server (in its own language); absent — the value as is
      for (const c of r.choices) { const o = el("option", null, r.names?.[c] ?? (c || (r.key.startsWith("executors.") ? t("web.settings.same_as_sessions") : t("web.settings.default")))); o.value = c; input.append(o); }
      input.value = r.value ?? "";
    } else if (r.kind === "tz") {
      // time zone as a list ("auto (zone name)" plus the option to choose): this browser's zone comes first
      input = el("select");
      const auto = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
      const zones = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [auto, "UTC"];
      const first = el("option", null, t("web.settings.tz_auto", { zone: auto }));
      first.value = auto;
      input.append(first, ...zones.map((z) => { const o = el("option", null, z); o.value = z; return o; }));
      const v = r.value;   // the saved zone is not in the browser's list (an old name) — add it so it is visible
      if (v && ![...input.options].some((o) => o.value === v && o !== first)) { const o = el("option", null, v); o.value = v; input.append(o); }
      input.value = v && v !== auto ? v : auto;
    } else {
      input = el("input");
      input.type = r.kind === "num" ? "number" : "text";
      if (r.kind === "num") { input.min = r.min; input.max = r.max; }
      if (r.kind === "title") input.maxLength = 40;
      const group = r.key === "compact_idle.main_min_tokens";
      if (group) input.dataset.optional = "";   // empty means the default: it may be cleared by voice too
      input.value = r.value ?? "";
      if (group || r.key === "compact_idle.min_tokens") {
        if (group) input.placeholder = S.snap?.context_limit || "";
        txt.append(el("small", "set-window-warning", r.value ? windowInfo(S.snap, null, r.value)?.warning || "" : ""));
      }
    }
    input.setAttribute("aria-label", r.label);
    if (input.tagName === "SELECT") input.translate = false;   // the values are the hub's own (model names, effort levels, zones): not for the browser's page translation
    const empty = r.key === "compact_idle.main_min_tokens";
    on(input, "change", r.key, (n) => save(n, r.kind === "num" && !(empty && n.value === "") ? Number(n.value) : n.value));
    row.append(txt, input, note);
    control = row;
  }
  return named(control, r.key);
}

// module settings live in its card on the "Modules" tab; "advanced" rows are collapsed
const rowsOf = (id) => (S.snap.settings || []).filter((r) => r.place === "module:" + id);
export const hasModuleSettings = (id) => rowsOf(id).length > 0;

export function moduleSettings(id) {
  const rows = rowsOf(id);
  if (!rows.length) return null;
  const node = el("div"), simple = el("div", "feed-opts"), deep = el("div", "feed-opts"), more = el("details", "set-more");
  keepOpen(more, "module:" + id);
  more.append(el("summary", null, t("web.settings.advanced")), deep);
  for (const r of rows) (r.advanced ? deep : simple).append(settingRow(r));
  node.append(simple, ...(deep.children.length ? [more] : []));
  return node;
}

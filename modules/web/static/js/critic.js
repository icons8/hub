// The critic's block in «Settings → Accounts», after the engines' rows (core/critic.py; js/engines.js holds it): the
// switch; one model of any engine the hub has — the groups of a session's model menu — and its effort; where a request
// goes when that model's engine cannot take it (the spare model). The server
// sends snap.critic (modules/web/server.critic_view): the model and the effort in effect (the owner's pick, or the
// earlier settings read as one), the spare, off — the pick's engine is turned off on this hub. A choice is one setting
// written as any other (critic.use.model, critic.use.effort through /api/settings/set); the switch is the one that
// was the Modules card's (/api/modules/toggle, id critic). The model and its level are one pick, the menu of a session's
// model (d3193556): the models of each engine as the engine lists them, and the levels of each beside it.
import { S } from "./state.js";
import { el } from "./dom.js";
import { post } from "./api.js";
import { t } from "./i18n.js";
import { group, row } from "./setrows.js";
import { modelTitle, pairItem } from "./modelpicker.js";
import { engineLabel } from "./engines.js";
import { menuState, moreMenu } from "./menu.js";

// what the block shows, and what its menu does: the menu brings itself up to date where it stands (menu.js)
const sig = () => JSON.stringify([S.snap?.critic, S.snap?.commands?.titles]);
const menuSig = () => JSON.stringify([S.snap?.commands, menuState()]);

// the models by engine, as the model menu lists them: [[engine label or null, [ids]]]
function models(own) {
  const cmd = S.snap?.commands || {};
  const out = cmd.groups
    ? Object.entries(cmd.groups).filter(([, ids]) => ids.length).map(([engine, ids]) => [engineLabel(engine), ids])
    : [[null, (cmd.models || []).filter((id) => id !== "default")]];
  if (own && !out.some(([, ids]) => ids.includes(own))) out.push([null, [own]]);   // the pick the lists lack: as it is
  return out;
}

// one pick of the critic's model and its level (the levels each model takes are its engine's list): the button says
// both, the menu is a session's model menu — a level picks the model with it; the model alone keeps the level, fitted
function picker(c, note) {
  const items = [];
  for (const [label, ids] of models(c.model)) {
    if (label) items.push(...(items.length ? [{ sep: true }] : []), { text: label, cls: "mod-group" });
    items.push(...ids.map((id) => pairItem(id, modelTitle(id), { own: c.model, level: c.effort,
      // a level picked is written whatever c.effort says: that is the one in effect, fitted to the model, not the saved one
      pick: (m, l) => save(note, [...(m !== c.model ? [["critic.use.model", m]] : []), ...(l ? [["critic.use.effort", l]] : [])]) })));
  }
  const label = `${modelTitle(c.model)} ${c.effort}`;
  return moreMenu("critic-model", items, label, { focusChecked: true, cls: "critic-pick",
    button: { attrs: { translate: "no", "aria-label": `${t("web.settings.critic_use_model")}: ${label}` } } });
}

// the pick's settings one after the other (the model, then its level): each is one setting, as any other
async function save(note, pairs) {
  if (!pairs.length) return;
  note.textContent = "…";
  let error = null;
  for (const [key, value] of pairs) {
    const r = await post("/api/settings/set", { key, value });
    if (r.error) { error = r.error; break; }
  }
  note.textContent = error ? t("web.updates.failed", { error }) : t("web.updates.saved");
  setTimeout(() => { if (note.textContent === t("web.updates.saved")) note.textContent = ""; }, 2500);
}

function draw(box) {
  const c = S.snap?.critic;
  if (!c) return;   // a page server before the critic's section: nothing to draw from
  const note = el("p", "ac-note critic-note");
  const sw = el("input", "switch");
  sw.type = "checkbox";
  sw.checked = !!c.enabled;
  sw.setAttribute("aria-label", t("web.settings.critic_enabled"));
  sw.addEventListener("change", async () => {
    sw.disabled = true;
    const r = await post("/api/modules/toggle", { id: "critic", enabled: sw.checked });
    sw.disabled = false;
    if (r.error) { sw.checked = !sw.checked; note.textContent = r.error; }
  });
  const rows = [row({ label: t("web.settings.critic_enabled"), hint: t("web.settings.critic_hint"), actions: [sw],
    cls: "critic-on" })];
  if (c.enabled) {
    rows.push(row({ label: t("web.settings.critic_use_model"), hint: t("web.settings.critic_model_hint"), cls: "critic-model",
      actions: [picker(c, note)] }));
    if (c.spare) {
      rows.push(row({ label: t("web.settings.critic_spare", { engine: engineLabel(c.engine) }), cls: "critic-spare",
        hint: t("web.settings.critic_spare_hint", { model: modelTitle(c.spare.model) }), value: modelTitle(c.spare.model) }));
    }
  }
  box.append(group(null, rows));   // its first row names it, as an engine's row does above it
  if (c.enabled && c.off) {
    note.textContent = c.spare ? t("web.settings.critic_engine_off", { engine: c.engine_label, model: modelTitle(c.spare.model) })
      : t("web.settings.critic_engine_off_none", { engine: c.engine_label });
  }
  box.append(note, el("p", "sp-h critic-list", t("web.settings.critic_list_note")));
}

export function criticSection() {
  const box = el("div", "critic-set");
  box.dataset.sig = sig();
  box.__menu = menuSig();
  draw(box);
  return box;
}

// a snapshot: drawn anew only when what it shows changed (a select keeps the keyboard and an open list)
export function refreshCritic(box) {
  const now = sig(), menu = menuSig(), same = box.dataset.sig === now;
  if (same && box.__menu === menu) return;
  box.__menu = menu;
  const was = same && box.querySelector(".critic-pick");
  if (was) {
    const m = picker(S.snap.critic, box.querySelector(".critic-note"));
    if (m !== was) was.replaceWith(m);   // another look, or the tab was away from the page: the menu is a new one
    return;
  }
  box.dataset.sig = now;
  box.replaceChildren();
  draw(box);
}

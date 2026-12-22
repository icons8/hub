// "Away…" in the ☰ menu: the same two facts as /away and /back in the message box (commands.js), with the choices in sight —
// how long (until I'm back, hours, a day, a week, two weeks) and whether the deputies take the questions of their areas
// (core/deputies.py; the page names them from the snapshot's owner.deputy_list). A small panel over the page, not a screen:
// the menu item is one node between snapshots (sidebar.js navMenu), the panel is built when it is opened.
import { el, icon, dayTime } from "./dom.js";
import { S } from "./state.js";
import { banner, post } from "./api.js";
import { t } from "./i18n.js";

const MAX_HOURS = 24 * 30;   // what /api/away takes (server.py)
// the unit of "Other": hours or days to the owner, hours (days × 24) to /api/away; [value, hours in one, label]
const UNITS = [["h", 1, () => t("web.away.unit_hours")], ["d", 24, () => t("web.away.unit_days")]];
const perUnit = (u) => UNITS.find((x) => x[0] === u)[1];
// the label (the key is whole in the call, tests/test_i18n.py looks for it there) and the hours
const TERMS = [[() => t("web.away.t_open"), null], [() => t("web.away.t_h3"), 3], [() => t("web.away.t_day"), 24],
  [() => t("web.away.t_week"), 168], [() => t("web.away.t_weeks2"), 336]];
const away = () => S.snap?.owner?.state === "away" ? S.snap.owner : null;
const people = () => S.snap?.owner?.deputy_list || [];

// where the deputies are: their hub's card, in Settings → Hubs (the area is on it, in the owner's words)
function openHubs() {
  location.hash = "#/settings/hubs";   // the section's address: a phone opens it, not the list of sections
}

// the line under the item's name: where the owner is now
function line() {
  const o = away();
  if (!o) return t("web.away.nav_here");
  return o.until ? t("web.away.nav_until", { at: dayTime(o.until) }) : t("web.away.nav_open");
}

let nav = null;
export function awayNav() {
  if (!nav) {
    const b = el("button", "srow nav away-nav");
    b.type = "button";
    b.setAttribute("aria-haspopup", "dialog");
    const g = el("span", "glyph");
    g.append(icon("away"));
    const txt = el("span", "txt"), nm = el("span", "nm", t("web.away.nav")), lb = el("span", "lb");
    txt.append(nm, lb);
    b.append(g, txt);
    b.addEventListener("click", open);
    nav = { b, lb };
  }
  const text = line();
  if (nav.lb.textContent !== text) nav.lb.textContent = text;
  nav.b.dataset.away = String(!!away());   // the mark of "away now" (the sprite's moon is lit in the accent colour)
  return nav.b;
}

let dlg = null;
function open() {
  if (!dlg) {
    dlg = el("dialog", "away-dlg");
    dlg.setAttribute("aria-labelledby", "away-title");
    dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });   // a press on the backdrop
    document.body.append(dlg);
  }
  build();
  dlg.showModal();
}

function build() {
  const o = away(), list = people();
  const form = el("form");
  form.method = "dialog";
  form.noValidate = true;   // the hours are checked by submit below, in the page's language
  const title = el("h2", null, t("web.away.title"));
  title.id = "away-title";
  form.append(title);
  form.append(el("p", "hint away-lead", o
    ? t("web.away.state", { since: dayTime(o.away_since) }) + (o.until ? t("web.away.state_until", { at: dayTime(o.until) }) : "")
    : t("web.away.lead")));

  // how long
  const term = el("fieldset", "away-term");
  term.append(el("legend", null, t("web.away.how")));
  const radios = TERMS.map(([label, hours], i) => {
    const r = el("input");
    // already away with a term: none of these — "Other" below keeps the hours left, so "Change" untouched keeps the end
    r.type = "radio"; r.name = "away-term"; r.value = hours == null ? "" : String(hours); r.checked = !o?.until && i === 0;
    const lab = el("label", "away-opt");
    lab.append(r, el("span", null, label()));
    term.append(lab);
    return r;
  });
  const other = el("input", "away-hours");
  other.type = "number"; other.min = "0.1"; other.step = "any"; other.inputMode = "decimal";
  other.setAttribute("aria-label", t("web.away.term_label"));
  const unit = el("select", "away-unit");
  unit.setAttribute("aria-label", t("web.away.unit_label"));
  for (const [v, , label] of UNITS) unit.append(new Option(label(), v));
  const otherRadio = el("input");
  otherRadio.type = "radio"; otherRadio.name = "away-term"; otherRadio.value = "other";
  const otherLab = el("label", "away-opt");
  if (o?.until) {   // shown to a tenth (hours, from 48 of them days); sent untouched as the exact seconds left (submit), so the end does not move
    otherRadio.checked = true;
    const left = (o.until - Date.now() / 1000) / 3600;
    unit.value = left >= 48 ? "d" : "h";
    other.value = String(Math.min(MAX_HOURS / perUnit(unit.value), Math.max(0.1, Math.ceil(left * 10 / perUnit(unit.value)) / 10)));
  }
  const setMax = () => { other.max = String(MAX_HOURS / perUnit(unit.value)); };
  setMax();
  const bad = el("p", "error-text away-bad");   // "more than 30 days" sits under the row it is about, not at the end of the form
  bad.setAttribute("role", "alert");
  const max = el("p", "hint", t("web.away.max"));   // the same limit as the refusal above it, so it waits while the refusal is shown
  const clearBad = () => { bad.textContent = ""; other.removeAttribute("aria-invalid"); max.hidden = false; };
  otherLab.append(otherRadio, el("span", null, t("web.away.t_other")), other, unit);
  term.append(otherLab, bad, max);
  const shown = other.value, shownUnit = unit.value;   // the term is untouched while "Other" still holds what the panel put there
  other.addEventListener("input", () => { otherRadio.checked = true; clearBad(); });
  unit.addEventListener("change", () => { otherRadio.checked = true; setMax(); clearBad(); });
  form.append(term);

  // deputies
  const dep = el("fieldset", "away-deps");
  dep.append(el("legend", null, t("web.away.deputies")));
  const boxes = [];
  // already handed (the snapshot names the deputies whose channel works): a repeat only adds to the flag
  // (core/deputies.away_flag) — the ones in it stay ticked and locked, only /back takes them off
  const had = o?.deputies;
  let hand = null;
  if (list.length) {
    hand = el("input");
    hand.type = "checkbox"; hand.checked = !!had; hand.disabled = !!had;
    const lab = el("label", "away-opt");
    lab.append(hand, el("span", null, t("web.away.hand")));
    dep.append(lab, el("p", "hint", t("web.away.hand_hint")));
    const ul = el("ul", "away-people");
    for (const d of list) {
      const c = el("input");
      const locked = !!had && had.includes(d.name);
      c.type = "checkbox"; c.checked = !had || locked; c.disabled = locked || !hand.checked; c.value = d.name;
      c.dataset.locked = String(locked);
      const li = el("li");
      const l = el("label", "away-opt");
      const who = el("span", "away-who");
      who.append(el("b", null, d.name), document.createTextNode(" — " + d.zone));
      if (d.all) who.append(el("span", "chip", t("web.away.all")));
      l.append(c, who);
      li.append(l);
      if (d.off) li.append(el("p", "hint warn", t("web.away.off", { why: d.off })));
      ul.append(li);
      boxes.push(c);
    }
    hand.addEventListener("change", () => boxes.forEach((c) => { c.disabled = c.dataset.locked === "true" || !hand.checked; }));
    dep.append(ul);
  } else {
    dep.append(el("p", "hint", t("web.away.none")));
  }
  const hubs = el("button", "linkbtn", t("web.away.open_hubs"));
  hubs.type = "button";
  hubs.addEventListener("click", () => { dlg.close(); openHubs(); });
  dep.append(hubs);
  form.append(dep);

  const err = el("p", "error-text");
  err.setAttribute("role", "alert");
  form.append(err);

  const btns = el("div", "btns");
  const cancel = el("button", "btn", t("web.away.cancel"));
  cancel.type = "button";
  cancel.addEventListener("click", () => dlg.close());
  btns.append(cancel);
  if (o) {
    const back = el("button", "btn", t("web.sidebar.away_back"));
    back.type = "button";
    back.addEventListener("click", async () => {
      back.disabled = true;
      const r = await post("/api/owner/back", {});
      if (r.error) { err.textContent = r.error; back.disabled = false; return; }
      dlg.close();
      banner(r.data?.text || t("web.cmd.back_ok"));
    });
    btns.append(back);
  }
  const go = el("button", "btn primary", t(o ? "web.away.change" : "web.away.go"));
  go.type = "submit";
  btns.append(go);
  form.append(btns);

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    err.textContent = "";
    clearBad();
    const pick = radios.find((r) => r.checked);
    let hours = null;
    // the away ended while the panel was open (its term, /back elsewhere): no leftover hours — the panel as it is now
    if (o && (!away() || (o.until && o.until <= Date.now() / 1000))) { build(); return; }
    if (o?.until && otherRadio.checked && other.value === shown && unit.value === shownUnit) hours = Math.min(MAX_HOURS, Math.max(1 / 60, (o.until - Date.now() / 1000) / 3600));
    else if (pick) hours = pick.value ? Number(pick.value) : null;
    else if (otherRadio.checked) {
      const n = Number(String(other.value).replace(",", "."));
      hours = n * perUnit(unit.value);
      if (!(hours > 0 && hours <= MAX_HOURS)) {
        bad.textContent = hours > MAX_HOURS ? t("web.away.too_long") : t("web.away.bad_number"); max.hidden = true;
        other.setAttribute("aria-invalid", "true");
        other.focus();
        return;
      }
    }
    // already handed: only the newly ticked, by name (the flag keeps the others; "all" would widen it to later deputies)
    const chosen = hand?.checked ? boxes.filter((c) => c.checked && c.dataset.locked !== "true").map((c) => c.value) : [];
    if (hand?.checked && !had && !chosen.length) { err.textContent = t("web.away.no_one"); return; }
    // all of them ticked — the whole flag, as "/away deputies"; some — their names, as "/away deputies <person> …"
    const flag = !chosen.length ? null : !had && chosen.length === boxes.length ? true : chosen;
    go.disabled = true;
    const r = await post("/api/away", { ...(hours ? { hours } : {}), ...(flag ? { deputies: flag } : {}) });
    go.disabled = false;
    if (r.error) { err.textContent = r.error; return; }
    dlg.close();
    banner(r.data?.text || t("web.cmd.away_ok"));
  });
  dlg.replaceChildren(form);
}

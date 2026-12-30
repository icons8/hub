// "Settings -> General -> Phone" (modules/connect/web.py, spec d3121692 §4.4): the Hub app on a phone reaches this hub
// through a hub-connect server, and so does the desktop app on a Mac. "Pair a phone or Mac" turns the channel on when it
// is off and shows a QR code with a one-time code (two minutes, keys.PAIR_FOR; the QR goes when it expires) and, for a
// Mac, "Copy the link" — the same link as text, to paste into the app there; the paired devices are listed with
// "Unpair", each with its path now (directly at home or through the server) and "this device" for the one the page is
// open on; "At home, directly" opens or closes the direct port, a phone's only. The QR is drawn here from the vendored library
// (/vendor/qrcode.js, loaded only when a code is shown) as plain SVG rectangles — no markup string from it reaches the
// page. A page server without this part (older, before its restart) answers 404 — no block; a hub with no server
// known, no phone and the channel off answers `available: false` — no block either.
import { saysNew } from "./answers.js";
import { el } from "./dom.js";
import { post } from "./api.js";
import { locale, t } from "./i18n.js";
import { confirmDlg } from "./dialogs.js";
import { group, row, rowButton, band } from "./setrows.js";
import { clock } from "./clock.js";
import { copyText } from "./markdown.js";
import { switchButtons } from "./connectswitch.js";

const AGAIN = 10000;   // the tab is drawn on every snapshot: the state is asked again no more often than this
const USE = "/api/connect/use";
let root = null, info = null, asked = 0, shown = null, error = "", errorOf = "", busy = false, directWait = 0;
// `turn` — an order of the owner's was given since: an answer asked for before it tells of the state of before it;
// `sending` — an order is on its way: nothing is asked for or drawn under it, its own answer brings the state
let turn = 0, sending = 0, owed = false;   // owed: an answer came while a control of the section was in use
let wanted = "", told = "";   // the server last chosen here; the refusal of it already read out
// a control of the section is in use (a list open under the finger: a redraw would take it away, unchosen); not "Copy
// the link" — the owner is in the app then, and the device it pairs shows here
const inUse = () => { const at = document.activeElement; return !!root?.contains(at) && !at.closest(".phone-link"); };
// -> the hub's answer, and whether it may be drawn: not when a newer order was given since (its answer tells more), nor when
// the owner has another control in use by now — the state is asked for once that is let go
async function order(path, body) {
  const mine = ++turn, at = document.activeElement, long = path === "/api/connect/install";   // minutes of an install do not stop the looks
  if (!long) sending++;
  const r = await post(path, body);   // never throws
  if (!long) sending--;
  const newest = mine === turn;
  if (newest) turn++;   // a look begun during a long order tells of the state of before its answer
  if (newest || (r.error && !error)) { error = r.error || ""; errorOf = path; told = ""; }   // the outcome of a newer order stays
  const ours = newest && (!inUse() || document.activeElement === at);
  if (!ours) { asked = 0; owed = true; }
  return { ...r, ours };
}
const redraw = () => { if (sending || inUse()) { asked = 0; owed = true; } else draw(); };   // not by the owner's press on what is drawn

async function load(force = false) {
  if (sending || (!force && Date.now() - asked < AGAIN)) return;
  asked = Date.now();
  const mine = turn;
  let got = null;
  try {
    const r = await fetch("/api/connect", { headers: { "X-Hub": "1" } });
    got = r.ok ? await r.json() : null;
  } catch { /* no answer: no section */ }
  if (mine !== turn) return;
  if (inUse()) { asked = 0; owed = true; return; }   // asked again once the control is let go
  info = got;
  const cured = errorOf === USE && got?.use === wanted;   // the choice had reached the hub, only its answer was lost
  if (cured) error = errorOf = "";
  // (whether the hub should be listening by now is said in words too)
  if (saysNew("phone", [got, Date.now() > directWait]) || force || cured || owed) draw();
}

let lib = null;
function loadLib() {
  lib ||= new Promise((ok, bad) => {
    if (window.qrcode) return ok(window.qrcode);
    const s = document.createElement("script");
    s.src = "/vendor/qrcode.js";
    s.onload = () => ok(window.qrcode);
    s.onerror = () => { lib = null; bad(new Error("qrcode")); };
    document.head.append(s);
  });
  return lib;
}

// the QR of `text` as an <svg> of dark squares (error correction M, the smallest version that fits)
function qrSvg(make, text) {
  const q = make(0, "M");
  q.addData(text, "Byte");
  q.make();
  const n = q.getModuleCount(), pad = 4, size = n + pad * 2;
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${size} ${size}`);
  svg.setAttribute("class", "phone-qr-svg");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", t("web.connect.scan"));
  svg.setAttribute("shape-rendering", "crispEdges");
  const bg = document.createElementNS(NS, "rect");
  bg.setAttribute("width", size); bg.setAttribute("height", size); bg.setAttribute("fill", "#fff");
  let d = "";
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (q.isDark(y, x)) d += `M${x + pad} ${y + pad}h1v1h-1z`;
  const path = document.createElementNS(NS, "path");
  path.setAttribute("d", d); path.setAttribute("fill", "#000");
  svg.append(bg, path);
  return svg;
}

async function pair() {
  if (busy) return;
  busy = true; error = errorOf = ""; draw();
  const r = await order("/api/connect/pair", {});
  busy = false;
  if (r.ours && r.data?.status) info = r.data.status;
  if (r.error) return redraw();
  try {
    const make = await loadLib();
    // the code's end on this browser's clock, which may be minutes off the hub's (`left`; a page server before it has
    // only the hub's `until`)
    const left = typeof r.data.left === "number" ? r.data.left * 1000 : r.data.until * 1000 - Date.now();
    shown = { svg: qrSvg(make, r.data.link), link: r.data.link, until: Date.now() + left };
    // a code lives two minutes: its QR leaves the screen when it stops pairing, not at the next look at the section
    const gone = shown;
    setTimeout(() => { if (shown === gone) { shown = null; root?.querySelector(".phone-qr")?.remove(); } }, Math.max(0, shown.until - Date.now()) + 200);
  } catch {
    error = t("web.markdown.lib_not_loaded"); errorOf = "";
  }
  redraw();
}

async function act(path, body = {}) {
  const r = await order(path, body);
  if (path === "/api/connect/off") shown = null;
  if (!r.ours) return;
  if (r.data?.status) info = r.data.status;
  draw();
}

const when = (s) => (s ? new Date(s * 1000).toLocaleDateString(locale, { day: "numeric", month: "short", year: "numeric" }) : "");

function stateText() {
  if (!info.enabled) return t("web.connect.off");
  const page = info.page || {};
  if (page.online) return t("web.connect.online");
  // no word of the page's link yet (it has just been turned on), or it has nothing to say — still connecting
  return page.error && page.error !== "off" ? t("web.connect.offline", { why: page.error }) : t("web.connect.connecting");
}

// the direct path at home (modules/connect/direct.py, spec d3212826 §4.6): the switch, and where the hub listens
function directRows() {
  const d = info.direct;
  if (!d || !info.enabled || !(info.devices || []).some((dev) => !dev.mac)) return [];   // an older page server, or no phone to reach it
  const sw = el("input", "switch");
  sw.type = "checkbox";
  sw.checked = !!d.on;
  sw.setAttribute("role", "switch");
  sw.setAttribute("aria-label", t("web.connect.direct"));
  sw.addEventListener("change", async () => {
    sw.disabled = true;
    directWait = Date.now() + 8000;
    await act("/api/connect/direct", { on: sw.checked });
    // the processes open or close their port within a second or two (a slow lookup of the machine's name — longer):
    // asked again until the state settles, then the usual pace
    for (const ms of [1500, 3500, 7000]) {
      setTimeout(() => { if (info?.direct?.state !== "listening" || Date.now() < directWait) load(true); }, ms);
    }
  });
  // just switched on, the processes have not opened their port yet: no "not listening" for those seconds
  // the firewalls of Windows and macOS allow a program, not a port: the advice names the hub's Python there
  const where = d.state === "listening"
    ? t({ windows: "web.connect.direct_where_win", mac: "web.connect.direct_where_mac" }[d.os] || "web.connect.direct_where",
      { addrs: d.addrs.join(", "), ports: (d.ports || []).join(", "), program: d.program || "Python" })
    : d.state === "not_listening" && Date.now() > directWait ? t("web.connect.direct_none") : "";
  // where it listens is the row's second line, under its explanation — part of the row, not a row of its own
  const hint = document.createDocumentFragment();
  hint.append(el("span", "sp-h", t("web.connect.direct_about")), ...(where ? [el("span", "sp-h phone-direct-where", where)] : []));
  return [row({ label: t("web.connect.direct"), hint, actions: [sw], cls: "phone-direct" })];
}

// the servers the phones and the pushes may go through (modules/connect/servers.py): shown with two or more of them. The choice
// is the hub's; the phones take it at their next look at the hub
function serverRow() {
  const all = info.servers;
  if (!all || !info.enabled) return [];
  const pick = el("select", "eng-pick");
  pick.setAttribute("aria-label", t("web.connect.server"));
  for (const s of all) {
    const o = el("option", null, s.name);
    o.value = s.shard;
    o.selected = s.shard === info.use;
    pick.append(o);
  }
  pick.addEventListener("change", () => { wanted = pick.value; act(USE, { server: wanted }); pick.disabled = true; });
  const name = (shard) => all.find((s) => s.shard === shard)?.name || shard;
  const hint = document.createDocumentFragment();
  hint.append(el("span", "sp-h", t("web.connect.server_about")),
    ...(info.now !== info.use ? [el("span", "sp-h", t("web.connect.server_temp", { now: name(info.now), chosen: name(info.use) }))] : []));
  if (error && errorOf === USE) {   // not taken: said where the owner looks, the list shows the server of before again
    const why = el("span", "sp-h warn", error);
    if (told !== error) why.setAttribute("role", "alert");   // read out once, not at every redraw
    told = error;
    hint.append(why);
  }
  return [row({ label: t("web.connect.server"), hint, value: pick, cls: "phone-server" })];
}

// the server in use does not answer: the hub offers the other one for a while (modules/connect/watch.py)
function offerBand() {
  const o = info.offer;
  if (!o) return [];
  return [band(t("web.connect.down_title", o), t("web.connect.down_text", o), switchButtons((r) => {
    turn++;
    error = r.error || ""; errorOf = "";
    if (r.data?.status) info = r.data.status;
    draw();
  }))];
}

// "Copy the link" under the QR: a Mac has no camera to point at a screen, its app takes the link as text
function copyLink(link) {
  const label = t("web.connect.copy_link");
  const btn = rowButton(label, () => copyText(link).then(() => {
    btn.textContent = t("web.markdown.copied");
    setTimeout(() => { btn.textContent = label; }, 1400);
  }, () => { error = t("web.markdown.copy_failed"); errorOf = ""; draw(); }));
  btn.setAttribute("aria-live", "polite");   // "Copied" is read out too
  const box = el("div", "phone-link");
  box.append(el("p", "sp-h", t("web.connect.link_hint")), btn);
  return box;
}

function deviceRow(d) {
  // the server says the title and the model's name (modules/connect/models.py); a page server not yet restarted sends
  // neither: the row reads as it did, the name and the model as they came
  const name = d.title ?? (d.name || d.model || d.id.slice(0, 8)), model = d.model_name ?? d.model;
  const at = d.at && info.servers?.find((s) => s.shard === d.at)?.name;   // with one server — no name of it
  const relay = at ? t("web.connect.path_relay_at", { server: at }) : t("web.connect.path_relay");
  const path = d.path === "direct" ? t("web.connect.path_direct") : d.path === "relay" ? relay : "";
  // the parts are told apart by a dot CSS draws between them (settings.css), not by ", ": a model id has a comma of
  // its own (iPhone18,3); a "·" typed into the text is not a separator of the page's lines
  const hint = el("span", "sp-h phone-dev-h");
  hint.append(...[d.me ? t("web.connect.this_device") : "", path, model, d.os,
    d.paired ? t("web.connect.paired_at", { date: when(d.paired) }) : ""].filter(Boolean).map((part) => el("span", "", part)));
  return row({ label: name, hint, cls: "phone-dev",
    actions: [rowButton(t("web.connect.revoke"), () => confirmDlg(t("web.connect.revoke"), t("web.connect.revoke_confirm", { name }),
      t("web.connect.revoke"), () => act("/api/connect/revoke", { device: d.id })), "quiet")] });
}

function draw() {
  owed = false;
  if (!root) return;
  // nothing to show on a hub that knows no hub-connect server, has no phone and is off (most hubs): no section at all
  if (!info || !info.available) return void root.replaceChildren();
  if (shown && Date.now() > shown.until) shown = null;   // the code expired: no stale QR on the screen
  const rows = [...offerBand()];
  if (!info.lib) {
    rows.push(band(t("web.connect.no_lib"), "", [rowButton(t("web.connect.install"), () => act("/api/connect/install"))]));
  }
  const pairBtn = rowButton(t("web.connect.pair"), pair);   // a plain button: the white fill of "primary" in a dark theme stood out of the Settings rows
  pairBtn.disabled = busy || !info.lib;
  // the name of the row is what it is; the state is its value on the right, like the other rows of Settings
  rows.push(row({ label: t("web.connect.access"), hint: t("web.connect.about"), value: stateText(), cls: "phone-state",
    actions: [pairBtn, ...(info.enabled ? [rowButton(t("web.connect.turn_off"), () => act("/api/connect/off"), "quiet")] : [])] }));
  rows.push(...serverRow(), ...directRows());
  if (error && errorOf !== USE) rows.push(el("p", "hint warn", error));
  if (shown) {
    const box = el("div", "phone-qr");
    const until = clock(shown.until / 1000, locale);
    box.append(shown.svg, el("p", "sp-h", t("web.connect.scan")), copyLink(shown.link), el("p", "sp-h", t("web.connect.until", { time: until })));
    rows.push(box);
  }
  const devs = info.devices || [];
  // the paired devices are a group of their own, as the groups of the other sections
  const copying = !!document.activeElement?.closest(".phone-link");   // the redraw keeps the focus on "Copy the link"
  root.replaceChildren(group(t("web.connect.title"), rows, { cls: "phone" }),
    group(t("web.connect.devices"), devs.length ? devs.map(deviceRow) : [row({ label: el("span", "sp-h", t("web.connect.no_devices")) })], { cls: "phone-devs" }));
  if (copying) root.querySelector(".phone-link .btn")?.focus();
}

export function phoneSection() {
  root = el("div", "phone-wrap");
  load(true);
  return root;
}

export function refreshPhone() {
  if (!inUse()) load();
}
